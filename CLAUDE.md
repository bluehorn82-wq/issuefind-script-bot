# issuefind-script-bot 작업 안내

사용자는 개발자가 아니며 주로 휴대폰으로 쓴다. 쉬운 한국어로 짧게 설명한다.

## 자동 실행 (GitHub Actions, 한국시간)
| 시간 | 파일 | 내용 |
|---|---|---|
| 07:30 | `auto_blog.py` | 핫이슈 글을 Blogger에 발행 |
| 08:00 | `auto_naver_idea.py` | 네이버 블로그 글감 4개와 초안 1개를 텔레그램으로 전송 (발행 안 함) |
| 09:37 예약, 10시쯤 발행 | `auto_life_blog.py` | 날씨, 생활비, 지원금 등 생활밀착 글을 Blogger에 발행 (사용자 요청) |
| 예약 꺼짐 (직접 실행만) | `auto_life_blog.py` (MODE=issue) | **영문 블로그 글** 1편을 `hotissuefind.blogspot.com`에 `English` 라벨로 발행. `auto_en_blog.py`로 위임. 요일 번갈아 한국 여행 실전 팁(`Korea Guide`)/한국 경제·K-테크·환율(`Korea Economy`), 오늘 영문 글이 이미 있으면 건너뜀 |
| 12:30 | `auto_deal_blog.py` | 핫딜 최대 5개를 텔레그램으로만 전송. 하루 한 번만. 지금 블로그에는 올리지 않는다 (사용자 요청) |
| 21:00 | `auto_economy_blog.py` | 국내 경제 브리핑을 Blogger에 발행 |
| 12:20, 22:10 | `auto_threads.py` | 최근 블로그 글 1개를 짧게 줄여 링크와 함께 스레드 `hitissuefind`에 게시 (사용자 요청). 영문 글(English 라벨 또는 제목에 한글 없음)이면 영문 본문·`Full guide here` 답글·영문 X 복사용. 오늘 올라온 미게시 영문 글을 먼저 고름 |
| 08:40, 19:30 (예정) | `auto_threads.py` (`text=[잡글]`) | 반말 구어체 1~2문장 잡글. `[잡글] <문구>`는 적은 문구 그대로(10~150자, URL/#/@/**·3줄 초과·최근 30개와 중복 금지), `[잡글]`만이면 AI가 생성·2차 검수. 링크 답글·X 복사용 없음 |
| 20:40 (예정) | `auto_threads.py` (`text=[소통]`) | 최근 7일 글(`has_replies`)의 미답변 댓글(`/conversation`, 내 댓글·숨김 제외)에 해요체 답글 초안을 만들어 텔레그램 다이제스트로만 보냄. 스팸·악성은 숨김 후보. 게시 안 함. 승인은 `[답글:<댓글ID>] 문구` |

- 블로그 글은 하루 3개만 올린다: 핫이슈 07:30, 생활밀착 오전, 경제 21:00 (2026-12-27 사용자 요청). 저녁 18:30과 낮 핫이슈 예약은 주석으로 꺼 두었다. 낮 핫이슈 자리(`MODE=issue`)는 2027-01-02부터 영문 블로그 1편 전용이다.
- 영문 블로그(`auto_en_blog.py`): 요일 회전(월·수·금·일 여행 / 화·목·토 경제), 영문 소스 RSS(Yonhap English 뉴스·문화, Korea Times, Samsung Newsroom, Seoul English)에서만 자료를 모으고 실패한 소스는 건너뛴다. 해외에서 응답 확인된 소스만 둔다(한국은행 영문 보도자료 목록은 자바스크립트라 제외). `review.py` 검수 통과 후 발행.
- 2026-12-27부터 발행 블로그는 hotissuefind.blogspot.com이다.
- `app.py`: Streamlit 앱. 블로그 발행 버튼이 있어 `auth.py`가 Secrets의 `APP_PASSWORD`로 잠근다.
- 핫딜 출처는 클리앙 알뜰구매. 2026-12-26 이전에는 선택자가 틀려 구글 뉴스 제목만 쓰이고 있었다.
- 핫딜은 `history/deals.json`에 있는 최근 6회 상품을 제외한다. 사용자가 핫딜 전용 블로그를 새로 만들면 Secrets에 `DEAL_BLOG_ID`를 넣어 그 블로그에 발행한다. `BLOGGER_BLOG_ID`(지금 블로그)를 쓰지 않는다.
- 경제 브리핑과 네이버 초안은 `unknown_numbers`로 자료에 없는 숫자를 걸러낸다.
- 모든 블로그 글 맨 위에 `images.py`가 무료 자료사진 1장을 넣는다. Secrets에 `PEXELS_API_KEY`가 있으면 Pexels, 없으면 위키미디어 공용 사진(CC0/퍼블릭 도메인/CC BY/CC BY-SA)만 출처와 함께 쓴다. 뉴스 사진이나 인물 사진은 쓰지 않는다.
- 블로그 글은 발행 전에 `review.py`가 다른 AI로 검수한다(사용자 요청). `GROQ_API_KEY`가 있으면 Groq, 없으면 다른 Gemini 모델. 두 번 고쳐도 통과 못 하면 발행하지 않는다(경제 브리핑은 지적된 소식을 빼고 재검수하거나 다른 뉴스로 다시 써서 검수를 통과하면 발행하고, 그것도 안 되면 텔레그램으로 알린다). 검수를 끄거나 느슨하게 바꾸지 않는다.
- 시험은 `economy_post.yml`, `life_post.yml`, `issue_noon_post.yml`, `naver_idea.yml`, `threads_post.yml`을 dry_run=true로 돌린다. `deal_post.yml`도 dry_run이 있다. `auto_post.yml`도 dry_run이 있지만 기본값이 꺼짐이라 그냥 실행하면 실제로 발행된다.
- 글쓰기 프롬프트(`auto_blog.py`, `auto_life_blog.py`, `auto_economy_blog.py`, `auto_naver_idea.py`, `app.py`의 블로그·네이버 변환·쇼핑 리뷰 생성)에는 `seo_guide.py`의 구글 SEO 콘텐츠 작성 지시서(원칙 10개)가 들어간다. AI는 맨 앞에 `TITLE:`·`SEO_TITLES:`·`SEARCH_DESC:`·`KEYWORDS:` 4줄을 쓰고, `seo_guide.parse_output`이 이 줄을 본문에서 분리한다. Blogger 공개 글에는 본문(H2/H3·표·체크리스트·FAQ·참고 자료)만 HTML로 들어가고 메타 줄은 실행 로그에만 남는다. 네이버 초안은 `SEO 제목 3개/최종 추천 제목/검색 설명문/핵심 키워드/본문/FAQ/참고 자료`를 텔레그램 메시지로 보내고, `app.py` 화면에는 캡션으로 보여 준다.

## 진행 중 (2026-12-26)
- **수익 연결 보류:** 사용자가 준비됐다고 직접 말하기 전에는 광고 코드, 알리·쿠팡 제휴 링크, 유료 기능을 어디에도 넣지 않는다. 키가 등록돼 있어도 마찬가지다. 아래 제휴 항목은 보류가 풀린 뒤의 계획이다.
- 알리익스프레스: 어필리에이트 API 승인 대기. 승인되면 Secrets에 ALI_APP_KEY, ALI_APP_SECRET, ALI_TRACKING_ID를 넣고 핫딜(텔레그램 또는 새 핫딜 블로그)에 연결.
- 쿠팡 파트너스: 가입만 됨, 최종 승인 전. 그 전에는 사용자가 만든 링크를 번갈아 넣는 방식 가능. 가격은 적지 않는다.
- 제휴 링크가 들어간 글은 맨 앞에 수수료를 받는다는 문구를 넣는다.
- 스레드: 2026-12-27 연결 완료. 계정은 블로그용 `hitissuefind`(hit가 맞음)이고 다른 계정 토큰이면 올리지 않는다. 하루 최대 2개. 토큰은 60일마다 만료되며 월요일 게시 때 연장을 시도하고, 안 되면 텔레그램으로 알린다.
- 인스타와 X는 나중에. X API는 링크 있는 글이 1개당 0.2달러.
- 제안만 한 것: 핫이슈 글 구성 다양화와 사실 확인 강화 (아직 승인 없음).

## 지킬 것
- 키와 토큰은 GitHub Secrets에만 둔다. 저장소와 실행 로그가 공개 상태다.
- 네이버 블로그 자동 발행은 하지 않는다. 공식 기능이 없다.
