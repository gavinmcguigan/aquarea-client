"""The real answers in examples/, ids replaced, for the tests."""

import json
from pathlib import Path
from typing import Any

FOLDER = Path(__file__).parent.parent / "examples"


def example(name: str) -> Any:
    return json.loads((FOLDER / name).read_text())
