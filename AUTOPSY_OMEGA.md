# Autopsy Omega delivery checklist

- [x] Inspect production, migrations, authorization, DM routing, scanner, sales and recovery. No AGENTS.md present.
- [x] Evidence, provenance, sliding windows and quality gates
- [x] Peers, niche, positioning, decision rules and scenarios
- [x] Grounded title recovery, personal signals and variants
- [x] Durable memory and confirmed interventions
- [x] Discord and natural language integration
- [x] Offline regression, PostgreSQL fixtures, concurrency and benchmarks
- [x] Release review. Track final checks and production verification through PR #79 and main Actions runs.

## Audit at b92a706

The owner policy routes the registered command and conversation diagnose_item to commands_intel.
That callback refreshed before checking sufficiency, held a connection across HTTP, conflated fetched and created dates, took max of title-based lifetime and recent counts, and handed it to choose_protocol. Even one sale qualified. Its keyword, pivot, AI, subsequent live checks and peer reports could disagree. peer_autopsy required over 100 favorites and sorted by popularity. pivot_history had no applied state. A generated proposal could be auto-inferred from metadata and repeated application reset the clock. Legacy summary was public. Generic maturity language filtering did not validate causal claims. Database setup skips DDL by default.

Oracle was active, 235691 items, 4114 backgrounds, 1055 with seven-day history, only three worker panels and 54 placements at 10:28 UTC on 2026-12-27. Discovery commits partial pages before deferral and persists cooldown separately. Absence in inventory is not a failed search. No business data is needed in public logs.

## Operator guide

Use a direct message. The registered owner command accepts a numeric ID or Roblox catalog URL and factual scene notes. In a server the report goes by DM. The owner gate applies again to every button and expires after five minutes.

- Send `!autopsy <id>` for one full report. A catalog URL also works. Optional factual notes can clarify a subject. The first page includes the top draft, up to ten distinct alternatives and listing evidence even on day one. The menu opens additional evidence in the same message.
- The 14-day guard concerns performance judgments and intervention eligibility. The visible NEW LISTING label maps to TOO_EARLY internally. Drafts are suggestions only. A new listing never creates an applied experiment. Missing or sparse weekly windows use actual shorter intervals when available, with no extrapolation.
- Naming checks notes and the title, then a short description with one recognized subject if necessary. Only supported literal details and approved editorial frames can enter the listing-specific pool. Description-only drafts need confirmation and cannot create a recovery proposal. When no subject is identifiable, add a factual phrase after the ID in the same command. Click-through and sales improvement require independent measurement.
- A missing ID gets one guarded catalog detail lookup. Simultaneous and repeated misses share a five-minute per-item cooldown. Stored items and refresh use the database. Older shortcuts still work. No listing changes are made.
- Title ordering favors a recognizable setting near the start and keeps distinctive supplied details. Search positions, favorites and sales cannot measure click-through without impression and click records.
- Confirm an actual manual change immediately with `!applied 42` using the displayed recommendation ID. `!ignored 42` declines. Use `!experiments` to measure due tests. Never backdate a late confirmation. A seven-day-old pending baseline must be reviewed again. Prior non-Omega interventions keep their own method.
- In DM try “Autopsy my latest background”, “Why isn't my Japanese Arcade selling?”, “Compare this with the best arcade backgrounds”, “Did changing my title work?”, “Why is this getting favorites but no sales?”, “Should I rename this or leave it?” or “Which of my products should I recover first?”. Names use verified group IDs, up to 500 recent listings. Priority checks the last 30, sorting eligible gaps by peer growth.

## Reading the evidence

Every count is observed. A question mark means no eligible measurement. Ledger publication and first snapshot are shown separately. Creation time alone sets the maturity band. Missing creation, metadata older than 48 hours, stale snapshots or insufficient two-week history prevent strong verdicts. Young listings are protected through day 14. A cooldown prevents adverse action from missing placement. Favorited listings can be growing without sales evidence. No zero-sales inference, buyer traffic inference, private algorithm assumptions or market-wide rank claims.

Sales require a unique nonblank trimmed transaction ID across all statuses, complete status, asset ID, valid timestamps since creation, a nonnegative or unpriced event and group 852118640 by event or verified creator when group is absent. Duplicate, refunded, negative, unlinked and pending rows cannot certify a sale. Separately issued refunds without a matching reference cannot be reconciled. Verified net and inferred combined are separate partial sums. No gross-up, profit or payout assumptions. Store language requires independent verified-net sellers. Historical names may differ.

Favorite rates use the closest observed endpoint within a quarter period capped at 18 hours and actual elapsed time. Classification requires at least six recent points and two weekly rates. The peer percentile is 100 times the fraction below plus half the tied fraction, at least five measured peers across three known creators, capped at two listings per creator. Equal weight per listing. A high value indicates relative growth only. Consistency is the percentage of positive consecutive intervals in the last sampled fortnight, with at least three intervals. Price percentile uses the same midrank formula on five or more fresh prices. Interest and pricing are separate. None is a calibrated probability.

Direct matches share a recognized subject or a distinctive fallback term. Inverse document frequency weights overlap. Age within 30 percent or three days and comparable observation span add 0.15 to similarity. Price within 10 percent adds 0.07. A measured rate adds 0.05. These are ordering rules. Ordinary and declining products stay in the cohort. A median weekly rate change of at least half a favorite per day distinguishes directional movement. Saturation means at least 15 close titles covering 60 percent of stored matches. Breakout requires acceleration and a rate above the median by at least one or twice the median absolute deviation. Search runs are sampled over 30 days, newest 600 (120 quick), separated by source, endpoint, query, filters, sort, pages and depth. Two full comparable 30-slot pages at least 12 hours apart after a prior hit are needed to flag a loss. Deeper results remain unknown.

The decision rules live in omega_decision.py. Scale requires at least five events over three current days, three over two prior days, no weekly decline and at most half on a single current day. Relative decline needs a measured prior week of at least six purchases over three days. Retirement is advisory and needs two measured setbacks, at least 90 days of age, 40 snapshots over at least 59 days, a two-week plateau, bottom-quartile growth in a growing cohort and an old linked sale. Unavailable evidence never earns a zero score. Scenario comparison checks observed prior-week persistence against flat change by forward mean absolute error over at least four pairs. There is no probability model.

Titles reuse the existing validated editorial pipeline with provider callbacks disabled. Exact token copies and retired ideas are excluded. Evidence caching is bounded to 32 scene and sample combinations. Supplied nouns are claims to verify. Distinct alternatives stop when grounded options run out. An experiment requires a verified group listing, a specific wording issue, comparable growth, a known price and no conflicting test. History is fingerprinted under a transaction advisory lock. Only explicitly confirmed experiments are measured. Compare adjacent 14-day daily favorite rates to the median change of at least three preselected independent age and price controls. The target change must have the same direction and beat a noise band of max(0.5, twice the control median absolute deviation) to earn a directional label. Missing endpoints, fewer than six samples per period, observed contamination or sparse controls yield inconclusive. Unobserved promotions or edits can still confound the comparison. Outcomes are observational.

## Deployment and rollback

Run the PR regressions and DB Check. Manual main deployment checks the live schema and pinned commit, applies migrations/2026-12-27_omega.sql in a bounded transaction before code sync, then restarts the existing service. DDL creates a new history table and three indexes. No old data is rewritten. Re-run DB Check on the deployed main for read-only rendering and aggregate timing. The scanner workflow can exit successfully with deferred work.

For rollback, revert the merge with `git revert -m 1 MERGE_SHA` on a clean branch from main, test and merge through review. Leave additive schema intact. Before deploying legacy experiment workers, preserve the exclusions for omega_title in experiments, matched_experiments, learning and creator_memory or defer the rollback until Omega tests have closed. A legacy worker could otherwise measure pending tests using incompatible criteria. Deploy via the same manual main gate and verify revision, service and aggregate freshness. Do not run a destructive down migration.
