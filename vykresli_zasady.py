"""Render the legal pack from the manifest: privacy policy, terms of service,
data processing agreement, withdrawal form, record of processing, incident
procedure.

The clauses live HERE, as frozen templates, and the manifest only fills the
slots. That is the whole legal design of the template: the builder edits
data-manifest.json, never the legal text, so a product can only ever say
what its manifest declares. kontrola_manifestu.py regenerates every file and
fails CI on any difference — a hand-edited document is treated as drift,
not as an improvement.

Text status: version 2.0 = the 19. 9. 2026 legal review (see the SimteGen
plan memory): consumer withdrawal (§ 1829, § 1834, § 1837 a), B2B/B2C liability
split, Data Act portability, art. 21 objection, transfers outside the EU,
art. 28 (4) sub-processors, art. 30 (2) processor record, controller /
processor roles in the incident procedure. Empty identity slots render as
red "(doplnit …)" — a document with them is not publishable, and the
reviewer should see that at a glance.

Deterministic on purpose (no timestamps, stable ordering): the CI
comparison is a plain string equality. Stdlib only.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

MANIFEST = Path("data-manifest.json")
WEB = Path("web")
ZASADY = WEB / "zasady.html"
PODMINKY = WEB / "podminky.html"
DPA = WEB / "zpracovatelska-smlouva.html"
ODSTOUPENI = WEB / "odstoupeni-formular.html"
SMAZANI = WEB / "smazani-uctu.html"
PRIVACY = WEB / "privacy.html"
TERMS = WEB / "terms.html"
INDEX = WEB / "index.html"
ZAZNAM = Path("ZAZNAM_O_ZPRACOVANI.md")
# The template's own source attribution (functions/api/_middleware.js). The
# policy says so whenever the product carries the migration — written by the
# template, so no product forgets to.
ZDROJE_MIGRACE = Path("db") / "migrace" / "0910_zdroje.sql"
# How far people get before they have an account, counted (0986, the same
# middleware). The migration alone turns on both the counting and its row in
# the policy: no table, nothing counted — so neither can be published first.
KROKY_MIGRACE = Path("db") / "migrace" / "0986_registrace.sql"
# Script errors counted anonymously (P9, functions/api/chyba-stranky.js).
CHYBY_MIGRACE = Path("db") / "migrace" / "0930_chyby_stranek.sql"
# Why customers leave, counted (batch D2, functions/api/odchod.js).
ODCHODY_MIGRACE = Path("db") / "migrace" / "0960_odchody.sql"
# The trial a deleted account already used (functions/api/ucet/smazat.js).
ZKUSEBNI_MIGRACE = Path("db") / "migrace" / "0970_zkusebni_po_smazani.sql"
POSTUP = Path("POSTUP_PRI_INCIDENTU.md")

_HLAVICKA = "GENEROVANÝ SOUBOR — neupravuj ručně. Zdroj: data-manifest.json, generátor: vykresli_zasady.py."

_STYL = """    body { font-family: system-ui, sans-serif; max-width: 40rem; margin: 2rem auto; padding: 0 1rem; line-height: 1.6; }
    table { border-collapse: collapse; width: 100%; }
    th, td { text-align: left; padding: 0.4rem 0.6rem; border-bottom: 1px solid #ccc; vertical-align: top; }
    h2 { margin-top: 1.6rem; }
    .doplnit { background: #ffe8e8; border-bottom: 2px solid #c00; padding: 0 0.2rem; font-weight: 600; }
    .meta { font-size: 0.9rem; color: #555; }
    .spotrebitel { border-left: 3px solid #2b6cb0; background: #eef5fb; padding: 0.6rem 0.9rem; }
    .formular { border: 1px solid #999; padding: 1rem 1.2rem; }"""

# The part of the terms about the language versions (čl. 1, podminky 2.12).
_JAZYKY = "jazyky"

# The legal text's own version and effective date. The clauses live in this
# file, so their version belongs to the template, not to a product: a
# manifest's old "verze_dokumentu"/"ucinnost_od" (Kusovník carried "2.0"
# and an empty date) would otherwise stamp new clauses with a stale version
# or a red "(doplnit …)".
#
# Every versioned document has its own version, moved only by its own
# wording (the directors' decision of 9. 12. 2026): the texts changed
# between 2.–8. 12. 2026 (the AI helper) while every page kept saying
# "2.1 · 24. 11. 2026", and the firm's lawyer read that as the page lying
# about its own date. A row of VERZE_DOKUMENTU = (version, the template's
# date, kind, otisk_dokumentu()[, why]). A change of a document's wording
# without a new row fails tests/test_zasady_pravnik.py, which prints the
# row to add — already as "vecna":
#   "vecna"    — a substantive change: the terms and the policy promise
#                30 days' notice, so a product that already showed an
#                earlier version becomes bound on the day of publication
#                + _lhuta() days, 38 (and shows that date from the day it publishes);
#   "redakcni" — wording, a correction, a translation, a change of code
#                only: in force at once — and only with its reason as the
#                fifth item (the test wants it), because nothing else
#                checks the kind and "redakcni" is the one that skips the
#                notice (the review of #417).
# Known: the fingerprint also covers code literals the renderers pass
# around (a document's own name, a regular expression) — such a change
# moves the version as "redakcni" with that reason; the safe direction.
# The date a product shows is its own (pravni_vydani in its manifest,
# stamped by SimteGen when it runs the generator over the product — see
# vydani()): a product that gets a refresh a week later must not claim the
# text was in force a week before it was published. The template's date
# shows only where nothing has been stamped yet (the template's own sample,
# an older product before its next refresh). Rows are history: never edit
# an old one; the old text is regenerated from git by its fingerprint.
#   2.2 = the state of 9. 12. 2026 (the AI helper, texts D/E/F; browser
#         storage item by item; English processors from ucel_en).
#   2.3 = the corrections of 9. 12. 2026 after the review: the template's
#         own draft keys, a version per document, the deletion page dated.
#   2.4 = the notice of 10. 12. 2026 (N3): the page links the previous
#         wording and the day it holds until; the policy names the
#         notice e-mail among what upominky remembers. Editorial: how a
#         notice is sent changes no right, and the sentence reaches a
#         product by the refresh, not by the template's text.
# A substantive row of a document with notice (_S_OZNAMENIM) carries the
# summary of what changes, written by the change's author: the e-mail and
# the bar show it (the review of #419, 5) and CI refuses a notice without
# it (zmena_textu). A tuple of parts {"cs", "en", "cast"}: "cast" names
# the passage of the page the part describes (_CASTI) and the part is told
# only to a product whose own text in that passage is new or changed
# (vydani: the product's previous page against its new one, the parts in
# the stamp's "casti") — "the terms set the AI rules" is untrue where the
# product showed them already, "the policy now lists every browser item"
# where it listed them under 2.1 (the review of #419, C). A part without
# "cast" is about the whole document: told to every product whose text
# changed, also where it changed outside every passage of _CASTI (vydani,
# _o_celem) — such a change is never editorial. A product whose text
# changed only outside every part, with no row about the whole document,
# gets the change as editorial (the directors' decision, review of #419,
# round 5, B2) and the owner hears of it (pravni_rozdil_mimo_casti). All parts a product gets since its
# "drive" together fit _ZMENA_MAX (CI).
VERZE_DOKUMENTU = {
    "zasady": (("2.2", "9. 12. 2026", "vecna", "b110fd9ae3f2a224ecf8a811a812c8ad412b10650205db05e2715d11c0845b1b",
                ({"cast": "uloziste",
                  "cs": "Zásady nově vyjmenovávají každou položku, kterou si aplikace ukládá ve vašem prohlížeči.",
                  "en": "The policy now lists every item the app keeps in your browser."},
                 {"cast": "ai",
                  "cs": "Zásady nově popisují pomocníka AI: zpracovatele AWS (servery v EU) a Cloudflare (USA); "
                        "případný přístup z USA u obou chrání EU–US Data Privacy Framework a smluvní doložky SCC; "
                        "obsah neukládáme ani nepoužíváme k trénování, nahlášený návrh uchováme 12 měsíců.",
                  "en": "The policy now describes the AI assistant: processors AWS (EU servers) and Cloudflare "
                        "(USA); any access from the USA to either is covered by the EU–US Data Privacy Framework "
                        "and SCCs; content is neither stored nor used for training; a reported suggestion is kept "
                        "12 months."},
                 {"cast": "foto",
                  "cs": "Zásady nově uvádějí, že snímek z fotky či videa zmenšíme, odstraníme z něj místo a čas "
                        "pořízení, neuložíme ho a osoby na něm model nepopisuje.",
                  "en": "The policy now states that a photo or video image is downscaled, stripped of where and "
                        "when it was taken and not stored; the model does not describe people in it."})),
               ("2.3", "9. 12. 2026", "redakcni", "81d2fc8c35bf1c195c153f8e26cbbe4aba86f558240cdcf29354cb639af0df8e",
                "jmenuje skutečné klíče konceptů, které simtegen.js psal už od 7. 11. 2026 — doplněný popis "
                "skutečnosti, zpracování ani práva se nemění"),
               ("2.4", "10. 12. 2026", "redakcni", "a71674fed4c0f86af19a91b864d908473e3a48fcefd340681800c7ea4ed4e165",
                "řádek s verzí odkazuje na předchozí znění; věta o e-mailu oznámení popisuje, jak se oznámení "
                "posílá (jednou na účet), a do produktu ji přináší obnova šablony, ne text šablony — práva ani "
                "zpracování se nemění (revize #419, kolo 4, b)"),
               ("2.5", "11. 12. 2026", "redakcni", "aefb92c141f57ac02de5fa12f27ad6cf8ed99ff0118e7877325f46509f8f947e",
                "jen anglický překlad účelu služby Resend pro chvíli, kdy obnova šablony doplní do manifestu "
                "produktu potvrzení odstoupení od smlouvy (§ 1830a OZ) — český účel a řádek o odstoupení "
                "přináší manifest produktu, text zásad šablony se nemění"),
               ("2.6", "13. 12. 2026", "vecna", "4d27aa8d27aaffbf7b13f1aab9840f755b7108260a3b6b848f7a9eebefa11765",
                ({"cast": "namitka",
                  "cs": "Právo vznést námitku se nově výslovně týká každého zpracování založeného na našem "
                        "oprávněném zájmu, nejen provozních a bezpečnostních záznamů; platí hned.",
                  "en": "The right to object now expressly covers any processing based on our legitimate "
                        "interest, not only operational and security records; it applies right away."},)),
               ("2.7", "16. 12. 2026", "redakcni", "f791cad7482d1a57566a2e4fd0412c604c454f6d8921477437785f33f0e95aee",
                "věta o tom, co zůstává po smazání účtu, vyjmenovává totéž co tabulka účelů a dob v týchž zásadách "
                "(doklady, kopie potvrzení odstoupení, otisk e-mailu kvůli zkušební době, komunikace s podporou) — "
                "dřív uváděla jen doklady; doby, zpracování ani práva se nemění. Věta u řádku s verzí jen říká, od "
                "kdy popis tlačítka odstoupení platí, když změna zásad teprve čeká"),
               # Editorial: the paragraph shows only at a product that newly
               # sells in Google Play while its policy waits for another
               # change, and says from when the Play part holds — what the
               # lawyer decided 18. 12. 2026 (_PLAY_BEZ_LHUTY). Elsewhere the
               # text is the same; the Play notice itself is the product's
               # (vydani, play_novy), not this row's.
               ("2.8", "18. 12. 2026", "redakcni", "5b98b7802bc2a29573a800d0e5aa932cba86ee64357f612cb488caf86bdfcc40",
                "věta pod řádkem verze jen u produktu, který nově prodává v Google Play, dokud zásady čekají na "
                "den jiné změny: zpracování k nákupu přes Google Play probíhá podle zásad od jejich zveřejnění "
                "(advokát 18. 12. 2026); jinde se text nemění, zpracování ani práva se nemění"),
               # Editorial on the same answer of the lawyer (18. 12. 2026),
               # which the firm's lawyer applied to build 32 (20. 12.):
               # Google, listed among our processors, is a recipient of
               # purchase data and an independent controller — the same
               # company receiving the same data, now named for what it is;
               # the Play notice (_PLAY_ZMENA) said "Google as a recipient"
               # already. The paragraph lists what play_nakupy.js has done
               # since 19. 11. 2026 (a voided purchase and until when its
               # access was ended, column vraceno, included)
               # and the English page stops saying "only": a description
               # catching up with the code, as in 2.3 and 2.7 — no new data,
               # no new recipient, no right taken. The sentence on where the
               # processors are based names those outside the USA (AWS EMEA
               # SARL, Luxembourg — the AI section said so all along).
               # Unsure? The PR asks the owner; a "vecna" would need a part
               # and a summary told to Pneusklad and Kusovník.
               ("2.9", "20. 12. 2026", "redakcni", "251e81529c14da9a7c90cb9adb2e56ea5bdbf3f7f62aae0b10ed5fa87a01905a",
                "Google u nákupu přes Google Play není v seznamu zpracovatelů, ale v samostatném odstavci jako "
                "příjemce údajů o nákupu a samostatný správce (advokát 18. 12. 2026; tak to už říkalo oznámení části "
                "Play); odstavec česky i anglicky vyjmenovává, co kód s Googlem vyměňuje a ukládá od 19. 11. 2026 "
                "(doklad o nákupu, produkt, konec období, stav, čas ověření, zrušení nákupu Googlem — vrácení "
                "peněz či chargeback — a do kdy jsme kvůli tomu ukončili přístup, důvod zrušení jen jako souhrnný "
                "počet) — anglická verze dřív psala, že se dozvídáme "
                "jen o existenci nákupu; věta o sídle zpracovatelů jmenuje ty mimo USA (AWS EMEA SARL, Lucembursko, "
                "jak už říká oddíl Pomocník AI). Zpracování, údaje, příjemci ani práva se nemění"),
               # Editorial: who sells the subscription is a fact of the
               # contract, and the terms tell it with their own notice
               # (podminky 2.10). The policy only names the seller beside the
               # recipient: Google gets the same data for the same purpose,
               # before the day and after it an independent controller. The
               # sentence is dated, so it is true from its publication on and
               # a running notice of the policy goes on untouched (_OZNAMENO).
               ("2.10", "22. 12. 2026", "redakcni", "8424c10318f496b49ad764a6e6cf6b6f06bb7ebf1aa85f5490ecd5e554e22d9f",
                "odstavec o nákupu přes Google Play uvádí s daty, kdo předplatné prodává: do 28. 2. 2027 v EHP "
                "a ve Spojeném království Google Commerce Limited, od 1. 3. 2027 my (podmínky 2.10); "
                "Google zůstává příjemcem týchž údajů a samostatným správcem — zpracování, údaje, příjemci ani práva se nemění"),
               # In force from its publication (_BEZ_LHUTY), also under a
               # notice that waits for its day (_HNED_POD_CEKAJICI): the
               # summary says so itself.
               ("2.11", "24. 12. 2026", "vecna", "b482b46ae760e5bee000c8df4e49087915595c748e7ff79c55344d9d16ac9ea2",
                ({"cast": "schranka",
                  "cs": "Zásady nově popisují e-maily na podporu: schránku u Resendu, šifrovanou kopii u GitHubu, uložení "
                        "u právních nároků až 3 roky a že je první čte asistent s umělou inteligencí; platí od "
                        "zveřejnění.",
                  "en": "The policy now covers e-mails to support: our Resend mailbox, an encrypted copy at GitHub, "
                        "storage up to 3 years for legal claims, and an AI assistant reading them first; it applies "
                        "from publication."},)),
               # A new row of the table, and still no notice — by this one
               # decision, for this one change: the lawyer (29. 12. 2026) let
               # the counting run from the publication, with neither the 38
               # days nor an e-mail. The policy promises both only for a
               # substantial change; this one concerns people who have no
               # account yet, and only totals are kept. "redakcni" is the
               # kind that announces nothing and leaves a waiting notice its
               # day and words. No precedent: the next new purpose needs a
               # decision of its own.
               ("2.12", "29. 12. 2026", "redakcni", "bfdfa9d564630a53eb8298d817cc274191d16b675138bbab745e7234e2f3faf9",
                "nový řádek o měření kroků registrace (jen souhrnné počty bez vazby na osobu). Zákazníkům se neoznamuje "
                "a platí od zveřejnění — rozhodl advokát 29. 12. 2026 jen pro tuhle změnu: týká se zájemců, kteří ještě "
                "účet nemají, a zásady slibují oznámení předem jen u podstatné změny. Právo vznést námitku se nemění, "
                "počty nejde přiřadit osobě")),
    "podminky": (("2.2", "9. 12. 2026", "vecna", "718bf5ac276a40f70df1ddaaf5a4317ccfdfb0667d81d77eb62e9b7e2e5ceece",
                  ({"cast": "ai",
                    "cs": "Podmínky nově upravují pomocníka AI: návrh zkontrolujete, za uložené údaje "
                          "odpovídáte vy; podnikatelům neručíme za škodu ani ušlý zisk z nezkontrolovaného návrhu "
                          "(kromě úmyslu a hrubé nedbalosti); nevkládáte údaje bez oprávnění ani citlivé "
                          "(čl. 9 GDPR); limit akcí měníme s oznámením 30 dní předem, při hrozbě zneužití či "
                          "přetížení pomocníka dočasně omezíme.",
                    "en": "The terms now cover the AI assistant: you check suggestions and answer for saved data; "
                          "no liability to businesses for damage or lost profit from unchecked suggestions (save "
                          "intent or gross negligence); no data you lack rights to, no sensitive data (Art. 9 "
                          "GDPR); action limits change on 30 days' notice, with temporary limits on threatened "
                          "abuse or overload."},
                   {"cast": "foto",
                    "cs": "Podmínky nově upravují fotky a videa: jen věci a dokumenty, ne osoby, doklady "
                          "totožnosti, poznávací značky, platební karty ani zdravotní záznamy; za údaje jiných "
                          "osob na snímku odpovídáte vy; snímky se počítají do limitu.",
                    "en": "The terms now cover photos and videos: only items and documents, not people, identity "
                          "documents, licence plates, payment cards or medical records; you answer for other "
                          "people's data in an image; images count to the limit."})),
                 ("2.3", "9. 12. 2026", "redakcni", "2b8e7cb595de4c36f6280b4a6b7e0b513e3f1dc75b5922b9d12ccc84263a971e",
                  "jen kód: řádek s verzí se počítá pro každý dokument zvlášť, text podmínek beze změny"),
                 ("2.4", "10. 12. 2026", "redakcni", "02e472b4b2a92ce0092ad403924e3b579d81a40f381be4558c0d9ed988600fc8",
                  "řádek s verzí odkazuje na předchozí znění a uvádí den, do kterého platí — plní slib "
                  "oznámení, který podmínky už dávají; povinnosti ani práva se nemění"),
                 ("2.5", "11. 12. 2026", "vecna", "0b7c068cd8c38a71c3658514a01f9b7c570d1c0d246b050bb9299b70cd2eb4d5",
                  ({"cast": "odstoupeni",
                    "cs": "Nově tlačítko „Odstoupit od smlouvy“ v aplikaci (platí hned), potvrdíme "
                          "e-mailem. Právo odstoupit zaniká až úplným poskytnutím služby; "
                          "začala-li na vaši žádost ve lhůtě, platíte poměrnou část.",
                    "en": "New: a “Withdraw from contract here” button in the app, usable now, confirmed by "
                          "e-mail. The right of withdrawal ends once the service is fully provided; if "
                          "started at your request, you pay pro rata."},)),
                 ("2.6", "13. 12. 2026", "redakcni", "23cf4d42296b915091f39cac08ee17ef55ab8bcad4fb121080b5e733d1a8db94",
                  "hlavička neuvádí DIČ, ale „Nejsme plátci DPH“ (daňový poradce 13. 12. 2026: DIČ k dani "
                  "z příjmů není aktivní DIČ pro DPH) — údaj o poskytovateli, povinnosti ani práva se nemění"),
                 # Editorial only because the words now say what the code has done
                 # since 13. 12. 2026 (functions/api/ucet/smazat.js: a warning,
                 # then the deletion) and nothing is taken from the customer: the
                 # old sentence denied them a right they have, and that deleting
                 # the account does not cancel the subscription both say. A
                 # change of what the code does, or of what the customer may or
                 # must do, is "vecna" — do not copy this row's kind for one.
                 ("2.7", "16. 12. 2026", "redakcni", "0511da4da51c028a7f1f84c2d9c62afad193eb77b6a2f23e71f9a52689cbf696",
                  "oprava údaje u předplatného z Google Play: účet lze smazat i s běžícím předplatným (aplikace "
                  "upozorní a po potvrzení smaže) — totéž už podmínky říkaly obecně („účet lze kdykoli smazat“) "
                  "a právo na výmaz dává zákon (čl. 17 GDPR); že smazání předplatné nezruší, se nemění"),
                 # Two changes, both only for a product with the Play module
                 # (elsewhere not a word of the terms changes):
                 # - čl. 3: the sentence that the Play provision applies only
                 #   to a subscription bought through Google Play — the
                 #   lawyer's "čisté a dostatečné řešení" (18. 12. 2026) of
                 #   keeping it off the contracts paid by invoice; editorial
                 #   by itself (the provision was about buying in the app),
                 #   it rides with this row;
                 # - čl. 9 (_ukonceni_cs, part "ukonceni_play"): how a Google
                 #   Play subscription ends — cancelling it in Google Play,
                 #   the paid period runs out, deleting the account does not
                 #   cancel it. The firm's lawyer read the old "at any time
                 #   without penalty by deleting the account" against čl. 3
                 #   as payments without performance (GateLog build 32, task
                 #   11). Substantive: it narrows what čl. 9 said a customer
                 #   gets by deleting, so a product that sells in Play
                 #   already is told with the full term (not _BEZ_LHUTY —
                 #   the directors, 19. 12. 2026). A product that adds Play
                 #   now gets the article with the Play part, in force from
                 #   publication (_PLAY_BEZ_LHUTY): main's text has no Play,
                 #   so the comparison finds no change of this passage.
                 # The paragraph under the version line shows only with a new
                 # Play purchase under a waiting notice (_play_uz_ted).
                 ("2.8", "18. 12. 2026", "vecna", "28381dbcb2dc3a92c31dd23c3337ecdf4ed0eb6ade11cf07ff0b3b8ae8a6c508",
                  ({"cast": "ukonceni_play",
                    "cs": "Článek 9 nově říká, jak končí předplatné koupené přes Google Play: zrušením "
                          "v Google Play kdykoli a bez sankce, zaplacené období doběhne; smazání účtu ho nezruší "
                          "(jak už stálo v článku 3) a aplikace na to předem upozorní. U účtů placených "
                          "na fakturu se nic nemění.",
                    "en": "Article 9 now says how a subscription bought through Google Play ends: by cancelling "
                          "it in Google Play at any time without penalty, the paid period runs to its end; "
                          "deleting the account does not cancel it (as article 3 already said) and the app warns "
                          "of this first. Nothing changes for accounts paid by invoice."},)),
                 # Only for a product with the Play module (elsewhere not a
                 # word changes): čl. 1 said "uses it in their browser,
                 # installs nothing" of a service its čl. 3, 4 and 9 sell as
                 # an Android app from Google Play (the firm's lawyer, build
                 # 32, task 16). Now it names that channel and what it needs
                 # (§ 1820 obč. zák., functionality and compatibility). A
                 # wrong statement about a channel the terms already governed,
                 # corrected as in 2.7: no duty added, no right taken, the
                 # browser stays enough. A product that adds Play gets it with
                 # the Play part (_PLAY_BEZ_LHUTY); one with a waiting notice
                 # (2.8 of Pneusklad and Kusovník) carries it under that
                 # notice's version (_OZNAMENO).
                 ("2.9", "21. 12. 2026", "redakcni", "a1ec0e1368e69f164464ba81bb76da3876fcb813916bf96ad4edb4e729b8117c",
                  "jen u produktu s modulem Play: čl. 1 už netvrdí, že se se službou nic neinstaluje, ale uvádí i "
                  "aplikaci pro Android z Google Play, kterou podmínky (čl. 3, 4, 9) už upravovaly, a co k ní je "
                  "potřeba (zařízení s Androidem s přístupem do Google Play, připojení k internetu) — oprava popisu "
                  "existujícího kanálu, prohlížeč dál stačí; povinnosti ani práva se nemění"),
                 # Google Play becomes an online marketplace in the EEA and
                 # the UK from 1. 3. 2027: the developer, not Google Commerce Limited, is
                 # the seller (support.google.com/googleplay/
                 # android-developer/answer/7645364). Čl. 3 (who the contract
                 # is with; price, tax and receipt), čl. 4 (withdrawal with
                 # us, the whole amount back as before) and čl. 5 (who answers
                 # for defects). Substantive — the other party of a contract
                 # changes — and bound to that day (_PEVNY_DEN). The new
                 # sentences carry the date in their own words, because a NEW
                 # product, or one that adds Play, shows this text from its
                 # first day (vydani): undated, it would name us as the seller
                 # before we are. Only a product with the Play module; for any
                 # other not a word changes.
                 ("2.10", "22. 12. 2026", "vecna", "222b71142582d0bcf3c60358f907053ed5c7b4361cfc7505d10e7c696734b01e",
                  ({"cast": "prodejce_play",
                    "cs": "U předplatného koupeného přes Google Play uzavíráte od 1. 3. 2027 (u dříve koupeného od "
                          "prvního obnovení) smlouvu přímo s námi, ne s Googlem; ten jen zpracuje platbu, odvede "
                          "případnou DPH a vystaví doklad. Za službu, vady i odstoupení (vrátíme celou částku) odpovídáme my. Účtů na fakturu se to netýká.",
                    "en": "From 1 March 2027 (bought earlier: from its first renewal) your contract for a Google "
                          "Play subscription is with us, not Google, which only handles payment, any VAT and "
                          "the receipt. We answer for service, defects and withdrawal (full refund). Invoiced accounts: no change."},)),
                 # Čl. 5 said "only we, not Google" from 1. 3. 2027 for every
                 # subscription, while čl. 3 and the notice of 2.10 give one
                 # bought by 28. 2. 2027 its first renewal: the two articles
                 # now say the same day. Editorial on the lawyer's word
                 # (24. 12. 2026): a wording that is not in force yet, no
                 # right changes. It joins the waiting notice of 2.10
                 # (_OZNAMENO): its day, its previous wording, no new e-mail.
                 ("2.11", "24. 12. 2026", "redakcni", "a8ef02f756cff82949327eda4d5628df061d931f84d356019047a802b08adc6c",
                  "jen u produktu s modulem Play: čl. 5 u předplatného koupeného do 28. 2. 2027 uvádí stejný den "
                  "jako čl. 3 a oznámení verze 2.10 — první obnovení po tomto dni; sladění znění, které ještě "
                  "neplatí (advokát 24. 12. 2026), povinnosti ani práva se nemění"),
                 # Čl. 1: the coming German and Polish versions are for
                 # businesses only, in the lawyer's words (29. 12. 2026) and
                 # in every product, also before it speaks them. Substantive:
                 # it narrows who may use the service. The live products'
                 # notice of 2.10 waits for 1. 3. 2027 and this one takes its
                 # day over (vydani: never earlier than a day announced) as
                 # long as it is stamped by 22. 1. 2027; a later stamp moves
                 # the Google Play change with it. No row of _PEVNY_DEN: by
                 # itself the change is bound to no day. The e-mail goes
                 # again, to every account: 2.10 did not tell this.
                 ("2.12", "29. 12. 2026", "vecna", "5293b10de95bacf5e9a38e6ee38e10219189f06fe6a1075f76f471e527e548ad",
                  ({"cast": _JAZYKY,
                    "cs": "Článek 1 nově vyhrazuje německou a polskou verzi (ne českou a anglickou) jen podnikatelům.",
                    "en": "Article 1 now limits the German and Polish versions (not Czech or English) to businesses."},))),
    "dpa": (("2.2", "9. 12. 2026", "vecna", "ca35f108c92aa952b0deff53ee399363852da19beec4bd78bacb55631e590a74",
             ({"cast": "ai",
               "cs": "Smlouva nově stanoví, že pomocník AI zpracuje jen text vložený uživatelem a jen k návrhu, "
                     "text neukládá a nahlášený návrh uchováme 12 měsíců; správce do něj nevkládá údaje podle "
                     "čl. 9 a 10 GDPR.",
               "en": "The agreement now states that the AI assistant processes only text a user enters and only "
                     "for a suggestion, does not store it and a reported suggestion is kept 12 months; the "
                     "controller enters no data under Art. 9 and 10 GDPR."},
              {"cast": "foto",
               "cs": "Smlouva nově stanoví, že nahrání snímku je pokyn ke zpracování; z fotek a videí "
                     "odstraníme metadata, zmenšíme je a neuchováme, z videa předáme nejvýš 8 snímků bez zvuku, "
                     "při nahlášení uchováme návrh a poznámku, nikdy snímek; podobizny osob nezpracováváme a správce "
                     "zajistí, že uživatelé nahrají jen potřebné snímky bez údajů podle čl. 9 a 10 GDPR.",
               "en": "The agreement now states that uploading an image is an instruction to process it; images "
                     "are stripped of metadata, downscaled and not kept, a video yields at most 8 silent frames, "
                     "a report keeps the suggestion and note, never the image; likenesses are not processed; the "
                     "controller ensures users upload only needed images, free of Art. 9 and 10 GDPR data."})),
            ("2.3", "9. 12. 2026", "redakcni", "8b55a5281d8f55e3ca844050e120920f1c37e40a2d4ecf958b04a5e962aa21b3",
             "jen kód: umístění zpracovatele se hledá po celých slovech (EU není v EUR), text smlouvy beze "
             "změny"),
            ("2.4", "10. 12. 2026", "redakcni", "2fe9dddb2939105137c86d6517fe69527fc46694a0a45c5a80eb818b55acb8fa",
             "řádek s verzí odkazuje na předchozí znění a uvádí den, do kterého platí — plní slib "
             "oznámení ze smlouvy; povinnosti ani práva se nemění"),
            ("2.5", "11. 12. 2026", "redakcni", "55e38b6f9f80972612b8abe4c05244fa640e5bb182a6f70657234a18b7d114f3",
             "jen anglický překlad účelu služby Resend pro chvíli, kdy obnova šablony doplní do manifestu "
             "produktu potvrzení odstoupení od smlouvy (§ 1830a OZ) — text smlouvy šablony se nemění"),
            ("2.6", "13. 12. 2026", "redakcni", "143dd3e7c2a7dbcf822c05eb71655789e0b046e27c053146b071e44475375678",
             "jen kód hlavičky poskytovatele (DIČ se nikde neuvádí, daňový poradce 13. 12. 2026); smlouva DIČ "
             "neuváděla a její text se nemění"),
            # Editorial on the lawyer's word (18. 12. 2026): Google Play is
            # not our processor for the customer — the purchase is the
            # customer's own account, where we are the controller — so it
            # leaves čl. 6 (_NE_V_DPA). Only a product with the Play module
            # had the line; removing a processor that never processed the
            # customer's data takes nothing from anyone and adds no duty.
            ("2.7", "18. 12. 2026", "redakcni", "c37ce327b529b948f73bdcbc69b3e4e638b33eda917da7905be3e0bcd372e8e1",
             "Google Play není v čl. 6 mezi dalšími zpracovateli (advokát 18. 12. 2026: nákup je účet zákazníka "
             "u nás, kde jsme správce, ne zpracovatel zákazníka); řádek měly jen produkty s modulem Play, "
             "zpracování ani práva se nemění"),
            ("2.8", "20. 12. 2026", "redakcni", "64aed27328a4ed0a87ace276a86c2f4b2a76adb1b1b5eddeec5706a566a4de89",
             "jen kód: z anglických účelů zpracovatelů šablony zmizel Google Play, který smlouva od verze 2.7 "
             "neuvádí a nikde se už jako zpracovatel nevypisuje (zásady 2.9) — text smlouvy se nemění")),
    "smazani": (("2.3", "9. 12. 2026", "redakcni", "48dcd4a4a5b87438d1c5ea33dfd80ecb21336ba25047ded7c357319be2d72f9e",
                 "první verze s řádkem verze; postup smazání beze změny"),
                ("2.4", "10. 12. 2026", "redakcni", "815ec720ab9b97ccaa243b63bcdf440dfa7e6b3434e5dc2c2f63368e3374a061",
                 "jen kód řádku s verzí (odkaz na předchozí znění má jen zásady, podmínky a smlouva); stránka "
                 "beze změny"),
                ("2.5", "13. 12. 2026", "redakcni", "e13e97003267b747adb17947784ee60c9ed41f00ac717230d3ef5fc0a3e0483d",
                 "jen kód řádku s verzí (změna platná od zveřejnění nese místo dne účinnosti zveřejnění verze; "
                 "smazání účtu ji nemá); stránka beze změny"),
                ("2.6", "16. 12. 2026", "redakcni", "8b3864e2d84143e5acfd77feb6431f55f7f7cf371676e2f2a0bbc9406c2430c5",
                 "co zůstává po smazání účtu říká stejnou větou jako zásady a jejich tabulka — dřív jen doklady; "
                 "co a jak dlouho uchováváme, se nemění. U předplatného z Google Play: účet lze smazat i za "
                 "jeho běhu, aplikace upozorní a po potvrzení smaže (tak to dělá už od 13. 12. 2026)"),
                # No notice binds this page or the record (_S_OZNAMENIM): the
                # policy 2.11 tells the customers.
                ("2.7", "24. 12. 2026", "vecna", "3ad3ea059f6c8b71b9cb608a96a72debf6ce422bfcbb01186d5a090d6e140a95",
                 "komunikace s podporou: nejvýš 12 měsíců, ve firemní schránce u právních nároků nejdéle 3 roky; "
                 "e-maily na podporu ani jejich šifrovaná kopie u GitHubu se smazáním účtu samy nemažou — stejně jako "
                 "zásady 2.11 (advokát 24. 12. 2026)"),
                ("2.8", "29. 12. 2026", "redakcni", "bedc213af7e3fcb82fffff01e98f7a9f3c9673fe317f116b4ba2ad964d5feef5",
                 "jen kód: tabulka účelů v zásadách má nový řádek o souhrnných počtech kroků registrace, text téhle "
                 "stránky se nemění")),
    "zaznam": (("2.2", "9. 12. 2026", "vecna", "8df0733980a13b0094a888fb8a37ce9aafa0f99206109720b46a1e3b09e93c0c"),
               ("2.3", "9. 12. 2026", "redakcni", "aed6d3729d8001db12a02aa7a675bbdcc027847287a100359e1abac916c6970d",
                "jen kód: řádek s verzí se počítá pro každý dokument zvlášť, záznam beze změny"),
               ("2.4", "20. 12. 2026", "redakcni", "daf584d5c1f0d95170171f58ca535cbf077dd7e8fc8e5a7af5319638c0998fd2",
                "Google u nákupu přes Google Play je v A.2 mezi příjemci jako samostatný správce, ne v A.3 a části B "
                "mezi zpracovateli (advokát 18. 12. 2026) — vlastní evidence správce, zpracování se nemění"),
               ("2.5", "24. 12. 2026", "vecna", "96b7f12232169e15d1fc6c8e0a98fbe2a13b2cf2fa4f00af49c893c91776df4c",
                "příjem pošty na adresu podpory: účel u Resendu, GitHubu (šifrovaná kopie) a Anthropicu, doba nejvýš "
                "12 měsíců a u právních nároků nejdéle 3 roky s jejich právním základem — stejně jako zásady 2.11 "
                "(advokát 24. 12. 2026)"),
               ("2.6", "29. 12. 2026", "vecna", "b7f4abe3744364e3c7d5ad619a06863f15d7d06eed46887fb538772d417780ac",
                "nový účel: měření kroků registrace, jen souhrnné počty bez vazby na osobu — stejně jako zásady 2.12 "
                "(advokát 29. 12. 2026)")),
}
# The renderers behind each document: its fingerprint covers them and
# everything they reach in this file (otisk_dokumentu).
_DOKUMENTY = {
    "zasady": ("vykresli_zasady", "vykresli_privacy"),
    "podminky": ("vykresli_podminky", "vykresli_terms", "vykresli_podminky_js"),
    "dpa": ("vykresli_dpa", "vykresli_dpa_en"),
    "smazani": ("vykresli_smazani",),
    "zaznam": ("vykresli_zaznam",),
}
# Texts D/E/F of the AI helper (approved by the lawyer 1. 12. 2026, photos
# 6. 12.): an account consents to them, so a change of their wording is a
# new SOUHLAS_VERZE in moduly/ai/ai.js and web/ai.js (CLAUDE.md) — every
# account then consents again. SOUHLAS_TEXTU pairs that consent version
# with the fingerprint of the texts; the test holds the three together.
_AI_TEXTY = ("_POMOCNIK_AI_CS", "_POMOCNIK_AI_EN", "_POMOCNIK_AI_PODMINKY_CS", "_POMOCNIK_AI_PODMINKY_EN",
             "_DPA_AI", "_DPA_AI_EN", "_FOTO_ZASADY_CS", "_FOTO_ZASADY_EN", "_FOTO_PODMINKY_CS",
             "_FOTO_PODMINKY_EN", "_FOTO_DPA_CS", "_FOTO_DPA_EN")
SOUHLAS_TEXTU = (("2026-12-06", "b18eb1eadc0e642934f0c36546d6930f37c0a0e5651bb9d5e7d9f86091c2f878"),)
# Out of every fingerprint: the version machinery itself (a new row would
# chase its own tail; the 2.1-era names are here so a fingerprint of an
# old revision is computed the same way), and the page's CSS and script,
# which carry no words a reader agrees to. _verze and _hned_verze give only
# a version's number and day, never a word.
_MIMO_OTISK = {"VERZE_DOKUMENTU", "SOUHLAS_TEXTU", "_verze", "_hned_verze", "_sedi_verze", "VERZE_TEXTU", "VERZE", "UCINNOST",
               "_STYL", "_APLIKACE_STYL", "_APLIKACE_BEZ_JS"}
_VYDANI = "pravni_vydani"
_OZNAMENI_DNI = 30  # the notice the terms (§ 10) and the policy promise
# The documents that notice binds: what the customer agrees to. The record
# of processing is our own register and the deletion page an instruction —
# their new wording holds from the day it is published.
_S_OZNAMENIM = ("zasady", "podminky", "dpa")
# The pages of each such document: the previous wording stays readable
# beside them as <stem>-<version>.html until (and after) the new one holds.
_STRANKY_OZNAMENI = {"zasady": (ZASADY, PRIVACY), "podminky": (PODMINKY, TERMS),
                     "dpa": (DPA, WEB / "data-processing-agreement.html")}
# What the app reads for its notice bar (simtegen.js), and the mark that the
# product's script can show it: without the mark a substantive change of
# the terms or the DPA stops (zastaveno, ZASTAVENO) — no notice, no change.
ZMENA_JSON = WEB / "pravni-zmena.json"
_ZNACKA_OZNAMENI = "pravni-zmena.json"


def _otisk(koreny, zdroj: str | None = None) -> str:
    """SHA-256 over every string literal reachable from `koreny` (top-level
    names of this file): their own literals and those of every top-level
    function and constant they name, transitively. Without docstrings, the
    messages printed to the console and _MIMO_OTISK. Each literal with its
    whitespace collapsed (a wrapped line or a double space in the HTML is
    not a new text), the list sorted (no dependence on how a given Python
    walks the tree — 3.11 on the mini PC, newer on the dev machine).

    All literals, not only words: "USA" → "EU" in _ZPRACOVATELE_SIDLO is a
    transfer to a third country, and a needless new version is the safe
    direction of error (the review of 9. 12. 2026). Literals, not rendered
    pages: a page shows only the branches its manifest turns on (AI,
    photos, Play, English), and a sample product would miss the others.
    Known limit: a change of LOGIC alone (a condition that now prints an
    existing sentence in another case) keeps the fingerprint — such a
    change needs its row added by hand, and the reviewer has to ask."""
    if zdroj is None:
        zdroj = Path(__file__).read_text(encoding="utf-8")
    strom = ast.parse(zdroj)
    jmena: dict[str, list[ast.AST]] = {}
    for uzel in strom.body:
        if isinstance(uzel, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            jmena.setdefault(uzel.name, []).append(uzel)
        elif isinstance(uzel, (ast.Assign, ast.AnnAssign)):
            for cil in (uzel.targets if isinstance(uzel, ast.Assign) else [uzel.target]):
                for pod in ast.walk(cil):
                    if isinstance(pod, ast.Name):
                        jmena.setdefault(pod.id, []).append(uzel)
    vynechat: set[int] = set()
    for uzel in ast.walk(strom):
        if isinstance(uzel, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and uzel.body:
            prvni = uzel.body[0]
            if isinstance(prvni, ast.Expr) and isinstance(prvni.value, ast.Constant):
                vynechat.add(id(prvni.value))
        if isinstance(uzel, ast.Call) and isinstance(uzel.func, ast.Name) and uzel.func.id == "print":
            vynechat.update(id(pod) for pod in ast.walk(uzel))
    videno: set[str] = set()
    fronta = [k for k in koreny if k not in _MIMO_OTISK]
    texty: list[str] = []
    while fronta:
        jmeno = fronta.pop()
        if jmeno in videno or jmeno not in jmena:
            continue
        videno.add(jmeno)
        for uzel in jmena[jmeno]:
            for pod in ast.walk(uzel):
                if isinstance(pod, ast.Name) and pod.id not in videno and pod.id not in _MIMO_OTISK:
                    fronta.append(pod.id)
                elif (isinstance(pod, ast.Constant) and isinstance(pod.value, str)
                      and id(pod) not in vynechat):
                    texty.append(" ".join(pod.value.split()))
    return hashlib.sha256("\x00".join(sorted(texty)).encode("utf-8")).hexdigest()


def otisk_dokumentu(dokument: str, zdroj: str | None = None) -> str:
    return _otisk(_DOKUMENTY[dokument], zdroj)


def otisk_ai(zdroj: str | None = None) -> str:
    return _otisk(_AI_TEXTY, zdroj)


def _datum_cs(iso: str) -> str:
    rok, mesic, den = (int(x) for x in iso.split("-"))
    return f"{den}. {mesic}. {rok}"


def _verze(manifest: dict, dokument: str) -> tuple[str, str]:
    """(version, effective date "D. M. RRRR") the page of `dokument` shows:
    the template's current version, dated by the product's own stamp when
    it matches that version — the product's own change under it (2.9.1) has
    its number there — else by the template's row (nothing stamped yet). A stamp for another version is stale — kontrola_manifestu
    (vydani_nesedi) fails CI on it, the page still renders."""
    verze, den = VERZE_DOKUMENTU[dokument][-1][:2]
    zaznam = manifest.get(_VYDANI) if isinstance(manifest.get(_VYDANI), dict) else {}
    zaznam = zaznam.get(dokument) if isinstance(zaznam.get(dokument), dict) else {}
    if _sedi_verze(zaznam.get("verze"), dokument) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(zaznam.get("od") or "")):
        verze, den = zaznam["verze"], _datum_cs(zaznam["od"])
    return verze, den


def vydani(manifest: dict, dnes, predchozi: dict | None = None, posun: dict | None = None,
           porovnej=None, drzet=(), mimo_casti: list | None = None, play_novy: bool = False,
           vlastni: dict | None = None) -> dict:
    """The product's pravni_vydani after publishing today, from what MAIN
    shows (`manifest` = main's manifest, `predchozi` = the versions main's
    pages show — z_main/verze_ze_stranek): a document whose stamp on main
    names the current version keeps it; any other gets today ("vydano")
    and an effective date "od" of today — or, for a substantive change
    ("vecna") of the policy, the terms or the DPA that main had already
    shown in an earlier version, today + _lhuta() days and "drive",
    the version the customers had: the notice (the previous wording beside
    the page, the bar in the app, the e-mail) is built from it. Never
    earlier than a date main already announced.

    Main, not the working tree (the review of #417, 9. 12. 2026): one run
    by hand without the stamp rewrote the pages to the current version,
    and the next stamped run read them as "nothing published before" —
    effective today instead of in 30 days. Main is what the customer was
    shown; a branch cannot change it. A product live before the stamps
    (9. 12. 2026) has none on main, but its pages said 2.1 — that is
    `predchozi`. A new product's main page is the template's sample at the
    current version (or none): it starts at once.

    After its day a notice is history: "drive" goes, the page stops
    pointing at the previous wording and main() removes it (the review of
    #419, 8). `posun` {document: ISO day}: SimteGen's later effective day
    for a notice whose e-mails did not all go out in time
    (pravni_rozesilka) — only later, never earlier, only while it waits
    (or is held). `drzet` (documents): notices main still shows with
    "drive" whose rollout SimteGen has not seen complete in time
    (manifest_pr.posun_tick, from main's state — the review of #419,
    round 4, V2): their "drive" stays in every stamp past the day, so a
    later posun can still give the customers their notice, and a newer
    version keeps pointing at the wording they have. What it cannot do:
    main's page says "effective from X" and is served as it is — without
    the posun PR merged, the new wording does take effect on X, without
    the e-mails. That is why the posun PR does not wait behind other PRs
    and the owner hears the day before.

    `porovnej(dokument, drive)` (porovnani): the product's own wording —
    None when its text did not change at all (then it is no substantive
    change for this product: nothing to announce, nothing stops, the new
    wording holds at once — the review of #419, C), else the optional parts
    (_CASTI) whose text is new; they go into the stamp's "casti" and pick
    the summary. Without it (a caller with no pages) every substantive row
    counts and no "casti" is written: all parts are told.

    A text that changed only outside every part (no part new) is editorial
    for the stamp: no "drive", effective at once (the review of #419, round
    5, B2 — the directors' decision). Live products carry such differences
    from older generators (English purposes of a processor that now follow
    the product's Czech one): read as substantive, they had no summary to
    tell and CI refused every build and bot PR. What keeps a real change
    out of that road is tests/test_pravni_zive.py — the live products'
    main pages against this generator, each such difference listed and
    justified — and SimteGen tells the owner of each one it meets
    (`mimo_casti` collects the documents; main() prints _MIMO_CASTI).

    `play_novy` (play_pridan): the branch adds the Google Play purchase
    main's manifest does not have — the product's own change, which the
    comparison above never sees. The policy and the terms then tell it,
    in force from their publication (_PLAY_BEZ_LHUTY, _s_play).

    `vlastni` (vlastni_proti_main): what the product's own manifest changes
    on this branch — each document it touches gets its own number, and a
    substantive change its own notice (_s_vlastni)."""
    from datetime import date, timedelta

    def nerecene(dokument: str, zaznam: dict, drive: str) -> tuple | None:
        """porovnej since `drive`, without the parts a waiting notice of
        main's told without naming them: the product's own change of its
        browser items or of a legitimate interest changes a passage too, but
        is told in `vlastni` (or was editorial), so "casti" does not have it.
        Read as untold, the next editorial version of the template sent the
        same summary again under a new day (the review of #524, 1). Untold is
        what the template changes against the page main shows now."""
        casti, rekli = porovnej(dokument, drive), zaznam.get("casti")
        if not casti or drive == zaznam.get("verze") or not isinstance(rekli, list):
            return casti
        ted = porovnej(dokument, str(zaznam["verze"])) or ()
        return tuple(c for c in casti if c in rekli or c in ted)

    stare = manifest.get(_VYDANI) if isinstance(manifest.get(_VYDANI), dict) else {}
    nove = {}
    for dokument, radky in VERZE_DOKUMENTU.items():
        zaznam = stare.get(dokument) if isinstance(stare.get(dokument), dict) else {}
        verze = radky[-1][0]
        platne_od = str(zaznam.get("od") or "")
        if not _DEN.fullmatch(platne_od):
            zaznam, platne_od = {}, ""
        if _sedi_verze(zaznam.get("verze"), dokument):
            nove[dokument] = dict(zaznam)
            if _OZNAMIT_DO in zaznam:
                # In force already (_BEZ_LHUTY): the notice is told until
                # its own day, then it is history like any other. No posun
                # — there is no later day to move a change already in force
                # to — and no hold (manifest_pr.posun_tick skips it). The
                # mark _OD_ZVEREJNENI stays: the page keeps saying "from the
                # publication of this version" for as long as the version
                # stands (the review of #447, round 2).
                konec = str(zaznam.get(_OZNAMIT_DO) or "")
                if not _DEN.fullmatch(konec) or date.fromisoformat(konec) <= dnes:
                    for klic in _KLICE_OZNAMENI:
                        nove[dokument].pop(klic, None)
                continue
            if zaznam.get("drive") and _DEN.fullmatch(str((posun or {}).get(dokument) or "")) \
                    and str(posun[dokument]) > max(platne_od, dnes.isoformat()) \
                    and (date.fromisoformat(platne_od) > dnes or dokument in drzet):
                nove[dokument].update(od=str(posun[dokument]), vydano=dnes.isoformat())
            elif zaznam.get("drive") and date.fromisoformat(platne_od) <= dnes and dokument not in drzet:
                for klic in _KLICE_OZNAMENI:
                    nove[dokument].pop(klic, None)
            continue
        drive = zaznam.get("verze") or (predchozi or {}).get(dokument)
        if drive == verze:  # the template's sample at the current version
            drive = None
        vecna = _vecna_od(dokument, drive)
        # The wording in force until then: main's own pending notice keeps
        # pointing at what the customers have (its archive is on main), a
        # new one at what main showed.
        ceka = zaznam.get("drive") if platne_od and (date.fromisoformat(platne_od) > dnes
                                                    or dokument in drzet) else None
        # A change already in force whose notice still runs (the terms of
        # Kusovník: told until 21. 1. 2027).
        konec = str(zaznam.get(_OZNAMIT_DO) or "")
        bezi = bool(zaznam.get("drive")) and _DEN.fullmatch(konec) is not None and date.fromisoformat(konec) > dnes
        # Only a version whose every row is marked editorial may join a
        # running notice (_vecna_od), and only while it changes no part the
        # e-mail did not name: such a part is a new notice with its own full
        # term, whatever the row says. Its summary then comes from a
        # substantive row — without one CI refuses (zmena_textu): the row was
        # marked wrong.
        # A substantive row only about parts this product's text does not
        # carry differently is not told to it (zmena_textu leaves it out):
        # for this product it is editorial and joins a running or waiting
        # notice. Else podminky 2.8 (čl. 9 of a product with Google Play)
        # ended the withdrawal notice of a product without Play.
        if (ceka or bezi) and vecna and porovnej is not None \
                and not _receno_od(dokument, drive, nerecene(dokument, zaznam, ceka or drive)):
            vecna = False
        if (ceka or bezi) and not vecna and porovnej is not None \
                and not _jak_bylo_oznameno(zaznam, nerecene(dokument, zaznam, ceka or drive)):
            vecna = True
        if bezi and not vecna:
            # The notice goes on exactly as it was told: its day, its end,
            # the previous wording, the parts, the version of the e-mail. A
            # fresh record would end the bar and the e-mails that have not
            # gone out yet. After its end the keys go (above) and the next
            # change starts clean.
            nove[dokument] = {**zaznam, "verze": verze, "vydano": dnes.isoformat(),
                              _OZNAMENO: str(zaznam.get(_OZNAMENO) or zaznam["verze"])}
            continue
        casti = None
        if (ceka or vecna) and porovnej is not None:
            casti = nerecene(dokument, zaznam, ceka or drive)
            # Changed outside every part while a substantive row since
            # `drive` speaks of the whole document (_o_celem): that row is
            # the change the customer reads, so it is told like any other —
            # no optional parts, its whole-document summary, the term (the
            # lawyer's tasks 8 and 10, 17. 12. 2026). Read as editorial it
            # took effect today, unannounced.
            cely = casti == () and _o_celem(dokument, drive)
            if not casti and not ceka and not cely:
                if casti is not None and mimo_casti is not None:
                    mimo_casti.append(dokument)
                vecna = False
            elif not casti and ceka:
                # Main's own notice waits: it keeps the parts it announced.
                casti = zaznam.get("casti") if isinstance(zaznam.get("casti"), list) else casti
            elif casti and not ceka and not bezi and vecna and not _receno_od(dokument, drive, casti):
                # No notice of this product's runs: the substantive rows
                # since `drive` are about parts its text did not change
                # (podminky 2.8, čl. 9 with Google Play, to a product
                # without Play), so for it they are editorial — as an
                # editorial-only version was before them. A running notice
                # keeps its own rule above: a part the e-mail did not name
                # is a new notice, and CI stops one without a summary.
                vecna = False
        # In force at once only by _BEZ_LHUTY, row by row. A change of the
        # whole document (no part new — `cely`, casti == ()) answers to
        # every substantive row since `drive`, not only the rows about the
        # whole document: "no part changed" may also be a part's passage
        # the comparison did not find (an older page), and an exempt row
        # about the whole document would carry such a change in at once
        # (the firm's lawyer, task 13). None = all rows, as without pages.
        hned = bool(vecna) and not ceka and _bez_lhuty(dokument, drive, casti or None)
        # Joins a waiting notice and holds from its own publication: the day
        # already announced stays (below, never earlier). Not once that day
        # has passed (a held notice): then the full term, as for any change.
        nezdrzi = bool(ceka) and vecna and platne_od > dnes.isoformat() and _nezdrzi(dokument, zaznam, casti)
        od = dnes + timedelta(days=_lhuta()) if vecna and not hned and not nezdrzi else dnes
        if vecna and not hned and not nezdrzi and (pevny := _pevny_den(dokument, drive, casti or None)):
            od = max(od, date.fromisoformat(pevny))
        if platne_od and date.fromisoformat(platne_od) > od:
            od = date.fromisoformat(platne_od)
        nove[dokument] = {"verze": verze, "od": od.isoformat(), "vydano": dnes.isoformat()}
        if ceka or vecna:
            nove[dokument]["drive"] = ceka or drive
            if porovnej is not None:
                nove[dokument]["casti"] = sorted(casti or ())
            if hned and od == dnes:
                nove[dokument][_OZNAMIT_DO] = (dnes + timedelta(days=_lhuta())).isoformat()
                nove[dokument][_OD_ZVEREJNENI] = True
            if ceka and isinstance(zaznam.get(_VLASTNI), list):
                # The product's own change waits in it too: the customers
                # still have the wording before it.
                nove[dokument][_VLASTNI] = zaznam[_VLASTNI]
            if ceka and not vecna:
                nove[dokument][_OZNAMENO] = str(zaznam.get(_OZNAMENO) or zaznam["verze"])
                if _DEN_OZNAMEN in zaznam:
                    nove[dokument][_DEN_OZNAMEN] = zaznam[_DEN_OZNAMEN]
            if nezdrzi:
                nove[dokument][_DEN_OZNAMEN] = str(zaznam.get(_DEN_OZNAMEN) or zaznam.get(_OZNAMENO)
                                                   or zaznam["verze"])
            # Main's own waiting notice told the Play part (_PLAY): it is
            # not a passage the comparison finds, so it would drop out of
            # "casti" here — and with it the page's word that Play holds
            # already. The same for the Play notice of a change in force
            # since its publication that still runs (`bezi`, GateLog until
            # 27. 1. 2027): this record replaces it, so it takes the Play
            # words along and they are told on, not cut short — as what the
            # previous wording has already (_uz_plati), not as new. So does
            # the right to object (Pneusklad until 24. 1. 2027), unless this
            # version changes that passage again and tells it itself, and
            # the mail to the support address.
            if (ceka or bezi) and isinstance(nove[dokument].get("casti"), list):
                rekli = set(zaznam["casti"] if isinstance(zaznam.get("casti"), list) else ())
                dal = _uz_plati(dokument, rekli) if bezi else rekli & {_PLAY, *_UZ_ZMENA}
                dal -= {_UZ_ZNACKA[c] for c in ("namitka", _SCHRANKA) if c in nove[dokument]["casti"]}
                if dal:
                    nove[dokument]["casti"] = sorted(set(nove[dokument]["casti"]) | dal)
    for dokument, zmena in (vlastni or {}).items():
        ukazano = _uz_ukazano(dokument, stare, predchozi)
        if dokument in nove and ukazano:
            zaznam = stare.get(dokument) if isinstance(stare.get(dokument), dict) else {}
            nove[dokument] = _s_vlastni(dokument, nove[dokument], zaznam, ukazano, dnes, zmena)
    if play_novy:
        for dokument in _PLAY_DOKUMENTY:
            zaznam = stare.get(dokument) if isinstance(stare.get(dokument), dict) else {}
            ukazano = zaznam.get("verze") or (predchozi or {}).get(dokument)
            # Only where customers saw the document: a new product's main
            # is the template's sample at the current version, with no stamp.
            if dokument in nove and ukazano and (zaznam or ukazano != VERZE_DOKUMENTU[dokument][-1][0]):
                # After the product's own change: its number is the page's.
                nove[dokument] = _s_play(nove[dokument], zaznam, str(ukazano), dnes)
    return nove


def _s_play(novy: dict, zaznam: dict, ukazano: str, dnes) -> dict:
    """The stamp record `novy` (vydani's, from main's `zaznam`) when the
    product newly sells in Google Play (_PLAY_BEZ_LHUTY). A notice that
    waits (or is held), or one of today in force from its publication,
    tells the Play part besides its own — under the page's version, not
    the one an editorial version joined (_OZNAMENO): the customers have not
    had this e-mail. Anything else (nothing announced, or a running notice
    of a change in force since an earlier publication) becomes a fresh
    notice of the Play part alone, in force from today's publication, the
    previous wording being what main shows (`ukazano`): "the wording until
    version X" stays true — continuing a running one from an older version
    would say its wording held until this publication. Its e-mail went
    when it was published; the bar for it ends early."""
    from datetime import timedelta

    if novy.get("drive") and (_OZNAMIT_DO not in novy or (
            _OZNAMENO not in novy and novy.get("od") == dnes.isoformat() and zaznam.get("verze") != novy["verze"])):
        casti = novy.get("casti")
        # No "casti" = every part is told: kept so, with Play besides.
        casti = set(casti) if isinstance(casti, list) else set(_CASTI)
        vysledek = {**novy, "casti": sorted(casti | {_PLAY})}
        vysledek.pop(_OZNAMENO, None)
        return vysledek
    return {"verze": novy["verze"], "od": dnes.isoformat(), "vydano": dnes.isoformat(), "drive": ukazano,
            "casti": [_PLAY], _OZNAMIT_DO: (dnes + timedelta(days=_lhuta())).isoformat(), _OD_ZVEREJNENI: True}


# Substantive changes that hold from the day of publication for every
# customer, each by a decision named here. The notice still goes — the
# e-mail, the bar and the previous wording beside the page — but for
# _lhuta() days AFTER the day the change took effect (_OZNAMIT_DO), not
# before it. Only exactly these rows: any other substantive change told to
# the same customer keeps the 30 days (vydani, _bez_lhuty), and a new row
# is never exempt unless it is added here with its own decision.
_BEZ_LHUTY = {
    # The withdrawal button (§ 1830a obč. zák. from 1. 1. 2027): the
    # lawyer (13. 12. 2026) — "riziko minimální", it only adds a statutory
    # right and makes no customer worse off, while the gap 1. 1. – ~20. 1.
    # 2027 would show new customers the old § 1837 l) — and the owner's
    # decision of 13. 12. 2026 ("Všem hned").
    ("podminky", "2.5"): "advokát a majitel 13. 12. 2026: tlačítko odstoupení platí všem hned",
    # The right to object over every legitimate interest (A2): the lawyer —
    # the policy binds no customer, it only describes a right the law
    # gives anyway; told all the same.
    ("zasady", "2.6"): "advokát 13. 12. 2026: zásady zákazníka nezavazují, širší námitka platí hned",
    # The mail to the support address: the mailbox has run since 24. 12. 2026,
    # the processors stay the same, and 38 days of a policy that does not say
    # what happens with that mail would be worse than no term (Art. 13 GDPR).
    ("zasady", "2.11"): "advokát 24. 12. 2026: zásady jen dohánějí stávající provoz schránky, platí hned",
}
# The parts of such changes that hold from the publication also where the
# document waits for the day of another change, because the page says so under
# its version line (_schranka_uz_ted). Joining a waiting notice, they are told
# in it under a new version — a new e-mail — and leave its day alone (vydani,
# _nezdrzi). The day was announced under an earlier version; the stamp names
# it, for as long as the notice waits, so that SimteGen measures the day by
# that rollout and not by the new e-mail's (manifest_pr.posun_tick): a rollout
# begun today would put the promised day off.
_SCHRANKA = "schranka"
_HNED_POD_CEKAJICI = (_SCHRANKA,)
_DEN_OZNAMEN = "den_oznamen"
# The version of the policy that first describes the counting of the
# sign-up's steps (_kroky_uz_ted).
_KROKY_OD = "2.12"
# The other road to "in force at once": a live product that newly sells in
# the Google Play app (its own Play module — stavitel.PLAY_MANIFEST, the
# maintenance build of aplikace_tick — not a row of the template). Without
# this the Play text rode along with whatever stamp the template gave the
# product: GateLog's policy listed Google as a recipient while saying 2.1
# held until 22. 1., and its terms got a Play article in force at once with
# no word of it in the notice (the firm's lawyer, build 32). The decision:
_PLAY_BEZ_LHUTY = "advokát 18. 12. 2026: nová možnost nákupu přes Google Play, fakturačních zákazníků se netýká"
# — the Play article touches no contract paid by invoice, and a buyer in
# Play buys under the terms in force at the purchase; nothing of an
# invoicing customer's data goes to Google, and for a Play buyer the policy
# has to be there when the data is collected (Art. 13(1) GDPR), so before
# the app is out. The notice still goes — the e-mail, the bar, the previous
# wording beside the page — for _lhuta() days after, saying it is a new way
# to buy and that nothing changes for accounts paid by invoice.
#
# How (vydani, play_novy): the stamp's "casti" gets the mark _PLAY, whose
# summary is _PLAY_ZMENA. Where the document holds already, the Play part is
# a fresh notice in force from its publication (_OD_ZVEREJNENI,
# _OZNAMIT_DO). Where it still waits for another substantive change, that
# change keeps its day — no Play shortens a term — and the page says that
# the Play part holds from its publication (_play_uz_ted), as the withdrawal
# button does under a waiting policy. Not the DPA: the purchase is the
# customer's own account, where we are the controller (the same answer).
_PLAY = "play"
_PLAY_DOKUMENTY = ("zasady", "podminky")
_PLAY_ZMENA = {
    "zasady": {"cs": "Nově lze předplatné koupit i v aplikaci z Google Play: zásady proto uvádějí Google jako "
                     "příjemce údajů o nákupu, evidenci nákupů z Google Play, prosbu o hodnocení v aplikaci "
                     "a technickou cookie aplikace; platí od zveřejnění. U účtů placených na fakturu se nic "
                     "nemění — jejich údaje Googlu nepředáváme.",
               "en": "New: the subscription can also be bought in the app from Google Play, so the policy names "
                     "Google as a recipient of purchase data, the record of Google Play purchases, the request "
                     "to rate the app and the app's technical cookie; it applies from publication. Nothing "
                     "changes for accounts paid by invoice — their data does not go to Google."},
    "podminky": {"cs": "Nově lze předplatné koupit i v aplikaci z Google Play: nová ustanovení se vztahují jen "
                       "na předplatné koupené přes Google Play (platbu, obnovení a zrušení řídí Google Play, "
                       "smazání účtu předplatné nezruší, při odstoupení vrátíme peníze přes Google Play) "
                       "a platí od zveřejnění. U účtů placených na fakturu se nic nemění.",
                 "en": "New: the subscription can also be bought in the app from Google Play: the new provisions "
                       "apply only to a subscription bought through Google Play (Google Play handles payment, "
                       "renewal and cancellation, deleting the account does not cancel it; a withdrawal is "
                       "refunded through Google Play) and apply from publication. Nothing changes for accounts "
                       "paid by invoice."},
}
# The same words where the previous wording beside the page has the Play
# provisions already: a running Play notice replaced by the notice of a
# change that waits for its day (vydani). "From publication" would then
# stand right above "the previous wording (version 2.8), which applies until
# 28. 2." — the customer could not tell what holds when (the review of #500:
# GateLog's e-mail and bar). {drive} is that previous version. That invoiced
# accounts are not concerned is said by "only" here.
_PLAY_UZ = "play_uz_drive"
_PLAY_UZ_ZMENA = {
    "zasady": {"cs": "Nákup předplatného v aplikaci z Google Play popisuje už předchozí verze {drive} (Google jako "
                     "příjemce údajů o nákupu, evidence nákupů, prosba o hodnocení v aplikaci a technická cookie "
                     "aplikace) a platí už teď; týká se jen předplatného koupeného přes Google Play.",
               "en": "Buying the subscription in the app from Google Play is already described in the previous "
                     "version {drive} (Google as a recipient of purchase data, the record of purchases, the request "
                     "to rate the app and the app's technical cookie) and already applies; it concerns only a "
                     "subscription bought through Google Play."},
    "podminky": {"cs": "Koupit předplatné v aplikaci z Google Play umožňuje už předchozí verze {drive}: její "
                       "ustanovení o tom platí už teď a vztahují se jen na předplatné koupené přes Google Play "
                       "(platbu, obnovení a zrušení řídí Google Play, smazání účtu předplatné nezruší, při "
                       "odstoupení vrátíme peníze přes Google Play).",
                 "en": "Buying the subscription in the app from Google Play is already possible under the previous "
                       "version {drive}: its provisions on this already apply, and only to a subscription bought "
                       "through Google Play (Google Play handles payment, renewal and cancellation, deleting the "
                       "account does not cancel it; a withdrawal is refunded through Google Play)."},
}
# The same for the right to object (zasady 2.6, in force from its publication
# — _BEZ_LHUTY): Pneusklad tells it until 24. 1. 2027, and a change that waits
# for its day must not end that notice without a word (the review of #524, 5).
_NAMITKA_UZ = "namitka_uz_drive"
# And for the mail to the support address (zasady 2.11).
_SCHRANKA_UZ = "schranka_uz_drive"
# mark in "casti" → {document: words}: what a replaced running notice told and
# the previous wording has already.
_UZ_ZMENA = {
    _PLAY_UZ: _PLAY_UZ_ZMENA,
    _NAMITKA_UZ: {
        "zasady": {"cs": "Právo vznést námitku proti každému zpracování založenému na našem oprávněném zájmu popisuje "
                         "už předchozí verze {drive} a platí už teď.",
                   "en": "The right to object to any processing based on our legitimate interest is already described "
                         "in the previous version {drive} and already applies."}},
    _SCHRANKA_UZ: {
        "zasady": {"cs": "E-maily na podporu (schránku u společnosti Resend, šifrovanou kopii u GitHubu, dobu uložení "
                         "a čtení asistentem s umělou inteligencí) popisuje už předchozí verze {drive} a platí už teď.",
                   "en": "E-mails to support (our mailbox at Resend, the encrypted copy at GitHub, how long they are "
                         "kept and that an AI assistant reads them) are already described in the previous version {drive}, which already applies to "
                         "them."}},
}
_UZ_ZNACKA = {_PLAY: _PLAY_UZ, "namitka": _NAMITKA_UZ, _SCHRANKA: _SCHRANKA_UZ, **{znacka: znacka for znacka in _UZ_ZMENA}}


def _uz_plati(dokument: str, casti) -> set:
    """The marks under which a new notice tells on what the running notice
    it replaces told (its `casti`)."""
    znacky = {_UZ_ZNACKA[c] for c in casti if c in _UZ_ZNACKA}
    return {znacka for znacka in znacky if dokument in _UZ_ZMENA[znacka]}


# The stamp's key for such a change: the last day its notice is told (the
# bar, the e-mail). Its presence is what marks the change as in force
# already for every reader of the stamp (Upominky, simtegen.js, posun_tick).
_OZNAMIT_DO = "oznamit_do"
# The stamp's mark of a version in force from its publication, for as long
# as the version stands (also after its notice): the page says "effective
# from the publication of this version (issued D)", never a day — "od" is
# the day SimteGen stamped the branch, and the merge that publishes it may
# come later (the review of #447). Its own key, not oznamit_do, which ends
# with the notice and drives the e-mail and the bar. A new version starts
# a fresh record and does not inherit it.
_OD_ZVEREJNENI = "od_zverejneni"


# The stamp's key when an editorial version joins a running notice (still
# waiting for its day, or told after it — _OZNAMIT_DO): the version the
# customers were told about. The e-mail goes once per document and version
# (Upominky, pravni_<document>_<version>) and SimteGen follows the rollout by it (manifest_pr.posun_tick) — under the
# new number everyone would get the same notice twice, and a rollout that
# starts again would move the day. A new substantive change, or a part the
# e-mail did not name, is a new notice: no key.
_OZNAMENO = "oznameno"
# The stamp's keys that belong to a notice and go with it.
_KLICE_OZNAMENI = ("drive", "casti", _OZNAMIT_DO, _OZNAMENO, _DEN_OZNAMEN, "vlastni")


def _jak_bylo_oznameno(zaznam: dict, casti) -> bool:
    """Is it still only the notice as it was told? A part the e-mail did
    not name (the product's own text grew meanwhile) is a new notice, like
    a substantive row — the customers must hear of it."""
    rekli = zaznam.get("casti")
    return not isinstance(rekli, list) or set(casti or ()) <= set(rekli)


def _bez_lhuty(dokument: str, drive: str | None, casti) -> bool:
    """Every substantive row since `drive` that this customer is told of
    (a part among `casti`, or one about the whole document; None = all)
    is one of _BEZ_LHUTY. A row whose parts the product's text does not
    carry differently is not told and does not hold the change back.
    An empty `casti` is no answer here (vydani passes None for it): it
    would leave out every row about a part, so an exempt row about the
    whole document would decide alone."""
    recene = _recene(dokument, drive, casti)
    return bool(recene) and all((dokument, r[0]) in _BEZ_LHUTY for r in recene)


def _nezdrzi(dokument: str, zaznam: dict, casti) -> bool:
    """May this version join main's waiting notice (`zaznam`) and leave its
    day alone? Only when all it adds to what that notice told are parts of
    _HNED_POD_CEKAJICI, each by a row exempt from the term: anything else is
    new to the customer and gets the full one. `casti` as in vydani (None =
    no pages to compare, every part)."""
    recene = _recene(dokument, zaznam["verze"], casti)
    if not recene or not all((dokument, r[0]) in _BEZ_LHUTY for r in recene):
        return False
    rekli = zaznam.get("casti")
    nove = {c.get("cast") for r in recene for c in _shrnuti(r) or ({},)
            if casti is None or c.get("cast") is None or c["cast"] in casti}
    if casti is not None:
        nove |= set(casti) - set(rekli if isinstance(rekli, list) else casti)
    return nove <= set(_HNED_POD_CEKAJICI)


def _recene(dokument: str, drive: str | None, casti) -> list[tuple]:
    """The substantive rows since `drive` this customer is told of: a part
    among `casti`, or one about the whole document (None or empty = all)."""
    def receno(radek: tuple) -> bool:
        shrnuti = _shrnuti(radek)
        return shrnuti is None or not casti or any(c.get("cast") is None or c["cast"] in casti for c in shrnuti)
    return [r for r in _radky_od(dokument, drive) if r[2] == "vecna" and receno(r)]


# Substantive changes bound to a day of their own — something outside us
# changes then — instead of "as soon as the notice allows". The stamp's day
# is the LATER of the two: published early, the change waits for its day;
# published too late (less than _lhuta() days before), the customer still
# gets the whole notice and the change comes later. Only later, never
# earlier, so no term is shortened. Row by row like _BEZ_LHUTY, and only
# for a customer who is told that row: another change of the same document
# at a product the row does not concern keeps its own day.
_PEVNY_DEN = {
    # Google Play's marketplace model in the EEA. To hold from this very
    # day the stamp has to be made by 22. 1. 2027 (22. 1. + 38 days).
    ("podminky", "2.10"): "2027-03-01",
}


def _pevny_den(dokument: str, drive: str | None, casti) -> str | None:
    """The latest day of _PEVNY_DEN among the rows told, or None."""
    return max((_PEVNY_DEN[(dokument, r[0])] for r in _recene(dokument, drive, casti)
                if (dokument, r[0]) in _PEVNY_DEN), default=None)


# The 30 days are promised from the customer's e-mail, which goes out the
# morning after the deploy (Upominky). The stamp may be up to
# _CERSTVE_RAZITKO_DNI old when its PR is merged (older fails CI; the daily
# re-stamp keeps a waiting PR fresh): + 1 day for the mail run.
def _lhuta() -> int:
    return _OZNAMENI_DNI + _CERSTVE_RAZITKO_DNI + 1


# What a customer agreed to — the terms and the DPA — does not change at a
# live product without a real notice: the e-mail, the bar in the app and the
# previous wording to read. "+30 days" on the page alone is no notice (the
# review of #417, N3, the directors' decision of 10. 12. 2026). A product
# whose script cannot show the bar (no _ZNACKA_OZNAMENI in web/simtegen.js —
# the template's infrastructure not refreshed yet) stops: SimteGen's run
# exits ZASTAVENO and writes nothing; stavitel and the template refresh tell
# the owner (event pravni_oznameni_chybi). The refresh brings the script
# and the stop lifts by itself. The policy informs, binds nobody: it never
# stops (its notice is built the same way when the product can).
_ZASTAVIT = ("podminky", "dpa")
ZASTAVENO = 3


def zastaveno(razitko_main: dict, stranky_main: dict, porovnej=None) -> list[str]:
    """The documents of _ZASTAVIT whose substantive change would reach a
    product that already showed an earlier version (main's stamp, or main's
    pages for a product live before the stamps). With `porovnej` (vydani)
    a document whose text at this product did not change does not stop:
    the customer agreed to the same words — nor one whose change lies
    outside every part (editorial, as in vydani). Without it (stavitel
    before the builder's run, no pages rendered yet) it stops — the safe
    side."""
    vysledek = []
    for dokument in _ZASTAVIT:
        if dokument not in VERZE_DOKUMENTU:
            continue
        verze = VERZE_DOKUMENTU[dokument][-1][0]
        zaznam = razitko_main.get(dokument) if isinstance(razitko_main.get(dokument), dict) else {}
        if _sedi_verze(zaznam.get("verze"), dokument):
            continue
        drive = zaznam.get("verze") or stranky_main.get(dokument)
        if drive == verze or not _vecna_od(dokument, drive):
            continue
        rozdil = None if porovnej is None else porovnej(dokument, drive)
        if porovnej is None or rozdil or (rozdil == () and _o_celem(dokument, drive)):
            vysledek.append(dokument)
    return vysledek


def _o_celem(dokument: str, drive: str | None) -> bool:
    """A substantive row since `drive` that speaks of the whole document: a
    summary part with no "cast", or no well-formed summary at all. Its
    change may lie outside every passage of _CASTI (liability, notice,
    price) — and is then no editorial difference to wave through (vydani,
    zastaveno), but a notice. Without a summary CI refuses it
    (zmena_textu → vydani_nesedi): the safe side, the build stops."""
    for radek in _radky_od(dokument, drive):
        if radek[2] == "redakcni":
            continue
        shrnuti = _shrnuti(radek)
        if shrnuti is None or any(c.get("cast") is None for c in shrnuti):
            return True
    return False


# What simtegen.js waits for before it asks /api/ja (HACKY_PLATBY, and the
# empty state drawn from script): the bar shows only on such a page.
_HACKY_PLATBY = re.compile(r"data-predplatne-play|data-objednavka|\bid\s*=\s*[\"']?predplatne-karta(?![\w-])"
                           r"|data-pruh-predplatneho|data-ukazkova-data|data-platba")


def umi_oznamit(koren: Path | str = ".", skript: Path | str | None = None) -> bool:
    """The product's app can show the notice bar: simtegen.js reads
    pravni-zmena.json, and a page of the app carries what makes the script
    ask /api/ja at all (HACKY_PLATBY) — without one the bar never shows,
    whatever the script can do (the review of #419, 9). The e-mail goes
    from the template's Upominky for every product with accounts.
    `skript`: where simtegen.js comes from when it is not the product's yet
    (stavitel asks before the infrastructure refresh — the template's)."""
    web = Path(koren) / WEB
    try:
        if _ZNACKA_OZNAMENI not in (Path(skript or koren) / WEB / "simtegen.js").read_text(encoding="utf-8"):
            return False
        return any(_HACKY_PLATBY.search(s.read_text(encoding="utf-8", errors="replace")) for s in web.glob("*.html"))
    except OSError:
        return False


# One limit for the summary of one document — all its parts since "drive"
# together — in the three places that show or check it: here (CI),
# Upominky (_ZMENA_MAX, the e-mail) and simtegen.js (the bar). A longer
# one would pass here and vanish there (the review of #419, A); the test
# holds the three equal. 800 since 11. 12. 2026 (was 600): a product still
# at 2.1 with AI and photos is told three parts of the terms — AI, photos
# and the withdrawal button — about 750 characters. Since 19. 12. 2026 (the
# directors) not every part since 2.1 has to fit together — that left no
# room for any further change of the terms; the live products' real
# combinations do (tests/test_pravni_zive.py), and CI holds each product.
_ZMENA_MAX = 800
# The passages a summary part may be about (its "cast"), per document as
# (Czech page, English page): the name of a text the template inserts whole
# (the AI helper, photos), or a regular expression over the page's HTML.
# The English page is compared too (the review of #419, 5): a change only
# its English words carry is a change for the customers who read them.
_CASTI = {
    "ai": {"zasady": ("_POMOCNIK_AI_CS", "_POMOCNIK_AI_EN"),
           "podminky": ("_POMOCNIK_AI_PODMINKY_CS", "_POMOCNIK_AI_PODMINKY_EN"),
           "dpa": ("_DPA_AI", "_DPA_AI_EN")},
    "foto": {"zasady": ("_FOTO_ZASADY_CS", "_FOTO_ZASADY_EN"), "podminky": ("_FOTO_PODMINKY_CS", "_FOTO_PODMINKY_EN"),
             "dpa": ("_FOTO_DPA_CS", "_FOTO_DPA_EN")},
    # The list of the product's own browser items (_odstavec_uloziste).
    "uloziste": {"zasady": (r"<p>V úložišti prohlížeče si aplikace pamatuje.*?</ul>",
                            r"<p>The app also keeps these items in your browser's storage.*?</ul>")},
    # The terms' čl. 4 as a whole: 2.5 adds the withdrawal button
    # (_TLACITKO_ODSTOUPENI_*) and corrects when the right ends (§ 1837 a),
    # not l) — a subscription is a service, not digital content), so the
    # part covers the section, not only the button's paragraph.
    "odstoupeni": {"podminky": (r"<h2>\d+\. Odstoupení od smlouvy do 14 dnů.*?</div>",
                                r"<h2>\d+\. Withdrawal within 14 days.*?</div>")},
    # The right to object (čl. 21 GDPR) in the policy: 2.6 names every
    # processing on legitimate interest (_namitka_vycet), and the list
    # follows the product's own rows — a product with a new such row is
    # told again.
    "namitka": {"zasady": (r"<li><strong>Právo vznést námitku</strong>.*?</li>",
                           r"<li><strong>Right to object</strong>.*?</li>")},
    # The mail to the support address (2.11): the section on support, whole.
    # What the version says of it elsewhere (the purposes, the period) comes
    # with it.
    _SCHRANKA: {"zasady": ("_PODPORA_AI_CS", "_PODPORA_AI_EN")},
    # The terms' čl. 9, its first paragraph: how the customer ends the
    # contract (_ukonceni_cs). 2.8 says there how a Google Play subscription
    # ends. Only where the paragraph speaks of Google Play: a product without
    # the module keeps the old sentence and has no such passage, so even an
    # old page out of reach does not tell it the Play part.
    "ukonceni_play": {"podminky": (r"<h2>\d+\. Ukončení smlouvy</h2>\s*<p>(?=(?:(?!</p>).)*?Google)(?:(?!</p>).)*</p>",
                                   r"<h2>\d+\. Ending the contract</h2>\s*<p>(?=(?:(?!</p>).)*?Google)"
                                   r"(?:(?!</p>).)*</p>")},
    # The terms' čl. 1, who the service is for (2.12).
    _JAZYKY: {"podminky": (r"<p>Službu mohou užívat podnikatelé i spotřebitelé.*?</p>",
                           r"<p>The service may be used by businesses and consumers.*?</p>")},
    # What the terms say of a subscription bought in Google Play besides
    # čl. 4 and 9: all its paragraphs of čl. 3 (_play_predplatne) and the
    # one of čl. 5 (_play_vady). Two places, one part: _pasaz joins every
    # match.
    "prodejce_play": {"podminky": (r"<p><strong>Předplatné v aplikaci z Google Play\.</strong>.*?"
                                   r"(?=\s*<p>Změna ceny se nedotkne)"
                                   r"|<p><strong>Služba koupená přes Google Play\.</strong>.*?</p>",
                                   r"<p><strong>Subscription in the app from Google Play\.</strong>.*?"
                                   r"(?=\s*<p>A price change does not affect)"
                                   r"|<p><strong>The service bought through Google Play\.</strong>.*?</p>")},
}


def _radky_od(dokument: str, drive: str | None) -> list[tuple]:
    """The rows of `dokument` newer than `drive`; a version older than the
    table (2.1 before 9. 12. 2026) gets them all. A product's own number
    (2.9.1) carries the template's wording of its version (2.9)."""
    radky = VERZE_DOKUMENTU[dokument]
    drive = _zaklad_verze(drive)
    verze_radku = [r[0] for r in radky]
    return list(radky[verze_radku.index(drive) + 1 if drive in verze_radku else 0:])


def _shrnuti(radek: tuple) -> tuple | None:
    """The row's summary parts, or None when it has none or one is not
    well formed (both languages, a known "cast" or none). A single dict is
    one part about the whole document."""
    casti = radek[4] if len(radek) > 4 else None
    casti = (casti,) if isinstance(casti, dict) else casti if isinstance(casti, tuple) else None
    if not casti or not all(isinstance(c, dict) and set(c) <= {"cs", "en", "cast"}
                            and (c.get("cast") is None or c["cast"] in _CASTI)
                            and all(isinstance(c.get(j), str) and c[j].strip() for j in ("cs", "en"))
                            for c in casti):
        return None
    return casti


# What the summary of the right to object (zasady 2.6) says where the change
# holds from its publication (_BEZ_LHUTY). Told together with a part that
# waits for its day, the policy waits too and the words are untrue. Dropped
# here, not in the row: released summaries stay as they are
# (tests/test_shrnuti_zmrazena.py).
_PLATI_HNED = {"cs": "; platí hned.", "en": "; it applies right away."}


# Čl. 9 (2.8) was announced for 27. 1. 2027 to customers whose new notice
# puts it off to the day of 2.10. That notice has to say plainly that both
# hold together from its day — otherwise a customer has two notices with two
# days. The sentence opens the summary, right after the day in the bar and in
# the e-mail ("nové znění od 1. 3. 2027: Od tohoto dne …"), and names no day
# itself: a stamp made after 22. 1. has a later one. Only where exactly these
# two are told ("obě"), which is what Pneusklad and Kusovník get: both were
# told 27. 1. for čl. 9, and no other live product has that row still to tell.
_SPOLECNE = ["prodejce_play", "ukonceni_play"]
_SPOLECNE_VETA = {"cs": "Od tohoto dne platí obě změny společně; článek 9 měl původně platit už od 27. 1. 2027.",
                  "en": "Both changes apply together from this day; article 9 was first to apply from 27 January 2027."}
# With a change of the product's own in the same notice (_s_vlastni), or with
# the language versions (2.12), there are more than two, and they too hold
# from that day.
_SPOLECNE_VLASTNI = {"cs": ("platí obě změny", "platí všechny tyto změny"),
                     "en": ("Both changes apply", "All these changes apply")}
# (a sentence about invoiced accounts, the 2.10 row's own short one): with
# the first in the same notice the second would only repeat it.
_FAKTURA_ZNOVU = {"cs": ("U účtů placených na fakturu se nic nemění.", " Účtů na fakturu se to netýká."),
                  "en": ("Nothing changes for accounts paid by invoice.", " Invoiced accounts: no change.")}


def zmena_textu(dokument: str, drive: str | None, casti=None, az: str | None = None,
                ceka: bool = False, vlastni=None) -> dict | None:
    """What changes since `drive`, the version the customer had: the
    summaries of every substantive row since, in Czech and English (the
    e-mail and the bar show it) — of a part about optional content only
    when it is among `casti` (the stamp's; None = all). None when a
    substantive row has no summary, or nothing is left to tell — CI then
    refuses the notice (vydani_nesedi): a notice that only names the
    document does not tell the customer what changes (the review of #419).
    Its length the callers hold to _ZMENA_MAX. `az`: only rows up to that
    version (a product's own, when the template already knows later ones).
    `ceka`: the notice waits for its day — without _PLATI_HNED.

    The Play part (_PLAY in `casti`, never with None) comes last, in its
    own words (_PLAY_ZMENA): it holds from the publication even under a
    notice that waits, so it keeps saying so. It may be all there is: the
    Play notice of a product whose versions since `drive` are editorial
    (or none — `drive` is the page's own version, az = drive). _PLAY_UZ is
    the same for provisions the previous wording has already, and
    _NAMITKA_UZ for the right to object (_UZ_ZMENA).

    `vlastni` (the stamp's, _s_vlastni): the product's own change, told
    after the template's rows in sentences code puts together
    (_vety_vlastnich) — in the fullest form in which both languages fit
    _ZMENA_MAX together with the rest, never cut."""
    if vlastni is not None and not _vlastni_ok(vlastni):
        return None
    radky = _radky_od(dokument, drive)
    if az is not None:
        verze = [r[0] for r in radky]
        if _zaklad_verze(az) in verze:
            radky = radky[:verze.index(_zaklad_verze(az)) + 1]
        elif _zaklad_verze(az) == _zaklad_verze(drive):
            radky = []
        else:
            return None
    konce = []
    if isinstance(casti, (list, tuple, set)):
        if _PLAY in casti and dokument in _PLAY_ZMENA:
            konce.append(_PLAY_ZMENA[dokument])
        for znacka, slova in _UZ_ZMENA.items():
            if znacka in casti and dokument in slova and not (znacka == _PLAY_UZ and _PLAY in casti):
                konce.append({j: t.format(drive=drive) for j, t in slova[dokument].items()})
    vecne = [r for r in radky if r[2] == "vecna"]
    shrnuti = [_shrnuti(r) for r in vecne]
    if (not vecne and not konce and not vlastni) or None in shrnuti:
        return None
    platne = [c for s in shrnuti for c in s if c.get("cast") is None or casti is None or c["cast"] in casti]
    if not platne and not konce and not vlastni:
        return None
    text = {j: " ".join(c[j].strip() for c in platne) for j in ("cs", "en")}
    rekne = sorted(c.get("cast") or "" for c in platne)
    if ceka and [c for c in rekne if c != _JAZYKY] == _SPOLECNE:
        vic = vlastni or _JAZYKY in rekne
        veta = {j: v.replace(*_SPOLECNE_VLASTNI[j]) for j, v in _SPOLECNE_VETA.items()} if vic else _SPOLECNE_VETA
        text = {j: f"{veta[j]} {t}" for j, t in text.items()}
    if ceka:
        text = {j: t.replace(_PLATI_HNED[j], ".") for j, t in text.items()}
    konec = {j: " ".join(k[j] for k in konce) for j in ("cs", "en")}
    for uroven in range(3 if vlastni else 1):
        vety = _vety_vlastnich(vlastni, uroven) if vlastni else {"cs": "", "en": ""}
        cele = {j: " ".join(filter(None, (t, vety[j], konec[j]))) for j, t in text.items()}
        cele = {j: t.replace(_FAKTURA_ZNOVU[j][1], "") if _FAKTURA_ZNOVU[j][0] in t else t for j, t in cele.items()}
        if max(map(len, cele.values())) <= _ZMENA_MAX:
            break
    return cele


# Editorial changes the comparison must not read as a change of wording
# (the review of #419, round 4, V1). Up to e66aa2e (9. 12. 2026) a
# processor's location was printed even when its purpose already named it:
# "… (primary instance in the EU) (primary database instance in the EU)".
# Live products carry that on main; the deduplication removed a repeat,
# not a word anybody agreed to. Without this every English product at 2.1
# got an empty set of parts for its DPA and CI refused all its builds.
_INSTANCE = re.compile(r"primární instance|primary (?:database )?instance")


def _bez_zdvojene_lokace(html: str) -> str:
    """Each list item without a parenthetical location that the same item
    already says (as whole words, or as the primary instance)."""
    lokace = sorted({v[2] for v in _ZPRACOVATELE_SIDLO.values() if v[2]}
                    | {v[2] for v in _EN_SLUZBY.values() if len(v) > 2 and v[2]}, key=len, reverse=True)

    def polozka(m: re.Match) -> str:
        text = m.group(0)
        for kde in lokace:
            zavorka = f" ({kde})"
            while zavorka in text:
                zbytek = text.replace(zavorka, "", 1)
                if not (_obsahuje(zbytek, kde) or (_INSTANCE.search(kde) and _INSTANCE.search(zbytek))):
                    break
                text = zbytek
        return text
    return re.sub(r"(?is)<li\b.*?</li>", polozka, html)


# End tags as browsers read them, `</script >` too (CodeQL py/bad-tag-filter,
# the same as in kontrola_manifestu). Our own pages never have one, so no
# page reads differently than before — otherwise every live product would
# announce changed terms (tests/test_pravni_zive.py compares them).
_MIMO_TEXT = re.compile(r"(?is)<head\b.*?</head\b[^>]*>|<script\b.*?</script\b[^>]*>|<style\b.*?</style\b[^>]*>")


def _text_stranky(html: str) -> str:
    """What a reader of a legal page agrees to: the words, without the
    head, styles, scripts, the version line and the archive's note (they
    change with every stamp, the wording does not), spaces collapsed, and
    without the editorial repeats of _bez_zdvojene_lokace."""
    from html import unescape

    html = _MIMO_TEXT.sub(" ", html)
    html = _bez_zdvojene_lokace(html)
    html = re.sub(r'(?is)<p class="meta">(?:Verze|Version|<strong>(?:Předchozí znění|Previous wording)\.)'
                  r".*?</p>", " ", html)
    # _tlacitko_uz_ted_*: there while a notice waits, like the version line.
    html = re.sub(r'(?is)<p class="uz-ted">.*?</p>', " ", html)

    def slova(kus: str) -> str:
        return " ".join(unescape(re.sub(r"<[^>]+>", " ", kus)).split())

    # The VAT status only in the identity — the first paragraph under the
    # title on every legal page (zasady, podminky, dpa, cs and en). Not the
    # whole page: a "DIČ …," or "Nejsme plátci DPH." elsewhere is wording
    # a customer reads, and dropping it would hide a real change (the
    # review of #447).
    hlava = re.search(r"(?is)</h1>\s*<p\b[^>]*>.*?</p>", html)
    if hlava is None:
        return slova(html)
    return " ".join(filter(None, (slova(html[:hlava.start()]), _bez_dic(slova(hlava.group(0))),
                                  slova(html[hlava.end():]))))


# The firm's VAT status beside its identity: "DIČ CZ…" (or its red slot)
# until 13. 12. 2026, "Nejsme plátci DPH." since (_neplatce). An identity
# fact, not a word a customer agrees to — the same kind of editorial
# change as _INSTANCE: no notice, and not a difference outside the parts
# for every live product (tests/test_pravni_zive.py).
_DIC_TEXT = re.compile(r"\s*(?:VAT ID \(DIČ\)|DIČ) (?:\S+|\(doplnit DIČ / „nejsme plátci DPH“\)) ?,"
                       r"|\s*(?:Nejsme plátci DPH|We are not VAT payers)\.")


def _bez_dic(text: str) -> str:
    return _DIC_TEXT.sub("", text)


def _pasaz(dokument: str, cast: str, html: str | None, en: bool = False) -> str | None:
    """The words of passage `cast` in a page (the English one with `en`),
    every place it has there, or None when it has none."""
    vzory = _CASTI[cast].get(dokument)
    if vzory is None or html is None:
        return None
    vzor = vzory[1 if en else 0]
    if re.fullmatch(r"_[A-Z_]+", vzor):
        vzor = re.escape(globals()[vzor].strip())
    nalezy = [nalez.group(0) for nalez in re.finditer(vzor, html, re.S)]
    return _text_stranky(" ".join(nalezy)) if nalezy else None


def rozdil_textu(dokument: str, stary: str | None, novy: str | None, en: bool = False) -> tuple | None:
    """None when the page says the same words as before (no change for this
    product); else the passages of _CASTI the new page has and the old one
    had not, or had in other words. An old page out of reach counts as
    empty: every passage the product has now is told. No new page (the
    product does not speak English) is no change."""
    if novy is None or (stary is not None and _text_stranky(stary) == _text_stranky(novy)):
        return None
    return tuple(cast for cast in _CASTI if (nova := _pasaz(dokument, cast, novy, en)) is not None
                 and nova != _pasaz(dokument, cast, stary, en))


def porovnani(cti, nove):
    """porovnej for vydani and zastaveno: the product's previous wording
    `drive` — main's archive of it while a notice waits, else main's page,
    read by `cti(path)`, and only in that version — against `nove(dokument)`
    → (Czech page, English page or None): what the TEMPLATE's change makes
    of main's own manifest and pages (stranky_ze_sablony). Both languages:
    a change in either is a change, and the parts are those of both (the
    review of #419, round 3, 5 — told to everyone, so at least to those who
    read English).

    Not the branch's page (the review of #419, round 3, 1): a build of a
    live product that adds its own entity or processor changes the page
    too, but that is the product's own change — never announced, and not
    now; counted in, it left the parts empty and CI refused the build for
    a missing summary the builder cannot write."""
    def stary(stranka: Path, drive: str, en: bool) -> str | None:
        vzor = (r"Version:?\**\s+" if en else r"Verze:?\**\s+") + re.escape(drive) + r"(?![\d.])"
        for cesta in (archiv(stranka, drive), stranka):
            text = cti(cesta.as_posix())
            if text and re.search(vzor, text):
                return text
        return None

    def porovnej(dokument: str, drive: str) -> tuple | None:
        novy = nove(dokument)
        cs, en = (novy, None) if isinstance(novy, str) else novy
        rozdily = [rozdil_textu(dokument, stary(stranka, drive, bool(i)), text, en=bool(i))
                   for i, (stranka, text) in enumerate(zip(_STRANKY_OZNAMENI[dokument], (cs, en)))]
        if all(r is None for r in rozdily):
            return None
        return tuple(cast for cast in _CASTI if any(r and cast in r for r in rozdily))
    return porovnej


# Template files the wording reads besides the manifest and web/ (whether a
# table exists): the template's own, so they come from the template's side
# when main's wording is rendered anew.
_ZE_SABLONY = (ZDROJE_MIGRACE, KROKY_MIGRACE, CHYBY_MIGRACE, ODCHODY_MIGRACE, ZKUSEBNI_MIGRACE)
_STRANKY_ARG = "--stranky-pro-porovnani"


def stranky_ze_sablony(koren: Path | str = ".", ref: str | None = None, sablona: Path | str = ".",
                       generator: Path | str | None = None) -> dict | None:
    """{dokument: (Czech page, English page or None)}: this generator over
    main's manifest and main's web/ (ref `ref` of the repository at
    `koren`; the template's own files from `sablona`) — the wording main
    would have after the template's change alone. Rendered by a child
    process in a throwaway copy: the renderers read web/ of their working
    directory, and a chdir would move SimteGen's other threads too. None
    when main or the run is out of reach — the callers fail closed."""
    import io
    import shutil
    import subprocess
    import tarfile
    import tempfile

    ref = ref or _main_ref()
    if not ref:
        return None
    tmp = Path(tempfile.mkdtemp(prefix="simtegen-porovnani-"))
    try:
        try:
            beh = subprocess.run(["git", "archive", "--format=tar", ref, "--", MANIFEST.as_posix(), WEB.as_posix()],
                                 cwd=str(koren), capture_output=True, timeout=120)
        except (OSError, subprocess.SubprocessError):
            return None
        if beh.returncode != 0:
            return None
        with tarfile.open(fileobj=io.BytesIO(beh.stdout)) as tar:
            for clen in tar.getmembers():
                # Only plain files inside the copy.
                cesta = Path(clen.name)
                if not clen.isfile() or cesta.is_absolute() or ".." in cesta.parts:
                    continue
                cil = tmp / cesta
                cil.parent.mkdir(parents=True, exist_ok=True)
                cil.write_bytes(tar.extractfile(clen).read())
        for soubor in _ZE_SABLONY:
            zdroj = Path(sablona) / soubor
            if zdroj.is_file():
                (tmp / soubor).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(zdroj, tmp / soubor)
        try:
            beh = subprocess.run([sys.executable, "-E", "-s", "-B", "-X", "utf8",
                                  str(Path(generator or __file__).resolve()), _STRANKY_ARG],
                                 cwd=str(tmp), capture_output=True, timeout=120)
        except (OSError, subprocess.SubprocessError):
            return None
        if beh.returncode != 0:
            return None
        data = json.loads(beh.stdout.decode("utf-8"))
        return {d: (str(v[0]), v[1] if isinstance(v[1], str) else None) for d, v in data.items()}
    except (OSError, ValueError, tarfile.TarError, KeyError, IndexError, TypeError):
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _stranky_pro_porovnani() -> int:
    """The child of stranky_ze_sablony: the pages with notice rendered from
    the manifest in the working directory, as JSON on stdout."""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    vystup = {d: [_NOVE_STRANKY[d](manifest), _NOVE_STRANKY_EN[d](manifest)] for d in _NOVE_STRANKY}
    sys.stdout.buffer.write(json.dumps(vystup).encode("utf-8"))
    return 0


def _receno_od(dokument: str, drive: str | None, casti) -> bool:
    """A substantive row since `drive` that this customer is told of: one
    without parts (about the whole document, or no summary — CI stops it)
    or with a part among `casti` (porovnej; None or () = none of them)."""
    for radek in _radky_od(dokument, drive):
        if radek[2] == "redakcni":
            continue
        shrnuti = _shrnuti(radek)
        if shrnuti is None or any(c.get("cast") is None or c["cast"] in (casti or ()) for c in shrnuti):
            return True
    return False


def _vecna_od(dokument: str, drive: str | None) -> bool:
    """A substantive version since `drive`, which the customer had seen,
    of a document the 30 days' notice binds. A version older than the
    table (2.1 before 9. 12. 2026) counts every row. Substantive is all that
    is not marked "redakcni" in so many words: a kind mistyped must not
    join a running notice (vydani), and it has no summary — CI stops it."""
    if dokument not in _S_OZNAMENIM or not drive:
        return False
    return any(r[2] != "redakcni" for r in _radky_od(dokument, drive))


_DEN = re.compile(r"\d{4}-\d{2}-\d{2}")
_STRANKY = {"zasady": "web/zasady.html", "podminky": "web/podminky.html",
            "dpa": "web/zpracovatelska-smlouva.html", "smazani": "web/smazani-uctu.html",
            "zaznam": "ZAZNAM_O_ZPRACOVANI.md"}
# How old a stamp may be when CI first sees it on a branch: SimteGen stamps
# at the gate and pushes within the hour, and re-stamps a waiting PR after
# manifest_pr.STARE_RAZITKO_DNI — the margin is for a CI run on a branch
# merged with main days later.
_CERSTVE_RAZITKO_DNI = 7


def _ma_ref(ref: str) -> bool:
    import subprocess

    try:
        return subprocess.run(["git", "rev-parse", "--verify", "-q", ref + "^{commit}"],
                              capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


_MAIN_REF: dict[str, str] = {}


def _v_koreni_repozitare() -> bool:
    """The working directory is the top of a git repository — a product."""
    import subprocess

    try:
        beh = subprocess.run(["git", "rev-parse", "--show-prefix"], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return beh.returncode == 0 and not beh.stdout.strip()


def _main_ref() -> str | None:
    """origin/main, else main; in CI (the checkout holds only the branch)
    one shallow fetch of main — the product repositories are public, no
    credentials — and then FETCH_HEAD, never one we did not fetch ourselves
    (actions/checkout leaves the BRANCH there: the branch compared with
    itself). Remembered per working directory."""
    import subprocess

    kde = os.getcwd()
    if kde not in _MAIN_REF:
        # Only at the top of a repository: a product. The template inside
        # SimteGen's repository (sablona_pamet/) is a sample, not a product
        # that published anything — its main is SimteGen's.
        if not _v_koreni_repozitare():
            _MAIN_REF[kde] = ""
            return None
        ref = next((r for r in ("origin/main", "main") if _ma_ref(r)), "")
        if not ref and os.environ.get("GITHUB_ACTIONS") == "true":
            try:
                beh = subprocess.run(["git", "fetch", "-q", "--depth", "1", "origin", "main"],
                                     capture_output=True, timeout=120)
                ref = "FETCH_HEAD" if beh.returncode == 0 and _ma_ref("FETCH_HEAD") else ""
            except (OSError, subprocess.SubprocessError):
                ref = ""
        _MAIN_REF[kde] = ref
    return _MAIN_REF[kde] or None


def z_main(cesta: str) -> str | None:
    """A file as main has it in this repository; None without git, main or
    the file."""
    import subprocess

    ref = _main_ref()
    if ref is None:
        return None
    try:
        beh = subprocess.run(["git", "show", f"{ref}:{cesta}"], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return beh.stdout.decode("utf-8", "replace") if beh.returncode == 0 else None


def stav_main() -> tuple[dict, dict] | None:
    """(stamp on main, versions main's pages show), or None when main is
    out of reach (no git, a copy outside a repository)."""
    if _main_ref() is None:
        return None
    try:
        manifest = json.loads(z_main(MANIFEST.as_posix()) or "{}")
    except ValueError:
        manifest = {}
    razitko = manifest.get(_VYDANI) if isinstance(manifest, dict) and isinstance(manifest.get(_VYDANI), dict) else {}
    return razitko, verze_ze_stranek(z_main)


def play_pridan(manifest: dict) -> bool:
    """The working tree sells in the Google Play app and main does not: a
    live product's own Play module arrives with this branch (vydani,
    play_novy). Main out of reach counts as without Play — the callers ask
    only when they have main."""
    if not _play(manifest):
        return False
    try:
        na_main = json.loads(z_main(MANIFEST.as_posix()) or "{}")
    except ValueError:
        na_main = {}
    return not (isinstance(na_main, dict) and _play(na_main))


def _nevyplneny(text: str | None) -> bool:
    """The manifest as the template ships it: no name, no description and no
    stamp. All three — a released product has the stamp, and the three from
    before it have a name, so a product customers use never reads as new."""
    try:
        manifest = json.loads(text or "")
    except ValueError:
        return False
    return isinstance(manifest, dict) and "produkt" in manifest \
        and not any(manifest.get(klic) for klic in ("produkt", "popis", _VYDANI))


def verze_ze_stranek(cti) -> dict:
    """dokument → the version its page shows ("Verze X" the generator
    wrote), read by `cti(path) -> text | None`. {} while the manifest there
    is still the template's blank one: its pages are the sample, not what
    this product showed anybody. The version alone did not tell — a product
    founded before the template's last change, its first build not merged
    yet, read as a live one that showed the older version: its first
    manifest was then a "change" to announce, and with an older e-mail
    script the build stopped (test_ci_brana, 24. 12. 2026)."""
    if _nevyplneny(cti(MANIFEST.as_posix())):
        return {}
    verze = {}
    for dokument, cesta in _STRANKY.items():
        nalez = re.search(r"Verze:?\**\s+(\d+(?:\.\d+)+)", cti(cesta) or "")
        if nalez:
            verze[dokument] = nalez.group(1)
    return verze


def vydani_nesedi(manifest: dict, dnes=None, main: tuple[dict, dict] | None = None,
                  umi: bool | None = None, porovnej=None, play_novy: bool = False,
                  vlastni: dict | None = None, dorovnani: dict | None = None) -> list[str]:
    """CI (kontrola_manifestu): the stamp against the template and against
    MAIN. A stamp naming another version than the template's; a document
    main had stamped, or had shown in an older version, without a stamp; a
    stamp main had and the branch changed; a new stamp whose date does not
    follow from its own day and from main (vydani), or whose day is not
    recent; a notice without the previous wording beside the page. Without
    main in reach only the first — the template's own sample and a copy
    outside git have nothing to compare with. `umi`: the app can show the
    notice (umi_oznamit, read from the working tree by default).
    `porovnej` (porovnani — main's wording against the branch's page): the
    product's own change is checked too — what does not change is no
    notice, and the stamp's "casti" are the parts whose text is new.
    `play_novy` (play_pridan): the branch adds the Google Play purchase —
    the policy and the terms then owe its notice even where main's stamp
    names the current version (vydani). `vlastni` (vlastni_proti_main): so
    does every document the product's own manifest changes. `dorovnani`
    (dorovnani_vetve): the one-time correction the branch brings."""
    from datetime import date, timedelta

    dnes = dnes or date.today()
    if umi is None:
        umi = umi_oznamit()
    zaznam = manifest.get(_VYDANI) if isinstance(manifest.get(_VYDANI), dict) else {}
    if _VYDANI in manifest and not isinstance(manifest[_VYDANI], dict):
        return [f"data-manifest.json: {_VYDANI} musí být objekt — razítko píše SimteGen, needituj ho."]
    chyby = []
    vlastni = vlastni or {}
    if dorovnani is not None and not dorovnani_sedi(dorovnani):
        chyby.append("jednorázové dorovnání: předchozí znění na větvi není to, které zákazníci měli")
    stoji = zastaveno_vlastni(vlastni, *main, umi=umi) if main is not None else {}
    for dokument, radky in VERZE_DOKUMENTU.items():
        verze = radky[-1][0]
        b = zaznam.get(dokument)
        if b is not None and (not isinstance(b, dict) or not _sedi_verze(b.get("verze"), dokument)
                              or not _DEN.fullmatch(str(b.get("od") or ""))
                              or not _DEN.fullmatch(str(b.get("vydano") or ""))
                              or (_OZNAMIT_DO in b and not _DEN.fullmatch(str(b[_OZNAMIT_DO] or "")))
                              or (_OD_ZVEREJNENI in b and b[_OD_ZVEREJNENI] is not True)
                              or (_VLASTNI in b and not (_vlastni_ok(b[_VLASTNI]) and b.get("drive")))
                              or any(k in b and _zaklad_verze(b[k]) not in [r[0] for r in radky]
                                     for k in (_OZNAMENO, _DEN_OZNAMEN))):
            chyby.append(f"{dokument}: razítko neodpovídá verzi {verze} šablony")
            continue
        if main is None:
            continue
        razitko_main, stranky_main = main
        m = razitko_main.get(dokument) if isinstance(razitko_main.get(dokument), dict) else None
        drive = stranky_main.get(dokument)
        if b is None:
            if m or (drive and drive != verze):
                chyby.append(f"{dokument}: chybí razítko, ač ho main má nebo ukazuje starší verzi {drive}")
            continue
        if b.get("drive") and dokument in _STRANKY_OZNAMENI:
            cesta = archiv(_STRANKY_OZNAMENI[dokument][0], str(b["drive"]))
            if not cesta.exists():
                chyby.append(f"{dokument}: chybí předchozí znění {cesta.as_posix()} — oznámení změny bez něj "
                             "neplatí")
            casti = b.get("casti")
            if casti is not None and (not isinstance(casti, list) or not set(casti) <= set(_CASTI) | {_PLAY, *_UZ_ZMENA}):
                chyby.append(f"{dokument}: části shrnutí {casti!r} — razítko píše SimteGen")
                casti = None
            # As the bar and the e-mail tell it (vykresli_zmenu): a waiting
            # notice may open with _SPOLECNE_VETA, which counts to the limit.
            zmena = zmena_textu(dokument, str(b["drive"]), casti, ceka=_OZNAMIT_DO not in b,
                                vlastni=b.get(_VLASTNI))
            if not zmena:
                chyby.append(f"{dokument}: věcná změna od verze {b['drive']} nemá shrnutí změny (zmena cs/en "
                             "ve VERZE_DOKUMENTU šablony) — oznámení musí říct, co se mění")
            elif max(len(zmena["cs"]), len(zmena["en"])) > _ZMENA_MAX:
                chyby.append(f"{dokument}: shrnutí změny od verze {b['drive']} má {len(zmena['cs'])}/"
                             f"{len(zmena['en'])} znaků (cs/en), víc než {_ZMENA_MAX} — e-mail i lišta by ho "
                             "vynechaly; zkrať shrnutí ve VERZE_DOKUMENTU šablony")
            for i, stranka in enumerate(_STRANKY_OZNAMENI[dokument]):
                cesta = archiv(stranka, str(b["drive"]))
                if cesta.exists() and cesta.read_text(encoding="utf-8") != archivni_stranka(
                        cesta.read_text(encoding="utf-8"), stranka, b["od"], en=bool(i), hned=_hned_verze(b)):
                    chyby.append(f"{dokument}: předchozí znění {cesta.as_posix()} uvádí jiný den než stránka "
                                 f"(účinnost {b['od']}) nebo odkazuje na starší, už smazané znění — "
                                 "spusť vykresli_zasady.py")
        if dokument in stoji:
            chyby.append(f"{dokument}: věcná změna z manifestu produktu a " + _PROC_STOJI[stoji[dokument]]
                         + " — do té doby zůstává verze z main")
            continue
        if m and _sedi_verze(m.get("verze"), dokument) and not (play_novy and dokument in _PLAY_DOKUMENTY) \
                and not (dokument in vlastni and _uz_ukazano(dokument, razitko_main, stranky_main)):
            if b != m and not _vyvoj_razitka(m, b, dnes):
                chyby.append(f"{dokument}: razítko z main se změnilo (main {m.get('od')}, větev {b.get('od')})")
            continue
        if not umi and dokument in zastaveno(razitko_main, stranky_main, porovnej):
            chyby.append(f"{dokument}: věcná změna u produktu, který text už ukazoval, a aplikace ji neumí "
                         "oznámit (web/simtegen.js ze šablony) — do té doby zůstává verze z main")
            continue
        vydano = date.fromisoformat(b["vydano"])
        cekane = vydani({_VYDANI: razitko_main}, vydano, stranky_main, porovnej=porovnej,
                        play_novy=play_novy, vlastni=vlastni)[dokument]
        ocekavane = cekane["od"]
        if b["verze"] != cekane["verze"]:
            chyby.append(f"{dokument}: verze {b['verze']} — main a změny této větve dávají {cekane['verze']}")
        elif b["od"] != ocekavane:
            chyby.append(f"{dokument}: účinnost {b['od']} — z vydání {b['vydano']} a main vychází {ocekavane}")
        elif b.get("drive") != cekane.get("drive"):
            chyby.append(f"{dokument}: předchozí verze {b.get('drive')} — main ukazoval {cekane.get('drive')}"
                         + (" (text produktu se nezměnil, není co oznamovat)" if porovnej and not cekane.get("drive")
                            else ""))
        elif b.get(_OZNAMIT_DO) != cekane.get(_OZNAMIT_DO):
            chyby.append(f"{dokument}: oznámení do {b.get(_OZNAMIT_DO)} — z vydání {b['vydano']} a main vychází "
                         f"{cekane.get(_OZNAMIT_DO)} (změna platná hned jen podle _BEZ_LHUTY šablony)")
        elif b.get(_OD_ZVEREJNENI) != cekane.get(_OD_ZVEREJNENI):
            chyby.append(f"{dokument}: značka „od zveřejnění“ {b.get(_OD_ZVEREJNENI)} — z vydání {b['vydano']} "
                         f"a main vychází {cekane.get(_OD_ZVEREJNENI)} (jen změna podle _BEZ_LHUTY šablony)")
        elif b.get(_OZNAMENO) != cekane.get(_OZNAMENO):
            chyby.append(f"{dokument}: oznámeno pod verzí {b.get(_OZNAMENO)} — z vydání {b['vydano']} a main "
                         f"vychází {cekane.get(_OZNAMENO)} (zákazníci by dostali oznámení dvakrát, nebo vůbec)")
        elif b.get(_DEN_OZNAMEN) != cekane.get(_DEN_OZNAMEN):
            chyby.append(f"{dokument}: den účinnosti oznámen pod verzí {b.get(_DEN_OZNAMEN)} — z main vychází "
                         f"{cekane.get(_DEN_OZNAMEN)}")
        elif porovnej is not None and b.get("casti") != cekane.get("casti"):
            chyby.append(f"{dokument}: části shrnutí {b.get('casti')} — změna textu produktu proti main dává "
                         f"{cekane.get('casti')}")
        elif b.get(_VLASTNI) != cekane.get(_VLASTNI):
            chyby.append(f"{dokument}: vlastní změna produktu v razítku neodpovídá manifestu proti main")
        elif vydano > dnes + timedelta(days=1):
            chyby.append(f"{dokument}: razítko z {b['vydano']} je z budoucnosti — vydání se datuje dnem, kdy "
                         "SimteGen texty generuje")
        elif vydano < dnes - timedelta(days=_CERSTVE_RAZITKO_DNI):
            chyby.append(f"{dokument}: razítko z {b['vydano']} je staré — po merge by stránka ukázala "
                         "den účinnosti v minulosti")
    if not chyby:
        return []
    return [f"data-manifest.json: {_VYDANI}: {chyba} — razítko vydání píše SimteGen, když generátor spouští "
            "nad produktem (needituj ho ručně)." for chyba in chyby]


def _vyvoj_razitka(m: dict, b: dict, dnes) -> bool:
    """The two ways a stamp main has may change on a branch, both from
    vydani(): a notice whose day has come drops "drive" (its archive goes),
    and a notice still waiting — or held past its day (drzet) — gets a
    later day in the future (never earlier) with a fresh "vydano" —
    SimteGen's answer to e-mails that did not all go out
    (manifest_pr.posun_tick). A later day only lengthens the customer's
    notice, so CI need not know why; a day moved without a new "vydano"
    is a hand edit, not SimteGen's run. Keeping "drive" past the day is the
    stamp unchanged: nothing to allow.

    Known limit (the review of #419, round 5): dropping "drive" past the
    day passes for a held notice too — the product's CI does not know the
    hold (SimteGen's setting). Only a stolen token and a merge get there:
    every stamp SimteGen runs carries the hold. Accepted knowingly."""
    from datetime import date, timedelta

    if not m.get("drive") or not _DEN.fullmatch(str(m.get("od") or "")):
        return False
    if _OZNAMIT_DO in m:
        # In force already: the only change is its notice ending (vydani);
        # the mark _OD_ZVEREJNENI stays, so b keeps it like main.
        konec = str(m.get(_OZNAMIT_DO) or "")
        return (b == {k: v for k, v in m.items() if k not in _KLICE_OZNAMENI}
                and (not _DEN.fullmatch(konec) or date.fromisoformat(konec) <= dnes))
    if b == {k: v for k, v in m.items() if k not in _KLICE_OZNAMENI}:
        return date.fromisoformat(m["od"]) <= dnes
    try:
        vydano = date.fromisoformat(str(b.get("vydano")))
    except ValueError:
        return False
    return (set(b) == set(m) and b.get("drive") == m["drive"] and b.get("verze") == m.get("verze")
            and b.get(_OZNAMENO) == m.get(_OZNAMENO) and b.get(_DEN_OZNAMEN) == m.get(_DEN_OZNAMEN)
            and b.get(_VLASTNI) == m.get(_VLASTNI)
            and _DEN.fullmatch(str(b.get("od") or "")) is not None and b["od"] > max(m["od"], dnes.isoformat())
            and str(b["vydano"]) > str(m.get("vydano") or "")
            and dnes - timedelta(days=_CERSTVE_RAZITKO_DNI) <= vydano <= dnes + timedelta(days=1))


# ── The product's own change (its manifest) ───────────────────────────
# The rows of VERZE_DOKUMENTU know only the template's wording. A build that
# adds a processor or a purpose to the product's manifest changes the same
# pages, and until 24. 12. 2026 they kept their number: Kusovník showed two
# wordings of the policy as 2.9 and of the DPA as 2.8, the second with no
# word to its customers. Such a change now gets its own number — the
# template's version and an order, 2.9 → 2.9.1 → 2.9.2 — and, when it is
# substantive, the same notice as the template's: the full term, the e-mail,
# the bar, the previous wording beside the page. The next version of the
# template (2.10) starts the order anew. The truth is main's stamp: a branch
# neither makes a number up nor takes one back, and of two builds stamped
# 2.9.1 the second fails CI after the first merges, until the daily re-stamp
# gives it 2.9.2.
#
# What counts is decided by code from the items of the two manifests, the
# way SimteGen's gate does it (recenzent.zmeny_zpracovani; the test holds the
# two together), not from the pages: the page mixes the template's words
# with the product's. Not counted: what the template's refresh writes into
# the manifest itself (_SABLONA_*), the AI module in its own words
# (_AI_POLOZKY — opt-in: every account consents to its texts first) and the Play purchase new to the product
# (_PLAY_BEZ_LHUTY) — each has rules of its own — and the firm's identity
# (kontakt.py keeps it equal in every product).
_VLASTNI = "vlastni"
# In the e-mail script (.github/nastroje/upominky.py): it can put together
# the summary of a product's own change. An older one refuses such a summary
# as not the template's, and no customer would hear of the change
# (umi_rozeslat).
_ZNACKA_ROZESILKY = "pravni_vydani.vlastni"
_ROZESILKA = Path(".github") / "nastroje" / "upominky.py"
# (the manifest's key, the item's name): the same four as recenzent._ZPRACOVANI.
_POLOZKY_DRUHY = (("sluzby_treti_strany", "nazev"), ("ukladame", "entita"), ("cookies", "nazev"),
                  ("uloziste_v_prohlizeci", "nazev"))
# Single values of the manifest the pages print, with the documents they are in.
_JEDNOTLIVE = {"ucetni": ("zasady", "zaznam"), "retence_logy": ("zasady", "zaznam"),
               "retence_podpora": ("zasady", "smazani", "zaznam"), "retence_doklady": ("zasady", "zaznam"),
               "obsah_zakaznika_popis": ("dpa", "zaznam"), "subjekty_obsahu": ("dpa", "zaznam"),
               "zkusebni_dni": ("podminky",), "balancni_test": ("zaznam",)}
# The AI module's items (moduly/ai/manifest.json) by what the pages print of
# each (_otisk_polozky), today's first, then the older words a product may
# still have. Only those words are the module's: a purpose of Amazon Web
# Services the build wrote itself is the product's change like any other (the
# review of #524, 3 — it changed the policy and the DPA in silence). The test
# holds the first of each to the module.
_AI_POLOZKY = {
    ("ukladame", "ai_ucty"): ("3b7c1085d44574f1", "68a0b4666d97f057"),
    ("ukladame", "ai_kredity"): ("4a7fb07aad0da747",),
    ("ukladame", "ai_pouziti"): ("2a113efa479f7af6",),
    ("sluzby_treti_strany", "Amazon Web Services"): ("6c689efb3355f16e", "c841f071af49a5d1"),
}
# What SimteGen's template refresh writes into a product's manifest by itself
# (stavitel._doplnit_manifest) and the Play module's items (stavitel.
# PLAY_MANIFEST): no product's change. The generator in the product's CI
# cannot ask SimteGen, so the words are here; tests/test_vlastni_zmena.py runs
# the refresh and fails when it writes something this does not know — then
# somebody has to decide whether the new words need a row in VERZE_DOKUMENTU.
#
# Sentences it appends to the end of the product's own words.
_SABLONA_VETY = {
    ("sluzby_treti_strany", "Resend", "ucel"): (
        "upozornění na konec zkušebního a předplaceného období", "upozornění na konec zkušebního období",
        "upozornění na konec předplaceného období", "odpovědi na hlášení",
        "potvrzení přijetí odstoupení od smlouvy"),
    ("sluzby_treti_strany", "Resend", "ucel_en"): ("acknowledgements of a withdrawal from the contract",),
    ("ukladame", "predplatne", "ucel"): (
        "upozornění e-mailem týden před koncem předplaceného období (jen při platbě fakturou, nejvýš jednou za "
        "období; žádná reklama)",),
    ("ukladame", "hlaseni", "ucel"): (
        "o odpovědi vás upozorníme e-mailem (s textem odpovědi, nejvýš jednou za odpověď)",),
    ("ukladame", "odstoupeni", "pole"): (
        "o odstoupení vznikne i hlášení pro podporu s označením smlouvy, časem a číslem odstoupení (bez vašeho "
        "jména), které se předává šifrovaně přes GitHub, roztřídí ho asistent s umělou inteligencí a vyřídí "
        "člověk",),
    ("ukladame", "odstoupeni", "en.pole"): (
        "a support report is also created with the contract, the time and the number of the withdrawal (without "
        "your name); it is passed on encrypted via GitHub, sorted by the AI assistant and handled by a person",),
    ("ukladame", "upominky", "ucel"): (
        "a aby otázka, proč nepokračujete, šla za každé skončené období zodpovědět jen jednou (pamatujeme si, že "
        "jste odpověděli, ne co)",
        "a aby oznámení změny podmínek nebo zásad odešlo každému účtu e-mailem nejvýš jednou",
        "aby se prosba o hodnocení v Google Play ukázala v aplikaci nejvýš dvakrát (jen po opakované platbě, "
        "nikdy e-mailem)"),
    ("ukladame", "uzivatele", "pole"): ("jazyk aplikace",),
    ("ukladame", "prihlasovaci_odkazy", "pole"): ("jazyk aplikace",),
}
# Words it puts in place of the product's (without the sentences above).
_SABLONA_TEXTY = {
    ("ukladame", "upominky", "ucel"): (
        "aby každé upozornění na konec zkušebního nebo předplaceného období a každý e-mail s odpovědí na hlášení "
        "odešel nejvýš jednou"),
    ("ukladame", "relace", "retence"): "30 dní od posledního použití aplikace, nejdéle 90 dní od přihlášení",
    ("cookies", "__Host-relace", "trvani"): "30 dní od posledního použití, nejdéle 90 dní",
    ("cookies", "relace", "trvani"): "30 dní od posledního použití, nejdéle 90 dní",
}
# Items it adds whole: a fingerprint of what the pages print of each
# (_otisk_polozky), sentences above aside.
_SABLONA_POLOZKY = {
    ("ukladame", "zkusebni_doba"): "92d5c8ee76af0008",
    ("ukladame", "upominky"): "beb0a7c8d155d99d",
    ("ukladame", "ukazkova_data"): "5d84ba8b646b84d0",
    ("ukladame", "odstoupeni"): "b37dc6bde6056abf",
    ("ukladame", "play_nakupy"): "259c70f1ebd3119d",
    ("sluzby_treti_strany", "Google Play"): "22dc9127763bfc9d",
    ("cookies", "aplikace"): "15c8548aede06370",
}


def _zaklad_verze(verze) -> str:
    """The template's version under a product's own number: 2.9.1 → 2.9."""
    return ".".join(str(verze or "").split(".")[:2])


def _poradi_verze(verze) -> int:
    """The order of the product's own change in its number: 2.9 → 0,
    2.9.1 → 1. A number, never text: 2.9.10 is newer than 2.9.9."""
    casti = str(verze or "").split(".")
    return int(casti[2]) if len(casti) == 3 and casti[2].isdigit() else 0


def _sedi_verze(verze, dokument: str) -> bool:
    """The number belongs to the template's current version of `dokument`:
    that version itself, or the product's own change under it."""
    return (re.fullmatch(r"\d+\.\d+(?:\.[1-9]\d*)?", str(verze or "")) is not None
            and _zaklad_verze(verze) == VERZE_DOKUMENTU[dokument][-1][0])


def _jeden_radek(hodnota) -> str:
    return " ".join(str(hodnota if hodnota is not None else "").split())


def _slova(text: str) -> str:
    """The words alone: case and punctuation aside, except between digits
    ("1,5" is not "15", "1-2" is not "12")."""
    return " ".join(re.sub(r"(?<!\d)[^\w\s%<>≤≥+=]|[^\w\s%<>≤≥+=](?!\d)", " ", text.casefold()).split())


def _bez_vet_sablony(klic: tuple, text: str) -> tuple[str, frozenset]:
    """(the product's own words, the template's sentences at their end)."""
    vety, nalezene = _SABLONA_VETY.get(klic, ()), set()
    while True:
        text = re.sub(r"(?:[\s.;,]|(?<=\s)(?:a|and)(?=\s*$))+$", "", text)
        veta = next((v for v in vety if text.endswith(v)), None)
        if veta is None:
            return text, frozenset(nalezene)
        nalezene.add(veta)
        text = text[:-len(veta)]


def _tisk_polozky(druh: str, x: dict) -> dict[str, str]:
    """What the pages print of an item (its name aside), on one line each.
    The defaults the renderers fill in are filled in here too: saying the
    default in words is no change."""
    en = x.get("en") if isinstance(x.get("en"), dict) else {}
    if druh == "sluzby_treti_strany":
        tisk = {"ucel": x.get("ucel"), "dpa": x.get("dpa"), "ucel_en": x.get("ucel_en")}
    elif druh == "cookies":
        tisk = {"ucel": x.get("ucel"), "trvani": x.get("trvani")}
    elif druh == "uloziste_v_prohlizeci":
        tisk = {"ucel": x.get("ucel"), "trvani": x.get("trvani"), "en.ucel": en.get("ucel"),
                "en.trvani": en.get("trvani")}
    else:
        tisk = {"role": x.get("role") if _role_zpracovatel(x) else "", "ucel": x.get("ucel"), "pole": x.get("pole"),
                "retence": x.get("retence"), "zaklad": x.get("zaklad") or "plnění smlouvy",
                "zaklad_cl": x.get("zaklad_cl") or "čl. 6/1/b — plnění smlouvy",
                "subjekty": x.get("subjekty") or "zákazníci služby",
                **{f"en.{k}": en.get(k) for k in ("ucel", "pole", "zaklad", "retence")}}
    return {k: _jeden_radek(v) for k, v in tisk.items()}


def _dokumenty_pole(druh: str, pole: str, zpracovatel: bool) -> tuple[str, ...]:
    """The documents that print `pole` of an item of `druh`."""
    if druh == "sluzby_treti_strany":
        return ("zasady", "dpa") if pole == "ucel_en" else ("zasady", "dpa", "zaznam") if pole != "dpa" \
            else ("zasady", "dpa")
    if druh != "ukladame":
        return ("zasady",)
    if pole in ("zaklad_cl", "subjekty"):
        return () if zpracovatel else ("zaznam",)
    if pole.startswith("en."):
        return () if zpracovatel and pole in ("en.pole", "en.zaklad") else ("zasady",)
    if pole == "zaklad":
        return () if zpracovatel else ("zasady",)
    return ("zaznam",) if zpracovatel and pole == "pole" else ("zasady", "zaznam")


def _otisk_polozky(druh: str, jmeno: str, tisk: dict) -> str:
    """The fingerprint of an item as printed, the template's appended
    sentences aside (_SABLONA_POLOZKY)."""
    texty = [f"{pole}={_bez_vet_sablony((druh, jmeno, pole), text)[0]}" for pole, text in sorted(tisk.items()) if text]
    return hashlib.sha256("\n".join(texty).encode("utf-8")).hexdigest()[:16]


def _polozky_manifestu(manifest: dict, drafty) -> dict[str, dict[str, dict]]:
    """{kind: {name: item}} as the pages list them: Anthropic beside the
    declared processors, without Google Play (no processor of ours, and its
    item is printed nowhere), the drafts `drafty` (koncepty) under the
    template's name and without a term of their own."""
    vysledek: dict[str, dict[str, dict]] = {}
    for druh, klic in _POLOZKY_DRUHY:
        seznam = _zpracovatele({**manifest, druh: manifest.get(druh) if isinstance(manifest.get(druh), list) else []}) \
            if druh == "sluzby_treti_strany" else manifest.get(druh)
        polozky: dict[str, dict] = {}
        for x in seznam if isinstance(seznam, list) else []:
            jmeno = _jeden_radek(x.get(klic)) if isinstance(x, dict) else ""
            if not jmeno:
                continue
            if druh == "uloziste_v_prohlizeci":
                koncept = koncept_deklarace(jmeno, list(drafty))
                if jmeno == _VOLBA or koncept in polozky:
                    continue
                if koncept is not None:
                    jmeno, x = _KONCEPT + koncept, {**x, "trvani": ""}
            # The same name twice is two lines on the page.
            while jmeno in polozky:
                jmeno += "\u00a0"
            polozky[jmeno] = x
        if druh == "uloziste_v_prohlizeci":
            for koncept in drafty:
                polozky.setdefault(_KONCEPT + koncept, {})
        vysledek[druh] = polozky
    return vysledek


def _hodnota(manifest: dict, klic: str) -> tuple[str, str]:
    """(Czech, English) of a single value as the pages print it."""
    vychozi = {"retence_logy": RETENCE_LOGY, "retence_podpora": RETENCE_PODPORA, "retence_doklady": "10 let",
               "zkusebni_dni": "30", "balancni_test": BALANCNI_TEST}
    if klic == "ucetni" and not _ucetni_externi(manifest):
        return "", ""
    return (_jeden_radek(manifest.get(klic) or vychozi.get(klic)),
            _jeden_radek(manifest.get(klic + "_en")) if klic in ("obsah_zakaznika_popis", "subjekty_obsahu") else "")


# The summary's own limits: a name longer than this, or a purpose, is left
# out of it whole (never cut) and the shorter words stand.
_NAZEV_MAX = 80
_POPIS_MAX = 300
# What a mail program or a page could turn into a link, an address or a tag:
# the summary goes to customers under the firm's name.
_NENI_TEXT = re.compile(r"[<>@\\{}\[\]`|]|://|www\.|(?:[\w-]+\.)+[^\W\d_]{2,}", re.I)


def _do_vety(text, nejvys: int) -> str:
    """A piece of the manifest fit for the summary — one line, no markup,
    no link, no control or invisible character — or "" when it is not:
    then the summary says it without it. The names the customer reads are
    the builder's words; the page itself shows them whole."""
    import unicodedata

    text = "".join(" " if unicodedata.category(z) in ("Cc", "Zl", "Zp", "Zs") else z for z in str(text or ""))
    text = _jeden_radek(text).strip(" .;,:")
    if not text or len(text) > nejvys or any(unicodedata.category(z)[0] == "C" for z in text) \
            or _NENI_TEXT.search(text):
        return ""
    return text


def _vety_ucelu(text: str) -> list[str]:
    """The clauses of a purpose: cut at "; " outside parentheses."""
    casti, hloubka, zacatek = [], 0, 0
    for i, znak in enumerate(text):
        hloubka += {"(": 1, ")": -1}.get(znak, 0)
        if text.startswith("; ", i) and hloubka <= 0:
            casti.append(text[zacatek:i])
            zacatek = i + 2
    return [c.strip() for c in (*casti, text[zacatek:]) if c.strip()]


def _co_noveho(stary: str, novy: str, novy_en: str) -> tuple[str, str]:
    """(Czech, English) of what is new in a changed purpose: the clauses
    the old one had not (a clause beginning with the same words is the old
    one reworded, and said to be), else the whole new purpose. The English
    is the same clauses of the English purpose when it has as many, else the
    Czech words marked. ("", "") when it would not fit (_do_vety)."""
    zacatek = lambda c: _slova(c).split()[:4]  # noqa: E731
    drive, ted, ted_en = _vety_ucelu(stary), _vety_ucelu(novy), _vety_ucelu(novy_en)
    pridane = [i for i, c in enumerate(ted) if zacatek(c) not in [zacatek(d) for d in drive]]
    jen_pridano = all(zacatek(d) in [zacatek(c) for c in ted] for d in drive)
    if not (pridane and jen_pridano):
        pridane, jen_pridano = list(range(len(ted))), False
    upraveno = jen_pridano and {_slova(d) for d in drive} != {_slova(c) for i, c in enumerate(ted) if i not in pridane}
    cs = _do_vety("; ".join(ted[i] for i in pridane), _POPIS_MAX)
    if not cs:
        return "", ""
    en = _do_vety("; ".join(ted_en[i] for i in pridane), _POPIS_MAX) if len(ted) == len(ted_en) else ""
    en = en or _en_text(cs)
    return (("nově i " if jen_pridano else "nově ") + cs + ("; dosavadní účel je popsaný jinak" if upraveno else ""),
            ("now also " if jen_pridano else "now ") + en
            + ("; the existing purpose is worded differently" if upraveno else ""))


def _jmeno_ven(druh: str, jmeno: str, x: dict) -> tuple[str, str]:
    """(Czech, English) name of an item for the summary, "" when it has
    none a customer can read. Stored data go by their purpose: the
    entity's name is the database's word."""
    if druh == "ukladame":
        en = x.get("en") if isinstance(x.get("en"), dict) else {}
        cs = _do_vety(x.get("ucel"), 2 * _NAZEV_MAX)
        sablona = _EN_ENTITY.get(jmeno, ("",))[0]
        return cs, _do_vety(en.get("ucel") or sablona, 2 * _NAZEV_MAX) or (_en_text(cs) if cs else "")
    if druh == "uloziste_v_prohlizeci" and jmeno.startswith(_KONCEPT):
        x = _do_vety(jmeno[len(_KONCEPT):], _NAZEV_MAX)
        return (f"rozepsaný formulář {x}", f"the form {x} being filled in") if x else ("", "")
    # "Mapy.cz" is a name a mail program makes a link of; its dot goes.
    nazev = _do_vety(re.sub(r"(?<=\w)\.(?=\w)", " ", jmeno), _NAZEV_MAX)
    return nazev, nazev


def _z_modulu_ai(druh: str, jmeno: str, stare: dict, nove: dict, ma_ai: bool) -> bool:
    """The item's change (or arrival, or its going away with the whole
    module) is the AI module's writing, not the product's (_AI_POLOZKY)."""
    znama = _AI_POLOZKY[(druh, jmeno)]
    otisky = [_otisk_polozky(druh, jmeno, _tisk_polozky(druh, d[jmeno])) if jmeno in d else None
              for d in (stare, nove)]
    return (otisky[0] is None or otisky[0] in znama) and (otisky[1] == znama[0] or (otisky[1] is None and not ma_ai))


def vlastni_zmeny(stary: dict, novy: dict, *, koncepty_stare=(), koncepty_nove=(), anglicky: bool = True,
                  play_novy: bool = False) -> dict[str, dict]:
    """{document: {"vecna": bool, "zmeny": [records for the stamp]}} — what
    the product's own manifest changes of the printed pages, `stary` being
    main's. A document that does not change is not there. With changed
    stored data also "jmena": {entity: its name (Czech, English) as it is
    now} — the record itself says the old one (_sloucit_vlastni).

    Substantive: a new, removed or changed item, a changed single value.
    Editorial (the number rises, nothing is announced): case, punctuation
    and the order; an item renamed with the same content — a processor only
    with the same domain, agreement and seat, else it is another recipient;
    and an English translation that was missing. A change of an English
    text the page already had is a change like any other: the reader who
    agreed to it reads English. In doubt substantive.

    `koncepty_*`: the drafts the product's pages ask for (koncepty) — they
    are printed too. `anglicky`: the branch speaks English; without it the
    English words are printed nowhere."""
    stare, nove = _polozky_manifestu(stary, koncepty_stare), _polozky_manifestu(novy, koncepty_nove)
    vysledek: dict[str, dict] = {}

    def zapis(dokumenty, vecna: bool, zaznam: dict | None = None) -> None:
        for dokument in dokumenty:
            v = vysledek.setdefault(dokument, {"vecna": False, "zmeny": []})
            if vecna:
                v["vecna"] = True
                v["zmeny"].append(zaznam)

    def zaznam(druh: str, jak: str, jmeno: str, x: dict, pole=(), popis=("", "")) -> dict:
        cs, en = _jmeno_ven(druh, jmeno, x)
        z = {"druh": druh, "jak": jak, "id": jmeno, "cs": cs, "en": en}
        if pole:
            z["pole"] = sorted(pole)
        if popis[0]:
            z["popis_cs"], z["popis_en"] = popis
        return z

    for druh, _ in _POLOZKY_DRUHY:
        s, n = stare[druh], nove[druh]
        mimo = {jmeno for (d, jmeno) in _AI_POLOZKY if d == druh and _z_modulu_ai(druh, jmeno, s, n, _ai(novy))} \
            if _ai(stary) or _ai(novy) else ()
        s, n = ({k: v for k, v in d.items() if k not in mimo} for d in (s, n))
        tisk_s, tisk_n = ({k: _tisk_polozky(druh, v) for k, v in d.items()} for d in (s, n))
        if not anglicky:
            for t in (*tisk_s.values(), *tisk_n.values()):
                for pole in [p for p in t if p.startswith("en.") or p.endswith("_en")]:
                    t[pole] = ""
        pryc, pridane = [k for k in s if k not in n], [k for k in n if k not in s]
        for jmeno in list(pridane):
            sablony = _SABLONA_POLOZKY.get((druh, jmeno))
            if sablony and (jmeno not in ("play_nakupy", "aplikace", "Google Play") or play_novy) \
                    and sablony == _otisk_polozky(druh, jmeno, tisk_n[jmeno]):
                pridane.remove(jmeno)
                continue
            for jine in pryc:
                if {k: _slova(v) for k, v in tisk_s[jine].items()} != {k: _slova(v) for k, v in tisk_n[jmeno].items()}:
                    continue
                if druh == "sluzby_treti_strany":
                    a, b = s[jine], n[jmeno]
                    kdo = [(_jeden_radek(z.get("domena")), _jeden_radek(z.get("dpa")), _zpracovatel_radek(z)[1:3],
                            _jeden_radek(z.get("sidlo")), _jeden_radek(z.get("zeme"))) for z in (a, b)]
                    if kdo[0] != kdo[1] or not any(kdo[0][:2]):
                        continue
                pryc.remove(jine)
                pridane.remove(jmeno)
                # The entity's name is printed only in the record.
                zapis(("zaznam",) if druh == "ukladame" else ("zasady", "dpa", "zaznam")
                      if druh == "sluzby_treti_strany" else ("zasady",), False)
                break
        vsude = ("zasady", "dpa", "zaznam") if druh == "sluzby_treti_strany" \
            else ("zasady", "zaznam") if druh == "ukladame" else ("zasady",)
        for jmeno in pridane:
            x = n[jmeno]
            popis = ("", "")
            if druh != "ukladame":
                cs = _do_vety(x.get("ucel"), _POPIS_MAX)
                en = x.get("en") if isinstance(x.get("en"), dict) else {}
                popis = (cs, _do_vety(x.get("ucel_en") or en.get("ucel"), _POPIS_MAX) or _en_text(cs)) if cs else popis
            zapis(vsude, True, zaznam(druh, "nove", jmeno, x, popis=popis))
        for jmeno in pryc:
            zapis(vsude, True, zaznam(druh, "pryc", jmeno, s[jmeno]))
        for jmeno in (k for k in n if k in s):
            a, b = tisk_s[jmeno], tisk_n[jmeno]
            zmenena: dict[str, set] = {}
            for pole in b:
                klic = (druh, jmeno, pole)
                if a[pole] == b[pole]:
                    continue
                (za, vety_a), (zb, vety_b) = _bez_vet_sablony(klic, a[pole]), _bez_vet_sablony(klic, b[pole])
                if vety_a <= vety_b and (za == zb or zb == _SABLONA_TEXTY.get(klic)):
                    continue  # the template's refresh wrote it
                if druh == "sluzby_treti_strany" and pole == "ucel" and "bez údajů o účtu" in a[pole] \
                        and b[pole] in _CS_SLUZBY_SABLONY.get(jmeno, ()):
                    continue  # so did it here (an untrue purpose of GitHub)
                zprac = _role_zpracovatel(s[jmeno]) and _role_zpracovatel(n[jmeno])
                dokumenty = _dokumenty_pole(druh, pole, zprac)
                preklad = pole.startswith("en.") or pole.endswith("_en")
                if _slova(a[pole]) == _slova(b[pole]) or (preklad and not a[pole]):
                    zapis(dokumenty, False)
                    continue
                for dokument in dokumenty:
                    zmenena.setdefault(dokument, set()).add(pole)
            for dokument, pole in zmenena.items():
                popis = ("", "")
                if "ucel" in pole:
                    popis = _co_noveho(a["ucel"], b["ucel"], b.get("ucel_en", b.get("en.ucel", "")))
                zapis((dokument,), True, zaznam(druh, "zmena", jmeno, n[jmeno] if druh != "ukladame" else s[jmeno],
                                                {p.replace("en.", "").replace("_en", "") for p in pole}, popis))
                if druh == "ukladame":
                    vysledek[dokument].setdefault("jmena", {})[jmeno] = _jmeno_ven(druh, jmeno, n[jmeno])
        if [k for k in s if k in n] != [k for k in n if k in s]:
            zapis(vsude, False)

    for klic, dokumenty in _JEDNOTLIVE.items():
        (a, a_en), (b, b_en) = _hodnota(stary, klic), _hodnota(novy, klic)
        if klic == "ucetni":
            # The policy says only that there is an outside accountant.
            if bool(a) != bool(b):
                zapis(dokumenty, True, {"druh": klic, "jak": "nove" if b else "pryc", "id": klic, "cs": "", "en": ""})
            elif a != b:
                zapis(("zaznam",), False)
            continue
        if _slova(a) != _slova(b) or (anglicky and a_en and _slova(a_en) != _slova(b_en)):
            zapis(dokumenty, True, {"druh": klic, "jak": "zmena", "id": klic, "cs": _do_vety(b, _NAZEV_MAX),
                                    "en": _do_vety(b_en or _en_cas(b), _NAZEV_MAX)})
        elif a != b:
            zapis(dokumenty, False)
        elif anglicky and a_en != b_en:
            zapis([d for d in dokumenty if d in _S_OZNAMENIM], False)
    return vysledek


def _sloucit_vlastni(drive: list, ted: list, jmena: dict[str, tuple[str, str]] | None = None) -> list:
    """The records of a waiting notice and of a new change as one list
    against the wording the customers have: added and then changed is still
    added, added and then removed is told as removed (they heard of it).

    Stored data are named by their purpose, so a changed purpose changes
    the name, and the new record carries main's — a purpose that was only
    ever announced. Still added = the name as it is now (`jmena`, from
    vlastni_zmeny), or the notice would promise a purpose the policy does
    not have (the firm's lawyer, 28. 12. 2026); anything else = the name
    the customers know, the waiting record's."""
    vysledek = {(z["druh"], z["id"]): z for z in drive}
    for z in ted:
        klic = (z["druh"], z["id"])
        puvodni = vysledek.get(klic)
        if puvodni is not None and puvodni["jak"] == "nove" and z["jak"] == "zmena":
            z = {**z, "jak": "nove"}
            z.pop("pole", None)
            z.pop("popis_cs", None), z.pop("popis_en", None)
        elif puvodni is not None and puvodni["jak"] == "pryc" and z["jak"] == "nove":
            z = {**z, "jak": "zmena", "pole": ["ucel"]}
        elif puvodni is not None and puvodni["jak"] == "zmena" and z["jak"] == "zmena":
            z = {**z, "pole": sorted({*puvodni.get("pole", ()), *z.get("pole", ())})}
            # The new text counts from main's purpose, not from the one the
            # customers know: after an earlier change of the purpose it would
            # say "now also" of an old one that is gone. The page has the whole.
            if "ucel" in puvodni.get("pole", ()):
                z.pop("popis_cs", None), z.pop("popis_en", None)
        if puvodni is not None and z["druh"] == "ukladame":
            cs, en = (puvodni["cs"], puvodni["en"]) if z["jak"] != "nove" else (jmena or {}).get(
                z["id"], (z["cs"], z["en"]))
            z = {**z, "cs": cs, "en": en}
        vysledek[klic] = z
    return list(vysledek.values())


def _vlastni_ok(zmeny) -> bool:
    """The stamp's records of a product's own change have the shape
    vlastni_zmeny gives them (the stamp is a file of the product)."""
    druhy = {d for d, _ in _POLOZKY_DRUHY} | set(_JEDNOTLIVE)
    return (isinstance(zmeny, list) and bool(zmeny) and all(
        isinstance(z, dict) and z.get("druh") in druhy and z.get("jak") in ("nove", "zmena", "pryc")
        and {"druh", "jak", "id", "cs", "en"} <= set(z) <= {"druh", "jak", "id", "cs", "en", "pole", "popis_cs",
                                                            "popis_en"}
        and all(isinstance(v, str) for k, v in z.items() if k != "pole")
        and isinstance(z.get("pole", []), list) and set(map(str, z.get("pole", []))) <= set(_POLE_VEN)
        and ("popis_cs" in z) == ("popis_en" in z) for z in zmeny))


# The summary's words: (Czech, English) heading of each group, the noun it is
# counted under, and the fields.
_SKUPINY = {
    ("sluzby_treti_strany", "nove"): ("Noví zpracovatelé", "New processors"),
    ("sluzby_treti_strany", "zmena"): ("Změna u zpracovatelů", "Changed for processors"),
    ("sluzby_treti_strany", "pryc"): ("Zpracovatelé, které už neuvádíme", "Processors no longer listed"),
    ("ukladame", "nove"): ("Nově ukládané údaje", "Newly stored data"),
    ("ukladame", "zmena"): ("Změna u ukládaných údajů", "Changed for stored data"),
    ("ukladame", "pryc"): ("Údaje, které už neuvádíme", "Stored data no longer listed"),
    ("cookies", "nove"): ("Nové cookies", "New cookies"),
    ("cookies", "zmena"): ("Změna u cookies", "Changed cookies"),
    ("cookies", "pryc"): ("Cookies, které už neuvádíme", "Cookies no longer listed"),
    ("uloziste_v_prohlizeci", "nove"): ("Nové položky v úložišti prohlížeče", "New items in the browser's storage"),
    ("uloziste_v_prohlizeci", "zmena"): ("Změna u položek v úložišti prohlížeče",
                                         "Changed items in the browser's storage"),
    ("uloziste_v_prohlizeci", "pryc"): ("Položky v úložišti prohlížeče, které už neuvádíme",
                                        "Items in the browser's storage no longer listed"),
    ("ucetni", "nove"): ("Fakturační údaje nově dostává i externí účetní",
                         "Billing data now also goes to an outside accountant"),
    ("ucetni", "pryc"): ("Fakturační údaje už nedostává externí účetní",
                         "Billing data no longer goes to an outside accountant"),
    ("retence_logy", "zmena"): ("Doba uložení provozních logů", "How long operational logs are kept"),
    ("retence_podpora", "zmena"): ("Doba uložení komunikace s podporou",
                                   "How long communication with support is kept"),
    ("retence_doklady", "zmena"): ("Doba uložení účetních dokladů", "How long accounting documents are kept"),
    ("obsah_zakaznika_popis", "zmena"): ("Mění se druhy údajů, které do služby vkládáte",
                                         "The kinds of data you put into the service change"),
    ("subjekty_obsahu", "zmena"): ("Mění se okruh osob, jejichž údaje do služby vkládáte",
                                   "The people whose data you put into the service change"),
    ("zkusebni_dni", "zmena"): ("Délka bezplatné zkušební doby ve dnech", "Length of the free trial in days"),
}
# Groups whose heading is the whole sentence.
_VETA_SAMA = ("ucetni", "obsah_zakaznika_popis", "subjekty_obsahu")
_POLE_VEN = {"ucel": ("účel", "purpose"), "pole": ("rozsah údajů", "data"), "retence": ("doba uložení", "retention"),
             "trvani": ("doba uložení", "retention"), "zaklad": ("právní základ", "legal basis"),
             "dpa": ("smlouva se zpracovatelem", "processor's agreement"), "role": ("naše role", "our role"),
             "zaklad_cl": ("právní základ", "legal basis"), "subjekty": ("okruh osob", "people concerned")}


def _vety_vlastnich(zmeny: list, uroven: int) -> dict[str, str]:
    """The product's own change in words, cs and en, put together by code:
    0 = names, fields and what is new in a purpose; 1 = names and fields;
    2 = kinds and counts. Never a sentence cut short: a longer one gives
    way to the next form whole (zmena_textu)."""
    texty = {}
    for i, j in enumerate(("cs", "en")):
        skupiny: dict[tuple, list] = {}
        for z in zmeny:
            skupiny.setdefault((z["druh"], z["jak"]), []).append(z)
        if uroven == 2:
            pocet = len(zmeny)
            texty[j] = (f"Mění se i údaje platné jen pro tuto aplikaci (počet: {pocet})." if j == "cs" else
                        f"Details that apply to this app only change too (number: {pocet}).")
            continue
        vety = []
        for (druh, jak), polozky in skupiny.items():
            nadpis = _SKUPINY.get((druh, jak), ("Další změna", "Another change"))[i]
            if druh in _VETA_SAMA:
                vety.append(f"{nadpis}.")
                continue
            jmena, beze_jmena = [], 0
            for z in polozky:
                jmeno = _do_vety(z[j], 3 * _NAZEV_MAX)
                if not jmeno:
                    beze_jmena += 1
                    continue
                popis = _do_vety(z.get(f"popis_{j}"), _POPIS_MAX + 40) if uroven == 0 else ""
                pole = ", ".join(dict.fromkeys(_POLE_VEN[p][i] for p in z.get("pole", ())
                                               if not (popis and p == "ucel")))
                if popis and jak == "zmena":
                    popis = f"{_POLE_VEN['ucel'][i]}: {popis}"
                vnitrek = "; ".join(x for x in (popis, pole) if x)
                if druh == "ukladame":
                    jmeno = f"„{jmeno}“" if j == "cs" else f"“{jmeno}”"
                jmena.append(f"{jmeno} ({vnitrek})" if vnitrek else jmeno)
            if beze_jmena:
                jmena.append((f"další, počet: {beze_jmena}" if j == "cs" else f"others, number: {beze_jmena}")
                             if jmena else (f"počet: {beze_jmena}" if j == "cs" else f"number: {beze_jmena}"))
            vety.append(f"{nadpis}: {', '.join(jmena)}.")
        texty[j] = " ".join(vety)
    return texty


def _s_vlastni(dokument: str, novy: dict, zaznam: dict, ukazano: str, dnes, zmena: dict) -> dict:
    """The stamp record `novy` (vydani's, from main's `zaznam`) when the
    product's own manifest changes the document on this branch (`zmena`,
    vlastni_zmeny). `ukazano`: the version main shows.

    The number: the template's new version is new to this product's
    customers as it is; under the version main already shows, the next
    order. Editorial: in force today; a notice of main's that waits or runs
    goes on as it was told (_OZNAMENO). Substantive: the full term from
    today, never earlier than a day already announced. A notice that waits
    (or one of today's) is joined — the customers still have its "drive",
    so the summary tells both, under a new number: they get a new e-mail
    with the new day. A running notice of a change already in force ends
    as it does under a substantive row of the template, and what it told is
    told on the same way: as what the previous wording has already
    (_uz_plati, vydani)."""
    from datetime import date, timedelta

    pod_stejnou = _zaklad_verze(ukazano) == VERZE_DOKUMENTU[dokument][-1][0]
    verze = f"{_zaklad_verze(ukazano)}.{_poradi_verze(ukazano) + 1}" if pod_stejnou else novy["verze"]
    vecna = zmena["vecna"] and dokument in _S_OZNAMENIM
    if not vecna and not pod_stejnou:
        return novy
    if not vecna and novy.get("drive"):
        return {**novy, "verze": verze, "vydano": dnes.isoformat(),
                _OZNAMENO: str(novy.get(_OZNAMENO) or zaznam["verze"])}
    od = dnes + timedelta(days=_lhuta()) if vecna else dnes
    if _DEN.fullmatch(str(novy.get("od") or "")):
        od = max(od, date.fromisoformat(novy["od"]))
    vysledek = {"verze": verze, "od": od.isoformat(), "vydano": dnes.isoformat()}
    if not vecna:
        return vysledek
    dnesni = not pod_stejnou and _OZNAMENO not in novy
    if novy.get("drive") and (_OZNAMIT_DO not in novy or dnesni):
        vysledek["drive"] = novy["drive"]
        if "casti" in novy:
            vysledek["casti"] = novy["casti"]
        vysledek[_VLASTNI] = _sloucit_vlastni(novy.get(_VLASTNI) or [], zmena["zmeny"], zmena.get("jmena"))
    else:
        rekli = novy["casti"] if novy.get("drive") and isinstance(novy.get("casti"), list) else ()
        vysledek.update(drive=ukazano, casti=sorted(_uz_plati(dokument, rekli)))
        vysledek[_VLASTNI] = zmena["zmeny"]
    return vysledek


def _koncepty_main(koren: Path, ref: str) -> list[str]:
    """koncepty() of main's web/ (git grep: exit 1 = none)."""
    import subprocess

    beh = subprocess.run(["git", "grep", "-hoE", r"data-koncept\s*=\s*[\"'][^\"']+[\"']", ref, "--", "web/*.html",
                          "web/*.htm", "web/*.js", "web/*.mjs", ":!web/simtegen.js"],
                         cwd=str(koren), capture_output=True, timeout=60)
    if beh.returncode > 1:
        raise subprocess.SubprocessError("git grep main")
    return sorted(set(_KONCEPT_ATRIBUT.findall(beh.stdout.decode("utf-8", "replace"))))


def vlastni_proti_main(manifest: dict, koren: Path | str = ".", ref: str | None = None) -> dict[str, dict] | None:
    """vlastni_zmeny of the working tree at `koren` against main (`ref`).
    {} without main, without a manifest on it, or with one nobody can parse
    (stav_main reads that as nothing published too); None when git itself
    failed — the callers fail closed."""
    import subprocess

    ref = ref or _main_ref()
    if ref is None or not isinstance(manifest, dict):
        return {}
    koren = Path(koren)
    try:
        beh = subprocess.run(["git", "show", f"{ref}:{MANIFEST.as_posix()}"], cwd=str(koren), capture_output=True,
                             timeout=60)
        drafty = _koncepty_main(koren, ref)
    except (OSError, subprocess.SubprocessError):
        return None
    try:
        stary = json.loads(beh.stdout.decode("utf-8")) if beh.returncode == 0 else None
    except ValueError:
        stary = None
    if not isinstance(stary, dict):
        return {}
    dorovnani = dorovnani_vetve(stary, manifest)
    return vlastni_zmeny(_pred_dorovnanim(stary, dorovnani) if dorovnani else stary, manifest,
                         koncepty_stare=drafty, koncepty_nove=koncepty(koren), anglicky=_anglicky(koren),
                         play_novy=_play(manifest) and not _play(stary))


def umi_rozeslat(koren: Path | str = ".") -> bool:
    """The product's copy of the e-mail script knows a product's own change
    (_ZNACKA_ROZESILKY). The e-mails go out from the template's repository,
    but SimteGen's token cannot write .github/ of either — a product with
    the older script is one whose workflows the owner has not refreshed
    since this came, and there the change stops (zastaveno_vlastni) rather
    than be announced by nobody."""
    try:
        return _ZNACKA_ROZESILKY in (Path(koren) / _ROZESILKA).read_text(encoding="utf-8")
    except OSError:
        return False


# Why such a change stops, for the generator's message, CI and the owner.
_PROC_STOJI = {
    "rozesilka": "skript e-mailů .github/nastroje/upominky.py v repu produktu je starší než generátor a oznámení by "
                 "nepoznal (obnov workflow produktu)",
    "lista": "aplikace ji neumí oznámit (web/simtegen.js ze šablony — lišta)",
}


def zastaveno_vlastni(vlastni: dict, razitko_main: dict, stranky_main: dict, koren: Path | str = ".",
                      umi: bool | None = None) -> dict[str, str]:
    """{document: "rozesilka" | "lista"}: the product's own substantive
    changes its customers would not hear of — the e-mail script is older
    than this generator (any document), or the app cannot show the bar (the
    terms and the DPA, as with the template's change: _ZASTAVIT)."""
    vysledek = {}
    for dokument, zmena in vlastni.items():
        if not zmena["vecna"] or dokument not in _S_OZNAMENIM \
                or not _uz_ukazano(dokument, razitko_main, stranky_main):
            continue
        if not umi_rozeslat(koren):
            vysledek[dokument] = "rozesilka"
        elif dokument in _ZASTAVIT and not (umi_oznamit(koren) if umi is None else umi):
            vysledek[dokument] = "lista"
    return vysledek


def _uz_ukazano(dokument: str, razitko_main: dict, stranky_main: dict | None) -> str | None:
    """The version of `dokument` customers saw on main; None for a new
    product, whose main is the template's sample (verze_ze_stranek gives no
    pages of a blank manifest; a sample at the current version without a
    stamp says nothing either)."""
    zaznam = razitko_main.get(dokument) if isinstance(razitko_main.get(dokument), dict) else {}
    ukazano = zaznam.get("verze") or (stranky_main or {}).get(dokument)
    if not ukazano or (not zaznam and ukazano == VERZE_DOKUMENTU[dokument][-1][0]):
        return None
    return str(ukazano)


# Kusovník, once (the directors, 24. 12. 2026): its main shows since the
# merge bc79a92 (23. 12. 2026) other purposes of Resend and GitHub under the
# versions its customers knew from b8b10b4 (20. 12.) — the policy 2.9, the
# DPA 2.8, the record 2.4. main against the branch cannot show it any more,
# so the starting point is here: the words main had, and the fingerprint of
# the DPA's pages at b8b10b4, whose archive has to be exactly them. One bot PR
# (SimteGen's pravni_dorovnani) writes the key below into the manifest; the
# generator then reads the change as made on that branch and the usual rules
# do the rest. Once main has the key nothing happens again, and the key in
# any other product is an error (vydani_nesedi).
_DOROVNANI_KLIC = "pravni_dorovnani"
_DOROVNANI = {
    "kusovnik-bc79a92": {
        "balicek": "cz.simtegen.kusovnik",
        "commit": "b8b10b454834f98ecf231528153145cabe677a60",
        "sluzby": {
            "Resend": {
                "ucel": "odeslání přihlašovacího odkazu na e-mail; upozornění na konec zkušebního období; "
                        "upozornění na konec předplaceného období a odpovědi na hlášení a potvrzení přijetí "
                        "odstoupení od smlouvy",
                "ucel_en": "sending the sign-in link by e-mail; notice of the end of the trial period; notice of "
                           "the end of the prepaid period, replies to reports and confirmation of receipt of a "
                           "withdrawal from the contract"},
            "GitHub": {
                "ucel": "evidence hlášení zákazníků pro podporu (text hlášení, technické údaje o stránce a anonymní "
                        "otisk účtu s údajem, zda je předplatné zaplacené, a stářím účtu — šifrovaně, GitHub vidí "
                        "jen nečitelný blok; bez e-mailu a jména)",
                "ucel_en": None},
        },
        "stranky": {"web/zpracovatelska-smlouva-2.8.html":
                        "b96fd97f15b2365daf5db381c899b1a0e2dfdf92c5102da8df97df3867d35d28",
                    "web/data-processing-agreement-2.8.html":
                        "314133a506566178b49573cd39da36554d5726ce07c0d7c5c833e6f83983c6cc"},
    },
}


def dorovnani_vetve(stary: dict, novy: dict) -> dict | None:
    """The one-time correction this branch brings: its key is in the
    manifest, main's has none, and the product is the one it is for."""
    klic = novy.get(_DOROVNANI_KLIC)
    dorovnani = _DOROVNANI.get(klic) if isinstance(klic, str) else None
    aplikace = stary.get("aplikace") if isinstance(stary.get("aplikace"), dict) else {}
    if dorovnani is None or stary.get(_DOROVNANI_KLIC) or aplikace.get("balicek") != dorovnani["balicek"]:
        return None
    return dorovnani


def _pred_dorovnanim(manifest: dict, dorovnani: dict) -> dict:
    """`manifest` (main's) with the words its customers knew."""
    sluzby = []
    for s in manifest.get("sluzby_treti_strany") or []:
        puvodni = dorovnani["sluzby"].get(s.get("nazev")) if isinstance(s, dict) else None
        if puvodni:
            s = {k: v for k, v in {**s, **puvodni}.items() if v is not None}
        sluzby.append(s)
    return {**manifest, "sluzby_treti_strany": sluzby}


def dorovnani_sedi(dorovnani: dict, koren: Path | str = ".") -> bool:
    """The branch carries the pages its customers knew, word for word
    (_DOROVNANI "stranky": the archive of each, by its fingerprint). Main
    shows other words under the same version, so its page cannot stand for
    them (main())."""
    for stranka, otisk in dorovnani["stranky"].items():
        try:
            text = (Path(koren) / stranka).read_text(encoding="utf-8")
        except OSError:
            return False
        if hashlib.sha256(_text_stranky(text).encode("utf-8")).hexdigest() != otisk:
            return False
    return True


# Retention the review confirmed (23. 11. 2026) for the two rows the
# template itself adds; a manifest may still say otherwise for its product.
RETENCE_LOGY = "30 dní"
RETENCE_PODPORA = "12 měsíců"
# The mail to the support address (the lawyer, 24. 12. 2026): since that day
# it goes into the firm's mailbox at Resend, where what a claim needs stays
# until it is time-barred. The firm's own fact, not a product's: a product's
# retence_podpora sets the first period only.
_RETENCE_SCHRANKA = "; ve firemní schránce u reklamací, odstoupení od smlouvy či jiných právních nároků nejdéle 3 roky"


def _retence_podpory(manifest: dict) -> str:
    return f"nejvýš {manifest.get('retence_podpora') or RETENCE_PODPORA}{_RETENCE_SCHRANKA}"


BALANCNI_TEST = "proveden 24. 11. 2026 (dokument vede správce, na vyžádání jej předloží)"

# Processors the template itself brings. A product adds its own via
# manifest.sluzby_treti_strany; these are always there because the
# template's login and hosting need them.
_ZPRACOVATELE_SIDLO = {
    "Cloudflare": ("Cloudflare, Inc.", "USA", "primární instance databáze v EU"),
    "Resend": ("Resend (Plus Five Five, Inc.)", "USA", "USA / EU"),
    "GitHub": ("GitHub, Inc. (Microsoft)", "USA", "USA / EU"),
    # Payment in the Play app: Google sells and collects as the store, an
    # independent controller and a recipient of purchase data — never in a
    # list of our processors (_NE_V_DPA, _play_prijemce_cs). Kept here for
    # the location of a manifest that still lists it.
    "Google Play": ("Google Ireland Limited / Google Commerce Limited", "Irsko", "EU"),
    "Anthropic": ("Anthropic, PBC", "USA", "USA"),
    # The AI helper (SimteGen's AI module) — only in products that have it;
    # the module puts the entries into the manifest. Processing in the EU.
    "Amazon Web Services": ("Amazon Web Services EMEA SARL", "Lucembursko", "EU"),
    "Mistral AI": ("Mistral AI SAS", "Francie", "EU"),
}

# Every product of the memory template has the report form, and every
# report is read first by the support agent — a model from Anthropic that
# sorts it and answers ordinary questions (SimteGen's podpora.py/schranka.py,
# on the firm's machine, not in the product). So the processor is the
# template's, not something a product declares: a manifest written before
# 23. 11. 2026 does not name it, and the policies said nothing of AI at all
# (the lawyer's review: AI Act art. 50 transparency, GDPR art. 13). It is
# appended to the declared list wherever processors are listed.
_ANTHROPIC = {
    "nazev": "Anthropic",
    "ucel": "automatické třídění hlášení a dotazů zaslaných podpoře a odpovědi na běžné dotazy pomocí "
            "umělé inteligence (text hlášení a technické údaje o stránce, bez e-mailu a jména, pokud je "
            "sami do textu nenapíšete); data se nepoužívají k trénování modelů; složitější a právní věci "
            "vyřizuje člověk",
    "dpa": "https://www.anthropic.com/legal/data-processing-addendum",
}


# What three processors do with the mail customers send to the support address
# (the wording the lawyer approved 24. 12. 2026): (Czech, English), added to
# the purpose where it is printed — in the policy and the record. Not a
# manifest's purpose: products word Resend's their own way (Pneusklad's
# preparation list, Gatelog's reminders), a refresh writing into it would
# overwrite them or stop at the owner as new processing, and the DPA prints
# the same purposes. The DPA does not say it: that mail is our own agenda as
# the controller, no data the customer entrusted to us (the same answer).
_POSTA_RESEND = ("; příjem a uchování firemní pošty (e-maily, které nám pošlete na adresu podpory, včetně příloh; "
                 "přijde-li zpráv mimořádně mnoho, uložíme z nich jen kopii textu bez příloh, u velmi dlouhých zpráv "
                 "zkrácenou)",
                 "; receiving and keeping our company's mail (the e-mails you send to our support address, including "
                 "attachments; if an exceptional number of messages arrives, we keep only a copy of their text without "
                 "attachments, shortened for very long messages)")
# GitHub (the lawyer's second answer of the same day): the copy the firm's
# mail Worker stores carries the sender's address, so the words "no e-mail,
# no name" beside it must be read of the reports from the app only.
_POSTA_GITHUB = ("; dále zašifrovaná kopie e-mailů, které nám pošlete na adresu podpory (odesílatel, předmět a text, bez "
                 "příloh); GitHub z ní vidí jen nečitelný blok",
                 "; also an encrypted copy of the e-mails you send to our support address (sender, subject and text, "
                 "without attachments); GitHub sees only an unreadable block of it")
_JEN_HLASENI = ((re.compile(r"; (?=bez (?:e-mailu a jména|údajů o účtu)\))"), "; u hlášení z aplikace "),
                (re.compile(r"; (?=no e-mail, no name\))"), "; for reports from the app "))
_POSTA_ANTHROPIC = ("; u e-mailu jeho předmět a text", "; for an e-mail its subject and text")
# Where the sentence on what the model reads ends in _ANTHROPIC and its English.
_POSTA_ZA = ("sami do textu nenapíšete", "into the text yourself")


def _s_postou(s: dict, ucel: str, en: bool = False) -> str:
    """The purpose of processor `s` with what it does with the mail to the
    support address."""
    i, nazev = 1 if en else 0, s.get("nazev")
    if nazev == "Resend":
        return ucel + _POSTA_RESEND[i]
    if nazev == "GitHub":
        vzor, uvod = _JEN_HLASENI[i]
        return vzor.sub(uvod, ucel) + _POSTA_GITHUB[i]
    if nazev == _ANTHROPIC["nazev"]:
        pred, za, konec = ucel.partition(_POSTA_ZA[i])
        return pred + za + _POSTA_ANTHROPIC[i] + konec
    return ucel


def _sluzby(manifest: dict) -> list[dict]:
    """The declared processors plus the template's own (Anthropic)."""
    sluzby = [s for s in manifest.get("sluzby_treti_strany") or [] if isinstance(s, dict)]
    if not any(s.get("nazev") == _ANTHROPIC["nazev"] for s in sluzby):
        sluzby.append(_ANTHROPIC)
    return sluzby


# The AI helper in the processing agreement: the lawyer's answer of
# 29. 11. 2026 — special categories are excluded outright from what goes to
# the model, and the helper only processes what users put in themselves.
_DPA_AI = """
  <p><strong>Pomocník AI.</strong> Zapne-li ho správce (administrátor účtu), zpracuje pomocník jen text,
  který k návrhu uživatel sám vloží nebo vybere, a jen k vytvoření návrhu, který uživatel potvrdí; text se
  po zpracování neukládá, s výjimkou případu, kdy uživatel návrh výslovně nahlásí — v takovém případě jej
  uchováváme po dobu 12 měsíců za účelem prověření chyby a zajištění bezpečnosti služby. Do pomocníka AI
  správce nevkládá zvláštní kategorie údajů podle čl. 9 GDPR ani údaje podle čl. 10 GDPR — pro ně
  pomocník určen není a správce za jejich vložení odpovídá.</p>"""


def _ai(manifest: dict) -> bool:
    """Does the product have the AI helper (SimteGen's AI module)? The
    module declares its entities, so the manifest says it once."""
    return any(isinstance(u, dict) and u.get("entita") == "ai_ucty" for u in manifest.get("ukladame") or [])


def _foto(manifest: dict) -> bool:
    """Does the product have an AI use that reads a photo ("vstup": "foto"
    in web/ai-funkce.json)? Only then do the photo addenda (texts D, E, F)
    belong in its policy, terms and DPA — the lawyer's condition of
    6. 12. 2026: inserted only where the feature really exists."""
    if not _ai(manifest):
        return False
    try:
        funkce = json.loads((WEB / "ai-funkce.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(funkce, dict) and any(isinstance(f, dict) and f.get("vstup") == "foto" for f in funkce.values())


# The AI helper in the English DPA — a translation of _DPA_AI, which the
# English agreement lacked (the Czech one prevails, vykresli_dpa_en).
_DPA_AI_EN = """
  <p><strong>AI assistant.</strong> If the controller (the account administrator) enables it, the assistant
  processes only the text that a user enters or selects for a suggestion, and only to create a suggestion that
  the user confirms; the text is not stored after processing, except where the user expressly reports the
  suggestion — in that case we keep it for 12 months to investigate the error and keep the service secure. The
  controller does not enter special categories of data under Article 9 GDPR or data under Article 10 GDPR into
  the AI assistant — the assistant is not intended for them and the controller is responsible for entering
  them.</p>"""

# Photos in the AI helper: texts D (policy), E (terms) and F (DPA), the
# lawyer's wording of 6. 12. 2026, with the English translations he cleared.
# Change them only with his approval; the photo flow behind them is
# moduly/ai (B2, redrawn ≤ 1600 px) and ai_worker/src/obrazek.js.
_FOTO_ZASADY_CS = """  <h3>Fotky a videa</h3>
  <p>Některé funkce pomocníka AI umí místo vloženého textu přečíst fotku nebo krátké video, například štítek,
  dokument nebo regál se zbožím. Fotku před odesláním zmenšíme a odstraníme z ní údaje o místě a čase
  pořízení. Z videa odešleme nejvýš 8 snímků, zvuk nikdy.</p>
  <p>Fotku a snímky zpracuje stejný zpracovatel jako text, za stejných podmínek: jen pro vytvoření návrhu, bez
  uchování a bez trénování modelů. My fotky ani videa neukládáme. Když návrh nahlásíte jako chybný, uložíme na
  12 měsíců jen návrh a vaši poznámku, ne fotku.</p>
  <p>Pomocník AI neslouží ke zpracování podobizen lidí. Nerozpoznává obličeje, neurčuje totožnost, věk, pohlaví
  ani emoce a nepopisuje osoby zachycené na snímku (vyjma textových údajů obsažených přímo na focených
  obchodních dokumentech, jako jsou faktury či dodací listy). Pokud se člověk na snímek dostane náhodou, model
  ho nepopisuje a jeho podobu nikde neukládáme.</p>
"""

_FOTO_ZASADY_EN = """  <h3>Photos and videos</h3>
  <p>Some AI assistant features can read a photo or a short video instead of pasted text, for example a label,
  a document or a shelf of goods. Before sending, we downscale the photo and remove information about where and
  when it was taken. From a video we send at most 8 frames, never the sound.</p>
  <p>Photos and frames are processed by the same processor as text, on the same terms: only to create the
  suggestion, without retention and without training models. We do not store photos or videos. If you report a
  suggestion as wrong, we keep only the suggestion and your note for 12 months, not the photo.</p>
  <p>The AI assistant is not intended for processing images of people. It does not recognise faces, determine
  identity, age, gender or emotions, and does not describe people captured in the image (except for text data
  contained directly in photographed business documents, such as invoices or delivery notes). If a person ends
  up in the image by accident, the model does not describe them and we do not store their likeness
  anywhere.</p>
"""

_FOTO_PODMINKY_CS = """  <h4>Fotky a videa v pomocníkovi AI</h4>
  <p>Do funkcí, které přijímají fotku nebo video, nahrávejte jen snímky věcí a dokumentů potřebných pro daný
  úkon. Nesmíte nahrávat snímky zachycující osoby, jejich obličeje, doklady totožnosti, poznávací značky,
  platební karty ani zdravotní záznamy. Pokud se na snímek dostane jiný člověk, snímek neodesílejte.</p>
  <p>Pokud snímek přesto obsahuje údaje jiné osoby, odpovídáte za to, že k jejich zpracování máte právní důvod.
  Údaje osob, které se na snímek dostanou náhodou, nejsou cíleně zpracovávány pro tvorbu návrhu, model z nich
  nevytváří žádný výstup a nikde se neukládají.</p>
  <p>Pomocník AI z fotky nebo videa vytváří pouze nezávazný návrh vyplněných polí. Snímek může být nečitelný
  nebo neúplný a návrh pak může být chybný. Před uložením ho vždy zkontrolujte.</p>
  <p>Jedna fotka nebo jedno video se do měsíčního limitu počítá podle počtu odeslaných snímků. Kolik kreditů
  funkce spotřebuje, uvidíte před odesláním.</p>
"""

_FOTO_PODMINKY_EN = """  <h4>Photos and videos in the AI assistant</h4>
  <p>In features that accept a photo or video, upload only images of items and documents needed for the task.
  You must not upload images showing people, their faces, identity documents, licence plates, payment cards or
  medical records. If another person ends up in the image, do not send it.</p>
  <p>If an image nevertheless contains data of another person, you are responsible for having a legal basis for
  processing it. Data of persons who end up in the image by accident are not purposefully processed to create
  the suggestion, the model produces no output from them and they are not stored anywhere.</p>
  <p>From a photo or video, the AI assistant creates only a non-binding suggestion of filled-in fields. The
  image may be illegible or incomplete, and the suggestion may then be wrong. Always review it before
  saving.</p>
  <p>One photo or one video counts towards the monthly limit by the number of frames sent. You will see how
  many credits the feature uses before sending.</p>
"""

_FOTO_DPA_CS = """
  <p><strong>Zpracování fotek a videí.</strong> Je-li pomocník AI zapnutý, mohou oprávnění uživatelé správce do
  funkcí, které to umožňují, nahrát fotku nebo krátké video. Zpracovatel z nich před předáním dalšímu
  zpracovateli odstraní metadata, sníží rozlišení a z videa předá nejvýše 8 snímků bez zvuku. Fotky ani snímky
  zpracovatel ani další zpracovatel neuchovávají déle, než trvá vytvoření návrhu.</p>
  <p>Předmětem zpracování nejsou podobizny ani jiné údaje o osobách zachycených na snímku, s výjimkou textových
  údajů obsažených přímo na focených obchodních dokumentech, jako jsou faktury či dodací listy. Zpracovatel
  neprovádí rozpoznávání obličejů, biometrickou identifikaci ani kategorizaci osob ani rozpoznávání emocí.
  Údaje osob, které se na snímek dostanou náhodou, nejsou cíleně zpracovávány pro tvorbu návrhu, model z nich
  nevytváří žádný výstup a nikde se neukládají.</p>
  <p>Správce zajistí, aby jeho uživatelé nahrávali jen snímky v rozsahu potřebném pro účel funkce a aby
  nenahrávali údaje podle čl. 9 a 10 GDPR. Za pokyn ke zpracování se považuje nahrání snímku oprávněným
  uživatelem.</p>
  <p>Při nahlášení chybného návrhu zpracovatel uchová po dobu 12 měsíců návrh a poznámku uživatele, nikdy
  snímek.</p>"""

_FOTO_DPA_EN = """
  <p><strong>Processing of photos and videos.</strong> If the AI assistant is enabled, the controller's
  authorised users may upload a photo or a short video to features that allow it. Before passing them to a
  sub-processor, the processor removes metadata, reduces the resolution and passes on at most 8 frames from a
  video, without sound. Neither the processor nor the sub-processor retains photos or frames longer than it
  takes to create the suggestion.</p>
  <p>The subject of processing is neither likenesses nor other data of persons captured in the image, except for
  text data contained directly in photographed business documents, such as invoices or delivery notes. The
  processor does not perform facial recognition, biometric identification, categorisation of persons or emotion
  recognition. Data of persons who end up in the image by accident are not purposefully processed to create the
  suggestion, the model produces no output from them and they are not stored anywhere.</p>
  <p>The controller shall ensure that its users upload only images to the extent necessary for the purpose of
  the feature and do not upload data under Articles 9 and 10 GDPR. Uploading an image by an authorised user is
  deemed an instruction to process.</p>
  <p>When an incorrect suggestion is reported, the processor retains the suggestion and the user's note for 12
  months, never the image.</p>"""


def _play(manifest: dict) -> bool:
    """Does the product sell in the Google Play app (module play)? The
    entity is what the product stores about such purchases, so the
    manifest says it once and terms, policy and record follow."""
    return any(isinstance(u, dict) and u.get("entita") == "play_nakupy"
               for u in manifest.get("ukladame") or [])


def _esc(text) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _slot(manifest: dict, key: str, label: str, *, html: bool = True) -> str:
    """A manifest value, or a loud placeholder when it is empty."""
    value = (manifest.get(key) or "").strip() if isinstance(manifest.get(key), str) else manifest.get(key)
    if value in ("", None):
        return f'<span class="doplnit">({_esc(label)})</span>' if html else f"({label})"
    return _esc(value) if html else str(value)


def _s(manifest: dict, key: str, label: str) -> str:
    return _slot(manifest, key, label, html=True)


def _m(manifest: dict, key: str, label: str) -> str:
    return _slot(manifest, key, label, html=False)


def _produkt(manifest: dict) -> str:
    return manifest.get("produkt") or "Produkt SimteGen"


def _provozovatel(manifest: dict) -> str:
    return manifest.get("provozovatel") or "SimteGen, s.r.o."


def _kontakt_html(manifest: dict) -> str:
    kontakt = (manifest.get("kontakt_email") or "").strip()
    if not kontakt:
        return '<a href="mailto:(doplnit)"><span class="doplnit">(doplnit kontaktní e-mail)</span></a>'
    return f'<a href="mailto:{_esc(kontakt)}">{_esc(kontakt)}</a>'


# No DIČ anywhere in the legal pack, whatever the manifest holds (the tax
# adviser, 13. 12. 2026): the firm's DIČ is one for income tax, not an
# active VAT number, the law asks for the IČO and the register entry only
# (§ 435 obč. zák.) — and a non-payer says so instead. A "dic" in the
# manifest is the invoice's business (none of ours is to the EU yet), never
# a slot here: an empty one printed a red "(doplnit …)" that blocked
# production for a number we must not print.
def _neplatce(manifest: dict) -> bool:
    """The product's own sentence on prices says the provider is no VAT
    payer — then the terms say it next to the identity."""
    nizko = str(manifest.get("cena_dph") or "").lower()
    return "není plátcem" in nizko or "neni platcem" in nizko


def _identita_html(manifest: dict, *, plna: bool) -> str:
    """Operator identity line. plna = with the commercial register."""
    parts = [f"<strong>{_esc(_provozovatel(manifest))}</strong>, IČO {_s(manifest, 'ico', 'doplnit IČO')}"]
    parts.append(f"se sídlem {_s(manifest, 'sidlo', 'doplnit sídlo')}")
    if plna:
        parts.append(f"zapsaná v obchodním rejstříku vedeném {_s(manifest, 'zapis_or', 'doplnit soud a spisovou značku')}")
    parts.append(f"e-mail {_kontakt_html(manifest)}")
    return ", ".join(parts)


def _predchozi(manifest: dict, dokument: str) -> str | None:
    """The version the customers had before a substantive change this page
    announces (the stamp's "drive"), or None."""
    if dokument not in _STRANKY_OZNAMENI:
        return None
    zaznam = manifest.get(_VYDANI) if isinstance(manifest.get(_VYDANI), dict) else {}
    zaznam = zaznam.get(dokument) if isinstance(zaznam.get(dokument), dict) else {}
    drive = str(zaznam.get("drive") or "")
    if not _sedi_verze(zaznam.get("verze"), dokument) or not re.fullmatch(r"\d+(?:\.\d+)+", drive):
        return None
    return drive


def archiv(stranka: Path, verze: str) -> Path:
    """Where the previous wording of `stranka` in `verze` stays readable."""
    return stranka.with_name(f"{stranka.stem}-{verze}{stranka.suffix}")


def _den_pred(manifest: dict, dokument: str) -> str:
    """The last day the previous wording holds ("D. M. RRRR"): the day
    before the stamp's effective date. Dated, not "until then": the page is
    static and stays up after the day until the next generation (the
    review of #419, 8)."""
    from datetime import date, timedelta

    od = date.fromisoformat(manifest[_VYDANI][dokument]["od"])
    return _datum_cs((od - timedelta(days=1)).isoformat())


def _vydano_hned(manifest: dict, dokument: str) -> str | None:
    """The stamp's day ("YYYY-MM-DD") of the page's version when it is in
    force from its publication (_BEZ_LHUTY, _OD_ZVEREJNENI) — during its
    notice and after it — else None. Such a page names no effective day:
    "od" is the day SimteGen stamped the branch, CI lets a stamp up to
    _CERSTVE_RAZITKO_DNI old through and the merge that publishes it may
    come later still — a date would claim the change held before it was out
    (the review of #447). "From the publication of this version" is true
    whenever the merge comes, and stays true after the notice (round 2)."""
    zaznam = manifest.get(_VYDANI) if isinstance(manifest.get(_VYDANI), dict) else {}
    zaznam = zaznam.get(dokument) if isinstance(zaznam.get(dokument), dict) else {}
    vydano = str(zaznam.get("vydano") or "")
    if not _sedi_verze(zaznam.get("verze"), dokument) or zaznam.get(_OD_ZVEREJNENI) is not True:
        return None
    return vydano if _DEN.fullmatch(vydano) else None


def _hned_verze(zaznam: dict) -> str | None:
    """The version whose publication ended the previous wording, when the
    stamp record is a change in force from its publication (_OD_ZVEREJNENI),
    for the archive's line and the page's; else None. Not the page's own
    version when an editorial one came later (_OZNAMENO)."""
    if not isinstance(zaznam, dict) or zaznam.get(_OD_ZVEREJNENI) is not True:
        return None
    return str(zaznam.get(_OZNAMENO) or zaznam.get("verze"))


def _meta(manifest: dict, dokument: str, *, cinna: bool = False) -> str:
    slovo = "účinná od" if cinna else "účinné od"
    verze, den = _verze(manifest, dokument)
    drive = _predchozi(manifest, dokument)
    vydano = _vydano_hned(manifest, dokument)
    if drive and vydano:
        odkaz = archiv(_STRANKY_OZNAMENI[dokument][0], drive).name
        zmenila = _hned_verze(manifest[_VYDANI][dokument])
        return (f'  <p class="meta">Verze {verze} · {slovo} zveřejnění této verze (vydáno {_datum_cs(vydano)}) · '
                f'<a href="{odkaz}">předchozí znění (verze {drive})</a> platilo do zveřejnění verze {zmenila} · '
                "starší verze poskytneme na vyžádání.</p>")
    if vydano:  # after its notice: the same words, no previous wording beside it
        return (f'  <p class="meta">Verze {verze} · {slovo} zveřejnění této verze (vydáno {_datum_cs(vydano)}) · '
                "předchozí verze poskytneme na vyžádání.</p>")
    if drive:
        odkaz = archiv(_STRANKY_OZNAMENI[dokument][0], drive).name
        return (f'  <p class="meta">Verze {verze} · {slovo} {den} · <a href="{odkaz}">předchozí znění (verze '
                f'{drive})</a> platí do {_den_pred(manifest, dokument)} · starší verze poskytneme na '
                "vyžádání.</p>")
    return (f'  <p class="meta">Verze {verze} · {slovo} {den} · '
            "předchozí verze poskytneme na vyžádání.</p>")


def _ucetni_externi(manifest: dict) -> bool:
    """Does an outside accountant receive billing data? The firm keeps its
    books itself (SimteGen's own accounting, 23. 11. 2026) — then naming
    "our accountant" as a recipient would describe a transfer that never
    happens."""
    ucetni = str(manifest.get("ucetni") or "").strip().lower()
    return bool(ucetni) and not ucetni.startswith("účetnictví vede správce")


def _role_zpracovatel(u: dict) -> bool:
    """An entity holding the customer's own clients' data (motorists,
    a joiner's end customers): there we are the processor, so it belongs in
    the DPA and the processor's record, never in the controller's table —
    the lawyer read the old table as us confusing the two roles."""
    return isinstance(u, dict) and u.get("role") == "zpracovatel"


def _hlava(title: str, *, aplikace: bool = False) -> str:
    """aplikace: the terms of a product sold in the Google Play app — the
    page hides the invoice-order paragraph there (_APLIKACE_STYL)."""
    atribut = f" {_APLIKACE_ATRIBUT}" if aplikace else ""
    styl = f"{_STYL}\n{_APLIKACE_STYL}" if aplikace else _STYL
    navic = (f'\n  <noscript><style>{_APLIKACE_BEZ_JS}</style></noscript>'
             f'\n  <script src="{PODMINKY_JS.name}" defer></script>') if aplikace else ""
    return f"""<!doctype html>
<!-- {_HLAVICKA} -->
<html lang="cs"{atribut}>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{_esc(title)}</title>
  <style>
{styl}
  </style>{navic}
</head>
<body>"""


# Google Play Payments policy (audit 19. 11. 2026): the app's footer links
# the terms, and inside the app from Google Play nothing may describe
# another way to pay — yet the terms explained the invoice order on the web.
# That paragraph is hidden in the app the way index.html hides the invoice
# order (styl.css + web/play.js): in a product with the app it stays hidden
# until a script proves the page runs in a browser (class sg-web), so a
# mistake hides it on the web (harmless) and never shows it in the app.
# The legal pages load neither styl.css nor play.js (play.js would ask for
# a rating and renew purchases on a legal page), so the rule is inline and
# the proof is a small generated script — not inline code, which would keep
# 'unsafe-inline' in the CSP (bezpecnostni_kontrola.inline_skripty). With
# JavaScript off — never the app, which runs in Chrome — <noscript> shows
# the paragraph, so the web terms stay whole for every reader.
_APLIKACE_ATRIBUT = "data-aplikace"
_APLIKACE_PRAVIDLO = "html[data-aplikace]:not(.sg-web) [data-objednavka]"
_APLIKACE_STYL = f"    {_APLIKACE_PRAVIDLO} {{ display: none; }}"
_APLIKACE_BEZ_JS = f"{_APLIKACE_PRAVIDLO} {{ display: block; }}"
PODMINKY_JS = WEB / "podminky-aplikace.js"


def vykresli_podminky_js(manifest: dict) -> str | None:
    """The browser proof for the terms (see _APLIKACE_STYL). The signs are
    web/play.js's own (signalAplikace): the app is recognisable only at
    launch, so the server's cookie (/api/play → v_aplikaci, answered to a
    stranger too) carries it to this page. Only an explicit "not the app"
    shows the paragraph; no answer keeps it hidden."""
    if not _play(manifest):
        return None
    return f"""/* {_HLAVICKA} */
// Is this page inside the Google Play app? Only an explicit "no" shows the
// invoice-order paragraph ([data-objednavka]) — why: vykresli_zasady.py.
(function () {{
  "use strict";
  var koren = document.documentElement;
  function signalAplikace() {{
    if ((document.referrer || "").indexOf("android-app://") === 0) return true;
    if (/[?&]aplikace=play\\b/.test(location.search)) return true;
    return ["standalone", "fullscreen", "minimal-ui"].some(function (rezim) {{
      return window.matchMedia && window.matchMedia("(display-mode: " + rezim + ")").matches;
    }});
  }}
  if (signalAplikace()) {{
    koren.classList.add("sg-v-aplikaci");
    return;
  }}
  fetch("/api/play", {{ credentials: "same-origin" }})
    .then(function (r) {{ return r.json(); }})
    .then(function (d) {{ koren.classList.add(d && d.v_aplikaci === false ? "sg-web" : "sg-v-aplikaci"); }})
    .catch(function () {{ /* no answer: the paragraph stays hidden */ }});
}})();
"""


def _obsahuje(text: str, fraze: str) -> bool:
    """`fraze` as whole words in `text`: a plain `in` found "EU" in "EUR"
    and left the location out of a line that never named it."""
    return re.search(r"(?<!\w)" + re.escape(fraze) + r"(?!\w)", text) is not None


def _zpracovatel_radek(s: dict) -> tuple[str, str, str, str]:
    """(full legal name, country, location text, DPA url) for a declared service."""
    nazev = s.get("nazev") or ""
    plny, zeme, kde = _ZPRACOVATELE_SIDLO.get(nazev, (nazev, "", ""))
    return plny, zeme, kde, s.get("dpa") or ""


# Google Play in the DPA's further processors (čl. 6): not there. The
# purchase is the customer's own account with us, where we are the
# controller, not the customer's processor (the lawyer, 18. 12. 2026) — the
# policy keeps Google as a recipient. Listed, it made the Play module of a
# live product a new processor in a DPA the firms agreed to, unannounced:
# the stamp sees only the template's change, and recenzent lets the Play
# items through (GateLog, build 32). Taking it out where it stood
# (Pneusklad, Kusovník) is editorial: dpa 2.7.
# Nor among our processors anywhere else (the firm's lawyer, build 32,
# 20. 12. 2026, on the same answer of 18. 12.): Google handles the purchase
# as an independent controller — until 28. 2. 2027 also as the seller in the
# EEA and the UK, from 1. 3. 2027 only the shop and the payment; its role towards the
# data is the same — so the policy (cs and en) and the
# record of processing (A.3, B) list it as a recipient of purchase data
# (_play_prijemce_cs/_en, A.2), and the policy's sentence that the listed
# processors are based in the USA stays true (_sidlo_cs/_en).
_NE_V_DPA = ("Google Play",)


def _zpracovatele(manifest: dict) -> list:
    """Our processors: the declared and the template's, without _NE_V_DPA.
    Every list of processors (policy, DPA, record) reads this one."""
    return [s for s in _sluzby(manifest) if s.get("nazev") not in _NE_V_DPA]


# The country of a processor in English (_sidlo_en). Only the countries of
# _ZPRACOVATELE_SIDLO: a product's own processor has none, and the sentence
# names only those the template knows to be outside the USA.
_ZEME_EN = {"Lucembursko": "Luxembourg", "Francie": "France", "Irsko": "Ireland"}


def _mimo_usa(manifest: dict) -> list[tuple[str, str]]:
    """(full name, country) of each listed processor the template knows to
    be based outside the USA. The policy said every listed processor was a
    US company — untrue of AWS EMEA SARL (Luxembourg) in a product with the
    AI helper, and of Google while it stood in the list."""
    return [(plny, zeme) for plny, zeme, _, _ in map(_zpracovatel_radek, _zpracovatele(manifest))
            if zeme and zeme != "USA"]


def _sidlo_cs(manifest: dict) -> str:
    mimo = _mimo_usa(manifest)
    krome = " kromě " + " a ".join(f"{_esc(p)} ({_esc(z)})" for p, z in mimo) if mimo else ""
    return f"Uvedení zpracovatelé{krome} jsou společnosti se sídlem ve Spojených státech."


def _sidlo_en(manifest: dict) -> str:
    mimo = _mimo_usa(manifest)
    krome = (", except " + " and ".join(f"{_esc(p)} ({_esc(_ZEME_EN.get(z, z))})" for p, z in mimo) + ","
             if mimo else "")
    return f"The processors listed{krome} are companies based in the United States."


# Google as the recipient of purchase data (the lawyer, 18. 12. 2026: for a
# purchase through Google Play we are the controller and Google an
# independent one). Who SELLS is dated in the text: Google Commerce Limited
# in the EEA and the UK until 28. 2. 2027, we from 1. 3. 2027 (podminky 2.10). What we
# exchange with Google and keep is what play_nakupy.js does: the purchase token (verify, acknowledge,
# the weekly recheck), the product, the end of the paid period, the state,
# the time of the check, and that Google voided the purchase (a refund or a
# chargeback, kontrolaVracenych) with until when we ended access for it
# (column vraceno: max(now, our plati_do, Google's) — Google's
# voidedTimeMillis is only compared, never stored); the cancellation
# reason from Play's survey only as a count in odchody. The firm's lawyer
# (build 32) read the old English "we learn only that a purchase exists and
# until when it is paid" as narrowing that: both languages name all of it.
# The payment itself never reaches us (the Digital Goods sheet of Play).
def _dalsi_prijemci(manifest: dict, *, en: bool = False) -> str:
    """The recipients the policy names before the public authorities: an
    external accountant, Google for a purchase through Google Play."""
    kdo = [x for x, ano in ((("our accountant" if en else "náš účetní"), _ucetni_externi(manifest)),
                            (("Google for a purchase through Google Play (see below)" if en
                              else "Google u nákupu přes Google Play (viz níže)"), _play(manifest))) if ano]
    return ", ".join(kdo) + (" and, " if en else " a ") if kdo else ""


def _play_prijemce_zaznam(manifest: dict) -> str:
    """The record's A.2: Google as a recipient of purchase data, not a
    processor of A.3 (_NE_V_DPA)."""
    if not _play(manifest):
        return ""
    return ("u předplatného koupeného přes Google Play Google Ireland Limited / Google Commerce Limited (Irsko) "
            "jako samostatný správce — příjemce údajů o nákupu (doklad o nákupu, produkt, konec zaplaceného "
            "období, stav předplatného, čas ověření, zrušení nákupu vrácením peněz či chargebackem); ")


def _play_prijemce_cs(manifest: dict) -> str:
    if not _play(manifest):
        return ""
    return """
  <p><strong>Nákup přes Google Play.</strong> Předplatné v aplikaci z Google Play prodává
  zákazníkům v Evropském hospodářském prostoru a ve Spojeném království do 28. února 2027 Google Commerce
  Limited; od 1. března 2027 uzavíráte smlouvu o něm přímo s námi a Google zajišťuje jen distribuci
  aplikace, platbu a technickou správu předplatného. Údaje o nákupu před tímto dnem i po něm zpracovává Google
  (Google Ireland Limited / Google Commerce Limited, Irsko) podle svých podmínek a zásad jako
  samostatný správce — není naším zpracovatelem.
  Platební údaje zadáváte jen Googlu, my je nevidíme. Google je příjemcem údajů o nákupu: abychom nákup
  ověřili, potvrdili a předplatné zapnuli, vyměňujeme si s ním doklad o nákupu a od něj dostáváme
  a ukládáme doklad o nákupu, produkt, konec zaplaceného období, stav předplatného, čas ověření a to,
  že Google nákup zrušil (vrácení peněz nebo chargeback), a do kdy jsme kvůli tomu ukončili přístup. Důvod zrušení předplatného, který
  uvedete v Google Play, si ukládáme jen jako souhrnný počet bez vazby na vás. Z účtů placených
  na fakturu Googlu nic nepředáváme.</p>"""


def _play_prijemce_en(manifest: dict) -> str:
    if not _play(manifest):
        return ""
    return """
  <p><strong>Buying through Google Play.</strong> Until 28 February 2027 the subscription in the app
  from Google Play is sold to customers in the European Economic Area and the United Kingdom by Google Commerce
  Limited; from 1 March 2027 you conclude the contract for it directly with us, and Google provides only
  the distribution of the app, the payment and the technical administration of the subscription. Before that day and after it, Google
  (Google Ireland Limited / Google Commerce Limited, Ireland) processes the purchase data under its own terms
  and policy as an independent controller — it is not our processor. You give your payment details to Google only; we do not see them. Google is a recipient of
  purchase data: to verify and acknowledge the purchase and switch the subscription on, we exchange the
  purchase token with Google, and from Google we receive and store the purchase token, the product, the
  end of the paid period, the subscription state, the time of the check, and that Google voided the
  purchase (a refund or a chargeback) and until when we therefore ended access. The cancellation reason you give in Google Play is kept
  only as an aggregate count, not linked to you. Nothing from accounts paid by invoice goes to Google.</p>"""


def _radky_sluzby(manifest: dict, navic=None) -> str:
    """The processors (_zpracovatele) as the Czech policy and DPA list them.
    `navic` (service, purpose): the purpose as the policy says it (_s_postou)."""
    rows = []
    for s in _zpracovatele(manifest):
        plny, _, kde, dpa = _zpracovatel_radek(s)
        odkaz = f' (<a href="{_esc(dpa)}">zpracovatelská smlouva</a>)' if dpa else ""
        # The location only when the purpose does not say it already — the
        # template's own Cloudflare purpose names the EU instance, and the
        # policy printed it twice (lawyer's review 29. 11. 2026).
        ucel = str(s.get("ucel", ""))
        uz_tam = kde and (_obsahuje(ucel, kde)
                          or (_obsahuje(kde, "primární instance") and _obsahuje(ucel, "primární instance")))
        kde_txt = f" ({_esc(kde)})" if kde and not uz_tam else ""
        # With the AI module Cloudflare also runs the AI gateway — the legal
        # review of 1. 12. 2026 asked for it among the processors; the
        # product's own wording of the hosting purpose stays as it is.
        ai_txt = "; také AI brána pomocníka AI" if s.get("nazev") == "Cloudflare" and _ai(manifest) else ""
        if navic is not None:
            ucel = navic(s, ucel)
        rows.append(f"    <li><strong>{_esc(plny)}</strong> — {_esc(ucel)}{ai_txt}{kde_txt}{odkaz}</li>")
    return "\n".join(rows)


def _radky_cookies(manifest: dict) -> str:
    rows = []
    for c in manifest.get("cookies") or []:
        rows.append(f"    <li><code>{_esc(c.get('nazev', ''))}</code> — "
                    f"{_esc(c.get('ucel', ''))}; platnost {_esc(c.get('trvani', ''))}.</li>")
    return "\n".join(rows)


# The template's own browser item (simtegen.js): language and currency the
# customer switched by hand. It has its own paragraph in every policy, so a
# product that declares it too (Kusovník did) is not listed twice.
_VOLBA = "sg-volba"
# The template's form drafts (simtegen.js, SimteGen.formular): a form with
# data-koncept="X" keeps its draft under sg-koncept:<account mark>:<page>:X
# and the last signed-in account's mark under sg-koncept-ucet. The keys
# are the template's, so the template names them — the policy used to
# print whatever label the manifest gave (Gatelog: "koncept-servis", a key
# that exists nowhere) and missed the account mark altogether (the review
# of 9. 12. 2026). A product may still give a draft its own purpose by
# declaring "sg-koncept:X"; the duration is the template's code, not a
# declaration: KONCEPT_DNI and the wipe on logout and account deletion.
_KONCEPT = "sg-koncept:"
_KONCEPT_UCET = "sg-koncept-ucet"
_KONCEPT_ATRIBUT = re.compile(r"""data-koncept\s*=\s*["']([^"']+)["']""")
_KONCEPT_UCEL_CS = ("rozepsaný formulář „{x}“ se drží v tomto zařízení, aby ho nesmazalo zavření aplikace ani "
                    "výpadek signálu; klíč nese pseudonymní otisk vašeho účtu (ne e-mail), takže ho jiný účet "
                    "na stejném zařízení neuvidí")
_KONCEPT_UCEL_EN = ("the form “{x}” you are filling in is kept on this device so that closing the app or a lost "
                    "signal does not lose it; the key carries a pseudonymous fingerprint of your account (not the "
                    "e-mail), so another account on the same device does not see it")
_KONCEPT_TRVANI_CS = ("do odeslání formuláře, odhlášení nebo smazání účtu; po 30 dnech se už nevrátí a smaže se "
                      "při dalším otevření stránky")
_KONCEPT_TRVANI_EN = ("until the form is sent, you sign out or delete the account; after 30 days it no longer comes "
                      "back and is removed the next time the page opens")
_KONCEPT_UCET_CS = ("pseudonymní otisk posledního přihlášeného účtu (ne e-mail), aby se rozepsaný formulář vrátil "
                    "i bez signálu; uchovává se do odhlášení nebo smazání účtu.")
_KONCEPT_UCET_EN = ("a pseudonymous fingerprint of the last signed-in account (not the e-mail), so that a form "
                    "being filled in comes back even without a signal; kept until you sign out or delete the "
                    "account.")


def _polozky(manifest: dict) -> list:
    """uloziste_v_prohlizeci as a list whatever the manifest holds — a
    string or a number there crashed every renderer with a traceback;
    kontrola_manifestu reports the shape in words."""
    polozky = manifest.get("uloziste_v_prohlizeci")
    return polozky if isinstance(polozky, list) else []


def koncepty(koren: Path | None = None) -> list[str]:
    """The draft names the product's pages ask for (data-koncept="X" in
    web/, the template's own simtegen.js aside)."""
    jmena: set[str] = set()
    web = koren / WEB if koren else WEB
    if web.is_dir():
        for path in sorted(web.rglob("*")):
            if path.suffix.lower() in (".html", ".htm", ".js", ".mjs") and path.name != "simtegen.js":
                jmena.update(_KONCEPT_ATRIBUT.findall(path.read_text(encoding="utf-8", errors="replace")))
    return sorted(jmena)


def koncept_deklarace(nazev: str, jmena: list[str]) -> str | None:
    """The draft a declared item describes: "sg-koncept:X", or the older
    label "koncept-X" (DESIGN.md's example until 9. 12. 2026) — kept so a
    product that has it is not blocked; kontrola_manifestu asks to rename."""
    for x in jmena:
        if nazev in (_KONCEPT + x, "koncept-" + x):
            return x
    return None


def _uloziste(manifest: dict) -> list[dict]:
    """The product's own browser-storage items (manifest
    uloziste_v_prohlizeci), without sg-volba and the drafts, which the
    template names itself. The policy used to know only sg-volba — a
    product's draft kept for 30 days was declared and checked by CI, yet
    never reached the reader (the lawyer, 9. 12. 2026). kontrola_manifestu
    checks the shape; here a malformed item is skipped rather than printed
    half-empty."""
    jmena = koncepty()
    return [p for p in _polozky(manifest)
            if isinstance(p, dict) and isinstance(p.get("nazev"), str) and p["nazev"].strip()
            and p["nazev"] != _VOLBA and koncept_deklarace(p["nazev"], jmena) is None]


def _koncepty_radky(manifest: dict) -> list[tuple[str, dict, str]]:
    """(name, its declaration or {}, key as printed) for each draft."""
    deklarace: dict[str, dict] = {}
    jmena = koncepty()
    for p in _polozky(manifest):
        if isinstance(p, dict) and isinstance(p.get("nazev"), str):
            x = koncept_deklarace(p["nazev"], jmena)
            if x is not None:
                deklarace.setdefault(x, p)
    return [(x, deklarace.get(x, {}), f"{_KONCEPT}…:…:{x}") for x in jmena]


def _odstavec_uloziste(manifest: dict) -> str:
    radky = []
    drafty = _koncepty_radky(manifest)
    for x, p, klic in drafty:
        ucel = str(p.get("ucel") or "").strip() or _KONCEPT_UCEL_CS.format(x=x)
        radky.append(f"    <li><code>{_esc(klic)}</code> — {_esc(ucel)}; uchovává se {_KONCEPT_TRVANI_CS}.</li>")
    if drafty:
        radky.append(f"    <li><code>{_KONCEPT_UCET}</code> — {_KONCEPT_UCET_CS}</li>")
    for p in _uloziste(manifest):
        radky.append(f"    <li><code>{_esc(p['nazev'])}</code> — {_esc(p.get('ucel', ''))}; "
                     f"uchovává se {_esc(p.get('trvani', ''))}.</li>")
    if not radky:
        return ""
    return ("  <p>V úložišti prohlížeče si aplikace pamatuje ještě tyto položky; smažete je také "
            "vymazáním dat stránky v prohlížeči:</p>\n  <ul>\n" + "\n".join(radky) + "\n  </ul>\n")


def _odstavec_uloziste_en(manifest: dict) -> str:
    radky = []
    drafty = _koncepty_radky(manifest)
    for x, p, klic in drafty:
        en = p.get("en") if isinstance(p.get("en"), dict) else {}
        if str(en.get("ucel") or "").strip():
            ucel = en["ucel"]
        elif str(p.get("ucel") or "").strip():
            ucel = _en_text(p["ucel"])
        else:
            ucel = _KONCEPT_UCEL_EN.format(x=x)
        radky.append(f"    <li><code>{_esc(klic)}</code> — {_esc(ucel)}; kept {_KONCEPT_TRVANI_EN}.</li>")
    if drafty:
        radky.append(f"    <li><code>{_KONCEPT_UCET}</code> — {_KONCEPT_UCET_EN}</li>")
    for p in _uloziste(manifest):
        en = p.get("en") if isinstance(p.get("en"), dict) else {}
        if str(en.get("ucel") or "").strip() and str(en.get("trvani") or "").strip():
            popis = f"{_esc(en['ucel'])}; kept {_esc(en['trvani'])}."
        else:
            # Without its English, the Czech line whole and marked — not
            # "kept do uložení zakázky", half one language, half the other.
            popis = f"{_esc(p.get('ucel', ''))}; uchovává se {_esc(p.get('trvani', ''))}{_V_CESTINE}."
        radky.append(f"    <li><code>{_esc(p['nazev'])}</code> — {popis}</li>")
    if not radky:
        return ""
    return ("  <p>The app also keeps these items in your browser's storage; you remove them, too, by clearing "
            "the site's data in your browser:</p>\n  <ul>\n" + "\n".join(radky) + "\n  </ul>\n")


_RETENCE_KROKY = ("E-mail se pro tento účel neukládá (vyhodnotí se jen v okamžiku žádosti); anonymní souhrnné počty "
                  "se uchovávají bez vazby na osobu.")


def _ukladame(manifest: dict) -> list[dict]:
    """Declared entities plus the three the template's operation implies
    (logs, support, accounting) — the review found the policy claiming
    "nothing else" while all three existed."""
    rows = []
    for u in manifest.get("ukladame") or []:
        if _role_zpracovatel(u):
            continue  # the processor's part: _obsah_rows, the DPA and record B
        rows.append({
            "entita": u.get("entita", ""), "ucel": u.get("ucel", ""), "pole": u.get("pole", ""),
            "zaklad": u.get("zaklad") or "plnění smlouvy",
            "zaklad_cl": u.get("zaklad_cl") or "čl. 6/1/b — plnění smlouvy",
            "subjekty": u.get("subjekty") or "zákazníci služby",
            "retence": u.get("retence", ""),
        })
    if ZDROJE_MIGRACE.exists():
        rows.append({
            "entita": "zdroj příchodu",
            "ucel": "zjistit, která naše propagace (reklama, katalog) přivádí zákazníky",
            "pole": "název zdroje a kampaně z odkazu, kterým jste přišli (např. „sklik“, "
                    "„jarni-akce“), u účtu; souhrnné počty návštěv podle zdroje bez vazby na osobu. "
                    "Nic se neukládá do vašeho prohlížeče.",
            "zaklad": "oprávněný zájem — vyhodnocení účinnosti propagace",
            "zaklad_cl": "čl. 6/1/f — oprávněný zájem",
            "subjekty": "zákazníci a návštěvníci",
            "retence": "u účtu do jeho smazání; souhrnné počty bez osobních údajů",
        })
    if KROKY_MIGRACE.exists():
        rows.append({
            "entita": "kroky registrace",
            "ucel": "zjistit, ve kterém kroku zájemci nedokončí založení účtu, a podle toho registraci zjednodušit",
            # The purpose, the data and the period word for word as the
            # lawyer wrote them (29. 12. 2026).
            "pole": "Jednorázové ověření zadaného e-mailu (zda již účet existuje) výhradně pro zařazení do anonymní "
                    "statistiky; ukládají se pouze souhrnné počty zobrazení úvodní stránky, odeslaných a otevřených "
                    "přihlašovacích odkazů a založených účtů podle dne a zdroje návštěvy, bez vazby na osobu. Nic "
                    "se neukládá do vašeho prohlížeče.",
            "zaklad": "oprávněný zájem — zlepšování služby",
            "zaklad_cl": "čl. 6/1/f — oprávněný zájem",
            "subjekty": "zájemci",
            "retence": _RETENCE_KROKY,
        })
    if CHYBY_MIGRACE.exists():
        rows.append({
            "entita": "chyby aplikace",
            "ucel": "najít a opravit chyby, na které v aplikaci narazíte, i když nám je nenahlásíte",
            "pole": "souhrnné počty chyb skriptu podle dne, obrazovky a místa v našem kódu — bez textu "
                    "chyby, bez vazby na osobu nebo zařízení. Nic se neukládá do vašeho prohlížeče.",
            "zaklad": "oprávněný zájem — funkční a bezpečná služba",
            "zaklad_cl": "čl. 6/1/f — oprávněný zájem",
            "subjekty": "zákazníci a návštěvníci",
            "retence": "souhrnné počty bez osobních údajů",
        })
    if ODCHODY_MIGRACE.exists():
        rows.append({
            "entita": "proč zákazníci nepokračují",
            "ucel": "zjistit, proč zákazníci po zkušební době nebo předplatném nepokračují, a podle toho "
                    "produkt zlepšit",
            "pole": "souhrnné počty důvodů podle dne a cesty — vaše odpověď na nepovinnou otázku po konci "
                    "zkušebního nebo předplaceného období a důvod zrušení předplatného, který zaznamená "
                    "Google Play — bez vazby na osobu. U účtu si pamatujeme jen to, že jste na otázku za dané "
                    "období odpověděli (aby se neopakovala), ne co jste odpověděli.",
            "zaklad": "oprávněný zájem — zlepšování služby",
            "zaklad_cl": "čl. 6/1/f — oprávněný zájem",
            "subjekty": "zákazníci",
            "retence": "souhrnné počty bez osobních údajů",
        })
    if ZKUSEBNI_MIGRACE.exists():
        rows.append({
            "entita": "využitá zkušební doba",
            "ucel": "aby smazání účtu a nové přihlášení nedávalo novou zkušební dobu zdarma",
            "pole": "po smazání účtu jen otisk vaší e-mailové adresy (ne adresa samotná) a datum, kdy účet "
                    "vznikl. Založíte-li si účet znovu, zkušební doba pokračuje tam, kde skončila.",
            "zaklad": "oprávněný zájem — ochrana zkušební doby před zneužitím",
            "zaklad_cl": "čl. 6/1/f — oprávněný zájem",
            "subjekty": "bývalí zákazníci",
            "retence": "12 měsíců od smazání účtu",
        })
    rows.append({
        "entita": "provozní a bezpečnostní logy",
        "ucel": "provozní a bezpečnostní záznamy (logy)",
        "pole": "IP adresa, čas a typ požadavku, identifikace prohlížeče",
        "zaklad": "oprávněný zájem — provoz a zabezpečení služby",
        "zaklad_cl": "čl. 6/1/f — oprávněný zájem",
        "subjekty": "zákazníci a návštěvníci",
        "retence": manifest.get("retence_logy") or RETENCE_LOGY,
    })
    rows.append({
        "entita": "podpora a komunikace",
        "ucel": "vyřízení dotazu nebo požadavku podpory",
        "pole": "e-mailová adresa a obsah komunikace",
        "zaklad": "plnění smlouvy, u nezákazníků oprávněný zájem; u právních nároků oprávněný zájem určit a hájit "
                  "právní nároky (čl. 6 odst. 1 písm. f) GDPR)",
        "zaklad_cl": "čl. 6/1/b, u nezákazníků čl. 6/1/f; u právních nároků čl. 6/1/f — oprávněný zájem určit a hájit "
                     "právní nároky",
        "subjekty": "zákazníci, zájemci",
        "retence": _retence_podpory(manifest),
    })
    rows.append({
        "entita": "účetní a daňové doklady",
        "ucel": "účetní a daňové doklady",
        "pole": "fakturační údaje, částka, datum",
        "zaklad": "plnění právní povinnosti (zákon o účetnictví, zákon o DPH)",
        "zaklad_cl": "čl. 6/1/c — právní povinnost",
        "subjekty": "zákazníci",
        "retence": (manifest.get("retence_doklady") or "10 let") + "; vedeno mimo aplikaci",
    })
    return rows


def _obsah_seznam(manifest: dict) -> str:
    """The processor's part, one line per entity: what the customer keeps
    about their own clients there and for how long — named in the policy
    so the customer sees where it went, governed by the DPA."""
    radky = []
    for u in manifest.get("ukladame") or []:
        if _role_zpracovatel(u):
            radky.append(f"    <li>{_esc(u.get('ucel', ''))} — {_esc(u.get('retence', ''))}</li>")
    return "\n".join(radky)


def _obsah_seznam_en(manifest: dict) -> str:
    radky = []
    for u in manifest.get("ukladame") or []:
        if _role_zpracovatel(u):
            en = u.get("en") if isinstance(u.get("en"), dict) else {}
            ucel = en.get("ucel") or _en_text(u.get("ucel", ""))
            retence = en.get("retence") or _en_cas(u.get("retence", ""))
            radky.append(f"    <li>{_esc(ucel)} — {_esc(retence)}</li>")
    return "\n".join(radky)


def _role_odstavec(manifest: dict) -> str:
    seznam = _obsah_seznam(manifest)
    vycet = (f"""
  <p>V této službě jsou to tyto záznamy; u každého je, kdy je služba smaže sama (dřív je kdykoli
  smažete vy):</p>
  <ul>
{seznam}
  </ul>""" if seznam else "")
    return f"""  <p>Vedle toho ukládáme obsah, který do služby vložíte vy. Jsou-li v něm osobní údaje
  třetích osob (např. vašich zákazníků), jste jejich správcem vy a my jsme pouze
  <strong>zpracovatelem</strong>, který je pro vás ukládá podle vašich pokynů.
  Pravidla pro tuto roli jsou ve <a href="zpracovatelska-smlouva.html">zpracovatelské
  smlouvě</a>; tyto zásady na takový obsah nedopadají a v tabulce níže proto není.</p>{vycet}"""


def _role_odstavec_en(manifest: dict) -> str:
    seznam = _obsah_seznam_en(manifest)
    vycet = (f"""
  <p>In this service these are the following records; each says when the service deletes it by itself
  (you can delete it earlier at any time):</p>
  <ul>
{seznam}
  </ul>""" if seznam else "")
    return f"""  <p>Besides that we store the content you put into the service. If it contains personal data of other
  people (for example your own customers), you are their controller and we are only a
  <strong>processor</strong> storing it for you on your instructions. That role is governed by the
  <a href="data-processing-agreement.html">data processing agreement</a>; this policy does not
  cover such content, which is why it is not in the table below.</p>{vycet}"""


# The support agent, told where the customer writes and in the policy
# (AI Act art. 50: a person must know they are dealing with AI; GDPR art. 13:
# who processes the text). The same sentence in spirit as the report form
# (web/simtegen.js sg.hlaseni.ai) and the signature of every answer the
# agent writes (SimteGen podpora.py).
_PODPORA_AI_CS = """  <h2>Podpora a umělá inteligence</h2>
  <p>Hlášení a dotazy, které nám pošlete z aplikace nebo e-mailem, nejprve přečte náš <strong>asistent s umělou
  inteligencí</strong> (model společnosti Anthropic). Hlášení roztřídí a na běžné dotazy odpoví sám
  z popisu aplikace; každá jeho odpověď je tak označená. Chyby, přání, složitější a právní věci
  (odstoupení, vrácení peněz, žádosti o údaje) vyřizuje člověk. Asistent nerozhoduje o vašich právech
  ani o vašem účtu. Asistent vidí text hlášení a technické údaje o stránce, u e-mailu jeho předmět
  a text, ne vaši e-mailovou adresu ani jméno — pokud je sami do textu nenapíšete; nepište proto do hlášení osobní údaje svých zákazníků.</p>
"""

_PODPORA_AI_EN = """  <h2>Support and artificial intelligence</h2>
  <p>Reports and questions you send us from the app or by e-mail are first read by our <strong>artificial
  intelligence assistant</strong> (a model by Anthropic). It sorts the reports and answers ordinary
  questions by itself from the description of the app; each of its answers is marked as such. Bugs,
  wishes, more complex and legal matters (withdrawal, refunds, data requests) are handled by a person. The
  assistant does not decide about your rights or your account. It sees the text of the report and
  technical details of the page, and for an e-mail its subject and text, not your e-mail address or name — unless you write them into the text yourself;
  so please do not put your own customers' personal data into a report.</p>
"""


# The AI helper (SimteGen's AI module) in the policy, the terms and the
# processing agreement — the texts D, E and F as the legal review of
# 1. 12. 2026 approved them, with the facts filled in from the providers'
# documentation (AWS: no training, no access for the model's author,
# zero retention set by the owner; DPF: Amazon and Cloudflare certified).
# Only in a product that has the module (_ai). Mistral is not named: it is
# not used in the pilot — naming it would list a recipient that receives
# nothing, and adding it later means a new processor (30 days' notice).
_POMOCNIK_AI_CS = """  <h2>Pomocník AI</h2>
  <p>Pomocník AI (pouze pokud je zapnutý). <strong>Účel:</strong> rozdělení vložených dat do formuláře
  a návrh textů. <strong>Údaje:</strong> text vložený do pomocníka, a to výhradně v okamžiku jeho použití.
  <strong>Zpracovatelé:</strong> Amazon Web Services EMEA SARL (Lucembursko) a Cloudflare, Inc. (USA)
  jako poskytovatel AI brány. Jazykový model zpracovává data v datových centrech AWS v EU; AI brána běží
  na síti Cloudflare. S ohledem na americkou mateřskou společnost poskytovatele AWS a společnost
  Cloudflare je případný přístup ze třetích zemí chráněn certifikací EU–US Data Privacy Framework
  a standardními smluvními doložkami (SCC). <strong>Uchování:</strong> obsah neukládáme a u AWS máme
  nastavené nulové uchování obsahu. Váš obsah se nepoužívá k trénování modelů AI a autor modelu k němu
  nemá přístup. <strong>Právní základ:</strong> u spotřebitelských aplikací plnění smlouvy (čl. 6
  odst. 1 písm. b) GDPR), u firemních aplikací jednáme jako zpracovatel na pokyn zákazníka (správce).
  Nahlášený návrh uchováváme 12 měsíců na základě našeho oprávněného zájmu (čl. 6 odst. 1 písm. f)
  GDPR) k prověření hlášení a zajištění bezpečnosti služby. Pomocníka můžete kdykoli vypnout
  v nastavení.</p>
"""

_POMOCNIK_AI_EN = """  <h2>AI assistant</h2>
  <p>AI assistant (only if enabled). <strong>Purpose:</strong> splitting pasted data into forms and
  suggesting texts. <strong>Data:</strong> text entered into the assistant, strictly at the moment of use.
  <strong>Processors:</strong> Amazon Web Services EMEA SARL (Luxembourg) and Cloudflare, Inc. (USA) as the
  AI gateway provider. The language model processes the data in AWS data centres in the EU; the AI gateway
  runs on Cloudflare's network. Due to the US parent company of AWS and Cloudflare, any potential access
  from third countries is safeguarded by the EU–US Data Privacy Framework and Standard Contractual Clauses
  (SCC). <strong>Retention:</strong> we do not store the content, and zero retention of content is set at
  AWS. Your content is not used to train AI models and the model's author has no access to it.
  <strong>Legal basis:</strong> for consumer apps, performance of a contract (Art. 6(1)(b) GDPR); for
  business apps, we act as a processor on the instructions of the customer (controller). A reported
  suggestion is kept for 12 months based on our legitimate interest (Art. 6(1)(f) GDPR) to review the
  report and keep the service secure. You can turn the assistant off in settings at any time.</p>
"""

_POMOCNIK_AI_PODMINKY_CS = """  <h3>Pomocník AI</h3>
  <p>Pomocník AI je volitelná součást služby. Jeho výstupy jsou pouze nezávazné návrhy, které mohou
  obsahovat chyby. Před uložením je zkontrolujte, za správnost uložených údajů odpovídáte vy.
  U podnikatelů (B2B) neodpovídáme za škodu ani ušlý zisk způsobený použitím nezkontrolovaného návrhu,
  s výjimkou škody způsobené úmyslně nebo z hrubé nedbalosti; tím nejsou dotčena zákonná práva
  spotřebitelů. Do pomocníka nesmíte vkládat údaje, ke kterým nemáte oprávnění, ani zvláštní kategorie
  osobních údajů (například údaje o zdravotním stavu). Předplatné zahrnuje měsíční limit akcí pomocníka
  uvedený v aktuálním ceníku. Po jeho vyčerpání není pomocník do dalšího zúčtovacího období dostupný
  a zbytek služby funguje beze změny. Měsíční limit můžeme upravit s oznámením nejméně 30 dnů předem;
  pokud se změnou nesouhlasíte, máte právo smlouvu před její účinností bez sankce ukončit. Pomocníka
  můžeme dočasně omezit při hrozbě zneužití nebo překročení technické kapacity.</p>
"""

_POMOCNIK_AI_PODMINKY_EN = """  <h3>AI assistant</h3>
  <p>The AI assistant is an optional part of the service. Its outputs are non-binding suggestions that may
  contain errors. Review them before saving; you are responsible for the accuracy of the data you save.
  For business users (B2B), we are not liable for any damage or lost profit caused by using an unreviewed
  suggestion, except for damage caused intentionally or through gross negligence; this does not affect the
  statutory rights of consumers. You must not enter data you are not entitled to use or special categories
  of personal data (e.g. health data). The subscription includes a monthly limit of assistant actions
  stated in the current price list. Once it is used up, the assistant is unavailable until the next billing
  period and the rest of the service is unaffected. We may adjust the monthly limit with at least 30 days'
  notice; if you do not agree with the change, you may terminate the contract without penalty before it
  takes effect. We may temporarily limit the assistant in the event of suspected abuse or technical
  capacity overruns.</p>
"""


def _retence_html(row: dict) -> str:
    if row.get("retence"):
        return _esc(row["retence"])
    return f'<span class="doplnit">({_esc(row.get("retence_label") or "doplnit")})</span>'


def _retence_md(row: dict) -> str:
    return row["retence"] if row.get("retence") else f"({row.get('retence_label') or 'doplnit'})"


# The right to object (čl. 21 GDPR) names every processing on our
# legitimate interest, from the same rows as the table above it — the
# lawyer (13. 12. 2026, A2): the fixed "that is, the operational and
# security records" left out promotion, the trial digest, a reported AI
# suggestion and support for non-customers, and a fixed list would drift
# from the table again. The template's own rows by the lawyer's words; a
# product's own row by its purpose.
_NAMITKA_RADKY = {
    "provozní a bezpečnostní logy": ("provozní a bezpečnostní záznamy", "operational and security records"),
    "zdroj příchodu": ("vyhodnocování propagace", "measuring how well our promotion works"),
    "chyby aplikace": ("souhrnné počty chyb aplikace", "aggregate counts of errors in the app"),
    "proč zákazníci nepokračují": ("zjišťování důvodů odchodu zákazníků", "finding out why customers leave"),
    "využitá zkušební doba": ("ochrana zkušební doby před zneužitím", "protecting the free trial from abuse"),
    "podpora a komunikace": ("vyřizování dotazů od nezákazníků", "handling questions from non-customers"),
}
# Not in the list, although on the same ground: only totals are kept, so an
# objection could not be carried out for anyone — the lawyer, 29. 12. 2026
# (Art. 11(2) GDPR): do not promise a right we cannot deliver.
_BEZ_NAMITKY = ("kroky registrace",)
_NAMITKA_AI = ("prověření nahlášeného návrhu AI", "reviewing a reported AI suggestion")


def _namitka_vycet(manifest: dict, *, en: bool = False) -> str:
    """The processing on legitimate interest this product does, as one
    escaped phrase: the operational records first (the lawyer's order),
    "či" / "or" before the last; semicolons when a product's own purpose
    carries a comma (the list would not read as a list)."""
    radky = _ukladame(manifest)
    preklad = _ukladame_en(manifest) if en else radky
    polozky = []
    for cz, row in zip(radky, preklad):
        if cz["entita"] in _BEZ_NAMITKY:
            continue
        if "oprávněn" not in cz["zaklad"].lower() and "6/1/f" not in str(cz.get("zaklad_cl") or ""):
            continue
        pevne = _NAMITKA_RADKY.get(cz["entita"])
        text = pevne[1 if en else 0] if pevne else str(row["ucel"] or "").strip()
        if text and text not in polozky:
            polozky.append(text)
    if _ai(manifest):
        polozky.append(_NAMITKA_AI[1 if en else 0])
    logy = _NAMITKA_RADKY["provozní a bezpečnostní logy"][1 if en else 0]
    polozky.sort(key=lambda p: p != logy)
    polozky = [_esc(p) for p in polozky]
    if len(polozky) < 2:
        return "".join(polozky)
    oddelovac = "; " if any("," in p for p in polozky) else ", "
    return oddelovac.join(polozky[:-1]) + (" or " if en else " či ") + polozky[-1]


# ── Zásady zpracování ───────────────────────────────────────────────

def _tlacitko_uz_ted(manifest: dict, *, en: bool = False) -> str:
    """Under the version line while the policy waits for its day: the
    withdrawal button works from the publication (the terms' 2.5 hold at
    once), and what it does with the data is described only in the wording
    that still waits. Says so instead of leaving the data undescribed for
    the 38 days. Nothing once the policy holds."""
    if not _predchozi(manifest, "zasady") or _vydano_hned(manifest, "zasady") or not _ma_odstoupeni(manifest):
        return ""
    den = _verze(manifest, "zasady")[1]
    if en:
        return f"""
  <p class="uz-ted">The “Withdraw from contract here” button already works. The processing it involves
  (receiving the withdrawal, confirming it by e-mail and the report for support) therefore follows the
  description in this policy from its publication, not only from {_en_datum(den)}.</p>"""
    return f"""
  <p class="uz-ted">Tlačítko „Odstoupit od smlouvy“ funguje už teď. Zpracování, které k němu patří
  (přijetí odstoupení, jeho potvrzení e-mailem a hlášení pro podporu), proto probíhá podle popisu
  v těchto zásadách už od jejich zveřejnění, ne až od {den}.</p>"""


def _play_uz_ted(manifest: dict, dokument: str, *, en: bool = False) -> str:
    """Under the version line while the document waits for its day and its
    notice tells the newly added Google Play purchase (_PLAY in the stamp's
    "casti", _PLAY_BEZ_LHUTY): that part holds from the publication, the
    rest from the day. Nothing once the document holds, nor where the
    previous wording has Play already (_PLAY_UZ, or no mark at all): "from
    the publication" would put the change that waits in force early."""
    drive = _predchozi(manifest, dokument)
    if not drive or _vydano_hned(manifest, dokument) or not _play(manifest):
        return ""
    casti = manifest[_VYDANI][dokument].get("casti")
    if not isinstance(casti, list) or _PLAY not in casti:
        return ""
    den = _verze(manifest, dokument)[1]
    if dokument == "zasady" and en:
        return f"""
  <p class="uz-ted">Buying the subscription in the app through Google Play is a new option. The processing
  it involves (the record of the purchase, purchase data with Google, the request to rate the app and the
  app's technical cookie) therefore follows this policy from its publication, not only from
  {_en_datum(den)}. Nothing changes for accounts paid by invoice.</p>"""
    if dokument == "zasady":
        return f"""
  <p class="uz-ted">Nákup předplatného v aplikaci přes Google Play je nová možnost. Zpracování, které
  k němu patří (evidence nákupu, údaje o nákupu u Googlu, prosba o hodnocení aplikace a technická cookie
  aplikace), proto probíhá podle těchto zásad už od jejich zveřejnění, ne až od {den}. U účtů placených
  na fakturu se nic nemění.</p>"""
    if en:
        return f"""
  <p class="uz-ted">The provisions on a subscription bought through Google Play, a new way to buy, apply
  from the publication of these terms, not only from {_en_datum(den)}: they concern only such a purchase.
  Nothing changes for contracts paid by invoice.</p>"""
    return f"""
  <p class="uz-ted">Ustanovení o předplatném koupeném přes Google Play, nové možnosti nákupu, platí už
  od zveřejnění těchto podmínek, ne až od {den}: týkají se jen takového nákupu. U smluv placených
  na fakturu se nic nemění.</p>"""


def _kroky_uz_ted(manifest: dict, *, en: bool = False) -> str:
    """Under the version line while the policy waits for the day of another
    change: the counting of the sign-up's steps runs from the publication
    (the lawyer, 29. 12. 2026), so the page must not date its description to
    that day. Only on the page — the waiting notice keeps its words, its day
    and its e-mail. Not where the previous wording has the row already."""
    drive = _predchozi(manifest, "zasady")
    if not drive or _vydano_hned(manifest, "zasady") or not KROKY_MIGRACE.exists() \
            or not any(r[0] == _KROKY_OD for r in _radky_od("zasady", drive)):
        return ""
    den = _verze(manifest, "zasady")[1]
    if en:
        return f"""
  <p class="uz-ted">We already count at which step newcomers do not finish creating an account. What this policy
  says of it (only aggregate counts, not linked to a person) therefore applies from its publication, not only
  from {_en_datum(den)}.</p>"""
    return f"""
  <p class="uz-ted">V jakém kroku zájemci nedokončí založení účtu, počítáme už teď. Co o tom tyto zásady říkají
  (jen souhrnné počty bez vazby na osobu), proto platí už od jejich zveřejnění, ne až od {den}.</p>"""


def _schranka_uz_ted(manifest: dict, *, en: bool = False) -> str:
    """Under the version line while the policy waits for its day and its
    notice tells the mail to the support address (_HNED_POD_CEKAJICI): that
    description holds from the publication, the rest from the day. Nothing
    once the policy holds."""
    if not _predchozi(manifest, "zasady") or _vydano_hned(manifest, "zasady"):
        return ""
    casti = manifest[_VYDANI]["zasady"].get("casti")
    if isinstance(casti, list) and _SCHRANKA not in casti:
        return ""
    den = _verze(manifest, "zasady")[1]
    if en:
        return f"""
  <p class="uz-ted">Our mailbox for e-mails to support is already in use. What this policy says of these
  e-mails (receiving and keeping them at Resend, their encrypted copy at GitHub, how long we keep them, and that an artificial
  intelligence assistant reads them first) therefore applies from its publication, not only from
  {_en_datum(den)}.</p>"""
    return f"""
  <p class="uz-ted">Firemní schránku pro e-maily na podporu už používáme. Co tyto zásady o těchto e-mailech
  říkají (příjem a uchování u společnosti Resend, zašifrovaná kopie u GitHubu, doba uložení a to, že je nejprve čte asistent s umělou
  inteligencí), proto platí už od jejich zveřejnění, ne až od {den}.</p>"""


def vykresli_zasady(manifest: dict) -> str:
    produkt = _produkt(manifest)
    rows = "\n".join(
        f"      <tr><td>{_esc(r['ucel'])}</td><td>{_esc(r['pole'])}</td>"
        f"<td>{_esc(r['zaklad'])}</td><td>{_retence_html(r)}</td></tr>"
        for r in _ukladame(manifest)
    )
    return f"""{_hlava(f"Zásady zpracování údajů — {produkt}")}
  <h1>Zásady zpracování údajů</h1>
{_meta(manifest, "zasady")}{_tlacitko_uz_ted(manifest)}{_play_uz_ted(manifest, "zasady")}{_schranka_uz_ted(manifest)}{_kroky_uz_ted(manifest)}

  <p>Služba <strong>{_esc(produkt)}</strong>, provozovatel a správce údajů
  {_identita_html(manifest, plna=False)}.{" Nejsme plátci DPH." if _neplatce(manifest) else ""} S dotazy k údajům nás kontaktujte na uvedeném e-mailu.</p>
  <p>Pověřence pro ochranu osobních údajů jsme nejmenovali — nesplňujeme žádnou z podmínek
  čl. 37 GDPR, které by nám to ukládaly. Dotazy k údajům vyřizuje kontaktní e-mail výše.</p>

  <h2>V jaké roli údaje zpracováváme</h2>
  <p>U údajů popsaných v těchto zásadách jsme <strong>správcem</strong> — rozhodujeme,
  proč a jak se zpracovávají.</p>
{_role_odstavec(manifest)}

  <h2>Jaké údaje ukládáme a proč</h2>
  <p>Právním základem je plnění smlouvy (poskytnutí služby, kterou jste si vyžádali,
  čl. 6 odst. 1 písm. b) GDPR) a u provozních a bezpečnostních záznamů náš oprávněný zájem
  (čl. 6 odst. 1 písm. f) GDPR) na tom, aby služba fungovala, nebyla zneužita a aby bylo
  možné dohledat příčinu poruchy nebo útoku.</p>
  <table>
    <thead>
      <tr><th>Účel</th><th>Údaje</th><th>Právní základ</th><th>Jak dlouho</th></tr>
    </thead>
    <tbody>
{rows}
    </tbody>
  </table>
  <p>Poskytnutí e-mailové adresy je smluvním požadavkem — bez ní nelze účet založit
  ani službu poskytovat. Ostatní údaje vznikají provozem služby. Nedochází
  k automatizovanému rozhodování ani profilování s právními účinky pro vás.</p>

  <h2>Kde údaje jsou a kdo je zpracovává</h2>
  <p>Data běží na infrastruktuře níže uvedených zpracovatelů; primární instance databáze
  je umístěna v Evropské unii. Údaje nikomu neprodáváme a nepředáváme je k reklamním účelům.
  Kategoriemi příjemců jsou dále {_dalsi_prijemci(manifest)}v nezbytném
  rozsahu orgány veřejné moci, ukládá-li nám to zákon.</p>
  <ul>
{_radky_sluzby(manifest, _s_postou)}
  </ul>{_play_prijemce_cs(manifest)}

{_PODPORA_AI_CS}
{_POMOCNIK_AI_CS if _ai(manifest) else ""}{_FOTO_ZASADY_CS if _foto(manifest) else ""}  <h2>Předávání mimo Evropskou unii</h2>
  <p>{_sidlo_cs(manifest)} Přestože primární
  instance databáze je v EU, může při provozu (zejména při podpoře, ochraně provozu
  a doručování e-mailů) dojít k přístupu k údajům ze Spojených států. Takové předání
  je zajištěno <strong>standardními smluvními doložkami</strong> Evropské komise
  podle čl. 46 odst. 2 písm. c) GDPR, které jsou součástí zpracovatelských smluv odkazovaných
  výše, případně rozhodnutím Evropské komise o odpovídající ochraně
  (rámec EU–USA pro ochranu údajů), je-li zpracovatel v tomto rámci certifikován.
  Kopii záruk vám na požádání poskytneme na kontaktním e-mailu.</p>

  <h2>Cookies</h2>
  <p>Používáme pouze technické cookies nezbytné pro chod služby — žádné sledovací
  ani reklamní. Pro takové cookies zákon souhlas nevyžaduje
  (§ 89 odst. 3 zákona č. 127/2005 Sb., o elektronických komunikacích):</p>
  <ul>
{_radky_cookies(manifest)}
  </ul>
  <p>Když si v aplikaci sami přepnete jazyk nebo měnu, prohlížeč si tuto volbu zapamatuje
  (úložiště prohlížeče, položka <code>sg-volba</code>), aby se příště nemusela opakovat. Nic
  jiného v ní není a nikam se neodesílá; smažete ji vymazáním dat stránky v prohlížeči.
  Výchozí měnu volíme podle země, ze které se připojujete — tu zná náš poskytovatel
  hostingu z připojení a nikde ji neukládáme.</p>
{_odstavec_uloziste(manifest)}
  <h2>Vaše práva</h2>
  <ul>
    <li><strong>Přístup k údajům a jejich výpis</strong> si kdykoli stáhnete přímo v aplikaci
    (Účet → Stáhnout moje data).</li>
    <li><strong>Smazání účtu a všech údajů</strong> provedete přímo v aplikaci
    (Účet → Smazat účet), postup i bez aplikace je na stránce
    <a href="smazani-uctu.html">Smazání účtu</a>. Z provozní databáze se údaje smažou okamžitě, ze zabezpečených
    záloh nejpozději do 30 dnů, kdy se zálohy přepíší. {_HLASENI_GITHUB_CS}
    {_zustava(manifest)} {_kopie_posty(manifest)}</li>
    <li>Máte také právo na <strong>opravu</strong>, <strong>omezení zpracování</strong>
    a <strong>přenositelnost</strong> údajů — napište nám na kontaktní e-mail výše.</li>
    <li><strong>Právo vznést námitku</strong> (čl. 21 GDPR): proti jakémukoli zpracování
    založenému na našem oprávněném zájmu (zejména {_namitka_vycet(manifest)}) můžete
    kdykoli vznést námitku na kontaktním e-mailu. Zpracování pak ukončíme, pokud neprokážeme
    závažné oprávněné důvody pro jeho pokračování.</li>
    <li>Se <strong>stížností</strong> se můžete obrátit na Úřad pro ochranu osobních údajů,
    Pplk. Sochora 27, 170 00 Praha 7 (<a href="https://uoou.gov.cz">uoou.gov.cz</a>).</li>
  </ul>
  <p>Na žádost odpovíme nejpozději do jednoho měsíce; ve složitých případech lze lhůtu
  prodloužit o další dva měsíce, o čemž vás vyrozumíme.</p>

  <h2>Bezpečnostní incidenty</h2>
  <p>Pokud by došlo k porušení zabezpečení údajů, ohlásíme je Úřadu pro ochranu osobních
  údajů do 72 hodin od zjištění, pokud je pravděpodobné, že pro vás představuje riziko.
  Bude-li pro vás představovat vysoké riziko, budeme o něm bez zbytečného odkladu
  informovat i vás. Postup máme písemně zpracován.</p>

  <h2>Změny těchto zásad</h2>
  <p>Zásady můžeme aktualizovat; podstatnou změnu oznámíme v aplikaci nebo e-mailem
  nejméně 30 dní předem. Historické verze poskytneme na vyžádání.</p>

  <h2>Související dokumenty</h2>
  <p><a href="podminky.html">Obchodní podmínky</a> ·
  <a href="zpracovatelska-smlouva.html">Zpracovatelská smlouva</a></p>

  <p><a href="index.html">Zpět do aplikace</a></p>
</body>
</html>
"""


# ── Obchodní podmínky ───────────────────────────────────────────────

# How the contract ends (the terms' čl. 9). "At any time without penalty by
# deleting the account" holds for an account paid by invoice, or with no
# subscription — but a Google Play subscription is Google's to end: deleting
# the account does not cancel it, Google keeps charging (čl. 3,
# smazani-uctu.html, functions/api/ucet/smazat.js warns of it, 409
# zrus_play). Said in čl. 3 only, čl. 9 promised the opposite, and the
# firm's lawyer read it as payments without performance (build 32 of
# GateLog, task 11). The behaviour stays (the lawyer, 18. 12. 2026: the
# warning and the confirmation in the app may stay; no cancel or refund
# through the Play API — the key would need a write permission); the words
# follow it. Only a product with the Play module: elsewhere not a word
# changes. A passage of its own (_CASTI "ukonceni_play").
def _ukonceni_cs(manifest: dict) -> str:
    if not _play(manifest):
        return "Zákazník může smlouvu ukončit kdykoli a bez sankce smazáním účtu v aplikaci."
    return """Zákazník může smlouvu ukončit kdykoli a bez sankce smazáním účtu v aplikaci; tak končí
  i předplatné objednané na webu a placené na fakturu. <strong>Předplatné koupené přes Google
  Play</strong> zákazník ukončí kdykoli a bez sankce jeho zrušením v Google Play (Platby
  a předplatná → Předplatná); zaplacené období doběhne. Smazáním účtu se předplatné z Google
  Play nezruší a Google ho účtuje dál, dokud ho zákazník v Google Play nezruší; když se
  předplatné obnovuje, aplikace na to před smazáním upozorní."""


def _ukonceni_en(manifest: dict) -> str:
    if not _play(manifest):
        return "The customer may end the contract at any time without penalty by deleting the account in the app."
    return """The customer may end the contract at any time without penalty by deleting the account in the app;
  this also ends a subscription ordered on the web and paid by invoice. A <strong>subscription bought through
  Google Play</strong> the customer ends at any time without penalty by cancelling it in Google Play (Payments
  &amp; subscriptions → Subscriptions); the paid period runs to its end. Deleting the account does not cancel
  a Google Play subscription, and Google keeps charging for it until the customer cancels it in Google Play;
  while the subscription renews, the app warns of this before the deletion."""


def _play_predplatne(manifest: dict) -> str:
    """Terms for the subscription bought in the Google Play app. The app
    sells only this way (Google Play Payments policy); the paid period is
    one and the same on the web and in the app."""
    if not _play(manifest):
        return ""
    neplatce = (" Údaj, že poskytovatel není plátcem DPH, se týká cen a faktur předplatného objednaného\n"
                "  na webu, ne ceny a dokladu v Google Play." if _neplatce(manifest) else "")
    return f"""  <p><strong>Předplatné v aplikaci z Google Play.</strong> Toto ustanovení se vztahuje jen
  na předplatné koupené přes Google Play; předplatného objednaného na webu a placeného na fakturu
  se netýká. V aplikaci nainstalované z Google Play se předplatné kupuje výhradně přes Google Play: platba probíhá platebním
  systémem Google Play, cena v měně a s daněmi podle země zákazníka, délka
  období a automatické obnovení jsou vidět v nabídce před nákupem. Předplatné se
  <strong>obnovuje automaticky</strong> na další období, dokud ho zákazník nezruší; zrušit
  ho lze kdykoli v Google Play (Platby a předplatná → Předplatná), nejpozději před koncem
  zaplaceného období, a zaplacené období doběhne.
  Zaplacené období platí stejně v aplikaci i na webu. Při změně ceny se u předplatného
  z Google Play postupuje podle pravidel Google Play, která zákazníka o změně předem
  informují. <strong>Smazáním účtu se předplatné v Google Play nezruší</strong> — Google ho
  účtuje dál, dokud ho zákazník nezruší v Google Play. Když se předplatné obnovuje, aplikace
  na to před smazáním upozorní a po potvrzení účet smaže.</p>
  <p><strong>S kým zákazník uzavírá smlouvu o předplatném z Google Play.</strong> Od <strong>1. března
  2027</strong> ji uzavírá vždy přímo s poskytovatelem ({_esc(_provozovatel(manifest))}), i když předplatné
  objednává a platí přes Google Play. Společnost Google jako provozovatel Google Play zajišťuje
  jen technickou distribuci aplikace, zprostředkování a zpracování plateb a technickou správu
  předplatného podle svých podmínek; není smluvní stranou této smlouvy ani poskytovatelem služby.
  U předplatného koupeného do 28. února 2027 platí totéž od jeho prvního obnovení po tomto dni.
  Do 28. února 2027 prodává předplatné v aplikaci z Google Play zákazníkům v Evropském hospodářském
  prostoru a ve Spojeném království Google Commerce Limited podle podmínek Google Play; povinnosti
  poskytovatele podle těchto podmínek platí i v této době.</p>
  <p><strong>Cena, daně a doklad v Google Play.</strong> Ceny předplatného zakoupeného prostřednictvím
  služby Google Play jsou uváděny jako konečné, včetně případných příslušných daní. Zpracování platby,
  výběr a odvod případné DPH a vystavení platebního či daňového dokladu za nákup v aplikaci zajišťuje
  společnost Google v souladu s podmínkami služby Google Play. Poskytovatel k takovému nákupu vlastní
  fakturu nevystavuje, ani podnikateli.{neplatce}</p>
"""


def _play_vady(manifest: dict) -> str:
    """Who answers for defects of the service bought in Google Play (čl. 5).
    We, before 1. 3. 2027 too; "only we" from that day, when Google stops
    being the seller — of a subscription bought before it, from its first
    renewal, as čl. 3 says (_play_predplatne; the lawyer, 24. 12. 2026)."""
    if not _play(manifest):
        return ""
    return """
  <p><strong>Služba koupená přes Google Play.</strong> Za funkčnost služby, její aktualizace a vyřízení vad
  a reklamací odpovídá i u předplatného koupeného přes Google Play poskytovatel, od 1. března 2027
  (u předplatného koupeného do 28. února 2027 od jeho prvního obnovení po tomto dni) výhradně
  on, nikoli Google. Takovou vadu zákazník oznámí přímo poskytovateli.</p>"""


# The withdrawal function (§ 1830a obč. zák. from 1. 1. 2027, Art. 11a of
# Directive 2011/83/EU; functions/api/odstoupeni.js, the card in
# web/simtegen.js). § 1820 odst. 1 písm. i) wants the terms to say it
# exists and where it is. The labels are the statute's own words; the
# English ones the Directive's. A passage of its own (_CASTI "odstoupeni"):
# the notice tells exactly this change. Every product with accounts has
# the function — the endpoint and the card come with the template refresh
# that brings this generator.
_TLACITKO_ODSTOUPENI_CS = """  <p>Odstoupit lze také přímo v aplikaci: po přihlášení je u předplatného po celou 14denní
  lhůtu tlačítko <strong>„Odstoupit od smlouvy“</strong> (rovnou k němu vede odkaz
  <a href="index.html?odstoupit">Odstoupit od smlouvy</a>). V krátkém prohlášení zkontrolujete,
  od které smlouvy odstupujete, doplníte své jméno, potvrdíte e-mail účtu, na který přijde
  potvrzení, a prohlášení odešlete tlačítkem <strong>„Potvrdit odstoupení od smlouvy“</strong>.
  Jeho přijetí vám bez zbytečného odkladu potvrdíme e-mailem, včetně obsahu prohlášení a data
  a času jeho odeslání, a ukážeme ho i v aplikaci.</p>
"""
_TLACITKO_ODSTOUPENI_EN = """  <p>You can also withdraw directly in the app: once you sign in, the <strong>“Withdraw from contract
  here”</strong> button is next to your subscription for the whole 14 days (the link
  <a href="index.html?odstoupit">Withdraw from contract here</a> takes you straight to it). In a short
  statement you check which contract you withdraw from, fill in your name, confirm the account e-mail the
  acknowledgement goes to, and send it with the <strong>“Confirm withdrawal”</strong> button. We acknowledge
  its receipt by e-mail without undue delay, with the content of the statement and the date and time it was
  sent, and show it in the app as well.</p>
"""


def _play_odstoupeni(manifest: dict) -> str:
    """Withdrawal for a Play purchase. The Play purchase sheet does not ask
    for the express request to start within the withdrawal period our web
    order asks for (§ 1824a odst. 3), so the right is kept in full: we
    refund everything rather than argue a request we never got."""
    if not _play(manifest):
        return ""
    return """  <p><strong>Předplatné koupené přes Google Play:</strong> výslovnou žádost o zahájení služby
  před uplynutím lhůty (§ 1824a odst. 3 občanského zákoníku) nákup přes Google Play nevyžaduje,
  právo odstoupit do 14 dnů proto trvá v plném rozsahu. Odstoupit můžete přímo u nás: tlačítkem v aplikaci,
  nebo nám napište na kontaktní adresu. Vrátíme <strong>celou zaplacenou částku</strong>, poměrnou část
  si neponecháme, a to přes Google Play; není-li to přes Google Play technicky možné, vrátíme ji
  přímo my. Pomůže, když připojíte číslo objednávky z potvrzení
  od Google Play (začíná „GPA.“) — podle něj nákup v Google Play dohledáme.</p>
"""


def _web_predplatne(manifest: dict) -> str:
    """The subscription ordered on the web: by invoice, for one period, and
    it does NOT renew — the opposite of the app's (audit before Play
    production, 18. 11. 2026: the terms said "never renews" for everything
    and "renews automatically" two lines below). "Faktura", not "daňový
    doklad": a firm that is not a VAT payer issues no tax document.
    In a product sold in the Google Play app the paragraph carries
    data-objednavka and the app hides it (_APLIKACE_STYL)."""
    return f"""  <p{_objednavka(manifest)}><strong>Předplatné objednané na webu.</strong> Objednávkové tlačítko je označeno
  slovy „Objednávka zavazující k platbě“ a před jeho stisknutím zákazník vidí rozsah,
  délku a celkovou cenu předplatného. Předplatné se hradí na základě faktury vystavené
  poskytovatelem, se splatností uvedenou na faktuře, a platí na objednané období.
  <strong>Samo se neobnovuje</strong> — další období si zákazník objedná znovu. Objedná-li ho
  ještě před koncem zaplaceného (nebo zkušebního) období, služba mu běží dál až do splatnosti
  faktury; zaplacením se předplatné prodlouží. Zaplacené období se v aplikaci zobrazuje u účtu.</p>
"""


def _objednavka(manifest: dict) -> str:
    """The attribute that hides a web-order paragraph in the Play app."""
    return " data-objednavka" if _play(manifest) else ""


# Čl. 1 of the terms: how the customer uses the service and what it needs
# (§ 1820 odst. 1 písm. k) obč. zák. — functionality and compatibility). A
# product with the Play module is also an Android app from Google Play (an
# app window on the same web service, CLAUDE.md), and "uses it in their
# browser, installs nothing" was untrue of that channel (the firm's lawyer,
# build 32, task 16). Without the module the words stay exactly as they
# were. Editorial for a product that sold in Play already (podminky 2.9):
# the words describe the channel its terms already governed (čl. 3, 4, 9)
# and add no duty, take no right; a product that adds Play gets them with
# the Play part, in force from publication (_PLAY_BEZ_LHUTY).
def _pouziti_cs(manifest: dict) -> str:
    if not _play(manifest):
        return "Zákazník ji používá ve svém prohlížeči, nic neinstaluje\n  a data vedená ve službě zůstávají jeho."
    return ("Zákazník ji používá ve svém prohlížeči, kde nic neinstaluje, nebo v aplikaci\n"
            "  pro Android z Google Play, která otevírá tutéž službu se stejnými daty; data vedená\n"
            "  ve službě zůstávají jeho.")


def _pouziti_en(manifest: dict) -> str:
    if not _play(manifest):
        return "The\n  customer uses it in their browser, installs nothing, and the data kept in the service remain theirs."
    return ("The\n  customer uses it in their browser, where nothing is installed, or in the Android app from "
            "Google Play,\n  which opens the same service with the same data; the data kept in the service remain "
            "theirs.")


def _aplikace_potreba_cs(manifest: dict) -> str:
    if not _play(manifest):
        return ""
    return ("Aplikaci pro Android z Google Play lze nainstalovat jen na zařízení s Androidem\n"
            "  s přístupem do Google Play (účet Google); i ona potřebuje připojení k internetu.\n  ")


def _aplikace_potreba_en(manifest: dict) -> str:
    if not _play(manifest):
        return ""
    return ("The Android app from Google Play can be installed only on an Android device\n"
            "  with access to Google Play (a Google account), and it too needs an internet connection.\n  ")


def vykresli_podminky(manifest: dict) -> str:
    produkt = _produkt(manifest)
    zkusebni = manifest.get("zkusebni_dni") or 30
    return f"""{_hlava(f"Obchodní podmínky — {produkt}", aplikace=_play(manifest))}
  <h1>Obchodní podmínky služby {_esc(produkt)}</h1>
{_meta(manifest, "podminky")}{_play_uz_ted(manifest, "podminky")}

  <p>Poskytovatel: {_identita_html(manifest, plna=True)}.{" Nejsme plátci DPH." if _neplatce(manifest) else ""}</p>

  <h2>1. Co je služba a pro koho je</h2>
  <p>Služba <strong>{_esc(produkt)}</strong> je webová aplikace poskytovaná na dálku
  (software jako služba). {_pouziti_cs(manifest)}</p>
  <p>K provozu stačí běžný aktuální prohlížeč (Chrome, Firefox, Safari, Edge) s povoleným
  JavaScriptem a cookies a připojení k internetu; jiný hardware ani software není potřeba.
  {_aplikace_potreba_cs(manifest)}Náklady na připojení nese zákazník podle sazeb svého operátora — poskytovatel si
  za použití prostředků komunikace na dálku nic neúčtuje.</p>
  <p>Službu mohou užívat podnikatelé i spotřebitelé, s výjimkou německé a polské jazykové verze,
  které jsou určeny výhradně podnikatelům. <strong>Spotřebitelem</strong> se rozumí
  člověk, který smlouvu uzavírá mimo rámec své podnikatelské činnosti. Ustanovení
  označená jako „pro spotřebitele“ platí jen pro ně; podnikatelů se netýkají.</p>

  <h2>2. Uzavření smlouvy a účet</h2>
  <p>Smlouva vzniká založením účtu (přihlášením jednorázovým e-mailovým odkazem)
  a trvá, dokud zákazník účet nesmaže nebo ji některá strana neukončí podle článku 9.
  Smlouva se uzavírá na dobu neurčitou; je v češtině a poskytovatel ji archivuje
  v elektronické podobě.</p>
  <p>Přihlašovací odkaz doručený na e-mail je klíčem k účtu. Zákazník proto dbá na to,
  aby k jeho e-mailové schránce neměl přístup nikdo nepovolaný, a neprodleně nám oznámí
  podezření na zneužití. Neodpovídá však za následky, které nezpůsobil a kterým nemohl
  rozumně zabránit.</p>

  <h2>3. Zkušební období, cena a předplatné</h2>
  <p>Po založení účtu je služba bezplatná po dobu <strong>{_esc(zkusebni)} dní</strong>. Po skončení
  zkušebního období se nic automaticky neúčtuje — další užívání je podmíněno tím,
  že si zákazník předplatné aktivně objedná nebo koupí.</p>
  <p>Aktuální ceník je dostupný v aplikaci před objednáním. Ceny objednávané na webu
  jsou {_s(manifest, 'cena_dph', 'doplnit: „včetně DPH“ / „bez DPH, poskytovatel není plátcem DPH“')}
  a jsou konečné — žádné další poplatky se neúčtují.</p>
{_web_predplatne(manifest)}{_play_predplatne(manifest)}  <p>Změna ceny se nedotkne již zaplaceného období; nová cena platí pro období objednaná
  nebo obnovená po její účinnosti. Zvýšení ceny oznámíme v aplikaci nebo e-mailem nejméně
  30 dní předem a zákazník, který se změnou nesouhlasí, může smlouvu do účinnosti změny
  ukončit bez jakékoli sankce.</p>
  <p>Není-li předplatné uhrazeno, přejde účet po uplynutí zaplaceného období do omezeného
  režimu: zákazník se přihlásí, vidí svá data, může si je stáhnout a účet smazat, ale nové
  záznamy nevkládá. Data se v omezeném režimu nemažou.</p>

  <h2>4. Odstoupení od smlouvy do 14 dnů (pro spotřebitele)</h2>
  <div class="spotrebitel">
  <p>Spotřebitel má právo odstoupit od smlouvy <strong>do 14 dnů ode dne jejího uzavření</strong>,
  a to bez udání důvodu a bez jakékoli sankce (§ 1829 občanského zákoníku).</p>
  <p>Odstoupit lze jakýmkoli jednoznačným prohlášením — e-mailem na kontaktní adresu uvedenou
  výše, nebo pomocí <a href="odstoupeni-formular.html">vzorového formuláře pro odstoupení</a>.
  Přijetí odstoupení potvrdíme bez zbytečného odkladu v textové podobě.</p>
{_TLACITKO_ODSTOUPENI_CS}  <p>Odstoupí-li spotřebitel, vrátíme mu všechny přijaté peněžní prostředky do 14 dnů
  stejným způsobem, jakým je zaplatil, není-li dohodnuto jinak; ponecháme si jen poměrnou
  část ceny podle následujícího odstavce, začala-li služba na jeho žádost už ve lhůtě.</p>
  <p><strong>Zahájení služby ve lhůtě a kdy právo na odstoupení zaniká:</strong> placenou
  službu začneme poskytovat před uplynutím 14denní lhůty jen na výslovnou žádost spotřebitele
  (§ 1824a odst. 3 občanského zákoníku). Žádost a poučení vyžadujeme samostatným zaškrtnutím
  při objednání předplatného a spotřebiteli je potvrdíme v textové podobě. Bez zaškrtnutí
  začneme placenou službu poskytovat až po uplynutí 14denní lhůty. Odstoupí-li spotřebitel
  poté, co služba na jeho žádost začala, uhradí poměrnou část sjednané ceny za službu
  poskytnutou do okamžiku odstoupení (§ 1834 občanského zákoníku). Právo odstoupit zaniká,
  teprve když byla služba v plném rozsahu poskytnuta, a to jen pokud začala s předchozím
  výslovným souhlasem spotřebitele a spotřebitel byl předem poučen, že poskytnutím plnění
  právo odstoupit zaniká (§ 1837 písm. a) občanského zákoníku).</p>
  <p>Bezplatné zkušební období není smlouvou za úplatu a spotřebitel z něj nemá žádný
  platební závazek; účet lze kdykoli smazat.</p>
{_play_odstoupeni(manifest)}  </div>

  <h2>5. Dostupnost, podpora a vady služby</h2>
  <p>Poskytovatel provozuje službu s odbornou péčí a po celou dobu trvání smlouvy zajišťuje,
  aby byla způsobilá k obvyklému účelu, měla obvyklé vlastnosti a odpovídala popisu v těchto
  podmínkách. Po dobu trvání smlouvy poskytuje aktualizace nutné pro zachování funkčnosti
  a zabezpečení služby.</p>
  <p>Plánovanou odstávku oznamuje předem, je-li to možné. Podpora probíhá e-mailem
  na adrese uvedené výše, v pracovní dny.</p>
  <div class="spotrebitel">
  <p><strong>Pro spotřebitele:</strong> má-li digitální služba vadu, má spotřebitel práva
  podle § 2389a a následujících občanského zákoníku — zejména právo na odstranění vady
  v přiměřené době, na přiměřenou slevu z ceny a při podstatné vadě na odstoupení od smlouvy.
  Tato práva nelze předem omezit ani vyloučit a nedotýká se jich nic, co je v těchto
  podmínkách uvedeno o dostupnosti nebo o omezení odpovědnosti. Vadu stačí oznámit
  e-mailem na kontaktní adresu.</p>
  </div>{_play_vady(manifest)}
  <p>Pro zákazníky-podnikatele platí, že poskytovatel negarantuje nepřetržitou dostupnost
  služby, není-li dohodnuto jinak.</p>

  <h2>6. Data zákazníka, export a přenositelnost</h2>
  <p>Data, která zákazník do služby vloží, jsou jeho. Poskytovatel je zpracovává výhradně
  pro provoz služby, podle <a href="zasady.html">zásad zpracování údajů</a>,
  a je-li zákazník správcem osobních údajů třetích osob (např. svých vlastních zákazníků),
  podle <a href="zpracovatelska-smlouva.html">zpracovatelské smlouvy</a>, která je součástí
  těchto podmínek.</p>
  <p>Zákazník si může kdykoli a zdarma přímo v aplikaci stáhnout kompletní výpis svých dat
  ve strukturovaném, běžně používaném a strojově čitelném formátu (JSON)
  a účet včetně dat smazat. Export zahrnuje všechny záznamy, které zákazník do služby vložil,
  a údaje o jeho účtu; nezahrnuje interní technické údaje poskytovatele (např. provozní logy)
  a údaje chráněné obchodním tajemstvím poskytovatele.</p>
  <p><strong>Přechod k jinému poskytovateli.</strong> Rozhodne-li se zákazník přejít
  k jiné službě, poskytovatel mu poskytne přiměřenou součinnost: umožní export podle
  předchozího odstavce a po dobu <strong>nejméně 30 dní</strong> od podání výpovědi
  (přechodné období) ponechá data dostupná ke stažení. Za samotný export a součinnost
  poskytovatel neúčtuje žádné poplatky. Po uplynutí přechodného období a dokončení přechodu
  poskytovatel data smaže. Tato pravidla odpovídají požadavkům nařízení (EU) 2023/2854
  (Data Act) na změnu poskytovatele služby zpracování dat.</p>

  <h2>7. Povinnosti zákazníka</h2>
  <p>Zákazník službu užívá v souladu s právními předpisy, nevkládá do ní obsah, k němuž nemá
  oprávnění, a nepokouší se obcházet její zabezpečení ani ji zatěžovat nad běžnou míru.
  Za obsah, který do služby vloží, odpovídá zákazník; vkládá-li do ní osobní údaje třetích
  osob, odpovídá za to, že k tomu má právní titul.</p>

  <h2>8. Odpovědnost</h2>
  <p>Poskytovatel odpovídá za škodu způsobenou porušením těchto podmínek. Neodpovídá
  za škodu způsobenou nesprávným užitím služby zákazníkem ani za okolnosti vylučující
  odpovědnost podle § 2913 odst. 2 občanského zákoníku.</p>
  <p><strong>Pro zákazníky-podnikatele</strong> je náhrada škody omezena částkou, kterou
  zákazník za službu zaplatil za posledních 12 měsíců, a nehradí se ušlý zisk. Omezení
  neplatí pro škodu způsobenou úmyslně nebo z hrubé nedbalosti.</p>
  <div class="spotrebitel">
  <p><strong>Pro spotřebitele</strong> se omezení náhrady škody podle předchozího odstavce
  <strong>neuplatní</strong>. Spotřebiteli se nahrazuje újma v plném rozsahu podle zákona;
  práva spotřebitele z vadného plnění ani na náhradu újmy nejsou nijak omezena
  (§ 1814 občanského zákoníku).</p>
  </div>
{_POMOCNIK_AI_PODMINKY_CS if _ai(manifest) else ""}{_FOTO_PODMINKY_CS if _foto(manifest) else ""}
  <h2>9. Ukončení smlouvy</h2>
  <p>{_ukonceni_cs(manifest)} Smazání
  je nevratné: před jeho dokončením aplikace nabídne stažení dat a vyžádá si potvrzení.
  Po smazání se data z provozní databáze odstraní okamžitě; ze zabezpečených záloh nejpozději
  do 30 dnů, kdy se zálohy přepíší.</p>
  <p>Poskytovatel může smlouvu vypovědět s výpovědní dobou 30 dní oznámenou e-mailem;
  výpovědní doba nikdy nepřesáhne 2 měsíce a po ní následuje přechodné období podle článku 6.
  Zaplacené předplatné za nevyužité období se v takovém případě vrací poměrně.</p>
  <p>Poskytovatel může smlouvu ukončit s okamžitou účinností jen při podstatném porušení
  podmínek zákazníkem, kterým se rozumí zejména vkládání protiprávního obsahu, útok
  na zabezpečení služby, její zneužití k rozesílání nevyžádaných sdělení nebo zatížení
  provozu nad běžnou míru. Není-li to vzhledem k povaze porušení vyloučeno, poskytovatel
  zákazníka nejprve vyzve k nápravě v přiměřené lhůtě. I při okamžitém ukončení umožní
  zákazníkovi po dobu 30 dní stažení dat.</p>
  <p>Ukončuje-li poskytovatel službu jako celek, oznámí to nejméně 60 dní předem, umožní
  stažení dat a vrátí poměrnou část předplatného.</p>

  <h2>10. Změny podmínek</h2>
  <p>Vzhledem k tomu, že jde o službu poskytovanou v běžném obchodním styku většímu počtu
  zákazníků, si poskytovatel podle § 1752 občanského zákoníku vyhrazuje právo tyto podmínky
  v přiměřeném rozsahu změnit — zejména při změně právní úpravy, rozsahu služby nebo
  technických podmínek provozu.</p>
  <p>Změnu oznámí v aplikaci a e-mailem nejméně 30 dní před její účinností, spolu s informací
  o tom, co se mění a o právu změnu odmítnout. Nesouhlasí-li zákazník, může smlouvu do
  účinnosti změny ukončit bez sankce; poskytovatel mu vrátí poměrnou část zaplaceného
  předplatného. Změna, která by zhoršila postavení zákazníka a s níž zákazník nesouhlasí,
  se na něj do konce zaplaceného období nepoužije.</p>

  <h2>11. Mimosoudní řešení sporů a dozor (pro spotřebitele)</h2>
  <div class="spotrebitel">
  <p>Spotřebitel má právo na mimosoudní řešení spotřebitelského sporu. Věcně příslušným
  subjektem je <strong>Česká obchodní inspekce</strong>, Ústřední inspektorát — oddělení ADR,
  Gorazdova 1969/24, 120 00 Praha 2, internetová adresa
  <a href="https://adr.coi.gov.cz">adr.coi.gov.cz</a>, e-mail adr@coi.gov.cz
  (§ 14 a § 20d a násl. zákona č. 634/1992 Sb., o ochraně spotřebitele).</p>
  <p>Návrh lze podat nejpozději do 1 roku ode dne, kdy spotřebitel poprvé uplatnil své právo
  u poskytovatele. Řízení je pro spotřebitele bezplatné.</p>
  <p>Dozor nad dodržováním povinností podle zákona o ochraně spotřebitele vykonává
  Česká obchodní inspekce (<a href="https://coi.gov.cz">coi.gov.cz</a>), dozor nad ochranou
  osobních údajů Úřad pro ochranu osobních údajů
  (<a href="https://uoou.gov.cz">uoou.gov.cz</a>).</p>
  </div>

  <h2>12. Závěrečná ustanovení</h2>
  <p>Smlouva se řídí právem České republiky. Je-li zákazník podnikatel, jsou k řešení sporů
  příslušné soudy podle sídla poskytovatele. Je-li zákazník spotřebitel, řídí se příslušnost
  soudu obecnou právní úpravou a spotřebitel může být žalován jen u soudu podle svého bydliště;
  volba práva nezbavuje spotřebitele ochrany, kterou mu poskytují kogentní předpisy státu
  jeho obvyklého pobytu.</p>
  <p>Je-li některé ustanovení těchto podmínek neplatné nebo nepoužitelné, zůstávají ostatní
  ustanovení v platnosti.</p>

  <p><a href="index.html">Zpět do aplikace</a> ·
  <a href="zasady.html">Zásady zpracování údajů</a> ·
  <a href="zpracovatelska-smlouva.html">Zpracovatelská smlouva</a> ·
  <a href="odstoupeni-formular.html">Formulář pro odstoupení</a></p>
</body>
</html>
"""


# ── Formulář pro odstoupení ─────────────────────────────────────────

def vykresli_odstoupeni(manifest: dict) -> str:
    # "Datum objednání" as in the statutory model form (nařízení vlády
    # č. 29/2023 Sb.): the 14 days run from the paid order, and that is
    # what functions/api/odstoupeni.js counts. The form used to ask for the
    # day the account was made — a customer whose free account was older
    # than 14 days read it as "too late" (the lawyer at Kusovník, 14. 12. 2026).
    produkt = _produkt(manifest)
    return f"""{_hlava(f"Vzorový formulář pro odstoupení od smlouvy — {produkt}")}
  <h1>Vzorový formulář pro odstoupení od smlouvy</h1>
  <p class="meta">Tento formulář vyplňte a odešlete jen v případě, že chcete odstoupit
  od smlouvy. Není povinné ho použít — odstoupit můžete jakýmkoli jednoznačným prohlášením.
  (§ 1820 odst. 1 písm. i) občanského zákoníku, příloha nařízení vlády č. 29/2023 Sb.,
  ve znění nařízení vlády č. 66/2026 Sb.)</p>
  <p><strong>Nejrychleji odstoupíte přímo v aplikaci:</strong>
  <a href="index.html?odstoupit">Odstoupit od smlouvy</a> — po přihlášení stačí doplnit jméno
  a stisknout „Potvrdit odstoupení od smlouvy“; přijetí vám hned potvrdíme e-mailem.</p>

  <div class="formular">
  <p><strong>Adresát:</strong><br>
  {_esc(_provozovatel(manifest))}, IČO {_s(manifest, 'ico', 'doplnit IČO')},
  se sídlem {_s(manifest, 'sidlo', 'doplnit sídlo')},<br>
  e-mail {_kontakt_html(manifest)}</p>

  <p>Oznamuji, že tímto odstupuji od smlouvy o poskytování služby
  <strong>{_esc(produkt)}</strong>.</p>

  <p>Datum objednání předplatného: ______________________</p>
  <p>E-mail účtu: ______________________</p>
  <p>Číslo faktury / dokladu (máte-li): ______________________</p>
  <p>Jméno a příjmení spotřebitele: ______________________</p>
  <p>Adresa spotřebitele: ______________________</p>
  <p>Bankovní účet pro vrácení peněz (nebylo-li placeno převodem): ______________________</p>
  <p>Datum: ______________________</p>
  <p>Podpis spotřebitele (pouze pokud je formulář zasílán v listinné podobě): ______________________</p>
  </div>

  <h2>Co bude následovat</h2>
  <p>Přijetí odstoupení vám bez zbytečného odkladu potvrdíme v textové podobě
  (e-mailem). Zaplacené peníze vám vrátíme do 14 dnů ode dne odstoupení stejným způsobem,
  jakým jste platili, nedohodneme-li se jinak.</p>
  <p>Začala-li placená služba na vaši výslovnou žádost už během 14denní lhůty, uhradíte
  poměrnou část ceny za službu poskytnutou do odstoupení (§ 1834 občanského zákoníku).
  Právo odstoupit zaniká, teprve když byla služba v plném rozsahu poskytnuta, pokud začala
  s vaším předchozím výslovným souhlasem a byli jste poučeni, že poskytnutím plnění právo
  odstoupit zaniká (§ 1837 písm. a) občanského zákoníku). Podrobnosti jsou v čl. 4
  <a href="podminky.html">obchodních podmínek</a>.</p>

  <p><a href="index.html">Zpět do aplikace</a></p>
</body>
</html>
"""


# ── Zpracovatelská smlouva ──────────────────────────────────────────

def _obsah_zakaznika(manifest: dict) -> str:
    return manifest.get("obsah_zakaznika_popis") or (
        "identifikační a kontaktní údaje (jméno, adresa, telefon, e-mail), údaje o zakázce "
        "nebo objednávce (popis, termíny, cena, místo plnění), fakturační údaje a obsah poznámek "
        "a volných textových polí, které správce vyplní")


def _subjekty_obsahu(manifest: dict) -> str:
    return manifest.get("subjekty_obsahu") or (
        "osoby, jejichž údaje správce do služby vloží — typicky jeho zákazníci a kontaktní "
        "osoby jeho obchodních partnerů, případně jeho pracovníci")


def vykresli_dpa(manifest: dict) -> str:
    produkt = _produkt(manifest)
    return f"""{_hlava(f"Zpracovatelská smlouva — {produkt}")}
  <h1>Smlouva o zpracování osobních údajů</h1>
{_meta(manifest, "dpa", cinna=True)}

  <p>Uzavřená podle čl. 28 nařízení (EU) 2016/679 (GDPR) mezi <strong>zákazníkem</strong>
  služby {_esc(produkt)} jako <strong>správcem</strong> a {_identita_html(manifest, plna=False)}
  jako <strong>zpracovatelem</strong>. Je součástí
  <a href="podminky.html">obchodních podmínek</a>.</p>

  <h2>1. Předmět, povaha, účel a doba zpracování</h2>
  <p><strong>Předmět a povaha:</strong> zpracovatel pro správce ukládá a zpřístupňuje osobní
  údaje, které správce vloží do služby. Zpracování je automatizované a zahrnuje uložení
  v databázi, zobrazení v aplikaci, zálohování, export a výmaz.</p>
  <p><strong>Účel:</strong> výhradně provoz služby pro správce. Zpracovatel údaje nevyužívá
  k vlastním účelům, neprodává je a nepředává k reklamním účelům.</p>
  <p><strong>Doba:</strong> zpracování trvá po dobu trvání smlouvy o poskytování služby
  a končí výmazem nebo vrácením údajů podle článku 10.</p>
  <p>Tato smlouva se týká <strong>obsahu, který do služby vloží správce</strong>. Netýká se
  údajů o účtu správce (e-mailová adresa, přihlašovací tokeny, relace, evidence předplatného,
  provozní logy) — u těch je zpracovatel v postavení samostatného správce a jejich zpracování
  popisují <a href="zasady.html">zásady zpracování údajů</a>.</p>

  <h2>2. Kategorie subjektů údajů a kategorie osobních údajů</h2>
  <p><strong>Subjekty údajů:</strong> {_esc(_subjekty_obsahu(manifest))}.</p>
  <p><strong>Kategorie osobních údajů:</strong> {_esc(_obsah_zakaznika(manifest))}.</p>
  <p>Přesný rozsah určuje správce tím, jaké údaje do služby vloží. Správce odpovídá za to,
  že k jejich zpracování má právní titul a že subjekty údajů řádně informoval.</p>
  <p>Služba <strong>není určena</strong> ke zpracování zvláštních kategorií údajů podle
  čl. 9 GDPR (údaje o zdravotním stavu, biometrické údaje apod.) ani údajů o rozsudcích
  v trestních věcech podle čl. 10 GDPR. Vloží-li je správce přesto, činí tak na vlastní
  odpovědnost a je povinen o tom zpracovatele předem informovat, aby bylo možné posoudit
  přiměřenost zabezpečení.</p>{_DPA_AI if _ai(manifest) else ""}{_FOTO_DPA_CS if _foto(manifest) else ""}

  <h2>3. Pokyny správce</h2>
  <p>Zpracovatel zpracovává údaje jen na doložené pokyny správce; pokynem je užívání služby
  podle obchodních podmínek a této smlouvy. Další pokyny zasílá správce na kontaktní e-mail;
  jde-li o pokyn nad rámec běžného provozu služby, mohou se strany dohodnout na úhradě
  nezbytných nákladů.</p>
  <p>Považuje-li zpracovatel pokyn za rozporný s GDPR nebo jiným předpisem o ochraně údajů,
  neprodleně na to správce upozorní a do vyjasnění není povinen pokyn vykonat.</p>
  <p>Údaje se zpracovávají v Evropské unii. Mimo EU je zpracovatel předá jen na pokyn správce
  nebo na základě právního předpisu EU či členského státu; v takovém případě o tom správce
  předem informuje, ledaže to daný předpis ze závažných důvodů veřejného zájmu zakazuje.
  Předání spojená se zapojením dalších zpracovatelů upravuje článek 6.</p>

  <h2>4. Důvěrnost</h2>
  <p>K údajům mají přístup jen osoby, které se k mlčenlivosti zavázaly smluvně nebo jsou
  vázány zákonnou povinností mlčenlivosti. Povinnost trvá i po skončení jejich zapojení
  do zpracování a po skončení této smlouvy.</p>

  <h2>5. Zabezpečení</h2>
  <p>Zpracovatel s ohledem na stav techniky, povahu zpracování a rizika uplatňuje zejména
  tato technická a organizační opatření (čl. 32 GDPR):</p>
  <ul>
    <li>šifrovaný přenos (HTTPS) a šifrování dat v klidu na straně poskytovatele infrastruktury;</li>
    <li>přihlášení bez hesel jednorázovými odkazy — v databázi jsou uloženy pouze otisky tokenů;</li>
    <li>oddělená databáze pro každý produkt s primární instancí v EU a oddělená testovací databáze
    (do testovací databáze se nekopírují produkční data);</li>
    <li>omezený a evidovaný přístup k produkčnímu prostředí, přístup jen pro nezbytné osoby;</li>
    <li>pravidelné zálohování s přepisem záloh nejpozději do 30 dnů;</li>
    <li>smazání účtu správcem přímo v aplikaci, které maže všechna jeho data;</li>
    <li>písemný postup při bezpečnostním incidentu a pravidelné ověřování účinnosti opatření.</li>
  </ul>
  <p>Zpracovatel může opatření měnit, nesmí však snížit dosaženou úroveň zabezpečení.</p>

  <h2>6. Další zpracovatelé</h2>
  <p>Správce uděluje obecné povolení k zapojení dalších zpracovatelů. Aktuálně jsou zapojeni:</p>
  <ul>
{_radky_sluzby(manifest)}
  </ul>
  <p>Zpracovatel uloží každému dalšímu zpracovateli smlouvou stejné povinnosti ochrany údajů,
  jaké má podle této smlouvy, zejména povinnost zavést dostatečné technické a organizační
  zabezpečení. Neplní-li další zpracovatel své povinnosti, <strong>odpovídá za jeho plnění
  správci v plném rozsahu zpracovatel</strong> (čl. 28 odst. 4 GDPR).</p>
  <p>Zamýšlenou změnu nebo doplnění dalších zpracovatelů oznámí zpracovatel v aplikaci nebo
  e-mailem nejméně 30 dní předem. Správce může proti změně v této lhůtě vznést námitku;
  nedojde-li k dohodě, může smlouvu o službě ukončit ke dni účinnosti změny bez sankce
  a s vrácením poměrné části předplatného.</p>
  <p>Předání mimo EU v rámci uvedených dalších zpracovatelů je zajištěno standardními
  smluvními doložkami Evropské komise podle čl. 46 odst. 2 písm. c) GDPR, které jsou součástí
  odkazovaných zpracovatelských smluv, případně rozhodnutím o odpovídající ochraně.
  Kopii záruk zpracovatel na žádost poskytne.</p>

  <h2>7. Součinnost</h2>
  <p>Zpracovatel je správci nápomocen:</p>
  <ul>
    <li><strong>při žádostech subjektů údajů</strong> (čl. 28 odst. 3 písm. e) GDPR) — výpis,
    oprava a výmaz údajů jsou správci dostupné přímo v aplikaci; u ostatních žádostí poskytne
    součinnost e-mailem bez zbytečného odkladu, nejpozději do 5 pracovních dnů. Obrátí-li se
    subjekt údajů se žádostí přímo na zpracovatele, zpracovatel ji nevyřizuje a bez zbytečného
    odkladu ji předá správci;</li>
    <li><strong>při plnění povinností podle čl. 32 až 36 GDPR</strong> — zabezpečení,
    ohlašování porušení, posouzení vlivu a předchozí konzultace, a to s ohledem na povahu
    zpracování a informace, které má k dispozici.</li>
  </ul>

  <h2>8. Doložení souladu a audit</h2>
  <p>Zpracovatel poskytne správci všechny informace potřebné k doložení splnění povinností
  podle čl. 28 GDPR a <strong>umožní audit</strong>, včetně inspekce, prováděný správcem nebo
  jím pověřeným auditorem, a k auditu poskytne součinnost (čl. 28 odst. 3 písm. h) GDPR).</p>
  <p>Praktické podmínky: audit se ohlašuje alespoň 14 dní předem, koná se v pracovní době,
  nesmí nepřiměřeně narušit provoz a auditor je vázán mlčenlivostí. Nejvýše jeden audit ročně
  je bezplatný; to neplatí, koná-li se audit po bezpečnostním incidentu nebo na základě
  pokynu dozorového úřadu. Tyto podmínky právo správce na audit neomezují, jen upravují
  jeho provedení.</p>

  <h2>9. Porušení zabezpečení</h2>
  <p>Zjistí-li zpracovatel porušení zabezpečení osobních údajů správce, ohlásí mu je
  bez zbytečného odkladu, <strong>nejpozději do 24 hodin od zjištění</strong>, aby správce
  stihl svou 72hodinovou lhůtu podle čl. 33 GDPR. Ohlášení obsahuje popis povahy porušení,
  dotčené kategorie a přibližný počet subjektů údajů a záznamů, pravděpodobné důsledky
  a přijatá či navržená opatření. Nejsou-li všechny informace dostupné najednou, poskytne
  je zpracovatel postupně bez dalšího zbytečného odkladu.</p>
  <p>Zpracovatel neohlašuje porušení týkající se údajů správce dozorovému úřadu ani subjektům
  údajů — to je povinností správce, ledaže ho správce ohlášením výslovně pověří.</p>

  <h2>10. Ukončení, výmaz a vrácení údajů</h2>
  <p>Po ukončení poskytování služby zpracovatel podle <strong>rozhodnutí správce</strong>
  osobní údaje buď vymaže, nebo mu je vrátí, a vymaže existující kopie
  (čl. 28 odst. 3 písm. g) GDPR). Správce své rozhodnutí sdělí nejpozději do konce
  přechodného období podle čl. 6 obchodních podmínek; nesdělí-li je, zpracovatel údaje
  po uplynutí tohoto období vymaže.</p>
  <p>Vrácením se rozumí export ve strukturovaném, běžně používaném a strojově čitelném formátu,
  který je správci dostupný přímo v aplikaci. Smazáním účtu v aplikaci správce volí výmaz.</p>
  <p>Z provozní databáze se údaje mažou okamžitě, ze záloh nejpozději do 30 dnů jejich přepisem.
  Déle se údaje uchovávají jen tam, kde to ukládá právo EU nebo členského státu;
  o takovém případu zpracovatel správce informuje.</p>

  <h2>11. Odpovědnost a závěrečná ustanovení</h2>
  <p>Odpovědnost stran se řídí čl. 82 GDPR a obchodními podmínkami; omezení náhrady škody
  sjednané v obchodních podmínkách se nevztahuje na povinnosti podle této smlouvy porušené
  úmyslně nebo z hrubé nedbalosti.</p>
  <p>Tato smlouva se řídí právem České republiky. Je-li některé její ustanovení v rozporu
  s GDPR, použije se GDPR a ostatní ustanovení zůstávají v platnosti.</p>

  <p><a href="index.html">Zpět do aplikace</a> ·
  <a href="podminky.html">Obchodní podmínky</a> ·
  <a href="zasady.html">Zásady zpracování údajů</a></p>
</body>
</html>
"""


# ── Záznam o činnostech zpracování ──────────────────────────────────

def vykresli_zaznam(manifest: dict) -> str:
    produkt = _produkt(manifest)
    provozovatel = _provozovatel(manifest)
    radky = "\n".join(
        f"| {r['entita']} | {r['ucel']} | {r['subjekty']} | {r['pole']} | {r['zaklad_cl']} | {_retence_md(r)} |"
        for r in _ukladame(manifest)
    )
    zprac = []
    for s in _zpracovatele(manifest):
        plny, zeme, kde, _ = _zpracovatel_radek(s)
        zaruky = "standardní smluvní doložky EK (čl. 46/2/c), případně rámec EU–USA pro ochranu údajů"
        zprac.append(f"| {plny}{f' ({zeme})' if zeme else ''} | {_s_postou(s, s.get('ucel', ''))} | "
                     f"{kde or '—'} | {zaruky} |")
    zpracovatele_jmena = "; ".join(_zpracovatel_radek(s)[0] for s in _zpracovatele(manifest))
    entity_b = [u for u in manifest.get("ukladame") or [] if _role_zpracovatel(u)]
    radky_b = "\n".join(f"| {u.get('entita', '')} | {u.get('ucel', '')} | {u.get('pole', '')} | {u.get('retence', '')} |"
                        for u in entity_b)
    tabulka_b = (f"""
Entity, ve kterých jsou údaje vložené zákazníkem:

| Entita | Účel | Kategorie údajů | Doba uložení (nesmaže-li je správce dříve) |
|---|---|---|---|
{radky_b}
""" if entity_b else "")
    return f"""<!-- {_HLAVICKA} -->
# Záznam o činnostech zpracování — {produkt}

**Verze:** {_verze(manifest, 'zaznam')[0]} · **poslední aktualizace:** {_verze(manifest, 'zaznam')[1]} · **zpracoval:** {_m(manifest, 'odpovedna_osoba', 'doplnit jméno')}
**Přezkoumat:** nejméně 1× ročně a při každé změně zpracování, zpracovatelů nebo účelů.

**Správce:** {provozovatel}, IČO {_m(manifest, 'ico', 'doplnit')}, se sídlem {_m(manifest, 'sidlo', 'doplnit')},
e-mail {_m(manifest, 'kontakt_email', 'doplnit')}, datová schránka {_m(manifest, 'datova_schranka', 'doplnit')}.
**Zástupce podle čl. 27 GDPR:** nejmenován (správce je usazen v EU).
**Pověřenec pro ochranu osobních údajů:** nejmenován — nesplněna žádná z podmínek čl. 37 GDPR.

Vedeno podle čl. 30 GDPR. Záznam má dvě části: **A** pro zpracování, kde je {provozovatel}
správcem, a **B** pro zpracování prováděná pro zákazníky, kde je {provozovatel} zpracovatelem.

---

## A. Záznam správce (čl. 30 odst. 1 GDPR)

### A.1 Účely a rozsah

| Entita / oblast | Účel | Kategorie subjektů | Kategorie údajů | Právní základ | Doba uložení |
|---|---|---|---|---|---|
{radky}

**Oprávněný zájem (čl. 6/1/f)** je u logů vymezen jako zajištění provozu, dostupnosti
a bezpečnosti služby a možnost dohledat příčinu poruchy nebo útoku. Test proporcionality:
{manifest.get('balancni_test') or BALANCNI_TEST}.

### A.2 Kategorie příjemců

Zpracovatelé uvedení v části A.3; {_play_prijemce_zaznam(manifest)}účetnictví: {_m(manifest, 'ucetni', 'doplnit obchodní firmu účetního')}; orgány veřejné moci
v rozsahu, v jakém to ukládá zákon. Údaje se neprodávají ani nepředávají k reklamním účelům.

### A.3 Zpracovatelé a předávání mimo EU

| Zpracovatel | Co dělá | Umístění | Záruky pro předání mimo EU |
|---|---|---|---|
{chr(10).join(zprac)}

Kopie záruk: uloženy u správce, na žádost poskytovány subjektům údajů.

{_kopie_posty(manifest)}

### A.4 Technická a organizační opatření (obecný popis, čl. 30 odst. 1 písm. g)

Šifrovaný přenos (HTTPS) a šifrování dat v klidu; přihlášení bez hesel (jednorázové e-mailové
odkazy, v databázi jen otisky tokenů); oddělená databáze na produkt s primární instancí v EU;
oddělená testovací databáze bez produkčních dat; omezený a evidovaný přístup k produkci;
zálohování s přepisem do 30 dnů; smazání účtu zákazníkem přímo v aplikaci maže všechna jeho
data; písemný postup při incidentu v `POSTUP_PRI_INCIDENTU.md`; roční přezkum opatření.

---

## B. Záznam zpracovatele (čl. 30 odst. 2 GDPR)

{provozovatel} zpracovává osobní údaje jako **zpracovatel** pro zákazníky služby, kteří
do aplikace vkládají údaje třetích osob. Právním rámcem je
`web/zpracovatelska-smlouva.html` (čl. 28 GDPR), uzavíraná jako součást obchodních podmínek.

| Položka | Obsah |
|---|---|
| **Správci, pro které se zpracovává** | zákazníci služby {produkt}; jmenný seznam vede správce v evidenci účtů (viz entita `uzivatele`) |
| **Kategorie zpracování** | uložení v databázi, zpřístupnění a zobrazení v aplikaci, zálohování, export na pokyn správce, výmaz |
| **Kategorie subjektů údajů** | {_subjekty_obsahu(manifest)} |
| **Kategorie údajů** | {_obsah_zakaznika(manifest)} |
| **Zvláštní kategorie (čl. 9/10)** | služba k nim není určena; jejich vkládání je smluvně vyloučeno |
| **Další zpracovatelé** | {zpracovatele_jmena} (viz A.3) |
| **Předání mimo EU** | jen na pokyn správce nebo v rámci dalších zpracovatelů, se zárukami podle A.3 |
| **Doba zpracování** | po dobu trvání smlouvy o službě; poté výmaz nebo vrácení dle volby správce |
| **Technická a organizační opatření** | shodná s A.4 |
{tabulka_b}
---

## Poznámky k vedení záznamu

- Výjimka z vedení záznamu pro subjekty pod 250 zaměstnanců (čl. 30 odst. 5 GDPR)
  se **nepoužije**, protože zpracování probíhá pravidelně a není příležitostné.
- Záznam se na vyžádání předkládá Úřadu pro ochranu osobních údajů.
- Zdrojem je `data-manifest.json` tohoto repozitáře; generuje `vykresli_zasady.py`.
"""


# ── Postup při incidentu ────────────────────────────────────────────

def vykresli_postup(manifest: dict) -> str:
    return f"""<!-- {_HLAVICKA} -->
# Postup při bezpečnostním incidentu

Platí pro každý produkt z této šablony. „Incidentem" se myslí důvodné podezření, že se
k uloženým údajům dostal někdo nepovolaný, že byly změněny nebo zničeny nebo se staly
nedostupnými (únik databáze, kompromitovaný token, chyba zpřístupňující cizí data,
ransomware, ztráta záloh).

**Odpovědná osoba:** {_m(manifest, 'odpovedna_osoba', 'doplnit jméno')}, zástup: {_m(manifest, 'zastup', 'doplnit jméno')}.
Kdo incident zjistí, uvědomí ji neprodleně — lhůty níže běží od okamžiku, kdy se
o incidentu dozvěděl kdokoli z firmy, ne od okamžiku, kdy se to dozvěděla odpovědná osoba.

---

## 1. Zastav škodu (hned)

Otoč Cloudflare API token a klíč k odesílání e-mailů, smaž všechny relace
(`DELETE FROM relace`), v krajním případě pozastav Pages projekt.
Nic z toho nepotřebuje ničí souhlas. Kompromitované přístupové údaje se nikdy
nepoužívají znovu ani v jiném prostředí.

## 2. Zapiš, co se stalo

Do evidence incidentů (`incidenty/RRRR-MM-DD-nazev.md`) zapiš:

- čas incidentu a čas zjištění (obojí),
- co uniklo — které entity a kategorie údajů,
- kolika účtů a přibližně kolika subjektů údajů se to týká,
- jak k tomu došlo a jak to bylo zjištěno,
- pravděpodobné důsledky pro dotčené osoby,
- přijatá a navržená opatření.

**Zapisuje se každý incident, i ten, který se nikam nehlásí.** Evidenci vyžaduje
čl. 33 odst. 5 GDPR a slouží jako doklad, že posouzení proběhlo.

## 3. Urči roli — tohle rozhoduje, komu se hlásí

| Čích údajů se incident týká | Naše role | Komu hlásíme |
|---|---|---|
| účty zákazníků, přihlašovací tokeny, relace, předplatné, logy | **správce** | ÚOOÚ do 72 h + dotčeným osobám při vysokém riziku |
| obsah, který do aplikace vložil zákazník (údaje jeho klientů) | **zpracovatel** | **dotčenému zákazníkovi do 24 h** — on pak hlásí ÚOOÚ sám |
| obojí zároveň | obě role | obě větve současně |

V roli zpracovatele **nehlásíme ÚOOÚ ani subjektům údajů** — to je povinnost zákazníka
jako správce (čl. 33 odst. 2 GDPR). Naší povinností je dát mu včas úplné podklady.

## 4. V roli správce: ohlášení ÚOOÚ do 72 hodin

Ohlas na https://uoou.gov.cz (formulář pro ohlášení porušení zabezpečení)
**do 72 hodin od zjištění**, pokud je pravděpodobné, že incident představuje riziko
pro práva a svobody dotčených osob (čl. 33 odst. 1 GDPR).

Riziko posuzuj podle typu a citlivosti údajů, snadnosti identifikace osob, závažnosti
důsledků, počtu dotčených osob a toho, zda byly údaje čitelné (šifrované × nešifrované).
U této šablony uniká nejvýš e-mail a data deklarovaná v manifestu — u úniku e-mailů
spolu s otisky tokenů riziko zpravidla dosaženo je; samostatný únik nečitelných otisků
tokenů bez e-mailů zpravidla ne. Závěr vždy odůvodni v evidenci.

Nestihne-li se 72 h, ohlas i tak a připoj **důvody prodlení** — pozdní ohlášení s odůvodněním
je přípustné, neohlášení ne. Nejsou-li všechny informace k dispozici, ohlas, co víš,
a zbytek doplň postupně.

## 5. Informuj dotčené osoby

- **V roli správce:** informuj dotčené osoby bez zbytečného odkladu, pokud incident
  představuje **vysoké riziko** pro jejich práva a svobody (čl. 34 GDPR). Sděl jim
  srozumitelně, co se stalo, co s tím děláme, co mají udělat oni a kontakt na nás.
  Informovat nemusíš, pokud byly údaje nečitelné (šifrované), pokud jsi přijal opatření,
  která vysoké riziko odvrátila, nebo pokud by to vyžadovalo nepřiměřené úsilí —
  tehdy stačí veřejné oznámení. Důvod zapiš do evidence.
- **V roli zpracovatele:** dotčené osoby neinformuješ ty, ale zákazník. Nabídni mu
  součinnost a podklady.
- **Vždy:** ať už je povinnost jakákoli, zvaž informování zákazníků z hlediska důvěry.
  Dobrovolné oznámení je v pořádku — jen ho neprezentuj jako zákonnou povinnost.

## 6. Oprav příčinu

Normální cestou (build větev → recenze → merge). Po vyřešení doplň poučení
do tohoto souboru v šabloně, ať ho zdědí další produkty, a zkontroluj, zda
zjištění nemění technická a organizační opatření popsaná v záznamu o činnostech
zpracování a ve zpracovatelské smlouvě — pokud ano, aktualizuj i je.

---

## Lhůty na jednom místě

| Kdy | Co |
|---|---|
| ihned | zastavit škodu, uvědomit odpovědnou osobu |
| do 24 h | v roli zpracovatele ohlásit dotčenému zákazníkovi |
| do 72 h od zjištění | v roli správce ohlásit ÚOOÚ (je-li riziko) |
| bez zbytečného odkladu | informovat dotčené osoby (je-li vysoké riziko) |
| průběžně | vést evidenci incidentů |

## Kontakty

- Odpovědná osoba a kontakt na správce: viz výše a `data-manifest.json` (`kontakt_email`)
- Úřad pro ochranu osobních údajů: https://uoou.gov.cz, Pplk. Sochora 27, 170 00 Praha 7
- **K ověření:** spadá-li firma pod zákon o kybernetické bezpečnosti (NIS2), hlásí se
  incidenty také NÚKIB. U poskytovatele cloudových služeb pod 50 zaměstnanci a s obratem
  do 10 mil. EUR to zpravidla neplatí — potvrdit a zapsat závěr sem.
"""


# ── Smazání účtu (Google Play: Account / Data deletion URL) ─────────

# Reports mirrored to GitHub (schranka_sifra.js) on deletion of the account
# (functions/api/ucet/smazat.js + schranka.vymaz_hlaseni). The page said the
# text "is replaced with a deletion notice" — true for the issue, but GitHub
# keeps the edit history (on a public repo anyone can open it), so the
# encrypted block stays there. Said as it is: encrypted, readable only by
# us, our decrypted copy erased, the encrypted form may remain in GitHub's
# history (audit 19. 11. 2026). One wording for the deletion page and the
# policy, so a lawyer reads one claim.
_HLASENI_GITHUB_CS = ("Kopie vašich hlášení u našeho poskytovatele GitHub jsou zašifrované — přečíst je "
                      "můžeme jen my. Při smazání účtu jejich text nahradíme větou o smazání a svou "
                      "rozšifrovanou kopii smažeme. Zašifrovaná podoba hlášení však může zůstat v historii "
                      "úprav, kterou GitHub uchovává; bez našeho klíče ji přečíst nelze.")
_HLASENI_GITHUB_EN = ("The copies of your reports at our provider GitHub are encrypted — only we can read "
                      "them. When the account is deleted we replace their text with a deletion notice and "
                      "delete our decrypted copy. The encrypted form of a report may, however, remain in "
                      "the edit history GitHub keeps; it cannot be read without our key.")


def _ma_odstoupeni(manifest: dict) -> bool:
    """The withdrawal button is in this product: its entity is declared."""
    return any(isinstance(u, dict) and u.get("entita") == "odstoupeni" for u in manifest.get("ukladame") or [])


def _zustava(manifest: dict, *, en: bool = False) -> str:
    """What stays after the account is deleted — one sentence for the policy
    and the deletion page, from the same facts as the policy's table (they
    said "only accounting documents" beside a table that lists more). Each
    item only where the product keeps it."""
    podpora = _retence_podpory(manifest)
    if en:
        polozky = ["accounting and tax documents (invoices) for as long as the law requires"]
        if _ma_odstoupeni(manifest):
            polozky.append("a copy of the confirmation of your withdrawal from the contract for at most 3 years")
        if ZKUSEBNI_MIGRACE.exists():
            polozky.append("a fingerprint of your e-mail address (not the address itself) and the date the account "
                           "was created for 12 months after deletion, so that signing in again does not give a new "
                           "free trial")
        return f"We keep longer: {'; '.join(polozky)}; and e-mail correspondence with support for {_esc(_en_cas(podpora))}."
    # An item that ends with a clause closes it with a comma, also before "a".
    veta = "Déle uchováváme účetní a daňové doklady (faktury) po dobu, kterou ukládá zákon,"
    if _ma_odstoupeni(manifest):
        veta += " kopii potvrzení o přijetí odstoupení od smlouvy nejdéle 3 roky"
        veta += "," if ZKUSEBNI_MIGRACE.exists() else ""
    if ZKUSEBNI_MIGRACE.exists():
        veta += (" otisk vaší e-mailové adresy (ne adresu samotnou) a datum vzniku účtu 12 měsíců od smazání účtu, "
                 "aby nové přihlášení nedávalo novou zkušební dobu,")
    return f"{veta} a e-mailovou komunikaci s podporou {_esc(podpora)}."


# The encrypted copy of an e-mail to support (the lawyer, 24. 12. 2026, his
# wording; in two sentences, so that the note on GitHub's history covers the
# deletion after the period as well): as long as the correspondence itself,
# never "while we keep the records there" — with our key it is personal data.
def _kopie_posty(manifest: dict, *, en: bool = False) -> str:
    doba = manifest.get("retence_podpora") or RETENCE_PODPORA
    if en:
        return (f"We keep the encrypted copy of an e-mail you sent to our support address at GitHub for the same time as "
                f"the correspondence with support (at most {_esc(_en_cas(doba))}, for legal claims for no longer than "
                "3 years); at your request we delete it earlier. Deleting means that we replace its text with a "
                "deletion notice; the earlier encrypted form may remain in GitHub's edit history, but it cannot be "
                "read without our key.")
    return ("Zašifrovanou kopii e-mailu, který jste nám poslali na adresu podpory, uchováváme u GitHubu po stejnou dobu "
            f"jako komunikaci s podporou (nejvýš {_esc(doba)}, u právních nároků nejdéle 3 roky); na vaši žádost ji "
            "smažeme dříve. Smazání znamená, že její text nahradíme větou o smazání; starší zašifrovaná podoba může "
            "zůstat v historii úprav GitHubu, bez našeho klíče ji však přečíst nelze.")


def _posta_po_smazani(manifest: dict, *, en: bool = False) -> str:
    """The deletion page, right after what happens to the reports: the same
    must not be read of the e-mails (the same answer). "You can ask", not
    "we delete": an e-mail a legal claim needs may be kept (Art. 17(3)(e))."""
    doba = manifest.get("retence_podpora") or RETENCE_PODPORA
    if en:
        return ("E-mails you sent to our support address are not deleted with the account, nor is their encrypted copy at "
                f"GitHub: we keep them for at most {_esc(_en_cas(doba))}, for legal claims for no longer than 3 years; you "
                "can ask us to delete them sooner.")
    return ("E-maily, které jste nám poslali na adresu podpory, se smazáním účtu samy nesmažou, ani jejich zašifrovaná "
            f"kopie u GitHubu: uchováváme je nejvýš {_esc(doba)}, u právních nároků nejdéle 3 roky; o dřívější "
            "smazání nás můžete požádat.")


def vykresli_smazani(manifest: dict) -> str:
    """The page Google Play's "delete account" and "delete data" links point
    to (vykresli_aplikaci.smazani_uctu_cesta). Google wants the steps
    prominent and about this app; they pointed at the privacy policy, where
    erasure is one bullet, in Czech only — and an app from Google Play is
    sold in English too (audit before Play production, 18. 11. 2026). Both
    languages on one static page: it is read by Google's reviewer and by
    someone who may no longer be able to open the app."""
    produkt = _esc(_produkt(manifest))
    kontakt = _kontakt_html(manifest)
    provozovatel = _esc(_provozovatel(manifest))
    play_cs = play_en = ""
    if _play(manifest):
        play_cs = """  <p><strong>Předplatné z Google Play smazáním účtu nekončí.</strong> Google ho účtuje dál,
  dokud ho nezrušíte v Google Play (Platby a předplatná → Předplatná) — nejlépe ještě před
  smazáním účtu. Účet můžete smazat i s běžícím předplatným: aplikace vás na něj upozorní
  a účet smaže, až to potvrdíte.</p>
"""
        play_en = """  <p><strong>Deleting the account does not end a Google Play subscription.</strong> Google keeps
  charging for it until you cancel it in Google Play (Payments &amp; subscriptions → Subscriptions),
  preferably before you delete the account. You can delete the account while the subscription still
  runs: the app warns you and deletes the account once you confirm.</p>
"""
    return f"""{_hlava(f"Smazání účtu a údajů — {_produkt(manifest)}")}
  <h1>Smazání účtu a údajů — {produkt}</h1>
{_meta(manifest, "smazani")}
  <p>Službu {produkt} provozuje {provozovatel}, kontakt {kontakt}.</p>

  <h2>V aplikaci</h2>
  <ol>
    <li>Přihlaste se do aplikace {produkt}.</li>
    <li>Otevřete <strong>Účet</strong>.</li>
    <li>Klepněte na <strong>Smazat účet</strong> a smazání potvrďte. Předtím si můžete
    stáhnout svá data (<strong>Stáhnout moje data</strong>).</li>
  </ol>
{play_cs}
  <h2>Bez aplikace</h2>
  <p>Napište nám na {kontakt} z e-mailu, kterým se přihlašujete, s předmětem
  „Smazání účtu“. Účet smažeme a potvrdíme to nejpozději do jednoho měsíce.</p>

  <h2>Co se smaže a co zůstává</h2>
  <ul>
    <li>Účet, všechna data, která jste do služby vložili, přihlašovací údaje a hlášení
    chyb se z provozní databáze smažou <strong>okamžitě</strong>, ze zabezpečených záloh
    nejpozději do 30 dnů.</li>
    <li>{_HLASENI_GITHUB_CS}</li>
    <li>{_posta_po_smazani(manifest)}</li>
    <li>{_zustava(manifest)}</li>
    <li>Souhrnné počty bez vazby na účet (např. kolik lidí službu navštívilo) nejsou
    osobní údaje a zůstávají.</li>
  </ul>
  <p>Podrobnosti jsou v <a href="zasady.html">zásadách zpracování údajů</a>.</p>

  <section lang="en">
  <h2>Deleting your account and data — {produkt}</h2>
  <p class="meta">Version {_verze(manifest, "smazani")[0]} · effective from {_en_datum(_verze(manifest, "smazani")[1])}.</p>
  <p>{produkt} is run by {provozovatel}, contact {kontakt}.</p>
  <h3>In the app</h3>
  <ol>
    <li>Sign in to {produkt}.</li>
    <li>Open <strong>Account</strong>.</li>
    <li>Tap <strong>Delete account</strong> and confirm. You can download your data first
    (<strong>Download my data</strong>).</li>
  </ol>
{play_en}  <h3>Without the app</h3>
  <p>Write to {kontakt} from the e-mail address you sign in with, subject “Account deletion”.
  We delete the account and confirm it within one month at the latest.</p>
  <h3>What is deleted and what stays</h3>
  <ul>
    <li>The account, all data you entered, sign-in records and bug reports are deleted from
    the live database <strong>immediately</strong> and from secured backups within 30 days.</li>
    <li>{_HLASENI_GITHUB_EN}</li>
    <li>{_posta_po_smazani(manifest, en=True)}</li>
    <li>{_zustava(manifest, en=True)}</li>
    <li>Aggregate counts not linked to any account (such as how many people visited) are not
    personal data and stay.</li>
  </ul>
  <p>{'Details are in the <a href="privacy.html">privacy policy</a>.' if _anglicky() else
     'Details are in the privacy policy (<a href="zasady.html">zasady.html</a>, in Czech).'}</p>
  </section>

  <p><a href="index.html">Zpět do aplikace / Back to the app</a></p>
</body>
</html>
"""


# ── English: privacy.html, terms.html ──────────────────────────────
# A product for the world speaks English from its first version (batch B)
# and Google Play shows its English listing by default — yet the privacy
# policy and the terms were Czech only (audit before Play production,
# 18. 11. 2026). Generated only for a product whose app declares English
# (simtegen-jazyky in web/index.html); a Czech product gets nothing new.
# The template's own entities, services and cookies are translated here;
# a product's own entity carries its English in the manifest
# (ukladame[].en = {ucel, pole, retence}) — the builder's gate asks for it
# (stavitel._pravni_en_chybi). Anything still only in Czech is shown in
# Czech and marked, never silently dropped: the Czech version is the one a
# lawyer approved.

def _anglicky(koren: Path | None = None) -> bool:
    """The app declares English (the same meta simtegen.js reads)."""
    try:
        text = (koren / INDEX if koren else INDEX).read_text(encoding="utf-8")
    except OSError:
        return False
    m = re.search(r'<meta\s+name="simtegen-jazyky"\s+content="([^"]*)"', text)
    return bool(m) and "en" in m.group(1).split()


_V_CESTINE = " (in Czech)"
_CESKA_PISMENA = re.compile(r"[ěščřžýáíéůúňťďĚŠČŘŽÝÁÍÉŮÚŇŤĎ]")

# The template's entities (sablona_pamet/data-manifest.json, stavitel's
# _INFRA_ENTITY and the Play module): {entita: (purpose, data, retention)}.
_EN_ENTITY = {
    "uzivatele": ("customer account and sign-in", "e-mail address, account creation time, app language",
                  "until the customer deletes the account"),
    "prihlasovaci_odkazy": ("one-time sign-in by an e-mailed link",
                            "token digest, e-mail address, expiry, app language", "24 hours"),
    "relace": ("keeping you signed in", "token digest, link to the account, expiry",
               "30 days from the last use of the app, at most 90 days from signing in"),
    "predplatne": ("record of the paid subscription period; an e-mail a week before a prepaid period ends "
                   "(only when paying by invoice, at most once per period; no advertising)",
                   "link to the account, end date of the subscription, payment note (e.g. document number)",
                   "until the customer deletes the account; the operator keeps accounting documents outside "
                   "the app for the period required by law"),
    "hlaseni": ("your reports and questions about the app and our answers; we let you know about an answer "
                "by e-mail (with its text, at most once per answer)",
                "report text, status, answer, record number in the support system, time",
                "until the customer deletes the account"),
    "platby": ("record of paid subscription periods (payment history)",
               "link to the account, number of months paid, payment note, time of the entry",
               "until the customer deletes the account; the operator keeps accounting documents outside "
               "the app for the period required by law"),
    "objednavky": ("subscription order and record of the consent to start the service",
                   "link to the account, length and option of the subscription, price, billing details, "
                   "whether you are a consumer, the consent to start and its time, status",
                   "until the customer deletes the account; the operator keeps accounting documents outside "
                   "the app for the period required by law"),
    "zkusebni_doba": ("notices that the free trial is about to end and has ended (in the app and in at most "
                      "three service e-mails — 2–3 days and 1 day before the end and after it; no advertising)",
                      "link to the account, end date of the trial as the app derives it from your account",
                      "until the customer deletes the account"),
    "ukazkova_data": ("filling an empty account with made-up sample records on your request, and removing "
                      "them with one tap",
                      "link to the account, numbers of the sample records, time loaded (the sample data "
                      "itself is made up)",
                      "until the sample data is removed or the customer deletes the account"),
    "play_nakupy": ("subscription bought in the Google Play app: verifying the purchase with Google and "
                    "the period it pays for",
                    "link to the account, Google Play purchase token, product, end of the paid period, "
                    "subscription state, time of the last check",
                    "until the customer deletes the account"),
}
_EN_UPOMINKY_ZAKLAD = ("so that each notice about the end of the trial or of a prepaid period and each "
                       "e-mail with an answer to a report goes out at most once")
_EN_UPOMINKY_ODCHOD = ("and so that the question why you do not continue can be answered only once per ended "
                       "period (we remember that you answered, not what)")
_EN_UPOMINKY_PRAVNI = ("and so that the e-mail announcing a change of the terms or the policy reaches each "
                       "account at most once")
_EN_UPOMINKY_RECENZE = ("and so that the request to rate the app in Google Play appears at most twice (only "
                        "after a repeated payment, never by e-mail)")

# Standard legal bases as the template writes them.
_EN_ZAKLAD = {
    "plnění smlouvy": "performance of the contract",
    "plnění smlouvy, u nezákazníků oprávněný zájem; u právních nároků oprávněný zájem určit a hájit "
    "právní nároky (čl. 6 odst. 1 písm. f) GDPR)": "performance of the contract; legitimate interest for non-customers; "
                                                   "for legal claims our legitimate interest in establishing and "
                                                   "defending legal claims (Article 6(1)(f) GDPR)",
    "oprávněný zájem — vyhodnocení účinnosti propagace": "legitimate interest — measuring how well our "
                                                         "promotion works",
    "oprávněný zájem — funkční a bezpečná služba": "legitimate interest — a working and secure service",
    "oprávněný zájem — zlepšování služby": "legitimate interest — improving the service",
    "oprávněný zájem — ochrana zkušební doby před zneužitím": "legitimate interest — protecting the free trial "
                                                              "from abuse",
    "oprávněný zájem — provoz a zabezpečení služby": "legitimate interest — running and securing the service",
    "plnění právní povinnosti (zákon o účetnictví, zákon o DPH)": "compliance with a legal obligation "
                                                                  "(Accounting Act, VAT Act)",
}

# Retention as the template and products usually write it: the fixed
# phrases, then "N <unit>". Whatever stays Czech is marked.
_EN_CAS_FRAZE = (
    # The support mail (_retence_podpory), before the units change its words.
    (_RETENCE_SCHRANKA, "; in our company mailbox, for complaints, withdrawals from the contract or other legal claims, "
                        "for no longer than 3 years"),
    ("nejvýš", "at most"),
    ("do smazání účtu zákazníkem", "until the customer deletes the account"),
    (_RETENCE_KROKY, "The e-mail is not stored for this purpose (it is evaluated only at the moment of the request); "
                     "the anonymous aggregate counts are kept without being linked to anyone."),
    # The template's own "zdroj příchodu" row (25. 11. 2026: it stayed Czech,
    # marked, in every English policy).
    ("u účtu do jeho smazání", "with the account until it is deleted"),
    ("vedeno mimo aplikaci", "kept outside the app"),
    ("souhrnné počty bez osobních údajů", "aggregate counts without personal data"),
    ("od posledního použití", "from the last use"),
    ("od smazání účtu", "from the deletion of the account"),
    ("nejdéle", "at most"),
)
_EN_JEDNOTKY = (
    (r"(\d+)\s*(?:let|roků|roky|rok)\b", r"\1 years"),
    (r"(\d+)\s*(?:měsíců|měsíce|měsíc)\b", r"\1 months"),
    (r"(\d+)\s*(?:dnů|dní|dny|den)\b", r"\1 days"),
    (r"(\d+)\s*(?:hodin|hodiny|hodina)\b", r"\1 hours"),
)


def _en_cas(text: str) -> str:
    if not text:
        return ""
    out = text
    for cs, en in _EN_CAS_FRAZE:
        out = out.replace(cs, en)
    for vzor, nahrada in _EN_JEDNOTKY:
        out = re.sub(vzor, nahrada, out)
    out = out.replace(" a ", " and ").replace("; ", "; ")
    return out if not _CESKA_PISMENA.search(out) else text + _V_CESTINE


def _en_text(text: str) -> str:
    """A product's own Czech words, kept but marked."""
    return text + _V_CESTINE if text and _CESKA_PISMENA.search(text) else text


_EN_SLUZBY = {
    "Cloudflare": ("Cloudflare, Inc.", "hosting of the app and the database (primary instance in the EU)",
                   "primary database instance in the EU"),
    "Resend": ("Resend (Plus Five Five, Inc.)", "sending account e-mails: the sign-in link, order "
               "confirmations, notices about the end of the trial and of prepaid periods, and answers to "
               "reports", "USA / EU"),
    "GitHub": ("GitHub, Inc. (Microsoft)", "keeping customers' reports for support (report text, technical "
               "details of the page and an anonymous account fingerprint with whether the subscription is "
               "paid and the account's age — encrypted, GitHub sees only an unreadable block; no e-mail, no "
               "name)", "USA / EU"),
    "Amazon Web Services": ("Amazon Web Services EMEA SARL", "the AI assistant, only when you turn it on: a "
                            "language model (Claude by Anthropic) in AWS data centres in the EU processes the text "
                            "you paste for a suggestion and returns a suggestion; the content is not retained, not "
                            "used for training, and the model's author has no access to it (details in the section "
                            "AI assistant)", "EU"),
    "Mistral AI": ("Mistral AI SAS", "the AI helper (backup provider), only when you switch it on: the text you "
                   "paste or pick for a suggestion is processed by a language model in the EU, which returns a "
                   "suggestion; we do not store the text; no e-mail or account name", "EU"),
    "Anthropic": ("Anthropic, PBC", "automatically sorting reports and questions sent to support and "
                  "answering ordinary questions with artificial intelligence (the report text and technical "
                  "details of the page, no e-mail or name unless you write them into the text yourself); the "
                  "data is not used to train models; more complex and legal matters are handled by a person",
                  "USA"),
}
# The template's purposes once the withdrawal acknowledgement joined them
# (functions/api/odstoupeni.js; stavitel's refresh appends it in Czech).
_EN_SLUZBY_ODSTOUPENI = {
    "Resend": "sending account e-mails: the sign-in link, order confirmations, notices about the end of the "
              "trial and of prepaid periods, answers to reports, and acknowledgements of a withdrawal from the "
              "contract",
}
# The Czech purposes _EN_SLUZBY translates: the template's manifest
# (sablona_pamet/data-manifest.json, also its earlier wordings that older
# products still carry), the Play module (stavitel's prompt), the AI module
# (moduly/ai/manifest.json) and _ANTHROPIC. Any other wording is the
# product's own — Pneusklad's Resend also sends the next day's preparation
# list, Gatelog's reminders to the customer's clients — and the template's
# English said nothing of it (the lawyer, 9. 12. 2026).
_CS_SLUZBY_SABLONY = {
    "Cloudflare": ("hosting aplikace a databáze (primární instance v EU)",),
    "Resend": (
        "odeslání přihlašovacího odkazu na e-mail",
        "odeslání e-mailů k účtu: přihlašovací odkaz, potvrzení objednávky a upozornění na konec zkušebního "
        "období",
        "odeslání e-mailů k účtu: přihlašovací odkaz, potvrzení objednávky a upozornění na konec zkušebního "
        "a předplaceného období",
        "odeslání e-mailů k účtu: přihlašovací odkaz, potvrzení objednávky a upozornění na konec zkušebního "
        "a předplaceného období a odpovědi na hlášení",
        "odeslání e-mailů k účtu: přihlašovací odkaz, potvrzení objednávky a upozornění na konec zkušebního "
        "a předplaceného období a odpovědi na hlášení a potvrzení přijetí odstoupení od smlouvy",
    ),
    "GitHub": (
        "evidence hlášení zákazníků pro podporu (jen text hlášení, bez údajů o účtu)",
        "evidence hlášení zákazníků pro podporu (text hlášení a technické údaje o stránce, šifrovaně — "
        "GitHub vidí jen nečitelný blok; bez údajů o účtu)",
        "evidence hlášení zákazníků pro podporu (text hlášení, technické údaje o stránce a anonymní otisk "
        "účtu s údajem, zda je předplatné zaplacené, a stářím účtu — šifrovaně, GitHub vidí jen nečitelný "
        "blok; bez e-mailu a jména)",
    ),
    "Google Play": ("prodej předplatného v aplikaci z Google Play a ověření nákupu (platbu zpracovává Google)",),
    "Amazon Web Services": (
        "pomocník AI, jen když ho zapnete: jazykový model (Claude od Anthropicu) v datových centrech AWS "
        "v EU zpracuje text, který k návrhu sami vložíte, a vrátí návrh; obsah se neuchovává, nepoužívá "
        "k trénování a autor modelu k němu nemá přístup (podrobně v oddílu Pomocník AI)",
    ),
    "Anthropic": (_ANTHROPIC["ucel"],),
}


def _sluzba_vlastni(s: dict) -> bool:
    """Does the product describe this processor in its own words (a purpose
    _EN_SLUZBY does not translate)? Whitespace aside: the manifest is
    hand-written JSON, a wrapped line is not a new purpose."""
    ucel = " ".join(str(s.get("ucel") or "").split())
    return bool(ucel) and ucel not in _CS_SLUZBY_SABLONY.get(s.get("nazev") or "", ())


def _sluzba_en(s: dict) -> tuple[str, str, str]:
    """(full name, purpose, location) of a processor in English. The
    product's own ucel_en first — it translates the purpose the Czech page
    prints; the template's fixed text only for a purpose it translates;
    else the Czech purpose, marked "(in Czech)": a reader who is told the
    page is Czech there is not misled, one given the template's narrower
    English is (Pneusklad's Resend, Gatelog's reminders)."""
    nazev = s.get("nazev") or ""
    plny, ucel_sablony, kde = _EN_SLUZBY.get(nazev, (_ZPRACOVATELE_SIDLO.get(nazev, (nazev,))[0], "", ""))
    vlastni = " ".join(str(s.get("ucel_en") or "").split())
    if vlastni:
        ucel = vlastni
    elif ucel_sablony and not _sluzba_vlastni(s):
        ucel = _EN_SLUZBY_ODSTOUPENI.get(nazev, ucel_sablony) if "odstoupení" in str(s.get("ucel")) \
            else ucel_sablony
    else:
        ucel = _en_text(str(s.get("ucel") or ""))
    # The location only when the purpose does not say it already (as in the
    # Czech list: Cloudflare's purpose names the EU instance itself).
    if kde and (_obsahuje(ucel, kde) or (_obsahuje(kde, "primary") and _obsahuje(ucel, "primary"))):
        kde = ""
    return plny, ucel, kde


def en_chybi(manifest: dict) -> list[str]:
    """What the English pages (privacy.html, the English DPA) cannot say in
    English from this manifest: a processor with its own purpose and no
    ucel_en, a browser item without en.ucel/en.trvani. For a product that
    speaks English. kontrola_manifestu.py prints it, stavitel's gate returns
    the build with it — not a CI failure, so an older bilingual product's
    template refresh is not blocked until its next build writes them."""
    chybi = []
    sluzby = manifest.get("sluzby_treti_strany")
    # A number or a string there crashed with TypeError (review of #417);
    # the shape is kontrola_manifestu's to report.
    for s in sluzby if isinstance(sluzby, list) else []:
        if not isinstance(s, dict) or str(s.get("ucel_en") or "").strip():
            continue
        if _sluzba_vlastni(s):
            chybi.append(f"data-manifest.json: služba {s.get('nazev') or '?'} má vlastní účel, ale ne "
                         "\"ucel_en\" — anglické zásady a zpracovatelská smlouva ji popíšou česky nebo slovy "
                         "šablony, které s jejím účelem nesouhlasí; doplň \"ucel_en\" (týž účel anglicky).")
    for p in _uloziste(manifest):
        en = p.get("en") if isinstance(p.get("en"), dict) else {}
        if not (str(en.get("ucel") or "").strip() and str(en.get("trvani") or "").strip()):
            chybi.append(f"data-manifest.json: položka prohlížeče {p.get('nazev')} (uloziste_v_prohlizeci) "
                         "nemá anglický popis — doplň \"en\": {\"ucel\", \"trvani\"} anglicky.")
    # A draft with its own Czech purpose: the template's English would not
    # say what the product's Czech says.
    for x, p, _ in _koncepty_radky(manifest):
        en = p.get("en") if isinstance(p.get("en"), dict) else {}
        if str(p.get("ucel") or "").strip() and not str(en.get("ucel") or "").strip():
            chybi.append(f"data-manifest.json: koncept {x} (uloziste_v_prohlizeci {p.get('nazev')}) má vlastní "
                         "účel, ale ne \"en\": {\"ucel\"} — doplň ho anglicky.")
    return chybi


def _normalni(text) -> str:
    return " ".join(str(text or "").split())


def en_zastarale(stary: dict, novy: dict) -> list[str]:
    """The English that stayed behind: against `stary` (the manifest on
    main), a processor whose ucel changed while its ucel_en did not, a
    browser item whose ucel or trvani changed while its en did not.
    en_chybi sees only a missing translation — a stale one printed the old
    purpose in English next to the new one in Czech (the review of
    9. 12. 2026). For stavitel's gate, which knows main."""
    def podle(manifest: dict, klic: str) -> dict:
        polozky = manifest.get(klic) if isinstance(manifest.get(klic), list) else []
        return {p.get("nazev"): p for p in polozky if isinstance(p, dict) and isinstance(p.get("nazev"), str)}

    zastarale = []
    drive = podle(stary, "sluzby_treti_strany")
    for nazev, s in podle(novy, "sluzby_treti_strany").items():
        d = drive.get(nazev)
        if (d and _normalni(s.get("ucel_en")) and _normalni(d.get("ucel")) != _normalni(s.get("ucel"))
                and _normalni(d.get("ucel_en")) == _normalni(s.get("ucel_en"))):
            zastarale.append(f"data-manifest.json: služba {nazev} má nový \"ucel\", ale starý \"ucel_en\" — "
                             "přelož do \"ucel_en\" nový účel (anglické zásady a smlouva by tvrdily starý).")
    drive = podle(stary, "uloziste_v_prohlizeci")
    for nazev, p in podle(novy, "uloziste_v_prohlizeci").items():
        d = drive.get(nazev)
        en = p.get("en") if isinstance(p.get("en"), dict) else {}
        en_d = d.get("en") if d and isinstance(d.get("en"), dict) else {}
        if d and en and ((_normalni(d.get("ucel")) != _normalni(p.get("ucel"))
                          and _normalni(en_d.get("ucel")) == _normalni(en.get("ucel")))
                         or (_normalni(d.get("trvani")) != _normalni(p.get("trvani"))
                             and _normalni(en_d.get("trvani")) == _normalni(en.get("trvani")))):
            zastarale.append(f"data-manifest.json: položka prohlížeče {nazev} má nový český popis, ale starý "
                             "\"en\" — přelož ho znovu.")
    return zastarale


_EN_COOKIES = {
    "__Host-relace": ("keeping you signed in (technical, HttpOnly)",
                      "30 days from the last use, at most 90 days"),
    "aplikace": ("remembering that the page runs inside the Google Play app, so that it never offers "
                 "another way of paying there (technical)", "1 year"),
}


def _ukladame_en(manifest: dict) -> list[dict]:
    """English rows in the same order as _ukladame (so the two policies
    describe the same table)."""
    rows = []
    # The same filter as _ukladame: zip pairs each declared entity with its
    # Czech row, so a processor entity left in here would shift every row.
    vlastni_entity = [u for u in manifest.get("ukladame") or [] if not _role_zpracovatel(u)]
    for u, cz in zip(vlastni_entity, _ukladame(manifest)):
        entita = u.get("entita", "")
        vlastni = u.get("en") if isinstance(u.get("en"), dict) else {}
        if entita == "upominky":
            ucel = _EN_UPOMINKY_ZAKLAD
            if _ODCHODY_ZNACKA in (u.get("ucel") or ""):
                ucel += "; " + _EN_UPOMINKY_ODCHOD
            if _PRAVNI_ZNACKA in (u.get("ucel") or ""):
                ucel += "; " + _EN_UPOMINKY_PRAVNI
            if _RECENZE_ZNACKA in (u.get("ucel") or ""):
                ucel += "; " + _EN_UPOMINKY_RECENZE
            sablona = (ucel, "link to the account, kind of notice, time sent", "until the customer deletes the account")
        else:
            sablona = _EN_ENTITY.get(entita)
        if vlastni.get("ucel"):
            ucel, pole, retence = (vlastni.get("ucel"), vlastni.get("pole") or _en_text(cz["pole"]),
                                   vlastni.get("retence") or _en_cas(cz["retence"]))
        elif sablona:
            ucel, pole, retence = sablona
        else:
            ucel, pole, retence = _en_text(cz["ucel"]), _en_text(cz["pole"]), _en_cas(cz["retence"])
        rows.append({"ucel": ucel, "pole": pole,
                     "zaklad": vlastni.get("zaklad") or _EN_ZAKLAD.get(cz["zaklad"]) or _en_text(cz["zaklad"]),
                     "retence": retence, "retence_label": cz.get("retence_label")})
    for cz in _ukladame(manifest)[len(vlastni_entity):]:
        rows.append({"ucel": _EN_RADKY_SABLONY.get(cz["entita"], (_en_text(cz["ucel"]),))[0],
                     "pole": _EN_RADKY_SABLONY.get(cz["entita"], (None, _en_text(cz["pole"])))[1],
                     "zaklad": _EN_ZAKLAD.get(cz["zaklad"]) or _en_text(cz["zaklad"]),
                     "retence": _en_cas(cz["retence"]), "retence_label": cz.get("retence_label")})
    return rows


# The rows the template adds by itself (_ukladame after the declared ones).
_EN_RADKY_SABLONY = {
    "zdroj příchodu": ("finding out which of our promotion (an ad, a catalogue) brings customers",
                       "the source and campaign name from the link you arrived by (e.g. “sklik”, “spring-offer”), "
                       "with the account; aggregate visit counts by source not linked to anyone. Nothing is "
                       "stored in your browser."),
    "kroky registrace": ("finding out at which step newcomers do not finish creating an account, and making the "
                         "sign-up simpler accordingly",
                         "A one-off check of the e-mail address entered (whether an account already exists) solely "
                         "to place the request in anonymous statistics; we store only aggregate counts of views of "
                         "the landing page, sign-in links sent and opened, and accounts created, by day and by source "
                         "of the visit, not linked to a person. Nothing is stored in your browser."),
    "chyby aplikace": ("finding and fixing errors you run into in the app, even if you do not report them",
                       "aggregate counts of script errors by day, screen and place in our code — no error text, "
                       "not linked to a person or device. Nothing is stored in your browser."),
    "proč zákazníci nepokračují": ("finding out why customers do not continue after the trial or the "
                                   "subscription, and improving the product accordingly",
                                   "aggregate counts of reasons by day and channel — your answer to an optional "
                                   "question after the trial or a prepaid period ends, and the cancellation "
                                   "reason Google Play records — not linked to a person. With the account we "
                                   "only remember that you answered for that period (so it is not asked "
                                   "again), not what you answered."),
    "využitá zkušební doba": ("so that deleting the account and signing in again does not give a new free "
                              "trial",
                              "after the account is deleted, only a fingerprint of your e-mail address (not the "
                              "address itself) and the date the account was made. If you create an account "
                              "again, the trial continues where it ended."),
    "provozní a bezpečnostní logy": ("operational and security records (logs)",
                                     "IP address, time and type of the request, browser identification"),
    "podpora a komunikace": ("handling a question or a support request", "e-mail address and the "
                             "content of the communication"),
    "účetní a daňové doklady": ("accounting and tax documents", "billing details, amount, date"),
}
_ODCHODY_ZNACKA = "proč nepokračujete"
_RECENZE_ZNACKA = "hodnocení v Google Play"
_PRAVNI_ZNACKA = "změny podmínek"


def _retence_en_html(row: dict) -> str:
    if row.get("retence"):
        return _esc(row["retence"])
    return f'<span class="doplnit">({_esc(row.get("retence_label") or "doplnit")})</span>'


def _hlava_en(title: str, *, aplikace: bool = False) -> str:
    return _hlava(title, aplikace=aplikace).replace('<html lang="cs"', '<html lang="en"', 1)


def _identita_en(manifest: dict, *, plna: bool) -> str:
    parts = [f"<strong>{_esc(_provozovatel(manifest))}</strong>, company ID (IČO) {_s(manifest, 'ico', 'doplnit IČO')}"]
    parts.append(f"registered office {_s(manifest, 'sidlo', 'doplnit sídlo')}, Czech Republic")
    if plna:
        parts.append(f"registered in the Commercial Register {_zapis_en(manifest)}")
    parts.append(f"e-mail {_kontakt_html(manifest)}")
    return ", ".join(parts)


# The register line as the firm's setting holds it is Czech grammar
# ("Městským soudem v Praze pod spisovou značkou C 357544") — pasted into an
# English sentence it read "kept by Městským soudem…" (the lawyer's review,
# 23. 11. 2026). The register courts are few and fixed (the regional courts
# and Prague's municipal one), so they are mapped, not translated.
_SOUDY_EN = {
    "Městským soudem v Praze": "the Municipal Court in Prague",
    "Krajským soudem v Brně": "the Regional Court in Brno",
    "Krajským soudem v Ostravě": "the Regional Court in Ostrava",
    "Krajským soudem v Plzni": "the Regional Court in Plzeň",
    "Krajským soudem v Ústí nad Labem": "the Regional Court in Ústí nad Labem",
    "Krajským soudem v Hradci Králové": "the Regional Court in Hradec Králové",
    "Krajským soudem v Českých Budějovicích": "the Regional Court in České Budějovice",
}


def _zapis_en(manifest: dict) -> str:
    zapis = " ".join(str(manifest.get("zapis_or") or "").split())
    if not zapis:
        return "kept by " + _s(manifest, "zapis_or", "doplnit soud a spisovou značku")
    m = re.match(r"^(.+?) pod spisovou značkou (.+)$", zapis)
    if m and m.group(1) in _SOUDY_EN:
        return f"kept by {_SOUDY_EN[m.group(1)]}, file no. {_esc(m.group(2))}"
    return "kept by " + _esc(zapis) + _V_CESTINE


_MESICE_EN = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
              "October", "November", "December")


def _en_datum(datum: str) -> str:
    """"24. 11. 2026" → "24 November 2026" (the template's own date)."""
    m = re.match(r"^\s*(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})\s*$", datum)
    return f"{int(m.group(1))} {_MESICE_EN[int(m.group(2)) - 1]} {m.group(3)}" if m else datum


def _meta_en(manifest: dict, dokument: str, ceska: str) -> str:
    verze, den = _verze(manifest, dokument)
    drive = _predchozi(manifest, dokument)
    vydano = _vydano_hned(manifest, dokument)
    predtim = ""
    ucinnost = _en_datum(den)
    if vydano:  # in force from its publication (_vydano_hned), with or without its notice
        ucinnost = f"the publication of this version (issued {_en_datum(_datum_cs(vydano))})"
    if drive:
        # The English archive exists only when main spoke English then.
        en = archiv(_STRANKY_OZNAMENI[dokument][1], drive)
        odkaz, jazyk = ((en.name, "") if en.exists()
                        else (archiv(_STRANKY_OZNAMENI[dokument][0], drive).name, _V_CESTINE))
        if vydano:
            predtim = (f' · <a href="{odkaz}">the previous wording (version {drive})</a>{jazyk} applied until the '
                       f'publication of version {_hned_verze(manifest[_VYDANI][dokument])}')
        else:
            predtim = (f' · <a href="{odkaz}">the previous wording (version {drive})</a>{jazyk} applies until '
                       f'{_en_datum(_den_pred(manifest, dokument))}')
    return (f'  <p class="meta">Version {verze} · effective from {ucinnost}{predtim} · earlier versions on '
            f'request. This is a translation of the <a href="{ceska}">Czech version</a>, which prevails in case of '
            "doubt.</p>")


def _cena_dph_en(manifest: dict) -> str:
    text = (manifest.get("cena_dph") or "").strip()
    if not text:
        return _s(manifest, "cena_dph", 'doplnit: „včetně DPH“ / „bez DPH, poskytovatel není plátcem DPH“')
    nizko = text.lower()
    if _neplatce(manifest):
        # In "Prices … are {this} and are final" — a dash clause there read
        # "…not a VAT payer and are final" (23. 11. 2026).
        return "without VAT (the provider is not a VAT payer)"
    if "včetně dph" in nizko:
        return "including VAT"
    return _esc(text) + _V_CESTINE


def vykresli_privacy(manifest: dict) -> str | None:
    if not _anglicky():
        return None
    produkt = _produkt(manifest)
    rows = "\n".join(
        f"      <tr><td>{_esc(r['ucel'])}</td><td>{_esc(r['pole'])}</td>"
        f"<td>{_esc(r['zaklad'])}</td><td>{_retence_en_html(r)}</td></tr>"
        for r in _ukladame_en(manifest))
    sluzby = []
    for s in _zpracovatele(manifest):
        plny, ucel, kde = _sluzba_en(s)
        ucel = _s_postou(s, ucel, en=True)
        odkaz = f' (<a href="{_esc(s["dpa"])}">data processing agreement</a>)' if s.get("dpa") else ""
        sluzby.append(f"    <li><strong>{_esc(plny)}</strong> — {_esc(ucel)}{f' ({_esc(kde)})' if kde else ''}{odkaz}</li>")
    cookies = []
    for c in manifest.get("cookies") or []:
        ucel, trvani = _EN_COOKIES.get(c.get("nazev") or "", (_en_text(c.get("ucel") or ""), _en_cas(c.get("trvani") or "")))
        cookies.append(f"    <li><code>{_esc(c.get('nazev', ''))}</code> — {_esc(ucel)}; valid for {_esc(trvani)}.</li>")
    return f"""{_hlava_en(f"Privacy policy — {produkt}")}
  <h1>Privacy policy</h1>
{_meta_en(manifest, "zasady", "zasady.html")}{_tlacitko_uz_ted(manifest, en=True)}{_play_uz_ted(manifest, "zasady", en=True)}{_schranka_uz_ted(manifest, en=True)}{_kroky_uz_ted(manifest, en=True)}

  <p>The service <strong>{_esc(produkt)}</strong> is operated by, and your data is controlled by,
  {_identita_en(manifest, plna=False)}.{" We are not VAT payers." if _neplatce(manifest) else ""} Contact us at that e-mail with any question about your data.</p>
  <p>We have not appointed a data protection officer — none of the conditions of Article 37 GDPR that
  would require it applies to us. Questions about data are handled at the contact e-mail above.</p>

  <h2>Our role</h2>
  <p>For the data described in this policy we are the <strong>controller</strong> — we decide why and
  how it is processed.</p>
{_role_odstavec_en(manifest)}

  <h2>What we store and why</h2>
  <p>The legal basis is the performance of a contract (providing the service you asked for, Article 6(1)(b)
  GDPR) and, for operational and security records, our legitimate interest (Article 6(1)(f) GDPR) in the
  service working, not being misused, and the cause of a fault or an attack being traceable.</p>
  <table>
    <thead>
      <tr><th>Purpose</th><th>Data</th><th>Legal basis</th><th>How long</th></tr>
    </thead>
    <tbody>
{rows}
    </tbody>
  </table>
  <p>Giving an e-mail address is a contractual requirement — without it no account can be created and the
  service cannot be provided. Other data arises from using the service. There is no automated
  decision-making or profiling with legal effects for you.</p>

  <h2>Where the data is and who processes it</h2>
  <p>The data runs on the infrastructure of the processors below; the primary database instance is located
  in the European Union. We do not sell data or pass it on for advertising. Further recipients are
  {_dalsi_prijemci(manifest, en=True)}to the extent necessary, public authorities
  where the law requires it.</p>
  <ul>
{chr(10).join(sluzby)}
  </ul>{_play_prijemce_en(manifest)}

{_PODPORA_AI_EN}
{_POMOCNIK_AI_EN if _ai(manifest) else ""}{_FOTO_ZASADY_EN if _foto(manifest) else ""}  <h2>Transfers outside the European Union</h2>
  <p>{_sidlo_en(manifest)} Although the primary database instance
  is in the EU, the data may be accessed from the United States during operation (in particular for support,
  protecting the service and delivering e-mail). Such a transfer is covered by the European Commission's
  <strong>standard contractual clauses</strong> under Article 46(2)(c) GDPR, which form part of the
  processing agreements linked above, or by the Commission's adequacy decision (EU–US Data Privacy
  Framework) where the processor is certified under it. We will provide a copy of the safeguards on request
  at the contact e-mail.</p>

  <h2>Cookies</h2>
  <p>We use only technical cookies necessary for the service — no tracking or advertising cookies. The law
  does not require consent for such cookies (Section 89(3) of Czech Act No. 127/2005 Coll.,
  on Electronic Communications):</p>
  <ul>
{chr(10).join(cookies)}
  </ul>
  <p>When you switch the language or the currency in the app yourself, your browser remembers that choice
  (browser storage, item <code>sg-volba</code>) so you need not repeat it. Nothing else is in it and it is
  never sent anywhere; you remove it by clearing the site's data in your browser. The default currency
  follows the country you connect from — our hosting provider knows it from the connection and we do not
  store it anywhere.</p>
{_odstavec_uloziste_en(manifest)}
  <h2>Your rights</h2>
  <ul>
    <li><strong>Access to your data and a copy of it</strong>: download it in the app at any time
    (Account → Download my data).</li>
    <li><strong>Deleting the account and all data</strong>: in the app (Account → Delete account); the
    steps, also without the app, are on the page <a href="smazani-uctu.html">Deleting your account</a>.
    Data is deleted from the live database immediately and from secured backups within 30 days, when the
    backups are overwritten. {_HLASENI_GITHUB_EN}
    {_zustava(manifest, en=True)} {_kopie_posty(manifest, en=True)}</li>
    <li>You also have the right to <strong>rectification</strong>, <strong>restriction of
    processing</strong> and <strong>data portability</strong> — write to the contact e-mail above.</li>
    <li><strong>Right to object</strong> (Article 21 GDPR): you may object at any time, at the contact
    e-mail, to any processing based on our legitimate interest (in particular
    {_namitka_vycet(manifest, en=True)}). We then stop unless we demonstrate compelling legitimate grounds
    to continue.</li>
    <li>You may lodge a <strong>complaint</strong> with the Czech Office for Personal Data Protection
    (Úřad pro ochranu osobních údajů), Pplk. Sochora 27, 170 00 Prague 7
    (<a href="https://uoou.gov.cz">uoou.gov.cz</a>), or with the supervisory authority of your country.</li>
  </ul>
  <p>We answer a request within one month at the latest; in complex cases this may be extended by two
  further months, and we will tell you so.</p>

  <h2>Security incidents</h2>
  <p>If a personal data breach occurred, we would notify the Office for Personal Data Protection within
  72 hours of finding out, where it is likely to result in a risk to you. Where it is likely to result in a
  high risk to you, we would also inform you without undue delay. We have a written procedure for this.</p>

  <h2>Changes to this policy</h2>
  <p>We may update this policy; we announce a substantial change in the app or by e-mail at least 30 days
  in advance. Earlier versions are available on request.</p>

  <h2>Related documents</h2>
  <p><a href="terms.html">Terms of service</a> · <a href="zasady.html">Zásady zpracování údajů (Czech)</a>
  · <a href="data-processing-agreement.html">Data processing agreement</a></p>

  <p><a href="index.html">Back to the app</a></p>
</body>
</html>
"""


def _play_predplatne_en(manifest: dict) -> str:
    if not _play(manifest):
        return ""
    neplatce = (" The statement that the provider\n  is not a VAT payer concerns the prices and invoices of a "
                "subscription ordered on the web, not the price\n  and the receipt in Google Play."
                if _neplatce(manifest) else "")
    return f"""  <p><strong>Subscription in the app from Google Play.</strong> This provision applies only to a
  subscription bought through Google Play; it does not concern a subscription ordered on the web and paid by
  invoice. In the app installed from Google Play the
  subscription is bought only through Google Play: the payment goes through the Google Play payment
  system; the price in the customer's currency and with the taxes of their country, the length of the
  period and the automatic renewal are shown in the offer before buying. The subscription
  <strong>renews automatically</strong> for another period until the customer cancels it; it can be
  cancelled at any time in Google Play (Payments &amp; subscriptions → Subscriptions), at the latest before
  the paid period ends, and the paid period runs to its end. The paid period applies equally in the app and on the web. A price change of a Google Play
  subscription follows the Google Play rules, which tell the customer in advance. <strong>Deleting the
  account does not cancel the Google Play subscription</strong> — Google keeps charging for it until the
  customer cancels it in Google Play. While the subscription renews, the app warns of this before the
  deletion and deletes the account once the customer confirms.</p>
  <p><strong>Who the contract for a Google Play subscription is with.</strong> From <strong>1 March
  2027</strong> the customer always concludes it directly with the provider ({_esc(_provozovatel(manifest))}),
  even though they order and pay for the subscription through Google Play. Google, as the
  operator of Google Play, provides only the technical distribution of the app, the intermediation and
  processing of payments and the technical administration of the subscription under its own terms; it is
  neither a party to this contract nor the provider of the service. For a subscription bought on or before
  28 February 2027, the same applies from its first renewal after that day. Until 28 February 2027 the
  subscription in the app from Google Play is sold to customers in the European Economic Area and the United
  Kingdom by Google Commerce Limited under the Google Play terms; the provider's obligations under
  these terms apply during that time as well.</p>
  <p><strong>Price, taxes and receipt in Google Play.</strong> Prices of a subscription bought through Google
  Play are stated as final, including any applicable taxes. Google processes the payment, collects and remits
  any VAT and issues the payment or tax receipt for the purchase in the app, in accordance with the Google Play
  terms. The provider issues no invoice of its own for such a purchase, not even to a business.{neplatce}</p>
"""


def _play_vady_en(manifest: dict) -> str:
    if not _play(manifest):
        return ""
    return """
  <p><strong>The service bought through Google Play.</strong> The provider is responsible for the service
  working, for its updates and for handling defects and complaints also where the subscription was bought
  through Google Play; from 1 March 2027 (for a subscription bought by 28 February 2027, from its first
  renewal after that date) only the provider, not Google. The customer reports such a defect
  directly to the provider.</p>"""


def _play_odstoupeni_en(manifest: dict) -> str:
    if not _play(manifest):
        return ""
    return """  <p><strong>Subscription bought through Google Play:</strong> a purchase through Google Play does not ask
  for the express request to start the service within the withdrawal period (Section 1824a(3) of the Civil
  Code), so the right of withdrawal applies in full. Withdraw directly with us: use the button in
  the app or write to us at the contact address. We refund <strong>the whole amount paid</strong>, keeping no
  proportionate part, through Google Play; where that is not technically possible, we refund it to you
  ourselves. It helps if you include the
  order number from Google Play's receipt (it starts with “GPA.”) — we find the purchase by it.</p>
"""


def vykresli_terms(manifest: dict) -> str | None:
    if not _anglicky():
        return None
    produkt = _produkt(manifest)
    zkusebni = manifest.get("zkusebni_dni") or 30
    return f"""{_hlava_en(f"Terms of service — {produkt}", aplikace=_play(manifest))}
  <h1>Terms of service of {_esc(produkt)}</h1>
{_meta_en(manifest, "podminky", "podminky.html")}{_play_uz_ted(manifest, "podminky", en=True)}

  <p>Provider: {_identita_en(manifest, plna=True)}.{" We are not VAT payers." if _neplatce(manifest) else ""}</p>

  <h2>1. What the service is and who it is for</h2>
  <p><strong>{_esc(produkt)}</strong> is a web application provided remotely (software as a service). {_pouziti_en(manifest)}</p>
  <p>An ordinary up-to-date browser (Chrome, Firefox, Safari, Edge) with JavaScript and cookies enabled and
  an internet connection are all that is needed. {_aplikace_potreba_en(manifest)}The customer bears the cost of the connection at their
  operator's rates — the provider charges nothing for the use of means of distance communication.</p>
  <p>The service may be used by businesses and consumers, except for the German and Polish language
  versions, which are intended for businesses only. A <strong>consumer</strong> is a person who
  concludes the contract outside their business. Provisions marked “for consumers” apply only to them.</p>

  <h2>2. Conclusion of the contract and the account</h2>
  <p>The contract is concluded by creating an account (signing in with a one-time e-mailed link) and lasts
  until the customer deletes the account or either party ends it under article 9. It is concluded for an
  indefinite period; the contract is in Czech and this English text is its translation; the provider
  archives it electronically.</p>
  <p>The sign-in link delivered by e-mail is the key to the account. The customer therefore takes care that
  no unauthorised person has access to their mailbox and tells us without delay of any suspected misuse. They
  are not liable for consequences they did not cause and could not reasonably prevent.</p>

  <h2>3. Free trial, price and subscription</h2>
  <p>After the account is created the service is free for <strong>{_esc(zkusebni)} days</strong>. Nothing
  is charged automatically when the trial ends — further use requires the customer to actively order or buy
  a subscription.</p>
  <p>The current price list is shown in the app before ordering. Prices ordered on the web are
  {_cena_dph_en(manifest)} and are final — no further fees are charged.</p>
  <p{_objednavka(manifest)}><strong>Subscription ordered on the web.</strong> The order button is labelled with words meaning
  “order with an obligation to pay” and before pressing it the customer sees the scope, length and total
  price of the subscription. The subscription is paid on the basis of an invoice issued by the provider,
  due as stated on the invoice, and covers the period ordered. <strong>It does not renew by
  itself</strong> — the customer orders the next period again. If they order it before the paid period (or the
  free trial) ends, the service keeps running until the invoice is due; paying extends the subscription. The
  paid period is shown in the app with the account.</p>
{_play_predplatne_en(manifest)}  <p>A price change does not affect a period already paid; the new price applies to periods ordered or
  renewed after it takes effect. We announce a price increase in the app or by e-mail at least 30 days in
  advance, and a customer who disagrees may end the contract before it takes effect without any penalty.</p>
  <p>If the subscription is not paid, the account switches to a limited mode when the paid period ends: the
  customer can sign in, see their data, download it and delete the account, but cannot add new records. Data
  is not deleted in limited mode.</p>

  <h2>4. Withdrawal within 14 days (for consumers)</h2>
  <div class="spotrebitel">
  <p>A consumer may withdraw from the contract <strong>within 14 days of its conclusion</strong>, without
  giving a reason and without any penalty (Section 1829 of the Czech Civil Code).</p>
  <p>Withdrawal can be made by any unequivocal statement — by e-mail to the contact address above, or using
  the model withdrawal form below. We confirm receipt of the withdrawal in text form without undue delay.</p>
{_TLACITKO_ODSTOUPENI_EN}  <p>If a consumer withdraws, we refund all payments received within 14 days, by the same means of payment
  unless agreed otherwise; we keep only the proportionate part of the price under the next paragraph if the
  service began at their request within the period.</p>
  <p><strong>Starting the service within the period and when the right of withdrawal ends:</strong> we
  start providing the paid service before the 14-day period ends only at the consumer's express request
  (Section 1824a(3) of the Civil Code). We ask for this request and the information with a separate tick
  box when the subscription is ordered and confirm them to the consumer in text form. Without the tick we
  start providing the paid service only after the 14-day period. A consumer who withdraws after the service
  began at their request pays the proportionate part of the agreed price for the service provided until
  the withdrawal (Section 1834 of the Civil Code). The right of withdrawal ends only once the service has
  been provided in full, and only if it began with the consumer's prior express consent and the consumer
  was informed in advance that the right ends once the service is provided (Section 1837(a) of the Civil
  Code).</p>
  <p>The free trial is not a contract for payment and the consumer has no payment obligation from it; the
  account can be deleted at any time.</p>
{_play_odstoupeni_en(manifest)}  <p><strong>Model withdrawal form</strong> (complete and return it only if you wish to withdraw):<br>
  To: {_esc(_provozovatel(manifest))}, {_s(manifest, 'sidlo', 'doplnit sídlo')}, e-mail {_kontakt_html(manifest)}<br>
  I hereby give notice that I withdraw from my contract for the provision of the digital service
  {_esc(produkt)}. Ordered on / received on: … · Name of consumer: … · Address of consumer: … ·
  E-mail of the account: … · Date: …</p>
  </div>

  <h2>5. Availability, support and defects</h2>
  <p>The provider runs the service with professional care and throughout the contract ensures that it is fit
  for its usual purpose, has the usual characteristics and matches the description in these terms. It
  provides the updates needed to keep the service working and secure.</p>
  <p>Planned downtime is announced in advance where possible. Support is by e-mail at the address above, on
  working days.</p>
  <div class="spotrebitel">
  <p><strong>For consumers:</strong> if the digital service has a defect, the consumer has the rights under
  Section 2389a et seq. of the Civil Code — in particular to have the defect remedied within a reasonable
  time, to a reasonable price reduction and, for a material defect, to withdraw from the contract. These
  rights cannot be limited or excluded in advance and nothing in these terms about availability or limitation
  of liability affects them. It is enough to report the defect by e-mail.</p>
  </div>{_play_vady_en(manifest)}
  <p>For business customers the provider does not guarantee uninterrupted availability unless agreed
  otherwise.</p>

  <h2>6. Customer data, export and portability</h2>
  <p>Data the customer puts into the service is theirs. The provider processes it only to run the service,
  under the <a href="privacy.html">privacy policy</a> and, where the customer is the controller of other
  people's personal data, under the <a href="data-processing-agreement.html">data processing
  agreement</a>, which forms part of these terms.</p>
  <p>The customer can download a complete export of their data in a structured, commonly used,
  machine-readable format (JSON) in the app at any time and free of charge, and delete the account with its
  data. The export covers all records the customer entered and their account details; it does not include
  the provider's internal technical data (such as operational logs) or data protected as the provider's
  trade secret.</p>
  <p><strong>Switching to another provider.</strong> If the customer decides to move to another service,
  the provider gives reasonable assistance: the export described above, and the data stays available for
  download for <strong>at least 30 days</strong> after notice is given (transition period). The provider
  charges nothing for the export and the assistance. After the transition period and the completed switch
  the provider deletes the data. These rules follow Regulation (EU) 2023/2854 (Data Act) on switching
  between data processing services.</p>

  <h2>7. Customer's obligations</h2>
  <p>The customer uses the service lawfully, does not put into it content they have no right to, and does
  not try to circumvent its security or load it beyond normal use. The customer is responsible for the
  content they put into the service; where it includes other people's personal data, they are responsible
  for having a legal basis for it.</p>

  <h2>8. Liability</h2>
  <p>The provider is liable for damage caused by breaching these terms. It is not liable for damage caused
  by the customer's incorrect use of the service or for circumstances excluding liability under Section
  2913(2) of the Civil Code.</p>
  <p><strong>For business customers</strong> compensation is limited to the amount the customer paid for
  the service in the last 12 months and lost profit is not compensated. The limit does not apply to damage
  caused intentionally or by gross negligence.</p>
  <div class="spotrebitel">
  <p><strong>For consumers</strong> the limitation in the previous paragraph <strong>does not
  apply</strong>. A consumer is compensated in full under the law; the consumer's rights for defective
  performance and to compensation are not limited in any way (Section 1814 of the Civil Code).</p>
  </div>
{_POMOCNIK_AI_PODMINKY_EN if _ai(manifest) else ""}{_FOTO_PODMINKY_EN if _foto(manifest) else ""}
  <h2>9. Ending the contract</h2>
  <p>{_ukonceni_en(manifest)}
  Deletion is irreversible: before it completes, the app offers to download the data and asks for
  confirmation. After deletion the data is removed from the live database immediately and from secured
  backups within 30 days, when the backups are overwritten.</p>
  <p>The provider may terminate the contract with 30 days' notice given by e-mail; the notice period never
  exceeds 2 months and is followed by the transition period under article 6. Prepaid subscription for the
  unused period is then refunded pro rata.</p>
  <p>The provider may end the contract with immediate effect only for a material breach of these terms by
  the customer, in particular putting unlawful content into the service, attacking its security, misusing it
  to send unsolicited messages or loading it beyond normal use. Unless the nature of the breach rules it out,
  the provider first asks the customer to remedy it within a reasonable time. Even on immediate termination
  the customer can download their data for 30 days.</p>
  <p>If the provider discontinues the service as a whole, it announces this at least 60 days in advance,
  allows the data to be downloaded and refunds the pro-rata part of the subscription.</p>

  <h2>10. Changes to the terms</h2>
  <p>As this service is provided in the ordinary course of business to a larger number of customers, the
  provider reserves the right under Section 1752 of the Civil Code to change these terms to a reasonable
  extent — in particular when the law, the scope of the service or the technical conditions of operation
  change.</p>
  <p>The provider announces a change in the app and by e-mail at least 30 days before it takes effect,
  together with what changes and the right to reject it. A customer who disagrees may end the contract before
  the change takes effect without penalty; the provider refunds the pro-rata part of the prepaid
  subscription. A change that would worsen the customer's position and that the customer rejects does not
  apply to them until the end of the paid period.</p>

  <h2>11. Out-of-court dispute resolution and supervision (for consumers)</h2>
  <div class="spotrebitel">
  <p>A consumer has the right to out-of-court resolution of a consumer dispute. The competent body is the
  <strong>Czech Trade Inspection Authority</strong> (Česká obchodní inspekce), Central Inspectorate — ADR
  Department, Gorazdova 1969/24, 120 00 Prague 2, <a href="https://adr.coi.gov.cz">adr.coi.gov.cz</a>,
  e-mail adr@coi.gov.cz (Sections 14 and 20d et seq. of Act No. 634/1992 Coll., on Consumer Protection).</p>
  <p>The proposal can be filed within 1 year of the day the consumer first raised the claim with the
  provider. The procedure is free of charge for the consumer.</p>
  <p>Compliance with consumer protection law is supervised by the Czech Trade Inspection Authority
  (<a href="https://coi.gov.cz">coi.gov.cz</a>), data protection by the Office for Personal Data Protection
  (<a href="https://uoou.gov.cz">uoou.gov.cz</a>).</p>
  </div>

  <h2>12. Final provisions</h2>
  <p>The contract is governed by Czech law. If the customer is a business, disputes belong to the courts of
  the provider's registered office. If the customer is a consumer, jurisdiction follows the general rules and
  the consumer may be sued only in the courts of their residence; the choice of law does not deprive the
  consumer of the protection given by the mandatory rules of the country of their habitual residence.</p>
  <p>If any provision of these terms is invalid or unenforceable, the other provisions remain in force.</p>

  <p><a href="index.html">Back to the app</a> ·
  <a href="privacy.html">Privacy policy</a> ·
  <a href="podminky.html">Obchodní podmínky (Czech)</a> ·
  <a href="smazani-uctu.html">Deleting your account</a></p>
</body>
</html>
"""


def _radky_sluzby_en(manifest: dict) -> str:
    """The DPA's further processors (its only caller): _NE_V_DPA left out."""
    rows = []
    for s in _zpracovatele(manifest):
        plny, ucel, kde = _sluzba_en(s)
        odkaz = f' (<a href="{_esc(s["dpa"])}">data processing agreement</a>)' if s.get("dpa") else ""
        ai_txt = "; also the AI assistant's gateway" if s.get("nazev") == "Cloudflare" and _ai(manifest) else ""
        rows.append(f"    <li><strong>{_esc(plny)}</strong> — {_esc(ucel)}{ai_txt}{f' ({_esc(kde)})' if kde else ''}{odkaz}</li>")
    return "\n".join(rows)


def _obsah_zakaznika_en(manifest: dict) -> str:
    if manifest.get("obsah_zakaznika_popis_en"):
        return manifest["obsah_zakaznika_popis_en"]
    if manifest.get("obsah_zakaznika_popis"):
        return _en_text(manifest["obsah_zakaznika_popis"])
    return ("identification and contact details (name, address, phone, e-mail), details of a job or order "
            "(description, dates, price, place of performance), billing details and the content of notes and "
            "free-text fields the controller fills in")


def _subjekty_obsahu_en(manifest: dict) -> str:
    if manifest.get("subjekty_obsahu_en"):
        return manifest["subjekty_obsahu_en"]
    if manifest.get("subjekty_obsahu"):
        return _en_text(manifest["subjekty_obsahu"])
    return ("people whose data the controller puts into the service — typically its customers and contact "
            "persons of its business partners, possibly its staff")


DPA_EN = WEB / "data-processing-agreement.html"


def vykresli_dpa_en(manifest: dict) -> str | None:
    """The DPA in English for a product that speaks English: a business
    customer abroad accepts it with the terms, and the lawyer's review
    (23. 11. 2026) found the English pages pointing to a Czech-only
    agreement. A translation of vykresli_dpa clause by clause — change both
    together; the Czech one prevails."""
    if not _anglicky():
        return None
    produkt = _produkt(manifest)
    return f"""{_hlava_en(f"Data processing agreement — {produkt}")}
  <h1>Data processing agreement</h1>
{_meta_en(manifest, "dpa", "zpracovatelska-smlouva.html")}

  <p>Concluded under Article 28 of Regulation (EU) 2016/679 (GDPR) between the <strong>customer</strong> of
  the service {_esc(produkt)} as the <strong>controller</strong> and {_identita_en(manifest, plna=False)}
  as the <strong>processor</strong>. It forms part of the <a href="terms.html">terms of service</a>.</p>

  <h2>1. Subject matter, nature, purpose and duration of the processing</h2>
  <p><strong>Subject matter and nature:</strong> the processor stores and makes available for the controller
  the personal data the controller puts into the service. The processing is automated and includes storage
  in a database, display in the app, backups, export and erasure.</p>
  <p><strong>Purpose:</strong> solely running the service for the controller. The processor does not use the
  data for its own purposes, does not sell it and does not pass it on for advertising.</p>
  <p><strong>Duration:</strong> the processing lasts as long as the contract for the service and ends with
  erasure or return of the data under article 10.</p>
  <p>This agreement covers the <strong>content the controller puts into the service</strong>. It does not
  cover data about the controller's account (e-mail address, sign-in tokens, sessions, subscription records,
  operational logs) — for those the processor is an independent controller and their processing is described
  in the <a href="privacy.html">privacy policy</a>.</p>

  <h2>2. Categories of data subjects and of personal data</h2>
  <p><strong>Data subjects:</strong> {_esc(_subjekty_obsahu_en(manifest))}.</p>
  <p><strong>Categories of personal data:</strong> {_esc(_obsah_zakaznika_en(manifest))}.</p>
  <p>The exact scope is determined by the controller through the data it puts into the service. The
  controller is responsible for having a legal basis for processing it and for having properly informed the
  data subjects.</p>
  <p>The service is <strong>not intended</strong> for special categories of data under Article 9 GDPR (data
  concerning health, biometric data and the like) or for data relating to criminal convictions under
  Article 10 GDPR. If the controller puts them in nevertheless, it does so at its own responsibility and
  must tell the processor in advance so that the adequacy of security can be assessed.</p>{_DPA_AI_EN if _ai(manifest) else ""}{_FOTO_DPA_EN if _foto(manifest) else ""}

  <h2>3. The controller's instructions</h2>
  <p>The processor processes the data only on documented instructions from the controller; using the service
  under the terms of service and this agreement is such an instruction. The controller sends further
  instructions to the contact e-mail; for an instruction beyond the ordinary running of the service, the
  parties may agree on covering the necessary costs.</p>
  <p>If the processor considers an instruction to infringe the GDPR or other data protection law, it tells the
  controller without delay and need not carry it out until it is clarified.</p>
  <p>The data is processed in the European Union. The processor transfers it outside the EU only on the
  controller's instruction or on the basis of EU or Member State law; in that case it informs the controller
  in advance unless that law prohibits it on important grounds of public interest. Transfers related to
  engaging further processors are governed by article 6.</p>

  <h2>4. Confidentiality</h2>
  <p>Only persons who have committed themselves to confidentiality by contract or are under a statutory
  obligation of confidentiality have access to the data. The obligation continues after their involvement
  in the processing and after this agreement ends.</p>

  <h2>5. Security</h2>
  <p>Taking into account the state of the art, the nature of the processing and the risks, the processor
  applies in particular these technical and organisational measures (Article 32 GDPR):</p>
  <ul>
    <li>encrypted transfer (HTTPS) and encryption of data at rest by the infrastructure provider;</li>
    <li>sign-in without passwords by one-time links — only digests of the tokens are stored in the
    database;</li>
    <li>a separate database for each product with the primary instance in the EU and a separate test database
    (no production data is copied into the test database);</li>
    <li>restricted and recorded access to the production environment, only for the persons who need it;</li>
    <li>regular backups, overwritten within 30 days at the latest;</li>
    <li>account deletion by the controller directly in the app, which deletes all its data;</li>
    <li>a written procedure for security incidents and regular checks that the measures work.</li>
  </ul>
  <p>The processor may change the measures but must not lower the level of security achieved.</p>

  <h2>6. Further processors</h2>
  <p>The controller gives general authorisation to engage further processors. Currently engaged are:</p>
  <ul>
{_radky_sluzby_en(manifest)}
  </ul>
  <p>The processor imposes on each further processor by contract the same data protection obligations as it
  has under this agreement, in particular sufficient technical and organisational security. If a further
  processor fails to fulfil its obligations, <strong>the processor remains fully liable to the controller
  for its performance</strong> (Article 28(4) GDPR).</p>
  <p>The processor announces an intended change or addition of further processors in the app or by e-mail at
  least 30 days in advance. The controller may object within that period; if no agreement is reached, it may
  end the contract for the service as of the day the change takes effect, without penalty and with a pro-rata
  refund of the subscription.</p>
  <p>Transfers outside the EU within the further processors listed are covered by the European Commission's
  standard contractual clauses under Article 46(2)(c) GDPR, which form part of the linked processing
  agreements, or by an adequacy decision. The processor provides a copy of the safeguards on request.</p>

  <h2>7. Assistance</h2>
  <p>The processor assists the controller:</p>
  <ul>
    <li><strong>with data subjects' requests</strong> (Article 28(3)(e) GDPR) — a copy, rectification and
    erasure of data are available to the controller directly in the app; for other requests the processor
    assists by e-mail without undue delay, within 5 working days at the latest. If a data subject turns to the
    processor directly, the processor does not handle the request and forwards it to the controller without
    undue delay;</li>
    <li><strong>with the obligations under Articles 32 to 36 GDPR</strong> — security, breach notification,
    impact assessment and prior consultation, taking into account the nature of the processing and the
    information available to it.</li>
  </ul>

  <h2>8. Demonstrating compliance and audits</h2>
  <p>The processor makes available to the controller all information necessary to demonstrate compliance with
  Article 28 GDPR and <strong>allows for audits</strong>, including inspections, by the controller or an
  auditor mandated by it, and contributes to them (Article 28(3)(h) GDPR).</p>
  <p>Practical conditions: an audit is announced at least 14 days in advance, takes place in working hours,
  must not disrupt the operation unreasonably and the auditor is bound by confidentiality. At most one audit
  a year is free of charge; this does not apply to an audit after a security incident or on the instruction of
  a supervisory authority. These conditions do not limit the controller's right to an audit, they only
  govern how it is carried out.</p>

  <h2>9. Personal data breach</h2>
  <p>If the processor becomes aware of a personal data breach concerning the controller's data, it notifies
  the controller without undue delay, <strong>within 24 hours of becoming aware of it at the latest</strong>,
  so that the controller can meet its 72-hour deadline under Article 33 GDPR. The notification describes the
  nature of the breach, the categories and approximate number of data subjects and records concerned, the
  likely consequences and the measures taken or proposed. Where not all information is available at once,
  the processor provides it in phases without further undue delay.</p>
  <p>The processor does not notify breaches concerning the controller's data to the supervisory authority or
  to data subjects — that is the controller's obligation, unless the controller expressly asks the processor
  to do so.</p>

  <h2>10. Termination, erasure and return of data</h2>
  <p>When the provision of the service ends, the processor, at the <strong>controller's choice</strong>,
  either deletes the personal data or returns it, and deletes existing copies (Article 28(3)(g) GDPR). The
  controller states its choice by the end of the transition period under article 6 of the terms of service at
  the latest; if it does not, the processor deletes the data after that period.</p>
  <p>Return means an export in a structured, commonly used and machine-readable format, available to the
  controller directly in the app. By deleting the account in the app the controller chooses erasure.</p>
  <p>Data is deleted from the live database immediately and from backups within 30 days, when they are
  overwritten. Data is kept longer only where EU or Member State law requires it; the processor informs the
  controller of such a case.</p>

  <h2>11. Liability and final provisions</h2>
  <p>The parties' liability is governed by Article 82 GDPR and the terms of service; a limitation of
  compensation agreed in the terms of service does not apply to obligations under this agreement breached
  intentionally or by gross negligence.</p>
  <p>This agreement is governed by Czech law. If any of its provisions conflicts with the GDPR, the GDPR
  applies and the other provisions remain in force.</p>

  <p><a href="index.html">Back to the app</a> ·
  <a href="terms.html">Terms of service</a> ·
  <a href="privacy.html">Privacy policy</a> ·
  <a href="zpracovatelska-smlouva.html">Zpracovatelská smlouva (Czech)</a></p>
</body>
</html>
"""


_POZNAMKA_ARCHIVU_CS = ('  <p class="meta"><strong>Předchozí znění.</strong> Platí do {do}; od {od} platí '
                        '<a href="{nove}">nové znění</a>.</p>')
_POZNAMKA_ARCHIVU_EN = ('  <p class="meta"><strong>Previous wording.</strong> It applies until {do}; from {od} '
                        '<a href="{nove}">the new wording</a> applies.</p>')
# A change in force from its publication (_vydano_hned): no day, the version.
_POZNAMKA_HNED_CS = ('  <p class="meta"><strong>Předchozí znění.</strong> Platilo do zveřejnění verze {verze}; '
                     'od něj platí <a href="{nove}">nové znění</a>.</p>')
_POZNAMKA_HNED_EN = ('  <p class="meta"><strong>Previous wording.</strong> It applied until the publication of '
                     'version {verze}; since then <a href="{nove}">the new wording</a> applies.</p>')


_POZNAMKA_ARCHIVU = re.compile(r'\n?  <p class="meta"><strong>(?:Předchozí znění|Previous wording)\.</strong>.*?</p>',
                               re.S)
# A link to an archive (<stem>-<version>.html of a page with notice, cs or
# en). The archived page is main's page as it was, and during its own
# notice that page pointed at the wording before it — which stare_archivy
# deletes once that notice is over, so the archive linked to a 404
# (podminky-2.6.html → podminky-2.1.html, the review of GateLog's build
# 32). Keeping every older archive is no answer: the pages promise only
# that "older versions are given on request", and the line in the archive
# says so beside the version number. So the link goes, its words stay.
_ODKAZ_NA_ARCHIV = re.compile(
    r'<a href="(?:%s)-\d+(?:\.\d+)+\.html">(.*?)</a>'
    % "|".join(re.escape(s.stem) for stranky in _STRANKY_OZNAMENI.values() for s in stranky), re.S)


def archivni_stranka(text: str, stranka: Path, od: str, *, en: bool, hned: str | None = None) -> str:
    """Main's page as the previous wording: the same text, with one line
    under <body> saying until when it holds and where the new one is. An
    archive already carrying the line gets it anew: the effective date can
    move (a re-stamp, a later day after a late notice — the review of #419,
    4) and the archive must say the same day as the page. `hned`: the new
    version of a change in force from its publication — then the line names
    that version, not a day (_vydano_hned). Links to older archives become
    their plain words (_ODKAZ_NA_ARCHIV)."""
    from datetime import date, timedelta

    text = _POZNAMKA_ARCHIVU.sub("", text, count=1)
    text = _ODKAZ_NA_ARCHIV.sub(lambda m: m.group(1), text)
    den = date.fromisoformat(od)
    if hned:
        poznamka = (_POZNAMKA_HNED_EN if en else _POZNAMKA_HNED_CS).format(verze=hned, nove=stranka.name)
    elif en:
        do, od_text = _en_datum(_datum_cs((den - timedelta(days=1)).isoformat())), _en_datum(_datum_cs(od))
        poznamka = _POZNAMKA_ARCHIVU_EN.format(do=do, od=od_text, nove=stranka.name)
    else:
        poznamka = _POZNAMKA_ARCHIVU_CS.format(do=_datum_cs((den - timedelta(days=1)).isoformat()),
                                               od=_datum_cs(od), nove=stranka.name)
    return re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + "\n" + poznamka, text, count=1)


def archivy(nove: dict, cti) -> tuple[dict, list[str]]:
    """({archive path: text}, documents whose previous wording main does
    not have) for the stamp `nove`, from main's pages read by `cti`. A page
    main has in another version than "drive" (or not at all) cannot stand
    for it; an English page main never had is simply not archived.

    Main first, the branch last (the review of #419, round 5): main's own
    archive (its pending notice brought it) is the wording customers were
    shown, then main's page in that version; the branch's copy only when
    main has neither — a build that edited the archive must not replace
    the previous wording with its own."""
    soubory, chybi = {}, []
    for dokument, zaznam in nove.items():
        drive = zaznam.get("drive") if isinstance(zaznam, dict) else None
        if not drive or dokument not in _STRANKY_OZNAMENI:
            continue
        for i, stranka in enumerate(_STRANKY_OZNAMENI[dokument]):
            cesta = archiv(stranka, drive)
            vzor = (r"Version\s+" if i else r"Verze:?\**\s+") + re.escape(drive) + r"(?![\d.])"
            # An archive is that version by its name; main's page only by
            # its version line.
            hlavni = cti(stranka.as_posix())
            for text in (cti(cesta.as_posix()), hlavni if hlavni and re.search(vzor, hlavni) else None,
                         cesta.read_text(encoding="utf-8") if cesta.exists() else None):
                if text:
                    soubory[cesta] = archivni_stranka(text, stranka, zaznam["od"], en=bool(i),
                                                      hned=_hned_verze(zaznam))
                    break
            else:
                if i == 0:
                    chybi.append(dokument)
    return soubory, chybi


# In an archive the stamp points at no more, but a notice already sent does:
# the last day of that notice (stare_archivy keeps the file until then).
# In the file, not in the stamp: main then shows only the new notice, and
# the next stamped run has nothing else to know it from.
_DRZI_DO = re.compile(r"<!-- ARCHIV-DRZI-DO (\d{4}-\d{2}-\d{2}) -->\n?")


def archivy_bezicich(stare: dict, nove: dict, dnes: str, cti) -> dict:
    """{archive path: text} of the wordings linked by a notice that still
    runs on main (stamp `stare`, told until _OZNAMIT_DO) and that `nove`
    replaces by a notice from another version: its e-mail is out, so its
    links have to work until its end (the review of #500: GateLog's terms
    2.6, told until 27. 1. 2027). A waiting notice needs none of this — the
    one that replaces it keeps its "drive" (vydani). The line in the archive
    says what replaced it; "the new wording" there is by now a previous one
    too, so its link goes to that archive."""
    soubory = {}
    for dokument, zaznam in stare.items():
        if dokument not in _STRANKY_OZNAMENI or not isinstance(zaznam, dict) or not zaznam.get("drive"):
            continue
        konec, drive = str(zaznam.get(_OZNAMIT_DO) or ""), str(zaznam["drive"])
        nyni = (nove.get(dokument) or {}).get("drive")
        if not _DEN.fullmatch(konec) or konec <= dnes or nyni == drive:
            continue
        for stranka in _STRANKY_OZNAMENI[dokument]:
            cesta = archiv(stranka, drive)
            text = cti(cesta.as_posix())
            if not text:
                continue
            if nyni and cti(stranka.as_posix()):
                text = _POZNAMKA_ARCHIVU.sub(lambda m: m.group(0).replace(
                    f'href="{stranka.name}"', f'href="{archiv(stranka, str(nyni)).name}"'), text, count=1)
            text = _DRZI_DO.sub("", text)
            soubory[cesta] = re.sub(r"(<body[^>]*>\n?)", lambda m: f"{m.group(1)}<!-- ARCHIV-DRZI-DO {konec} -->\n",
                                    text, count=1)
    return soubory


def stare_archivy(nove: dict, dnes: str = "") -> list[Path]:
    """Previous wordings no notice of the stamp `nove` points at any more:
    their day has come (vydani dropped "drive"), they go at the next
    stamped run (the review of #419, 8) — but not before the end of a
    replaced notice that links them (_DRZI_DO). Only our own names
    <stem>-<version>.html beside the pages with notice."""
    drzet = set(soubory_archivu(nove))
    stare = []
    for stranky in _STRANKY_OZNAMENI.values():
        for stranka in stranky:
            for cesta in sorted(stranka.parent.glob(f"{stranka.stem}-*{stranka.suffix}")):
                if re.fullmatch(re.escape(stranka.stem) + r"-\d+(?:\.\d+)+\.html", cesta.name) and cesta not in drzet:
                    drzi = _DRZI_DO.search(cesta.read_text(encoding="utf-8"))
                    if not (drzi and drzi.group(1) > dnes):
                        stare.append(cesta)
    return stare


def soubory_archivu(vydano: dict) -> list[Path]:
    """The archive pages the stamp `vydano` keeps (cs and en)."""
    return [archiv(stranka, str(z["drive"])) for dokument, z in vydano.items()
            if isinstance(z, dict) and z.get("drive") and dokument in _STRANKY_OZNAMENI
            for stranka in _STRANKY_OZNAMENI[dokument]]


# SimteGen's later effective day for a notice whose e-mails did not all go
# out in time (manifest_pr.posun_tick): {"podminky": "2027-02-20", ...}.
_POSUN_ENV = "SIMTEGEN_VYDANI_POSUN"
# The line main() prints for a document whose wording changed only outside
# every part (vydani, mimo_casti): "<mark> <document> <version>" —
# repo.spust_skript reads it (the same text lives there; a test holds them
# equal).
_MIMO_CASTI = "PRAVNI_ROZDIL_MIMO_CASTI"


def _posun() -> dict:
    try:
        data = json.loads(os.environ.get(_POSUN_ENV) or "{}")
    except ValueError:
        return {}
    return {k: v for k, v in data.items() if k in _S_OZNAMENIM and _DEN.fullmatch(str(v))} \
        if isinstance(data, dict) else {}


# The notices SimteGen holds ["podminky", ...] (manifest_pr.posun_tick —
# no complete rollout and no PR that could carry a later day): vydani
# keeps their "drive" past the day.
_DRZET_ENV = "SIMTEGEN_VYDANI_DRZET"


def _drzet() -> set:
    try:
        data = json.loads(os.environ.get(_DRZET_ENV) or "[]")
    except ValueError:
        return set()
    return {d for d in data if d in _S_OZNAMENIM} if isinstance(data, list) else set()


# The paragraphs of _tlacitko_uz_ted, _play_uz_ted and _schranka_uz_ted.
_UZ_TED = '<p class="uz-ted">'


def vykresli_zmenu(manifest: dict) -> str | None:
    """web/pravni-zmena.json for the app's notice bar (simtegen.js): which
    documents change, from when, where the new and the previous wording
    are. Always written ("zmeny": [] when nothing is announced): the app
    asks for it for every signed-in customer, and a 404 would be a console
    error the deploy check counts."""
    zmeny = []
    for dokument in _S_OZNAMENIM:
        drive = _predchozi(manifest, dokument)
        if not drive:
            continue
        cs, en = _STRANKY_OZNAMENI[dokument]
        zaznam = manifest[_VYDANI][dokument]
        # The version the notice goes under (_OZNAMENO), not always the page's.
        polozka = {"dokument": dokument, "verze": zaznam.get(_OZNAMENO) or zaznam["verze"], "drive": drive,
                   "od": zaznam["od"], "stranka": cs.name, "predchozi": archiv(cs, drive).name}
        if _OZNAMIT_DO in zaznam:
            # In force already (_BEZ_LHUTY): the bar and the e-mail tell it
            # until this day and say the new wording holds now.
            polozka[_OZNAMIT_DO] = zaznam[_OZNAMIT_DO]
        if _UZ_TED in _NOVE_STRANKY[dokument](manifest):
            # A part of the waiting document holds already: the bar's short
            # line names one day and would say nothing changes until then
            # (the review of #549). Read off the page itself, so the bar and
            # the page cannot differ; not a helper the page would call — its
            # source is in the document's digest (_otisk), and no word of it
            # changed. The e-mail (Upominky) carries the whole summary and
            # does not read this.
            polozka["cast_hned"] = True
        zmena = zmena_textu(dokument, drive, zaznam.get("casti"), ceka=_OZNAMIT_DO not in zaznam,
                            vlastni=zaznam.get(_VLASTNI))
        # Without it, or longer than the bar and the e-mail take, CI fails
        # (vydani_nesedi) and they skip the item.
        if zmena and max(len(zmena["cs"]), len(zmena["en"])) <= _ZMENA_MAX:
            polozka["zmena"] = zmena
        if _anglicky():
            polozka["stranka_en"] = en.name
            polozka["predchozi_en"] = (archiv(en, drive) if archiv(en, drive).exists() else archiv(cs, drive)).name
        zmeny.append(polozka)
    return json.dumps({"zmeny": zmeny}, ensure_ascii=False, indent=2) + "\n"


# The pages of each document with notice (stranky_ze_sablony; the version
# line differs with the stamp, _text_stranky leaves it out).
_NOVE_STRANKY = {"zasady": lambda m: vykresli_zasady(m), "podminky": lambda m: vykresli_podminky(m),
                 "dpa": lambda m: vykresli_dpa(m)}
_NOVE_STRANKY_EN = {"zasady": lambda m: vykresli_privacy(m), "podminky": lambda m: vykresli_terms(m),
                    "dpa": lambda m: vykresli_dpa_en(m)}


VYSTUPY = (
    (ZASADY, vykresli_zasady),
    (PODMINKY, vykresli_podminky),
    (DPA, vykresli_dpa),
    (ODSTOUPENI, vykresli_odstoupeni),
    (SMAZANI, vykresli_smazani),
    # None for a product that does not speak English: nothing is written
    # and the checker expects nothing (kontrola_manifestu._zkontroluj_zasady).
    (PRIVACY, vykresli_privacy),
    (TERMS, vykresli_terms),
    (DPA_EN, vykresli_dpa_en),
    # None without the Play module (no paragraph to hide, nothing to load).
    (PODMINKY_JS, vykresli_podminky_js),
    (ZAZNAM, vykresli_zaznam),
    (POSTUP, vykresli_postup),
    # Also with nothing announced (an empty list); a past day the bar and
    # the e-mail skip.
    (ZMENA_JSON, vykresli_zmenu),
)


def main() -> int:
    if sys.argv[1:] == [_STRANKY_ARG]:
        return _stranky_pro_porovnani()
    if not MANIFEST.exists():
        print("CHYBA: chybí data-manifest.json.")
        return 1
    surovy = MANIFEST.read_text(encoding="utf-8")
    manifest = json.loads(surovy)
    # SimteGen's run over a product passes today's date (repo.spust_skript):
    # the day the product publishes these texts. A run by hand (the
    # builder, the template's own sample) stamps nothing — and changes
    # nothing either: the stamp is computed from main, not from this tree.
    dnes = os.environ.get("SIMTEGEN_VYDANI", "")
    stav = stav_main() if _DEN.fullmatch(dnes) else None
    if _DEN.fullmatch(dnes) and stav is None:
        if _v_koreni_repozitare():
            # Fail closed: without main the stamp would treat a live product
            # as new — its substantive change effective today.
            print("CHYBA: razítko vydání se počítá z main a main tu není (git, origin/main).")
            return 2
        # Not a repository (a copy, the template's sample inside SimteGen):
        # nothing that publishes — no stamp, as by hand.
        print("Upozornění: razítko vydání: nejsme v repozitáři produktu — nerazítkuji.")
    if stav is not None:
        from datetime import date

        # What the template's change does to the product's wording: main's
        # page (or archive) against this generator over main's manifest and
        # pages — an unchanged text is no notice, and the product's own
        # change on the branch is none of it (the review of #419, round 3).
        stranky = stranky_ze_sablony()
        if stranky is None:
            print("CHYBA: razítko vydání: znění z main nejde vykreslit novou šablonou (git archive) — "
                  "bez porovnání nerazítkuji.")
            return 2
        porovnej = porovnani(z_main, stranky.__getitem__)
        stojici = zastaveno(*stav, porovnej)
        if stojici and not umi_oznamit():
            print(f"ZASTAVENO: věcná změna textů {', '.join(stojici)} u produktu, který je už ukazoval "
                  "zákazníkům, a aplikace ji neumí oznámit (web/simtegen.js ze šablony — lišta). Nic nezapsáno.")
            return ZASTAVENO
        vlastni = vlastni_proti_main(manifest)
        if vlastni is None:
            print("CHYBA: razítko vydání: manifest z main nejde přečíst (git) — bez porovnání nerazítkuji.")
            return 2
        for dokument, proc in zastaveno_vlastni(vlastni, *stav).items():
            # Every one of them, before anything is written: a stamp nobody
            # mails is a change of the terms behind the customers' backs.
            print(f"ZASTAVENO: věcná změna textu {dokument} z manifestu produktu a {_PROC_STOJI[proc]}. "
                  "Nic nezapsáno.")
            return ZASTAVENO
        dorovnani = dorovnani_vetve(json.loads(z_main(MANIFEST.as_posix()) or "{}"), manifest)
        if dorovnani is not None and not dorovnani_sedi(dorovnani):
            print("ZASTAVENO: jednorázové dorovnání: předchozí znění na větvi není to, které zákazníci měli. "
                  "Nic nezapsáno.")
            return ZASTAVENO
        mimo_casti: list[str] = []
        nove = vydani({_VYDANI: stav[0]}, date.fromisoformat(dnes), stav[1], _posun(), porovnej, _drzet(),
                      mimo_casti, play_novy=play_pridan(manifest), vlastni=vlastni)
        # Main's page of a corrected document is not its version's wording:
        # the archive the branch brings is (dorovnani_sedi). Nor is main's
        # own archive of it: another change of the document merged first
        # made that archive of the same page (the review of #524, 4).
        jinak = {jmeno for s in (dorovnani or {}).get("stranky", ())
                 for jmeno in (Path(s).name, f"{re.sub(r'-[0-9.]+$', '', Path(s).stem)}.html")}
        soubory, bez_predchoziho = archivy(nove, lambda c: None if Path(c).name in jinak else z_main(c))
        stojici = [d for d in bez_predchoziho if d in _ZASTAVIT]
        if stojici:
            # Fail closed: a notice must point at the wording the customer
            # had; main without it cannot announce a change of the terms.
            print(f"ZASTAVENO: předchozí znění {', '.join(stojici)} na main chybí — změnu nejde oznámit. "
                  "Nic nezapsáno.")
            return ZASTAVENO
        soubory.update(archivy_bezicich(stav[0], nove, dnes, z_main))
        for cesta, text in soubory.items():
            cesta.parent.mkdir(parents=True, exist_ok=True)
            cesta.write_text(text, encoding="utf-8", newline="\n")
        for dokument in mimo_casti:
            # SimteGen (repo.spust_skript) reads it and tells the owner once:
            # the names only — the words stay in the product's pages.
            print(f"{_MIMO_CASTI} {dokument} {VERZE_DOKUMENTU[dokument][-1][0]}")
        for cesta in stare_archivy(nove, dnes):
            cesta.unlink()
        if manifest.get(_VYDANI) != nove:
            manifest[_VYDANI] = nove
            # The file's own indentation: the PR shows the stamp, not a
            # reformatted manifest (as manifest_pr.zapis_manifest).
            radky = surovy.splitlines()
            odsazeni = (len(radky[1]) - len(radky[1].lstrip())) if len(radky) > 1 else 0
            MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=odsazeni or 2) + "\n",
                                encoding="utf-8", newline="\n")
    WEB.mkdir(parents=True, exist_ok=True)
    hotovo = []
    for path, render in VYSTUPY:
        text = render(manifest)
        if text is None:
            continue
        path.write_text(text, encoding="utf-8", newline="\n")
        hotovo.append(str(path))
    print("Vygenerováno: " + ", ".join(hotovo) + ".")
    return 0


if __name__ == "__main__":
    sys.exit(main())
