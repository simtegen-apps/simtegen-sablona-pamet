import "../../zamek.js";
import { databazeSablony, uzivatelSablony } from "../../d1_hranice.js";
// simtegen-jazyk — ze šablony, NEUPRAVOVAT V PRODUKTU (stavba ho obnoví).
//
// POST /api/jazyk {jazyk} — the language the customer uses the app in,
// remembered on the account (migration 0950), so the mails the firm sends
// later (trial end, renewal, an answer to a report — upominky.py) come in
// it. web/simtegen.js calls it only when the page's language differs from
// the account's (X-SimteGen-Jazyk-Uctu on /api/ja): the customer switched
// in Účet, or the account was made before the language was remembered.

import { json } from "../../spolecne.js";
import { JAZYKY_SABLONY, jazykyZeStranky } from "../../ochrana.js";

// Czech and English as ever; another language only when the product's page
// declares it — the server has its words before it is switched on, and an
// account must not get mails in a language the app does not speak.
async function umi(context, jazyk) {
  if (jazyk === "cs" || jazyk === "en") return true;
  if (!JAZYKY_SABLONY.includes(jazyk)) return false;
  try {
    const stranka = await context.env.ASSETS.fetch(new URL("/", context.request.url));
    return stranka.ok && jazykyZeStranky(await stranka.text()).includes(jazyk);
  } catch {
    return false;
  }
}

export async function onRequestPost(context) {
  const { request, env } = context;
  const uzivatel = uzivatelSablony(context);
  if (!uzivatel) return json({ chyba: "Nejste přihlášeni.", kod: "neprihlasen" }, 401);
  let telo;
  try {
    telo = await request.json();
  } catch {
    return json({ chyba: "Tělo požadavku musí být JSON.", kod: "format" }, 400);
  }
  const jazyk = String((telo && telo.jazyk) || "");
  if (!(await umi(context, jazyk))) return json({ chyba: "Tenhle jazyk aplikace neumí.", kod: "jazyk" }, 422);
  await databazeSablony(env).prepare("UPDATE uzivatele SET jazyk = ? WHERE id = ?").bind(jazyk, uzivatel.id).run();
  return json({ jazyk });
}
