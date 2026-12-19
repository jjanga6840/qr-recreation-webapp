#!/usr/bin/env python3
"""실제 브라우저(Playwright + Chromium)로 무대·관객 화면을 조작하며 UI를 검증하고 스크린샷을 찍는다.

준비물 (개발/검증용, 앱 실행에는 필요 없음):
    pip install playwright
    CHROME_BIN=/경로/chrome-headless-shell python tests/ui_preview.py
    (또는 playwright install chromium 후 CHROME_BIN 생략)

결과물:
    screenshots/ 폴더에 단계별 PNG
    preview-host.png  — 무대 전광판 대표 스크린샷 (1920×1080)
    preview-play.png  — 관객 폰 대표 스크린샷 (390×844 @2x)

기본 사용법:
    python tests/ui_preview.py
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOTS = os.path.join(ROOT, "screenshots")
os.makedirs(SHOTS, exist_ok=True)

RESULTS = []


def check(cond, label, detail=""):
    RESULTS.append((bool(cond), label, str(detail)))
    print(f"  [{'PASS' if cond else 'FAIL'}] {label}" + (f" — {detail}" if detail and not cond else ""))
    return bool(cond)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def wait_http(url, timeout=15):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(url, timeout=1) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.2)
    return False


def main():
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        print("Playwright가 없어 UI 스크린샷을 건너뜁니다:", exc)
        return 0

    chrome = os.environ.get("CHROME_BIN", "")
    if not chrome:
        # playwright install chromium 로 받은 기본 브라우저 사용
        chrome = None
    elif not os.path.exists(chrome):
        print("CHROME_BIN 경로를 찾을 수 없습니다:", chrome)
        return 1

    port = int(os.environ.get("PORT", "0")) or free_port()
    env = dict(os.environ, PORT=str(port), ROOM_CODE="4829", PYTHONUNBUFFERED="1")
    log_path = "/tmp/qrr_ui_server.log"
    log = open(log_path, "w")
    proc = subprocess.Popen([sys.executable, "app.py"], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    if not wait_http(f"{base}/healthz"):
        print("서버 시작 실패:\n", open(log_path).read()[-2000:])
        proc.kill()
        return 1
    print(f"▶ UI 검증 서버: {base}")

    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                executable_path=chrome,
                headless=True,
                args=["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--font-render-hinting=none"],
            )

            # ---------------------------------------------------------- HOST
            hctx = browser.new_context(viewport={"width": 1920, "height": 1080}, device_scale_factor=1, locale="ko-KR")
            host = hctx.new_page()
            host.on("dialog", lambda d: d.accept())
            host.on("pageerror", lambda e: errors.append(f"host pageerror: {e}"))
            host.on("console", lambda m: errors.append(f"host console: {m.text}") if m.type == "error" else None)
            host.goto(f"{base}/host?room=4829", wait_until="load")
            host.wait_for_selector(".game-card", timeout=8000)
            host.wait_for_function("() => window.__qrr && window.__qrr.getState()", timeout=8000)
            host.wait_for_timeout(1800)
            transport_host = host.evaluate("() => window.__qrr.getSocket().io.engine.transport.name")
            check(transport_host == "websocket", "무대 화면 Socket.IO: polling → websocket 자동 업그레이드", transport_host)

            host_qr_ok = host.evaluate("() => { const i = document.querySelector('.qr-frame img'); return !!(i && i.complete && i.naturalWidth > 0); }")
            check(host_qr_ok, "무대 화면 QR 이미지 렌더링", host_qr_ok)
            join_url = host.evaluate("() => window.__BOOT__.joinUrl")
            print("   · QR에 들어간 참가 URL:", join_url)

            # QR 코드를 그림으로 저장 → 실제로 디코딩해서 URL 검증
            qr_png = os.path.join(SHOTS, "qr-decoded.png")
            qr_box = host.locator(".qr-frame img").bounding_box()
            host.screenshot(path=qr_png, clip=qr_box)
            try:
                import zxingcpp
                from PIL import Image
                res = zxingcpp.read_barcodes(Image.open(qr_png))
                decoded = res[0].text if res else ""
                check(decoded == join_url, "QR 코드 디코딩 결과 = 참가 URL", f"decoded={decoded!r}")
            except Exception as exc:
                print("   · (zxingcpp 없음 — QR 디코딩 검증 생략:", exc, ")")

            # ------------------------------------------------------- PLAYERS
            nicks = ["정현", "민지", "준호", "수빈", "하늘", "도윤"]
            players = []
            for nick in nicks:
                pctx = browser.new_context(
                    viewport={"width": 390, "height": 844}, device_scale_factor=2,
                    is_mobile=True, has_touch=True, locale="ko-KR",
                )
                page = pctx.new_page()
                page.on("pageerror", lambda e, n=nick: errors.append(f"{n} pageerror: {e}"))
                page.on("console", lambda m, n=nick: errors.append(f"{n} console: {m.text}") if m.type == "error" else None)
                page.goto(f"{base}/play?room=4829", wait_until="load")
                page.wait_for_selector("#nickInput", timeout=8000)
                page.fill("#nickInput", nick)
                page.click("#joinBtn")
                page.wait_for_selector("#view-main:not(.hidden)", timeout=8000)
                page.wait_for_function("() => window.__qrr && window.__qrr.getSocket() && window.__qrr.getSocket().connected", timeout=8000)
                players.append(page)
            print("   · 6명 입장 완료")
            host.wait_for_function("() => document.getElementById('onlineCount').textContent === '6'", timeout=8000)
            host.wait_for_timeout(600)
            transport_player = players[0].evaluate("() => window.__qrr.getSocket().io.engine.transport.name")
            check(transport_player == "websocket", "관객 폰 Socket.IO: polling → websocket 자동 업그레이드", transport_player)

            # 로비 스크린샷
            host.screenshot(path=os.path.join(SHOTS, "host-01-lobby.png"))

            # ------------------------------------------------------ DANMAKU
            msgs = ["정현: 다 같이 즐겨요! 🎉", "민지: 무대 최고!! 🔥", "준호: 오늘 이기고 간다 💪"]
            for i, (page, text) in enumerate(zip(players[:3], [m.split(": ", 1)[1] for m in msgs])):
                page.fill("#dmInput", text)
                page.click("#dmSend")
                page.wait_for_timeout(150)
            host.wait_for_selector(".dm", timeout=4000)
            host.wait_for_timeout(1300)
            check(host.locator(".dm").count() >= 1, "전광판에 탄막(.dm) 표시", host.locator(".dm").count())
            host.screenshot(path=os.path.join(SHOTS, "host-02-danmaku.png"))
            # 폰 화면(대기 중 + 탄막 입력창)
            players[0].screenshot(path=os.path.join(SHOTS, "play-00-waiting.png"))

            # ------------------------------------------------------ TAP RUSH
            host.click('.game-card[data-game="tap_rush"]')
            host.wait_for_selector('#controls button[data-action="start"]', timeout=4000)
            host.screenshot(path=os.path.join(SHOTS, "host-03-tap-ready.png"))
            host.click('#controls button[data-action="start"]')
            host.wait_for_selector("#countdownOverlay:not(.hidden)", timeout=3000)
            host.screenshot(path=os.path.join(SHOTS, "host-04-tap-countdown.png"))
            for page in players:
                page.wait_for_selector("#tapBtn", timeout=6000)

            taps = [18, 15, 12, 9, 6, 4]
            t0 = time.time()
            # 모두 거의 동시에 연타하도록 번갈아 가며 클릭
            for rnd in range(max(taps)):
                for page, n in zip(players, taps):
                    if rnd < n:
                        try:
                            page.locator("#tapBtn").click(timeout=1500, force=True, delay=0)
                        except Exception:
                            pass
            print(f"   · 광클 {sum(taps)}탭 입력 ({time.time() - t0:.1f}s)")
            players[0].wait_for_timeout(350)
            host.screenshot(path=os.path.join(SHOTS, "host-05-tap-running.png"))
            players[0].screenshot(path=os.path.join(SHOTS, "play-01-tap-running.png"))
            host.wait_for_selector(".result-screen", timeout=13000)
            host.wait_for_timeout(900)
            host.screenshot(path=os.path.join(SHOTS, "host-06-tap-result.png"))
            players[0].wait_for_selector(".p-result-card", timeout=4000)
            players[0].screenshot(path=os.path.join(SHOTS, "play-02-tap-result.png"))
            score0 = players[0].inner_text("#meScore")
            rank0 = players[0].inner_text("#meRank")
            host.wait_for_timeout(300)
            host_score0 = host.locator("#leaderboard .lb-row").first.locator(".lb-score").inner_text()
            check(score0 == host_score0 and str(taps[0] + 100) == score0, "광클 1위 점수: 폰(내 점수)=무대 순위표", f"폰={score0} 무대={host_score0} 기대={taps[0] + 100}")
            check(rank0 == "1", "광클 1위: 폰 화면 내 등수 1위", rank0)

            # ------------------------------------------------------- OX QUIZ
            host.click('.game-card[data-game="ox_quiz"]')
            host.wait_for_selector('#controls button[data-action="start"]', timeout=4000)
            host.click('#controls button[data-action="start"]')
            players[0].wait_for_selector(".ox-btn", timeout=5000)
            host.wait_for_selector(".ox-question", timeout=4000)
            host.wait_for_timeout(1200)
            host.screenshot(path=os.path.join(SHOTS, "host-07-ox-question.png"))
            players[0].screenshot(path=os.path.join(SHOTS, "play-03-ox-question.png"))

            choices = ["true", "false", "true", "false", "true", "true"]
            for page, ch in zip(players, choices):
                try:
                    page.locator(f'.ox-btn[data-ans="{ch}"]').click(timeout=2500)
                except Exception:
                    pass
                page.wait_for_timeout(60)
            players[0].wait_for_selector(".po-answered", timeout=4000)
            players[0].screenshot(path=os.path.join(SHOTS, "play-04-ox-answered.png"))
            host.wait_for_timeout(500)
            host.click('#controls button[data-action="next"]')   # 정답 공개
            host.wait_for_selector(".ox-reveal", timeout=4000)
            host.wait_for_timeout(700)
            host.screenshot(path=os.path.join(SHOTS, "host-08-ox-reveal.png"))
            players[0].wait_for_timeout(500)
            players[0].screenshot(path=os.path.join(SHOTS, "play-05-ox-reveal.png"))

            # -------------------------------------------------- CHOSUNG QUIZ
            host.click('.game-card[data-game="chosung_quiz"]')
            host.wait_for_selector('#controls button[data-action="start"]', timeout=4000)
            host.click('#controls button[data-action="start"]')
            players[0].wait_for_selector("#pcInput", timeout=5000)
            host.wait_for_selector(".cho-chosung", timeout=4000)
            host.wait_for_timeout(800)
            host.screenshot(path=os.path.join(SHOTS, "host-09-chosung-question.png"))
            players[0].screenshot(path=os.path.join(SHOTS, "play-06-chosung-question.png"))
            # 1등 정답
            players[0].fill("#pcInput", "사과")
            players[0].click("#pcSubmit")
            players[0].wait_for_selector(".pc-solved", timeout=4000)
            players[0].screenshot(path=os.path.join(SHOTS, "play-07-chosung-solved.png"))
            host.wait_for_timeout(450)
            host.screenshot(path=os.path.join(SHOTS, "host-10-chosung-solved.png"))
            host.click('#controls button[data-action="next"]')   # 정답 공개
            host.wait_for_selector(".cho-reveal-answer", timeout=4000)
            host.wait_for_timeout(500)
            host.screenshot(path=os.path.join(SHOTS, "host-11-chosung-reveal.png"))

            # ---------------------------------------------------- LUCKY DRAW
            host.click('.game-card[data-game="lucky_draw"]')
            host.wait_for_selector('#controls button[data-action="start"]', timeout=4000)
            host.click('#controls button[data-action="start"]')
            host.wait_for_selector(".slot-machine", timeout=4000)
            host.wait_for_timeout(900)
            host.screenshot(path=os.path.join(SHOTS, "host-12-lucky-rolling.png"))
            host.wait_for_selector(".winner-card", timeout=6000)
            host.wait_for_timeout(900)
            host.screenshot(path=os.path.join(SHOTS, "host-13-lucky-winner.png"))
            winner_pick = None
            for i, page in enumerate(players):
                page.wait_for_timeout(200)
                if page.locator(".plw-title").count() > 0:
                    winner_pick = i
                    page.screenshot(path=os.path.join(SHOTS, "play-08-lucky-won.png"))
                elif page.locator(".pl-dice.dim").count() > 0 and i == (1 if winner_pick == 0 else 0):
                    page.screenshot(path=os.path.join(SHOTS, "play-09-lucky-miss.png"))
            check(winner_pick is not None, "럭키 드로우 당첨자 폰 화면 확인", winner_pick)

            # ------------------------------------------ 최종 로비(QR + 순위 + 탄막)
            host.click("#btnClearGame")
            host.wait_for_selector(".lobby", timeout=4000)
            for page, text in zip(players[1:3], ["축하합니다! 🎊", "또 놀아요!!"]):
                try:
                    page.fill("#dmInput", text)
                    page.click("#dmSend")
                except Exception:
                    pass
                page.wait_for_timeout(150)
            host.wait_for_selector(".dm", timeout=5000)
            host.wait_for_timeout(1500)
            host.screenshot(path=os.path.join(SHOTS, "host-14-final-lobby.png"))

            # 대표 스크린샷 선택
            import shutil
            shutil.copyfile(os.path.join(SHOTS, "host-14-final-lobby.png"), os.path.join(ROOT, "preview-host.png"))
            shutil.copyfile(os.path.join(SHOTS, "play-03-ox-question.png"), os.path.join(ROOT, "preview-play.png"))

            check(len([e for e in errors if "favicon" not in e.lower()]) == 0, "브라우저 콘솔/페이지 오류 없음", "; ".join(errors[:5]))
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()

    passed = sum(1 for ok, _, _ in RESULTS if ok)
    failed = [(l, d) for ok, l, d in RESULTS if not ok]
    print("=" * 64)
    print(f"UI 검증: {passed}/{len(RESULTS)} 통과" + (f", 실패 {len(failed)}" if failed else " — 모두 통과 🎉"))
    for l, d in failed:
        print("  ✗", l, "—", d)
    print("스크린샷:", SHOTS)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
