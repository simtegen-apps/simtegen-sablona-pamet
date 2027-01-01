import "../../zamek.js";
// POST /api/k-fakturaci — the subscription orders waiting for an invoice.
// Infrastruktura šablony (NEUPRAVOVAT V PRODUKTU): stavitel soubor při každé
// stavbě obnoví.
//
// Why: the firm (SimteGen on its own machine) numbers and dispatches every
// invoice, so it must learn that an order was placed. Until 12/2026 the
// order endpoint told it through an issue in the product's repository —
// public, in plain text, and not what the privacy policy says GitHub is for
// (encrypted support reports only). Now the firm asks here, and the answer
// goes to nobody else.
//
// What keeps this endpoint harmless:
//   - it answers with the order's number, months and the price-list item
//     only: no account, no e-mail, no billing details, no price — the
//     Faktura workflow reads those from this database itself;
//   - only orders still waiting (stav 'nova') from the last DNU days: an old
//     order the owner settled by hand must not be invoiced a second time
//     because the firm saw it only now;
//   - the firm's own accounts (@ukazka.invalid: the check account, demo
//     accounts) are left out — an invoice to them could never be paid and
//     would use up a number in the firm's one series;
//   - the request is signed by the key that lives only on the firm's machine
//     (RSASSA-PKCS1-v1_5 / SHA-256, verified with KLIC_ODPOVEDI in
//     schranka_klic.js — the public half, nothing secret on Cloudflare); the
//     signed text names its purpose, so no other signed request of the firm
//     passes as this one, and the other way round;
//   - it names this product and a time: valid PLATNOST_S seconds back and
//     at most BUDOUCNOST_S ahead (clock skew), never longer;
//   - it reads, never writes. A product whose "objednavky" is something else
//     (a booking calendar) has no such columns: the query fails and the
//     answer is "not here" (404), never a crash.
// Same text is built by SimteGen's schranka.zprava_objednavek().

import * as klice from "../../schranka_klic.js";
import { json, ted } from "../../spolecne.js";

const PLATNOST_S = 120;
const BUDOUCNOST_S = 30;
const DEN_S = 86400;
const DNU = 14;
const NEJVYS = 50;
const FIRMA = "%@ukazka.invalid";

function bajty(base64) {
  const s = atob(base64);
  const out = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
  return out;
}

export function zprava({ repo, cas }) {
  return new TextEncoder().encode(`k-fakturaci\nrepo=${repo}\ncas=${cas}`);
}

async function podpisSedi(telo) {
  try {
    const klic = await crypto.subtle.importKey(
      "jwk", klice.KLIC_ODPOVEDI, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"],
    );
    return await crypto.subtle.verify("RSASSA-PKCS1-v1_5", klic, bajty(telo.podpis), zprava(telo));
  } catch {
    return false;
  }
}

// The price-list item as the order stored it: an id from web/cenik.json, or
// — in a product from before 11/2026 — the customer's own name of it, which
// the firm only ever matches against the approved names. Printable, short.
function varianta(v) {
  if (typeof v !== "string") return "";
  return v.replace(/[\p{Cc}\p{Cf}]/gu, " ").replace(/\s+/g, " ").trim().slice(0, 80);
}

export async function onRequestPost(context) {
  const { request, env } = context;
  // 404, not 503: the UAT check counts any 5xx as a crash of the endpoint,
  // and a product built before the answer key simply has nothing to say.
  if (!klice.KLIC_ODPOVEDI || !env.GITHUB_REPO) {
    return json({ chyba: "Objednávky k fakturaci tu nejsou zapnuté." }, 404);
  }
  let telo;
  try {
    telo = await request.json();
  } catch {
    return json({ chyba: "Neplatný požadavek." }, 400);
  }
  const { repo, cas, podpis } = telo || {};
  if (typeof repo !== "string" || !Number.isInteger(cas) || typeof podpis !== "string") {
    return json({ chyba: "Neplatný požadavek." }, 400);
  }
  if (repo.toLowerCase() !== String(env.GITHUB_REPO).toLowerCase()) {
    return json({ chyba: "Požadavek patří jinému produktu." }, 403);
  }
  const t = ted();
  if (t - cas > PLATNOST_S || cas - t > BUDOUCNOST_S) return json({ chyba: "Podpis je mimo čas." }, 403);
  if (!(await podpisSedi(telo))) return json({ chyba: "Podpis nesedí." }, 403);

  let radky;
  try {
    // mimo-uzivatele: the firm's own list of orders to invoice — number, months and item only
    const vysledek = await env.DB.prepare(
      "SELECT o.id, o.mesice, o.varianta FROM objednavky o JOIN uzivatele u ON u.id = o.uzivatel_id " +
      "WHERE o.stav = 'nova' AND o.vytvoreno > ? AND u.email NOT LIKE ? ORDER BY o.id LIMIT ?"
    ).bind(t - DEN_S * DNU, FIRMA, NEJVYS).all();
    radky = vysledek.results || [];
  } catch {
    return json({ chyba: "Objednávky předplatného tu nejsou." }, 404);
  }
  const objednavky = [];
  for (const r of radky) {
    const id = Number(r.id);
    const mesice = Number(r.mesice);
    if (!Number.isInteger(id) || id <= 0 || !Number.isInteger(mesice)) continue;
    objednavky.push({ id, mesice, varianta: varianta(r.varianta) });
  }
  return json({ objednavky }, 200, { "Cache-Control": "no-store" });
}
