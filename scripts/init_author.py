"""Initialize an empty distribution directory. Never writes to a remote."""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent if HERE.name == "scripts" else HERE.parents[1]


def create(folder: Path) -> None:
    if folder.exists() and any(p.name != ".git" for p in folder.iterdir()):
        raise ValueError("Choose an empty distribution repository")
    starter = ROOT / "samples/author-repository"
    files = {f.name: f for f in starter.iterdir() if f.is_file()}
    shared = HERE if HERE.name == "scripts" else ROOT / "src/core"
    files.update({f"scripts/{f}.py": HERE / f"{f}.py" for f in ["author_release", "build_catalog", "ui_package"]})
    files.update({f"scripts/{f}.py": shared / f"{f}.py" for f in ["environment_settings", "publisher"]})
    for name, src in files.items():
        dest = folder / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        with src.open("rb") as source, dest.open("xb") as target:
            shutil.copyfileobj(source, target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    create(parser.parse_args().folder)
