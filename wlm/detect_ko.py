"""택소노미 v0.2 새 항목 검출기 (ko-detect-0.1). 형태소 분석기 없이 어절 끝 닫힌 목록으로 잡는다(철칙 8).

대상: F-8 연결어미 의미군, F-9 문장당 연결어미, F-10 명사구 쌓기(관형 표지·관형격 의), O-11 의존명사·보조용언 띄어쓰기,
O-12 자리별 쉼표율, M-11 추측·전망, M-12 인용·전언, F-3 접속부사 의미군.
- 정밀도는 T1a(docs/prereg/2026-11-29-t1-detector-precision.md)에서 UD Korean-Kaist 사람 표시와 견준다.
- T1b까지 통과하지 못한 검출기는 측정기에 켜지 않는다(taxonomy/items.ko.json의 measure.counter_spec이 비어 있다).
- 모든 함수는 원래 어절 위치(문장.split()의 번호)를 돌려준다. 예외 목록은 wlm/detect_lists_ko.py에 있다.
"""
from __future__ import annotations

from wlm import detect_lists_ko as L
from wlm.detect_lex_ko import ADN_LEARNED

SPEC = "ko-detect-0.1"
OPEN = "\"'“‘(「『[<《〈"
CLOSE = "\"'”’)」』]>》〉.!?…;:"
NIEUN, RIEUL = 4, 8


def jong(ch: str) -> int:
    """한글 음절의 받침 번호(없으면 0, 한글이 아니면 -1)."""
    c = ord(ch) - 0xAC00
    return c % 28 if 0 <= c < 11172 else -1


def eojeols(sentence: str) -> list[tuple[int, str, bool]]:
    """문장 → [(원래 어절 위치, 앞뒤 부호를 뗀 어절, 뒤에 쉼표가 있나)]. 부호만 있는 어절은 버린다."""
    out = []
    for i, raw in enumerate(sentence.split()):
        s = raw.lstrip(OPEN)
        comma = False
        while s and (s[-1] in CLOSE or s[-1] == ","):
            if s[-1] == ",":
                comma = True
            s = s[:-1]
        if s:
            out.append((i, s, comma))
    return out


def _cores(sentence: str) -> tuple[list[int], list[str]]:
    ws = eojeols(sentence)
    return [i for i, _, _ in ws], [w for _, w, _ in ws]


# ---- F-8 연결어미 의미군 ----

def conn_ending(core: str, nxt: str | None, _strip: bool = True) -> tuple[str, str] | None:
    """문장 끝이 아닌 어절의 연결어미 → (의미군, 꼴). nxt는 다음 어절(보조용언 구성 판별용)."""
    if core in L.CONN_EXCLUDE or len(core) < 2:
        return None
    for stem in L.POSTPOS_STEMS:  # -에 대해서·-를 통해 …: 조사처럼 굳은 구성
        if core.startswith(stem) and core[len(stem):] in L.POSTPOS_REST:
            return None
    if _strip and core.endswith(L.PARTICLE_AFTER_CONN) and len(core) >= 3:
        m = conn_ending(core[:-1], nxt, _strip=False)
        if m and m[1] in L.PARTICLE_OK:
            return m
    if core.endswith("데") and jong(core[-2]) == NIEUN and core not in L.DE_EXCLUDE:
        return "대조", "ㄴ데"
    if core.endswith("서") and core[-2] in L.SEO_CONTRACTED and core not in L.SEO_EXCLUDE \
            and not core.endswith(L.SEO_EXCLUDE_SUFFIX):
        return "인과", "어서"
    for suf, grp in L.CONN_SUFFIX:
        if core.endswith(suf) and len(core) > len(suf):
            if core.endswith(L.CONN_SUFFIX_EXCLUDE.get(suf, ())) or core in L.CONN_WORD_EXCLUDE.get(suf, ()):
                return None
            if suf == "고":
                if nxt and nxt.startswith(L.AUX_AFTER_GO):
                    return None  # -고 있다·싶다: 보조적 연결어미
                if core.endswith(L.QUOTE_END):
                    return None  # 인용 '-라고·다고'는 M-12
            return grp, suf
    return None


def conn_multi(prev: str | None, core: str) -> tuple[str, str] | None:
    """두 어절에 걸친 연결 표현: -기 때문에(인과), -기 위해(목적), -ㄹ 경우(조건)."""
    if not prev:
        return None
    if prev.endswith("기") and len(prev) >= 2 and prev not in L.GI_NOUNS:
        if core in L.BECAUSE:
            return "인과", "기 때문에"
        if core in L.FOR_PURPOSE:
            return "목적", "기 위해"
    if core in L.IN_CASE and jong(prev[-1]) == RIEUL and prev not in L.RIEUL_NOUNS:
        return "조건", "ㄹ 경우"
    return None


def connectives(sentence: str) -> list[tuple[int, str, str]]:
    """문장의 연결 표현 [(어절 위치, 의미군, 꼴)]. 마지막 어절은 보지 않는다."""
    idx, ws = _cores(sentence)
    out = []
    for k, w in enumerate(ws[:-1]):
        m = conn_multi(ws[k - 1] if k else None, w) or conn_ending(w, ws[k + 1])
        if m:
            out.append((idx[k], m[0], m[1]))
    return out


# ---- F-10 명사구 쌓기 ----

def adnominal(core: str) -> bool:
    """관형형 어미로 끝나는 어절(닫힌 꼴 목록, 정밀도 쪽)."""
    if core in L.ADN_EXCLUDE or len(core) < 2:
        return False
    if core in L.ADN_WHOLE or core in ADN_LEARNED:
        return True
    if core.endswith("는") and jong(core[-2]) > 0:
        return True  # 받침 뒤 '는'은 주제 조사가 될 수 없다(받는·읽는·있는)
    return core.endswith(L.ADN_SUFFIX) and not core.endswith(L.ADN_SUFFIX_EXCLUDE)


def genitive(core: str) -> bool:
    """조사 '의'로 끝나는 어절. 의로 끝나는 명사·부사는 뺀다."""
    return (len(core) >= 2 and core.endswith("의") and core not in L.UI_NOUNS
            and not core.endswith(L.UI_NOUN_SUFFIX))


def noun_phrase_marks(sentence: str) -> list[tuple[int, str]]:
    """[(어절 위치, '관형'|'의')]. 마지막 어절은 보지 않는다(수식 받을 명사가 없다)."""
    idx, ws = _cores(sentence)
    out = []
    for k, w in enumerate(ws[:-1]):
        if adnominal(w):
            out.append((idx[k], "관형"))
        elif genitive(w):
            out.append((idx[k], "의"))
    return out


# ---- O-11 띄어쓰기 ----

def _adn_end(w: str) -> bool:
    return bool(w) and (jong(w[-1]) in (NIEUN, RIEUL) or w.endswith(("는", "던")))


def bound_constructions(sentence: str) -> list[tuple[int, str, bool]]:
    """의존명사·보조용언 구성 [(의존명사·보조용언 쪽 어절 위치, 구성, 붙여 썼나)]."""
    idx, ws = _cores(sentence)
    out = []
    for k, w in enumerate(ws):
        nxt = ws[k + 1] if k + 1 < len(ws) else ""
        found = False
        # 붙여 쓴 의존명사: (ㄴ·ㄹ 받침 음절 | 는 | 던) + 의존명사 + 허용된 뒷부분
        for bn in L.BOUND_NOUNS:
            j = w.find(bn, 1)
            while j > 0:
                pre, rest = w[j - 1], w[j + len(bn):]
                if (jong(pre) in (NIEUN, RIEUL) or pre in "는던") and rest in L.BOUND_REST[bn] \
                        and not w[:j + len(bn)].endswith(L.BOUND_ATTACHED_EXCLUDE) \
                        and (bn != "수" or nxt.startswith(("있", "없"))):
                    out.append((idx[k], bn, True))
                    found = True
                    break
                j = w.find(bn, j + 1)
            if found:
                break
        # 띄어 쓴 의존명사: 앞 어절이 관형형 꼴, 이 어절이 의존명사 + 허용된 뒷부분
        if not found and k >= 1 and _adn_end(ws[k - 1]) and ws[k - 1] not in L.ADN_EXCLUDE \
                and ws[k - 1] not in L.RIEUL_NOUNS and not ws[k - 1].endswith(L.SPACED_PREV_EXCLUDE):
            for bn in L.BOUND_NOUNS:
                if w.startswith(bn) and w[len(bn):] in L.BOUND_REST[bn] \
                        and (bn != "수" or nxt.startswith(("있", "없"))):
                    out.append((idx[k], bn, False))
                    found = True
                    break
        if found:
            continue
        # 보조용언: 띄어 씀(앞 어절이 -어/-아/-여/해 꼴, 이 어절이 보조용언 꼴) / 붙여 씀(한 어절 안)
        if k >= 1 and ws[k - 1].endswith(L.AUX_LINK) and len(ws[k - 1]) >= 2 \
                and ws[k - 1] not in L.AUX_LINK_EXCLUDE and w.startswith(L.AUX_VERBS) \
                and not w.startswith(L.AUX_NEXT_EXCLUDE) and w not in L.AUX_NEXT_EXACT_EXCLUDE:
            out.append((idx[k], "보조용언", False))
        elif any(x in w[1:] for x in L.AUX_ATTACHED) and not w.startswith(L.AUX_ATTACHED_EXCLUDE):
            out.append((idx[k], "보조용언", True))
    return out


# ---- O-12 자리별 쉼표율 ----

def comma_slots(sentence: str) -> list[tuple[int, str, bool]]:
    """쉼표가 올 수 있는 자리 [(어절 위치, 자리, 뒤에 쉼표가 있나)]. 자리: 연결어미·접속부사·주제어.

    마지막 어절은 보지 않는다. 자리마다 쉼표가 온 비율이 O-12의 값이다(분모는 자리 출현 수).
    """
    ws = eojeols(sentence)
    out = []
    for k, (i, w, comma) in enumerate(ws[:-1]):
        nxt = ws[k + 1][1]
        prev = ws[k - 1][1] if k else None
        if k == 0 and w in L.CONJ_ADVERB:
            out.append((i, "접속부사", comma))
        elif conn_multi(prev, w) or conn_ending(w, nxt):
            out.append((i, "연결어미", comma))
        elif w.endswith(("은", "는")) and len(w) >= 2 and not adnominal(w) and w not in L.TOPIC_EXCLUDE \
                and not w.endswith(L.TOPIC_EXCLUDE_SUFFIX):
            out.append((i, "주제어", comma))
    return out


# ---- M-11 추측·전망 ----

def hedge_final(sentence: str) -> str | None:
    """문장 끝 추측·전망 꼴."""
    _, ws = _cores(sentence)
    if not ws:
        return None
    last = ws[-1]
    prev = ws[-2] if len(ws) >= 2 else ""
    if last.startswith(L.SEEM_LAST) and prev == "것으로":
        return "것으로 보인다"
    if last in L.FORECAST_LAST:
        return "전망이다"
    if last.startswith(L.LIKE_LAST) and prev.endswith("것") and prev not in ("이것", "그것", "저것"):
        return "것 같다"
    if last.startswith(("듯하", "듯싶", "듯했", "듯합")) or (prev.endswith("듯") and last.startswith(("하", "했", "합", "싶"))):
        return "듯하다"
    if last in L.WILL_LAST and prev and jong(prev[-1]) == RIEUL and prev not in L.RIEUL_NOUNS:
        return "ㄹ 것이다"
    for w in L.WILL_LAST:
        j = len(last) - len(w)
        if j >= 1 and last.endswith(w) and jong(last[j - 1]) == RIEUL:
            return "ㄹ 것이다"
    return None


# ---- M-12 인용·전언 ----

def quote_markers(sentence: str) -> list[tuple[int, str]]:
    """[(인용 동사 어절 위치, 동사)]: 앞 어절이 -라고·다고·냐고·자고로 끝나고 이 어절이 인용 동사."""
    idx, ws = _cores(sentence)
    out = []
    for k in range(1, len(ws)):
        if ws[k - 1].endswith(L.QUOTE_END) and len(ws[k - 1]) >= 3:
            for stem, verb in L.QUOTE_VERBS:
                if ws[k].startswith(stem) and ws[k].endswith(L.QUOTE_FINAL):
                    out.append((idx[k], verb))
                    break
    return out


# ---- F-3 접속부사 의미군 ----

def conj_adverb(sentence: str) -> tuple[int, str, str] | None:
    """문장 첫 어절이 접속부사면 (어절 위치, 의미군, 꼴)."""
    ws = eojeols(sentence)
    if not ws:
        return None
    i, w, _ = ws[0]
    g = L.CONJ_ADVERB.get(w)
    return (i, g, w) if g else None
