"""auto_economy_blog.py / review.py 단위 테스트 (네트워크·텔레그램·블로그·Gemini 호출 없음)

검수 흐름: 정상 통과 / 폴백 1(문제 소식 제외 재검수) 성공 / 폴백 1 실패 → 폴백 2(대체 뉴스 재작성) 성공 / 전부 실패
"""
import unittest
from datetime import datetime
from unittest import mock

import auto_economy_blog as m
import review as rv
from review import Rejected


class FixedDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 29, 22, 0, tzinfo=m.KST)


NEWS = [
    {"title": "코스피 사상 최고", "desc": "코스피가 3,000을 넘었습니다.", "url": "https://yna.test/1"},
    {"title": "상호저축은행 특별계정 연장", "desc": "2028년 말까지 연장됩니다.", "url": "https://yna.test/2"},
    {"title": "수출 6개월 연속 증가", "desc": "반도체 수출이 늘었습니다.", "url": "https://yna.test/3"},
    {"title": "원/달러 환율 하락", "desc": "환율이 1,400원 아래로 내렸습니다.", "url": "https://yna.test/4"},
    {"title": "소비자물가 안정", "desc": "물가 상승률이 2%대입니다.", "url": "https://yna.test/5"},
    {"title": "기준금리 동결", "desc": "한국은행이 금리를 동결했습니다.", "url": "https://yna.test/6"},
]

DRAFT_BODY = """## 오늘의 한 줄 요약
- 코스피가 올랐습니다.
- 수출이 늘었습니다.
- 환율이 내렸습니다.

## 코스피 사상 최고
코스피가 3,000을 넘었습니다.
[NEWS_ID: 1]

## 상호저축은행 특별계정 연장
이달 말 종료될 예정이었던 예금보험기금의 '상호저축은행 구조조정 특별계정'이 1년 연장되었습니다.
[NEWS_ID: 2]

## 수출 6개월 연속 증가
반도체 수출이 늘었습니다.
[NEWS_ID: 3]

#경제 #주식 #환율 #금리 #물가 #부동산 #수출 #코스피"""

PROBLEMS = [
    "\"이달 말 종료될 예정이었던 예금보험기금의 '상호저축은행 구조조정 특별계정'이 1년 연장되었습니다.\" → 자료(뉴스 2)에서는 2028년 말까지 연장된다고 하였으므로 '1년 연장'은 사실과 다릅니다."
]

FALLBACK2_BODY = """## 오늘의 한 줄 요약
- 코스피가 올랐습니다.
- 수출이 늘었습니다.
- 환율이 내렸습니다.

## 수출 6개월 연속 증가
반도체 수출이 늘었습니다.
[NEWS_ID: 1]

## 원/달러 환율 하락
환율이 1,400원 아래로 내렸습니다.
[NEWS_ID: 2]

## 소비자물가 안정
물가 상승률이 2%대입니다.
[NEWS_ID: 3]

#경제 #주식 #환율 #금리 #물가 #부동산 #수출 #코스피"""


class FakeResp:
    status_code = 200
    text = ""

    def json(self):
        return {"url": "https://hotissuefind.blogspot.com/2026/12/economy.html"}


class TestEconomyFallback(unittest.TestCase):
    def setUp(self):
        self.telegram = []
        self.posts = []
        self.review_calls = []
        self.write_calls = []
        patcher = mock.patch.multiple(
            m,
            DRY_RUN=False,
            datetime=FixedDatetime,
            get_access_token=mock.Mock(return_value="token"),
            already_posted=mock.Mock(return_value=False),
            fetch_market=mock.Mock(return_value=[{"name": "코스피", "price": 3000.0, "diff": 10.0, "pct": 0.33, "date": datetime(2026, 12, 29).date()}]),
            fetch_news=mock.Mock(side_effect=lambda now: [dict(n) for n in NEWS]),
            fetch_signals=mock.Mock(return_value=None),
            prompt_block=mock.Mock(return_value=""),
            image_html_list=mock.Mock(return_value=[]),
            build_labels=mock.Mock(side_effect=lambda labs: labs),
            send_telegram=mock.Mock(side_effect=lambda msg: self.telegram.append(msg)),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

        def fake_write_post(prompt, source, prefix):
            self.write_calls.append(prompt)
            return f"{prefix} 코스피 상승과 환율 하락", DRAFT_BODY

        p2 = mock.patch.object(m, "write_post", side_effect=fake_write_post)
        p2.start()
        self.addCleanup(p2.stop)

        def fake_post(url, headers=None, json=None, timeout=None):
            self.posts.append(json)
            return FakeResp()

        p3 = mock.patch.object(m.requests, "post", side_effect=fake_post)
        p3.start()
        self.addCleanup(p3.stop)

        # 내부 링크는 공개 피드를 읽으므로 단위 테스트에서는 네트워크를 타지 않게 막는다
        p4 = mock.patch.object(m.internal_links, "related_links_html", return_value="")
        p4.start()
        self.addCleanup(p4.stop)

    def test_normal_pass(self):
        def fake_review(title, text, source, note=""):
            self.review_calls.append((title, text, source))
            return "코스피 상승과 환율 하락", text

        with mock.patch.object(rv, "review", side_effect=fake_review):
            m.main()
        self.assertEqual(len(self.review_calls), 1)
        self.assertEqual(len(self.write_calls), 1)
        self.assertEqual(len(self.posts), 1)
        self.assertIn("[12월 29일 경제 브리핑] 코스피 상승과 환율 하락", self.posts[0]["title"])
        self.assertNotIn("일부 소식 제외", self.telegram[0])
        self.assertNotIn("대체 뉴스", self.telegram[0])
        self.assertIn("📈 [경제 브리핑 발행 완료]", self.telegram[0])

    def test_fallback1_removes_flagged_section_and_passes(self):
        def fake_review(title, text, source, note=""):
            self.review_calls.append((title, text, source))
            if len(self.review_calls) == 1:
                raise Rejected("검수를 통과하지 못했습니다.\n• " + PROBLEMS[0][:150], problems=PROBLEMS,
                               draft=f"TITLE: {title}\n{text}")
            # 폴백 1 재검수: 지적 소식이 빠졌는지 확인
            self.assertNotIn("상호저축은행", text)
            self.assertIn("## 오늘의 한 줄 요약", text)
            self.assertIn("#경제", text)
            self.assertEqual(text.count("## "), 3)
            self.assertNotIn("[뉴스 2]", source)
            return title, text

        with mock.patch.object(rv, "review", side_effect=fake_review):
            m.main()
        self.assertEqual(len(self.review_calls), 2)
        self.assertEqual(len(self.write_calls), 1)  # 재작성 없이 기존 글에서 소식만 제외
        self.assertEqual(len(self.posts), 1)
        html = self.posts[0]["content"]
        self.assertNotIn("상호저축은행", html)
        self.assertIn("https://yna.test/1", html)
        self.assertIn("https://yna.test/3", html)
        self.assertIn("(일부 소식 제외 후 재검수 통과)", self.telegram[0])
        self.assertIn("📈 [경제 브리핑 발행 완료]", self.telegram[0])
        self.assertEqual(len(self.telegram), 1)

    def test_fallback1_fails_then_fallback2_succeeds(self):
        def fake_review(title, text, source, note=""):
            self.review_calls.append((title, text, source))
            if len(self.review_calls) == 1:
                raise Rejected("검수를 통과하지 못했습니다.\n• " + PROBLEMS[0][:150], problems=PROBLEMS,
                               draft=f"TITLE: {title}\n{text}")
            if len(self.review_calls) == 2:
                raise Rejected("검수를 통과하지 못했습니다.\n• 요약 문장이 자료와 다릅니다.",
                               problems=["\"코스피가 올랐습니다.\" → 자료(뉴스 1)와 다릅니다."],
                               draft=f"TITLE: {title}\n{text}")
            # 폴백 2: 문제 번호(1차 뉴스 2, 폴백 1 뉴스 1)가 빠진 새 후보 목록으로 다시 쓴 글
            self.assertNotIn("상호저축은행", source)
            self.assertNotIn("코스피 사상 최고", source)
            self.assertIn("수출 6개월 연속 증가", source)
            return title, text

        def write_post_side(prompt, source, prefix):
            self.write_calls.append(prompt)
            if len(self.write_calls) == 1:
                return f"{prefix} 코스피 상승과 환율 하락", DRAFT_BODY
            # 폴백 2 프롬프트: 뉴스 1·2(원래 번호)가 빠져 재번호가 매겨졌는지 확인
            self.assertNotIn("상호저축은행", prompt)
            self.assertNotIn("코스피 사상 최고", prompt)
            self.assertIn("[뉴스 1] 수출 6개월 연속 증가", prompt)
            return f"{prefix} 코스피 상승과 환율 하락", FALLBACK2_BODY

        with mock.patch.object(rv, "review", side_effect=fake_review), \
                mock.patch.object(m, "write_post", side_effect=write_post_side):
            m.main()
        self.assertEqual(len(self.review_calls), 3)
        self.assertEqual(len(self.write_calls), 2)
        self.assertEqual(len(self.posts), 1)
        html = self.posts[0]["content"]
        self.assertNotIn("상호저축은행", html)
        # 재번호된 NEWS_ID 1·2·3 → 원래 뉴스 3(수출)·4(환율)·5(물가) 링크
        self.assertIn("https://yna.test/3", html)
        self.assertIn("https://yna.test/4", html)
        self.assertIn("https://yna.test/5", html)
        self.assertNotIn("https://yna.test/1", html)
        self.assertNotIn("https://yna.test/2", html)
        self.assertIn("(대체 뉴스로 재작성 발행)", self.telegram[0])
        self.assertEqual(len(self.telegram), 1)

    def test_all_fail_raises_and_does_not_publish(self):
        def fake_review(title, text, source, note=""):
            self.review_calls.append((title, text, source))
            raise Rejected("검수를 통과하지 못했습니다.\n• 계속 틀림", problems=PROBLEMS,
                           draft=f"TITLE: {title}\n{text}")

        with mock.patch.object(rv, "review", side_effect=fake_review):
            with self.assertRaises(Rejected):
                m.main()
        self.assertEqual(len(self.review_calls), 3)
        self.assertEqual(len(self.write_calls), 2)
        self.assertEqual(len(self.posts), 0)
        self.assertEqual(len(self.telegram), 0)  # 실패 알림은 __main__ 블록에서 보냄

    def test_fallback2_skipped_when_too_few_news_left(self):
        # 후보가 MIN_NEWS(3)보다 적어지도록 flagged 번호를 많이 잡아 둠
        many_flags = [f"\"x{i}\" → 자료(뉴스 {i})와 다릅니다." for i in range(1, 5)]
        with mock.patch.object(m, "fetch_news", side_effect=lambda now: [dict(n) for n in NEWS[:4]]):
            def fake_review(title, text, source, note=""):
                self.review_calls.append((title, text, source))
                raise Rejected("검수를 통과하지 못했습니다.", problems=many_flags,
                               draft=f"TITLE: {title}\n{text}")
            with mock.patch.object(rv, "review", side_effect=fake_review):
                with self.assertRaises(Rejected):
                    m.main()
        self.assertEqual(len(self.write_calls), 1)  # 폴백 2 작성 안 함
        self.assertEqual(len(self.posts), 0)


class TestHelpers(unittest.TestCase):
    def test_drop_flagged_sections_keeps_summary_and_footer(self):
        draft = f"TITLE: 테스트\n{DRAFT_BODY}"
        trimmed, removed = m.drop_flagged_sections(draft, PROBLEMS, len(NEWS))
        self.assertEqual(removed, {2})
        self.assertIn("## 오늘의 한 줄 요약", trimmed)
        self.assertNotIn("상호저축은행", trimmed)
        self.assertNotIn("[NEWS_ID: 2]", trimmed)
        self.assertIn("#경제 #주식", trimmed)
        self.assertEqual(trimmed.count("## "), 3)

    def test_drop_flagged_sections_none_when_no_match(self):
        draft = f"TITLE: 테스트\n{DRAFT_BODY}"
        trimmed, removed = m.drop_flagged_sections(draft, ["\"없는 문장\" → 이유"], len(NEWS))
        self.assertIsNone(trimmed)
        self.assertEqual(removed, set())

    def test_drop_flagged_sections_quote_only(self):
        # 뉴스 번호 언급 없이 문장만 지적해도 그 섹션이 빠짐
        draft = f"TITLE: 테스트\n{DRAFT_BODY}"
        problems = ["\"이달 말 종료될 예정이었던 예금보험기금의 '상호저축은행 구조조정 특별계정'이 1년 연장되었습니다.\" → 기간이 틀림"]
        trimmed, removed = m.drop_flagged_sections(draft, problems, len(NEWS))
        self.assertEqual(removed, {2})
        self.assertNotIn("상호저축은행", trimmed)

    def test_flagged_news_ids(self):
        draft = f"TITLE: 테스트\n{DRAFT_BODY}"
        self.assertEqual(m.flagged_news_ids(PROBLEMS, draft, len(NEWS)), {2})
        self.assertEqual(m.flagged_news_ids(["\"코스피가 3,000을 넘었습니다.\" → 틀림"], draft, len(NEWS)), {1})

    def test_review_rejected_carries_problems_and_draft(self):
        # 1) 예외 속성 기본값 (하위 호환)
        e = Rejected("그냥 거절")
        self.assertEqual(e.problems, [])
        self.assertIsNone(e.draft)
        # 2) 3차까지 실패하면 마지막 problems/draft가 예외에 실림
        calls = []

        def fake_check(draft, source, note=""):
            calls.append(draft)
            return [f"\"문장{i}\" → 이유 {i}" for i in range(1)]

        with mock.patch.object(rv, "check", side_effect=fake_check), \
                mock.patch("auto_blog.ask_gemini", side_effect=lambda p: "TITLE: 고친 제목\n" + DRAFT_BODY), \
                mock.patch.object(rv, "GROQ_KEY", ""):
            with self.assertRaises(Rejected) as cm:
                rv.review("원래 제목", DRAFT_BODY, "자료")
        self.assertEqual(len(calls), 3)
        self.assertTrue(cm.exception.problems)
        self.assertTrue(cm.exception.draft.startswith("TITLE: 고친 제목"))
        # 3) 첫 검수에서 통과하면 기존과 같이 (제목, 본문) 반환
        with mock.patch.object(rv, "check", return_value=[]), mock.patch.object(rv, "GROQ_KEY", ""):
            title, body = rv.review("제목", DRAFT_BODY, "자료")
        self.assertEqual(title, "제목")
        self.assertEqual(body, DRAFT_BODY)


if __name__ == "__main__":
    unittest.main(verbosity=2)
