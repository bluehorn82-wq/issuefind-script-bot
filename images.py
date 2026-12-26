"""글에 어울리는 무료 자료사진 1장. PEXELS_API_KEY가 있으면 Pexels, 없으면 Openverse의 저작권 없는 사진(CC0, 퍼블릭 도메인)만 쓴다.
실패하거나 알맞은 사진이 없으면 빈 문자열을 돌려줘 글은 사진 없이 발행된다."""
import html, json, os, re
import requests
from google import genai
from google.genai import types

GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
PEXELS_KEY = os.environ.get("PEXELS_API_KEY", "").strip()
MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
UA = {"User-Agent": "issuefind-blog/1.0 (https://github.com/bluehorn82-wq/issuefind-script-bot)"}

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
    return [{"url": p["src"]["large"], "page": p["url"], "by": p["photographer"], "site": "Pexels", "lic": ""} for p in r.json()["photos"]]

def _openverse(q: str) -> list:
    r = requests.get("https://api.openverse.org/v1/images/", params={"q": q, "license": "cc0,pdm", "category": "photograph",
                     "aspect_ratio": "wide", "size": "medium,large", "mature": "false", "page_size": 12}, headers=UA, timeout=20)
    r.raise_for_status()
    return [{"url": p["url"], "page": p["foreign_landing_url"], "by": p.get("creator") or "작가 미상", "site": (p.get("source") or "Openverse").capitalize(),
             "lic": {"cc0": "CC0", "pdm": "퍼블릭 도메인"}.get(p["license"], "")} for p in r.json()["results"] if p["license"] in ("cc0", "pdm")]

def _suitable(url: str, title: str) -> bool:
    """실제 사진을 내려받아 AI가 눈으로 확인"""
    r = requests.get(url, headers=UA, timeout=20)
    kind = r.headers.get("content-type", "").split(";")[0]
    if r.status_code != 200 or kind not in ("image/jpeg", "image/png", "image/webp") or not 15_000 < len(r.content) < 4_000_000:
        return False
    ans = _ask([types.Part.from_bytes(data=r.content, mime_type=kind),
                f"이 사진을 '{title}' 글의 자료사진으로 써도 될지 YES 또는 NO로만 답하세요. 아래 중 하나라도 해당하면 NO: 주제와 관련이 없음, 얼굴을 알아볼 수 있는 사람, "
                "회사 로고나 상표가 눈에 띔, 큰 글자나 워터마크, 흐리거나 오래된 저화질, 불쾌한 장면, 다른 나라 간판이나 문자가 두드러짐"])
    return ans.upper().startswith("YES")

def image_html(title: str, used: str = "") -> str:
    """used: 최근 글 본문. 이미 쓴 사진은 피한다."""
    try:
        checked = 0
        for q in _queries(title):
            try:
                found = _pexels(q) if PEXELS_KEY else _openverse(q)
            except Exception as e:
                print(f"[사진 검색 실패] {q}: {str(e)[:120]}", flush=True)
                continue
            print(f"[사진 검색] {q}: {len(found)}장", flush=True)
            for p in found[:5]:
                if not p["url"].startswith("https://") or p["url"] in used or html.escape(p["url"], quote=True) in used:
                    continue
                checked += 1
                try:
                    good = _suitable(p["url"], title)
                except Exception as e:
                    print(f"[사진 확인 실패] {str(e)[:100]}", flush=True)
                    continue
                if good:
                    e = lambda t: html.escape(str(t), quote=True)
                    print(f"[사진 선택] {p['page']}", flush=True)
                    return (f"<div style='margin:0 0 20px 0; text-align:center;'><img src='{e(p['url'])}' alt='{e(title)} 자료사진' style='max-width:100%; height:auto; border-radius:8px;'/>"
                            f"<p style='font-size:12px; color:#888; margin-top:6px;'>자료사진 · {e(p['by'])} / <a href='{e(p['page'])}' target='_blank' rel='noopener noreferrer'>{e(p['site'])}</a>{' · ' + p['lic'] if p['lic'] else ''}</p></div>")
                if checked >= 10:
                    return ""
    except Exception as e:
        print(f"[사진 실패] {str(e)[:150]}", flush=True)
    return ""
