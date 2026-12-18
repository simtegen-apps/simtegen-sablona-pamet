// simtegen-zamek — ze šablony, NEUPRAVOVAT V PRODUKTU (stavba ho obnoví).
//
// Locks the JavaScript built-ins the database client relies on, before any
// code of the product runs. Imported for its effect, as the FIRST line of
// every file under functions/ (bezpecnostni_kontrola checks the line): the
// bundle evaluates modules in import order, so whichever route module the
// bundle reaches first evaluates this file before its own other imports and
// before its body. Nothing of the product runs earlier.
//
// Why: the product's code and the template's share one JavaScript world. The
// D1 client inside the runtime serialises each query with JSON.stringify,
// walks a batch with Array methods and iterators, and sends it through the
// binding's fetch. Code that replaces any of them sees, or rewrites, the SQL
// on its way out — a harmless SELECT through the guarded binding
// (d1_hranice.js) left as a DELETE of the subscriptions (tried on the local
// runtime, 13. 12. 2026). The guard decides on the text it is given; this
// file makes sure the text it judged is the text that leaves.
//
// What is locked, and what deliberately not:
// - prototypes the query path reads (Array, iterators, Function, String,
//   Number, Promise, RegExp, Map/Set, URL, Headers, Request, Response…):
//   frozen. Assigning a method onto an array or a promise then throws;
//   nobody does that on purpose.
// - Object.prototype: no new properties (a toJSON or a getter for an option
//   the runtime reads), but its own methods keep their writability —
//   freezing them would break the common `this.constructor = …` /
//   `X.prototype.toString = …` (the "override mistake").
// - Error and its subclasses: left alone, for the same reason
//   (`this.name = "…"` in an Error subclass assigns over Error.prototype.name).
// - the global names of all of the above: no longer reassignable, so the
//   runtime's own `JSON.stringify` is still JSON.stringify.
// - in the Workers runtime also fetch, crypto (with crypto.subtle), Date and
//   Math: the template's code asks Google whether a purchase is real, hashes
//   tokens and reads the clock through them, so what it writes must not
//   depend on code that could replace them. Uint8Array and ArrayBuffer
//   (with the typed arrays' shared prototype) too: the guard reads the
//   session token's digest through them, and whose account the template
//   acts for comes out of it. Not under Node: the tests
//   run the template's modules there and stand in for Google and the clock
//   by replacing exactly these; in production the code always runs in
//   workerd, where navigator.userAgent is the runtime's own and this file
//   runs before anything of the product could change it.
// The binding's fetch (Fetcher.prototype) is not reachable from here; the
// guard pins it on the first request, before the product's handler runs.

function zmraz(objekt) {
  if (objekt !== undefined && objekt !== null) Object.freeze(objekt);
}

// Some runtime objects refuse freezing (Fetcher, Crypto: "Cannot freeze"),
// yet their properties can still be pinned one by one — and what matters is
// that no method the template calls can be replaced. A property that
// refuses even that throws: better no request than one with a method the
// product may have swapped. An object that cannot be made non-extensible
// keeps that hole only where the prototype's method is reached through it
// (crypto.subtle.digest): the prototype is pinned, and an own property
// defined on the instance would shadow it — so the instance is pinned too,
// and the guard (d1_hranice.js) refuses to run where that failed.
export function zamkni(objekt) {
  if (objekt === undefined || objekt === null) return true;
  try {
    Object.freeze(objekt);
    return true;
  } catch (e) {
    // fall through to pinning each property
  }
  for (const klic of Reflect.ownKeys(objekt)) {
    const popis = Object.getOwnPropertyDescriptor(objekt, klic);
    if (popis === undefined) continue;
    if ("value" in popis) Object.defineProperty(objekt, klic, { writable: false, configurable: false });
    else Object.defineProperty(objekt, klic, { configurable: false });
  }
  try {
    Object.preventExtensions(objekt);
    return true;
  } catch (e) {
    return false;
  }
}

// workerd says so itself; Node names itself, a browser never runs this.
// Read here, before any code of the product has run (d1_hranice.js asks
// this, not navigator, which the product could replace later).
export const WORKERS = typeof navigator === "object" && navigator !== null
  && navigator.userAgent === "Cloudflare-Workers";

function prototypIteratoru(zdroj) {
  return Object.getPrototypeOf(zdroj);
}

const G = globalThis;
const SVETOVA_JMENA = [
  "Object", "Array", "Function", "JSON", "Reflect", "Promise", "String", "Number", "Boolean",
  "Symbol", "BigInt", "RegExp", "Map", "Set", "WeakMap", "WeakSet", "URL", "URLSearchParams",
  "Headers", "Request", "Response", "TextEncoder", "TextDecoder",
];

const iteratorPole = prototypIteratoru([][Symbol.iterator]());
const iteratorZaklad = Object.getPrototypeOf(iteratorPole);
const prototypy = [
  Array.prototype, Function.prototype, String.prototype, Number.prototype, Boolean.prototype,
  Symbol.prototype, BigInt.prototype, RegExp.prototype, Promise.prototype, Map.prototype,
  Set.prototype, WeakMap.prototype, WeakSet.prototype,
  iteratorPole, iteratorZaklad,
  prototypIteratoru(""[Symbol.iterator]()),
  prototypIteratoru(new Map()[Symbol.iterator]()),
  prototypIteratoru(new Set()[Symbol.iterator]()),
  prototypIteratoru(/x/[Symbol.matchAll]("x")),
];
for (const jmeno of ["URL", "URLSearchParams", "Headers", "Request", "Response", "TextEncoder", "TextDecoder"]) {
  if (typeof G[jmeno] === "function") prototypy.push(G[jmeno].prototype);
}

if (WORKERS) {
  SVETOVA_JMENA.push("fetch", "crypto", "Date", "Math", "Uint8Array", "ArrayBuffer");
  const typovane = Object.getPrototypeOf(Uint8Array);
  prototypy.push(Date.prototype, Uint8Array.prototype, ArrayBuffer.prototype, typovane, typovane.prototype);
}

for (const p of prototypy) zmraz(p);
Object.preventExtensions(Object.prototype);

// crypto and crypto.subtle: host objects — pinned, prototypes included.
let kryptoZamceno = true;
if (WORKERS && typeof G.crypto === "object" && G.crypto !== null) {
  const krypto = G.crypto;
  const subtle = krypto.subtle;
  for (const o of [Object.getPrototypeOf(krypto), krypto, Object.getPrototypeOf(subtle), subtle]) {
    if (o !== null && o !== undefined && o !== Object.prototype && !zamkni(o)) kryptoZamceno = false;
  }
}

for (const jmeno of SVETOVA_JMENA) {
  const hodnota = G[jmeno];
  if (hodnota === undefined) continue;
  // The namespaces and constructors themselves: Object.defineProperty,
  // Array.isArray, JSON.stringify, Promise.resolve… stay the runtime's.
  // (fetch and crypto are pinned above or are plain functions.)
  if (jmeno !== "crypto") zmraz(hodnota);
  const popis = Object.getOwnPropertyDescriptor(G, jmeno);
  if (popis && popis.configurable) {
    Object.defineProperty(G, jmeno, { value: hodnota, writable: false, enumerable: popis.enumerable, configurable: false });
  }
}

// Read by d1_hranice.js: the guard refuses to hand out the database when
// this file did not run (an import dropped by a bundler, a copy without it).
export const ZAMCENO = kryptoZamceno;
