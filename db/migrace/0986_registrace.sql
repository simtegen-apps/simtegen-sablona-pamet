-- Where people drop off between the landing page and an account
-- (functions/api/_middleware.js, from the template). Numbered below the
-- modules' 0990 so it never collides; written into a product once, never
-- changed.
--
-- One row per UTC day, step and link label, holding a number: no address,
-- no account, no link, no time of a single event. `zdroj` is the same label
-- as in zdroje_navstev ('' = came without one, google-play = inside the
-- Android app). The steps are not joined to each other: nobody can be
-- followed from one to the next.

CREATE TABLE registrace_kroky (
    den   TEXT NOT NULL,
    krok  TEXT NOT NULL,
    zdroj TEXT NOT NULL DEFAULT '',
    pocet INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (den, krok, zdroj)
);

-- The day the counting began. Without it "nobody came since" and "not
-- measured yet" would be the same empty table, and the review would read a
-- zero where there is no number.
INSERT INTO registrace_kroky (den, krok, zdroj, pocet) VALUES (date('now'), 'od', '', 0);
