"""네이버 데이터랩(NAVER API HUB 검색어 트렌드) 연동 도우미.

- 공식 API만 쓴다: POST https://naverapihub.apigw.ntruss.com/search-trend/v1/search
- 키(NAVER_HUB_API_KEY_ID / NAVER_HUB_API_KEY)가 없거나 호출이 실패하면 예외 없이 빈 결과를 돌려준다.
  (chat_signals.py와 같은 fallback 방식 — 앱과 자동 발행이 멈추지 않는다.)
- 응답은 절대 검색량이 아니라 "기간 내 최댓값=100" 상대 비율(ratio)이다.
  한 요청 안의 키워드끼리만 같은 기준으로 비교된다. 5개를 넘어 여러 요청으로 나눌 때는
  anchor 키워드를 함께 넣어 모든 요청의 기준(100)을 같게 맞춘다.
- API 응답 원자료는 파일에 저장하지 않고 실행 중 메모리에서만 계산해 쓴다.
"""
import csv
import io
import json
import os
import re
from datetime import date, datetime, timedelta, timezone

import requests

ENDPOINT = "https://naverapihub.apigw.ntruss.com/search-trend/v1/search"
KST = timezone(timedelta(hours=9))
TIMEOUT = 8
MAX_GROUPS_PER_REQUEST = 5
DEFAULT_DAYS = 90
MAX_KEYWORDS = 200


def _get_credentials():
    """환경변수 우선, 없으면 Streamlit Secrets를 보조로 확인. streamlit이 없으면 조용히 넘어간다."""
    key_id = (os.getenv("NAVER_HUB_API_KEY_ID") or "").strip()
    key = (os.getenv("NAVER_HUB_API_KEY") or "").strip()
    if key_id and key:
        return key_id, key
    try:
        import streamlit as st  # GitHub Actions 등 streamlit 없는 환경에서는 ImportError → 무시
        secrets = st.secrets
        if not key_id:
            key_id = str(secrets.get("NAVER_HUB_API_KEY_ID", "") or "").strip()
        if not key:
            key = str(secrets.get("NAVER_HUB_API_KEY", "") or "").strip()
    except Exception:
        pass
    return key_id, key


def is_configured() -> bool:
    key_id, key = _get_credentials()
    return bool(key_id and key)


def _clean_keywords(keywords) -> list:
    if isinstance(keywords, str):
        keywords = [keywords]
    out, seen = [], set()
    for kw in keywords or []:
        k = " ".join(str(kw or "").split())
        if not k or len(k) > 60:
            continue
        key = k.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(k)
    return out


def _date_range(days: int) -> tuple:
    """어제까지 최근 days일 (yyyy-mm-dd). 2016-01-01 이전은 자른다."""
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = DEFAULT_DAYS
    days = max(1, min(days, 3650))
    end = datetime.now(KST).date() - timedelta(days=1)
    start = end - timedelta(days=days - 1)
    if start < date(2016, 1, 1):
        start = date(2016, 1, 1)
    return start.isoformat(), end.isoformat()


def _chunks(items: list, size: int):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def _parse_period(period):
    try:
        return datetime.strptime(str(period)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _metrics_from_row(row, time_unit: str = "date"):
    """results[i] 한 건(data 목록)에서 최근 30일 평균·직전 30일 평균·상승배수를 계산."""
    if not isinstance(row, dict):
        return None
    raw_data = row.get("data")
    if not isinstance(raw_data, list):
        return None
    points = []
    for p in raw_data:
        if not isinstance(p, dict):
            continue
        try:
            ratio = round(float(p.get("ratio")), 2)
        except (TypeError, ValueError):
            continue
        period = str(p.get("period") or "").strip()
        if not period:
            continue
        points.append({"period": period, "ratio": ratio})
    if not points:
        return None
    points.sort(key=lambda x: x["period"])

    dated = [(_parse_period(p["period"]), p["ratio"]) for p in points]
    dated = [(d, r) for d, r in dated if d is not None]
    if dated and time_unit == "date":
        ref = max(d for d, _ in dated)
        recent_start = ref - timedelta(days=29)
        prev_start = ref - timedelta(days=59)
        prev_end = ref - timedelta(days=30)
        recent = [r for d, r in dated if recent_start <= d <= ref]
        prev = [r for d, r in dated if prev_start <= d <= prev_end]
    else:
        # 주간은 최근 4주, 월간은 최근 1개월을 '최근 30일'에 대응시킨다 (일간은 최근 30개)
        step = {"week": 4, "month": 1}.get(time_unit, 30)
        ratios = [p["ratio"] for p in points]
        recent = ratios[-step:]
        prev = ratios[-2 * step:-step]

    recent_avg = sum(recent) / len(recent) if recent else 0.0
    prev_avg = sum(prev) / len(prev) if prev else 0.0
    surge = round(recent_avg / prev_avg, 2) if (recent and prev and prev_avg > 0) else None
    return {
        "points": points,
        "avg_recent_30": round(recent_avg, 2),
        "avg_prev_30": round(prev_avg, 2),
        "surge_ratio": surge,
        "latest_ratio": round(points[-1]["ratio"], 2),
    }


def fetch_search_trend(keywords, days: int = DEFAULT_DAYS, time_unit: str = "date", anchor: str = None) -> dict:
    """키워드별 검색 추이를 공식 데이터랩 API로 조회한다.

    - 5개 그룹씩 나눠 호출하고, 실패한 청크(비200·타임아웃·파싱 오류)는 조용히 건너뛴다.
    - anchor를 주면 (여러 청크를 같은 기준으로 비교하기 위해) 요청마다 anchor 그룹을 함께 넣는다.
      이때 한 요청에 들어가는 실제 키워드는 4개다. anchor 자체는 결과에서 뺀다.
    - 반환: {키워드: {points, avg_recent_30, avg_prev_30, surge_ratio, latest_ratio}}
    """
    kws = _clean_keywords(keywords)
    if not kws:
        return {}
    key_id, key = _get_credentials()
    if not key_id or not key:
        return {}
    unit = time_unit if time_unit in ("date", "week", "month") else "date"
    start_date, end_date = _date_range(days)

    anchor_kw = ""
    if anchor:
        a = " ".join(str(anchor).split())
        if a and len(a) <= 60 and a.lower() not in {k.lower() for k in kws}:
            anchor_kw = a

    per_request = MAX_GROUPS_PER_REQUEST - (1 if anchor_kw else 0)
    headers = {
        "X-NCP-APIGW-API-KEY-ID": key_id,
        "X-NCP-APIGW-API-KEY": key,
        "Content-Type": "application/json",
    }
    result = {}
    for chunk in _chunks(kws, per_request):
        groups = [{"groupName": kw, "keywords": [kw]} for kw in chunk]
        if anchor_kw:
            groups.append({"groupName": anchor_kw, "keywords": [anchor_kw]})
        body = {
            "startDate": start_date,
            "endDate": end_date,
            "timeUnit": unit,
            "keywordGroups": groups,
        }
        try:
            res = requests.post(ENDPOINT, headers=headers, json=body, timeout=TIMEOUT)
            if res.status_code != 200:
                print(f"[데이터랩] 조회 실패(HTTP {res.status_code}) — 이번 청크 {len(chunk)}개는 참고에서 제외", flush=True)
                continue
            payload = res.json()
            rows = payload.get("results") if isinstance(payload, dict) else None
            if not isinstance(rows, list):
                print("[데이터랩] 응답 형식이 달라 이번 청크를 건너뜀", flush=True)
                continue
        except Exception as e:
            print(f"[데이터랩] 호출 오류({type(e).__name__}) — 이번 청크 {len(chunk)}개는 참고에서 제외", flush=True)
            continue

        by_title = {}
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("title"), str):
                by_title[row["title"].strip().lower()] = row
        for idx, kw in enumerate(chunk):
            row = by_title.get(kw.lower())
            if row is None and len(rows) == len(groups) and idx < len(rows) and isinstance(rows[idx], dict):
                row = rows[idx]  # 제목 표기가 달라도 응답 순서는 요청한 keywordGroups 순서와 같다
            stats = _metrics_from_row(row, unit) if row else None
            if stats:
                result[kw] = stats
    return result


def format_trend_block(trend_data: dict, max_items: int = 5) -> str:
    """블로그/글감 프롬프트에 넣는 짧은 참고 블록. 넣을 내용이 없으면 빈 문자열."""
    if not isinstance(trend_data, dict) or not trend_data:
        return ""
    items = []
    for kw, info in trend_data.items():
        if not isinstance(info, dict) or info.get("avg_recent_30") is None:
            continue
        items.append((str(kw), info))
    if not items:
        return ""
    items.sort(key=lambda kv: (-float(kv[1].get("avg_recent_30") or 0.0), -(float(kv[1].get("surge_ratio") or 0.0))))
    try:
        max_items = max(1, int(max_items))
    except (TypeError, ValueError):
        max_items = 5
    lines = [
        "[네이버 데이터랩 검색 추이 참고] 기간 내 최댓값=100 기준 상대 비율(절대 검색량 아님)",
        "- 검색 관심도를 가늠하는 참고용입니다. 이 수치를 글에 쓰지 말고, 자료에 없는 사실을 보태지 마세요.",
    ]
    for kw, info in items[:max_items]:
        parts = [f"최근 30일 평균 {(info.get('avg_recent_30') or 0.0):.1f}"]
        surge = info.get("surge_ratio")
        parts.append(f"직전 30일 대비 {float(surge):.2f}배" if surge is not None else "직전 30일 대비 비교 불가")
        latest = info.get("latest_ratio")
        if latest is not None:
            parts.append(f"최근값 {float(latest):.1f}")
        lines.append(f"- {kw}: " + " · ".join(parts))
    return "\n".join(lines)


# ---------- 크리에이터 어드바이저 등에서 받은 키워드 입력/파일 정리 ----------

_SPLIT_RE = re.compile(r"[,\n\r，、;；\t]+")
_NUMBER_ONLY_RE = re.compile(r"^(?:[\d\s.,%~\-–+]+|\d+\s*(?:위|등|개))$")
_BULLET_RE = re.compile(r"^(?:[\-–—•·●○▪■▶►◆◇*]+|\[\d+\]|\d+\s*[.)]|[①-⑳])\s*")


def _clean_keyword_token(token) -> str:
    t = " ".join(str(token or "").split())
    for _ in range(3):  # 불릿·번호·해시태그 표시가 겹쳐 있을 수 있어 몇 번 벗긴다
        new = _BULLET_RE.sub("", t).strip()
        new = new.lstrip("#").strip()
        if new == t:
            break
        t = new
    t = t.strip("\"'“”‘’`").strip()
    if not t or len(t) > 40:
        return ""
    if _NUMBER_ONLY_RE.match(t):
        return ""
    if not re.search(r"[가-힣A-Za-z]", t):
        return ""
    return t


def _split_keyword_text(text) -> list:
    """쉼표·줄바꿈 등으로 구분된 텍스트에서 정리된 키워드 목록(중복 제거, 순서 유지)."""
    if not isinstance(text, str):
        return []
    text = text.replace("#", ",")
    out, seen = [], set()
    for raw in _SPLIT_RE.split(text):
        kw = _clean_keyword_token(raw)
        if not kw:
            continue
        key = kw.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(kw)
    return out


def parse_manual_keywords(raw_text: str) -> list:
    """붙여넣은 텍스트(쉼표/줄바꿈 구분)에서 키워드 목록을 뽑는다."""
    return _split_keyword_text(raw_text)[:MAX_KEYWORDS]


def _decode_bytes(file_bytes: bytes):
    if not file_bytes:
        return None
    for enc in ("utf-8-sig", "cp949"):
        try:
            text = file_bytes.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
        if "\x00" in text:  # 이진 파일이 글자로 읽힌 경우
            return None
        return text
    return None


_CSV_HEADER_NAMES = {
    "keyword", "keywords", "키워드", "검색어", "검색 키워드", "트렌드 키워드",
    "query", "term", "검색어 트렌드",
}
_CSV_INDEX_NAMES = {"no", "no.", "번호", "순위", "rank", "index", "id", "순번"}


def _parse_csv_text(text: str) -> list:
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error:
        return _split_keyword_text(text)[:MAX_KEYWORDS]
    rows = [r for r in rows if any(str(c).strip() for c in r)]
    if not rows:
        return []
    header = [str(c).strip().lower() for c in rows[0]]
    col = None
    for i, h in enumerate(header):
        if h in _CSV_HEADER_NAMES:
            col = i
            break
    body = rows
    if col is not None:
        body = rows[1:]
    else:
        if header and (header[0] in _CSV_INDEX_NAMES or header[0] in _CSV_HEADER_NAMES):
            body = rows[1:]
        width = max((len(r) for r in body), default=0)
        best_col, best_score = 0, -1
        for i in range(width):
            score = sum(1 for r in body if i < len(r) and _clean_keyword_token(r[i]))
            if score > best_score:
                best_score, best_col = score, i
        col = best_col
    out, seen = [], set()
    for r in body:
        if col < len(r):
            for kw in _split_keyword_text(r[col]):
                k = kw.lower()
                if k not in seen:
                    seen.add(k)
                    out.append(kw)
    return out[:MAX_KEYWORDS]


_JSON_KEYWORD_FIELDS = ("keyword", "keywords", "query", "queries", "term", "terms", "검색어", "키워드", "트렌드 키워드")
_JSON_WRAPPER_FIELDS = ("items", "data", "results", "list", "rows", "trends")


def _collect_json_keywords(obj, out: list, depth: int = 0):
    if depth > 6:
        return
    if isinstance(obj, str):
        out.extend(_split_keyword_text(obj))
    elif isinstance(obj, list):
        for item in obj:
            _collect_json_keywords(item, out, depth + 1)
    elif isinstance(obj, dict):
        matched = False
        for field in _JSON_KEYWORD_FIELDS:
            if field in obj:
                val = obj[field]
                if isinstance(val, str):
                    out.extend(_split_keyword_text(val))
                    matched = True
                elif isinstance(val, (list, dict)):
                    _collect_json_keywords(val, out, depth + 1)
                    matched = True
        if not matched:
            for field in _JSON_WRAPPER_FIELDS:
                if field in obj:
                    _collect_json_keywords(obj[field], out, depth + 1)


def parse_uploaded_keywords(file_bytes: bytes, filename: str) -> list:
    """CSV/TXT/JSON 파일에서 키워드 목록을 뽑는다. 빈 파일·깨진 파일은 빈 리스트."""
    text = _decode_bytes(file_bytes)
    if text is None:
        return []
    ext = os.path.splitext(str(filename or "").strip())[1].lower()
    stripped = text.lstrip("\ufeff \t\r\n")
    if ext == ".json" or (ext not in (".csv", ".txt") and stripped[:1] in ("{", "[")):
        try:
            data = json.loads(text)
        except (ValueError, TypeError):
            return []
        out = []
        _collect_json_keywords(data, out)
        dedup, seen = [], set()
        for kw in out:
            k = kw.lower()
            if k not in seen:
                seen.add(k)
                dedup.append(kw)
        return dedup[:MAX_KEYWORDS]
    if ext == ".csv":
        return _parse_csv_text(text)
    return _split_keyword_text(text)[:MAX_KEYWORDS]


def rank_candidates(candidates, trend_data: dict) -> list:
    """데이터랩 상대 지표(최근 30일 평균, 상승배수) 기준으로 후보를 정렬한다.

    데이터가 없는 후보는 뒤로 보낸다.
    """
    trend_data = trend_data if isinstance(trend_data, dict) else {}
    lower_map = {}
    for k, v in trend_data.items():
        if isinstance(v, dict):
            lower_map.setdefault(str(k).strip().lower(), v)
    rows = []
    for kw in _clean_keywords(candidates):
        info = trend_data.get(kw)
        if not isinstance(info, dict):
            info = lower_map.get(kw.lower()) or {}
        avg = info.get("avg_recent_30")
        surge = info.get("surge_ratio")
        rows.append({
            "keyword": kw,
            "avg_recent_30": avg,
            "surge_ratio": surge,
            "latest_ratio": info.get("latest_ratio"),
            "has_data": avg is not None,
        })
    rows.sort(key=lambda r: (
        r["avg_recent_30"] is None,
        -(float(r["avg_recent_30"]) if r["avg_recent_30"] is not None else 0.0),
        r["surge_ratio"] is None,
        -(float(r["surge_ratio"]) if r["surge_ratio"] is not None else 0.0),
    ))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows
