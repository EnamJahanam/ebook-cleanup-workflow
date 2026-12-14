"""Forward a legacy workflow command to the canonical skill script."""

import runpy
import sys
from pathlib import Path


def launch(launcher: str) -> None:
    wrapper = Path(launcher).resolve()
    script = wrapper.parents[2] / "skill" / "scripts" / wrapper.name
    sys.path.insert(0, str(script.parent))
    runpy.run_path(str(script), run_name="__main__")
