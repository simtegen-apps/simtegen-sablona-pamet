// simtegen-ochrana — ze šablony, NEUPRAVOVAT V PRODUKTU (stavba ho obnoví).
//
// Abuse limits and the login confirmation page, shared by the template's
// Functions. Outside functions/ for the same reason as spolecne.js:
// everything under functions/ is a route candidate. A file of its own and
// not part of spolecne.js because spolecne.js is the PRODUCT's file (seeded
// once, then the builder's): the infrastructure handlers that use these
// helpers are refreshed into products built long ago, and an import of a
// name their old spolecne.js does not export would break the whole
// Functions bundle on deploy. This file travels with them.

import { htmlEmailu, jazykTextu, PRIHLASIT, PRILOHA_LOGA } from "./email_obal.js";

const KODOVAC = new TextEncoder();

// ── The customer's language (batch B, 14. 11. 2026) ──────────────────
// The languages the template speaks; a product says which of them it does
// in <meta name="simtegen-jazyky"> (no meta = Czech only). The choice is
// the page's (web/simtegen.js vyberJazyk): the language asked for, then the
// browser's in order (Slovak reads Czech), then English if the product has
// it — so the login mail matches the screen the customer is looking at.
// This list is what the server has words for, not what is switched on: a
// language counts only when the product's page declares it, and the
// product's CI lets a page declare only what jazyky.json switches on
// (kontrola_jazyku.py). So switching Polish on changes no file here.
export const JAZYKY_SABLONY = ["cs", "en", "pl", "de"];

export function jazykyZeStranky(html) {
  const m = String(html || "").match(/<meta\s+name=["']simtegen-jazyky["']\s+content=["']([^"'<>]*)["']/i);
  const jazyky = m ? m[1].split(/[\s,]+/).filter((j) => JAZYKY_SABLONY.includes(j)) : [];
  return jazyky.includes("cs") ? jazyky : ["cs", ...jazyky];
}

export function jazykZadosti(jazyky, zadany, acceptLanguage) {
  if (jazyky.length < 2) return "cs";
  if (jazyky.includes(zadany)) return zadany;
  for (const kus of String(acceptLanguage || "").split(",")) {
    let j = kus.split(";")[0].trim().toLowerCase().split("-")[0];
    if (j === "sk") j = "cs";
    if (jazyky.includes(j)) return j;
  }
  return jazyky.includes("en") ? "en" : "cs";
}

// The login mail. Czech word for word as the template always wrote it (the
// build swaps an older product's own copy of that text for this call —
// stavitel._EMAIL_JAZYK); the other languages for a customer reading the
// app in them.
// The HTML part is the same text in the product's dress, the link as a
// button (email_obal.js); `barva` is the product's colour the template
// middleware read from web/produkt.css — absent (an older product's call
// with three arguments) the square is ink, nothing else changes.
const EMAIL_PRIHLASENI = {
  cs: { zprava: (produkt, odkaz) => ({
    subject: produkt ? `${produkt}: přihlašovací odkaz` : "Váš přihlašovací odkaz",
    text: "Dobrý den,\n\npro přihlášení" + (produkt ? ` do služby ${produkt}` : "")
      + " otevřete tento odkaz (platí 1 hodinu):\n"
      + `${odkaz}\n\nPokud jste o přihlášení nežádali, e-mail ignorujte.\n`,
  }) },
  en: { zprava: (produkt, odkaz) => ({
    subject: produkt ? `${produkt}: your sign-in link` : "Your sign-in link",
    text: "Hello,\n\nto sign in" + (produkt ? ` to ${produkt}` : "")
      + ", open this link (valid for 1 hour):\n"
      + `${odkaz}\n\nIf you did not ask to sign in, ignore this e-mail.\n`,
  }) },
  pl: { zprava: (produkt, odkaz) => ({
    subject: produkt ? `${produkt}: link do logowania` : "Link do logowania",
    text: "Dzień dobry,\n\naby zalogować się" + (produkt ? ` do aplikacji ${produkt}` : "")
      + ", proszę otworzyć ten link (ważny przez 1 godzinę):\n"
      + `${odkaz}\n\nJeśli to nie Państwo prosili o logowanie, proszę zignorować tę wiadomość.\n`,
  }) },
  de: { zprava: (produkt, odkaz) => ({
    subject: produkt ? `${produkt}: Ihr Anmeldelink` : "Ihr Anmeldelink",
    text: "Guten Tag,\n\num sich" + (produkt ? ` bei ${produkt}` : "")
      + " anzumelden, öffnen Sie bitte diesen Link (1 Stunde gültig):\n"
      + `${odkaz}\n\nWenn Sie keine Anmeldung angefordert haben, ignorieren Sie diese E-Mail bitte.\n`,
  }) },
};

export function prihlasovaciEmail(produkt, odkaz, jazyk, barva) {
  const j = jazykTextu(jazyk, EMAIL_PRIHLASENI);
  const zprava = EMAIL_PRIHLASENI[j].zprava(produkt, odkaz);
  zprava.html = htmlEmailu({
    predmet: zprava.subject, text: zprava.text, produkt, barva, jazyk: j,
    tlacitko: { odkaz, popisek: PRIHLASIT[j] },
  });
  // The HTML's logo is cid:-referenced: without the attachment it is broken.
  zprava.attachments = [PRILOHA_LOGA];
  return zprava;
}

export function vyvoj(env) {
  // Development mode is an explicit opt-in (preview deployments and local
  // runs set VYVOJ=ano), never the absence of production settings: a
  // renamed or deleted mail variable must not quietly turn a live product
  // into one that hands out login links.
  return Boolean(env) && env.VYVOJ === "ano";
}

async function sha256(text) {
  const digest = await crypto.subtle.digest("SHA-256", KODOVAC.encode(text));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export function adresaKlienta(request, env) {
  // Cloudflare sets CF-Connecting-IP and a client cannot override it on
  // the edge. Without it in production every caller shares one bucket
  // (fail closed); without it in development mode this is a local run
  // (acceptance tests, personas — one machine, many accounts): null, and
  // vLimitu skips the per-address limit, the per-product ones still count.
  const ip = request.headers.get("CF-Connecting-IP");
  if (ip) return sitAdresy(ip);
  return vyvoj(env) ? null : "neznama";
}

// An IPv6 address counts by its /48 — one connection is often given a whole
// /48 (and at least a /64), and a narrower prefix let a script take a new
// budget per request. IPv4 stays the address itself.
export function sitAdresy(ip) {
  const a = String(ip || "").trim().toLowerCase();
  // IPv4, and IPv4 written as IPv6 (::ffff:1.2.3.4): the address itself.
  if (!a.includes(":") || a.includes(".")) return a;
  const [hlava, ocas] = a.split("::");
  const prvni = hlava ? hlava.split(":") : [];
  const posledni = ocas !== undefined && ocas ? ocas.split(":") : [];
  const chybi = Math.max(0, 8 - prvni.length - posledni.length);
  const vse = ocas !== undefined ? [...prvni, ...Array(chybi).fill("0"), ...posledni] : prvni;
  return vse.slice(0, 3).map((s) => s.replace(/^0+(?=.)/, "") || "0").join(":") + "::/48";
}

export function adresaProPocitani(email) {
  // One mailbox, one budget: "jan+1@", "jan+2@" … all land in jan@, so a
  // script cannot bomb one inbox (or farm trial accounts) by varying the
  // tag. Gmail also ignores dots. Only for COUNTING — the link still goes
  // to exactly the address the customer typed.
  const [mistni, domena] = String(email || "").trim().toLowerCase().split("@");
  if (!mistni || !domena) return String(email || "").trim().toLowerCase();
  let jmeno = mistni.split("+")[0];
  let kde = domena;
  if (kde === "googlemail.com") kde = "gmail.com";
  if (kde === "gmail.com") jmeno = jmeno.replace(/\./g, "");
  return `${jmeno}@${kde}`;
}

// ── The used trial of a deleted account (migration 0970) ─────────────
// A new account under a mailbox that deleted one within 12 months continues
// the old trial. What is kept is a digest of the mailbox (folded like the
// login limits, so "jan+2@" is the same one), never the address.
//
// The digest is an HMAC. Until 22. 12. 2026 it was a plain SHA-256, and an
// address is guessable: whoever got the table could hash a list of
// addresses and read who had an account. With a key that is not in the
// database the rows alone say nothing. Two forms therefore exist:
//   64 hex characters      SHA-256("zkusebni|" + mailbox), no key
//   "h1:" + 64 characters  HMAC(key, that same SHA-256)
// The new form is made FROM the old one, so rows written before the change
// get the key without anybody knowing their address (uklidZkusebnich).
const ZKUSEBNI_PO_SMAZANI_S = 365 * 86400;
const S_KLICEM = "h1:";
// The label separates this use from every other the same secret may get.
// Changing it orphans every stored digest, like changing the secret does.
const STITEK_OTISKU = "simtegen/zkusebni-po-smazani/v1";
// Rows converted per login request. Small because a customer is waiting for
// the login link and pays for the batch in time; D1's limit of queries per
// invocation is not the reason (a whole batch counts as one query). What is
// left waits for the next login.
const DAVKA_PREVODU = 10;

async function otiskBezKlice(email) {
  return sha256(`zkusebni|${adresaProPocitani(email)}`);
}

// The key: derived (HKDF) from RESEND_API_KEY, the one secret every
// production deploy of a product with accounts has — without it nobody can
// sign in, so no account is there to delete. Not a value of its own in D1:
// a leaked database would bring both. A new Resend key makes the stored
// digests unmatchable: those people may start one more trial and the rows
// expire on time; nobody loses access. null = no usable key; the length
// check refuses a placeholder, which would be no secret at all.
async function klicOtisku(env) {
  const tajemstvi = String((env && env.RESEND_API_KEY) || "").trim();
  if (tajemstvi.length < 20) return null;
  const zaklad = await crypto.subtle.importKey("raw", KODOVAC.encode(tajemstvi), "HKDF", false, ["deriveKey"]);
  return crypto.subtle.deriveKey(
    { name: "HKDF", hash: "SHA-256", salt: new Uint8Array(32), info: KODOVAC.encode(STITEK_OTISKU) },
    zaklad, { name: "HMAC", hash: "SHA-256", length: 256 }, false, ["sign"],
  );
}

async function otiskSKlicem(klic, bezKlice) {
  const podpis = await crypto.subtle.sign("HMAC", klic, KODOVAC.encode(bezKlice));
  return S_KLICEM + [...new Uint8Array(podpis)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// Expired rows go first in every batch below: an expired digest merged into
// a live one would hand its old date to a trial that began rightfully anew.
function smazProsle(db, nyni) {
  return db.prepare("DELETE FROM zkusebni_po_smazani WHERE vyprsi <= ?").bind(nyni);
}

// One row from the old form to the new. INSERT … SELECT and the DELETE in
// one transaction: run twice, or by two requests at once, the second finds
// no old row and changes nothing. Both forms of one mailbox merge into the
// earlier start and the later expiry, as if there had been one all along.
function prevodRadku(db, bezKlice, sKlicem) {
  return [
    db.prepare(
      "INSERT INTO zkusebni_po_smazani (otisk, vytvoreno, vyprsi) " +
      "SELECT ?, vytvoreno, vyprsi FROM zkusebni_po_smazani WHERE otisk = ? " +
      "ON CONFLICT(otisk) DO UPDATE SET vytvoreno = MIN(vytvoreno, excluded.vytvoreno), " +
      "vyprsi = MAX(vyprsi, excluded.vyprsi)"
    ).bind(sKlicem, bezKlice),
    db.prepare("DELETE FROM zkusebni_po_smazani WHERE otisk = ?").bind(bezKlice),
  ];
}

// When an account is deleted (functions/api/ucet/smazat.js). Without a key
// nothing is written — a digest without one is never stored again, and the
// price is one more free trial, never a refused erasure. The callers of
// these three hold the database binding and pass it in.
export async function zapisZkusebni(env, db, email, vytvoreno) {
  const klic = await klicOtisku(env);
  if (!klic) return;
  const nyni = Math.floor(Date.now() / 1000);
  const bezKlice = await otiskBezKlice(email);
  const sKlicem = await otiskSKlicem(klic, bezKlice);
  await db.batch([
    smazProsle(db, nyni),
    ...prevodRadku(db, bezKlice, sKlicem),
    db.prepare(
      "INSERT INTO zkusebni_po_smazani (otisk, vytvoreno, vyprsi) VALUES (?, ?, ?) " +
      "ON CONFLICT(otisk) DO UPDATE SET vytvoreno = MIN(vytvoreno, excluded.vytvoreno), vyprsi = excluded.vyprsi"
    ).bind(sKlicem, vytvoreno, nyni + ZKUSEBNI_PO_SMAZANI_S),
  ]);
}

// When the mailbox's deleted account was made, or null. Both forms: a row
// the conversion has not reached yet (or cannot, without the key) counts.
export async function najdiZkusebni(env, db, email) {
  const klic = await klicOtisku(env);
  const bezKlice = await otiskBezKlice(email);
  const radek = await db.prepare(
    "SELECT MIN(vytvoreno) AS vytvoreno FROM zkusebni_po_smazani WHERE otisk IN (?, ?) AND vyprsi > ?"
  ).bind(bezKlice, klic ? await otiskSKlicem(klic, bezKlice) : bezKlice, Math.floor(Date.now() / 1000)).first();
  return radek && radek.vytvoreno ? Number(radek.vytvoreno) : null;
}

// Housekeeping on every login request (functions/api/_middleware.js): the
// expired rows go — the policy says 12 months, and the next deletion of an
// account may be far away — and a few old digests get the key. SimteGen's
// check after a deploy asks for a login link too, so a product with few
// customers converts as well. "< 'h'" is the old form by the primary key's
// order: hexadecimal digits sort before "h1:".
//
// A preview (VYVOJ=ano) never has the key: its old digests can never be
// converted, so they are deleted — its accounts are test accounts.
// Production without the key keeps them: they still hold the trial, and
// the key may come back.
export async function uklidZkusebnich(env, db) {
  const klic = await klicOtisku(env);
  const prikazy = [smazProsle(db, Math.floor(Date.now() / 1000))];
  if (klic) {
    const { results } = await db.prepare(
      "SELECT otisk FROM zkusebni_po_smazani WHERE otisk < 'h' AND length(otisk) = 64 LIMIT ?"
    ).bind(DAVKA_PREVODU).all();
    for (const r of results) prikazy.push(...prevodRadku(db, r.otisk, await otiskSKlicem(klic, r.otisk)));
  } else if (vyvoj(env)) {
    prikazy.push(db.prepare("DELETE FROM zkusebni_po_smazani WHERE otisk < 'h' AND length(otisk) = 64"));
  }
  await db.batch(prikazy);
}

// Reports per product and hour, signed-in (/api/hlaseni) and anonymous
// (/api/nahlasit) together: many demo or throwaway accounts must not turn
// into a flood of reports — every report becomes an issue and a triage.
export const LIMIT_HLASENI_HODINA = 60;

export async function brzdaHlaseni(env) {
  const n = Number.parseInt(String((env && env.LIMIT_HLASENI_HODINA) ?? ""), 10);
  return vLimitu(env, "hlaseni_produkt", "vse", Number.isFinite(n) && n > 0 ? n : LIMIT_HLASENI_HODINA, 3600);
}

// The per-product cap on login links for mailboxes with no account
// (functions/api/_middleware.js, LIMIT_PRIHLASENI_HODINA) answers "sent"
// and sends nothing — on purpose, so the answer never tells who has an
// account. That also meant a script with a few dozen addresses could keep
// new customers out for hours and nobody knew (audit 12. 12. 2026, A-07).
// So every refusal over the cap is counted per UTC day — one row, no
// address, no mailbox — and /api/provoz hands the count to the firm's
// operations watch (hlidac.py), which tells the owner from the first one.
// The row outlives its day by two, so the daily ask always finds it.
export const DRUH_STROP_SCHRANEK = "prihlaseni_strop_den";

export async function zapisStropSchranek(env) {
  try {
    const den = Math.floor(Date.now() / 1000 / 86400);
    await env.DB.prepare(
      "INSERT INTO limity (druh, klic, okno, pocet, vyprsi) VALUES (?, 'vse', ?, 1, ?) " +
      "ON CONFLICT(druh, klic, okno) DO UPDATE SET pocet = pocet + 1"
    ).bind(DRUH_STROP_SCHRANEK, den, (den + 3) * 86400).run();
  } catch {
    // A count not written is a warning missed, never a failed request.
  }
}

// One counter row per (kind, key, window). The key is a digest that
// includes the window number, so the same address gives a different key
// every window: nothing here links one hour to the next, and rows are
// deleted shortly after their window ends (uklid). An IP address or e-mail
// is never stored as such.
export async function vLimitu(env, druh, hodnota, max, oknoS) {
  if (hodnota === null) return true; // see adresaKlienta
  try {
    const nyni = Math.floor(Date.now() / 1000);
    const okno = Math.floor(nyni / oknoS);
    const klic = (await sha256(`${druh}|${okno}|${hodnota}`)).slice(0, 32);
    const radek = await env.DB.prepare(
      "INSERT INTO limity (druh, klic, okno, pocet, vyprsi) VALUES (?, ?, ?, 1, ?) " +
      "ON CONFLICT(druh, klic, okno) DO UPDATE SET pocet = pocet + 1 RETURNING pocet"
    ).bind(druh, klic, okno, (okno + 1) * oknoS).first();
    if (Math.random() < 0.05) await uklid(env, nyni);
    return Boolean(radek) && Number(radek.pocet) <= max;
  } catch {
    // Fail closed: a limit we cannot count is a limit we cannot keep. A
    // broken table means "try later" for a moment, never an open door for
    // a script while nobody looks.
    return false;
  }
}

async function uklid(env, nyni) {
  // Housekeeping without a scheduler: a few percent of counted requests
  // sweep the windows that are over.
  await env.DB.prepare("DELETE FROM limity WHERE vyprsi < ?").bind(nyni - 60).run();
}

const HTML_ZNAKY = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

function escapuj(text) {
  return String(text).replace(/[&<>"']/g, (z) => HTML_ZNAKY[z]);
}

// The header a page of this file carries when it does not yet name the
// account (an older product's overeni.js calls potvrzeniPrihlaseni(token)
// alone). functions/api/_middleware.js sees it, looks the link up and
// answers the page that names the account instead — so every product that
// uses this page gets the fix with the template refresh, its own
// overeni.js untouched. Never leaves the middleware.
export const ZNACKA_POTVRZENI = "X-SimteGen-Potvrzeni";

const TEXTY_POTVRZENI = {
  cs: {
    titulek: "Přihlášení",
    nadpis: "Přihlášení",
    uvod: "Přihlášení dokončíte tlačítkem níže.",
    jako: (e) => `Přihlásit se jako ${e}?`,
    vysvetleni: (e) => `Odkaz z e-mailu vás přihlásí do účtu ${e}. Pokud to není vaše adresa, nepokračujte — `
      + "odkaz vám mohl poslat někdo jiný, aby viděl, co do aplikace zapíšete.",
    jiny: (j, e) => `Pozor: v tomto prohlížeči jste teď přihlášeni jako ${j}. Tlačítkem se z tohoto účtu `
      + `odhlásíte a přihlásíte se do účtu ${e}.`,
    znaky: "Zvýrazněné znaky v adrese nejsou z běžné abecedy. Než budete pokračovat, zkontrolujte, že je to opravdu vaše adresa.",
    domena: "Doména adresy má znaky mimo běžnou abecedu, proto ji ukazujeme v zápisu, na který e-mail opravdu šel (xn--…). Zkontrolujte, že je to opravdu vaše adresa.",
    tlacitko: "Přihlásit se",
    zpet: "Zpět na úvod bez přihlášení",
    neplatny: "Odkaz už neplatí",
    neplatnyText: "Přihlašovací odkaz je použitý nebo vypršel. Nechte si prosím poslat nový.",
    uvodni: "Zpět na úvod",
  },
  en: {
    titulek: "Sign in",
    nadpis: "Sign in",
    uvod: "Finish signing in with the button below.",
    jako: (e) => `Sign in as ${e}?`,
    vysvetleni: (e) => `The link from the e-mail signs you in to the account ${e}. If this is not your address, `
      + "do not continue — someone else may have sent you the link to see what you enter in the app.",
    jiny: (j, e) => `Note: this browser is signed in as ${j} right now. The button signs you out of that account `
      + `and in to the account ${e}.`,
    znaky: "The highlighted characters in the address are not from the usual alphabet. Before you continue, check that it really is your address.",
    domena: "The address's domain has characters outside the usual alphabet, so we show it in the form the e-mail really went to (xn--…). Check that it really is your address.",
    tlacitko: "Sign in",
    zpet: "Back to the start without signing in",
    neplatny: "This link no longer works",
    neplatnyText: "The sign-in link has been used or has expired. Please ask for a new one.",
    uvodni: "Back to the start",
  },
  pl: {
    titulek: "Logowanie",
    nadpis: "Logowanie",
    uvod: "Aby dokończyć logowanie, proszę użyć przycisku poniżej.",
    jako: (e) => `Zalogować się jako ${e}?`,
    vysvetleni: (e) => `Link z e-maila loguje na konto ${e}. Jeśli to nie jest Państwa adres, proszę nie kontynuować — `
      + "link mógł wysłać ktoś inny, aby zobaczyć, co zostanie wpisane w aplikacji.",
    jiny: (j, e) => `Uwaga: w tej przeglądarce jest teraz zalogowane konto ${j}. Przycisk wyloguje z tego konta `
      + `i zaloguje na konto ${e}.`,
    znaky: "Wyróżnione znaki w adresie nie pochodzą ze zwykłego alfabetu. Przed przejściem dalej proszę sprawdzić, czy to na pewno Państwa adres.",
    domena: "Domena adresu zawiera znaki spoza zwykłego alfabetu, dlatego pokazujemy ją w zapisie, na który e-mail naprawdę został wysłany (xn--…). Proszę sprawdzić, czy to na pewno Państwa adres.",
    tlacitko: "Zaloguj się",
    zpet: "Powrót na stronę główną bez logowania",
    neplatny: "Link już nie działa",
    neplatnyText: "Link do logowania został już użyty lub wygasł. Nowy link można zamówić na stronie głównej.",
    uvodni: "Powrót na stronę główną",
  },
  de: {
    titulek: "Anmeldung",
    nadpis: "Anmeldung",
    uvod: "Schließen Sie die Anmeldung mit der Schaltfläche unten ab.",
    jako: (e) => `Als ${e} anmelden?`,
    vysvetleni: (e) => `Der Link aus der E-Mail meldet Sie im Konto ${e} an. Wenn das nicht Ihre Adresse ist, fahren `
      + "Sie nicht fort — jemand anderes könnte Ihnen den Link geschickt haben, um zu sehen, was Sie in der App eingeben.",
    jiny: (j, e) => `Achtung: In diesem Browser sind Sie gerade als ${j} angemeldet. Die Schaltfläche meldet Sie von `
      + `diesem Konto ab und im Konto ${e} an.`,
    znaky: "Die hervorgehobenen Zeichen in der Adresse gehören nicht zum üblichen Alphabet. Prüfen Sie bitte, bevor Sie fortfahren, ob es wirklich Ihre Adresse ist.",
    domena: "Die Domain der Adresse enthält Zeichen außerhalb des üblichen Alphabets. Deshalb zeigen wir sie in der Schreibweise, an die die E-Mail tatsächlich ging (xn--…). Prüfen Sie bitte, ob es wirklich Ihre Adresse ist.",
    tlacitko: "Anmelden",
    zpet: "Zurück zur Startseite ohne Anmeldung",
    neplatny: "Dieser Link ist nicht mehr gültig",
    neplatnyText: "Der Anmeldelink wurde bereits verwendet oder ist abgelaufen. Bitte fordern Sie einen neuen an.",
    uvodni: "Zurück zur Startseite",
  },
};

function stranka(jazyk, titulek, obsah, status, hlavicky = {}) {
  const html = `<!doctype html>
<html lang="${jazyk}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>${titulek}</title>
<link rel="stylesheet" href="/styl.css">
<link rel="stylesheet" href="/produkt.css">
</head>
<body>
<main class="obsah">
<section class="karta">
${obsah}
</section>
</main>
</body>
</html>
`;
  return new Response(html, {
    status,
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      // Styles only from this site, the form only back here, never in a
      // frame. same-origin, not no-referrer: with no-referrer the browser
      // sends "Origin: null" on the form's POST and the origin check in
      // functions/api/_middleware.js would refuse our own button.
      "Content-Security-Policy": "default-src 'none'; style-src 'self'; font-src 'self'; img-src 'self'; "
        + "form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
      "Referrer-Policy": "same-origin",
      "Cache-Control": "no-store",
      "X-Robots-Tag": "noindex",
      ...hlavicky,
    },
  });
}

// The e-mailed link only shows this page; the login happens on the
// button's POST. Mail scanners and link previews open links with GET —
// with a GET that logs in, they spent the customer's link before the
// customer clicked it. The token is checked (format) by the caller.
//
// `ucet` = { email, jiny, jazyk }: the page names the account the link
// opens and warns when this browser is signed in to another one (audit
// 12. 12. 2026, A-03). A link slipped to someone — "here is your new link
// to the app" — otherwise signed them quietly in to the sender's account,
// and what they typed next went to the sender. The WHOLE address, escaped:
// a masked one ("ja***@example.cz") the sender matches by choosing an
// address with the same first letters, and it hides nothing — whoever
// holds the token sees the address in the app a click later.
// Without `ucet` the page is the plain one, marked for the middleware.
// An address as the confirmation page shows it (review of #441, round 2):
// escaped, and a character that only looks like another one made visible.
// The local part keeps ASCII and the Czech and Slovak letters as they are
// (jiří.novák@… reads as typed); every other character is highlighted with
// its code point in the title, and a control or format character (U+202E
// turning the text around, a zero-width joiner) is shown AS its code
// point. A domain outside ASCII is shown in punycode (xn--…), the form the
// mail actually went to — "kočka.cz" and a Cyrillic look-alike differ there
// — highlighted, with a sentence saying why (review of #441, round 3). The
// whole address sits in <bdi dir="ltr">: a right-to-left letter in it must
// not reorder the sentence around it.
const BEZNE_MISTNI = /^[\x21-\x7e]$|^[áäčďéěíĺľňóôŕřšťúůýžÁÄČĎÉĚÍĹĽŇÓÔŔŘŠŤÚŮÝŽ]$/u;
const BEZNE_DOMENA = /^[\x21-\x7e]$/;
// The letters of the page's own alphabet are usual to its reader; on a
// Czech or an English page they stay highlighted, as ever.
const BEZNE_NAVIC = { pl: /^[ąćęłńśźżĄĆĘŁŃŚŹŻ]$/u, de: /^[öüßÖÜẞ]$/u };
function viditelnaAdresa(email, jazyk) {
  const adresa = String(email);
  const zavinac = adresa.lastIndexOf("@");
  const mistni = zavinac >= 0 ? adresa.slice(0, zavinac) : adresa;
  let domena = zavinac >= 0 ? adresa.slice(zavinac + 1) : "";
  let punycode = false;
  if (/[^\x00-\x7f]/.test(domena)) {
    try {
      const host = new URL(`http://${domena}/`).hostname;
      if (host && !/[^\x00-\x7f]/.test(host)) {
        domena = host;
        punycode = true;
      }
    } catch {
      // Not a host name at all: highlighted character by character below.
    }
  }
  let zvyrazneno = false;
  const kus = (text, ...bezne) => [...text].map((z) => {
    if (bezne.some((b) => b && b.test(z))) return escapuj(z);
    zvyrazneno = true;
    const kod = `U+${z.codePointAt(0).toString(16).toUpperCase().padStart(4, "0")}`;
    return `<mark title="${kod}">${/[\p{Cc}\p{Cf}\p{Z}]/u.test(z) ? kod : escapuj(z)}</mark>`;
  }).join("");
  const domenaHtml = punycode ? `<mark title="punycode">${escapuj(domena)}</mark>` : kus(domena, BEZNE_DOMENA);
  return { html: `<bdi dir="ltr">${kus(mistni, BEZNE_MISTNI, BEZNE_NAVIC[jazyk])}${zavinac >= 0 ? `@${domenaHtml}` : ""}</bdi>`,
    zvyrazneno, punycode };
}

// Tables a product endpoint never writes — the same set as
// CHRANENE_TABULKY in bezpecnostni_kontrola.py, which CI enforces on the
// product's code (tests/test_audit_sablona_s3.py keeps the two equal).
// Here for the template's own code that must leave them alone at run time:
// "Odstranit ukázková data" (functions/api/ukazka-uctu.js). In this file,
// not in spolecne.js: the template refresh brings ochrana.js to every
// product, spolecne.js stays the product's own.
export const CHRANENE_TABULKY = Object.freeze(["predplatne", "platby", "relace", "prihlasovaci_odkazy", "uzivatele",
  "ai_ucty", "ai_kredity", "ai_pouziti", "upominky"]);

export function potvrzeniPrihlaseni(token, ucet = null) {
  const t = escapuj(token);
  const jazyk = jazykTextu(ucet && ucet.jazyk, TEXTY_POTVRZENI);
  const x = TEXTY_POTVRZENI[jazyk];
  const tlacitko = `<form method="post" action="/api/overeni">
<input type="hidden" name="token" value="${t}">
<button type="submit" class="tlacitko plne">${x.tlacitko}</button>
</form>`;
  if (!ucet || !ucet.email) {
    return stranka("cs", x.titulek, `<h1>${x.nadpis}</h1>\n<p>${x.uvod}</p>\n${tlacitko}`, 200,
      { [ZNACKA_POTVRZENI]: "1" });
  }
  const adresa = viditelnaAdresa(ucet.email, jazyk);
  const jiny = ucet.jiny ? viditelnaAdresa(ucet.jiny, jazyk) : null;
  const e = adresa.html;
  const varovani = jiny ? `\n<p class="zprava chyba" role="alert">${x.jiny(jiny.html, e)}</p>` : "";
  const znaky = (adresa.zvyrazneno || (jiny && jiny.zvyrazneno) ? `\n<p class="zprava chyba">${x.znaky}</p>` : "")
    + (adresa.punycode || (jiny && jiny.punycode) ? `\n<p class="zprava chyba">${x.domena}</p>` : "");
  return stranka(jazyk, x.titulek, `<h1>${x.jako(e)}</h1>\n<p>${x.vysvetleni(e)}</p>${znaky}${varovani}\n${tlacitko}\n`
    + `<p><a href="/">${x.zpet}</a></p>`, 200);
}

// A link that is spent, expired or unknown: said on the GET already, so the
// customer does not press a button that can only fail.
export function neplatnyOdkaz(jazyk) {
  const j = jazykTextu(jazyk, TEXTY_POTVRZENI);
  const x = TEXTY_POTVRZENI[j];
  return stranka(j, x.neplatny, `<h1>${x.neplatny}</h1>\n<p>${x.neplatnyText}</p>\n`
    + `<p><a class="tlacitko" href="/">${x.uvodni}</a></p>`, 410);
}

export async function tokenZPotvrzeni(request) {
  // The confirmation form posts urlencoded; a script may post JSON.
  const typ = (request.headers.get("Content-Type") || "").split(";")[0].trim().toLowerCase();
  try {
    if (typ === "application/json") {
      const telo = await request.json();
      return String((telo && telo.token) || "");
    }
    const formular = await request.formData();
    return String(formular.get("token") || "");
  } catch {
    return "";
  }
}
