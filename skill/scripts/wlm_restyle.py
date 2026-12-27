"""write-like-me-ko 스킬 진입점. 저장소의 wlm 패키지를 찾아 `wlm.restyle_v1_ko`(스킬 v1)를 실행한다(Python 3.11+ 표준 라이브러리만).

찾는 순서: 환경 변수 WLM_HOME → 이 파일의 실제 위치(심링크를 푼 경로)에서 두 단계 위(저장소 루트).
v0 실행기(`wlm.restyle_ko`)는 보관용으로 남아 있다.
"""
import os
import sys
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit(f"ERROR Python 3.11 이상이 필요합니다(지금 {sys.version.split()[0]}). python3가 3.11 이상을 가리키게 한 뒤 다시 실행하세요.")

root = Path(os.environ.get("WLM_HOME") or Path(__file__).resolve().parents[2])
if not (root / "wlm" / "restyle_v1_ko.py").exists():
    sys.exit(f"ERROR wlm 패키지를 찾지 못했습니다: {root}. README의 설치 방법대로 저장소를 통째로 설치했는지 확인하거나 WLM_HOME을 저장소 루트로 지정하세요.")
sys.path.insert(0, str(root))

from wlm.restyle_v1_ko import main  # noqa: E402

sys.exit(main())
