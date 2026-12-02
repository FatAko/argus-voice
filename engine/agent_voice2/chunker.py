"""Satzgrenzen im Strom: Claudes Antwort kommt in beliebigen Stücken an, die Stimme braucht ganze Sätze.

``SentenceChunker.feed`` bekommt die Text-Deltas so, wie sie ankommen (auch mitten im Wort zerschnitten), und gibt
jeden Satz zurück, sobald sicher ist, dass er zu Ende ist. Dafür schaut der Zerleger hinter ein Satzzeichen: Erst
wenn Leerraum und ein wahrscheinlicher Satzanfang folgen (alles außer einem Kleinbuchstaben, auch nach öffnenden
Anführungszeichen, Klammern oder Markdown), ist es eine Grenze. Fehlt dieser Blick nach vorn noch, wartet er auf das
nächste Stück. So ist das Ergebnis unabhängig davon, wie der Text zerstückelt ankommt: Zeichen für Zeichen gefüttert
ergibt es dieselben Sätze wie alles auf einmal.

Keine Grenze ist
- in Zahlen, Daten, Uhrzeiten, Versionen, Dateinamen und Adressen („1,25“, „14.11.2026“, „18:57“, „app.py“):
  dort folgt auf den Punkt kein Leerraum;
- nach Ordnungszahlen vor einem Monat oder Wort („am 14. November“, „der 3. Versuch“, „den 3. und 4. Platz“,
  „Er wurde 3. Sieger“), wohl aber nach einer Zahl am Satzende („… mit 17. Das ergibt …“, „seit 2019. Inzwischen
  …“): Entscheidend ist das Wort danach (Monat, typischer Satzanfang, Ordnungszahl-Nomen) und das Wort davor
  (Begleiter, Aufzählung);
- nach Abkürzungen („z. B.“, „bzw.“, „Dr. med.“, „Dipl.-Ing.“, „e.g.“) und einzelnen Buchstaben („J. R. R.
  Tolkien“);
- zwischen Satzzeichen und schließendem Anführungszeichen oder schließender Klammer: Der Satz ``Er sagte: „Gut.“``
  endet erst nach dem schließenden Anführungszeichen, ``(Siehe oben.)`` nach der Klammer.

Zeilenenden (Absatz, Listenpunkt, Überschrift) sind immer Grenzen. Zu lange Sätze (``max_chars``) werden an der
letzten Satzzeichen-Fuge (Komma, Semikolon, Doppelpunkt, Gedankenstrich) oder vor einer Konjunktion geteilt.

Zwei Stellschrauben für die Stimme:
- ``first_clause_words``: Der erste Satz einer Antwort darf schon am ersten Komma (Doppelpunkt, Semikolon,
  Gedankenstrich) gehen, wenn der Halbsatz bis dahin mindestens so viele Wörter hat; ist er kürzer („Ja,“), zählt
  die nächste Fuge im selben Satz. Das spart beim ersten Ton die Zeit, bis Claude den ganzen Satz geschrieben hat.
  Danach (bis ``reset``) gelten nur noch ganze Sätze.
- ``min_words``: Kürzere Sätze („Okay.“) werden zurückgehalten und dem nächsten vorangestellt, weil manche Stimmen
  über einzelne Wörter stolpern.
"""
from __future__ import annotations

import re

# --- Zeichenklassen -------------------------------------------------------------------------------------------------

# Satzende: Punkt, Ausrufezeichen, Fragezeichen, Auslassungszeichen (auch „?!“, „!?“, „...“ als Folge).
_TERMINATORS = frozenset(".!?…")
# Schließen den Satz mit ab, wenn sie direkt auf das Satzzeichen folgen (auch Markdown-Hervorhebung und Code).
_CLOSERS = frozenset("\"'”’“‘»«›‹)]}*_`")
# Dürfen vor dem ersten Buchstaben eines neuen Satzes stehen.
_OPENERS = frozenset("\"'„“”‚‘’«»‹›([{*_#>")

# Kandidaten für eine Satzgrenze.
_CAND = re.compile(r"[.!?…\n]")
# Fugen für den ersten Halbsatz und für zu lange Sätze: Satzzeichen mit Leerraum danach oder freistehender Strich.
# Ein Strich mit einer Zahl davor oder danach ist ein Bereich oder Minus („10 – 12 Minuten“, „20 °C – 25 °C“) und
# keine Fuge; sonst spräche die Stimme „zehn“ und „zwölf Minuten“ getrennt statt „zehn bis zwölf Minuten“.
_CLAUSE = re.compile(r"[,;:](?=\s)|(?<!\d)\s[–—-](?=\s\D)")
# Konjunktionen, vor denen ein zu langer Satz geteilt werden darf.
_CONJ = re.compile(r"\s(?=(?:und|aber|oder|weil|dass|denn|and|but|or|because|so)\s)", re.IGNORECASE)
# Stücke zwischen Leerraum; ``count_words`` zählt nur die mit Buchstabe oder Ziffer.
_TOKEN = re.compile(r"\S+")
# „z.B“, „d.h“, „e.g“, „u.U“: Buchstabe, Punkt, Buchstabe … (der letzte Punkt ist der Kandidat selbst).
_LETTER_DOTS = re.compile(r"(?:[^\W\d_]\.)+[^\W\d_]")
# „Dipl.-Ing“, „Dr.-Ing“, „Mo.–Fr“: Abkürzung, Bindestrich, kurzer abgekürzter Teil (der letzte Punkt ist der Kandidat).
_COMPOUND_ABBR = re.compile(r"[^\W\d_]+(?:\.[-–][^\W\d_]{1,5})+")
# Eine Ordnungszahl oder Aufzählungsmarke weiter vorn im selben Satz („3. “, „**1.** “).
_EARLIER_ORDINAL = re.compile(r"(?:^|\s)[*_(\[„\"]*\d{1,3}\.(?=[\s*_])")
# Verbinden zwei Ordnungszahlen zu einer Aufzählung: „der 3. und 4. Platz“, „den 3. bzw. 4. Lauf“.
_ORDINAL_JOINERS = frozenset("und oder bis sowie bzw & – — -".split())
# Vor einer vierstelligen Zahl steht hier eine Jahreszahl, keine Ordnungszahl: „seit 2019.“, „bis 2030.“.
_YEAR_INTRO = frozenset("ab bis seit".split())

# --- Wortlisten (ohne Punkt) ---------------------------------------------------------------------------------------

# Nach diesen Abkürzungen ist nie Satzende (verglichen in Kleinschreibung, „Vgl.“ am Satzanfang zählt mit).
# Einzelne Buchstaben („z. B.“, „S. 5“, „J. R. R.“) und Buchstabe-Punkt-Folgen („z.B.“, „e.g.“) erkennt
# ``_is_abbreviation`` ohne Liste.
ABBREVIATIONS = frozenset("""
bzw ca usw etc vgl ggf ggfs evtl inkl zzgl exkl bzgl bspw bsp insb sog ugs urspr ehem allg geb gest gegr verh
einschl lt zt jh jhd mwst approx vs resp cf al ff pp
""".split())

# Nur in dieser Schreibweise eine Abkürzung: „Ms.“ und „Dr.“, aber nicht „5 ms.“ oder „dr.“ als Wortende. Die
# akademischen Zusätze sind klein geschrieben („Dr. med.“, „Dr. rer. nat.“), „Phil.“ als Name bleibt ein Wort.
TITLE_ABBREVIATIONS = frozenset("""
Mr Mrs Ms Dr Prof St Jr Sr Nr Hr Fr Frl Dipl Ing Abs Mio Mrd Tsd Abb Tab Kap Bd Aufl Anm Hrsg Str Tel Inc Ltd
Corp Co Dept Fig Vol Jan Feb Febr Mär Mrz Apr Jun Jul Aug Sep Sept Okt Nov Dez
med rer nat phil jur habil theol
""".split())

# Nur vor einer Ziffer eine Abkürzung („No. 5“, „max. 3“); sonst ein Wort, das einen Satz beenden kann („I said no.“).
ABBREVIATIONS_BEFORE_DIGIT = frozenset("no nos art max min mind ziff".split())

MONTHS = frozenset("""
januar jänner februar märz april mai juni juli august september oktober november dezember
jan feb febr mär mrz apr jun jul aug sep sept okt nov dez
""".split())

# Typische Satzanfänge. Folgt eines dieser Wörter auf „Zahl. “, endet dort ein Satz („… mit 17. Das ergibt …“);
# folgt ein anderes großgeschriebenes Wort, ist die Zahl eher eine Ordnungszahl („der 3. Versuch“).
SENTENCE_STARTERS = frozenset("""
der die das den dem des ein eine einen einem einer eines kein keine ich du er sie es wir ihr man mein dein sein
unser euer dies diese dieser dieses diesem jeder jede jedes alle alles beide und aber oder denn doch sondern dann
danach damit dabei dadurch dafür dazu davor daher deshalb deswegen darum trotzdem also so nun jetzt hier da dort
heute morgen gestern wenn weil falls ob als wie was wer wo warum wann wieso weshalb welche welcher welches bitte
ja nein auch außerdem zudem insgesamt allerdings leider übrigens zusätzlich zuerst zunächst erst schließlich
anschließend abschließend kurz okay ok gut super genau stimmt klar achtung hinweis tipp mit für auf in an bei nach
vor von über unter ohne im am zum zur vom beim seit bis
the a an this that these those it its he she we they you i my your our their there here and but or so then now if
when while because since after before also however therefore thus finally first next please yes no note to in on
at for with what who why how which
""".split())

# Wörter, nach denen eine Zahl mit Punkt eine Ordnungszahl ist („am 14.“, „der 3.“, „eine 2.“, „jede 3.“).
ORDINAL_INTRO = frozenset("""
der die das den dem des ein eine einen einem einer eines kein keine keinen keinem keiner keines am im zum zur vom
beim ab bis seit jede jeden jedem jeder jedes ihr ihre ihrem ihren ihrer ihres sein seine seinem seinen seiner seines
mein meine meinem meinen meiner meines dein deine deinem deinen deiner deines unser unsere unserem unseren unserer
unseres euer eure eurem euren eurer eures diese diesen diesem dieser dieses fürs ans ins aufs
""".split())

# Nomen, vor denen eine Zahl mit Punkt auch ohne Begleiter eine Ordnungszahl ist („Er wurde 3. Sieger, dann 2. Platz“,
# „als 1. Schritt“, „eine Gleichung 2. Grades“).
ORDINAL_NOUNS = frozenset("""
platz rang sieger siegerin mal stelle stock etage obergeschoss liga bundesliga klasse reihe runde tag woche monat jahr
jahrhundert jahrtausend quartal halbjahr semester auflage ausgabe advent weltkrieg spieltag halbzeit satz akt teil
band kapitel absatz abschnitt schritt stufe ebene phase generation staffel folge episode versuch durchgang lauf grad
grades ordnung wahl instanz geburtstag jahrestag
""".split())

# So viele Zeichen über ``max_chars`` hinaus muss der Puffer reichen, bevor ein zu langer Satz geteilt wird: genug,
# um eine Konjunktion an der Grenze ganz zu sehen („ because “). Damit hängt die Teilung nicht von den Stücken ab.
_LOOKAHEAD = 10

# Rückgabe von ``_decide``: Für die Entscheidung fehlt noch Text.
_NEED_MORE = object()


def _has_content(text: str) -> bool:
    """Enthält der Text etwas Sprechbares (Buchstabe oder Ziffer)? Reine Satzzeichen, Striche, Emoji: nein."""
    return any(ch.isalnum() for ch in text)


def count_words(text: str) -> int:
    """Wörter eines Satzes: durch Leerraum getrennte Stücke mit mindestens einem Buchstaben oder einer Ziffer."""
    return sum(1 for tok in _TOKEN.findall(text) if _has_content(tok))


def _is_abbreviation(word: str, next_char: str) -> bool:
    """Ist ``word`` (das Wort vor einem Punkt, ohne öffnende Zeichen) eine Abkürzung?

    ``next_char`` ist das erste Zeichen nach dem Leerraum: „No.“ und „max.“ sind nur vor einer Ziffer Abkürzungen.
    """
    if not word:
        return False
    if len(word) == 1:
        # Initialen und abgekürzte Einzelbuchstaben: „J. R. R.“, „z. B.“, „d. h.“, „S. 5“.
        return word.isalpha()
    if word in TITLE_ABBREVIATIONS:
        return True
    low = word.lower()
    if low in ABBREVIATIONS:
        return True
    if low in ABBREVIATIONS_BEFORE_DIGIT:
        return next_char.isdigit()
    # „Dipl.-Ing“, „Mo.–Fr“: Das ganze Stück ist das Wort, darum greifen die Listen hier nicht.
    if _COMPOUND_ABBR.fullmatch(word):
        return True
    # „z.B“, „d.h“, „e.g“, „u.U“ (der letzte Punkt ist der Kandidat selbst).
    return _LETTER_DOTS.fullmatch(word) is not None


def _strip_openers(token: str) -> str:
    """Öffnende Zeichen und Markdown vorn am Wort weg: „(vgl“ → „vgl“, „**Dr“ → „Dr“."""
    i = 0
    while i < len(token) and (token[i] in _OPENERS or token[i] == "`"):
        i += 1
    return token[i:]


class SentenceChunker:
    """Zerlegt gestreamten Antworttext in sprechfertige Sätze (Regeln siehe Moduldoku).

    Eine Instanz gehört zu einer Antwort: ``feed`` für jedes Delta, ``flush`` am Ende, ``reset`` vor der nächsten
    Antwort (oder nach einem Abbruch).
    """

    def __init__(self, first_clause_words: int = 0, max_chars: int = 220, min_words: int = 1) -> None:
        if max_chars < 10:
            raise ValueError("max_chars muss mindestens 10 sein")
        self.first_clause_words = max(0, int(first_clause_words))
        self.max_chars = int(max_chars)
        self.min_words = max(1, int(min_words))
        self.reset()

    # --- öffentliche Schnittstelle ----------------------------------------------------------------------------------

    def reset(self) -> None:
        """Alles vergessen: Puffer, zurückgehaltener Satz, und der nächste Satz ist wieder der erste."""
        self._buf = ""  # noch nicht ausgegebener Text; nach ``_next_cut`` ohne Leerraum am Anfang
        self._pos = 0  # Kandidaten vor dieser Stelle sind entschieden: keine Grenze
        self._clause_pos = 0  # Fugen vor dieser Stelle sind für den ersten Halbsatz schon geprüft
        self._held = ""  # zu kurzer Satz, der auf den nächsten wartet (``min_words``)
        self._held_sep = " "  # was zwischen ihm und dem nächsten Satz stand: Leerzeichen oder Zeilenwechsel
        self._first_pending = self.first_clause_words > 0

    def feed(self, text: str) -> list[str]:
        """Nimmt ein Delta auf und gibt die Sätze zurück, die damit sicher fertig sind (oft keinen)."""
        if not text:
            return []
        self._buf += text
        return self._drain(final=False)

    def flush(self) -> list[str]:
        """Antwort zu Ende: gibt alle restlichen Sätze zurück, auch den letzten ohne Satzzeichen."""
        out = self._drain(final=True)
        rest = self._buf.strip()
        self._buf = ""
        self._pos = self._clause_pos = 0
        if _has_content(rest):
            self._first_pending = False
            if self._held:
                rest = self._held + self._held_sep + rest
                self._held = ""
            out.append(rest)
        elif self._held:
            # Ein zurückgehaltener kurzer Satz am Ende wird trotzdem gesprochen.
            out.append(self._held)
            self._held = ""
        return out

    # --- Ablauf -----------------------------------------------------------------------------------------------------

    def _drain(self, final: bool) -> list[str]:
        """Schneidet vorn so lange fertige Sätze ab, wie es sichere Grenzen gibt."""
        out: list[str] = []
        while True:
            cut = self._next_cut(final)
            if cut is None:
                return out
            end, sep = cut
            piece = self._buf[:end].strip()
            self._buf = self._buf[end:]
            # Positionen gelten relativ zum Satzanfang; der hat sich verschoben, also neu prüfen (der Rest ist kurz).
            self._pos = self._clause_pos = 0
            out += self._emit(piece, sep)

    def _emit(self, piece: str, sep: str) -> list[str]:
        """Gibt einen Satz aus; leere, rein aus Satzzeichen bestehende und zu kurze Sätze nicht (sofort)."""
        if not _has_content(piece):
            return []
        self._first_pending = False
        if self._held:
            piece = self._held + self._held_sep + piece
            self._held = ""
        if self.min_words > 1 and count_words(piece) < self.min_words:
            self._held, self._held_sep = piece, sep
            return []
        return [piece]

    def _next_cut(self, final: bool) -> tuple[int, str] | None:
        """Ende des nächsten Satzes im Puffer und was danach stand (" " oder "\\n"); ``None``: noch keins sicher."""
        buf = self._buf
        k = 0
        while k < len(buf) and buf[k].isspace():
            k += 1
        if k:
            buf = self._buf = buf[k:]
            self._pos = max(0, self._pos - k)
            self._clause_pos = max(0, self._clause_pos - k)
        n = len(buf)
        if n == 0:
            return None
        limit = self.max_chars
        pos = self._pos
        while True:
            m = _CAND.search(buf, pos)
            c = m.start() if m else n
            if self._first_pending:
                end = self._first_clause(buf, c)
                if end is not None:
                    return end, " "
            if m is None:
                return self._too_long(buf, final) if n > limit else None
            # Jede Grenze ab hier ergäbe einen zu langen Satz (ein Zeilenende genau an der Grenze passt noch).
            if c > limit or (c == limit and buf[c] != "\n"):
                return self._too_long(buf, final)
            decision = self._decide(buf, c, final)
            if decision is _NEED_MORE:
                self._pos = c
                return None
            if decision is None:
                pos = self._pos = c + 1
                continue
            if decision[0] > limit:
                return self._too_long(buf, final)
            return decision

    # --- Entscheidungen ---------------------------------------------------------------------------------------------

    def _decide(self, buf: str, c: int, final: bool) -> tuple[int, str] | object | None:
        """Ist der Kandidat bei ``c`` eine Satzgrenze? ``(Ende, Trenner)``, ``None`` oder ``_NEED_MORE``."""
        n = len(buf)
        if buf[c] == "\n":
            return c, "\n"
        # Die ganze Folge aus Satzzeichen und schließenden Zeichen: „.“, „?!“, „...“, „.““, „.)“, „.**“.
        j = c
        while j < n and (buf[j] in _TERMINATORS or buf[j] in _CLOSERS):
            j += 1
        if j == n:
            return (n, " ") if final else _NEED_MORE
        if not buf[j].isspace():
            return None  # „1.5“, „14.11.2026“, „app.py“, „www.example.com“, „usw.,“
        k = j
        while k < n and buf[k].isspace():
            if buf[k] == "\n":
                return j, "\n"  # Satzzeichen am Zeilenende: immer eine Grenze
            k += 1
        s = k
        while s < n and buf[s] in _OPENERS:
            s += 1
        if s == n:
            return (j, " ") if final else _NEED_MORE
        nxt = buf[s]
        # Abkürzungen und Ordnungszahlen gibt es nur bei einem einfachen Punkt direkt nach dem Wort.
        if buf[c] == "." and all(ch in _CLOSERS for ch in buf[c + 1:j]):
            t0 = c
            while t0 > 0 and not buf[t0 - 1].isspace():
                t0 -= 1
            word = _strip_openers(buf[t0:c])
            if _is_abbreviation(word, nxt):
                return None
            if word.isdecimal():
                return self._after_number(buf, t0, word, s, j, final)
        if nxt.islower():
            return None  # kleiner Anfang: eher Fortsetzung („Das war… na ja.“) oder unbekannte Abkürzung
        return j, " "

    def _after_number(self, buf: str, t0: int, number: str, s: int, j: int,
                      final: bool) -> tuple[int, str] | object | None:
        """Punkt nach einer Zahl: Satzende („… mit 17. Das ergibt …“) oder Ordnungszahl („am 14. November“)?

        ``t0`` ist der Anfang der Zahl (mit öffnenden Zeichen), ``number`` die Zahl selbst, ``s`` das erste Zeichen
        des nächsten Worts, ``j`` das mögliche Satzende.
        """
        nxt = buf[s]
        if nxt.isdigit() or nxt.islower():
            return None  # „14. 11. 2026“, „der 3. und 4. Platz“
        if not nxt.isalpha():
            return j, " "
        n = len(buf)
        e = s
        while e < n and buf[e].isalpha():
            e += 1
        if e == n and not final:
            return _NEED_MORE  # das Wort danach ist noch nicht ganz da
        following = buf[s:e].lower()
        if following in MONTHS:
            return None  # „am 14. November“, „bis 3. Okt.“
        before = buf[:t0].rstrip()
        if not before.strip("*_#>-–•+"):
            return None  # Aufzählung am Satz- oder Zeilenanfang: „1. Datei öffnen“
        if before.endswith(":"):
            return None  # „Zwei Wege: 1. Der schnelle …“
        if following in SENTENCE_STARTERS:
            return j, " "  # „… mit 17. Das ergibt 510 €.“
        p = len(before)
        while p > 0 and not before[p - 1].isspace():
            p -= 1
        prev = _strip_openers(before[p:]).lower()
        if prev in _YEAR_INTRO and len(number) == 4:
            return j, " "  # Jahreszahl, keine Ordnungszahl: „seit 2019. Inzwischen …“ (aber „der 1000. Kunde“)
        if prev in ORDINAL_INTRO:
            return None  # „der 3. Versuch“, „im 21. Jahrhundert“, „jede 3. Anfrage“
        if following in ORDINAL_NOUNS:
            return None  # „Er wurde 3. Sieger“, „als 1. Schritt“
        if ((prev.rstrip(".") in _ORDINAL_JOINERS or before.endswith((",", ";")))
                and _EARLIER_ORDINAL.search(before)):
            return None  # Aufzählung: „den 3. und 4. Platz“, „1. Öffnen, 2. Speichern“
        return j, " "

    def _first_clause(self, buf: str, upto: int) -> int | None:
        """Ende des ersten Halbsatzes mit genug Wörtern vor ``upto`` (dem nächsten Satzkandidaten), sonst ``None``."""
        for m in _CLAUSE.finditer(buf, self._clause_pos):
            if m.start() >= upto:
                break
            end = m.end()
            self._clause_pos = end
            if end > self.max_chars:
                return None
            if count_words(buf[:end]) >= self.first_clause_words:
                return end
        return None

    def _too_long(self, buf: str, final: bool) -> tuple[int, str] | None:
        """Teilt einen Satz, der länger als ``max_chars`` würde, an der letzten guten Fuge davor."""
        limit = self.max_chars
        horizon = limit + _LOOKAHEAD
        if len(buf) < horizon and not final:
            return None  # erst teilen, wenn genug Text da ist; so hängt die Stelle nicht von den Stücken ab
        region = buf[:horizon]
        best = 0
        for m in _CLAUSE.finditer(region):
            if m.end() > limit:
                break
            best = m.end()  # nach Komma, Semikolon, Doppelpunkt oder Gedankenstrich
        for m in _CONJ.finditer(region):
            if m.start() > limit:
                break
            best = max(best, m.start())  # vor „und“, „aber“, „because“ …
        if best == 0:
            # Keine Fuge: am letzten Leerraum, notfalls hart an der Grenze.
            best = limit
            for i in range(min(limit, len(region) - 1), 0, -1):
                if region[i].isspace():
                    best = i
                    break
        return best, " "
