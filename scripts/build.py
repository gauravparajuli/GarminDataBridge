"""Vendor runtime dependencies into server/lib and pack the .mcpb bundle.

    python scripts/build.py            # vendor deps + pack
    python scripts/build.py --no-pack  # vendor deps only

Dependencies include compiled wheels (pydantic-core), so build on the same
OS / CPU architecture / Python minor version as the machine that will run it.
"""

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "server" / "lib"


def main() -> None:
    if LIB.exists():
        shutil.rmtree(LIB)
    subprocess.check_call(
        [sys.executable, "-m", "pip", "install", "--target", str(LIB), "-r", str(ROOT / "requirements.txt")]
    )
    if "--no-pack" in sys.argv:
        return
    npx = shutil.which("npx") or "npx"
    subprocess.check_call([npx, "-y", "@anthropic-ai/mcpb", "validate", "manifest.json"], cwd=ROOT)
    subprocess.check_call([npx, "-y", "@anthropic-ai/mcpb", "pack", ".", "garmin-personal-api.mcpb"], cwd=ROOT)


if __name__ == "__main__":
    main()
