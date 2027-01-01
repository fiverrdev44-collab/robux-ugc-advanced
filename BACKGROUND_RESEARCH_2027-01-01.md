# Avatar Marketplace evidence register

Checked 1 January 2027 UTC. Scope is Avatar Marketplace items. Experience discovery and Creator Store performance are outside this analysis.

## Official behavior

- [Roblox publishing guidance](https://create.roblox.com/docs/marketplace/publish-to-marketplace) describes listing metadata and publishing. Name and description edits are possible after publication. Follow [Marketplace policy](https://create.roblox.com/docs/marketplace/marketplace-policy) and verify the current form before publishing. The 50 character and nine word dashboard filters are local editorial choices. I found no dependable Avatar Background specific limit in these sources.
- [Roblox on removing avatar item tags](https://devforum.roblox.com/t/upcoming-change-removing-item-tags-from-avatar-publishing-flow/4139489) explains the move away from tags for ranking and recommendations. Accurate names and descriptions give the platform useful context. Keyword repetition has no documented guarantee.
- Roblox staff describe [relevance, engagement and personalized results](https://devforum.roblox.com/t/ugc-items-missing-from-marketplace-search-after-description-update/4866375/10) and [visibility of newly published items](https://devforum.roblox.com/t/ugc-items-missing-from-marketplace-search-after-description-update/4866375/12). A listing can be indexed without appearing in a short relevance sample. An absent listing after an edit cannot establish a penalty, moderation, deletion or an indexing delay of a specific length.
- [Today's Picks](https://devforum.roblox.com/t/evolving-today%E2%80%99s-picks-in-marketplace/4063692) describes editorial and personalized discovery. A keyword-free catalog request cannot reproduce the buyer's home page.
- [Catalog API](https://create.roblox.com/docs/cloud/reference/domains/catalog) and [Marketplace query parameters](https://create.roblox.com/docs/projects/assets/api) describe catalog retrieval. VANTA samples /v1/search/items/details in relevance order with a limit of 30 and optional keyword and cursor. It retains type 92 after retrieval. Positions include all result types. [Avatar Editor](https://create.roblox.com/docs/players/avatar-editor), [CatalogSearchParams](https://create.roblox.com/docs/reference/engine/datatypes/CatalogSearchParams) and [sort choices](https://create.roblox.com/docs/reference/engine/enums/CatalogSortType) describe keyword, type, creator, price and sorting controls in the engine. These interfaces have different contracts. Changing sort or filtering changes the population.
- [Regional pricing](https://create.roblox.com/docs/production/monetization/regional-pricing) and [fees and commissions](https://create.roblox.com/docs/marketplace/marketplace-fees-and-commissions) limit what a public price can establish. Use transaction semantics. No payout calculation from list price.

## Repeated observations

Two read-only production checks, [30 December](https://github.com/fiverrdev44-collab/robux-ugc-advanced/actions/runs/52742912852) and [1 January](https://github.com/fiverrdev44-collab/robux-ugc-advanced/actions/runs/53181216918), counted 4,385 and 4,522 backgrounds respectively. At least one weekly snapshot existed for 1,418 and 1,476. The later check recorded 29 worker panels including four keyword-free samples. The latest two cycles reported 29 and 27 distinct discoveries, 30 refreshes each, 59 and 57 daily snapshots and 90 refreshes each missing or deferred. Those are workflow observations. Neither the inventory difference nor a successful request measures new Roblox publications. A deferral does not establish a specific HTTP code.

## Statistical associations

No validated lift estimate. The observatory considers at most 240 completed mixed first pages in 60 days for the selected queries and default discovery. Keep query, endpoint, surface, locale, sort, depth and collector separate. Count new-to-page retained IDs, observed hits at 5/10/30, median and population SD of observed positions. Missing IDs have no assigned rank. A short response cannot establish absence within a full page.

For exploratory wording contrasts, compare listings within the same page, creator, price, 30-day age band and base-two favorite band. Calculate median positions for presence and absence of each feature. Aggregate differences by creator and then take the median across at least five creators. Positive values favor the feature in this sample. These are conditional on appearing. Promotion, ranking feedback, language, display treatment, changing catalog composition and correlated edits can confound them. No multiple-testing correction. These summaries carry no automatic ranking bonus.

## Hypotheses to test

- Exact franchise and location early may help recognition. Compare against location first, abbreviation and broader unbranded wording. Hold image, price and promotion stable.
- Short names, fan language, seasonal terms and the word Background may trade readability against clarity. Inspect matched panels, then follow a single declared edit over time.
- Sustained favorite velocity and lower competing supply may help prioritize concepts. Compare within similar ages using distinct creators and matched time windows. Require verified store outcomes before inferring commercial fit.

For naming references use [PAYDAY 2](https://fbi.paydaythegame.com/?lang=en) for Harvest and Trustee Bank, [Valve](https://store.steampowered.com/app/220/HalfLife_2/) for City 17, [Halo Waypoint](https://www.halowaypoint.com/news/assault) for Vallaheim and [Portal Wiki](https://theportalwiki.com/wiki/Portal_Test_Chamber_00) as a community source for Chamber 00. These establish terminology only. Exact artwork identity, licenses and buyer demand require separate evidence.

## Unknowns

Ranking weights, creator-wide boosts, impressions, suggestion volume, whether a placement was sponsored, search demand, indexing guarantees, competitor transactions and the personalized ordering seen by buyers remain unknown. There is no verified impression and click feed in this release. Do not estimate CTR or conversion from favorites. A valid future CTR needs aligned first-party click and impression counts for the same exposure window and surface.
