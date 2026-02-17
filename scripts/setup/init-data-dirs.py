#!/usr/bin/env python3
"""
Initializes the data/ directory structure with .gitkeep files.
Run once after cloning from template.

Usage:
    python scripts/setup/init-data-dirs.py
"""

from pathlib import Path


DATA_DIRS = [
    "data/snapshots/content",
    "data/analysis",
    "data/decisions",
    "data/evaluations",
    "data/tracking",
    "data/traffic",
    "data/deploy",
    "data/imports",
    "data/reports",
    "data/experiments",
    "data/rollbacks",
    "data/deployments",
]


def main():
    root = Path(".")
    created = 0

    for d in DATA_DIRS:
        dir_path = root / d
        dir_path.mkdir(parents=True, exist_ok=True)
        gitkeep = dir_path / ".gitkeep"
        if not gitkeep.exists():
            gitkeep.touch()
            created += 1

    # Create active-experiments tracker if it doesn't exist
    experiments_file = root / "data" / "experiments" / "active-experiments.json"
    if not experiments_file.exists():
        experiments_file.write_text('{"experiments": [], "_schema_version": 1}\n')
        created += 1

    print(f"Initialized {len(DATA_DIRS)} data directories ({created} new files created).")


if __name__ == "__main__":
    main()
