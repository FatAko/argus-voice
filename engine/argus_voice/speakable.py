"""Make reply text speakable: remove code blocks from the stream, smooth Markdown and symbols for the voice.

Claude replies in Markdown. Only the part a person would also say out loud is read aloud:

- ``CodeFenceFilter`` sits directly on the stream of reply deltas, before the sentence chunker. It cuts out fenced
  code blocks (three backticks or three tildes), even when a fence arrives spread over several deltas. Text outside
  passes on at once; only backticks or tildes at the end of a delta are held back, as long as it is unclear whether
  they become a fence.
- ``speakable()`` smooths a single sentence: Markdown characters, table rows, HTML, emojis and stage directions are
  dropped. Links, paths, file names, identifiers and flags are rewritten the way one reads them aloud
  (``app.py`` → "app Punkt py", ``getUserName`` → "get User Name", ``--force`` → "force"). Characters a voice
  cannot read (``->``, ``&``, ``≈``, ``×``) become words in the language of the sentence.

Numbers, dates and units stay as they are; the normalization spells them out afterwards. Both run for every delta
and every sentence, hence only precompiled patterns without nested quantifiers and fast paths for the common case
(no code, no Markdown).
"""
from __future__ import annotations

import html
import re

__all__ = ["CodeFenceFilter", "speakable"]


# ---------------------------------------------------------------------------------------------------------------
# Code blocks in the stream
# ---------------------------------------------------------------------------------------------------------------

class CodeFenceFilter:
    """Removes fenced code blocks from the stream of reply deltas.

    A fence is a run of at least three backticks (anywhere, even in the middle of a line, as models sometimes
    write them: ``A ```x``` B``) or at least three tildes (only at the start of a line, otherwise they are tildes in
    the text). A block ends at a run of the same character that is at least as long as the opening one (as in
    CommonMark: a block with four backticks may contain three), for tildes again only at the start of a line. A
    removed block yields nothing, no placeholder. A block that is never closed stays silent until the end of the
    reply.

    ``feed()`` returns what is certainly outside of code. ``flush()`` at the end of the reply returns the held-back
    rest and frees the filter for the next reply. ``removed_blocks`` counts the removed blocks (across all replies,
    until ``reset()``), ``in_block`` tells whether a block is open right now.
    """

    def __init__(self) -> None:
        self.removed_blocks = 0
        self._clear()

    def _clear(self) -> None:
        self._inside = False             # currently inside a code block
        self._fence_char = ""            # character of the open fence
        self._fence_len = 0              # length of the opening fence
        self._run_char = ""              # current run of ` or ~, not yet decided
        self._run_len = 0
        self._run_at_line_start = False  # the current run is at the start of a line (for tilde fences)
        self._line_blank = True          # only whitespace since the last line break

    def reset(self) -> None:
        """Forget everything, including the counter."""
        self.removed_blocks = 0
        self._clear()

    @property
    def in_block(self) -> bool:
        """Is a code block open right now (or is an opening fence already certain)?"""
        if self._inside:
            return True
        return self._run_len >= 3 and (self._run_char == "`" or self._run_at_line_start)

    def feed(self, delta: str) -> str:
        """Takes a delta and returns the text outside of code blocks that is now certain."""
        if not delta:
            return ""
        if not self._run_len:
            # Fast path for the common case: nothing in the delta can open or close a fence.
            if self._inside:
                if self._fence_char not in delta:
                    self._track_line(delta)
                    return ""
            elif "`" not in delta and "~" not in delta:
                self._track_line(delta)
                return delta
        out: list[str] = []
        for ch in delta:
            if self._run_len:
                if ch == self._run_char:
                    self._run_len += 1
                    continue
                self._end_run(out)
            if self._inside:
                if ch == self._fence_char:
                    self._start_run(ch)
                elif ch == "\n":
                    self._line_blank = True
                elif ch != " " and ch != "\t":
                    self._line_blank = False
                continue
            if ch == "`" or ch == "~":
                self._start_run(ch)
                continue
            out.append(ch)
            if ch == "\n":
                self._line_blank = True
            elif ch != " " and ch != "\t":
                self._line_blank = False
        return "".join(out)

    def flush(self) -> str:
        """End of the reply: returns held-back characters; an open block stays discarded."""
        out: list[str] = []
        if self._run_len:
            self._end_run(out)
        if self._inside:
            self.removed_blocks += 1  # never closed, its content is gone all the same
        self._clear()
        return "".join(out)

    # -- internal -------------------------------------------------------------------------------------------

    def _track_line(self, text: str) -> None:
        nl = text.rfind("\n")
        if nl >= 0:
            self._line_blank = not text[nl + 1:].strip(" \t")
        elif self._line_blank and text.strip(" \t"):
            self._line_blank = False

    def _start_run(self, ch: str) -> None:
        self._run_char = ch
        self._run_len = 1
        self._run_at_line_start = self._line_blank

    def _end_run(self, out: list[str]) -> None:
        """A run of ` or ~ has ended: fence opens, fence closes, or ordinary text."""
        char, n = self._run_char, self._run_len
        self._run_char, self._run_len = "", 0
        if self._inside:
            if n >= self._fence_len and (char == "`" or self._run_at_line_start):
                self._inside = False
                self.removed_blocks += 1
            self._line_blank = False
            return
        if n >= 3 and (char == "`" or self._run_at_line_start):
            self._inside = True
            self._fence_char, self._fence_len = char, n
            self._line_blank = False
            return
        out.append(char * n)
        self._line_blank = False


# ---------------------------------------------------------------------------------------------------------------
# Words per language
# ---------------------------------------------------------------------------------------------------------------

_WORDS: dict[str, dict[str, str]] = {
    "de": {
        "dot": "Punkt", "to": "zu", "and": "und", "or": "oder", "about": "ungefähr", "times": "mal",
        "equals": "gleich", "neq": "ungleich", "le": "kleiner gleich", "ge": "größer gleich", "lt": "kleiner als",
        "gt": "größer als", "pm": "plus minus", "number": "Nummer", "port": "Port", "at": "at",
    },
    "en": {
        "dot": "dot", "to": "to", "and": "and", "or": "or", "about": "about", "times": "times",
        "equals": "equals", "neq": "not equal to", "le": "less than or equal to", "ge": "greater than or equal to",
        "lt": "less than", "gt": "greater than", "pm": "plus or minus", "number": "number", "port": "port",
        "at": "at",
    },
}

# File extensions by which a word with a dot is recognized as a file name (compared in lower case). Single-letter
# ones (c, h, m) only count with at least two characters before them, otherwise "z.H." or "d.h." would be files.
_FILE_EXT = frozenset("""
py pyi pyc ipynb js mjs cjs jsx ts tsx mts json jsonl json5 md mdx markdown rst adoc txt yaml yml toml ini cfg conf
env lock log csv tsv xml html htm css scss sass less svg png jpg jpeg gif webp ico heic pdf wav mp3 mp4 m4a flac ogg
opus mov webm sh bash zsh fish ps1 bat cmd rs go java kt kts swift c h cc cpp cxx hpp hh m mm cs rb php pl lua dart
ex exs erl hs scala clj sql sqlite db vue svelte astro tf hcl gradle plist app dmg pkg zip tar gz tgz bz2 xz 7z whl
jar so dylib dll exe bin wasm onnx gguf safetensors pt pth ckpt npz npy pkl parquet proto graphql patch diff tex bib
docx xlsx pptx odt srt vtt ttf otf woff woff2
""".split())

# For documents with upper-case names only the name is said: README.md → "README".
_DOC_EXT = frozenset({"md", "markdown", "txt", "rst", "adoc"})

# Known dot files in prose (in code and paths any dot file counts).
_DOTFILES = ("env|gitignore|gitattributes|gitmodules|bashrc|zshrc|zprofile|profile|npmrc|nvmrc|editorconfig|"
             "prettierrc|eslintrc|dockerignore|venv|github|vscode|claude|git|ssh|DS_Store")

# Top-level domains of domains without http:// ("github.com"). Lower case only, so that "Ende.So" (a typo) does not
# become a domain; none that is also a file extension (md, py, sh, app …), the file rule decides those.
_TLD = ("com|org|net|de|io|ai|dev|co|uk|eu|at|ch|fr|nl|it|es|se|dk|fi|pl|cz|be|lu|li|gov|edu|info|biz|me|tv|us|ca|"
        "au|jp|cn|ru|br|gg|ly|cloud|tech|online|site|xyz|page|blog|news|shop|wiki|berlin|hamburg|koeln")

# Stage directions as models write them into spoken text: (lacht), *seufzt*, [sighs], <laughs>. Verb forms are
# always stage directions. Words that are also ordinary content ("Mach eine *Pause*", "Just *smile*", "*Lachen* ist
# gesund") only count inside asterisks when they stand alone between two sentences (``_STAGE_ALONE``).
_STAGE_VERB = (
    r"(?:lacht|lachend|seufzt|seufzend|kichert|kichernd|grinst|grinsend|lächelt|lächelnd|"
    r"schmunzelt|schmunzelnd|räuspert|hustet|flüstert|flüsternd|nickt|nickend|zwinkert|zwinkernd|gähnt|atmet|"
    r"stöhnt|jubelt|klatscht|zögert|zögernd|"
    r"laughs|laughing|chuckles|chuckling|sighs|sighing|smiles|smiling|grins|"
    r"grinning|giggles|giggling|whispers|whispering|coughs|coughing|clears|nods|nodding|winks|winking|gasps|"
    r"yawns|sniffs|pauses|inhales|exhales|breathes|groans|claps|hesitates)"
)
_STAGE_NOUN = r"(?:lachen|seufzer|pause|laugh|laughter|chuckle|sigh|smile|grin|beat|cheers)"
# Word end without \b: in "_seufzt_" the underscore is a word character, \b would not match there.
_STAGE_WORD = rf"(?:{_STAGE_VERB}|{_STAGE_NOUN})(?![^\W_])"


def _stage_body(word: str) -> str:
    """Up to two words before, three after: "(leise lachend)", "(clears throat)", "(atmet tief durch)". Without
    digits, so that "(Pause bis 14 Uhr)" stays as content."""
    return rf"(?:[^\W\d_]+\s+){{0,2}}{word}(?![^\W_])(?:\s+[^\W\d_]+){{0,3}}"


_STAGE_BODY = _stage_body(rf"(?:{_STAGE_VERB}|{_STAGE_NOUN})")
_STAGE_VERB_BODY = _stage_body(_STAGE_VERB)


# ---------------------------------------------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------------------------------------------

# HTML
_COMMENT = re.compile(r"<!--.*?(?:-->|$)", re.S)
_SCRIPT = re.compile(r"<(script|style)\b[^>]*>.*?(?:</\1\s*>|$)", re.I | re.S)
_AUTOLINK = re.compile(r"<((?:https?|ftp|mailto):[^\s<>]+)>", re.I)
_STAGE_TAG = re.compile(rf"<\s*/?\s*{_STAGE_WORD}\s*/?\s*>", re.I)
_BLOCK_TAG_NAMES = frozenset(
    "p div br hr li ul ol tr td th table thead tbody tfoot h1 h2 h3 h4 h5 h6 details summary blockquote pre section "
    "article header footer nav main aside figure figcaption dl dt dd caption".split())
_TAG = re.compile(
    r"</?(p|div|br|hr|li|ul|ol|tr|td|th|table|thead|tbody|tfoot|h[1-6]|details|summary|blockquote|pre|section|"
    r"article|header|footer|nav|main|aside|figure|figcaption|dl|dt|dd|caption|a|abbr|b|bdi|bdo|big|cite|code|del|dfn|"
    r"em|font|i|img|ins|kbd|mark|q|s|samp|small|span|strike|strong|sub|sup|tt|u|var|wbr|nobr|center|label)\b[^<>]*>",
    re.I)
# Only entities with a semicolon: html.unescape alone would turn "Cut&paste" into "Cut¶ste".
_ENTITY = re.compile(r"&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});")

# Lines
_HR = re.compile(r"(?:[-*_]\s*){3,}|=+")                                   # whole line: divider, setext underline
_TABLE_SEP = re.compile(r"\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?")           # whole line: |---|:--:|
# Column bar of a table: free-standing, with whitespace or the line edge on both sides ("| a | b |"). Absolute
# values ("|V| − 1") and "a || b" do not have that.
_CELL_PIPE = re.compile(r"(?<!\S)\|(?!\S)")
_HEADING = re.compile(r"#{1,6}(?:\s+|$)")
_HEADING_TAIL = re.compile(r"\s+#+$")
_QUOTE = re.compile(r"(?:>\s?)+")
_BULLET = re.compile(r"(?:[-*+•▪◦‣●○■□►▸–→➜➔➡⇒]|->|=>|\d{1,3}[.)]|[a-z]\))\s+")
_BOLD_LINE = re.compile(r"(\*\*|__)[^*_\n]+\1:?")                          # whole line bold: like a heading
# Whole line: only a list marker. "17." alone stays: that is an answer ("Wie viel ist 8 plus 9?").
_ORPHAN_MARKER = re.compile(r"[-*+•]|\d{1,3}\)")
_MONTH_AFTER = re.compile(
    r"\d{1,2}\.\s+(?:Januar|Jänner|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember|"
    r"January|February|March|May|June|July|October|December|"
    r"(?:Jan|Feb|Mär|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Okt|Oct|Nov|Dez|Dec)\.)")
_TERMINAL = re.compile(r"[.!?:;,…][\"'“”„»«)\]*_`]*$")
_INLINE_CODE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)", re.S)

# Links
_IMAGE = re.compile(r"!\[[^\]\n]*\]\((?:[^()\n]|\([^()\n]*\))*\)")
_LINK = re.compile(r"\[([^\]\n]+)\]\((?:[^()\n]|\([^()\n]*\))*\)")
_REF_LINK = re.compile(r"\[([^\]\n]+)\]\[[^\]\n]*\]")

# Addresses, paths, files
_URL = re.compile(r"\b(?:(?:https?|ftp|file|ssh|git)://|www\.)[^\s<>\"'`]+", re.I)
_EMAIL = re.compile(r"(?<![\w.+-])([\w.+-]+)@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
_DOMAIN = re.compile(
    rf"(?<![\w@./~\\-])(?:[A-Za-z0-9][A-Za-z0-9-]*\.)+(?:{_TLD})(?![\w-])(?::\d{{2,5}})?(?:/[^\s<>\"'`]*)?")
_PATH = re.compile(
    r"(?<![\w.~/\\-])(?:"
    r"(?:~|\.{1,2})?/[\w.@+-]+(?:/[\w.@+-]+)*/?"                # /abs, ~/x, ./x, ../x, /model
    r"|[A-Za-z]:\\[\w.@+-]+(?:\\[\w.@+-]+)*\\?"                 # C:\Users\x
    r"|[\w.@+-]+(?:[/\\][\w.@+-]+)+[/\\]?"                      # src/app.py (only with a file extension, see _path_sub)
    r")")
_FILE = re.compile(r"(?<![\w./@\\-])\.?[A-Za-z0-9_][\w-]*(?:\.[\w-]+)+(?![\w-]|\.[\w-])")
_DOTFILE = re.compile(rf"(?<![\w./@\\-])\.(?:{_DOTFILES})(?:\.[\w-]+)*(?![\w-])")
# Host with a port, without http:// ("localhost:3000", "127.0.0.1:8000"); _DOMAIN already finds domains with a port.
_HOST_PORT = re.compile(r"(?<![\w.:/@-])(?:localhost|\d{1,3}(?:\.\d{1,3}){3}):\d{2,5}(?![\w:]|\.\w)")
_CALL = re.compile(r"(?<![\w.])([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)\(\)")
# Call on a chain: console.log(…) is not a file "console Punkt log" but "console log".
_CHAIN_CALL = re.compile(r"(?<![\w.])([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+)(?=\()")
_PROSE_FLAG = re.compile(r"(?<!\S)--([A-Za-z][\w-]*)")

# Identifiers
_SEP_INNER = re.compile(r"(?<=[^\W_])[_-]+(?=[^\W_])")
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[0-9])(?=[A-Z][a-z])")
_SHOUT = re.compile(r"[A-Z][A-Z0-9_]*")
_SNAKE = re.compile(r"(?<=[^\W_])_+(?=[^\W_])")
_CODE_FLAG = re.compile(r"--?([A-Za-z][\w-]*)(?:=(.*))?")
_CODE_BRACKETS = re.compile(r"[()\[\]{}]")
_CODE_CHAIN = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+")
_CODE_IDENT = re.compile(r"[A-Za-z_][\w-]*")

# Markdown within the sentence
_STAGE = re.compile(
    rf"\(\s*{_STAGE_BODY}\s*\)|(?<![\w*])\*\s*{_STAGE_VERB_BODY}\s*\*(?![\w*])|(?<!\w)_{_STAGE_VERB_BODY}_(?!\w)",
    re.I)
# Standing alone: at the start or after a sentence end, followed by a sentence end, punctuation or a capitalized
# start ("*Pause* Weiter."). No re.I, or the lower-case letter in "*Lachen* ist gesund" would also count as a capital.
_STAGE_ALONE = re.compile(
    rf"(?:^\s*|(?<=[.!?…]\s))[*_]\s*(?i:{_STAGE_BODY})\s*[*_](?=\s*$|\s*[.!?…,;:]|\s+[A-ZÄÖÜ])")
# Stage directions, audio tags and checkboxes in square brackets: letters only ([seufzt], [clears throat], [excited],
# [ ], [x]). With digits or punctuation it is content and stays: [1], [a, b], [1, 2, 3].
_BRACKETS = re.compile(r"(?<![\w\]])\[(?:[^\W\d_]|[\s'’-]){0,40}\]")
_ESCAPE = re.compile(r"\\(?=[^\w\s])")
# Multiplication sign, not emphasis: between digits ("3 * 4") and without whitespace between two characters ("n*m",
# "(a+b)*c"). Free-standing between two words ("a * b") only in prose; in code "SELECT * FROM" is not a multiplication.
_MULT = re.compile(r"(?<=\d)\s*\*\s*(?=\d)|(?<=[^\W_]|\))\*(?=[^\W_]|\()")
_MULT_SPACED = re.compile(r"(?<=[^\W_]|\))\s\*\s(?=[^\W_]|\()")
_SCOPE = re.compile(r"(?<=\w)::(?=\w)")                                     # Vec::new, std::vector
_BOLD_STAR = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", re.S)
_BOLD_UNDER = re.compile(r"(?<![^\W_])__(?=\S)(.+?)(?<=\S)__(?![^\W_])", re.S)
_EM_STAR = re.compile(r"(?<![\w*])\*(?=[^\s*])([^*]*?[^\s*])\*(?![\w*])")
_EM_UNDER = re.compile(r"(?<![^\W_])_(?=[^\s_])([^_]*?[^\s_])_(?![^\W_])")
_STRIKE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~", re.S)
_SHARP = re.compile(r"\b([CFcf])#")
_CPP = re.compile(r"\b([Cc])\+\+")
_HASH_NUM = re.compile(r"#(?=\d)")

# Characters a voice cannot read
_SYMBOL = re.compile(r"-{1,2}>|={1,2}>|===?|!==?|&&|\|\||>=|<=|[→⇒⟶⟹➔➜➡&≈≠≤≥±×]")
_SYMBOL_KEY = {
    "->": "to", "-->": "to", "=>": "to", "==>": "to", "→": "to", "⇒": "to", "⟶": "to", "⟹": "to", "➔": "to",
    "➜": "to", "➡": "to", "&&": "and", "&": "and", "||": "or", "≈": "about", "!=": "neq", "!==": "neq",
    "≠": "neq", "==": "equals", "===": "equals",
    "<=": "le", "≤": "le", ">=": "ge", "≥": "ge", "±": "pm", "×": "times",
}
_APPROX = re.compile(r"(?<![\w~])~\s?(?=\d)")
_EQUALS = re.compile(r"(?<=\s)=(?=\s)")
_LESS = re.compile(r"(?<=\s)<(?=\s)")
_GREATER = re.compile(r"(?<=\s)>(?=\s)")
_DASH = re.compile(r"(?<!\d)\s+(?:--|[-–—])\s+(?!\d)|(?<=[^\W\d_])—(?=[^\W\d_])")
# Absolute value or cardinality: "|V|", "|x - y|" → the content without bars. Not "Home|About" (word before) and not
# "|a|b|" (word after); those bars become commas like every other one.
_ABS = re.compile(r"(?<![^\s(\[{])\|([^\s|](?:[^|\n]{0,38}[^\s|])?)\|(?![^\W_²³])")
_PIPE = re.compile(r"\s*\|\s*")
_SEPARATOR = re.compile(r"\s*[•·]\s*")
_SMILEY = re.compile(r"(?<!\S)[:;]-?[()DPp](?=\s|$|[.,!?])")
_EMOJI = re.compile(
    "["
    "\U0001F000-\U0001FAFF"     # Mahjong through Symbols and Pictographs Extended-A, with flag letters and skin tones
    "\U0001FB00-\U0001FBFF"     # Legacy Computing
    "\u2190-\u21FF"             # arrows (the speakable ones have already become words)
    "\u2300-\u23FF"             # technical symbols (⌘ ⏳ ⏰)
    "\u2460-\u24FF"             # enclosed digits and letters
    "\u2500-\u25FF"             # box drawing, blocks, geometric shapes (■ ● ▶)
    "\u2600-\u27BF"             # symbols and dingbats (☀ ✓ ✨ ❤ ❌)
    "\u27F0-\u27FF\u2900-\u297F\u2B00-\u2BFF"  # more arrows and symbols (⭐ ⬆)
    "\u3030\u303D\u3297\u3299"
    "\u00A9\u00AE\u2122\u2139"  # © ® ™ ℹ
    "\uFE0E\uFE0F\u200D\u20E3"  # variation selectors, joiner, keycap
    "\U000E0020-\U000E007F"     # tag characters (regional flags)
    "]+")

# Cleanup
_EMPTY_BRACKETS = re.compile(r"\(\s*[,;:.]?\s*\)|\[\s*\]|\{\s*\}|„\s*“|\"\s*\"")
_SPACE_BEFORE_PUNCT = re.compile(r"\s+(?=[,.;:!?](?:\s|$))")
_DUP_PUNCT = re.compile(r"([,;:])(?:\s*[,;:])+")
_PUNCT_BEFORE_END = re.compile(r"[,;:]\s*([.!?])(?!\.)")                 # ", ." → ".", but ": ..." stays
_DOTS = re.compile(r"\.(?:\s*\.)+")
_LEADING = re.compile(r"^[\s,;:.!?)\]}>]+")
_TRAILING = re.compile(r"[\s,;]+$")
_WS = re.compile(r"\s+")
_HAS_WORD = re.compile(r"[^\W_]")
_HOST_END = re.compile(r"[/?#]")
_PATH_SPLIT = re.compile(r"[/\\]")
_HAS_LETTER = re.compile(r"[^\W\d_]")
_URL_TRAIL = ".,;:!?\"')]}>*_"


# ---------------------------------------------------------------------------------------------------------------
# Make names, addresses and code speakable
# ---------------------------------------------------------------------------------------------------------------

def _words_for(lang: str) -> dict[str, str]:
    return _WORDS["en"] if lang and lang[:2].lower() == "en" else _WORDS["de"]


def _ident_words(token: str) -> str:
    """Identifier into words: my_function → "my function", getUserName → "get User Name", __init__ → "init"."""
    return _CAMEL.sub(" ", _SEP_INNER.sub(" ", token).strip("_-"))


def _is_file_name(name: str) -> bool:
    """Does ``name`` look like a file name (known extension or known dot file)?"""
    stem, dot, ext = name.rpartition(".")
    if not dot:
        return False
    if not stem:
        return _DOTFILE.fullmatch(name) is not None
    stem = stem.lstrip(".")
    return (ext.lower() in _FILE_EXT and (len(ext) > 1 or len(stem) >= 2)
            and _HAS_WORD.search(stem) is not None)


def _name_words(name: str, w: dict[str, str]) -> str:
    """File or folder name to read aloud: "app Punkt py", "README", "Node JS", "Punkt env", "agent voice"."""
    lead = ""
    if name.startswith(".") and len(name) > 1:
        lead, name = w["dot"] + " ", name.lstrip(".")
    parts = [p for p in name.split(".") if p]
    if not parts:
        return lead.strip()
    if len(parts) > 1:
        stem, ext = ".".join(parts[:-1]), parts[-1]
        if ext.lower() in _DOC_EXT and _SHOUT.fullmatch(stem):
            return lead + _ident_words(stem)                      # README.md, CHANGELOG.md
        if len(parts) == 2 and ext == "js" and stem[:1].isupper() and stem.isalnum():
            return f"{lead}{stem} JS"                             # Node.js, Vue.js: a name, not a file
    return lead + f" {w['dot']} ".join(_ident_words(p) for p in parts)


def _host_words(host: str, w: dict[str, str]) -> str:
    """Only the host name, without www and credentials, dots spoken: "github Punkt com"."""
    host = host.rsplit("@", 1)[-1]
    host, _, port = host.partition(":")
    if host[:4].lower() == "www.":
        host = host[4:]
    spoken = f" {w['dot']} ".join(p for p in host.split(".") if p)
    if spoken and port.isdigit():
        spoken += f" {w['port']} {port}"
    return spoken


def _split_trail(token: str) -> tuple[str, str]:
    """Punctuation at the end is not part of the address; parentheses that balance inside it (Wikipedia) are."""
    core = token.rstrip(_URL_TRAIL)
    tail = token[len(core):]
    while tail[:1] == ")" and core.count("(") > core.count(")"):
        core, tail = core + ")", tail[1:]
    return core, tail


def _url_sub(m: re.Match[str], w: dict[str, str]) -> str:
    core, tail = _split_trail(m.group(0))
    rest = core.split("://", 1)[1] if "://" in core else core
    if core[:5].lower() == "file:":
        parts = [p for p in rest.split("/") if p]
        return (_name_words(parts[-1], w) if parts else "") + tail
    return _host_words(_HOST_END.split(rest, maxsplit=1)[0], w) + tail


def _domain_sub(m: re.Match[str], w: dict[str, str]) -> str:
    core, tail = _split_trail(m.group(0))
    return _host_words(_HOST_END.split(core, maxsplit=1)[0], w) + tail


def _email_sub(m: re.Match[str], w: dict[str, str]) -> str:
    local = f" {w['dot']} ".join(p for p in m.group(1).split(".") if p)
    return f"{local} {w['at']} {_host_words(m.group(2), w)}"


def _path_sub(m: re.Match[str], w: dict[str, str]) -> str:
    """Path in prose → last component. Without a leading / only if it ends in a file name
    (otherwise "und/oder" and "km/h" would be paths)."""
    token = m.group(0)
    core = token.rstrip(".,;:!?")
    tail = token[len(core):]
    if not core:
        return token
    rooted = core[0] in "/~." or core[1:3] == ":\\"
    parts = [p for p in _PATH_SPLIT.split(core) if p and p not in (".", "..", "~")]
    if not parts:
        return token
    last = parts[-1]
    if not _HAS_LETTER.search(last) or (not rooted and not _is_file_name(last)):
        return token
    return _name_words(last, w) + tail


def _file_sub(m: re.Match[str], w: dict[str, str]) -> str:
    token = m.group(0)
    return _name_words(token, w) if _is_file_name(token) else token


def _chain_words(chain: str) -> str:
    """self.model.generate → "self model generate"."""
    return " ".join(_ident_words(p) for p in chain.split(".") if p)


def _code_token(token: str, w: dict[str, str]) -> str:
    """One word from inline code: flag, path, file, identifier; everything else stays as it is."""
    m = _CODE_FLAG.fullmatch(token)
    if m:                                                         # --force → force, --model=opus → model opus
        name = _ident_words(m.group(1))
        return f"{name} {_code_token(m.group(2), w)}" if m.group(2) else name
    core = token.strip("\"'<>,;:!?*")
    if not core:
        return token
    name, eq, value = core.partition("=")
    if eq and value and value[0] not in "=>" and _CODE_IDENT.fullmatch(name):
        # NODE_ENV=production → "NODE ENV = production", _symbols turns the "=" into "gleich"
        return f"{_code_token(name, w)} = {_code_token(value, w)}"
    if "/" in core or "\\" in core:                               # src/app.py → app Punkt py
        parts = [p for p in _PATH_SPLIT.split(core) if p and p not in (".", "..", "~")]
        if parts and _HAS_LETTER.search(parts[-1]):
            return _name_words(parts[-1], w)
        return token
    if core[0] == "." and _HAS_LETTER.search(core):               # .env, .gitignore
        return _name_words(core, w)
    if _is_file_name(core):
        return _name_words(core, w)
    if _CODE_CHAIN.fullmatch(core):
        return _chain_words(core)
    if _CODE_IDENT.fullmatch(core) and _HAS_LETTER.search(core):
        return _ident_words(core)
    return _SNAKE.sub(" ", token) if "_" in token else token     # $MY_VAR → "$MY VAR": never an underscore


def _code_words(code: str, w: dict[str, str]) -> str:
    """Content of an inline code span (`…`), word by word."""
    code = code.strip()
    if not code:
        return ""
    if "://" in code or "www." in code:
        code = _URL.sub(lambda m: _url_sub(m, w), code)
    if "@" in code:
        code = _EMAIL.sub(lambda m: _email_sub(m, w), code)
    if ":" in code:
        code = _HOST_PORT.sub(lambda m: _host_words(m.group(0), w), code)
    # Nobody reads the brackets aloud: useState() → "use State", console.log("hi") → "console log hi".
    if "(" in code:
        code = _CHAIN_CALL.sub(lambda m: _chain_words(m.group(1)), code)
    code = _CODE_BRACKETS.sub(" ", code)
    return " ".join(_code_token(t, w) for t in code.split())


# ---------------------------------------------------------------------------------------------------------------
# Lines, HTML, Markdown within the sentence, symbols
# ---------------------------------------------------------------------------------------------------------------

def _is_table_row(s: str) -> bool:
    """Separator row (|---|:--:|) or at least two free-standing column bars ("| a | b |", "| a | b", "a | b | c").
    Bars in inline code do not count; "|V| − 1 Durchläufe" and "a || b" are text."""
    if _TABLE_SEP.fullmatch(s):
        return True
    if "`" in s:
        s = _INLINE_CODE.sub("", s)
    return len(_CELL_PIPE.findall(s)) >= 2


def _strip_line(line: str) -> tuple[str | None, bool]:
    """Remove Markdown at the start of the line. Returns (text, structuring); None for lines that are dropped
    entirely (tables, horizontal rules, a list marker without text). Headings and list items are structuring."""
    s = line.strip()
    if not s:
        return "", False
    if _HR.fullmatch(s) or ("|" in s and _is_table_row(s)):
        return None, False
    m = _QUOTE.match(s)
    if m:
        s = s[m.end():]
        if not s:
            return "", False
    m = _HEADING.match(s)
    if m:
        return _HEADING_TAIL.sub("", s[m.end():]), True
    if _BOLD_LINE.fullmatch(s):
        return s, True
    if _ORPHAN_MARKER.fullmatch(s):
        return None, False
    m = _BULLET.match(s)
    if m and not (s[0].isdigit() and _MONTH_AFTER.match(s)):       # "14. November …" is not a list item
        return s[m.end():], True
    return s, False


def _join_lines(text: str) -> str:
    """Remove line-based Markdown and join the lines into one flow of sentences. Headings, list items and
    paragraphs without punctuation of their own get a period after them, so that the voice pauses there."""
    if "\n" not in text and "\r" not in text:
        return _strip_line(text)[0] or ""
    texts: list[str] = []
    prev_struct = gap = False
    for raw in text.splitlines():
        s, struct = _strip_line(raw)
        if not s:
            gap = True
            continue
        if texts and (gap or struct or prev_struct) and not _TERMINAL.search(texts[-1]):
            texts[-1] += "."
        texts.append(s)
        prev_struct, gap = struct, False
    return " ".join(texts)


def _tag_sub(m: re.Match[str]) -> str:
    return "\n" if m.group(1).lower() in _BLOCK_TAG_NAMES else ""


def _html(text: str) -> str:
    """Remove HTML tags but keep their text; remove comments, scripts and <laughs> stage directions entirely."""
    if "<!--" in text:
        text = _COMMENT.sub(" ", text)
    text = _SCRIPT.sub(" ", text)
    text = _AUTOLINK.sub(r"\1", text)
    text = _STAGE_TAG.sub(" ", text)
    return _TAG.sub(_tag_sub, text)


def _prose(text: str, w: dict[str, str]) -> str:
    """Prose outside of inline code: addresses, paths, files, stage directions, emphasis, leftover characters."""
    if not text or text.isspace():
        return text
    if "://" in text or "www." in text or "WWW." in text:
        text = _URL.sub(lambda m: _url_sub(m, w), text)
    if "@" in text:
        text = _EMAIL.sub(lambda m: _email_sub(m, w), text)
    if "." in text:
        text = _DOMAIN.sub(lambda m: _domain_sub(m, w), text)
    if ":" in text:
        text = _HOST_PORT.sub(lambda m: _host_words(m.group(0), w), text)
    if "/" in text or "\\" in text:
        text = _PATH.sub(lambda m: _path_sub(m, w), text)
    if "(" in text:
        text = _CHAIN_CALL.sub(lambda m: _chain_words(m.group(1)), text)
        if "()" in text:
            text = _CALL.sub(lambda m: _chain_words(m.group(1)), text)
    if "." in text:
        text = _FILE.sub(lambda m: _file_sub(m, w), text)
        text = _DOTFILE.sub(lambda m: _name_words(m.group(0), w), text)
    if "--" in text:
        text = _PROSE_FLAG.sub(lambda m: _ident_words(m.group(1)), text)
    if "(" in text or "*" in text or "_" in text:
        text = _STAGE.sub(" ", text)
        if "*" in text or "_" in text:
            text = _STAGE_ALONE.sub(" ", text)
    if "[" in text:
        text = _BRACKETS.sub(" ", text)
    if "\\" in text:
        text = _ESCAPE.sub("", text)
    if "*" in text:
        text = _MULT.sub(" × ", text)                             # 3 * 4, n*m → "3 mal 4", "n mal m"
        text = _MULT_SPACED.sub(" × ", text)                      # a * b → "a mal b"
        text = _BOLD_STAR.sub(r"\1", text)
        text = _EM_STAR.sub(r"\1", text)
        text = text.replace("*", "")
    if "_" in text:
        text = _BOLD_UNDER.sub(r"\1", text)
        text = _EM_UNDER.sub(r"\1", text)
        text = _SNAKE.sub(" ", text).replace("_", "")             # snake_case → snake case
    if "~~" in text:
        text = _STRIKE.sub(r"\1", text).replace("~~", "")
    if "`" in text:
        text = text.replace("`", "")
    if "#" in text:
        text = _SHARP.sub(r"\1 Sharp", text)
        text = _HASH_NUM.sub(w["number"] + " ", text)            # PR #42 → PR Nummer 42
        text = text.replace("#", "")
    if "++" in text:
        text = _CPP.sub(r"\1 plus plus", text)
    return text


def _inline(text: str, w: dict[str, str]) -> str:
    """Split text into prose and inline code and handle each on its own."""
    if "`" not in text:
        return _prose(text, w)
    out: list[str] = []
    pos = 0
    for m in _INLINE_CODE.finditer(text):
        out.append(_prose(text[pos:m.start()], w))
        out.append(_code_words(m.group(2), w))
        pos = m.end()
    out.append(_prose(text[pos:], w))
    return "".join(out)


def _symbols(text: str, w: dict[str, str]) -> str:
    """Characters a voice cannot read become words; emojis and pictographs are dropped."""
    text = _SYMBOL.sub(lambda m: f" {w[_SYMBOL_KEY[m.group(0)]]} ", text)
    if "*" in text:                                               # by now only possible in code: `3 * 4`
        text = _MULT.sub(f" {w['times']} ", text)
    if "~" in text:
        text = _APPROX.sub(w["about"] + " ", text)
    if "=" in text:
        text = _EQUALS.sub(w["equals"], text)
    if "<" in text:
        text = _LESS.sub(w["lt"], text)
    if ">" in text:
        text = _GREATER.sub(w["gt"], text)
    if "-" in text or "–" in text or "—" in text:
        text = _DASH.sub(", ", text)
    if "|" in text:
        text = _ABS.sub(r"\1", text)
        text = _PIPE.sub(", ", text)
    if "•" in text or "·" in text:
        text = _SEPARATOR.sub(", ", text)
    if "…" in text:
        text = text.replace("…", "...")
    if "‼" in text or "⁉" in text:
        text = text.replace("‼", "!").replace("⁉", "?!")
    if ":" in text or ";" in text:
        text = _SMILEY.sub(" ", text)
    return _EMOJI.sub(" ", text)


def _dots(m: re.Match[str]) -> str:
    return "..." if m.group(0).count(".") >= 3 else "."


def _cleanup(text: str) -> str:
    """Tidy up the whitespace and punctuation left over after the removals."""
    text = _WS.sub(" ", text)
    text = _EMPTY_BRACKETS.sub(" ", text)
    text = _SPACE_BEFORE_PUNCT.sub("", text)
    text = _DUP_PUNCT.sub(r"\1", text)
    text = _PUNCT_BEFORE_END.sub(r"\1", text)
    text = _DOTS.sub(_dots, text)
    text = _LEADING.sub("", text)
    text = _TRAILING.sub("", text)
    text = _WS.sub(" ", text).strip()
    return text if _HAS_WORD.search(text) else ""


# ---------------------------------------------------------------------------------------------------------------
# Public
# ---------------------------------------------------------------------------------------------------------------

def speakable(sentence: str, lang: str) -> str:
    """Makes a sentence of the reply speakable (``lang``: 'de' or 'en'). Empty if nothing speakable is left.

    Numbers, dates and units stay unchanged (the normalization spells them out).
    """
    if not sentence or sentence.isspace():
        return ""
    w = _words_for(lang)
    text = sentence
    if "```" in text or "~~~" in text:                            # safety net in case the stream filter is missing
        fence = CodeFenceFilter()
        text = fence.feed(text) + fence.flush()
    if "<" in text:
        text = _html(text)
    if "&" in text and ";" in text:
        text = _ENTITY.sub(lambda m: html.unescape(m.group(0)), text)
    text = _join_lines(text)
    if "](" in text or "][" in text:
        text = _IMAGE.sub(" ", text)
        text = _LINK.sub(r"\1", text)
        text = _REF_LINK.sub(r"\1", text)
    if "::" in text:
        text = _SCOPE.sub(" ", text)                              # Vec::new() → "Vec new", not "Vec:new"
    text = _inline(text, w)
    text = _symbols(text, w)
    return _cleanup(text)
