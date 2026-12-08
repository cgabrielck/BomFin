"""Local knowledge documents and read-only research retrieval."""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
import unicodedata
from collections.abc import Iterable, Mapping
from datetime import date, datetime, time, timezone
from functools import cached_property
from hashlib import sha256
from pathlib import Path
from threading import RLock
from typing import TYPE_CHECKING, Annotated
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import (
    BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, TypeAdapter,
    computed_field, field_serializer, field_validator, model_validator,
)

from gabfin.contracts.research import EvidenceItem

if TYPE_CHECKING:
    from gabfin.research.wiki import WikiStore


_MAX_SUMMARY = 220
_MAX_BODY = 1_500
_MAX_RESULTS = 5
_TITLE = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=300)]
_LABEL = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=100)]
_TEXT = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1)]
_SLUG = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=100)]
_VIDEO_ID = Annotated[str, StringConstraints(strict=True, pattern=r"^[A-Za-z0-9_-]{11}$")]
_SOURCE_URL = Annotated[str, StringConstraints(
    strict=True, strip_whitespace=True, min_length=8, max_length=500, pattern=r"^https?://[^\s<>\"']+$",
)]
_HTTP_URL = TypeAdapter(HttpUrl)
_CATEGORY_DIRECTORY = re.compile(r"\d{2}-[a-z0-9-]+")
_HAN_RANGE = r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]"
_HAN = re.compile(_HAN_RANGE)
_HAN_GAP = re.compile(rf"(?<={_HAN_RANGE})[\W_]+(?={_HAN_RANGE})")
_NOTE_SUMMARY = re.compile(r"^##[ \t]+核心重點摘要[^\n]*\n+(.*?)(?=^##[ \t]|\Z)", re.M | re.S)
_FRONTMATTER = re.compile(r"\A---[ \t]*\n(.*?)^---[ \t]*\n(.*)\Z", re.M | re.S)


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _frontmatter_mapping(text: str) -> Mapping[str, object]:
    try:
        import yaml
    except ImportError:
        # The producer writes flat YAML with JSON-compatible quoted values and inline tags.
        fields: dict[str, object] = {}
        for line in text.splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            key, sep, value = line.partition(":")
            if not sep or not re.fullmatch(r"[a-z_]+", key) or key in fields:
                raise ValueError("Invalid episode frontmatter")
            value = value.lstrip()
            if value.startswith(('"', "[")):
                try:
                    parsed, end = json.JSONDecoder().raw_decode(value)
                except json.JSONDecodeError as exc:
                    raise ValueError("Invalid episode frontmatter value") from exc
                tail = value[end:].strip()
                if tail and not tail.startswith("#"):
                    raise ValueError("Invalid episode frontmatter value")
                fields[key] = parsed
            else:
                value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
                fields[key] = int(value) if re.fullmatch(r"[0-9]+", value) else value
        return fields

    try:
        fields = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError("Invalid episode frontmatter") from exc
    if not isinstance(fields, Mapping):
        raise ValueError("Episode frontmatter must be a mapping")
    return fields


class EpisodeNoteMeta(BaseModel):
    """Validated metadata from a categorized episode Markdown file."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    video_id: _VIDEO_ID
    youtuber: _SLUG
    channel: _LABEL
    title: _TITLE
    url: HttpUrl
    published_at: date
    duration_seconds: Annotated[int, Field(strict=True, ge=0)]
    language: _LABEL
    transcript_source: _LABEL
    category: _SLUG
    tags: tuple[_LABEL, ...]
    raw_transcript_path: _TEXT
    verification_status: _LABEL

    @field_validator("published_at", mode="before")
    @classmethod
    def _date_only(cls, value: object) -> object:
        if type(value) is date or (isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)):
            return value
        raise ValueError("Expected a publication date in YYYY-MM-DD format")

    @field_validator("url")
    @classmethod
    def _public_url(cls, value: HttpUrl) -> HttpUrl:
        if value.username is not None or value.password is not None:
            raise ValueError("Source URL cannot contain credentials")
        return value


class EpisodeNote(BaseModel):
    """Full source note kept in the index, with separately bounded tool views."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    meta: EpisodeNoteMeta
    body: _TEXT

    @classmethod
    def from_markdown(cls, text: str) -> EpisodeNote:
        normalized = text.removeprefix("\ufeff").replace("\r\n", "\n")
        match = _FRONTMATTER.fullmatch(normalized)
        if match is None:
            raise ValueError("Expected episode YAML frontmatter followed by Markdown")
        frontmatter, body = match.groups()
        return cls(meta=EpisodeNoteMeta.model_validate(_frontmatter_mapping(frontmatter)), body=body)

    @property
    def doc_id(self) -> str:
        return f"episode:{self.meta.youtuber}:{self.meta.video_id}"

    @cached_property
    def summary(self) -> str:
        section = _NOTE_SUMMARY.search(self.body)
        text = section[1].strip() if section else self.body
        return next((line.strip() for line in text.splitlines() if line.strip()), self.meta.title)

    @cached_property
    def content_hash(self) -> str:
        return sha256(_json(self.model_dump(mode="json")).encode("utf-8")).hexdigest()

    @cached_property
    def evidence_id(self) -> UUID:
        return uuid5(NAMESPACE_URL, f"gabfin:playbook:{self.doc_id}:{self.content_hash}")

    def as_evidence_item(self, available_at: datetime) -> EvidenceItem:
        return EvidenceItem(
            schema_version="1.0",
            evidence_id=self.evidence_id,
            url=self.meta.url,
            artifact_id=None,
            publisher=self.meta.youtuber,
            original_firm=None,
            published_at=datetime.combine(self.meta.published_at, time.min, tzinfo=timezone.utc),
            first_seen_at=available_at,
            available_at=available_at,
            content_hash=self.content_hash,
            license_tag="youtube-reference",
        )


class RuleCard(BaseModel):
    """An atomic, content-versioned research rule."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    card_id: Annotated[str, StringConstraints(
        strict=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$", max_length=150,
    )]
    youtuber: _SLUG
    category: _SLUG
    title: _TITLE
    summary: _TEXT
    body: Annotated[str, StringConstraints(
        strict=True, strip_whitespace=True, min_length=1, max_length=_MAX_BODY,
    )]
    trigger_tags: tuple[_LABEL, ...] = ()
    red_flags: tuple[_TEXT, ...] = ()
    source_video_ids: Annotated[tuple[_VIDEO_ID, ...], Field(max_length=20)] = ()
    source_urls: Annotated[tuple[_SOURCE_URL, ...], Field(max_length=20)] = ()
    verification_status: _LABEL

    @model_validator(mode="wrap")
    @classmethod
    def _check_serialized_ids(cls, value, handler):
        # Normal JSON dumps include these computed fields. Accept them only
        # when they match the validated content; all other extras still fail.
        if not isinstance(value, Mapping) or not {"content_hash", "evidence_id"} <= value.keys():
            return handler(value)
        fields = dict(value)
        digest, evidence_id = fields.pop("content_hash"), fields.pop("evidence_id")
        card = handler(fields)
        if digest != card.content_hash or str(evidence_id) != str(card.evidence_id):
            raise ValueError("Serialized RuleCard identifiers do not match its content")
        return card

    @model_validator(mode="after")
    def _require_sources(self):
        if not (self.source_video_ids or self.source_urls):
            raise ValueError("At least one source video ID or URL is required")
        for url in self.source_urls:
            _HTTP_URL.validate_python(url)
        merged = tuple(dict.fromkeys((*self._youtube_urls(), *self.source_urls)))
        object.__setattr__(self, "source_urls", merged)
        return self

    def _youtube_urls(self) -> tuple[str, ...]:
        return tuple(f"https://www.youtube.com/watch?v={video_id}" for video_id in self.source_video_ids)

    @field_serializer("source_urls")
    def _serialize_source_urls(self, urls: tuple[str, ...]) -> tuple[str, ...]:
        # Store only URLs that aren't already represented by a video ID.
        derived = set(self._youtube_urls())
        return tuple(url for url in urls if url not in derived)

    @field_validator("card_id")
    @classmethod
    def _separate_episode_ids(cls, value: str) -> str:
        if value.startswith("episode:"):
            raise ValueError("Card ID uses the reserved episode namespace")
        return value

    @computed_field
    @property
    def content_hash(self) -> str:
        payload = self.model_dump(mode="json", round_trip=True)
        if not payload["source_urls"]:
            # Keep existing video-only evidence IDs stable across reindexing.
            del payload["source_urls"]
        return sha256(_json(payload).encode("utf-8")).hexdigest()

    @computed_field
    @property
    def evidence_id(self) -> UUID:
        return uuid5(NAMESPACE_URL, f"gabfin:playbook:card:{self.card_id}:{self.content_hash}")

    def as_evidence_item(self, available_at: datetime) -> EvidenceItem:
        return EvidenceItem(
            schema_version="1.0",
            evidence_id=self.evidence_id,
            url=self.source_urls[0],
            artifact_id=None,
            publisher=self.youtuber,
            original_firm=None,
            published_at=None,
            first_seen_at=available_at,
            available_at=available_at,
            content_hash=self.content_hash,
            license_tag="youtube-reference" if self.source_video_ids else "external-reference",
        )


_ROLE_CATEGORIES = {
    "discovery": frozenset({"05", "05-market-regime-breadth"}),
    "technical": frozenset({"01", "01-stock-selection", "02", "02-chart-patterns-vcp",
                           "03", "03-entry-exit-execution"}),
    "portfolio": frozenset({"04", "04-risk-position-sizing"}),
    "postmortem": frozenset({"06", "06-mindset-postmortem"}),
}
_CHECKLIST_TRIGGERS = {
    "stage2_passed": ({"stage2_passed", "stage2_pass"}, {"stage2_failed", "stage2_fail"}),
    "vcp_tight": ({"vcp_tight"}, {"vcp_loose", "vcp_not_tight"}),
    "volume_dry_up": ({"volume_dry_up", "volume_dry"}, {"volume_not_dry"}),
    "extended_from_pivot": (
        {"extended_from_pivot", "extended", "anti_chase", "no_chase", "avoid_chasing", "勿追高"},
        {"not_extended", "not_extended_from_pivot"},
    ),
}
_REGIME_TRIGGERS = (
    {"bear", "bearish", "bear_market", "market_regime_bearish", "risk_off", "weak",
     "market_weak", "熊市", "sit_out", "progressive_exposure"},
    {"bull", "bullish", "bull_market", "market_regime_bullish", "risk_on", "strong", "牛市"},
    {"neutral", "sideways", "choppy", "market_regime_neutral", "震盪"},
)


def _trigger_key(value: str) -> str:
    return re.sub(r"[\s:-]+", "_", value.strip().casefold())


def _check_passed(value: object) -> bool | None:
    if isinstance(value, Mapping):
        value = value.get("status")
    if value is True or value == "pass":
        return True
    if value is False or value == "fail":
        return False
    return None


def select_relevant_cards(
    checklist: Mapping[str, object], cards: Iterable[RuleCard], *, max_cards: int = 4,
) -> tuple[RuleCard, ...]:
    """Route cards by role and explicit Layer-0 status, with a compact JSON budget."""
    if type(max_cards) is not int or max_cards < 0:
        raise ValueError("max_cards must be a non-negative integer")
    role = checklist.get("role")
    categories = _ROLE_CATEGORIES.get(role) if isinstance(role, str) else None
    if not categories or max_cards == 0:
        return ()

    signals: list[tuple[set[str], set[str], int]] = []
    for key, (positive, negative) in _CHECKLIST_TRIGGERS.items():
        status = _check_passed(checklist.get(key))
        active = positive if status is True else negative if status is False else set()
        weight = 10 if key == "extended_from_pivot" and status is True else 1
        signals.append((positive | negative, active, weight))

    regime = checklist.get("market_regime")
    regime_key = _trigger_key(regime) if isinstance(regime, str) else ""
    regime_tags = next((group for group in _REGIME_TRIGGERS if regime_key in group), set())
    signals.append((set().union(*_REGIME_TRIGGERS), regime_tags, 4))

    candidates = []
    for card in cards:
        if card.category not in categories:
            continue
        triggers = {_trigger_key(tag) for tag in card.trigger_tags}
        if any(triggers & known and not triggers & active for known, active, _ in signals):
            continue
        hints = triggers | {_trigger_key(flag) for flag in (*card.red_flags, card.card_id)}
        score = sum(weight for _, active, weight in signals if hints & active)
        candidates.append((-score, card.card_id, card.content_hash, card))

    selected: dict[str, RuleCard] = {}
    size = 2  # JSON array brackets
    for _, card_id, _, card in sorted(candidates, key=lambda candidate: candidate[:3]):
        if card_id in selected:
            continue
        added_size = len(_json(card.model_dump(mode="json"))) + bool(selected)
        if size + added_size > 4_500:
            continue
        selected[card_id] = card
        size += added_size
        if len(selected) == min(max_cards, 4):
            break
    return tuple(selected.values())


def _fts_text(text: str) -> str:
    # unicode61 indexes adjacent Han characters as a word. Give each character
    # a token so an FTS phrase can match even a two-character term in prose.
    normalized = unicodedata.normalize("NFKC", text)
    # unicode61 drops punctuation. A private-use token keeps separated
    # characters from matching a contiguous Chinese phrase.
    normalized = _HAN_GAP.sub(" \ue000 ", normalized)
    return _HAN.sub(r" \g<0> ", normalized).strip()


_SCHEMA = """
CREATE TABLE IF NOT EXISTS playbook_documents(
    doc_id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    youtuber TEXT NOT NULL,
    category TEXT NOT NULL,
    tags TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    verification_status TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS playbook_fts
    USING fts5(title, tags, summary, body, tokenize='unicode61');
"""


def _load_episodes(root: Path) -> Iterable[tuple[str, EpisodeNote]]:
    if not root.is_dir():
        raise NotADirectoryError(root)
    for path in sorted(root.rglob("*.md")):
        if not _CATEGORY_DIRECTORY.fullmatch(path.parent.name):
            continue
        try:
            note = EpisodeNote.from_markdown(path.read_text(encoding="utf-8-sig"))
            if note.meta.category != path.parent.name or note.meta.youtuber != path.parent.parent.name:
                raise ValueError("Episode classification differs from directory")
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
        yield note.doc_id, note


def _load_cards(root: Path) -> Iterable[tuple[str, RuleCard]]:
    if not root.is_dir():
        raise NotADirectoryError(root)
    for path in sorted(root.rglob("*.json")):
        try:
            source = json.loads(path.read_text(encoding="utf-8-sig"))
            for fields in source if isinstance(source, list) else (source,):
                card = RuleCard.model_validate(fields)
                yield card.card_id, card
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc


def _delete_document(db: sqlite3.Connection, rowid: int) -> None:
    db.execute("DELETE FROM playbook_fts WHERE rowid=?", (rowid,))
    db.execute("DELETE FROM playbook_documents WHERE rowid=?", (rowid,))


def _insert_document(
    db: sqlite3.Connection, kind: str, doc_id: str, document: EpisodeNote | RuleCard, digest: str,
) -> None:
    if isinstance(document, EpisodeNote):
        meta = document.meta
        tags = meta.tags
        keywords = tags
    else:
        meta = document
        tags = document.trigger_tags
        keywords = (*tags, *document.red_flags)
    cursor = db.execute(
        """INSERT INTO playbook_documents
           (doc_id, kind, youtuber, category, tags, title, summary,
            verification_status, evidence_id, content_hash, payload)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (doc_id, kind, meta.youtuber, meta.category, _json([tag.casefold() for tag in tags]),
         meta.title, document.summary[:_MAX_SUMMARY], meta.verification_status,
         str(document.evidence_id), digest, document.model_dump_json(round_trip=True)),
    )
    db.execute(
        "INSERT INTO playbook_fts(rowid,title,tags,summary,body) VALUES (?, ?, ?, ?, ?)",
        (cursor.lastrowid, _fts_text(meta.title), _fts_text(" ".join(keywords)),
         _fts_text(document.summary), _fts_text(document.body)),
    )


class PlaybookIndex:
    """SQLite FTS5 index owned by a trusted local caller."""

    def __init__(self, path: str | Path = ":memory:"):
        self._lock = RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        try:
            self._db.executescript(_SCHEMA)
        except sqlite3.Error:
            self._db.close()
            raise

    def __enter__(self) -> PlaybookIndex:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def sync_directory(self, notes_root: str | Path, cards_root: str | Path | None = None) -> int:
        """Reconcile source directories atomically and count insertions and changes.

        Cards are supplied as JSON objects or arrays of objects. Omitting
        cards_root keeps the last indexed card set. Empty roots clear their
        respective sets.
        """
        with self._lock, self._db as db:
            db.execute("BEGIN IMMEDIATE")
            changed = self._sync_documents(db, "episode", _load_episodes(Path(notes_root)))
            if cards_root is not None:
                changed += self._sync_documents(db, "card", _load_cards(Path(cards_root)))
            return changed

    @staticmethod
    def _sync_documents(
        db: sqlite3.Connection, kind: str, entries: Iterable[tuple[str, EpisodeNote | RuleCard]],
    ) -> int:
        existing = {
            row["doc_id"]: row for row in db.execute(
                "SELECT rowid, doc_id, content_hash FROM playbook_documents WHERE kind=?", (kind,)
            )
        }
        seen: set[str] = set()
        changed = 0
        for doc_id, document in entries:
            if doc_id in seen:
                raise ValueError(f"Duplicate playbook document ID {doc_id}")
            seen.add(doc_id)
            current = existing.pop(doc_id, None)
            digest = document.content_hash
            if current is not None:
                if current["content_hash"] == digest:
                    continue
                _delete_document(db, current["rowid"])
            _insert_document(db, kind, doc_id, document, digest)
            changed += 1
        for row in existing.values():
            _delete_document(db, row["rowid"])
        return changed

    def read(self, doc_id: str) -> EpisodeNote | RuleCard:
        """Return a source document to a trusted Python caller."""
        if not isinstance(doc_id, str) or not 1 <= len(doc_id) <= 150:
            raise ValueError("Invalid playbook document ID")
        with self._lock:
            row = self._db.execute(
                "SELECT kind, payload FROM playbook_documents WHERE doc_id=?", (doc_id,),
            ).fetchone()
        if row is None:
            raise LookupError("Playbook document not found")
        model = RuleCard if row["kind"] == "card" else EpisodeNote
        return model.model_validate_json(row["payload"])

    def cards(self) -> tuple[RuleCard, ...]:
        """Load the atomic card set for Layer-1 routing."""
        with self._lock:
            rows = self._db.execute(
                "SELECT payload FROM playbook_documents WHERE kind='card' ORDER BY doc_id"
            ).fetchall()
        return tuple(RuleCard.model_validate_json(row["payload"]) for row in rows)


    def search(
        self, query: str, *, youtuber: str | None = None, category: str | None = None,
        tag: str | None = None, limit: int = _MAX_RESULTS,
    ) -> tuple[dict[str, str], ...]:
        """Return ranked metadata for a literal FTS phrase and exact field filters."""
        if type(limit) is not int or limit < 1:
            raise ValueError("Playbook limit must be a positive integer")
        if not isinstance(query, str) or len(query) > 256:
            raise ValueError("Playbook query must be text within 256 characters")
        query = _fts_text(query)
        if not query or not any(character.isalnum() for character in query):
            return ()

        # Quote user text as a literal phrase. FTS operators never reach MATCH.
        clauses = ["playbook_fts MATCH ?"]
        params: list[str | int] = ['"' + query.replace('"', '""') + '"']
        for column, value in (("youtuber", youtuber), ("category", category)):
            if value is not None:
                clauses.append(f"d.{column} = ?")
                params.append(value.casefold())
        if tag is not None:
            clauses.append("EXISTS (SELECT 1 FROM json_each(d.tags) AS tag WHERE tag.value = ?)")
            params.append(tag.casefold())
        params.append(min(limit, _MAX_RESULTS))
        with self._lock:
            rows = self._db.execute(
                """SELECT d.doc_id, d.kind, d.title, d.youtuber, d.category, d.summary,
                          d.evidence_id, d.verification_status
                   FROM playbook_fts JOIN playbook_documents AS d ON d.rowid = playbook_fts.rowid
                   WHERE """ + " AND ".join(clauses) +
                " ORDER BY bm25(playbook_fts, 5, 3, 2, 1), d.doc_id LIMIT ?",
                params,
            ).fetchall()
        return tuple(
            {("card_id" if row["kind"] == "card" else "doc_id"): row["doc_id"],
             **{key: row[key] for key in ("title", "youtuber", "category", "summary",
                                         "evidence_id", "verification_status")}}
            for row in rows
        )

    def evidence_ids_for_snapshot(self, doc_ids: Iterable[str] | None = None) -> frozenset[str]:
        """Return evidence UUID strings for Harness.register_snapshot."""
        sql = "SELECT evidence_id FROM playbook_documents"
        params: tuple[str, ...] = ()
        if doc_ids is not None:
            sql += " WHERE doc_id IN (SELECT value FROM json_each(?))"
            params = (_json(list(doc_ids)),)
        with self._lock:
            return frozenset(row[0] for row in self._db.execute(sql, params))



class PlaybookTools:
    """The bounded, read-only interface exposed to a research tool whitelist."""

    def __init__(self, index: PlaybookIndex):
        self._index = index

    def search_playbooks(
        self, query: str, youtuber: str | None = None,
        category: str | None = None, limit: int = _MAX_RESULTS,
    ) -> tuple[dict[str, str], ...]:
        return self._index.search(query, youtuber=youtuber, category=category, limit=limit)


    def read_playbook_card(self, doc_id: str) -> dict[str, str | list[str]]:
        document = self._index.read(doc_id)
        if isinstance(document, EpisodeNote):
            metadata = document.meta
            source_urls = [str(metadata.url)]
            id_key = "doc_id"
        else:
            metadata = document
            source_urls = list(document.source_urls)
            id_key = "card_id"
        return {
            id_key: doc_id,
            "title": metadata.title,
            "youtuber": metadata.youtuber,
            "category": metadata.category,
            "body": document.body[:_MAX_BODY],
            "evidence_id": str(document.evidence_id),
            "content_hash": document.content_hash,
            "source_urls": source_urls,
            "verification_status": metadata.verification_status,
        }

    def evidence_ids_for_snapshot(self, doc_ids: Iterable[str] | None = None) -> frozenset[str]:
        return self._index.evidence_ids_for_snapshot(doc_ids)

    def mapping(self):
        """Bind the two named async callbacks used by ResearchRuntime dispatch."""

        def bind(handler):
            async def call(arguments):
                if not isinstance(arguments, dict):
                    raise ValueError("Playbook tool arguments must be an object")
                try:
                    return await asyncio.to_thread(handler, **arguments)
                except TypeError as exc:
                    raise ValueError("Invalid playbook tool arguments") from exc

            return call

        return {"search_playbooks": bind(self.search_playbooks),
                "read_playbook_card": bind(self.read_playbook_card)}


def export_card_to_wiki(
    wiki_store: WikiStore, card: RuleCard, *, owner: UUID | str, account: str, available_at: datetime,
) -> str:
    """Append the research-only card revision to the owner's Wiki."""
    evidence = card.as_evidence_item(available_at)
    page = {
        "topic": card.category,
        "claim": card.body,
        "supporting": [str(evidence.evidence_id)],
        "counter": [],
        "versions": {
            "playbook_card_id": card.card_id,
            "content_hash": evidence.content_hash,
            "source_urls": list(card.source_urls),
            "verification_status": card.verification_status,
            "execution_authority": "none",
        },
    }
    return wiki_store.append(
        owner=owner, account=account, page=page, available_at=evidence.available_at,
        idempotency_key=f"playbook:{evidence.evidence_id}",
    )
