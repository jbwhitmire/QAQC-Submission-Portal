"""Load test-page definitions from the definitions/ YAML folder."""
from __future__ import annotations

from pathlib import Path

import yaml

from .models import TestPageDef

DEFINITIONS_DIR = Path(__file__).resolve().parent.parent / "definitions"


def load_definitions(defs_dir: Path | str | None = None) -> list[TestPageDef]:
    """Parse every *.yaml/*.yml in the definitions folder into TestPageDef objects."""
    folder = Path(defs_dir) if defs_dir else DEFINITIONS_DIR
    defs: list[TestPageDef] = []
    for path in sorted(folder.glob("*.y*ml")):
        with open(path, "r", encoding="utf-8") as fh:
            raw = yaml.safe_load(fh)
        if not raw:
            continue
        defs.append(TestPageDef.model_validate(raw))
    return defs
