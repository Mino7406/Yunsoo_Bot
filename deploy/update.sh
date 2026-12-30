#!/usr/bin/env bash
# Run every minute on the VPS (yunsoo-bot-update.timer): when the branch has moved on GitHub, take it over and restart the bot.
# A version that does not stay up is taken back and left alone until the branch moves on. What it did: journalctl -u yunsoo-bot-update
set -euo pipefail
APP=${APP:-/opt/yunsoo-bot}
UNITS=${UNITS:-/etc/systemd/system}
WATCH_S=30  # this long a new version has to stay up

use() {  # use <commit> <the commit before>: its code, what it needs, its units
  git reset -q --hard "$1" || return 1
  if ! git diff --quiet "$1" "$2" -- requirements.txt; then
    .venv/bin/pip install -q --no-cache-dir -r requirements.txt || return 1
  fi
  cp deploy/yunsoo-bot*.service deploy/yunsoo-bot*.timer "$UNITS/" || return 1
  systemctl daemon-reload
}

stays_up() {  # a bot that dies is started again by systemd, under another PID
  systemctl restart yunsoo-bot || return 1
  sleep 5
  local pid
  pid=$(systemctl show -p MainPID --value yunsoo-bot)
  sleep "$WATCH_S"
  [ "$pid" != 0 ] && [ "$(systemctl show -p MainPID --value yunsoo-bot)" = "$pid" ]
}

compiles() {
  local tmp ok=0
  tmp=$(mktemp -d)
  git archive "$1" | tar -x -C "$tmp" && .venv/bin/python -m compileall -q "$tmp/bot" "$tmp/tools" "$tmp/config.py" || ok=1
  rm -rf "$tmp"
  return $ok
}

main() {
  cd "$APP"
  exec 9>.git/update.lock
  flock -n 9 || exit 0  # an update or install.sh is at it
  local branch old new changed
  branch=$(git rev-parse --abbrev-ref HEAD)
  timeout 50 git fetch -q origin "$branch"
  old=$(git rev-parse HEAD)
  new=$(git rev-parse "origin/$branch")
  [ "$old" != "$new" ] || exit 0
  [ "$(cat .git/update-failed 2>/dev/null || true)" != "$new" ] || exit 0

  changed=$(git diff --name-only "$old" "$new")
  if ! grep -qvE '^(tests/|README\.md$|\.env\.example$|\.git)' <<<"$changed"; then
    git reset -q --hard "$new"
    echo "${new:0:7}: nothing the bot runs has changed, no restart"
  elif compiles "$new" && use "$new" "$old" && stays_up; then
    rm -f .git/update-failed
    echo "updated ${old:0:7} -> ${new:0:7}"
  else
    echo "$new" > .git/update-failed
    echo "${new:0:7} does not run: back to ${old:0:7}"
    if [ "$(git rev-parse HEAD)" != "$old" ]; then
      use "$old" "$new" || true
      systemctl restart yunsoo-bot
    fi
  fi
}

main "$@"  # (at the end, so that bash has read all of this file before an update replaces it)
