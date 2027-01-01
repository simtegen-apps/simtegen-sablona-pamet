-- The due day of the invoice for an order ("RRRR-MM-DD"), written only by
-- the Faktura workflow when the invoice goes out. The terms promise a
-- customer who ordered in time access until the invoice is due; without
-- the day the middleware (ochrannaLhuta) could only count 17 days from the
-- order, and an invoice issued later, or with a longer due date, cut the
-- access short. NULL = not known: the 17 days, as before.
--
-- Numbered 0985 like 0910–0980: template infrastructure, written into a
-- product once and never changed — and only into a product whose
-- "objednavky" are subscription orders (SimteGen's stavitel checks the
-- table's shape; elsewhere the name may be a booking calendar). A column of
-- the order the manifest already declares, not a new kind of data.

ALTER TABLE objednavky ADD COLUMN splatnost TEXT;
