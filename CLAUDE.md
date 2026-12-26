# issuefind-script-bot 작업 안내

사용자는 개발자가 아니며 주로 휴대폰으로 쓴다. 쉬운 한국어로 짧게 설명한다.

## 자동 실행 (GitHub Actions, 한국시간)
| 시간 | 파일 | 내용 |
|---|---|---|
| 07:30, 18:30 | `auto_blog.py` | 핫이슈 글을 Blogger에 발행 |
| 08:00 | `auto_naver_idea.py` | 네이버 블로그 글감 4개와 초안 1개를 텔레그램으로 전송 (발행 안 함) |
| 09:37 예약, 10시쯤 발행 | `auto_life_blog.py` | 날씨, 생활비, 지원금 등 생활밀착 글을 Blogger에 발행 (사용자 요청) |
| 12:07 예약, 12:30쯤 발행 | `auto_life_blog.py` (MODE=issue) | 낮 핫이슈 글. 연예, 문화, IT, 스포츠. 핫딜 글이 빠진 자리 (사용자 요청) |
| 12:30 | `auto_deal_blog.py` | 핫딜 최대 5개를 텔레그램으로만 전송. 하루 한 번만. 지금 블로그에는 올리지 않는다 (사용자 요청) |
| 21:00 | `auto_economy_blog.py` | 국내 경제 브리핑을 Blogger에 발행 |

- `app.py`: Streamlit 앱. 블로그 발행 버튼이 있어 `auth.py`가 Secrets의 `APP_PASSWORD`로 잠근다.
- 핫딜 출처는 클리앙 알뜰구매. 2026-12-26 이전에는 선택자가 틀려 구글 뉴스 제목만 쓰이고 있었다.
- 핫딜은 `history/deals.json`에 있는 최근 6회 상품을 제외한다. 사용자가 핫딜 전용 블로그를 새로 만들면 Secrets에 `DEAL_BLOG_ID`를 넣어 그 블로그에 발행한다. `BLOGGER_BLOG_ID`(지금 블로그)를 쓰지 않는다.
- 경제 브리핑과 네이버 초안은 `unknown_numbers`로 자료에 없는 숫자를 걸러낸다.
- 모든 블로그 글 맨 위에 `images.py`가 무료 자료사진 1장을 넣는다. Secrets에 `PEXELS_API_KEY`가 있으면 Pexels, 없으면 위키미디어 공용 사진(CC0/퍼블릭 도메인/CC BY/CC BY-SA)만 출처와 함께 쓴다. 뉴스 사진이나 인물 사진은 쓰지 않는다.
- 블로그 글은 발행 전에 `review.py`가 다른 AI로 검수한다(사용자 요청). `GROQ_API_KEY`가 있으면 Groq, 없으면 다른 Gemini 모델. 두 번 고쳐도 통과 못 하면 발행하지 않고 텔레그램으로 알린다. 검수를 끄거나 느슨하게 바꾸지 않는다.
- 시험은 `economy_post.yml`, `life_post.yml`, `issue_noon_post.yml`, `naver_idea.yml`을 dry_run=true로 돌린다. `deal_post.yml`도 dry_run이 있다. `auto_post.yml`도 dry_run이 있지만 기본값이 꺼짐이라 그냥 실행하면 실제로 발행된다.

## 진행 중 (2026-12-26)
- 알리익스프레스: 어필리에이트 API 승인 대기. 승인되면 Secrets에 ALI_APP_KEY, ALI_APP_SECRET, ALI_TRACKING_ID를 넣고 핫딜(텔레그램 또는 새 핫딜 블로그)에 연결.
- 쿠팡 파트너스: 가입만 됨, 최종 승인 전. 그 전에는 사용자가 만든 링크를 번갈아 넣는 방식 가능. 가격은 적지 않는다.
- 제휴 링크가 들어간 글은 맨 앞에 수수료를 받는다는 문구를 넣는다.
- 스레드: 계정 있음. 메타 개발자 앱 생성과 THREADS_TOKEN 등록 전. 하루 1~2개만 올릴 계획. 토큰은 60일마다 만료.
- 인스타와 X는 나중에. X API는 링크 있는 글이 1개당 0.2달러.
- 제안만 한 것: 핫이슈 글 구성 다양화와 사실 확인 강화 (아직 승인 없음).

## 지킬 것
- 키와 토큰은 GitHub Secrets에만 둔다. 저장소와 실행 로그가 공개 상태다.
- 네이버 블로그 자동 발행은 하지 않는다. 공식 기능이 없다.
