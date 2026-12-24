"""입력 정규화와 블록 분리. LLM 0콜, stdlib only.

- decode(): BOM → UTF-16 → UTF-8(strict) → CP949 순으로 판별한다.
- normalize(): CRLF 통일, NFC, 제로폭·특수공백을 정리한다(im-not-ai sanitize_text.py와 같은 목적).
- split_front_matter(): `---` YAML 비슷한 머리말을 떼어 dict로 돌려준다.
- blocks(): 문단을 prose / bullet / heading / heading_inferred / quote / table / code로 나눈다.
  heading_inferred: `#` 없이 한 줄로 선 소제목(신문 칼럼 웹 본문에 흔함). 산문 통계에서 뺀다.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍⁠﻿­"), None)
SPECIAL_SPACE_RE = re.compile(r"[  -   　]")

BULLET_RE = re.compile(
    r"^\s*(?:[-*•▪▶■◆◇□○●◎※]|\d+[.)]|[가-하][.)]|[①-⑳]|\(\d+\)|[ⅰ-ⅹⅠ-Ⅹ][.)])\s+"
)
# 무표지 소제목: 한 줄, 80자 이하, 문장 끝 부호가 없는 문단.
# 마침표를 습관적으로 빼는 글(구어 블로그 등)과 구별하려고 문서 단위로 판정한다.
# 80자를 넘는 산문 문단이 3개 이상이고 그중 90% 이상이 문장 부호로 끝날 때만 소제목으로 본다.
TERMINAL_RE = re.compile(r"[.?!…。:;]['\"’”」』)\]]*\s*$")
INFERRED_HEADING_MAX = 80


def _heading_candidate(lines: list[str]) -> bool:
    t = lines[0].strip() if len(lines) == 1 else ""
    return 0 < len(t) <= INFERRED_HEADING_MAX and not TERMINAL_RE.search(t)


def _writer_punctuates(out: list["Block"], cand: set[int]) -> bool:
    long_ = [b.text for i, b in enumerate(out) if b.kind == "prose" and i not in cand and len(b.text) > INFERRED_HEADING_MAX]
    return len(long_) >= 3 and sum(bool(TERMINAL_RE.search(t)) for t in long_) / len(long_) >= 0.9


CITATION_RE = re.compile(
    r"\((?:[A-Z][A-Za-z\-]+(?: et al\.)?|[가-힣]{2,4}(?: 외)?)(?:\s*(?:&|and|·|,)\s*(?:[A-Z][A-Za-z\-]+|[가-힣]{2,4}))*,?\s*(?:19|20)\d{2}[a-z]?(?:[;,]\s*[^)]{0,40})?\)"
    r"|\[\d+(?:\s*[,\-–]\s*\d+)*\]"
)


def decode(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8")
    if data.startswith(b"\xff\xfe"):
        return data[2:].decode("utf-16-le")
    if data.startswith(b"\xfe\xff"):
        return data[2:].decode("utf-16-be")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp949", errors="replace")


def normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.translate(ZERO_WIDTH)
    text = SPECIAL_SPACE_RE.sub(" ", text)
    return unicodedata.normalize("NFC", text)


def split_front_matter(text: str) -> tuple[dict, str]:
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end < 0:
        return {}, text
    meta = {}
    for line in text[4:end].splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"')
    return meta, text[end + 5 :]


@dataclass
class Block:
    kind: str  # prose | bullet | heading | heading_inferred | quote | table | code
    text: str


def blocks(text: str) -> list[Block]:
    out: list[Block] = []
    cand: set[int] = set()
    in_code = False
    code_buf: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        lines = [ln for ln in para.split("\n") if ln.strip()]
        if not lines:
            continue
        if lines[0].lstrip().startswith("```") or in_code:
            code_buf.extend(lines)
            fences = sum(ln.lstrip().startswith("```") for ln in lines)
            in_code = (in_code + fences) % 2 == 1
            if not in_code:
                out.append(Block("code", "\n".join(code_buf)))
                code_buf = []
            continue
        if all(ln.lstrip().startswith("|") for ln in lines):
            out.append(Block("table", "\n".join(lines)))
        elif lines[0].lstrip().startswith("#"):
            out.append(Block("heading", lines[0].lstrip("# ").strip()))
            rest = lines[1:]
            if rest:
                out.extend(blocks("\n".join(rest)))
        elif all(ln.lstrip().startswith(">") for ln in lines):
            out.append(Block("quote", " ".join(ln.lstrip("> ").strip() for ln in lines)))
        elif BULLET_RE.match(lines[0]):
            # 여러 줄 항목은 다음 기호가 나올 때까지 합친다
            item: list[str] = []
            for ln in lines:
                if BULLET_RE.match(ln) and item:
                    out.append(Block("bullet", " ".join(item)))
                    item = []
                item.append(BULLET_RE.sub("", ln, count=1).strip() if BULLET_RE.match(ln) else ln.strip())
            if item:
                out.append(Block("bullet", " ".join(item)))
        else:
            if _heading_candidate(lines):
                cand.add(len(out))
            out.append(Block("prose", " ".join(ln.strip() for ln in lines)))
    if cand and _writer_punctuates(out, cand):
        for i in cand:
            out[i] = Block("heading_inferred", out[i].text)
    return out


QUOTE_RE = re.compile(r"(“)([^“”\n]{1,3000})(”)|(\")([^\"\n]{1,3000})(\")")


def mask_quotes(text: str, token: str = "⟦Q⟧") -> tuple[str, int]:
    """직접 인용(큰따옴표) 안쪽만 토큰으로 가린다. 따옴표와 도입 틀('~라고 말했다')은 남긴다(설계 v3 §2.2 기준 1).

    안쪽 글은 남의 말이라 그 사람의 문체가 아니다. 어디에 무슨 말로 끌어오는지는 그 사람의 선택이므로 남긴다.
    작은따옴표(‘ ’)는 강조·속말에도 쓰여 남의 말이라 단정할 수 없으므로 가리지 않는다.
    """
    n = 0

    def rep(m: re.Match) -> str:
        nonlocal n
        n += 1
        o, c = (m.group(1), m.group(3)) if m.group(1) else (m.group(4), m.group(6))
        return o + token + c

    return QUOTE_RE.sub(rep, text), n


def mask_citations(text: str) -> tuple[str, int]:
    """본문 인용 괄호를 토큰으로 바꾼다. 괄호 부연 지표 오염 방지(설계 §4.2)."""
    n = 0

    def rep(_m: re.Match) -> str:
        nonlocal n
        n += 1
        return "⟦CIT⟧"

    return CITATION_RE.sub(rep, text), n
