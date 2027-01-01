-- Private decision history. Existing catalog, ledger and experiment records stay intact.
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '20s';
CREATE TABLE IF NOT EXISTS public.bg92_reviews (
    id bigserial PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    engine text NOT NULL,
    candidates jsonb NOT NULL,
    evidence jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS public.bg92_checkpoints (
    recommendation_id bigint NOT NULL,
    item_id bigint NOT NULL,
    day_no smallint NOT NULL CHECK (day_no IN (1,3,7,14,30)),
    cutoff timestamptz NOT NULL,
    measured_at timestamptz NOT NULL DEFAULT now(),
    evidence jsonb NOT NULL,
    PRIMARY KEY(recommendation_id,day_no)
);
REVOKE ALL ON public.bg92_reviews, public.bg92_checkpoints FROM PUBLIC;
SELECT id,created_at,engine,candidates,evidence FROM public.bg92_reviews LIMIT 0;
SELECT recommendation_id,item_id,day_no,cutoff,measured_at,evidence FROM public.bg92_checkpoints LIMIT 0;
COMMIT;
