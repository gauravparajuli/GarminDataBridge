"""Pack garmin-data-bridge.mcpb: a thin launcher for this clone's .venv.

    uv sync                    # once, and again after `git pull`
    uv run scripts/build.py

The bundle doesn't carry any dependencies. Its manifest starts this clone's
.venv Python on this clone's server/main.py, using absolute paths written in at
build time. So:

  * build it on the machine that will run it;
  * `git pull` + `uv sync` update the extension without rebuilding;
  * if you move or delete the clone (or its .venv), rebuild and reinstall.

manifest.json in the repo is the template: build.py replaces its
server.mcp_config command and args and limits compatibility.platforms to this
OS. Needs npx (Node.js) to validate and pack.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUNDLE = ROOT / "garmin-data-bridge.mcpb"
SERVER = ROOT / "server" / "main.py"
VENV_PYTHON = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
PLATFORMS = {"win32": "win32", "darwin": "darwin"}


def check_venv() -> None:
    if not VENV_PYTHON.exists():
        sys.exit(f"{VENV_PYTHON} not found: run `uv sync` in {ROOT} first")
    # SSLKEYLOGFILE is cleared because some antivirus software (e.g. Avast) sets it
    # to a path that uv-managed Python builds crash on.
    env = {**os.environ, "SSLKEYLOGFILE": ""}
    probe = subprocess.run(
        [str(VENV_PYTHON), "-c", "import mcp, httpx, pydantic"], env=env, capture_output=True, text=True
    )
    if probe.returncode != 0:
        sys.exit(f"the .venv is missing dependencies: run `uv sync` in {ROOT} first\n{probe.stderr}")


def make_manifest() -> dict:
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    config = manifest["server"]["mcp_config"]
    config["command"] = str(VENV_PYTHON)
    config["args"] = [str(SERVER)]
    config.setdefault("env", {})["SSLKEYLOGFILE"] = ""
    platform = PLATFORMS.get(sys.platform, "linux")
    manifest.setdefault("compatibility", {})["platforms"] = [platform]
    return manifest


def main() -> None:
    check_venv()
    npx = shutil.which("npx")
    if not npx:
        sys.exit("npx not found: install Node.js to validate and pack the bundle")
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        (stage / "server").mkdir()
        # Only the entry point (required by the manifest) and the icon go in the bundle;
        # the launcher runs the clone's server/main.py, not this copy.
        shutil.copy2(SERVER, stage / "server" / "main.py")
        shutil.copy2(ROOT / "icon.png", stage / "icon.png")
        (stage / "manifest.json").write_text(json.dumps(make_manifest(), indent=2, ensure_ascii=False), encoding="utf-8")
        subprocess.run([npx, "-y", "@anthropic-ai/mcpb", "validate", "manifest.json"], cwd=stage, check=True)
        subprocess.run([npx, "-y", "@anthropic-ai/mcpb", "pack", ".", str(BUNDLE)], cwd=stage, check=True)
    print(f"\nBuilt {BUNDLE}\nIt runs {VENV_PYTHON} on {SERVER}: keep this clone where it is.")


if __name__ == "__main__":
    main()
