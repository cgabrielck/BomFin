"""Causal enrichment through frozen snapshots and their read-only model view."""
import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from uuid import uuid4

import pytest

from gabfin.contracts.market import Timeframe
from gabfin.indicators.inputs import PriceBar
from gabfin.research.capture import SnapshotCapture
from gabfin.research.store import ResearchStore
from gabfin.research.tools import SnapshotTools, model_context


AS_OF = datetime(2026, 11, 27, 2, tzinfo=timezone.utc)
DAILY = Timeframe(count=1, unit='trading_day')


def test_model_view_bounds_and_copies_enrichment():
    articles = [{'title': str(i)} for i in range(12)]
    cards = [{'card_id': str(i)} for i in range(8)]
    alert = {'next_date': '2026-12-01'}
    context = {
        'news_digest': articles, 'playbook_cards': cards,
        'news_context': {'articles': articles, 'earnings_alert': alert},
        'earnings_alert': alert, 'swing_analysis': {'close': '123'},
        'volume_profile': {'poc_price': '122'}, 'market_breadth': {'regime': 'neutral'},
        'instrument_metadata': {'symbol': 'AAPL'},
        'indicators': [{'points': list(range(25))}],
    }
    view = model_context(context)
    assert view['news_digest'] == view['news_context']['articles'] == articles[-10:]
    assert view['playbook_cards'] == cards[:6]
    assert view['indicators'][0]['points'] == list(range(5, 25))
    tools = SnapshotTools(context).mapping()
    for tool, field in {
        'read_swing_analysis': 'swing_analysis', 'read_news_context': 'news_context',
        'read_market_breadth': 'market_breadth', 'read_playbooks': 'playbook_cards',
    }.items():
        read = asyncio.run(tools[tool]({}))
        assert read == view[field]
        read.clear()
        assert asyncio.run(tools[tool]({})) == view[field]
    view['news_context']['earnings_alert'].clear()
    view['instrument_metadata'].clear()
    view['volume_profile'].clear()
    assert context['earnings_alert'] == {'next_date': '2026-12-01'}
    assert context['instrument_metadata'] == {'symbol': 'AAPL'}
    assert context['volume_profile'] == {'poc_price': '122'}

class _Bars:
    def __init__(self, rows=(), coverage='unknown'):
        self.rows = rows
        self.coverage = coverage

    def bars(self, instrument_id, timeframe):
        return self.rows

    def coverage_of(self, timeframe):
        return self.coverage


def _bar(event_at, close, *, volume=100):
    price = Decimal(close)
    return PriceBar(event_at=event_at, open=price, high=price + 1,
                    low=price - 1, close=price, volume=Decimal(volume))


def _capture(store, rows=(), **sources):
    return SnapshotCapture(store, bars=_Bars(rows), **sources).capture(
        instrument_id=uuid4(), symbol='AAPL', timeframe=DAILY, as_of=AS_OF,
    )


def test_swing_and_volume_use_finalized_unique_ny_bars(tmp_path):
    last = AS_OF - timedelta(hours=4)
    stock = [_bar(last - timedelta(days=259 - i), 100 + i) for i in range(260)]
    spy = [_bar(bar.event_at - timedelta(hours=2), 500) for bar in stock]
    store = ResearchStore(tmp_path / 'research.sqlite')
    baseline = _capture(store, stock, spy_bars=spy)['context']
    result = _capture(store, [
        _bar(last - timedelta(hours=1), 999, volume=100_000), *reversed(stock),
        _bar(AS_OF - timedelta(minutes=1), 1000, volume=100_000),
        _bar(AS_OF + timedelta(days=1), 1200, volume=100_000),
    ], spy_bars=[
        *spy, _bar(AS_OF - timedelta(minutes=1), 9000),
        _bar(AS_OF + timedelta(days=1), 9000),
    ])
    context = result['context']
    swing = context['swing_analysis']
    profile = context['volume_profile']
    assert swing['as_of'] == '2026-11-26'
    assert swing['close'] == '359'
    assert Decimal(swing['rs_vs_spy']) > 0
    assert Decimal(swing['sma_200']) == Decimal('259.5')
    assert profile['window_days'] == 60
    assert Decimal('299') <= Decimal(profile['poc_price']) <= Decimal('360')
    assert len(profile['hvn_zones']) <= 4 and len(profile['lvn_zones']) <= 4
    for field, evidence in [('swing_analysis', swing), ('volume_profile', profile)]:
        assert evidence['evidence_id'] in store.evidence_ids(result['snapshot_id'])
        assert {key: value for key, value in evidence.items() if key != 'evidence_id'} == {
            key: value for key, value in baseline[field].items() if key != 'evidence_id'
        }


def test_degenerate_swing_rows_leave_snapshot_available(tmp_path):
    last = AS_OF - timedelta(hours=4)
    rows = [_bar(last - timedelta(days=i), 0) for i in range(6)]
    store = ResearchStore(tmp_path / 'degenerate.sqlite')
    context = _capture(store, rows)['context']
    assert len(context['bars']) == 6
    assert context.get('swing_analysis') is None
    assert context.get('volume_profile') is None


def test_news_uses_publication_instant_and_latest_ten(tmp_path):
    store = ResearchStore(tmp_path / 'news.sqlite')
    calls = []

    def news(symbol):
        calls.append(symbol)
        articles = [{
            'title': str(i), 'publisher': ' Publisher ', 'published_et_date': '2099-01-01',
            'published_at': (AS_OF - timedelta(minutes=i)).astimezone(
                timezone(timedelta(hours=-5))).isoformat(),
            'summary': 'x' * 400, 'untrusted_field': {'as_of': '2099-01-01'},
        } for i in range(11)]
        return {'articles': [*articles, {}, {'published_at': 'invalid'},
                             {'published_at': '2026-11-27'},
                             {'published_at': '0001-01-01T00:00:00+01:00'},
                             {'published_at': '2026-11-26T02:00:00'},
                             {'published_at': '2026-11-27T02:01:00Z'}]}

    snapshot = _capture(store, news=news)
    context = snapshot['context']
    assert calls == ['AAPL']
    assert context['news_context']['articles'] == context['news_digest']
    assert [row['title'] for row in context['news_digest']] == [str(i) for i in range(9, -1, -1)]
    for article in context['news_digest']:
        assert article.keys() == {'title', 'publisher', 'published_at', 'published_et_date',
                                  'summary', 'evidence_id'}
        assert article['published_et_date'] == '2026-11-26'
        assert article['publisher'] == 'Publisher'
        assert article['summary'] == 'x' * 300
        assert article['evidence_id'] in store.evidence_ids(snapshot['snapshot_id'])


@pytest.mark.parametrize('clock_delta', [-301, 301])
def test_earnings_reader_is_suppressed_outside_live_window(tmp_path, clock_delta):
    def earnings(symbol):
        pytest.fail('Historical or displaced snapshots must never query live earnings')

    store = ResearchStore(tmp_path / 'historical.sqlite')
    snapshot = _capture(store, news=lambda: [], earnings=earnings,
                        clock=lambda: AS_OF + timedelta(seconds=clock_delta))
    assert snapshot['context']['earnings_alert'] is None
    assert snapshot['context']['news_context']['earnings_alert'] is None
    assert 'earnings_unavailable_historical_cutoff' in snapshot['data_quality']


@pytest.mark.parametrize('next_date', ['2026-11-26', '2026-11-27', '2026-12-02'])
def test_live_earnings_keeps_only_the_upcoming_alert(tmp_path, next_date):
    store = ResearchStore(tmp_path / 'live.sqlite')
    calls = []

    def earnings(symbol):
        calls.append(symbol)
        return {'symbol': symbol, 'configured': True, 'next_date': next_date,
                'days_to_earnings': 3, 'earnings_risk_flag': True, 'notice': 'Upcoming',
                'epsActual': 1, 'revenueActual': 2, 'events': [{'date': '2026-12-02'}]}

    snapshot = _capture(store, earnings=earnings, clock=lambda: AS_OF + timedelta(seconds=300))
    context = snapshot['context']
    alert = context['earnings_alert']
    assert calls == ['AAPL']
    assert context['news_context']['earnings_alert'] == alert
    if next_date < '2026-11-27':
        assert alert is None
    else:
        assert store.get_snapshot(snapshot['snapshot_id'])['context']['earnings_alert'] == alert
        assert alert == {'symbol': 'AAPL', 'configured': True, 'next_date': next_date,
                         'days_to_earnings': 3, 'earnings_risk_flag': True, 'notice': 'Upcoming',
                         'evidence_id': alert['evidence_id']}
        assert alert['evidence_id'] in store.evidence_ids(snapshot['snapshot_id'])


def test_breadth_and_instrument_metadata_are_sanitized(tmp_path):
    store = ResearchStore(tmp_path / 'context.sqlite')
    calls = []

    def breadth(cutoff):
        calls.append(cutoff)
        return {'cutoff_day': '2026-11-26', 'exposure_cap': 50, 'regime': 'selective',
                'degraded': False, 'track_b': {'sector_pct_above_sma50': '63'},
                'track_a': {'SPY': {'above_sma200': True}},
                'missing_symbols': ['RSP'], 'unrelated': 'discard'}

    snapshot = _capture(store, breadth=breadth, instrument_metadata={
        'symbol': 'AAPL', 'name': ' Apple Inc. ', 'primary_exchange': 'XNAS',
        'market_cap': Decimal('50000'), 'description': 'd' * 501,
        'evidence_id': 'untrusted', 'arbitrary': {'private': 'discard'},
    })
    assert calls == [AS_OF]
    context = snapshot['context']
    assert context['market_breadth'] == {
        'exposure_cap': 50, 'regime': 'selective', 'degraded': False,
        'sector_pct_above_sma50': '63', 'track_a': {'SPY': {'above_sma200': True}},
        'missing_symbols': ['RSP'], 'evidence_id': context['market_breadth']['evidence_id'],
    }
    assert context['instrument_metadata'] == {
        'symbol': 'AAPL', 'name': 'Apple Inc.', 'primary_exchange': 'XNAS',
        'market_cap': '50000', 'description': 'd' * 500,
        'evidence_id': context['instrument_metadata']['evidence_id'],
    }
    assert {context['market_breadth']['evidence_id'], context['instrument_metadata']['evidence_id']} <= (
        store.evidence_ids(snapshot['snapshot_id'])
    )


@pytest.mark.parametrize('future', [
    {'track_a': {'SPY': {'as_of': '2026-11-27T02:01:00Z'}}},
    {'cutoff_day': '2026-11-27'},
])
def test_breadth_from_after_the_cutoff_is_unavailable(tmp_path, future):
    store = ResearchStore(tmp_path / 'future-breadth.sqlite')
    snapshot = _capture(store, breadth=lambda: {'exposure_cap': 100, **future})
    assert snapshot['context']['market_breadth'] is None


def test_playbooks_use_frozen_swing_and_breadth_signals_with_registered_evidence(tmp_path):
    from gabfin.research.playbooks import PlaybookIndex

    def card(card_id, category, tags=()):
        return {
            'card_id': card_id, 'youtuber': 'fixture', 'category': category,
            'title': card_id, 'summary': 's' * 250, 'body': 'One research rule.',
            'trigger_tags': tags, 'verification_status': 'reviewed',
            'source_urls': ['https://example.test/rule'],
        }

    cards = tmp_path / 'cards'
    cards.mkdir()
    (tmp_path / 'notes').mkdir()
    (cards / 'rules.json').write_text(json.dumps([
        card('stage2-fail', '01', ('stage2_failed',)),
        card('stage2-pass', '01', ('stage2_passed',)),
        *(card(f'technical-{i}', '02') for i in range(3)),
        card('risk-on', '05', ('risk_on',)),
        card('risk-off', '05', ('risk_off',)),
        card('sizing', '04'),
        card('postmortem', '06'),
    ]), encoding='utf-8')

    last = AS_OF - timedelta(hours=4)
    stock = [_bar(last - timedelta(days=259 - i), 100 + i) for i in range(260)]
    spy = [_bar(row.event_at, 500) for row in stock]
    store = ResearchStore(tmp_path / 'playbooks.sqlite')
    with PlaybookIndex() as index:
        index.sync_directory(tmp_path / 'notes', cards)
        result = _capture(store, stock, spy_bars=spy, playbooks=index,
                          breadth=lambda: {'regime': 'risk_on'})
        context = result['context']
        assert context['swing_analysis']['stage2_pass'] is True
        frozen = context['playbook_cards']
        assert [row['card_id'] for row in frozen] == [
            'stage2-pass', 'technical-0', 'technical-1', 'technical-2', 'risk-on', 'sizing',
        ]
        for entry in frozen:
            card_rule = index.read(entry['card_id'])
            assert entry['summary'] == 's' * 240
            assert entry['source_urls'] == ['https://example.test/rule']
            assert entry['content_hash'] == card_rule.content_hash
            assert entry['evidence_id'] == str(card_rule.evidence_id)
            assert entry['evidence_id'] in store.evidence_ids(result['snapshot_id'])


def test_context_budget_preserves_latest_evidence_and_news_alias(tmp_path):
    class SmallStore(ResearchStore):
        MAX_CONTEXT_ITEMS = 650

    last = AS_OF - timedelta(hours=4)
    rows = [_bar(last - timedelta(days=79 - i), 100 + i) for i in range(80)]
    articles = [{'title': str(i), 'published_at': (AS_OF - timedelta(minutes=9 - i)).isoformat()}
                for i in range(10)]
    store = SmallStore(tmp_path / 'bounded.sqlite')
    result = SnapshotCapture(store, bars=_Bars(rows, coverage='massive'),
                             news=lambda: articles).capture(
        instrument_id=uuid4(), symbol='AAPL', timeframe=DAILY, as_of=AS_OF,
    )
    context = store.get_snapshot(result['snapshot_id'])['context']
    assert 1 <= len(context['bars']) < len(rows)
    assert context['bars'][-1]['close'] == '179'
    assert context['indicators']
    assert all(len(indicator['points']) == 1 for indicator in context['indicators'])
    assert context['news_context']['articles'] == context['news_digest'] == []
    assert context['swing_analysis']['close'] == '179'
    assert 'indicator_history_truncated' in result['data_quality']


def test_directory_capture_wires_local_spy_tape_and_news_service(tmp_path):
    from gabfin.research.directory_capture import DirectoryCapture
    from gabfin.storage.manifest import write_manifest
    from gabfin.storage.tape import build_manifest, manifest_path, new_series, write_partitions
    from gabfin.universe.directory import InstrumentDirectory

    now = datetime.now(timezone.utc)
    calls = []

    class NewsService:
        def company_news(self, symbol):
            calls.append(('news', symbol))
            return {'articles': [{'title': 'News', 'published_at': now.isoformat()}]}

        def earnings(self, symbol):
            calls.append(('earnings', symbol))
            return {'next_date': (now.date() + timedelta(days=1)).isoformat(), 'configured': True}

    def write_tape(root, symbol, prices):
        series = new_series(symbol, DAILY.model_dump(mode='json'), source='massive',
                            venue_coverage='unknown', adjustment='adjusted', retention='rolling_2y')
        rows = [{'event_at': now.replace(hour=21) - timedelta(days=260 - i),
                 'open': price, 'high': price + 1, 'low': price - 1, 'close': price, 'volume': 100}
                for i, price in enumerate(prices)]
        written = write_partitions(root, series, rows, now=now)
        write_manifest(manifest_path(root, written.series),
                       build_manifest(written.series, written.partitions, written_at=now))

    def lookup(symbol):
        pytest.fail(f'Expected the local tape and directory, lookup called for {symbol}')

    directory = InstrumentDirectory(tmp_path / 'directory.sqlite', lookup=lookup)
    identity = uuid4()
    directory.seed('AAPL', identity)
    directory.seed('SPY', uuid4())
    tape, spy_tape = tmp_path / 'tape', tmp_path / 'spy'
    write_tape(tape, 'AAPL', range(100, 360))
    write_tape(spy_tape, 'SPY', [500] * 260)
    store = ResearchStore(tmp_path / 'directory-research.sqlite')
    news = NewsService()
    capture = DirectoryCapture(directory, store, tape, spy_tape_root=spy_tape,
                               news=news, earnings=news.earnings,
                               breadth=lambda cutoff: {'exposure_cap': 50, 'as_of': cutoff})
    context = store.get_snapshot(capture(identity, as_of=now))['context']
    assert context['swing_analysis']['rs_vs_spy'] is not None
    assert context['instrument_metadata']['symbol'] == 'AAPL'
    assert context['news_digest'][0]['title'] == 'News'
    assert context['earnings_alert']['configured'] is True
    assert context['market_breadth']['exposure_cap'] == 50
    assert calls == [('news', 'AAPL'), ('earnings', 'AAPL')]


@pytest.mark.parametrize(('timeframe', 'asset'), [
    (Timeframe(count=1, unit='hour'), 'equity'),
    (DAILY, 'option'),
])
def test_swing_enrichment_requires_daily_equity(tmp_path, timeframe, asset):
    last = AS_OF - timedelta(hours=4)
    bars = _Bars([_bar(last - timedelta(days=i), 100) for i in range(6)])
    store = ResearchStore(tmp_path / 'asset.sqlite')
    snapshot = SnapshotCapture(store, bars=bars, instrument_metadata={'asset_class': asset}).capture(
        instrument_id=uuid4(), symbol='AAPL', timeframe=timeframe, as_of=AS_OF,
    )
    assert snapshot['context'].get('swing_analysis') is None
    assert snapshot['context'].get('volume_profile') is None
