"""Vizuální kontrola produktu ve skutečném prohlížeči — infrastruktura šablony.

NEUPRAVOVAT V PRODUKTU: stavitel tenhle soubor při každé stavbě obnoví ze
šablony, stejně jako kontrola_manifestu.py, která ho volá.

Why a browser and not more regexes: the failures the owner kept seeing —
a page that scrolls sideways on a phone, a tablet that is just a stretched
phone, grey-on-paper text nobody can read, a button too small for a thumb —
exist only after layout. The static design check can prove the page loads
the right files; only rendering proves the result fits.

How, without dependencies (CI runs plain python3, the mini PC has no pip
packages): the Chromium the machine already has (Chrome on the GitHub
runner, Edge on Windows) started headless, driven over the DevTools
protocol through a minimal WebSocket client below. web/ is served from
127.0.0.1 with every /api/ answering 401, so the app shows its signed-out
state; each .obrazovka is then shown in turn (the template's ukaz(), or
plain toggling) and measured at five widths, light and dark. Resizing
re-runs the media queries live, so one page load covers every width.

All other network goes nowhere (names to a resolver rule, addresses to a
proxy that does not exist — _OFFLINE): product JavaScript is
model-written, and a check that runs it must not be the thing that lets
it phone home.

Run alone:  python vizualni_kontrola.py [--snimky DIR] [--json] [--povinne] [--prihlasit]
"""

from __future__ import annotations

import base64
import contextlib
import gzip
import http.server
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

# Pages that are not app screens: generated legal texts (both templates'
# lists) and the offline shell from vykresli_aplikaci.py.
class _Preskocit(frozenset):
    """…and the previous wording of a legal page kept beside it while a
    change waits for its day (<page>-<version>.html, vykresli_zasady.archiv)."""
    _ARCHIV = re.compile(r"(?:zasady|podminky|zpracovatelska-smlouva|privacy|terms|data-processing-agreement)-\d+(?:\.\d+)+\.html")

    def __contains__(self, jmeno) -> bool:
        return frozenset.__contains__(self, jmeno) or bool(self._ARCHIV.fullmatch(str(jmeno)))


PRESKOCIT = _Preskocit({"zasady.html", "podminky.html", "zpracovatelska-smlouva.html",
                        "odstoupeni-formular.html", "smazani-uctu.html", "privacy.html", "terms.html",
                        "data-processing-agreement.html",
                        "offline.html"})

# (name, width, height, screenshot?) — 360 is the small Android the owner's
# customers actually carry; 820 is the narrow end of the tablet layout, where
# a 12-column grid overflows first; 1180 the wide end; 1440 a notebook.
SIRKY = (
    ("telefon-maly", 360, 740, False),
    ("telefon", 390, 844, True),
    ("tablet", 820, 1180, True),
    ("tablet-sirsi", 1180, 820, False),
    ("notebook", 1440, 900, True),
)
TELEFON_DO = 768          # below this the thumb rules apply
# The first screen on a slow phone (DESIGN.md, Rychlost): mobile 4G at its
# worse end and a mid-range phone's processor. Measured on the page's load
# event — everything the screen needs has arrived and its scripts ran.
RYCHLOST_LIMIT_MS = 2500
POMALY_MOBIL = {"latency": 150, "downloadThroughput": 1_600_000 / 8, "uploadThroughput": 750_000 / 8}
POMALY_PROCESOR = 4
# Always two loads, the better kept. Only while every load so far is over
# the limit, more — up to RYCHLOST_POKUSU_MAX. The throttling is relative to
# the machine (4x slower than the machine, not than a phone), so a CI runner
# busy with other tests measured the stock template at 4.0 s against 1.3 s
# idle (nightly Windows run, 13. 12. 2026; 12. 12. another test the same).
# A page that is really slow is slow on every load and still fails; a
# moment of load on the machine passes on a later one.
RYCHLOST_POKUSU = 2
RYCHLOST_POKUSU_MAX = 5
# Text the local server compresses, as Cloudflare Pages does — without it a
# page would be judged on bytes no customer ever downloads.
_KOMPRIMOVAT = {".html", ".htm", ".css", ".js", ".mjs", ".svg", ".json", ".txt", ".webmanifest"}
MAX_SNIMKU = 14           # what the reviewer can usefully look at in one turn
SIROCE_OBRAZOVEK = 2      # screens shown at all three widths; the rest phone only
MAX_PROBLEMU_NA_DRUH = 6  # per screen and kind — the first few say enough
# DESIGN.md, Text: one explaining sentence, and all of them on one screen.
MAX_SLOV_VETA = 20
MAX_SLOV_PROZA = 50
# Simplicity (standard 5, measured since 30. 12. 2026): how much one phone
# screen may ask of a person. Counted from the 29 signed-in screens of the
# three live apps — 13 fit, and those that do not are the ones the owner
# called cluttered. A WARNING only (jednoduchost, `upozorneni`): nothing here
# may enter `problemy`, or the template refresh would turn the CI of every
# live app red over screens nobody has rebuilt yet.
MAX_VEDLEJSICH = 2      # secondary buttons outside lists
MAX_V_RADKU = 1         # buttons in one row of a list
MAX_POLI = 5            # fields visible at once
MAX_SLOV_APLIKACE = 50  # the app's own words, the customer's data left out
MAX_OBRAZOVEK = 2.0     # length in phone screens, a list counts to its fifth row
MAX_STAV = 4            # the same words repeated on rows
MAX_LISTA = 8           # the template's bars, % of the first screen (not the legal notice)
# The firm's own web (simtegen.com, firemni_web.py in SimteGen) is born from
# this template and checked by it, but it is a shop window, not an app: a
# catalogue with descriptions and an English privacy notice. The app word
# limit above refused every update of it from 12. 11. 2026 — the daily bot
# PR never opened. Everything else still applies to it. Known by the repo's
# name (config SIMTEGEN_FIRMA_WEB_REPO, default below), never by a file in
# the repo: a product cannot rename its repo, it could write a file.
WEB_FIRMY_REPO = "simtegen-web"
JEN_APLIKACE = {"texty_moc"}
# The help page is prose by design: vykresli_napovedu.py renders it from
# napoveda.json, the customer reads it when the buttons were not enough, and
# the support agent answers from it. The app word limit on it could never be
# met (a whole help page within 50 words) — build 18 spent six rounds on it
# and tried to edit the generator (16. 11. 2026). Only the limit; overflow,
# contrast and the rest still apply to it. The language pages
# (vykresli_seo.STRANKY_JAZYKU) too: a shop window with the store's whole
# description, for a reader who cannot see the app in their language yet.
TEXTOVE_STRANKY = {"napoveda.html", "en.html"}


# Programs come from PATH only (najdi_program) — for this process and,
# through the environments below, for everything it starts.
_BEZ_AKTUALNI_SLOZKY = {"NoDefaultCurrentDirectoryInExePath": "1"}
os.environ.update(_BEZ_AKTUALNI_SLOZKY)


def najdi_program(jmeno: str) -> str | None:
    """The absolute path of a program, or None: only from the absolute
    folders of PATH outside the working directory, the same on Windows and
    Linux — a tool is the machine's, never the product's."""
    if os.path.isabs(jmeno):
        return jmeno if os.path.isfile(jmeno) else None
    if not re.fullmatch(r"[\w.+-]+", jmeno):
        return None
    # On Windows a program has an extension of PATHEXT: npm puts a shell
    # script "npx" beside npx.cmd, and that one does not start.
    pripony = [""]
    if os.name == "nt":
        pripony = [p for p in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if p.startswith(".")]
        if jmeno.lower().endswith(tuple(p.lower() for p in pripony)):
            pripony = [""]
    tady = os.path.normcase(os.path.realpath(os.getcwd()))
    for slozka in os.environ.get("PATH", "").split(os.pathsep):
        slozka = slozka.strip().strip('"')
        if not os.path.isabs(slozka):
            continue
        try:
            if (os.path.dirname(tady) != tady  # the root of a drive holds everything
                    and os.path.commonpath([os.path.normcase(os.path.realpath(slozka)), tady]) == tady):
                continue
        except ValueError:  # another drive
            pass
        for pripona in pripony:
            cesta = os.path.join(slozka, jmeno + pripona)
            if os.path.isfile(cesta) and os.access(cesta, os.X_OK):
                return cesta
    return None


def je_web_firmy(root: Path) -> bool:
    """In CI GitHub names the repo; in SimteGen's clone (a bot PR's check
    before push) the origin remote does. Neither the builder nor the page
    can change either."""
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not repo:
        try:
            repo = subprocess.run([najdi_program("git") or "git", "-C", str(root), "remote", "get-url", "origin"],
                                  capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return False
    return repo.rstrip("/").removesuffix(".git").rsplit("/", 1)[-1] == WEB_FIRMY_REPO


def najdi_prohlizec() -> str | None:
    """Chrome/Chromium/Edge, whichever the machine has. PROHLIZEC overrides."""
    if os.environ.get("PROHLIZEC"):
        return os.environ["PROHLIZEC"]
    for jmeno in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                  "chrome", "msedge", "microsoft-edge"):
        cesta = najdi_program(jmeno)
        if cesta:
            return cesta
    for promenna, rel in (("ProgramFiles(x86)", r"Microsoft\Edge\Application\msedge.exe"),
                          ("ProgramFiles", r"Microsoft\Edge\Application\msedge.exe"),
                          ("ProgramFiles", r"Google\Chrome\Application\chrome.exe"),
                          ("LOCALAPPDATA", r"Google\Chrome\Application\chrome.exe")):
        zaklad = os.environ.get(promenna)
        if zaklad and (Path(zaklad) / rel).exists():
            return str(Path(zaklad) / rel)
    return None


# --- minimal WebSocket client (RFC 6455, text frames only) -----------------

class _WebSocket:
    def __init__(self, url: str, timeout: float = 30.0):
        assert url.startswith("ws://")
        hostport, _, path = url[5:].partition("/")
        host, _, port = hostport.partition(":")
        self.sock = socket.create_connection((host, int(port or 80)), timeout=timeout)
        klic = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {klic}\r\n"
                           "Sec-WebSocket-Version: 13\r\n\r\n").encode())
        hlavicka = b""
        while b"\r\n\r\n" not in hlavicka:
            kus = self.sock.recv(4096)
            if not kus:
                raise ConnectionError("prohlížeč zavřel spojení při navazování")
            hlavicka += kus
        if b" 101 " not in hlavicka.split(b"\r\n", 1)[0]:
            raise ConnectionError(f"DevTools odmítl WebSocket: {hlavicka[:120]!r}")
        self._zbytek = hlavicka.split(b"\r\n\r\n", 1)[1]

    def _presne(self, n: int) -> bytes:
        while len(self._zbytek) < n:
            kus = self.sock.recv(max(65536, n - len(self._zbytek)))
            if not kus:
                raise ConnectionError("prohlížeč zavřel spojení")
            self._zbytek += kus
        data, self._zbytek = self._zbytek[:n], self._zbytek[n:]
        return data

    def _posli_ramec(self, opcode: int, data: bytes) -> None:
        maska = os.urandom(4)
        delka = len(data)
        if delka < 126:
            hlava = bytes([0x80 | opcode, 0x80 | delka])
        elif delka < 65536:
            hlava = bytes([0x80 | opcode, 0x80 | 126]) + delka.to_bytes(2, "big")
        else:
            hlava = bytes([0x80 | opcode, 0x80 | 127]) + delka.to_bytes(8, "big")
        self.sock.sendall(hlava + maska + bytes(b ^ maska[i % 4] for i, b in enumerate(data)))

    def posli(self, text: str) -> None:
        self._posli_ramec(0x1, text.encode("utf-8"))

    def prijmi(self) -> str:
        zprava = b""
        while True:
            b1, b2 = self._presne(2)
            opcode, delka = b1 & 0x0F, b2 & 0x7F
            if delka == 126:
                delka = int.from_bytes(self._presne(2), "big")
            elif delka == 127:
                delka = int.from_bytes(self._presne(8), "big")
            maska = self._presne(4) if b2 & 0x80 else b""
            data = self._presne(delka)
            if maska:
                data = bytes(b ^ maska[i % 4] for i, b in enumerate(data))
            if opcode == 0x8:
                raise ConnectionError("prohlížeč ukončil spojení")
            if opcode == 0x9:
                self._posli_ramec(0xA, data)
                continue
            if opcode in (0x0, 0x1, 0x2):
                zprava += data
                if b1 & 0x80:
                    return zprava.decode("utf-8", "replace")

    def zavri(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


class _DevTools:
    def __init__(self, ws: _WebSocket):
        self.ws = ws
        self._id = 0
        self._udalosti: list[dict] = []
        # Page commands travel in the session of the tab we opened ourselves;
        # browser-level ones (createTarget, close) without it.
        self.session: str | None = None

    def volej(self, metoda: str, **parametry):
        self._id += 1
        moje = self._id
        zprava_ven = {"id": moje, "method": metoda, "params": parametry}
        if self.session and not metoda.startswith(("Target.", "Browser.")):
            zprava_ven["sessionId"] = self.session
        self.ws.posli(json.dumps(zprava_ven))
        while True:
            zprava = json.loads(self.ws.prijmi())
            if zprava.get("id") == moje:
                if "error" in zprava:
                    raise RuntimeError(f"{metoda}: {zprava['error'].get('message')}")
                return zprava.get("result", {})
            if "method" in zprava:
                self._udalosti.append(zprava)

    def cekej_na(self, udalost: str, limit: float = 15.0) -> bool:
        konec = time.monotonic() + limit
        while time.monotonic() < konec:
            for i, z in enumerate(self._udalosti):
                if z.get("method") == udalost:
                    del self._udalosti[: i + 1]
                    return True
            self.ws.sock.settimeout(max(0.1, konec - time.monotonic()))
            try:
                zprava = json.loads(self.ws.prijmi())
            except socket.timeout:
                break
            finally:
                self.ws.sock.settimeout(30.0)
            if "method" in zprava:
                self._udalosti.append(zprava)
        return False

    def js(self, vyraz: str):
        vysledek = self.volej("Runtime.evaluate", expression=vyraz, returnByValue=True,
                              awaitPromise=True)
        if "exceptionDetails" in vysledek:
            raise RuntimeError("chyba skriptu kontroly: "
                               + str(vysledek["exceptionDetails"].get("text"))[:200])
        return vysledek.get("result", {}).get("value")


# --- local server: web/ as files, /api/ as "signed out" --------------------

def _hlavicky_pages(web: Path) -> list[tuple[str, str]]:
    """The `/*` block of web/_headers, as Cloudflare Pages would send it.
    The check renders under the product's real CSP: a page that works here
    and breaks in production behind its own header is what this prevents."""
    soubor = web / "_headers"
    if not soubor.exists():
        return []
    hlavicky, v_bloku = [], False
    for radek in soubor.read_text(encoding="utf-8", errors="replace").splitlines():
        if not radek.strip() or radek.lstrip().startswith("#"):
            continue
        if not radek[0].isspace():
            v_bloku = radek.strip() == "/*"
        elif v_bloku and ":" in radek:
            jmeno, _, hodnota = radek.strip().partition(":")
            hlavicky.append((jmeno.strip(), hodnota.strip()))
    return hlavicky


def _server(web: Path) -> http.server.ThreadingHTTPServer:
    hlavicky = _hlavicky_pages(web)

    class Obsluha(http.server.SimpleHTTPRequestHandler):
        def end_headers(self):
            if not self.path.startswith("/api/"):
                for jmeno, hodnota in hlavicky:
                    self.send_header(jmeno, hodnota)
            super().end_headers()

        # Windows takes MIME types from the registry, where .js can be
        # text/plain; the page must load the same way it does on Pages.
        extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                          ".js": "text/javascript", ".mjs": "text/javascript",
                          ".css": "text/css", ".woff2": "font/woff2",
                          ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml"}

        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(web), **kw)

        def _api(self) -> bool:
            if not self.path.startswith("/api/"):
                return False
            telo = json.dumps({"chyba": "Nejsi přihlášený."}).encode("utf-8")
            self.send_response(401)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(telo)))
            self.end_headers()
            self.wfile.write(telo)
            return True

        def do_GET(self):
            if self._api():
                return
            cesta = Path(self.translate_path(self.path.split("?", 1)[0]))
            if cesta.is_dir():
                cesta = cesta / "index.html"
            if ("gzip" in (self.headers.get("Accept-Encoding") or "") and cesta.is_file()
                    and cesta.suffix.lower() in _KOMPRIMOVAT):
                telo = gzip.compress(cesta.read_bytes(), compresslevel=6)
                self.send_response(200)
                self.send_header("Content-Type", self.extensions_map.get(cesta.suffix.lower(), "text/html"))
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Length", str(len(telo)))
                self.end_headers()
                self.wfile.write(telo)
                return
            super().do_GET()

        def do_POST(self):
            if not self._api():
                self.send_error(405)

        do_PUT = do_DELETE = do_PATCH = do_POST

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Obsluha)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# --- what is measured on each screen at each width -------------------------

_MERENI = r"""
(() => {
  const W = document.documentElement.clientWidth;
  // The report form is measured on its own: the page behind it already was.
  const koren = window.__sgKoren || document.body;
  const telefon = W < %(telefon)d;
  const out = {preteka: [], popisky: [], tlacitka: [], obrazky: [], kontrast: [], male: [],
               akce: [], drobne: [], kricici: [], format: [], tabindex: [], vykres: [],
               texty_tlacitko: [], texty_technicke: [], texty_tykani: [], texty_moc: []};
  const vid = (el) => {
    // A closed <details> keeps its content's boxes (content-visibility) but
    // not its text: its buttons read as buttons without a word. What is in
    // it is measured open (_ROZBALENE).
    if (el.checkVisibility && !el.checkVisibility()) return false;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    for (let e = el; e; e = e.parentElement) {
      const cs = getComputedStyle(e);
      if (cs.display === 'none' || cs.visibility === 'hidden') return false;
    }
    return true;
  };
  const popis = (el) => {
    let s = el.tagName.toLowerCase();
    if (el.id) s += '#' + el.id;
    else { const c = [...el.classList].slice(0, 2).join('.'); if (c) s += '.' + c; }
    const t = (el.innerText || el.value || el.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ').slice(0, 30);
    return t ? s + ' „' + t + '“' : s;
  };
  const pridej = (pole, x) => { if (pole.length < %(max)d) pole.push(x); };

  // 1. Sideways scroll: name the element that sticks out of a parent that fits.
  if (document.documentElement.scrollWidth > W + 1) {
    for (const el of koren.querySelectorAll('*')) {
      if (!vid(el)) continue;
      const r = el.getBoundingClientRect();
      const p = el.parentElement && el.parentElement.getBoundingClientRect();
      if (r.right > W + 1 && (!p || p.right <= W + 1)) {
        let posuvne = false;
        for (let e = el.parentElement; e; e = e.parentElement) {
          if (['auto', 'scroll', 'hidden', 'clip'].includes(getComputedStyle(e).overflowX)) { posuvne = true; break; }
        }
        if (!posuvne) pridej(out.preteka, popis(el) + ' (' + Math.round(r.right) + ' px)');
      }
    }
    if (!out.preteka.length) out.preteka.push('stránka je široká ' + document.documentElement.scrollWidth + ' px');
  }

  // 2. Every field has a label, every button and link says what it does.
  for (const el of koren.querySelectorAll('input, select, textarea')) {
    if (['hidden', 'submit', 'button', 'reset', 'image'].includes(el.type) || !vid(el)) continue;
    if (!((el.labels && el.labels.length) || el.getAttribute('aria-label') || el.getAttribute('aria-labelledby') || el.title))
      pridej(out.popisky, popis(el));
  }
  for (const el of koren.querySelectorAll('button, [role=button], a[href]')) {
    if (!vid(el)) continue;
    const jmeno = (el.innerText || '').trim() || el.getAttribute('aria-label') || el.title
      || [...el.querySelectorAll('img[alt], svg title')].map((x) => x.alt || x.textContent).join('').trim();
    if (!jmeno) pridej(out.tlacitka, popis(el));
  }
  for (const el of koren.querySelectorAll('img')) {
    if (vid(el) && !el.hasAttribute('alt')) pridej(out.obrazky, popis(el));
  }
  // 11. Texts (DESIGN.md, Texty). A button says what it does — "OK" and
  // English leftovers do not; a screen never shows what the code meant for
  // itself (undefined, Error: …, HTTP 500); the customer is addressed
  // formally — a builder's informal "Klikni" or "tvůj" is the tell.
  // simtegen.js's own bars and panels are the template's and pass.
  const OBECNA = new Set(['ok', 'ano', 'ne', 'zde', 'sem', 'klikněte zde', 'klikni sem', 'submit', 'cancel',
                          'save', 'delete', 'edit', 'send', 'close', 'yes', 'no']);
  for (const el of koren.querySelectorAll('button, [role=button], a.tlacitko, input[type=submit], input[type=button]')) {
    if (!vid(el) || el.closest('[class^="sg-"], [class*=" sg-"]')) continue;
    const t = (el.innerText || el.value || '').trim().replace(/\s+/g, ' ').toLowerCase();
    if (OBECNA.has(t)) pridej(out.texty_tlacitko, popis(el));
  }
  const TECHNICKE = /\b(?:undefined|NaN)\b|\[object Object\]|\bnull\b|\b(?:Type|Syntax|Reference)Error\b|\bError:|\bHTTP \d{3}\b|\bChyba \d{3}\b|\bstatus \d{3}\b/;
  // \b is ASCII in JS: "Napiš" ends at "š", and "Napište" used to match it.
  const TYKANI = /^(?:Klikni|Zadej|Vyber|Ulož|Zkus|Napiš|Počkej|Otevři|Přidej|Smaž|Uprav|Vyplň|Zkontroluj|Pošli|Stáhni|Nahraj|Přihlas se|Odhlas se|Podívej se|Vytvoř|Zvol)(?!\p{L})|(?<!\p{L})(?:tvůj|tvoje|tvého|tvému|tvých|tvými|tobě|tebe)(?!\p{L})/u;
  for (const el of koren.querySelectorAll('*')) {
    if (el.closest('svg, script, style, code, pre, [class^="sg-"], [class*=" sg-"]')) continue;
    const vlastni = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join(' ').trim();
    if (!vlastni || !vid(el)) continue;
    const kus = vlastni.replace(/\s+/g, ' ').slice(0, 60);
    if (TECHNICKE.test(vlastni)) pridej(out.texty_technicke, popis(el) + ' („' + kus + '“)');
    else if (TYKANI.test(vlastni)) pridej(out.texty_tykani, popis(el) + ' („' + kus + '“)');
  }
  // 9. Keyboard order is the order on screen: a positive tabindex pulls an
  // element ahead of everything else, wherever it sits.
  for (const el of koren.querySelectorAll('[tabindex]')) {
    if (parseInt(el.getAttribute('tabindex'), 10) > 0 && vid(el)) pridej(out.tabindex, popis(el));
  }
  // 10. A drawing a screen reader can follow: the svg has a name, and the
  // parts with their sizes are there as text (.seznam-dilu, may be
  // .jen-ctecka) — a picture of a kitchen says nothing to someone who
  // cannot see it.
  for (const svg of koren.querySelectorAll('.platno svg')) {
    if (!vid(svg)) continue;
    const jmeno = svg.getAttribute('aria-label') || svg.getAttribute('aria-labelledby') || (svg.querySelector('title') || {}).textContent;
    const obrazovka = svg.closest('.obrazovka, main, body');
    if (!jmeno) pridej(out.vykres, popis(svg) + ' bez aria-label');
    else if (!obrazovka.querySelector('.seznam-dilu')) pridej(out.vykres, popis(svg) + ' bez .seznam-dilu');
  }

  // 3. Thumb-sized targets on a phone (DESIGN.md: 44 px; 40 leaves room for borders).
  if (telefon) {
    for (const el of koren.querySelectorAll('button, [role=button], select, textarea, input, a.tlacitko, .volba, nav a')) {
      if (['hidden', 'checkbox', 'radio'].includes(el.type) || !vid(el)) continue;
      if (getComputedStyle(el).display === 'inline') continue;
      const r = el.getBoundingClientRect();
      if (r.height < 40 || r.width < 40) pridej(out.male, popis(el) + ' ' + Math.round(r.width) + '×' + Math.round(r.height) + ' px');
    }
  }

  // 4. Text contrast against what is actually behind it (WCAG AA).
  const barva = (s) => {
    let m = s.match(/^rgba?\(([^)]+)\)/);
    if (m) { const p = m[1].split(/[\s,\/]+/).filter(Boolean).map(Number); return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1]; }
    m = s.match(/^color\(srgb ([^)]+)\)/);
    if (m) { const p = m[1].split(/[\s\/]+/).filter(Boolean).map(Number); return [p[0] * 255, p[1] * 255, p[2] * 255, p.length > 3 ? p[3] : 1]; }
    return null;
  };
  const smichej = (horni, spodni, a) => [0, 1, 2].map((i) => horni[i] * a + spodni[i] * (1 - a));
  const jas = (c) => {
    const k = c.map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); });
    return 0.2126 * k[0] + 0.7152 * k[1] + 0.0722 * k[2];
  };
  const pozadi = (el) => {
    const vrstvy = [];
    for (let e = el; e; e = e.parentElement) {
      const cs = getComputedStyle(e);
      // A gradient or picture under the text: its colour there is unknown,
      // and guessing from the page behind it called white-on-green 1.1:1.
      // The page's own dot grid (html/body) is decoration on a known paper.
      if (cs.backgroundImage !== 'none' && e !== document.body && e !== document.documentElement) return null;
      const c = barva(cs.backgroundColor);
      if (c && c[3] > 0) { vrstvy.push(c); if (c[3] >= 1) break; }
    }
    let vysledek = [255, 255, 255];
    for (const v of vrstvy.reverse()) vysledek = smichej(v, vysledek, v[3]);
    return vysledek;
  };
  for (const el of koren.querySelectorAll('*')) {
    const text = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join('').trim();
    if (!text || !vid(el) || el.closest('.sg-start') || el.disabled) continue;
    const cs = getComputedStyle(el);
    // 5. Readable at arm's length: v2 printed labels at 10–11 px and the
    // owner's customers called the apps cluttered. SVG text is in drawing
    // units (scaled), so the drawing is judged by the reviewer instead.
    if (!el.closest('svg')) {
      const px = parseFloat(cs.fontSize);
      if (px < 12.5) pridej(out.drobne, popis(el) + ' ' + Math.round(px * 10) / 10 + ' px');
      // 6. Sentences are not set in spaced capitals or in mono — mono is
      // for what is measured or coded (205/55 R16, A-12, 600 × 720).
      const delka = text.replace(/\s+/g, ' ').length;
      const pismen = (text.match(/\p{L}/gu) || []).length;
      if (cs.textTransform === 'uppercase' && delka > 24) pridej(out.kricici, popis(el) + ' (velká písmena)');
      else if (/mono/i.test(cs.fontFamily) && delka > 40 && pismen / delka > 0.6) pridej(out.kricici, popis(el) + ' (mono)');
      // 8. Czech forms (simtegen.js: SimteGen.kc, SimteGen.datum): a sum
      // with ungrouped thousands or a decimal point, an ISO date on screen.
      const spatne = text.match(/(?:^|[^\d\s ])\s?\d{4,}(?:[.,]\d+)?\s?Kč|\d\.\d{2}\s?Kč|\b\d{4}-\d{2}-\d{2}\b/);
      if (spatne) pridej(out.format, popis(el) + ' (' + spatne[0].trim() + ')');
    }
    let fg = barva(cs.color), bg = pozadi(el);
    if (!fg || !bg) continue;
    let pruhlednost = fg[3];
    for (let e = el; e; e = e.parentElement) pruhlednost *= parseFloat(getComputedStyle(e).opacity);
    const c = smichej(fg, bg, pruhlednost);
    const a = jas(c), b = jas(bg);
    const pomer = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    const velikost = parseFloat(cs.fontSize), tucne = parseInt(cs.fontWeight, 10) >= 700;
    const limit = (velikost >= 24 || (velikost >= 18.66 && tucne)) ? 3 : 4.5;
    if (pomer < limit - 0.05) pridej(out.kontrast, popis(el) + ' ' + pomer.toFixed(2) + ':1');
  }

  // 7. One main action per screen (DESIGN.md). Main = filled with the
  // action colour (design v4: the product's colour; --barva-akce falls back
  // to ink for a product still on the v3 stylesheet), whatever class made
  // it so; the whole screen counts, not just the viewport — the first
  // product's landing had one filled button in a card and another stuck to
  // the bottom, and neither looked like the way in.
  // Bars and panels simtegen.js draws over the screen are its own; a
  // selected chip or tab is a state, not an action (Pneusklad's filters).
  if (telefon) {
    const sonda = document.createElement('span');
    sonda.style.color = 'var(--barva-akce, var(--barva-inkoust))';
    document.body.appendChild(sonda);
    const akce = getComputedStyle(sonda).color;
    sonda.remove();
    const hlavni = [...koren.querySelectorAll('button, a[href], [role=button], input[type=submit]')].filter((el) =>
      vid(el) && !el.closest('.sg-start, .sg-pruhy, .sg-ukazka-pruh, .sg-hlaseni, .panel, .toast')
      && !el.matches('[aria-pressed="true"], [aria-selected="true"], [aria-current], [role=tab], [role=radio]')
      && getComputedStyle(el).backgroundColor === akce);
    if (hlavni.length > 1) out.akce.push(hlavni.slice(0, 4).map(popis).join(', '));
  }
  // 9. Few words (DESIGN.md, Text): the owner called the v3 apps
  // "přetextované" (12. 11. 2026). Explaining prose only — data rows,
  // labels, buttons and the drawing are the app, not text to cut.
  const slova = (s) => (s.match(/\p{L}[\p{L}\d'’-]*/gu) || []).length;
  const PROZA = 'p, small, figcaption, .napoveda, .popis';
  let proza = 0;
  for (const el of koren.querySelectorAll(PROZA)) {
    if (!vid(el) || el.closest('.sg-start, .sg-pruhy, .sg-ukazka-pruh, .sg-hlaseni, .panel, .toast, '
                               + '.seznam-dilu, table, .platno, svg')) continue;
    if (el.parentElement && el.parentElement.closest(PROZA)) continue;
    const n = slova(el.innerText || '');
    proza += n;
    if (n > %(veta)d) pridej(out.texty_moc, popis(el) + ' — ' + n + ' slov (nejvýš %(veta)d)');
  }
  if (proza > %(proza)d) pridej(out.texty_moc, 'vysvětlujícího textu je na obrazovce ' + proza
                                + ' slov (nejvýš %(proza)d)');
  return out;
})()
""" % {"telefon": TELEFON_DO, "max": MAX_PROBLEMU_NA_DRUH,
   "veta": MAX_SLOV_VETA, "proza": MAX_SLOV_PROZA}

_DRUHY = {
    "preteka": "obsah přetéká do strany (vodorovné posouvání)",
    "popisky": "pole bez popisku (label, aria-label)",
    "tlacitka": "tlačítko nebo odkaz bez textu",
    "obrazky": "obrázek bez alt",
    "male": "dotykový cíl menší než 44 px",
    "kontrast": "text s nedostatečným kontrastem",
    "akce": "víc než jedna hlavní akce (tlačítko v barvě produktu) na obrazovce — ostatní patří do .tlacitko.vedlejsi",
    "drobne": "text menší než 13 px",
    "kricici": "věta velkými písmeny nebo v mono písmu (mono jen na rozměry a kódy)",
    "format": "částka nebo datum v nečeském tvaru — piš přes SimteGen.kc / SimteGen.datum",
    "tabindex": "tabindex větší než 0 rozhází pořadí klávesnice — pořadí určuje pořadí v HTML",
    "vykres": "výkres, který čtečka nepřečte — svg potřebuje aria-label a obrazovka seznam dílů "
              "s rozměry (.seznam-dilu, klidně .jen-ctecka)",
    "texty_tlacitko": "tlačítko neříká, co udělá — sloveso a věc („Uložit zakázku“), ne „OK“ ani anglicky",
    "texty_technicke": "na obrazovce je technický text (undefined, null, Error, HTTP 500) — zákazník má vidět, "
                       "co se stalo a co s tím",
    "texty_tykani": "text tyká — zákazníkovi se vyká („Klikněte“, „váš“)",
    "texty_moc": "moc vysvětlujícího textu — aplikace mluví tlačítky, nadpisy a daty; zkrať větu, odstavec pod "
                 "nadpisem smaž (DESIGN.md, Text)",
    "fokus_skryty": "Tab skončí na prvku, který není vidět",
    "fokus_bez_znacky": "prvek po Tabu nemá viditelný fokus (outline, rámeček nebo stín)",
}

# What the product's own API answered: on a screen with data those strings
# are the customer's (a client's name, a note), and a full list must not read
# as a wordy app. Injected before the page; reads a copy of the answer and
# never changes it. Strings only — numbers and dates are not words anyway.
_SBER_DAT = r"""
(() => {
  if (window.__sgData) return;
  window.__sgData = new Set();
  // What the product's own code says (texty_produktu): the server's sentences
  // are the app's words under whatever key they come, the page's are labels a
  // warning may quote.
  const texty = __TEXTY__;
  const serveru = new Set(texty.server), vzory = texty.vzory.map((v) => new RegExp(v, 'u'));
  window.__sgNase = new Set([...texty.server, ...texty.web]);
  const nase = (s) => serveru.has(s) || (/\d/.test(s) && vzory.some((v) => v.test(s)));
  const puvodni = window.fetch;
  const pridej = (s) => { if (s.length >= 3 && s.length <= 20000 && window.__sgData.size < 20000 && !nase(s)) window.__sgData.add(s); };
  const sber = (x, klic) => {
    // The app's own words may come from the server too: a state, a hint.
    if (typeof x === 'string' && /^(stav|status|chyba|napoveda)$/.test(klic || '')) return;
    if (typeof x === 'string') {
      pridej(x.replace(/\s+/g, ' ').trim());
      // A note shown line by line is still the customer's.
      const radky = x.split(/\r?\n/);
      if (radky.length > 1) radky.forEach((r) => pridej(r.replace(/\s+/g, ' ').trim()));
    }
    else if (Array.isArray(x)) x.forEach((y) => sber(y, klic));
    else if (x && typeof x === 'object') Object.entries(x).forEach(([k, y]) => sber(y, k));
  };
  // What a tap unfolded, as against what the screen opens with: one tap
  // further is where standard 5 sends the rare things (_JEDNODUCHOST).
  document.addEventListener('click', (u) => {
    const s = u.target && u.target.closest && u.target.closest('summary');
    if (s && s.parentElement) s.parentElement.__sgKlep = true;
  }, true);
  // A file the customer opens (an import) is theirs too, cell by cell.
  const bunky = (s) => {
    try { if (typeof s === 'string') s.split(/[\n;,\t<>]/, 50000).forEach((b) => sber(b.replace(/^\s*"|"\s*$/g, ''))); } catch (e) { /* not ours to break */ }
    return s;
  };
  const text = Blob.prototype.text;
  Blob.prototype.text = function () { return text.call(this).then(bunky); };
  const dekoduj = TextDecoder.prototype.decode;
  TextDecoder.prototype.decode = function (...a) { return bunky(dekoduj.apply(this, a)); };
  const nacti = FileReader.prototype.readAsText;
  FileReader.prototype.readAsText = function (...a) {
    this.addEventListener('load', () => bunky(this.result));
    return nacti.apply(this, a);
  };
  window.fetch = function (...a) {
    return puvodni.apply(this, a).then((r) => {
      try { if (String(r.url).includes('/api/')) r.clone().json().then((x) => sber(x)).catch(() => {}); } catch (e) { /* not ours to break */ }
      return r;
    });
  };
})()
"""

# A string in the product's code, quotes and escapes off. Not a parser: an
# apostrophe in a comment makes a wrong piece, and a wrong piece matches
# nothing anybody ever reads on a screen.
_RETEZEC = re.compile(r"""'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\]|\\.)*)`""")
_SQL_RETEZEC = re.compile(r"'((?:[^']|'')*)'")
TEXTU_MAX = 6000


def texty_produktu(root: Path) -> dict[str, list[str]]:
    """What the product's own code can say: `server` the sentences of
    functions/ and of the rows its migrations put in, `vzory` those with a
    number inside as patterns, `web` the words of its page. Without it a hint
    the server sends under the key "popis" passed for the customer's data, and
    the screen measured simpler than it is. What the demo data writes stays
    the customer's even when the code knows the word too (a type of a gate
    is offered by the app and chosen by the customer)."""
    def cti(p: Path) -> str:
        try:
            return p.read_text(encoding="utf-8")
        except (OSError, ValueError):
            return ""

    def cisty(x: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"\\u\{?([0-9a-fA-F]{4,6})\}?", lambda m: chr(int(m[1], 16) % 0x110000),
                                         x).replace("\\n", " ").replace("\\", "")).strip()

    def veta(x: str) -> bool:
        # Words for people: a space, a capital or a Czech letter. "telefon"
        # alone is as often a key as a word.
        return len(x) >= 3 and len(x) <= 400 and bool(re.search(r"[^\W\d_]{2}", x)) and (
            " " in x or not x.isascii() or x[:1].isupper())

    def retezce(text: str) -> list[str]:
        return [next(g for g in m.groups() if g is not None) for m in _RETEZEC.finditer(text)]

    ukazka: set[str] = set()

    def sber(x) -> None:
        if isinstance(x, str):
            ukazka.add(cisty(x))
        elif isinstance(x, (list, dict)):
            for y in x.values() if isinstance(x, dict) else x:
                sber(y)

    try:
        sber(json.loads(cti(root / "play" / "ukazka.json") or "null"))
    except ValueError:
        pass
    server: dict[str, None] = {}
    vzory: dict[str, None] = {}
    for p in sorted((root / "functions").rglob("*.js")) if (root / "functions").is_dir() else []:
        for r in retezce(cti(p)):
            if "${" in r:
                kusy = [cisty(k) for k in re.split(r"\$\{[^}]*\}", r)]
                if any(veta(k) for k in kusy) and len(r) <= 400:
                    vzory[r"^\s*" + r"[\s\d.,:/%-]*".join(re.sub(r"([.*+?^$(){}|\[\]\\/])", r"\\\1", k) for k in kusy)
                          + r"\s*$"] = None
            elif veta(cisty(r)):
                server[cisty(r)] = None
    for p in sorted((root / "db" / "migrace").glob("*.sql")) if (root / "db").is_dir() else []:
        for m in _SQL_RETEZEC.finditer(re.sub(r"--[^\n]*", "", cti(p))):
            if veta(cisty(m[1].replace("''", "'"))):
                server[cisty(m[1].replace("''", "'"))] = None
    web: dict[str, None] = {}
    for p in sorted((root / "web").glob("*.js")) if (root / "web").is_dir() else []:
        for r in retezce(cti(p)) if p.name not in ("simtegen.js", "sw.js") else []:
            if veta(cisty(r)):
                web[cisty(r)] = None
    for kus in re.split(r"<[^>]*>", re.sub(r"(?s)<(script|style)\b.*?</\1>", "", cti(root / "web" / "index.html"))):
        if len(cisty(kus)) >= 2:
            web[cisty(kus)] = None
    return {"server": [x for x in server if x not in ukazka][:TEXTU_MAX], "vzory": list(vzory)[:300],
            "web": list(web)[:TEXTU_MAX]}


def sber_dat(root: Path | None = None) -> str:
    """_SBER_DAT with the product's own words filled in."""
    texty = texty_produktu(root) if root else {"server": [], "vzory": [], "web": []}
    return _SBER_DAT.replace("__TEXTY__", json.dumps(texty))


# What waits behind a tap (design v5: a row of the account signpost, „Další
# údaje“) is measured too, or moving a form there would take it out of every
# rule above. One at a time, as a person opens them: all open at once would
# count the main buttons of different rows together. On a screen only: the
# help page is a list of dozens of plain answers.
_ROZBALENE = """
[...document.querySelectorAll('.obrazovka details:not([open])')]
  .filter((d) => d.checkVisibility()).map((d) => {
    d.open = true;
    try { return %s; } finally { d.open = false; }
  })
""" % _MERENI.strip().rstrip(";")

# How simple the screen is. One screen, or the open panel over it. Left out
# of the words: navigation, header, footer and simtegen.js's own bars (the
# template's), the customer's data, the order form (its words are the law's)
# and a document the screen prints (data-tisk="#id") — both are what they
# must be. A phrase counts once however many rows repeat it: repetition has
# its own limit. What a tap unfolded counts as folded: standard 5 sends the
# rare things one tap further, and GateLog's detail was over the limit only
# while somebody looked at its label. The rows of a signpost are screens of
# their own, so the open one is measured — one at a time: a persona that had
# opened all four left a screen nobody works on.
_JEDNODUCHOST = r"""
(() => {
 const zmer = () => {
  const vid = (el) => {
    const r = el.getBoundingClientRect();
    return r.width >= 2 && r.height >= 2
      && (!el.checkVisibility || el.checkVisibility({visibilityProperty: true, opacityProperty: true}));
  };
  // "body …": <html> itself carries sg- classes (sg-ukazka, sg-mimo-cesko),
  // and closest() would then put the whole page among the template's parts.
  const SABLONA = '.sg-start, .toast, body [class^="sg-"], body [class*=" sg-"]';
  // The order form and the withdrawal card are what the law makes them: none
  // of it is anybody's to simplify. Named exactly — "souhlas" anywhere in an
  // id or a class hid a whole form. A consent is one box and its label, and a
  // legal link one sentence (below).
  const PRAVNI = '[data-objednavka], #objednavka-nahled, #sg-odstoupeni';
  const mimo = (el) => el.closest(SABLONA) || el.closest('nav, .navigace, .hlavicka, .paticka, .nahlasit-chybu, .jen-ctecka') || el.closest(PRAVNI);
  const panel = [...document.querySelectorAll('.panel, dialog[open], [role=dialog]')]
    .filter((e) => vid(e) && !e.closest(SABLONA)).pop();
  const koren = panel || document.body;
  const norm = (s) => s.replace(/\s+/g, ' ').trim();
  const slova = (s) => (s.match(/\p{L}[\p{L}\d'’-]*/gu) || []).length;
  // What stands in the fields was typed or pasted by the customer.
  const psane = [...document.querySelectorAll('textarea, input:not([type=button]):not([type=submit]):not([type=radio]):not([type=checkbox])')]
    .flatMap((e) => (e.value || '').split(/[\n;,\t]/)).map(norm).filter((s) => s.length >= 3);
  const data = [...new Set([...(window.__sgData || []), ...psane])].filter(slova).sort((a, b) => b.length - a.length);
  const kraj = (t, i) => i < 0 || i >= t.length || !/[\p{L}\d]/u.test(t[i]);
  const cista = new Map();
  const bezDat = (t0) => {
    if (cista.has(t0)) return cista.get(t0);
    let t = t0;
    // Shortened by the app ("Pružinu vlevo mění…"): the start of their text.
    const zkraceno = /^(.{3,}?)\s*(?:…|\.\.\.)$/u.exec(t);
    if (zkraceno && data.some((d) => d.startsWith(zkraceno[1]))) t = '';
    for (const d of data) {
      if (d.length > t.length) continue;
      for (let i = t.indexOf(d); i >= 0;) {
        if (kraj(t, i - 1) && kraj(t, i + d.length)) { t = t.slice(0, i) + ' ' + t.slice(i + d.length); i = t.indexOf(d); }
        else i = t.indexOf(d, i + 1);
      }
    }
    t = norm(t);
    cista.set(t0, t);
    return t;
  };
  const sData = new Map();
  const maData = (e) => {
    if (!sData.has(e)) { const t = norm(e.innerText || ''); sData.set(e, bezDat(t) !== t); }
    return sData.get(e);
  };
  const nase = window.__sgNase || new Set();
  // Every word of the customer's data, for what bezDat cannot see: a surname
  // alone, a name cut in the middle or printed in capitals. As it is written
  // there: "Zavřít" on a button is not their "psa zavřít do kotce".
  let slovaDat = null;
  const zDat = (w) => {
    slovaDat = slovaDat || new Set(data.flatMap((d) => d.length > 2000 ? [] : d.match(/\p{L}[\p{L}\d'’-]+/gu) || []));
    const cele = w.replace(/^[^\p{L}\d]+|[^\p{L}\d…]+$/gu, '');
    if (cele.length < 2) return false;
    if (/…$/.test(cele)) return cele.length > 3 && [...slovaDat].some((d) => d.startsWith(cele.slice(0, -1)));
    if (cele === cele.toUpperCase()) return [...slovaDat].some((d) => d.toUpperCase() === cele);
    return slovaDat.has(cele);
  };
  const KONTAKT = /\S+@\S+|\+?\d[\d\s().\/-]{5,}\d/g;
  // What a warning may quote: the app's own words, never the customer's. A
  // label the page's code says word for word is quoted whole; in any other
  // the capitalised words of the customer's data go too.
  const popis = (el) => {
    const cely = norm(el.innerText || el.value || el.getAttribute('aria-label') || el.title || '');
    if (!cely) return '„tlačítko bez popisku“';
    if (nase.has(cely)) return '„' + cely.slice(0, 40) + '“';
    const slov = norm(bezDat(cely).replace(KONTAKT, ' ').replace(/\.\.\./g, '…')).split(' ');
    const ven = slov.filter((w, i) => !(/^\p{Lu}/u.test(w) && (i || slov.length === 1) && zDat(w)));
    return '„' + (norm(ven.join(' ')).slice(0, 40) || 'text zákazníka') + '“';
  };
  const TLACITKA = 'button, a.tlacitko, [role=button], input[type=submit], input[type=button]';
  const popisky = (e) => [...e.querySelectorAll(TLACITKA)].filter(vid).map(popis);

  // The rows of one list differ in the class of their state ("radek ok",
  // "radek po"), so neighbours are alike by the class most of them share.
  const klice = new Map();
  const klic = (e) => {
    const p = e.parentElement;
    if (!p) return '';
    if (!klice.has(p)) {
      const pocty = new Map(), out = new Map();
      for (const c of p.children) for (const x of c.classList) pocty.set(c.tagName + '.' + x, (pocty.get(c.tagName + '.' + x) || 0) + 1);
      for (const c of p.children) {
        const nej = [...c.classList].sort((a, b) => pocty.get(c.tagName + '.' + b) - pocty.get(c.tagName + '.' + a) || (a < b ? -1 : 1))[0];
        out.set(c, c.tagName + '.' + (nej || ''));
      }
      klice.set(p, out);
    }
    return klice.get(p).get(e);
  };
  const stejne = (e) => e.parentElement ? [...e.parentElement.children].filter((x) => klic(x) === klic(e) && vid(x)) : [];
  // The row of a list an element sits in. List markup says it itself, and
  // then one record is a list as much as ten; buttons alone in <li> are a
  // menu, not a list, unless one opens a record (its name or its numbers).
  // Other neighbours (cards) are rows only when each holds the customer's
  // data and offers the same actions — three cards with their own buttons
  // are three things to decide about.
  const zaznam = (e) => maData(e) || /\d/.test(e.innerText || '');
  const bezTlacitek = (e) => {
    if (e.matches(TLACITKA)) return '';
    let text = norm(e.innerText || '');
    for (const b of e.querySelectorAll(TLACITKA)) text = text.replace(norm(b.innerText || ''), ' ');
    return text;
  };
  // A list by the name of its box: one record in it is a row as much as
  // three, so the count does not turn on how many the account has today.
  const vSeznamu = (e) => Boolean(e.parentElement) && e.parentElement !== koren
    && /(^|[-_\s])(seznam|karty|list|items)([-_\s]|$)/i.test(`${e.parentElement.className} ${e.parentElement.id}`);
  const radkyEl = new Map();
  const jeRadek = (e) => {
    if (radkyEl.has(e)) return radkyEl.get(e);
    let je = false;
    if (e.matches('li, tr, .radek, [role=listitem], [role=row]')) {
      if (!e.matches('ol.pruvodce li')) {
        je = slova(bezTlacitek(e)) ? zaznam(e) || stejne(e).length > 1
          : e.matches('.radek') || e.querySelector('.radek') ? zaznam(e) : maData(e);
      }
    } else if (e.matches(TLACITKA)) {
      je = maData(e) && (vSeznamu(e) || stejne(e).some((x) => x !== e && maData(x)));
    } else if (e.querySelector(TLACITKA) && !slova(bezTlacitek(e)) && !(maData(e) && stejne(e).some((x) => x !== e && maData(x)))) {
      // The actions of a record laid out under it, as its next sibling.
      const pred = e.previousElementSibling;
      // The record may itself open by its name: then the only buttons of the
      // row above are the customer's own words.
      const jmenem = (p) => p.matches(TLACITKA) ? maData(p) : [...p.querySelectorAll(TLACITKA)].every(maData);
      je = Boolean(pred) && jmenem(pred) && (jeRadek(pred) || (maData(pred) && stejne(pred).length > 1))
        && (/radek/.test(e.className) || stejne(e).filter((x) => x.querySelector(TLACITKA) && !slova(bezTlacitek(x))).length > 1);
    } else if (maData(e) && !e.querySelector('ul, ol, table, .seznam')) {
      const moje = popisky(e);
      je = vSeznamu(e) || stejne(e).some((x) => x !== e && maData(x) && (!moje.length || popisky(x).some((t) => moje.includes(t))));
    }
    radkyEl.set(e, je);
    return je;
  };
  const vRadku = (el) => {
    let nejbliz = null;
    for (let e = el; e && e !== koren; e = e.parentElement) {
      if (!jeRadek(e)) continue;
      // A cell or a line inside a row of a table or a list belongs to it.
      if (e.matches('li, tr, [role=listitem], [role=row]')) return e;
      nejbliz = nejbliz || e;
    }
    return nejbliz;
  };

  // The customer's rights stay in sight wherever a product puts them.
  const PRAVA = /^(stáhnout (moje |má |svá )?data|smazat (můj |svůj )?účet|odstoupit od smlouvy|download my data|delete (my |the )?account|withdraw from)/i;
  const pravo = (el) => el.closest('.ucet-odkazy, #stahnout-data, #smazat-ucet, #odhlasit') || PRAVA.test(norm(el.innerText || ''));
  const LISTINY = ['zasady', 'podminky', 'odstoupen', 'zpracovatelska', 'smazani-uctu', 'privacy', 'terms', 'data-processing']
    .map((x) => `a[href*="${x}"]`).join(', ');
  // A consent: one tick box whose name says so or whose label names what is
  // agreed to by a link, with its label.
  const souhlas = (el) => {
    const c = el.matches('input') ? el : (el.closest('label') || {}).control;
    return Boolean(c && c.type === 'checkbox' && (/souhlas|consent/i.test(`${c.id} ${c.name}`)
      || [...(c.labels || [])].some((l) => l.querySelector(LISTINY))));
  };
  // The sentence that links to a legal page, not the paragraph around it: a
  // link to the terms used to take 76 words of help with it. Over 30 words it
  // is no consent's sentence and only the link's own words are the law's.
  const pravniVety = new Map();
  const bezVety = (n) => {
    const blok = n.parentElement.closest('p, li, label, small, div, section');
    if (!blok || !blok.querySelector(LISTINY)) return n.nodeValue;
    if (!pravniVety.has(blok)) {
      const uzly = [], w = document.createTreeWalker(blok, NodeFilter.SHOW_TEXT);
      let cele = '';
      for (let u = w.nextNode(); u; u = w.nextNode()) {
        // Another block between two texts ends the sentence as a full stop does.
        const jiny = u.parentElement.closest('p, li, label, small, div, section, h1, h2, h3, button') !== blok;
        uzly.push({u, od: cele.length, odkaz: !jiny && Boolean(u.parentElement.closest(LISTINY))});
        cele += jiny ? '\u0000'.repeat(u.nodeValue.length) : u.nodeValue;
      }
      const meze = [0, ...[...cele.matchAll(/[.!?…]+(?=\s)|\u0000+/g)].map((m) => m.index + m[0].length), cele.length];
      const ven = new Map();
      for (const o of uzly.filter((x) => x.odkaz)) {
        const konec = o.od + o.u.nodeValue.length;
        let od = Math.max(...meze.filter((m) => m <= o.od)), po = Math.min(...meze.filter((m) => m >= konec));
        if (slova(cele.slice(od, po).replace(/\u0000/g, ' ')) > 30) { od = o.od; po = konec; }
        for (const x of uzly) {
          const a = Math.max(od, x.od), b = Math.min(po, x.od + x.u.nodeValue.length);
          if (a < b) ven.set(x.u, [...(ven.get(x.u) || []), [a - x.od, b - x.od]]);
        }
      }
      pravniVety.set(blok, ven);
    }
    return (pravniVety.get(blok).get(n) || []).reduce(
      (t, [a, b]) => t.slice(0, a) + ' '.repeat(b - a) + t.slice(b), n.nodeValue);
  };
  const tisk = [...document.querySelectorAll('[data-tisk^="#"]')]
    .map((b) => document.getElementById(b.getAttribute('data-tisk').slice(1))).filter(Boolean);
  const fraze = new Map(), stavy = new Map();
  const volba = (el) => { const l = el.closest('label'); return Boolean(l && l.control && ['radio', 'checkbox'].includes(l.control.type)); };
  const w = document.createTreeWalker(koren, NodeFilter.SHOW_TEXT);
  for (let n = w.nextNode(); n; n = w.nextNode()) {
    const el = n.parentElement;
    if (!el || el.closest('svg, script, style, select, template, noscript') || mimo(el) || souhlas(el) || (el.closest(TLACITKA) && pravo(el.closest(TLACITKA)))
        || tisk.some((d) => d.contains(el)) || !vid(el)) continue;
    const t = norm(bezVety(n)), z = bezDat(t);
    if (!slova(z)) continue;
    fraze.set(z.replace(/\d+/g, '0'), slova(z));
    // The words of a choice (a radio's label) are the form's, not a state.
    if (z === t && !/\d/.test(z) && !el.closest('button, a.tlacitko') && !volba(el) && vRadku(el)) {
      const s = stavy.get(z) || {krat: 0, prvek: el.tagName.toLowerCase() + (el.classList[0] ? '.' + el.classList[0] : '')};
      s.krat += 1;
      stavy.set(z, s);
    }
  }

  const sonda = document.createElement('span');
  sonda.style.color = 'var(--barva-akce, var(--barva-inkoust))';
  document.body.appendChild(sonda);
  const akce = getComputedStyle(sonda).color;
  sonda.remove();
  // A way to another screen, not an action on this one: a row that says so by
  // its arrow, or a button that names the screen it opens.
  // "Smazat stěnu ›" is an action whatever it ends with.
  const MAZE = /^(smazat|odstranit|zrušit|delete|remove|cancel)(?!\p{L})/iu;
  const rozcesti = (el) => !MAZE.test(norm(el.innerText || '')) && (el.closest('.rozcestnik > *') === el
    || (el.matches('.radek') && (/[›»→]\s*$/u.test(norm(el.textContent)) || el.querySelector('use[href$="#dalsi"], use[href$="#rozbalit"]')))
    || [...el.attributes].some((a) => a.name.startsWith('data-') && /^[\w-]+$/.test(a.value)
      && (document.getElementById(a.value) || {classList: {contains: () => false}}).classList.contains('obrazovka')));
  const vedlejsi = [], hlavni = [], radky = new Map();
  for (const el of koren.querySelectorAll(TLACITKA)) {
    // A chip or a tab is a state, not an action; the account's three small
    // links (sign out, my data, delete) are where the standard puts them.
    if (!vid(el) || mimo(el) || pravo(el) || rozcesti(el) || el.matches('[aria-pressed], [aria-selected], [aria-current], [role=tab], [role=radio], [role=switch]')) continue;
    const r = vRadku(el);
    // A record opened by its own name is the row, not one more button in it.
    if (r) { if (r !== el && !(maData(el) && !slova(bezDat(norm(el.innerText || ''))))) radky.set(r, [...(radky.get(r) || []), popis(el)]); }
    else (getComputedStyle(el).backgroundColor === akce ? hlavni : vedlejsi).push(popis(el));
  }

  const skupiny = new Set(), poliCo = [];
  let poli = 0;
  for (const el of koren.querySelectorAll('input, select, textarea')) {
    if (['hidden', 'submit', 'button', 'reset', 'image', 'search'].includes(el.type) || mimo(el) || souhlas(el)) continue;
    if (!vid(el) && !(['radio', 'checkbox'].includes(el.type) && [...(el.labels || [])].some(vid))) continue;
    if (el.type === 'radio') { if (skupiny.has(el.name)) continue; skupiny.add(el.name); }
    if (el.type === 'checkbox') {
      // Picking the customer's records, not filling in a form.
      const popisek = el.closest('label') || el.parentElement;
      if (maData(vRadku(el) || popisek)) continue;
      // Choices under one heading are one field, as radios are.
      const radek = el.closest('li, tr');
      const skupina = el.closest('fieldset, [role=group], .pole') || (radek || popisek).parentElement;
      if (skupiny.has(skupina)) continue;
      skupiny.add(skupina);
    }
    poli += 1;
    // A radio's own label is one of the answers; the question is above it.
    const otazka = el.type === 'radio' && el.closest('fieldset, [role=radiogroup], [role=group]');
    const jmeno = norm((otazka && ((otazka.querySelector('legend') || {}).innerText || otazka.getAttribute('aria-label'))) || ((el.labels || [])[0] || {}).innerText || el.getAttribute('aria-label') || el.placeholder || el.name || '');
    poliCo.push('„' + (norm(bezDat(jmeno).replace(KONTAKT, ' ')).slice(0, 40) || 'pole bez popisku') + '“');
  }

  // Length: the customer's rows past the fifth are their data, not the
  // design. Only the outermost list counts, or its rows' own lists would be
  // taken off twice.
  let navic = 0;
  const seznamy = [];
  for (const p of koren.querySelectorAll('*')) {
    if (p.children.length <= 5 || p.closest('svg') || seznamy.some((s) => s.contains(p))) continue;
    const skupiny = {};
    for (const c of p.children) if (vid(c) && !c.matches('.pole')) (skupiny[klic(c)] = skupiny[klic(c)] || []).push(c);
    for (const s of Object.values(skupiny)) {
      // Theirs also where the page computed it (a cutting list): numbers.
      if (s.length <= 5 || s.filter(zaznam).length * 2 < s.length) continue;
      seznamy.push(p);
      navic += Math.max(0, s[s.length - 1].getBoundingClientRect().bottom - s[4].getBoundingClientRect().bottom);
    }
  }
  const vysky = (vyber) => [...document.querySelectorAll(vyber)].filter(vid).reduce((a, e) => a + e.getBoundingClientRect().height, 0);
  const vyska = panel ? panel.scrollHeight
    : document.documentElement.scrollHeight - vysky('.sg-pruhy, .sg-ukazka-pruh');
  const radek = [...radky.values()].sort((a, b) => b.length - a.length)[0] || [];
  return {slov: [...fraze.values()].reduce((a, b) => a + b, 0), hlavni: panel ? hlavni : [], vedlejsi, v_radku: radek.length, poli,
          vyska: Math.max(0, vyska - navic - vysky('[data-objednavka]')), lista: vysky('.sg-pruh:not(.sg-pruh--dokumenty), .sg-ukazka-pruh'),
          stavy: [...stavy.values()], radek, poli_co: poliCo,
          // Quoted only when the page's or the server's code says them.
          slova_co: [...fraze.entries()].filter(([f]) => nase.has(f)).sort((a, b) => b[1] - a[1]).slice(0, 5).map(([f]) => f.slice(0, 80))};
 };
 const otevrene = [...document.querySelectorAll('details[open]')];
 const radky = otevrene.filter((d) => d.matches('.rozcestnik > details'));
 const slozene = otevrene.filter((d) => d.__sgKlep && !radky.includes(d));
 const mereni = [];
 try {
   slozene.forEach((d) => { d.open = false; });
   for (const d of radky.length > 1 ? radky : [null]) {
     if (d) radky.forEach((x) => { x.open = x === d; });
     mereni.push(zmer());
   }
 } finally {
   otevrene.forEach((d) => { d.open = true; });
 }
 if (mereni.length === 1) return mereni[0];
 // The worst of them on each count, with what was counted there.
 const nej = (k) => mereni.reduce((a, b) => (k(b) > k(a) ? b : a));
 const s = nej((m) => m.slov), v = nej((m) => m.vedlejsi.length), r = nej((m) => m.v_radku), p = nej((m) => m.poli);
 return {...mereni[0], slov: s.slov, slova_co: s.slova_co, vedlejsi: v.vedlejsi, v_radku: r.v_radku, radek: r.radek,
         poli: p.poli, poli_co: p.poli_co, hlavni: nej((m) => m.hlavni.length).hlavni, vyska: nej((m) => m.vyska).vyska,
         stavy: nej((m) => Math.max(0, ...m.stavy.map((x) => x.krat))).stavy};
})()
"""


def prekroceni(m: dict | None) -> list[dict]:
    """What a phone screen has over the simplicity limits: {druh, namereno,
    limit, veta} and `co`, what was counted, for whoever has to fix it. The
    sentence alone is what a report shows. See MAX_VEDLEJSICH."""
    if not m:
        return []
    vyska = SIRKY[1][2]
    out: list[dict] = []

    def pridej(druh: str, namereno: float, limit: float, veta: str, co: str = "") -> None:
        if namereno > limit:
            out.append({"druh": druh, "namereno": namereno, "limit": limit, "veta": veta, "co": co})

    def vycet(x) -> str:
        return ", ".join((x or [])[:MAX_PROBLEMU_NA_DRUH])

    # On the screen itself the older check counts them (_DRUHY "akce"); it
    # does not look into an open panel.
    hlavni, vedlejsi = m.get("hlavni") or [], m["vedlejsi"]
    pridej("hlavni", len(hlavni), 1, f"hlavních tlačítek v otevřeném panelu {len(hlavni)}, nejvýš 1: {vycet(hlavni)}")
    pridej("vedlejsi", len(vedlejsi), MAX_VEDLEJSICH,
           f"vedlejších tlačítek {len(vedlejsi)}, nejvýš {MAX_VEDLEJSICH}: {vycet(vedlejsi)}")
    pridej("v_radku", m["v_radku"], MAX_V_RADKU,
           f"tlačítek v jednom řádku seznamu {m['v_radku']}, nejvýš {MAX_V_RADKU}", vycet(m.get("radek")))
    pridej("poli", m["poli"], MAX_POLI, f"viditelných polí {m['poli']}, nejvýš {MAX_POLI}",
           ", ".join((m.get("poli_co") or [])[:12]))
    pridej("slov", m["slov"], MAX_SLOV_APLIKACE,
           f"slov aplikace (bez dat zákazníka) {m['slov']}, nejvýš {MAX_SLOV_APLIKACE}",
           ("nejdelší: " + " / ".join(f"„{x}“" for x in m["slova_co"])) if m.get("slova_co") else "")
    obrazovek = round(m["vyska"] / vyska, 1)
    pridej("vyska", obrazovek, MAX_OBRAZOVEK,
           f"délka {str(obrazovek).replace('.', ',')} obrazovky telefonu, nejvýš {MAX_OBRAZOVEK:.0f}",
           f"{round(m['vyska'])} px při výšce telefonu {vyska} px, seznam jen do pátého řádku")
    # Never the text itself: what did not come from /api/ (a file the
    # customer opened) cannot be told from the app's own words.
    for s in [s for s in m["stavy"] if s["krat"] > MAX_STAV][:3]:
        pridej("stav", s["krat"], MAX_STAV,
               f"stejný text se v řádcích opakuje {s['krat']}×, nejvýš {MAX_STAV}× ({s['prvek']})")
    lista = round(m["lista"] / vyska * 100)
    pridej("lista", lista, MAX_LISTA, f"lišty nahoře berou {lista} % první obrazovky, nejvýš {MAX_LISTA} %")
    return out


def jednoduchost(m: dict | None) -> list[str]:
    """prekroceni as Czech sentences. Warnings only."""
    return [x["veta"] for x in prekroceni(m)]


def zmer_prekroceni(dt: "_DevTools") -> list[dict]:
    """prekroceni of the screen in the browser right now. A failure of this
    measurement is one more warning (druh "chyba", which is no limit and
    returns nothing): it runs beside the checks that do return a build, and
    must not take their findings (or a persona's shots) along."""
    try:
        return prekroceni(dt.js(_JEDNODUCHOST))
    except Exception as e:  # noqa: BLE001 — whatever it is, the older checks go on
        return [{"druh": "chyba", "namereno": 0, "limit": 0, "co": "",
                 "veta": f"jednoduchost se nepodařilo změřit ({type(e).__name__})"}]


def zmer_jednoduchost(dt: "_DevTools") -> list[str]:
    return [x["veta"] for x in zmer_prekroceni(dt)]


# The way in and the loading skeleton are not screens anybody works on.
_BEZ_JEDNODUCHOSTI = re.compile(r"prihlaseni|nacitani|uvod")


# The keyboard walk (DESIGN.md, Klávesnice a čtečka): real Tab presses, so
# :focus-visible applies as it does for a customer. Before the first one,
# each focusable element's look is noted unfocused; after each press the
# focused one must look different, and be visible at all.
_PRED_TABEM = r"""
(() => {
  if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
  const vzhled = (el) => { const s = getComputedStyle(el);
    return [s.outlineStyle, s.outlineWidth, s.outlineColor, s.boxShadow, s.borderTopColor, s.borderBottomColor,
            s.borderLeftColor, s.backgroundColor, s.color, s.textDecorationLine].join('|'); };
  window.__sgVzhled = new WeakMap();
  window.__sgVzhledFn = vzhled;
  for (const el of document.querySelectorAll('a[href], button, input, select, textarea, [tabindex]'))
    window.__sgVzhled.set(el, vzhled(el));
  window.__sgVideno = new Set();
  return true;
})()
"""

_PO_TABU = r"""
(() => {
  const el = document.activeElement;
  if (!el || el === document.body || el === document.documentElement) return {konec: true};
  if (window.__sgVideno.has(el)) return {konec: true};
  window.__sgVideno.add(el);
  let s = el.tagName.toLowerCase();
  if (el.id) s += '#' + el.id; else { const c = [...el.classList].slice(0, 2).join('.'); if (c) s += '.' + c; }
  const t = (el.innerText || el.value || el.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ').slice(0, 30);
  const popis = t ? s + ' „' + t + '“' : s;
  const r = el.getBoundingClientRect();
  let videt = r.width >= 2 && r.height >= 2 && r.bottom > 0 && r.right > 0
    && r.top < innerHeight && r.left < innerWidth;
  for (let e = el; e && videt; e = e.parentElement) {
    const cs = getComputedStyle(e);
    if (cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) videt = false;
  }
  const pred = window.__sgVzhled.get(el);
  const znacka = pred === undefined || pred !== window.__sgVzhledFn(el);
  return {popis, videt, znacka, uvnitr: !!el.closest('.sg-start')};
})()
"""

KROKU_TABU = 40  # per screen — past this a page is long enough to judge


def _klavesnice(dt: "_DevTools") -> dict[str, list[str]]:
    """Tab through the shown screen; {druh: [element, …]} of what failed."""
    out: dict[str, list[str]] = {"fokus_skryty": [], "fokus_bez_znacky": []}
    dt.js(_PRED_TABEM)
    for _ in range(KROKU_TABU):
        for typ in ("keyDown", "keyUp"):
            dt.volej("Input.dispatchKeyEvent", type=typ, key="Tab", code="Tab",
                     windowsVirtualKeyCode=9, nativeVirtualKeyCode=9)
        stav = dt.js(_PO_TABU) or {"konec": True}
        if stav.get("konec"):
            break
        if stav.get("uvnitr"):
            continue
        if not stav.get("videt") and len(out["fokus_skryty"]) < MAX_PROBLEMU_NA_DRUH:
            out["fokus_skryty"].append(stav["popis"])
        elif stav.get("videt") and not stav.get("znacka") and len(out["fokus_bez_znacky"]) < MAX_PROBLEMU_NA_DRUH:
            out["fokus_bez_znacky"].append(stav["popis"])
    return out

_UVODNI = r"""
(() => {
  const s = document.querySelector('.sg-start');
  if (!s || !s.isConnected) return 'pryc';
  const cs = getComputedStyle(s);
  return (s.hidden || cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) ? 'pryc' : 'videt';
})()
"""

# Injected before any page script: notes that the splash appeared at all.
# Sampling after the load event raced with simtegen.js's own 2.5 s fallback
# on a slow runner — the logo had come and gone before anyone looked.
_HLIDAC_UVODNI = r"""
window.__sgStart = { videna: false };
new MutationObserver((zmeny, o) => {
  if (document.querySelector('.sg-start')) { window.__sgStart.videna = true; o.disconnect(); }
}).observe(document, { childList: true, subtree: true });
// What the Content-Security-Policy refused: in production that piece of the
// page silently does nothing — or the page tried to reach a foreign server.
window.__sgCsp = [];
document.addEventListener('securitypolicyviolation', (e) => {
  const zaznam = (e.effectiveDirective || e.violatedDirective) + ' ← ' + (e.blockedURI || 'inline');
  if (!window.__sgCsp.includes(zaznam)) window.__sgCsp.push(zaznam);
});
"""

_OBRAZOVKY = "[...document.querySelectorAll('.obrazovka[id]')].map((e) => e.id)"

# Czech left on an English screen (DESIGN.md, Jazyky): visible text with a
# letter only Czech uses. Á, é, í, ó, ú, ý are left out — they occur in
# English names and loanwords; ě, š, č, ř, ž, ů, ť, ď, ň do not. What is
# marked as another language (the "Čeština" button of the switcher, a
# quoted Czech name with lang="cs") and the product's own name pass.
_CESKA_PISMENA = "ěščřžůťďňĚŠČŘŽŮŤĎŇ"
_NEPRELOZENO = r"""
(() => {
  const CZ = /[%(pismena)s]/;
  const nazev = (document.querySelector('meta[name="application-name"]') || {}).content || '';
  const out = [];
  const vid = (el) => el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
  const cizi = (el) => { const l = el.closest('[lang]'); return l && !/^en/i.test(l.getAttribute('lang')); };
  const pridej = (text) => { const k = text.replace(/\s+/g, ' ').trim().slice(0, 60);
                             if (k && !out.includes(k) && out.length < 12) out.push(k); };
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let u = w.nextNode(); u; u = w.nextNode()) {
    const el = u.parentElement;
    if (!el || !CZ.test(u.nodeValue.split(nazev).join(''))) continue;
    if (el.closest('script, style, noscript, template, code, pre, [translate="no"], .sg-start') || cizi(el) || !vid(el)) continue;
    pridej(u.nodeValue);
  }
  for (const el of document.body.querySelectorAll('[placeholder], [aria-label], [title]')) {
    if (cizi(el) || !vid(el) || el.closest('.sg-start')) continue;
    for (const a of ['placeholder', 'aria-label', 'title']) {
      const v = el.getAttribute(a);
      if (v && CZ.test(v.split(nazev).join(''))) pridej(v);
    }
  }
  return out;
})()
""" % {"pismena": _CESKA_PISMENA}


def jazyky_stranky(stranka: Path) -> list[str]:
    """What the page says it speaks (<meta name="simtegen-jazyky">, or the
    one language of a language page), Czech when it says nothing — the same
    reading as simtegen.js."""
    import re

    try:
        html = stranka.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ["cs"]
    m = re.search(r'<meta\s+name=["\']simtegen-(?:jazyky|jazyk-stranky)["\']\s+content=["\']([^"\']*)["\']', html)
    return [j for j in re.split(r"[\s,]+", m.group(1)) if j] if m else ["cs"]
_AKTIVNI = r"""
(() => { const o = [...document.querySelectorAll('.obrazovka[id]')].find((e) =>
  !e.hidden && getComputedStyle(e).display !== 'none'); return o ? o.id : null; })()
"""

# Reporting is mandatory: some .nahlasit-chybu must be on screen (scrolling
# allowed — the footer counts), and clicking it must open the form that
# simtegen.js builds.
_HLASENI_VIDET = r"""
(() => [...document.querySelectorAll('.nahlasit-chybu')].some((el) => {
  const r = el.getBoundingClientRect();
  if (r.width < 2 || r.height < 2) return false;
  for (let e = el; e; e = e.parentElement) {
    const cs = getComputedStyle(e);
    if (cs.display === 'none' || cs.visibility === 'hidden') return false;
  }
  return true;
}))()
"""

_HLASENI_OTEVRI = r"""
(() => {
  const vid = (el) => { const r = el.getBoundingClientRect(); return r.width > 1 && r.height > 1; };
  const tl = [...document.querySelectorAll('.nahlasit-chybu')].find(vid);
  if (!tl) return 'bez-tlacitka';
  tl.click();
  const panel = document.querySelector('.sg-hlaseni');
  if (!panel || panel.hidden) return 'neotevrel';
  const pole = panel.querySelector('textarea');
  if (!pole || !vid(pole) || !(pole.labels && pole.labels.length)) return 'bez-pole';
  return 'ok';
})()
"""

_HLASENI_ZAVRI = r"""
(() => { const p = document.querySelector('.sg-hlaseni'); const z = p && p.querySelector('.tlacitko.tiche');
  if (z) z.click(); return !p || p.hidden; })()
"""


def _zkus_hlaseni(dt: "_DevTools", jmeno: str, obrazovky: list, nalezy: dict) -> list[str]:
    """Click the report button on the first screen that shows one, check the
    form opened, measure the form itself (it is part of every app), close."""
    _velikost(dt, SIRKY[1][1], SIRKY[1][2])
    for obrazovka in obrazovky:
        if obrazovka:
            dt.js(_UKAZ % json.dumps(obrazovka))
        if not dt.js(_HLASENI_VIDET):
            continue
        stav = dt.js(_HLASENI_OTEVRI)
        if stav != "ok":
            return [f"web/{jmeno}: klepnutí na „Nahlásit chybu“ neotevřelo formulář s popsaným polem "
                    f"({stav}) — formulář staví simtegen.js, stránka ho musí načítat."]
        time.sleep(0.2)
        dt.js("window.__sgKoren = document.querySelector('.sg-hlaseni')")
        nalez = dt.js(_MERENI) or {}
        dt.js("window.__sgKoren = null")
        for druh, popis in _DRUHY.items():
            for polozka in nalez.get(druh) or ():
                kde_nalez = nalezy.setdefault((jmeno, "light", popis, polozka), {"obrazovky": [], "sirky": []})
                if "formulář hlášení" not in kde_nalez["obrazovky"]:
                    kde_nalez["obrazovky"].append("formulář hlášení")
                if str(SIRKY[1][1]) not in kde_nalez["sirky"]:
                    kde_nalez["sirky"].append(str(SIRKY[1][1]))
        dt.js(_HLASENI_ZAVRI)
        return []
    return []

_UKAZ = r"""
((id) => {
  if (typeof window.ukaz === 'function') { try { window.ukaz(id); return true; } catch (e) {} }
  document.querySelectorAll('.obrazovka').forEach((o) => {
    o.hidden = o.id !== id; o.classList.toggle('aktivni', o.id === id);
  });
  return true;
})(%s)
"""


# What the browser gets from the caller's environment: only what it needs to
# start, find its own files and fonts, and write its temporary data — never
# a token, a key or a setting of whoever runs the check (the page it renders
# is the product's, and a browser hands its environment to its children).
# __COMPAT_LAYER stays out on purpose: a Windows compatibility shim some
# launchers pass down (seen: DetectorsAppHealth), under which Edge 155 hands
# the window to the user's running Edge and exits 0 — no DevToolsActivePort.
_PROSTREDI_PROHLIZECE = frozenset({
    # Windows
    "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATH", "PATHEXT", "TEMP", "TMP",
    "LOCALAPPDATA", "APPDATA", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "PUBLIC", "ALLUSERSPROFILE",
    "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "COMMONPROGRAMFILES",
    "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432", "COMPUTERNAME", "USERNAME", "USERDOMAIN", "OS",
    "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER",
    # Linux and macOS
    "HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "LANGUAGE", "TZ", "DISPLAY", "WAYLAND_DISPLAY",
    "DBUS_SESSION_BUS_ADDRESS", "FONTCONFIG_FILE", "FONTCONFIG_PATH",
})


def prostredi_prohlizece() -> dict[str, str]:
    return {**{k: v for k, v in os.environ.items()
               if k.upper() in _PROSTREDI_PROHLIZECE or k.upper().startswith(("LC_", "XDG_"))},
            **_BEZ_AKTUALNI_SLOZKY}


# Offline, by two locks (audit 12. 12. 2026, B-05). The resolver rule alone
# maps every NAME to nowhere, but an address written as digits — IPv4,
# IPv6, an IPv4-mapped [::ffff:…] — is never resolved, so it went straight
# out: to the LAN, to a cloud runner's metadata service. So all traffic also
# goes to a proxy that is not there (port 9, discard: nothing listens on
# the loopback), with only 127.0.0.1 — where the product is served —
# bypassing it. "<-loopback>" first: Chromium otherwise bypasses the proxy
# implicitly for localhost, the whole 127/8, [::1] and the link-local
# 169.254/16 and [fe80::]/10, and link-local is exactly where a metadata
# service lives. WebRTC may still send UDP around a proxy unless told not
# to, and QUIC is off so nothing tries UDP at all.
_MRTVA_PROXY = "127.0.0.1:9"
_OFFLINE = (
    "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
    "--proxy-bypass-list=<-loopback>;127.0.0.1",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--disable-quic",
)


def _spust_prohlizec(exe: str, profil: Path, log, sit: bool = False) -> tuple[subprocess.Popen, _DevTools]:
    """Start the browser and open our own tab over the browser-level socket.

    Not /json/list + the default tab: on a GitHub runner Chrome came up,
    wrote its port, and still listed no page within 30 s — the first CI run
    of this check failed exactly so. Target.createTarget does not wait for
    anything Chrome decides on its own."""
    argv = [exe, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={profil}",
            "--no-first-run", "--no-default-browser-check", "--disable-extensions",
            "--disable-gpu", "--hide-scrollbars", "--mute-audio", "--disable-sync",
            "--disable-background-networking", "--disable-component-update",
            "--force-color-profile=srgb", "--font-render-hinting=none",
            # A Czech visitor by default, whatever the runner's locale: a
            # product that also speaks English (simtegen.js picks by the
            # browser's languages) is checked in Czech here and in English
            # only where asked for it (?jazyk=en, the pass below).
            "--lang=cs-CZ", "--accept-lang=cs-CZ,cs",
            "about:blank"]
    if not sit:
        # SimteGen's check of a live product after deploy (overeni.py) loads
        # the real site; everything else here stays offline.
        argv[-1:-1] = [*_OFFLINE, f"--proxy-server=http://{_MRTVA_PROXY}"]
    if sys.platform.startswith("linux"):
        # GitHub runners and containers lack the user namespaces Chrome's
        # sandbox wants; the page is our own, served from 127.0.0.1.
        argv.insert(1, "--no-sandbox")
    proces = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=log, env=prostredi_prohlizece())
    try:
        return proces, _pripoj(proces, profil)
    except BaseException:
        # A browser that came up halfway (no port file, no socket, no tab)
        # is the caller's orphan otherwise: it never got the process.
        proces.kill()
        try:
            proces.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        raise


def _smaz_profil(profil: Path) -> None:
    """Edge's helper processes let go of the profile a moment after the
    browser exits, and Windows will not delete an open file. On a busy
    machine the 1.5 s this used to wait was not enough: half-deleted
    profiles stayed in the temp folder (16. 12. 2026). Waiting costs nothing
    when the first try succeeds, which is the usual case."""
    for _ in range(30):
        shutil.rmtree(profil, ignore_errors=True)
        if not profil.exists():
            return
        time.sleep(0.5)


def _pripoj(proces: subprocess.Popen, profil: Path) -> _DevTools:
    soubor = profil / "DevToolsActivePort"
    konec = time.monotonic() + 60
    while True:
        try:
            radky = soubor.read_text(encoding="utf-8", errors="replace").split()
        except OSError:
            # Not there yet — or, on Windows, there and still held open by
            # the browser writing it (PermissionError): seen on the CI runner,
            # where it failed the whole check. Either way: not ready, ask again.
            radky = []
        if len(radky) >= 2:
            break
        if proces.poll() is not None or time.monotonic() > konec:
            raise RuntimeError("prohlížeč se nespustil (DevToolsActivePort nevznikl)")
        time.sleep(0.1)
    dt = _DevTools(_WebSocket(f"ws://127.0.0.1:{int(radky[0])}{radky[1]}", timeout=60))
    cil = dt.volej("Target.createTarget", url="about:blank")["targetId"]
    dt.session = dt.volej("Target.attachToTarget", targetId=cil, flatten=True)["sessionId"]
    return dt


def _sekundy(ms: int) -> str:
    return f"{ms / 1000:.1f}".replace(".", ",")


def _rychlost(dt: "_DevTools", url: str) -> dict:
    """The page on a slow phone: {"ms": load, "kb": transferred}. Twice with
    an empty cache, the better run kept — one hiccup of the machine running
    CI must not fail a product; while every run is over the limit, again
    (RYCHLOST_POKUSU_MAX). The throttling is always lifted after."""
    vysledky = []
    try:
        dt.volej("Network.enable")
        dt.volej("Network.setCacheDisabled", cacheDisabled=True)
        # A first visit: the product's service worker (offline, Play app)
        # installs on the first load and answers the second from its cache,
        # past the network and its throttling — 0.1 s for 150 kB.
        dt.volej("Network.setBypassServiceWorker", bypass=True)
        dt.volej("Network.emulateNetworkConditions", offline=False, **POMALY_MOBIL)
        dt.volej("Emulation.setCPUThrottlingRate", rate=POMALY_PROCESOR)
        for pokus in range(RYCHLOST_POKUSU_MAX):
            if pokus >= RYCHLOST_POKUSU:
                # No load at all (60 s each) is not a hiccup: no more waiting.
                if not vysledky or min(m["ms"] for m in vysledky) <= RYCHLOST_LIMIT_MS:
                    break
                time.sleep(1)  # let the other work on the machine move on
            dt.volej("Page.navigate", url=url)
            if not dt.cekej_na("Page.loadEventFired", 60):
                continue
            mereni = dt.js("""(() => {
              const n = performance.getEntriesByType('navigation')[0];
              const bajty = performance.getEntriesByType('resource').reduce((a, x) => a + (x.transferSize || 0), 0);
              return {ms: Math.round(n.loadEventStart), kb: Math.round((n.transferSize + bajty) / 1024)};
            })()""")
            if mereni:
                vysledky.append(mereni)
    finally:
        dt.volej("Emulation.setCPUThrottlingRate", rate=1)
        dt.volej("Network.emulateNetworkConditions", offline=False, latency=0,
                 downloadThroughput=-1, uploadThroughput=-1)
        dt.volej("Network.setCacheDisabled", cacheDisabled=False)
        dt.volej("Network.setBypassServiceWorker", bypass=False)
    return min(vysledky, key=lambda m: m["ms"]) if vysledky else {"ms": None, "kb": None}


def _velikost(dt: _DevTools, sirka: int, vyska: int) -> None:
    dt.volej("Emulation.setDeviceMetricsOverride", width=sirka, height=vyska,
             deviceScaleFactor=1, mobile=False)
    time.sleep(0.15)


def _snimky_s_daty(root: Path) -> list[dict]:
    """The manifest's store shots that click into data (aplikace.snimky with
    kliky) — at most four, the ones a plain screen switch cannot show."""
    try:
        manifest = json.loads((root / "data-manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    vse = (manifest.get("aplikace") or {}).get("snimky") or []
    return [x for x in vse if isinstance(x, dict) and x.get("kliky")][:4]


def _snimek_s_daty(dt: "_DevTools", zaklad: str, snimek: dict, snimky: Path,
                   snimky_out: list[dict], nalezy: dict, upozorneni: list[str] | None = None) -> None:
    """Fresh load, the screen, its clicks; measured and photographed on a
    phone (and a tablet when the shot says so). Findings join the rest
    under the shot's label, so the builder knows where it was."""
    stitek = str(snimek.get("stitek") or snimek.get("titulek") or "snímek")[:40]
    rozmery = [SIRKY[1]] + ([SIRKY[2]] if snimek.get("tablet") else [])
    for nazev, sirka, vyska, _ in rozmery:
        if len(snimky_out) >= MAX_SNIMKU:
            return
        _velikost(dt, sirka, vyska)
        dt.volej("Page.navigate", url=zaklad + "/index.html")
        if not dt.cekej_na("Page.loadEventFired", 20):
            return
        konec = time.monotonic() + 5
        while dt.js(_UVODNI) == "videt" and time.monotonic() < konec:
            time.sleep(0.1)
        time.sleep(1.5)
        if snimek.get("obrazovka"):
            dt.js(_UKAZ % json.dumps(snimek["obrazovka"]))
            time.sleep(0.4)
        for selektor in snimek.get("kliky") or []:
            dt.js("(() => { const e = document.querySelector(%s); if (e) e.click(); return !!e; })()"
                  % json.dumps(selektor))
            time.sleep(0.8)
        time.sleep(1.0)
        nalez = dt.js(_MERENI) or {}
        if upozorneni is not None and nazev == "telefon":
            upozorneni.extend(f"web/index.html snímek „{stitek}“: {x}" for x in zmer_jednoduchost(dt))
        for druh, popis in _DRUHY.items():
            for polozka in nalez.get(druh) or ():
                kde_nalez = nalezy.setdefault(("index.html", "light", popis, polozka), {"obrazovky": [], "sirky": []})
                for pole, hodnota in (("obrazovky", f"snímek „{stitek}“"), ("sirky", str(sirka))):
                    if hodnota not in kde_nalez[pole]:
                        kde_nalez[pole].append(hodnota)
        vyska_stranky = dt.js("document.documentElement.scrollHeight") or vyska
        data = dt.volej("Page.captureScreenshot", format="jpeg", quality=72, captureBeyondViewport=True,
                        clip={"x": 0, "y": 0, "width": sirka, "height": min(int(vyska_stranky), vyska * 2),
                              "scale": 1})["data"]
        jmeno = f"data-{len(snimky_out) + 1:02d}-{nazev}.jpg"
        (snimky / jmeno).write_bytes(base64.b64decode(data))
        snimky_out.append({"soubor": str(snimky / jmeno),
                           "popis": f"„{stitek}“ (otevřeno klepnutím z manifestu), {nazev} {sirka}×{vyska} px, "
                                    "přihlášeně s ukázkovými daty",
                           "prihlaseno": True})


def _ukazkovy_ucet(root: Path, zasobnik: contextlib.ExitStack) -> tuple[str, str] | str:
    """(base URL, cookie) of the product's real API running locally with
    the demo data logged in — or a sentence why not. The same machinery as
    the store screenshots (obchod) and the acceptance tests: local D1, no
    production data, the demo account from play/ukazka.json."""
    if not ((root / "db").exists() and (root / "play" / "ukazka.json").exists()
            and (root / "wrangler.toml.sablona").exists()):
        return "produkt nemá databázi s ukázkovými daty"
    npx = najdi_program("npx")
    if npx is None:
        return "chybí Node.js (npx)"
    import uat_kontrola

    try:
        zaklad = zasobnik.enter_context(uat_kontrola.api_produktu(root, npx))
    except Exception as e:  # noqa: BLE001 — the signed-out check still runs
        return f"API produktu se nespustilo: {e}"[:240]
    klient = uat_kontrola.Klient(zaklad, "ukazka")
    chyba = klient.prihlas(uat_kontrola.UKAZKOVY_UCET)
    chyby = [chyba] if chyba else uat_kontrola.spust_ukazku(root, klient)
    if chyby:
        return ("ukázková data se nenahrála: " + "; ".join(chyby))[:240]
    return zaklad, klient.cookie


def zkontroluj(root: Path | None = None, *, snimky: Path | None = None,
               povinne: bool = False, prihlasit: bool = False,
               upozorneni: list[str] | None = None) -> tuple[list[str], list[dict], str]:
    """Returns (problems, screenshots, note). Problems are Czech sentences for
    the builder; screenshots are {soubor, popis} for the reviewer; the note
    says which browser ran, or why nothing did.

    prihlasit (the reviewer's run): a product with accounts is measured and
    photographed logged in as the demo account, on its real API with the
    demo data. Signed out, every list and number was empty, and the
    reviewer judged the design of a login page and blank states. When the
    API or the data will not come up, the check falls back to signed out
    and the note says why — a review must never wait on wrangler.

    upozorneni: a list the simplicity warnings are added to (jednoduchost).
    Its own list, not a part of the answer: whoever does not ask for them —
    a product's CI — must not even be able to fail on one."""
    root = Path(root or Path(__file__).resolve().parent)
    web = root / "web"
    stranky = sorted(p for p in web.glob("*.html") if p.name not in PRESKOCIT) if web.is_dir() else []
    if not stranky:
        return [], [], "žádná obrazovka ke kontrole"
    exe = najdi_prohlizec()
    if exe is None:
        if povinne:
            return ["vizuální kontrola: na stroji není Chrome, Chromium ani Edge"], [], ""
        return [], [], "prohlížeč nenalezen — vizuální kontrola přeskočena"

    problemy: list[str] = []
    vynechat = JEN_APLIKACE if je_web_firmy(root) else set()
    # (page, scheme, kind, item) -> where it was seen. A shared footer is
    # one problem, not fourteen — the first real product printed it per screen.
    nalezy: dict[tuple, dict[str, list[str]]] = {}
    obrazovek_na_strance: dict[str, int] = {}
    rychlosti: dict[str, dict] = {}
    snimky_out: list[dict] = []
    if snimky is not None:
        snimky.mkdir(parents=True, exist_ok=True)
    zasobnik = contextlib.ExitStack()
    prihlaseni = _ukazkovy_ucet(root, zasobnik) if prihlasit else "nepožádáno"
    server = None
    if isinstance(prihlaseni, tuple):
        zaklad, cookie = prihlaseni
    else:
        server = _server(web)
        zaklad, cookie = f"http://127.0.0.1:{server.server_address[1]}", None
    profil = Path(tempfile.mkdtemp(prefix="simtegen-prohlizec-"))
    proces = None
    dt = None
    fd, log_jmeno = tempfile.mkstemp(prefix="simtegen-prohlizec-", suffix=".log")
    log_cesta = Path(log_jmeno)
    log = os.fdopen(fd, "wb")  # the one handle — a second open() leaked mkstemp's
    try:
        proces, dt = _spust_prohlizec(exe, profil, log)
        dt.volej("Page.enable")
        dt.volej("Page.addScriptToEvaluateOnNewDocument", source=_HLIDAC_UVODNI)
        if upozorneni is not None:
            dt.volej("Page.addScriptToEvaluateOnNewDocument", source=sber_dat(root))
        if cookie:
            jmeno, _, hodnota = cookie.partition("=")
            dt.volej("Network.setCookie", name=jmeno, value=hodnota, url=zaklad + "/", path="/")
        # Logged in, the store shots (aplikace.snimky with their clicks) are
        # the screens that hold data — an opened order, a drawing — which
        # ukaz() alone cannot reach. They are taken last but keep places.
        s_daty = _snimky_s_daty(root) if (cookie and snimky is not None) else []
        rezerva = sum(1 + bool(x.get("tablet")) for x in s_daty)
        for stranka in stranky:
            # Speed first, on its own load: the checks below wait and click,
            # and would only blur what a customer's first visit costs.
            _velikost(dt, SIRKY[1][1], SIRKY[1][2])
            rychlost = _rychlost(dt, f"{zaklad}/{stranka.name}")
            rychlosti[stranka.name] = rychlost
            if rychlost["ms"] is None:
                problemy.append(f"web/{stranka.name}: na pomalém mobilu se stránka nenačetla do 60 s")
            elif rychlost["ms"] > RYCHLOST_LIMIT_MS:
                problemy.append(
                    f"web/{stranka.name}: první obrazovka se na pomalém mobilu (4G, {POMALY_PROCESOR}× pomalejší "
                    f"procesor) načte za {_sekundy(rychlost['ms'])} s, limit {_sekundy(RYCHLOST_LIMIT_MS)} s; "
                    f"přenese se {rychlost['kb']} kB — rozděl stránku nebo odlož, co první obrazovka "
                    "nepotřebuje (viz Rychlost v DESIGN.md).")
            for schema in ("light", "dark"):
                # Reduced motion: the screen fade-in must not be photographed
                # half-way (it once made a finished screen look washed out).
                dt.volej("Emulation.setEmulatedMedia", features=[
                    {"name": "prefers-color-scheme", "value": schema},
                    {"name": "prefers-reduced-motion", "value": "reduce"}])
                _velikost(dt, SIRKY[1][1], SIRKY[1][2])
                dt.volej("Page.navigate", url=f"{zaklad}/{stranka.name}")
                if not dt.cekej_na("Page.loadEventFired", 20):
                    problemy.append(f"web/{stranka.name}: stránka se nenačetla do 20 s")
                    break
                if schema == "light":
                    videla = bool(dt.js("window.__sgStart && window.__sgStart.videna"))
                    konec = time.monotonic() + 4
                    while dt.js(_UVODNI) == "videt" and time.monotonic() < konec:
                        time.sleep(0.1)
                    if not videla:
                        problemy.append(f"web/{stranka.name}: úvodní obrazovka se značkou SimteGen se "
                                        "neukázala (načítá se simtegen.js jako první v <body>?)")
                    elif dt.js(_UVODNI) == "videt":
                        problemy.append(f"web/{stranka.name}: úvodní obrazovka nezmizela ani po 4 s")
                else:
                    time.sleep(1.0)
                # The app's first /api/ answers settle (401 signed out; with
                # the demo data real lists, which take longer).
                time.sleep(1.5 if cookie else 0.4)
                obrazovky = dt.js(_OBRAZOVKY) or [None]
                # Logged in, the screen the app itself opened is the one a
                # customer sees first: it goes first, so it gets all widths.
                aktivni = dt.js(_AKTIVNI) if cookie else None
                if aktivni in obrazovky:
                    obrazovky = [aktivni] + [o for o in obrazovky if o != aktivni]
                obrazovek_na_strance[stranka.name] = len(obrazovky)
                bez_hlaseni: list[str] = []
                fotografovano = 0
                vyfoceno: set = set()
                for obrazovka in obrazovky:
                    if obrazovka:
                        dt.js(_UKAZ % json.dumps(obrazovka))
                    kde = f"web/{stranka.name}" + (f" #{obrazovka}" if obrazovka else "")
                    # A screen that needs a selection (an order's detail) falls
                    # back to the list; the same picture twice says nothing.
                    ukazano = dt.js(_AKTIVNI) if obrazovka else None
                    znovu = obrazovka is not None and ukazano in vyfoceno and ukazano != obrazovka
                    # The loading skeleton is a state worth checking, not worth
                    # a reviewer's picture; the first screens get all widths.
                    # Dark mode gets one picture — the first screen on a phone —
                    # so the reviewer sees the scheme, not only its contrast.
                    fotit_obrazovku = "nacitani" not in (obrazovka or "") and not znovu and (
                        schema == "light" or fotografovano == 0)
                    siroce = fotografovano < SIROCE_OBRAZOVEK and schema == "light"
                    if fotit_obrazovku:
                        fotografovano += 1
                        vyfoceno.add(ukazano or obrazovka)
                    # Dark mode changes colours, not layout: contrast only.
                    sirky = SIRKY if schema == "light" else (SIRKY[1],)
                    for nazev, sirka, vyska, fotit in sirky:
                        _velikost(dt, sirka, vyska)
                        nalez = dt.js(_MERENI) or {}
                        if (upozorneni is not None and schema == "light" and nazev == "telefon" and not znovu
                                and not vynechat and stranka.name not in TEXTOVE_STRANKY
                                and not _BEZ_JEDNODUCHOSTI.search(ukazano or obrazovka or "")):
                            upozorneni.extend(f"{kde}: {x}" for x in zmer_jednoduchost(dt))
                        if schema == "light" and nazev == "telefon" and not dt.js(_HLASENI_VIDET):
                            bez_hlaseni.append(obrazovka or stranka.name)
                        for rozbalene in dt.js(_ROZBALENE) or ():
                            for druh, polozky in (rozbalene or {}).items():
                                if isinstance(polozky, list):
                                    nalez[druh] = [*(nalez.get(druh) or ()), *polozky]
                        for druh, popis in _DRUHY.items():
                            if (schema == "dark" and druh != "kontrast") or druh in vynechat \
                                    or (stranka.name in TEXTOVE_STRANKY and druh in JEN_APLIKACE):
                                continue
                            for polozka in nalez.get(druh) or ():
                                kde_nalez = nalezy.setdefault((stranka.name, schema, popis, polozka),
                                                              {"obrazovky": [], "sirky": []})
                                for pole, hodnota in (("obrazovky", obrazovka), ("sirky", str(sirka))):
                                    if hodnota not in kde_nalez[pole]:
                                        kde_nalez[pole].append(hodnota)
                        # One place is kept for the dark picture.
                        volno = MAX_SNIMKU - (1 + rezerva if schema == "light" else rezerva)
                        if (snimky is not None and fotit and fotit_obrazovku and len(snimky_out) < volno
                                and (siroce or nazev == "telefon")):
                            vyska_stranky = dt.js("document.documentElement.scrollHeight") or vyska
                            data = dt.volej("Page.captureScreenshot", format="jpeg", quality=72,
                                            captureBeyondViewport=True,
                                            clip={"x": 0, "y": 0, "width": sirka,
                                                  "height": min(int(vyska_stranky), vyska * 2),
                                                  "scale": 1})["data"]
                            tmave = "-tmavy" if schema == "dark" else ""
                            jmeno = f"{stranka.stem}-{obrazovka or 'stranka'}-{nazev}{tmave}.jpg"
                            (snimky / jmeno).write_bytes(base64.b64decode(data))
                            snimky_out.append({"soubor": str(snimky / jmeno),
                                               "popis": f"{kde}, {nazev} {sirka}×{vyska} px"
                                                        + (", tmavý režim" if tmave else "")
                                                        + (", přihlášeně s ukázkovými daty" if cookie else ""),
                                               "prihlaseno": bool(cookie)})
                    if schema == "light":
                        # The keyboard on a notebook, where people use one.
                        _velikost(dt, 1440, 900)
                        for druh, polozky in _klavesnice(dt).items():
                            for polozka in polozky:
                                kde_nalez = nalezy.setdefault((stranka.name, schema, _DRUHY[druh], polozka),
                                                              {"obrazovky": [], "sirky": []})
                                if obrazovka not in kde_nalez["obrazovky"]:
                                    kde_nalez["obrazovky"].append(obrazovka)
                                if "1440" not in kde_nalez["sirky"]:
                                    kde_nalez["sirky"].append("1440")
                if schema == "light":
                    if bez_hlaseni:
                        problemy.append(f"web/{stranka.name}: na obrazovce {', '.join('#' + o for o in bez_hlaseni)} "
                                        "není na telefonu vidět „Nahlásit chybu“ — hlášení musí jít z každé obrazovky.")
                    problemy.extend(_zkus_hlaseni(dt, stranka.name, obrazovky, nalezy))
                    zablokovano = dt.js("window.__sgCsp || []") or []
                    if zablokovano:
                        problemy.append(f"web/{stranka.name}: Content-Security-Policy zablokovala "
                                        + "; ".join(zablokovano[:5]) + " — v produkci by to nefungovalo "
                                        "(nebo stránka volá cizí server).")
        # English: every page that says it speaks English, opened as an
        # English visitor, every screen, signed out (the demo data are
        # Czech on purpose — a Czech customer's records stay Czech).
        dt.volej("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": "light"},
            {"name": "prefers-reduced-motion", "value": "reduce"}])
        for stranka in stranky:
            if "en" not in jazyky_stranky(stranka):
                continue
            if cookie:
                dt.volej("Network.clearBrowserCookies")
            _velikost(dt, SIRKY[1][1], SIRKY[1][2])
            dt.volej("Page.navigate", url=f"{zaklad}/{stranka.name}?jazyk=en")
            if not dt.cekej_na("Page.loadEventFired", 20):
                problemy.append(f"web/{stranka.name}?jazyk=en: anglická stránka se nenačetla do 20 s")
                continue
            time.sleep(0.6)
            if dt.js("document.documentElement.lang") != "en":
                problemy.append(f"web/{stranka.name}: stránka hlásí angličtinu (simtegen-jazyky), ale "
                                "?jazyk=en ji nepřepne — načítá se simtegen.js a texty.js hned za <body>?")
                continue
            cesky: list[str] = []
            for obrazovka in dt.js(_OBRAZOVKY) or [None]:
                if obrazovka:
                    dt.js(_UKAZ % json.dumps(obrazovka))
                for kus in dt.js(_NEPRELOZENO) or []:
                    if kus not in cesky:
                        cesky.append(kus)
            if cesky:
                problemy.append(
                    f"web/{stranka.name} anglicky (?jazyk=en): nepřeložený text — "
                    + "; ".join(f"„{k}“" for k in cesky[:MAX_PROBLEMU_NA_DRUH])
                    + " — přidej klíč do texty.js (cs i en) a prvek označ data-t, text ze skriptu piš "
                    "přes SimteGen.t (viz Jazyky v DESIGN.md).")
        if cookie:
            jmeno, _, hodnota = cookie.partition("=")
            dt.volej("Network.setCookie", name=jmeno, value=hodnota, url=zaklad + "/", path="/")
        if s_daty:
            dt.volej("Emulation.setEmulatedMedia", features=[
                {"name": "prefers-color-scheme", "value": "light"},
                {"name": "prefers-reduced-motion", "value": "reduce"}])
            for snimek in s_daty:
                _snimek_s_daty(dt, zaklad, snimek, snimky, snimky_out, nalezy, upozorneni)
        radky: dict[tuple, list[str]] = {}
        for (jmeno, schema, popis, polozka), kde_nalez in nalezy.items():
            klic = (jmeno, schema, popis, tuple(kde_nalez["obrazovky"]), tuple(kde_nalez["sirky"]))
            radky.setdefault(klic, []).append(polozka)
        for (jmeno, schema, popis, obrazovky_nalezu, sirky_nalezu), polozky in radky.items():
            rezim = ", tmavý režim" if schema == "dark" else ""
            if obrazovky_nalezu == (None,):
                kde = f"web/{jmeno}"
            elif len(obrazovky_nalezu) > 1 and len(obrazovky_nalezu) == obrazovek_na_strance.get(jmeno):
                kde = f"web/{jmeno} (všechny obrazovky)"
            else:
                kde = f"web/{jmeno} " + ", ".join(o if o.startswith(("formulář", "snímek")) else f"#{o}"
                                                  for o in obrazovky_nalezu)
            problemy.append(f"{kde} ({'/'.join(sirky_nalezu)} px{rezim}): {popis} — "
                            + "; ".join(polozky))
        poznamka = f"prohlížeč: {Path(exe).name}" + (
            "; přihlášeně jako ukázkový účet" if cookie
            else f"; nepřihlášeně ({prihlaseni})" if prihlasit else "")
        # The reviewer sees what a slow phone waits, not only whether it passed.
        zmereno = [f"{jmeno} {_sekundy(r['ms'])} s ({r['kb']} kB)" for jmeno, r in rychlosti.items() if r["ms"]]
        if zmereno:
            poznamka += "; pomalý mobil: " + ", ".join(zmereno)
    except (OSError, RuntimeError, ConnectionError, ValueError) as e:
        # A browser that will not start is the machine's problem, not the
        # product's — unless the caller (CI) said the check is mandatory.
        # Chrome's own last words go with it: without them the first CI
        # failure said only "neotevřel stránku".
        log.flush()
        try:
            vystup = log_cesta.read_text(encoding="utf-8", errors="replace").strip()[-400:]
        except OSError:
            vystup = ""
        duvod = f"{e}" + (f" (prohlížeč: {vystup})" if vystup else "")
        if povinne:
            problemy.append(f"vizuální kontrola se nepovedla: {duvod}")
        poznamka = f"vizuální kontrola se nepovedla: {duvod}"
    finally:
        if dt is not None:
            try:
                dt.volej("Browser.close")
            except Exception:
                pass
            dt.ws.zavri()
        if proces is not None:
            try:
                proces.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proces.kill()
                proces.wait()
        if server is not None:
            server.shutdown()
            server.server_close()
        zasobnik.close()  # the product's API (wrangler) and its local D1
        log.close()
        # Edge's helper processes inherit the stderr handle and may outlive
        # the browser by a moment; Windows will not delete an open file.
        for _ in range(10):
            try:
                log_cesta.unlink()
                break
            except FileNotFoundError:
                break
            except OSError:
                time.sleep(0.3)
        _smaz_profil(profil)
    return problemy, snimky_out, poznamka


# ── Google Play assets (the release workflow runs this) ───────────────
#
# Play wants phone screenshots and a 1024×500 feature graphic for every
# listing. Drawing them by hand per product is exactly the repeated manual
# step the firm exists to remove, and the product can render itself: the
# same server and browser as the check, a phone at 1080×1920, each screen,
# and a graphic composed from the design system (paper, product colour,
# name, the SimteGen mark). JPEG, because Play refuses PNG with alpha.

MAX_SNIMKU_OBCHODU = 8
MAX_TABLETU = 4

# The company's mark on the store graphics: the logo "Díl" in its clean
# small form, drawn by styl.css (.znacka-ctverec — block with the bite,
# the piece in the product's colour), so the graphic and the app can never
# show two different logos.
ZNACKA_HTML = '<span class="znacka-ctverec"></span><span class="znacka-slovo">SimteGen</span>'

# The store pictures are composed in the app's own origin: /styl.css brings
# the same fonts and colours the app uses, and the inline styles here are
# allowed by the product's CSP. Texts and the screenshot are set by script
# (textContent, src) — never spliced into markup.
_KOMPOZICE = """<!doctype html><html lang="cs"><head><meta charset="utf-8">
<link rel="stylesheet" href="/styl.css"><link rel="stylesheet" href="/produkt.css">
<style>
  html, body { margin: 0 !important; padding: 0 !important; background: #f6f4ef !important; }
  .sgk { position: relative; overflow: hidden; color: #141414; background-color: #f6f4ef;
         background-image: radial-gradient(circle, #ddd8cd var(--tecka), transparent calc(var(--tecka) + 0.5px));
         font-family: "Schibsted Grotesk", "Helvetica Neue", Arial, sans-serif; }
  .sgk-stitek { position: absolute; display: flex; align-items: center; color: #5e5c57; line-height: 1;
                font-family: "Plex Mono", ui-monospace, monospace; text-transform: uppercase; letter-spacing: 0.18em; }
  .sgk-stitek i { display: block; background: var(--barva-produktu); flex: none; }
  .sgk-titulek { position: absolute; font-weight: 700; line-height: 1; letter-spacing: -0.03em; text-wrap: balance; }
  .sgk-ram { position: absolute; background: #141414; }
  .sgk-ram img { position: absolute; display: block; }
  .sgk-znacka { position: absolute; display: flex; align-items: center; gap: 12px; }
</style></head><body>%s</body></html>"""

# (width, height, body). Positions are the approved design (artifact
# "Kusovník v Obchodě Play", 18. 10. 2026): label and sentence on top, the
# device from below, cut by the edge.
_TELEFON = (1080, 1920, """<div class="sgk" style="width:1080px;height:1920px;--tecka:3px;background-size:60px 60px;background-position:30px 30px">
  <div class="sgk-stitek" style="left:96px;top:118px;font-size:30px;gap:18px"><i style="width:26px;height:26px"></i><span id="st"></span></div>
  <div class="sgk-titulek" id="ti" style="left:96px;top:196px;width:888px;font-size:104px"></div>
  <div class="sgk-ram" id="ram" data-mezera="130" style="left:150px;top:640px;width:780px;height:1600px;border-radius:72px">
    <img id="img" alt="" style="left:22px;top:22px;width:736px;border-radius:52px"></div></div>""")
_TABLET = (1920, 1200, """<div class="sgk" style="width:1920px;height:1200px;--tecka:3px;background-size:60px 60px;background-position:30px 30px">
  <div class="sgk-stitek" style="left:96px;top:110px;font-size:28px;gap:16px"><i style="width:24px;height:24px"></i><span id="st"></span></div>
  <div class="sgk-titulek" id="ti" style="left:96px;top:180px;width:1700px;font-size:92px"></div>
  <div class="sgk-ram" id="ram" data-mezera="90" style="left:250px;top:400px;width:1420px;height:1000px;border-radius:56px">
    <img id="img" alt="" style="left:20px;top:20px;width:1380px;border-radius:38px"></div></div>""")
_GRAFIKA = (1024, 500, """<div class="sgk" style="width:1024px;height:500px;--tecka:2px;background-size:40px 40px;background-position:20px 20px">
  <div class="sgk-stitek" style="left:64px;top:70px;font-size:18px;gap:12px"><i style="width:16px;height:16px"></i><span id="st"></span></div>
  <div class="sgk-titulek" id="ti" style="left:64px;top:112px;width:520px;font-size:62px"></div>
  <div class="sgk-znacka" style="left:64px;top:410px">""" + ZNACKA_HTML + """</div>
  <div class="sgk-ram" style="left:640px;top:58px;width:300px;height:620px;border-radius:34px">
    <img id="img" alt="" style="left:10px;top:10px;width:280px;border-radius:26px"></div></div>""")
# Phone screens are taken at the phone's own layout width; the tablet at the
# wide tablet layout, scaled to the frame's screen. The phone shot is taller
# than 9:16 so the device still runs off the bottom edge after it moves up
# under a short sentence.
_TELEFON_SNIMEK = (360, 720, 3.0)
_TABLET_SNIMEK = (1180, 820, 1380 / 1180)

# The sentence is measured in its own font. A page written by document.write
# says "complete" with its stylesheets still on the way, and until they are in
# there is no font to wait for: fonts.ready is resolved at once. A busy machine
# then measured the fallback font and put the device elsewhere (review of
# #548, 27. 12. 2026). So: the stylesheets first, then each text's font by
# name. Returns how much of the screen the picture shows, as a multiple of
# the screen's width — the picture's edge cuts the rest off.
_DOPLN = r"""
(async (st, ti, src) => {
  document.getElementById('st').textContent = st;
  const titulek = document.getElementById('ti');
  titulek.textContent = ti;
  for (const styl of document.querySelectorAll('link'))
    if (!styl.sheet) await new Promise((hotovo) => { styl.onload = styl.onerror = hotovo; setTimeout(hotovo, 10000); });
  for (const e of document.querySelectorAll('.sgk *')) {
    const s = getComputedStyle(e), text = e.textContent.trim();
    if (text) await document.fonts.load(s.fontWeight + ' ' + s.fontSize + ' ' + s.fontFamily, text);
  }
  await document.fonts.ready;
  // A one- or two-line sentence leaves room: the device moves up under it
  // (never below the designed position), so more of the screen shows.
  const ram = document.getElementById('ram');
  if (ram && ram.dataset.mezera) {
    const pod = titulek.offsetTop + titulek.offsetHeight + Number(ram.dataset.mezera);
    ram.style.top = Math.min(parseFloat(ram.style.top), pod) + 'px';
  }
  const img = document.getElementById('img');
  if (img && src) { img.src = src; try { await img.decode(); } catch (e) {} }
  await document.fonts.ready;
  const obrazovka = img.getBoundingClientRect();
  return (document.querySelector('.sgk').getBoundingClientRect().bottom - obrazovka.top) / obrazovka.width;
})(%s, %s, %s)
"""


# A screen is photographed settled: no request on the way, its fonts and
# pictures in, for a moment on end. The fixed waits below are enough on an
# idle machine; on a busy one the API answers later than that, and half a
# list is another picture. The counter goes in before the page's scripts.
_POCITEJ_DOTAZY = """
(() => {
  const puvodni = window.fetch;
  window.__sgDotazy = 0;
  window.fetch = function (...a) {
    window.__sgDotazy++;
    return puvodni.apply(this, a).finally(() => { window.__sgDotazy--; });
  };
})()
"""
_USTALENO = """
(async () => {
  const konec = performance.now() + 10000;
  let od = performance.now();
  while (performance.now() < konec && performance.now() - od < 300) {
    await new Promise((dal) => setTimeout(dal, 50));
    if (document.readyState !== 'complete' || window.__sgDotazy || document.fonts.status !== 'loaded'
        || [...document.images].some((o) => !o.complete && o.loading !== 'lazy'))
      od = performance.now();
  }
  return true;
})()
"""


def _ustal(dt: _DevTools) -> None:
    for pokus in range(3):
        try:
            dt.js(_USTALENO)
            return
        except RuntimeError:
            # A click may open another page, and the wait dies with the old
            # one: wait on the new. A page that keeps leaving is a fault.
            if pokus == 2:
                raise
            time.sleep(0.5)


def _nacti_aplikaci(dt: _DevTools, url: str) -> None:
    # A load event of the page before (about:blank, the composition written
    # into the page) must not pass for this one's; the empty script first
    # reads whatever still waits in the socket.
    dt.js("0")
    dt._udalosti.clear()
    dt.volej("Page.navigate", url=url)
    dt.cekej_na("Page.loadEventFired", 20)
    konec = time.monotonic() + 5
    while dt.js(_UVODNI) == "videt" and time.monotonic() < konec:
        time.sleep(0.1)
    time.sleep(0.5)


# The store pictures' fingerprint is made of the pictures themselves (see
# obchod), and a screen with a date on it would move it every day while the
# app looks the same: the demo data is relative to today (posun_dni), so
# what changes is only the calendar's words. For the fingerprint — never in
# the picture — they become their shape: each run of digits in a date is 0
# and each weekday or month name one word, so "po 21. 12." and "út 5. 1."
# are both "‹D› 0. 0.", while a new date format (a year, a month name) still
# reads differently. Prices, counts and times are no dates and stay as they
# are: a new price on a screen is a new screen. So a date in digits is only
# a real day and month (1–31, 1–12) and a year of this or the last century
# ("21. 12. 1500 ks" keeps its count), in the shapes the browser writes —
# "21. 12." with a space after the dot, without one only with its year
# ("21.12.2026"), 2026-12-21, 12/21/2026 — and never beside a currency:
# "Costs €9.90." and "€12.90." read as one date until the review of
# 22. 12. 2026, and a new English price kept the old pictures. Short names
# count only beside a number — alone they are ordinary words ("ne") — and
# an English month's only capitalised as the browser writes it ("Dec 21";
# "you may 2" keeps its number).
_BEZ_DATA = r"""
(async () => {
  const O = '(?<![\\p{L}\\p{N}])', P = '(?![\\p{L}\\p{N}])';
  const DEN = 'pondělí|úterý|středa|středu|čtvrtek|čtvrtka|pátek|pátku|sobota|sobotu|neděle|neděli|'
    + 'monday|tuesday|wednesday|thursday|friday|saturday|sunday';
  const MESIC = 'leden|ledna|únor|února|březen|března|duben|dubna|květen|května|červenec|července|'
    + 'červen|června|srpen|srpna|září|říjen|října|listopad|listopadu|prosinec|prosince|'
    + 'january|february|march|april|june|july|august|september|october|november|december';
  const ZKRATKA = 'po|út|st|čt|pá|so|ne|mon|tue|wed|thu|fri|sat|sun';
  const ZKRATKA_M = 'Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec';
  const DEN_C = '(?:0?[1-9]|[12]\\d|3[01])', MES_C = '(?:0?[1-9]|1[0-2])', ROK = '(?:19|20)\\d{2}';
  // Never beside a currency ("2026 €9.90" is a date and then a price).
  const datum = (v) => '(?<![€$£]\\s?)(?:' + v + ')(?!\\s?(?:kč|eur|usd|czk|[€$£](?!\\s?\\d)))';
  const CISLO = datum(DEN_C + '\\.\\s' + MES_C + '\\.(?:\\s?' + ROK + ')?'
    + '|' + DEN_C + '\\.' + MES_C + '\\.' + ROK
    + '|' + ROK + '-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\\d|3[01])'
    + '|(?:' + MES_C + '/' + DEN_C + '|' + DEN_C + '/' + MES_C + ')/' + ROK);
  const re = (v, velka = false) => new RegExp(O + '(?:' + v + ')' + P, velka ? 'gu' : 'giu');
  const nula = (m) => m.replace(/\d+/g, '0');
  const vzory = [
    [re(DEN), () => '‹D›'],
    [re(MESIC), () => '‹M›'],
    [re('(?:' + ZKRATKA_M + ')(?=\\.?\\s*\\d)', true), () => '‹M›'],
    [re('(?<=\\d\\.?\\s*)(?:' + ZKRATKA_M + ')', true), () => '‹M›'],
    [re('(?:' + ZKRATKA + ')(?=\\.?,?\\s*(?:\\d|‹M›))'), () => '‹D›'],
    [re(CISLO), nula],
    [re(datum(DEN_C + '\\.?\\s*‹M›(?:\\s+' + ROK + ')?')), nula],
    [re(datum('‹M›\\.?\\s+(?:' + DEN_C + '(?:,\\s*' + ROK + ')?|' + ROK + ')')), nula],
  ];
  const zmen = (text) => vzory.reduce((t, [vzor, za]) => t.replace(vzor, za), text);
  let zmeny = 0;
  const pruchod = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
  for (let uzel = pruchod.nextNode(); uzel; uzel = pruchod.nextNode()) {
    const novy = zmen(uzel.nodeValue);
    if (novy !== uzel.nodeValue) { uzel.nodeValue = novy; zmeny++; }
  }
  for (const pole of document.querySelectorAll('input, textarea')) {
    if (!pole.value) continue;
    // A date field shows today in the browser's own words, out of reach
    // of the text above: one fixed day of its type instead.
    const pevne = { date: '2000-01-01', 'datetime-local': '2000-01-01T00:00', month: '2000-01', week: '2000-W01' };
    const novy = pole.type in pevne ? pevne[pole.type] : zmen(pole.value);
    if (novy !== pole.value) { pole.value = novy; zmeny++; }
  }
  if (zmeny) await new Promise((hotovo) => requestAnimationFrame(() => requestAnimationFrame(hotovo)));
  return zmeny;
})()
"""


# The template's bars (days of the trial, a price or legal change, the
# reason for leaving) speak to one account at one time, not to somebody
# choosing an app: on 27. 12. 2026 the notice of new terms covered the whole
# phone in every store picture of GateLog, live on Google Play. The bars come
# after /api/ja and a further fetch, some later than the first shot, and a
# click may load another page — so the rule goes in before any page's script
# and holds for whatever is inserted later. A constructed sheet, because the
# product's CSP does not apply to it. Only for the store: the check itself
# (zkontroluj) and the personas must see the bars as the customer does.
# With them go what the shot's own clicks leave behind: a toast longer than
# the wait below (Pneusklad's "Vrátit" lay over the main button) and the
# focus ring — the clicks are scripted, so the browser takes them for a
# keyboard and frames the heading the app moved focus to; a finger never
# sees that. The caret blinks, so it would also move the fingerprint.
_BEZ_PRUHU = """
(() => {
  const styl = new CSSStyleSheet();
  styl.replaceSync('.sg-pruhy, .sg-ukazka-pruh, .toast { display: none !important; }'
    + ' :focus-visible { outline: none !important; } * { caret-color: transparent !important; }');
  document.adoptedStyleSheets = [...document.adoptedStyleSheets, styl];
})()
"""


def _vyfot_obrazovku(dt: _DevTools, url: str, snimek: dict, rozmer: tuple,
                     videt: float | None = None) -> tuple[bytes, bytes]:
    """One app screen as the customer sees it: fresh load (the previous
    screen's clicks must not leak in), the screen shown, its clicks done.

    Returns the picture and what the fingerprint takes for it: the same
    screen with its dates reduced to their shape (_BEZ_DATA), and only the
    part the store picture shows (`videt`, from _DOPLN; None = all of it).
    What the frame cuts off is on no picture: GateLog's random label code
    below the tablet's edge gave every release a new fingerprint and a new
    review by Google (27. 12. 2026)."""
    sirka, vyska, meritko = rozmer
    dt.volej("Emulation.setDeviceMetricsOverride", width=sirka, height=vyska,
             deviceScaleFactor=meritko, mobile=sirka < TELEFON_DO)
    _nacti_aplikaci(dt, url)
    _ustal(dt)
    if snimek.get("obrazovka"):
        dt.js(_UKAZ % json.dumps(snimek["obrazovka"]))
        time.sleep(0.4)
        _ustal(dt)
    for selektor in snimek.get("kliky") or []:
        dt.js("(() => { const e = document.querySelector(%s); if (e) e.click(); return !!e; })()"
              % json.dumps(selektor))
        time.sleep(0.6)
        _ustal(dt)
    if snimek.get("kliky"):
        # A click often ends in a confirmation toast ("Kusovník uložen") —
        # photographed, it covers the very thing the shot is about.
        time.sleep(3.5)
    dt.js("window.scrollTo(0, %d)" % int(snimek.get("posun") or 0))
    time.sleep(0.4)
    obraz = base64.b64decode(dt.volej("Page.captureScreenshot", format="jpeg", quality=92)["data"])
    if dt.js(_BEZ_DATA):
        dt.js("window.scrollTo(0, %d)" % int(snimek.get("posun") or 0))
        time.sleep(0.2)
    elif videt is None:
        return obraz, obraz
    vyrez = {}
    if videt is not None:
        # The clip counts from the top of the page, not of the window.
        vyrez["clip"] = {"x": 0, "y": dt.js("window.scrollY"), "width": sirka,
                         "height": min(vyska, math.ceil(sirka * videt)), "scale": 1}
    return obraz, base64.b64decode(dt.volej("Page.captureScreenshot", format="jpeg", quality=92, **vyrez)["data"])


def _sloz(dt: _DevTools, sablona: tuple, stitek: str, titulek: str,
          obrazek: bytes | None) -> tuple[bytes, float]:
    """The store picture around a screen (None = the frame alone), and how
    much of the screen it shows (_DOPLN). Written over whatever page of the
    app is open: only its origin is needed, so one load serves them all."""
    sirka, vyska, telo = sablona
    dt.volej("Emulation.setDeviceMetricsOverride", width=sirka, height=vyska, deviceScaleFactor=1, mobile=False)
    dt.js("document.open(); document.write(%s); document.close(); true" % json.dumps(_KOMPOZICE % telo))
    src = ("data:image/jpeg;base64," + base64.b64encode(obrazek).decode("ascii")) if obrazek else ""
    videt = dt.js(_DOPLN % (json.dumps(stitek), json.dumps(titulek), json.dumps(src)))
    time.sleep(0.3)
    data = dt.volej("Page.captureScreenshot", format="jpeg", quality=92,
                    clip={"x": 0, "y": 0, "width": sirka, "height": vyska, "scale": 1})["data"]
    return base64.b64decode(data), float(videt)


def obchod(root: Path, vystup: Path) -> list[str]:
    """The store listing's pictures into `vystup`; returns the file names.

    A product with a database runs on its real API with the demo data
    (play/ukazka.json) logged in as the demo account — the same machinery
    as the acceptance tests — so the screenshots show work, not a login
    wall. Every shot has an account of its own with the demo data untouched:
    the shots' clicks really save, and in Pneusklad (27. 12. 2026) the Czech
    round left the tablet and the English pictures an import already done —
    "Save 0 sets" under "Print all the labels in one go". Each shot in
    aplikace.snimky becomes a phone picture with its sentence; the ones
    marked `tablet` also a tablet picture; the feature graphic carries
    aplikace.hlavni_veta. Without aplikace.snimky (a product from before
    the listing), the screens are taken as they are.

    Raises on anything that would upload a broken listing — a browser that
    will not start, demo data that fails — so the release fails loudly.

    otisk.txt is the fingerprint of the pictures as the store would get
    them: the release uploads them only when it differs from the last
    upload's — every listing change of a live app goes to Google review,
    and a release follows every deploy. It is made of what each picture is
    made of: the screen as taken — the part the frame shows, with its dates
    reduced to their shape (_BEZ_DATA) — and the picture without the screen
    (label, sentence, frame, the product's fonts and colour), plus the icon
    and the composition's markup — not of the repo: until 21. 12. 2026 it hashed
    the product's sources, and each template refresh (a script for
    purchases, a stamp of the template's version, a legal notice) re-shot
    all the pictures of both languages with not a pixel different. Not
    the plain pictures either: a screen with a date moves with the
    calendar. Whatever is on a picture is in it, so nothing there can
    change unnoticed — a new browser drawing the same screen a pixel apart
    costs one upload too many, never a skipped one."""
    import contextlib
    import hashlib

    root = Path(root)
    manifest_cesta = root / "data-manifest.json"
    manifest = json.loads(manifest_cesta.read_text(encoding="utf-8")) if manifest_cesta.exists() else {}
    aplikace = manifest.get("aplikace") or {}
    snimky = [s for s in aplikace.get("snimky") or [] if isinstance(s, dict)][:MAX_SNIMKU_OBCHODU]
    nazev = str(aplikace.get("nazev") or manifest.get("produkt") or "")
    vystup.mkdir(parents=True, exist_ok=True)
    # The composition's own markup: where and how big each screen sits in
    # its frame (the frame-only picture below shows the frame, not that).
    otisk = hashlib.sha256(json.dumps([_KOMPOZICE, _DOPLN, _TELEFON, _TABLET, _GRAFIKA]).encode("utf-8"))
    en = aplikace.get("en") if isinstance(aplikace.get("en"), dict) else None
    en_snimky = [s for s in (en or {}).get("snimky") or [] if isinstance(s, dict)]
    exe = najdi_prohlizec()
    if exe is None:
        raise RuntimeError("na stroji není Chrome, Chromium ani Edge")
    profil = Path(tempfile.mkdtemp(prefix="simtegen-prohlizec-"))
    fd, log_jmeno = tempfile.mkstemp(prefix="simtegen-prohlizec-", suffix=".log")
    log = os.fdopen(fd, "wb")
    proces, dt = None, None
    soubory: list[str] = []
    uctu = 0

    def cisty_ucet() -> None:
        """The browser as somebody who just got the demo data: a new account
        (cheap — a new database would start wrangler again) and nothing the
        previous shot left in the browser's storage."""
        nonlocal uctu
        dt.volej("Page.navigate", url="about:blank")
        dt.volej("Storage.clearDataForOrigin", origin=zaklad, storageTypes="all")
        if not s_daty:
            return
        uctu += 1
        klient = uat_kontrola.Klient(zaklad, "ukazka")
        jmeno, _, domena = uat_kontrola.UKAZKOVY_UCET.partition("@")
        chyba = klient.prihlas(f"{jmeno}{uctu if uctu > 1 else ''}@{domena}")
        chyby = [chyba] if chyba else uat_kontrola.spust_ukazku(root, klient)
        if chyby:
            raise RuntimeError("ukázková data: " + "; ".join(chyby))
        jmeno, _, hodnota = klient.cookie.partition("=")
        dt.volej("Network.setCookie", name=jmeno, value=hodnota, url=zaklad + "/", path="/")

    def obrazky(slozka: str, adresa: str, slova: list[dict], nazev: str, veta: str) -> list[tuple]:
        """One language — the phones, the tablets, the feature graphic —
        as (file, composition, label, sentence, the shot to take or the file
        whose screen it shows again)."""
        dvojice = list(zip(snimky, slova))
        return [
            *((f"{slozka}telefon-{i}.jpg", _TELEFON, f"{i:02d} — {w.get('stitek', '')}", str(w.get("titulek") or ""),
               (adresa, s, _TELEFON_SNIMEK)) for i, (s, w) in enumerate(dvojice, 1)),
            *((f"{slozka}tablet-{i}.jpg", _TABLET, str(w.get("stitek") or ""), str(w.get("titulek") or ""),
               (adresa, s, _TABLET_SNIMEK))
              for i, (s, w) in enumerate([d for d in dvojice if d[0].get("tablet")][:MAX_TABLETU], 1)),
            # The graphic shows less of the first screen than its phone
            # picture does, so that shot's part of the fingerprint covers it.
            (f"{slozka}grafika.jpg", _GRAFIKA, nazev, veta, f"{slozka}telefon-1.jpg")]

    def vyfot(seznam: list[tuple], fotky: dict) -> None:
        """The frames first — each says how much of its screen will be seen
        — then the screens, then the pictures: the compositions share one
        load of the app instead of two for every picture, which pays for the
        demo data of every shot (measured 27. 12. 2026)."""
        cisty_ucet()
        _nacti_aplikaci(dt, url)
        ramce = [_sloz(dt, sablona, stitek, titulek, None) for _, sablona, stitek, titulek, _ in seznam]
        for (jmeno, *_, zdroj), (_, videt) in zip(seznam, ramce):
            if isinstance(zdroj, str):
                fotky[jmeno] = fotky[zdroj]
            else:
                cisty_ucet()
                fotky[jmeno] = _vyfot_obrazovku(dt, *zdroj, videt)
        _nacti_aplikaci(dt, url)
        for (jmeno, sablona, stitek, titulek, _), (ramec, _) in zip(seznam, ramce):
            obraz, pro_otisk = fotky[jmeno]
            (vystup / jmeno).parent.mkdir(exist_ok=True)
            (vystup / jmeno).write_bytes(_sloz(dt, sablona, stitek, titulek, obraz)[0])
            # In the fingerprint the screen and what is around it go apart:
            # the screen as taken, and the picture without it (label,
            # sentence, frame, the product's fonts and colour). The browser
            # scales a screen into a small frame a pixel differently from run
            # to run on a busy machine (the feature graphic, 21. 12. 2026), so
            # the finished picture itself would move with nothing changed.
            otisk.update(b"\0" + jmeno.encode("utf-8") + b"\0" + hashlib.sha256(ramec).digest()
                         + hashlib.sha256(pro_otisk).digest())
            soubory.append(jmeno)

    with contextlib.ExitStack() as zasobnik:
        s_daty = (root / "db").exists() and (root / "play" / "ukazka.json").exists()
        if s_daty:
            import uat_kontrola

            npx = najdi_program("npx")
            if npx is None:
                raise RuntimeError("ukázková data potřebují Node.js (npx) — na stroji chybí")
            zaklad = zasobnik.enter_context(uat_kontrola.api_produktu(root, npx))
        else:
            server = _server(root / "web")
            zasobnik.callback(server.server_close)
            zasobnik.callback(server.shutdown)
            zaklad = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            proces, dt = _spust_prohlizec(exe, profil, log)
            dt.volej("Page.enable")
            dt.volej("Emulation.setEmulatedMedia", features=[
                {"name": "prefers-color-scheme", "value": "light"},
                {"name": "prefers-reduced-motion", "value": "reduce"}])
            dt.volej("Page.addScriptToEvaluateOnNewDocument", source=_BEZ_PRUHU)
            dt.volej("Page.addScriptToEvaluateOnNewDocument", source=_POCITEJ_DOTAZY)
            url = zaklad + "/index.html"

            veta = str(aplikace.get("hlavni_veta") or aplikace.get("popis") or nazev)
            if not snimky:
                cisty_ucet()
                dt.volej("Emulation.setDeviceMetricsOverride", width=360, height=640, deviceScaleFactor=3, mobile=True)
                _nacti_aplikaci(dt, url)
                obrazovky = [o for o in (dt.js(_OBRAZOVKY) or [None]) if "nacitani" not in (o or "")]
                fotky = {}
                for poradi, obrazovka in enumerate(obrazovky[:MAX_SNIMKU_OBCHODU], 1):
                    cisty_ucet()
                    foto = _vyfot_obrazovku(dt, url, {"obrazovka": obrazovka}, _TELEFON_SNIMEK)
                    fotky[f"telefon-{poradi}.jpg"] = foto
                    (vystup / f"telefon-{poradi}.jpg").write_bytes(foto[0])
                    otisk.update(f"\0telefon-{poradi}.jpg\0".encode("utf-8") + foto[1])
                    soubory.append(f"telefon-{poradi}.jpg")
                vyfot([("grafika.jpg", _GRAFIKA, nazev, veta, "telefon-1.jpg")], fotky)
            else:
                seznam = obrazky("", url, snimky, nazev, veta)
                # The English listing: the same screens and clicks, the app
                # switched to English (?jazyk=en, as the visual check does), the
                # words from aplikace.en. Only with a word for every shot — a
                # half-English set would be worse than none.
                if en and len(en_snimky) == len(snimky):
                    nazev_en = str(en.get("nazev") or nazev)
                    seznam += obrazky("en-US/", url + "?jazyk=en", en_snimky, nazev_en,
                                      str(en.get("hlavni_veta") or en.get("popis") or nazev_en))
                vyfot(seznam, {})
            ikona = root / "web" / "ikona-512.png"
            if ikona.exists():
                shutil.copy(ikona, vystup / "ikona.png")
                otisk.update(b"\0ikona.png\0" + ikona.read_bytes())
                soubory.append("ikona.png")
            # Last, once every picture is in: a run that failed half-way
            # leaves no fingerprint to be taken for the pictures.
            (vystup / "otisk.txt").write_text(otisk.hexdigest() + "\n", encoding="utf-8")
            soubory.append("otisk.txt")
        finally:
            if dt is not None:
                try:
                    dt.session = None
                    dt.volej("Browser.close")
                except Exception:
                    pass
                dt.ws.zavri()
            if proces is not None:
                try:
                    proces.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proces.kill()
                    proces.wait()
            log.close()
            _smaz_profil(profil)
            for _ in range(10):
                try:
                    os.unlink(log_jmeno)
                    break
                except FileNotFoundError:
                    break
                except OSError:
                    time.sleep(0.3)
    return soubory


def main() -> int:
    args = sys.argv[1:]
    snimky = Path(args[args.index("--snimky") + 1]) if "--snimky" in args else None
    root = Path(args[args.index("--koren") + 1]) if "--koren" in args else None
    if "--obchod" in args:
        soubory = obchod(root or Path(__file__).resolve().parent, Path(args[args.index("--obchod") + 1]))
        print("Podklady pro Google Play:", ", ".join(soubory))
        return 0
    povinne = "--povinne" in args or os.environ.get("GITHUB_ACTIONS") == "true"
    upozorneni: list[str] = []
    problemy, fotky, poznamka = zkontroluj(root, snimky=snimky, povinne=povinne,
                                           prihlasit="--prihlasit" in args, upozorneni=upozorneni)
    if "--json" in args:
        print(json.dumps({"problemy": problemy, "snimky": fotky, "poznamka": poznamka,
                          "upozorneni": upozorneni}, ensure_ascii=False))
    else:
        for p in problemy:
            print(" -", p)
        if upozorneni:
            print("Jednoduchost (jen varování, nic neblokuje):")
            for u in upozorneni:
                print("   ", u)
        print(poznamka or "Vizuální kontrola prošla.")
    return 1 if problemy else 0


if __name__ == "__main__":
    sys.exit(main())
