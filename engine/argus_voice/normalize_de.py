"""Spell out numbers, dates, amounts, units and abbreviations in German sentences the way they are read aloud.

The voice speaks whatever is in the text. "14.11.2026", "3,5 %" or "z. B." has to be turned into words beforehand,
otherwise it reads the digits one by one, in English, or not at all. ``normalize_de`` does this for one sentence (or a
short paragraph) of the answer, after ``langid`` has recognized it as German.

Structure: a fixed sequence of passes, each one a precompiled regular expression with a callback. The specific patterns
run first (date before phone number before range before time before amount before unit before version before
ordinal); the last number pass reads every remaining digit sequence, so that no digit is left at the end. Whatever no
pattern matches is kept character for character; a sentence without digits, symbols and abbreviations comes back
unchanged.

Grammar, as far as it works without a dictionary:
- Ordinals agree with the word before them ("am 3. Mai" -> "am dritten Mai", "der 3. Platz" -> "der dritte
  Platz"); without an article they follow the estimated gender of the noun after them ("3. Liga" -> "dritte Liga").
- "1" before a noun becomes the article ("1 Minute" -> "eine Minute", "nach 1 Stunde" -> "nach einer Stunde"),
  otherwise it stays "eins" ("Seite 1").
- Units after exactly 1 are singular ("1 Sekunde"), otherwise plural ("1,5 Sekunden").
- "ein halb" before a noun becomes an adjective ("½ Stunde" -> "eine halbe Stunde", "1/2 kg" -> "ein halbes
  Kilogramm").
- Four-digit numbers are read as a year when the sentence suggests it ("im Jahr 1250", "1999 war …"), otherwise as a
  cardinal ("1250" -> "eintausendzweihundertfünfzig"). From 2000 to 2099 both readings sound the same.

Acronyms (CPU, API) and single letters (Plan B) are left alone; the voice spells them out itself.

Run time: the function runs for every streamed sentence. A typical sentence takes well under a millisecond; without
digits only the passes for abbreviations, symbols and Roman numerals run.
"""
from __future__ import annotations

import re

__all__ = ["normalize_de", "cardinal", "ordinal", "year", "digits"]

# Horizontal whitespace: space, tab, no-break and narrow spaces. Line breaks are not part of it, so that no pattern
# reaches across the end of a line (such as a list item).
_H = r"[ \t\u00a0\u202f\u2009]"

# ================================================================ Number words

_ONES = ("null", "eins", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun", "zehn", "elf", "zwölf",
         "dreizehn", "vierzehn", "fünfzehn", "sechzehn", "siebzehn", "achtzehn", "neunzehn")
_TENS = ("", "zehn", "zwanzig", "dreißig", "vierzig", "fünfzig", "sechzig", "siebzig", "achtzig", "neunzig")
_SCALES = ((10**12, "Billion", "Billionen"), (10**9, "Milliarde", "Milliarden"), (10**6, "Million", "Millionen"))
_ORDINAL_STEMS = {1: "erst", 3: "dritt", 7: "siebt", 8: "acht"}


def _under_thousand(n: int, final_eins: bool = True) -> str:
    """1 to 999 as one word. A one at the end is "eins", but before "tausend" it is "ein" (``final_eins=False``)."""
    hundreds, rest = divmod(n, 100)
    word = (("ein" if hundreds == 1 else _ONES[hundreds]) + "hundert") if hundreds else ""
    if rest == 1:
        word += "eins" if final_eins else "ein"
    elif 1 < rest < 20:
        word += _ONES[rest]
    elif rest >= 20:
        tens, ones = divmod(rest, 10)
        if ones:
            word += ("ein" if ones == 1 else _ONES[ones]) + "und"
        word += _TENS[tens]
    return word


def _under_million(n: int, final_eins: bool = True) -> str:
    thousands, rest = divmod(n, 1000)
    word = (_under_thousand(thousands, False) + "tausend") if thousands else ""
    return word + (_under_thousand(rest, final_eins) if rest else "")


def digits(sequence: str) -> str:
    """Digit by digit: "0241" -> "null zwei vier eins". Other characters are skipped."""
    return " ".join(_ONES[ord(c) - 48] for c in sequence if "0" <= c <= "9")


def cardinal(n: int) -> str:
    """Cardinal as spoken: 1250 -> "eintausendzweihundertfünfzig", 2500000 -> "zwei Millionen fünfhunderttausend".

    Deliberately not ``num2words``: it writes 101000 as "einhunderteinstausend" and needs about 0.1 ms per number.
    """
    if n < 0:
        return "minus " + cardinal(-n)
    if n == 0:
        return "null"
    if n >= 10**15:
        return digits(str(n))
    parts = []
    for value, singular, plural in _SCALES:
        count, n = divmod(n, value)
        if count == 1:
            parts.append("eine " + singular)
        elif count:
            word = _under_million(count)
            parts.append((word[:-1] + "e" if word.endswith("eins") else word) + " " + plural)
    if n:
        parts.append(_under_million(n))
    return " ".join(parts)


def ordinal(n: int, ending: str = "e") -> str:
    """Ordinal with an ending (e, en, er, es, em): ordinal(3, "en") -> "dritten", ordinal(21) -> "einundzwanzigste".

    Meant for 0 to 999999 (days, places, centuries).
    """
    if n == 0:
        return "nullt" + ending
    if n in (100, 1000):
        return ("hundertst" if n == 100 else "tausendst") + ending  # "der hundertste", not "einhundertste"
    rest = n % 100
    if 0 < rest < 20:
        head = cardinal(n - rest) if n >= 100 else ""
        return head + _ORDINAL_STEMS.get(rest, _ONES[rest] + "t") + ending
    return cardinal(n).replace(" ", "") + "st" + ending


def year(n: int) -> str:
    """Year: 1999 -> "neunzehnhundertneunundneunzig", 2026 -> "zweitausendsechsundzwanzig"."""
    if 1100 <= n <= 1999:
        hundreds, rest = divmod(n, 100)
        return _ONES[hundreds] + "hundert" + (_under_thousand(rest) if rest else "")
    return cardinal(n)


def _decimal(whole: str, decimals: str) -> str:
    """("3", "14") -> "drei Komma eins vier": digit by digit after the comma, the way it is read aloud."""
    return cardinal(int(whole or "0")) + " Komma " + digits(decimals)


_DOTTED_THOUSANDS = re.compile(r"\d{1,3}(?:\.\d{3})+")


def _read_number(text: str) -> tuple[str, bool]:
    """A written number ("1.250", "3,5", "1.5") as words, plus whether it is exactly 1 (for singular and article)."""
    whole, comma, decimals = text.partition(",")
    if not comma and "." in whole and not _DOTTED_THOUSANDS.fullmatch(whole):
        whole, comma, decimals = whole.partition(".")  # English notation "1.5": means "eins Komma fünf"
    whole = whole.replace(".", "")
    if comma:
        return _decimal(whole, decimals), False
    n = int(whole)
    return cardinal(n), n == 1


# ================================================================ Word lists for the grammar

# Words a sentence starts with. If such a word follows "3.", the dot ended a sentence: "Ich habe 3. Dann …".
_SENTENCE_START = frozenset("""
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

# Ending of an ordinal after an article or pronoun: "der/die/das 3." -> dritte, "den/dem/am 3." -> dritten.
_ENDING_E = frozenset("""
der die das dieser diese dieses jener jene jenes jeder jede jedes welcher welche welches derselbe dieselbe dasselbe
ins ans aufs fürs ums übers durchs eine keine meine deine seine ihre unsere eure
""".split())
_ENDING_EN = frozenset("""
den dem des am im zum vom beim zur diesem diesen jenem jenen jedem jeden welchem welchen einen einem einer eines
keinen keinem keiner keines meinen meinem meiner meines deinen deinem deiner deines seinen seinem seiner seines
ihren ihrem ihrer ihres unseren unserem unserer unseres euren eurem eurer eures
""".split())
# "ein 2." -> zweiter (masculine) or zweites (neuter): depends on the noun.
_ENDING_MIXED = frozenset("ein kein mein dein sein ihr unser euer".split())

_DATIVE = frozenset("""
mit nach von vom seit aus bei zu in an auf vor unter hinter neben zwischen gegenüber ab binnen innerhalb außerhalb
samt nebst entgegen gemäß laut
""".split())
_ACCUSATIVE = frozenset("für durch gegen ohne um über pro je".split())
# Verbs after which "1 Fehler" is accusative: "Ich habe 1 Fehler gefunden" -> "einen Fehler".
_ACCUSATIVE_VERBS = frozenset("""
habe hast hat haben habt hatte hattest hatten gibt gab braucht brauche brauchst brauchen benötigt benötige benötigen
dauert dauerte dauern kostet kostete kosten finde findet fand sehe siehst sieht sah erstelle erstellt erstellst
schreibe schreibt nimm nimmt nehme nehmen mache macht machst bekomme bekommt bekommst erhalte erhält erhältst
enthält enthalten liefert liefere zeigt zeige wähle wählt warte wartet spart spare verliert verliere suche sucht
füge fügt ergänze ergänzt
""".split())
# Filler words between verb/preposition and number: "nach nur 1 Stunde" counts like "nach 1 Stunde".
_PARTICLES = frozenset("""
nur noch genau etwa circa zirka ungefähr mindestens höchstens maximal fast knapp rund schon bereits insgesamt lediglich
gerade bloß nochmal nochmals sogar auch also wieder
""".split())

_INDEFINITE_ARTICLE = {("m", "nom"): "ein", ("m", "akk"): "einen", ("m", "dat"): "einem",
                       ("n", "nom"): "ein", ("n", "akk"): "ein", ("n", "dat"): "einem",
                       ("f", "nom"): "eine", ("f", "akk"): "eine", ("f", "dat"): "einer"}
_STRONG_ENDING = {"m": "er", "f": "e", "n": "es"}

# Gender without a dictionary: first whole words, then final parts of compounds ("Datenbank" ends in "bank"), then
# endings. Everything else is masculine. A mistake here only costs a wrong article ending, never a wrong word.
_NEUTER = """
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
_NEUTER_EXACT = "mal ende auge knie genie ei blei sofa set file essen treffen rennen messer alter issue tor"
_FEMININE = """
nacht zeit antwort nachricht bank hand stadt welt frau tür kraft arbeit zahl wahl spur uhr form norm regel formel
kugel insel nadel gabel schüssel staffel tafel wurzel mail app shell box person saison mauer nummer feder butter
mutter tochter schwester kammer dauer steuer feier maus burg brust haut wurst angst lust luft macht pflicht schicht
sicht fahrt kunft schrift gestalt flut glut cloud erlaubnis kenntnis erkenntnis finsternis wildnis besorgnis vernunft
frist sekunde urkunde leinwand
"""
_FEMININE_EXACT = "art not wut post last list wand ader leber oper firma demo info disco map"
_MASCULINE = """
name käse junge kunde gedanke glaube buchstabe friede wille experte kollege moment string cache node service kuchen
irrtum reichtum champion spion skorpion
"""
_MASCULINE_EXACT = """
same affe löwe hase bote riese neffe euro zoo kakao espresso peso tango ring stil flur schwur tanz kranz glanz schwanz
opa papa typ brei schrei papagei
"""

_GENDER: dict[str, str] = {}
_COMPOUND_HEAD: dict[str, str] = {}
for _listed, _exact, _g in ((_NEUTER, _NEUTER_EXACT, "n"), (_FEMININE, _FEMININE_EXACT, "f"),
                            (_MASCULINE, _MASCULINE_EXACT, "m")):
    for _word in _listed.split():
        _GENDER[_word] = _COMPOUND_HEAD[_word] = _g
    for _word in _exact.split():
        _GENDER[_word] = _g

_GENDER_BY_ENDING = (
    ("ling", "m"), ("aum", "m"), ("ismus", "m"),
    ("chen", "n"), ("lein", "n"), ("ment", "n"), ("tum", "n"),
    ("ung", "f"), ("heit", "f"), ("keit", "f"), ("schaft", "f"), ("ion", "f"), ("tät", "f"), ("ik", "f"),
    ("enz", "f"), ("anz", "f"), ("ie", "f"), ("ei", "f"), ("sis", "f"), ("erin", "f"), ("istin", "f"), ("ur", "f"),
    ("um", "n"), ("ma", "n"), ("nis", "n"), ("ett", "n"), ("ing", "n"), ("o", "n"),
    ("a", "f"), ("e", "f"),
)


def _gender(noun: str) -> str:
    """Estimated gender of a noun: 'm', 'f' or 'n' ("Datei" -> f, "Problem" -> n, "Fehler" -> m)."""
    w = noun.lower().rsplit("-", 1)[-1]
    g = _GENDER.get(w)
    if g:
        return g
    for i in range(1, len(w) - 3):  # longest known word ending first: "Antwort" before "Wort"
        g = _COMPOUND_HEAD.get(w[i:])
        if g:
            return g
    for ending, g in _GENDER_BY_ENDING:
        if w.endswith(ending):
            return g
    return "m"


# ================================================================ Context of a match

_TOKEN = re.compile(r"[^\W\d_]+\.?|\d+\.?|[^\w\s]")
_NEXT_WORD = re.compile(_H + r"+([^\W\d_][\w-]*)")
_END = re.compile(r"\s*$")
_NEW_SENTENCE = re.compile(r"\s+([A-ZÄÖÜ][\w-]*)")


def _preceding(s: str, pos: int, count: int = 4) -> list[tuple[str, int]]:
    """The tokens before ``pos`` with their positions, nearest first: words (with a dot), numbers, punctuation."""
    hits = list(_TOKEN.finditer(s, max(0, pos - 80), pos))
    return [(t.group(), t.start()) for t in reversed(hits[-count:])]


def _plain(token: str) -> str:
    return token.lower().rstrip(".")


def _next_word(s: str, stop: int) -> str | None:
    """The word after ``stop`` (only across spaces, not across punctuation)."""
    m = _NEXT_WORD.match(s, stop)
    return m.group(1) if m else None


def _is_sentence_start(word: str | None) -> bool:
    return bool(word) and word[0].isupper() and word.lower() in _SENTENCE_START


def _final_period(s: str, stop: int, mode: int = 1) -> str:
    """A swallowed dot ("usw.", "3.", "Min.") also ended the sentence if nothing comes after it.

    ``mode`` 1: also before a typical sentence start ("am 3. Dann …"); 2: before any capitalized word ("usw. Python …",
    because no noun follows "usw."); 0: only at the end of the text.
    """
    if _END.match(s, stop):
        return "."
    if mode:
        m = _NEW_SENTENCE.match(s, stop)
        if m and (mode == 2 or m.group(1).lower() in _SENTENCE_START):
            return "."
    return ""


def _case(prev: list[tuple[str, int]]) -> str:
    """Case for "1 + noun" from the word before it: a preposition or typical verb, otherwise nominative."""
    for token, _ in prev:
        w = _plain(token)
        if w in _PARTICLES:
            continue
        if w in _DATIVE:
            return "dat"
        if w in _ACCUSATIVE or w in _ACCUSATIVE_VERBS:
            return "akk"
        return "nom"
    return "nom"


def _article(noun: str, prev: list[tuple[str, int]], gender: str | None = None) -> str:
    """Indefinite article for "1 noun": "eine Minute", "nach einer Stunde", "für einen Tag"."""
    return _INDEFINITE_ARTICLE[(gender or _gender(noun), _case(prev))]


def _is_label(token: str) -> bool:
    """A capitalized noun right before the number makes it a reference number: "Seite 1", "Schritt 3."."""
    return token[:1].isupper() and token[0].isalpha() and token.lower().rstrip(".") not in _SENTENCE_START


# ================================================================ Abbreviations

# (spelling, pronunciation, can end a sentence). Multi-part abbreviations also without spaces ("z.B."), lowercase
# ones also capitalized at the start of a sentence ("Z. B." -> "Zum Beispiel").
_ABBREVIATIONS = (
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
    # After a number the unit pass takes over ("1 Mio." -> "eine Million"); here only without a number before it.
    ("Mio.", "Millionen", True), ("Mrd.", "Milliarden", True), ("Tsd.", "Tausend", True),
    ("Std.", "Stunde", True), ("Min.", "Minute", True), ("Sek.", "Sekunde", True), ("Stk.", "Stück", True),
)
_AFTER_NUMBER = frozenset({"Mio.", "Mrd.", "Tsd.", "Std.", "Min.", "Sek.", "Stk."})
_LOWERCASE_ONLY = frozenset({"max."})  # "Max." at the end of a sentence is usually a name
_ABBR: dict[str, tuple[str, bool]] = {}


def _abbr_pattern(form: str) -> str:
    parts = [re.escape(t) for t in form.split(" ")]
    pattern = (_H + "?").join(parts)
    if form[0].islower() and form not in _LOWERCASE_ONLY:
        pattern = "[" + form[0] + form[0].upper() + "]" + pattern[1:]
    return pattern


for _form, _word, _can_end in _ABBREVIATIONS:
    _ABBR[_form.replace(" ", "")] = (_word, _can_end)
_ABBR_RE = re.compile(r"(?<![\w.])(?:" + "|".join(
    _abbr_pattern(f) for f, _, _ in sorted(_ABBREVIATIONS, key=lambda e: -len(e[0]))) + ")")
_DIGIT_BEFORE = re.compile(r"\d" + _H + r"?$")
_DROP_SPACES = str.maketrans("", "", " \t\u00a0\u202f\u2009")


def _replace_abbr(m: re.Match) -> str:
    s, raw = m.string, m.group()
    compact = raw.translate(_DROP_SPACES)
    entry = _ABBR.get(compact)
    capitalized = False
    if entry is None:
        entry = _ABBR.get(compact[0].lower() + compact[1:])
        capitalized = True
        if entry is None:
            return raw
    if compact in _AFTER_NUMBER and _DIGIT_BEFORE.search(s, max(0, m.start() - 3), m.start()):
        return raw
    word, can_end = entry
    if capitalized:
        word = word[0].upper() + word[1:]
    return word + _final_period(s, m.end(), 2 if can_end else 0)


# Abbreviations that are unambiguous only before a number: "S. 12" (but "s. o."), "min. 5" (but "5 min."), "Tab. 2"
# (but the Tab key).
_BEFORE_NUMBER_WORDS = {"S": "Seite", "Art": "Artikel", "Bd": "Band", "Tab": "Tabelle", "min": "mindestens",
                        "Min": "Mindestens"}
_BEFORE_NUMBER_RE = re.compile(r"(?<![\w.])(S|Art|Bd|Tab|min|Min)\.(?=" + _H + r"?\d)")
_FOLLOWING_RE = re.compile(r"(?<=\d)(" + _H + r"+)ff?\.")
_TITLE_RE = re.compile(r"(?<![\w.])(Hrn|Hr|Fr|St)\.(?=" + _H + r"+[A-ZÄÖÜ])")
_TITLES = {"Hrn": "Herrn", "Hr": "Herr", "Fr": "Frau", "St": "Sankt"}
_BORN_RE = re.compile(r"(?<![\w.])geb\.")
_SO_CALLED_RE = re.compile(r"(?<![\w.])([sS])og\.")
_STREET_RE = re.compile(r"(?<![\w.])([A-ZÄÖÜ][a-zäöüß]+)str\.")
_NUMBER_ABBR_RE = re.compile(r"(?<![\w.])(?:Tel\.-Nr\.|([A-ZÄÖÜ][a-zäöüß]+)nr\.)")

_WEEKDAYS = {"Mo": "Montag", "Di": "Dienstag", "Mi": "Mittwoch", "Do": "Donnerstag", "Fr": "Freitag",
             "Sa": "Samstag", "So": "Sonntag"}
_WEEKDAY_NAMES = frozenset(w.lower() for w in _WEEKDAYS.values())
_WD = r"(Mo|Di|Mi|Do|Fr|Sa|So)"
# "Mo–Fr", "Mo. bis Fr.", "Di. und Do." (with "und"/"oder" only with dots, otherwise "So und so" would be a Sunday)
_WD_RANGE_RE = re.compile(r"(?<![\w.])" + _WD + r"(\.?)(" + _H + r"*[–—-]" + _H + r"*|" + _H
                          + r"+(?:bis|und|oder)" + _H + r"+)" + _WD + r"(\.?)(?![\w])")
_WD_DATE_RE = re.compile(r"(?<![\w.])" + _WD + r"\.(?=,|" + _H + r"*\d)")
_WD_AFTER_RE = re.compile(r"\b(am|Am|bis|Bis|ab|Ab|jeden|Jeden|vom|Vom)(" + _H + r"+)" + _WD + r"\.")


def _abbreviations(t: str) -> str:
    t = _WD_RANGE_RE.sub(_replace_weekday_range, t)
    if "." not in t:
        return t
    t = _WD_DATE_RE.sub(lambda m: _WEEKDAYS[m.group(1)], t)
    t = _WD_AFTER_RE.sub(lambda m: m.group(1) + m.group(2) + _WEEKDAYS[m.group(3)]
                         + _final_period(m.string, m.end()), t)
    t = _BEFORE_NUMBER_RE.sub(_replace_before_number, t)
    t = _FOLLOWING_RE.sub(lambda m: m.group(1) + "folgende" + _final_period(m.string, m.end()), t)
    t = _TITLE_RE.sub(_replace_title, t)
    t = _BORN_RE.sub(lambda m: "geborene" if (_next_word(m.string, m.end()) or "a")[0].isupper() else "geboren", t)
    t = _SO_CALLED_RE.sub(_replace_so_called, t)
    t = _STREET_RE.sub(lambda m: m.group(1) + "straße" + _final_period(m.string, m.end()), t)
    t = _NUMBER_ABBR_RE.sub(lambda m: (m.group(1) or "Telefon") + "nummer", t)  # "Hausnr.", "Tel.-Nr."
    return _ABBR_RE.sub(_replace_abbr, t)


def _replace_weekday_range(m: re.Match) -> str:
    """Weekday ranges: "Mo–Fr" and "Mo. bis Fr." -> "Montag bis Freitag", "Di. und Do." -> "Dienstag und …"."""
    word = m.group(3).strip()
    if word in ("und", "oder") and not (m.group(2) and m.group(5)):
        return m.group()
    if word not in ("bis", "und", "oder"):
        word = "bis"  # dash
    return (_WEEKDAYS[m.group(1)] + " " + word + " " + _WEEKDAYS[m.group(4)]
            + (_final_period(m.string, m.end()) if m.group(5) else ""))


def _replace_before_number(m: re.Match) -> str:
    if m.group(1) in ("min", "Min") and _DIGIT_BEFORE.search(m.string, max(0, m.start() - 3), m.start()):
        return m.group()  # "5 min. 3 s": a unit, not "mindestens"
    return _BEFORE_NUMBER_WORDS[m.group(1)]


def _replace_title(m: re.Match) -> str:
    if m.group(1) == "St" and _DIGIT_BEFORE.search(m.string, max(0, m.start() - 3), m.start()):
        return m.group()  # "3 St. Äpfel" means Stück (pieces)
    return _TITLES[m.group(1)]


def _replace_so_called(m: re.Match) -> str:
    """Expand "sog.": "der sog. Cache" -> "der sogenannte Cache", "einen sog. Cache" -> "einen sogenannten Cache"."""
    ending = _article_ending(_preceding(m.string, m.start()), _next_word(m.string, m.end())) or "e"
    return m.group(1) + "ogenannt" + ending


def _article_ending(prev: list[tuple[str, int]], noun: str | None) -> str | None:
    """Adjective ending after a preceding article or pronoun ("am" -> en, "die" -> e, "ein" -> er/es), else None."""
    if not prev:
        return None
    w = _plain(prev[0][0])
    if w == "der" and len(prev) > 1 and _plain(prev[1][0]) in _DATIVE:
        return "en"  # "in der 3. Reihe": dative
    if w in _ENDING_E:
        return "e"
    if w in _ENDING_EN:
        return "en"
    if w in _ENDING_MIXED:
        return "es" if noun and _gender(noun) == "n" else "er"
    return None


# ================================================================ Roman numerals

_ROMAN_RE_TEXT = r"X{0,3}(?:IX|IV|V?I{0,3})"
_ROMAN_VALID = re.compile(_ROMAN_RE_TEXT)
_ROMAN_DIGITS = {"I": 1, "V": 5, "X": 10}


def _roman_value(r: str) -> int | None:
    if not r or not _ROMAN_VALID.fullmatch(r):
        return None
    value = 0
    for i, c in enumerate(r):
        v = _ROMAN_DIGITS[c]
        value += -v if i + 1 < len(r) and _ROMAN_DIGITS[r[i + 1]] > v else v
    return value


# Only after these words is "V" certainly a number and not a letter ("Plan B", "Vitamin C" stay as they are).
_ROMAN_AFTER_RE = re.compile(
    r"\b(Kapitel|Teil|Band|Akt|Szene|Abschnitt|Anhang|Buch|Typ|Stufe|Phase|Level|Staffel|Folge|Episode|Klasse|Liga|"
    r"Runde|Paragraf|Paragraph|Artikel|Absatz|Gruppe|Kategorie|Schritt|Anlage|Abbildung|Tabelle)(" + _H
    + r"+)([IVX]{1,7})(?![\w/])")
_RULERS_M = ("Ludwig|Heinrich|Karl|Friedrich|Wilhelm|Otto|Konrad|Rudolf|Leopold|Ferdinand|Maximilian|Franz|Joseph|"
             "Josef|Johann|Johannes|Georg|Eduard|Richard|Louis|Napoleon|Pius|Benedikt|Gregor|Innozenz|Leo|Paul|"
             "Clemens|Urban|Bonifatius|Alexander|Peter|Iwan|Nikolaus|Christian|Gustav|Philipp|Edward|Henry|George|"
             "Charles|James|William|Albert|Juan|Carlos|Felipe|Sigismund|Lothar|Ottokar|Kasimir")
_RULERS_F = "Elisabeth|Elizabeth|Maria|Katharina|Viktoria|Victoria|Christina|Johanna|Isabella|Margarethe|Mary|Anna"
_RULER_RE = re.compile(r"\b(" + _RULERS_M + "|" + _RULERS_F + r")(s?)(" + _H
                       + r"+)([IVX]{1,7})(\.?)(?![\w])")
_FEMALE_RULERS = frozenset(_RULERS_F.split("|"))


def _replace_roman_after(m: re.Match) -> str:
    r = m.group(3)
    value = _roman_value(r)
    if value is None or r == "X":  # "Teil X" is usually a placeholder
        return m.group()
    return m.group(1) + m.group(2) + cardinal(value)


def _replace_ruler(m: re.Match) -> str:
    """Ruler names: "Ludwig XIV." -> "Ludwig der Vierzehnte", "unter Ludwig XIV." -> "unter Ludwig dem Vierzehnten"."""
    value = _roman_value(m.group(4))
    if value is None:
        return m.group()
    female = m.group(1) in _FEMALE_RULERS
    prev = _preceding(m.string, m.start(), 2)
    w = _plain(prev[0][0]) if prev else ""
    if m.group(2):
        article, ending = ("der", "en") if female else ("des", "en")  # "Ludwigs XIV.": genitive
    elif w in _DATIVE:
        article, ending = ("der", "en") if female else ("dem", "en")
    elif w in _ACCUSATIVE:
        article, ending = ("die", "e") if female else ("den", "en")
    else:
        article, ending = ("die", "e") if female else ("der", "e")
    word = ordinal(value, ending)
    final = _final_period(m.string, m.end()) if m.group(5) else ""
    return m.group(1) + m.group(2) + m.group(3) + article + " " + word[0].upper() + word[1:] + final


def _roman_numerals(t: str) -> str:
    if "I" not in t and "V" not in t and "X" not in t:
        return t
    t = _ROMAN_AFTER_RE.sub(_replace_roman_after, t)
    return _RULER_RE.sub(_replace_ruler, t)


# ================================================================ Dates

_MONTHS = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November",
           "Dezember")
_MONTH_NUMBER = {name.lower(): i for i, name in enumerate(_MONTHS, 1)}
_MONTH_NUMBER.update({"jänner": 1, "jan": 1, "feb": 2, "mär": 3, "mrz": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8,
                      "sep": 9, "sept": 9, "okt": 10, "nov": 11, "dez": 12})
_MONTH = (r"(?:(?:Januar|Jänner|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)"
          r"(?![\w])|(?:Jan|Feb|Mär|Mrz|Apr|Jun|Jul|Aug|Sept|Sep|Okt|Nov|Dez)\.)")

# After these words the day is in the dative or accusative: "am vierzehnten", "bis zum", "für den vierzehnten".
_DATE_ENDING_EN = frozenset("""
am vom zum beim dem den des bis ab seit vor nach zwischen für gegen einschließlich inklusive jeden jedem diesem diesen
""".split())
_AND_WORDS = frozenset({"und", "oder", "sowie", "bzw", "beziehungsweise", ",", "–", "-", "—", "&"})
# Words like these come before a version; "Python 3.12." is not the third of December.
_VERSION_BEFORE = frozenset("""
version versionen release python node java php ruby go rust swift kotlin typescript javascript macos ios android
ubuntu debian fedora linux kernel chrome firefox safari postgres postgresql mysql redis docker npm pip xcode cuda
django react vue angular numpy pandas pytorch torch tensorflow update patch build sdk gcc clang llvm openssl git bash
zsh windows office unity qt electron mlx v
""".split())
# A day without a year ("3.10.") is a date only in such a context, otherwise more likely a section number or version.
_DATE_BEFORE = _DATE_ENDING_EN | {"der", "heute", "morgen", "gestern", "stichtag", "datum", "termin", "frist",
                                  "deadline", "stand", "spätestens", "frühestens", "ab", "bis"} | _WEEKDAY_NAMES
# Without a final dot ("3.10") a date only after these words; after "ab", "bis", "nach" it is more likely a time
# ("ab 8.10 Uhr") or a decimal number ("nach 1.5 Jahren").
_DATE_WITHOUT_DOT = frozenset({"am", "vom", "zum", "beim", "dem", "den", "der"})

_PREVIOUS_DATE = re.compile(r"(?:\d{1,2}\.(?:\d{1,2}\.(?:\d{2,4})?)?|\d{1,2}\." + _H + r"*" + _MONTH + r"(?:" + _H
                            + r"+\d{4})?)" + _H + r"*$")
_ORDINAL_WORD_BEFORE = re.compile(r"(?:erst|zweit|dritt|viert|fünft|sechst|siebt|acht|neunt|zehnt|elft|zwölft|zigst|"
                                  r"ßigst)(e|en|er)(?:" + _H + r"+[A-ZÄÖÜ][a-zäöü]+)?" + _H + r"*$")


def _date_context(s: str, pos: int, depth: int = 0) -> tuple[str, str]:
    """(Inserted word, ending) for a day at ``pos``.

    "14.11." -> ("", "er"), "am 14.11." -> ("", "en"), "der 14.11." -> ("", "e"),
    "am Samstag, 14.11." -> ("dem ", "en"), "am 3. und 4. Mai": the second date takes over the ending of the first.
    """
    prev = _preceding(s, pos, 3)
    if not prev:
        return "", "er"
    w = _plain(prev[0][0])
    if w == "," and len(prev) > 1 and _plain(prev[1][0]) in _WEEKDAY_NAMES:
        return ("dem ", "en") if len(prev) > 2 and _plain(prev[2][0]) == "am" else ("", "er")
    if w in _DATE_ENDING_EN:
        return "", "en"
    if w == "der":
        return "", "e"
    if w in _AND_WORDS and depth < 3:
        conj_pos = prev[0][1]
        earlier = _PREVIOUS_DATE.search(s, max(0, conj_pos - 40), conj_pos)
        if earlier:
            return "", _date_context(s, earlier.start(), depth + 1)[1]
        word = _ORDINAL_WORD_BEFORE.search(s, max(0, conj_pos - 40), conj_pos)
        if word:
            return "", word.group(1)
    return "", "er"


def _date_text(day: int, month: int | None, year_: int | None, ending: str) -> str:
    text = ordinal(day, ending)
    if month:
        text += " " + _MONTHS[month - 1]
    if year_ is not None:
        text += " " + year(year_)
    return text


def _valid_date(day: int, month: int) -> bool:
    return 1 <= day <= 31 and 1 <= month <= 12


def _year_from(text: str | None) -> int | None:
    if not text:
        return None
    n = int(text)
    if len(text) == 2:
        n += 2000 if n < 50 else 1900
    return n


def _time_text(h: int, minute: int, second: int = 0) -> str:
    text = ("ein" if h == 1 else cardinal(h)) + " Uhr"
    if minute:
        text += " " + cardinal(minute)
    if second:
        text += " und " + ("eine Sekunde" if second == 1 else cardinal(second) + " Sekunden")
    return text


_ISO_RE = re.compile(r"(?<![\w.:/-])(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?"
                     r"(?:Z|[+-]\d{2}:?\d{2})?)?(?![\w-]|\.\d)")
_DAY_RANGE_RE = re.compile(r"(?<![\w.,])(\d{1,2})\." + _H + r"*[–—-]" + _H + r"*(\d{1,2})\." + _H
                           + r"?(\d{1,2})\.(?:" + _H + r"?(\d{4})|(\d{2}))?(?![\w]|[.,]\d)")
_NAMED_DAY_RANGE_RE = re.compile(r"(?<![\w.,])(\d{1,2})\." + _H + r"*(?:[–—-]|bis)" + _H + r"*(\d{1,2})\." + _H
                                 + r"*(" + _MONTH + r")(?:" + _H + r"+(\d{4})(?![\d]|[.,]\d))?")
_FULL_DATE_RANGE_RE = re.compile(r"(?<![\w.,])(\d{1,2})\.(\d{1,2})\.(\d{4})?" + _H + r"*[–—-]" + _H
                                 + r"*(\d{1,2})\.(\d{1,2})\.(?:" + _H + r"?(\d{4})|(\d{2}))?(?![\w]|[.,]\d)")
_FULL_DATE_RE = re.compile(r"(?<![\w.,:/])(\d{1,2})\." + _H + r"?(\d{1,2})\.(?:" + _H + r"?(\d{4})|(\d{2}))"
                           r"(?![\w]|[.,:]\d|" + _H + r"*Uhr)")
_NAMED_DATE_RE = re.compile(r"(?<![\w.,])(\d{1,2})\." + _H + r"*(" + _MONTH + r")(?:" + _H
                            + r"+(\d{4})(?![\d]|[.,]\d))?")
_DAY_MONTH_RE = re.compile(r"(?<![\w.,:/])(\d{1,2})\." + _H + r"?(\d{1,2})(\.?)(?![\w]|[.,:]?\d)")


def _replace_iso(m: re.Match) -> str:
    j, mo, t = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not _valid_date(t, mo):
        return m.group()
    inserted, ending = _date_context(m.string, m.start())
    text = inserted + _date_text(t, mo, j, ending)
    if m.group(4):
        h, mi = int(m.group(4)), int(m.group(5))
        if h <= 24 and mi <= 59:
            text += ", " + _time_text(h, mi, int(m.group(6) or 0))
    return text


def _replace_day_range(m: re.Match) -> str:
    """Read "14.–16.11.2026" as "vierzehnter bis sechzehnter November zweitausendsechsundzwanzig"."""
    t1, t2, mo = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (_valid_date(t1, mo) and _valid_date(t2, mo)):
        return m.group()
    inserted, ending = _date_context(m.string, m.start())
    return (inserted + ordinal(t1, ending) + " bis " + _date_text(t2, mo, _year_from(m.group(4) or m.group(5)),
                                                                    ending))


def _replace_named_day_range(m: re.Match) -> str:
    """Read "vom 14. bis 16. November" as "vom vierzehnten bis sechzehnten November"."""
    t1, t2 = int(m.group(1)), int(m.group(2))
    mo = _MONTH_NUMBER[m.group(3).rstrip(".").lower()]
    if not (_valid_date(t1, mo) and _valid_date(t2, mo)):
        return m.group()
    inserted, ending = _date_context(m.string, m.start())
    text = inserted + ordinal(t1, ending) + " bis " + _date_text(t2, mo, _year_from(m.group(4)), ending)
    if m.group(3).endswith(".") and not m.group(4):
        text += _final_period(m.string, m.end())
    return text


def _replace_full_date_range(m: re.Match) -> str:
    """Read "14.11.–16.11.2026" as "vierzehnter November bis sechzehnter November zweitausendsechsundzwanzig"."""
    t1, mo1, t2, mo2 = int(m.group(1)), int(m.group(2)), int(m.group(4)), int(m.group(5))
    if not (_valid_date(t1, mo1) and _valid_date(t2, mo2)):
        return m.group()
    inserted, ending = _date_context(m.string, m.start())
    j1, j2 = _year_from(m.group(3)), _year_from(m.group(6) or m.group(7))
    if mo1 == mo2 and j1 is None:
        first = ordinal(t1, ending)  # same month: "vierzehnter bis sechzehnter November"
    else:
        first = _date_text(t1, mo1, j1, ending)
    return inserted + first + " bis " + _date_text(t2, mo2, j2, ending)


def _replace_full_date(m: re.Match) -> str:
    """Read "14.11.2026" as "vierzehnter November zweitausendsechsundzwanzig", "am 14.11.26" as "am vierzehnten …"."""
    raw_day, raw_month = m.group(1), m.group(2)
    t, mo = int(raw_day), int(raw_month)
    if not _valid_date(t, mo):
        return m.group()
    if m.group(4):  # two-digit year: "1.2.24" is more likely a version, "01.02.24" a date
        prev = _preceding(m.string, m.start(), 1)
        if (len(raw_day) == 1 and len(raw_month) == 1) or (prev and _plain(prev[0][0]) in _VERSION_BEFORE):
            return m.group()
    inserted, ending = _date_context(m.string, m.start())
    return inserted + _date_text(t, mo, _year_from(m.group(3) or m.group(4)), ending)


def _replace_named_date(m: re.Match) -> str:
    """Read "3. Mai" as "dritter Mai", "am 3. Mai 2025" as "am dritten Mai zweitausendfünfundzwanzig"."""
    t = int(m.group(1))
    mo = _MONTH_NUMBER[m.group(2).rstrip(".").lower()]
    if not _valid_date(t, mo):
        return m.group()
    inserted, ending = _date_context(m.string, m.start())
    text = inserted + _date_text(t, mo, _year_from(m.group(3)), ending)
    if m.group(2).endswith(".") and not m.group(3):
        text += _final_period(m.string, m.end())
    return text


def _replace_day_month(m: re.Match) -> str:
    """Read "am 3.10." as "am dritten Oktober". Without a date context it stays (version "3.12", section "1.2.")."""
    t, mo = int(m.group(1)), int(m.group(2))
    if not _valid_date(t, mo):
        return m.group()
    s = m.string
    prev = _preceding(s, m.start(), 3)
    w = _plain(prev[0][0]) if prev else ""
    dot = bool(m.group(3))
    if any(_plain(tok) in _VERSION_BEFORE for tok, _ in prev[:2]):
        return m.group()
    if dot:
        is_date = (not prev or w in _DATE_BEFORE or w == ":"
                   or (w == "," and len(prev) > 1 and _plain(prev[1][0]) in _WEEKDAY_NAMES)
                   or (w in _AND_WORDS and _PREVIOUS_DATE.search(s, max(0, prev[0][1] - 40), prev[0][1]) is not None))
    else:  # no final dot: only after an article ("am 3.10", "bis zum 3.10"), not "ab 8.10 Uhr", "nach 1.5 Jahren"
        is_date = (w in _DATE_WITHOUT_DOT and not _UNIT_AFTER.match(s, m.end())
                   and not _NOUN_AFTER.match(s, m.end()))
    if not is_date:
        return m.group()
    inserted, ending = _date_context(s, m.start())
    text = inserted + _date_text(t, mo, None, ending)
    if dot:
        text += _final_period(s, m.end())
    return text


def _dates(t: str) -> str:
    if "-" in t:
        t = _ISO_RE.sub(_replace_iso, t)
    if "." not in t:
        return t
    t = _DAY_RANGE_RE.sub(_replace_day_range, t)
    t = _NAMED_DAY_RANGE_RE.sub(_replace_named_day_range, t)
    t = _FULL_DATE_RANGE_RE.sub(_replace_full_date_range, t)
    t = _FULL_DATE_RE.sub(_replace_full_date, t)
    t = _NAMED_DATE_RE.sub(_replace_named_date, t)
    return _DAY_MONTH_RE.sub(_replace_day_month, t)


# ================================================================ Phone numbers, IBAN, digit chains

_TEL_INTL_RE = re.compile(r"(?<![\w+])\+(\d{1,3})((?:" + _H + r"?(?:\(0\)|\d+)|" + _H + r"?[/–-]" + _H
                          + r"?\d+)+)(?![\w]|[.,:]\d)")
_TEL_NAT_RE = re.compile(r"(?<![\w.,:/+])(?<!\d[ \u00a0\u202f\u2009])(\(?0\d{2,5}\)?(?:" + _H + r"?[/–-]" + _H + r"?|" + _H + r")\d{2,}(?:(?:"
                         + _H + r"|-)\d+)*)(?![\w]|[.,:]\d)")
_IBAN_RE = re.compile(r"\b([A-Z]{2})(\d{2})((?:" + _H + r"?[0-9A-Z]{4}){3,8}(?:" + _H + r"?[0-9A-Z]{1,3})?)(?![\w])")
_DIGIT_GROUP = re.compile(r"\(0\)|\d+")
_DIGIT_CHAIN_RE = re.compile(r"(?<![\w.,-])\d+(?:-\d+){2,}(?![\w-]|[.,]\d)")


def _tel_text(part: str) -> str:
    return ", ".join("null" if g == "(0)" else digits(g) for g in _DIGIT_GROUP.findall(part))


def _replace_tel_intl(m: re.Match) -> str:
    if sum(c.isdigit() for c in m.group(2)) < 5:
        return m.group()  # "+5 Punkte" is a sign
    return "plus " + _tel_text(m.group(1) + " " + m.group(2))


def _replace_tel_nat(m: re.Match) -> str:
    if sum(c.isdigit() for c in m.group(1)) < 6:
        return m.group()
    return _tel_text(m.group(1))


def _replace_iban(m: re.Match) -> str:
    chunks = [m.group(2)] + re.findall(r"[0-9A-Z]+", m.group(3))
    return m.group(1) + " " + ", ".join(" ".join(_ONES[int(c)] if c.isdigit() else c for c in g) for g in chunks)


# Thousands separated by spaces (DIN 5008: "10 000", also no-break or narrow) are read like "10.000", not as
# "zehn null null null". Phone numbers are already words by then; after "Tel." or "PIN" the groups stay as they are.
_SPACED_THOUSANDS_RE = re.compile(r"(?<![\d.,])\d{1,3}(?:[ \u00a0\u202f\u2009]\d{3})+(?!\d)")
_SPACE_CHAR_RE = re.compile(r"[ \u00a0\u202f\u2009]")


def _replace_spaced_thousands(m: re.Match) -> str:
    prev = [tok for tok in _preceding(m.string, m.start(), 2) if tok[0] != ":"]
    if prev and _plain(prev[0][0]) in _DIGITS_BEFORE:
        return m.group()
    return _SPACE_CHAR_RE.sub(".", m.group())


def _phone_numbers(t: str) -> str:
    if "+" in t:
        t = _TEL_INTL_RE.sub(_replace_tel_intl, t)
    t = _IBAN_RE.sub(_replace_iban, t)
    if "0" in t:
        t = _TEL_NAT_RE.sub(_replace_tel_nat, t)
    if "-" in t:  # ISBN, order numbers: "978-3-16-148410-0" in groups with a short pause
        t = _DIGIT_CHAIN_RE.sub(lambda m: m.group().replace("-", ", "), t)
    return t


# ================================================================ Units (for ranges and numbers with a unit)

# Unit abbreviation -> (singular, plural, gender). Only after a number, so that "m" or "s" alone stay letters.
_UNITS: dict[str, tuple[str, str, str]] = {}


def _unit(abbr: str, singular: str, plural: str | None = None, gender: str = "m") -> None:
    for k in abbr.split("|"):
        _UNITS[k] = (singular, plural or singular, gender)


for _k, _e in (("km", "Kilometer"), ("m", "Meter"), ("dm", "Dezimeter"), ("cm", "Zentimeter"), ("mm", "Millimeter"),
               ("µm|μm", "Mikrometer"), ("nm", "Nanometer"), ("km²", "Quadratkilometer"), ("m²|qm", "Quadratmeter"),
               ("cm²", "Quadratzentimeter"), ("m³", "Kubikmeter"), ("cm³|ccm", "Kubikzentimeter"), ("l", "Liter"),
               ("ml", "Milliliter"), ("cl", "Zentiliter"), ("dl", "Deziliter"), ("hl", "Hektoliter")):
    _unit(_k, _e)
_unit("km/h", "Kilometer pro Stunde")
_unit("m/s", "Meter pro Sekunde")
for _k, _e in (("kg", "Kilogramm"), ("g", "Gramm"), ("mg", "Milligramm"), ("µg|μg", "Mikrogramm"),
               ("kB|KB", "Kilobyte"), ("MB", "Megabyte"), ("GB", "Gigabyte"), ("TB", "Terabyte"), ("PB", "Petabyte"),
               ("KiB", "Kibibyte"), ("MiB", "Mebibyte"), ("GiB", "Gibibyte"), ("TiB", "Tebibyte"), ("Bit|bit", "Bit"),
               ("kbit", "Kilobit"), ("Mbit", "Megabit"), ("Gbit", "Gigabit"), ("Hz", "Hertz"), ("kHz", "Kilohertz"),
               ("MHz", "Megahertz"), ("GHz", "Gigahertz"), ("W", "Watt"), ("kW", "Kilowatt"), ("MW", "Megawatt"),
               ("mW", "Milliwatt"), ("GW", "Gigawatt"), ("V", "Volt"), ("mV", "Millivolt"), ("kV", "Kilovolt"),
               ("A", "Ampere"), ("mA", "Milliampere"), ("px", "Pixel"), ("dB", "Dezibel"), ("Stk.|St.", "Stück")):
    _unit(_k, _e, gender="n")
for _k, _e in (("kbit/s|kbps", "Kilobit"), ("Mbit/s|Mbps", "Megabit"), ("Gbit/s|Gbps", "Gigabit"),
               ("kB/s|KB/s", "Kilobyte"), ("MB/s", "Megabyte"), ("GB/s", "Gigabyte")):
    _unit(_k, _e + " pro Sekunde", gender="n")
_unit("°C|° C", "Grad Celsius")
_unit("°F|° F", "Grad Fahrenheit")
_unit("°", "Grad")
_unit("t", "Tonne", "Tonnen", "f")
_unit("ms", "Millisekunde", "Millisekunden", "f")
_unit("µs|μs", "Mikrosekunde", "Mikrosekunden", "f")
_unit("ns", "Nanosekunde", "Nanosekunden", "f")
_unit("s|sek|sek.|Sek|Sek.|sec", "Sekunde", "Sekunden", "f")
_unit("min|Min|Min.", "Minute", "Minuten", "f")
_unit("h|Std|Std.|std", "Stunde", "Stunden", "f")
_unit("Wh", "Wattstunde", "Wattstunden", "f")
_unit("kWh", "Kilowattstunde", "Kilowattstunden", "f")
_unit("MWh", "Megawattstunde", "Megawattstunden", "f")
_unit("mAh", "Milliamperestunde", "Milliamperestunden", "f")
_unit("kcal", "Kilokalorie", "Kilokalorien", "f")
_unit("fps|FPS", "Bild pro Sekunde", "Bilder pro Sekunde", "n")
_unit("U/min|rpm", "Umdrehung pro Minute", "Umdrehungen pro Minute", "f")
_unit("Mio.|Mio", "Million", "Millionen", "f")
_unit("Mrd.|Mrd", "Milliarde", "Milliarden", "f")
_unit("Bio.", "Billion", "Billionen", "f")
_unit("Tsd.", "Tausend", "Tausend", "n")

_UNIT_ALT = "|".join(re.escape(k) for k in sorted(_UNITS, key=len, reverse=True))
_UNIT_AFTER = re.compile(_H + r"?(?:%|‰|€|\$|(?:" + _UNIT_ALT + r")(?![\w]))")
# A number as it stands before a unit, percent sign or currency: "1.250", "3,5", "1.5", "20".
_NUMBER = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?"


# ================================================================ Ranges: "3-5", "10–20 %", "1618–1648"

_RANGE_RE = re.compile(r"(?<![\w.,:])(?<!\d-)(\d+(?:[.,:]\d+)*)((?:" + _H + r"?(?:%|‰|€|Uhr(?![\w])|(?:"
                       + _UNIT_ALT + r")(?![\w])))?)(" + _H + r"*)([–—‒-])(" + _H
                       + r"*)(\d+(?:[.,:]\d+)*)(?![\d]|[.,:]\d|-\d)")
_EQUALS_AFTER = re.compile(_H + r"*=")
_NOUN_AFTER = re.compile(_H + r"*(?:[A-ZÄÖÜ€$%°]|(?:" + _UNIT_ALT + r")(?![\w]))")


def _to_float(text: str) -> float | None:
    try:
        if _DOTTED_THOUSANDS.fullmatch(text):
            return float(text.replace(".", ""))
        return float(text.replace(",", "."))
    except ValueError:
        return None


def _replace_range(m: re.Match) -> str:
    a, unit, left, dash, right, b = m.groups()
    s = m.string
    if dash == "-" and bool(left) != bool(right):
        return m.group()  # "10 -3": a sign, not a range
    if _EQUALS_AFTER.match(s, m.end()):
        word = "minus"
    elif ":" in a or ":" in b:
        word = "bis"
    elif dash == "-" and not left and len(b) >= 3 and b[0] == "0":
        return a + unit + ", " + b  # "4711-0815": a reference number, not a range
    elif dash != "-":
        word = "bis"
    else:
        va, vb = _to_float(a), _to_float(b)
        word = "bis" if va is not None and vb is not None and va < vb else "minus"
    if (word == "bis" and not unit and len(a) == 4 and len(b) == 4 and a.isdigit() and b.isdigit()
            and 1100 <= int(a) < int(b) <= 2099 and not _NOUN_AFTER.match(s, m.end())):
        return year(int(a)) + " bis " + year(int(b))  # year range: "1618–1648"
    if word == "bis" and not unit and _OCLOCK_AFTER.match(s, m.end()):
        clock = re.fullmatch(r"(\d{1,2})\.(\d{2})", a)
        if clock and int(clock.group(1)) <= 24 and int(clock.group(2)) <= 59:
            a = a.replace(".", ":")  # "9.30–17 Uhr": a time, which the time pass reads afterwards
    return a + unit + " " + word + " " + b


# ================================================================ Times and ratios

_TIME_RE = re.compile(r"(?<![\w.:,])(\d{1,2}):(\d{2})(?::(\d{2}))?(?![\d:]|[.,]\d)((?:" + _H
                      + r"*(?:Uhr|h|Std\.?|Stunden?|min|Min\.?|Minuten?)(?![\w]))?)")
_DOT_OCLOCK_RE = re.compile(r"(?<![\w.,:])(\d{1,2})\.(\d{2})" + _H + r"*Uhr(?![\w])")
_PREP_TIME_RE = re.compile(r"\b([Uu]m|[Gg]egen|[Aa]b|[Bb]is|[Vv]on)(" + _H + r"+)(\d{1,2})\.(\d{2})(?![\d]|\.\d)")
_OCLOCK_MINUTE_RE = re.compile(r"(?<![\w.,:])(\d{1,2})" + _H + r"*Uhr" + _H + r"+(\d{2})(?![\d]|[.,:]\d)")
_OCLOCK_RE = re.compile(r"(?<![\w.,:])(\d{1,2})" + _H + r"*Uhr(?![\w])")
_RATIO_RE = re.compile(r"(?<![\w.:,])(\d+):(\d{1,3}(?:\.\d{3})+|\d+)(?![\d:]|[.,]\d)")  # also "1:25.000"
_OCLOCK_AFTER = re.compile(_H + r"*Uhr(?![\w])")


def _replace_time(m: re.Match) -> str:
    """Read "18:57" as "achtzehn Uhr siebenundfünfzig"; "2:15 min" is a duration: "zwei Minuten fünfzehn"."""
    h, mi, sec = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    unit = m.group(4).strip().rstrip(".")
    if mi > 59 or sec > 59:
        return m.group()
    if unit and unit != "Uhr":
        hours = unit in ("h", "Std", "Stunde", "Stunden")
        if not hours and h == 0:  # "0:45 min" -> "fünfundvierzig Sekunden"
            text = "eine Sekunde" if mi == 1 else cardinal(mi) + " Sekunden"
        else:
            singular, plural = ("Stunde", "Stunden") if hours else ("Minute", "Minuten")
            text = ("eine " + singular if h == 1 else cardinal(h) + " " + plural) + (" " + cardinal(mi) if mi else "")
        return text + (_final_period(m.string, m.end()) if m.group(4).endswith(".") else "")
    if h > 24:
        return m.group()
    return _time_text(h, mi, sec)


def _replace_prep_time(m: re.Match) -> str:
    """Read "um 18.30" as "um achtzehn Uhr dreißig"; "bis 2.50 €" and "ab 1.25 GB" are amounts and quantities."""
    h, mi = int(m.group(3)), int(m.group(4))
    if h > 24 or mi > 59 or _UNIT_AFTER.match(m.string, m.end()):
        return m.group()
    return m.group(1) + m.group(2) + _time_text(h, mi)


def _times(t: str) -> str:
    if ":" in t:
        t = _TIME_RE.sub(_replace_time, t)
    if "Uhr" in t:
        t = _DOT_OCLOCK_RE.sub(lambda m: _time_text(int(m.group(1)), int(m.group(2)))
                               if int(m.group(1)) <= 24 and int(m.group(2)) <= 59 else m.group(), t)
        t = _OCLOCK_MINUTE_RE.sub(lambda m: _time_text(int(m.group(1)), int(m.group(2)))
                                  if int(m.group(1)) <= 24 and int(m.group(2)) <= 59 else m.group(), t)
        t = _OCLOCK_RE.sub(lambda m: _time_text(int(m.group(1)), 0) if int(m.group(1)) <= 24 else m.group(), t)
    if "." in t:
        t = _PREP_TIME_RE.sub(_replace_prep_time, t)
    if ":" in t:
        t = _RATIO_RE.sub(lambda m: m.group(1) + " zu " + m.group(2), t)
    return t


# ================================================================ Operators and signs

# Each pattern swallows the whitespace around the sign; the word gets its spaces in ``_as_word``. Signs that stand
# before a number (±, ~, #, §, √) go first, so that "x ^ ~3" afterwards finds a word next to "^".
_OPERATORS = (
    (re.compile(_H + r"*(?:\+/[-−]|±)" + _H + r"*"), "plus minus"),
    (re.compile(r"(?<![\w~])~" + _H + r"?(?=\d)"), "etwa"),
    (re.compile(r"≈" + _H + r"*(?=\d)"), "ungefähr"),
    (re.compile(r"(?<![\w#&])#(?=\d)"), "Nummer"),
    (re.compile(r"§§" + _H + r"*(?=\d)"), "Paragrafen"),
    (re.compile(r"§" + _H + r"*(?=\d)"), "Paragraf"),
    (re.compile(r"√" + _H + r"*"), "Wurzel aus"),
    (re.compile(r"(?<=[\w)])" + _H + r"*\^" + _H + r"*(?=[-−+(]?[\w])"), "hoch"),
    (re.compile(r"(?<=[\w)])" + _H + r"*\+" + _H + r"*(?=\d)|(?<=\d)" + _H + r"*\+" + _H + r"*(?=[\w(])"), "plus"),
    (re.compile(r"(?<=[\w)\]|])" + _H + r"+−" + _H + r"+(?=[\w(])"), "minus"),  # also "|V| − 1"
    (re.compile(r"(?<=[\w)])" + _H + r"*(?<![=!<>])=(?![=>])" + _H + r"*(?=[-−+]?\d)|(?<=\d)" + _H
                + r"*(?<![=!<>])=(?![=>])" + _H + r"*(?=[\w(])"), "gleich"),
    # "0x1F" is a hex number, "1920x1080" a dimension
    (re.compile(r"(?<=\d)" + _H + r"*[×*]" + _H + r"*(?=\d)|(?<=\d)" + _H + r"+x" + _H
                + r"+(?=\d)|(?<=\d)(?<!\b0)x(?=\d)"), "mal"),
    (re.compile(r"(?<=\d)" + _H + r"*÷" + _H + r"*(?=\d)|(?<=\d)" + _H + r"+:" + _H + r"+(?=\d)"), "geteilt durch"),
    (re.compile(r"(?<=\b[a-zA-Z])/(?=\d)"), "durch"),  # "n/2"; fractions like "3/4" are read by the fraction pass
    # "n-1", "k - 1": variable minus number. Only a single lowercase letter; "COVID-19" and "V-1" stay names.
    (re.compile(r"(?<=\b[a-z])(?:-|" + _H + r"+-" + _H + r"+)(?=\d)"), "minus"),
)
_OPERATOR_CHARS = frozenset("^±+−=×*÷:<>≤≥~≈#§√x/-")
_SIGN_RE = re.compile(r"(?<![\w)\].,:/+])([-−–+])(?=\d)")


def _as_word(word: str):
    """Replacement function: the word with exactly one space on either side, except at the edge or at a parenthesis."""
    def repl(m: re.Match) -> str:
        s, a, e = m.string, m.start(), m.end()
        left = " " if a and s[a - 1] not in " \t\n(" else ""
        right = " " if e < len(s) and s[e] not in " \t\n)" else ""
        return left + word + right
    return repl


_OPERATORS = tuple((pattern, _as_word(word)) for pattern, word in _OPERATORS)

# Comparison: after a quantity ("x < 5", "p < 0,05", "Latenz < 100 ms") "kleiner als", otherwise as in a sentence
# ("in < 100 ms" -> "in unter einhundert Millisekunden", "≥ 3" -> "mindestens drei").
_COMPARISON_RE = re.compile(r"(?<![-=<>])(<=|>=|≤|≥|<|>)(?![<>=])" + _H + r"*(?=[-−+]?\d)")
_QUANTITY_BEFORE = re.compile(r"(?:\b[A-Za-z]|[A-ZÄÖÜ][\w]*|[\w]*\d|\))" + _H + r"*$")
_COMPARISONS = {"<": ("kleiner als", "unter"), ">": ("größer als", "über"), "<=": ("kleiner gleich", "höchstens"),
                "≤": ("kleiner gleich", "höchstens"), ">=": ("größer gleich", "mindestens"),
                "≥": ("größer gleich", "mindestens")}


def _replace_comparison(m: re.Match) -> str:
    s, a = m.string, m.start()
    quantity = _QUANTITY_BEFORE.search(s, max(0, a - 30), a) is not None
    word = _COMPARISONS[m.group(1)][0 if quantity else 1]
    return (" " if a and not s[a - 1].isspace() and s[a - 1] != "(" else "") + word + " "


def _operator_signs(t: str) -> str:
    if not _OPERATOR_CHARS.intersection(t):
        return t
    for pattern, repl in _OPERATORS:
        t = pattern.sub(repl, t)
    if "<" in t or ">" in t or "≤" in t or "≥" in t:
        t = _COMPARISON_RE.sub(_replace_comparison, t)
    return t


def _signs(t: str) -> str:
    """Read "-5" as "minus 5", "+3" as "plus 3" (only at the start of a word, not in "COVID-19" or "V-1")."""
    return _SIGN_RE.sub(lambda m: "plus " if m.group(1) == "+" else "minus ", t)


# ================================================================ Money

_CURRENCY = {"€": ("Euro", "Cent", "m"), "EUR": ("Euro", "Cent", "m"), "Euro": ("Euro", "Cent", "m"),
             "$": ("Dollar", "Cent", "m"), "USD": ("Dollar", "Cent", "m"), "Dollar": ("Dollar", "Cent", "m"),
             "US-Dollar": ("US-Dollar", "Cent", "m"), "£": ("Pfund", "Pence", "n"), "GBP": ("Pfund", "Pence", "n"),
             "Pfund": ("Pfund", "Pence", "n"), "CHF": ("Franken", "Rappen", "m"), "Franken": ("Franken", "Rappen", "m"),
             "¥": ("Yen", "", "m"), "JPY": ("Yen", "", "m"), "Yen": ("Yen", "", "m"), "Cent": ("Cent", "", "m"),
             "ct": ("Cent", "", "m"), "Ct.": ("Cent", "", "m")}
_QUANTITIES = {"Mio": ("Million", "Millionen"), "Mio.": ("Million", "Millionen"), "Million": ("Million", "Millionen"),
               "Millionen": ("Million", "Millionen"), "Mrd": ("Milliarde", "Milliarden"),
               "Mrd.": ("Milliarde", "Milliarden"), "Milliarde": ("Milliarde", "Milliarden"),
               "Milliarden": ("Milliarde", "Milliarden"), "Bio.": ("Billion", "Billionen"),
               "Tsd.": ("Tausend", "Tausend"), "Tausend": ("Tausend", "Tausend")}
_AMOUNT = r"\d{1,3}(?:[.,]\d{3})+(?:[.,](?:\d{1,2}|[-–]{1,2}))?|\d+(?:[.,](?:\d+|[-–]{1,2}))?"
_QUANTITY_ALT = r"Millionen|Million|Milliarden|Milliarde|Tausend|Mio\.|Mrd\.|Bio\.|Tsd\.|Mio|Mrd"
_PER = r"(?:/([^\W\d_][\w²³]*\.?))?"
_MONEY_SUFFIX_RE = re.compile(r"(?<![\w.,])(" + _AMOUNT + r")(?:" + _H + r"?(" + _QUANTITY_ALT + r"))?" + _H
                              + r"?(€|EUR|US-Dollar|Euro|\$|USD|Dollar|£|GBP|Pfund|CHF|Franken|¥|JPY|Yen|Cent|ct|Ct\.)"
                              r"(?![\w])" + _PER)
_MONEY_PREFIX_RE = re.compile(r"(?<![\w])(€|\$|£|¥|EUR|USD|CHF|GBP)" + _H + r"?(" + _AMOUNT + r")(?![\d])(?:" + _H
                              + r"?(" + _QUANTITY_ALT + r")(?![\w]))?" + _PER)


def _amount_parts(raw: str) -> tuple[str, str]:
    """Whole part and decimals of an amount: "1.250,50" -> ("1250", "50"), "1,250.50" -> ("1250", "50"),
    "12,–" -> ("12", ""), "19.99" -> ("19", "99")."""
    raw = re.sub(r"[.,][-–]{1,2}$", "", raw)
    comma, dot = raw.rfind(","), raw.rfind(".")
    if comma == -1 and dot == -1:
        return raw, ""
    if comma != -1 and dot != -1:
        separator = "," if comma > dot else "."
    else:
        separator = "," if comma != -1 else "."
        chunks = raw.split(separator)
        if all(len(g) == 3 for g in chunks[1:]) and (separator == "." or len(chunks) > 2):
            return raw.replace(separator, ""), ""  # thousands separators only
    whole, _, decimals = raw.rpartition(separator)
    return whole.replace(".", "").replace(",", ""), decimals


def _money_text(m_string: str, start: int, raw: str, quantity: str | None, symbol: str, per: str | None) -> str | None:
    name, subunit, gender = _CURRENCY[symbol]
    whole, decimals = _amount_parts(raw)
    prev = _preceding(m_string, start)
    if quantity:  # "2,5 Mrd. €" -> "zwei Komma fünf Milliarden Euro"
        singular, plural = _QUANTITIES[quantity]
        if singular == "Tausend" and not decimals:
            text = cardinal(int(whole) * 1000) + " " + name
        elif not decimals and int(whole) == 1:
            text = _article("", prev, "f") + " " + singular + " " + name
        else:
            number_word = _decimal(whole, decimals) if decimals else cardinal(int(whole))
            text = number_word + " " + plural + " " + name
    elif decimals and (len(decimals) != 2 or not subunit):
        text = _decimal(whole, decimals) + " " + name
    else:
        euro, cent = int(whole), int(decimals or 0)
        if euro == 0 and cent:
            text = (_article("", prev, "m") if cent == 1 else cardinal(cent)) + " " + subunit
        else:
            text = (_article("", prev, gender) if euro == 1 else cardinal(euro)) + " " + name
            if cent:
                text += " " + cardinal(cent)
    if per:
        word = _per_word(per)
        if word is None:
            return text + "/" + per
        text += " pro " + word
    return text


def _per_word(per: str) -> str | None:
    """Word for a "/unit" suffix: "/Monat" -> "Monat", "/kg" -> "Kilogramm", "/h" -> "Stunde"."""
    if per in _UNITS:
        return _UNITS[per][0]
    if per.rstrip(".") in _UNITS:
        return _UNITS[per.rstrip(".")][0]
    if per[0].isupper() and per.isalpha():
        return per
    return None


def _money(t: str) -> str:
    t = _MONEY_PREFIX_RE.sub(lambda m: _money_text(m.string, m.start(), m.group(2), m.group(3), m.group(1), m.group(4))
                             or m.group(), t)
    return _MONEY_SUFFIX_RE.sub(lambda m: _money_text(m.string, m.start(), m.group(1), m.group(2), m.group(3),
                                                      m.group(4)) or m.group(), t)


# ================================================================ Percent and units

_PERCENT_RE = re.compile(r"(?<![\w.,])(" + _NUMBER + r")" + _H + r"?(%|‰)(ig(?:e[nmrs]?)?(?![\w])|-Punkte?n?(?![\w]))?")
_UNIT_RE = re.compile(r"(?<![\w.,])(?<!\d/)(" + _NUMBER + r")" + _H + r"?(" + _UNIT_ALT + r")(?![\w\-²³])" + _PER)
_THOUSAND_K_RE = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)k(?![\w])")
_MULTIPLIER_RE = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)x(?![\w])")
# Operators are already words here ("plus"), so both forms count.
_CALC_WORD_ALT = r"(?:plus|minus|mal|gleich|durch|hoch)"
_CALC_AFTER = re.compile(_H + r"*(?:[-+=*/^<>)−]|" + _CALC_WORD_ALT + r"\b)")
_CALC_BEFORE = re.compile(r"(?:[-+=*/^(−]|\b" + _CALC_WORD_ALT + r")" + _H + r"*$")


def _replace_percent(m: re.Match) -> str:
    word, is_one = _read_number(m.group(1))
    name = "Prozent" if m.group(2) == "%" else "Promille"
    suffix = m.group(3) or ""
    if suffix.startswith("ig"):  # "100%ig" -> "einhundertprozentig"
        return word.replace(" ", "") + name.lower() + suffix
    if suffix:  # "3 %-Punkte" -> "drei Prozentpunkte"
        return ("ein" if is_one else word) + " " + name + suffix[1:].lower()
    return ("ein" if is_one else word) + " " + name


def _replace_unit(m: re.Match) -> str:
    """Read "5 km" as "fünf Kilometer", "1 h" as "eine Stunde", "nach 1 h" as "nach einer Stunde",
    "1,5 s" as "… Sekunden"."""
    raw, abbr, per = m.group(1), m.group(2), m.group(3)
    singular, plural, gender = _UNITS[abbr]
    if abbr == "Tsd." and "," not in raw and "." not in raw:
        text = cardinal(int(raw) * 1000)
    else:
        word, is_one = _read_number(raw)
        text = ((_article("", _preceding(m.string, m.start()), gender) + " " + singular) if is_one
                else (word + " " + plural))
    if per:
        per_word = _per_word(per)
        text += (" pro " + per_word) if per_word else "/" + per
    if abbr.endswith("."):
        text += _final_period(m.string, m.end())
    return text


def _replace_multiplier(m: re.Match) -> str:
    """Read "2x täglich" as "zweimal täglich", "1,5x schneller" as "eins Komma fünf mal schneller", but "3x + 2" as
    "drei x plus 2" (a calculation)."""
    word, is_one = _read_number(m.group(1))
    s = m.string
    if _CALC_AFTER.match(s, m.end()) or _CALC_BEFORE.search(s, max(0, m.start() - 8), m.start()):
        return word + " x"
    if "," in m.group(1) or "." in m.group(1):
        return word + " mal"
    return ("ein" if is_one else word) + "mal"


def _replace_thousand_k(m: re.Match) -> str:
    raw = m.group(1).replace(",", ".")
    value = float(raw) * 1000
    return cardinal(int(value)) if value == int(value) else m.group()


def _units(t: str) -> str:
    if "%" in t or "‰" in t:
        t = _PERCENT_RE.sub(_replace_percent, t)
    t = _UNIT_RE.sub(_replace_unit, t)
    if "k" in t:
        t = _THOUSAND_K_RE.sub(_replace_thousand_k, t)
    if "x" in t:
        t = _MULTIPLIER_RE.sub(_replace_multiplier, t)
    return t


# ================================================================ Fractions, exponents, scientific notation

_UNICODE_FRACTIONS = {"½": (1, 2), "⅓": (1, 3), "⅔": (2, 3), "¼": (1, 4), "¾": (3, 4), "⅕": (1, 5), "⅖": (2, 5),
                      "⅗": (3, 5), "⅘": (4, 5), "⅙": (1, 6), "⅚": (5, 6), "⅐": (1, 7), "⅛": (1, 8), "⅜": (3, 8),
                      "⅝": (5, 8), "⅞": (7, 8), "⅑": (1, 9), "⅒": (1, 10)}
# A unit abbreviation right after the fraction belongs to it ("1/2 kg", "¾ l"); the unit pass therefore skips the
# number after "1/", otherwise the result would be "eins/zwei Kilogramm".
_FRACTION_UNIT = r"(?:" + _H + r"?(" + _UNIT_ALT + r")(?![\w\-²³]))"
_UNICODE_FRACTION_RE = re.compile(r"(?<![\w.,])(\d+)?" + _H + r"?([½⅓⅔¼¾⅕⅖⅗⅘⅙⅚⅐⅛⅜⅝⅞⅑⅒])" + _FRACTION_UNIT + "?")
_FRACTION_RE = re.compile(r"(?<![\w.,/])(\d+)/(\d+)(?:" + _FRACTION_UNIT + r"|(?![\w/]|[.,]\d))")
# After a product name, "/" separates two versions: "Windows 10/11" -> "zehn oder elf", not "zehn von elf".
_PRODUCT_BEFORE = _VERSION_BEFORE - {"version", "versionen", "release", "update", "patch", "build", "v"}
_SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
_AREA_RE = re.compile(r"(?<![\w])(k|c|d|m)?m([²³])(?![\w])")
_EXPONENT_RE = re.compile(r"(?<=[\w)])(⁻)?([⁰¹²³⁴⁵⁶⁷⁸⁹]+)")
_SCIENTIFIC_RE = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)[eE]([-+−]?)(\d+)(?![\w])")


def _denominator(n: int) -> str:
    """Denominator of a fraction: 4 -> "Viertel", 14 -> "Vierzehntel", 20 -> "Zwanzigstel", 100 -> "Hundertstel"."""
    word = ordinal(n, "el")
    return word[0].upper() + word[1:]


def _half(noun: str, prev: list[tuple[str, int]], gender: str | None = None) -> str:
    """Adjective "halb": "eine halbe Stunde", "ein halber Liter", "ein halbes Jahr", after a preposition
    "nach einer halben Stunde"."""
    gender = gender or _gender(noun)
    article = _article(noun, prev, gender)
    return article + " halb" + {"eine": "e", "ein": _STRONG_ENDING[gender]}.get(article, "en")


def _fraction_text(z: int, n: int, prev: list[tuple[str, int]] | None = None, noun: str | None = None,
                   gender: str | None = None) -> str:
    """Fraction z/n as words: "ein halb", "drei Viertel", after a preposition "bei einem Drittel"
    (Drittel, Viertel … are neuter).

    Before a noun "ein halb" becomes an adjective: "½ Stunde" -> "eine halbe Stunde", "1/2 kg" -> "ein halbes …".
    """
    if n == 2:
        if z == 1:
            return _half(noun, prev or [], gender) if noun else "ein halb"
        return cardinal(z) + " Halbe"
    return (_article("", prev or [], "n") if z == 1 else cardinal(z)) + " " + _denominator(n)


def _noun_after(s: str, stop: int) -> str | None:
    """The noun right after a fraction ("½ Stunde"); not a sentence start and not an acronym ("½ TL")."""
    m = _NEXT_WORD.match(s, stop)
    if not m or not m.group(1)[0].isupper() or m.group(1).isupper() or _is_sentence_start(m.group(1)):
        return None
    return m.group(1)


def _with_unit(text: str, abbr: str | None, singular: bool, s: str, stop: int) -> str:
    """Append the spelled-out unit to the read fraction: "drei Viertel" + "l" -> "drei Viertel Liter"."""
    if not abbr:
        return text
    word = _UNITS[abbr][0 if singular else 1]
    return text + " " + word + (_final_period(s, stop) if abbr.endswith(".") else "")


def _replace_unicode_fraction(m: re.Match) -> str:
    z, n = _UNICODE_FRACTIONS[m.group(2)]
    s, abbr = m.string, m.group(3)
    if not m.group(1):  # "½ Stunde" -> "eine halbe Stunde", "¾ l" -> "drei Viertel Liter"
        prev = _preceding(s, m.start())
        if abbr:
            text = _fraction_text(z, n, prev, _UNITS[abbr][0], _UNITS[abbr][2])
        else:
            text = _fraction_text(z, n, prev, _noun_after(s, m.end()))
        return _with_unit(text, abbr, True, s, m.end())
    whole = int(m.group(1))
    head = "ein" if whole == 1 else cardinal(whole)
    if (z, n) == (1, 2):
        text = head + "einhalb"  # "1½" -> "eineinhalb"
    elif n == 4:
        text = head + ("einviertel" if z == 1 else "dreiviertel")
    else:
        text = head + " und " + _fraction_text(z, n)
    return _with_unit(text, abbr, False, s, m.end())


def _replace_fraction(m: re.Match) -> str:
    """Read "3/4" as "drei Viertel", "11/14" as "elf Vierzehntel", "Schritt 3/5" as "Schritt drei von fünf",
    "1/2 kg" as "ein halbes Kilogramm", "Windows 10/11" as "Windows zehn oder elf", "Saison 2024/25"."""
    z, n = int(m.group(1)), int(m.group(2))
    s, abbr = m.string, m.group(3)
    prev = _preceding(s, m.start(), 2)
    w = _plain(prev[0][0]) if prev else ""
    mixed = w[:1].isdigit()  # "2 1/2 kg": rest of a mixed number, unit in the plural
    if (z, n) == (24, 7):
        text = "vierundzwanzig sieben"
    elif 1100 <= z <= 2099 and (n == z + 1 or (n < 100 and n == (z + 1) % 100)):
        text = year(z) + " " + (year(n) if n > 99 else cardinal(n))  # "Saison 2024/25", "2025/2026"
    elif w in _PRODUCT_BEFORE:
        text = cardinal(z) + " oder " + cardinal(n)
    elif prev and _is_label(prev[0][0]) and z <= n and not abbr:
        text = cardinal(z) + " von " + cardinal(n)
    elif n == 0 or z == n:
        text = cardinal(z) + " zu " + cardinal(n)
    elif n == 1 or (n > 100 and n != 1000):
        text = cardinal(z) + " durch " + cardinal(n)
    elif mixed:
        text = _fraction_text(z, n, prev)
    elif abbr:
        text = _fraction_text(z, n, prev, _UNITS[abbr][0], _UNITS[abbr][2])
    else:
        text = _fraction_text(z, n, prev, _noun_after(s, m.end()))
    return _with_unit(text, abbr, 0 < z < n and not mixed, s, m.end())


def _replace_area(m: re.Match) -> str:
    metric_prefix = {"k": "kilo", "c": "zenti", "d": "dezi", "m": "milli", None: ""}[m.group(1)]
    kind = "Quadrat" if m.group(2) == "²" else "Kubik"
    return kind + metric_prefix + "meter"


def _replace_exponent(m: re.Match) -> str:
    return " hoch " + ("minus " if m.group(1) else "") + cardinal(int(m.group(2).translate(_SUPERSCRIPTS)))


def _replace_scientific(m: re.Match) -> str:
    """Read "1e6" as "1 mal zehn hoch sechs"; the number pass reads the mantissa."""
    mantissa = m.group(1).replace(".", ",")
    sign = "minus " if m.group(2) in ("-", "−") else ""
    return mantissa + " mal zehn hoch " + sign + cardinal(int(m.group(3)))


def _fractions(t: str) -> str:
    if "/" in t:
        t = _FRACTION_RE.sub(_replace_fraction, t)
    t = _UNICODE_FRACTION_RE.sub(_replace_unicode_fraction, t)
    if "²" in t or "³" in t:
        t = _AREA_RE.sub(_replace_area, t)
    t = _EXPONENT_RE.sub(_replace_exponent, t)
    if "e" in t or "E" in t:
        t = _SCIENTIFIC_RE.sub(_replace_scientific, t)
    return t


# ================================================================ Versions, thousands with dots

_V_VERSION_RE = re.compile(r"(?<![\w.])v(\d+(?:\.\d+)*)(?![\d]|\.\d)")
_DOTTED_NUMBER_RE = re.compile(r"(?<![\d.,])(\d+(?:\.\d+)+)(,\d+)?(?![\d]|\.\d)")


def _read_dotted(text: str) -> str:
    """Read "2.1.4" as "zwei Punkt eins Punkt vier"; leading zeros digit by digit ("2.01" -> "zwei Punkt null eins")."""
    return " Punkt ".join(digits(g) if len(g) > 1 and g[0] == "0" else cardinal(int(g)) for g in text.split("."))


def _replace_v_version(m: re.Match) -> str:
    prev = _preceding(m.string, m.start(), 1)
    prefix = "" if prev and _plain(prev[0][0]) == "version" else "Version "
    after = m.string[m.end():m.end() + 1]
    return prefix + _read_dotted(m.group(1)) + (" " if after.isalpha() else "")


def _replace_dotted_number(m: re.Match) -> str:
    """Read "3.000" as "dreitausend", "1.250,5" as "… Komma fünf", "3.12" as "drei Punkt zwölf"."""
    s, raw, dec = m.string, m.group(1), m.group(2)
    head = " " if m.start() and s[m.start() - 1].isalpha() else ""
    tail = " " if s[m.end():m.end() + 1].isalpha() else ""
    if _DOTTED_THOUSANDS.fullmatch(raw):
        whole = raw.replace(".", "")
        word = _decimal(whole, dec[1:]) if dec else cardinal(int(whole))
        return head + word + tail
    return head + _read_dotted(raw) + (dec or "") + tail


def _versions(t: str) -> str:
    if "v" in t:
        t = _V_VERSION_RE.sub(_replace_v_version, t)
    if "." in t:
        t = _DOTTED_NUMBER_RE.sub(_replace_dotted_number, t)
    return t


# ================================================================ Ordinals

_ORDINAL_RE = re.compile(r"(?<![\w.,:/])(\d{1,3})\.(?:(" + _H + r"*[–—-]" + _H + r"*)(?=\d{1,3}\.)"
                         r"|(?=[ \t\u00a0\u202f\n,;)!?“”\"»«]|$))")
_ORDINAL_SKIP = re.compile(r"(?:" + _H + r"*[–—-]" + _H + r"*|," + _H + r"*|" + _H
                           + r"+(?:und|oder|bis|sowie|beziehungsweise)" + _H + r"+)\d{1,3}\.")
# After this dot the sentence goes on (comma, question, lowercase word): "Er wurde 2. hinter …", "Wer wurde 2.?"
_NO_SENTENCE_END = re.compile(r"[,;!?“”\"»«]|" + _H + r"+[a-zäöüß]")
_ORDINAL_NOUNS = frozenset("""
platz mal kapitel stock etage obergeschoss liga klasse runde tag woche monat jahr jahrhundert jahrtausend quartal
halbjahr semester auflage advent weltkrieg spieltag halbzeit satz akt teil band generation staffel folge episode stufe
ebene phase preis rang versuch durchgang lauf welle grad ordnung person fall absatz abschnitt schritt iteration version
sprint wahlgang bundesliga sinfonie lektion ausgabe geburtstag jahrestag stelle
""".split())


def _ordinal_ending(s: str, start: int, stop: int, depth: int = 0) -> str | None:
    """Ending for "N." at ``start`` (the token runs up to ``stop``), or None if the dot ends the sentence."""
    prev = _preceding(s, start, 3)
    # Noun after the ordinal, also across a range: "der 3. und 4. Platz", "3.–5. Klasse"
    pos = stop
    skip = _ORDINAL_SKIP.match(s, pos)
    while skip:
        pos = skip.end()
        skip = _ORDINAL_SKIP.match(s, pos)
    noun = _next_word(s, pos)
    if noun and not noun[0].isupper():
        noun = None
    ending = _article_ending(prev, noun)
    if ending:
        return ending
    w = _plain(prev[0][0]) if prev else ""
    if w in _AND_WORDS and depth < 3 and len(prev) > 1 and re.fullmatch(r"\d{1,3}\.", prev[1][0]):
        ending = _ordinal_ending(s, prev[1][1], prev[1][1] + len(prev[1][0]), depth + 1)
        if ending:  # otherwise its own context decides
            return ending
    if w in _AND_WORDS and depth < 3:
        word = _ORDINAL_WORD_BEFORE.search(s, max(0, prev[0][1] - 40), prev[0][1])
        if word:
            return word.group(1)
    line_start = not prev or w == ":" or "\n" in s[prev[0][1]:start]
    continues = _NO_SENTENCE_END.match(s, stop)
    if (noun is None and continues and not (prev and _is_label(prev[0][0]))
            and not (line_start and continues.group()[0].isspace())):  # "1. installiere …": list item
        return "er"  # "Er wurde 2. hinter Hamilton", "Wer wurde 2.?": no sentence end, so an ordinal
    if noun is None or _is_sentence_start(noun):
        return None
    gender = _gender(noun)
    if line_start:  # "1. Installiere numpy" is a list item, "1. Platz" an ordinal
        return _STRONG_ENDING[gender] if noun.lower() in _ORDINAL_NOUNS else None
    if _is_label(prev[0][0]):  # "Kapitel 3. Einleitung"
        return None
    if w in _DATIVE:  # "nach 3. Versuch" -> "nach drittem Versuch"
        return "er" if gender == "f" else "em"
    if w in _ACCUSATIVE:
        return {"m": "en", "f": "e", "n": "es"}[gender]
    return _STRONG_ENDING[gender]


def _replace_ordinal(m: re.Match) -> str:
    """Read "der 3. Platz" as "der dritte Platz", "am 3." as "am dritten", "Ich habe 12." as "Ich habe zwölf."."""
    s, n = m.string, int(m.group(1))
    number_end = m.start() + len(m.group(1)) + 1
    ending = _ordinal_ending(s, m.start(), number_end)
    if ending is None:
        return cardinal(n) + "." + (m.group(2) or "")
    if m.group(2) is not None:  # "3.–5. Klasse" -> "dritte bis fünfte Klasse"
        return ordinal(n, ending) + " bis "
    return ordinal(n, ending) + _final_period(s, m.end())


def _ordinals(t: str) -> str:
    if "." not in t:
        return t
    return _ORDINAL_RE.sub(_replace_ordinal, t)


# ================================================================ Decades, "3te", number lists

_DECADE_RE = re.compile(r"(?<![\w.,])(\d{1,4})er(n|s|innen|in)?(?![a-zäöüß])")
_COLLOQUIAL_ORDINAL_RE = re.compile(r"(?<![\w.,])(\d{1,3})(?:s?te)([nrsm]?)(?![a-zäöüß])")
_LIST_RE = re.compile(r"(?<![\w.,])\d+(?:,\d+){2,}(?![\w]|[.,]\d)")


def _replace_decade(m: re.Match) -> str:
    """Read "80er" as "achtziger", "1990er" as "neunzehnhundertneunziger", "1er" as "einser"."""
    n = int(m.group(1))
    word = "eins" if n == 1 else (year(n) if len(m.group(1)) == 4 else cardinal(n))
    return word + "er" + (m.group(2) or "")


def _replace_list(m: re.Match) -> str:
    chunks = m.group().split(",")
    if 1 <= len(chunks[0]) <= 3 and all(len(g) == 3 for g in chunks[1:]):
        return cardinal(int("".join(chunks)))  # "1,000,000" (English thousands separators)
    return ", ".join(chunks)  # "1,2,3" is an enumeration


# ================================================================ Remaining numbers

_NUMBER_RE = re.compile(r"(\d+)(?:,(\d+))?(-(?=[^\W\d_]))?")
_ATTACHED_SUFFIXES = ("mal", "fach", "malig", "teilig", "stellig", "jährig", "köpfig", "seitig", "stündig", "tägig",
                      "wöchig", "prozentig", "fache", "fachen", "facher", "faches")
_DIGITS_BEFORE = frozenset("""
telefon tel telefonnummer rufnummer handy handynummer mobil mobilnummer fax durchwahl pin tan puk plz postleitzahl
kundennummer kontonummer iban bic blz steuernummer sendungsnummer trackingnummer bestellnummer auftragsnummer
rechnungsnummer vorgangsnummer aktenzeichen ticketnummer seriennummer artikelnummer matrikelnummer personalnummer
versicherungsnummer code pin-code notruf notrufnummer
""".split())
_YEAR_STRONG = frozenset({"jahr", "jahre", "jahres", "jahrs", "anno", "baujahr", "jahrgang", "jahreswechsel"})
_YEAR_BEFORE = frozenset("""
seit bis ab von vor nach um zwischen und oder anfang mitte ende sommer winter herbst frühjahr frühling stand geboren
gestorben gegründet circa ca
""".split())
_CALC_WORDS = frozenset({"mal", "plus", "minus", "durch", "hoch", "geteilt", "gleich", "zu", "x"})
_NEXT_WORD_OR_SIGN = re.compile(_H + r"*([^\W\d_]+|[%€$°£])")
_ONE_RANGE = re.compile(_H + r"+(?:bis|oder|und|–)" + _H + r"+(?:\d[\d.,]*|[a-zäöüß]+)" + _H + r"+[A-ZÄÖÜ]")
_ONE_NOUN = re.compile(_H + r"+(?:([a-zäöüß]+(?:e|er|es|en|em))" + _H + r"+)?([A-ZÄÖÜ][\w]*(?:-[\w]+)*)")


def _is_year(s: str, start: int, stop: int, n: int) -> bool:
    """Whether a four-digit number without separators is read as a year (only 1100–1999 sound different then).

    Quantities almost always stand before a noun or a unit ("1950 Dateien", "1500 m") or after a label
    ("Port 1984"); then it is a cardinal. Otherwise the year reading sounds natural, even for a quantity
    ("fünfzehnhundert"). If the number stands entirely on its own, it counts as a year only from 1900 to 1999.
    """
    prev = _preceding(s, start, 2)
    w = _plain(prev[0][0]) if prev else ""
    if w in _YEAR_STRONG or w in _MONTH_NUMBER:
        return True
    after = _NEXT_WORD_OR_SIGN.match(s, stop)
    next_word = after.group(1) if after else ""
    if next_word and (next_word[0].isupper() or next_word in _UNITS or next_word in "%€$°£"
                      or next_word.lower() in _CALC_WORDS):
        return False  # "1950 Dateien", "1500 m", "1920 mal 1080"
    if w in _YEAR_BEFORE:
        return True  # "seit 1871", also capitalized before the number: "Ende 1989", "Anfang 1850"
    if prev and _is_label(prev[0][0]):
        return False  # "Seite 1999", "Port 1984"
    if 1900 <= n <= 1999:
        return True
    # 1100–1899 in the middle of a sentence: "Er kam 1871 nach Berlin", "Das war 1648."
    return bool(next_word) or bool(prev and prev[0][0][0].isalpha())


def _read_one(s: str, start: int, stop: int) -> str:
    """A lone "1": "eins"; before a noun the article ("1 Datei" -> "eine Datei", "1 bis 2 Tage" -> "ein bis zwei")."""
    if _ONE_RANGE.match(s, stop):
        return "ein"
    m = _ONE_NOUN.match(s, stop)
    if not m or _is_sentence_start(m.group(2)) or m.group(2).isupper():
        return "eins"
    prev = _preceding(s, start, 3)
    if prev and _is_label(prev[0][0]):
        return "eins"  # "Zeile 1 Spalte 2"
    if (len(prev) > 1 and _plain(prev[0][0]) in _CALC_WORDS
            and (prev[1][0] in ")]|" or prev[1][0][0].isdigit() or (len(prev[1][0]) == 1 and prev[1][0].isalpha()))):
        return "eins"  # "n − 1 Vergleiche", "|V| − 1 Durchläufe": the one belongs to the calculation, not to the noun
    if m.group(2).lower() == "uhr":
        return "ein"
    form = _article(m.group(2), prev)
    if form == "ein" and m.group(1) and m.group(1).endswith("en") and _gender(m.group(2)) == "m":
        form = "einen"  # "Ich habe 1 neuen Test" -> "einen neuen Test"
    return form


def _replace_number(m: re.Match) -> str:
    s = m.string
    start, stop = m.span()
    raw, decimals, hyphen = m.group(1), m.group(2), m.group(3)
    char_before = s[start - 1] if start else ""
    char_after = s[stop] if stop < len(s) else ""
    if decimals is not None:
        word = _decimal(raw, decimals)
    elif len(raw) > 1 and raw[0] == "0":
        word = digits(raw)
    elif len(raw) > 15:
        word = digits(raw)
    else:
        n = int(raw)
        prev = [tok for tok in _preceding(s, start, 2) if tok[0] != ":"]
        if len(raw) >= 3 and prev and _plain(prev[0][0]) in _DIGITS_BEFORE:
            word = digits(raw)  # "PLZ 52062", "PIN: 1234"
        elif len(raw) == 4 and 1100 <= n <= 1999 and not char_before.isalpha() and _is_year(s, start, stop, n):
            word = year(n)
        elif n == 1 and not char_before.isalpha():
            if hyphen or (char_after.islower() and s.startswith(_ATTACHED_SUFFIXES, stop)):
                word = "ein"  # "1-mal", "1fach", "1-Zimmer-Wohnung"
            elif char_after.isalpha():
                word = "eins"
            else:
                word = _read_one(s, start, stop)
        else:
            word = cardinal(n)
    head = " " if char_before.isalpha() else ""
    if hyphen:  # "3-mal" -> "dreimal", "3-Zimmer-Wohnung" -> "drei-Zimmer-Wohnung"
        return head + word + ("" if char_after.islower() else "-")
    if char_after.isalpha():
        if char_after.islower() and s.startswith(_ATTACHED_SUFFIXES, stop):
            return head + word  # "5fach" -> "fünffach"
        return head + word + " "  # "5G" -> "fünf G"
    return head + word


def _numbers(t: str) -> str:
    if "e" in t:
        t = _COLLOQUIAL_ORDINAL_RE.sub(lambda m: ordinal(int(m.group(1)), "e" + m.group(2)), t)
        t = _DECADE_RE.sub(_replace_decade, t)
    if "," in t:
        t = _LIST_RE.sub(_replace_list, t)
    return _NUMBER_RE.sub(_replace_number, t)


# ================================================================ Symbols without a number

_SYMBOL_RE = re.compile(r"(?<![\w/])km/h(?![\w])|°C|°F|‰|%|€|£|§§|§|" + _H + r"&" + _H)
_SYMBOLS = {"km/h": "Kilometer pro Stunde", "°C": "Grad Celsius", "°F": "Grad Fahrenheit", "‰": "Promille",
            "%": "Prozent", "€": "Euro", "£": "Pfund", "§§": "Paragrafen", "§": "Paragraf"}


def _replace_symbol(m: re.Match) -> str:
    raw = m.group()
    if raw.strip() == "&":
        return raw[0] + "und" + raw[-1]
    return _SYMBOLS[raw]


_DIGIT = re.compile(r"\d")
_SYMBOL_CHARS = frozenset("%‰€£§&°/")
_FRACTION_CHARS = frozenset("½⅓⅔¼¾⅕⅖⅗⅘⅙⅚⅐⅛⅜⅝⅞⅑⅒²³¹⁰⁴⁵⁶⁷⁸⁹")


def normalize_de(text: str) -> str:
    """Prepare a German sentence for the voice: numbers, dates, times, amounts, units, phone numbers, versions,
    abbreviations and operators are spelled out the way they are read aloud.

    >>> normalize_de("Am 3. Mai um 18:57 Uhr: 1,5 kg für 12,50 €.")
    'Am dritten Mai um achtzehn Uhr siebenundfünfzig: eins Komma fünf Kilogramm für zwölf Euro fünfzig.'
    """
    if not text:
        return text
    t = _abbreviations(text)
    if _DIGIT.search(t):
        t = _dates(t)
        t = _phone_numbers(t)
        t = _SPACED_THOUSANDS_RE.sub(_replace_spaced_thousands, t)
        if "-" in t or "–" in t or "—" in t or "‒" in t:
            t = _RANGE_RE.sub(_replace_range, t)
        t = _times(t)
        t = _operator_signs(t)
        t = _signs(t)
        t = _money(t)
        t = _units(t)
        t = _fractions(t)
        t = _versions(t)
        t = _ordinals(t)
        t = _numbers(t)
    else:
        t = _operator_signs(t)
        if _FRACTION_CHARS.intersection(t):  # "½ Stunde", "x²" without ordinary digits
            t = _fractions(t)
    if _SYMBOL_CHARS.intersection(t):
        t = _SYMBOL_RE.sub(_replace_symbol, t)
    if t != text:
        # Second, cheap pass for what only now stands free: operators next to a word ("5 £ − k") and abbreviations
        # that were stuck to a number or a symbol ("1999Tel.", "Fr. %").
        t = _operator_signs(t)
        if "." in t:
            t = _abbreviations(t)
    return _roman_numerals(t)
