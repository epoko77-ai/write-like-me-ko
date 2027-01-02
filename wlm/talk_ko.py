"""글 대신, 또는 글 앞뒤에 붙어 나온 AI의 말을 찾는다. LLM 0콜.

시험에서 AI에게 초안을 부탁했더니 글이 아니라 "계획 파일을 만들었습니다"라는 안내문을 24번 중 23번 받은 일이 있어 만들었다(2027-01-02, 1-42).
- notice: 파일을 만들었다는 안내문과, 승인해 주면 쓰겠다는 계획서. 글이 아니므로 받지 않는다.
- cut_talk: "요청하신 글을 아래와 같이 고쳤습니다." 같은 첫 문단과 "더 필요하시면 말씀해 주세요." 같은 끝 문단을 뗀다.
  사람이 쓴 글에도 나올 수 있는 말이라, 초안과 그 사람 글에 비슷한 문단이 있으면 떼지 않고, 뗀 말은 부르는 쪽이 사용자에게 알린다.
"""
from __future__ import annotations

import re

LINK = re.compile(r"\]\(\s*file:|file:///|\b(?:implementation_plan|walkthrough)\.md\b", re.I)
PLAN = tuple(re.compile(x, re.I) for x in (  # 둘 이상 나오면 글이 아니라 계획서로 본다. 23편 가운데 1편은 파일 링크 없이 이 꼴이었다
    r"(?:작성|수정|윤문|고쳐 ?쓰기|집필) ?계획", r"승인(?:해|하여)? ?(?:주|을 부탁|을 요청|하시면)", r"(?:작성|수정|윤문|집필)(?:하|해 드리)겠습니다|고쳐 쓰겠습니다",
    r"(?m)^[#*\s\d.]*(?:확인|검토|승인) 요청|User Review Required|Proposed Changes|Verification Plan"))
MAX_TALK = 90  # 공백을 뺀 글자 수. 이보다 긴 문단은 글로 본다
_DID = r"(?:고쳐|고친|수정|작성|다듬|바꿔|바꾼|바꾸|정리|윤문|써 ?드|썼|재작성)"
HEAD = (re.compile(r"^(?:네|알겠습니다|물론입니다|좋습니다)[,.! ].*" + _DID),
        re.compile(r"(?:요청|부탁|말씀|제공|입력)하신.*" + _DID + r".*(?:니다[.!]?|[:：])\s*$"),
        re.compile(r"^(?:아래|다음)(?:는|은|와 같이|과 같이|에).*(?:초안|예시 글|본문|고친 글|윤문).*(?:니다[.!]?|[:：])\s*$"),
        re.compile(r"^(?:고친|고쳐 쓴|수정한|수정된|윤문한|다듬은) (?:글|본문|초안)(?:입니다)?\s*[.:：]?\s*$"))
TAIL = (re.compile(r"(?:필요|원|궁금)하(?:시면|신 (?:점|부분|곳)).*(?:말씀|알려|요청|문의).*(?:주세요|주십시오|바랍니다)[.!]?\s*$"),
        re.compile(r"(?:수정|보완|조정|고칠|바꿀)[^.]{0,30}(?:있으시면|있으면|원하시면|필요하면).*(?:말씀|알려|요청).*(?:주세요|주십시오)[.!]?\s*$"),
        re.compile(r"^(?:이상|위)(?:은|는|과 같이|와 같이)?.*(?:초안|예시 글|고친 글|본문).*" + _DID + r".*니다[.]?\s*$"),
        re.compile(r"^(?:검토|확인)(?:해 보시고| 후| 부탁).*(?:말씀|알려|승인|부탁).*(?:주세요|주십시오|드립니다)[.!]?\s*$"))
FOOT = re.compile(r"^\[[^\[\]]{4,}\]$")  # 도구나 사용자 설정이 답마다 붙이는 꼬리말. 네온의 초안 24편 끝에 모두 "[권장 스펙: …]" 줄이 있었다(1-42)
TOOL = re.compile(r"^\[[^\[\]]*(?:스펙|모델|토큰|\bmodel\b|\btokens?\b|\beffort\b)[^\[\]]*\]$", re.I)
_n = lambda t: "".join(t.split())  # noqa: E731
_MARK = re.compile(r"^[#>*\-\s]+|[*_]+")


def notice(t: str, known: str = "") -> str:
    """안내문이나 계획서면 그 자리의 말을, 아니면 ''. known(초안)에도 있는 말이면 글의 내용으로 본다."""
    m = LINK.search(t)
    if m and not LINK.search(known):
        return m.group(0)
    p = [x.group(0).strip() for r in PLAN if (x := r.search(t)) and not r.search(known)]
    return ", ".join(p) if len(p) >= 2 else ""


def _in(line: str, known: list[str]) -> bool:
    """초안이나 그 사람 글에 비슷한 문단이 있는가(글자 두 개짜리 조각의 0.6 이상이 어느 한 문단에 든다)."""
    b = lambda s: {_n(s)[i:i + 2] for i in range(len(_n(s)) - 1)}  # noqa: E731
    x = b(line)
    return any(len(x & b(p)) >= 0.6 * max(1, len(x)) for t in known for p in t.splitlines() if p.strip())


def cut_talk(t: str, known: list[str], draft: bool = False) -> tuple[str, list[str]]:
    """첫 줄과 끝 줄에 붙은 AI의 말과 꼬리말을 뗀다. 반환: (글, 뗀 줄). 가운데는 건드리지 않고, 글이 한 줄뿐이면 그대로 둔다.
    draft: 사용자가 넣은 초안을 볼 때. "[아무개 기자]"처럼 사람이 쓴 대괄호 줄일 수 있어 도구 이름이 든 것만 본다."""
    L, cut = t.strip("\n").split("\n"), []
    for pats, end in ((HEAD, 0), (TAIL, -1)):
        for _ in range(2):  # 안내말과 구분선(---)이 이어질 때가 있다
            while len(L) > 1 and not L[end].strip():
                L.pop(end)
            s = L[end].strip()
            talk = _MARK.sub("", s).strip()
            foot = end == -1 and (TOOL if draft else FOOT).search(s)
            if sum(bool(x.strip()) for x in L) < 2 or not (
                    (len(_n(talk)) <= MAX_TALK and (foot or any(p.search(talk) for p in pats)) and not _in(s, known)) or (cut and re.fullmatch(r"[-*_=]{3,}", s))):
                break
            if talk:
                cut.append(s)
            L.pop(end)
    return ("\n".join(L).strip("\n") + "\n" if cut else t), cut
