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

## 이터널 리턴 전적 (dak.gg)

`하이 윤수` 대화 중에 "이리 내 전적 어때", "이터리 티어 몇임", "이리 얼마나 했지", "이리 모스트 뭐임", "이리 듀오 누구랑 많이 함"처럼
**게임 이름 + 조회 표현**이 같이 있으면 dak.gg(`er.dakgg.io`, 키 없음)에서 가져와 이미지 카드로 올리고 윤수 말투로 한마디 한다.
조회가 안 되거나 닉네임을 모르면 에러 말투 없이 귀찮다는 듯 거절한다.

- 닉네임 연결: `persona_data/er_players.json` (깃에 안 올라감)
  `[{"discord_id": 123, "name": "김성준", "nicknames": ["좝살떡"], "aliases": ["성준"]}]`
- 카드 한글 폰트: 서버는 `fonts-nanum` (deploy/install.sh 가 설치), 윈도우는 맑은 고딕.
- 비공식 API라 dak.gg 가 바꾸면 멈출 수 있음. 이미지·이름 데이터는 `cache/er/` 에 캐시.

## 자연스럽게 이어지는 대화

- `하이 윤수`로 부르지 않아도 봇 메시지에 **디스코드 답장**을 달거나 **@멘션**하면 언제든 대화가 다시 열린다.
- 최근 40줄을 읽고 대화 흐름(누가 뭘 물었고 봇이 뭐라 했는지)을 이어서 답한다. 길이는 내용에 맞춘다 (잡담은 한 줄, 질문·설명은 2~3줄).
- 대화가 끝나면(작별/꺼져) 무슨 얘기를 했는지 1~3줄로 요약해 채널별로 `persona_data/conversation_memory.json` 에 최근 8개까지 저장하고,
  다음 대화 프롬프트에 "네 기억"으로 보여 준다 ("어제 이리 하기로 했잖음" 같은 이어가기, `bot/memory.py`).

## 먼저 말 걸기

호출 없이도 평균 2 ~ 3시간에 한 번(새벽 1 ~ 9시 제외) 🦆 / 엄 / GIF / 한마디를 던지고, 3~5분 동안 누가 받으면 이어서 대화한다.
아무도 안 받으면 작별 인사 없이 조용히 닫힌다. 끄려면 `persona_data/settings.json` 에 `"unprompted_enabled": false`.

## 학습 방식 요약

- 👍/🦆/😂 반응 받은 답, 진짜 윤수의 새 말: 예시로 저장 (`learned.jsonl`).
- 답 뒤에 친구들이 계속 말을 이어준 대화: "잘 이어진 대화"로 저장 (`flowed`), "뭔소리" 반응은 "이런 말 하지 마" 목록으로 (`bot/flow.py`).
- 친구들끼리 주고받는 대화: 2분에 한 번꼴 이하, 최대 300개까지 `friends_chat.jsonl` 에 쌓아 말 이어가는 방식·화제 참고용으로만 프롬프트에 보여 줌 (윤수의 말로는 학습하지 않음, `bot/friendchat.py`).
