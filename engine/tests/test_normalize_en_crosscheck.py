"""Cross-check for argus_voice.normalize_en, derived independently of the builder's tests.

Sources of the cases: the module's specification (numbers, years, amounts, dates, times, ranges, units, abbreviations,
signs, fractions, powers) and the tests of the predecessor ``agent-voice`` (German normalization, English mode,
sentence splitter, speakable), carried over into English by meaning. Where the predecessor left digits in place, the
specification applies: everything is spelled out.

Some of the cases check the interplay in the chain ``speakable`` -> ``normalize_en``: ``speakable`` already turns
" = " into " equals " before the normalization sees the sentence.
"""
import re
import time

import pytest

from argus_voice.normalize_en import normalize_en

# ------------------------------------------------------------------------------------------------ Years
YEARS = [
    # List of years: the comma and "and" carry the year context forward
    ("We shipped in 2023, 2024 and 2025.",
     "We shipped in twenty twenty-three, twenty twenty-four and twenty twenty-five."),
    ("in 2020 or 2021", "in twenty twenty or twenty twenty-one"),
    # "as of 2025" is a typical phrase in answers
    ("As of 2025, it works.", "As of twenty twenty-five, it works."),
    ("by the end of 2026", "by the end of twenty twenty-six"),
    # After the comma a quantity, not a year
    ("In 2023, 1500 people came.", "In twenty twenty-three, one thousand five hundred people came."),
    # Thousands comma: never a year
    ("We have 2,026 users.", "We have two thousand twenty-six users."),
    ("1984 by George Orwell", "nineteen eighty-four by George Orwell"),
    ("2000 people came.", "two thousand people came."),
    ("in 1800", "in eighteen hundred"),
    ("1990–95", "nineteen ninety to ninety-five"),
]

# ------------------------------------------------------------------------------------------------ Numbers
NUMBERS = [
    # Predecessor's sentence splitter: number at the end of a sentence
    ("Multiply it by 17. That gives 510.", "Multiply it by seventeen. That gives five hundred ten."),
    ("That is 3,000 euros.", "That is three thousand euros."),
    ("1,000,000", "one million"),
    ("12,345,678", "twelve million three hundred forty-five thousand six hundred seventy-eight"),
    ("-0.5", "minus zero point five"),
    ("It takes 1 hour.", "It takes one hour."),
    ("1 million inhabitants", "one million inhabitants"),
    # ZIP codes and area codes are read digit by digit (predecessor: "PLZ 52062")
    ("ZIP code 90210", "ZIP code nine zero two one zero"),
    ("Dial area code 415 first.", "Dial area code four one five first."),
]

# ------------------------------------------------------------------------------------------------ Money, percent
MONEY = [
    ("It costs $9.99/month.", "It costs nine dollars and ninety-nine cents per month."),
    ("$0.01", "one cent"),
    ("£0.01", "one penny"),
    ("€2.50", "two euros and fifty cents"),
    ("$1.2B", "one point two billion dollars"),
    ("I'd budget about $50–$100.", "I'd budget about fifty to one hundred dollars."),
    ("19.99 USD", "nineteen dollars and ninety-nine cents"),
    ("2.5 billion euros", "two point five billion euros"),
    ("2 ‰", "two per mille"),
]

# ------------------------------------------------------------------------------------------------ Signs
SIGNS = [
    ("+/- 5%", "plus or minus five percent"),  # ASCII form of ±, also with a space
    ("−3", "minus three"),  # real minus sign
    ("UTC-5", "UTC minus five"),  # time zone: the sign counts
    ("UTC+1", "UTC plus one"),
    ("between -10 and 10", "between minus ten and ten"),
    ("C++17 is out.", "C++ seventeen is out."),  # "++" is not a sign
]

# ------------------------------------------------------------------------------------------------ Dates
DATES = [
    ("Tuesday, November 17, 2026", "Tuesday, November seventeenth, twenty twenty-six"),
    ("Sept. 1, 2026", "September first, twenty twenty-six"),
    ("1 January 2027", "January first, twenty twenty-seven"),
    ("11/14/26", "November fourteenth, twenty twenty-six"),
    ("11-14-2026", "November fourteenth, twenty twenty-six"),  # American with hyphens
    ("since 02/01/1999", "since February first, nineteen ninety-nine"),
    # Predecessor: "vom 14.11. bis 16.11.2026"
    ("from 11/14 to 11/16/2026", "from November fourteenth to November sixteenth, twenty twenty-six"),
    # Day ranges within one month
    ("The conference runs Nov 14–16, 2026.",
     "The conference runs November fourteenth to sixteenth, twenty twenty-six."),
    ("14–16 Nov", "November fourteenth to sixteenth"),
    ("Your meeting is on Monday, Nov. 17 at 3:30 PM.",
     "Your meeting is on Monday, November seventeenth at three thirty PM."),
]

# ------------------------------------------------------------------------------------------------ Times of day
TIMES = [
    ("We start at 7:30 a.m.", "We start at seven thirty AM."),
    ("07:05", "seven oh five"),
    ("12:30 AM", "twelve thirty AM"),
    ("1:05 PM", "one oh five PM"),
    ("10–12 a.m.", "ten to twelve AM."),
    # Range between two times with AM/PM: the dash means "to"
    ("Open 9am-5pm.", "Open nine AM to five PM."),
    ("Office hours: 9 AM - 5 PM", "Office hours: nine AM to five PM"),
    ("9:30am-5pm", "nine thirty AM to five PM"),
    ("9am-5:30pm", "nine AM to five thirty PM"),
    # ... but a punctuation dash after a time stays one
    ("Meet at 9 AM - two of us will be there.", "Meet at nine AM - two of us will be there."),
]

# ------------------------------------------------------------------------------------------------ Units
UNITS = [
    ("-40°F", "minus forty degrees Fahrenheit"),
    ("1 ms", "one millisecond"),
    ("1 GB", "one gigabyte"),
    ("1 mph", "one mile per hour"),
    ("1 V", "one volt"),
    ("1 kHz", "one kilohertz"),
    ("0.5 km", "zero point five kilometers"),
    ("3 m³", "three cubic meters"),
    ("5 V supply", "five volts supply"),
    ("The CPU runs at 3.2GHz.", "The CPU runs at three point two gigahertz."),
    ("It took 1 min 5 s.", "It took one minute five seconds."),
    ("The timeout is 20s.", "The timeout is twenty seconds."),
    ("9.81 m/s²", "nine point eight one meters per second squared"),
    ("9.81 m/s^2", "nine point eight one meters per second squared"),
    # Unit after a power of ten
    ("3 × 10^8 m/s", "three times ten to the power of eight meters per second"),
    ("10^-3 m", "ten to the power of minus three meters"),
]

# ------------------------------------------------------------------------------------------------ Versions
VERSIONS = [
    ("macOS 15.1", "macOS fifteen point one"),
    ("iOS 18.2.1", "iOS eighteen point two point one"),
    ("Claude 3.5 Sonnet", "Claude three point five Sonnet"),
    ("Version 2.0.1", "Version two point zero point one"),
    ("The value is 3.12.", "The value is three point one two."),  # without a product word, a decimal number
    # Predecessor's English mode (the digits stayed there)
    ("In the 1990s we had 17% and Python 3.12.",
     "In the nineteen nineties we had seventeen percent and Python three point twelve."),
]

# ------------------------------------------------------------------------------------------------ Abbreviations
ABBREVIATIONS = [
    ("Mr. and Mrs. Smith", "mister and missus Smith"),
    ("Dr. and Mrs. Jones", "doctor and missus Jones"),
    # Predecessor's sentence splitter
    ("Mr. Smith said e.g. the README is fine.", "mister Smith said for example the README is fine."),
    ("We bought fruit (apples, pears, etc.) and left.", "We bought fruit (apples, pears, et cetera) and left."),
    ("e.g., this", "for example, this"),
    # Streets after a name stay streets
    ("Elm Dr. and Oak St.", "Elm Drive and Oak Street."),
]

# ------------------------------------------------------------------------------------------------ Math
MATH = [
    # Predecessor: "n+1 und n-1", "n/2 Schritte", "x^2 + 2x", "f(x) = 2x + 1", "Nimm das 2x täglich.", "√2"
    ("n+1 and n-1", "n plus one and n minus one"),
    ("n/2 steps", "n over two steps"),
    ("x^2 + 2x", "x squared plus two x"),
    ("f(x) = 2x + 1", "f(x) equals two x plus one"),
    ("3x^2 - 2x", "three x squared minus two x"),
    ("Take it 2x daily.", "Take it two times daily."),
    ("√2 is irrational.", "the square root of two is irrational."),
    ("O(2^n)", "O(two to the power of n)"),
    ("10^(-3)", "ten to the power of minus three"),
    ("6.022 × 10^23", "six point zero two two times ten to the power of twenty-three"),
    ("3×10^8", "three times ten to the power of eight"),  # not a dimension ("by")
    # Arithmetic instead of a fraction
    ("10/2 = 5", "ten over two equals five"),
    # This is how "10 - 3 = 7" comes out of speakable: "=" is already "equals"
    ("10 - 3 equals 7", "ten minus three equals seven"),
    ("7/12 of the pie", "seven twelfths of the pie"),
    ("9/10 dentists", "nine out of ten dentists"),
    ("1/4", "one quarter"),
    ("x² - 1", "x squared minus one"),
    ("2^10 - 1", "two to the power of ten minus one"),
    ("f(n-1) + f(n-2)", "f(n minus one) plus f(n minus two)"),
]

# ------------------------------------------------------------------------------------------------ Ranges with magnitude
RANGES = [
    ("Salaries are 50k-60k.", "Salaries are fifty to sixty thousand."),
    ("500k–2M users", "five hundred thousand to two million users"),
    ("LLM inference got 10x-20x faster.", "LLM inference got ten to twenty times faster."),
    ("May 5-10 is booked.", "May fifth to tenth is booked."),
]

# ------------------------------------------------------------------------------------------------ Guards
# Cases that one of the new rules could wrongly match; they must stay as they were before.
GUARDS = [
    ("Take it 2x/day.", "Take it two times per day."),  # "x" before "/" is "times", not an unknown
    ("Zip 10 files into one archive.", "Zip ten files into one archive."),  # the verb, not a ZIP code
    ("The range 5 - 10 equals the default.", "The range five to ten equals the default."),  # "equals" in prose
    ("Grade: a - 5 points off.", "Grade: a - five points off."),  # article, not a variable
    ("Nov 1 - 3 PM works for me.", "November first - three PM works for me."),  # hour, not a day range
    ("They won 4-3 Sept 5.", "They won four to three September fifth."),  # score before the date
    ("GPT-4 and COVID-19", "GPT four and COVID nineteen"),  # names, not a minus
    ("Call 1-800-555-0199 today.", "Call one, eight hundred, five five five, zero one nine nine today."),
    ("The 5-4 decision", "The five to four decision"),
    ("x=5 and 1+1=2", "x equals five and one plus one equals two"),
]

EXACT = (YEARS + NUMBERS + MONEY + SIGNS + DATES + TIMES + UNITS + VERSIONS + ABBREVIATIONS + MATH + RANGES
         + GUARDS)


@pytest.mark.parametrize("text, expected", EXACT)
def test_crosscheck_exact(text, expected):
    assert normalize_en(text) == expected


# ------------------------------------------------------------------------------------------------ Unchanged
UNCHANGED = [
    "Hello, I am a robot.",  # predecessor: English sentence in German mode
    "Plan B and vitamin C",
    "O(n log n)",
    "The letter m and the s stay.",  # units only after numbers (predecessor: "Der Buchstabe m und das s")
    "Henry V. was king.",
    "The e-mail is here.",
    "Is it TCP/IP?",
    "Wait... what?",
    "Yes. No. Maybe.",
    "Go to the U.K.",
    "Run it from ~/dev.",
    "I/O and N/A",
    "A/B testing works.",
    "The √ symbol means root.",
]


@pytest.mark.parametrize("text", UNCHANGED)
def test_crosscheck_unchanged(text):
    assert normalize_en(text) == text


# ------------------------------------------------------------------------------------------------ Properties
def test_crosscheck_no_digits_or_carets_remain():
    for text, _ in EXACT:
        out = normalize_en(text)
        assert re.search(r"\d|\^", out) is None, f"{text!r} -> {out!r}"


def test_crosscheck_idempotent():
    for text, _ in EXACT:
        once = normalize_en(text)
        assert normalize_en(once) == once, f"{text!r} -> {once!r} -> {normalize_en(once)!r}"


@pytest.mark.parametrize("text", ["^", "^(", "10^(", "2^", "x^-", "√", "√√2", "n-", "-n", "n/", "/2", "UTC-",
                                  "9am-", "-5pm", "Nov 14–", "14– Nov", "11-14-", "+/-", "+/- ", "C++", "Mr. and",
                                  "1e-", "2x+", "=2x", "x^2 -", "ZIP code", "area code"])
def test_crosscheck_never_raises(text):
    out = normalize_en(text)
    assert isinstance(out, str)
    assert re.search(r"\d", out) is None


def test_crosscheck_fast():
    texts = [text for text, _ in EXACT] * 5
    start = time.perf_counter()
    for text in texts:
        normalize_en(text)
    mean = (time.perf_counter() - start) / len(texts)
    assert mean < 0.001, f"{mean * 1e3:.2f} ms per sentence"
