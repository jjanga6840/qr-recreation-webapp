"""방(Room) 하나의 상태 — 참가자·점수·현재 게임·전광판 탄막을 관리한다."""
from __future__ import annotations

import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from engine import profanity
from games import index as game_registry

# --- 상수 ------------------------------------------------------------------
DANMAKU_COOLDOWN = 2.0          # 한 사람이 연속으로 보낼 수 있는 간격(초)
DANMAKU_MAX_LEN = 30            # 탄막 최대 글자 수
DANMAKU_MIN_INTERVAL = 0.85     # 전체 탄막이 화면에 나오는 최소 간격(초) — 도배 방지
DANMAKU_QUEUE_MAX = 24          # 대기열 최대
MAX_PLAYERS = 500               # 방 최대 인원
HOST_THROTTLE = 0.15            # 무대 화면 갱신 주기(초)
PLAYER_THROTTLE = 0.30          # 폰 화면 갱신 주기(초)

DANMAKU_COLORS = [
    "#ffd166", "#ff6b6b", "#4ecdc4", "#a78bfa", "#f472b6",
    "#60a5fa", "#bef264", "#fb923c", "#22d3ee", "#ffffff",
]

# --- 팀전 ------------------------------------------------------------------
TEAM_MAX = 6                    # 방 최대 팀 수
TEAM_NAME_MAX_LEN = 12         # 팀 이름 최대 글자 수
DEFAULT_TEAMS = [("청팀", "#3b82f6"), ("백팀", "#f1f5f9")]
TEAM_PALETTE = ["#3b82f6", "#f1f5f9", "#ef4444", "#22c55e", "#f59e0b", "#a855f7", "#ec4899", "#14b8a6"]
TEAM_MEMBER_PREVIEW = 12       # 무대 순위표에 보여 줄 팀원 이름 최대 수


def contrast_text(color: str) -> str:
    """팀 색상 위에 올릴 글자색(밝은 색이면 어두운 글자, 아니면 흰 글자)."""
    h = str(color or "").lstrip("#")
    if len(h) != 6:
        return "#ffffff"
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return "#ffffff"
    lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255
    return "#0b1024" if lum > 0.62 else "#ffffff"


@dataclass
class Participant:
    token: str
    nickname: str
    order: int = 0
    score: int = 0
    joined_at: float = 0.0
    last_seen: float = 0.0
    sids: set = field(default_factory=set)
    last_danmaku_at: float = 0.0
    last_gain: dict | None = None
    team_id: str | None = None

    @property
    def online(self) -> bool:
        return bool(self.sids)


class Room:
    def __init__(self, code: str, emit_fn):
        self.code = code
        self.emit_fn = emit_fn  # emit_fn(event, payload, sid)
        self.lock = threading.RLock()
        self.created_at = time.time()

        self.participants: dict[str, Participant] = {}
        self._order = 0
        self.host_sids: set[str] = set()

        self.game = None
        self.game_id: str | None = None

        # 팀전 (team_mode=False 인 개인전에서는 완전히 잠겨 기존 동작 그대로)
        self.team_mode: bool = False
        self.teams: list[dict] = []      # [{"id": "t1", "name": "청팀", "color": "#3b82f6", ...}] 생성 순서
        self._team_seq: int = 0

        # 탄막
        self.danmaku_enabled: bool = True
        self.danmaku_seq: int = 0
        self.danmaku_queue: deque = deque()
        self._next_danmaku_at: float = 0.0

        # 게임 시작 전 점수 스냅샷 — '이 결과 취소'/'중단(점수 반영 안 함)' 때 되돌린다
        self._pre_start = None

        # 화면 갱신 제어
        self._host_pending = True
        self._player_pending = True
        self._last_host_emit = 0.0
        self._last_player_emit = 0.0

    # ------------------------------------------------------------------ dirty
    @property
    def dirty(self) -> bool:
        return self._host_pending or self._player_pending

    @dirty.setter
    def dirty(self, value: bool):
        if value:
            self._host_pending = True
            self._player_pending = True

    # ------------------------------------------------------------------ teams
    def find_team(self, team_id: str | None) -> dict | None:
        tid = str(team_id or "")
        for t in self.teams:
            if t["id"] == tid:
                return t
        return None

    @staticmethod
    def public_team(t: dict) -> dict:
        return {"id": t["id"], "name": t["name"], "color": t["color"], "textColor": t["textColor"]}

    def public_teams(self) -> list[dict]:
        """관객 입장 화면 등에 내려 줄 팀 목록 (팀전 ON일 때만)."""
        if not self.team_mode:
            return []
        return [self.public_team(t) for t in self.teams]

    def _clean_team_name(self, raw) -> tuple[str | None, str | None]:
        name = profanity.clean_text(str(raw or ""))
        name = "".join(ch for ch in name if ch.isprintable())
        name = " ".join(name.split()).strip()
        if not name:
            return None, "팀 이름을 입력해 주세요"
        if len(name) > TEAM_NAME_MAX_LEN:
            return None, f"팀 이름은 최대 {TEAM_NAME_MAX_LEN}자까지 입력할 수 있어요"
        if profanity.contains_profanity(name):
            return None, "🚫 사용할 수 없는 팀 이름이에요"
        return name, None

    def _team_name_taken(self, name: str, exclude_id: str | None = None) -> bool:
        low = name.lower()
        return any(t["name"].lower() == low and t["id"] != exclude_id for t in self.teams)

    def _next_team_color(self) -> str:
        used = {str(t.get("color", "")).lower() for t in self.teams}
        for c in TEAM_PALETTE:
            if c.lower() not in used:
                return c
        return TEAM_PALETTE[len(self.teams) % len(TEAM_PALETTE)]

    def _make_team(self, name: str, color: str | None = None) -> dict:
        self._team_seq += 1
        color = color or self._next_team_color()
        return {
            "id": f"t{self._team_seq}",
            "name": name,
            "color": color,
            "textColor": contrast_text(color),
        }

    def team_ranked(self) -> list[dict]:
        """팀 순위 — 팀 총점(= 소속 참가자 점수 합) 내림차순. 동점이면 같은 등수, 표시 순서는 팀 생성 순."""
        rows = []
        for idx, t in enumerate(self.teams):
            members = sorted(
                [p for p in self.participants.values() if p.team_id == t["id"]],
                key=lambda p: (-p.score, p.order),
            )
            rows.append({
                **self.public_team(t),
                "total": sum(p.score for p in members),
                "count": len(members),
                "online": sum(1 for p in members if p.online),
                "members": [{"nickname": p.nickname, "score": p.score} for p in members[:TEAM_MEMBER_PREVIEW]],
                "_order": idx,
            })
        rows.sort(key=lambda r: (-r["total"], r["_order"]))
        out: list[dict] = []
        last_total = None
        last_rank = 0
        for i, r in enumerate(rows, 1):
            rank = last_rank if (last_total is not None and r["total"] == last_total) else i
            r["rank"] = rank
            out.append(r)
            last_total = r["total"]
            last_rank = rank
        for r in out:
            r.pop("_order", None)
        return out

    def team_board(self) -> tuple[list[dict], list[dict]]:
        """(생성 순서 팀 목록 + 총점/등수, 총점 내림차순 팀 순위표)."""
        ranked = self.team_ranked()
        by_id = {r["id"]: r for r in ranked}
        teams_in_order = [dict(by_id[t["id"]]) for t in self.teams if t["id"] in by_id]
        return teams_in_order, ranked

    def _team_fields_for(self, p: Participant, ranked: list[dict]) -> dict:
        if not self.team_mode or not p.team_id:
            return {"teamId": None, "teamName": None, "teamColor": None, "teamTextColor": None,
                    "teamTotal": None, "teamRank": None, "teamCount": None}
        row = next((r for r in ranked if r["id"] == p.team_id), None)
        if row is None:
            return {"teamId": None, "teamName": None, "teamColor": None, "teamTextColor": None,
                    "teamTotal": None, "teamRank": None, "teamCount": None}
        return {
            "teamId": row["id"],
            "teamName": row["name"],
            "teamColor": row["color"],
            "teamTextColor": row["textColor"],
            "teamTotal": row["total"],
            "teamRank": row["rank"],
            "teamCount": row["count"],
        }

    def set_player_team(self, p: Participant, team_id, now: float) -> dict:
        """관객이 자기 팀을 직접 고르거나 바꾼다 (팀전 ON일 때만)."""
        if not self.team_mode:
            return {"ok": False, "error": "team_mode_off", "message": "지금은 개인전이에요"}
        t = self.find_team(team_id)
        if t is None:
            return {"ok": False, "error": "team_not_found", "message": "없는 팀이에요"}
        changed = p.team_id != t["id"]
        p.team_id = t["id"]
        self.dirty = True
        snapshot = self.player_payload(p, now)
        for sid in list(p.sids):
            self.emit_fn("state", snapshot, sid)
        return {"ok": True, "changed": changed, "teamId": t["id"], "teamName": t["name"]}

    # --------------------------------------------------------------- players
    def add_player(self, nickname: str, team_id: str | None = None):
        """새 참가자 등록. 반환: (participant, error_message)."""
        nick = profanity.clean_text(nickname)
        nick = "".join(ch for ch in nick if ch.isprintable()).strip()
        if not nick:
            return None, "닉네임을 입력해 주세요"
        if len(nick) > 10:
            return None, "닉네임은 최대 10자까지 입력할 수 있어요"
        if profanity.contains_profanity(nick):
            return None, "🚫 사용할 수 없는 닉네임이에요"
        if len(self.participants) >= MAX_PLAYERS:
            return None, "참가 인원이 가득 찼어요"
        low = nick.lower()
        for p in self.participants.values():
            if p.nickname.lower() == low:
                return None, "이미 사용 중인 닉네임이에요! 다른 이름으로 해 주세요"

        now = time.time()
        self._order += 1
        tid = str(team_id or "") or None
        if tid is not None and (not self.team_mode or self.find_team(tid) is None):
            tid = None
        p = Participant(token=secrets.token_urlsafe(12), nickname=nick, order=self._order,
                        joined_at=now, last_seen=now, team_id=tid)
        self.participants[p.token] = p
        self.dirty = True
        return p, None

    def attach_player(self, p: Participant, sid: str):
        p.sids.add(sid)
        p.last_seen = time.time()
        self.dirty = True

    def detach_player(self, p: Participant, sid: str):
        p.sids.discard(sid)
        p.last_seen = time.time()
        self.dirty = True

    def add_host(self, sid: str):
        self.host_sids.add(sid)
        self.dirty = True

    def remove_host(self, sid: str):
        self.host_sids.discard(sid)

    def online_players(self) -> list[Participant]:
        return sorted([p for p in self.participants.values() if p.online], key=lambda p: p.order)

    # ---------------------------------------------------------------- scoring
    def add_score(self, player: Participant, delta: int, reason: str = "", now: float | None = None):
        if not delta:
            return
        player.score += delta
        player.last_gain = {"amount": int(delta), "reason": reason, "ts": int((now or time.time()) * 1000)}
        self.dirty = True

    def ranked(self) -> list[tuple[int, Participant]]:
        """점수 순위 (동점이면 같은 등수, 표시 순서는 먼저 입장한 사람 순)."""
        ps = sorted(self.participants.values(), key=lambda p: (-p.score, p.order))
        out: list[tuple[int, Participant]] = []
        last_score = None
        last_rank = 0
        for i, p in enumerate(ps, 1):
            rank = last_rank if (last_score is not None and p.score == last_score) else i
            out.append((rank, p))
            last_score = p.score
            last_rank = rank
        return out

    # --------------------------------------------------------------- danmaku
    def queue_danmaku(self, p: Participant, text: str, now: float) -> dict:
        if not self.danmaku_enabled:
            return {"ok": False, "error": "danmaku_off", "message": "지금은 탄막이 꺼져 있어요"}
        text = profanity.clean_text(text)
        if not text:
            return {"ok": False, "error": "empty", "message": "보낼 내용을 입력해 주세요"}
        if len(text) > DANMAKU_MAX_LEN:
            return {"ok": False, "error": "too_long", "message": f"최대 {DANMAKU_MAX_LEN}자까지 보낼 수 있어요"}
        elapsed = now - p.last_danmaku_at
        if elapsed < DANMAKU_COOLDOWN:
            remain = DANMAKU_COOLDOWN - elapsed
            return {"ok": False, "error": "cooldown", "retryIn": round(remain, 1),
                    "message": f"{remain:.1f}초 후에 다시 보낼 수 있어요"}
        if profanity.contains_profanity(text):
            return {"ok": False, "error": "profanity", "message": "🚫 사용할 수 없는 표현이 들어 있어요"}
        if len(self.danmaku_queue) >= DANMAKU_QUEUE_MAX:
            return {"ok": False, "error": "busy", "retryIn": 1.0,
                    "message": "탄막이 너무 많아요! 잠시 후 다시 보내 주세요"}

        p.last_danmaku_at = now
        self.danmaku_seq += 1
        color = DANMAKU_COLORS[(sum(ord(c) for c in p.token) + self.danmaku_seq) % len(DANMAKU_COLORS)]
        team = None
        if self.team_mode and p.team_id:
            t = self.find_team(p.team_id)
            if t is not None:
                team = self.public_team(t)
        msg = {
            "id": self.danmaku_seq,
            "text": text,
            "nickname": p.nickname,
            "color": color,
            "ts": int(now * 1000),
            "team": team,
        }
        self.danmaku_queue.append(msg)
        return {"ok": True, "message": "전송! 무대를 확인하세요 📣", "color": color, "team": team}

    # ------------------------------------------------------------- game flow
    def player_input(self, p: Participant, data: dict, now: float) -> dict:
        if self.game is None:
            return {"ok": False, "error": "no_game", "message": "지금은 진행 중인 게임이 없어요"}
        try:
            res = self.game.handle_input(p, data or {}, now)
        except Exception as exc:  # 게임 플러그인 오류가 서버 전체를 멈추지 않게
            print(f"[room {self.code}] input error: {exc}")
            return {"ok": False, "error": "server_error"}
        return res or {"ok": True}

    def host_action(self, action: str, payload: dict | None, now: float) -> dict:
        payload = payload or {}
        with self.lock:
            if action == "select_game":
                gid = str(payload.get("gameId") or "")
                cls = game_registry.get_game_class(gid)
                if cls is None:
                    return {"ok": False, "message": "없는 게임이에요"}
                self.game = cls(self)
                self.game_id = gid
                self._pre_start = None
                self.dirty = True
                return {"ok": True}

            if action == "clear_game":
                self.game = None
                self.game_id = None
                self._pre_start = None
                self.dirty = True
                return {"ok": True}

            if action == "reset_scores":
                for p in self.participants.values():
                    p.score = 0
                    p.last_gain = None
                self._pre_start = None
                self.dirty = True
                return {"ok": True}

            if action in ("abort", "restart"):
                if self.game is None:
                    return {"ok": False, "message": "게임을 먼저 선택해 주세요"}
                cls = type(self.game)
                if action == "abort":
                    # 점수 반영 안 함 — 시작 전 스냅샷으로 되돌리고 같은 게임의 대기 상태로
                    self._restore_pre_start()
                    self.game = cls(self)
                    self.dirty = True
                    return {"ok": True, "aborted": True}
                # restart: 새 판을 처음부터 시작
                self._restore_pre_start()
                fresh = cls(self)
                self.game = fresh
                snap = self._snapshot_scores()
                res = fresh.start(now)
                if not res.get("ok"):
                    self.game = cls(self)
                    return res
                self._pre_start = snap
                self.dirty = True
                return res

            # ---- 팀전 ----
            if action == "team_toggle":
                enabled = bool(payload.get("enabled", not self.team_mode))
                self.team_mode = enabled
                if enabled and not self.teams:
                    for name, color in DEFAULT_TEAMS:
                        self.teams.append(self._make_team(name, color))
                self.dirty = True
                return {"ok": True, "enabled": self.team_mode, "teamCount": len(self.teams)}

            if action == "team_add":
                if not self.team_mode:
                    return {"ok": False, "message": "팀전을 먼저 켜 주세요"}
                if len(self.teams) >= TEAM_MAX:
                    return {"ok": False, "message": f"팀은 최대 {TEAM_MAX}팀까지 만들 수 있어요"}
                name, err = self._clean_team_name(payload.get("name"))
                if name is None:
                    return {"ok": False, "message": err}
                if self._team_name_taken(name):
                    return {"ok": False, "message": "이미 같은 이름의 팀이 있어요"}
                t = self._make_team(name)
                self.teams.append(t)
                self.dirty = True
                return {"ok": True, "team": dict(t)}

            if action == "team_rename":
                if not self.team_mode:
                    return {"ok": False, "message": "팀전을 먼저 켜 주세요"}
                t = self.find_team(payload.get("id"))
                if t is None:
                    return {"ok": False, "message": "없는 팀이에요"}
                name, err = self._clean_team_name(payload.get("name"))
                if name is None:
                    return {"ok": False, "message": err}
                if self._team_name_taken(name, exclude_id=t["id"]):
                    return {"ok": False, "message": "이미 같은 이름의 팀이 있어요"}
                t["name"] = name
                self.dirty = True
                return {"ok": True, "team": dict(t)}

            if action == "team_remove":
                if not self.team_mode:
                    return {"ok": False, "message": "팀전을 먼저 켜 주세요"}
                t = self.find_team(payload.get("id"))
                if t is None:
                    return {"ok": False, "message": "없는 팀이에요"}
                if len(self.teams) <= 1:
                    return {"ok": False, "message": "팀은 최소 1팀 이상 있어야 해요"}
                tid = t["id"]
                self.teams = [x for x in self.teams if x["id"] != tid]
                for p in self.participants.values():
                    if p.team_id == tid:
                        p.team_id = None
                self.dirty = True
                return {"ok": True, "removed": tid}

            if action == "danmaku_toggle":
                self.danmaku_enabled = bool(payload.get("enabled", not self.danmaku_enabled))
                if not self.danmaku_enabled:
                    self.danmaku_queue.clear()
                self.dirty = True
                return {"ok": True, "enabled": self.danmaku_enabled}

            if action == "danmaku_clear":
                self.danmaku_queue.clear()
                for sid in list(self.host_sids):
                    self.emit_fn("danmaku_clear", {}, sid)
                return {"ok": True}

            if action == "remove_player":
                token = str(payload.get("token") or "")
                p = self.participants.pop(token, None)
                if p:
                    for sid in list(p.sids):
                        self.emit_fn("kicked", {"message": "방에서 나갔어요"}, sid)
                self.dirty = True
                return {"ok": True}

            if action == "set_option":
                if self.game is None:
                    return {"ok": False, "message": "게임을 먼저 선택해 주세요"}
                return self.game.set_option(payload.get("key"), payload.get("value"))

            if action == "start":
                if self.game is None:
                    return {"ok": False, "message": "게임을 먼저 선택해 주세요"}
                if self.game.status in ("idle", "result", "done"):
                    snap = self._snapshot_scores()
                    res = self.game.start(now)
                    if res.get("ok") and self.game.status not in ("idle", "result", "done"):
                        self._pre_start = snap
                    return res
                return self.game.start(now)

            if action == "next":
                if self.game is None:
                    return {"ok": False, "message": "게임을 먼저 선택해 주세요"}
                return self.game.handle_action("next", payload, now)

            if action == "end":
                if self.game is None:
                    return {"ok": False, "message": "게임을 먼저 선택해 주세요"}
                return self.game.end(now)

            # 게임별 커스텀 MC 동작 (예: lucky_run reset_winners, call_puppy finish)
            if self.game is not None:
                try:
                    return self.game.handle_action(action, payload, now)
                except Exception as exc:
                    print(f"[room {self.code}] action error ({action}): {exc}")
                    return {"ok": False, "error": "server_error"}

            return {"ok": False, "message": "알 수 없는 동작이에요"}

    def _snapshot_scores(self) -> dict:
        return {p.token: p.score for p in self.participants.values()}

    def _restore_pre_start(self):
        snap = self._pre_start
        self._pre_start = None
        if not snap:
            return
        for tok, score in snap.items():
            p = self.participants.get(tok)
            if p is not None:
                p.score = score
                p.last_gain = None

    # ------------------------------------------------------------------ tick
    def tick(self, now: float):
        """백그라운드 스레드에서 0.1초마다 호출. 게임 타이머·탄막 방출·화면 전송."""
        with self.lock:
            changed = False
            if self.game is not None:
                try:
                    if self.game.tick(now):
                        changed = True
                except Exception as exc:
                    print(f"[room {self.code}] tick error: {exc}")
            if changed:
                self.dirty = True

            # 탄막 한 통씩 내보내기 (도배 방지: 전체 간격 제한)
            if not self.danmaku_enabled:
                self.danmaku_queue.clear()
            elif self.danmaku_queue and now >= self._next_danmaku_at and self.host_sids:
                msg = self.danmaku_queue.popleft()
                self._next_danmaku_at = now + DANMAKU_MIN_INTERVAL
                for sid in list(self.host_sids):
                    self.emit_fn("danmaku", msg, sid)

            self._flush(now)

    def _flush(self, now: float):
        if self._host_pending and self.host_sids and now - self._last_host_emit >= HOST_THROTTLE:
            payload = self.host_payload(now)
            self._last_host_emit = now
            self._host_pending = False
            for sid in list(self.host_sids):
                self.emit_fn("state", payload, sid)
        if self._player_pending and now - self._last_player_emit >= PLAYER_THROTTLE:
            self._emit_players(now)
            self._last_player_emit = now
            self._player_pending = False
        if not self.host_sids:
            self._host_pending = False

    def _emit_players(self, now: float):
        participants = list(self.participants.values())
        if not participants:
            return
        ranked = self.ranked()
        rank_map = {p.token: r for r, p in ranked}
        top = [{"rank": r, "nickname": p.nickname, "score": p.score} for r, p in ranked[:10]]
        online = sum(1 for p in participants if p.online)
        team_rows = self.team_ranked() if self.team_mode else []
        team_public = [self.public_team(t) for t in self.teams] if self.team_mode else []
        team_lb = [
            {"rank": t["rank"], "id": t["id"], "name": t["name"], "color": t["color"],
             "textColor": t["textColor"], "total": t["total"], "count": t["count"], "online": t["online"]}
            for t in team_rows
        ]

        game_common = None
        if self.game is not None:
            try:
                game_common = {
                    "id": self.game.id,
                    "name": self.game.name,
                    "emoji": self.game.emoji,
                    "color": self.game.color,
                    "description": self.game.description,
                    "status": self.game.status,
                    "options": dict(self.game.options),
                    "state": self.game.get_player_public(now),
                }
            except Exception as exc:
                print(f"[room {self.code}] player public state error: {exc}")
                game_common = None

        server_now = int(now * 1000)
        for p in participants:
            if not p.sids:
                continue
            game_payload = None
            if game_common is not None:
                try:
                    me = self.game.get_player_state(p, now)
                except Exception:
                    me = {}
                game_payload = {**game_common, "me": me}
            payload = {
                "serverNow": server_now,
                "room": self.code,
                "you": {
                    "nickname": p.nickname,
                    "score": p.score,
                    "rank": rank_map.get(p.token),
                    "lastGain": p.last_gain,
                    **self._team_fields_for(p, team_rows),
                },
                "top": top,
                "totalPlayers": len(participants),
                "onlineCount": online,
                "danmakuEnabled": self.danmaku_enabled,
                "danmakuCooldown": DANMAKU_COOLDOWN,
                "danmakuCooldownRemaining": round(max(0.0, DANMAKU_COOLDOWN - (now - p.last_danmaku_at)), 2),
                "teamMode": self.team_mode,
                "teams": team_public,
                "teamLeaderboard": team_lb,
                "game": game_payload,
            }
            for sid in list(p.sids):
                self.emit_fn("state", payload, sid)

    # --------------------------------------------------------------- payloads
    def host_payload(self, now: float) -> dict:
        ranked = self.ranked()
        leaderboard = [
            {
                "rank": r,
                "nickname": p.nickname,
                "score": p.score,
                "online": p.online,
                "token": p.token,
                "teamId": (p.team_id if self.team_mode else None),
            }
            for r, p in ranked[:20]
        ]
        teams_in_order, team_ranked = self.team_board()
        team_lb = [
            {"rank": t["rank"], "id": t["id"], "name": t["name"], "color": t["color"],
             "textColor": t["textColor"], "total": t["total"], "count": t["count"],
             "online": t["online"], "members": t["members"]}
            for t in team_ranked
        ]
        online_ps = self.online_players()
        game_payload = None
        if self.game is not None:
            try:
                game_payload = {
                    "id": self.game.id,
                    "name": self.game.name,
                    "emoji": self.game.emoji,
                    "color": self.game.color,
                    "description": self.game.description,
                    "status": self.game.status,
                    "options": dict(self.game.options),
                    "optionDefs": self.game.option_defs,
                    "controls": self.game.get_controls(now),
                    "state": self.game.get_host_state(now),
                }
            except Exception as exc:
                print(f"[room {self.code}] host state error: {exc}")
                game_payload = None
        return {
            "room": self.code,
            "serverNow": int(now * 1000),
            "onlineCount": len(online_ps),
            "totalCount": len(self.participants),
            "leaderboard": leaderboard,
            "onlineNames": [p.nickname for p in online_ps][:60],
            "danmakuEnabled": self.danmaku_enabled,
            "danmakuCooldown": DANMAKU_COOLDOWN,
            "teamMode": self.team_mode,
            "teams": teams_in_order,
            "teamLeaderboard": team_lb,
            "maxTeams": TEAM_MAX,
            "game": game_payload,
            "gamesMeta": game_registry.list_games(),
            "maxPlayers": MAX_PLAYERS,
        }

    def player_payload(self, p: Participant, now: float) -> dict:
        """특정 참가자 1명에게 보낼 스냅샷 (join ack 용)."""
        ranked = self.ranked()
        rank_map = {x.token: r for r, x in ranked}
        top = [{"rank": r, "nickname": x.nickname, "score": x.score} for r, x in ranked[:10]]
        team_rows = self.team_ranked() if self.team_mode else []
        team_public = [self.public_team(t) for t in self.teams] if self.team_mode else []
        team_lb = [
            {"rank": t["rank"], "id": t["id"], "name": t["name"], "color": t["color"],
             "textColor": t["textColor"], "total": t["total"], "count": t["count"], "online": t["online"]}
            for t in team_rows
        ]
        game_payload = None
        if self.game is not None:
            game_payload = {
                "id": self.game.id,
                "name": self.game.name,
                "emoji": self.game.emoji,
                "color": self.game.color,
                "description": self.game.description,
                "status": self.game.status,
                "options": dict(self.game.options),
                "state": self.game.get_player_public(now),
                "me": self.game.get_player_state(p, now),
            }
        return {
            "serverNow": int(now * 1000),
            "room": self.code,
            "you": {
                "nickname": p.nickname,
                "score": p.score,
                "rank": rank_map.get(p.token),
                "lastGain": p.last_gain,
                **self._team_fields_for(p, team_rows),
            },
            "top": top,
            "totalPlayers": len(self.participants),
            "onlineCount": sum(1 for x in self.participants.values() if x.online),
            "danmakuEnabled": self.danmaku_enabled,
            "danmakuCooldown": DANMAKU_COOLDOWN,
            "danmakuCooldownRemaining": round(max(0.0, DANMAKU_COOLDOWN - (now - p.last_danmaku_at)), 2),
            "teamMode": self.team_mode,
            "teams": team_public,
            "teamLeaderboard": team_lb,
            "game": game_payload,
        }

    # ------------------------------------------------------------------ stats
    def stats(self) -> dict:
        return {
            "room": self.code,
            "online": sum(1 for p in self.participants.values() if p.online),
            "total": len(self.participants),
            "hosts": len(self.host_sids),
            "game": self.game_id,
            "gameStatus": self.game.status if self.game is not None else None,
        }


class RoomManager:
    def __init__(self, emit_fn):
        self.emit_fn = emit_fn
        self.rooms: dict[str, Room] = {}
        self._lock = threading.RLock()

    def get(self, code: str) -> Room | None:
        return self.rooms.get(code)

    def ensure(self, code: str) -> Room:
        with self._lock:
            room = self.rooms.get(code)
            if room is None:
                room = Room(code, self.emit_fn)
                self.rooms[code] = room
            return room

    def stats(self) -> dict:
        rooms = list(self.rooms.values())
        return {
            "rooms": len(rooms),
            "online": sum(r.stats()["online"] for r in rooms),
            "participants": sum(len(r.participants) for r in rooms),
            "detail": [r.stats() for r in rooms],
        }
