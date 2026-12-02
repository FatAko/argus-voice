"""Wortverstärkung für Parakeet: Fachwörter beim Programmieren und die Dateinamen des Projekts.

Parakeet erkennt Alltagssprache sehr gut, verhört sich aber bei Begriffen, die im Training selten vorkamen („RIDME“
statt README, „LjunktPi“ statt app punkt py). parakeet-mlx kann bei der Beam-Suche Wörter bevorzugen
(``parakeet_mlx.boost``): Ein Zustandsautomat über die Zeichen der Hypothese gibt bekannten Wörtern einen Bonus auf die
Log-Wahrscheinlichkeit. Das kostet Rechenzeit (Beam statt gierig) und kann bei zu hohem Gewicht Wörter herbeireden;
Gewicht und Beam-Breite sind darum gemessen (``bench/asr_boost.py``).
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

# Allgemeine Fachwörter, wie man sie beim Programmieren sagt (Deutsch und Englisch gemischt, übliche Schreibweise).
GENERIC = [
    # Werkzeuge, Dienste, Formate
    "README", "Git", "GitHub", "GitLab", "Commit", "Commits", "Branch", "Branches", "Merge", "Rebase", "Pull Request",
    "Push", "Pull", "Checkout", "Stash", "Diff", "Repository", "Repo", "CI", "CD", "Pipeline", "Build", "Deploy",
    "Release", "Docker", "Container", "Kubernetes", "API", "REST", "JSON", "YAML", "TOML", "CSV", "HTML", "CSS",
    "JavaScript", "TypeScript", "Python", "Rust", "Golang", "Java", "Kotlin", "Swift", "Node", "npm", "pnpm", "Yarn",
    "pip", "uv", "venv", "pytest", "Jest", "ESLint", "Prettier", "Terminal", "Shell", "Bash", "zsh", "SQL", "SQLite",
    "Postgres", "Redis", "localhost", "HTTP", "HTTPS", "URL", "SSH", "macOS", "Linux", "Homebrew", "Makefile",
    "Dockerfile", "VS Code", "Xcode", "Claude", "Claude Code", "MCP", "Markdown", "Token", "Prompt", "Plugin", "Hook",
    "Endpoint", "Webhook", "Frontend", "Backend", "Framework", "React", "Vue", "Svelte", "Django", "Flask", "FastAPI",
    "Next.js", "Vite", "Webpack", "Linter", "Debugger", "Breakpoint", "Stacktrace", "Refactoring", "Regex", "Cron",
    "OAuth", "JWT", "UUID", "UTF-8", "ASCII", "stdout", "stderr", "PID", "CPU", "GPU", "RAM", "SSD",
    # deutsche Fachwörter
    "Tupel", "Liste", "Funktion", "Methode", "Klasse", "Modul", "Paket", "Variable", "Parameter", "Rückgabewert",
    "Schleife", "Bedingung", "Ausnahme", "Fehlermeldung", "Datenbank", "Abhängigkeit", "Abhängigkeiten",
    "Umgebungsvariable", "Verzeichnis", "Ordner", "Datei", "Dateien", "Skript", "Unit-Test", "Tests", "Commit-Nachricht",
    # Schreibweisen von Dateien
    ".py", ".js", ".ts", ".md", ".json", ".txt", ".yaml", ".toml", ".sh", ".env", ".gitignore",
    "package.json", "pyproject.toml", "requirements.txt", "tsconfig.json",
]

_NAME_OK = re.compile(r"^[\w.\-+]{3,40}$")


def project_terms(root: str | os.PathLike | None, limit: int = 150) -> list[str]:
    """Datei- und Ordnernamen des Projekts (oberste Ebene und von Git verfolgte Dateien), höchstens ``limit``."""
    if not root:
        return []
    base = Path(root)
    if not base.is_dir():
        return []
    names: list[str] = []
    seen: set[str] = set()

    def add(name: str) -> None:
        if name in seen or name.startswith(".") and name not in (".env", ".gitignore"):
            return
        if _NAME_OK.match(name) and re.search(r"[A-Za-zÄÖÜäöüß]", name):
            seen.add(name)
            names.append(name)

    try:
        for entry in sorted(base.iterdir())[:limit]:
            add(entry.name)
    except OSError:
        pass
    if (base / ".git").exists() and len(names) < limit:
        try:
            out = subprocess.run(["git", "-C", str(base), "ls-files"], capture_output=True, text=True, timeout=2.0).stdout
            for line in out.splitlines():
                add(Path(line).name)
                if len(names) >= limit:
                    break
        except (OSError, subprocess.SubprocessError):
            pass
    return names[:limit]


def term_weights(files: list[str], weight: float = 3.0, file_weight: float | None = None) -> dict[str, float]:
    weights = {t: weight for t in GENERIC}
    fw = weight if file_weight is None else file_weight
    for name in files:
        weights[name] = max(weights.get(name, 0.0), fw)
        stem = name.rsplit(".", 1)[0]
        if len(stem) >= 4 and stem != name:
            weights.setdefault(stem, weight)
    return weights


def booster_for(vocabulary: list[str], files: list[str] | None = None, weight: float = 3.0,
                file_weight: float | None = None):
    """Zustandsautomat für ``parakeet_mlx`` (``Beam(booster=...)``), oder None ohne Gewicht."""
    if weight <= 0:
        return None
    from parakeet_mlx import boost

    return boost.lift(boost.words(term_weights(files or [], weight, file_weight)), vocabulary)
