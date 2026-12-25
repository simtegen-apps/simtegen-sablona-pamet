import "../zamek.js";
// simtegen-hranice — ze šablony, NEUPRAVOVAT V PRODUKTU (stavba ho obnoví).
//
// The first code of every request. hraniceD1 takes the database binding out
// of env and leaves a guard in its place (d1_hranice.js), and finds who is
// signed in (context.data.uzivatel for the product, uzivatelSablony for the
// template's own routes), then the product's own root middleware runs —
// middleware_produktu.js, which is the product's to change (a workshop's
// context, its own fences). Here and not
// in the product's file, because whatever runs before the guard holds the
// real binding; and here and not in functions/api/_middleware.js, because
// this file runs before that one.
//
// The product's onRequest may be one function or a list (Pages runs a list
// in order). Method-specific exports (onRequestPost…) are not passed on:
// CI asks middleware_produktu.js for onRequest only.

import { hraniceD1 } from "../d1_hranice.js";
import { onRequest as produktu } from "../middleware_produktu.js";

export const onRequest = [hraniceD1].concat(produktu);
