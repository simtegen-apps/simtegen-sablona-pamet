"""Usage of the Cloudflare account in numbers, for the Provoz workflow.

Asks the GraphQL Analytics API (and the D1 list for database names) and
prints ONE JSON object of integers to stdout; the workflow encrypts it
before it leaves the runner. Nothing else is printed: the log of this
repo's runs is public.

    yesterday (UTC) and the month from the 1st up to yesterday:
      pozadavky   Workers invocations, per script and in total
      pages       Pages Functions invocations, per script (null when the
                  dataset is not available to this token)
      d1          rows read / written per database and in total, and the
                  size of each database yesterday

A failed query writes {"den", "chyba"} instead of numbers: "opravneni"
(the token lacks Account Analytics: Read), "konfigurace" (no token or
account id) or "dotaz" (anything else). Standard library only; run as
`python3 -I`.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

API = "https://api.cloudflare.com/client/v4"
JMENO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
LIMIT = 10000


class Chyba(Exception):
    """A failure with a code that may be published (no response text)."""

    def __init__(self, kod: str) -> None:
        super().__init__(kod)
        self.kod = kod


def _pozadavek(url: str, token: str, telo: dict | None = None) -> dict:
    data = json.dumps(telo).encode("utf-8") if telo is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json",
        "User-Agent": "simtegen-provoz"})
    try:
        with urllib.request.urlopen(req, timeout=60) as odpoved:
            return json.loads(odpoved.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise Chyba("opravneni" if e.code in (401, 403) else "dotaz") from None
    except (urllib.error.URLError, OSError, ValueError):
        raise Chyba("dotaz") from None


def graphql(token: str, dotaz: str, promenne: dict) -> dict:
    vysledek = _pozadavek(API + "/graphql", token, {"query": dotaz, "variables": promenne})
    chyby = vysledek.get("errors") or []
    if chyby:
        text = " ".join(str(c.get("message") or "") for c in chyby if isinstance(c, dict)).lower()
        if any(s in text for s in ("not authorized", "authz", "permission", "unauthorized", "access")):
            raise Chyba("opravneni")
        raise Chyba("dotaz")
    ucty = ((vysledek.get("data") or {}).get("viewer") or {}).get("accounts") or []
    return ucty[0] if ucty else {}


def _cislo(v: object) -> int:
    try:
        n = int(v or 0)
    except (TypeError, ValueError):
        return 0
    return n if n >= 0 else 0


def _jmeno(v: object) -> str:
    s = str(v or "")
    return s if JMENO.match(s) else "_jine"


def pozadavky(token: str, ucet: str, dataset: str, od: str, do: str) -> dict[str, int]:
    """Invocations per script in [od, do) (ISO datetimes)."""
    dotaz = ("query($ucet: string!, $od: Time!, $do: Time!) { viewer { accounts(filter: {accountTag: $ucet}) { "
             f"{dataset}(limit: {LIMIT}, filter: {{datetime_geq: $od, datetime_lt: $do}}) "
             "{ sum { requests } dimensions { scriptName } } } } }")
    out: dict[str, int] = {}
    for r in graphql(token, dotaz, {"ucet": ucet, "od": od, "do": do}).get(dataset) or []:
        jmeno = _jmeno((r.get("dimensions") or {}).get("scriptName"))
        out[jmeno] = out.get(jmeno, 0) + _cislo((r.get("sum") or {}).get("requests"))
    return out


def d1_dotazy(token: str, ucet: str, od: str, do: str) -> dict[str, dict[str, int]]:
    """Rows read / written per database id over [od, do] (dates)."""
    dotaz = ("query($ucet: string!, $od: Date!, $do: Date!) { viewer { accounts(filter: {accountTag: $ucet}) { "
             f"d1AnalyticsAdaptiveGroups(limit: {LIMIT}, filter: {{date_geq: $od, date_leq: $do}}) "
             "{ sum { rowsRead rowsWritten } dimensions { databaseId } } } } }")
    out: dict[str, dict[str, int]] = {}
    for r in graphql(token, dotaz, {"ucet": ucet, "od": od, "do": do}).get("d1AnalyticsAdaptiveGroups") or []:
        db_id = str((r.get("dimensions") or {}).get("databaseId") or "")
        s = r.get("sum") or {}
        x = out.setdefault(db_id, {"cteni": 0, "zapisy": 0})
        x["cteni"] += _cislo(s.get("rowsRead"))
        x["zapisy"] += _cislo(s.get("rowsWritten"))
    return out


def d1_velikosti(token: str, ucet: str, den: str) -> dict[str, int]:
    dotaz = ("query($ucet: string!, $od: Date!, $do: Date!) { viewer { accounts(filter: {accountTag: $ucet}) { "
             f"d1StorageAdaptiveGroups(limit: {LIMIT}, filter: {{date_geq: $od, date_leq: $do}}) "
             "{ max { databaseSizeBytes } dimensions { databaseId } } } } }")
    out: dict[str, int] = {}
    for r in graphql(token, dotaz, {"ucet": ucet, "od": den, "do": den}).get("d1StorageAdaptiveGroups") or []:
        db_id = str((r.get("dimensions") or {}).get("databaseId") or "")
        out[db_id] = max(out.get(db_id, 0), _cislo((r.get("max") or {}).get("databaseSizeBytes")))
    return out


def d1_jmena(token: str, ucet: str) -> dict[str, str]:
    """Database id → name (the same token runs wrangler d1, so it reads the list)."""
    out: dict[str, str] = {}
    for strana in range(1, 21):
        v = _pozadavek(f"{API}/accounts/{ucet}/d1/database?per_page=100&page={strana}", token)
        polozky = v.get("result") or []
        for d in polozky:
            if isinstance(d, dict) and d.get("uuid"):
                out[str(d["uuid"])] = _jmeno(d.get("name"))
        if len(polozky) < 100:
            break
    return out


def spocitej(token: str, ucet: str, dnes: date) -> dict:
    vcera = dnes - timedelta(days=1)
    od_mesic = vcera.replace(day=1)
    t = lambda d: datetime(d.year, d.month, d.day, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    out: dict = {"den": dnes.isoformat(), "vcera": vcera.isoformat(), "mesic_od": od_mesic.isoformat(),
                 "mesic_dni": (vcera - od_mesic).days + 1, "chybi": []}
    w_vcera = pozadavky(token, ucet, "workersInvocationsAdaptive", t(vcera), t(dnes))
    w_mesic = pozadavky(token, ucet, "workersInvocationsAdaptive", t(od_mesic), t(dnes))
    out["pozadavky"] = {"vcera": sum(w_vcera.values()), "mesic": sum(w_mesic.values()),
                        "skripty": {j: {"vcera": w_vcera.get(j, 0), "mesic": n} for j, n in w_mesic.items()}}
    # Pages Functions: not documented as a dataset; when the API knows it
    # under this name, it is used — otherwise only the Workers numbers.
    try:
        p_vcera = pozadavky(token, ucet, "pagesFunctionsInvocationsAdaptiveGroups", t(vcera), t(dnes))
        p_mesic = pozadavky(token, ucet, "pagesFunctionsInvocationsAdaptiveGroups", t(od_mesic), t(dnes))
        out["pages"] = {"vcera": sum(p_vcera.values()), "mesic": sum(p_mesic.values()),
                        "skripty": {j: {"vcera": p_vcera.get(j, 0), "mesic": n} for j, n in p_mesic.items()}}
    except Chyba:
        out["pages"] = None
        out["chybi"].append("pages")
    d_vcera = d1_dotazy(token, ucet, vcera.isoformat(), vcera.isoformat())
    d_mesic = d1_dotazy(token, ucet, od_mesic.isoformat(), vcera.isoformat())
    try:
        velikosti = d1_velikosti(token, ucet, vcera.isoformat())
    except Chyba:
        velikosti = {}
        out["chybi"].append("d1_velikost")
    try:
        jmena = d1_jmena(token, ucet)
    except Chyba:
        jmena = {}
        out["chybi"].append("d1_jmena")
    databaze: dict[str, dict[str, int]] = {}
    for db_id in set(d_vcera) | set(d_mesic) | set(velikosti):
        jmeno = jmena.get(db_id) or "_nezname"
        x = databaze.setdefault(jmeno, {"cteni_vcera": 0, "zapisy_vcera": 0, "cteni_mesic": 0,
                                        "zapisy_mesic": 0, "velikost_b": 0})
        x["cteni_vcera"] += d_vcera.get(db_id, {}).get("cteni", 0)
        x["zapisy_vcera"] += d_vcera.get(db_id, {}).get("zapisy", 0)
        x["cteni_mesic"] += d_mesic.get(db_id, {}).get("cteni", 0)
        x["zapisy_mesic"] += d_mesic.get(db_id, {}).get("zapisy", 0)
        x["velikost_b"] += velikosti.get(db_id, 0)
    out["d1"] = {"vcera": {"cteni": sum(x["cteni"] for x in d_vcera.values()),
                           "zapisy": sum(x["zapisy"] for x in d_vcera.values())},
                 "mesic": {"cteni": sum(x["cteni"] for x in d_mesic.values()),
                           "zapisy": sum(x["zapisy"] for x in d_mesic.values())},
                 "velikost_b": sum(velikosti.values()), "databaze": databaze,
                 # How many databases the account has, from the list itself:
                 # an idle one has no analytics rows, yet it counts against
                 # the plan's cap (free: 10) — the cap that stopped the AI
                 # gateway's deploy on 1. 12. 2026 and would stop the next
                 # product's birth just the same.
                 "pocet": len(jmena) if jmena else len(databaze)}
    return out


def main() -> int:
    dnes = datetime.now(timezone.utc).date()
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "")
    ucet = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
    if not token or not re.fullmatch(r"[0-9a-f]{32}", ucet):
        vysledek: dict = {"den": dnes.isoformat(), "chyba": "konfigurace"}
    else:
        try:
            vysledek = spocitej(token, ucet, dnes)
        except Chyba as e:
            vysledek = {"den": dnes.isoformat(), "chyba": e.kod}
    sys.stdout.write(json.dumps(vysledek, separators=(",", ":")))
    # The log says only whether it worked — never a number.
    print("Provoz: " + ("chyba " + vysledek["chyba"] if "chyba" in vysledek else "cisla spocitana"), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
