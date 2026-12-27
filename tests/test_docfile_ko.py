"""워드·한글 파일 읽기와 마크다운 초안 줄 지키기."""
import io
import json
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from wlm import docfile_ko as F  # noqa: E402
from wlm import restyle_v1_ko as V  # noqa: E402

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
H = 'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section"'


def _zip(files: dict) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, t in files.items():
            z.writestr(n, t)
    return b.getvalue()


def docx(body: str) -> bytes:
    return _zip({"[Content_Types].xml": "<a/>", "word/document.xml": f"<w:document {W}><w:body>{body}</w:body></w:document>", "word/footnotes.xml": "<a/>"})


def wp(t: str, ppr: str = "") -> str:
    return f"<w:p>{'<w:pPr>' + ppr + '</w:pPr>' if ppr else ''}<w:r><w:t xml:space=\"preserve\">{t}</w:t></w:r></w:p>"


class TestDocFile(unittest.TestCase):
    def test_docx(self):
        body = (wp("첫 문단이다. ") + "<w:p/>"
                + "<w:p><w:r><w:t>둘째 </w:t></w:r><w:del><w:r><w:delText>지운 </w:delText></w:r></w:del><w:ins><w:r><w:t>문단이다.</w:t></w:r></w:ins></w:p>"
                + wp("항목 하나", '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="3"/></w:numPr>')
                + "<w:tbl><w:tr><w:tc>" + wp("가") + "</w:tc><w:tc>" + wp("나") + "</w:tc></w:tr><w:tr><w:tc>" + wp("1") + "</w:tc><w:tc>" + wp("2") + "</w:tc></w:tr></w:tbl>"
                + "<w:p><w:r><mc:AlternateContent><mc:Choice><w:t>한 번</w:t></mc:Choice><mc:Fallback><w:t>한 번</w:t></mc:Fallback></mc:AlternateContent></w:r></w:p>")
        self.assertEqual(F.text_of(docx(body)), "첫 문단이다.\n\n둘째 문단이다.\n\n- 항목 하나\n\n| 가 | 나 |\n| 1 | 2 |\n\n한 번\n")

    def test_docx_heading_by_style_name(self):
        st = f'<w:styles {W}><w:style w:styleId="2"><w:name w:val="heading 2"/></w:style><w:style w:styleId="a"><w:name w:val="Normal"/></w:style></w:styles>'
        body = wp("처음", '<w:pStyle w:val="2"/>') + wp("본문이다.", '<w:pStyle w:val="a"/>')
        raw = _zip({"word/styles.xml": st, "word/document.xml": f"<w:document {W}><w:body>{body}</w:body></w:document>"})
        self.assertEqual(F.text_of(raw), "## 처음\n\n본문이다.\n")

    def test_hwpx(self):
        def sec(x):
            return f"<hs:sec {H}>{x}</hs:sec>"

        def p(x):
            return f"<hp:p><hp:run>{x}</hp:run></hp:p>"
        cell = "<hp:tc><hp:subList>{}</hp:subList></hp:tc>"
        table = "<hp:tbl><hp:tr>" + cell.format(p("<hp:t>가</hp:t>")) + cell.format(p("<hp:t>나</hp:t>")) + "</hp:tr></hp:tbl>"
        files = {"mimetype": "application/hwp+zip",
                 "Contents/section10.xml": sec(p("<hp:t>끝 문단이다.</hp:t>")),
                 "Contents/section0.xml": sec(p("<hp:t>첫<hp:tab/>문단<hp:markpenBegin/>이다.</hp:t>")
                                              + p("<hp:t>둘째다.</hp:t><hp:ctrl><hp:footNote><hp:subList>" + p("<hp:t>각주</hp:t>") + "</hp:subList></hp:footNote></hp:ctrl>") + p(table))}
        self.assertEqual(F.text_of(_zip(files)), "첫 문단이다.\n\n둘째다.\n\n| 가 | 나 |\n\n끝 문단이다.\n")

    def test_docx_table_wrappers_and_deleted_rows(self):
        """콘텐츠 컨트롤로 감싼 칸은 읽고, 변경 추적으로 지운 행과 칸은 읽지 않는다."""
        tc = lambda x, pr="": f"<w:tc>{'<w:tcPr>' + pr + '</w:tcPr>' if pr else ''}{x}</w:tc>"  # noqa: E731
        body = ("<w:tbl><w:tr>" + tc(wp("공개")) + "<w:sdt><w:sdtContent>" + tc(wp("감싼 칸")) + "</w:sdtContent></w:sdt></w:tr>"
                + "<w:tr><w:trPr><w:del/></w:trPr>" + tc(wp("삭제한 단가")) + "</w:tr>"
                + "<w:sdt><w:sdtContent><w:tr>" + tc(wp("감싼 행")) + tc(wp("지운 칸"), "<w:cellDel/>") + tc(wp("a|b")) + "</w:tr></w:sdtContent></w:sdt></w:tbl>")
        self.assertEqual(F.text_of(docx(body)), "| 공개 | 감싼 칸 |\n| 감싼 행 | a|b |\n")

    def test_nested_table_read_once(self):
        inner = "<w:tbl><w:tr><w:tc>" + wp("안쪽") + "</w:tc></w:tr></w:tbl>"
        self.assertEqual(F.text_of(docx("<w:tbl><w:tr><w:tc>" + wp("바깥") + inner + "</w:tc></w:tr></w:tbl>")).split().count("안쪽"), 1)

    def test_list_item_stays_one_line(self):
        num = '<w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr>'
        body = f"<w:p>{num}<w:r><w:t>계약 조건</w:t><w:br/><w:t>계약금은 반환하지 않는다.</w:t></w:r></w:p><w:p>{num}<w:r><w:t>둘째</w:t></w:r></w:p>" + wp("본문이다.")
        self.assertEqual(F.text_of(docx(body)), "- 계약 조건 계약금은 반환하지 않는다.\n- 둘째\n\n본문이다.\n")

    def test_hwpx_table_in_the_middle(self):
        """글자처럼 놓인 표는 그 자리에, 떠 있는 표는 문단 뒤에 둔다."""
        def doc(as_char):
            tbl = f'<hp:tbl><hp:pos treatAsChar="{as_char}"/><hp:tr><hp:tc><hp:subList><hp:p><hp:run><hp:t>칸</hp:t></hp:run></hp:p></hp:subList></hp:tc></hp:tr></hp:tbl>'
            sec = f"<hs:sec {H}><hp:p><hp:run><hp:t>변경 전.</hp:t>{tbl}<hp:t> 변경 후.</hp:t></hp:run></hp:p></hs:sec>"
            return F.text_of(_zip({"mimetype": "application/hwp+zip", "Contents/section0.xml": sec}))
        self.assertEqual(doc(1), "변경 전.\n\n| 칸 |\n\n변경 후.\n")
        self.assertEqual(doc(0), "변경 전. 변경 후.\n\n| 칸 |\n")

    def test_hwpx_table_caption(self):
        cell = lambda x: f"<hp:subList><hp:p><hp:run><hp:t>{x}</hp:t></hp:run></hp:p></hp:subList>"  # noqa: E731
        sec = f"<hs:sec {H}><hp:p><hp:run><hp:tbl><hp:caption>{cell('표 1. 접수')}</hp:caption><hp:tr><hp:tc>{cell('칸')}</hp:tc></hp:tr></hp:tbl></hp:run></hp:p></hs:sec>"
        t = F.text_of(_zip({"mimetype": "application/hwp+zip", "Contents/section0.xml": sec}))
        self.assertEqual(t, "[표 1. 접수]\n| 칸 |\n")
        self.assertEqual(V.report_prose(V.report_layout(t)), "")

    def test_refused_with_reason(self):
        for raw, name, word in ((b"\xd0\xcf\x11\xe0" + b"\0" * 99, "a.hwp", ".hwpx"), (b"\xd0\xcf\x11\xe0" + b"\0" * 99, "a.doc", ".docx"),
                                (b"%PDF-1.7", "a.pdf", "PDF"), (b"{\\rtf1", "a.rtf", "RTF"), (b"\x89PNG\r\n\0\0", "a.png", "글자 파일"),
                                (_zip({"a.txt": "x"}), "a.zip", "압축"), (b"PK\x03\x04broken", "a.docx", "깨졌"), (docx("<w:p/>"), "a.docx", "본문 글자를 찾지")):
            with self.subTest(name=name), self.assertRaisesRegex(F.DocError, re.escape(word)):
                F.text_of(raw, name)

    def test_plain_text_untouched(self):
        for t in ("글이다.".encode(), "글이다.".encode("cp949"), "글이다.".encode("utf-16"), b""):
            self.assertIsNone(F.text_of(t, "a.txt"))


DRAFT = (ROOT / "examples" / "draft.md").read_text(encoding="utf-8")
EX = [ROOT / "examples" / f"post{i}.md" for i in (1, 2, 3)]
TABLE = "| 요일 | 품목 |\n|---|---|\n| 토 | 의자 |"
BULLETS = "- **비용:** 부품값만 받음\n- 1시에 엶"


def _md() -> str:
    ps = DRAFT.strip().split("\n\n")
    return "\n\n".join(["# 고쳐 쓰는 동네", ps[0], "## 1. 처음", ps[1], ps[2], BULLETS, TABLE, "> 버리기 전에 본다.", *ps[3:]]) + "\n"


class TestMarkupDraft(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)

    def _run(self, draft: str, examples=None, rewrite=None):
        """rewrite: 고쳐 쓰기 단계에서 차례로 낼 글들. 안 주면 초안을 그대로 낸다."""
        rewrite = list(rewrite or [])
        f = self.d / "in.md"
        f.write_text(draft, encoding="utf-8")
        run, warn = V.start(f, examples or EX, self.d / "run")
        seen = []
        a = V.next_action(run)
        while a["kind"] == "step":
            p = Path(a["prompt"]).read_text(encoding="utf-8")
            seen.append((a["stage"], p))
            S = json.loads((run / "state.json").read_text(encoding="utf-8"))
            if a["stage"] == "rewrite":
                o = rewrite.pop(0) if rewrite else draft
            elif a["stage"] == "edit":
                o = '{"고칠 곳": []}'
            elif a["stage"] == "para":
                j = S["para_job"]
                if j["kind"] == "merge":
                    o = json.dumps({"없앨 경계": j["bounds"][:j["n"]]}, ensure_ascii=False)
                else:
                    o = json.dumps({"나눌 곳": [k for k in range(1, j["tot"] + 1) if k not in j["firsts"]][:j["n"]]}, ensure_ascii=False)
            else:
                o = '{"고칠 곳": []}'
            Path(a["output"]).write_text(o, encoding="utf-8")
            n = len(seen)
            a = V.next_action(run)
            if n > 12:
                self.fail("끝나지 않는다")
        return run, warn, dict(seen), a

    def test_structure_kept(self):
        run, warn, seen, _ = self._run(_md())
        t = (run / "styled.md").read_text(encoding="utf-8")
        for x in (TABLE, BULLETS, "# 고쳐 쓰는 동네\n", "## 1. 처음\n", "> 버리기 전에 본다.\n"):
            self.assertIn(x, t)
        self.assertTrue(any("제목·목록·표 줄이" in w for w in warn))
        self.assertIn(V.MARKUP_KEEP, seen["rewrite"])
        self.assertIn("제목·목록·표 줄 8줄은 글자 그대로", (run / "report.md").read_text(encoding="utf-8"))

    def test_changed_structure_is_restored(self):
        """AI가 표나 목록의 글자를 바꾸면 코드가 초안 줄로 되돌린다."""
        d = _md() + "\n- 계약금은 반환하지 않는다.\n"
        run, _, _, _ = self._run(d, rewrite=[d.replace("- 계약금은 반환하지 않는다.", "- 계약금을 반환한다.")])
        self.assertIn("- 계약금은 반환하지 않는다.", (run / "final.md").read_text(encoding="utf-8"))
        self.assertIn("1줄을 코드가 초안의 글자로 되돌렸습니다", (run / "report.md").read_text(encoding="utf-8"))

    def test_missing_structure_is_asked_again(self):
        """줄이 빠지면 다시 쓰게 한다. 세 번 다 빠지면 받되 보고서에 크게 알린다."""
        cut = _md().replace(TABLE, "")
        run, _, seen, _ = self._run(_md(), rewrite=[cut])
        self.assertIn("제목·목록·표 줄이 초안과 다르다", seen["rewrite"])
        self.assertIn(TABLE, (run / "final.md").read_text(encoding="utf-8"))
        self.tmp2 = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp2.cleanup)
        self.d = Path(self.tmp2.name)
        run, _, _, _ = self._run(_md(), rewrite=[cut] * 3)
        self.assertIn("제목·목록·표 줄이 초안과 다릅니다", (run / "report.md").read_text(encoding="utf-8"))

    def test_tables_without_outer_pipes_and_wrapped_items(self):
        t = "이름 | 금액 | 비고\n--- | --- | ---\n홍길동 | 10만 원 | 다음 달 첫째 주에 은행 계좌로 한꺼번에 보내기로 했다.\n"
        self.assertTrue(V.has_markup(t))
        self.assertEqual(len(V.struct_lines(t)), 3)
        t = "- 계약 조건\n  계약금은 반환하지 않는다.\n\n본문 문단이다. 줄글로 센다.\n\n```\n코드 줄이다.\n```\n"
        self.assertEqual(V.struct_lines(t), ["- 계약 조건", "계약금은 반환하지 않는다.", "```", "코드 줄이다.", "```"])
        self.assertEqual(V.report_prose(V.report_layout(t)), "본문 문단이다. 줄글로 센다.\n")

    def test_heading_never_merged(self):
        long_ = []
        for i, e in enumerate(EX):  # 문단이 두 배로 긴 사람
            ps = e.read_text(encoding="utf-8").strip().split("\n\n")
            f = self.d / f"e{i}.md"
            f.write_text("\n\n".join(" ".join(ps[j:j + 2]) for j in range(0, len(ps), 2)) + "\n", encoding="utf-8")
            long_.append(f)
        run, _, seen, _ = self._run(_md(), long_)
        self.assertIn("para", seen)
        for x in ("고쳐 쓰는 동네", "버리기 전에 본다."):
            self.assertNotIn(x, seen["para"].rsplit("[글]", 1)[1])  # 제목·인용 줄은 고를 자리에 나오지 않는다
        t = (run / "styled.md").read_text(encoding="utf-8")
        self.assertIn("## 1. 처음\n\n", t)
        self.assertIn(TABLE, t)

    def test_plain_draft_same_prompt(self):
        """마크다운이 없으면 프롬프트와 흐름이 전과 같다."""
        run, warn, seen, _ = self._run(DRAFT)
        self.assertFalse(json.loads((run / "state.json").read_text(encoding="utf-8"))["markup"])
        self.assertNotIn(V.MARKUP_KEEP, seen["rewrite"])
        self.assertFalse(any("제목·목록" in w for w in warn))

    def test_bare_heading_is_structure(self):
        self.assertTrue(V.has_markup("고쳐 쓰는 동네\n\n" + DRAFT))
        self.assertFalse(V.has_markup(DRAFT))
        self.assertFalse(V.has_markup("부호를 안 쓰는 글이다\n\n" + DRAFT.replace(".", "")))

    def test_long_draft_warned(self):
        ps = [p.replace("모임", f"모임{k}") for k in range(8) for p in DRAFT.strip().split("\n\n")]
        f = self.d / "long.md"
        f.write_text("\n\n".join(ps) + "\n", encoding="utf-8")
        _, warn = V.start(f, EX, self.d / "r4")
        self.assertTrue(any("나눠 넣기를" in w for w in warn))

    def test_docx_draft(self):
        f = self.d / "초안.docx"
        f.write_bytes(docx("".join(wp(p) for p in DRAFT.strip().split("\n\n"))))
        run, _ = V.start(f, EX, self.d / "r2")
        self.assertEqual((run / "input" / "draft.md").read_text(encoding="utf-8"), DRAFT.strip() + "\n")
        g = self.d / "글.hwp"
        g.write_bytes(b"\xd0\xcf\x11\xe0" + b"\0" * 600)
        with self.assertRaisesRegex(V.InputError, "글.hwp: 옛 한글"):
            V.start(f, [EX[0], EX[1], g], self.d / "r3")


if __name__ == "__main__":
    unittest.main()
