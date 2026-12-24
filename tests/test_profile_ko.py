import unittest
from collections import Counter

from wlm import profile_ko as PF

SC = {"유형": "척도", "1": "본딧말을 거의 늘 쓴다", "5": "준말을 거의 늘 쓴다"}
IT = {"id": "P1-01", "name": "본딧말과 규칙적 준말", "scale": SC, "h1_final": {"verdict": "사람별 확인", "measure_by": "코드"}}
NORM = {"A": {"A05": {"준말": 90, "본딧말": 10}}, "C": {}}


def x(share_c=None):
    return {"A": {"A05": Counter(share_c or {})}, "C": {}}


class Profile(unittest.TestCase):
    def test_share_entry_and_check(self):
        e = PF.code_entry(IT, [x({"본딧말": 9, "준말": 1}), x({"본딧말": 8, "준말": 2}), x({"본딧말": 10})], NORM)
        self.assertEqual(e["kind"], "share")
        self.assertIn("본딧말", e["text"])  # 숫자가 아니라 판단 틀의 말로 준다
        self.assertEqual(PF.check_code(e, x({"본딧말": 5})), "지켜짐")
        self.assertEqual(PF.check_code(e, x({"준말": 5})), "안 지켜짐")
        self.assertEqual(PF.check_code(e, x({})), "자리 없음")

    def test_unknown_when_few_sites(self):
        e = PF.code_entry(IT, [x({"본딧말": 1}), x({}), x({})], NORM)
        self.assertEqual(e["status"], "모름")
        self.assertEqual(PF.check_code(e, x({"준말": 3})), "판단 안 함")

    def test_llm_entry_requires_evidence(self):
        it = {"id": "D3-06", "name": "서사 대 해설", "scale": {"유형": "척도", "1": "경험이 대부분", "5": "논리가 대부분"}}
        ok = PF.llm_entry(it, {"값": 5, "근거": ["원인을 따져 보면"]}, ["원인을 따져 보면 이렇다."])
        self.assertEqual(ok["kind"], "llm_scale")
        bad = PF.llm_entry(it, {"값": 5, "근거": ["지어낸 구절"]}, ["원인을 따져 보면 이렇다."])
        self.assertEqual(bad["status"], "모름")
        self.assertEqual(PF.check_llm(ok, {"값": 4}, it["scale"]), "지켜짐")
        self.assertEqual(PF.check_llm(ok, {"값": 2}, it["scale"]), "안 지켜짐")


if __name__ == "__main__":
    unittest.main()


class TestInstructionsTopK(unittest.TestCase):
    def test_strength_and_top_k(self):
        from wlm import profile_ko as PF
        items = {"A": {"name": "가"}, "B": {"name": "나"}, "C": {"name": "다"}, "D": {"name": "라"}}
        prof = [{"id": "A", "kind": "rate", "z": 0.6, "text": "조금 길다"},
                {"id": "B", "kind": "llm_scale", "value": 5.0, "text": "아주 짧다"},
                {"id": "C", "kind": "share", "value": 0.9, "genre": 0.5, "text": "준말"},
                {"id": "D", "status": "모름"}]
        self.assertAlmostEqual(PF.strength(prof[1]), 4 / 3)
        out = PF.instructions(prof, items, k=2).splitlines()
        self.assertEqual(out, ["- 나: 아주 짧다", "- 다: 준말"])  # 가장 두드러진 둘, 택소노미 순서
        self.assertEqual(len(PF.instructions(prof, items).splitlines()), 3)  # k 없으면 모름만 빼고 다

    def test_paragraph_metrics(self):
        from wlm import profile_ko as PF
        m = PF.extra_metrics("첫 문단이다. 둘째 문장이다.\n\n소제목\n\n한 문장 문단이다.")
        self.assertEqual((m["X.sent_per_para"], m["X.single_para_share"]), (1.5, 0.5))



class TestFixParagraphs(unittest.TestCase):
    E = {"id": "S3-02", "key": "X.sent_per_para", "kind": "rate"}

    def test_in_band_untouched(self):
        from wlm import profile_ko as PF
        t = "첫째 문장이 여기에 있다. 둘째 문장이 여기에 있다.\n\n셋째 문장이 여기에 있다. 넷째 문장이 여기에 있다.\n"
        self.assertEqual(PF.fix_paragraphs(t, {**self.E, "band": [1.5, 2.5]}), (t, 0))

    def test_split_keeps_chars_and_quotes(self):
        from wlm import profile_ko as PF
        t = ("그는 “오늘은 비가 온다. 내일도 온다.”라고 말했다. 둘째 문장이 여기에 있다. "
             "셋째 문장이 여기에 있다. 넷째 문장이 여기에 있다.\n")
        out, n = PF.fix_paragraphs(t, {**self.E, "band": [1.0, 2.5]})
        self.assertGreater(n, 0)
        self.assertEqual(out.replace(" ", "").replace("\n", ""), t.replace(" ", "").replace("\n", ""))
        for p in out.split("\n\n"):
            self.assertEqual(p.count("“"), p.count("”"))  # 인용 중간에서 자르지 않는다

    def test_merge(self):
        from wlm import profile_ko as PF
        t = "첫째 문장이 바로 여기에 있다는 것이다.\n\n둘째 문장이 바로 여기에 있다는 것이다.\n\n셋째 문장이 바로 여기에 있다는 것이다.\n"  # 본문 문단은 20자 이상
        out, n = PF.fix_paragraphs(t, {**self.E, "band": [2.5, 4.0]})
        self.assertEqual(n, 2)
        self.assertEqual(out.count("\n\n"), 0)

    def test_unknown_profile_noop(self):
        from wlm import profile_ko as PF
        self.assertEqual(PF.fix_paragraphs("가나다.", {"id": "S3-02", "status": "모름"}), ("가나다.", 0))


class TestRewriteScope(unittest.TestCase):
    def test_content_items_left_out_of_rewrite(self):
        from wlm import profile_ko as PF
        items = {"A": {"name": "가", "rewrite_scope": "표현"}, "B": {"name": "나", "rewrite_scope": "내용 결부"}}
        prof = [{"id": "A", "kind": "llm_scale", "value": 5.0, "text": "a"}, {"id": "B", "kind": "llm_scale", "value": 1.0, "text": "b"}]
        self.assertEqual(PF.instructions(prof, items, rewrite=True), "- 가: a")
        self.assertEqual(len(PF.instructions(prof, items).splitlines()), 2)  # 진단·처음부터 쓰기에는 남긴다
        self.assertFalse(PF.rewritable(items["B"]))

    def test_registry_scopes(self):
        import json
        from pathlib import Path
        r = json.loads((Path(__file__).resolve().parents[1] / "taxonomy" / "style-v2.json").read_text(encoding="utf-8"))
        conf = [i for i in r["items"] if (i.get("h1_final") or {}).get("verdict") == "사람별 확인"]
        self.assertTrue(all(i.get("rewrite_scope") in ("표현", "구조", "내용 결부") for i in conf))
