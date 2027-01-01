// simtegen-hranice — ze šablony, NEUPRAVOVAT V PRODUKTU (stavba ho obnoví).
//
// The boundary between the product's code and the tables only the template
// writes (who is logged in, who an account is, what was paid for, the AI
// credits, which mail an account got). Until 13. 12. 2026 only the static
// check in CI held it, by reading the source — and a method of the binding
// taken by a computed key and called through map(fn, thisArg) or bind() is
// not something a reader of text can see (revision of #443). So the rule now
// holds at run time:
//
// - functions/_middleware.js (the template's) calls hraniceD1 first, on every
//   request. It takes context.env.DB away and puts a guard in its place,
//   before any middleware or handler of the product sees env. env is one
//   object for every request of the isolate, so this happens once.
// - The guard has prepare, batch and withSession — nothing else, no exec, no
//   dump, no way back to the binding (private fields; a prepared statement of
//   the runtime would carry its session, and the session has exec). prepare
//   refuses SQL that writes and names a protected table; batch takes only
//   statements the guard prepared.
// - hraniceD1 also finds who is signed in (the session cookie, read here
//   with this module's own code) and stamps it on context.data. The
//   template's routes that act for an account take it from
//   uzivatelSablony(context), never from context.data.uzivatel: that one is
//   the product's to set (its middleware runs next), and what it says is
//   only the product's own view.
// - hraniceD1 also moves the mailbox's GitHub token off its plain name
//   (presunTokenSchranky): an older order handler a product still runs
//   finds no token and opens no public issue.
// - The template's own code that writes those tables takes the real binding
//   from databazeSablony(env). CI lets only template files with a known
//   content import this module (bezpecnostni_kontrola SUROVA_D1_SMI,
//   otisky_sablony.json), and the product's never.
//
// The decision reads the text the way SQLite could, not the way it probably
// will: a protected name anywhere in the statement — in a comment, a string,
// a CTE, a trigger body, a second statement — together with any word that
// writes is a write. A false refusal costs a product one query it should not
// make; a false pass costs the boundary.
//
// It runs only after zamek.js has locked the built-ins (ZAMCENO), and its
// own checks use no method a product could have replaced: character
// comparisons, private fields, null-prototype tables.

import { WORKERS, ZAMCENO, zamkni } from "./zamek.js";

// Never written by the product's code, whatever the statement.
const NIKDY = {
  __proto__: null,
  predplatne: true, platby: true, upominky: true,
  ai_ucty: true, ai_kredity: true, ai_pouziti: true,
  // SQLite's and D1's own: the schema, the AUTOINCREMENT counters, which
  // migrations ran. Nothing in a product writes them on purpose.
  sqlite_master: true, sqlite_schema: true, sqlite_temp_master: true, sqlite_temp_schema: true,
  sqlite_sequence: true, d1_migrations: true,
};

// The login tables. The login, verification and logout endpoints are the
// product's files in every live product (seeded once, some rewritten — a
// workshop's invitations live in Pneusklad's overeni.js), and they write
// here through env.DB. So a write may name these tables only to read them
// (after FROM — not DELETE FROM — or JOIN, as Pneusklad's membership check
// does), or be exactly one of the statements those endpoints use: no
// DELETE of an account (it cascades to the subscription and the payments),
// no change of an e-mail, no mass delete of sessions. Who gets a link or a
// session is still the endpoint's decision — the static check and the
// review guard that, as before.
const PRIHLASENI = { __proto__: null, uzivatele: true, relace: true, prihlasovaci_odkazy: true };
const PRIHLASENI_PRIKAZY = {
  __proto__: null,
  "INSERT INTO prihlasovaci_odkazy (otisk_tokenu, email, expirace) VALUES (?, ?, ?)": true,
  "UPDATE prihlasovaci_odkazy SET pouzito = 1 WHERE id = ? AND pouzito = 0": true,
  "UPDATE prihlasovaci_odkazy SET pouzito = 1 WHERE id = ?": true,
  "DELETE FROM prihlasovaci_odkazy WHERE expirace < ? OR pouzito = 1": true,
  "DELETE FROM prihlasovaci_odkazy WHERE expirace < ?": true,
  "INSERT INTO uzivatele (email) VALUES (?) ON CONFLICT(email) DO NOTHING": true,
  "INSERT INTO relace (otisk_tokenu, uzivatel_id, expirace) VALUES (?, ?, ?)": true,
  "DELETE FROM relace WHERE expirace < ?": true,
  "DELETE FROM relace WHERE otisk_tokenu = ?": true,
  "DELETE FROM relace WHERE uzivatel_id = ?": true,
};

// Words that change the database wherever they stand. REPLACE also names a
// string function — only "replace(" right after the word is read as that.
const ZAPISUJE = {
  __proto__: null,
  insert: true, update: true, delete: true, replace: true, drop: true, alter: true, create: true,
  attach: true, detach: true, vacuum: true, reindex: true,
};
// Schema changes: with a login table anywhere in them (a trigger's body, a
// view, an index) never the product's.
const SCHEMA = {
  __proto__: null,
  create: true, drop: true, alter: true, attach: true, detach: true, vacuum: true, reindex: true,
};

const MALA = {
  __proto__: null,
  A: "a", B: "b", C: "c", D: "d", E: "e", F: "f", G: "g", H: "h", I: "i", J: "j", K: "k", L: "l", M: "m",
  N: "n", O: "o", P: "p", Q: "q", R: "r", S: "s", T: "t", U: "u", V: "v", W: "w", X: "x", Y: "y", Z: "z",
};

// SQLite's identifier characters: ASCII letters, digits, "_", "$" and every
// character above ASCII. Whatever else separates two words for SQLite
// separates them here too, so a name cannot hide inside a longer word.
function znakJmena(ch) {
  return (ch >= "a" && ch <= "z") || (ch >= "A" && ch <= "Z") || (ch >= "0" && ch <= "9")
    || ch === "_" || ch === "$" || ch > "\x7f";
}

function mezera(ch) {
  return ch === " " || ch === "\t" || ch === "\n" || ch === "\r" || ch === "\f" || ch === "\v";
}

function male(text) {
  let out = "";
  for (let i = 0; i < text.length; i++) {
    const m = MALA[text[i]];
    out += m === undefined ? text[i] : m;
  }
  return out;
}

// The statement with every run of whitespace as one space, trimmed — the
// login statements are compared in this form, so a line break in the
// source does not matter.
function srovnany(sql) {
  let out = "";
  let mezeraPred = false;
  for (let i = 0; i < sql.length; i++) {
    const ch = sql[i];
    if (mezera(ch)) {
      mezeraPred = true;
      continue;
    }
    if (mezeraPred && out !== "") out += " ";
    mezeraPred = false;
    out += ch;
  }
  return out;
}

// SQLite's tokens, minus whitespace and comments: {d: "slovo" | "jmeno" |
// "znak", t: lowercase text}. A quoted identifier and a string literal are
// both "jmeno" — SQLite takes 'name' as a table name where it expects one.
// null when the text does not end where a token ends (an open comment,
// quote or bracket): what SQLite makes of the rest is not read here, so the
// caller refuses.
function tokeny(sql) {
  const out = [];
  const n = sql.length;
  let i = 0;
  while (i < n) {
    const ch = sql[i];
    if (mezera(ch)) {
      i++;
    } else if (ch === "-" && sql[i + 1] === "-") {
      while (i < n && sql[i] !== "\n") i++;
    } else if (ch === "/" && sql[i + 1] === "*") {
      let j = i + 2;
      while (j < n && !(sql[j] === "*" && sql[j + 1] === "/")) j++;
      if (j >= n) return null;
      i = j + 2;
    } else if (ch === "'" || ch === '"' || ch === "`" || ch === "[") {
      const konec = ch === "[" ? "]" : ch;
      let text = "";
      let j = i + 1;
      for (;;) {
        if (j >= n) return null;
        if (sql[j] === konec) {
          if (konec !== "]" && sql[j + 1] === konec) {
            text += konec;
            j += 2;
            continue;
          }
          break;
        }
        text += sql[j];
        j++;
      }
      out[out.length] = { d: "jmeno", t: male(text) };
      i = j + 1;
    } else if (znakJmena(ch)) {
      let slovo = "";
      while (i < n && znakJmena(sql[i])) {
        slovo += sql[i];
        i++;
      }
      out[out.length] = { d: "slovo", t: male(slovo) };
    } else {
      out[out.length] = { d: "znak", t: ch };
      i++;
    }
  }
  return out;
}

function jeSlovo(token, slovo) {
  return token !== undefined && token.d === "slovo" && token.t === slovo;
}

// Whether every login table in the statement stands where it is only read.
function prihlaseniJenCte(sql) {
  const t = tokeny(sql);
  if (t === null) return false;
  for (let i = 0; i < t.length; i++) {
    if (t[i].d === "slovo" && SCHEMA[t[i].t] === true) return false;
  }
  for (let i = 0; i < t.length; i++) {
    if (t[i].d === "znak" || PRIHLASENI[t[i].t] !== true) continue;
    const pred = t[i - 1];
    const predtim = t[i - 2];
    const cte = jeSlovo(pred, "join") || (jeSlovo(pred, "from") && !jeSlovo(predtim, "delete"));
    if (!cte) return false;
  }
  return true;
}

// null when the product may run the statement, otherwise the table it may
// not write. The first pass reads raw words — comments and strings
// included — so nothing a tokenizer could misjudge hides a protected name.
export function procOdmitnout(sql) {
  let zapis = false;
  let nikdy = null;
  let prihlaseni = null;
  let i = 0;
  const n = sql.length;
  while (i < n) {
    if (!znakJmena(sql[i])) {
      i++;
      continue;
    }
    let slovo = "";
    while (i < n && znakJmena(sql[i])) {
      const m = MALA[sql[i]];
      slovo += m === undefined ? sql[i] : m;
      i++;
    }
    if (NIKDY[slovo] === true) nikdy = slovo;
    else if (PRIHLASENI[slovo] === true) prihlaseni = slovo;
    else if (ZAPISUJE[slovo] === true) {
      if (slovo === "replace") {
        let j = i;
        while (j < n && mezera(sql[j])) j++;
        if (j < n && sql[j] === "(") continue;
      }
      zapis = true;
    }
  }
  if (!zapis) return null;
  if (nikdy !== null) return nikdy;
  if (prihlaseni === null || PRIHLASENI_PRIKAZY[srovnany(sql)] === true || prihlaseniJenCte(sql)) return null;
  return prihlaseni;
}

function over(sql) {
  if (typeof sql !== "string") throw new TypeError("D1: prepare() bere jen text dotazu.");
  const tabulka = procOdmitnout(sql);
  if (tabulka !== null) {
    throw new Error(`D1: kód produktu nesmí zapisovat do tabulky ${tabulka} — účty, přihlášení, `
      + "předplatné, platby, kredity AI a záznamy o e-mailech zapisuje jen šablona; produkt je jen čte.");
  }
}

// The guard's classes are reachable from the product (any instance's
// .constructor), so nothing on them may hand out what they hold: no static
// function, and a constructor that only builds for this module — what
// batch() passes on must be a statement this module prepared. The
// private-field readers are module variables, set from static blocks.
const KLIC = Object.freeze({ __proto__: null });

function jenZModulu(klic) {
  if (klic !== KLIC) throw new TypeError("D1: tohle vytváří jen hranice šablony.");
}

let surovy;

class Prikaz {
  #s;
  static {
    surovy = (o) => (o !== null && typeof o === "object" && #s in o ? o.#s : null);
  }

  constructor(klic, s) {
    jenZModulu(klic);
    this.#s = s;
    Object.freeze(this);
  }

  bind(...hodnoty) {
    return new Prikaz(KLIC, this.#s.bind(...hodnoty));
  }

  first(...a) {
    return this.#s.first(...a);
  }

  run(...a) {
    return this.#s.run(...a);
  }

  all(...a) {
    return this.#s.all(...a);
  }

  raw(...a) {
    return this.#s.raw(...a);
  }
}

function surovePrikazy(prikazy) {
  if (!Array.isArray(prikazy)) throw new TypeError("D1: batch() bere pole příkazů z prepare().");
  const surove = [];
  for (let i = 0; i < prikazy.length; i++) {
    const s = surovy(prikazy[i]);
    if (s === null) throw new TypeError("D1: batch() bere jen příkazy z env.DB.prepare().");
    surove[i] = s;
  }
  return surove;
}

class Relace {
  #r;
  constructor(klic, r) {
    jenZModulu(klic);
    this.#r = r;
    Object.freeze(this);
  }

  prepare(sql) {
    over(sql);
    return new Prikaz(KLIC, this.#r.prepare(sql));
  }

  batch(prikazy) {
    return this.#r.batch(surovePrikazy(prikazy));
  }

  getBookmark() {
    return this.#r.getBookmark();
  }
}

class Databaze {
  #db;
  constructor(klic, db) {
    jenZModulu(klic);
    this.#db = db;
    Object.freeze(this);
  }

  prepare(sql) {
    over(sql);
    return new Prikaz(KLIC, this.#db.prepare(sql));
  }

  batch(prikazy) {
    return this.#db.batch(surovePrikazy(prikazy));
  }

  withSession(...a) {
    return new Relace(KLIC, this.#db.withSession(...a));
  }
}

for (const trida of [Prikaz, Relace, Databaze]) {
  Object.freeze(trida.prototype);
  Object.freeze(trida);
}

// The real binding rides on env itself, in a private field: nothing the
// product can enumerate, read or replace, and no WeakMap whose methods
// could have been swapped.
class Znamka {
  constructor(o) {
    return o;
  }
}

let envMa;
let envSurova;

class EnvSablony extends Znamka {
  #surova;
  static {
    envMa = (env) => env !== null && typeof env === "object" && #surova in env;
    envSurova = (env) => env.#surova;
  }

  constructor(klic, env, surova) {
    jenZModulu(klic);
    super(env);
    this.#surova = surova;
  }
}

for (const trida of [Znamka, EnvSablony]) {
  Object.freeze(trida.prototype);
  Object.freeze(trida);
}

// The fetch of every binding (the database client sends each query through
// one) — reachable by the product from env.ASSETS, so locked before its
// first handler runs. env is one object for the whole isolate, so this runs
// once, on the first request.
function zmrazVazby(env, surova) {
  const objekty = [surova];
  for (const jmeno of Object.keys(env)) objekty.push(env[jmeno]);
  if (surova !== null && typeof surova === "object") {
    for (const jmeno of Object.getOwnPropertyNames(surova)) objekty.push(surova[jmeno]);
  }
  for (const o of objekty) {
    if (o === null || (typeof o !== "object" && typeof o !== "function")) continue;
    const proto = Object.getPrototypeOf(o);
    // The prototype (Fetcher: "Cannot freeze") gets its methods pinned —
    // the database client looks fetch up there (zamek.js zamkni).
    if (proto !== null && proto !== Object.prototype && proto !== Function.prototype) zamkni(proto);
  }
}

// The GitHub token of the product's mailbox moves off its plain name, once,
// before any code of the product sees env. The policy tells customers that
// GitHub keeps only their encrypted support reports — and the order
// endpoint of the template before 12/2026 (objednavka.js zrcadliDoIssue,
// still running in products that kept or adapted it: the refresh never
// overwrites a seeded file) put each order's number, months and variant
// into a PUBLIC issue, gated on env.GITHUB_ISSUES_TOKEN. With the name empty
// that code finds no token and creates nothing; the firm now asks for
// orders itself (functions/api/k-fakturaci.js).
//
// Not a boundary: the token stays on env under a new plain name, which the
// template's mirror (schranka_sifra.js tokenSchranky) and the erasure read,
// and which a product's code could reach as it could always reach the
// token — keeping product code from opening issues is CI's work
// (bezpecnostni_kontrola). A plain name, not a symbol: reading env under a
// computed key is a finding of the product's CI (schranka_sifra.js is
// checked like product code). An env that refuses the change is left as it
// was: a product must keep working.

function presunTokenSchranky(env) {
  const token = env.GITHUB_ISSUES_TOKEN;
  if (typeof token !== "string" || token === "") return;
  try {
    // The new place first: if the old name then will not go, the
    // template's mirror still works and nothing is lost but the move.
    Object.defineProperty(env, "SCHRANKA_TOKEN_SABLONY", {
      value: token, writable: false, enumerable: false, configurable: false,
    });
    Object.defineProperty(env, "GITHUB_ISSUES_TOKEN", {
      value: undefined, writable: false, enumerable: false, configurable: false,
    });
  } catch {
    // A stand-in env that is frozen: nothing to move.
  }
}

function zabezpec(env) {
  if (ZAMCENO !== true) throw new Error("D1: zamek.js neproběhl — databázi nevydám.");
  if (envMa(env)) return;
  const surova = env.DB === undefined ? null : env.DB;
  zmrazVazby(env, surova);
  presunTokenSchranky(env);
  if (surova !== null) {
    Object.defineProperty(env, "DB", {
      value: new Databaze(KLIC, surova), writable: false, enumerable: true, configurable: false,
    });
  }
  new EnvSablony(KLIC, env, surova);
}

// Who is signed in, as the template sees it: stamped on context.data (one
// object for the whole request, every middleware and handler gets the same
// one) in a private field the product cannot write. A product that swaps
// context.data for its own object leaves the template's routes with nobody
// signed in — a refusal, never somebody else.
let idMa;
let idCti;

class Identita extends Znamka {
  #uzivatel;
  static {
    idMa = (o) => o !== null && typeof o === "object" && #uzivatel in o;
    idCti = (o) => o.#uzivatel;
  }

  constructor(klic, data, uzivatel) {
    jenZModulu(klic);
    super(data);
    this.#uzivatel = uzivatel;
  }
}

for (const trida of [Identita]) {
  Object.freeze(trida.prototype);
  Object.freeze(trida);
}

// The session cookie, read the way the login endpoints write it
// (spolecne.js cookieHlavicka) — but by this module's own code: spolecne.js
// is the product's file, and what decides whose account the template acts
// for must not run through code the product may change.
const RELACE_COOKIE = "__Host-relace";
const STARA_RELACE = "relace";
const MISTNI = { __proto__: null, "127.0.0.1": true, localhost: true, "[::1]": true };

function cookie(request, nazev) {
  const cookies = request.headers.get("Cookie") || "";
  for (const kus of cookies.split(";")) {
    const rovnitko = kus.indexOf("=");
    if (rovnitko < 0) continue;
    if (kus.slice(0, rovnitko).trim() === nazev) return kus.slice(rovnitko + 1).trim();
  }
  return null;
}

function tokenRelace(request, env) {
  const token = cookie(request, RELACE_COOKIE);
  if (token) return token;
  // wrangler pages dev on this machine only (spolecne.js mistniVyvoj).
  if (env.VYVOJ !== "ano") return null;
  const url = new URL(request.url);
  return url.protocol === "http:" && MISTNI[url.hostname] === true ? cookie(request, STARA_RELACE) : null;
}

async function otiskTokenu(token) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(token));
  let hex = "";
  for (const b of new Uint8Array(digest)) hex += (b < 16 ? "0" : "") + b.toString(16);
  return hex;
}

// The same query the template's middleware_produktu.js ran until now, so a
// product whose middleware takes the user from here asks nothing more.
async function prihlaseny(request, env, surova) {
  if (surova === null) return null;
  const token = tokenRelace(request, env);
  if (!token) return null;
  const radek = await surova.prepare(
    "SELECT u.id, u.email FROM relace r JOIN uzivatele u ON u.id = r.uzivatel_id " +
    "WHERE r.otisk_tokenu = ? AND r.expirace > ?"
  ).bind(await otiskTokenu(token), Math.floor(Date.now() / 1000)).first();
  return radek ? Object.freeze({ __proto__: null, id: radek.id, email: radek.email }) : null;
}

// The first middleware of every request (functions/_middleware.js).
export async function hraniceD1(context) {
  const { env, request } = context;
  zabezpec(env);
  const uzivatel = await prihlaseny(request, env, envSurova(env));
  new Identita(KLIC, context.data, uzivatel);
  // The product's copy: its middleware may keep it, replace it or add to it.
  context.data.uzivatel = uzivatel ? { id: uzivatel.id, email: uzivatel.email } : null;
  return context.next();
}

// The signed-in account for the template's own routes — the one hraniceD1
// found from the cookie in this request, whatever the product's middleware
// put into context.data.uzivatel. null: nobody (or a context.data the
// template never stamped). Under Node only — the tests call the template's
// routes with a context they build — an unstamped context.data answers for
// itself; in workerd (production, wrangler) never: there every request has
// passed hraniceD1, and zamek.js tells the two apart before the product's
// code could run.
export function uzivatelSablony(context) {
  const data = context !== null && typeof context === "object" ? context.data : null;
  if (idMa(data)) return idCti(data);
  if (WORKERS || data === null || typeof data !== "object") return null;
  return data.uzivatel || null;
}

// The real binding, for the template's own writes: the one hraniceD1 took
// out of this env. An env it never saw (a stand-in object, a test's) gets
// back its own DB — whatever the caller put there, so nothing it did not
// already hold: in a request every env has passed the guard (the product's
// code only runs after it, and cloudflare:workers, the one way to an env
// outside a request, is refused by CI).
export function databazeSablony(env) {
  const surova = envMa(env) ? envSurova(env) : (env !== null && typeof env === "object" ? env.DB : null);
  if (surova === null || surova === undefined) throw new Error("D1: produkt nemá databázi.");
  return surova;
}

// Time, tokens and the tables an account has rows in, for the template's code
// that holds the real binding. spolecne.js has helpers by the same names, but
// that file is the product's: a table name it returned would be pasted into
// the template's DELETE, and its clock would decide which rows are old enough
// to remove or which link is still valid — with no guard in between. These
// use only what zamek.js locked before any code of the product ran (Date,
// crypto, frozen prototypes).
export function tedSablony() {
  return Math.floor(Date.now() / 1000);
}

export function novyTokenSablony() {
  const bajty = new Uint8Array(32);
  crypto.getRandomValues(bajty);
  let hex = "";
  for (const b of bajty) hex += (b < 16 ? "0" : "") + b.toString(16);
  return hex;
}

export function otiskSablony(token) {
  return otiskTokenu(token);
}

// A plain identifier only: a table a migration of the product named with a
// quote in it would otherwise close the template's "${name}" and continue as
// SQL. Such a table is skipped (its rows stay); nothing is run for it.
const JMENO_TABULKY = /^[A-Za-z_][A-Za-z0-9_]*$/;

export async function tabulkySUzivatelemSablony(env) {
  const db = databazeSablony(env);
  const tabulky = await db.prepare(
    "SELECT name FROM sqlite_master WHERE type = 'table' " +
    "AND name NOT LIKE 'sqlite_%' AND name NOT LIKE '_cf%' AND name != 'd1_migrations'"
  ).all();
  const vysledek = [];
  for (const radek of tabulky.results) {
    const nazev = radek.name;
    if (typeof nazev !== "string" || !JMENO_TABULKY.test(nazev)) continue;
    const sloupce = await db.prepare(`PRAGMA table_info("${nazev}")`).all();
    if (sloupce.results.some((s) => s.name === "uzivatel_id")) vysledek.push(nazev);
  }
  return vysledek;
}
