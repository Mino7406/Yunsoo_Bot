"""deploy/update.sh against a real git repository, with systemctl, pip and sleep played by small scripts (no network)."""
import os
import shutil
import subprocess
import sys

import pytest

from bot import version

pytestmark = pytest.mark.skipif(sys.platform == "win32" or not all(map(shutil.which, ("bash", "flock", "git"))), reason="runs on the server only")
SCRIPT = version.ROOT / "deploy"
SYSTEMCTL = """#!/bin/bash
echo "$*" >> "$LOG"
n=$(cat "$LOG.pid" 2>/dev/null || echo 100)
case "$1" in
  restart) echo $((n + 1)) > "$LOG.pid";;
  show) if grep -q dies bot/main.py; then echo 0; elif grep -q flaps bot/main.py; then echo $((n + 1)) | tee "$LOG.pid"; else echo "$n"; fi;;
esac
"""


class Server:
    def __init__(self, tmp):
        self.home, self.app, self.log, self.units = tmp / "github", tmp / "app", tmp / "log", tmp / "units"
        self.env = {**os.environ, "LOG": str(self.log), "APP": str(self.app), "UNITS": str(self.units), "PATH": f"{tmp / 'bin'}:{os.environ['PATH']}",
                    **{f"GIT_{who}_{what}": "x@example.com" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}}
        for folder in (self.home / "bot", self.home / "tools", self.home / "deploy", self.units, tmp / "bin"):
            folder.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        for f in SCRIPT.iterdir():
            shutil.copy(f, self.home / "deploy")
        self.first = self.push({"bot/main.py": "print('one')\n", "config.py": "", "tools/__init__.py": "", "requirements.txt": "a\n", ".gitignore": ".venv/\npersona_data/\n"})
        subprocess.run(["git", "clone", "-q", self.home, self.app], check=True, env=self.env)
        (self.app / "persona_data").mkdir()
        (self.app / "persona_data" / "people.json").write_text("[]")
        for path, body in ((tmp / "bin/systemctl", SYSTEMCTL), (tmp / "bin/sleep", "#!/bin/bash\n"), (self.app / ".venv/bin/pip", '#!/bin/bash\necho "pip $*" >> "$LOG"\n'),
                           (self.app / ".venv/bin/python", f'#!/bin/bash\nexec "{sys.executable}" "$@"\n')):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
            path.chmod(0o755)

    def git(self, *args, at=None):
        return subprocess.run(["git", "-C", str(at or self.home), *args], check=True, env=self.env, capture_output=True, text=True).stdout.strip()

    def push(self, files):
        for name, body in files.items():
            (self.home / name).write_text(body)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")
        return self.git("rev-parse", "HEAD")

    def minute(self):
        """One run of the timer: (what it said, what it did)."""
        self.log.write_text("")
        run = subprocess.run(["bash", str(self.app / "deploy/update.sh")], env=self.env, capture_output=True, text=True, timeout=30)
        assert run.returncode == 0, run.stderr
        return run.stdout.strip(), [line for line in self.log.read_text().splitlines() if not line.startswith("show")]

    @property
    def runs(self):
        return self.git("rev-parse", "HEAD", at=self.app)


@pytest.fixture
def server(tmp_path):
    return Server(tmp_path)


def test_a_push_is_taken_over_once_and_the_friends_data_stays(server):
    assert server.minute() == ("", [])                                                     # nothing new: the bot is left alone
    new = server.push({"bot/main.py": "print('two')\n"})
    said, did = server.minute()
    assert said == f"updated {server.first[:7]} -> {new[:7]}" and did == ["daemon-reload", "restart yunsoo-bot"] and server.runs == new
    assert (server.app / "persona_data/people.json").read_text() == "[]" and (server.units / "yunsoo-bot-update.timer").exists()
    assert server.minute() == ("", [])


def test_new_requirements_are_installed_before_the_restart(server):
    server.push({"requirements.txt": "a\nb\n"})
    did = server.minute()[1]
    assert did[0].startswith("pip install") and did[-1] == "restart yunsoo-bot"


@pytest.mark.parametrize("body, restarts", [("dies = 1\n", 2), ("flaps = 1\n", 2), ("def broken(:\n", 0)])
def test_a_version_that_does_not_run_is_taken_back_until_the_next_push(server, body, restarts):
    bad = server.push({"bot/main.py": body})
    said, did = server.minute()
    assert said.splitlines()[-1] == f"{bad[:7]} does not run: back to {server.first[:7]}" and server.runs == server.first
    assert did.count("restart yunsoo-bot") == restarts                                      # what does not even compile never stops the bot
    assert server.minute() == ("", [])                                                     # not tried again every minute
    assert version.line(server.app).endswith(f"새 버전 {bad[:7]} 은 켜지지 않아서 이전 버전으로 돌아옴")
    good = server.push({"bot/main.py": "print('three')\n"})
    server.minute()
    assert server.runs == good and "켜지지" not in version.line(server.app)


def test_words_and_tests_alone_do_not_restart_the_bot(server):
    (server.home / "tests").mkdir()
    new = server.push({"README.md": "hi", "tests/test_x.py": ""})
    said, did = server.minute()
    assert "no restart" in said and did == [] and server.runs == new


def test_only_one_update_at_a_time(server):
    server.push({"bot/main.py": "print('two')\n"})
    with open(server.app / ".git/update.lock", "w") as held:
        import fcntl
        fcntl.flock(held, fcntl.LOCK_EX)
        assert server.minute() == ("", []) and server.runs == server.first
    assert server.minute()[1]
