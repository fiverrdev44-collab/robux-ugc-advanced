"""
chain.py — full pipeline. Brainstorm depth + FINAL action + statistical scoring.

Runs:
  1. Intent extraction
  2. Niche pre-check (deduped, family-fixed)
  3. Market scan
  4. Winner analysis
  5. Algo context
  6. Keyword intelligence
  7. Niche velocity / trajectory / concentration
  8. Description mining
  9. Big AI strategy prompt
  10. Focused title pass
  11. Smart pipeline
  12. Statistical title scoring
   13. Description (AI body)
  14. FINAL block
"""
import re
import json
import asyncio
from bot_core import get_db
from convergence_engine import ASSET_TO_FAMILY, FAMILIES
from category_configs import is_static_prop, strip_prop_words


def _astra_filter(titles, concept, family=None):
    """Platform guard + identity lock; static families skip motion checks."""
    try:
        from product_understanding import validate_title
    except Exception:
        return list(titles or [])
    from ugc_semantics import title_is_grounded
    return [t for t in (titles or [])
            if validate_title(concept, t, family)[0]
            and title_is_grounded(concept, t, family)[0]]


def _sanitize_titles(titles):
    """Strip wearable nouns from prop titles; drop empties/duplicates."""
    out, seen = [], set()
    for t in titles or []:
        cleaned = strip_prop_words(t)
        if len(cleaned.split()) < 2:
            continue
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            out.append(cleaned)
    return out


def _diverse_titles(titles, max_shared=2):
    """Keep options that are meaningfully different from earlier ones."""
    out = []
    for t in titles or []:
        toks = set((t or "").lower().split())
        if not toks:
            continue
        if all(len(toks & set(k.lower().split())) <= max_shared for k in out):
            out.append(t)
    return out


_FAMILY_MAP = {
    "headwear": "hair", "hat": "hair", "hats": "hair", "cap": "hair",
    "crown": "hair", "beanie": "hair", "beret": "hair", "hair": "hair",
    "face": "face", "neck": "neck", "shoulder": "shoulder",
    "front": "front", "back": "back", "waist": "waist",
    "shirt": "tops", "pants": "tops", "jacket": "back",
    "shoes": "other", "classic": "classic",
    "emote": "emotes", "dance": "emotes", "emotes": "emotes",
    "gear": "gear", "bundle": "bundle",
    "background": "backgrounds", "backgrounds": "backgrounds",
    "avatarbackground": "backgrounds", "avatar_background": "backgrounds",
    "avatar backgrounds": "backgrounds",
}

_HAT_WORDS = ("beanie", "hat", "cap", "beret", "crown", "bonnet",
              "visor", "snapback", "bucket hat", "fedora", "bowler")


def _map_family(label):
    if not label:
        return "hair"
    l = str(label).lower().strip()
    if l in FAMILIES:
        return l
    return _FAMILY_MAP.get(l, "hair")


_HAT_PATTERN = re.compile(
    r"\b(?:" + "|".join(re.escape(w) for w in _HAT_WORDS) + r")\b", re.I)

_DEFAULT_TYPE_WORDS = {
    "emotes": "emote, dance, animation",
    "headwear": "hat, beanie, cap, beret",
    "hair": "hair, bangs, ponytail",
    "face": "mask, glasses, face",
    "neck": "necklace, chain",
    "waist": "belt, waist, chain, bag",
    "back": "wings, cape, backpack",
    "shoulder": "shoulder accessory",
    "front": "chest accessory",
    "classic": "shirt, pants",
    "tops": "shirt, top",
    "clothing": "outfit, clothing",
    "gear": "gear, accessory",
    "backgrounds": "background, scene, environment",
}


def _detect_type_override(concept):
    # Word-boundary match: "that" must not be read as the hat type word.
    if not concept:
        return None
    if _HAT_PATTERN.search(concept):
        return "hat"
    return None


_FALLBACK_STOP = {
    "the", "a", "an", "for", "with", "and", "of", "to", "my", "your",
    "new", "best", "top", "roblox", "ugc", "item", "items", "cute",
    "aesthetic", "trendy", "viral", "featuring", "feature", "features",
    "that", "this", "these", "those", "read", "reads", "signs", "consists",
    "made", "looks", "look", "very", "really", "which", "who", "it",
}


def _short_concept(text, max_words=4):
    """Extract a short, title-safe core from a long vision description."""
    words = []
    for w in re.findall(r"[a-z0-9]+", (text or "").lower()):
        if len(w) < 3 or w in _FALLBACK_STOP:
            continue
        if w not in words:
            words.append(w)
    return " ".join(words[:max_words])


def _truncate_words(text, limit=50):
    out = ""
    for word in (text or "").split():
        candidate = f"{out} {word}".strip()
        if len(candidate) > limit:
            break
        out = candidate
    return out or (text or "")[:limit]

_TYPE_WORD = {
    "emotes": "Emote", "headwear": "Hat", "hair": "Hair", "face": "Face",
    "neck": "Necklace", "waist": "Belt", "front": "Chest", "back": "Back",
    "shoulder": "Shoulder", "classic": "Classic", "tops": "Top",
    "clothing": "Outfit", "gear": "Gear", "backgrounds": "Background",
}


def _fallback_intent(concept):
    """Deterministic intent used when the AI provider is unavailable."""
    text = (concept or "").strip().lower()
    words = _short_concept(concept, 8).split()
    fam = ""
    if any(w in words for w in ("emote", "dance", "animation")):
        fam = "emote"
    elif any(w in words for w in ("hat", "beanie", "cap", "crown", "beret")):
        fam = "headwear"
    elif any(w in words for w in ("hair", "bangs", "ponytail")):
        fam = "hair"
    primary = words[:3] or ["item"]
    return {
        "primary": primary,
        "synonyms": [],
        "style": [],
        "vibe": [],
        "colors": [],
        "references": [],
        "specific_moves": words[3:6],
        "title_verbs": [],
        "item_type": fam,
    }


def _fallback_titles(concept, family, n=8):
    """Deterministic, verification-friendly titles from the raw concept."""
    base = " ".join(w.capitalize() for w in _short_concept(concept, 3).split())
    base = base or "New Item"
    type_word = _TYPE_WORD.get(family, "Item")

    def _dedupe_words(text):
        out = []
        for w in text.split():
            if not out or out[-1].lower() != w.lower():
                out.append(w)
        return " ".join(out)

    has_type = type_word.lower() in [w.lower() for w in base.split()]
    if has_type:
        variants = [
            base,
            f"Cute {base}",
            f"{base} Aesthetic",
            f"Trendy {base}",
            f"{base} for Girls",
            f"{base} for Boys",
            f"Viral {base}",
            f"{base} Kawaii",
        ]
    else:
        variants = [
            f"{base} {type_word}",
            f"Cute {base} {type_word}",
            f"{base} {type_word} Aesthetic",
            f"Trendy {base} {type_word}",
            f"{base} {type_word} for Girls",
            f"{base} {type_word} for Boys",
            f"Viral {base} {type_word}",
            f"{base} Kawaii {type_word}",
        ]
    out, seen = [], set()
    for v in variants:
        v = _truncate_words(_dedupe_words(v), 50)
        if v.lower() not in seen:
            seen.add(v.lower())
            out.append(v)
    return out[:n]


def _fallback_description(concept, family):
    from description_quality import fallback_description

    return fallback_description(concept, family)


def run_chain(concept, family=None, parent_id=None, live_enrich=True):
    from gemini_brain import (
        extract_keywords, all_terms, synthesize_hybrid, _generate
    )
    from intel_common import classify_keyword
    from commands_ai import _build_allow_list
    from category_configs import get_category_config

    # ── Parent context ──
    parent_context = ""
    parent_name = None
    if parent_id:
        try:
            conn = get_db(); cur = conn.cursor()
            try:
                cur.execute("""
                    select name, description, favorite_count, price,
                           asset_type_id from items where id = %s
                """, (parent_id,))
                row = cur.fetchone()
                if row:
                    if row[4] == 92:
                        family = "backgrounds"
                    parent_name = row[0]
                    parent_context = (
                        f"\n=== PARENT ITEM (this is a VARIANT) ===\n"
                        f"Parent name: {row[0]}\n"
                        f"Parent favs: {row[2]:,} · price R${row[3]}\n"
                        f"Parent description: {(row[1] or '')[:200]}\n"
                        f"\nRULES FOR VARIANT:\n"
                        f"- KEEP core keywords from parent name\n"
                        f"- Add ONE new theme word (color/vibe/effect)\n"
                        f"- Don't drop words that made the parent a winner\n"
                    )
                    if not concept or concept.lower() in ("variant", "remix"):
                        concept = row[0]
            finally:
                cur.close(); conn.close()
        except Exception as e:
            print(f"[chain] parent load failed: {e}", flush=True)

    # ── Stage 1: Intent (AI, with deterministic fallback) ──
    try:
        intent = extract_keywords(concept)
    except Exception as e:
        print(f"[chain] keyword extraction failed: {type(e).__name__}: {e}",
              flush=True)
        intent = None
    if not intent:
        intent = _fallback_intent(concept)
        print("[chain] using deterministic intent fallback", flush=True)

    # Explicit background scene wording outranks an AI guess of "back".
    from product_understanding import classify_family as _classify_family
    from category_configs import resolve_family_name
    text_family, _ = _classify_family(concept)
    canonical_explicit = resolve_family_name(family) if family else None
    raw_family = family or intent.get("item_type", "unknown")
    if canonical_explicit == "backgrounds" or text_family == "backgrounds":
        family = "backgrounds"
    elif family and family in FAMILIES:
        family = family
    else:
        family = _map_family(raw_family)
    intent["item_type"] = family
    item_type = family

    # Shared product understanding: user text overrides inference; static
    # accessories carry no motion requirements.
    understanding = None
    try:
        from product_understanding import merge as _pu_merge
        understanding = _pu_merge(concept, api_family=None)
        if raw_family in ("unknown", "", None) and \
                understanding["family"] != "unknown":
            family = understanding["family"]
            item_type = family
    except Exception as e:
        print(f"[chain] product understanding skipped: {e}", flush=True)

    intent["item_type"] = family
    from ugc_semantics import (
        filter_intent_for_family, grounded_keyword,
        sanitize_generated_strategy, is_foreign_platform_description,
    )
    intent = filter_intent_for_family(intent, family, concept)
    terms = [t for t in all_terms(intent)
             if grounded_keyword(t, family, concept, for_alternative=True)]

    type_override = _detect_type_override(concept)
    if parent_name and not type_override:
        type_override = _detect_type_override(parent_name)
    # An explicit non-headwear family wins: a waist item is never a hat.
    if type_override == "hat" and family not in ("headwear", "hair"):
        type_override = None

    # ── Stage 2: Niche pre-check ──
    niche_data = []
    try:
        conn = get_db(); cur = conn.cursor()
        try:
            seen = set()
            for t in terms:
                t_clean = str(t).strip().lower().split()[0] if str(t).strip() else ""
                if len(t_clean) < 3 or t_clean in seen:
                    continue
                seen.add(t_clean)
                kw = classify_keyword(cur, t_clean, family)
                if kw:
                    niche_data.append(kw)
                if len(niche_data) >= 6:
                    break
        finally:
            cur.close(); conn.close()
    except Exception as e:
        print(f"[chain] niche pre-check failed: {e}", flush=True)

    # ── Stage 3: Market ──
    try:
        allow_list, top_items, stats = _build_allow_list(intent, 60, None, family)
    except Exception as e:
        return {"error": f"DB search failed: {e}"}

    allow_list = [
        word for word in (allow_list or [])
        if grounded_keyword(word, family, concept, for_alternative=True)
    ]
    if isinstance(stats, dict):
        stats = dict(stats)
        stats["opportunity_keywords"] = [
            kw for kw in (stats.get("opportunity_keywords") or [])
            if grounded_keyword(kw.get("word"), family, concept,
                                for_alternative=True)
        ]
    if not allow_list:
        return {"error": "Insufficient product-matching marketplace evidence; "
                         "no title will be recommended from unrelated keywords."}

    # ── Stage 4: Winner analysis ──
    winner_data = {}
    try:
        from winner_analysis import analyze_winners
        def _run_winner():
            c = get_db(); cu = c.cursor()
            try:
                return analyze_winners(
                    cu, terms, top_n=40,
                    asset_type_ids=(
                        get_category_config(family).get("asset_type_ids") or None
                    ),
                )
            finally:
                cu.close(); c.close()
        winner_data = _run_winner()
    except Exception as e:
        print(f"[chain] winner analysis failed: {e}", flush=True)

    # ── Stage 5: Algo context ──
    algo_ctx = ""
    try:
        from algo_brain import build_algo_context
        algo_ctx = build_algo_context(intent)
    except Exception as e:
        print(f"[chain] algo context failed: {e}", flush=True)

    # ── Stage 6: Keyword intelligence ──
    keyword_intel = None
    try:
        from gemini_brain import classify_keyword_intelligence
        comp_data = []
        for t in terms[:6]:
            t_clean = str(t).strip()
            if len(t_clean) < 3:
                continue
            c2 = get_db(); cu2 = c2.cursor()
            try:
                cu2.execute("""
                    SELECT COUNT(*),
                           COALESCE(PERCENTILE_CONT(0.5) WITHIN GROUP
                                    (ORDER BY favorite_count), 0)
                    FROM items
                    WHERE LOWER(name) LIKE %s AND favorite_count > 5
                      AND (%s::int[] IS NULL OR asset_type_id = ANY(%s))
                """, (f"%{t_clean}%",
                      get_category_config(family).get("asset_type_ids") or None,
                      get_category_config(family).get("asset_type_ids") or None))
                r = cu2.fetchone()
            finally:
                cu2.close(); c2.close()
            if r:
                comp_data.append({
                    "keyword": t_clean,
                    "comp": int(r[0] or 0),
                    "median_favs": int(r[1] or 0),
                    "median_price": 0,
                })
        if comp_data:
            keyword_intel = classify_keyword_intelligence(
                comp_data[0]["keyword"], comp_data, family
            )
    except Exception as e:
        print(f"[chain] keyword intelligence failed: {e}", flush=True)

    # ── Stage 7: Niche velocity ──
    niche_intel = None
    try:
        from market_velocity import build_niche_intel
        seed_keywords = []
        for t in terms:
            tc = str(t).strip().lower()
            if len(tc) >= 3 and tc not in seed_keywords:
                seed_keywords.append(tc)
            if len(seed_keywords) >= 4:
                break
        if seed_keywords:
            cat_ids = None
            try:
                cat_ids = get_category_config(family).get("asset_type_ids") or None
            except Exception:
                cat_ids = None

            def _run_niche():
                c = get_db(); cu = c.cursor()
                try:
                    return build_niche_intel(cu, seed_keywords, asset_ids=cat_ids)
                finally:
                    cu.close(); c.close()

            niche_intel = _run_niche()
    except Exception as e:
        print(f"[chain] niche intel failed: {e}", flush=True)

    # ── Stage 8: Description mining ──
    desc_examples = []
    desc_cohort_evidence = {}
    try:
        from desc_forge import _fetch_description_cohorts
        seed_kw = None
        if concept:
            parts = str(concept).strip().split()
            if parts:
                first = parts[0]
                if ":" in first:
                    first = first.split(":", 1)[1]
                seed_kw = first
        if not seed_kw and intent.get("specific_moves"):
            seed_kw = intent["specific_moves"][0]
        if not seed_kw and allow_list:
            seed_kw = allow_list[0]
        if seed_kw:
            seed_kw = str(seed_kw).strip().split()[0]
            if len(seed_kw) >= 3:
                rows, desc_cohort_evidence = _fetch_description_cohorts(
                    seed_kw, family=family, limit=10
                )
                if rows:
                    desc_examples = [
                        row for row in rows
                        if len(row) > 1
                        and not is_foreign_platform_description(row[0], row[1])
                    ][:3]
    except Exception as e:
        print(f"[chain] desc mining failed: {e}", flush=True)

    # ── Best niche keyword ──
    best_niche_kw = None
    best_niche_bucket = None
    best_obj = None
    if niche_data:
        best_obj = min(niche_data, key=lambda x: (
            1 if x["bucket"] == "GOLD" else
            2 if x["bucket"] == "OPPORTUNITY" else
            3 if x["bucket"] == "VIRGIN" else
            4 if x["bucket"] == "NEUTRAL" else 5
        ))
        if (best_obj.get("demand_live", 0) > 0
                and grounded_keyword(best_obj.get("keyword"), family, concept,
                                     for_alternative=True)):
            best_niche_kw = best_obj["keyword"]
            best_niche_bucket = best_obj["bucket"]
        else:
            best_niche_kw = None
            best_niche_bucket = "UNPROVEN"

    # ── Stage 9: Big strategy prompt ──
    synth = {}
    from category_creator_learning import emerging_title_terms, lookup_creator_learning
    from description_quality import fact_source

    background_market = None
    if family == "backgrounds":
        from background_opportunities import lookup_background_opportunities
        background_market = lookup_background_opportunities({}, fact_source(concept), db_factory=get_db)
    creator_evidence = lookup_creator_learning(family, db_factory=get_db)
    recent_terms = emerging_title_terms(creator_evidence, fact_source(concept))
    recent_creator_note = ""
    if recent_terms:
        words = ", ".join(f"{p['term']} ({p['creators']} creators)" for p in recent_terms)
        recent_creator_note = (
            f"Recent same-category listings gaining favorites repeat these brief-aligned words: {words}. "
            "Use a term only if it makes the product immediately clearer. "
            "Treat this as sampled wording context. Keep the name original."
        )

    try:
        concept_for_ai = concept
        if parent_context:
            concept_for_ai = f"{concept}\n{parent_context}"

        # Measured outcomes from the creator's own catalog inform the options.
        try:
            from learning import format_learning_context
            conn_l = get_db(); cur_l = conn_l.cursor()
            try:
                # Evaluation guard: live generation never sees outcomes
                # unless the explicit learning flag is enabled.
                _learning = (format_learning_context(cur_l, item_id=parent_id)
                             if os.getenv("ASTRA_LEARNING_IN_GENERATION", "0") == "1"
                             else "")
            finally:
                cur_l.close(); conn_l.close()
            if _learning:
                concept_for_ai = f"{concept_for_ai}\n\n{_learning}"
                print("[chain] measured-outcome context attached", flush=True)
        except Exception as e:
            print(f"[chain] learning context skipped: {e}", flush=True)

        synth = synthesize_hybrid(
            concept_for_ai, allow_list, top_items, stats,
            item_type, intent.get("trend_source", "none"),
            {"direct_matches": stats.get("direct_matches", 0),
             "expansion_used": stats.get("expansion_used", False),
             "expanded_terms": stats.get("expanded_terms", []),
             "failed_terms": stats.get("failed_terms", []),
             "reasoning": stats.get("reasoning", "")},
            None, intent.get("specific_moves", []),
            winner_data, algo_ctx, keyword_intel, niche_intel,
        ) or {}
    except Exception as e:
        print(f"[chain] synth failed: {e}", flush=True)

    synth = sanitize_generated_strategy(synth, family, concept)

    # Static props (sign/fence/board) must never take wearable nouns.
    if is_static_prop(concept):
        for _k in ("titles_safe", "titles_differentiated",
                   "titles_longtail", "titles_viral"):
            if synth.get(_k):
                synth[_k] = _sanitize_titles(synth[_k])
        print("[chain] static prop gate applied", flush=True)

    # Astra guards also apply before any title is scored or displayed.
    for _k in ("titles_safe", "titles_differentiated", "titles_longtail",
               "titles_viral"):
        if synth.get(_k):
            synth[_k] = _astra_filter(synth[_k], concept, family)

    # ── Stage 10: Focused title pass ──
    try:
        cfg = get_category_config(family)
        if type_override == "hat" and family in ("headwear", "hair"):
            type_words = "hat, beanie, cap, beret, crown, visor"
        else:
            type_words = (", ".join(cfg.get("type_words", [])[:6])
                          or _DEFAULT_TYPE_WORDS.get(family, "accessory"))

        archetypes = "\n".join(
            f"- {a}" for a in cfg.get("title_archetypes", [])[:5]
        )
        top_comp_lines = "\n".join(
            f"- {it.get('name', '')[:60]} ({it.get('favourite_count', 0):,}♥)"
            for it in top_items[:8]
        ) or "(none)"

        keyword_rule = ""
        if best_niche_kw and best_niche_bucket in ("GOLD", "OPPORTUNITY", "VIRGIN"):
            keyword_rule = (
                f"\n=== SAMPLED NICHE WORDING ===\n"
                f"`{best_niche_kw}` can be tested when it fits the product. "
                f"Use it only if it makes the title easier to understand.\n"
            )

        parent_rule = ""
        if parent_name:
            parent_rule = (
                f"\n=== VARIANT RULE ===\n"
                f"Variant of `{parent_name}`. Keep core keywords.\n"
            )

        focused_prompt = f"""Name this item the way an experienced UGC seller would describe it to a buyer.
Generate EXACTLY 10 titles for a Roblox {family} item.

CONCEPT: {concept}
{recent_creator_note}

REAL COMPETITORS (study, do NOT copy):
{top_comp_lines}

TYPE WORDS (every title ends with one): {type_words}

STRUCTURES:
{archetypes}

ALLOW-LIST:
{', '.join(allow_list[:80])}
{keyword_rule}{parent_rule}
RULES:
1. Every title = 3-5 tokens
2. Every title ends with a type word
3. Every title is UNIQUE
4. No generic fluff unless in allow-list
5. Titles read as real product names

OUTPUT — ONLY JSON:
{{
  "titles_safe": ["...", "...", "..."],
  "titles_differentiated": ["...", "...", "..."],
  "titles_longtail": ["...", "..."],
  "titles_viral": ["...", "..."]
}}
"""
        focused_raw = _generate(focused_prompt, json_mode=True,
                                temperature=0.85, max_tokens=1500)
        if focused_raw:
            try:
                focused_data = json.loads(focused_raw)
            except Exception:
                m = re.search(r"\{.*\}", focused_raw, re.DOTALL)
                focused_data = json.loads(m.group(0)) if m else {}
            if focused_data:
                for key in ("titles_safe", "titles_differentiated",
                            "titles_longtail", "titles_viral"):
                    if focused_data.get(key):
                        synth[key] = focused_data[key]
    except Exception as e:
        print(f"[chain] focused title pass failed: {e}", flush=True)

    synth = sanitize_generated_strategy(synth, family, concept)
    # The focused pass can reintroduce wearable nouns or platform words.
    if is_static_prop(concept):
        for _k in ("titles_safe", "titles_differentiated",
                   "titles_longtail", "titles_viral"):
            if synth.get(_k):
                synth[_k] = _sanitize_titles(synth[_k])
    for _k in ("titles_safe", "titles_differentiated", "titles_longtail",
               "titles_viral"):
        if synth.get(_k):
            synth[_k] = _astra_filter(synth[_k], concept, family)

    # ── Stage 10b: Staged verification ──
    verification_audit = None
    try:
        from verification import verify_synth, facts_from_stats
        niche_extra = {}
        if best_obj:
            niche_extra = {
                "supply": best_obj.get("supply", 0),
                "demand": best_obj.get("demand", 0),
                "median_favs": best_obj.get("median_favs", 0),
            }

        def _verify():
            conn_v = get_db(); cur_v = conn_v.cursor()
            try:
                facts = facts_from_stats(stats, niche_extra)
                return verify_synth(cur_v, synth, allow_list, family, facts,
                             actual_bucket=best_niche_bucket,
                             item_name=concept)
            finally:
                cur_v.close(); conn_v.close()

        synth, verification_audit = _verify()
        synth = sanitize_generated_strategy(synth, family, concept)
    except Exception as e:
        print(f"[chain] verification failed: {e}", flush=True)
        if not isinstance(synth, dict):
            synth = {}
        for key in ("titles_safe", "titles_differentiated",
                    "titles_longtail", "titles_viral"):
            synth[key] = []
        verification_audit = {
            "error": type(e).__name__,
            "verified": 0,
            "rejected": [],
            "metrics": {},
            "claims": [],
            "pivots": [],
        }

    # ── Stage 11: Smart pipeline ──
    pipeline_report = None
    try:
        from smart_pipeline import run_full_pipeline
        from rising_gaps import CATEGORY_MAP
        cfg = get_category_config(family)

        ai_titles = []
        for k in ("titles_safe", "titles_differentiated",
                  "titles_longtail", "titles_viral"):
            ai_titles.extend(synth.get(k) or [])

        cat_ids = None
        try:
            if family in CATEGORY_MAP:
                cat_ids = CATEGORY_MAP[family]
            else:
                cat_ids = cfg.get("asset_type_ids") or None
        except Exception:
            cat_ids = None

        def _pipeline():
            return run_full_pipeline(
                description=concept, intent=intent, item_type=family,
                category_asset_ids=cat_ids, ai_titles=ai_titles,
                live_enrich=live_enrich, db_factory=get_db,
            )

        pr = _pipeline()
        if pr and pr.get("report"):
            pipeline_report = pr["report"]
    except Exception as e:
        print(f"[chain] smart pipeline failed: {e}", flush=True)

    # ── Stage 12: Statistical title scoring ──
    scored_titles = []
    try:
        from title_scorer import score_titles_batch, pick_champion
        all_titles = []
        for k in ("titles_safe", "titles_differentiated",
                  "titles_longtail", "titles_viral"):
            all_titles.extend(synth.get(k) or [])
        if not all_titles:
            all_titles = _fallback_titles(concept, family)
            print("[chain] using deterministic title fallback", flush=True)
        if is_static_prop(concept):
            all_titles = _sanitize_titles(all_titles)
        all_titles = _astra_filter(all_titles, concept, family)
        all_titles = _diverse_titles(all_titles)
        if all_titles:
            scored_titles = score_titles_batch(all_titles, family=family)
    except Exception as e:
        print(f"[chain] title scoring failed: {e}", flush=True)

    try:
        from opportunity_score import lane_priority
        verified_metrics = (verification_audit or {}).get("metrics") or {}
        for sc in scored_titles:
            opp = (verified_metrics.get(sc["title"]) or {}).get("opportunity") or {}
            sc["opportunity"] = opp
            sc["final_score"] = sc["score"]
        scored_titles.sort(
            key=lambda x: (lane_priority(x.get("opportunity")), x["final_score"]),
            reverse=True,
        )
    except Exception as e:
        print(f"[chain] opportunity rerank failed: {e}", flush=True)

    # Do not recommend names marked DEAD or SATURATED as winners.
    # They may still be seen in the internal audit, never the final pick.
    from opportunity_score import lane_priority as _lane_priority
    scored_titles = [
        sc for sc in scored_titles
        if _lane_priority(sc.get("opportunity")) > 0
    ]

    # ── Stage 12b: 80% confidence intervals ──
    confidence_data = None
    try:
        from confidence import build_confidence
        conf_phrase = (scored_titles[0]["title"] if scored_titles
                       else (best_niche_kw or concept))
        conf_price = (stats.get("price_avg") or 0)

        def _confidence():
            conn_c = get_db(); cur_c = conn_c.cursor()
            try:
                return build_confidence(
                    cur_c, family=family, phrase=conf_phrase, price=conf_price
                )
            finally:
                cur_c.close(); conn_c.close()

        confidence_data = _confidence()
    except Exception as e:
        print(f"[chain] confidence failed: {e}", flush=True)

    # ── Stage 13: Description (AI body only — tags removed) ──
    merged_description = None
    description_audit = None
    try:
        ai_body = (synth.get("seo_description") or "").strip()
        ai_body_lines = [
            ln for ln in ai_body.split("\n")
            if not ln.strip().lower().startswith(("tags:", "tags "))
        ]
        merged_description = "\n".join(ai_body_lines).strip() or None
        if not merged_description:
            merged_description = _fallback_description(concept, family)

        # A title's marketplace evidence is not evidence of description CTR.
        # Refuse generic AI copy and statements unsupported by creator facts.
        from description_quality import finalize_description
        # A weak AI draft gets at most one bounded editorial rewrite, then a
        # factual local fallback; never use marketplace metrics as copy claims.
        quality = finalize_description(
            merged_description, concept, family,
            title=(scored_titles[0]["title"] if scored_titles else ""),
            rewrite_fn=(lambda prompt: _generate(
                prompt, json_mode=False, temperature=0.65, max_tokens=260
            )) if ai_body else None,
        )
        merged_description = quality["text"]

        description_audit = {
            "quality_status": quality["quality_status"],
            "quality_fallback_reason": quality["initial_rejection"],
            "rewrite_attempted": quality["rewrite_attempted"],
            "primary_keyword": (
                scored_titles[0]["breakdown"][0]["word"]
                if scored_titles and scored_titles[0].get("breakdown")
                else None
            ),
            "primary_demand": (
                scored_titles[0]["breakdown"][0]["demand"]
                if scored_titles and scored_titles[0].get("breakdown")
                else 0
            ),
            "family": family,
        }
    except Exception as e:
        print(f"[chain] description merge failed: {e}", flush=True)

    return {
        "background_market": background_market,
        "concept": concept,
        "parent_name": parent_name,
        "parent_id": parent_id,
        "is_variant": bool(parent_id),
        "family": family,
        "item_type": item_type,
        "type_override": type_override,
        "terms": terms,
        "niche": niche_data,
        "best_niche_kw": best_niche_kw,
        "best_niche_bucket": best_niche_bucket,
        "stats": stats,
        "top_items": top_items[:5],
        "allow_list": allow_list[:20],
        "desc_examples": desc_examples,
        "desc_cohort_evidence": desc_cohort_evidence,
        "creator_evidence": creator_evidence,
        "synth": synth,
        "pipeline_report": pipeline_report,
        "niche_intel": niche_intel,
        "scored_titles": scored_titles,
        "merged_description": merged_description,
        "description_audit": description_audit,
        "verification": verification_audit,
        "confidence": confidence_data,
    }


def format_chain(result):
    if result.get("error"):
        return [f"❌ {result['error']}"]

    # This formatter runs separately from run_chain(), including during
    # !revive. Imports and context local to run_chain are NOT in scope here.
    # Keep reporting deterministic even after a valid generation succeeds.
    from ugc_semantics import sanitize_generated_strategy

    family = result.get("family") or "unknown"
    concept = result.get("concept") or ""
    parent_id = result.get("parent_id")
    chunks = []
    synth = result.get("synth") or {}
    s = result["stats"]

    # ── HEADER ──
    type_label = result.get("type_override") or result['item_type']
    if result.get("is_variant") and result.get("parent_name"):
        chunks.append(
            f"# 🔗 CHAIN — VARIANT\n"
            f"_Parent: `{result['parent_name'][:60]}`_\n"
            f"_Family: `{result['family']}` · Type: `{type_label}`_"
        )
    else:
        chunks.append(
            f"# 🔗 CHAIN — `{result['concept'][:60]}`\n"
            f"_Family: `{result['family']}` · Type: `{type_label}`_"
        )

    from category_creator_learning import format_emerging_creators
    emerging = format_emerging_creators(result.get("creator_evidence"), concept)
    if emerging:
        chunks.append(emerging)

    # ── NICHE ──
    if result["niche"]:
        emoji_map = {
            "GOLD": "🟢", "OPPORTUNITY": "🔵",
            "NEUTRAL": "⚪", "SATURATED": "🔴",
            "VIRGIN": "💎", "GHOST": "🪦",
        }
        lines = ["## 🎯 Niche check"]
        for k in result["niche"]:
            e = emoji_map.get(k["bucket"], "⚪")
            lines.append(
                f"{e} `{k['keyword']}` — **{k['bucket']}** · "
                f"supply {k['supply']} · median {k['median_favs']}♥ · "
                f"suggestion rows {k.get('demand_live', k['demand'])} "
                f"(stored autocomplete score {k.get('demand_volume', 0):,})"
                + ("" if k.get("demand_reliable", True)
                   else " · low-confidence")
            )
        chunks.append("\n".join(lines))

    # ── MARKET ──
    chunks.append(
        f"## 📊 Market\n"
        f"• Items matched: **{s.get('count', 0):,}**\n"
        f"• Avg favs: **{s.get('avg_favs', 0):,}** · "
        f"median **{s.get('median_favs', 0):,}**\n"
        f"• Winner bar (top 10%): **{s.get('winner_favs', 0):,}** favs\n"
        f"• Avg price: **R${s.get('price_avg', 0)}**"
    )

    # ── OPPORTUNITY ──
    if s.get("opportunity_keywords"):
        lines = ["## 🕳️ Top opportunity keywords"]
        for kw in s["opportunity_keywords"][:8]:
            lines.append(
                f"• `{kw['word']}` — {kw['count']} items, avg {kw['avg_favs']:,}♥"
            )
        chunks.append("\n".join(lines))

    # ── NICHE INTEL ──
    niche_intel = result.get("niche_intel")
    if niche_intel:
        try:
            from market_velocity import format_niche_intel_for_prompt
            body = format_niche_intel_for_prompt(niche_intel)
            for i in range(0, len(body), 1900):
                chunks.append(body[i:i+1900])
        except Exception:
            pass

    # ── COMPETITORS ──
    if result["top_items"]:
        lines = ["## 🥊 Top competitors"]
        for it in result["top_items"]:
            name = (it.get("name") or "")[:60]
            favs = it.get("favourite_count") or 0
            price = it.get("price") or 0
            lines.append(f"• `{name}` — {favs:,}♥ · R${price}")
        chunks.append("\n".join(lines))

    # ── REAL DESCRIPTIONS ──
    if result["desc_examples"]:
        lines = ["## 📝 Description research examples (favorites ≠ sales)"]
        cohort = result.get("desc_cohort_evidence") or {}
        lines.append(
            f"Established candidates: {cohort.get('established_candidates', 0)} · "
            f"measured rising candidates: {cohort.get('measured_rising_candidates', 0)} · "
            f"growth status: {cohort.get('rising_status', 'unavailable')}"
        )
        for name, desc, favs, price in result["desc_examples"]:
            d = (desc or "").strip().replace("\n", " ")[:150]
            lines.append(f"**{name[:50]}** — {favs:,}♥\n_{d}_")
        chunks.append("\n".join(lines))

    # ── AI STRATEGY ──
    if synth:
        synth = sanitize_generated_strategy(synth, result["family"],
                                            result["concept"])
        for key, header in [
            ("search_diagnosis",  "## 🔍 Search Diagnosis"),
            ("positioning",       "## 🎯 Positioning"),
            ("market_diagnosis",  "## 📊 Market Diagnosis"),
            ("winner_blueprint",  "## 🏆 Winner Blueprint"),
            ("saturation_verdict","## ⚠️ Saturation Summary"),
        ]:
            v = synth.get(key)
            if v:
                chunks.append(f"{header}\n{v}")

        if synth.get("killer_keywords"):
            kw = ", ".join(f"`{k}`" for k in synth["killer_keywords"][:15])
            chunks.append(f"## 🎯 Killer keywords\n{kw}")
        if synth.get("cross_promotion_play"):
            chunks.append(f"## 🔗 Cross-Promotion\n{synth['cross_promotion_play']}")
        if synth.get("social_playbook"):
            chunks.append(f"## 📱 Social Playbook\n{synth['social_playbook']}")
        if synth.get("cultural_ammo"):
            chunks.append(f"## 🎭 Cultural Context\n{synth['cultural_ammo']}")
        if synth.get("bonus_plays"):
            lines = ["## 💎 Bonus Plays"]
            for b in synth["bonus_plays"][:5]:
                lines.append(f"• {b}")
            chunks.append("\n".join(lines))

    # ── MERGED DESCRIPTION (AI body) ──
    merged = result.get("merged_description")
    audit = result.get("description_audit") or {}
    if merged:
        chunks.append(
            f"## ✨ Suggested description (copy-paste)\n```\n"
            f"{merged[:1500]}\n```"
        )
        if audit:
            audit_lines = [
                "**🔍 Description audit:**",
                f"• Primary keyword: `{audit.get('primary_keyword', '?')}` "
                f"(autocomplete proxy {audit.get('primary_demand', 0)}, search volume unknown)",
            ]
            chunks.append("\n".join(audit_lines))

    # ── 10 TITLES ──
    if synth:
        title_groups = [
            ("🟢 SAFE (mirror winners)",         synth.get("titles_safe") or []),
            ("🎯 DIFFERENTIATED (unique angle)", synth.get("titles_differentiated") or []),
            ("🔎 LONG-TAIL SEO (4+ keywords)",   synth.get("titles_longtail") or []),
            ("🎨 CREATIVE (grounded theme)",      synth.get("titles_viral") or []),
        ]
        if any(g for _, g in title_groups):
            lines = ["# 📝 10 TITLES\n"]
            for gname, group_titles in title_groups:
                if not group_titles:
                    continue
                lines.append(f"**{gname}**")
                for t in group_titles:
                    lines.append(f"• `{t}`")
                lines.append("")
            chunks.append("\n".join(lines))

    # ── SMART PIPELINE ──
    if result.get("pipeline_report"):
        rep = result["pipeline_report"]
        for i in range(0, len(rep), 1900):
            chunks.append(rep[i:i+1900])

    # ── STATISTICAL TITLE RANKING ──
    scored = result.get("scored_titles") or []
    if scored:
        lines = ["# 📊 STATISTICAL TITLE RANKING\n",
                 "_Real word-lift × search-demand × freshness from DB._\n"]
        for i, sc in enumerate(scored[:5], 1):
            gap_part = f" · gap {sc.get('visibility_gap', 0):.0f}" \
                       if sc.get("visibility_gap", 0) >= 5 else ""
            opp = sc.get("opportunity") or {}
            opp_part = (
                f" · {opp.get('verdict')} · visibility proxy (unvalidated) {opp.get('ctr_proxy')}/100"
                if opp else ""
            )
            lines.append(
                f"**#{i} `{sc['title']}`** — score **{sc.get('final_score', sc['score'])}**"
                + (f" (raw {sc['score']})" if sc.get('final_score') is not None
                   and sc.get('final_score') != sc['score'] else "")
                + gap_part + opp_part
                + (f" · no exact match in the stored sample" if sc['exact_matches'] == 0
                   else f" · {sc['exact_matches']} matches")
            )
            for b in sorted(sc["breakdown"],
                            key=lambda x: x["contribution"],
                            reverse=True)[:4]:
                if b.get("no_data"):
                    vol = b.get("demand_volume", 0)
                    vol_str = f" · autocomplete score {vol:,}" if vol else ""
                    lines.append(f"   ⚫ `{b['word']}` — no niche data "
                                 f"({b['demand']} live{vol_str}) → +0.0")
                    continue
                lift = b["lift"]
                if lift >= 2.5: emoji = "🟢"
                elif lift >= 1.5: emoji = "🔵"
                elif lift >= 1.0: emoji = "⚪"
                elif lift >= 0.5: emoji = "🟠"
                else: emoji = "🔴"
                gap = b.get("visibility_gap", 0)
                gap_str = f" · gap {gap:.0f}" if gap >= 5 else ""
                vol = b.get("demand_volume", 0)
                vol_str = f" · autocomplete score {vol:,}" if vol else ""
                lines.append(
                    f"   {emoji} `{b['word']}` lift {lift}× "
                    f"({b['sample']} items · {b['demand']} live{vol_str}"
                    f"{gap_str}) → +{b['contribution']}"
                )
            if sc.get("bigram"):
                lines.append(f"   🎯 bigram `{sc['bigram']}` → +{sc['bigram_bonus']}")
            lines.append("")
        body = "\n".join(lines)
        for i in range(0, len(body), 1900):
            chunks.append(body[i:i+1900])

    # ── VERIFICATION + CONFIDENCE ──
    try:
        from verification import format_audit
        body = format_audit(result.get("verification"))
        if body:
            chunks.append(body)
    except Exception:
        pass
    try:
        from confidence import format_confidence
        body = format_confidence(result.get("confidence"))
        if body:
            chunks.append(body)
    except Exception:
        pass

    # ── ASSESSMENT BLOCK ──
    # Options and tradeoffs; the creator makes the decision.
    final_lines = ["# 🧭 ASSESSMENT & OPTIONS",
                   "_Ranked options and evidence. Nothing is applied automatically._"]
    try:
        from opportunity_score import lane_priority
    except Exception:
        def lane_priority(_opp):
            return 1

    if scored:
        champion = scored[0]["title"]
        backup = scored[1]["title"] if len(scored) > 1 else None
        final_lines.append(f"**1. Name:** `{champion}`  ← top-ranked candidate")
        if lane_priority(scored[0].get("opportunity")) == 0:
            final_lines.append(
                "**⚠️ Lane warning:** every surviving name is SATURATED. "
                "Treat this as a test, not an open lane."
            )
        if backup:
            final_lines.append(f"**2. Backup name:** `{backup}`")
    else:
        titles = []
        for key in ("titles_differentiated", "titles_safe", "titles_viral"):
            titles.extend(synth.get(key) or [])
        if titles:
            final_lines.append(f"**1. Name:** `{titles[0]}`")
            if len(titles) > 1:
                final_lines.append(f"**2. Backup name:** `{titles[1]}`")
        else:
            final_lines.append("**1. Name:** (no titles generated)")

    if merged:
        final_lines.append("**3. Paste description** (from above block)")

    if result.get("best_niche_kw"):
        final_lines.append(
            f"**4. Niche:** `{result['best_niche_kw']}` = "
            f"{result['best_niche_bucket']}"
        )
    if scored:
        champ_opp = scored[0].get("opportunity") or {}
        if champ_opp:
            final_lines.append(
                f"**Title lane from stored evidence:** {champ_opp.get('verdict')} · "
                f"stored autocomplete score {champ_opp.get('demand_volume', 0):,} · "
                f"supply {champ_opp.get('supply', 0)} · "
                f"exact {champ_opp.get('exact', 0)}"
            )

    if s.get("price_avg"):
        final_lines.append(f"**5. Price:** R${s.get('price_avg', 0)}")

    # Apply the encoded UGC playbook to the chosen title/price.
    try:
        from ugc_playbook import audit_title, audit_price
        if scored:
            issues = audit_title(scored[0]["title"])
            if issues:
                final_lines.append(
                    "**Playbook check:** " + "; ".join(issues[:3])
                )
        if s.get("price_avg"):
            note = audit_price(s.get("price_avg"))
            if note:
                final_lines.append(f"**Pricing note:** {note}")
    except Exception:
        pass

    final_lines.append("**If you choose it:** test one title change at a time and record real favorites and units.")
    final_lines.append("**Later check:** run `!verdict <new_item_id>` in 14 days")

    try:
        from astra import format_astra
        analysis = {
            "culture": f"{family} niche; {s.get('direct_matches', 0)} direct matches",
            "buyer_intent": f"searches combining '{concept[:50]}' with style words",
            "keyword_plan": f"anchor '{result.get('best_niche_kw') or concept[:40]}'",
            "evidence_limits": "limited live sample; DB favorites coverage is partial",
        }
        angles = ["safe", "differentiated", "longtail", "viral"]
        astra_titles = [{"title": x["title"], "angle": angles[min(i, 3)]}
                        for i, x in enumerate(scored[:5])]
        brief = {
            "showcase": "Category-appropriate preview; do not imply animation in a static product.",
            "experiment": "one variant vs control for 7 days; compare favorites and units.",
        }
        final_lines.append("\n" + format_astra(analysis, astra_titles,
                                               merged or "", brief))
    except Exception as e:
        print(f"[chain] astra block skipped: {e}", flush=True)

    # Auto-record the generated run (angles/titles/chosen) for attribution.
    try:
        from creator_memory import record_run
        conn_r = get_db(); cur_r = conn_r.cursor()
        try:
            record_run(
                cur_r, concept, [x["title"] for x in scored[:5]],
                chosen_title=(scored[0]["title"] if scored else None),
                asset_type=family, item_id=parent_id)
            conn_r.commit()
            print("[chain] astra run recorded", flush=True)
        finally:
            cur_r.close(); conn_r.close()
    except Exception as e:
        print(f"[chain] astra record skipped: {e}", flush=True)

    chunks.append("\n".join(final_lines))

    if result.get("background_market"):
        from background_opportunities import format_opportunity_evidence
        from background_intelligence import discord_chunks
        chunks.extend(discord_chunks(format_opportunity_evidence(result["background_market"])))
    if family == "backgrounds":
        from background_intelligence import background_listing_text
        chunks = [clean for chunk in chunks if (clean := background_listing_text(chunk)).strip()]
    return chunks
