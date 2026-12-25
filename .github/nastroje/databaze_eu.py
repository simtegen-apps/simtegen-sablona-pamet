"""Points wrangler at a product's database after its move into the EU.

A database that lived before 21. 12. 2026 has no EU jurisdiction, the
jurisdiction can be set only at creation, and D1 cannot rename. So the moved
database is <repo>-db-eu beside the old <repo>-db (SimteGen's
ops/presun_d1.py), and every tool here keeps saying <repo>-db: this step
writes a wrangler.toml in which that name means the moved one. wrangler looks
a name up in the configuration first, on the account only after that.

The moved database counts only with its marker, a row in d1_migrations
written after the copy was compared with the original. A copy without it
means a move is under way (or was cut off) right now; a product that
DB_EU_PRODUKTY lists as moved but has no copy lost its live database. Falling
back to the old one would write a payment where nobody looks any more, so the
name of such a product points nowhere: every query for it fails, and the
other products are served as on any other day.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HOTOVO, VRACENO = "presun-do-eu-hotovo-", "presun-do-eu-vraceno-"
# No database has it; Cloudflare answers "not found".
NIKAM = "00000000-0000-4000-8000-000000000000"


def wrangler(*args: str) -> list:
    # From an empty folder: the checkout must not bring its own configuration.
    with tempfile.TemporaryDirectory() as prazdna:
        run = subprocess.run(["wrangler", *args], capture_output=True, text=True, encoding="utf-8", cwd=prazdna)
    if run.returncode != 0:
        raise SystemExit(f"wrangler {' '.join(args[:2])} selhal, databáze v EU nejdou ověřit.")
    return json.loads(run.stdout)


def kam(kopie: list[dict]) -> str | None:
    """The uuid the old name means; None = the old database itself."""
    if len(kopie) != 1:
        return NIKAM
    jmeno, uuid = kopie[0]["name"], str(kopie[0].get("uuid", ""))
    if not re.fullmatch(r"[0-9a-f-]{36}", uuid) or kopie[0].get("jurisdiction") != "eu":
        return NIKAM
    try:
        radky = wrangler("d1", "execute", jmeno, "--remote", "--json", "--command",
                         "SELECT name FROM d1_migrations WHERE name LIKE 'presun-do-eu-%'")[0]["results"]
    except SystemExit:  # e.g. an empty copy: it has no d1_migrations yet
        return NIKAM
    znacky = [str(r["name"]) for r in radky]
    if len(znacky) != 1:
        return NIKAM
    return uuid if znacky[0].startswith(HOTOVO) else None if znacky[0].startswith(VRACENO) else NIKAM


def main() -> int:
    kopie: dict[str, list[dict]] = {}
    for d in wrangler("d1", "list", "--json"):
        if str(d.get("name", "")).endswith("-db-eu"):
            kopie.setdefault(d["name"][: -len("-eu")], []).append(d)
    # An owner's variable, not a database: it survives the copy's deletion.
    for repo in os.environ.get("DB_EU_PRODUKTY", "").split():
        kopie.setdefault(f"{repo}-db", [])
    toml = ['name = "nastroje"', 'compatibility_date = "2025-06-01"']
    for n, stare in enumerate(sorted(kopie)):
        # Repositories have no other characters, so no tool can ask for such a name.
        if not re.fullmatch(r"[A-Za-z0-9._-]+", stare):
            continue
        uuid = kam(kopie[stare])
        if uuid is None:
            continue
        if uuid == NIKAM:
            print(f"::warning::{stare}: přesun do EU není dokončený, nebo nová databáze chybí. Úloha tenhle produkt "
                  "vynechá, ostatní běží dál. Postup: ops/PRESUN_D1_DO_EU.md")
        else:
            print(f"{stare} → {stare}-eu")
        toml += ["[[d1_databases]]", f'binding = "DB{n}"', f'database_name = "{stare}"', f'database_id = "{uuid}"']
    if len(toml) > 2:
        Path("wrangler.toml").write_text("\n".join(toml) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
