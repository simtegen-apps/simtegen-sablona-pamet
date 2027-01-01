"""Bezpečnostní kontrola kódu produktu — infrastruktura šablony.

NEUPRAVOVAT V PRODUKTU: stavitel tenhle soubor při každé stavbě obnoví ze
šablony; volá ho kontrola_manifestu.py, takže běží v CI každého produktu.

Why deterministic rules before any model looks: the holes that matter in a
small app with accounts are few and mechanical — an endpoint that forgets
to ask who is calling, SQL glued together from input, a query on customer
data that does not filter by the customer, HTML built from data, a key
pasted into the code. Each is a pattern a regex finds every time, and a
model reviewer finds only on a good day. The model review (recenzent's
security pass) is for what patterns cannot see.

The rules, in order:
- every exported handler outside the public list that reaches data checks
  the signed-in user itself (or through a helper that does) — a guard in
  one handler of a file does not cover its neighbour;
- a public endpoint of the product only reads (writes are the template's);
- SQL goes through prepare("literal").bind(...) — no variables, no ${};
- every query on a table with uzivatel_id is tied to one account
  (uzivatel_id = ? joined by AND, in each part of the statement), and the
  value bound for it does not come from the request;
- accounts, sessions, login links, subscriptions and payments are written
  only by the template's own files (a product endpoint that extends its
  caller's subscription passes every other rule);
- no raw DB.exec(), no innerHTML/eval/document.write with data;
- no keys or tokens in the repository;
- server code imports only files of the repository itself (no absolute
  path, drive letter, file: URL, "../" out of it, or any escape the
  bundler would decode) — the bundler reads whatever a specifier names;
- functions/ holds only .js/.mjs (and .json data), routes only under api/,
  and there is no web/_worker.js — anything else is code wrangler serves
  and these rules never read;
- server code calls only names it declares or imports (or a JS/Workers
  global) — an undeclared one is a ReferenceError the first time it runs;
- web/_headers carries the Content-Security-Policy (memory template);
- reports leave only encrypted (through schranka_sifra.js);
- the server calls out only to the services named in the manifest.

Run alone:  python bezpecnostni_kontrola.py
"""

from __future__ import annotations

import bisect
import json
import os
import re
import sys
from pathlib import Path

# Endpoints of the template that are public by design: logging in cannot
# require being logged in. A product adds its own through the manifest
# (verejna_api: [{"soubor": "...", "proc": "..."}]) — visible, reasoned, and
# in front of the reviewer, never a silent exception.
VEREJNA_API_SABLONY = {"functions/api/prihlaseni.js", "functions/api/overeni.js",
                       "functions/api/odhlaseni.js", "functions/api/navsteva.js",
                       # Script errors, counted (P9): a tally like navsteva —
                       # the login screen breaks too, no session to ask for.
                       "functions/api/chyba-stranky.js",
                       "functions/api/nahlasit.js",
                       # The visitor's country for the default currency
                       # (Jazyky a měny): Cloudflare's own two letters back to
                       # the same page, nothing read, nothing stored.
                       "functions/api/prostredi.js",
                       # The firm's answer to a report (SimteGen, odpovedi.py): no
                       # session — a signature of the answer key, verified inside.
                       "functions/api/schranka-odpoved.js",
                       # The firm's check account after a deploy (SimteGen,
                       # overeni.py): no session — a signature of the answer
                       # key, and it can only ever open the one fixed account.
                       "functions/api/kontrolni-prihlaseni.js", "functions/api/provoz.js",  # same signature, counts only
                       # The orders waiting for an invoice (SimteGen, schranka.py): the
                       # same signature, number, months and item only; it reads.
                       "functions/api/k-fakturaci.js",
                       # Vyzkoušet ukázku (module play, SimteGen): a throwaway
                       # demo account — the reviewer and the visitor have none.
                       "functions/api/ukazka.js",
                       # The AI gateway's relay (module ai, SimteGen): the mini PC's
                       # signed order passes through unchanged — the gateway
                       # verifies the signature; nothing is stored here.
                       "functions/api/ai-stav.js",
                       # How AI features are used (module ai): counts only,
                       # signed by the answer key like provoz.js; it reads.
                       "functions/api/ai/souhrn.js",
                       # Where customers come from: wraps /api/* after the
                       # product's own handler, never answers by itself.
                       "functions/api/_middleware.js"}

# Public endpoints that may accept a write from a stranger: the template's
# own, and the firm web's "Co vás trápí?" form (web_firmy/, written by
# SimteGen, never by the builder; still declared in that repo's
# verejna_api with its reason). Any other public endpoint only reads.
VEREJNE_ZAPISY = VEREJNA_API_SABLONY | {"functions/api/podnet.js"}

# Security plumbing of the template, queried by token or expiry, not by
# customer — the uzivatel_id rule is about customer data.
ZAKLADNI_TABULKY = {"uzivatele", "prihlasovaci_odkazy", "relace"}

# Template files that build SQL identifiers from the database's own catalogue
# (export and delete over every table with uzivatel_id). Only there, and only
# as a quoted identifier "${...}", is interpolation allowed.
IDENTIFIKATORY_SMI = {"spolecne.js", "functions/api/ucet/export.js",
                      "functions/api/ucet/smazat.js", "functions/api/ukazka.js",
                      # Sample data: snapshot and removal over the same catalogue.
                      "functions/api/ukazka-uctu.js"}

# The template's own routes ask the guard (d1_hranice.js uzivatelSablony).
_STRAZ = re.compile(r"!\s*(?:context\.)?(?:data\.)?uzivatel\b|!\s*uzivatelSablony\s*\(|vyzadujUzivatele\s*\("
                    r"|vyzadujPredplatne\s*\(")

# Tables a product endpoint never writes: who is logged in (relace,
# prihlasovaci_odkazy), who an account is (uzivatele — the e-mail is the
# identity) and what was paid for (predplatne, platby; the order's stav in
# the subscription-orders table is set only by the payment workflow). The
# other rules cannot tell a write here from any customer data: it is
# filtered by the caller's own uzivatel_id, and yet it is not his to set.
CHRANENE_TABULKY = {"predplatne", "platby", "relace", "prihlasovaci_odkazy", "uzivatele",
                    # The AI module's: whether the account switched AI on,
                    # how much credit it used, how a feature is used. A
                    # product that counts credits itself bypasses the
                    # module's rules (build 23, 3. 12. 2026: a reservation in
                    # the product's middleware let grace-period accounts and
                    # parallel requests through). Who may use AI is the
                    # product's: context.data.ai_smi = false.
                    "ai_ucty", "ai_kredity", "ai_pouziti",
                    # Which mail an account got: the reminders and, as
                    # pravni_<document>_<version>, the notice of a legal
                    # change — a product that wrote that row would mark its
                    # customers as told without telling them, and the new
                    # terms would take over unannounced. The kind can be
                    # built any way at run time ("prav" + "ni_", a join, SQL
                    # ||, the request), so the table is guarded, not the
                    # word (the review of #419, round 5, N4).
                    "upominky"}

# The template's files that do write them — and only these tables there.
# The login and logout endpoints are seeded once and stay product files,
# so a change to them is in the diff the reviewer reads.
CHRANENE_SMI = {
    "functions/api/overeni.js": {"prihlasovaci_odkazy", "uzivatele", "relace"},
    "functions/api/prihlaseni.js": {"prihlasovaci_odkazy"},
    "functions/api/odhlaseni.js": {"relace"},
    "functions/api/kontrolni-prihlaseni.js": {"uzivatele", "relace"},
    "functions/api/ucet/smazat.js": {"prihlasovaci_odkazy", "uzivatele", "relace"},
    "functions/api/_middleware.js": {"prihlasovaci_odkazy", "uzivatele", "relace"},
    # Module play (SimteGen): the demo account and the Play purchases.
    "functions/api/ukazka.js": {"uzivatele", "relace", "predplatne"},
    "play_nakupy.js": {"predplatne", "platby",
                       # The rating request, once per account (odlozeno_/hodnoceni_).
                       "upominky"},
    # Why customers leave: the answered period (odchod_<period end>).
    "functions/api/odchod.js": {"upominky"},
    # Module ai (SimteGen): the only writer of its tables.
    "ai.js": {"ai_ucty", "ai_kredity", "ai_pouziti"},
}

# The same line, held at run time (d1_hranice.js): the template's root
# middleware swaps env.DB for a guard before any product code gets the
# request, and the guard refuses a write into the tables above (and any
# touch of the schema and migration catalogues). The text rules here read
# what a file says; the guard sees what it actually sends, however it was
# assembled. These three files ARE the boundary, so they are exempt from the
# rules about SQL and the env (they handle the raw binding on purpose) —
# by name here, by content in kontroly_ze_sablony, which also refuses a
# product with a database where any of them is missing or not the template's.
HRANICE_SABLONY = {"zamek.js", "d1_hranice.js", "functions/_middleware.js"}

# Who may import d1_hranice.js and so reach the unguarded binding
# (databazeSablony): the template's own writers of the tables above, and the
# boundary itself. Any other file that imports it — or names the function —
# is refused: the product writes through env.DB only.
SUROVA_D1_SMI = {
    "functions/api/_middleware.js", "functions/api/jazyk.js", "functions/api/odchod.js",
    "functions/api/ucet/smazat.js", "functions/api/ukazka.js", "play_nakupy.js", "ai.js",
}

# The template's routes that call those writers (ai.js, play_nakupy.js)
# for the account in context.data. A writer acts for the account its caller
# names, so calling one is the template's alone. Together with the two sets
# above these are the only files that may import a writer or anything
# under functions/ — and, in kontroly_ze_sablony, only with the current
# template's content. They take the signed-in account from d1_hranice.js
# (uzivatelSablony), never from context.data.uzivatel, which the product's
# middleware sets (_ZE_DAT_PRODUKTU).
SABLONA_VOLA = {
    "functions/api/ai/mereni.js", "functions/api/ai/nahlasit.js", "functions/api/ai/nastaveni.js",
    "functions/api/ai/navrh.js", "functions/api/ai/souhrn.js", "functions/api/play.js",
    "functions/api/ucet/_middleware.js",
}

# What those files may take from modules that are not
# among them. The template's infrastructure modules — refreshed from the
# template after every build, so a builder's edit never reaches a PR — they
# may import whole. From the product's own modules only names that shape a
# response and never reach SQL or decide a write: spolecne.js stays the
# product's (the refresh leaves it alone), and a table name or a clock from
# it once went straight into the template's DELETE with the real binding
# (revision of #449, round 2). Time, tokens and the tables of an account
# come from d1_hranice.js instead. schranka_klic.js is SimteGen's public
# keys, written by the build; functions/api/overeni.js is the product's own
# login endpoint, asked only whether it has a POST handler.
MODULY_SABLONY = {"ochrana.js", "email_obal.js", "schranka_sifra.js", "functions/api/ukazka-uctu.js"}
Z_PRODUKTU_SMI = {
    "spolecne.js": {"json", "cookieHlavicka", "jmenoRelace", "ctiCookie", "RELACE_COOKIE"},
    "schranka_klic.js": {"*", "KLIC_SCHRANKY", "KLIC_ODPOVEDI"},
    "functions/api/overeni.js": {"*"},
}

# A justified exception to the uzivatel_id rule, written right at the query
# (on the prepare line or in the comment block directly above it):
#   // mimo-uzivatele: členství v cizí dílně se maže podle e-mailu
# Team membership keyed by e-mail is the first real case. The reason travels
# with the code, so the security review reads it instead of a silent pass.
# Only the one statement under it — a comment once covered every query in
# the five lines below, so one reason could carry a second, unrelated query.
# Every exception is counted in the report.
_VYJIMKA = re.compile(r"mimo-uzivatele:\s*\S.{4,}")

# Built from pieces so this file does not trip its own scan.
_TAJEMSTVI = [
    ("Stripe klíč", re.compile("sk_" + r"(?:live|test)_[0-9A-Za-z]{16,}")),
    ("GitHub token", re.compile("gh" + r"[pousr]_[0-9A-Za-z]{30,}|github" + r"_pat_[0-9A-Za-z_]{30,}")),
    ("Resend klíč", re.compile(r"\bre" + r"_[0-9A-Za-z]{8,}_[0-9A-Za-z]{16,}")),
    ("AWS klíč", re.compile("AK" + r"IA[0-9A-Z]{16}")),
    ("Slack token", re.compile("xo" + r"x[abprs]-[0-9A-Za-z-]{10,}")),
    ("Google klíč", re.compile("AI" + r"za[0-9A-Za-z_-]{35}")),
    ("soukromý klíč", re.compile("-----BEGIN " + r"(?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("Cloudflare/obecný token v přiřazení", re.compile(
        r"(?i)\b(?:api[_-]?key|secret|token|heslo|password)\b\s*[:=]\s*[\"'][0-9A-Za-z_\-]{24,}[\"']")),
]
_TEXTOVE = {".js", ".mjs", ".html", ".css", ".json", ".toml", ".sql", ".md", ".txt", ".py",
            ".yml", ".yaml", ".sablona", ".webmanifest"}
_PRESKOCIT_ADRESARE = {".git", "node_modules", "__pycache__", ".wrangler"}
# The folders of a Pages project: everything in them is deployed, whatever
# its folder is called, so everything in them is read.
_NASAZUJE_SE = {"functions", "web", "db"}

_CSP_NUTNE = ("default-src 'self'", "connect-src 'self'", "object-src 'none'",
              "frame-ancestors 'none'", "base-uri 'self'", "form-action 'self'")
# connect-src: our own /api/ and the one address Chrome checks the Play
# Billing payment method against (without it no in-app purchase can even
# start — 19. 11. 2026). An exact path, not the domain; anything else there
# is a door for a smuggled script to send data out.
_CONNECT_POVOLENE = {"'self'", "https://play.google.com/billing"}
# The rest of the set (header, what its value must contain). Both templates
# and the firm's web carry them; a product without a database has no
# accounts, but its pages still run scripts and send the report form.
_HLAVICKY_NUTNE = (("Strict-Transport-Security", "max-age=31536000"), ("X-Content-Type-Options", "nosniff"),
                   ("Referrer-Policy", ""), ("Permissions-Policy", ""))


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _radek(text: str, pozice: int) -> int:
    return text.count("\n", 0, pozice) + 1


def _preskocit_soubor(root: Path, path: Path) -> bool:
    """A tool's own folder (git, an installed package, a cache) beside the
    project. Inside the folders that are deployed nothing is skipped."""
    casti = path.relative_to(root).parts
    return casti[0] not in _NASAZUJE_SE and bool(set(casti) & _PRESKOCIT_ADRESARE)


def _soubory(root: Path, kde: Path, pripony: tuple[str, ...]):
    if not kde.exists():
        return
    for path in sorted(kde.rglob("*")):
        if path.is_file() and path.suffix.lower() in pripony and not _preskocit_soubor(root, path):
            yield path


# --- JavaScript structure ------------------------------------------------------
# Rules about "this handler" need to know where a function ends. A brace
# counter over raw text is fooled by a quote or brace inside a string, a
# comment or a regex literal, so code is first masked: comments, string and
# regex contents and the static parts of template literals become spaces
# (offsets and newlines kept), ${…} inside templates stays code.

_REGEX_PO = set("(,=:[!&|?{};+-*%<>~^")
_REGEX_PO_SLOVE = {"return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void",
                   "throw", "yield", "await", "instanceof", "extends", "default"}
# A "(" after one of these opens a statement's head: what follows its ")"
# is a statement, where "/" starts a regex — after any other ")" it divides.
_HLAVICKY = {"if", "while", "for", "with"}


_KONEC_RADKU = re.compile("[\n\r\u2028\u2029]")


def _maska(text: str) -> str:
    return _rozbor(text)[0]


def _rozbor(text: str) -> tuple[str, dict[int, int], list[tuple[int, str]]]:
    """(mask, regexy, nejasne). regexy: start -> end (past the flags) of
    every regex literal — the one receiver whose .exec is not D1's.
    nejasne: (position, "lomitko" | "jsx") where telling division from a
    regex, or "<" from JSX, takes a parser: a "/" right after "}" (a block
    ends there, or an object literal does) and "<" where an expression
    starts. Read either way, the other reading hides the code behind it
    from every rule below, so the callers refuse the spot instead of
    guessing (revision of #443). The rest of JavaScript's "/" is decided
    here as the language decides it: after ")" by what opened it, after
    "++"/"--" and after a keyword used as a property name it divides,
    after "..." it starts a regex."""
    out = list(text)
    n = len(text)
    regexy: dict[int, int] = {}
    nejasne: list[tuple[int, str]] = []

    def prazdne(a: int, b: int) -> None:
        for k in range(a, min(b, n)):
            if out[k] != "\n":
                out[k] = " "

    sablony: list[int] = []  # open ${ … } depth per template literal level
    zavorky: list[str] = []  # per open "(": the statement keyword before it, or ""
    pred = ""
    i = 0
    if text.startswith("#!"):
        # A hashbang is a comment to the end of its line; read as code, a
        # backtick in it opened a template the mask carried across lines.
        konec = _KONEC_RADKU.search(text)
        i = n if konec is None else konec.start()
        prazdne(0, i)
    while i < n:
        ch = text[i]
        if text.startswith("//", i):
            # U+2028/2029 and a lone CR end a line comment in JavaScript too:
            # stopping only at "\n" masked the code after one as comment.
            konec = _KONEC_RADKU.search(text, i)
            j = n if konec is None else konec.start()
            prazdne(i, j)
            i = j
            continue
        if ch == "\ufeff":
            # White space to JavaScript (and esbuild), not to Python's \s:
            # left as is, `import<U+FEFF>(` matched no pattern below.
            out[i] = " "
            i += 1
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            prazdne(i, j)
            i = j
            continue
        if ch in "\"'":
            j = i + 1
            while j < n and text[j] != ch and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            prazdne(i + 1, j)
            i, pred = j + 1, "a"
            continue
        if ch == "`" or (ch == "}" and sablony and sablony[-1] == 0):
            if ch == "}":
                sablony.pop()
            j = i + 1
            while j < n and text[j] != "`" and not text.startswith("${", j):
                j += 2 if text[j] == "\\" else 1
            prazdne(i + 1, j)
            if j < n and text[j] == "`":
                i, pred = j + 1, "a"
            else:
                sablony.append(0)
                i, pred = j + 2, "("
            continue
        vyraz = pred == "" or pred in _REGEX_PO or pred in _REGEX_PO_SLOVE  # an expression may start here
        if ch == "/" and (vyraz or pred == "}"):
            if pred == "}":
                nejasne.append((i, "lomitko"))
            j, trida = i + 1, False
            while j < n and text[j] != "\n":
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == "[":
                    trida = True
                elif text[j] == "]":
                    trida = False
                elif text[j] == "/" and not trida:
                    break
                j += 1
            prazdne(i + 1, j)
            k = j + 1
            while k < n and (text[k].isalnum() or text[k] in "_$"):
                k += 1
            regexy[i] = k
            i, pred = k, "a"
            continue
        if ch == "<" and vyraz and text[i - 1:i] != "<" and i + 1 < n and (text[i + 1].isalpha()
                                                                          or text[i + 1] in ">_$"):
            nejasne.append((i, "jsx"))
        if text.startswith("...", i):
            i, pred = i + 3, "("
            continue
        if text.startswith(("++", "--"), i):
            i, pred = i + 2, "a"
            continue
        if ch.isalnum() or ch in "_$":
            j = i
            while j < n and (text[j].isalnum() or text[j] in "_$"):
                j += 1
            slovo = text[i:j]
            # A keyword after "." is a property name; "of" is a keyword only
            # in the head of a for loop (anywhere else it may name a variable).
            if pred == "." or (slovo == "of" and not (zavorky and zavorky[-1] == "for")):
                slovo = "a"
            i, pred = j, slovo
            continue
        if ch == "(":
            zavorky.append(pred if pred in _HLAVICKY else "")
        elif ch == ")":
            hlavicka = zavorky.pop() if zavorky else ""
            i, pred = i + 1, ("(" if hlavicka else ")")
            continue
        if sablony and ch == "{":
            sablony[-1] += 1
        elif sablony and ch == "}":
            sablony[-1] -= 1
        if not ch.isspace():
            pred = ch
        i += 1
    return "".join(out), regexy, nejasne


def _par(maska: str, start: int) -> int:
    """Index just past the bracket closing the one at maska[start]."""
    otevri = maska[start]
    zavri = {"{": "}", "(": ")", "[": "]"}[otevri]
    hloubka = 0
    for i in range(start, len(maska)):
        if maska[i] == otevri:
            hloubka += 1
        elif maska[i] == zavri:
            hloubka -= 1
            if hloubka == 0:
                return i + 1
    return len(maska)


_FUNKCE = re.compile(r"\b(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\("
                     r"|\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?"
                     r"(?:function\b[^(]*\(|\(|[A-Za-z_$][\w$]*\s*=>)")


def _funkce(maska: str) -> list[tuple[str, int, int]]:
    """Every named function of a file: (name, start, end of its body in the
    mask), each declaration on its own — a name may be declared twice, in
    two blocks. An arrow function with an expression body ends at the first
    ';' or newline at depth zero — enough for "does it call X"."""
    vysledek: list[tuple[str, int, int]] = []
    for m in _FUNKCE.finditer(maska):
        jmeno = m.group(1) or m.group(2)
        i = m.end() - 1
        if maska[i] == "(":
            i = _par(maska, i)
        else:
            i = m.end()
        sipka = re.match(r"\s*(?:=>\s*)?", maska[i:])
        i += sipka.end()
        if i < len(maska) and maska[i] == "{":
            vysledek.append((jmeno, i, _par(maska, i)))
            continue
        konec = i
        hloubka = 0
        while konec < len(maska):
            c = maska[konec]
            if c in "([{":
                hloubka += 1
            elif c in ")]}":
                if hloubka == 0:
                    break
                hloubka -= 1
            elif c in ";\n" and hloubka == 0:
                break
            konec += 1
        vysledek.append((jmeno, i, konec))
    return vysledek


_JMENO_HANDLERU = re.compile(r"(?<![\w$])onRequest\w*")
_VOLANI_HANDLERU = re.compile(r"(?<![\w$.])(onRequest\w*)\s*\(")
_HANDLER_FUNKCE = re.compile(r"(?<![\w$.])export\s+(?:async\s+)?function\s+(onRequest\w*)\s*\(")
_HANDLER_KONSTANTA = re.compile(r"(?<![\w$.])export\s+const\s+(onRequest\w*)\s*=\s*(?:async\s+)?"
                                r"(?:function\b[^(;]*\(|\(|[A-Za-z_$][\w$]*\s*=>)")
_ZAPISOVE = re.compile(r"^onRequest(?:Post|Put|Patch|Delete)?$")
_SIPKA = re.compile(r"\s*=>")


def _handlery(maska: str) -> tuple[dict[str, tuple[int, int, set[str]]], list[int]]:
    """({exported Pages handler: (start, end of its body, names of its
    parameters)}, positions this cannot read). A handler is read where it is
    exported — `export async function onRequestGet(…)` or `export const
    onRequestGet = (…) => …` — so what is judged is what Pages runs. Any
    other mention of such a name (an export list, a middleware array, a
    value from elsewhere) is a position to report, not to guess about."""
    handlery: dict[str, tuple[int, int, set[str]]] = {}
    prectene: set[int] = set()
    tela = {od_deklarace: (od, do) for od_deklarace, od, do in _tela(maska)}
    for vzor in (_HANDLER_FUNKCE, _HANDLER_KONSTANTA):
        for m in vzor.finditer(maska):
            if maska[m.end() - 1] == "(":
                konec = _par(maska, m.end() - 1)
                if vzor is _HANDLER_KONSTANTA and "function" not in m.group(0) and not _SIPKA.match(maska, konec):
                    continue
                parametry = maska[m.end():konec - 1]
            else:
                parametry = m.group(0).rsplit("=", 2)[1]
            telo = tela.get(m.end())
            if telo is None or m.group(1) in handlery:
                continue
            handlery[m.group(1)] = (*telo, set(re.findall(r"[A-Za-z_$][\w$]*", parametry)))
            prectene.add(m.start(1))
    # A handler of this file called by name is read (_zkontroluj_pristup).
    prectene |= {m.start(1) for m in _VOLANI_HANDLERU.finditer(maska) if m.group(1) in handlery
                 and not re.search(r"(?:\bfunction\s*\*?|\.)\s*$", maska[max(0, m.start() - 40):m.start()])}
    necitelne = [m.start() for m in _JMENO_HANDLERU.finditer(maska)
                 if m.start() not in prectene and not maska[:m.start()].rstrip().endswith(".")]
    necitelne += [m.start() for m in _VYVOZ_VSEHO.finditer(maska)]
    necitelne += [m.start() for m in _VYVOZ_TEXTEM.finditer(maska)]
    return handlery, sorted(necitelne)


def _tela(maska: str) -> list[tuple[int, int, int]]:
    """(end of the declaration's head, start, end of the body) per function."""
    hlavy = [m.end() for m in _FUNKCE.finditer(maska)]
    return [(hlava, od, do) for hlava, (_, od, do) in zip(hlavy, _funkce(maska))]


_IMPORT = re.compile(r"\bimport\s*\{([^}]*)\}\s*from\s*[\"'](\.{1,2}/[^\"']+)[\"']")


def _strazci(root: Path, path: Path, text: str, maska: str, funkce: list[tuple[str, int, int]],
             _hloubka: int = 0) -> set[str]:
    """Names (as used in this file) of functions that check the signed-in
    user: local ones whose body has the guard or calls one that has, and
    ones imported from the product's own files that do the same there. A
    name declared more than once checks only when each declaration does. A
    handler is no helper: one that calls it is judged in _zkontroluj_pristup."""
    strazci: set[str] = set()
    if _hloubka < 2:
        for m in _IMPORT.finditer(text):
            if maska[m.start():m.start() + 6] != "import":
                continue  # an import inside a comment or string
            cil = (path.parent / m.group(2)).resolve()
            try:
                cil.relative_to(root.resolve())
                cizi = cil.read_text(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                continue
            cizi_maska = _maska(cizi)
            jejich = _strazci(root, cil, cizi, cizi_maska, _funkce(cizi_maska), _hloubka + 1)
            for polozka in m.group(1).split(","):
                casti = polozka.split()
                if casti and casti[0] in jejich:
                    strazci.add(casti[-1])
    tela: dict[str, list[str]] = {}
    for jmeno, od, do in funkce:
        tela.setdefault(jmeno, []).append(maska[od:do])
    strazci -= set(tela)  # a local declaration hides the imported one
    zmena = True
    while zmena:
        zmena = False
        for jmeno, kusy in tela.items():
            if jmeno in strazci or _JMENO_HANDLERU.match(jmeno):
                continue
            if all(_STRAZ.search(telo) or any(re.search(rf"\b{re.escape(s)}\s*\(", telo) for s in strazci)
                   for telo in kusy):
                strazci.add(jmeno)
                zmena = True
    return strazci


# --- SQL in prepare(...) -----------------------------------------------------

def _argument(text: str, start: int) -> tuple[str, int]:
    """The first argument of a call whose '(' is at text[start-1]: up to the
    first top-level ',' or the closing ')', with strings and ${} respected."""
    i, hloubka = start, 0
    while i < len(text):
        ch = text[i]
        if ch in "\"'":
            konec = i + 1
            while konec < len(text) and text[konec] != ch:
                konec += 2 if text[konec] == "\\" else 1
            i = konec + 1
            continue
        if ch == "`":
            i += 1
            while i < len(text) and text[i] != "`":
                if text[i] == "\\":
                    i += 2
                    continue
                if text.startswith("${", i):
                    vnoreni, i = 1, i + 2
                    while i < len(text) and vnoreni:
                        vnoreni += {"{": 1, "}": -1}.get(text[i], 0)
                        i += 1
                    continue
                i += 1
            i += 1
            continue
        if ch in "([{":
            hloubka += 1
        elif ch in ")]}":
            if hloubka == 0:
                return text[start:i], i
            hloubka -= 1
        elif ch == "," and hloubka == 0:
            return text[start:i], i
        i += 1
    return text[start:], len(text)


# Unambiguous alternatives: "$" is either the start of "${…}" or a plain
# character, never both — CodeQL's ReDoS warning (security audit 19. 11. 2026).
_LITERAL = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|\$\{[^}]*\}|\$(?!\{)|[^`\\$])*`', re.S)


_KONSTANTA = re.compile(r"^[A-Z][A-Z0-9_]*$")
# A JS string literal's escapes, as the engine decodes them: SQL is judged
# as the database will receive it, not as the source spells it.
_JS_ESCAPE_TEXT = re.compile(r"\\(?:u\{([0-9A-Fa-f]+)\}|u([0-9A-Fa-f]{4})|x([0-9A-Fa-f]{2})"
                             r"|(\r\n|[\n\r\u2028\u2029])|(.))", re.S)
_JS_ZNAKY = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}


def _js_text(obsah: str) -> str:
    """The content of a JS string literal as the running code holds it."""
    def znak(m: re.Match) -> str:
        kod = m.group(1) or m.group(2) or m.group(3)
        if kod:
            cislo = int(kod, 16)
            return chr(cislo) if cislo <= 0x10FFFF else "\ufffd"
        if m.group(4):
            return ""  # a line continuation
        return _JS_ZNAKY.get(m.group(5), m.group(5))
    return _JS_ESCAPE_TEXT.sub(znak, obsah)


# A helper called with literals only (sqlBezDiakritiky("z.jmeno")) produces
# the same SQL every time — code, not input.
_VOLANI_S_LITERALY = re.compile(
    r"""^\w+\(\s*(?:(?:"[^"]*"|'[^']*'|\d+)\s*(?:,\s*(?:"[^"]*"|'[^']*'|\d+)\s*)*)?\)$""")
_TOKEN = re.compile(r"\x00|[A-Za-z_$][\w$.]*(?:\([^()]*\))?|[^\s()]")


# A name's declaration ends right before it; a list of them starts with one
# of the three words. A "*" is a generator's (function* X), or multiplies.
_PRED_JMENEM = re.compile(r"(?<![\w$.])(?:const|let|var|class|function)$|\*$")
_PRED_CONST = re.compile(r"(?<![\w$.])const$")
_SLOVO_DEKLARACE = re.compile(r"(?<![\w$.])(?:const|let|var)(?![\w$])")
_ZA_PARAMETRY = re.compile(r"\s*(?:=>|\{)")
_ZA_ROVNA_SE = re.compile(r"\s*=(?!=)")
_HODNOTA = re.compile(r"\s*=(?![=>])\s*")
_VYVOZ = re.compile(r"(?<![\w$.])export\s*\{([^{}]*)\}(?:\s*from\s*([\"']))?")
_VYVOZ_CONST = re.compile(r"(?<![\w$.])export\s+const\s+([\w$]+)")
_VYVOZ_VSEHO = re.compile(r"(?<![\w$.])export\s*\*\s*from\s*([\"'])")
# An exported name spelled as a string: the mask blanks what it says.
_VYVOZ_TEXTEM = re.compile(r"(?<![\w$.])export\s*\{[^{}]*[\"']|(?<![\w$.])as\s*[\"']")
_POLOZKA = re.compile(r"([A-Za-z_$][\w$]*)(?:\s+as\s+([A-Za-z_$][\w$]*))?")
# How far a constant is followed and how long a statement is read: far above
# what a product writes, low enough that a few lines doubling a constant over
# and over end as a finding, not as a check that runs for minutes.
_MAX_HLOUBKA = 50
_MAX_SQL = 20_000


def _polozky(vycet: str) -> list[tuple[str, str]]:
    """`a, b as c` of an import or export list -> [(a, a), (b, c)]. An item
    of another shape (a name in quotes) keeps its last word, from nothing."""
    ven = []
    for polozka in filter(None, (p.strip() for p in vycet.split(","))):
        m = _POLOZKA.fullmatch(polozka)
        ven.append((m.group(1), m.group(2) or m.group(1)) if m else ("", polozka.split()[-1]))
    return ven


class _Jmena:
    """What one file does with names, read once: where each word stands,
    which bracket holds it, what is imported and exported."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.maska = maska = _maska(text)
        # Outside strings a backslash only spells a letter of a name (\u0053):
        # such a file may bind or export a name the words below do not show.
        self.citelny = "\\" not in maska
        self.slova: dict[str, list[int]] = {}
        for m in re.finditer(r"[\w$]+", maska):
            self.slova.setdefault(m.group(0), []).append(m.start())
        self._zavorky: list[int] = []  # every bracket…
        self._uvnitr: list[int | None] = []  # …and the innermost one open after it
        self._konce: dict[int, int] = {}
        otevrene: list[int] = []
        for m in re.finditer(r"[()\[\]{}]", maska):
            if m.group(0) in "([{":
                otevrene.append(m.start())
            elif otevrene:
                self._konce[otevrene.pop()] = m.end()
            self._zavorky.append(m.start())
            self._uvnitr.append(otevrene[-1] if otevrene else None)
        self._seznamy: dict[int | None, int] = {}  # bracket -> the first const/let/var right in it
        for m in _SLOVO_DEKLARACE.finditer(maska):
            self._seznamy.setdefault(self.obal(m.start()), m.start())
        self.importy: dict[str, list[tuple[int, str]]] = {}
        for m in _KLAUZULE_IMPORTU.finditer(maska):
            if m.group(1) == "import":
                mimo = re.sub(r"\{[^{}]*\}", " ", m.group(2))  # a default or a namespace: bound, never SQL text
                for puvodni, zde in ([("", s) for s in re.findall(r"[\w$]+", mimo) if s != "as"]
                                     + _polozky("".join(re.findall(r"\{([^{}]*)\}", m.group(2))))):
                    self.importy.setdefault(zde, []).append((m.end() - 1, puvodni))
        self.vyvozy: dict[str, list[tuple[int | None, str, int]]] = {}
        for m in _VYVOZ_CONST.finditer(maska):
            self.vyvozy.setdefault(m.group(1), []).append((None, m.group(1), m.start()))
        for m in _VYVOZ.finditer(maska):
            for puvodni, ven in _polozky(m.group(1)):
                self.vyvozy.setdefault(ven, []).append((m.end() - 1 if m.group(2) else None, puvodni, m.start()))
        self.hvezdy = [(m.end() - 1, m.start()) for m in _VYVOZ_VSEHO.finditer(maska)]
        self.vyvozy_citelne = self.citelny and not _VYVOZ_TEXTEM.search(maska)

    def obal(self, pozice: int) -> int | None:
        """Index of the innermost bracket open at `pozice`, or None."""
        i = bisect.bisect_left(self._zavorky, pozice)
        return self._uvnitr[i - 1] if i else None

    def konec(self, zavorka: int) -> int:
        return self._konce.get(zavorka, len(self.maska))

    def pred(self, pozice: int) -> str:
        """The end of the code before `pozice`, spaces dropped."""
        return self.maska[:pozice].rstrip()[-20:]

    def je_vazba(self, od: int, do: int) -> bool:
        """Whether the name at [od:do] is given a value there — a
        declaration, a parameter, a destructuring, an assignment — and not
        just read. In doubt yes: one binding too many only refuses the
        query (so does a name alone in the head of an `if (…) {`, which a
        method called `if` looks just like)."""
        pred = self.pred(od)
        if (pred.endswith(".") and not pred.endswith("...")) or _ZA_DVOJTECKA.match(self.maska, do):
            return False  # obj.X, { X: … }
        if _PRED_JMENEM.search(pred) or _ZA_ROVNA_SE.match(self.maska, do):
            return True  # const X, function X, X = …, X => …
        if pred.endswith("="):
            return False
        otevri = self.obal(od)
        if pred.endswith(",") and self._seznamy.get(otevri, od) < od:
            return True  # let a, X
        while otevri is not None:
            pred, konec = self.pred(otevri), self.konec(otevri)
            if self.maska[otevri] == "(":
                return bool(_ZA_PARAMETRY.match(self.maska, konec))
            if _PRED_JMENEM.search(pred):
                return True  # const { X } = …, for (const [X] of …)
            if not pred.endswith(("(", "[", ",", ":", "...")):
                return False  # a block, an array, ${X}: no pattern reaches past it
            if _PRIRAZENI_VZORU.match(self.maska, konec):
                return True  # const a = 1, { X } = …
            otevri = self.obal(otevri)
        return False


class _Konstanty:
    """Constants of pure SQL text, looked up the way JavaScript does: the
    file's own declaration, else its import followed to the file it names
    (`a as b` and re-exports too). By name alone, over the whole repository,
    a query was judged by whichever file declared that name last — not by
    the text it sends. A name the file binds more than once (two functions,
    a parameter), one declared in another block, a cycle or an import that
    does not say one file is no known constant, and a query using it is
    refused as a variable."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._soubory: dict[str, _Jmena] = {}
        self._deklarace: dict[tuple[str, str], tuple | None] = {}
        self._hodnoty: dict[tuple[str, str], str | None] = {}
        self._vyvezene: dict[tuple[str, str], str | None] = {}
        self._tabulky_zakazniku: set[str] | None = None

    def v(self, rel: str, pozice: int, _hloubka: int = 0) -> "_Misto":
        """name -> its SQL text or None, for code at `pozice` of file `rel`."""
        return _Misto(self, rel, pozice, _hloubka + 1)

    def pomocna(self, rel: str, jmeno: str, texty: list[str], _videno: frozenset = frozenset()) -> str | None:
        """Why a helper called in SQL is not known code, or None when it is.
        It may shape a piece of an expression (LOWER(…), REPLACE(…)) out of
        text written in the code: its body is found, reads nothing but its
        own names and constants, and none of its text is a part of a
        statement or a table of customers — those belong in the query itself,
        where the other rules read them."""
        if _cast_prikazu(texty, self._cizi_tabulky()):
            return f"{jmeno}(…) dostává kus příkazu — příkaz a tabulky piš přímo do dotazu."
        if (rel, jmeno) in _videno or len(_videno) > _MAX_HLOUBKA:
            return None
        misto = self._kde_je_funkce(rel, jmeno)
        if misto is None:
            return f"pomocnou funkci {jmeno}() kontrola nenašla (jediná deklarace v souboru, nebo import jménem)."
        rel, jmeno, od, do = misto
        s = self._soubor(rel)
        kus = s.maska[od:do]
        vse = _texty(s.text[od:do])
        vlastni = _deklarovana(kus, False) | _V_POMOCNE | {jmeno}
        for m in re.finditer(r"[A-Za-z_$][\w$]*", kus):
            slovo = m.group(0)
            pred = kus[:m.start()].rstrip()
            if slovo in vlastni or (pred.endswith(".") and not pred.endswith("...")):
                continue
            if slovo == "$" and kus.startswith("{", m.end()):
                continue  # ${ of a template
            if _ZA_VOLANI.match(kus, m.end()):
                problem = self.pomocna(rel, slovo, [], _videno | {(misto[0], misto[1])})
                if problem:
                    return problem
                continue
            hodnota = self._pevna_hodnota(rel, slovo)
            if hodnota is None:
                return (f"pomocná funkce {jmeno}() pro SQL používá {slovo} — smí jen svoje parametry a pevné "
                        "konstanty, hodnoty patří do .bind().")
            vse += hodnota
        if _cast_prikazu(vse, self._cizi_tabulky()):
            return f"pomocná funkce {jmeno}() skládá příkaz nebo jméno tabulky — obojí piš přímo do dotazu."
        return None

    def _cizi_tabulky(self) -> set[str]:
        if self._tabulky_zakazniku is None:
            self._tabulky_zakazniku = _tabulky_s_uzivatelem(self._root) | CHRANENE_TABULKY
        return self._tabulky_zakazniku

    def _kde_je_funkce(self, rel: str, jmeno: str) -> tuple[str, str, int, int] | None:
        """(file, name there, start of its parameters, end of its body)."""
        for _ in range(_MAX_HLOUBKA):
            s = self._soubor(rel)
            importy = s.importy.get(jmeno, [])
            vazby = [od for od in s.slova.get(jmeno, []) if s.je_vazba(od, od + len(jmeno))]
            if not s.citelny or len(importy) + len(vazby) != 1:
                return None
            if not importy:
                for m, (_, od, do) in zip(_FUNKCE.finditer(s.maska), _funkce(s.maska)):
                    if vazby[0] in (m.start(1), m.start(2)):
                        return rel, jmeno, vazby[0] + len(jmeno), do
                return None
            uvozovka, puvodni = importy[0]
            cil = self._modul(rel, uvozovka)
            if cil is None or not puvodni:
                return None
            rel, jmeno = cil, puvodni
            s = self._soubor(rel)
            vyvozy = s.vyvozy.get(jmeno, [])
            if vyvozy:
                if len(vyvozy) != 1 or vyvozy[0][0] is not None or not s.vyvozy_citelne:
                    return None
                jmeno = vyvozy[0][1]
            elif not re.search(rf"(?<![\w$.])export\s+(?:async\s+)?function\s+{re.escape(jmeno)}\s*\(", s.maska):
                return None
        return None

    def _pevna_hodnota(self, rel: str, jmeno: str) -> list[str] | None:
        """The texts a file-level constant is written with, when it is
        written with nothing else (a table of pairs, a list, a text)."""
        nalez = self._najdi(rel, jmeno)
        if nalez is None or nalez[0] != "const" or nalez[3] is not None:
            return None
        s = self._soubor(rel)
        konec = s.maska.find(";", nalez[2])
        konec = konec if konec >= 0 else len(s.maska)
        if re.search(r"[A-Za-z_$]", s.maska[nalez[2]:konec]):
            return None
        return _texty(s.text[nalez[2]:konec])

    def _soubor(self, rel: str) -> _Jmena:
        if rel not in self._soubory:
            self._soubory[rel] = _Jmena((self._root / rel).read_text(encoding="utf-8", errors="replace"))
        return self._soubory[rel]

    def _najdi(self, rel: str, jmeno: str) -> tuple | None:
        """The one binding of `jmeno` in the file: ("import", quote of the
        module's name, name there) or ("const", start of the name, start of
        its value, the bracket it holds in — a block, or the head of a for
        — or None for the whole file)."""
        s = self._soubor(rel)
        importy = s.importy.get(jmeno, [])
        vazby = [od for od in s.slova.get(jmeno, []) if s.je_vazba(od, od + len(jmeno))]
        if not s.citelny or len(importy) + len(vazby) != 1:
            return None
        if importy:
            return ("import", *importy[0])
        hodnota = _HODNOTA.match(s.maska, vazby[0] + len(jmeno))
        if not hodnota or not _PRED_CONST.search(s.pred(vazby[0])):
            return None
        return "const", vazby[0], hodnota.end(), s.obal(vazby[0])

    def _hodnota(self, rel: str, jmeno: str, pozice: int, hloubka: int) -> str | None:
        klic = (rel, jmeno)
        if klic not in self._deklarace:
            self._deklarace[klic] = self._najdi(rel, jmeno)
        nalez = self._deklarace[klic]
        if nalez is None or hloubka > _MAX_HLOUBKA:
            return None
        s = self._soubor(rel)
        if nalez[0] == "const" and nalez[3] is not None and not nalez[3] < pozice < s.konec(nalez[3]):
            return None
        if klic not in self._hodnoty:
            self._hodnoty[klic] = None  # what a cycle finds on its way back
            if nalez[0] == "import":
                self._hodnoty[klic] = self._z_modulu(rel, nalez[1], nalez[2], hloubka + 1)
            else:
                konec = s.maska.find(";", nalez[2])
                sql, problem = _sql_z_argumentu(s.text[nalez[2]:konec if konec >= 0 else len(s.text)],
                                                self.v(rel, nalez[1], hloubka), False)
                self._hodnoty[klic] = sql if problem is None else None
        return self._hodnoty[klic]

    def _modul(self, rel: str, uvozovka: int) -> str | None:
        """The repository file named in the string at `uvozovka`, or None.
        Only one named in full: what the bundler would guess is no proof."""
        s = self._soubor(rel)
        spec = _retezec(s.text, s.maska, uvozovka)[0]
        cil = _soubor_importu(self._root, rel, spec) if spec and not re.search(r"[\\%?#]", spec) else None
        if cil is None or cil.name != spec.rsplit("/", 1)[-1] or cil.suffix not in (".js", ".mjs"):
            return None
        return _rel(self._root, cil)

    def _z_modulu(self, rel: str, uvozovka: int, jmeno: str, hloubka: int) -> str | None:
        """What the module named in the string at `uvozovka` exports as `jmeno`."""
        rel = self._modul(rel, uvozovka)
        if rel is None or hloubka > _MAX_HLOUBKA:
            return None
        klic = (rel, jmeno)
        if klic not in self._vyvezene:
            self._vyvezene[klic] = None
            s = self._soubor(rel)
            vyvozy = s.vyvozy.get(jmeno, [])
            if jmeno not in s.slova:
                vyvozy = [(odkud, jmeno, pozice) for odkud, pozice in s.hvezdy]
            if s.vyvozy_citelne and len(vyvozy) == 1:
                odkud, puvodni, pozice = vyvozy[0]
                self._vyvezene[klic] = (self._hodnota(rel, puvodni, pozice, hloubka + 1) if odkud is None
                                        else self._z_modulu(rel, odkud, puvodni, hloubka + 1))
        return self._vyvezene[klic]


class _Misto:
    """Names as code at one place of one file sees them: called, the SQL
    text of a constant; `pomocna`, whether a helper is known code."""

    def __init__(self, konstanty: _Konstanty, rel: str, pozice: int, hloubka: int) -> None:
        self._konstanty, self._rel, self._pozice, self._hloubka = konstanty, rel, pozice, hloubka

    def __call__(self, jmeno: str) -> str | None:
        return self._konstanty._hodnota(self._rel, jmeno, self._pozice, self._hloubka)

    def pomocna(self, jmeno: str, texty: list[str]) -> str | None:
        return self._konstanty.pomocna(self._rel, jmeno, texty)


# What a helper that shapes SQL may use besides its own names: the words of
# the language that build a text, and the built-ins that only convert one.
_V_POMOCNE = frozenset("""
return const let var for of in if else function true false null undefined typeof while break continue
String Number Math Array
""".split())
# The words that make a statement out of an expression, or widen what a
# condition lets through.
_PRIKAZ_SQL = re.compile(r"(?i)\b(?:select|from|join|union|except|intersect|where|insert|update|delete|into|values|"
                         r"pragma|attach|detach|drop|alter|create|with|having|returning|or)\b|;|--|/\*")


def _texty(kod: str) -> list[str]:
    """Every text written in a piece of code, as the engine holds it; the
    static parts of a template literal and what stands inside its ${…}."""
    ven: list[str] = []
    for m in _LITERAL.finditer(kod):
        obsah = m.group(0)[1:-1]
        if m.group(0)[0] == "`":
            for vlozene in re.findall(r"\$\{([^}]*)\}", obsah):
                ven += _texty(vlozene)
            obsah = re.sub(r"\$\{[^}]*\}", " ", obsah)
        ven.append(_js_text(obsah))
    return ven


def _cast_prikazu(texty: list[str], tabulky: set[str]) -> bool:
    # Together too: a word written in two pieces is the same word to D1.
    return any(_PRIKAZ_SQL.search(t) or _jmena_v_sql(t) & tabulky for t in [*texty, "".join(texty)])


_KONSTANTA_JAK = (" Konstanta s SQL musí mít v tomhle souboru jedinou deklaraci (const, zapsaný text a středník), "
                  "nebo být importovaná jménem ze souboru, který ji tak vyváží.")
_DLOUHE_SQL = f"dotaz je složený do víc než {_MAX_SQL} znaků — tak dlouhý kontrola nečte, rozděl ho."


def _sql_z_argumentu(arg: str, konstanta, identifikatory: bool) -> tuple[str, str | None]:
    """(SQL text, problem or None). Literals, known constants (`konstanta`:
    name -> text or None, _Konstanty.v) and helpers called with literals make
    SQL; any other variable or ${...} is a value that belongs in .bind()."""
    casti: list[str] = []
    pomocna = getattr(konstanta, "pomocna", lambda jmeno, texty: None)
    zbytek = _LITERAL.sub(lambda m: casti.append(m.group(0)) or "\x00", arg)
    literaly = iter(casti)
    sql = ""
    ceka_text = True
    for token in _TOKEN.findall(zbytek):
        # Text, "+", text…: two texts with no "+" between them are two
        # statements to JavaScript, and a "+" before one alone makes it a number.
        if ceka_text == (token == "+"):
            return sql, ("text dotazu se skládá jen přes „+“ mezi dvěma texty — tady přebývá, nebo chybí "
                         "(třeba středník na konci předchozího řádku).")
        ceka_text = not ceka_text
        if token == "+":
            continue
        if token == "\x00":
            cast = next(literaly)
            obsah = cast[1:-1]
            if cast[0] == "`":
                spatne: list[str] = []
                vady: list[str] = []
                # What a ${…} stands for is already text (a constant was
                # decoded when it was resolved): it is put back only after
                # the literal's own escapes are decoded, never decoded twice.
                vlozene: list[str] = []

                def nahrad(m, spatne=spatne, vlozene=vlozene, vady=vady):
                    vyraz = m.group(2).strip()
                    znama = konstanta(vyraz) if _KONSTANTA.match(vyraz) else None
                    if znama is not None:
                        vlozene.append(znama)
                    elif _VOLANI_S_LITERALY.match(vyraz):
                        vlozene.append("_funkce_")
                        vady.append(pomocna(vyraz.split("(", 1)[0], _texty(vyraz)) or "")
                    elif identifikatory and m.group(1) == '"' and m.group(3) == '"':
                        return '"_identifikator_"'
                    else:
                        spatne.append(m.group(0))
                        vlozene.append("_promenna_")
                    return m.group(1) + f"\x01{len(vlozene) - 1}\x01" + m.group(3)

                obsah = re.sub(r"(\"?)\$\{([^}]*)\}(\"?)", nahrad, obsah)
                if any(vady):
                    return sql, next(filter(None, vady))
                if len(obsah) + sum(map(len, vlozene)) > _MAX_SQL:
                    return sql, _DLOUHE_SQL
                obsah = re.sub(r"\x01(\d+)\x01", lambda m, v=vlozene: v[int(m.group(1))],
                               _js_text(obsah))
                if spatne:
                    return sql, (f"${{…}} uvnitř SQL ({', '.join(spatne)[:80]}) — hodnoty patří "
                                 "do .bind(), jinak je to SQL injection."
                                 + (_KONSTANTA_JAK if any(_KONSTANTA.match(s.strip('"')[2:-1].strip())
                                                          for s in spatne) else ""))
            else:
                obsah = _js_text(obsah)
            sql += obsah
        elif _KONSTANTA.match(token) and (znama := konstanta(token)) is not None:
            sql += znama
        elif re.match(r"^\w+\((?:\s*+(?:\x00|\d++)\s*+,?+)*+\)$", token):  # possessive: no ReDoS (3.11+)
            # Helper with literal arguments; its literals were masked above.
            argumenty = [t for _ in range(token.count("\x00")) for t in _texty(next(literaly))]
            vada = pomocna(token.split("(", 1)[0], argumenty)
            if vada:
                return sql, vada
            sql += "_funkce_"
        else:
            return sql, (f"SQL není jen zapsaný text ({token[:40]}) — hodnoty patří do .bind(), "
                         "ne do dotazu." + (_KONSTANTA_JAK if _KONSTANTA.match(token) else ""))
        if len(sql) > _MAX_SQL:
            return sql, _DLOUHE_SQL
    return sql, None


# A table name as SQLite reads it: bare, "double", 'single', [bracketed] or
# `backticked`, with or without a schema (main.x, "main".'x'), with or
# without a space after the keyword before a quote; a comment is a space.
# Every pattern over SQL here goes through _nazev and _bez_komentaru, so
# the check and the database agree on which table a statement names.
_Q_OTV = r"""["'`\[]?"""
_Q_ZAV = r"""["'`\]]?"""
_ZA_SLOVEM = r"""(?:\s+|(?=["'`\[]))"""


def _nazev(skupina: str) -> str:
    return rf"(?:{_Q_OTV}\w+{_Q_ZAV}\s*\.\s*)?{_Q_OTV}(?P<{skupina}>\w+){_Q_ZAV}"


def _bez_komentaru(sql: str) -> str:
    """SQL with its comments made spaces, the way SQLite's tokenizer reads
    it. Quoted text is copied as it stands — a comment opener inside a
    literal is no comment, and blanking from it on would hide the rest."""
    ven: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        c = sql[i]
        if c in "'\"`[":
            konec = "]" if c == "[" else c
            j = i + 1
            while j < n:
                if sql[j] == konec and konec != "]" and sql[j + 1:j + 2] == konec:
                    j += 2  # a doubled quote stays inside
                elif sql[j] == konec:
                    break
                else:
                    j += 1
            ven.append(sql[i:j + 1])
            i = j + 1
        elif sql.startswith("--", i):
            j = sql.find("\n", i)
            ven.append(" ")
            i = n if j < 0 else j
        elif sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            ven.append(" ")
            i = n if j < 0 else j + 2
        else:
            ven.append(c)
            i += 1
    return "".join(ven)


def _jmena_v_sql(sql: str) -> set[str]:
    """Every word of the statement, lower-cased, quotes or not. A table is
    touched when its name is there at all — FROM a, b, a subquery, a CTE —
    not only right after FROM or JOIN."""
    return {w.lower() for w in re.findall(r"\w+", sql)}


def _tabulky(root: Path) -> dict[str, str]:
    """Table name -> its column text, from every CREATE / ALTER … ADD in db/."""
    tabulky: dict[str, str] = {}
    for sql_soubor in _soubory(root, root / "db", (".sql",)):
        text = sql_soubor.read_text(encoding="utf-8", errors="replace")
        text = _bez_komentaru(text)
        for m in re.finditer(rf"(?is)\bCREATE\s+(?:TEMP\s+|TEMPORARY\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS{_ZA_SLOVEM})?"
                             rf"{_nazev('t')}\s*\((?P<s>.*?)\);", text):
            tabulky[m.group("t").lower()] = tabulky.get(m.group("t").lower(), "") + "\n" + m.group("s")
        for m in re.finditer(rf"(?is)\bALTER\s+TABLE{_ZA_SLOVEM}{_nazev('t')}\s*ADD\s+(?:COLUMN\s+)?(?P<s>[^;]*);", text):
            tabulky[m.group("t").lower()] = tabulky.get(m.group("t").lower(), "") + "\n" + m.group("s")
    return tabulky


def _tabulky_s_uzivatelem(root: Path) -> set[str]:
    return {t for t, sloupce in _tabulky(root).items() if re.search(r"\buzivatel_id\b", sloupce)} - ZAKLADNI_TABULKY


def _objednavky_predplatneho(root: Path) -> set[str]:
    """Tables of subscription orders: months bought and a state. The name
    differs (a tyre shop's "objednavky" are bookings, its subscription
    orders live elsewhere), the shape does not."""
    return {t for t, sloupce in _tabulky(root).items()
            if re.search(r"\bmesice\b", sloupce) and re.search(r"\bstav\b", sloupce)}


# --- whose rows a statement touches -------------------------------------------
# A query over customers' rows has to be tied to one account: a condition
# `uzivatel_id = ?` that every returned or changed row must meet. So the
# statement is read as SQL, not searched for the word: each SELECT (each arm
# of a UNION, each CTE, each subquery) that names such a table needs the tie
# in its WHERE, or in the ON of an inner join, joined to the rest by AND — or
# it hangs on the tied query around it (WHERE k.sada_id = s.id). A table
# joined by LEFT JOIN may have the tie in its own ON. The value
# bound to the "?" is the .bind() rule's.

_SQL_TOKEN = re.compile(r"""(?P<text>'(?:[^']|'')*')|"(?P<jm1>(?:[^"]|"")*)"|\[(?P<jm2>[^\]]*)\]|`(?P<jm3>(?:[^`]|``)*)`"""
                        r"""|(?P<slovo>[^\W\d][\w$]*)|(?P<cislo>\d[\w.]*)|(?P<param>\?\d*|[:@$]\w+)"""
                        r"""|(?P<znak>==|<>|!=|<=|>=|\|\||[^\s])""")
# What may follow a table's name without being its alias.
_NE_ALIAS = frozenset("""
on using join left right full inner outer cross natural where group having order limit window union except
intersect set values select default indexed not returning as
""".split())
_KLAUZULE = {"where", "group", "having", "order", "limit", "window"}
_SPOJENI = {"join", "left", "right", "full", "inner", "outer", "cross", "natural"}


def _strom_sql(sql: str) -> list:
    """Tokens as (kind, value), a bracketed part and a CASE … END as a
    nested list. Words and quoted names come out alike except for the kind:
    ("slovo", …) may be a keyword, ("jmeno", …) never is."""
    koren: list = []
    zasobnik = [koren]
    for m in _SQL_TOKEN.finditer(sql):
        druh, h = m.lastgroup, m.group(0)
        pripad = len(zasobnik) > 1 and bool(zasobnik[-1]) and _je(zasobnik[-1][0], "case")
        if h == "(":
            zasobnik.append([])
        elif druh == "slovo" and h.lower() == "case":
            zasobnik.append([("slovo", "case")])
        elif h == ")" or (pripad and druh == "slovo" and h.lower() == "end"):
            if len(zasobnik) > 1:
                hotovo = zasobnik.pop()
                zasobnik[-1].append(hotovo)
        elif druh.startswith("jm"):
            zasobnik[-1].append(("jmeno", m.group(druh).lower()))
        else:
            zasobnik[-1].append((druh, h.lower()))
    while len(zasobnik) > 1:
        hotovo = zasobnik.pop()
        zasobnik[-1].append(hotovo)
    return koren


def _je(uzel, *slova: str) -> bool:
    return isinstance(uzel, tuple) and uzel[0] in ("slovo", "znak") and uzel[1] in slova


def _jm(uzel) -> str | None:
    """The name a token may be: a word or a quoted name."""
    return uzel[1] if isinstance(uzel, tuple) and uzel[0] in ("slovo", "jmeno") else None


def _poddotaz(uzel) -> bool:
    while isinstance(uzel, list) and uzel and isinstance(uzel[0], list):
        uzel = uzel[0]
    return isinstance(uzel, list) and bool(uzel) and _je(uzel[0], "select", "with", "values")


def _v_zavorkach(uzel: list) -> bool:
    """A condition in brackets, not a subquery or a CASE."""
    return bool(uzel) and not _poddotaz(uzel) and not _je(uzel[0], "case")


def _rozdel(uzly: list, *slova: str) -> list[list]:
    casti: list[list] = [[]]
    for u in uzly:
        if _je(u, *slova):
            casti.append([])
        else:
            casti[-1].append(u)
    return casti


def _rozdel_and(uzly: list) -> list[list]:
    casti: list[list] = [[]]
    mezi = 0  # the AND of a BETWEEN … AND … joins nothing
    for u in uzly:
        if _je(u, "between"):
            mezi += 1
        elif _je(u, "and"):
            if not mezi:
                casti.append([])
                continue
            mezi -= 1
        casti[-1].append(u)
    return casti


class _Zdroje:
    """The FROM part of one SELECT, UPDATE or DELETE."""

    def __init__(self) -> None:
        self.aliasy: dict[str, str] = {}      # name used in the query -> table
        self.vnorene: list[tuple[list, bool]] = []  # subqueries in FROM, and whether by an outer join
        self.podminky: list[list] = []        # ON of the inner joins
        self.ostatni: list[list] = []         # every other ON
        self.cte: list[tuple[str, bool]] = []
        self.leve: dict[str, list] = {}       # table joined by LEFT JOIN -> its ON
        self.nepovinne: set[str] = set()      # names an outer join may leave without a row


# Deeper than any query people write; judging one costs time that doubles
# with each level.
_MAX_ZAVOREK = 40
_MAX_PODDOTAZU = 8


def _prilis_hluboky(uzly: list) -> bool:
    fronta = [(uzly, 0, 0)]
    while fronta:
        uzel, zavorky, poddotazy = fronta.pop()
        if zavorky > _MAX_ZAVOREK or poddotazy > _MAX_PODDOTAZU:
            return True
        fronta += [(u, zavorky + 1, poddotazy + (bool(u) and _je(u[0], "select", "with", "values")))
                   for u in uzel if isinstance(u, list)]
    return False


class _Dotaz:
    """One statement judged against the tables of customers. `chybi` holds
    the tables read or changed without a tie to an account, `hluboky` that
    the statement is nested too deep to judge. `vnejsi` and `jinde` say where
    such a table stands — optional in an outer join, or anywhere else — as
    the advice differs; a table may be in both."""

    def __init__(self, sql: str, tabulky: set[str]) -> None:
        self.tabulky = tabulky
        self.chybi: set[str] = set()
        self.cte: dict[str, bool] = {}
        self.vnejsi: set[str] = set()
        self.jinde: set[str] = set()
        strom = _strom_sql(sql)
        self.hluboky = _prilis_hluboky(strom)
        for prikaz in _rozdel(strom, ";") if not self.hluboky else []:
            if prikaz:
                self._prikaz(prikaz)

    # -- statements --

    def _prikaz(self, uzly: list) -> None:
        uzly = self._with(uzly)
        if not uzly:
            return
        if _je(uzly[0], "insert", "replace"):
            self._insert(uzly)
        elif _je(uzly[0], "update", "delete"):
            self._zmena(uzly)
        elif _je(uzly[0], "select", "values") or isinstance(uzly[0], list):
            self._telo(uzly, {}, False)
        else:
            # Not a statement this reads: naming a customers' table in it
            # is enough (no product sends PRAGMA or CREATE through D1).
            self.chybi |= self._jmena(uzly)

    def _jmena(self, uzly: list) -> set[str]:
        ven: set[str] = set()
        for u in uzly:
            ven |= self._jmena(u) if isinstance(u, list) else {_jm(u) or ""} & self.tabulky
        return ven

    def _with(self, uzly: list) -> list:
        if not uzly or not _je(uzly[0], "with"):
            return uzly
        i = 2 if len(uzly) > 1 and _je(uzly[1], "recursive") else 1
        while i < len(uzly):
            jmeno = _jm(uzly[i])
            i += 1
            while i < len(uzly) and not _je(uzly[i], "as"):
                i += 1  # the list of columns
            i += 1
            while i < len(uzly) and _je(uzly[i], "not", "materialized"):
                i += 1
            if i >= len(uzly) or not isinstance(uzly[i], list) or jmeno is None:
                return uzly[i:]
            self.cte[jmeno] = False
            self.cte[jmeno] = self._telo(uzly[i], {}, False, rekurze=jmeno)
            i += 1
            if i >= len(uzly) or not _je(uzly[i], ","):
                break
            i += 1
        return uzly[i:]

    def _insert(self, uzly: list) -> None:
        i = next((k for k, u in enumerate(uzly) if _je(u, "into")), None)
        if i is None:
            self.chybi |= self._jmena(uzly)
            return
        tabulka, i = self._tabulka(uzly, i + 1)
        if i < len(uzly) and _je(uzly[i], "as"):
            i += 2
        sloupce: list = []
        if i < len(uzly) and isinstance(uzly[i], list) and not _poddotaz(uzly[i]):
            sloupce, i = uzly[i], i + 1
        if tabulka in self.tabulky and tabulka != "uzivatele" and "uzivatel_id" not in {_jm(u) for u in sloupce}:
            self.chybi.add(tabulka)
        konec = next((k for k in range(i, len(uzly) - 1) if _je(uzly[k], "on") and _je(uzly[k + 1], "conflict")),
                     len(uzly))
        zdroj, zbytek = uzly[i:konec], uzly[konec:]
        if zdroj and (_je(zdroj[0], "select", "with") or _poddotaz(zdroj[0])):
            self._telo(self._with(zdroj), {}, False)
        else:
            self._vnorene(zdroj, {}, False)
        self._vnorene(zbytek, {}, False)

    def _zmena(self, uzly: list) -> None:
        i = 1
        if _je(uzly[0], "update") and len(uzly) > 1 and _je(uzly[1], "or"):
            i = 3
        if i < len(uzly) and _je(uzly[i], "from"):
            i += 1
        zdroje = _Zdroje()
        tabulka, i = self._tabulka(uzly, i)
        i = self._alias(zdroje, tabulka, uzly, i)
        kde = next((k for k in range(i, len(uzly)) if _je(uzly[k], "where")), len(uzly))
        pred = uzly[i:kde]
        odkud = next((k for k, u in enumerate(pred) if _je(u, "from")), None)
        if odkud is not None:
            self._from(zdroje, pred[odkud + 1:])
        podminka = uzly[kde + 1:]
        konec = next((k for k, u in enumerate(podminka) if _je(u, "returning", "order", "limit")), len(podminka))
        ukotven = self._zdroje(zdroje, podminka[:konec], {}, False, False)
        self._vnorene(pred + podminka, zdroje.aliasy, ukotven)

    # -- one SELECT --

    def _telo(self, uzly: list, vne: dict[str, str], rodic: bool, rekurze: str = "") -> bool:
        """Judge a query with all its UNION arms; True when every arm is
        tied to an account."""
        while len(uzly) == 1 and isinstance(uzly[0], list):
            uzly = uzly[0]
        uzly = self._with(uzly)
        vse = True
        for k, rameno in enumerate(_rozdel(uzly, "union", "except", "intersect")):
            if rameno and _je(rameno[0], "all"):
                rameno = rameno[1:]
            if len(rameno) == 1 and isinstance(rameno[0], list):
                ukotven = self._telo(rameno[0], vne, rodic)
            else:
                ukotven = self._select(rameno, vne, rodic)
            vse = vse and ukotven
            if k == 0 and rekurze:
                self.cte[rekurze] = ukotven  # the recursive arm walks on from the first
        return vse

    def _select(self, uzly: list, vne: dict[str, str], rodic: bool) -> bool:
        casti: dict[str, list] = {"select": []}
        kde = "select"
        for u in uzly:
            if (kde == "select" and _je(u, "from")) or _je(u, *_KLAUZULE):
                kde = u[1]
                casti.setdefault(kde, [])
            else:
                casti[kde].append(u)
        zdroje = _Zdroje()
        self._from(zdroje, casti.get("from", []))
        ukotven = self._zdroje(zdroje, casti.get("where", []), vne, rodic, self._jen_pocet(casti["select"]))
        for uzel in casti.values():
            self._vnorene(uzel, {**vne, **zdroje.aliasy}, ukotven)
        return ukotven

    @staticmethod
    def _jen_pocet(vyber: list) -> bool:
        """SELECT COUNT(…) or SELECT 1: how many accounts, nobody's data."""
        vyber = [u for u in vyber if not _je(u, "select")]
        if vyber and _je(vyber[0], "count") and len(vyber) > 1 and isinstance(vyber[1], list):
            zbytek = vyber[2:]
            return not zbytek or (len(zbytek) == 2 and _je(zbytek[0], "as")) or len(zbytek) == 1
        return len(vyber) == 1 and vyber[0][0] == "cislo" if vyber and isinstance(vyber[0], tuple) else False

    def _zdroje(self, zdroje: _Zdroje, kde: list, vne: dict[str, str], rodic: bool, pocet: bool) -> bool:
        """Whether this FROM + WHERE is tied to an account; reports what is not."""
        moje = {t for t in zdroje.aliasy.values() if t in self.tabulky}
        ukotven = (any(self._kotva(p, zdroje, vne) for p in [kde, *zdroje.podminky])
                   or bool(kde or zdroje.podminky) and any(jak and ok for _, ok, jak in self._cte_zdroje(zdroje)))
        for vnoreny, vnejsi in zdroje.vnorene:
            ok = self._telo(vnoreny, vne, rodic)
            ukotven = ukotven or (ok and not vnejsi and self._ma_ucet(vnoreny))
        if moje and not ukotven:
            ukotven = rodic and any(self._navazuje(p, zdroje, vne) for p in [kde, *zdroje.podminky])
            if not ukotven and not (moje == {"uzivatele"} and pocet):
                for alias, t in zdroje.aliasy.items():
                    if t in self.tabulky and not self._drzi_ucet(zdroje.leve.get(alias, []), alias, t):
                        self.chybi.add(t)
                        (self.vnejsi if alias in zdroje.nepovinne else self.jinde).add(t)
        return ukotven

    def _drzi_ucet(self, uzly: list, alias: str, tabulka: str) -> bool:
        """Does the ON of a LEFT JOIN let in only one account's rows of the
        joined table? Then its columns are that account's or NULL, whatever
        stands on the left (every day of a month with the visits of one
        customer)."""
        jen = _Zdroje()
        jen.aliasy[alias] = tabulka
        ramena = _rozdel(uzly, "or")
        if len(ramena) > 1:
            return all(self._drzi_ucet(r, alias, tabulka) for r in ramena)
        for v in _rozdel_and(uzly):
            if len(v) == 1 and isinstance(v[0], list):
                if _v_zavorkach(v[0]) and self._drzi_ucet(v[0], alias, tabulka):
                    return True
            elif not any(_poddotaz(u) for u in v) and self._vyraz(v, jen, {}):
                return True
        return False

    def _ma_ucet(self, uzly: list) -> bool:
        return "uzivatel_id" in str(uzly)

    def _cte_zdroje(self, zdroje: _Zdroje):
        return [(jmeno, self.cte.get(jmeno, False), not vnejsi) for jmeno, vnejsi in zdroje.cte]

    def _vnorene(self, uzly: list, vne: dict[str, str], rodic: bool) -> None:
        """Every subquery inside an expression."""
        for i, u in enumerate(uzly):
            if isinstance(u, list):
                if _poddotaz(u):
                    self._telo(u, vne, rodic)
                else:
                    self._vnorene(u, vne, rodic)
            elif _je(u, "in") and i + 1 < len(uzly) and _jm(uzly[i + 1]) in self.tabulky:
                self.chybi.add(_jm(uzly[i + 1]))  # x IN table: the whole table

    # -- FROM --

    def _tabulka(self, uzly: list, i: int) -> tuple[str, int]:
        jmeno = _jmeno_zdroje(uzly[i]) if i < len(uzly) else ""
        if i + 2 < len(uzly) and _je(uzly[i + 1], "."):
            return _jmeno_zdroje(uzly[i + 2]), i + 3
        return jmeno, i + 1

    def _alias(self, zdroje: _Zdroje, tabulka: str, uzly: list, i: int) -> int:
        if i < len(uzly) and _je(uzly[i], "as"):
            i += 1
            alias = _jmeno_zdroje(uzly[i]) if i < len(uzly) else tabulka
            i += 1
        elif i < len(uzly) and _jm(uzly[i]) and not (uzly[i][0] == "slovo" and uzly[i][1] in _NE_ALIAS):
            alias = _jm(uzly[i])
            i += 1
        else:
            alias = tabulka
        if alias in zdroje.aliasy:
            alias = f"{alias} {len(zdroje.aliasy)}"
        zdroje.aliasy[alias] = tabulka
        return i

    def _from(self, zdroje: _Zdroje, uzly: list, vnejsi: bool = False) -> None:
        i, ceka = 0, True
        cely_vnejsi = vnejsi  # a bracket joined by an outer join: nothing inside it holds for every row
        leva_volna = False  # a RIGHT/FULL join lets rows of the left side go without a match
        leva = ""  # the table a LEFT JOIN has just named, waiting for its ON
        drive = set(zdroje.aliasy)
        nepovinna = False  # may the next table be left without a row?
        while i < len(uzly):
            u = uzly[i]
            if _je(u, ","):
                ceka, vnejsi, leva, i = True, cely_vnejsi, "", i + 1
                nepovinna = False
            elif _je(u, *_SPOJENI):
                druh = set()
                while i < len(uzly) and _je(uzly[i], *_SPOJENI):
                    druh.add(uzly[i][1])
                    i += 1
                vnejsi = cely_vnejsi or bool(druh & {"left", "right", "full"})
                leva_volna = leva_volna or bool(druh & {"right", "full"})
                nepovinna = bool(druh & {"left", "full"})
                if druh & {"right", "full"}:
                    zdroje.nepovinne |= set(zdroje.aliasy) - drive
                leva = "?" if "left" in druh and not druh & {"right", "full"} else ""
                ceka = True
            elif _je(u, "on"):
                konec = i + 1
                while konec < len(uzly) and not _je(uzly[konec], ",", *_SPOJENI):
                    konec += 1
                (zdroje.ostatni if vnejsi else zdroje.podminky).append(uzly[i + 1:konec])
                if leva:
                    zdroje.leve[leva] = uzly[i + 1:konec]
                leva, i = "", konec
            elif ceka and isinstance(u, list):
                leva = ""
                if _poddotaz(u):
                    zdroje.vnorene.append((u, vnejsi))
                    zdroje.cte.append(("", True))
                    i = self._alias(zdroje, "", uzly, i + 1)
                else:
                    pred = set(zdroje.aliasy)
                    self._from(zdroje, u, vnejsi)
                    if nepovinna:
                        zdroje.nepovinne |= set(zdroje.aliasy) - pred
                    i += 1
                ceka = False
            elif ceka:
                tabulka, i = self._tabulka(uzly, i)
                if tabulka in self.cte:
                    zdroje.cte.append((tabulka, vnejsi))
                    tabulka = "" if tabulka not in self.tabulky else tabulka
                i = self._alias(zdroje, tabulka, uzly, i)
                leva = leva and next(reversed(zdroje.aliasy))
                if nepovinna:
                    zdroje.nepovinne.add(next(reversed(zdroje.aliasy)))
                ceka = False
            else:
                i += 1  # USING (…), a function's arguments, INDEXED BY …
        if leva_volna:
            zdroje.ostatni += zdroje.podminky
            zdroje.podminky = []
            zdroje.leve = {}

    # -- conditions --

    def _kotva(self, uzly: list, zdroje: _Zdroje, vne: dict[str, str]) -> bool:
        """Does this condition hold only for rows of one account?"""
        if not uzly:
            return False
        ramena = _rozdel(uzly, "or")
        if len(ramena) > 1:
            return all(self._kotva(r, zdroje, vne) for r in ramena)
        return any(self._vyraz(v, zdroje, vne) for v in _rozdel_and(uzly))

    def _vyraz(self, v: list, zdroje: _Zdroje, vne: dict[str, str]) -> bool:
        if len(v) == 1 and isinstance(v[0], list):
            return _v_zavorkach(v[0]) and self._kotva(v[0], zdroje, vne)
        if len(v) == 2 and _je(v[0], "exists") and _poddotaz(v[1]):
            return self._vaze(v[1], zdroje, vne, True)
        if len(v) > 2 and _je(v[-2], "collate"):
            v = v[:-2]
        sloupec, i = _sloupec(v, 0)
        if sloupec and i + 1 < len(v):
            zbytek = v[i + 1:]
            if _je(v[i], "=", "==", "is") and len(zbytek) == 1:
                if isinstance(zbytek[0], tuple):
                    return zbytek[0][0] == "param" and self._je_ucet(sloupec, zdroje)
                return _poddotaz(zbytek[0]) and self._vaze(zbytek[0], zdroje, vne, False)
            if _je(v[i], "in") and len(zbytek) == 1 and isinstance(zbytek[0], list):
                if _poddotaz(zbytek[0]):
                    return self._vaze(zbytek[0], zdroje, vne, False)
                hodnoty = _rozdel(zbytek[0], ",")
                return (self._je_ucet(sloupec, zdroje)
                        and all(len(h) == 1 and isinstance(h[0], tuple) and h[0][0] == "param" for h in hodnoty))
        if len(v) > 2 and isinstance(v[0], tuple) and v[0][0] == "param" and _je(v[1], "=", "==", "is"):
            sloupec, i = _sloupec(v, 2)
            return bool(sloupec) and i == len(v) and self._je_ucet(sloupec, zdroje)
        return False

    def _je_ucet(self, sloupec: tuple[str | None, str], zdroje: _Zdroje) -> bool:
        kvalifikator, jmeno = sloupec
        if kvalifikator is not None and not zdroje.aliasy.get(kvalifikator):
            return False  # of the query around, or of a subquery judged on its own
        if jmeno == "uzivatel_id":
            return True
        tabulka = zdroje.aliasy.get(kvalifikator) if kvalifikator else (
            next(iter(zdroje.aliasy.values())) if len(zdroje.aliasy) == 1 else None)
        # The session's token stands for the one account that signed in.
        return (tabulka, jmeno) in {("uzivatele", "id"), ("uzivatele", "email"), ("relace", "otisk_tokenu")}

    def _vaze(self, poddotaz: list, zdroje: _Zdroje, vne: dict[str, str], jen_navazany: bool) -> bool:
        """A subquery in a condition ties the row when it is itself tied
        (and, for EXISTS, speaks about this row)."""
        zkouska = _Dotaz("", self.tabulky)
        zkouska.cte = dict(self.cte)
        okoli = {**vne, **zdroje.aliasy}
        ukotven = zkouska._telo(poddotaz, okoli, False)
        return ukotven and (not jen_navazany or _jmenuje(poddotaz, set(zdroje.aliasy)))

    def _navazuje(self, uzly: list, zdroje: _Zdroje, vne: dict[str, str]) -> bool:
        """An equality with a column of the query around, joined by AND."""
        if len(_rozdel(uzly, "or")) > 1:
            return False
        for v in _rozdel_and(uzly):
            if len(v) == 1 and isinstance(v[0], list) and _v_zavorkach(v[0]) and self._navazuje(v[0], zdroje, vne):
                return True
            a, i = _sloupec(v, 0)
            if a and i < len(v) and _je(v[i], "=", "==", "is"):
                b, j = _sloupec(v, i + 1)
                if b and j == len(v):
                    venku = [s[0] in vne and s[0] not in zdroje.aliasy for s in (a, b)]
                    if any(venku) and not all(venku):
                        return True
        return False


def _jmeno_zdroje(uzel) -> str:
    """A table's name where one is expected: quoted any way SQLite takes."""
    if isinstance(uzel, tuple) and uzel[0] == "text":
        return uzel[1][1:-1]
    return _jm(uzel) or ""


def _sloupec(v: list, i: int) -> tuple[tuple[str | None, str] | None, int]:
    """((qualifier or None, column), index past it) of a column at v[i]."""
    if i >= len(v) or not _jm(v[i]) or _je(v[i], "not", "exists", "case", "cast", "null"):
        return None, i
    if i + 2 < len(v) and _je(v[i + 1], ".") and _jm(v[i + 2]):
        return (_jm(v[i]), _jm(v[i + 2])), i + 3
    if i + 1 < len(v) and isinstance(v[i + 1], list):
        return None, i  # a function
    return (None, _jm(v[i])), i + 1


def _jmenuje(uzly: list, aliasy: set[str]) -> bool:
    for i, u in enumerate(uzly):
        if isinstance(u, list):
            if _jmenuje(u, aliasy):
                return True
        elif _jm(u) in aliasy and i + 1 < len(uzly) and _je(uzly[i + 1], "."):
            return True
    return False


# UPDATE takes whatever follows the name up to WHERE as its SET part: an
# alias, INDEXED BY or NOT INDEXED may stand between them.
_ZAPIS = re.compile(
    rf"(?is)\b(?:(?P<vloz>INSERT|REPLACE)\s+(?:OR\s+\w+\s+)?INTO{_ZA_SLOVEM}{_nazev('t1')}"
    rf"(?P<sloupce>\s*(?:AS\s+\w+\s*)?\([^)]*\))?"
    rf"|UPDATE{_ZA_SLOVEM}(?:OR\s+\w+\s+)?{_nazev('t2')}(?P<set>.*?)(?=\bWHERE\b|\bRETURNING\b|$)"
    rf"|DELETE\s+FROM{_ZA_SLOVEM}{_nazev('t3')})")


def _chranene_zapisy(rel: str, sql: str, objednavky: set[str]) -> list[str]:
    """What this statement writes that only the template may write."""
    smi = CHRANENE_SMI.get(rel, set())
    nalezy = []
    for m in _ZAPIS.finditer(sql):
        tabulka = (m.group("t1") or m.group("t2") or m.group("t3")).lower()
        if tabulka in smi:
            continue
        druh = "INSERT" if m.group("vloz") else "UPDATE" if m.group("t2") else "DELETE"
        nastavuje = (m.group("set") or "") + (m.group("sloupce") or "")
        if druh == "INSERT":
            # An upsert's DO UPDATE SET belongs to the INSERT it rides on.
            nastavuje += sql[m.end():]
        if tabulka in CHRANENE_TABULKY - {"uzivatele"}:
            nalezy.append(f"{druh} {tabulka}")
        elif tabulka == "uzivatele" and (druh != "UPDATE" or re.search(r"\bemail\b", nastavuje)):
            nalezy.append(f"{druh} uzivatele" + (" (email)" if druh == "UPDATE" else ""))
        elif tabulka in objednavky and druh != "DELETE" and _stav_mimo_zruseni(druh, nastavuje):
            nalezy.append(f"{druh} {tabulka} (stav)")
        elif tabulka in objednavky and druh != "DELETE" and re.search(r"\bsplatnost\b", nastavuje):
            # The due day decides how long an unpaid order keeps the access
            # (_middleware.js ochrannaLhuta): only the Faktura workflow.
            nalezy.append(f"{druh} {tabulka} (splatnost)")
        elif tabulka in objednavky and druh == "INSERT" and not m.group("sloupce"):
            # Without the column list it fills every column, those two too.
            nalezy.append(f"INSERT {tabulka} (bez seznamu sloupců)")
    return nalezy


def _stav_mimo_zruseni(druh: str, nastavuje: str) -> bool:
    """Does this write set an order's stav to anything but a fixed, unpaid
    state? A customer cancelling his own unpaid order (stav = 'zrusena') is
    product logic; a stav bound from a variable, or written as invoiced or
    paid, belongs to the payment workflow alone."""
    if druh == "INSERT":
        return bool(re.search(r"\bstav\b", nastavuje))
    if re.search(r"\([^)]*\bstav\b[^)]*\)\s*=", nastavuje):
        return True  # SET (stav, …) = (…): a row value, never a plain cancel
    for m in re.finditer(r"""\bstav["'`\]]?\s*=\s*(?:'([^']*)'|[^,\s]+)""", nastavuje):
        if m.group(1) is None or re.match(r"(?i)zaplac|faktur|uhraz", m.group(1)):
            return True
    return False


# Who a row belongs to, named in the request. Bound as the owner, it lets
# the caller pick the account: the uzivatel_id rule is satisfied, the data
# is someone else's (IDOR).
_JMENO_UZIVATELE = re.compile(r"(?i)^(?:\w*uzivatel\w*|\w*user_?id|uid|vlastnik(?:_id)?|owner_?id)$")


def _z_pozadavku(maska: str, text: str) -> tuple[set[str], set[str]]:
    """(objects read from the request — body, URL parameters, query;
    plain names that already hold a user id taken from them)."""
    objekty = {"params", "searchParams"}
    for m in re.finditer(r"\b([A-Za-z_$][\w$]*)\s*=\s*(?:await\s+)?(?:context\s*\.\s*)?request\s*\.\s*"
                         r"(?:json|formData|text)\b", maska):
        objekty.add(m.group(1))
    for m in re.finditer(r"\b([A-Za-z_$][\w$]*)\s*=\s*new\s+URL\s*\([^;\n]*?\)(?:\s*\.\s*searchParams)?(?=\s*[;\n])",
                         maska):
        objekty.add(m.group(1))
    jmena: set[str] = set()
    for m in re.finditer(r"\b(?:const|let|var)\s*\{([^}]*)\}\s*=\s*(?:await\s+)?"
                         r"(?:context\s*\.\s*)?(?:request\s*\.\s*(?:json|formData)\b|params\b|([A-Za-z_$][\w$]*))", maska):
        if m.group(2) and m.group(2) not in objekty:
            continue
        for polozka in m.group(1).split(","):
            jmeno = (polozka.split(":")[-1] if ":" in polozka else polozka).split("=")[0].strip()
            if _JMENO_UZIVATELE.match(jmeno):
                jmena.add(jmeno)
    for m in re.finditer(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*([^;\n]+)", maska):
        if _id_z_pozadavku(text[m.start(2):m.end(2)], objekty, jmena):
            jmena.add(m.group(1))
    return objekty, jmena


def _id_z_pozadavku(vyraz: str, objekty: set[str], jmena: set[str]) -> str | None:
    """The part of an expression that is a user id taken from the request."""
    for m in re.finditer(r"\b([A-Za-z_$][\w$]*)\s*(?:\?\.|\.)\s*(?:get\s*\(\s*[\"'`](\w+)[\"'`]|(\w+))"
                         r"|\b([A-Za-z_$][\w$]*)\s*\[\s*[\"'`](\w+)[\"'`]\s*\]", vyraz):
        objekt = m.group(1) or m.group(4)
        klic = m.group(2) or m.group(3) or m.group(5)
        if objekt in objekty and _JMENO_UZIVATELE.match(klic or ""):
            return m.group(0)
    for m in re.finditer(r"[\w$.]*searchParams\s*\.\s*get\s*\(\s*[\"'`](\w+)[\"'`]", vyraz):
        if _JMENO_UZIVATELE.match(m.group(1)):
            return m.group(0)
    for m in re.finditer(r"(?<![\w$.])([A-Za-z_$][\w$]*)\b", vyraz):
        if m.group(1) in jmena:
            return m.group(1)
    return None


def _vyjimka_u(radky: list[str], radek: int) -> bool:
    """mimo-uzivatele on the prepare line itself or in the comment block
    right above it (one code line up when the call is chained)."""
    i = radek - 1  # 0-based index of the prepare line
    if _VYJIMKA.search(radky[i]):
        return True
    if radky[i].lstrip().startswith(".") and i > 0:
        i -= 1
    j = i - 1
    while j >= 0 and radky[j].lstrip().startswith(("//", "*", "/*")):
        if _VYJIMKA.search(radky[j]):
            return True
        j -= 1
    return False


# --- how server code reaches D1 ---------------------------------------------
# Every SQL rule above reads the text inside .prepare("…"). A call shaped
# any other way slips past all of them: the binding under another name
# (`const d = env.DB; d.exec(…)`), a method by computed name
# (`env.DB["prepare"](…)`), a method taken off its object (`.prepare.call`,
# `{ prepare } = …`, `Reflect.apply`). So this is a lint against the shapes
# nobody means to write — the name DB, then .prepare( or .batch(, and the
# shapes that hide what is called are refused wherever they stand
# (revisions of #439 and #443). The binding can be had without writing DB
# (Object.entries(env)), so the methods are judged by name whatever object
# they hang on: .exec only on a regex literal, .dump never, the others only
# called by name. It is NOT a boundary against intent: a method taken by a
# computed key and called through any API with a thisArg (map, bind, …)
# reads like ordinary code. The boundary will be at run time — the
# template's middleware wrapping env.DB and refusing writes to protected
# tables (a separate change). Both templates and every live product fit.

_DB_METODA = re.compile(r"\s*\.\s*(?:prepare|batch)\s*\(")
_DB_EXEC = "DB.exec() spouští SQL bez parametrů — použij prepare(\"…\").bind(…)."
_DB_TVAR = ("vazbu databáze používej jen jako env.DB.prepare(…) nebo .batch(…) — pod jiným jménem, "
            "v proměnné nebo předaná dál ji kontroly SQL nevidí.")
_SKRYTE_VOLANI = ("volání přes hranaté závorky, .call/.apply nebo Reflect — kontrola nepozná, co se volá; "
                  "volej metodu jménem (obj.metoda(…)).")
_DB_METODY = {"prepare", "exec", "batch", "dump", "withSession"}
_DB_DUMP = ".dump() vydá celou databázi bez ohledu na účet — produkt ji nepoužívá."
_DB_METODA_JMENEM = ("metoda databáze (prepare, batch, exec, dump, withSession) jinak než volaná jménem — "
                     "tak ji kontroly SQL nevidí; volej env.DB.prepare(…).")
_ENV_VYCET = ("výčet nebo kopie celého env (Object.…, for…in, …) — vazby a klíče ber jménem "
              "(env.DB, env.KLIC), jinak kontrola nepozná, co se s nimi děje.")
_NEJASNE = {
    "lomitko": ("lomítko hned za „}“ — nejde poznat, jestli dělí, nebo začíná regulární výraz, a kontrola "
                "by kus kódu nečetla; dej výraz do závorek nebo do proměnné."),
    "jsx": "JSX v kódu serveru — kontrola ho nečte; server odpovídá textem nebo JSON.",
}
_ZA_FUNKCI = re.compile(r"\s*:\s*(?:async\b|function\b|\([^()]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>)")
_ZA_CLENEM = re.compile(r"\s*\.")
_ZA_KONCEM = re.compile(r"[ \t]*(?:[;,\n]|$)")
_PRED_TECKOU = re.compile(r"\.\s*$")
_ZA_EXEC = re.compile(r"\s*\.\s*exec\b")
_ZA_PRISTUP = re.compile(r"\s*[.\[(]")
_ZA_KLICEM = re.compile(r"\s*[,}:]")
_ZA_DVOJTECKA = re.compile(r"\s*:")
_ZA_VOLANI = re.compile(r"\s*\(")
_PRIRAZENI_VZORU = re.compile(r"\s*=(?![=>])")
_DEFINICE_METODY = re.compile(r"\s*\([^()]*\)\s*\{")
_SKRYVA_VOLANI = re.compile(r"\s*(?:\(|\.\s*(?:call|apply|bind)\b)")


def _otevrena_slozena(maska: str, pozice: int) -> int | None:
    """Index of the "{" enclosing `pozice`, or None."""
    hloubka = 0
    for i in range(pozice - 1, -1, -1):
        if maska[i] == "}":
            hloubka += 1
        elif maska[i] == "{":
            if hloubka == 0:
                return i
            hloubka -= 1
    return None


def _jmeno_regexu(maska: str, regexy: dict[int, int], jmeno: str) -> bool:
    """Whether `jmeno` can only ever be a regex literal: bound once, by
    `const jmeno = /…/`, and every other mention is `jmeno.` (a member of
    it). Any other binding of the name — a parameter, a destructuring, an
    import, a loop variable, a second const in an inner block — is a
    mention not followed by "." and fails this, which is what keeps a D1
    binding under the same name from passing as a regex."""
    vazby = list(re.finditer(rf"(?<![\w$.])const\s+{re.escape(jmeno)}\s*=\s*", maska))
    if len(vazby) != 1:
        return False
    konec = regexy.get(vazby[0].end())
    if konec is None or not _ZA_KONCEM.match(maska, konec):
        return False
    for m in re.finditer(rf"(?<![\w$]){re.escape(jmeno)}(?![\w$])", maska):
        if vazby[0].start() <= m.start() < vazby[0].end():
            continue
        if _PRED_TECKOU.search(maska, 0, m.start()) or not _ZA_CLENEM.match(maska, m.end()):
            return False
    return True


def _aliasy_env(maska: str) -> set[str]:
    """`env` and every name a `const x = env` (or context.env) chain gives it."""
    jmena = {"env"}
    while True:
        nove = {m.group(1) for m in re.finditer(
            r"(?<![\w$.])(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:(?:context|ctx)\s*\.\s*)?"
            r"([A-Za-z_$][\w$]*)\s*(?=[;,\n)])", maska) if m.group(2) in jmena} - jmena
        if not nove:
            return jmena
        jmena |= nove


def _pristup_k_db(maska: str, text: str, regexy: dict[int, int] | None = None) -> list[tuple[int, str]]:
    """(position, reason) for every use of the D1 binding, or of a call
    shape, that the SQL rules cannot follow."""
    if regexy is None:
        regexy = _rozbor(text)[1]
    konce_regexu = set(regexy.values())
    nalezy: list[tuple[int, str]] = []

    def pred(pozice: int) -> str:  # the code just before, spaces dropped
        return maska[max(0, pozice - 200):pozice].rstrip()

    for m in re.finditer(r"(?<![\w$])DB(?![\w$])", maska):
        if _DB_METODA.match(maska, m.end()) or _ZA_EXEC.match(maska, m.end()):  # exec: the rule below
            continue
        pr = pred(m.start())
        # `!env.DB` only asks whether the binding is there.
        if re.search(r"!\s*(?:[A-Za-z_$][\w$]*\s*\.\s*)*$", pr) and not _ZA_PRISTUP.match(maska, m.end()):
            continue
        # In braces: `{ DB } = env` takes it out under its own name (a
        # pattern: "=" follows the braces), `{ DB: … }` builds an object
        # with such a key (no "=" follows) — a test's fake binding.
        if pr.endswith(("{", ",")) and _ZA_KLICEM.match(maska, m.end()):
            otevri = _otevrena_slozena(maska, m.start())
            if otevri is not None:
                vzor = _PRIRAZENI_VZORU.match(maska, _par(maska, otevri)) is not None
                dvojtecka = _ZA_DVOJTECKA.match(maska, m.end()) is not None
                if vzor != dvojtecka:
                    continue
        nalezy.append((m.start(), _DB_TVAR))
    # .exec: RegExp's, only straight on a regex literal or on a name that
    # can be nothing else — whose binding the text proves, not a guess
    # from the characters before the dot (`0/d.exec(…)` divides).
    for m in re.finditer(r"\.\s*exec\b", maska):
        pr = maska[:m.start()].rstrip()
        jmeno = re.search(r"(?<![\w$.])([A-Za-z_$][\w$]*)$", pr)
        if len(pr) in konce_regexu or (jmeno and not _PRED_TECKOU.search(pr, 0, jmeno.start())
                                       and _jmeno_regexu(maska, regexy, jmeno.group(1))):
            continue
        nalezy.append((m.start(), _DB_EXEC))
    # The other methods of the binding, by name on whatever object: called
    # by name, or defined in a test's fake binding (`prepare(…) {` or
    # `prepare: (…) =>`); taken out (`{ prepare: p } = d`), passed on or
    # stored, they would run SQL no rule reads.
    for m in re.finditer(r"(?<![\w$])(prepare|batch|dump|withSession)(?![\w$])", maska):
        pr = pred(m.start())
        if pr.endswith("."):
            if m.group(1) == "dump":
                nalezy.append((m.start(), _DB_DUMP))
            elif not _ZA_VOLANI.match(maska, m.end()):
                nalezy.append((m.start(), _DB_METODA_JMENEM))
            continue
        if pr.endswith(("{", ",", ";", "}")) and (_DEFINICE_METODY.match(maska, m.end())
                                                 or _ZA_FUNKCI.match(maska, m.end())):
            continue
        nalezy.append((m.start(), _DB_METODA_JMENEM))
    for m in re.finditer(r"(?<![\w$])exec(?![\w$])", maska):
        if pred(m.start()).endswith("."):
            continue  # a member: the rule above
        if not (pred(m.start()).endswith(("{", ",", ";", "}")) and (_DEFINICE_METODY.match(maska, m.end())
                                                                    or _ZA_FUNKCI.match(maska, m.end()))):
            nalezy.append((m.start(), _DB_METODA_JMENEM))
    # Computed member access: called, or naming a method of the binding.
    for m in re.finditer(r"(?<=[\w$)\]])\s*\[", maska):
        slovo = re.search(r"([A-Za-z_$][\w$]*)$", pred(m.start()))
        if slovo and slovo.group(1) in _REGEX_PO_SLOVE:  # `return [...]`: an array, not a member
            continue
        konec = _par(maska, m.end() - 1)
        klic = text[m.end():konec - 1].strip()
        if _SKRYVA_VOLANI.match(maska, konec):
            nalezy.append((m.start(), _SKRYTE_VOLANI))
        elif _LITERAL.fullmatch(klic) and _js_text(klic[1:-1]) in _DB_METODY:
            nalezy.append((m.start(), _DB_TVAR))
    for m in re.finditer(r"(?<![\w$.])Reflect(?![\w$])|(?<![\w$])env\s*\[", maska):
        nalezy.append((m.start(), _SKRYTE_VOLANI))
    # env as a whole handed to something that lists or copies it.
    aliasy = "|".join(sorted(re.escape(a) for a in _aliasy_env(maska)))
    # Before the name: not a member (`a.env`), but the dots of a spread are no member.
    cely = rf"(?:(?:context|ctx)\s*\.\s*env|(?:(?<=\.\.\.)|(?<![\w$.]))(?:{aliasy}))(?![\w$])(?!\s*\.)"
    for m in re.finditer(r"(?<![\w$.])(?:Object|JSON)\s*\.\s*[A-Za-z]+\s*\(", maska):
        if re.search(cely, maska[m.end():_par(maska, m.end() - 1)]):
            nalezy.append((m.start(), _ENV_VYCET))
    for m in re.finditer(rf"\.\.\.\s*{cely}|(?<![\w$])in\s+{cely}\s*\)", maska):
        nalezy.append((m.start(), _ENV_VYCET))
    return nalezy


def _sablonove() -> set[str]:
    """The template's own server files: accepted only with the template's
    content (kontroly_ze_sablony takes a changed one out of these sets), so
    a query or an address in them was reviewed with the template."""
    return VEREJNA_API_SABLONY | HRANICE_SABLONY | SUROVA_D1_SMI | SABLONA_VOLA | MODULY_SABLONY


def _zkontroluj_sql(root: Path, balik: set[Path] | None = None) -> tuple[list[str], list[str]]:
    """(chyby, výjimky mimo-uzivatele that were honoured). `balik`: the
    files the server bundles (_zkontroluj_importy) — one of them may lie in
    web/ and be read by the page too."""
    chyby: list[str] = []
    vyjimky: list[str] = []
    s_uzivatelem = _tabulky_s_uzivatelem(root)
    objednavky = _objednavky_predplatneho(root)
    konstanty = _Konstanty(root)
    if balik is None:
        balik = set()
        _zkontroluj_importy(root, balik)
    for path in _soubory(root, root, (".js", ".mjs")):
        rel = _rel(root, path)
        if (rel.startswith("web/") and path not in balik) or rel in HRANICE_SABLONY:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        maska, regexy, nejasne = _rozbor(text)
        radky = text.splitlines()
        objekty, jmena = _z_pozadavku(maska, text)
        for pozice, druh in nejasne:
            chyby.append(f"{rel}:{_radek(text, pozice)}: {_NEJASNE[druh]}")
        for pozice, duvod in _pristup_k_db(maska, text, regexy):
            chyby.append(f"{rel}:{_radek(text, pozice)}: {duvod}")
        for m in re.finditer(r"\.\s*bind\s*\(", maska):
            argumenty = text[m.end():_par(maska, m.end() - 1) - 1]
            zdroj = _id_z_pozadavku(argumenty, objekty, jmena)
            if zdroj:
                chyby.append(f"{rel}:{_radek(text, m.start())}: .bind() dostává uživatele z požadavku "
                             f"({zdroj[:60]}) — kdo volá, si tím vybere cizí účet. Vlastníka ber jen "
                             "z přihlášení (data.uzivatel.id).")
        for m in re.finditer(r"\.prepare\s*\(", maska):
            arg, _ = _argument(text, m.end())
            radek = _radek(text, m.start())
            kde = f"{rel}:{radek}"
            sql, problem = _sql_z_argumentu(arg, konstanty.v(rel, m.start()), rel in IDENTIFIKATORY_SMI)
            if problem:
                chyby.append(f"{kde}: {problem}")
                continue
            sql = _bez_komentaru(sql)
            for zapis in _chranene_zapisy(rel, sql, objednavky):
                chyby.append(f"{kde}: {zapis} — účty, přihlášení, předplatné, platby a záznamy o e-mailech zapisuje jen šablona "
                             "(přihlášení, platební workflow); kód produktu je jen čte.")
            dotcene = _jmena_v_sql(sql) & s_uzivatelem
            dotaz = _Dotaz(sql, s_uzivatelem | {"uzivatele"})
            if dotaz.hluboky:
                chyby.append(f"{kde}: dotaz má příliš mnoho poddotazů nebo závorek v sobě — rozděl ho na "
                             "víc dotazů nebo na části WITH.")
                continue
            if re.search(r"\buzivatel_id\b", sql) or not dotcene:
                dotcene = set() if rel in _sablonove() else dotaz.chybi
            if dotcene:
                if _vyjimka_u(radky, radek):
                    vyjimky.append(f"{kde}: mimo-uzivatele ({', '.join(sorted(dotcene))})")
                    continue
                pripojene = dotcene & dotaz.vnejsi
                ostatni = dotcene - pripojene | dotcene & dotaz.jinde
                rady = []
                if ostatni:
                    pro = f" pro {', '.join(sorted(ostatni))}" if pripojene else ""
                    rady.append(f"Podmínka „uzivatel_id = ?“{pro} (u tabulky uzivatele „id = ?“ nebo „email = ?“) "
                                "patří do WHERE spojená přes AND, zvlášť v každé části UNION a v každém poddotazu, "
                                "který se neváže na okolní dotaz.")
                if pripojene:
                    sloupec = " / ".join(s for s, je in (("uzivatel_id", pripojene - {"uzivatele"}),
                                                         ("id", "uzivatele" in pripojene)) if je)
                    rady.append(f"Vnějším spojením připojené {', '.join(sorted(pripojene))} omez v poddotazu přímo "
                                f"ve spojení: „LEFT JOIN (SELECT … FROM tabulka WHERE {sloupec} = ?) t ON …“; "
                                "jejich podmínka až za spojením by z výsledku vyhodila řádky bez záznamu.")
                rada = " ".join(rady)
                chyby.append(f"{kde}: dotaz na {', '.join(sorted(dotcene))} nefiltruje podle uzivatel_id "
                             f"— jeden zákazník by viděl nebo měnil data druhého. {rada} (Je-li to záměr, "
                             "napiš přímo nad dotaz komentář „mimo-uzivatele: důvod“.)")
    return chyby, vyjimky


# --- who may call which endpoint ---------------------------------------------

# A handler reaches data when it uses anything of the request context — the
# database, the signed-in user, the bindings, the request, under whatever
# name its parameter has — itself or through a helper. Only a handler that ignores all of it
# (a CORS preflight) needs no guard.
_SAHA_NA_DATA = re.compile(r"\b(?:context|ctx|env|request|data|params|DB)\b|\.prepare\s*\(|uzivatel")


def _bez_predani(telo: str, parametry: set[str], v_poradku: set[str]) -> str:
    """A handler's body without the calls that hand its own context, as it
    came, to a handler of the file that passed (HEAD answering as GET).
    What is left — anything done before the call too — needs a check of its
    own."""
    if len(parametry) != 1:
        return telo
    predani = re.compile(rf"(?<![\w$.])(onRequest\w*)\s*\(\s*{re.escape(next(iter(parametry)))}\s*\)")
    return predani.sub(lambda m: "" if m.group(1) in v_poradku else m.group(0), telo)


def _zkontroluj_pristup(root: Path, manifest: dict) -> list[str]:
    api = root / "functions" / "api"
    if not api.exists():
        return []
    chyby: list[str] = []
    verejna = set(VEREJNA_API_SABLONY)
    for polozka in manifest.get("verejna_api") or []:
        soubor = (polozka or {}).get("soubor", "") if isinstance(polozka, dict) else ""
        if not soubor or not (polozka.get("proc") or "").strip():
            chyby.append("data-manifest.json: každá položka verejna_api potřebuje soubor a proc "
                         "(proč endpoint smí volat i nepřihlášený).")
            continue
        verejna.add(soubor.replace("\\", "/"))
    for path in _soubory(root, api, (".js", ".mjs")):
        rel = _rel(root, path)
        text = path.read_text(encoding="utf-8", errors="replace")
        maska = _maska(text)
        handlery, necitelne = _handlery(maska)
        for pozice in necitelne if rel not in VEREJNA_API_SABLONY else []:
            chyby.append(f"{rel}:{_radek(text, pozice)}: handler zapiš přímo jako „export async function "
                         "onRequestGet(context) { … }“ — jiný vývoz (seznam, pole, hodnota odjinud) kontrola "
                         "nepřečte.")
        if not handlery:
            continue
        if rel in verejna:
            # The template's public endpoints write by design (logging in,
            # the report form, counters); a product's own public endpoint
            # only reads — a write without an account is open to anyone.
            zapisove = sorted(h for h in handlery if _ZAPISOVE.match(h))
            if rel not in VEREJNE_ZAPISY and zapisove:
                chyby.append(f"{rel}: veřejný endpoint (verejna_api) přijímá zápis ({', '.join(zapisove)}) — "
                             "bez přihlášení smí produkt jen číst.")
            continue
        funkce = _funkce(maska)
        strazci = _strazci(root, path, text, maska, funkce)
        v_poradku = {jmeno for jmeno, (od, do, _) in handlery.items() if _STRAZ.search(maska[od:do])
                     or any(re.search(rf"\b{re.escape(s)}\s*\(", maska[od:do]) for s in strazci)}

        def saha_na_data(jmeno: str) -> bool:
            od, do, parametry = handlery[jmeno]
            telo = _bez_predani(maska[od:do], parametry, v_poradku)
            # What the handler reaches through local helpers counts as its own.
            dosah, fronta, videno = telo, [telo], {jmeno}
            while fronta:
                kus = fronta.pop()
                nove = {f for f, _, _ in funkce if f not in videno and re.search(rf"\b{re.escape(f)}\s*\(", kus)}
                videno |= nove
                for f, fod, fdo in funkce:
                    if f in nove:
                        dosah += maska[fod:fdo]
                        fronta.append(maska[fod:fdo])
            pouziva = set(re.findall(r"[A-Za-z_$][\w$]*", telo)) & (parametry | {"arguments"})
            return bool(pouziva or _SAHA_NA_DATA.search(dosah) or _VOLANI_HANDLERU.search(telo))

        nove_v_poradku = {None}
        while nove_v_poradku:
            nove_v_poradku = {jmeno for jmeno in handlery if jmeno not in v_poradku and not saha_na_data(jmeno)}
            v_poradku |= nove_v_poradku
        for jmeno, (od, _, _) in sorted(handlery.items()):
            if jmeno in v_poradku:
                continue
            chyby.append(f"{rel}:{_radek(text, od)}: {jmeno} — endpoint neověřuje přihlášeného uživatele "
                         "(if (!data.uzivatel) return json(…, 401) v každém handleru, ne jen v jednom "
                         "v souboru) — nebo soubor uveď ve verejna_api s důvodem.")
    return chyby


# --- the browser side ----------------------------------------------------------

_XSS = [
    (re.compile(r"\.outerHTML\s*\+?="), "outerHTML"),
    (re.compile(r"\binsertAdjacentHTML\s*\("), "insertAdjacentHTML"),
    (re.compile(r"\bdocument\s*\.\s*write(?:ln)?\s*\("), "document.write"),
    (re.compile(r"(?<![\w.])eval\s*\("), "eval"),
    (re.compile(r"\bnew\s+Function\s*\("), "new Function"),
    (re.compile(r"\bset(?:Timeout|Interval)\s*\(\s*[\"'`]"), "setTimeout s textem"),
    (re.compile(r"\b(?:createContextualFragment|setHTMLUnsafe|parseHTMLUnsafe)\b"), "vložení HTML z textu"),
    (re.compile(r"\bsrcdoc\b"), "srcdoc"),
    (re.compile(r"[\"'`](?:inner|outer)HTML[\"'`]|\b(?:inner|outer)HTML\s*:|"
                r"\.(?:inner|outer)HTML\s*(?:\|\||&&|\?\?)="), "innerHTML jinak než „prvek.innerHTML = …“"),
    (re.compile(r"\bfetch\s*\(\s*[\"'`]\s*(?:https?:)?//"), "požadavek na cizí server"),
]

# A script URL in an attribute or a URL property, written any way the
# browser still reads as one: quoted or not, after a space or a "/",
# with HTML entities or JS escapes, with tabs and newlines inside.
_URL_HODNOTA = r"""("[^"]*"|'[^']*'|`[^`]*`|[^\s>"'`]+)"""
_URL_ATRIBUT = re.compile(r"(?i)(?<![\w-])(?:href|src|action|formaction|xlink:href|poster|background)\s*=\s*"
                          + _URL_HODNOTA)
_URL_VOLANI = re.compile(r"(?i)\bsetAttribute(?:NS)?\s*\([^,()]*?[\"'](?:href|src|action|formaction|xlink:href)"
                         r"[\"']\s*,\s*" + _URL_HODNOTA
                         + r"|\blocation\s*(?:\.\s*(?:assign|replace)\s*\(\s*|=\s*)" + _URL_HODNOTA
                         + r"|\bwindow\s*\.\s*open\s*\(\s*" + _URL_HODNOTA)


def _skriptova_adresa(hodnota: str) -> bool:
    """Does this attribute value or string open a script when followed?"""
    import html

    v = hodnota.strip()
    if len(v) >= 2 and v[0] in "\"'`" and v[-1] == v[0]:
        v = v[1:-1]
    v = _js_text(v)  # as the engine reads the string
    v = html.unescape(v)
    v = re.sub(r"[\x00-\x20]", "", v).lower()
    return v.startswith(("javascript:", "vbscript:"))


_SKRIPT_STRANKY = re.compile(r"(?is)<script\b([^>]*)>(.*?)</script")


_TABULKA_ZNAKU = re.compile(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
                            r"(?:new\s+Map\s*\(|Object\s*\.\s*freeze\s*\(|\{|\[)")


def _skripty(path: Path, text: str) -> list[tuple[int, int]]:
    """Where the code of a file stands: all of a .js, the scripts of a page."""
    if path.suffix.lower() in (".js", ".mjs"):
        return [(0, len(text))]
    return [(m.start(2), m.end(2)) for m in _SKRIPT_STRANKY.finditer(text) if not _DATOVY_SKRIPT.search(m.group(1))]


def _maska_stranky(text: str, skripty: list[tuple[int, int]]) -> str:
    """The text with its scripts masked, everything around them as it is."""
    ven, konec = [], 0
    for od, do in skripty:
        ven += [text[konec:od], _maska(text[od:do])]
        konec = do
    return "".join(ven) + text[konec:]


def _escapuje(kod: str) -> bool:
    """Whether this code has a function that turns text into safe HTML:
    replace (or split + join) that writes both &lt; and &amp; — in the call
    itself, or in a table or a function the call names."""
    maska = _maska(kod)
    texty: list[str] = []
    videno: set[str] = set()
    fronta = [(m.end(), _par(maska, m.end() - 1))
              for m in re.finditer(r"\.\s*(?:replace(?:All)?|join)\s*\(", maska)]
    deklarace: dict[str, list[tuple[int, int]]] = {}
    for m in _TABULKA_ZNAKU.finditer(maska):
        deklarace.setdefault(m.group(1), []).append((m.end() - 1, _par(maska, m.end() - 1)))
    for jmeno, od, do in _funkce(maska):
        deklarace.setdefault(jmeno, []).append((od, do))
    while fronta:
        od, do = fronta.pop()
        # The texts of the code: a quote the mask kept opens a string, not a comment.
        texty += [kod[od + s.start() + 1:od + s.end() - 1]
                  for s in re.finditer(r"([\"'`])\s*\1", maska[od:do])]
        nove = set(re.findall(r"(?<![\w$.])[A-Za-z_$][\w$]*", maska[od:do])) - videno
        videno |= nove
        fronta += [kde for jmeno in nove for kde in deklarace.get(jmeno, [])]
    return any("&lt;" in t for t in texty) and any("&amp;" in t for t in texty)


def _jen_vyprazdneni(text: str, maska: str, pozice: int) -> bool:
    """Is the value assigned at `pozice` an empty text and nothing more?"""
    if text[pozice:pozice + 2] not in ('""', "''", "``"):
        return False
    zbytek = maska[pozice + 2:]
    dal = zbytek.lstrip()
    if not dal or dal[0] in ";,)}\"'<":
        return True
    # A new line ends the statement only where the next one starts with a word.
    return "\n" in zbytek[:len(zbytek) - len(dal)] and (dal[0].isalnum() or dal[0] in "_$") \
        and not re.match(r"(?:in|instanceof)\b", dal)


def _zkontroluj_web(root: Path, preskocit: set[Path]) -> list[str]:
    chyby: list[str] = []
    for path in _soubory(root, root / "web", (".js", ".mjs", ".html", ".htm")):
        if path.resolve() in preskocit:
            continue
        rel = _rel(root, path)
        text = path.read_text(encoding="utf-8", errors="replace")
        skripty = _skripty(path, text)
        maska = _maska_stranky(text, skripty)
        # innerHTML with content is refused only where the file has no HTML
        # escaping at all. Whether every value goes through it is beyond a
        # regex — that is the security review's job, and it is told so.
        escapuje = any(_escapuje(text[od:do]) for od, do in skripty)
        radky_html = []
        for m in re.finditer(r"\.innerHTML\s*(\+?=)(?!=)\s*", text):
            if m.group(1) == "=" and _jen_vyprazdneni(text, maska, m.end()):
                continue  # clearing a container is fine
            radky_html.append(str(_radek(text, m.start())))
        if radky_html and not escapuje:
            chyby.append(f"{rel}:{','.join(radky_html[:6])}: innerHTML s obsahem a soubor nemá žádné "
                         "escapování (&lt; &amp;) — data vkládej přes textContent / createElement, "
                         "nebo každou hodnotu přes funkci zapsanou v tomhle souboru: const esc = (s) => "
                         "String(s).replace(/&/g, \"&amp;\").replace(/</g, \"&lt;\").replace(/\"/g, \"&quot;\"); "
                         "jinak je to XSS.")
        for vzor, nazev in _XSS:
            for m in vzor.finditer(text):
                chyby.append(f"{rel}:{_radek(text, m.start())}: {nazev} — zakázané (spouští nebo vkládá "
                             "kód z textu).")
        for vzor in (_URL_ATRIBUT, _URL_VOLANI):
            for m in vzor.finditer(text):
                hodnota = next(g for g in m.groups() if g is not None)
                if _skriptova_adresa(hodnota):
                    chyby.append(f"{rel}:{_radek(text, m.start())}: javascript: odkaz — zakázané (spouští "
                                 "kód z textu).")
    return chyby


def _zkontroluj_hlavicky(root: Path) -> list[str]:
    """Both templates (once only the one with a database): the browser itself
    refuses to send data anywhere but the product's own /api/ — the second
    wall behind the network check, and the one that holds when a regex
    misses. The static template's pages run scripts and send the report
    form too, and the firm's web is built on it."""
    if not (root / "web").exists():
        return []
    soubor = root / "web" / "_headers"
    if not soubor.exists():
        return ["web/_headers chybí — nese Content-Security-Policy (stavitel ho obnovuje ze šablony)."]
    # Header lines only: the file's own comment explains connect-src, and a
    # deleted directive must not pass because the comment still names it.
    text = "\n".join(r for r in soubor.read_text(encoding="utf-8", errors="replace").splitlines()
                     if not r.lstrip().startswith("#"))
    chyby = []
    chybi = [c for c in _CSP_NUTNE if c not in text]
    if "Content-Security-Policy" not in text or chybi:
        chyby.append(f"web/_headers: Content-Security-Policy nemá {', '.join(chybi) or 'hlavičku'} — "
                     "soubor je ze šablony, neupravuje se.")
    m = re.search(r"connect-src([^;\n]*)", text)
    cizi = sorted(set(m.group(1).split()) - _CONNECT_POVOLENE) if m else []
    if cizi:
        chyby.append(f"web/_headers: connect-src povoluje {', '.join(cizi)} — smí jen 'self' a "
                     "https://play.google.com/billing; soubor je ze šablony, neupravuje se.")
    for jmeno, hodnota in _HLAVICKY_NUTNE:
        m = re.search(rf"^\s*{jmeno}\s*:(.*)$", text, re.MULTILINE | re.IGNORECASE)
        if not m or hodnota not in m.group(1):
            chyby.append(f"web/_headers: chybí {jmeno}{': ' + hodnota if hodnota else ''} — "
                         "soubor je ze šablony, neupravuje se.")
    return chyby


# Inline code on a page: a <script> without src (JSON data blocks aside) and
# on…= handler attributes. Every one of them keeps 'unsafe-inline' in the
# CSP, and with it the CSP stops nothing that got into the page as markup.
_INLINE_SKRIPT = re.compile(r"<script\b(?![^>]*\bsrc\s*=)([^>]*)>", re.IGNORECASE)
_DATOVY_SKRIPT = re.compile(r"\btype\s*=\s*[\"']?application/(?:ld\+)?json", re.IGNORECASE)
# Any on…= attribute: after whitespace, "/" or a quote (a browser takes
# <svg/onload=…> and <img alt="x"onerror=…> as attributes too), with a
# value quoted or not.
_OBSLUHA = re.compile(r"""[\s/"']on[a-z]+\s*=""", re.IGNORECASE)


def inline_skripty(root: Path | None = None) -> list[str]:
    """Pages with inline scripts or handlers — a warning, never an error:
    builder-made pages have them (Pneusklad's app lives in one), and on the
    live domains Cloudflare inserts an inline script of its own, so the CSP
    keeps 'unsafe-inline' for now. The list is what has to go into .js files
    (handlers into addEventListener) before it can be dropped."""
    root = Path(root or Path(__file__).resolve().parent)
    vysledek = []
    for path in _soubory(root, root / "web", (".html", ".htm")):
        text = path.read_text(encoding="utf-8", errors="replace")
        skripty = sum(1 for m in _INLINE_SKRIPT.finditer(text) if not _DATOVY_SKRIPT.search(m.group(1)))
        obsluhy = sum(len(_OBSLUHA.findall(tag)) for tag in re.findall(r"<[A-Za-z][^>]*>", text))
        if skripty or obsluhy:
            vysledek.append(f"{_rel(root, path)}: inline skripty {skripty}, obsluhy on…= {obsluhy} — "
                            "dokud tu jsou, CSP musí povolit 'unsafe-inline' (patří do .js a addEventListener).")
    return vysledek


# --- what the server code bundles -------------------------------------------
# Everything outside web/ that functions/ can reach is bundled into the
# Worker, and a module specifier is read from disk wherever it points. Only
# files of the repository itself belong there: a specifier that is an
# absolute path, a drive letter, a URL with a scheme or a "../" leading out
# of the repository is refused, and so is one the check cannot read (built
# from a variable). Packages only when the repository declares them.
#
# This is a sieve over the source text, and the source is not what the
# bundler reads: a JS string decodes its escapes, and an identifier may be
# spelled with them too — a pattern sees one thing, the bundler another.
# So a specifier holding any backslash, and server code holding one outside
# a string, comment or regex, is refused outright instead of decoded: no
# server file of the templates or the products needs either, and a decoder
# that misses one form is the hole again. On the mini PC the last word is
# not this sieve but the bundler itself (uat_kontrola.vstupy_bundlu_mimo:
# every file esbuild actually loads must lie inside the product).

_SERVEROVE = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx")
# What the rest of this check reads as server code. wrangler bundles and
# routes .ts, .tsx and .jsx too, and every other rule here (login, SQL,
# keys, AI) looked only at .js and .mjs — a handler named .ts passed them
# all (audit 12. 12. 2026, C-01). Refusing the other suffixes is cheaper
# and surer than teaching every rule TypeScript; no template or product
# uses them.
_SERVEROVE_CTENE = (".js", ".mjs")
# Modules of the runtime a product may import: none of them opens a
# connection or runs code from text.
_MODULY_BEHU = {"node:assert", "node:buffer", "node:crypto", "node:events", "node:path", "node:querystring",
                "node:string_decoder", "node:url", "node:util"}
_RIDICI_ZNAKY = re.compile(r"[\x00-\x1f\x7f]")


def _cil_importu(rel: str, spec: str, balicky: set[str]) -> str | None:
    """Why this specifier may not be bundled, or None when it may. `spec`
    is the literal as written in the source, escapes undecoded."""
    import posixpath
    from urllib.parse import unquote

    if "\\" in spec:
        return "zpětné lomítko nebo escape v cestě (bundler ji čte jinak, než jak je napsaná)"
    if _RIDICI_ZNAKY.search(spec):
        return "řídicí znak v cestě"
    s = unquote(spec.strip())
    if "\\" in s or _RIDICI_ZNAKY.search(s):
        return "zakódované zpětné lomítko nebo řídicí znak v cestě"
    s = re.split(r"[?#]", s, maxsplit=1)[0]
    if not s:
        return "prázdná cesta"
    schema = re.match(r"^([A-Za-z][A-Za-z0-9+.\-]*):", s)
    if schema and s.lower().startswith("cloudflare:workers"):
        # Its `env` carries every binding outside any request — the raw
        # database too, read at module load before the template's guard ever
        # ran (tried on the local runtime, 13. 12. 2026).
        return "modul cloudflare:workers dává vazby mimo požadavek, i databázi bez hranice šablony"
    if schema:
        if s in _MODULY_BEHU:
            return None
        if schema.group(1).lower() in ("node", "cloudflare"):
            return "tenhle modul běhového prostředí produkt nepotřebuje (síť jen přes fetch)"
        return "cesta se schématem nebo písmenem disku"
    if s.startswith("/"):
        return "absolutní cesta"
    if s.startswith("./") or s.startswith("../") or s in (".", ".."):
        cil = posixpath.normpath(posixpath.join(posixpath.dirname(rel), s))
        return "cesta mimo repozitář" if cil == ".." or cil.startswith("../") else None
    casti = s.split("/")
    if ".." in casti or "." in casti:
        return "cesta mimo repozitář"
    jmeno = "/".join(casti[:2]) if s.startswith("@") else casti[0]
    return None if jmeno in balicky else "balíček, který repozitář nedeklaruje (package.json)"


def _balicky(root: Path) -> set[str]:
    try:
        data = json.loads((root / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    if not isinstance(data, dict):
        return set()
    return {k for sekce in ("dependencies", "devDependencies") if isinstance(data.get(sekce), dict)
            for k in data[sekce]}


def _retezec(text: str, maska: str, start: int) -> tuple[str | None, int]:
    """(content of the string literal whose quote is at `start`, its end).
    None when the literal holds ${…} or does not close on its line."""
    uvozovka = maska[start]
    konec = maska.find(uvozovka, start + 1)
    if konec < 0 or "\n" in maska[start:konec] or "${" in maska[start:konec]:
        return None, start + 1
    return text[start + 1:konec], konec + 1


def _vstupy_balicku(root: Path) -> list[Path]:
    """Where the bundler starts: every server file under functions/, and an
    advanced-mode web/_worker.js (a file or a folder) when there is one."""
    vstupy = [p for p in _soubory(root, root, _SERVEROVE) if _rel(root, p).startswith("functions/")]
    worker = root / "web" / "_worker.js"
    if worker.is_file():
        vstupy.append(worker)
    elif worker.is_dir():
        vstupy += list(_soubory(root, worker, _SERVEROVE))
    return vstupy


# What functions/ may hold. wrangler turns every .js/.mjs/.ts/.tsx/.jsx
# under it into a route, and a web/_worker.js switches Pages to advanced
# mode, where functions/ — the template's _middleware.js with its checks of
# origin, sessions and limits — is ignored altogether (audit 12. 12. 2026,
# C-01). So an allowlist, not a list of what to fear: code the rules above
# read (.js, .mjs) and data (.json), routes only under api/ plus the
# template's root middleware. Every live product already fits it.
_FUNKCE_PRIPONY = {".js", ".mjs", ".json"}
_FUNKCE_MIMO_API = {"functions/_middleware.js"}
# What an import may take from functions/ although everything else there is
# a route: wrangler makes one only of .js/.mjs/.ts/.tsx/.jsx, bundles .json
# as a value and .txt as a text module (a string, also when it holds code;
# Pages takes no module rules of the project's own that would change it).
# Only these two — the test runs a .txt with code in it on the pinned
# wrangler. This is the import alone: a .txt lying in functions/ is still
# refused by _FUNKCE_PRIPONY.
_DATA_VEDLE_TRASY = {".json", ".txt"}


def _smi_do_balicku(rel: str) -> bool:
    """Whether a file the bundle pulls in lies where uat_kontrola's copy for
    the local run has it (_KOPIE_SLOZKY there): functions/, a module web/
    shares with the page, or a .js/.mjs module in the repository's root (db/
    holds SQL, not code). Anything else would build in CI and not on the
    mini PC — said here, the builder hears it at once."""
    casti = rel.split("/")
    if len(casti) == 1:
        return re.fullmatch(r"[A-Za-z0-9_][\w\-]*\.m?js", casti[0]) is not None
    return casti[0] in ("functions", "web")


def _zkontroluj_serverove_soubory(root: Path) -> list[str]:
    chyby: list[str] = []
    funkce = root / "functions"
    for path in sorted(funkce.rglob("*")) if funkce.is_dir() else []:
        if not path.is_file():
            continue
        rel = _rel(root, path)
        if any(c in _PRESKOCIT_ADRESARE or c.startswith(".") for c in rel.split("/")):
            chyby.append(f"{rel}: skrytá složka, mezipaměť nebo balíčky ve functions/ — wrangler z nich udělá "
                         "adresu jako z čehokoli jiného; do functions/ patří jen kód aplikace.")
        elif path.suffix.lower() not in _FUNKCE_PRIPONY:
            chyby.append(f"{rel}: ve functions/ smí být jen .js, .mjs a data .json — jinou příponu wrangler "
                         "přibalí nebo z ní udělá adresu, ale kontroly CI ji nečtou.")
        elif not rel.startswith("functions/api/") and rel not in _FUNKCE_MIMO_API:
            chyby.append(f"{rel}: serverový kód patří do functions/api/ (mimo ni jen middleware šablony).")
    worker = root / "web" / "_worker.js"
    if worker.exists():
        chyby.append("web/_worker.js: Worker v pokročilém režimu Pages vypne functions/ i s middlewarem "
                     "šablony — produkt ho mít nesmí.")
    return chyby


# Files that tell a module resolver where an import "really" leads. Each
# resolver reads them its own way — esbuild prefers package.json "browser",
# Node's resolve (which wrangler runs again for .txt/.html/.bin/.wasm
# imports) takes "main", either may honour "exports"/"imports" or tsconfig
# paths — so a folder with one can send the same import to a different file
# in every tool, and a gate that asks one tool learns nothing about the
# other (revision of #443, round 2). No template or live product has any
# in its web/, functions/ or db/.
_RESOLVER_CTE = {"package.json", "tsconfig.json", "jsconfig.json", "node_modules"}


def _zkontroluj_resolver(root: Path) -> list[str]:
    chyby: list[str] = []
    for slozka in ("web", "functions", "db"):
        for kde, adresare, soubory in os.walk(root / slozka):
            for jmeno in sorted(adresare + soubory):
                if jmeno.lower() in _RESOLVER_CTE:
                    rel = _rel(root, Path(kde) / jmeno)
                    chyby.append(f"{rel}: podle tohohle souboru bundler a wrangler hledají moduly, každý jinak — "
                                 "ve web/, functions/ a db/ ho produkt mít nesmí; importuj soubor jeho "
                                 "skutečnou cestou.")
            adresare[:] = [a for a in adresare if a.lower() not in _RESOLVER_CTE]
    return chyby


def _soubor_importu(root: Path, rel: str, spec: str) -> Path | None:
    """The repository file a relative specifier names, found the way the
    bundler finds it (as written, with a server suffix, index.*), or None."""
    import posixpath
    from urllib.parse import unquote

    s = re.split(r"[?#]", unquote(spec.strip()).replace("\\", "/"), maxsplit=1)[0]
    if not (s.startswith("./") or s.startswith("../")):
        return None
    cil = posixpath.normpath(posixpath.join(posixpath.dirname(rel), s))
    if cil == ".." or cil.startswith("../"):
        return None
    zaklad = root / cil
    for kandidat in ([zaklad] + [zaklad.with_name(zaklad.name + k) for k in _SERVEROVE]
                     + [zaklad / f"index{k}" for k in _SERVEROVE]):
        if kandidat.is_file():
            return kandidat
    return None


def _zkontroluj_importy(root: Path, balik: set[Path] | None = None) -> list[str]:
    """Only what reaches the bundle: functions/ (and web/_worker.js) and
    every repository file they import, transitively. A script in the
    repository that nothing there imports (a test run by hand with Node) is
    never uploaded, so it is not this check's business. `balik`, when
    given, receives those files — the name check reads the same set."""
    chyby: list[str] = []
    balicky = _balicky(root)
    fronta = _vstupy_balicku(root)
    videno: set[Path] = set()
    while fronta:
        path = fronta.pop()
        if path in videno or path.suffix.lower() not in _SERVEROVE:
            continue
        videno.add(path)
        rel = _rel(root, path)
        text = path.read_text(encoding="utf-8", errors="replace")
        maska = _maska(text)

        def nalez(pozice: int, duvod: str, spec: str | None = None) -> None:
            co = f"import „{spec[:80]}“" if spec is not None else "import"
            chyby.append(f"{rel}:{_radek(text, pozice)}: {co} — {duvod}; kód produktu smí přibalit jen "
                         "soubory vlastního repozitáře.")

        if path.suffix.lower() not in _SERVEROVE_CTENE:
            chyby.append(f"{rel}: přibalený serverový soubor s příponou {path.suffix} — kontroly CI čtou "
                         "jen .js a .mjs; napiš ho jako .js.")
        if not _smi_do_balicku(rel):
            chyby.append(f"{rel}: přibalený serverový soubor mimo functions/, web/ a .js/.mjs v kořeni "
                         "repa — jinde serverový kód nesmí být; přesuň ho tam.")
        # wrangler's `assets:` imports copy a whole folder into the served
        # site; no product uses them. Raw text and decoded escapes, wherever
        # it stands: no masking decides whether this is code.
        if "assets:" in text or "assets:" in _js_text(text):
            chyby.append(f"{rel}: „assets:“ v serverovém kódu — wrangler by do webu zkopíroval celou složku; "
                         "produkt ho nesmí použít.")
        # Outside strings, comments and regexes a backslash is only an
        # escaped identifier — `require(…)` is require to the bundler
        # and invisible to every pattern below.
        escape = maska.find("\\")
        if escape >= 0:
            chyby.append(f"{rel}:{_radek(text, escape)}: escape (\\u…) v kódu mimo řetězec — jméno, které "
                         "kontrola nepřečte; napiš ho obyčejnými písmeny.")

        def dalsi(spec: str, pozice: int) -> None:
            cil = _soubor_importu(root, rel, spec)
            if cil is None:
                return
            cil_rel = _rel(root, cil)
            sablona = rel in HRANICE_SABLONY | SUROVA_D1_SMI | SABLONA_VOLA
            if cil_rel == "d1_hranice.js" and not sablona:
                nalez(pozice, "databázi bez hranice (d1_hranice.js) bere jen kód šablony, který zapisuje "
                      "účty, platby a kredity — produkt používá env.DB", spec)
            elif not sablona and cil_rel in SUROVA_D1_SMI:
                nalez(pozice, "tenhle modul šablony zapisuje účty, platby nebo kredity za účet, který mu "
                      "volající předá — volá ho jen kód šablony; produkt používá jeho /api/… trasu", spec)
            # (Data beside a route is no route: nothing in it runs — _DATA_VEDLE_TRASY.)
            elif (not sablona and cil_rel.startswith("functions/")
                  and cil.suffix.lower() not in _DATA_VEDLE_TRASY):
                nalez(pozice, "soubor z functions/ je trasa — import by ji spustil s identitou, kterou "
                      "podstrčí volající; sdílený kód patří do souboru v kořeni repa (spolecne.js)", spec)
            fronta.append(cil)

        # Static forms: `… from "x"` (import and export) and `import "x"`.
        for m in re.finditer(r"\bfrom\s*([\"'])|\bimport\s*([\"'])", maska):
            spec, _ = _retezec(text, maska, m.end() - 1)
            if spec is None:
                nalez(m.start(), "cestu nejde přečíst")
                continue
            duvod = _cil_importu(rel, spec, balicky)
            if duvod:
                nalez(m.start(), duvod, spec)
            else:
                dalsi(spec, m.start())
        # Calls with a path: import(…), require(…), new URL(…, import.meta.url).
        for m in re.finditer(r"\bimport\s*\(|\brequire\s*\(|\bnew\s+URL\s*\(", maska):
            if m.group(0).startswith("new"):
                konec = _par(maska, m.end() - 1)
                if not re.search(r"\bimport\s*\.\s*meta\b", maska[m.end():konec]):
                    continue
            zacatek = m.end() + len(maska[m.end():]) - len(maska[m.end():].lstrip())
            if zacatek >= len(maska) or maska[zacatek] not in "\"'`":
                nalez(m.start(), "cesta z proměnné — kontrola ji nepřečte")
                continue
            spec, za = _retezec(text, maska, zacatek)
            if spec is None or maska[za:].lstrip()[:1] not in (",", ")"):
                nalez(m.start(), "cesta z proměnné — kontrola ji nepřečte")
                continue
            duvod = _cil_importu(rel, spec, balicky)
            if duvod:
                nalez(m.start(), duvod, spec)
            else:
                dalsi(spec, m.start())
    if balik is not None:
        balik |= videno
    return chyby


# --- Names a server file calls ---------------------------------------------
# A call to a name the file never declared nor imported is a ReferenceError
# that no bundler, syntax check or test without that path ever reports: it
# fires only when the line runs. Inside a try/catch that fails closed it
# looks like a working limit — the AI relay of a live product answered every
# signed order with 429 for exactly this (a helper used, never imported).
# The rule is deliberately narrow so it can block: only calls of a bare name
# (not obj.name()), and a name counts as declared when it appears anywhere
# in the file in a binding position — scope is ignored, which can only hide
# a fault, never invent one.

_GLOBALNI = frozenset("""
Array ArrayBuffer AggregateError AbortController AbortSignal Atomics BigInt BigInt64Array BigUint64Array
Blob Boolean Buffer CompressionStream CustomEvent DataView Date DecompressionStream DOMException Error
EvalError Event EventTarget File FinalizationRegistry Float32Array Float64Array FormData Function
Headers HTMLRewriter Int8Array Int16Array Int32Array Map Number Object Promise Proxy RangeError
ReadableStream ReferenceError Reflect RegExp Request Response Set String Symbol SyntaxError
TextDecoder TextEncoder TransformStream TypeError URIError URL URLSearchParams Uint8Array
Uint8ClampedArray Uint16Array Uint32Array WeakMap WeakRef WeakSet WebSocket WebSocketPair
WritableStream atob btoa clearInterval clearTimeout decodeURI decodeURIComponent encodeURI
encodeURIComponent escape eval fetch isFinite isNaN parseFloat parseInt queueMicrotask
setInterval setTimeout structuredClone unescape
""".split())
# Words a "(" can follow without being a call of a name.
_NE_VOLANI = frozenset("""
if for while switch catch with return typeof void delete await yield function import super new in of
case throw async else do instanceof export class extends static get set constructor
""".split())
_JMENO = r"[A-Za-z_$][\w$]*"
_VOLANI_JMENA = re.compile(rf"(?<![\w$.])({_JMENO})\s*\(")
_DEKLARACE = re.compile(rf"\b(?:function\s*\*?|class)\s+({_JMENO})")
_PROMENNA = re.compile(r"\b(?:const|let|var)\s+")
# No quote or "(" before `from`: `import "x"` and import(…) bind nothing, and
# a lazy match from them would run on to some later `from` and swallow code.
_IMPORTY = re.compile(r"\bimport\s+([^;\"'`(]*?)\s*\bfrom\b")
_SIPKA_JEDNA = re.compile(rf"(?<![\w$.])({_JMENO})\s*=>")
_PRIRAZENI = re.compile(rf"(?<![\w$.])({_JMENO})\s*=(?![=>])")
_ZA_JMENEM = re.compile(rf"(?<![\w$.])({_JMENO})(?!\s*[\w$(:])")


def _jmena_v(usek: str) -> set[str]:
    """Identifiers of a binding pattern or parameter list: each one not
    followed by ':' (an object key) or '(' (a call in a default value)."""
    return {m.group(1) for m in _ZA_JMENEM.finditer(usek)}


def _deklarovana(maska: str, prirazeni: bool = True) -> set[str]:
    jmena = {m.group(1) for m in _DEKLARACE.finditer(maska)}
    for m in _IMPORTY.finditer(maska):
        cast = re.sub(rf"\b{_JMENO}\s+as\b", " ", m.group(1))  # `a as b` binds b
        jmena |= _jmena_v(cast.replace("*", " "))
    for m in _PROMENNA.finditer(maska):
        i = m.end()
        if i < len(maska) and maska[i] in "{[":
            jmena |= _jmena_v(maska[i:_par(maska, i)])
        else:
            n = re.match(_JMENO, maska[i:])
            if n:
                jmena.add(n.group(0))
    jmena |= {m.group(1) for m in _SIPKA_JEDNA.finditer(maska)}
    # `const a = 1, b = …` — the second declarator, and any other assignment.
    if prirazeni:
        jmena |= {m.group(1) for m in _PRIRAZENI.finditer(maska)}
    # Parameter lists: "( … )" followed by "=>" or "{" — a function, a method,
    # catch (e). An if/for/while head matches too; that only binds more.
    for m in re.finditer(r"\(", maska):
        konec = _par(maska, m.start())
        za = maska[konec:konec + 40].lstrip()
        if za.startswith("=>") or za.startswith("{"):
            jmena |= _jmena_v(maska[m.start() + 1:konec - 1])
    return jmena


def _nedeklarovana_volani(maska: str) -> list[tuple[int, str]]:
    znama = _deklarovana(maska) | _GLOBALNI | _NE_VOLANI
    out = []
    for m in _VOLANI_JMENA.finditer(maska):
        jmeno = m.group(1)
        if jmeno in znama:
            continue
        konec = _par(maska, m.end() - 1)
        if maska[konec:konec + 20].lstrip().startswith("{"):
            continue  # a method definition — name(params) { … }
        out.append((m.start(1), jmeno))
    return out


def _zkontroluj_jmena(root: Path, soubory: set[Path]) -> list[str]:
    chyby: list[str] = []
    for path in sorted(soubory):
        text = path.read_text(encoding="utf-8", errors="replace")
        for pozice, jmeno in _nedeklarovana_volani(_maska(text)):
            chyby.append(f"{_rel(root, path)}:{_radek(text, pozice)}: volání {jmeno}() — jméno není v souboru "
                         "deklarované ani importované; spadne až za běhu (ReferenceError).")
    return chyby


# --- where the server sends requests ------------------------------------------
# What leaves the product's server is in its manifest (sluzby_treti_strany),
# and the privacy policy is written from it. So every request is made one
# way — fetch("https://host/…") with the host written in the code — and the
# host has to be one the manifest names, whole. The page itself is held to
# its own server by the CSP (web/_headers).

# Where the template's own files send requests without a line in the
# manifest of a product that has none of its own.
_SIT_SABLONY = {
    "schranka_sifra.js": {"api.github.com"},
    "functions/api/ucet/smazat.js": {"api.github.com"},
    "play_nakupy.js": {"oauth2.googleapis.com", "androidpublisher.googleapis.com"},
}
_FETCH_JAK = ("požadavek ven piš jako fetch(\"https://host/…\") s adresou přímo v kódu (text, šablona nebo "
              "konstanta) a soubory aplikace env.ASSETS.fetch(…); nic jiného kontrola nepřečte.")
_JINA_SIT = re.compile(r"(?<![\w$.])(?:XMLHttpRequest|WebSocket|WebSocketPair|EventSource|WebTransport)(?![\w$])"
                       r"|(?<![\w$.])(?:globalThis|self)(?![\w$])(?!\s*:)")
_VAZBA_FETCH = re.compile(r"(?<![\w$.])(?:(?:context|ctx)\s*\.\s*)?env\s*\.\s*(?:ASSETS|AI_BRANA)\s*\.\s*$")
_ADRESA = re.compile(r"https://([a-z0-9](?:[a-z0-9.-]*[a-z0-9])?)(?:[/?#]|$)")
# The firm's mailbox: reports go to a public repository, encrypted, and only
# the template's mirror writes there.
_SCHRANKA_JMENA = re.compile(r"(?<![\w$])(?:SCHRANKA_TOKEN_SABLONY|GITHUB_ISSUES_TOKEN|tokenSchranky)(?![\w$])")


def _zacatek_textu(konstanty: _Konstanty, rel: str, vyraz: str, pozice: int, hloubka: int = 0) -> tuple[str, bool]:
    """(the text this expression surely starts with, whether that is all of
    it): a literal, a template, a sum starting with one, or a name with a
    single const declaration in the file."""
    vyraz = vyraz.strip()
    m = _LITERAL.match(vyraz)
    if m and m.group(0)[0] != "`":
        return _js_text(m.group(0)[1:-1]), m.end() == len(vyraz)
    if m:
        obsah = m.group(0)[1:-1]
        i = obsah.find("${")
        if i < 0:
            return _js_text(obsah), m.end() == len(vyraz)
        zacatek = _js_text(obsah[:i])
        if i:
            return zacatek, False
        konec = obsah.find("}")
        prvni, cely = _zacatek_textu(konstanty, rel, obsah[2:konec], pozice, hloubka + 1)
        if not cely:
            return prvni, False
        dal = obsah[konec + 1:]
        j = dal.find("${")
        return prvni + _js_text(dal if j < 0 else dal[:j]), j < 0 and m.end() == len(vyraz)
    m = re.match(r"([A-Za-z_$][\w$]*)\s*(\+(?!\+)\s*)?", vyraz)
    if not m or hloubka > 5 or not (m.group(2) or m.end() == len(vyraz)):
        return "", False
    nalez = konstanty._najdi(rel, m.group(1))
    if nalez is None or nalez[0] != "const":
        return "", False
    s = konstanty._soubor(rel)
    if nalez[3] is not None and not nalez[3] < pozice < s.konec(nalez[3]):
        return "", False
    hodnota, _ = _argument(s.text, nalez[2])
    hodnota = hodnota[:s.maska.find(";", nalez[2]) - nalez[2]] if ";" in s.maska[nalez[2]:] else hodnota
    prvni, cely = _zacatek_textu(konstanty, rel, hodnota, nalez[1], hloubka + 1)
    if cely and m.group(2):
        dal, vse = _zacatek_textu(konstanty, rel, vyraz[m.end():], pozice, hloubka + 1)
        return prvni + dal, vse
    return prvni, cely


def _zkontroluj_sit_serveru(root: Path, manifest: dict, balik: set[Path]) -> list[str]:
    domeny = {str(s.get("domena") or "").strip().lower() for s in manifest.get("sluzby_treti_strany") or []
              if isinstance(s, dict)} - {""}
    konstanty = _Konstanty(root)
    chyby: list[str] = []
    for path in sorted(balik):
        rel = _rel(root, path)
        if rel in HRANICE_SABLONY:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        maska = _maska(text)
        ze_sablony = rel in _sablonove()

        def nalez(pozice: int, duvod: str) -> None:
            chyby.append(f"{rel}:{_radek(text, pozice)}: {duvod}")

        for m in _JINA_SIT.finditer(maska) if not ze_sablony else []:
            nalez(m.start(), f"{m.group(0)} na serveru — " + _FETCH_JAK)
        if not ze_sablony:
            m = _SCHRANKA_JMENA.search(maska) or re.search(r"(?i)\bapi\.github\.com\b", text)
            if m:
                nalez(m.start(), "schránku firmy (issue ve veřejném repozitáři) plní jen šablona — hlášení posílej "
                      "přes zrcadliHlaseni() ze schranka_sifra.js.")
        for m in re.finditer(r"(?<![\w$])fetch(?![\w$])", maska):
            if maska[:m.start()].rstrip().endswith("."):
                if not _VAZBA_FETCH.search(maska[max(0, m.start() - 80):m.start()]):
                    nalez(m.start(), _FETCH_JAK)
                continue
            volani = _ZA_VOLANI.match(maska, m.end())
            if not volani:
                nalez(m.start(), _FETCH_JAK)
                continue
            arg, _ = _argument(text, volani.end())
            zacatek, cely = _zacatek_textu(konstanty, rel, _bez_js_komentaru(arg, maska, volani.end()), m.start())
            adresa = _ADRESA.match(zacatek)
            if not adresa or (adresa.end() == len(zacatek) and not cely and zacatek[-1:] not in "/?#"):
                nalez(m.start(), _FETCH_JAK)
            elif adresa.group(1) not in domeny | (_SIT_SABLONY.get(rel, set()) if ze_sablony else set()):
                nalez(m.start(), f"požadavek na {adresa.group(1)}, který není mezi službami v manifestu "
                      "(sluzby_treti_strany, pole domena) — zákazník o něm ze zásad neví.")
    return chyby


def _bez_js_komentaru(kus: str, maska: str, od: int) -> str:
    """A piece of code with the comments before its first character of code
    dropped (an address written under a comment)."""
    i = 0
    while i < len(kus) and maska[od + i].isspace():
        i += 1
    return kus[i:]


def _zkontroluj_hlaseni(root: Path) -> list[str]:
    """A report issue created anywhere but schranka_sifra.js would carry the
    customer's text in plain sight: product repos are public. The template's
    own mailbox did exactly that before the encryption existed."""
    chyby: list[str] = []
    for path in _soubory(root, root, (".js", ".mjs")):
        rel = _rel(root, path)
        if rel.startswith("web/") or rel == "schranka_sifra.js":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"labels\s*:\s*\[[^\]]*[\"']hlaseni[\"']", text)
        if m:
            chyby.append(f"{rel}:{_radek(text, m.start())}: hlášení jde do issue mimo schranka_sifra.js — "
                         "repozitář je veřejný, text musí jít šifrovaně přes zrcadliHlaseni().")
    return chyby


def _zkontroluj_tajemstvi(root: Path) -> list[str]:
    chyby: list[str] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in _TEXTOVE:
            continue
        if _preskocit_soubor(root, path) or path.name == Path(__file__).name:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for nazev, vzor in _TAJEMSTVI:
            m = vzor.search(text)
            if m:
                chyby.append(f"{_rel(root, path)}:{_radek(text, m.start())}: vypadá to na {nazev} v kódu — "
                             "tajemství patří do secrets hostingu, nikdy do repozitáře.")
    return chyby


# AI only through the firm's AI gateway (SimteGen's AI module: ai.js →
# service binding). A product that reaches a model provider itself would
# need a key in the product (stealable from a public repo or a leaked
# secret), would bypass the caps, the output schema and the EU-only choice
# of providers, and would send customers' text somewhere the privacy policy
# does not name. So any provider address, SDK or the Workers AI binding in
# product code is a finding, declared in the manifest or not. Built from
# pieces so this file does not trip its own scan.
_AI_MIMO_BRANU = [
    ("adresa poskytovatele AI", re.compile(r"(?i)\b(?:" + "|".join([
        r"api\.anthrop" + r"ic\.com", r"bedrock" + r"(?:-runtime|-agent-runtime)?\.[a-z0-9-]+\.amazonaws\.com",
        r"api\.mist" + r"ral\.ai", r"api\.open" + r"ai\.com", r"[a-z0-9-]+\.open" + r"ai\.azure\.com",
        r"generativelanguage" + r"\.googleapis\.com", r"[a-z0-9-]*-?aiplatform" + r"\.googleapis\.com",
        r"api\.coh" + r"ere\.(?:ai|com)", r"api\.gr" + r"oq\.com", r"open" + r"router\.ai",
        r"api\.toget" + r"her\.(?:xyz|ai)", r"api\.deep" + r"seek\.com", r"api\.x" + r"\.ai",
        r"api\.perplex" + r"ity\.ai", r"(?:api-inference|router)\.hugging" + r"face\.co",
        r"gateway\.ai\.cloud" + r"flare\.com", r"api\.repli" + r"cate\.com"]) + r")")),
    ("knihovna poskytovatele AI", re.compile(
        r"""(?:from\s*|require\s*\(\s*|import\s*\(\s*|["'])(?:@anthrop""" + r"""ic-ai/|@mist""" + r"""ralai/|@google/(?:generative-ai|gen""" + r"""ai)\b|open""" + r"""ai["'/])""")),
    ("Workers AI", re.compile(r"\benv\s*\.\s*AI\s*\.\s*run\s*\(|^\s*\[\s*ai\s*\]\s*$|[\"']@c" + r"f/[a-z0-9-]+/", re.M)),
]
_AI_PRIPONY = {".js", ".mjs", ".cjs", ".ts", ".html", ".htm", ".toml", ".sablona", ".json"}

# The gateway itself is reachable from any server file: the binding and the
# product's key are in env of every function. Only the AI module's own files
# may touch them — the module is where consent B0, notices B/B2, credits,
# roles and the uses from web/ai-funkce.json are enforced; a call from
# anywhere else would skip all of that, and a use name the evaluation never
# saw would run on the gateway's default models. The build restores these
# files from the module after the builder's run, so they are the module's
# copy. A computed name (env[…], Object.values(env)) would hide the binding
# from the name check, and no product needs one, so that is a finding too.
_AI_MODUL_SOUBORY = {"ai.js", "functions/api/ai-stav.js"}
_AI_BRANA_MIMO_MODUL = [
    ("AI brána mimo modul AI", re.compile(r"\bAI_BRANA\b|\bAI_KLIC\b|ai-brana")),
    ("env s vypočítaným jménem", re.compile(
        r"\benv\s*\[|\b(?:Object\s*\.\s*(?:values|entries|keys|assign|getOwnPropertyNames)|"
        r"Reflect\s*\.\s*(?:get|ownKeys))\s*\(\s*(?:context\s*\.\s*)?env\b")),
]


def _zkontroluj_ai(root: Path) -> list[str]:
    chyby: list[str] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in _AI_PRIPONY:
            continue
        if _preskocit_soubor(root, path) or path.name == Path(__file__).name:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for nazev, vzor in _AI_MIMO_BRANU:
            m = vzor.search(text)
            if m:
                chyby.append(f"{_rel(root, path)}:{_radek(text, m.start())}: {nazev} — AI smí produkt volat jen "
                             "přes AI bránu firmy (SimteGen.ai, modul AI), nikdy poskytovatele napřímo.")
        if path.relative_to(root).as_posix() in _AI_MODUL_SOUBORY | HRANICE_SABLONY:
            continue
        for nazev, vzor in _AI_BRANA_MIMO_MODUL:
            m = vzor.search(text)
            if m:
                chyby.append(f"{_rel(root, path)}:{_radek(text, m.start())}: {nazev} — bránu volá jen modul AI "
                             "(ai.js); stránka používá SimteGen.ai, server /api/ai/*.")
    return chyby


# The guard can only judge what reaches it unchanged. The database client
# serialises a query with the runtime's built-ins (JSON, Array, iterators…),
# so zamek.js locks them — and it has to run before any of the product's
# code, or a product module's top level could swap them first. Each module
# of the bundle is evaluated in import order, so the line below, first in
# every file under functions/, puts zamek.js ahead of everything else.
_ZAMEK_PRVNI = re.compile(r"\s*import\s*([\"'])")


# Reading the account from what the product's middleware put into
# context.data: the field itself, a computed key, or a destructuring of data
# that names it. Assigning to it (clearing the product's view) is no read.
_ZE_DAT_PRODUKTU = re.compile(
    r"\bdata\s*(?:\?\.|\.)\s*uzivatel\b(?!\s*=[^=])|\bdata\s*(?:\?\.)?\s*\["
    r"|\{[^{}]*\buzivatel\b[^{}]*\}\s*=\s*(?:context\s*\.\s*)?data\b")


# `import { a, b as c } from "x"`, `import * as n from "x"`, `import d from
# "x"`, `export { a } from "x"`, `export * from "x"`, and `import "x"` (no
# clause) — read on the masked text, so strings and comments are blank.
_KLAUZULE_IMPORTU = re.compile(
    r"\b(import|export)\s*((?:type\s+)?(?:[A-Za-z_$][\w$]*\s*(?:,\s*)?)?"
    r"(?:\*\s*(?:as\s+[A-Za-z_$][\w$]*)?|\{[^{}]*\})?)\s*from\s*([\"'])|\bimport\s*([\"'])")


def _jmena_klauzule(klauzule: str) -> set[str]:
    """The names a clause takes from the module: `*` for a namespace or
    export-all, `default` for a default import, the exported name of each
    `a as b`."""
    jmena: set[str] = set()
    k = klauzule.strip()
    if k.startswith("type "):
        k = k[5:]
    if "*" in k.split("{", 1)[0]:
        jmena.add("*")
    zavorky = re.search(r"\{([^}]*)\}", k)
    if zavorky:
        for polozka in zavorky.group(1).split(","):
            casti = polozka.split()
            if casti:
                jmena.add(casti[0])
    pred = k.split("{", 1)[0].split("*", 1)[0].strip().rstrip(",").strip()
    if pred and re.fullmatch(r"[A-Za-z_$][\w$]*", pred):
        jmena.add("default")
    return jmena


def _importy_sablony(root: Path, rel: str, text: str) -> list[str]:
    """A module of the template that holds the real binding (or the
    boundary) taking from a module that is not the template's more than
    Z_PRODUKTU_SMI allows."""
    maska = _maska(text)
    vlastni = HRANICE_SABLONY | SUROVA_D1_SMI | SABLONA_VOLA | MODULY_SABLONY
    chyby: list[str] = []

    def cizi(spec: str) -> str | None:
        cil = _soubor_importu(root, rel, spec)
        if cil is None:
            return None
        cil_rel = _rel(root, cil)
        return None if cil_rel in vlastni else cil_rel

    def nalez(pozice: int, cil_rel: str, co: str) -> None:
        chyby.append(f"{rel}:{_radek(text, pozice)}: kód šablony se skutečnou databází bere z modulu "
                     f"produktu {cil_rel} {co} — smí jen pomůcky odpovědi "
                     f"({', '.join(sorted(Z_PRODUKTU_SMI.get(cil_rel, set()) - {'*'})) or 'nic'}); "
                     "čas, tokeny a tabulky účtu bere z d1_hranice.js.")

    prectene = set()
    for m in _KLAUZULE_IMPORTU.finditer(maska):
        uvozovka = m.end() - 1
        prectene.add(uvozovka)
        spec, _ = _retezec(text, maska, uvozovka)
        cil_rel = cizi(spec) if spec is not None else None
        if cil_rel is None:
            continue
        jmena = _jmena_klauzule(m.group(2)) if m.group(1) else set()
        if not m.group(1):
            nalez(m.start(), cil_rel, "import bez jmen")
            continue
        navic = jmena - Z_PRODUKTU_SMI.get(cil_rel, set())
        if navic or not jmena:
            nalez(m.start(), cil_rel, ", ".join(sorted(navic)) or "celý modul")
    # A `from "x"` the strict pattern above did not read: unknown names, so
    # the same finding when x is the product's.
    for m in re.finditer(r"\bfrom\s*([\"'])", maska):
        if m.end() - 1 not in prectene:
            spec = _retezec(text, maska, m.end() - 1)[0]
            cil_rel = cizi(spec) if spec is not None else None
            if cil_rel is not None:
                nalez(m.start(), cil_rel, "importem, který kontrola nepřečte")
    for m in re.finditer(r"\bimport\s*\(", maska):
        zacatek = m.end() + len(maska[m.end():]) - len(maska[m.end():].lstrip())
        spec = _retezec(text, maska, zacatek)[0] if zacatek < len(maska) and maska[zacatek] in "\"'`" else None
        cil_rel = cizi(spec) if spec is not None else None
        if cil_rel is not None:
            nalez(m.start(), cil_rel, "dynamickým importem")
    return chyby


def _ocekavany_zamek(rel: str) -> str:
    import posixpath

    cesta = posixpath.relpath("zamek.js", posixpath.dirname(rel))
    return cesta if cesta.startswith("../") else "./" + cesta


def _zkontroluj_hranici_d1(root: Path, balik: set[Path]) -> list[str]:
    """The template's runtime boundary of the database, where the product
    has it (zamek.js in its root — kontroly_ze_sablony requires it of every
    product with a database)."""
    if not (root / "zamek.js").is_file():
        return []
    chyby: list[str] = []
    for path in _soubory(root, root / "functions", _SERVEROVE_CTENE):
        rel = _rel(root, path)
        text = path.read_text(encoding="utf-8", errors="replace")
        maska = _maska(text)
        ocekavany = _ocekavany_zamek(rel)
        # A hashbang line is no statement: the lock may follow it.
        m = _ZAMEK_PRVNI.match(maska, maska.find("\n") + 1 if maska.startswith("#!") else 0)
        spec = _retezec(text, maska, m.end() - 1)[0] if m else None
        if spec != ocekavany:
            chyby.append(f"{rel}:1: první řádek musí být import \"{ocekavany}\"; — zámek šablony musí "
                         "proběhnout dřív než jakýkoli kód produktu, jinak databázová hranice nevidí, "
                         "co se doopravdy posílá.")
    for path in sorted(balik):
        rel = _rel(root, path)
        # (The root middleware is left out: it runs the product's
        # middleware_produktu.js by design, after the guard is in place.)
        if rel in SUROVA_D1_SMI | SABLONA_VOLA | MODULY_SABLONY:
            chyby += _importy_sablony(root, rel, path.read_text(encoding="utf-8", errors="replace"))
        if rel in SUROVA_D1_SMI | SABLONA_VOLA:
            text = path.read_text(encoding="utf-8", errors="replace")
            for m in _ZE_DAT_PRODUKTU.finditer(_maska(text)):
                chyby.append(f"{rel}:{_radek(text, m.start())}: kód šablony bere přihlášený účet "
                             "z uzivatelSablony(context) — context.data.uzivatel nastavuje middleware "
                             "produktu.")
        if rel in HRANICE_SABLONY | SUROVA_D1_SMI:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"databazeSablony", text)
        if m:
            chyby.append(f"{rel}:{_radek(text, m.start())}: databazeSablony je jen pro kód šablony — "
                         "produkt zapisuje přes env.DB, kterou hlídá hranice šablony.")
    produktu = root / "middleware_produktu.js"
    if produktu.is_file():
        text = produktu.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"\bexport\b[^;{]*\bonRequest[A-Z]\w*", _maska(text))
        if m:
            chyby.append(f"middleware_produktu.js:{_radek(text, m.start())}: kořenový middleware šablony "
                         "předává dál jen onRequest — middleware pro jednu metodu (onRequestPost…) by "
                         "se tiše nespustil; rozhoduj podle context.request.method.")
    try:
        balicek = json.loads((root / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        balicek = None
    if isinstance(balicek, dict) and "sideEffects" in balicek:
        chyby.append("package.json: „sideEffects“ dovolí bundleru vynechat import zámku šablony — "
                     "produkt ho nastavovat nesmí.")
    return chyby


def zkontroluj_vse(root: Path | None = None, manifest: dict | None = None,
                  preskocit: set[Path] | None = None) -> tuple[list[str], list[str]]:
    """(chyby, upozornění). Upozornění = every honoured mimo-uzivatele
    exception, so their number is in front of the owner and the reviewer
    on every run, not only in the diff that added one."""
    root = Path(root or Path(__file__).resolve().parent)
    if manifest is None:
        cesta = root / "data-manifest.json"
        manifest = json.loads(cesta.read_text(encoding="utf-8")) if cesta.exists() else {}
    preskocit = {Path(p).resolve() for p in (preskocit or set())}
    balik: set[Path] = set()
    importy = _zkontroluj_importy(root, balik)
    sql_chyby, vyjimky = _zkontroluj_sql(root, balik)
    chyby = (_zkontroluj_pristup(root, manifest) + sql_chyby
             + _zkontroluj_web(root, preskocit) + _zkontroluj_hlavicky(root)
             + _zkontroluj_hlaseni(root) + _zkontroluj_tajemstvi(root)
             + _zkontroluj_serverove_soubory(root) + _zkontroluj_resolver(root) + importy
             + _zkontroluj_jmena(root, balik) + _zkontroluj_sit_serveru(root, manifest, balik)
             + _zkontroluj_ai(root)
             + _zkontroluj_hranici_d1(root, balik))
    upozorneni = ([f"výjimky z filtru uzivatel_id (mimo-uzivatele): {len(vyjimky)}"] + vyjimky) if vyjimky else []
    return chyby, upozorneni


def zkontroluj(root: Path | None = None, manifest: dict | None = None,
               preskocit: set[Path] | None = None) -> list[str]:
    return zkontroluj_vse(root, manifest, preskocit)[0]


def main() -> int:
    chyby, upozorneni = zkontroluj_vse()
    for chyba in chyby:
        print(" -", chyba)
    for u in upozorneni:
        print(" Upozornění:", u)
    print("Bezpečnostní kontrola prošla." if not chyby else f"Bezpečnostní kontrola: {len(chyby)} nálezů.")
    return 1 if chyby else 0


if __name__ == "__main__":
    sys.exit(main())
