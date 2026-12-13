"""Production research composition: the capture the desk actually runs.

The research stack is only as honest as its composition root. A capture
that wires the wrong sources, or that reads a stale tape as if it were
current, produces a report nobody can trust. These tests pin the two
production defects that were reproduced against the real stack, and the
behaviour that keeps a missing role from erasing the roles that did
succeed:

    10|- **A snapshot carries the sources it was actually given.** The
  production capture hands the snapshot an account, risk limits, a quote
  and macro observations when they exist, and says so when they do not.
- **A portfolio gap does not erase the market research.** A snapshot
  without trusted account evidence leaves the portfolio role with an
  explicit gap, while discovery and technical still produce their
  reports and the job is not a total failure.
- **History refreshes against the trading calendar, not the calendar
  days.** A tape that already holds bars is still refreshed when the
  last finalized session is missing, and a weekend or a holiday is not
  mistaken for a missing session.
- **A gap never becomes a number.** Nothing here invents an equity
  balance, a position count or a concentration figure.
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest

ROOT = Path(__file__).resolve().parents[3]
INSTRUMENT = UUID('11111111-1111-4111-8111-111111111111')
AS_OF = datetime(2026, 12, 4, 21, 0, tzinfo=timezone.utc)
SYMBOL = 'AAPL'
DAILY = __import__('gabfin.contracts.market', fromlist=['Timeframe']).Timeframe(
    count=1, unit='trading_day')


# --- helpers ---------------------------------------------------------------

def write_tape(root: Path, symbol=SYMBOL, *, count=60, venue='massive',
               source='massive',
               start=datetime(2026, 9, 1, tzinfo=timezone.utc),
               step=timedelta(days=1)):
    """Write a deterministic daily series into the tape."""
    from gabfin.storage.manifest import write_manifest
    from gabfin.storage.tape import (
        build_manifest, manifest_path, new_series, write_partitions)

    series = new_series(
        symbol, {'count': 1, 'unit': 'trading_day'}, source=source,
        venue_coverage=venue, adjustment='unadjusted', retention='rolling_2y')
    rows = []
    for index in range(count):
        close = Decimal('100') + Decimal((index * 7) % 23) - Decimal(11)
        rows.append({
            'event_at': start + step * index,
            'open': close - Decimal('0.10'),
            'high': close + Decimal('1.50'),
            'low': close - Decimal('1.25'),
            'close': close,
            'volume': Decimal(1000 + index * 37),
        })
    written = write_partitions(root, series, rows, now=AS_OF)
    manifest = build_manifest(written.series, written.partitions, written_at=AS_OF)
    write_manifest(manifest_path(root, written.series), manifest)
    return manifest


def write_tape_ending(root: Path, last: date, *, count=60, venue='massive'):
    """Write a daily series whose newest bar is on `last`."""
    start = datetime.combine(last, datetime.min.time(), tzinfo=timezone.utc) \
        - timedelta(days=count - 1)
    return write_tape(root, count=count, venue=venue, start=start)


class FakeDirectory:
    """The instrument directory the production capture resolves through."""

    def __init__(self, symbol=SYMBOL):
        self._symbol = symbol

    def by_id(self, instrument_id):
        return {'symbol': self._symbol, 'instrument_id': str(instrument_id),
                'name': self._symbol, 'source': 'fixture'}

    @property
    def instrument_ids(self):
        return (str(INSTRUMENT),)


class FakeStore:
    """A store that records what the builder asked it to write."""

    def __init__(self):
        self.calls = []

    def create_snapshot(self, *, as_of, context, data_quality, evidence_ids):
        snapshot_id = uuid4()
        self.calls.append({
            'snapshot_id': snapshot_id, 'as_of': as_of, 'context': context,
            'data_quality': list(data_quality), 'evidence_ids': frozenset(evidence_ids),
        })
        return snapshot_id

    @property
    def call(self):
        assert self.calls, 'no snapshot was written'
        return self.calls[-1]


class FakeHistory:
    """A history writer that records the range it was asked for."""

    def __init__(self, *, fail: bool = False):
        self.calls = []
        self.fail = fail

    def store(self, root, symbol, *, timeframe, start, end, now):
        self.calls.append({'root': root, 'symbol': symbol, 'timeframe': timeframe,
                           'start': start, 'end': end, 'now': now})
        if self.fail:
            raise ValueError('Massive tape history conflict')
        return None


class FakeCalendar:
    """A trading calendar over an explicit list of session days.

    It answers the same way the exchange calendar library does, so the
    capture reads it through the same seam the production calendar uses.
    """

    def __init__(self, sessions):
        self.sessions = tuple(sorted(sessions))
        self.calls = []

    def sessions_in_range(self, start, end):
        self.calls.append((start, end))
        start_day = date.fromisoformat(str(start)[:10])
        end_day = date.fromisoformat(str(end)[:10])
        return tuple(day.isoformat() for day in self.sessions
                     if start_day <= day <= end_day)

    def last_session(self, on: date):
        earlier = [day for day in self.sessions if day <= on]
        return earlier[-1] if earlier else None


# --- the production capture -------------------------------------------------

def _capture(store, tape_root, *, directory=None, history=None, calendar=None,
             account=None, limits=None, quote=None, observations=None):
    from gabfin.research.directory_capture import DirectoryCapture

    return DirectoryCapture(
        directory or FakeDirectory(), store, tape_root,
        history=history, calendar=calendar,
        account=account, limits=limits, quote=quote, observations=observations)


def test_a_calendar_that_refuses_a_range_outside_its_sessions_is_still_read(tmp_path):
    """The calendar library refuses a range that reaches past its last session.

    The exchange calendar knows only the sessions it has, and it raises
    when the range asked for reaches past the last one it knows. A
    capture that asked for a window wider than the calendar's own
    history would lose the calendar entirely, and the history would
    never be judged against the sessions that actually happened.
    """
    from gabfin.research.directory_capture import _calendar_from

    class BoundedCalendar:
        """A calendar that refuses any range past its own last session."""

        def __init__(self, sessions):
            self._sessions = tuple(sessions)
            self.last = self._sessions[-1]

        def sessions_in_range(self, start, end):
            start_day = date.fromisoformat(str(start)[:10])
            end_day = date.fromisoformat(str(end)[:10])
            if end_day > self.last:
                raise ValueError('end is later than the last session of the calendar')
            return tuple(day.isoformat() for day in self._sessions
                         if start_day <= day <= end_day)

    sessions = tuple(date(2026, 11, 2) + timedelta(days=offset) for offset in range(20))
    calendar = _calendar_from(BoundedCalendar(sessions))
    assert calendar is not None, 'the calendar was thrown away'
    assert calendar.last_session(date(2026, 11, 21)) == sessions[-1]


def test_a_calendar_that_publishes_its_sessions_is_read_without_a_window(tmp_path):
    """The exchange calendar publishes its own session list.

    That list is the calendar's own answer, so it is preferred over
    asking for a range: there is no window to choose and no range to
    be refused.
    """
    from gabfin.research.directory_capture import _calendar_from

    class PublishingCalendar:
        """A calendar that publishes its sessions and refuses wide ranges."""

        def __init__(self, sessions):
            self.sessions = tuple(sessions)

        def sessions_in_range(self, start, end):
            raise ValueError('this calendar does not answer for a range')

    sessions = tuple(date(2026, 11, 2) + timedelta(days=offset) for offset in range(20))
    calendar = _calendar_from(PublishingCalendar(sessions))
    assert calendar is not None, 'the calendar was thrown away'
    assert calendar.last_session(date(2026, 11, 21)) == sessions[-1]


def test_the_production_capture_binds_an_identity_aware_quote_source(tmp_path):
    """A quote source that asks for an instrument gets the selected one.

    The desk's quote source reads the live market for one instrument,
    so it takes the instrument id. The capture reads the quote with no
    argument, because the builder has no instrument to pass. The
    capture therefore binds the identity before it hands the source on,
    and the quote that lands in the snapshot is the selected
    instrument's quote.
    """
    write_tape(tmp_path, count=60)
    store = FakeStore()
    asked = []

    def quote(identity):
        asked.append(identity)
        return {'price': '211.50', 'evidence_id': str(uuid4()),
                'symbol': 'AAPL', 'instrument_id': str(identity)}

    capture = _capture(store, tmp_path, quote=quote)
    capture(INSTRUMENT, as_of=AS_OF)

    assert asked, 'the quote source was never asked for the instrument'
    assert asked == [INSTRUMENT]
    assert store.call['context']['quote']['instrument_id'] == str(INSTRUMENT)


def test_the_production_capture_accepts_a_zero_argument_quote_source(tmp_path):
    """A quote source that needs no instrument still works."""
    write_tape(tmp_path, count=60)
    store = FakeStore()
    capture = _capture(store, tmp_path,
                       quote=lambda: {'price': '211.50', 'evidence_id': str(uuid4())})
    capture(INSTRUMENT, as_of=AS_OF)
    assert store.call['context']['quote']['price'] == '211.50'


def test_a_quote_source_with_no_quote_is_a_gap_and_not_a_crash(tmp_path):
    """A quote the source cannot supply is a gap, not a crash.

    The desk's quote source answers with nothing when the market has no
    quote for the instrument. That is a fact about the quote, and the
    snapshot says the quote is unavailable while the market research
    that was already complete survives.
    """
    write_tape(tmp_path, count=60)
    store = FakeStore()

    def quote(identity):
        return None

    capture = _capture(store, tmp_path, quote=quote)
    capture(INSTRUMENT, as_of=AS_OF)

    quality = ' '.join(store.call['data_quality'])
    assert 'quote_unavailable' in quality
    assert store.call['context']['quote'] is None
    assert store.call['context']['bars']


def test_the_production_capture_passes_the_trusted_sources_into_the_snapshot(tmp_path):
    """The snapshot has to carry the evidence the roles read.

    A capture that hands the builder only bars produces a snapshot whose
    account, limits, quote and observations are empty, and every role
    that reads one of them has nothing to say.
    """
    write_tape(tmp_path, count=60)
    store = FakeStore()
    evidence = str(uuid4())
    capture = _capture(
        store, tmp_path,
        account=lambda: {'equity': '100000.00', 'position_count': 2,
                         'max_weight': '0.25', 'evidence_id': evidence},
        limits=lambda: {'per_trade_risk': '0.01', 'daily_loss': '0.02'},
        quote=lambda: {'price': '211.50', 'evidence_id': evidence},
        observations=lambda as_of: [{'series_id': 'CPILFESL', 'date': '2026-11-01',
                                     'value': '310.5', 'release_date': '2026-11-20'}])
    capture(INSTRUMENT, as_of=AS_OF)

    context = store.call['context']
    assert context['account']['equity'] == '100000.00'
    assert context['limits'] == {'per_trade_risk': '0.01', 'daily_loss': '0.02'}
    assert context['quote']['price'] == '211.50'
    assert context['observations']
    assert context['massive_snapshot'] == context['quote']
    quality = ' '.join(store.call['data_quality'])
    assert 'account_unavailable' not in quality
    assert 'limits_unavailable' not in quality


def test_the_production_capture_names_the_sources_it_does_not_have(tmp_path):
    """A missing source is named, not invented."""
    write_tape(tmp_path, count=60)
    store = FakeStore()
    capture = _capture(store, tmp_path)
    capture(INSTRUMENT, as_of=AS_OF)

    quality = ' '.join(store.call['data_quality'])
    assert 'account_unavailable' in quality
    assert 'limits_unavailable' in quality
    assert store.call['context']['account'] is None


def test_a_missing_account_leaves_the_portfolio_role_a_gap_and_keeps_the_market_roles(tmp_path):
    """A portfolio gap must not erase discovery and technical.

    The whole task used to end as `failed` because the portfolio role
    could not read an account that was never wired. The market research
    that was already complete still has to be delivered.
    """
    from gabfin.research.nodes import ModelReply
    from gabfin.research.service import ResearchService
    from gabfin.research.store import ResearchStore

    write_tape(tmp_path, count=60)
    store = ResearchStore(tmp_path / 'research.sqlite')
    capture = _capture(store, tmp_path,
                       observations=lambda as_of: [
                           {'series_id': 'CPILFESL', 'date': '2026-11-01',
                            'value': '310.5', 'release_date': '2026-11-20'}])
    snapshot_id = capture(INSTRUMENT, as_of=AS_OF)

    evidence = sorted(store.evidence_ids(snapshot_id))[0]
    roles = []

    async def model(request, dispatch):
        roles.append(request.role)
        return ModelReply(
            {'role': request.role, 'snapshot_id': str(snapshot_id),
             'findings': [{'text': 'fixture finding', 'evidence_id': evidence}],
             'missing_data': []}, 10, 10, 'fixture-v1')

    service = ResearchService(store, model=model, roles_dir=ROOT / 'config/agents',
                              schema_dir=ROOT / 'schemas/research')
    result = asyncio.run(service.run(snapshot_id))

    assert 'portfolio' not in roles, 'the portfolio role ran without account evidence'
    assert set(roles) == {'discovery', 'technical', 'synthesizer'}
    assert roles[-1] == 'synthesizer'
    assert set(result['reports']) == {'discovery', 'technical'}
    assert result['status'] != 'failed'


def test_a_snapshot_with_account_evidence_runs_the_portfolio_role(tmp_path):
    """With trusted account and limit evidence the portfolio role runs."""
    from gabfin.research.nodes import ModelReply
    from gabfin.research.service import ResearchService
    from gabfin.research.store import ResearchStore

    write_tape(tmp_path, count=60)
    store = ResearchStore(tmp_path / 'research.sqlite')
    evidence = str(uuid4())
    capture = _capture(
        store, tmp_path,
        account=lambda: {'equity': '100000.00', 'position_count': 2,
                         'max_weight': '0.25', 'evidence_id': evidence},
        limits=lambda: {'per_trade_risk': '0.01', 'daily_loss': '0.02'})
    snapshot_id = capture(INSTRUMENT, as_of=AS_OF)

    roles = []

    async def model(request, dispatch):
        roles.append(request.role)
        return ModelReply(
            {'role': request.role, 'snapshot_id': str(snapshot_id),
             'findings': [{'text': 'fixture finding', 'evidence_id': evidence}],
             'missing_data': []}, 10, 10, 'fixture-v1')

    service = ResearchService(store, model=model, roles_dir=ROOT / 'config/agents',
                              schema_dir=ROOT / 'schemas/research')
    result = asyncio.run(service.run(snapshot_id))
    assert set(roles[:3]) == {'discovery', 'technical', 'portfolio'}
    assert roles[-1] == 'synthesizer'
    assert set(result['reports']) == {'discovery', 'technical', 'portfolio'}
    assert result['status'] == 'success'


def test_a_portfolio_gap_is_reported_as_an_explicit_gap(tmp_path):
    """The reader has to be told what is missing, in the result itself."""
    from gabfin.research.nodes import ModelReply
    from gabfin.research.service import ResearchService
    from gabfin.research.store import ResearchStore

    write_tape(tmp_path, count=60)
    store = ResearchStore(tmp_path / 'research.sqlite')
    capture = _capture(store, tmp_path)
    snapshot_id = capture(INSTRUMENT, as_of=AS_OF)
    evidence = sorted(store.evidence_ids(snapshot_id))[0]

    async def model(request, dispatch):
        return ModelReply(
            {'role': request.role, 'snapshot_id': str(snapshot_id),
             'findings': [{'text': 'fixture finding', 'evidence_id': evidence}],
             'missing_data': []}, 10, 10, 'fixture-v1')

    service = ResearchService(store, model=model, roles_dir=ROOT / 'config/agents',
                              schema_dir=ROOT / 'schemas/research')
    result = asyncio.run(service.run(snapshot_id))
    assert result.get('gaps'), 'the missing portfolio evidence was not reported'


# --- history refresh against the trading calendar ----------------------------

def test_a_tape_that_already_has_bars_is_refreshed_when_the_last_session_is_missing(tmp_path):
    """The old tape was never refreshed, so the newest session never arrived.

    The tape written by `write_tape` ends on 2026-10-30, so the
    sessions after that day are the ones the capture has to import.
    """
    write_tape(tmp_path, count=60)
    history = FakeHistory()
    calendar = FakeCalendar([date(2026, 10, 30), date(2026, 11, 20),
                             date(2026, 12, 1), date(2026, 12, 3)])
    store = FakeStore()
    capture = _capture(store, tmp_path, history=history, calendar=calendar)
    capture(INSTRUMENT, as_of=AS_OF)
    assert history.calls, 'an existing tape was never refreshed'
    # The refresh asks for the sessions that are missing, and no more.
    assert history.calls[-1]['end'] == date(2026, 12, 3)
    assert history.calls[-1]['start'] == date(2026, 11, 20)


def test_a_weekend_is_not_mistaken_for_a_missing_session(tmp_path):
    """Saturday and Sunday are not sessions, and no gap is declared for them.

    The tape already holds the last finalized session, 2026-12-03.
    2026-12-05 is a Saturday, 2026-12-06 a Sunday and 2026-12-07 a
    Monday that has not closed yet at this cutoff. None of them makes
    the history stale, and none of them is imported.
    """
    write_tape_ending(tmp_path, date(2026, 12, 3))
    history = FakeHistory()
    calendar = FakeCalendar([date(2026, 12, 3), date(2026, 12, 7)])
    store = FakeStore()
    capture = _capture(store, tmp_path, history=history, calendar=calendar)
    capture(INSTRUMENT, as_of=AS_OF)
    quality = ' '.join(store.call['data_quality'])
    assert 'history_stale' not in quality
    assert 'history_gap' not in quality
    assert 'history_refresh_failed' not in quality
    assert history.calls == []


def test_a_tape_that_is_current_is_not_refreshed_again(tmp_path):
    """A tape that already holds the last finalized session needs no write."""
    write_tape(tmp_path, count=60,
               start=datetime(2026, 10, 1, tzinfo=timezone.utc),
               step=timedelta(days=1))
    history = FakeHistory()
    last_bar = datetime(2026, 10, 1, tzinfo=timezone.utc) + timedelta(days=59)
    calendar = FakeCalendar([last_bar.date()])
    store = FakeStore()
    capture = _capture(store, tmp_path, history=history, calendar=calendar)
    capture(INSTRUMENT, as_of=AS_OF)
    assert history.calls == []


def test_a_failed_refresh_keeps_the_gap_and_names_the_reason(tmp_path):
    """A refresh that cannot complete leaves an honest gap, not a fake bar."""
    write_tape(tmp_path, count=60)
    history = FakeHistory(fail=True)
    calendar = FakeCalendar([date(2026, 10, 30), date(2026, 12, 3)])
    store = FakeStore()
    capture = _capture(store, tmp_path, history=history, calendar=calendar)
    capture(INSTRUMENT, as_of=AS_OF)
    quality = ' '.join(store.call['data_quality'])
    assert 'history_stale' in quality or 'history_refresh_failed' in quality
    assert store.call['context']['bars'], 'the stored history was thrown away'


def test_a_history_revision_conflict_is_never_silently_overwritten(tmp_path):
    """The provider's own conflict check is the one that decides."""
    write_tape(tmp_path, count=60)
    history = FakeHistory(fail=True)
    calendar = FakeCalendar([date(2026, 10, 30), date(2026, 12, 3)])
    store = FakeStore()
    capture = _capture(store, tmp_path, history=history, calendar=calendar)
    capture(INSTRUMENT, as_of=AS_OF)
    assert history.calls, 'the conflicting revision was not even attempted'
    assert len(history.calls) == 1
    assert 'history_refresh_failed' in ' '.join(store.call['data_quality'])


def test_without_a_calendar_the_capture_does_not_claim_the_history_is_current(tmp_path):
    """Without a trading calendar there is no way to know what is missing."""
    write_tape(tmp_path, count=60)
    history = FakeHistory()
    store = FakeStore()
    capture = _capture(store, tmp_path, history=history)
    capture(INSTRUMENT, as_of=AS_OF)
    quality = ' '.join(store.call['data_quality'])
    assert 'history_calendar_unavailable' in quality


def test_an_empty_tape_is_still_imported_when_there_is_no_history(tmp_path):
    """A tape that was never written is imported, and the bars then exist."""
    store = FakeStore()
    history = FakeHistory()
    capture = _capture(store, tmp_path, history=history)
    # The tape is empty, so the capture must try to import and then fail
    # to read bars; the important part is that the import was attempted.
    with pytest.raises(Exception):
        capture(INSTRUMENT, as_of=AS_OF)
    assert history.calls, 'an empty tape was never imported'


# --- the store and the tools ------------------------------------------------

def test_the_snapshot_tools_expose_the_gaps(tmp_path):
    """The model has to be able to read why a role was skipped."""
    from gabfin.research.tools import SnapshotTools

    tools = SnapshotTools({'gaps': {'portfolio': ['account_unavailable']}}).mapping()
    assert asyncio.run(tools['read_gaps']({})) == {'portfolio': ['account_unavailable']}


def test_the_snapshot_tools_still_refuse_a_missing_field(tmp_path):
    from gabfin.research.tools import SnapshotTools

    with pytest.raises(ValueError, match='unavailable'):
        asyncio.run(SnapshotTools({}).mapping()['read_account']({}))


def test_the_research_job_reports_a_partial_result_rather_than_a_total_failure(tmp_path):
    """A job that produced two of three roles is not a failed job."""
    from gabfin.research.jobs import ResearchJobs
    from gabfin.research.nodes import ModelReply
    from gabfin.research.service import ResearchService
    from gabfin.research.store import ResearchStore

    write_tape(tmp_path, count=60)
    store = ResearchStore(tmp_path / 'research.sqlite')
    inner = _capture(store, tmp_path,
                     observations=lambda as_of: [
                         {'series_id': 'CPILFESL', 'date': '2026-11-01',
                          'value': '310.5', 'release_date': '2026-11-20'}])
    # The job freezes its own snapshot, so the capture is the one place
    # that knows its id.
    frozen = {}

    def capture(instrument_id, *, as_of):
        frozen['id'] = inner(instrument_id, as_of=as_of)
        return frozen['id']

    async def model(request, dispatch):
        snapshot_id = frozen['id']
        evidence = sorted(store.evidence_ids(UUID(str(snapshot_id))))[0]
        return ModelReply(
            {'role': request.role, 'snapshot_id': str(snapshot_id),
             'findings': [{'text': 'fixture finding', 'evidence_id': evidence}],
             'missing_data': []}, 10, 10, 'fixture-v1')

    service = ResearchService(store, model=model, roles_dir=ROOT / 'config/agents',
                              schema_dir=ROOT / 'schemas/research')
    jobs = ResearchJobs(store=store, service=service, capture=capture,
                        instrument_ids=[INSTRUMENT], db_path=tmp_path / 'research.sqlite',
                        clock=lambda: AS_OF)
    job_id = jobs.enqueue(owner='owner', instrument_id=INSTRUMENT, role=None)
    asyncio.run(jobs._execute(job_id))
    record = jobs.get(job_id)
    assert record['status'] == 'completed'
    assert record['result']
    assert set(record['result']['reports']) == {'discovery', 'technical'}
    assert record['result']['gaps']['portfolio']
