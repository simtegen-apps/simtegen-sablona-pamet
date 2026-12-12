// simtegen-odstoupeni — ze šablony, NEUPRAVOVAT V PRODUKTU (stavba ho obnoví).
//
// /api/odstoupeni — the withdrawal function ("tlačítko pro odstoupení od
// smlouvy", § 1830a obč. zák. from 1. 1. 2027; Art. 11a of Directive
// 2011/83/EU as amended by (EU) 2023/2673). A consumer who made a contract
// in the app must be able to withdraw from it in the app, for the whole
// withdrawal period, with a clearly labelled function, a short statement
// and a confirmation step; the trader then acknowledges receipt — with the
// statement's content and the date and time it arrived — on a durable
// medium, without undue delay.
//
//   GET  → the contracts this account can withdraw from now, and the
//          withdrawals it already made (the page shows the acknowledgement)
//   POST → {smlouva, jmeno, jazyk}: the statement, sent by the confirmation
//          button ("Potvrdit odstoupení od smlouvy" in web/simtegen.js)
//
// Which contracts: the paid ones made in this product — an invoice order
// (objednavky, the button "Objednávka zavazující k platbě") and a Google
// Play purchase (play_nakupy, the Play module) — while their 14 days run.
// The free trial is no contract for a price (terms, čl. 4): deleting the
// account ends it. The window is generous by a day (OKNO): the period ends
// with the 14th day after the contract, in the customer's time zone, and a
// function shown a few hours too long costs nothing, one hidden too early
// is a breach. Whether the right still exists (a business customer, a
// service already provided in full — § 1837 a) is the owner's call when
// they read it, as is the proportionate part (§ 1834) — the function
// takes the statement either way; the law asks it to.
//
// Where it goes:
//   - the customer: the acknowledgement by e-mail through the template's
//     mail path (Resend, email_obal.js), in the page's language; the same
//     in the answer, which the page shows at once
//   - the firm: a report row (hlaseni) with a sentence THIS code writes —
//     never the customer's words — mirrored encrypted like any report
//     (schranka_sifra.js). SimteGen's support reads "odstupuji" /
//     "withdraw" in it (schranka.pravni_lhuta) and the owner gets it at
//     high severity with the deadline, whatever the triage says. And a copy
//     of the acknowledgement to the firm's contact address, like an order:
//     the second road, should GitHub be down when it arrives.
//
// What is stored (migration 0980): account, contract, time received, time
// acknowledged. The name the statement carries (the law lets the consumer
// give it) goes into the two e-mails only — not into this database, the
// report or any log.

import { json, ted } from "../../spolecne.js";
import { htmlEmailu, PRILOHA_LOGA } from "../../email_obal.js";
import { zrcadliHlaseni } from "../../schranka_sifra.js";

export const LHUTA_DNI = 14;
const OKNO = (LHUTA_DNI + 1) * 86400;
const UKAZKOVY_UCET = "@ukazka.invalid";
export const MAX_JMENO = 120;
const SMLOUVA = /^(objednavka|play):([1-9][0-9]{0,9})$/;

function jazykZ(hodnota) {
  return hodnota === "en" ? "en" : hodnota === "cs" ? "cs" : null;
}

// Day and time in Prague: the firm's time, and the one the terms speak in.
export function kdy(unix, jazyk) {
  const text = new Intl.DateTimeFormat(jazyk === "en" ? "en-GB" : "cs-CZ", {
    timeZone: "Europe/Prague", day: "numeric", month: "numeric", year: "numeric",
    hour: "2-digit", minute: "2-digit",
  }).format(new Date(unix * 1000));
  return jazyk === "en" ? `${text} (Prague time)` : `${text} (pražského času)`;
}

function den(unix, jazyk) {
  return new Intl.DateTimeFormat(jazyk === "en" ? "en-GB" : "cs-CZ", {
    timeZone: "Europe/Prague", day: "numeric", month: "numeric", year: "numeric",
  }).format(new Date(unix * 1000));
}

// What the contract is called in the statement and the e-mails — built
// from our own numbers and dates, never from anything the customer typed.
export function popisSmlouvy(s, jazyk) {
  if (s.druh === "play") {
    return jazyk === "en"
      ? `subscription bought through Google Play on ${den(s.uzavreno, "en")}`
      : `předplatné koupené přes Google Play dne ${den(s.uzavreno, "cs")}`;
  }
  return jazyk === "en"
    ? `subscription ordered by invoice, order no. ${s.cislo} of ${den(s.uzavreno, "en")}`
    : `předplatné objednané na fakturu, objednávka č. ${s.cislo} ze dne ${den(s.uzavreno, "cs")}`;
}

// Every paid contract of this account made within the window, newest last.
async function smlouvyUctu(env, uzivatelId, nyni) {
  const vysledek = [];
  const objednavky = await env.DB.prepare(
    "SELECT id, vytvoreno FROM objednavky WHERE uzivatel_id = ? AND vytvoreno > ? " +
    "AND stav != 'zrusena' ORDER BY id"
  ).bind(uzivatelId, nyni - OKNO).all();
  for (const o of objednavky.results || []) {
    vysledek.push({ smlouva: `objednavka:${o.id}`, druh: "objednavka", cislo: o.id, uzavreno: o.vytvoreno });
  }
  try {
    const play = await env.DB.prepare(
      "SELECT id, zapsano FROM play_nakupy WHERE uzivatel_id = ? AND zapsano > ? ORDER BY id"
    ).bind(uzivatelId, nyni - OKNO).all();
    for (const n of play.results || []) {
      vysledek.push({ smlouva: `play:${n.id}`, druh: "play", cislo: n.id, uzavreno: n.zapsano });
    }
  } catch {
    // A product without the Play module has no such table.
  }
  return vysledek;
}

async function odstoupeniUctu(env, uzivatelId) {
  const radky = await env.DB.prepare(
    "SELECT id, smlouva, prijato, potvrzeno FROM odstoupeni WHERE uzivatel_id = ? ORDER BY id DESC LIMIT 20"
  ).bind(uzivatelId).all();
  return radky.results || [];
}

// The contract a withdrawal row names, described again from our own rows
// (the order or purchase may be gone — then only the kind and number).
async function smlouvaZRadku(env, uzivatelId, klic) {
  const m = SMLOUVA.exec(String(klic || ""));
  if (!m) return null;
  const druh = m[1];
  const cislo = Number(m[2]);
  let uzavreno = null;
  try {
    const radek = druh === "play"
      ? await env.DB.prepare("SELECT zapsano AS t FROM play_nakupy WHERE id = ? AND uzivatel_id = ?")
        .bind(cislo, uzivatelId).first()
      : await env.DB.prepare("SELECT vytvoreno AS t FROM objednavky WHERE id = ? AND uzivatel_id = ?")
        .bind(cislo, uzivatelId).first();
    uzavreno = radek ? radek.t : null;
  } catch {
    uzavreno = null;
  }
  return { smlouva: klic, druh, cislo, uzavreno };
}

function verejne(s, jazyk) {
  return {
    smlouva: s.smlouva, druh: s.druh, cislo: s.cislo, uzavreno: s.uzavreno,
    lhuta_do: s.uzavreno ? s.uzavreno + LHUTA_DNI * 86400 : null,
    popis: s.uzavreno ? popisSmlouvy(s, jazyk) : null,
  };
}

function ukazkovy(uzivatel) {
  return String(uzivatel.email || "").endsWith(UKAZKOVY_UCET);
}

export async function onRequestGet(context) {
  const { env, data, request } = context;
  const uzivatel = data.uzivatel;
  if (!uzivatel) return json({ chyba: "Nejste přihlášeni.", kod: "neprihlasen" }, 401);
  const jazyk = jazykZ(new URL(request.url).searchParams.get("jazyk")) || "cs";
  if (ukazkovy(uzivatel)) return json({ smlouvy: [], odstoupeni: [] });
  const nyni = ted();
  const hotova = await odstoupeniUctu(env, uzivatel.id);
  const uz = new Set(hotova.map((o) => o.smlouva));
  const smlouvy = (await smlouvyUctu(env, uzivatel.id, nyni)).filter((s) => !uz.has(s.smlouva));
  const odstoupeni = [];
  for (const o of hotova) {
    const s = await smlouvaZRadku(env, uzivatel.id, o.smlouva);
    odstoupeni.push({ id: o.id, prijato: o.prijato, potvrzeno: Boolean(o.potvrzeno), ...verejne(s, jazyk) });
  }
  return json({ smlouvy: smlouvy.map((s) => verejne(s, jazyk)), odstoupeni, email: uzivatel.email });
}

// The name as the statement carries it: one line, no control characters,
// at most MAX_JMENO. "" when none was given.
export function cistyJmeno(hodnota) {
  return String(hodnota || "").replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029]/g, " ")
    .replace(/\s+/g, " ").trim().slice(0, MAX_JMENO);
}

export async function onRequestPost(context) {
  const { env, data, request } = context;
  const uzivatel = data.uzivatel;
  if (!uzivatel) return json({ chyba: "Nejste přihlášeni.", kod: "neprihlasen" }, 401);
  let telo;
  try {
    telo = await request.json();
  } catch {
    return json({ chyba: "Neplatný požadavek.", kod: "format" }, 400);
  }
  const jazyk = jazykZ(telo && telo.jazyk) || await jazykUctu(env, uzivatel.id) || "cs";
  if (ukazkovy(uzivatel)) {
    return json({ chyba: "V ukázce se od ničeho neodstupuje.", kod: "odstoupeni_ukazka" }, 409);
  }
  const klic = String((telo && telo.smlouva) || "");
  if (!SMLOUVA.test(klic)) return json({ chyba: "Neznámá smlouva.", kod: "odstoupeni_smlouva" }, 422);
  const jmeno = cistyJmeno(telo && telo.jmeno);

  // Pressed before: the same acknowledgement again — and, if its e-mail
  // did not leave then, one more try to send it. Never a second report.
  const drive = await env.DB.prepare(
    "SELECT id, smlouva, prijato, potvrzeno FROM odstoupeni WHERE uzivatel_id = ? AND smlouva = ?"
  ).bind(uzivatel.id, klic).first();
  if (drive) {
    let potvrzeno = Boolean(drive.potvrzeno);
    const s = await smlouvaZRadku(env, uzivatel.id, klic);
    if (!potvrzeno && s.uzavreno) {
      potvrzeno = await posliPotvrzeni(env, uzivatel.email, { id: drive.id, prijato: drive.prijato, jmeno, s, jazyk },
        context.data, false);
      if (potvrzeno) {
        await env.DB.prepare("UPDATE odstoupeni SET potvrzeno = ? WHERE id = ? AND uzivatel_id = ?")
          .bind(ted(), drive.id, uzivatel.id).run();
      }
    }
    return json({ id: drive.id, prijato: drive.prijato, potvrzeno, uz: true, email: uzivatel.email,
      ...verejne(s, jazyk) });
  }

  const nyni = ted();
  const s = (await smlouvyUctu(env, uzivatel.id, nyni)).find((x) => x.smlouva === klic);
  if (!s) {
    return json({
      chyba: "Od téhle smlouvy už tady odstoupit nejde — lhůta 14 dnů uplynula, nebo smlouva není vaše. "
        + "Napište nám prosím, posoudíme to.",
      kod: "odstoupeni_lhuta",
    }, 409);
  }

  // Claim first: of two presses at once only one writes the row.
  const zapis = await env.DB.prepare(
    "INSERT OR IGNORE INTO odstoupeni (uzivatel_id, smlouva, prijato) VALUES (?, ?, ?)"
  ).bind(uzivatel.id, klic, nyni).run();
  const radek = await env.DB.prepare(
    "SELECT id, prijato, potvrzeno FROM odstoupeni WHERE uzivatel_id = ? AND smlouva = ?"
  ).bind(uzivatel.id, klic).first();
  if (!zapis.meta || zapis.meta.changes !== 1) {
    return json({ id: radek.id, prijato: radek.prijato, potvrzeno: Boolean(radek.potvrzeno), uz: true,
      email: uzivatel.email, ...verejne(s, jazyk) });
  }

  const o = { id: radek.id, prijato: radek.prijato, jmeno, s, jazyk };
  const potvrzeno = await posliPotvrzeni(env, uzivatel.email, o, context.data, true);

  // The firm's report: the code's sentence, in the customer's language
  // (the triage answers in it), without the name.
  const text = textHlaseni(o, potvrzeno);
  const hlaseni = await env.DB.prepare(
    "INSERT INTO hlaseni (uzivatel_id, text) VALUES (?, ?) RETURNING id"
  ).bind(uzivatel.id, text).first();
  const cislo = await zrcadliHlaseni(env, `Hlášení #${hlaseni.id}`, {
    zdroj: "ucet", id: hlaseni.id, text, kontext: { obrazovka: "odstoupeni" },
  });
  if (cislo) {
    await env.DB.prepare("UPDATE hlaseni SET issue_cislo = ? WHERE id = ? AND uzivatel_id = ?")
      .bind(cislo, hlaseni.id, uzivatel.id).run();
  }
  await env.DB.prepare("UPDATE odstoupeni SET potvrzeno = ?, hlaseni_id = ? WHERE id = ? AND uzivatel_id = ?")
    .bind(potvrzeno ? ted() : null, hlaseni.id, radek.id, uzivatel.id).run();
  return json({ id: radek.id, prijato: radek.prijato, potvrzeno, email: uzivatel.email, ...verejne(s, jazyk) });
}

async function jazykUctu(env, uzivatelId) {
  try {
    const r = await env.DB.prepare("SELECT jazyk FROM uzivatele WHERE id = ?").bind(uzivatelId).first();
    return jazykZ(r && r.jazyk);
  } catch {
    return null; // before migration 0950
  }
}

export function textHlaseni(o, potvrzeno) {
  const popis = popisSmlouvy(o.s, o.jazyk);
  if (o.jazyk === "en") {
    return `I withdraw from the contract: ${popis}. Sent with the "Withdraw from contract here" button `
      + `in the app; received ${kdy(o.prijato, "en")}, withdrawal no. ${o.id}. `
      + (potvrzeno ? "The acknowledgement went out by e-mail."
        : "The acknowledgement e-mail could NOT be sent — confirm receipt by hand.");
  }
  return `Odstupuji od smlouvy: ${popis}. Odesláno tlačítkem „Odstoupit od smlouvy“ v aplikaci; `
    + `přijato ${kdy(o.prijato, "cs")}, odstoupení č. ${o.id}. `
    + (potvrzeno ? "Potvrzení odešlo e-mailem."
      : "Potvrzení e-mailem se NEPODAŘILO odeslat — přijetí potvrď ručně.");
}

// The acknowledgement: the statement as it arrived (contract, name, the
// account and the address the confirmation goes to), when it arrived, and
// what follows — the terms' čl. 4 in short. The text part is the record;
// the HTML part is built from it (email_obal.js).
export function textPotvrzeni(o, email, produkt) {
  const popis = popisSmlouvy(o.s, o.jazyk);
  const play = o.s.druh === "play";
  if (o.jazyk === "en") {
    return {
      subject: `${produkt ? `${produkt}: ` : ""}withdrawal from the contract received`,
      text: "Hello,\n\nwe have received your withdrawal from the contract. This e-mail confirms it.\n\n"
        + "Your withdrawal statement:\n"
        + `I hereby give notice that I withdraw from the contract: ${popis}.\n`
        + `Name: ${o.jmeno || "(not given)"}\n`
        + `Account e-mail: ${email}\n`
        + `Confirmation sent to: ${email}\n\n`
        + `Sent and received: ${kdy(o.prijato, "en")}, withdrawal no. ${o.id}.\n\n`
        + "What happens next: we refund the payments received for this contract within 14 days of the "
        + (play ? "withdrawal, through Google Play" : "withdrawal, the same way you paid")
        + ", as set out in Article 4 of the terms. Should anything need clarifying, we will write to you "
        + "at this address.\n",
    };
  }
  return {
    subject: `${produkt ? `${produkt}: ` : ""}přijali jsme odstoupení od smlouvy`,
    text: "Dobrý den,\n\npřijali jsme vaše odstoupení od smlouvy. Tímto e-mailem jeho přijetí potvrzujeme.\n\n"
      + "Vaše prohlášení o odstoupení:\n"
      + `Oznamuji, že tímto odstupuji od smlouvy: ${popis}.\n`
      + `Jméno: ${o.jmeno || "(neuvedeno)"}\n`
      + `E-mail účtu: ${email}\n`
      + `Potvrzení zaslat na: ${email}\n\n`
      + `Odesláno a přijato: ${kdy(o.prijato, "cs")}, odstoupení č. ${o.id}.\n\n`
      + "Co bude dál: peníze přijaté za tuto smlouvu vám vrátíme do 14 dnů ode dne odstoupení, "
      + (play ? "a to přes Google Play" : "stejným způsobem, jakým jste platili")
      + ", podle čl. 4 obchodních podmínek. Kdyby bylo potřeba něco upřesnit, ozveme se vám na tuto adresu.\n",
  };
}

// The customer's acknowledgement and, with the first one, the firm's copy.
// True when Resend accepted the customer's. Without Resend (a preview) none
// leaves and the page says so — the statement itself is stored.
async function posliPotvrzeni(env, email, o, data, sKopii) {
  if (!env.RESEND_API_KEY || !env.EMAIL_ODESILATEL) return false;
  const zakaznik = textPotvrzeni(o, email, data.produkt);
  const zpravy = [{ to: [email], ...zakaznik, jazyk: o.jazyk }];
  if (sKopii) {
    const kopie = textPotvrzeni({ ...o, jazyk: "cs" }, email, data.produkt);
    zpravy.push({
      to: [env.KONTAKT_EMAIL || env.EMAIL_ODESILATEL],
      subject: `Odstoupení od smlouvy č. ${o.id} — ${o.s.druh === "play" ? "Google Play" : `objednávka č. ${o.s.cislo}`}`,
      text: "Zákazník odstoupil od smlouvy tlačítkem v aplikaci. Kopie potvrzení, které dostal "
        + `(${o.jazyk === "en" ? "anglicky" : "česky"}):\n\n${kopie.text}\n`
        + "Postup vrácení peněz: docs/Google_Play_Kroky.md, oddíl F.\n",
      jazyk: "cs",
    });
  }
  let ok = false;
  for (const [i, zprava] of zpravy.entries()) {
    try {
      const html = htmlEmailu({ predmet: zprava.subject, text: zprava.text, jazyk: zprava.jazyk,
        produkt: data.produkt, barva: data.barva });
      const odpoved = await fetch("https://api.resend.com/emails", {
        method: "POST",
        headers: { Authorization: `Bearer ${env.RESEND_API_KEY}`, "Content-Type": "application/json" },
        body: JSON.stringify({ from: env.EMAIL_ODESILATEL, to: zprava.to, subject: zprava.subject,
          text: zprava.text, html, attachments: [PRILOHA_LOGA] }),
      });
      if (i === 0) ok = odpoved.ok;
    } catch {
      // The customer's failed: the page says so, the report tells the owner.
    }
  }
  return ok;
}
