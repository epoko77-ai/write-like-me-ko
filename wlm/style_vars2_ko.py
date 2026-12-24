"""개인 문체 변수 v0.2 후보(A25~A34): LLM이 근거와 함께 제안하고(docs/prereg/2026-11-30-llm-variable-discovery.md) 코드가 세는 변수.
v1.0 추출기(style_vars_ko, ko-style-vars-0.1)는 바꾸지 않는다. 같은 전처리(직접 인용 안쪽 가림)를 쓴다. LLM 0콜.
"""
from __future__ import annotations

import re
from collections import Counter

from . import detect_ko as D
from .ingest import blocks, mask_quotes, normalize, split_front_matter
from .measure_ko import split_sentences

SPEC = "ko-style-vars-0.2-new"

NEW_META = [
    ("A25", "구어 준말", "준말이 가능한 자리(엔/에는, 건/것은, 게/것이, 걸/것을, 난/나는, 얘기/이야기)", "준말 / 본말", "문맥 의존(구어성)"),
    ("A26", "부정 형식", "용언 부정", "짧은 부정(안 ~) / 긴 부정(~지 않다)", "거의 무손실"),
    ("A27", "보조용언 띄어쓰기", "-어 주다·보다·버리다·놓다·두다", "띄움 / 붙임", "무손실(맞춤법이 둘 다 허용)"),
    ("A28", "위해·대해류 본딧말", "위해·대해·통해·의해·관해", "준말(해) / 본딧말(하여)", "무손실"),
    ("A29", "추측 표현 선택", "추측·전망 종결", "것 같다·듯하다·ㄹ 것이다 등", "문맥 의존"),
    ("A30", "의문형 끝 부호", "의문형 종결 문장 끝", "물음표 / 마침표", "무손실(부호)"),
    ("A31", "강조 부사 선택", "정도 강조 부사", "너무·매우·아주·정말·참·무척·굉장히·몹시·상당히·꽤", "문맥 의존(강도)"),
    ("A32", "'함께·같이' 앞 조사", "함께·같이 앞 조사", "와·과 / 랑·이랑 / 하고", "문맥 의존(구어성)"),
    ("A33", "'같은' 띄어쓰기", "명사 + 같은(비유)", "띄움 / 붙임", "무손실(표기)"),
    ("A34", "시점 명사", "관형형 뒤 시점 명사", "후 / 뒤 / 다음", "거의 무손실"),
]
NEW_IDS = [m[0] for m in NEW_META]

_P = "“”\"‘’'()[]「」『』<>.,!?…·:;"
_CONTR = [("엔", "에는"), ("건", "것은"), ("게", "것이"), ("걸", "것을")]
_AUX = re.compile(r"^(주|줘|준|줬|줄|줍|보|봤|본|볼|봅|버리|버렸|버린|놓|놨|놓은|두|둔|뒀|둘)")
_AUX_ATT = re.compile(r"[가-힣](어|아|여|해|와|워|줘)(주|줘|준|줬|줄|보|봤|본|볼|버리|버렸|버린|놓|놨|두|둔|뒀)")
_CONNV = ("어", "아", "여", "해", "와", "워", "줘", "려")
_HAYEO = {"위해": "해", "대해": "해", "통해": "해", "의해": "해", "관해": "해",
          "위하여": "하여", "대하여": "하여", "통하여": "하여", "의하여": "하여", "관하여": "하여"}
_INTENS = {"너무": "너무", "너무나": "너무", "너무나도": "너무", "매우": "매우", "아주": "아주", "정말": "정말", "정말로": "정말",
           "참": "참", "참으로": "참", "무척": "무척", "굉장히": "굉장히", "몹시": "몹시", "상당히": "상당히", "꽤": "꽤", "꽤나": "꽤"}
_PART_END = tuple("은는이가을를에의도로와과만")
_QEND = ("까", "는가", "인가", "던가", "을까", "ㄹ까", "는지", "니")
_TIME = {"후": "후", "후에": "후", "후엔": "후", "후에는": "후", "후로": "후", "뒤": "뒤", "뒤에": "뒤", "뒤엔": "뒤", "뒤에는": "뒤",
         "다음": "다음", "다음에": "다음", "다음엔": "다음"}


def _sents(text: str) -> list[str]:
    _, body = split_front_matter(normalize(text))
    masked, _ = mask_quotes(body)
    return [s for b in blocks(masked) if b.kind == "prose" for s in split_sentences(b.text) if s.strip()]


def extract2(text: str) -> dict[str, Counter]:
    A = {v: Counter() for v in NEW_IDS}
    for s in _sents(text):
        ws = [w.strip(_P) for w in s.split()]
        ws = [w for w in ws if w]
        for k, w in enumerate(ws):
            nxt = ws[k + 1] if k + 1 < len(ws) else ""
            prev = ws[k - 1] if k else ""
            # A25 구어 준말: 관형형 뒤 건·게·걸 / 것은·것이·것을, 체언 + 엔 / 에는, 난 / 나는, 얘기 / 이야기
            if prev and D.jong(prev[-1]) in (4, 8):  # 앞 어절이 ㄴ·ㄹ 받침(관형형 근사)
                for short, full in _CONTR[1:]:
                    if w == short:
                        A["A25"]["준말"] += 1
                    elif w == full:
                        A["A25"]["본말"] += 1
            if len(w) >= 3 and w.endswith("엔") and not w.endswith(("에엔",)):
                A["A25"]["준말"] += 1
            elif len(w) >= 3 and w.endswith("에는"):
                A["A25"]["본말"] += 1
            if w == "난" and k == 0:
                A["A25"]["준말"] += 1
            elif w == "나는" and k == 0:
                A["A25"]["본말"] += 1
            if w.startswith("얘기"):
                A["A25"]["준말"] += 1
            elif w.startswith("이야기"):
                A["A25"]["본말"] += 1
            # A26 부정 형식
            if w == "안" and nxt and not nxt.startswith(("에", "의", "으로")):
                A["A26"]["짧은 부정"] += 1
            if (w.endswith("지") and nxt.startswith("않")) or "지않" in w:
                A["A26"]["긴 부정"] += 1
            # A27 보조용언 띄어쓰기
            if w.endswith(_CONNV) and len(w) >= 2 and nxt and _AUX.match(nxt):
                A["A27"]["띄움"] += 1
            elif _AUX_ATT.search(w) and not w.startswith(("정보", "보도")):
                A["A27"]["붙임"] += 1
            # A28 위해·대해류
            for form, lab in _HAYEO.items():
                if w.endswith(form) and len(w) <= len(form) + 1:
                    A["A28"]["본딧말" if lab == "하여" else "준말"] += 1
                    break
            # A31 강조 부사
            if w in _INTENS and nxt:
                A["A31"][_INTENS[w]] += 1
            # A32 함께·같이 앞 조사
            if nxt in ("함께", "같이") and len(w) >= 2:
                if w.endswith(("랑", "이랑")):
                    A["A32"]["랑·이랑"] += 1
                elif w.endswith("하고"):
                    A["A32"]["하고"] += 1
                elif w.endswith(("와", "과")):
                    A["A32"]["와·과"] += 1
            # A33 '같은' 띄어쓰기(비유: 앞말이 조사 없는 체언 근사)
            if w == "같은" and prev and re.fullmatch(r"[가-힣]+", prev) and not prev.endswith(_PART_END) and D.jong(prev[-1]) not in (4, 8):
                A["A33"]["띄움"] += 1
            elif w.endswith("같은") and len(w) >= 3 and not w.startswith(("똑같", "같은", "한같", "이같", "그같")):
                A["A33"]["붙임"] += 1
            # A34 시점 명사
            if w in _TIME and prev and D.jong(prev[-1]) == 4:
                A["A34"][_TIME[w]] += 1
        # A29 추측 표현
        h = D.hedge_final(s)
        if h:
            A["A29"][h] += 1
        # A30 의문형 끝 부호
        t = s.rstrip()
        last = t.rstrip(_P + " ").split()[-1].strip(_P) if t.rstrip(_P + " ").split() else ""
        if last.endswith(_QEND):
            if t.endswith("?"):
                A["A30"]["물음표"] += 1
            elif t.endswith("."):
                A["A30"]["마침표"] += 1
    return {v: Counter({k: n for k, n in c.items() if n}) for v, c in A.items()}


def extract_all(text: str, allow: dict | None = None) -> dict:
    """v1.0 추출(style_vars_ko.extract) + 새 변수(A25~A34)를 한 사전으로."""
    from . import style_vars_ko as V
    x = V.extract(text, allow)
    x["A"].update(extract2(text))
    return x


def registry_meta2() -> list[dict]:
    from . import style_vars_ko as V
    return [{"id": i, "layer": "A 교체 선택", "name": nm, "site": site, "variants": var, "equiv": eq,
             "control": V._ALT_CTRL, "verify": V._ALT_VERIFY, "measure": f"{SPEC}:{i}", "origin": "LLM 제안(근거 확인) + 코드 구현"}
            for i, nm, site, var, eq in NEW_META]
