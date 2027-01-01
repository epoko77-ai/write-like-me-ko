"""적합성 시험: `spec/conformance/`의 합성 글과 기댓값을 참조 구현이 지키는지 본다. LLM·네트워크 없음.

다른 구현도 같은 `cases.json`을 읽어 같은 값을 내면 된다. 읽는 법은 `spec/conformance/README.md`에 있다.
"""
from __future__ import annotations

import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import tokenize
import unittest
from collections import Counter
from pathlib import Path

from wlm import restyle_v1_ko as V

ROOT = Path(__file__).resolve().parents[1]
CONF = ROOT / "spec" / "conformance"
C = json.loads((CONF / "cases.json").read_text(encoding="utf-8"))
T = {p.stem: p.read_text(encoding="utf-8") for p in (CONF / "texts").glob("*.md")}
SCRIPT = ROOT / "skill" / "scripts" / "wlm_restyle.py"


class Conformance(unittest.TestCase):
    def test_measure(self):
        self.assertEqual(set(C["measure"]), set(T))
        for name, m in C["measure"].items():
            with self.subTest(name):
                x = V.xall(T[name])
                self.assertAlmostEqual(V.item_val("S3-02", x), m["문장"] / m["문단"])
                self.assertAlmostEqual(V.item_val("S2-03", x), m["어절"] / m["문장"])
                self.assertAlmostEqual(V.item_val("P4-05", x), m["강조 따옴표"] / m["문장"])
                self.assertEqual((x["A"]["A25"]["준말"], x["A"]["A25"]["본말"]), (m["준말"], m["본말"]))

    def test_plan(self):
        norm = V.load_norms()[C["genre"]]
        for i, p in enumerate(C["plan"]):
            with self.subTest(i):
                exs = [T[n] for n in p["examples"]]
                e = V.entries(exs, norm)
                for iid, band in p["band"].items():
                    for got, want in zip(e[iid]["band"], band):
                        self.assertAlmostEqual(got, want, places=5)
                self.assertEqual([list(t[:3]) for t in V.plan_tasks(T[p["text"]], e)], p["tasks"])
                job = V.para_job(T[p["text"]], e["S3-02"], exs)
                self.assertEqual([job["kind"], job["n"]] if job else None, p["para"])

    def test_edits(self):
        """받을 편집은 받고, 버릴 편집은 적힌 이유로 버린다. 한 건씩, 그리고 한꺼번에 본다."""
        E = C["edits"]
        tasks = {k: tuple(v) for k, v in E["tasks"].items()}
        text = T[E["text"]]
        for it in E["items"]:
            with self.subTest(it["구절"]):
                new, used, drop = V.apply_edits(text, [it], tasks)
                if it["기대"] == "받음":
                    self.assertEqual((len(used), new), (1, text.replace(it["구절"], it["바꿀 말"])))
                else:
                    self.assertEqual((used, dict(drop), new), ([], {it["기대"]: 1}, text))
        _, used, drop = V.apply_edits(text, E["items"], tasks)
        want = Counter(it["기대"] for it in E["items"])
        self.assertEqual(len(used), want.pop("받음"))
        self.assertEqual(drop, want)

    def test_split_condition(self):
        """(나누기는 v1.8부터 할 일로 만들지 않지만 검사는 남아 있다.) 문장을 나누거나 이으면서 조건이 단정으로(또는 거꾸로) 바뀌는 편집은 받지 않는다."""
        for it in C["split_condition"]:
            with self.subTest(it["글"] + it["바꿀 말"]):
                _, used, drop = V.apply_edits(it["글"], [{"할 일": "문장", "구절": it["구절"], "바꿀 말": it["바꿀 말"]}], {"문장": (1, it["방향"])})
                self.assertEqual((len(used), dict(drop)), (1, {}) if it["기대"] == "받음" else (0, {it["기대"]: 1}))

    def test_join_word(self):
        for it in C["join_word"]:
            with self.subTest(it["글"] + str(it["편집"])):
                new, _, drop = V.apply_edits(it["글"], [{"할 일": "문장", "구절": a, "바꿀 말": b} for a, b in it["편집"]], {"문장": (9, "join")})
                self.assertEqual((new, dict(drop)), (it["글"], {"이음말 겹침": 1}) if it["기대"] is None else (it["기대"], {}))

    def test_lost_condition(self):
        for it in C["lost_condition"]:
            with self.subTest(it["초안"] + " ⇒ " + it["고친 글"]):
                self.assertEqual([h["말"] for h in V.lost_conditions(it["초안"], it["고친 글"])], it["기대"])

    def test_added_claim(self):
        for it in C["added_claim"]:
            with self.subTest(it["초안"] + " ⇒ " + it["고친 글"]):
                self.assertEqual(len(V.added_claims(it["초안"], it["고친 글"])), it["기대"])

    def test_style_label(self):
        for it in C["style_label"]:
            with self.subTest(it):
                found = [{"구절": it["구절"], "바꿀 말": it["바꿀 말"], "초안 구절": it["초안 구절"], "유형": "", "중대": False}]
                self.assertEqual(V.review_items(it["구절"], found, it["초안 구절"] or "")[0]["문체"], it["기대"] or "통과")


class Runs(unittest.TestCase):
    """설치한 그대로 도는가: 심링크로 건 스킬 폴더에서 진입점을 따로 띄워 끝까지 간다(답은 정해 둔 글)."""

    def cli(self, script: Path, cwd: Path, *args: str) -> str:
        r = subprocess.run([sys.executable, str(script), *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_review_repeats_notice(self):
        """승인할 목록이 있으면 안내는 목록 앞에서 한 번만. 승인 뒤 끝날 때는 되풀이하지 않는다."""
        def shown(a):
            b = io.StringIO()
            with contextlib.redirect_stdout(b):
                V._print(a)
            return b.getvalue()
        out = shown({"kind": "review", "run": Path("r")})
        self.assertLess(out.rindex("SAY "), out.index("REVIEW "))
        self.assertIn("RULE ", out)
        self.assertNotIn("SAY ", shown({"kind": "done", "run": Path("r"), "told": True}))
        say = lambda k, g: re.findall(r"^SAY (.+)$", shown({"kind": k, "run": Path("r"), "genre": g}), re.M)  # noqa: E731
        for k in ("review", "done"):  # 보고서와 논문에만 시험 결과를 알리는 줄이 붙는다
            self.assertEqual(say(k, "보고서"), [*V.SAY, V.SAY_GENRE["보고서"]])
            self.assertEqual(say(k, "논문"), [*V.SAY, V.SAY_GENRE["논문"]])
            self.assertEqual(say(k, "존대체"), list(V.SAY))
            self.assertIn("SAY 세 줄", shown({"kind": k, "run": Path("r"), "genre": "보고서"}))
            self.assertIn("SAY 두 줄", shown({"kind": k, "run": Path("r"), "genre": "칼럼"}))

    def test_symlinked_install(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            link = d / "skills" / "write-like-me-ko"
            link.parent.mkdir()
            link.symlink_to(ROOT / "skill", target_is_directory=True)
            script = link / "scripts" / "wlm_restyle.py"
            tx = CONF / "texts"
            out = self.cli(script, d, "start", "--draft", str(tx / "long-1.md"), "--examples",
                           *(str(tx / f"short-{i}.md") for i in (1, 2, 3)), "--genre", C["genre"], "--dir", "run")
            told = re.findall(r"^NOTICE (.+)$", out, re.M)  # 시작 안내는 첫 단계보다 먼저 나온다
            self.assertEqual(told, list(V.NOTICE))
            self.assertLess(out.rindex("NOTICE "), out.index("STEP 1"))
            self.assertLess(out.index("RULE "), out.index("STEP 1"))
            ok = [{k: it[k] for k in ("구절", "바꿀 말", "할 일")} for it in C["edits"]["items"] if it["기대"] == "받음"]
            cut = {"구절": "많지 않아 직원들이", "바꿀 말": "많지 않았다. 직원들이", "할 일": "문장"}  # AI가 시키지 않은 나누기를 내도 버린다
            steps = []
            for _ in range(6):
                m = re.search(r"^STEP (\d)", out, re.M)
                if not m:
                    break
                steps.append(m[1])
                prompt = Path(re.search(r"^PROMPT (.+)$", out, re.M)[1]).read_text(encoding="utf-8")
                n = re.search(r"정확히 (\d+)곳", prompt)
                ans = {"1": T["long-1"], "2": json.dumps({"고칠 곳": [*ok, cut]}, ensure_ascii=False),
                       "3": json.dumps({"나눌 곳": [3, 5, 8, 10][:int(n[1])] if n else []}, ensure_ascii=False),
                       "4": '{"고칠 곳": []}'}[m[1]]
                Path(re.search(r"^OUTPUT (.+)$", out, re.M)[1]).write_text(ans, encoding="utf-8")
                out = self.cli(script, d, "next", "run")
            self.assertEqual(steps, ["1", "2", "3", "4"])
            self.assertIn("DONE ", out)
            self.assertNotIn("SPLITS ", out)
            self.assertEqual(re.findall(r"^SAY (.+)$", out, re.M), list(V.SAY))  # 승인 없이 끝나도 전송 안내를 다시 내보낸다
            self.assertLess(out.rindex("SAY "), out.index("DONE "))
            self.assertIn(f"RULE {V.RULE}\n", out)
            review = (d / "run" / "review.md").read_text(encoding="utf-8")
            self.assertNotIn("[나눔-", review)  # v1.8부터 긴 문장을 나누지 않는다
            final = (d / "run" / "final.md").read_text(encoding="utf-8")
            want = T["long-1"]
            for it in ok:
                want = want.replace(it["구절"], it["바꿀 말"])
            self.assertEqual(V.NS(final), V.NS(want))  # 받은 편집 말고는 글자가 그대로다
            self.assertGreater(final.count("\n\n"), T["long-1"].count("\n\n"))


class Python311(unittest.TestCase):
    @unittest.skipUnless(hasattr(tokenize, "FSTRING_START"), "3.12부터 볼 수 있다(3.11 아래에서는 불러오기가 곧 검사다)")
    def test_no_nested_same_quote(self):
        """f문자열 안에서 바깥과 같은 따옴표를 다시 쓰면 3.11에서 문법 오류다(2026-12-23에 실제로 났다)."""
        for p in [*(ROOT / "wlm").glob("*.py"), SCRIPT]:
            stack = []
            for tok in tokenize.generate_tokens(io.StringIO(p.read_text(encoding="utf-8")).readline):
                if tok.type in (tokenize.FSTRING_START, tokenize.STRING):
                    q = re.sub(r"^[A-Za-z]*", "", tok.string)
                    q = q[:3] if q[:3] in ('"""', "'''") else q[0]
                    self.assertNotIn(q, stack, f"{p.name}:{tok.start[0]}")
                    if tok.type == tokenize.FSTRING_START:
                        stack.append(q)
                elif tok.type == tokenize.FSTRING_END:
                    stack.pop()


if __name__ == "__main__":
    unittest.main()
