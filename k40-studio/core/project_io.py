"""Save and load K40 Studio project files (.k40proj)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Union

from core.models import Project

PROJECT_EXTENSION = ".k40proj"


def save_project(project: Project, path: Union[str, Path]) -> Path:
    dest = Path(path)
    if dest.suffix.lower() != PROJECT_EXTENSION:
        dest = dest.with_suffix(PROJECT_EXTENSION)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", encoding="utf-8") as fh:
        json.dump(project.to_dict(), fh, indent=2, ensure_ascii=False)
    return dest


def load_project(path: Union[str, Path]) -> Project:
    src = Path(path)
    with src.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    return Project.from_dict(data)
