"""스킬 v1 실행기(wlm.restyle_v1_ko)의 합성 검증. 원문·네트워크·LLM 없음.

- 프롬프트와 계산 함수가 1-9 확인 시험(tools/experiments/r9_confirm.py)과 같은지 대조한다.
- 호스트 모델 대신 정해 둔 출력을 넣어 start → next → approve 흐름을 끝까지 돈다.
"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from wlm import restyle_v1_ko as V
from wlm import surface_ko as SK

ROOT = Path(__file__).resolve().parents[1]
CLI = "도구·셸 명령을 쓰지 말고 파일을 읽지 마라. 권한이 거부돼도 최종 답만 출력하라. "

PLACES = ["동네 시장", "아침 버스", "작은 도서관", "골목 식당", "주말 공원", "학교 운동장", "오래된 서점", "마을 회관",
          "강가 산책로", "기차역 대합실", "시청 광장", "어시장 골목", "산자락 절집", "바닷가 마을", "읍내 장터", "옛 우체국"]
THINGS = ["정", "손맛", "여유", "기억", "웃음", "고집", "인심", "추억", "온기", "끈기", "체면", "솜씨", "배짱", "눈치", "염치", "흥"]


def long_sent(i: int) -> str:
    return f"{PLACES[i]}에서 만난 사람들은 저마다 {THINGS[i]}을 이야기했고 나는 그 말을 오래 곱씹으며 천천히 걸어서 집으로 돌아왔다."


def example(seed: int) -> str:
    paras = []
    for p in range(6):
        j = (seed * 5 + p) % 16
        paras.append(f"{PLACES[j]}에 갔다. 거기엔 ‘{THINGS[j]}’이 있었다. 그건 오래 남았다.")
    return "\n\n".join(paras) + "\n"


DRAFT = "\n\n".join(" ".join(long_sent(p * 4 + j) for j in range(4)) for p in range(3)) + "\n"


def _run(args: list[str]) -> str:
    buf = io.StringIO()
    with redirect_stdout(buf):
        V.main(args)
    return buf.getvalue()


def _field(out: str, key: str) -> str:
    return next(line.split(" ", 1)[1] for line in out.splitlines() if line.startswith(key + " "))


def _run_answer(out: str, run: Path, text: str) -> str:
    Path(_field(out, "OUTPUT")).write_text(text, encoding="utf-8")
    return _run(["next", str(run)])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        (self.d / "draft.md").write_text(DRAFT, encoding="utf-8")
        self.exs = []
        for k in range(3):
            p = self.d / f"ex{k + 1}.md"
            p.write_text(example(k), encoding="utf-8")
            self.exs.append(str(p))

    def tearDown(self):
        self.tmp.cleanup()

    def start(self, *extra: str) -> tuple[Path, str]:
        out = _run(["start", "--draft", str(self.d / "draft.md"), "--examples", *self.exs, "--dir", str(self.d / "run"), *extra])
        return Path(_field(out, "RUN")), out

    def answer(self, out: str, text: str) -> str:
        Path(_field(out, "OUTPUT")).write_text(text, encoding="utf-8")
        return _run(["next", str(self.d / "run")])


class TestSameAs19(unittest.TestCase):
    """1-9 확인 시험과 프롬프트·계산이 같아야 한다."""

    @classmethod
    def setUpClass(cls):
        if not (ROOT / "tools" / "experiments" / "r9_confirm.py").exists():  # 실험 코드가 없는 설치본에서만 건너뛴다
            raise unittest.SkipTest("실험 코드 없음")
        sys.path[:0] = [str(ROOT / "tools" / "experiments"), str(ROOT / "tools" / "analysis")]
        import para_place as PP
        import r6_patch as RP
        import r9_confirm as R9
        import rewrite_pilot as P
        cls.P, cls.PP, cls.RP, cls.R9 = P, PP, RP, R9

    def test_prompts(self):
        self.assertEqual(V.REWRITE, self.P.A1_PROMPT)
        self.assertEqual(V.EDIT, self.R9.EDIT.replace(CLI, ""))
        self.assertEqual(V.MERGE, self.R9.MERGE.replace(CLI, ""))
        self.assertEqual(V.SPLIT, self.PP.SPLIT.replace(CLI, ""))
        import r20_find_check as R20
        self.assertEqual(V.FIND, R20.FIND2)  # 1-20 내용 확인 프롬프트(초안 구절·중대)
        for p in (self.R9.EDIT, self.R9.MERGE, self.PP.SPLIT):
            self.assertIn(CLI, p)  # 뺀 문장이 실제로 있던 문장이다

    def test_examples_block(self):
        self.assertEqual(V.examples_block(["가", "나"]), self.P.examples_block(["가", "나"]))

    def test_plan_and_apply(self):
        norm = V.load_norms()["생활글"]
        exs = [example(k) for k in range(3)]
        e = V.entries(exs, norm)
        I = V.registry()
        x = [V.xall(t) for t in exs]
        self.assertEqual(e, {iid: self.R9.PF.code_entry(I[iid], x, norm) for iid in V.ITEMS})
        tasks = V.plan_tasks(DRAFT, e, split=True)  # 1-9는 긴 문장도 나눴다
        self.assertEqual(tasks, self.R9.plan_tasks(DRAFT, e, V.ALLOW))
        self.assertEqual(V.plan_tasks(DRAFT, e), [t for t in tasks if t[2] != "split"])
        self.assertTrue(tasks)
        items = [{"구절": "동네 시장에서 만난 사람들은 저마다 정을 이야기했고 나는", "바꿀 말": "동네 시장에서 만난 사람들은 저마다 정을 이야기했다. 나는", "할 일": "문장"},
                 {"구절": "아침 버스에서 만난 사람들은 저마다 손맛을 이야기했고", "바꿀 말": "아침 버스에서 만난 사람들은 저마다 손맛을 얘기했고", "할 일": "준말"},
                 {"구절": "골목 식당에서 만난 사람들은 저마다 기억을", "바꿀 말": "골목 식당에서 만난 사람들은 저마다 ‘기억’을", "할 일": "따옴표"},
                 {"구절": "작은 도서관", "바꿀 말": "큰 도서관", "할 일": "어휘"}]
        targets = {t[0]: t[4] for t in tasks}
        kinds = {t[0] for t in tasks}
        mine = V.stage1_result(DRAFT, tasks, items)
        ref = self.R9.stage1_result(DRAFT, targets, items, kinds, V.ALLOW)
        self.assertEqual(mine[0], ref[0])
        self.assertEqual(mine[1]["applied"], dict(ref[1]["applied"]))
        self.assertEqual(mine[1]["dropped"], dict(ref[1]["dropped"]))
        self.assertEqual(mine[1]["reverted"], sorted(ref[1]["reverted"]))
        job = V.para_job(DRAFT, e["S3-02"], exs)
        rjob = self.R9.para_job(DRAFT, e["S3-02"], exs)
        self.assertEqual((job["kind"], job["n"], job["prompt"]), (rjob[0], rjob[1], rjob[2].replace(CLI, "")))
        if job["kind"] == "split":
            free = [k for k in range(1, job["tot"] + 1) if k not in job["firsts"]][:job["n"]]
            o = {"나눌 곳": free}
            self.assertEqual(V.para_apply(job, o), self.R9.para_apply(rjob, o))

    def test_replay_19(self):
        """1-9에서 실제로 받은 편집을 v1 검사로 다시 적용하면 W1이 글자까지 같다(로컬 자료가 있을 때만)."""
        sp = ROOT / "_workspace" / "r9" / "state.json"
        if not sp.exists():
            self.skipTest("1-9 로컬 자료 없음")
        S = json.loads(sp.read_text(encoding="utf-8"))
        norms = V.load_norms()
        genre = {"N1": "생활글", "N2": "칼럼"}
        n = 0
        for g, w in S["writers"].items():
            k = S["skill"][g]
            self.assertEqual(SK.paragraphs(V.para_norm(w["B"])), SK.paragraphs(w["B"]))
            tasks = V.plan_tasks(w["B"], V.entries(w["examples"], norms[genre[w["sample"]]]), split=True)
            self.assertEqual([(t[0], t[1], t[2], t[4]) for t in tasks], [tuple(x) for x in k["tasks"]])
            if tasks:
                self.assertEqual(V.stage1_result(w["B"], tasks, k.get("edits", []))[0], k["W1"])
                n += 1
        self.assertEqual(n, 12)


class TestReport(unittest.TestCase):
    """보고서 모드: 개조식·제목 줄은 글자 그대로, 줄글만 바뀐다."""
    T = ("## 1. 현황\n\n"
         "농가 소득은 지난 10년간 정체되었다. 생산비는 꾸준히 올랐다. 그 결과 수익성이 낮아졌다.\n\n"
         "고령화도 빠르게 진행되었다. 젊은 인력의 유입은 줄었다.\n"
         "○ 정책 대응이 필요함\n"
         "  - 소득 안정 장치 보완\n\n"
         "지원 제도는 여러 갈래로 나뉘어 있다. 그래서 효과를 따로 보기 어렵다.\n\n"
         "제도를 하나로 묶자는 주장도 있다. 다만 부처 간 조정이 먼저다.\n")

    def test_layout_roundtrip(self):
        L = V.report_layout(self.T)
        self.assertEqual(L["kinds"], ["k", "p", "p", "k", "k", "p", "p"])
        prose = V.report_prose(L)
        self.assertEqual(V.report_same(L, prose), self.T)
        self.assertEqual(V.report_bounds(L), {1, 3})

    def test_split_keeps_struct(self):
        L = V.report_layout(self.T)
        prose = V.report_prose(L)
        pt = SK.paragraphs(prose)
        new = SK.join([pt[0][:1], pt[0][1:]] + pt[1:])
        out = V.report_regroup(L, prose, new)
        self.assertIsNotNone(out)
        self.assertEqual(V.struct_lines(out), V.struct_lines(self.T))
        self.assertEqual(V.NS(out), V.NS(self.T))
        self.assertEqual(len(SK.paragraphs(V.report_prose(V.report_layout(out)))), 5)

    def test_merge_only_inside(self):
        L = V.report_layout(self.T)
        prose = V.report_prose(L)
        pt = SK.paragraphs(prose)
        across = SK.join([pt[0], pt[1] + pt[2], pt[3]])  # 2·3 사이에 개조식 줄이 있다
        self.assertIsNone(V.report_regroup(L, prose, across))
        inside = SK.join([pt[0] + pt[1], pt[2], pt[3]])
        out = V.report_regroup(L, prose, inside)
        self.assertEqual(V.struct_lines(out), V.struct_lines(self.T))
        job = {"kind": "merge", "n": 1, "paras": pt, "bounds": sorted(V.report_bounds(L))}
        self.assertIsNone(V.para_apply(job, {"없앨 경계": [2]}))
        self.assertIsNotNone(V.para_apply(job, {"없앨 경계": [3]}))

    def test_split_never_makes_a_struct_line(self):
        # "[그림 3]은 …"으로 시작하는 문장을 문단 첫머리로 떼면 그림 제목 줄로 읽힌다
        t = "생산비는 꾸준히 올랐다. [그림 3]은 그 추이를 보여 준다. 수익성은 낮아졌다. 대책이 필요하다.\n"
        L = V.report_layout(t)
        self.assertEqual(L["kinds"], ["p"])
        prose = V.report_prose(L)
        s = SK.paragraphs(prose)[0]
        self.assertIsNone(V.report_regroup(L, prose, SK.join([s[:1], s[1:]])))
        self.assertIsNotNone(V.report_regroup(L, prose, SK.join([s[:2], s[2:]])))

    def test_pull_para(self):
        e = {"value": 5.0, "band": [4.0, 6.0], "status": "안"}
        p = V.pull_para(e, 3.0, 0.5, 0.1)
        self.assertEqual(p["target"], 4.0)
        self.assertAlmostEqual(p["band"][0], 3.6)
        self.assertAlmostEqual(p["band"][1], 4.4)
        self.assertEqual(e["band"], [4.0, 6.0])  # 받은 값은 바꾸지 않는다
        self.assertEqual(V.pull_para({"status": "모름"}, 3.0), {"status": "모름"})

    def test_named_norm(self):
        """새 문단 목표와 기준값은 --genre 보고서로 지정했을 때만 쓴다. 자동으로 보고서가 된 글과 논문은 지금 방식 그대로다(1-28)."""
        self.assertIsNone(V.named_norm(None))
        self.assertIsNone(V.named_norm("논문"))
        N = V.named_norm("보고서")
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "draft.md").write_text(report_example(7), encoding="utf-8")
            ps = []
            for k in range(3):
                ps.append(d / f"e{k}.md")
                ps[-1].write_text(report_example(k), encoding="utf-8")
            S = {}
            for name, g in (("지정", "보고서"), ("자동", None), ("논문", "논문")):
                run, _ = V.start(d / "draft.md", ps, d / name, g)
                S[name] = json.loads((run / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(S["자동"]["genre"], "보고서")
        pex = [V.prose_of(p) for p in map(report_example, range(3))]
        plain = lambda e: json.loads(json.dumps(e, ensure_ascii=False))  # noqa: E731
        old = V.entries(pex, V.load_norms()["보고서"])
        for name in ("자동", "논문"):
            self.assertEqual(plain(old), S[name]["entries"])
        want = V.entries(pex, N)
        want["S3-02"] = V.pull_para(want["S3-02"], 3.344, 0.5, 0.15)
        self.assertEqual(plain(want), S["지정"]["entries"])
        self.assertAlmostEqual(S["지정"]["entries"]["S3-02"]["target"], (want["S3-02"]["value"] + 3.344) / 2, places=3)

    def test_pick(self):
        norms = V.load_norms()
        exs = [report_example(k) for k in range(3)]
        g, d = V.pick_genre([V.xall(t) for t in exs], norms, exs)
        self.assertEqual(g, "보고서")
        self.assertLess(d["len_cost"]["보고서"], min(d["len_cost"][x] for x in V.PLAIN_GENRES))
        plain = [example(k) for k in range(3)]  # 짧은 문장 신문 글: 개조식처럼 보이는 줄이 있어도 평문체
        self.assertIn(V.pick_genre([V.xall(t) for t in plain], norms, plain)[0], V.PLAIN_GENRES)
        bullets = ["○ 현황 점검\n  - 소득 정체\n  - 비용 상승\n○ 대응 방향\n  - 제도 통합"] * 3  # 줄글이 없으면 개조식 비율로
        self.assertEqual(V.pick_genre([V.xall(t) for t in bullets], norms, bullets)[0], "보고서")


R_SUBJ = ["농가 소득", "생산비 부담", "농촌 인구", "청년 창업농", "지역 유통망", "공공 비축 제도", "수입 의존도", "재해 보험"]


def report_sent(i: int, k: int) -> str:
    s = R_SUBJ[(i + k) % len(R_SUBJ)]
    return (f"{s} 문제는 최근 몇 년 동안 지역별로 서로 다른 양상을 보이며 전개되었기 때문에 정책 대응 역시 지역 여건과 "
            f"품목 특성을 함께 고려하는 방향으로 단계적으로 설계될 필요가 있다.")


def report_example(seed: int) -> str:
    paras = [" ".join(report_sent(seed + p, j) for j in range(2)) for p in range(5)]
    return f"## {seed + 1}. 현황과 과제\n\n" + "\n\n".join(paras[:3]) + "\n○ 주요 과제\n  - 제도 정비\n\n" + "\n\n".join(paras[3:]) + "\n"


REPORT_DRAFT = ("## 1. 현황\n\n" + " ".join(report_sent(0, j) for j in range(6)) + "\n\n"
                + "○ 정책 대응이 필요함\n  - 소득 안정 장치 보완\n  - 유통 구조 개선\n\n"
                + " ".join(report_sent(3, j) for j in range(6)) + "\n\n## 2. 과제\n\n"
                + " ".join(report_sent(5, j) for j in range(5)) + "\n")


class TestReportFlow(unittest.TestCase):
    """v1.3: 보고서 모드를 명령줄 흐름에 붙였다. 개조식·제목 줄은 끝까지 글자 그대로다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        (self.d / "draft.md").write_text(REPORT_DRAFT, encoding="utf-8")
        self.exs = []
        for k in range(3):
            q = self.d / f"ex{k + 1}.md"
            q.write_text(report_example(k), encoding="utf-8")
            self.exs.append(str(q))

    def tearDown(self):
        self.tmp.cleanup()

    def test_report_flow(self):
        out = _run(["start", "--draft", str(self.d / "draft.md"), "--examples", *self.exs, "--dir", str(self.d / "run"), "--genre", "보고서"])
        run = Path(_field(out, "RUN"))
        S = json.loads((run / "state.json").read_text(encoding="utf-8"))
        self.assertEqual((S["genre"], S["genre_auto"]), ("보고서", "보고서"))
        self.assertIsNotNone(S["entries"]["S3-02"].get("target"))
        self.assertIn(V.REPORT_KEEP.strip(), Path(_field(out, "PROMPT")).read_text(encoding="utf-8"))
        out = _run_answer(out, run, REPORT_DRAFT)
        b = (run / "b.md").read_text(encoding="utf-8")
        self.assertIn("\n  - 소득 안정 장치 보완\n", b)  # 들여쓰기·줄 나눔을 지운다(para_norm)면 안 된다
        seen = set()
        for _ in range(8):
            S = json.loads((run / "state.json").read_text(encoding="utf-8"))
            st_ = S["stage"]
            seen.add(st_)
            if st_ in ("review", "done"):
                break
            if st_ == "edit":
                self.assertNotIn("○", Path(_field(out, "PROMPT")).read_text(encoding="utf-8").split("[글]")[-1])  # 줄글만 보낸다
                ans = {"고칠 곳": []}
            elif st_ == "para":
                j = S["para_job"]
                ans = ({"나눌 곳": [k for k in range(1, j["tot"] + 1) if k not in j["firsts"]][:j["n"]]} if j["kind"] == "split"
                       else {"없앨 경계": j["bounds"][:j["n"]]})
            else:
                ans = {"고칠 곳": []}
            out = _run_answer(out, run, json.dumps(ans, ensure_ascii=False))
        self.assertIn("para", seen)
        S = json.loads((run / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(S["stage"], "done")
        self.assertIn(f"SAY {V.SAY_GENRE['보고서']}", out)  # 효과가 작다는 말은 코드가 내보낸다
        self.assertIn(V.SAY_GENRE["보고서"], (run / "report.md").read_text(encoding="utf-8"))
        self.assertTrue(S["log"]["para"]["ok"])
        styled = (run / "styled.md").read_text(encoding="utf-8")
        self.assertEqual(V.struct_lines(styled), V.struct_lines(REPORT_DRAFT))
        self.assertGreater(len(SK.paragraphs(V.prose_of(styled))), len(SK.paragraphs(V.prose_of(b))))
        self.assertEqual(S["log"]["struct"], {"lines": 5, "kept_b_to_styled": True, "draft_to_b_same": True})
        self.assertIn("보고서 모드: 개조식·제목 줄 5줄", (run / "report.md").read_text(encoding="utf-8"))
        self.assertIn("반씩 섞은 목표", (run / "report.md").read_text(encoding="utf-8"))

    def test_genre_asked(self):
        """장르를 빠뜨리면 시작하지 않고 고르게 한다. 폴더도 만들지 않는다."""
        out = _run(["start", "--draft", str(self.d / "draft.md"), "--examples", *self.exs, "--dir", str(self.d / "run")])
        self.assertTrue(out.startswith("GENRE "))
        self.assertNotIn("RUN ", out)
        self.assertFalse((self.d / "run").exists())
        ask = lambda t: bool(V.REPORT_LINE.search(t))  # noqa: E731
        for t in ("○ 거점 수: 31곳", "# 제3장 평가", "제2절 효과", "## 2.1 현황", "본문이다.\n□ 과제"):
            self.assertTrue(ask(t), t)
        for t in ("# 봄날의 산책", "- 우유\n- 달걀", "3.1절 아침에 태극기를 달았다.", "1. 첫째 날", "제2의 고향이다.", "값은 3.5 정도다."):
            self.assertFalse(ask(t), t)
        for g in ("칼럼", "논문"):  # 고르면 그대로 시작한다
            self.assertIn("RUN ", _run(["start", "--draft", str(self.d / "draft.md"), "--examples", *self.exs, "--dir", str(self.d / g), "--genre", g]))

    def test_merge_never_crosses(self):
        L = V.report_layout(REPORT_DRAFT)
        job = V.para_job(V.report_prose(L), {"status": "범위", "band": [8.0, 9.0], "value": 8.5, "n": 3}, [], bounds=set())
        self.assertIsNone(job)  # 모든 경계에 개조식 줄이 끼어 있으면 잇지 않는다


class TestJondae(unittest.TestCase):
    """v1.1: ~습니다체 예시면 존대체 규범을 고르고, 문장 나누기가 글의 문장 끝 꼴을 바꾸지 못한다."""
    HAM = "\n\n".join(f"오늘은 {k}번째 장날이었습니다. 시장 골목에는 사람이 많았습니다. 저는 국밥을 먹었고 오래 앉아 있었습니다. "
                        f"주인은 웃으며 인사했습니다. 다음 장날에도 오겠다고 말했습니다." for k in range(4))

    def test_pick(self):
        norms = V.load_norms()
        exs = [self.HAM] * 3
        g, d = V.pick_genre([V.xall(t) for t in exs], norms, exs)
        self.assertEqual(g, "존대체")
        self.assertGreaterEqual(d["jondae_share"], V.JONDAE_MIN)
        plain = [example(k) for k in range(3)]
        self.assertIn(V.pick_genre([V.xall(t) for t in plain], norms, plain)[0], V.PLAIN_GENRES)

    def test_register_guard(self):
        b = self.HAM
        ph = "저는 국밥을 먹었고 오래 앉아 있었습니다."
        bad = [{"구절": ph, "바꿀 말": "저는 국밥을 먹었다. 오래 앉아 있었습니다.", "할 일": "문장"}]
        good = [{"구절": ph, "바꿀 말": "저는 국밥을 먹었습니다. 오래 앉아 있었습니다.", "할 일": "문장"}]
        b1 = b.split("\n\n")[0] + "\n"
        _, used, drop = V.apply_edits(b1, bad, {"문장": (1, "split")})
        self.assertEqual((len(used), drop["변환"]), (0, 1))
        _, used, drop = V.apply_edits(b1, good, {"문장": (1, "split")})
        self.assertEqual(len(used), 1)


class TestNorm(unittest.TestCase):
    def test_aggregate_only(self):
        d = json.loads(V.NORM_FILE.read_text(encoding="utf-8"))
        self.assertEqual(set(d["genres"]), set(V.GENRES))
        strings = []

        def walk(o):
            if isinstance(o, dict):
                for k, v in o.items():
                    strings.append(k)
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
            elif isinstance(o, str):
                strings.append(o)
        walk(d)
        self.assertLess(max(map(len, strings)), 60)  # 원문 조각이 들어 있지 않다
        for g in V.GENRES:
            self.assertEqual(d["genres"][g]["n_texts"], 80)
            for k in V.PICK_KEYS:
                self.assertGreater(d["genres"][g]["C"][k]["sd"], 0)


class TestFlow(Base):
    def test_full_flow(self):
        run, out = self.start()
        self.assertIn("STEP 1", out)
        self.assertTrue(Path(_field(out, "PROMPT")).read_text(encoding="utf-8").startswith("아래 [예시 글]"))
        out = self.answer(out, "```\n" + DRAFT + "```\n")  # 코드 블록 표시는 벗긴다
        self.assertIn("STEP 2", out)
        S = json.loads((run / "state.json").read_text(encoding="utf-8"))
        self.assertEqual({t[0] for t in S["tasks"]}, {"준말", "따옴표"})  # 문장이 길어도 나누기 할 일은 만들지 않는다(v1.8)
        edits = {"고칠 곳": [
            {"구절": "동네 시장에서 만난 사람들은 저마다 정을 이야기했고 나는", "바꿀 말": "동네 시장에서 만난 사람들은 저마다 정을 이야기했다. 나는", "할 일": "문장"},
            {"구절": "골목 식당에서 만난 사람들은 저마다 기억을", "바꿀 말": "골목 식당에서 만난 사람들은 저마다 ‘기억’을", "할 일": "따옴표"},
            {"구절": "주말 공원", "바꿀 말": "일요일 공원", "할 일": "어휘"}]}
        out = self.answer(out, json.dumps(edits, ensure_ascii=False))
        self.assertIn("STEP 3", out)
        S = json.loads((run / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(S["log"]["edit"]["dropped"], {"할 일 밖": 2})  # AI가 스스로 나눈 문장도 버린다
        w1 = (run / "w1.md").read_text(encoding="utf-8")
        self.assertNotIn("이야기했다. 나는", w1)
        self.assertIn("‘기억’", w1)
        job = S["para_job"]
        self.assertEqual(job["kind"], "split")
        out = self.answer(out, json.dumps({"나눌 곳": [1] * job["n"]}))  # 첫 문장·중복은 받지 않는다
        self.assertIn("NOTE", out)
        self.assertIn(".try2.", _field(out, "OUTPUT"))
        free = [k for k in range(1, job["tot"] + 1) if k not in job["firsts"]]
        out = self.answer(out, json.dumps({"나눌 곳": free[:job["n"]]}))
        self.assertIn("STEP 4", out)
        styled = (run / "styled.md").read_text(encoding="utf-8")
        self.assertEqual(V.NS(styled), V.NS(w1))  # 문단 단계는 글자를 바꾸지 않는다
        self.assertGreater(len(SK.paragraphs(styled)), len(SK.paragraphs(w1)))
        find = {"고칠 곳": [
            {"구절": "강가 산책로", "바꿀 말": "강변 산책로", "유형": "고유명사"},
            {"구절": "저마다 인심을", "바꿀 말": "모두 인심을", "유형": "범위"},
            {"구절": "시청 광장에서", "바꿀 말": "시청 앞 광장에서", "유형": "고유명사"},
            {"구절": "만난 사람들은", "바꿀 말": "본 사람들은", "유형": "사실"},
            {"구절": "없는 구절", "바꿀 말": "아무 말", "유형": "사실"}]}
        out = self.answer(out, json.dumps(find, ensure_ascii=False))
        self.assertIn("REVIEW", out)
        R = json.loads((run / "review.json").read_text(encoding="utf-8"))
        ok = {it["no"]: it for it in R["items"] if it["ok"]}
        self.assertEqual(sorted(ok), [1, 2, 3])
        self.assertEqual(ok[2]["겹침"], [])
        review = (run / "review.md").read_text(encoding="utf-8")
        self.assertIn("직접 확인할 지적", review)
        self.assertIn("- [3] (고유명사) “시청 광장에서”", review)  # 번호는 [n]으로 적어 마크다운이 다시 매기지 않는다
        self.assertIn("- [확인-1]", review)
        self.assertNotRegex(review, r"(?m)^\d+\. ")
        # 고를 수 없는 번호
        self.assertIn("ERROR", _run(["approve", str(run), "--pick", "4"]))
        out = _run(["approve", str(run), "--pick", "1"])
        self.assertIn("APPLIED 1", out)
        final = (run / "final.md").read_text(encoding="utf-8")
        self.assertIn("강변 산책로", final)
        self.assertEqual(final.replace("강변 산책로", "강가 산책로"), styled)
        # 다시 승인하면 문체만 고친 글에서 다시 시작한다
        out = _run(["approve", str(run), "--none"])
        self.assertEqual((run / "final.md").read_text(encoding="utf-8"), styled)
        rep = json.loads((run / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(rep["stage"], "done")
        md = (run / "report.md").read_text(encoding="utf-8")
        self.assertIn("내용 확인", md)
        self.assertIn("문장이 그 사람보다 깁니다", md)


class TestReviewLogic(unittest.TestCase):
    def found(self, *rows):
        return [{"구절": a, "바꿀 말": b, "유형": c} for a, b, c in rows]

    def test_overlap_and_positions(self):
        t = "지난 2일 동네 시장에 갔다. 지난 3일에는 서점에 갔다.\n"
        items = V.review_items(t, self.found(("지난 2일 동네 시장", "지난 2일 동네 장터", "고유명사"), ("갔다", "왔다", "사실"),
                                             ("2일 동네", "4일 동네", "수치"), ("서점", "헌책방", "사실"), ("서점", "헌책방", "사실")))
        self.assertEqual([it["label"] for it in items], ["1", "확인-1", "2", "3"])  # 고칠 수 있는 곳만 이어 번호를 매긴다
        self.assertEqual(items[0]["겹침"], [2])
        final, done, fail = V.apply_review(t, items, [1, 2, 3])
        self.assertEqual(done, [1, 3])
        self.assertEqual(fail, [{"no": 2, "why": "앞 번호와 같은 자리"}])
        self.assertEqual(final, "지난 2일 동네 장터에 갔다. 지난 3일에는 헌책방에 갔다.\n")
        final, done, fail = V.apply_review(t, items, [2])
        self.assertEqual(final, "지난 4일 동네 시장에 갔다. 지난 3일에는 서점에 갔다.\n")

    def test_unique_and_breaks(self):
        self.assertEqual(V._unique("하하하", "하하"), -1)  # 겹치는 두 자리
        self.assertEqual(V._unique("하하호", "하하"), 0)
        items = V.review_items("가나다라마바사.\n", self.found(("가나", "가\r나", ""), ("다라", "다\u2028라", ""), ("마바", "마 바", "")))
        self.assertEqual([it["ok"] for it in items], [False, False, True])

    def test_seam(self):
        """고칠 말을 넣은 자리에서 문장이 끊기지 않는다(12-30, 공개판 확인에서 "하지만."이 나옴)."""
        t = "새것을 사는 일은 빠르고 편하다. 고쳐 쓰는 일은 느리다.\n\n값은 3.5배다.\n"
        def fix(*row):
            it = V.review_items(t, self.found(row + ("관계",)))[0]
            return V.apply_review(t, [it], [1])[0].split("\n")[0] if it["ok"] else it["why"]
        want = "새것을 사는 일은 빠르고 편하다. 하지만 고쳐 쓰는 일은 느리다."
        self.assertEqual(fix("빠르고 편하다", "빠르고 편하다. 하지만"), want)
        self.assertEqual(fix("빠르고 편하다.", "빠르고 편하다. 하지만"), want)
        self.assertEqual(fix("빠르고 편하다", "빠르고 편하지만"), "새것을 사는 일은 빠르고 편하지만 고쳐 쓰는 일은 느리다.")
        self.assertEqual(fix("빠르고 편하다", "빠르고 쉽다."), "새것을 사는 일은 빠르고 쉽다. 고쳐 쓰는 일은 느리다.")
        self.assertEqual(fix("빠르고 편하다.", "빠르고 쉽다"), "새것을 사는 일은 빠르고 쉽다. 고쳐 쓰는 일은 느리다.")
        self.assertEqual(fix("편하다", "편할까?"), "새것을 사는 일은 빠르고 편할까? 고쳐 쓰는 일은 느리다.")
        self.assertEqual(fix("빠르고", "값싸고"), "새것을 사는 일은 값싸고 편하다. 고쳐 쓰는 일은 느리다.")
        for bad in (("빠르고 편하다", "빠르고 편하려면"), ("느리다", "느리다. 하지만"), ("느리다", "느리지만"), ("새것", "새것이다.")):
            self.assertEqual(fix(*bad), V.SEAM_WHY, bad)
        self.assertEqual(V.seam(t, t.index("3"), t.index("3") + 1, "4"), (t.index("3") + 1, "4", ""))  # 소수점은 문장 끝이 아니다
        self.assertEqual(fix("빠르고 편하다.", "빠르고 편하려면"), V.SEAM_WHY)  # 마침표가 구절 안에 있어도 기준은 같다
        self.assertEqual(fix("3.", "4"), V.SEAM_WHY)

    def test_seam_marks(self):
        def fix(t, a, b):
            it = V.review_items(t, self.found((a, b, "관계")))
            return None if not it else V.apply_review(t, it, [1])[0] if it[0]["ok"] else it[0]["why"]
        self.assertEqual(fix("정말 가야 한다?\n", "가야 한다", "가야 할까"), "정말 가야 할까?\n")
        self.assertEqual(fix("그는 「이제 끝났다.」라고 말했다.\n", "끝났다", "끝났을까?"), "그는 「이제 끝났을까?」라고 말했다.\n")
        self.assertEqual(fix("미국 법인을 U.S. 지사로 등록했다.\n", "U.S", "미국"), V.SEAM_WHY)
        self.assertEqual(fix("사용법은 쉽다.  익숙해지려면 시간이 든다.\n", "쉽다", "쉽지만"), "사용법은 쉽지만  익숙해지려면 시간이 든다.\n")
        self.assertEqual(fix("사용법은 쉽다. 🙂\n", "쉽다", "쉽지만"), V.SEAM_WHY)
        for a in ("값도 싸다", "값도 싸다."):  # 문장을 통째로 지우는 것은 막지 않는다
            self.assertEqual(fix("편하다. 값도 싸다. 좋다.\n", a, ""), "편하다. 좋다.\n")
        self.assertEqual(fix("편하다. 좋다.\n", "편하다", ""), "좋다.\n")
        self.assertEqual(fix("편하고 값도 싸다. 좋다.\n", "값도 싸다", ""), V.SEAM_WHY)
        for a in ("(easy)", "(easy)."):  # 문장 끝의 괄호만 지운다
            self.assertEqual(fix("편하다(easy). 좋다.\n", a, ""), "편하다. 좋다.\n")
        for a in ("비가 왔다", "비가 왔다."):  # 쉼표로 끝나면 뒤 문장과 잇자는 말이다
            self.assertEqual(fix("비가 왔다. 길이 젖었다.\n", a, "비가 왔으니,"), "비가 왔으니, 길이 젖었다.\n")
        self.assertEqual(fix("아주 편하다.\n", "아주 ", ""), "편하다.\n")
        self.assertIsNone(fix("이 방법은 편하다.\n", "편하다", "편하다."))  # 바뀌는 것이 없으면 번호를 주지 않는다

    def test_seam_together(self):
        """따로는 멀쩡하지만 함께 고르면 "하지만 하지만"이 되는 두 번호는 앞 번호만 고친다."""
        t = "빠르고 편하다. 고쳐 쓰는 일은 느리다.\n"
        items = V.review_items(t, self.found(("빠르고 편하다", "빠르고 편하다. 하지만", ""), ("고쳐 쓰는", "하지만 수리하는", "")))
        self.assertEqual([it["겹침"] for it in items], [[2], [1]])
        self.assertEqual(V.apply_review(t, items, [1, 2])[:2], ("빠르고 편하다. 하지만 고쳐 쓰는 일은 느리다.\n", [1]))
        self.assertEqual(V.apply_review(t, items, [2])[0], "빠르고 편하다. 하지만 수리하는 일은 느리다.\n")

    def test_never_writes_draft(self):
        """초안 파일을 덮어쓰지 말라는 말이 승인 앞뒤와 목록에 나온다(12-30, Codex가 승인 뒤 초안을 덮어씀)."""
        self.assertIn("초안과 예시 글 파일에는 아무것도 쓰지 않는다", V.RULE)
        self.assertIn("초안 파일은 바꾸지 않습니다", V.review_md(V.review_items("가나다라.\n", self.found(("가나", "가 나", ""))), False))

    def test_find_output_strict(self):
        self.assertIsNotNone(V._find_output('{"고칠 곳": []}')[0])
        self.assertEqual(V._find_output('```json\n{"고칠 곳": []}\n```')[0], [])
        for bad in ('{"고칠 곳": [{}]}', '{"고칠 곳": [{"구절": "시장"}]}', '{"고칠 곳": []} {"고칠 곳": [{"구절": "a", "바꿀 말": "b"}]}',
                    '{"고칠 곳": [{"구절": "a", "바꿀 말": "\\ud800"}]}', '{"고칠": []}', '["고칠 곳"]', '{"고칠 곳": ["문자열"]}'):
            self.assertIsNone(V._find_output(bad)[0], bad)

    def test_markdown_safe(self):
        items = V.review_items("가나다라.\n", self.found(("가나", "가 나", "유형\n# 제목")))
        md = V.review_md(items, False)
        self.assertNotIn("\n# 제목", md)
        items = V.review_items("가나다라.\n", [{"구절": "가나", "바꿀 말": "가 나", "유형": "", "초안 구절": "가\n# 제목", "중대": True}], "가\n# 제목")
        self.assertNotIn("\n# 제목", V.review_md(items, False))

    def test_find_output_new_fields(self):
        o, _ = V._find_output('{"고칠 곳": [{"구절": "a", "바꿀 말": "b", "유형": "x", "초안 구절": "c", "중대": true},'
                              ' {"구절": "d", "바꿀 말": "e", "초안 구절": "", "중대": false},'
                              ' {"구절": "f", "바꿀 말": "g", "초안 구절": 3, "중대": "true"}, {"구절": "h", "바꿀 말": "i"}]}')
        self.assertEqual([(x["초안 구절"], x["중대"]) for x in o], [("c", True), ("", False), (None, False), (None, False)])

    def test_fix_check(self):
        self.assertEqual(V.fix_check("시장은 문을 열었다", "시장은 문을 열지 않았다", "시장은 문을 열지 않았다"), "")  # 작은 고침
        self.assertEqual(V.fix_check("크게 늘린다고 못박았다", "30% 늘릴 수 있다고 밝혔다", "30% 늘릴 수 있다고 밝혔다"), "초안 복사")
        self.assertEqual(V.fix_check("크게 늘린다고 못박았다", "30% 늘린다고 못박았다", "30% 늘릴 수 있다고 밝혔다"), "")
        self.assertEqual(V.fix_check("2만 명이 모였다", "3만 명이 모였다", "2만 명가량이 모였다"), "수치")
        self.assertEqual(V.fix_check("문을 열었다", "문을 안 열었다", "문을 열었다"), "부정")
        self.assertEqual(V.fix_check("크게 늘었습니다", "조금 늘었다", "조금 늘었다고 한다"), "문장 끝 꼴")
        self.assertEqual(V.fix_check("아주 멋진 시장", "시장", ""), "")
        self.assertEqual(V.fix_check("시장", "아주 멋진 시장", ""), "추가인데 줄지 않음")

    def test_major_first_and_style_labels(self):
        dr = "정부는 지원금을 30% 늘릴 수 있다고 밝혔다. 시장은 문을 열지 않았다.\n"
        st = "정부는 지원금을 크게 늘린다고 못박았다. 시장은 문을 열었다.\n"
        found = [{"구절": "크게 늘린다고 못박았다", "바꿀 말": "30% 늘릴 수 있다고 밝혔다", "유형": "양태", "초안 구절": "30% 늘릴 수 있다고 밝혔다", "중대": False},
                 {"구절": "시장은 문을 열었다", "바꿀 말": "시장은 문을 열지 않았다", "유형": "부정", "초안 구절": "시장은 문을 열지 않았다", "중대": True},
                 {"구절": "정부는", "바꿀 말": "정부가", "유형": "기타", "초안 구절": None, "중대": False},
                 {"구절": "지원금을", "바꿀 말": "지원금도", "유형": "기타", "초안 구절": "보조금을", "중대": False}]
        items = V.review_items(st, found, dr)
        self.assertEqual([(it["구절"], it["label"]) for it in items][:2], [("시장은 문을 열었다", "1"), ("크게 늘린다고 못박았다", "2")])
        self.assertEqual([it["문체"] for it in items], ["통과", "초안 복사", "판단 안 함", "통과"])
        self.assertEqual([it["초안 확인"] for it in items], [True, True, False, False])
        md = V.review_md(items, False)
        self.assertIn("(중대·부정)", md)
        self.assertIn("초안: “30% 늘릴 수 있다고 밝혔다”", md)
        self.assertIn("초안 말로 돌아감", md)
        self.assertIn("(초안에서 글자 그대로 찾지 못함)", md)
        final, done, _ = V.apply_review(st, items, [1])
        self.assertEqual(final, "정부는 지원금을 크게 늘린다고 못박았다. 시장은 문을 열지 않았다.\n")


class TestEditRules(unittest.TestCase):
    B = "그는 “내일부터 폐점”이라고 말했다. 동네 시장에서 10만원짜리 물건을 샀고 그 일은 오래 남았다. 그것은 이야기였다.\n"

    def run_edits(self, tasks, items):
        return V.apply_edits(self.B, items, tasks)

    def test_quote_and_number_protected(self):
        t, used, drop = self.run_edits({"따옴표": (5, "add")}, [
            {"구절": "폐점", "바꿀 말": "영업", "할 일": "따옴표"},
            {"구절": "만원짜리", "바꿀 말": "억원짜리", "할 일": "따옴표"},
            {"구절": "동네 시장", "바꿀 말": "‘동네 시장’", "할 일": "따옴표"}])
        self.assertEqual([u["구절"] for u in used], ["동네 시장"])
        self.assertEqual(drop, {"인용 안": 1, "변환": 1})

    def test_short_forms_and_count(self):
        t, used, drop = self.run_edits({"준말": (1, "short")}, [
            {"구절": "그것은 이야기였다", "바꿀 말": "그건 얘기였다", "할 일": "준말"},
            {"구절": "그 일은", "바꿀 말": "그 일엔", "할 일": "준말"},
            {"구절": "오래 남았다", "바꿀 말": "오래 남았다", "할 일": "준말"}])
        self.assertEqual(len(used), 1)
        self.assertEqual(drop, {"변환": 2})
        t, used, drop = self.run_edits({"준말": (1, "short")}, [
            {"구절": "그것은", "바꿀 말": "그건", "할 일": "준말"}, {"구절": "이야기였다", "바꿀 말": "얘기였다", "할 일": "준말"}])
        self.assertEqual(drop, {"개수": 1})

    def test_sentence_split_rules(self):
        ok = {"구절": "물건을 샀고 그 일은", "바꿀 말": "물건을 샀다. 그 일은", "할 일": "문장"}
        far = {"구절": "10만원짜리 물건을 샀고", "바꿀 말": "10만원짜리 물건을 샀다. 그리고 많이 비쌌고", "할 일": "문장"}
        t, used, drop = self.run_edits({"문장": (2, "split")}, [ok, far])
        self.assertEqual([u["구절"] for u in used], [ok["구절"]])
        self.assertEqual(sum(drop.values()), 1)

    def test_overlap_and_chain(self):
        t, used, drop = self.run_edits({"따옴표": (5, "add"), "준말": (5, "short")}, [
            {"구절": "동네 시장", "바꿀 말": "‘동네 시장’", "할 일": "따옴표"},
            {"구절": "동네 시장에서", "바꿀 말": "‘동네 시장’에서", "할 일": "따옴표"},
            {"구절": "‘동네 시장’", "바꿀 말": "동네 시장", "할 일": "따옴표"}])
        self.assertEqual(len(used), 1)
        self.assertEqual(drop, {"겹침": 1, "자리": 1})  # 앞 편집이 만든 말은 원래 글에 없다

    def test_bad_types(self):
        t, used, drop = self.run_edits({"문장": (2, "split")}, [{"구절": "a", "바꿀 말": "b", "할 일": ["문장"]}])
        self.assertEqual(drop, {"할 일 밖": 1})
        self.assertIsNone(V._ints([1e999]))
        self.assertIsNone(V._ints([2.9]))
        self.assertIsNone(V._ints([True]))
        self.assertEqual(V._ints(["2", 3]), [2, 3])


class TestNoDoubleJoin(unittest.TestCase):
    """문장을 이으면서 같은 이음말이 겹치면 이음말을 바꾸고, 못 바꾸면 그 잇기를 버린다(v1.12.0)."""

    B = "역은 작다. 길은 좁다. 차는 많다. 비가 오는데, 우산이 없다. 바람이 분다.\n"

    def test_second_join_sees_the_first(self):
        items = [{"구절": "작다. 길은", "바꿀 말": "작으며, 길은", "할 일": "문장"}, {"구절": "좁다. 차는", "바꿀 말": "좁으며, 차는", "할 일": "문장"},
                 {"구절": "없다. 바람이", "바꿀 말": "없는데, 바람이", "할 일": "문장"}]
        t, info = V.stage1_result(self.B, [("문장", 3, "join", "-", 9.0)], items)
        self.assertEqual(t, "역은 작으며, 길은 좁고, 차는 많다. 비가 오는데, 우산이 없다. 바람이 분다.\n")
        self.assertEqual((info["applied"], info["dropped"]), ({"문장": 2}, {"이음말 겹침": 1}))
        self.assertEqual([e.get("이음말 바꿈") for e in info["edits"]], [None, True])

    def test_dropped_join_leaves_room(self):
        """버린 잇기는 개수에 넣지 않는다. 뒤의 멀쩡한 잇기가 그 자리를 채운다."""
        items = [{"구절": "없다. 바람이", "바꿀 말": "없는데, 바람이", "할 일": "문장"}, {"구절": "작다. 길은", "바꿀 말": "작고, 길은", "할 일": "문장"}]
        _, used, drop = V.apply_edits(self.B, items, {"문장": (1, "join")})
        self.assertEqual(([u["구절"] for u in used], dict(drop)), (["작다. 길은"], {"이음말 겹침": 1}))


class TestFailures(Base):
    def test_edit_and_find_give_up(self):
        run, out = self.start()
        out = self.answer(out, DRAFT)
        for _ in range(V.MAX_TRY):
            self.assertIn("STEP 2", out)
            out = self.answer(out, "JSON이 아닌 답")
        self.assertIn("STEP 3", out)  # 3번 못 받으면 건너뛴다
        S = json.loads((run / "state.json").read_text(encoding="utf-8"))
        self.assertTrue(S["log"]["edit"]["failed"])
        self.assertEqual((run / "w1.md").read_text(encoding="utf-8"), (run / "b.md").read_text(encoding="utf-8"))
        for _ in range(V.MAX_TRY):
            out = self.answer(out, '{"나눌 곳": "몰라"}')
        self.assertIn("STEP 4", out)
        for _ in range(V.MAX_TRY):
            out = self.answer(out, '{"목록": []}')
        self.assertIn("DONE", out)
        self.assertIn("내용 확인 실패", (run / "report.md").read_text(encoding="utf-8"))
        self.assertIn("내용 확인 실패", (run / "review.md").read_text(encoding="utf-8"))
        self.assertEqual((run / "final.md").read_text(encoding="utf-8"), (run / "b.md").read_text(encoding="utf-8"))

    def test_added_claim_shown(self):
        """없던 "조사되었다"가 붙은 곳은 내용 확인이 짚지 않아도 목록과 CLAIMS 줄로 보여 준다."""
        d = DRAFT.rstrip("\n") + " 강가 산책로에는 어르신이 많다.\n"
        b = DRAFT.rstrip("\n") + " 강가 산책로에는 어르신이 많은 것으로 조사되었다.\n"
        (self.d / "draft.md").write_text(d, encoding="utf-8")
        run, out = self.start()
        out = self.answer(out, b)
        for _ in range(8):
            if "STEP 4" in out:
                break
            out = self.answer(out, "{}")
        out = self.answer(out, '{"고칠 곳": []}')
        self.assertIn("CLAIMS ", out)
        self.assertNotIn("CONDS ", out)
        md = (run / "review.md").read_text(encoding="utf-8")
        self.assertIn("[출처-1] 고친 글: “", md)
        self.assertIn("짚지 않았습니다. 아래는 코드가 따로 찾은 자리", md)
        self.assertNotIn("아래는", V.review_md([], False))
        self.assertIn("초안: “강가 산책로에는 어르신이 많다.”", md)
        self.assertIn("조사·통계 말이 붙은 듯한 곳: 1곳", (run / "report.md").read_text(encoding="utf-8"))
        self.assertEqual((len(V.claim_items(d, b, [])), V.claim_items(d, b, [{"구절": "많은 것으로 조사되었다", "유형": "근거"}])), (1, []))

    def test_no_edit_reason(self):
        """AI가 고칠 자리를 하나도 내지 않으면 보고서에 까닭을 적는다(1.12.1에서 Claude Code가 까닭을 지어냄)."""
        run, out = self.start()
        out = self.answer(out, DRAFT)
        self.assertIn("STEP 2", out)
        out = self.answer(out, '{"고칠 곳": []}')
        for _ in range(4):
            if "STEP 4" not in out:
                out = self.answer(out, "{}")
        self.answer(out, '{"고칠 곳": []}')
        self.assertIn("적용 없음. AI가 고칠 자리를 내지 않아 그대로 두었습니다.", (run / "report.md").read_text(encoding="utf-8"))

    def test_lost_condition_shown(self):
        """AI가 고쳐 쓰면서 조건을 단정으로 바꾼 곳은, 내용 확인이 짚지 않아도 목록과 CONDS 줄로 보여 준다."""
        d = DRAFT.rstrip("\n") + " 비가 사흘 넘게 오면 마을 사람들은 강가 산책로를 닫는다.\n"
        b = DRAFT.rstrip("\n") + " 비가 사흘 넘게 온다. 마을 사람들은 강가 산책로를 닫는다.\n"
        (self.d / "draft.md").write_text(d, encoding="utf-8")
        run, out = self.start()
        out = self.answer(out, b)
        for _ in range(8):  # 편집·문단은 받지 못할 답을 내어 건너뛴다
            if "STEP 4" in out:
                break
            out = self.answer(out, "{}")
        out = self.answer(out, '{"고칠 곳": []}')
        self.assertIn("DONE ", out)
        self.assertIn("CONDS ", out)
        md = (run / "review.md").read_text(encoding="utf-8")
        self.assertIn("[조건-1] 고친 글: “비가 사흘 넘게 온다.”", md)
        self.assertIn("비가 사흘 넘게 오면 마을 사람들은", md)
        self.assertIn("조건이 사라진 듯한 곳: 1곳", (run / "report.md").read_text(encoding="utf-8"))
        self.assertNotIn("CLAIMS ", out)
        # 내용 확인이 같은 자리를 이미 조건 문제로 짚었으면 두 번 보여 주지 않는다
        hit = [{"구절": "비가 사흘 넘게 온다", "유형": "조건"}]
        self.assertEqual((len(V.cond_items(d, b, [])), V.cond_items(d, b, hit)), (1, []))

    def test_no_findings_done(self):
        run, out = self.start()
        out = self.answer(out, DRAFT)
        out = self.answer(out, '{"고칠 곳": []}')
        S = json.loads((run / "state.json").read_text(encoding="utf-8"))
        while "STEP 3" in out:
            job = S["para_job"]
            free = [k for k in range(1, job["tot"] + 1) if k not in job["firsts"]]
            out = self.answer(out, json.dumps({"나눌 곳": free[:job["n"]]}))
        out = self.answer(out, '{"고칠 곳": []}')
        self.assertIn("DONE", out)
        self.assertEqual((run / "final.md").read_text(encoding="utf-8"), (run / "styled.md").read_text(encoding="utf-8"))

    def test_rewrite_fails_stop(self):
        run, out = self.start()
        for _ in range(V.MAX_TRY):
            out = self.answer(out, "짧다")
        self.assertIn("ERROR", out)

    def test_retry_prompt_is_base_plus_note(self):
        run, out = self.start()
        base = Path(_field(out, "PROMPT")).read_text(encoding="utf-8")
        out = self.answer(out, "짧다")
        again = Path(_field(out, "PROMPT")).read_text(encoding="utf-8")
        self.assertTrue(again.startswith(base))
        self.assertIn("[다시]", again)
        out = self.answer(out, "짧다")
        third = Path(_field(out, "PROMPT")).read_text(encoding="utf-8")
        self.assertEqual(third.count("[다시]"), 1)

    def test_input_tamper(self):
        run, out = self.start()
        (run / "input" / "draft.md").write_text(DRAFT + "덧붙임\n", encoding="utf-8")
        self.assertIn("ERROR", _run(["next", str(run)]))

    def test_input_checks(self):
        out = _run(["start", "--draft", str(self.d / "draft.md"), "--examples", *self.exs[:2], "--dir", str(self.d / "r2")])
        self.assertIn("ERROR 예시 글은 3~5편", out)
        out = _run(["start", "--draft", str(self.d / "draft.md"), "--examples", self.exs[0], self.exs[0], self.exs[1], "--dir", str(self.d / "r3")])
        self.assertIn("ERROR 같은 글", out)
        run, out = self.start("--genre", "생활글")
        self.assertEqual(json.loads((run / "state.json").read_text(encoding="utf-8"))["genre"], "생활글")
        self.assertIn("ERROR 실행 폴더가 이미", _run(["start", "--draft", str(self.d / "draft.md"), "--examples", *self.exs, "--dir", str(run)]))


class TestBandGap(unittest.TestCase):
    def test_overshoot_into_band_is_kept(self):
        """한 곳만 고쳐도 범위 끝을 지나 안으로 들어가면, 범위 거리로 볼 때는 받고 1-9 방식(목표값 거리)으로는 되돌린다."""
        b = "".join(f"문장 {i}번은 짧다. " for i in range(1, 31)) + "\n"
        e = {"P4-05": {"band": [0.005, 0.2]}}
        tasks = [("따옴표", 1, "add", "", 0.005)]
        items = [{"구절": "문장 3번은", "바꿀 말": "‘문장’ 3번은", "할 일": "따옴표"}]
        old = V.stage1_result(b, tasks, items)
        new = V.stage1_result(b, tasks, items, e)
        self.assertEqual(old[1]["reverted"], ["따옴표"])
        self.assertEqual(new[1]["applied"], {"따옴표": 1})
        self.assertIn("‘문장’", new[0])

    def test_jump_past_band_is_reverted(self):
        b = "".join(f"문장 {i}번은 짧다. " for i in range(1, 6)) + "\n"
        e = {"P4-05": {"band": [0.01, 0.05]}}
        tasks = [("따옴표", 1, "add", "", 0.01)]
        items = [{"구절": "문장 3번은", "바꿀 말": "‘문장’ 3번은", "할 일": "따옴표"}]
        self.assertEqual(V.stage1_result(b, tasks, items, e)[1]["reverted"], ["따옴표"])  # 0 → 0.2, 범위를 넘어 더 멀어짐


class TestIntegrity(Base):
    def to_review(self):
        run, out = self.start("--genre", "생활글")
        out = self.answer(out, DRAFT.replace(". ", ".\n"))  # 줄바꿈 하나로 나눈 문단도 받는다
        self.assertIn("\n\n", (run / "b.md").read_text(encoding="utf-8"))
        while "STEP 2" in out or "STEP 3" in out:
            if "STEP 2" in out:
                out = self.answer(out, '{"고칠 곳": []}')
            else:
                job = json.loads((run / "state.json").read_text(encoding="utf-8"))["para_job"]
                if job["kind"] == "split":
                    free = [k for k in range(1, job["tot"] + 1) if k not in job["firsts"]]
                    out = self.answer(out, json.dumps({"나눌 곳": free[:job["n"]]}))
                else:
                    out = self.answer(out, json.dumps({"없앨 경계": list(range(1, job["n"] + 1))}))
        self.assertIn("STEP 4", out)
        out = self.answer(out, '{"고칠 곳": [{}]}')  # 깨진 항목은 '고칠 곳 없음'으로 받지 않는다
        self.assertIn("NOTE", out)
        self.assertIn("STEP 4", out)
        out = self.answer(out, json.dumps({"고칠 곳": [{"구절": "강가 산책로", "바꿀 말": "강변 산책로", "유형": "고유명사"},
                                                     {"구절": "시청 광장", "바꿀 말": "시청 앞 광장", "유형": "고유명사"}]}, ensure_ascii=False))
        self.assertIn("REVIEW", out)
        return run

    def test_tamper_blocks_approve(self):
        for name in ("styled.md", "review.json", "review.md"):
            with self.subTest(name=name):
                self.tearDown()
                self.setUp()
                run = self.to_review()
                p = run / name
                p.write_text(p.read_text(encoding="utf-8").replace("강변", "다른"), encoding="utf-8") if name != "styled.md" else \
                    p.write_text(p.read_text(encoding="utf-8") + "검토하지 않은 문장.\n", encoding="utf-8")
                out = _run(["approve", str(run), "--pick", "1"])
                self.assertIn("ERROR 코드가 만든 파일이 바뀌었습니다", out)
                self.assertFalse((run / "final.md").exists())

    def test_interrupted_approve_recovers(self):
        run = self.to_review()
        _run(["approve", str(run), "--pick", "1"])
        good = (run / "final.md").read_text(encoding="utf-8")
        (run / "final.md").write_text("끊긴 최종본\n", encoding="utf-8")  # 최종본을 쓰다 끊긴 경우
        (run / "report.md").unlink()
        out = _run(["next", str(run)])
        self.assertIn("DONE", out)
        self.assertEqual((run / "final.md").read_text(encoding="utf-8"), good)
        self.assertTrue((run / "report.md").exists())
        self.assertNotIn("REVIEW", out)

    def test_lock(self):
        import fcntl
        run = self.to_review()
        with open(run / ".lock", "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.assertIn("ERROR 다른 명령이", _run(["approve", str(run), "--all"]))
            self.assertIn("ERROR 다른 명령이", _run(["next", str(run)]))
        self.assertIn("APPLIED 1,2", _run(["approve", str(run), "--all"]))

    def test_args(self):
        run = self.to_review()
        self.assertIn("ERROR --pick", _run(["approve", str(run), "--pick", "1_2"]))
        with self.assertRaises(SystemExit):
            _run(["approve", str(run), "--a"])  # 줄임 옵션은 받지 않는다
        self.assertTrue((run / ".gitignore").exists())

    def test_manual_only_is_done_not_review(self):
        run, out = self.start("--genre", "생활글")
        out = self.answer(out, DRAFT)
        while "STEP 4" not in out:
            S = json.loads((run / "state.json").read_text(encoding="utf-8"))
            if S["stage"] == "edit":
                out = self.answer(out, '{"고칠 곳": []}')
            else:
                job = S["para_job"]
                free = [k for k in range(1, job["tot"] + 1) if k not in job["firsts"]]
                out = self.answer(out, json.dumps({"나눌 곳": free[:job["n"]]}))
        out = self.answer(out, json.dumps({"고칠 곳": [{"구절": "만난 사람들은", "바꿀 말": "만난 이들은", "유형": "사실"}]}, ensure_ascii=False))
        self.assertIn("DONE", out)
        self.assertIn("MANUAL", out)
        self.assertNotIn("REVIEW", out)

    def test_format_errors_retry(self):
        run, out = self.start("--genre", "생활글")
        out = self.answer(out, DRAFT)
        self.assertIn("STEP 2", out)
        out = self.answer(out, '{"고칠 곳": [{"구절": "a", "바꿀 말": "\\ud800", "할 일": "문장"}]}')
        self.assertIn("NOTE", out)
        out = self.answer(out, '{"고칠 곳": []}')
        S = json.loads((run / "state.json").read_text(encoding="utf-8"))
        if S["stage"] == "para":
            out = self.answer(out, '{"나눌 곳": [1e999]}')
            self.assertIn("NOTE", out)
            self.assertEqual(json.loads((run / "state.json").read_text(encoding="utf-8"))["try"], 2)


if __name__ == "__main__":
    unittest.main()


class TestMeanTarget(unittest.TestCase):
    """sent_target="mean": 범위 안이어도 예시 평균에서 10% 넘게 짧으면 문장 잇기 할 일, 튜플 끝에 "mean"."""

    def test_mean_join(self):
        from wlm import restyle_v1_ko as V
        b = "\n\n".join(" ".join(["오늘은 비가 와서 길이 조금 미끄러웠다."] * 4) for _ in range(3))
        vb = V.xall(b)["C"]["R.len_mean"]
        e = {"S2-03": {"status": "확인", "value": vb * 1.5, "band": [vb * 0.5, vb * 2.0]},
             "P1-02": {"status": "모름"}, "P4-05": {"status": "모름"}}
        tasks = V.plan_tasks(b, e, sent_target="mean")
        self.assertEqual([(t[0], t[2], t[-1]) for t in tasks], [("문장", "join", "mean")])
        self.assertAlmostEqual(tasks[0][4], vb * 1.5)
        e["S2-03"]["value"] = vb * 1.05  # 10% 안이면 할 일 없음
        self.assertEqual(V.plan_tasks(b, e, sent_target="mean"), [])
        e["S2-03"]["value"] = vb * 0.5  # 평균보다 길어도 나누지 않는다. 앞 시험 재현 때만 나누기 할 일이 나온다
        self.assertEqual(V.plan_tasks(b, e, sent_target="mean"), [])
        self.assertEqual([(t[0], t[2], t[-1]) for t in V.plan_tasks(b, e, sent_target="mean", split=True)], [("문장", "split", "mean")])



class TestPaperGenre(TestReportFlow):
    """v1.4: --genre 논문 = 보고서 기준값·보고서 모드 + 문장 목표는 예시 평균(1-18)."""

    def test_report_flow(self):  # 부모 시험을 논문 장르로 다시 돌리지 않는다
        pass

    def test_merge_never_crosses(self):
        pass

    def test_paper_start(self):
        out = _run(["start", "--draft", str(self.d / "draft.md"), "--examples", *self.exs, "--genre", "논문", "--dir", str(self.d / "run")])
        run = Path(_field(out, "RUN"))
        S = json.loads((run / "state.json").read_text(encoding="utf-8"))
        self.assertEqual((S["genre"], S["genre_auto"]), ("논문", "보고서"))
        self.assertTrue("- 이 글은 논문이다. 개조식" in Path(_field(out, "PROMPT")).read_text(encoding="utf-8"))
        self.assertTrue(V._is_report(S))
        self.assertEqual(V.SENT_TARGET.get(S["genre"]), "mean")
        _run_answer(out, run, REPORT_DRAFT)
        S = json.loads((run / "state.json").read_text(encoding="utf-8"))
        self.assertTrue(all(t[-1] == "mean" for t in S.get("tasks", []) if t[0] == "문장"))


class TestExtraTasks(unittest.TestCase):
    """1-19 시험용 할 일(접속부사·쉼표)과 예시 평균 문단 목표. 기본 흐름은 쓰지 않는다."""

    B = "\n\n".join(" ".join(["나는 아침에 일찍 일어나 밥을 먹고 집을 나섰다."] * 5) for _ in range(2))

    def test_plan_extra(self):
        x = V.xall(self.B)["C"]
        self.assertEqual((x["F.sent_initial_conj"], x["O.comma_per_sent"]), (0.0, 0.0))
        tasks = V.plan_extra(self.B, {"접속부사": 0.3, "쉼표": 0.5})
        self.assertEqual([(t[0], t[1], t[2], t[-1]) for t in tasks], [("접속부사", 2, "add", "mean"), ("쉼표", 5, "add", "mean")])  # 접속부사는 문장 4개에 하나까지
        self.assertEqual(V.plan_extra(self.B, {"접속부사": 0.1, "쉼표": 0.1}), [])  # 한 곳 차이는 만들지 않는다
        self.assertEqual(V.plan_extra(self.B, {}), [])

    def test_kind_ok(self):
        ok = V._kind_ok
        self.assertTrue(ok("쉼표", "add", "일찍 일어나 밥을", "일찍 일어나, 밥을"))
        self.assertFalse(ok("쉼표", "add", "일찍 일어나 밥을", "일찍 일어나서, 밥을"))  # 글자를 바꿨다
        self.assertTrue(ok("쉼표", "remove", "그러나, 나는", "그러나 나는"))
        self.assertFalse(ok("쉼표", "remove", "일찍 일어나 밥을", "일찍 일어나, 밥을"))
        self.assertTrue(ok("접속부사", "add", "나는 아침에", "그러나 나는 아침에"))
        self.assertTrue(ok("접속부사", "add", "나는 아침에", "그래서, 나는 아침에"))
        self.assertFalse(ok("접속부사", "add", "나는 아침에", "솔직히 나는 아침에"))  # 사전에 없는 말
        self.assertFalse(ok("접속부사", "add", "나는 아침에", "그러나 나는 저녁에"))
        self.assertTrue(ok("접속부사", "remove", "그러나 나는 아침에", "나는 아침에"))

    def test_sentence_start_only(self):
        b = "나는 아침에 일찍 일어났다. 동생은 늦게까지 잤다. 우리는 점심에 만났다.\n"
        items = [{"구절": "동생은 늦게까지", "바꿀 말": "그러나 동생은 늦게까지", "할 일": "접속부사"},
                 {"구절": "점심에 만났다", "바꿀 말": "그래서 점심에 만났다", "할 일": "접속부사"}]  # 문장 가운데
        t, used, drop = V.apply_edits(b, items, {"접속부사": (2, "add")})
        self.assertEqual(len(used), 1)
        self.assertIn("일어났다. 그러나 동생은", t)
        self.assertEqual(drop["자리"], 1)

    def test_stage1_extra(self):
        b = "나는 아침에 일찍 일어났다. 동생은 늦게까지 잤다. 우리는 점심에 만났다. 저녁에는 비가 왔다.\n"
        tasks = [("접속부사", 1, "add", "-", 0.25, "mean"), ("쉼표", 1, "add", "-", 0.25, "mean")]
        items = [{"구절": "동생은 늦게까지", "바꿀 말": "그러나 동생은 늦게까지", "할 일": "접속부사"},
                 {"구절": "저녁에는 비가", "바꿀 말": "저녁에는, 비가", "할 일": "쉼표"}]
        t, info = V.stage1_result(b, tasks, items, {})
        self.assertEqual(info["applied"], {"접속부사": 1, "쉼표": 1})
        x = V.xall(t)["C"]
        self.assertEqual((x["F.sent_initial_conj"], x["O.comma_per_sent"]), (0.25, 0.25))

    def test_narrow(self):
        e = {"status": "확인", "value": 4.0, "band": [2.0, 7.0], "key": "X.sent_per_para"}
        self.assertEqual(V.narrow(e)["band"], [3.6, 4.4])
        self.assertEqual(e["band"], [2.0, 7.0])
        self.assertEqual(V.narrow({"status": "모름"}), {"status": "모름"})
