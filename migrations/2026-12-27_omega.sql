-- Run once from the approved main revision after the existing read-only gate.
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '20s';
CREATE TABLE IF NOT EXISTS public.omega_history (
  id bigserial PRIMARY KEY,
  item_id bigint NOT NULL,
  recorded_at timestamptz NOT NULL DEFAULT now(),
  fingerprint text NOT NULL,
  report jsonb NOT NULL,
  recommendation_id integer
);
CREATE INDEX IF NOT EXISTS omega_history_recent ON public.omega_history(item_id,id DESC);
CREATE INDEX IF NOT EXISTS omega_backgrounds ON public.items(id) WHERE asset_type_id=92;
CREATE INDEX IF NOT EXISTS omega_recent_runs ON public.search_runs(started_at DESC);
-- Validate existing definitions on reruns, without mutating existing rows.
SELECT item_id, recorded_at, fingerprint, report, recommendation_id FROM public.omega_history LIMIT 0;
SELECT recommended_name, evidence, alternatives, contaminated, application_status, application_evidence,
       outcome, outcome_history, maturity, hypothesis, success_condition, proposed_change
FROM public.recommendation_ledger LIMIT 0;
SELECT group_id, sale_time, asset_id, transaction_id, amount_semantics FROM public.my_sales LIMIT 0;
COMMIT;
