# Yunsoo_Bot

친구 말투를 흉내 내는 디스코드 채팅봇. 지정한 채널에서 `하이 윤수`(또는 `하이 엄윤수`, `하이 우윤수`, `하이 윤수봇`)로 부르면
대화에 끼고, 5~10분 조용하면 작별 인사를 하고 빠진다. 친구들이 봇 답에 👍/🦆/😂 반응을 달면 그 답을 배우고, 👎는 피한다.
진짜 친구가 채널에서 말하면 그 말도 계속 배운다.

개인 대화 데이터(`data/`, `persona_data/`, `eval/out/`, 카톡 `.txt`)와 `.env`는 저장소에 올리지 않는다.

## 구성

| 경로 | 역할 |
|---|---|
| `collect_discord.py` | 디스코드 채널 과거 기록에서 대상 유저 메시지 수집 → `data/` |
| `persona/` | 카톡·디스코드 원본 → 말투 자료(`persona_data/`) 생성 |
| `bot/` | 봇 본체: 호출 감지, 대화 모드, 예시 검색, LLM 호출, 학습 |
| `eval/compare.py` | 학습에 안 쓴 실제 대화로 "진짜 답 vs 봇 답" 비교 |
| `deploy/` | VPS 설치 스크립트와 systemd 서비스 |

## 로컬 실행

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # 리눅스: .venv/bin/pip
cp .env.example .env                            # 토큰과 키 채우기
python -m persona.build --kakao <카톡.txt> --discord data/*.jsonl --out persona_data
python -m pytest
python -m bot.main
```

`.env`의 주요 값: `DISCORD_TOKEN`, `LLM_PROVIDER`(`claude` 또는 `gemini`), `ANTHROPIC_API_KEY` / `GEMINI_API_KEY`,
`BOT_CHANNEL_ID`(봇이 동작할 채널 또는 서버 ID, 쉼표로 여러 개). 빠른 테스트용으로 `SESSION_TIMEOUT_RANGE=20,30`.

말투 조정은 `persona_data/style_guide.md`(다시 빌드해도 안 덮어씀), GIF 확률 등은 `persona_data/settings.json`.

## 서버 배포 (Debian VPS)

```bash
git push origin main
ssh yunsoo-vps 'mkdir -p /opt/yunsoo-bot'
scp .env yunsoo-vps:/opt/yunsoo-bot/.env
scp -r persona_data yunsoo-vps:/opt/yunsoo-bot/
ssh yunsoo-vps 'bash -s' < deploy/install.sh
```

코드만 바뀌었으면 push 후 마지막 줄만 다시 실행. 로그: `ssh yunsoo-vps 'journalctl -u yunsoo-bot -f'`.
서버에서 배운 내용은 서버의 `persona_data/learned.jsonl`, `disliked.json`에 쌓인다 — 로컬에서 `persona_data/`를 다시 올릴 때 덮어쓰지 않게 주의.
