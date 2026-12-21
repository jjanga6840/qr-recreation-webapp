"""🎮 QR 레크리에이션 — Flask + Flask-SocketIO 서버.

실행:
    python app.py            (로컬: http://localhost:3000/host)
    gunicorn -w 1 --threads 128 -b 0.0.0.0:$PORT app:app   (클라우드 배포용, Dockerfile 참고)

환경변수:
    PORT          서버 포트 (기본 3000)
    HOST          바인딩 주소 (기본 0.0.0.0)
    PUBLIC_URL    QR에 넣을 공개 주소 강제 지정 (예: https://my-app.onrender.com)
    ROOM_CODE     기본 방 코드 (기본 4829)
    HOST_PIN      (선택) 무대 화면(/host) 접속 비밀번호
    TRUST_PROXY   기본 1 — Render/Railway 등 리버스 프록시의 X-Forwarded-* 헤더를 신뢰
"""
from __future__ import annotations

import os
import re
import threading
import time

from flask import Flask, Response, abort, jsonify, redirect, render_template, request
from flask_socketio import SocketIO
from werkzeug.middleware.proxy_fix import ProxyFix

from board import init_board as init_board_feature
from engine import qr_svg, url_utils
from engine.room import RoomManager
from engine.practice import Practice
from games.index import get_game_class

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROOM = re.sub(r"[^0-9A-Za-z]", "", os.environ.get("ROOM_CODE", "4829"))[:8] or "4829"
START_TIME = time.time()

app = Flask(__name__, static_folder="static", template_folder="templates")
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
app.config["TEMPLATES_AUTO_RELOAD"] = True

socketio = SocketIO(
    app,
    async_mode="threading",
    cors_allowed_origins="*",
    ping_interval=15,
    ping_timeout=25,
    logger=False,
    engineio_logger=False,
)

# Render / Railway 같은 리버스 프록시 뒤에서 https 주소·호스트를 올바르게 인식 (trust proxy)
if os.environ.get("TRUST_PROXY", "1") != "0":
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1, x_prefix=1)


def _emit(event: str, payload, sid: str):
    """특정 소켓 하나에 이벤트 전송 (Room 안에서 호출)."""
    socketio.emit(event, payload, to=sid)


manager = RoomManager(_emit)
manager.ensure(DEFAULT_ROOM)  # 기본 방은 항상 존재

# 📋 패들렛 스타일 자체 협업 보드 (/board, /board/<id>, /board/api/...)
board_store = init_board_feature(app, socketio)

# socket id -> {'role': 'host'|'player', 'room': code, 'token': ...}
sid_ctx: dict[str, dict] = {}
_sid_lock = threading.RLock()


def _clean_room(raw) -> str:
    code = re.sub(r"[^0-9A-Za-z]", "", str(raw or ""))[:8]
    return code or DEFAULT_ROOM


# ===========================================================================
# HTTP 라우트
# ===========================================================================
@app.route("/")
def index():
    qs = request.query_string.decode("utf-8", "ignore")
    return redirect("/play" + ("?" + qs if qs else ""))


@app.route("/play")
def play_page():
    code = _clean_room(request.args.get("room"))
    room = manager.get(code)
    room_exists = room is not None or code == DEFAULT_ROOM
    boot = {
        "room": code,
        "defaultRoom": DEFAULT_ROOM,
        "roomExists": room_exists,
        "joinUrl": url_utils.resolve_join_url(request, code),
        "teamMode": bool(room.team_mode) if room else False,
        "teams": room.public_teams() if room else [],
    }
    return render_template("play.html", boot=boot)


@app.route("/host")
@app.route("/screen")
def host_page():
    code = _clean_room(request.args.get("room"))
    manager.ensure(code)  # MC가 연 방은 자동 생성
    boot = {
        "room": code,
        "defaultRoom": DEFAULT_ROOM,
        "hostPinRequired": bool(os.environ.get("HOST_PIN", "").strip()),
        "joinUrl": url_utils.resolve_join_url(request, code),
        "hostUrl": url_utils.resolve_host_url(request, code),
    }
    return render_template("host.html", boot=boot)


@app.route("/api/config")
def api_config():
    code = _clean_room(request.args.get("room"))
    room = manager.get(code)
    return jsonify({
        "ok": True,
        "room": code,
        "roomExists": room is not None,
        "defaultRoom": DEFAULT_ROOM,
        "joinUrl": url_utils.resolve_join_url(request, code),
        "hostPinRequired": bool(os.environ.get("HOST_PIN", "").strip()),
        "teamMode": bool(room.team_mode) if room else False,
        "teams": room.public_teams() if room else [],
    })


@app.route("/api/qr.svg")
def api_qr_svg():
    data = request.args.get("data")
    if not data:
        code = _clean_room(request.args.get("room"))
        data = url_utils.resolve_join_url(request, code)
    if len(data) > 512:
        abort(400)
    svg = qr_svg.make_qr_svg(data)
    resp = Response(svg, mimetype="image/svg+xml")
    resp.headers["Cache-Control"] = "no-store, max-age=0"
    return resp


@app.route("/healthz")
def healthz():
    stats = manager.stats()
    return jsonify({
        "ok": True,
        "status": "ok",
        "rooms": stats["rooms"],
        "online": stats["online"],
        "participants": stats["participants"],
        "uptime": int(time.time() - START_TIME),
        "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    })


@app.route("/api/stats")
def api_stats():
    """디버그/점검용 (민감정보 없음)."""
    return jsonify({"ok": True, "stats": manager.stats()})


# ===========================================================================
# Socket.IO 이벤트
# ===========================================================================
def _now() -> float:
    return time.time()


def _detach_sid(sid: str):
    """소켓 하나가 방에서 나갈 때 정리."""
    with _sid_lock:
        ctx = sid_ctx.pop(sid, None)
    if not ctx:
        return
    room = manager.get(ctx.get("room", ""))
    if not room:
        return
    with room.lock:
        if ctx.get("role") == "player":
            p = room.participants.get(ctx.get("token", ""))
            if p is not None:
                room.detach_player(p, sid)
        elif ctx.get("role") == "host":
            room.remove_host(sid)
            room.dirty = True


@socketio.on("disconnect")
def on_disconnect():
    _detach_sid(request.sid)
    try:
        board_store.cleanup_sid(request.sid)
    except Exception:
        pass


@socketio.on("player:join")
def on_player_join(data):
    data = data or {}
    code = _clean_room(data.get("room"))
    room = manager.get(code)
    if room is None:
        return {"ok": False, "error": "room_not_found",
                "message": "방을 찾을 수 없어요. QR 코드를 다시 찍어 주세요!"}

    token = str(data.get("token") or "").strip()
    team_id = str(data.get("teamId") or "").strip()
    _detach_sid(request.sid)  # 같은 소켓으로 다시 들어오는 경우 정리
    with room.lock:
        p = room.participants.get(token) if token else None
        rejoined = p is not None
        if p is None:
            # 팀전 ON + 팀이 있으면 "관객이 직접 팀을 고르는" 입장이 필수
            if room.team_mode and room.teams:
                team = room.find_team(team_id)
                if team is None:
                    return {"ok": False, "error": "team_required", "message": "내 팀을 먼저 골라 주세요!"}
            p, err = room.add_player(data.get("nickname") or "", team_id=team_id)
            if p is None:
                return {"ok": False, "error": "join_failed", "message": err}
        elif room.team_mode:
            # 기존 참가자: 팀이 바뀌었거나 새로 고른 경우 반영, 팀이 없으면 선택 요구
            if team_id:
                team = room.find_team(team_id)
                if team is None:
                    return {"ok": False, "error": "team_not_found", "message": "없는 팀이에요"}
                p.team_id = team["id"]
            elif room.teams and not p.team_id:
                return {"ok": False, "error": "team_required", "message": "내 팀을 먼저 골라 주세요!"}
        room.attach_player(p, request.sid)
        with _sid_lock:
            sid_ctx[request.sid] = {"role": "player", "room": room.code, "token": p.token}
        snapshot = room.player_payload(p, _now())
    socketio.emit("state", snapshot, to=request.sid)
    return {"ok": True, "token": p.token, "nickname": p.nickname, "rejoined": rejoined, "state": snapshot}


@socketio.on("host:join")
def on_host_join(data):
    data = data or {}
    pin_required = os.environ.get("HOST_PIN", "").strip()
    if pin_required and str(data.get("pin") or "").strip() != pin_required:
        return {"ok": False, "error": "pin_required", "message": "MC 비밀번호(PIN)를 입력해 주세요"}

    code = _clean_room(data.get("room"))
    room = manager.ensure(code)
    _detach_sid(request.sid)
    with room.lock:
        room.add_host(request.sid)
        with _sid_lock:
            sid_ctx[request.sid] = {"role": "host", "room": room.code}
        snapshot = room.host_payload(_now())
    socketio.emit("state", snapshot, to=request.sid)
    return {"ok": True, "room": room.code, "state": snapshot}


@socketio.on("player:input")
def on_player_input(data):
    ctx = sid_ctx.get(request.sid)
    if not ctx or ctx.get("role") != "player":
        return {"ok": False, "error": "not_joined", "message": "먼저 입장해 주세요"}
    room = manager.get(ctx["room"])
    if room is None:
        return {"ok": False, "error": "room_not_found"}
    with room.lock:
        p = room.participants.get(ctx["token"])
        if p is None:
            return {"ok": False, "error": "not_joined", "message": "다시 입장해 주세요"}
        return room.player_input(p, data or {}, _now())


@socketio.on("player:set_team")
def on_player_set_team(data):
    """관객이 자기 팀을 직접 고르거나 바꾼다."""
    ctx = sid_ctx.get(request.sid)
    if not ctx or ctx.get("role") != "player":
        return {"ok": False, "error": "not_joined", "message": "먼저 입장해 주세요"}
    room = manager.get(ctx["room"])
    if room is None:
        return {"ok": False, "error": "room_not_found"}
    with room.lock:
        p = room.participants.get(ctx["token"])
        if p is None:
            return {"ok": False, "error": "not_joined", "message": "다시 입장해 주세요"}
        return room.set_player_team(p, (data or {}).get("teamId"), _now())


@socketio.on("player:danmaku")
def on_player_danmaku(data):
    ctx = sid_ctx.get(request.sid)
    if not ctx or ctx.get("role") != "player":
        return {"ok": False, "error": "not_joined", "message": "먼저 입장해 주세요"}
    room = manager.get(ctx["room"])
    if room is None:
        return {"ok": False, "error": "room_not_found"}
    with room.lock:
        p = room.participants.get(ctx["token"])
        if p is None:
            return {"ok": False, "error": "not_joined", "message": "다시 입장해 주세요"}
        return room.queue_danmaku(p, (data or {}).get("text") or "", _now())


@socketio.on("host:practice")
def on_practice(data):
    ctx = sid_ctx.get(request.sid)
    if not ctx or ctx["role"] != "host" or not isinstance(data, dict):
        return {"ok": False}
    gid = data.get("gameId")
    if not gid:
        ctx.pop("practice", None)
        return {"ok": True}
    if not isinstance(gid, str) or not get_game_class(gid):
        return {"ok": False}
    ctx["practice"] = (data.get("run"), Practice(gid, _now()))
    return {"ok": True}


def _tick_practices(now):
    with _sid_lock:
        hosts = [(sid, ctx) for sid, ctx in sid_ctx.items() if "practice" in ctx]
    for sid, ctx in hosts:
        current = ctx.get("practice")
        if not current:
            continue
        run, demo = current
        try:
            demo.step(now)
            payload = {"run": run, "state": demo.room.host_payload(now)}
        except Exception:
            app.logger.exception("Practice failed: %s", demo.game_id)
            payload = {"run": run, "error": True}
        with _sid_lock:
            if ctx.get("practice") is not current:
                continue
            if demo.finished or payload.get("error") or now - demo.created > 300:
                ctx.pop("practice", None)
                if not demo.finished:
                    payload["error"] = True
        socketio.emit("practice:state", payload, to=sid)


@socketio.on("host:action")
def on_host_action(data):
    ctx = sid_ctx.get(request.sid)
    if not ctx or ctx.get("role") != "host":
        return {"ok": False, "error": "not_host", "message": "MC 화면에서만 조작할 수 있어요"}
    room = manager.get(ctx["room"])
    if room is None:
        return {"ok": False, "error": "room_not_found"}
    data = data or {}
    return room.host_action(str(data.get("action") or ""), data.get("payload") or {}, _now())


# ===========================================================================
# 백그라운드 루프 (게임 타이머 + 화면 전송 + 탄막 방출)
# ===========================================================================
def _tick_loop():
    while True:
        try:
            now = _now()
            _tick_practices(now)
            for room in list(manager.rooms.values()):
                try:
                    room.tick(now)
                except Exception as exc:
                    print(f"[tick] room {room.code}: {exc}")
        except Exception as exc:
            print(f"[tick] loop error: {exc}")
        time.sleep(0.08)


_loop_started = False
_loop_lock = threading.Lock()


def start_background_loop():
    global _loop_started
    with _loop_lock:
        if _loop_started:
            return
        _loop_started = True
        t = threading.Thread(target=_tick_loop, name="qr-recreation-tick", daemon=True)
        t.start()


start_background_loop()


def _print_banner(port: int):
    lan = url_utils.detect_lan_ip()
    public = (os.environ.get("PUBLIC_URL") or "").strip()
    print("=" * 62)
    print("  🎮  QR 레크리에이션 서버가 시작되었습니다!")
    print("=" * 62)
    print(f"  🖥  무대 전광판 (MC) : http://localhost:{port}/host")
    if public:
        print(f"  📱  관객 참가 주소     : {public}/play?room={DEFAULT_ROOM}")
    else:
        print(f"  📱  같은 와이파이 폰   : http://{lan}:{port}/play?room={DEFAULT_ROOM}")
    print(f"  🔑  기본 방 코드       : {DEFAULT_ROOM}")
    print(f"  📋  자체 협업 보드     : http://localhost:{port}/board")
    print(f"  ❤️  상태 확인          : http://localhost:{port}/healthz")
    print("=" * 62)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "3000"))
    host = os.environ.get("HOST", "0.0.0.0")
    _print_banner(port)
    socketio.run(app, host=host, port=port, debug=False, use_reloader=False, allow_unsafe_werkzeug=True)
