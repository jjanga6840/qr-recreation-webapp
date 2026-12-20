"""🎳 모션 볼링 (Motion Bowling) — 폰을 휘둘러 볼링공을 굴리는 무대 게임!

- 팀전 ON: 팀마다 레인 1개(최대 6팀). 같은 프레임에서 모든 팀이 자기 레인에서 동시에 투구한다.
  팀 대표를 따로 정하지 않고, 그 팀 레인이 비어 있을 때 먼저 던진 팀원이 투구한다.
- 개인전: 참가자마다 자기 레인. 무대에는 최대 6레인이 보이고(투구하면 그 참가자 레인으로 교체),
  모든 참가자가 남을 기다리지 않고 자기 차례에 바로 투구할 수 있다.
- 규칙: 프레임 3개(MC 옵션으로 1프레임 단판 선택 가능).
  · 1구에 핀 10개 모두 → STRIKE! +30점 (프레임 종료)
  · 2구째 남은 핀 모두 → SPARE! +20점
  · 그 외 → 넘어뜨린 핀 수만큼(핀당 1점, 최대 9점)
  · 3프레임 만점 90점.
- 투구: 폰 가속도 센서(휘두르기, motion) 또는 위로 스와이프/드래그(swipe) →
  서버로 {type:"throw", power:0..1, spin:-1..1, source:"motion"|"swipe"} 전송.
  서버가 값을 0..1 / -1..1 로 클램핑하고 (power, spin)만으로 결과를 결정적으로 계산한다.
  · 좋은 파워(0.60~1.0) + 정면(±0.20) → STRIKE
  · 너무 약하면(power<0.15) 거터, 너무 휘면(|spin|>~0.82) 거터
  · 그 밖에는 핀 위치와 공의 진로·파워로 넘어지는 핀 집합을 계산
  같은 입력이면 항상 같은 결과 → 모든 화면이 같은 공 궤적·핀 낙하를 재생한다.
- 안티 스팸: 레인마다 투구 후 2.3초 잠금, 프레임당 1·2구 규칙, 서버가 단계·프레임·잠금을 검증.
- 프레임 흐름: 카운트다운(3,2,1) → 투구(최대 20초, 전 레인 완료 시 조기 종료) → 3초 정리 → 다음 프레임 → 결과.
"""
from __future__ import annotations

import math
from collections import deque

from games.base import GameBase, ms

FRAMES_DEFAULT = 3
FRAME_CHOICES = (1, 3)
COUNTDOWN_SECONDS = 3.0
FRAME_TIME_LIMIT = 20.0
NEXT_FRAME_DELAY = 3.0
ROLL_LOCK_SECONDS = 2.3
MAX_STAGE_LANES = 6
STRIKE_POINTS = 30
SPARE_POINTS = 20

GUTTER_POWER = 0.15          # 이보다 약하면 공이 힘없이 굴러 거터
SWEET_POWER_MIN = 0.60       # 스트라이크 스위트존(파워)
SWEET_ANGLE = 0.20           # 스트라이크 스위트존(좌우 각도)
IMPACT_SCALE = 2.15          # spin(-1..1) → 핀 지점 좌우 위치(핀 간격 단위)
GUTTER_X = 1.76              # 핀 지점 좌우 위치가 이보다 바깥이면 거터
HOOK_SCALE = 0.12            # 뒤로 갈수록 더 휘는 양
POWER_OFF_ANGLE = 0.82       # 각도가 클수록 핀 파동이 줄어드는 기준

LANE_COLORS = ["#38bdf8", "#f472b6", "#fbbf24", "#34d399", "#a78bfa", "#fb7185"]
LANE_DARK_TEXT = "#111527"

# 핀 번호 1..10 (인덱스 0..9): (앞줄부터 row, 좌우 위치 px: 핀 간격 단위)
PIN_LAYOUT = [
    (0, 0.0),                                    # 1번 핀 (헤드핀)
    (1, -0.5), (1, 0.5),                         # 2, 3
    (2, -1.0), (2, 0.0), (2, 1.0),               # 4, 5, 6
    (3, -1.5), (3, -0.5), (3, 0.5), (3, 1.5),    # 7, 8, 9, 10
]


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def resolve_roll(standing, power, spin, ball):
    """(power, spin, ball)로 이번 투구의 결과를 결정적으로 계산한다.

    standing: 길이 10 bool 리스트 (True = 서 있는 핀), 인덱스 0..9 = 1..10번 핀
    power: 0..1, spin: -1..1 (음수 왼쪽 · 양수 오른쪽), ball: 1 또는 2
    """
    power = _clamp(float(power), 0.0, 1.0)
    spin = _clamp(float(spin), -1.0, 1.0)
    standing_idx = [i for i, up in enumerate(standing) if up]
    x0 = spin * IMPACT_SCALE
    hook = spin * HOOK_SCALE

    gutter = False
    weak = False
    if power < GUTTER_POWER:
        gutter, weak = True, True
    elif abs(x0) > GUTTER_X:
        gutter = True

    knocked: list[int] = []
    if not gutter:
        sweet = (
            ball == 1 and len(standing_idx) == 10
            and power >= SWEET_POWER_MIN and abs(spin) <= SWEET_ANGLE
        )
        if sweet:
            knocked = list(standing_idx)
        else:
            base = 0.28 + 0.36 * power
            spread = max(0.0, power - 0.32) * 1.45
            off = min(1.0, abs(spin) / POWER_OFF_ANGLE)
            spread *= (1.0 - 0.18 * off)
            for i in standing_idx:
                row, px = PIN_LAYOUT[i]
                path_x = x0 + hook * row
                reach = base + spread * row
                if abs(px - path_x) <= reach:
                    knocked.append(i)

    knocked_set = set(knocked)
    remaining = [bool(up) and i not in knocked_set for i, up in enumerate(standing)]
    k = len(knocked)
    remaining_count = sum(1 for u in remaining if u)
    strike = bool(ball == 1 and k >= 10 and remaining_count == 0)
    spare = bool(ball == 2 and k > 0 and remaining_count == 0)

    if strike:
        label = "STRIKE"
    elif spare:
        label = "SPARE"
    elif gutter:
        label = "GUTTER"
    elif k == 0:
        label = "MISS"
    else:
        label = "PIN"

    return {
        "knocked": knocked,
        "remaining": remaining,
        "knockedCount": k,
        "strike": strike,
        "spare": spare,
        "gutter": gutter,
        "weak": weak,
        "label": label,
        "x": round(x0, 3),
        "hook": round(hook, 3),
        "power": round(power, 3),
        "spin": round(spin, 3),
        "ball": ball,
        "gutterSide": (1 if x0 >= 0 else -1) if gutter else 0,
    }


class BowlingGame(GameBase):
    id = "bowling"
    name = "볼링"
    emoji = "🎳"
    description = "폰을 휘둘러 볼링공을 굴려요! 3프레임 · 스트라이크 30점 · 만점 90점"
    order = 12
    color = "#ffce63"

    default_options = {"frames": FRAMES_DEFAULT}
    option_defs = [
        {"key": "frames", "label": "프레임 수", "choices": [
            {"value": 3, "label": "3프레임 (90점 만점)"},
            {"value": 1, "label": "1프레임 (단판승부)"},
        ]},
    ]

    def __init__(self, room):
        super().__init__(room)
        self.status = "idle"          # idle | running | done
        self.round = 0
        self.total_rounds = 1
        self.total_frames = self._frames_option()
        self.frame = 0
        self.phase = "idle"           # idle | countdown | play | between | done
        self.mode = "solo"            # solo | team
        self.started_at = None
        self.countdown_ends_at = None
        self.frame_ends_at = None
        self.frame_closed_at = None
        self.next_frame_at = None
        self.finished_at = None
        self.lanes: dict[str, dict] = {}
        self.slot_keys: list[str | None] = []
        self._lane_seq = 0
        self.roll_seq = 0
        self.recent_rolls: deque = deque(maxlen=12)
        self.results: list[dict] = []
        self.winner_team = None
        self.mvp = None

    # ---------------------------------------------------------------- options
    def _frames_option(self):
        try:
            v = int(self.options.get("frames", FRAMES_DEFAULT))
        except (TypeError, ValueError):
            return FRAMES_DEFAULT
        return v if v in FRAME_CHOICES else FRAMES_DEFAULT

    def set_option(self, key, value):
        res = super().set_option(key, value)
        if res.get("ok"):
            self.total_frames = self._frames_option()
            self.touch()
        return res

    # ---------------------------------------------------------------- helpers
    def _online(self):
        return sorted(
            [p for p in self.room.participants.values() if p.online and p.sids],
            key=lambda p: p.order,
        )

    def _team_public(self, p):
        if not self.room.team_mode or not p.team_id:
            return None
        t = self.room.find_team(p.team_id)
        return self.room.public_team(t) if t is not None else None

    @staticmethod
    def _mark(k):
        if k >= 10:
            return "X"
        if k <= 0:
            return "-"
        return str(k)

    def _create_lane(self, key, name, color, text_color, is_team, team=None, owner=None):
        self._lane_seq += 1
        frames = [{"rolls": [], "marks": [], "score": None, "done": False}
                  for _ in range(self.total_frames)]
        lane = {
            "key": key, "name": name, "color": color, "textColor": text_color,
            "isTeam": is_team, "team": team, "owner": owner,
            "order": self._lane_seq, "slot": None,
            "frames": frames, "total": 0,
            "standing": [True] * 10, "ball": 1, "frame_done": False,
            "locked_until": 0.0, "last_throw_at": 0.0, "last_roll": None,
            "throws": 0, "strikes": 0, "spares": 0, "throwers": {},
        }
        self.lanes[key] = lane
        return lane

    def _fill_past_frames(self, lane):
        """중간에 합류한 레인: 지나간 프레임은 미투구(0점)로 채운다."""
        for i in range(max(0, self.frame - 1)):
            fr = lane["frames"][i]
            if not fr["done"] and not fr["rolls"]:
                fr["marks"] = ["-"]
                fr["score"] = 0
                fr["done"] = True

    def _assign_slot(self, lane, now):
        key = lane["key"]
        if key in self.slot_keys:
            lane["slot"] = self.slot_keys.index(key)
            return lane["slot"]
        if len(self.slot_keys) < MAX_STAGE_LANES:
            self.slot_keys.append(key)
        else:
            pick, pick_t = None, None
            for i, k in enumerate(self.slot_keys):
                other = self.lanes.get(k)
                if other is None:
                    pick = i
                    break
                if now < other["locked_until"]:
                    continue
                if pick_t is None or other["last_throw_at"] < pick_t:
                    pick, pick_t = i, other["last_throw_at"]
            if pick is None:
                pick = 0
            old_key = self.slot_keys[pick]
            if old_key in self.lanes:
                self.lanes[old_key]["slot"] = None
            self.slot_keys[pick] = key
        lane["slot"] = self.slot_keys.index(key)
        return lane["slot"]

    def _recalc_total(self, lane):
        lane["total"] = sum((fr["score"] or 0) for fr in lane["frames"] if fr["done"])

    def _lane_for_player(self, player, now, create=True):
        if self.mode == "team":
            t = self.room.find_team(player.team_id)
            if t is None:
                return None
            key = "team:" + t["id"]
            lane = self.lanes.get(key)
            if lane is None and create:
                pub = self.room.public_team(t)
                lane = self._create_lane(key, t["name"], t["color"], t["textColor"], True, team=pub)
                self._fill_past_frames(lane)
                self._assign_slot(lane, now)
            return lane
        key = "p:" + player.token
        lane = self.lanes.get(key)
        if lane is None and create:
            color = LANE_COLORS[len(self.lanes) % len(LANE_COLORS)]
            lane = self._create_lane(key, player.nickname, color, LANE_DARK_TEXT, False, owner=player.token)
            self._fill_past_frames(lane)
            self._assign_slot(lane, now)
        return lane

    def _all_done(self):
        return bool(self.lanes) and all(l["frame_done"] for l in self.lanes.values())

    def _representative(self, lane):
        if not lane["throwers"]:
            return lane["owner"]
        best_tok, best_n, best_order = None, -1, 10**9
        for tok, n in lane["throwers"].items():
            p = self.room.participants.get(tok)
            order = p.order if p else 10**9
            if n > best_n or (n == best_n and order < best_order):
                best_tok, best_n, best_order = tok, n, order
        return best_tok

    def _rank_now(self, lane):
        if lane is None or lane["throws"] <= 0:
            return None
        ranked = sorted(
            [l for l in self.lanes.values() if l["throws"] > 0],
            key=lambda l: (-l["total"], -l["strikes"], -l["spares"], l["order"]),
        )
        for i, l in enumerate(ranked, 1):
            if l["key"] == lane["key"]:
                return i
        return None

    # -------------------------------------------------------------------- MC
    def start(self, now):
        if self.status == "running":
            return {"ok": False, "message": "이미 볼링이 진행 중이에요"}
        online = self._online()
        if not online:
            return {"ok": False, "message": "접속 중인 참가자가 없어요"}
        self.total_frames = self._frames_option()
        self.round += 1
        self.lanes = {}
        self.slot_keys = []
        self._lane_seq = 0
        self.roll_seq = 0
        self.recent_rolls.clear()
        self.results = []
        self.winner_team = None
        self.mvp = None
        self.finished_at = None
        self.frame_closed_at = None
        self.started_at = now
        self.frame = 1
        self.phase = "countdown"
        self.countdown_ends_at = now + COUNTDOWN_SECONDS
        self.frame_ends_at = self.countdown_ends_at + FRAME_TIME_LIMIT
        self.next_frame_at = None

        team_lanes = 0
        if self.room.team_mode and self.room.teams:
            online_team_ids = {p.team_id for p in online if p.team_id}
            for t in self.room.teams:
                if t["id"] not in online_team_ids:
                    continue
                pub = self.room.public_team(t)
                lane = self._create_lane("team:" + t["id"], t["name"], t["color"], t["textColor"], True, team=pub)
                self._assign_slot(lane, now)
                team_lanes += 1
        self.mode = "team" if team_lanes else "solo"
        if self.mode == "solo":
            self.lanes = {}
            self.slot_keys = []
            self._lane_seq = 0
            for p in online[:MAX_STAGE_LANES]:
                color = LANE_COLORS[self._lane_seq % len(LANE_COLORS)]
                lane = self._create_lane("p:" + p.token, p.nickname, color, LANE_DARK_TEXT, False, owner=p.token)
                self._assign_slot(lane, now)
        self.status = "running"
        self.touch()
        return {"ok": True, "round": self.round, "mode": self.mode,
                "frames": self.total_frames, "lanes": len(self.lanes)}

    def tick(self, now) -> bool:
        if self.status != "running":
            return False
        changed = False
        if self.phase == "countdown" and now >= self.countdown_ends_at:
            self.phase = "play"
            self.frame_ends_at = self.countdown_ends_at + FRAME_TIME_LIMIT
            changed = True
        if self.phase == "play":
            if now >= self.frame_ends_at or self._all_done():
                self._close_frame(now)
                changed = True
        if self.phase == "between" and now >= self.next_frame_at:
            if self.frame < self.total_frames:
                self.frame += 1
                self.phase = "countdown"
                self.countdown_ends_at = now + COUNTDOWN_SECONDS
                self.frame_ends_at = self.countdown_ends_at + FRAME_TIME_LIMIT
                self.next_frame_at = None
                for lane in self.lanes.values():
                    self._reset_lane_frame(lane)
            else:
                self._finish(now)
            changed = True
        return changed

    def end(self, now):
        if self.status == "running":
            self._finish(now)
            return {"ok": True}
        if self.status == "done":
            return {"ok": True}
        return super().end(now)

    def handle_action(self, action, payload, now):
        if action == "next" and self.status == "done":
            return self.start(now)
        if action == "skip" and self.status == "running":
            if self.phase == "countdown":
                self.countdown_ends_at = now
                self.phase = "play"
                self.frame_ends_at = now + FRAME_TIME_LIMIT
                self.touch()
                return {"ok": True, "phase": self.phase}
            if self.phase == "play":
                self._close_frame(now)
                return {"ok": True, "phase": self.phase}
            if self.phase == "between":
                self.next_frame_at = now
                self.tick(now)
                return {"ok": True, "phase": self.phase}
        return super().handle_action(action, payload, now)

    def _reset_lane_frame(self, lane):
        lane["standing"] = [True] * 10
        lane["ball"] = 1
        lane["frame_done"] = False
        lane["locked_until"] = 0.0
        lane["last_roll"] = None
        fi = self.frame - 1
        if 0 <= fi < len(lane["frames"]) and not lane["frames"][fi]["done"]:
            lane["frames"][fi]["rolls"] = []
            lane["frames"][fi]["marks"] = []
            lane["frames"][fi]["score"] = None

    def _close_open_frame_entries(self, now):
        """진행 중인 프레임 중 끝나지 않은 레인을 지금까지 결과로 마감한다."""
        fi = self.frame - 1
        if fi < 0:
            return
        for lane in self.lanes.values():
            fr = lane["frames"][fi] if fi < len(lane["frames"]) else None
            if fr is not None and not fr["done"]:
                rolls = fr["rolls"]
                if rolls:
                    fr["score"] = sum(rolls)
                    fr["marks"] = [self._mark(r) for r in rolls]
                else:
                    fr["score"] = 0
                    fr["marks"] = ["-"]
                fr["done"] = True
            lane["frame_done"] = True
            lane["locked_until"] = 0.0
            self._recalc_total(lane)

    def _close_frame(self, now):
        self._close_open_frame_entries(now)
        self.phase = "between"
        self.frame_closed_at = now
        self.next_frame_at = now + NEXT_FRAME_DELAY
        self.touch()

    def _finish(self, now):
        if self.status == "done":
            return
        if self.status == "running":
            self._close_open_frame_entries(now)
        self.finished_at = now
        ranked = sorted(
            [l for l in self.lanes.values() if l["throws"] > 0 or l["total"] > 0],
            key=lambda l: (-l["total"], -l["strikes"], -l["spares"], l["order"]),
        )
        self.results = []
        for i, lane in enumerate(ranked, 1):
            lane["rank"] = i
            rep_tok = self._representative(lane)
            rep = self.room.participants.get(rep_tok) if rep_tok else None
            pts = int(lane["total"])
            if pts > 0:
                target = rep
                if target is None and not lane["isTeam"]:
                    target = self.room.participants.get(lane["owner"])
                if target is not None:
                    reason = f"볼링 {self.round}회 {lane['name']} {pts}점"
                    self.room.add_score(target, pts, reason, now)
            self.results.append({
                "rank": i, "key": lane["key"], "name": lane["name"],
                "nickname": rep.nickname if rep is not None else (None if lane["isTeam"] else lane["name"]),
                "repToken": rep_tok, "repNickname": rep.nickname if rep is not None else None,
                "isTeam": lane["isTeam"], "team": lane["team"],
                "color": lane["color"], "textColor": lane["textColor"],
                "total": pts,
                "frames": [list(fr["marks"]) for fr in lane["frames"]],
                "scores": [fr["score"] for fr in lane["frames"]],
                "strikes": lane["strikes"], "spares": lane["spares"], "throws": lane["throws"],
                "points": pts,
            })
        self.winner_team = None
        self.mvp = None
        top = self.results[0] if self.results and self.results[0]["total"] > 0 else None
        if top is not None:
            if self.mode == "team":
                self.winner_team = {
                    "id": (top["team"] or {}).get("id"),
                    "name": top["name"],
                    "color": top["color"],
                    "textColor": top["textColor"],
                    "total": top["total"],
                    "rank": 1,
                }
            self.mvp = {"token": top["repToken"], "nickname": top["nickname"] or top["name"],
                        "team": top["team"] if self.mode == "team" else None, "value": top["total"]}
        self.phase = "done"
        self.status = "done"
        self.touch()

    # ---------------------------------------------------------------- player
    def handle_input(self, player, data, now):
        typ = data.get("type")
        if typ != "throw":
            return {"ok": False, "error": "unknown_input"}
        if self.status != "running":
            return {"ok": False, "error": "not_running", "message": "지금은 투구할 수 없어요"}
        if self.phase == "countdown":
            return {"ok": False, "error": "countdown", "message": "3, 2, 1... 곧 시작! 잠깐만요",
                    "retryIn": round(max(0.0, (self.countdown_ends_at or now) - now), 2)}
        if self.phase != "play":
            return {"ok": False, "error": "between", "message": "프레임 정리 중이에요! 잠시만요"}

        raw_power = data.get("power")
        raw_spin = data.get("spin", 0)
        if isinstance(raw_power, bool) or not isinstance(raw_power, (int, float)):
            return {"ok": False, "error": "bad_power", "message": "파워 값이 올바르지 않아요"}
        if isinstance(raw_spin, bool) or not isinstance(raw_spin, (int, float)):
            return {"ok": False, "error": "bad_spin", "message": "방향 값이 올바르지 않아요"}
        if not math.isfinite(float(raw_power)):
            return {"ok": False, "error": "bad_power", "message": "파워 값이 올바르지 않아요"}
        if not math.isfinite(float(raw_spin)):
            return {"ok": False, "error": "bad_spin", "message": "방향 값이 올바르지 않아요"}
        power = round(_clamp(float(raw_power), 0.0, 1.0), 3)
        spin = round(_clamp(float(raw_spin), -1.0, 1.0), 3)
        source = str(data.get("source") or "swipe")
        if source not in ("motion", "swipe"):
            source = "swipe"

        lane = self._lane_for_player(player, now, create=True)
        if lane is None:
            return {"ok": False, "error": "no_team", "message": "먼저 내 팀을 골라 주세요!"}
        if lane["frame_done"]:
            return {"ok": False, "error": "frame_done", "message": "이번 프레임은 끝났어요! 다음 프레임을 기다려요"}
        if now < lane["locked_until"]:
            return {"ok": False, "error": "rolling", "message": "공이 굴러가는 중이에요!",
                    "retryIn": round(lane["locked_until"] - now, 2)}

        fi = self.frame - 1
        fr = lane["frames"][fi]
        ball = lane["ball"]
        res = resolve_roll(lane["standing"], power, spin, ball)
        k = res["knockedCount"]
        remaining = res["remaining"]
        strike, spare = res["strike"], res["spare"]

        fr["rolls"].append(k)
        if strike:
            fr["marks"] = ["X"]
            fr["score"] = STRIKE_POINTS
            fr["done"] = True
            lane["strikes"] += 1
            lane["frame_done"] = True
        elif ball == 1:
            fr["marks"] = [self._mark(k)]
            fr["score"] = None
            lane["ball"] = 2
        else:
            fr["marks"].append("/" if spare else self._mark(k))
            if spare:
                fr["score"] = SPARE_POINTS
                lane["spares"] += 1
            else:
                fr["score"] = sum(fr["rolls"])
            fr["done"] = True
            lane["frame_done"] = True
        lane["standing"] = remaining
        self._recalc_total(lane)

        lane["locked_until"] = now + ROLL_LOCK_SECONDS
        lane["last_throw_at"] = now
        lane["throws"] += 1
        lane["throwers"][player.token] = lane["throwers"].get(player.token, 0) + 1
        self.roll_seq += 1

        gained = fr["score"] if fr["score"] is not None else k
        event = {
            "seq": self.roll_seq, "ts": ms(now), "laneKey": lane["key"], "slot": lane["slot"],
            "token": player.token, "nickname": player.nickname,
            "team": lane["team"] if lane["isTeam"] else None,
            "color": lane["color"], "frame": self.frame, "ball": ball,
            "power": power, "spin": spin, "source": source,
            "x": res["x"], "hook": res["hook"], "gutterSide": res["gutterSide"],
            "knocked": res["knocked"], "knockedCount": k, "gutter": res["gutter"],
            "strike": strike, "spare": spare, "label": res["label"], "points": gained,
            "frameScore": fr["score"], "total": lane["total"],
            "remaining": sum(1 for u in remaining if u), "frameDone": lane["frame_done"],
        }
        lane["last_roll"] = event
        self.recent_rolls.append(event)
        self.touch()
        return {
            "ok": True, "seq": self.roll_seq, "label": res["label"],
            "knocked": res["knocked"], "knockedCount": k,
            "strike": strike, "spare": spare, "gutter": res["gutter"],
            "ball": ball, "frame": self.frame, "source": source,
            "power": power, "spin": spin,
            "frameScore": fr["score"], "frameMarks": list(fr["marks"]),
            "total": lane["total"], "frameDone": lane["frame_done"],
            "standing": [bool(u) for u in lane["standing"]],
            "remaining": sum(1 for u in lane["standing"] if u),
            "lockedUntil": ms(lane["locked_until"]),
        }

    # ---------------------------------------------------------------- states
    def _base_state(self):
        running = self.status == "running"
        if running:
            phase = self.phase
        elif self.status == "done":
            phase = "done"
        else:
            phase = "idle"
        return {
            "status": self.status, "round": self.round, "mode": self.mode, "phase": phase,
            "frame": self.frame, "totalFrames": self.total_frames,
            "countdownEndsAt": ms(self.countdown_ends_at) if running else None,
            "frameEndsAt": ms(self.frame_ends_at) if running else None,
            "frameStartedAt": ms(self.countdown_ends_at) if running else None,
            "startedAt": ms(self.started_at),
            "nextFrameAt": ms(self.next_frame_at) if (running and self.phase == "between") else None,
            "finishedAt": ms(self.finished_at),
            "countdownSeconds": COUNTDOWN_SECONDS,
            "frameTimeLimitMs": int(FRAME_TIME_LIMIT * 1000),
            "rollLockMs": int(ROLL_LOCK_SECONDS * 1000),
            "strikePoints": STRIKE_POINTS, "sparePoints": SPARE_POINTS,
            "maxTotal": self.total_frames * STRIKE_POINTS,
            "seq": self.roll_seq,
        }

    def _lane_view(self, lane, now):
        running = self.status == "running"
        frames = [{"marks": list(fr["marks"]), "score": fr["score"], "done": fr["done"]}
                  for fr in lane["frames"]]
        if self.status == "idle":
            lstatus = "idle"
        elif self.status == "done":
            lstatus = "done"
        elif self.phase == "countdown":
            lstatus = "wait"
        elif lane["frame_done"]:
            lstatus = "done"
        elif now < lane["locked_until"]:
            lstatus = "rolling"
        else:
            lstatus = "ready"
        locked = bool(running and now < lane["locked_until"])
        return {
            "key": lane["key"], "slot": lane["slot"], "name": lane["name"],
            "color": lane["color"], "textColor": lane["textColor"], "isTeam": lane["isTeam"],
            "team": lane["team"],
            "frames": frames,
            "frameIndex": max(0, self.frame - 1),
            "total": lane["total"], "ball": lane["ball"],
            "standing": [bool(u) for u in lane["standing"]],
            "standingCount": sum(1 for u in lane["standing"] if u),
            "frameDone": bool(lane["frame_done"]),
            "lockedUntil": ms(lane["locked_until"]) if locked else None,
            "locked": locked,
            "status": lstatus,
            "lastRoll": lane["last_roll"],
            "throws": lane["throws"], "strikes": lane["strikes"], "spares": lane["spares"],
            "rank": lane.get("rank"),
        }

    def _placeholder_view(self, player, team):
        in_team = bool(self.room.team_mode and team is not None)
        if in_team:
            key, name, color, text, is_team = "team:" + team["id"], team["name"], team["color"], team["textColor"], True
        else:
            key = "p:" + player.token
            name = player.nickname
            color = LANE_COLORS[(player.order - 1) % len(LANE_COLORS)]
            text, is_team = LANE_DARK_TEXT, False
        lstatus = "wait" if self.status == "running" else self.status
        return {
            "key": key, "slot": None, "name": name, "color": color, "textColor": text,
            "isTeam": is_team, "team": team if in_team else None,
            "frames": [{"marks": [], "score": None, "done": False} for _ in range(self.total_frames)],
            "frameIndex": max(0, self.frame - 1), "total": 0, "ball": 1,
            "standing": [True] * 10, "standingCount": 10, "frameDone": False,
            "lockedUntil": None, "locked": False, "status": lstatus,
            "lastRoll": None, "throws": 0, "strikes": 0, "spares": 0, "rank": None,
        }

    def _preview_lanes(self):
        rows = []
        if self.room.team_mode and self.room.teams:
            for t in self.room.teams[:MAX_STAGE_LANES]:
                rows.append((t["name"], t["color"], t["textColor"], True, self.room.public_team(t)))
        else:
            for p in self._online()[:MAX_STAGE_LANES]:
                rows.append((p.nickname, LANE_COLORS[(p.order - 1) % len(LANE_COLORS)], LANE_DARK_TEXT, False, None))
        if not rows:
            for i in range(3):
                rows.append((f"{i + 1}레인", LANE_COLORS[i % len(LANE_COLORS)], LANE_DARK_TEXT, False, None))
        out = []
        for i, (name, color, text, is_team, team) in enumerate(rows):
            out.append({
                "key": f"preview:{i}", "slot": i, "name": name, "color": color,
                "textColor": text, "isTeam": is_team, "team": team,
                "frames": [{"marks": [], "score": None, "done": False} for _ in range(self.total_frames)],
                "frameIndex": 0, "total": 0, "ball": 1,
                "standing": [True] * 10, "standingCount": 10,
                "frameDone": False, "lockedUntil": None, "locked": False,
                "status": "idle", "lastRoll": None, "throws": 0, "strikes": 0, "spares": 0, "rank": None,
            })
        return out

    def get_host_state(self, now):
        st = self._base_state()
        st["recentRolls"] = list(self.recent_rolls)[-8:]
        if self.status == "idle":
            st["frame"] = 0
            st["lanes"] = self._preview_lanes()
            st["results"] = []
            st["winnerTeam"] = None
            st["mvp"] = None
            st["laneCount"] = 0
            return st
        lanes = []
        for key in self.slot_keys:
            lane = self.lanes.get(key)
            if lane is None:
                continue
            view = self._lane_view(lane, now)
            view["slot"] = len(lanes)
            lanes.append(view)
        st["lanes"] = lanes[:MAX_STAGE_LANES]
        st["laneCount"] = len(self.lanes)
        if self.status == "done":
            st["results"] = self.results[:12]
            st["resultsTotal"] = len(self.results)
            st["winnerTeam"] = self.winner_team
            st["mvp"] = self.mvp
        else:
            st["results"] = []
            st["winnerTeam"] = None
            st["mvp"] = None
        return st

    def get_player_public(self, now):
        st = self._base_state()
        if self.status == "done":
            st["results"] = [
                {"rank": r["rank"], "name": r["name"], "nickname": r["nickname"], "total": r["total"],
                 "isTeam": r["isTeam"], "team": r["team"], "color": r["color"],
                 "textColor": r["textColor"], "frames": r["frames"]}
                for r in self.results[:8]
            ]
            st["winnerTeam"] = self.winner_team
            st["mvp"] = self.mvp
        return st

    def get_player_state(self, player, now):
        lane = self._lane_for_player(player, now, create=False) if self.status in ("running", "done") else None
        team = self._team_public(player)
        view = self._lane_view(lane, now) if lane is not None else self._placeholder_view(player, team)

        reason = None
        if self.status == "idle":
            reason = "idle"
        elif self.status == "done":
            reason = "done"
        elif self.phase == "countdown":
            reason = "countdown"
        elif self.phase == "between":
            reason = "between"
        elif self.mode == "team" and team is None:
            reason = "no_team"
        elif view["frameDone"]:
            reason = "frame_done"
        elif view["locked"]:
            reason = "rolling"
        active = reason is None

        res = next((r for r in self.results if lane is not None and r["key"] == lane["key"]), None)
        won = False
        team_won = False
        if self.status == "done":
            if self.mode == "team":
                team_won = bool(self.winner_team is not None and team is not None
                                and self.winner_team.get("id") == team.get("id"))
                won = team_won
            else:
                won = bool(res is not None and res["rank"] == 1 and res["total"] > 0)
        return {
            "active": active, "canThrow": active, "reason": reason,
            "lane": view, "frames": view["frames"], "total": view["total"],
            "frameDone": view["frameDone"],
            "myThrows": lane["throws"] if lane is not None else 0,
            "rankNow": self._rank_now(lane),
            "rank": res["rank"] if res is not None else None,
            "points": res["total"] if res is not None else 0,
            "mePoints": res["total"] if res is not None else 0,
            "won": won, "teamWon": team_won,
            "mode": self.mode,
        }

    def get_controls(self, now):
        if self.status == "idle":
            return [{"id": "start", "label": "🎳 볼링 시작!", "action": "start", "style": "primary"}]
        if self.status == "running":
            return [
                {"id": "skip", "label": "⏭ 건너뛰기", "action": "skip", "style": "ghost"},
                {"id": "end", "label": "⏹ 게임 종료", "action": "end", "style": "ghost"},
            ]
        if self.status == "done":
            return [{"id": "start", "label": "🔁 다시 하기", "action": "start", "style": "primary"}]
        return [{"id": "start", "label": "🎳 볼링 시작!", "action": "start", "style": "primary"}]
