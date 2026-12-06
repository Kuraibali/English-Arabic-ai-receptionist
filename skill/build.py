"""Build the agent-skill zip: SKILL.md + LICENSE + README + the project as template/.

    python skill/build.py        ->  dist/english-arabic-ai-receptionist.zip

Secrets, virtualenvs, results and recordings are never included.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "english-arabic-ai-receptionist"
OUT = ROOT / "dist" / f"{NAME}.zip"

TEMPLATE = [
    "agent", "phase0", "web", "tests", "docs/how-it-works.html", "server.py", "local.py",
    "requirements.txt", "pytest.ini", ".env.example", ".gitignore", "README.md", "LICENSE",
]
SKIP_DIRS = {"__pycache__", "results", "recordings", ".pytest_cache"}
SKIP_FILES = {".env"}


def files():
    for item in TEMPLATE:
        p = ROOT / item
        if p.is_file():
            yield p
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and not (SKIP_DIRS & set(f.relative_to(ROOT).parts)) and f.name not in SKIP_FILES:
                    yield f


def main():
    OUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(ROOT / "skill" / "SKILL.md", f"{NAME}/SKILL.md")
        z.write(ROOT / "LICENSE", f"{NAME}/LICENSE")
        z.write(ROOT / "README.md", f"{NAME}/README.md")
        for f in files():
            z.write(f, f"{NAME}/template/{f.relative_to(ROOT).as_posix()}")
    names = zipfile.ZipFile(OUT).namelist()
    assert not any(n.endswith("/.env") or ".venv" in n for n in names), "secret or venv in zip"
    print(f"{OUT} ({len(names)} files, {OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
