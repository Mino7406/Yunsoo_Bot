#!/usr/bin/env bash
# Run on the VPS as root. Safe to run again (updates code, keeps .env and persona_data/). Once is enough: from then on
# yunsoo-bot-update.timer takes over whatever is pushed (update.sh).
set -euo pipefail
APP=/opt/yunsoo-bot
REPO=git@github.com:Mino7406/Yunsoo_Bot.git  # the VPS reads it with a deploy key
BRANCH=${BRANCH:-main}

main() {
  command -v git >/dev/null && python3 -c "import ensurepip" >/dev/null 2>&1 || {
    apt-get update -qq
    apt-get install -y -qq git python3-venv
  }

  # Korean font for the Eternal Return stat cards (Pillow draws them on the server)
  [ -f /usr/share/fonts/truetype/nanum/NanumGothic.ttf ] || { apt-get update -qq; apt-get install -y -qq fonts-nanum; }

  mkdir -p "$APP"
  cd "$APP"
  if [ ! -d .git ]; then
    # the dir may already hold .env and persona_data/ (copied first), so init in place instead of cloning
    git init -q
    git remote add origin "$REPO"
  fi
  exec 9>.git/update.lock
  flock 9  # not while update.sh is at it
  git fetch -q origin "$BRANCH"
  git checkout -q -B "$BRANCH" "origin/$BRANCH"
  git reset -q --hard "origin/$BRANCH"
  rm -f .git/update-failed

  [ -d .venv ] || python3 -m venv .venv
  .venv/bin/pip install -q --no-cache-dir --upgrade pip
  .venv/bin/pip install -q --no-cache-dir -r requirements.txt

  cp deploy/yunsoo-bot*.service deploy/yunsoo-bot*.timer /etc/systemd/system/
  systemctl daemon-reload
  systemctl enable -q yunsoo-bot
  systemctl restart yunsoo-bot
  systemctl enable -q --now yunsoo-bot-update.timer
  sleep 5
  systemctl --no-pager --lines=5 status yunsoo-bot
  systemctl --no-pager list-timers yunsoo-bot-update.timer
}

main "$@" </dev/null  # (all of it is read before it runs: it may come through a pipe, and it replaces its own file)
