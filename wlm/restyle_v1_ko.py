"""write-like-me-ko 스킬 v1 실행기. 명세: docs/skill-v1.md, 근거: docs/prereg/2026-12-14-r9-confirm.md(1-9 확인), 내용 확인 목록: 1-20·1-21·1-22.

LLM 단계(고쳐 쓰기, 문장·준말·따옴표 자리, 문단 자리, 내용 확인)는 이 스킬을 실행하는 호스트 모델이 한다.
무엇을 얼마나 고칠지, 출력 검사, 적용, 승인한 내용 수정은 이 코드가 한다. Python 3.11+ 표준 라이브러리만 쓴다.

    start --draft 초안 --examples 글1 글2 글3 [--genre 생활글|칼럼|존대체|보고서] [--dir 폴더]
    next <폴더>
    approve <폴더> (--all | --none | --pick 1,3)
    status <폴더>
"""
from __future__ import annotations

import argparse
import contextlib
import difflib
import itertools
import json
import math
import os
import re
import statistics as st
import sys
import time
from collections import Counter
from pathlib import Path

from . import ingest
from . import profile_ko as PF
from . import style_vars2_ko as N2
from . import style_vars_ko as V
from . import surface_ko as SK
from . import talk_ko as TK
from .cond_ko import lost_conditions, n_unasserted
from .join_ko import n_dup, swaps
from .source_ko import added_claims
from .measure_ko import CONJ_SET, ending_class, split_sentences
from .restyle_ko import (MIN_DRAFT_CHARS, MIN_HANGUL, InputError, _check_text, _load_json, _n, _sha, examples_block, hangul_ratio,
                         load_text, mask_contacts, strip_fence)

VERSION = "wlm-restyle-ko 1.12.4"
# 시작할 때 사용자에게 그대로 전할 안내. 지침에만 두면 호스트가 빼먹거나 줄여 말해서 코드가 내보낸다(12-26 호스트 확인)
NOTICE = ("내용은 두고 문체만 바꿉니다. 그래도 뜻이 달라질 수 있어, 마지막에 확인할 곳을 목록으로 보여 드립니다.",
          "초안과 예시 글은 지금 쓰는 AI 모델 회사로 전송됩니다. 예시 글의 이메일과 전화번호는 가리지만 모두 잡지는 못합니다.",
          "원문 사본과 중간 결과가 작업 폴더 아래 _wlm/에 남습니다. 필요 없으면 지우세요.",
          "고쳐 쓴 글의 문장이 그 사람보다 길어도 코드가 더 나누지는 않습니다. 짧은 문장을 쓰는 분이면 문장이 조금 길게 남을 수 있습니다.")
# 끝에서 한 번 더 내보낸다. 시작 안내를 건너뛰거나(Claude Code) 시키지 않은 워드 파일을 만드는(Codex) 일이 되풀이됐다(12-26, 1.9.0 확인)
SAY = ("초안과 예시 글은 지금 쓰는 AI 모델 회사로 전송됐습니다. 원문 사본은 _wlm/ 폴더에 남아 있으니 필요 없으면 지우세요.",
       "뜻이 달라진 곳은 AI가 짚은 것이라 틀리거나 놓친 곳이 있을 수 있습니다. 중요한 글이면 초안과 한 번 견줘 보세요.")
# 보고서와 논문으로 고친 글에만 한 줄 더. 지침에만 두니 세 도구 가운데 Antigravity만 말했다(12-31, 1.11.0 확인). 논문은 1-38(Neon, 0.50) 뒤에 붙였다
SAY_GENRE = {"보고서": "연구·정책 보고서는 시험에서 효과가 작았습니다(네 번 재서 두 번만 기준을 넘음). 초안에 없던 ‘조사되었다’ 같은 말이 붙지 않았는지도 봐 주세요.",
             "논문": "학술 논문은 고쳐 쓰는 AI에 따라 시험 결과가 달랐습니다. GPT와 Claude로는 기준을 넘었지만(Claude는 근거가 약함), Antigravity에서 쓰는 Gemini로는 AI에게 예시 글만 준 것보다 낫지 않았습니다."}
# 승인 답을 받은 Codex가 최종본을 사용자의 초안 파일에 덮어썼다(12-30, 공개판 1.10.0 확인). 지침 본문에만 있던 말을 단계마다 내보낸다
RULE = "사용자의 초안과 예시 글 파일에는 아무것도 쓰지 않는다. 고쳐 달라는 말은 초안 파일을 바꾸라는 뜻이 아니다. 초안 파일에 넣으라고 분명히 말했을 때만 final.md를 둔 채로 그 파일에 베껴 넣는다. 결과 파일은 코드가 만드는 final.md 하나다. 초안이 워드나 한글 파일이어도 워드·한글·PDF 사본이나 미리보기를 만들지 않고, 문서 편집 스킬을 함께 쓰지 않는다. 사용자가 만들어 달라고 말했을 때만 만든다"
HERE = Path(__file__).resolve().parent
NORM_FILE = HERE / "data" / "norm-ko-v1.json"
REG_FILE = HERE.parent / "taxonomy" / "style-v2.json"
ITEMS = ("S3-02", "S2-03", "P1-02", "P4-05")
TASK_ITEM = {"문장": "S2-03", "준말": "P1-02", "따옴표": "P4-05"}
EXTRA_KEY = {"접속부사": "F.sent_initial_conj", "쉼표": "O.comma_per_sent"}  # 1-19 시험용 할 일(기본 흐름은 쓰지 않는다)
ALLOW = {"m11": {"ㄹ 것이다", "것 같다", "듯하다"}, "f3": {"역접", "인과", "전환", "첨가", "환언"}}
GENRES = ("생활글", "칼럼", "존대체", "보고서")
CLI_GENRES = GENRES + ("논문",)  # 보고서는 1-15(2026-12-17), 논문은 1-18(2026-12-18) 확인 뒤 붙였다
REPORT_GENRES = ("보고서", "논문")  # 개조식·제목 줄은 그대로 두고 줄글만 고치는 장르
NORM_OF = {"논문": "보고서"}  # 논문은 보고서 기준값을 쓴다(문장 길이 19.5 대 19.1어절, 논문 범위 재기)
GENRE_IS = {"보고서": "보고서다", "논문": "논문이다"}  # 고쳐 쓰기 지시의 "이 글은 …" 줄
SENT_TARGET = {"논문": "mean"}  # 문장 길이 목표: 논문은 예시 평균(1-18), 나머지는 범위 끝
PLAIN_GENRES = ("생활글", "칼럼")  # 평문체(~다) 장르. 존대체는 종결 꼴로 먼저 가른다
JONDAE_MIN = 0.6  # 예시 글 문장 끝의 이 몫 이상이 ~습니다·~요면 존대체
REPORT_MIN = 0.2  # 줄글이 없는 예시에서만: 줄의 이 몫 이상이 개조식·제목 줄이면 보고서
REPORT_KEY = "R.len_mean"  # 보고서와 평문체를 가르는 값(줄글 문장 길이)
MIN_EXAMPLES, MAX_EXAMPLES = 3, 5
MAX_TRY = 3
LONG_DRAFT = 4000  # 확인 시험의 초안은 가장 긴 것이 2,200자쯤이었다(공백 제외)
CONTEXT = 30  # 확인 목록에 보여 줄 앞뒤 글자 수

# ───────────── 프롬프트 ─────────────
# 1-9와 글자까지 같다. 3·5·7 단계는 외부 CLI 호출용 첫 문장 하나만 뺐다(명세 "1-9와 글자가 다른 곳"). 시험이 대조한다.

REWRITE = """아래 [예시 글]은 모두 한 필자가 쓴 글이다. [초안]을 이 필자의 문체로 고쳐 써라.
- 내용은 그대로 둔다. 사실·수치·고유명사·직접 인용·주장·조건·양태(할 수 있다/해야 한다 등)·평가를 바꾸거나 더하거나 빼지 마라.
- 고친 글의 본문만 출력하라. 문단은 빈 줄로 나눠라.

{examples}

[초안]
{draft}
"""
EDIT = """**JSON 하나만** 출력하라.
아래 [예시 글]은 모두 한 필자가 쓴 글이다. [글]을 이 필자의 문체 쪽으로 고치되 [할 일]만 하라.
- 할 일 밖은 바꾸지 마라. 수치·고유명사·큰따옴표 직접 인용·부정·양태는 바꾸지 마라. 내용을 더하거나 빼지 마라.
- 어느 자리를 고칠지는 예시 글에서 이 필자가 하는 방식을 보고 골라라.
- 고칠 곳마다 [글]에 글자 그대로 한 번만 나오는 구절(한 문장 안, 문장을 이을 때는 이어지는 두 문장에 걸쳐도 된다)을 "구절"로, 대신할 말을 "바꿀 말"로 적어라.
[할 일]
{tasks}
출력 형식: {{"고칠 곳": [{{"구절": "...", "바꿀 말": "...", "할 일": "문장|준말|따옴표"}}]}}
"""
SPLIT = """**JSON 하나만** 출력하라.
아래 [예시 글]은 모두 한 필자가 쓴 글이다. [글]은 같은 필자 문체로 쓴 글인데, 문단이 이 필자보다 길다.
이 필자라면 [글]의 어느 문장 앞에서 새 문단을 시작하겠는지, 예시 글의 문단 나누기 습관을 보고 정확히 {n}곳을 골라라.
[글]의 문장 앞 (번호)가 문장 번호다. 이미 문단의 첫 문장인 번호는 고를 수 없다. 글은 고치지 마라.
출력 형식: {{"나눌 곳": [번호, ...]}}
"""
MERGE = """**JSON 하나만** 출력하라.
아래 [예시 글]은 모두 한 필자가 쓴 글이다. [글]은 같은 필자 문체로 쓴 글인데, 문단이 이 필자보다 짧다.
이 필자라면 [글]의 어느 문단 경계를 없애 앞뒤 문단을 하나로 합치겠는지, 예시 글의 문단 나누기 습관을 보고 정확히 {n}곳을 골라라.
[경계 번호]는 바로 앞 문단과 뒤 문단 사이의 경계다. 글은 고치지 마라.
출력 형식: {{"없앨 경계": [번호, ...]}}
"""
FIND = """너는 뜻 점검관이다. **JSON 하나만** 출력하라.
[고친 글]은 [초안]의 문체만 바꾼 글이어야 한다. [고친 글]에서 [초안]과 뜻이 달라진 곳을 찾아라.
사실, 수치와 그 대상, 고유명사, 인용과 화자, 주장, 조건, 범위, 시점, 부정, 양태, 평가, 문장 사이의 논리 관계가 바뀌거나 더해지거나 빠진 곳이다.
표현·문장 나누기·문단·쉼표·어순·종결 꼴이 달라도 뜻이 같으면 고치지 마라.
고칠 곳마다 [고친 글]에 글자 그대로 한 번만 나오는 짧은 구절(한 문장 안)을 "구절"로, 그 구절을 대신할 말을 "바꿀 말"로 적어라.
"초안 구절"에는 같은 내용이 [초안]에 적힌 말을 글자 그대로 옮겨라(한 문장 안). [초안]에 없는 내용이 더해진 곳이면 빈 문자열로 둬라.
"바꿀 말"은 뜻을 [초안]에 맞추는 데 필요한 만큼만 바꾸고, 나머지 말투·어미·어순은 [고친 글] 그대로 둬라. 빠진 내용은 가까운 구절에 붙여 넣어라.
독자가 사실이나 주장을 다르게 이해할 수 있으면 "중대": true.
고칠 곳이 없으면 빈 목록을 내라.
출력 형식: {"고칠 곳": [{"구절": "...", "바꿀 말": "...", "초안 구절": "...", "유형": "...", "중대": false}]}
"""
REPORT_KEEP = "- 이 글은 보고서다. 개조식 항목·제목·표 줄은 줄 나눔·기호·글자를 그대로 두고, 줄글 문단만 고쳐라.\n"
MARKUP_KEEP = "- 제목·목록·표 줄은 줄 나눔·기호·글자를 그대로 두고, 줄글 문단만 고쳐라.\n"  # 초안에 마크다운 줄이 있을 때만
RETRY_JSON = "\n\n[다시] 앞 출력을 받지 못했다({why}). 위 형식의 JSON 하나만 출력하라."
RETRY_TEXT = "\n\n[다시] 앞 출력을 받지 못했다({why}). 고친 글의 본문 전체만 출력하라."

# (단계, 파일 이름 바탕, 출력 확장자, 사람이 읽을 이름)
STAGES = {
    "rewrite": ("1-rewrite", ".md", "고쳐 쓰기"),
    "edit": ("2-edit", ".json", "문장·준말·따옴표 자리"),
    "para": ("3-para", ".json", "문단 자리"),
    "find": ("4-find", ".json", "내용 확인"),
}
STEP_NO = {"rewrite": 1, "edit": 2, "para": 3, "find": 4}


# ───────────── 측정 (LLM 0콜) ─────────────

def NS(t: str) -> str:
    return re.sub(r"\s", "", t)


def numbers(t: str) -> list[str]:
    return re.findall(r"\d[\d,.]*", t)


def xall(text: str) -> dict:
    """v1.0·새 변수 추출 + 코드 측정(X.*)을 한 사전으로(1-9의 `_xall`과 같다)."""
    x = N2.extract_all(text, ALLOW)
    x["C"].update({k: v for k, v in PF.extra_metrics(text).items() if k.startswith("X.")})
    return x


def build_norm(texts: list[str]) -> dict:
    """규범 글 → 장르 규범(1-9의 `_norm`과 같다). 집계 통계만 담는다."""
    xs = [xall(t) for t in texts]
    norm = V.build_norm(xs)
    for k in {k for x in xs for k in x["C"] if k.startswith("X.")}:
        ys = [x["C"][k] for x in xs if x["C"].get(k) is not None]
        if len(ys) >= 2:
            norm["C"][k] = {"mean": st.fmean(ys), "sd": st.pstdev(ys) or 1.0}
    return norm


def load_norms() -> dict:
    return json.loads(NORM_FILE.read_text(encoding="utf-8"))["genres"]


def named_norm(genre: str | None) -> dict | None:
    """--genre로 지정했을 때만 쓰는 기준값(지금은 보고서뿐, 1-28 확인). 자동으로 고른 장르에는 쓰지 않는다:
    문장이 긴 신문 필자가 자동 고르기에서 보고서로 잡히기도 하는데, 신문 글에서는 이 목표를 시험하지 않았다."""
    return json.loads(NORM_FILE.read_text(encoding="utf-8")).get("named", {}).get(genre) if genre else None


def registry() -> dict:
    reg = json.loads(REG_FILE.read_text(encoding="utf-8"))
    return {i["id"]: i for i in reg["items"] if i["id"] in ITEMS}


PICK_KEYS = ("R.len_mean", "X.sent_per_para", "X.emph_quote_per_sent")


def sentence_regs(t: str) -> Counter:
    """문장 끝 꼴 개수: plain(~다) / hamnida(~습니다) / haeyo(~요) / nominal(~함·~것)."""
    c = Counter()
    for par in re.split(r"\n+", t):
        for s in split_sentences(par):
            r, _ = ending_class(s)
            if r != "other":
                c[r] += 1
    return c


def jondae_share(t: str) -> float | None:
    c = sentence_regs(t)
    n = sum(c.values())
    return (c["hamnida"] + c["haeyo"]) / n if n >= 5 else None


def dominant_reg(t: str) -> str | None:
    c = sentence_regs(t)
    return c.most_common(1)[0][0] if c else None


# ───────────── 보고서 모드: 개조식·제목·표 줄은 그대로 두고 줄글만 고친다 ─────────────
# 보고서 범위 재기(호출 0, stats/report-scope.json): 개조식 모양(기호·끝맺음·제목 번호)은 기관 서식이라 사람이 갈리지 않는다.
# 그래서 줄글 문단만 측정·편집하고, 나머지 줄은 글자 그대로 제자리에 둔다.

STRUCT_RE = re.compile(r"^\s*(?:#|\||<|\[|>\s|```|[-*•▪▶■◆◇□○●◎※❍◦·ㆍ∙ㅇ]\s|\d+[.)]\s|[가-하][.)]\s|[①-⑳]|\(\d+\)|\([가-하]\)|[ⅰ-ⅹⅠ-Ⅹ][.)]|[^|\n]+\s\|\s)")  # 끝의 것은 바깥 줄표 없는 표의 줄
SENT_END_RE = re.compile(r"[.?!…]['\"’”」』)\]]*\s*$")
UNIT_RE = re.compile(r"[^\n]*\S[^\n]*")


def is_struct(line: str) -> bool:
    """개조식 항목·제목·표·그림 줄, 또는 문장 끝 부호 없는 40자 이하 줄(소제목)."""
    s = line.strip()
    return bool(STRUCT_RE.match(line)) or (not SENT_END_RE.search(s) and len(s) <= 40)


# 신문 글·수필에서도 AI 초안에는 마크다운 제목·목록·표가 흔하다. 이런 줄이 하나라도 있으면 보고서처럼 줄 배치를 지킨다.
MARKUP_RE = re.compile(r"^\s*(?:#{1,6}\s|\|.*\||```|>\s|[-*•▪▶■◆◇□○●◎※]\s|\d+[.)]\s|:?-{3,}:?\s*\|)", re.M)


def has_markup(t: str) -> bool:
    """제목·목록·표 줄이 있는가. 기호 없는 소제목은 줄글 문단이 셋 이상이고 그 끝마다 부호가 있을 때만 제목으로 본다(부호를 안 쓰는 글과 가른다)."""
    if MARKUP_RE.search(t):
        return True
    ls = [ln.strip() for ln in t.split("\n") if ln.strip()]
    long_ = [ln for ln in ls if len(ln) > 80]
    return len(long_) >= 3 and all(map(SENT_END_RE.search, long_)) and any(map(is_struct, ls))


def struct_share(t: str) -> float:
    ls = [ln for ln in t.split("\n") if ln.strip()]
    return sum(map(is_struct, ls)) / len(ls) if ls else 0.0


ITEM_RE = re.compile(r"^\s*(?:[-*•▪▶■◆◇□○●◎※❍◦·ㆍ∙ㅇ]|\d+[.)]|[가-하][.)])\s")


def _kinds(units: list[str], seps: list[str]) -> list[str]:
    """줄마다 그대로 둘 줄(k)인지 줄글(p)인지. 코드 울타리 안과, 목록 항목에 들여 써서 이은 줄도 그대로 둔다."""
    out, fence, item = [], False, False
    for u, s in zip(units, seps):
        if u.lstrip().startswith("```"):
            fence, k = not fence, True
        elif fence:
            k = True
        else:
            k = is_struct(u)
            if not k and item and re.match(r"(?: {2,}|\t)", u) and "\n" not in s.replace("\n", "", 1):
                k = True
            elif not k or not re.match(r"(?: {2,}|\t)", u) or ITEM_RE.match(u):
                item = bool(ITEM_RE.match(u))
        out.append("k" if k else "p")
    return out


def report_layout(t: str) -> dict:
    """글 → 배치. 줄(빈 줄 아닌)마다 단위 하나. 단위 사이 구분자는 글자 그대로 둔다."""
    ms = list(UNIT_RE.finditer(t))
    units = [m.group(0) for m in ms]
    seps = [t[:ms[0].start()] if ms else t] + [t[ms[i - 1].end():ms[i].start()] for i in range(1, len(ms))]
    tail = t[ms[-1].end():] if ms else ""
    return {"units": units, "seps": seps, "tail": tail, "kinds": _kinds(units, seps)}


def report_prose(L: dict) -> str:
    """줄글 줄만 빈 줄로 이은 글(측정·편집 대상)."""
    ps = [u.strip() for u, k in zip(L["units"], L["kinds"]) if k == "p"]
    return "\n\n".join(ps) + "\n" if ps else ""


def report_bounds(L: dict) -> set:
    """줄글 문단 j와 j+1(1부터) 사이에 다른 줄이 없는 경계 j. 문단 잇기는 이 경계에서만 한다."""
    out, j, prev_p = set(), 0, False
    for k in L["kinds"]:
        if k == "p":
            if prev_p:
                out.add(j)
            j += 1
            prev_p = True
        else:
            prev_p = False
    return out


def report_put(L: dict, groups: list[list[str]]) -> str:
    """groups[i]: i번째 줄글 단위 자리에 넣을 문단들(빈 목록이면 앞 문단에 이어 붙었다는 뜻). 나머지 줄은 그대로."""
    out, i = [], 0
    for u, s, k in zip(L["units"], L["seps"], L["kinds"]):
        if k == "k":
            out += [s, u]
            continue
        g = groups[i]
        i += 1
        if g:
            out += [s, "\n\n".join(g)]
    return "".join(out) + L["tail"]


def report_same(L: dict, new_prose: str) -> str | None:
    """1단계 결과(줄글 문단 수가 같다) → 전체 글. 문단 수가 다르면 None."""
    ps = [p.strip() for p in re.split(r"\n\s*\n", new_prose.strip()) if p.strip()]
    if len(ps) != L["kinds"].count("p"):
        return None
    return report_put(L, [[p] for p in ps])


def report_regroup(L: dict, old_prose: str, new_prose: str) -> str | None:
    """문단 단계 결과(문장은 같고 문단 경계만 다르다) → 전체 글. 맞지 않으면 None."""
    old, new = SK.paragraphs(old_prose), SK.paragraphs(new_prose)
    if len(old) != L["kinds"].count("p") or [s for p in old for s in p] != [s for p in new for s in p]:
        return None
    owner, j = [], 0
    for i, p in enumerate(old):
        owner += [i] * len(p)
    groups = [[] for _ in old]
    for p in new:
        groups[owner[j]].append(" ".join(p))
        j += len(p)
    for i in range(1, len(old)):  # 이어 붙은 문단: 경계 안쪽만 허용
        if not groups[i] and (i not in report_bounds(L)):
            return None
    out = report_put(L, groups)
    kept = [u.strip() for u, k in zip(L["units"], L["kinds"]) if k == "k"]
    return out if out is None or struct_lines(out) == kept else None  # "[그림 3]은 …"으로 시작하는 문장을 떼면 그림 제목 줄로 읽힌다


def struct_lines(t: str) -> list[str]:
    """그대로 둬야 하는 줄(확인용)."""
    L = report_layout(t)
    return [u.strip() for u, k in zip(L["units"], L["kinds"]) if k == "k"]


NOTICE_WHY = "글이 아니라 안내문이나 계획서입니다. 파일이나 계획을 만들지 말고 고쳐 쓴 본문 전체를 쓰세요"
KEEP_WHY = "제목·목록·표 줄이 초안과 다르다. 초안의 이 줄 {n}개를 빠짐없이, 같은 차례로, 글자 그대로 두고 새로 만들지 마라"


def keep_struct(draft: str, raw: str) -> str | None:
    """고쳐 쓴 글의 제목·목록·표 줄을 초안의 줄로 되돌린 글. 줄 수나 짝이 맞지 않으면 None(어느 줄을 고친 것인지 알 수 없다)."""
    A, B = report_layout(draft), report_layout(raw)
    want = [u for u, k in zip(A["units"], A["kinds"]) if k == "k"]
    have = [u for u, k in zip(B["units"], B["kinds"]) if k == "k"]
    if [x.strip() for x in want] == [x.strip() for x in have]:
        return raw
    k = len(want) - len(have)  # 글의 맨 끝이나 맨 앞에 있던 줄만 빠졌으면 제자리가 분명하므로 코드가 되살린다(1-42: 끝 줄 하나 때문에 22편을 세 번씩 다시 썼다)
    if k > 0 and A["kinds"][-k:] == ["k"] * k and (r := keep_struct(draft, raw.rstrip() + "\n\n" + "\n".join(x.strip() for x in want[-k:]) + "\n")):
        return r
    if k > 0 and A["kinds"][:k] == ["k"] * k and (r := keep_struct(draft, "\n".join(x.strip() for x in want[:k]) + "\n\n" + raw.lstrip())):
        return r
    if k or any(difflib.SequenceMatcher(None, NS(x), NS(y), autojunk=False).ratio() < 0.5 for x, y in zip(want, have)):
        return None
    it = iter(want)
    return "".join(s + (next(it) if k == "k" else u) for u, s, k in zip(B["units"], B["seps"], B["kinds"])) + B["tail"]


def _gauss_cost(vs: list[float], c: dict) -> float:
    """예시 평균이 그 장르 규범 분포(편 단위 표준편차를 예시 수로 줄인 것)에서 나올 비용(음의 로그 가능도, 상수 뺌)."""
    sd = c["sd"] / math.sqrt(len(vs))
    return math.log(sd) + ((st.fmean(vs) - c["mean"]) / sd) ** 2 / 2


def prose_of(t: str) -> str:
    """보고서 모드에서 재고 고치는 줄글 부분."""
    return report_prose(report_layout(t))


def pick_genre(ex_x: list[dict], norms: dict, examples: list[str] | None = None) -> tuple[str, dict]:
    """1) 예시 글 문장 끝의 평균 JONDAE_MIN(0.6) 이상이 ~습니다·~요면 존대체.
    2) 예시 글 줄글의 문장 길이(REPORT_KEY)가 평문체 장르보다 보고서 규범 분포에서 나올 법하면 보고서.
       평문체 규범 평균보다 길 때만 본다. (개조식 비율로 고르면 신문 예시 96명 중 12명을 보고서로 잘못 골랐다.)
       줄글이 없는 예시는 줄의 REPORT_MIN(0.2) 이상이 개조식·제목 줄이면 보고서.
    3) 아니면 평문체 장르 가운데 예시 글 평균이 표준편차 단위로 더 가까운 장르. 반환: (장르, 장르별 거리·존대 몫·비용)."""
    dist = {}
    if examples:
        js = [v for v in map(jondae_share, examples) if v is not None]
        if js:
            dist["jondae_share"] = round(st.fmean(js), 3)
            if st.fmean(js) >= JONDAE_MIN and "존대체" in norms:
                return "존대체", dist
        if "보고서" in norms:
            ss = [struct_share(t) for t in examples]
            dist["struct_share"] = round(st.fmean(ss), 3)
            px = [xall(p)["C"] for p in map(prose_of, examples) if p.strip()]
            vs = [x[REPORT_KEY] for x in px if x.get(REPORT_KEY) is not None]
            gs = [g for g in PLAIN_GENRES + ("보고서",) if g in norms and REPORT_KEY in norms[g].get("C", {})]
            if vs and "보고서" in gs and len(gs) > 1:
                cost = {g: _gauss_cost(vs, norms[g]["C"][REPORT_KEY]) for g in gs}
                dist["len_cost"] = {g: round(c, 3) for g, c in cost.items()}
                longer = st.fmean(vs) > max(norms[g]["C"][REPORT_KEY]["mean"] for g in gs if g != "보고서")  # 넓은 분포가 아주 짧은 쪽 꼬리를 가져가지 않게
                if longer and min(gs, key=lambda g: (cost[g], g != "보고서")) == "보고서":
                    return "보고서", dist
            elif not vs and st.fmean(ss) >= REPORT_MIN:
                return "보고서", dist
    for g in PLAIN_GENRES:
        d = 0.0
        for k in PICK_KEYS:
            vs = [x["C"].get(k) for x in ex_x if x["C"].get(k) is not None]
            if vs and k in norms[g]["C"]:
                d += abs(st.fmean(vs) - norms[g]["C"][k]["mean"]) / norms[g]["C"][k]["sd"]
        dist[g] = round(d, 3)
    return min(PLAIN_GENRES, key=lambda g: (dist[g], PLAIN_GENRES.index(g))), dist


def entries(examples: list[str], norm: dict) -> dict:
    I = registry()
    ex = [xall(t) for t in examples]
    return {iid: PF.code_entry(I[iid], ex, norm) for iid in ITEMS}


def _nsent(t: str) -> int:
    return sum(len(p) for p in SK.paragraphs(t))


def item_val(iid: str, x: dict):
    if iid in EXTRA_KEY.values():
        return x["C"].get(iid)
    if iid == "S2-03":
        return x["C"].get("R.len_mean")
    if iid == "S3-02":
        return x["C"].get("X.sent_per_para")
    if iid == "P4-05":
        return x["C"].get("X.emph_quote_per_sent")
    c = x["A"].get("A25", Counter())
    n = sum(c.values())
    return c["준말"] / n if n else None


def _edge(e: dict, v: float) -> float:
    """범위 안으로 들어오는 가장 가까운 끝(최소 변화)."""
    lo, hi = e["band"]
    return lo if v < lo else hi


# ───────────── 1단계: 문장·준말·따옴표 (할 일 계산은 1-9와 같다) ─────────────

MEAN_TOL = 0.10  # sent_target="mean": 예시 평균 문장 길이에서 10% 넘게 벗어나면 문장 할 일을 만든다


def narrow(e: dict, tol: float | None = None) -> dict:
    """목표를 예시 평균으로 둘 때 쓰는 항목: 범위를 예시 평균 ± tol(기본 MEAN_TOL)로 좁힌다. 모르는 항목은 그대로."""
    tol = MEAN_TOL if tol is None else tol
    if not e or e.get("status") == "모름" or not e.get("value"):
        return e
    return dict(e, band=[e["value"] * (1 - tol), e["value"] * (1 + tol)])


def pull_para(e: dict, genre_mean: float, w: float = 0.5, tol: float | None = None) -> dict:
    """문단 길이 목표를 그 사람 예시 평균과 장르 일반값 사이로 당긴다(수축). 예시 3편의 평균은 흔들려서, 섞은 값이 그 사람의 다음 글에 더 가깝다.
    범위는 목표 ± tol(기본 MEAN_TOL). 모르는 항목은 그대로."""
    tol = MEAN_TOL if tol is None else tol
    if not e or e.get("status") == "모름" or not e.get("value"):
        return e
    tg = w * e["value"] + (1 - w) * genre_mean
    return dict(e, target=round(tg, 3), band=[tg * (1 - tol), tg * (1 + tol)])


def extra_targets(examples: list[str]) -> dict:
    """1-19 시험용: 예시 글의 문장 첫머리 접속부사 비율·문장당 쉼표 평균(두 편 이상에서 잴 수 있을 때만)."""
    xs = [xall(t) for t in examples]
    out = {}
    for kind, key in EXTRA_KEY.items():
        vs = [x["C"][key] for x in xs if x["C"].get(key) is not None]
        if len(vs) >= 2:
            out[kind] = st.fmean(vs)
    return out


EXTRA_LINE = {
    ("접속부사", "add"): "- 접속부사: 이 필자처럼 문장 {k}개의 맨 앞에 앞 문장과의 관계에 맞는 접속부사(그러나·하지만·그래서·그리고·또한 따위)를 넣어라. 넣는 말 말고는 바꾸지 마라.",
    ("접속부사", "remove"): "- 접속부사: 문장 맨 앞의 접속부사(그러나·하지만·또한·따라서 따위) {k}개를 없애라. 없애는 말 말고는 바꾸지 마라.",
    ("쉼표", "add"): "- 쉼표: 이 필자가 쉼표를 찍는 자리를 보고 쉼표 {k}개를 더 찍어라. 글자는 바꾸지 마라.",
    ("쉼표", "remove"): "- 쉼표: 이 필자가 쉼표를 찍지 않는 자리를 보고 쉼표 {k}개를 없애라. 글자는 바꾸지 마라.",
}
EXTRA_MIN = 2  # 두 곳 넘게 다를 때만 할 일로 만든다


def plan_extra(b: str, extra: dict) -> list[tuple]:
    """1-19 시험용 할 일(접속부사·쉼표). 목표는 예시 평균. 튜플 끝의 "mean"은 목표값까지의 거리로 확인하라는 표시다."""
    x = xall(b)
    n_s = _nsent(b)
    out = []
    for kind, key in EXTRA_KEY.items():
        m, vb = (extra or {}).get(kind), x["C"].get(key)
        if m is None or vb is None:
            continue
        k = min(max(1, n_s // (4 if kind == "접속부사" else 2)), round(abs(m - vb) * n_s))
        if k < EXTRA_MIN:
            continue
        d = "add" if m > vb else "remove"
        out.append((kind, k, d, EXTRA_LINE[(kind, d)].format(k=k), m, "mean"))
    return out


def plan_tasks(b: str, e: dict, sent_target: str = "edge", split: bool = False) -> list[tuple]:
    """할 일: [(할 일, K, 방향, 지시 줄, 목표값)]. 목표는 그 필자 범위의 가까운 끝.

    긴 문장 나누기는 만들지 않는다(v1.8, 1-24). 나눈 자리에서 뜻이 바뀌는 일이 되풀이됐고, 꺼도 문체 기준을 넘는다(stats/split-cells.json).
    split=True는 v1.7까지의 시험(1-9 ~ 1-24)을 재현할 때만 쓴다.

    sent_target="mean"(1-18 시험용): 문장 할 일만 목표를 예시 평균 문장 길이로 둔다. 범위 안이어도 평균에서 MEAN_TOL 넘게
    벗어나면 만든다. 이때 문장 할 일 튜플 끝에 "mean"을 붙이고, stage1_result는 범위가 아니라 목표값까지의 거리로 확인한다."""
    x = xall(b)
    out = []
    bad = ("안 지켜짐", "과장")
    n_s = _nsent(b)
    e1 = e["S2-03"]
    vb0 = x["C"]["R.len_mean"]
    use_mean = sent_target == "mean" and e1.get("status") != "모름" and e1.get("value") and abs(vb0 / e1["value"] - 1) > MEAN_TOL
    if use_mean or (sent_target != "mean" and e1.get("status") != "모름" and PF.check_code(e1, x) in bad):
        vb = vb0
        m = e1["value"] if use_mean else _edge(e1, vb)
        cap = max(1, n_s // 3)
        if vb > m and split:
            k = max(1, min(cap, math.ceil(n_s * vb / m - n_s)))
            out.append(("문장", k, "split", f"- 문장: 긴 문장 {k}개를 골라 각각 두 문장으로 나눠라. 나누는 자리의 어미만 바꾸고, 필요하면 '그리고'·'또'·'이에' 같은 이음말만 넣어라.", m))
        elif vb <= m:
            k = max(1, min(cap, math.ceil(n_s - n_s * vb / m)))
            out.append(("문장", k, "join", f"- 문장: 이어지는 짧은 두 문장 {k}쌍을 골라 각각 한 문장으로 이어라. 앞 문장의 끝만 연결어미로 바꿔라.", m))
        if use_mean and out:
            out[-1] = out[-1] + ("mean",)
    e2 = e["P1-02"]
    c = x["A"].get("A25", Counter())
    n = sum(c.values())
    if e2.get("status") != "모름" and n >= 2 and PF.check_code(e2, x) in bad:
        pb = c["준말"] / n
        m = _edge(e2, pb)
        k = max(1, min(n, math.ceil(abs(m * n - c["준말"]))))
        if m > pb:
            out.append(("준말", k, "short", f"- 준말: '것은→건', '것이→게', '것을→걸', '에는→엔', '이야기→얘기' 가운데 {k}곳을 준말로 바꿔라.", m))
        else:
            out.append(("준말", k, "full", f"- 준말: '건→것은', '게→것이', '걸→것을', '엔→에는', '얘기→이야기' 가운데 {k}곳을 본말로 바꿔라.", m))
    e3 = e["P4-05"]
    if e3.get("status") != "모름" and PF.check_code(e3, x) in bad:
        rb = x["C"].get("X.emph_quote_per_sent") or 0.0
        m = _edge(e3, rb)
        k = max(1, min(10, math.ceil(abs(m - rb) * n_s)))
        if m > rb:
            out.append(("따옴표", k, "add", f"- 따옴표: 이 필자처럼 낱말이나 짧은 말 {k}곳을 작은따옴표(‘ ’)로 감싸 강조하라.", m))
        else:
            out.append(("따옴표", k, "remove", f"- 따옴표: 강조로 쓴 작은따옴표(또는 짧은 큰따옴표) {k}곳을 없애라. 안의 말은 그대로 둬라.", m))
    return out


def _dq(t: str) -> list[str]:
    return sorted(NS(m) for m in re.findall(r"“[^“”\n]*”", t))


# 1-9에서 바꾼 검사(아스트라 검토 2026-12-14 C4·I3·I4·I10). 명세 "1-9와 다른 곳"에 적었다.
LINEBREAKS = set("\n\r  \x0b\x0c\x1c\x1d\x1e\x85")
QUOTE_SPAN = re.compile(r"“[^“”\n]*”|\"[^\"\n]*\"|「[^」\n]*」|『[^』\n]*』")  # 직접 인용(손대지 않는 구간)
EMPH_MARKS = "‘’'"
SHORT_FORMS = (("것은", "건"), ("것이", "게"), ("것을", "걸"), ("에는", "엔"), ("이야기", "얘기"))


def _has_break(s: str) -> bool:
    return any(c in LINEBREAKS for c in s)


def _encodable(s: str) -> bool:
    try:
        s.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _unique(t: str, ph: str) -> int:
    """구절이 글에 겹침까지 따져 정확히 한 번 나오면 그 자리, 아니면 -1."""
    i = t.find(ph) if ph else -1
    return i if i >= 0 and t.rfind(ph) == i else -1


def _short_canon(s: str) -> str:
    for long_, short in SHORT_FORMS:
        s = s.replace(long_, short)
    return s


def _n_short(s: str) -> int:
    return sum(s.count(short) for _, short in SHORT_FORMS)


def _ends(s: str) -> int:
    return len(re.findall(r"[.?!](?=[\s”’\"']|$)", s))


def _new_regs(ph: str, rep: str) -> set:
    """바꾼 말에 새로 생긴 문장 끝 꼴(원래 구절에 없던 꼴)."""
    return set(sentence_regs(rep)) - set(sentence_regs(ph))


# 조건절(-면, -거든, -거나, -려고, '-ㄹ 때' …)에서 문장을 나누면 "비가 오면 미룬다"가 "비가 온다. 그러면 미룬다"가 되어 조건이 사실 단정으로 바뀐다.
# 1-23에서 Claude의 "조건" 오류가 모두 이 꼴이었다(stats/edit-error-overlap.json). 세는 법은 wlm/cond_ko.py에 있다.
def _cond_changed(direction: str, line: str, new: str) -> bool:
    """문장을 나누면서 조건이 사라지거나, 이으면서 없던 조건이 생기는가. 구절이 어절 중간에서 끊겨도 보이게 그 줄 전체로 센다."""
    a, b = n_unasserted(line), n_unasserted(new)
    return a > b if direction == "split" else b > a


def _kind_ok(kind: str, direction: str, ph: str, rep: str, reg: str | None = None) -> bool:
    """할 일마다 허용한 변환만 받는다. 따옴표는 강조 따옴표만 더하거나 빼고, 준말은 정해 둔 다섯 쌍만 바꾼다.
    문장은 문장 끝이 정한 쪽으로 늘거나 줄고, 바뀐 글자가 문장 경계 하나에 8자 이하여야 한다. reg(글의 주된 문장 끝 꼴)를 주면,
    나눠서 새로 생긴 문장 끝은 그 꼴이어야 한다(~습니다 글에 ~다 문장을 만들지 않는다)."""
    if kind == "따옴표":
        strip = lambda s: "".join(c for c in s if c not in EMPH_MARKS)  # noqa: E731
        n = lambda s: sum(s.count(c) for c in EMPH_MARKS)  # noqa: E731
        if direction == "add":
            return strip(rep) == ph and n(rep) > n(ph)
        return strip(ph) == rep and n(ph) > n(rep)
    if kind == "준말":
        if _short_canon(ph) != _short_canon(rep):
            return False
        return _n_short(rep) > _n_short(ph) if direction == "short" else _n_short(rep) < _n_short(ph)
    if kind == "쉼표":  # 쉼표만 더하거나 뺀다(글자는 그대로)
        if ph.replace(",", "") != rep.replace(",", ""):
            return False
        return rep.count(",") > ph.count(",") if direction == "add" else rep.count(",") < ph.count(",")
    if kind == "접속부사":  # 문장 맨 앞에 닫힌 사전의 접속부사 하나만 넣거나 뺀다
        head, tail = (rep, ph) if direction == "add" else (ph, rep)
        if not tail or not head.endswith(tail):
            return False
        pre = head[: len(head) - len(tail)]
        return pre.endswith(" ") and pre.strip().rstrip(",") in CONJ_SET
    if kind == "문장":
        d = _ends(rep) - _ends(ph)
        if (direction == "split" and d <= 0) or (direction == "join" and d >= 0):
            return False
        if reg is not None and _new_regs(ph, rep) - {reg}:
            return False
        sm = difflib.SequenceMatcher(None, NS(ph), NS(rep), autojunk=False)
        changed = sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != "equal")
        return changed <= 8 * abs(d)
    return False


def apply_edits(b: str, items: list[dict], tasks: dict) -> tuple[str, list[dict], Counter]:
    """tasks: {할 일: (K, 방향)}. 자리는 모두 원래 글(b)에서 정하고, 겹치거나 앞 편집이 만든 말을 다시 고치는 편집은 받지 않는다.
    할 일마다 K곳까지만 받는다. 반환: (적용한 글, 받은 편집(자리 포함), 버린 이유)."""
    used, drop, spans, per = [], Counter(), [], Counter()
    reg = dominant_reg(b)
    prot = [m.span() for m in QUOTE_SPAN.finditer(b)]
    for it in items:
        ph, rep, kind, swapped = it.get("구절"), it.get("바꿀 말"), it.get("할 일"), False
        if not isinstance(kind, str) or kind not in tasks:
            drop["할 일 밖"] += 1
            continue
        if not isinstance(ph, str) or not isinstance(rep, str) or not ph or _has_break(ph) or _has_break(rep):
            drop["자리"] += 1
            continue
        s = _unique(b, ph)
        if s < 0:
            drop["자리"] += 1
            continue
        e = s + len(ph)
        if any(s < y and x < e for x, y in spans):
            drop["겹침"] += 1
            continue
        if any(s < y and x < e for x, y in prot):
            drop["인용 안"] += 1
            continue
        if kind == "접속부사" and not _sent_start(b, s):
            drop["자리"] += 1
            continue
        if Counter(numbers(ph)) != Counter(numbers(rep)) or _dq(ph) != _dq(rep):
            drop["수치·인용"] += 1
            continue
        a, c = NS(ph), NS(rep)
        if (difflib.SequenceMatcher(None, a, c, autojunk=False).ratio() < 0.6) if len(a) >= 10 else abs(len(a) - len(c)) > 4:
            drop["유사도"] += 1
            continue
        k, direction = tasks[kind]
        if not _kind_ok(kind, direction, ph, rep, reg):
            drop["변환"] += 1
            continue
        if kind == "문장":
            ls = b.rfind("\n", 0, s) + 1
            le = b.find("\n", e)
            le = len(b) if le < 0 else le
            if _cond_changed(direction, b[ls:le], b[ls:s] + rep + b[e:le]):
                drop["조건 바뀜"] += 1
                continue
            if direction == "join" and per[kind] < k:
                first, rep = rep, _no_dup(b, used, s, e, ph, rep, lambda r: _kind_ok(kind, direction, ph, r, reg) and not _cond_changed(direction, b[ls:le], b[ls:s] + r + b[e:le]))  # noqa: B023
                if rep is None:
                    drop["이음말 겹침"] += 1
                    continue
                swapped = first != rep
        if per[kind] >= k:
            drop["개수"] += 1
            continue
        per[kind] += 1
        spans.append((s, e))
        used.append({"구절": ph, "바꿀 말": rep, "할 일": kind, "span": [s, e]} | ({"이음말 바꿈": True} if swapped else {}))
    return _apply_spans(b, used), used, drop


def _no_dup(b: str, used: list[dict], s: int, e: int, ph: str, rep: str, ok=lambda r: True) -> str | None:
    """문장을 이은 말. 같은 이음말이 잇달아 겹치면("~이며, ~이며,") 이은 자리를 "-고"나 "-며"로 바꾸고, 그래도 겹치면 None.
    앞서 받은 편집까지 넣고 센다. 세 문장을 두 번에 나눠 이을 때도 겹치기 때문이다. ok: 바꾼 말도 앞의 검사를 다시 통과해야 한다."""
    put = lambda r: _apply_spans(b, [*used, {"바꿀 말": r, "span": [s, e]}])  # noqa: E731
    base = n_dup(_apply_spans(b, used))
    return next((r for r in (rep, *swaps(ph, rep)) if n_dup(put(r)) <= base and ok(r)), None)


def _sent_start(b: str, s: int) -> bool:
    """자리 s가 문장의 맨 앞인가(글 처음, 줄 처음, 문장 끝 부호 바로 뒤)."""
    pre = b[:s].rstrip(" ")
    return not pre or pre[-1] == "\n" or re.search(r"[.?!][”’\"')\]]*$", pre) is not None


def _apply_spans(b: str, used: list[dict]) -> str:
    t = b
    for u in sorted(used, key=lambda u: -u["span"][0]):
        s, e = u["span"]
        t = t[:s] + u["바꿀 말"] + t[e:]
    return t


def _band_gap(e: dict, v: float) -> float:
    """그 필자 범위까지 남은 거리. 범위 안이면 0."""
    lo, hi = e["band"]
    return max(lo - v, 0.0, v - hi)


def stage1_result(b: str, tasks: list, items: list[dict], entries: dict | None = None) -> tuple[str, dict]:
    """tasks: plan_tasks 결과. 받은 편집 가운데, 들어간 할 일이 모두 목표 쪽으로 가는 가장 큰 묶음을 고른다(되돌린 뒤에도 다시 잰다).

    entries를 주면 '목표 쪽'을 그 필자 범위까지 남은 거리가 줄었는지로 본다. 한 곳만 고쳐도 범위 끝을 지나 안으로 들어가는
    경우(1-9 판정은 이것을 '멀어졌다'고 보고 되돌렸다)를 받기 위해서다. entries가 없으면 1-9와 같이 범위 끝(목표값)까지의 거리로 본다."""
    tmap = {t[0]: (t[1], t[2]) for t in tasks}
    targets = {t[0]: t[4] for t in tasks}
    to_value = {t[0] for t in tasks if len(t) > 5 and t[5] == "mean"}  # 목표값(예시 평균)까지 거리로 확인
    _, used, drop = apply_edits(b, items, tmap)
    xb = xall(b)
    kinds = sorted({u["할 일"] for u in used})
    keep, t = (), b
    for r in range(len(kinds), 0, -1):
        for combo in itertools.combinations(kinds, r):
            cand = _apply_spans(b, [u for u in used if u["할 일"] in combo])
            xt = xall(cand)
            ok = True
            for kind in combo:
                iid = TASK_ITEM.get(kind) or EXTRA_KEY[kind]
                vb, vt, tg = item_val(iid, xb), item_val(iid, xt), targets[kind]
                if entries is not None and vt is not None and vb is not None and kind not in to_value:
                    closer = _band_gap(entries[iid], vt) < _band_gap(entries[iid], vb)
                else:
                    closer = vt is not None and tg is not None and (vb is None or abs(vt - tg) < abs(vb - tg))
                if not closer:
                    ok = False
                    break
            if ok:
                keep, t = combo, cand
                break
        if keep:
            break
    kept = [u for u in used if u["할 일"] in keep]
    return t, {"applied": dict(Counter(u["할 일"] for u in kept)), "dropped": dict(drop), "reverted": [k for k in kinds if k not in keep],
               "edits": [{k: u[k] for k in ("구절", "바꿀 말", "할 일", "이음말 바꿈") if k in u}
                         | {"앞": _disp(b[max(0, u["span"][0] - CONTEXT):u["span"][0]]), "뒤": _disp(b[u["span"][1]:u["span"][1] + CONTEXT])} for u in kept]}


# ───────────── 2단계: 문단 (1-8·1-9와 같다) ─────────────

def _join(paras: list[list[str]]) -> str:
    return "\n\n".join(" ".join(p) for p in paras) + "\n"


def _numbered(paras: list[list[str]]) -> tuple[str, set, int]:
    lines, k, firsts = [], 0, set()
    for j, p in enumerate(paras):
        row = []
        for i, s in enumerate(p):
            k += 1
            if i == 0:
                firsts.add(k)
            row.append(f"({k}) {s}")
        lines.append(f"[문단 {j + 1}]\n" + " ".join(row))
    return "\n\n".join(lines), firsts, k


def _apply_split(paras: list[list[str]], picks: set) -> str:
    out, k = [], 0
    for p in paras:
        cur = []
        for s in p:
            k += 1
            if k in picks and cur:
                out.append(cur)
                cur = []
            cur.append(s)
        out.append(cur)
    return _join(out)


def _quote_ok(paras: list[list[str]], picks: set) -> bool:
    k = 0
    for p in paras:
        for i, s in enumerate(p):
            k += 1
            if k in picks:
                pre = " ".join(p[:i])
                if pre.count("“") > pre.count("”") or pre.count('"') % 2 == 1:
                    return False
    return True


def para_job(t: str, e_para: dict, examples: list[str], bounds: set | None = None):
    """문단 할 일: None(변화 없음) 또는 {kind, n, prompt, paras, firsts, tot}.
    bounds: 잇기를 허락할 경계 번호(보고서 모드). None이면 모든 경계."""
    dp, ops = PF.fix_paragraphs(t, e_para)
    pt = SK.paragraphs(t)
    delta = len(SK.paragraphs(dp)) - len(pt)
    if not ops or delta == 0:
        return None
    if delta > 0:
        txt, firsts, tot = _numbered(pt)
        prompt = "\n\n".join([SPLIT.format(n=delta), examples_block(examples), f"[글]\n{txt}"])
        return {"kind": "split", "n": delta, "prompt": prompt, "paras": pt, "firsts": sorted(firsts), "tot": tot}
    ok = set(range(1, len(pt))) if bounds is None else {j for j in bounds if 1 <= j < len(pt)}
    n = min(-delta, len(ok))
    if n == 0:
        return None
    lines = []
    for j, p in enumerate(pt):
        lines.append(" ".join(p))
        if j + 1 in ok:
            lines.append(f"[경계 {j + 1}]")
    prompt = "\n\n".join([MERGE.format(n=n), examples_block(examples), "[글]\n" + "\n\n".join(lines)])
    return {"kind": "merge", "n": n, "prompt": prompt, "paras": pt, "bounds": sorted(ok)}


def _ints(v) -> list[int] | None:
    """번호 목록. 정수와 숫자만 든 문자열만 받는다(1-9는 int()로 바꿀 수 있으면 받았다. 2.9 같은 실수는 받지 않는다)."""
    if not isinstance(v, list):
        return None
    out = []
    for x in v:
        if isinstance(x, bool):
            return None
        if isinstance(x, int):
            out.append(x)
        elif isinstance(x, str) and x.strip().isdigit() and len(x.strip()) < 6:
            out.append(int(x.strip()))
        else:
            return None
    return out


def para_apply(job: dict, o) -> str | None:
    if not isinstance(o, dict):
        return None
    pt = job["paras"]
    n = job["n"]
    if job["kind"] == "split":
        raw = _ints(o.get("나눌 곳"))
        if raw is None:
            return None
        picks, firsts = set(raw), set(job["firsts"])
        if len(picks) == n == len(raw) and all(1 <= x <= job["tot"] and x not in firsts for x in picks) and _quote_ok(pt, picks):
            return _apply_split(pt, picks)
        return None
    raw = _ints(o.get("없앨 경계"))
    if raw is None:
        return None
    picks = set(raw)
    ok = set(job["bounds"]) if job.get("bounds") is not None else set(range(1, len(pt)))
    if not (len(picks) == n == len(raw) and all(x in ok for x in picks)):
        return None
    out = [list(pt[0])]
    for j in range(1, len(pt)):
        if j in picks:
            out[-1].extend(pt[j])
        else:
            out.append(list(pt[j]))
    return _join(out)


def para_norm(t: str) -> str:
    """비어 있지 않은 줄 하나를 문단 하나로 둔다. 측정기(줄 = 문단)와 문단 편집기(빈 줄 = 경계)의 문단 정의를 맞춘다."""
    return "\n\n".join(ln.strip() for ln in t.splitlines() if ln.strip()) + "\n"


# ───────────── 내용 확인 목록 ─────────────

def _find_output(out: str) -> tuple[list[dict] | None, str]:
    """찾기 출력은 JSON 하나 전체여야 하고, 항목마다 구절·바꿀 말이 문자열이어야 한다. 반환: (항목, 문제)."""
    t = strip_fence(out).strip()
    try:
        o = json.loads(t)
    except ValueError:
        return None, "출력 전체가 JSON 하나가 아님"
    if not isinstance(o, dict) or not isinstance(o.get("고칠 곳"), list):
        return None, '"고칠 곳" 목록이 없음'
    items = []
    for x in o["고칠 곳"]:
        if not isinstance(x, dict):
            return None, "항목이 객체가 아님"
        ph, rep, kind = x.get("구절"), x.get("바꿀 말"), x.get("유형", "")
        if not isinstance(ph, str) or not ph.strip() or not isinstance(rep, str) or not isinstance(kind, (str, type(None))):
            return None, "항목에 구절·바꿀 말이 문자열로 없음"
        if not all(_encodable(s) for s in (ph, rep, kind or "")):
            return None, "글자로 저장할 수 없는 문자가 있음"
        d = x.get("초안 구절")
        d = ingest.normalize(d) if isinstance(d, str) and _encodable(d) else None  # 없으면 None, 초안에 없는 내용이면 ''
        items.append({"구절": ingest.normalize(ph), "바꿀 말": ingest.normalize(rep), "유형": kind or "",
                      "초안 구절": d, "중대": x.get("중대") is True})
    return items, ""


def _disp(s: str) -> str:
    return re.sub(r"[\x00-\x1f\x7f  \x85]", "⏎", s)


def _kind_label(s: str) -> str:
    return re.sub(r"[^가-힣A-Za-z0-9·/ ]", "", s).strip()[:12]


_FIX_NUM = re.compile(r"\d+(?:[.,]\d+)*")
_FIX_NEG = re.compile(r"않|안 |못 |못하|못한|못했|없|아니|말고|말아")  # 1-22보다 좁힘: "못박다" 같은 말은 부정으로 보지 않는다
_FIX_END_H = re.compile(r"(습니다|습니까|십시오|세요|에요|예요|해요|죠|지요)\W*$")
_FIX_END_P = re.compile(r"다\W*$")
FIX_NOTE = {
    "": "문체 영향 적음",
    "초안 복사": "초안 말로 돌아감: 고치면 AI 초안 말투가 돌아와 문체가 줄 수 있습니다",
    "수치": "고칠 말 확인 필요: 수치가 초안과 다릅니다",
    "부정": "고칠 말 확인 필요: 부정 표현(않·못·없 등)이 초안과 다릅니다",
    "문장 끝 꼴": "고칠 말 확인 필요: 문장 끝 꼴(~다/~습니다)이 바뀝니다",
    "추가인데 줄지 않음": "고칠 말 확인 필요: 초안에 없는 내용을 빼지 않습니다",
    None: "문체 영향 판단 못 함: 초안 구절을 받지 못했습니다",
}


def _fix_end(x: str):
    x = x.strip()
    return "존대" if _FIX_END_H.search(x) else "다" if _FIX_END_P.search(x) else None


def fix_check(g: str, r: str, d: str) -> str:
    """고칠 말 코드 확인. g = 지금 글의 구절, r = 바꿀 말, d = 초안 구절(없으면 ''). 걸린 이유, 통과면 ''.
    1-22 Wc 규칙에, 확인 목록 표시용으로 "바꾸는 글자가 6자 이하면 초안 복사로 보지 않는다"를 더했다
    (부정 하나를 되살리는 것 같은 작은 고침을 '초안 말로 돌아감'으로 잘못 표시하지 않으려고. 이 예외는 판정 시험을 거치지 않았다)."""
    if not d:
        return "" if len(r) < len(g) else "추가인데 줄지 않음"
    sm = lambda a, b: difflib.SequenceMatcher(None, a, b, autojunk=False)  # noqa: E731
    sg, sd, gd = sm(r, g).ratio(), sm(r, d).ratio(), sm(g, d).ratio()
    changed = len(g) + len(r) - 2 * sum(b.size for b in sm(g, r).get_matching_blocks())
    nd, nr, ng = set(_FIX_NUM.findall(d)), set(_FIX_NUM.findall(r)), set(_FIX_NUM.findall(g))
    if not nd <= nr or not nr <= nd | ng:
        return "수치"
    if bool(_FIX_NEG.search(r)) != bool(_FIX_NEG.search(d)):
        return "부정"
    eg, er = _fix_end(g), _fix_end(r)
    if eg and er and eg != er:
        return "문장 끝 꼴"
    if sd > sg and sd >= 0.8 and gd < 0.8 and len(d) > 6 and changed > 6:  # 뜻이 틀릴 수 있다는 경고를 가리지 않게 맨 뒤에 본다
        return "초안 복사"
    return ""


_STOP = re.compile(r"[.?!]+(?=[\s”’\"')\]」』》〉]|$)")  # 문장 끝 부호(3.5 같은 소수점은 뺀다)
_STOP_END = re.compile(r"[.?!]+$")
_STOP_IN = re.compile(r"[.?!]+[”’\"')\]」』》〉]*\s+")
_GOES_ON = re.compile(r"[ \t]+[“‘\"'(「『《〈]?[가-힣A-Za-z0-9]")  # 같은 문단에 다음 문장이 있다
SEAM_WHY = "고칠 말을 이 자리에 넣으면 문장이 중간에서 끊깁니다. 앞뒤를 보며 직접 고쳐 주세요"


def _links(rep: str) -> bool:
    """고칠 말이 뒤 문장으로 이어지는 꼴로 끝나는가: "…다. 하지만", "…지만", 쉼표로 끝난 "…했으니,"."""
    inner = list(_STOP_IN.finditer(rep))
    return bool(inner) and rep[inner[-1].end():].strip(" ,") in CONJ_SET or rep.rstrip().endswith(("지만", ","))


def seam(t: str, s: int, e: int, rep: str) -> tuple[int, str, str]:
    """글 t의 [s:e] 자리에 고칠 말을 넣었을 때 문장 부호가 이어지는지 본다. 반환: (끝 자리, 고칠 말, 못 고치는 까닭).
    구절이 마침표 앞에서 끝나는데 고칠 말이 "…편하다. 하지만"이면 "하지만."이 된다(12-30, 공개판 1.10.0 확인). 이때는 마침표까지 한 자리로 본다.
    마침표가 구절 안에 있든 바로 뒤에 있든 같은 기준을 쓴다."""
    old = t[s:e]
    tail = _STOP_END.search(old)
    core = s + tail.start() if tail else e  # 끝 부호를 뺀 구절의 끝
    stop, mine = _STOP.match(t, core), _STOP_END.search(rep)
    if not stop:
        lost = tail and not mine  # "3."처럼 수 가운데를 자른 구절
        return e, rep, SEAM_WHY if lost or mine and not tail and t[e:e + 1].isalnum() else ""
    end, mark = stop.end(), stop.group()
    closed = lambda x: ending_class(x + mark)[0] != "other"  # noqa: E731
    if not rep.strip():  # 지우라는 말. 문장을 통째로 지울 때만 끝 부호까지 함께 지운다
        head = t[:s].rstrip(" \t”’\"')]」』》〉")
        if head and head[-1] not in ".?!\n":  # 문장 뒷부분만 지운다. 남는 말이 문장으로 끝나야 한다
            return e, mark if tail else rep, "" if closed(t[:s].rstrip()) and not t[s - 1].isspace() else SEAM_WHY
        return end + (t[end:end + 1] == " " and (s == 0 or t[s - 1].isspace())), rep, ""  # 빈칸이 둘 남지 않게
    if core > s and t[core - 1].isascii() and t[core - 1].isalpha() and not rep[-1:].isascii():  # U.S. 같은 약어의 점
        return e, rep, SEAM_WHY
    if mine:  # 고칠 말에 제 끝 부호가 있다. 구절 밖의 부호와 겹치지 않게 한다
        return (e, rep, "") if tail else (e, rep[:mine.start()], "") if mine.group() == mark else (end, rep, "")
    if _links(rep):  # 뒤에 문장이 있으면 마침표를 빼고 잇는다
        return (end, rep, "") if _GOES_ON.match(t, end) else (e, rep, SEAM_WHY)
    if closed(t[s:core]) and not closed(rep):
        return e, rep, SEAM_WHY
    return e, rep + mark if tail else rep, ""


def _double(t: str, a: dict, b: dict) -> bool:
    """a가 "…하지만"으로 끝나고 바로 뒤의 b가 접속부사로 시작한다. 둘 다 고치면 "하지만 하지만"이 된다."""
    x, y = a["span"][1], b["span"][0]
    return y >= x and not t[x:y].strip() and _links(a["바꿀 말"]) and (b["바꿀 말"].split() or [""])[0].rstrip(",") in CONJ_SET


def review_items(styled: str, found: list[dict], draft: str = "") -> list[dict]:
    """찾은 곳 → 확인 목록. 중대한 곳을 먼저 둔다(같은 무리 안에서는 찾은 순서).
    자동으로 고칠 수 있는 곳은 번호(1, 2, …), 없는 곳은 '확인-1' 같은 이름을 붙인다.
    항목마다 초안 구절, 그 구절이 초안에 글자 그대로 있는지, 고칠 말 코드 확인(문체 영향) 결과를 단다."""
    out, seen = [], set()
    n_ok = n_no = 0
    dns = NS(draft)
    for x in sorted(found, key=lambda x: not x.get("중대")):
        ph, rep = x["구절"], x["바꿀 말"]
        if (ph, rep) in seen or ph == rep:
            continue
        seen.add((ph, rep))
        d = x.get("초안 구절")
        why = None if d is None else fix_check(ph, rep, d)
        it = {"구절": ph, "바꿀 말": rep, "유형": _kind_label(x["유형"]), "중대": bool(x.get("중대")), "초안 구절": d,
              "초안 확인": bool(d) and bool(dns) and NS(d) in dns,
              "문체": "판단 안 함" if why is None else why or "통과", "문체 표시": FIX_NOTE[why]}
        s = -1 if _has_break(ph) or _has_break(rep) else _unique(styled, ph)
        e, new, cut = seam(styled, s, s + len(ph), rep) if s >= 0 else (0, rep, "")
        if s >= 0 and not cut and styled[s:e] == new:  # 부호를 맞추고 나니 바뀌는 것이 없다
            continue
        if s >= 0 and not cut:
            n_ok += 1
            it |= {"구절": styled[s:e], "바꿀 말": new, "ok": True, "no": n_ok, "label": str(n_ok), "span": [s, e],
                   "앞": _disp(styled[max(0, s - CONTEXT):s]), "뒤": _disp(styled[e:e + CONTEXT])}
        else:
            n_no += 1
            it |= {"ok": False, "no": None, "label": f"확인-{n_no}",
                   "why": cut or ("글에서 이 구절을 한 자리로 찾을 수 없습니다" if not _has_break(ph) else "구절에 줄바꿈이 있습니다")}
        out.append(it)
    oks = [it for it in out if it["ok"]]
    for a in oks:
        a["겹침"] = [b["no"] for b in oks if b is not a and (a["span"][0] < b["span"][1] and b["span"][0] < a["span"][1]
                                                           or _double(styled, a, b) or _double(styled, b, a))]
    return out


def apply_review(styled: str, items: list[dict], picks: list[int]) -> tuple[str, list[int], list[dict]]:
    """승인한 번호를 [고친 글]에서 짚은 자리 그대로 바꾼다. 앞 번호와 자리가 겹치는 번호는 건너뛴다."""
    by = {it["no"]: it for it in items if it["ok"]}
    done, fail, spans = [], [], []
    for k in sorted(set(picks)):
        it = by.get(k)
        if not it:
            fail.append({"no": k, "why": "없는 번호"})
            continue
        s, e = it["span"]
        if styled[s:e] != it["구절"]:
            fail.append({"no": k, "why": "자리가 맞지 않음"})
            continue
        if any(s < y and x < e for x, y in spans) or set(it.get("겹침") or []) & set(done):
            fail.append({"no": k, "why": "앞 번호와 같은 자리"})
            continue
        spans.append((s, e))
        done.append(k)
    t = styled
    for k in sorted(done, key=lambda k: -by[k]["span"][0]):
        s, e = by[k]["span"]
        t = t[:s] + by[k]["바꿀 말"] + t[e:]
    return t, done, fail


def _item_md(it: dict) -> list[str]:
    tag = "·".join(x for x in ("중대" if it.get("중대") else "", it["유형"]) if x)
    tag = f"({tag}) " if tag else ""
    L = [f"- [{it['label']}] {tag}“{_disp(it['구절'])}” → “{_disp(it['바꿀 말'])}”"]
    d = it.get("초안 구절")
    if d:
        L.append(f"  초안: “{_disp(d)}”" + ("" if it.get("초안 확인") else " (초안에서 글자 그대로 찾지 못함)"))
    elif d == "":
        L.append("  초안: (초안에 없는 내용이 더해진 곳)")
    if it.get("문체 표시"):
        L.append(f"  문체: {it['문체 표시']}")
    return L


def split_edits(log: dict) -> list[dict]:
    """받은 편집 가운데 문장을 나눈 것. v1.8부터 나누기 할 일을 만들지 않으므로, v1.7에서 시작한 실행과 앞 시험 재현에만 나온다. 여섯 시험에서 우리 편집이 뜻 오류를 늘린 곳은 Claude가 나눈 문장뿐이었다(1 → 7, 다른 편집은 그대로)."""
    ed = (log.get("edit") or {}).get("edits") or []
    return [u for u in ed if u["할 일"] == "문장" and _ends(u["바꿀 말"]) > _ends(u["구절"])]


def cond_items(draft: str, styled: str, items: list[dict]) -> list[dict]:
    """초안의 조건이 단정으로 바뀐 듯한 곳. 내용 확인이 같은 문장에서 이미 조건 문제로 짚었으면 뺀다."""
    told = [NS(it["구절"]) for it in items if "조건" in it["유형"]]
    return [c for c in lost_conditions(draft, styled) if not any(p in NS(c["고친 글"]) or NS(c["고친 글"]) in p for p in told)]


def claim_items(draft: str, styled: str, items: list[dict]) -> list[dict]:
    """초안에 없던 조사·통계 말("~로 조사되었다")이 붙은 듯한 곳. 내용 확인이 그 말을 이미 짚었으면 뺀다."""
    told = [NS(it["구절"]) for it in items]
    return [c for c in added_claims(draft, styled) if not any(NS(c["말"]) in p and p in NS(c["고친 글"]) for p in told)]


def _around(s: str, w: str) -> str:
    """문장 s에서 말 w의 앞뒤만 남긴다."""
    i = s.find(w)
    if i < 0:
        return _disp(s)
    a, b = max(0, i - CONTEXT), i + len(w) + CONTEXT
    return ("…" if a else "") + _disp(s[a:b]) + ("…" if b < len(s) else "")


def review_md(items: list[dict], failed_find: bool, splits: list[dict] | None = None, conds: list[dict] | None = None,
              claims: list[dict] | None = None) -> str:
    L = ["# 내용 확인 목록", "", "초안과 예시 글은 지금 쓰는 AI 모델 회사로 전송됐고, 원문 사본은 이 목록과 같은 폴더에 남아 있습니다.", ""]
    if failed_find:
        L += ["**내용 확인 실패:** 확인 단계의 출력을 받지 못했습니다. 목록이 비어 있어도, 내용이 바뀐 곳이 없다는 뜻이 아닙니다.", ""]
    ok = [it for it in items if it["ok"]]
    no = [it for it in items if not it["ok"]]
    if not items and not failed_find:
        L.append("AI 점검은 초안과 뜻이 달라진 곳을 짚지 않았습니다." + (" 아래는 코드가 따로 찾은 자리이니 읽어 보세요." if conds or claims or splits else ""))
    if ok:
        L += ["문체만 고친 글을 그대로 두고, 승인한 번호의 자리만 코드가 바꿉니다. 중대한 곳을 먼저 보여 줍니다.",
              "‘초안 말로 돌아감’은 고치면 AI 초안의 말투가 다시 들어와 문체가 줄 수 있다는 뜻입니다. 이런 곳은 직접 자기 말로 고쳐도 됩니다.",
              "기계 점검이라 틀리게 짚었거나 놓친 곳이 있을 수 있습니다.",
              "고친 글은 새 파일(final.md)로 나옵니다. 초안 파일은 바꾸지 않습니다.", ""]
        for it in ok:
            L += _item_md(it)
            L.append(f"  문맥: …{it['앞']}【{_disp(it['구절'])}】{it['뒤']}…")
            if it.get("겹침"):
                L.append(f"  주의: {', '.join(f'[{k}]' for k in it['겹침'])}과 같은 자리를 고칩니다. 둘 다 고르면 앞 번호만 고칩니다.")
    if no:
        L += ["", "## 직접 확인할 지적 (자동으로 고칠 수 없음)", ""]
        for it in no:
            L += _item_md(it)
            L.append(f"  이유: {it['why']}")
    if conds:
        L += ["", "## 조건이 사라진 듯한 곳 (읽고 확인)", "",
              "초안에서는 조건(~하면)이던 말이 고친 글에서는 사실(~한다)처럼 끝난 자리입니다. 코드가 말꼴만 보고 찾았으니 뜻이 정말 달라졌는지 봐 주세요. 번호로 승인하는 목록이 아닙니다.", ""]
        for k, c in enumerate(conds, 1):
            L += [f"- [조건-{k}] 고친 글: “{_disp(c['고친 글'])}”", f"  초안: “{_around(c['초안'], c['말'])}”"]
    if claims:
        L += ["", "## 없던 조사·통계 말이 붙은 듯한 곳 (읽고 확인)", "",
              "초안에는 없던 “조사되었다”, “나타났다” 같은 말이 고친 글에 붙은 자리입니다. 조사한 적이 없으면 조사한 것처럼 읽힐 수 있습니다. 번호로 승인하는 목록이 아닙니다.", ""]
        for k, c in enumerate(claims, 1):
            L.append(f"- [출처-{k}] 고친 글: “{_around(c['고친 글'], c['말'])}”")
            if c["초안"]:
                L.append(f"  초안: “{_disp(c['초안'])}”")
    if splits:
        L += ["", "## 문장을 나눈 곳 (읽고 확인)", "",
              "그 사람의 문장 길이에 맞추려고 긴 문장을 나눈 자리입니다. 앞뒤의 조건·순서·까닭이 초안과 같은지 봐 주세요. 번호로 승인하는 목록이 아닙니다.", ""]
        for k, u in enumerate(splits, 1):
            L.append(f"- [나눔-{k}] …{u.get('앞', '')}【{_disp(u['구절'])} → {_disp(u['바꿀 말'])}】{u.get('뒤', '')}…")
    return "\n".join(L) + "\n"


# ───────────── 실행 폴더 ─────────────

def _jread(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def _wtext(p: Path, t: str) -> None:
    tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
    tmp.write_text(t, encoding="utf-8")
    tmp.replace(p)


def _jwrite(p: Path, o) -> None:
    _wtext(p, json.dumps(o, ensure_ascii=False, indent=1) + "\n")


@contextlib.contextmanager
def _locked(run: Path):
    """한 실행 폴더에서 상태를 바꾸는 명령은 한 번에 하나만 돈다."""
    try:
        import fcntl
    except ImportError:  # 잠금을 못 쓰는 체계에서는 그대로 진행한다
        yield
        return
    with open(run / ".lock", "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise InputError(f"다른 명령이 이 실행 폴더를 쓰는 중입니다: {run}. 끝난 뒤 다시 하세요.") from None
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _paths(run: Path, stage: str, k: int) -> tuple[Path, Path]:
    base, ext, _ = STAGES[stage]
    sfx = "" if k == 1 else f".try{k}"
    return run / f"{base}{sfx}.prompt.txt", run / f"{base}{sfx}{ext}"


def _inputs(run: Path, S: dict) -> tuple[str, list[str]]:
    dr = (run / "input" / "draft.md").read_text(encoding="utf-8")
    exs = [(run / "input" / f"example-{i}.md").read_text(encoding="utf-8") for i in range(1, S["n_examples"] + 1)]
    return dr, exs


def _check_inputs(run: Path, S: dict) -> None:
    for name, h in S["input_sha"].items():
        p = run / "input" / name
        if not p.exists() or _sha(p.read_text(encoding="utf-8")) != h:
            raise InputError(f"입력 파일이 바뀌었습니다: {p}. 새로 start 하세요.")


def _check_made(run: Path, S: dict) -> None:
    """코드가 만든 중간 파일(b·w1·styled·review)이 기록과 같은지 본다."""
    for name, h in S.get("made_sha", {}).items():
        p = run / name
        if not p.exists() or _sha(p.read_text(encoding="utf-8")) != h:
            raise InputError(f"코드가 만든 파일이 바뀌었습니다: {p}. 검토한 내용과 승인할 내용이 같은지 보장할 수 없으니 새로 start 하세요.")


def _made(run: Path, S: dict, name: str, text: str) -> None:
    _wtext(run / name, text)
    S.setdefault("made_sha", {})[name] = _sha(text)


class GenreNeeded(Exception):
    """장르를 사람이나 호스트가 정해야 한다. 아직 아무것도 만들지 않았다."""


# 보고서에서 흔한 줄: ○ 같은 개조식 기호, 제2장·제3절, 2.1 같은 번호. 고르는 데 쓰지 않고, 장르를 물을지 정할 때만 쓴다
REPORT_LINE = re.compile(r"^\s*(?:#+\s*)?(?:[○◦□■▣❍◆▶]|제\s*\d+\s*[장절]|\d+\.\d+(?:\.\d+)*\.?\s)", re.M)
GENRE_ASK = ("아직 시작하지 않았다. 초안을 보고 장르를 골라, 같은 명령 끝에 하나를 붙여 다시 실행한다(사용자에게 묻지 않아도 된다). "
             "연구·정책 보고서면 --genre 보고서, 학술 논문이면 --genre 논문, 칼럼·기고면 --genre 칼럼, 체험이나 일상 글이면 --genre 생활글, ~습니다로 쓴 글이면 --genre 존대체")


def start(draft: Path, examples: list[Path], run: Path | None = None, genre: str | None = None, host_model: str | None = None,
          ask_genre: bool = False) -> tuple[Path, list[str]]:
    """ask_genre: 장르를 받지 않았고 보고서일지 모르면 시작하지 않고 GenreNeeded를 낸다(명령줄에서 쓴다).
    보고서와 논문에서 확인한 목표는 --genre를 붙여야 쓰는데, 안내문만으로는 호스트가 빠뜨렸다(12-30, Claude Code)."""
    if not MIN_EXAMPLES <= len(examples) <= MAX_EXAMPLES:
        raise InputError(f"예시 글은 {MIN_EXAMPLES}~{MAX_EXAMPLES}편이어야 합니다(받은 수: {len(examples)}). "
                         f"5편이 넘으면 초안과 가장 비슷한 장르의 글 5편을 골라 주세요.")
    if genre is not None and genre not in CLI_GENRES:
        raise InputError(f"--genre는 {' 또는 '.join(CLI_GENRES)}만 됩니다.")
    dr = load_text(draft)
    raw = [load_text(p) for p in examples]
    exs = [mask_contacts(e) for e in raw]
    if len({_n(e) for e in exs}) < len(exs):
        raise InputError("같은 글이 두 번 들어왔습니다. 서로 다른 글을 넣어 주세요.")
    if any(_n(e) == _n(dr) for e in raw + exs):
        raise InputError("초안과 같은 글이 예시에 들어 있습니다.")
    if len(_n(dr)) < MIN_DRAFT_CHARS:
        raise InputError(f"초안이 너무 짧습니다({len(_n(dr))}자, 공백 제외). {MIN_DRAFT_CHARS}자 이상인 글만 다룹니다.")
    for name, t in [("초안", dr)] + [(f"예시 {i + 1}", e) for i, e in enumerate(raw)]:
        if hangul_ratio(t) < MIN_HANGUL:
            raise InputError(f"{name}이(가) 한국어 글이 아닌 것 같습니다. 한국어만 다룹니다.")
    if TK.LINK.search(dr):
        raise InputError("초안이 글이 아니라 AI가 파일을 만들었다고 알리는 안내문으로 보입니다. AI가 쓴 글의 본문을 넣어 주세요. 본문이 맞으면 파일 링크(file://…)를 빼고 다시 시작하세요.")
    norms = {k: v for k, v in load_norms().items() if k in GENRES}
    ex_x = [xall(t) for t in exs]
    auto, dist = pick_genre(ex_x, norms, exs)
    if ask_genre and genre is None and (auto == "보고서" or REPORT_LINE.search(dr)):
        raise GenreNeeded(GENRE_ASK)
    g = genre or auto
    named = named_norm(genre)
    nm = named or norms[NORM_OF.get(g, g)]
    if g in REPORT_GENRES:  # 줄글만 잰다(개조식은 기관 서식이라 사람이 갈리지 않는다, 보고서 범위 재기 2026-12-16)
        pex = [p for p in map(prose_of, exs) if p.strip()]
        ent = entries(pex or exs, nm)
        if named and named.get("para"):  # 문단 목표를 예시 평균과 보고서 일반값 사이로(1-28)
            p = named["para"]
            ent["S3-02"] = pull_para(ent["S3-02"], p["mean"], p["w"], p["tol"])
    else:
        ent = entries(exs, nm)
    if run is None:
        run = Path.cwd() / "_wlm" / time.strftime("%Y%m%d-%H%M%S")
    run = run.resolve()
    run.parent.mkdir(parents=True, exist_ok=True)
    try:
        run.mkdir()
    except FileExistsError:
        raise InputError(f"실행 폴더가 이미 있습니다: {run}. 새 폴더를 지정하세요.") from None
    _wtext(run / ".gitignore", "*\n")  # 원문 사본이 든 폴더가 어느 저장소에도 커밋되지 않게
    (run / "input").mkdir()
    _wtext(run / "input" / "draft.md", dr)
    for i, e in enumerate(exs, 1):
        _wtext(run / "input" / f"example-{i}.md", e)
    warn = []
    short = [i + 1 for i, e in enumerate(exs) if len(_n(e)) < 500]
    if short:
        warn.append(f"예시 {'·'.join(map(str, short))}번이 500자(공백 제외)보다 짧습니다. 문체 근거가 모자랄 수 있습니다.")
    if len(exs) > 3:
        warn.append("확인 시험은 예시 3편 조건이었습니다. 4~5편이면 그 사람 범위가 넓어져 고칠 곳이 줄 수 있습니다.")
    if len(_n(dr)) > LONG_DRAFT:
        warn.append(f"초안이 깁니다({len(_n(dr)):,}자, 공백 제외). 확인 시험은 2,200자까지였습니다. 긴 글은 AI가 내용을 빠뜨리기 쉬우니 장이나 절로 나눠 넣기를 권합니다.")
    talk = TK.cut_talk(dr, exs, draft=True)[1]
    if TK.notice(dr):
        warn.append(f"초안이 글이 아니라 AI가 쓴 계획서로 보입니다({TK.notice(dr)}). 본문이 맞는지 봐 주세요.")
    if talk:
        warn.append("초안 앞뒤에 글이 아니라 AI의 안내말로 보이는 줄이 있습니다: " + ", ".join(f'"{x}"' for x in talk) + ". 고치지 않고 그대로 넣었습니다. 글의 일부가 아니면 빼고 다시 시작하세요.")
    unknown = [iid for iid, e in ent.items() if e.get("status") == "모름"]
    if unknown:
        warn.append(f"예시 글에 근거가 모자라 재지 못한 항목: {', '.join(unknown)}. 이 항목은 고치지 않습니다.")
    S = {"version": VERSION, "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "host_model": host_model,
         "genre": g, "genre_auto": auto, "genre_dist": dist, "n_examples": len(exs),
         "input_sha": {f.name: _sha(f.read_text(encoding="utf-8")) for f in sorted((run / "input").iterdir())},
         "entries": ent, "markup": has_markup(dr), "warnings": warn, "stage": "rewrite", "try": 1, "log": {}}
    if S["markup"] and g not in REPORT_GENRES:
        warn.append(f"초안에 제목·목록·표 줄이 {len(struct_lines(dr))}줄 있습니다. 이 줄은 그대로 두고 줄글만 고칩니다. 줄글로 풀고 싶으면 초안에서 먼저 풀어 주세요.")
    if g == "보고서" and not struct_lines(dr):
        warn.append("초안에 개조식·제목 줄이 없습니다. 줄글 전체를 보고서 기준으로 고칩니다.")
    tpl = REWRITE if g not in REPORT_GENRES else REWRITE.replace("- 고친 글의 본문만 출력하라.", REPORT_KEEP.replace("보고서다", GENRE_IS[g]) + "- 고친 글의 본문만 출력하라.", 1)
    if S["markup"] and g not in REPORT_GENRES:
        tpl = tpl.replace("- 고친 글의 본문만 출력하라.", MARKUP_KEEP + "- 고친 글의 본문만 출력하라.", 1)
    with _locked(run):
        _issue(run, S, tpl.format(examples=examples_block(exs), draft=dr))
    return run, warn


def _issue(run: Path, S: dict, prompt: str) -> None:
    """지금 단계의 프롬프트를 쓴다. 첫 시도의 프롬프트를 바탕으로 남긴다. 새 시도는 새 경로라 옛 출력과 섞이지 않는다."""
    if S["try"] == 1:
        S["prompt_base"] = prompt
        S.pop("note", None)
    pp, op = _paths(run, S["stage"], S["try"])
    if op.exists():  # 발급 전에 있던 파일은 받지 않는다
        op.rename(op.with_name(op.name + f".stale-{int(time.time() * 1000)}"))
    _wtext(pp, prompt)
    _jwrite(run / "state.json", S)


def _is_report(S: dict) -> bool:
    """줄 배치를 지키는 방식(제목·목록·표 줄은 그대로, 줄글만 고친다)으로 하는가. 보고서·논문이거나 글에 마크다운 줄이 있을 때다."""
    return S.get("genre") in REPORT_GENRES or bool(S.get("markup"))


def _plan_para(run: Path, S: dict, w1: str, exs: list[str]) -> None:
    _made(run, S, "w1.md", w1)
    if _is_report(S):  # 줄글만, 잇기는 사이에 다른 줄이 끼지 않은 경계에서만
        L = report_layout(w1)
        ps = report_prose(L)
        job = para_job(ps, S["entries"]["S3-02"], exs, bounds=report_bounds(L)) if ps.strip() else None
    else:
        job = para_job(w1, S["entries"]["S3-02"], exs)
    if job is None:
        S["log"]["para"] = None
        _to_find(run, S, w1)
        return
    S["para_job"] = {k: v for k, v in job.items() if k != "prompt"}
    S["stage"], S["try"] = "para", 1
    _issue(run, S, job["prompt"])


def _to_find(run: Path, S: dict, styled: str) -> None:
    dr, _ = _inputs(run, S)
    if _is_report(S):
        b = (run / "b.md").read_text(encoding="utf-8")
        S["log"]["struct"] = {"lines": len(struct_lines(b)), "kept_b_to_styled": struct_lines(styled) == struct_lines(b),
                              "draft_to_b_same": struct_lines(b) == struct_lines(dr)}
    _made(run, S, "styled.md", styled)
    S.pop("para_job", None)
    S["stage"], S["try"] = "find", 1
    _issue(run, S, "\n\n".join([FIND, f"[초안]\n{dr}", f"[고친 글]\n{styled}"]))


def _para_closer(e: dict, before: str, after: str) -> bool:
    vb, va = PF.extra_metrics(before)["X.sent_per_para"], PF.extra_metrics(after)["X.sent_per_para"]
    if vb is None or va is None:
        return False
    lo, hi = e["band"]
    if lo <= va <= hi:
        return True
    tg = _edge(e, vb)
    return abs(va - tg) < abs(vb - tg)


def _accept(run: Path, S: dict, out: str) -> str:
    """출력을 받으면 다음 단계로 넘기고 ''을, 못 받으면 이유를 돌려준다."""
    dr, exs = _inputs(run, S)
    stage = S["stage"]
    out = ingest.normalize(out)
    if stage == "rewrite":
        why = NOTICE_WHY if TK.notice(out, dr) else _check_text(out, dr)
        if why:
            return why
        raw, talk = TK.cut_talk(strip_fence(out).strip(), [dr, *exs])
        raw = raw.strip()
        if talk:
            S["log"]["talk"] = talk
        if _is_report(S) and struct_lines(dr):  # 초안의 제목·목록·표 줄은 코드가 지킨다
            fixed = keep_struct(dr, raw)
            if fixed is None and S["try"] < MAX_TRY:
                return KEEP_WHY.format(n=len(struct_lines(dr)))
            if fixed is not None and fixed != raw:
                S["log"]["struct_restored"] = sum(x not in struct_lines(raw) for x in struct_lines(dr))
                raw = fixed
        S["markup"] = S.get("markup", False) or has_markup(raw)
        b = "\n".join(ln.rstrip() for ln in raw.splitlines()) + "\n" if _is_report(S) else para_norm(raw)
        _made(run, S, "b.md", b)
        src = prose_of(b) if _is_report(S) else b
        tasks = plan_tasks(src, S["entries"], sent_target=SENT_TARGET.get(S["genre"], "edge")) if src.strip() else []
        S["tasks"] = [list(t) for t in tasks]
        if not tasks:
            S["log"]["edit"] = None
            _plan_para(run, S, b, exs)
            return ""
        S["stage"], S["try"] = "edit", 1
        _issue(run, S, "\n\n".join([EDIT.format(tasks="\n".join(t[3] for t in tasks)), examples_block(exs), f"[글]\n{src}"]))
        return ""
    if stage == "edit":
        try:
            o = _load_json(out)
        except ValueError:
            return "JSON을 읽지 못함"
        if not isinstance(o, dict) or not isinstance(o.get("고칠 곳"), list):
            return '"고칠 곳" 목록이 없음'
        items = [x for x in o["고칠 곳"] if isinstance(x, dict) and isinstance(x.get("구절"), str) and isinstance(x.get("바꿀 말"), str)]
        if not all(_encodable(x["구절"]) and _encodable(x["바꿀 말"]) for x in items):
            return "글자로 저장할 수 없는 문자가 있음"
        items = [x | {"구절": ingest.normalize(x["구절"]), "바꿀 말": ingest.normalize(x["바꿀 말"])} for x in items]
        b = (run / "b.md").read_text(encoding="utf-8")
        if _is_report(S):
            L = report_layout(b)
            tp, info = stage1_result(report_prose(L), S["tasks"], items, S["entries"])
            t = report_same(L, tp)
            if t is None:  # 줄글 문단 수가 바뀌었다(편집은 문단 안에서만 한다) → 받지 않는다
                t, info = b, info | {"applied": {}, "edits": [], "reverted": sorted(info["applied"]), "rebuild_failed": True}
        else:
            t, info = stage1_result(b, S["tasks"], items, S["entries"])
        S["log"]["edit"] = info | {"tries": S["try"]}
        _plan_para(run, S, t, exs)
        return ""
    if stage == "para":
        try:
            o = _load_json(out)
        except ValueError:
            return "JSON을 읽지 못함"
        w1 = (run / "w1.md").read_text(encoding="utf-8")
        j = S["para_job"]
        r = para_apply(j, o)
        base = prose_of(w1) if _is_report(S) else w1
        if r is None or NS(r) != NS(base):
            return f"{'나눌 곳' if j['kind'] == 'split' else '없앨 경계'}을 정확히 {j['n']}개, 고를 수 있는 번호로 고르지 않음"
        ok = _para_closer(S["entries"]["S3-02"], base, r)
        why = "목표 쪽으로 가지 않음"
        full = r
        if ok and _is_report(S):
            full = report_regroup(report_layout(w1), base, r)
            if full is None:
                ok, why = False, "개조식·제목 줄을 건너 잇거나, 나눈 문장이 그런 줄로 읽히게 됨"
        S["log"]["para"] = {"kind": j["kind"], "n": j["n"], "ok": ok, "tries": S["try"]} | ({} if ok else {"why": why})
        _to_find(run, S, full if ok else w1)
        return ""
    if stage == "find":
        items, why = _find_output(out)
        if items is None:
            return why
        dr, _ = _inputs(run, S)
        _finish_find(run, S, review_items((run / "styled.md").read_text(encoding="utf-8"), items, dr), failed=False)
        return ""
    raise RuntimeError(stage)


def _give_up(run: Path, S: dict) -> None:
    """같은 단계에서 MAX_TRY번 못 받았을 때."""
    _, exs = _inputs(run, S)
    stage = S["stage"]
    if stage == "rewrite":
        S["stage"] = "failed"
        S["error"] = "고쳐 쓰기 출력을 세 번 받지 못했습니다"
        _jwrite(run / "state.json", S)
        return
    if stage == "edit":
        S["log"]["edit"] = {"failed": True, "tries": S["try"]}
        _plan_para(run, S, (run / "b.md").read_text(encoding="utf-8"), exs)
        return
    if stage == "para":
        S["log"]["para"] = {"kind": S["para_job"]["kind"], "n": S["para_job"]["n"], "ok": False, "tries": S["try"], "why": "출력을 받지 못함"}
        _to_find(run, S, (run / "w1.md").read_text(encoding="utf-8"))
        return
    if stage == "find":
        _finish_find(run, S, [], failed=True)


def _finish_find(run: Path, S: dict, items: list[dict], failed: bool) -> None:
    S["log"]["find"] = {"failed": failed, "tries": S["try"], "n": len(items), "ok": sum(1 for it in items if it["ok"]),
                        "manual": sum(1 for it in items if not it["ok"]), "major": sum(1 for it in items if it.get("중대")),
                        "style": dict(Counter(it.get("문체", "통과") for it in items))}
    splits = split_edits(S["log"])
    dr, _ = _inputs(run, S)
    conds = cond_items(dr, (run / "styled.md").read_text(encoding="utf-8"), items)
    claims = claim_items(dr, (run / "styled.md").read_text(encoding="utf-8"), items)
    S["log"]["conds"], S["log"]["claims"] = len(conds), len(claims)
    _made(run, S, "review.json", json.dumps({"items": items, "failed_find": failed, "splits": splits, "conds": conds, "claims": claims}, ensure_ascii=False, indent=1) + "\n")
    _made(run, S, "review.md", review_md(items, failed, splits, conds, claims))
    S.pop("prompt_base", None)
    S.pop("note", None)
    if any(it["ok"] for it in items):
        S["stage"] = "review"
        _write_report(run, S)
        _jwrite(run / "state.json", S)
        return
    _finalize(run, S, [])


def _finalize(run: Path, S: dict, picks: list[int]) -> dict:
    """최종본 → 보고서 → 상태 순으로 쓴다. 상태가 마지막이라, 중간에 끊기면 next가 마지막으로 확정한 승인대로 다시 만든다."""
    items = _jread(run / "review.json")["items"]
    final, done, fail = apply_review((run / "styled.md").read_text(encoding="utf-8"), items, picks)
    _wtext(run / "final.md", final)
    S["stage"] = "done"
    S["approved"] = {"picked": sorted(set(picks)), "applied": done, "failed": fail}
    S["final_sha"] = _sha(final)
    _write_report(run, S)
    _jwrite(run / "state.json", S)
    return S["approved"]


def _state(run: Path) -> dict:
    if not (run / "state.json").exists():
        raise InputError(f"실행 폴더가 아닙니다: {run}")
    return _jread(run / "state.json")


def _review_flags(run: Path) -> dict:
    p = run / "review.json"
    if not p.exists():
        return {}
    R = _jread(p)
    return {"manual": sum(1 for it in R["items"] if not it["ok"]), "failed_find": R["failed_find"], "splits": len(R.get("splits", [])), "conds": len(R.get("conds", [])),
            "claims": len(R.get("claims", []))}


def next_action(run: Path) -> dict:
    run = run.resolve()
    _state(run)
    with _locked(run):
        S = _state(run)
        _check_inputs(run, S)
        _check_made(run, S)
        for _ in range(12):
            stage = S["stage"]
            if stage == "failed":
                return {"kind": "error", "why": S.get("error", "실패")}
            if stage == "review":
                if not (run / "report.md").exists():
                    _write_report(run, S)
                return {"kind": "review", "run": run, "genre": S["genre"]}
            if stage == "done":
                fp = run / "final.md"
                if not fp.exists() or _sha(fp.read_text(encoding="utf-8")) != S.get("final_sha") or not (run / "report.md").exists():
                    _finalize(run, S, S["approved"]["picked"])  # 끊긴 승인을 마지막 확정대로 되살린다
                return {"kind": "done", "run": run, "genre": S["genre"]} | _review_flags(run)
            pp, op = _paths(run, stage, S["try"])
            if not op.exists() or not op.read_text(encoding="utf-8").strip():
                return {"kind": "step", "stage": stage, "prompt": pp, "output": op, "note": S.get("note")}
            try:
                why = _accept(run, S, op.read_text(encoding="utf-8"))
            except (ValueError, TypeError, OverflowError, KeyError, UnicodeError) as e:  # 모델 출력의 형식 오류는 재시도로 처리한다
                why = f"형식 오류: {type(e).__name__}"
            if not why:
                S = _state(run)
                continue
            S = _state(run)  # _accept가 일부를 바꿨더라도 실패한 시도는 저장된 상태에서 다시 시작한다
            if S["try"] >= MAX_TRY:
                _give_up(run, S)
                S = _state(run)
                continue
            S["try"] += 1
            S["note"] = f"앞 출력을 받지 못했습니다({why}). 새 경로로 다시 하세요."
            retry = RETRY_TEXT if stage == "rewrite" else RETRY_JSON
            _issue(run, S, S["prompt_base"] + retry.format(why=why))
        raise RuntimeError("단계가 끝나지 않습니다")


def approve(run: Path, pick: list[int] | None = None, all_: bool = False, none: bool = False) -> dict:
    run = run.resolve()
    _state(run)
    with _locked(run):
        S = _state(run)
        _check_inputs(run, S)
        _check_made(run, S)
        if S["stage"] not in ("review", "done") or not (run / "review.json").exists():
            raise InputError("아직 승인할 단계가 아닙니다. next를 먼저 끝내세요.")
        items = _jread(run / "review.json")["items"]
        oks = [it["no"] for it in items if it["ok"]]
        if sum(bool(x) for x in (pick, all_, none)) != 1:
            raise InputError("--all, --none, --pick 가운데 하나만 주세요.")
        sel = oks if all_ else [] if none else pick
        bad = [k for k in sel if k not in oks]
        if bad:
            raise InputError(f"고를 수 없는 번호: {', '.join(map(str, bad))}. 고를 수 있는 번호: {', '.join(map(str, oks)) or '없음'}.")
        ap = _finalize(run, S, sel)
        return {"run": run, "applied": ap["applied"], "failed": ap["failed"]} | _review_flags(run)


# ───────────── 보고 ─────────────

def _measure(entries_: dict, text: str) -> dict:
    x = xall(text)
    out = {}
    for iid in ITEMS:
        e = entries_[iid]
        v = item_val(iid, x)
        out[iid] = {"value": round(v, 3) if v is not None else None, "check": PF.check_code(e, x)}
    return out


NAMES = {"S3-02": "문단 길이(문단당 문장)", "S2-03": "문장 길이(문장당 어절)", "P1-02": "구어형 준말 비율", "P4-05": "강조 따옴표(문장당)"}


def _write_report(run: Path, S: dict) -> dict:
    files = {k: run / f for k, f in (("b", "b.md"), ("styled", "styled.md"), ("final", "final.md"))}
    T = {k: p.read_text(encoding="utf-8") for k, p in files.items() if p.exists() and (k != "final" or S["stage"] == "done")}
    rep = {"version": VERSION, "genre": S["genre"], "genre_auto": S["genre_auto"], "stage": S["stage"], "warnings": S["warnings"],
           "entries": {iid: {k: e.get(k) for k in ("status", "value", "band", "n", "target") if k != "target" or k in e} for iid, e in S["entries"].items()},
           "tasks": [t[:3] for t in S.get("tasks", [])], "log": S["log"], "approved": S.get("approved")}
    M = {k: ((prose_of(t) or t) if _is_report(S) else t) for k, t in T.items()}
    rep["measure"] = {k: _measure(S["entries"], t) for k, t in M.items()}
    if "b" in T and "styled" in T:
        rep["char_change_b_to_styled"] = round(1 - difflib.SequenceMatcher(None, NS(T["b"]), NS(T["styled"]), autojunk=False).ratio(), 4)
        rep["paragraphs"] = {"b": len(SK.paragraphs(M["b"])), "styled": len(SK.paragraphs(M["styled"]))}
    _jwrite(run / "report.json", rep)
    _wtext(run / "report.md", report_md(rep))
    return rep


def _where(v, band, check: str) -> str:
    """잰 값이 그 사람 범위의 어디인가(보고서에 보일 말)."""
    if check == "판단 안 함" or not band:
        return "재지 못함"
    return "범위보다 작음" if v < band[0] - 1e-9 else "범위보다 큼" if v > band[1] + 1e-9 else "범위 안"


def _kv(d: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in d.items()) or "없음"


def report_md(rep: dict) -> str:
    L = ["# write-like-me-ko v1 보고", ""]
    find = rep["log"].get("find") or {}
    if find.get("failed"):
        L += ["**내용 확인 실패:** 내용이 바뀐 곳을 점검하지 못했습니다. 최종본을 초안과 직접 견줘 보세요.", ""]
    for w in rep["warnings"]:
        L.append(f"- 알림: {w}")
    L.append(f"- 장르 규범: {rep['genre']}" + ("" if rep["genre"] == rep["genre_auto"] else f" (자동으로 고르면 {rep['genre_auto']})"))
    sk = rep["log"].get("struct")
    if sk:
        L.append(f"- {'보고서 모드: 개조식·제목' if rep['genre'] in REPORT_GENRES else '제목·목록·표'} 줄 {sk['lines']}줄은 글자 그대로 두고 줄글만 재고 고쳤습니다"
                 + ("." if sk["kept_b_to_styled"] else ". **문체 교정에서 이 줄이 바뀌었습니다(버그). 알려 주세요.**"))
        if not sk["draft_to_b_same"]:
            L.append("- **알림: 제목·목록·표 줄이 초안과 다릅니다.** 세 번 다시 쓰게 했지만 맞지 않았습니다. 이 줄은 초안에서 옮겨 주세요.")
        if rep["log"].get("struct_restored"):
            L.append(f"- 처음 고쳐 쓸 때 AI가 바꾸거나 뺀 제목·목록·표 줄 {rep['log']['struct_restored']}줄을 코드가 초안의 글자로 되돌렸습니다.")
    m = rep.get("measure", {})
    cols = [k for k in ("b", "styled", "final") if k in m]
    head = {"b": "고쳐 쓴 글", "styled": "문체 교정 뒤", "final": "최종본"}
    L += ["", "## 그 사람 범위와 고친 결과", "", "| 항목 | 그 사람 범위 | " + " | ".join(head[k] for k in cols) + " |", "|---|---|" + "---|" * len(cols)]
    for iid in ITEMS:
        e = rep["entries"][iid]
        band = "재지 못함" if e.get("status") == "모름" else f"{max(0.0, e['band'][0]):.2f}~{e['band'][1]:.2f}"  # 비율 값은 0 아래가 없다
        cells = [f"{m[k][iid]['value']} ({_where(m[k][iid]['value'], e.get('band'), m[k][iid]['check'])})" if m[k][iid]["value"] is not None else "—" for k in cols]
        L.append(f"| {NAMES[iid]} | {band} | " + " | ".join(cells) + " |")
    ep = rep["entries"]["S3-02"]
    if ep.get("target"):
        L += ["", f"문단 길이의 범위는 그 사람 글의 평균과 연구 보고서의 일반값을 반씩 섞은 목표({ep['target']:.2f}문장)의 앞뒤 {round((ep['band'][1] / ep['target'] - 1) * 100)}%입니다."]
    L += ["", "## 한 일", ""]
    if rep["log"].get("talk"):
        L.append("- AI가 글 앞뒤에 붙인 안내말을 뺐습니다: " + ", ".join(f'"{x}"' for x in rep["log"]["talk"]) + ". 글의 일부였다면 되살려 주세요.")
    ed = rep["log"].get("edit")
    sl, sv = rep["entries"]["S2-03"], (m.get("styled") or {}).get("S2-03", {}).get("value")
    long_ = sl.get("status") != "모름" and sv is not None and sv > sl["band"][1]
    if ed is None:
        L.append("- 문장·준말·따옴표: " + ("고칠 할 일이 없었습니다." if long_ else "범위 안이거나 잴 근거가 모자라 고치지 않았습니다."))
    elif ed.get("failed"):
        L.append("- 문장·준말·따옴표: 출력을 받지 못해 건너뛰었습니다.")
    else:
        L.append(f"- 문장·준말·따옴표: 할 일 {', '.join(f'{t[0]} {t[1]}곳' for t in rep['tasks'])}. 적용 {_kv(ed['applied'])}"
                 + (f", 목표 쪽으로 가지 않아 되돌림 {', '.join(ed['reverted'])}" if ed["reverted"] else "")
                 + (f", 검사에 걸려 버림 {_kv(ed['dropped'])}" if ed["dropped"] else "") + "."
                 + ("" if any(ed["applied"].values()) or ed["reverted"] or ed["dropped"] else " AI가 고칠 자리를 내지 않아 그대로 두었습니다."))
        sw = sum("이음말 바꿈" in x for x in ed.get("edits", []))
        if sw:
            L.append(f"- 이음말: 문장을 이으면서 같은 이음말이 겹쳐(\"~이며, ~이며,\") {sw}곳을 '-고'나 '-며'로 바꿨습니다.")
    if long_:
        L.append("- 문장이 그 사람보다 깁니다. 긴 문장을 나누면 뜻이 바뀌는 일이 있어 그대로 두었습니다. 필요하면 직접 나눠 보세요.")
    pa = rep["log"].get("para")
    if pa is None:
        L.append("- 문단: 범위 안이거나 잴 근거가 모자라 고치지 않았습니다.")
    elif not pa["ok"]:
        L.append(f"- 문단: {pa.get('why', '출력을 받지 못함')}. 고치지 않았습니다.")
    else:
        L.append(f"- 문단: {'나눔' if pa['kind'] == 'split' else '합침'} {pa['n']}곳 (문단 {rep['paragraphs']['b']} → {rep['paragraphs']['styled']}). 글자는 그대로입니다.")
    if "char_change_b_to_styled" in rep:
        L.append(f"- 문체 교정으로 바뀐 글자: {rep['char_change_b_to_styled'] * 100:.2f}% (공백 제외)")
    if find and not find.get("failed"):
        L.append(f"- 내용 확인: 짚은 곳 {find.get('n', 0)}곳. 승인하면 고칠 수 있는 곳 {find.get('ok', 0)}곳, 직접 확인할 곳 {find.get('manual', 0)}곳.")
    if rep["log"].get("conds"):  # 내용 확인이 실패했을 때도 알린다
        L.append(f"- 조건이 사라진 듯한 곳: {rep['log']['conds']}곳. 확인 목록의 [조건-n]을 읽어 보세요.")
    if rep["log"].get("claims"):
        L.append(f"- 없던 조사·통계 말이 붙은 듯한 곳: {rep['log']['claims']}곳. 확인 목록의 [출처-n]을 읽어 보세요.")
    ap = rep.get("approved")
    if ap is not None:
        L.append(f"- 승인해 고친 곳: {', '.join(f'[{k}]' for k in ap['applied']) or '없음'}"
                 + (". 고치지 않은 번호: " + ", ".join(f"[{f['no']}] {f['why']}" for f in ap["failed"]) if ap["failed"] else ""))
    if rep["genre"] in SAY_GENRE:
        L += ["", SAY_GENRE[rep["genre"]]]
    L += ["", "초안과 예시 글은 이 스킬을 돌린 AI 모델 회사로 전송됐습니다. 원문 사본과 중간 결과는 이 보고서와 같은 폴더에 있습니다. 필요 없으면 폴더째 지우세요."]
    return "\n".join(L) + "\n"


def status(run: Path) -> dict:
    run = run.resolve()
    S = _state(run)
    return {"stage": S["stage"], "try": S.get("try"), "genre": S["genre"], "log": S["log"], "approved": S.get("approved")}


# ───────────── 명령 ─────────────

def _say(genre: str | None = None) -> None:
    told = [*SAY, *([SAY_GENRE[genre]] if genre in SAY_GENRE else [])]
    print(f"FIRST 결과나 목록보다 먼저, 아래 SAY {'세' if len(told) == 3 else '두'} 줄을 사용자에게 보내는 말 맨 앞에 그대로 적는다")
    for s in told:
        print(f"SAY {s}")


def _print(a: dict) -> None:
    if a["kind"] == "step":
        print(f"STEP {STEP_NO[a['stage']]} ({STAGES[a['stage']][2]})")
        if a.get("note"):
            print(f"NOTE {a['note']}")
        print(f"PROMPT {a['prompt']}")
        print(f"OUTPUT {a['output']}")
    elif a["kind"] == "review":
        run = a["run"]
        _say(a.get("genre"))
        print(f"REVIEW {run / 'review.md'}")
        print(f"STYLED {run / 'styled.md'}")
        print(f"REPORT {run / 'report.md'}")
        print(f"RULE {RULE}")
        print(f'NEXT 사용자 답을 받은 뒤: approve "{run}" --all | --none | --pick 1,3')
    elif a["kind"] == "done":
        run = a["run"]
        if not a.get("told"):  # 승인을 거쳐 왔으면 목록을 보여 줄 때 이미 말했다
            _say(a.get("genre"))
        print(f"DONE {run / 'final.md'}")
        print(f"REPORT {run / 'report.md'}")
        print(f"RULE {RULE}")
        if a.get("failed_find"):
            print(f"CHECKFAIL {run / 'review.md'}")
        elif a.get("manual"):
            print(f"MANUAL {run / 'review.md'}")
        if a.get("conds"):
            print(f"CONDS {run / 'review.md'}")
        if a.get("claims"):
            print(f"CLAIMS {run / 'review.md'}")
        if a.get("splits"):
            print(f"SPLITS {run / 'review.md'}")
    elif a["kind"] == "error":
        print(f"ERROR {a['why']}")


PICK_RE = re.compile(r"^\s*\d{1,4}(\s*,\s*\d{1,4})*\s*$")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="wlm_restyle", description="write-like-me-ko v1: AI 초안을 그 사람 문체로", allow_abbrev=False)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("start", allow_abbrev=False)
    a.add_argument("--draft", required=True, type=Path)
    a.add_argument("--examples", required=True, nargs="+", type=Path)
    a.add_argument("--genre", choices=CLI_GENRES)
    a.add_argument("--dir", type=Path)
    a.add_argument("--host-model")
    for c in ("next", "status"):
        sub.add_parser(c, allow_abbrev=False).add_argument("run", type=Path)
    b = sub.add_parser("approve", allow_abbrev=False)
    b.add_argument("run", type=Path)
    g = b.add_mutually_exclusive_group(required=True)
    g.add_argument("--all", action="store_true")
    g.add_argument("--none", action="store_true")
    g.add_argument("--pick")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "start":
            run, warn = start(args.draft, args.examples, args.dir, args.genre, args.host_model, ask_genre=True)
            print("FIRST 다른 일을 하기 전에, 아래 NOTICE 네 줄을 사용자에게 보내는 말 하나에 그대로 적는다")
            for n in NOTICE:
                print(f"NOTICE {n}")
            for w in warn:
                print(f"WARN {w}")
            print(f"RULE {RULE}")  # 워드 초안이면 Codex의 문서 스킬이 시작하자마자 사본을 준비한다
            print(f"RUN {run}")
            _print(next_action(run))
        elif args.cmd == "next":
            a = next_action(args.run)
            _print(a)
            return 1 if a["kind"] == "error" else 0
        elif args.cmd == "approve":
            pick = None
            if args.pick is not None:
                if not PICK_RE.match(args.pick):
                    raise InputError("--pick은 1,3 처럼 번호를 쉼표로 적어 주세요.")
                pick = [int(x) for x in args.pick.split(",")]
            r = approve(args.run, pick, args.all, args.none)
            print(f"APPLIED {','.join(map(str, r['applied'])) or '없음'}")
            for f in r["failed"]:
                print(f"SKIPPED {f['no']} ({f['why']})")
            _print({"kind": "done", "told": True} | r)
        elif args.cmd == "status":
            print(json.dumps(status(args.run), ensure_ascii=False, indent=1))
    except GenreNeeded as e:
        print(f"GENRE {e}")
        return 0
    except InputError as e:
        print(f"ERROR {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
