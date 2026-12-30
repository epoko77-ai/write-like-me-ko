#!/usr/bin/env python3
"""Claude Code 훅: 이 스킬의 start 명령이 돌기 직전에 전송 안내를 사용자 화면에 바로 띄운다.

AI가 안내를 말로 옮기지 않고 넘어가는 일이 있어서(2026-12-27 확인), 도구가 직접 보여 주게 한다.
SKILL.md 머리말의 hooks가 부르고, 스킬을 부른 대화에서만 돈다. 다른 명령에는 아무것도 내보내지 않는다.
어떤 경우에도 명령을 막지 않는다(늘 0으로 끝난다). 다른 호스트(Codex, Antigravity)는 이 파일을 쓰지 않는다.
"""
import json
import re
import sys
from pathlib import Path

START = re.compile(r"wlm_restyle\.py[\"']?\s+start\b")


def message(event: dict) -> str:
    cmd = (event.get("tool_input") or {}).get("command") or ""
    if not START.search(cmd):
        return ""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from wlm.restyle_v1_ko import NOTICE
    return "write-like-me-ko: " + "\n".join(NOTICE)


def main() -> int:
    try:
        m = message(json.load(sys.stdin))
        if m:
            print(json.dumps({"systemMessage": m}, ensure_ascii=False))
    except Exception:  # noqa: BLE001 안내 때문에 사용자의 일을 막지 않는다
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
