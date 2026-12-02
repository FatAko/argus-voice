"""Zahlen, Daten, Beträge, Einheiten und Abkürzungen in deutschen Sätzen ausschreiben, so wie man sie vorliest.

Die Stimme spricht, was im Text steht. „14.11.2026“, „3,5 %“ oder „z. B.“ muss vorher in Wörter übersetzt werden,
sonst liest sie Ziffern einzeln, englisch oder gar nicht. Das erledigt ``normalize_de`` für einen Satz (oder einen
kurzen Absatz) der Antwort, nachdem ``langid`` ihn als deutsch erkannt hat.

Aufbau: eine feste Folge von Durchgängen, jeder ein vorkompilierter regulärer Ausdruck mit Rückruffunktion. Die
genauen Muster laufen zuerst (Datum vor Telefonnummer vor Bereich vor Uhrzeit vor Betrag vor Einheit vor Version vor
Ordnungszahl), der letzte Zahlendurchgang liest jede übrige Ziffernfolge, so dass am Ende keine Ziffer übrig bleibt.
Was kein Muster trifft, bleibt Zeichen für Zeichen erhalten; ein Satz ohne Ziffern, Zeichen und Abkürzungen kommt
unverändert zurück.

Grammatik, soweit sie ohne Wörterbuch geht:
- Ordnungszahlen richten sich nach dem Wort davor („am 3. Mai“ → „am dritten Mai“, „der 3. Platz“ → „der dritte
  Platz“), ohne Artikel nach dem geschätzten Geschlecht des Nomens danach („3. Liga“ → „dritte Liga“).
- „1“ vor einem Nomen wird zum Artikel („1 Minute“ → „eine Minute“, „nach 1 Stunde“ → „nach einer Stunde“), sonst
  bleibt es „eins“ („Seite 1“).
- Einheiten stehen nach genau 1 im Singular („1 Sekunde“), sonst im Plural („1,5 Sekunden“).
- Ein halb vor einem Nomen wird zum Adjektiv („½ Stunde“ → „eine halbe Stunde“, „1/2 kg“ → „ein halbes Kilogramm“).
- Vierstellige Zahlen werden als Jahr gelesen, wenn der Satz es nahelegt („im Jahr 1250“, „1999 war …“), sonst als
  Zahl („1250“ → „eintausendzweihundertfünfzig“). Von 2000 bis 2099 klingen beide Lesarten gleich.

Akronyme (CPU, API) und einzelne Buchstaben (Plan B) bleiben stehen; die Stimme buchstabiert sie selbst.

Laufzeit: Die Funktion läuft für jeden gestreamten Satz. Ein typischer Satz braucht deutlich unter einer
Millisekunde; ohne Ziffern laufen nur die Durchgänge für Abkürzungen, Zeichen und römische Zahlen.
"""
from __future__ import annotations

import re

__all__ = ["normalize_de", "zahl", "ordinal", "jahr", "ziffern"]

# Waagerechter Leerraum: Leerzeichen, Tab, geschütztes und schmales Leerzeichen. Zeilenumbrüche gehören nicht dazu,
# damit kein Muster über das Ende einer Zeile (etwa einen Listenpunkt) hinweg greift.
_H = r"[ \t\u00a0\u202f\u2009]"

# ================================================================ Zahlwörter

_EINER = ("null", "eins", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun", "zehn", "elf", "zwölf",
          "dreizehn", "vierzehn", "fünfzehn", "sechzehn", "siebzehn", "achtzehn", "neunzehn")
_ZEHNER = ("", "zehn", "zwanzig", "dreißig", "vierzig", "fünfzig", "sechzig", "siebzig", "achtzig", "neunzig")
_GROSS = ((10**12, "Billion", "Billionen"), (10**9, "Milliarde", "Milliarden"), (10**6, "Million", "Millionen"))
_ORD_STAMM = {1: "erst", 3: "dritt", 7: "siebt", 8: "acht"}


def _unter_tausend(n: int, ende_eins: bool = True) -> str:
    """1 bis 999 als ein Wort. Eine Eins am Ende heißt „eins“, vor „tausend“ aber „ein“ (``ende_eins=False``)."""
    hundert, rest = divmod(n, 100)
    wort = (("ein" if hundert == 1 else _EINER[hundert]) + "hundert") if hundert else ""
    if rest == 1:
        wort += "eins" if ende_eins else "ein"
    elif 1 < rest < 20:
        wort += _EINER[rest]
    elif rest >= 20:
        zehner, einer = divmod(rest, 10)
        if einer:
            wort += ("ein" if einer == 1 else _EINER[einer]) + "und"
        wort += _ZEHNER[zehner]
    return wort


def _unter_million(n: int, ende_eins: bool = True) -> str:
    tausend, rest = divmod(n, 1000)
    wort = (_unter_tausend(tausend, False) + "tausend") if tausend else ""
    return wort + (_unter_tausend(rest, ende_eins) if rest else "")


def ziffern(folge: str) -> str:
    """Ziffer für Ziffer: „0241“ → „null zwei vier eins“. Andere Zeichen werden übergangen."""
    return " ".join(_EINER[ord(c) - 48] for c in folge if "0" <= c <= "9")


def zahl(n: int) -> str:
    """Grundzahl wie gesprochen: 1250 → „eintausendzweihundertfünfzig“, 2500000 → „zwei Millionen fünfhunderttausend“.

    Bewusst nicht ``num2words``: Das schreibt 101000 als „einhunderteinstausend“ und braucht rund 0,1 ms je Zahl.
    """
    if n < 0:
        return "minus " + zahl(-n)
    if n == 0:
        return "null"
    if n >= 10**15:
        return ziffern(str(n))
    teile = []
    for wert, einzahl, mehrzahl in _GROSS:
        anzahl, n = divmod(n, wert)
        if anzahl == 1:
            teile.append("eine " + einzahl)
        elif anzahl:
            wort = _unter_million(anzahl)
            teile.append((wort[:-1] + "e" if wort.endswith("eins") else wort) + " " + mehrzahl)
    if n:
        teile.append(_unter_million(n))
    return " ".join(teile)


def ordinal(n: int, endung: str = "e") -> str:
    """Ordnungszahl mit Endung (e, en, er, es, em): ordinal(3, "en") → „dritten“, ordinal(21) → „einundzwanzigste“.

    Gedacht für 0 bis 999999 (Tage, Plätze, Jahrhunderte).
    """
    if n == 0:
        return "nullt" + endung
    if n in (100, 1000):
        return ("hundertst" if n == 100 else "tausendst") + endung  # „der hundertste“, nicht „einhundertste“
    rest = n % 100
    if 0 < rest < 20:
        vorne = zahl(n - rest) if n >= 100 else ""
        return vorne + _ORD_STAMM.get(rest, _EINER[rest] + "t") + endung
    return zahl(n).replace(" ", "") + "st" + endung


def jahr(n: int) -> str:
    """Jahreszahl: 1999 → „neunzehnhundertneunundneunzig“, 2026 → „zweitausendsechsundzwanzig“."""
    if 1100 <= n <= 1999:
        hundert, rest = divmod(n, 100)
        return _EINER[hundert] + "hundert" + (_unter_tausend(rest) if rest else "")
    return zahl(n)


def _dezimal(ganz: str, nachkomma: str) -> str:
    """„3“, „14“ → „drei Komma eins vier“: nach dem Komma Ziffer für Ziffer, wie man es vorliest."""
    return zahl(int(ganz or "0")) + " Komma " + ziffern(nachkomma)


_TAUSENDER = re.compile(r"\d{1,3}(?:\.\d{3})+")


def _lies_zahl(text: str) -> tuple[str, bool]:
    """Eine geschriebene Zahl („1.250“, „3,5“, „1.5“) als Wörter, dazu ob sie genau 1 ist (für Einzahl und Artikel)."""
    ganz, komma, nachkomma = text.partition(",")
    if not komma and "." in ganz and not _TAUSENDER.fullmatch(ganz):
        ganz, komma, nachkomma = ganz.partition(".")  # englische Schreibweise „1.5“: gemeint ist eins Komma fünf
    ganz = ganz.replace(".", "")
    if komma:
        return _dezimal(ganz, nachkomma), False
    n = int(ganz)
    return zahl(n), n == 1


# ================================================================ Wortlisten für die Grammatik

# Wörter, mit denen ein Satz anfängt. Steht so ein Wort nach „3.“, war der Punkt ein Satzende: „Ich habe 3. Dann …“.
_SATZANFANG = frozenset("""
der die das den dem des ein eine einen einem einer eines kein keine ich du er sie es wir ihr man mein meine dein deine
sein seine unser unsere euer eure ihre dies diese dieser dieses diesem diesen jetzt nun dann danach damit dabei dafür
dadurch daher darum deshalb deswegen trotzdem außerdem zudem ebenso auch aber und oder doch denn sondern also so da
hier dort heute morgen gestern bitte danke ja nein okay ok gut super genau klar prima perfekt stimmt richtig falsch
wenn falls weil obwohl während bevor nachdem sobald seit bis ob wie was wer wo wann warum wieso weshalb welche welcher
welches woher wohin womit wofür alle alles viele einige manche mehrere beide jede jeder jedes nur noch schon erst
zuerst zunächst anschließend schließlich zuletzt insgesamt leider übrigens eigentlich natürlich vielleicht
wahrscheinlich sicher wichtig achtung hinweis tipp fazit kurz im am zum zur vom beim ins ans mit ohne für bei nach vor
ab in auf an aus über unter um gegen durch zwischen wegen trotz laut gemäß hallo hey moment sorry entschuldigung gern
gerne lass lasst schau sieh siehe mach nimm gib probier teste öffne starte prüfe installiere kopiere füge ändere
lösche speichere klicke gehe wähle führe erstelle nutze verwende achte denk denke beachte zusammengefasst kurzum
ansonsten sonst stattdessen dazu hierzu hierfür darüber dagegen andererseits einerseits allerdings jedoch immerhin
zwar eben gerade fertig erledigt läuft klappt passt geht gibt ist sind war waren hat haben hatte kann können soll
sollte muss müssen will wird werden wurde wurden würde könnte möchtest willst brauchst hast bist
von etwa circa zirka ungefähr rund knapp fast mindestens höchstens maximal lediglich bloß sogar wieder bereits
""".split())

# Endung einer Ordnungszahl nach Artikel oder Pronomen: „der/die/das 3.“ → dritte, „den/dem/am 3.“ → dritten.
_ENDUNG_E = frozenset("""
der die das dieser diese dieses jener jene jenes jeder jede jedes welcher welche welches derselbe dieselbe dasselbe
ins ans aufs fürs ums übers durchs eine keine meine deine seine ihre unsere eure
""".split())
_ENDUNG_EN = frozenset("""
den dem des am im zum vom beim zur diesem diesen jenem jenen jedem jeden welchem welchen einen einem einer eines
keinen keinem keiner keines meinen meinem meiner meines deinen deinem deiner deines seinen seinem seiner seines
ihren ihrem ihrer ihres unseren unserem unserer unseres euren eurem eurer eures
""".split())
# „ein 2.“ → zweiter (männlich) oder zweites (sächlich): hängt am Nomen.
_ENDUNG_GEMISCHT = frozenset("ein kein mein dein sein ihr unser euer".split())

_DATIV = frozenset("""
mit nach von vom seit aus bei zu in an auf vor unter hinter neben zwischen gegenüber ab binnen innerhalb außerhalb
samt nebst entgegen gemäß laut
""".split())
_AKKUSATIV = frozenset("für durch gegen ohne um über pro je".split())
# Verben, nach denen „1 Fehler“ ein Akkusativ ist: „Ich habe 1 Fehler gefunden“ → „einen Fehler“.
_AKK_VERBEN = frozenset("""
habe hast hat haben habt hatte hattest hatten gibt gab braucht brauche brauchst brauchen benötigt benötige benötigen
dauert dauerte dauern kostet kostete kosten finde findet fand sehe siehst sieht sah erstelle erstellt erstellst
schreibe schreibt nimm nimmt nehme nehmen mache macht machst bekomme bekommt bekommst erhalte erhält erhältst
enthält enthalten liefert liefere zeigt zeige wähle wählt warte wartet spart spare verliert verliere suche sucht
füge fügt ergänze ergänzt
""".split())
# Füllwörter zwischen Verb/Präposition und Zahl: „nach nur 1 Stunde“ zählt wie „nach 1 Stunde“.
_PARTIKEL = frozenset("""
nur noch genau etwa circa zirka ungefähr mindestens höchstens maximal fast knapp rund schon bereits insgesamt lediglich
gerade bloß nochmal nochmals sogar auch also wieder
""".split())

_EIN = {("m", "nom"): "ein", ("m", "akk"): "einen", ("m", "dat"): "einem",
        ("n", "nom"): "ein", ("n", "akk"): "ein", ("n", "dat"): "einem",
        ("f", "nom"): "eine", ("f", "akk"): "eine", ("f", "dat"): "einer"}
_STARK = {"m": "er", "f": "e", "n": "es"}

# Genus ohne Wörterbuch: erst ganze Wörter, dann Wortenden von Komposita („Datenbank“ endet auf „bank“), dann
# Endungen. Der Rest ist männlich. Fehler kosten hier nur eine falsche Artikelendung, nie ein falsches Wort.
_NEUTRUM = """
jahr spiel buch problem projekt objekt subjekt produkt beispiel feld bild wort team gespräch lied programm diagramm
paket modul modell ticket tool skript script repository verzeichnis array token plugin format konto passwort formular
system netz netzwerk gerät gramm kilogramm milligramm prozent promille pfund stück haus land glas signal event detail
profil prinzip rezept konzept zertifikat budget limit recht licht gesicht gericht gewicht werk zeug kind mitglied
jahrzehnt jahrhundert jahrtausend quartal semester halbjahr dutzend schiff boot konzert dach fach loch tuch brot bett
gold geld blatt zelt gesetz geschäft gefühl gebiet geschenk gebot gerücht getränk geschoss fenster zimmer wasser
theater muster ufer wetter lager opfer feuer abenteuer register poster zeitalter mittel segel viertel drittel achtel
fünftel sechstel siebtel neuntel zehntel rätsel kabel siegel möbel bündel kürzel hotel label panel pixel leben wissen
zeichen becken kissen wappen verfahren verhalten vorhaben unternehmen schreiben gebäude gebirge getriebe gelände
gemüse interesse image update upgrade release feature template interface package byte kilobyte megabyte gigabyte
terabyte finale backup setup login dashboard framework directory feedback widget icon emoji layout design theme cookie
backend frontend notebook smartphone tablet display mikrofon terminal menü protokoll attribut dataset sample tupel
abitur wochenende og eg ug dg obergeschoss erdgeschoss untergeschoss dachgeschoss
"""
_NEUTRUM_GENAU = "mal ende auge knie genie ei blei sofa set file essen treffen rennen messer alter issue tor"
_FEMININUM = """
nacht zeit antwort nachricht bank hand stadt welt frau tür kraft arbeit zahl wahl spur uhr form norm regel formel
kugel insel nadel gabel schüssel staffel tafel wurzel mail app shell box person saison mauer nummer feder butter
mutter tochter schwester kammer dauer steuer feier maus burg brust haut wurst angst lust luft macht pflicht schicht
sicht fahrt kunft schrift gestalt flut glut cloud erlaubnis kenntnis erkenntnis finsternis wildnis besorgnis vernunft
frist sekunde urkunde leinwand
"""
_FEMININUM_GENAU = "art not wut post last list wand ader leber oper firma demo info disco map"
_MASKULINUM = """
name käse junge kunde gedanke glaube buchstabe friede wille experte kollege moment string cache node service kuchen
irrtum reichtum champion spion skorpion
"""
_MASKULINUM_GENAU = """
same affe löwe hase bote riese neffe euro zoo kakao espresso peso tango ring stil flur schwur tanz kranz glanz schwanz
opa papa typ brei schrei papagei
"""

_GENUS: dict[str, str] = {}
_KOPF: dict[str, str] = {}
for _liste, _genau, _g in ((_NEUTRUM, _NEUTRUM_GENAU, "n"), (_FEMININUM, _FEMININUM_GENAU, "f"),
                           (_MASKULINUM, _MASKULINUM_GENAU, "m")):
    for _wort in _liste.split():
        _GENUS[_wort] = _KOPF[_wort] = _g
    for _wort in _genau.split():
        _GENUS[_wort] = _g

_GENUS_ENDUNG = (
    ("ling", "m"), ("aum", "m"), ("ismus", "m"),
    ("chen", "n"), ("lein", "n"), ("ment", "n"), ("tum", "n"),
    ("ung", "f"), ("heit", "f"), ("keit", "f"), ("schaft", "f"), ("ion", "f"), ("tät", "f"), ("ik", "f"),
    ("enz", "f"), ("anz", "f"), ("ie", "f"), ("ei", "f"), ("sis", "f"), ("erin", "f"), ("istin", "f"), ("ur", "f"),
    ("um", "n"), ("ma", "n"), ("nis", "n"), ("ett", "n"), ("ing", "n"), ("o", "n"),
    ("a", "f"), ("e", "f"),
)


def _genus(nomen: str) -> str:
    """Geschätztes Genus eines Nomens: 'm', 'f' oder 'n' („Datei“ → f, „Problem“ → n, „Fehler“ → m)."""
    w = nomen.lower().rsplit("-", 1)[-1]
    g = _GENUS.get(w)
    if g:
        return g
    for i in range(1, len(w) - 3):  # längstes bekanntes Wortende zuerst: „Antwort“ vor „Wort“
        g = _KOPF.get(w[i:])
        if g:
            return g
    for endung, g in _GENUS_ENDUNG:
        if w.endswith(endung):
            return g
    return "m"


# ================================================================ Umgebung einer Fundstelle

_TOKEN = re.compile(r"[^\W\d_]+\.?|\d+\.?|[^\w\s]")
_NACHWORT = re.compile(_H + r"+([^\W\d_][\w-]*)")
_ENDE = re.compile(r"\s*$")
_NEUER_SATZ = re.compile(r"\s+([A-ZÄÖÜ][\w-]*)")


def _vorher(s: str, pos: int, anzahl: int = 4) -> list[tuple[str, int]]:
    """Die Tokens vor ``pos`` mit ihrer Position, das nächste zuerst: Wörter (mit Punkt), Zahlen, Satzzeichen."""
    treffer = list(_TOKEN.finditer(s, max(0, pos - 80), pos))
    return [(t.group(), t.start()) for t in reversed(treffer[-anzahl:])]


def _klein(token: str) -> str:
    return token.lower().rstrip(".")


def _nachwort(s: str, ende: int) -> str | None:
    """Das Wort nach ``ende`` (nur über Leerzeichen hinweg, nicht über Satzzeichen)."""
    m = _NACHWORT.match(s, ende)
    return m.group(1) if m else None


def _ist_satzanfang(wort: str | None) -> bool:
    return bool(wort) and wort[0].isupper() and wort.lower() in _SATZANFANG


def _schlusspunkt(s: str, ende: int, modus: int = 1) -> str:
    """Ein verschluckter Punkt („usw.“, „3.“, „Min.“) war zugleich Satzende, wenn danach nichts mehr kommt.

    ``modus`` 1: auch vor einem typischen Satzanfang („am 3. Dann …“); 2: vor jedem großen Wort („usw. Python …“,
    weil nach „usw.“ kein Nomen folgt); 0: nur am Textende.
    """
    if _ENDE.match(s, ende):
        return "."
    if modus:
        m = _NEUER_SATZ.match(s, ende)
        if m and (modus == 2 or m.group(1).lower() in _SATZANFANG):
            return "."
    return ""


def _kasus(vor: list[tuple[str, int]]) -> str:
    """Kasus für „1 + Nomen“ aus dem Wort davor: Präposition oder typisches Verb, sonst Nominativ."""
    for token, _ in vor:
        w = _klein(token)
        if w in _PARTIKEL:
            continue
        if w in _DATIV:
            return "dat"
        if w in _AKKUSATIV or w in _AKK_VERBEN:
            return "akk"
        return "nom"
    return "nom"


def _ein(nomen: str, vor: list[tuple[str, int]], genus: str | None = None) -> str:
    """Unbestimmter Artikel für „1 Nomen“: „eine Minute“, „nach einer Stunde“, „für einen Tag“."""
    return _EIN[(genus or _genus(nomen), _kasus(vor))]


def _ist_etikett(token: str) -> bool:
    """„Seite 1“, „Schritt 3.“: ein großgeschriebenes Nomen direkt vor der Zahl macht sie zur Nummer."""
    return token[:1].isupper() and token[0].isalpha() and token.lower().rstrip(".") not in _SATZANFANG


# ================================================================ Abkürzungen

# (Schreibweise, Aussprache, kann einen Satz beenden). Mehrteilige Abkürzungen auch ohne Leerzeichen („z.B.“), klein
# geschriebene auch am Satzanfang groß („Z. B.“ → „Zum Beispiel“).
_ABKUERZUNGEN = (
    ("z. B.", "zum Beispiel", False), ("d. h.", "das heißt", False), ("u. a.", "unter anderem", False),
    ("u. U.", "unter Umständen", False), ("i. d. R.", "in der Regel", False), ("o. Ä.", "oder Ähnliches", True),
    ("o. ä.", "oder Ähnliches", True), ("u. Ä.", "und Ähnliches", True), ("u. ä.", "und Ähnliches", True),
    ("s. o.", "siehe oben", True), ("s. u.", "siehe unten", True), ("z. T.", "zum Teil", False),
    ("z. Zt.", "zurzeit", True), ("v. a.", "vor allem", False), ("m. E.", "meines Erachtens", False),
    ("i. A.", "im Auftrag", False), ("i. Allg.", "im Allgemeinen", False), ("a. D.", "außer Dienst", True),
    ("v. Chr.", "vor Christus", True), ("n. Chr.", "nach Christus", True), ("u. v. m.", "und vieles mehr", True),
    ("u. s. w.", "und so weiter", True), ("d. J.", "dieses Jahres", True), ("i. H. v.", "in Höhe von", False),
    ("z. Hd.", "zu Händen", False), ("k. A.", "keine Angabe", True), ("p. a.", "pro Jahr", True),
    ("e. V.", "eingetragener Verein", True),
    ("bzw.", "beziehungsweise", False), ("ca.", "circa", False), ("usw.", "und so weiter", True),
    ("usf.", "und so fort", True), ("uvm.", "und vieles mehr", True), ("etc.", "et cetera", True),
    ("Nr.", "Nummer", False), ("Nrn.", "Nummern", False), ("Dr.", "Doktor", False), ("Prof.", "Professor", False),
    ("ggf.", "gegebenenfalls", False), ("ggfs.", "gegebenenfalls", False), ("evtl.", "eventuell", False),
    ("inkl.", "inklusive", False), ("exkl.", "exklusive", False), ("zzgl.", "zuzüglich", False),
    ("vgl.", "vergleiche", False), ("max.", "maximal", False), ("mind.", "mindestens", False),
    ("bspw.", "beispielsweise", False), ("insb.", "insbesondere", False), ("insbes.", "insbesondere", False),
    ("bzgl.", "bezüglich", False), ("ggü.", "gegenüber", False), ("gem.", "gemäß", False), ("lt.", "laut", False),
    ("einschl.", "einschließlich", False), ("allg.", "allgemein", False), ("Abb.", "Abbildung", False),
    ("Kap.", "Kapitel", False), ("Abs.", "Absatz", False), ("Bsp.", "Beispiel", True), ("Anm.", "Anmerkung", False),
    ("Tel.", "Telefon", False), ("Str.", "Straße", True), ("Hrsg.", "Herausgeber", True),
    ("Jh.", "Jahrhundert", True), ("Jhd.", "Jahrhundert", True), ("Jhdt.", "Jahrhundert", True),
    ("gest.", "gestorben", False), ("MwSt.", "Mehrwertsteuer", True), ("Mwst.", "Mehrwertsteuer", True),
    ("vs.", "versus", False),
    # Nach einer Zahl übernimmt der Einheiten-Durchgang („1 Mio.“ → „eine Million“), hier nur ohne Zahl davor.
    ("Mio.", "Millionen", True), ("Mrd.", "Milliarden", True), ("Tsd.", "Tausend", True),
    ("Std.", "Stunde", True), ("Min.", "Minute", True), ("Sek.", "Sekunde", True), ("Stk.", "Stück", True),
)
_NACH_ZAHL = frozenset({"Mio.", "Mrd.", "Tsd.", "Std.", "Min.", "Sek.", "Stk."})
_NUR_KLEIN = frozenset({"max."})  # „Max.“ am Satzende ist meist ein Name
_ABK: dict[str, tuple[str, bool]] = {}


def _abk_muster(form: str) -> str:
    teile = [re.escape(t) for t in form.split(" ")]
    muster = (_H + "?").join(teile)
    if form[0].islower() and form not in _NUR_KLEIN:
        muster = "[" + form[0] + form[0].upper() + "]" + muster[1:]
    return muster


for _form, _wort, _ende in _ABKUERZUNGEN:
    _ABK[_form.replace(" ", "")] = (_wort, _ende)
_ABK_RE = re.compile(r"(?<![\w.])(?:" + "|".join(
    _abk_muster(f) for f, _, _ in sorted(_ABKUERZUNGEN, key=lambda e: -len(e[0]))) + ")")
_ZIFFER_DAVOR = re.compile(r"\d" + _H + r"?$")
_LEER = str.maketrans("", "", " \t\u00a0\u202f\u2009")


def _abk_ersetzen(m: re.Match) -> str:
    s, roh = m.string, m.group()
    schluessel = roh.translate(_LEER)
    eintrag = _ABK.get(schluessel)
    gross = False
    if eintrag is None:
        eintrag = _ABK.get(schluessel[0].lower() + schluessel[1:])
        gross = True
        if eintrag is None:
            return roh
    if schluessel in _NACH_ZAHL and _ZIFFER_DAVOR.search(s, max(0, m.start() - 3), m.start()):
        return roh
    wort, satzende = eintrag
    if gross:
        wort = wort[0].upper() + wort[1:]
    return wort + _schlusspunkt(s, m.end(), 2 if satzende else 0)


# Kürzel, die nur vor einer Zahl eindeutig sind: „S. 12“ (aber „s. o.“), „min. 5“ (aber „5 min.“), „Tab. 2“ (aber
# die Tab-Taste).
_VOR_ZAHL_WORT = {"S": "Seite", "Art": "Artikel", "Bd": "Band", "Tab": "Tabelle", "min": "mindestens",
                  "Min": "Mindestens"}
_VOR_ZAHL_RE = re.compile(r"(?<![\w.])(S|Art|Bd|Tab|min|Min)\.(?=" + _H + r"?\d)")
_FOLGENDE_RE = re.compile(r"(?<=\d)(" + _H + r"+)ff?\.")
_ANREDE_RE = re.compile(r"(?<![\w.])(Hrn|Hr|Fr|St)\.(?=" + _H + r"+[A-ZÄÖÜ])")
_ANREDE = {"Hrn": "Herrn", "Hr": "Herr", "Fr": "Frau", "St": "Sankt"}
_GEB_RE = re.compile(r"(?<![\w.])geb\.")
_SOG_RE = re.compile(r"(?<![\w.])([sS])og\.")
_STRASSE_RE = re.compile(r"(?<![\w.])([A-ZÄÖÜ][a-zäöüß]+)str\.")
_NUMMER_RE = re.compile(r"(?<![\w.])(?:Tel\.-Nr\.|([A-ZÄÖÜ][a-zäöüß]+)nr\.)")

_WOCHENTAG = {"Mo": "Montag", "Di": "Dienstag", "Mi": "Mittwoch", "Do": "Donnerstag", "Fr": "Freitag",
              "Sa": "Samstag", "So": "Sonntag"}
_WOCHENTAGE_LANG = frozenset(w.lower() for w in _WOCHENTAG.values())
_WT = r"(Mo|Di|Mi|Do|Fr|Sa|So)"
# „Mo–Fr“, „Mo. bis Fr.“, „Di. und Do.“ (bei „und“/„oder“ nur mit Punkten, sonst wäre „So und so“ ein Sonntag)
_WT_BEREICH_RE = re.compile(r"(?<![\w.])" + _WT + r"(\.?)(" + _H + r"*[–—-]" + _H + r"*|" + _H
                            + r"+(?:bis|und|oder)" + _H + r"+)" + _WT + r"(\.?)(?![\w])")
_WT_DATUM_RE = re.compile(r"(?<![\w.])" + _WT + r"\.(?=,|" + _H + r"*\d)")
_WT_NACH_RE = re.compile(r"\b(am|Am|bis|Bis|ab|Ab|jeden|Jeden|vom|Vom)(" + _H + r"+)" + _WT + r"\.")


def _abkuerzungen(t: str) -> str:
    t = _WT_BEREICH_RE.sub(_wt_bereich_ersetzen, t)
    if "." not in t:
        return t
    t = _WT_DATUM_RE.sub(lambda m: _WOCHENTAG[m.group(1)], t)
    t = _WT_NACH_RE.sub(lambda m: m.group(1) + m.group(2) + _WOCHENTAG[m.group(3)]
                        + _schlusspunkt(m.string, m.end()), t)
    t = _VOR_ZAHL_RE.sub(_vor_zahl_ersetzen, t)
    t = _FOLGENDE_RE.sub(lambda m: m.group(1) + "folgende" + _schlusspunkt(m.string, m.end()), t)
    t = _ANREDE_RE.sub(_anrede_ersetzen, t)
    t = _GEB_RE.sub(lambda m: "geborene" if (_nachwort(m.string, m.end()) or "a")[0].isupper() else "geboren", t)
    t = _SOG_RE.sub(_sog_ersetzen, t)
    t = _STRASSE_RE.sub(lambda m: m.group(1) + "straße" + _schlusspunkt(m.string, m.end()), t)
    t = _NUMMER_RE.sub(lambda m: (m.group(1) or "Telefon") + "nummer", t)  # „Hausnr.“, „Tel.-Nr.“
    return _ABK_RE.sub(_abk_ersetzen, t)


def _wt_bereich_ersetzen(m: re.Match) -> str:
    """„Mo–Fr“ → „Montag bis Freitag“, „Mo. bis Fr.“ → „Montag bis Freitag“, „Di. und Do.“ → „Dienstag und …“."""
    wort = m.group(3).strip()
    if wort in ("und", "oder") and not (m.group(2) and m.group(5)):
        return m.group()
    if wort not in ("bis", "und", "oder"):
        wort = "bis"  # Strich
    return (_WOCHENTAG[m.group(1)] + " " + wort + " " + _WOCHENTAG[m.group(4)]
            + (_schlusspunkt(m.string, m.end()) if m.group(5) else ""))


def _vor_zahl_ersetzen(m: re.Match) -> str:
    if m.group(1) in ("min", "Min") and _ZIFFER_DAVOR.search(m.string, max(0, m.start() - 3), m.start()):
        return m.group()  # „5 min. 3 s“: Einheit, nicht „mindestens“
    return _VOR_ZAHL_WORT[m.group(1)]


def _anrede_ersetzen(m: re.Match) -> str:
    if m.group(1) == "St" and _ZIFFER_DAVOR.search(m.string, max(0, m.start() - 3), m.start()):
        return m.group()  # „3 St. Äpfel“ sind Stück
    return _ANREDE[m.group(1)]


def _sog_ersetzen(m: re.Match) -> str:
    """„der sog. Cache“ → „der sogenannte Cache“, „einen sog. Cache“ → „einen sogenannten Cache“."""
    endung = _artikel_endung(_vorher(m.string, m.start()), _nachwort(m.string, m.end())) or "e"
    return m.group(1) + "ogenannt" + endung


def _artikel_endung(vor: list[tuple[str, int]], nomen: str | None) -> str | None:
    """Adjektivendung nach Artikel oder Pronomen davor („am“ → en, „die“ → e, „ein“ → er/es); None ohne Artikel."""
    if not vor:
        return None
    w = _klein(vor[0][0])
    if w == "der" and len(vor) > 1 and _klein(vor[1][0]) in _DATIV:
        return "en"  # „in der 3. Reihe“: Dativ
    if w in _ENDUNG_E:
        return "e"
    if w in _ENDUNG_EN:
        return "en"
    if w in _ENDUNG_GEMISCHT:
        return "es" if nomen and _genus(nomen) == "n" else "er"
    return None


# ================================================================ Römische Zahlen

_ROEMISCH_RE_TEXT = r"X{0,3}(?:IX|IV|V?I{0,3})"
_ROEMISCH_GUELTIG = re.compile(_ROEMISCH_RE_TEXT)
_ROEM = {"I": 1, "V": 5, "X": 10}


def _roemisch_wert(r: str) -> int | None:
    if not r or not _ROEMISCH_GUELTIG.fullmatch(r):
        return None
    wert = 0
    for i, c in enumerate(r):
        v = _ROEM[c]
        wert += -v if i + 1 < len(r) and _ROEM[r[i + 1]] > v else v
    return wert


# Nur nach diesen Wörtern ist „V“ sicher eine Zahl und kein Buchstabe („Plan B“, „Vitamin C“ bleiben).
_ROEM_NACH_RE = re.compile(
    r"\b(Kapitel|Teil|Band|Akt|Szene|Abschnitt|Anhang|Buch|Typ|Stufe|Phase|Level|Staffel|Folge|Episode|Klasse|Liga|"
    r"Runde|Paragraf|Paragraph|Artikel|Absatz|Gruppe|Kategorie|Schritt|Anlage|Abbildung|Tabelle)(" + _H
    + r"+)([IVX]{1,7})(?![\w/])")
_HERRSCHER_M = ("Ludwig|Heinrich|Karl|Friedrich|Wilhelm|Otto|Konrad|Rudolf|Leopold|Ferdinand|Maximilian|Franz|Joseph|"
                "Josef|Johann|Johannes|Georg|Eduard|Richard|Louis|Napoleon|Pius|Benedikt|Gregor|Innozenz|Leo|Paul|"
                "Clemens|Urban|Bonifatius|Alexander|Peter|Iwan|Nikolaus|Christian|Gustav|Philipp|Edward|Henry|George|"
                "Charles|James|William|Albert|Juan|Carlos|Felipe|Sigismund|Lothar|Ottokar|Kasimir")
_HERRSCHER_F = "Elisabeth|Elizabeth|Maria|Katharina|Viktoria|Victoria|Christina|Johanna|Isabella|Margarethe|Mary|Anna"
_HERRSCHER_RE = re.compile(r"\b(" + _HERRSCHER_M + "|" + _HERRSCHER_F + r")(s?)(" + _H
                           + r"+)([IVX]{1,7})(\.?)(?![\w])")
_WEIBLICH = frozenset(_HERRSCHER_F.split("|"))


def _roem_nach_ersetzen(m: re.Match) -> str:
    r = m.group(3)
    wert = _roemisch_wert(r)
    if wert is None or r == "X":  # „Teil X“ ist meist ein Platzhalter
        return m.group()
    return m.group(1) + m.group(2) + zahl(wert)


def _herrscher_ersetzen(m: re.Match) -> str:
    """„Ludwig XIV.“ → „Ludwig der Vierzehnte“, „unter Ludwig XIV.“ → „unter Ludwig dem Vierzehnten“."""
    wert = _roemisch_wert(m.group(4))
    if wert is None:
        return m.group()
    weiblich = m.group(1) in _WEIBLICH
    vor = _vorher(m.string, m.start(), 2)
    w = _klein(vor[0][0]) if vor else ""
    if m.group(2):
        artikel, endung = ("der", "en") if weiblich else ("des", "en")  # „Ludwigs XIV.“: Genitiv
    elif w in _DATIV:
        artikel, endung = ("der", "en") if weiblich else ("dem", "en")
    elif w in _AKKUSATIV:
        artikel, endung = ("die", "e") if weiblich else ("den", "en")
    else:
        artikel, endung = ("die", "e") if weiblich else ("der", "e")
    wort = ordinal(wert, endung)
    schluss = _schlusspunkt(m.string, m.end()) if m.group(5) else ""
    return m.group(1) + m.group(2) + m.group(3) + artikel + " " + wort[0].upper() + wort[1:] + schluss


def _roemisch(t: str) -> str:
    if "I" not in t and "V" not in t and "X" not in t:
        return t
    t = _ROEM_NACH_RE.sub(_roem_nach_ersetzen, t)
    return _HERRSCHER_RE.sub(_herrscher_ersetzen, t)


# ================================================================ Datum

_MONATE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November",
           "Dezember")
_MONAT_NR = {name.lower(): i for i, name in enumerate(_MONATE, 1)}
_MONAT_NR.update({"jänner": 1, "jan": 1, "feb": 2, "mär": 3, "mrz": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8,
                  "sep": 9, "sept": 9, "okt": 10, "nov": 11, "dez": 12})
_MONAT = (r"(?:(?:Januar|Jänner|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)"
          r"(?![\w])|(?:Jan|Feb|Mär|Mrz|Apr|Jun|Jul|Aug|Sept|Sep|Okt|Nov|Dez)\.)")

# Nach diesen Wörtern steht der Tag im Dativ oder Akkusativ: „am vierzehnten“, „bis zum“, „für den vierzehnten“.
_DATUM_EN = frozenset("""
am vom zum beim dem den des bis ab seit vor nach zwischen für gegen einschließlich inklusive jeden jedem diesem diesen
""".split())
_UND = frozenset({"und", "oder", "sowie", "bzw", "beziehungsweise", ",", "–", "-", "—", "&"})
# Vor einer Version stehen solche Wörter; „Python 3.12.“ ist kein dritter Dezember.
_VERSION_VOR = frozenset("""
version versionen release python node java php ruby go rust swift kotlin typescript javascript macos ios android
ubuntu debian fedora linux kernel chrome firefox safari postgres postgresql mysql redis docker npm pip xcode cuda
django react vue angular numpy pandas pytorch torch tensorflow update patch build sdk gcc clang llvm openssl git bash
zsh windows office unity qt electron mlx v
""".split())
# Ein Tag ohne Jahr („3.10.“) ist nur in solchem Umfeld ein Datum, sonst eher eine Gliederung oder Version.
_DATUM_VOR = _DATUM_EN | {"der", "heute", "morgen", "gestern", "stichtag", "datum", "termin", "frist", "deadline",
                          "stand", "spätestens", "frühestens", "ab", "bis"} | _WOCHENTAGE_LANG
# Ohne Schlusspunkt („3.10“) nur nach diesen Wörtern ein Datum; nach „ab“, „bis“, „nach“ ist es eher eine Uhrzeit
# („ab 8.10 Uhr“) oder eine Dezimalzahl („nach 1.5 Jahren“).
_DATUM_OHNE_PUNKT = frozenset({"am", "vom", "zum", "beim", "dem", "den", "der"})

_VORIGES_DATUM = re.compile(r"(?:\d{1,2}\.(?:\d{1,2}\.(?:\d{2,4})?)?|\d{1,2}\." + _H + r"*" + _MONAT + r"(?:" + _H
                            + r"+\d{4})?)" + _H + r"*$")
_ORDINALWORT_DAVOR = re.compile(r"(?:erst|zweit|dritt|viert|fünft|sechst|siebt|acht|neunt|zehnt|elft|zwölft|zigst|"
                                r"ßigst)(e|en|er)(?:" + _H + r"+[A-ZÄÖÜ][a-zäöü]+)?" + _H + r"*$")


def _datum_kontext(s: str, pos: int, tiefe: int = 0) -> tuple[str, str]:
    """(Einschub, Endung) für einen Tag an ``pos``.

    „14.11.“ → ("", "er"), „am 14.11.“ → ("", "en"), „der 14.11.“ → ("", "e"),
    „am Samstag, 14.11.“ → ("dem ", "en"), „am 3. und 4. Mai“: Das zweite Datum übernimmt die Endung des ersten.
    """
    vor = _vorher(s, pos, 3)
    if not vor:
        return "", "er"
    w = _klein(vor[0][0])
    if w == "," and len(vor) > 1 and _klein(vor[1][0]) in _WOCHENTAGE_LANG:
        return ("dem ", "en") if len(vor) > 2 and _klein(vor[2][0]) == "am" else ("", "er")
    if w in _DATUM_EN:
        return "", "en"
    if w == "der":
        return "", "e"
    if w in _UND and tiefe < 3:
        bindewort = vor[0][1]
        frueher = _VORIGES_DATUM.search(s, max(0, bindewort - 40), bindewort)
        if frueher:
            return "", _datum_kontext(s, frueher.start(), tiefe + 1)[1]
        wort = _ORDINALWORT_DAVOR.search(s, max(0, bindewort - 40), bindewort)
        if wort:
            return "", wort.group(1)
    return "", "er"


def _datum_text(tag: int, monat: int | None, jahr_: int | None, endung: str) -> str:
    text = ordinal(tag, endung)
    if monat:
        text += " " + _MONATE[monat - 1]
    if jahr_ is not None:
        text += " " + jahr(jahr_)
    return text


def _gueltig(tag: int, monat: int) -> bool:
    return 1 <= tag <= 31 and 1 <= monat <= 12


def _jahr_aus(text: str | None) -> int | None:
    if not text:
        return None
    n = int(text)
    if len(text) == 2:
        n += 2000 if n < 50 else 1900
    return n


def _uhrzeit_text(h: int, minute: int, sekunde: int = 0) -> str:
    text = ("ein" if h == 1 else zahl(h)) + " Uhr"
    if minute:
        text += " " + zahl(minute)
    if sekunde:
        text += " und " + ("eine Sekunde" if sekunde == 1 else zahl(sekunde) + " Sekunden")
    return text


_ISO_RE = re.compile(r"(?<![\w.:/-])(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?"
                     r"(?:Z|[+-]\d{2}:?\d{2})?)?(?![\w-]|\.\d)")
_BEREICH_ZAHL_RE = re.compile(r"(?<![\w.,])(\d{1,2})\." + _H + r"*[–—-]" + _H + r"*(\d{1,2})\." + _H
                              + r"?(\d{1,2})\.(?:" + _H + r"?(\d{4})|(\d{2}))?(?![\w]|[.,]\d)")
_BEREICH_NAME_RE = re.compile(r"(?<![\w.,])(\d{1,2})\." + _H + r"*(?:[–—-]|bis)" + _H + r"*(\d{1,2})\." + _H
                              + r"*(" + _MONAT + r")(?:" + _H + r"+(\d{4})(?![\d]|[.,]\d))?")
_BEREICH_VOLL_RE = re.compile(r"(?<![\w.,])(\d{1,2})\.(\d{1,2})\.(\d{4})?" + _H + r"*[–—-]" + _H
                              + r"*(\d{1,2})\.(\d{1,2})\.(?:" + _H + r"?(\d{4})|(\d{2}))?(?![\w]|[.,]\d)")
_DATUM_VOLL_RE = re.compile(r"(?<![\w.,:/])(\d{1,2})\." + _H + r"?(\d{1,2})\.(?:" + _H + r"?(\d{4})|(\d{2}))"
                            r"(?![\w]|[.,:]\d|" + _H + r"*Uhr)")
_DATUM_NAME_RE = re.compile(r"(?<![\w.,])(\d{1,2})\." + _H + r"*(" + _MONAT + r")(?:" + _H
                            + r"+(\d{4})(?![\d]|[.,]\d))?")
_DATUM_TM_RE = re.compile(r"(?<![\w.,:/])(\d{1,2})\." + _H + r"?(\d{1,2})(\.?)(?![\w]|[.,:]?\d)")


def _iso_ersetzen(m: re.Match) -> str:
    j, mo, t = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not _gueltig(t, mo):
        return m.group()
    einschub, endung = _datum_kontext(m.string, m.start())
    text = einschub + _datum_text(t, mo, j, endung)
    if m.group(4):
        h, mi = int(m.group(4)), int(m.group(5))
        if h <= 24 and mi <= 59:
            text += ", " + _uhrzeit_text(h, mi, int(m.group(6) or 0))
    return text


def _bereich_zahl_ersetzen(m: re.Match) -> str:
    """„14.–16.11.2026“ → „vierzehnter bis sechzehnter November zweitausendsechsundzwanzig“."""
    t1, t2, mo = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (_gueltig(t1, mo) and _gueltig(t2, mo)):
        return m.group()
    einschub, endung = _datum_kontext(m.string, m.start())
    return (einschub + ordinal(t1, endung) + " bis " + _datum_text(t2, mo, _jahr_aus(m.group(4) or m.group(5)),
                                                                    endung))


def _bereich_name_ersetzen(m: re.Match) -> str:
    """„vom 14. bis 16. November“ → „vom vierzehnten bis sechzehnten November“."""
    t1, t2 = int(m.group(1)), int(m.group(2))
    mo = _MONAT_NR[m.group(3).rstrip(".").lower()]
    if not (_gueltig(t1, mo) and _gueltig(t2, mo)):
        return m.group()
    einschub, endung = _datum_kontext(m.string, m.start())
    text = einschub + ordinal(t1, endung) + " bis " + _datum_text(t2, mo, _jahr_aus(m.group(4)), endung)
    if m.group(3).endswith(".") and not m.group(4):
        text += _schlusspunkt(m.string, m.end())
    return text


def _bereich_voll_ersetzen(m: re.Match) -> str:
    """„14.11.–16.11.2026“ → „vierzehnter November bis sechzehnter November zweitausendsechsundzwanzig“."""
    t1, mo1, t2, mo2 = int(m.group(1)), int(m.group(2)), int(m.group(4)), int(m.group(5))
    if not (_gueltig(t1, mo1) and _gueltig(t2, mo2)):
        return m.group()
    einschub, endung = _datum_kontext(m.string, m.start())
    j1, j2 = _jahr_aus(m.group(3)), _jahr_aus(m.group(6) or m.group(7))
    if mo1 == mo2 and j1 is None:
        erstes = ordinal(t1, endung)  # gleicher Monat: „vierzehnter bis sechzehnter November“
    else:
        erstes = _datum_text(t1, mo1, j1, endung)
    return einschub + erstes + " bis " + _datum_text(t2, mo2, j2, endung)


def _datum_voll_ersetzen(m: re.Match) -> str:
    """„14.11.2026“ → „vierzehnter November zweitausendsechsundzwanzig“, „am 14.11.26“ → „am vierzehnten …“."""
    roh_t, roh_m = m.group(1), m.group(2)
    t, mo = int(roh_t), int(roh_m)
    if not _gueltig(t, mo):
        return m.group()
    if m.group(4):  # zweistelliges Jahr: „1.2.24“ ist eher eine Version, „01.02.24“ ein Datum
        vor = _vorher(m.string, m.start(), 1)
        if (len(roh_t) == 1 and len(roh_m) == 1) or (vor and _klein(vor[0][0]) in _VERSION_VOR):
            return m.group()
    einschub, endung = _datum_kontext(m.string, m.start())
    return einschub + _datum_text(t, mo, _jahr_aus(m.group(3) or m.group(4)), endung)


def _datum_name_ersetzen(m: re.Match) -> str:
    """„3. Mai“ → „dritter Mai“, „am 3. Mai 2025“ → „am dritten Mai zweitausendfünfundzwanzig“."""
    t = int(m.group(1))
    mo = _MONAT_NR[m.group(2).rstrip(".").lower()]
    if not _gueltig(t, mo):
        return m.group()
    einschub, endung = _datum_kontext(m.string, m.start())
    text = einschub + _datum_text(t, mo, _jahr_aus(m.group(3)), endung)
    if m.group(2).endswith(".") and not m.group(3):
        text += _schlusspunkt(m.string, m.end())
    return text


def _datum_tm_ersetzen(m: re.Match) -> str:
    """„am 3.10.“ → „am dritten Oktober“. Ohne Datumsumfeld bleibt es stehen (Version „3.12“, Gliederung „1.2.“)."""
    t, mo = int(m.group(1)), int(m.group(2))
    if not _gueltig(t, mo):
        return m.group()
    s = m.string
    vor = _vorher(s, m.start(), 3)
    w = _klein(vor[0][0]) if vor else ""
    punkt = bool(m.group(3))
    if any(_klein(tok) in _VERSION_VOR for tok, _ in vor[:2]):
        return m.group()
    if punkt:
        datum = (not vor or w in _DATUM_VOR or w == ":"
                 or (w == "," and len(vor) > 1 and _klein(vor[1][0]) in _WOCHENTAGE_LANG)
                 or (w in _UND and _VORIGES_DATUM.search(s, max(0, vor[0][1] - 40), vor[0][1]) is not None))
    else:  # ohne Schlusspunkt nur nach Artikel („am 3.10“, „bis zum 3.10“), nicht „ab 8.10 Uhr“, „nach 1.5 Jahren“
        datum = (w in _DATUM_OHNE_PUNKT and not _EINHEIT_DANACH.match(s, m.end())
                 and not _NOMEN_DANACH.match(s, m.end()))
    if not datum:
        return m.group()
    einschub, endung = _datum_kontext(s, m.start())
    text = einschub + _datum_text(t, mo, None, endung)
    if punkt:
        text += _schlusspunkt(s, m.end())
    return text


def _daten(t: str) -> str:
    if "-" in t:
        t = _ISO_RE.sub(_iso_ersetzen, t)
    if "." not in t:
        return t
    t = _BEREICH_ZAHL_RE.sub(_bereich_zahl_ersetzen, t)
    t = _BEREICH_NAME_RE.sub(_bereich_name_ersetzen, t)
    t = _BEREICH_VOLL_RE.sub(_bereich_voll_ersetzen, t)
    t = _DATUM_VOLL_RE.sub(_datum_voll_ersetzen, t)
    t = _DATUM_NAME_RE.sub(_datum_name_ersetzen, t)
    return _DATUM_TM_RE.sub(_datum_tm_ersetzen, t)


# ================================================================ Telefonnummern, IBAN, Ziffernketten

_TEL_INT_RE = re.compile(r"(?<![\w+])\+(\d{1,3})((?:" + _H + r"?(?:\(0\)|\d+)|" + _H + r"?[/–-]" + _H
                         + r"?\d+)+)(?![\w]|[.,:]\d)")
_TEL_NAT_RE = re.compile(r"(?<![\w.,:/+])(?<!\d[ \u00a0\u202f\u2009])(\(?0\d{2,5}\)?(?:" + _H + r"?[/–-]" + _H + r"?|" + _H + r")\d{2,}(?:(?:"
                         + _H + r"|-)\d+)*)(?![\w]|[.,:]\d)")
_IBAN_RE = re.compile(r"\b([A-Z]{2})(\d{2})((?:" + _H + r"?[0-9A-Z]{4}){3,8}(?:" + _H + r"?[0-9A-Z]{1,3})?)(?![\w])")
_GRUPPE = re.compile(r"\(0\)|\d+")
_KETTE_RE = re.compile(r"(?<![\w.,-])\d+(?:-\d+){2,}(?![\w-]|[.,]\d)")


def _tel_text(teil: str) -> str:
    return ", ".join("null" if g == "(0)" else ziffern(g) for g in _GRUPPE.findall(teil))


def _tel_int_ersetzen(m: re.Match) -> str:
    if sum(c.isdigit() for c in m.group(2)) < 5:
        return m.group()  # „+5 Punkte“ ist ein Vorzeichen
    return "plus " + _tel_text(m.group(1) + " " + m.group(2))


def _tel_nat_ersetzen(m: re.Match) -> str:
    if sum(c.isdigit() for c in m.group(1)) < 6:
        return m.group()
    return _tel_text(m.group(1))


def _iban_ersetzen(m: re.Match) -> str:
    gruppen = [m.group(2)] + re.findall(r"[0-9A-Z]+", m.group(3))
    return m.group(1) + " " + ", ".join(" ".join(_EINER[int(c)] if c.isdigit() else c for c in g) for g in gruppen)


# Tausender mit Leerzeichen (DIN 5008: „10 000“, auch geschützt oder schmal) werden wie „10.000“ gelesen, nicht als
# „zehn null null null“. Telefonnummern sind dann schon Wörter; nach „Tel.“ oder „PIN“ bleiben die Gruppen stehen.
_LEER_TAUSENDER_RE = re.compile(r"(?<![\d.,])\d{1,3}(?:[ \u00a0\u202f\u2009]\d{3})+(?!\d)")
_LEER_ZEICHEN_RE = re.compile(r"[ \u00a0\u202f\u2009]")


def _leer_tausender_ersetzen(m: re.Match) -> str:
    vor = [tok for tok in _vorher(m.string, m.start(), 2) if tok[0] != ":"]
    if vor and _klein(vor[0][0]) in _ZIFFERN_VOR:
        return m.group()
    return _LEER_ZEICHEN_RE.sub(".", m.group())


def _telefon(t: str) -> str:
    if "+" in t:
        t = _TEL_INT_RE.sub(_tel_int_ersetzen, t)
    t = _IBAN_RE.sub(_iban_ersetzen, t)
    if "0" in t:
        t = _TEL_NAT_RE.sub(_tel_nat_ersetzen, t)
    if "-" in t:  # ISBN, Bestellnummern: „978-3-16-148410-0“ in Gruppen mit kurzer Pause
        t = _KETTE_RE.sub(lambda m: m.group().replace("-", ", "), t)
    return t


# ================================================================ Einheiten (für Bereiche und Zahlen mit Einheit)

# Kürzel: (Einzahl, Mehrzahl, Genus). Nur nach einer Zahl, damit „m“ oder „s“ als Buchstabe stehen bleiben.
_EINHEITEN: dict[str, tuple[str, str, str]] = {}


def _einheit(kuerzel: str, einzahl: str, mehrzahl: str | None = None, genus: str = "m") -> None:
    for k in kuerzel.split("|"):
        _EINHEITEN[k] = (einzahl, mehrzahl or einzahl, genus)


for _k, _e in (("km", "Kilometer"), ("m", "Meter"), ("dm", "Dezimeter"), ("cm", "Zentimeter"), ("mm", "Millimeter"),
               ("µm|μm", "Mikrometer"), ("nm", "Nanometer"), ("km²", "Quadratkilometer"), ("m²|qm", "Quadratmeter"),
               ("cm²", "Quadratzentimeter"), ("m³", "Kubikmeter"), ("cm³|ccm", "Kubikzentimeter"), ("l", "Liter"),
               ("ml", "Milliliter"), ("cl", "Zentiliter"), ("dl", "Deziliter"), ("hl", "Hektoliter")):
    _einheit(_k, _e)
_einheit("km/h", "Kilometer pro Stunde")
_einheit("m/s", "Meter pro Sekunde")
for _k, _e in (("kg", "Kilogramm"), ("g", "Gramm"), ("mg", "Milligramm"), ("µg|μg", "Mikrogramm"),
               ("kB|KB", "Kilobyte"), ("MB", "Megabyte"), ("GB", "Gigabyte"), ("TB", "Terabyte"), ("PB", "Petabyte"),
               ("KiB", "Kibibyte"), ("MiB", "Mebibyte"), ("GiB", "Gibibyte"), ("TiB", "Tebibyte"), ("Bit|bit", "Bit"),
               ("kbit", "Kilobit"), ("Mbit", "Megabit"), ("Gbit", "Gigabit"), ("Hz", "Hertz"), ("kHz", "Kilohertz"),
               ("MHz", "Megahertz"), ("GHz", "Gigahertz"), ("W", "Watt"), ("kW", "Kilowatt"), ("MW", "Megawatt"),
               ("mW", "Milliwatt"), ("GW", "Gigawatt"), ("V", "Volt"), ("mV", "Millivolt"), ("kV", "Kilovolt"),
               ("A", "Ampere"), ("mA", "Milliampere"), ("px", "Pixel"), ("dB", "Dezibel"), ("Stk.|St.", "Stück")):
    _einheit(_k, _e, genus="n")
for _k, _e in (("kbit/s|kbps", "Kilobit"), ("Mbit/s|Mbps", "Megabit"), ("Gbit/s|Gbps", "Gigabit"),
               ("kB/s|KB/s", "Kilobyte"), ("MB/s", "Megabyte"), ("GB/s", "Gigabyte")):
    _einheit(_k, _e + " pro Sekunde", genus="n")
_einheit("°C|° C", "Grad Celsius")
_einheit("°F|° F", "Grad Fahrenheit")
_einheit("°", "Grad")
_einheit("t", "Tonne", "Tonnen", "f")
_einheit("ms", "Millisekunde", "Millisekunden", "f")
_einheit("µs|μs", "Mikrosekunde", "Mikrosekunden", "f")
_einheit("ns", "Nanosekunde", "Nanosekunden", "f")
_einheit("s|sek|sek.|Sek|Sek.|sec", "Sekunde", "Sekunden", "f")
_einheit("min|Min|Min.", "Minute", "Minuten", "f")
_einheit("h|Std|Std.|std", "Stunde", "Stunden", "f")
_einheit("Wh", "Wattstunde", "Wattstunden", "f")
_einheit("kWh", "Kilowattstunde", "Kilowattstunden", "f")
_einheit("MWh", "Megawattstunde", "Megawattstunden", "f")
_einheit("mAh", "Milliamperestunde", "Milliamperestunden", "f")
_einheit("kcal", "Kilokalorie", "Kilokalorien", "f")
_einheit("fps|FPS", "Bild pro Sekunde", "Bilder pro Sekunde", "n")
_einheit("U/min|rpm", "Umdrehung pro Minute", "Umdrehungen pro Minute", "f")
_einheit("Mio.|Mio", "Million", "Millionen", "f")
_einheit("Mrd.|Mrd", "Milliarde", "Milliarden", "f")
_einheit("Bio.", "Billion", "Billionen", "f")
_einheit("Tsd.", "Tausend", "Tausend", "n")

_EINHEIT_ALT = "|".join(re.escape(k) for k in sorted(_EINHEITEN, key=len, reverse=True))
_EINHEIT_DANACH = re.compile(_H + r"?(?:%|‰|€|\$|(?:" + _EINHEIT_ALT + r")(?![\w]))")
# Eine Zahl, wie sie vor Einheit, Prozent oder Währung steht: „1.250“, „3,5“, „1.5“, „20“.
_ZAHL = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?"


# ================================================================ Bereiche: „3-5“, „10–20 %“, „1618–1648“

_BEREICH_RE = re.compile(r"(?<![\w.,:])(?<!\d-)(\d+(?:[.,:]\d+)*)((?:" + _H + r"?(?:%|‰|€|Uhr(?![\w])|(?:"
                         + _EINHEIT_ALT + r")(?![\w])))?)(" + _H + r"*)([–—‒-])(" + _H
                         + r"*)(\d+(?:[.,:]\d+)*)(?![\d]|[.,:]\d|-\d)")
_GLEICH_DANACH = re.compile(_H + r"*=")
_NOMEN_DANACH = re.compile(_H + r"*(?:[A-ZÄÖÜ€$%°]|(?:" + _EINHEIT_ALT + r")(?![\w]))")


def _wert(text: str) -> float | None:
    try:
        if _TAUSENDER.fullmatch(text):
            return float(text.replace(".", ""))
        return float(text.replace(",", "."))
    except ValueError:
        return None


def _bereich_ersetzen(m: re.Match) -> str:
    a, einheit, links, strich, rechts, b = m.groups()
    s = m.string
    if strich == "-" and bool(links) != bool(rechts):
        return m.group()  # „10 -3“: Vorzeichen, kein Bereich
    if _GLEICH_DANACH.match(s, m.end()):
        wort = "minus"
    elif ":" in a or ":" in b:
        wort = "bis"
    elif strich == "-" and not links and len(b) >= 3 and b[0] == "0":
        return a + einheit + ", " + b  # „4711-0815“: Nummer, kein Bereich
    elif strich != "-":
        wort = "bis"
    else:
        va, vb = _wert(a), _wert(b)
        wort = "bis" if va is not None and vb is not None and va < vb else "minus"
    if (wort == "bis" and not einheit and len(a) == 4 and len(b) == 4 and a.isdigit() and b.isdigit()
            and 1100 <= int(a) < int(b) <= 2099 and not _NOMEN_DANACH.match(s, m.end())):
        return jahr(int(a)) + " bis " + jahr(int(b))  # Jahresbereich: „1618–1648“
    if wort == "bis" and not einheit and _UHR_DANACH.match(s, m.end()):
        uhr = re.fullmatch(r"(\d{1,2})\.(\d{2})", a)
        if uhr and int(uhr.group(1)) <= 24 and int(uhr.group(2)) <= 59:
            a = a.replace(".", ":")  # „9.30–17 Uhr“: Uhrzeit, die der Uhrzeit-Durchgang danach liest
    return a + einheit + " " + wort + " " + b


# ================================================================ Uhrzeiten und Verhältnisse

_UHRZEIT_RE = re.compile(r"(?<![\w.:,])(\d{1,2}):(\d{2})(?::(\d{2}))?(?![\d:]|[.,]\d)((?:" + _H
                         + r"*(?:Uhr|h|Std\.?|Stunden?|min|Min\.?|Minuten?)(?![\w]))?)")
_UHR_PUNKT_RE = re.compile(r"(?<![\w.,:])(\d{1,2})\.(\d{2})" + _H + r"*Uhr(?![\w])")
_UM_PUNKT_RE = re.compile(r"\b([Uu]m|[Gg]egen|[Aa]b|[Bb]is|[Vv]on)(" + _H + r"+)(\d{1,2})\.(\d{2})(?![\d]|\.\d)")
_UHR_MINUTE_RE = re.compile(r"(?<![\w.,:])(\d{1,2})" + _H + r"*Uhr" + _H + r"+(\d{2})(?![\d]|[.,:]\d)")
_UHR_RE = re.compile(r"(?<![\w.,:])(\d{1,2})" + _H + r"*Uhr(?![\w])")
_VERHAELTNIS_RE = re.compile(r"(?<![\w.:,])(\d+):(\d{1,3}(?:\.\d{3})+|\d+)(?![\d:]|[.,]\d)")  # auch „1:25.000“
_UHR_DANACH = re.compile(_H + r"*Uhr(?![\w])")


def _uhrzeit_ersetzen(m: re.Match) -> str:
    """„18:57“ → „achtzehn Uhr siebenundfünfzig“; „2:15 min“ ist eine Dauer: „zwei Minuten fünfzehn“."""
    h, mi, sek = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    einheit = m.group(4).strip().rstrip(".")
    if mi > 59 or sek > 59:
        return m.group()
    if einheit and einheit != "Uhr":
        stunden = einheit in ("h", "Std", "Stunde", "Stunden")
        if not stunden and h == 0:  # „0:45 min“ → „fünfundvierzig Sekunden“
            text = "eine Sekunde" if mi == 1 else zahl(mi) + " Sekunden"
        else:
            einzahl, mehrzahl = ("Stunde", "Stunden") if stunden else ("Minute", "Minuten")
            text = ("eine " + einzahl if h == 1 else zahl(h) + " " + mehrzahl) + (" " + zahl(mi) if mi else "")
        return text + (_schlusspunkt(m.string, m.end()) if m.group(4).endswith(".") else "")
    if h > 24:
        return m.group()
    return _uhrzeit_text(h, mi, sek)


def _um_punkt_ersetzen(m: re.Match) -> str:
    """„um 18.30“ → „um achtzehn Uhr dreißig“; „bis 2.50 €“ und „ab 1.25 GB“ sind Beträge und Größen."""
    h, mi = int(m.group(3)), int(m.group(4))
    if h > 24 or mi > 59 or _EINHEIT_DANACH.match(m.string, m.end()):
        return m.group()
    return m.group(1) + m.group(2) + _uhrzeit_text(h, mi)


def _uhrzeiten(t: str) -> str:
    if ":" in t:
        t = _UHRZEIT_RE.sub(_uhrzeit_ersetzen, t)
    if "Uhr" in t:
        t = _UHR_PUNKT_RE.sub(lambda m: _uhrzeit_text(int(m.group(1)), int(m.group(2)))
                              if int(m.group(1)) <= 24 and int(m.group(2)) <= 59 else m.group(), t)
        t = _UHR_MINUTE_RE.sub(lambda m: _uhrzeit_text(int(m.group(1)), int(m.group(2)))
                               if int(m.group(1)) <= 24 and int(m.group(2)) <= 59 else m.group(), t)
        t = _UHR_RE.sub(lambda m: _uhrzeit_text(int(m.group(1)), 0) if int(m.group(1)) <= 24 else m.group(), t)
    if "." in t:
        t = _UM_PUNKT_RE.sub(_um_punkt_ersetzen, t)
    if ":" in t:
        t = _VERHAELTNIS_RE.sub(lambda m: m.group(1) + " zu " + m.group(2), t)
    return t


# ================================================================ Rechenzeichen und Vorzeichen

# Jedes Muster schluckt den Leerraum um das Zeichen; das Wort bekommt seine Leerzeichen in ``_als_wort``. Zeichen,
# die vor einer Zahl stehen (±, ~, #, §, √), kommen zuerst dran, damit „x ^ ~3“ danach ein Wort neben „^“ findet.
_OPERATOREN = (
    (re.compile(_H + r"*(?:\+/[-−]|±)" + _H + r"*"), "plus minus"),
    (re.compile(r"(?<![\w~])~" + _H + r"?(?=\d)"), "etwa"),
    (re.compile(r"≈" + _H + r"*(?=\d)"), "ungefähr"),
    (re.compile(r"(?<![\w#&])#(?=\d)"), "Nummer"),
    (re.compile(r"§§" + _H + r"*(?=\d)"), "Paragrafen"),
    (re.compile(r"§" + _H + r"*(?=\d)"), "Paragraf"),
    (re.compile(r"√" + _H + r"*"), "Wurzel aus"),
    (re.compile(r"(?<=[\w)])" + _H + r"*\^" + _H + r"*(?=[-−+(]?[\w])"), "hoch"),
    (re.compile(r"(?<=[\w)])" + _H + r"*\+" + _H + r"*(?=\d)|(?<=\d)" + _H + r"*\+" + _H + r"*(?=[\w(])"), "plus"),
    (re.compile(r"(?<=[\w)\]|])" + _H + r"+−" + _H + r"+(?=[\w(])"), "minus"),  # auch „|V| − 1“
    (re.compile(r"(?<=[\w)])" + _H + r"*(?<![=!<>])=(?![=>])" + _H + r"*(?=[-−+]?\d)|(?<=\d)" + _H
                + r"*(?<![=!<>])=(?![=>])" + _H + r"*(?=[\w(])"), "gleich"),
    # „0x1F“ ist eine Hexzahl, „1920x1080“ eine Abmessung
    (re.compile(r"(?<=\d)" + _H + r"*[×*]" + _H + r"*(?=\d)|(?<=\d)" + _H + r"+x" + _H
                + r"+(?=\d)|(?<=\d)(?<!\b0)x(?=\d)"), "mal"),
    (re.compile(r"(?<=\d)" + _H + r"*÷" + _H + r"*(?=\d)|(?<=\d)" + _H + r"+:" + _H + r"+(?=\d)"), "geteilt durch"),
    (re.compile(r"(?<=\b[a-zA-Z])/(?=\d)"), "durch"),  # „n/2“; Brüche „3/4“ liest der Bruch-Durchgang
    # „n-1“, „k - 1“: Variable minus Zahl. Nur ein kleiner Einzelbuchstabe, „COVID-19“ und „V-1“ bleiben Namen.
    (re.compile(r"(?<=\b[a-z])(?:-|" + _H + r"+-" + _H + r"+)(?=\d)"), "minus"),
)
_OPERATOR_ZEICHEN = frozenset("^±+−=×*÷:<>≤≥~≈#§√x/-")
_VORZEICHEN_RE = re.compile(r"(?<![\w)\].,:/+])([-−–+])(?=\d)")


def _als_wort(wort: str):
    """Ersatzfunktion: das Wort mit genau einem Leerzeichen zu beiden Seiten, außer am Rand oder an einer Klammer."""
    def ersetzen(m: re.Match) -> str:
        s, a, e = m.string, m.start(), m.end()
        links = " " if a and s[a - 1] not in " \t\n(" else ""
        rechts = " " if e < len(s) and s[e] not in " \t\n)" else ""
        return links + wort + rechts
    return ersetzen


_OPERATOREN = tuple((muster, _als_wort(wort)) for muster, wort in _OPERATOREN)

# Vergleich: nach einer Größe („x < 5“, „p < 0,05“, „Latenz < 100 ms“) „kleiner als“, sonst wie im Satz („in < 100
# ms“ → „in unter einhundert Millisekunden“, „≥ 3“ → „mindestens drei“).
_VERGLEICH_RE = re.compile(r"(?<![-=<>])(<=|>=|≤|≥|<|>)(?![<>=])" + _H + r"*(?=[-−+]?\d)")
_GROESSE_DAVOR = re.compile(r"(?:\b[A-Za-z]|[A-ZÄÖÜ][\w]*|[\w]*\d|\))" + _H + r"*$")
_VERGLEICH = {"<": ("kleiner als", "unter"), ">": ("größer als", "über"), "<=": ("kleiner gleich", "höchstens"),
              "≤": ("kleiner gleich", "höchstens"), ">=": ("größer gleich", "mindestens"),
              "≥": ("größer gleich", "mindestens")}


def _vergleich_ersetzen(m: re.Match) -> str:
    s, a = m.string, m.start()
    groesse = _GROESSE_DAVOR.search(s, max(0, a - 30), a) is not None
    wort = _VERGLEICH[m.group(1)][0 if groesse else 1]
    return (" " if a and not s[a - 1].isspace() and s[a - 1] != "(" else "") + wort + " "


def _rechenzeichen(t: str) -> str:
    if not _OPERATOR_ZEICHEN.intersection(t):
        return t
    for muster, ersetzen in _OPERATOREN:
        t = muster.sub(ersetzen, t)
    if "<" in t or ">" in t or "≤" in t or "≥" in t:
        t = _VERGLEICH_RE.sub(_vergleich_ersetzen, t)
    return t


def _vorzeichen(t: str) -> str:
    """„-5“ → „minus 5“, „+3“ → „plus 3“ (nur am Wortanfang, nicht in „COVID-19“ oder „V-1“)."""
    return _VORZEICHEN_RE.sub(lambda m: "plus " if m.group(1) == "+" else "minus ", t)


# ================================================================ Geld

_WAEHRUNG = {"€": ("Euro", "Cent", "m"), "EUR": ("Euro", "Cent", "m"), "Euro": ("Euro", "Cent", "m"),
             "$": ("Dollar", "Cent", "m"), "USD": ("Dollar", "Cent", "m"), "Dollar": ("Dollar", "Cent", "m"),
             "US-Dollar": ("US-Dollar", "Cent", "m"), "£": ("Pfund", "Pence", "n"), "GBP": ("Pfund", "Pence", "n"),
             "Pfund": ("Pfund", "Pence", "n"), "CHF": ("Franken", "Rappen", "m"), "Franken": ("Franken", "Rappen", "m"),
             "¥": ("Yen", "", "m"), "JPY": ("Yen", "", "m"), "Yen": ("Yen", "", "m"), "Cent": ("Cent", "", "m"),
             "ct": ("Cent", "", "m"), "Ct.": ("Cent", "", "m")}
_GROESSE = {"Mio": ("Million", "Millionen"), "Mio.": ("Million", "Millionen"), "Million": ("Million", "Millionen"),
            "Millionen": ("Million", "Millionen"), "Mrd": ("Milliarde", "Milliarden"),
            "Mrd.": ("Milliarde", "Milliarden"), "Milliarde": ("Milliarde", "Milliarden"),
            "Milliarden": ("Milliarde", "Milliarden"), "Bio.": ("Billion", "Billionen"),
            "Tsd.": ("Tausend", "Tausend"), "Tausend": ("Tausend", "Tausend")}
_BETRAG = r"\d{1,3}(?:[.,]\d{3})+(?:[.,](?:\d{1,2}|[-–]{1,2}))?|\d+(?:[.,](?:\d+|[-–]{1,2}))?"
_GROESSE_ALT = r"Millionen|Million|Milliarden|Milliarde|Tausend|Mio\.|Mrd\.|Bio\.|Tsd\.|Mio|Mrd"
_PRO = r"(?:/([^\W\d_][\w²³]*\.?))?"
_GELD_NACH_RE = re.compile(r"(?<![\w.,])(" + _BETRAG + r")(?:" + _H + r"?(" + _GROESSE_ALT + r"))?" + _H
                           + r"?(€|EUR|US-Dollar|Euro|\$|USD|Dollar|£|GBP|Pfund|CHF|Franken|¥|JPY|Yen|Cent|ct|Ct\.)"
                           r"(?![\w])" + _PRO)
_GELD_VOR_RE = re.compile(r"(?<![\w])(€|\$|£|¥|EUR|USD|CHF|GBP)" + _H + r"?(" + _BETRAG + r")(?![\d])(?:" + _H
                          + r"?(" + _GROESSE_ALT + r")(?![\w]))?" + _PRO)


def _betrag_teile(roh: str) -> tuple[str, str]:
    """„1.250,50“ → ("1250", "50"), „1,250.50“ → ("1250", "50"), „12,–“ → ("12", ""), „19.99“ → ("19", "99")."""
    roh = re.sub(r"[.,][-–]{1,2}$", "", roh)
    komma, punkt = roh.rfind(","), roh.rfind(".")
    if komma == -1 and punkt == -1:
        return roh, ""
    if komma != -1 and punkt != -1:
        trenner = "," if komma > punkt else "."
    else:
        trenner = "," if komma != -1 else "."
        gruppen = roh.split(trenner)
        if all(len(g) == 3 for g in gruppen[1:]) and (trenner == "." or len(gruppen) > 2):
            return roh.replace(trenner, ""), ""  # nur Tausendertrenner
    ganz, _, nachkomma = roh.rpartition(trenner)
    return ganz.replace(".", "").replace(",", ""), nachkomma


def _geld_text(m_string: str, start: int, roh: str, groesse: str | None, symbol: str, pro: str | None) -> str | None:
    name, unter, genus = _WAEHRUNG[symbol]
    ganz, nachkomma = _betrag_teile(roh)
    vor = _vorher(m_string, start)
    if groesse:  # „2,5 Mrd. €“ → „zwei Komma fünf Milliarden Euro“
        einzahl, mehrzahl = _GROESSE[groesse]
        if einzahl == "Tausend" and not nachkomma:
            text = zahl(int(ganz) * 1000) + " " + name
        elif not nachkomma and int(ganz) == 1:
            text = _ein("", vor, "f") + " " + einzahl + " " + name
        else:
            zahlwort = _dezimal(ganz, nachkomma) if nachkomma else zahl(int(ganz))
            text = zahlwort + " " + mehrzahl + " " + name
    elif nachkomma and (len(nachkomma) != 2 or not unter):
        text = _dezimal(ganz, nachkomma) + " " + name
    else:
        euro, cent = int(ganz), int(nachkomma or 0)
        if euro == 0 and cent:
            text = (_ein("", vor, "m") if cent == 1 else zahl(cent)) + " " + unter
        else:
            text = (_ein("", vor, genus) if euro == 1 else zahl(euro)) + " " + name
            if cent:
                text += " " + zahl(cent)
    if pro:
        wort = _pro_wort(pro)
        if wort is None:
            return text + "/" + pro
        text += " pro " + wort
    return text


def _pro_wort(pro: str) -> str | None:
    """„/Monat“ → „Monat“, „/kg“ → „Kilogramm“, „/h“ → „Stunde“."""
    if pro in _EINHEITEN:
        return _EINHEITEN[pro][0]
    if pro.rstrip(".") in _EINHEITEN:
        return _EINHEITEN[pro.rstrip(".")][0]
    if pro[0].isupper() and pro.isalpha():
        return pro
    return None


def _geld(t: str) -> str:
    t = _GELD_VOR_RE.sub(lambda m: _geld_text(m.string, m.start(), m.group(2), m.group(3), m.group(1), m.group(4))
                         or m.group(), t)
    return _GELD_NACH_RE.sub(lambda m: _geld_text(m.string, m.start(), m.group(1), m.group(2), m.group(3),
                                                  m.group(4)) or m.group(), t)


# ================================================================ Prozent und Einheiten

_PROZENT_RE = re.compile(r"(?<![\w.,])(" + _ZAHL + r")" + _H + r"?(%|‰)(ig(?:e[nmrs]?)?(?![\w])|-Punkte?n?(?![\w]))?")
_EINHEIT_RE = re.compile(r"(?<![\w.,])(?<!\d/)(" + _ZAHL + r")" + _H + r"?(" + _EINHEIT_ALT + r")(?![\w\-²³])" + _PRO)
_TAUSEND_K_RE = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)k(?![\w])")
_MAL_RE = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)x(?![\w])")
# Rechenzeichen sind hier schon Wörter („plus“), darum zählen beide Formen.
_RECHENWOERTER = r"(?:plus|minus|mal|gleich|durch|hoch)"
_RECHNUNG_DANACH = re.compile(_H + r"*(?:[-+=*/^<>)−]|" + _RECHENWOERTER + r"\b)")
_RECHNUNG_DAVOR = re.compile(r"(?:[-+=*/^(−]|\b" + _RECHENWOERTER + r")" + _H + r"*$")


def _prozent_ersetzen(m: re.Match) -> str:
    wort, eins = _lies_zahl(m.group(1))
    name = "Prozent" if m.group(2) == "%" else "Promille"
    zusatz = m.group(3) or ""
    if zusatz.startswith("ig"):  # „100%ig“ → „einhundertprozentig“
        return wort.replace(" ", "") + name.lower() + zusatz
    if zusatz:  # „3 %-Punkte“ → „drei Prozentpunkte“
        return ("ein" if eins else wort) + " " + name + zusatz[1:].lower()
    return ("ein" if eins else wort) + " " + name


def _einheit_ersetzen(m: re.Match) -> str:
    """„5 km“ → „fünf Kilometer“, „1 h“ → „eine Stunde“, „nach 1 h“ → „nach einer Stunde“, „1,5 s“ → „… Sekunden“."""
    roh, kuerzel, pro = m.group(1), m.group(2), m.group(3)
    einzahl, mehrzahl, genus = _EINHEITEN[kuerzel]
    if kuerzel == "Tsd." and "," not in roh and "." not in roh:
        text = zahl(int(roh) * 1000)
    else:
        wort, eins = _lies_zahl(roh)
        text = (_ein("", _vorher(m.string, m.start()), genus) + " " + einzahl) if eins else (wort + " " + mehrzahl)
    if pro:
        pro_wort = _pro_wort(pro)
        text += (" pro " + pro_wort) if pro_wort else "/" + pro
    if kuerzel.endswith("."):
        text += _schlusspunkt(m.string, m.end())
    return text


def _mal_ersetzen(m: re.Match) -> str:
    """„2x täglich“ → „zweimal täglich“, „1,5x schneller“ → „eins Komma fünf mal schneller“, aber „3x + 2“ →
    „drei x plus 2“ (Rechnung)."""
    wort, eins = _lies_zahl(m.group(1))
    s = m.string
    if _RECHNUNG_DANACH.match(s, m.end()) or _RECHNUNG_DAVOR.search(s, max(0, m.start() - 8), m.start()):
        return wort + " x"
    if "," in m.group(1) or "." in m.group(1):
        return wort + " mal"
    return ("ein" if eins else wort) + "mal"


def _tausend_k_ersetzen(m: re.Match) -> str:
    roh = m.group(1).replace(",", ".")
    wert = float(roh) * 1000
    return zahl(int(wert)) if wert == int(wert) else m.group()


def _einheiten(t: str) -> str:
    if "%" in t or "‰" in t:
        t = _PROZENT_RE.sub(_prozent_ersetzen, t)
    t = _EINHEIT_RE.sub(_einheit_ersetzen, t)
    if "k" in t:
        t = _TAUSEND_K_RE.sub(_tausend_k_ersetzen, t)
    if "x" in t:
        t = _MAL_RE.sub(_mal_ersetzen, t)
    return t


# ================================================================ Brüche, Hochzahlen, wissenschaftliche Schreibweise

_UNICODE_BRUCH = {"½": (1, 2), "⅓": (1, 3), "⅔": (2, 3), "¼": (1, 4), "¾": (3, 4), "⅕": (1, 5), "⅖": (2, 5),
                  "⅗": (3, 5), "⅘": (4, 5), "⅙": (1, 6), "⅚": (5, 6), "⅐": (1, 7), "⅛": (1, 8), "⅜": (3, 8),
                  "⅝": (5, 8), "⅞": (7, 8), "⅑": (1, 9), "⅒": (1, 10)}
# Ein Einheitenkürzel direkt nach dem Bruch gehört dazu („1/2 kg“, „¾ l“); der Einheiten-Durchgang lässt die Zahl
# hinter „1/“ darum aus, sonst entstünde „eins/zwei Kilogramm“.
_BRUCH_EINHEIT = r"(?:" + _H + r"?(" + _EINHEIT_ALT + r")(?![\w\-²³]))"
_UNICODE_BRUCH_RE = re.compile(r"(?<![\w.,])(\d+)?" + _H + r"?([½⅓⅔¼¾⅕⅖⅗⅘⅙⅚⅐⅛⅜⅝⅞⅑⅒])" + _BRUCH_EINHEIT + "?")
_BRUCH_RE = re.compile(r"(?<![\w.,/])(\d+)/(\d+)(?:" + _BRUCH_EINHEIT + r"|(?![\w/]|[.,]\d))")
# Vor einem Produktnamen trennt „/“ zwei Versionen: „Windows 10/11“ → „zehn oder elf“, nicht „zehn von elf“.
_PRODUKT_VOR = _VERSION_VOR - {"version", "versionen", "release", "update", "patch", "build", "v"}
_HOCH = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
_FLAECHE_RE = re.compile(r"(?<![\w])(k|c|d|m)?m([²³])(?![\w])")
_HOCHZAHL_RE = re.compile(r"(?<=[\w)])(⁻)?([⁰¹²³⁴⁵⁶⁷⁸⁹]+)")
_WISSENSCHAFT_RE = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)[eE]([-+−]?)(\d+)(?![\w])")


def _nenner(n: int) -> str:
    """Nenner eines Bruchs: 4 → „Viertel“, 14 → „Vierzehntel“, 20 → „Zwanzigstel“, 100 → „Hundertstel“."""
    wort = ordinal(n, "el")
    return wort[0].upper() + wort[1:]


def _halb(nomen: str, vor: list[tuple[str, int]], genus: str | None = None) -> str:
    """„eine halbe Stunde“, „ein halber Liter“, „ein halbes Jahr“, nach Präposition „nach einer halben Stunde“."""
    genus = genus or _genus(nomen)
    artikel = _ein(nomen, vor, genus)
    return artikel + " halb" + {"eine": "e", "ein": _STARK[genus]}.get(artikel, "en")


def _bruch_text(z: int, n: int, vor: list[tuple[str, int]] | None = None, nomen: str | None = None,
                genus: str | None = None) -> str:
    """„ein halb“, „drei Viertel“, nach Präposition „bei einem Drittel“ (Drittel, Viertel … sind sächlich).

    Vor einem Nomen wird „ein halb“ zum Adjektiv: „½ Stunde“ → „eine halbe Stunde“, „1/2 kg“ → „ein halbes …“.
    """
    if n == 2:
        if z == 1:
            return _halb(nomen, vor or [], genus) if nomen else "ein halb"
        return zahl(z) + " Halbe"
    return (_ein("", vor or [], "n") if z == 1 else zahl(z)) + " " + _nenner(n)


def _nomen_nach(s: str, ende: int) -> str | None:
    """Das Nomen direkt nach einem Bruch („½ Stunde“); kein Satzanfang und kein Akronym („½ TL“)."""
    m = _NACHWORT.match(s, ende)
    if not m or not m.group(1)[0].isupper() or m.group(1).isupper() or _ist_satzanfang(m.group(1)):
        return None
    return m.group(1)


def _mit_einheit(text: str, kuerzel: str | None, einzahl: bool, s: str, ende: int) -> str:
    """Hängt die ausgeschriebene Einheit an den gelesenen Bruch: „drei Viertel“ + „l“ → „drei Viertel Liter“."""
    if not kuerzel:
        return text
    wort = _EINHEITEN[kuerzel][0 if einzahl else 1]
    return text + " " + wort + (_schlusspunkt(s, ende) if kuerzel.endswith(".") else "")


def _unicode_bruch_ersetzen(m: re.Match) -> str:
    z, n = _UNICODE_BRUCH[m.group(2)]
    s, kuerzel = m.string, m.group(3)
    if not m.group(1):  # „½ Stunde“ → „eine halbe Stunde“, „¾ l“ → „drei Viertel Liter“
        vor = _vorher(s, m.start())
        if kuerzel:
            text = _bruch_text(z, n, vor, _EINHEITEN[kuerzel][0], _EINHEITEN[kuerzel][2])
        else:
            text = _bruch_text(z, n, vor, _nomen_nach(s, m.end()))
        return _mit_einheit(text, kuerzel, True, s, m.end())
    ganz = int(m.group(1))
    vorne = "ein" if ganz == 1 else zahl(ganz)
    if (z, n) == (1, 2):
        text = vorne + "einhalb"  # „1½“ → „eineinhalb“
    elif n == 4:
        text = vorne + ("einviertel" if z == 1 else "dreiviertel")
    else:
        text = vorne + " und " + _bruch_text(z, n)
    return _mit_einheit(text, kuerzel, False, s, m.end())


def _bruch_ersetzen(m: re.Match) -> str:
    """„3/4“ → „drei Viertel“, „11/14“ → „elf Vierzehntel“, „Schritt 3/5“ → „Schritt drei von fünf“,
    „1/2 kg“ → „ein halbes Kilogramm“, „Windows 10/11“ → „Windows zehn oder elf“, „Saison 2024/25“."""
    z, n = int(m.group(1)), int(m.group(2))
    s, kuerzel = m.string, m.group(3)
    vor = _vorher(s, m.start(), 2)
    w = _klein(vor[0][0]) if vor else ""
    gemischt = w[:1].isdigit()  # „2 1/2 kg“: Rest einer gemischten Zahl, Einheit in der Mehrzahl
    if (z, n) == (24, 7):
        text = "vierundzwanzig sieben"
    elif 1100 <= z <= 2099 and (n == z + 1 or (n < 100 and n == (z + 1) % 100)):
        text = jahr(z) + " " + (jahr(n) if n > 99 else zahl(n))  # „Saison 2024/25“, „2025/2026“
    elif w in _PRODUKT_VOR:
        text = zahl(z) + " oder " + zahl(n)
    elif vor and _ist_etikett(vor[0][0]) and z <= n and not kuerzel:
        text = zahl(z) + " von " + zahl(n)
    elif n == 0 or z == n:
        text = zahl(z) + " zu " + zahl(n)
    elif n == 1 or (n > 100 and n != 1000):
        text = zahl(z) + " durch " + zahl(n)
    elif gemischt:
        text = _bruch_text(z, n, vor)
    elif kuerzel:
        text = _bruch_text(z, n, vor, _EINHEITEN[kuerzel][0], _EINHEITEN[kuerzel][2])
    else:
        text = _bruch_text(z, n, vor, _nomen_nach(s, m.end()))
    return _mit_einheit(text, kuerzel, 0 < z < n and not gemischt, s, m.end())


def _flaeche_ersetzen(m: re.Match) -> str:
    vorsilbe = {"k": "kilo", "c": "zenti", "d": "dezi", "m": "milli", None: ""}[m.group(1)]
    art = "Quadrat" if m.group(2) == "²" else "Kubik"
    return art + vorsilbe + "meter"


def _hochzahl_ersetzen(m: re.Match) -> str:
    return " hoch " + ("minus " if m.group(1) else "") + zahl(int(m.group(2).translate(_HOCH)))


def _wissenschaft_ersetzen(m: re.Match) -> str:
    """„1e6“ → „1 mal zehn hoch sechs“; die Mantisse liest der Zahlendurchgang."""
    mantisse = m.group(1).replace(".", ",")
    vorzeichen = "minus " if m.group(2) in ("-", "−") else ""
    return mantisse + " mal zehn hoch " + vorzeichen + zahl(int(m.group(3)))


def _brueche(t: str) -> str:
    if "/" in t:
        t = _BRUCH_RE.sub(_bruch_ersetzen, t)
    t = _UNICODE_BRUCH_RE.sub(_unicode_bruch_ersetzen, t)
    if "²" in t or "³" in t:
        t = _FLAECHE_RE.sub(_flaeche_ersetzen, t)
    t = _HOCHZAHL_RE.sub(_hochzahl_ersetzen, t)
    if "e" in t or "E" in t:
        t = _WISSENSCHAFT_RE.sub(_wissenschaft_ersetzen, t)
    return t


# ================================================================ Versionen, Tausender mit Punkt

_V_VERSION_RE = re.compile(r"(?<![\w.])v(\d+(?:\.\d+)*)(?![\d]|\.\d)")
_PUNKTZAHL_RE = re.compile(r"(?<![\d.,])(\d+(?:\.\d+)+)(,\d+)?(?![\d]|\.\d)")


def _punkt_lesen(text: str) -> str:
    """„2.1.4“ → „zwei Punkt eins Punkt vier“; führende Nullen Ziffer für Ziffer („2.01“ → „zwei Punkt null eins“)."""
    return " Punkt ".join(ziffern(g) if len(g) > 1 and g[0] == "0" else zahl(int(g)) for g in text.split("."))


def _v_version_ersetzen(m: re.Match) -> str:
    vor = _vorher(m.string, m.start(), 1)
    praefix = "" if vor and _klein(vor[0][0]) == "version" else "Version "
    nach = m.string[m.end():m.end() + 1]
    return praefix + _punkt_lesen(m.group(1)) + (" " if nach.isalpha() else "")


def _punktzahl_ersetzen(m: re.Match) -> str:
    """„3.000“ → „dreitausend“, „1.250,5“ → „… Komma fünf“, „3.12“ → „drei Punkt zwölf“."""
    s, roh, dez = m.string, m.group(1), m.group(2)
    vorne = " " if m.start() and s[m.start() - 1].isalpha() else ""
    hinten = " " if s[m.end():m.end() + 1].isalpha() else ""
    if _TAUSENDER.fullmatch(roh):
        ganz = roh.replace(".", "")
        wort = _dezimal(ganz, dez[1:]) if dez else zahl(int(ganz))
        return vorne + wort + hinten
    return vorne + _punkt_lesen(roh) + (dez or "") + hinten


def _versionen(t: str) -> str:
    if "v" in t:
        t = _V_VERSION_RE.sub(_v_version_ersetzen, t)
    if "." in t:
        t = _PUNKTZAHL_RE.sub(_punktzahl_ersetzen, t)
    return t


# ================================================================ Ordnungszahlen

_ORDINAL_RE = re.compile(r"(?<![\w.,:/])(\d{1,3})\.(?:(" + _H + r"*[–—-]" + _H + r"*)(?=\d{1,3}\.)"
                         r"|(?=[ \t\u00a0\u202f\n,;)!?“”\"»«]|$))")
_ORDINAL_SPRUNG = re.compile(r"(?:" + _H + r"*[–—-]" + _H + r"*|," + _H + r"*|" + _H
                             + r"+(?:und|oder|bis|sowie|beziehungsweise)" + _H + r"+)\d{1,3}\.")
# Nach diesem Punkt geht der Satz weiter (Komma, Frage, kleines Wort): „Er wurde 2. hinter …“, „Wer wurde 2.?“
_KEIN_SATZENDE = re.compile(r"[,;!?“”\"»«]|" + _H + r"+[a-zäöüß]")
_ORDINALNOMEN = frozenset("""
platz mal kapitel stock etage obergeschoss liga klasse runde tag woche monat jahr jahrhundert jahrtausend quartal
halbjahr semester auflage advent weltkrieg spieltag halbzeit satz akt teil band generation staffel folge episode stufe
ebene phase preis rang versuch durchgang lauf welle grad ordnung person fall absatz abschnitt schritt iteration version
sprint wahlgang bundesliga sinfonie lektion ausgabe geburtstag jahrestag stelle
""".split())


def _ordinal_endung(s: str, start: int, ende: int, tiefe: int = 0) -> str | None:
    """Endung für „N.“ an ``start`` (das Token reicht bis ``ende``), oder None, wenn der Punkt ein Satzende ist."""
    vor = _vorher(s, start, 3)
    # Nomen nach der Ordnungszahl, auch über einen Bereich hinweg: „der 3. und 4. Platz“, „3.–5. Klasse“
    pos = ende
    sprung = _ORDINAL_SPRUNG.match(s, pos)
    while sprung:
        pos = sprung.end()
        sprung = _ORDINAL_SPRUNG.match(s, pos)
    nomen = _nachwort(s, pos)
    if nomen and not nomen[0].isupper():
        nomen = None
    endung = _artikel_endung(vor, nomen)
    if endung:
        return endung
    w = _klein(vor[0][0]) if vor else ""
    if w in _UND and tiefe < 3 and len(vor) > 1 and re.fullmatch(r"\d{1,3}\.", vor[1][0]):
        endung = _ordinal_endung(s, vor[1][1], vor[1][1] + len(vor[1][0]), tiefe + 1)
        if endung:  # sonst entscheidet das eigene Umfeld
            return endung
    if w in _UND and tiefe < 3:
        wort = _ORDINALWORT_DAVOR.search(s, max(0, vor[0][1] - 40), vor[0][1])
        if wort:
            return wort.group(1)
    zeilenanfang = not vor or w == ":" or "\n" in s[vor[0][1]:start]
    weiter = _KEIN_SATZENDE.match(s, ende)
    if (nomen is None and weiter and not (vor and _ist_etikett(vor[0][0]))
            and not (zeilenanfang and weiter.group()[0].isspace())):  # „1. installiere …“: Listenpunkt
        return "er"  # „Er wurde 2. hinter Hamilton“, „Wer wurde 2.?“: kein Satzende, also Ordnungszahl
    if nomen is None or _ist_satzanfang(nomen):
        return None
    genus = _genus(nomen)
    if zeilenanfang:  # „1. Installiere numpy“ ist ein Listenpunkt, „1. Platz“ eine Ordnungszahl
        return _STARK[genus] if nomen.lower() in _ORDINALNOMEN else None
    if _ist_etikett(vor[0][0]):  # „Kapitel 3. Einleitung“
        return None
    if w in _DATIV:  # „nach 3. Versuch“ → „nach drittem Versuch“
        return "er" if genus == "f" else "em"
    if w in _AKKUSATIV:
        return {"m": "en", "f": "e", "n": "es"}[genus]
    return _STARK[genus]


def _ordinal_ersetzen(m: re.Match) -> str:
    """„der 3. Platz“ → „der dritte Platz“, „am 3.“ → „am dritten“, „Ich habe 12.“ → „Ich habe zwölf.“"""
    s, n = m.string, int(m.group(1))
    zahl_ende = m.start() + len(m.group(1)) + 1
    endung = _ordinal_endung(s, m.start(), zahl_ende)
    if endung is None:
        return zahl(n) + "." + (m.group(2) or "")
    if m.group(2) is not None:  # „3.–5. Klasse“ → „dritte bis fünfte Klasse“
        return ordinal(n, endung) + " bis "
    return ordinal(n, endung) + _schlusspunkt(s, m.end())


def _ordinalzahlen(t: str) -> str:
    if "." not in t:
        return t
    return _ORDINAL_RE.sub(_ordinal_ersetzen, t)


# ================================================================ Jahrzehnte, „3te“, Zahlenlisten

_JAHRZEHNT_RE = re.compile(r"(?<![\w.,])(\d{1,4})er(n|s|innen|in)?(?![a-zäöüß])")
_UMGANGS_ORDINAL_RE = re.compile(r"(?<![\w.,])(\d{1,3})(?:s?te)([nrsm]?)(?![a-zäöüß])")
_LISTE_RE = re.compile(r"(?<![\w.,])\d+(?:,\d+){2,}(?![\w]|[.,]\d)")


def _jahrzehnt_ersetzen(m: re.Match) -> str:
    """„80er“ → „achtziger“, „1990er“ → „neunzehnhundertneunziger“, „1er“ → „einser“."""
    n = int(m.group(1))
    wort = "eins" if n == 1 else (jahr(n) if len(m.group(1)) == 4 else zahl(n))
    return wort + "er" + (m.group(2) or "")


def _liste_ersetzen(m: re.Match) -> str:
    gruppen = m.group().split(",")
    if 1 <= len(gruppen[0]) <= 3 and all(len(g) == 3 for g in gruppen[1:]):
        return zahl(int("".join(gruppen)))  # „1,000,000“ (englische Tausender)
    return ", ".join(gruppen)  # „1,2,3“ ist eine Aufzählung


# ================================================================ Übrige Zahlen

_ZAHL_RE = re.compile(r"(\d+)(?:,(\d+))?(-(?=[^\W\d_]))?")
_BINDE_SUFFIX = ("mal", "fach", "malig", "teilig", "stellig", "jährig", "köpfig", "seitig", "stündig", "tägig",
                 "wöchig", "prozentig", "fache", "fachen", "facher", "faches")
_ZIFFERN_VOR = frozenset("""
telefon tel telefonnummer rufnummer handy handynummer mobil mobilnummer fax durchwahl pin tan puk plz postleitzahl
kundennummer kontonummer iban bic blz steuernummer sendungsnummer trackingnummer bestellnummer auftragsnummer
rechnungsnummer vorgangsnummer aktenzeichen ticketnummer seriennummer artikelnummer matrikelnummer personalnummer
versicherungsnummer code pin-code notruf notrufnummer
""".split())
_JAHR_STARK = frozenset({"jahr", "jahre", "jahres", "jahrs", "anno", "baujahr", "jahrgang", "jahreswechsel"})
_JAHR_VOR = frozenset("""
seit bis ab von vor nach um zwischen und oder anfang mitte ende sommer winter herbst frühjahr frühling stand geboren
gestorben gegründet circa ca
""".split())
_RECHENWORT = frozenset({"mal", "plus", "minus", "durch", "hoch", "geteilt", "gleich", "zu", "x"})
_NACHWORT_KLEIN = re.compile(_H + r"*([^\W\d_]+|[%€$°£])")
_EINS_BEREICH = re.compile(_H + r"+(?:bis|oder|und|–)" + _H + r"+(?:\d[\d.,]*|[a-zäöüß]+)" + _H + r"+[A-ZÄÖÜ]")
_EINS_NOMEN = re.compile(_H + r"+(?:([a-zäöüß]+(?:e|er|es|en|em))" + _H + r"+)?([A-ZÄÖÜ][\w]*(?:-[\w]+)*)")


def _ist_jahr(s: str, start: int, ende: int, n: int) -> bool:
    """Ob eine vierstellige Zahl ohne Trenner als Jahr gelesen wird (nur 1100–1999 klingt dann anders).

    Mengen stehen fast immer vor einem Nomen oder einer Einheit („1950 Dateien“, „1500 m“) oder hinter einer
    Bezeichnung („Port 1984“); dann ist es eine Zahl. Sonst klingt die Jahreslesart natürlich, auch für eine Menge
    („fünfzehnhundert“). Steht die Zahl ganz allein, gilt sie nur von 1900 bis 1999 als Jahr.
    """
    vor = _vorher(s, start, 2)
    w = _klein(vor[0][0]) if vor else ""
    if w in _JAHR_STARK or w in _MONAT_NR:
        return True
    nach = _NACHWORT_KLEIN.match(s, ende)
    nachwort = nach.group(1) if nach else ""
    if nachwort and (nachwort[0].isupper() or nachwort in _EINHEITEN or nachwort in "%€$°£"
                     or nachwort.lower() in _RECHENWORT):
        return False  # „1950 Dateien“, „1500 m“, „1920 mal 1080“
    if w in _JAHR_VOR:
        return True  # „seit 1871“, auch großgeschrieben vor der Zahl: „Ende 1989“, „Anfang 1850“
    if vor and _ist_etikett(vor[0][0]):
        return False  # „Seite 1999“, „Port 1984“
    if 1900 <= n <= 1999:
        return True
    # 1100–1899 mitten im Satz: „Er kam 1871 nach Berlin“, „Das war 1648.“
    return bool(nachwort) or bool(vor and vor[0][0][0].isalpha())


def _eins(s: str, start: int, ende: int) -> str:
    """„1“ allein: „eins“; vor einem Nomen der Artikel („1 Datei“ → „eine Datei“, „1 bis 2 Tage“ → „ein bis zwei“)."""
    if _EINS_BEREICH.match(s, ende):
        return "ein"
    m = _EINS_NOMEN.match(s, ende)
    if not m or _ist_satzanfang(m.group(2)) or m.group(2).isupper():
        return "eins"
    vor = _vorher(s, start, 3)
    if vor and _ist_etikett(vor[0][0]):
        return "eins"  # „Zeile 1 Spalte 2“
    if (len(vor) > 1 and _klein(vor[0][0]) in _RECHENWORT
            and (vor[1][0] in ")]|" or vor[1][0][0].isdigit() or (len(vor[1][0]) == 1 and vor[1][0].isalpha()))):
        return "eins"  # „n − 1 Vergleiche“, „|V| − 1 Durchläufe“: die Eins gehört zur Rechnung, nicht zum Nomen
    if m.group(2).lower() == "uhr":
        return "ein"
    form = _ein(m.group(2), vor)
    if form == "ein" and m.group(1) and m.group(1).endswith("en") and _genus(m.group(2)) == "m":
        form = "einen"  # „Ich habe 1 neuen Test“ → „einen neuen Test“
    return form


def _zahl_ersetzen(m: re.Match) -> str:
    s = m.string
    start, ende = m.span()
    roh, nachkomma, binde = m.group(1), m.group(2), m.group(3)
    zeichen_vor = s[start - 1] if start else ""
    zeichen_nach = s[ende] if ende < len(s) else ""
    if nachkomma is not None:
        wort = _dezimal(roh, nachkomma)
    elif len(roh) > 1 and roh[0] == "0":
        wort = ziffern(roh)
    elif len(roh) > 15:
        wort = ziffern(roh)
    else:
        n = int(roh)
        vor = [tok for tok in _vorher(s, start, 2) if tok[0] != ":"]
        if len(roh) >= 3 and vor and _klein(vor[0][0]) in _ZIFFERN_VOR:
            wort = ziffern(roh)  # „PLZ 52062“, „PIN: 1234“
        elif len(roh) == 4 and 1100 <= n <= 1999 and not zeichen_vor.isalpha() and _ist_jahr(s, start, ende, n):
            wort = jahr(n)
        elif n == 1 and not zeichen_vor.isalpha():
            if binde or (zeichen_nach.islower() and s.startswith(_BINDE_SUFFIX, ende)):
                wort = "ein"  # „1-mal“, „1fach“, „1-Zimmer-Wohnung“
            elif zeichen_nach.isalpha():
                wort = "eins"
            else:
                wort = _eins(s, start, ende)
        else:
            wort = zahl(n)
    vorne = " " if zeichen_vor.isalpha() else ""
    if binde:  # „3-mal“ → „dreimal“, „3-Zimmer-Wohnung“ → „drei-Zimmer-Wohnung“
        return vorne + wort + ("" if zeichen_nach.islower() else "-")
    if zeichen_nach.isalpha():
        if zeichen_nach.islower() and s.startswith(_BINDE_SUFFIX, ende):
            return vorne + wort  # „5fach“ → „fünffach“
        return vorne + wort + " "  # „5G“ → „fünf G“
    return vorne + wort


def _zahlen(t: str) -> str:
    if "e" in t:
        t = _UMGANGS_ORDINAL_RE.sub(lambda m: ordinal(int(m.group(1)), "e" + m.group(2)), t)
        t = _JAHRZEHNT_RE.sub(_jahrzehnt_ersetzen, t)
    if "," in t:
        t = _LISTE_RE.sub(_liste_ersetzen, t)
    return _ZAHL_RE.sub(_zahl_ersetzen, t)


# ================================================================ Zeichen ohne Zahl

_ZEICHEN_RE = re.compile(r"(?<![\w/])km/h(?![\w])|°C|°F|‰|%|€|£|§§|§|" + _H + r"&" + _H)
_ZEICHEN = {"km/h": "Kilometer pro Stunde", "°C": "Grad Celsius", "°F": "Grad Fahrenheit", "‰": "Promille",
            "%": "Prozent", "€": "Euro", "£": "Pfund", "§§": "Paragrafen", "§": "Paragraf"}


def _zeichen_ersetzen(m: re.Match) -> str:
    roh = m.group()
    if roh.strip() == "&":
        return roh[0] + "und" + roh[-1]
    return _ZEICHEN[roh]


_ZIFFER = re.compile(r"\d")
_ZEICHEN_VORHANDEN = frozenset("%‰€£§&°/")
_BRUCH_ZEICHEN = frozenset("½⅓⅔¼¾⅕⅖⅗⅘⅙⅚⅐⅛⅜⅝⅞⅑⅒²³¹⁰⁴⁵⁶⁷⁸⁹")


def normalize_de(text: str) -> str:
    """Einen deutschen Satz für die Stimme aufbereiten: Zahlen, Daten, Uhrzeiten, Beträge, Einheiten, Telefonnummern,
    Versionen, Abkürzungen und Rechenzeichen werden so ausgeschrieben, wie man sie vorliest.

    >>> normalize_de("Am 3. Mai um 18:57 Uhr: 1,5 kg für 12,50 €.")
    'Am dritten Mai um achtzehn Uhr siebenundfünfzig: eins Komma fünf Kilogramm für zwölf Euro fünfzig.'
    """
    if not text:
        return text
    t = _abkuerzungen(text)
    if _ZIFFER.search(t):
        t = _daten(t)
        t = _telefon(t)
        t = _LEER_TAUSENDER_RE.sub(_leer_tausender_ersetzen, t)
        if "-" in t or "–" in t or "—" in t or "‒" in t:
            t = _BEREICH_RE.sub(_bereich_ersetzen, t)
        t = _uhrzeiten(t)
        t = _rechenzeichen(t)
        t = _vorzeichen(t)
        t = _geld(t)
        t = _einheiten(t)
        t = _brueche(t)
        t = _versionen(t)
        t = _ordinalzahlen(t)
        t = _zahlen(t)
    else:
        t = _rechenzeichen(t)
        if _BRUCH_ZEICHEN.intersection(t):  # „½ Stunde“, „x²“ ohne gewöhnliche Ziffern
            t = _brueche(t)
    if _ZEICHEN_VORHANDEN.intersection(t):
        t = _ZEICHEN_RE.sub(_zeichen_ersetzen, t)
    if t != text:
        # Zweiter, billiger Durchgang für das, was erst jetzt frei steht: Rechenzeichen neben einem Wort („5 £ − k“)
        # und Kürzel, die an einer Zahl oder einem Zeichen klebten („1999Tel.“, „Fr. %“).
        t = _rechenzeichen(t)
        if "." in t:
            t = _abkuerzungen(t)
    return _roemisch(t)
