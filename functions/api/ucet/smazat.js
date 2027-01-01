import "../../../zamek.js";
import {
  databazeSablony, tabulkySUzivatelemSablony, tedSablony, uzivatelSablony,
} from "../../../d1_hranice.js";
// POST /api/ucet/smazat — the GDPR erasure right, self-service and
// immediate. Same introspection as the export, so a new app table is
// covered by construction; login links go by email (they predate the
// account id), the account row goes last.
//
// Foreign keys: a product may link two of its own tables without ON DELETE
// CASCADE (an item pointing at its category). The tables come back in
// creation order, so the parent's DELETE would run first and fail on the
// child that still points at it — and the whole erasure would roll back.
// `defer_foreign_keys` moves the check to the end of the batch (D1 runs a
// batch as one transaction), when every row of the account is gone.
//
// Reports are also mirrored as issues in the product's public repo
// (schranka_sifra.js): encrypted, but still the customer's words. After
// the rows are gone the issues are closed and their body replaced with a
// neutral sentence; the firm's mailbox sees that sentence and drops its
// own decrypted copy (schranka.py). Without the token (a preview) or with
// GitHub down the account is still erased here; the issue numbers left over
// wait in `limity` and the firm's machine empties those issues itself — it
// asks once a day (provoz.js, hlidac.py).

import { cookieHlavicka, json } from "../../../spolecne.js";
import { zapisZkusebni } from "../../../ochrana.js";
import { tokenSchranky } from "../../../schranka_sifra.js";

// A Google Play purchase Google still renews (CANCELED runs out, it does
// not count). ON_HOLD, PAUSED and PENDING count whatever the stored date —
// they keep plati_do = 0, yet Google charges once the card works, the pause
// ends or the cash is paid (audit 19. 11. 2026). ACTIVE just confirmed by
// Google (overeno within VERENO) counts even with plati_do = 0: that is a
// period refunded without revocation (play_nakupy.js kontrolaVracenych),
// and Google renews it at its end all the same. Its own copy, like
// functions/api/_middleware.js: this file reaches live products with the
// template refresh, without the rest. In a product with the Play module,
// functions/api/ucet/_middleware.js asks Google just before this runs, so
// the stored state is today's.
const VERENO = 600;

async function beziPlay(env, uzivatelId) {
  try {
    const nyni = tedSablony();
    const radek = await databazeSablony(env).prepare(
      "SELECT 1 AS x FROM play_nakupy WHERE uzivatel_id = ? AND (stav IN ('SUBSCRIPTION_STATE_ON_HOLD', " +
      "'SUBSCRIPTION_STATE_PAUSED', 'SUBSCRIPTION_STATE_PENDING') OR (stav IN ('SUBSCRIPTION_STATE_ACTIVE', " +
      "'SUBSCRIPTION_STATE_IN_GRACE_PERIOD') AND (plati_do > ? OR overeno >= ?))) LIMIT 1"
    ).bind(uzivatelId, nyni, nyni - VERENO).first();
    return Boolean(radek);
  } catch {
    return false; // no Play module: nothing renews
  }
}

// The sentence the firm's mailbox recognises — keep it in step with
// schranka.SMAZANO in SimteGen.
const SMAZANO = "Smazáno na žádost zákazníka.";
// Subrequests per invocation are limited on Workers; the cap leaves room
// for the rest. What is above it waits like a failed one.
const MAX_ISSUES = 40;
// An issue still to be emptied: a row of `limity` (migration 0940), swept
// with the others after a month. Only the number — whose report it was went
// with the account. provoz.js reads the same kind.
const DRUH_SMAZAT = "smazat_issue";
const CEKA_S = 30 * 86400;

// Where a customer cancels a Play subscription (Google's own page; in the
// Play app it opens the store). The same address in web/simtegen.js.
export const PLAY_PREDPLATNE = "https://play.google.com/store/account/subscriptions";
// The body that says "I know the Play subscription still renews — delete
// anyway" (web/simtegen.js sends it after its warning).
const VIM = "vim";

async function potvrzeniPlay(request) {
  try {
    const telo = await request.json();
    return Boolean(telo && telo.play === VIM);
  } catch {
    return false; // no body: the product's own button, before the warning
  }
}

export async function onRequestPost(context) {
  const { env, request } = context;
  // Whose account goes is the template's to know (d1_hranice.js), not the
  // product middleware's context.uzivatel.
  const uzivatel = uzivatelSablony(context);
  if (!uzivatel) return json({ chyba: "Nejste přihlášeni." }, 401);
  // Google renews a Play subscription whether or not the account exists:
  // erased here, the customer would keep paying for nothing (audit before
  // Play production, 18. 11. 2026). Not cancelled from here: this route
  // lives without the Play module's code, and a deletion is no place for a
  // call that can fail half-way. The customer cancels in Google Play.
  //
  // A warning, not a wall (the lawyer, 13. 12. 2026, čl. 17 GDPR): the
  // first request gets 409 zrus_play with the way to Google Play;
  // web/simtegen.js shows it as a dialog and, confirmed, asks again with
  // {"play": "vim"} — then the account goes like any other. A product's
  // own button needs no change: the template's script answers for it.
  // The message promises no confirmation (the review of #447): a product
  // that sends its own body never gets the dialog, and it reads this text
  // as it is — writing to us is the way that holds on every path.
  const sPlay = await beziPlay(env, uzivatel.id);
  if (sPlay && !await potvrzeniPlay(request)) {
    return json({
      chyba: "Předplatné v Google Play se dál obnovuje a Google ho bude účtovat i po smazání účtu — zrušte ho "
        + `v Google Play (${PLAY_PREDPLATNE}). Účet jsme nesmazali. Chcete-li ho smazat dřív, napište nám.`,
      kod: "zrus_play",
      odkaz: PLAY_PREDPLATNE,
    }, 409);
  }

  let issues = [];
  try {
    const radky = await databazeSablony(env).prepare(
      "SELECT issue_cislo FROM hlaseni WHERE uzivatel_id = ? AND issue_cislo IS NOT NULL ORDER BY id DESC"
    ).bind(uzivatel.id).all();
    issues = radky.results.map((r) => Number(r.issue_cislo)).filter((n) => Number.isInteger(n) && n > 0);
  } catch {
    issues = []; // a product without the mailbox table
  }

  // The trial already used: a digest of the mailbox and when the account was
  // made (migration 0970), so signing in again continues the old trial
  // instead of starting a new one (functions/api/_middleware.js). Never the
  // address itself, and only a digest with the key (ochrana.js). Before the
  // migration, without the key, or for a demo account, nothing.
  try {
    if (!String(uzivatel.email || "").endsWith(".invalid")) {
      const ucet = await databazeSablony(env).prepare("SELECT vytvoreno FROM uzivatele WHERE id = ?").bind(uzivatel.id).first();
      if (ucet && ucet.vytvoreno) {
        await zapisZkusebni(env, databazeSablony(env), uzivatel.email, Number(ucet.vytvoreno));
      }
    }
  } catch {
    // before migration 0970: the erasure itself must not wait for this
  }

  const prikazy = [databazeSablony(env).prepare("PRAGMA defer_foreign_keys = ON")];
  for (const nazev of await tabulkySUzivatelemSablony(env)) {
    prikazy.push(
      databazeSablony(env).prepare(`DELETE FROM "${nazev}" WHERE uzivatel_id = ?`)
        .bind(uzivatel.id)
    );
  }
  prikazy.push(
    databazeSablony(env).prepare("DELETE FROM prihlasovaci_odkazy WHERE email = ?")
      .bind(uzivatel.email),
    databazeSablony(env).prepare("DELETE FROM uzivatele WHERE id = ?").bind(uzivatel.id),
  );
  await databazeSablony(env).batch(prikazy);

  // Written down first: a request cut off half-way must not lose the rest.
  await zapisCekajici(env, issues);
  const vysledky = await Promise.allSettled(issues.slice(0, MAX_ISSUES).map((cislo) => vymazIssue(env, cislo)));
  await vyradHotove(env, issues.filter((_, i) => vysledky[i] && vysledky[i].status === "fulfilled"));

  return json({ stav: "smazano", ...(sPlay ? { play_bezi: true, odkaz: PLAY_PREDPLATNE } : {}) }, 200,
    { "Set-Cookie": cookieHlavicka("", 0, request, env) });
}

// The account is gone by now: neither of these may turn its erasure into an
// error (a product without migration 0940 has no table).
async function zapisCekajici(env, issues) {
  if (!issues.length) return;
  try {
    await databazeSablony(env).batch(issues.map((cislo) => databazeSablony(env).prepare(
      "INSERT INTO limity (druh, klic, okno, pocet, vyprsi) VALUES (?, ?, 0, 0, ?) ON CONFLICT(druh, klic, okno) DO NOTHING"
    ).bind(DRUH_SMAZAT, String(cislo), tedSablony() + CEKA_S)));
  } catch (e) {
    console.error("smazat: issues k výmazu se nezapsaly", e && e.message);
  }
}

async function vyradHotove(env, hotove) {
  if (!hotove.length) return;
  try {
    await databazeSablony(env).batch(hotove.map((cislo) => databazeSablony(env).prepare(
      "DELETE FROM limity WHERE druh = ? AND klic = ?"
    ).bind(DRUH_SMAZAT, String(cislo))));
  } catch {
    // emptied twice: the firm's machine finds the sentence already there
  }
}

// Throws unless GitHub took the new body.
async function vymazIssue(env, cislo) {
  // The same token the report was mirrored with: a repo secret scoped to
  // this product when the owner set one, else the shared org secret —
  // where the template's root middleware keeps it (schranka_sifra.js).
  const token = tokenSchranky(env);
  if (!token || !env.GITHUB_REPO) throw new Error("schránka není zapnutá");
  const odpoved = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/issues/${cislo}`, {
    method: "PATCH",
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "simtegen-vymaz",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ body: SMAZANO, state: "closed", state_reason: "not_planned" }),
  });
  if (!odpoved.ok) throw new Error(`GitHub ${odpoved.status}`);
}
