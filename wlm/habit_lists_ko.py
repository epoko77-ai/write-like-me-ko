"""H1 문장 여는 말 판정 목록. 항목이나 지시어 규칙이 바뀌면 버전을 올린다."""
import re

OPENER_LIST_VERSION = "ko-opener-0.1"

# tools/analysis/xgenre_start.py의 FUNC와 DEMO_RE를 기준으로 삼는다.
FUNC = frozenset("""그러나 하지만 그런데 그리고 또한 또 따라서 그러므로 그래서 즉 다만 물론 한편 반면 반면에 특히 결국 이에 게다가 더구나
무엇보다 먼저 우선 첫째 둘째 셋째 넷째 마지막으로 예컨대 예를 가령 아울러 나아가 오히려 실제로 사실 결과적으로 요컨대 그럼에도
그렇다면 그러면 그렇지만 그럼 대신 이어 끝으로 덧붙여 더욱이 심지어 비록 만약 만일 일단 결국은 물론이고 하물며 또는 혹은 및 왜냐하면
아마 아마도 분명 분명히 당연히 이제 지금 최근 현재 앞으로 향후 당시 과거 그동안 여전히 이미 아직 다시 결과 요약하면 정리하면""".split())
DEMO_RE = re.compile(r"^(?:이|그|저)(?:러|런|렇|와|는|를|로|에|것|같|처럼|번|후|때|만|들|점|중|외|간|래|리|곳|날|해|후로|로써|로서|에따라)")
DETERMINERS = frozenset({"이", "그", "저"})


def is_opener(w: str) -> bool:
    """앞뒤 부호를 뗀 첫 어절이 기능형인지 판정한다."""
    return w in FUNC or w in DETERMINERS or bool(DEMO_RE.match(w))
