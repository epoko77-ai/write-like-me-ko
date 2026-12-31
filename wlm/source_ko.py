"""고쳐 쓰면서 초안에 없던 '조사·통계 말'이 붙은 곳을 찾는다. LLM 0콜.

"어르신이 많다"가 "어르신이 많은 것으로 조사되었다"가 되면, 조사한 적이 없는데 조사한 것처럼 읽힌다. 보고서 말투를 따라 하다가 생긴다
(2026-12-30, 지어낸 보고서를 Claude Code로 돌린 두 번 모두). 뜻 확인은 AI가 하지만 놓칠 수 있어 코드가 한 번 더 본다.
짚기만 하고 고치지 않는다.
저장된 시험 글에서 신문 글 168편은 0곳, 보고서와 논문 156편은 7곳을 짚었다(`tools/analysis/added_claims.py`). 짚은 수일 뿐이고, 맞게 짚은 비율과 놓친 수는 재지 않았다.
"""
from __future__ import annotations

import re

from .cond_ko import _grams, _sents

# 근거가 밖에 있다고 말하는 말. "조사했다"처럼 글쓴이가 한 일을 말하는 꼴은 넣지 않는다
_ACT = "조사|집계|분석|파악|확인|보고|추정|추산|평가|관측|관찰|발표|측정|산출|진단|지적|예측|전망"
_CLAIM = re.compile(
    rf"(?<![가-힣])(?:{_ACT})(?:됐|되었|된\s?(?:다|바)|됩니다|되고\s?있|되며|되어|돼|됨)[가-힣]*"
    r"|(?:것으로|다고|라고)\s?(?:나타|드러|알려|전해|밝혀)[가-힣]+"
    r"|\d[^\s]*(?:으로|로)\s?(?:나타|드러)[난났나][가-힣]*"  # "50%로 나타났다". "문틈으로 나타났다"(모습을 보였다)는 넣지 않는다
    r"|(?:순|수준|정도|추세|증가세|감소세|사실|문제|원인|요인)(?:으로|로)\s?(?:나타났|드러났|밝혀졌|알려졌)[가-힣]*"
    r"|(?:조사|설문|통계|집계|분석|연구)(?:한|된)?\s?결과(?=[,\s]|에)"
    r"|(?:조사|설문|통계|집계|분석|연구|자료|보고서|발표)에\s?따르면")
_NUM = re.compile(r"\d[\d,.]*")
# 초안에 이런 말이 이미 있으면 근거가 있던 것으로 본다. "둘러보고"의 "보고", "그 결과"의 "결과"는 근거가 아니다
_GROUND = re.compile(
    r"조사|집계|통계|분석|파악|확인|(?<![가-힣])보고(?:서|됐|되|된|했|하|한|에|를|가)|추정|추산|평가|관측|관찰|발표|측정|산출|진단|지적|제시|예측|전망|설문|응답|연구|자료"
    r"|(?<!그\s)(?<!이\s)결과|따르면|나타[나난났]|드러[나난났]|밝혀|밝혔|알려[지진졌]|전해[지진졌]|보인다|보입니다")
_LEAD = re.compile(r"(?:조사|설문|통계|집계|분석|연구)[^.]{0,12}결과")  # 바로 앞 문장이 "다음은 설문 결과다"처럼 출처를 밝힌 자리


def _numbers(s: str) -> set:
    return {x.strip(",.") for x in _NUM.findall(s)}


def added_claims(draft: str, styled: str) -> list[dict]:
    """고친 글의 조사·통계 말 가운데, 초안의 비슷한 자리에는 그런 말이 없는 것(문장마다 하나). 반환: [{"초안", "고친 글", "말"}]."""
    D, S = _sents(draft), _sents(styled)
    if not D:
        return []
    G = [_grams(d) for d in D]
    out = []
    for j, s in enumerate(S):
        claims = list(_CLAIM.finditer(s))
        if not claims:
            continue
        g = _grams(s)
        like = [(len(G[i] & g) / max(1, min(len(G[i]), len(g))), i) for i in range(len(D)) if G[i]]
        near = [(r, i) for r, i in like if r >= 0.5 or abs(i / len(D) - j / len(S)) <= 0.25]  # 많이 닮았으면 자리가 밀려도 잇는다
        if not near:
            continue
        best, i = max(near)
        close = [k for r, k in near if r >= 0.3 or k == i]
        if any(_GROUND.search(D[k]) or k and _LEAD.search(D[k - 1]) for k in close):
            continue
        had = set().union(*(_numbers(D[k]) for k in close))
        for m in claims:
            n = _numbers(m[0])
            if n and n <= had:
                continue  # "50%였다" → "50%로 나타났다". 초안에 있던 숫자라 근거를 지어낸 것으로 읽히지 않는다
            out.append({"초안": D[i] if best >= 0.2 else "", "고친 글": s, "말": m[0].strip()})
            break
    return out
