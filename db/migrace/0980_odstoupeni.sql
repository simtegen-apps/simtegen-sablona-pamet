-- The withdrawal function (§ 1830a obč. zák. from 1. 1. 2027, Art. 11a of
-- Directive 2011/83/EU as amended by (EU) 2023/2673; functions/api/
-- odstoupeni.js). Numbered 0980 like 0910–0970: template infrastructure,
-- written into a product once and never changed, out of the way of the
-- product's own numbering.
--
-- One row per contract the customer withdrew from with the button in the
-- app — the trader's record of what was received and when, which the
-- acknowledgement e-mail repeats. Only what that record needs: the account,
-- which contract (smlouva: "objednavka:<id>" for an invoice order,
-- "play:<id>" for a Google Play purchase — ids of this database, nothing
-- of Google's), when it arrived, and when the acknowledgement left. No
-- text the customer wrote: the name the statement carries goes into the
-- acknowledgement e-mail and nowhere else. ON DELETE CASCADE and the
-- uzivatel_id column: export and account deletion reach it like any other
-- customer table. UNIQUE: one withdrawal per contract — a second press is
-- the first one's acknowledgement again, never a second report.

CREATE TABLE odstoupeni (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    uzivatel_id INTEGER NOT NULL REFERENCES uzivatele(id) ON DELETE CASCADE,
    smlouva     TEXT NOT NULL,
    prijato     INTEGER NOT NULL DEFAULT (unixepoch()),
    potvrzeno   INTEGER,
    hlaseni_id  INTEGER,
    UNIQUE (uzivatel_id, smlouva)
);
