import json
from pathlib import Path

DATEI = Path("liste.json")


def laden():
    return json.loads(DATEI.read_text()) if DATEI.exists() else []


def speichern(liste):
    DATEI.write_text(json.dumps(liste, ensure_ascii=False, indent=2))


def hinzufuegen(eintrag):
    liste = laden()
    liste.append({"text": eintrag, "erledigt": False})
    speichern(liste)


def main():
    for eintrag in laden():
        print(("[x] " if eintrag["erledigt"] else "[ ] ") + eintrag["text"])


if __name__ == "__main__":
    main()
