"""CI gate: code, migrations and generated policy must match data-manifest.json.

The memory template stores customer data, so this check is stricter than the
storage-free template's version. Still a deterministic heuristic — it cannot
prove compliance, it exists so the manifest cannot drift from reality
*silently*:

1. Network: the frontend (web/) may only call its own /api/; server code
   (functions/) may additionally call domains declared in sluzby_treti_strany.
2. Policy: web/zasady.html and ZAZNAM_O_ZPRACOVANI.md must equal what
   vykresli_zasady.py generates from the manifest — a hand-edited policy is
   drift, not an improvement.
3. Data model: every table created in db/migrace/ beyond the template's base
   must carry a uzivatel_id column (so export and account deletion reach it)
   and be declared in manifest.ukladame; every declared entity must have a
   table. Deletion by the customer must, by construction, cover everything.

Stdlib only, so the CI step needs nothing but python3.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

WEB = Path("web")
FUNKCE = Path("functions")
MIGRACE = Path("db") / "migrace"
MANIFEST = Path("data-manifest.json")
ZAZNAM = Path("ZAZNAM_O_ZPRACOVANI.md")

# Tables the template itself ships; account deletion handles them explicitly,
# so they are the only ones allowed to live without a uzivatel_id column.
ZAKLADNI_TABULKY = {"uzivatele", "prihlasovaci_odkazy", "relace"}
# Aggregates the template ships itself (migration 0910, visits per source):
# the privacy policy describes them on its own (vykresli_zasady), so the
# product's manifest need not — but they are still held to "numbers only".
SABLONOVE_AGREGATY = {"zdroje_navstev", "chyby_stranek", "odchody",
                      # The Play module's (migration 0905): when the app last
                      # asked Google for refunds — a time, no account. Not in
                      # the policy: it describes nobody.
                      "play_kontroly"}
# Abuse limits and single-use check signatures (migration 0940): security
# plumbing like ZAKLADNI_TABULKY — digests that change every window, swept
# within hours, never linked to an account, so neither export nor
# deletion has anything to find there. The policy covers them under the
# security records row.
SABLONOVE_OCHRANNE = {"limity", "pouzite_podpisy",
                      # Migration 0970: a deleted account's mailbox digest and
                      # trial start, 12 months — the policy has its own row.
                      "zkusebni_po_smazani"}

# Column names that make a table personal data. An aggregate table (manifest
# `agregaty`) may live without uzivatel_id only if none of these appear —
# a "counter" with an e-mail column is a customer table in disguise.
OSOBNI_SLOUPCE = ("email", "e_mail", "ip", "adresa", "jmeno", "prijmeni", "telefon",
                  "uzivatel", "token", "agent", "cookie", "poznamka", "text")

# Outbound-request markers beyond fetch(), which gets domain-aware handling.
SITOVE_VZORY = (
    "XMLHttpRequest",
    "sendBeacon",
    "new WebSocket",
    '<script src="http',
    "<script src='http",
    "@import url(http",
    '<img src="http',
    "<img src='http",
)

ULOZISTE_VZORY = (
    "localStorage",
    "sessionStorage",
    "indexedDB",
    "document.cookie",
    # A form draft simtegen.js keeps in the browser (SimteGen.formular):
    # the product asks for it with this attribute, so the product declares it.
    "data-koncept",
)

_CREATE_TABLE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[\"'`]?(\w+)", re.IGNORECASE
)


_PRESKOCIT: set[Path] = set()


def _soubory(root: Path, pripony: tuple[str, ...]):
    if not root.exists():
        return
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix.lower() in pripony and path not in _PRESKOCIT:
            yield path


def _zkontroluj_sit(manifest: dict) -> list[str]:
    povolene = [s["domena"] for s in manifest.get("sluzby_treti_strany") or []
                if s.get("domena")]
    chyby: list[str] = []

    def fetch_povoleny(line: str, server: bool) -> bool:
        if "http" not in line:
            return True  # relative call to own /api/
        return server and any(d in line for d in povolene)

    for root, server in ((WEB, False), (FUNKCE, True)):
        for path in _soubory(root, (".html", ".htm", ".js", ".mjs", ".css")):
            for number, line in enumerate(
                _bez_seo(path, path.read_text(encoding="utf-8", errors="replace")).splitlines(), 1
            ):
                if "fetch(" in line and not fetch_povoleny(line, server):
                    chyby.append(f"{path}:{number}: fetch mimo deklarované domény "
                                 f"({line.strip()[:80]})")
                for vzor in SITOVE_VZORY:
                    if vzor in line:
                        chyby.append(f"{path}:{number}: {vzor} ({line.strip()[:80]})")
                if "<link" in line and 'href="http' in line:
                    chyby.append(f"{path}:{number}: externí <link> ({line.strip()[:80]})")
    return chyby


def _zkontroluj_uloziste(manifest: dict) -> list[str]:
    if manifest.get("uloziste_v_prohlizeci"):
        return []
    chyby: list[str] = []
    for path in _soubory(WEB, (".html", ".htm", ".js", ".mjs")):
        # simtegen.js (template infra) stores only the drafts a product asks
        # for with data-koncept — that attribute is what the scan looks for
        # in the product's own files.
        if path.name == "simtegen.js":
            continue
        for number, line in enumerate(
            path.read_text(encoding="utf-8", errors="replace").splitlines(), 1
        ):
            for vzor in ULOZISTE_VZORY:
                if vzor in line:
                    chyby.append(f"{path}:{number}: {vzor} ({line.strip()[:80]})")
    return chyby


def _zkontroluj_zasady(manifest: dict) -> list[str]:
    """The whole legal pack is generated from the manifest and drifts the
    same way: policy, terms, DPA, withdrawal form, record of processing,
    incident procedure. A hand-edited file fails here on purpose — the
    19. 9. 2026 review landed in the generator, not in the files."""
    import vykresli_zasady as generator

    chyby: list[str] = []
    for path, render in generator.VYSTUPY:
        ocekavane = render(manifest)
        if ocekavane is None:
            # Not for this product (the English pages of a Czech-only app).
            continue
        if not path.exists() or path.read_text(encoding="utf-8") != ocekavane:
            chyby.append(f"{path.as_posix()} neodpovídá manifestu — spusť "
                         "`python3 vykresli_zasady.py` (needituj ho ručně).")
    return chyby


def _sloupce(create_stmt: str) -> list[str]:
    """Column names of one CREATE TABLE: comment lines dropped, the body
    between the outer parentheses split on commas, first token of each part
    (constraint lines start with PRIMARY/UNIQUE/FOREIGN and fall out)."""
    text = "\n".join(line for line in create_stmt.splitlines()
                     if not line.strip().startswith("--"))
    if "(" not in text:
        return []
    body = text[text.index("(") + 1:text.rfind(")")]
    names = []
    for part in body.split(","):
        words = part.strip().split()
        if not words:
            continue
        token = words[0].strip('"`').lower()
        if token not in ("primary", "unique", "foreign", "check", "constraint"):
            names.append(token)
    return names


def _zkontroluj_tabulky(manifest: dict) -> list[str]:
    deklarovane = {u.get("entita") for u in manifest.get("ukladame") or []}
    chyby: list[str] = []
    tabulky: set[str] = set()
    for path in _soubory(MIGRACE, (".sql",)):
        text = path.read_text(encoding="utf-8", errors="replace")
        for zapis in re.split(r";", text):
            match = _CREATE_TABLE.search(zapis)
            if not match:
                continue
            nazev = match.group(1)
            tabulky.add(nazev)
            if nazev in ZAKLADNI_TABULKY or nazev in SABLONOVE_OCHRANNE:
                continue
            if nazev in (manifest.get("agregaty") or []) or nazev in SABLONOVE_AGREGATY:
                # Aggregates: allowed without uzivatel_id, forbidden to carry
                # anything that looks like a person.
                osobni = [s for s in OSOBNI_SLOUPCE
                          if any(name.startswith(s) or f"_{s}" in name for name in _sloupce(zapis))]
                if osobni:
                    chyby.append(f"{path}: agregační tabulka {nazev} má osobní sloupce "
                                 f"({', '.join(osobni)}) — agregát smí nést jen čísla.")
                continue
            if "uzivatel_id" not in _sloupce(zapis):
                chyby.append(f"{path}: tabulka {nazev} nemá sloupec uzivatel_id "
                             "— export a smazání účtu by ji minuly.")
            if nazev not in deklarovane:
                chyby.append(f"{path}: tabulka {nazev} není deklarovaná "
                             "v manifestu (ukladame).")
    for agregat in manifest.get("agregaty") or []:
        if agregat not in tabulky:
            chyby.append(f"manifest deklaruje agregát {agregat}, ale žádná migrace "
                         "takovou tabulku nezakládá.")
    for entita in sorted(deklarovane - tabulky):
        chyby.append(f"manifest deklaruje entitu {entita}, ale žádná migrace "
                     "takovou tabulku nezakládá.")
    return chyby


LEGAL_PAGES = ("zasady.html", "podminky.html", "zpracovatelska-smlouva.html", "odstoupeni-formular.html",
               "smazani-uctu.html", "privacy.html", "terms.html", "data-processing-agreement.html")

# Design system v2 („Mřížka a papír“). The files are template
# infrastructure (the builder refreshes them on every build); produkt.css
# is the product's only design input.
NAVRH_SOUBORY = (
    "web/styl.css", "web/produkt.css", "web/simtegen.js",
    "web/pismo/schibsted-grotesk.woff2", "web/pismo/plex-mono-400.woff2", "web/pismo/plex-mono-500.woff2",
    "web/ikony.svg",
)
_IKONA = re.compile(r"ikony\.svg#([A-Za-z0-9_-]+)")


def _nezname_ikony() -> list[str]:
    """An icon from the set that is not in it draws nothing — an empty
    square where the button's picture should be, and nobody notices until a
    customer does. The set is the template's (web/ikony.svg, refreshed by
    every build), so a name the builder made up fails here."""
    sada = WEB / "ikony.svg"
    if not sada.exists():
        return []
    zname = set(re.findall(r'<symbol id="([^"]+)"', sada.read_text(encoding="utf-8")))
    chyby: list[str] = []
    for path in sorted(p for p in WEB.rglob("*") if p.suffix in (".html", ".js") and p.is_file()):
        for jmeno in sorted(set(_IKONA.findall(path.read_text(encoding="utf-8", errors="replace"))) - zname):
            chyby.append(f"{path}: ikona „{jmeno}“ v sadě web/ikony.svg není — vyber ze seznamu v DESIGN.md "
                         "(Ikony), nebo nakresli vlastní inline SVG stejným stylem.")
    return chyby
PRAVNI_STRANKY = LEGAL_PAGES
_BARVA = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?)\s*\(")
_STYL_ATRIBUT = re.compile(r"""\sstyle\s*=\s*("[^"]*"|'[^']*')""", re.IGNORECASE)
_STYL_BLOK = re.compile(r"<style\b[^>]*>(.*?)</style>", re.IGNORECASE | re.DOTALL)
_SVG_BARVA = re.compile(r"""\s(?:fill|stroke|stop-color)\s*=\s*("[^"]*"|'[^']*')""", re.IGNORECASE)
PAPIR_SVETLY, PAPIR_TMAVY = "#f6f4ef", "#161513"


def _jas(hex_barva: str) -> float:
    h = hex_barva.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    kanaly = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255
        kanaly.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * kanaly[0] + 0.7152 * kanaly[1] + 0.0722 * kanaly[2]


def kontrast(a: str, b: str) -> float:
    la, lb = sorted((_jas(a), _jas(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _zkontroluj_produkt_css() -> list[str]:
    """produkt.css: only --barva-produktu (light, optionally dark) and
    readable on the paper — the product's colour is a pointer and a word
    like „Dnes“, so it must pass as text."""
    cesta = WEB / "produkt.css"
    if not cesta.exists():
        return []
    text = re.sub(r"/\*.*?\*/", "", cesta.read_text(encoding="utf-8"), flags=re.DOTALL)
    chyby: list[str] = []
    deklarace = re.findall(r"([-\w]+)\s*:\s*([^;{}]+);", text)
    for nazev, _ in deklarace:
        if nazev != "--barva-produktu":
            chyby.append(f"web/produkt.css smí nastavit jen --barva-produktu, ne {nazev}.")
    zbytek = re.sub(r"[-\w]+\s*:\s*[^;{}]+;", "", text)
    zbytek = re.sub(r"@media\s*\(\s*prefers-color-scheme\s*:\s*dark\s*\)", "", zbytek)
    if re.sub(r"[\s{}]|:root", "", zbytek):
        chyby.append("web/produkt.css obsahuje něco jiného než :root s --barva-produktu "
                     "(a volitelně totéž v @media (prefers-color-scheme: dark)).")
    tmavy = re.search(r"@media[^{]*dark[^{]*\{(.*)\}", text, re.DOTALL)
    svetla_cast = text[:tmavy.start()] if tmavy else text
    for cast, papir, rezim in ((svetla_cast, PAPIR_SVETLY, "světlém"),
                               (tmavy.group(1) if tmavy else "", PAPIR_TMAVY, "tmavém")):
        m = re.search(r"--barva-produktu\s*:\s*(#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3})\s*;", cast)
        if not m:
            if rezim == "světlém":
                chyby.append("web/produkt.css nemá --barva-produktu jako #hex.")
            continue
        k = kontrast(m.group(1), papir)
        if k < 4.5:
            chyby.append(f"Barva produktu {m.group(1)} má v {rezim} režimu na papíře kontrast {k:.1f}:1 "
                         "— potřeba aspoň 4.5:1 (tmavší ve světlém, světlejší v tmavém).")
    return chyby


# The browser's own dialogs: grey boxes outside the design, foreign in the
# Google Play app, blocking the page. simtegen.js has SimteGen.potvrd /
# zeptej / vratitelne instead. obj.confirm( (a library method) is not one.
_NATIVNI_DIALOG = re.compile(r"(?<![\w.$])(?:window\.)?(confirm|prompt|alert)\s*\(")
# Infrastructure scripts are ours and refreshed every build.
_SKRIPTY_SABLONY = {"simtegen.js", "play.js", "sw.js"}


def _nativni_dialogy() -> list[str]:
    chyby: list[str] = []
    for path in sorted(list(WEB.glob("*.html")) + list(WEB.glob("*.js"))):
        if path.name in PRAVNI_STRANKY or path.name in _SKRIPTY_SABLONY:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        nalezy = sorted({m.group(1) for m in _NATIVNI_DIALOG.finditer(text)})
        if nalezy:
            chyby.append(f"{path}: {', '.join(n + '()' for n in nalezy)} — okno prohlížeče mimo design; "
                         "použij SimteGen.potvrd / SimteGen.zeptej, u mazání raději SimteGen.vratitelne "
                         "(viz DESIGN.md, Potvrzení a vrácení).")
    return chyby


def _barvy_v_html(text: str) -> list[str]:
    nalezy: list[str] = []
    for m in list(_STYL_ATRIBUT.finditer(text)) + list(_SVG_BARVA.finditer(text)):
        hodnota = m.group(1)[1:-1]
        if _BARVA.search(hodnota):
            nalezy.append(m.group(0).strip()[:60])
    for m in _STYL_BLOK.finditer(text):
        if _BARVA.search(m.group(1)):
            nalezy.append("<style> s barvou")
    return nalezy


# Inline scripts that are code, not data (JSON-LD, import maps are data).
# The end tag as browsers read it: `</script >` or `</script x>` closes a
# script too. CodeQL (py/bad-tag-filter) flags a bare `</script>` — rightly
# for a sanitizer; here it would only miss a script's end, but the alert
# failed every product PR carrying this file (Pneusklad #29, 13. 11. 2026).
_SKRIPT_KOD = re.compile(
    r'<script(?![^>]*\bsrc=)(?![^>]*(?:ld\+json|importmap|application/json))([^>]*)>(.*?)</script\b[^>]*>',
    re.S | re.I)


def _zkontroluj_syntaxi() -> list[str]:
    """Every script the browser or the Pages runtime will parse, through
    `node --check`. Pneusklad's Build 15 (10. 11. 2026) passed CI, the
    reviewer and deploy verification with an object key written as
    "a" + "b": the whole main script died on a SyntaxError and the app
    rendered nothing for anyone. Syntax is not taste — a machine says it.
    Without node (never on CI, where wrangler needs it) the check is
    skipped, not failed: it must not block a builder's machine."""
    import shutil
    import subprocess
    import tempfile

    node = shutil.which("node")
    if not node:
        print("Kontrola syntaxe skriptů přeskočena: chybí node.")
        return []
    kusy: list[tuple[str, str, str]] = []  # (where, code, suffix)
    for path in sorted(WEB.glob("*.html")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for i, m in enumerate(_SKRIPT_KOD.finditer(text), 1):
            modul = "module" in m.group(1).lower()
            kusy.append((f"{path} (skript {i})", m.group(2), ".mjs" if modul else ".js"))
    for path in sorted(WEB.glob("*.js")):
        kusy.append((str(path), path.read_text(encoding="utf-8", errors="replace"), ".js"))
    funkce = Path("functions")
    if funkce.is_dir():
        for path in sorted(funkce.rglob("*.js")):
            kusy.append((str(path), path.read_text(encoding="utf-8", errors="replace"), ".mjs"))
    chyby: list[str] = []
    with tempfile.TemporaryDirectory(prefix="simtegen-syntaxe-") as tmp:
        for n, (kde, kod, pripona) in enumerate(kusy):
            soubor = Path(tmp) / f"k{n}{pripona}"
            soubor.write_text(kod, encoding="utf-8")
            r = subprocess.run([node, "--check", str(soubor)], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60)
            if r.returncode != 0:
                radky = [x for x in (r.stderr or "").splitlines() if x.strip()]
                chyba = next((x for x in radky if "Error" in x), radky[-1] if radky else "?")
                misto = radky[0].rsplit(":", 1)[-1] if radky else "?"
                chyby.append(f"{kde}: syntaktická chyba na řádku {misto} — {chyba.strip()} "
                             "(skript by v prohlížeči nespustil nic)")
    return chyby


def _zkontroluj_design() -> list[str]:
    """The deterministic part of the design bar (v3). The taste part — the
    four states, detail that carries information, a tool screen that is
    really a drawing — is the reviewer's, from screenshots; one main
    action and readable text are measured by vizualni_kontrola.py."""
    chyby: list[str] = []
    for rel in NAVRH_SOUBORY:
        if not Path(rel).exists():
            chyby.append(f"{rel} chybí — návrhový systém v3 je součást každého produktu "
                         "(stavitel ho obnovuje ze šablony).")
    styl = WEB / "styl.css"
    if styl.exists() and "simtegen-navrh v3" not in styl.read_text(encoding="utf-8")[:200]:
        chyby.append("web/styl.css není návrhový systém v3 — v produktu se neupravuje, obnoví ho stavba.")
    chyby += _zkontroluj_produkt_css()
    chyby += _nativni_dialogy()
    chyby += _nezname_ikony()
    chyby += _zkontroluj_syntaxi()
    for path in sorted(WEB.glob("*.html")):
        if path.name in PRAVNI_STRANKY or path.name == "offline.html":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for odkaz, co in (('href="styl.css"', "styl.css"), ('href="produkt.css"', "produkt.css"),
                          ('src="simtegen.js"', "simtegen.js (úvodní obrazovka s logem)")):
            if odkaz not in text:
                chyby.append(f"{path}: nenačítá {co} (viz Kostra v DESIGN.md).")
        if 'name="viewport"' not in text:
            chyby.append(f"{path}: chybí <meta name=\"viewport\"> — není to mobilní stránka.")
        if 'name="application-name"' not in text:
            chyby.append(f"{path}: chybí <meta name=\"application-name\"> — název produktu pro úvodní obrazovku.")
        # Mandatory reporting: simtegen.js opens the form for any element with
        # this class; a page without one leaves the customer no way to tell us.
        if "nahlasit-chybu" not in text:
            chyby.append(f"{path}: chybí tlačítko „Nahlásit chybu“ (class=\"nahlasit-chybu\") — "
                         "hlášení chyb je povinné na každé stránce aplikace.")
        if '<link rel="stylesheet" href="http' in text or "@import" in text:
            chyby.append(f"{path}: externí styl/písmo — produkty jsou bez závislostí.")
        for nalez in _barvy_v_html(text):
            chyby.append(f"{path}: barva zapsaná přímo v HTML ({nalez}) — barvy jsou jen ve styl.css "
                         "a produkt.css, použij třídu nebo proměnnou.")
    return chyby

def _zkontroluj_bezpecnost(manifest: dict, preskocit: set[Path]) -> list[str]:
    """bezpecnostni_kontrola.py: who may call which endpoint, SQL only with
    bound values, customer data filtered by uzivatel_id, no HTML or code
    built from text, no keys in the repository, the CSP header. Infra like
    this checker — the build refreshes it, so every product gets the rules."""
    if not Path("bezpecnostni_kontrola.py").exists():
        return ["chybí bezpecnostni_kontrola.py — je součást šablony (stavitel ho obnovuje při stavbě)."]
    import bezpecnostni_kontrola

    chyby, upozorneni = bezpecnostni_kontrola.zkontroluj_vse(Path.cwd(), manifest, preskocit)
    for u in upozorneni:
        print("Upozornění: bezpečnost:", u)
    return [f"bezpečnost: {c}" for c in chyby]


def _zkontroluj_migrace() -> list[str]:
    """kontrola_migraci.py: a migration that deletes or rewrites data runs
    only with the owner's approval, signed on SimteGen's mini PC. Here, in
    CI, before the deploy step applies migrations to production."""
    if not Path("db/migrace").exists():
        return []
    if not Path("kontrola_migraci.py").exists():
        return ["chybí kontrola_migraci.py — je součást šablony (stavitel ho obnovuje při stavbě)."]
    import kontrola_migraci

    chyby, varovani = kontrola_migraci.zkontroluj(Path.cwd())
    for v in varovani:
        print("Upozornění:", v)
    return [f"migrace: {c}" for c in chyby]


def _zkontroluj_uat() -> list[str]:
    """uat_kontrola.py: the product's real API (wrangler pages dev, local D1
    from its migrations) — endpoints refuse strangers, the acceptance
    scenarios from the approved spec pass, account B never gets account A's
    data. Mandatory on GitHub Actions; elsewhere without Node it skips, and
    UAT_KONTROLA=vypnuto skips it outside CI (the template's own tests)."""
    import os

    v_ci = os.environ.get("GITHUB_ACTIONS") == "true"
    if not v_ci and os.environ.get("UAT_KONTROLA") == "vypnuto":
        return []
    if not Path("uat_kontrola.py").exists():
        return ["chybí uat_kontrola.py — je součást šablony (stavitel ho obnovuje při stavbě)."]
    import uat_kontrola

    problemy, poznamka = uat_kontrola.zkontroluj(Path.cwd(), povinne=v_ci)
    if poznamka and not problemy:
        print("Akceptační testy:", poznamka)
    return [f"uat: {p}" for p in problemy]


def _zkontroluj_vzhled() -> list[str]:
    """The rendered page (vizualni_kontrola.py): no sideways scroll at 360–1440
    px, labels, thumb-sized targets, contrast in light and dark. Mandatory on
    GitHub Actions, where Chrome always exists — a check that silently skips
    in CI would be a rule that looks enforced and is not. Elsewhere a missing
    browser skips it; VIZUALNI_KONTROLA=vypnuto skips it too, outside CI only
    (the template's own tests run this checker dozens of times)."""
    import os

    v_ci = os.environ.get("GITHUB_ACTIONS") == "true"
    if not v_ci and os.environ.get("VIZUALNI_KONTROLA") == "vypnuto":
        return []
    if not Path("vizualni_kontrola.py").exists():
        return ["chybí vizualni_kontrola.py — je součást šablony (stavitel ho obnovuje při stavbě)."]
    import vizualni_kontrola

    problemy, _, poznamka = vizualni_kontrola.zkontroluj(Path.cwd(), povinne=v_ci)
    if poznamka and not problemy:
        print("Vizuální kontrola:", poznamka)
    return [f"vzhled: {p}" for p in problemy]


def _zkontroluj_safari() -> list[str]:
    """The pages in WebKit as an iPhone (webkit_kontrola.py) — the browser
    of every iPhone customer, which no other check renders. CI only; an
    install that fails is a note, not a blocked deploy."""
    if not Path("webkit_kontrola.py").exists():
        return ["chybí webkit_kontrola.py — je součást šablony (stavitel ho obnovuje při stavbě)."]
    import webkit_kontrola

    problemy, poznamka = webkit_kontrola.zkontroluj(Path.cwd())
    if poznamka and not problemy:
        print("Safari (WebKit):", poznamka)
    return [f"safari: {p}" for p in problemy]


def _zkontroluj_aplikaci(manifest: dict) -> list[str]:
    """The installable-app module (vykresli_aplikaci.py): off without an
    `aplikace` section; on, every generated file must equal the generator.
    Sample data (play/ukazka.json) are checked and published without the
    app too — the first-login empty state loads them."""
    if "aplikace" not in manifest and not (Path("play") / "ukazka.json").exists():
        return []
    try:
        import vykresli_aplikaci
    except ImportError:
        return ["data-manifest.json zapíná modul aplikace, ale chybí vykresli_aplikaci.py "
                "(obnoví ho příští stavba ze šablony)."]
    return vykresli_aplikaci.zkontroluj(manifest)


def _zkontroluj_seo(manifest: dict) -> list[str]:
    """Search and link-preview tags (vykresli_seo.py): in every product,
    the block in index.html and robots/sitemap equal to the generator."""
    try:
        import vykresli_seo
    except ImportError:
        return ["chybí vykresli_seo.py — je součást šablony (stavitel ho obnovuje při stavbě)."]
    return vykresli_seo.zkontroluj(manifest)


def _zkontroluj_napovedu() -> list[str]:
    """The help page (vykresli_napovedu.py): when napoveda.json exists,
    valid, and web/napoveda.html plus the footer link equal to the
    generator. Without it nothing — SimteGen's pre-check asks the builder."""
    if not Path("napoveda.json").exists():
        return []
    try:
        import vykresli_napovedu
    except ImportError:
        return ["chybí vykresli_napovedu.py — je součást šablony (stavitel ho obnovuje při stavbě)."]
    return vykresli_napovedu.zkontroluj(Path.cwd())


def _bez_seo(path: Path, text: str) -> str:
    """web/index.html without the generated SEO block, for the network
    scan: its canonical <link href="https://…"> is not a request, and
    nothing can hide in the block, because _zkontroluj_seo proves it equals
    the generator. Only index.html — the one file that proof covers."""
    if path != WEB / "index.html":
        return text
    try:
        import vykresli_seo
    except ImportError:
        return text
    return vykresli_seo.bez_bloku(text)


def _generovane(manifest: dict) -> set[Path]:
    """Files owned by a generator that proves them separately — the service
    worker has to fetch and cache, which the scans below would flag."""
    try:
        import vykresli_aplikaci
    except ImportError:
        return set()
    return vykresli_aplikaci.generovane_soubory(manifest)


def _zkontroluj_jazyky() -> list[str]:
    """Languages (DESIGN.md, Jazyky): the dictionary is complete and the
    keys the pages use exist — shared with the other template."""
    try:
        import kontrola_jazyku
    except ImportError:
        return ["kontrola_jazyku.py chybí — je to infrastruktura šablony, obnoví ji stavba"]
    return kontrola_jazyku.zkontroluj(WEB)

# AI features (SimteGen's AI module): web/ai-funkce.json is what the AI
# gateway is asked and what the firm evaluates. The gateway checks the same
# rules at every call (ai_worker/src/schema.js) — a use it would refuse is
# caught here, at the pull request, instead of in front of a customer; and a
# use without enough evaluation cases is never evaluated, so it runs on the
# default model with nobody having checked it does the job.
_AI_JMENO = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_AI_TYPY = ("text", "cislo", "cele", "ano_ne", "vyber")
_AI_MIN_PRIPADU = 3


def _ai_hodnota_sedi(p: dict, v) -> bool:
    if v is None:
        return not p.get("povinne")
    if isinstance(v, dict) and set(v) == {"obsahuje"}:
        return p.get("typ") == "text" and isinstance(v["obsahuje"], str) and bool(v["obsahuje"].strip())
    typ = p.get("typ")
    if typ == "text":
        return isinstance(v, str) and len(v) <= int(p.get("max", 200))
    if typ in ("cislo", "cele"):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or (typ == "cele" and not float(v).is_integer()):
            return False
        return not (("min" in p and v < p["min"]) or ("max" in p and v > p["max"]))
    if typ == "ano_ne":
        return isinstance(v, bool)
    return v in (p.get("hodnoty") or [])


def _ai_schema(jmeno: str, schema) -> list[str]:
    chyby = []
    if not isinstance(schema, dict) or set(schema) - {"pole", "seznam"} or not isinstance(schema.get("pole"), dict):
        return [f"ai-funkce {jmeno}: schema smí mít jen pole (objekt) a seznam"]
    pole = schema["pole"]
    if not 1 <= len(pole) <= 20:
        chyby.append(f"ai-funkce {jmeno}: polí musí být 1 až 20")
    for nazev, p in pole.items():
        if not _AI_JMENO.match(str(nazev)) or not isinstance(p, dict) or p.get("typ") not in _AI_TYPY:
            chyby.append(f"ai-funkce {jmeno}: pole {nazev!r} — jméno a-z0-9_ a typ {', '.join(_AI_TYPY)}")
            continue
        if p["typ"] == "text" and not (isinstance(p.get("max", 200), int) and 1 <= p.get("max", 200) <= 2000):
            chyby.append(f"ai-funkce {jmeno}: pole {nazev} — max 1 až 2000")
        if p["typ"] == "vyber":
            h = p.get("hodnoty")
            if (not isinstance(h, list) or not 1 <= len(h) <= 50 or len(set(map(str, h))) != len(h)
                    or any(not isinstance(x, str) or not 1 <= len(x) <= 60 for x in h)):
                chyby.append(f"ai-funkce {jmeno}: pole {nazev} — 1 až 50 různých hodnot po 1 až 60 znacích")
    sez = schema.get("seznam")
    if sez is not None and not (isinstance(sez, int) and not isinstance(sez, bool) and 1 <= sez <= 200):
        chyby.append(f"ai-funkce {jmeno}: seznam 1 až 200")
    return chyby


def _ai_pripad(jmeno: str, i: int, schema: dict, pripad) -> list[str]:
    kde = f"ai-funkce {jmeno}: hodnoceni[{i}]"
    if not isinstance(pripad, dict) or not isinstance(pripad.get("text"), str) or not pripad["text"].strip():
        return [f"{kde} potřebuje text"]
    if len(pripad["text"]) > 4000:
        return [f"{kde}: text nejvýš 4000 znaků"]
    cekano = pripad.get("ocekavano")
    if not isinstance(cekano, dict):
        return [f"{kde} potřebuje ocekavano (objekt)"]
    radky = [cekano]
    if schema.get("seznam") is not None:
        if set(cekano) != {"polozky"} or not isinstance(cekano["polozky"], list) or len(cekano["polozky"]) > schema["seznam"]:
            return [f"{kde}: u seznamu ocekavano = {{\"polozky\": [...]}} do {schema['seznam']} řádků"]
        radky = cekano["polozky"]
    for r in radky:
        if not isinstance(r, dict) or not r:
            return [f"{kde}: každý očekávaný řádek je objekt s aspoň jedním polem"]
        for k, v in r.items():
            if k not in schema["pole"]:
                return [f"{kde}: pole {k!r} není ve schématu"]
            if not _ai_hodnota_sedi(schema["pole"][k], v):
                return [f"{kde}: hodnota pole {k} nesedí na schéma"]
    return []


def _zkontroluj_ai_funkce() -> list[str]:
    cesta = WEB / "ai-funkce.json"
    if not cesta.exists():
        return []
    try:
        data = json.loads(cesta.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError):
        return ["web/ai-funkce.json není platný JSON"]
    if not isinstance(data, dict) or not data:
        return ["web/ai-funkce.json: objekt s aspoň jednou funkcí"]
    try:
        import kontrola_jazyku

        anglicky = "en" in kontrola_jazyku.jazyky((WEB / "index.html").read_text(encoding="utf-8"))
    except (ImportError, OSError):
        anglicky = False
    chyby: list[str] = []
    for jmeno, f in data.items():
        if not _AI_JMENO.match(str(jmeno)) or not isinstance(f, dict):
            chyby.append(f"ai-funkce {jmeno!r}: jméno a-z0-9_ (nejvýš 40 znaků) a objekt")
            continue
        if not isinstance(f.get("nazev"), str) or not f["nazev"].strip():
            chyby.append(f"ai-funkce {jmeno}: chybí nazev (co zákazník uvidí)")
        if anglicky and not (isinstance(f.get("nazev_en"), str) and f["nazev_en"].strip()):
            chyby.append(f"ai-funkce {jmeno}: produkt mluví anglicky — chybí nazev_en")
        if not isinstance(f.get("ucel"), str) or not f["ucel"].strip() or len(f["ucel"]) > 300:
            chyby.append(f"ai-funkce {jmeno}: ucel 1 až 300 znaků")
        schema_chyby = _ai_schema(jmeno, f.get("schema"))
        chyby += schema_chyby
        pripady = f.get("hodnoceni") if isinstance(f.get("hodnoceni"), list) else []
        if len(pripady) < _AI_MIN_PRIPADU:
            chyby.append(f"ai-funkce {jmeno}: hodnoceni potřebuje aspoň {_AI_MIN_PRIPADU} vymyšlené případy "
                         "se známým výsledkem (bez skutečných osob a firem)")
        elif anglicky and not any(isinstance(p, dict) and p.get("jazyk") == "en" for p in pripady):
            chyby.append(f"ai-funkce {jmeno}: produkt mluví anglicky — hodnoceni potřebuje i případ s jazyk en")
        if not schema_chyby:
            for i, p in enumerate(pripady):
                chyby += _ai_pripad(jmeno, i, f["schema"], p)
    return chyby


def _upozorni_na_inline() -> None:
    """bezpecnostni_kontrola.inline_skripty: pages with inline scripts or
    on…= handlers. Printed, never a failure — builder-made pages have them,
    and each one keeps 'unsafe-inline' in the CSP. A product that clears
    the list can then drop it."""
    if not Path("bezpecnostni_kontrola.py").exists():
        return
    import bezpecnostni_kontrola

    for radek in bezpecnostni_kontrola.inline_skripty(Path.cwd()):
        print("Upozornění: bezpečnost:", radek)


def main() -> int:
    if not MANIFEST.exists():
        print("CHYBA: chybí data-manifest.json.")
        return 1
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    _PRESKOCIT.update(_generovane(manifest))
    _upozorni_na_inline()

    chyby = (_zkontroluj_sit(manifest) + _zkontroluj_uloziste(manifest)
             + _zkontroluj_zasady(manifest) + _zkontroluj_tabulky(manifest)
             + _zkontroluj_design() + _zkontroluj_aplikaci(manifest) + _zkontroluj_seo(manifest)
             + _zkontroluj_napovedu() + _zkontroluj_jazyky() + _zkontroluj_ai_funkce()
             + _zkontroluj_bezpecnost(manifest, _PRESKOCIT) + _zkontroluj_migrace()
             + _zkontroluj_vzhled() + _zkontroluj_safari() + _zkontroluj_uat())
    if chyby:
        print("Kód se rozešel s data-manifest.json:")
        for chyba in chyby:
            print(" -", chyba)
        print("Buď to uveď do souladu s manifestem, nebo uprav manifest "
              "a přegeneruj zásady.")
        return 1
    print("Manifest souhlasí s kódem, zásadami i datovým modelem.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
