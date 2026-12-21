/* 🚣 카약 아트 공용 모듈 — 전광판(arcade.js)과 폰(play.js)이 함께 쓰는 카약·패들러·물보라·물결 드로잉.
 * 외부 CDN 없음. window.KayakArt 로 노출한다.
 *
 * 좌표 규칙: 카약은 오른쪽(+x)으로 달린다. 화면 기준 +y 는 아래쪽,
 * 패들러의 왼쪽(포트) = 화면 위(-y), 오른쪽(스타보드) = 화면 아래(+y).
 * 스트로크 주기 c: 1.0 마다 왼쪽·오른쪽 스트로크가 한 번씩 번갈아 들어간다.
 *   c∈[0, .5)  왼쪽 날이 물에 들어가 앞(-50°)→뒤(-130°)로 당겨진다.
 *   c∈[.5, 1)  오른쪽 날이 물에 들어가 앞→뒤로 당겨진다.
 */
window.KayakArt = (() => {
  const { sin, cos, PI, abs, min, max, round, random, atan2 } = Math
  const tau = PI * 2
  const clamp = (x, a = 0, b = 1) => max(a, min(b, x))

  function parse(col) {
    let h = String(col || '#38bdf8').trim().replace('#', '')
    if (h.length === 3) h = h.split('').map((ch) => ch + ch).join('')
    if (h.length < 6) h = '38bdf8'
    const v = parseInt(h.slice(0, 6), 16)
    if (Number.isNaN(v)) return [56, 189, 248]
    return [(v >> 16) & 255, (v >> 8) & 255, v & 255]
  }
  function rgba(col, a) {
    const [r, g, b] = parse(col)
    return `rgba(${r},${g},${b},${a})`
  }
  function mix(col, target, t) {
    const [r1, g1, b1] = parse(col), [r2, g2, b2] = parse(target)
    return `rgb(${round(r1 + (r2 - r1) * t)},${round(g1 + (g2 - g1) * t)},${round(b1 + (b2 - b1) * t)})`
  }
  const lighten = (col, t) => mix(col, '#ffffff', t)
  const darken = (col, t) => mix(col, '#04121f', t)

  // ---- 패들 기하 ---------------------------------------------------------
  const PIVOT_X = -4          // 패들러 몸통 중심(배 중심 기준 로컬 x)
  const PADDLE_L = 34         // 배 중심에서 날 끝까지
  const SWING = 0.7           // 좌우 스트로크 진폭(라디안, ±40°)
  const BLADE_END_X = PIVOT_X + PADDLE_L * cos(-PI / 2 + SWING)   // ≈ 17.9
  const BLADE_END_Y = PADDLE_L * abs(sin(-PI / 2 + SWING))        // ≈ 26.0

  function paddleGeom(c) {
    const phi = -PI / 2 + SWING * cos(tau * c)
    return { phi, ux: cos(phi), uy: sin(phi) }
  }
  // 스트로크가 시작되는 순간 노가 물에 닿는 지점 (배 중심 기준 로컬 좌표)
  function bladeEntry(side) {
    return { x: BLADE_END_X, y: side === 'left' ? -BLADE_END_Y : BLADE_END_Y }
  }

  // ---- 물결/물보라 파티클 ------------------------------------------------
  function makeFx() { return { ripples: [], splashes: [], rings: [] } }

  function spawnSplash(fx, x, y, k, opts = {}) {
    if (!fx || fx.splashes.length > 480 || fx.rings.length > 80) return
    const boost = !!opts.boost
    const color = opts.color || '#38bdf8'
    const n = boost ? 14 : 7
    for (let i = 0; i < n; i++) {
      const a = (-88 + (random() - 0.5) * 126) * PI / 180
      const sp = (75 + random() * 135) * k * (boost ? 1.55 : 1)
      fx.splashes.push({
        x: x + (random() - 0.5) * 8 * k,
        y: y + (random() - 0.5) * 5 * k,
        vx: cos(a) * sp * 0.78 - 24 * k,
        vy: sin(a) * sp,
        r: (0.9 + random() * 1.7) * k * (boost ? 1.2 : 1),
        life: 0,
        ttl: 0.26 + random() * 0.2,
        col: boost ? (i % 4 ? '#ffe066' : '#ffffff') : (i % 3 ? '#e8fbff' : lighten(color, 0.65)),
        grav: 420 * k,
      })
    }
    fx.rings.push({ x, y, r: 3 * k, maxR: (boost ? 30 : 19) * k, life: 0, ttl: boost ? 0.55 : 0.42 })
  }

  function spawnWake(fx, x, y, k, rate) {
    if (!fx || fx.ripples.length > 110) return
    fx.ripples.push({
      x: x + (random() - 0.5) * 6 * k,
      y: y + (random() - 0.5) * 10 * k,
      r: (2.5 + random() * 2) * k,
      grow: (10 + min(rate || 0, 12) * 1.2) * k,
      life: 0,
      ttl: 0.8 + random() * 0.35,
      alpha: 0.34 + random() * 0.16,
    })
  }

  function stepFx(fx, dt) {
    if (!fx) return
    for (let i = fx.ripples.length - 1; i >= 0; i--) {
      const p = fx.ripples[i]
      p.life += dt
      if (p.life >= p.ttl) fx.ripples.splice(i, 1)
    }
    for (let i = fx.rings.length - 1; i >= 0; i--) {
      const r = fx.rings[i]
      r.life += dt
      if (r.life >= r.ttl) fx.rings.splice(i, 1)
    }
    for (let i = fx.splashes.length - 1; i >= 0; i--) {
      const s = fx.splashes[i]
      s.life += dt
      s.vy += s.grav * dt
      s.x += s.vx * dt
      s.y += s.vy * dt
      if (s.life >= s.ttl) fx.splashes.splice(i, 1)
    }
  }

  function drawRipples(ctx, fx) {
    if (!fx) return
    for (const p of fx.ripples) {
      const q = p.life / p.ttl
      const r = p.r + p.grow * (1 - (1 - q) * (1 - q))
      ctx.beginPath()
      ctx.ellipse(p.x, p.y, r, r * 0.42, 0, 0, tau)
      ctx.lineWidth = 2.2 * (1 - q * 0.5)
      ctx.strokeStyle = `rgba(210, 245, 255, ${(p.alpha * (1 - q)).toFixed(3)})`
      ctx.stroke()
    }
  }

  function drawSplashes(ctx, fx) {
    if (!fx) return
    for (const r of fx.rings) {
      const q = r.life / r.ttl
      const rad = r.r + (r.maxR - r.r) * (1 - (1 - q) * (1 - q))
      ctx.beginPath()
      ctx.ellipse(r.x, r.y, rad, rad * 0.5, 0, 0, tau)
      ctx.lineWidth = 2.4 * (1 - q * 0.6)
      ctx.strokeStyle = `rgba(235, 252, 255, ${(0.7 * (1 - q)).toFixed(3)})`
      ctx.stroke()
    }
    const prev = ctx.globalAlpha
    for (const s of fx.splashes) {
      const q = s.life / s.ttl
      ctx.globalAlpha = prev * max(0, 1 - q * q)
      ctx.fillStyle = s.col
      ctx.beginPath()
      ctx.arc(s.x, s.y, max(0.4, s.r * (1 - q * 0.55)), 0, tau)
      ctx.fill()
    }
    ctx.globalAlpha = prev
  }

  // ---- 물결 배경 ---------------------------------------------------------
  function drawWater(ctx, x, y, w, h, t, opts = {}) {
    const g = ctx.createLinearGradient(0, y, 0, y + h)
    g.addColorStop(0, opts.top || '#0a3a5c')
    g.addColorStop(0.45, opts.mid || '#0e567a')
    g.addColorStop(1, opts.bot || '#0b3f61')
    ctx.fillStyle = g
    ctx.fillRect(x, y, w, h)
    ctx.save()
    ctx.beginPath(); ctx.rect(x, y, w, h); ctx.clip()
    // 넓은 물빛 띠
    for (let i = 0; i < 5; i++) {
      const yy = y + h * (0.12 + i * 0.19) + sin(t * 0.7 + i) * 5
      ctx.fillStyle = 'rgba(160, 230, 255, .035)'
      ctx.beginPath()
      ctx.ellipse(x + w * ((i * 0.27 + 0.5) % 1), yy, w * 0.28, h * 0.025 + 4, 0, 0, tau)
      ctx.fill()
    }
    // 흐르는 물결 선
    const flow = opts.flow ?? 26
    const n = max(8, round(w / 38 + h / 70))
    ctx.lineCap = 'round'
    for (let i = 0; i < n; i++) {
      const yy = y + 5 + ((i * 97.3) % (h - 10))
      const len = 20 + (i % 5) * 14
      const speed = flow + (i % 7) * 7
      const span = w + 120
      const xx = x + ((((i * 173.7 - t * speed) % span) + span) % span) - 60
      const wob = sin(t * 1.4 + i * 1.7) * 3.2
      ctx.beginPath()
      ctx.moveTo(xx, yy + wob)
      ctx.quadraticCurveTo(xx + len / 2, yy + wob - 4, xx + len, yy + wob)
      ctx.lineWidth = 1.5 + (i % 3) * 0.8
      ctx.strokeStyle = `rgba(170, 232, 255, ${(0.05 + (i % 4) * 0.022).toFixed(3)})`
      ctx.stroke()
    }
    // 반짝임
    const sn = max(6, round(w * h / 24000))
    for (let i = 0; i < sn; i++) {
      const xx = x + ((i * 173 + t * 9) % w)
      const yy = y + 6 + ((i * 131.7) % max(1, h - 12))
      const a = 0.10 + 0.22 * abs(sin(t * 1.8 + i * 2.3))
      ctx.fillStyle = `rgba(215, 246, 255, ${a.toFixed(3)})`
      ctx.beginPath(); ctx.arc(xx, yy, 1.1 + abs(sin(t * 2 + i)) * 1.2, 0, tau); ctx.fill()
    }
    ctx.restore()
  }

  // ---- 날(블레이드) ------------------------------------------------------
  function drawBlade(ctx, tip, shaftAngle, inWater, color, dir) {
    const cx = tip.x - cos(shaftAngle) * 5 * dir
    const cy = tip.y - sin(shaftAngle) * 5 * dir
    ctx.save()
    ctx.translate(cx, cy)
    ctx.rotate(shaftAngle)
    ctx.beginPath(); ctx.ellipse(0, 0, 8.6, 5.2, 0, 0, tau)
    if (inWater) {
      ctx.fillStyle = 'rgba(190, 240, 255, .30)'; ctx.fill()
      ctx.lineWidth = 1.4; ctx.strokeStyle = 'rgba(230, 250, 255, .65)'; ctx.stroke()
    } else {
      ctx.fillStyle = lighten(color, 0.5); ctx.fill()
      ctx.lineWidth = 1.5; ctx.strokeStyle = 'rgba(6, 20, 34, .55)'; ctx.stroke()
      ctx.beginPath(); ctx.ellipse(0, -1.2, 5.2, 1.7, 0, 0, tau)
      ctx.fillStyle = 'rgba(255,255,255,.55)'; ctx.fill()
    }
    ctx.restore()
  }

  // ---- 카약 + 패들러 (로컬 1배율: 길이 약 100, 선체 폭 27) ----------------
  function drawBoat(ctx, o) {
    const k = o.k || 1
    const color = o.color || '#38bdf8'
    const c = o.c || 0
    const active = !!o.active
    const finished = !!o.finished
    const boost = !!o.boost
    ctx.save()
    ctx.translate(o.x, o.y)
    ctx.scale(k, k)
    ctx.lineCap = 'round'
    ctx.lineJoin = 'round'

    // 수면 위 그림자
    ctx.fillStyle = 'rgba(2, 16, 28, .32)'
    ctx.beginPath(); ctx.ellipse(3, 9, 46, 13.5, 0, 0, tau); ctx.fill()

    // 꼬리 물결(V 웨이크) — 터치 속도에 따라 길이·진하기가 달라진다
    const wake = clamp(o.wake || 0)
    if (wake > 0.02) {
      const wl = 16 + wake * 58
      ctx.lineWidth = 3.4
      for (const s of [-1, 1]) {
        ctx.beginPath()
        ctx.moveTo(-40, s * 4.5)
        ctx.quadraticCurveTo(-40 - wl * 0.55, s * (6 + wl * 0.10), -40 - wl, s * (8 + wl * 0.30))
        ctx.strokeStyle = `rgba(190, 240, 255, ${(0.16 + wake * 0.4).toFixed(3)})`
        ctx.stroke()
      }
    }

    // 선체
    ctx.beginPath()
    ctx.moveTo(53, 0)
    ctx.bezierCurveTo(42, -11, 18, -14, -8, -13.5)
    ctx.bezierCurveTo(-28, -12.5, -44, -7.5, -49, 0)
    ctx.bezierCurveTo(-44, 7.5, -28, 12.5, -8, 13.5)
    ctx.bezierCurveTo(18, 14, 42, 11, 53, 0)
    ctx.closePath()
    const hg = ctx.createLinearGradient(0, -14, 0, 14)
    hg.addColorStop(0, lighten(color, 0.5))
    hg.addColorStop(0.42, color)
    hg.addColorStop(1, darken(color, 0.4))
    if (boost || finished) {
      // shadowBlur 대신 가벼운 발광 타원 (소프트웨어 렌더링 성능 보호)
      ctx.beginPath(); ctx.ellipse(0, 0, 64, 25, 0, 0, tau)
      ctx.fillStyle = boost ? 'rgba(255, 209, 102, .20)' : rgba(color, 0.18); ctx.fill()
    }
    ctx.fillStyle = hg
    ctx.fill()
    ctx.lineWidth = 1.6
    ctx.strokeStyle = 'rgba(4, 16, 28, .6)'
    ctx.stroke()

    // 갑판 하이라이트 · 콕핏 · 앞머리 액센트
    ctx.beginPath()
    ctx.moveTo(46, -2.5)
    ctx.bezierCurveTo(34, -9.5, 10, -11.4, -10, -11)
    ctx.lineWidth = 2.1
    ctx.strokeStyle = 'rgba(255,255,255,.42)'
    ctx.stroke()
    ctx.beginPath(); ctx.ellipse(-3, 0, 18.5, 9, 0, 0, tau)
    ctx.fillStyle = 'rgba(5, 18, 30, .88)'; ctx.fill()
    ctx.lineWidth = 1.6; ctx.strokeStyle = 'rgba(255,255,255,.25)'; ctx.stroke()
    ctx.beginPath(); ctx.moveTo(41, 0); ctx.lineTo(32, -4.6); ctx.lineTo(32, 4.6); ctx.closePath()
    ctx.fillStyle = 'rgba(255,255,255,.9)'; ctx.fill()

    // 패들러 몸통·어깨 — 좌우 스트로크에 맞춰 함께 회전
    const g = paddleGeom(c)
    const swing = cos(tau * c)
    const twist = (active ? 0.40 : 0.22) * swing
    ctx.save()
    ctx.translate(PIVOT_X, 0)
    ctx.rotate(twist)
    ctx.beginPath(); ctx.ellipse(0, 0, 8.8, 12.8, 0, 0, tau)
    ctx.fillStyle = lighten(color, 0.38); ctx.fill()
    ctx.lineWidth = 1.4; ctx.strokeStyle = 'rgba(6, 20, 34, .5)'; ctx.stroke()
    ctx.fillStyle = 'rgba(7, 22, 36, .72)'
    ctx.beginPath(); ctx.roundRect(-6.4, -5.4, 12.8, 4.2, 2.1); ctx.fill()
    ctx.beginPath(); ctx.roundRect(-6.4, 1.2, 12.8, 4.2, 2.1); ctx.fill()
    for (const s of [-1, 1]) {
      ctx.beginPath(); ctx.arc(0, s * 10.4, 4.3, 0, tau)
      ctx.fillStyle = lighten(color, 0.58); ctx.fill()
      ctx.lineWidth = 1.2; ctx.strokeStyle = 'rgba(6, 20, 34, .45)'; ctx.stroke()
    }
    ctx.restore()
    const shTop = { x: PIVOT_X + sin(twist) * 10.4, y: -cos(twist) * 10.4 }
    const shBot = { x: PIVOT_X - sin(twist) * 10.4, y: cos(twist) * 10.4 }

    // 노(패들)
    const L = PADDLE_L
    const tipA = { x: PIVOT_X + g.ux * L, y: g.uy * L }
    const tipB = { x: PIVOT_X - g.ux * L, y: -g.uy * L }
    const shaftAngle = atan2(g.uy, g.ux)
    ctx.beginPath(); ctx.moveTo(tipA.x, tipA.y); ctx.lineTo(tipB.x, tipB.y)
    ctx.lineWidth = 4.8; ctx.strokeStyle = 'rgba(5, 18, 30, .55)'; ctx.stroke()
    ctx.lineWidth = 2.4; ctx.strokeStyle = '#eaf6ff'; ctx.stroke()

    const cyc = ((c % 1) + 1) % 1
    const leftIn = active && cyc >= 0.02 && cyc <= 0.43
    const rightIn = active && cyc >= 0.52 && cyc <= 0.93
    drawBlade(ctx, tipA, shaftAngle, leftIn, color, 1)
    drawBlade(ctx, tipB, shaftAngle, rightIn, color, -1)

    // 팔 (어깨 → 노 손잡이)
    const handA = { x: PIVOT_X + g.ux * 10.8, y: g.uy * 10.8 }
    const handB = { x: PIVOT_X - g.ux * 10.8, y: -g.uy * 10.8 }
    const hands = [handA, handB].sort((a, b) => a.y - b.y)
    ctx.lineWidth = 3.5
    ctx.strokeStyle = lighten(color, 0.66)
    ctx.beginPath(); ctx.moveTo(shTop.x, shTop.y); ctx.lineTo(hands[0].x, hands[0].y); ctx.stroke()
    ctx.beginPath(); ctx.moveTo(shBot.x, shBot.y); ctx.lineTo(hands[1].x, hands[1].y); ctx.stroke()
    for (const hnd of hands) {
      ctx.beginPath(); ctx.arc(hnd.x, hnd.y, 2.7, 0, tau)
      ctx.fillStyle = '#ffd9b8'; ctx.fill()
      ctx.lineWidth = 1; ctx.strokeStyle = 'rgba(6,20,34,.45)'; ctx.stroke()
    }

    // 머리(헬멧)
    ctx.beginPath(); ctx.arc(PIVOT_X + 3.4, 0, 6.5, 0, tau); ctx.fillStyle = '#0b152e'; ctx.fill()
    ctx.beginPath(); ctx.arc(PIVOT_X + 3.4, 0, 5.3, 0, tau); ctx.fillStyle = lighten(color, 0.2); ctx.fill()
    ctx.beginPath(); ctx.arc(PIVOT_X + 1.7, -1.8, 1.9, 0, tau); ctx.fillStyle = 'rgba(255,255,255,.78)'; ctx.fill()

    // 마지막 20m 스퍼트 표시(작은 불꽃)
    if (boost) {
      for (let i = 0; i < 3; i++) {
        const fx = -58 - i * 9 + sin((o.t || 0) * 7 + i) * 1.5
        const fy = (i - 1) * 9
        ctx.beginPath(); ctx.moveTo(fx - 12, fy); ctx.lineTo(fx, fy - 3.6); ctx.lineTo(fx + 3, fy); ctx.lineTo(fx, fy + 3.6); ctx.closePath()
        ctx.fillStyle = `rgba(255, 224, 102, ${0.75 - i * 0.18})`; ctx.fill()
      }
    }

    ctx.restore()
  }

  return {
    clamp, rgba, mix, lighten, darken,
    paddleGeom, bladeEntry,
    makeFx, spawnSplash, spawnWake, stepFx, drawRipples, drawSplashes,
    drawWater, drawBoat,
  }
})()
