"""Vendor runtime dependencies into server/lib and pack the .mcpb bundle.

    uv run scripts/build.py                      # vendor deps + pack
    uv run scripts/build.py --no-pack            # vendor deps only
    uv run scripts/build.py --python C:/py/python.exe   # target another interpreter

Claude Desktop runs the bundle with the system `python` on PATH, and the
dependencies include compiled wheels (pydantic-core), so they are installed for
that interpreter's OS, CPU architecture and Python minor version, not for the
project's .venv that `uv run` uses. Versions come from uv.lock.
Needs uv, and npx for packing.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "server" / "lib"
BUNDLE = "garmin-data-bridge.mcpb"


def target_python() -> str:
    """The interpreter the bundle will run on: --python, else `python` on PATH outside any virtualenv."""
    if "--python" in sys.argv:
        i = sys.argv.index("--python")
        if i + 1 >= len(sys.argv):
            sys.exit("--python needs a path to an interpreter")
        return sys.argv[i + 1]
    venv = os.environ.get("VIRTUAL_ENV") or (sys.prefix if sys.prefix != sys.base_prefix else None)
    path = os.environ.get("PATH", "").split(os.pathsep)
    if venv:
        venv_path = Path(venv).resolve()
        path = [p for p in path if p and not Path(p).resolve().is_relative_to(venv_path)]
    found = shutil.which("python", path=os.pathsep.join(path))
    if not found:
        sys.exit("no system `python` on PATH: pass --python PATH for the interpreter Claude Desktop will use")
    return found


def main() -> None:
    python = target_python()
    version = subprocess.run(
        [python, "-c", "import sys; print(sys.version.split()[0])"], check=True, capture_output=True, text=True
    ).stdout.strip()
    print(f"vendoring dependencies for {python} (Python {version})")
    uv = shutil.which("uv")
    if not uv:
        sys.exit("uv not found: install it from https://docs.astral.sh/uv/")
    if LIB.exists():
        shutil.rmtree(LIB)
    # Runtime dependencies only (no dev extra), pinned by uv.lock.
    requirements = subprocess.run(
        [uv, "export", "--frozen", "--no-dev", "--no-emit-project", "--no-hashes", "--format", "requirements-txt"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    subprocess.run(
        [uv, "pip", "install", "--target", str(LIB), "--python", python, "-r", "-"],
        cwd=ROOT,
        check=True,
        input=requirements,
        text=True,
    )
    if "--no-pack" in sys.argv:
        return
    npx = shutil.which("npx") or "npx"
    subprocess.run([npx, "-y", "@anthropic-ai/mcpb", "validate", "manifest.json"], cwd=ROOT, check=True)
    subprocess.run([npx, "-y", "@anthropic-ai/mcpb", "pack", ".", BUNDLE], cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
