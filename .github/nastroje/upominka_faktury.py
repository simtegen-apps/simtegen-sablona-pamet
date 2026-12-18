"""Upomínka faktury — a polite reminder to a customer whose invoice is past
due. Dispatched by SimteGen (faktura.upominky_zakaznikum), a few days after
the due date and once more later; the owner hears only after both.

Why here: the customer's e-mail lives in the product's database and the
Resend key in the organisation's secrets — SimteGen has neither, the same
reason the Faktura workflow runs here. Text only, no PDF: the invoice went
out already; the reminder repeats what pays it (amount, account, symbol).

Nothing is sent when the order is no longer `fakturovana` — paid in the
meantime (Platba marks it `zaplacena`) or cancelled: a reminder after the
money arrived is the worst mail a firm can send. Nor when the customer
withdrew from it (the `odstoupeni` row, migration 0980 — § 1830a obč.
zák.): asking a consumer to pay for a contract they left reads as refusing
the withdrawal. The order stays `fakturovana` until the owner settles it
(the withdrawal reached them as a report at once), so the row, not the
state, is what stops the reminder.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import email_obal  # noqa: E402
# Free text and personal data come from the event file, masked first —
# never through the step's environment, which the public log shows.
from over_pokyn import vstup  # noqa: E402
from faktura import cz_datum, d1, iban_cz, kc, variabilni_symbol  # noqa: E402


def text_upominky(poradi: int, cislo: str, castka: int, splatnost: str, ucet: str, iban: str, vs: str,
                  nazev: str) -> tuple[str, str]:
    """(subject, body). Formal, short, no threat — the second one only says
    it is the second. Pure."""
    predmet = (f"Připomínka: faktura č. {cislo}" if poradi <= 1
               else f"Druhá připomínka: faktura č. {cislo}")
    text = (
        "Dobrý den,\n\n"
        f"{'' if poradi <= 1 else 'znovu '}připomínáme fakturu č. {cislo} na {kc(Decimal(castka))}, "
        f"která byla splatná {cz_datum(splatnost)}. Platbu jsme zatím nepřijali.\n\n"
        f"Platbu prosím na účet {ucet} (IBAN {iban}), variabilní symbol {vs}. "
        "Fakturu s QR kódem najdete v e-mailu, se kterým přišla.\n\n"
        "Pokud jste už zaplatili, děkujeme a tuto zprávu prosím berte jako bezpředmětnou — "
        "platba se k vašemu účtu přiřadí sama.\n\n"
        + (nazev or "") + "\n"
    )
    return predmet, text


def odstoupeno(d1, db: str, objednavka: int) -> bool:
    """Did the customer withdraw from this order? sqlite_master first: a
    product before migration 0980 has no table, and a query over a missing
    one fails the run. An integer only goes into the text (no binds)."""
    if not d1(db, "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'odstoupeni'"):
        return False
    return bool(d1(db, f"SELECT id FROM odstoupeni WHERE smlouva = 'objednavka:{int(objednavka)}'"))


def posli(api_key: str, odesilatel: str, komu: str, kopie: str | None, predmet: str, text: str,
          html: str | None = None) -> None:
    payload = {"from": odesilatel, "to": [komu], "subject": predmet, "text": text}
    if html:
        payload["html"] = html
        email_obal.s_logem(payload)
    if kopie and kopie.lower() != komu.lower():
        payload["bcc"] = [kopie]
    req = urllib.request.Request(
        "https://api.resend.com/emails", data=json.dumps(payload).encode("utf-8"),
        # Our own User-Agent: Cloudflare in front of Resend refuses urllib's
        # default (403, error code 1010) before the key is even read.
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json",
                 "User-Agent": "simtegen-upominka-faktury"}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        if r.status >= 300:
            raise SystemExit(f"Resend vrátil {r.status}")


def main() -> int:
    env = os.environ
    for key in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "RESEND_API_KEY", "EMAIL_ODESILATEL"):
        if not env.get(key):
            print(f"Chybí {key} (org secret / variable) — upomínku nelze doručit.")
            return 1
    projekt, objednavka, cislo = env["PROJEKT"], int(env["OBJEDNAVKA"]), env["CISLO"]
    castka, poradi = int(env["CASTKA_CZK"]), int(env["PORADI"])
    dodavatel = json.loads(vstup("dodavatel") or "{}")
    rows = d1(f"{projekt}-db", "SELECT o.stav, u.email FROM objednavky o JOIN uzivatele u ON u.id = o.uzivatel_id "
                               f"WHERE o.id = {objednavka}")
    if not rows:
        print(f"Objednávka {objednavka} neexistuje.")
        return 1
    o = rows[0]
    # Public repo, public logs (see platba.py): mask the customer's address
    # before anything could print it.
    if (o.get("email") or "").strip():
        print(f"::add-mask::{o['email'].strip()}", flush=True)
    if o["stav"] != "fakturovana":
        print(f"Objednávka {objednavka} je ve stavu {o['stav']} — upomínka se neposílá.")
        return 0
    if odstoupeno(d1, f"{projekt}-db", objednavka):
        print(f"Od objednávky {objednavka} zákazník odstoupil — upomínka se neposílá; vyřizuje majitel.")
        return 0
    predmet, text = text_upominky(poradi, cislo, castka, env["SPLATNOST"], dodavatel["ucet"],
                                  iban_cz(dodavatel["ucet"]), variabilni_symbol(cislo), dodavatel.get("nazev") or "")
    # The HTML part: the same text in the product's dress (email_obal).
    produkt, barva = email_obal.nacti_znacku(email_obal.vlastnik(env), projekt)
    posli(env["RESEND_API_KEY"], env["EMAIL_ODESILATEL"], o["email"], dodavatel.get("email"), predmet, text,
          email_obal.html_emailu(predmet, text, produkt, barva))
    print(f"Upomínka {poradi} k faktuře {cislo} odeslána.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
