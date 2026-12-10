"""Command-path fixture checks with fake providers, catalog transport and sales DB."""
import asyncio
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import commands_advanced
import commands_sales
import convergence_live
import desc_forge
import vanta_conversation as vc
from background_review import build_multi_pass_review
from description_quality import finalize_description
from test_background_market_quality import FakeScheduler
from test_background_visual_intelligence import Channel, FakeBot
from test_background_grounding import horror_first
from background_grounding import reconcile_background_vision

def test_ambiguous_horror_subject_and_generated_placement_do_not_leak_into_copy():
    first = horror_first()
    independent = {"visual_summary": "A bear at a window in a dark security office.",
                   "primary_subject": "bear", "subject_relation": "window"}
    notes = "FNAF dark security office with a bear peeking through a window."
    verification = reconcile_background_vision(first, independent, notes)
    assert verification["relation_conflict"]
    critic = Mock(side_effect=[
        {"titles": ["Haunted Security Office Background", "Bear Window Security Office Background"]},
        {"winner": "Haunted Security Office Background",
         "description": "A bear peers through the window of a haunted security office.",
         "why_winner": "Guaranteed 99% CTR"},
    ])
    result = build_multi_pass_review(verification["vision"], [], notes, None, None, critic)
    assert "Security Office" in result["winner"]
    assert "window" not in result["description"].lower()
    assert "poster" not in result["description"].lower()
    assert "CTR" not in result["why_winner"]
    assert len(result["alternatives"]) == 2


def test_provider_outage_preserves_full_emote_and_accessory_facts():
    emote = "A quick shoulder shimmy followed by a left-foot kick and a small hop."
    clip = "A black crescent hair clip with tiny silver stars and scalloped edges."
    model = Mock(side_effect=RuntimeError("provider unavailable"))
    with patch("gemini_brain._generate", model):
        copy = desc_forge._generate_description(clip, "hair", [], {})
    assert copy == clip
    model.assert_called_once()
    outcome = finalize_description("Perfect for your avatar.", emote, "emotes", "Shoulder Shimmy")
    assert outcome["text"] == emote
    with patch.object(desc_forge, "_fetch_description_cohorts", return_value=([], {})), \
         patch("gemini_brain._generate") as writer:
        report = desc_forge.format_forge(desc_forge.forge_description(clip, "hair"))
    assert "No usable competitor descriptions" in report[0]
    assert clip in "\n".join(report)
    writer.assert_not_called()


def test_registered_converge_reports_an_empty_scan():
    bot = FakeBot()
    commands_advanced.register_advanced_commands(bot, Mock())
    channel = Channel()
    ctx = SimpleNamespace(send=channel.send)
    with patch("convergence_engine.scan_all_families", return_value={"backgrounds": []}):
        asyncio.run(bot.callbacks["converge"](ctx, family="all_families"))
    assert channel.messages[-1] == "No qualified leads in the available category evidence."


def test_malformed_catalog_response_is_distinct_from_an_empty_catalog_sample():
    for payload, expected_ok in (({"data": []}, True), ({"errors": []}, False)):
        scheduler = FakeScheduler(payload)
        with patch.object(convergence_live, "_get_scheduler", return_value=scheduler):
            result = convergence_live.verify_niche("aircraft arrival", "backgrounds", use_cache=False)
        assert result["ok"] is expected_ok
        if not expected_ok:
            assert result["error"] == "invalid catalog response"


def test_registered_sales_callback_discloses_partial_history_and_exact_period():
    for utterance, days, offset in (
        ("Sales 365 days", 365, 0),
        ("show my sales for the past 12 months", 365, 0),
        ("last year", 365, 0),
        ("show my sales last 30 days", 30, 0),
        ("sales yesterday", 1, 1),
        ("and yesterday", 1, 1),
    ):
        registrations = FakeBot()
        commands_sales.register_sales_commands(registrations, Mock())
        command = SimpleNamespace(callback=registrations.callbacks["sales_report"])
        bot = Mock()
        bot.get_command.return_value = command
        progress = SimpleNamespace(edit=AsyncMock())
        channel = SimpleNamespace(send=AsyncMock(return_value=progress), id=9)
        message = SimpleNamespace(channel=channel, content=utterance, author=SimpleNamespace(id=1))
        state = vc.ConversationState(user_id=1)
        state.last_intent = "check_sales"
        data = {"total_units": int(not offset), "total_robux": int(not offset) * 5,
                "top_items": [], "daily": [], "coverage": {"note": "missing source events"},
                "window": {"start": date(2025, 11, 23), "end_exclusive": date(2026, 11, 23)}}
        with patch.object(vc, "_v2_enabled", return_value=True), \
             patch.object(vc, "is_owner", return_value=True), \
             patch("sales_listener.sales_summary", return_value=data) as sales:
            route = asyncio.run(vc.plan_message(utterance, False, state))
            assert route["intent"] == "check_sales", (utterance, route)
            if utterance == "Sales 365 days":
                route["days"] = 30  # Simulate a planner-supplied default.
            asyncio.run(vc._run_registry(bot, message, route, state))
        sales.assert_called_once_with(days, offset)
        report = progress.edit.call_args.kwargs["content"]
        assert "Historical Discord sales may be missing" in report
        if offset:
            assert "No imported sales records for yesterday (UTC)" in report
        else:
            assert f"last {days} days" in report and "missing source events" in report


def test_experiment_baseline_uses_only_pre_change_snapshots():
    from datetime import datetime, timedelta, timezone
    from matched_experiments import _velocity_pair

    event = datetime(2026, 11, 10, tzinfo=timezone.utc)
    snapshots = [(event + timedelta(days=day), count)
                 for day, count in [(-7, 10), (-2, 20), (1, 50), (7, 70)]]

    class HistoryCursor:
        def execute(self, sql, params):
            _, start, end, cut, target = params
            candidates = [(stamp, count) for stamp, count in snapshots
                          if start <= stamp <= end
                          and ((stamp >= cut) if "snapshot_at >=" in sql else (stamp < cut))]
            self.closest = min(candidates, key=lambda pair: abs(pair[0] - target),
                               default=None)

        def fetchone(self):
            if self.closest:
                return self.closest[::-1]

    result = _velocity_pair(HistoryCursor(), 1, event)
    assert result["at"] == 20 and result["pre"] == 2
    assert result["post"] == 5.5556


def test_search_visibility_rotates_to_queries_without_recent_samples():
    from search_visibility import collect

    cursor = Mock()
    cursor.fetchall.return_value = []
    assert collect(cursor, limit=20) == 0
    query, params = cursor.execute.call_args.args
    assert "ORDER BY history.last_checked_at ASC NULLS FIRST, q.weight DESC" in query
    assert params == (20,)


def test_cartoon_house_comparables_reject_unrelated_haunted_house():
    from background_intelligence import relevant_background_competitors

    names = ["Haunted House Background", "Sunny Cartoon House Background",
             "Purple Roof House Background"]
    live = {"ok": True, "top_competitors": [
        {"name": name, "asset_type_id": 92} for name in names]}
    result = relevant_background_competitors(live, {}, "Sunny cartoon house with a purple roof")
    assert names[0] not in {row["name"] for row in result}
    assert {row["name"] for row in result} == set(names[1:])


if __name__ == "__main__":
    test_ambiguous_horror_subject_and_generated_placement_do_not_leak_into_copy()
    test_provider_outage_preserves_full_emote_and_accessory_facts()
    test_registered_converge_reports_an_empty_scan()
    test_malformed_catalog_response_is_distinct_from_an_empty_catalog_sample()
    test_registered_sales_callback_discloses_partial_history_and_exact_period()
    test_experiment_baseline_uses_only_pre_change_snapshots()
    test_search_visibility_rotates_to_queries_without_recent_samples()
    test_cartoon_house_comparables_reject_unrelated_haunted_house()
    print("PASS grounded listing quality and imported sales command paths")
