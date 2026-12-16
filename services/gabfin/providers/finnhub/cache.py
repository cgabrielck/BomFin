"""Persistent news cache with read-only snapshots and short write transactions."""
from contextlib import closing, contextmanager
from hashlib import sha256
import json
from pathlib import Path
import sqlite3


_SCHEMA = """
CREATE TABLE IF NOT EXISTS articles (
    article_id TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    fetched_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS news_feeds (
    feed TEXT PRIMARY KEY,
    article_ids TEXT NOT NULL,
    fetched_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS earnings (
    symbol TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    fetched_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS translations (
    article_id TEXT NOT NULL REFERENCES articles(article_id),
    target_lang TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (article_id, target_lang)
);
CREATE TABLE IF NOT EXISTS translate_usage (
    day TEXT PRIMARY KEY,
    used INTEGER NOT NULL CHECK (used >= 0)
);
"""


def article_id_for(canonical_key: str) -> str:
    return sha256(canonical_key.encode('utf-8')).hexdigest()[:24]


def _dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


class NewsCacheStore:
    def __init__(self, db_path):
        self._path = Path(db_path).resolve()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._read_uri = self._path.as_uri() + '?mode=ro'
        with closing(sqlite3.connect(self._path, timeout=5)) as connection:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.executescript(_SCHEMA)

    @contextmanager
    def _write(self):
        with closing(sqlite3.connect(self._path, timeout=5)) as connection, connection:
            connection.execute('PRAGMA foreign_keys=ON')
            yield connection

    def _select(self, sql, parameters):
        with closing(sqlite3.connect(self._read_uri, uri=True, timeout=5)) as connection:
            return connection.execute(sql, parameters).fetchall()

    def get_articles(self, feed, *, now, ttl, target_lang=None):
        rows = self._select("""
            SELECT articles.payload, translations.payload FROM news_feeds
            LEFT JOIN json_each(news_feeds.article_ids) AS ids ON true
            LEFT JOIN articles ON articles.article_id = ids.value
            LEFT JOIN translations ON translations.article_id = ids.value
                                  AND translations.target_lang = ?
            WHERE news_feeds.feed = ? AND news_feeds.fetched_at > ?
            ORDER BY ids.key
        """, (target_lang, feed, now - ttl))
        if not rows:
            return None
        articles = []
        for payload, translation in rows:
            if payload is None:
                continue
            article = json.loads(payload)
            if target_lang is not None:
                fields = json.loads(translation) if translation else {}
                article.update(title_zh=fields.get('title_zh'), summary_zh=fields.get('summary_zh'),
                               translated=translation is not None)
            articles.append(article)
        return articles

    def get_earnings(self, symbol, *, now, ttl):
        rows = self._select('SELECT payload FROM earnings WHERE symbol = ? AND fetched_at > ?',
                            (symbol, now - ttl))
        return json.loads(rows[0][0]) if rows else None

    def get_article_by_id(self, article_id):
        rows = self._select('SELECT payload FROM articles WHERE article_id = ?', (article_id,))
        return json.loads(rows[0][0]) if rows else None

    def get_translation(self, article_id, target_lang):
        rows = self._select('SELECT payload FROM translations WHERE article_id = ? AND target_lang = ?',
                            (article_id, target_lang))
        return json.loads(rows[0][0]) if rows else None

    def upsert_articles(self, feed, articles, *, fetched_at):
        rows = {}
        for canonical_key, article in articles:
            article_id = article_id_for(canonical_key)
            rows.setdefault(article_id, _dump({**article, 'article_id': article_id}))
        with self._write() as connection:
            connection.executemany("""
                INSERT INTO articles VALUES (?, ?, ?)
                ON CONFLICT(article_id) DO UPDATE SET
                    payload = excluded.payload, fetched_at = excluded.fetched_at
                WHERE excluded.fetched_at >= articles.fetched_at
            """, [(identifier, payload, fetched_at) for identifier, payload in rows.items()])
            connection.execute("""
                INSERT INTO news_feeds VALUES (?, ?, ?)
                ON CONFLICT(feed) DO UPDATE SET
                    article_ids = excluded.article_ids, fetched_at = excluded.fetched_at
                WHERE excluded.fetched_at >= news_feeds.fetched_at
            """, (feed, _dump(list(rows)), fetched_at))

    def upsert_earnings(self, symbol, events, *, fetched_at):
        with self._write() as connection:
            connection.execute("""
                INSERT INTO earnings VALUES (?, ?, ?)
                ON CONFLICT(symbol) DO UPDATE SET
                    payload = excluded.payload, fetched_at = excluded.fetched_at
                WHERE excluded.fetched_at >= earnings.fetched_at
            """, (symbol, _dump(events), fetched_at))

    def save_translation(self, article_id, target_lang, translation):
        with self._write() as connection:
            connection.execute("""
                INSERT INTO translations VALUES (?, ?, ?)
                ON CONFLICT(article_id, target_lang) DO NOTHING
            """, (article_id, target_lang, _dump(translation)))

    def check_and_increment_daily_quota(self, day, cap):
        if cap <= 0:
            return False
        with self._write() as connection:
            cursor = connection.execute("""
                INSERT INTO translate_usage VALUES (?, 1)
                ON CONFLICT(day) DO UPDATE SET used = used + 1 WHERE used < ?
            """, (day, cap))
            return cursor.rowcount == 1

    def refund_daily_quota(self, day):
        with self._write() as connection:
            connection.execute('UPDATE translate_usage SET used = used - 1 WHERE day = ? AND used > 0',
                               (day,))
