"""게임 플러그인이 지켜야 하는 공통 인터페이스(GameBase).

새 게임을 만들 때는 이 클래스를 상속해서 `id`, `name`, `emoji`, `description` 과
`start / tick / handle_input` 등 필요한 메서드만 채우면 된다.
`games/index.py` 가 `games/` 폴더 안의 GameBase 하위 클래스를 자동으로 찾아 등록한다.
"""
from __future__ import annotations

import json
import os
import time


def ms(t):
    """초 단위 타임스탬프를 클라이언트용 밀리초로."""
    return int(t * 1000) if t else None


def load_json_data(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


class GameBase:
    # --- 게임 정보 (plugins override) -------------------------------------
    id: str = ""                       # 고유 영문 id (예: "tap_rush")
    name: str = "게임"                  # 화면에 보이는 이름
    emoji: str = "🎮"
    description: str = ""              # 한 줄 설명
    order: int = 100                   # 게임 선택 패널 정렬 순서
    color: str = "#7c5cff"

    default_options: dict = {}         # 기본 옵션 값  예: {"duration": 10}
    option_defs: list = []             # MC가 바꿀 수 있는 옵션 UI 정의
    # option_defs 예시:
    # [{"key": "duration", "label": "게임 시간", "choices": [
    #     {"value": 10, "label": "10초"}, {"value": 15, "label": "15초"}]}]

    def __init__(self, room):
        self.room = room
        self.options = dict(self.default_options)
        self.status = "idle"           # idle | (게임별 진행 상태) | result
        self.round = 0
        self.total_rounds = 0

    # --- 내부 헬퍼 ---------------------------------------------------------
    def touch(self):
        """상태가 바뀌었음을 알려 화면(전광판·폰)을 다시 그리게 한다."""
        self.room.dirty = True

    def set_option(self, key, value):
        if key not in self.default_options:
            return {"ok": False, "message": "알 수 없는 옵션이에요"}
        for d in self.option_defs:
            if d.get("key") == key:
                allowed = [c["value"] for c in d.get("choices", [])]
                if allowed and value not in allowed:
                    return {"ok": False, "message": "선택할 수 없는 값이에요"}
                break
        if self.status not in ("idle", "result", "done"):
            return {"ok": False, "message": "게임이 끝난 뒤에 바꿀 수 있어요"}
        self.options[key] = value
        self.touch()
        return {"ok": True}

    # --- 생명주기 (하위 클래스에서 구현) -----------------------------------
    def start(self, now):
        """MC가 '시작'을 눌렀을 때. {'ok': True} 또는 {'ok': False, 'message': ...} 반환."""
        return {"ok": False, "message": "이 게임은 start()를 구현해야 해요"}

    def tick(self, now) -> bool:
        """타이머 처리용. 매 틱마다 불린다. 상태가 바뀌었으면 True."""
        return False

    def handle_input(self, player, data, now) -> dict:
        """참가자의 입력 처리. 반환값은 참가자에게 ack 로 바로 전달된다."""
        return {"ok": True}

    def handle_action(self, action, payload, now) -> dict:
        """MC의 게임별 컨트롤(다음 문제, 정답 공개 등) 처리."""
        if action == "end":
            return self.end(now)
        return {"ok": False, "message": "지원하지 않는 동작이에요"}

    def end(self, now):
        """게임을 끝내고 결과 화면으로."""
        if self.status == "result":
            return {"ok": True}
        self.status = "result"
        self.touch()
        return {"ok": True}

    # --- MC 컨트롤 버튼 ---------------------------------------------------
    def get_controls(self, now) -> list:
        """진행 컨트롤 패널에 그릴 버튼 목록.
        [{"id": "start", "label": "▶ 시작하기", "action": "start", "style": "primary"}]"""
        if self.status == "idle":
            return [{"id": "start", "label": "▶ 시작하기", "action": "start", "style": "primary"}]
        if self.status == "result":
            return [{"id": "start", "label": "🔁 다시 하기", "action": "start", "style": "primary"}]
        return [{"id": "end", "label": "⏹ 게임 종료", "action": "end", "style": "ghost"}]

    # --- 화면에 보낼 상태 --------------------------------------------------
    def get_host_state(self, now) -> dict:
        """무대 전광판에 보낼 게임 상태."""
        return {}

    def get_player_public(self, now) -> dict:
        """모든 참가자에게 공통으로 보낼 게임 상태 (정답은 reveal 전에는 넣지 말 것!)."""
        return {"status": self.status}

    def get_player_state(self, player, now) -> dict:
        """이 참가자에게만 보여 줄 개인 상태 (내가 냈는지, 내가 받은 점수 등)."""
        return {}

    # --- 메타 ---------------------------------------------------------------
    def meta(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "emoji": self.emoji,
            "description": self.description,
            "order": self.order,
            "color": self.color,
        }
