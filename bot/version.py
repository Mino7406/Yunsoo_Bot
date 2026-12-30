"""Which version is running, and whether a newer one could not be taken over (deploy/update.sh): shown in /설정."""
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STARTED = int(time.time())


def _commit() -> str:
    try:
        return subprocess.run(["git", "-C", str(ROOT), "log", "-1", "--format=%h"], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


COMMIT = _commit()     # read once: the files may already be of a newer version that needed no restart


def line(root: Path = ROOT) -> str:
    out = f"-# 버전 {COMMIT or '?'} · <t:{STARTED}:R> 켜짐"
    try:
        failed = (root / ".git" / "update-failed").read_text(encoding="utf-8").strip()
    except OSError:
        return out
    return f"{out}\n-# ⚠️ 새 버전 {failed[:7]} 은 켜지지 않아서 이전 버전으로 돌아옴"
