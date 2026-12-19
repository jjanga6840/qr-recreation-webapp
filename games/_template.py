"""📋 새 게임을 만들 때 복사해서 쓰는 템플릿 (파일 이름이 `_` 로 시작해서 자동 등록에서는 빠집니다).

사용법 (3단계)
1) 이 파일을 복사해서 `games/son_deulgi.py` 처럼 `_` 없이 영문 파일 이름으로 저장
2) 아래 id / name / emoji / description 과 게임 로직을 내 게임에 맞게 수정
3) 서버를 다시 시작 → 무대 화면 '게임 선택' 패널에 자동으로 나타납니다!

- 점수 주기: self.room.add_score(player, 10, "이유")
- 화면에 보낼 값: get_host_state() / get_player_public() / get_player_state()
  * 아래처럼 headline·big·sub·rows·message·actionLabel 같은 **공통 필드**만 채우면
    무대 화면과 관객 폰 모두 기본 UI로 자동 표시됩니다 (JS 수정 필요 없음).
  * 전용 연출을 원하면 static/js/host.js · play.js 에 게임 id 별 렌더러를 추가하면 됩니다.
"""
from __future__ import annotations

from games.base import GameBase, ms


class TemplateGame(GameBase):
    id = "template_game"            # 고유 영문 id
    name = "손들기 예제"             # 무대/폰에 보이는 이름
    emoji = "🙋"
    description = "버튼을 누르면 점수를 얻는 예제 게임"
    order = 99                      # 게임 선택 패널에서의 순서
    color = "#a78bfa"

    # MC가 바꿀 옵션이 있으면 여기에 (없으면 그대로 두세요)
    default_options = {}
    option_defs = []

    def __init__(self, room):
        super().__init__(room)
        self.status = "idle"
        self.pressed: dict[str, float] = {}     # token -> 누른 시각
        self.order_list: list[str] = []         # 누른 순서
        self.ends_at = None

    # ---- MC: 시작 버튼 ----------------------------------------------------
    def start(self, now):
        self.status = "running"
        self.pressed = {}
        self.order_list = []
        self.ends_at = now + 10                  # 10초 동안 진행
        self.touch()
        return {"ok": True}

    # ---- 서버가 0.1초마다 호출: 타이머 처리 --------------------------------
    def tick(self, now):
        if self.status == "running" and self.ends_at and now >= self.ends_at:
            self.status = "result"
            self.touch()
            return True
        return False

    # ---- 관객 폰에서 버튼을 눌렀을 때 (data = {"type": "poke"}) ------------
    def handle_input(self, player, data, now):
        if self.status != "running":
            return {"ok": False, "message": "지금은 누를 수 없어요"}
        if player.token in self.pressed:
            return {"ok": True, "already": True}
        self.pressed[player.token] = now
        idx = len(self.order_list)
        self.order_list.append(player.token)
        points = max(10, 100 - idx * 10)          # 1번째 100점, 2번째 90점 ...
        self.room.add_score(player, points, f"손들기 {idx + 1}번째")
        self.touch()
        return {"ok": True, "points": points}

    # ---- 무대 전광판에 보낼 상태 ------------------------------------------
    def get_host_state(self, now):
        rows = []
        for i, token in enumerate(self.order_list[:10], 1):
            p = self.room.participants.get(token)
            if p:
                rows.append({"label": f"{i}. {p.nickname}", "value": f"{max(10, 100 - (i - 1) * 10)}점"})
        return {
            "status": self.status,
            "endsAt": ms(self.ends_at),
            "headline": "🙋 버튼을 눌러 점수를 확보하세요!",
            "big": f"{len(self.order_list)}명 참여",
            "sub": "10초 안에 먼저 누를수록 높은 점수!" if self.status == "running" else "끝!",
            "rows": rows,
        }

    # ---- 모든 관객에게 공통으로 보내는 상태 (정답/비밀 정보 금지) ----------
    def get_player_public(self, now):
        return {
            "status": self.status,
            "endsAt": ms(self.ends_at),
            "headline": "🙋 손들기!",
            "message": "버튼을 눌러라!" if self.status == "running" else "시작을 기다리는 중...",
        }

    # ---- 이 관객에게만 보여 줄 상태 ---------------------------------------
    def get_player_state(self, player, now):
        pressed = player.token in self.pressed
        return {
            "actionLabel": "🙋 누르기" if not pressed else "✅ 완료!",
            "actionType": "poke",
            "pressed": pressed,
            "big": f"{len(self.order_list)}명 누름",
        }
