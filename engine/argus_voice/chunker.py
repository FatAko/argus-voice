"""Sentence boundaries in the stream: Claude's reply arrives in arbitrary pieces, the voice needs whole sentences.

``SentenceChunker.feed`` receives the text deltas as they arrive (even cut in the middle of a word) and returns
every sentence as soon as it is certain that it has ended. For that the chunker looks past a punctuation mark: only
if whitespace and a likely sentence start follow (anything except a lower-case letter, also after opening quotation
marks, brackets or Markdown) is it a boundary. If this look-ahead is still missing, it waits for the next piece.
So the result does not depend on how the text is cut up when it arrives: fed character by character, it gives the
same sentences as fed all at once.

There is no boundary
- in numbers, dates, times, versions, file names and addresses ("1,25", "14.11.2026", "18:57", "app.py"):
  there the period is not followed by whitespace;
- after ordinals before a month or a word ("am 14. November", "der 3. Versuch", "den 3. und 4. Platz",
  "Er wurde 3. Sieger"), but there is one after a number at the end of a sentence ("… mit 17. Das ergibt …",
  "seit 2019. Inzwischen …"): what decides is the word after it (month, typical sentence start, ordinal noun) and
  the word before it (determiner, list);
- after abbreviations ("z. B.", "bzw.", "Dr. med.", "Dipl.-Ing.", "e.g.") and single letters ("J. R. R.
  Tolkien");
- between punctuation and a closing quotation mark or closing bracket: the sentence ``Er sagte: „Gut.“``
  only ends after the closing quotation mark, ``(Siehe oben.)`` after the bracket.

Line ends (paragraph, list item, heading) are always boundaries. Sentences that are too long (``max_chars``) are
split at the last split point after punctuation (comma, semicolon, colon, dash) or before a conjunction.

Two settings for the voice:
- ``first_clause_words``: the first sentence of a reply may already be emitted at the first comma (colon,
  semicolon, dash) if the clause up to there has at least this many words; if it is shorter ("Ja,"), the next
  split point in the same sentence counts. For the first sound this saves the time until Claude has written the
  whole sentence. After that (until ``reset``) only whole sentences apply.
- ``min_words``: shorter sentences ("Okay.") are held back and put in front of the next one, because some voices
  stumble over single words.
"""
from __future__ import annotations

import re

# --- Character classes ----------------------------------------------------------------------------------------------

# Sentence end: period, exclamation mark, question mark, ellipsis (also "?!", "!?", "..." as a run).
_TERMINATORS = frozenset(".!?…")
# Also close the sentence when they directly follow the punctuation mark (Markdown emphasis and code, too).
_CLOSERS = frozenset("\"'”’“‘»«›‹)]}*_`")
# May stand before the first letter of a new sentence.
_OPENERS = frozenset("\"'„“”‚‘’«»‹›([{*_#>")

# Candidates for a sentence boundary.
_CAND = re.compile(r"[.!?…\n]")
# Split points for the first clause and for overlong sentences: punctuation with whitespace after it, or a dash
# between spaces. A dash with a number before or after it is a range or a minus ("10 – 12 Minuten", "20 °C – 25 °C")
# and not a split point; otherwise the voice would say "zehn" and "zwölf Minuten" apart, not "zehn bis zwölf Minuten".
_CLAUSE = re.compile(r"[,;:](?=\s)|(?<!\d)\s[–—-](?=\s\D)")
# Conjunctions before which a sentence that is too long may be split.
_CONJ = re.compile(r"\s(?=(?:und|aber|oder|weil|dass|denn|and|but|or|because|so)\s)", re.IGNORECASE)
# Pieces between whitespace; ``count_words`` only counts those with a letter or digit.
_TOKEN = re.compile(r"\S+")
# "z.B", "d.h", "e.g", "u.U": letter, period, letter … (the last period is the candidate itself).
_LETTER_DOTS = re.compile(r"(?:[^\W\d_]\.)+[^\W\d_]")
# "Dipl.-Ing", "Dr.-Ing", "Mo.–Fr": abbreviation, hyphen, short abbreviated part (the last period is the candidate).
_COMPOUND_ABBR = re.compile(r"[^\W\d_]+(?:\.[-–][^\W\d_]{1,5})+")
# An ordinal or list marker earlier in the same sentence ("3. ", "**1.** ").
_EARLIER_ORDINAL = re.compile(r"(?:^|\s)[*_(\[„\"]*\d{1,3}\.(?=[\s*_])")
# Words that join two ordinals into a list: "der 3. und 4. Platz", "den 3. bzw. 4. Lauf".
_ORDINAL_JOINERS = frozenset("und oder bis sowie bzw & – — -".split())
# After these words a four-digit number is a year, not an ordinal: "seit 2019.", "bis 2030.".
_YEAR_INTRO = frozenset("ab bis seit".split())

# --- Word lists (without the period) -------------------------------------------------------------------------------

# Never a sentence end after these abbreviations (compared in lower case, "Vgl." at a sentence start counts too).
# Single letters ("z. B.", "S. 5", "J. R. R.") and letter-period runs ("z.B.", "e.g.") are recognized by
# ``_is_abbreviation`` without a list.
ABBREVIATIONS = frozenset("""
bzw ca usw etc vgl ggf ggfs evtl inkl zzgl exkl bzgl bspw bsp insb sog ugs urspr ehem allg geb gest gegr verh
einschl lt zt jh jhd mwst approx vs resp cf al ff pp
""".split())

# Abbreviations only in exactly this spelling: "Ms." and "Dr.", but not "5 ms." or "dr." as a word ending. The
# academic suffixes are written in lower case ("Dr. med.", "Dr. rer. nat."), so "Phil." as a name stays a word.
TITLE_ABBREVIATIONS = frozenset("""
Mr Mrs Ms Dr Prof St Jr Sr Nr Hr Fr Frl Dipl Ing Abs Mio Mrd Tsd Abb Tab Kap Bd Aufl Anm Hrsg Str Tel Inc Ltd
Corp Co Dept Fig Vol Jan Feb Febr Mär Mrz Apr Jun Jul Aug Sep Sept Okt Nov Dez
med rer nat phil jur habil theol
""".split())

# Abbreviations only before a digit ("No. 5", "max. 3"); otherwise a word that can end a sentence ("I said no.").
ABBREVIATIONS_BEFORE_DIGIT = frozenset("no nos art max min mind ziff".split())

MONTHS = frozenset("""
januar jänner februar märz april mai juni juli august september oktober november dezember
jan feb febr mär mrz apr jun jul aug sep sept okt nov dez
""".split())

# Typical sentence starts. If one of these words follows "number. ", a sentence ends there ("… mit 17. Das ergibt …");
# if another capitalized word follows, the number is more likely an ordinal ("der 3. Versuch").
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

# Words after which a number with a period is an ordinal ("am 14.", "der 3.", "eine 2.", "jede 3.").
ORDINAL_INTRO = frozenset("""
der die das den dem des ein eine einen einem einer eines kein keine keinen keinem keiner keines am im zum zur vom
beim ab bis seit jede jeden jedem jeder jedes ihr ihre ihrem ihren ihrer ihres sein seine seinem seinen seiner seines
mein meine meinem meinen meiner meines dein deine deinem deinen deiner deines unser unsere unserem unseren unserer
unseres euer eure eurem euren eurer eures diese diesen diesem dieser dieses fürs ans ins aufs
""".split())

# Nouns before which a number with a period is an ordinal even without a determiner
# ("Er wurde 3. Sieger, dann 2. Platz", "als 1. Schritt", "eine Gleichung 2. Grades").
ORDINAL_NOUNS = frozenset("""
platz rang sieger siegerin mal stelle stock etage obergeschoss liga bundesliga klasse reihe runde tag woche monat jahr
jahrhundert jahrtausend quartal halbjahr semester auflage ausgabe advent weltkrieg spieltag halbzeit satz akt teil
band kapitel absatz abschnitt schritt stufe ebene phase generation staffel folge episode versuch durchgang lauf grad
grades ordnung wahl instanz geburtstag jahrestag
""".split())

# The buffer must reach this many characters beyond ``max_chars`` before a sentence that is too long is split: enough
# to see a conjunction at the limit in full (" because "). That way the split does not depend on the pieces.
_LOOKAHEAD = 10

# Return value of ``_decide``: more text is needed for the decision.
_NEED_MORE = object()


def _has_content(text: str) -> bool:
    """Does the text contain anything speakable (a letter or digit)? Pure punctuation, dashes, emoji: no."""
    return any(ch.isalnum() for ch in text)


def count_words(text: str) -> int:
    """Words of a sentence: pieces separated by whitespace that contain at least one letter or digit."""
    return sum(1 for tok in _TOKEN.findall(text) if _has_content(tok))


def _is_abbreviation(word: str, next_char: str) -> bool:
    """Is ``word`` (the word before a period, without opening characters) an abbreviation?

    ``next_char`` is the first character after the whitespace: "No." and "max." are abbreviations only before a digit.
    """
    if not word:
        return False
    if len(word) == 1:
        # Initials and abbreviated single letters: "J. R. R.", "z. B.", "d. h.", "S. 5".
        return word.isalpha()
    if word in TITLE_ABBREVIATIONS:
        return True
    low = word.lower()
    if low in ABBREVIATIONS:
        return True
    if low in ABBREVIATIONS_BEFORE_DIGIT:
        return next_char.isdigit()
    # "Dipl.-Ing", "Mo.–Fr": the whole piece is the word, so the lists do not match here.
    if _COMPOUND_ABBR.fullmatch(word):
        return True
    # "z.B", "d.h", "e.g", "u.U" (the last period is the candidate itself).
    return _LETTER_DOTS.fullmatch(word) is not None


def _strip_openers(token: str) -> str:
    """Strip opening characters and Markdown from the front of the word: "(vgl" → "vgl", "**Dr" → "Dr"."""
    i = 0
    while i < len(token) and (token[i] in _OPENERS or token[i] == "`"):
        i += 1
    return token[i:]


class SentenceChunker:
    """Splits streamed reply text into sentences ready to be spoken (for the rules see the module docstring).

    One instance belongs to one reply: ``feed`` for every delta, ``flush`` at the end, ``reset`` before the next
    reply (or after an abort).
    """

    def __init__(self, first_clause_words: int = 0, max_chars: int = 220, min_words: int = 1) -> None:
        if max_chars < 10:
            raise ValueError("max_chars must be at least 10")
        self.first_clause_words = max(0, int(first_clause_words))
        self.max_chars = int(max_chars)
        self.min_words = max(1, int(min_words))
        self.reset()

    # --- Public interface -------------------------------------------------------------------------------------------

    def reset(self) -> None:
        """Forget everything: buffer, held-back sentence, and the next sentence is the first one again."""
        self._buf = ""  # text not yet emitted; after ``_next_cut`` without leading whitespace
        self._pos = 0  # candidates before this position are decided: no boundary
        self._clause_pos = 0  # split points before this position are already checked for the first clause
        self._held = ""  # sentence that is too short, waiting for the next one (``min_words``)
        self._held_sep = " "  # what stood between it and the next sentence: a space or a line break
        self._first_pending = self.first_clause_words > 0

    def feed(self, text: str) -> list[str]:
        """Takes a delta and returns the sentences that are now certainly complete (often none)."""
        if not text:
            return []
        self._buf += text
        return self._drain(final=False)

    def flush(self) -> list[str]:
        """End of the reply: returns all remaining sentences, including the last one without punctuation."""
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
            # A held-back short sentence at the end is still spoken.
            out.append(self._held)
            self._held = ""
        return out

    # --- Processing -------------------------------------------------------------------------------------------------

    def _drain(self, final: bool) -> list[str]:
        """Cuts complete sentences off the front for as long as there are certain boundaries."""
        out: list[str] = []
        while True:
            cut = self._next_cut(final)
            if cut is None:
                return out
            end, sep = cut
            piece = self._buf[:end].strip()
            self._buf = self._buf[end:]
            # Positions are relative to the sentence start; that has moved, so check again (the rest is short).
            self._pos = self._clause_pos = 0
            out += self._emit(piece, sep)

    def _emit(self, piece: str, sep: str) -> list[str]:
        """Emits a sentence; empty, punctuation-only and too short sentences are not emitted (right away)."""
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
        """End of the next sentence in the buffer and what stood after it (" " or "\\n"); ``None``: none certain yet."""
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
            # Any boundary from here on gives an overlong sentence (a line end exactly at the limit still fits).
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

    # --- Decisions --------------------------------------------------------------------------------------------------

    def _decide(self, buf: str, c: int, final: bool) -> tuple[int, str] | object | None:
        """Is the candidate at ``c`` a sentence boundary? ``(end, separator)``, ``None`` or ``_NEED_MORE``."""
        n = len(buf)
        if buf[c] == "\n":
            return c, "\n"
        # The whole run of punctuation and closing characters: ".", "?!", "...", ".“", ".)", ".**".
        j = c
        while j < n and (buf[j] in _TERMINATORS or buf[j] in _CLOSERS):
            j += 1
        if j == n:
            return (n, " ") if final else _NEED_MORE
        if not buf[j].isspace():
            return None  # "1.5", "14.11.2026", "app.py", "www.example.com", "usw.,"
        k = j
        while k < n and buf[k].isspace():
            if buf[k] == "\n":
                return j, "\n"  # punctuation at the end of a line: always a boundary
            k += 1
        s = k
        while s < n and buf[s] in _OPENERS:
            s += 1
        if s == n:
            return (j, " ") if final else _NEED_MORE
        nxt = buf[s]
        # Abbreviations and ordinals only exist with a single period directly after the word.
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
            return None  # lower-case start: rather a continuation ("Das war… na ja.") or an unknown abbreviation
        return j, " "

    def _after_number(self, buf: str, t0: int, number: str, s: int, j: int,
                      final: bool) -> tuple[int, str] | object | None:
        """Period after a number: sentence end ("… mit 17. Das ergibt …") or ordinal ("am 14. November")?

        ``t0`` is the start of the number (with opening characters), ``number`` the number itself, ``s`` the first
        character of the next word, ``j`` the possible sentence end.
        """
        nxt = buf[s]
        if nxt.isdigit() or nxt.islower():
            return None  # "14. 11. 2026", "der 3. und 4. Platz"
        if not nxt.isalpha():
            return j, " "
        n = len(buf)
        e = s
        while e < n and buf[e].isalpha():
            e += 1
        if e == n and not final:
            return _NEED_MORE  # the word after it has not fully arrived yet
        following = buf[s:e].lower()
        if following in MONTHS:
            return None  # "am 14. November", "bis 3. Okt."
        before = buf[:t0].rstrip()
        if not before.strip("*_#>-–•+"):
            return None  # list at the start of a sentence or line: "1. Datei öffnen"
        if before.endswith(":"):
            return None  # "Zwei Wege: 1. Der schnelle …"
        if following in SENTENCE_STARTERS:
            return j, " "  # "… mit 17. Das ergibt 510 €."
        p = len(before)
        while p > 0 and not before[p - 1].isspace():
            p -= 1
        prev = _strip_openers(before[p:]).lower()
        if prev in _YEAR_INTRO and len(number) == 4:
            return j, " "  # a year, not an ordinal: "seit 2019. Inzwischen …" (but "der 1000. Kunde")
        if prev in ORDINAL_INTRO:
            return None  # "der 3. Versuch", "im 21. Jahrhundert", "jede 3. Anfrage"
        if following in ORDINAL_NOUNS:
            return None  # "Er wurde 3. Sieger", "als 1. Schritt"
        if ((prev.rstrip(".") in _ORDINAL_JOINERS or before.endswith((",", ";")))
                and _EARLIER_ORDINAL.search(before)):
            return None  # list: "den 3. und 4. Platz", "1. Öffnen, 2. Speichern"
        return j, " "

    def _first_clause(self, buf: str, upto: int) -> int | None:
        """End of the first clause with enough words before ``upto`` (the next sentence candidate), else ``None``."""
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
        """Splits a sentence that would get longer than ``max_chars`` at the last good split point before the limit."""
        limit = self.max_chars
        horizon = limit + _LOOKAHEAD
        if len(buf) < horizon and not final:
            return None  # only split once there is enough text; that way the position does not depend on the pieces
        region = buf[:horizon]
        best = 0
        for m in _CLAUSE.finditer(region):
            if m.end() > limit:
                break
            best = m.end()  # after a comma, semicolon, colon or dash
        for m in _CONJ.finditer(region):
            if m.start() > limit:
                break
            best = max(best, m.start())  # before "und", "aber", "because" …
        if best == 0:
            # No split point: at the last whitespace, if need be hard at the limit.
            best = limit
            for i in range(min(limit, len(region) - 1), 0, -1):
                if region[i].isspace():
                    best = i
                    break
        return best, " "
