"""Englische Sätze sprechbar machen: Zahlen, Beträge, Daten, Uhrzeiten, Einheiten und Abkürzungen ausschreiben.

Die Stimme liest Ziffern und Zeichen nicht zuverlässig: Aus „$1,250.50“ wird sonst Kauderwelsch, aus „3.12“ je nach
Laune „three twelve“ oder „three point one two“. ``normalize_en`` schreibt darum alles so aus, wie ein
amerikanischer Sprecher es vorliest:

- Zahlen ohne „and“ („one hundred ten“), Tausender-Kommas werden gelesen („3,000“ -> „three thousand“),
  Dezimalzahlen ziffernweise („1.25“ -> „one point two five“);
- Jahreszahlen paarweise, aber nur im Jahres-Zusammenhang („in 2026“ -> „in twenty twenty-six“, „port 2026“ bleibt
  „two thousand twenty-six“); Datum mit Monat vorn („November fourteenth, twenty twenty-six“);
- Beträge mit Währung und Cent („$1,250.50“ -> „one thousand two hundred fifty dollars and fifty cents“), Prozent,
  Uhrzeiten („6:57 PM“ -> „six fifty-seven PM“, „9:05“ -> „nine oh five“), Ordnungszahlen, Bereiche („3-5“ ->
  „three to five“), Versionen, IP-Adressen, Telefonnummern (Zifferngruppen), Brüche, Potenzen, Vorzeichen;
- Einheiten nach Zahlen mit Einzahl und Mehrzahl („1 second“, „1.5 seconds“, „100 km/h“);
- gängige Abkürzungen („e.g.“ -> „for example“, „Dr. Smith“ -> „doctor Smith“, „No. 5“ -> „number five“).

Aufbau: eine feste Folge von Durchgängen, jeder ein vorkompilierter regulärer Ausdruck mit Rückruf. Die Reihenfolge
zählt, weil spätere Durchgänge nur sehen, was frühere übrig lassen: erst Formen mit fester Gestalt (Datum, Uhrzeit,
Telefon, Version), dann Bereiche, Beträge, Prozent, Brüche, Vorzeichen und Einheiten, zuletzt alle übrigen Zahlen.
Text, an dem nichts zu tun ist, bleibt Zeichen für Zeichen gleich (kein globales Zusammenziehen von Leerraum).

Die Funktion läuft für jeden Satz der gestreamten Antwort. Die Muster kommen ohne verschachtelte Wiederholungen aus,
damit das Rückverfolgen nicht ausufert; ein typischer Satz braucht deutlich unter einer Millisekunde.
"""
from __future__ import annotations

import re

__all__ = ["normalize_en", "cardinal", "ordinal", "year", "digits"]

# ================================================================================================= Zahlwörter
_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
         "seventeen eighteen nineteen").split()
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_SCALES = ((10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (10**3, "thousand"))
_MAX_CARDINAL = 10**15 - 1  # darüber spricht niemand Zahlwörter, sondern Ziffern


def _under_1000(n: int) -> str:
    """1 bis 999 als Wörter, amerikanisch ohne „and“: 110 -> „one hundred ten“."""
    hundreds, rest = divmod(n, 100)
    parts = []
    if hundreds:
        parts.append(_ONES[hundreds] + " hundred")
    if rest:
        if rest < 20:
            parts.append(_ONES[rest])
        else:
            tens, ones = divmod(rest, 10)
            parts.append(_TENS[tens] + ("-" + _ONES[ones] if ones else ""))
    return " ".join(parts)


def digits(text: str) -> str:
    """Ziffer für Ziffer: „0241“ -> „zero two four one“. Andere Zeichen fallen weg."""
    return " ".join(_ONES[int(c)] for c in text if c.isdecimal())


def cardinal(n: int) -> str:
    """Grundzahl: 1250000 -> „one million two hundred fifty thousand“, -7 -> „minus seven“."""
    if n < 0:
        return "minus " + cardinal(-n)
    if n < 20:
        return _ONES[n]
    if n > _MAX_CARDINAL:
        return digits(str(n))
    parts = []
    for value, name in _SCALES:
        if n >= value:
            count, n = divmod(n, value)
            parts.append(_under_1000(count) + " " + name)
    if n:
        parts.append(_under_1000(n))
    return " ".join(parts)


_IRREGULAR_ORDINALS = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth",
                       "nine": "ninth", "twelve": "twelfth"}
_LAST_WORD = re.compile(r"[a-z]+$")


def ordinal(n: int) -> str:
    """Ordnungszahl: 1 -> „first“, 14 -> „fourteenth“, 21 -> „twenty-first“, 100 -> „one hundredth“."""
    words = cardinal(n)
    m = _LAST_WORD.search(words)
    last = m.group()
    if last in _IRREGULAR_ORDINALS:
        last = _IRREGULAR_ORDINALS[last]
    elif last.endswith("y"):
        last = last[:-1] + "ieth"
    else:
        last += "th"
    return words[:m.start()] + last


def year(n: int) -> str:
    """Jahreszahl, wie man sie spricht: 1999 -> „nineteen ninety-nine“, 2026 -> „twenty twenty-six“,
    2000 -> „two thousand“, 2005 -> „two thousand five“, 1900 -> „nineteen hundred“, 1905 -> „nineteen oh five“."""
    if not 1000 <= n <= 9999 or n % 1000 < 10:
        return cardinal(n)
    high, low = divmod(n, 100)
    if low == 0:
        return cardinal(high) + " hundred"
    if low < 10:
        return cardinal(high) + " oh " + _ONES[low]
    return cardinal(high) + " " + cardinal(low)


def _integer(raw: str) -> str:
    """Ganzzahl aus dem Text, mit oder ohne Tausender-Kommas."""
    plain = raw.replace(",", "")
    if len(plain) > 1 and plain[0] == "0":
        return digits(plain)  # „007“, „0241“: führende Null heißt Kennung, nicht Menge
    if "," not in raw and len(plain) >= 7 and not plain.endswith("000"):
        return digits(plain)  # lange Zahl ohne Kommas: Kennung oder Zeitstempel, keine Menge
    return cardinal(int(plain))


def _amount(raw: str) -> str:
    """Zahl aus dem Text als Wörter: „1,250“, „1.25“ (ziffernweise nach dem Punkt), „.5“."""
    whole, dot, frac = raw.partition(".")
    if not dot:
        return _integer(whole)
    left = _integer(whole) if whole else ""
    return (left + " point " + digits(frac)).strip()


def _paired(raw: str) -> str:
    """Vierstellige Zahl paarweise wie eine Jahreszahl („8080“ -> „eighty eighty“, „1080“ -> „ten eighty“),
    runde Tausender und alles andere als Grundzahl. Für Ports und Bildmaße."""
    if len(raw) == 4 and raw[0] != "0":
        return year(int(raw))
    if len(raw) == 3 and raw[0] != "0" and raw[1:] != "00":
        return _ONES[int(raw[0])] + " " + _minutes(int(raw[1:]))  # „720“ -> „seven twenty“
    return _integer(raw)


def _plural_number(words: str) -> str:
    """Zahlwort in die Mehrzahl (Jahrzehnte, „tens of“): „nineteen ninety“ -> „nineteen nineties“."""
    return words[:-1] + "ies" if words.endswith("y") else words + "s"


# ================================================================================================= Hilfen
# Zahl, wie sie im Text steht: „1,250.50“, „1250“, „1.25“. Tausender-Kommas nur in Dreiergruppen.
_NUM = r"(?:\d{1,3}(?:,\d{3})+(?!\d)|\d+)(?:\.\d+)?"


_NEXT_SENTENCE = re.compile(r"\s+[\"'“‘(]?[A-Z]")


def _ends_sentence(s: str, j: int) -> bool:
    """Endet nach Position ``j`` der Satz? Ja am Textende (nur noch Leerraum, schließende Zeichen) und vor
    Leerraum mit Großbuchstaben. Dann ist der Punkt einer Abkürzung zugleich der Schlusspunkt („..., etc.“)."""
    return not s[j:].strip(" \t\n\"'”’)]") or bool(_NEXT_SENTENCE.match(s, j))

# ================================================================================================= 1 Abkürzungen
_TITLES = {"mr": "mister", "mrs": "missus", "ms": "miz", "dr": "doctor", "prof": "professor", "st": "saint",
           "rev": "reverend", "sgt": "sergeant", "capt": "captain", "lt": "lieutenant", "gov": "governor"}
# Vor einem Namen; auch als Paar vor einem Namen: „Mr. and Mrs. Smith“, „Dr. & Mrs. Jones“
_TITLE_RE = re.compile(r"\b(Mr|Mrs|Ms|Dr|Prof|St|Rev|Sgt|Capt|Lt|Gov)\.(?=\s+[A-Z])"
                       r"|\b(Mr|Mrs|Ms|Dr|Prof)\.(?=\s+(?:and|&)\s+(?:Mr|Mrs|Ms|Dr|Prof)\.\s)")

_AFTER_NAME = {"jr": "junior", "sr": "senior", "inc": "Incorporated", "ltd": "Limited", "corp": "Corporation",
               "st": "Street", "ave": "Avenue", "blvd": "Boulevard", "rd": "Road", "dr": "Drive", "ln": "Lane"}
# Nach einem großgeschriebenen Namen: „John Smith Jr.“, „Apple Inc.“, „Main St.“ („St. Louis“ ist oben schon „saint“).
_AFTER_NAME_RE = re.compile(r"\b([A-Z][A-Za-z]*,?\s)(Jr|Sr|Inc|Ltd|Corp|St|Ave|Blvd|Rd|Dr|Ln)\.")

_ABBREVIATIONS = {"e.g.": "for example", "i.e.": "that is", "etc.": "et cetera", "etc": "et cetera",
                  "vs.": "versus", "vs": "versus", "approx.": "approximately", "approx": "approximately",
                  "cf.": "compare", "esp.": "especially", "incl.": "including", "excl.": "excluding",
                  "a.k.a.": "also known as", "w/o": "without", "w/": "with"}
# Groß nur am Satzanfang („E.g.“); „VS Code“ ist ein Name und bleibt.
_ABBR_RE = re.compile(
    r"(?<![\w.])([Ee]\.\s?g\.|[Ii]\.\s?e\.|a\.k\.a\.|[Ee]tc\.?|[Vv]s\.|vs|[Aa]pprox\.?"
    r"|[Cc]f\.|[Ee]sp\.|[Ii]ncl\.|[Ee]xcl\.)(?=[\s,;:!?)\]]|$)"
    r"|(?<![\w/])([Ww]/o|[Ww]/)(?=\s|[A-Za-z])")

_NUMBERING = {"no": "number", "nos": "numbers", "fig": "figure", "figs": "figures", "eq": "equation",
              "eqs": "equations", "sec": "section", "ch": "chapter", "vol": "volume", "pp": "pages", "p": "page",
              "pt": "part", "art": "article", "para": "paragraph", "ex": "example", "#": "number"}
# „No. 5“, „Fig. 3“, „pp. 10-12“, „#42“: nur direkt vor einer Zahl („No. I don't think so.“ bleibt, ein kleines
# „no. 5“ ist eher Satzende als Abkürzung).
_NUMBERING_RE = re.compile(r"\b(No|Nos|Fig|fig|Figs|Eq|Eqs|Sec|Ch|Vol|vol|pp|p|Pt|Art|Para|Ex)\.\s?(?=\d)"
                           r"|(?<![\w#&])(#)\s?(?=\d)")


def _title(m: re.Match) -> str:
    return _TITLES[(m.group(1) or m.group(2)).lower()]


def _after_name(m: re.Match) -> str:
    word = _AFTER_NAME[m.group(2).lower()]
    # Der Punkt der Abkürzung ist am Satzende zugleich der Schlusspunkt: „... by Apple Inc.“
    return m.group(1) + word + ("." if _ends_sentence(m.string, m.end()) else "")


def _abbreviation(m: re.Match) -> str:
    raw = m.group(1) or m.group(2)
    key = raw.lower().replace(" ", "")
    word = _ABBREVIATIONS[key]
    if raw[0].isupper():
        word = word[:1].upper() + word[1:]  # „E.g.“ -> „For example“
    if key == "etc." and _ends_sentence(m.string, m.end()):
        word += "."  # „..., etc.“ am Satzende: der Punkt bleibt Schlusspunkt
    if key == "w/" and m.end() < len(m.string) and m.string[m.end()].isalpha():
        word += " "  # „w/the“ -> „with the“
    return word


def _numbering(m: re.Match) -> str:
    return _NUMBERING[(m.group(1) or m.group(2)).lower()] + " "


_COPYRIGHT_RE = re.compile(r"(\b[Cc]opyright\s*)?©\s?")


def _abbreviations(s: str) -> str:
    s = _COPYRIGHT_RE.sub(lambda m: m.group(1) or "copyright ", s)  # „© 2026“ -> „copyright 2026“
    s = _TITLE_RE.sub(_title, s)
    s = _AFTER_NAME_RE.sub(_after_name, s)
    s = _ABBR_RE.sub(_abbreviation, s)
    return _NUMBERING_RE.sub(_numbering, s)


# ================================================================================================= 2 Kennungen
_HEX_RE = re.compile(r"(?<![\w.])0x([0-9A-Fa-f]+)\b")
# Commit-Hashes und UUIDs („a1b2c3d“, „550e8400-e29b-…“): mindestens 7 Zeichen, Ziffern und Buchstaben a-f gemischt
_HASH_RE = re.compile(r"(?<![\w-])(?=[0-9a-fA-F-]*\d)(?=[0-9a-fA-F-]*[a-fA-F])[0-9a-fA-F]{7,}(?:-[0-9a-fA-F]{2,})*"
                      r"(?![\w-])")
_SCIENTIFIC_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)[eE]([-+−]?)(\d+)(?![\w.])")  # „1e-5“ -> „one e minus five“
_RESOLUTION_RE = re.compile(r"(?<![\w.])(480|540|576|720|1080|1440|2160|4320)([pi])\b")  # „1080p“


def _spell(text: str) -> str:
    """Zeichen für Zeichen: Ziffern als Wörter, Buchstaben groß (als Buchstaben gelesen), Bindestriche als Pause."""
    return ", ".join(" ".join(_ONES[int(c)] if c.isdecimal() else c.upper() for c in part)
                     for part in text.split("-"))


def _hex(m: re.Match) -> str:
    return "hex " + _spell(m.group(1))


def _identifiers(s: str) -> str:
    s = _HEX_RE.sub(_hex, s)
    s = _HASH_RE.sub(lambda m: _spell(m.group(0)), s)
    s = _SCIENTIFIC_RE.sub(lambda m: _amount(m.group(1)) + " e " + _SIGN_WORDS[m.group(2)] + _integer(m.group(3)), s)
    return _RESOLUTION_RE.sub(lambda m: _paired(m.group(1)) + " " + m.group(2), s)


# ================================================================================================= 3 Datum
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
_MONTH_NUMBER = {name.lower(): i for i, name in enumerate(MONTHS, 1)}
_MONTH_NUMBER.update({"jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9,
                      "oct": 10, "nov": 11, "dec": 12})
_MONTH = (r"(January|February|March|April|May|June|July|August|September|October|November|December"
          r"|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec)")
_DAY_END = r"(?![\w:%]|[.,]\d)"  # Tag oder Jahr enden hier (kein „14:30“, „14%“, „14.5“)

# ISO „2026-11-14“, auch mit Uhrzeit „2026-11-14T18:57:00Z“ (die Uhrzeit übernimmt der Uhrzeit-Durchgang).
_ISO_RE = re.compile(r"(?<![\w.\-])(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}:\d{2}(?::\d{2})?)(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})?)?"
                     r"(?![\w]|-\d)")
_DOTTED_RE = re.compile(r"(?<![\w.])(\d{1,2})\.(\d{1,2})\.(\d{4})(?![\w]|\.\d)")  # europäisch: 14.11.2026
_SLASH_RE = re.compile(r"(?<![\w/.])(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})(?![\w/]|\.\d)")  # 11/14/2026
_DASHED_RE = re.compile(r"(?<![\w.\-])(\d{1,2})-(\d{1,2})-(\d{4})(?![\w\-]|\.\d)")  # 11-14-2026 (nur mit Jahrhundert)
# Tagesbereich „Nov 14–16“; folgt AM/PM oder eine Uhrzeit, ist die Zahl eine Stunde („Nov 1 - 3 PM“)
_DAY_TO = r"(?:\s?[-–—]\s?(\d{1,2})(?:st|nd|rd|th)?(?!\s?[AaPp]\.?[Mm]\b|:\d))?"
_MONTH_DAY_RE = re.compile(r"\b" + _MONTH + r"\.?\s+(\d{1,2})(?:st|nd|rd|th)?" + _DAY_TO + r"(?:,?\s+(\d{4}))?"
                           + _DAY_END)
_DAY_MONTH_RE = re.compile(r"(?<![\w.,])(?:(\d{1,2})(?:st|nd|rd|th)?\s?[-–—]\s?)?(\d{1,2})(?:st|nd|rd|th)?\s+" + _MONTH
                           + r"(?:\.(?=\s+\d))?(?![a-z])(?:,?\s+(\d{4})" + _DAY_END + r")?")
_MONTH_YEAR_RE = re.compile(r"\b" + _MONTH + r"\.?,?\s+(\d{4})" + _DAY_END)


def _date(month: int, day: int, year_number: int | None) -> str | None:
    """„November fourteenth, twenty twenty-six“; ``None`` bei unmöglichem Datum."""
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    words = MONTHS[month - 1] + " " + ordinal(day)
    return words + ", " + year(year_number) if year_number is not None else words


def _iso(m: re.Match) -> str:
    words = _date(int(m.group(2)), int(m.group(3)), int(m.group(1)))
    if words is None:
        return m.group(0)
    if m.group(4):
        words += " at " + m.group(4)  # wird gleich als Uhrzeit gelesen
        if m.group(5) == "Z":
            words += " UTC"
    return words


def _dotted(m: re.Match) -> str:
    return _date(int(m.group(2)), int(m.group(1)), int(m.group(3))) or m.group(0)


def _slash(m: re.Match) -> str:
    first, second, y = int(m.group(1)), int(m.group(2)), m.group(3)
    y = int(y) if len(y) == 4 else 2000 + int(y)
    if first > 12 >= second:
        first, second = second, first  # 14/11/2026: Tag zuerst (europäisch)
    return _date(first, second, y) or m.group(0)


def _day_range(month: str, first: str, last: str | None, y: str | None) -> str | None:
    """Datum oder Tagesbereich: „November fourteenth to sixteenth, twenty twenty-six“; ``None``, wenn unmöglich."""
    words = _date(_MONTH_NUMBER[month.lower()], int(first), None)
    if words is None or (last and not int(first) < int(last) <= 31):
        return None
    if last:
        words += " to " + ordinal(int(last))
    return words + ", " + year(int(y)) if y else words


def _month_day(m: re.Match) -> str:
    month, day, last, y = m.groups()
    return _day_range(month, day, last, y) or m.group(0)


def _day_month(m: re.Match) -> str:
    first, day, month, y = m.groups()
    return (_day_range(month, first, day, y) if first else _day_range(month, day, None, y)) or m.group(0)


def _month_year(m: re.Match) -> str:
    return MONTHS[_MONTH_NUMBER[m.group(1).lower()] - 1] + " " + year(int(m.group(2)))


def _dates(s: str) -> str:
    s = _ISO_RE.sub(_iso, s)
    s = _DOTTED_RE.sub(_dotted, s)
    s = _SLASH_RE.sub(_slash, s)
    s = _DASHED_RE.sub(_slash, s)
    s = _MONTH_DAY_RE.sub(_month_day, s)
    s = _DAY_MONTH_RE.sub(_day_month, s)
    return _MONTH_YEAR_RE.sub(_month_year, s)


# ================================================================================================= 4 Uhrzeit
_AMPM = r"(?:([AaPp])[Mm]|([AaPp])\.\s?[Mm]\.)(?![A-Za-z])"
_CLOCK = r"(\d{1,2}):(\d{2})(?::(\d{2}))?(?!\d|:\d|\.\d)"
# „6:57 PM“, „18:57“, „9:00-17:00“, „9:00–11:30 a.m.“
_TIME_RE = re.compile(r"(?<![\w:.])" + _CLOCK + r"(?:\s?" + _AMPM + r")?"
                      r"(?:(\s?[-–—]\s?)" + _CLOCK + r"(?:\s?" + _AMPM + r")?)?")
# „6 PM“, „6pm“, „9-11 a.m.“
_HOUR_RE = re.compile(r"(?<![\w:.])(?:(\d{1,2})\s?[-–—]\s?)?(\d{1,2})\s?" + _AMPM)


def _minutes(mi: int) -> str:
    return "oh " + _ONES[mi] if mi < 10 else cardinal(mi)


def _clock(h: int, mi: int, sec: int | None, ampm: str | None) -> str | None:
    """Uhrzeit als Wörter; ``None``, wenn es keine gültige Uhrzeit ist."""
    if mi > 59 or (sec is not None and sec > 59):
        return None
    if ampm:
        if not 1 <= h <= 12:
            return None
        words = cardinal(h) + ("" if mi == 0 else " " + _minutes(mi)) + " " + ampm
    else:
        if h > 24 or (h == 24 and mi):
            return None
        if mi == 0 and h in (0, 24):
            words = "midnight"
        elif mi == 0:
            # 12-Stunden-Form „nine o'clock“, 24-Stunden-Form wie gesprochen „eighteen hundred“
            words = cardinal(h) + (" o'clock" if h <= 12 else " hundred")
        else:
            words = cardinal(h) + " " + _minutes(mi)
    if sec:
        words += " and " + cardinal(sec) + (" second" if sec == 1 else " seconds")
    return words


def _ampm(letter_plain: str | None, letter_dotted: str | None) -> str | None:
    letter = letter_plain or letter_dotted
    return letter.upper() + "M" if letter else None


def _time(m: re.Match) -> str:
    g = m.groups()
    ampm1, ampm2 = _ampm(g[3], g[4]), _ampm(g[9], g[10])
    if g[5] and ampm2 and not ampm1 and 1 <= int(g[0]) <= 12:
        ampm1 = ampm2  # „9:00-11:30 AM“: beide Zeiten vormittags
    first = _clock(int(g[0]), int(g[1]), int(g[2]) if g[2] else None, ampm1)
    if first is None:
        return m.group(0)
    words = first
    if g[5]:
        second = _clock(int(g[6]), int(g[7]), int(g[8]) if g[8] else None, ampm2)
        if second is None:
            return m.group(0)
        if ampm1 and ampm1 == ampm2 and first.endswith(" " + ampm1):
            first = first[:-3]  # „nine to eleven thirty AM“ statt „nine AM to eleven thirty AM“
        words = first + " to " + second
    dotted_last = g[10] if g[5] else g[4]
    if dotted_last and _ends_sentence(m.string, m.end()):
        words += "."  # „a.m.“ am Satzende: der Punkt bleibt Schlusspunkt
    return words


def _hour(m: re.Match) -> str:
    start, h, ampm = m.group(1), int(m.group(2)), _ampm(m.group(3), m.group(4))
    if not 1 <= h <= 12 or (start and not 1 <= int(start) <= 12):
        return m.group(0)
    words = (cardinal(int(start)) + " to " if start else "") + cardinal(h) + " " + ampm
    if m.group(4) and _ends_sentence(m.string, m.end()):
        words += "."
    return words


# Was nach dem Doppelpunkt keine Uhrzeit ist, ist ein Verhältnis oder Spielstand: „16:9“, „2:1“ -> „to“.
_RATIO_RE = re.compile(r"(?<![\w:.])(\d+):(\d+)(?![\d:]|\.\d)")
# Strich zwischen zwei schon ausgeschriebenen Uhrzeiten mit AM/PM: „9am-5pm“, „9:30 AM - 5 PM“ -> „to“.
# Rechts muss wieder eine Uhrzeit stehen, sonst ist es ein Gedankenstrich („at 9 AM - two of us ...“).
_TIME_DASH_RE = re.compile(r"(?<=[AP]M)\s?[-–—]\s?(?=(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven"
                           r"|twelve)(?: (?:oh )?[a-z]+(?:-[a-z]+)?)? [AP]M\b|noon\b|midnight\b)")


def _times(s: str) -> str:
    s = _TIME_RE.sub(_time, s)
    s = _HOUR_RE.sub(_hour, s)
    s = _TIME_DASH_RE.sub(" to ", s)
    return _RATIO_RE.sub(r"\1 to \2", s)


# ================================================================================================= 5 Telefon
# Nordamerika: „(555) 123-4567“, „555-123-4567“, „+1 555 123 4567“, „1-800-555-0199“
_PHONE_US_RE = re.compile(r"(?<![\w+\-.])(?:(\+?1)[\s.\-])?(?:\((\d{3})\)\s?|(\d{3})[\s.\-])(\d{3})[\s.\-](\d{4})"
                          r"(?![\w\-]|\.\d)")
# International: „+49 241 123456“, „+44 20 7946 0958“, „+49 (0) 241 12345-0“
_PHONE_INTL_RE = re.compile(r"(?<![\w+])\+(\d{1,3})((?:[\s.\-]+\(?\d+\)?)+)(?![\w]|\.\d)")
# Ortsnetz mit führender Null: „0241 123456“, „0151-23456789“
_PHONE_LOCAL_RE = re.compile(r"(?<![\w.,+\-/])(0\d{2,4})[\s/\-](\d{3,8})(?![\w\-]|[.,]\d)")
# Siebenstellig „555-0123“: nur nach einem Telefon-Wort oder mit führender Null (sonst ist „100-1000“ ein Bereich)
_PHONE_SHORT_RE = re.compile(r"(?<![\w.,+\-/])(\d{3})-(\d{4})(?![\w\-]|[.,]\d)")
_PHONE_WORDS = frozenset("call dial phone telephone tel fax number mobile cell".split())
_DIGIT_GROUP = re.compile(r"\d+")


def _phone_us(m: re.Match) -> str:
    country, area = m.group(1), m.group(2) or m.group(3)
    groups = ["eight hundred" if area == "800" else digits(area), digits(m.group(4)), digits(m.group(5))]
    if country:
        groups.insert(0, ("plus " if country.startswith("+") else "") + "one")
    return ", ".join(groups)


def _phone_intl(m: re.Match) -> str:
    groups = _DIGIT_GROUP.findall(m.group(2))
    total = len(m.group(1)) + sum(len(g) for g in groups)
    if not 7 <= total <= 15:
        return m.group(0)
    return "plus " + ", ".join([digits(m.group(1))] + [digits(g) for g in groups])


def _phone_short(m: re.Match) -> str:
    if m.group(2)[0] != "0" and _prev_token(m.string, m.start()) not in _PHONE_WORDS:
        return m.group(0)
    return digits(m.group(1)) + ", " + digits(m.group(2))


def _phones(s: str) -> str:
    s = _PHONE_US_RE.sub(_phone_us, s)
    s = _PHONE_INTL_RE.sub(_phone_intl, s)
    s = _PHONE_SHORT_RE.sub(_phone_short, s)
    return _PHONE_LOCAL_RE.sub(lambda m: digits(m.group(1)) + ", " + digits(m.group(2)), s)


# ============================================================================================ 6 Adressen und Versionen
_IP_RE = re.compile(r"(?<![\w.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?::(\d{1,5}))?(?:/(\d{1,2}))?"
                    r"(?![\w]|\.\d)")
_LOCALHOST_RE = re.compile(r"\blocalhost:(\d{1,5})\b")
# „v2.1.4“ (auch „version v2.1.4“: dann nur einmal „version“)
_V_VERSION_RE = re.compile(r"(?<![\w.])(?:([Vv]ersion|[Rr]elease)\s+)?v(\d+(?:\.\d+)*)(?![\w]|\.\d)")
_MULTI_DOT_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+){2,})(?![\w]|\.\d)")  # 2.1.4
_ONE_DOT_RE = re.compile(r"(?<![\w.])(\d+)\.(\d+)(?![\w]|\.\d)")
_PREV_TOKEN = re.compile(r"([\w.+#-]+)[\s(]*$")
# Nach diesen Wörtern ist „3.12“ eine Version („three point twelve“), sonst eine Dezimalzahl.
_PRODUCTS = frozenset("""
version versions release releases v ver rev revision build update patch firmware sdk api
python node nodejs node.js java ruby go golang rust php perl swift kotlin typescript javascript dart scala elixir
react vue angular svelte django flask fastapi rails laravel spring next next.js nextjs nuxt vite webpack babel
eslint prettier tailwind bootstrap jquery electron deno bun npm pnpm yarn pip gradle maven cmake gcc clang llvm
ubuntu debian fedora centos rhel alpine macos ios ipados watchos android windows linux kernel xcode
postgres postgresql mysql mariadb redis mongodb sqlite kubernetes docker cuda opencv numpy pandas pytorch torch
tensorflow jax mlx onnx claude sonnet opus haiku gpt gemini llama mistral gemma phi deepseek whisper parakeet
chrome firefox safari edge git bash zsh vim neovim emacs vscode unity unreal blender http tls ssl oauth openssl
openssh ssh html css unicode utf bluetooth usb pcie wifi wi-fi hdmi thunderbolt
""".split())


def _ip_octet(n: int) -> str:
    """IP-Oktett, wie man es vorliest: 192 -> „one ninety-two“, 100 -> „one hundred“, 105 -> „one oh five“."""
    if n < 100 or n % 100 == 0:
        return cardinal(n)
    return _ONES[n // 100] + " " + _minutes(n % 100)


def _ip(m: re.Match) -> str:
    octets = [int(x) for x in m.group(1, 2, 3, 4)]
    if any(o > 255 for o in octets):
        return m.group(0)
    words = " dot ".join(_ip_octet(o) for o in octets)
    if m.group(5):
        words += " port " + _paired(m.group(5))
    if m.group(6):
        words += " slash " + cardinal(int(m.group(6)))
    return words


def _version_part(part: str) -> str:
    """Teil einer Versionsnummer: „12“ -> „twelve“, „04“ -> „oh four“ (Ubuntu 24.04)."""
    if len(part) > 1 and part[0] == "0":
        return " ".join("oh" if c == "0" else _ONES[int(c)] for c in part)
    return cardinal(int(part))


def _version(number: str) -> str:
    return " point ".join(_version_part(p) for p in number.split("."))


def _v_version(m: re.Match) -> str:
    return (m.group(1) or "version") + " " + _version(m.group(2))


def _prev_token(s: str, i: int) -> str:
    """Das Wort direkt vor Position ``i`` (klein geschrieben), leer am Textanfang."""
    m = _PREV_TOKEN.search(s, max(0, i - 40), i)
    return m.group(1).lower().rstrip(".") if m else ""


def _one_dot(m: re.Match) -> str:
    if _prev_token(m.string, m.start()) in _PRODUCTS:
        return _version(m.group(0))
    return m.group(0)


def _addresses_and_versions(s: str) -> str:
    s = _LOCALHOST_RE.sub(lambda m: "localhost port " + _paired(m.group(1)), s)
    s = _IP_RE.sub(_ip, s)
    s = _V_VERSION_RE.sub(_v_version, s)
    s = _MULTI_DOT_RE.sub(lambda m: _version(m.group(1)), s)
    return _ONE_DOT_RE.sub(_one_dot, s)


# ================================================================================================= 7 Dauer
# „1h 30m“, „2h30min“, „5m 30s“: zusammengesetzte Dauern, bevor „m“ allein als Meter gelesen wird.
_DURATION_HMS_RE = re.compile(r"(?<![\w.])(\d+)\s?h\s?(\d+)\s?m(?:in)?(?:\s?(\d+)\s?s)?(?![\w])")
_DURATION_MS_RE = re.compile(r"(?<![\w.])(\d+)\s?m(?:in)?\s?(\d+)\s?s(?![\w])")


def _count(raw: str, one: str, many: str) -> str:
    return _integer(raw) + " " + (one if raw == "1" else many)


def _durations(s: str) -> str:
    s = _DURATION_HMS_RE.sub(lambda m: " ".join(
        [_count(m.group(1), "hour", "hours"), _count(m.group(2), "minute", "minutes")]
        + ([_count(m.group(3), "second", "seconds")] if m.group(3) else [])), s)
    return _DURATION_MS_RE.sub(
        lambda m: _count(m.group(1), "minute", "minutes") + " " + _count(m.group(2), "second", "seconds"), s)


# ================================================================================================= 8 Bereiche
# „3-5“, „3–5“, „2020–2024“, „10-20%“. „10 - 3 = 7“ (Bindestrich mit Leerzeichen, danach ein „=“) ist eine Rechnung.
_RANGE_RE = re.compile(r"(?<![\w.,\-–—/])(" + _NUM + r")(%?)(\s?)([-–—])(\s?)(" + _NUM + r")(?![-–—]?\d|\.\d)")


def _ranges(s: str) -> str:
    s = _RANGE_RE.sub(_range, s)
    return _UNIT_RANGE_RE.sub(r"\1 to ", s)  # „20 °C – 25 °C“ (Muster steht bei den Einheiten)


def _is_year_number(raw: str) -> bool:
    return len(raw) == 4 and raw.isdecimal() and 1100 <= int(raw) <= 2099


# Danach folgt ein Gleichheitszeichen, auch schon als Wort: ``speakable`` macht aus „10 - 3 = 7“ ein „10 - 3 equals 7“
# (das Wort zählt nur direkt dahinter und vor einer Zahl, sonst ist es Prosa: „5 - 10 equals the default“).
_EQUALS_NEXT = re.compile(r"\s*equals\s+[-−]?\d")


def _range(m: re.Match) -> str:
    a, percent, space_before, dash, space_after, b = m.groups()
    if m.start() and m.string[m.start() - 1] == "^":
        return f"{a}{percent} minus {b}"  # „x^2 - 1“, „2^10-1“: die erste Zahl ist ein Exponent, das ist Rechnen
    if dash == "-" and (space_before or space_after):
        if not (space_before and space_after):
            return m.group(0)  # „3 -5“: unklar, das Vorzeichen übernimmt später
        if "=" in m.string[m.end():] or _EQUALS_NEXT.match(m.string, m.end()):
            return f"{a}{percent} minus {b}"
    if a == b == "50":
        return "fifty-fifty"
    if _is_year_number(a):
        if _is_year_number(b):
            return year(int(a)) + " to " + year(int(b))
        if len(b) == 2 and b.isdecimal() and int(b) > int(a) % 100:
            return year(int(a)) + " to " + cardinal(int(b))  # „2020-24“
    return f"{a} to {b}"


# ================================================================================================= 9 Vorzeichen
_SIGN_WORDS = {"": "", "-": "minus ", "−": "minus ", "+": "plus ", "±": "plus or minus ", "+/-": "plus or minus ",
               "+-": "plus or minus ", "~": "about ", "≈": "approximately ", "<": "less than ", ">": "more than ",
               "≤": "at most ", "<=": "at most ", "≥": "at least ", ">=": "at least "}
# Mit Operand davor ist es ein Vergleich: „if x > 3“ -> „if x is greater than three“.
_COMPARISONS = {"<": "is less than ", ">": "is greater than ", "≤": "is less than or equal to ",
                "<=": "is less than or equal to ", "≥": "is greater than or equal to ",
                ">=": "is greater than or equal to "}
# Vorzeichen vor einer Zahl (auch vor einem Betrag: „~$5“). Nach „-“ und „+“ kein Leerzeichen, sonst wäre
# ein Listenpunkt „- 5 files“ ein „minus“; „+/- 5“ ist dagegen eindeutig. Kein Vorzeichen: das zweite „+“ in „C++17“
# und das Minus im Exponenten „10^(-3)“ (das liest der Potenz-Durchgang).
_SIGN_RE = re.compile(r"(?<![\w.)\]%°\-=<>^+])(?<!\^\()(?:([-−+])|(\+/-|\+-|<=|>=|[±~≈<>≤≥])\s?)"
                      r"(?=[$€£¥]?\.?\d)")
# Minus nach einer Variablen: „n-1“, „x - 1“, „2n-1“ (aber „GPT-4“, „10k-20k“, „10x-20x“ nicht; „a - 5“ mit
# Leerzeichen ist eher der Artikel als eine Variable)
_VARIABLE_MINUS_RE = re.compile(r"(?<![\w.'’])(\d*[nx]|[a-z])([²³]?)(-| - )(?=\d)(?!\d+(?:\.\d+)?[xX×](?!\w))")
_UTC_MINUS_RE = re.compile(r"(?<=UTC|GMT)[-−](?=\d)")  # Zeitzone „UTC-5“ (sonst würde aus „-“ eine Pause)
_ROOT_RE = re.compile(r"(\b[Tt]he\s+)?√(?:\s?(?=\d)|(?=[A-Za-z(]))")  # „√2“ -> „the square root of two“
# Rechenzeichen ohne Leerzeichen nur direkt an einer Zahl („1+1“, „x=5“); mit Leerzeichen („a + b“) ganz am Ende,
# wenn alle Zahlen schon Wörter sind.
_OPERATOR_RE = re.compile(r"(?<=[\w)])(=|\+|−|÷)(?=[\w(])")
_SPACED_OPERATOR_RE = re.compile(r"(?<=[\w)]) (=|\+|−|÷|×) (?=[\w(])")
_OPERAND_BEFORE = re.compile(r"(?:\d|(?<![A-Za-z])[A-Za-z]|[)\]])\s*$")
_OPERATOR_WORDS = {"=": "equals", "+": "plus", "−": "minus", "÷": "divided by", "×": "times"}


def _sign(m: re.Match) -> str:
    symbol = m.group(1) or m.group(2)
    if symbol in _COMPARISONS and _OPERAND_BEFORE.search(m.string, max(0, m.start() - 12), m.start()):
        return _COMPARISONS[symbol]  # „x > 3“, „5 < 7“, „f(x) >= 0“
    return _SIGN_WORDS[symbol]  # „need ≥ 80%“ -> „need at least eighty percent“


def _variable_minus(m: re.Match) -> str:
    if m.group(1) == "a" and not m.group(2) and m.group(3) == " - ":
        return m.group(0)  # „a - 5“: eher der Artikel
    return m.group(1) + m.group(2) + " minus "  # „x² - 1“ -> „x² minus 1“ (das Quadrat liest der Potenz-Durchgang)


def _operator(m: re.Match) -> str:
    s, i, j = m.string, m.start(), m.end()
    if not (s[i - 1].isdigit() or s[j].isdigit()):
        return m.group(0)  # „a=b“, „Ctrl+C“ ohne Zahl: nicht anfassen
    return " " + _OPERATOR_WORDS[m.group(1)] + " "


# Plus hinter einer Menge: „10+ years“ -> „10 plus years“, „1,000+ users“, „5k+“
_TRAILING_PLUS_RE = re.compile(r"(?<=[\dkKMB%])\+(?![\w+])")


def _signs(s: str) -> str:
    s = _SIGN_RE.sub(_sign, s)
    s = _VARIABLE_MINUS_RE.sub(_variable_minus, s)
    s = _UTC_MINUS_RE.sub(" minus ", s)
    s = _ROOT_RE.sub(lambda m: (m.group(1) or "the ") + "square root of ", s)
    s = _TRAILING_PLUS_RE.sub(" plus", s)
    return _OPERATOR_RE.sub(_operator, s)


# ================================================================================================= 10 Beträge
_CURRENCIES = {
    "USD": ("dollar", "dollars", "cent", "cents"),
    "EUR": ("euro", "euros", "cent", "cents"),
    "GBP": ("pound", "pounds", "penny", "pence"),
    "JPY": ("yen", "yen", None, None),
    "INR": ("rupee", "rupees", "paisa", "paise"),
    "CHF": ("Swiss franc", "Swiss francs", "centime", "centimes"),
    "AUD": ("Australian dollar", "Australian dollars", "cent", "cents"),
    "CAD": ("Canadian dollar", "Canadian dollars", "cent", "cents"),
}
_CURRENCY_SIGNS = {"$": "USD", "US$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY", "₹": "INR", "A$": "AUD",
                   "C$": "CAD"}
_MAGNITUDES = {"k": "thousand", "K": "thousand", "M": "million", "MM": "million", "m": "million", "mn": "million",
               "B": "billion", "bn": "billion",
               "T": "trillion", "thousand": "thousand", "million": "million", "billion": "billion",
               "trillion": "trillion"}
_MAG = r"(\s?(?:thousand|million|billion|trillion|bn)\b|(?:k|K|MM|M|mn|m|B|bn|T)(?![A-Za-z]))?"
_CUR_PREFIX = r"(US\$|A\$|C\$|[$€£¥₹]|(?:USD|EUR|GBP|CHF|JPY|INR)\s?)"
# „$20“, „€3,000“, „$1,250.50“, „$2.5M“, „$5 to $10“ (Bereiche hat der Bereichs-Durchgang schon zu „to“ gemacht)
_MONEY_PREFIX_RE = re.compile(
    r"(?<![\w$€£¥₹])([-−+]?)" + _CUR_PREFIX + r"\s?(" + _NUM + r")" + _MAG
    + r"(?:(\s?[-–—]\s?|\s+to\s+)(?:US\$|A\$|C\$|[$€£¥₹])?(" + _NUM + r")" + _MAG + r")?(?![\w])")
# „0.99 €“, „5 EUR“, „50¢“
_MONEY_SUFFIX_RE = re.compile(
    r"(?<![\w.,])([-−+]?)(" + _NUM + r")" + _MAG + r"\s?([€£¥₹¢]|\$(?!\d)|(?:EUR|USD|GBP|CHF|JPY|INR)(?![A-Za-z]))")


def _magnitude(raw: str | None) -> str:
    return _MAGNITUDES[raw.strip()] if raw else ""


def _money_words(amount: str, mag: str | None, code: str) -> str:
    """Betrag mit Währung: „one thousand two hundred fifty dollars and fifty cents“, „ninety-nine cents“."""
    one, many, sub_one, sub_many = _CURRENCIES[code]
    if mag:
        return f"{_amount(amount)} {_magnitude(mag)} {many}"
    whole, _, frac = amount.partition(".")
    if frac and len(frac) == 2 and sub_one:
        units, cents = int(whole.replace(",", "") or 0), int(frac)
        cents_words = f"{cardinal(cents)} {sub_one if cents == 1 else sub_many}"
        if units == 0:
            return cents_words if cents else f"zero {many}"
        main = f"{_integer(whole)} {one if units == 1 else many}"
        return main if cents == 0 else f"{main} and {cents_words}"
    if frac:
        return f"{_amount(amount)} {many}"
    return f"{_integer(whole)} {one if whole == '1' else many}"


def _currency_code(raw: str) -> str:
    raw = raw.strip()
    return _CURRENCY_SIGNS.get(raw, raw.upper())


def _money_prefix(m: re.Match) -> str:
    sign, currency, a, mag_a, _, b, mag_b = m.groups()
    code, lead = _currency_code(currency), _SIGN_WORDS[sign]
    if b is None:
        return lead + _money_words(a, mag_a, code)
    if mag_a or mag_b or ("." not in a and "." not in b):
        # „five to ten dollars“, „two to three million dollars“
        left = _amount(a) + (" " + _magnitude(mag_a) if mag_a else "")
        right = _amount(b) + (" " + _magnitude(mag_b) if mag_b else "")
        return f"{lead}{left} to {right} {_CURRENCIES[code][1]}"
    return f"{lead}{_money_words(a, None, code)} to {_money_words(b, None, code)}"


def _money_suffix(m: re.Match) -> str:
    sign, a, mag, currency = m.groups()
    if currency == "¢":
        return _SIGN_WORDS[sign] + _amount(a) + (" cent" if a == "1" else " cents")
    return _SIGN_WORDS[sign] + _money_words(a, mag, _currency_code(currency))


def _money(s: str) -> str:
    s = _MONEY_PREFIX_RE.sub(_money_prefix, s)
    return _MONEY_SUFFIX_RE.sub(_money_suffix, s)


# ================================================================================================= 11 Prozent
_PERCENT_RE = re.compile(r"(?<![\w.,])(" + _NUM + r")\s?(%|‰|‱)")
_PERCENT_WORDS = {"%": "percent", "‰": "per mille", "‱": "basis points"}


def _percent(s: str) -> str:
    return _PERCENT_RE.sub(lambda m: _amount(m.group(1)) + " " + _PERCENT_WORDS[m.group(2)], s)


# ================================================================================================= 12 Jahrzehnte
_TENS_OF_RE = re.compile(r"(?<![\w.,])(10|100|1,?000)s(?=\s+of\b)")  # „100s of files“ -> „hundreds of files“
_TENS_OF = {"10": "tens", "100": "hundreds", "1000": "thousands"}
_DECADE_RE = re.compile(r"(?<![\w'’.,])(1[1-9]\d0|20\d0)s\b")  # 1990s, 2010s
_SHORT_DECADE_RE = re.compile(r"(?<!\w)['’](\d)0s\b")  # '90s
_CONTEXT_DECADE_RE = re.compile(r"\b(the|early|late|mid|their|his|her|my|your|our)([\s-])([1-9])0s\b",
                                re.IGNORECASE)  # „the 80s“, „mid-90s“, „in my 30s“
_SHORT_YEAR_RE = re.compile(r"(?<!\w)['’](\d{2})(?![\w'’])")  # „'26“ -> „twenty-six“


def _decades(s: str) -> str:
    s = _TENS_OF_RE.sub(lambda m: _TENS_OF[m.group(1).replace(",", "")], s)
    s = _DECADE_RE.sub(lambda m: _plural_number(year(int(m.group(1)))), s)
    s = _SHORT_DECADE_RE.sub(lambda m: "two thousands" if m.group(1) == "0" else
                             _plural_number(_TENS[int(m.group(1))] or "ten"), s)
    s = _CONTEXT_DECADE_RE.sub(lambda m: m.group(1) + m.group(2) + _plural_number(_TENS[int(m.group(3))] or "ten"), s)
    return _SHORT_YEAR_RE.sub(lambda m: _minutes(int(m.group(1))), s)


# ================================================================================================= 13 Ordnungszahlen
_ORDINAL_RE = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{3})+|\d+)(?:st|nd|rd|th|ST|ND|RD|TH)(?![A-Za-z0-9])")


def _ordinals(s: str) -> str:
    return _ORDINAL_RE.sub(lambda m: ordinal(int(m.group(1).replace(",", ""))), s)


# ================================================================================================= 14 Brüche
_UNICODE_FRACTIONS = {"½": (1, 2), "⅓": (1, 3), "⅔": (2, 3), "¼": (1, 4), "¾": (3, 4), "⅕": (1, 5), "⅖": (2, 5),
                      "⅗": (3, 5), "⅘": (4, 5), "⅙": (1, 6), "⅚": (5, 6), "⅐": (1, 7), "⅛": (1, 8), "⅜": (3, 8),
                      "⅝": (5, 8), "⅞": (7, 8), "⅑": (1, 9), "⅒": (1, 10)}
_UNICODE_FRACTION_RE = re.compile(r"(?<![\w.])(?:(\d+)\s?)?([½⅓⅔¼¾⅕⅖⅗⅘⅙⅚⅐⅛⅜⅝⅞⅑⅒])")
_MIXED_FRACTION_RE = re.compile(r"(?<![\w/.,])(\d+) (\d{1,2})/(\d{1,2})(?![\w/]|\.\d)")  # „1 1/2“
_FRACTION_RE = re.compile(r"(?<![\w/.,])(\d+(?:\.\d+)?)/(\d+)(?![\w/]|\.\d)")
_VARIABLE_OVER_RE = re.compile(r"(?<![\w/.])([A-Za-z])/(\d+)(?![\w/]|\.\d)")  # „n/2“ -> „n over 2“
_FIXED_FRACTIONS = {"24/7": "twenty-four seven", "50/50": "fifty-fifty", "20/20": "twenty-twenty",
                    "9/11": "nine eleven"}
_OF_FOLLOWS = re.compile(r"\s+of\b")
# Nach diesen Wörtern ist „3/15“ ein Datum („due March fifteenth“), sonst ein Bruch.
_DATE_BEFORE = frozenset("on due by until till since from before after starting ending through".split())


def _fraction_words(num: int, den: int, mixed: bool = False) -> str:
    """3/4 -> „three quarters“, 1/2 -> „one half“ (nach einer ganzen Zahl: „and a half“), 5/8 -> „five eighths“."""
    if den == 2:
        one, many = "half", "halves"
    elif den == 4:
        one, many = "quarter", "quarters"
    else:
        one = ordinal(den)
        many = one + "s"
    if mixed and num == 1:
        return "a " + one
    return cardinal(num) + " " + (one if num == 1 else many)


def _fraction(m: re.Match) -> str:
    raw = m.group(0)
    if raw in _FIXED_FRACTIONS:
        return _FIXED_FRACTIONS[raw]
    prev = _prev_token(m.string, m.start())
    if prev in _PRODUCTS:
        return _amount(m.group(1)) + " or " + _amount(m.group(2))  # „Windows 10/11“, „Python 2/3“
    if "." in m.group(1):
        return _amount(m.group(1)) + " out of " + _amount(m.group(2))  # „4.5/5“
    num, den = int(m.group(1)), int(m.group(2))
    if den == 0 or len(m.group(1)) > 6 or len(m.group(2)) > 6:
        return _amount(m.group(1)) + " over " + _amount(m.group(2))
    if prev in _DATE_BEFORE and 1 <= num <= 12 and 1 <= den <= 31:
        return _date(num, den, None)
    if num < den and (den in (2, 3, 4, 8, 16) or num == 1 and den <= 10
                      or den <= 100 and _OF_FOLLOWS.match(m.string, m.end())):
        return _fraction_words(num, den)  # Rezept und Rechnung: „three quarters“, „two thirds of“
    if num <= den:
        return _amount(m.group(1)) + " out of " + _amount(m.group(2))  # Wertung, Fortschritt: „8/10“, „3/5 done“
    if den in (2, 4) and num % 2:
        return _fraction_words(num, den)  # „three halves“ (aber „10/2“ ist eine Rechnung: „ten over two“)
    return _amount(m.group(1)) + " over " + _amount(m.group(2))


def _mixed_fraction(m: re.Match) -> str:
    num, den = int(m.group(2)), int(m.group(3))
    if not 0 < num < den <= 16:
        return m.group(0)
    return _integer(m.group(1)) + " and " + _fraction_words(num, den, mixed=True)


def _unicode_fraction(m: re.Match) -> str:
    num, den = _UNICODE_FRACTIONS[m.group(2)]
    if m.group(1):
        return _integer(m.group(1)) + " and " + _fraction_words(num, den, mixed=True)  # „1½“ -> „one and a half“
    return _fraction_words(num, den)


def _fractions(s: str) -> str:
    s = _UNICODE_FRACTION_RE.sub(_unicode_fraction, s)
    s = _MIXED_FRACTION_RE.sub(_mixed_fraction, s)
    s = _FRACTION_RE.sub(_fraction, s)
    return _VARIABLE_OVER_RE.sub(r"\1 over \2", s)


# ================================================================================================= 15 Mal
# „1920x1080“, „2x2“ -> „by“ (aber „3×10^8“ ist eine Zehnerpotenz)
_DIMENSION_RE = re.compile(r"(?<![\w.])(\d+)[x×](\d+)(?![\w.^]|\.\d)")
_MULTIPLY_RE = re.compile(r"(?<=[\w)]) ?× ?(?=[\w(])|(?<=\d) [xX] (?=\d)")  # „3 × 4“, „3 x 4“ -> „times“
_MULTIPLIER_RE = re.compile(r"(?<![\w.])(" + _NUM + r")([xX×])(?![\w])")  # „2x faster“ -> „two times faster“
_MULTIPLIER_RANGE_RE = re.compile(r"(?<![\w.])(" + _NUM + r")[xX×][-–—](" + _NUM + r")[xX×](?![\w])")  # „10x-20x“
# Neben einem Rechenzeichen ist das kleine x eine Unbekannte: „2x + 1“, „y = 2x“, „3x^2“ -> „two x“
# (kein „/“: „2x/day“ ist „two times per day“)
_ALGEBRA_BEFORE = re.compile(r"(?:[=+−^]|\b(?:equals|plus|minus))\s?$")
_ALGEBRA_AFTER = re.compile(r"\s?(?:[=+−^²³]|(?:equals|plus|minus)\b)")


def _multiplier(m: re.Match) -> str:
    s, i, j = m.string, m.start(), m.end()
    if m.group(2) == "x" and (_ALGEBRA_AFTER.match(s, j) or _ALGEBRA_BEFORE.search(s, max(0, i - 8), i)):
        return _amount(m.group(1)) + " x"
    return _amount(m.group(1)) + " times"


def _multiplication(s: str) -> str:
    s = _DIMENSION_RE.sub(lambda m: _paired(m.group(1)) + " by " + _paired(m.group(2)), s)
    s = _MULTIPLY_RE.sub(" times ", s)
    s = _MULTIPLIER_RANGE_RE.sub(lambda m: _amount(m.group(1)) + " to " + _amount(m.group(2)) + " times", s)
    return _MULTIPLIER_RE.sub(_multiplier, s)


# ================================================================================================= 16 Einheiten
def _metric(prefixes: str, base: str, one: str, many: str | None = None) -> dict[str, tuple[str, str]]:
    """Einheit mit SI-Vorsilben: _metric("kM", "Hz", "hertz") -> kHz, MHz."""
    words = {"n": "nano", "µ": "micro", "μ": "micro", "m": "milli", "c": "centi", "k": "kilo", "M": "mega",
             "G": "giga", "T": "tera", "P": "peta"}
    many = many or one + "s"
    return {p + base: (words[p] + one, words[p] + many) for p in prefixes}


# Einheit -> (Einzahl, Mehrzahl). Nur nach einer Zahl; Groß- und Kleinschreibung zählt („MB“ ist nicht „mb“).
_UNITS: dict[str, tuple[str, str]] = {
    "s": ("second", "seconds"), "sec": ("second", "seconds"), "secs": ("second", "seconds"),
    "min": ("minute", "minutes"), "mins": ("minute", "minutes"), "h": ("hour", "hours"), "hr": ("hour", "hours"),
    "hrs": ("hour", "hours"),
    "m": ("meter", "meters"), "ft": ("foot", "feet"), "mi": ("mile", "miles"), "yd": ("yard", "yards"),
    "g": ("gram", "grams"), "lb": ("pound", "pounds"), "lbs": ("pound", "pounds"), "oz": ("ounce", "ounces"),
    "gal": ("gallon", "gallons"),
    "m²": ("square meter", "square meters"), "km²": ("square kilometer", "square kilometers"),
    "cm²": ("square centimeter", "square centimeters"), "ft²": ("square foot", "square feet"),
    "sq ft": ("square foot", "square feet"), "m³": ("cubic meter", "cubic meters"),
    "cm³": ("cubic centimeter", "cubic centimeters"),
    "km/h": ("kilometer per hour", "kilometers per hour"), "kph": ("kilometer per hour", "kilometers per hour"),
    "mph": ("mile per hour", "miles per hour"), "m/s": ("meter per second", "meters per second"),
    "°C": ("degree Celsius", "degrees Celsius"), "° C": ("degree Celsius", "degrees Celsius"),
    "℃": ("degree Celsius", "degrees Celsius"), "°F": ("degree Fahrenheit", "degrees Fahrenheit"),
    "° F": ("degree Fahrenheit", "degrees Fahrenheit"), "℉": ("degree Fahrenheit", "degrees Fahrenheit"),
    "°": ("degree", "degrees"),
    "KB": ("kilobyte", "kilobytes"), "KiB": ("kibibyte", "kibibytes"), "MiB": ("mebibyte", "mebibytes"),
    "GiB": ("gibibyte", "gibibytes"), "TiB": ("tebibyte", "tebibytes"),
    "kbit": ("kilobit", "kilobits"), "Mbit": ("megabit", "megabits"), "Gbit": ("gigabit", "gigabits"),
    "kbps": ("kilobit per second", "kilobits per second"), "Mbps": ("megabit per second", "megabits per second"),
    "Gbps": ("gigabit per second", "gigabits per second"),
    "W": ("watt", "watts"), "Wh": ("watt-hour", "watt-hours"), "kWh": ("kilowatt-hour", "kilowatt-hours"),
    "MWh": ("megawatt-hour", "megawatt-hours"), "V": ("volt", "volts"), "mAh": ("milliamp-hour", "milliamp-hours"),
    "mA": ("milliamp", "milliamps"), "Hz": ("hertz", "hertz"), "Ω": ("ohm", "ohms"), "kΩ": ("kilohm", "kilohms"),
    "dB": ("decibel", "decibels"), "px": ("pixel", "pixels"), "pt": ("point", "points"),
    "fps": ("frame per second", "frames per second"), "bpm": ("beat per minute", "beats per minute"),
    "rpm": ("RPM", "RPM"), "dpi": ("DPI", "DPI"), "ppm": ("part per million", "parts per million"),
    "kcal": ("kilocalorie", "kilocalories"), "ml": ("milliliter", "milliliters"), "mL": ("milliliter", "milliliters"),
}
_UNITS.update(_metric("nµμm", "s", "second"))
_UNITS.update(_metric("nµμmck", "m", "meter"))
_UNITS.update(_metric("mk", "g", "gram"))
_UNITS.update(_metric("kMGTP", "B", "byte"))
_UNITS.update(_metric("kMGT", "Hz", "hertz", "hertz"))
_UNITS.update(_metric("mkMG", "W", "watt"))
_UNITS.update(_metric("mk", "V", "volt"))
_UNITS.update({"kB": ("kilobyte", "kilobytes"), "Kb": ("kilobit", "kilobits"), "kb": ("kilobit", "kilobits"),
               "Mb": ("megabit", "megabits"), "Gb": ("gigabit", "gigabits")})
# Nenner hinter einem Schrägstrich: „MB/s“ -> „megabytes per second“, „kg/m³“ -> „kilograms per cubic meter“
_PER = {"s": "second", "sec": "second", "ms": "millisecond", "min": "minute", "h": "hour", "hr": "hour",
        "d": "day", "day": "day", "wk": "week", "week": "week", "mo": "month", "month": "month", "yr": "year",
        "year": "year", "m": "meter", "km": "kilometer", "mi": "mile", "kg": "kilogram", "g": "gram",
        "l": "liter", "L": "liter", "gal": "gallon", "m²": "square meter", "m³": "cubic meter"}


def _alternation(keys) -> str:
    return "|".join(re.escape(k) for k in sorted(keys, key=len, reverse=True))


# Nach dem Nenner darf eine Hochzahl stehen: „m/s²“ -> „meters per second²“ (das Quadrat liest der Potenz-Durchgang)
_UNIT_RE = re.compile(r"(?<![\w.,])(" + _NUM + r")(\s?)(" + _alternation(_UNITS) + r")(?:/(" + _alternation(_PER)
                      + r")(?![^\W²³]|/)|(?![\w/]))")
_EXPONENT_BEFORE = re.compile(r"\^[-−]?$")
_BARE_UNIT_RE = re.compile(r"(?<![\w/°])(km/h|m/s|°C|°F|℃|℉)(?![\w/])")  # Einheit ohne Zahl
# Wort pro Zeit oder Menge: „tokens/s“, „five dollars/month“, „requests/min“
_WORD_PER_RE = re.compile(r"(?<=[A-Za-z])/(s|sec|min|h|hr|day|wk|week|mo|month|yr|year|user|seat|person|GB|TB)\b")
_WORD_PER = {**_PER, "user": "user", "seat": "seat", "person": "person", "GB": "gigabyte", "TB": "terabyte"}


# Bereich zwischen Werten mit Einheit: „20 °C – 25 °C“, „5km-10km“ (vor dem Ausschreiben der Einheiten)
_UNIT_RANGE_RE = re.compile(r"(?<=\d)(\s?(?:%|" + _alternation(_UNITS) + r"))(?:\s?[–—]\s?|-)(?=[-−+]?\d)")


def _unit(m: re.Match) -> str:
    amount, _, unit, per = m.groups()
    one, many = _UNITS[unit]
    if _EXPONENT_BEFORE.search(m.string, max(0, m.start() - 2), m.start()):
        words = amount + " " + many  # „3 × 10^8 m/s“: die Zahl ist ein Exponent, den liest der Potenz-Durchgang
    else:
        words = _amount(amount) + " " + (one if amount == "1" else many)
    return words + " per " + _PER[per] if per else words


def _units(s: str) -> str:
    s = _UNIT_RE.sub(_unit, s)
    s = _BARE_UNIT_RE.sub(lambda m: _UNITS[m.group(1)][1], s)
    return _WORD_PER_RE.sub(lambda m: " per " + _WORD_PER[m.group(1)], s)


# ================================================================================================= 17 Potenzen
_SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")
_POWER_RE = re.compile(r"(?<=[\w)])(?:\^\(([-−]?\d+)\)|\^([-−]?\d+)|(⁻?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)|\^([A-Za-z])(?!\w))")


def _power(m: re.Match) -> str:
    if m.group(4):
        return " to the power of " + m.group(4)  # „2^n“, „e^x“
    raw = m.group(1) or m.group(2) or m.group(3).translate(_SUPERSCRIPTS)
    exponent = int(raw.replace("−", "-"))
    if exponent == 2:
        return " squared"
    if exponent == 3:
        return " cubed"
    return " to the power of " + cardinal(exponent)


# ================================================================================================= 18 Größenordnungen
_MAGNITUDE_RE = re.compile(r"(?<![\w.,])(" + _NUM + r")(?:(k|MM|M|B|bn|T)(?![A-Za-z0-9])| (bn)\b)")
# Bereich „50k-60k“ -> „fifty to sixty thousand“, „500k–2M“ -> „five hundred thousand to two million“
_MAGNITUDE_RANGE_RE = re.compile(r"(?<![\w.,])(" + _NUM + r")(k|MM|M|B|bn|T)\s?[-–—]\s?(" + _NUM
                                 + r")(k|MM|M|B|bn|T)(?![A-Za-z0-9])")


def _magnitude_range(m: re.Match) -> str:
    a, mag_a, b, mag_b = m.groups()
    left = _amount(a) if _MAGNITUDES[mag_a] == _MAGNITUDES[mag_b] else _amount(a) + " " + _MAGNITUDES[mag_a]
    return left + " to " + _amount(b) + " " + _MAGNITUDES[mag_b]


def _magnitudes(s: str) -> str:
    s = _MAGNITUDE_RANGE_RE.sub(_magnitude_range, s)
    return _MAGNITUDE_RE.sub(lambda m: _amount(m.group(1)) + " " + _MAGNITUDES[m.group(2) or m.group(3)], s)


# ================================================================================================= 19 Übrige Zahlen
_POINT_ONLY_RE = re.compile(r"(?<![\w.])\.(\d+)\b")  # „.5“ -> „point five“
_LETTER_DASH_RE = re.compile(r"(?<=[A-Za-z])-(?=\d)")  # „GPT-4“, „COVID-19“: Bindestrich wird Pause
_NUMBER_RE = re.compile(r"(\d{1,3}(?:,\d{3})+(?!\d)|\d+)(?:\.(\d+))?")
_TOKEN = re.compile(r"[A-Za-z0-9]+")
_NEXT_WORD = re.compile(r"\s+([A-Za-z]+)")
_ERA = re.compile(r"\s?(?:AD|BC|BCE|CE|A\.D\.|B\.C\.)(?![A-Za-z])")
# Vor diesen Wörtern ist eine Zahl von 1100 bis 2099 ein Jahr: „in 2026“, „since 1999“, „Q3 2026“.
_YEAR_BEFORE = frozenset("""in since from until till through thru by before after during circa ca year
early late mid summer winter spring fall autumn copyright fiscal fy q1 q2 q3 q4 h1 h2 between""".split())
# „the summer of 1969“, „the end of 2026“, „as of 2025“
_OF_YEAR = frozenset("summer winter spring fall autumn class end start beginning middle half year as".split()) \
    | {name.lower() for name in MONTHS}
_YEAR_CHAIN = frozenset("to and or through thru until till".split())  # „from 2020 to 2024“
_LIST_GOES_ON = re.compile(r"\s*(?:[,;.!?)]|(?:and|or)\b|$)")  # nach der Zahl geht die Aufzählung weiter oder endet
# Endet das Wort danach auf „s“, ist die Zahl meist eine Menge: „in 2048 dimensions“, „the 2000 users“.
_NOT_PLURAL = frozenset("is was has as this his its us yes does always perhaps plus thus less unless".split())


# HTTP-Statuscodes liest man paarweise: „a 404 error“ -> „a four oh four error“, „returned 500“.
_STATUS_BEFORE = frozenset("error status http https code returns returned return got gets throws threw".split())
_STATUS_AFTER = frozenset("error errors page response responses status code not ok unauthorized forbidden bad "
                          "internal created moved found gateway".split())


# Postleitzahlen und Vorwahlen liest man Ziffer für Ziffer: „ZIP code 90210“, „area code 415“
# (das Verb „zip 10 files“ bleibt eine Menge, darum ohne „code“ nur das großgeschriebene „ZIP“).
_DIGITWISE_BEFORE = re.compile(r"(?:\bZIP|(?i:\bzip ?code|\bpostcode|\bpostal code|\barea code))[:#]?\s+$")


def _status_follows(s: str, j: int) -> bool:
    nxt = _NEXT_WORD.match(s, j)
    return bool(nxt) and nxt.group(1).lower() in _STATUS_AFTER


def _counted(s: str, j: int) -> bool:
    nxt = _NEXT_WORD.match(s, j)
    return bool(nxt) and nxt.group(1).endswith("s") and nxt.group(1).lower() not in _NOT_PLURAL


def _year_context(s: str, i: int, j: int, depth: int = 0) -> bool:
    """Ist die Zahl ``s[i:j]`` hier eine Jahreszahl („in 2026“, „2026“ allein, „1999 AD“, „(2023)“)?"""
    raw = s[i:j]
    if len(raw) == 4 and raw.isdecimal() and _ERA.match(s, j):
        return True  # „1066 AD“
    if not _is_year_number(raw):
        return False
    before = s[max(0, i - 40):i]
    if not before.strip(" \t\"'“‘([") and not s[j:].strip(" \t.!?,;:\"'”’)]"):
        return True  # die Zahl steht allein
    if before.endswith("(") and s.startswith(")", j) and int(raw) >= 1900:
        return True  # Quellenangabe „(2023)“
    if not before.strip(" \t\"'“‘([") and int(raw) >= 1900 and not _counted(s, j):
        return True  # am Satzanfang: „1999 was wild.“ (aber „2000 users signed up.“)
    words = _TOKEN.findall(before)
    prev = words[-1].lower() if words else ""
    if prev in _YEAR_BEFORE or (prev in ("the", "a") and int(raw) >= 1900):
        return not _counted(s, j)
    if prev == "of" and len(words) > 1 and words[-2].lower() in _OF_YEAR:
        return True
    if prev in _YEAR_CHAIN and len(words) > 1 and depth < 3 and _is_year_number(words[-2]):
        k = max(0, i - 40) + before.rfind(words[-2])
        return _year_context(s, k, k + 4, depth + 1)  # „between 2020 and 2024“: wie die Zahl davor
    if depth < 3 and _is_year_number(prev) and before.rstrip().endswith(",") and _LIST_GOES_ON.match(s, j):
        k = max(0, i - 40) + before.rfind(prev)
        # Aufzählung „in 2023, 2024 and 2025“: wie die Zahl davor (aber „In 2023, 1500 people came.“)
        return _year_context(s, k, k + 4, depth + 1)
    return False


def _number(m: re.Match) -> str:
    s, i, j = m.string, m.start(), m.end()
    raw = m.group(1)
    if m.group(2) is not None:
        words = _amount(m.group(0))
    elif _DIGITWISE_BEFORE.search(s, max(0, i - 16), i):
        words = digits(raw)
    elif _year_context(s, i, j):
        words = year(int(raw))
    elif (prev := _prev_token(s, i)) in ("port", "ports"):
        words = _paired(raw)  # „port 8080“ -> „port eighty eighty“
    elif prev == "chmod":
        words = digits(raw)  # „chmod 755“ -> „seven five five“
    elif len(raw) == 3 and "100" <= raw <= "599" and (prev in _STATUS_BEFORE or _status_follows(s, j)):
        words = _ip_octet(int(raw))  # „HTTP 404“ -> „four oh four“
    else:
        words = _integer(raw)
    if i > 0 and (s[i - 1].isalpha() or s[i - 1] == "+"):
        words = " " + words  # „M1“ -> „M one“, „C++17“ -> „C++ seventeen“
    if j < len(s) and s[j].isalpha():
        words += " "  # „4K“ -> „four K“
    return words


def _numbers(s: str) -> str:
    s = _POINT_ONLY_RE.sub(lambda m: "point " + digits(m.group(1)), s)
    s = _LETTER_DASH_RE.sub(" ", s)
    return _NUMBER_RE.sub(_number, s)


# ================================================================================================= Ablauf
_PASSES = (
    _abbreviations,
    _identifiers,
    _dates,
    _times,
    _phones,
    _addresses_and_versions,
    _durations,
    _ranges,
    _signs,
    _money,
    _percent,
    _decades,
    _ordinals,
    _fractions,
    _multiplication,
    _units,
    lambda s: _POWER_RE.sub(_power, s),
    _magnitudes,
    _numbers,
    lambda s: _SPACED_OPERATOR_RE.sub(lambda m: " " + _OPERATOR_WORDS[m.group(1)] + " ", s),  # „a + b“
)
# Ohne eines dieser Zeichen gibt es nichts zu tun (Abkürzungen haben einen Punkt oder sind „vs“, „etc“, „w/“).
_TRIGGER = re.compile(r"[\d.#~±×÷=^°%$€£¥₹¢©/<>+−≈≤≥℃℉½¼¾²³¹⁰-⁻⅐-⅞√]"
                      r"|\b(?:vs|etc|approx)\b", re.IGNORECASE)


def normalize_en(text: str) -> str:
    """Englischen Satz für die Stimme aufbereiten: Zahlen, Beträge, Daten, Zeiten, Einheiten, Abkürzungen
    ausschreiben. Text, an dem nichts zu tun ist, kommt unverändert zurück."""
    if not text or not _TRIGGER.search(text):
        return text
    for step in _PASSES:
        text = step(text)
    return text
