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

`zkontroluj(manifest)` is what CI runs (via kontrola_manifestu.py): the
block and both files must equal what this script writes — a hand-edited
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
    provozovatel = _jednoradkove(manifest.get("provozovatel"))
    if provozovatel:
        org: dict = {"@type": "Organization", "name": provozovatel}
        if _jednoradkove(manifest.get("ico")):
            org["identifier"] = {"@type": "PropertyValue", "propertyID": "IČO",
                                 "value": _jednoradkove(manifest["ico"])}
        if _jednoradkove(manifest.get("sidlo")):
            org["address"] = _jednoradkove(manifest["sidlo"])
        if _jednoradkove(manifest.get("kontakt_email")):
            org["email"] = _jednoradkove(manifest["kontakt_email"])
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


def sitemap(manifest: dict) -> str | None:
    """None without an address: the sitemap protocol wants absolute URLs.
    No lastmod — the output must not depend on when it was generated."""
    url = adresa(manifest)
    if not url:
        return None
    stranky = [""] + [jmeno for jmeno in PRAVNI if (WEB / jmeno).exists()]
    radky = ['<?xml version="1.0" encoding="UTF-8"?>', f"<!-- {HLAVICKA} -->",
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    radky += [f"  <url><loc>{url}/{jmeno}</loc></url>" for jmeno in stranky]
    radky.append("</urlset>")
    return "\n".join(radky) + "\n"


def vystupy(manifest: dict) -> dict[Path, str | None]:
    """Whole generated files; None = must not exist."""
    return {ROBOTS: robots(manifest), SITEMAP: sitemap(manifest)}


def vykresli(manifest: dict) -> list[str]:
    """Write every output. Returns the paths written or removed."""
    zapsano = []
    for cesta, obsah in vystupy(manifest).items():
        if obsah is None:
            if cesta.exists():
                cesta.unlink()
                zapsano.append(str(cesta))
            continue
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
                chyby.append(f"{cesta.as_posix()} bez adresy produktu v manifestu nemá být — {oprava}.")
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
