"""ko-habit-0.1 적합성 테스트. 모든 입력은 여기서 만든 합성 문서다."""
import json
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path

from wlm.habit_ko import build_norm, build_profile, count_doc, distance
from wlm.habit_lists_ko import is_opener


FIRST = "그러나 가나."
SECOND = "또한 다라."


class CountTest(unittest.TestCase):
    def test_openers(self):
        for word in ("그러나", "이러한", "이", "그", "저", "앞으로", "저곳에서"):
            with self.subTest(word=word):
                self.assertTrue(is_opener(word))
        self.assertFalse(is_opener("정부는"))
        counts = count_doc("그러나 간다. 이러한 말이다. 이 보고서는 길다. 정부는 쓴다. 하지만.")
        self.assertEqual(counts["H1"], ({"그러나": 1, "이러한": 1, "이": 1}, 4))

    def test_punctuation_and_empty_words(self):
        text = '''"그러나 길다." 『([이]), 짧다. ( " ‘이러한’ 글이다. 또 , .'''
        self.assertEqual(count_doc(text)["H1"], ({"그러나": 1, "이": 1, "이러한": 1}, 3))

    def test_h2_requires_a_final_hangul_syllable_and_excludes_last_word(self):
        counts = count_doc("첫째, 두A A는) 123 맨끝. 홀로. 새로 끝 !")
        self.assertEqual(counts["H2"], ({"째": 1, "는": 1, "로": 1}, 3))

    def test_h3_stays_inside_contiguous_hangul_in_one_word(self):
        self.assertEqual(count_doc("가나 다라")["H3"], ({"가나": 1, "다라": 1}, 2))
        counts = count_doc("가나-다라X마바. 가가가. A한2글.")
        self.assertEqual(counts["H3"], ({"가나": 1, "다라": 1, "마바": 1, "가가": 2}, 5))

    def test_normalization_and_only_prose(self):
        text = "\r\n\r\n".join([
            "---\r\n제목: 그 자료.\r\n---", "# 이 제목.", "> 그 인용.", "- 저 항목.",
            "| 이 표 |", "```\r\n그 코드.\r\n```", FIRST,
        ])
        self.assertEqual(count_doc(unicodedata.normalize("NFD", text)), count_doc(FIRST))


class NormTest(unittest.TestCase):
    def test_relative_frequencies_population_sd_and_missing_documents(self):
        # H1의 '그러나'는 문서별로 1, 1/2, 결측, 0이다.
        norm = build_norm([FIRST, FIRST + " 정부는 쓴다.", "# 제목", "A B."], "column", "합성")
        family = norm["families"]["H1"]
        self.assertEqual(norm["n_docs"], 4)
        self.assertEqual(family["n_docs"], 3)
        self.assertEqual(norm["source"], "합성")
        self.assertEqual(family["features"]["그러나"]["mu"], 0.5)
        self.assertAlmostEqual(family["features"]["그러나"]["sigma"], (1 / 6) ** 0.5)
        self.assertEqual(norm["families"]["H2"]["n_docs"], 2)

    def test_constant_features_are_dropped(self):
        norm = build_norm([FIRST, "그러나 다라.", "# 결측"], "column", "합성")
        self.assertEqual(norm["families"]["H1"]["features"], {})
        self.assertEqual(set(norm["families"]["H3"]["features"]), {"가나", "다라"})

    def test_vocabulary_cutoffs_and_deterministic_ties(self):
        syllables = [chr(ord("가") + i) for i in range(301)]
        text = " ".join(f"이런{ch} 값." for ch in reversed(syllables))
        norm = build_norm([text, "바깥 끝."], "column", "합성")
        families = norm["families"]
        self.assertEqual(list(families["H1"]["features"]), ["이런" + ch for ch in syllables[:30]])
        self.assertEqual(list(families["H2"]["features"]), sorted([*syllables, "깥"])[:40])
        tied = sorted(["런" + ch for ch in syllables] + ["바깥"])
        self.assertEqual(list(families["H3"]["features"]), ["이런", *tied[:299]])
        other = build_norm(["바깥 끝.", text], "column", "합성")
        self.assertEqual(json.dumps(norm), json.dumps(other))


class ProfileTest(unittest.TestCase):
    def setUp(self):
        self.norm = build_norm([FIRST, SECOND], "column", "합성")

    def test_self_distance_and_delta(self):
        profile = build_profile([FIRST], self.norm)
        self.assertEqual(profile, build_profile([FIRST], self.norm))
        self.assertEqual(profile["habit"]["use"], "measure_only")
        for doc, expected, n_h3 in ((FIRST, 0.0, 3), (SECOND, 2.0, 2)):
            self.assertEqual(distance(profile, doc, self.norm), {
                "H1": expected, "H2": expected, "H3": expected, "n": {"H1": 1, "H2": 1, "H3": n_h3},
            })

    def test_document_weighting_and_per_family_sample_size(self):
        docs = [FIRST, " ".join([SECOND] * 9), "# 소제목", "가나."]
        families = build_profile(docs, self.norm)["habit"]["families"]
        for family in ("H1", "H2"):
            self.assertEqual(families[family]["n_docs"], 2)
            self.assertEqual(families[family]["denominator"], 10)
            self.assertTrue(all(z == 0 for z in families[family]["z"].values()))
        self.assertEqual(families["H3"]["n_docs"], 3)
        self.assertEqual(families["H3"]["denominator"], 22)

    def test_missing_on_either_side_and_empty_vocabulary(self):
        blank = "> 인용뿐이다."
        for author, target in ((FIRST, blank), (blank, FIRST)):
            profile = build_profile([author], self.norm)
            result = distance(profile, target, self.norm)
            for family in ("H1", "H2", "H3"):
                self.assertIsNone(result[family])
            if author == blank:
                for family in profile["habit"]["families"].values():
                    self.assertEqual(family, {"n_docs": 0, "denominator": 0, "low_sample": True, "top": [], "z": {}})
            else:
                self.assertEqual(result["n"], {"H1": 0, "H2": 0, "H3": 0})
        flat = build_norm([FIRST], "column", "합성")
        self.assertIsNone(distance(build_profile([FIRST], flat), FIRST, flat)["H1"])

    def test_missing_one_family_keeps_the_others(self):
        result = distance(build_profile(["가나."], self.norm), FIRST, self.norm)
        self.assertIsNone(result["H1"])
        self.assertIsNone(result["H2"])
        self.assertGreater(result["H3"], 0)

    def test_top_ten_does_not_truncate_distance(self):
        words = ["가" + chr(ord("가") + i) for i in range(12)]
        doc = " ".join(words)
        norm = build_norm([doc, "너머."], "column", "합성")
        profile = build_profile([doc], norm)
        h3 = profile["habit"]["families"]["H3"]
        self.assertEqual(h3["top"], [[word, 1.0] for word in words[:10]])
        # 상위 10개의 빈도는 그대로 두고, 마지막 바이그램만 바꾼다.
        target = " ".join([*words[:-1], "너머"])
        self.assertAlmostEqual(distance(profile, target, norm)["H3"], 1 / 6)

    def test_sample_warning_exact_boundaries(self):
        for family, limit, make_text in (
            ("H1", 150, lambda n: "이 글. " * n),
            ("H2", 1500, lambda n: "가 " * n + "끝."),
            ("H3", 5000, lambda n: "가" * (n + 1)),
        ):
            for n in (limit - 1, limit):
                with self.subTest(family=family, n=n):
                    fields = build_profile([make_text(n)], self.norm)["habit"]["families"][family]
                    self.assertEqual(fields["denominator"], n)
                    self.assertEqual(fields["low_sample"], n < limit)

    def test_distance_checks_standardization_basis(self):
        profile = build_profile([FIRST], self.norm)
        other = build_norm([FIRST, SECOND, SECOND], "column", "합성")
        with self.assertRaisesRegex(ValueError, "규범"):
            distance(profile, FIRST, other)


class CliTest(unittest.TestCase):
    def run_cli(self, *args, check=True):
        return subprocess.run([sys.executable, "-m", "wlm.habit_ko", *args],
                              capture_output=True, text=True, check=check)

    def test_build_profile_distance_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            documents = root / "문서"
            documents.mkdir()
            (documents / "가.md").write_bytes(FIRST.encode("utf-16"))
            (documents / "나.txt").write_bytes(SECOND.encode("cp949"))
            (documents / "제외.json").write_text("{}", encoding="utf-8")
            jsonl = root / "입력.jsonl"
            jsonl.write_text("\n\n".join(json.dumps({"text": t}) for t in (FIRST, SECOND)), encoding="utf-8-sig")
            norm = root / "규범.json"
            for path in (documents, jsonl):
                self.run_cli("build-norm", "--in", path, "--genre", "column", "--source", "합성", "--out", norm)
                self.assertEqual(json.loads(norm.read_text(encoding="utf-8")), build_norm([FIRST, SECOND], "column", "합성"))

            profile = root / "프로필.json"
            self.run_cli("profile", "--in", documents, "--norm", norm, "--out", profile)
            fields = json.loads(profile.read_text(encoding="utf-8"))["habit"]
            self.assertEqual(fields["norm"], str(norm))
            self.assertEqual(fields["spec"], "ko-habit-0.1")
            result = self.run_cli("distance", "--profile", profile, "--doc", documents / "가.md", "--norm", norm)
            self.assertEqual(json.loads(result.stdout), {"H1": 1, "H2": 1, "H3": 1, "n": {"H1": 1, "H2": 1, "H3": 3}})

    def test_bad_jsonl_points_to_the_failing_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "입력.jsonl"
            path.write_text('{"text":"그 글."}\n{"text":7}\n', encoding="utf-8")
            output = path.with_suffix(".json")
            result = self.run_cli("build-norm", "--in", path, "--genre", "column", "--out", output, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("2행", result.stderr)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
