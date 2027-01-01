// The product's root middleware — the product's own file (seeded once from
// the template, then changed as the product needs). functions/_middleware.js
// (the template's) runs it right after the database guard, for every
// request; export onRequest only (one function, or a list Pages runs in
// order).
//
// Who is signed in: the template's guard has already read the session
// cookie and put the account into context.data.uzivatel (one query, the
// one this file used to run). Handlers read it from there; this file may
// add to it (a workshop's context, a role). What it says is the product's
// own view — the template's account routes (deletion, language, AI, Google
// Play) take the account from the template itself.
//
// The subscription state rides along (context.data.predplatne): one extra
// query per API call, so a product route can gate with vyzadujPredplatne()
// and /api/ja can show it, without either re-deriving the rules.

import { stavPredplatneho } from "./predplatne.js";

export async function onRequest(context) {
  const uzivatel = context.data.uzivatel;
  context.data.predplatne = uzivatel
    ? await stavPredplatneho(context.env, uzivatel)
    : null;
  return context.next();
}
