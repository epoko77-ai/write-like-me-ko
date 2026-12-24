import unittest

from wlm import guard_ko as GD

DRAFT = "체험은 10초면 끝났다. 입장료는 3000원이다. 시민 누구나 참여할 수 있다. 행사는 매주 열린다.\n"


class TestGuard(unittest.TestCase):
    def test_clean_rewrite_no_flags(self):
        out = "체험은 단 10초면 끝났다. 입장료는 3000원이다.\n\n시민이라면 누구나 참여할 수 있다. 행사는 매주 열린다.\n"
        self.assertEqual(GD.check(DRAFT, out)["flags"], [])

    def test_hearsay_and_number_flagged(self):
        out = "체험은 10초면 끝났다고 한다. 입장료는 5000원이다. 시민 누구나 참여할 수 있다. 행사는 매주 열린다.\n"
        r = GD.check(DRAFT, out)
        self.assertIn("숫자", r["doc"])
        reasons = [x for f in r["flags"] for x in f["reasons"]]
        self.assertTrue(any(x.startswith("전언") for x in reasons))
        self.assertTrue(any(x.startswith("숫자") for x in reasons))

    def test_modal_dropped(self):
        out = "체험은 10초면 끝났다. 입장료는 3000원이다. 시민 누구나 참여한다. 행사는 매주 열린다.\n"
        self.assertEqual([f["reasons"] for f in GD.check(DRAFT, out)["flags"]], [["가능 1→0"]])

    def test_ppunman_anira_not_negation(self):
        out = "뿐만 아니라 체험은 10초면 끝났다. 입장료는 3000원이다. 시민 누구나 참여할 수 있다. 행사는 매주 열린다.\n"
        self.assertEqual(GD.check(DRAFT, out)["flags"], [])

    def test_future_l_geot(self):
        self.assertEqual(GD._counts("다음 단계가 열릴 것이다.")["미래·의지"], 1)
        self.assertEqual(GD._counts("중요한 것이다.")["미래·의지"], 0)

    def test_revert_restores_meaning(self):
        out = "체험은 10초면 끝났다고 한다. 입장료는 3000원이다. 시민 누구나 참여할 수 있다.\n\n행사는 매주 열린다.\n"
        r = GD.check(DRAFT, out)
        fixed = GD.revert(DRAFT, out, r["flags"])
        self.assertEqual(GD.check(DRAFT, fixed)["flags"], [])
        self.assertIn("\n\n", fixed)  # 문단 자리는 고친 글을 따른다

    def test_omission_reinserted(self):
        out = "체험은 10초면 끝났다. 시민 누구나 참여할 수 있다. 행사는 매주 열린다.\n"
        r = GD.check(DRAFT, out)
        self.assertTrue(any("누락" in x for f in r["flags"] for x in f["reasons"]))
        fixed = GD.revert(DRAFT, out, r["flags"])
        self.assertLess(fixed.index("3000원"), fixed.index("시민"))


if __name__ == "__main__":
    unittest.main()


class TestCopied(unittest.TestCase):
    EX = ["나는 그날 아침 시장 골목 끝에서 오래된 국숫집 간판을 처음 보았다. 맛은 평범했다."]

    def test_copy_from_example(self):
        out = "취재를 마치고 나는 그날 아침 시장 골목 끝에서 오래된 국숫집 간판을 처음 보았다."
        r = GD.copied(out, self.EX, draft="취재를 마치고 국숫집 간판을 보았다.")
        self.assertTrue(r["flag"])
        self.assertEqual(r["spans"], [(2, 13)])

    def test_draft_phrase_not_copy(self):
        d = "나는 그날 아침 시장 골목 끝에서 국숫집을 찾았다."
        r = GD.copied("나는 그날 아침 시장 골목 끝에서 국숫집을 찾았다.", self.EX, draft=d)
        self.assertFalse(r["flag"])

    def test_short_overlap_ok(self):
        r = GD.copied("그날 아침 시장 골목에 갔다.", self.EX)
        self.assertFalse(r["flag"])
        self.assertEqual(r["tokens"], 0)

    def test_punct_ignored(self):
        out = "나는, 그날 아침 시장 골목 끝에서 오래된 국숫집 간판을 봤다."
        self.assertTrue(GD.copied(out, self.EX)["flag"])
