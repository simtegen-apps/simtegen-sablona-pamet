"""Trial and renewal reminders — run once a day by the Upominky workflow in the template repo.

Pages Functions have no scheduler, so the reminders live where the other
scheduled work over the products' databases lives (Metriky): GitHub Actions
in the template repo, org secrets, one pass over every product with a D1
database `<repo>-db`. Nothing to add to a product but the template refresh.

Who gets one: an account the PRODUCT says is in its trial — the end date
comes from `zkusebni_doba`, which the template middleware copies from the
product's own predplatne.js on every /api/ja (the products disagree on the
trial: 14 days, a shop-owned trial with its own date). Never one that paid
(a row in `platby`, Play or invoice alike) or holds a paid period past the
trial end, never a demo account.

Which ones, and why these three:

  pred_3  2–3 calendar days before the end — an invoice paid by bank
          transfer takes a working day or two to arrive and be marked,
          so this is the last moment to pay without a gap
  pred_1  the day before (or the last day, if the run missed it)
  konec   after the end, at most three days late: says what still works
          and how to continue; the last one — nothing follows it

Each at most once per account: the row in `upominky` is claimed first
(INSERT OR IGNORE … RETURNING) and only a claimed row is sent; a failed send
gives the claim back, so tomorrow's run tries again. The bias is at most
once — a customer must never get the same mail twice.

Renewal (obnova, since 25. 10. 2026): a customer who pays by invoice gets
one mail when the paid period ends in 5–7 calendar days — a bank transfer
takes a day or two, so a week ahead is the last calm moment. Once per
period: the kind is obnova_<end>, so the same primary key that guards the
trial reminders guards this one. Never a Google Play subscriber (Play
renews by itself — a row in play_nakupy reaching the end), never a demo
account, never without a payment on record. Sent only when the product's
privacy policy says so (the predplatne entity in data-manifest.json names
the reminder — RENEWAL_MARK); a product built before gets the sentence on
its next build (stavitel._doplnit_manifest), until then it is skipped and
counted as obnova_bez_zasad.

Answers (odpovedi, since 1. 11. 2026 — P11): a customer whose report got
the firm's answer — written into the report row by SimteGen's signed
delivery (functions/api/schranka-odpoved.js; the old Odpoved workflow is gone) —
gets it by e-mail too: the answer lived only in the app, and a customer
who reported a bug once rarely comes back to look. Only final states
(vyrizeno, odlozeno; "we are working on it" is not worth a mail), only
answers from the last three days (a product's first run must not mail its
whole history), once per answer: the kind is odpoved_<report>_<changed>, so
a later answer to the same report is a new mail and a repeated run is
none. Only where the policy says so (the hlaseni entity names the e-mail —
ODPOVED_ZNACKA, added by the next build like the renewal sentence),
otherwise counted as odpoved_bez_zasad. The answer is the firm's own text
to this customer about their own report; the logs carry counts only.

A change of the legal texts (pravni, since 10. 12. 2026 — the review of
SimteGen#417, N3): when the product's DEPLOYED web/pravni-zmena.json
announces a substantive change of the policy, the terms or the DPA whose day
has not come, every account (never a demo one) gets one e-mail: what
changes, from when, links to the new and the previous wording, the right to
terminate before then. The terms promise it "in the app and by e-mail at
least 30 days ahead"; the bar in the app is simtegen.js, the date is the
generator's (vykresli_zasady: the stamp + 38 days, so the mail the morning
after the deploy still leaves 30). A change the generator lets hold at once
(_BEZ_LHUTY: the withdrawal button, the wider right to object — decided
13. 12. 2026) carries "oznamit_do": its mail goes until that day, says the
new wording holds already and offers no termination before a day that has
passed. Reading the deployed file, not the
repo, means no mail before the page that announces the change is live.
Once per account and document version (the kind pravni_<document>_<version>
— a second change of another document a week later is its own notice, the
review of SimteGen#419), one e-mail with everything the account has not had
yet, each document with its own day and the summary of what changes (the
generator's text, from VERZE_DOKUMENTU); at most PRAVNI_DAVKA accounts a run
per product (the rest tomorrow); a mail later than 30 days before the day
still goes (late is better than none) and is counted as pravni_pozde. Sent
regardless of the policy's wording: the notice is what the terms promise.

How the rollout stands goes back to SimteGen (ROZESILKA_SOUBOR, encrypted by
the workflow into the metriky branch — numbers only): per product and
document sent / left / failed, or that the file could not be read. A file
that cannot be read is not "nothing to announce": SimteGen moves the day of
a notice whose e-mails did not all go out by its stamp + 8 days
(manifest_pr.posun_tick).

An account that already had a notice of the same document, still waiting,
gets the next one as an addition to it (doplneni, 29. 12. 2026): the whole
summary comes again, so under the same subject it read like a mail sent
twice by mistake. Its own subject, and a first sentence naming what is new.

Transactional, not marketing (contract performance, GDPR art. 6/1/b): the
end of the customer's own trial, the product's name, the way to pay — no
offers, no other products. The privacy policy says so (manifest entities
zkusebni_doba and upominky). The logs are public (public repo): they carry
counts only, never an address.

Without RESEND_API_KEY / EMAIL_ODESILATEL nothing is claimed or sent and
the run succeeds — the same development mode as the login. NANECISTO=true
only counts who would get what.

Each mail is multipart (24. 11. 2026): the text part as below, and the same
text in the product's dress as HTML (email_obal.py — name, colour square from
the product's web/produkt.css, SimteGen small at the foot).

Stdlib only; the arithmetic is integers; no model anywhere.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

# The workflow runs this file by path; the tests load it by path too.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import email_obal  # noqa: E402

# The wrangler the workflow installed from the pinned lockfile
# (.github/nastroje/wrangler.lock.json, npm ci --ignore-scripts) and put on
# PATH: nothing is fetched from the registry at run time.
WRANGLER = "wrangler"
DEN = 86400
UKAZKOVY_UCET = "@ukazka.invalid"
DRUHY = ("pred_3", "pred_1", "konec")
OBNOVA_DNI = (5, 7)  # calendar days before the paid period ends
# What the product's policy must say before a renewal mail may go out.
OBNOVA_ZNACKA = "před koncem předplaceného období"
# … and before an answer may be e-mailed (stavitel._ODPOVED_ZNACKA, the same words).
ODPOVED_ZNACKA = "o odpovědi vás upozorníme e-mailem"
ODPOVED_STAVY = ("vyrizeno", "odlozeno")
# Accounts per product and run. The stamp leaves 8 morning runs before the
# notice must be complete (SimteGen checks at stamp + 8): 100 a day covers
# 800 accounts; the org variable PRAVNI_DAVKA raises it within the Resend
# plan's daily limit. The pause keeps under Resend's 2 requests a second.
PRAVNI_DAVKA = 100
PRAVNI_PAUZA_S = 0.6
PRAVNI_OZNAMENI_DNI = 30
_PRAVNI_NAZVY = {"cs": {"zasady": "zásady ochrany osobních údajů", "podminky": "obchodní podmínky",
                        "dpa": "smlouva o zpracování osobních údajů"},
                 "en": {"zasady": "privacy policy", "podminky": "terms",
                        "dpa": "data processing agreement"},
                 "pl": {"zasady": "polityka prywatności", "podminky": "regulamin",
                        "dpa": "umowa powierzenia przetwarzania danych"},
                 "de": {"zasady": "Datenschutzerklärung", "podminky": "Allgemeine Geschäftsbedingungen",
                        "dpa": "Vertrag zur Auftragsverarbeitung"}}
# What a row of the terms adds to a notice a customer already had
# (VERZE_DOKUMENTU in vykresli_zasady.py; what changes, in words that follow
# "nově se mění i" / before "is now changing too"). A row that is not here
# sends the plain notice.
_DOPLNENI = {("podminky", "2.12"): {"cs": "článek 1", "en": "article 1", "pl": "artykuł 1", "de": "Artikel 1"}}
# ("the notice about a change of …", "the other changes of …")
_DOPLNENI_CEHO = {"cs": {"podminky": ("obchodních podmínek", "podmínek")},
                  "en": {"podminky": ("the terms", "the terms")},
                  "pl": {"podminky": ("regulaminu", "regulaminu")},
                  "de": {"podminky": ("der Allgemeinen Geschäftsbedingungen", "der Geschäftsbedingungen")}}
_STRANKA = re.compile(r"[a-z][a-z-]*(-\d+(\.\d+)+)?\.html")
_DEN_ISO = re.compile(r"\d{4}-\d{2}-\d{2}")
_VERZE = re.compile(r"\d+(\.\d+)+")
# The same limit as vykresli_zasady._ZMENA_MAX and the bar in simtegen.js
# (the test holds them equal): a summary CI let through is sent whole.
_ZMENA_MAX = 800


# ── Pure helpers (tested without a runner) ────────────────────────────

def _posledni_nedele(rok: int, mesic: int) -> date:
    konec = date(rok, mesic + 1, 1) - timedelta(days=1) if mesic < 12 else date(rok, 12, 31)
    return konec - timedelta(days=(konec.weekday() + 1) % 7)


def den_v_cesku(unix: int) -> date:
    """The calendar day in Prague. EU summer time by its rule (last Sunday
    of March to last Sunday of October, 01:00 UTC) — no tz database needed,
    and "zítra" must mean tomorrow where the customer lives."""
    utc = datetime.fromtimestamp(unix, tz=timezone.utc)
    rok = utc.year
    od = datetime.combine(_posledni_nedele(rok, 3), datetime.min.time(), timezone.utc) + timedelta(hours=1)
    do = datetime.combine(_posledni_nedele(rok, 10), datetime.min.time(), timezone.utc) + timedelta(hours=1)
    posun = 2 if od <= utc < do else 1
    return (utc + timedelta(hours=posun)).date()


def druh_upominky(konec: int, nyni: int) -> str | None:
    """Which reminder is due for a trial ending at `konec`, or None."""
    if konec <= nyni:
        return "konec" if nyni - konec < 3 * DEN else None
    dni = (den_v_cesku(konec) - den_v_cesku(nyni)).days
    if 2 <= dni <= 3:
        return "pred_3"
    if dni <= 1:
        return "pred_1"
    return None


def obnova_vcas(konec: int, nyni: int) -> bool:
    """Is a renewal reminder due for a paid period ending at `konec`?"""
    dni = (den_v_cesku(konec) - den_v_cesku(nyni)).days
    return konec > nyni and OBNOVA_DNI[0] <= dni <= OBNOVA_DNI[1]


def obnova_v_zasadach(manifest: dict) -> bool:
    """The product's policy declares the renewal reminder."""
    return any(isinstance(u, dict) and u.get("entita") == "predplatne" and OBNOVA_ZNACKA in str(u.get("ucel") or "")
               for u in manifest.get("ukladame") or [])


def odpoved_v_zasadach(manifest: dict) -> bool:
    """The product's policy declares the answer e-mail."""
    return any(isinstance(u, dict) and u.get("entita") == "hlaseni" and ODPOVED_ZNACKA in str(u.get("ucel") or "")
               for u in manifest.get("ukladame") or [])


def cz_datum(unix: int) -> str:
    d = den_v_cesku(unix)
    return f"{d.day}. {d.month}. {d.year}"


# The account's language (migration 0950, set by the page — batch B,
# 14. 11. 2026): the mail in the language the customer reads the app in,
# Czech for every account from before.
_MESICE_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def en_datum(unix: int) -> str:
    """British order, like the app in English (web/simtegen.js): 25 Oct 2026."""
    return _den_slovy(den_v_cesku(unix), "en")


def _den_slovy(d: date, jazyk: str) -> str:
    if jazyk == "en":
        return f"{d.day} {_MESICE_EN[d.month - 1]} {d.year}"
    return f"{d.day}.{d.month}.{d.year}" if jazyk in ("pl", "de") else f"{d.day}. {d.month}. {d.year}"


def _datum(unix: int, jazyk: str) -> str:
    return _den_slovy(den_v_cesku(unix), jazyk)


def _dni(n: int, jazyk: str) -> str:
    jeden, dva, vic = _TEXTY[jazyk]["den"]
    return f"{n} " + (jeden if n == 1 else dva if 2 <= n <= 4 else vic)


# ── The words, by language ────────────────────────────────────────────
# One table, so that a language is either whole or not here at all (the test
# holds the keys equal). Czech and English word for word as they always went
# out; Polish and German wait for the languages to be switched on
# (jazyky.json) — until then no account has them (jazyk_uctu).
_TEXTY = {
    "cs": {
        "paticka": ("Tento e-mail posíláme, protože vám v naší službě končí {co} — je to provozní "
                    "zpráva k vašemu účtu, ne reklama."),
        "zkusebni": "zkušební období",
        "obdobi": "předplacené období",
        "obnova_predmet": "{produkt}: předplatné končí {datum}",
        "obnova": ("Dobrý den,\n\npředplacené období služby {produkt} končí {datum} (za {dni}). "
                   "Aby vaše práce pokračovala bez přerušení, objednejte si další období v aplikaci v části Účet:\n"
                   "{odkaz}\n\nPlatba převodem trvá den až dva, proto píšeme s týdenním předstihem. "
                   "Pokud už máte další období objednané, tento e-mail ignorujte."),
        "odpoved_predmet": "{produkt}: odpověď na vaše hlášení",
        "odpoved": ("Dobrý den,\n\nna vaše hlášení v aplikaci {produkt} jsme odpověděli:\n\n{odpoved}\n\n"
                    "Odpověď najdete i v aplikaci u svého hlášení:\n{adresa}\n\n"
                    "Tento e-mail posíláme, protože jste nám z aplikace poslali hlášení — je to provozní zpráva "
                    "k vašemu účtu, ne reklama.\n"),
        "konec_predmet": "{produkt}: zkušební období skončilo",
        "konec": ("Dobrý den,\n\nzkušební období služby {produkt} skončilo {datum}. Vaše data zůstávají "
                  "uložená: přihlásíte se dál, stáhnete si je nebo účet smažete. Pokračovat v práci půjde po "
                  "objednání předplatného v aplikaci v části Účet:\n{odkaz}\n\n{odchod}"
                  "Tohle je naše poslední upozornění ke zkušebnímu období."),
        "odchod": ("Nechcete pokračovat? Po přihlášení nám jedním klepnutím řekněte proč — pomůže nám to "
                   "zlepšit.\n\n"),
        "konci_predmet": "{produkt}: zkušební období končí {kdy}",
        "konci": ("Dobrý den,\n\nzkušební období služby {produkt} končí {kdy} ({datum}). Aby vaše práce "
                  "pokračovala bez přerušení, objednejte si předplatné v aplikaci v části Účet:\n"
                  "{odkaz}\n\nVaše data zůstanou uložená i po skončení zkušebního období."),
        "kdy": ("dnes", "zítra", "za {dni}"),
        "den": ("den", "dny", "dní"),
        "pravni_hned": ("{nazev} — nové znění platí od zveřejnění verze {verze} (vydáno {od}): {shrnuti}\n"
                        "Nové znění:\n{nove}\nPředchozí znění (verze {drive}), které platilo do zveřejnění verze "
                        "{verze}:\n{puvodni}"),
        "pravni_ceka": ("{nazev} — nové znění od {od}: {shrnuti}\nNové znění:\n{nove}\n"
                        "Předchozí znění (verze {drive}), které platí do {den_pred}:\n{puvodni}"),
        "pravni_uvod": ("doplňujeme oznámení o změně {ceho}, které jsme vám už poslali: nově se mění i {co}."),
        "pravni_zbytek": " Ostatní změny {zbytku} zůstávají stejné.",
        "pravni_vypoved": ("\n\nKdyž se změnou nesouhlasíte, můžete smlouvu vypovědět ještě před její účinností, "
                           "nejpozději {den}"),
        "pravni_odpovedet": " — stačí odpovědět na tento e-mail.",
        "pravni_predmet": "{produkt}: {doplneni}nové znění{od} — {nazvy}",
        "pravni_doplneni": "doplnění oznámení, ",
        "pravni_od": " od {den}",
        "pravni": ("Dobrý den,\n\n{uvod}{ve} službě {produkt} se mění: {nazvy}. {plati}\n\n{radky}{vypoved}\n\n"
                   "Tento e-mail posíláme všem zákazníkům služby, protože se mění dokumenty, se kterými jste "
                   "souhlasili — je to provozní zpráva k vašemu účtu, ne reklama.\n"),
        "pravni_ve": ("ve", "Ve"),
        "pravni_plati": ("Nové znění už platí.", "Do účinnosti každé změny platí dosavadní znění."),
    },
    "en": {
        "paticka": ("We send this e-mail because your {co} in our service is ending — it is a service "
                    "message about your account, not advertising."),
        "zkusebni": "trial",
        "obdobi": "paid period",
        "obnova_predmet": "{produkt}: your subscription ends {datum}",
        "obnova": ("Hello,\n\nyour paid {produkt} period ends on {datum} (in {dni}). To keep working without a "
                   "break, order the next period in the app under Account:\n{odkaz}\n\nA bank transfer takes a day "
                   "or two, which is why we write a week ahead. If you have already ordered the next period, "
                   "ignore this e-mail."),
        "odpoved_predmet": "{produkt}: a reply to your report",
        "odpoved": ("Hello,\n\nwe have replied to your report in {produkt}:\n\n{odpoved}\n\n"
                    "You will find the reply in the app next to your report too:\n{adresa}\n\n"
                    "We send this e-mail because you sent us a report from the app — it is a service message "
                    "about your account, not advertising.\n"),
        "konec_predmet": "{produkt}: your trial has ended",
        "konec": ("Hello,\n\nyour {produkt} trial ended on {datum}. Your data stay saved: you can "
                  "still sign in, download them or delete your account. To keep working, order a subscription "
                  "in the app under Account:\n{odkaz}\n\n{odchod}"
                  "This is our last reminder about the trial."),
        "odchod": "Not carrying on? When you sign in, tell us why with one tap — it helps us improve.\n\n",
        "konci_predmet": "{produkt}: your trial ends {kdy}",
        "konci": ("Hello,\n\nyour {produkt} trial ends {kdy} ({datum}). To keep working without a "
                  "break, order a subscription in the app under Account:\n{odkaz}\n\n"
                  "Your data stay saved after the trial ends too."),
        "kdy": ("today", "tomorrow", "in {dni}"),
        "den": ("day", "days", "days"),
        "pravni_hned": ("{nazev} — new wording in force since the publication of version {verze} (issued {od}): "
                        "{shrnuti}\nThe new wording:\n{nove}\nThe previous wording (version {drive}), which applied "
                        "until the publication of version {verze}:\n{puvodni}"),
        "pravni_ceka": ("{nazev} — new wording from {od}: {shrnuti}\nThe new wording:\n{nove}\n"
                        "The previous wording (version {drive}), which applies until {den_pred}:\n{puvodni}"),
        "pravni_uvod": ("We are adding to the notice about a change of {ceho} that we have already sent you: "
                        "{co} is now changing too."),
        "pravni_zbytek": " The other changes of {zbytku} stay the same.",
        "pravni_vypoved": ("\n\nIf you do not agree with the change, you can terminate the contract before it takes "
                           "effect, at the latest on {den}"),
        "pravni_odpovedet": " — just reply to this e-mail.",
        "pravni_predmet": "{produkt}: {doplneni}a new wording of the {nazev}{od}",
        "pravni_dokumentu": "documents",
        "pravni_doplneni": "an addition to our notice, ",
        "pravni_od": " from {den}",
        "pravni": ("Hello,\n\n{uvod}{ve}{produkt} is changing: {nazvy}. {plati}\n\n{radky}{vypoved}\n\n"
                   "We send this e-mail to every customer of the service because documents you agreed to are "
                   "changing — it is a service message about your account, not advertising.\n"),
        "pravni_ve": ("", ""),
        "pravni_plati": ("The new wording already applies.",
                         "Until each change takes effect, the current wording applies."),
    },
    "pl": {
        "paticka": ("Wysyłamy tę wiadomość, ponieważ {co} w naszej usłudze dobiega końca — to wiadomość "
                    "dotycząca konta, a nie reklama."),
        "zkusebni": "okres próbny",
        "obdobi": "opłacony okres",
        "obnova_predmet": "{produkt}: subskrypcja kończy się {datum}",
        "obnova": ("Dzień dobry,\n\nopłacony okres usługi {produkt} kończy się {datum} (za {dni}). Aby pracować "
                   "dalej bez przerwy, proszę zamówić kolejny okres w aplikacji w części Konto:\n{odkaz}\n\n"
                   "Przelew trwa dzień lub dwa, dlatego piszemy z tygodniowym wyprzedzeniem. Jeśli kolejny okres "
                   "jest już zamówiony, proszę zignorować tę wiadomość."),
        "odpoved_predmet": "{produkt}: odpowiedź na zgłoszenie",
        "odpoved": ("Dzień dobry,\n\nodpowiedzieliśmy na zgłoszenie w aplikacji {produkt}:\n\n{odpoved}\n\n"
                    "Odpowiedź jest też w aplikacji przy zgłoszeniu:\n{adresa}\n\n"
                    "Wysyłamy tę wiadomość, ponieważ otrzymaliśmy zgłoszenie z aplikacji — to wiadomość "
                    "dotycząca konta, a nie reklama.\n"),
        "konec_predmet": "{produkt}: okres próbny się skończył",
        "konec": ("Dzień dobry,\n\nokres próbny usługi {produkt} skończył się {datum}. Dane pozostają zapisane: "
                  "nadal można się zalogować, pobrać je lub usunąć konto. Aby pracować dalej, proszę zamówić "
                  "subskrypcję w aplikacji w części Konto:\n{odkaz}\n\n{odchod}"
                  "To nasze ostatnie przypomnienie o okresie próbnym."),
        "odchod": ("Rezygnacja? Po zalogowaniu można jednym dotknięciem podać powód — pomoże nam to "
                   "ulepszyć aplikację.\n\n"),
        "konci_predmet": "{produkt}: okres próbny kończy się {kdy}",
        "konci": ("Dzień dobry,\n\nokres próbny usługi {produkt} kończy się {kdy} ({datum}). Aby pracować dalej "
                  "bez przerwy, proszę zamówić subskrypcję w aplikacji w części Konto:\n{odkaz}\n\n"
                  "Dane pozostaną zapisane także po zakończeniu okresu próbnego."),
        "kdy": ("dzisiaj", "jutro", "za {dni}"),
        "den": ("dzień", "dni", "dni"),
        "pravni_hned": ("{nazev} — nowe brzmienie obowiązuje od publikacji wersji {verze} (wydano {od}): {shrnuti}\n"
                        "Nowe brzmienie:\n{nove}\nPoprzednie brzmienie (wersja {drive}), które obowiązywało do "
                        "publikacji wersji {verze}:\n{puvodni}"),
        "pravni_ceka": ("{nazev} — nowe brzmienie od {od}: {shrnuti}\nNowe brzmienie:\n{nove}\n"
                        "Poprzednie brzmienie (wersja {drive}), które obowiązuje do {den_pred}:\n{puvodni}"),
        "pravni_uvod": ("uzupełniamy wysłane już zawiadomienie o zmianie {ceho}: teraz zmienia się także {co}."),
        "pravni_zbytek": " Pozostałe zmiany {zbytku} pozostają takie same.",
        "pravni_vypoved": ("\n\nW razie braku zgody na zmianę umowę można wypowiedzieć jeszcze przed jej wejściem "
                           "w życie, najpóźniej {den}"),
        "pravni_odpovedet": " — wystarczy odpowiedzieć na tę wiadomość.",
        "pravni_predmet": "{produkt}: {doplneni}nowe brzmienie{od} — {nazvy}",
        "pravni_doplneni": "uzupełnienie zawiadomienia, ",
        "pravni_od": " od {den}",
        "pravni": ("Dzień dobry,\n\n{uvod}{ve} usłudze {produkt} zmieniają się dokumenty: {nazvy}. {plati}\n\n{radky}{vypoved}\n\n"
                   "Wysyłamy tę wiadomość do wszystkich klientów usługi, ponieważ zmieniają się zaakceptowane "
                   "dokumenty — to wiadomość dotycząca konta, a nie reklama.\n"),
        "pravni_ve": ("w", "W"),
        "pravni_plati": ("Nowe brzmienie już obowiązuje.",
                         "Do wejścia w życie każdej zmiany obowiązuje dotychczasowe brzmienie."),
    },
    "de": {
        "paticka": ("Wir senden diese E-Mail, weil {co} in unserem Dienst endet — es ist eine Mitteilung zu "
                    "Ihrem Konto, keine Werbung."),
        "zkusebni": "Ihr Testzeitraum",
        "obdobi": "Ihr bezahlter Zeitraum",
        "obnova_predmet": "{produkt}: Ihr Abo endet am {datum}",
        "obnova": ("Guten Tag,\n\nIhr bezahlter Zeitraum für {produkt} endet am {datum} (in {dni}). Damit Sie ohne "
                   "Unterbrechung weiterarbeiten können, bestellen Sie den nächsten Zeitraum in der App unter "
                   "Konto:\n{odkaz}\n\nEine Überweisung dauert ein bis zwei Tage, deshalb schreiben wir eine Woche "
                   "im Voraus. Wenn Sie den nächsten Zeitraum bereits bestellt haben, ignorieren Sie diese E-Mail "
                   "bitte."),
        "odpoved_predmet": "{produkt}: Antwort auf Ihre Meldung",
        "odpoved": ("Guten Tag,\n\nwir haben auf Ihre Meldung in {produkt} geantwortet:\n\n{odpoved}\n\n"
                    "Sie finden die Antwort auch in der App bei Ihrer Meldung:\n{adresa}\n\n"
                    "Wir senden diese E-Mail, weil Sie uns aus der App eine Meldung geschickt haben — es ist eine "
                    "Mitteilung zu Ihrem Konto, keine Werbung.\n"),
        "konec_predmet": "{produkt}: Ihr Testzeitraum ist beendet",
        "konec": ("Guten Tag,\n\nIhr Testzeitraum für {produkt} endete am {datum}. Ihre Daten bleiben gespeichert: "
                  "Sie können sich weiterhin anmelden, sie herunterladen oder Ihr Konto löschen. Um "
                  "weiterzuarbeiten, bestellen Sie ein Abo in der App unter Konto:\n{odkaz}\n\n{odchod}"
                  "Dies ist unsere letzte Erinnerung an den Testzeitraum."),
        "odchod": ("Sie möchten nicht weitermachen? Sagen Sie uns nach der Anmeldung mit einem Tippen, warum — das "
                   "hilft uns, besser zu werden.\n\n"),
        "konci_predmet": "{produkt}: Ihr Testzeitraum endet {kdy}",
        "konci": ("Guten Tag,\n\nIhr Testzeitraum für {produkt} endet {kdy} ({datum}). Damit Sie ohne Unterbrechung "
                  "weiterarbeiten können, bestellen Sie ein Abo in der App unter Konto:\n{odkaz}\n\n"
                  "Ihre Daten bleiben auch nach dem Ende des Testzeitraums gespeichert."),
        "kdy": ("heute", "morgen", "in {dni}"),
        "den": ("Tag", "Tagen", "Tagen"),
        "pravni_hned": ("{nazev} — die neue Fassung gilt seit der Veröffentlichung der Version {verze} (ausgegeben am "
                        "{od}): {shrnuti}\nDie neue Fassung:\n{nove}\nDie vorherige Fassung (Version {drive}), die "
                        "bis zur Veröffentlichung der Version {verze} galt:\n{puvodni}"),
        "pravni_ceka": ("{nazev} — neue Fassung ab {od}: {shrnuti}\nDie neue Fassung:\n{nove}\n"
                        "Die vorherige Fassung (Version {drive}), die bis {den_pred} gilt:\n{puvodni}"),
        "pravni_uvod": ("wir ergänzen die Mitteilung über eine Änderung {ceho}, die wir Ihnen bereits geschickt "
                        "haben: Nun ändert sich auch {co}."),
        "pravni_zbytek": " Die übrigen Änderungen {zbytku} bleiben gleich.",
        "pravni_vypoved": ("\n\nWenn Sie mit der Änderung nicht einverstanden sind, können Sie den Vertrag noch vor "
                           "ihrem Inkrafttreten kündigen, spätestens am {den}"),
        "pravni_odpovedet": " — antworten Sie einfach auf diese E-Mail.",
        "pravni_predmet": "{produkt}: {doplneni}neue Fassung{od} — {nazvy}",
        "pravni_doplneni": "Ergänzung unserer Mitteilung, ",
        "pravni_od": " ab {den}",
        "pravni": ("Guten Tag,\n\n{uvod}{ve} {produkt} ändert sich Folgendes: {nazvy}. {plati}\n\n{radky}{vypoved}\n\n"
                   "Wir senden diese E-Mail an alle Kunden des Dienstes, weil sich Dokumente ändern, denen Sie "
                   "zugestimmt haben — es ist eine Mitteilung zu Ihrem Konto, keine Werbung.\n"),
        "pravni_ve": ("bei", "Bei"),
        "pravni_plati": ("Die neue Fassung gilt bereits.",
                         "Bis zum Inkrafttreten jeder Änderung gilt die bisherige Fassung."),
    },
}


def jazyk_uctu(jazyk: str | None, repo: str) -> str:
    """The language of a mail to an account of `repo`: its own while the
    language is on for that product (jazyky.json in this repository's root),
    English once it is not — the app shows the customer English then too.
    No language, or one unknown here = Czech, as ever."""
    if jazyk not in _TEXTY:
        return "cs"
    if jazyk in ("cs", "en"):
        return jazyk
    try:
        z = json.loads((Path(__file__).resolve().parents[2] / "jazyky.json").read_text(encoding="utf-8"))["jazyky"][jazyk]
        zapnuty = z["stav"] == "vsude" or (z["stav"] == "zkouska" and repo in z["aplikace"])
    except (OSError, ValueError, KeyError, TypeError):
        zapnuty = False
    return jazyk if zapnuty else "en"


def _podpis(manifest: dict) -> str:
    return (str(manifest.get("provozovatel") or "SimteGen, s.r.o.")
            + (f" · {manifest['kontakt_email']}" if manifest.get("kontakt_email") else "") + "\n")


def _paticka(manifest: dict, co: str, jazyk: str = "cs") -> str:
    t = _TEXTY[jazyk]
    return "\n\n" + t["paticka"].format(co=t[co]) + "\n" + _podpis(manifest)


def zprava_obnova(manifest: dict, repo: str, konec: int, nyni: int, jazyk: str = "cs") -> tuple[str, str]:
    """(subject, text) of the renewal reminder: when it ends, where to order."""
    t = _TEXTY[jazyk]
    produkt = str(manifest.get("produkt") or repo).strip()
    adresa = str(manifest.get("adresa") or f"https://{repo}.pages.dev").rstrip("/")
    datum = _datum(konec, jazyk)
    return (t["obnova_predmet"].format(produkt=produkt, datum=datum),
            t["obnova"].format(produkt=produkt, datum=datum, odkaz=f"{adresa}/?platba",
                               dni=_dni((den_v_cesku(konec) - den_v_cesku(nyni)).days, jazyk))
            + _paticka(manifest, "obdobi", jazyk))


def zprava_odpoved(manifest: dict, repo: str, odpoved: str, jazyk: str = "cs") -> tuple[str, str]:
    """(subject, text) of the answer mail: the firm's answer, where else to
    find it. No link but the product's own address."""
    t = _TEXTY[jazyk]
    produkt = str(manifest.get("produkt") or repo).strip()
    adresa = str(manifest.get("adresa") or f"https://{repo}.pages.dev").rstrip("/")
    return (t["odpoved_predmet"].format(produkt=produkt),
            t["odpoved"].format(produkt=produkt, odpoved=odpoved.strip(), adresa=adresa) + _podpis(manifest))


def _shrnuti(z: dict, jazyk: str) -> str | None:
    """The summary of what changes in `jazyk`, one line of plain text:
    no link (email_obal wants a link alone on its line), no control
    character, at most _ZMENA_MAX characters."""
    s = z.get("zmena").get(jazyk) if isinstance(z.get("zmena"), dict) else None
    if not isinstance(s, str):
        return None
    s = " ".join(s.split())
    if not s or len(s) > _ZMENA_MAX or "://" in s or "www." in s.lower():
        return None
    return s


def pravni_zmeny(zmena: dict | None, dnes: date) -> list[dict]:
    """The announced changes whose day has not come, from the product's
    deployed pravni-zmena.json — only known documents, ISO days, plain page
    names (the same filter as simtegen.js), versions as numbers (the
    version goes into the mail and into the SQL of the kind) and the
    summary in both languages."""
    zmeny = zmena.get("zmeny") if isinstance(zmena, dict) else None
    vysledek = []
    for z in zmeny if isinstance(zmeny, list) else []:
        if (isinstance(z, dict) and z.get("dokument") in _PRAVNI_NAZVY["cs"]
                and _DEN_ISO.fullmatch(str(z.get("od") or ""))
                and (str(z["od"]) > dnes.isoformat() or (hned(z) and str(z["oznamit_do"]) > dnes.isoformat()))
                and _STRANKA.fullmatch(str(z.get("stranka") or ""))
                and _STRANKA.fullmatch(str(z.get("predchozi") or ""))
                and _VERZE.fullmatch(str(z.get("verze") or "")) and _VERZE.fullmatch(str(z.get("drive") or ""))
                and _shrnuti(z, "cs") and _shrnuti(z, "en")):
            vysledek.append(z)
    return vysledek


def hned(z: dict) -> bool:
    """A change in force from the day of publication (the generator's
    oznamit_do, vykresli_zasady._BEZ_LHUTY): told after its day, not
    before it."""
    return isinstance(z, dict) and bool(_DEN_ISO.fullmatch(str(z.get("oznamit_do") or "")))


_SABLONA = None


def _vykresli_zasady():
    """The template's own generator (this repository's root, the same
    checkout as this file) — the one source of the summaries."""
    global _SABLONA
    if _SABLONA is None:
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "vykresli_zasady_sablony", Path(__file__).resolve().parents[2] / "vykresli_zasady.py")
        modul = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modul)
        _SABLONA = modul
    return _SABLONA


def shrnuti_sedi(z: dict, manifest: dict) -> bool:
    """Is the deployed summary the template's own for this change — the
    rows from the customer's version to the announced one, the parts main's
    stamp names? The file is the product's: a build could put any sentence
    there, and the e-mail goes out under the firm's name to every customer
    (the review of #419, round 4, N4). A mismatch sends nothing and says so
    in the record (shrnuti: nesedi) — SimteGen then holds the notice."""
    razitko = manifest.get("pravni_vydani") if isinstance(manifest.get("pravni_vydani"), dict) else {}
    zaznam = razitko.get(z["dokument"]) if isinstance(razitko.get(z["dokument"]), dict) else {}
    casti = zaznam.get("casti") if isinstance(zaznam.get("casti"), list) else None
    # What the product's own manifest changes: records in the stamp
    # (pravni_vydani.vlastni) the generator puts into sentences. CI held them
    # to the difference of the two manifests before the merge; a shape it
    # does not know gives no summary, so nothing is sent. The name in the
    # brackets above is also how a product's generator tells that its copy
    # of this script is new enough (vykresli_zasady.umi_rozeslat).
    vlastni = zaznam.get("vlastni")
    def sedi(ceka: bool) -> bool:
        ocekavane = _vykresli_zasady().zmena_textu(z["dokument"], z["drive"], casti, az=z["verze"], ceka=ceka,
                                                    **({} if vlastni is None else {"vlastni": vlastni}))
        # A summary in a further language only as the generator wrote it too.
        jazyky = [j for j in _TEXTY if j in ("cs", "en") or j in z["zmena"]]
        return bool(ocekavane) and all(" ".join(str(ocekavane[j]).split()) == _shrnuti(z, j) for j in jazyky)
    try:
        # A waiting notice: also the row's own words ("; platí hned"), which
        # a product deployed before 16. 12. 2026 shows until its refresh —
        # refused, its e-mails would stop and SimteGen would move the day.
        return sedi(not hned(z)) or sedi(False)
    except Exception:  # noqa: BLE001 — cannot be told: not the template's
        return False


def pravni_druh(z: dict) -> str:
    """The kind in upominky for one notice: document and version, both
    checked by pravni_zmeny (SQL-safe)."""
    return f"pravni_{z['dokument']}_{z['verze']}"


def _cisla(verze: str) -> tuple[int, ...]:
    return tuple(int(c) for c in verze.split("."))


def doplneni(z: dict, manifest: dict, druhy: list[str]) -> dict | None:
    """Does the notice `z` only add to one this account already had (its
    kinds in upominky)? {"co": what is new (_DOPLNENI), "zbytek": True when
    everything else is what it was told}, or None — the plain notice.

    Had means a version after the wording the customer has now (`drive`) and
    before this one: an older notice is about a change that already holds.
    What is new since then is read from the generator's own rows. "zbytek"
    is a promise to the customer, so only where it is certain: one new row,
    no change of the product's own in the stamp, and the day still the
    fixed one of the change told before — a later stamp moves that day too."""
    dokument, verze = z["dokument"], _cisla(z["verze"])
    predpona = f"pravni_{dokument}_"
    mel = [v for v in (d[len(predpona):] for d in druhy if d.startswith(predpona))
           if _VERZE.fullmatch(v) and _cisla(z["drive"]) < _cisla(v) < verze]
    posledni = max(mel, key=_cisla, default=None)
    if hned(z) or posledni is None or not any(
            d == dokument and _cisla(posledni) < _cisla(v) <= verze for d, v in _DOPLNENI):
        return None
    razitko = manifest.get("pravni_vydani") if isinstance(manifest.get("pravni_vydani"), dict) else {}
    zaznam = razitko.get(dokument) if isinstance(razitko.get(dokument), dict) else {}
    casti = zaznam.get("casti") if isinstance(zaznam.get("casti"), list) else None
    gen = _vykresli_zasady()
    nove = [r[0] for r in gen._recene(dokument, posledni, casti) if _cisla(r[0]) <= verze]
    co = next((_DOPLNENI[(dokument, v)] for v in nove if (dokument, v) in _DOPLNENI), None)
    if co is None:
        return None
    return {"co": co, "zbytek": (len(nove) == 1 and zaznam.get("vlastni") is None
                                 and z["od"] == gen._pevny_den(dokument, z["drive"], casti))}


def _iso_cz(iso: str, jazyk: str) -> str:
    return _den_slovy(date.fromisoformat(iso), jazyk)


def _v_jazyce(z: dict, pole: str, jazyk: str) -> str:
    """The page of a changed document for a reader of `jazyk`: its own
    language's, else the English one, else the Czech — a page name only."""
    kde = () if jazyk == "cs" else ("en",) if jazyk == "en" else (jazyk, "en")
    return next((z[f"{pole}_{j}"] for j in kde if _STRANKA.fullmatch(str(z.get(f"{pole}_{j}") or ""))), z[pole])


def zprava_pravni(manifest: dict, repo: str, zmeny: list[dict], jazyk: str = "cs",
                  doplnuje: dict | None = None) -> tuple[str, str, list[str]]:
    """(subject, text, links) of the notice of a change of the legal texts.
    Every link is the product's own address and a page name from its own
    file; the text is ours, nothing of the customer's. `doplnuje`: by
    document, what the notice adds to one this account had (doplneni)."""
    from datetime import timedelta

    j = jazyk
    t = _TEXTY[j]
    produkt = str(manifest.get("produkt") or repo).strip()
    adresa = str(manifest.get("adresa") or f"https://{repo}.pages.dev").rstrip("/")
    den_pred = lambda iso: _iso_cz((date.fromisoformat(iso) - timedelta(days=1)).isoformat(), j)  # noqa: E731
    # A change in force from its publication names no day: its "od" is the
    # day of the stamp, and the merge may publish it later (the review of
    # #447) — it says "since the publication of version X" instead.
    dny = sorted({str(z["od"]) for z in zmeny}) if not any(hned(z) for z in zmeny) else []
    nazvy = [_PRAVNI_NAZVY[j][z["dokument"]] for z in zmeny]
    # A change already in force has no day before which to terminate:
    # the sentence is only for the waiting ones.
    smlouvy = sorted(str(z["od"]) for z in zmeny if z["dokument"] != "zasady" and not hned(z))
    odkazy, radky = [], []
    for z, nazev in zip(zmeny, nazvy):
        u_nove = f"{adresa}/{_v_jazyce(z, 'stranka', j)}"
        u_drive = f"{adresa}/{_v_jazyce(z, 'predchozi', j)}"
        odkazy += [u_nove, u_drive]
        radky.append(t["pravni_hned" if hned(z) else "pravni_ceka"].format(
            nazev=nazev[0].upper() + nazev[1:], verze=z["verze"], od=_iso_cz(z["od"], j),
            shrnuti=_shrnuti(z, j) or _shrnuti(z, "en"), nove=u_nove, puvodni=u_drive,
            drive=z["drive"] if _VERZE.fullmatch(str(z.get("drive") or "")) else "", den_pred=den_pred(z["od"])))
    doplnuje = {d: v for d, v in (doplnuje or {}).items() if v}
    uvod = ""
    for dokument, d in doplnuje.items():
        ceho, zbytku = _DOPLNENI_CEHO[j][dokument]
        uvod += (t["pravni_uvod"].format(ceho=ceho, co=d["co"][j])
                 + (t["pravni_zbytek"].format(zbytku=zbytku) if d["zbytek"] else "") + "\n\n")
    vypoved = (t["pravni_vypoved"].format(den=den_pred(smlouvy[0]))
               + (t["pravni_odpovedet"] if manifest.get("kontakt_email") else ".")) if smlouvy else ""
    return (
        # A mail that also tells of another document for the first time is not
        # only an addition: the plain subject, which names both.
        t["pravni_predmet"].format(
            produkt=produkt, doplneni=t["pravni_doplneni"] if len(doplnuje) == len(zmeny) else "",
            nazev=nazvy[0] if len(nazvy) == 1 else t.get("pravni_dokumentu"), nazvy=", ".join(nazvy),
            od=t["pravni_od"].format(den=_iso_cz(dny[0], j)) if len(dny) == 1 else ""),
        t["pravni"].format(
            uvod=uvod, ve=t["pravni_ve"][1 if uvod else 0], produkt=produkt, nazvy=", ".join(nazvy),
            plati=t["pravni_plati"][0 if all(hned(z) for z in zmeny) else 1], radky="\n\n".join(radky),
            vypoved=vypoved) + _podpis(manifest),
        odkazy,
    )


def zprava(druh: str, manifest: dict, repo: str, konec: int, nyni: int, jazyk: str = "cs",
           s_odchodem: bool = False) -> tuple[str, str]:
    """(subject, text) — short, the product's name and the way to pay, in
    the account's language. `s_odchodem`:
    the product asks why customers do not carry on (migration 0960, batch D2)
    — the last trial mail points to the one-tap question in the app."""
    t = _TEXTY[jazyk]
    produkt = str(manifest.get("produkt") or repo).strip()
    adresa = str(manifest.get("adresa") or f"https://{repo}.pages.dev").rstrip("/")
    dni = (den_v_cesku(konec) - den_v_cesku(nyni)).days
    dnes, zitra, za = t["kdy"]
    hodnoty = {"produkt": produkt, "odkaz": f"{adresa}/?platba", "datum": _datum(konec, jazyk),
               "odchod": t["odchod"] if s_odchodem else "",
               "kdy": dnes if dni <= 0 else zitra if dni == 1 else za.format(dni=_dni(dni, jazyk))}
    text = "konec" if druh == "konec" else "konci"
    return (t[f"{text}_predmet"].format(**hodnoty),
            t[text].format(**hodnoty) + _paticka(manifest, "zkusebni", jazyk))


def _jazyk_sloupec(s_jazykem: bool) -> str:
    # Before migration 0950 the column is not there: NULL = Czech.
    return ", u.jazyk AS jazyk " if s_jazykem else ", NULL AS jazyk "


# Someone who already ordered (an invoice is on its way or unpaid within the
# grace, functions/api/_middleware.js ochrannaLhuta) is not told to order:
# "your trial ends, subscribe" after the order reads as if it was lost.
_BEZ_OBJEDNAVKY = (" AND NOT EXISTS (SELECT 1 FROM objednavky o WHERE o.uzivatel_id = {sloupec} "
                   "AND o.stav IN ('nova', 'fakturovana'))")


# Someone who withdrew from the contract (§ 1830a obč. zák., the odstoupeni
# row of migration 0980) is not told to subscribe, nor to renew the period
# they left: either mail reads as refusing the withdrawal. For the trial any
# withdrawal counts — it comes within days of the account's first order.
# For the renewal only one received since the account's last payment: a
# customer who withdrew once and later paid again renews like anyone else.
_BEZ_ODSTOUPENI = " AND NOT EXISTS (SELECT 1 FROM odstoupeni w WHERE w.uzivatel_id = {sloupec}{navic})"
_PO_PLATBE = (" AND w.prijato >= (SELECT MAX(x.zapsano) FROM platby x WHERE x.uzivatel_id = {sloupec})")


def kandidati_sql(nyni: int, s_platbami: bool, s_predplatnym: bool, s_jazykem: bool = False,
                  s_objednavkami: bool = False, s_odstoupenim: bool = False) -> str:
    """Accounts whose trial ends within the reminder windows and who have
    not paid. Integers only go into the text — wrangler has no binds."""
    nyni = int(nyni)
    sql = (
        "SELECT z.uzivatel_id AS id, u.email AS email, z.konec AS konec" + _jazyk_sloupec(s_jazykem) +
        "FROM zkusebni_doba z JOIN uzivatele u ON u.id = z.uzivatel_id "
        f"WHERE z.konec > {nyni - 3 * DEN} AND z.konec <= {nyni + 4 * DEN} "
        f"AND u.email NOT LIKE '%{UKAZKOVY_UCET}'"
    )
    if s_platbami:
        sql += " AND NOT EXISTS (SELECT 1 FROM platby p WHERE p.uzivatel_id = z.uzivatel_id)"
    if s_predplatnym:
        sql += (" AND NOT EXISTS (SELECT 1 FROM predplatne p WHERE p.uzivatel_id = z.uzivatel_id "
                "AND p.plati_do > z.konec)")
    if s_objednavkami:
        sql += _BEZ_OBJEDNAVKY.format(sloupec="z.uzivatel_id")
    if s_odstoupenim:
        sql += _BEZ_ODSTOUPENI.format(sloupec="z.uzivatel_id", navic="")
    return sql


def obnova_sql(nyni: int, s_play: bool, s_jazykem: bool = False, s_objednavkami: bool = False,
               s_odstoupenim: bool = False) -> str:
    """Accounts whose paid period ends within the renewal window and who
    have paid at least once. Integers only go into the text."""
    nyni = int(nyni)
    sql = (
        "SELECT p.uzivatel_id AS id, u.email AS email, p.plati_do AS konec" + _jazyk_sloupec(s_jazykem) +
        "FROM predplatne p JOIN uzivatele u ON u.id = p.uzivatel_id "
        f"WHERE p.plati_do > {nyni + 4 * DEN} AND p.plati_do <= {nyni + 8 * DEN} "
        f"AND u.email NOT LIKE '%{UKAZKOVY_UCET}' "
        "AND EXISTS (SELECT 1 FROM platby x WHERE x.uzivatel_id = p.uzivatel_id)"
    )
    if s_play:
        sql += (" AND NOT EXISTS (SELECT 1 FROM play_nakupy n WHERE n.uzivatel_id = p.uzivatel_id "
                "AND n.plati_do >= p.plati_do)")
    if s_objednavkami:
        sql += _BEZ_OBJEDNAVKY.format(sloupec="p.uzivatel_id")
    if s_odstoupenim:
        sql += _BEZ_ODSTOUPENI.format(sloupec="p.uzivatel_id",
                                      navic=_PO_PLATBE.format(sloupec="p.uzivatel_id"))
    return sql


def odpovedi_sql(nyni: int, s_jazykem: bool = False) -> str:
    """Reports with a final answer from the last three days. Integers only
    go into the text; the states are this file's constants."""
    stavy = ", ".join(f"'{s}'" for s in ODPOVED_STAVY)
    return (
        "SELECT h.id AS hid, h.uzivatel_id AS id, u.email AS email, h.odpoved AS odpoved, h.zmeneno AS zmeneno"
        + _jazyk_sloupec(s_jazykem) +
        "FROM hlaseni h JOIN uzivatele u ON u.id = h.uzivatel_id "
        f"WHERE h.stav IN ({stavy}) AND h.odpoved IS NOT NULL AND TRIM(h.odpoved) != '' "
        f"AND h.zmeneno > {int(nyni) - 3 * DEN} AND u.email NOT LIKE '%{UKAZKOVY_UCET}'"
    )


# ── D1, GitHub, Resend ────────────────────────────────────────────────

def d1(db: str, sql: str) -> list[dict]:
    run = subprocess.run(
        [WRANGLER, "d1", "execute", db, "--remote", "--json", "--command", sql],
        capture_output=True, text=True, encoding="utf-8",
    )
    if run.returncode != 0:
        raise RuntimeError(f"D1 selhalo: {run.stderr[-400:]}")
    out = json.loads(run.stdout)
    return (out[0].get("results") or []) if out else []


# The first sentence ai.js (SimteGen's AI module, nahlasit) puts into a
# reported suggestion — a SimteGen test keeps the two in step.
NAVRH_AI = "Nahlášený návrh pomocníka AI (funkce "
NAVRH_AI_SMAZAN = "Nahlášený návrh pomocníka AI byl po 12 měsících smazán."
NAVRH_AI_DNI = 365


def navrhy_ai_sql(nyni: int) -> str:
    """Reported AI suggestions older than 12 months lose the suggestion,
    the note and our answer to it. The row stays with its issue number:
    when the customer later deletes the account, functions/api/ucet/
    smazat.js finds the encrypted copy on GitHub by it. `zmeneno` stays too
    — a new one would mail the answer again. substr, not LIKE: D1 limits a
    LIKE pattern to 50 bytes."""
    return (f"UPDATE hlaseni SET text = '{NAVRH_AI_SMAZAN}', odpoved = NULL "
            f"WHERE vytvoreno < {int(nyni) - NAVRH_AI_DNI * DEN} "
            f"AND substr(text, 1, {len(NAVRH_AI)}) = '{NAVRH_AI}' RETURNING id")


def promaz_navrhy_ai(repo: str, env: dict, nyni: int, *, d1=d1) -> int:
    """The policy gives a reported suggestion 12 months (texts D and F).
    Here, because Pages Functions have no scheduler and this pass already
    visits every product's database once a day. Returns how many."""
    if env.get("NANECISTO") == "true":
        return 0
    if not d1(f"{repo}-db", "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'hlaseni'"):
        return 0
    return len(d1(f"{repo}-db", navrhy_ai_sql(nyni)))


def produkty(env: dict) -> list[str]:
    """Same discovery as Metriky: an input, this repo, the org variable, or
    every `<repo>-db` on Cloudflare (preview databases end -db-nahled)."""
    if env.get("PROJEKT_VSTUP"):
        seznam = env["PROJEKT_VSTUP"]
    elif env.get("REPO_NAME") and env["REPO_NAME"] != "simtegen-sablona-pamet":
        seznam = env["REPO_NAME"]
    elif env.get("PRODUKTY"):
        seznam = env["PRODUKTY"]
    else:
        run = subprocess.run([WRANGLER, "d1", "list", "--json"],
                             capture_output=True, text=True, encoding="utf-8")
        if run.returncode != 0:
            raise RuntimeError(f"seznam databází selhal: {run.stderr[-400:]}")
        # A product moved into the EU has <repo>-db-eu, for a while beside the old one.
        jmena = (str(d.get("name", "")).removesuffix("-eu") for d in json.loads(run.stdout))
        seznam = ",".join(dict.fromkeys(j[:-3] for j in jmena if j.endswith("-db")))
    return [r.strip() for r in seznam.split(",") if r.strip()]


def _ma_druh(druh: str) -> str:
    return f"EXISTS (SELECT 1 FROM upominky x WHERE x.uzivatel_id = u.id AND x.druh = '{druh}')"


def pravni_sql(druhy: list[str], s_jazykem: bool, davka: int = PRAVNI_DAVKA) -> str:
    """Accounts that have not had one of these notices yet, with m<i> = 1
    for each they have had — never a demo account; every kind is
    pravni_druh() of a checked notice."""
    return ("SELECT u.id AS id, u.email AS email" + _jazyk_sloupec(s_jazykem).rstrip()
            + "".join(f", {_ma_druh(d)} AS m{i}" for i, d in enumerate(druhy)) + " FROM uzivatele u "
            f"WHERE u.email NOT LIKE '%{UKAZKOVY_UCET}' AND ("
            + " OR ".join(f"NOT {_ma_druh(d)}" for d in druhy) + f") ORDER BY u.id LIMIT {int(davka)}")


def pravni_pocty_sql(druh: str) -> str:
    """Sent and left of one notice, for the rollout record."""
    return (f"SELECT (SELECT COUNT(*) FROM upominky WHERE druh = '{druh}') AS odeslano, "
            f"(SELECT COUNT(*) FROM uzivatele u WHERE u.email NOT LIKE '%{UKAZKOVY_UCET}' "
            f"AND NOT {_ma_druh(druh)}) AS zbyva")


def pravni_davka(env: dict) -> int:
    try:
        return max(1, min(1000, int(env.get("PRAVNI_DAVKA") or PRAVNI_DAVKA)))
    except ValueError:
        return PRAVNI_DAVKA


def nacti_zmenu(adresa: str) -> dict | None:
    """The product's DEPLOYED web/pravni-zmena.json; None when it cannot be
    read — a product without one (older, or without accounts) as well as a
    timeout or a 403. Not "nothing announced": the rollout record says
    "nenacten", and SimteGen, which knows from main whether a notice waits,
    counts it as e-mails not sent."""
    try:
        # Our own User-Agent, as for Resend: Cloudflare in front of a
        # product answers urllib's default with 403 (error 1010) — the file
        # would read as "nenacten" every day and no notice would go.
        pozadavek = urllib.request.Request(f"{adresa}/pravni-zmena.json",
                                           headers={"User-Agent": "simtegen-upominky"})
        with urllib.request.urlopen(pozadavek, timeout=30) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 — any failure: "nenacten" in the record
        return None
    return data if isinstance(data, dict) else None


def nacti_manifest(vlastnik: str, repo: str) -> dict:
    """The product's name, address and contact, from its public repo."""
    url = f"https://raw.githubusercontent.com/{vlastnik}/{repo}/HEAD/data-manifest.json"
    with urllib.request.urlopen(url, timeout=30) as r:
        data = json.loads(r.read().decode("utf-8"))
    return data if isinstance(data, dict) else {}


def posli(api_key: str, odesilatel: str, komu: str, odpovedi: str | None, predmet: str, text: str,
          html: str | None = None) -> None:
    payload = {"from": odesilatel, "to": [komu], "subject": predmet, "text": text}
    if html:
        payload["html"] = html
        email_obal.s_logem(payload)
    if odpovedi:
        payload["reply_to"] = odpovedi
    req = urllib.request.Request(
        "https://api.resend.com/emails", data=json.dumps(payload).encode("utf-8"),
        # Our own User-Agent: Cloudflare in front of Resend refuses urllib's
        # default (403, error code 1010) before the key is even read.
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json",
                 "User-Agent": "simtegen-upominky"}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        if r.status >= 300:
            raise RuntimeError(f"Resend vrátil {r.status}")


def kod_chyby(e: BaseException) -> str:
    """What the public log may say about a failed send: the HTTP status or
    the exception's class, never its message."""
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    return type(e).__name__


# ── One product ───────────────────────────────────────────────────────

def html_zpravy(manifest: dict, repo: str, klic: str, predmet: str, text: str, jazyk: str,
                barva: str | None) -> str:
    """The HTML part of a reminder or an answer: its own text in the
    product's dress (email_obal), the product's address a link — the only
    links in these mails, and the manifest's own (never the customer's)."""
    produkt = str(manifest.get("produkt") or repo).strip()
    adresa = str(manifest.get("adresa") or f"https://{repo}.pages.dev").rstrip("/")
    odkazy = (adresa,) if klic == "odpoved" else (f"{adresa}/?platba",)
    return email_obal.html_emailu(predmet, text, produkt, barva, jazyk, odkazy=odkazy)


def zpracuj(repo: str, env: dict, nyni: int, *, d1=d1, nacti_manifest=nacti_manifest, posli=posli,
            nacti_barvu=None, nacti_zmenu=None) -> dict:
    """The reminders (_upominky), then the notice of a change of the legal
    texts (_pravni) — `nacti_zmenu` None (the tests of the reminders) skips
    it, the workflow passes the real one (main)."""
    souhrn = _upominky(repo, env, nyni, d1=d1, nacti_manifest=nacti_manifest, posli=posli, nacti_barvu=nacti_barvu)
    if nacti_zmenu is not None and nacti_manifest is not None:
        if "preskoceno" in souhrn:
            # Without the tables no notice can be remembered, so none goes:
            # said in the record, not silent (the review of SimteGen#419).
            souhrn["rozesilka"] = {"den": den_v_cesku(nyni).isoformat(), "chyba": "preskoceno"}
        else:
            _pravni(repo, env, nyni, souhrn, d1=d1, nacti_manifest=nacti_manifest, posli=posli,
                    nacti_barvu=nacti_barvu, nacti_zmenu=nacti_zmenu)
    return souhrn


def _pravni(repo: str, env: dict, nyni: int, souhrn: dict, *, d1, nacti_manifest, posli, nacti_barvu,
            nacti_zmenu) -> None:
    db = f"{repo}-db"
    vlastnik = env.get("VLASTNIK") or "simtegen-apps"
    manifest = nacti_manifest(vlastnik, repo)
    adresa = str(manifest.get("adresa") or f"https://{repo}.pages.dev").rstrip("/")
    dnes = den_v_cesku(nyni)
    zmena = nacti_zmenu(adresa)
    if zmena is None:
        souhrn["rozesilka"] = {"den": dnes.isoformat(), "soubor": "nenacten"}
        return
    zmeny = pravni_zmeny(zmena, dnes)
    nesedi = [z for z in zmeny if not shrnuti_sedi(z, manifest)]
    zmeny = [z for z in zmeny if z not in nesedi]
    souhrn["rozesilka"] = {"den": dnes.isoformat(), "zmeny": [
        {"dokument": z["dokument"], "verze": z["verze"], "od": z["od"], "shrnuti": "nesedi",
         "odeslano": 0, "zbyva": 0, "chyby": 0} for z in nesedi]}
    if not zmeny:
        return
    druhy = [pravni_druh(z) for z in zmeny]
    s_jazykem = bool(d1(db, "SELECT name FROM pragma_table_info('uzivatele') WHERE name = 'jazyk'"))
    ucty = d1(db, pravni_sql(druhy, s_jazykem, pravni_davka(env)))
    for k in ucty:
        if k.get("email"):
            print(f"::add-mask::{k['email']}", flush=True)
    souhrn["pravni"] = 0
    chyby = dict.fromkeys(druhy, 0)
    if env.get("NANECISTO") == "true":
        souhrn["pravni"] = len(ucty)
        souhrn.pop("rozesilka")  # a dry run is no rollout
        return
    barva = nacti_barvu(vlastnik, repo) if nacti_barvu and ucty else None
    # What the batch already had (doplneni): one query, not one per account.
    drivejsi: dict[int, list[str]] = {}
    if ucty and {z["dokument"] for z in zmeny} & {d for d, _ in _DOPLNENI}:
        ids = ", ".join(str(int(k["id"])) for k in ucty)
        for r in d1(db, f"SELECT uzivatel_id, druh FROM upominky WHERE uzivatel_id IN ({ids})"):
            drivejsi.setdefault(int(r["uzivatel_id"]), []).append(str(r["druh"]))
    for k in ucty:
        uid = int(k["id"])
        # Each notice the account has not had, claimed one by one: two runs
        # at once must not both send the same document.
        moje = [(z, d) for i, (z, d) in enumerate(zip(zmeny, druhy))
                if not int(k.get(f"m{i}") or 0)
                and d1(db, f"INSERT OR IGNORE INTO upominky (uzivatel_id, druh, odeslano) "
                           f"VALUES ({uid}, '{d}', {int(nyni)}) RETURNING uzivatel_id")]
        if not moje:
            continue
        jazyk = jazyk_uctu(k.get("jazyk"), repo)
        predmet, text, odkazy = zprava_pravni(
            manifest, repo, [z for z, _ in moje], jazyk,
            {z["dokument"]: doplneni(z, manifest, drivejsi.get(uid, [])) for z, _ in moje})
        try:
            posli(env["RESEND_API_KEY"], env["EMAIL_ODESILATEL"], k["email"],
                  manifest.get("kontakt_email") or None, predmet, text,
                  email_obal.html_emailu(predmet, text, str(manifest.get("produkt") or repo).strip(), barva,
                                         jazyk, odkazy=odkazy))
            souhrn["pravni"] += 1
            if any((date.fromisoformat(z["od"]) - dnes).days < PRAVNI_OZNAMENI_DNI for z, _ in moje if not hned(z)):
                souhrn["pravni_pozde"] = souhrn.get("pravni_pozde", 0) + 1
        except Exception:  # noqa: BLE001 — give the claims back, try tomorrow
            souhrn["chyby"] = souhrn.get("chyby", 0) + 1
            for _, d in moje:
                chyby[d] += 1
                d1(db, f"DELETE FROM upominky WHERE uzivatel_id = {uid} AND druh = '{d}' "
                       f"AND odeslano = {int(nyni)}")
        if env.get("PRAVNI_PAUZA") != "0":
            time.sleep(PRAVNI_PAUZA_S)
    for z, d in zip(zmeny, druhy):
        pocty = (d1(db, pravni_pocty_sql(d)) or [{}])[0]
        souhrn["rozesilka"]["zmeny"].append({
            "dokument": z["dokument"], "verze": z["verze"], "od": z["od"],
            "odeslano": int(pocty.get("odeslano") or 0), "zbyva": int(pocty.get("zbyva") or 0),
            "chyby": chyby[d]})


def _upominky(repo: str, env: dict, nyni: int, *, d1, nacti_manifest, posli, nacti_barvu) -> dict:
    """Counts per kind for one product: {"pred_3": n, …, "chyby": n} or
    {"preskoceno": reason}. The callables are parameters for the tests;
    without `nacti_barvu` (the tests) the mails' square is ink."""
    db = f"{repo}-db"
    tabulky = {r["name"] for r in d1(db, "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN "
                                         "('zkusebni_doba', 'upominky', 'platby', 'predplatne', 'play_nakupy', 'hlaseni', "
                                         "'odchody', 'objednavky', 'odstoupeni')")}
    if not {"zkusebni_doba", "upominky"} <= tabulky:
        return {"preskoceno": "bez migrace 0920 (přijde s obnovou šablony)"}
    s_jazykem = bool(d1(db, "SELECT name FROM pragma_table_info('uzivatele') WHERE name = 'jazyk'"))
    kandidati = d1(db, kandidati_sql(nyni, "platby" in tabulky, "predplatne" in tabulky, s_jazykem,
                                     "objednavky" in tabulky, "odstoupeni" in tabulky))
    for k in kandidati:
        k["druh"] = druh_upominky(int(k["konec"]), nyni)
    if {"platby", "predplatne"} <= tabulky:
        for k in d1(db, obnova_sql(nyni, "play_nakupy" in tabulky, s_jazykem, "objednavky" in tabulky,
                                   "odstoupeni" in tabulky)):
            if obnova_vcas(int(k["konec"]), nyni):
                k["druh"] = f"obnova_{int(k['konec'])}"
                kandidati.append(k)
    if "hlaseni" in tabulky:
        for k in d1(db, odpovedi_sql(nyni, s_jazykem)):
            k["druh"] = f"odpoved_{int(k['hid'])}_{int(k['zmeneno'])}"
            kandidati.append(k)
    # Public repo, public logs (as in platba.py): every address is masked the
    # moment it is known, so no later error text can carry one out.
    for k in kandidati:
        if k.get("email"):
            print(f"::add-mask::{k['email']}", flush=True)
    souhrn = {d: 0 for d in DRUHY}
    souhrn.update({"obnova": 0, "odpoved": 0, "chyby": 0})
    kandidati = [k for k in kandidati if k.get("druh")]
    if not kandidati:
        return souhrn
    ids = ", ".join(str(int(k["id"])) for k in kandidati)
    odeslane = {(int(r["uzivatel_id"]), r["druh"])
                for r in d1(db, f"SELECT uzivatel_id, druh FROM upominky WHERE uzivatel_id IN ({ids})")}
    nanecisto = env.get("NANECISTO") == "true"
    manifest = None
    barva = None
    for k in kandidati:
        uid, konec, druh = int(k["id"]), int(k.get("konec") or 0), k["druh"]
        if (uid, druh) in odeslane or str(k.get("email") or "").endswith(UKAZKOVY_UCET):
            continue
        klic = "obnova" if druh.startswith("obnova_") else "odpoved" if druh.startswith("odpoved_") else druh
        if nanecisto:
            souhrn[klic] += 1
            continue
        if manifest is None:
            # Only when something is due: no name, no mail (skipped whole).
            manifest = nacti_manifest(env.get("VLASTNIK") or "simtegen-apps", repo)
            barva = nacti_barvu(env.get("VLASTNIK") or "simtegen-apps", repo) if nacti_barvu else None
        if klic == "obnova" and not obnova_v_zasadach(manifest):
            souhrn["obnova_bez_zasad"] = souhrn.get("obnova_bez_zasad", 0) + 1
            continue
        if klic == "odpoved" and not odpoved_v_zasadach(manifest):
            souhrn["odpoved_bez_zasad"] = souhrn.get("odpoved_bez_zasad", 0) + 1
            continue
        if not d1(db, f"INSERT OR IGNORE INTO upominky (uzivatel_id, druh, odeslano) "
                      f"VALUES ({uid}, '{druh}', {int(nyni)}) RETURNING uzivatel_id"):
            continue  # claimed by a run in parallel
        jazyk = jazyk_uctu(k.get("jazyk"), repo)
        if klic == "odpoved":
            predmet, text = zprava_odpoved(manifest, repo, str(k.get("odpoved") or ""), jazyk)
        elif klic == "obnova":
            predmet, text = zprava_obnova(manifest, repo, konec, nyni, jazyk)
        else:
            predmet, text = zprava(druh, manifest, repo, konec, nyni, jazyk, "odchody" in tabulky)
        try:
            posli(env["RESEND_API_KEY"], env["EMAIL_ODESILATEL"], k["email"],
                  manifest.get("kontakt_email") or None, predmet, text,
                  html_zpravy(manifest, repo, klic, predmet, text, jazyk, barva))
            souhrn[klic] += 1
        except Exception as e:  # noqa: BLE001 — any failure: give the claim back, try tomorrow
            souhrn["chyby"] += 1
            # Five days of "chyby": 1 with nothing else said hid a refused
            # User-Agent (5. 12. 2026). The code only — the text could quote
            # the address or the mail, and the log is public.
            print(f"{repo}: {klic} neodešel ({kod_chyby(e)})", flush=True)
            d1(db, f"DELETE FROM upominky WHERE uzivatel_id = {uid} AND druh = '{druh}' "
                   f"AND odeslano = {int(nyni)}")
    return souhrn


def main() -> int:
    env = dict(os.environ)
    for key in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"):
        if not env.get(key):
            print(f"Chybí {key} (org secret) — databáze produktů nejsou dostupné.")
            return 1
    nanecisto = env.get("NANECISTO") == "true"
    if not nanecisto and not (env.get("RESEND_API_KEY") and env.get("EMAIL_ODESILATEL")):
        print("RESEND_API_KEY / EMAIL_ODESILATEL nejsou nastavené — upomínky se neposílají a nic se "
              "nezapisuje (vývojový režim jako u přihlášení).")
        return 0
    nyni = int(time.time())
    selhalo = 0
    rozesilka = {}
    for repo in produkty(env):
        try:
            smazano = promaz_navrhy_ai(repo, env, nyni, d1=d1)
            if smazano:
                print(f"{repo}: nahlášené návrhy AI starší 12 měsíců smazané ({smazano})")
        except Exception:  # noqa: BLE001 — the mails below do not wait for it; tomorrow again
            selhalo += 1
            print(f"{repo}: mazání starých nahlášených návrhů AI selhalo")
        try:
            souhrn = zpracuj(repo, env, nyni, nacti_barvu=email_obal.nacti_barvu, nacti_zmenu=nacti_zmenu)
        except Exception as e:  # noqa: BLE001 — one product's trouble must not stop the others
            selhalo += 1
            rozesilka[repo] = {"den": den_v_cesku(nyni).isoformat(), "chyba": "selhalo"}
            print(f"{repo}: selhalo — {str(e)[:300]}")
            continue
        if "rozesilka" in souhrn:
            rozesilka[repo] = souhrn.pop("rozesilka")
        selhalo += int(souhrn.get("chyby") or 0)
        print(f"{repo}: {'nanečisto ' if nanecisto else ''}{json.dumps(souhrn, ensure_ascii=False)}")
    zapis_rozesilku(env, rozesilka)
    return 1 if selhalo else 0


def zapis_rozesilku(env: dict, rozesilka: dict) -> None:
    """The rollout record for the workflow to encrypt and store (numbers,
    days, document names — never an address). Not on a dry run."""
    cesta = env.get("ROZESILKA_SOUBOR")
    if not cesta or env.get("NANECISTO") == "true":
        return
    Path(cesta).parent.mkdir(parents=True, exist_ok=True)
    Path(cesta).write_text(json.dumps({"rozesilka": rozesilka}, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
