"""글 대신 나온 안내문과 글 앞뒤에 붙은 AI의 말(wlm/talk_ko.py). 지어낸 글만 쓴다."""
import tempfile
import unittest
from pathlib import Path

from wlm import restyle_v1_ko as R
from wlm import talk_ko as T

BODY = "어머니는 봄마다 마당에 상추를 심었다. 나는 그 옆에 앉아 흙을 만졌다.\n\n올해는 내가 심는다."
PLAN = "요청하신 글의 작성 계획을 [implementation_plan.md](file:///x/implementation_plan.md)에 정리했습니다. 검토해 주시면 진행하겠습니다."
DRAFT = "\n\n".join(" ".join(f"도서관은 {i * 4 + j + 1}월부터 밤 열 시까지 문을 열며, 이용자는 자료실과 열람실을 함께 이용할 수 있다." for j in range(4)) for i in range(4))
EX = ["\n\n".join(" ".join(f"{s} {i * 3 + j}번째 날에는 골목 끝 작은 가게에 들러 주인과 몇 마디를 나누고 집으로 걸어왔다." for j in range(3)) for i in range(5)) for s in ("봄의", "여름의", "가을의")]


class Talk(unittest.TestCase):
    def test_cuts_only_the_talk(self):
        heads = ["요청하신 글을 아래와 같이 고쳐 썼습니다.", "네, 예시 글의 문체로 수정했습니다.\n\n---", "**고친 글**", "아래는 초안을 예시 글의 문체로 바꾼 본문입니다:", ""]
        tails = ["더 수정이 필요하시면 말씀해 주세요.", "궁금하신 점이 있으시면 알려 주세요!", "이상은 초안을 고쳐 쓴 글입니다.", ""]
        for h in heads:
            for z in tails:
                with self.subTest(h=h, z=z):
                    self.assertEqual(T.cut_talk("\n\n".join(x for x in (h, BODY, z) if x), [BODY])[0].strip(), BODY)

    def test_keeps_ordinary_writing(self):
        for t in ("아래는 강이었다.\n\n" + BODY, "다음은 내 차례였다.\n\n" + BODY, BODY + "\n\n이상은 높고 현실은 낮았다.", BODY + "\n\n필요하면 다시 심으면 된다.",
                  "네, 하고 대답했다.\n\n" + BODY, BODY + "\n\n확인 전화는 끝내 오지 않았다.", "요청하신 글을 고쳐 썼습니다."):
            with self.subTest(t=t[:20]):
                self.assertEqual(T.cut_talk(t, []), (t, []))

    def test_keeps_what_the_author_writes(self):
        end = "궁금하신 점이 있으시면 댓글로 알려 주세요."
        self.assertEqual(T.cut_talk(BODY + "\n\n" + end, ["지난 글입니다.\n\n" + end])[1], [])
        self.assertEqual(T.cut_talk(BODY + "\n\n" + end, [BODY])[1], [end])

    def test_notice(self):
        self.assertTrue(T.notice(PLAN))
        self.assertFalse(T.notice(BODY))
        self.assertFalse(T.notice(PLAN, known=PLAN))

    def test_plan_without_a_link(self):
        plan = "도서관 야간 개관 글의 작성 계획을 정리했습니다. 검토 후 승인해 주시면 본문만 작성하겠습니다.\n\n" + DRAFT
        self.assertTrue(T.notice(plan))
        for t in ("시의회가 예산을 승인해 주면 공사가 시작된다.", "올해의 집필 계획을 세웠다. 봄에는 쉬기로 했다.", "앞으로 더 열심히 작성하겠습니다."):  # 하나만으로는 계획서로 보지 않는다
            self.assertFalse(T.notice(t), t)


    def test_tool_footer(self):
        foot = "[모델: 어떤 모델 · 보통 — 짧은 글]"
        self.assertEqual(T.cut_talk(BODY + "\n\n" + foot, [BODY]), (BODY + "\n", [foot]))
        self.assertEqual(T.cut_talk(BODY + "\n\n" + foot, [BODY + "\n\n" + foot])[1], [])  # 초안에 있던 줄이면 둔다
        self.assertEqual(T.cut_talk(BODY + "\n\n" + foot, [], draft=True)[1], [foot])
        self.assertEqual(T.cut_talk(BODY + "\n\n[홍길동 기자]", [], draft=True)[1], [])  # 사람이 쓴 줄일 수 있다


class EdgeLines(unittest.TestCase):
    """맨 앞·맨 끝의 제목 줄만 빠졌으면 코드가 되살린다. 가운데 줄이 빠지면 자리를 알 수 없어 다시 쓰게 한다."""
    P = [f"{w} 도서관은 밤 열 시까지 문을 열며 이용자는 자료실과 열람실을 함께 이용할 수 있고 주말에는 아이와 함께 오는 사람도 많다고 한다." for w in ("봄에", "여름에", "가을에")]

    def test_restored(self):
        for lines, lost in ((["# 밤의 도서관", *self.P], 0), ([*self.P, "[모델: 어떤 모델 · 보통]"], 3), (["# 밤의 도서관", "## 첫째", *self.P], 0)):
            draft = "\n\n".join(lines)
            got = R.keep_struct(draft, "\n\n".join(x for i, x in enumerate(lines) if i != lost))
            self.assertEqual(R.struct_lines(got), R.struct_lines(draft))
            self.assertEqual(R.NS(got), R.NS(draft))

    def test_middle_is_asked_again(self):
        lines = [self.P[0], "## 가운데", *self.P[1:]]
        self.assertIsNone(R.keep_struct("\n\n".join(lines), "\n\n".join(self.P)))


class InSkill(unittest.TestCase):
    def start(self, d, draft=DRAFT):
        d = Path(d)
        for i, e in enumerate(EX):
            (d / f"e{i}.md").write_text(e, encoding="utf-8")
        (d / "draft.md").write_text(draft, encoding="utf-8")
        return R.start(d / "draft.md", [d / f"e{i}.md" for i in range(3)], d / "run", "생활글")

    def test_notice_is_asked_again_even_when_it_quotes_the_draft(self):
        with tempfile.TemporaryDirectory() as d:
            run, _ = self.start(d)
            R.next_action(run)["output"].write_text(PLAN + "\n\n" + DRAFT, encoding="utf-8")
            a = R.next_action(run)
            self.assertEqual(a["stage"], "rewrite")
            self.assertIn("안내문", a["note"])

    def test_talk_is_removed_and_reported(self):
        with tempfile.TemporaryDirectory() as d:
            run, warn = self.start(d)
            self.assertFalse([w for w in warn if "안내말" in w])
            R.next_action(run)["output"].write_text("요청하신 글을 아래와 같이 고쳐 썼습니다.\n\n" + DRAFT, encoding="utf-8")
            R.next_action(run)
            self.assertTrue((run / "b.md").read_text(encoding="utf-8").startswith("도서관은"))
            a = R.next_action(run)
            while a["kind"] == "step":
                a["output"].write_text({"edit": '{"고칠 곳": []}', "find": '{"오류": []}'}.get(a["stage"], "{}"), encoding="utf-8")
                a = R.next_action(run)
            self.assertIn("안내말을 뺐습니다", (run / "report.md").read_text(encoding="utf-8"))

    def test_draft(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaises(R.InputError):
            self.start(d, PLAN + "\n\n" + DRAFT)
        with tempfile.TemporaryDirectory() as d:  # 사용자의 초안은 고치지 않고 알리기만 한다
            run, warn = self.start(d, "요청하신 글을 작성했습니다.\n\n" + DRAFT)
            self.assertTrue([w for w in warn if "안내말" in w])
            self.assertIn("요청하신 글을 작성했습니다.", (run / "input" / "draft.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
