"""Word boosting for Parakeet: technical terms used in programming and the project's file names.

Parakeet recognizes everyday speech very well but mishears terms that were rare in training ("RIDME" instead of
README, "LjunktPi" instead of app punkt py). parakeet-mlx can favor words during beam search
(``parakeet_mlx.boost``): a state machine over the characters of the hypothesis gives known words a bonus on the
log probability. That costs compute time (beam instead of greedy) and, with too high a weight, can talk words into
the transcript; weight and beam width are therefore measured (``bench/asr_boost.py``).
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

# General technical terms as people say them when programming (German and English mixed, usual spelling).
GENERIC = [
    # tools, services, formats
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
    # German technical terms
    "Tupel", "Liste", "Funktion", "Methode", "Klasse", "Modul", "Paket", "Variable", "Parameter", "Rückgabewert",
    "Schleife", "Bedingung", "Ausnahme", "Fehlermeldung", "Datenbank", "Abhängigkeit", "Abhängigkeiten",
    "Umgebungsvariable", "Verzeichnis", "Ordner", "Datei", "Dateien", "Skript", "Unit-Test", "Tests", "Commit-Nachricht",
    # how file names are written
    ".py", ".js", ".ts", ".md", ".json", ".txt", ".yaml", ".toml", ".sh", ".env", ".gitignore",
    "package.json", "pyproject.toml", "requirements.txt", "tsconfig.json",
]

_NAME_OK = re.compile(r"^[\w.\-+]{3,40}$")


def project_terms(root: str | os.PathLike | None, limit: int = 150) -> list[str]:
    """File and folder names of the project (top level and files tracked by Git), at most ``limit``."""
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
    """State machine for ``parakeet_mlx`` (``Beam(booster=...)``), or None if there is no weight."""
    if weight <= 0:
        return None
    from parakeet_mlx import boost

    return boost.lift(boost.words(term_weights(files or [], weight, file_weight)), vocabulary)
