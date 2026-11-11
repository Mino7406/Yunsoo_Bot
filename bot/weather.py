"""Weather questions ("날씨 알려줘", "내일 비 와?", "우산 챙겨야 함?", "부산 오늘 추워?"): spotted in chat, answered from
Open-Meteo's free forecast (no key). Korean place names come from a built-in table; other places go through the geocoder."""
import json
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
DEFAULT_PLACE = "서울"

# name -> (latitude, longitude). Open-Meteo's geocoder is poor with Korean names, so the places friends actually say are listed here.
PLACES: dict[str, tuple[float, float]] = {
    "서울": (37.5665, 126.9780), "강남": (37.4979, 127.0276), "홍대": (37.5563, 126.9236), "잠실": (37.5133, 127.1002),
    "신촌": (37.5551, 126.9368), "건대": (37.5404, 127.0692), "여의도": (37.5219, 126.9245), "노원": (37.6542, 127.0568),
    "부산": (35.1796, 129.0756), "해운대": (35.1631, 129.1635), "서면": (35.1579, 129.0597),
    "대구": (35.8714, 128.6014), "인천": (37.4563, 126.7052), "송도": (37.3826, 126.6572), "광주": (35.1595, 126.8526),
    "대전": (36.3504, 127.3845), "울산": (35.5384, 129.3114), "세종": (36.4800, 127.2890),
    "수원": (37.2636, 127.0286), "성남": (37.4200, 127.1265), "판교": (37.3947, 127.1112), "분당": (37.3595, 127.1052),
    "용인": (37.2411, 127.1776), "고양": (37.6584, 126.8320), "일산": (37.6584, 126.7700), "부천": (37.5034, 126.7660),
    "안양": (37.3943, 126.9568), "안산": (37.3219, 126.8309), "화성": (37.1995, 126.8312), "평택": (36.9921, 127.1127),
    "의정부": (37.7381, 127.0337), "남양주": (37.6360, 127.2165), "하남": (37.5393, 127.2149), "광명": (37.4786, 126.8645),
    "시흥": (37.3800, 126.8029), "김포": (37.6152, 126.7156), "파주": (37.7599, 126.7770), "구리": (37.5943, 127.1296),
    "춘천": (37.8813, 127.7298), "강릉": (37.7519, 128.8761), "속초": (38.2070, 128.5918), "원주": (37.3422, 127.9202),
    "청주": (36.6424, 127.4890), "천안": (36.8151, 127.1139), "충주": (36.9910, 127.9259), "아산": (36.7898, 127.0018),
    "전주": (35.8242, 127.1480), "군산": (35.9676, 126.7366), "익산": (35.9483, 126.9577), "목포": (34.8118, 126.3922),
    "여수": (34.7604, 127.6622), "순천": (34.9506, 127.4872), "포항": (36.0190, 129.3435), "경주": (35.8562, 129.2247),
    "구미": (36.1195, 128.3446), "안동": (36.5684, 128.7294), "창원": (35.2279, 128.6811), "김해": (35.2285, 128.8894),
    "진주": (35.1800, 128.1076), "양산": (35.3350, 129.0372), "거제": (34.8806, 128.6211), "통영": (34.8544, 128.4331),
    "제주": (33.4996, 126.5312), "서귀포": (33.2541, 126.5601),
    "도쿄": (35.6762, 139.6503), "오사카": (34.6937, 135.5023), "후쿠오카": (33.5904, 130.4017), "교토": (35.0116, 135.7681),
    "삿포로": (43.0618, 141.3545), "베이징": (39.9042, 116.4074), "상하이": (31.2304, 121.4737), "타이페이": (25.0330, 121.5654),
    "방콕": (13.7563, 100.5018), "하노이": (21.0285, 105.8542), "다낭": (16.0544, 108.2022), "싱가포르": (1.3521, 103.8198),
    "뉴욕": (40.7128, -74.0060), "엘에이": (34.0522, -118.2437), "런던": (51.5072, -0.1276), "파리": (48.8566, 2.3522),
    "시드니": (-33.8688, 151.2093),
}
_ALIASES = {"서울시": "서울", "서울특별시": "서울", "부산시": "부산", "인천시": "인천", "대구시": "대구", "대전시": "대전",
            "광주시": "광주", "울산시": "울산", "제주도": "제주", "제주시": "제주", "동경": "도쿄", "토쿄": "도쿄", "삿뽀로": "삿포로",
            "타이베이": "타이페이", "대만": "타이페이", "엘에": "엘에이", "la": "엘에이", "일본": "도쿄", "뉴욕시": "뉴욕"}

# ---- spotting the question ------------------------------------------------------------------------------------------------
_WORD_RE = re.compile(
    r"날씨|날시|기온|일기\s?예보|기상\s?예보|"
    r"(?<![가-힣])(?:비|눈)\s?(?:와|올|오[냐나는려니면]|옴|오려|내[려릴]|올까|와서|오고)|"
    r"소나기|장마|태풍|"
    r"우산|양산|(?<![가-힣])(?:춥|추워|추우|추운|추움|더워|더운|더움|덥|따뜻|따숩|쌀쌀|시원)|"
    r"미세\s?먼지|초미세|황사|자외선|체감|습도|"
    r"몇\s?도|영하|영상|바람\s?(?:세|많|불|심)|"
    r"겉옷|패딩|반팔|긴팔|외투|코트|옷\s?(?:뭐|어떻게|두껍|얇)")
# a question or a request, not just a remark ("날씨 좋다" is chat)
_ASK_RE = re.compile(
    r"알려|알려줘|말해|보여|어때|어떰|어떻|어떄|어떠|어캐|어케|뭐임|뭐냐|뭐야|뭔데|뭐[ㄴ]?지|몇|있어|있냐|있음|있나|있을까|해줘|해봐|좀|궁금|확인|검색|찾아|"
    r"\?|？|[냐나니까가]\s*[?？]?$|[냐나니까]\s*[ㅋㅎ?？!~.]*$|ㅁ\s*[?？]|음\s*[?？]|함\s*[?？]|됨\s*[?？]|ㄱ$|ㅊㅊ|ㅇㅋ\??$|"
    r"[ㄴ는]지|할까|될까|갈까|가져가|챙겨|입고|입어|입을|맞아|맞냐|맞음")
_CHAT_ONLY_RE = re.compile(r"날씨\s?(?:좋|굿|개좋|미쳤|지렸|ㅅㅂ|시1발|씨발|왜\s?이|진짜\s?좋|너무\s?(?:좋|덥|춥)).{0,6}$")
_FEATURE_RE = re.compile(r"기능|할\s?수\s?있|가능|돼\??$|되냐|됨\??$|되나|알려주는|알려줄\s?수")

_STOP = {"오늘", "내일", "모레", "글피", "어제", "지금", "현재", "요즘", "이번", "다음", "주말", "주", "아침", "점심", "저녁", "밤", "낮", "새벽",
         "퇴근", "출근", "그럼", "근데", "혹시", "진짜", "정말", "좀", "여기", "우리", "거기", "저기", "윤수봇", "윤수", "하이", "야", "아", "오",
         "이제", "지금은", "오늘은", "내일은", "아까", "방금", "그리고", "일단", "다시", "한번", "그냥", "막", "또", "되게", "엄청", "너무", "많이",
         "밖에", "밖", "집", "회사", "학교", "ㅇㅇ", "ㅋㅋ", "ㅎㅎ", "근처", "동네", "쪽", "이쪽", "그쪽", "알려줘", "알려", "말해줘", "뭐임", "어때", "어떰",
         "비", "눈", "오는지", "오냐", "와", "올까", "기온", "날씨", "우산", "미세먼지", "그", "이", "저", "내", "니", "너", "나", "오늘의"}
_PARTICLE_RE = re.compile(r"(?:에서의|에서|에는|에도|으로|까지|부터|쪽은|쪽|의|에|은|는|이|가|도|랑|이랑|한테|만)$")
_TOKEN_RE = re.compile(r"[가-힣A-Za-z]{2,10}")


@dataclass(frozen=True)
class WeatherRequest:
    place: str | None   # the place named in the message (None = default place)
    day: int            # days from today (0 = today, 1 = tomorrow ...)
    week: bool = False  # "이번 주", "주간 날씨": several days
    focus: str = ""     # "rain" | "temp" | "dust" | "umbrella" | "clothes" | "" — what was really asked (the answer leads with it)
    feature_q: bool = False  # "날씨 알려주는 기능 있어?"


def _day_of(text: str) -> tuple[int, bool]:
    if re.search(r"이번\s?주|주간|일주일|한\s?주|주말|며칠|앞으로", text):
        return 0, True
    if re.search(r"글피", text):
        return 3, False
    if re.search(r"모레|내일모레|낼모레", text):
        return 2, False
    if re.search(r"내일|낼|명일|tomorrow", text):
        return 1, False
    return 0, False


def _focus_of(text: str) -> str:
    if re.search(r"우산|양산", text):
        return "umbrella"
    if re.search(r"미세\s?먼지|초미세|황사", text):
        return "dust"
    if re.search(r"(?<![가-힣])(?:비|눈)\s?(?:와|올|오|옴|내)|소나기|장마|태풍", text):
        return "rain"
    if re.search(r"겉옷|패딩|반팔|긴팔|외투|코트|옷", text):
        return "clothes"
    if re.search(r"춥|추워|추우|추운|추움|더워|더운|더움|덥|쌀쌀|시원|따뜻|몇\s?도|기온|체감|영하|영상", text):
        return "temp"
    return ""


def _place_of(text: str) -> str | None:
    """The place named next to the weather word ("부산 날씨", "내일 대전 비 와?", "도쿄는 지금 춥냐"), or None."""
    low = text.lower()
    for name in sorted(list(PLACES) + list(_ALIASES), key=len, reverse=True):  # a known place anywhere in the sentence
        if name in low and re.search(rf"(?<![가-힣]){re.escape(name)}(?:시|도)?(?![가-힣]{{2}})|{re.escape(name)}(?:에서|은|는|이|가|의|쪽|에|도|랑)", low):
            return _ALIASES.get(name, name)
    m = _WORD_RE.search(text)
    if not m:
        return None
    before = text[:m.start()].split()
    for tok in reversed(before[-2:]):  # an unlisted place right before the weather word: handed to the geocoder
        tok = _PARTICLE_RE.sub("", tok.strip("?!~.,"))
        if len(tok) >= 2 and _TOKEN_RE.fullmatch(tok) and tok not in _STOP and not re.search(r"[ㅏ-ㅣㄱ-ㅎ]", tok) and not _WORD_RE.search(tok):
            if re.fullmatch(r"[가-힣]{2,4}", tok) and not re.search(r"(?:시|군|구|동|읍|면|도|섬|산|항|역|공항|랜드|월드)$", tok):
                return None  # an ordinary word, not obviously a place: the default place
            return tok
    return None


def detect_weather_request(text: str) -> WeatherRequest | None:
    text = (text or "").strip()
    if not text or len(text) > 80 or not _WORD_RE.search(text) or _CHAT_ONLY_RE.search(text):
        return None
    feature = bool(_FEATURE_RE.search(text)) and bool(re.search(r"날씨|일기\s?예보", text))
    if not (_ASK_RE.search(text) or feature):
        return None
    # "비" / "눈" / "춥" words alone are ordinary talk in a game chat; they need a question around them (a "?" or an asking ending)
    strong = re.search(r"날씨|날시|기온|일기\s?예보|기상\s?예보|미세\s?먼지|초미세|황사|우산|몇\s?도|체감|습도|자외선", text)
    if not strong and not re.search(r"[?？]|[냐나니까음함]\s*[ㅋㅎ?？!~.]*$|올까|올지|와\?|어때|어떰", text):
        return None
    day, week = _day_of(text)
    return WeatherRequest(place=_place_of(text), day=day, week=week, focus=_focus_of(text), feature_q=feature)


# ---- fetching ---------------------------------------------------------------------------------------------------------------
_WMO = {0: "맑음", 1: "대체로 맑음", 2: "구름 조금", 3: "흐림", 45: "안개", 48: "안개", 51: "이슬비", 53: "이슬비", 55: "이슬비",
        56: "얼어붙는 이슬비", 57: "얼어붙는 이슬비", 61: "비", 63: "비", 65: "강한 비", 66: "얼어붙는 비", 67: "얼어붙는 비",
        71: "눈", 73: "눈", 75: "강한 눈", 77: "싸락눈", 80: "소나기", 81: "소나기", 82: "강한 소나기", 85: "눈 소나기", 86: "눈 소나기",
        95: "뇌우", 96: "우박 동반 뇌우", 99: "우박 동반 뇌우"}
_WEEKDAY = "월화수목금토일"
_cache: dict[tuple, tuple[float, str]] = {}
CACHE_S = 600


class WeatherError(Exception):
    pass


def _get(url: str, params: dict) -> dict:
    full = url + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(full, headers={"User-Agent": "yunsoo-weather/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        raise WeatherError(str(e)) from e


def locate(place: str | None) -> tuple[str, float, float] | None:
    """(display name, lat, lon). Table first; otherwise the geocoder (largest match). None = unknown place."""
    name = place or DEFAULT_PLACE
    key = _ALIASES.get(name.lower(), _ALIASES.get(name, name))
    if key in PLACES:
        lat, lon = PLACES[key]
        return key, lat, lon
    try:  # OpenStreetMap knows Korean towns down to the 읍/면/동 ("왜관읍", "칠곡군"), which Open-Meteo's geocoder does not
        osm = _get("https://nominatim.openstreetmap.org/search",
                   {"q": name, "format": "json", "limit": 5, "accept-language": "ko", "countrycodes": "kr"})
        if not osm:
            osm = _get("https://nominatim.openstreetmap.org/search", {"q": name, "format": "json", "limit": 5, "accept-language": "ko"})
        if osm:
            best = max(osm, key=lambda r: float(r.get("importance") or 0))
            return name, float(best["lat"]), float(best["lon"])
    except (WeatherError, KeyError, ValueError):
        pass
    data = _get("https://geocoding-api.open-meteo.com/v1/search", {"name": name, "count": 5, "language": "ko"})
    found = [r for r in data.get("results", []) if r.get("latitude") is not None]
    if not found:
        return None
    best = max(found, key=lambda r: (r.get("country_code") == "KR", r.get("population") or 0))
    return best.get("name") or name, best["latitude"], best["longitude"]


def _day_label(d: datetime, offset: int) -> str:
    return {0: "오늘", 1: "내일", 2: "모레"}.get(offset, f"{d.month}/{d.day}({_WEEKDAY[d.weekday()]})")


def _dust_grade(pm10: float | None, pm25: float | None) -> str:
    """Korea's four grades (좋음/보통/나쁨/매우나쁨), the worse of PM10 and PM2.5."""
    def grade(v, cuts):
        return 0 if v is None else sum(v > c for c in cuts)
    g = max(grade(pm10, (30, 80, 150)), grade(pm25, (15, 35, 75)))
    return ("좋음", "보통", "나쁨", "매우 나쁨")[g]


def fetch_facts(req: WeatherRequest) -> str:
    """The numbers, as plain lines for the model to speak from. Raises WeatherError (service down) or LookupError (unknown place)."""
    key = (req.place, req.day, req.week)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_S:
        return hit[1]
    loc = locate(req.place)
    if loc is None:
        raise LookupError(req.place or "")
    name, lat, lon = loc
    data = _get("https://api.open-meteo.com/v1/forecast", {
        "latitude": lat, "longitude": lon, "timezone": "Asia/Seoul", "forecast_days": 7, "wind_speed_unit": "ms",
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,apparent_temperature_max,apparent_temperature_min,"
                 "precipitation_probability_max,precipitation_sum,wind_speed_10m_max,uv_index_max"})
    dust = None
    try:
        air = _get("https://air-quality-api.open-meteo.com/v1/air-quality",
                   {"latitude": lat, "longitude": lon, "timezone": "Asia/Seoul", "current": "pm10,pm2_5"})
        c = air.get("current") or {}
        dust = (c.get("pm10"), c.get("pm2_5"))
    except WeatherError:
        pass
    cur, daily = data.get("current") or {}, data.get("daily") or {}
    today = datetime.now(KST)
    lines = [f"장소: {name}", f"기준 시각: {today:%Y-%m-%d %H:%M} (한국 시간)"]
    n = len(daily.get("time", []))

    def day_line(i: int) -> str:
        d = datetime.fromisoformat(daily["time"][i])
        pop, rain = daily["precipitation_probability_max"][i], daily["precipitation_sum"][i]
        s = (f"{_day_label(d, i)}: {_WMO.get(daily['weather_code'][i], '알 수 없음')}, 최저 {daily['temperature_2m_min'][i]:.0f}도 "
             f"최고 {daily['temperature_2m_max'][i]:.0f}도")
        if pop is not None:
            s += f", 강수확률 {pop:.0f}%"
        if rain:
            s += f", 예상 강수량 {rain:.1f}mm"
        return s
    if req.day == 0 and cur:
        lines.append(f"지금: {_WMO.get(cur.get('weather_code'), '알 수 없음')}, {cur['temperature_2m']:.0f}도 (체감 {cur['apparent_temperature']:.0f}도), "
                     f"습도 {cur['relative_humidity_2m']:.0f}%, 바람 {cur['wind_speed_10m']:.1f}m/s"
                     + (f", 지금 내리는 비 {cur['precipitation']}mm" if cur.get("precipitation") else ""))
    if req.week:
        lines += [day_line(i) for i in range(min(n, 5))]
    else:
        i = min(req.day, n - 1)
        lines.append(day_line(i))
        lines.append(f"체감 최저 {daily['apparent_temperature_min'][i]:.0f}도 / 체감 최고 {daily['apparent_temperature_max'][i]:.0f}도, "
                     f"최대 바람 {daily['wind_speed_10m_max'][i]:.1f}m/s, 자외선 지수 {daily['uv_index_max'][i]:.0f}")
    if dust and any(v is not None for v in dust) and req.day == 0:
        lines.append(f"미세먼지: {_dust_grade(*dust)} (PM10 {dust[0]}, 초미세 PM2.5 {dust[1]})")
    text = "\n".join(lines)
    _cache[key] = (time.time(), text)
    return text


FOCUS_HINT = {
    "umbrella": "우산이 필요한지 강수확률·강수량을 보고 '챙겨' / '안 챙겨도 됨'으로 먼저 단정해라.",
    "rain": "비·눈이 오는지 강수확률·강수량으로 먼저 단정해라.",
    "temp": "춥거나 더운지 기온(체감 포함)으로 먼저 단정하고 숫자를 말해라.",
    "dust": "미세먼지 등급을 먼저 말해라. 자료에 미세먼지가 없으면 모른다고 해라.",
    "clothes": "기온·체감·바람을 보고 뭘 입어야 하는지 한마디로 말해라.",
}


def prompt_extra(req: WeatherRequest, unknown_place: str = "") -> str:
    """Extra instructions for the model that speaks the facts in 윤수's voice."""
    extra = ("친구가 날씨를 물었다. [자료]의 장소·날짜·기온·강수확률·미세먼지만 그대로 정확하게 말해라. 자료에 없는 건 지어내지 마라. "
             "물은 것(오늘/내일, 비 여부, 기온 등)에 먼저 답하고 숫자는 핵심만, 1~2줄. 날씨 앱 말투(~입니다) 금지, 윤수 말투로 툭.\n")
    if req.place is None:
        extra += "장소를 말 안 했으니 서울 기준이다. 다른 동네면 말해 달라고 짧게 덧붙여도 된다.\n"
    if req.focus in FOCUS_HINT:
        extra += FOCUS_HINT[req.focus] + "\n"
    if req.week:
        extra += "며칠치를 물었으니 날짜별로 다 읊지 말고 비 오는 날과 제일 춥거나 더운 날만 짚어라.\n"
    if req.feature_q:
        extra += "날씨 알려주는 기능이 있냐고 물었다. '있음'이라고 인정하고 바로 지금 날씨를 보여줘라.\n"
    return extra
