from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from gabfin.research.playbooks import EpisodeNote, PlaybookIndex, PlaybookTools


ROOT = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 12, 7, 10, tzinfo=timezone.utc)
TECHNICAL = "02-chart-patterns-vcp"
DISCOVERY = "05-market-regime-breadth"
RISK = "04-risk-position-sizing"
POSTMORTEM = "06-mindset-postmortem"
VIDEO = "qBAcdEshRX8"


def _note(body, *, category=TECHNICAL, video=VIDEO, youtuber="jlaw"):
    return f"""---
video_id: "{video}"
youtuber: "{youtuber}"
channel: "@fixture"
title: "圖表教學"
url: "https://www.youtube.com/watch?v={video}"
published_at: "2020-02-27"
duration_seconds: 990
language: "yue"
transcript_source: "yt_manual_cc"
category: "{category}"
tags: ["研習", "Course"]
raw_transcript_path: "runtime/youtube-transcripts/{video}.txt"
verification_status: "extracted_unverified"
---
## 核心重點摘要（3–5 條白話版）

摘要第一段。

## 可量化交易規則

{body}
"""


def _write_note(root, text, *, youtuber="jlaw", category=TECHNICAL, filename="episode.md"):
    path = root / youtuber / category / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_episode_frontmatter_is_strict_and_canonical_evidence_is_content_bound(monkeypatch):
    text = _note("辨識假突破然後確認拉回買入。")
    note = EpisodeNote.from_markdown(text)
    assert note.meta.video_id == VIDEO
    assert note.meta.tags == ("研習", "Course")
    assert note.summary == "摘要第一段。"
    evidence = note.as_evidence_item(NOW)
    assert evidence.published_at == datetime(2020, 2, 27, tzinfo=timezone.utc)
    assert evidence.first_seen_at == evidence.available_at == NOW
    assert evidence.content_hash == note.content_hash
    assert evidence.evidence_id == EpisodeNote.from_markdown(text).evidence_id
    assert evidence.evidence_id != EpisodeNote.from_markdown(text + "備註").evidence_id
    with pytest.raises(ValidationError, match="extra_forbidden"):
        EpisodeNote.from_markdown(text.replace("duration_seconds:", "extra: hidden\nduration_seconds:"))
    with pytest.raises(ValidationError, match="frozen_instance"):
        note.meta.title = "修改"
    with pytest.raises(ValueError, match="frontmatter"):
        EpisodeNote.from_markdown("## 失去前置資料")

    import sys

    monkeypatch.setitem(sys.modules, "yaml", None)
    assert EpisodeNote.from_markdown(text) == note


@pytest.mark.parametrize("query", ["止損", "拉回", "熊市", "量縮", "假突破", "拉回買入",
                                   "vcp", "Stage 2", "Pivot", "EMA21"])
def test_fts_matches_finance_terms_inside_continuous_traditional_chinese(tmp_path, query):
    notes = tmp_path / "traders"
    _write_note(notes, _note("先辨識熊市量縮與假突破，再於拉回買入後比對止損。VCP Stage 2 Pivot EMA21。"))
    _write_note(notes, _note("熊量市與止。損，拉──回。Stage 3。", video="W1dAj4VXgTE"), filename="other.md")
    with PlaybookIndex(tmp_path / "playbooks.sqlite") as index:
        index.sync_directory(notes)
        results = PlaybookTools(index).search_playbooks(query)
        assert len(results) == 1
        assert results[0]["evidence_id"] == str(
            EpisodeNote.from_markdown(_note(
                "先辨識熊市量縮與假突破，再於拉回買入後比對止損。VCP Stage 2 Pivot EMA21。"
            )).evidence_id
        )


def test_sync_is_persistent_and_idempotent_with_content_updates_and_structured_filters(tmp_path):
    notes = tmp_path / "traders"
    database = tmp_path / "playbooks.sqlite"
    first = _note("辨認放量後的止損點。")
    path = _write_note(notes, first)
    _write_note(notes, _note("辨認放量後的止損點。", category=RISK, youtuber="other"),
                youtuber="other", category=RISK)
    with PlaybookIndex(database) as index:
        assert index.sync_directory(notes) == 2
        assert index.sync_directory(notes) == 0
        assert len(index.search("止損", youtuber="JLAW", category=TECHNICAL, tag="course")) == 1
        assert index.search("止損", youtuber="jlaw", category=RISK) == ()
        assert index.search("止損", tag="Cour") == ()
        assert index.search("止損", tag="研習") == index.search("止損")
        assert index.search('" OR *') == ()
        old = index.search("止損", youtuber="jlaw")[0]

    path.write_text(first.replace("止損", "熊市"), encoding="utf-8")
    with PlaybookIndex(database) as index:
        assert index.sync_directory(notes) == 1
        assert index.search("止損", youtuber="jlaw") == ()
        new = index.search("熊市")[0]
        assert new["doc_id"] == old["doc_id"]
        assert new["evidence_id"] != old["evidence_id"]
        assert old["evidence_id"] not in index.evidence_ids_for_snapshot()
        path.unlink()
        assert index.sync_directory(notes) == 0
        assert index.search("熊市") == ()


def test_sync_real_jlaw_notes_without_touching_knowledge_files(tmp_path):
    source = ROOT / "docs" / "knowledge" / "traders" / "jlaw"

    def snapshot():
        return {p.relative_to(source): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                for p in source.rglob("*") if p.is_file()}

    before = snapshot()
    with PlaybookIndex(tmp_path / "playbooks.sqlite") as index:
        assert index.sync_directory(source) >= 2
        assert len(index.search("VCP", youtuber="jlaw")) >= 2
        assert index.search("Stage 2", category="01-stock-selection")
        assert index.search("Pivot", category=TECHNICAL)
        assert index.search("拉回", category="03-entry-exit-execution")
    assert snapshot() == before


def _card(card_id, *, category=TECHNICAL, body="研究規則。", tags=(), red_flags=(), summary="規則摘要"):
    from gabfin.research.playbooks import RuleCard

    return RuleCard(
        card_id=card_id, youtuber="jlaw", category=category, title=f"規則 {card_id}",
        summary=summary, body=body, trigger_tags=tags, red_flags=red_flags,
        source_video_ids=(VIDEO,), verification_status="extracted_unverified",
    )


def test_rule_card_models_enforce_body_limit_and_version_the_evidence():
    card = _card("limit", body="量" * 1500)
    same = _card("limit", body="量" * 1500)
    changed = _card("limit", body="縮" * 1500)
    assert card.as_evidence_item(NOW).evidence_id == same.evidence_id
    assert card.evidence_id != changed.evidence_id
    assert card.as_evidence_item(NOW).content_hash == card.content_hash
    assert str(card.as_evidence_item(NOW).url) == f"https://www.youtube.com/watch?v={VIDEO}"
    with pytest.raises(ValidationError, match="string_too_long"):
        _card("too-long", body="量" * 1501)


def test_role_router_enforces_role_scope_prioritizes_anti_chase_and_respects_market_regime():
    from gabfin.research.playbooks import select_relevant_cards

    anti_chase = _card("anti-chase", tags=("extended_from_pivot",), red_flags=("不要追高",))
    pattern = _card("pattern", tags=("stage2_pass", "vcp_tight", "volume_dry_up"),
                    red_flags=("vcp_not_tight",))
    short_supply = _card("short-supply", tags=("volume_not_dry",))
    entry = _card("entry", category="03-entry-exit-execution")
    bear = _card("sit-out", category=DISCOVERY, tags=("market_regime:bearish",))
    bull = _card("bull-breakout", category=DISCOVERY, tags=("bull_market",))
    risk = _card("risk", category=RISK)
    review = _card("review", category=POSTMORTEM)
    cards = [risk, bull, entry, anti_chase, pattern, short_supply, bear, review]

    checklist = {"role": "technical", "stage2_passed": {"status": "pass"},
                 "vcp_tight": True, "volume_dry_up": True, "extended_from_pivot": "pass"}
    assert select_relevant_cards(checklist, cards, max_cards=2) == (anti_chase, pattern)
    assert select_relevant_cards(checklist, reversed(cards), max_cards=2) == (anti_chase, pattern)
    assert pattern not in select_relevant_cards({**checklist, "vcp_tight": False}, cards)
    assert select_relevant_cards({**checklist, "extended_from_pivot": False}, cards) == (pattern, entry)
    assert select_relevant_cards({"role": "discovery", "market_regime": "熊市"}, cards) == (bear,)
    assert select_relevant_cards({"role": "portfolio"}, cards) == (risk,)
    assert select_relevant_cards({"role": "postmortem"}, cards) == (review,)
    assert select_relevant_cards({"role": "unregistered"}, cards) == ()


def test_router_hard_caps_card_count_and_serialized_context_size():
    from gabfin.research.playbooks import select_relevant_cards

    checklist = {"role": "technical"}
    small = [_card(f"card-{i}") for i in range(10)]
    large = [_card(f"large-{i}", body="規" * 1500) for i in range(5)]
    assert len(select_relevant_cards(checklist, small, max_cards=99)) == 4
    selected = select_relevant_cards(checklist, large)
    payload = json.dumps([card.model_dump(mode="json") for card in selected],
                         ensure_ascii=False, separators=(",", ":"))
    assert len(selected) == 2
    assert len(payload) <= 4500


def _write_cards(root, *cards):
    root.mkdir(exist_ok=True)
    path = root / "fixture.json"
    path.write_text(json.dumps([card.model_dump(mode="json", round_trip=True) for card in cards],
                               ensure_ascii=False), encoding="utf-8")
    return path


def test_tools_are_bounded_and_card_files_are_indexed_alongside_notes(tmp_path):
    notes, cards = tmp_path / "notes", tmp_path / "cards"
    fragment = "連續資料" * 500
    _write_note(notes, _note("止損 " + fragment))
    card = _card("tool-card", body="練習止損", summary="規則" * 200, tags=("教學",))
    _write_cards(cards, card, *(_card(f"card-{i}", body="止損練習") for i in range(6)))

    with PlaybookIndex() as index:
        assert index.sync_directory(notes, cards) == 8
        assert index.sync_directory(notes, cards) == 0
        assert card in index.cards()
        tools = PlaybookTools(index)
        hits = tools.search_playbooks("止損", limit=99)
        assert len(hits) == 5
        assert all("body" not in hit and len(hit["summary"]) <= 220 for hit in hits)
        [hit] = index.search("止損", tag="教學")
        assert set(hit) == {"card_id", "title", "youtuber", "category", "summary",
                            "evidence_id", "verification_status"}
        assert len(hit["summary"]) == 220
        read = tools.read_playbook_card(hit["card_id"])
        assert read["body"] == card.body
        assert read["evidence_id"] == hit["evidence_id"]
        assert read["content_hash"] == card.content_hash
        assert read["source_urls"] == [f"https://www.youtube.com/watch?v={VIDEO}"]
        assert read["verification_status"] == "extracted_unverified"
        [note_hit] = tools.search_playbooks("連續資料")
        note_slice = tools.read_playbook_card(note_hit["doc_id"])
        assert len(note_slice["body"]) == 1500
        assert note_slice["evidence_id"] == note_hit["evidence_id"]
        with pytest.raises(LookupError, match="not found"):
            tools.read_playbook_card("fabricated-card")
        with pytest.raises(ValueError, match="limit"):
            tools.search_playbooks("止損", limit=False)


def test_sync_rolls_back_bad_sources_and_handles_changes_and_removals(tmp_path):
    notes, cards = tmp_path / "notes", tmp_path / "cards"
    path = _write_note(notes, _note("止損"))
    card = _card("versioned-card", body="假突破")
    source = _write_cards(cards, card)
    with PlaybookIndex() as index:
        assert index.sync_directory(notes, cards) == 2
        first = index.evidence_ids_for_snapshot()
        path.write_text(_note("熊市"), encoding="utf-8")
        source.write_text('{"unexpected": true}', encoding="utf-8")
        with pytest.raises(ValueError, match="fixture.json"):
            index.sync_directory(notes, cards)
        assert index.evidence_ids_for_snapshot() == first
        assert index.search("熊市") == ()

        source.write_text(_card("versioned-card", body="拉回").model_dump_json(round_trip=True),
                          encoding="utf-8")
        assert index.sync_directory(notes, cards) == 2
        assert not first & index.evidence_ids_for_snapshot()
        assert index.search("假突破") == ()
        assert index.search("拉回")
        source.unlink()
        assert index.sync_directory(notes) == 0
        assert index.search("拉回")
        assert index.sync_directory(notes, cards) == 0
        assert index.search("拉回") == ()


def test_tool_callbacks_register_only_selected_evidence_and_harness_rejects_fabrication(tmp_path, monkeypatch):
    import asyncio
    from uuid import uuid4

    from gabfin.research import roles
    from gabfin.research.harness import ExecutionResult, Harness

    notes = tmp_path / "notes"
    _write_note(notes, _note("熊市"))
    _write_note(notes, _note("止損", video="W1dAj4VXgTE"), filename="other.md")
    with PlaybookIndex() as index:
        index.sync_directory(notes)
        tools = PlaybookTools(index)
        mapping = tools.mapping()
        assert set(mapping) == {"search_playbooks", "read_playbook_card"}

        async def retrieve():
            [hit] = await mapping["search_playbooks"]({"query": "熊市", "limit": 1})
            return await mapping["read_playbook_card"]({"doc_id": hit["doc_id"]})

        result = asyncio.run(retrieve())
        all_ids = tools.evidence_ids_for_snapshot()
        assert all_ids == index.evidence_ids_for_snapshot()
        selected = tools.evidence_ids_for_snapshot((result["doc_id"],))
        assert selected == frozenset({result["evidence_id"]})
        with pytest.raises(ValueError, match="arguments"):
            asyncio.run(mapping["search_playbooks"]({"query": "熊市", "path": "elsewhere"}))

    # The application allowlist is installation-owned. Exercise the factory
    # with a role approved for these tools without changing production roles.
    monkeypatch.setattr(roles, "READ_ONLY_TOOLS", roles.READ_ONLY_TOOLS | mapping.keys())
    role = roles.load_role_card("technical", ROOT / "config" / "agents")
    role = roles.RoleCard.model_validate({**role.model_dump(), "tools": tuple(mapping)})
    snapshot = uuid4()
    harness = Harness()
    harness.register_snapshot(snapshot, selected)

    def validate(evidence_id):
        return harness.validate(
            role, snapshot_id=snapshot, tools_called=tuple(mapping),
            output={"citations": [{"evidence_id": evidence_id}]}, input_payload={},
            input_tokens=10, output_tokens=10, elapsed_seconds=0.1, attempts=1, model_version="fixture",
        ).execution_result

    assert validate(result["evidence_id"]) is ExecutionResult.success
    assert validate(str(uuid4())) is ExecutionResult.snapshot_reference_broken
    [unretrieved] = all_ids - selected
    assert validate(unretrieved) is ExecutionResult.snapshot_reference_broken


def test_wiki_export_replays_idempotently_with_provenance_and_verified_hash(tmp_path):
    from uuid import uuid4

    from gabfin.research.playbooks import export_card_to_wiki
    from gabfin.research.wiki import WikiStore

    card = _card("wiki-risk", category=RISK, body="先定義止損。")
    store = WikiStore(tmp_path / "wiki.sqlite")
    scope = dict(owner=uuid4(), account="paper", available_at=NOW)
    version = export_card_to_wiki(store, card, **scope)
    assert export_card_to_wiki(store, card, **scope) == version
    [row] = store.retrieve(owner=scope["owner"], account=scope["account"], as_of=NOW)
    assert row["version_id"] == version
    assert row["page"]["claim"] == card.body
    assert row["page"]["topic"] == RISK
    assert row["page"]["supporting"] == [str(card.evidence_id)]
    assert row["page"]["versions"]["content_hash"] == card.content_hash
    assert row["page"]["versions"]["execution_authority"] == "none"
    page_json = json.dumps(row["page"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    assert row["content_hash"] == hashlib.sha256(page_json.encode("utf-8")).hexdigest()


def test_import_in_clean_process_never_loads_oms_or_broker_providers():
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, "-B", "-c",
         "import sys; import gabfin.research.playbooks; "
         "assert not [name for name in sys.modules if 'broker' in name.split('.') "
         "or name.startswith(('gabfin.oms', 'gabfin.providers', 'alpaca', 'futu', 'ibapi'))]"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("videos, urls, license_tag", [
    ((), ("https://example.org/avwap",), "external-reference"),
    ((VIDEO,), (), "youtube-reference"),
    ((VIDEO,), ("https://example.org/avwap",), "youtube-reference"),
])
def test_rule_card_sources_round_trip_and_index(videos, urls, license_tag, tmp_path):
    from gabfin.research.playbooks import PlaybookIndex, RuleCard

    expected = tuple(f"https://www.youtube.com/watch?v={video}" for video in videos) + urls
    payload = _card("avwap-source", body="Anchored VWAP confirmed pivot.").model_dump(
        mode="json", round_trip=True)
    card = RuleCard.model_validate(payload | {"source_video_ids": videos, "source_urls": urls})
    assert card.source_urls == expected
    assert card.as_evidence_item(NOW).license_tag == license_tag
    assert str(card.as_evidence_item(NOW).url) == expected[0]
    assert RuleCard.model_validate_json(card.model_dump_json()).content_hash == card.content_hash
    assert RuleCard.model_validate_json(card.model_dump_json(round_trip=True)) == card

    notes, cards = tmp_path / "notes", tmp_path / "cards"
    notes.mkdir()
    cards.mkdir()
    (cards / "avwap.json").write_text(card.model_dump_json(round_trip=True), encoding="utf-8")
    with PlaybookIndex(tmp_path / "index.sqlite") as index:
        index.sync_directory(notes, cards)
        assert index.search("Anchored VWAP")[0]["card_id"] == card.card_id
        indexed = index.read(card.card_id)
        assert indexed.source_urls == expected
        assert indexed.content_hash == card.content_hash


@pytest.mark.parametrize("urls", [(), ("javascript:alert(1)",), ("file:///avwap",),
                                  ("data:text/plain,avwap",), ("https://?query",)])
def test_rule_cards_reject_empty_or_invalid_sources(urls):
    from gabfin.research.playbooks import RuleCard

    payload = _card("bad-source").model_dump(mode="json", round_trip=True)
    with pytest.raises(ValidationError):
        RuleCard.model_validate(payload | {"source_video_ids": (), "source_urls": urls})


def test_legacy_video_hash_is_unchanged_and_serialized_ids_cannot_be_forged():
    import hashlib

    from gabfin.research.playbooks import RuleCard

    card = _card("legacy-source-hash")
    payload = card.model_dump(mode="json", round_trip=True, exclude={"source_urls"})
    legacy_bytes = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    assert card.content_hash == hashlib.sha256(legacy_bytes).hexdigest()
    with pytest.raises(ValidationError, match="do not match"):
        RuleCard.model_validate(card.model_dump(mode="json") | {"content_hash": "0" * 64})


def test_all_local_playbooks_have_english_frontend_translations():
    import re
    from pathlib import Path

    from gabfin.api.strategies import StrategyPlaybooks

    repo_root = Path(__file__).resolve().parents[3]
    notes = repo_root / "docs/knowledge/traders"
    cards = notes / "rule-cards"
    ts_path = repo_root / "apps/desk-web/src/shared/i18n/playbookTranslationsEn.ts"

    with StrategyPlaybooks.from_directory(notes, cards) as playbooks:
        expected_ids = set(playbooks.episode_ids) | {card.card_id for card in playbooks.index.cards()}

    assert len(expected_ids) >= 86
    source = ts_path.read_text(encoding="utf-8")
    assert not re.search(r"[\u4e00-\u9fff]", source), "English playbook translations must not contain CJK characters"
    assert "switch to ZH-TW" not in source

    entry_pattern = re.compile(
        r"""['"]([^'"]+)['"]\s*:\s*\{\s*title:\s*(['"])(.*?)\2,\s*summary:\s*(['"])(.*?)\4,?\s*\}""",
        re.DOTALL,
    )
    parsed = {
        match.group(1): (match.group(3).strip(), match.group(5).strip())
        for match in entry_pattern.finditer(source)
    }

    missing = sorted(expected_ids - set(parsed))
    assert missing == [], f"Missing English translations for playbook IDs: {missing}"
    for doc_id in expected_ids:
        title, summary = parsed[doc_id]
        assert len(title) >= 8, f"English title too short for {doc_id}"
        assert len(summary) >= 30, f"English summary too short for {doc_id}"
