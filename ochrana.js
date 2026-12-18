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

import { htmlEmailu, PRIHLASIT, PRILOHA_LOGA } from "./email_obal.js";

const KODOVAC = new TextEncoder();

// ── The customer's language (batch B, 14. 11. 2026) ──────────────────
// The languages the template speaks; a product says which of them it does
// in <meta name="simtegen-jazyky"> (no meta = Czech only). The choice is
// the page's (web/simtegen.js vyberJazyk): the language asked for, then the
// browser's in order (Slovak reads Czech), then English if the product has
// it — so the login mail matches the screen the customer is looking at.
export const JAZYKY_SABLONY = ["cs", "en"];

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
// stavitel._EMAIL_JAZYK); English for a customer reading the app in English.
// The HTML part is the same text in the product's dress, the link as a
// button (email_obal.js); `barva` is the product's colour the template
// middleware read from web/produkt.css — absent (an older product's call
// with three arguments) the square is ink, nothing else changes.
export function prihlasovaciEmail(produkt, odkaz, jazyk, barva) {
  const en = jazyk === "en";
  const zprava = en
    ? {
      subject: produkt ? `${produkt}: your sign-in link` : "Your sign-in link",
      text: "Hello,\n\nto sign in" + (produkt ? ` to ${produkt}` : "")
        + ", open this link (valid for 1 hour):\n"
        + `${odkaz}\n\nIf you did not ask to sign in, ignore this e-mail.\n`,
    }
    : {
      subject: produkt ? `${produkt}: přihlašovací odkaz` : "Váš přihlašovací odkaz",
      text: "Dobrý den,\n\npro přihlášení" + (produkt ? ` do služby ${produkt}` : "")
        + " otevřete tento odkaz (platí 1 hodinu):\n"
        + `${odkaz}\n\nPokud jste o přihlášení nežádali, e-mail ignorujte.\n`,
    };
  zprava.html = htmlEmailu({
    predmet: zprava.subject, text: zprava.text, produkt, barva, jazyk: en ? "en" : "cs",
    tlacitko: { odkaz, popisek: PRIHLASIT[en ? "en" : "cs"] },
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

// The deleted account's mailbox as a digest (migration 0970,
// zkusebni_po_smazani): a new account under the same mailbox continues the
// old trial instead of starting a new one. Folded like the login limits
// (adresaProPocitani), so "jan+2@" is the same mailbox; the address itself
// is never kept after the deletion.
export async function otiskSchranky(email) {
  return sha256(`zkusebni|${adresaProPocitani(email)}`);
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
function viditelnaAdresa(email) {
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
  const kus = (text, bezne) => [...text].map((z) => {
    if (bezne.test(z)) return escapuj(z);
    zvyrazneno = true;
    const kod = `U+${z.codePointAt(0).toString(16).toUpperCase().padStart(4, "0")}`;
    return `<mark title="${kod}">${/[\p{Cc}\p{Cf}\p{Z}]/u.test(z) ? kod : escapuj(z)}</mark>`;
  }).join("");
  const domenaHtml = punycode ? `<mark title="punycode">${escapuj(domena)}</mark>` : kus(domena, BEZNE_DOMENA);
  return { html: `<bdi dir="ltr">${kus(mistni, BEZNE_MISTNI)}${zavinac >= 0 ? `@${domenaHtml}` : ""}</bdi>`,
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
  const jazyk = ucet && ucet.jazyk === "en" ? "en" : "cs";
  const x = TEXTY_POTVRZENI[jazyk];
  const tlacitko = `<form method="post" action="/api/overeni">
<input type="hidden" name="token" value="${t}">
<button type="submit" class="tlacitko plne">${x.tlacitko}</button>
</form>`;
  if (!ucet || !ucet.email) {
    return stranka("cs", x.titulek, `<h1>${x.nadpis}</h1>\n<p>${x.uvod}</p>\n${tlacitko}`, 200,
      { [ZNACKA_POTVRZENI]: "1" });
  }
  const adresa = viditelnaAdresa(ucet.email);
  const jiny = ucet.jiny ? viditelnaAdresa(ucet.jiny) : null;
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
  const j = jazyk === "en" ? "en" : "cs";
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
