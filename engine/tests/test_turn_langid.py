"""End-of-turn rules, stop commands and the language of each sentence: both languages at once, without a setting."""
import pytest

from argus_voice.langid import detect
from argus_voice.turn import TurnRules, decide, is_short_answer, is_stop_command, sounds_like_stop

R = TurnRules()


@pytest.mark.parametrize("text,want", [
    ("Ich habe den Pull Request geöffnet und den Build neu gestartet.", "de"),
    ("I opened the pull request and restarted the build.", "en"),
    ("Kannst du die Tests laufen lassen?", "de"),
    ("Can you run the tests?", "en"),
    ("Was ist ein Rebase?", "de"),
    ("What is a rebase?", "en"),
    ("Der Branch heißt Feature Voice.", "de"),
    ("The branch is called feature voice.", "en"),
    ("Die README sagt, man muss vorher das Setup ausführen.", "de"),
    ("Let me check.", "en"),
    ("Moment, ich schaue nach.", "de"),
    ("Mach ich.", "de"),
    ("Got it.", "en"),
    ("Hallo, kannst du mich hören?", "de"),
    ("Hello, can you hear me?", "en"),
    ("Super, that worked!", "en"),
    ("Super, das hat geklappt!", "de"),
])
def test_detect(text, want):
    assert detect(text, fallback="?") == want


@pytest.mark.parametrize("text", ["Okay.", "Noted.", "Hm.", "README.md"])
def test_detect_falls_back_without_evidence(text):
    assert detect(text, fallback="xx") == "xx"


@pytest.mark.parametrize("text,p,verdict", [
    ("Ja.", 0.1, "likely"),
    ("Okay, danke.", 0.2, "likely"),
    ("Yes.", 0.1, "likely"),
    ("Wie heißt die Hauptstadt von Australien?", 0.3, "done"),
    ("What's the capital of Australia?", 0.3, "done"),
    ("Ich hätte gern ähm", 0.9, "wait"),
    ("I would like um", 0.9, "wait"),
    ("Und dann noch die", 0.9, "wait"),
    ("Kannst du mir die", 0.9, "wait"),
    ("Can you open the", 0.9, "wait"),
    ("Hallo", 0.9, "wait"),
    ("Hello", 0.9, "wait"),
    ("Erstell bitte eine neue Datei für die Notizen.", 0.9, "likely"),
    ("Please create a new file for the notes.", 0.9, "likely"),
    ("Lösch die Datei notizen punkt txt.", 0.4, "likely"),
    ("Ich wollte noch sagen,", 0.9, "wait"),
])
def test_decide(text, p, verdict):
    assert decide(p, text, R)[0] == verdict


def test_decide_trusts_sound_when_clearly_unfinished():
    # Parakeet completed "I would like ..." into a whole sentence; Smart Turn hears: unfinished
    assert decide(0.02, "I would like to do that.", R) == ("wait", R.wait_dangling)
    assert decide(0.12, "I would like to do that.", R)[1] == R.wait_incomplete


def test_decide_waits_longer_after_filler():
    assert decide(0.9, "Ich hätte gern ähm", R)[1] == R.wait_dangling


def test_short_answer_is_provisional_with_short_confirmation():
    # "Ja," may still be followed by "aber ...": provisional, tools only after the short confirmation
    assert decide(0.1, "Ja.", R) == ("likely", R.short_confirm)
    assert R.short_confirm < R.confirm_pause


def test_likely_waits_for_confirmation_pause():
    assert decide(0.9, "Erstell bitte eine neue Datei.", R) == ("likely", R.confirm_pause)


@pytest.mark.parametrize("text", ["Stopp.", "Stopp, warte mal bitte kurz.", "Warte mal.", "Das reicht.", "Hör auf.",
                                  "Stop.", "Wait a second please.", "Hold on.", "Never mind.", "That's enough.",
                                  "Moment."])
def test_stop_commands(text):
    assert is_stop_command(text)


@pytest.mark.parametrize("text", ["Stopp den Server.", "Stop the build.", "Warte auf den Build und sag mir Bescheid.",
                                  "Wie spät ist es?", "Hold the door open for the delivery person please now."])
def test_not_stop_commands(text):
    assert not is_stop_command(text)


@pytest.mark.parametrize("text,want", [("Ja.", True), ("Okay, danke.", True), ("Yes, thanks.", True),
                                       ("Ja, aber erst morgen.", False), ("Lösch die Datei.", False)])
def test_short_answer(text, want):
    assert is_short_answer(text) == want


@pytest.mark.parametrize("text", ["čtof", "Stob.", "Schtopp!", "Stopp", "stop", "Hallt."])
def test_sounds_like_stop(text):
    assert sounds_like_stop(text)


@pytest.mark.parametrize("text", ["Stopp den Server.", "Shop.", "Step.", "Toll.", "Ja.", "Stoppuhr"])
def test_does_not_sound_like_stop(text):
    assert not sounds_like_stop(text)
