# Yunsoo_Bot

친구(윤수) 말투를 흉내 내는 디스코드 채팅봇. 말투만 따라 하는 게 아니라 게임 전적·패치노트·쿠폰·날씨 같은 걸 물어보면 직접 찾아서 윤수 말투로 알려주고,
채팅에서 친구들의 말·밈·사실을 계속 배운다.

개인 대화 데이터(`data/`, `persona_data/`, `eval/out/`, 카톡 `.txt`)와 `.env`는 저장소에 올리지 않는다.

## 이런 걸 한다

### 대화
- 지정한 채널에서 `하이 윤수`(또는 `하이 엄윤수`, `하이 우윤수`, `하이 윤수봇`)로 부르거나, 봇 메시지에 **답장**·**@멘션**하면 대화에 낀다. 5~10분 조용하면 작별 인사를 하고 빠진다.
- 최근 40줄을 읽고 흐름을 이어서 답한다. 길이는 내용에 맞춘다 (잡담은 한 줄, 질문·설명은 2~3줄).
- 봇 자신에게 한 말이 아니면 끼어들지 않는다. 이름이 불리면 조용히 넘어가지 않는다.
- 대화가 끝나면 채널별로 1~3줄 요약을 `conversation_memory.json` 에 저장해 다음 대화에 "네 기억"으로 쓴다 (`bot/memory.py`).
- 모르는 건 웹 전체를 검색해서 출처로 확인된 것만 말하고 그 링크를 붙인다. 확인이 안 되면 공식·전적 사이트·위키에서 한 번 더 찾고, 그래도 없으면 모르겠다고 한다. 틀린 전제는 바로잡는다.
- GIF·이모지·서버 스티커를 확률적으로 섞어 쓴다. 친구가 스티커를 달라고 하면 반드시 보낸다. `/설정` 으로 확률·켜고 끄기·중지.
- 먼저 말 걸기: 호출 없이도 평균 3.5시간에 한 번(2.5~4.5시간, 01~09시 제외) 이모지(주로 물음표 이렘, 가끔 🦆)/엄/GIF/스티커/한마디를 던진다. 그 사이 채널에 실제 대화가 쌓였을 때만 하고, 최근에 한 말은 반복하지 않는다. 종류별 비율(기본 이모지 32·스티커 4·GIF 20·한마디 20·엄 24)은 `/설정` > AI 설정 > 자발적 발언 비율에서, 끄기는 같은 화면의 자발적 발언 스위치로.

### 게임 (`bot/games/`, `bot/er/`)
- **이터널 리턴**: 닉네임·티어·모스트·듀오 전적을 dak.gg 에서 가져와 이미지 카드로 올린다 ("이리 내 전적 어때").
- **그 밖의 게임 전적 카드**: 롤(Riot API), 발로란트(HenrikDev), 오버워치(넥슨 홈페이지, 없으면 OverFast), 메이플스토리(넥슨 오픈 API), 워프레임(계정 코드), 스팀 플레이타임. 최근 판·티어·많이 쓴 캐릭터를 게임 그림과 함께 한 장에 그리고(1120×712, 디스코드에서 누르지 않아도 읽히는 크기), 카드 밑에 윤수 말투 한마디가 붙는다. 메이플만 게임 안 장비창·글꼴을 본뜬 따로 만든 모양이다 (`maplecard.py`).
- **전적 선택지**: 롤·발로란트·오버워치·이터널 리턴 카드 밑에는 버튼이 붙어 솔랭·자랭·칼바람, 경쟁전·데스매치, 빠른 대전·시즌, 랭크·코발트처럼 골라 볼 수 있다. 누구나 누를 수 있고 봇을 껐다 켜도 눌린다 (`recordtabs.py`). 버튼 그림(`assets/tabs/`)은 처음 켤 때 봇 이모지로 한 번 올린다.
- **이름만으로 찾기**: "가람 오버워치 보여줘"처럼 "전적"이라는 말이 없어도 되고, 이름 뒤에 이·씨·님·형·꺼 같은 말이 붙어도 알아듣는다 (`asking.py`, `bot/names.py`).
- **명단에 없는 사람**: 모르는 사람의 전적을 물으면 닉을 물어보고, 답한 닉으로 전적이 나오면 그 사람 것으로 외운다 (`newcomers.py`).
- **등록 현황**: `/설정` 의 등록 현황에서 누가 어떤 게임에 어떤 계정으로 등록됐는지 전부 보고 txt로 받는다. **수정**을 누르면 사람을 골라 게임별 닉을 고치거나 지우고 이름을 바꾼다 (관리자만). 서버에서는 `python3 tools/account_list.py /opt/yunsoo-bot`. 채팅에서는 "가람이랑 지우 계정 알려줘".
- **이어서 보기**: 전적이 나온 뒤에는 게임 이름 없이 "가람이도 보여줘", "가람이도 전적 보여줘", "윤수 프로필도 보여줘", "내꺼도", "가람이는?"처럼만 해도 같은 게임(같은 모드)으로 보여 준다 (`asking.follow_up`). 10분 안에만 된다.
- **윤수와 비교**: 스팀 카드 아래 한마디에서 "나보다 많네" 같은 말은 진짜 윤수의 지금 기록과 대 본 것만 나간다 (`games/versus.py`).
- **전적 메뉴**: 게임 이름 없이 "전적 보여줘", "가람이 전적 보여줘"라고만 하면 고르는 메뉴가 뜬다. 외워 둔 계정은 바로 보고, 계정 추가·다른 사람 보기·닉으로 찾기를 할 수 있다. 부른 사람만 누를 수 있고, 전적이 올라가거나 3분이 지나면 메뉴는 지워진다 (`recordmenu.py`).
- **스팀**: "가람이 스팀 보여줘"처럼 이름만 말하면 외워 둔 프로필에서 찾는다. 프로필 링크와 이름을 같이 말하면 여러 명을 한 번에 외운다 (`steambook.py`).
- **게임 계정 연결**: 친구가 "내 오버워치이름은 Mino#31848 인데 전적 알려줘" 처럼 말하면 LLM 이 읽어 저장하고, 같은 말에 바로 조회까지 한다. 모르는 계정은 주인에게 되묻고, 아니라고 하면 잘못된 데이터를 지운다.
- **패치노트·점검·이벤트·쿠폰**: 공지를 카드(색 띠, 제목, 날짜, "내용 보기" 버튼, 게임 로고)로 자동 알림. 채팅에서 "옵치 패치노트 보여줘", "이리 쿠폰 보여줘", "다시 보여줘", 게임 이름만 말하기("오버워치도")도 알아듣는다. 지원: 이터널 리턴, 메이플, 젠레스 존 제로, 명조, 롤, 발로란트, 오버워치, 워프레임.
- 워프레임 현재 상태, 게임 용어 질문에는 전문가 모드(정확한 이름·수치)로 답한다.

### 그 밖
- **날씨**: Open-Meteo, 작은 읍·군은 OpenStreetMap 으로 찾는다.
- **링크 읽기**: 친구가 준 링크(스팀 프로필 등)를 열어 읽고 말해 준다.

### 학습
- 👍/🦆/😂 반응 받은 답, 진짜 윤수의 새 말 → 예시로 저장 (`learned.jsonl`). 👎, "뭔소리" 반응은 "이런 말 하지 마" 목록 (`disliked.json`, `bot/flow.py`).
- 답 뒤에 대화가 잘 이어졌으면 "잘 이어진 대화"로 저장.
- 채팅에서 사실을 배운다 ("기억해" 없이도): 원문 인용 검증을 통과한 본인 발언은 저장, 나머지는 승인 대기 (`bot/factlearn.py`).
- 디시 갤러리에서 밈을 배우고 자동 승인해서 바로 쓴다 (틀린 뜻은 `learned_memes.json` 에서 `approved: false`) (`bot/memes.py`). 갤러리 글을 읽어 주지는 않는다.
- 친구들끼리의 대화는 말 이어가는 방식·화제 참고용으로만 쌓는다 (`friends_chat.jsonl`, 윤수의 말로는 학습하지 않음).

## 구성

| 경로 | 역할 |
|---|---|
| `bot/main.py` | 봇 본체: 이벤트 처리, 호출 감지, 알림 루프 |
| `bot/responder.py`, `persona.py`, `llm.py` | 프롬프트 조립, 예시 검색, Claude/Gemini 호출 |
| `bot/session.py`, `engage.py`, `memory.py` | 대화 모드, 끼어들기 판단, 대화 기억 |
| `bot/unprompted.py`, `settings_ui.py` | 먼저 말 걸기, `/설정` |
| `bot/er/` | 이터널 리턴 전적·카드·쿠폰·패치노트 |
| `bot/games/` | 그 밖의 게임 어댑터, 계정 연결, 카드, 공지 |
| `bot/weather.py`, `webread.py`, `steam.py` | 날씨, 링크 읽기, 스팀 |
| `bot/learning.py`, `factlearn.py`, `flow.py`, `memes.py`, `friendchat.py` | 학습 |
| `collect_discord.py` | 디스코드 과거 기록에서 대상 유저 메시지 수집 → `data/` |
| `persona/` | 카톡·디스코드 원본 → 말투 자료(`persona_data/`) 생성 |
| `eval/compare.py` | 학습에 안 쓴 실제 대화로 "진짜 답 vs 봇 답" 비교 |
| `tools/` | 보조 스크립트 (`review_chat.py`, `steam_sync.py`) |
| `deploy/` | VPS 설치 스크립트와 systemd 서비스 |
| `tests/` | pytest |

## 로컬 실행

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # 리눅스: .venv/bin/pip
cp .env.example .env                            # 토큰과 키 채우기
python -m persona.build --kakao <카톡.txt> --discord data/*.jsonl --out persona_data
python -m pytest
python -m bot.main
```

`.env` 값:

| 이름 | 설명 |
|---|---|
| `DISCORD_TOKEN` | 봇 토큰 |
| `LLM_PROVIDER` | `claude`(기본 모델 `claude-haiku-5-5`) 또는 `gemini`, `LLM_MODEL` 로 모델 지정 |
| `ANTHROPIC_API_KEY` / `GEMINI_API_KEY` | 선택한 제공자의 키 |
| `BOT_CHANNEL_ID` | 봇이 동작할 채널 또는 서버 ID (쉼표로 여러 개) |
| `NEWS_CHANNEL_ID` | 소식 자동 공지(패치노트·점검·쿠폰)가 올라올 채널 ID (쉼표로 여러 개, 기본 1570271993004032020) |
| `TARGET_USER_ID` | 말투를 흉내 낼 진짜 윤수의 유저 ID |
| `RIOT_API_KEY` | (선택) 롤 전적 카드 (아케이드봇과 같은 값). 없으면 op.gg 요약 카드 |
| `HENRIK_API_KEY` | (선택) 발로란트 카드. 없으면 링크만 |
| `NEXON_API_KEY` | (선택) 메이플 캐릭터 카드. 없으면 공식 랭킹 카드만 |
| `STEAM_API_KEY` | (선택) 스팀 플레이타임 카드 |

빠른 테스트용으로 `SESSION_TIMEOUT_RANGE=20,30`.

말투 조정은 `persona_data/style_guide.md`(다시 빌드해도 안 덮어씀), 확률 등은 `persona_data/settings.json` 또는 `/설정`.
이터널 리턴 닉네임 연결은 `persona_data/er_players.json`:
`[{"discord_id": 123, "name": "김성준", "nicknames": ["좝살떡"], "aliases": ["성준"]}]`

## 서버 배포 (Debian VPS, systemd)

```bash
git push origin main
ssh yunsoo-vps 'mkdir -p /opt/yunsoo-bot'
scp .env yunsoo-vps:/opt/yunsoo-bot/.env
scp -r persona_data yunsoo-vps:/opt/yunsoo-bot/
ssh yunsoo-vps 'bash -s' < deploy/install.sh
```

마지막 줄은 처음 한 번만 실행하면 된다. 그 뒤로는 `main` 에 push 하면 서버가 1분 안에 알아서 받아 봇을 다시 켠다 (`yunsoo-bot-update.timer` → `deploy/update.sh`).
새 버전이 켜지지 않으면 이전 버전으로 되돌리고, 다음 push 까지 그 버전은 건너뛴다. README 나 테스트만 바뀌면 다시 켜지 않는다. 지금 도는 버전은 `/설정` 첫 화면에 나온다.
로그: `ssh yunsoo-vps 'journalctl -u yunsoo-bot -f'`, 업데이트 기록은 `journalctl -u yunsoo-bot-update`. 자동 업데이트 끄기: `systemctl disable --now yunsoo-bot-update.timer`.
`install.sh` 는 카드용 한글 폰트(`fonts-nanum`)도 설치한다 (윈도우는 맑은 고딕).
서버에서 배운 내용은 서버의 `persona_data/` (`learned.jsonl`, `disliked.json` 등)에 쌓인다 — 로컬에서 `persona_data/` 를 다시 올릴 때 덮어쓰지 않게 주의.

## 주의

- 전적·공지 소스(dak.gg, op.gg, Blizzard 등)는 비공식 API·페이지라 사이트가 바뀌면 멈출 수 있다. 소스가 죽으면 에러 말투 없이 짧게 알리고 넘어간다. 이미지·이름 데이터는 `cache/er/` 등에 캐시된다.
- 혐오 표현 차단 목록은 로컬 파일로만 두고 깃에 올리지 않는다 (파일이 없으면 필터 없이 동작).
