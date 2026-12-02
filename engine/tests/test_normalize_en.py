"""Tests für agent_voice2.normalize_en: englische Sätze so ausschreiben, wie ein Amerikaner sie vorliest."""
import re
import time

import pytest

from agent_voice2.normalize_en import cardinal, digits, normalize_en, ordinal, year


# ------------------------------------------------------------------------------------------------ Zahlwörter
@pytest.mark.parametrize("n, expected", [
    (0, "zero"), (7, "seven"), (13, "thirteen"), (21, "twenty-one"), (99, "ninety-nine"),
    (100, "one hundred"), (110, "one hundred ten"),  # amerikanisch: kein „and“
    (1001, "one thousand one"), (3000, "three thousand"),
    (1_250_000, "one million two hundred fifty thousand"),
    (2_000_000_000, "two billion"), (-7, "minus seven"),
])
def test_cardinal(n, expected):
    assert cardinal(n) == expected


@pytest.mark.parametrize("n, expected", [
    (1, "first"), (2, "second"), (3, "third"), (5, "fifth"), (8, "eighth"), (9, "ninth"), (12, "twelfth"),
    (14, "fourteenth"), (20, "twentieth"), (21, "twenty-first"), (100, "one hundredth"), (101, "one hundred first"),
])
def test_ordinal(n, expected):
    assert ordinal(n) == expected


@pytest.mark.parametrize("n, expected", [
    (2026, "twenty twenty-six"), (1999, "nineteen ninety-nine"), (2000, "two thousand"),
    (2005, "two thousand five"), (2010, "twenty ten"), (1900, "nineteen hundred"), (1905, "nineteen oh five"),
    (1100, "eleven hundred"), (1066, "ten sixty-six"),
])
def test_year(n, expected):
    assert year(n) == expected


def test_digits():
    assert digits("0241") == "zero two four one"
    assert digits("4-5") == "four five"


# ------------------------------------------------------------------------------------------------ Ganze Sätze, exakt
NUMBERS = [
    ("3,000", "three thousand"),
    ("1,250,000", "one million two hundred fifty thousand"),
    ("port 3000", "port three thousand"),
    ("Run it on port 8080.", "Run it on port eighty eighty."),
    ("1.25", "one point two five"),
    ("0.5", "zero point five"),
    (".5", "point five"),
    ("1,234.56", "one thousand two hundred thirty-four point five six"),
    ("12345", "twelve thousand three hundred forty-five"),
    ("007", "zero zero seven"),
    ("ID 1234567", "ID one two three four five six seven"),  # lange Zahl ohne Kommas: Kennung
    ("You have 1 new message.", "You have one new message."),
    ("Batch size 32, learning rate 0.001.", "Batch size thirty-two, learning rate zero point zero zero one."),
]

YEARS = [
    ("in 2026", "in twenty twenty-six"),
    ("2026", "twenty twenty-six"),
    ("1999", "nineteen ninety-nine"),
    ("2000", "two thousand"),
    ("2005", "two thousand five"),
    ("It shipped in 2005.", "It shipped in two thousand five."),
    ("since 1999", "since nineteen ninety-nine"),
    ("From 2020 to 2024 it grew.", "From twenty twenty to twenty twenty-four it grew."),
    ("Between 2020 and 2024 it grew.", "Between twenty twenty and twenty twenty-four it grew."),
    ("the 2026 release", "the twenty twenty-six release"),
    ("the 2000 users", "the two thousand users"),
    ("in 2048 dimensions", "in two thousand forty-eight dimensions"),
    ("1999 was wild.", "nineteen ninety-nine was wild."),
    ("Smith et al. (2023)", "Smith et al. (twenty twenty-three)"),
    ("1066 AD", "ten sixty-six AD"),
    ("In Q4 2025, revenue grew.", "In Q four twenty twenty-five, revenue grew."),
    ("the summer of 1969", "the summer of nineteen sixty-nine"),
    ("© 2026 Acme", "copyright twenty twenty-six Acme"),
]

MONEY = [
    ("$20", "twenty dollars"),
    ("$1", "one dollar"),
    ("$1,250.50", "one thousand two hundred fifty dollars and fifty cents"),
    ("€3,000", "three thousand euros"),
    ("0.99 €", "ninety-nine cents"),
    ("€0.99", "ninety-nine cents"),
    ("€1.00", "one euro"),
    ("£5", "five pounds"),
    ("£0.50", "fifty pence"),
    ("£1.01", "one pound and one penny"),
    ("¥500", "five hundred yen"),
    ("5 USD", "five dollars"),
    ("50¢", "fifty cents"),
    ("$2.5M", "two point five million dollars"),
    ("$3k", "three thousand dollars"),
    ("€5 million", "five million euros"),
    ("-$5", "minus five dollars"),
    ("$5-10", "five to ten dollars"),
    ("$5-$10", "five to ten dollars"),
    ("$1.50-$2.00", "one dollar and fifty cents to two dollars"),
    ("It costs $3,250 or €15.50.",
     "It costs three thousand two hundred fifty dollars or fifteen euros and fifty cents."),
    ("Only 1 € left.", "Only one euro left."),
    ("It's $10/month.", "It's ten dollars per month."),
    ("£1.5m", "one point five million pounds"),
    ("$0", "zero dollars"),
]

PERCENT = [
    ("17%", "seventeen percent"),
    ("3.5%", "three point five percent"),
    ("50 %", "fifty percent"),
    ("10-20%", "ten to twenty percent"),
    ("+5%", "plus five percent"),
    (">90% of tests", "more than ninety percent of tests"),
    ("We need ≥ 80% coverage.", "We need at least eighty percent coverage."),
]

DATES = [
    ("2026-11-14", "November fourteenth, twenty twenty-six"),
    ("Nov 14, 2026", "November fourteenth, twenty twenty-six"),
    ("14 Nov 2026", "November fourteenth, twenty twenty-six"),
    ("11/14/2026", "November fourteenth, twenty twenty-six"),
    ("14/11/2026", "November fourteenth, twenty twenty-six"),  # Tag > 12: europäische Reihenfolge
    ("On 14.11.2026 we launch.", "On November fourteenth, twenty twenty-six we launch."),
    ("Released 2026-11-17.", "Released November seventeenth, twenty twenty-six."),
    ("Version 2.0 shipped on March 3rd, 2025.", "Version two point zero shipped on March third, twenty twenty-five."),
    ("Ship it by Nov. 20.", "Ship it by November twentieth."),
    ("in March 2026", "in March twenty twenty-six"),
    ("The meeting is on 3/15.", "The meeting is on March fifteenth."),
    ("The 1st of May 2026 is a Friday.", "The first of May twenty twenty-six is a Friday."),
    ("2026-11-14T18:57:00Z", "November fourteenth, twenty twenty-six at eighteen fifty-seven UTC"),
]

TIMES = [
    ("6:57 PM", "six fifty-seven PM"),
    ("18:57", "eighteen fifty-seven"),
    ("18:00", "eighteen hundred"),
    ("9:05", "nine oh five"),
    ("12:00", "twelve o'clock"),
    ("9:00 AM", "nine AM"),
    ("6pm", "six PM"),
    ("We meet at 9 a.m.", "We meet at nine AM."),
    ("We meet at 9-11 a.m. tomorrow.", "We meet at nine to eleven AM tomorrow."),
    ("at 00:00", "at midnight"),
    ("10:15:30", "ten fifteen and thirty seconds"),
    ("The meeting is at 2:30 PM.", "The meeting is at two thirty PM."),
    ("The ratio is 16:9.", "The ratio is sixteen to nine."),
]

ORDINALS = [
    ("1st, 2nd, 3rd, 14th", "first, second, third, fourteenth"),
    ("the 21st attempt", "the twenty-first attempt"),
    ("his 101st game", "his one hundred first game"),
    ("the 112th time", "the one hundred twelfth time"),
]

RANGES = [
    ("3-5", "three to five"),
    ("3–5 days", "three to five days"),
    ("It is 5-10 times faster, roughly 2x.", "It is five to ten times faster, roughly two times."),
    ("2020–2024", "twenty twenty to twenty twenty-four"),
    ("the 2026-27 season", "the twenty twenty-six to twenty-seven season"),
    ("see lines 120-145", "see lines one hundred twenty to one hundred forty-five"),
    ("10 - 3 = 7", "ten minus three equals seven"),
    ("20 °C – 25 °C", "twenty degrees Celsius to twenty-five degrees Celsius"),
    ("Score: 3:1 for us.", "Score: three to one for us."),
    ("a 50-50 chance", "a fifty-fifty chance"),
    ("10+ years", "ten plus years"),
    ("1,000+ users", "one thousand plus users"),
]

VERSIONS_AND_NETWORK = [
    ("v2.1.4", "version two point one point four"),
    ("The release is version v2.1.4.", "The release is version two point one point four."),
    ("v2.1.4 vs. v2.2.0", "version two point one point four versus version two point two point zero"),
    ("Python 3.12 is out.", "Python three point twelve is out."),
    ("Ubuntu 24.04", "Ubuntu twenty-four point oh four"),
    ("Install 1.2.3 first.", "Install one point two point three first."),
    ("Connect to 192.168.1.1 now.", "Connect to one ninety-two dot one sixty-eight dot one dot one now."),
    ("It runs on localhost:3000.", "It runs on localhost port three thousand."),
    ("The server returned a 404 error.", "The server returned a four oh four error."),
    ("HTTP 500", "HTTP five hundred"),
]

PHONES = [
    ("(555) 123-4567", "five five five, one two three, four five six seven"),
    ("555-123-4567", "five five five, one two three, four five six seven"),
    ("+1 415 555 0132", "plus one, four one five, five five five, zero one three two"),
    ("Call 1-800-555-0199 today.", "Call one, eight hundred, five five five, zero one nine nine today."),
    ("+49 241 123456", "plus four nine, two four one, one two three four five six"),
    ("0241 123456", "zero two four one, one two three four five six"),
    ("Call me at 555-0123.", "Call me at five five five, zero one two three."),
    ("lines 100-1000", "lines one hundred to one thousand"),  # kein Telefon-Wort: Bereich
]

UNITS = [
    ("100 km/h", "one hundred kilometers per hour"),
    ("km/h", "kilometers per hour"),
    ("1 second", "one second"),
    ("1 s", "one second"),
    ("1.5 seconds", "one point five seconds"),
    ("It took 300ms, about 0.3 s, sometimes 1.5s.",
     "It took three hundred milliseconds, about zero point three seconds, sometimes one point five seconds."),
    ("The file is 2.5 MB.", "The file is two point five megabytes."),
    ("16 GB of RAM", "sixteen gigabytes of RAM"),
    ("1 TB", "one terabyte"),
    ("21 °C", "twenty-one degrees Celsius"),
    ("-3 °C", "minus three degrees Celsius"),
    ("72°F", "seventy-two degrees Fahrenheit"),
    ("1 °C", "one degree Celsius"),
    ("a 90° angle", "a ninety degrees angle"),
    ("60 mph", "sixty miles per hour"),
    ("5 kg and 1 kg", "five kilograms and one kilogram"),
    ("6 ft", "six feet"),
    ("1 ft", "one foot"),
    ("2.4 GHz", "two point four gigahertz"),
    ("230 V", "two hundred thirty volts"),
    ("1 kW", "one kilowatt"),
    ("10 kWh", "ten kilowatt-hours"),
    ("50 m²", "fifty square meters"),
    ("5 min", "five minutes"),
    ("1 h", "one hour"),
    ("10 MB/s", "ten megabytes per second"),
    ("50 tokens/s", "fifty tokens per second"),
    ("It took 1h 30m.", "It took one hour thirty minutes."),
    ("5m 30s", "five minutes thirty seconds"),
    ("60fps", "sixty frames per second"),
    ("~200 ms", "about two hundred milliseconds"),
    ("5 cm", "five centimeters"),
    ("3 mm", "three millimeters"),
    ("3 km and 1 m", "three kilometers and one meter"),
    ("250 g", "two hundred fifty grams"),
    ("2 lb", "two pounds"),
    ("512 KB", "five hundred twelve kilobytes"),
    ("44.1 kHz", "forty-four point one kilohertz"),
    ("500 Hz", "five hundred hertz"),
    ("60 W", "sixty watts"),
    ("1 min", "one minute"),
    ("2 h", "two hours"),
    ("Light travels at 299,792 km/s.",
     "Light travels at two hundred ninety-nine thousand seven hundred ninety-two kilometers per second."),
]

ABBREVIATIONS = [
    ("e.g. the README, i.e. the docs, etc.", "for example the README, that is the docs, et cetera."),
    ("E.g. this one.", "For example this one."),
    ("apples, pears, etc. Then we go.", "apples, pears, et cetera. Then we go."),
    ("React vs. Vue", "React versus Vue"),
    ("React vs Vue", "React versus Vue"),
    ("approx. 5 km", "approximately five kilometers"),
    ("Ask Mr. Smith.", "Ask mister Smith."),
    ("Mrs. Smith and Dr. Jones", "missus Smith and doctor Jones"),
    ("No. 5", "number five"),
    ("See issue #42.", "See issue number forty-two."),
    ("Fig. 3", "figure three"),
    ("pp. 10-12", "pages ten to twelve"),
    ("St. Louis", "saint Louis"),
    ("I live on Main St.", "I live on Main Street."),
    ("Apple Inc. makes it.", "Apple Incorporated makes it."),
    ("w/ the team, w/o tests", "with the team, without tests"),
    ("a.k.a. Bob", "also known as Bob"),
]

SIGNS_AND_MATH = [
    ("+5", "plus five"),
    ("-3", "minus three"),
    ("±2", "plus or minus two"),
    ("The diff is +120 -45 lines.", "The diff is plus one hundred twenty minus forty-five lines."),
    ("if x > 3", "if x is greater than three"),
    ("5 < 7", "five is less than seven"),
    ("x = 5 and x + y = 15", "x equals five and x plus y equals fifteen"),
    ("1+1", "one plus one"),
    ("3 × 4", "three times four"),
    ("3 x 4", "three times four"),
    ("1920x1080", "nineteen twenty by ten eighty"),
    ("x^2", "x squared"),
    ("x²", "x squared"),
    ("n^3", "n cubed"),
    ("2^10", "two to the power of ten"),
    ("10^-3", "ten to the power of minus three"),
    ("It runs in O(n^2) time.", "It runs in O(n squared) time."),
    ("lr 1e-5", "lr one e minus five"),
]

FRACTIONS = [
    ("1/2", "one half"),
    ("3/4", "three quarters"),
    ("2/3 of the budget", "two thirds of the budget"),
    ("1/3", "one third"),
    ("5/8 inch", "five eighths inch"),
    ("3/2", "three halves"),
    ("Rated 8/10.", "Rated eight out of ten."),
    ("It's 24/7.", "It's twenty-four seven."),
    ("Rated 4.5/5.", "Rated four point five out of five."),
    ("Windows 10/11", "Windows ten or eleven"),
    ("½", "one half"),
    ("1½ cups", "one and a half cups"),
    ("1 1/2 hours", "one and a half hours"),
]

DECADES = [
    ("In the 1990s we had 17%.", "In the nineteen nineties we had seventeen percent."),
    ("the 80s", "the eighties"),
    ("'90s music", "nineties music"),
    ("the mid-90s", "the mid-nineties"),
    ("in my 30s", "in my thirties"),
    ("100s of files", "hundreds of files"),
    ("the 2000s", "the two thousands"),
]

IDENTIFIERS = [
    ("0x1F", "hex one F"),
    ("Commit a1b2c3d fixed it.", "Commit A one B two C three D fixed it."),
    ("The video is 1080p.", "The video is ten eighty p."),
    ("an M1 Pro", "an M one Pro"),
    ("H2O", "H two O"),
    ("GPT-4 and COVID-19", "GPT four and COVID nineteen"),
    ("4K video", "four K video"),
    ("3D printing", "three D printing"),
    ("The model has 7B parameters.", "The model has seven billion parameters."),
    ("About 1.5k users and 2M requests.", "About one point five thousand users and two million requests."),
]

EXACT = (NUMBERS + YEARS + MONEY + PERCENT + DATES + TIMES + ORDINALS + RANGES + VERSIONS_AND_NETWORK + PHONES
         + UNITS + ABBREVIATIONS + SIGNS_AND_MATH + FRACTIONS + DECADES + IDENTIFIERS)


@pytest.mark.parametrize("text, expected", EXACT)
def test_normalize_exact(text, expected):
    assert normalize_en(text) == expected


# ------------------------------------------------------------------------------------------------ Unverändert
UNCHANGED = [
    "",
    "Hello, how are you?",
    "I opened the pull request and restarted the build.",
    "The README says you have to run the setup first.",
    "Open it in VS Code.",
    "The U.S. team won.",
    "No. I don't think so.",
    "It's a three-way merge, and that's fine!",
    "  two   spaces stay  ",
    "Use the and/or operator.",
    "C++ and A+ are fine.",
    "The early bird catches the worm.",
]


@pytest.mark.parametrize("text", UNCHANGED)
def test_text_without_work_stays_identical(text):
    assert normalize_en(text) == text


# ------------------------------------------------------------------------------------------------ Eigenschaften
CORPUS = [text for text, _ in EXACT] + [
    "The server runs on port three thousand.",
    "Today is Tuesday, November 17, 2026, and it is 18:57.",
    "It uses about 1.2 GB of memory, roughly 8% of 16 GB.",
    "Call +1 (415) 555-0132 or +44 20 7946 0958.",
    "Temperatures range from -10 °C to 35 °C.",
    "Mac Studio with M2 Ultra, 192 GB RAM, 1 TB SSD.",
    "The UUID is 550e8400-e29b-41d4-a716-446655440000.",
    "In Q4 2025, revenue was $1.2B, up 12% from $1.07B.",
    "The tests took 2.3s and 14 of 15 passed.",
    "Set the timeout to 30s and retries to 3, then wait 1-2 min.",
    "١٢ apples",
    "12.",
    "1.2.3.4.5",
    "99:99:99",
    "3/0",
    "x^(2)",
    "$",
    "%",
    "+49",
    "-",
    "...",
]


def test_no_digits_remain():
    for text in CORPUS:
        out = normalize_en(text)
        assert re.search(r"\d", out) is None, f"{text!r} -> {out!r}"


def test_idempotent():
    for text in CORPUS:
        once = normalize_en(text)
        assert normalize_en(once) == once, f"{text!r} -> {once!r} -> {normalize_en(once)!r}"


@pytest.mark.parametrize("text", ["", " ", "\n", "€", "::", "(", "1/0", "0/0", "10^", "^2", "²", "1e", "$.", "#",
                                  "99999999999999999999", "+-", "~", "1,2,3", "1,000,00", "0x", "v", "Dr.", "a.m."])
def test_never_raises(text):
    out = normalize_en(text)
    assert isinstance(out, str)
    assert re.search(r"\d", out) is None


def test_mixed_sentence():
    out = normalize_en("On Nov 14, 2026 at 6:57 PM, Dr. Smith paid $1,250.50 (approx. 17% more) for 2.5 kg.")
    assert out == ("On November fourteenth, twenty twenty-six at six fifty-seven PM, doctor Smith paid one thousand "
                   "two hundred fifty dollars and fifty cents (approximately seventeen percent more) for two point "
                   "five kilograms.")


def test_fast_enough_for_streaming():
    # Läuft für jeden gestreamten Satz: im Mittel deutlich unter einer Millisekunde.
    texts = CORPUS * 5
    start = time.perf_counter()
    for text in texts:
        normalize_en(text)
    mean = (time.perf_counter() - start) / len(texts)
    assert mean < 0.001, f"{mean * 1e3:.2f} ms je Satz"
