"""Bezpečnostní brány CI spouštěné z repa šablony — infrastruktura šablony.

NEUPRAVOVAT V PRODUKTU. Job `kontrola` v deploy.yml produktu stáhne repo
ŠABLONY (main), ověří otisky tohoto souboru a kontrol, které volá, proti
seznamu `# OTISK-KONTROLY` v deploy.yml šablony a teprve pak je spustí proti
checkoutu produktu:

    python3 -I kontroly_ze_sablony.py --koren <checkout produktu>

Why from the template and not from the checkout: the product's own copies
of these checks live on the branch they judge, so a branch could swap them
for one that always passes. The copies here come from the template's main,
and they run only when they match the hashes in the template's deploy.yml —
a workflow file, which only a person can change. `-I` keeps the product's
directory, the working directory and PYTHON* variables out of the import
path: every module below comes from this directory.

What runs: bezpecnostni_kontrola (who may call what, SQL with bound values,
customer data filtered by account…) and, in the memory template,
the runtime boundary of the protected tables being the template's own
(hranice_d1_chybi), kontrola_migraci (destructive migrations only with the
owner's signature),
and that the product's own checker knows the legal stamp its generator
writes. The product's own kontrola_manifestu.py runs after this, as before.

Template files by content, not by name (audit 12. 12. 2026, C-03):
bezpecnostni_kontrola lets some files do what product code may not — a
public endpoint (logging in cannot require being logged in), a write into
who is logged in or what is paid for — and it knows them by path. A path
is anything a branch writes: a login endpoint with an extra handler that
opened a session for any address passed as "the template's". So the
exception holds only when the file's content is a known template version
(otisky_sablony.json next to this runner — the template's own copy,
pinned in deploy.yml like the checks); a file of that name with other
content is checked as the product's own code, and the run says so. A live
product's own earlier version of such a file is known only in that
product's repository ("repa" in the same file): copied into another
product it proves nothing about that one. spolecne.js is the product's by
design and keeps its one privilege by name, but only for reading: a
"${…}" identifier there passes in SELECT and PRAGMA, nowhere else.

The app's web manifest (C-05): Vydani builds the Android shell from the
live manifest, and Bubblewrap pastes start_url and orientation into
build.gradle unescaped, in the job that holds the upload key. Its values
are checked here, before merge, against the same allowlist vydani.py
applies again in that job.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import sys
from pathlib import Path

# -I leaves even the script's own directory off the path (it implies -P):
# the checks are put there by hand, and nothing else is.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import bezpecnostni_kontrola  # noqa: E402

try:
    import kontrola_migraci  # noqa: E402
except ImportError:  # the basic template has no database
    kontrola_migraci = None

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass


ZNAME = Path(__file__).resolve().parent / "otisky_sablony.json"
# The product's shared helpers: the builder is told to put its own there
# (stavitel prompt), so its content is the product's by design. Its one
# privilege — quoted identifiers built from the database's catalogue —
# stays by name, and only for reading (interpolace_mimo_cteni): with the
# identifier from a variable, a write could aim at any table.
_VLASTNI_PRODUKTU = {"spolecne.js"}


def jmena_s_vyjimkou(bk=bezpecnostni_kontrola) -> set[str]:
    """Every path bezpecnostni_kontrola grants something by name."""
    return (set(bk.VEREJNA_API_SABLONY) | set(bk.VEREJNE_ZAPISY) | set(bk.CHRANENE_SMI)
            | set(bk.IDENTIFIKATORY_SMI) | set(bk.HRANICE_SABLONY) | set(bk.SUROVA_D1_SMI)
            | set(bk.SABLONA_VOLA)) - _VLASTNI_PRODUKTU


def pripnute(bk=bezpecnostni_kontrola) -> set[str]:
    """The files that hold the database boundary or act with the real
    binding, and the template's modules those import whole (the mirror that
    encrypts customers' reports, the login brakes): accepted only with the
    current template's content, never an earlier one — a fix in any of them
    must reach every product."""
    return set(bk.HRANICE_SABLONY) | set(bk.SUROVA_D1_SMI) | set(bk.SABLONA_VOLA) | set(bk.MODULY_SABLONY)


# The lock's import, first line of every file under functions/
# (bezpecnostni_kontrola) — added to a product's files by the template
# refresh. Not part of the hash: an earlier template version of a login
# endpoint stays that version with the line in front, and the line itself
# is required by its own rule, so leaving it out of the hash grants nothing.
ZAMEK_RADEK = re.compile(rb'\Aimport "(?:\./|(?:\.\./)+)zamek\.js";\n')


def otisk(cesta: Path) -> str:
    """sha256 of the LF text — a Windows checkout (CRLF) hashes the same —
    without a leading lock import (ZAMEK_RADEK)."""
    data = Path(cesta).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(ZAMEK_RADEK.sub(b"", data, count=1)).hexdigest()


def zname_otisky(cesta: Path = ZNAME, repo: str | None = None) -> dict[str, set[str]]:
    """{path: known template sha256s}, plus what the file lists for `repo`
    alone (owner/name, lowercased like GitHub compares it). Unreadable =
    nothing known, so every such file is judged as the product's (fail
    closed)."""
    out: dict[str, set[str]] = {}
    try:
        data = json.loads(Path(cesta).read_text(encoding="utf-8"))
        zdroje = [data.get("soubory") or {}]
        if repo:
            zdroje.append((data.get("repa") or {}).get(repo.strip().lower()) or {})
        for zdroj in zdroje:
            for k, v in zdroj.items():
                if isinstance(v, list):
                    out.setdefault(str(k), set()).update(str(x) for x in v)
    except (OSError, ValueError, AttributeError):
        return {}
    return out


_GITHUB_URL = re.compile(r"github\.com[:/]+([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?\s*$")


def repo_produktu(koren: Path) -> str:
    """owner/name the product's own entries belong to. In CI only GitHub's
    GITHUB_REPOSITORY, which no branch sets; off CI (SimteGen's pre-check in
    its clone) the origin in .git/config, where a wrong answer can only make
    the check stricter for this one product."""
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if repo or os.environ.get("GITHUB_ACTIONS"):
        return repo.lower()
    try:
        config = (Path(koren) / ".git" / "config").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    sekce = config.split('[remote "origin"]', 1)
    if len(sekce) < 2:
        return ""
    for radek in sekce[1].split("[", 1)[0].splitlines():
        klic, _, hodnota = radek.partition("=")
        if klic.strip() == "url":
            m = _GITHUB_URL.search(hodnota.strip())
            return m.group(1).lower() if m else ""
    return ""


def aktualni_otisky(cesta: Path = ZNAME) -> dict[str, str]:
    """{path: sha256} of the pinned files (pripnute) as the template has them
    now — the section `aktualni` of otisky_sablony.json, written with the
    template. Unreadable = nothing current, so every such file is the
    product's (fail closed)."""
    try:
        data = json.loads(Path(cesta).read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in (data.get("aktualni") or {}).items() if isinstance(v, str)}
    except (OSError, ValueError, AttributeError):
        return {}


def _je_sablony(koren: Path, rel: str, zname: dict[str, set[str]], aktualni: dict[str, str]) -> bool:
    sha = otisk(Path(koren) / rel)
    if rel in pripnute():
        return aktualni.get(rel) == sha
    return sha in zname.get(rel, set())


def cizi_obsah(koren: Path, zname: dict[str, set[str]] | None = None,
               aktualni: dict[str, str] | None = None) -> list[str]:
    """Files with a privileged name whose content no template version has
    (for the pinned ones: not the current version)."""
    zname = zname_otisky(repo=repo_produktu(koren)) if zname is None else zname
    aktualni = aktualni_otisky() if aktualni is None else aktualni
    return [rel for rel in sorted(jmena_s_vyjimkou())
            if (Path(koren) / rel).is_file() and not _je_sablony(koren, rel, zname, aktualni)]


@contextlib.contextmanager
def bez_vyjimek(rels: list[str] | set[str]):
    """bezpecnostni_kontrola with these paths stripped of every exception by
    name, then put back. In place, because its functions read the module's
    sets at call time; a renamed set fails here loudly, never silently."""
    bk = bezpecnostni_kontrola
    rels = set(rels)
    zaloha = (set(bk.VEREJNA_API_SABLONY), set(bk.VEREJNE_ZAPISY), dict(bk.CHRANENE_SMI),
              set(bk.IDENTIFIKATORY_SMI), set(bk.HRANICE_SABLONY), set(bk.SUROVA_D1_SMI),
              set(bk.SABLONA_VOLA))
    try:
        bk.VEREJNA_API_SABLONY.difference_update(rels)
        bk.VEREJNE_ZAPISY.difference_update(rels)
        for rel in rels:
            bk.CHRANENE_SMI.pop(rel, None)
        bk.IDENTIFIKATORY_SMI.difference_update(rels)
        bk.HRANICE_SABLONY.difference_update(rels)
        bk.SUROVA_D1_SMI.difference_update(rels)
        bk.SABLONA_VOLA.difference_update(rels)
        yield
    finally:
        for puvodni, mnozina in zip(zaloha, (bk.VEREJNA_API_SABLONY, bk.VEREJNE_ZAPISY, bk.CHRANENE_SMI,
                                             bk.IDENTIFIKATORY_SMI, bk.HRANICE_SABLONY, bk.SUROVA_D1_SMI,
                                             bk.SABLONA_VOLA)):
            mnozina.clear()
            mnozina.update(puvodni)


_CTENI = {"SELECT", "PRAGMA"}


def interpolace_mimo_cteni(koren: Path, rels: set[str] | None = None) -> list[str]:
    """In the files that keep the identifier privilege by name although
    their content is the product's (spolecne.js): "${…}" as a quoted
    identifier only in a statement that reads. The SQL is assembled by
    bezpecnostni_kontrola's own parser, so a query split over constants
    and pieces is judged whole; one statement only — after a ";" anything
    could follow."""
    bk = bezpecnostni_kontrola
    rels = (set(bk.IDENTIFIKATORY_SMI) & _VLASTNI_PRODUKTU) if rels is None else rels
    koren = Path(koren)
    konstanty = None
    chyby: list[str] = []
    for rel in sorted(rels):
        cesta = koren / rel
        if not cesta.is_file():
            continue
        text = cesta.read_text(encoding="utf-8", errors="replace")
        maska = bk._maska(text)
        for m in re.finditer(r"\.prepare\s*\(", maska):
            arg, _ = bk._argument(text, m.end())
            if '"${' not in arg:
                continue
            if konstanty is None:
                konstanty = bk._konstanty(koren)
            sql, problem = bk._sql_z_argumentu(arg, konstanty, True)
            if problem:
                continue  # bezpecnostni_kontrola reports it itself
            prvni = re.match(r"\s*([A-Za-z]+)", sql)
            jeden = sql.strip().rstrip(";").strip()
            if prvni and prvni.group(1).upper() in _CTENI and ";" not in jeden:
                continue
            chyby.append(f"{rel}:{bk._radek(text, m.start())}: identifikátor z proměnné (\"${{…}}\") smí "
                         "v kódu produktu jen SELECT nebo PRAGMA — zápis do tabulky vybrané za běhu by "
                         "mohl mířit i na účty a předplatné.")
    return chyby


def bezpecnost_podle_obsahu(koren: Path, manifest: dict, preskocit: set[Path] | None = None,
                            zname: dict[str, set[str]] | None = None) -> tuple[list[str], list[str]]:
    """bezpecnostni_kontrola.zkontroluj_vse where only template content keeps
    its exceptions. Also called by kontrola_manifestu.py (SimteGen's own
    pre-check runs it from the template folder, so the builder hears it
    before the PR does)."""
    cizi = cizi_obsah(koren, zname)
    with bez_vyjimek(cizi):
        chyby, upozorneni = bezpecnostni_kontrola.zkontroluj_vse(koren, manifest, preskocit)
    chyby = chyby + interpolace_mimo_cteni(koren)
    return chyby, [f"{rel} se liší od šablony — výjimku podle jména (veřejný endpoint, zápis do chráněné "
                   "tabulky) má jen obsah ze šablony, kontroluje se jako vlastní kód produktu" for rel in cizi] \
        + upozorneni


# The values Bubblewrap pastes into build.gradle without escaping, and the
# ones Vydani turns into URLs (vydani.py keeps the same allowlist — a test
# compares them). What the app generator writes passes: "/", "portrait",
# colours #rrggbb, icons under /.
START_URL = re.compile(r"/[A-Za-z0-9/._~?=&%-]*")
ORIENTACE = {"default", "any", "natural", "landscape", "landscape-primary", "landscape-secondary",
             "portrait", "portrait-primary", "portrait-secondary"}
BARVA = re.compile(r"#[0-9A-Fa-f]{6}|#[0-9A-Fa-f]{3}")
IKONA = re.compile(r"/[A-Za-z0-9/._-]+")


def vady_web_manifestu(manifest: dict) -> list[str]:
    """What in the app's web manifest must not reach the Android build."""
    if not isinstance(manifest, dict):
        return ["není objekt"]
    vady = []
    start = manifest.get("start_url")
    if start is not None and not (isinstance(start, str) and START_URL.fullmatch(start)):
        vady.append("start_url smí být jen cesta na vlastní doméně (/…, písmena, číslice a /._~?=&%-)")
    orientace = manifest.get("orientation")
    if orientace is not None and orientace not in ORIENTACE:
        vady.append(f"orientation musí být jedna z: {', '.join(sorted(ORIENTACE))}")
    for pole in ("theme_color", "background_color"):
        hodnota = manifest.get(pole)
        if hodnota is not None and not (isinstance(hodnota, str) and BARVA.fullmatch(hodnota)):
            vady.append(f"{pole} musí být barva #rrggbb")
    for ikona in manifest.get("icons") or []:
        src = ikona.get("src") if isinstance(ikona, dict) else None
        if not (isinstance(src, str) and IKONA.fullmatch(src)):
            vady.append("ikona (icons[].src) musí být cesta na vlastní doméně (/…)")
            break
    return vady


def kontrola_web_manifestu(koren: Path) -> list[str]:
    cesta = Path(koren) / "web" / "manifest.webmanifest"
    if not cesta.is_file():
        return []
    try:
        manifest = json.loads(cesta.read_text(encoding="utf-8"))
    except ValueError:
        return ["web/manifest.webmanifest není platný JSON"]
    return [f"web/manifest.webmanifest: {v}" for v in vady_web_manifestu(manifest)]


def _generovane(koren: Path, manifest: dict) -> set[Path]:
    """The service worker and offline page the app generator owns — the same
    set as vykresli_aplikaci.generovane_soubory, which the product's
    kontrola_manifestu passes; kept here so this runner imports nothing else."""
    if "aplikace" not in manifest:
        return set()
    return {koren / "web" / "sw.js", koren / "web" / "offline.html"}


def kontrola_razitka_chybi(koren: Path) -> list[str]:
    """The product's own kontrola_manifestu.py checks the legal stamp
    (vydani_nesedi) — and it runs from the branch, unpinned (the review of
    #417, R2). A generator that writes stamps beside a checker that does
    not know them (older, kept or put back by the branch) would let any
    date through: that pair fails here. Both old (a product from before
    the stamps) writes no stamp and passes; a checker that kept the name
    but not the check is beyond this test."""
    generator, kontrola = koren / "vykresli_zasady.py", koren / "kontrola_manifestu.py"
    if not generator.is_file():
        return []
    razitkuje = "pravni_vydani" in generator.read_text(encoding="utf-8", errors="replace")
    kontroluje = kontrola.is_file() and "vydani_nesedi" in kontrola.read_text(encoding="utf-8", errors="replace")
    if razitkuje and not kontroluje:
        return ["kontrola_manifestu.py nekontroluje razítko vydání, které vykresli_zasady.py píše — je "
                "starší než generátor nebo chybí; obnov infrastrukturu šablony"]
    return []


def hranice_d1_chybi(koren: Path, aktualni: dict[str, str] | None = None) -> list[str]:
    """The runtime boundary of the protected tables (zamek.js, d1_hranice.js
    and the root middleware that installs it) is what keeps a product's code
    from writing subscriptions and accounts whatever the text rules miss. In
    a product with a database each file must be there with a template
    current version's content: a branch that dropped or rewrote one — even
    into code every other rule accepts, like a guard that lets everything
    through — fails here, not in production; and so does an earlier version,
    whose holes a later one closed. The same for the template's modules the
    template's code with the real binding imports whole (MODULY_SABLONY):
    the refresh after a build would put them back, but a branch must not get
    a changed one past CI either."""
    aktualni = aktualni_otisky() if aktualni is None else aktualni
    chyby = []
    for rel in sorted(bezpecnostni_kontrola.HRANICE_SABLONY | bezpecnostni_kontrola.MODULY_SABLONY):
        cesta = Path(koren) / rel
        if not cesta.is_file():
            chyby.append(f"{rel} chybí — databázová hranice šablony; obnov infrastrukturu šablony")
        elif otisk(cesta) != aktualni.get(rel):
            chyby.append(f"{rel} se liší od šablony — databázová hranice smí být jen ze šablony; "
                         "obnov infrastrukturu šablony")
    return chyby


def zkontroluj(koren: Path) -> tuple[list[str], list[str]]:
    """(chyby, upozornění) for the product checked out at `koren`."""
    koren = Path(koren).resolve()
    if not koren.is_dir():
        # A wrong path would read nothing and find nothing: never "passed".
        return [f"checkout produktu {koren} neexistuje"], []
    cesta = koren / "data-manifest.json"
    try:
        manifest = json.loads(cesta.read_text(encoding="utf-8")) if cesta.exists() else {}
    except ValueError:
        return ["data-manifest.json není platný JSON"], []
    if not isinstance(manifest, dict):
        return ["data-manifest.json nemá tvar objektu"], []
    chyby, upozorneni = bezpecnost_podle_obsahu(koren, manifest, _generovane(koren, manifest))
    chyby = ([f"bezpečnost: {c}" for c in chyby] + [f"právní texty: {c}" for c in kontrola_razitka_chybi(koren)]
             + [f"aplikace: {c}" for c in kontrola_web_manifestu(koren)])
    upozorneni = [f"bezpečnost: {u}" for u in upozorneni]
    if kontrola_migraci is not None:
        chyby += [f"bezpečnost: {c}" for c in hranice_d1_chybi(koren)]
        m_chyby, m_varovani = kontrola_migraci.zkontroluj(koren, repo_produktu(koren))
        chyby += [f"migrace: {c}" for c in m_chyby]
        upozorneni += [f"migrace: {v}" for v in m_varovani]
    return chyby, upozorneni


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bezpečnostní brány CI ze šablony.")
    parser.add_argument("--koren", required=True, help="checkout produktu")
    args = parser.parse_args(argv)
    chyby, upozorneni = zkontroluj(Path(args.koren))
    for u in upozorneni:
        print("Upozornění:", u)
    for c in chyby:
        print(" -", c)
    print("Kontroly ze šablony prošly." if not chyby else f"Kontroly ze šablony: {len(chyby)} nálezů.")
    return 1 if chyby else 0


if __name__ == "__main__":
    sys.exit(main())
