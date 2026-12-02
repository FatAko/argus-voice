"""Werkzeug-Ansage: Was Claude gerade tut, in einem kurzen Satz („Ich lese die README.“, „I'm running the tests.“).

Claude ruft oft sofort ein Werkzeug auf, ohne vorher etwas zu sagen. Am Telefon wäre das eine peinliche Stille. Die
Stimme füllt sie mit einem kurzen, sachlichen Satz in der Sprache des Gesprächs. Angesagt wird nur, wenn Claude in
diesem Turn noch nichts gesagt hat oder seit einigen Sekunden Stille ist, und nie zweimal hintereinander dasselbe.
"""
from __future__ import annotations

import posixpath
import re

SILENT_TOOLS = {"TodoWrite", "ToolSearch", "AskUserQuestion", "ExitPlanMode", "EnterPlanMode", "Skill", "TaskOutput",
                "TaskStop", "Monitor", "ScheduleWakeup", "SendMessage", "ListAgents", "KillShell", "BashOutput",
                "SlashCommand", "SendFeedback"}

# (Deutsch, Englisch); {name}: Dateiname, {server}: MCP-Server
P = {
    "tests": ("Ich lasse die Tests laufen.", "I'm running the tests."),
    "git:status": ("Ich schaue in Git nach.", "I'm checking git."),
    "git:log": ("Ich schaue in den Git-Verlauf.", "I'm looking at the git history."),
    "git:diff": ("Ich schaue mir die Änderungen an.", "I'm looking at the changes."),
    "git:commit": ("Ich committe.", "I'm committing."),
    "git:push": ("Ich pushe.", "I'm pushing."),
    "git:pull": ("Ich hole die neuesten Änderungen.", "I'm pulling the latest changes."),
    "git:checkout": ("Ich wechsle den Branch.", "I'm switching branches."),
    "git:switch": ("Ich wechsle den Branch.", "I'm switching branches."),
    "git:branch": ("Ich schaue mir die Branches an.", "I'm looking at the branches."),
    "git:add": ("Ich nehme die Änderungen auf.", "I'm staging the changes."),
    "git:merge": ("Ich führe die Branches zusammen.", "I'm merging the branches."),
    "git:show": ("Ich schaue mir den Commit an.", "I'm looking at the commit."),
    "git": ("Ich frage Git.", "I'm asking git."),
    "rm": ("Ich lösche das.", "I'm deleting that."),
    "mkdir": ("Ich lege den Ordner an.", "I'm creating the folder."),
    "mv": ("Ich verschiebe das.", "I'm moving that."),
    "cp": ("Ich kopiere das.", "I'm copying that."),
    "ls": ("Ich schaue in den Ordner.", "I'm looking at the folder."),
    "cat": ("Ich lese nach.", "I'm reading that."),
    "grep": ("Ich durchsuche den Code.", "I'm searching the code."),
    "install": ("Ich installiere das.", "I'm installing that."),
    "build": ("Ich baue das Projekt.", "I'm building the project."),
    "script": ("Ich führe das Skript aus.", "I'm running the script."),
    "curl": ("Ich rufe das ab.", "I'm fetching that."),
    "date": ("Ich schaue auf die Uhr.", "I'm checking the time."),
    "docker": ("Ich frage Docker.", "I'm asking Docker."),
    "gh": ("Ich frage GitHub.", "I'm asking GitHub."),
    "command": ("Ich führe einen Befehl aus.", "I'm running a command."),
    "read": ("Ich lese {name}.", "I'm reading {name}."),
    "read:": ("Ich lese nach.", "I'm reading the file."),
    "write": ("Ich schreibe {name}.", "I'm writing {name}."),
    "write:": ("Ich schreibe die Datei.", "I'm writing the file."),
    "edit": ("Ich ändere {name}.", "I'm editing {name}."),
    "edit:": ("Ich ändere die Datei.", "I'm editing the file."),
    "glob": ("Ich suche die Dateien.", "I'm looking for the files."),
    "websearch": ("Ich suche im Netz.", "I'm searching the web."),
    "webfetch": ("Ich rufe die Seite ab.", "I'm fetching the page."),
    "agent": ("Ich gebe das an einen Helfer.", "I'm handing that to a helper."),
    "mcp": ("Ich frage {server}.", "I'm asking {server}."),
}
KNOWN = {  # bekannte Dateien mit natürlichem Namen: (Deutsch, Englisch)
    "readme": ("die README", "the README"), "readme.md": ("die README", "the README"),
    "changelog.md": ("das Changelog", "the changelog"), "claude.md": ("die CLAUDE-Datei", "the CLAUDE file"),
    "agents.md": ("die AGENTS-Datei", "the AGENTS file"), "package.json": ("die package-Datei", "the package file"),
    "pyproject.toml": ("die pyproject-Datei", "the pyproject file"), "dockerfile": ("das Dockerfile", "the Dockerfile"),
    "makefile": ("das Makefile", "the Makefile"), "license": ("die Lizenz", "the license"),
    "requirements.txt": ("die requirements-Datei", "the requirements file"), ".gitignore": ("die gitignore", "the gitignore"),
    "tsconfig.json": ("die tsconfig", "the tsconfig"), "cargo.toml": ("die Cargo-Datei", "the Cargo file"),
}
_EXT = {"py": ("Python-Datei", "Python file"), "ts": ("TypeScript-Datei", "TypeScript file"),
        "tsx": ("TypeScript-Datei", "TypeScript file"), "js": ("JavaScript-Datei", "JavaScript file"),
        "md": ("Markdown-Datei", "Markdown file"), "json": ("JSON-Datei", "JSON file"), "rs": ("Rust-Datei", "Rust file"),
        "go": ("Go-Datei", "Go file"), "sh": ("Skript", "script"), "txt": ("Textdatei", "text file"),
        "yaml": ("YAML-Datei", "YAML file"), "yml": ("YAML-Datei", "YAML file"), "toml": ("TOML-Datei", "TOML file")}


def _say(key: str, lang: str, **fields) -> str:
    de, en = P[key]
    return (en if lang == "en" else de).format(**fields)


def file_name(path: str, lang: str) -> str:
    """„die README“, „app punkt py“ / „app dot py“: so, wie man den Namen ausspricht."""
    base = posixpath.basename(str(path).rstrip("/"))
    if not base:
        return ""
    i = 1 if lang == "en" else 0
    known = KNOWN.get(base.lower())
    if known:
        return known[i]
    stem, dot, ext = base.rpartition(".")
    if not dot or not stem:
        return base
    stem = re.sub(r"[_\-]+", " ", stem)
    return f"{stem} {'dot' if lang == 'en' else 'Punkt'} {ext}"


def bash_phrase(command: str, lang: str) -> str:
    c = command.strip()
    words = c.split()
    first = words[0] if words else ""
    if re.search(r"\b(pytest|unittest|(npm|pnpm|yarn|bun)( run)? test|go test|cargo test|jest|vitest|mvn test)\b", c):
        return _say("tests", lang)
    if first == "git":
        sub = words[1] if len(words) > 1 else ""
        return _say(f"git:{sub}" if f"git:{sub}" in P else "git", lang)
    simple = {"rm": "rm", "mkdir": "mkdir", "mv": "mv", "cp": "cp", "ls": "ls", "find": "ls", "tree": "ls", "du": "ls",
              "pwd": "ls", "cat": "cat", "head": "cat", "tail": "cat", "less": "cat", "wc": "cat", "grep": "grep",
              "rg": "grep", "curl": "curl", "wget": "curl", "date": "date", "docker": "docker", "gh": "gh"}
    if first in simple:
        return _say(simple[first], lang)
    if first in ("npm", "pnpm", "yarn", "bun", "pip", "pip3", "uv", "brew", "cargo", "go") and "install" in words:
        return _say("install", lang)
    if "build" in words or first in ("make", "cmake", "tsc"):
        return _say("build", lang)
    if first in ("python", "python3", "node", "deno", "ruby", "bash", "sh", "zsh") or (first == "uv" and "run" in words):
        return _say("script", lang)
    return _say("command", lang)


def tool_phrase(tool: str, args: dict, lang: str) -> str | None:
    """Ein kurzer Satz zu diesem Werkzeugaufruf, oder None (stilles Werkzeug)."""
    if tool in SILENT_TOOLS:
        return None
    path = args.get("file_path") or args.get("notebook_path") or args.get("path") or ""
    name = file_name(path, lang) if path else ""
    if tool == "Read":
        return _say("read", lang, name=name) if name else _say("read:", lang)
    if tool == "Write":
        return _say("write", lang, name=name) if name else _say("write:", lang)
    if tool in ("Edit", "MultiEdit", "NotebookEdit"):
        return _say("edit", lang, name=name) if name else _say("edit:", lang)
    if tool == "Grep":
        return _say("grep", lang)
    if tool in ("Glob", "LS"):
        return _say("glob", lang)
    if tool == "Bash":
        return bash_phrase(str(args.get("command", "")), lang)
    if tool == "WebSearch":
        return _say("websearch", lang)
    if tool == "WebFetch":
        return _say("webfetch", lang)
    if tool in ("Agent", "Task"):
        return _say("agent", lang)
    if tool.startswith("mcp__"):
        parts = tool.split("__")
        server = parts[1].replace("_", " ") if len(parts) > 2 else ("das Werkzeug" if lang == "de" else "the tool")
        server = re.sub(r"^(claude ai|plugin) ", "", server)
        return _say("mcp", lang, server=server)
    return None
