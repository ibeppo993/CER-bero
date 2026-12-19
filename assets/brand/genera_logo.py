"""Genera i loghi del team CERbero (SVG) in questa cartella.

Uso: uv run --no-project --with fonttools python assets/brand/genera_logo.py Oswald.ttf
Il font Oswald (OFL) serve solo per convertire le scritte in tracciati.
"""
import math
import random
import sys
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

QUI = Path(__file__).parent
ARDESIA, ROCCIA, ARENARIA = "#1B1D1C", "#333B37", "#E9E1D2"
OCRA, OSSIDO = "#D9902F", "#A4432A"

# Testa di profilo rivolta a sinistra, spazio locale 0..500.
SAGOMA = (
    "M38 248 C40 230 52 222 70 221 C100 216 128 214 148 208 C166 196 172 176 192 164 "
    "C206 152 222 146 238 143 L250 108 L282 46 C296 70 312 104 314 138 "
    "C326 146 334 154 340 164 L376 128 C382 156 378 186 368 204 "
    "C396 250 398 300 412 345 L440 372 L424 384 L456 430 L434 436 L462 500 "
    "L212 500 L232 462 L214 458 L236 420 L220 412 C238 388 242 366 236 346 "
    "C200 352 160 350 128 342 C108 340 96 328 98 314 C130 308 172 298 214 280 "
    "C170 280 130 280 96 276 C76 278 58 274 50 266 C42 262 38 256 38 248 Z"
)


def pelo(seme, n, colore, area, angolo, lung, spess, opacita):
    """Tratti di pelo incisi: piccole virgole affusolate con direzione coerente."""
    rnd = random.Random(seme)
    cx, cy, rx, ry = area
    tratti = []
    for _ in range(n):
        r, t = math.sqrt(rnd.random()), rnd.random() * math.tau
        x, y = cx + rx * r * math.cos(t), cy + ry * r * math.sin(t)
        a = math.radians(angolo(x, y) + rnd.uniform(-9, 9))
        ln = lung * rnd.uniform(0.6, 1.4)
        ex, ey = x + ln * math.cos(a), y + ln * math.sin(a)
        nx, ny = -math.sin(a) * spess, math.cos(a) * spess
        mx, my = (x + ex) / 2 + nx * 1.6, (y + ey) / 2 + ny * 1.6
        tratti.append(
            f"M{x:.1f} {y:.1f}Q{mx + nx:.1f} {my + ny:.1f} {ex:.1f} {ey:.1f}"
            f"Q{mx - nx:.1f} {my - ny:.1f} {x:.1f} {y:.1f}Z"
        )
    return f'<path d="{"".join(tratti)}" fill="{colore}" opacity="{opacita}"/>'


def flusso(x, y):
    """Direzione del pelo (gradi): all'indietro sul muso, verso il basso sul collo."""
    if y < 290:
        return 8 if x < 200 else 30
    return 68


def testa(i, chiaro="#C9BFAD"):
    return f"""
<g>
  <clipPath id="c{i}"><path d="{SAGOMA}"/></clipPath>
  <path d="{SAGOMA}" fill="url(#manto)" stroke="{ARENARIA}" stroke-width="9" stroke-linejoin="round"/>
  <path d="{SAGOMA}" fill="url(#manto)" stroke="{ARDESIA}" stroke-width="3" stroke-linejoin="round"/>
  <g clip-path="url(#c{i})">
    <path d="M38 248 C60 222 110 218 148 208 C168 196 174 174 196 162 C216 148 250 140 300 150 C262 170 236 196 222 222 C180 240 110 246 60 254 Z" fill="#75766B"/>
    <path d="M214 280 C250 262 300 262 330 290 C318 340 280 356 236 346 C200 352 150 348 120 340 C160 326 190 306 214 280 Z" fill="#8A877A"/>
    <path d="M340 190 C396 250 400 340 470 500 L380 500 C356 400 320 320 300 250 Z" fill="{ARDESIA}" opacity=".75"/>
    <path d="M236 346 C270 360 300 350 322 310 C300 400 270 450 250 500 L212 500 C236 440 250 390 236 346 Z" fill="{ARDESIA}" opacity=".6"/>
    {pelo(i, 260, ARDESIA, (330, 360, 150, 180), flusso, 34, 2.6, .9)}
    {pelo(i + 10, 170, chiaro, (290, 330, 100, 170), flusso, 30, 1.7, .75)}
    {pelo(i + 20, 130, chiaro, (240, 195, 110, 55), flusso, 22, 1.4, .8)}
    {pelo(i + 30, 90, ARDESIA, (260, 220, 110, 60), flusso, 18, 1.5, .8)}
    {pelo(i + 40, 90, ARENARIA, (120, 232, 80, 20), flusso, 17, 1.1, .7)}
    {pelo(i + 50, 60, ARENARIA, (170, 328, 80, 18), flusso, 16, 1.2, .65)}
  </g>
  <!-- orecchie -->
  <path d="M256 118 L281 62 C292 84 302 108 303 134 C288 122 272 118 256 118 Z" fill="{ARDESIA}"/>
  <path d="M268 112 L281 80 C289 96 294 110 296 124 C287 117 277 113 268 112 Z" fill="{OSSIDO}"/>
  <path d="M348 166 L371 142 C372 164 368 184 360 196 C360 182 356 172 348 166 Z" fill="{ARDESIA}"/>
  <!-- bocca e denti -->
  <path d="M96 276 C130 281 170 281 214 280 C172 298 130 308 98 314 C92 302 92 288 96 276 Z" fill="#451A12"/>
  <path d="M112 306 C134 292 170 292 188 291 C162 304 138 310 112 306 Z" fill="{OSSIDO}"/>
  <path d="M84 275 L94 306 L105 278 Z M112 279 L116 290 L123 280 Z M130 280 L135 291 L141 280 Z M148 280 L154 292 L160 280 Z" fill="#F7F2E6"/>
  <path d="M103 314 L113 289 L122 310 Z M130 308 L135 297 L142 305 Z M148 304 L154 293 L160 300 Z" fill="#F7F2E6"/>
  <path d="M50 266 C62 276 90 278 120 278 C150 281 184 281 216 279 M98 314 C130 308 172 298 216 279 L236 268" fill="none" stroke="{ARDESIA}" stroke-width="5" stroke-linecap="round"/>
  <!-- tartufo -->
  <path d="M38 248 C40 230 52 222 70 221 C80 226 84 236 80 246 C72 258 56 262 46 260 C40 258 38 254 38 248 Z" fill="#0E0F0F"/>
  <path d="M48 232 C56 227 66 227 72 230" fill="none" stroke="{ARENARIA}" stroke-width="3" stroke-linecap="round" opacity=".7"/>
  <path d="M54 247 C60 240 68 241 71 246" fill="none" stroke="#55605A" stroke-width="4" stroke-linecap="round"/>
  <path d="M96 246 h1 M112 241 h1 M126 250 h1 M108 256 h1 M140 244 h1 M90 260 h1" stroke="{ARDESIA}" stroke-width="5" stroke-linecap="round"/>
  <!-- occhio -->
  <path d="M176 201 C192 180 220 180 236 196 C220 212 192 214 176 201 Z" fill="{ARDESIA}"/>
  <path d="M186 200 C198 187 218 187 228 196 C216 208 198 209 186 200 Z" fill="{OCRA}"/>
  <ellipse cx="205" cy="198" rx="5" ry="9" fill="#0E0F0F"/>
  <circle cx="201" cy="193" r="2.6" fill="#FFF8E8"/>
  <path d="M160 190 C186 166 226 168 258 190 C228 180 198 180 160 190 Z" fill="{ARDESIA}"/>
  <path d="M176 214 C200 224 226 218 244 202 M150 210 C160 232 180 244 204 246" fill="none" stroke="{ARDESIA}" stroke-width="3.5" stroke-linecap="round" opacity=".8"/>
</g>"""


def rosa(cx, cy, r, colore, spess):
    """Rosa camuna: un solco a quattro petali attorno a nove coppelle (forma simmetrica)."""
    k = r / 100
    petalo = "M-24 -24 C-58 -52 -44 -100 0 -100 C44 -100 58 -52 24 -24"
    giri = "".join(
        f'<path d="{petalo}" transform="rotate({a})"/>' for a in (0, 90, 180, 270)
    )
    punti = "".join(
        f'<circle cx="{x}" cy="{y}" r="9"/>'
        for x, y in [(0, 0), (0, -44), (0, 44), (-44, 0), (44, 0), (0, -73), (0, 73), (-73, 0), (73, 0)]
    )
    return (
        f'<g transform="translate({cx} {cy}) scale({k:.3f})">'
        f'<g fill="none" stroke="{colore}" stroke-width="{spess}" stroke-linecap="round">{giri}</g>'
        f'<g fill="{colore}">{punti}</g></g>'
    )


def cerbero():
    """Quattro teste su un solo petto. Tela 1000x1000."""
    def posa(i, x, y, scala, rot, specchio):
        # Il perno è la base del collo (330, 480) nello spazio locale.
        sx = -scala if specchio else scala
        return (f'<g transform="translate({x} {y}) rotate({rot}) scale({sx} {scala}) '
                f'translate(-330 -480)">{testa(i)}</g>')

    # Prima le teste interne (dietro), poi le esterne.
    teste = (
        posa(2, 437, 610, .87, 3, False) + posa(3, 563, 610, .87, -3, True)
        + posa(1, 388, 752, .84, -24, False) + posa(4, 612, 752, .84, 24, True)
    )
    petto = ("M250 690 C310 640 410 610 500 625 C590 610 690 640 750 690 "
             "C738 790 650 880 500 925 C350 880 262 790 250 690 Z")
    return f"""<path d="M330 700 C380 600 392 500 420 450 L500 500 L580 450 C608 500 620 600 670 700 Z" fill="{ARDESIA}"/>
{teste}
<clipPath id="cp"><path d="{petto}"/></clipPath>
<path d="{petto}" fill="url(#manto)"/>
<g clip-path="url(#cp)">
  {pelo(91, 420, ARDESIA, (500, 780, 260, 170), lambda x, y: 90 + (x - 500) * .22, 38, 2.8, .9)}
  {pelo(92, 320, "#C9BFAD", (500, 750, 230, 140), lambda x, y: 90 + (x - 500) * .22, 32, 1.8, .7)}
</g>
<path d="M300 700 C380 760 440 772 500 772 C560 772 620 760 700 700" fill="none" stroke="{ARDESIA}" stroke-width="46"/>
<path d="M300 700 C380 760 440 772 500 772 C560 772 620 760 700 700" fill="none" stroke="{OSSIDO}" stroke-width="32"/>
<path d="M300 700 C380 760 440 772 500 772 C560 772 620 760 700 700" fill="none" stroke="{OCRA}" stroke-width="9" stroke-dasharray="1 30" stroke-linecap="round"/>
<circle cx="500" cy="826" r="66" fill="{OCRA}" stroke="{ARDESIA}" stroke-width="9"/>
{rosa(500, 826, 50, ARDESIA, 11)}"""


DEFS = """<defs><linearGradient id="manto" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="#6B6E64"/><stop offset=".55" stop-color="#3F4641"/><stop offset="1" stop-color="#222624"/>
</linearGradient></defs>"""


def svg(w, h, corpo, titolo):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">'
            f"<title>{titolo}</title>{DEFS}{corpo}</svg>\n")


class Testo:
    def __init__(self, percorso, peso):
        self.font = instantiateVariableFont(TTFont(percorso), {"wght": peso})
        self.glifi = self.font.getGlyphSet()
        self.mappa = self.font.getBestCmap()
        self.em = self.font["head"].unitsPerEm

    def _glifo(self, c):
        nome = self.mappa[ord(c)]
        penna = SVGPathPen(self.glifi)
        self.glifi[nome].draw(penna)
        return penna.getCommands(), self.glifi[nome].width

    def riga(self, parti, x, y, corpo, spazio=0.0):
        """Testo centrato in x; parti = [(stringa, colore)]."""
        k = corpo / self.em
        larg = sum(self._glifo(c)[1] * k + spazio for s, _ in parti for c in s) - spazio
        cur, out = x - larg / 2, []
        for s, colore in parti:
            for c in s:
                d, avanzo = self._glifo(c)
                out.append(f'<path d="{d}" fill="{colore}" transform="translate({cur:.1f} {y}) scale({k:.4f} {-k:.4f})"/>')
                cur += avanzo * k + spazio
        return "".join(out)

    def arco(self, s, cx, cy, raggio, corpo, colore, spazio, sotto=False):
        k = corpo / self.em
        dati = [self._glifo(c) for c in s]
        larg = sum(a * k + spazio for _, a in dati) - spazio
        verso = -1 if sotto else 1
        ang = (math.pi / 2 if sotto else -math.pi / 2) - verso * larg / raggio / 2
        out = []
        for d, avanzo in dati:
            m = ang + verso * avanzo * k / 2 / raggio
            x, y = cx + raggio * math.cos(m), cy + raggio * math.sin(m)
            rot = math.degrees(m) + (-90 if sotto else 90)
            out.append(f'<path d="{d}" fill="{colore}" transform="translate({x:.1f} {y:.1f}) rotate({rot:.2f}) '
                       f'scale({k:.4f} {-k:.4f}) translate({-avanzo / 2} 0)"/>')
            ang += verso * (avanzo * k + spazio) / raggio
        return "".join(out)


def orante(x, y, s, colore, rot):
    """Figura dell'orante delle incisioni camune: braccia alzate."""
    return (f'<g transform="translate({x:.1f} {y:.1f}) rotate({rot:.1f}) scale({s})" fill="none" stroke="{colore}" '
            f'stroke-width="7" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="M0 -12 V20 M-20 -26 V-6 H20 V-26 M-18 38 V20 H18 V38"/><circle cy="-26" r="7" fill="{colore}" stroke="none"/></g>')


def emblema(testo):
    rnd = random.Random(7)
    grana = "".join(
        f'<circle cx="{600 + r * math.cos(t):.0f}" cy="{600 + r * math.sin(t):.0f}" r="{rnd.uniform(1, 3.2):.1f}"/>'
        for r, t in ((470 * math.sqrt(rnd.random()), rnd.random() * math.tau) for _ in range(1100))
    )
    figure = ""
    for a in (-7, 7, 173, 187):
        r = math.radians(a)
        figure += orante(600 + 532 * math.cos(r), 600 + 532 * math.sin(r), .95, OCRA, 0)
    return svg(1200, 1200, f"""
<circle cx="600" cy="600" r="590" fill="{ARDESIA}"/>
<circle cx="600" cy="600" r="570" fill="none" stroke="{OCRA}" stroke-width="7"/>
<circle cx="600" cy="600" r="482" fill="{ARENARIA}" stroke="{OCRA}" stroke-width="7"/>
<g fill="#B9AC93" opacity=".55">{grana}</g>
<g transform="translate(90 40) scale(1.02)">{cerbero()}</g>
{testo.arco("TEAM CERBERO", 600, 600, 500, 66, ARENARIA, 16)}
{testo.arco("DARFO BOARIO TERME · VAL CAMONICA", 600, 600, 548, 44, ARENARIA, 6, sotto=True)}
{figure}""", "Emblema del team CERbero: cerbero a quattro teste con rosa camuna")


def main():
    testo = Testo(sys.argv[1], 700)
    file = {
        "cerbero-emblema.svg": emblema(testo),
        "cerbero-figura.svg": svg(1000, 940, f'<g transform="translate(0 0)">{cerbero()}</g>',
                                  "Cerbero a quattro teste"),
        "cerbero-orizzontale-chiaro.svg": orizzontale(testo, ARDESIA),
        "cerbero-orizzontale-scuro.svg": orizzontale(testo, ARENARIA),
        "cerbero-segno.svg": svg(256, 256, f'<rect width="256" height="256" rx="48" fill="{ARDESIA}"/>'
                                 + rosa(128, 128, 100, OCRA, 13), "Segno CERbero: rosa camuna"),
    }
    for nome, contenuto in file.items():
        (QUI / nome).write_text(contenuto)


def orizzontale(testo, inchiostro):
    """Figura a sinistra, nome a destra."""
    return svg(1800, 600, f"""
<g transform="translate(20 0) scale(.63)">{cerbero()}</g>
{testo.riga([("CER", OCRA), ("bero", inchiostro)], 1190, 360, 310, 4)}
{testo.riga([("TEAM · DARFO BOARIO TERME", inchiostro)], 1190, 470, 62, 9)}""", "Logo CERbero")


if __name__ == "__main__":
    main()
