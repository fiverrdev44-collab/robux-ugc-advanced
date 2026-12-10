"""Regressions for a real Rapture underwater scene when image vision fails.

No live model, Roblox endpoint, production database, or asset changes.
"""
from background_intelligence import scene_phrase
from background_review import build_multi_pass_review, format_multi_pass_review

RAPTURE = (
    "BioShock Rapture-inspired underwater city observation room. "
    "Massive panoramic window overlooking mysterious blue underwater skyscrapers, "
    "dark teal Art Deco-style architecture, tiled floor, glowing amber lights, "
    "floating particles, and deep ocean atmosphere. "
    "Static Roblox Avatar Background (AssetType 92), with open foreground "
    "space for the avatar. Research same-category marketplace titles."
)


def test_notes_only_review_discloses_visual_uncertainty():
    result = build_multi_pass_review(
        {"creator_notes_only": True, "visual_verification": "unavailable"},
        [{"bytes": b"offline", "mime": "image/jpeg"}], RAPTURE,
        {"ok": False, "search_checks": [], "top_competitors": []},
        None, lambda *args, **kwargs: None,
        {"status": "unavailable", "angles": []},
        {"status": "insufficient", "patterns": []},
    )
    assert result.get("passes", {}).get("initial_vision") == "creator_notes_only"
    assert result.get("passes", {}).get("independent_vision") == "unavailable"
    if result.get("status") == "ok":
        rendered = format_multi_pass_review(result)
        assert "creator_notes_only" in rendered
        assert result.get("winner", "").endswith("Background")


NUKE = (
    "Counter-Strike 2 (CS2) Nuke Bombsite B. The attached image shows the iconic "
    "underground nuclear reactor facility, blue industrial walls, yellow machinery, "
    "illuminated glass flooring, central ramp and red B-site sign. Analyze the actual "
    "image and research Roblox Avatar Backgrounds (AssetType 92) using stored "
    "marketplace data and live marketplace verification. Investigate CS2, CSGO, "
    "Counter-Strike, Nuke, gaming map backgrounds, industrial environments and "
    "comparable successful gaming backgrounds including TF2 and GMod. Identify "
    "relevant top creators, measured favorite growth, early traction, competition, "
    "search visibility and naming patterns. Compare CS2 Nuke B Site Background, "
    "CS2 Nuke Background and CS2 Nuke Bombsite B Background against stronger alternatives."
)


def test_nuke_notes_survive_vision_failure():
    from background_intelligence import creator_named_subject, named_ip_caution
    from background_creative_titles import creative_lane_candidates, brand_sensitive_title
    assert scene_phrase({}, NUKE) == "nuclear reactor"
    assert creator_named_subject(NUKE) == "cs2 nuke"
    assert named_ip_caution({}, NUKE)
    assert brand_sensitive_title("CS2 Nuke Background", NUKE) == "cs2"
    assert "Nuclear Reactor Background" in creative_lane_candidates({}, NUKE)


if __name__ == "__main__":
    test_nuke_notes_survive_vision_failure()
    test_notes_only_review_discloses_visual_uncertainty()
    print("PASS Rapture background image vision outage and creator-text fallback")
