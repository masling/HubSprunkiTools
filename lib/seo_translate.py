"""Trigger SEO translations by calling the HubSprunki script."""
import json
import os
import platform
import shutil
import subprocess
from pathlib import Path

from config import HUBSPRUNKI_DIR, TARGET_LOCALES


def _find_translation_node():
    """Find a Node binary compatible with this machine and HubSprunki deps.

    The macOS host has both Intel and Apple Silicon Node installations.  The
    translation project's esbuild dependency is architecture-specific, so a
    PATH lookup alone can select an incompatible Node when this code runs from
    cron or another non-interactive process.
    """
    candidates = []

    def add(path):
        if path:
            candidate = Path(path).expanduser()
            if candidate.is_file() and os.access(candidate, os.X_OK):
                candidates.append(candidate)

    add(os.getenv("TRANSLATION_NODE_BIN"))
    add(Path(os.getenv("NVM_BIN", "")) / "node" if os.getenv("NVM_BIN") else None)

    nvm_dir = Path(os.getenv("NVM_DIR", Path.home() / ".nvm"))
    versions_dir = nvm_dir / "versions" / "node"
    if versions_dir.is_dir():
        for version_dir in sorted(versions_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            add(version_dir / "bin" / "node")

    add(shutil.which("node"))
    required_arch = "arm64" if platform.machine() == "arm64" else None
    checked = set()
    for candidate in candidates:
        if candidate in checked:
            continue
        checked.add(candidate)
        try:
            result = subprocess.run(
                [str(candidate), "-p", "process.arch"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if result.returncode == 0 and (not required_arch or result.stdout.strip() == required_arch):
                return candidate
        except OSError:
            continue

    raise RuntimeError(
        "No compatible Node runtime found for SEO translations. "
        "Set TRANSLATION_NODE_BIN to an Apple Silicon Node binary."
    )

def _run_translation_command(node_bin, tsx_cli, article_id, locales, env, timeout, content_type="game"):
    locale_str = ",".join(locales)
    cmd = [
        str(node_bin), str(tsx_cli), "scripts/seo-translate.mjs",
        content_type, article_id,
        "--all",
        "--locales", locale_str,
    ]
    result = subprocess.run(
        cmd,
        cwd=str(HUBSPRUNKI_DIR),
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )
    output = result.stdout + ("\n" + result.stderr if result.stderr else "")
    if result.returncode != 0:
        return False, output
    try:
        job = json.loads(result.stdout)
    except json.JSONDecodeError:
        return False, f"Translation command returned invalid JSON:\n{output}"
    if job.get("status") != "completed":
        return False, f"Translation job status: {job.get('status')}\n{output}"
    return True, output


def trigger_translation(
    game_id,
    locales=None,
    batch_timeout=2400,
    max_attempts=1,
    content_type="game",
):
    """Translate all locales concurrently.

    Node owns per-request timeout, retry, backoff, and validation repair.
    This timeout is only a final safety ceiling for the complete subprocess.
    """
    locales = locales or TARGET_LOCALES
    node_bin = _find_translation_node()
    tsx_cli = HUBSPRUNKI_DIR / "node_modules" / "tsx" / "dist" / "cli.mjs"
    if not tsx_cli.is_file():
        raise RuntimeError(f"tsx CLI not found: {tsx_cli}")
    env = {**os.environ, "DOTENV_CONFIG_PATH": str(HUBSPRUNKI_DIR / ".env.local")}
    outputs = []
    locale_label = ",".join(locales)

    for attempt in range(1, max_attempts + 1):
        try:
            success, output = _run_translation_command(
                node_bin, tsx_cli, game_id, locales, env, batch_timeout, content_type
            )
            outputs.append(f"[{locale_label} batch attempt {attempt}]\n{output}")
            if success:
                return True, "\n".join(outputs)
        except subprocess.TimeoutExpired:
            outputs.append(
                f"[{locale_label} batch attempt {attempt}] "
                f"Translation timed out after {batch_timeout}s"
            )
        except Exception as error:
            outputs.append(f"[{locale_label} batch attempt {attempt}] {error}")

    return False, "\n".join(outputs)
