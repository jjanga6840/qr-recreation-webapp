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

        # 탄막
        self.danmaku_enabled: bool = True
        self.danmaku_seq: int = 0
        self.danmaku_queue: deque = deque()
        self._next_danmaku_at: float = 0.0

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

    # --------------------------------------------------------------- players
    def add_player(self, nickname: str):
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
        p = Participant(token=secrets.token_urlsafe(12), nickname=nick, order=self._order,
                        joined_at=now, last_seen=now)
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
        msg = {
            "id": self.danmaku_seq,
            "text": text,
            "nickname": p.nickname,
            "color": color,
            "ts": int(now * 1000),
        }
        self.danmaku_queue.append(msg)
        return {"ok": True, "message": "전송! 무대를 확인하세요 📣", "color": color}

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
                self.dirty = True
                return {"ok": True}

            if action == "clear_game":
                self.game = None
                self.game_id = None
                self.dirty = True
                return {"ok": True}

            if action == "reset_scores":
                for p in self.participants.values():
                    p.score = 0
                    p.last_gain = None
                self.dirty = True
                return {"ok": True}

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
                return self.game.start(now)

            if action == "next":
                if self.game is None:
                    return {"ok": False, "message": "게임을 먼저 선택해 주세요"}
                return self.game.handle_action("next", payload, now)

            if action == "end":
                if self.game is None:
                    return {"ok": False, "message": "게임을 먼저 선택해 주세요"}
                return self.game.end(now)

            return {"ok": False, "message": "알 수 없는 동작이에요"}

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
                },
                "top": top,
                "totalPlayers": len(participants),
                "onlineCount": online,
                "danmakuEnabled": self.danmaku_enabled,
                "danmakuCooldown": DANMAKU_COOLDOWN,
                "danmakuCooldownRemaining": round(max(0.0, DANMAKU_COOLDOWN - (now - p.last_danmaku_at)), 2),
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
            }
            for r, p in ranked[:20]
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
            "game": game_payload,
            "gamesMeta": game_registry.list_games(),
            "maxPlayers": MAX_PLAYERS,
        }

    def player_payload(self, p: Participant, now: float) -> dict:
        """특정 참가자 1명에게 보낼 스냅샷 (join ack 용)."""
        ranked = self.ranked()
        rank_map = {x.token: r for r, x in ranked}
        top = [{"rank": r, "nickname": x.nickname, "score": x.score} for r, x in ranked[:10]]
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
            },
            "top": top,
            "totalPlayers": len(self.participants),
            "onlineCount": sum(1 for x in self.participants.values() if x.online),
            "danmakuEnabled": self.danmaku_enabled,
            "danmakuCooldown": DANMAKU_COOLDOWN,
            "danmakuCooldownRemaining": round(max(0.0, DANMAKU_COOLDOWN - (now - p.last_danmaku_at)), 2),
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
