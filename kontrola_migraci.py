"""Migrace, které mažou nebo přepisují data, jen se schválením majitele.

Infrastruktura šablony (NEUPRAVOVAT V PRODUKTU): stavitel ji při každé
stavbě obnoví ze šablony; volá ji kontrola_manifestu.py, takže běží v CI
každého produktu — a v CI PŘED krokem „Migrace databaze“, takže migrace,
kterou nikdo neschválil, se na produkční databázi nikdy nespustí a PR
s ní nejde mergnout (kontrola je povinná podle rulesetu).

Why a signature and not a marker comment: the migration is written by the
builder — a model — and a model can write any comment, any flag, any
file. What it cannot write is a signature by the key on the mini PC.
SimteGen signs (db/migrace/schvalene.json) only migrations that are
already on main (they ran in production long ago) and the ones the owner
approved; the verifying public key (simtegen_podpis.json) is written by
SimteGen after the builder's run, so a key the model planted is gone
before any check sees it.

The verifying key is pinned: in CI the key file must be exactly the key in
the organisation variable SIMTEGEN_PODPIS (the CI step gets it; only an org
admin can change it) — a model that rewrites both the key file and the
signatures in one PR still fails here. Without the variable no approval
counts in CI: a key that came with the repository proves nothing.

Identifiers: a quoted table or column name may hold only letters, digits
and underscores. Other tools put table names into SQL text (the metrics
workflow), so an unusual name is refused here, before it exists.

Ničivé = DROP TABLE / VIEW / TRIGGER / INDEX / COLUMN, ALTER TABLE … RENAME,
DELETE FROM, UPDATE … SET (i main.t, AS alias, INDEXED BY, OR …), REPLACE /
INSERT OR REPLACE, ON CONFLICT … DO UPDATE.

Schválení chce i zápis do chráněných tabulek (CHRANENE_TABULKY — kdo je
přihlášený, kdo je účet, co je zaplacené; INSERT, UPDATE, REPLACE, DELETE,
i upsert a INSERT … SELECT; jméno i 'v apostrofech', které SQLite na místě
jména bere jako identifikátor), CREATE [VIRTUAL] TABLE/VIEW s chráněným
jménem, ALTER TABLE a UNIQUE INDEX na chráněné tabulce a každý CREATE
TRIGGER. Why: the signature used
to guard only against losing data, and a migration that hands every account
a lifetime subscription or a session with a known token loses nothing — it
passed CI unsigned (audit 12. 12. 2026, C-02). A trigger is asked for
whatever table it hangs on: its body runs later, on every future row, and
may write anywhere. CREATE, ADD COLUMN, INSERT into the product's own
tables and indexes need no approval.

The template's own migrations pass these two rules by content: their
sha256 is in otisky_sablony.json next to this file, written by SimteGen
(py ops/otisky_vydani.py), pinned in CI like this file. The few a live
product already ran in production are listed there under its repository
only ("repa"): copied into another product, the same file is that
product's own. A file of the same name with other content is judged. The
destructive rule knows no exception by content — it predates the list, and
what it guards (losing data) is the same in every product.

The signed text names the repository (repo=owner/name, GITHUB_REPOSITORY
in CI): an approval of a file in one product does not pass the same file
in another (C-07). The older text without it counts until PRECHOD_DO, so
branches signed before the update do not stop; the template refresh and
every build re-sign in the new form.

Run alone:  python kontrola_migraci.py
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

MIGRACE = Path("db") / "migrace"
SCHVALENE = MIGRACE / "schvalene.json"
KLIC = Path("simtegen_podpis.json")
# Content of the template's files by path (sha256 of the LF text), next to
# this checker in the template; kontroly_ze_sablony.py reads it too.
ZNAME = "otisky_sablony.json"
# Until 2027-02-01 00:00 UTC a signature without the repository line still
# counts (branches signed before the update); after it, only the new text.
PRECHOD_DO = 1801440000

# The same set as bezpecnostni_kontrola.CHRANENE_TABULKY (a test keeps them
# equal). A copy, not an import: SimteGen loads this file by path
# (migrace.sablona()), where its siblings are not importable.
CHRANENE_TABULKY = {"predplatne", "platby", "relace", "prihlasovaci_odkazy", "uzivatele",
                    "ai_ucty", "ai_kredity", "ai_pouziti", "upominky"}

# A table name as the stripper leaves it: bare, or "quoted" (brackets and
# backticks are normalised to quotes), optionally schema-qualified.
_JMENO = r'(?:"\w*"|\w+)(?:\s*\.\s*(?:"\w*"|\w+))?'
# Readable names for the owner's list. They only describe; what counts as
# destructive is decided by the token scan below, so a syntax variant no
# pattern foresaw is still caught — it is just shown as a raw snippet.
_NICIVE = (
    re.compile(rf"\bDROP\s+(?:TABLE|VIEW|TRIGGER|INDEX)\s+(?:IF\s+EXISTS\s+)?{_JMENO}", re.IGNORECASE),
    re.compile(rf"\bALTER\s+TABLE\s+{_JMENO}\s+(?:DROP|RENAME)\b(?:\s+(?:COLUMN|TO))?(?:\s+{_JMENO})?",
               re.IGNORECASE),
    re.compile(rf"\bDELETE\s+FROM\s+{_JMENO}", re.IGNORECASE),
    re.compile(rf"\bUPDATE\s+(?:OR\s+\w+\s+)?{_JMENO}(?:\s+(?:AS\s+)?(?!SET\b|INDEXED\b|NOT\b)\w+)?"
               r"(?:\s+INDEXED\s+BY\s+\w+|\s+NOT\s+INDEXED)?\s+SET\b", re.IGNORECASE),
    re.compile(rf"\b(?:INSERT\s+OR\s+REPLACE|REPLACE)\s+INTO\s+{_JMENO}", re.IGNORECASE),
    re.compile(r"\bON\s+CONFLICT\b[^;]*?\bDO\s+UPDATE\b", re.IGNORECASE),
)
# Words that change or remove existing rows wherever they stand as a
# statement — UPDATE and DELETE except as a trigger event or a foreign-key
# action (AFTER UPDATE ON, ON DELETE CASCADE), REPLACE except the string
# function replace(…).
_SLOVO = re.compile(r'"\w*"|[A-Za-z_]\w*|\S')
# The same, with a string literal kept as one word: SQLite takes 'name' as
# a table name wherever it expects one (nm ::= STRING), so the protected
# table scans must see it — INSERT INTO 'predplatne' writes the real table.
_SLOVO_S_RETEZCI = re.compile(r'"\w*"|\'\w*\'|[A-Za-z_]\w*|\S')
_UDALOST = {"ON", "AFTER", "BEFORE", "OF"}
_DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")
_E = 65537


def _bez_komentaru(sql: str, retezce: bool = False) -> str:
    """Comments out, string literals emptied, quoted identifiers normalised —
    in ONE left-to-right pass. Two passes cannot be right: stripping
    comments first lets a '--' inside a string swallow the real code after
    it; stripping strings first lets a quote inside a comment swallow the
    code after the comment. Whatever a migration hides must not survive
    as something the checker skips but SQLite runs."""
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        if sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j < 0 else j
            out.append(" ")
        elif sql.startswith("/*", i):
            # SQLite ends an unterminated block comment at the end of input.
            j = sql.find("*/", i + 2)
            i = n if j < 0 else j + 2
            out.append(" ")
        elif sql[i] in "'\"`[":
            konec = "]" if sql[i] == "[" else sql[i]
            j = i + 1
            while j < n:
                if sql[j] == konec:
                    if konec != "]" and sql.startswith(konec * 2, j):
                        j += 2  # doubled quote = the quote itself
                        continue
                    break
                j += 1
            obsah = sql[i + 1:j]
            i = j + 1
            # A string's words are data; an identifier is kept as one
            # neutral word so a column called "drop" stays a name. With
            # `retezce` a string is kept as one neutral word too, in its
            # own quotes: data everywhere but where SQLite reads a name.
            if konec == "'":
                out.append("'" + re.sub(r"\W", "_", obsah) + "'" if retezce else "''")
            else:
                out.append('"' + re.sub(r"\W", "_", obsah) + '"')
        else:
            out.append(sql[i])
            i += 1
    return "".join(out)


def _nicive_slova(text: str):
    """Positions of every token that changes or removes existing data."""
    slova = [(m.start(), m.group(0)) for m in _SLOVO.finditer(text)]
    for k, (pozice, slovo) in enumerate(slova):
        horni = slovo.upper()
        pred = slova[k - 1][1].upper() if k else ""
        dalsi = slova[k + 1][1] if k + 1 < len(slova) else ""
        if horni in ("DROP", "RENAME"):
            yield pozice
        elif horni in ("UPDATE", "DELETE") and pred not in _UDALOST:
            yield pozice
        elif horni == "REPLACE" and dalsi != "(":
            yield pozice


def nicive_prikazy(sql: str) -> list[str]:
    """What in this SQL deletes or rewrites data — the statements, short."""
    text = _bez_komentaru(sql)
    nalezy = [(m.start(), m.end(), " ".join(m.group(0).split())) for p in _NICIVE for m in p.finditer(text)]
    for pozice in _nicive_slova(text):
        if not any(od <= pozice < do for od, do, _ in nalezy):
            konec = text.find(";", pozice)
            usek = " ".join(text[pozice:konec if konec >= 0 else len(text)].split())
            nalezy.append((pozice, pozice + 1, usek[:60] + ("…" if len(usek) > 60 else "")))
    return [n for _, _, n in sorted(nalezy)]


def _jmeno(slova: list[tuple[int, str]], k: int) -> tuple[str, int]:
    """The table name starting at token k (schema.table; bare, "quoted" or
    'in a string', which SQLite accepts as a name there), lowercased without
    quotes — SQLite compares names case-insensitively — and the index after
    it."""
    if k >= len(slova):
        return "", k
    jmeno = slova[k][1]
    if k + 2 < len(slova) and slova[k + 1][1] == ".":
        jmeno, k = slova[k + 2][1], k + 2
    return jmeno.strip("\"'").lower(), k + 1


def _slova_se_jmeny(sql: str) -> list[tuple[int, str]]:
    """Tokens for the protected-table scans: comments out, strings as one
    word each (see _SLOVO_S_RETEZCI)."""
    return [(m.start(), m.group(0)) for m in _SLOVO_S_RETEZCI.finditer(_bez_komentaru(sql, retezce=True))]


def chranene_zapisy(sql: str) -> list[str]:
    """Writes into a protected table, as "INSERT INTO predplatne" and the
    like. Token by token over the text the comment/string pass leaves, so
    case, comments, line breaks, quoting styles, schema prefixes and several
    statements on one line change nothing. UPDATE and DELETE after ON /
    AFTER / BEFORE / OF are a trigger's event or a foreign-key action, not
    a write; REPLACE before "(" is the string function."""
    slova = _slova_se_jmeny(sql)
    nalezy: list[str] = []
    for k, (_, slovo) in enumerate(slova):
        horni = slovo.upper()
        pred = slova[k - 1][1].upper() if k else ""
        dalsi = slova[k + 1][1].upper() if k + 1 < len(slova) else ""
        if horni not in ("INSERT", "REPLACE", "UPDATE", "DELETE"):
            continue
        if horni in ("UPDATE", "DELETE") and pred in _UDALOST:
            continue
        if horni == "REPLACE" and (dalsi == "(" or pred == "OR"):
            continue  # the function, or INSERT/UPDATE OR REPLACE (counted there)
        j = k + 1
        if j < len(slova) and slova[j][1].upper() == "OR":
            j += 2  # INSERT OR IGNORE, UPDATE OR REPLACE …
        if j < len(slova) and slova[j][1].upper() in ("INTO", "FROM"):
            j += 1
        tabulka, _ = _jmeno(slova, j)
        if tabulka in CHRANENE_TABULKY:
            nalezy.append(f"{'INSERT' if horni == 'INSERT' else horni} {tabulka} (chráněná tabulka)")
    return nalezy


def chranene_tabulky(sql: str) -> list[str]:
    """Schema changes on a protected table the template has not made.
    CREATE [TEMP|VIRTUAL] TABLE / VIEW under a protected name: not a write,
    but the same effect where the product does not have that table yet
    (ai_* before the AI module) — created here with rows, the template's
    later CREATE TABLE IF NOT EXISTS keeps it as it is. ALTER TABLE on one:
    a column the template adds later, taken first, stops the template's
    migration (and with it every deploy). A UNIQUE index on one: the
    template's own writes (a second session, a renewed subscription) start
    failing. A plain index only speeds reads and needs nothing."""
    slova = _slova_se_jmeny(sql)
    horni = [s.upper() for _, s in slova]
    nalezy = []

    def za_if_not_exists(j: int) -> int:
        return j + 3 if horni[j:j + 3] == ["IF", "NOT", "EXISTS"] else j

    for k, slovo in enumerate(horni):
        if slovo == "ALTER" and k + 1 < len(slova) and horni[k + 1] == "TABLE":
            tabulka, _ = _jmeno(slova, k + 2)
            if tabulka in CHRANENE_TABULKY:
                nalezy.append(f"ALTER TABLE {tabulka} (chráněná tabulka)")
            continue
        if slovo != "CREATE":
            continue
        j = k + 1
        if j < len(slova) and horni[j] in ("TEMP", "TEMPORARY", "VIRTUAL"):
            j += 1
        if j < len(slova) and horni[j] == "UNIQUE" and j + 1 < len(slova) and horni[j + 1] == "INDEX":
            # CREATE UNIQUE INDEX [IF NOT EXISTS] name ON table
            j = za_if_not_exists(j + 2)
            _, j = _jmeno(slova, j)
            if j < len(slova) and horni[j] == "ON":
                tabulka, _ = _jmeno(slova, j + 1)
                if tabulka in CHRANENE_TABULKY:
                    nalezy.append(f"CREATE UNIQUE INDEX ON {tabulka} (chráněná tabulka)")
            continue
        if j >= len(slova) or horni[j] not in ("TABLE", "VIEW"):
            continue
        druh = horni[j]
        tabulka, _ = _jmeno(slova, za_if_not_exists(j + 1))
        if tabulka in CHRANENE_TABULKY:
            nalezy.append(f"CREATE {druh} {tabulka} (chráněná tabulka)")
    return nalezy


def triggery(sql: str) -> list[str]:
    """Every CREATE [TEMP] TRIGGER, whatever it hangs on."""
    slova = [s for _, s in _slova_se_jmeny(sql)]
    nalezy = []
    for k, slovo in enumerate(slova):
        if slovo.upper() != "CREATE":
            continue
        j = k + 1
        if j < len(slova) and slova[j].upper() in ("TEMP", "TEMPORARY"):
            j += 1
        if j < len(slova) and slova[j].upper() == "TRIGGER":
            jmeno = [s for s in slova[j + 1:j + 7] if s.upper() not in ("IF", "NOT", "EXISTS")][:1]
            nalezy.append("CREATE TRIGGER " + (jmeno[0].strip("\"'") if jmeno else "?"))
    return nalezy


def vyzaduje_podpis(sql: str) -> list[str]:
    """Everything in this SQL that needs the owner's signed approval."""
    return nicive_prikazy(sql) + chranene_zapisy(sql) + chranene_tabulky(sql) + triggery(sql)


def zname_otisky(slozka: Path | None = None, repo: str | None = None) -> dict[str, set[str]]:
    """{path in a product: sha256 of every known template version} from
    otisky_sablony.json next to this file, plus what that file lists for
    `repo` alone (owner/name, compared lowercased like GitHub does).
    Missing or unreadable = nothing is known: every file is then judged as
    the product's own."""
    cesta = Path(slozka or Path(__file__).resolve().parent) / ZNAME
    out: dict[str, set[str]] = {}
    try:
        data = json.loads(cesta.read_text(encoding="utf-8"))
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


def potrebuje_podpis(rel: str, data: bytes, zname: dict[str, set[str]] | None = None) -> list[str]:
    """What in this migration needs an approval. Known content (the
    template's own, or one this product already ran) is spared the
    protected-table and trigger rules, never the destructive one."""
    zname = zname_otisky() if zname is None else zname
    sql = data.decode("utf-8", "replace")
    if hashlib.sha256(data).hexdigest() in zname.get(rel, set()):
        return nicive_prikazy(sql)
    return vyzaduje_podpis(sql)


def obsah(soubor: Path) -> bytes:
    """The migration as signed: line endings normalised, so a checkout on
    Windows (CRLF) and on the CI runner (LF) hash the same."""
    return soubor.read_bytes().replace(b"\r\n", b"\n")


def otisk(soubor: Path) -> str:
    return hashlib.sha256(obsah(soubor)).hexdigest()


def zprava(rel: str, sha: str, repo: str | None = None) -> bytes:
    """The exact bytes SimteGen signs (migrace.py builds the same). repo =
    owner/name of the product, lowercased like GitHub compares it; None
    builds the older text without it (accepted only until PRECHOD_DO)."""
    radky = ["simtegen-migrace"] + ([f"repo={repo.strip().lower()}"] if repo is not None else []) \
        + [f"soubor={rel}", f"sha256={sha}"]
    return "\n".join(radky).encode("utf-8")


def _repo_ci(zaznam: dict) -> str:
    """Which repository the approval must name. In CI GitHub sets
    GITHUB_REPOSITORY and the branch cannot change it; off CI (SimteGen's
    own pre-check, tests) the record's own field stands in — there a
    missing approval only warns."""
    return (os.environ.get("GITHUB_REPOSITORY") or str(zaznam.get("repo") or "")).strip()


def schvaleni_sedi(klic: dict, rel: str, sha: str, zaznam: dict, ted: float | None = None) -> bool:
    """Does this record approve exactly this file in this repository?"""
    if zaznam.get("sha256") != sha:
        return False
    podpis = str(zaznam.get("podpis") or "")
    repo = _repo_ci(zaznam)
    if repo and _podpis_sedi(klic, zprava(rel, sha, repo), podpis):
        return True
    ted = time.time() if ted is None else ted
    return ted < PRECHOD_DO and _podpis_sedi(klic, zprava(rel, sha), podpis)


_PROSTE_JMENO = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def divna_jmena(sql: str) -> list[str]:
    """Quoted identifiers ("…", `…`, […]) that are not plain names. Walks
    the text the way _bez_komentaru does, so a quote inside a comment or a
    string literal is not mistaken for an identifier."""
    nalezy: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        if sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j < 0 else j
        elif sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif sql[i] in "'\"`[":
            konec = "]" if sql[i] == "[" else sql[i]
            j = i + 1
            while j < n:
                if sql[j] == konec:
                    if konec != "]" and sql.startswith(konec * 2, j):
                        j += 2
                        continue
                    break
                j += 1
            if konec != "'" and not _PROSTE_JMENO.fullmatch(sql[i + 1:j]):
                nalezy.append(sql[i:j + 1][:40])
            i = j + 1
        else:
            i += 1
    return nalezy


def _podpis_sedi(klic: dict, data: bytes, podpis_b64: str) -> bool:
    try:
        n, e = int(klic["n"], 16), int(klic["e"])
        sig = base64.b64decode(podpis_b64, validate=True)
    except (KeyError, TypeError, ValueError):
        return False
    k = (n.bit_length() + 7) // 8
    if len(sig) != k:
        return False
    t = _DIGEST_INFO + hashlib.sha256(data).digest()
    ocekavam = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return pow(int.from_bytes(sig, "big"), e, n).to_bytes(k, "big") == ocekavam


def _vada_klice(klic) -> str | None:
    """Why this key file must not verify anything, or None. The file lies in
    the product repo next to the signatures, so on its own it proves only
    that whoever wrote the signatures also wrote the key. The pin is the
    org variable SIMTEGEN_PODPIS, which the bot token cannot change."""
    try:
        n, e = int(klic["n"], 16), int(klic["e"])
    except (KeyError, TypeError, ValueError):
        return f"{KLIC.as_posix()} chybí nebo nemá tvar {{n, e}}"
    if e != _E:
        return f"{KLIC.as_posix()} nemá exponent {_E}"
    pin = (os.environ.get("SIMTEGEN_PODPIS") or "").strip()
    if not pin:
        # SimteGen's own pre-check only warns, so the repository's key may
        # serve there; in CI nothing unpinned counts.
        if os.environ.get("SIMTEGEN_PRED_CI") == "1":
            return None
        return "org proměnná SIMTEGEN_PODPIS v CI chybí — klíč z repozitáře sám nic nedokazuje"
    try:
        p = json.loads(pin)
        pn, pe = int(p["n"], 16), int(p["e"])
    except (KeyError, TypeError, ValueError):
        return "org proměnná SIMTEGEN_PODPIS nemá tvar {\"n\", \"e\"} (py main.py --podpis-klic)"
    if (pn, pe) != (n, e):
        return f"{KLIC.as_posix()} není klíč z org proměnné SIMTEGEN_PODPIS"
    return None


def zkontroluj(root: Path | None = None, repo: str | None = None) -> tuple[list[str], list[str]]:
    """(chyby, varování). On SimteGen's own pre-check (SIMTEGEN_PRED_CI=1) a
    missing approval only warns: the owner has not decided yet, and that is
    not the builder's to fix. In CI it is an error. The known template
    content comes from next to THIS file, never from the product (`root`):
    in CI that is the template's pinned copy, so a branch cannot declare
    its own migration a template one."""
    root = Path(root or Path(__file__).resolve().parent)
    slozka = root / MIGRACE
    if not slozka.exists():
        return [], []
    try:
        klic = json.loads((root / KLIC).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        klic = None
    vada = _vada_klice(klic)
    if vada:
        klic = None
    try:
        schvalene = {z.get("soubor"): z for z in json.loads((root / SCHVALENE).read_text(encoding="utf-8"))
                     .get("schvaleno") or [] if isinstance(z, dict)}
    except (OSError, ValueError, AttributeError):
        schvalene = {}
    jen_varuj = os.environ.get("SIMTEGEN_PRED_CI") == "1"
    # Whose own migrations count as known: GitHub's GITHUB_REPOSITORY in CI
    # (the runner passes the same), the clone's origin in SimteGen's pre-check.
    zname = zname_otisky(repo=repo if repo is not None else os.environ.get("GITHUB_REPOSITORY"))
    chyby: list[str] = []
    varovani: list[str] = []
    for soubor in sorted(slozka.glob("*.sql")):
        data = obsah(soubor)
        sql = data.decode("utf-8", "replace")
        rel = (MIGRACE / soubor.name).as_posix()
        divna = divna_jmena(sql)
        if divna:
            # Not the owner's to approve: no product needs such a name.
            chyby.append(f"{rel}: jméno v uvozovkách smí mít jen písmena, číslice a podtržítko "
                         f"({', '.join(divna[:3])}).")
        prikazy = potrebuje_podpis(rel, data, zname)
        if not prikazy:
            continue
        sha = otisk(soubor)
        zaznam = schvalene.get(rel) or {}
        if klic and schvaleni_sedi(klic, rel, sha, zaznam):
            continue
        zprava_txt = (f"{rel}: migrace maže nebo přepisuje data, zapisuje do chráněné tabulky nebo zakládá "
                      f"trigger ({'; '.join(prikazy[:3])}) a nemá schválení majitele pro tohle repo — "
                      "schvaluje se přes SimteGen (py main.py --schval-migraci N nebo ARGO), "
                      "nikdy úpravou souborů." + (f" ({vada}.)" if vada else ""))
        (varovani if jen_varuj else chyby).append(zprava_txt)
    return chyby, varovani


def main() -> int:
    chyby, varovani = zkontroluj()
    for c in chyby + varovani:
        print(" -", c)
    print("Migrace v pořádku." if not chyby else f"Migrace: {len(chyby)} bez schválení.")
    return 1 if chyby else 0


if __name__ == "__main__":
    sys.exit(main())
