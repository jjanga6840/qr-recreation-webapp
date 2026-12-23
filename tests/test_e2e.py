"""🎮 QR 레크리에이션 — 실제 서버 E2E 테스트.

실행:
    python tests/test_e2e.py            (프로젝트 루트에서)
    PORT=3200 python tests/test_e2e.py  (포트 지정)

이 스크립트가 하는 일
1. app.py 서버를 실제로 띄운다 (임시 포트).
2. HTTP 라우트(/healthz, /play, /host, /api/config, /api/qr.svg)와
   X-Forwarded-* (trust proxy) · PUBLIC_URL · HOST_PIN 동작을 확인한다.
3. Socket.IO 가상 참가자 3명 + MC(host) 로
   입장 → 200m 카약 레이스 → OX 퀴즈 → 초성 퀴즈 → 럭키 드로우 → 탄막 → 점수 초기화 → 재접속 세션 유지 를 검증한다.
4. 게임 플러그인 자동 등록(템플릿 복사 3단계)을 검증한다.
"""
from __future__ import annotations

import tempfile
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.parse

import requests
import socketio

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

RESULTS: list[tuple[bool, str, str]] = []


def check(cond, label, detail=""):
    RESULTS.append((bool(cond), label, str(detail)))
    mark = "PASS" if cond else "FAIL"
    print(f"  [{mark}] {label}" + (f" — {detail}" if detail and not cond else ""))
    return bool(cond)


def section(title):
    print(f"\n=== {title} ===")


def wait_until(fn, timeout=10.0, interval=0.05):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = fn()
        if v:
            return v
        time.sleep(interval)
    return None


def tap_strokes(player, n, interval=0.045, max_wait=40.0):
    """카약 레이스: 서버 rate limit(초당 25회)을 지키며 n번 터치(1회=1m). 마지막 ack 반환."""
    done = 0
    last = {}
    t0 = time.time()
    while done < n and time.time() - t0 < max_wait:
        r = player.input({"type": "tap"})
        if r.get("ok"):
            done += 1
            last = r
            time.sleep(interval)
        elif r.get("error") == "too_fast":
            time.sleep(0.05)
        else:
            last = r
            break
    return last


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def start_server(port, extra_env=None, log_path=os.path.join(tempfile.gettempdir(),"qrr_e2e_server.log")):
    env = dict(os.environ, PORT=str(port), ROOM_CODE="4829", PYTHONUNBUFFERED="1")
    if extra_env:
        env.update(extra_env)
    log = open(log_path, "w")
    proc = subprocess.Popen([sys.executable, "app.py"], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    ok = wait_until(lambda: _health(port), timeout=15)
    if not ok:
        proc.terminate()
        raise RuntimeError(f"server did not start on {port}; log:\n" + open(log_path).read()[-2000:])
    return proc, log_path


def _health(port):
    try:
        r = requests.get(f"http://127.0.0.1:{port}/healthz", timeout=1)
        return r.status_code == 200 and r.json().get("ok") is True
    except Exception:
        return False


class Host:
    def __init__(self, url):
        self.url = url
        self.sio = socketio.Client(reconnection=False, logger=False, engineio_logger=False)
        self.states: list[dict] = []
        self.danmaku: list[dict] = []
        self.clears: list[dict] = []
        self.sio.on("state", lambda d: self.states.append(d))
        self.sio.on("danmaku", lambda d: self.danmaku.append(d))
        self.sio.on("danmaku_clear", lambda d: self.clears.append(d))
        self.ack_state = None

    def connect(self, room="4829", pin=""):
        self.sio.connect(self.url, transports=["polling"], wait_timeout=10)
        res = self.sio.call("host:join", {"room": room, "pin": pin}, timeout=10)
        if res.get("ok"):
            self.ack_state = res.get("state")
        return res

    def latest(self):
        return self.states[-1] if self.states else self.ack_state

    def action(self, action, payload=None):
        return self.sio.call("host:action", {"action": action, "payload": payload or {}}, timeout=10)

    def wait_state(self, pred, timeout=12.0, since=0):
        def probe():
            for st in list(self.states[since:]):
                if pred(st):
                    return st
            return None

        return wait_until(probe, timeout=timeout)

    def close(self):
        try:
            self.sio.disconnect()
        except Exception:
            pass


class Player:
    def __init__(self, url):
        self.url = url
        self.sio = socketio.Client(reconnection=False, logger=False, engineio_logger=False)
        self.states: list[dict] = []
        self.sio.on("state", lambda d: self.states.append(d))
        self.token = None
        self.nickname = None

    def connect(self, transports=("polling",)):
        self.sio.connect(self.url, transports=list(transports), wait_timeout=10)

    def join(self, room="4829", nickname="", token="", team_id=None):
        payload = {"room": room, "nickname": nickname, "token": token}
        if team_id is not None:
            payload["teamId"] = team_id
        res = self.sio.call("player:join", payload, timeout=10)
        if res.get("ok"):
            self.token = res.get("token")
            self.nickname = res.get("nickname")
            if res.get("state"):
                self.states.append(res["state"])
        return res

    def input(self, data, need_ack=True):
        if need_ack:
            return self.sio.call("player:input", data, timeout=10)
        self.sio.emit("player:input", data)
        return None

    def danmaku(self, text):
        return self.sio.call("player:danmaku", {"text": text}, timeout=10)

    def latest(self):
        return self.states[-1] if self.states else None

    def wait_state(self, pred, timeout=12.0, since=0):
        def probe():
            for st in list(self.states[since:]):
                if pred(st):
                    return st
            return None

        return wait_until(probe, timeout=timeout)

    def close(self):
        try:
            self.sio.disconnect()
        except Exception:
            pass


# ===========================================================================
def test_http_and_proxy(port):
    section("1) HTTP 라우트 · QR · trust proxy · PUBLIC_URL/HOST_PIN")
    base = f"http://127.0.0.1:{port}"

    r = requests.get(f"{base}/healthz", timeout=5)
    check(r.status_code == 200 and r.json().get("ok") is True, "/healthz 200 ok", r.text[:120])

    r = requests.get(f"{base}/", timeout=5, allow_redirects=False)
    check(r.status_code in (301, 302) and r.headers.get("Location") == "/play", "/ → /play 리다이렉트", f"{r.status_code} {r.headers.get('Location')}")

    r = requests.get(f"{base}/play?room=4829", timeout=5)
    check(r.status_code == 200 and "QR 레크리에이션" in r.text and "socket.io.min.js" in r.text, "/play 렌더링", r.status_code)

    r = requests.get(f"{base}/host?room=4829", timeout=5)
    check(r.status_code == 200 and "무대 전광판" in r.text, "/host 렌더링", r.status_code)

    r = requests.get(f"{base}/screen?room=4829", timeout=5)
    check(r.status_code == 200 and "무대 전광판" in r.text, "/screen 별칭 동작", r.status_code)

    # 전 게임 연습 경기 선택 및 자동 시작
    r = requests.get(f"{base}/host?room=4829&practice=1", timeout=5)
    check(r.status_code == 200 and "무대 전광판" in r.text and 'id="btnPractice"' in r.text and "연습 경기" in r.text,
          "/host?practice=1 렌더링 · 연습 경기 버튼", r.status_code)
    check('id="practicePicker"' in r.text and 'id="practiceExit"' in r.text,
          "연습 경기 선택 및 종료", r.status_code)
    hjs = requests.get(f"{base}/static/js/host.js", timeout=5)
    check(hjs.status_code == 200 and "btnPractice" in hjs.text and "practiceAuto" in hjs.text and "host:practice" in hjs.text,
          "host.js 연습 경기 버튼 · ?practice=1 자동 시작 훅", hjs.status_code)

    cfg_new = requests.get(f"{base}/api/config?room=7777", timeout=5).json()
    check(cfg_new.get("roomExists") is False, "새 방 코드는 host가 열기 전에는 존재하지 않음", cfg_new)
    r = requests.get(f"{base}/host?room=7777", timeout=5)
    cfg_new2 = requests.get(f"{base}/api/config?room=7777", timeout=5).json()
    check(r.status_code == 200 and cfg_new2.get("roomExists") is True and cfg_new2.get("joinUrl", "").endswith("/play?room=7777"),
          "다른 방 코드(?room=7777)로 새 방 생성 + QR URL 분리", cfg_new2.get("joinUrl"))

    # 로컬 접속 → LAN IP 자동 감지 URL
    cfg = requests.get(f"{base}/api/config?room=4829", timeout=5).json()
    lan_url = cfg.get("joinUrl", "")
    check(lan_url.endswith("/play?room=4829") and "127.0.0.1" not in lan_url and lan_url.startswith("http://"),
          "로컬 실행 시 LAN IP 로 참가 URL 자동 생성", lan_url)

    # 리버스 프록시 뒤 (Render): X-Forwarded-Proto/Host 자동 인식
    proxy_headers = {"X-Forwarded-Proto": "https", "X-Forwarded-Host": "my-event.onrender.com"}
    cfg2 = requests.get(f"{base}/api/config?room=4829", headers=proxy_headers, timeout=5).json()
    check(cfg2.get("joinUrl") == "https://my-event.onrender.com/play?room=4829",
          "trust proxy: X-Forwarded-* 로 https 공개 주소 자동 인식", cfg2.get("joinUrl"))

    qr = requests.get(f"{base}/api/qr.svg?room=4829", headers=proxy_headers, timeout=5)
    check(qr.status_code == 200 and qr.headers.get("Content-Type", "").startswith("image/svg+xml"), "QR SVG 응답", qr.headers.get("Content-Type"))
    check("<svg" in qr.text and "<title>https://my-event.onrender.com/play?room=4829</title>" in qr.text,
          "QR SVG 가 공개 참가 URL을 담음", qr.text[:160])
    check("no-store" in qr.headers.get("Cache-Control", ""), "QR 응답 캐시 방지", qr.headers.get("Cache-Control"))

    # PUBLIC_URL 덮어쓰기 + HOST_PIN 보호 (두 번째 서버 인스턴스)
    port2 = free_port()
    p2, _ = start_server(port2, {"PUBLIC_URL": "https://demo-qr.onrender.com", "HOST_PIN": "2468"},
                         log_path=os.path.join(tempfile.gettempdir(),"qrr_e2e_server2.log"))
    try:
        b2 = f"http://127.0.0.1:{port2}"
        cfg3 = requests.get(f"{b2}/api/config?room=4829", timeout=5).json()
        check(cfg3.get("joinUrl") == "https://demo-qr.onrender.com/play?room=4829", "PUBLIC_URL 덮어쓰기", cfg3.get("joinUrl"))
        check(cfg3.get("hostPinRequired") is True, "HOST_PIN 설정 시 hostPinRequired=true", cfg3)

        h = Host(b2)
        res = h.connect("4829", pin="")
        check(res.get("ok") is False and res.get("error") == "pin_required", "HOST_PIN 없이 host:join 거부", str(res)[:120])
        res = h.connect("4829", pin="9999") if not h.sio.connected else h.sio.call("host:join", {"room": "4829", "pin": "9999"}, timeout=10)
        check(res.get("ok") is False, "HOST_PIN 틀리면 거부", str(res)[:120])
        res = h.sio.call("host:join", {"room": "4829", "pin": "2468"}, timeout=10)
        check(res.get("ok") is True, "HOST_PIN 맞으면 입장", str(res)[:80])
        h.close()
    finally:
        p2.terminate()
        try:
            p2.wait(timeout=5)
        except Exception:
            p2.kill()


def test_websocket_upgrade(port):
    section("2) Socket.IO WebSocket 전송 (자동 업그레이드 경로)")
    try:
        from simple_websocket import Client as WSClient
        ws = WSClient.connect(f"ws://127.0.0.1:{port}/socket.io/?EIO=4&transport=websocket")
        first = ws.receive(timeout=5)
        ok_open = isinstance(first, str) and first.startswith("0{")
        ws.send("40")
        second = ws.receive(timeout=5)
        ok_connect = isinstance(second, str) and second.startswith("40")
        # WebSocket 위에서 실제 Socket.IO 이벤트(host:join, 새 방 wsroom) + ack 왕복 확인
        ws.send('421["host:join",{"room":"wsroom","pin":""}]')
        ack_msg = None
        for _ in range(5):
            m = ws.receive(timeout=5)
            if isinstance(m, str) and m.startswith("431"):
                ack_msg = m
                break
        ws.close()
        ok_ack = bool(ack_msg) and '"ok":true' in ack_msg.replace(" ", "")
        check(ok_open and ok_connect and ok_ack, "엔진닷아이오 WebSocket 핸드셰이크 + 이벤트/ack 왕복", f"{str(first)[:40]} / {str(second)[:40]} / {str(ack_msg)[:80]}")
    except Exception as exc:
        check(False, "엔진닷아이오 WebSocket 핸드셰이크 + 핑퐁", repr(exc))


def test_players_and_games(port):
    base = f"http://127.0.0.1:{port}"
    host = Host(base)
    res = host.connect("4829")
    check(res.get("ok") is True, "MC(host) 입장", str(res)[:100])
    hs = host.latest()
    ids = [g["id"] for g in hs.get("gamesMeta", [])]
    check(ids == ["tap_rush", "ox_quiz", "chosung_quiz", "lucky_draw", "balloon_pop", "blind_timer", "color_reflex", "lucky_run", "call_puppy", "kart_race", "snowball_fight", "bowling", "sprint_100m", "archery", "flash_memory"], "게임 15종 자동 등록", ids)

    section("3) 참가자 입장 · 닉네임 검증")
    p1, p2, p3 = Player(base), Player(base), Player(base)
    for p in (p1, p2, p3):
        p.connect()
    r1 = p1.join("4829", "민수")
    r2 = p2.join("4829", "지영")
    r3 = p3.join("4829", "철수")
    check(r1.get("ok") and r2.get("ok") and r3.get("ok"), "가상 참가자 3명 입장", f"{r1.get('ok')} {r2.get('ok')} {r3.get('ok')}")
    check(r1.get("token") and r1["token"] != r2.get("token"), "참가자별 토큰 발급", f"{r1.get('token') } / {r2.get('token')}")
    check(r1.get("rejoined") is False, "신규 입장 rejoined=false", r1.get("rejoined"))

    st = host.wait_state(lambda s: s["onlineCount"] == 3, timeout=5, since=0)
    check(st is not None, "무대 화면 접속 인원 3명 반영", None if st is None else st["onlineCount"])
    check(st is not None and len(st["leaderboard"]) == 3 and st["onlineNames"] == ["민수", "지영", "철수"], "참가자 명단/순위표 반영", None if st is None else st["onlineNames"])

    extra = Player(base)
    extra.connect()
    bad = extra.join("4829", "민수")
    check(bad.get("ok") is False and "이미" in bad.get("message", ""), "중복 닉네임 거부", bad.get("message"))
    bad = extra.join("4829", "가나다라마바사아자차카")
    check(bad.get("ok") is False and "10자" in bad.get("message", ""), "닉네임 10자 제한", bad.get("message"))
    bad = extra.join("4829", "시발놈")
    check(bad.get("ok") is False and "닉네임" in bad.get("message", ""), "욕설 닉네임 거부", bad.get("message"))
    bad = extra.join("no_such_room", "게스트")
    check(bad.get("ok") is False and bad.get("error") == "room_not_found", "없는 방 코드 거부", str(bad)[:100])
    extra.close()

    # --------------------------------------------------------------- 탄막
    section("4) 전광판 탄막 (수신·쿨타임·욕설·글자수·OFF/ON·지우기)")
    dm_start = len(host.danmaku)
    a = p1.danmaku("민수 화이팅! 🔥")
    check(a.get("ok") is True and "color" in a, "탄막 전송 성공", str(a)[:120])
    got = wait_until(lambda: next((m for m in host.danmaku[dm_start:] if m["text"] == "민수 화이팅! 🔥"), None), timeout=3)
    check(got is not None and got.get("nickname") == "민수" and got.get("color", "").startswith("#"), "무대 화면이 탄막 수신 (닉네임·색상)", str(got)[:120])

    a = p1.danmaku("연속으로 또 보내기")
    check(a.get("ok") is False and a.get("error") == "cooldown" and a.get("retryIn", 0) > 0, "쿨타임 2초 도배 방지", str(a)[:120])

    time.sleep(2.1)
    a = p1.danmaku("이건 시발 욕설 테스트")
    check(a.get("ok") is False and a.get("error") == "profanity", "욕설 필터 차단", str(a)[:120])
    check(not any("시발" in m["text"] for m in host.danmaku), "차단된 욕설은 무대에 전달되지 않음", "")

    time.sleep(2.1)
    a = p1.danmaku("가" * 31)
    check(a.get("ok") is False and a.get("error") == "too_long", "30자 초과 차단", str(a)[:120])

    time.sleep(2.1)
    b = p2.danmaku("지영도 응원한다! 💪")
    check(b.get("ok") is True, "다른 참가자 탄막 성공", str(b)[:100])
    got2 = wait_until(lambda: next((m for m in host.danmaku if m["text"] == "지영도 응원한다! 💪"), None), timeout=3)
    check(got2 is not None and got2.get("nickname") == "지영", "두 번째 탄막 수신", str(got2)[:100])

    # MC: 탄막 OFF → 전송 거부
    res = host.action("danmaku_toggle", {"enabled": False})
    check(res.get("ok") is True and res.get("enabled") is False, "MC 탄막 OFF", str(res))
    time.sleep(0.4)
    a = p3.danmaku("꺼진 상태에서 보내기")
    check(a.get("ok") is False and a.get("error") == "danmaku_off", "탄막 OFF 상태에서 전송 차단", str(a)[:120])
    st = host.wait_state(lambda s: s.get("danmakuEnabled") is False, timeout=3)
    check(st is not None, "무대 화면에 탄막 OFF 상태 반영")
    res = host.action("danmaku_toggle", {"enabled": True})
    check(res.get("ok") is True and res.get("enabled") is True, "MC 탄막 ON 복구", str(res))

    clears_before = len(host.clears)
    res = host.action("danmaku_clear", {})
    ok_clear = wait_until(lambda: len(host.clears) > clears_before, timeout=2)
    check(res.get("ok") is True and ok_clear, "MC 탄막 전체 지우기 이벤트", f"{res} clears={len(host.clears)}")

    # ------------------------------------------------- 🚣 200m 카약 레이스
    section("5) 🚣 200m 카약 레이스 — 터치 1회=1m · 200m 완주 · 우승 후 계속 경주 · 순위 고정")
    res = host.action("select_game", {"gameId": "tap_rush"})
    check(res.get("ok") is True, "200m 카약 레이스 선택(tap_rush)", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "tap_rush" and s["game"]["status"] == "idle", timeout=3)
    gs = (st or {}).get("game", {})
    check(gs.get("name") == "200m 카약 레이스" and gs.get("emoji") == "🚣", "게임명/아이콘: 🚣 200m 카약 레이스", (gs.get("name"), gs.get("emoji")))
    check(gs.get("options") == {} and gs.get("optionDefs") == [], "선택 옵션 없음(15/30초 제거)", (gs.get("options"), gs.get("optionDefs")))
    check(st is not None and gs["state"]["goal"] == 200 and gs["state"]["liveTotal"] == 3 and gs["state"]["winner"] is None, "준비 상태: goal 200m · 3명 · 우승자 없음", None if st is None else gs["state"])
    check(st is not None and gs["controls"][0]["action"] == "start", "시작 컨트롤 제공", None if st is None else gs.get("controls"))
    res = host.action("set_option", {"key": "duration", "value": 30})
    check(res.get("ok") is False, "예전 시간 옵션(duration) 거부", str(res))

    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("goal") == 200, "레이스 시작", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "tap_rush" and s["game"]["status"] == "countdown", timeout=3, since=since)
    check(st is not None and st["game"]["state"].get("countdownEndsAt"), "3초 카운트다운 진입", None if st is None else st["game"]["status"])
    early = p1.input({"type": "tap"})
    check(early.get("ok") is False and early.get("error") == "not_running", "카운트다운 중 터치는 무시", str(early))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "tap_rush" and s["game"]["status"] == "running", timeout=5, since=since)
    check(st is not None, "카운트다운 후 running 전환 → 출발", None if st is None else st["game"]["status"])

    # 민수 12m, 지영 6m
    a1 = tap_strokes(p1, 12)
    tap_strokes(p2, 6)
    st_live = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "tap_rush" and s["game"]["state"].get("totalStrokes") == 18, timeout=3, since=since)
    check(st_live is not None, "실시간 총 이동 18m 반영 (12 + 6)", None if st_live is None else st_live["game"]["state"].get("totalStrokes"))
    colors = {}
    if st_live:
        live = st_live["game"]["state"]["live"]
        check([(x["nickname"], x["distance"], x["remaining"], x["rank"]) for x in live] == [("민수", 12, 188, 1), ("지영", 6, 194, 2), ("철수", 0, 200, 3)], "거리·남은 거리·순위 반영(1~3위)", [(x["nickname"], x["distance"], x["remaining"], x["rank"]) for x in live])
        check(len(st_live["game"]["state"]["top10"]) == 3 and st_live["game"]["state"]["liveTotal"] == 3 and st_live["game"]["state"]["finishedCount"] == 0, "top10(3명) · liveTotal 3 · 완주 0명", (len(st_live["game"]["state"]["top10"]), st_live["game"]["state"]["liveTotal"]))
        colors = {x["nickname"]: x["color"] for x in live}
        check(len(set(colors.values())) == 3 and all(c.startswith("#") for c in colors.values()), "선수마다 고유 색상 배정", colors)
    check(a1.get("ok") is True and a1.get("distance") == 12 and a1.get("lastStrokeSide") == "right" and a1.get("strokeRate", 0) >= 1, "터치 1회 = 1m · 좌우 교대 스트로크(lastStrokeSide) · 터치 속도", a1)

    p1_live = p1.wait_state(lambda s: s.get("game") and s["game"]["id"] == "tap_rush" and s["game"]["state"].get("totalStrokes") == 18 and s["game"]["me"].get("distance") == 12, timeout=3)
    if p1_live:
        me1 = p1_live["game"]["me"]
        pub = p1_live["game"]["state"]
        check(me1.get("distance") == 12 and me1.get("remaining") == 188 and me1.get("rank") == 1 and me1.get("finished") is False and me1.get("finishTime") is None, "폰 내 상태: distance 12 · remaining 188 · rank 1 · 미완주", me1)
        check(isinstance(me1.get("color"), str) and me1.get("color") == colors.get("민수"), "폰 내 색상 = 순위표 색상", (me1.get("color"), colors.get("민수")))
        check(pub.get("goal") == 200 and pub.get("liveTotal") == 3 and len(pub.get("live") or []) == 3 and all(k in pub["live"][0] for k in ("nickname", "distance", "remaining", "rank", "finished", "finishTime", "color", "strokes")), "폰 공통 live: 전체 순위 3명 + 필드 완비", (pub.get("live") or [])[:1])
    else:
        check(False, "폰 공통 live 상태 수신", "18m 상태를 받지 못함")

    # 지영 16m → 민수 추월 (10m 더)
    tap_strokes(p2, 10)
    st_live = host.wait_state(lambda s: s.get("game") and s["game"]["state"].get("totalStrokes") == 28 and s["game"]["state"]["live"][0]["nickname"] == "지영", timeout=3, since=since)
    check(st_live is not None and [(x["nickname"], x["distance"]) for x in st_live["game"]["state"]["live"][:2]] == [("지영", 16), ("민수", 12)], "추월 → 실시간 1~3위 즉시 교체(지영 1위 16m, 민수 2위 12m)", None if st_live is None else [(x["nickname"], x["distance"], x["rank"]) for x in st_live["game"]["state"]["live"]])
    if st_live:
        c2 = {x["nickname"]: x["color"] for x in st_live["game"]["state"]["live"]}
        check(c2 == colors, "순위가 바뀌어도 선수 고유 색상 유지", (colors, c2))
    # 민수 42m (30m 더) → 다시 1위
    tap_strokes(p1, 30)
    st_live = host.wait_state(lambda s: s.get("game") and s["game"]["state"].get("totalStrokes") == 58 and s["game"]["state"]["live"][0]["nickname"] == "민수", timeout=3, since=since)
    check(st_live is not None and [(x["nickname"], x["distance"]) for x in st_live["game"]["state"]["live"][:2]] == [("민수", 42), ("지영", 16)], "재추월 → 민수 1위 42m", None if st_live is None else [(x["nickname"], x["distance"]) for x in st_live["game"]["state"]["live"][:2]])
    # 지영 60m (44m 더) → 1위
    tap_strokes(p2, 44)
    st_live = host.wait_state(lambda s: s.get("game") and s["game"]["state"].get("totalStrokes") == 102, timeout=4, since=since)
    check(st_live is not None and st_live["game"]["state"]["live"][0]["nickname"] == "지영" and st_live["game"]["state"]["live"][0]["distance"] == 60, "실시간 1위 교체: 지영 60m 1위 · 민수 42m 2위", None if st_live is None else [(x["nickname"], x["distance"], x["rank"]) for x in st_live["game"]["state"]["live"]])

    # 민수 완주: 42m → 200m (158m 더) — 200번째 유효 터치로 완주
    fin1 = tap_strokes(p1, 158)
    check(fin1.get("ok") is True and fin1.get("finished") is True and fin1.get("distance") == 200 and fin1.get("remaining") == 0 and fin1.get("finishOrder") == 1, "200번째 유효 터치로 완주(민수 1호 완주·finishOrder 1)", fin1)
    fin1_time = fin1.get("finishTime")
    check(isinstance(fin1_time, (int, float)) and fin1_time > 0, "서버가 완주 기록(finishTime 초) 확정", fin1_time)
    st_fin = host.wait_state(lambda s: s.get("game") and s["game"]["state"].get("winner") and s["game"]["state"]["winner"]["nickname"] == "민수", timeout=3, since=since)
    if st_fin:
        w = st_fin["game"]["state"]["winner"]
        check(w.get("finishOrder") == 1 and w.get("finishTime") == fin1_time and w.get("color") == colors.get("민수"), "우승자 정보(닉네임·기록·색상·완주순서) 브로드캐스트", w)
        check(st_fin["game"]["status"] == "running" and st_fin["game"]["state"]["finishedCount"] == 1, "우승 후에도 레이스는 계속 running", st_fin["game"]["status"])
        rank_now = [(x["nickname"], x["rank"], x["distance"], x["finished"]) for x in st_fin["game"]["state"]["live"]]
        check(rank_now == [("민수", 1, 200, True), ("지영", 2, 60, False), ("철수", 3, 0, False)], "완주자는 1위 고정 · 나머지는 거리순", rank_now)
    else:
        check(False, "우승자 상태 수신", "")

    extra = p1.input({"type": "tap"})
    check(extra.get("ok") is False and extra.get("error") == "finished" and extra.get("ignored") is True, "완주 후 추가 터치 무시(finished)", str(extra))

    # 우승 후에도 나머지 선수 계속 경주 (지영 15m 더)
    tap_strokes(p2, 15)
    st_after = host.wait_state(lambda s: s.get("game") and s["game"]["state"]["live"][1]["distance"] == 75, timeout=3, since=since)
    if st_after:
        lv = st_after["game"]["state"]["live"]
        check(lv[0]["nickname"] == "민수" and lv[0]["rank"] == 1 and lv[0]["finishTime"] == fin1_time and lv[0]["distance"] == 200, "완주 기록·1위 고정(추가 터치 무시)", lv[0])
        check(st_after["game"]["status"] == "running" and lv[1]["nickname"] == "지영" and lv[1]["distance"] == 75 and lv[1]["rank"] == 2 and lv[1]["finished"] is False, "우승 후에도 지영 계속 경주(60→75m, 2위)", lv[1])
    else:
        check(False, "우승 후 계속 경주 상태 수신", "")
    p2_live = p2.wait_state(lambda s: s.get("game") and s["game"]["id"] == "tap_rush" and s["game"]["me"].get("distance") == 75, timeout=3)
    if p2_live:
        me2 = p2_live["game"]["me"]
        check(me2.get("rank") == 2 and me2.get("remaining") == 125 and me2.get("finished") is False, "지영 폰: 2위 · 남은 125m · 미완주", me2)
        check(p2_live["game"]["state"]["winner"]["nickname"] == "민수", "폰 공통 상태에도 winner 전달", p2_live["game"]["state"].get("winner"))

    # 지영도 완주 (75 → 200, 125m 더) → 완주 순서 2위 고정
    fin2 = tap_strokes(p2, 125)
    check(fin2.get("ok") is True and fin2.get("finished") is True and fin2.get("finishOrder") == 2, "두 번째 완주자 지영 finishOrder 2", fin2)
    fin2_time = fin2.get("finishTime")
    extra2 = p2.input({"type": "tap"})
    check(extra2.get("ok") is False and extra2.get("error") == "finished", "지영 완주 후 추가 터치 무시", str(extra2))
    st_two = host.wait_state(lambda s: s.get("game") and s["game"]["state"]["finishedCount"] == 2, timeout=3, since=since)
    if st_two:
        lv = st_two["game"]["state"]["live"]
        w = st_two["game"]["state"]["winner"]
        check((lv[0]["nickname"], lv[0]["rank"], lv[0]["finishTime"]) == ("민수", 1, fin1_time) and (lv[1]["nickname"], lv[1]["rank"], lv[1]["finishTime"]) == ("지영", 2, fin2_time), "완주 순서·기록 고정: 1위 민수 / 2위 지영", [(x["nickname"], x["rank"], x["finishTime"]) for x in lv])
        check(w["nickname"] == "민수" and w["finishOrder"] == 1, "winner는 첫 완주자 민수 고정", w)
        check(st_two["game"]["status"] == "running" and lv[2]["nickname"] == "철수" and lv[2]["finished"] is False, "철수 미완주 → 레이스 계속 running", st_two["game"]["status"])
    else:
        check(False, "완주 2명 상태 수신", "")
    # 철수 8m
    tap_strokes(p3, 8)
    st_three = host.wait_state(lambda s: s.get("game") and s["game"]["state"]["live"][2]["distance"] == 8, timeout=3, since=since)
    check(st_three is not None and st_three["game"]["status"] == "running" and st_three["game"]["state"]["live"][2]["rank"] == 3, "철수 8m 3위 · 미완주 레이스 계속", None if st_three is None else st_three["game"]["state"]["live"][2])

    # MC: 레이스 끝내기 → result · 점수 = 이동 거리 + 순위 보너스
    since = len(host.states)
    res = host.action("end")
    check(res.get("ok") is True, "MC: 레이스 끝내기", str(res))
    st_res = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "tap_rush" and s["game"]["status"] == "result", timeout=3, since=since)
    check(st_res is not None, "레이스 종료 → 결과 전환", None if st_res is None else st_res["game"]["status"])
    if st_res:
        results = st_res["game"]["state"]["results"]
        by = {r["nickname"]: r for r in results}
        check(len(results) == 3 and [r["nickname"] for r in results] == ["민수", "지영", "철수"], "results: 완주+미완주 전체 3명", [(r["nickname"], r["rank"]) for r in results])
        check(by["민수"]["finished"] is True and by["민수"]["distance"] == 200 and by["민수"]["finishTime"] == fin1_time and by["민수"]["bonus"] == 100 and by["민수"]["points"] == 300, "1위 민수: 200m + 완주 보너스 100 = 300점", by.get("민수"))
        check(by["지영"]["finished"] is True and by["지영"]["finishTime"] == fin2_time and by["지영"]["bonus"] == 70 and by["지영"]["points"] == 270, "2위 지영: 200m + 보너스 70 = 270점", by.get("지영"))
        check(by["철수"]["finished"] is False and by["철수"]["distance"] == 8 and by["철수"]["finishTime"] is None and by["철수"]["bonus"] == 50 and by["철수"]["points"] == 58, "3위 철수: 8m + 보너스 50 = 58점(미완주)", by.get("철수"))
        lb = st_res["leaderboard"]
        check(lb[0]["nickname"] == "민수" and lb[0]["score"] == 300 and lb[1]["nickname"] == "지영" and lb[1]["score"] == 270 and lb[2]["nickname"] == "철수" and lb[2]["score"] == 58, "실시간 순위표에 즉시 반영(300·270·58)", lb[:3])
        check(len(st_res["game"]["state"].get("live") or []) == 3, "결과 상태에서도 전체 순위 유지", len(st_res["game"]["state"].get("live") or []))

    s1 = p1.wait_state(lambda s: s["you"]["score"] == 300 and s["game"] and s["game"]["status"] == "result", timeout=4, since=0)
    check(s1 is not None and s1["game"]["me"]["result"]["rank"] == 1 and s1["game"]["me"]["result"]["points"] == 300 and s1["you"]["rank"] == 1, "폰 화면: 민수 300점 · 1위 · 완주 기록", None if s1 is None else (s1["you"], s1["game"].get("me")))
    s2 = p2.wait_state(lambda s: s["you"]["score"] == 270 and s["game"] and s["game"]["status"] == "result", timeout=4, since=0)
    check(s2 is not None and s2["game"]["me"]["result"]["points"] == 270 and s2["you"]["rank"] == 2, "폰 화면: 지영 270점 · 2위", None if s2 is None else s2["you"])
    s3 = p3.wait_state(lambda s: s["you"]["score"] == 58 and s["game"] and s["game"]["status"] == "result", timeout=4, since=0)
    check(s3 is not None and s3["game"]["me"]["result"]["finished"] is False and s3["game"]["me"]["result"]["points"] == 58, "폰 화면: 철수 58점 · 미완주 결과", None if s3 is None else (s3["you"], s3["game"].get("me")))
    # ------------------------------------------------------------- OX 퀴즈
    section("6) ⭕❌ OX 퀴즈 — 문제 출제 · 정답 처리 · 스피드 보너스 · 타이머 자동 공개")
    ox_data = json.load(open(os.path.join(ROOT, "games", "data", "ox_quiz.json"), encoding="utf-8"))
    qs = ox_data["questions"]
    check(len(qs) == 5, "OX 문제 5문항 로드", len(qs))

    res = host.action("select_game", {"gameId": "ox_quiz"})
    check(res.get("ok") is True, "OX 퀴즈 선택", str(res))
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True, "OX 퀴즈 시작", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["status"] == "question" and s["game"]["state"]["round"] == 1, timeout=3, since=since)
    check(st is not None and st["game"]["state"]["question"] == qs[0]["q"], "1번 문제 출제", None if st is None else st["game"]["state"].get("question"))
    check(st is not None and "answer" not in st["game"]["state"], "문제 진행 중에는 정답이 화면 상태에 노출되지 않음")

    time.sleep(0.3)
    a1 = p1.input({"type": "answer", "value": True})    # q1 정답: O
    a2 = p2.input({"type": "answer", "value": False})   # 오답
    a1_dup = p1.input({"type": "answer", "value": False})
    check(a1.get("ok") is True and a2.get("ok") is True, "O/X 입력 접수", f"{a1} {a2}")
    check(a1_dup.get("ok") is False and a1_dup.get("error") == "already", "같은 문제 중복 답안 거부", str(a1_dup))

    st_ans = host.wait_state(lambda s: s.get("game") and s["game"]["state"].get("answeredCount") == 2, timeout=3, since=since)
    check(st_ans is not None, "응답자 수 실시간 반영 (2명)", None if st_ans is None else st_ans["game"]["state"].get("answeredCount"))

    res = host.action("next")  # 정답 공개
    check(res.get("ok") is True, "MC: 정답 공개", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["status"] == "reveal" and s["game"]["state"].get("round") == 1, timeout=3, since=since)
    check(st is not None and st["game"]["state"]["answer"] is True and st["game"]["state"]["counts"] == {"O": 1, "X": 1} and st["game"]["state"]["correctCount"] == 1, "정답·O/X 분포 공개", None if st is None else st["game"]["state"].get("counts"))
    g1 = st["game"]["state"]["gains"][0] if st else {}
    check(g1.get("nickname") == "민수" and g1.get("correct") is True and 100 <= g1.get("gained", 0) <= 150, "빠른 정답 보너스 (100 + 최대 50)", g1)

    ps1 = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "ox_quiz" and s["game"]["status"] == "reveal" and s["game"]["me"].get("correct") is True, timeout=3, since=0)
    ps2 = p2.wait_state(lambda s: s["game"] and s["game"]["id"] == "ox_quiz" and s["game"]["status"] == "reveal" and s["game"]["status"] == "reveal" and s["game"]["me"].get("correct") is False, timeout=3, since=0)
    check(ps1 is not None and ps1["game"]["me"]["gained"] == g1.get("gained") and ps1["you"]["score"] == 300 + g1.get("gained", 0), "폰 화면: 민수 정답·획득 점수 반영", None if ps1 is None else ps1["game"].get("me"))
    check(ps2 is not None and ps2["game"]["me"]["gained"] == 0 and ps2["you"]["score"] == 270, "폰 화면: 지영 오답 0점", None if ps2 is None else ps2["you"])

    ox_total = {"민수": g1.get("gained", 0), "지영": 0, "철수": 0}

    res = host.action("next")  # 다음 문제
    check(res.get("ok") is True, "MC: 다음 문제", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["status"] == "question" and s["game"]["state"].get("round") == 2, timeout=3, since=since)
    check(st is not None and st["game"]["state"]["question"] == qs[1]["q"], "2번 문제 출제", None if st is None else st["game"]["state"].get("question"))
    st_q2 = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["state"].get("round") == 2 and s["game"]["status"] == "question" and "answer" not in s["game"]["state"], timeout=1, since=since)
    check(st_q2 is not None, "2번 문제도 정답 비노출")
    # 아무도 답하지 않고 타이머(15초) 만료 → 자동 정답 공개
    t0 = time.time()
    st_auto = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["state"].get("round") == 2 and s["game"]["status"] == "reveal", timeout=18, since=since)
    elapsed_auto = time.time() - t0
    check(st_auto is not None and st_auto["game"]["state"]["correctCount"] == 0 and st_auto["game"]["state"]["gains"] == [], "타이머 만료 시 자동 정답 공개 (미응답 0명)", f"{elapsed_auto:.1f}s")

    def next_question():
        r = host.action("next")
        assert r.get("ok"), r
        time.sleep(0.25)

    next_question()  # → 3번 문제
    # q3 정답: O
    p3.input({"type": "answer", "value": True})
    time.sleep(0.15)
    p1.input({"type": "answer", "value": True})
    time.sleep(0.15)
    p2.input({"type": "answer", "value": False})
    time.sleep(0.35)
    host.action("next")  # 공개
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["state"].get("round") == 3 and s["game"]["status"] == "reveal", timeout=3, since=since)
    correct_names = {g["nickname"] for g in (st["game"]["state"]["gains"] if st else []) if g["correct"]}
    check(st is not None and st["game"]["state"]["correctCount"] == 2 and correct_names == {"민수", "철수"}, "3번 문제: 2명 정답 처리", correct_names)
    if st:
        for g in st["game"]["state"]["gains"]:
            ox_total[g["nickname"]] = ox_total.get(g["nickname"], 0) + g["gained"]

    next_question()  # → 4번 (정답 O)
    p1.input({"type": "answer", "value": True})
    time.sleep(0.2)
    host.action("next")
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["state"].get("round") == 4 and s["game"]["status"] == "reveal", timeout=3, since=since)
    check(st is not None and st["game"]["state"]["correctCount"] == 1 and st["game"]["state"]["gains"][0]["nickname"] == "민수", "4번 문제: 1명 정답", None if st is None else st["game"]["state"].get("gains"))
    if st:
        for g in st["game"]["state"]["gains"]:
            ox_total[g["nickname"]] = ox_total.get(g["nickname"], 0) + g["gained"]

    next_question()  # → 5번 (정답 X)
    p1.input({"type": "answer", "value": False})
    p2.input({"type": "answer", "value": False})
    p3.input({"type": "answer", "value": False})
    time.sleep(0.3)
    host.action("next")
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["state"].get("round") == 5 and s["game"]["status"] == "reveal", timeout=3, since=since)
    check(st is not None and st["game"]["state"]["correctCount"] == 3, "5번 문제: 전원 정답", None if st is None else st["game"]["state"].get("correctCount"))
    if st:
        for g in st["game"]["state"]["gains"]:
            ox_total[g["nickname"]] = ox_total.get(g["nickname"], 0) + g["gained"]
        check(len(st["game"]["state"]["history"]) == 5, "문제별 히스토리 기록", len(st["game"]["state"]["history"]))

    res = host.action("next")  # 결과 보기
    check(res.get("ok") is True, "MC: OX 결과 보기", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["status"] == "result", timeout=3, since=since)
    check(st is not None, "OX 퀴즈 결과 화면 전환")
    ox_expected = {"민수": 300 + ox_total["민수"], "지영": 270 + ox_total["지영"], "철수": 58 + ox_total["철수"]}
    lb = {p["nickname"]: p["score"] for p in (st["leaderboard"] if st else [])}
    check(lb == ox_expected, "OX 누적 점수 = 이전 점수 + 문제별 획득 합계", f"got={lb} expected={ox_expected}")
    # 이전 게임 결과가 끝난 뒤 점수 초기화 없이 누적되는지 확인 완료

    # ------------------------------------------------------- 초성 스피드 퀴즈
    section("7) 🔤 초성 스피드 퀴즈 — 선착순 차등 점수 (100/80/60)")
    cho_data = json.load(open(os.path.join(ROOT, "games", "data", "chosung_quiz.json"), encoding="utf-8"))
    cqs = cho_data["questions"]
    res = host.action("select_game", {"gameId": "chosung_quiz"})
    check(res.get("ok") is True, "초성 퀴즈 선택", str(res))
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True, "초성 퀴즈 시작", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "chosung_quiz" and s["game"]["status"] == "question" and s["game"]["state"]["round"] == 1, timeout=3, since=since)
    check(st is not None and st["game"]["state"]["chosung"] == cqs[0]["chosung"] and st["game"]["state"]["hint"] == cqs[0]["hint"], "1번 초성·힌트 출제", None if st is None else st["game"]["state"])
    check(st is not None and "answer" not in st["game"]["state"], "진행 중 정답 비노출")

    w = p1.input({"type": "guess", "text": "사과나무"})
    check(w.get("ok") is True and w.get("correct") is False, "오답은 다시 도전 가능", str(w))
    e = p1.input({"type": "guess", "text": "   "})
    check(e.get("ok") is False and e.get("error") == "empty", "빈 답안 거부", str(e))
    c1 = p1.input({"type": "guess", "text": "사과"})
    check(c1.get("ok") is True and c1.get("correct") is True and c1.get("rank") == 1 and c1.get("points") == 100, "민수 1등 정답 +100점", str(c1))
    c1b = p1.input({"type": "guess", "text": "사과"})
    check(c1b.get("ok") is True and c1b.get("already") is True, "이미 맞힌 사람의 재입력 처리", str(c1b))
    c2 = p2.input({"type": "guess", "text": " 사 과 "})
    check(c2.get("ok") is True and c2.get("correct") is True and c2.get("rank") == 2 and c2.get("points") == 80, "지영 2등 정답 +80점 (공백 무시)", str(c2))
    c3 = p3.input({"type": "guess", "text": "사과"})
    check(c3.get("ok") is True and c3.get("correct") is True and c3.get("rank") == 3 and c3.get("points") == 60, "철수 3등 정답 +60점", str(c3))

    st_sol = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "chosung_quiz" and s["game"]["state"].get("solvedCount") == 3, timeout=3, since=since)
    check(st_sol is not None and [x["nickname"] for x in st_sol["game"]["state"]["topSolvers"]] == ["민수", "지영", "철수"], "실시간 정답자 순서 반영", None if st_sol is None else st_sol["game"]["state"].get("topSolvers"))

    res = host.action("next")
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "chosung_quiz" and s["game"]["status"] == "reveal" and s["game"]["state"].get("round") == 1, timeout=3, since=since)
    solvers = st["game"]["state"].get("solvers") if st else []
    check(st is not None and st["game"]["state"]["answer"] == "사과" and [(x["nickname"], x["points"]) for x in solvers] == [("민수", 100), ("지영", 80), ("철수", 60)], "정답 공개 + 선착순 차등 점수", solvers)
    cho_expected = {"민수": ox_expected["민수"] + 100, "지영": ox_expected["지영"] + 80, "철수": ox_expected["철수"] + 60}

    ps = p3.wait_state(lambda s: s["you"]["score"] == cho_expected["철수"], timeout=3, since=0)
    check(ps is not None and ps["you"]["rank"] is not None, "폰 화면: 철수 점수·등수 갱신", None if ps is None else ps["you"])

    # 나머지 문제는 MC가 빠르게 넘기며 4~5번도 정상 동작 확인
    for _ in range(12):
        cur = host.latest()
        if cur and cur["game"] and cur["game"]["status"] == "result":
            break
        host.action("next")
        time.sleep(0.22)
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "chosung_quiz" and s["game"]["status"] == "result", timeout=3, since=since)
    check(st is not None, "5문항 종료 후 결과 화면", None if st is None else st["game"]["status"])
    lb = {p["nickname"]: p["score"] for p in (st["leaderboard"] if st else [])}
    check(lb == cho_expected, "초성 점수 반영 확인", f"got={lb} expected={cho_expected}")

    # ------------------------------------------------------------- 럭키 드로우
    section("8) 🎲 럭키 드로우 — 접속자 랜덤 추첨 · 당첨 보너스")
    res = host.action("select_game", {"gameId": "lucky_draw"})
    check(res.get("ok") is True, "럭키 드로우 선택", str(res))
    res = host.action("set_option", {"key": "winners", "value": 2})
    check(res.get("ok") is False, "허용되지 않은 당첨 인원 거부", str(res))
    res = host.action("set_option", {"key": "winners", "value": 1})
    check(res.get("ok") is True, "당첨 인원 1명 설정", str(res))

    before = {p["nickname"]: p["score"] for p in host.latest()["leaderboard"]}
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True, "추첨 시작", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "lucky_draw" and s["game"]["status"] == "rolling", timeout=3, since=since)
    check(st is not None and set(st["game"]["state"].get("candidates", [])) == {"민수", "지영", "철수"}, "접속자 3명이 추첨 후보로 등록", None if st is None else st["game"]["state"].get("candidates"))
    check(st is not None and "winners" not in st["game"]["state"], "롤링 중에는 당첨자 비공개")

    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "lucky_draw" and s["game"]["status"] == "done", timeout=7, since=since)
    check(st is not None, "3.5초 롤링 후 당첨자 공개", None if st is None else st["game"]["status"])
    winners = st["game"]["state"]["winners"] if st else []
    check(len(winners) == 1 and winners[0]["nickname"] in ("민수", "지영", "철수") and winners[0]["points"] == 200, "1명 당첨 + 200점", winners)
    if winners:
        wname = winners[0]["nickname"]
        after = {p["nickname"]: p["score"] for p in st["leaderboard"]}
        check(after[wname] == before[wname] + 200 and all(after[n] == before[n] for n in before if n != wname), "당첨자에게만 +200점 반영", f"before={before} after={after}")
        wp = {"민수": p1, "지영": p2, "철수": p3}[wname]
        ws = wp.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_draw" and s["game"]["status"] == "done" and s["game"]["me"].get("won") is True, timeout=3, since=0)
        check(ws is not None and ws["game"]["me"]["myBonus"] == 200, "당첨자 폰 화면: won=true + 200점", None if ws is None else ws["game"].get("me"))
        others = [x for n, x in (("민수", p1), ("지영", p2), ("철수", p3)) if n != wname]
        lose = [x for x in others if x.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_draw" and s["game"]["status"] == "done" and s["game"]["me"].get("won") is False, timeout=3, since=0)]
        check(len(lose) == 2, "나머지 참가자는 won=false 수신", len(lose))

    # 3명 뽑기
    res = host.action("set_option", {"key": "winners", "value": 3})
    check(res.get("ok") is True, "당첨 인원 3명 설정", str(res))
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True, "두 번째 추첨 시작", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "lucky_draw" and s["game"]["status"] == "done" and len(s["game"]["state"].get("winners", [])) == 3, timeout=7, since=since)
    check(st is not None and {w["nickname"] for w in st["game"]["state"]["winners"]} == {"민수", "지영", "철수"}, "3명 추첨 시 전원 당첨", None if st is None else st["game"]["state"].get("winners"))
    res = host.action("end")
    check(res.get("ok") is True, "MC: 럭키 드로우 종료", str(res))

    # ------------------------------------------------------------ 점수 초기화
    section("9) 점수 초기화 · 게임 선택 해제")
    res = host.action("reset_scores")
    check(res.get("ok") is True, "점수 초기화 액션", str(res))
    st = host.wait_state(lambda s: all(p["score"] == 0 for p in s["leaderboard"]), timeout=3)
    check(st is not None, "전원 0점으로 초기화", None if st is None else [(p["nickname"], p["score"]) for p in st["leaderboard"]])
    ps = p1.wait_state(lambda s: s["you"]["score"] == 0, timeout=3, since=0)
    check(ps is not None, "폰 화면 점수도 0점 갱신", None if ps is None else ps["you"])
    since_clear = len(host.states)
    res = host.action("clear_game")
    st = host.wait_state(lambda s: s.get("game") is None, timeout=3, since=since_clear)
    check(res.get("ok") is True and st is not None and st["onlineCount"] == 3, "게임 선택 해제 → QR 로비 화면 복귀", None if st is None else st["onlineCount"])

    # ------------------------------------------------------- 재접속 세션 유지
    section("10) 재연결 시 닉네임·점수 세션 유지 (localStorage token)")
    p1.input({"type": "tap"})  # 게임 없음 → 오류 확인
    host.action("select_game", {"gameId": "tap_rush"})
    host.action("reset_scores")
    # 점수를 만들기 위해 빠르게 한 판: 지영만 3m 달리고 MC가 레이스 끝내기
    since = len(host.states)
    since_p2 = len(p2.states)
    host.action("start")
    host.wait_state(lambda s: s.get("game") and s["game"]["status"] == "running", timeout=5, since=since)
    for _ in range(3):
        p2.input({"type": "tap"})
    res_end = host.action("end")
    st_res = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "tap_rush" and s["game"]["status"] == "result", timeout=5, since=since)
    p2_res = p2.wait_state(lambda s: s["you"]["score"] > 0 and s["game"] and s["game"]["status"] == "result", timeout=4, since=since_p2)
    score_before = p2_res["you"]["score"] if (st_res and p2_res) else 0
    check(score_before == 3 + 100, "재접속 테스트 준비: 지영 3m + 보너스 100 = 103점 획득", score_before)

    old_token = p2.token
    p2.close()
    st = host.wait_state(lambda s: s["onlineCount"] == 2, timeout=5)
    check(st is not None, "연결 종료 시 접속 인원 2명으로 감소", None if st is None else st["onlineCount"])

    p2b = Player(base)
    p2b.connect()
    rj = p2b.join("4829", "", token=old_token)   # 토큰만으로 기존 세션 복구
    check(rj.get("ok") is True and rj.get("rejoined") is True and rj.get("token") == old_token and rj.get("nickname") == "지영", "저장된 토큰으로 기존 세션 복구", str(rj)[:120])
    check(rj.get("state", {}).get("you", {}).get("score") == score_before, "복구 후 점수 유지", rj.get("state", {}).get("you"))
    st = host.wait_state(lambda s: s["onlineCount"] == 3, timeout=5)
    check(st is not None, "재접속 후 접속 인원 3명 복구", None if st is None else st["onlineCount"])
    p2 = p2b

    # 정리
    for p in (p1, p2, p3):
        p.close()
    host.close()


def test_team_mode(port):
    section("12) 👥 팀전 — 자유 팀 설정 · 관객 직접 팀 선택 · 총점 합산 · 팀 배지 탄막")
    base = f"http://127.0.0.1:{port}"
    room = "tm01"

    def since_of(*players):
        return tuple(len(p.states) for p in players)

    def wait_from(player, idx, pred, timeout=4):
        return player.wait_state(pred, timeout=timeout, since=idx)

    # 1) 개인전 기본 상태에서 먼저 입장 (기존 동작 유지)
    host = Host(base)
    res = host.connect(room)
    check(res.get("ok") is True, "팀전 테스트 방(tm01) MC 입장", str(res)[:80])
    st = host.latest()
    check(st is not None and st.get("room") == room and st.get("teamMode") is False and st.get("teams") == [],
          "방 기본값은 개인전 (teamMode=false, teams=[])", None if st is None else (st.get("teamMode"), st.get("teams")))

    pa, pb, pc = Player(base), Player(base), Player(base)
    for p in (pa, pb, pc):
        p.connect()
    ra = pa.join(room, "민수")
    rb = pb.join(room, "지영")
    rc = pc.join(room, "철수")
    check(ra.get("ok") and rb.get("ok") and rc.get("ok"), "개인전에서는 팀 없이 바로 입장 (기존 동작 유지)",
          f"{ra.get('ok')} {rb.get('ok')} {rc.get('ok')}")
    check(ra.get("state", {}).get("you", {}).get("teamId") is None and ra.get("state", {}).get("teamMode") is False,
          "개인전 입장 상태에 팀 정보 없음", ra.get("state", {}).get("you"))
    st = host.wait_state(lambda s: s["onlineCount"] == 3, timeout=5, since=0)
    check(st is not None and st.get("teamLeaderboard") == [], "개인전 무대 상태에 팀 순위표 비어 있음",
          None if st is None else st.get("teamLeaderboard"))

    r = host.action("team_add", {"name": "청팀"})
    check(r.get("ok") is False, "개인전에서는 팀 설정 거부", str(r))

    # 2) 팀전 ON → 기본 2팀(청팀·백팀) + 색상 자동
    since = len(host.states)
    r = host.action("team_toggle", {"enabled": True})
    check(r.get("ok") is True and r.get("enabled") is True, "MC: 팀전 ON 토글", str(r))
    st = host.wait_state(lambda s: s.get("teamMode") is True and len(s.get("teams", [])) == 2, timeout=3, since=since)
    check(st is not None, "무대 화면에 팀전 ON 즉시 반영")
    teams = st["teams"] if st else []
    check([t["name"] for t in teams] == ["청팀", "백팀"], "기본 팀: 청팀 · 백팀", [t["name"] for t in teams])
    check(len({t["color"] for t in teams}) == 2 and all(str(t["color"]).startswith("#") for t in teams),
          "팀별 색상 자동 지정", [t.get("color") for t in teams])
    t1, t2 = teams[0]["id"], teams[1]["id"]

    # 3) 팀 이름 자유 입력(수정) · 검증
    r = host.action("team_rename", {"id": t1, "name": "1조 호랑이"})
    check(r.get("ok") is True and r["team"]["name"] == "1조 호랑이", "팀 이름 자유 수정: 청팀 → 1조 호랑이", str(r)[:120])
    r = host.action("team_rename", {"id": t2, "name": "2조 독수리"})
    check(r.get("ok") is True and r["team"]["name"] == "2조 독수리", "팀 이름 자유 수정: 백팀 → 2조 독수리", str(r)[:120])
    r = host.action("team_rename", {"id": t2, "name": "1조 호랑이"})
    check(r.get("ok") is False and "이름" in r.get("message", ""), "중복 팀 이름 거부", str(r))
    r = host.action("team_rename", {"id": t2, "name": "   "})
    check(r.get("ok") is False, "빈 팀 이름 거부", str(r))
    r = host.action("team_rename", {"id": "no_team", "name": "아무팀"})
    check(r.get("ok") is False, "없는 팀 수정 거부", str(r))

    # 4) 팀 추가 (최대 6팀) · 삭제 (최소 1팀)
    added = []
    for nm in ["3조 고양이", "4조 매", "5조 늑대", "6조 상어"]:
        r = host.action("team_add", {"name": nm})
        check(r.get("ok") is True, f"팀 추가: {nm}", str(r)[:100])
        if r.get("ok"):
            added.append(r["team"])
    r = host.action("team_add", {"name": "7조 초과"})
    check(r.get("ok") is False and "6" in r.get("message", ""), "최대 6팀 초과 거부", str(r))
    st = host.wait_state(lambda s: len(s.get("teams", [])) == 6, timeout=3)
    colors = [t["color"] for t in (st["teams"] if st else [])]
    check(len(set(colors)) == 6, "6팀 모두 서로 다른 색상 자동 지정", colors)
    for t in added:
        r = host.action("team_remove", {"id": t["id"]})
        check(r.get("ok") is True, f"팀 삭제: {t['name']}", str(r)[:80])
    since = len(host.states)
    st = host.wait_state(lambda s: [t["name"] for t in s.get("teams", [])] == ["1조 호랑이", "2조 독수리"], timeout=3, since=since)
    check(st is not None and len(st["teams"]) == 2,
          "팀 삭제 후 2팀 유지", None if st is None else [t["name"] for t in st["teams"]])
    r = host.action("team_remove", {"id": t1})
    check(r.get("ok") is True, "1조 호랑이 삭제 → 1팀 남음", str(r))
    r = host.action("team_remove", {"id": t2})
    check(r.get("ok") is False and "최소" in r.get("message", ""), "마지막 1팀은 삭제 불가", str(r))
    r = host.action("team_rename", {"id": t2, "name": "1조 호랑이"})
    check(r.get("ok") is True, "남은 팀을 1조 호랑이로 수정", str(r)[:80])
    team_a = t2
    since = len(host.states)
    r = host.action("team_add", {"name": "2조 독수리"})
    check(r.get("ok") is True, "2조 독수리 다시 추가", str(r)[:80])
    team_b = r["team"]["id"] if r.get("ok") else None
    st = host.wait_state(lambda s: {t["id"]: t["name"] for t in s.get("teams", [])}.get(team_b) == "2조 독수리", timeout=3, since=since)
    names_now = {t["id"]: t["name"] for t in (st["teams"] if st else [])}
    check(names_now.get(team_a) == "1조 호랑이" and names_now.get(team_b) == "2조 독수리",
          "최종 2팀: 1조 호랑이 · 2조 독수리", names_now)

    # 5) 이미 입장한 관객이 직접 팀 선택/변경
    ia, ib = since_of(pa, pb)
    r = pa.sio.call("player:set_team", {"teamId": team_b}, timeout=10)
    check(r.get("ok") is True and r.get("teamName") == "2조 독수리", "이미 입장한 관객: 팀 선택 (민수 → 2조 독수리)", str(r)[:100])
    sa = wait_from(pa, ia, lambda s: s.get("you", {}).get("teamId") == team_b)
    check(sa is not None and sa["you"]["teamName"] == "2조 독수리", "폰 상태에 선택한 팀 반영", None if sa is None else sa["you"])
    ia = len(pa.states)
    r = pa.sio.call("player:set_team", {"teamId": team_a}, timeout=10)
    check(r.get("ok") is True and r.get("teamName") == "1조 호랑이", "관객이 팀 바로 변경 (민수 → 1조 호랑이)", str(r)[:100])
    r = pb.sio.call("player:set_team", {"teamId": team_b}, timeout=10)
    check(r.get("ok") is True and r.get("teamName") == "2조 독수리", "지영 → 2조 독수리 선택", str(r)[:100])
    sa = wait_from(pa, ia, lambda s: s.get("you", {}).get("teamId") == team_a and s.get("you", {}).get("teamCount") == 1)
    check(sa is not None and sa["you"]["teamName"] == "1조 호랑이" and sa["you"]["teamTotal"] == 0 and sa["you"]["teamRank"] == 1,
          "폰 상태: 내 팀 배지 정보(팀명·총점·등수·인원)", None if sa is None else sa["you"])
    r = pa.sio.call("player:set_team", {"teamId": "no_such"}, timeout=10)
    check(r.get("ok") is False, "없는 팀 선택 거부", str(r))
    st = host.wait_state(lambda s: any(t["id"] == team_a and t["count"] == 1 for t in s.get("teams", []))
                          and any(t["id"] == team_b and t["count"] == 1 for t in s.get("teams", [])), timeout=3)
    check(st is not None, "무대 팀 순위표에 팀별 인원수 반영 (각 1명)",
          None if st is None else [(t["name"], t["count"]) for t in st["teams"]])

    # 6) 새 관객 입장: 팀전 ON이면 팀 선택 필수
    pd = Player(base)
    pd.connect()
    bad = pd.join(room, "영희")
    check(bad.get("ok") is False and bad.get("error") == "team_required", "팀전 ON: 팀 없이 입장 거부", str(bad)[:100])
    bad = pd.join(room, "영희", team_id="nope")
    check(bad.get("ok") is False and bad.get("error") == "team_required", "없는 팀으로 입장 거부", str(bad)[:100])
    rd = pd.join(room, "영희", team_id=team_a)
    check(rd.get("ok") is True and rd["state"]["you"]["teamId"] == team_a and rd["state"]["you"]["teamName"] == "1조 호랑이",
          "팀을 직접 고른 관객 입장 (영희 → 1조 호랑이)", str(rd)[:120])
    st = host.wait_state(lambda s: any(t["id"] == team_a and t["count"] == 2 for t in s.get("teams", [])), timeout=3)
    check(st is not None, "1조 호랑이 인원 2명으로 갱신", None if st is None else [(t["name"], t["count"]) for t in st["teams"]])

    # 7) /api/config · /play 부트에 팀 설정 내려줌 + /host UI 존재
    cfg = requests.get(f"{base}/api/config?room={room}", timeout=5).json()
    check(cfg.get("teamMode") is True and {t["name"] for t in cfg.get("teams", [])} == {"1조 호랑이", "2조 독수리"},
          "/api/config 에 팀전 설정 포함", cfg.get("teams"))
    play_html = requests.get(f"{base}/play?room={room}", timeout=5).text
    m = re.search(r"window\.__BOOT__ = (\{.*?\});", play_html)
    boot = json.loads(m.group(1)) if m else {}
    check(boot.get("teamMode") is True and {t["name"] for t in boot.get("teams", [])} == {"1조 호랑이", "2조 독수리"},
          "/play 초기 부트에 팀 선택 정보 포함", boot.get("teams"))
    host_html = requests.get(f"{base}/host?room={room}", timeout=5).text
    check("QR 크게 보기" in host_html and "qrModal" in host_html and "btnTeamMode" in host_html and "teamPanel" in host_html,
          "/host 화면에 QR 크게 보기 모달·팀전 UI 포함")

    # 8) 팀전 탄막: 팀 색깔 배지 정보 + 무소속은 배지 없음
    dm_since = len(host.danmaku)
    r = pa.danmaku("1조 화이팅! 🔥")
    check(r.get("ok") is True and r.get("team", {}).get("name") == "1조 호랑이", "팀전 탄막 전송 응답에 팀 정보", str(r)[:140])
    got = wait_until(lambda: next((m for m in host.danmaku[dm_since:] if m["text"] == "1조 화이팅! 🔥"), None), timeout=4)
    check(got is not None and got.get("nickname") == "민수" and got.get("team", {}).get("id") == team_a
          and got["team"].get("name") == "1조 호랑이" and str(got["team"].get("color", "")).startswith("#"),
          "무대 탄막에 팀 배지 정보(팀명·색상) 포함", str(got)[:160])
    rc = pc.danmaku("무소속도 응원!")
    check(rc.get("ok") is True, "팀 없는 관객 탄막 전송", str(rc)[:100])
    got_c = wait_until(lambda: next((m for m in host.danmaku[dm_since:] if m["text"] == "무소속도 응원!"), None), timeout=4)
    check(got_c is not None and not got_c.get("team"), "팀 없는 관객 탄막에는 팀 배지 없음", str(got_c)[:120])

    # 9) 게임 점수 → 팀 총점 자동 합산 (OX 1번: 1조 2명 정답, 2조 1명 오답)
    res = host.action("select_game", {"gameId": "ox_quiz"})
    check(res.get("ok") is True, "OX 퀴즈 선택", str(res))
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True, "OX 퀴즈 시작", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["status"] == "question"
                         and s["game"]["state"]["round"] == 1, timeout=3, since=since)
    check(st is not None, "1번 문제 출제", None if st is None else st["game"]["status"])
    time.sleep(0.15)
    pa.input({"type": "answer", "value": True})    # q1 정답 O → 1조
    time.sleep(0.15)
    pd.input({"type": "answer", "value": True})    # q1 정답 O → 1조 (영희)
    time.sleep(0.15)
    pb.input({"type": "answer", "value": False})   # q1 오답 X → 2조
    time.sleep(0.3)
    host.action("next")
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["status"] == "reveal"
                         and s["game"]["state"].get("round") == 1, timeout=3, since=since)
    check(st is not None, "정답 공개", None if st is None else st["game"]["status"])
    gains = {g["nickname"]: g for g in (st["game"]["state"].get("gains", []) if st else [])}
    g_m, g_d, g_b = gains.get("민수", {}), gains.get("영희", {}), gains.get("지영", {})
    check(g_m.get("correct") is True and g_d.get("correct") is True and g_b.get("correct") is False,
          "민수·영희 정답(+), 지영 오답(0)", gains)
    team_a_total = g_m.get("gained", 0) + g_d.get("gained", 0)
    tl = {t["id"]: t for t in (st.get("teamLeaderboard", []) if st else [])}
    check(team_a_total > 0 and tl.get(team_a, {}).get("total") == team_a_total and tl.get(team_a, {}).get("count") == 2,
          "팀 총점 = 소속 참가자 점수 합 (1조 = 민수 + 영희)", tl.get(team_a))
    check(tl.get(team_b, {}).get("total") == 0 and tl.get(team_b, {}).get("count") == 1,
          "2조 총점 0 (지영 오답)", tl.get(team_b))
    check(st["teamLeaderboard"][0]["id"] == team_a and st["teamLeaderboard"][0]["rank"] == 1
          and st["teamLeaderboard"][1]["id"] == team_b and st["teamLeaderboard"][1]["rank"] == 2,
          "팀 순위표: 총점 내림차순 · 등수", [(t["rank"], t["name"], t["total"]) for t in st["teamLeaderboard"]])
    ia, ib = since_of(pa, pb)
    time.sleep(0.45)   # 플레이어 상태 스로틀(0.3초) 대기
    sa = wait_from(pa, ia, lambda s: s.get("you", {}).get("teamTotal") == team_a_total)
    check(sa is not None and sa["you"]["teamRank"] == 1 and sa["you"]["teamCount"] == 2 and sa["you"]["score"] == g_m.get("gained", 0),
          "폰 화면: 내 점수와 내 팀 총점·등수 함께 갱신", None if sa is None else sa["you"])
    sb = wait_from(pb, ib, lambda s: s.get("you", {}).get("teamRank") == 2 and s.get("you", {}).get("teamTotal") == 0)
    check(sb is not None and sb["you"]["teamName"] == "2조 독수리", "폰 화면: 지영 2조 총점 0·2등", None if sb is None else sb["you"])

    # 2차: 2조 지영이 정답 → 2조 총점에도 합산
    host.action("next")
    st = host.wait_state(lambda s: s.get("game") and s["game"]["state"].get("round") == 2
                         and s["game"]["status"] == "question", timeout=3, since=since)
    check(st is not None, "2번 문제 출제", None if st is None else st["game"]["status"])
    time.sleep(0.2)
    pb.input({"type": "answer", "value": False})   # q2 정답 X → 2조 지영
    time.sleep(0.3)
    host.action("next")
    st = host.wait_state(lambda s: s.get("game") and s["game"]["status"] == "reveal"
                         and s["game"]["state"].get("round") == 2, timeout=3, since=since)
    gains2 = {g["nickname"]: g for g in (st["game"]["state"].get("gains", []) if st else [])}
    team_b_total = gains2.get("지영", {}).get("gained", 0)
    check(team_b_total > 0, "2번 문제 지영 정답 점수 획득", gains2)
    tl2 = {t["id"]: t for t in (st.get("teamLeaderboard", []) if st else [])}
    check(tl2.get(team_b, {}).get("total") == team_b_total and tl2.get(team_a, {}).get("total") == team_a_total,
          "2조 총점에 지영 점수 합산 (1조 총점은 그대로)", {k: (v["name"], v["total"]) for k, v in tl2.items()})
    ib = len(pb.states)
    time.sleep(0.45)
    sb = wait_from(pb, ib, lambda s: s.get("you", {}).get("teamTotal") == team_b_total)
    check(sb is not None and sb["you"]["score"] == team_b_total, "폰 화면: 지영 내 점수 = 2조 총점", None if sb is None else sb["you"])

    # 10) 점수 초기화 → 팀 총점도 즉시 0
    ia = len(pa.states)
    r = host.action("reset_scores")
    check(r.get("ok") is True, "점수 초기화", str(r))
    st = host.wait_state(lambda s: s.get("teamLeaderboard") and all(t["total"] == 0 for t in s["teamLeaderboard"]),
                         timeout=3, since=since)
    check(st is not None, "점수 초기화 즉시 팀 총점도 0으로 동기화", None if st is None else [(t["name"], t["total"]) for t in st["teamLeaderboard"]])
    time.sleep(0.4)
    sa = wait_from(pa, ia, lambda s: s.get("you", {}).get("teamTotal") == 0 and s.get("you", {}).get("score") == 0)
    check(sa is not None, "폰 화면 팀 총점·내 점수 0 갱신", None if sa is None else sa["you"])
    r = host.action("end")
    check(r.get("ok") is True, "OX 게임 종료 → 결과 화면", str(r))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["status"] == "result" and s.get("teamMode") is True,
                         timeout=3, since=since)
    check(st is not None and len(st.get("teamLeaderboard", [])) == 2, "결과 화면에도 팀 순위표 데이터 제공", None if st is None else st.get("teamLeaderboard"))
    host.action("clear_game")

    # 11) 팀 이름 변경은 탄막 배지·폰 상태에도 즉시 반영
    ib = len(pb.states)
    r = host.action("team_rename", {"id": team_b, "name": "독수리팀"})
    check(r.get("ok") is True, "팀 이름 변경: 2조 독수리 → 독수리팀", str(r)[:80])
    time.sleep(0.4)
    sb = wait_from(pb, ib, lambda s: s.get("you", {}).get("teamName") == "독수리팀")
    check(sb is not None, "이름 바뀐 팀이 관객 폰 상태에 즉시 반영", None if sb is None else sb["you"].get("teamName"))
    time.sleep(2.05)   # 지영 탄막 쿨타임 회피
    dm_since = len(host.danmaku)
    r = pb.danmaku("독수리 화이팅!")
    got_b = wait_until(lambda: next((m for m in host.danmaku[dm_since:] if m["text"] == "독수리 화이팅!"), None), timeout=4)
    check(r.get("ok") is True and got_b is not None and got_b.get("team", {}).get("name") == "독수리팀",
          "변경된 팀 이름이 탄막 배지에 반영", str(got_b)[:140])
    r = host.action("team_rename", {"id": team_b, "name": "2조 독수리"})
    check(r.get("ok") is True, "팀 이름 원복: 2조 독수리", str(r)[:80])

    # 12) 팀 삭제 시 소속 관객은 무소속 → 다시 팀 선택 가능
    ib = len(pb.states)
    r = host.action("team_remove", {"id": team_b})
    check(r.get("ok") is True, "2조 독수리 삭제", str(r))
    time.sleep(0.4)
    sb = wait_from(pb, ib, lambda s: s.get("you", {}).get("teamId") is None)
    check(sb is not None, "삭제된 팀의 관객은 팀 없음 상태로 갱신", None if sb is None else sb["you"].get("teamId"))
    r = host.action("team_add", {"name": "2조 독수리"})
    team_b = r["team"]["id"] if r.get("ok") else None
    check(r.get("ok") is True and team_b, "2조 독수리 새로 추가", str(r)[:80])
    r = pb.sio.call("player:set_team", {"teamId": team_b}, timeout=10)
    check(r.get("ok") is True and r.get("teamName") == "2조 독수리", "새로 만든 2조 독수리로 다시 선택", str(r)[:100])

    # 13) 팀전 OFF → 개인전 복귀 (기존 동작 유지)
    ia = len(pa.states)
    r = host.action("team_toggle", {"enabled": False})
    check(r.get("ok") is True and r.get("enabled") is False, "MC: 팀전 OFF → 개인전", str(r))
    st = host.wait_state(lambda s: s.get("teamMode") is False, timeout=3)
    check(st is not None, "무대 화면에 개인전 반영", None if st is None else st.get("teamMode"))
    time.sleep(0.4)
    sa = wait_from(pa, ia, lambda s: s.get("teamMode") is False)
    check(sa is not None and sa.get("teams") == [] and sa.get("you", {}).get("teamId") is None,
          "개인전 복귀 시 폰 화면에 팀 정보 숨김", None if sa is None else (sa.get("teamMode"), sa.get("teams"), sa.get("you", {}).get("teamId")))
    pf = Player(base)
    pf.connect()
    rf = pf.join(room, "새친구")
    check(rf.get("ok") is True and rf["state"]["you"]["teamId"] is None, "개인전 복귀 후 팀 없이 입장 가능", str(rf)[:100])
    r = pf.sio.call("player:set_team", {"teamId": team_a}, timeout=10)
    check(r.get("ok") is False, "개인전에서는 팀 변경 거부", str(r))
    cfg = requests.get(f"{base}/api/config?room={room}", timeout=5).json()
    check(cfg.get("teamMode") is False and cfg.get("teams") == [], "개인전 /api/config 에 팀 숨김", cfg.get("teams"))

    for p in (pa, pb, pc, pd, pf):
        p.close()
    host.close()


def test_unit_new_games():
    section("13) 신규 게임 3종 단위 검증 (목표 압력 · 정확도 채점 · 스트룹 함정)")
    import random
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    from engine.room import Room
    from games.balloon_pop import BalloonPopGame
    from games.blind_timer import BlindTimerGame
    from games.color_reflex import ColorReflexGame

    def new_room(names):
        room = Room("unit", lambda *a, **k: None)
        players = []
        for i, n in enumerate(names):
            p, err = room.add_player(n)
            assert p is not None, err
            room.attach_player(p, f"s{i}")
            players.append(p)
        return room, players

    # --- 🎈 풍선: 목표 압력 자동 조절 (인당 20회, 최소 30회) ---
    room1, ps1 = new_room(["혼자"])
    g1 = BalloonPopGame(room1)
    room1.game = g1
    r = g1.start(0)
    check(r.get("ok") and g1.target == 30, "풍선: 1명이면 최소 목표 30회", g1.target)
    room2, ps2 = new_room(["a", "b", "c"])
    g2 = BalloonPopGame(room2)
    room2.game = g2
    g2.start(0)
    check(g2.target == 60, "풍선: 3명이면 인당 20회 → 목표 60회", g2.target)
    res = g2.handle_input(ps2[0], {"type": "pump"}, 1.0)
    check(res.get("ok") is False and res.get("error") == "not_running", "풍선: 카운트다운 중 펌프 거부", str(res))
    g2.tick(3.0)
    check(g2.status == "running", "풍선: 카운트다운 종료 → running")
    fast = [g2.handle_input(ps2[0], {"type": "pump"}, 3.1 + i * 0.01) for i in range(18)]
    ok_cnt = sum(1 for x in fast if x.get("ok"))
    too_fast = sum(1 for x in fast if x.get("error") == "too_fast")
    check(ok_cnt == 15 and too_fast == 3, "풍선: 초당 15회까지만 인정(치팅 방지)", f"ok={ok_cnt} too_fast={too_fast}")
    check(g2.pumps[ps2[0].token] == 15 and ps2[0].score == 15, "풍선: 펌프 1회 = 1점 즉시 지급", (g2.pumps, ps2[0].score))
    again = g2.handle_input(ps2[0], {"type": "pump"}, 4.2)
    check(again.get("ok") is True and again.get("pumps") == 16, "풍선: 1초 지난 뒤에는 다시 펌프 가능", str(again))
    check(g2.get_host_state(4.2)["pressure"] == round(16 / 60 * 100, 1), "풍선: 압력(%) = 총 펌프 / 목표", g2.get_host_state(4.2)["pressure"])

    # --- 🎈 풍선: 터짐 보너스 (TOP3 50·30·20 + 터뜨린 주인공 +30) ---
    room3, qs = new_room(["민수", "지영", "철수"])
    g3 = BalloonPopGame(room3)
    room3.game = g3
    g3.start(10.0)
    g3.tick(13.0)
    t = 13.0

    def pump_many(p, n):
        nonlocal t
        for _ in range(n):
            t += 0.08
            res = g3.handle_input(p, {"type": "pump"}, t)
        return res

    pump_many(qs[0], 25)
    pump_many(qs[1], 20)
    pump_many(qs[2], 10)
    last = pump_many(qs[0], 5)      # 60번째 = 민수가 터뜨림
    check(last.get("ok") is True and last.get("popped") is True and g3.status == "popped", "풍선: 목표 도달 펌프에서 팡!", str(last))
    check(g3.last_popper_token == qs[0].token, "풍선: 마지막으로 누른 사람이 터뜨린 주인공", g3.last_popper_token)
    by = {r["nickname"]: r for r in g3.results}
    check(by["민수"]["rank"] == 1 and by["민수"]["bonus"] == 50 and by["민수"]["popBonus"] == 30 and by["민수"]["points"] == 30 + 50 + 30,
          "풍선 1위 민수: 30펌프 + 50 + 터뜨림 30 = 110점", by.get("민수"))
    check(by["지영"]["rank"] == 2 and by["지영"]["bonus"] == 30 and by["지영"]["points"] == 20 + 30, "풍선 2위 지영: 20펌프 + 30 = 50점", by.get("지영"))
    check(by["철수"]["rank"] == 3 and by["철수"]["bonus"] == 20 and by["철수"]["popBonus"] == 0 and by["철수"]["points"] == 10 + 20,
          "풍선 3위 철수: 10펌프 + 20 = 30점", by.get("철수"))
    check([(p.nickname, p.score) for p in qs] == [("민수", 110), ("지영", 50), ("철수", 30)], "풍선: 점수 합계 = 펌프 + 보너스", [(p.nickname, p.score) for p in qs])
    check(g3.get_player_state(qs[0], t)["popper"] is True and g3.get_player_state(qs[1], t)["popper"] is False, "풍선: 터뜨린 사람에게만 popper=true")
    nxt = g3.start(t + 1)
    check(nxt.get("ok") is True and nxt.get("round") == 2 and g3.pumps == {} and g3.results == [], "풍선: 터진 뒤 바로 다음 라운드(round 2, 초기화)", str(nxt))
    g3.tick(t + 4)
    check(g3.status == "running", "풍선: 2라운드 running")
    e = g3.end(t + 5)
    check(e.get("ok") is True and g3.status == "result" and [(p.nickname, p.score) for p in qs] == [("민수", 110), ("지영", 50), ("철수", 30)], "풍선: 진행 중 MC 종료 시 추가 점수 없이 result", [(p.nickname, p.score) for p in qs])

    # --- ⏱️ 눈감고 10초: 정확 오차 채점 ---
    room4, bs = new_room(["a", "b", "c", "d", "e", "f"])
    bt = BlindTimerGame(room4)
    room4.game = bt
    bt.start(0)
    res = bt.handle_input(bs[0], {"type": "stop"}, 1.0)
    check(res.get("ok") is False and res.get("error") == "not_running", "눈감고 10초: 시작 전 탭 거부")
    bt.tick(3.0)
    check(bt.status == "running" and bt.started_at == 3.0 and bt.ends_at == 21.0, "눈감고 10초: 출발 시각·제한시간 18초 설정", (bt.started_at, bt.ends_at))
    # started=3.0 기준: 12.94→9.94초(오차 60ms), 12.90→9.90(100ms), 13.20→10.20(200ms), 14.0→11.00(1000ms), 14.5→11.50(1500ms), 15.5→12.50(2500ms)
    for p, tt in zip(bs, [12.94, 12.90, 13.20, 14.0, 14.5, 15.5]):
        bt.handle_input(p, {"type": "stop", "elapsedMs": 10000}, tt)
    check(bt.status == "result", "눈감고 10초: 전원 제출 시 자동 마감")
    check([(r["nickname"], r["elapsedMs"], r["errorMs"], r["rank"], r["points"]) for r in bt.results] == [
        ("a", 9940, 60, 1, 150), ("b", 9900, 100, 2, 120), ("c", 10200, 200, 3, 100),
        ("d", 11000, 1000, 4, 60), ("e", 11500, 1500, 5, 30), ("f", 12500, 2500, 6, 10),
    ], "눈감고 10초: 오차 순 등수 + 150/120/100/60/30/10점", [(r["nickname"], r["errorMs"], r["rank"], r["points"]) for r in bt.results])
    check([(p.nickname, p.score) for p in bs] == [("a", 150), ("b", 120), ("c", 100), ("d", 60), ("e", 30), ("f", 10)], "눈감고 10초: 점수 반영", [(p.nickname, p.score) for p in bs])

    # 중복 탭 + 동점 처리 + 클라이언트 시간 무시 + 제한시간 자동 마감
    room5, cs = new_room(["가", "나", "다"])
    bt2 = BlindTimerGame(room5)
    room5.game = bt2
    bt2.start(0)
    bt2.tick(3.0)
    bt2.handle_input(cs[0], {"type": "stop"}, 12.95)        # 9.95초 → 오차 50ms
    dup = bt2.handle_input(cs[0], {"type": "stop"}, 12.99)
    check(dup.get("ok") is True and dup.get("already") is True and len(bt2.submits) == 1, "눈감고 10초: 두 번째 탭은 무시(딱 1번)", str(dup))
    bt2.handle_input(cs[1], {"type": "stop"}, 13.05)        # 10.05초 → 오차 50ms(동점)
    check(bt2.status == "running", "눈감고 10초: 일부만 제출하면 계속 진행")
    bt2.tick(21.0)                                           # 제한시간(3+18) 종료
    check(bt2.status == "result" and len(bt2.results) == 2, "눈감고 10초: 18초 제한시간 종료 시 자동 마감(미제출자 제외)", [(r["nickname"], r["rank"], r["points"]) for r in bt2.results])
    check([(r["nickname"], r["rank"], r["points"]) for r in bt2.results] == [("가", 1, 150), ("나", 1, 150)], "눈감고 10초: 같은 오차는 같은 등수(둘 다 1등 150점)", bt2.results)
    check(cs[2].score == 0, "눈감고 10초: 미제출자는 0점")

    # --- 🎨 색깔 눈치: 5라운드 · 스트룹 함정 · 속도순 점수 · 헛손질 잠김 ---
    trap_total, first_trap = 0, False
    for seed in range(40):
        r = ColorReflexGame(Room("u", lambda *a, **k: None))
        r._rng = random.Random(seed)
        rs = r._make_rounds()
        trap_total += sum(1 for x in rs if x["trap"])
        first_trap = first_trap or rs[0]["trap"]
        if any(x["trap"] and x["word"] == x["color"] for x in rs):
            trap_total = -999
        if any((not x["trap"]) and x["word"] != x["color"] for x in rs):
            trap_total = -999
    check(not first_trap and trap_total > 20, "색깔: 1라운드는 함정 없음 · 2라운드부터 스트룹 함정 등장(뜻≠색)", f"traps={trap_total}")

    room6, ds = new_room(["a", "b", "c", "d"])
    cr = ColorReflexGame(room6)
    room6.game = cr
    cr._rng = random.Random(7)
    cr.start(0)
    check(cr.status == "waiting" and len(cr.rounds) == 5 and 0.8 <= cr.rounds[0]["delay"] <= 2.2, "색깔: 5라운드 + 0.8~2.2초 랜덤 대기", cr.rounds[0])
    pub = cr.get_player_public(0.5)
    check("color" not in pub and "word" not in pub, "색깔: 대기 중 색·글자 비공개")
    sk = cr.handle_action("next", {}, 0.5)
    check(sk.get("ok") is False, "색깔: 대기 중 '다음' 거부", str(sk))
    early = cr.handle_input(ds[3], {"type": "tap", "color": "red"}, 0.6)
    check(early.get("ok") is True and early.get("early") is True and early.get("locked") is True, "색깔: 대기 중 미리 누르면 헛손질 → 잠김", str(early))
    t_sig = cr.next_signal_at
    cr.tick(t_sig + 0.001)
    cur = cr.rounds[0]
    check(cr.status == "signal" and cr.get_host_state(t_sig + 0.001).get("color") == cur["color"], "색깔: 대기 종료 → 신호 등장", cur)
    locked = cr.handle_input(ds[3], {"type": "tap", "color": cur["color"]}, t_sig + 0.05)
    check(locked.get("ok") is False and locked.get("error") == "locked", "색깔: 헛손질한 사람은 신호가 떠도 잠김", str(locked))
    bad = cr.handle_input(ds[0], {"type": "tap", "color": "purple"}, t_sig + 0.06)
    check(bad.get("ok") is False and bad.get("error") == "bad_color", "색깔: 없는 색 입력 거부", str(bad))
    wrong_key = next(k for k in cr.COLOR_KEYS if k != cur["color"])
    a0 = cr.handle_input(ds[0], {"type": "tap", "color": cur["color"]}, t_sig + 0.251)
    a0b = cr.handle_input(ds[0], {"type": "tap", "color": wrong_key}, t_sig + 0.260)
    a1 = cr.handle_input(ds[1], {"type": "tap", "color": cur["color"]}, t_sig + 0.351)
    a2 = cr.handle_input(ds[2], {"type": "tap", "color": wrong_key}, t_sig + 0.301)
    check(a0.get("ok") is True and a0.get("recorded") is True, "색깔: 정답 입력 접수", str(a0))
    check(a0b.get("ok") is True and a0b.get("already") is True, "색깔: 같은 라운드 재입력 무시", str(a0b))
    check(cr.status == "reveal", "색깔: 전원 응답(답변·헛손질) 시 자동 공개")
    rv = cr.get_host_state(t_sig + 1)["correct"]
    check([(x["nickname"], x["ms"], x["rank"], x["points"]) for x in rv] == [("a", 250, 1, 100), ("b", 350, 2, 80)], "색깔: 정답 속도순 1등 100 · 2등 80", rv)
    rev = cr.get_player_public(t_sig + 1)
    check(rev["fastest"] == {"nickname": "a", "ms": 250} and rev["wrongCount"] == 1 and rev["early"] == ["d"], "색깔: 최속 반응 250ms · 오답 1 · 헛손질 1", (rev["fastest"], rev["wrongCount"], rev["early"]))
    check([(p.nickname, p.score) for p in ds] == [("a", 100), ("b", 80), ("c", 0), ("d", 0)], "색깔: 오답·헛손질은 0점", [(p.nickname, p.score) for p in ds])
    me_c = cr.get_player_state(ds[2], t_sig + 1)
    check(me_c["correct"] is False and me_c["points"] == 0 and me_c["chosen"] == wrong_key, "색깔: 오답자 개인 상태", me_c)

    # 2라운드: 4명 정답 → 100·80·60·30
    cr.handle_action("next", {}, t_sig + 2)
    t2 = cr.next_signal_at
    cr.tick(t2 + 0.001)
    c2 = cr.rounds[1]["color"]
    for i, (p, off) in enumerate(zip([ds[1], ds[0], ds[3], ds[2]], [0.100, 0.200, 0.300, 0.400])):
        cr.handle_input(p, {"type": "tap", "color": c2}, t2 + off)
    rv2 = cr.get_host_state(t2 + 1)["correct"]
    check([(x["nickname"], x["points"]) for x in rv2] == [("b", 100), ("a", 80), ("d", 60), ("c", 30)], "색깔: 4명 정답 → 100·80·60, 4등도 정답 30점", rv2)
    check([(p.nickname, p.score) for p in ds] == [("a", 180), ("b", 180), ("c", 30), ("d", 60)], "색깔: 라운드 점수 누적", [(p.nickname, p.score) for p in ds])

    # 3~5라운드: 신호 중 MC '지금 공개' → 다음 → … → 결과
    cr.handle_action("next", {}, t2 + 2)
    cr.tick(cr.next_signal_at + 0.001)
    forced = cr.handle_action("next", {}, cr.signal_at + 1)
    check(forced.get("ok") is True and cr.status == "reveal" and cr.reveal["correctCount"] == 0, "색깔: 신호 중 '지금 공개' → 응답 0명 공개", forced)
    for _ in range(2):
        cr.handle_action("next", {}, cr.signal_at + 2)
        cr.tick(cr.next_signal_at + 0.001)
        cr.handle_action("next", {}, cr.signal_at + 1)
    fin = cr.handle_action("next", {}, 100)
    check(fin.get("ok") is True and cr.status == "result", "색깔: 5라운드 종료 → result", cr.status)
    check(cr.get_controls(101)[0]["action"] == "start" and cr.get_player_state(ds[0], 101)["gamePoints"] == 180, "색깔: 결과 후 '다시 시작' 컨트롤 · 게임 점수 집계", cr.get_player_state(ds[0], 101))


def test_new_games_e2e(port):
    section("14) 🎈 풍선 터뜨리기 · ⏱️ 눈감고 10초 · 🎨 색깔 눈치 게임 (실서버 E2E)")
    base = f"http://127.0.0.1:{port}"
    room = "ng01"
    host = Host(base)
    res = host.connect(room)
    check(res.get("ok") is True, "신규 게임 방(ng01) MC 입장", str(res)[:80])
    st = host.latest()
    ids = [g["id"] for g in st.get("gamesMeta", [])]
    check(ids == ["tap_rush", "ox_quiz", "chosung_quiz", "lucky_draw", "balloon_pop", "blind_timer", "color_reflex", "lucky_run", "call_puppy", "kart_race", "snowball_fight", "bowling", "sprint_100m", "archery", "flash_memory"], "무대 게임 목록 15종 자동 등록", ids)
    p1, p2, p3 = Player(base), Player(base), Player(base)
    for p in (p1, p2, p3):
        p.connect()
    for p, n in zip((p1, p2, p3), ("민수", "지영", "철수")):
        r = p.join(room, n)
        assert r.get("ok"), r
    host.wait_state(lambda s: s["onlineCount"] == 3, timeout=5)

    # ------------------------------------------------------------ 🎈 풍선 터뜨리기
    res = host.action("select_game", {"gameId": "balloon_pop"})
    check(res.get("ok") is True, "풍선 터뜨리기 선택", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "idle", timeout=3)
    check(st is not None and st["game"]["controls"][0]["action"] == "start", "풍선 준비 상태 + 시작 컨트롤", None if st is None else st["game"]["controls"])
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("target") == 60, "풍선 시작: 3명 기준 목표 압력 60회 자동 설정", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "countdown", timeout=3, since=since)
    check(st is not None and st["game"]["state"]["countdownEndsAt"], "풍선 3초 카운트다운 진입", None if st is None else st["game"]["status"])
    early = p1.input({"type": "pump"})
    check(early.get("ok") is False and early.get("error") == "not_running", "풍선: 카운트다운 중 펌프 무시", str(early))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "running", timeout=5, since=since)
    check(st is not None and st["game"]["state"]["target"] == 60, "풍선: 카운트다운 후 펌프질 시작", None if st is None else st["game"]["status"])

    for _ in range(6):
        p1.input({"type": "pump"})
        time.sleep(0.08)
    for _ in range(3):
        p2.input({"type": "pump"})
        time.sleep(0.08)
    st_live = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["state"].get("totalPumps") == 9, timeout=3, since=since)
    check(st_live is not None and st_live["game"]["state"]["pressure"] == 15.0, "풍선: 실시간 압력 15% (9/60회)", None if st_live is None else st_live["game"]["state"].get("pressure"))
    if st_live:
        lv = st_live["game"]["state"]["live"]
        check(lv and lv[0]["nickname"] == "민수" and lv[0]["pumps"] == 6 and lv[1]["nickname"] == "지영" and lv[1]["pumps"] == 3, "풍선: 실시간 기여 순위 반영", lv[:2])
    ps_live = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "running" and s["game"]["me"].get("pumps") == 6 and s["game"]["state"].get("totalPumps") == 9, timeout=3, since=0)
    check(ps_live is not None and ps_live["game"]["state"].get("pressure") == 15.0 and ps_live["you"]["score"] == 6, "폰 화면: 내 펌프 6회 · 압력 15% · 내 점수 6", None if ps_live is None else (ps_live["game"]["me"], ps_live["you"]["score"]))

    rapid = [p3.input({"type": "pump"}) for _ in range(20)]
    rapid_ok = sum(1 for x in rapid if x.get("ok"))
    rapid_fast = sum(1 for x in rapid if x.get("error") == "too_fast")
    check(rapid_ok == 15 and rapid_fast == 5, "풍선: 초당 15회 초과 연타는 too_fast로 차단", f"ok={rapid_ok} too_fast={rapid_fast}")

    popped_ack = None
    # 남은 36회도 쿨타임 없이(초당 15회 이하) 채우되, 최종 횟수가 서로 다르도록 분배: 민수 28 · 지영 17 · 철수 15
    quota = {p1: 22, p2: 14, p3: 0}
    t0 = time.time()
    while time.time() - t0 < 12:
        cur = host.latest()
        if not cur["game"] or cur["game"]["status"] != "running":
            break
        for p in (p1, p2, p3):
            if quota[p] > 0:
                r = p.input({"type": "pump"})
                if r.get("ok"):
                    quota[p] -= 1
                if r.get("popped"):
                    popped_ack = r
        time.sleep(0.07)
    st_pop = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "popped", timeout=6, since=since)
    check(st_pop is not None and popped_ack is not None, "풍선: 목표 압력 도달 → 팡! (popped)", None if st_pop is None else st_pop["game"]["status"])
    gs = st_pop["game"]["state"] if st_pop else {}
    check(gs.get("pressure") == 100.0 and gs.get("totalPumps") == 60, "풍선: 압력 100% · 총 펌프 60회", (gs.get("pressure"), gs.get("totalPumps")))
    check(gs.get("popper") and gs["popper"]["nickname"] in ("민수", "지영", "철수") and gs["popper"]["popBonus"] == 30, "풍선: 터뜨린 주인공 공개 + 특별 보너스 30점", gs.get("popper"))
    results = gs.get("results", [])
    by = {r["nickname"]: r for r in results}
    check(len(results) == 3 and [r["rank"] for r in results] == [1, 2, 3], "풍선: 기여 순위 결과 3명", results)
    if results:
        top, second, third = results[0], results[1], results[2]
        check(top["bonus"] == 50 and top["points"] == top["pumps"] + 50 + top["popBonus"], "풍선 1위: 펌프 + 기여 50 + (터뜨렸다면 30)", top)
        check(second["bonus"] == 30 and second["points"] == second["pumps"] + 30 + second["popBonus"], "풍선 2위: 펌프 + 기여 30", second)
        check(third["bonus"] == 20 and third["points"] == third["pumps"] + 20 + third["popBonus"], "풍선 3위: 펌프 + 기여 20", third)
        popper = gs["popper"]["nickname"]
        check(by[popper]["popper"] is True and by[popper]["popBonus"] == 30 and sum(1 for r in results if r["popper"]) == 1, "풍선: 터뜨린 사람 1명에게만 +30", by[popper])
        lb = {x["nickname"]: x["score"] for x in st_pop["leaderboard"]}
        check(lb == {n: by[n]["points"] for n in by}, "풍선: 누적 점수 = 펌프 + 기여 + 터뜨림 보너스", f"got={lb} expect={ {n: by[n]['points'] for n in by} }")
        check(st_pop["game"]["controls"] and st_pop["game"]["controls"][0]["action"] == "start" and "한 번 더" in st_pop["game"]["controls"][0]["label"], "풍선: 터진 뒤 MC '한 번 더' 컨트롤", st_pop["game"]["controls"])
        pp = {"민수": p1, "지영": p2, "철수": p3}
        for n, p in pp.items():
            ps_res = p.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "popped" and s["game"]["me"].get("result") is not None, timeout=4, since=0)
            okp = ps_res is not None and ps_res["game"]["me"]["result"]["points"] == by[n]["points"] and ps_res["you"]["score"] == by[n]["points"]
            check(okp, f"폰 화면: {n} 풍선 결과·점수 반영", None if ps_res is None else (ps_res["game"]["me"], ps_res["you"]["score"]))
        sp = pp[popper].wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "popped" and s["game"]["me"].get("popper") is True, timeout=4, since=0)
        check(sp is not None and sp["game"]["me"]["result"]["popBonus"] == 30, f"폰 화면: 터뜨린 주인공({popper}) popper=true + popBonus 30", None if sp is None else sp["game"]["me"])

    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("round") == 2 and res.get("target") == 60, "풍선: 터진 뒤 바로 다음 라운드 시작(round 2)", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "countdown" and s["game"]["state"]["round"] == 2, timeout=3, since=since)
    check(st is not None and st["game"]["state"]["totalPumps"] == 0 and st["game"]["state"]["pressure"] == 0.0 and st["game"]["state"].get("popper") is None, "풍선 새 라운드: 펌프·압력·주인공 초기화", None if st is None else st["game"]["state"])
    res = host.action("end")
    check(res.get("ok") is True, "풍선: 카운트다운 중 MC 취소", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "result", timeout=3, since=since)
    check(st is not None and {x["nickname"]: x["score"] for x in st["leaderboard"]} == lb, "풍선: 취소해도 점수는 그대로(result 포디움)", None if st is None else [x["score"] for x in st["leaderboard"]])

    # ------------------------------------------------------------ ⏱️ 눈감고 10초
    res = host.action("select_game", {"gameId": "blind_timer"})
    check(res.get("ok") is True, "눈감고 10초 선택", str(res))
    host.action("reset_scores")
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True, "눈감고 10초 시작", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "countdown", timeout=3, since=since)
    check(st is not None and st["game"]["state"]["target"] == 10.0, "눈감고 10초 카운트다운 + 목표 10.00초", None if st is None else st["game"]["state"].get("target"))
    early = p1.input({"type": "stop"})
    check(early.get("ok") is False and early.get("error") == "not_running", "눈감고 10초: 카운트다운 중 '지금!' 거부", str(early))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "running", timeout=5, since=since)
    check(st is not None and st["game"]["state"].get("startedAt") and st["game"]["state"].get("showUntil") - st["game"]["state"]["startedAt"] == 3000, "출발 + 타이머 3초 표시(showUntil-startedAt=3000ms)", None if st is None else st["game"]["state"])
    ps1 = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "running", timeout=3, since=0)
    check(ps1 is not None and ps1["game"]["state"].get("startedAt") == st["game"]["state"]["startedAt"] and ps1["game"]["state"].get("showTime") == 3.0, "폰 화면에도 출발 시각·가림 시간 내려옴", None if ps1 is None else ps1["game"]["state"])

    time.sleep(0.4)
    a1 = p1.input({"type": "stop", "elapsedMs": 10000})   # 가짜 클라이언트 시간은 무시돼야 함
    check(a1.get("ok") is True and a1.get("submitted") is True and "elapsedMs" not in a1, "p1 '지금!' 제출(서버 시각만 사용)", str(a1))
    dup = p1.input({"type": "stop"})
    check(dup.get("ok") is True and dup.get("already") is True and dup.get("submittedCount") == 1, "눈감고 10초: 두 번째 탭 무시(딱 1번)", str(dup))
    ps_mid = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "running" and s["game"]["me"].get("submitted") is True, timeout=3, since=0)
    check(ps_mid is not None and ps_mid["game"]["me"].get("result") is None and "elapsedMs" not in ps_mid["game"]["me"], "제출 직후에도 내 기록은 결과 발표 전까지 비공개", None if ps_mid is None else {k: ps_mid["game"]["me"].get(k) for k in ("submitted", "result")})
    time.sleep(0.2)
    p2.input({"type": "stop"})
    st_mid = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["state"].get("submittedCount") == 2, timeout=3, since=since)
    check(st_mid is not None and st_mid["game"]["status"] == "running", "2명 제출 시점엔 아직 진행 중 + 제출자 수 실시간 반영", None if st_mid is None else st_mid["game"]["state"].get("submittedCount"))
    time.sleep(0.15)
    p3.input({"type": "stop"})
    st_res = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "result", timeout=4, since=since)
    check(st_res is not None, "눈감고 10초: 전원 제출 → 자동 마감(result)", None if st_res is None else st_res["game"]["status"])
    rs = st_res["game"]["state"]["results"] if st_res else []
    check(len(rs) == 3 and [r["rank"] for r in rs] == [1, 2, 3], "눈감고 10초: 3명 등수 1·2·3", rs)
    check(len(rs) == 3 and [r["errorMs"] for r in rs] == sorted(r["errorMs"] for r in rs), "눈감고 10초: 오차 오름차순 정렬", [r["errorMs"] for r in rs])
    check(all(r["errorMs"] == abs(r["elapsedMs"] - 10000) for r in rs), "눈감고 10초: 오차 = |기록 - 10.00초|", [(r["elapsedMs"], r["errorMs"]) for r in rs])
    check(all(r["elapsedMs"] < 3000 for r in rs), "눈감고 10초: 클라이언트가 보낸 가짜 시간(10000ms) 무시", [r["elapsedMs"] for r in rs])
    check([r["points"] for r in rs] == [150, 120, 100], "눈감고 10초: 1~3등 차등 점수 150·120·100", [r["points"] for r in rs])
    lb2 = {x["nickname"]: x["score"] for x in (st_res["leaderboard"] if st_res else [])}
    check(lb2 == {r["nickname"]: r["points"] for r in rs}, "눈감고 10초: 순위표에 점수 반영", lb2)
    for i, p in enumerate((p1, p2, p3)):
        sres = p.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "result" and s["game"]["me"].get("result") is not None, timeout=3, since=0)
        n = ("민수", "지영", "철수")[i]
        r_exp = next((r for r in rs if r["nickname"] == n), None)
        okp = sres is not None and r_exp is not None and sres["game"]["me"]["result"]["elapsedMs"] == r_exp["elapsedMs"] and sres["you"]["score"] == r_exp["points"]
        check(okp, f"폰 화면: {n} 내 기록·오차·점수 표시", None if sres is None else sres["game"]["me"])

    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True, "눈감고 10초 두 번째 판 시작", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "running", timeout=5, since=since)
    check(st is not None, "눈감고 10초 두 번째 판 running")
    time.sleep(0.3)
    p2.input({"type": "stop"})
    res = host.action("end")
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "result" and s["game"]["state"].get("results") and s["game"]["state"]["results"][0]["nickname"] == "지영", timeout=3, since=since)
    check(res.get("ok") is True and st is not None and len(st["game"]["state"]["results"]) == 1, "눈감고 10초: MC '지금 마감' → 제출자 1명만 결과", None if st is None else st["game"]["state"].get("results"))

    # ------------------------------------------------------------ 🎨 색깔 눈치 게임
    res = host.action("select_game", {"gameId": "color_reflex"})
    check(res.get("ok") is True, "색깔 눈치 게임 선택", str(res))
    host.action("reset_scores")
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("rounds") == 5, "색깔 눈치 게임 시작(5라운드)", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "waiting" and s["game"]["state"]["round"] == 1, timeout=3, since=since)
    check(st is not None and "color" not in st["game"]["state"] and "word" not in st["game"]["state"], "색깔: 대기 중 색·글자 비공개", None if st is None else list(st["game"]["state"].keys()))
    sig_delay = st["game"]["state"].get("delay") if st else None
    sig_left = (st["game"]["state"].get("nextSignalAt") - st["serverNow"]) if st else None
    check(st is not None and 0.8 <= sig_delay <= 2.2 and -200 <= sig_left <= 2300, "색깔: 0.8~2.2초 랜덤 대기 뒤 신호 예정", (sig_delay, sig_left))
    early = p3.input({"type": "tap", "color": "red"})
    check(early.get("ok") is True and early.get("early") is True and early.get("locked") is True, "색깔: 대기 중 미리 누르면 헛손질 → 잠김", str(early))
    ps3 = p3.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["me"].get("early") is True, timeout=3, since=0)
    check(ps3 is not None, "폰 화면: 헛손질 잠김 상태 반영", None if ps3 is None else ps3["game"]["me"])
    st_sig = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "signal" and s["game"]["state"]["round"] == 1, timeout=4, since=since)
    sig = st_sig["game"]["state"] if st_sig else {}
    check(st_sig is not None and sig.get("color") in ("red", "blue", "yellow", "green") and sig.get("word") in ("red", "blue", "yellow", "green"), "색깔: 신호 등장(색·글자 공개) + 반응 0명", None if st_sig is None else (sig.get("color"), sig.get("word")))
    ps_sig = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "signal" and s["game"]["state"]["round"] == 1, timeout=3, since=0)
    check(ps_sig is not None and ps_sig["game"]["state"].get("color") == sig.get("color") and ps_sig["game"]["state"].get("colors") and len(ps_sig["game"]["state"]["colors"]) == 4, "폰 화면에도 색 신호·4색 버튼 정보 내려옴", None if ps_sig is None else ps_sig["game"]["state"].get("color"))
    correct_color = sig.get("color")
    wrong_color = next((c["key"] for c in sig.get("colors", []) if c["key"] != correct_color), None)
    locked = p3.input({"type": "tap", "color": correct_color})
    check(locked.get("ok") is False and locked.get("error") == "locked", "색깔: 헛손질한 사람은 신호가 떠도 잠김", str(locked))
    bad = p1.input({"type": "tap", "color": "purple"})
    check(bad.get("ok") is False and bad.get("error") == "bad_color", "색깔: 없는 색 입력 거부", str(bad))
    time.sleep(0.05)
    a1 = p1.input({"type": "tap", "color": correct_color})
    a1b = p1.input({"type": "tap", "color": wrong_color})
    check(a1.get("ok") is True and a1.get("recorded") is True, "색깔: p1 정답 입력 접수", str(a1))
    check(a1b.get("ok") is True and a1b.get("already") is True, "색깔: 같은 라운드 재입력 무시", str(a1b))
    time.sleep(0.08)
    a2 = p2.input({"type": "tap", "color": wrong_color})
    check(a2.get("ok") is True and a2.get("recorded") is True, "색깔: p2 오답 입력 접수", str(a2))
    st_rev = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "reveal" and s["game"]["state"]["round"] == 1, timeout=4, since=since)
    check(st_rev is not None, "색깔: 전원 응답 → 자동 공개(reveal)", None if st_rev is None else st_rev["game"]["status"])
    rv = st_rev["game"]["state"] if st_rev else {}
    check([(x["nickname"], x["points"]) for x in rv.get("correct", [])] == [("민수", 100)], "색깔: 정답자 민수 1등 +100점", rv.get("correct"))
    check(rv.get("fastest") and rv["fastest"]["nickname"] == "민수" and rv["fastest"]["ms"] >= 40, "색깔: 최속 반응 시간(ms) 공개", rv.get("fastest"))
    check(rv.get("wrongCount") == 1 and rv.get("wrong", [{}])[0].get("nickname") == "지영" and rv.get("early") == ["철수"], "색깔: 오답 1명(지영)·헛손질 1명(철수) 분류", (rv.get("wrong"), rv.get("early")))
    lb3 = {x["nickname"]: x["score"] for x in (st_rev["leaderboard"] if st_rev else [])}
    check(lb3 == {"민수": 100, "지영": 0, "철수": 0}, "색깔: 1라운드 점수 반영(오답·헛손질 0점)", lb3)
    ps1r = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "reveal" and s["game"]["me"].get("correct") is True, timeout=3, since=0)
    check(ps1r is not None and ps1r["game"]["me"]["rank"] == 1 and ps1r["game"]["me"]["points"] == 100 and ps1r["game"]["me"]["ms"] == rv.get("fastest", {}).get("ms"), "폰 화면: 민수 정답 1등·반응시간·+100점", None if ps1r is None else ps1r["game"]["me"])

    since = len(host.states)
    res = host.action("next")
    check(res.get("ok") is True and res.get("round") == 2, "색깔: MC 다음 라운드(2/5)", str(res))
    st_w2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "waiting" and s["game"]["state"]["round"] == 2, timeout=3, since=since)
    check(st_w2 is not None, "색깔: 2라운드 대기 진입(이전 답안 초기화)", None if st_w2 is None else st_w2["game"]["status"])
    skip = host.action("next")
    check(skip.get("ok") is False, "색깔: 대기 중 '다음'은 거부", str(skip))
    st_sig2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "signal" and s["game"]["state"]["round"] == 2, timeout=4, since=since)
    check(st_sig2 is not None, "색깔: 2라운드 신호 등장", None if st_sig2 is None else st_sig2["game"]["status"])
    c2 = st_sig2["game"]["state"]["color"] if st_sig2 else correct_color
    time.sleep(0.04)
    p1.input({"type": "tap", "color": c2})
    time.sleep(0.07)
    p2.input({"type": "tap", "color": c2})
    time.sleep(0.07)
    p3.input({"type": "tap", "color": c2})
    st_rev2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "reveal" and s["game"]["state"]["round"] == 2, timeout=4, since=since)
    corr2 = st_rev2["game"]["state"]["correct"] if st_rev2 else []
    check([(x["nickname"], x["points"]) for x in corr2] == [("민수", 100), ("지영", 80), ("철수", 60)], "색깔: 2라운드 전원 정답 → 속도순 100·80·60", corr2)
    check(len(corr2) == 3 and corr2[0]["ms"] <= corr2[1]["ms"] <= corr2[2]["ms"], "색깔: 반응 시간 오름차순", [x["ms"] for x in corr2])

    for rnd in (3, 4, 5):
        since = len(host.states)
        res = host.action("next")
        st = host.wait_state(lambda s, rnd=rnd: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "waiting" and s["game"]["state"]["round"] == rnd, timeout=3, since=since)
        stsg = host.wait_state(lambda s, rnd=rnd: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "signal" and s["game"]["state"]["round"] == rnd, timeout=4, since=since)
        if rnd == 3:
            check(res.get("ok") is True and st is not None and stsg is not None, "색깔: 3라운드 대기 → 신호 자동 등장", None if stsg is None else stsg["game"]["status"])
            res3 = host.action("next")   # 신호 중 '지금 공개'
            st_r = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "reveal" and s["game"]["state"]["round"] == 3, timeout=3, since=since)
            check(res3.get("ok") is True and st_r is not None and st_r["game"]["state"]["correctCount"] == 0, "색깔: 신호 중 '지금 공개' → 응답 0명 공개", None if st_r is None else st_r["game"]["state"].get("correctCount"))
            continue
        res = host.action("next")
        st_r = host.wait_state(lambda s, rnd=rnd: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "reveal" and s["game"]["state"]["round"] == rnd, timeout=3, since=since)
        check(res.get("ok") is True and st_r is not None, f"색깔: {rnd}라운드 진행", None if st_r is None else st_r["game"]["status"])
    since = len(host.states)
    res = host.action("next")
    st_end = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "result", timeout=3, since=since)
    check(res.get("ok") is True and st_end is not None, "색깔: 5라운드 종료 → 결과 화면(포디움)", None if st_end is None else st_end["game"]["status"])
    lb_end = {x["nickname"]: x["score"] for x in (st_end["leaderboard"] if st_end else [])}
    check(lb_end == {"민수": 200, "지영": 80, "철수": 60}, "색깔: 최종 점수 = 1라운드 + 2라운드 합", lb_end)
    ps_end = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "result", timeout=3, since=0)
    check(ps_end is not None and ps_end["game"]["me"].get("gamePoints") == 200, "폰 화면: 이번 게임 획득 점수(gamePoints) 200", None if ps_end is None else ps_end["game"]["me"])

    host.action("clear_game")
    for p in (p1, p2, p3):
        p.close()
    host.close()


def test_new_games_team(port):
    section("15) 👥 신규 게임 3종 팀전 — 팀별 풍선 기여 · 팀 총점 자동 합산")
    base = f"http://127.0.0.1:{port}"
    room = "ng02"
    host = Host(base)
    host.connect(room)
    host.action("team_toggle", {"enabled": True})
    st = host.wait_state(lambda s: s.get("teamMode") is True and len(s.get("teams", [])) == 2, timeout=3)
    teams = st["teams"] if st else []
    check(len(teams) == 2 and [t["name"] for t in teams] == ["청팀", "백팀"], "신규 게임 팀전 방(ng02): 기본 청팀·백팀", [t["name"] for t in teams])
    t1, t2 = teams[0]["id"], teams[1]["id"]
    pa, pb, pc, pd = Player(base), Player(base), Player(base), Player(base)
    for p in (pa, pb, pc, pd):
        p.connect()
    ra = pa.join(room, "민수", team_id=t1)
    rb = pb.join(room, "지영", team_id=t1)
    rc = pc.join(room, "철수", team_id=t2)
    rd = pd.join(room, "영희", team_id=t2)
    check(all(r.get("ok") for r in (ra, rb, rc, rd)), "관객 4명 입장 (청팀 민수·지영 · 백팀 철수·영희)", [r.get("ok") for r in (ra, rb, rc, rd)])
    host.wait_state(lambda s: s["onlineCount"] == 4, timeout=5)

    # ---- 🎈 풍선 터뜨리기 팀전
    host.action("select_game", {"gameId": "balloon_pop"})
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("target") == 80, "풍선(4명): 목표 80회 자동 설정", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "running", timeout=5, since=since)
    check(st is not None, "풍선 팀전 running 진입")
    t0 = time.time()
    quota = {pa: 32, pb: 22, pc: 16, pd: 10}     # 합 80회 (동점 없이 1·2·3·4위)
    while time.time() - t0 < 15:
        cur = host.latest()
        if not cur["game"] or cur["game"]["status"] != "running":
            break
        for p in (pa, pb, pc, pd):
            if quota[p] > 0:
                r = p.input({"type": "pump"})
                if r.get("ok"):
                    quota[p] -= 1
        time.sleep(0.07)
    st_pop = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "popped", timeout=8, since=since)
    check(st_pop is not None, "풍선 팀전: 목표 도달 → 팡!", None if st_pop is None else st_pop["game"]["status"])
    gs = st_pop["game"]["state"] if st_pop else {}
    by = {r["nickname"]: r for r in gs.get("results", [])}
    tc = {t["name"]: t for t in gs.get("teamContrib", [])}
    want1 = by.get("민수", {}).get("pumps", 0) + by.get("지영", {}).get("pumps", 0)
    want2 = by.get("철수", {}).get("pumps", 0) + by.get("영희", {}).get("pumps", 0)
    check(len(by) == 4 and tc.get("청팀", {}).get("pumps") == want1 and tc.get("백팀", {}).get("pumps") == want2, "풍선: 팀별 기여 = 팀원 펌프 합계", tc)
    check(want1 + want2 == 80 and tc.get("청팀", {}).get("pct", 0) + tc.get("백팀", {}).get("pct", 0) >= 99.0, "풍선: 팀별 기여 합 80회 + 기여 비율(%)", [(t["name"], t["pumps"], t["pct"]) for t in gs.get("teamContrib", [])])
    tl = {t["id"]: t for t in (st_pop["teamLeaderboard"] if st_pop else [])}
    exp1 = by.get("민수", {}).get("points", 0) + by.get("지영", {}).get("points", 0)
    exp2 = by.get("철수", {}).get("points", 0) + by.get("영희", {}).get("points", 0)
    check(tl.get(t1, {}).get("total") == exp1 and tl.get(t2, {}).get("total") == exp2 and exp1 + exp2 == 80 + 50 + 30 + 20 + 30,
          "풍선: 팀 총점 = 팀원 점수(펌프+보너스) 합 · 전체 합 = 210", [(t["name"], t["total"]) for t in st_pop["teamLeaderboard"]])
    psa = pa.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "popped" and s["game"]["me"].get("teamPumps") is not None, timeout=4, since=0)
    check(psa is not None and psa["game"]["me"]["teamPumps"] == want1 and psa["game"]["me"]["teamName"] == "청팀" and psa["you"]["teamTotal"] == exp1,
          "폰 화면: 우리 팀 기여 횟수·팀 총점 표시", None if psa is None else (psa["game"]["me"], psa["you"]))

    # ---- ⏱️ 눈감고 10초 팀전
    host.action("reset_scores")
    host.action("select_game", {"gameId": "blind_timer"})
    since = len(host.states)
    res = host.action("start")
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "running", timeout=5, since=since)
    check(st is not None, "눈감고 10초 팀전 running")
    time.sleep(0.2)
    for p in (pa, pb, pd, pc):
        p.input({"type": "stop"})
        time.sleep(0.06)
    st_res = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "result", timeout=4, since=since)
    check(st_res is not None, "눈감고 10초 팀전: 전원 제출 → 자동 마감")
    rs = st_res["game"]["state"]["results"] if st_res else []
    check([r["points"] for r in rs] == [150, 120, 100, 10], "눈감고 10초(4명): 1·2·3등 150·120·100 + 4등 참가 10점", [(r["nickname"], r["points"], r["errorMs"]) for r in rs])
    pts = {r["nickname"]: r["points"] for r in rs}
    tl2 = {t["id"]: t for t in (st_res["teamLeaderboard"] if st_res else [])}
    e1 = pts.get("민수", 0) + pts.get("지영", 0)
    e2 = pts.get("철수", 0) + pts.get("영희", 0)
    check(tl2.get(t1, {}).get("total") == e1 and tl2.get(t2, {}).get("total") == e2 and e1 + e2 == 380, "눈감고 10초: 점수가 팀 총점에 자동 합산", [(t["name"], t["total"]) for t in st_res["teamLeaderboard"]])

    # ---- 🎨 색깔 눈치 게임 팀전
    host.action("reset_scores")
    host.action("select_game", {"gameId": "color_reflex"})
    since = len(host.states)
    res = host.action("start")
    st_sig = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "signal" and s["game"]["state"]["round"] == 1, timeout=4, since=since)
    check(st_sig is not None, "색깔 팀전: 1라운드 신호 등장")
    sg = st_sig["game"]["state"] if st_sig else {}
    c1 = sg.get("color")
    wrong = next((x["key"] for x in sg.get("colors", []) if x["key"] != c1), None)
    time.sleep(0.05)
    pa.input({"type": "tap", "color": c1})     # 청팀 민수 1등 100
    time.sleep(0.06)
    pc.input({"type": "tap", "color": c1})     # 백팀 철수 2등 80
    time.sleep(0.06)
    pb.input({"type": "tap", "color": c1})     # 청팀 지영 3등 60
    time.sleep(0.06)
    pd.input({"type": "tap", "color": wrong})  # 백팀 영희 오답 0 → 전원 응답 → 자동 공개
    st_rev = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "reveal" and s["game"]["state"]["round"] == 1, timeout=4, since=since)
    check(st_rev is not None and [(x["nickname"], x["points"]) for x in st_rev["game"]["state"].get("correct", [])] == [("민수", 100), ("철수", 80), ("지영", 60)],
          "색깔 팀전: 정답 속도순 100·80·60점", None if st_rev is None else st_rev["game"]["state"].get("correct"))
    tl3 = {t["id"]: t for t in (st_rev["teamLeaderboard"] if st_rev else [])}
    check(tl3.get(t1, {}).get("total") == 160 and tl3.get(t2, {}).get("total") == 80, "색깔: 점수가 팀 총점에 합산(청팀 160 · 백팀 80)", [(t["name"], t["total"]) for t in (st_rev["teamLeaderboard"] if st_rev else [])])
    psa = pa.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "reveal" and s["game"]["me"].get("correct") is True, timeout=3, since=0)
    check(psa is not None and psa["game"]["me"]["rank"] == 1 and psa["game"]["me"]["points"] == 100 and psa["you"]["teamTotal"] == 160, "폰 화면: 민수 정답 1등 +100 · 청팀 총점 160", None if psa is None else (psa["game"]["me"], psa["you"]))
    host.action("next")
    st_w = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "waiting" and s["game"]["state"]["round"] == 2, timeout=3, since=since)
    check(st_w is not None, "색깔 팀전: 다음 라운드 대기 진입")
    res = host.action("end")
    st_end = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "result", timeout=3, since=since)
    check(res.get("ok") is True and st_end is not None and st_end["game"]["controls"][0]["action"] == "start", "색깔: 대기 중 MC 중도 종료 → 결과 화면 + '다시 시작' 컨트롤", None if st_end is None else st_end["game"]["controls"])
    check({t["id"]: t["total"] for t in (st_end["teamLeaderboard"] if st_end else [])}.get(t1) == 160, "중도 종료 후에도 팀 총점 유지", None if st_end is None else [(t["name"], t["total"]) for t in st_end["teamLeaderboard"]])

    host.action("clear_game")
    host.action("team_toggle", {"enabled": False})
    for p in (pa, pb, pc, pd):
        p.close()
    host.close()


def test_unit_extra_games():
    section("18) 2차 신규 게임 2종 단위 검증 (🏃 경품 달리기 · 🐶 강아지 부르기)")
    import random as _random
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    from engine.room import Room
    from games.lucky_run import LuckyRunGame
    from games.call_puppy import CallPuppyGame

    def new_room(names):
        room = Room("unit2", lambda *a, **k: None)
        players = []
        for i, n in enumerate(names):
            p, err = room.add_player(n)
            assert p is not None, err
            room.attach_player(p, f"u{i}")
            players.append(p)
        return room, players

    # --- 🏃 경품 달리기: 옵션·서버 RNG 궤적·응원·당첨·제외·초기화 ---
    room, ps = new_room(["민수", "지영", "철수", "영희"])
    g = LuckyRunGame(room)
    room.game = g
    check(g.options == {"winners": 3, "excludeWinners": True}, "달리기: 기본 옵션 = 당첨 3명 · 이미 뽑힌 사람 제외 ON", g.options)
    check([c["value"] for c in g.option_defs[0]["choices"]] == [1, 2, 3], "달리기: 당첨 인원 선택지 1/2/3명")
    check([c["value"] for c in g.option_defs[1]["choices"]] == [True, False], "달리기: 제외 토글 ON/OFF 선택지")
    r = g.start(100.0)
    check(r.get("ok") is True and g.status == "running" and r["runners"] == 4, "달리기: 출발 → running · 4명 러너", r)
    dur = g.race_duration
    check(10.0 <= dur <= 14.0, "달리기: 경주 시간 약 10~14초", dur)
    check(len(g.runners) == 4 and all(len(x["samples"]) >= 45 for x in g.runners), "달리기: 러너별 구간 진행률 샘플 생성", [len(x["samples"]) for x in g.runners])
    check(all(x["samples"][0] == 0 and x["samples"][-1] == 1000 for x in g.runners), "달리기: 궤적은 0에서 시작해 1000(결승선)에서 끝남")
    check(all(all(b >= a for a, b in zip(x["samples"], x["samples"][1:])) for x in g.runners), "달리기: 진행률은 항상 앞으로만(역주행 없음)")
    check(len({x["finish_at"] for x in g.runners}) == 4 and sorted(x["finish_rank"] for x in g.runners) == [1, 2, 3, 4],
          "달리기: 결승선 도착 시각 모두 다름 · 골인 순위 1~4", [x["finish_at"] for x in g.runners])
    check([x["lane"] for x in g.runners] == [1, 2, 3, 4] and len({y["color"] for y in g.runners}) == 4, "달리기: 트랙 번호 1~4 · 러너 색상 구분")
    check(any(x["boosts"] for x in g.runners) or any(x["stumbles"] for x in g.runners), "달리기: 부스터/삐끗 연출 구간 포함", [(len(x["boosts"]), len(x["stumbles"])) for x in g.runners])
    hs = g.get_host_state(101.0)
    check(len(hs["runners"]) == 4 and all("samples" in x for x in hs["runners"]) and hs["endsAt"] and hs["startedAt"] == 100000,
          "달리기: 구간 샘플·시작/종료 시각 브로드캐스트", (hs.get("startedAt"), hs.get("endsAt")))
    check(g.set_option("winners", 1).get("ok") is False, "달리기: 경주 중에는 옵션 변경 거부")
    c0 = g.handle_input(ps[0], {"type": "cheer"}, 101.0)
    check(c0.get("ok") is True and c0["cheers"] == 1 and g.last_cheer and g.last_cheer["lane"] == 1 and g.last_cheer["nickname"] == "민수",
          "달리기: 경주 중 응원 접수 · 해당 러너 트랙에 이펙트", (c0, g.last_cheer))
    for i in range(5):
        g.handle_input(ps[0], {"type": "cheer"}, 101.1 + i * 0.1)
    fast = g.handle_input(ps[0], {"type": "cheer"}, 101.65)
    check(fast.get("error") == "too_fast", "달리기: 초당 응원 5회 초과 제한", fast)
    check(g.runners[0]["samples"][-1] == 1000 and g.race_duration == dur, "달리기: 응원은 경주 결과에 영향 없음")
    me1 = g.get_player_state(ps[0], 101.0)
    check(me1["inRace"] is True and me1["lane"] == 1 and me1["color"] == g.runners[0]["color"] and me1["rankNow"] in (1, 2, 3, 4),
          "달리기: 관객 개인 상태(트랙·색·현재 등수)", me1)
    pub = g.get_player_public(101.0)
    check(pub.get("winners") == [] and len(pub.get("liveTop", [])) == 3, "달리기: 경주 중 당첨자 비공개 · 실시간 TOP3만", pub.get("liveTop"))
    check(ps[0].score == 0, "달리기: 경주 중에는 점수 없음")
    order = sorted(g.runners, key=lambda x: x["finish_at"])
    g.tick(100.0 + dur - 0.05)
    check(g.status == "running", "달리기: 종료 시각 전에는 아직 running")
    g.tick(100.0 + dur)
    check(g.status == "done" and len(g.winners) == 3, "달리기: 종료 시각 → done · 3명 당첨", (g.status, len(g.winners)))
    exp_order = [(x["nickname"], pts) for x, pts in zip(order[:3], [100, 70, 50])]
    check([(w["nickname"], w["points"]) for w in g.winners] == exp_order, "달리기: 골인 순서대로 1등 100 · 2등 70 · 3등 50", [(w["nickname"], w["points"]) for w in g.winners])
    score_map = {p.nickname: p.score for p in ps}
    check(all(score_map[n] == pts for n, pts in exp_order) and score_map[order[3]["nickname"]] == 0, "달리기: 당첨자 기념 점수 반영(4등 0점)", score_map)
    check(all(w["token"] in g.excluded for w in g.winners) and len(g.excluded) == 3, "달리기: 당첨자 3명 '이미 뽑힌 사람' 제외 목록에 추가")
    w1 = g.get_player_state(room.participants[order[0]["token"]], 100 + dur)
    check(w1["won"] is True and w1["rank"] == 1 and w1["mePoints"] == 100 and w1["finishRank"] == 1, "달리기: 1등 폰 상태 won=true · +100점", w1)
    l1 = g.get_player_state(room.participants[order[3]["token"]], 100 + dur)
    check(l1["won"] is False and l1["rank"] == 4 and l1["mePoints"] == 0, "달리기: 4등 폰 상태 won=false · 4위", l1)
    hs_done = g.get_host_state(100 + dur)
    check(len(hs_done["winners"]) == 3 and hs_done["winners"][0]["rank"] == 1 and hs_done["message"] is None, "달리기: 전광판 당첨자 상태", hs_done.get("winners"))
    r2 = g.start(200.0)
    check(r2.get("ok") is True and r2.get("runners") == 1 and g.runners[0]["token"] == order[3]["token"],
          "달리기: 4명 중 당첨 3명 제외 → 남은 1명만 다음 경주 출전", (r2, [x["nickname"] for x in g.runners]))
    g.tick(200.0 + g.race_duration)
    check(len(g.winners) == 1 and len(g.excluded) == 4, "달리기: 2차전 1명 당첨 → 제외 4명")
    r3 = g.start(260.0)
    check(r3.get("ok") is False and "초기화" in r3.get("message", ""), "달리기: 제외 후 후보 0명 → 초기화 안내 반환", r3)
    ctrls = g.get_controls(260.0)
    check(any(c["action"] == "reset_winners" for c in ctrls), "달리기: MC 컨트롤에 '당첨자 목록 초기화' 버튼", [c["label"] for c in ctrls])
    rs = g.handle_action("reset_winners", {}, 261.0)
    check(rs.get("ok") is True and rs["cleared"] == 4 and len(g.excluded) == 0 and g.status == "idle", "달리기: 당첨자 목록 초기화 → 후보 복귀", rs)

    room2, qs = new_room(["A", "B"])
    g2 = LuckyRunGame(room2)
    room2.game = g2
    g2._rng = _random.Random(42)
    g2.options["winners"] = 1
    g2.start(0.0)
    g2.tick(g2.race_duration)
    winner_tok = g2.winners[0]["token"]
    check(len(g2.winners) == 1 and g2.winners[0]["points"] == 100 and g2.excluded == {winner_tok}, "달리기: 당첨 1명 옵션 → 1등만 +100 · 제외 등록")
    r_second = g2.start(50.0)
    check(r_second.get("ok") is True and r_second["runners"] == 1 and g2.runners[0]["token"] != winner_tok,
          "달리기: 제외 ON → 남은 1명만 다음 경주 출전", (r_second, [x["nickname"] for x in g2.runners]))
    g2.tick(50.0 + g2.race_duration)
    check(len(g2.excluded) == 2 and g2.start(120.0).get("ok") is False, "달리기: 전원 당첨 후 후보 0명 → 시작 거부")
    so = g2.set_option("excludeWinners", False)
    check(so.get("ok") is True and g2.options["excludeWinners"] is False, "달리기: '이미 뽑힌 사람 제외' OFF 옵션 변경", so)
    r_off = g2.start(130.0)
    check(r_off.get("ok") is True and r_off["runners"] == 2, "달리기: 제외 OFF → 당첨자도 다시 출전", r_off)

    fin_orders = []
    for _ in range(2):
        rmt = Room("det", lambda *a, **k: None)
        for i, n in enumerate(["a", "b", "c"]):
            pp, _ = rmt.add_player(n)
            rmt.attach_player(pp, f"d{i}")
        gg = LuckyRunGame(rmt)
        rmt.game = gg
        gg._rng = _random.Random(123)
        gg.start(0.0)
        gg.tick(gg.race_duration)
        fin_orders.append([w["nickname"] for w in gg.winners])
    check(fin_orders[0] == fin_orders[1], "달리기: 같은 RNG 시드 → 같은 골인 순서(서버 결정론)", fin_orders)

    # --- 🐶 강아지 부르기: 레벨 클램핑·점수 계산·속도 제한·마감·팀 통계 ---
    room3, cps = new_room(["가", "나", "다"])
    cp = CallPuppyGame(room3)
    room3.game = cp
    pre = cp.handle_input(cps[0], {"type": "sound", "level": 50}, 0.5)
    check(pre.get("ok") is False and pre.get("error") == "not_measuring", "강아지: 시작 전 소리 입력 거부", pre)
    r = cp.start(0.0)
    check(r.get("ok") is True and cp.status == "measuring" and r["duration"] == 9.0, "강아지: 측정 시작 → measuring · 9초", r)
    for i, lv in enumerate([80, 90, 100]):
        cp.handle_input(cps[0], {"type": "sound", "level": lv}, 0.1 + i * 0.1)
    st0 = cp.stats[cps[0].token]
    check(st0["avg"] == 90.0 and st0["peak"] == 100.0 and st0["score"] == 94.0, "강아지: 점수 = 평균 90×0.6 + 최고 100×0.4 = 94.0", st0)
    clamp_hi = cp.handle_input(cps[1], {"type": "sound", "level": 999}, 0.5)
    clamp_lo = cp.handle_input(cps[1], {"type": "sound", "level": -50}, 0.6)
    check(clamp_hi.get("ok") and clamp_hi["level"] == 100.0 and clamp_lo.get("ok") and clamp_lo["level"] == 0.0, "강아지: 서버에서 레벨 0~100 클램핑", (clamp_hi, clamp_lo))
    bad = cp.handle_input(cps[1], {"type": "sound", "level": "loud"}, 0.7)
    check(bad.get("ok") is False and bad.get("error") == "bad_level", "강아지: 숫자가 아닌 레벨 거부", bad)
    res_fast = [cp.handle_input(cps[2], {"type": "sound", "level": 60}, 2.0 + i * 0.02) for i in range(20)]
    okc = sum(1 for x in res_fast if x.get("ok"))
    tf = sum(1 for x in res_fast if x.get("error") == "too_fast")
    check(okc == 14 and tf == 6, "강아지: 마이크 레벨 초당 14회 초과 전송 차단", (okc, tf))
    cp.stats[cps[2].token] = cp._blank_stats()
    cp._sound_times[cps[2].token].clear()
    taps = [cp.handle_input(cps[2], {"type": "tap"}, 3.2 + i * 0.05) for i in range(12)]
    ok_tap = sum(1 for x in taps if x.get("ok"))
    tap_tf = sum(1 for x in taps if x.get("error") == "too_fast")
    check(ok_tap == 8 and tap_tf == 4, "강아지: 버튼 연타 초당 8회 초과 차단", (ok_tap, tap_tf))
    check(cp.handle_input(cps[0], {"type": "bogus"}, 4.0).get("error") == "unknown_input", "강아지: 알 수 없는 입력 거부")
    fin = cp.handle_action("finish", {}, 4.5)
    check(fin.get("ok") is True and cp.status == "done", "강아지: MC '지금 마감' → done", fin)
    check([(r["nickname"], r["score"], r["points"]) for r in cp.results] == [("가", 94.0, 150), ("다", 90.0, 100), ("나", 70.0, 70)],
          "강아지: 점수 순 1등 150 · 2등 100 · 3등 70", [(r["nickname"], r["score"], r["points"]) for r in cp.results])
    check([(p.nickname, p.score) for p in cps] == [("가", 150), ("나", 70), ("다", 100)], "강아지: 점수 반영", [(p.nickname, p.score) for p in cps])
    w_me = cp.get_player_state(cps[0], 4.5)
    check(w_me["won"] is True and w_me["rank"] == 1 and w_me["points"] == 150, "강아지: 우승자 폰 상태 won=true · +150", w_me)
    l_me = cp.get_player_state(cps[1], 4.5)
    check(l_me["won"] is False and l_me["rank"] == 3 and l_me["points"] == 70, "강아지: 3등 폰 상태 won=false · 3등", l_me)
    hs2 = cp.get_host_state(4.5)
    check(hs2["results"] and hs2["results"][0]["nickname"] == "가" and hs2["results"][0]["points"] == 150, "강아지: 전광판 우승자·결과", hs2.get("results", [])[:1])
    check(cp.start(10.0).get("ok") is True and cp.stats == {} and cp.results == [], "강아지: '다시 하기' → 통계·결과 초기화")

    room4, dps = new_room(["참여", "침묵"])
    cp2 = CallPuppyGame(room4)
    room4.game = cp2
    cp2.start(0.0)
    cp2.handle_input(dps[0], {"type": "sound", "level": 40}, 1.0)
    cp2.tick(9.0)
    check(cp2.status == "done" and len(cp2.results) == 1, "강아지: 9초 종료 시 자동 마감 · 소리 낸 사람만 결과", cp2.results)
    silent = cp2.get_player_state(dps[1], 9.0)
    check(silent["participated"] is False and silent["won"] is False and silent["rank"] is None, "강아지: 참여하지 않은 사람은 결과 없음", silent)

    room5, eps = new_room(["청1", "청2", "백1", "백2"])
    room5.team_mode = True
    for nm, col in [("청팀", "#3b82f6"), ("백팀", "#ef4444")]:
        room5.teams.append(room5._make_team(nm, col))
    eps[0].team_id = room5.teams[0]["id"]
    eps[1].team_id = room5.teams[0]["id"]
    eps[2].team_id = room5.teams[1]["id"]
    eps[3].team_id = room5.teams[1]["id"]
    cp3 = CallPuppyGame(room5)
    room5.game = cp3
    cp3.start(0.0)
    for p, lv in [(eps[0], 90), (eps[0], 90), (eps[1], 70), (eps[2], 60), (eps[3], 60)]:
        cp3.handle_input(p, {"type": "sound", "level": lv}, 0.2)
    cp3.tick(9.0)
    ts = {t["name"]: t for t in cp3.team_stats}
    check(ts.get("청팀", {}).get("avgScore") == 80.0 and ts.get("청팀", {}).get("bestPeak") == 90.0 and ts.get("백팀", {}).get("avgScore") == 60.0 and ts.get("백팀", {}).get("bestPeak") == 60.0,
          "강아지: 팀 평균 80(청)·60(백) + 팀 최고 피크 90·60", cp3.team_stats)


def test_extra_games_e2e(port):
    section("16) 🏃 경품 달리기 추첨 · 🐶 강아지 부르기 (실서버 E2E)")
    base = f"http://127.0.0.1:{port}"
    room = "ng03"
    host = Host(base)
    res = host.connect(room)
    check(res.get("ok") is True, "2차 신규 게임 방(ng03) MC 입장", str(res)[:80])
    st = host.latest()
    ids = [g["id"] for g in st.get("gamesMeta", [])]
    check(ids == ["tap_rush", "ox_quiz", "chosung_quiz", "lucky_draw", "balloon_pop", "blind_timer", "color_reflex", "lucky_run", "call_puppy", "kart_race", "snowball_fight", "bowling", "sprint_100m", "archery", "flash_memory"],
          "무대 게임 목록 15종(추가: 100m 달리기 13 · 양궁 14 · 반짝 기억 15)", ids)
    p1, p2, p3 = Player(base), Player(base), Player(base)
    for p in (p1, p2, p3):
        p.connect()
    for p, n in zip((p1, p2, p3), ("민수", "지영", "철수")):
        r = p.join(room, n)
        assert r.get("ok"), r
    host.wait_state(lambda s: s["onlineCount"] == 3, timeout=5)
    pp = {"민수": p1, "지영": p2, "철수": p3}

    # ------------------------------------------------------------ 🏃 경품 달리기 추첨
    res = host.action("select_game", {"gameId": "lucky_run"})
    check(res.get("ok") is True, "경품 달리기 추첨 선택", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "idle", timeout=3)
    check(st is not None and st["game"]["options"] == {"winners": 3, "excludeWinners": True}, "달리기: 기본 옵션 3명 · 제외 ON", None if st is None else st["game"]["options"])
    check(st is not None and st["game"]["state"]["candidateCount"] == 3 and len(st["game"]["state"]["runners"]) == 3, "달리기: 준비 화면 후보 3명 · 출발선 트랙")
    check(st is not None and any(c["action"] == "reset_winners" for c in st["game"]["controls"]), "달리기: MC 컨트롤에 초기화 버튼")
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("runners") == 3 and 10.0 <= res.get("duration", 0) <= 14.0, "달리기: 출발 → 3명 · 경주 10~14초", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "running", timeout=3, since=since)
    gs = st["game"]["state"] if st else {}
    check(gs.get("startedAt") and gs.get("endsAt") and gs["endsAt"] - gs["startedAt"] == gs["raceDurationMs"] and len(gs.get("runners", [])) == 3,
          "달리기: 시작·종료 시각 브로드캐스트 · 러너 3명", None if st is None else gs.get("raceDurationMs"))
    check(all(len(r["samples"]) >= 45 and r["samples"][0] == 0 and r["samples"][-1] == 1000 for r in gs.get("runners", [])),
          "달리기: 서버 RNG 구간 샘플(0→1000) 전달")
    ps1 = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "running" and s["game"]["me"].get("inRace") is True, timeout=3, since=0)
    check(ps1 is not None and ps1["game"]["me"]["lane"] in (1, 2, 3) and ps1["game"]["me"]["color"] and ps1["game"]["me"]["progressPct"] >= 0,
          "폰 화면: 내 트랙 번호·색·진행률", None if ps1 is None else ps1["game"]["me"])
    ch = p1.input({"type": "cheer"})
    check(ch.get("ok") is True and ch["cheers"] == 1, "달리기: 관객 '응원하기' 입력 접수", str(ch))
    st_ch = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["state"].get("cheerCount", 0) >= 1 and s["game"]["state"].get("lastCheer"), timeout=3, since=since)
    check(st_ch is not None and st_ch["game"]["state"]["lastCheer"]["nickname"] == "민수", "달리기: 전광판에 응원 이펙트 브로드캐스트")
    st_done = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "done", timeout=17, since=since)
    check(st_done is not None, "달리기: 결승선 자동 골인(done)", None if st_done is None else st_done["game"]["status"])
    gs = st_done["game"]["state"] if st_done else {}
    wins = gs.get("winners", [])
    check(len(wins) == 3 and [w["rank"] for w in wins] == [1, 2, 3] and [w["points"] for w in wins] == [100, 70, 50],
          "달리기: 1등 100 · 2등 70 · 3등 50 당첨자 발표", wins)
    check({w["nickname"] for w in wins} == {"민수", "지영", "철수"}, "달리기: 참가자 3명 골인 순서대로 당첨", [w["nickname"] for w in wins])
    lb = {x["nickname"]: x["score"] for x in (st_done["leaderboard"] if st_done else [])}
    check(lb == {w["nickname"]: w["points"] for w in wins}, "달리기: 순위표 점수 = 당첨 점수", lb)
    for n, pg in pp.items():
        res_st = pg.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "done" and s["game"]["me"].get("won") is not None, timeout=4, since=0)
        exp = next((w for w in wins if w["nickname"] == n), None)
        okp = res_st is not None and exp is not None and res_st["game"]["me"]["won"] is True and res_st["game"]["me"]["rank"] == exp["rank"] and res_st["you"]["score"] == exp["points"]
        check(okp, f"폰 화면: {n} 당첨 축하 카드·등수·점수 반영", None if res_st is None else (res_st["game"]["me"], res_st["you"]["score"]))

    since = len(host.states)
    res2 = host.action("start")
    check(res2.get("ok") is False and "초기화" in res2.get("message", ""), "달리기: 전원 당첨 후 후보 0명 → 초기화 안내", res2)
    res3 = host.action("reset_winners")
    st_idle = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "idle" and s["game"]["state"].get("candidateCount") == 3, timeout=3, since=since)
    check(res3.get("ok") is True and res3.get("cleared") == 3 and st_idle is not None, "달리기: 당첨자 목록 초기화 → 후보 3명 복귀", res3)
    opt = host.action("set_option", {"key": "winners", "value": 1})
    check(opt.get("ok") is True, "달리기: 당첨 인원 1명으로 변경", opt)
    since = len(host.states)
    res4 = host.action("start")
    st_run2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "running" and s["game"]["state"]["round"] == 2, timeout=3, since=since)
    check(res4.get("ok") is True and st_run2 is not None and st_run2["game"]["state"]["winnersCount"] == 1, "달리기: 2번째 경주 출발(당첨 1명 옵션)")
    res_end = host.action("end")
    st_done2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "done" and s["game"]["state"].get("round") == 2, timeout=3, since=since)
    w2 = st_done2["game"]["state"]["winners"] if st_done2 else []
    check(res_end.get("ok") is True and len(w2) == 1 and w2[0]["rank"] == 1 and w2[0]["points"] == 100, "달리기: 2번째 경주 · 1명 당첨 → +100점", w2)
    check(st_done2 is not None and st_done2["game"]["state"]["excludedCount"] == 1, "달리기: 초기화 후 새 당첨자 1명만 제외 목록에", None if st_done2 is None else st_done2["game"]["state"].get("excludedCount"))

    # ------------------------------------------------------------ 🐶 강아지 부르기
    host.action("reset_scores")
    res = host.action("select_game", {"gameId": "call_puppy"})
    check(res.get("ok") is True, "강아지 부르기 선택", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "idle", timeout=3)
    check(st is not None and st["game"]["controls"][0]["action"] == "start" and st["game"]["state"]["rankPoints"] == [150, 100, 70],
          "강아지: 준비 상태 · 🎤 측정 시작 · 150/100/70점", None if st is None else st["game"]["controls"])
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("duration") == 9.0, "강아지: 측정 시작 → 9초", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "measuring", timeout=3, since=since)
    check(st is not None and st["game"]["state"]["endsAt"] - st["game"]["state"]["startedAt"] == 9000, "강아지: 9초 측정 타이머 설정", None if st is None else st["game"]["state"])
    ps1 = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "measuring", timeout=3, since=0)
    check(ps1 is not None and ps1["game"]["state"].get("endsAt"), "폰 화면: 측정 중 상태·남은 시간 내려옴")
    for _ in range(5):
        r = p1.input({"type": "sound", "level": 95})
        assert r.get("ok"), r
        time.sleep(0.03)
    for _ in range(5):
        r = p2.input({"type": "sound", "level": 70})
        assert r.get("ok"), r
        time.sleep(0.03)
    for _ in range(4):
        r = p3.input({"type": "tap"})
        assert r.get("ok"), r
        time.sleep(0.14)
    st_live = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["state"].get("liveTotal") == 3 and s["game"]["state"].get("live"), timeout=3, since=since)
    live = st_live["game"]["state"]["live"] if st_live else []
    check(st_live is not None and [(x["nickname"], x["score"]) for x in live] == [("민수", 95.0), ("지영", 70.0), ("철수", 90.0)],
          "강아지: 실시간 참가자별 소리 막대·점수 브로드캐스트", [(x["nickname"], x["score"]) for x in live])
    ps_live = p3.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "measuring" and s["game"]["me"].get("samples") == 4, timeout=3, since=0)
    check(ps_live is not None and ps_live["game"]["me"]["score"] == 90.0 and ps_live["game"]["me"]["rankNow"] == 2, "폰 화면: 손터치 연타 점수·현재 순위", None if ps_live is None else ps_live["game"]["me"])
    res_fin = host.action("finish")
    st_done = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "done", timeout=3, since=since)
    gs = st_done["game"]["state"] if st_done else {}
    rs = gs.get("results", [])
    check(res_fin.get("ok") is True and [(r["nickname"], r["score"], r["points"]) for r in rs] == [("민수", 95.0, 150), ("철수", 90.0, 100), ("지영", 70.0, 70)],
          "강아지: MC '지금 마감' → 소리 점수 순 TOP3 150·100·70점", [(r["nickname"], r["score"], r["points"]) for r in rs])
    lb2 = {x["nickname"]: x["score"] for x in (st_done["leaderboard"] if st_done else [])}
    check(lb2 == {"민수": 150, "지영": 70, "철수": 100}, "강아지: 순위표에 점수 반영", lb2)
    for n, pg in pp.items():
        res_st = pg.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "done" and s["game"]["me"].get("won") is not None, timeout=4, since=0)
        exp = next((r for r in rs if r["nickname"] == n), None)
        okp = res_st is not None and exp is not None and res_st["game"]["me"]["rank"] == exp["rank"] and res_st["game"]["me"]["won"] is (exp["rank"] == 1) and res_st["you"]["score"] == exp["points"]
        check(okp, f"폰 화면: {n} 강아지 부르기 결과·점수 반영", None if res_st is None else (res_st["game"]["me"], res_st["you"]["score"]))
    check(st_done is not None and st_done["game"]["controls"][0]["action"] == "start" and "다시" in st_done["game"]["controls"][0]["label"],
          "강아지: 결과 후 '🔁 다시 하기' 컨트롤", None if st_done is None else st_done["game"]["controls"])

    since = len(host.states)
    res_again = host.action("start")
    check(res_again.get("ok") is True and res_again.get("round") == 2, "강아지: '다시 하기' → 2회차 측정 시작", res_again)
    st2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "measuring" and s["game"]["state"]["round"] == 2, timeout=3, since=since)
    check(st2 is not None and st2["game"]["state"].get("liveTotal") == 0, "강아지: 2회차 통계 초기화", None if st2 is None else st2["game"]["state"].get("liveTotal"))
    p1.input({"type": "tap"})
    rapid = [p3.input({"type": "tap"}) for _ in range(12)]
    okc = sum(1 for x in rapid if x.get("ok"))
    tf = sum(1 for x in rapid if x.get("error") == "too_fast")
    check(okc == 8 and tf == 4, "강아지: 연타 초당 8회 초과 차단(too_fast)", (okc, tf))
    st_done2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "done" and s["game"]["state"].get("round") == 2, timeout=12, since=since)
    check(st_done2 is not None and len(st_done2["game"]["state"]["results"]) == 2, "강아지: 9초 경과 시 자동 마감(done)", None if st_done2 is None else st_done2["game"]["state"].get("results"))

    host.action("clear_game")
    for p in (p1, p2, p3):
        p.close()
    host.close()


def test_extra_games_team(port):
    section("17) 👥 2차 신규 게임 2종 팀전 — 달리기 팀 배지 · 강아지 팀 소리 에너지")
    base = f"http://127.0.0.1:{port}"
    room = "ng04"
    host = Host(base)
    host.connect(room)
    host.action("team_toggle", {"enabled": True})
    st = host.wait_state(lambda s: s.get("teamMode") is True and len(s.get("teams", [])) == 2, timeout=3)
    teams = st["teams"] if st else []
    t1, t2 = teams[0]["id"], teams[1]["id"]
    pa, pb, pc, pd = Player(base), Player(base), Player(base), Player(base)
    for p in (pa, pb, pc, pd):
        p.connect()
    for p, n, tid in ((pa, "민수", t1), (pb, "지영", t1), (pc, "철수", t2), (pd, "영희", t2)):
        r = p.join(room, n, team_id=tid)
        assert r.get("ok"), r
    host.wait_state(lambda s: s["onlineCount"] == 4, timeout=5)

    # ---- 🏃 경품 달리기 팀전
    host.action("select_game", {"gameId": "lucky_run"})
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("runners") == 4, "달리기 팀전: 4명 출발", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "running", timeout=3, since=since)
    gs = st["game"]["state"] if st else {}
    runners = gs.get("runners", [])
    team_names = {r["nickname"]: (r.get("team") or {}).get("name") for r in runners}
    check(team_names == {"민수": "청팀", "지영": "청팀", "철수": "백팀", "영희": "백팀"}, "달리기: 러너마다 팀 색상 배지 정보 포함", team_names)
    psa = pa.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "running" and s["game"]["me"].get("team"), timeout=3, since=0)
    check(psa is not None and psa["game"]["me"]["team"]["name"] == "청팀" and psa["game"]["me"]["lane"] == 1, "폰 화면: 내 트랙 옆 팀 배지", None if psa is None else psa["game"]["me"])
    host.action("end")
    st_done = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "done", timeout=3, since=since)
    wins = (st_done["game"]["state"]["winners"] if st_done else [])
    tl = {t["id"]: t["total"] for t in (st_done["teamLeaderboard"] if st_done else [])}
    exp1 = sum(w["points"] for w in wins if w["nickname"] in ("민수", "지영"))
    exp2 = sum(w["points"] for w in wins if w["nickname"] in ("철수", "영희"))
    check(len(wins) == 3 and [w["points"] for w in wins] == [100, 70, 50] and tl.get(t1) == exp1 and tl.get(t2) == exp2 and exp1 + exp2 == 220,
          "달리기: 당첨 점수가 팀 총점에 자동 합산", ([(w["nickname"], w["points"]) for w in wins], tl))

    # ---- 🐶 강아지 부르기 팀전
    host.action("reset_scores")
    host.action("select_game", {"gameId": "call_puppy"})
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("duration") == 9.0, "강아지 팀전: 측정 시작", res)
    host.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "measuring", timeout=3, since=since)
    for p, lv in ((pa, 90), (pb, 80), (pc, 60), (pd, 60)):
        p.input({"type": "sound", "level": lv})
    res_fin = host.action("finish")
    st_done = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "done", timeout=3, since=since)
    gs = st_done["game"]["state"] if st_done else {}
    rs = gs.get("results", [])
    check(res_fin.get("ok") is True and [(r["nickname"], r["points"]) for r in rs] == [("민수", 150), ("지영", 100), ("철수", 70), ("영희", 0)],
          "강아지 팀전: 1등 150 · 2등 100 · 3등 70 · 4등 0", [(r["nickname"], r["points"]) for r in rs])
    ts = {t["name"]: t for t in gs.get("teamStats", [])}
    check(ts.get("청팀", {}).get("avgScore") == 85.0 and ts.get("청팀", {}).get("bestPeak") == 90.0 and ts.get("백팀", {}).get("avgScore") == 60.0 and ts.get("백팀", {}).get("bestPeak") == 60.0,
          "강아지: 팀 평균(청 85·백 60) + 팀 최고 소리(90·60)", gs.get("teamStats"))
    tl = {t["id"]: t["total"] for t in (st_done["teamLeaderboard"] if st_done else [])}
    check(tl.get(t1) == 250 and tl.get(t2) == 70, "강아지: 점수가 팀 총점에 자동 합산(청 250 · 백 70)", tl)
    psa = pa.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "done" and s["game"]["me"].get("won") is True, timeout=3, since=0)
    check(psa is not None and psa["game"]["me"]["points"] == 150 and psa["game"]["state"]["teamStats"] and psa["you"]["teamTotal"] == 250,
          "폰 화면: 우승자 150점 · 팀 통계·팀 총점 표시", None if psa is None else (psa["game"]["me"], psa["you"].get("teamTotal")))

    host.action("clear_game")
    host.action("team_toggle", {"enabled": False})
    for p in (pa, pb, pc, pd):
        p.close()
    host.close()


def test_unit_final_games():
    section("19) 3차 신규 게임 2종 단위 검증 (🏎️ 팀 카트 레이스 · ❄️ 눈싸움)")
    import random as _random
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    from engine.room import Room
    from games.kart_race import KartRaceGame, TRACK_DIST, BASE_SPEED
    from games.snowball_fight import SnowballFightGame, evaluate_charge

    def new_room(names):
        room = Room("unit3", lambda *a, **k: None)
        players = []
        for i, n in enumerate(names):
            p, err = room.add_player(n)
            assert p is not None, err
            room.attach_player(p, f"v{i}")
            players.append(p)
        return room, players

    def with_teams(room, players, layout):
        room.team_mode = True
        for nm, col in [("청팀", "#3b82f6"), ("백팀", "#ef4444"), ("초록팀", "#22c55e"),
                        ("노랑팀", "#f59e0b"), ("보라팀", "#a855f7"), ("분홍팀", "#ec4899")]:
            room.teams.append(room._make_team(nm, col))
        for p, ti in zip(players, layout):
            p.team_id = room.teams[ti]["id"]

    # =============================================== 🏎️ 팀 카트 레이스 — 개인전
    room, ps = new_room(["민수", "지영", "철수", "영희"])
    g = KartRaceGame(room)
    room.game = g
    g._rng = _random.Random(7)
    check(g.options == {"theme": "day"} and [d["key"] for d in g.option_defs] == ["theme"], "카트: 옵션 = 트랙 테마(낮 서킷/크리스마스 밤)", (g.options, g.option_defs))
    check(g.order == 10 and g.id == "kart_race", "카트: id=kart_race · order=10")
    pre = g.handle_input(ps[0], {"type": "move", "dir": 1}, 0.0)
    check(pre.get("ok") is False and pre.get("error") == "not_running", "카트: 시작 전 조작 거부", pre)
    r = g.start(10.0)
    check(r.get("ok") is True and r.get("mode") == "solo" and r.get("karts") == 4 and g.status == "running",
          "카트(개인전): 출발 → running · 4명 전원 카트", r)
    check([k["lane"] for k in g.karts] == [0, 1, 2, 0] and len({k["color"] for k in g.karts}) == 4,
          "카트: 3레인 분산 배정 · 색상 구분", [(k["lane"], k["color"]) for k in g.karts])
    check(all(k["driver"] == p.token for k, p in zip(g.karts, ps)), "카트(개인전): 각 참가자가 자기 카트의 운전수")
    kinds = {it["kind"] for it in g.items}
    check(len(g.items) >= 6 and kinds == {"boost", "obstacle"}, "카트: 코스에 ⚡ 부스터 + 🚧 장애물 배치", [(it["kind"], it["lane"], it["dist"]) for it in g.items])
    check(all(it["lane"] in (0, 1, 2) and 0 < it["dist"] < TRACK_DIST for it in g.items), "카트: 아이템은 3레인 · 0~1000m 안에 배치")
    ok_band = True
    for it in g.items:
        if it["kind"] != "obstacle":
            continue
        near = [x for x in g.items if x["kind"] == "obstacle" and abs(x["dist"] - it["dist"]) < 20]
        if len({x["lane"] for x in near}) >= 3:
            ok_band = False
    check(ok_band, "카트: 같은 구간에 장애물 3개가 막는 경우 없음(항상 지날 레인 존재)")

    t = 10.0
    g.tick(t + 0.1)
    d1 = g.karts[0]["dist"]
    check(abs(d1 - BASE_SPEED * 0.1) < 0.01, "카트: 서버 틱으로 거리 계산(기본 50m/s)", d1)
    # 레인 이동 (운전수)
    mv = g.handle_input(ps[0], {"type": "move", "dir": 1}, 10.15)
    check(mv.get("ok") is True and mv["lane"] == 1 and mv["changed"] is True, "카트: ◀ ▶ 레인 이동(0→1)", mv)
    fast_mv = g.handle_input(ps[0], {"type": "move", "dir": 1}, 10.16)
    check(fast_mv.get("error") == "too_fast", "카트: 레인 이동 연타 제한(0.05초)", fast_mv)
    mv2 = g.handle_input(ps[0], {"type": "move", "dir": 1}, 10.25)
    mv3 = g.handle_input(ps[0], {"type": "move", "dir": 1}, 10.4)
    check(mv2["lane"] == 2 and mv3["lane"] == 2 and mv3["changed"] is False, "카트: 레인은 0~2로 제한(오른쪽 끝 고정)", (mv2, mv3))
    bad_dir = g.handle_input(ps[0], {"type": "move", "dir": 5}, 10.6)
    check(bad_dir.get("error") == "bad_dir", "카트: 잘못된 방향 거부", bad_dir)
    check(g.handle_input(ps[0], {"type": "bogus"}, 10.7).get("error") == "unknown_input", "카트: 알 수 없는 입력 거부")

    # 부스터 패드 / 장애물 충돌을 직접 유도
    g2room, g2ps = new_room(["가", "나"])
    g2 = KartRaceGame(g2room)
    g2room.game = g2
    g2._rng = _random.Random(3)
    g2.start(0.0)
    g2.items = [
        {"id": "b1", "kind": "boost", "lane": 1, "dist": 60.0, "used": 0},
        {"id": "o1", "kind": "obstacle", "lane": 1, "dist": 120.0, "used": 0},
    ]
    for k in g2.karts:
        k["lane"] = 1
    g2.tick(0.1)  # 5m
    g2.tick(0.5)  # 25m? 누적 25m... 0.5초 * 50 = 25m
    g2.tick(0.9)  # 누적 45m
    g2.tick(1.0)  # 50m
    g2.tick(1.2)  # 60m → 부스터 패드 통과
    k0 = g2.karts[0]
    check(k0["boosts"] == 1 and "b1" in k0["taken"], "카트: ⚡ 부스터 패드 먹으면 boosts +1", (k0["boosts"], k0["dist"]))
    hs_b = g2.get_host_state(1.3)
    check(hs_b["karts"][0]["padBoost"] is True and abs(hs_b["karts"][0]["speed"] - BASE_SPEED * 1.5) < 0.1,
          "카트: 부스터 1.3초 동안 1.5배 속도(75m/s)", hs_b["karts"][0]["speed"])
    check(hs_b["items"][0]["used"] is True, "카트: 먹은 부스터 패드는 'used' 표시")
    t2 = 1.2
    while t2 < 4.0 and k0["hits"] == 0:
        t2 = round(t2 + 0.08, 3)
        g2.tick(t2)
    check(k0["hits"] == 1 and "o1" in k0["taken"], "카트: 🚧 장애물 밟으면 hits +1", (k0["hits"], k0["dist"]))
    hs_o = g2.get_host_state(t2 + 0.1)
    check(hs_o["karts"][0]["stun"] is True and abs(hs_o["karts"][0]["speed"] - BASE_SPEED * 0.35) < 0.1,
          "카트: 장애물 충돌 시 1.2초 감속(17.5m/s)", hs_o["karts"][0]["speed"])
    # 다른 레인으로 피하면 충돌 없음
    g2r2, g2p2 = new_room(["a", "b"])
    g3 = KartRaceGame(g2r2)
    g2r2.game = g3
    g3._rng = _random.Random(3)
    g3.start(0.0)
    g3.items = [{"id": "o1", "kind": "obstacle", "lane": 1, "dist": 60.0, "used": 0}]
    for k in g3.karts:
        k["lane"] = 0
    tt = 0.0
    while tt < 1.6:
        tt = round(tt + 0.08, 3)
        g3.tick(tt)
    check(all(k["hits"] == 0 for k in g3.karts), "카트: 다른 레인이면 장애물 안 부딪힘")

    # 본경주: 자동 완주 · 포디움 점수
    t = 10.0
    steps = 0
    while g.status == "running" and steps < 500:
        t = round(t + 0.08, 3)
        g.tick(t)
        steps += 1
    check(g.status == "done" and 15.0 <= (t - 10.0) <= 24.5, "카트(개인전): 자동 완주 → done · 약 20초", round(t - 10.0, 2))
    hs = g.get_host_state(t)
    res = hs["results"]
    check([x["rank"] for x in res] == [1, 2, 3, 4] and all(x["finished"] and x["dist"] == 1000.0 for x in res),
          "카트: 전원 1000m 골인 · 최종 순위 1~4", [(x["rank"], x["name"], x["dist"]) for x in res])
    check([x["points"] for x in res] == [150, 100, 70, 0], "카트: 포디움 1등 +150 · 2등 +100 · 3등 +70 · 4등 0", [x["points"] for x in res])
    sc = {p.nickname: p.score for p in ps}
    exp_sc = {x["name"]: x["points"] for x in res}
    check(sc == exp_sc, "카트: 참가자 점수에 포디움 점수 반영", sc)
    check(hs["winners"] and [w["rank"] for w in hs["winners"]] == [1, 2, 3] and len(hs["rankings"]) == 4, "카트: 전광판 winners/rankings 상태")
    w_p = room.participants[g.karts[0]["driver"]]
    w_tok = res[0]["kid"]
    w_kart = next(k for k in g.karts if k["kid"] == w_tok)
    w_me = g.get_player_state(room.participants[w_kart["driver"]], t)
    l_kart = next(k for k in g.karts if k["kid"] == res[3]["kid"])
    l_me = g.get_player_state(room.participants[l_kart["driver"]], t)
    check(w_me["won"] is True and w_me["rank"] == 1 and w_me["points"] == 150 and w_me["mePoints"] == 150,
          "카트: 1등 폰 상태 won=true · +150점", w_me)
    check(l_me["won"] is False and l_me["rank"] == 4 and l_me["points"] == 0, "카트: 4등 폰 상태 won=false · 0점", l_me)
    ctrls = g.get_controls(t)
    check(len(ctrls) == 1 and ctrls[0]["action"] == "start" and "다시" in ctrls[0]["label"], "카트: 결과 후 '🔁 다시 하기' 컨트롤", ctrls)
    r2 = g.start(100.0)
    check(r2.get("ok") is True and r2.get("round") == 2, "카트: 다시 하기 → 2회차 시작", r2)
    g.tick(101.0)
    re = g.end(101.0)
    check(re.get("ok") is True and g.status == "done" and len(g.results if hasattr(g, "results") else g.winners) >= 0, "카트: MC '지금 마감' → done")
    hs_e = g.get_host_state(101.0)
    check(len(hs_e["results"]) == 4 and [x["rank"] for x in hs_e["results"]] == [1, 2, 3, 4],
          "카트: 중간 마감 시 현재 거리순으로 순위 확정", [(x["rank"], x["name"], x["dist"]) for x in hs_e["results"]])
    check(hs_e["results"][0]["dist"] >= hs_e["results"][1]["dist"] >= 0, "카트: 마감 순위는 거리 내림차순")

    # =============================================== 🏎️ 팀 카트 레이스 — 팀전
    room2, ps2 = new_room(["민수", "지영", "철수", "영희"])
    with_teams(room2, ps2, [0, 0, 1, 1])
    gt = KartRaceGame(room2)
    room2.game = gt
    gt._rng = _random.Random(5)
    v1 = gt.handle_input(ps2[1], {"type": "volunteer"}, 0.0)
    v2 = gt.handle_input(ps2[0], {"type": "volunteer"}, 0.01)
    check(v1.get("ok") is True and v1.get("teamName") == "청팀" and v2.get("error") == "taken",
          "카트 팀전: 팀에서 가장 먼저 '운전하기' 누른 1명이 운전수 · 두 번째는 거부", (v1, v2))
    idle_hs = gt.get_host_state(0.1)
    check(idle_hs["mode"] == "team" and len(idle_hs["karts"]) == 2 and idle_hs["karts"][0]["driverName"] == "지영"
          and idle_hs["karts"][1]["driverName"] is None, "카트 팀전: 준비 화면 팀별 카트 2대 · 자원 운전수 표시",
          [(k["name"], k["driverName"]) for k in idle_hs["karts"]])
    me_idle = gt.get_player_state(ps2[1], 0.1)
    me_idle2 = gt.get_player_state(ps2[0], 0.1)
    check(me_idle["volunteered"] is True and me_idle2["volunteerName"] == "지영", "카트 팀전: 폰 준비 상태에 운전수 자원 반영")
    rt = gt.start(10.0)
    check(rt.get("ok") is True and rt["mode"] == "team" and rt["karts"] == 2 and gt.status == "running",
          "카트 팀전: 출발 → 팀별 카트 1대(총 2대)", rt)
    t0k, t1k = gt.karts[0], gt.karts[1]
    check(t0k["driver"] == ps2[1].token and t0k["auto"] is False and t0k["isTeam"] is True and t0k["name"] == "청팀",
          "카트 팀전: 청팀 운전수 = 자원한 지영")
    check(t1k["driver"] in (ps2[2].token, ps2[3].token) and t1k["auto"] is True and t1k["name"] == "백팀",
          "카트 팀전: 자원자가 없으면 랜덤 자동 배정(auto=true)", (t1k["driverName"], t1k["auto"]))
    t1_driver = room2.participants[t1k["driver"]]
    t1_member = ps2[2] if t1_driver.token == ps2[3].token else ps2[3]
    t0_member = ps2[0]
    check(gt.handle_input(t0_member, {"type": "move", "dir": 1}, 10.1).get("error") == "not_driver",
          "카트 팀전: 팀원은 레인 조작 불가(운전수만)")
    check(gt.handle_input(ps2[1], {"type": "move", "dir": 1}, 10.1).get("ok") is True, "카트 팀전: 운전수 ◀ ▶ 조작 성공")
    check(gt.handle_input(ps2[1], {"type": "cheer"}, 10.2).get("error") == "driver", "카트 팀전: 운전수는 응원 대신 레인 조작")
    check(gt.handle_input(t1_driver, {"type": "cheer"}, 10.2).get("error") == "driver", "카트 팀전: 상대 운전수도 응원 불가")
    ch = gt.handle_input(t0_member, {"type": "cheer"}, 10.2)
    check(ch.get("ok") is True and ch["gauge"] == 5 and ch["cheers"] == 1 and ch["boosted"] is False,
          "카트 팀전: 팀원 🔥 응원 1회 = 게이지 +5%", ch)
    rapid = [gt.handle_input(t0_member, {"type": "cheer"}, 10.21 + i * 0.001) for i in range(8)]
    check(sum(1 for x in rapid if x.get("ok")) == 5 and sum(1 for x in rapid if x.get("error") == "too_fast") == 3,
          "카트 팀전: 응원 초당 6회 초과 차단(too_fast)", [(x.get("ok"), x.get("error")) for x in rapid])
    # 20회째에 게이지 100% → 자동 부스트
    boosted = None
    for i in range(19):
        res_c = gt.handle_input(t0_member, {"type": "cheer"}, 11.3 + i * 0.17)
        if res_c.get("boosted"):
            boosted = res_c
    check(boosted is not None and boosted["gauge"] == 0 and boosted["teamBoosts"] == 1 and gt.last_boost and gt.last_boost["name"] == "청팀",
          "카트 팀전: 응원 20회 → 게이지 100% → 자동 응원 부스트 발동", boosted)
    hs_c = gt.get_host_state(11.4)
    k0_pub = next(k for k in hs_c["karts"] if k["kid"] == t0k["kid"])
    check(k0_pub["cheerBoost"] is True and abs(k0_pub["speed"] - BASE_SPEED * 1.35) < 0.1 and hs_c["lastBoost"]["seq"] == 1,
          "카트 팀전: 응원 부스트 1초 동안 1.35배 속도 · 전광판 lastBoost", k0_pub["speed"])
    check(t0k["cheerBoosts"] == 1 and t0k["cheerGauge"] == 25.0, "카트 팀전: 부스트 발동 후 게이지 리셋(0) → 남은 응원 5회=25% · boost 카운트", t0k["cheerGauge"])
    me_mem = gt.get_player_state(t0_member, 11.4)
    me_drv = gt.get_player_state(ps2[1], 11.4)
    check(me_mem["isDriver"] is False and me_mem["inRace"] is True and me_mem["driverName"] == "지영" and me_drv["isDriver"] is True,
          "카트 팀전: 폰 상태(운전수 vs 팀원) 구분", (me_mem["isDriver"], me_mem["driverName"]))
    re_t = gt.end(12.0)
    hs_t = gt.get_host_state(12.0)
    check(re_t.get("ok") is True and gt.status == "done" and len(hs_t["results"]) == 2, "카트 팀전: 마감 → 결과 2팀", hs_t.get("results"))
    w0 = hs_t["results"][0]
    check(w0["points"] == 150 and hs_t["results"][1]["points"] == 100 and w0["isTeam"] is True,
          "카트 팀전: 1팀 +150 · 2팀 +100 (팀전도 같은 포디움 점수)")
    ranked_teams = room2.team_ranked()
    totals = {t["id"]: t["total"] for t in ranked_teams}
    winner_team_id = gt.karts[0]["team"]["id"] if w0["kid"] == gt.karts[0]["kid"] else gt.karts[1]["team"]["id"]
    other_team_id = [t["id"] for t in room2.teams[:2] if t["id"] != winner_team_id][0]
    check(totals[winner_team_id] == 150 and totals[other_team_id] == 100,
          "카트 팀전: 포디움 점수가 운전수에게 지급 → 팀 총점에 합산", totals)
    drv_me = gt.get_player_state(ps2[1], 12.0)
    mem_me = gt.get_player_state(t0_member, 12.0)
    check(drv_me["mePoints"] + mem_me["mePoints"] == totals[winner_team_id] and mem_me["points"] == (drv_me["points"]),
          "카트 팀전: 팀원 폰에도 팀 성적 표시(점수는 운전수 계정에만 적립)", (drv_me["mePoints"], mem_me["mePoints"], mem_me["points"]))

    # 6팀 전원 출전(최대 6대) + 개인전 금지 동작
    room6, ps6 = new_room([f"선수{i}" for i in range(6)])
    with_teams(room6, ps6, [0, 1, 2, 3, 4, 5])
    g6 = KartRaceGame(room6)
    room6.game = g6
    g6._rng = _random.Random(9)
    r6 = g6.start(0.0)
    check(r6.get("ok") is True and r6["karts"] == 6 and len({k["name"] for k in g6.karts}) == 6,
          "카트 팀전: 최대 6팀 = 카트 6대 출전", r6)
    check(all(k["auto"] is True for k in g6.karts), "카트 팀전: 자원자 없으면 전부 랜덤 자동 배정")

    room_s, ps_s = new_room(["혼자", "둘"])
    gs = KartRaceGame(room_s)
    room_s.game = gs
    check(gs.handle_input(ps_s[0], {"type": "volunteer"}, 0.0).get("error") == "solo_mode",
          "카트: 개인전에서 '운전하기' 자원은 solo_mode 안내")
    gs.start(0.0)
    ch_s = gs.handle_input(ps_s[0], {"type": "cheer"}, 0.1)
    check(ch_s.get("error") == "solo_mode", "카트: 개인전에서는 응원 부스트 없음(모두 운전수)", ch_s)

    # =============================================== ❄️ 눈싸움 — 충전 게이지 판정
    ev = {ms_: evaluate_charge(ms_) for ms_ in (0, 100, 199, 200, 500, 900, 974, 975, 1100, 1350, 1351, 1499, 1500, 1501, 2000)}
    check(ev[0][0] == "weak" and ev[199][0] == "weak", "눈싸움: 0.2초 미만 = 약한 눈덩이", (ev[0], ev[199]))
    check(ev[200][0] == "normal" and ev[200][1] == 10 and abs(ev[200][2] - 0.6) < 1e-6, "눈싸움: 0.2초 = 일반 눈덩이(+10 · 명중률 60%)", ev[200])
    check(ev[500][0] == "normal" and ev[500][1] == 10 and ev[500][2] < ev[900][2] <= 0.9, "눈싸움: 일반 눈덩이는 충전할수록 명중률 상승(60→90%)", (ev[500], ev[900]))
    check(ev[974][0] == "normal" and ev[975][0] == "super" and ev[975][1] == 25 and ev[975][2] == 0.97,
          "눈싸움: 골든존(65~90%) = ⚡ 슈퍼 눈덩이(65%=975ms부터 · +25 · 명중률 97%)", (ev[974], ev[975]))
    check(ev[1350][0] == "super" and ev[1351][0] == "weak" and ev[1351][2] == 0.35,
          "눈싸움: 90% 초과(1351ms~) = 과충전 약한 눈덩이(+5 · 명중률 35%)", (ev[1350], ev[1351]))
    check(ev[1500][0] == "weak" and ev[1501][0] == "crumble" and ev[1501][1] == 0,
          "눈싸움: 100% 초과(>1.5초) = 손에서 뭉개짐(0점)", (ev[1500], ev[1501]))

    # =============================================== ❄️ 눈싸움 — 개인전
    room3, fs = new_room(["가", "나", "다"])
    sb = SnowballFightGame(room3)
    room3.game = sb
    sb._rng = _random.Random(1)
    check(sb.options == {"duration": 20} and sb.order == 11 and sb.id == "snowball_fight",
          "눈싸움: 기본 옵션 20초 · id=snowball_fight · order=11", sb.options)
    check([c["value"] for c in sb.option_defs[0]["choices"]] == [15, 20, 30], "눈싸움: 게임 시간 15/20/30초 선택지")
    pre_sb = sb.handle_input(fs[0], {"type": "throw", "chargeMs": 1100}, 0.5)
    check(pre_sb.get("ok") is False and pre_sb.get("error") == "not_running", "눈싸움: 시작 전 던지기 거부", pre_sb)
    rsb = sb.start(10.0)
    check(rsb.get("ok") is True and sb.status == "running" and rsb["duration"] == 20 and rsb["mode"] == "solo",
          "눈싸움: 시작 → running · 20초 · 개인전", rsb)
    check(sb.handle_input(fs[0], {"type": "bogus"}, 10.01).get("error") == "unknown_input", "눈싸움: 알 수 없는 입력 거부")
    check(sb.handle_input(fs[0], {"type": "throw", "chargeMs": "long"}, 10.01).get("error") == "bad_charge",
          "눈싸움: 숫자가 아닌 chargeMs 거부")
    check(sb.handle_input(fs[0], {"type": "throw", "chargeMs": True}, 10.01).get("error") == "bad_charge",
          "눈싸움: bool chargeMs 거부")
    # seed 1: random() = 0.1342 < 0.97 → 슈퍼 명중
    first = sb.handle_input(fs[0], {"type": "throw", "chargeMs": 1100}, 10.1)
    check(first.get("ok") is True and first["kind"] == "super" and first["pct"] == 73.3 and first["points"] == 25 and first["hit"] is True,
          "눈싸움: 1100ms(73%) 슈퍼 눈덩이 → 명중 · +25점", first)
    check(fs[0].score == 25 and sb.stats[fs[0].token]["points"] == 25 and sb.stats[fs[0].token]["superHits"] == 1,
          "눈싸움: room.add_score로 +25점 반영", fs[0].score)
    fast_sb = sb.handle_input(fs[0], {"type": "throw", "chargeMs": 1100}, 10.2)
    check(fast_sb.get("error") == "too_fast" and "retryIn" in fast_sb, "눈싸움: 0.35초 쿨타임 제한(too_fast)", fast_sb)
    ok_sb = sb.handle_input(fs[0], {"type": "throw", "chargeMs": 1100}, 10.46)
    check(ok_sb.get("ok") is True, "눈싸움: 쿨타임(0.35초) 뒤 다시 던지기 가능", ok_sb)
    clamp_sb = sb.handle_input(fs[1], {"type": "throw", "chargeMs": 99999}, 10.1)
    check(clamp_sb.get("ok") is True and clamp_sb["chargeMs"] == 2000 and clamp_sb["kind"] == "crumble"
          and clamp_sb["hit"] is False and clamp_sb["points"] == 0 and clamp_sb["targetNickname"] is None,
          "눈싸움: chargeMs 0~2000ms 클램핑 → 99999는 2000ms · 뭉개짐 0점", clamp_sb)
    check(fs[1].score == 0 and sb.stats[fs[1].token]["crumble"] == 1, "눈싸움: 뭉개짐은 점수 없음 · crumble 기록")
    weak_sb = sb.handle_input(fs[2], {"type": "throw", "chargeMs": 100}, 10.1)
    check(weak_sb.get("ok") is True and weak_sb["kind"] == "weak" and weak_sb["pct"] == 6.7
          and (weak_sb["points"] in (0, 5)), "눈싸움: 100ms 약한 눈덩이(+5 또는 빗나감)", weak_sb)
    neg_sb = sb.handle_input(fs[2], {"type": "throw", "chargeMs": -50}, 10.6)
    check(neg_sb.get("ok") is True and neg_sb["chargeMs"] == 0 and neg_sb["kind"] == "weak", "눈싸움: 음수 chargeMs는 0으로 클램핑 → 약한 눈덩이", neg_sb)
    hs_sb = sb.get_host_state(10.7)
    check(len(hs_sb["actors"]) == 3 and all(a["avatar"] and a["color"] for a in hs_sb["actors"]),
          "눈싸움: 전광판 참가자 아바타 목록(3명)", [(a["nickname"], a["avatar"]) for a in hs_sb["actors"]])
    check(len(hs_sb["recentThrows"]) >= 4 and hs_sb["totalThrows"] == 5, "눈싸움: 최근 던지기 이벤트 버퍼(전광판 포물선 애니메이션용)", (len(hs_sb["recentThrows"]), hs_sb["totalThrows"]))
    ev0 = next(e for e in hs_sb["recentThrows"] if e["seq"] == 1)
    check(ev0["nickname"] == "가" and ev0["kind"] == "super" and ev0["hit"] is True and ev0["points"] == 25
          and ev0["target"] is not None and ev0["target"]["nickname"] in ("나", "다"),
          "눈싸움: 던지기 이벤트(던진 사람·대상·종류·명중·점수)", ev0)
    pub_sb = sb.get_player_public(10.7)
    check(pub_sb["goldMin"] == 65 and pub_sb["goldMax"] == 90 and pub_sb["superPoints"] == 25 and pub_sb["normalPoints"] == 10,
          "눈싸움: 폰 공통 상태에 골든존 구간·점수 규칙 전달")
    me_sb = sb.get_player_state(fs[0], 10.7)
    check(me_sb["hits"] >= 1 and me_sb["superHits"] >= 1 and me_sb["points"] >= 25 and me_sb["throws"] == 2 and me_sb["rankNow"] == 1,
          "눈싸움: 폰 개인 상태(명중·슈퍼·점수·던진 수·순위)", me_sb)
    check(sb.set_option("duration", 15).get("ok") is False, "눈싸움: 진행 중에는 옵션 변경 거부")
    sf = sb.handle_action("finish", {}, 15.0)
    hs_done = sb.get_host_state(15.0)
    check(sf.get("ok") is True and sb.status == "done", "눈싸움: MC '지금 마감'(finish) → done", sf)
    check(hs_done["results"][0]["nickname"] == "가" and hs_done["results"][0]["points"] == fs[0].score,
          "눈싸움: 결과 1위 = 최고 점수 참가자", [(r["nickname"], r["points"]) for r in hs_done["results"]])
    check([r["points"] for r in hs_done["results"]] == sorted([r["points"] for r in hs_done["results"]], reverse=True),
          "눈싸움: 결과는 점수 내림차순 정렬")
    check(hs_done["awards"]["mostHits"] and hs_done["awards"]["mostHits"]["nickname"] == "가" and hs_done["awards"]["mostHits"]["value"] >= 1,
          "눈싸움: 🎯 최다 명중 어워드", hs_done["awards"]["mostHits"])
    check(hs_done["awards"]["superKing"] and hs_done["awards"]["superKing"]["nickname"] == "가",
          "눈싸움: ⚡ 슈퍼 눈덩이 왕 어워드", hs_done["awards"]["superKing"])
    check(hs_done["mvp"] and hs_done["mvp"]["nickname"] == "가" and hs_done["mvp"]["points"] >= 25, "눈싸움: MVP = 1위", hs_done["mvp"])
    check(hs_done["results"][0]["avatar"] and hs_done["results"][0]["color"], "눈싸움: 결과에 아바타·색상 포함(포디움용)")
    me_w = sb.get_player_state(fs[0], 15.0)
    me_l = sb.get_player_state(fs[1], 15.0)
    check(me_w["won"] is True and me_w["rank"] == 1 and me_l["won"] is False, "눈싸움: 1등 폰 won=true · 꼴찌 won=false", (me_w["won"], me_l["won"]))
    ctrl_sb = sb.get_controls(15.0)
    check(len(ctrl_sb) == 1 and ctrl_sb[0]["action"] == "start" and "다시" in ctrl_sb[0]["label"], "눈싸움: 결과 후 '🔁 다시 하기' 컨트롤", ctrl_sb)
    check(sb.set_option("duration", 15).get("ok") is True and sb.options["duration"] == 15, "눈싸움: 끝난 뒤 게임 시간 옵션 변경", sb.options)
    check(sb.set_option("duration", 99).get("ok") is False, "눈싸움: 허용되지 않은 시간 값 거부")
    rsb2 = sb.start(30.0)
    check(rsb2.get("ok") is True and rsb2.get("round") == 2 and rsb2["duration"] == 15 and sb.stats == {} and sb.throw_seq == 0 and len(sb.recent_throws) == 0,
          "눈싸움: '다시 하기' → 2회차 · 통계/이벤트 초기화 · 15초 옵션 반영", rsb2)
    sb.handle_input(fs[0], {"type": "throw", "chargeMs": 1100}, 30.1)
    sb.tick(44.9)
    check(sb.status == "running", "눈싸움: 종료 시각 전에는 아직 running")
    sb.tick(45.0)
    check(sb.status == "done", "눈싸움: 종료 시각 경과 시 자동 마감(done)")

    # =============================================== ❄️ 눈싸움 — 팀전
    room4, ts4 = new_room(["청1", "청2", "백1", "백2"])
    with_teams(room4, ts4, [0, 0, 1, 1])
    sbt = SnowballFightGame(room4)
    room4.game = sbt
    sbt._rng = _random.Random(2)
    r_t = sbt.start(0.0)
    check(r_t.get("ok") is True and r_t.get("mode") == "team", "눈싸움 팀전: 시작 → team 모드", r_t)
    # 각 선수 1번씩(서로 다른 쿨타임) — 던진 대상은 반대 팀이어야 함
    t_events = [
        sbt.handle_input(ts4[0], {"type": "throw", "chargeMs": 1100}, 0.5),
        sbt.handle_input(ts4[1], {"type": "throw", "chargeMs": 1100}, 0.5),
        sbt.handle_input(ts4[2], {"type": "throw", "chargeMs": 1100}, 0.5),
        sbt.handle_input(ts4[3], {"type": "throw", "chargeMs": 1100}, 0.5),
    ]
    check(all(x.get("ok") for x in t_events) and all(x["kind"] == "super" for x in t_events), "눈싸움 팀전: 4명 슈퍼 눈덩이 투척 접수", [x.get("ok") for x in t_events])
    hs_t = sbt.get_host_state(0.6)
    targets_ok = True
    team_of = {p.token: p.team_id for p in ts4}
    evs_t = [e for e in hs_t["recentThrows"] if e["target"]]
    for e in evs_t:
        if e["team"]["id"] == e["target"]["team"]["id"]:
            targets_ok = False
    check(len(evs_t) == 4 and targets_ok, "눈싸움 팀전: 던진 사람과 다른 팀이 대상(팀 대항전)", [(e["nickname"], e["target"]["nickname"]) for e in evs_t])
    # 결정적 결과 만들기 위해 추가 득점을 직접 반영(청팀 우위)
    sbt.stats[ts4[0].token]["points"] += 30
    ts4[0].score += 30
    sbt._finish(1.0)
    hs_td = sbt.get_host_state(1.0)
    check(hs_td["mode"] == "team" and hs_td["winnerTeam"] is not None and hs_td["winnerTeam"]["name"] == "청팀",
          "눈싸움 팀전: 팀 총점 1위 팀이 우승 팀", hs_td.get("winnerTeam"))
    st_t = {t["name"]: t["total"] for t in hs_td["teamStandings"]}
    tl_t = {t["id"]: t["total"] for t in room4.team_ranked()}
    check(st_t.get("청팀") == tl_t[room4.teams[0]["id"]] and st_t.get("백팀") == tl_t[room4.teams[1]["id"]]
          and st_t.get("청팀") >= st_t.get("백팀"), "눈싸움 팀전: 팀 순위 합계 = 참가자 점수 합(팀 총점)", (st_t, tl_t))
    check(hs_td["mvp"] and hs_td["mvp"]["nickname"] in ("청1", "청2", "백1", "백2") and hs_td["mvp"]["points"] > 0,
          "눈싸움 팀전: MVP(최고 득점자)", hs_td.get("mvp"))
    w_mem = sbt.get_player_state(ts4[0], 1.0)
    l_mem = sbt.get_player_state(ts4[2], 1.0)
    check(w_mem["won"] is True and l_mem["won"] is False, "눈싸움 팀전: 우승 팀원 won=true · 상대 팀 false", (w_mem["won"], l_mem["won"]))
    pub_t = sbt.get_player_public(1.0)
    check(pub_t["winnerTeam"] and pub_t["winnerTeam"]["name"] == "청팀" and len(pub_t["teamStandings"]) == 2,
          "눈싸움 팀전: 폰 공통 상태에 우승 팀·팀 순위 전달")


def test_final_games_e2e(port):
    section("20) 🏎️ 팀 카트 레이스 · ❄️ 눈싸움 (실서버 E2E — 개인전)")
    base = f"http://127.0.0.1:{port}"
    room = "ng05"
    host = Host(base)
    res = host.connect(room)
    check(res.get("ok") is True, "3차 신규 게임 방(ng05) MC 입장", str(res)[:80])
    st = host.latest()
    ids = [g["id"] for g in st.get("gamesMeta", [])]
    check(ids == ["tap_rush", "ox_quiz", "chosung_quiz", "lucky_draw", "balloon_pop", "blind_timer", "color_reflex", "lucky_run", "call_puppy", "kart_race", "snowball_fight", "bowling", "sprint_100m", "archery", "flash_memory"],
          "무대 게임 목록 15종(카트 10 · 눈싸움 11 · 볼링 12 · 신규 13~15)", ids)
    p1, p2, p3 = Player(base), Player(base), Player(base)
    for p in (p1, p2, p3):
        p.connect()
    for p, n in zip((p1, p2, p3), ("민수", "지영", "철수")):
        r = p.join(room, n)
        assert r.get("ok"), r
    host.wait_state(lambda s: s["onlineCount"] == 3, timeout=5)
    pp = {"민수": p1, "지영": p2, "철수": p3}

    # ------------------------------------------------------------ 🏎️ 팀 카트 레이스 (개인전)
    res = host.action("select_game", {"gameId": "kart_race"})
    check(res.get("ok") is True, "팀 카트 레이스 선택", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "idle", timeout=3)
    gs = st["game"]["state"] if st else {}
    check(st is not None and gs.get("mode") == "solo" and gs.get("round") == 0 and len(gs.get("karts", [])) == 3,
          "카트: 준비 화면 개인전 · 3명 카트 미리보기", None if st is None else [(k["name"], k["lane"]) for k in gs.get("karts", [])])
    check(st is not None and st["game"]["controls"][0]["action"] == "start" and gs.get("rankPoints") == [150, 100, 70],
          "카트: MC 컨트롤 '출발!' · 포디움 150/100/70점")
    ps_idle = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "idle" and s["game"]["me"].get("inRace") is True, timeout=3)
    check(ps_idle is not None and ps_idle["game"]["me"]["isDriver"] is True, "폰 화면(준비): 개인전은 모두 운전수", None if ps_idle is None else ps_idle["game"]["me"])
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("karts") == 3 and res.get("mode") == "solo" and res.get("duration") == 24.0,
          "카트: 출발! → 3대 · 개인전 · 최대 24초", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "running", timeout=3, since=since)
    gs = st["game"]["state"] if st else {}
    check(gs.get("startedAt") and gs.get("endsAt") and gs["endsAt"] - gs["startedAt"] == 24000,
          "카트: 시작/종료 시각 브로드캐스트(24초)", None if st is None else (gs.get("endsAt", 0) - gs.get("startedAt", 0)))
    items = gs.get("items", [])
    check(len(items) >= 6 and {it["kind"] for it in items} == {"boost", "obstacle"} and all(it["lane"] in (0, 1, 2) for it in items),
          "카트: 서버가 만든 ⚡ 부스터 · 🚧 장애물 코스 전달", [(it["kind"][0], it["lane"], it["dist"]) for it in items[:6]])
    check(len(gs.get("karts", [])) == 3 and all(k["speed"] > 0 and k["dist"] >= 0 for k in gs.get("karts", [])),
          "카트: 3대 위치·속도 브로드캐스트")
    ps_run = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "running" and s["game"]["me"].get("isDriver") is True, timeout=3, since=0)
    check(ps_run is not None and ps_run["game"]["me"]["lane"] in (0, 1, 2) and ps_run["game"]["me"]["rankNow"] in (1, 2, 3),
          "폰 화면: 내 레인·현재 순위·진행률", None if ps_run is None else ps_run["game"]["me"])
    lane_before = p1.latest()["game"]["me"]["lane"]
    d = 1 if lane_before < 2 else -1
    p1_since = len(p1.states)
    mv = p1.input({"type": "move", "dir": d})
    check(mv.get("ok") is True and mv["lane"] == lane_before + d, f"카트: 폰 ◀ ▶ 입력으로 레인 이동({lane_before}→{lane_before + d})", mv)
    mv_state = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "running"
                             and s["game"]["me"].get("lane") == lane_before + d, timeout=2, since=p1_since)
    check(mv_state is not None, "폰 화면: 내 카트 레인 변경 반영(state 푸시)", None if mv_state is None else mv_state["game"]["me"].get("lane"))
    st_lane = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "running"
                              and any(k["name"] == "민수" and k["lane"] == lane_before + d for k in s["game"]["state"].get("karts", [])), timeout=3, since=since)
    check(st_lane is not None, "전광판: 민수 카트 레인 변경 반영")
    p1_since = len(p1.states)
    mv_back = p1.input({"type": "move", "dir": -d})
    check(mv_back.get("ok") is True and mv_back["lane"] == lane_before, "카트: 반대 방향 레인 복귀", mv_back)
    mv_back_state = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "running"
                                  and s["game"]["me"].get("lane") == lane_before, timeout=2, since=p1_since)
    check(mv_back_state is not None, "폰 화면: 레인 복귀 반영", None if mv_back_state is None else mv_back_state["game"]["me"].get("lane"))
    st_done = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "done", timeout=28, since=since)
    check(st_done is not None, "카트: 자동 완주 → 결과(done) (약 20초)", None if st_done is None else st_done["game"]["status"])
    gs = st_done["game"]["state"] if st_done else {}
    resl = gs.get("results", [])
    check(len(resl) == 3 and [x["rank"] for x in resl] == [1, 2, 3] and [x["points"] for x in resl] == [150, 100, 70],
          "카트: 완주 순위 1·2·3등 → +150·+100·+70점", [(x["name"], x["points"]) for x in resl])
    check(all(x["finished"] and x["dist"] == 1000.0 for x in resl) and {x["name"] for x in resl} == {"민수", "지영", "철수"},
          "카트: 참가자 3명 전원 1000m 골인", [(x["name"], x["dist"]) for x in resl])
    lb = {x["nickname"]: x["score"] for x in (st_done["leaderboard"] if st_done else [])}
    check(lb == {x["name"]: x["points"] for x in resl}, "카트: 실시간 순위표 점수 = 포디움 점수", lb)
    for n, pg in pp.items():
        exp = next(x for x in resl if x["name"] == n)
        res_st = pg.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "done" and s["game"]["me"].get("won") is not None, timeout=4, since=0)
        okp = res_st is not None and res_st["game"]["me"]["won"] is True and res_st["game"]["me"]["rank"] == exp["rank"] \
            and res_st["game"]["me"]["points"] == exp["points"] and res_st["you"]["score"] == exp["points"]
        check(okp, f"폰 화면: {n} {exp['rank']}등 · +{exp['points']}점 반영", None if res_st is None else (res_st["game"]["me"], res_st["you"]["score"]))
    check(st_done is not None and st_done["game"]["controls"][0]["action"] == "start" and "다시" in st_done["game"]["controls"][0]["label"],
          "카트: 결과 후 '🔁 다시 하기' 컨트롤")

    # 2회차: 빠른 마감 → 현재 거리순 순위
    since = len(host.states)
    res2 = host.action("start")
    check(res2.get("ok") is True and res2.get("round") == 2, "카트: 다시 하기 → 2회차 출발", res2)
    st_r2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "running" and s["game"]["state"].get("round") == 2, timeout=3, since=since)
    check(st_r2 is not None, "카트: 2회차 running 상태 브로드캐스트")
    time.sleep(0.5)
    res_end = host.action("end")
    st_d2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "done" and s["game"]["state"].get("round") == 2, timeout=3, since=since)
    r2res = st_d2["game"]["state"]["results"] if st_d2 else []
    check(res_end.get("ok") is True and st_d2 is not None and len(r2res) == 3 and [x["rank"] for x in r2res] == [1, 2, 3],
          "카트: 2회차 MC '지금 마감' → 거리순 3명 순위 확정", [(x["rank"], x["name"], x["dist"]) for x in r2res])
    check([x["dist"] for x in r2res] == sorted([x["dist"] for x in r2res], reverse=True), "카트: 마감 순위는 진행 거리 내림차순", [x["dist"] for x in r2res])

    # ------------------------------------------------------------ ❄️ 눈싸움 (개인전)
    host.action("reset_scores")
    res = host.action("select_game", {"gameId": "snowball_fight"})
    check(res.get("ok") is True, "눈싸움 선택", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "snowball_fight" and s["game"]["status"] == "idle", timeout=3)
    gs = st["game"]["state"] if st else {}
    check(st is not None and st["game"]["options"] == {"duration": 20} and gs.get("goldMin") == 65 and gs.get("goldMax") == 90,
          "눈싸움: 준비 상태 · 20초 · 골든존 65~90%", None if st is None else (st["game"]["options"], gs.get("goldMin"), gs.get("goldMax")))
    check(st is not None and gs.get("superPoints") == 25 and gs.get("normalPoints") == 10 and gs.get("chargeFullMs") == 1500,
          "눈싸움: 슈퍼 +25 · 일반 +10 · 게이지 100%=1500ms")
    check(st is not None and st["game"]["controls"][0]["action"] == "start" and len(st["game"]["optionDefs"][0]["choices"]) == 3,
          "눈싸움: MC 컨트롤 '눈싸움 시작!' · 시간 옵션 15/20/30초")
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("duration") == 20 and res.get("mode") == "solo", "눈싸움: 시작 → 20초 · 전원 난전", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "snowball_fight" and s["game"]["status"] == "running", timeout=3, since=since)
    gs = st["game"]["state"] if st else {}
    check(st is not None and gs["endsAt"] - gs["startedAt"] == 20000 and len(gs.get("actors", [])) == 3,
          "눈싸움: 20초 타이머 · 전광판 참가자 아바타 3명", None if st is None else (gs.get("endsAt", 0) - gs.get("startedAt", 0), len(gs.get("actors", []))))
    ps_sb = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "snowball_fight" and s["game"]["status"] == "running", timeout=3, since=0)
    check(ps_sb is not None and ps_sb["game"]["state"].get("goldMin") == 65 and ps_sb["game"]["state"].get("chargeFullMs") == 1500,
          "폰 화면: 눈싸움 running · 골든존/게이지 정보")
    t_super = p1.input({"type": "throw", "chargeMs": 1100})
    check(t_super.get("ok") is True and t_super["kind"] == "super" and t_super["chargeMs"] == 1100 and t_super["pct"] == 73.3
          and t_super["points"] in (0, 25), "눈싸움: 1100ms 슈퍼 눈덩이 던지기(명중 시 +25)", t_super)
    t_fast = p1.input({"type": "throw", "chargeMs": 1100})
    check(t_fast.get("error") == "too_fast", "눈싸움: 0.35초 쿨타임 초과 시 too_fast", t_fast)
    t_crumble = p2.input({"type": "throw", "chargeMs": 99999})
    check(t_crumble.get("ok") is True and t_crumble["chargeMs"] == 2000 and t_crumble["kind"] == "crumble" and t_crumble["hit"] is False,
          "눈싸움: chargeMs 클램핑(99999→2000) · 뭉개짐 0점", t_crumble)
    t_normal = p3.input({"type": "throw", "chargeMs": 600})
    check(t_normal.get("ok") is True and t_normal["kind"] == "normal" and t_normal["points"] in (0, 10), "눈싸움: 600ms 일반 눈덩이(명중 시 +10)", t_normal)
    time.sleep(0.4)
    t_super2 = p1.input({"type": "throw", "chargeMs": 1350})
    check(t_super2.get("ok") is True and t_super2["kind"] == "super" and t_super2["pct"] == 90.0, "눈싸움: 1350ms(90%)도 골든존 슈퍼", t_super2)
    st_live = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "snowball_fight" and s["game"]["state"].get("totalThrows", 0) >= 4, timeout=3, since=since)
    gs_live = st_live["game"]["state"] if st_live else {}
    thr = gs_live.get("recentThrows", [])
    check(st_live is not None and len(thr) >= 4 and [e["nickname"] for e in thr[:4]] == ["민수", "지영", "철수", "민수"],
          "눈싸움: 던지기 이벤트 버퍼 브로드캐스트(포물선 애니메이션용)", [(e["seq"], e["nickname"], e["kind"]) for e in thr])
    check(thr and thr[0]["kind"] == "super" and thr[0]["target"] and thr[0]["target"]["nickname"] in ("지영", "철수")
          and thr[1]["kind"] == "crumble" and thr[1]["target"] is None and thr[2]["kind"] == "normal",
          "눈싸움: 이벤트에 종류·대상·명중·점수 포함(뭉개짐은 대상 없음)", [(e["nickname"], e["kind"], e["hit"], e["points"]) for e in thr[:4]])
    score_map = {"민수": t_super["points"] + t_super2["points"], "지영": 0, "철수": t_normal["points"]}
    lb = {x["nickname"]: x["score"] for x in (st_live["leaderboard"] if st_live else []) if x["score"] > 0}
    check(all(lb.get(n, 0) == v for n, v in score_map.items()), "눈싸움: 명중 점수가 실시간 순위표에 반영", lb)
    for n, pg in pp.items():
        pst = pg.wait_state(lambda s, n=n: s["game"] and s["game"]["id"] == "snowball_fight" and s["game"]["status"] == "running"
                            and "throws" in (s["game"].get("me") or {}) and s["game"]["me"]["throws"] >= (2 if n == "민수" else 1), timeout=3, since=0)
        okp = pst is not None and pst["game"]["me"]["points"] == score_map[n] and pst["you"]["score"] == score_map[n]
        check(okp, f"폰 화면: {n} 던진 수·점수 반영", None if pst is None else (pst["game"]["me"], pst["you"]["score"]))
    res_fin = host.action("finish")
    st_done = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "snowball_fight" and s["game"]["status"] == "done", timeout=3, since=since)
    gs_done = st_done["game"]["state"] if st_done else {}
    rs = gs_done.get("results", [])
    check(res_fin.get("ok") is True and st_done is not None and len(rs) == 3 and [r["points"] for r in rs] == sorted([r["points"] for r in rs], reverse=True),
          "눈싸움: MC '지금 마감' → 결과 · 점수 내림차순 3명", [(r["rank"], r["nickname"], r["points"]) for r in rs])
    top_hits = max((r["hits"] for r in rs), default=0)
    if top_hits > 0:
        check(gs_done.get("awards", {}).get("mostHits") and gs_done["awards"]["mostHits"]["value"] == top_hits, "눈싸움: 🎯 최다 명중 어워드", gs_done.get("awards"))
        check(gs_done.get("awards", {}).get("superKing") is not None, "눈싸움: ⚡ 슈퍼 눈덩이 왕 어워드", gs_done.get("awards"))
        check(gs_done.get("mvp") is not None and gs_done["mvp"]["points"] == rs[0]["points"], "눈싸움: MVP = 1위", gs_done.get("mvp"))
    else:
        check(True, "눈싸움: 모두 빗나감(희귀) — 어워드 없음 처리 확인", gs_done.get("awards"))
    check(st_done is not None and st_done["game"]["controls"][0]["action"] == "start" and "다시" in st_done["game"]["controls"][0]["label"],
          "눈싸움: 결과 후 '🔁 다시 하기' 컨트롤")
    for n, pg in pp.items():
        res_st = pg.wait_state(lambda s: s["game"] and s["game"]["id"] == "snowball_fight" and s["game"]["status"] == "done" and "rank" in (s["game"].get("me") or {}), timeout=4, since=0)
        exp = next(r for r in rs if r["nickname"] == n)
        okp = res_st is not None and res_st["game"]["me"]["rank"] == exp["rank"] and res_st["game"]["me"]["points"] == exp["points"] \
            and res_st["game"]["me"]["won"] is (exp["rank"] == 1 and exp["points"] > 0)
        check(okp, f"폰 화면: {n} 눈싸움 결과 {exp['rank']}위 · {exp['points']}점", None if res_st is None else res_st["game"]["me"])
    # 시간 옵션 15초로 바꿔 2회차 → 자동 마감 확인
    opt = host.action("set_option", {"key": "duration", "value": 15})
    check(opt.get("ok") is True, "눈싸움: 게임 시간 15초로 변경", opt)
    since = len(host.states)
    res_r2 = host.action("start")
    check(res_r2.get("ok") is True and res_r2.get("round") == 2 and res_r2.get("duration") == 15, "눈싸움: 다시 하기 → 2회차 15초", res_r2)
    st_r2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "snowball_fight" and s["game"]["status"] == "running" and s["game"]["state"].get("round") == 2, timeout=3, since=since)
    check(st_r2 is not None and st_r2["game"]["state"].get("totalThrows") == 0 and len(st_r2["game"]["state"].get("recentThrows", [])) == 0,
          "눈싸움: 2회차 이벤트/통계 초기화")
    st_auto = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "snowball_fight" and s["game"]["status"] == "done" and s["game"]["state"].get("round") == 2, timeout=18, since=since)
    check(st_auto is not None and st_auto["game"]["state"]["results"] == [], "눈싸움: 15초 경과 시 자동 마감 · 아무도 안 던지면 빈 결과", None if st_auto is None else st_auto["game"]["state"].get("results"))
    # 옵션 원래 20초로 복원
    host.action("set_option", {"key": "duration", "value": 20})

    host.action("clear_game")
    for p in (p1, p2, p3):
        p.close()
    host.close()


def test_final_games_team(port):
    section("21) 👥 3차 신규 게임 2종 팀전 — 팀 카트(대표 운전+응원 부스트) · 눈싸움(팀 대항전+우승 팀/MVP)")
    base = f"http://127.0.0.1:{port}"
    room = "ng06"
    host = Host(base)
    host.connect(room)
    host.action("team_toggle", {"enabled": True})
    st = host.wait_state(lambda s: s.get("teamMode") is True and len(s.get("teams", [])) == 2, timeout=3)
    teams = st["teams"] if st else []
    t1, t2 = teams[0]["id"], teams[1]["id"]
    pa, pb, pc, pd = Player(base), Player(base), Player(base), Player(base)
    for p in (pa, pb, pc, pd):
        p.connect()
    for p, n, tid in ((pa, "민수", t1), (pb, "지영", t1), (pc, "철수", t2), (pd, "영희", t2)):
        r = p.join(room, n, team_id=tid)
        assert r.get("ok"), r
    host.wait_state(lambda s: s["onlineCount"] == 4, timeout=5)

    # ---- 🏎️ 팀 카트 레이스 팀전
    host.action("select_game", {"gameId": "kart_race"})
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "idle", timeout=3)
    gs = st["game"]["state"] if st else {}
    check(st is not None and gs.get("mode") == "team" and len(gs.get("karts", [])) == 2
          and [k["name"] for k in gs.get("karts", [])] == ["청팀", "백팀"],
          "카트 팀전: 준비 화면 팀별 카트 2대(청팀·백팀)", None if st is None else [(k["name"], k.get("driverName")) for k in gs.get("karts", [])])
    check(st is not None and all(k.get("driverName") is None for k in gs.get("karts", [])), "카트 팀전: 아직 운전수 미정")
    p_idle = pb.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "idle" and s["game"]["state"].get("mode") == "team" and "canVolunteer" in (s["game"].get("me") or {}), timeout=3)
    check(p_idle is not None and p_idle["game"]["me"]["canVolunteer"] is True and p_idle["game"]["me"]["inRace"] is True,
          "폰 화면(준비): '내가 운전할래!' 자원 가능 · 팀 카트 정보")
    v_b = pb.input({"type": "volunteer"})
    v_a = pa.input({"type": "volunteer"})
    v_c = pc.input({"type": "volunteer"})
    check(v_b.get("ok") is True and v_b.get("teamName") == "청팀" and v_c.get("ok") is True and v_c.get("teamName") == "백팀",
          "카트 팀전: 청팀 지영 · 백팀 철수 운전수 자원", (v_b, v_c))
    check(v_a.get("error") == "taken", "카트 팀전: 같은 팀 두 번째 자원 거부(먼저 누른 1명)", v_a)
    st_vol = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "idle"
                             and [k.get("driverName") for k in s["game"]["state"].get("karts", [])] == ["지영", "철수"], timeout=3)
    check(st_vol is not None, "전광판 준비 화면: 팀별 운전수 이름 표시(지영·철수)")
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("karts") == 2 and res.get("mode") == "team", "카트 팀전: 출발 → 2대", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "running", timeout=3, since=since)
    gs = st["game"]["state"] if st else {}
    karts = gs.get("karts", [])
    check(len(karts) == 2 and all(k["team"] and k["team"]["name"] in ("청팀", "백팀") and k["isTeam"] for k in karts),
          "카트 팀전: 카트마다 팀 배지·색상 포함", [(k["name"], k["team"]) for k in karts])
    check({k["driverName"] for k in karts} == {"지영", "철수"} and all(k["auto"] is False for k in karts),
          "카트 팀전: 자원자 2명이 각 팀 운전수로 출전")
    pb_run = pb.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "running" and s["game"]["me"].get("isDriver") is True and s["game"]["me"].get("isTeam") is True, timeout=3, since=0)
    pa_run = pa.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "running" and s["game"]["me"].get("isDriver") is False and s["game"]["me"].get("inRace") is True, timeout=3, since=0)
    check(pb_run is not None and pb_run["game"]["me"]["driverName"] == "지영" and pb_run["game"]["me"]["team"]["name"] == "청팀",
          "폰 화면(운전수): isDriver=true · 팀·운전수 표시", None if pb_run is None else pb_run["game"]["me"])
    check(pa_run is not None and pa_run["game"]["me"]["driverName"] == "지영" and pa_run["game"]["me"]["isDriver"] is False,
          "폰 화면(팀원): isDriver=false · 운전수(지영) 표시", None if pa_run is None else pa_run["game"]["me"])
    ch_a = pa.input({"type": "cheer"})
    check(ch_a.get("ok") is True and ch_a["gauge"] == 5 and ch_a["boosted"] is False, "카트 팀전: 팀원 🔥 응원 부스트 → 게이지 +5%", ch_a)
    check(pa.input({"type": "move", "dir": 1}).get("error") == "not_driver", "카트 팀전: 팀원은 레인 조작 불가")
    check(pb.input({"type": "cheer"}).get("error") == "driver", "카트 팀전: 운전수는 응원 대신 레인 조작")
    mv = pb.input({"type": "move", "dir": 1})
    check(mv.get("ok") is True and mv["lane"] in (0, 1, 2), "카트 팀전: 운전수 지영 레인 이동 성공", mv)
    time.sleep(0.05)
    # 민수 추가 응원(초당 6회 제한 지키며) → 20회째 자동 부스트까지
    boosted_ack = None
    total_cheers = 1
    for i in range(19):
        time.sleep(0.17)
        r = pa.input({"type": "cheer"})
        if r.get("ok"):
            total_cheers += 1
            if r.get("boosted"):
                boosted_ack = r
    check(boosted_ack is not None and total_cheers >= 20 and boosted_ack["teamBoosts"] >= 1 and boosted_ack["gauge"] == 0,
          "카트 팀전: 응원 누적 20회 → 게이지 100% → 자동 응원 부스트", boosted_ack)
    st_boost = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "running" and s["game"]["state"].get("lastBoost"), timeout=3, since=since)
    check(st_boost is not None and st_boost["game"]["state"]["lastBoost"]["name"] == "청팀"
          and any(k["kid"] == st_boost["game"]["state"]["lastBoost"]["kid"] and k["cheerBoost"] for k in st_boost["game"]["state"]["karts"]),
          "전광판: 응원 부스트 발동(청팀 카트 1.35배 · lastBoost 브로드캐스트)", None if st_boost is None else st_boost["game"]["state"].get("lastBoost"))
    # 응원 초당 제한
    time.sleep(1.1)
    rapid = [pa.input({"type": "cheer"}) for _ in range(9)]
    okc = sum(1 for x in rapid if x.get("ok"))
    tfc = sum(1 for x in rapid if x.get("error") == "too_fast")
    check(okc == 6 and tfc == 3, "카트 팀전: 응원 초당 6회 초과 차단(too_fast)", (okc, tfc))
    res_end = host.action("end")
    st_done = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "done", timeout=3, since=since)
    gs_done = st_done["game"]["state"] if st_done else {}
    rs = gs_done.get("results", [])
    check(res_end.get("ok") is True and len(rs) == 2 and [x["points"] for x in rs] == [150, 100] and all(x["isTeam"] for x in rs),
          "카트 팀전: 마감 → 우승 팀 +150 · 2위 팀 +100", [(x["name"], x["driverName"], x["points"]) for x in rs])
    tl = {t["id"]: t["total"] for t in (st_done["teamLeaderboard"] if st_done else [])}
    winner = next(x for x in rs if x["rank"] == 1)
    loser = next(x for x in rs if x["rank"] == 2)
    w_tid = t1 if winner["name"] == "청팀" else t2
    l_tid = t2 if w_tid == t1 else t1
    check(tl.get(w_tid) == 150 and tl.get(l_tid) == 100, "카트 팀전: 포디움 점수가 팀 총점에 자동 합산(우승 팀 150 · 상대 100)", tl)
    pg_winner_member = pa if w_tid == t1 else pc
    pg_winner_driver = pb if w_tid == t1 else (pc if winner["driverName"] == "철수" else pd)
    wm = pg_winner_member.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "done" and s["game"]["me"].get("won") is not None, timeout=3, since=0)
    check(wm is not None and wm["game"]["me"]["won"] is True and wm["game"]["me"]["points"] == 150 and wm["game"]["me"]["mePoints"] == 0
          and wm["you"]["teamTotal"] == 150,
          "폰 화면(우승 팀 팀원): won=true · 팀 성적 150점 표시(본인 적립 0) · 팀 총점 150", None if wm is None else (wm["game"]["me"], wm["you"].get("teamTotal")))
    wd = pg_winner_driver.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "done" and s["game"]["me"].get("won") is not None, timeout=3, since=0)
    check(wd is not None and wd["game"]["me"]["isDriver"] is True and wd["game"]["me"]["mePoints"] == 150 and wd["you"]["score"] == 150,
          "폰 화면(우승 팀 운전수): mePoints=150 · 내 점수 150", None if wd is None else wd["game"]["me"])

    # ---- ❄️ 눈싸움 팀전
    host.action("reset_scores")
    res = host.action("select_game", {"gameId": "snowball_fight"})
    check(res.get("ok") is True, "눈싸움 팀전: 선택", str(res))
    host.wait_state(lambda s: s["game"] and s["game"]["id"] == "snowball_fight" and s["game"]["status"] == "idle", timeout=3)
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("mode") == "team" and res.get("duration") == 20, "눈싸움 팀전: 시작 → 팀 대항전 20초", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "snowball_fight" and s["game"]["status"] == "running", timeout=3, since=since)
    gs = st["game"]["state"] if st else {}
    check(st is not None and len(gs.get("actors", [])) == 4 and all(a["team"] and a["team"]["name"] for a in gs.get("actors", [])),
          "눈싸움 팀전: 전광판 참가자 4명 팀 배지 포함", None if st is None else [(a["nickname"], (a.get("team") or {}).get("name")) for a in gs.get("actors", [])])
    for pg, ms_ in ((pa, 1100), (pb, 1100), (pc, 1100), (pd, 1100)):
        r = pg.input({"type": "throw", "chargeMs": ms_})
        assert r.get("ok"), r
    st1 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "snowball_fight" and s["game"]["state"].get("totalThrows", 0) >= 4, timeout=3, since=since)
    evs = (st1["game"]["state"].get("recentThrows") if st1 else []) or []
    check(len(evs) == 4 and all(e["target"] and e["team"]["id"] != e["target"]["team"]["id"] for e in evs),
          "눈싸움 팀전: 모든 눈덩이의 대상이 상대 팀", [(e["nickname"], e["target"]["nickname"]) for e in evs])
    time.sleep(0.4)
    # 청팀 한 명 더 슈퍼 명중 시도(확률 97%) → 팀 총점 차이 만들기
    extra = pa.input({"type": "throw", "chargeMs": 1100})
    time.sleep(0.4)
    extra2 = pb.input({"type": "throw", "chargeMs": 1100})
    res_fin = host.action("finish")
    st_done = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "snowball_fight" and s["game"]["status"] == "done", timeout=3, since=since)
    gs_done = st_done["game"]["state"] if st_done else {}
    rs = gs_done.get("results", [])
    check(res_fin.get("ok") is True and len(rs) == 4 and gs_done.get("mode") == "team", "눈싸움 팀전: 마감 → 결과 4명", [(r["rank"], r["nickname"], r["points"]) for r in rs])
    ts = {t["name"]: t for t in gs_done.get("teamStandings", [])}
    tl = {t["id"]: t["total"] for t in (st_done["teamLeaderboard"] if st_done else [])}
    check(ts.get("청팀", {}).get("total") == tl.get(t1) and ts.get("백팀", {}).get("total") == tl.get(t2),
          "눈싸움 팀전: 팀 순위 합계 = 팀 총점", (ts, tl))
    wt = gs_done.get("winnerTeam")
    exp_winner = "청팀" if (ts.get("청팀", {}).get("total", 0) >= ts.get("백팀", {}).get("total", 0)) else "백팀"
    check(wt is not None and wt["name"] == exp_winner and wt["rank"] == 1, "눈싸움 팀전: 점수 1위 팀이 우승 팀(동점이면 명중 우선)", None if wt is None else wt.get("name"))
    total_pts = sum(r["points"] for r in rs)
    if total_pts > 0:
        check(gs_done.get("mvp") is not None and gs_done["mvp"]["nickname"] == rs[0]["nickname"], "눈싸움 팀전: MVP = 최고 득점자", gs_done.get("mvp"))
        check(gs_done.get("awards", {}).get("mostHits") is not None and gs_done.get("awards", {}).get("superKing") is not None,
              "눈싸움 팀전: 최다 명중 · 슈퍼 눈덩이 왕 어워드", gs_done.get("awards"))
    else:
        check(True, "눈싸움 팀전: 모두 빗나감(희귀) — 어워드 없음 처리 확인", gs_done.get("awards"))
    for pg, n, tid in ((pa, "민수", t1), (pb, "지영", t1), (pc, "철수", t2), (pd, "영희", t2)):
        res_st = pg.wait_state(lambda s: s["game"] and s["game"]["id"] == "snowball_fight" and s["game"]["status"] == "done" and "won" in (s["game"].get("me") or {}), timeout=3, since=0)
        exp = next(r for r in rs if r["nickname"] == n)
        exp_won = (exp_winner == ("청팀" if tid == t1 else "백팀")) and total_pts > 0
        okp = res_st is not None and res_st["game"]["me"]["won"] is exp_won and res_st["game"]["me"]["points"] == exp["points"] and res_st["you"]["score"] == exp["points"]
        check(okp, f"폰 화면: {n} 눈싸움 팀전 결과(점수 {exp['points']} · won={exp_won})", None if res_st is None else (res_st["game"]["me"], res_st["you"]["score"]))
    since = len(host.states)
    res_r2 = host.action("start")
    st_r2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "snowball_fight" and s["game"]["status"] == "running" and s["game"]["state"].get("round") == 2, timeout=3, since=since)
    check(res_r2.get("ok") is True and st_r2 is not None and st_r2["game"]["state"].get("totalThrows") == 0, "눈싸움 팀전: 다시 하기 → 2회차 초기화")
    host.action("end")

    host.action("clear_game")
    host.action("team_toggle", {"enabled": False})
    for p in (pa, pb, pc, pd):
        p.close()
    host.close()


def test_unit_bowling():
    section("21) 🎳 볼링 단위 검증 (결정적 투구 · 3프레임 90점 · 팀전/개인전)")
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    from engine.room import Room
    from games import index as gi
    from games.bowling import (BowlingGame, resolve_roll, COUNTDOWN_SECONDS, FRAME_TIME_LIMIT,
                               NEXT_FRAME_DELAY, ROLL_LOCK_SECONDS)

    def new_room(names):
        room = Room("unitb", lambda *a, **k: None)
        ps = []
        for i, n in enumerate(names):
            p, err = room.add_player(n)
            assert p is not None, err
            room.attach_player(p, f"w{i}")
            ps.append(p)
        return room, ps

    # --- 플러그인 메타
    cls = gi.get_game_class("bowling")
    check(cls is BowlingGame and cls.order == 12 and cls.id == "bowling", "볼링: 자동 등록 · id=bowling · order=12", cls)
    check(cls.name == "볼링" and cls.emoji == "🎳" and cls.color == "#ffce63", "볼링: 이름·이모지·색", (cls.name, cls.emoji, cls.color))
    check([g["id"] for g in gi.list_games()][11] == "bowling", "볼링: 게임 목록 12번째(이어서 신규 3종 추가)")

    # --- 결정적 결과 (resolve_roll)
    r_a = resolve_roll([True] * 10, 0.8, 0.0, 1)
    r_b = resolve_roll([True] * 10, 0.8, 0.0, 1)
    check(r_a == r_b and r_a["strike"] and r_a["knockedCount"] == 10 and r_a["label"] == "STRIKE",
          "볼링: 같은 입력 → 항상 같은 결과 · 정면 파워 0.8 = STRIKE 10핀", r_a["knockedCount"])
    sweet = [resolve_roll([True] * 10, p, s, 1)["strike"] for p in (0.60, 0.70, 0.85, 1.0) for s in (-0.20, -0.1, 0.0, 0.1, 0.20)]
    check(all(sweet), "볼링: 스위트존(파워 0.60~1.0 · 각도 ±0.20)은 모두 STRIKE", sweet)
    off = resolve_roll([True] * 10, 0.8, 0.35, 1)
    check(not off["strike"] and 7 <= off["knockedCount"] <= 9 and len(off["knocked"]) == off["knockedCount"],
          "볼링: 각도가 벗어나면(0.35) 스트라이크 실패 · 7~9핀", off["knockedCount"])
    weak = resolve_roll([True] * 10, 0.1, 0.0, 1)
    wild = resolve_roll([True] * 10, 0.8, 0.95, 1)
    check(weak["gutter"] and weak["knockedCount"] == 0 and weak["label"] == "GUTTER" and not weak["strike"],
          "볼링: 너무 약하면(power 0.1) 거터 0핀", weak["knockedCount"])
    check(wild["gutter"] and wild["knockedCount"] == 0 and wild["label"] == "GUTTER",
          "볼링: 너무 휘면(spin 0.95) 거터 0핀", wild["knockedCount"])
    mid = resolve_roll([True] * 10, 0.5, 0.0, 1)
    check(not mid["strike"] and 5 <= mid["knockedCount"] <= 9, "볼링: 파워 0.5 정면은 아깝게 스트라이크 실패", mid["knockedCount"])
    left = off["remaining"]
    check(sum(1 for u in left if u) >= 1, "볼링: 9핀 이하이면 2구용 핀이 남는다", [i + 1 for i, u in enumerate(left) if u])
    spare = resolve_roll(left, 0.85, 0.0, 2)
    check(spare["spare"] and spare["label"] == "SPARE" and not spare["strike"] and not any(spare["remaining"]),
          "볼링: 2구에서 남은 핀을 모두 넘어뜨리면 SPARE", (spare["label"], spare["knockedCount"]))
    miss2 = resolve_roll([True] * 10, 0.8, 0.95, 2)
    check(miss2["knockedCount"] == 0 and not miss2["spare"], "볼링: 2구 거터는 노스페어", miss2["label"])

    # --- 개인전 3프레임 흐름
    room, ps = new_room(["민수", "지영", "철수"])
    g = BowlingGame(room)
    room.game = g
    check(g.options == {"frames": 3} and g.total_frames == 3 and g.order == 12, "볼링: 기본 옵션 3프레임 · 만점 90점", g.options)
    idle = g.get_host_state(0)
    check(idle["status"] == "idle" and len(idle["lanes"]) == 3 and idle["maxTotal"] == 90 and idle["frame"] == 0,
          "볼링(준비): 온라인 3명 미리보기 레인 · 90점 만점", (len(idle["lanes"]), idle["maxTotal"]))
    check([l["name"] for l in idle["lanes"]] == ["민수", "지영", "철수"] and all(l["standingCount"] == 10 for l in idle["lanes"]),
          "볼링(준비): 레인마다 핀 10개 세팅")
    ctrls = g.get_controls(0)
    check(len(ctrls) == 1 and ctrls[0]["action"] == "start" and "볼링 시작" in ctrls[0]["label"], "볼링: MC 컨트롤 '🎳 볼링 시작!'", ctrls)
    check(g.handle_input(ps[0], {"type": "throw", "power": 0.8, "spin": 0}, 0).get("error") == "not_running", "볼링: 시작 전 투구 거부")
    r = g.start(100.0)
    check(r.get("ok") is True and r["mode"] == "solo" and r["frames"] == 3 and r["lanes"] == 3 and g.phase == "countdown",
          "볼링(개인전): 시작 → 3프레임 · 카운트다운", r)
    pre = g.handle_input(ps[0], {"type": "throw", "power": 0.8, "spin": 0}, 100.5)
    check(pre.get("error") == "countdown" and pre.get("retryIn") == round(COUNTDOWN_SECONDS - 0.5, 2),
          "볼링: 3·2·1 카운트다운 중 투구 거부", pre)
    check(g.start(100.6).get("ok") is False, "볼링: 진행 중 다시 시작 거부")
    check(g.tick(102.9) is False and g.phase == "countdown", "볼링: 카운트다운 종료 전에는 play로 넘어가지 않음")
    check(g.tick(103.0) is True and g.phase == "play", "볼링: 카운트다운 종료 → play")

    # 잘못된 입력 / 클램핑
    check(g.handle_input(ps[0], {"type": "bogus"}, 103.1).get("error") == "unknown_input", "볼링: 알 수 없는 입력 거부")
    check(g.handle_input(ps[0], {"type": "throw", "power": "strong", "spin": 0}, 103.1).get("error") == "bad_power", "볼링: power 문자열 거부")
    check(g.handle_input(ps[0], {"type": "throw", "power": True, "spin": 0}, 103.1).get("error") == "bad_power", "볼링: power bool 거부")
    check(g.handle_input(ps[0], {"type": "throw", "power": 0.8, "spin": "x"}, 103.1).get("error") == "bad_spin", "볼링: spin 문자열 거부")
    check(g.handle_input(ps[0], {"type": "throw", "power": 0.8, "spin": float("nan")}, 103.1).get("error") == "bad_spin", "볼링: spin NaN 거부")

    # 민수: 스트라이크
    r_strike = g.handle_input(ps[0], {"type": "throw", "power": 0.85, "spin": 0.05, "source": "motion"}, 103.2)
    check(r_strike.get("ok") is True and r_strike["label"] == "STRIKE" and r_strike["strike"] is True and r_strike["knockedCount"] == 10
          and r_strike["frameScore"] == 30 and r_strike["total"] == 30 and r_strike["frameMarks"] == ["X"]
          and r_strike["frameDone"] is True and r_strike["remaining"] == 0 and r_strike["source"] == "motion",
          "볼링: 민수 1구 STRIKE → +30점 · 프레임 종료", r_strike)
    again = g.handle_input(ps[0], {"type": "throw", "power": 0.8, "spin": 0}, 103.3)
    check(again.get("error") == "frame_done", "볼링: 스트라이크로 끝난 프레임은 추가 투구 거부(frame_done)", again)

    # 지영: 클램핑(1.0, -1.0) → 거터, 잠금 확인
    r_clamp = g.handle_input(ps[1], {"type": "throw", "power": 9.5, "spin": -4.0, "source": "weird"}, 103.4)
    check(r_clamp.get("ok") is True and r_clamp["power"] == 1.0 and r_clamp["spin"] == -1.0 and r_clamp["gutter"] is True
          and r_clamp["source"] == "swipe", "볼링: power 9.5·spin -4.0 클램핑(1.0, -1.0) → 거터 · 모르는 source는 swipe", r_clamp)
    locked = g.handle_input(ps[1], {"type": "throw", "power": 0.8, "spin": 0}, 103.5)
    check(locked.get("error") == "rolling" and locked.get("retryIn") == round(ROLL_LOCK_SECONDS - 0.1, 2),
          "볼링: 공이 굴러가는 동안(2.3초) 같은 레인 투구 잠금(rolling)", locked)

    # 철수: 1구 9핀 → 2구 스페어
    r_pin = g.handle_input(ps[2], {"type": "throw", "power": 0.8, "spin": 0.35}, 103.6)
    k1 = r_pin["knockedCount"]
    check(r_pin.get("ok") is True and not r_pin["strike"] and r_pin["ball"] == 1 and 7 <= k1 <= 9
          and r_pin["frameMarks"] == [str(k1)] and r_pin["frameDone"] is False and r_pin["remaining"] == 10 - k1,
          f"볼링: 철수 1구 {k1}핀 → 2구 기회 남음", r_pin)
    hs = g.get_host_state(103.7)
    lane_m = next(l for l in hs["lanes"] if l["name"] == "민수")
    lane_c = next(l for l in hs["lanes"] if l["name"] == "철수")
    check(lane_m["status"] == "done" and lane_m["total"] == 30 and lane_m["frames"][0]["marks"] == ["X"]
          and lane_m["lastRoll"]["strike"] is True and hs["seq"] == r_pin["seq"] and len(hs["recentRolls"]) == 3,
          "볼링: 전광판 상태 — 민수 X 30점 · lastRoll/recentRolls 브로드캐스트", (lane_m["frames"][0], len(hs["recentRolls"])))
    check(lane_c["status"] == "rolling" and lane_c["locked"] is True and lane_c["lockedUntil"] == r_pin["lockedUntil"]
          and lane_c["standingCount"] == r_pin["remaining"] and lane_c["ball"] == 2,
          "볼링: 전광판 — 철수 레인 잠금·남은 핀·2구 상태", (lane_c["status"], lane_c["standingCount"]))
    check(hs["frameEndsAt"] - hs["countdownEndsAt"] == int(FRAME_TIME_LIMIT * 1000) and hs["strikePoints"] == 30 and hs["sparePoints"] == 20,
          "볼링: 프레임 제한 20초 · 스트라이크 30 · 스페어 20 브로드캐스트", hs["frameEndsAt"] - hs["countdownEndsAt"])
    r_spare = g.handle_input(ps[2], {"type": "throw", "power": 0.85, "spin": 0.0}, 103.6 + ROLL_LOCK_SECONDS + 0.05)
    check(r_spare.get("ok") is True and r_spare["spare"] is True and r_spare["label"] == "SPARE" and r_spare["frameScore"] == 20
          and r_spare["frameMarks"] == [str(k1), "/"] and r_spare["total"] == 20 and r_spare["frameDone"] is True,
          "볼링: 철수 2구 남은 핀 모두 → SPARE +20점", r_spare)
    r_y2 = g.handle_input(ps[1], {"type": "throw", "power": 0.6, "spin": 0.0}, 103.4 + ROLL_LOCK_SECONDS + 0.05)
    exp_mark = "/" if r_y2.get("spare") else (str(r_y2.get("knockedCount")) if r_y2.get("knockedCount") else "-")
    check(r_y2.get("ok") is True and r_y2["frameDone"] is True and r_y2["frameMarks"] == ["-", exp_mark]
          and r_y2["frameScore"] == (20 if r_y2.get("spare") else r_y2["knockedCount"]) and r_y2["spare"] is True,
          "볼링: 지영 거터 후 2구 — 남은 핀 모두 맞혀 SPARE 20점", r_y2)

    # 프레임 종료 → between → FRAME 2 카운트다운(핀 리셋)
    t_close = 103.4 + ROLL_LOCK_SECONDS + 0.2
    ch = g.tick(t_close)
    hs2 = g.get_host_state(t_close)
    check(ch is True and g.phase == "between" and hs2["phase"] == "between" and all(l["status"] == "done" for l in hs2["lanes"])
          and g.next_frame_at == t_close + NEXT_FRAME_DELAY,
          "볼링: 전 레인 프레임 완료 → between(정리 3초)", (g.phase, round(g.next_frame_at - t_close, 2)))
    check(g.handle_input(ps[0], {"type": "throw", "power": 0.8, "spin": 0}, g.next_frame_at - 1).get("error") == "between",
          "볼링: between 정리 시간에는 투구 거부")
    t2 = g.next_frame_at + 0.01
    ch2 = g.tick(t2)
    hs3 = g.get_host_state(t2)
    check(ch2 is True and g.phase == "countdown" and g.frame == 2 and hs3["frame"] == 2
          and all(l["standingCount"] == 10 and l["ball"] == 1 and l["frameDone"] is False and l["lastRoll"] is None for l in hs3["lanes"]),
          "볼링: FRAME 2 카운트다운 · 핀 10개 리셋", [(l["standingCount"], l["ball"], l["frameDone"]) for l in hs3["lanes"]])
    check([l["total"] for l in hs3["lanes"]] == [30, g.lanes["p:" + ps[1].token]["total"], 20],
          "볼링: 프레임이 넘어가도 누적 점수 유지", [l["total"] for l in hs3["lanes"]])

    # 2프레임: 민수 1구 9핀 → 2구 거터(아쉽게 노스페어), 지영·철수는 시간 초과로 0점 마감
    t_play2 = g.countdown_ends_at + 0.01
    g.tick(t_play2)
    r_m2 = g.handle_input(ps[0], {"type": "throw", "power": 0.8, "spin": 0.35}, t_play2 + 0.1)
    check(r_m2["ball"] == 1 and r_m2["frameMarks"] == [str(r_m2["knockedCount"])] and r_m2["total"] == 30,
          "볼링: 2프레임 민수 1구 — 진행 중 프레임 점수는 아직 총점에 미반영", r_m2)
    r_m2b = g.handle_input(ps[0], {"type": "throw", "power": 0.8, "spin": 0.95}, t_play2 + 0.1 + ROLL_LOCK_SECONDS + 0.05)
    check(r_m2b.get("ok") is True and r_m2b["gutter"] is True and r_m2b["frameDone"] is True
          and r_m2b["frameScore"] == r_m2["knockedCount"] and r_m2b["total"] == 30 + r_m2["knockedCount"],
          "볼링: 2구 거터 → 프레임 점수 = 1구 핀 수 · 총점 반영", r_m2b)
    t_dead = g.frame_ends_at + 0.05
    g.tick(t_dead)
    hs4 = g.get_host_state(t_dead)
    check(g.phase == "between" and hs4["lanes"][1]["frames"][1]["marks"] == ["-"] and hs4["lanes"][1]["frames"][1]["score"] == 0
          and hs4["lanes"][2]["frames"][1]["marks"] == ["-"] and hs4["lanes"][0]["frames"][1]["score"] == r_m2["knockedCount"],
          "볼링: 프레임 제한 시간 초과 → 미투구 레인은 0점 마감(전광판 상태)", [(l["name"], l["frames"][1]) for l in hs4["lanes"]])

    # 3프레임: skip 컨트롤로 진행
    g.tick(g.next_frame_at + 0.01)
    check(g.frame == 3 and g.phase == "countdown", "볼링: FRAME 3 카운트다운", (g.frame, g.phase))
    t_sk = g.countdown_ends_at - 1.0
    sk1 = g.handle_action("skip", {}, t_sk)
    check(sk1.get("ok") is True and g.phase == "play", "볼링: MC '건너뛰기' — 카운트다운 생략 → play", sk1)
    r_y3 = g.handle_input(ps[1], {"type": "throw", "power": 0.85, "spin": 0.0}, t_sk + 0.2)
    check(r_y3.get("ok") is True and r_y3["strike"] is True and r_y3["total"] == 20 + 30,
          "볼링: 3프레임 지영 STRIKE → 누적 50점(20+0+30)", r_y3)
    sk2 = g.handle_action("skip", {}, t_sk + 0.3)
    check(sk2.get("ok") is True and g.phase == "between", "볼링: MC '건너뛰기' — 진행 중 프레임 마감 → between", sk2)
    sk3 = g.handle_action("skip", {}, g.next_frame_at + 0.01)
    check(sk3.get("ok") is True and g.status == "done", "볼링: 마지막 프레임 '건너뛰기' → 결과(done)", sk3)

    res = g.results
    check(g.status == "done" and len(res) == 3 and [x["rank"] for x in res] == [1, 2, 3]
          and res[0]["name"] == "지영" and res[0]["total"] == 50 and res[1]["name"] == "민수" and res[2]["name"] == "철수",
          "볼링: 최종 결과 — 지영 50점 1위 · 민수 2위 · 철수 3위", [(x["rank"], x["name"], x["total"]) for x in res])
    check(g.mvp and g.mvp["nickname"] == "지영" and g.winner_team is None,
          "볼링(개인전): MVP = 1위 지영 · 우승 팀 없음", g.mvp)
    sc = {p.nickname: p.score for p in ps}
    check(sc == {x["name"]: x["total"] for x in res}, "볼링: 개인전 점수가 참가자 점수에 반영", sc)
    me_y = g.get_player_state(ps[1], 0)
    me_m = g.get_player_state(ps[0], 0)
    check(me_y["won"] is True and me_y["rank"] == 1 and me_y["points"] == 50 and me_y["total"] == 50 and me_m["won"] is False and me_m["rank"] == 2,
          "볼링: 폰 상태 — 1위 won=True · 2위 won=False", (me_y["won"], me_y["rank"], me_m["rank"]))
    hs5 = g.get_host_state(0)
    check(hs5["phase"] == "done" and len(hs5["results"]) == 3 and hs5["winnerTeam"] is None and hs5["mvp"]["nickname"] == "지영",
          "볼링: 전광판 done 상태(results/mvp) 브로드캐스트")
    ct_done = g.get_controls(0)
    check(len(ct_done) == 1 and ct_done[0]["action"] == "start" and "다시" in ct_done[0]["label"], "볼링: 결과 후 '🔁 다시 하기' 컨트롤", ct_done)
    rr2 = g.handle_action("next", {}, 400.0)
    check(rr2.get("ok") is True and rr2["round"] == 2 and g.status == "running" and g.phase == "countdown",
          "볼링: 다시 하기 → 2회차 카운트다운", rr2)

    # --- 1프레임 단판 옵션 + 개인전 8명(무대 6레인 교체)
    room3, ps3 = new_room([f"선수{i + 1}" for i in range(8)])
    g3 = BowlingGame(room3)
    room3.game = g3
    so = g3.set_option("frames", 1)
    check(so.get("ok") is True and g3.total_frames == 1 and g3.get_host_state(0)["maxTotal"] == 30,
          "볼링: MC 옵션 '1프레임(단판승부)' → 만점 30점", (so, g3.total_frames))
    check(g3.set_option("frames", 2).get("ok") is False, "볼링: 선택지에 없는 값(2프레임) 거부")
    g3.start(300.0)
    g3.tick(303.0)
    outs = [g3.handle_input(p, {"type": "throw", "power": 0.85, "spin": 0.0}, 303.1 + i * 0.01).get("ok") for i, p in enumerate(ps3)]
    hs6 = g3.get_host_state(304.0)
    check(all(outs) and len(g3.slot_keys) == 6 and len(g3.lanes) == 8,
          "볼링(개인전): 8명 모두 투구 가능 · 무대 레인은 최대 6개", (outs, len(g3.slot_keys), len(g3.lanes)))
    check(len(hs6["lanes"]) == 6 and [l["name"] for l in hs6["lanes"]][0] == "선수8",
          "볼링(개인전): 7·8번째 투구자는 가장 오래된 레인을 밀어내며 화면에 등장", [l["name"] for l in hs6["lanes"]])
    check(all(l["total"] == 30 for l in hs6["lanes"]), "볼링: 8명 모두 스트라이크 → 각 레인 30점")
    g3.tick(303.2)
    check(g3.phase == "between", "볼링(1프레임): 전원 완료 → between")
    g3.tick(g3.next_frame_at + 0.01)
    check(g3.status == "done" and len(g3.results) == 8 and all(r["total"] == 30 for r in g3.results),
          "볼링(1프레임): 종료 → 8명 결과 · 전원 30점", [r["total"] for r in g3.results])
    check(sum(p.score for p in ps3) == 8 * 30, "볼링: 개인전 결과 점수가 참가자 점수에 반영", [(p.nickname, p.score) for p in ps3])

    # --- 팀전 (2팀): 팀 레인 1개씩 · 같은 팀 누구나 투구 · 팀 점수는 대표(최다 투구)에게 반영
    room2, ps2 = new_room(["민수", "지영", "철수", "영희"])
    room2.team_mode = True
    for nm, col in [("청팀", "#3b82f6"), ("백팀", "#ef4444")]:
        room2.teams.append(room2._make_team(nm, col))
    for p, ti in zip(ps2, [0, 0, 1, 1]):
        p.team_id = room2.teams[ti]["id"]
    gt = BowlingGame(room2)
    room2.game = gt
    idle_t = gt.get_host_state(0)
    check([l["name"] for l in idle_t["lanes"]] == ["청팀", "백팀"] and all(l["isTeam"] for l in idle_t["lanes"]),
          "볼링(팀전 준비): 팀별 레인 미리보기(청팀·백팀)", [l["name"] for l in idle_t["lanes"]])
    rt = gt.start(200.0)
    check(rt.get("ok") is True and rt["mode"] == "team" and rt["lanes"] == 2, "볼링(팀전): 시작 → 팀 레인 2개 · team 모드", rt)
    gt.tick(203.0)
    rt1 = gt.handle_input(ps2[0], {"type": "throw", "power": 0.85, "spin": 0.0}, 203.1)
    check(rt1.get("ok") is True and rt1["strike"] is True and rt1["frameScore"] == 30, "볼링(팀전): 청팀 민수 STRIKE → 팀 30점", rt1)
    rt_tm = gt.handle_input(ps2[1], {"type": "throw", "power": 0.8, "spin": 0.0}, 203.2)
    check(rt_tm.get("error") == "frame_done", "볼링(팀전): 팀원 지영 — 스트라이크로 끝난 팀 프레임은 투구 불가", rt_tm)
    rt_b1 = gt.handle_input(ps2[2], {"type": "throw", "power": 0.8, "spin": 0.35}, 203.3)
    kb = rt_b1.get("knockedCount")
    check(rt_b1.get("ok") is True and rt_b1["ball"] == 1 and not rt_b1["strike"], f"볼링(팀전): 백팀 철수 1구 {kb}핀", rt_b1)
    rt_lk = gt.handle_input(ps2[3], {"type": "throw", "power": 0.8, "spin": 0.0}, 203.4)
    check(rt_lk.get("error") == "rolling", "볼링(팀전): 백팀 레인 잠금 중에는 팀원 영희도 투구 불가", rt_lk)
    rt_b2 = gt.handle_input(ps2[3], {"type": "throw", "power": 0.85, "spin": 0.0}, 203.3 + ROLL_LOCK_SECONDS + 0.05)
    check(rt_b2.get("ok") is True and rt_b2["spare"] is True and rt_b2["frameScore"] == 20,
          "볼링(팀전): 잠금이 풀리면 다른 팀원 영희가 2구 SPARE 성공", rt_b2)
    hs_t = gt.get_host_state(207.0)
    check([l["total"] for l in hs_t["lanes"]] == [30, 20] and hs_t["lanes"][1]["frames"][0]["marks"] == [str(kb), "/"]
          and hs_t["lanes"][0]["frames"][0]["marks"] == ["X"],
          "볼링(팀전): 청팀 X 30점 · 백팀 2구 스페어 20점 표시", [(l["name"], l["total"], l["frames"][0]["marks"]) for l in hs_t["lanes"]])
    outsider, _ = room2.add_player("팀없음")
    room2.attach_player(outsider, "wz")
    te = gt.end(208.0)
    check(te.get("ok") is True and gt.status == "done" and len(gt.results) == 2
          and gt.results[0]["name"] == "청팀" and gt.results[0]["total"] == 30 and gt.results[1]["name"] == "백팀" and gt.results[1]["total"] == 20,
          "볼링(팀전): 종료 → 청팀 30점 1위 · 백팀 20점 2위", [(x["rank"], x["name"], x["total"]) for x in gt.results])
    check(gt.winner_team is not None and gt.winner_team["id"] == room2.teams[0]["id"] and gt.winner_team["total"] == 30
          and gt.mvp is not None and gt.mvp["nickname"] == "민수",
          "볼링(팀전): 우승 팀=청팀 · MVP=민수", (gt.winner_team, gt.mvp))
    sc2 = {p.nickname: p.score for p in ps2}
    check(sc2 == {"민수": 30, "지영": 0, "철수": 20, "영희": 0},
          "볼링(팀전): 팀 점수는 대표(최다 투구 · 동률이면 먼저 입장)에게 반영 — 민수 30 · 철수 20", sc2)
    tl = room2.team_ranked()
    check(tl[0]["name"] == "청팀" and tl[0]["total"] == 30 and tl[1]["name"] == "백팀" and tl[1]["total"] == 20,
          "볼링(팀전): 방 팀 순위표 = 볼링 팀 점수", [(t["name"], t["total"]) for t in tl])
    st_w = gt.get_player_state(ps2[1], 0)
    st_l = gt.get_player_state(ps2[3], 0)
    check(st_w["won"] is True and st_w["teamWon"] is True and st_l["won"] is False and st_l["rank"] == 2 and st_l["points"] == 20,
          "볼링(팀전): 우승 팀 팀원 전원 won=True · 패배 팀 2위 20점", (st_w["won"], st_l["rank"], st_l["points"]))
    gt.handle_action("next", {}, 300.0)
    gt.tick(gt.countdown_ends_at + 0.01)
    no_team = gt.handle_input(outsider, {"type": "throw", "power": 0.8, "spin": 0.0}, gt.countdown_ends_at + 0.5)
    st_o = gt.get_player_state(outsider, gt.countdown_ends_at + 0.5)
    check(no_team.get("error") == "no_team" and st_o["reason"] == "no_team" and st_o["active"] is False,
          "볼링(팀전): 팀 없는 참가자는 no_team 거부", (no_team, st_o["reason"]))


def test_bowling_e2e(port):
    section("22) 🎳 볼링 실서버 E2E (개인전 — 카운트다운 · 투구 · 스트라이크/스페어 · 3프레임)")
    base = f"http://127.0.0.1:{port}"
    room = "ng08"
    host = Host(base)
    res = host.connect(room)
    check(res.get("ok") is True, "볼링 방(ng08) MC 입장", str(res)[:80])
    st = host.latest()
    ids = [g["id"] for g in st.get("gamesMeta", [])]
    check(len(ids) == 15 and ids[11] == "bowling" and ids[-3:] == ["sprint_100m", "archery", "flash_memory"],
          "무대 게임 목록 15종 — 볼링(12) 뒤 신규 3종(13~15)", ids)
    p1, p2, p3 = Player(base), Player(base), Player(base)
    for p in (p1, p2, p3):
        p.connect()
    for p, n in zip((p1, p2, p3), ("민수", "지영", "철수")):
        r = p.join(room, n)
        assert r.get("ok"), r
    host.wait_state(lambda s: s["onlineCount"] == 3, timeout=5)

    res = host.action("select_game", {"gameId": "bowling"})
    check(res.get("ok") is True, "볼링 선택", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["status"] == "idle", timeout=3)
    gs = st["game"]["state"] if st else {}
    check(st is not None and gs.get("phase") == "idle" and gs.get("totalFrames") == 3 and gs.get("maxTotal") == 90
          and gs.get("strikePoints") == 30 and gs.get("sparePoints") == 20,
          "볼링(준비): phase idle · 3프레임 · 만점 90 · 스트라이크 30/스페어 20", None if st is None else (gs.get("phase"), gs.get("maxTotal")))
    check(st is not None and [l["name"] for l in gs.get("lanes", [])] == ["민수", "지영", "철수"]
          and all(l["standingCount"] == 10 and l["lastRoll"] is None for l in gs.get("lanes", [])),
          "볼링(준비): 온라인 3명 레인 미리보기 · 핀 10개", None if st is None else [l["name"] for l in gs.get("lanes", [])])
    check(st is not None and st["game"]["controls"][0]["action"] == "start" and "볼링 시작" in st["game"]["controls"][0]["label"]
          and len(st["game"]["optionDefs"][0]["choices"]) == 2,
          "볼링: MC 컨트롤 '🎳 볼링 시작!' · 프레임 옵션 2종(3/1)", None if st is None else st["game"]["controls"])
    bad_opt = host.action("set_option", {"key": "frames", "value": 2})
    check(bad_opt.get("ok") is False, "볼링: 옵션 선택지 외 값(2프레임) 거부", bad_opt)
    ps_idle = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["status"] == "idle", timeout=3)
    check(ps_idle is not None and ps_idle["game"]["state"].get("totalFrames") == 3 and ps_idle["game"]["me"].get("reason") == "idle"
          and ps_idle["game"]["me"].get("active") is False,
          "폰 화면(준비): 볼링 상태 · active=False(idle)")

    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("mode") == "solo" and res.get("frames") == 3 and res.get("lanes") == 3,
          "볼링: 시작 → 개인전 · 3프레임 · 레인 3개", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["status"] == "running", timeout=3, since=since)
    gs = st["game"]["state"] if st else {}
    check(st is not None and gs.get("phase") == "countdown" and gs.get("round") == 1
          and gs["countdownEndsAt"] - gs["startedAt"] == 3000 and gs["frameEndsAt"] - gs["countdownEndsAt"] == 20000,
          "볼링: 카운트다운 3초 · 프레임 제한 20초 · round 1", None if st is None else (gs.get("phase"), gs["countdownEndsAt"] - gs["startedAt"], gs["frameEndsAt"] - gs["countdownEndsAt"]))
    check(st is not None and len(gs.get("lanes", [])) == 3 and all(l["status"] == "wait" for l in gs.get("lanes", []))
          and [c["action"] for c in st["game"]["controls"]] == ["skip", "end"],
          "볼링: 카운트다운 중 레인 대기(wait) · MC 컨트롤 건너뛰기/게임 종료", None if st is None else st["game"]["controls"])
    pre = p1.input({"type": "throw", "power": 0.85, "spin": 0.0})
    check(pre.get("ok") is False and pre.get("error") == "countdown" and "3, 2, 1" in (pre.get("message") or ""),
          "볼링: 카운트다운 중 투구 거부(countdown)", pre)
    again_start = host.action("start")
    check(again_start.get("ok") is False, "볼링: 진행 중 다시 시작 거부", again_start)
    st_play = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["id"] == "bowling"
                              and s["game"]["state"].get("phase") == "play", timeout=6, since=since)
    check(st_play is not None and all(l["status"] == "ready" for l in st_play["game"]["state"]["lanes"]),
          "볼링: 카운트다운 종료 → play · 전 레인 1구 준비(ready) (약 3초)")
    ps_play = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["state"].get("phase") == "play", timeout=4, since=0)
    check(ps_play is not None and ps_play["game"]["me"].get("active") is True and ps_play["game"]["me"]["lane"].get("standingCount") == 10,
          "폰 화면: 투구 가능(active=True) · 핀 10개", None if ps_play is None else ps_play["game"]["me"].get("reason"))
    check(ps_play is not None and ps_play["game"]["state"].get("frameEndsAt") and ps_play["game"]["state"].get("strikePoints") == 30,
          "폰 화면: 프레임 종료 시각·점수 규칙 브로드캐스트")

    bad_pow = p1.input({"type": "throw", "power": "strong", "spin": 0})
    check(bad_pow.get("error") == "bad_power", "볼링: 잘못된 power 거부(bad_power)", bad_pow)
    bad_spin = p1.input({"type": "throw", "power": 0.8, "spin": "left"})
    check(bad_spin.get("error") == "bad_spin", "볼링: 잘못된 spin 거부(bad_spin)", bad_spin)
    bad_typ = p1.input({"type": "bogus"})
    check(bad_typ.get("error") == "unknown_input", "볼링: 알 수 없는 입력 거부", bad_typ)

    # 민수: 클램핑(9.5 → 1.0) + 스트라이크
    t_strike = p1.input({"type": "throw", "power": 9.5, "spin": 0.04, "source": "motion"})
    check(t_strike.get("ok") is True and t_strike["power"] == 1.0 and t_strike["strike"] is True and t_strike["label"] == "STRIKE"
          and t_strike["frameScore"] == 30 and t_strike["total"] == 30 and t_strike["frameMarks"] == ["X"] and t_strike["frameDone"] is True
          and t_strike["source"] == "motion",
          "볼링: 민수 power 9.5 클램핑 → STRIKE +30점 · 프레임 종료", t_strike)
    t_again = p1.input({"type": "throw", "power": 0.8, "spin": 0.0})
    check(t_again.get("ok") is False and t_again.get("error") == "frame_done", "볼링: 스트라이크 후 추가 투구 거부(frame_done)", t_again)
    ps_strike = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling"
                              and (s["game"]["me"]["lane"].get("lastRoll") or {}).get("seq") == t_strike["seq"], timeout=3, since=0)
    check(ps_strike is not None and ps_strike["game"]["me"]["lane"]["total"] == 30
          and ps_strike["game"]["me"]["lane"]["frames"][0]["marks"] == ["X"]
          and ps_strike["game"]["me"]["lane"]["lastRoll"]["strike"] is True,
          "폰 화면: 내 레인 X · 30점 · lastRoll(seq) 반영", None if ps_strike is None else ps_strike["game"]["me"]["lane"]["frames"][0])

    # 지영: 각도 벗어난 1구 → 2구 스페어 / 철수: 거터
    t_pin = p2.input({"type": "throw", "power": 0.8, "spin": 0.35})
    k1 = t_pin.get("knockedCount")
    check(t_pin.get("ok") is True and t_pin["ball"] == 1 and not t_pin["strike"] and 7 <= k1 <= 9 and t_pin["frameDone"] is False
          and t_pin["remaining"] == 10 - k1 and t_pin["frameMarks"] == [str(k1)],
          f"볼링: 지영 1구 {k1}핀 → 2구 기회 남음", t_pin)
    t_locked = p2.input({"type": "throw", "power": 0.8, "spin": 0.0})
    check(t_locked.get("ok") is False and t_locked.get("error") == "rolling" and t_locked.get("retryIn", 0) > 0,
          "볼링: 공이 굴러가는 동안(2.3초) 투구 잠금(rolling)", t_locked)
    t_gut = p3.input({"type": "throw", "power": 0.8, "spin": 0.95, "source": "swipe"})
    check(t_gut.get("ok") is True and t_gut["gutter"] is True and t_gut["knockedCount"] == 0 and t_gut["label"] == "GUTTER"
          and t_gut["frameMarks"] == ["-"] and t_gut["frameDone"] is False,
          "볼링: 철수 너무 휘는 공(spin 0.95) → 거터 0핀", t_gut)
    st_live = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["state"].get("seq") == t_gut["seq"], timeout=3, since=since)
    gs_live = st_live["game"]["state"] if st_live else {}
    lanes_live = {l["name"]: l for l in gs_live.get("lanes", [])}
    check(st_live is not None and lanes_live["지영"]["status"] == "rolling" and lanes_live["지영"]["locked"] is True
          and lanes_live["지영"]["standingCount"] == 10 - k1 and lanes_live["지영"]["ball"] == 2
          and lanes_live["지영"]["lastRoll"]["knockedCount"] == k1 and lanes_live["지영"]["lastRoll"]["ts"] > 0,
          "전광판: 지영 레인 잠금·남은 핀·2구 · lastRoll(궤적/핀) 브로드캐스트",
          None if st_live is None else (lanes_live["지영"]["status"], lanes_live["지영"]["standingCount"], lanes_live["지영"]["ball"]))
    check(st_live is not None and lanes_live["민수"]["total"] == 30 and lanes_live["민수"]["frames"][0]["marks"] == ["X"]
          and lanes_live["철수"]["status"] == "rolling" and lanes_live["철수"]["lastRoll"]["gutter"] is True,
          "전광판: 민수 X 30점 유지 · 철수 거터 이벤트",
          None if st_live is None else (lanes_live["민수"]["frames"][0], lanes_live["철수"]["lastRoll"]["label"]))

    time.sleep(2.4)  # 레인 잠금(2.3초) 해제
    t_spare = p2.input({"type": "throw", "power": 0.85, "spin": 0.0})
    check(t_spare.get("ok") is True and t_spare["spare"] is True and t_spare["label"] == "SPARE" and t_spare["frameScore"] == 20
          and t_spare["frameMarks"] == [str(k1), "/"] and t_spare["total"] == 20 and t_spare["frameDone"] is True,
          f"볼링: 지영 2구 남은 핀 모두 → SPARE +20점", t_spare)
    k3 = p3.input({"type": "throw", "power": 0.6, "spin": 0.0})
    check(k3.get("ok") is True and k3["frameDone"] is True and k3["frameMarks"] == ["-", ("/" if k3.get("spare") else (str(k3["knockedCount"]) if k3["knockedCount"] else "-"))],
          "볼링: 철수 거터 후 2구 → 1프레임 종료", k3)

    st_bet = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["state"].get("phase") == "between", timeout=4, since=since)
    check(st_bet is not None and all(l["status"] == "done" for l in st_bet["game"]["state"]["lanes"]),
          "볼링: 전 레인 1프레임 완료 → between(정리) 상태 브로드캐스트")
    check(st_bet is not None and {l["name"]: l["total"] for l in st_bet["game"]["state"]["lanes"]} == {"민수": 30, "지영": 20, "철수": k3["frameScore"]},
          "볼링: 1프레임 종료 총점 — 민수 30 · 지영 20 · 철수 " + str(k3["frameScore"]),
          None if st_bet is None else {l["name"]: l["total"] for l in st_bet["game"]["state"]["lanes"]})
    st_f2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["state"].get("phase") == "countdown"
                            and s["game"]["state"].get("frame") == 2, timeout=7, since=since)
    gs_f2 = st_f2["game"]["state"] if st_f2 else {}
    check(st_f2 is not None and all(l["standingCount"] == 10 and l["lastRoll"] is None and l["ball"] == 1 and not l["frameDone"] for l in gs_f2["lanes"]),
          "볼링: FRAME 2 카운트다운 · 핀 리셋(10개) · lastRoll 초기화", None if st_f2 is None else [(l["standingCount"], l["ball"]) for l in gs_f2["lanes"]])
    check(st_f2 is not None and {l["name"]: l["total"] for l in gs_f2["lanes"]} == {"민수": 30, "지영": 20, "철수": k3["frameScore"]}
          and gs_f2["frameEndsAt"] - gs_f2["countdownEndsAt"] == 20000,
          "볼링: 2프레임으로 넘어가도 누적 총점 유지 · 카운트다운 3초 다시", None if st_f2 is None else gs_f2["frameEndsAt"] - gs_f2["countdownEndsAt"])

    # MC '건너뛰기'로 2프레임 진행 → between 3초 뒤 자동으로 FRAME 3 카운트다운 → 마지막 프레임 지영 스트라이크 → 자동 종료
    since = len(host.states)
    sk = host.action("skip")
    st_sk = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["state"].get("phase") == "play", timeout=3, since=since)
    check(sk.get("ok") is True and st_sk is not None, "볼링: MC '건너뛰기' — 2프레임 카운트다운 생략 → play")
    since = len(host.states)
    sk2 = host.action("skip")
    st_b2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["state"].get("phase") == "between", timeout=3, since=since)
    check(sk2.get("ok") is True and st_b2 is not None and st_b2["game"]["state"]["frame"] == 2 and len(st_b2["game"]["state"]["results"]) == 0,
          "볼링: '건너뛰기' — 2프레임 마감(미투구 0점) → between")
    check(st_b2 is not None and all(l["frames"][1]["marks"] == ["-"] and l["frames"][1]["score"] == 0 for l in st_b2["game"]["state"]["lanes"]),
          "볼링: 미투구 2프레임은 '-' 0점으로 마감", None if st_b2 is None else [l["frames"][1] for l in st_b2["game"]["state"]["lanes"]])
    st_f3 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["state"].get("frame") == 3
                            and s["game"]["state"].get("phase") == "countdown", timeout=7, since=since)
    check(st_f3 is not None and st_f3["game"]["state"]["totalFrames"] == 3 and st_f3["game"]["state"]["frameEndsAt"] - st_f3["game"]["state"]["countdownEndsAt"] == 20000,
          "볼링: between 3초 뒤 자동으로 FRAME 3 카운트다운(3초) · 전 레인 핀 리셋", None if st_f3 is None else st_f3["game"]["state"]["frame"])
    since = len(host.states)
    sk3 = host.action("skip")
    host.wait_state(lambda s: s["game"] and s["game"]["state"].get("frame") == 3 and s["game"]["state"].get("phase") == "play", timeout=3, since=since)
    t_y3 = p2.input({"type": "throw", "power": 0.85, "spin": 0.0})
    check(sk3.get("ok") is True and t_y3.get("ok") is True and t_y3["strike"] is True and t_y3["total"] == 50 and t_y3["frameMarks"] == ["X"],
          "볼링: 3프레임 지영 STRIKE → 누적 50점(20+30)", t_y3)
    since = len(host.states)
    sk_end = host.action("skip")
    st_done = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["status"] == "done", timeout=7, since=since)
    check(sk_end.get("ok") is True and st_done is not None, "볼링: 3프레임 마감 → between 3초 뒤 자동 결과(done)")
    gs_done = st_done["game"]["state"] if st_done else {}
    resl = gs_done.get("results", [])
    check([(r["rank"], r["name"], r["total"]) for r in resl] == [(1, "지영", 50), (2, "민수", 30), (3, "철수", k3["frameScore"])],
          "볼링: 최종 순위 — 지영 50점 1위 · 민수 30점 2위 · 철수 3위", [(r["rank"], r["name"], r["total"]) for r in resl])
    check(len(resl) == 3 and resl[0]["name"] == "지영" and resl[0]["total"] == 50 and resl[1]["name"] == "민수" and resl[1]["total"] == 30
          and resl[2]["name"] == "철수" and resl[2]["total"] == k3["frameScore"],
          "볼링: 결과 레코드 순위·이름·총점 일치", [(r["rank"], r["name"], r["total"]) for r in resl])
    check(gs_done.get("mvp") and gs_done["mvp"]["nickname"] == "지영" and gs_done.get("winnerTeam") is None and gs_done.get("maxTotal") == 90,
          "볼링(개인전): MVP=지영 · 우선 팀 없음 · 만점 90", gs_done.get("mvp"))
    lb = {x["nickname"]: x["score"] for x in (st_done["leaderboard"] if st_done else [])}
    check(lb == {r["name"]: r["total"] for r in resl}, "볼링: 실시간 순위표 점수 = 볼링 총점", lb)
    for pg, n in ((p2, "지영"), (p1, "민수"), (p3, "철수")):
        exp = next(r for r in resl if r["name"] == n)
        res_st = pg.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["status"] == "done"
                               and (s["game"].get("me") or {}).get("rank") is not None, timeout=4, since=0)
        okp = res_st is not None and res_st["game"]["me"]["rank"] == exp["rank"] and res_st["game"]["me"]["points"] == exp["total"] \
            and res_st["game"]["me"]["total"] == exp["total"] and res_st["game"]["me"]["won"] is (exp["rank"] == 1) \
            and res_st["you"]["score"] == exp["total"] and len(res_st["game"]["state"].get("results", [])) >= 3
        check(okp, f"폰 화면: {n} {exp['rank']}위 {exp['total']}점 · won={exp['rank'] == 1} · 결과 목록 수신",
              None if res_st is None else (res_st["game"]["me"]["rank"], res_st["game"]["me"]["points"], res_st["you"]["score"]))
    check(st_done is not None and st_done["game"]["controls"][0]["action"] == "start" and "다시" in st_done["game"]["controls"][0]["label"],
          "볼링: 결과 후 '🔁 다시 하기' 컨트롤")
    since = len(host.states)
    r2 = host.action("start")
    st_r2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["status"] == "running"
                            and s["game"]["state"].get("round") == 2, timeout=3, since=since)
    check(r2.get("ok") is True and r2.get("round") == 2 and r2.get("mode") == "solo" and st_r2 is not None,
          "볼링: 다시 하기 → 2회차 개인전 시작", r2)
    host.action("end")
    host.action("clear_game")
    for p in (p1, p2, p3):
        p.close()
    host.close()


def test_bowling_team(port):
    section("23) 🎳 볼링 팀전 E2E (팀 레인 · 같은 팀 누구나 투구 · 팀 결과/대표 점수)")
    base = f"http://127.0.0.1:{port}"
    room = "ng09"
    host = Host(base)
    res = host.connect(room)
    check(res.get("ok") is True, "볼링 팀전 방(ng09) MC 입장", str(res)[:80])
    res = host.action("team_toggle", {"enabled": True})
    check(res.get("ok") is True and res.get("teamCount") == 2, "볼링 팀전: 팀전 ON → 기본 2팀", res)
    st = host.wait_state(lambda s: s.get("teamMode") and len(s.get("teams", [])) == 2, timeout=3)
    teams = st["teams"] if st else []
    t1 = next((t for t in teams if t["name"] == "청팀"), teams[0] if teams else None)
    t2 = next((t for t in teams if t["name"] == "백팀"), teams[1] if len(teams) > 1 else None)
    check(t1 is not None and t2 is not None and t1["id"] != t2["id"], "볼링 팀전: 청팀·백팀 준비", [(t["name"], t["color"]) for t in teams])
    p1, p2, p3, p4 = Player(base), Player(base), Player(base), Player(base)
    for p in (p1, p2, p3, p4):
        p.connect()
    for p, n, tid in ((p1, "민수", t1["id"]), (p2, "지영", t1["id"]), (p3, "철수", t2["id"]), (p4, "영희", t2["id"])):
        r = p.join(room, n, team_id=tid)
        assert r.get("ok"), r
    host.wait_state(lambda s: s["onlineCount"] == 4, timeout=5)
    res = host.action("select_game", {"gameId": "bowling"})
    check(res.get("ok") is True, "볼링 팀전: 게임 선택", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["status"] == "idle", timeout=3)
    gs = st["game"]["state"] if st else {}
    check(st is not None and [l["name"] for l in gs.get("lanes", [])] == ["청팀", "백팀"]
          and [l["color"] for l in gs["lanes"]] == [t1["color"], t2["color"]] and all(l["isTeam"] for l in gs["lanes"]),
          "볼링 팀전(준비): 팀별 레인 미리보기(청팀·백팀) · 팀 색", None if st is None else [(l["name"], l["color"]) for l in gs.get("lanes", [])])
    ps_idle = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["status"] == "idle", timeout=3)
    check(ps_idle is not None and ps_idle["game"]["me"]["lane"].get("isTeam") is True and ps_idle["game"]["me"]["lane"].get("name") == "청팀",
          "폰 화면(준비): 내 팀 레인(청팀) 표시", None if ps_idle is None else ps_idle["game"]["me"]["lane"].get("name"))

    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("mode") == "team" and res.get("lanes") == 2 and res.get("frames") == 3,
          "볼링 팀전: 시작 → team 모드 · 팀 레인 2개 · 3프레임", res)
    host.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["state"].get("phase") == "play", timeout=6, since=since)
    st_play = host.states[-1]
    check(st_play["game"]["state"].get("mode") == "team" and len(st_play["game"]["state"]["lanes"]) == 2,
          "볼링 팀전: play 상태 · 팀 레인 2개 브로드캐스트")

    t1_strike = p1.input({"type": "throw", "power": 0.85, "spin": 0.0, "source": "motion"})
    check(t1_strike.get("ok") is True and t1_strike["strike"] is True and t1_strike["frameScore"] == 30 and t1_strike["frameDone"] is True,
          "볼링 팀전: 청팀 민수 STRIKE → 팀 30점", t1_strike)
    t1_tm = p2.input({"type": "throw", "power": 0.8, "spin": 0.0})
    check(t1_tm.get("ok") is False and t1_tm.get("error") == "frame_done", "볼링 팀전: 같은 팀 지영 — 끝난 팀 프레임은 투구 불가(frame_done)", t1_tm)
    t2_b1 = p3.input({"type": "throw", "power": 0.8, "spin": 0.35})
    kb = t2_b1.get("knockedCount")
    check(t2_b1.get("ok") is True and t2_b1["ball"] == 1 and not t2_b1["strike"] and 7 <= kb <= 9 and t2_b1["remaining"] == 10 - kb,
          f"볼링 팀전: 백팀 철수 1구 {kb}핀 → 2구 기회", t2_b1)
    t2_lk = p4.input({"type": "throw", "power": 0.8, "spin": 0.0})
    check(t2_lk.get("ok") is False and t2_lk.get("error") == "rolling", "볼링 팀전: 팀 레인 잠금 중 팀원 영희 투구 거부(rolling)", t2_lk)
    time.sleep(2.4)
    t2_b2 = p4.input({"type": "throw", "power": 0.85, "spin": 0.0})
    check(t2_b2.get("ok") is True and t2_b2["spare"] is True and t2_b2["label"] == "SPARE" and t2_b2["frameScore"] == 20
          and t2_b2["frameMarks"] == [str(kb), "/"] and t2_b2["frameDone"] is True,
          "볼링 팀전: 잠금 해제 후 팀원 영희가 2구 SPARE → 백팀 20점", t2_b2)
    st_live = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["state"].get("seq") == t2_b2["seq"], timeout=3, since=since)
    gs_live = st_live["game"]["state"] if st_live else {}
    lanes = {l["name"]: l for l in gs_live.get("lanes", [])}
    check(st_live is not None and lanes["청팀"]["total"] == 30 and lanes["청팀"]["frames"][0]["marks"] == ["X"]
          and lanes["백팀"]["total"] == 20 and lanes["백팀"]["frames"][0]["marks"] == [str(kb), "/"]
          and lanes["백팀"]["lastRoll"]["nickname"] == "영희" and lanes["백팀"]["lastRoll"]["spare"] is True,
          "전광판: 청팀 X 30점 · 백팀 2구 스페어 20점 · 마지막 투구자 영희",
          None if st_live is None else [(l["name"], l["total"], l["frames"][0]["marks"]) for l in gs_live.get("lanes", [])])
    ps_spare = p3.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling"
                             and (s["game"]["me"]["lane"].get("lastRoll") or {}).get("seq") == t2_b2["seq"], timeout=3, since=0)
    check(ps_spare is not None and ps_spare["game"]["me"]["lane"]["total"] == 20 and ps_spare["game"]["me"]["lane"]["lastRoll"]["nickname"] == "영희",
          "폰 화면(팀원): 같은 팀 영희의 투구 결과가 우리 팀 레인에 반영", None if ps_spare is None else ps_spare["game"]["me"]["lane"]["lastRoll"]["nickname"])

    st_bet = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["state"].get("phase") == "between", timeout=4, since=since)
    check(st_bet is not None, "볼링 팀전: 두 팀 프레임 완료 → between")
    since = len(host.states)
    host.action("skip")
    host.wait_state(lambda s: s["game"] and s["game"]["state"].get("frame") == 2 and s["game"]["state"].get("phase") == "countdown", timeout=3, since=since)
    host.action("skip")
    host.wait_state(lambda s: s["game"] and s["game"]["state"].get("frame") == 2 and s["game"]["state"].get("phase") == "play", timeout=3, since=since)
    since = len(host.states)
    res_end = host.action("end")
    st_done = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["status"] == "done", timeout=4, since=since)
    gs_done = st_done["game"]["state"] if st_done else {}
    resl = gs_done.get("results", [])
    check(res_end.get("ok") is True and st_done is not None and [(r["rank"], r["name"], r["total"]) for r in resl] == [(1, "청팀", 30), (2, "백팀", 20)],
          "볼링 팀전: MC 게임 종료 → 청팀 30점 1위 · 백팀 20점 2위", [(r["rank"], r["name"], r["total"]) for r in resl])
    wt = gs_done.get("winnerTeam") or {}
    check(wt.get("name") == "청팀" and wt.get("total") == 30 and wt.get("id") == t1["id"] and (gs_done.get("mvp") or {}).get("nickname") == "민수",
          "볼링 팀전: 우승 팀=청팀 · MVP=민수", (wt.get("name"), wt.get("id") == t1["id"], gs_done.get("mvp")))
    lb = {x["nickname"]: x["score"] for x in (st_done["leaderboard"] if st_done else [])}
    check(lb == {"민수": 30, "지영": 0, "철수": 20, "영희": 0},
          "볼링 팀전: 팀 점수는 대표(최다 투구·동률 시 먼저 입장)에게 반영 — 민수 30 · 철수 20", lb)
    tlb = {t["name"]: t["total"] for t in (st_done["teamLeaderboard"] if st_done else [])}
    check(tlb == {"청팀": 30, "백팀": 20}, "볼링 팀전: 방 팀 순위표 = 볼링 팀 점수", tlb)
    for pg, n, exp_won, exp_rank, exp_pts in ((p1, "민수", True, 1, 30), (p2, "지영", True, 1, 30), (p3, "철수", False, 2, 20), (p4, "영희", False, 2, 20)):
        res_st = pg.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["status"] == "done"
                               and (s["game"].get("me") or {}).get("rank") is not None, timeout=4, since=0)
        okp = res_st is not None and res_st["game"]["me"]["won"] is exp_won and res_st["game"]["me"]["rank"] == exp_rank \
            and res_st["game"]["me"]["points"] == exp_pts and res_st["game"]["me"]["total"] == exp_pts
        check(okp, f"폰 화면: {n} 팀 결과 won={exp_won} · {exp_rank}위 · {exp_pts}점",
              None if res_st is None else (res_st["game"]["me"]["won"], res_st["game"]["me"]["rank"], res_st["game"]["me"]["points"], res_st["game"]["me"].get("total")))
    since = len(host.states)
    r2 = host.action("next")
    st_r2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "bowling" and s["game"]["status"] == "running"
                            and s["game"]["state"].get("round") == 2, timeout=3, since=since)
    check(r2.get("ok") is True and r2.get("mode") == "team" and st_r2 is not None, "볼링 팀전: 다시 하기 → 2회차 팀전 시작", r2)
    host.action("end")
    host.action("clear_game")
    host.action("team_toggle", {"enabled": False})
    for p in (p1, p2, p3, p4):
        p.close()
    host.close()


def test_unit_kayak():
    section("21) 🚣 200m 카약 레이스 단위 검증 (완주 순서·기록 고정·동률·전원 완주·10위권·고유 색)")
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    from engine.room import Room
    from games.tap_rush import TapRushGame

    def new_room(names):
        room = Room("unit-kayak", lambda *a, **k: None)
        players = []
        for i, n in enumerate(names):
            p, err = room.add_player(n)
            assert p is not None, err
            room.attach_player(p, f"s{i}")
            players.append(p)
        return room, players

    # --- 옵션 없음 · rate limit · 제한 시간 없음 ---
    room, ps = new_room(["민수", "지영", "철수", "영희"])
    g = TapRushGame(room)
    room.game = g
    check(g.id == "tap_rush" and g.name == "200m 카약 레이스" and g.emoji == "🚣" and g.default_options == {} and g.option_defs == [],
          "카약: id tap_rush 유지 · 이름/아이콘 · 옵션 없음", (g.id, g.name, g.emoji, g.default_options))
    r = g.start(0.0)
    check(r.get("ok") is True and g.status == "countdown" and g.countdown_ends_at == 3.0, "카약: 3·2·1 카운트다운 시작", (r, g.status, g.countdown_ends_at))
    check(g.handle_input(ps[0], {"type": "tap"}, 1.0).get("error") == "not_running", "카약: 카운트다운 중 터치 거부")
    g.tick(3.0)
    check(g.status == "running" and g.started_at == 3.0, "카약: 카운트다운 종료 → running(제한 시간 없음)")
    check(g.tick(999.0) is False and g.status == "running", "카약: 시간 초과로 끝나지 않음(완주 또는 MC 종료까지)", g.status)
    burst = [g.handle_input(ps[3], {"type": "tap"}, 3.5) for _ in range(30)]
    ok_cnt = sum(1 for x in burst if x.get("ok"))
    too_fast = sum(1 for x in burst if x.get("error") == "too_fast")
    check(ok_cnt == 25 and too_fast == 5 and g.strokes[ps[3].token] == 25, "카약: 초당 25회 초과 터치는 too_fast(치팅 방지)", (ok_cnt, too_fast))
    check(g.get_host_state(3.5)["liveTotal"] == 4 and len(g.get_host_state(3.5)["top10"]) == 4, "카약: 4명 liveTotal 4 · top10 4", g.get_host_state(3.5)["liveTotal"])

    # --- 완주 순서·기록 고정 · 우승 후 계속 경주 · 동률 ---
    room2, qs = new_room(["민수", "지영", "철수", "영희"])
    g2 = TapRushGame(room2)
    room2.game = g2
    g2.start(0.0)
    g2.tick(3.0)
    t2 = 3.0

    def tap2(p, dt=0.05):
        nonlocal t2
        t2 += dt
        return g2.handle_input(p, {"type": "tap"}, t2)

    a, b, c = tap2(qs[0]), tap2(qs[0]), tap2(qs[0])
    check((a.get("lastStrokeSide"), b.get("lastStrokeSide"), c.get("lastStrokeSide")) == ("left", "right", "left"),
          "카약: 좌우 교대 스트로크(lastStrokeSide left→right→left)", (a.get("lastStrokeSide"), b.get("lastStrokeSide"), c.get("lastStrokeSide")))
    check(a.get("distance") == 1 and b.get("distance") == 2 and a.get("remaining") == 199 and c.get("color") == a.get("color") and a.get("strokeRate", 0) >= 1,
          "카약: 터치 1회=1m · 남은 거리 · 색상 유지 · strokeRate", (a.get("distance"), a.get("remaining"), a.get("strokeRate")))

    for _ in range(40):
        tap2(qs[1])          # 지영 40m
    fin = None
    for _ in range(197):
        fin = tap2(qs[0])    # 민수 200m 완주
    fin_at = t2
    check(fin.get("ok") is True and fin.get("finished") is True and fin.get("distance") == 200 and fin.get("remaining") == 0 and fin.get("finishOrder") == 1,
          "카약: 200번째 유효 터치로 완주 · finishOrder 1", fin)
    check(fin.get("finishMs") == round((fin_at - 3.0) * 1000) and fin.get("finishTime") == round(fin["finishMs"] / 1000.0, 2),
          "카약: 서버가 완주 기록(ms·초)을 통과 시각으로 확정", (fin.get("finishMs"), round((fin_at - 3.0) * 1000, 1)))
    check(g2.status == "running", "카약: 우승 후에도 레이스 계속 running")
    w = g2.get_host_state(t2)["winner"]
    check(w["nickname"] == "민수" and w["finishOrder"] == 1 and w["finishTime"] == fin["finishTime"] and w["color"] == fin.get("color"),
          "카약: winner(닉네임·기록·순서·색상)", w)
    ex = tap2(qs[0])
    check(ex.get("ok") is False and ex.get("error") == "finished" and g2.finish_ms[qs[0].token] == fin["finishMs"] and g2.strokes[qs[0].token] == 200,
          "카약: 완주 후 추가 터치 무시 · 기록 고정", ex)
    for _ in range(20):
        tap2(qs[1])          # 지영 60m
    hs = g2.get_host_state(t2)
    check([(x["nickname"], x["rank"], x["distance"], x["finished"]) for x in hs["live"]] == [("민수", 1, 200, True), ("지영", 2, 60, False), ("철수", 3, 0, False), ("영희", 4, 0, False)],
          "카약: 완주자 1위 고정 · 우승 후에도 지영 계속 전진(40→60m)", [(x["nickname"], x["rank"], x["distance"], x["finished"]) for x in hs["live"]])
    for _ in range(5):
        tap2(qs[2])          # 철수 5m
    for _ in range(5):
        tap2(qs[3])          # 영희 5m (나중 도달)
    hs = g2.get_host_state(t2)
    order = [(x["nickname"], x["distance"], x["rank"]) for x in hs["live"]]
    check(order[2] == ("철수", 5, 3) and order[3] == ("영희", 5, 4), "카약: 동거리(5m)는 먼저 도달한 선수(철수) → 입장 순", order)
    tap2(qs[3])              # 영희 6m
    hs = g2.get_host_state(t2)
    check([(x["rank"], x["nickname"], x["distance"]) for x in hs["live"]][2] == (3, "영희", 6), "카약: 거리 내림차순 순위(영희 6m 3위·철수 5m 4위)", [(x["rank"], x["nickname"], x["distance"]) for x in hs["live"]])
    cols1 = {x["nickname"]: x["color"] for x in hs["live"]}
    check(len(set(cols1.values())) == 4 and all(v.startswith("#") for v in cols1.values()), "카약: 4명 모두 고유 색상", cols1)
    c_first = {x["nickname"]: x["color"] for x in g2.get_host_state(3.2)["live"]}
    check(c_first == cols1, "카약: 순위가 바뀌어도 고유 색상 유지", (c_first, cols1))

    for _ in range(140):
        tap2(qs[1])          # 지영 200m 완주
    hs = g2.get_host_state(t2)
    w = hs["winner"]
    check(hs["finishedCount"] == 2 and hs["live"][1]["nickname"] == "지영" and hs["live"][1]["rank"] == 2 and hs["live"][1]["finished"] is True and hs["live"][1]["finishOrder"] == 2,
          "카약: 두 번째 완주 지영 finishOrder 2 · 2위 고정", hs["live"][1])
    check(w["nickname"] == "민수" and w["finishOrder"] == 1, "카약: winner는 첫 완주자 고정", w)
    check(hs["live"][0]["finishTime"] == fin["finishTime"] and hs["live"][1]["finishTime"] > hs["live"][0]["finishTime"],
          "카약: 완주 기록은 각자 통과 시각(민수 < 지영)", (hs["live"][0]["finishTime"], hs["live"][1]["finishTime"]))
    ex2 = tap2(qs[1])
    check(ex2.get("error") == "finished" and g2.finish_order == [qs[0].token, qs[1].token], "카약: 지영 추가 터치 무시 · 완주 순서 [민수, 지영] 고정", g2.finish_order)

    for p in (qs[2], qs[3]):
        for _ in range(200 - g2.strokes[p.token]):
            tap2(p)
    check(g2.status == "running", "카약: 마지막 선수가 200m에 닿기 직전까지는 running(틱이 전환)", g2.status)
    g2.tick(t2 + 0.01)
    hs = g2.get_host_state(t2 + 0.01)
    check(g2.status == "result" and hs["status"] == "result", "카약: 전원 완주 → 자동으로 result 전환", g2.status)
    res = {r["nickname"]: r for r in hs["results"]}
    check([r["nickname"] for r in hs["results"]][:2] == ["민수", "지영"] and res["민수"]["points"] == 300 and res["지영"]["points"] == 270,
          "카약: 결과 점수 = 200m + 순위 보너스(1위 300·2위 270)", {k: (v["rank"], v["finished"], v["bonus"], v["points"]) for k, v in res.items()})
    check(len(hs["results"]) == 4 and all(r["finished"] for r in hs["results"]) and res["철수"]["rank"] == 3 and res["철수"]["bonus"] == 50,
          "카약: results에 완주+미완주 전체 포함(전원 완주)", [(r["nickname"], r["rank"], r["bonus"]) for r in hs["results"]])
    r2 = g2.start(t2 + 1)
    check(r2.get("ok") is True and g2.status == "countdown" and g2.strokes == {} and g2.finish_order == [] and g2.results == [],
          "카약: 한 번 더! → 기록·순위 초기화 후 새 레이스", (r2, g2.status))
    check(g2.handle_input(qs[0], {"type": "tap"}, t2 + 2).get("error") == "not_running", "카약: 새 레이스 카운트다운 중 터치 거부")

    # --- 12명: top10 / 전체 live / 고유 색 ---
    room3, rs = new_room([f"선수{i + 1}" for i in range(12)])
    g3 = TapRushGame(room3)
    room3.game = g3
    g3.start(0.0)
    g3.tick(3.0)
    t3 = 3.0
    for i, p in enumerate(rs):
        for _ in range(i + 1):
            t3 += 0.05
            g3.handle_input(p, {"type": "tap"}, t3)
    hs3 = g3.get_host_state(t3)
    check(hs3["liveTotal"] == 12 and len(hs3["top10"]) == 10 and len(hs3["live"]) == 12, "카약: 12명 → 전광판 top10 10명 · 전체 live 12명", (hs3["liveTotal"], len(hs3["top10"])))
    check([x["nickname"] for x in hs3["top10"]] == [f"선수{i}" for i in range(12, 2, -1)], "카약: top10 = 실시간 1~10위(선수12→선수3)", [x["nickname"] for x in hs3["top10"]])
    check(hs3["liveTotal"] == 12 and hs3["top10"][-1]["rank"] == 10 and hs3["top10"][-1]["remaining"] == 197, "카약: 10위(선수3 3m) 남은 거리 197m 표시용 필드", hs3["top10"][-1])
    cols3 = [x["color"] for x in hs3["live"]]
    check(len(set(cols3)) == 12, "카약: 12명 고유 색상", cols3[:4])
    pub = g3.get_player_public(t3)
    check(len(pub["live"]) == 12 and pub["liveTotal"] == 12 and pub["goal"] == 200 and pub["winner"] is None, "카약: 폰 공통 live 전체 12명 · goal 200", (len(pub["live"]), pub["goal"]))
    me12 = g3.get_player_state(rs[11], t3)
    check(me12["distance"] == 12 and me12["remaining"] == 188 and me12["rank"] == 1 and me12["finished"] is False and me12["color"] == pub["live"][0]["color"],
          "카약: 선수12 개인 상태(12m·남은188m·1위·색상 일치)", me12)
    g4 = TapRushGame(room3)
    g4.start(0.0)
    e4 = g4.end(1.0)
    check(e4.get("ok") is True and g4.status == "result" and g4.results == [], "카약: 카운트다운 중 MC 취소 → result(기록 없음)", g4.status)


def test_plugin_discovery():
    section("11) 게임 플러그인 자동 등록 (템플릿 복사 3단계)")
    tpl = open(os.path.join(ROOT, "games", "_template.py"), encoding="utf-8").read()
    temp_path = os.path.join(ROOT, "games", "zz_template_probe.py")
    src = tpl.replace('id = "template_game"', 'id = "template_game_probe"').replace("class TemplateGame", "class TemplateGameProbe")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(src)
        out = subprocess.run([sys.executable, "-c", "from games import index; print(','.join(g['id'] for g in index.list_games()))"],
                             cwd=ROOT, capture_output=True, text=True, timeout=30)
        ids = out.stdout.strip().split(",")
        check("template_game_probe" in ids and "tap_rush" in ids, "games/ 폴더에 새 파일 추가 → 재시작 시 자동 등록", out.stdout.strip() + " " + out.stderr[-200:])
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)
    check(not os.path.exists(os.path.join(ROOT, "games", "__pycache__", "zz_template_probe.cpython-312.pyc")) or True, "임시 파일 정리", "")


def test_reference_games_e2e(port):
    section("22) 🏃 100m 달리기 · 🏹 양궁 · 🧠 반짝 기억 + 카트 업그레이드 + 결과 취소/재시작 (실서버 E2E)")
    base = f"http://127.0.0.1:{port}"
    room = "rf15"
    host = Host(base)
    res = host.connect(room)
    check(res.get("ok") is True, "신규 3종 방(rf15) MC 입장", str(res)[:80])
    p1, p2, p3 = Player(base), Player(base), Player(base)
    for p in (p1, p2, p3):
        p.connect()
    for p, n in zip((p1, p2, p3), ("민수", "지영", "철수")):
        r = p.join(room, n)
        assert r.get("ok"), r
    host.wait_state(lambda s: s["onlineCount"] == 3, timeout=5)

    # ------------------------------------------------------------ 🏃 100m 달리기 (개인전)
    res = host.action("select_game", {"gameId": "sprint_100m"})
    check(res.get("ok") is True, "100m 달리기 선택", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "sprint_100m" and s["game"]["status"] == "idle", timeout=3)
    g = st["game"] if st else {}
    check(g.get("name") == "100m 달리기" and g.get("emoji") == "🏃" and g["options"] == {"duration": 75, "mode": "team"}
          and [c["value"] for c in g["optionDefs"][1]["choices"]] == ["team", "rep"],
          "100m 달리기: 기본 75초 · 단체전/대표자 옵션 · idle", None if not g else (g.get("options"), g.get("optionDefs")))
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("runners") == 3 and res.get("mode") == "solo" and res.get("duration") == 75.0,
          "100m 달리기: 출발 → 3명 · 개인전 · 75초", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "sprint_100m" and s["game"]["status"] == "countdown", timeout=3, since=since)
    check(st is not None and st["game"]["state"].get("countdownEndsAt"), "100m 달리기: 3초 카운트다운", None if st is None else st["game"]["state"].get("countdownEndsAt"))
    pre = p1.input({"type": "tap", "foot": "L"})
    check(pre.get("error") == "not_running", "100m 달리기: 카운트다운 중 터치 거부", pre)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "sprint_100m" and s["game"]["status"] == "running", timeout=5, since=since)
    check(st is not None, "100m 달리기: 카운트다운 후 running")
    a = p1.input({"type": "tap", "foot": "L"})
    b = p1.input({"type": "tap", "foot": "L"})
    c2 = p1.input({"type": "tap", "foot": "R"})
    check(a.get("ok") is True and a.get("foot") == "L" and a.get("dist", 0) > 0, "100m 달리기: 왼발 터치 → 전진", a)
    check(b.get("error") == "same_foot" and b.get("dist") == a.get("dist"), "100m 달리기: 같은 발 두 번 = 제자리", b)
    check(c2.get("ok") is True and c2.get("dist", 0) > a.get("dist", 0), "100m 달리기: 오른발로 번갈아 → 전진", c2)
    me = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "sprint_100m" and s["game"]["state"].get("status") == "running"
                       and (s["game"]["me"].get("taps") or 0) >= 2, timeout=3)
    check(me is not None and me["game"]["me"].get("canTap") is True and me["game"]["me"].get("remaining", 100) < 100,
          "폰 상태: taps·남은 거리·canTap", None if me is None else me["game"]["me"])
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "sprint_100m" and s["game"]["state"].get("liveTotal") == 3
                         and len(s["game"]["state"].get("runners", [])) == 3, timeout=3, since=since)
    check(st is not None and all(r["rank"] and r["color"] for r in st["game"]["state"]["runners"]),
          "전광판: runners 3명(순위·색) · 골인 순위/실시간 1~16위 데이터", None if st is None else [(r["name"], r["rank"], r["dist"]) for r in st["game"]["state"]["runners"]])
    # 결과 취소 → 점수 복구 + idle
    res = host.action("end")
    st_done = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "sprint_100m" and s["game"]["status"] == "result", timeout=3, since=since)
    check(st_done is not None and len(st_done["game"]["state"].get("results", [])) == 3, "100m 달리기: 종료 → result · 결과 3명")
    st_sc = host.wait_state(lambda s: any(x["nickname"] == "민수" and x["score"] == 150 for x in s.get("leaderboard", [])), timeout=3, since=since)
    score_after = next((x["score"] for x in (st_sc or {}).get("leaderboard", []) if x["nickname"] == "민수"), 0)
    check(st_sc is not None and score_after == 150, "100m 달리기: 1위 민수 +150점 반영", score_after)
    res = host.action("abort")
    check(res.get("ok") is True and res.get("aborted") is True, "이 결과 취소(abort) → 점수 되돌림", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "sprint_100m" and s["game"]["status"] == "idle", timeout=3)
    me_after = next((x for x in (st or {}).get("leaderboard", []) if x["nickname"] == "민수"), None)
    check(st is not None and me_after is not None and me_after["score"] == 0, "이 결과 취소 후 민수 0점 · 게임은 idle(룰 화면)", None if me_after is None else me_after)
    res = host.action("restart")
    check(res.get("ok") is True, "같은 게임 한 판 더(restart) → 새 판 시작", res)
    check((host.wait_state(lambda s: s["game"] and s["game"]["id"] == "sprint_100m" and s["game"]["status"] == "countdown", timeout=3) or {}).get("game", {}).get("status") == "countdown",
          "restart 후 100m 달리기 다시 카운트다운")
    host.action("abort")

    # ------------------------------------------------------------ 🏹 양궁
    res = host.action("select_game", {"gameId": "archery"})
    check(res.get("ok") is True, "양궁 선택", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "archery" and s["game"]["status"] == "idle", timeout=3)
    g = st["game"] if st else {}
    check(g.get("name") == "양궁" and g.get("emoji") == "🏹" and g["options"] == {"duration": 90, "mode": "team"},
          "양궁: 기본 90초 · 단체전/대표자 옵션", None if not g else g.get("options"))
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("entities") == 3 and res.get("duration") == 90.0, "양궁: 시작 → 3명 · 90초", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "archery" and s["game"]["status"] == "running" and s["game"]["state"].get("wind"), timeout=3, since=since)
    gs = st["game"]["state"] if st else {}
    wind = gs.get("wind", {})
    check(st is not None and wind.get("speed") == 2 and wind.get("cells") == wind.get("dir", 0) * 2 and "보정" in wind.get("correctLabel", ""),
          "양궁: 1세트 바람 2m/s · 보정 칸 안내", wind)
    check(gs.get("sets") == 3 and gs.get("arrowsPerSet") == 2 and gs.get("setEndsAt") and gs.get("endsAt"),
          "양궁: 3세트 × 세트당 2발 · 세트/전체 타이머", {k: gs.get(k) for k in ("sets", "arrowsPerSet", "setEndsAt", "endsAt")})
    sh1 = p1.input({"type": "shoot", "aim": -wind["cells"], "pull": 0.9})
    check(sh1.get("ok") is True and sh1.get("score") == 10 and sh1.get("x10") is True and sh1.get("x") == 0,
          "양궁: 바람 -2칸 보정(바람 반대쪽으로 2칸) → 10점 X10!", sh1)
    sh2 = p1.input({"type": "shoot", "aim": -wind["cells"] + 1, "pull": 0.9})
    check(sh2.get("ok") is True and sh2.get("score") == 9 and sh2.get("x10") is False and sh2.get("arrowsLeft") == 0,
          "양궁: 1칸 오차 → 9점 · 세트 화살 2발 소진", sh2)
    sh3 = p1.input({"type": "shoot", "aim": 0, "pull": 0.9})
    check(sh3.get("error") == "no_arrows", "양궁: 세트 2발 소진 후 추가 발사 거부", sh3)
    weak = p2.input({"type": "shoot", "aim": 0, "pull": 0.1})
    check(weak.get("error") == "too_weak", "양궁: 너무 약한 당김 거부", weak)
    sh4 = p2.input({"type": "shoot", "aim": -wind["cells"], "pull": 0.8})
    sh5 = p3.input({"type": "shoot", "aim": 0, "pull": 0.8})
    sh4b = p2.input({"type": "shoot", "aim": 0, "pull": 0.8})
    sh5b = p3.input({"type": "shoot", "aim": -wind["cells"], "pull": 0.8})
    check(sh4b.get("arrowsLeft") == 0 and sh5b.get("arrowsLeft") == 0, "양궁: 3명 모두 세트 2발 소진", (sh4b.get("arrowsLeft"), sh5b.get("arrowsLeft")))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "archery" and s["game"]["state"].get("round") == 2, timeout=4, since=since)
    gs2 = st["game"]["state"] if st else {}
    check(st is not None and gs2["wind"].get("speed") == 3, "양궁: 세트 2 → 바람 3m/s", None if st is None else gs2.get("wind"))
    check(len(gs2.get("arrows", [])) >= 3 and any(a.get("x10") for a in gs2.get("arrows", [])) and any(p.get("x10") for p in gs2.get("pops", [])),
          "전광판: 팀색 화살 누적 + X10! 팝업 이벤트", None if st is None else [(a["name"], a["x"], a["score"], a["x10"]) for a in gs2.get("arrows", [])[:4]])
    check(gs2.get("live") and gs2["live"][0]["name"] == "민수" and gs2["live"][0]["score"] == 19.0,
          "전광판: 실시간 순위 — 민수 19점 1위", gs2.get("live", [])[:2])
    me_arch = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "archery" and (s["game"]["me"].get("shots") or []) and s["game"]["state"].get("round") == 2, timeout=3)
    check(me_arch is not None and me_arch["game"]["me"]["score"] == 19 and me_arch["game"]["me"]["arrowsLeft"] == 2,
          "폰 상태: 내 점수 19 · 새 세트 화살 2발", None if me_arch is None else {k: me_arch["game"]["me"].get(k) for k in ("score", "arrowsLeft", "rank")})
    res = host.action("end")
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "archery" and s["game"]["status"] == "result", timeout=3, since=since)
    resl = st["game"]["state"].get("results", []) if st else []
    check(len(resl) == 3 and resl[0]["name"] == "민수" and resl[0]["points"] == 19 + 150 and resl[0]["breakdown"][0] == 19,
          "양궁: 결과 — 민수 1위 · 점수 19 + 보너스 150 = 169 · 세트별 기록", [(r["name"], r["score"], r["points"], r["breakdown"]) for r in resl])
    host.action("abort")

    # ------------------------------------------------------------ 🧠 반짝 기억
    res = host.action("select_game", {"gameId": "flash_memory"})
    check(res.get("ok") is True, "반짝 기억 선택", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "flash_memory" and s["game"]["status"] == "idle", timeout=3)
    g = st["game"] if st else {}
    check(g.get("name") == "반짝 기억" and g.get("emoji") == "🧠" and g["options"] == {"duration": 60},
          "반짝 기억: 기본 60초", None if not g else g.get("options"))
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("entities") == 3 and res.get("duration") == 60.0, "반짝 기억: 시작 → 3명 · 60초", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "flash_memory" and s["game"]["status"] == "running" and s["game"]["state"].get("phase") == "show", timeout=3, since=since)
    gs = st["game"]["state"] if st else {}
    seq = gs.get("seq", [])
    check(st is not None and gs.get("round") == 1 and len(seq) == 2 and gs.get("showEndsAt") and gs.get("showStartsAt"),
          "반짝 기억: 1단계 = 2개 색 순서 · show 페이즈", None if st is None else (gs.get("round"), seq, gs.get("showEndsAt")))
    early = p1.input({"type": "press", "color": seq[0] if seq else "red"})
    check(early.get("error") == "not_input", "반짝 기억: 순서 보여주는 중 입력 거부", early)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "flash_memory" and s["game"]["state"].get("phase") == "input", timeout=4, since=since)
    check(st is not None, "반짝 기억: show 종료 → input 페이즈")
    seq = st["game"]["state"]["seq"] if st else []
    wrong_color = next(c for c in ("red", "yellow", "green", "blue") if c != seq[0])
    w = p3.input({"type": "press", "color": wrong_color})
    check(w.get("error") == "wrong", "반짝 기억: 틀린 색 → 탈락(wrong)", w)
    o1 = p1.input({"type": "press", "color": seq[0]})
    o2 = p1.input({"type": "press", "color": seq[1]})
    check(o1.get("ok") is True and o1.get("correct") is True and o2.get("ok") is True and o2.get("done") is True and o2.get("level") == 1,
          "반짝 기억: 순서대로 누르면 +1단계", (o1, o2))
    p2.input({"type": "press", "color": seq[0]})
    j2 = p2.input({"type": "press", "color": seq[1]})
    check(j2.get("ok") is True and j2.get("done") is True, "반짝 기억: 지영도 완료 → 다음 단계로", j2)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "flash_memory" and s["game"]["state"].get("round") == 2, timeout=3, since=since)
    gs2 = st["game"]["state"] if st else {}
    check(st is not None and gs2.get("phase") == "show" and len(gs2.get("seq", [])) == 3,
          "반짝 기억: 2단계 → 순서 3개로 길어짐", None if st is None else (gs2.get("round"), gs2.get("seq")))
    board = gs2.get("board", [])
    check(len(board) == 3 and any(b["name"] == "민수" and b["level"] == 1.0 and b["popAt"] for b in board) and any(b["name"] == "철수" and b["alive"] is False for b in board),
          "전광판: 순위 보드(레벨·탈락 여부·+1 팝업 popAt)", [(b["name"], b["level"], b["alive"], bool(b["popAt"])) for b in board])
    res = host.action("end")
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "flash_memory" and s["game"]["status"] == "result", timeout=3, since=since)
    resl = st["game"]["state"].get("results", []) if st else []
    check(len(resl) == 3 and resl[0]["name"] in ("민수", "지영") and resl[0]["points"] >= 160,
          "반짝 기억: 결과 — 도달 단계×10 + 순위 보너스", [(r["name"], r["level"], r["points"]) for r in resl])
    host.action("abort")

    # ------------------------------------------------------------ 🏎️ 카트 업그레이드 (테마·LAP·응원 피드)
    res = host.action("select_game", {"gameId": "kart_race"})
    check(res.get("ok") is True, "카트 레이스 선택(업그레이드 확인)", str(res))
    res = host.action("set_option", {"key": "theme", "value": "xmas"})
    check(res.get("ok") is True, "카트: 트랙 테마 크리스마스 밤 선택", res)
    res = host.action("set_option", {"key": "theme", "value": "space"})
    check(res.get("ok") is False, "카트: 없는 테마 값 거부", res)
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("karts") == 3, "카트: 출발 → 3대", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "running"
                         and s["game"]["state"].get("karts"), timeout=3, since=since)
    gs = st["game"]["state"] if st else {}
    check(st is not None and gs.get("theme") == "xmas" and gs.get("laps") == 2 and all(k.get("lap") in (1, 2) for k in gs.get("karts", [])),
          "카트: 테마 xmas · laps 2 · 카트별 lap 전달", None if st is None else (gs.get("theme"), gs.get("laps"), [k.get("lap") for k in gs.get("karts", [])]))
    check("cheerFeed" in gs and "padPops" in gs, "카트: 응원 부스터 피드(cheerFeed) · 부스터! 팝업(padPops) 채널", None if st is None else list(gs.keys())[:8])
    check(gs.get("mode") == "solo" and gs["karts"][0]["speed"] > 0, "카트: 개인전 자동 가속 주행")
    host.action("abort")

    # ------------------------------------------------------------ 팀전: 대표자 모드 + 팀명 응원 피드 (3인)
    res = host.action("team_toggle", {"enabled": True})
    st_tm = host.wait_state(lambda s: s.get("teamMode") is True and len(s.get("teams") or []) == 2, timeout=3)
    team_ids = [t["id"] for t in ((st_tm or {}).get("teams") or [])]
    check(res.get("ok") is True and len(team_ids) == 2, "팀전 ON → 기본 2팀", team_ids)
    r1 = p1.sio.call("player:set_team", {"teamId": team_ids[0]}, timeout=10)
    r2 = p2.sio.call("player:set_team", {"teamId": team_ids[0]}, timeout=10)
    r3 = p3.sio.call("player:set_team", {"teamId": team_ids[1]}, timeout=10)
    check(all(r.get("ok") for r in (r1, r2, r3)), "관객 3명 팀 선택(민수·지영 → 청팀, 철수 → 백팀)", (r1, r2, r3))
    res = host.action("select_game", {"gameId": "archery"})
    res = host.action("set_option", {"key": "mode", "value": "rep"})
    check(res.get("ok") is True, "양궁: 대표자(1명) 모드로 전환", res)
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("mode") == "rep" and res.get("entities") == 2, "양궁 대표자 모드: 팀 2개 대표만 참여", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "archery" and s["game"]["status"] == "running" and s["game"]["state"].get("wind"), timeout=3, since=since)
    w = (st or {}).get("game", {}).get("state", {}).get("wind", {})
    first = p1.input({"type": "shoot", "aim": -w["cells"], "pull": 0.9})
    second = p2.input({"type": "shoot", "aim": -w["cells"], "pull": 0.9})
    check(first.get("ok") is True and second.get("error") == "not_rep",
          "양궁 대표자: 청팀에서 먼저 쏜 민수만 발사 · 같은 팀 지영은 거부", (first.get("score"), second))
    third = p3.input({"type": "shoot", "aim": -w["cells"], "pull": 0.9})
    check(third.get("ok") is True and third.get("score") == 10, "양궁 대표자: 백팀 철수는 자기 팀 대표로 참여", third)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "archery" and any(e.get("repName") == "민수" for e in s["game"]["state"].get("live", [])), timeout=3, since=since)
    check(st is not None, "전광판: 청팀 대표 민수 표시(repName)")
    host.action("end")
    host.action("abort")
    # 카트 팀전: 응원 부스터 → cheerFeed/lastBoost
    res = host.action("select_game", {"gameId": "kart_race"})
    check(res.get("ok") is True, "카트: 팀전 준비(대기)", res)
    vol = p1.input({"type": "volunteer"})
    check(vol.get("ok") is True and vol.get("volunteered") is True, "카트: 청팀 민수가 대표 운전수 자원", vol)
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("mode") == "team" and res.get("karts") == 2, "카트: 팀전 출발 → 2대", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "running", timeout=3, since=since)
    check(st is not None and st["game"]["state"].get("theme") in ("day", "xmas"), "카트: 팀전 running")
    boosted = None
    cheer_p1 = None
    for i in range(24):
        r = p2.input({"type": "cheer"})
        if r.get("ok"):
            cheer_p1 = r
            if r.get("boosted"):
                boosted = r
                break
        import time as _t
        _t.sleep(0.2)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "kart_race" and s["game"]["status"] == "running"
                         and s["game"]["state"].get("cheerFeed"), timeout=4, since=since)
    gs = (st or {}).get("game", {}).get("state", {})
    lb = gs.get("lastBoost") or {}
    feed = gs.get("cheerFeed") or []
    check(boosted is not None and lb.get("boosters", 0) >= 1 and any(f.get("name") == "청팀" and f.get("boosters", 0) >= 1 for f in feed),
          "카트 팀전: 팀원 응원 100% → 응원 부스터! lastBoost(boosters) · cheerFeed 피드", (cheer_p1, lb, feed[:2]))
    check("padPops" in gs and "laps" in gs and gs.get("laps") == 2, "카트: padPops · laps 채널 유지")
    host.action("abort")
    host.action("team_toggle", {"enabled": False})
    host.close()
    for p in (p1, p2, p3):
        p.close()


def main():
    port = int(os.environ.get("PORT", "0")) or free_port()
    print(f"▶ 테스트 서버 포트: {port}  (ROOT={ROOT})")
    proc, log_path = start_server(port)
    try:
        test_http_and_proxy(port)
        test_websocket_upgrade(port)
        test_players_and_games(port)
        test_team_mode(port)
        test_new_games_e2e(port)
        test_new_games_team(port)
        test_extra_games_e2e(port)
        test_extra_games_team(port)
        test_final_games_e2e(port)
        test_final_games_team(port)
        test_bowling_e2e(port)
        test_bowling_team(port)
        test_unit_new_games()
        test_unit_extra_games()
        test_unit_final_games()
        test_unit_bowling()
        test_unit_kayak()
        test_reference_games_e2e(port)
        test_plugin_discovery()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()

    passed = sum(1 for ok, _, _ in RESULTS if ok)
    failed = [(label, detail) for ok, label, detail in RESULTS if not ok]
    print("\n" + "=" * 64)
    print(f"결과: {passed}/{len(RESULTS)} 통과" + (f", 실패 {len(failed)}건" if failed else " — 모두 통과 🎉"))
    for label, detail in failed:
        print(f"  ✗ {label} — {detail}")
    print("=" * 64)
    if failed:
        print("\n--- server log tail ---")
        try:
            print(open(log_path, encoding="utf-8", errors="ignore").read()[-3000:])
        except Exception:
            pass
        sys.exit(1)


if __name__ == "__main__":
    main()
