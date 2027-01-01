"""Akceptační testy proti skutečnému API produktu — infrastruktura šablony.

NEUPRAVOVAT V PRODUKTU: stavitel tenhle soubor při každé stavbě obnoví ze
šablony; volá ho kontrola_manifestu.py, takže běží v CI každého produktu.
Scénáře produktu jsou v uat/scenare.json — ty píše stavitel podle
akceptačních scénářů ze schválené specifikace.

Why the real API and not a mock: the failures that matter here — one
customer seeing another's data, an endpoint answering without a login, a
handler that crashes on the first real request — live in the Functions and
the SQL, not in the page. So the product runs exactly as Cloudflare runs
it: `wrangler pages dev` (workerd) with a local D1 built from the product's
own migrations, login in development mode (the link comes back in the
response), two fresh accounts A and B.

What runs, in order:
1. every non-public endpoint without a login must answer 4xx — never 2xx,
   never a crash;
2. A and B log in, /api/ja knows them;
3. the product's scenarios (uat/scenare.json), step by step;
4. isolation, automatically: every GET that answered A is repeated as B,
   and B must not get back anything A wrote (the strings from A's bodies);
5. B's data export contains nothing of A's;
6. the demo data (play/ukazka.json) builds, step by step, as its own
   account — the store screenshots are taken on exactly that data.

Run alone:  python uat_kontrola.py [--povinne]
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

WRANGLER = "wrangler@3.114.17"
# The lockfile the workflows install the same wrangler from: every package
# below it at one version with its own hash, no install scripts. Pinned here
# because this check also runs on the mini PC over a folder a model wrote —
# a changed lock is refused before npm sees it. Line endings aside (git on
# Windows). A new wrangler = a new lock, this hash and the workflows' one.
WRANGLER_ZAMEK = "1d85c79d1b64c522d125c07ab8d6eea85f7e3eac60e8c308f4154a3725016b5d"
_NASTROJE = Path(__file__).resolve().parent / ".github" / "nastroje"
SCENARE = Path("uat") / "scenare.json"
# bezpecnostni_kontrola's public list, plus /api/ja: it answers a stranger
# 200 {"prihlasen": false} on purpose — that is how the page picks the
# login screen — and carries nothing else.
VEREJNA_API_SABLONY = {"functions/api/prihlaseni.js", "functions/api/overeni.js",
                       "functions/api/odhlaseni.js", "functions/api/navsteva.js",
                       # Script errors, counted (P9): a tally like navsteva —
                       # the login screen breaks too, no session to ask for.
                       "functions/api/chyba-stranky.js",
                       "functions/api/ja.js", "functions/api/nahlasit.js",
                       # The visitor's country for the default currency: two letters, no data.
                       "functions/api/prostredi.js",
                       "functions/api/ukazka.js",
                       # The check account (signed request, see the file);
                       # unsigned it answers 400/403/404 like any refusal.
                       "functions/api/kontrolni-prihlaseni.js",
                       # Where customers come from: wraps /api/* after the
                       # product's own handler, never answers by itself.
                       "functions/api/_middleware.js"}
UCTY = {"A": "uat-a@example.cz", "B": "uat-b@example.cz"}
# The accounts that fill the OLD version with data before a new migration
# runs over it (migrace_na_datech) — other addresses than A and B, so the
# new version's scenarios start on fresh accounts beside the old rows.
STARE_UCTY = {"A": "stary-a@example.cz", "B": "stary-b@example.cz"}
SMAZANI_UCTU = "POST /api/ucet/smazat"
UKAZKA = Path("play") / "ukazka.json"
UKAZKOVY_UCET = "ukazka@example.cz"
_METODY = {"onRequestGet": "GET", "onRequestPost": "POST", "onRequestPut": "PUT",
           "onRequestPatch": "PATCH", "onRequestDelete": "DELETE", "onRequest": "GET"}
# Where the local API thinks every request comes from (request.cf). Left to
# itself, wrangler's miniflare fetches workers.cloudflare.com/cf.json — the
# country of the machine it runs on — or falls back to Austin, US, offline.
# On the mini PC that was CZ, on GitHub's runners US, so the template's
# Czech-only invoice order (_middleware.js, objednavkaMimoCesko) answered an
# approved scenario with 422 in CI only, and build 17 burned three rounds on
# it (16. 11. 2026). One fixed Czech connection makes the check say the same
# wherever it runs — Czechia, because the invoice order is Czech-only and
# the price list then shows Kč, as for the first customers.
CF_LOKALNE = {"country": "CZ", "continent": "EU", "colo": "PRG", "city": "Praha",
              "timezone": "Europe/Prague", "httpProtocol": "HTTP/1.1", "tlsVersion": "TLSv1.3"}


class Prostredi(Exception):
    """The machine cannot run the check (no Node, no network for the first
    download) — not the product's fault. Mandatory only in CI."""


# --- processes: wrangler spawns node and workerd; kill the whole tree ------

def _spust(argv: list[str], cwd: Path, env: dict, log, stdin=subprocess.DEVNULL) -> subprocess.Popen:
    if os.name == "nt":
        return subprocess.Popen(argv, cwd=cwd, env=env, stdin=stdin, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    return subprocess.Popen(argv, cwd=cwd, env=env, stdin=stdin, stdout=log, stderr=subprocess.STDOUT,
                            start_new_session=True)


def _pohrbi(proces: subprocess.Popen) -> None:
    """The tree, while its root still lives: killing only npx left node and
    workerd running and holding the port (seen on the first local trial)."""
    if proces.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proces.pid), "/T", "/F"],
                           capture_output=True, timeout=30)
        else:
            try:
                os.killpg(proces.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    try:
        proces.wait(timeout=10)
    except subprocess.TimeoutExpired:
        if os.name != "nt":
            try:
                os.killpg(proces.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        proces.kill()
        proces.wait()


def _npm_cache() -> Path:
    """Where npm keeps its cache when nothing names another place."""
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "npm-cache"
    return Path.home() / ".npm"


def _balicky(env: dict) -> Path:
    """node_modules with the locked wrangler. Installed once per lock, beside
    npm's cache (npx kept its own there): a check must not download 100 MB
    every time. In a folder of our own, never in the product's — npm reads
    .npmrc from where it runs."""
    zamek = {}
    for jmeno in ("package", "lock"):
        try:
            zamek[jmeno] = (_NASTROJE / f"wrangler.{jmeno}.json").read_bytes().replace(b"\r\n", b"\n")
        except OSError as e:
            raise Prostredi(f"chybí zámek wrangleru: {e}") from e
    if hashlib.sha256(zamek["lock"]).hexdigest() != WRANGLER_ZAMEK:
        raise Prostredi("zámek wrangleru (.github/nastroje/wrangler.lock.json) není ten, který kontrola zná")
    cache = next((v for k, v in env.items() if k.upper() == "NPM_CONFIG_CACHE" and v), None) or _npm_cache()
    cil = Path(cache) / "simtegen-wrangler" / WRANGLER_ZAMEK[:16]
    if (cil / "node_modules").is_dir():
        return cil / "node_modules"
    npm = _soused("vizualni_kontrola").najdi_program("npm")
    if npm is None:
        raise Prostredi("na stroji není npm (Node.js)")
    cil.parent.mkdir(parents=True, exist_ok=True)
    # Beside the target, then renamed: another check running at the same time
    # sees the whole installation or none.
    prac = Path(tempfile.mkdtemp(prefix="instalace-", dir=cil.parent))
    try:
        (prac / "package.json").write_bytes(zamek["package"])
        (prac / "package-lock.json").write_bytes(zamek["lock"])
        kod, vystup = _beh([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"], prac, env, 300)
        if kod != 0:
            raise Prostredi(f"wrangler se nepodařilo stáhnout: {vystup.strip()[-200:]}")
        for _ in range(10):
            try:
                prac.rename(cil)
            except OSError:
                if (cil / "node_modules").is_dir():
                    break  # somebody was faster
                time.sleep(0.5)  # an antivirus still reads the new files
            else:
                break
        else:
            raise Prostredi(f"wrangler nejde uložit do {cil}")
    finally:
        shutil.rmtree(prac, ignore_errors=True)
    return cil / "node_modules"


def prikaz_wrangleru(env: dict, skript: str = "wrangler/bin/wrangler.js") -> list[str]:
    """The start of a command line for the locked wrangler, or for a tool
    installed with it (its path under node_modules)."""
    node = _soused("vizualni_kontrola").najdi_program("node")
    if node is None:
        raise Prostredi("na stroji není Node.js")
    return [node, str(_balicky(env) / skript)]


def _wrangler(args: list[str], cwd: Path, env: dict, limit: int) -> tuple[int, str]:
    return _beh([*prikaz_wrangleru(env), *args], cwd, env, limit)


def _beh(argv: list[str], cwd: Path, env: dict, limit: int) -> tuple[int, str]:
    with tempfile.TemporaryFile() as log:
        proces = _spust(argv, cwd, env, log)
        try:
            proces.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            pass
        finally:
            kod = proces.poll()
            _pohrbi(proces)
        log.seek(0)
        vystup = log.read().decode("utf-8", "replace")
    return (kod if kod is not None else -1), vystup


def _volny_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# --- HTTP without redirects (the login link answers 303 + Set-Cookie) ------

class _BezPresmerovani(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


_OTEVIRAC = urllib.request.build_opener(_BezPresmerovani)


class Klient:
    def __init__(self, zaklad: str, kdo: str):
        self.zaklad, self.kdo, self.cookie = zaklad, kdo, ""
        # Every GET that answered 2xx: after a migration the same account
        # asks again, and what it could read it must still read.
        self.cteni: list[str] = []

    def pozadavek(self, metoda: str, cesta: str, telo=None) -> tuple[int, str, dict]:
        data = None if telo is None else json.dumps(telo, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.zaklad + cesta, data=data, method=metoda)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if self.cookie:
            req.add_header("Cookie", self.cookie)
        try:
            with _OTEVIRAC.open(req, timeout=30) as r:
                if metoda == "GET" and 200 <= r.status < 300:
                    self.cteni.append(cesta)
                return r.status, r.read().decode("utf-8", "replace"), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace"), dict(e.headers or {})

    def prihlas(self, email: str) -> str | None:
        """None when logged in, else what went wrong."""
        kod, text, _ = self.pozadavek("POST", "/api/prihlaseni", {"email": email})
        try:
            odkaz = json.loads(text).get("odkaz")
        except (json.JSONDecodeError, AttributeError):
            odkaz = None
        if kod != 200 or not odkaz:
            return f"/api/prihlaseni vrátil {kod} bez odkazu ve vývojovém režimu: {text[:150]}"
        cesta = odkaz[odkaz.index("/api/"):]
        kod, text, hlavicky = self.pozadavek("GET", cesta)
        if kod == 200 and not hlavicky.get("Set-Cookie"):
            # The link shows a confirmation page; its button's POST logs in
            # (a GET must not: mail scanners open links). A version from
            # before that answers the GET with the session straight away.
            token = cesta.split("token=", 1)[-1].split("&", 1)[0]
            kod, text, hlavicky = self.pozadavek("POST", "/api/overeni", {"token": token})
        m = re.search(r"((?:__Host-)?relace=[^;]+)", hlavicky.get("Set-Cookie", "") or "")
        if not m:
            return f"přihlašovací odkaz vrátil {kod} bez cookie relace"
        self.cookie = m.group(1)
        kod, text, _ = self.pozadavek("GET", "/api/ja")
        if kod != 200 or email not in text:
            return f"/api/ja po přihlášení nevrátil {email} ({kod}: {text[:120]})"
        return None


# --- endpoints from the file tree -------------------------------------------

def _endpointy(root: Path, verejna: set[str]) -> list[tuple[str, str, str]]:
    """(file, method, path) for every non-public handler; [param] → 1."""
    vysledek = []
    api = root / "functions" / "api"
    for soubor in sorted(p for p in api.rglob("*") if p.suffix in (".js", ".mjs")) if api.exists() else []:
        rel = soubor.relative_to(root).as_posix()
        # A middleware at any depth is no route: Pages runs it around the
        # handlers below it (the Play module's functions/api/ucet/_middleware.js,
        # 19. 11. 2026) — probed as "/api/ucet/_middleware" it answered with
        # the page's 200 and read as an endpoint open to anyone.
        if rel in verejna or soubor.stem == "_middleware":
            continue
        casti = list(soubor.relative_to(root / "functions").with_suffix("").parts)
        if casti[-1] == "index":
            casti = casti[:-1]
        cesta = "/" + "/".join("1" if c.startswith("[") else c for c in casti)
        text = soubor.read_text(encoding="utf-8", errors="replace")
        # The two ways a handler is written (bezpecnostni_kontrola._handlery
        # refuses any other).
        for funkce in re.findall(r"export\s+(?:(?:async\s+)?function|const)\s+(onRequest\w*)", text):
            if funkce in _METODY:
                vysledek.append((rel, _METODY[funkce], cesta))
    return vysledek


def _vyber(data, cesta: str):
    for klic in cesta.split("."):
        if isinstance(data, list) and klic.isdigit() and int(klic) < len(data):
            data = data[int(klic)]
        elif isinstance(data, dict) and klic in data:
            data = data[klic]
        else:
            return None
    return data


def _dosad(hodnota, ulozene: dict):
    if isinstance(hodnota, str):
        return re.sub(r"\{(\w+)\}", lambda m: str(ulozene.get(m.group(1), m.group(0))), hodnota)
    if isinstance(hodnota, list):
        return [_dosad(h, ulozene) for h in hodnota]
    if isinstance(hodnota, dict):
        return {k: _dosad(v, ulozene) for k, v in hodnota.items()}
    return hodnota


def _stopy(telo) -> set[str]:
    """Strings A wrote that B must never get back: letters in them (dates
    and numbers repeat across accounts innocently), five characters or more."""
    if isinstance(telo, str):
        return {telo} if len(telo) >= 5 and re.search(r"[^\W\d_]", telo) else set()
    if isinstance(telo, list):
        return set().union(*(_stopy(t) for t in telo)) if telo else set()
    if isinstance(telo, dict):
        return set().union(*(_stopy(t) for t in telo.values())) if telo else set()
    return set()


def _zkontroluj_scenare(root: Path) -> tuple[list[dict], list[str]]:
    soubor = root / SCENARE
    if not soubor.exists():
        return [], [f"{SCENARE.as_posix()} chybí — akceptační scénáře ze specifikace, které CI spouští "
                    "proti skutečnému API (formát v DESIGN.md / README)."]
    try:
        scenare = json.loads(soubor.read_text(encoding="utf-8")).get("scenare")
    except (json.JSONDecodeError, AttributeError) as e:
        return [], [f"{SCENARE.as_posix()} nejde přečíst: {e}"]
    if not isinstance(scenare, list) or not scenare:
        return [], [f"{SCENARE.as_posix()}: pole „scenare“ je prázdné — aspoň jeden scénář na hlavní hodnotu."]
    chyby = []
    for i, s in enumerate(scenare, 1):
        if not isinstance(s, dict) or not s.get("nazev") or not isinstance(s.get("kroky"), list) or not s["kroky"]:
            chyby.append(f"{SCENARE.as_posix()}: scénář {i} potřebuje „nazev“ a neprázdné „kroky“.")
            continue
        for j, k in enumerate(s["kroky"], 1):
            if (not isinstance(k, dict) or k.get("jako") not in ("A", "B", "nikdo")
                    or not re.match(r"^(GET|POST|PUT|PATCH|DELETE) /", str(k.get("pozadavek", "")))
                    or "ocekavam" not in k):
                chyby.append(f"{SCENARE.as_posix()}: „{s['nazev']}“ krok {j}: potřebuje „jako“ (A/B/nikdo), "
                             "„pozadavek“ („GET /api/…“) a „ocekavam“ (kód nebo seznam kódů).")
        # A regression test of a reported bug names its report (SimteGen's
        # support agent, "H" + the incident number): the firm checks it
        # fails on the version before the fix.
        if "oprava" in s and not re.fullmatch(r"H\d+", str(s.get("oprava"))):
            chyby.append(f"{SCENARE.as_posix()}: „{s['nazev']}“: „oprava“ je číslo hlášení ve tvaru „H123“.")
    return scenare, chyby


def _spust_scenare(scenare: list[dict], klienti: dict[str, Klient]) -> list[str]:
    chyby: list[str] = []
    for s in scenare:
        ulozene: dict = {}
        stopy: set[str] = set()
        cteni_a: list[str] = []
        for j, krok in enumerate(s["kroky"], 1):
            metoda, cesta = krok["pozadavek"].split(" ", 1)
            cesta = _dosad(cesta, ulozene)
            telo = _dosad(krok.get("telo"), ulozene)
            klient = klienti[krok["jako"]]
            kod, text, _ = klient.pozadavek(metoda, cesta, telo)
            kde = f"„{s['nazev']}“ krok {j} ({krok['jako']}: {metoda} {cesta})"
            ocekavam = krok["ocekavam"] if isinstance(krok["ocekavam"], list) else [krok["ocekavam"]]
            if kod not in ocekavam:
                chyby.append(f"{kde}: čekal jsem {'/'.join(map(str, ocekavam))}, přišlo {kod}: {text[:160]}")
                break
            for hledane in krok.get("obsahuje") or []:
                if _dosad(hledane, ulozene) not in text:
                    chyby.append(f"{kde}: odpověď neobsahuje „{hledane}“: {text[:160]}")
            for hledane in krok.get("neobsahuje") or []:
                if _dosad(hledane, ulozene) in text:
                    chyby.append(f"{kde}: odpověď obsahuje „{hledane}“, a nemá.")
            if krok.get("uloz"):
                try:
                    data = json.loads(text)
                except json.JSONDecodeError:
                    data = None
                for jmeno, kde_v in krok["uloz"].items():
                    hodnota = _vyber(data, kde_v)
                    if hodnota is None:
                        chyby.append(f"{kde}: v odpovědi chybí „{kde_v}“ pro uložení {{{jmeno}}}: {text[:120]}")
                    ulozene[jmeno] = hodnota
            if krok["jako"] == "A":
                stopy |= _stopy(telo)
                if metoda == "GET" and 200 <= kod < 300:
                    cteni_a.append(cesta)
        # Isolation: everything A could read, B asks for too.
        for cesta in dict.fromkeys(cteni_a):
            kod, text, _ = klienti["B"].pozadavek("GET", cesta)
            uniklo = sorted(st for st in stopy if st in text) if 200 <= kod < 300 else []
            if uniklo:
                chyby.append(f"„{s['nazev']}“: účet B dostal na GET {cesta} data účtu A "
                             f"({', '.join(u[:30] for u in uniklo[:3])}) — chybí filtr uzivatel_id.")
            if kod >= 500:
                chyby.append(f"„{s['nazev']}“: GET {cesta} jako B spadl ({kod}): {text[:120]}")
    return chyby


def zkontroluj(root: Path | None = None, *, povinne: bool = False) -> tuple[list[str], str]:
    """(problems, note). Only products with accounts and a database (db/)
    are tested — a static page's one endpoint (nahlasit.js) has no data to
    leak and is covered by the template's own scenarios."""
    root = Path(root or Path(__file__).resolve().parent)
    if not (root / "db").exists():
        return [], "bez databáze — akceptační testy se nespouštějí"
    scenare, chyby = _zkontroluj_scenare(root)
    if chyby:
        return chyby, ""
    try:
        import vizualni_kontrola
    except ModuleNotFoundError:
        return ["akceptační testy se nepovedlo spustit: chybí vizualni_kontrola.py — je součást šablony "
                "(stavitel ho obnovuje při stavbě)."], ""

    npx = vizualni_kontrola.najdi_program("npx")
    try:
        if npx is None:
            raise Prostredi("na stroji není Node.js (npx)")
        return _zkontroluj_naostro(root, scenare, npx), "API: wrangler pages dev"
    except Prostredi as e:
        if povinne:
            return [f"akceptační testy se nepovedlo spustit: {e}"], ""
        return [], f"akceptační testy přeskočeny: {e}"


# What wrangler (node, npx, workerd) may inherit: what the system needs to
# start a process and find npm's cache — on Windows and on Linux CI alike.
# An allowlist rather than a list of secrets to drop: whatever this check
# runs under (CI with deploy secrets, a workstation) stays with this
# process. Compared upper-cased: Windows names are case-insensitive. (wrangler
# itself adds every key of <cwd>/.env not set yet — so the copy it runs in
# never has one: _KOPIE_SLOZKY.)
_PROSTREDI_POVOLENE = frozenset({
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "OS",
    "TEMP", "TMP", "TMPDIR", "RUNNER_TEMP",
    "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "HOME", "USERNAME", "USER", "LOGNAME",
    "APPDATA", "LOCALAPPDATA", "PROGRAMDATA",
    "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
    "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432",
    "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER",
    "LANG", "LANGUAGE", "TZ", "TERM",
    "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR",
    "NPM_CONFIG_CACHE", "NPM_CONFIG_PREFIX", "NPM_CONFIG_USERCONFIG", "NPM_CONFIG_GLOBALCONFIG",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", "SSL_CERT_DIR",
})


def _pod(cesta: str, slozka: Path | None) -> bool:
    """Whether an absolute path lies in `slozka`. Anything else (".EXE",
    "4") is no path: read against the working directory it would look like
    one, and PATHEXT would go."""
    hodnota = cesta.strip().strip('"')
    if slozka is None or not hodnota or not os.path.isabs(hodnota):
        return False
    try:
        a = os.path.normcase(os.path.abspath(hodnota))
        b = os.path.normcase(os.path.abspath(str(slozka)))
        return os.path.commonpath([a, b]) == b
    except ValueError:  # another drive
        return False


def _prostredi_wrangleru(mimo: Path | None = None, domov: Path | None = None,
                         docasne: Path | None = None) -> dict:
    """The allowlisted environment, plus the switches wrangler is run with.
    Mail keys stay out, so login runs in development mode. `mimo`: a folder
    nothing in the environment may point into (PATH entries are dropped
    one by one, any other variable whole) — the served code reads its
    environment, and the checker's own installation is no business of it.

    `domov`: an empty folder to stand in for the user's home and config
    (audit 12. 12. 2026, B-04). wrangler finds its Cloudflare login there —
    %APPDATA%\\xdg.config\\.wrangler on Windows (XDG_CONFIG_HOME first),
    ~/.wrangler of old — and a local run that finds one proxies remote
    bindings to the owner's account. The owner logs wrangler in on the mini
    PC to deploy the AI gateway and the mail Worker; a check of a model's
    build must never run under that login. npm's cache and settings keep
    their real places, named explicitly, or every run would download
    wrangler again.

    `docasne`: the run's own temporary folder. `pages dev` keeps a
    miniflare-<32 hex> there and deletes it only when it ends by itself; we
    kill it, so every check left one in %TEMP% (21 thousand on the
    developer's PC by 1. 1. 2027)."""
    env = {k: v for k, v in os.environ.items()
           if k.upper() in _PROSTREDI_POVOLENE or k.upper().startswith("LC_")}
    if domov is not None:
        puvodni_domov = Path.home()
        nazvy = {k.upper(): k for k in env}
        if "NPM_CONFIG_CACHE" not in nazvy:
            env["NPM_CONFIG_CACHE"] = str(_npm_cache())
        if "NPM_CONFIG_USERCONFIG" not in nazvy and (puvodni_domov / ".npmrc").is_file():
            env["NPM_CONFIG_USERCONFIG"] = str(puvodni_domov / ".npmrc")
        for k in [k for k in env if k.upper() in ("HOME", "USERPROFILE", "XDG_CONFIG_HOME", "HOMEDRIVE", "HOMEPATH")]:
            del env[k]
    if mimo is not None:
        for k in list(env):
            if k.upper() == "PATH":
                env[k] = os.pathsep.join(c for c in env[k].split(os.pathsep) if not _pod(c, mimo))
            elif any(_pod(c, mimo) for c in env[k].split(os.pathsep)):
                del env[k]
    # After `mimo`, which knows nothing of the run's own folders: the check of
    # a bot PR runs from a folder right in %TEMP%, so `mimo` is %TEMP% itself
    # and would take the stand-in home away again.
    if domov is not None:
        env.update({"HOME": str(domov), "USERPROFILE": str(domov), "XDG_CONFIG_HOME": str(domov / "config")})
    if docasne is not None:
        for k in [k for k in env if k.upper() in ("TEMP", "TMP", "TMPDIR")]:
            del env[k]
        env.update({"TEMP": str(docasne), "TMP": str(docasne), "TMPDIR": str(docasne)})
    env.update({"CI": "true", "WRANGLER_SEND_METRICS": "false", "NO_COLOR": "1",
                # npx, wrangler and what they start: programs from PATH only.
                "NoDefaultCurrentDirectoryInExePath": "1"})
    return env


class ApiNenabehlo(Exception):
    """The product's own fault: migrations fail, the server dies on start."""


# --- what the bundler may reach: files of the product, nothing else -------
#
# wrangler bundles functions/ with esbuild, and esbuild resolves an import
# from wherever its path points — an absolute path, another drive, a file:
# URL, "../" out of the folder — and puts the file into the served code;
# on the mini PC that is a signing key one directory up. Two gates, both
# before `pages dev` ever starts:
#
# 1. kod_mimo_produkt — the static sieve, no Node needed: links, the
#    toml's keys, web/_worker.js, and bezpecnostni_kontrola's import check
#    (comments masked, a backslash in a specifier or in code refused).
# 2. vstupy_bundlu_mimo — the bundler's own answer. A sieve over source
#    text judges what the source looks like, and the bundler may read
#    something else: no pattern decodes JavaScript the way it does. So
#    esbuild — the very binary wrangler pins, fetched the same way — bundles
#    every module under functions/ with a metafile, and any file it loaded
#    from outside the product refuses the run. Whatever spelling, whatever
#    resolution rule, the answer is the list of files actually read.

#
# What wrangler gets is the product's code, never its folder: an allowlist
# (revision of #443). wrangler and Miniflare read more from their working
# directory than any list of things to leave out can keep up with — .env
# (loaded into process.env: MINIFLARE_WORKERD_PATH there picks the program
# started as the runtime), .dev.vars, wrangler.json before wrangler.toml,
# package.json, node_modules, .wrangler/ — and a model can leave any of
# them in the working tree without committing it. The copy holds the three
# folders a Pages project of the template has and the server modules beside
# them in the root (spolecne.js, ochrana.js, …), plus the server's template;
# bezpecnostni_kontrola refuses a bundled file anywhere else, so CI tells
# the builder the same rule (_smi_do_balicku).
_KOPIE_SLOZKY = ("web", "functions", "db")
_KOPIE_SOUBOR = re.compile(r"^[A-Za-z0-9_][\w\-]*\.m?js$")
_KOPIE_VYNECHAT = (".git", "node_modules", ".wrangler", "__pycache__")  # inside the folders above
_MODULY = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx")
# What a bundle may leave to the runtime: the runtime's own modules and the
# asset manifest. Anything else marked external is an import the bundler
# could not place — and wrangler may still place it: its Pages build has an
# `assets:` plugin that copies ANY folder (an absolute path, "../") into the
# served site, and esbuild leaves an unresolvable dynamic import inside
# try/catch as external instead of failing (revision of #443).
# cloudflare:workers excepted: its env hands out every binding outside a
# request, the database without the template's guard (bezpecnostni_kontrola).
_EXTERNI_SMI = re.compile(r"^(?:cloudflare:(?!workers)|node:|__STATIC_CONTENT_MANIFEST$)", re.I)
# wrangler's module rules (DEFAULT_MODULE_RULES: Text **/*.txt, **/*.html,
# Data **/*.bin, CompiledWasm **/*.wasm) resolve an import a second time
# after esbuild: its module collector asks Node's `resolve` package as well
# and reads whatever THAT finds — a folder named k.txt whose package.json
# "browser" field points esbuild (and this gate) at a harmless file inside
# and "main" points Node at any file of the machine (revision of #443,
# round 2). So such an import must name, as written, a plain file of the
# product, and esbuild must have loaded exactly that file: then both
# resolvers stop at the same place, whatever else either would try.
_PRAVIDLA_WRANGLERU = re.compile(r"\.(?:txt|html|bin|wasm)$", re.IGNORECASE)
# wrangler 3.114.17 depends on exactly this esbuild ("esbuild": "0.17.19" in
# its package.json). The gate asks the same version, or the answer is about
# some other resolver; the one installed with the locked
# wrangler runs.
ESBUILD = "0.17.19"
# How wrangler calls esbuild for Pages Functions (bundleWorker,
# COMMON_ESBUILD_OPTIONS, DEFAULT_MODULE_RULES): .js as JSX, the module
# rules' Text/Data/Wasm files read whole, the worker conditions, cloudflare:
# and node: left to the runtime (they name no file of ours). Every other
# difference only makes this gate stricter: what esbuild here cannot build
# is refused, never let through.
_ESBUILD_VOLBY = ("--bundle", "--format=esm", "--platform=browser", "--conditions=workerd,worker,browser",
                  "--loader:.js=jsx", "--loader:.mjs=jsx", "--loader:.cjs=jsx",
                  "--loader:.txt=text", "--loader:.html=text", "--loader:.bin=binary", "--loader:.wasm=binary",
                  "--external:cloudflare:*", "--external:node:*", "--external:__STATIC_CONTENT_MANIFEST",
                  "--log-level=error", "--color=false")
_ESBUILD_CHYBA = re.compile(r"^\S+ \[ERROR\] (?P<zprava>.*)$")
_ESBUILD_MISTO = re.compile(r"^ {2,}(?P<soubor>\S.*?):(?P<radek>\d+):\d+:\s*$")
_overeny_esbuild: set[str] = set()


def _soused(jmeno: str):
    """A sibling module of the template, loaded by its path. Not
    `import`: this module is loaded by path too (stavitel, persony), and
    sys.path may then hold a product folder whose file of that name the
    model wrote — imported, it would run on the mini PC."""
    import importlib.util

    cesta = Path(__file__).resolve().with_name(f"{jmeno}.py")
    spec = importlib.util.spec_from_file_location(f"_uat_{jmeno}", cesta)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


def _do_kopie(jmeno: str, slozka: bool) -> bool:
    """Whether a top-level entry of the product goes into wrangler's copy."""
    if slozka:
        return jmeno in _KOPIE_SLOZKY
    return jmeno == "wrangler.toml.sablona" or _KOPIE_SOUBOR.match(jmeno) is not None


def _odkazy(root: Path, jen_kopie: bool = False) -> list[str]:
    """Symbolic links and other reparse points (Windows junctions) anywhere
    in the product: through one, a file of the product is any file. Not
    descended into. `jen_kopie`: only what goes into wrangler's copy."""
    nalezy: list[str] = []
    zasobnik = [(root, False)]  # (folder, whether it goes into wrangler's copy)
    while zasobnik:
        slozka, v_kopii = zasobnik.pop()
        try:
            polozky = list(os.scandir(slozka))
        except OSError as e:
            nalezy.append(f"{Path(slozka).relative_to(root).as_posix() or '.'}: nejde přečíst ({e.strerror})")
            continue
        for p in polozky:
            if jen_kopie and (p.name in _KOPIE_VYNECHAT
                              or (slozka == root and not _do_kopie(p.name, p.is_dir()))):
                continue
            st = p.stat(follow_symlinks=False)
            reparse = getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
            if p.is_symlink() or reparse:
                nalezy.append(f"{Path(p.path).relative_to(root).as_posix()}: symbolický odkaz — "
                              "soubory produktu musí být skutečné soubory")
            elif p.is_dir(follow_symlinks=False):
                zasobnik.append((Path(p.path), p.name not in _KOPIE_VYNECHAT
                                 and (v_kopii or (slozka == root and _do_kopie(p.name, True)))))
            elif (v_kopii or (slozka == root and _do_kopie(p.name, False))) \
                    and os.stat(p.path, follow_symlinks=False).st_nlink > 1:
                # A hard link is the other file itself, and the copy for
                # wrangler would carry its content (DirEntry.stat leaves
                # st_nlink at 0 on Windows, hence os.stat). Only what is
                # copied: a local git clone hard-links .git/objects.
                nalezy.append(f"{Path(p.path).relative_to(root).as_posix()}: pevný odkaz na jiný soubor — "
                              "soubory produktu musí být skutečné soubory")
    return nalezy


# What wrangler.toml.sablona may say for a local run (audit 12. 12. 2026,
# B-04). An allowlist: the template's own keys and the local bindings it
# uses (D1, vars). A binding wrangler cannot emulate — ai, browser,
# vectorize, services to a deployed Worker, … — it proxies to the account
# it is logged into, so a build could spend on, or read from, the owner's
# Cloudflare account; a key naming files (alias, rules, build, …) feeds the
# bundler. Neither belongs to a Pages project of this template, and the
# deploy workflow writes the production toml itself (deploy.yml).
_TOML_KLICE = {"name", "pages_build_output_dir", "compatibility_date", "compatibility_flags",
               "d1_databases", "vars", "env"}
_TOML_PROSTREDI = {"d1_databases", "vars"}
_TOML_D1 = {"binding", "database_name", "database_id", "preview_database_id", "migrations_dir",
            "migrations_table"}


def _toml_nalezy(root: Path) -> list[str]:
    """wrangler.toml.sablona: only the keys above, every directory inside
    the product. Unreadable = refused (wrangler would read it some way)."""
    import tomllib

    soubor = root / "wrangler.toml.sablona"
    if not soubor.is_file():
        return []
    try:
        data = tomllib.loads(soubor.read_text(encoding="utf-8", errors="replace"))
    except tomllib.TOMLDecodeError as e:
        return [f"wrangler.toml.sablona nejde přečíst jako TOML ({str(e)[:120]})"]
    nalezy: list[str] = []
    proc = " — lokální běh povolí jen nastavení a vazby šablony (D1, vars)"

    def klice(sekce: dict, kde: str, povolene: set[str]) -> None:
        for k in sekce:
            if k not in povolene:
                nalezy.append(f"wrangler.toml.sablona: „{kde}{k}“{proc}")

    def d1(seznam, kde: str) -> None:
        if not isinstance(seznam, list) or not all(isinstance(db, dict) for db in seznam):
            nalezy.append(f"wrangler.toml.sablona: „{kde}d1_databases“ nemá tvar [[d1_databases]]")
            return
        for db in seznam:
            klice(db, f"{kde}d1_databases.", _TOML_D1)
            adresar = db.get("migrations_dir")
            if adresar is not None and (not isinstance(adresar, str)
                                        or not _pod(os.path.join(str(root), adresar), root)):
                nalezy.append(f"wrangler.toml.sablona: {kde}migrations_dir = „{str(adresar)[:80]}“ "
                              "(cesta ven ze složky produktu)")

    def promenne(hodnoty, kde: str) -> None:
        if not isinstance(hodnoty, dict) or not all(isinstance(v, (str, int, float, bool))
                                                    for v in hodnoty.values()):
            nalezy.append(f"wrangler.toml.sablona: „{kde}vars“ smí mít jen jednoduché hodnoty")

    klice(data, "", _TOML_KLICE)
    if data.get("pages_build_output_dir", "web") not in ("web", "./web"):
        nalezy.append("wrangler.toml.sablona: pages_build_output_dir musí být „web“")
    priznaky = data.get("compatibility_flags", [])
    if not isinstance(priznaky, list) or not all(isinstance(p, str) and re.fullmatch(r"[a-z0-9_]+", p)
                                                 for p in priznaky):
        nalezy.append("wrangler.toml.sablona: compatibility_flags musí být seznam jmen")
    d1(data.get("d1_databases", []), "")
    promenne(data.get("vars", {}), "")
    prostredi = data.get("env", {})
    if not isinstance(prostredi, dict) or not all(isinstance(s, dict) for s in prostredi.values()):
        nalezy.append("wrangler.toml.sablona: „env“ nemá tvar [env.<jméno>]")
    else:
        for jmeno, sekce in prostredi.items():
            klice(sekce, f"env.{jmeno}.", _TOML_PROSTREDI)
            d1(sekce.get("d1_databases", []), f"env.{jmeno}.")
            promenne(sekce.get("vars", {}), f"env.{jmeno}.")
    return nalezy


def kod_mimo_produkt(root: Path) -> list[str]:
    """The static gate: everything that would let the served code read a
    file outside the product, as far as reading the files can tell —
    symbolic links, keys of wrangler.toml.sablona beyond the template's,
    an advanced-mode web/_worker.js (wrangler would bundle it instead of
    functions/, past both gates), and every import leaving the folder from
    functions/ and whatever it imports in turn (bezpecnostni_kontrola's
    check: comments masked, escapes refused, computed paths refused).
    [] = clean. Run over exactly the tree wrangler is started in; the
    bundler's own answer follows in api_produktu (vstupy_bundlu_mimo)."""
    root = Path(os.path.abspath(root))
    nalezy = _odkazy(root) + _toml_nalezy(root)
    if (root / "web" / "_worker.js").exists():
        nalezy.append("web/_worker.js: Worker v pokročilém režimu Pages — wrangler by přibalil jeho importy "
                      "místo functions/; produkt ho mít nesmí")
    if (root / "web" / "cdn-cgi").exists():
        # Where wrangler's plugins put what they copy into the site; the
        # check after start (api_produktu) relies on it being absent.
        nalezy.append("web/cdn-cgi: složka vyhrazená Cloudflaru — produkt ji mít nesmí")
    try:
        kontrola = _soused("bezpecnostni_kontrola")
    except OSError:
        # Fail closed, but as a finding: kontrola_manifestu reports the
        # missing file itself, and a crash here would swallow that report.
        nalezy.append("bezpecnostni_kontrola.py chybí vedle uat_kontrola.py — importy nejde zkontrolovat, "
                      "API se nespustí")
    else:
        nalezy += kontrola._zkontroluj_resolver(root) + kontrola._zkontroluj_importy(root)
    return list(dict.fromkeys(nalezy))


def _esbuild(args: list[str], cwd: Path, env: dict, vstup: str, limit: int) -> tuple[int, str]:
    """esbuild of the locked wrangler, `vstup` on stdin; (exit code, output)."""
    prikaz = prikaz_wrangleru(env, "esbuild/bin/esbuild")
    with tempfile.TemporaryFile() as log:
        proces = _spust([*prikaz, *args], cwd, env, log, stdin=subprocess.PIPE)
        try:
            proces.communicate(vstup.encode("utf-8"), timeout=limit)
        except subprocess.TimeoutExpired:
            pass
        finally:
            kod = proces.poll()
            _pohrbi(proces)
        log.seek(0)
        vystup = log.read().decode("utf-8", "replace")
    return (kod if kod is not None else -1), vystup


def _chyby_esbuildu(vystup: str, root: Path) -> list[str]:
    """esbuild's errors, said safely. Its message quotes source lines, and
    when the source is a file outside the product (a JSON key file that
    does not parse, a script beside it) the quote is that file's content —
    which would travel back to the builder as a CI finding and on into a
    public repo. So a message is repeated only when its place lies inside
    the product; otherwise only that something outside was reached."""
    chyby: list[str] = []
    radky = vystup.splitlines()
    for i, radek in enumerate(radky):
        m = _ESBUILD_CHYBA.match(radek)
        if not m:
            continue
        misto = next((_ESBUILD_MISTO.match(r) for r in radky[i + 1:i + 4] if _ESBUILD_MISTO.match(r)), None)
        if misto and (misto.group("soubor") == "<stdin>"
                      or _pod(os.path.join(str(root), misto.group("soubor")), root)):
            chyby.append(f"{misto.group('soubor')}:{misto.group('radek')}: {m.group('zprava')[:200]}")
        elif misto:
            chyby.append("chyba v souboru mimo složku produktu — kód produktu sahá ven")
        else:
            chyby.append("chyba bez místa v kódu produktu")
    return list(dict.fromkeys(chyby)) or [f"esbuild skončil bez zprávy o chybě ({len(vystup)} znaků výstupu)"]


def vstupy_bundlu_mimo(root: Path, npx: str, env: dict) -> list[str]:
    """The bundler's gate: esbuild (the version wrangler pins) bundles every
    module under functions/ of `root`, and every file it loaded must lie
    inside `root`. [] = clean. A build that fails is a finding too — wrangler
    would fail on it as well, and a gate that cannot see the inputs must
    not open. Raises Prostredi when esbuild itself cannot run (the machine):
    then wrangler does not run either."""
    root = Path(os.path.realpath(root))
    funkce = root / "functions"
    moduly = sorted(p for p in funkce.rglob("*") if p.is_file() and p.suffix.lower() in _MODULY) \
        if funkce.is_dir() else []
    if not moduly:
        return []
    if npx not in _overeny_esbuild:
        kod, vystup = _esbuild(["--version"], root, env, "", 300)
        if kod != 0 or vystup.strip().splitlines()[-1:] != [ESBUILD]:
            raise Prostredi(f"esbuild z {WRANGLER} nejde spustit nebo nemá verzi {ESBUILD}: {vystup.strip()[-200:]}")
        _overeny_esbuild.add(npx)
    # One entry importing every module: each is loaded (and recorded in the
    # metafile) whether or not anything uses its exports. The names go in
    # as JSON strings — valid JS whatever the file is called.
    vstup = "".join(f"import {json.dumps('./' + p.relative_to(root).as_posix())};\n" for p in moduly)
    with tempfile.TemporaryDirectory(prefix="simtegen-bundl-") as tmp:
        meta = Path(tmp) / "meta.json"
        kod, vystup = _esbuild([*_ESBUILD_VOLBY, f"--metafile={meta}", f"--outfile={Path(tmp) / 'b.js'}"],
                               root, env, vstup, 180)
        if kod != 0 or not meta.is_file():
            return [f"bundler (esbuild z wrangleru) kód nepřeložil: {c}" for c in _chyby_esbuildu(vystup, root)[:5]]
        try:
            vstupy = json.loads(meta.read_text(encoding="utf-8"))["inputs"]
        except (ValueError, KeyError, TypeError):
            return ["bundler nevydal čitelný seznam vstupů — kód se nespustí"]
    venku: set[str] = set()
    externi: set[str] = set()
    presne: set[str] = set()
    for klic, udaje in vstupy.items():
        # Keys are paths relative to the working directory (the product),
        # "<stdin>" for the entry above. A namespace ("x:…") other than a
        # drive letter is no file this gate can place: refused.
        uvnitr = klic == "<stdin>" or (
            (":" not in klic or re.match(r"^[A-Za-z]:[\\/]", klic) is not None)
            and _pod(os.path.join(str(root), klic), root))
        if not uvnitr:
            venku.add(klic)
        # An import the bundler left unresolved names nothing this gate
        # can check, and wrangler's own resolvers may still place it.
        for imp in (udaje or {}).get("imports", []) if isinstance(udaje, dict) else []:
            if not isinstance(imp, dict):
                continue
            if imp.get("external") and not _EXTERNI_SMI.match(str(imp.get("path", ""))):
                externi.add(klic)
            if not _presny_soubor(root, klic, imp):
                presne.add(klic)
    nalezy = [f"{k}: import, který bundler nenašel v produktu (cesta ven, jmenný prostor nebo neexistující "
              "soubor) — kód produktu smí načítat jen soubory uvnitř repa a moduly cloudflare: a node:"
              for k in sorted(externi - venku)]
    nalezy += [f"{k}: import souboru .txt, .html, .bin nebo .wasm musí vést přímo na soubor toho jména "
               "v produktu (./cesta/soubor.txt) — složku nebo balíček by wrangler dohledal jinak než bundler"
               for k in sorted(presne - venku)]
    if not venku:
        return nalezy
    # Name the product's own files that pull them in, never the outside
    # paths themselves: the finding goes back to the builder, and the
    # layout of the machine is none of its business.
    kdo = sorted({klic for klic, udaje in vstupy.items() if klic not in venku and klic != "<stdin>"
                  for imp in (udaje or {}).get("imports", []) if imp.get("path") in venku})
    return ([f"{k}: bundler by přibalil soubor mimo složku produktu — kód produktu smí načítat jen soubory "
             "uvnitř repa" for k in kdo] or [f"bundler by přibalil {len(venku)} souborů mimo složku produktu"]) + nalezy


def _presny_soubor(root: Path, klic: str, imp: dict) -> bool:
    """False for an import wrangler's module rules would resolve again
    (_PRAVIDLA_WRANGLERU) unless it is a relative path to a plain file
    of the product and esbuild loaded exactly that file."""
    zapsano = str(imp.get("original", imp.get("path", "")))
    cesta = re.split(r"[?#]", zapsano, maxsplit=1)[0]
    if not (_PRAVIDLA_WRANGLERU.search(cesta) or _PRAVIDLA_WRANGLERU.search(str(imp.get("path", "")))):
        return True
    if not cesta.startswith(("./", "../")) or klic == "<stdin>":
        return False
    cil = os.path.normpath(os.path.join(os.path.dirname(klic), cesta))
    nacteno = os.path.normpath(re.split(r"[?#]", str(imp.get("path", "")), maxsplit=1)[0])
    soubor = root / cil
    return (os.path.normcase(cil) == os.path.normcase(nacteno) and _pod(str(soubor), root)
            and soubor.is_file() and not soubor.is_symlink())


@contextlib.contextmanager
def api_produktu(root: Path, npx: str, stav: Path | None = None):
    """The product running as Cloudflare runs it, on a free local port, with
    a fresh local D1 — yields the base URL. Shared by the acceptance tests
    and the store screenshots (vizualni_kontrola --obchod), so the pictures
    show exactly what the tests exercised. Raises Prostredi (the machine)
    or ApiNenabehlo (the product). `stav` keeps the local D1 outside the
    throwaway copy, so a second run (another version) opens the same
    database — wrangler then applies only the migrations it has not yet."""
    sablona = root / "wrangler.toml.sablona"
    if not sablona.exists():
        raise ApiNenabehlo("wrangler.toml.sablona chybí — bez něj nejde API spustit.")
    # Links first, in the product itself: copying follows a linked folder,
    # and what it points to must not even reach the throwaway copy.
    puvod = Path(os.path.abspath(root))
    odkazy = _odkazy(puvod, jen_kopie=True)
    if odkazy:
        raise ApiNenabehlo("kód produktu sahá mimo složku produktu, API se nespustí: " + "; ".join(odkazy[:5]))
    prac = Path(tempfile.mkdtemp(prefix="simtegen-uat-"))
    # Only the product's code (the allowlist above): no dot files, no npm or
    # compiler configuration, no wrangler configuration but the one written
    # below — whatever else lies in the working tree, wrangler never sees it.
    kopie = prac / "p"
    kopie.mkdir()
    for polozka in os.scandir(puvod):
        if not _do_kopie(polozka.name, polozka.is_dir()):
            continue
        if polozka.is_dir():
            shutil.copytree(polozka.path, kopie / polozka.name, symlinks=True,
                            ignore=shutil.ignore_patterns(*_KOPIE_VYNECHAT))
        else:
            shutil.copy2(polozka.path, kopie / polozka.name, follow_symlinks=False)
    (kopie / "wrangler.toml").write_text(
        sablona.read_text(encoding="utf-8").replace("__PROJEKT__", "uat")
        .replace("__DB_ID__", "00000000-0000-4000-8000-000000000001")
        .replace("__DB_NAHLED_ID__", "00000000-0000-4000-8000-000000000002"), encoding="utf-8")
    # Miniflare reads its cached cf object from <cwd>/node_modules/.mf/cf.json
    # while it is under 30 days old; written now, it is used and never fetched.
    mf = kopie / "node_modules" / ".mf"
    mf.mkdir(parents=True, exist_ok=True)
    (mf / "cf.json").write_text(json.dumps(CF_LOKALNE), encoding="utf-8")
    tady = Path(__file__).resolve().parent
    domov = prac / "domov"
    domov.mkdir()
    # One letter: Windows paths end at 260 characters.
    docasne = prac / "t"
    # wrangler looks for a newer version of itself (16 MB from npm) unless an
    # answer under an hour old lies in the temporary folder; ours is new
    # every time, so the answer is put there: the locked version.
    (docasne / "update-check").mkdir(parents=True)
    (docasne / "update-check" / "wrangler-latest.json").write_text(
        json.dumps({"latest": WRANGLER.partition("@")[2], "lastUpdate": int(time.time() * 1000)}), encoding="utf-8")
    env = _prostredi_wrangleru(tady.parent if tady != Path(os.path.abspath(root)).resolve() else None, domov, docasne)
    server = None
    log = None

    def odmitni(nalezy: list[str]) -> None:
        if nalezy:
            raise ApiNenabehlo("kód produktu sahá mimo složku produktu, API se nespustí: " + "; ".join(nalezy[:5])
                               + (f" (a dalších {len(nalezy) - 5})" if len(nalezy) > 5 else ""))
    try:
        # Before wrangler runs at all, over exactly the tree it will serve:
        # first the static sieve, then what the bundler really loads.
        odmitni(kod_mimo_produkt(kopie))
        kod, vystup = _wrangler(["--version"], kopie, env, 300)
        if kod != 0:
            raise Prostredi(f"wrangler se nepodařilo spustit: {vystup.strip()[-200:]}")
        odmitni(vstupy_bundlu_mimo(kopie, npx, env))
        trvale = ["--persist-to", str(stav)] if stav is not None else []
        kod, vystup = _wrangler(["d1", "migrations", "apply", "uat-db", "--local", *trvale], kopie, env, 180)
        if kod != 0:
            raise ApiNenabehlo(f"migrace databáze neprojdou ani lokálně: {vystup.strip()[-400:]}")

        port = _volny_port()
        log = open(prac / "server.log", "wb")
        # One machine, many accounts: on the Linux runner wrangler sends
        # CF-Connecting-IP (on Windows it does not), so the ten sign-ins an
        # hour per address counted here too, and the store pictures — an
        # account for every shot — ended with 429 and no listing (GateLog,
        # 27. 12. 2026). Only this local run; production sets nothing.
        server = _spust([*prikaz_wrangleru(env), "pages", "dev", "web", "--ip", "127.0.0.1",
                         "--port", str(port), "--show-interactive-dev-session=false",
                         "--binding", "VYVOJ=ano", "--binding", "LIMIT_PRIHLASENI_IP=1000", *trvale], kopie, env, log)
        zaklad = f"http://127.0.0.1:{port}"
        konec = time.monotonic() + 90
        while True:
            if server.poll() is not None or time.monotonic() > konec:
                log.flush()
                vystup = (prac / "server.log").read_text(encoding="utf-8", errors="replace")
                raise ApiNenabehlo(f"API produktu nenastartovalo (wrangler pages dev): {vystup.strip()[-400:]}")
            try:
                with urllib.request.urlopen(zaklad + "/", timeout=2):
                    break
            except urllib.error.HTTPError:
                break
            except OSError:
                time.sleep(0.5)
        # The last fuse: wrangler's plugins copy what they serve into
        # web/cdn-cgi, which the product may not have (kod_mimo_produkt).
        # Appearing now, it is something both gates missed being served.
        if (kopie / "web" / "cdn-cgi").exists():
            raise ApiNenabehlo("wrangler při sestavení vložil do webu cizí složku (web/cdn-cgi) — kód produktu "
                               "sahá mimo složku produktu, API se nespustí")
        yield zaklad
    finally:
        if server is not None:
            _pohrbi(server)
        if log is not None:
            log.close()
        # workerd on Windows lets go of the local D1 files seconds after the
        # tree is killed; 5 s left a copy of the product behind per run, and
        # the reviewer now starts this for every build.
        for _ in range(30):
            shutil.rmtree(prac, ignore_errors=True)
            if not prac.exists():
                break
            time.sleep(0.5)


def jen_scenare(root: Path, scenare: list[dict], npx: str) -> dict[str, list[str]]:
    """Run only these scenarios against the product at `root` (accounts A
    and B logged in) — scenario name → what failed ([] = passed). SimteGen
    runs a fix's regression scenarios against the version BEFORE the fix:
    a test that passes there does not catch the bug. Raises Prostredi /
    ApiNenabehlo like api_produktu."""
    with api_produktu(root, npx) as zaklad:
        klienti = {"nikdo": Klient(zaklad, "nikdo")}
        for kdo, email in UCTY.items():
            klienti[kdo] = Klient(zaklad, kdo)
            chyba = klienti[kdo].prihlas(email)
            if chyba:
                raise ApiNenabehlo(f"přihlášení účtu {kdo} nefunguje: {chyba}")
        return {s["nazev"]: _spust_scenare([s], klienti) for s in scenare}


def migrace_na_datech(stara: Path, nova: Path, npx: str) -> tuple[list[str], str]:
    """(problems, note) — the new version's migrations over a database the
    OLD version filled with data, as production will be.

    Every other run starts on an empty database, where a migration that
    breaks on existing rows (a unique index over duplicates, a rebuilt table
    whose NOT NULL column the old rows leave empty, a backfill that trips on
    real values) passes — and fails first in production, at the deploy's
    migration step, or worse, succeeds and leaves the app unable to read
    what customers stored. So:
      1. the old version (`stara`, main) runs, its scenarios and demo data
         fill the database as the old accounts — scenarios that delete the
         account are left out, they would take their rows with them;
      2. the new version (`nova`) starts over THE SAME database: its new
         migrations apply on rows; failing = the build's problem;
      3. the old accounts still logged in ask again for everything they
         could read: never 5xx, never logged out (a migration must not
         sign every customer out), the export still works;
      4. the new version's scenarios run on fresh accounts beside the old
         rows.
    A note (no problems) when the old version cannot even fill anything —
    then this run proves nothing and says so. Raises Prostredi (the machine)."""
    prac = Path(tempfile.mkdtemp(prefix="simtegen-migrace-"))
    stav = prac / "d1"
    try:
        stare_scenare, chyby = _zkontroluj_scenare(stara)
        stare_scenare = [] if chyby else [
            sc for sc in stare_scenare
            if not any(str(k.get("pozadavek", "")).startswith(SMAZANI_UCTU) for k in sc["kroky"])]
        stari: list[Klient] = []
        try:
            with api_produktu(stara, npx, stav=stav) as zaklad:
                klienti = {"nikdo": Klient(zaklad, "nikdo")}
                for kdo, email in STARE_UCTY.items():
                    klienti[kdo] = Klient(zaklad, kdo)
                    if klienti[kdo].prihlas(email):
                        return [], "stará verze nejde přihlásit — migrace na datech neověřena"
                # The old version's own failures are not this build's.
                _spust_scenare(stare_scenare, klienti)
                ucastnici = [klienti["A"], klienti["B"]]
                if (stara / UKAZKA).exists():
                    ukazka = Klient(zaklad, "ukazka")
                    if not ukazka.prihlas(UKAZKOVY_UCET):
                        spust_ukazku(stara, ukazka)
                        ucastnici.append(ukazka)
                stari = [k for k in ucastnici if k.pozadavek("GET", "/api/ja")[0] == 200]
        except ApiNenabehlo as e:
            return [], f"stará verze nenaběhla ({str(e)[:120]}) — migrace na datech neověřena"
        if not any(k.cteni for k in stari):
            return [], "stará verze nic neuložila (žádné scénáře ani ukázka) — migrace na datech neověřena"
        try:
            with api_produktu(nova, npx, stav=stav) as zaklad:
                chyby = []
                for k in stari:
                    k.zaklad = zaklad
                    cteni, k.cteni = list(dict.fromkeys(k.cteni)), []
                    for cesta in cteni + ["/api/ucet/export"]:
                        kod, text, _ = k.pozadavek("GET", cesta)
                        if kod >= 500:
                            chyby.append(f"po migraci spadl GET {cesta} účtu ze staré verze ({kod}): {text[:160]}")
                        elif kod in (401, 403):
                            chyby.append(f"po migraci účet ze staré verze na GET {cesta} vrací {kod} — "
                                         "migrace odhlásila zákazníky nebo jim vzala přístup k jejich datům")
                            break
                klienti = {"nikdo": Klient(zaklad, "nikdo")}
                for kdo, email in UCTY.items():
                    klienti[kdo] = Klient(zaklad, kdo)
                    chyba = klienti[kdo].prihlas(email)
                    if chyba:
                        return chyby + [f"na databázi staré verze nefunguje přihlášení: {chyba}"], ""
                nove_scenare, chyby_sc = _zkontroluj_scenare(nova)
                if not chyby_sc:
                    chyby += [f"s daty staré verze: {c}" for c in _spust_scenare(nove_scenare, klienti)]
                return chyby, ""
        except ApiNenabehlo as e:
            return [f"nová verze nad databází staré verze s daty nenaběhla — migrace neprojde na existujících "
                    f"řádcích (v produkci by spadla při nasazení): {e}"], ""
    finally:
        for _ in range(30):
            shutil.rmtree(prac, ignore_errors=True)
            if not prac.exists():
                break
            time.sleep(0.5)


def spust_ukazku(root: Path, klient: Klient) -> list[str]:
    """play/ukazka.json as the demo account: the data the store screenshots
    show. Every step must succeed (2xx unless it says otherwise) — a demo
    that breaks would photograph an error."""
    soubor = root / UKAZKA
    if not soubor.exists():
        return []
    try:
        kroky = json.loads(soubor.read_text(encoding="utf-8")).get("kroky") or []
    except (json.JSONDecodeError, AttributeError) as e:
        return [f"{UKAZKA.as_posix()} nejde přečíst: {e}"]
    ulozene: dict = {}
    for j, krok in enumerate(kroky, 1):
        metoda, cesta = str(krok.get("pozadavek", "")).split(" ", 1)
        cesta = _dosad(cesta, ulozene)
        kod, text, _ = klient.pozadavek(metoda, cesta, _dosad(krok.get("telo"), ulozene))
        ocekavam = krok.get("ocekavam")
        dobre = (kod in (ocekavam if isinstance(ocekavam, list) else [ocekavam])) if ocekavam else 200 <= kod < 300
        if not dobre:
            return [f"{UKAZKA.as_posix()} krok {j} ({metoda} {cesta}): přišlo {kod}: {text[:160]}"]
        for jmeno, kde_v in (krok.get("uloz") or {}).items():
            try:
                hodnota = _vyber(json.loads(text), kde_v)
            except json.JSONDecodeError:
                hodnota = None
            if hodnota is None:
                return [f"{UKAZKA.as_posix()} krok {j}: v odpovědi chybí „{kde_v}“ pro {{{jmeno}}}: {text[:120]}"]
            ulozene[jmeno] = hodnota
    return []


def _zkontroluj_naostro(root: Path, scenare: list[dict], npx: str) -> list[str]:
    manifest_cesta = root / "data-manifest.json"
    manifest = json.loads(manifest_cesta.read_text(encoding="utf-8")) if manifest_cesta.exists() else {}
    verejna = set(VEREJNA_API_SABLONY) | {
        (p or {}).get("soubor", "").replace("\\", "/") for p in manifest.get("verejna_api") or []
        if isinstance(p, dict)}
    try:
        with api_produktu(root, npx) as zaklad:
            return _proti_api(root, zaklad, scenare, verejna)
    except ApiNenabehlo as e:
        return [str(e)]


def _proti_api(root: Path, zaklad: str, scenare: list[dict], verejna: set[str]) -> list[str]:
    chyby: list[str] = []
    nikdo = Klient(zaklad, "nikdo")
    for soubor, metoda, cesta in _endpointy(root, verejna):
        kod, text, _ = nikdo.pozadavek(metoda, cesta, {} if metoda != "GET" else None)
        if 200 <= kod < 300:
            chyby.append(f"{soubor}: {metoda} {cesta} bez přihlášení vrátil {kod} — data či akce "
                         "dostupné komukoli.")
        elif kod >= 500:
            chyby.append(f"{soubor}: {metoda} {cesta} bez přihlášení spadl ({kod}): {text[:120]}")

    klienti = {"nikdo": nikdo}
    for kdo, email in UCTY.items():
        klienti[kdo] = Klient(zaklad, kdo)
        chyba = klienti[kdo].prihlas(email)
        if chyba:
            return chyby + [f"přihlášení účtu {kdo} nefunguje: {chyba}"]

    chyby += _spust_scenare(scenare, klienti)

    kod, export_b, _ = klienti["B"].pozadavek("GET", "/api/ucet/export")
    if kod == 200 and UCTY["A"] in export_b:
        chyby.append("export dat účtu B obsahuje e-mail účtu A.")

    # The demo data must work on every build, not first in the release run
    # — a broken step would otherwise surface as a store listing of errors.
    if (root / UKAZKA).exists():
        ukazka = Klient(zaklad, "ukazka")
        chyba = ukazka.prihlas(UKAZKOVY_UCET)
        chyby += [f"přihlášení ukázkového účtu nefunguje: {chyba}"] if chyba else spust_ukazku(root, ukazka)
    return chyby


def main() -> int:
    povinne = "--povinne" in sys.argv or os.environ.get("GITHUB_ACTIONS") == "true"
    chyby, poznamka = zkontroluj(povinne=povinne)
    for c in chyby:
        print(" -", c)
    print(poznamka or ("Akceptační testy prošly." if not chyby else f"Akceptační testy: {len(chyby)} nálezů."))
    return 1 if chyby else 0


if __name__ == "__main__":
    sys.exit(main())
