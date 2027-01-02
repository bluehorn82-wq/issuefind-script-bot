"""글에 어울리는 무료 자료사진 2~3장. PEXELS_API_KEY가 있으면 Pexels, 없으면 위키미디어 공용에서 상업적으로 쓸 수 있는 사진(CC0, 퍼블릭 도메인, CC BY, CC BY-SA)만 출처를 적고 쓴다.
첫 검색어로 사진이 모자라면 보조 검색어(관련어·일반어)로 더 찾고, 그래도 부족하면 있는 만큼만 쓴다.
실패하거나 알맞은 사진이 없으면 빈 목록/빈 문자열을 돌려줘 글은 사진 없이(또는 적은 사진으로) 발행된다.
1번 사진은 글 맨 위(대표), 2번째부터는 H2 섹션 사이에 고르게 나눠 넣는다(place_images).
"""
import html, json, os, re, time
import requests
from google import genai
from google.genai import types

GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
PEXELS_KEY = os.environ.get("PEXELS_API_KEY", "").strip()
MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
UA = {"User-Agent": "issuefind-blog/1.0 (https://github.com/bluehorn82-wq/issuefind-script-bot)"}
DEFAULT_COUNT = 3
# 첫 검색어로 사진이 모자랄 때 마지막으로 시도하는 일반어(주제와 너무 먼 사진은 AI 확인에서 걸러짐)
GENERIC_FALLBACK_QUERIES = ("Korea", "Seoul", "city", "landscape", "food", "nature")

def _ask(parts) -> str:
    client = genai.Client(api_key=GEMINI_KEY)
    for m in MODELS:
        try:
            text = (client.models.generate_content(model=m, contents=parts).text or "").strip()
            if text:
                return text
        except Exception as e:
            print(f"[사진 AI 호출 실패] {m}: {str(e)[:120]}", flush=True)
    return ""

def _queries(title: str) -> list:
    out = _ask(f"""블로그 글 제목에 어울리는 자료사진을 찾을 영어 검색어 3개를 JSON 배열로만 출력하세요.
제목: {title}
- 사물, 음식, 풍경, 도구처럼 일반적인 것 1~2단어. 예: "gas station", "sweet potato", "hand washing"
- 한국 음식이나 장소면 영어 이름 앞에 Korean을 붙이세요(어묵 → "Korean eomuk").
- 특정 인물, 회사, 상표, 작품, 행사 이름은 쓰지 마세요. 그런 글이면 관련된 일반 사물로 바꾸세요(드라마 → "television", 야구 → "baseball stadium").
- 사망, 재난, 범죄처럼 사진이 부적절한 글이면 []""")
    m = re.search(r"\[.*\]", out, re.S)
    try:
        return [str(q)[:40] for q in json.loads(m.group(0))][:3]
    except (AttributeError, ValueError):
        return []

def _pexels(q: str) -> list:
    r = requests.get("https://api.pexels.com/v1/search", params={"query": q, "per_page": 8, "orientation": "landscape"},
                     headers={"Authorization": PEXELS_KEY}, timeout=15)
    r.raise_for_status()
    return [{"url": p["src"]["large"], "page": p["url"], "by": p["photographer"], "site": "Pexels", "lic": "", "lic_url": "",
             "check": p["src"]["medium"], "title": p.get("alt") or f"pexels-{p.get('id', '')}"} for p in r.json()["photos"]]

def _commons(q: str) -> list:
    """위키미디어 공용 공식 API. 출처만 밝히면 상업적으로 쓸 수 있는 사진만 남긴다."""
    for wait in (0, 4, 10):
        time.sleep(wait)
        r = requests.get("https://commons.wikimedia.org/w/api.php", params={
            "action": "query", "format": "json", "generator": "search", "gsrsearch": f"{q} filetype:bitmap filew:>1000", "gsrnamespace": 6, "gsrlimit": 25,
            "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 1280, "iiextmetadatafilter": "LicenseShortName|LicenseUrl|Artist"}, headers=UA, timeout=20)
        try:
            data = r.json()
        except ValueError:
            data = {}
        if data.get("query"):
            break
        print(f"[위키미디어] {q}: {r.status_code} {str(data.get('error') or data.get('warnings') or r.text[:150])[:200]}", flush=True)
    else:
        return []
    out = []
    for page in sorted(data["query"].get("pages", {}).values(), key=lambda x: x.get("index", 99)):
        info = (page.get("imageinfo") or [{}])[0]
        meta = {k: v.get("value", "") for k, v in (info.get("extmetadata") or {}).items()}
        lic = re.sub(r"<[^>]+>", "", meta.get("LicenseShortName", "")).strip()
        if info.get("mime") != "image/jpeg" or info.get("width", 0) < info.get("height", 1) * 1.2:
            continue
        if not re.fullmatch(r"(CC0|Public domain|CC BY(-SA)? \d\.\d( \w+)?)", lic, re.I):
            continue
        by = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", meta.get("Artist", "")))).strip()[:60]
        out.append({"url": info.get("thumburl") or info["url"], "check": info.get("thumburl") or info["url"], "page": info["descriptionurl"],
                    "by": by or "작가 미상", "site": "Wikimedia Commons", "lic": lic, "lic_url": meta.get("LicenseUrl", ""),
                    "title": page.get("title", "")})
    return out

def _is_yes(ans: str) -> bool:
    """AI 확인 응답이 YES인지. '**YES**'처럼 마크다운 기호가 붙어도 YES로 본다."""
    return re.sub(r"^[\s*_`\"']+", "", str(ans or "")).upper().startswith("YES")

def _suitable(p: dict, title: str) -> str:
    """작은 사진을 내려받아 AI가 눈으로 확인. 문제가 없으면 빈 문자열, 있으면 이유를 돌려줌"""
    r = requests.get(p["check"], headers=UA, timeout=20)
    kind = r.headers.get("content-type", "").split(";")[0]
    if r.status_code != 200 or kind not in ("image/jpeg", "image/png", "image/webp") or len(r.content) > 5_000_000:
        return f"미리보기 {r.status_code} {kind} {len(r.content)}바이트"
    full = requests.get(p["url"], headers=UA, timeout=20, stream=True)   # 글에 실제로 걸 주소가 열리는지
    size, ok = int(full.headers.get("content-length") or 0), full.status_code == 200 and full.headers.get("content-type", "").startswith("image/")
    full.close()
    if not ok or size > 6_000_000:
        return f"원본 {full.status_code} {size}바이트"
    ans = _ask([types.Part.from_bytes(data=r.content, mime_type=kind),
                f"블로그 글 '{title}'의 분위기용 자료사진 후보입니다. 글의 내용을 직접 보여줄 필요는 없고 소재만 통하면 됩니다. 쓸 수 있으면 YES, 아니면 NO와 이유를 짧게 쓰세요. "
                "NO인 경우: 소재가 전혀 다름, 얼굴이 크고 뚜렷한 사람, 특정 회사 로고나 선수·팀 이름이 크게 보임, 워터마크, 심하게 흐림, 불쾌한 장면"])
    return "" if _is_yes(ans) else (ans[:80] or "AI 응답 없음")

def _dedup_keys(p: dict) -> set:
    """같은 사진(같은 URL·파일명·제목·미리보기)을 두 번 고르지 않기 위한 키"""
    keys = set()
    for k in ("url", "check", "page", "title"):
        v = re.sub(r"\s+", " ", str(p.get(k) or "")).strip().lower()
        if v:
            keys.add(f"{k}:{v}")
    return keys

def _fallback_queries(queries: list, extra=None) -> list:
    """첫 검색어들로 사진이 모자랄 때 이어서 찾을 보조 검색어.
    호출자가 넘긴 관련어(extra) → AI 검색어를 낱말로 나눈 것 → 일반어 순서. 원래 검색어는 뺀다."""
    primary = {q.strip().lower() for q in queries if str(q).strip()}
    out, seen = [], set(primary)
    def add(q):
        q = re.sub(r"\s+", " ", str(q or "")).strip()[:40]
        if q and q.lower() not in seen:
            seen.add(q.lower())
            out.append(q)
    for q in (extra or []):
        add(q)
    for q in queries:
        for w in re.findall(r"[A-Za-z가-힣]{2,}", q):
            add(w)
    for q in GENERIC_FALLBACK_QUERIES:
        add(q)
    return out[:8]

def find_images(title: str, used: str = "", count: int = DEFAULT_COUNT, fallback_queries=None) -> list:
    """서로 다른 자료사진을 최대 count장 찾는다. used: 최근 글 본문(이미 쓴 사진은 피함).
    첫 검색어에서 모자라면 보조 검색어로 넘어가고, 1장도 못 찾으면 빈 목록."""
    if count < 1:
        return []
    try:
        queries = _queries(title)
    except Exception as e:
        print(f"[사진 검색어 실패] {str(e)[:120]}", flush=True)
        return []
    if not queries:
        return []
    seen, picked, checked = set(), [], 0
    max_checks = max(10, count * 5)
    phases = [("기본", queries), ("보조", _fallback_queries(queries, fallback_queries))]
    for phase, qs in phases:
        if len(picked) >= count:
            break
        for q in qs:
            if len(picked) >= count or checked >= max_checks:
                break
            try:
                found = _pexels(q) if PEXELS_KEY else _commons(q)
            except Exception as e:
                print(f"[사진 검색 실패] {q}: {str(e)[:120]}", flush=True)
                continue
            print(f"[사진 검색{'·' + phase if phase == '보조' else ''}] {q}: {len(found)}장", flush=True)
            for p in found[:8]:
                if len(picked) >= count or checked >= max_checks:
                    break
                keys = _dedup_keys(p)
                if not str(p.get("url", "")).startswith("https://") or keys & seen:
                    continue
                if p["url"] in used or html.escape(p["url"], quote=True) in used:
                    continue
                seen |= keys
                checked += 1
                try:
                    problem = _suitable(p, title)
                except Exception as e:
                    print(f"[사진 확인 실패] {str(e)[:100]}", flush=True)
                    continue
                if problem:
                    print(f"[사진 제외] {problem}", flush=True)
                else:
                    print(f"[사진 선택 {len(picked) + 1}/{count}] {p['page']}", flush=True)
                    picked.append(p)
        if len(picked) < count and phase == "기본":
            print(f"[사진 보조 검색] 기본 검색어로 {len(picked)}장뿐이라 보조 검색어로 더 찾습니다.", flush=True)
    return picked

def _figure_html(p: dict, title: str, lang: str = "ko") -> str:
    e = lambda t: html.escape(str(t), quote=True)
    en = (lang or "ko").lower().startswith("en")
    alt = f"{title} photo" if en else f"{title} 자료사진"
    label = "Photo" if en else "자료사진"
    license_txt = "" if not p["lic"] else f" · <a href='{e(p['lic_url'])}' target='_blank' rel='noopener noreferrer'>{e(p['lic'])}</a>" if str(p["lic_url"]).startswith("https://") else f" · {e(p['lic'])}"
    return (f"<div style='margin:0 0 20px 0; text-align:center;'><img src='{e(p['url'])}' alt='{e(alt)}' style='max-width:100%; height:auto; border-radius:8px;'/>"
            f"<p style='font-size:12px; color:#aaaaaa; margin-top:6px;'>{label} · {e(p['by'])} / <a href='{e(p['page'])}' target='_blank' rel='noopener noreferrer'>{e(p['site'])}</a>{license_txt}</p></div>")

def image_html_list(title: str, used: str = "", count: int = DEFAULT_COUNT, lang: str = "ko", fallback_queries=None) -> list:
    """서로 다른 자료사진 HTML 목록(최대 count장). 찾은 만큼만 돌려주고, 없으면 []."""
    try:
        picks = find_images(title, used, count=count, fallback_queries=fallback_queries)
    except Exception as e:
        print(f"[사진 실패] {str(e)[:150]}", flush=True)
        picks = []
    return [_figure_html(p, title, lang) for p in picks]

def image_html(title: str, used: str = "") -> str:
    """예전 호환: 자료사진 1장 HTML(없으면 빈 문자열)."""
    figs = image_html_list(title, used, count=1)
    return figs[0] if figs else ""

def insert_between_headings(html_body: str, figures: list) -> str:
    """H2 섹션 사이(앞 섹션 끝·다음 H2 앞)에 figures를 서로 겹치지 않게 고르게 꽂는다.
    도입부(첫 H2 앞)에는 넣지 않는다. H2 경계가 모자라면 남는 그림은 맨 끝에 붙인다."""
    figs = [f for f in (figures or []) if f]
    if not figs:
        return html_body
    if not html_body:
        return "".join(figs)
    starts = [m.start() for m in re.finditer(r"<h2\b", html_body)]
    gaps = starts[1:]  # H2 경계. H2가 1개 이하면 경계 없음
    if not gaps:
        return html_body + "".join(figs)
    n, k = len(gaps), len(figs)
    if k >= n:
        chosen = list(range(n))
    else:
        chosen = sorted(set(min(n - 1, int(round((i + 1) * n / (k + 1)))) for i in range(k)))
        if len(chosen) < k:
            chosen = [int(i * n / k) for i in range(k)]
    placement = [(gaps[idx], figs[i]) for i, idx in enumerate(chosen)]
    out, last = [], 0
    for pos, fig in placement:
        out.append(html_body[last:pos])
        out.append(fig)
        last = pos
    out.append(html_body[last:])
    out.append("".join(figs[len(chosen):]))
    return "".join(out)

def place_images(html_body: str, figures: list) -> str:
    """figures[0]은 글 맨 위(대표), 나머지는 H2 섹션 사이에 분산 삽입한 본문 전체 HTML."""
    figs = [f for f in (figures or []) if f]
    if not figs:
        return html_body
    return figs[0] + insert_between_headings(html_body, figs[1:])
