import unittest

from wlm import surface_ko as S

EX = ["그러나, 그는 갔다. 회의가 열렸다. “좋다”고 했다.\n\n또한, 결과를 보고하였다. 예산이 늘었다.\n",
      "그리고, 시민이 모였다. 행사가 진행되었다.\n\n특히, 반응이 좋았다. 모두 웃었다…\n",
      "따라서, 다음에도 한다. 준비를 하였다.\n\n한편, 일정이 바뀌었다. 장소도 옮겼다.\n"]


class TestSurface(unittest.TestCase):
    def setUp(self):
        self.p = S.profile(EX)

    def test_profile(self):
        self.assertEqual(self.p["dquote"], "curly")
        self.assertEqual(self.p["conj_comma"], 1.0)
        self.assertEqual(self.p["ellipsis"], "…")
        self.assertAlmostEqual(self.p["spp"]["mean"], 13 / 6)

    def test_quotes_curly_and_unbalanced_left_alone(self):
        t, n = S._quote_style('그는 "좋다"고 했다.', self.p)
        self.assertEqual(t, "그는 “좋다”고 했다.")
        t, n = S._quote_style('그는 "좋다고 했다.', self.p)
        self.assertEqual((t, n), ('그는 "좋다고 했다.', 0))

    def test_conj_comma_add(self):
        t, n = S._conj_comma("그러나 그는 갔다. 비가 왔다.\n", 1.0)
        self.assertTrue(t.startswith("그러나, 그는"))
        self.assertEqual(n, 1)

    def test_conj_comma_mixed_habit_untouched(self):
        self.assertEqual(S._conj_comma("그러나 그는 갔다.\n", 0.3), ("그러나 그는 갔다.\n", 0))

    def test_hayeot_down(self):
        t, n = S._to_hayeot("보고하였다. 진행되었다. 갔다.\n", 0.0)
        self.assertEqual(t, "보고했다. 진행됐다. 갔다.\n")
        self.assertEqual(n, 2)

    def test_hayeot_up_partial(self):
        t, n = S._to_hayeot("했다. 했다. 했다. 했다.\n", 0.5)
        self.assertEqual(t.count("하였"), 2)

    def test_relayout_split_keeps_sentence_order(self):
        long = "가는 왔다. 나는 갔다. 다는 섰다. 라는 앉았다. 그러나 마는 웃었다. 바는 울었다.\n"
        t, n = S._relayout(long, self.p)
        self.assertGreater(n, 0)
        self.assertTrue(S.same_content(long, t))
        self.assertIn("\n\n그러나", t)  # 접속부사 앞에서 자른다

    def test_relayout_merge(self):
        p = dict(self.p, spp={"mean": 3.0, "lo": 2.5, "hi": 3.5})
        t, n = S._relayout("가.\n\n나.\n\n다.\n\n라.\n", p)
        self.assertGreater(n, 0)
        self.assertTrue(S.same_content("가.\n\n나.\n\n다.\n\n라.\n", t))

    def test_apply_is_content_safe(self):
        src = '그러나 결과를 보고하였다. 그는 "좋다"고 했다... 예산이 늘었다. 시민이 왔다. 또 행사가 열렸다. 모두 웃었다.\n'
        t, log = S.apply(src, self.p)
        self.assertTrue(S.same_content(src, t))
        self.assertTrue(log)

    def test_same_content_catches_word_change(self):
        self.assertFalse(S.same_content("예산이 늘었다.", "예산이 줄었다."))


if __name__ == "__main__":
    unittest.main()


class TestRelayout2(unittest.TestCase):
    PL = {"q1": 60, "med": 80, "q3": 100, "min": 40, "max": 140, "n": 10}

    def test_never_cuts_inside_quote(self):
        s = ["그는 말했다.", "“첫째 문장이다.", "둘째 문장이다.", "셋째 문장이다.”", "회의가 끝났다.", "모두 돌아갔다."]
        for c in S._segment(s, self.PL):
            pre = " ".join(s[:c + 1])
            self.assertEqual(pre.count("“"), pre.count("”"))

    def test_never_cuts_after_neundeyo(self):
        s = ["값이 아주 싼 편인데요.", "찾는 사람이 줄었기 때문입니다.", "농가는 걱정이 많습니다.", "정부도 대책을 냈습니다.", "효과는 아직 모릅니다."]
        self.assertNotIn(0, S._segment(s, self.PL))

    def test_sizes_follow_char_profile(self):
        s = ["가나다라마바사아자차카타파하 가나다라마바사.", "가나다라마바사아자차카타파하 가나다라마바사."] * 6
        t = " ".join(s) + "\n"
        out, n = S.relayout2(t, self.PL)
        self.assertGreater(n, 0)
        self.assertTrue(S.same_content(t, out))
        for p in out.strip().split("\n\n"):
            self.assertLessEqual(len(p), self.PL["max"])

    def test_heading_lines_kept(self):
        t = "**제목 줄**\n\n" + "가나다라마바사아자차카타파하 문장이다. " * 8 + "\n"
        out, _ = S.relayout2(t, self.PL)
        self.assertTrue(out.startswith("**제목 줄**\n\n"))


class TestEndComma(unittest.TestCase):
    def test_drop_when_author_never_uses(self):
        t, n = S._drop_end_comma("비가 오고, 바람이 불며, 날이 춥다. 그는 갔고 나는 남았다.\n", 0.0)
        self.assertEqual((t, n), ("비가 오고 바람이 불며 날이 춥다. 그는 갔고 나는 남았다.\n", 2))

    def test_keep_when_author_uses(self):
        src = "비가 오고, 바람이 불며, 날이 춥다.\n"
        self.assertEqual(S._drop_end_comma(src, 0.2), (src, 0))

    def test_same_content_ignores_end_comma(self):
        self.assertTrue(S.same_content("비가 오고, 바람이 분다.", "비가 오고 바람이 분다."))
