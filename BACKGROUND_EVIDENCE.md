# Background research

The existing commands retain their syntax and permissions. No new credentials or migration are required on a schema that passes the Oracle preflight.

* `!background_analyze neon arcade` combines stored title matches, public API pages, creator patterns and scene-grounded naming. Attach your artwork for scene analysis. Competitors are matched using listing titles and scene details. Fewer than eight names can pass validation when details are sparse.
* `!background_analyze all` and `--export` keep the existing exports. Per-query positions are one-based in mixed catalog responses, with the first encounter retained. Interactive pagination resumes in memory and expires on restart.
* `!chain backgrounds: neon arcade` adds the stored evidence report. Autocomplete values are proxies. Impressions, CTR, user personalization, ad status and competitor sales remain unknown.
* `!rising_gaps backgrounds 7` compares the same listings in two adjacent periods. At least five paired listings and three identified creators are required. The latest observation must be within 48 hours. Endpoint tolerance is 20% of one period, capped at one day. The heuristic score divides median change in favorites per day by log(1 + stored supply). Flat baselines have no growth multiple. A missing candidate does not establish zero demand.
* `!launch <id>` records the listing. Log campaign and price changes separately. `!ledger_sync` reports completed sync rows and an independent background portfolio summary. Legacy ledger fields are still title-matched. The summary includes only completed, ID-linked sales. Unlinked, pending and ambiguous amounts cannot establish net earnings. New Background Check single amounts are inferred combined earnings under the notifier's existing 40/60 model. Verified net requires explicit verified_net records. No historical reclassification or payout changes.
* `!verdict <id>` adds linked sales for backgrounds. `!revive <id>` retains chain research and checks observed visibility, prices and weekly growth. It may propose a single title test for mature listings with declining growth, linked sales and no recent or active test. `!applied <id>` records application. `!experiments` compares daily rates at 7, 14 and 30 days against a 30-day baseline. Price or title divergence invalidates interpretation. Promotion, reporting gaps and listing age can still confound results.

## Operations

The six-hour background worker reuses relevance page one, retaining only type 92 hits in search_observations. Worker-created search_queries are disabled for the generic collector to avoid double polling. search_runs retains total page size including unrelated items. Top-ten share uses the last two full pages per monitored query within 14 days. This is a sample of API visibility, not the browser front page.

Stored analysis is capped at 160 listings and 34 snapshots per listing. Windows end at the newest known sample. The tolerance is six hours for 24h and twelve hours for longer windows. Only fresh samples contribute to cohort medians. Inspect sample size before comparing themes.

Run `python test_background_panels.py` and the existing regression workflows. The PostgreSQL test requires the project's disposable test database guard. Run DB Check before and after the manual Oracle deployment. It reports aggregate counts, freshness, revision and service state. A failed connection fails the job. The worker starts about 90 seconds after bot restart. A 429 can defer collection.
