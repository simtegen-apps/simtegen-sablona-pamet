import "../../zamek.js";
import { databazeSablony, tedSablony, uzivatelSablony } from "../../d1_hranice.js";
// simtegen-zdroje — ze šablony, NEUPRAVOVAT V PRODUKTU (stavba ho obnoví).
//
// Where a customer came from, without touching the product's own code and
// without storing anything in the browser. Every link SimteGen places (an
// ad, a catalogue entry) carries ?utm_source=…&utm_campaign=…; the browser
// sends the page's full address as Referer on same-origin calls
// (Referrer-Policy strict-origin-when-cross-origin in web/_headers), so the
// label is there when the page asks for a login link or counts a visit.
//
//   POST /api/prihlaseni  → the label goes onto the login link row
//   POST /api/overeni     → a NEW account takes the label of its link
//                           (first touch; an older account keeps its own)
//   POST /api/navsteva    → one more visit for that source (numbers only)
//
// And how far people get before they have an account (migration 0986,
// zapisKrok): landing page → login link sent → link opened → account made,
// a tally per day, step and source. Links sent and accounts made are the
// newcomers' only, links opened are everybody's; the Android app's opening
// (?aplikace=play) is a step of its own and no visit at all. Nothing ties one step to the next or to a person.
//
// It writes after the product's handler and only on success. The login
// link is read BEFORE: the handler deletes a used link straight away.
// Anything that goes wrong here is swallowed: the customer's login already
// happened, and attribution is a nicety, never a reason for a failed
// request. Before the
// 0910_zdroje migration exists the columns are missing and every write
// fails — silently, by the same rule.
//
// The same file carries the trial (migration 0920_konverze), for the same
// reason — it reaches every product without touching the product's code:
//
//   GET /api/ja → the trial end the PRODUCT computed (context.data.predplatne,
//                 set by its own session middleware) goes into zkusebni_doba,
//                 for the Upominky workflow and the metrics; and the answer
//                 gets a header X-SimteGen-Ukazkova-Data saying whether this
//                 account may load sample data (nabidka) or has them (nahrana),
//                 so web/simtegen.js knows without a second request.
//
// Trial end is copied, never recomputed: the products differ (14-day trial,
// a trial owned by the shop rather than the person), and only their own
// predplatne.js knows. A member who does not pay for the subscription is
// marked platce: false by the product and is left out.
//
// And the protection every product needs whatever its own code says
// (bezpečnostní kontrola 7. 11. 2026) — here because this file reaches
// every product on its next build, the product's handlers do not:
//
//   any /api/ path     → only in the one spelling the guards compare: a
//                        trailing slash, "//", "%", "\" or a capital letter
//                        is a 404 before anything else (nekanonickaCesta)
//   any write          → refused from a foreign Origin (or Sec-Fetch-Site):
//                        every product is "the same site" under
//                        simtegen.com, so SameSite=Lax alone lets a
//                        compromised sibling post with our customer's
//                        cookie; and a text/plain or urlencoded body is
//                        refused where JSON is expected — request.json()
//                        parses text/plain too, and a plain HTML form on any
//                        page can send both without asking the browser first
//   POST /api/prihlaseni → limits per network address, per mailbox (plus
//                        addressing folded) and, for a mailbox with no
//                        account yet, per product, counted in D1 (ochrana.js,
//                        migration 0940) — answered the same either way, so
//                        the limits never tell whether an account exists;
//                        and outside
//                        development mode (VYVOJ=ano) an answer carrying the
//                        link is replaced by a 503 — an older product's
//                        handler fell back to the link whenever the mail
//                        settings went missing
//   /api/overeni       → in a product whose handler still logs in on GET,
//                        GET only shows the confirmation page and its POST is
//                        handed to that handler (mail scanners open links);
//                        and the confirmation page names the account the
//                        link opens and warns when the browser is signed in
//                        to another one (a link slipped to someone else)
//   every answer       → nosniff, no-store, a CSP for data, HSTS
//   sessions           → renewed at most 90 days from the login; in a
//                        product that moved to __Host-relace the old cookie
//                        name signs nobody in any more and is only cleared
//                        (a sibling host could plant it)
//   POST /api/hlaseni  → every product has an hourly cap on customers'
//                        reports (ochrana.brzdaHlaseni, with /api/nahlasit),
//                        demo and check accounts (@ukazka.invalid) a small
//                        one of their own
//   POST /api/overeni  → a new account whose mailbox deleted an account
//                        within 12 months continues that account's trial
//                        (migration 0970, functions/api/ucet/smazat.js)
//
// And the customer's language (migration 0950, batch B 14. 11. 2026) — the
// product's prihlaseni.js gets context.data.jazyk (the page's, else the
// browser's, only among the languages the product declares) for the login
// mail; the language rides on the link and onto the new account like the
// source label; /api/ja answers it in X-SimteGen-Jazyk-Uctu for a product
// that speaks more than one, and the page corrects it via /api/jazyk.
//
// And why customers leave (migration 0960, batch D2 14. 11. 2026): /api/ja
// answers X-SimteGen-Odchod: otazka once the trial or the paid period ran
// out and the account has not answered for it; web/simtegen.js then shows
// the one-tap question (functions/api/odchod.js counts the answer).
//
// And the product's colour for its mails (email_obal.js): the light
// --barva-produktu from web/produkt.css, read once per worker like the
// name, handed to /api/prihlaseni and /api/objednavka as
// context.data.barva (with the name, which the order mail now carries too)
// — and to /api/odstoupeni, whose acknowledgement of a withdrawal (migration
// 0980, § 1830a obč. zák.) is a mail of the product like the order's.

import { RELACE_COOKIE, cookieHlavicka } from "../../spolecne.js";
import {
  adresaKlienta, adresaProPocitani, brzdaHlaseni, jazykZadosti, jazykyZeStranky, najdiZkusebni, neplatnyOdkaz,
  potvrzeniPrihlaseni, tokenZPotvrzeni, uklidZkusebnich, vLimitu, vyvoj, zapisStropSchranek, ZNACKA_POTVRZENI,
} from "../../ochrana.js";
import * as overeniProduktu from "./overeni.js";
import { znackaOdchodu } from "./odchod.js";
import { UZAVRIT_PO, uzavriNedokoncenou } from "./ukazka-uctu.js";
import { barvaZCss } from "../../email_obal.js";

const ZNAK = /[^a-z0-9._-]/g;

function stitek(hodnota) {
  const s = String(hodnota || "").trim().toLowerCase().replace(ZNAK, "-").replace(/-+/g, "-").slice(0, 40);
  return s.replace(/^-|-$/g, "");
}

// A label that looks like an identifier. Anyone can write anything into a
// link, and a value of its own for one person would make a row of the tally
// that person's — the policy says it is linked to nobody. So a click ID, a
// phone number, a mail address ("@" is a dash by now) or a value cut at the
// limit is counted under "jiny". Our own labels are channel names (at most
// 30 characters, marketak._slug) and pass. A made-up word cannot be told
// from a channel: this keeps identifiers out, not every private value.
// Asked where the link is read (zdrojZ), so one rule holds for the visits,
// the account and the steps. The source only: our own campaign labels carry
// the month (marketak.odkaz) and would all read as identifiers.
function jakoId(s) {
  return s.length >= 40 || (s.match(/[0-9]/g) || []).length >= 5 || (s.includes(".") && s.includes("-"))
    || s.split(/[-._]/).some((c) => c.length > 20 || (c.match(/[a-z](?=[0-9])|[0-9](?=[a-z])/g) || []).length >= 3);
}

// The Android app's start page (vydani.py, start_aplikace).
function zAplikace(request) {
  try {
    return new URL(request.headers.get("Referer")).searchParams.get("aplikace") === "play";
  } catch {
    return false;
  }
}

function zdrojZ(referer) {
  try {
    const parametry = new URL(referer).searchParams;
    const zdroj = stitek(parametry.get("utm_source"));
    if (zdroj) return { zdroj: jakoId(zdroj) ? "jiny" : zdroj, kampan: stitek(parametry.get("utm_campaign")) };
    // The Android app opens the site with ?aplikace=play (vydani.py,
    // start_aplikace): an account made inside it came from Google Play.
    // Without this every Play customer read as "no label" and the store
    // looked like it brought nobody. A labelled link still wins.
    return parametry.get("aplikace") === "play" ? { zdroj: "google-play", kampan: "" } : null;
  } catch {
    return null;
  }
}

async function otisk(token) {
  // The same digest as spolecne.js — tokens are stored only hashed.
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(token));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// One more at a step on the way to an account (migration 0986). `o` may be
// 0: the write is then made all the same, see krokOdeslano.
async function zapisKrok(env, krok, zdroj, o = 1) {
  await databazeSablony(env).prepare(
    "INSERT INTO registrace_kroky (den, krok, zdroj, pocet) VALUES (?, ?, ?, ?) " +
    "ON CONFLICT(den, krok, zdroj) DO UPDATE SET pocet = pocet + excluded.pocet"
  ).bind(new Date().toISOString().slice(0, 10), krok, zdroj || "", o).run();
}

// The page was shown: a visit on the web, an opening in the Android app.
// An unlabelled web visit has the empty label, not a missing row.
async function krokUvod(context, kopie) {
  const { request, env } = context;
  const stranka = String((await kopie.json()).stranka || "uvod");
  if (stranka !== "uvod") return;
  const z = zdrojZ(request.headers.get("Referer"));
  await zapisKrok(env, zAplikace(request) ? "aplikace" : "uvod", z && z.zdroj);
}

// A login link went out. Counted for a mailbox without an account, and only
// its first link that did: three tries of one person are one person, and a
// link whose mail failed is still in the table. The language tells the two
// apart — zapisJazyk, which runs before this, gives it only to a link that
// was sent. An existing account makes the same queries and the same write,
// with a zero — the time of the answer must not start telling who has an
// account.
async function krokOdeslano(context, email) {
  const { request, env } = context;
  if (!email || email.endsWith(UKAZKOVY_UCET)) return;
  const radek = await databazeSablony(env).prepare(
    "SELECT (SELECT COUNT(*) FROM uzivatele WHERE email = ?1) AS ucet, " +
    "(SELECT COUNT(*) FROM prihlasovaci_odkazy WHERE email = ?1 AND jazyk IS NOT NULL) AS odkazu"
  ).bind(email).first();
  const z = zdrojZ(request.headers.get("Referer"));
  await zapisKrok(env, "email", z && z.zdroj, !radek.ucet && radek.odkazu === 1 ? 1 : 0);
}

// A link from an e-mail was opened — by anybody, each time it is. Whose link
// it is stays unasked: the policy (the lawyer, 29. 12. 2026) lets this count
// check for an account once, when the link is requested, and a mark kept on
// the link would tie the count to its mailbox. So existing customers signing
// in are in it. Only the link's label is read. Mail scanners open links
// too, before the customer does: only a page load as browsers announce it
// counts (Sec-Fetch-Dest; a scanner that drives a whole browser still
// passes), and one address no more often than page views (navsteva.js).
async function krokOtevreno(context, token) {
  const { request, env } = context;
  if (request.headers.get("Sec-Fetch-Dest") !== "document") return;
  const odkaz = await databazeSablony(env).prepare(
    "SELECT zdroj FROM prihlasovaci_odkazy WHERE otisk_tokenu = ? AND pouzito = 0 AND expirace > ?"
  ).bind(await otisk(token), tedSablony()).first();
  if (!odkaz || !(await vLimitu(env, "navsteva_ip", adresaKlienta(request, env), LIMIT_NAVSTEV_IP, HODINA_S))) return;
  await zapisKrok(env, "odkaz", odkaz.zdroj);
}

async function odkazPredOverenim(context, token) {
  if (!/^[0-9a-f]{64}$/.test(token)) return null;
  const odkaz = await databazeSablony(context.env).prepare(
    "SELECT email, zdroj, kampan FROM prihlasovaci_odkazy WHERE otisk_tokenu = ? AND pouzito = 0"
  ).bind(await otisk(token)).first();
  if (!odkaz || !odkaz.zdroj) return null;
  // First touch: an account that already exists keeps what it has.
  const ucet = await databazeSablony(context.env).prepare("SELECT 1 FROM uzivatele WHERE email = ?").bind(odkaz.email).first();
  return ucet ? null : odkaz;
}

async function zapis(context, kopie, odkaz, odpoved) {
  const { request, env } = context;
  const url = new URL(request.url);
  if (kopie && url.pathname === "/api/navsteva" && odpoved.ok) {
    if (zAplikace(request)) return;
    const z = zdrojZ(request.headers.get("Referer"));
    if (!z) return;
    await databazeSablony(env).prepare(
      "INSERT INTO zdroje_navstev (den, zdroj, kampan, pocet) VALUES (?, ?, ?, 1) " +
      "ON CONFLICT(den, zdroj, kampan) DO UPDATE SET pocet = pocet + 1"
    ).bind(new Date().toISOString().slice(0, 10), z.zdroj, z.kampan).run();
  } else if (kopie && url.pathname === "/api/prihlaseni" && odpoved.ok) {
    const z = zdrojZ(request.headers.get("Referer"));
    if (!z) return;
    const email = String((await kopie.json()).email || "").trim().toLowerCase();
    await databazeSablony(env).prepare(
      "UPDATE prihlasovaci_odkazy SET zdroj = ?, kampan = ? " +
      "WHERE id = (SELECT MAX(id) FROM prihlasovaci_odkazy WHERE email = ?)"
    ).bind(z.zdroj, z.kampan, email).run();
  } else if (odkaz && odpoved.status === 303) {
    // The account this very link has just created (it did not exist a
    // moment ago — odkazPredOverenim checked).
    await databazeSablony(env).prepare(
      "UPDATE uzivatele SET zdroj = ?, kampan = ? WHERE email = ? AND zdroj IS NULL"
    ).bind(odkaz.zdroj, odkaz.kampan, odkaz.email).run();
  }
}

const UKAZKOVY_UCET = "@ukazka.invalid";

// ── The product's name for the login e-mail ──────────────────────────
// "Váš přihlašovací odkaz" from an unknown sender looked like phishing next
// to the customer's other mail; the subject now names the product. The
// name is the page's <meta name="application-name"> (CI requires it on
// every page), read once per worker from the static index and handed to
// the handler as context.data.produkt — the product's prihlaseni.js uses
// it when present (template; older products get their subject line
// rewritten by the build, stavitel._NAZEV_V_EMAILU).
// The same read gives the languages the product speaks (simtegen-jazyky):
// the login mail goes in the customer's, and /api/ja tells the page which
// language the account has (batch B, 14. 11. 2026).
let nazevProduktu = null;
let jazykyProduktu = null;

async function nactiStranku(context) {
  if (nazevProduktu !== null) return;
  const stranka = await context.env.ASSETS.fetch(new URL("/", context.request.url));
  const html = stranka.ok ? await stranka.text() : "";
  const m = html.match(/<meta\s+name=["']application-name["']\s+content=["']([^"'<>]{1,60})["']/i);
  nazevProduktu = m ? m[1].trim() : "";
  jazykyProduktu = jazykyZeStranky(html);
}

async function nactiNazev(context) {
  await nactiStranku(context);
  return nazevProduktu;
}

async function nactiJazyky(context) {
  await nactiStranku(context);
  return jazykyProduktu;
}

// The square before the product's name in its mails. A file the CI keeps
// to one variable (kontrola_manifestu), so a pattern reads it; "" = the
// file does not say, and the mail is in ink. Remembered only once the
// file answered — a failed fetch is tried again on the next mail.
let barvaProduktu = null;

async function nactiBarvu(context) {
  if (barvaProduktu !== null) return barvaProduktu;
  const css = await context.env.ASSETS.fetch(new URL("/produkt.css", context.request.url));
  barvaProduktu = (css.ok && barvaZCss(await css.text())) || "";
  return barvaProduktu;
}

// The language onto the login link, and from the link onto the account it
// creates — the same path as the source label above, and like it never the
// customer's problem when it fails (before migration 0950 it always does).
async function jazykOdkazu(context, token) {
  if (!/^[0-9a-f]{64}$/.test(token)) return null;
  return databazeSablony(context.env).prepare(
    "SELECT email, jazyk FROM prihlasovaci_odkazy WHERE otisk_tokenu = ? AND pouzito = 0"
  ).bind(await otisk(token)).first();
}

async function zapisJazyk(context, email, odkaz, odpoved) {
  const { env, data } = context;
  if (email && data.jazyk && odpoved.ok) {
    await databazeSablony(env).prepare(
      "UPDATE prihlasovaci_odkazy SET jazyk = ? WHERE id = (SELECT MAX(id) FROM prihlasovaci_odkazy WHERE email = ?)"
    ).bind(data.jazyk, email).run();
  } else if (odkaz && odkaz.jazyk && odpoved.status === 303) {
    await databazeSablony(env).prepare(
      "UPDATE uzivatele SET jazyk = ? WHERE email = ? AND jazyk IS NULL"
    ).bind(odkaz.jazyk, odkaz.email).run();
  }
}

async function zapisZkusebni(context) {
  const { env, data } = context;
  const p = data.predplatne;
  if (!p || p.stav !== "zkusebni" || p.platce === false) return;
  // The template answers the trial end in plati_do, a product with a
  // separate trial date in zkusebni_do (Pneusklad); either is unix seconds.
  const konec = Math.floor(Number(p.zkusebni_do || p.plati_do));
  if (!Number.isFinite(konec) || konec <= 0) return;
  // Written only when it changed: one cheap no-op on every other /api/ja.
  await databazeSablony(env).prepare(
    "INSERT INTO zkusebni_doba (uzivatel_id, konec, zapsano) VALUES (?, ?, unixepoch()) " +
    "ON CONFLICT(uzivatel_id) DO UPDATE SET konec = excluded.konec, zapsano = excluded.zapsano " +
    "WHERE zkusebni_doba.konec != excluded.konec"
  ).bind(uzivatelSablony(context).id, konec).run();
}

async function stavUkazky(context) {
  const { env, request } = context;
  const uzivatel = uzivatelSablony(context);
  const radek = await databazeSablony(env).prepare(
    "SELECT po, nahrano FROM ukazkova_data WHERE uzivatel_id = ?"
  ).bind(uzivatel.id).first();
  if (radek) {
    if (!radek.po && Number(radek.nahrano) < tedSablony() - UZAVRIT_PO) {
      await uzavriNedokoncenou(env, uzivatel.id);
    }
    return "nahrana";
  }
  // Offered only where the product ships sample data (play/ukazka.json,
  // published as /ukazka.json). The product itself decides WHEN to show the
  // button — in its empty state; this only says whether it can work.
  const soubor = await env.ASSETS.fetch(new URL("/ukazka.json", request.url));
  return soubor.ok ? "nabidka" : null;
}

async function sJa(context, odpoved) {
  const { data } = context;
  // The account the template acts for — never data.uzivatel, which the
  // product's middleware sets (d1_hranice.js uzivatelSablony).
  const uzivatel = uzivatelSablony(context);
  if (!uzivatel || String(uzivatel.email || "").endsWith(UKAZKOVY_UCET)) return odpoved;
  try {
    await zapisZkusebni(context);
  } catch {
    // Before the 0920 migration, or a product state of an odd shape.
  }
  let ukazka = null;
  try {
    ukazka = await stavUkazky(context);
  } catch {
    // Same: no table yet means no sample data, not a broken /api/ja.
  }
  // The account's language, for a product that speaks more than one: the
  // page corrects it through /api/jazyk when it differs ("" = not set yet).
  let jazyk = null;
  try {
    if ((await nactiJazyky(context)).length > 1) {
      const radek = await databazeSablony(context.env).prepare("SELECT jazyk FROM uzivatele WHERE id = ?")
        .bind(uzivatel.id).first();
      jazyk = radek ? String(radek.jazyk || "") : null;
    }
  } catch {
    // Before migration 0950: the page simply does not ask.
  }
  // Why did you not go on (migration 0960, odchod.js): asked once the trial
  // or the paid period ran out, until this account answered for it.
  let odchod = null;
  try {
    const znacka = znackaOdchodu(data.predplatne);
    if (znacka) {
      const odpovezeno = await databazeSablony(context.env).prepare(
        "SELECT 1 AS x FROM upominky WHERE uzivatel_id = ? AND druh = ?"
      ).bind(uzivatel.id, znacka).first();
      if (!odpovezeno) odchod = "otazka";
    }
  } catch {
    // Before the migrations: the page simply does not ask.
  }
  if (!ukazka && jazyk === null && !odchod) return odpoved;
  const nova = new Response(odpoved.body, odpoved);
  if (ukazka) nova.headers.set("X-SimteGen-Ukazkova-Data", ukazka);
  if (odchod) nova.headers.set("X-SimteGen-Odchod", odchod);
  if (jazyk !== null) nova.headers.set("X-SimteGen-Jazyk-Uctu", jazyk);
  return nova;
}

// ── Sliding login ─────────────────────────────────────────────────────
// A login used to end 30 days after the link, however often the customer
// came back — the mechanic who opens the app every morning was asked for a
// new link once a month, in the middle of work. Now every API call made in
// the session's second half renews it to 30 days from now; a session is
// never older than 90 days (then one new link: a stolen cookie must not
// live for a year). At most one write per session per two weeks, so no
// cost on ordinary calls. Here and not in the product's spolecne.js: this
// file is refreshed in every product on its next build, together with the
// manifest wording that the policy prints ("30 dní od posledního použití,
// nejdéle 90 dní").
const DEN_S = 86400;
const RELACE_DNI = 30;
const RELACE_NEJDELE_DNI = 90;
const STARA_RELACE = "relace";
const SMAZAT_STAROU = `${STARA_RELACE}=; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=0`;

function ctiCookie(request, nazev) {
  const hlavicka = request.headers.get("Cookie") || "";
  for (const cast of hlavicka.split(";")) {
    const [k, ...v] = cast.trim().split("=");
    if (k === nazev) return v.join("=");
  }
  return null;
}

function jmenoRelace(request, env) {
  // The product's own helper decides: "relace" in a product built before
  // the prefix, "__Host-relace" in the template — and plain "relace" there
  // too on a local http run in development mode (spolecne.js).
  return String(cookieHlavicka("x", 0, request, env)).split("=")[0] || RELACE_COOKIE;
}

async function relaceVOdpovedi(context, odpoved) {
  const { request, env } = context;
  const uzivatel = uzivatelSablony(context);
  const nazev = jmenoRelace(request, env);
  const novy = ctiCookie(request, nazev);
  const stary = nazev !== STARA_RELACE ? ctiCookie(request, STARA_RELACE) : null;
  let vysledek = odpoved;
  const pridej = (cookie) => {
    if (vysledek === odpoved) vysledek = new Response(odpoved.body, odpoved);
    vysledek.headers.append("Set-Cookie", cookie);
  };
  // The old name goes whenever it shows up next to a product that moved
  // on: a sibling host could have planted it, so it is only ever cleared,
  // never taken over (the move to the new name has ended).
  if (stary) pridej(SMAZAT_STAROU);
  // Logout, account deletion and a fresh login set their own cookie.
  if (!uzivatel || odpoved.headers.has("Set-Cookie")) return vysledek;
  const token = novy;
  if (!token) return vysledek;
  const otiskTokenu = await otisk(token);
  const radek = await databazeSablony(env).prepare(
    "SELECT expirace, vytvoreno FROM relace WHERE otisk_tokenu = ?"
  ).bind(otiskTokenu).first();
  const nyni = Math.floor(Date.now() / 1000);
  if (!radek || radek.expirace <= nyni) return vysledek;
  let expirace = Number(radek.expirace);
  // A demo account lives 24 hours by design: moved, never renewed.
  const ukazka = String(uzivatel.email || "").endsWith(UKAZKOVY_UCET);
  if (!ukazka && expirace - nyni <= (RELACE_DNI / 2) * DEN_S) {
    const nova = Math.min(nyni + RELACE_DNI * DEN_S, Number(radek.vytvoreno) + RELACE_NEJDELE_DNI * DEN_S);
    if (nova > expirace) {
      await databazeSablony(env).prepare(
        "UPDATE relace SET expirace = ? WHERE otisk_tokenu = ? AND expirace < ?"
      ).bind(nova, otiskTokenu, nova).run();
      expirace = nova;
    }
  }
  if (novy && expirace === Number(radek.expirace)) return vysledek;
  pridej(cookieHlavicka(token, expirace - nyni, request, env));
  return vysledek;
}

// ── Protection ────────────────────────────────────────────────────────
const BEZ_TELA = new Set(["GET", "HEAD", "OPTIONS"]);
// Bodies a plain HTML form on any page can send without the browser
// asking first (no CORS preflight) and that request.json() would still
// parse or a handler might take as data. multipart stays allowed (a file
// upload); the Origin check covers it.
const FORMULAROVE = new Set(["text/plain", "application/x-www-form-urlencoded"]);
// The handler's rule (functions/api/prihlaseni.js): no control or format characters.
const EMAIL = /^[^\s@\p{Cc}\p{Cf}]{1,64}@[^\s@\p{Cc}\p{Cf}]{1,189}\.[^\s@\p{Cc}\p{Cf}]{2,}$/u;
const HODINA_S = 3600;
// The same as navsteva.js, whose window it shares.
const LIMIT_NAVSTEV_IP = 30;
const NEJDE_EMAIL = "Přihlašování e-mailem teď nefunguje. Zkuste to prosím později, nebo nám chybu nahlaste.";
// Every refusal here carries a `kod` besides the Czech sentence: a page in
// another language shows SimteGen.chyba(data) — its own words for the code
// (web/simtegen.js, sg.chyba.*) — never the Czech text.

function odpovedJson(telo, status, hlavicky = {}) {
  return new Response(JSON.stringify(telo), {
    status, headers: { "Content-Type": "application/json; charset=utf-8", ...hlavicky },
  });
}

function cislo(hodnota, vychozi) {
  const n = Number.parseInt(String(hodnota ?? ""), 10);
  return Number.isFinite(n) && n > 0 ? n : vychozi;
}

function zCiziStranky(request, url) {
  // Origin is what browsers send on every POST; Sec-Fetch-Site where an
  // older one does not. A request with neither is no browser (SimteGen's
  // own signed calls, curl) — and cookies ride only in browsers.
  const puvod = request.headers.get("Origin");
  if (puvod) return puvod !== url.origin;
  const stranka = request.headers.get("Sec-Fetch-Site");
  if (stranka) return stranka !== "same-origin" && stranka !== "none";
  return false;
}

async function brzdaPrihlaseni(context) {
  // Before the product's handler: a request over a limit never creates a
  // link or reaches the mail service. The limits are per hour; the global
  // one (LIMIT_PRIHLASENI_HODINA) keeps a script with many addresses from
  // spending the firm's mail quota — and its name — for every product.
  const { request, env } = context;
  const moc = (zprava, kod = "moc_pokusu") => odpovedJson({ chyba: zprava, kod }, 429,
    { "Retry-After": String(HODINA_S) });
  if (!(await vLimitu(env, "prihlaseni_ip", adresaKlienta(request, env),
    cislo(env.LIMIT_PRIHLASENI_IP, 10), HODINA_S))) {
    return moc("Příliš mnoho pokusů. Zkuste to prosím za hodinu.");
  }
  let email = "";
  try {
    email = String((await request.clone().json()).email || "").trim().toLowerCase();
  } catch {
    return null; // the handler answers a body that is not JSON
  }
  // Refused here, not left to the handler: an older product keeps its own
  // prihlaseni.js with the looser rule, and an address it accepts but this
  // rule does not (a bidi override) would skip every limit below.
  if (!EMAIL.test(email)) {
    return odpovedJson({ chyba: "Zadejte prosím platnou e-mailovou adresu.", kod: "email_neplatny" }, 422);
  }
  if (!(await vLimitu(env, "prihlaseni_adresa", adresaProPocitani(email), 3, HODINA_S))) {
    return moc("Příliš mnoho pokusů. Zkuste to prosím za hodinu.");
  }
  // The per-product cap counts only mailboxes with no account: a script
  // with many addresses and random mailboxes must not lock every existing
  // customer out. Over the cap the answer is the one a sent link gets —
  // a different one would tell which mailboxes have an account.
  let ucet = null;
  try {
    ucet = await databazeSablony(env).prepare("SELECT 1 AS x FROM uzivatele WHERE email = ?").bind(email).first();
  } catch {
    ucet = null; // counted as new: the cap then holds for everyone
  }
  if (!ucet && !(await vLimitu(env, "prihlaseni_produkt", "vse", cislo(env.LIMIT_PRIHLASENI_HODINA, 200),
    HODINA_S))) {
    // Silent for the caller, not for the owner (A-07): counted for the
    // operations watch, which warns from the first refusal.
    await zapisStropSchranek(env);
    return odpovedJson({ stav: "odeslano" }, 200);
  }
  try {
    // Expired links go when new ones are asked for (the policy promises 24
    // hours) — a product nobody logs into must not keep them forever.
    await databazeSablony(env).prepare(
      "DELETE FROM prihlasovaci_odkazy WHERE expirace < ? OR pouzito = 1"
    ).bind(Math.floor(Date.now() / 1000) - 23 * HODINA_S).run();
  } catch {
    // housekeeping, never the customer's problem
  }
  try {
    // The used trials of deleted accounts: expired ones go, digests from
    // before the key get it (ochrana.js).
    await uklidZkusebnich(env, databazeSablony(env));
  } catch {
    // the same, and before migration 0970 there is no table
  }
  if (email.endsWith(".invalid") && !vyvoj(env)) {
    // A reserved domain can never receive mail: no send, no bounce on the
    // firm's sender. It answers like the real thing, so SimteGen's check
    // after a deploy (overeni.py, kontrola@ukazka.invalid) sees what a
    // customer would get — including the 503 of a product whose mail
    // settings went missing — and never a link.
    if (!env.RESEND_API_KEY || !env.EMAIL_ODESILATEL) return odpovedJson({ chyba: NEJDE_EMAIL, kod: "email_nejde" }, 503);
    return odpovedJson({ stav: "odeslano" }, 200);
  }
  return null;
}

async function bezOdkazu(odpoved, env) {
  // The handler's answer, unless it carries the link outside development
  // mode. Whatever the product's code does with missing mail settings, a
  // login link only ever leaves by e-mail.
  if (vyvoj(env) || !(odpoved.headers.get("Content-Type") || "").includes("json")) return odpoved;
  let telo;
  try {
    telo = await odpoved.clone().json();
  } catch {
    return odpoved;
  }
  if (telo && typeof telo === "object" && ("odkaz" in telo || telo.stav === "vyvojovy_rezim")) {
    return odpovedJson({ chyba: NEJDE_EMAIL, kod: "email_nejde" }, 503);
  }
  return odpoved;
}

function zabezpec(odpoved, env) {
  // Every /api/ answer: the browser must not guess a type, keep a copy,
  // render data as a page or (outside development mode) try plain http.
  // A product's handler that chose its own Cache-Control, CSP or Referrer
  // policy keeps it; an HTML answer (the login confirmation) brings its own.
  const vysledek = new Response(odpoved.body, odpoved);
  const h = vysledek.headers;
  h.delete(ZNACKA_POTVRZENI); // a note for obsluz, never for the browser
  h.set("X-Content-Type-Options", "nosniff");
  if (!h.has("Referrer-Policy")) h.set("Referrer-Policy", "strict-origin-when-cross-origin");
  if (!h.has("Cache-Control")) h.set("Cache-Control", "no-store");
  if (!h.has("Content-Security-Policy") && !(h.get("Content-Type") || "").startsWith("text/html")) {
    h.set("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'");
  }
  if (!vyvoj(env)) h.set("Strict-Transport-Security", "max-age=31536000");
  return vysledek;
}

// ── Invoice orders: customers in Czechia only, for now ───────────────
// (batch B, 14. 11. 2026). The web order is an invoice from a Czech firm in
// Kč, paid by bank transfer with a variable symbol. A customer abroad needs
// another VAT regime (reverse charge with a VAT ID in the EU, the customer's
// country's VAT through OSS for a consumer, none at all outside the EU), a
// payment the bank can match without the symbol and an invoice in their
// language — none of that exists yet. So a foreign order is refused here,
// in every product (each one's objednavka.js is its own and old), and the
// page says so before the customer fills anything in (web/simtegen.js);
// customers abroad subscribe in the Android app, where Google Play sells
// and handles the tax. Cloudflare's country of the connection; none (a
// local run, Tor, unknown) is let through — the order still needs a login
// and the firm issues the invoice, never the customer.
function objednavkaMimoCesko(request) {
  const zeme = request.cf && request.cf.country;
  if (typeof zeme !== "string" || !/^[A-Z]{2}$/.test(zeme) || zeme === "XX" || zeme === "T1" || zeme === "CZ") {
    return null;
  }
  return odpovedJson({
    chyba: "Objednávka na fakturu je zatím jen pro zákazníky v Česku.", kod: "objednavka_jen_cesko",
  }, 422);
}

// A Google Play purchase that still renews: Google charges it again at the
// end of the period whatever else the account pays. CANCELED does not
// count — it runs out and is never charged again. ON_HOLD, PAUSED and
// PENDING count whatever the date: they store plati_do = 0 (no access now),
// yet Google charges the moment the card works, the pause ends or the cash
// is paid — an invoice ordered meanwhile was paying twice (audit
// 19. 11. 2026). The table exists only with the Play module; without it
// nothing renews. Kept here, not imported from predplatne.js or
// play_nakupy.js: a template refresh brings this file into a live product
// without the rest, and an import the old file lacks breaks the product's
// build (functions/api/ucet/smazat.js keeps its own copy).
async function beziPlay(env, uzivatelId) {
  try {
    const radek = await databazeSablony(env).prepare(
      "SELECT 1 AS x FROM play_nakupy WHERE uzivatel_id = ? AND (stav IN ('SUBSCRIPTION_STATE_ON_HOLD', " +
      "'SUBSCRIPTION_STATE_PAUSED', 'SUBSCRIPTION_STATE_PENDING') OR (plati_do > ? AND stav IN " +
      "('SUBSCRIPTION_STATE_ACTIVE', 'SUBSCRIPTION_STATE_IN_GRACE_PERIOD'))) LIMIT 1"
    ).bind(uzivatelId, tedSablony()).first();
    return Boolean(radek);
  } catch {
    return false;
  }
}

// One subscription, one way of paying (audit before Play production,
// 18. 11. 2026). An invoice ordered while Google Play still renews meant
// paying twice: the invoice extended the period, Google charged on. The
// demo and the check account (…@ukazka.invalid) order nothing either — the
// firm would number and send an invoice to an address nobody reads. Here,
// not in objednavka.js: that one is each product's own and old.
async function objednavkaNelze(context) {
  const uzivatel = uzivatelSablony(context);
  if (!uzivatel) return null; // the handler answers 401
  if (String(uzivatel.email || "").endsWith("@ukazka.invalid")) {
    return odpovedJson({ chyba: "V ukázce se nic neobjednává.", kod: "ukazka_neobjednava" }, 403);
  }
  if (await beziPlay(context.env, uzivatel.id)) {
    return odpovedJson({
      chyba: "Předplatné vám běží přes Google Play — platí se tam a tam se i ruší.", kod: "plati_play",
    }, 409);
  }
  return null;
}

// (The same function as in the template's functions/api/objednavka.js.)
// Is this price-list item's price for one month? SimteGen says so in
// `mesicu` (the months one payment covers). A list from before it: only
// when every word is known to mean one fixed monthly price (meny._obdobi in
// SimteGen) — "sezóna (6 měsíců)" and "za vozidlo a měsíc" hold the word
// too, and their price times the months ordered is a wrong total.
function mesicniPolozka(polozka) {
  if (polozka.mesicu !== undefined) return polozka.mesicu === 1;
  const j = String((polozka.jednotka && typeof polozka.jednotka === "object"
    ? polozka.jednotka.cs : polozka.jednotka) || "")
    .normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/\s+/g, " ").trim();
  const slovo = "(?:za|na|a|kc|czk|korun|predplatne(?:ho)?|pausal|kazdy|firemni|(?:1 )?firm[au])";
  return !j || new RegExp("^[ /.,]*(?:" + slovo + "[ /.,]+)*(?:1[ -]?)?mes(?:ic(?:ne|ni)?)?(?:[ /.,]+" + slovo + ")*[ /.,]*$").test(j);
}

// The price of a web order is the approved list's (web/cenik.json): months
// × the item's monthly price. The number the page sends is only compared —
// a product's own older objednavka.js stored it and mailed it back as the
// confirmed price. A mismatch (a page from before a price change, or a
// request written by hand) is a 409 before the handler runs. No list, or an
// item whose price is not "per month": nothing to compare, the handler and
// the firm's invoice (approved pricing) decide as before. The template's
// objednavka.js computes the same; kept here too because this file reaches
// every product and the handler does not.
async function objednavkaCena(context) {
  const { request, env } = context;
  if (!uzivatelSablony(context)) return null; // the handler answers 401
  let telo;
  try {
    telo = await request.clone().json();
  } catch {
    return null; // the handler answers a body that is not JSON
  }
  const zadana = telo && telo.cena_czk;
  const mesice = Number(telo && telo.mesice);
  if (zadana === undefined || zadana === null || !Number.isInteger(mesice)) return null;
  let cenik = null;
  try {
    const odpoved = await env.ASSETS.fetch(new URL("/cenik.json", request.url));
    cenik = odpoved.ok ? await odpoved.json() : null;
  } catch {
    cenik = null;
  }
  if (!cenik || !Array.isArray(cenik.polozky)) return null;
  const nazev = (p) => String((p.nazev && typeof p.nazev === "object" ? p.nazev.cs : p.nazev) || "");
  const chtena = typeof telo.varianta === "string" ? telo.varianta.trim() : "";
  const polozka = chtena
    ? cenik.polozky.find((p) => p && (p.id === chtena || nazev(p) === chtena))
    : (cenik.polozky.find((p) => p && p.id === "doporuceni") || cenik.polozky[0]);
  if (!polozka || !polozka.ceny) return null;
  const kc = Number(String(polozka.ceny.CZK ?? "").replace(",", "."));
  if (!Number.isInteger(kc) || kc <= 0 || !mesicniPolozka(polozka)) return null;
  if (Math.round(Number(zadana)) === kc * mesice) return null;
  return odpovedJson({ chyba: "Ceník se mezitím změnil — obnovte prosím stránku a zkontrolujte cenu.",
    kod: "cenik_zmenen" }, 409);
}

// Grace for a renewal ordered in time (owner, 19. 11. 2026). The renewal
// reminder goes a week before the end, so a customer who ordered then and
// paid on the due date was locked out for days. Whoever ordered BEFORE the
// paid period (or the trial) ended keeps access until the invoice is due
// plus three days for the bank; the payment then extends as always. The due
// day is the invoice's own (objednavky.splatnost, written by the Faktura
// workflow): the terms promise access until the due date, and 17 days
// counted from the order cut it short when the invoice went out later or
// with a longer due date. Those 17 days (14 to pay + 3) stay as the rule
// while the day is not known, and as the least a customer gets.
//
// Only an order placed before the period ended counts, a cancelled or paid
// one does not, and the due day comes only from the firm's signed workflow
// — product code may not write it (bezpecnostni_kontrola). The trial counts
// too (owner, 16. 12. 2026), and the grace itself is never stored. When the
// period ended is what the product says: in the template's predplatne.js
// only a payment or the firm moves the trial's end, a product with a trial
// of its own answers for its own rule.
// And only over a "vyprselo" the product itself computed — a product's own
// rules (a team member's access) are not overruled. Here, not in
// predplatne.js: that file is the product's, and only this one reaches live
// products with a template refresh. Before the handlers, so /api/ja, the
// trial bar, the "why are you leaving" question and every
// vyzadujPredplatne() see the same state.
const OCHRANNA_LHUTA_DNI = 17;
const PO_SPLATNOSTI_DNI = 3;

// When the access ended: the later of the paid period and the trial. The
// template's predplatne.js says both in plati_do; a product may keep the
// trial end apart (zkusebni_do) and answer plati_do: null to an account that
// never paid. Such an account can still have a date in the predplatne table
// — a longer trial it was promised before the product shortened it — and an
// order placed within that one was in time as well.
async function konecPristupu(env, ucet, p) {
  const konce = [Number(p.plati_do) || 0, Number(p.zkusebni_do) || 0];
  if (!p.plati_do) {
    try {
      const radek = await databazeSablony(env)
        .prepare("SELECT plati_do FROM predplatne WHERE uzivatel_id = ?").bind(ucet).first();
      konce.push(Number(radek && radek.plati_do) || 0);
    } catch { /* a product without the table: what it said */ }
  }
  return Math.max(...konce);
}

// The account's open orders placed by the end of the period. A product that
// uses the name "objednavky" for something else (bookings) keeps the
// subscription orders in objednavky_predplatneho, so that table is asked
// first; "mesice" only a subscription order has — a table without it is not
// read. The last query: a product before migration 0985. Literal queries,
// the security check wants SQL as written text.
async function otevreneObjednavky(env, ucet, konec) {
  try {
    return (await databazeSablony(env).prepare(
      "SELECT vytvoreno, NULL AS splatnost FROM objednavky_predplatneho WHERE uzivatel_id = ? " +
      "AND stav IN ('nova', 'fakturovana') AND vytvoreno <= ?"
    ).bind(ucet, konec).all()).results || [];
  } catch { /* the template's table */ }
  try {
    return (await databazeSablony(env).prepare(
      "SELECT vytvoreno, splatnost, mesice FROM objednavky WHERE uzivatel_id = ? " +
      "AND stav IN ('nova', 'fakturovana') AND vytvoreno <= ?"
    ).bind(ucet, konec).all()).results || [];
  } catch { /* without the due day */ }
  try {
    return (await databazeSablony(env).prepare(
      "SELECT vytvoreno, NULL AS splatnost, mesice FROM objednavky WHERE uzivatel_id = ? " +
      "AND stav IN ('nova', 'fakturovana') AND vytvoreno <= ?"
    ).bind(ucet, konec).all()).results || [];
  } catch {
    return []; // a product without orders: nothing to wait for
  }
}

// Until when one order holds the access: the end of the due day plus the
// bank's three days, never less than the 17 days from the order.
function konecLhuty(objednavka) {
  const zObjednavky = Number(objednavka.vytvoreno) + OCHRANNA_LHUTA_DNI * 86400;
  const den = /^\d{4}-\d{2}-\d{2}$/.test(String(objednavka.splatnost || ""))
    ? Date.parse(`${objednavka.splatnost}T00:00:00Z`) / 1000 : NaN;
  return Number.isFinite(den) ? Math.max(zObjednavky, den + (1 + PO_SPLATNOSTI_DNI) * 86400) : zObjednavky;
}

async function ochrannaLhuta(context) {
  const { env, data } = context;
  const p = data.predplatne;
  const uzivatel = uzivatelSablony(context);
  if (!uzivatel || !p || p.stav !== "vyprselo") return;
  // Where a shop and not a person subscribes, the order belongs to the
  // shop (data.servis, set by the product's server from the session). The
  // product's word is enough here: orders are only read, and the answer
  // goes back into data.predplatne, which is the product's own as well.
  const ucet = (data.servis && data.servis.id) || uzivatel.id;
  const konecObdobi = await konecPristupu(env, ucet, p);
  if (!konecObdobi) return;
  const konce = (await otevreneObjednavky(env, ucet, konecObdobi)).map(konecLhuty).filter(Number.isFinite);
  const konec = Math.max(0, ...konce);
  const nyni = tedSablony();
  if (konec <= nyni) return;
  data.predplatne = { ...p, stav: "aktivni", plati_do: konec,
    dni_zbyva: Math.ceil((konec - nyni) / 86400), ochranna_lhuta: true };
}

// A product that moved to __Host-relace may still read the old name in its
// own session code (spolecne.js is the product's file, and an old one reads
// "relace" until 8. 12. 2026). The old name could have been planted by a
// sibling host, so the account it names is dropped here, before any handler
// sees it; relaceVOdpovedi then clears the cookie.
function jenStaraRelace(request, env) {
  const nazev = jmenoRelace(request, env);
  return nazev !== STARA_RELACE && ctiCookie(request, nazev) === null && ctiCookie(request, STARA_RELACE) !== null;
}

// Reports from a signed-in account. The product's hourly cap counts every
// customer's report, anonymous ones included (ochrana.brzdaHlaseni). A demo
// or check account is no customer and anyone can make many, so their
// reports (the demo data may carry one, play/ukazka.json) have a small cap
// of their own: a script spinning up demos neither floods the mailbox nor
// spends the customers' cap.
const LIMIT_HLASENI_UKAZKA = 20;
// Asked before the product's cap, so what one account sends over its own
// never counts against the others. Above the five an hour of
// functions/api/hlaseni.js: this one counts a mistyped attempt as well.
const LIMIT_HLASENI_UCET = 10;

async function brzdaHlaseniUctu(context) {
  const uzivatel = uzivatelSablony(context);
  if (!uzivatel) return null; // the handler answers 401
  const moc = () => odpovedJson({ chyba: "Teď přijímáme hodně hlášení — zkuste to prosím za hodinu.",
    kod: "moc_hlaseni" }, 429, { "Retry-After": String(HODINA_S) });
  if (String(uzivatel.email || "").endsWith(UKAZKOVY_UCET)) {
    return (await vLimitu(context.env, "hlaseni_ukazka", "vse", LIMIT_HLASENI_UKAZKA, HODINA_S)) ? null : moc();
  }
  if (!(await vLimitu(context.env, "hlaseni_ucet", String(uzivatel.id), LIMIT_HLASENI_UCET, HODINA_S))) return moc();
  return (await brzdaHlaseni(context.env)) ? null : moc();
}

// The confirmation page for a link, naming its account (A-03). Read only:
// the link is spent by the button's POST, never here. A link that is used,
// expired or unknown is said so at once. The language is the link's own
// (migration 0950, the page the customer asked from); before it, Czech.
// Anything that fails here falls back to the plain page — a customer must
// still be able to sign in.
async function stranaPotvrzeni(context, token) {
  const { env } = context;
  let odkaz;
  try {
    odkaz = await databazeSablony(env).prepare("SELECT * FROM prihlasovaci_odkazy WHERE otisk_tokenu = ?")
      .bind(await otisk(token)).first();
  } catch {
    return potvrzeniPrihlaseni(token);
  }
  const jazyk = odkaz && odkaz.jazyk;
  if (!odkaz || Number(odkaz.pouzito) || !(Number(odkaz.expirace) > tedSablony())) return neplatnyOdkaz(jazyk);
  const email = String(odkaz.email || "").trim().toLowerCase();
  const ja = uzivatelSablony(context);
  const prihlasen = ja ? String(ja.email || "").trim().toLowerCase() : "";
  return potvrzeniPrihlaseni(token, {
    email,
    jiny: prihlasen && prihlasen !== email ? prihlasen : "",
    jazyk,
  });
}

// The login link that is about to create an account (its mailbox and
// label), or null: an existing account, a used, expired or unknown link.
async function odkazNovehoUctu(context, token) {
  if (!/^[0-9a-f]{64}$/.test(token)) return null;
  const odkaz = await databazeSablony(context.env).prepare(
    "SELECT * FROM prihlasovaci_odkazy WHERE otisk_tokenu = ? AND pouzito = 0 AND expirace > ?"
  ).bind(await otisk(token), tedSablony()).first();
  if (!odkaz || String(odkaz.email).endsWith(UKAZKOVY_UCET)) return null;
  const ucet = await databazeSablony(context.env).prepare("SELECT 1 FROM uzivatele WHERE email = ?").bind(odkaz.email).first();
  return ucet ? null : odkaz;
}

// A new account whose mailbox deleted an account within the last 12 months
// continues that account's trial: the trial counts from uzivatele.vytvoreno
// in every product (predplatne.js), so the account takes the old creation
// time. Deleting the account and signing in again must not be a free new
// trial. Before migration 0970 the table is missing and nothing happens.
async function navazZkusebni(context, email) {
  const { env } = context;
  const vytvoreno = await najdiZkusebni(env, databazeSablony(env), email);
  if (vytvoreno === null) return;
  await databazeSablony(env).prepare("UPDATE uzivatele SET vytvoreno = ? WHERE email = ? AND vytvoreno > ?")
    .bind(vytvoreno, email, vytvoreno).run();
}

export async function onRequest(context) {
  return zabezpec(await obsluz(context), context.env);
}

// Every production deploy also lives on at its own address,
// https://<hash>.<repo>.pages.dev, bound to the live database — with the
// code of its day (security audit 19. 11. 2026: a September deploy, from
// before the login and abuse guards, still answered; its address sits in the
// public Actions log). The API answers in production only on the product's
// own addresses: its domain and <repo>.pages.dev. A preview (VYVOJ, its own
// database) is unaffected, and so is a rollback — Cloudflare promotes the
// old deploy onto the same domain. Deploys made before this line keep their
// old code: those the owner deletes in Cloudflare once.
function staraAdresa(env, url) {
  if (vyvoj(env)) return false;
  const host = url.hostname.toLowerCase();
  return host.endsWith(".pages.dev") && host.split(".").length > 3;
}

// One spelling per API path (audit 12. 12. 2026, A-01). Every guard below
// compares the path exactly ("/api/prihlaseni"), and so do the modules'
// middlewares and some handlers. Pages Functions routes more spellings to
// the same handler: its router matches with an optional trailing slash and
// without regard to letter case (path-to-regexp, as wrangler bundles it for
// production too), so "/api/prihlaseni/" or "/api/Prihlaseni" reached the
// handler past every limit, the demo account's order ban and the report
// caps. Normalising the path here would not reach the comparisons in other
// files; refusing every other spelling keeps all of them true at once. The
// rule is Pneusklad's own (its functions/_middleware.js nekanonickaCesta,
// which runs before this file and refuses the same set), so the two never
// disagree. No page calls such a path: the template's and the modules'
// pages use exact lowercase paths, and dynamic segments are numeric ids.
// Percent-encoding is refused whole — "%2F" would be a slash the router
// does not see, "%70" another spelling of a letter, and a non-ASCII path
// (always encoded by the URL parser) is no API path of ours. "." and ".."
// segments the URL parser already resolved; a "\" it turned into "/".
export function nekanonickaCesta(cesta) {
  if (!/^\/api(?:[/\\%]|$)/i.test(cesta)) return false;
  return !cesta.startsWith("/api/") || cesta !== cesta.toLowerCase()
    || /\/\/|\/$|%|\\|\/\.\.?(?:\/|$)/.test(cesta);
}

async function obsluz(context) {
  const { request, env } = context;
  const url = new URL(request.url);
  const cesta = url.pathname;
  if (nekanonickaCesta(cesta)) {
    return odpovedJson({ chyba: "Neznámá adresa.", kod: "neznama_adresa" }, 404);
  }
  if (staraAdresa(env, url)) {
    return odpovedJson({ chyba: "Tahle adresa aplikace už neplatí.", kod: "stara_adresa" }, 404);
  }
  if (context.data && jenStaraRelace(request, env)) {
    context.data.uzivatel = null;
    context.data.predplatne = null;
  }
  if (!BEZ_TELA.has(request.method)) {
    if (zCiziStranky(request, url)) {
      return odpovedJson({ chyba: "Požadavek z cizí stránky jsme odmítli.", kod: "cizi_stranka" }, 403);
    }
    const typ = (request.headers.get("Content-Type") || "").split(";")[0].trim().toLowerCase();
    // The login confirmation is the one real form (ochrana.js).
    if (FORMULAROVE.has(typ) && cesta !== "/api/overeni") {
      return odpovedJson({ chyba: "Požadavek musí být ve formátu JSON.", kod: "format" }, 415);
    }
  }

  // A product whose handler still logs in on GET (built before the
  // confirmation page): GET shows the page, the page's POST goes to that
  // handler as the GET it understands. And every product whose page is
  // this template's plain one (ZNACKA_POTVRZENI): the page that names the
  // account instead (A-03, stranaPotvrzeni). A product with a page of its
  // own (Pneusklad names the account itself) keeps it.
  const stareOvereni = cesta === "/api/overeni" && typeof overeniProduktu.onRequestPost !== "function";
  if (cesta === "/api/overeni" && request.method === "GET") {
    const token = url.searchParams.get("token") || "";
    if (/^[0-9a-f]{64}$/.test(token)) {
      try {
        await krokOtevreno(context, token);
      } catch {
        // Before migration 0986: not counted, the page is what matters.
      }
      const produktu = stareOvereni ? null : await context.next();
      return !produktu || produktu.headers.has(ZNACKA_POTVRZENI) ? stranaPotvrzeni(context, token) : produktu;
    }
    if (stareOvereni) return context.next();
  }
  let tokenOvereni = null;
  let predat = null;
  if (cesta === "/api/overeni" && request.method === "POST") {
    tokenOvereni = await tokenZPotvrzeni(request.clone());
    if (stareOvereni) {
      const cil = new URL("/api/overeni", url);
      cil.searchParams.set("token", tokenOvereni);
      predat = new Request(cil.toString(), { method: "GET", headers: request.headers });
    }
  }

  if (request.method === "POST" && cesta === "/api/prihlaseni") {
    const zastaveno = await brzdaPrihlaseni(context);
    if (zastaveno) return zastaveno;
  }
  if (request.method === "POST" && cesta === "/api/objednavka") {
    const mimo = objednavkaMimoCesko(request) || await objednavkaNelze(context) || await objednavkaCena(context);
    if (mimo) return mimo;
  }
  if (request.method === "POST" && cesta === "/api/hlaseni") {
    const stop = await brzdaHlaseniUctu(context);
    if (stop) return stop;
  }

  // The Android app opening its start page is not a visitor of the web
  // (owner, 29. 12. 2026): counted as an opening, and the product's own
  // navsteva.js — which would add it to the visits — is not asked.
  if (request.method === "POST" && cesta === "/api/navsteva" && zAplikace(request)) {
    if (await vLimitu(env, "navsteva_ip", adresaKlienta(request, env), LIMIT_NAVSTEV_IP, HODINA_S)) {
      try {
        await krokUvod(context, request);
      } catch {
        // Before migration 0986, or not JSON: an opening not counted.
      }
    }
    return odpovedJson({ ok: true }, 200);
  }

  // The body is the handler's to read; a copy is taken before it does.
  const kopie = request.method === "POST" && (cesta === "/api/prihlaseni" || cesta === "/api/navsteva")
    ? request.clone() : null;
  let odkaz = null;
  let odkazJazyk = null;
  let emailJazyk = "";
  let novyUcet = null;
  if (tokenOvereni) {
    try {
      odkaz = await odkazPredOverenim(context, tokenOvereni);
    } catch {
      // Before the migration, or a bad token: the handler decides, not us.
    }
    try {
      novyUcet = await odkazNovehoUctu(context, tokenOvereni);
    } catch {
      // A bad token: the handler decides.
    }
    try {
      odkazJazyk = await jazykOdkazu(context, tokenOvereni);
    } catch {
      // Before migration 0950: the account stays Czech, as before.
    }
  }
  if (request.method === "POST" && (cesta === "/api/prihlaseni" || cesta === "/api/objednavka"
      || cesta === "/api/odstoupeni")) {
    try {
      context.data.produkt = (await nactiNazev(context)) || undefined;
    } catch {
      // Without a name the mail says "Váš přihlašovací odkaz", as before.
    }
    try {
      context.data.barva = (await nactiBarvu(context)) || undefined;
    } catch {
      // Without the colour the square is ink; the mail goes all the same.
    }
  }
  if (request.method === "POST" && cesta === "/api/prihlaseni") {
    try {
      // The page may say which language it shows (the template's login form
      // does); otherwise the browser's, like the page's own choice.
      let zadany = "";
      try {
        const telo = await request.clone().json();
        zadany = String(telo.jazyk || "");
        emailJazyk = String(telo.email || "").trim().toLowerCase();
      } catch {
        // the handler answers a body that is not JSON
      }
      context.data.jazyk = jazykZadosti(await nactiJazyky(context), zadany, request.headers.get("Accept-Language"));
    } catch {
      // Czech, as before.
    }
  }
  await ochrannaLhuta(context);
  let odpoved = predat ? await context.next(predat) : await context.next();
  if (request.method === "POST" && cesta === "/api/prihlaseni") {
    odpoved = await bezOdkazu(odpoved, env);
  }
  try {
    await zapis(context, kopie, odkaz, odpoved);
  } catch {
    // See the header: never the customer's problem.
  }
  try {
    await zapisJazyk(context, emailJazyk, odkazJazyk, odpoved);
  } catch {
    // Same rule: a language not remembered is Czech mail, not a failed login.
  }
  if (novyUcet && odpoved.status === 303) {
    try {
      await navazZkusebni(context, novyUcet.email);
    } catch {
      // Before migration 0970: a new trial, as before.
    }
  }
  try {
    if (cesta === "/api/navsteva" && kopie && odpoved.ok) await krokUvod(context, kopie);
    else if (emailJazyk && odpoved.ok) await krokOdeslano(context, emailJazyk);
    // The login's own finding, made for the trial (navazZkusebni) long before
    // anything was counted. The count only reads it and must never ask for
    // the account itself: the policy allows that once, at the link's request.
    else if (novyUcet && odpoved.status === 303) await zapisKrok(env, "ucet", novyUcet.zdroj);
  } catch {
    // Before migration 0986, or an odd body: a number missing, nothing else.
  }
  let vysledek = odpoved;
  if (request.method === "GET" && cesta === "/api/ja" && odpoved.ok) {
    try {
      vysledek = await sJa(context, odpoved);
    } catch {
      // The product's answer, untouched, rather than none.
    }
  }
  if (vysledek.ok) {
    try {
      vysledek = await relaceVOdpovedi(context, vysledek);
    } catch {
      // A login that is not renewed today is renewed tomorrow.
    }
  }
  return vysledek;
}
