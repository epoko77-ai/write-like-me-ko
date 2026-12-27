"""워드(.docx)·한글(.hwpx) 파일에서 본문 글자만 읽는다. LLM 0콜, 표준 라이브러리만.

- 둘 다 zip 안의 XML이다. 문단은 빈 줄로 나누고, 표는 `| 칸 | 칸 |` 줄로, 워드의 제목 문단은 `# `, 목록 문단은 `- ` 줄로 옮긴다
  (제목·표·목록 줄은 문체를 재지 않고 글자 그대로 둔다).
- 머리말·꼬리말·각주·메모·지운 글(변경 내용 추적)은 읽지 않는다.
- 옛 한글(.hwp)·옛 워드(.doc)·PDF·RTF는 읽지 못한다. 무엇을 하면 되는지 알려 준다.
"""
from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile

MAX_XML = 64 * 1024 * 1024  # 풀었을 때 이보다 크면 읽지 않는다


class DocError(ValueError):
    """사용자에게 그대로 보여 줄 까닭."""


def _name(e) -> str:
    return e.tag.rsplit("}", 1)[-1] if isinstance(e.tag, str) else ""


def _read(z: zipfile.ZipFile, name: str) -> ET.Element:
    if z.getinfo(name).file_size > MAX_XML:
        raise DocError("파일이 너무 큽니다. 본문만 텍스트(.txt)로 저장해 넣어 주세요.")
    return ET.fromstring(z.read(name))


# 본문이 아닌 가지: 지운 글, 대체 표시(같은 글이 두 번 나온다), 각주·머리말, 글상자 안 메모
_SKIP = {"del", "moveFrom", "Fallback", "instrText", "footNote", "endNote", "header", "footer", "hiddenComment", "rPr", "pPr"}


BREAK = "\0"  # 글자처럼 놓인 표의 자리. 앞뒤 글을 여기서 나눈다


def _as_char(t) -> bool:
    """한글: 표가 글자처럼 놓였는가(문장 사이에 낀 표). 떠 있는 표는 문단 뒤로 보낸다."""
    pos = next((c for c in t if _name(c) == "pos"), None)
    return pos is not None and pos.attrib.get("treatAsChar") == "1"


def _inline(p, para: str, table: str, extra: list[str], inner: list[str] | None = None) -> str:
    """문단 하나의 글자. 안에 든 표와 글상자 문단은 extra에 따로 모은다. inner를 주면 글자처럼 놓인 표는 거기에 모으고 자리를 표시한다."""
    out: list[str] = []

    def walk(e):
        for c in e:
            n = _name(c)
            if n in _SKIP:
                continue
            if n == table:
                rows = _table(c, para, table)
                if inner is not None and rows and _as_char(c):
                    out.append(BREAK)
                    inner.extend(rows)
                else:
                    extra.extend(rows)
            elif n == para:
                extra.extend(_para(c, para, table))
            elif n == "t":
                out.append(c.text or "")
                for g in c:  # 한글: 글자 안에 탭·줄바꿈 표시가 끼어 있다
                    out.append("\n" if _name(g) == "lineBreak" else "\t" if _name(g) == "tab" else "")
                    out.append(g.tail or "")
            elif n in ("br", "cr", "lineBreak"):
                out.append("\n")
            elif n == "tab" and _name(e) == "r":
                out.append("\t")
            else:
                walk(c)

    walk(p)
    return "".join(out)


def _val(e) -> str:
    return next((v for k, v in e.attrib.items() if k.endswith("val")), "")


def _headings(z: zipfile.ZipFile) -> dict[str, int]:
    """워드 스타일 번호 → 제목 단계. 한글판 워드는 스타일 번호가 '1'이고 이름만 'heading 1'이다."""
    out = {}
    if "word/styles.xml" in z.namelist():
        for s in _read(z, "word/styles.xml"):
            sid = next((v for k, v in s.attrib.items() if k.endswith("styleId")), None)
            nm = next((_val(c).lower() for c in s if _name(c) == "name"), "")
            m = re.fullmatch(r"heading ([1-6])", nm)
            if sid and (m or nm == "title"):
                out[sid] = int(m.group(1)) if m else 1
    return out


def _level(p, heads: dict[str, int]) -> int:
    ppr = next((c for c in p if _name(c) == "pPr"), None)
    return next((heads.get(_val(c), 0) for c in ppr if _name(c) == "pStyle"), 0) if ppr is not None else 0


def _is_list(p) -> bool:
    ppr = next((c for c in p if _name(c) == "pPr"), None)
    num = next((c for c in ppr if _name(c) == "numPr"), None) if ppr is not None else None
    if num is None:
        return False
    return next((_val(c) for c in num if _name(c) == "numId"), "") != "0"


def _para(p, para: str, table: str, heads: dict[str, int] | None = None) -> list[str]:
    extra: list[str] = []
    inner: list[str] = []
    lv, item = _level(p, heads or {}), _is_list(p)
    out: list[str] = []
    for i, part in enumerate(_inline(p, para, table, extra, inner).split(BREAK)):
        if i:
            out.append(inner[i - 1])
        s = "\n".join(x.strip() for x in re.sub(r"[\t ]+", " ", part).split("\n") if x.strip())
        if s and (lv or item):  # 제목과 목록 한 항목은 한 줄로 둔다(줄이 나뉘면 둘째 줄이 줄글로 보인다)
            s = ("#" * lv if lv else "-") + " " + " ".join(s.split("\n"))
        if s:
            out.append(s)
    return out + extra


def _find(e, name: str) -> list:
    """감싼 것(콘텐츠 컨트롤 등)을 지나 가장 가까운 name들. 다른 표 안과 지운 글 안은 보지 않는다."""
    out = []
    for c in e:
        n = _name(c)
        if n == name:
            out.append(c)
        elif n not in _SKIP and n not in ("tbl", "tr", "tc"):
            out += _find(c, name)
    return out


def _gone(e, pr: str, marks: tuple[str, ...]) -> bool:
    """워드: 변경 내용 추적으로 지운 행이나 칸인가."""
    return any(_name(m) in marks for c in e if _name(c) == pr for m in c)


def _cell(tc, para: str, table: str) -> str:
    out: list[str] = []

    def walk(e):
        for c in e:
            n = _name(c)
            if n in _SKIP:
                continue
            if n == para:
                extra: list[str] = []
                out.append(_inline(c, para, table, extra))
                out.extend(x.replace("|", " ") for x in extra)  # 칸 안의 표와 글상자
            elif n == table:
                out.extend(x.replace("|", " ") for x in _table(c, para, table))
            else:
                walk(c)

    walk(tc)
    return " ".join(" ".join(out).split())


def _table(t, para: str, table: str) -> list[str]:
    rows = []
    for tr in _find(t, "tr"):
        if _gone(tr, "trPr", ("del",)):
            continue
        cells = [_cell(tc, para, table) for tc in _find(tr, "tc") if not _gone(tc, "tcPr", ("cellDel",))]
        if any(cells):
            rows.append("| " + " | ".join(cells) + " |")
    cap = [_cell(c, para, table) for c in t if _name(c) == "caption"]  # 한글: 표 제목. 표 바로 위에 둔다
    return ["\n".join([f"[{c}]" for c in cap if c] + rows)] if rows else [c for c in cap if c]


def _body(root, para: str, table: str, heads: dict[str, int] | None = None) -> list[str]:
    out: list[str] = []

    def walk(e):
        for c in e:
            n = _name(c)
            if n in _SKIP:
                continue
            if n == para:
                out.extend(_para(c, para, table, heads))
            elif n == table:
                out.extend(_table(c, para, table))
            else:
                walk(c)

    walk(root)
    return out


def _zip_text(raw: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            names = z.namelist()
            if "word/document.xml" in names:
                ps = _body(_read(z, "word/document.xml"), "p", "tbl", _headings(z))
            else:
                secs = sorted((n for n in names if re.fullmatch(r"Contents/section\d+\.xml", n)), key=lambda n: int(re.findall(r"\d+", n)[-1]))
                if not secs:
                    raise DocError("워드(.docx)나 한글(.hwpx) 글이 아닌 압축 파일입니다. 본문을 텍스트(.txt)나 마크다운(.md)으로 저장해 넣어 주세요.")
                ps = [p for n in secs for p in _body(_read(z, n), "p", "tbl")]
    except (zipfile.BadZipFile, ET.ParseError, KeyError, RuntimeError, NotImplementedError):
        raise DocError("파일이 깨졌거나 암호가 걸려 있어 읽지 못했습니다. 본문을 텍스트(.txt)로 저장해 넣어 주세요.") from None
    if not ps:
        raise DocError("파일에서 본문 글자를 찾지 못했습니다. 본문을 텍스트(.txt)로 저장해 넣어 주세요.")
    out = ps[0]
    for a, b in zip(ps, ps[1:]):  # 이어진 목록 항목은 붙여 쓴다
        out += ("\n" if a.startswith("- ") and b.startswith("- ") else "\n\n") + b
    return out + "\n"


def text_of(raw: bytes, name: str = "") -> str | None:
    """워드·한글(.hwpx) 파일이면 본문, 보통 글자 파일이면 None. 읽지 못하는 형식이면 DocError."""
    if raw.startswith(b"PK\x03\x04"):
        return _zip_text(raw)
    if raw.startswith(b"\xd0\xcf\x11\xe0") or raw.startswith(b"HWP Document File"):
        if name.lower().endswith(".doc"):
            raise DocError("옛 워드(.doc) 파일은 읽지 못합니다. 워드에서 .docx나 텍스트(.txt)로 다시 저장해 넣어 주세요.")
        raise DocError("옛 한글(.hwp) 파일은 읽지 못합니다. 한글에서 '다른 이름으로 저장'으로 .hwpx나 텍스트(.txt)를 골라 저장해 넣어 주세요.")
    if raw.startswith(b"%PDF"):
        raise DocError("PDF는 읽지 못합니다. 본문을 복사해 텍스트(.txt)나 마크다운(.md)으로 저장해 넣어 주세요.")
    if raw.startswith(b"{\\rtf"):
        raise DocError("RTF 파일은 읽지 못합니다. .docx나 텍스트(.txt)로 다시 저장해 넣어 주세요.")
    if b"\0" in raw[:4096] and raw[:2] not in (b"\xff\xfe", b"\xfe\xff"):
        raise DocError("글자 파일이 아닙니다. 본문을 텍스트(.txt)나 마크다운(.md)으로 저장해 넣어 주세요.")
    return None
