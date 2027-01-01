import "../../zamek.js";
// /api/ukazka-uctu — sample data in the customer's OWN account, on request,
// removable with one tap. Template infrastructure (NEUPRAVOVAT V PRODUKTU).
//
// An empty app on the first login scares people off: there is nothing to
// look at, so nothing shows what the product is for. The product's empty
// state offers a button (data-ukazkova-data); web/simtegen.js drives it:
//
//   POST {akce: "nahrat"}    → the steps of /ukazka.json (the product's
//                              play/ukazka.json, the same invented data the
//                              store screenshots and the demo account use),
//                              after a snapshot of every table's last rowid
//   (the page replays the steps through the product's own API — so the
//    rows are exactly what the product itself would write)
//   POST {akce: "hotovo"}    → the snapshot after; the rows of THIS account
//                              between the two are the sample data, and
//                              each one is written down: its rowid and a
//                              digest of its content
//   POST {akce: "odstranit"} → deletes exactly those rows, each only while
//                              it still is what was loaded; then the record
//
// Why not a flag on every row: the data shape is the product's, and a
// column in every product table would be a change in every product. Why
// not the rowid range alone (as until 12. 12. 2026): a table without
// AUTOINCREMENT gives a deleted top rowid to the next row — the customer
// deleted two sample rows, typed a real one, and "Odstranit ukázková data"
// deleted the real one with the sample (audit A-04). A rowid names a row
// only together with what the row holds. So removal compares the digest:
// a row that changed since the load — the customer's own row that took a
// sample row's rowid, or a sample row they edited into their own — stays,
// and the page says that some rows were kept. Keeping a sample row costs a
// tap to delete it; deleting a real one cannot be undone. For the same
// reason a sample row stays while any row outside the sample points to it
// (a foreign key): deleting it would cascade into the customer's own row
// (ON DELETE CASCADE — in Kusovník a wall the customer added under a
// sample order) or set it to null.
//
// The record lives in ukazkova_data.po (JSON), the column that held the
// range: no migration, nothing new in the manifest or the policy. A record
// written before this version holds only the range; for it removal trusts
// the range only in tables with AUTOINCREMENT (rowids never come back) and
// keeps every row elsewhere. Everything is filtered by uzivatel_id, so
// another customer's rows are never touched. The rows carry the account's
// uzivatel_id like anything else, so export and account deletion include
// them by construction.
//
// The replay may only CREATE through the product's API: steps aimed at the
// template's endpoints (reports, orders, payments, the account itself) are
// dropped — sample data must never mail anyone, open an issue or touch money.

import { json } from "../../spolecne.js";
import { CHRANENE_TABULKY } from "../../ochrana.js";

// The template's own tables are never sample data, whatever the replay
// touched. First every table a product endpoint may not write
// (ochrana.CHRANENE_TABULKY, the list CI guards): logins, payments and the
// AI module's switch, credits and use — a load and a removal must not reset
// the AI credits the account used up (review of #441, round 2). Then the
// template's others with uzivatel_id: a payment verified on page load
// during the replay, the trial, a report, an order or a withdrawal must
// not be "removed with the sample". tests/test_audit_sablona_s3.py checks
// that every template and module table with uzivatel_id is here.
export const SABLONOVE_TABULKY = new Set([...CHRANENE_TABULKY,
  "play_nakupy", "zkusebni_doba", "ukazkova_data", "hlaseni", "objednavky", "odstoupeni"]);
const SABLONOVA_API = /^\/api\/(?:hlaseni|nahlasit|objednavka|play|ucet|prihlaseni|overeni|odhlaseni|ukazka|ukazka-uctu|ukazkova-data|navsteva|ja)(?:[/?]|$)/;
const DEMO = "@ukazka.invalid";

// Names that go into SQL as "${…}" identifiers: plain ones only. A table
// or column named otherwise is never read here — never sample data, and a
// sample row such a table points to is held.
const JMENO = /^[A-Za-z_][A-Za-z0-9_]*$/;
// SQLite compares table and column names without regard to letter case
// ("REFERENCES Zakazky(ID)" points to zakazky.id), so every comparison
// here does too.
const male = (s) => String(s).toLowerCase();

// The whole schema in ONE query (review of #441, round 2). Workers Free
// allows 50 D1 queries per request and Kusovník has some 30 tables: a
// query per table (table_info, MAX, the rows, foreign_key_list) ran to
// 80–113 and "Odstranit ukázková data" failed on Free. Here every request
// costs a fixed handful whatever the schema: the schema 1, the keys 1, and
// every per-table read in one batch — a batch counts as one query against
// the limit (D1 limits).
// D1's own tables (_cf_KV, _cf_METADATA) are in production's sqlite_master,
// and a pragma function over them is refused (SQLITE_AUTH) — the whole
// query with it (review of #441, round 3). "_" is a wildcard in LIKE, hence
// the ESCAPE; the same filter in both queries.
const BEZ_SYSTEMOVYCH = "m.type = 'table' AND m.name NOT LIKE 'sqlite\\_%' ESCAPE '\\' " +
  "AND m.name NOT LIKE '\\_cf\\_%' ESCAPE '\\' AND m.name != 'd1_migrations'";

async function schema(env) {
  const { results } = await env.DB.prepare(
    "SELECT m.name AS tabulka, m.sql AS sql, p.name AS sloupec, p.pk AS pk " +
    `FROM sqlite_master m JOIN pragma_table_info(m.name) p WHERE ${BEZ_SYSTEMOVYCH} ORDER BY m.rowid, p.cid`
  ).all();
  const tabulky = new Map();
  for (const r of results || []) {
    const klic = male(r.tabulka);
    if (!tabulky.has(klic)) {
      const sql = String(r.sql || "");
      tabulky.set(klic, { nazev: String(r.tabulka), sloupce: [], pk: [],
        // AUTOINCREMENT: a rowid never comes back (the old range record).
        stalaId: /\bAUTOINCREMENT\b/i.test(sql), bezRowid: /\bWITHOUT\s+ROWID\b/i.test(sql) });
    }
    const t = tabulky.get(klic);
    t.sloupce.push(String(r.sloupec));
    if (Number(r.pk) > 0) t.pk[Number(r.pk) - 1] = String(r.sloupec);
  }
  return tabulky;
}

// The tables sample data can live in, in the schema's order.
function tabulkyUkazky(sch) {
  return [...sch.values()].filter((t) => JMENO.test(t.nazev) && !t.bezRowid
    && t.sloupce.includes("uzivatel_id") && !SABLONOVE_TABULKY.has(male(t.nazev))).map((t) => t.nazev);
}

// Last rowid of every product table. Whole table, not just this account:
// the next row anyone inserts gets a higher one.
export async function snimek(env, sch = null) {
  const nazvy = tabulkyUkazky(sch || await schema(env));
  if (!nazvy.length) return {};
  const prikazy = nazvy.map((nazev) =>
    // mimo-uzivatele: the highest rowid of the whole table is the boundary; rows are filtered by account on delete.
    env.DB.prepare(`SELECT COALESCE(MAX(rowid), 0) AS m FROM "${nazev}"`));
  const vysledky = await env.DB.batch(prikazy);
  const vysledek = {};
  nazvy.forEach((nazev, i) => {
    const radek = (((vysledky || [])[i] || {}).results || [])[0];
    vysledek[nazev] = Number(radek && radek.m) || 0;
  });
  return vysledek;
}

function cti(text) {
  try {
    const hodnota = JSON.parse(text || "{}");
    return hodnota && typeof hodnota === "object" ? hodnota : {};
  } catch {
    return {};
  }
}

async function nahrat(context) {
  const { env, data, request } = context;
  let ukazka = null;
  try {
    const odpoved = await env.ASSETS.fetch(new URL("/ukazka.json", request.url));
    ukazka = odpoved.ok ? await odpoved.json() : null;
  } catch {
    ukazka = null;
  }
  const kroky = (ukazka && Array.isArray(ukazka.kroky) ? ukazka.kroky : []).filter((k) => {
    const [metoda, cesta] = String((k && k.pozadavek) || "").split(" ");
    return (metoda === "POST" || metoda === "GET") && /^\/api\//.test(cesta || "") && !SABLONOVA_API.test(cesta);
  });
  if (!kroky.length) return json({ chyba: "Ukázková data tu nejsou." }, 404);
  const pred = await snimek(env);
  try {
    await env.DB.prepare(
      "INSERT INTO ukazkova_data (uzivatel_id, pred) VALUES (?, ?)"
    ).bind(data.uzivatel.id, JSON.stringify(pred)).run();
  } catch {
    // The primary key: a second tap, or data already loaded.
    return json({ chyba: "Ukázková data už v účtu máte." }, 409);
  }
  return json({ kroky });
}

// A load the page never finished (closed mid-way) is closed by the server on
// the next /api/ja, two minutes after it started at the earliest
// (functions/api/_middleware.js). Left open, "Odstranit ukázková data" took
// TODAY as the boundary and deleted every row the customer added since —
// weeks of real work (security audit 19. 11. 2026).
export const UZAVRIT_PO = 120;

// The record format that names every sample row (see the header).
const ZAZNAM = 2;

function hodnotaProOtisk(v) {
  if (v instanceof ArrayBuffer) return [...new Uint8Array(v)];
  if (ArrayBuffer.isView(v)) return [...new Uint8Array(v.buffer, v.byteOffset, v.byteLength)];
  return v === undefined ? null : v;
}

// A row's content over the columns it had at the load. Only those columns:
// a later build that adds a column must not make every sample row look
// changed (and so kept for ever).
async function otiskRadku(radek, sloupce) {
  const text = JSON.stringify(sloupce.map((s) => hodnotaProOtisk(radek[s])));
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].slice(0, 16).map((b) => b.toString(16).padStart(2, "0")).join("");
}

// This account's rows in several tables at once, each in its own rowid
// range: [{ nazev, od, do }] → Map nazev → rows (sg_rowid = the rowid).
// One batch, whatever the number of tables.
async function radkyUctu(env, uzivatelId, rozsahy) {
  const platne = rozsahy.filter((r) => JMENO.test(r.nazev) && Number.isFinite(r.od) && Number.isFinite(r.do) && r.do > r.od);
  const vysledek = new Map();
  if (!platne.length) return vysledek;
  const vysledky = await env.DB.batch(platne.map((r) => env.DB.prepare(
    `SELECT rowid AS sg_rowid, * FROM "${r.nazev}" WHERE uzivatel_id = ? AND rowid > ? AND rowid <= ? ORDER BY rowid`
  ).bind(uzivatelId, r.od, r.do)));
  platne.forEach((r, i) => {
    const radky = ((vysledky || [])[i] || {}).results;
    if (!Array.isArray(radky)) throw new Error("dávka bez výsledku"); // cannot tell what is there: nothing
    vysledek.set(r.nazev, radky);
  });
  return vysledek;
}

// The sample rows of this account: per table (in the snapshot's order) the
// columns and [rowid, digest] of every row the load wrote. A table that
// did not exist at the load is left out — nothing in it can be sample data.
async function zaznamUkazky(env, uzivatelId, pred, po) {
  const rozsahy = Object.keys(po).filter((n) => n in pred)
    .map((nazev) => ({ nazev, od: Number(pred[nazev]), do: Number(po[nazev]) }));
  const radkyTabulek = await radkyUctu(env, uzivatelId, rozsahy);
  const tabulkyZaznamu = {};
  for (const [nazev, radky] of radkyTabulek) {
    if (!radky.length) continue;
    const sloupce = Object.keys(radky[0]).filter((s) => s !== "sg_rowid");
    const zapsane = [];
    for (const r of radky) zapsane.push([Number(r.sg_rowid), await otiskRadku(r, sloupce)]);
    tabulkyZaznamu[nazev] = { sloupce, radky: zapsane };
  }
  return { v: ZAZNAM, tabulky: tabulkyZaznamu };
}

async function zavri(env, uzivatelId) {
  const radek = await env.DB.prepare(
    "SELECT pred FROM ukazkova_data WHERE uzivatel_id = ? AND po IS NULL"
  ).bind(uzivatelId).first();
  if (!radek) return;
  const zaznam = await zaznamUkazky(env, uzivatelId, cti(radek.pred), await snimek(env));
  await env.DB.prepare(
    "UPDATE ukazkova_data SET po = ? WHERE uzivatel_id = ? AND po IS NULL"
  ).bind(JSON.stringify(zaznam), uzivatelId).run();
}

export async function uzavriNedokoncenou(env, uzivatelId) {
  await zavri(env, uzivatelId);
}

async function hotovo(context) {
  const { env, data } = context;
  await zavri(env, data.uzivatel.id);
  return json({ stav: "nahrana" });
}

// The sample rows still as loaded, each { nazev, rowid, radek }: a row that
// changed since (or lost a column it had) is counted as kept instead.
async function radkyZeZaznamu(env, uzivatelId, zaznam, zname) {
  const kandidati = [];
  let ponechano = 0;
  const tabulky = [];
  // Newest tables first: children usually come after their parents (the
  // order of the deletes does not matter in one transaction anyway).
  for (const nazev of Object.keys(zaznam.tabulky || {}).reverse()) {
    const t = zaznam.tabulky[nazev];
    if (!zname.has(nazev) || !t || !Array.isArray(t.sloupce) || !Array.isArray(t.radky) || !t.radky.length) continue;
    const rowidy = t.radky.map((r) => Number(r[0])).filter(Number.isInteger);
    if (rowidy.length) tabulky.push({ nazev, t, od: Math.min(...rowidy) - 1, do: Math.max(...rowidy) });
  }
  const nyni = await radkyUctu(env, uzivatelId, tabulky);
  for (const { nazev, t } of tabulky) {
    const radky = new Map((nyni.get(nazev) || []).map((r) => [Number(r.sg_rowid), r]));
    for (const [rowid, otisk] of t.radky) {
      const r = radky.get(Number(rowid));
      if (!r) continue; // deleted by the customer already
      if (t.sloupce.some((s) => !(s in r)) || (await otiskRadku(r, t.sloupce)) !== otisk) {
        ponechano += 1;
        continue;
      }
      kandidati.push({ nazev, rowid: Number(rowid), radek: r });
    }
  }
  return { kandidati, ponechano };
}

// A record from before 12. 12. 2026: a rowid range per table and nothing
// about the rows. Only where rowids never come back (AUTOINCREMENT) does
// the range name exactly the rows written in it; elsewhere every row stays.
async function radkyZRozsahu(env, uzivatelId, pred, po, zname, sch) {
  const kandidati = [];
  let ponechano = 0;
  const rozsahy = Object.keys(pred).reverse().filter((n) => zname.has(n))
    .map((nazev) => ({ nazev, od: Number(pred[nazev]), do: Number(po[nazev]) }));
  for (const [nazev, radky] of await radkyUctu(env, uzivatelId, rozsahy)) {
    if ((sch.get(male(nazev)) || {}).stalaId) {
      for (const r of radky) kandidati.push({ nazev, rowid: Number(r.sg_rowid), radek: r });
    } else {
      ponechano += radky.length;
    }
  }
  return { kandidati, ponechano };
}

// Every foreign key in the database in ONE query, as { dite, z: [columns],
// rodic, na: [columns] } — "na" filled in with the parent's primary key
// where the declaration leaves it out, null where that cannot be told.
async function cizeKlice(env, sch) {
  const { results } = await env.DB.prepare(
    'SELECT m.name AS dite, f.id AS id, f."table" AS rodic, f."from" AS z, f."to" AS na ' +
    `FROM sqlite_master m JOIN pragma_foreign_key_list(m.name) f WHERE ${BEZ_SYSTEMOVYCH} ORDER BY m.rowid, f.id, f.seq`
  ).all();
  const skupiny = new Map();
  for (const f of results || []) {
    const klic = `${male(f.dite)}\u0000${f.id}`;
    if (!skupiny.has(klic)) skupiny.set(klic, { dite: String(f.dite), rodic: String(f.rodic), z: [], na: [] });
    skupiny.get(klic).z.push(String(f.z));
    skupiny.get(klic).na.push(f.na === null || f.na === undefined || f.na === "" ? null : String(f.na));
  }
  return [...skupiny.values()].map((k) => {
    if (!k.na.some((s) => s === null)) return k;
    const pk = ((sch.get(male(k.rodic)) || {}).pk || []).filter(Boolean);
    return { ...k, na: pk.length === k.z.length ? pk : null };
  });
}

// A column of a row as the database names it, whatever the case of the
// key's declaration; undefined = no such column (and so: held).
function hodnotaSloupce(radek, sloupec) {
  if (sloupec in radek) return radek[sloupec];
  const nalez = Object.keys(radek).find((s) => male(s) === male(sloupec));
  return nalez === undefined ? undefined : radek[nalez];
}

const klicRadku = (nazev, rowid) => `${male(nazev)}\u0000${Number(rowid)}`;

// The rows to delete: the candidates minus every one a row outside the
// deleted set points to, repeated until nothing changes (keeping a row can
// hold its parent). Deleting a held row would cascade into the row that
// points to it (ON DELETE CASCADE / SET NULL — in Kusovník a customer's own
// wall under a sample order went with the order, audit A-04, review of
// #441) or block on it. Any doubt = held: a key whose columns cannot be
// matched, a pointing table without rowid or with a name not safe to
// quote. Keys that cannot be read, or a batch that fails or answers in a
// shape we do not know, is a doubt about every row at once: the request
// fails (503) and the record stays, so the customer can tap again (review
// of #441, round 3 — holding everything and dropping the record left the
// sample in the account for good). Only the
// keys whose parent is a candidate table are asked about, all of them in
// one batch; whoever owns the pointing row (another account too) — the
// cascade would not ask either.
async function bezDrzenych(env, kandidati, sch) {
  if (!kandidati.length) return { mazat: [], drzeno: 0 };
  const klice = await cizeKlice(env, sch); // a failure: 503, nothing deleted, the record kept
  const tabulkyKandidatu = new Set(kandidati.map((k) => male(k.nazev)));
  const drzene = new Set();
  const dotazy = [];
  for (const kandidat of kandidati) {
    for (const k of klice) {
      if (male(k.rodic) !== male(kandidat.nazev) || !tabulkyKandidatu.has(male(k.rodic))) continue;
      const dite = sch.get(male(k.dite));
      // A key over several columns is matched on its first one: more rows
      // match, so more is held — the safe side.
      const sloupec = k.z[0];
      const hodnota = k.na ? hodnotaSloupce(kandidat.radek, k.na[0]) : undefined;
      if (!dite || dite.bezRowid || !JMENO.test(dite.nazev) || !JMENO.test(sloupec) || hodnota === undefined) {
        drzene.add(kandidat);
        continue;
      }
      if (hodnota === null) continue; // a NULL key points to nothing
      const prikaz =
        // mimo-uzivatele: any row pointing here holds the sample row, whoever owns it; only rowids are read.
        env.DB.prepare(`SELECT rowid AS r FROM "${dite.nazev}" WHERE "${sloupec}" = ?`).bind(hodnota);
      dotazy.push({ kandidat, dite: dite.nazev, prikaz });
    }
  }
  const vysledky = dotazy.length ? await env.DB.batch(dotazy.map((d) => d.prikaz)) : [];
  const odkazy = new Map();
  dotazy.forEach((d, i) => {
    const radky = ((vysledky || [])[i] || {}).results;
    if (!Array.isArray(radky)) throw new Error("dávka bez výsledku");
    if (!odkazy.has(d.kandidat)) odkazy.set(d.kandidat, []);
    for (const r of radky) odkazy.get(d.kandidat).push(klicRadku(d.dite, r.r));
  });
  const mazane = new Map(kandidati.filter((k) => !drzene.has(k)).map((k) => [klicRadku(k.nazev, k.rowid), k]));
  for (let zmena = true; zmena;) {
    zmena = false;
    for (const [klic, k] of mazane) {
      if ((odkazy.get(k) || []).some((x) => !mazane.has(x))) {
        mazane.delete(klic);
        zmena = true;
      }
    }
  }
  const mazat = kandidati.filter((k) => mazane.has(klicRadku(k.nazev, k.rowid)));
  return { mazat, drzeno: kandidati.length - mazat.length };
}

// Row by row only when the one transaction failed on something the checks
// above did not see (a product's trigger): at most this many single
// deletes, so even then the request stays far under Free's 50 queries; the
// rest stays, counted as kept.
const POSTUPNE_NEJVYS = 15;

async function odstranit(context) {
  const { env, data } = context;
  const id = data.uzivatel.id;
  const radek = await env.DB.prepare(
    "SELECT pred, po FROM ukazkova_data WHERE uzivatel_id = ?"
  ).bind(id).first();
  if (!radek) return json({ stav: "nic" });
  const pred = cti(radek.pred);
  const sch = await schema(env);
  // Never finished (the page closed mid-way): the boundary is now — the
  // customer could not have added anything of their own in between from
  // this page, which was loading.
  const zaznam = radek.po ? cti(radek.po) : await zaznamUkazky(env, id, pred, await snimek(env, sch));
  const zname = new Set(tabulkyUkazky(sch));
  const { kandidati, ponechano: zmenene } = zaznam.v === ZAZNAM
    ? await radkyZeZaznamu(env, id, zaznam, zname)
    : await radkyZRozsahu(env, id, pred, zaznam, zname, sch);
  const { mazat, drzeno } = await bezDrzenych(env, kandidati, sch);
  let ponechano = zmenene + drzeno;
  const prikazy = mazat.map((k) => env.DB.prepare(
    `DELETE FROM "${k.nazev}" WHERE uzivatel_id = ? AND rowid = ?`
  ).bind(id, k.rowid));
  try {
    // Sample rows pointing at each other go in one transaction, in any order.
    if (prikazy.length) await env.DB.batch([env.DB.prepare("PRAGMA defer_foreign_keys = ON"), ...prikazy]);
  } catch {
    ponechano += Math.max(0, prikazy.length - POSTUPNE_NEJVYS);
    for (const prikaz of prikazy.slice(0, POSTUPNE_NEJVYS)) {
      try {
        await prikaz.run();
      } catch {
        ponechano += 1;
      }
    }
  }
  await env.DB.prepare("DELETE FROM ukazkova_data WHERE uzivatel_id = ?").bind(id).run();
  return json({ stav: "odstranena", ponechano });
}

export async function onRequestPost(context) {
  const { data, request } = context;
  if (!data.uzivatel) return json({ chyba: "Nejste přihlášeni." }, 401);
  if (String(data.uzivatel.email || "").endsWith(DEMO)) {
    return json({ chyba: "Ukázka už ukázková data má." }, 409);
  }
  let telo;
  try {
    telo = await request.json();
  } catch {
    return json({ chyba: "Neplatný požadavek." }, 400);
  }
  const akce = telo && telo.akce;
  try {
    if (akce === "nahrat") return await nahrat(context);
    if (akce === "hotovo") return await hotovo(context);
    if (akce === "odstranit") return await odstranit(context);
  } catch {
    // Before the 0920 migration the table is missing: say so plainly.
    return json({ chyba: "Ukázková data teď nejdou zpracovat. Zkuste to prosím později." }, 503);
  }
  return json({ chyba: "Neznámá akce." }, 422);
}
