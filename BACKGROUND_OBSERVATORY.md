# Background observatory release · 1 January 2027

[Command manual](VANTA_BACKGROUND_ROADMAP.md) · [Source register](BACKGROUND_RESEARCH_2027-01-01.md)

## Audit of the pre-release paths

Base 2b74469 includes the general keyword responsiveness fix. Production at the preflight check was 2cf560d. Scope stays inside Avatar Background routing and its collector. There are no new command registrations, platform writes or changes to accessory, clothing or emote scoring.

| Entry or component | Finding | Change or retained boundary |
|---|---|---|
| commands_ai, commands_advanced, vanta_conversation | The text parser could collapse an instruction such as “generate 3 titles for Portal Living Quarters” to all inventory. Chain, brainstorm and conversational paths can delegate to the dashboard. | Resolve scene facts before deciding to scan all. Keep parent-linked chains, explicit draft syntax, attachment validation and fallback adapters. |
| background_review, background_editor, background_creative_titles, description_quality | Single-subject fallbacks applied place language to objects. The multi-pass generator and editor could disagree. | Use the final shared ranker for recognized concepts, let factual notes lead, retain guarded general review for unknown settings. Limit image work to scene evidence. Listing Copy gives a short and a search-oriented description. |
| omega_identity, omega_copy, omega_strategy, omega_report | PAYDAY 2 and ULTRAKILL were missed. A literal red cue excluded an elevator match. Autopsy filtered names after taking a short list. | Expand aliases and subject-specific choices, reserve extra names, exclude current and closed tests. Keep conservative item recovery for unrecognized subjects. A new listing gets names when grounded, even while a performance judgment is deferred. |
| omega_command, omega_store, omega_decision, omega_metrics | Verdict and Revive share Autopsy. Sales, search samples and cohort data support separate conclusions. | Keep the intervention gate, same-price controls, manual confirmation, keep-title option and read-only experiment behavior of Verdict. Revive portfolio work now shares the job deadline. |
| omega_research, background_catalog_scan, safe_roblox, execution_policy | The 420s Omega default exceeded the new ceiling. Search could exhaust the budget before shortlisting. Lifetime favorites were a poor relevance tie-break. | Bound jobs, deduplicate equivalent queries, prioritize entities and BM25, reserve final checks. Retain shared transport pacing, cooldown and resumable cursors. Stop on busy or throttle. A retried cached page is not a new sample. |
| background_opportunities, rising_gaps, background_research | Short-window movers need multiple fresh snapshots. Public trends excluded owner outcomes even in a private conversation. | Keep matched pace, spread, age, saturation, creator concentration and bounded store support. Allow personal trends and Health only in a verified owner DM. Store-only ideas and unconfirmed new movers remain separate. |
| scheduler, background_market_worker, roblox_batch_client, snapshot | Sparse history and repeated partial batches. A healthy cooldown could be counted as a stall. | Retain six-hour rotation, daily uniqueness, category-specific refresh and general scanner. Probe 30 details after deferral or a wholly unsuccessful refresh, then add 30 per healthy cycle to 120. Prioritize up to a third of the batch for young, recently observed items due again. Defer without advancing the stall counter. |
| omega_scanner, db_check, omega_smoke | A green service check lacked a denominator for repeated measurements. | Report one, two and three distinct recent observation days, latest freshness, pending favorite status, saved cursors, query time, hourly and daily new encounters, refresh deferrals and visible search/date 429 counts. Transport retries and missing enrichment are different quantities. |
| omega_portfolio, my_sales, omega_store | Earlier launch measures were anchored to the last 30 days of purchases. Personal amounts have mixed semantics. | Aggregate the lifetime of currently linked listings for first 1/7/30 days and later, plus linked units per active sale day. Require known creation, group, ID, unique transaction and valid time. Separate verified net and inferred combined. Preserve group allocation records. |
| experiments, commands_experiments, background_feedback | The matched two-week intervention lacked shorter check-ins. | Private, descriptive, idempotent checkpoints. Existing eligible uncontaminated outcomes alone influence title learning. Archive versioned ranked candidates with features. |
| vanta_ui, Dashboard, ReportView | Multiple reports need owner checks, pagination and explicit failure modes. | Reuse original messages and owner checks. Rank first, isolate technical errors, label partial evidence, show a provisional result at the deadline where available. |

## How a report is assembled

1. Resolve notes, draft and image assertions separately. Named entities come from supplied or listing text. Sources provide game context. Conflicts suppress uncertain specificity.
2. In the scene dashboard, query a read-only category snapshot, historical opportunities, creator context and live catalog concurrently. Item reports release database transactions across network waits. The same identity and planning code supplies related keywords. A separate category-wide title pass compares the first three provisional names against stored word sets. The worker saves only received first pages, deduplicated per run. Live and stored comparisons share asset IDs.
3. Score grounded candidates on editorial fit, supplied words, alias recognition, readable length, observed overlap, measured phrase growth, supply and capped personal evidence. Compare the provisional leader with up to four challengers. A challenger needs four wins across five axes and a gap within three editorial points. A short search-fit index and hook hypothesis are editorial. They are not CTR. Public competitors provide no private transaction evidence.
4. In Deep or Omega check additional leading phrases, skipping duplicates and pauses. Re-rank with collisions and show actual query coverage. A new winner can differ from those checked. Use Diagnostics for gaps. Search positions are specific to an observation. Changes in name or price may be conflicts between sources. Missing hits cannot certify removal.
5. Use the existing placement tables for matched visibility summaries. The latest mixed-category full page can include no backgrounds. Compare repeated checks within the same context and report positions only for hits. See the source register for stratification and statistical limitations.
6. Run Autopsy after publication. When eligible, record a manual change with the existing confirmation flow. Keep price and promotion fixed. Review the same queries and linked purchases over equal intervals. Treat concurrent edits, unavailable promotion history or missing records as uncertainty. Use the existing Recovery criteria before deciding whether to restore the previous name.

## Storage and recovery

Deployment runs migrations/2027-01-01_bg92.sql after the existing Omega migration and before service restart. No source records are deleted. bg92_reviews stores structured candidates and query evidence without raw conversation, image or transaction IDs. bg92_checkpoints has one row per recommendation and day. The worker or private experiments report collects up to 40 due windows. A checkpoint only includes observations up to its cutoff. Late ingestion can leave missing values in the original snapshot. These checkpoints are descriptive and never training targets. PostgreSQL PUBLIC has no table access. Deployment uses the existing application role.

Inventory filtering reuses the type-specific index and history keys. The suffix and substring checks can still scan eligible background names. No general catalog index was introduced without an observed query bottleneck. If latency rises, compare read-only query plans and table statistics first.

To roll back, revert the merge by PR on main, run the same three gates, then deploy the reviewed revert and check revision, service and actual writes. Leave both new tables intact by default. For schema isolation only after code rollback, inspect for existing archive names, then apply migrations/2027-01-01_bg92.rollback.sql using the existing authorized deployment connection. Reverse the two renames before reapplying. Never drop the tables or restore an older copy of the sales ledger. If a redeploy already created replacement tables, reconcile both sets before renaming.

## Frozen comparison

Run benchmark_observatory.py on this release and the same harness in a clean copy of 2b74469. Five renders per case, median per case, 12 cases. Identical empty evidence, no providers, no billable calls. The named fixtures were used in development. This is a regression sample, not an unbiased holdout.

| Measure | Before | Release |
|---|---:|---:|
| Direct positive classifications | 10/11 | 11/11 |
| Unrelated results classified direct | 0/11 | 0/11 |
| Named leads retaining designated words | 11/11 | 11/11 |
| Named cases with eleven distinct word sets | 6/11 | 11/11 |
| Total displayed names | 100 | 121 |
| Duplicate word sets within a report | 0 | 0 |
| Unsupported unknown scene suggestions | 0 | 0 |
| Largest fixture embed, characters | 842 | 867 |
| Median local render, ms | 2.24 | 3.64 |
| Default Deep catalog attempt cap | 4 | 6 |
| Default Omega catalog attempt cap | 10 | 10 |

For `!background_analyze PAYDAY 2 Harvest & Trustee Bank Heist`, the old six included “Lost in PAYDAY 2 Harvest & Trustee Bank Heist”. The new eleven include “PAYDAY 2 Bank Heist Background” and “Bank Heist • The Getaway Crew”. For `!background_analyze Pink strawberry milk love letters`, “Meet Me at Pink strawberry milk love letters” gives way to “Dear Strawberry Milk” and “P.S. I Love Strawberry Milk”. The exact lead can change with live evidence. Word-set diversity does not guarantee distinct intent or better commercial performance.

## Verification and limitations

Run all scripts in survival-tests.yml, test_sales_integrity.py and the PostgreSQL integration workflow. Tests include actual Discord command callbacks with fixture services, young listings, cooldown handling, authorization, comparable panels, deadlines, one-time migration replay and checkpoint deduplication. Run DB Check after the pinned deployment. Require the exact revision and active service, query both additive tables, check a real read-only report and compare fresh worker observations. See the release PR for outcomes.

Limits include uneven time coverage, conditional sales cohorts, partial sponsorship records, API throttling, incomplete entity dictionaries and no universal rank, search volume or measured CTR. The editor favors fewer defensible names over forced padding. Only successful observations and completed decisions persist. In-flight jobs and message cache are process-local. No background feature automatically edits a listing.


## First production cycle follow-up

[Verification after PR 84](https://github.com/fiverrdev44-collab/robux-ugc-advanced/actions/runs/53183979366) confirmed the service and young Autopsy, but the worker received no usable page and refreshed none of 30 records. No snapshots were credited. There was no observed search 429. The cause was not recorded. The follow-up distinguishes non-success HTTP status, invalid payload and request exceptions. Batch counts represent affected items, not HTTP responses. It also keeps the next batch small after complete failure and prevents duplicate row merging from overwriting the cursor key. No additional request channel or retries are introduced.
