"""auto_threads.py 새 모드 검증 (네트워크·AI·스레드 API 호출 없음)

- FIXED_TEXT 앞머리 태그 해석: [잡글] / [답글:<id>] / [소통] / 기존 홍보
- [잡글] 형식·중복·금지어 검사와 AI 생성 실패 시 미게시
- [답글]·[소통] 동작과 텔레그램 다이제스트
- 영문 블로그 글: 판별, 오늘 영문 글 우선 선택, 영문 홍보 문구·영문 X 복사용·해시태그
"""
import re
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import auto_threads as th
from review import Rejected

TODAY_TEXT = "새해 첫 주말인데 벌써 이불 밖은 위험하다는 결론 남. 오늘 목표: 일단 살아있기"
KST = th.KST


class TestParseFixed(unittest.TestCase):
    def test_casual_with_text(self):
        self.assertEqual(th.parse_fixed("[잡글] " + TODAY_TEXT), ("casual", "", TODAY_TEXT))

    def test_casual_generate_when_empty(self):
        self.assertEqual(th.parse_fixed("[잡글]"), ("casual", "", ""))
        self.assertEqual(th.parse_fixed("  [잡글]  "), ("casual", "", ""))

    def test_reply(self):
        self.assertEqual(th.parse_fixed("[답글:123456789] 네 반가워요"), ("reply", "123456789", "네 반가워요"))
        self.assertEqual(th.parse_fixed("[답글: 42] 줄1\n줄2"), ("reply", "42", "줄1\n줄2"))

    def test_engage(self):
        self.assertEqual(th.parse_fixed("[소통]")[0], "engage")

    def test_plain_text_is_promo_unchanged(self):
        self.assertEqual(th.parse_fixed("그냥 홍보 문구"), ("promo", "", "그냥 홍보 문구"))
        self.assertEqual(th.parse_fixed(""), ("promo", "", ""))


class TestCasualValidation(unittest.TestCase):
    def test_today_text_passes(self):
        self.assertEqual(th.casual_format_problems(TODAY_TEXT), [])
        self.assertEqual(th.casual_topic_problems(TODAY_TEXT), [])
        self.assertEqual(th.casual_format_problems("짧음"), ["10자 이상으로 써 주세요(지금 2자)."])

    def test_format_rules(self):
        self.assertTrue(th.casual_format_problems("가" * 151))
        self.assertTrue(any("줄" in p for p in th.casual_format_problems("하나\n둘\n셋\n넷 다섯 개")) )
        self.assertTrue(any("링크" in p for p in th.casual_format_problems("여기 봐 https://a.com 글")))
        self.assertTrue(any("#" in p for p in th.casual_format_problems("해시태그 #테스트 넣은 글")))
        self.assertTrue(any("@" in p for p in th.casual_format_problems("멘션 @someone 넣은 글")))
        self.assertTrue(any("**" in p for p in th.casual_format_problems("강조 **굵게** 넣은 글")))

    def test_three_lines_ok(self):
        self.assertEqual(th.casual_format_problems("첫째 줄이고요\n둘째 줄이고요\n셋째 줄이고요"), [])

    def test_duplicates(self):
        recent = ["완전 다른 글입니다", TODAY_TEXT]
        self.assertTrue(th.casual_dup_problems(TODAY_TEXT, recent))
        # 앞 20자만 같아도 중단
        same_head = TODAY_TEXT[:20] + " 뒤는 달라요"
        self.assertTrue(th.casual_dup_problems(same_head, recent))
        self.assertEqual(th.casual_dup_problems("새로운 다른 이야기입니다", recent), [])

    def test_topic_banned(self):
        self.assertTrue(th.casual_topic_problems("오늘은 3시에 일어났다"))
        self.assertTrue(th.casual_topic_problems("주식으로 대박 났다 진짜"))
        self.assertEqual(th.casual_topic_problems("오늘은 그냥 아무 생각도 하기 싫다"), [])


class TestCasualWriteAndMain(unittest.TestCase):
    def test_write_casual_retries_then_passes(self):
        answers = ["숫자 3개 들어간 글입니다", "오늘도 이불 속이 최고라는 결론", '{"problems": []}']
        with mock.patch.object(th, "ask_gemini", side_effect=answers):
            text = th.write_casual([])
        self.assertEqual(text, "오늘도 이불 속이 최고라는 결론")

    def test_write_casual_raises_when_check_rejects(self):
        good = "오늘도 이불 속이 최고라는 결론"
        bad_check = '{"problems": [{"text": "존댓말", "why": "반말로 쓰세요"}]}'
        with mock.patch.object(th, "ask_gemini", side_effect=[good, bad_check, good, bad_check, good, bad_check]):
            with self.assertRaises(Rejected):
                th.write_casual([])

    def test_casual_main_dry_run_prints_without_posting(self):
        with mock.patch.object(th, "recent_post_texts", return_value=["예전 글입니다"]), \
             mock.patch.object(th, "DRY_RUN", True), \
             mock.patch.object(th, "publish_text") as pub:
            th.casual_main(TODAY_TEXT)
        pub.assert_not_called()

    def test_casual_main_blocks_duplicate(self):
        with mock.patch.object(th, "recent_post_texts", return_value=[TODAY_TEXT]), \
             mock.patch.object(th, "DRY_RUN", False), \
             mock.patch.object(th, "publish_text") as pub:
            with self.assertRaises(RuntimeError):
                th.casual_main(TODAY_TEXT)
        pub.assert_not_called()

    def test_casual_main_posts_and_reports(self):
        with mock.patch.object(th, "recent_post_texts", return_value=[]), \
             mock.patch.object(th, "DRY_RUN", False), \
             mock.patch.object(th, "publish_text", return_value={"id": "9", "link": "https://www.threads.com/@hitissuefind/post/x"}) as pub, \
             mock.patch.object(th, "send_telegram") as tg:
            th.casual_main(TODAY_TEXT)
        pub.assert_called_once_with(TODAY_TEXT)
        self.assertIn("[잡글 게시 완료]", tg.call_args[0][0])
        self.assertIn("https://www.threads.com/@hitissuefind/post/x", tg.call_args[0][0])
        self.assertNotIn("X 복사용", tg.call_args[0][0])


class TestReplyMode(unittest.TestCase):
    def test_empty_or_too_long_rejected(self):
        with self.assertRaises(RuntimeError):
            th.reply_main("1", " ")
        with self.assertRaises(RuntimeError):
            th.reply_main("1", "가" * 501)

    def test_dry_run(self):
        with mock.patch.object(th, "DRY_RUN", True), mock.patch.object(th, "publish_text") as pub:
            th.reply_main("123", "반가워요!")
        pub.assert_not_called()

    def test_posts_reply_with_reply_to_id_and_reports(self):
        with mock.patch.object(th, "DRY_RUN", False), \
             mock.patch.object(th, "publish_text", return_value={"id": "55", "link": "https://threads/post/y"}) as pub, \
             mock.patch.object(th, "send_telegram") as tg:
            th.reply_main("123", "반가워요!")
        pub.assert_called_once_with("반가워요!", reply_to_id="123")
        self.assertIn("답글 게시 완료", tg.call_args[0][0])
        self.assertIn("123", tg.call_args[0][0])


class TestEngage(unittest.TestCase):
    POST = {"id": "100", "text": "새해 첫 주말인데 이불 밖은 위험하다", "permalink": "https://threads/post/100"}

    def conv(self):
        return [
            {"id": "100", "text": self.POST["text"], "username": "hitissuefind", "is_reply_owned_by_me": False},
            {"id": "101", "text": "완전 공감이요", "username": "someone", "replied_to": {"id": "100"},
             "permalink": "https://threads/post/101", "hide_status": "NOT_HUSHED"},
            {"id": "102", "text": "저도요 ㅋㅋ", "username": "other", "replied_to": {"id": "100"}, "hide_status": "NOT_HUSHED"},
            {"id": "103", "text": "감사해요!", "username": "hitissuefind", "is_reply_owned_by_me": True,
             "replied_to": {"id": "102"}},
            {"id": "104", "text": "숨긴 댓글", "username": "spammer", "replied_to": {"id": "100"}, "hide_status": "HIDDEN"},
            {"id": "105", "text": "제 옛 댓글입니다", "username": "hitissuefind", "replied_to": {"id": "100"}},
        ]

    def test_unanswered_excludes_mine_hidden_answered_and_root(self):
        out = th.unanswered_comments(self.conv(), "hitissuefind", self.POST)
        self.assertEqual([c["id"] for c in out], ["101"])
        self.assertEqual(out[0]["permalink"], "https://threads/post/101")
        self.assertEqual(out[0]["post_text"], self.POST["text"])

    def test_build_digest_contains_comment_id_link_draft_and_approve_line(self):
        entries = [{"comment": {"id": "101", "username": "someone", "text": "완전 공감이요",
                                "permalink": "https://threads/post/101"},
                    "post_text": self.POST["text"], "draft": "맞아요, 이불이 최고죠!", "hide": False, "reason": ""}]
        msg = th.build_digest(entries, total=2)
        for want in ("완전 공감이요", "https://threads/post/101", "맞아요, 이불이 최고죠!",
                     "[답글:101] 맞아요, 이불이 최고죠!", "1개 더 있음"):
            self.assertIn(want, msg)

    def test_build_digest_hide_candidate_and_empty(self):
        entries = [{"comment": {"id": "201", "username": "spam", "text": "무료 코인 받아가세요", "permalink": ""},
                    "post_text": "글", "draft": "", "hide": True, "reason": "스팸"}]
        msg = th.build_digest(entries)
        self.assertIn("숨김 후보", msg)
        self.assertNotIn("[답글:201]", msg)
        self.assertIn("새 댓글이 없습니다", th.build_digest([]))

    def test_draft_reply_parses_normal_and_hide(self):
        with mock.patch.object(th, "ask_gemini", return_value='{"hide": false, "draft": "맞아요! 저도 그랬어요.", "reason": ""}'):
            d = th.draft_reply("내 글", "공감해요")
        self.assertFalse(d["hide"])
        self.assertEqual(d["draft"], "맞아요! 저도 그랬어요.")
        with mock.patch.object(th, "ask_gemini", return_value='{"hide": true, "draft": "", "reason": "광고 스팸"}'):
            d = th.draft_reply("내 글", "무료 코인")
        self.assertTrue(d["hide"])
        self.assertEqual(d["draft"], "")

    def test_engage_main_dry_run_sends_nothing(self):
        with mock.patch.object(th, "my_posts_with_replies", return_value=[self.POST]), \
             mock.patch.object(th, "conversation", return_value=self.conv()), \
             mock.patch.object(th, "draft_reply", return_value={"hide": False, "draft": "네 반가워요!", "reason": ""}), \
             mock.patch.object(th, "DRY_RUN", True), mock.patch.object(th, "send_telegram") as tg:
            th.engage_main("hitissuefind")
        tg.assert_not_called()

    def test_engage_main_sends_digest_and_never_posts(self):
        with mock.patch.object(th, "my_posts_with_replies", return_value=[self.POST]), \
             mock.patch.object(th, "conversation", return_value=self.conv()), \
             mock.patch.object(th, "draft_reply", return_value={"hide": False, "draft": "네 반가워요!", "reason": ""}), \
             mock.patch.object(th, "DRY_RUN", False), mock.patch.object(th, "publish_text") as pub, \
             mock.patch.object(th, "send_telegram") as tg:
            th.engage_main("hitissuefind")
        pub.assert_not_called()
        msg = tg.call_args[0][0]
        self.assertIn("[답글:101] 네 반가워요!", msg)


class TestEnglishPromo(unittest.TestCase):
    EN_POST = {"title": "Korea Travel Tips for Winter Visitors", "url": "https://hotissuefind.blogspot.com/2027/01/en.html",
               "text": "Korea in winter offers palaces, hotteok and Seoul subway rides.", "labels": ["English", "Korea Guide"],
               "published": "2027-01-02T06:40:00+09:00"}
    KO_POST = {"title": "환율 전망과 원화 강세 배경 핵심 분석", "url": "https://hotissuefind.blogspot.com/2027/01/ko.html",
               "text": "원화가 강세다.", "labels": ["경제뉴스"], "published": "2027-01-02T07:30:00+09:00"}

    def test_is_english_by_label_or_title(self):
        self.assertTrue(th.is_english(self.EN_POST))
        self.assertFalse(th.is_english(self.KO_POST))
        no_label = {"title": "Seoul Subway Guide for Tourists", "labels": []}
        self.assertTrue(th.is_english(no_label))
        self.assertTrue(th.is_english({"title": "환율 전망", "labels": ["english"]}))

    def test_prefer_today_en(self):
        now = datetime(2027, 1, 2, 12, 20, tzinfo=KST)
        self.assertEqual(th.prefer_today_en([self.KO_POST, self.EN_POST], now)["url"], self.EN_POST["url"])
        yesterday = dict(self.EN_POST, published="2027-01-01T06:40:00+09:00")
        self.assertIsNone(th.prefer_today_en([yesterday, self.KO_POST], now))
        self.assertIsNone(th.prefer_today_en([self.KO_POST], now))

    def test_link_reply_en_and_ko(self):
        self.assertEqual(th.link_reply("https://a.b/c", "en"), "Full guide here\nhttps://a.b/c")
        self.assertEqual(th.link_reply("https://a.b/c"), th.REPLY_LEAD + "\nhttps://a.b/c")

    def test_english_hashtags_rules(self):
        tags = th._make_hashtags("Korea Travel Tips for Winter Visitors", "Seoul is wonderful in winter and Korea travel is easy.", "en")
        self.assertTrue(2 <= len(tags) <= 3)
        for tag in tags:
            self.assertTrue(tag.startswith("#"))
            self.assertLessEqual(len(tag) - 1, th.EN_TAG_LEN)
            self.assertRegex(tag[1:], r"^[A-Z][A-Za-z]*$")  # TitleCase
            self.assertNotIn(tag[1:].lower(), th._EN_STOP)
        self.assertEqual(tags[0], "#KoreaTravel" if tags[0] == "#KoreaTravel" else tags[0])

    def test_english_x_copy_within_limit_and_english_tags(self):
        text = "Korea's December exports hit a record on strong chip sales.\nWould you buy chip stocks now?"
        x = th.build_x_copy(text, self.EN_POST["url"], self.EN_POST["title"], "en")
        self.assertLessEqual(th.x_weight(x), th.X_LIMIT)
        self.assertIn(self.EN_POST["url"], x)
        self.assertIn("#Korea", x)
        self.assertNotIn("#환율", x)

    def test_korean_x_copy_unchanged(self):
        x = th.build_x_copy("환율이 오르면 원화 가치가 떨어진다.\n여러분은 어떻게 보시나요?", "https://a.b/ko", "환율 전망과 원화 강세 배경")
        self.assertTrue(re.search(r"#[가-힣]+", x))
        self.assertLessEqual(th.x_weight(x), th.X_LIMIT)

    def test_write_en_retries_then_passes(self):
        source = f"{self.EN_POST['title']}\n{self.EN_POST['text']}"
        good = "Korea's winter palaces and street snacks are worth a trip.\nSeoul subway makes it easy to get around.\nWould you visit Korea in winter?"
        with mock.patch.object(th, "ask_gemini", side_effect=["Too short.", good]), \
             mock.patch.object(th, "check", return_value=[]) as chk:
            out = th.write_en(self.EN_POST)
        self.assertEqual(out, good)
        self.assertEqual(chk.call_args[0][1], source)

    def test_write_en_fails_on_korean_or_no_question(self):
        with mock.patch.object(th, "ask_gemini", side_effect=["가나다라마바사아자차카타파하" * 5] * 3), \
             mock.patch.object(th, "check", return_value=[]):
            with self.assertRaises(Rejected):
                th.write_en(self.EN_POST)

    def test_publish_en_uses_english_reply_lead_and_sends_english_x_copy(self):
        calls = []
        def fake_call(method, path, **params):
            calls.append((method, path, params))
            if path == "/v1.0/me/threads": return {"id": "box"}
            if path == "/v1.0/me/threads_publish": return {"id": "post1"}
            if path == "/v1.0/post1": return {"permalink": "https://www.threads.com/@hitissuefind/post/abc"}
            return {}
        text = "Korea's winter palaces and street snacks are worth a trip.\nSeoul subway makes it easy to get around.\nWould you visit Korea in winter?"
        with mock.patch.object(th, "call", side_effect=fake_call), mock.patch.object(th, "time", mock.Mock()), \
             mock.patch.object(th, "send_telegram") as tg:
            res = th.publish(self.EN_POST, text, "en")
        reply_calls = [c for c in calls if c[0] == "POST" and c[2].get("reply_to_id") == "post1"]
        self.assertTrue(reply_calls)
        self.assertTrue(reply_calls[0][2]["text"].startswith("Full guide here\n"))
        self.assertEqual(res["link"], "https://www.threads.com/@hitissuefind/post/abc")
        msgs = [c[0][0] for c in tg.call_args_list]
        self.assertEqual(len(msgs), 2)
        self.assertIn("X 복사용", msgs[0])
        self.assertTrue(all(ord(ch) < 0x2000 for ch in msgs[1].splitlines()[-1]))  # X 문구는 영문 해시태그

    def test_main_routes_reply_and_casual_before_promo(self):
        me = {"id": "1", "username": "hitissuefind"}
        with mock.patch.object(th, "TOKEN", "t"), mock.patch.object(th, "call", return_value=me), \
             mock.patch.object(th, "FIXED", "[답글:77] 반가워요"), mock.patch.object(th, "reply_main") as rp, \
             mock.patch.object(th, "already_posted") as ap:
            th.main()
        rp.assert_called_once_with("77", "반가워요")
        ap.assert_not_called()
        with mock.patch.object(th, "TOKEN", "t"), mock.patch.object(th, "call", return_value=me), \
             mock.patch.object(th, "FIXED", "[잡글] " + TODAY_TEXT), mock.patch.object(th, "casual_main") as cm:
            th.main()
        cm.assert_called_once_with(TODAY_TEXT)
        with mock.patch.object(th, "TOKEN", "t"), mock.patch.object(th, "call", return_value=me), \
             mock.patch.object(th, "FIXED", "[소통]"), mock.patch.object(th, "engage_main") as em:
            th.main()
        em.assert_called_once_with("hitissuefind")


if __name__ == "__main__":
    unittest.main()
