import "../../zamek.js";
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
//     the second road, should GitHub be down when it arrives. Should the
//     endpoint fall before that (its database, the isolate), a later press
//     for the same contract makes up what is missing (dolozFirme): the
//     firm's 14 days to refund run from the statement, not from the report.
//
// What is stored (migration 0980): account, contract, time received, time
// acknowledged. The name the statement carries (the law lets the consumer
// give it) goes into the two e-mails only — not into this database, the
// report or any log.

import { json, ted } from "../../spolecne.js";
import { htmlEmailu, jazykTextu, PRILOHA_LOGA } from "../../email_obal.js";
import { zrcadliHlaseni } from "../../schranka_sifra.js";

export const LHUTA_DNI = 14;
const OKNO = (LHUTA_DNI + 1) * 86400;
const UKAZKOVY_UCET = "@ukazka.invalid";
export const MAX_JMENO = 120;
const SMLOUVA = /^(objednavka|play):([1-9][0-9]{0,9})$/;

// The statement and its acknowledgement exist in Czech and English; a
// customer reading the app in another language gets the English ones, like
// the terms they refer to. null = nobody said.
function jazykZ(hodnota) {
  return hodnota === "cs" ? "cs" : jazykTextu(hodnota, {}) === "en" ? "en" : null;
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
// Without a date (the order or purchase is gone by a later press) by its
// number in our records.
export function popisSmlouvy(s, jazyk) {
  if (!s.uzavreno) {
    const play = s.druh === "play";
    return jazyk === "en"
      ? `subscription ${play ? "bought through Google Play, purchase" : "ordered by invoice, order"} no. ${s.cislo}`
      : `předplatné ${play ? "koupené přes Google Play, nákup" : "objednané na fakturu, objednávka"} č. ${s.cislo}`;
  }
  if (s.druh === "play") {
    return jazyk === "en"
      ? `subscription bought through Google Play on ${den(s.uzavreno, "en")}`
      : `předplatné koupené přes Google Play dne ${den(s.uzavreno, "cs")}`;
  }
  return jazyk === "en"
    ? `subscription ordered by invoice, order no. ${s.cislo} of ${den(s.uzavreno, "en")}`
    : `předplatné objednané na fakturu, objednávka č. ${s.cislo} ze dne ${den(s.uzavreno, "cs")}`;
}

// The invoice orders' table: "objednavky" in the template. A product built
// before the template had one keeps them in "objednavky_predplatneho" and
// may use "objednavky" for something else entirely (Pneusklad: the tyre
// bookings, with uzivatel_id, stav and vytvoreno of their own) — read as
// orders, every booking was offered as a contract to withdraw from. So the
// unambiguous name first, and "objednavky" only with the shape of an order
// (mesice, souhlas_zahajeni: a bookings table without them fails the query);
// neither (a product selling only through Play) = no invoice contracts.
// Each is its own literal query: the security check wants SQL as written
// text, a table name never put together at run time.
async function objednavkyUctu(env, uzivatelId, od) {
  try {
    return await env.DB.prepare(
      "SELECT id, vytvoreno, souhlas_zahajeni FROM objednavky_predplatneho WHERE uzivatel_id = ? "
      + "AND vytvoreno > ? AND stav != 'zrusena' ORDER BY id"
    ).bind(uzivatelId, od).all();
  } catch {
    try {
      return await env.DB.prepare(
        "SELECT id, vytvoreno, souhlas_zahajeni, mesice FROM objednavky WHERE uzivatel_id = ? AND vytvoreno > ? "
        + "AND stav != 'zrusena' ORDER BY id"
      ).bind(uzivatelId, od).all();
    } catch {
      return { results: [] };
    }
  }
}

async function objednavkaUctu(env, cislo, uzivatelId) {
  try {
    return await env.DB.prepare(
      "SELECT vytvoreno AS t, souhlas_zahajeni AS z FROM objednavky_predplatneho WHERE id = ? AND uzivatel_id = ?"
    ).bind(cislo, uzivatelId).first();
  } catch {
    return await env.DB.prepare(
      "SELECT vytvoreno AS t, souhlas_zahajeni AS z, mesice FROM objednavky WHERE id = ? AND uzivatel_id = ?"
    ).bind(cislo, uzivatelId).first();
  }
}

// Every paid contract of this account made within the window, newest last.
async function smlouvyUctu(env, uzivatelId, nyni) {
  const vysledek = [];
  const objednavky = await objednavkyUctu(env, uzivatelId, nyni - OKNO);
  for (const o of objednavky.results || []) {
    vysledek.push({ smlouva: `objednavka:${o.id}`, druh: "objednavka", cislo: o.id, uzavreno: o.vytvoreno,
      zahajeni: Boolean(o.souhlas_zahajeni) });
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
  let zahajeni = false;
  try {
    const radek = druh === "play"
      ? await env.DB.prepare("SELECT zapsano AS t FROM play_nakupy WHERE id = ? AND uzivatel_id = ?")
        .bind(cislo, uzivatelId).first()
      : await objednavkaUctu(env, cislo, uzivatelId);
    uzavreno = radek ? radek.t : null;
    zahajeni = Boolean(radek && radek.z);
  } catch {
    uzavreno = null;
  }
  return { smlouva: klic, druh, cislo, uzavreno, zahajeni };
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
  // did not leave then, one more try to send it; and the firm's report, if
  // the first press never got to it. Never a second report.
  const drive = await env.DB.prepare(
    "SELECT id, smlouva, prijato, potvrzeno, hlaseni_id FROM odstoupeni WHERE uzivatel_id = ? AND smlouva = ?"
  ).bind(uzivatel.id, klic).first();
  if (drive) {
    let potvrzeno = Boolean(drive.potvrzeno);
    const s = await smlouvaZRadku(env, uzivatel.id, klic);
    const o = { id: drive.id, prijato: drive.prijato, jmeno, s, jazyk };
    if (!potvrzeno && s.uzavreno) potvrzeno = await posliPotvrzeni(env, uzivatel.email, o, context.data);
    if (!drive.hlaseni_id) {
      await dolozFirme(env, uzivatel, o, potvrzeno, context.data);
    } else {
      await dozrcadli(env, uzivatel.id, drive.hlaseni_id);
      if (potvrzeno && !drive.potvrzeno) {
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
  const potvrzeno = await posliPotvrzeni(env, uzivatel.email, o, context.data);
  await dolozFirme(env, uzivatel, o, potvrzeno, context.data);
  return json({ id: radek.id, prijato: radek.prijato, potvrzeno, email: uzivatel.email, ...verejne(s, jazyk) });
}

// The firm's two roads: the report (the code's sentence, in the customer's
// language — the triage answers in it — without the name) and the copy of
// the acknowledgement by e-mail.
//
// The report and its number on the withdrawal are written together (a D1
// batch is one transaction), and only while the withdrawal has none: a fall
// anywhere before it leaves hlaseni_id empty and the next press does it all,
// one after it finds the number and never writes a second report. Of two
// presses at once only the one whose UPDATE took the row goes on to GitHub
// and to the copy. The time of the acknowledgement goes in the same batch,
// so a withdrawal shown as confirmed always has its report.
async function dolozFirme(env, uzivatel, o, potvrzeno, data) {
  const text = textHlaseni(o, potvrzeno);
  const zapis = await env.DB.batch([
    env.DB.prepare(
      "INSERT INTO hlaseni (uzivatel_id, text) SELECT uzivatel_id, ? FROM odstoupeni "
      + "WHERE id = ? AND uzivatel_id = ? AND hlaseni_id IS NULL"
    ).bind(text, o.id, uzivatel.id),
    env.DB.prepare(
      "UPDATE odstoupeni SET potvrzeno = COALESCE(potvrzeno, ?), "
      + "hlaseni_id = (SELECT MAX(id) FROM hlaseni WHERE uzivatel_id = ? AND text = ?) "
      + "WHERE id = ? AND uzivatel_id = ? AND hlaseni_id IS NULL"
    ).bind(potvrzeno ? ted() : null, uzivatel.id, text, o.id, uzivatel.id),
  ]);
  if (!zapis[1].meta || zapis[1].meta.changes !== 1) return;
  const radek = await env.DB.prepare("SELECT hlaseni_id FROM odstoupeni WHERE id = ? AND uzivatel_id = ?")
    .bind(o.id, uzivatel.id).first();
  await zrcadli(env, uzivatel.id, radek.hlaseni_id, text);
  await posliKopii(env, uzivatel.email, o, data);
}

async function zrcadli(env, uzivatelId, id, text) {
  const cislo = await zrcadliHlaseni(env, `Hlášení #${id}`, {
    zdroj: "ucet", id, text, kontext: { obrazovka: "odstoupeni" },
  });
  if (cislo) {
    await env.DB.prepare("UPDATE hlaseni SET issue_cislo = ? WHERE id = ? AND uzivatel_id = ?")
      .bind(cislo, id, uzivatelId).run();
  }
}

// The report is stored but never reached GitHub (down then, or the endpoint
// ended in between): one more try. Not for a report just written — another
// press may be sending it at this moment, and SimteGen reads two issues as
// two reports.
const ZRCADLENI_S = 120;

async function dozrcadli(env, uzivatelId, id) {
  const h = await env.DB.prepare(
    "SELECT text FROM hlaseni WHERE id = ? AND uzivatel_id = ? AND issue_cislo IS NULL AND vytvoreno < ?"
  ).bind(id, uzivatelId, ted() - ZRCADLENI_S).first();
  if (h) await zrcadli(env, uzivatelId, id, h.text);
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
//
// The proportionate part (§ 1834 obč. zák.) only where the terms allow it:
// an invoice order whose customer asked, ticking the box, for the service
// to start within the 14 days (objednavky.souhlas_zahajeni). The lawyer
// (13. 12. 2026): "the money received" alone promised more than čl. 4
// keeps. Never for Google Play: the terms promise the whole amount back
// there, and the sentence would take part of it away.
export const POMERNA_CAST = {
  cs: "Pokud služba na vaši výslovnou žádost začala už během 14denní lhůty, odečteme poměrnou část za dosud "
    + "poskytnutou službu podle čl. 4 obchodních podmínek.",
  en: "If the service started during the 14-day period at your express request, we will deduct a proportionate "
    + "amount for the service provided so far, under Article 4 of the terms.",
};

function pomernaCast(s, jazyk) {
  return s.druh === "objednavka" && s.zahajeni ? ` ${POMERNA_CAST[jazyk === "en" ? "en" : "cs"]}` : "";
}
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
        + `, as set out in Article 4 of the terms.${pomernaCast(o.s, "en")} Should anything need clarifying, `
        + "we will write to you at this address.\n",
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
      + `, podle čl. 4 obchodních podmínek.${pomernaCast(o.s, "cs")} Kdyby bylo potřeba něco upřesnit, `
      + "ozveme se vám na tuto adresu.\n",
  };
}

// The customer's acknowledgement. True when Resend accepted it. Without
// Resend (a preview) none leaves and the page says so — the statement itself
// is stored.
async function posliPotvrzeni(env, email, o, data) {
  return posliEmail(env, data, { to: [email], ...textPotvrzeni(o, email, data.produkt), jazyk: o.jazyk });
}

// The firm's copy, with the report (dolozFirme) — once per withdrawal.
async function posliKopii(env, email, o, data) {
  const kopie = textPotvrzeni({ ...o, jazyk: "cs" }, email, data.produkt);
  await posliEmail(env, data, {
    to: [env.KONTAKT_EMAIL || env.EMAIL_ODESILATEL],
    subject: `Odstoupení od smlouvy č. ${o.id} — ${o.s.druh === "play" ? "Google Play" : `objednávka č. ${o.s.cislo}`}`,
    text: "Zákazník odstoupil od smlouvy tlačítkem v aplikaci. Kopie potvrzení, které dostal "
      + `(${o.jazyk === "en" ? "anglicky" : "česky"}):\n\n${kopie.text}\n`
      + "Postup vrácení peněz: docs/Google_Play_Kroky.md, oddíl F.\n",
    jazyk: "cs",
  });
}

async function posliEmail(env, data, zprava) {
  if (!env.RESEND_API_KEY || !env.EMAIL_ODESILATEL) return false;
  try {
    const html = htmlEmailu({ predmet: zprava.subject, text: zprava.text, jazyk: zprava.jazyk,
      produkt: data.produkt, barva: data.barva });
    const odpoved = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: { Authorization: `Bearer ${env.RESEND_API_KEY}`, "Content-Type": "application/json" },
      body: JSON.stringify({ from: env.EMAIL_ODESILATEL, to: zprava.to, subject: zprava.subject,
        text: zprava.text, html, attachments: [PRILOHA_LOGA] }),
    });
    return odpoved.ok;
  } catch {
    // The customer's failed: the page says so, the report tells the owner.
    return false;
  }
}
