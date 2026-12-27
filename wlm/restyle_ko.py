"""고쳐 쓰기 스킬 v0 파이프라인 — AI 초안을 그 사람 문체로(세 호스트 공통, 이 모듈은 LLM 0콜).

LLM 단계는 스킬을 실행하는 호스트 모델(Claude Code·Codex·Antigravity)이 맡는다. 이 모듈은 다음을 한다.
- 입력 준비: 정규화, 머리말 떼기, 예시 글의 연락처 가리기
- 단계별 프롬프트 발급, 출력 검사, 실행과 응답의 결속(해시)
- H7: 모델이 낸 '고칠 문장 목록'을 코드가 그 문장 자리만 갈아 끼운다
- 코드 표기 교정(`surface_ko`, 직접 인용 안은 건드리지 않음)과 확인 후보(`guard_ko`) 보고

단계(예비시험 1~10차 잠정 파이프라인, 설계 §6.6):
  1 rewrite  예시 + 초안 → 고쳐 쓰기                (A1_PROMPT)
  2 check    초안 대비 내용 점검                     (A1_CHECK)
  3 polish   예시와 견줘 한 번 더 다듬기             (A1R_PROMPT)
  4 find     뜻 바뀐 문장 목록(JSON), 검사기 힌트    (FIND)
  5 code     목록 갈아 끼우기 → 표기 교정 → 확인 후보 보고

프롬프트 네 개는 예비시험에서 시험한 글자 그대로다(tests/test_restyle_ko.py가 대조한다).
출력 승인·실패 처리는 예비시험보다 엄격하다(docs/skill-v0.md §3).
상태는 trace.json 한 번 쓰기로 바뀌므로, 어느 지점에서 중단해도 다시 next를 부르면 이어진다.

사용:
  python3 -m wlm.restyle_ko start --draft 초안.md --examples 글1.md 글2.md 글3.md [--dir 폴더] [--layout]
  python3 -m wlm.restyle_ko next 폴더        # 다음에 할 일을 알려 준다. 모든 단계가 끝나면 final.md를 만든다
  python3 -m wlm.restyle_ko status 폴더
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import unicodedata
from pathlib import Path

from . import docfile_ko
from . import guard_ko as GD
from . import ingest
from . import surface_ko as SK

VERSION = "wlm-restyle-ko 0.1.0"
MIN_EXAMPLES, MAX_EXAMPLES = 3, 5
MIN_DRAFT_CHARS = 200  # 초안 하한(공백 제외). 예비시험 초안은 1,000~1,800자 목표였다
MIN_HANGUL = 0.5  # 글자 가운데 한글 비율
MIN_LEN_RATIO = 0.5  # 단계 출력·최종본이 초안(공백 제외 글자 수)의 이 비율보다 짧으면 받지 않는다
MAX_INVALID = 2  # 단계마다 받지 않은 제출이 이만큼이면 멈춘다(4단계는 빈 목록으로 대신하고 표시한다)
MAX_ISSUE = 5  # 같은 단계를 이만큼 발급해도 출력이 없으면 멈춘다
MAX_REPORT_FLAGS = 20
SIM_MIN = 0.85  # 유사 일치 문턱(예비시험 H7과 같음)
MIN_OVERLAP = 0.2  # 글 단계 출력·최종본과 초안의 글자쌍 겹침 하한(연기 시험 실측 0.43~0.78, 남의 글 0.04)

# ───────────── 프롬프트(예비시험과 글자까지 같다) ─────────────

A1_PROMPT = """아래 [예시 글]은 모두 한 필자가 쓴 글이다. [초안]을 이 필자의 문체로 고쳐 써라.
- 내용은 그대로 둔다. 사실·수치·고유명사·직접 인용·주장·조건·양태(할 수 있다/해야 한다 등)·평가를 바꾸거나 더하거나 빼지 마라.
- 고친 글의 본문만 출력하라. 문단은 빈 줄로 나눠라.

{examples}

[초안]
{draft}
"""

A1_CHECK = """다음은 [초안]과 그것을 고쳐 쓴 [고친 글]이다. [고친 글]에서 초안과 내용이 달라지거나(사실·수치·고유명사·인용·주장·조건·양태·평가) 더해지거나 빠진 곳이 있으면 바로잡은 최종본을, 없으면 [고친 글]을 그대로 출력하라. 본문만 출력하라.

[초안]
{draft}

[고친 글]
{out}
"""

A1R_PROMPT = """아래 [예시 글]은 모두 한 필자가 쓴 글이다. [고친 글]은 [초안]을 이 필자의 문체로 고친 것이다.
[고친 글]을 예시 글과 견주어, 문체가 덜 닮은 곳을 더 닮게 다듬어라.
- 내용(사실·수치·고유명사·직접 인용·주장·조건·양태·평가)은 바꾸거나 더하거나 빼지 마라.
- 다듬은 글의 본문만 출력하라. 문단은 빈 줄로 나눠라.

{examples}

[초안]
{draft}

[고친 글]
{out}
"""

FIND = """다음은 [초안]과 그것을 한 필자의 문체로 고친 [고친 글]이다. [고친 글]에서 초안과 뜻이 달라진 곳을 모두 찾아라. 사실·수치·고유명사·직접 인용·주장·조건·범위·양태(확실성·의무·능력)·시점·전언 여부·평가가 바뀐 곳, 더해지거나 빠진 내용이다. [검사기 힌트]는 코드가 기계적으로 고른 의심 문장이다. 참고만 하라. 틀릴 수 있고 빠진 것도 있다.

오류마다 다음을 적어라.
- "고친 글 문장": 고친 글의 해당 문장을 **글자 그대로** 옮긴다(한 문장 또는 이어진 두 문장).
- "바른 문장": 그 문장의 문체는 살리되 초안의 뜻대로 고친 문장이다.
- 빠진 내용: "고친 글 문장"에 그 내용이 들어갈 자리 바로 앞 문장을 쓰고, "바른 문장"에 그 앞 문장과 빠진 내용을 함께 쓴다.
- 더해진 내용: 문장 전체가 더해진 것이면 "바른 문장"을 빈 문자열로 쓴다. 일부만 더해졌으면 그 부분을 지운 문장을 쓴다.

뜻이 같은 표현 차이, 문단 나누기, 문체·어조 차이는 오류가 아니다. 고칠 곳이 없으면 빈 목록을 내라.

**JSON 하나만** 출력하라. 형식: {{"고침": [{{"고친 글 문장": "...", "바른 문장": "...", "이유": "..."}}]}}

[초안]
{draft}

[고친 글]
{out}

[검사기 힌트]
{hints}
"""

JSON_RETRY = "\n\n[다시] JSON 하나만 출력하라."

# (단계, 프롬프트 파일 이름 바탕, 출력 파일 이름 바탕, 사람이 읽을 이름). 시도 n≥2는 '<바탕>.try<n><확장자>'다.
STEPS = (
    ("rewrite", "1-rewrite.prompt.txt", "1-rewrite.md", "고쳐 쓰기"),
    ("check", "2-check.prompt.txt", "2-check.md", "내용 점검"),
    ("polish", "3-polish.prompt.txt", "3-polish.md", "다듬기"),
    ("find", "4-find.prompt.txt", "4-find.json", "뜻 점검(고칠 문장 목록)"),
)
PREV = {"check": "rewrite", "polish": "check", "find": "polish"}
DONE_FILES = ("5-h7.md", "final.md", "report.json", "report.md", "state.json", "trace.json")
FALLBACK = "fallback"

# 예비시험 정규식에서 고쳤다: 전화번호 뒤에 조사가 붙어도 잡고(\b 대신 숫자 경계), 점·공백 구분과 구분 없는 휴대전화도 잡는다.
CONTACT = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
                     r"|(?<!\d)0\d{1,2}[-. ]\d{3,4}[-. ]\d{4}(?!\d)|(?<!\d)01[016789]\d{7,8}(?!\d)")


class InputError(ValueError):
    """입력이 v0 조건을 벗어났거나, 실행 폴더의 상태가 맞지 않는다. 사용자에게 그대로 전한다."""


# ───────────── 공통 도구 ─────────────

def strip_fence(t: str) -> str:
    t = t.strip()
    m = re.match(r"^```(?:json|markdown|text)?\s*\n(.*?)\n```\s*$", t, re.S)
    return m.group(1).strip() if m else t


def parse_json(t: str):
    t = strip_fence(t)
    m = re.search(r"\{.*\}", t, re.S)
    return json.loads(m.group(0)) if m else None


def mask_contacts(t: str) -> str:
    return CONTACT.sub("[연락처]", t)


def examples_block(exs: list[str]) -> str:
    return "\n\n".join(f"[예시 글 {i + 1}]\n{t.strip()}" for i, t in enumerate(exs))


def hints_text(flags: list[dict]) -> str:
    out = []
    for k, f in enumerate(flags, 1):
        out.append(f"[{k}] 이유: {', '.join(f['reasons'])}\n  초안 문장: {f['draft'] or '(초안 문장 없음)'}\n  고친 문장: {f['out'] or '(고친 문장 없음)'}")
    return "\n".join(out)


def _sha(t: str) -> str:
    return hashlib.sha256(t.encode("utf-8")).hexdigest()[:16]


def _n(s: str) -> str:
    return re.sub(r"\s+", "", s)


def hangul_ratio(t: str) -> float:
    letters = [c for c in t if c.isalpha()]
    return sum(1 for c in letters if "가" <= c <= "힣") / len(letters) if letters else 0.0


_BLANKS = set("\u3164\u115f\u1160\uffa0\u2800\u180e")  # 화면에서 빈칸으로 보이는 채움 글자


def visible(s: str) -> str:
    """공백과 보이지 않는 서식 글자(U+200B 등, 유니코드 Cf)를 뺀 글자."""
    return "".join(c for c in s if not c.isspace() and unicodedata.category(c) != "Cf" and c not in _BLANKS)


def _ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def overlap(a: str, b: str) -> float:
    """글자쌍 겹침(Dice). 연기 시험의 고쳐 쓰기는 초안과 0.43~0.78, 남의 글은 0.04였다."""
    return GD._sim(GD._bg(a), GD._bg(b))


_FM_KEY = re.compile(r"^([A-Za-z_][\w-]*)\s*:")
_FM_KNOWN = {"title", "subtitle", "date", "updated", "published", "author", "authors", "tags", "tag", "categories", "category",
             "description", "summary", "excerpt", "layout", "slug", "permalink", "draft", "lang", "language", "keywords",
             "series", "image", "cover", "toc"}
_FM_LINE = re.compile(r"^(?:[A-Za-z_][\w-]*\s*:|\s+\S|-\s)")


def strip_front_matter(t: str) -> str:
    """맨 앞 '---' 블록을 뗀다. 첫 줄이 '키:' 꼴이고, 모든 줄이 YAML 꼴(키: 값, 들여쓴 줄, '- ' 목록)이고,
    모든 키가 알려진 머리말 키(title·date·tags 등)일 때만이다. 'Q: …/A: …' 같은 본문을 떼지 않기 위해서다."""
    if not t.startswith("---\n"):
        return t
    end = t.find("\n---\n", 3)
    if end < 0:
        return t
    lines = [x for x in t[4:end].splitlines() if x.strip()]
    keys = [m.group(1).lower() for x in lines if (m := _FM_KEY.match(x))]
    if lines and _FM_KEY.match(lines[0]) and all(_FM_LINE.match(x) for x in lines) and set(keys) <= _FM_KNOWN:
        return t[end + 5:]
    return t


def load_text(path: Path) -> str:
    try:
        raw = path.read_bytes()
    except OSError as e:
        raise InputError(f"파일을 읽지 못했습니다: {path} ({e.strerror or e})") from None
    try:
        doc = docfile_ko.text_of(raw, path.name)
    except docfile_ko.DocError as e:
        raise InputError(f"{path.name}: {e}") from None
    return strip_front_matter(ingest.normalize(doc if doc is not None else ingest.decode(raw))).strip() + "\n"


def units(text: str) -> list[tuple[int, int, int]]:
    """갈아 끼우기 단위 (시작, 끝, 문장 번호). `guard_ko.sentences`의 문장을 다시 줄바꿈에서 나눈다(제목 줄이 다음 문장에 붙지 않게)."""
    out, cur = [], 0
    for k, s in enumerate(GD.sentences(text)):
        i = text.find(s, cur)
        if i < 0:  # 나누기 규칙상 생기지 않는다
            raise RuntimeError("문장 자리를 찾지 못했다")
        cur = i + len(s)
        for m in re.finditer(r"[^\n]+", s):
            if m.group(0).strip():
                a = i + m.start() + len(m.group(0)) - len(m.group(0).lstrip())
                out.append((a, i + m.start() + len(m.group(0).rstrip()), k))
    return out


def unit_spans(text: str) -> list[tuple[int, int]]:
    return [(s, e) for s, e, _ in units(text)]


# ───────────── H7: 목록 갈아 끼우기 ─────────────

def _digits(s: str) -> list[str]:
    return re.findall(r"\d+", s.replace(",", ""))


def locate(O: list[str], target: str, sid: list[int] | None = None) -> tuple[list[int] | None, str]:
    """단위 목록 O(문장 번호 sid)에서 target을 찾는다. 반환: (자리, 사유).

    - 정확 일치(공백 무시)는 문장 셋 안에 드는 이어진 단위에서 찾는다(예비시험은 문장 1~3개). 한 곳이면 그 자리,
      두 곳 이상이면 '모호'다.
    - 정확 일치가 없으면 유사도 0.85 이상인 자리를 찾는다(target이 한두 문장일 때만). 숫자가 순서까지 같고,
      길이가 0.8~1.25배여야 한다. 고른 자리 옆 단위(같은 문장)에 target의 나머지 글자쌍이 있으면 자리를 넓힌 뒤 다시 잰다
      (줄바꿈된 문장의 뒷줄만 바꿔 앞말이 겹치는 일을 막는다). 겹치지 않는 다른 후보나 같은 점수의 다른 후보가 있으면 '모호'다.
    """
    sid = sid if sid is not None else list(range(len(O)))
    t = _n(target)
    joined = lambda idx: " ".join(O[i] for i in idx)  # noqa: E731
    exact = [list(range(i, j + 1)) for i in range(len(O)) for j in range(i, len(O))
             if sid[j] - sid[i] < 3 and _n(joined(range(i, j + 1))) == t]
    if len(exact) == 1:
        return exact[0], "exact"
    if len(exact) > 1:
        return None, "ambiguous"
    ts = len(GD.sentences(target.strip() + "\n"))
    if ts not in (1, 2):
        return None, "missed"
    bt, dt = GD._bg(target), _digits(target)

    def grow(idx: list[int]) -> list[int]:
        while True:
            left = bt - GD._bg(joined(idx))
            nb = [k for k in (idx[0] - 1, idx[-1] + 1) if 0 <= k < len(O) and sid[k] in (sid[idx[0]], sid[idx[-1]])]
            add = [k for k in nb if (b := GD._bg(O[k])) and len(b & left) >= max(1, len(b) / 2)]
            if not add:
                return idx
            idx = sorted(set(idx) | set(add))

    cands = []
    for w in (1, 2):
        for i in range(len(O) - w + 1):
            idx = grow(list(range(i, i + w)))
            if sid[idx[-1]] - sid[idx[0]] + 1 > ts:
                continue
            txt = joined(idx)
            sc = GD._sim(bt, GD._bg(txt))
            if sc >= SIM_MIN and _digits(txt) == dt and 0.8 <= len(_n(txt)) / max(1, len(t)) <= 1.25:
                cands.append((sc, idx))
    uniq = {}
    for sc, idx in cands:
        uniq[tuple(idx)] = max(sc, uniq.get(tuple(idx), 0))
    cands = sorted(((sc, list(k)) for k, sc in uniq.items()), key=lambda x: -x[0])
    if not cands:
        return None, "missed"
    top, best = cands[0]
    if any(not set(best) & set(idx) or (sc == top and idx != best) for sc, idx in cands[1:]):
        return None, "ambiguous"
    return best, "fuzzy"


def _delete_span(text: str, s: int, e: int) -> str:
    """[s, e)를 지운다. 같은 줄의 뒤 공백을 함께 지우고, 줄 끝이면 앞 공백도 지운다.
    지울 구간이 한 줄을 통째로 차지하면 그 줄을 지운다(목록 항목 사이에 빈 줄이 생기지 않게).
    문단이 통째로 비면 빈 줄 하나만 남기고, 글머리·글끝의 남는 줄바꿈을 정리한다."""
    while e < len(text) and text[e] in " \t":
        e += 1
    if e >= len(text) or text[e] == "\n":
        while s > 0 and text[s - 1] in " \t":
            s -= 1
        if (s == 0 or text[s - 1] == "\n") and e < len(text):
            e += 1
    t = text[:s] + text[e:]
    a, b = s, s
    while a > 0 and t[a - 1] == "\n":
        a -= 1
    while b < len(t) and t[b] == "\n":
        b += 1
    if b - a > 2 or a == 0 or b == len(t):
        keep = "" if a == 0 else ("\n" if b == len(t) else ("\n\n" if b - a >= 2 else t[a:b]))
        t = t[:a] + keep + t[b:]
    return t


def apply_fixes(out: str, items: list[dict]) -> tuple[str, dict]:
    """반환: (고친 글, 기록). 고른 단위 밖의 글자(공백·줄바꿈 포함)는 그대로 둔다.

    - 찾지 못한 항목·모호한 항목·앞 항목과 겹치는 항목은 건너뛴다.
    - 바른 문장이 고친 글 문장과 같으면(공백 접어서 비교) 손대지 않는다(예비시험 splice와 같음). 띄어쓰기만 다르면 바꾼다.
    - 여러 단위에 걸치면 첫 단위 자리에 바른 문장을 넣고 나머지 단위는 지운다(예비시험 splice와 같음).
    """
    us = units(out)
    spans, sid = [(s, e) for s, e, _ in us], [k for *_, k in us]
    O = [out[s:e] for s, e in spans]
    chosen, used = [], set()
    log = {"items": len(items), "applied": 0, "missed": 0, "ambiguous": 0, "overlap": 0, "changed": 0}
    for it in items:
        src, dst = it["고친 글 문장"], it["바른 문장"]
        idx, why = locate(O, src, sid)
        if idx is None:
            log["ambiguous" if why == "ambiguous" else "missed"] += 1
            continue
        if used & set(idx):
            log["overlap"] += 1
            continue
        used |= set(idx)
        log["applied"] += 1
        if _ws(dst) == _ws(" ".join(O[i] for i in idx)):
            continue
        log["changed"] += 1
        chosen.append((*spans[idx[0]], dst))
        chosen += [(*spans[i], "") for i in idx[1:]]
    t = out
    for s, e, dst in sorted(chosen, reverse=True):
        t = _delete_span(t, s, e) if not visible(dst) else t[:s] + dst.strip() + t[e:]
    return t, log


# ───────────── 표기 교정(직접 인용 보호, 공백 보존) ─────────────

_QSPAN = re.compile(r"“[^”]*”|‘[^’]*’|「[^」]*」|『[^』]*』|\"[^\"]*\"|'[^'\n]*'")
_PRIV = re.compile(r"[\ue000-\ue003]")
_LAT = re.compile(r"[A-Za-z]")


def _apostrophes(t: str) -> set[int] | None:
    """인용 부호가 아닌 작은따옴표 자리. 판별할 수 없으면 None.

    - 영어 낱말 사이(It's)는 아포스트로피다.
    - 영어 글자 뒤 + 공백·문장부호·끝(students')은 소유격 후보다. 후보를 빼야 짝이 맞으면 뺀다.
    - 곧은 작은따옴표는 줄마다, 굽은 ‘ ’는 글 전체에서 짝을 맞춘다. 어느 쪽으로도 짝이 안 맞으면 None.
    """
    def kind(i):
        l = i > 0 and bool(_LAT.match(t[i - 1]))
        r = i + 1 < len(t) and bool(_LAT.match(t[i + 1]))
        if l and r:
            return "apos"
        if l and (i + 1 == len(t) or t[i + 1].isspace() or t[i + 1] in ".,;:!?)"):
            return "poss"
        return "q"

    apos = set()
    lines, off = t.split("\n"), 0
    for line in lines:
        ps = [off + i for i, c in enumerate(line) if c == "'"]
        off += len(line) + 1
        k = {i: kind(i) for i in ps}
        apos |= {i for i in ps if k[i] == "apos"}
        q = [i for i in ps if k[i] == "q"]
        poss = [i for i in ps if k[i] == "poss"]
        if len(q) % 2 == 0:
            apos |= set(poss)
        elif (len(q) + len(poss)) % 2 != 0:
            return None
    closes = [i for i, c in enumerate(t) if c == "’"]
    k = {i: kind(i) for i in closes}
    apos_c = {i for i in closes if k[i] == "apos"}
    poss_c = {i for i in closes if k[i] == "poss"}
    opens = t.count("‘")
    if len(closes) - len(apos_c) - len(poss_c) == opens:
        apos_c |= poss_c
    elif len(closes) - len(apos_c) != opens:
        return None
    return apos | apos_c


def _protect(t: str) -> tuple[str | None, list[str]]:
    """직접 인용 안쪽을 표식으로 가린다. 따옴표 짝이 맞지 않거나 표식 글자가 이미 있으면 (None, [])."""
    if _PRIV.search(t):
        return None, []
    ap = _apostrophes(t)
    if ap is None:
        return None, []
    u = "".join(("\ue002" if c == "'" else "\ue003") if i in ap else c for i, c in enumerate(t))
    if (u.count('"') % 2 or u.count("“") != u.count("”") or u.count("‘") != u.count("’")
            or u.count("「") != u.count("」") or u.count("『") != u.count("』")):
        return None, []
    inner = []

    def sub(m):
        inner.append(m.group(0)[1:-1])
        return m.group(0)[0] + f"\ue000{len(inner) - 1}\ue001" + m.group(0)[-1]
    return _QSPAN.sub(sub, u), inner


def _restore(t: str, inner: list[str]) -> str | None:
    toks = re.findall(r"(\d+)", t)
    if sorted(map(int, toks)) != list(range(len(inner))):
        return None
    t = re.sub(r"(\d+)", lambda m: inner[int(m.group(1))], t)
    return t.replace("", "'").replace("", "’")


def _inner_quotes(t: str) -> list[str] | None:
    return _protect(t)[1] if _protect(t)[0] is not None else None


def surface(text: str, prof: dict, layout: bool) -> tuple[str, dict, str]:
    """반환: (고친 글, 습관별 바꾼 수, 상태). 상태는 "ok" / "none"(바꿀 것 없음) / 건너뛴 사유.

    - 직접 인용 안쪽은 가려 두고 고친다. 따옴표 짝이 맞지 않으면 표기 교정을 하지 않는다.
    - layout=False면 고친 문장을 원래 글의 문장 자리에 하나씩 되돌려 끼워, 문장 밖의 공백·줄바꿈을 보존한다.
      문장 수가 달라지면 하지 않는다.
    - 끝나고 인용 안쪽이 글자까지 같은지, 표기 차이를 지우면 같은 글인지(`same_content`) 다시 본다.
    """
    p, inner = _protect(text)
    if p is None:
        return text, {}, "따옴표 짝이 맞지 않거나 표식 글자가 있어 건너뜀"
    q, log = SK.apply(p, prof, layout=layout)
    if not log:
        return text, {}, "none"
    if not layout:
        a = GD.sentences(q)
        b = _sent_spans(p)
        if len(a) != len(b):
            return text, {}, "문장 수가 달라져 되돌림"
        for (s, e), new in sorted(zip(b, a), reverse=True):
            p = p[:s] + new + p[e:]
        q = p
    out = _restore(q, inner)
    if out is None or _inner_quotes(out) != inner or not SK.same_content(text, out):
        return text, {}, "안전 검사에 걸려 되돌림"
    return out, log, "ok"


def _sent_spans(text: str) -> list[tuple[int, int]]:
    spans, cur = [], 0
    for s in GD.sentences(text):
        i = text.find(s, cur)
        spans.append((i, i + len(s)))
        cur = i + len(s)
    return spans


# ───────────── 실행 폴더 ─────────────

def _jread(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def _wtext(p: Path, t: str) -> None:
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(t, encoding="utf-8")
    tmp.replace(p)


def _jwrite(p: Path, o) -> None:
    _wtext(p, json.dumps(o, ensure_ascii=False, indent=1) + "\n")


def _attempt_name(base: str, k: int) -> str:
    if k <= 1:
        return base
    stem, dot, ext = base.partition(".")
    return f"{stem}.try{k}.{ext}"


def start(draft: Path, examples: list[Path], run: Path | None = None, layout: bool = False,
          host_model: str | None = None, delegation: str | None = None) -> Path:
    if not MIN_EXAMPLES <= len(examples) <= MAX_EXAMPLES:
        raise InputError(f"예시 글은 {MIN_EXAMPLES}~{MAX_EXAMPLES}편이어야 합니다(받은 수: {len(examples)}). "
                         f"5편이 넘으면 초안과 가장 비슷한 장르의 글 5편을 골라 주세요.")
    dr = load_text(draft)
    raw = [load_text(p) for p in examples]
    exs = [mask_contacts(e) for e in raw]
    for form in (raw, exs):
        if len({_n(e) for e in form}) < len(form):
            raise InputError("같은 글이 두 번 들어왔습니다. 서로 다른 글을 넣어 주세요.")
    if any(_n(e) in (_n(dr), _n(mask_contacts(dr))) for e in raw + exs):
        raise InputError("초안과 같은 글이 예시에 들어 있습니다.")
    if len(_n(dr)) < MIN_DRAFT_CHARS:
        raise InputError(f"초안이 너무 짧습니다({len(_n(dr))}자, 공백 제외). v0은 {MIN_DRAFT_CHARS}자 이상인 글만 다룹니다.")
    for name, t in [("초안", dr)] + [(f"예시 {i + 1}", e) for i, e in enumerate(raw)]:
        if hangul_ratio(t) < MIN_HANGUL:
            raise InputError(f"{name}이(가) 한국어 글이 아닌 것 같습니다. v0은 한국어(lang: ko)만 다룹니다.")
    if run is None:
        run = Path.cwd() / "_wlm" / time.strftime("%Y%m%d-%H%M%S")
    run = run.resolve()
    run.parent.mkdir(parents=True, exist_ok=True)
    try:
        run.mkdir()  # 새 폴더만 쓴다(옛 출력이 섞이지 않게)
    except FileExistsError:
        raise InputError(f"실행 폴더가 이미 있습니다: {run}. 새 폴더를 지정하세요.") from None
    (run / "input").mkdir()
    (run / "input" / "draft.md").write_text(dr, encoding="utf-8")
    for i, e in enumerate(exs, 1):
        (run / "input" / f"example-{i}.md").write_text(e, encoding="utf-8")
    warn = []
    short = [i + 1 for i, e in enumerate(exs) if len(_n(e)) < 500]
    if short:
        warn.append(f"예시 {'·'.join(map(str, short))}번이 500자(공백 제외)보다 짧습니다. 문체 근거가 모자랄 수 있습니다.")
    if len(exs) > 3:
        warn.append("예비시험은 예시 3편 조건만 판정했습니다. 4~5편 조건은 아직 검증 전입니다.")
    _jwrite(run / "state.json", {
        "version": VERSION, "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "layout": layout,
        "host_model": host_model, "delegation": delegation,
        "n_examples": len(exs), "input_sha": {f.name: _sha(f.read_text(encoding="utf-8")) for f in sorted((run / "input").iterdir())},
        "prompt_sha": {s: _sha(p) for s, p in (("rewrite", A1_PROMPT), ("check", A1_CHECK), ("polish", A1R_PROMPT), ("find", FIND))},
        "warnings": warn,
    })
    _jwrite(run / "trace.json", {"_state_sha": _sha(_raw(run, "state.json"))})
    return run


def _inputs(run: Path) -> tuple[str, list[str]]:
    st_ = _jread(run / "state.json")
    dr = (run / "input" / "draft.md").read_text(encoding="utf-8")
    exs = [(run / "input" / f"example-{i}.md").read_text(encoding="utf-8") for i in range(1, st_["n_examples"] + 1)]
    return dr, exs


def _raw(run: Path, name: str) -> str | None:
    p = run / name
    return p.read_text(encoding="utf-8") if p.exists() else None


def _accepted_raw(run: Path, tr: dict, step: str) -> str:
    """받은 출력을 읽는다. 읽은 바로 그 글자가 받은 때의 해시와 같아야 한다(검증과 사용 사이에 바뀌는 틈을 막는다)."""
    t = tr[step]
    cur = _raw(run, t["accepted_file"])
    if cur is None or _sha(cur) != t["accepted"]:
        raise InputError(f"'{step}' 출력({t['accepted_file']})이 받은 뒤에 바뀌었습니다. 새 실행으로 다시 시작하세요.")
    return cur


def _accepted_text(run: Path, tr: dict, step: str) -> str:
    return strip_fence(_accepted_raw(run, tr, step))


def _prompt_for(run: Path, step: str, tr: dict) -> str:
    """발급문. 초안은 끝 공백을 떼고 넣는다(예비시험 초안은 끝 공백 없이 저장됐다)."""
    dr, exs = _inputs(run)
    dr = dr.strip()
    ex = examples_block(exs)
    prev = _accepted_text(run, tr, PREV[step]) if step in PREV else None
    if step == "rewrite":
        return A1_PROMPT.format(examples=ex, draft=dr)
    if step == "check":
        return A1_CHECK.format(draft=dr, out=prev)
    if step == "polish":
        return A1R_PROMPT.format(examples=ex, draft=dr, out=prev)
    flags = GD.check(dr, prev)["flags"]
    return FIND.format(draft=dr, out=prev, hints=hints_text(flags) if flags else "(없음)")


def _load_json(t: str):
    """출력에서 처음 나오는 JSON 값을 읽는다(예비시험처럼 앞뒤 말은 허용). 배열이면 그대로 돌려주어 형식 실패가 된다."""
    b = strip_fence(t)
    try:
        return json.loads(b)
    except ValueError:
        pass
    dec = json.JSONDecoder()
    for i, c in enumerate(b):
        if c in "{[":
            try:
                return dec.raw_decode(b, i)[0]
            except ValueError:
                continue
    raise ValueError("JSON 없음")


def find_items(t: str) -> tuple[list[dict] | None, str]:
    """4단계 출력 검사. 반환: (항목, 문제). 형식이 하나라도 어긋나면 항목 없이 문제를 돌려준다."""
    try:
        o = _load_json(t)
    except ValueError:
        return None, "JSON으로 읽히지 않습니다"
    if not isinstance(o, dict) or not isinstance(o.get("고침"), list):
        return None, '최상위가 {"고침": [...]} 꼴이 아닙니다'
    for k, x in enumerate(o["고침"], 1):
        if not isinstance(x, dict) or not isinstance(x.get("고친 글 문장"), str) or not isinstance(x.get("바른 문장"), str):
            return None, f'{k}번 항목에 "고친 글 문장"·"바른 문장" 문자열이 없습니다'
        if not visible(x["고친 글 문장"]):
            return None, f'{k}번 항목의 "고친 글 문장"이 비었습니다'
        if x["바른 문장"] and not visible(x["바른 문장"]):
            return None, f'{k}번 항목의 "바른 문장"이 공백·보이지 않는 글자뿐입니다. 지우려면 빈 문자열 ""을 쓰세요'
    return o["고침"], ""


def _check_text(t: str, draft: str) -> str:
    b = strip_fence(t)
    if not b.strip():
        return "출력이 비었습니다"
    if len(_n(b)) < MIN_LEN_RATIO * len(_n(draft)):
        return f"출력이 초안의 절반보다 짧습니다({len(_n(b))}자 대 {len(_n(draft))}자). 본문 전체를 쓰세요"
    if hangul_ratio(b) < MIN_HANGUL:
        return "한국어 본문이 아닙니다"
    if overlap(b, draft) < MIN_OVERLAP:
        return "초안과 거의 겹치지 않습니다. 초안을 고쳐 쓴 본문 전체를 쓰세요"
    return ""


def _trace(run: Path) -> dict:
    return _jread(run / "trace.json")


def verify(run: Path) -> dict:
    """입력·발급문·받은 출력이 기록과 같은지 본다. 다르면 InputError. 반환: trace."""
    if not (run / "state.json").exists() or not (run / "trace.json").exists():
        raise InputError(f"실행 폴더가 아닙니다: {run}")
    tr = _trace(run)
    if tr.get("_state_sha") != _sha(_raw(run, "state.json")):
        raise InputError("state.json이 시작한 뒤에 바뀌었습니다. 새 실행으로 다시 시작하세요.")
    st_ = _jread(run / "state.json")
    for name, h in st_["input_sha"].items():
        cur = _raw(run / "input", name)
        if cur is None or _sha(cur) != h:
            raise InputError(f"입력 파일 input/{name}이 바뀌었거나 없습니다. 새 실행으로 다시 시작하세요.")
    for step, _, _, label in STEPS:
        t = tr.get(step)
        if not t:
            break
        if t.get("failed"):
            if not (run / "failure.json").exists():
                _fail(run, step, t["failed"])  # 기록 직후 중단됐으면 실패 사유를 되살린다
            raise InputError(f"'{label}' 단계가 이미 실패로 끝났습니다({t['failed']}). 새 실행으로 다시 시작하세요.")
        for name, h in t.get("prompts", {}).items():
            pf = _raw(run, name)
            if pf is None or _sha(pf) != h:
                raise InputError(f"'{label}' 프롬프트 파일({name})이 발급 뒤에 바뀌었습니다. 새 실행으로 다시 시작하세요.")
        if not t.get("accepted"):
            break
        if t["accepted"] != FALLBACK:
            _accepted_raw(run, tr, step)
        if _sha(_prompt_for(run, step, tr)) != t["prompt"]:
            raise InputError(f"'{label}' 단계의 입력이 바뀌었습니다. 새 실행으로 다시 시작하세요.")
    return tr


def next_action(run: Path) -> dict:
    """다음에 할 일. {"step", "label", "prompt", "output", "note"} 또는 {"step": "done", ...}.

    결속 규칙:
    - 시도마다 프롬프트 파일과 출력 파일이 따로 있다. 지금 시도의 출력 파일만 본다.
    - 발급한 프롬프트 파일과 받은 출력의 해시를 기록하고, 바뀌면 멈춘다.
    - 상태는 trace.json 한 번 쓰기로 바뀐다(중단해도 반쯤 바뀐 상태가 남지 않는다). 받지 않은 제출은 제자리에 남긴다.
    """
    run = run.resolve()
    tr = verify(run)
    if (run / "done.json").exists() and not all(tr.get(s, {}).get("accepted") for s, *_ in STEPS):
        raise InputError("끝나지 않은 실행에 완료 기록(done.json)이 있습니다. 새 실행으로 다시 시작하세요.")
    dr, _ = _inputs(run)
    for step, pf, of, label in STEPS:
        t = tr.setdefault(step, {"issued": 0, "attempt": 1, "invalid": []})
        if t.get("accepted"):
            continue
        prompt = _prompt_for(run, step, tr)
        if t["issued"] and t["prompt"] != _sha(prompt):
            raise InputError(f"'{label}' 프롬프트를 발급한 뒤 입력이 바뀌었습니다. 새 실행으로 다시 시작하세요.")
        out_name = _attempt_name(of, t["attempt"])
        if not t["issued"] and (run / out_name).exists():
            raise InputError(f"발급하지 않은 시도의 출력({out_name})이 있습니다. 새 실행으로 다시 시작하세요.")
        cur = _raw(run, out_name) if t["issued"] else None
        note = ""
        if cur is not None:
            why = (find_items(cur)[1] or "") if step == "find" else _check_text(cur, dr)
            if not why:
                t["accepted"], t["accepted_file"] = _sha(cur), out_name
                _jwrite(run / "trace.json", tr)
                continue
            t["invalid"].append({"attempt": t["attempt"], "file": out_name, "sha": _sha(cur), "why": why})
            if len(t["invalid"]) >= MAX_INVALID:
                if step == "find":
                    t["accepted"] = FALLBACK  # 실패 대체 여부는 이 값 하나로만 판단한다
                    _jwrite(run / "trace.json", tr)
                    continue
                t["failed"] = why
                _jwrite(run / "trace.json", tr)
                _fail(run, step, why)
                raise InputError(f"'{label}' 출력이 {MAX_INVALID}번 조건에 맞지 않았습니다({why}). 멈춥니다. 새 실행으로 다시 시작하세요.")
            t["attempt"] += 1
            t["issued"] = 0  # 새 시도는 새로 발급한다(발급 상한은 시도마다 센다)
            out_name = _attempt_name(of, t["attempt"])
            if (run / out_name).exists():
                raise InputError(f"발급하지 않은 시도의 출력({out_name})이 있습니다. 새 실행으로 다시 시작하세요.")
            note = f"앞 출력을 받지 않았습니다: {why}. 프롬프트를 다시 따르고, 새 OUTPUT 경로에 쓰세요."
        if t["issued"] >= MAX_ISSUE:
            t["failed"] = f"{MAX_ISSUE}번 발급했지만 출력이 없음"
            _jwrite(run / "trace.json", tr)
            _fail(run, step, t["failed"])
            raise InputError(f"'{label}' 단계를 {MAX_ISSUE}번 발급했지만 출력이 없습니다. 멈춥니다. 새 실행으로 다시 시작하세요.")
        body = prompt + (JSON_RETRY if step == "find" and t["attempt"] > 1 else "")
        pname = _attempt_name(pf, t["attempt"])
        _wtext(run / pname, body)
        t.setdefault("prompts", {})[pname] = _sha(body)
        t.update({"issued": t["issued"] + 1, "issued_total": t.get("issued_total", 0) + 1, "prompt": _sha(prompt),
                  "prompt_file": pname, "output": out_name})
        _jwrite(run / "trace.json", tr)
        return {"step": step, "label": label, "prompt": str(run / pname), "output": str(run / out_name), "note": note}
    if (run / "done.json").exists():
        done = _done_ok(run, tr)
        if not done:
            raise InputError("완료 기록(done.json)과 지금 파일이 다릅니다. 새 실행으로 다시 시작하세요.")
        return done
    return _finish(run)


def _fail(run: Path, stage: str, why: str) -> None:
    """실행이 끝나지 못한 사유를 남긴다(본시험 집계용: 단계 실패·최종본 검사 실패를 구분)."""
    _jwrite(run / "failure.json", {"stage": stage, "why": why, "time": time.strftime("%Y-%m-%dT%H:%M:%S")})


def _done_ok(run: Path, tr: dict) -> dict | None:
    """끝났는가: 네 단계가 모두 받았고, done.json이 필수 파일 전부의 해시를 담고, 지금 파일과 모두 같아야 한다.
    tr은 verify를 거친 기록이어야 한다."""
    if not all(tr.get(s, {}).get("accepted") for s, *_ in STEPS):
        return None
    p = run / "done.json"
    if not p.exists():
        return None
    try:
        d = _jread(p)["sha"]
    except (ValueError, KeyError, TypeError):
        return None
    if not isinstance(d, dict) or set(d) != set(DONE_FILES):
        return None
    for name in DONE_FILES:
        cur = _raw(run, name)
        if cur is None or _sha(cur) != d[name]:
            return None
    return {"step": "done", "final": str(run / "final.md"), "report": str(run / "report.md")}


def _finish(run: Path) -> dict:
    tr = verify(run)
    if not all(tr.get(s, {}).get("accepted") for s, *_ in STEPS):
        raise InputError("아직 끝나지 않은 단계가 있습니다. next를 실행하세요.")
    st_ = _jread(run / "state.json")
    dr, exs = _inputs(run)
    polished = _accepted_text(run, tr, "polish") + "\n"
    fallback = tr["find"]["accepted"] == FALLBACK
    items = [] if fallback else find_items(_accepted_raw(run, tr, "find"))[0]
    h, log = apply_fixes(polished, items)
    final, slog, sstate = surface(h, SK.profile(exs), st_["layout"])
    for why in (f"초안의 절반보다 짧습니다({len(_n(final))}자 대 {len(_n(dr))}자)" if len(_n(final)) < MIN_LEN_RATIO * len(_n(dr)) else "",
                "초안과 거의 겹치지 않습니다" if overlap(final, dr) < MIN_OVERLAP else ""):
        if why:
            _fail(run, "finish", why)
            raise InputError(f"최종본이 {why}. 뜻 점검 목록(4-find)이 문장을 많이 지웠는지 확인하고 새 실행으로 다시 하세요.")
    chk = GD.check(dr.strip(), final)
    rep = {
        "version": VERSION, "layout": st_["layout"], "host_model": st_.get("host_model"), "delegation": st_.get("delegation"),
        "h7": log, "find_fallback": fallback,
        "attempts": {s: {"attempts": tr[s]["attempt"], "issues": tr[s].get("issued_total", 0),
                         "invalid": [x["why"] for x in tr[s]["invalid"]]} for s, *_ in STEPS},
        "surface": slog, "surface_state": sstate,
        "flags": len(chk["flags"]), "doc_diff": chk["doc"],
        "chars": {"draft": len(_n(dr)), "final": len(_n(final))},
        "warnings": st_.get("warnings", []),
    }
    (run / "done.json").unlink(missing_ok=True)
    _wtext(run / "5-h7.md", h)
    _wtext(run / "final.md", final)
    _jwrite(run / "report.json", rep)
    _wtext(run / "report.md", report_md(rep, chk))
    _jwrite(run / "done.json", {"sha": {n: _sha(_raw(run, n)) for n in DONE_FILES}})
    return {"step": "done", "final": str(run / "final.md"), "report": str(run / "report.md")}


def report_md(rep: dict, chk: dict) -> str:
    L = [f"# 고쳐 쓰기 보고 ({rep['version']})", ""]
    if rep["find_fallback"]:
        L.append("- **뜻 점검 실패:** 모델 출력이 두 번 형식에 맞지 않아 뜻 점검 목록 없이 진행했다. 아래 확인 후보를 꼭 보라.")
    h = rep["h7"]
    skip = h["missed"] + h["ambiguous"] + h["overlap"]
    L.append(f"- 뜻 점검: 모델이 고칠 문장 {h['items']}개를 냈고, {h['changed']}개를 갈아 끼웠다."
             + (f" 건너뛴 문장 {skip}개(못 찾음 {h['missed']}, 모호 {h['ambiguous']}, 겹침 {h['overlap']})." if skip else ""))
    for s, a in rep["attempts"].items():
        if a["invalid"]:
            L.append(f"- 받지 않은 제출({s}): " + "; ".join(a["invalid"]))
    if rep["surface"]:
        L.append("- 코드 표기 교정: " + ", ".join(f"{k} {v}곳" for k, v in rep["surface"].items()) + " (직접 인용 안은 손대지 않았다)")
    else:
        L.append("- 코드 표기 교정: " + ("바꾼 곳 없음" if rep["surface_state"] in ("none", "ok") else f"하지 않음({rep['surface_state']})"))
    L.append(f"- 문단 재배열: {'켬' if rep['layout'] else '끔(기본값)'}")
    L.append(f"- 글자 수(공백 제외): 초안 {rep['chars']['draft']} → 최종 {rep['chars']['final']}")
    for w in rep["warnings"]:
        L.append(f"- 주의: {w}")
    L += ["", "## 확인 후보", "",
          "코드 검사기가 초안과 최종본을 문장 묶음으로 맞대 고른 곳이다. 기계적 검사라 뜻이 같아도 고를 수 있고(숫자를 한글로 풀어 쓴 경우 등), "
          "놓치는 곳도 많다(예비시험에서 중대 오류 표시의 약 48%만 잡았다).", ""]
    if rep["doc_diff"]:
        for k, v in rep["doc_diff"].items():
            L.append(f"- 글 전체 {k}: 빠짐 {v['빠짐'] or '없음'}, 생김 {v['생김'] or '없음'}")
        L.append("")
    if not chk["flags"]:
        L.append("고른 곳이 없다.")
    for k, f in enumerate(chk["flags"][:MAX_REPORT_FLAGS], 1):
        L += [f"{k}. {', '.join(f['reasons'])}", f"   - 초안: {f['draft'] or '(없음)'}", f"   - 최종: {f['out'] or '(없음)'}"]
    if len(chk["flags"]) > MAX_REPORT_FLAGS:
        L.append(f"… 외 {len(chk['flags']) - MAX_REPORT_FLAGS}곳(report.json에는 개수만 있다)")
    L.append("")
    return "\n".join(L)


def status(run: Path) -> dict:
    run = run.resolve()
    try:
        tr = verify(run)
        problem = ""
    except InputError as e:
        tr, problem = (_trace(run) if (run / "trace.json").exists() else {}), str(e)
    return {"run": str(run), "accepted": [s for s, *_ in STEPS if tr.get(s, {}).get("accepted")],
            "done": bool(not problem and _done_ok(run, tr)), "problem": problem,
            "failure": _jread(run / "failure.json") if (run / "failure.json").exists() else None}


# ───────────── CLI ─────────────

def _print_next(a: dict) -> None:
    if a["step"] == "done":
        print(f"DONE\n최종본: {a['final']}\n보고: {a['report']}")
        return
    print(f"STEP {a['step']} ({a['label']})")
    if a["note"]:
        print(f"NOTE {a['note']}")
    print(f"PROMPT {a['prompt']}")
    print(f"OUTPUT {a['output']}")
    print("PROMPT 파일을 읽고 그 지시대로 답을 만들어 OUTPUT 파일에 답만 저장한 뒤, 다시 next를 실행하세요.")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="wlm.restyle_ko", description="AI 초안을 그 사람 문체로 고쳐 쓰는 스킬 v0")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("--draft", required=True, type=Path)
    s.add_argument("--examples", required=True, nargs="+", type=Path)
    s.add_argument("--dir", type=Path)
    s.add_argument("--layout", action="store_true", help="코드 문단 재배열 v2를 켠다(기본 끔)")
    s.add_argument("--host-model", help="단계를 수행하는 모델 이름(기록용, 확인하지 않음)")
    s.add_argument("--delegation", choices=("subagent", "inline"), help="단계 실행 방식(기록용, 확인하지 않음)")
    for name in ("next", "status"):
        sub.add_parser(name).add_argument("run", type=Path)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "start":
            run = start(a.draft, a.examples, a.dir, a.layout, a.host_model, a.delegation)
            print(f"RUN {run}")
            for w in _jread(run / "state.json")["warnings"]:
                print(f"WARN {w}")
            _print_next(next_action(run))
        elif a.cmd == "next":
            _print_next(next_action(a.run))
        else:
            print(json.dumps(status(a.run), ensure_ascii=False, indent=1))
    except InputError as e:
        print(f"ERROR {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
