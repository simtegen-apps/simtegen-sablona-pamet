"""Search and link-preview basics for every product: the meta description,
Open Graph, the Twitter card and the canonical link in web/index.html, plus
web/robots.txt and web/sitemap.xml — all from data-manifest.json.

Why it exists: the first funnel diagnosis was "nobody comes", and the
marketer posts links where the preview IS the ad. A page with a bare
<title> previews as a grey box with the domain in it.

The tags live in a delimited block inside <head>:

    <!-- SEO: GENEROVÁNO z data-manifest.json (vykresli_seo.py) — needituj ručně -->
    ...
    <!-- /SEO -->

Only the block is ever rewritten; everything else in index.html belongs to
the product. An index without the markers (every product born before this
module) gets the block inserted before </head> — refusing instead would
keep its CI red until someone hand-placed two comments.

Manifest inputs:

  produkt     og:title
  popis       the meta and og description, <= 160 characters (search
              engines cut the rest); falls back to aplikace.popis
  adresa      the public URL, https://host without a path. SimteGen writes
              it (domeny.adresa: the subdomain once active, <repo>.pages.dev
              until then) — the repo cannot know its own address, it moves
              without a commit. Without it every URL-dependent piece is left
              out (canonical, og:url, og:image, sitemap.xml, the Sitemap
              line): a guessed canonical tells search engines to index some
              other site, which is worse than no canonical at all.

  sdileci_obrazek  optional: the share picture's file name in web/ (SimteGen's
              studio writes "og.png", 1200 × 630, by a bot PR). With it and
              an address, og:image is that picture with its size and the
              Twitter card is the large one.

  video_webu  optional: the languages of the product film on the page,
              ["cs"] or ["cs", "en"] (SimteGen writes it by a bot PR with
              web/video-<jazyk>.mp4 and its poster web/video-<jazyk>.png —
              the film the owner approved on the firm's YouTube). The block
              then carries <meta name="simtegen-video" content="cs en">
              and web/simtegen.js draws the player under the intro sentence
              in the reader's language. Drawn by the script, not written
              into the page: index.html is the builder's, and a marketer's
              text build may change only its text nodes.

  kontakt_email  optional: the block then carries
              <meta name="simtegen-kontakt" content="…"> and
              web/simtegen.js shows the address right in the message about
              a report that did not get through. A meta and not text: the
              static template has no page the generator writes it on.

  dil         optional: the product's number in the firm's set, "01"
              (SimteGen writes it by a bot PR from the owner's record,
              znacka/produkty.json there — never the builder). The block
              then carries <meta name="simtegen-dil" content="01"> and
              web/simtegen.js prints it in the maker's line („Pneusklad je
              díl 01 od SimteGen“). In the block and not in the page for
              the same reason as the film: index.html is the builder's.

og:image is the share picture when the manifest names one, else the app
icon (web/ikona-512.png) and only with the app module: that module is what
draws the icon. Both are decided by the manifest, never by the files —
that keeps the output independent of the order generators run in, and of
the folder the block is computed in (SimteGen renders the firm's web page
with this block outside the repo). The picture's size is the studio's one
format (SDILENI_ROZMER); CI checks the file really is that PNG.

The block also carries schema.org data (JSON-LD) — what an AI chat or a
search engine reads as facts rather than prose: what the product is, who
runs it (provozovatel, ico, sidlo, kontakt_email from the manifest; an
empty slot is left out, never guessed) and what it costs. The price is the
page's own `window.CENIK = { mesic: N, mena: "Kč" }` (the builder writes it
from the approved price): the data then says exactly what the page says,
and a product without it gets no offer rather than a stale one.

One page per language (web/en.html, served at /en): the app switches its
language by script, so whoever reads the file without running it — a search
engine, a software catalogue, a link preview, an AI chat — found Czech at the
product's only address (SaaSHub took a Czech description of all three apps,
29. 12. 2026). The page is a short introduction with a button into the app,
not a copy of it, and nobody writes it: the texts are the approved store
entry (aplikace.<jazyk>), the price is web/cenik.json. It exists for a
language of STRANKY_JAZYKU the product speaks (simtegen-jazyky on index.html)
and has a store entry in; the index and every language page name each other
by hreflang. A new language = one more row there, plus its words in
web/simtegen.js — a language missing in either stays off.

`zkontroluj(manifest)` is what CI runs (via kontrola_manifestu.py): the
block and the files must equal what this script writes — a hand-edited
block is drift, exactly like a hand-edited privacy policy.

Stdlib only; the same file lives in both templates and is refreshed into
every product like the other generators.
"""

from __future__ import annotations

import html
import json
import re
import struct
import sys
from datetime import date
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

WEB = Path("web")
MANIFEST = Path("data-manifest.json")
INDEX = WEB / "index.html"
ROBOTS = WEB / "robots.txt"
SITEMAP = WEB / "sitemap.xml"

ZACATEK = "<!-- SEO: GENEROVÁNO z data-manifest.json (vykresli_seo.py) — needituj ručně -->"
KONEC = "<!-- /SEO -->"
HLAVICKA = "GENEROVANÝ SOUBOR z data-manifest.json (vykresli_seo.py) — needituj ručně."
POPIS_DELKA = 160
# Pages besides the app, in sitemap order; only those the product has. The
# help page first: questions and answers are what a search (and an AI chat
# behind it) quotes.
PRAVNI = ("napoveda.html", "zasady.html", "podminky.html", "zpracovatelska-smlouva.html",
          "odstoupeni-formular.html", "smazani-uctu.html", "privacy.html", "terms.html",
          "data-processing-agreement.html")
OBRAZEK = "ikona-512.png"
# The share picture (sdileci_obrazek): a plain PNG name in web/, and the one
# size SimteGen's studio renders it at (the Open Graph format).
_SDILENI = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}\.png$")
SDILENI_ROZMER = (1200, 630)
# The product film (video_webu): one per language, under fixed names — the
# page script builds the file name from the language, so no name from the
# manifest ever reaches a src attribute. Cloudflare Pages refuses a file
# over 25 MiB; the cap below leaves room and keeps a public repository
# from growing by a whole film on every re-cut.
VIDEO_JAZYKY = ("cs", "en")
VIDEO_MAX = 20 * 1024 * 1024

CENIK = WEB / "cenik.json"
NAPOVEDA = Path("napoveda.json")
# The first lines of a language page: SimteGen knows a generated file by them
# (repo._GENEROVANO), and this script a page it may rewrite or remove.
_NASE_STRANKA = "<!-- GENEROVANÝ SOUBOR — neupravuj ručně. Zdroj: data-manifest.json a web/cenik.json, " \
                "generátor: vykresli_seo.py. -->"
# The label of a visitor who came to a language page without one: SaaSHub and
# AlternativeTo take no labelled links, so without it they would all be
# "(bez označení)". web/simtegen.js gives it to the visit, the link to the app
# carries it on to the account.
ZDROJ_STRANKY = "stranka-{jazyk}"


def _castka_en(castka: str, mena: str) -> str:
    """As SimteGen.cena writes it in English (web/simtegen.js)."""
    znak = {"EUR": "€", "USD": "US$", "CZK": "CZK\u00a0"}[mena]
    cele, _, desetiny = castka.partition(".")
    return znak + f"{int(cele):,}" + (f".{desetiny:0<2}" if desetiny.strip("0") else "")


def _datum_en(den: str) -> str:
    rok, mesic, d = (int(x) for x in den.split("-"))
    return f"{d}\u00a0{'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()[mesic - 1]}\u00a0{rok}"


# The languages that have a page of their own, with the page's words. The
# first one is also x-default: what a search engine offers a reader whose
# language has no page.
STRANKY_JAZYKU: dict[str, dict] = {
    "en": {
        "jmeno": "English", "locale": "en_GB", "castka": _castka_en, "datum": _datum_en,
        "otevrit": "Open the app", "co_dela": "What it does", "cena": "Price",
        "cizi": "{usd} outside Europe, {czk} in Czechia.", "jina": "Or {cena}, depending on your country.",
        "zdarma": "The first {dni} days are free.",
        "zmena": "From {datum}: {cena}.", "a": ", ",
        "ai": "AI assistant: {mesic} suggestions per subscription month.",
        "ai_zkusebni": "AI assistant: {mesic} suggestions per subscription month, {zkusebni} during the whole trial.",
        "predplatne": "Subscription", "zkusebni": "{dni}-day free trial",
        "napoveda": "Help", "nahlasit": "Report a problem",
        "zasady": ("Privacy policy", "privacy.html"), "podminky": ("Terms", "terms.html"),
    },
}
_POLE_STRANKY = ("nazev", "popis", "hlavni_veta", "dlouhy_popis")
_JAZYKY_META = re.compile(r'<meta\s+name=["\']simtegen-jazyky["\']\s+content=["\']([^"\']*)["\']', re.I)

# The page's monthly price, as the builder writes it (stavitel _MODUL_UVOD).
_CENIK = re.compile(r"""window\.CENIK\s*=\s*\{\s*["']?mesic["']?\s*:\s*(\d+)\s*,\s*["']?mena["']?\s*:\s*["']([^"']{1,8})["']""")
_MENY = {"kč": "CZK", "czk": "CZK", "€": "EUR", "eur": "EUR"}

_ADRESA = re.compile(r"^https://[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+$")
# The first block only. A second one is not ours, and it must stay visible
# to the checker's scans (they skip exactly what this module proves).
_BLOK = re.compile(re.escape("<!-- SEO:") + r".*?" + re.escape(KONEC), re.DOTALL)
# Tags the block owns. A copy outside it leaves two descriptions or two
# canonicals, and which one a crawler believes is undefined.
_VLASTNI = re.compile(r"""<meta\s[^>]*(?:name\s*=\s*["'](?:description|twitter:[\w:]+)["']"""
                      r"""|property\s*=\s*["']og:[\w:]+["'])[^>]*>|<link\s[^>]*rel\s*=\s*["']canonical["'][^>]*>""",
                      re.IGNORECASE)


def _atr(text: str) -> str:
    return html.escape(text, quote=True)


def _jednoradkove(text) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def adresa(manifest: dict) -> str:
    """The product's public URL without a trailing slash, or "" when the
    manifest has none or an unusable one (_chyby_konfigurace says which)."""
    url = str(manifest.get("adresa") or "").strip().rstrip("/").lower()
    return url if _ADRESA.match(url) else ""


def _nazev(manifest: dict) -> str:
    aplikace = manifest.get("aplikace") if isinstance(manifest.get("aplikace"), dict) else {}
    return _jednoradkove(manifest.get("produkt") or aplikace.get("nazev"))


def _popis(manifest: dict) -> str:
    aplikace = manifest.get("aplikace") if isinstance(manifest.get("aplikace"), dict) else {}
    return _jednoradkove(manifest.get("popis") or aplikace.get("popis"))


def sdileci_obrazek(manifest: dict) -> str:
    """The share picture's file name in web/, or "" without a usable one
    (_chyby_konfigurace says why)."""
    jmeno = str(manifest.get("sdileci_obrazek") or "").strip()
    return jmeno if _SDILENI.match(jmeno) else ""


def video_webu(manifest: dict) -> list[str]:
    """The languages of the product film, in a fixed order, or [] without a
    usable field (_chyby_konfigurace says why)."""
    jazyky = manifest.get("video_webu")
    if not isinstance(jazyky, list) or not jazyky or any(j not in VIDEO_JAZYKY for j in jazyky):
        return []
    return [j for j in VIDEO_JAZYKY if j in jazyky]


_DIL = re.compile(r"\d{2,3}")


def dil(manifest: dict) -> str:
    """The product's part number ("01"), or "". Two or three digits as a
    string and nothing else: the value goes into the page, and 1 and "01"
    must not be two spellings of one part."""
    hodnota = manifest.get("dil")
    return hodnota if isinstance(hodnota, str) and _DIL.fullmatch(hodnota) else ""


def video_soubory(jazyk: str) -> tuple[Path, Path]:
    """(film, poster) of one language in web/."""
    return WEB / f"video-{jazyk}.mp4", WEB / f"video-{jazyk}.png"


def _je_mp4(cesta: Path) -> bool:
    # An MP4 starts with its ftyp box: size (4 bytes), then the type.
    try:
        with open(cesta, "rb") as soubor:
            return soubor.read(12)[4:8] == b"ftyp"
    except OSError:
        return False


def _rozmer_png(cesta: Path) -> tuple[int, int] | None:
    """(width, height) from a PNG's header, or None when it is not one."""
    try:
        with open(cesta, "rb") as soubor:
            hlava = soubor.read(24)
    except OSError:
        return None
    if len(hlava) < 24 or hlava[:8] != b"\x89PNG\r\n\x1a\n" or hlava[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", hlava[16:24])


def _chyby_konfigurace(manifest: dict) -> list[str]:
    chyby = []
    surova = str(manifest.get("adresa") or "").strip()
    if surova and not adresa(manifest):
        chyby.append(f"data-manifest.json: adresa „{surova[:80]}“ není https://domena bez cesty "
                     "(doplňuje ji SimteGen — needituj ji ručně).")
    if len(_popis(manifest)) > POPIS_DELKA:
        chyby.append(f"data-manifest.json: popis má {len(_popis(manifest))} znaků, nejvýš {POPIS_DELKA} "
                     "— vyhledávač delší popis usekne uprostřed věty.")
    surovy_obrazek = str(manifest.get("sdileci_obrazek") or "").strip()
    if surovy_obrazek and not sdileci_obrazek(manifest):
        chyby.append(f"data-manifest.json: sdileci_obrazek „{surovy_obrazek[:60]}“ není jméno PNG souboru ve web/ "
                     "(malá písmena, číslice, pomlčky, .png) — doplňuje ho SimteGen, needituj ho ručně.")
    if "video_webu" in manifest and not video_webu(manifest):
        chyby.append(f"data-manifest.json: video_webu má být seznam jazyků z {', '.join(VIDEO_JAZYKY)} "
                     "(např. [\"cs\"]) — doplňuje ho SimteGen, needituj ho ručně.")
    if "dil" in manifest and not dil(manifest):
        chyby.append("data-manifest.json: dil má být číslo dílu jako text o dvou nebo třech číslicích "
                     "(např. \"01\") — přiděluje ho firma a doplňuje SimteGen, needituj ho ručně.")
    return chyby


def _chyby_videa(manifest: dict) -> list[str]:
    """CI: every film the block announces is there, is an MP4 Cloudflare
    will serve, and has its poster — a page that offers a film and then
    shows a broken player is worse than one without it."""
    chyby = []
    for jazyk in video_webu(manifest):
        film, plakat = video_soubory(jazyk)
        if not _je_mp4(film):
            chyby.append(f"{film.as_posix()}: manifest ho uvádí ve video_webu, ale soubor chybí nebo není MP4 "
                         "— dodává ho SimteGen (studio) spolu s polem video_webu.")
        elif film.stat().st_size > VIDEO_MAX:
            chyby.append(f"{film.as_posix()}: má {film.stat().st_size // (1024 * 1024)} MiB, nejvýš "
                         f"{VIDEO_MAX // (1024 * 1024)} MiB (Cloudflare Pages větší soubor nenasadí).")
        if _rozmer_png(plakat) is None:
            chyby.append(f"{plakat.as_posix()}: plakát videa chybí nebo není PNG — dodává ho SimteGen s videem.")
    return chyby


def _chyby_obrazku(manifest: dict) -> list[str]:
    """CI: the share picture the block announces exists and is the PNG of
    the size the block says — a crawler that gets a 404 or another size
    shows a grey box, the very thing the block exists to prevent."""
    jmeno = sdileci_obrazek(manifest)
    if not jmeno:
        return []
    rozmer = _rozmer_png(WEB / jmeno)
    if rozmer is None:
        return [f"web/{jmeno}: manifest ho uvádí jako sdílecí obrázek, ale soubor chybí nebo není PNG "
                "— dodává ho SimteGen (studio) spolu s polem sdileci_obrazek."]
    if tuple(rozmer) != SDILENI_ROZMER:
        return [f"web/{jmeno}: má {rozmer[0]} × {rozmer[1]} px, sdílecí obrázek má mít "
                f"{SDILENI_ROZMER[0]} × {SDILENI_ROZMER[1]} px."]
    return []


def _cena(index_text: str) -> tuple[int, str] | None:
    """(monthly price, ISO currency) from the page's window.CENIK, outside
    the block. None without one or with a currency we cannot name.

    Comments are skipped: the template's own index explains the variable
    with an example price in a comment, and every product born from it
    would otherwise announce that example as its price."""
    text = re.sub(r"/\*.*?\*/|<!--.*?-->", "", _BLOK.sub("", index_text or "", count=1), flags=re.DOTALL)
    for radek in text.splitlines():
        i = radek.find("window.CENIK")
        if i < 0 or "//" in radek[:i]:
            continue
        m = _CENIK.match(radek, i)
        if not m:
            continue
        mena = _MENY.get(m.group(2).strip().lower())
        return (int(m.group(1)), mena) if mena and int(m.group(1)) > 0 else None
    return None


def _organizace(manifest: dict, firma: dict) -> dict:
    """The firm's own web (SimteGen's firemni_web.py writes `firma`): the
    Organization with its register data and its applications as an offer
    catalogue — what a chat asked "what is SimteGen" reads as facts."""
    url = adresa(manifest)
    data: dict = {"@context": "https://schema.org", "@type": "Organization",
                  "name": _nazev(manifest) or _jednoradkove(firma.get("nazev")),
                  "legalName": _jednoradkove(firma.get("nazev"))}
    if url:
        data["url"] = f"{url}/"
    if _popis(manifest):
        data["description"] = _popis(manifest)
    if _jednoradkove(firma.get("ico")):
        data["identifier"] = {"@type": "PropertyValue", "propertyID": "IČO", "value": _jednoradkove(firma["ico"])}
    if _jednoradkove(firma.get("sidlo")):
        data["address"] = _jednoradkove(firma["sidlo"])
    if _jednoradkove(firma.get("email")):
        data["email"] = _jednoradkove(firma["email"])
    produkty = [p for p in firma.get("produkty") or [] if isinstance(p, dict) and _jednoradkove(p.get("nazev"))]
    if produkty:
        data["hasOfferCatalog"] = {"@type": "OfferCatalog", "name": "Aplikace", "itemListElement": [
            {"@type": "Offer", "itemOffered": {k: v for k, v in (
                ("@type", "WebApplication"), ("name", _jednoradkove(p.get("nazev"))),
                ("url", _jednoradkove(p.get("url"))), ("description", _jednoradkove(p.get("popis")))) if v}}
            for p in produkty]}
    return data


def _provozovatel(manifest: dict) -> dict | None:
    nazev = _jednoradkove(manifest.get("provozovatel"))
    if not nazev:
        return None
    org: dict = {"@type": "Organization", "name": nazev}
    if _jednoradkove(manifest.get("ico")):
        org["identifier"] = {"@type": "PropertyValue", "propertyID": "IČO", "value": _jednoradkove(manifest["ico"])}
    if _jednoradkove(manifest.get("sidlo")):
        org["address"] = _jednoradkove(manifest["sidlo"])
    if _jednoradkove(manifest.get("kontakt_email")):
        org["email"] = _jednoradkove(manifest["kontakt_email"])
    return org


def strukturovana_data(manifest: dict, index_text: str = "") -> dict | None:
    """schema.org WebApplication with its operator and, with a page price,
    its offers — or, on the firm's own web, its Organization. None without a
    product name — a nameless entity is noise."""
    if isinstance(manifest.get("firma"), dict) and _jednoradkove(manifest["firma"].get("nazev")):
        return _organizace(manifest, manifest["firma"])
    nazev = _nazev(manifest)
    if not nazev:
        return None
    url, popis = adresa(manifest), _popis(manifest)
    data: dict = {"@context": "https://schema.org", "@type": "WebApplication", "name": nazev}
    if popis:
        data["description"] = popis
    if url:
        data["url"] = f"{url}/"
        if "aplikace" in manifest:
            data["image"] = f"{url}/{OBRAZEK}"
    data["inLanguage"] = "cs"
    data["operatingSystem"] = "Web, Android" if "aplikace" in manifest else "Web"
    org = _provozovatel(manifest)
    if org:
        data["provider"] = org
    cena = _cena(index_text)
    if cena:
        castka, mena = cena
        nabidky = [{"@type": "Offer", "name": "Předplatné", "price": str(castka), "priceCurrency": mena,
                    "priceSpecification": {"@type": "UnitPriceSpecification", "price": castka,
                                           "priceCurrency": mena, "unitText": "měsíc",
                                           "billingDuration": "P1M"}}]
        try:
            zkusebni = int(manifest.get("zkusebni_dni") or 0)
        except (TypeError, ValueError):
            zkusebni = 0
        if zkusebni > 0:
            nabidky.append({"@type": "Offer", "name": f"Zkušební období {zkusebni} dní",
                            "price": "0", "priceCurrency": mena})
        data["offers"] = nabidky
    return data


def _json_ld(data: dict) -> str:
    # "</" escaped: a value can never close the script element early.
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def blok(manifest: dict, index_text: str = "") -> str:
    """The block itself, its first line without indentation (that belongs
    to the surrounding file). index_text = the page around it (its price)."""
    url, nazev, popis = adresa(manifest), _nazev(manifest), _popis(manifest)
    radky = [ZACATEK]
    if popis:
        radky.append(f'<meta name="description" content="{_atr(popis)}">')
    if url:
        radky.append(f'<link rel="canonical" href="{url}/">')
    radky.append('<meta property="og:type" content="website">')
    radky += _hreflang(manifest, stranky_jazyku(manifest, index_text))
    # Here, between two lines that never change: next to the description or
    # the JSON-LD, a refresh bringing this line conflicted with every open
    # branch that had changed the product's description.
    if _jednoradkove(manifest.get("kontakt_email")):
        radky.append(f'<meta name="simtegen-kontakt" content="{_atr(_jednoradkove(manifest["kontakt_email"]))}">')
    radky.append('<meta property="og:locale" content="cs_CZ">')
    if nazev:
        radky.append(f'<meta property="og:title" content="{_atr(nazev)}">')
    if popis:
        radky.append(f'<meta property="og:description" content="{_atr(popis)}">')
    velky = bool(url and sdileci_obrazek(manifest))
    if url:
        radky.append(f'<meta property="og:url" content="{url}/">')
        if velky:
            sirka, vyska = SDILENI_ROZMER
            radky += [f'<meta property="og:image" content="{url}/{sdileci_obrazek(manifest)}">',
                      f'<meta property="og:image:width" content="{sirka}">',
                      f'<meta property="og:image:height" content="{vyska}">']
            if nazev:
                radky.append(f'<meta property="og:image:alt" content="{_atr(nazev)}">')
        elif "aplikace" in manifest:
            radky.append(f'<meta property="og:image" content="{url}/{OBRAZEK}">')
    # The large card only for the share picture (1200 × 630, made for it);
    # "summary" for the square icon, which the large card would crop into a
    # strip.
    radky.append(f'<meta name="twitter:card" content="{"summary_large_image" if velky else "summary"}">')
    if video_webu(manifest):
        radky.append(f'<meta name="simtegen-video" content="{" ".join(video_webu(manifest))}">')
    if dil(manifest):
        radky.append(f'<meta name="simtegen-dil" content="{dil(manifest)}">')
    data = strukturovana_data(manifest, index_text)
    if data:
        radky.append(f'<script type="application/ld+json">{_json_ld(data)}</script>')
    radky.append(KONEC)
    return "\n  ".join(radky)


# ── One page per language ───────────────────────────────────────────────

def stranka_jazyka(jazyk: str) -> Path:
    return WEB / f"{jazyk}.html"


def stranky_jazyku(manifest: dict, index_text: str) -> list[str]:
    """The languages that get a page: one the product speaks and has a whole
    store entry in. Never the firm's own web (`firma`): its web/en.html is a
    page of its own, written by SimteGen."""
    if "firma" in manifest:
        return []
    m = _JAZYKY_META.search(index_text or "")
    mluvi = re.split(r"[\s,]+", m.group(1)) if m else []
    aplikace = manifest.get("aplikace") if isinstance(manifest.get("aplikace"), dict) else {}
    return [j for j in STRANKY_JAZYKU if j in mluvi and isinstance(aplikace.get(j), dict)
            and all(isinstance(aplikace[j].get(k), str) and aplikace[j][k].strip() for k in _POLE_STRANKY)]


def _hreflang(manifest: dict, jazyky: list[str]) -> list[str]:
    """The same list on the index and on every language page: a search
    engine believes the pair only when both sides say it."""
    url = adresa(manifest)
    if not url or not jazyky:
        return []
    return [f'<link rel="alternate" hreflang="{h}" href="{url}/{u}">'
            for h, u in (("cs", ""), *((j, j) for j in jazyky), ("x-default", jazyky[0]))]


def _cenik() -> dict:
    """web/cenik.json (SimteGen writes it from the approved prices), or {}."""
    try:
        cenik = json.loads(CENIK.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return cenik if isinstance(cenik, dict) else {}


def _polozka(polozky) -> dict | None:
    """The one price the product shows on its landing page: the recommended
    option. A variant is not offered everywhere, so none is named here."""
    for p in polozky if isinstance(polozky, list) else []:
        if isinstance(p, dict) and p.get("id") == "doporuceni" and isinstance(p.get("ceny"), dict):
            ceny = {m: str(c) for m, c in p["ceny"].items()
                    if m in ("EUR", "USD", "CZK") and re.fullmatch(r"\d+(?:\.\d{1,2})?", str(c))}
            return {**p, "ceny": ceny} if ceny else None
    return None


def _cena_slovy(ceny: dict[str, str], t: dict) -> tuple[str, str]:
    """(the main price, the sentence with the others). The euro is the main
    one; the others by country, as simtegen.js chooses them (vyberMenu)."""
    castky = {m: t["castka"](c, m) for m, c in ceny.items()}
    if set(castky) == {"EUR", "USD", "CZK"}:
        return castky["EUR"], t["cizi"].format(usd=castky["USD"], czk=castky["CZK"])
    # A list without one of the three: the same prices, no word on who pays
    # which — that rule holds only for the whole list.
    hlavni, *jine = [castky[m] for m in ("EUR", "USD", "CZK") if m in castky]
    return hlavni, t["jina"].format(cena=jine[0]) if jine else ""


def _den(hodnota) -> str | None:
    """A real day as RRRR-MM-DD, or None: a date nobody can read announces
    nothing, and it must not stop the page either."""
    try:
        return date.fromisoformat(hodnota).isoformat() if re.fullmatch(r"\d{4}-\d{2}-\d{2}", hodnota) else None
    except (TypeError, ValueError):
        return None


def _karta_ceny(cenik: dict, jazyk: str) -> list[str]:
    t, p = STRANKY_JAZYKU[jazyk], _polozka(cenik.get("polozky"))
    if not p:
        return []
    hlavni, ostatni = _cena_slovy(p["ceny"], t)
    jednotka = p.get("jednotka")
    jednotka = _jednoradkove(jednotka.get(jazyk)) if isinstance(jednotka, dict) else ""
    radky = [f'<span class="stitek">{_atr(t["cena"])}</span>', f'<strong class="titulek-cena">{_atr(hlavni)}</strong>']
    radky += [f"<p>{_atr(jednotka)}</p>"] if jednotka else []
    radky += [f'<p class="popisek">{_atr(ostatni)}</p>'] if ostatni else []
    # An approved rise waiting for its day: the terms promise it is announced,
    # and a page read without a script must not show the old price alone.
    zmena = cenik.get("zmena") if isinstance(cenik.get("zmena"), dict) else {}
    nova = _polozka(zmena.get("polozky"))
    od = _den(zmena.get("od"))
    if nova and od:
        castky = [t["castka"](nova["ceny"][m], m) for m in ("EUR", "USD", "CZK") if m in nova["ceny"]]
        radky.append("<p>" + _atr(t["zmena"].format(datum=t["datum"](od), cena=t["a"].join(castky))) + "</p>")
    dni = cenik.get("zkusebni_dni")
    dni = dni if type(dni) is int and dni > 0 else 0
    if dni:
        radky.append(f'<p>{_atr(t["zdarma"].format(dni=dni))}</p>')
    # The helper's limit belongs to the price list (the terms say so).
    ai = cenik.get("ai_limit") if isinstance(cenik.get("ai_limit"), dict) else {}
    if type(ai.get("mesic")) is int and ai["mesic"] > 0:
        veta = t["ai_zkusebni"] if dni and type(ai.get("zkusebni")) is int and ai["zkusebni"] > 0 else t["ai"]
        radky.append(f'<p class="popisek">{_atr(veta.format(mesic=ai["mesic"], zkusebni=ai.get("zkusebni")))}</p>')
    return ['<div class="karta vykres">', *(f"  {r}" for r in radky), "</div>"]


def _odstavce(text: str) -> list[str]:
    """The store's plain text as HTML: paragraphs, and its "• " lines as a
    list. Everything escaped — the text is text."""
    out: list[str] = []
    seznam = False
    for radek in text.replace("\r\n", "\n").split("\n"):
        radek = radek.strip()
        bod = radek[:1] in "•-–*" and radek[1:2] == " "
        if seznam and not bod:
            out.append("</ul>")
        if bod and not seznam:
            out.append("<ul>")
        seznam = bod
        if bod:
            out.append(f"  <li>{_atr(radek[2:].strip())}</li>")
        elif radek:
            out.append(f"<p>{_atr(radek)}</p>")
    return out + (["</ul>"] if seznam else [])


def _data_jazyka(manifest: dict, jazyk: str, cenik: dict) -> dict:
    """schema.org WebApplication of a language page: the page's own words and
    the price in every currency the list has."""
    t, a, url = STRANKY_JAZYKU[jazyk], manifest["aplikace"][jazyk], adresa(manifest)
    data: dict = {"@context": "https://schema.org", "@type": "WebApplication",
                  "name": _jednoradkove(a["nazev"]), "description": _jednoradkove(a["popis"])}
    if url:
        data["url"] = f"{url}/{jazyk}"
        data["image"] = f"{url}/{OBRAZEK}"
    data |= {"inLanguage": jazyk, "operatingSystem": "Web, Android"}
    if manifest["aplikace"].get("kategorie") == "BUSINESS":
        data["applicationCategory"] = "BusinessApplication"
    org = _provozovatel(manifest)
    if org:
        data["provider"] = org
    p = _polozka(cenik.get("polozky"))
    if p:
        nabidky = []
        for mena, castka in sorted(p["ceny"].items(), key=lambda x: ("EUR", "USD", "CZK").index(x[0])):
            nabidka: dict = {"@type": "Offer", "name": t["predplatne"], "price": castka, "priceCurrency": mena}
            if type(p.get("mesicu")) is int and p["mesicu"] > 0:
                nabidka["priceSpecification"] = {"@type": "UnitPriceSpecification", "price": castka,
                                                 "priceCurrency": mena, "billingDuration": f"P{p['mesicu']}M"}
            nabidky.append(nabidka)
        dni = cenik.get("zkusebni_dni")
        if type(dni) is int and dni > 0:
            nabidky.append({"@type": "Offer", "name": t["zkusebni"].format(dni=dni), "price": "0",
                            "priceCurrency": nabidky[0]["priceCurrency"]})
        data["offers"] = nabidky
    return data


def html_jazyka(manifest: dict, jazyk: str, jazyky: list[str], cenik: dict, *, stranky: set[str]) -> str:
    """The whole page of one language. Its head tags stand between the block's
    marks like the index's, so the checkers' network scans read past the
    canonical link and nothing else (bez_bloku). <meta name=
    "simtegen-jazyk-stranky"> tells web/simtegen.js that the page is written
    in one language: it keeps that one, counts the visit (the app the visitor
    opens from here does not count it again) and hands the link's label on.
    `stranky`: the product's documents that exist — the host answers a missing
    one with the app and 200, so a link to it would look alive."""
    t, a, url = STRANKY_JAZYKU[jazyk], manifest["aplikace"][jazyk], adresa(manifest)
    nazev, popis, veta = (_jednoradkove(a[k]) for k in ("nazev", "popis", "hlavni_veta"))
    znacka = _jednoradkove(manifest["aplikace"].get("kratky_nazev")) or nazev.split(":")[0].strip()
    hlava = [ZACATEK, f'<meta name="description" content="{_atr(popis)}">']
    if url:
        hlava.append(f'<link rel="canonical" href="{url}/{jazyk}">')
    hlava += ['<meta property="og:type" content="website">', *_hreflang(manifest, jazyky)]
    if _jednoradkove(manifest.get("kontakt_email")):
        hlava.append(f'<meta name="simtegen-kontakt" content="{_atr(_jednoradkove(manifest["kontakt_email"]))}">')
    hlava += [f'<meta property="og:locale" content="{t["locale"]}">',
              f'<meta property="og:title" content="{_atr(nazev)}">',
              f'<meta property="og:description" content="{_atr(veta)}{"" if veta[-1] in ".!?…" else "."} {_atr(popis)}">']
    if url:
        # The icon, not sdileci_obrazek: that picture's words are Czech.
        hlava += [f'<meta property="og:url" content="{url}/{jazyk}">',
                  f'<meta property="og:image" content="{url}/{OBRAZEK}">']
    hlava.append('<meta name="twitter:card" content="summary">')
    if dil(manifest):
        hlava.append(f'<meta name="simtegen-dil" content="{dil(manifest)}">')
    hlava += [f'<script type="application/ld+json">{_json_ld(_data_jazyka(manifest, jazyk, cenik))}</script>', KONEC]
    # A product without a policy in this language (the template without
    # accounts) links its Czech one: better than none at all.
    zasady, podminky = t["zasady"], t["podminky"]
    zasady = next((f'<a href="{c}">{zasady[0]}</a>' for c in (zasady[1], "zasady.html") if c in stranky), "")
    paticka = [f'<a href="napoveda.html?jazyk={jazyk}">{t["napoveda"]}</a>'] if "napoveda.html" in stranky else []
    paticka += [f'<a href="{podminky[1]}">{podminky[0]}</a>'] if podminky[1] in stranky else []
    paticka += ['<a href="/?jazyk=cs" lang="cs" hreflang="cs" data-do-aplikace>Čeština</a>']
    paticka += [f'<a href="/{j}" lang="{j}" hreflang="{j}">{STRANKY_JAZYKU[j]["jmeno"]}</a>' for j in jazyky if j != jazyk]
    paticka.append(f'<button type="button" class="nahlasit-chybu odkaz">{t["nahlasit"]}</button>')

    def bloky(radky: list[str], odsazeni: int) -> str:
        return ("\n" + " " * odsazeni).join(radky)

    return f"""<!doctype html>
{_NASE_STRANKA}
<html lang="{jazyk}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <meta name="application-name" content="{_atr(znacka)}">
  <meta name="simtegen-jazyk-stranky" content="{jazyk}">
  <title>{_atr(nazev)}</title>
  <link rel="icon" type="image/png" sizes="192x192" href="ikona-192.png">
  <link rel="stylesheet" href="styl.css">
  <link rel="stylesheet" href="produkt.css">
  {bloky(hlava, 2)}
</head>
<body>
  <script src="simtegen.js"></script>
  <div class="appka">
    <header class="hlavicka">
      <h1>{_atr(znacka)}</h1>
      <button type="button" class="nahlasit-chybu jen-telefon" aria-label="{t["nahlasit"]}">
        <svg aria-hidden="true"><use href="ikony.svg#nahlasit-chybu"/></svg>
      </button>
    </header>
    <main class="obsah">
      <div class="dva-sloupce">
        <div class="sloupec">
          <h2 class="titulek-velky">{_atr(veta)}</h2>
          <p>{_atr(popis)}</p>
          <a class="tlacitko plne" href="/?jazyk={jazyk}&amp;utm_source={ZDROJ_STRANKY.format(jazyk=jazyk)}" data-do-aplikace>{t["otevrit"]}</a>
          <p class="popisek">{zasady}</p>
          {bloky(_karta_ceny(cenik, jazyk), 10)}
        </div>
        <section class="sloupec">
          <h2 class="sekce-titulek">{t["co_dela"]}</h2>
          <div class="karta">
            {bloky(_odstavce(a["dlouhy_popis"]), 12)}
          </div>
        </section>
      </div>
    </main>
    <footer class="paticka">
      {bloky(paticka, 6)}
    </footer>
  </div>
</body>
</html>
"""


def nase_stranka(cesta: Path) -> bool:
    """A language page this script wrote — never a product's own file that
    happens to have the name, nor another page wearing the stamp: only what
    zkontroluj() compares with the generator's output."""
    if cesta not in {stranka_jazyka(j) for j in STRANKY_JAZYKU}:
        return False
    try:
        return _NASE_STRANKA in cesta.read_text(encoding="utf-8", errors="replace")[:600]
    except OSError:
        return False


def index_s_blokem(text: str, manifest: dict) -> str | None:
    """index.html with the current block. None when it cannot be placed: no
    </head>, or half a block (a start without an end, or the reverse) — a
    hand edit whose end nobody can guess without eating product content."""
    novy = blok(manifest, text)
    m = _BLOK.search(text)
    if m:
        return text[:m.start()] + novy + text[m.end():]
    if "<!-- SEO:" in text or KONEC in text or "</head>" not in text:
        return None
    return text.replace("</head>", f"  {novy}\n</head>", 1)


def bez_bloku(text: str) -> str:
    """index.html with the block's lines blanked (line numbers kept). For
    the checkers' network scans: the canonical <link href="https://…"> is
    not a request, and the block is proven equal to the generator here."""
    return _BLOK.sub(lambda m: "\n" * m.group(0).count("\n"), text, count=1)


def robots(manifest: dict) -> str:
    url = adresa(manifest)
    radky = [f"# {HLAVICKA}", "User-agent: *", "Allow: /",
             # The API answers people with accounts, not crawlers.
             "Disallow: /api/"]
    if url:
        radky += ["", f"Sitemap: {url}/sitemap.xml"]
    return "\n".join(radky) + "\n"


def sitemap(manifest: dict, jazyky: list[str] | tuple[str, ...] = ()) -> str | None:
    """None without an address: the sitemap protocol wants absolute URLs.
    No lastmod — the output must not depend on when it was generated.
    `jazyky`: the languages with a page of their own, by the address the
    host serves them at (/en, not /en.html, which it redirects)."""
    url = adresa(manifest)
    if not url:
        return None
    stranky = ["", *jazyky] + [jmeno for jmeno in PRAVNI if (WEB / jmeno).exists()]
    radky = ['<?xml version="1.0" encoding="UTF-8"?>', f"<!-- {HLAVICKA} -->",
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    radky += [f"  <url><loc>{url}/{jmeno}</loc></url>" for jmeno in stranky]
    radky.append("</urlset>")
    return "\n".join(radky) + "\n"


def vystupy(manifest: dict) -> dict[Path, str | None]:
    """Whole generated files; None = must not exist. A language page of ours
    whose language is off goes; a file of the product's own with that name is
    none of this module's business while the language is off. A stamped page
    is always judged here, `firma` or not: the checkers read past its block on
    the strength of the stamp (nase_stranka)."""
    text = INDEX.read_text(encoding="utf-8") if INDEX.exists() else ""
    jazyky = stranky_jazyku(manifest, text)
    out: dict[Path, str | None] = {ROBOTS: robots(manifest), SITEMAP: sitemap(manifest, jazyky)}
    # Read from the source, not the drawn page: the order the generators run
    # in must not matter for it.
    stranky = {jmeno for jmeno in PRAVNI if (WEB / jmeno).exists()} - {"napoveda.html"}
    stranky |= {"napoveda.html"} if NAPOVEDA.exists() else set()
    cenik = _cenik()
    for j in STRANKY_JAZYKU:
        if j in jazyky:
            out[stranka_jazyka(j)] = html_jazyka(manifest, j, jazyky, cenik, stranky=stranky)
        elif nase_stranka(stranka_jazyka(j)):
            out[stranka_jazyka(j)] = None
    return out


def _cizi(cesta: Path) -> bool:
    """A page of the product's own where a language page belongs."""
    return cesta.exists() and cesta in {stranka_jazyka(j) for j in STRANKY_JAZYKU} and not nase_stranka(cesta)


def vykresli(manifest: dict) -> list[str]:
    """Write every output. Returns the paths written or removed."""
    zapsano = []
    for cesta, obsah in vystupy(manifest).items():
        if obsah is None:
            if cesta.exists():
                cesta.unlink()
                zapsano.append(str(cesta))
            continue
        if _cizi(cesta):
            continue  # zkontroluj() says it; the product's page is not ours to overwrite
        cesta.parent.mkdir(parents=True, exist_ok=True)
        if not cesta.exists() or cesta.read_text(encoding="utf-8") != obsah:
            cesta.write_text(obsah, encoding="utf-8", newline="\n")
            zapsano.append(str(cesta))
    if INDEX.exists():
        puvodni = INDEX.read_text(encoding="utf-8")
        novy = index_s_blokem(puvodni, manifest)
        if novy is None:
            raise SystemExit("web/index.html: blok SEO nejde umístit — chybí </head>, nebo je blok rozbitý "
                             f"(„{ZACATEK[:12]}…“ bez „{KONEC}“ nebo naopak). Oprav značky ručně a spusť znovu.")
        if novy != puvodni:
            INDEX.write_text(novy, encoding="utf-8", newline="\n")
            zapsano.append(str(INDEX))
    return zapsano


def zkontroluj(manifest: dict) -> list[str]:
    """CI: the block and both files equal the generator, nothing outside
    the block duplicates its tags."""
    chyby = _chyby_konfigurace(manifest) + _chyby_obrazku(manifest) + _chyby_videa(manifest)
    oprava = "spusť `python vykresli_seo.py` (generuje se z manifestu, ručně se needituje)"
    if INDEX.exists():
        text = INDEX.read_text(encoding="utf-8").replace("\r\n", "\n")
        ocekavany = index_s_blokem(text, manifest)
        if ocekavany is None:
            chyby.append("web/index.html: blok SEO nejde umístit — chybí </head>, nebo je blok rozbitý "
                         f"(začátek bez „{KONEC}“ nebo naopak).")
        elif ocekavany != text:
            chyby.append(f"web/index.html: blok SEO chybí nebo neodpovídá manifestu — {oprava}.")
        cizi = _VLASTNI.search(_BLOK.sub("", text, count=1))
        if cizi:
            chyby.append(f"web/index.html: {cizi.group(0)[:70]} mimo blok SEO — smaž ho; popis patří "
                         "do manifestu (popis), zbytek dělá generátor.")
    for cesta, obsah in vystupy(manifest).items():
        if obsah is None:
            if cesta.exists():
                duvod = ("bez adresy produktu v manifestu" if cesta == SITEMAP
                         else "bez zapnutého jazyka a jeho záznamu v obchodě (aplikace v manifestu)")
                chyby.append(f"{cesta.as_posix()} {duvod} nemá být — {oprava}.")
        elif _cizi(cesta):
            chyby.append(f"{cesta.as_posix()} je jméno stránky, kterou generuje vykresli_seo.py z manifestu "
                         "— vlastní stránku přejmenuj.")
        elif not cesta.exists() or cesta.read_text(encoding="utf-8").replace("\r\n", "\n") != obsah:
            chyby.append(f"{cesta.as_posix()} neodpovídá manifestu — {oprava}.")
    return chyby


def main() -> int:
    if not MANIFEST.exists():
        print("CHYBA: chybí data-manifest.json.")
        return 1
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for chyba in _chyby_konfigurace(manifest):
        print("Pozor (SEO):", chyba)
    zapsano = vykresli(manifest)
    print("SEO vykresleno:", ", ".join(zapsano) if zapsano else "beze změny")
    if not adresa(manifest):
        print("Pozor: v manifestu chybí adresa produktu — kanonický odkaz, og:url, obrázek náhledu "
              "a sitemap.xml se vynechaly (adresu doplní SimteGen).")
    if not _popis(manifest):
        print("Pozor: v manifestu chybí popis — vyhledávač i náhled odkazu si vezmou cokoli ze stránky.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
