-- Optional only after reverting code. Preserve all rows. Reverse these renames before reapplying.
BEGIN;
SET LOCAL lock_timeout = '3s';
ALTER TABLE IF EXISTS public.bg92_reviews RENAME TO bg92_reviews_archived;
ALTER TABLE IF EXISTS public.bg92_checkpoints RENAME TO bg92_checkpoints_archived;
COMMIT;
