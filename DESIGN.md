# Design produktu — návrhový systém v5 „Dílna“

Závazné pro stavitele i recenzenta. Tenhle soubor a `web/styl.css`,
`web/simtegen.js` a písma ve `web/pismo/` jsou **infrastruktura šablony**:
stavitel je při každé stavbě přepíše aktuální verzí, v produktu se
neupravují. Produkt mění jen `web/produkt.css` (svou barvu) a vlastní
obrazovky.

Proč v4: v3 („Papír a výkres“) appky ztišila a zpřehlednila, ale majitel
je popsal jako mrtvé, šedé, hranaté a laciné — a jednu od druhé nešlo
poznat. v4 nechává, co fungovalo (papír a inkoust, logo „Díl“, málo slov,
dva typy obrazovek, výkres), a mění povrch: zaoblené plochy s měkkým
stínem, nadpisy vlastním písmem, **hlavní akce v barvě produktu** a pohyb
vzatý z animace loga.

Proč v5: povrch se nemění, na obrazovce je toho míň. Majitel schválil osm
pravidel jednoduchosti a k nim limity; šablona na ně má hotové prvky (Účet
jako rozcestník, „Další údaje“, pruhy na jeden řádek). Názvy tříd se
nezměnily — starší appka dostane novou verzi obnovou šablony bez zásahu do
svých stránek, její obrazovky převede příští stavba.

## Jednoduchost — osm pravidel

Když váháš, jestli prvek přidat, nepřidávej ho. Každá obrazovka má jednu
věc, kvůli které existuje — ta je největší a první; všechno ostatní ustoupí.

1. Obrazovka má jeden úkol, jedno hlavní tlačítko a nejvýš dvě vedlejší.
2. Formulář ukáže jen to nutné, zbytek je pod „Další údaje“.
3. Běžný případ na jedno klepnutí, vypisují se jen výjimky.
4. Aplikace předvyplní, co už ví, ale nikdy netvrdí, že je něco
   zkontrolované: nic není předem „v pořádku“ a tlačítko řekne, co uloží.
5. Co hoří, je poznat na první pohled. Běžný stav se nevypisuje.
6. Účet je krátký rozcestník: Firma, Předplatné, Nastavení, Pomoc.
7. Co se se záznamem dělá zřídka (tisk, export, smazání záznamu), je
   o klepnutí dál.
8. Nový člověk se dostane k prvnímu výsledku bez čtení návodu.

Platí pro obrazovky, které stavba zakládá nebo přestavuje. Oprava,
rozšíření, pokus, údržba a podnět je drží jen u toho, co přidávají.

Měří se na telefonu (390 × 844) na každé obrazovce. Překročení vidí
recenzent i majitel a za to, co přes limit přidá, smí firma stavbu vrátit:

| Co | Nejvýš |
|---|---|
| vedlejší tlačítka na obrazovce / tlačítka v jednom řádku seznamu | 2 / 1 |
| pole formuláře vidět najednou | 5 |
| slova aplikace (data zákazníka se nepočítají) | 50 |
| délka obrazovky bez delších seznamů zákazníka | 2 výšky telefonu |
| stejný popisek stavu v řádcích seznamu | 4× |
| pruhy nahoře | 8 % výšky |

Počítá se, co je vidět bez klepnutí. Schovat jde to, co většina zákazníků
nepotřebuje; hlavní úkol, chyba a povinné pole pod klepnutí nepatří.
Právní texty, souhlasy, text objednávkového tlačítka, odstoupení, zásady,
stažení dat a smazání účtu se nezkracují ani nepřepisují. Stažení dat
a smazání účtu jsou vidět přímo na Účtu a souhlasy přímo u objednávkového
tlačítka; o klepnutí dál smí být jen celá objednávka.

### Další údaje

```html
<details class="dalsi-udaje">
  <summary>Další údaje<svg class="ikonka" aria-hidden="true"><use href="ikony.svg#rozbalit"/></svg></summary>
  <div class="pole"><label for="vyrobce">Výrobce</label><input id="vyrobce" name="vyrobce"></div>
</details>
```

Stejný prvek s nápisem „Více“ schová akce, které se dělají zřídka. Povinné
pole (`required`) dovnitř nedávej; kdyby v něm přesto byla chyba, vrácený
koncept nebo platba, `simtegen.js` ho otevře. Při úpravě záznamu, který
v něm něco vyplněného má, ho otevři (`open`).

### Účet

Čtyři řádky v tomhle pořadí, každý otevře svůj obsah. Vzor je
v `web/index.html` šablony s pamětí:

```html
<div class="rozcestnik">
  <details class="rozcestnik-radek">
    <summary class="radek"><span class="hlavni"><strong>Firma</strong><span>Doplňte název a telefon</span></span>
      <svg class="ikonka" aria-hidden="true"><use href="ikony.svg#rozbalit"/></svg></summary>
    <div class="rozcestnik-obsah"> pole a jedno tlačítko </div>
  </details>
  …
</div>
<div class="ucet-odkazy"> Odhlásit se · Stáhnout moje data · Smazat účet a všechna data </div>
```

| Řádek | Uvnitř |
|---|---|
| Firma | název, telefon a e-mail, které jdou na výstup produktu |
| Předplatné | stav, cena, objednávka nebo nákup v Google Play, souhlasy beze změny slov |
| Nastavení | jazyk, nastavení produktu, přidat na plochu, odhlásit na všech zařízeních |
| Pomoc | napište nám, kontakt a nahlášení obsahu, doporučit kolegovi |

- Pod názvem řádku je jedna krátká věc, kterou stojí za to vědět bez
  otevření („Zkušební období, zbývá 12 dní“, „Máte odpověď“). Po vypršení
  předplatného je řádek Předplatné otevřený.
- **Odhlášení, stažení dat a smazání účtu zůstávají přímo na Účtu** jako
  malé odkazy (`.ucet-odkazy`), ne uvnitř řádku.
- Karta „Odstoupení od smlouvy“ se ukáže sama pod řádky, dokud od smlouvy
  odstoupit jde (`simtegen.js`, řídí se `#predplatne-karta` uvnitř
  `.rozcestnik`). Neschovávej ji.
- Data produktu (ceník práce, šablony, sklad) nejsou nastavení účtu: když
  se používají často, mají vlastní obrazovku.

## Text — málo slov (měří se, nad limit stavba neprojde)

Majitel appky v3 popsal jako „strašně přetextované a složité“. Aplikace
mluví tlačítky, nadpisy a daty, ne odstavci. `vizualni_kontrola.py` počítá
vysvětlující text (`p`, `small`, `.napoveda`, `.popis`, `figcaption`) na
každé obrazovce:

- **Jedna vysvětlující věta nejvýš 20 slov**, na obrazovce **nejvýš 50
  slov** vysvětlování dohromady. Data (seznamy, řádky, výkres) se nepočítají.
- **Pod nadpisem sekce žádný odstavec**, co vysvětluje, k čemu sekce je.
  Nadpis „Předplatné“ s datem konce stačí; „Předplatné odemyká…“ ne.
- **Prázdný stav jednou krátkou větou** a tlačítkem („Zatím žádné zakázky.“
  + „Nová zakázka“), ne návodem.
- **Úvodní stránka** (nepřihlášený): nadpis, jedna věta pod ním, obrázek nebo
  výkres, nejvýš tři přednosti po jednom řádku (bez podřádků), jedna cena —
  jen ta, kterou jde koupit (tarif „zatím nejde“ se nezobrazuje), zkušební
  doba jednou větou, „Vyzkoušet ukázku“ a přihlášení. Nic dalšího.
  Film produktu (když ho SimteGen dodá, `video_webu` v manifestu) vloží
  `simtegen.js` sám pod větu pod nadpisem (`#uvod-podtitulek`); jiné místo
  = prázdný prvek `data-video-produktu`. Přehrávač ani `<video>` do stránky
  nepiš.
- **Patička** jen na úvodu a v Účtu: právní odkazy jedním řádkem drobného
  písma (zásady, podmínky, smlouva, odstoupení) a „Nahlásit chybu“. Ne
  v každé obrazovce, ne jako seznam pod sebou, ne přepínač jazyka.
- **Spodní menu až po přihlášení** — nepřihlášenému nemá co ukázat.
- Název tarifu bez firmy a produktu („Standard“, ne „SimteGen Kusovník -
  Standard“); popis tarifu nejvýš jeden řádek.

## Podpis firmy (co má každá appka)

Podle těchhle věcí zákazník pozná appku od SimteGenu. Všechny dělá
`styl.css` a `simtegen.js` — ty je jen používáš správnými třídami.

1. **Úvodní obrazovka s logem** při každém startu — dělá ji
   `web/simtegen.js`, stránka ho jen načte (viz Kostra). Logo „Díl“ se při
   prvním otevření poskládá animací; kulatý díl v něm má barvu produktu.
   Značku jinde v appce dává jen třída `.znacka-ctverec` (a hlavička ji na
   telefonu kreslí sama před názvem) — nikdy ji nekresli vlastním obrázkem.
2. **Výkus a díl.** Nejdůležitější karta obrazovky (`.karta.vykres`) má
   vykousnutý pravý horní roh a v něm kulatý díl v barvě produktu — blok
   a díl z loga ve velikosti karty. Jedna taková karta na obrazovku, nahoře.
   První řádek karty si místo u výkusu nechá sám.
3. **Tlačítko s ikonou v podkladu.** Hlavní akce (`.tlacitko`) je v barvě
   produktu a pod nápisem má velkou, slabou, pootočenou ikonu té akce,
   oříznutou pravým okrajem. Bez vlastní ikony je to šipka; s ikonou ze sady
   (`<svg><use href="ikony.svg#pridat"/></svg>` uvnitř tlačítka) je to ona.
   Při stisku tlačítko povolí a ikona povyroste. **Jedna hlavní akce na
   obrazovku**; všechno ostatní je `.tlacitko.vedlejsi` (bílá plocha, ikona
   zůstává malá vedle slova).
4. **Kóta místo ukazatele.** Kolik z kolika (zkušební dny, zaplněný sklad,
   hotové kusy) ukazuje `.stupnice`: tenká čára mezi dvěma ryskami, změřená
   část v barvě produktu s bodem na konci, čísla v mono. Žádný vlastní
   „progress bar“.
5. **Výkres.** Co jde nakreslit, appka kreslí jako technický výkres s kótami
   (`.platno`, viz Nástroj) — i na úvodní stránce.
6. **Pohyb z loga.** Malé pohyby jsou kousky animace loga, žádné jiné
   nevymýšlej: díl karty vyjede z výkusu, když se obrazovka otevře; hotovou
   věc potvrdí `.toast` s dílem, od kterého se rozběhne vlna; čekání bez
   tvaru ukáže `SimteGen.sklada()` — blok, který se skládá z modulů.
7. **Díl s číslem.** Každá appka je díl jedné sady: řádek výrobce
   („Pneusklad je díl 01 od SimteGen“) dá `simtegen.js` do
   `<div data-vyrobce></div>` — v produktu s účty na obrazovku Účet, jinde
   do patičky. Číslo přiděluje firma: SimteGen ho zapíše do manifestu
   (`dil`) a `vykresli_seo.py` z něj udělá `<meta name="simtegen-dil">`.
   Bez něj řádek číslo vynechá. Nikdy si ho nevymýšlej a `dil` ani tu
   značku sám nepiš.

K tomu základ, který drží všechno pohromadě:

- **Papír a inkoust.** Teplý papír (bez teček — ty patří jen úvodní
  obrazovce a grafice v obchodě), černý inkoust; plochy jsou bílé listy se
  zaoblenými rohy a měkkým stínem.
- **Písmo.** Nadpisy (`h1`–`h3`, `.sekce-titulek`, velké číslo) Bricolage
  Grotesque, všechno ostatní Schibsted Grotesk — normální věty, malá
  písmena. **Plex Mono jen na to, co se měří nebo kóduje:** `205/55 R16`,
  `A-12`, `600 × 720`, čas v deníku. Nikdy na věty, nikdy velkými písmeny.
- **Barva produktu** nese hlavní akci, díl na kartě, aktivní položku menu,
  kótu, „Dnes“, vybraný díl a kóty na výkresu; její světlý odstín
  (`--barva-produktu-svetla`) je plocha hlavičky na telefonu a hlavní karty.
  Text v barvě produktu piš jen proměnnou `--barva-produktu-text` (je
  ztmavená, aby se dala číst i na světlém odstínu). Jinou plochu barvou
  produktu nevybarvuj — čím víc jí je, tím míň říká, kde je hlavní akce.

## Téma produktu (co má každá appka jiné)

- Barva v `web/produkt.css` podle tématu (pneuservis rumělka, truhlář
  jedle …), světlá a v `@media (prefers-color-scheme: dark)` tmavá, obě
  s kontrastem na svém papíře ≥ 4.5:1 — CI to spočítá (soubor bez tmavé
  barvy neprojde: tmavý papír by ukázal tu světlou). Stejný kontrast
  pak drží bílý text na hlavním tlačítku; světlý odstín a barvu textu si
  `styl.css` z té jedné hodnoty odvodí sám.
- Slovník a jednotky oboru (rozměry, kódy míst, čísla zakázek),
  piktogram tématu v ikoně aplikace.
- Detail, který **nese informaci**: výkres s kótami, stupnice s čísly,
  rozpad podle druhu, týdenní pás, deník posledních pohybů. Ne ozdoby,
  ne vymyšlené statistiky.

## Dva typy obrazovek

Ve specifikaci má každá obrazovka svůj typ. Většina produktů má oba:
přehled zakázek a nástroj, ve kterém se zakázka skládá.

### Přehled (seznam, stav, číslo)

- Nahoře nadpis obrazovky; když je na ní číslo, na kterém opravdu záleží
  (počet dnešních zakázek, částka k úhradě), smí být velké
  (`.cislo-obri`). Není-li takové číslo, obrazovka žádné nemá — číslo
  pro ozdobu je chyba.
- Obsah v **1–3 sekcích** s nadpisem (`.sekce-titulek`, obyčejná slova,
  bez čísel „01 —“).
- Seznam ukazuje 3–5 nejbližších položek a odkaz „Vše →“, ne všechno.

### Nástroj (výkres přes celou plochu)

Pro obrazovku, kde zákazník něco skládá nebo upravuje a výsledek je
vidět: stěna kuchyně ze skříněk, rozložení regálů, plán místnosti.
Konkurence tohle umí a zákazník to od nástroje čeká — „naskládat to
rychle a ukázat zákazníkovi jinak než na papíře“.

```html
<section class="obrazovka nastroj" id="stena">
  <div class="nastroj-lista">
    <a class="zpet" href="#zakazka">Zakázka</a>
    <h2>Novákovi · stěna A</h2>
    <span class="rozmer">300 cm</span>
    <button type="button" class="nahlasit-chybu jen-telefon" aria-label="Nahlásit chybu"><svg …/></button>
  </div>
  <div class="platno">
    <svg viewBox="0 0 340 260" role="img" aria-label="Pohled na stěnu A">
      <rect class="stena" …/>
      <g class="dil vybrany" data-id="…"><rect …/></g>      <!-- skříňka -->
      <path class="detail" …/>                               <!-- úchytky, dvířka -->
      <rect class="otvor" …/>                                <!-- okno, dveře -->
      <g class="kota"><line …/><text …>60</text></g>        <!-- rozměr -->
    </svg>
  </div>
  <div class="nastroje" role="toolbar" aria-label="Nástroje">
    <button type="button" class="nastroj-tlacitko" aria-pressed="true"><svg …/>Skříňka</button>
    … 3–5 nástrojů …
  </div>
  <aside class="vlastnosti" aria-label="Vybraná skříňka"> pole, .barvy </aside>
  <div class="lista-dole"><button class="tlacitko">Ukázat zákazníkovi</button></div>
</section>
```

- **Výkres je obsah obrazovky.** Žádné karty, sekce ani čísla kolem něj.
- **Jednotky výkresu:** 1 = 1 cm, výkres široký 300–400 jednotek (delší
  sestavu rozděl po stěnách) — pak je text kót (`.kota text`, 13) na
  telefonu čitelný. Čáry drží tloušťku při každém zvětšení samy.
- **Kóty v barvě produktu** u každého dílu a celkový rozměr stěny.
- **Barva materiálu**, kterou zákazník vybírá, jsou data: JS ji nastaví
  na dílu jako proměnnou (`el.style.setProperty("--barva-dilu", hodnota)`),
  vzorník je `.barvy` s tlačítkem na barvu a `aria-label` s jejím názvem.
  Barvy zapsané v HTML CI odmítne.
- **Nástroje** (`.nastroje`): 3–5, ikona a slovo, aktivní má
  `aria-pressed="true"`. Klepnutí na díl ho vybere (`.vybrany`) a ukáže
  `.vlastnosti` (rozměry, barva, smazat); bez výběru jsou `hidden`.
- **Předpřipravené díly:** přidání dílu nabízí hotové typy oboru
  (spodní skříňka 60, horní 60, vysoká …), ne prázdný obdélník.
- **Hlavní akce** dotahuje práci k zákazníkovi: „Ukázat zákazníkovi“
  (náhled přes celou obrazovku bez nástrojů), „Uložit“.
- Na telefonu se menu i hlavička schovají (výkres potřebuje výšku), proto
  `.nastroj-lista` nese cestu zpět (`.zpet`) i `.nahlasit-chybu`. Na
  tabletu a notebooku je výkres vlevo a vlastnosti s hlavní akcí vpravo.

## Přehlednost

- **Jedna hlavní akce na obrazovku** (tlačítko v barvě produktu,
  `.tlacitko`). Další akce jsou vedlejší (`.tlacitko.vedlejsi`) nebo
  odkazy — nejvýš dvě vedlejší vedle hlavní. Víc akcí = rozdělit
  obrazovku nebo schovat do „Více“. CI počítá hlavní tlačítka na celé
  obrazovce, ne jen na tom, co je vidět.
- Text nejméně 13 px (třídy systému to drží samy; vlastní menší písmo
  CI odmítne).
- Nadpis obrazovky, pak obsah — žádný štítek nad nadpisem, žádná
  ozdobná linka navíc.

## Kostra (každá stránka aplikace)

```html
<head>
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <meta name="application-name" content="Název produktu">
  <meta name="simtegen-verze" content="1.0">
  <link rel="stylesheet" href="styl.css">
  <link rel="stylesheet" href="produkt.css">
</head>
<body>
  <script src="simtegen.js"></script>
  <div class="appka">
    <nav class="navigace" aria-label="Hlavní menu">
      <a class="znacka" href="/"><span class="znacka-ctverec"></span><span class="znacka-slovo">SimteGen</span></a>
      <a href="#prehled" aria-current="page"><svg …/>Přehled</a>
      … nejvýš 4 položky …
      <span class="mezera"></span>
      <button class="nahlasit-chybu"><svg …/>Nahlásit chybu</button>
      <span class="verze">V 1.0</span>
    </nav>
    <header class="hlavicka"><h1>Název produktu</h1> <button class="nahlasit-chybu jen-telefon" aria-label="Nahlásit chybu">…</button></header>
    <main class="obsah"> … obrazovky … </main>
  </div>
</body>
```

`styl.css` z toho sám udělá tři rozvržení:

| Šířka | Navigace | Obsah |
|---|---|---|
| telefon < 768 px | plovoucí pás dole, ikona a slovo (na nástroji schovaný); hlavička v světlém odstínu produktu se značkou | jeden sloupec, `.lista-dole` drží hlavní akci v dosahu palce, nad menu |
| tablet 768–1199 px | levý pruh s ikonou a slovem, dole Nahlásit chybu a verze | `.mrizka` o 12 sloupcích, třídy `.s4`–`.s8`; nástroj od 1000 px: výkres vlevo, vlastnosti vpravo |
| notebook ≥ 1200 px | boční menu s ikonou, textem a značkou | totéž, obsah do 1200 px; `.dva-sloupce` se skládá samo |

Na žádné šířce nic nepřetéká vodorovně; tabulky jsou v `.tabulka-obal`.

## Komponenty (`web/styl.css`)

| Třída | K čemu |
|---|---|
| `.sekce-titulek` | nadpis sekce obyčejnými slovy s odkazem vpravo („Vše →“) |
| `.stitek` | krátký popisek nad hodnotou („Přihlášeni jako“) |
| `.karta`, `.karta.vykres` | bílý list; `.vykres` je hlavní karta obrazovky — světlý odstín produktu, výkus a díl v rohu (jedna na obrazovku) |
| `.cislo-obri`, `.cislo-radek` | velké číslo a popis vedle něj — jen když číslo nese informaci |
| `.nastroj`, `.nastroj-lista`, `.zpet` | obrazovka typu nástroj a její horní lišta |
| `.platno` + `<svg>` s `.stena`, `.dil`(`.vybrany`), `.detail`, `.otvor`, `.kota`, `.popis-dilu` | výkres přes celou plochu |
| `.nastroje` / `.nastroj-tlacitko` | lišta nástrojů pod výkresem |
| `.vlastnosti`, `.barvy` | vlastnosti vybraného dílu, vzorník barev (`--barva-dilu`) |
| `.stupnice` + `style="--hodnota: 80%"` s `.stupnice-rysky`, `.stupnice-plneni`, `.stupnice-popisky` | kóta: čára mezi ryskami, změřená část v barvě produktu, čísla v mono |
| `.segmenty` + `.legenda` | rozpad celku do 3 dílů ve stupních šedi s popisky |
| `.tyden` (`.dnes`, `.volno`, `.nula`) | 7 dní s počtem |
| `.seznam` / `.radek` (`.hlavni`, `.vpravo`, `.vpravo.dnes`) | seznam na telefonu |
| `.tabulka-obal` + `.tabulka` | tabulka na širších obrazovkách |
| `.kod`, `.rozmer`, `.ukazatel` | štítek kódu, mono rozměr, tečka v barvě produktu |
| `.denik` | krátký výpis událostí, čas v mono |
| `.tlacitko`, `.vedlejsi`, `.varovne`, `.ikona`, `.plne`, `.bez-sipky` | akce: hlavní v barvě produktu s ikonou v podkladu, ostatní tiché |
| `.pole`, `.volba` | formulář: popisek nad polem, zaoblené pole, zaškrtávátko |
| `.dalsi-udaje` | sbalené „Další údaje“ formuláře nebo „Více“ akcí (`<details>`) |
| `.rozcestnik`, `.rozcestnik-radek`, `.rozcestnik-obsah`, `.ucet-odkazy` | Účet: čtyři řádky, jejich obsah a malé odkazy pod nimi |
| `.prazdno`, `.kostra`, `.sg-sklada`, `.hlaska`, `.toast`, `.panel` | stavy a překryvy |
| `[data-vyrobce]` → `.sg-vyrobce` | řádek výrobce („… je díl 01 od SimteGen“), píše ho `simtegen.js`; číslo z `dil` v manifestu |
| `.jen-telefon`, `.jen-siroke` | ukázat jen na telefonu / jen na tabletu a výš |

Ikony: ze sady `web/ikony.svg` (viz Ikony níž).

## Ikony (`web/ikony.svg`)

Jedna sada pro všechny appky, aby stejná věc vypadala všude stejně (Nahlásit
chybu byla vlajka, bublina i trojúhelník). Mřížka 24, tah 1,8 s kulatými
konci a rohy, bez výplně, barva textu. Sada je infrastruktura šablony —
stavba ji obnoví, v produktu se neupravuje.

```html
<a href="#sklad"><svg aria-hidden="true"><use href="ikony.svg#sklad"/></svg>Sklad</a>
<button class="tlacitko vedlejsi" type="button"><svg class="ikonka" aria-hidden="true"><use href="ikony.svg#tisk"/></svg>Tisk</button>
<button class="tlacitko" type="button"><svg aria-hidden="true"><use href="ikony.svg#pridat"/></svg>Přidat zakázku</button>
```

V hlavním tlačítku (třetí řádek) se ikona sama stane velkou slabou vrstvou
pod nápisem — dej tam ikonu té akce (přidat, uložit = `hotovo`, tisk,
poslat = `sdilet`…), ne ozdobu.

`.ikonka` velikost písma vedle textu; navigace, lišta nástrojů a prázdný
stav (`.ikona-velka`) si ikony velikostí řídí samy. Ikona je vždy
`aria-hidden` — co tlačítko dělá, říká jeho text (nebo `aria-label`).

| Skupina | Ikony |
|---|---|
| Navigace | `prehled` (přehled, domů), `seznam` (seznam), `ucet` (účet), `nastaveni` (nastavení), `nahlasit-chybu` (nahlásit chybu), `napoveda` (nápověda), `odhlasit` (odhlásit), `menu` (menu), `vice` (další volby) |
| Akce | `pridat` (přidat), `upravit` (upravit), `smazat` (smazat), `hledat` (hledat), `filtr` (filtr), `zavrit` (zavřít), `hotovo` (hotovo, potvrzeno), `zpet` (zpět), `dalsi` (dál, otevřít), `sipka` (šipka, pokračovat), `rozbalit` (rozbalit), `obnovit` (obnovit, znovu), `vratit` (vrátit krok), `kopirovat` (kopírovat), `sdilet` (sdílet, doporučit), `stahnout` (stáhnout, export), `nahrat` (nahrát, import), `tisk` (tisk), `foto` (fotka) |
| Věci | `kalendar` (kalendář, termín), `hodiny` (čas), `sklad` (sklad, krabice), `zakazka` (zakázka), `dokument` (dokument), `penize` (platba, peníze), `graf` (čísla, graf), `telefon` (telefon), `email` (e-mail), `misto` (místo, adresa), `auto` (auto), `naradi` (nářadí, servis), `zamek` (zamčeno, soukromé), `oko` (zobrazit), `zakaznici` (zákazníci, lidé), `qr` (QR kód), `pneu` (kolo, pneumatika), `skrin` (skříň, korpus), `vrata` (vrata, brána) |
| Stavy | `varovani` (pozor), `info` (informace), `offline` (bez připojení) |

Co v sadě není (jiný předmět z oboru produktu), nakresli inline SVG stejným
stylem: `viewBox="0 0 24 24" fill="none" stroke="currentColor"
stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"`, rovné
čáry, oblouky a kruhy. Žádná emoji,
žádné ikonové fonty, žádné externí knihovny. CI odmítne odkaz na ikonu,
která v sadě není (`ikony.svg#neco`).

## Každá obrazovka má čtyři stavy

1. **Prázdný** (`.prazdno`) — co tu bude a jak začít; má tlačítko. Na
   nástroji: prázdná stěna s kótou celé délky a výzva „Přidejte první
   skříňku“.
2. **Načítání** (`.kostra`) — tvar budoucího obsahu, ne kolečko. Čekání,
   které tvar nemá (odesílá se, počítá se), ukáže `SimteGen.sklada()` —
   vrátí prvek, vlož ho vedle textu a po skončení odeber.
3. **Chyba** (`.hlaska.chyba`) — česky, co se stalo a co s tím.
4. **Úspěch** (`.toast` / `.hlaska.uspech`) — krátce potvrdí; toast nese
   díl v barvě produktu a vlnu od něj.

**První přihlášení** (produkt s účty): nový účet neotevře prázdnou obrazovku.
Prázdný stav hlavní obrazovky je **průvodce prvním spuštěním** — dva až čtyři
(nejlépe tři) kroky z oboru produktu, každý jednou větou a jedním tlačítkem:

```html
<ol class="pruvodce" data-pruvodce>
  <li data-krok="servis" aria-current="step">Vyplňte název servisu<button type="button" class="tlacitko">Vyplnit</button></li>
  <li data-krok="zakaznik">Přidejte prvního zákazníka<button type="button" class="tlacitko">Přidat</button></li>
  <li data-krok="sada">Uskladněte první sadu pneu<button type="button" class="tlacitko">Uskladnit</button></li>
</ol>
```

Které kroky jsou hotové, řekne produkt ze svých dat — `SimteGen.pruvodce(el,
["servis"])` — nic se neukládá v prohlížeči. Hotové se odškrtnou, aktuální je
zvýrazněný a jen jeho tlačítko je vidět (jedna hlavní akce — hlídá to už
`styl.css`, proto má první krok `aria-current="step"` rovnou v HTML); když jsou hotové
všechny, průvodce zmizí a ukáže se obsah. Pod průvodcem je
`<button type="button" class="tlacitko vedlejsi" data-ukazkova-data>
Naplnit ukázkovými daty</button>`. Nahrání dat z `play/ukazka.json`, pruh
„V účtu máte ukázková data“ a jejich odstranění jedním klepnutím obstará
`simtegen.js`; tlačítko je vidět, jen když to jde.

**Zkušební období** kreslí `simtegen.js` jako pruh nad obsahem (`.sg-pruh`,
nebo do `<div data-pruh-predplatneho>`): varovně posledních 7 dní, chybově
po vypršení — vždy s tlačítkem k platbě. Dřív se neukazuje; kolik dní zbývá,
napiš v Účtu na řádek Předplatné. Vlastní pruh ani odpočet jinde nepiš. Platbu otevře přes `window.ukaz(id obrazovky)` nebo
klikem na prvek s `data-platba`; v aplikaci z Google Play vede jen na nákup
přes Google Play.

## Tisk a PDF

Co si zákazník odnáší na papíře — výkres pro svého zákazníka, kusovník do
dílny, seznam k vydání — se tiskne tlačítkem, ne snímkem obrazovky.
„Uložit jako PDF“ je tentýž dialog. Vzhled tisku dělá `styl.css` sám
(bez menu a tlačítek, světle i z tmavého režimu, výkres přes šířku
stránky s barvami materiálů, nic se nedělí uprostřed řádku):

```html
<button type="button" class="tlacitko vedlejsi" data-tisk>Vytisknout</button>
<button type="button" class="tlacitko vedlejsi" data-tisk="#kusovnik">Vytisknout kusovník</button>
```

Bez hodnoty se tiskne obrazovka, s `#id` jen ten prvek (má mít vlastní
nadpis, co to je a pro koho). Co na papír nepatří, dostane
`data-netisknout`. Vlastní tiskový kód ani `@media print` v produktu
nepiš — `SimteGen.tisk("#id")` je totéž ze skriptu.

## Čísla, peníze, data

Všechno, co je číslo, se píše jedním způsobem ve všech appkách — přes
`simtegen.js`, ne vlastním `toLocaleString` nebo skládáním textu. Mezery
uvnitř hodnoty jsou nezlomitelné, takže „Kč“ nikdy nezůstane samo na řádku.

| Volání | Výsledek |
|---|---|
| `SimteGen.kc(1249)` / `SimteGen.kc(124950, {halere: true})` | 1 249 Kč / 1 249,50 Kč |
| `SimteGen.cislo(12345.5, 1)` | 12 345,5 |
| `SimteGen.datum(d)` | 25. 10. (letos), jinak 25. 10. 2025 |
| `SimteGen.datum(d, {dny: true, cas: true})` | Dnes 14:05 / Zítra / Včera / 28. 10. 9:30 |
| `SimteGen.rozmer([600, 720, 510], "mm")` | 600 × 720 × 510 mm |
| `SimteGen.pocet(3, ["sada", "sady", "sad"])` | 3 sady |
| `SimteGen.pocet(3, "sada")` (tvary z `texty.js`) | 3 sady / 3 sets |
| `SimteGen.cena("4.90", "EUR")` / `SimteGen.cena(549, "USD", {halere: true})` | 4,90 € / 5,49 US$ |

Datum bere `Date`, ISO text nebo unixové sekundy (co vrací D1). Počty se
skloňují — „1 sad“ ani „5 sady“ zákazník vidět nesmí. Počítání s penězi
zůstává na serveru v haléřích; tohle jen píše hotové číslo.

Tvar řídí jazyk stránky: anglicky totéž volání napíše 12,345.5 · CZK 1,249 ·
€4.90 · 25 Oct 2025 · Today. Vlastní formátování proto nepiš ani v angličtině.

## Jazyky a měny

Aplikace se prodávají i v zahraničí (Google Play), proto mluví jazykem
zákazníka a ceny ukazují v jeho měně. Umí češtinu a angličtinu. Seznam jazyků je
`jazyky.json` ze šablony (neupravuj ho); další jazyk v něm je vypnutý, dokud ho
nezapne SimteGen — do `simtegen-jazyky` ani do `texty.js` ho nepiš.

**Jazyk.** Produkt to řekne v `<head>` a slova má ve `web/texty.js`:

```html
<meta name="simtegen-jazyky" content="cs en">
…
<body>
<script src="simtegen.js"></script>
<script src="texty.js"></script>
```

```js
/* Texty produktu — klíč, česky a anglicky. */
SimteGen.slovnik({
  "cs": {"zakazka.ulozit": "Uložit zakázku", "zakazky.prazdne": "Zatím tu nic není.",
         "sada": {"one": "sada", "few": "sady", "many": "sady", "other": "sad"}},
  "en": {"zakazka.ulozit": "Save the order", "zakazky.prazdne": "Nothing here yet.",
         "sada": {"one": "set", "other": "sets"}}
});
```

- **Čeština zůstává v HTML** a prvek dostane klíč: `<button data-t="zakazka.ulozit">Uložit
  zakázku</button>`. Atributy `data-t-placeholder`, `data-t-aria-label`, `data-t-title`,
  `data-t-alt`. `simtegen.js` text vymění, i u prvků, které skript vloží později
  (řádek seznamu, klon `<template>`); ikona v tlačítku zůstane.
- **Text ze skriptu** přes `SimteGen.t("klic", {n: 3, nazev: "…"})`, počty přes
  `SimteGen.pocet(n, "klic")` s tvary množného čísla (`one/few/many/other` česky,
  `one/other` anglicky). Věty neskládej z kousků — slovosled se v jazycích liší;
  celá věta s `{proměnnou}` je jeden klíč.
- **Hláška ze serveru** se zákazníkovi neukazuje doslova, když produkt mluví víc
  jazyky: API vrací i `kod` a stránka ukáže `SimteGen.chyba(data, zaloha)` — slovo
  produktu `chyba.<kod>` z `texty.js`, jinak slovo šablony (`sg.chyba.*`: přihlášení,
  limity, cizí stránka), na české stránce českou větu serveru; `zaloha` je věta
  stránky v jejím jazyce (`SimteGen.t(…)`). Endpointy šablony `kod` posílají.
- **Jazyk je automaticky jazyk zařízení** (slovenský dostane češtinu, jiný
  než čeština angličtinu). Ručně se mění jen v **Účtu jedním řádkem**
  „Jazyk · Čeština ▾“: `<div data-prepinac-jazyka></div>` v obrazovce Účet
  (nastavení) — kreslí ho `simtegen.js` jako řádek s výběrem. **Nikdy
  v patičce, hlavičce úvodu ani jako nabídka „Switch to English?“** —
  takhle žádná aplikace nevypadá. Přepínač v patičce se nevykreslí.
- **Jazyk účtu:** přihlašovací formulář pošle `jazyk: SimteGen.jazyk()` spolu
  s e-mailem — přihlašovací e-mail přijde v jazyce stránky a účet si jazyk
  pamatuje pro pozdější e-maily (konec zkušební doby, obnova, odpověď na hlášení).
  Když ho zákazník v Účtu změní, šablona ho u účtu opraví sama (`/api/jazyk`).
- **Výběr:** ruční volba zákazníka, jinak jazyk prohlížeče, jinak angličtina.
  `?jazyk=en` v adrese otevře stránku anglicky (tak ji kontroluje CI). Produkt
  bez `simtegen-jazyky` je celý česky — i pruhy šablony.
- **Anglický úvod `/en`** (`web/en.html`) kreslí `vykresli_seo.py` z `aplikace.en`
  pro ty, kdo stránku čtou bez skriptu. Neupravuj ho a neodkazuj na něj z aplikace.
- **Angličtina** je přirozená, ne doslovný překlad: krátké věty, sloveso na
  tlačítku („Save the order“), oslovení „you“, bez slangu. Jména a data
  zákazníka (ukázková data) se nepřekládají.

**Měna.** Ceník produktu je `web/cenik.json` a píše ho SimteGen podle majitelova
schválení — stavitel ho needituje a ceny v jiných měnách nikdy nepočítá:

```html
<p><span data-cena="mesic"></span> <span data-cena-jednotka="mesic"></span></p>
```

- `simtegen.js` doplní částku v měně zákazníka **automaticky**: Česko Kč,
  Evropa EUR, jinde USD (země z připojení, `/api/prostredi`; nikde se
  neukládá). **Přepínač měny se nekreslí** — zákazník měnu nevolí, stejně jako
  v obchodě. Kreslí-li produkt ceny sám, vezme je ze `SimteGen.cenik()`.
- Položka, která v dané měně cenu nemá, se ukáže v Kč — nikdy přepočtená.
- Produkt s pomocníkem AI ukazuje u ceny i jeho limit (slibují ho podmínky):
  `<p class="popisek" data-ai-limit hidden></p>` pod cenou, větu i čísla
  doplní `simtegen.js` z ceníku. Sám ji nepiš.
- Platba v aplikaci z Google Play ukazuje cenu, kterou vrátí Google (`play.js`).

Volbu jazyka si prohlížeč pamatuje (`sg-volba`), jen když ji zákazník
sám přepnul — zásady to uvádějí; jiné ukládání v prohlížeči tím nevzniká.

## Potvrzení a vrácení

Okna prohlížeče (`confirm()`, `prompt()`, `alert()`) se nepoužívají — jsou
mimo design, v aplikaci z Google Play působí cize a zamrazí stránku. CI je
odmítne. Místo nich `simtegen.js`:

- **Vrátit místo otázky** — běžné mazání, vydání, přesun: udělej to hned
  a nabídni vrácení. Otázka „Opravdu?“ se odklikává ze zvyku a jen zdržuje.
  ```js
  await api("/api/sady/" + id, "DELETE");
  SimteGen.vratitelne("Sada smazána", () => api("/api/sady/" + id + "/obnovit", "POST"));
  ```
- **Potvrzení** jen u toho, co vrátit nejde (smazání účtu, odeslání
  faktury). Nebezpečné má červené tlačítko a fokus na „Zrušit“:
  ```js
  if (!await SimteGen.potvrd("Smazat účet a všechna data?",
      { popis: "Krok je nevratný.", ano: "Smazat účet", nebezpecne: true })) return;
  ```
- **Dotaz na jednu hodnotu** (nové místo ve skladu):
  ```js
  const misto = await SimteGen.zeptej("Kam sadu ukládáte?", { popisek: "Místo ve skladu", hodnota: "A-12" });
  if (misto === null) return;  // zrušeno
  ```

Nadpis panelu je otázka nebo věta, tlačítko říká, co udělá („Smazat účet“,
ne „OK“).

## Formuláře

Formulář je `<form data-formular>` (nebo `SimteGen.formular(form)`), pole
je `.pole` s `<label>` nad vstupem. Pravidla jsou obyčejné HTML:
`required`, `type="email"`, `min`/`max`, `minlength`, `pattern`, `step`.
Vlastní věta jde do `data-chyba`. O zbytek se postará `simtegen.js`:

- chyba se ukáže, až zákazník pole **opustí**, a to **pod polem**
  (`.pole.chybne` + `.chyba`, čtečka ji přečte). Při psaní nikoho
  neokřikuje, oprava chybu smaže hned;
- odeslání s chybou nic nepošle, kurzor skočí na **první chybné pole**
  a nic z vyplněného nezmizí. Vlastní obsluha `submit` se zavolá jen pro
  platný formulář;
- chybu ze serveru ukaž u pole, kterého se týká:

  ```js
  const form = document.getElementById("nova-zakazka");
  const f = SimteGen.formular(form);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const odpoved = await fetch("/api/zakazky", { method: "POST", body: … });
    if (odpoved.status === 409) return f.chyba("kod", "Tenhle kód už má jiná zakázka.");
    f.hotovo();          // smaže koncept a značky chyb
  });
  ```

**Koncept** (rozepsané se neztratí): `<form data-formular data-koncept="zakazka">`.
`simtegen.js` drží rozepsaný obsah v prohlížeči a při dalším otevření ho
vrátí (nejvýš 30 dní); hesla, soubory a pole s `data-bez-konceptu` nikdy.
Koncept patří přihlášenému účtu (klíč nese otisk účtu, ne e-mail) a odhlášení
nebo smazání účtu smaže všechny koncepty v zařízení — `simtegen.js` to udělá
sám po úspěšném `POST /api/odhlaseni` i `/api/ucet/smazat`, vlastní odhlášení
jinou cestou zavolá `SimteGen.zapomenKoncepty()`. Koncept se vrací až po
`/api/ja`: `f.obnoveno` platí potom, `await f.koncept` počká.
Je to ukládání v prohlížeči. V šabloně s pamětí ho do zásad vypíše šablona
sama pod skutečnými klíči — `sg-koncept:<otisk účtu>:<stránka>:<jméno>`
a `sg-koncept-ucet` (otisk posledního přihlášeného účtu) — i s dobou, kterou
určuje `simtegen.js`; deklarace v manifestu není potřeba. Vlastní účel
konceptu dej jen pod skutečným klíčem (v základní šabloně, kde se zásady
negenerují, je deklarace povinná — CI `data-koncept` bez ní odmítne):

```json
"uloziste_v_prohlizeci": [{"nazev": "sg-koncept:zakazka", "typ": "localStorage",
  "ucel": "rozepsaná zakázka se drží v zařízení, aby se při zavření aplikace nebo výpadku signálu neztratila"}]
```

Vlastní úložiště produktu (mimo koncept) deklaruj pod klíčem, který kód
opravdu píše (klíč skládaný z předpony jako `"předpona…"`), s `ucel`
a `trvani` — zásady z položky vypíšou název, účel i dobu, piš je pro
zákazníka. Mluví-li produkt anglicky, položka nese i
`"en": {"ucel": …, "trvani": …}` (anglické zásady `privacy.html`).

Koncept patří k delším formulářům, které se vyplňují v terénu (zakázka,
měření, protokol). Přihlášení, hledání a krátká pole ho nepotřebují.

## Doporučit kolegovi

Nejlepší další zákazník je kolega z oboru. Produkt s účty má v Účtu pod
řádkem Pomoc vedlejší tlačítko; po úspěchu, na který je zákazník hrdý
(hotová kuchyň ukázaná zákazníkovi, první měsíc bez chyby), smí tlačítko
být i tam — nikdy jako vyskakovací okno ani opakované připomínání:

```html
<button type="button" class="tlacitko vedlejsi" data-doporucit="ucet">Doporučit kolegovi</button>
```

`simtegen.js` otevře sdílení telefonu (WhatsApp, SMS, e-mail) s odkazem
`?utm_source=doporuceni&utm_campaign=<hodnota>`; bez sdílení odkaz
zkopíruje, jinak ho ukáže k ručnímu zkopírování. Nové účty z doporučení
počítají Metriky (zdroj `doporuceni`), nic se neukládá. Hodnota atributu
říká, odkud doporučení šlo (`ucet`, `po-ukazce` …).

## Klávesnice a čtečka

Appku musí jít ovládat bez myši a s čtečkou obrazovky — notebook v dílně,
zákazník, který hůř vidí.

- **Pořadí Tabu je pořadí v HTML**, a to má odpovídat pořadí na obrazovce
  (shora dolů, zleva doprava). Žádný `tabindex` větší než 0. `tabindex="-1"`
  jen na prvek, na který skáče fokus skriptem (nadpis obrazovky).
- **Fokus je vždy vidět.** `styl.css` ho kreslí sám (`:focus-visible`);
  nikdy `outline: none` bez náhrady. Tab nesmí skončit na neviditelném
  prvku (skrytý, průhledný, mimo obrazovku).
- **Panel přes stránku** (detail, filtr, formulář ve vysouvacím panelu)
  otevírej `SimteGen.panel(el)`. Tab zůstane uvnitř, Escape panel zavře
  a fokus se vrátí, odkud přišel:

  ```js
  const p = SimteGen.panel(document.getElementById("detail-sady"), { priZavreni: obnovSeznam });
  // … p.zavri()
  ```

  Prvek je vlastní `.panel` produktu s nadpisem; `SimteGen.potvrd`,
  `zeptej` a hlášení chyby se tak chovají samy.
- **Výkres čtečkou:** `<svg role="img" aria-label="Kuchyňská linka, stěna 3 600 mm">`
  a vedle výkresu seznam dílů s rozměry `<ul class="seznam-dilu jen-ctecka">`
  (`.jen-ctecka` = vidí ho jen čtečka). Seznam se mění s výkresem.

## Rychlost

První obrazovka se na pomalém mobilu (4G na horším konci, 4× pomalejší
procesor než počítač, prázdná mezipaměť, první návštěva) načte do **2,5 s**.
Šablona sama přenese kolem 155 kB, z toho 90 kB jsou písma (text 42 kB,
nadpisy 22 kB, mono 12,5 kB na řez). Při tomhle měření je 20 kB asi 0,1 s —
vlastní obsah hlídej stejně.

- Obrázky v rozměru, ve kterém se ukazují, a komprimované (WebP, SVG).
  Fotka z telefonu (3–5 MB) na úvodní obrazovce limit sama přetáhne.
- Co první obrazovka nepotřebuje (výkres, export, tisk, druhá obrazovka),
  načti až ve chvíli, kdy je potřeba: `<script defer>`, `import()` nebo
  zvláštní soubor, ne další stovky řádků v `index.html`.
- Žádná další písma ani knihovny; data ze serveru po stránkách, ne celá
  historie najednou.

Měří to vizuální kontrola na každé stránce (při každé stavbě); čas
a přenesené kB vidí i recenzent.

## Texty

Text je půlka rozhraní. Zákazník čte tlačítka a hlášky, ne kód.

- **Tlačítko říká, co udělá:** sloveso a věc — „Uložit zakázku“, „Vydat
  sadu“, „Stáhnout CSV“. Ne „OK“, „Ano“, „Potvrdit“ bez věci, ne anglicky
  na české obrazovce (angličtina patří do `texty.js`, viz Jazyky a měny).
  U nebezpečné akce věc vždy: „Smazat účet“.
- **Hláška o chybě = co se stalo + co s tím:** „Zakázku se nepodařilo
  uložit — zkontrolujte připojení a zkuste to znovu.“ Nikdy „Chyba“,
  „Něco se pokazilo“, kód (500, 404) ani text z kódu (`undefined`,
  `null`, `Error: …`).
- **Zákazníkovi se vyká:** „Vyplňte“, „váš sklad“. Nikdy „Klikni“, „tvůj“.
- **Žádné interní názvy:** zákazník nezná API, token, build, endpoint,
  `uzivatel_id`, název tabulky ani obrazovky z kódu. Píše se jeho slovy
  — „zakázka“, ne „záznam“, pokud tomu tak říká.
- **Jedna věc jedním slovem** po celé appce: když je to „zakázka“, není to
  jinde „objednávka“ nebo „úkol“.
- **Prázdný stav** řekne, co sem patří a jak začít, jednou větou a jedním
  tlačítkem — ne „Žádná data“.
- Věta, ne heslo: velké jen první písmeno, bez vykřičníků a bez emoji.

## Dotyk, čitelnost, pohyb

- Dotykové cíle ≥ 44 px, řádky seznamu ≥ 56 px, mezi cíli ≥ 8 px.
- Text česky podle sekce Texty, bez lorem ipsum.
- Pohyb jen krátký, na `transform`/`opacity`, a jen ten z podpisu firmy
  (bod 6) — vlastní animace nepiš; `prefers-reduced-motion` ho vypne
  automaticky.

## Aplikace v obchodě (modul aplikace)

Záznam v Google Play kreslí vydání samo, z podkladů v repu. Vypadá u všech
appek SimteGen stejně: papír s tečkovanou mřížkou, nahoře štítek a jedna
věta, pod ní telefon s obrazovkou aplikace, který jde přes spodní okraj.

- **Ikona** vzniká z `play/piktogram.svg`: jeden předmět z oboru produktu
  nakreslený rovnými čarami na mřížce 24×24 (`line`, `rect`, `polyline`,
  `circle`, `path` jen s M L H V Z). Tloušťku, barvu, přechod z barvy
  produktu, rýsovací mřížku a stín dodá generátor; v souboru nejsou.
  Všechno musí ležet do 14 od středu (12,12), jinak to Android v kulaté
  ikoně uřízne. Jeden drobný doplněk z praxe oboru (kóta pod linkou, ryska)
  patří do `<g class="detail">` — kreslí se tenčeji a průhledněji.
- **Snímky**: `aplikace.snimky` v manifestu, 3–6 položek. Každá je jedna
  obrazovka a jedna věta (titulek 8–40 znaků), štítek do 24 znaků, `kliky`
  otevřou obrazovku s daty (např. první zakázku), `tablet: true` ji vyfotí
  i na tabletu. Web bez `.obrazovka` (jedna stránka) místo obrazovky
  posune stránku (`posun` v px). Každý snímek začíná s čerstvými ukázkovými
  daty: co uložily kliky předchozího, na něm není. Pořadí vypráví práci zákazníka od začátku
  do výsledku; má-li produkt nástroj, jeho výkres je první snímek.
- **Ukázková data**: produkt s databází má `play/ukazka.json` — kroky přes
  vlastní API, které vytvoří věrohodný, ale vymyšlený obsah. Žádné skutečné
  osoby ani firmy, e-maily jen `@example.cz`. CI je spouští při každé stavbě
  (UAT), snímky se fotí přihlášené právě s nimi.
- **Grafika** nese `aplikace.hlavni_veta` (12–60 znaků) a výřez první
  obrazovky.
- **Co je nového**: `play/co_je_noveho.txt`, přepsaný každou stavbou —
  změna z pohledu zákazníka, nejvýš 500 znaků.
- **Angličtina**: mluví-li produkt anglicky (`simtegen-jazyky`), má
  i `aplikace.en` = `{nazev, popis, dlouhy_popis, hlavni_veta, snimky}` —
  anglický záznam, který je v obchodě výchozí (Češi vidí český). `snimky`
  jsou jen slova `{stitek, titulek}` ve stejném pořadí jako
  `aplikace.snimky`: obrazovky a kliky jsou tytéž, vydání je vyfotí
  v anglické verzi aplikace. Název do 30 znaků (limit Google Play), značka
  zůstává („Pneusklad: Tire Storage“), krátký popis do 80, dlouhý do 4000.
  Piš jako rodilý mluvčí pro zákazníka v oboru, ne překlad slovo od slova.
- **Kdy se záznam mění**: texty se do Play nahrají, jen když se liší od
  toho, co tam je; snímky, jen když se změnil produkt (stránky, styly,
  API, ukázková data, manifest) — každá změna záznamu živé aplikace jde
  Googlu ke kontrole.

## Co CI odmítne (deterministicky)

- Stránka aplikace bez `styl.css`, `produkt.css`, `simtegen.js`,
  viewportu nebo `application-name`.
- Barva zapsaná přímo v HTML (`#hex`, `rgb()`, `hsl()` ve stylu nebo
  v `<style>`) — barvy jsou jen v `styl.css` a `produkt.css` (a barva
  materiálu jako `--barva-dilu` z JS).
- `produkt.css` s čímkoli jiným než `--barva-produktu`, s kontrastem
  pod 4.5:1, nebo bez barvy pro tmavý režim. Externí styly, písma a skripty.
- `confirm()`, `prompt()` a `alert()` v HTML nebo JS produktu (viz Potvrzení
  a vrácení).

Stránku navíc vykreslí v prohlížeči (`vizualni_kontrola.py`) na šířkách
360, 390, 820, 1180 a 1440 px, světle i tmavě, každou obrazovku zvlášť, a odmítne:

- Vodorovné posouvání — jmenuje prvek, který vyčnívá.
- Pole bez `<label>` (nebo `aria-label`), tlačítko či odkaz bez textu,
  obrázek bez `alt`.
- Klávesnici (na notebooku skutečným Tabem): prvek, na kterém Tab skončí
  a není vidět, prvek bez viditelného fokusu, `tabindex` větší než 0.
- Výkres (`.platno svg`) bez `aria-label` nebo bez `.seznam-dilu` na
  obrazovce.
- Dotykový cíl menší než 44 px na telefonu.
- Totéž uvnitř „Další údaje“ a řádků Účtu: po jednom je otevře.
- Text s kontrastem pod 4.5:1 (velký pod 3:1). Na text jen
  `--barva-inkoust` a `--barva-tuzka`; `--barva-tuzka-2/-3` jsou na linky.
- **Víc než jedno hlavní tlačítko (v barvě produktu) na obrazovce** — počítá
  se celá obrazovka; pruhy a formuláře, které kreslí `simtegen.js`, se
  nepočítají.
- **Text menší než 13 px** (mimo text uvnitř výkresu).
- **Částku nebo datum v nečeském tvaru**: „1249 Kč“, „1249.50 Kč“, „2026-10-25“
  (piš přes `SimteGen.kc` a `SimteGen.datum`).
- **Český text na anglické obrazovce** (`?jazyk=en`, každá obrazovka): písmena
  ě š č ř ž ů ť ď ň mimo název produktu a mimo `lang="cs"`.
- **Neúplný slovník** (`kontrola_jazyku.py`): klíč jen v jednom jazyce, jiné
  `{proměnné}`, tvary množného čísla jen na jedné straně, klíč z `data-t` nebo
  `SimteGen.t` mimo `texty.js`, stránka bez `texty.js`, produkt bez přepínače.
- **Větu velkými písmeny** (víc než 24 znaků) **nebo v mono písmu** (víc
  než 40 znaků, převážně písmena).
- Úvodní obrazovku, která se neukáže nebo nezmizí.
- Stránku, jejíž první obrazovka se na pomalém mobilu načte déle než 2,5 s
  (viz Rychlost).
- Tlačítko „OK“, „Ano“ nebo anglicky, technický text na obrazovce
  (`undefined`, `null`, `Error`, „Chyba 500“) a tykání (viz Texty).
- Obrazovku, na které na telefonu není vidět „Nahlásit chybu“ (`.nahlasit-chybu`
  v navigaci, hlavičce, liště nástroje nebo patičce), a tlačítko, které
  neotevře formulář. Formulář i odeslání dělá `simtegen.js` — vlastní
  obsluhu nepiš.

## Co recenzent zamítá

Recenzent dostane snímky telefonu, tabletu a notebooku — posuzuje to,
co uvidí zákazník, ne jen kód.

- Přeplácaná obrazovka: víc prvků, než potřebuje jedna věc, kvůli které
  existuje; ozdoby, štítky nad nadpisy, karta v kartě, stěna tlačítek a polí.
- Schované, co schované být nemá: hlavní úkol, chyba nebo právo zákazníka až
  po klepnutí na „Více“. Naopak tisk, export a mazání mezi hlavními akcemi.
- Chybějící stav (prázdný, načítání, chyba, úspěch).
- Texty proti sekci Texty: hláška bez rady, co dělat, interní názvy, jedna
  věc pod dvěma jmény.
- Vlastní kreslená ikona pro něco, co sada `web/ikony.svg` má, nebo ikona
  v jiném stylu (výplň, jiný tah, emoji).
- Panel přes stránku, ze kterého Tab uteče za pozadí nebo který Escape
  nezavře (otevírej ho `SimteGen.panel`).
- Formulář, který chybu ukáže až po odeslání, nad stránkou místo u pole,
  nebo po chybě smaže, co zákazník vyplnil (viz Formuláře).
- Detail bez informace (dekorace, vymyšlená čísla, číslo jen pro efekt).
- Produkt, kde zákazník něco skládá, a výkres je malý obrázek v kartě
  místo obrazovky typu nástroj — nebo výkres bez kót.
- Rozvržení, které na tabletu nebo notebooku jen roztáhne telefon.
- Barva produktu jinde, než kam patří (viz Podpis firmy): vybarvená další
  plocha, druhá „hlavní“ karta s výkusem na téže obrazovce, text v barvě
  produktu mimo `--barva-produktu-text`.
- Vlastní ukazatel průběhu, vlastní animace nebo vlastní podoba tlačítka
  místo těch z `styl.css` — appka pak nevypadá jako od SimteGenu.
