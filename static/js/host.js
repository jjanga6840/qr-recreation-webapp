/* 🎮 QR 레크리에이션 — 무대 전광판(/host) 스크립트 */
(() => {
  'use strict';

  const BOOT = window.__BOOT__ || {};
  const ROOM = String(BOOT.room || '4829');
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));

  let state = null;
  let clockOffset = 0;       // 서버 시각 - 내 시계(ms)
  let stageKey = '';
  let lastConfettiKey = '';
  let toastTimer = null;
  let pin = sessionStorage.getItem('qrr_host_pin') || '';
  let rollTimer = null;
  let lbTab = 'team';            // 팀전 ON일 때 오른쪽 순위표 탭 ('team' | 'person')
  let prevTeamMode = false;
  let editingTeamId = null;      // 팀 이름 수정 중인 팀 id
  let teamPanelSig = '';         // 팀 관리 패널 재렌더 판단용 (입력 중 깜빡임 방지)

  const socket = io({
    transports: ['polling', 'websocket'],   // 폴링으로 먼저 붙고 → 가능하면 WebSocket으로 자동 업그레이드
    reconnection: true,
    reconnectionDelay: 400,
    reconnectionDelayMax: 3000,
    timeout: 10000,
  });

  const serverNow = () => Date.now() + clockOffset;

  /* ------------------------------------------------------------- socket */
  socket.on('connect', () => {
    $('reconnectBar').classList.add('hidden');
    $('connDot').classList.remove('off');
    joinHost();
  });
  socket.on('disconnect', () => {
    $('reconnectBar').classList.remove('hidden');
    $('connDot').classList.add('off');
  });
  socket.on('state', (st) => setState(st));
  socket.on('danmaku', (msg) => spawnDanmaku(msg));
  socket.on('danmaku_clear', () => clearDanmaku());

  function joinHost() {
    socket.emit('host:join', { room: ROOM, pin }, (res) => {
      if (!res) return;
      if (res.ok) {
        $('pinModal').classList.add('hidden');
        if (res.state) setState(res.state);
      } else if (res.error === 'pin_required') {
        showPinModal(pin ? 'PIN이 맞지 않아요. 다시 입력해 주세요.' : '');
      } else {
        toast(res.message || '무대 화면에 들어갈 수 없어요');
      }
    });
  }

  function setState(st) {
    if (!st) return;
    state = st;
    clockOffset = (st.serverNow || Date.now()) - Date.now();
    renderAll();
  }

  /* ------------------------------------------------------------- actions */
  function sendAction(action, payload, onOk) {
    socket.emit('host:action', { action, payload: payload || {} }, (res) => {
      if (res && res.ok === false) toast(res.message || '지금은 할 수 없어요');
      else if (res && onOk) onOk(res);
    });
  }

  function onSelectGame(gameId) {
    const g = state && state.game;
    if (g && g.id === gameId) return;
    const active = g && !['idle', 'result', 'done'].includes(g.status);
    if (active && !confirm('진행 중인 게임을 멈추고 다른 게임을 선택할까요?')) return;
    sendAction('select_game', { gameId });
  }

  function onControl(action) {
    if (action === 'noop') return;
    sendAction(action, {});
  }

  /* ------------------------------------------------------------- render */
  function renderAll() {
    if (!state) return;
    $('topRoomCode').textContent = ROOM;
    $('footerCode').textContent = ROOM;
    $('onlineCount').textContent = state.onlineCount ?? 0;
    $('totalCount').textContent = state.totalCount ?? 0;

    const tg = $('btnDanmakuToggle');
    if (state.danmakuEnabled) {
      tg.textContent = '💬 탄막 ON';
      tg.classList.remove('off'); tg.classList.add('on');
    } else {
      tg.textContent = '🔇 탄막 OFF';
      tg.classList.remove('on'); tg.classList.add('off');
    }
    $('danmaku-layer').classList.toggle('off', !state.danmakuEnabled);

    renderTeamTopbar();
    renderLeaderboard();
    renderTeamPanel();
    renderGameGrid();
    renderControls();
    renderNames();
    renderStage();
  }

  /* --------------------------------------------------------------- teams */
  function renderTeamTopbar() {
    const btn = $('btnTeamMode');
    const on = !!state.teamMode;
    if (btn) {
      if (on) {
        btn.textContent = '👥 팀전 ON';
        btn.classList.add('on');
        btn.classList.remove('ghost');
      } else {
        btn.textContent = '👥 개인전';
        btn.classList.remove('on');
        btn.classList.add('ghost');
      }
      btn.title = on ? '눌러서 개인전으로 전환' : '눌러서 팀전 켜기 (관객이 직접 팀 선택)';
    }
    if (on !== prevTeamMode) {
      prevTeamMode = on;
      if (on) lbTab = 'team';
      editingTeamId = null;
      teamPanelSig = '';
    }
  }

  function renderLeaderboard() {
    const on = !!state.teamMode;
    const tabs = $('lbTabs');
    const teamEl = $('teamLeaderboard');
    const el = $('leaderboard');
    if (tabs) {
      tabs.classList.toggle('hidden', !on);
      tabs.querySelectorAll('.lb-tab').forEach((b) => b.classList.toggle('active', b.dataset.tab === lbTab));
    }
    const showTeam = on && lbTab === 'team';
    if (teamEl) teamEl.classList.toggle('hidden', !showTeam);
    if (el) el.classList.toggle('hidden', showTeam);
    if (showTeam) { renderTeamLeaderboard(teamEl); return; }
    renderPersonalLeaderboard(el);
  }

  function renderTeamLeaderboard(el) {
    if (!el) return;
    const tl = state.teamLeaderboard || [];
    if (!tl.length) {
      el.innerHTML = '<div class="lb-empty">아직 만든 팀이 없어요.<br>아래 팀 관리에서 팀을 추가해 보세요!</div>';
      return;
    }
    const medals = { 1: '🥇', 2: '🥈', 3: '🥉' };
    el.innerHTML = tl.map((t) => {
      const members = t.members || [];
      const names = members.map((m) => esc(m.nickname));
      const extra = (t.count || 0) > names.length ? ` +${t.count - names.length}` : '';
      return `<div class="tlb-row ${t.rank <= 3 ? 'r' + t.rank : ''}">
        <span class="tlb-rank">${medals[t.rank] || t.rank}</span>
        <span class="tlb-body">
          <span class="tlb-name"><span class="tlb-dot" style="background:${esc(t.color)}"></span>${esc(t.name)}</span>
          <span class="tlb-members">${names.length ? names.join(' · ') + extra : '아직 팀원 없음'}</span>
        </span>
        <span class="tlb-meta">
          <span class="tlb-count">${t.count ?? 0}명</span>
          <span class="tlb-score">${t.total ?? 0}점</span>
        </span>
      </div>`;
    }).join('');
  }

  function renderPersonalLeaderboard(el) {
    if (!el) return;
    const lb = state.leaderboard || [];
    if (!lb.length) {
      el.innerHTML = '<li class="lb-empty">아직 참가자가 없어요.<br>QR을 찍고 입장해 보세요! 📱</li>';
      return;
    }
    const teamMap = {};
    (state.teams || []).forEach((t) => { teamMap[t.id] = t; });
    el.innerHTML = lb.slice(0, 10).map((p) => {
      const tt = state.teamMode && p.teamId ? teamMap[p.teamId] : null;
      return `
      <li class="lb-row ${p.rank <= 3 ? 'r' + p.rank : ''}">
        <span class="lb-rank">${p.rank}</span>
        <span class="lb-name">${esc(p.nickname)}${p.online ? '' : '<span class="off-dot" title="오프라인"></span>'}${tt ? `<span class="lb-team-tag" style="background:${esc(tt.color)};color:${esc(tt.textColor)}">${esc(tt.name)}</span>` : ''}</span>
        <span class="lb-score">${p.score}</span>
      </li>`;
    }).join('');
  }

  function renderTeamPanel() {
    const panel = $('teamPanel');
    if (!panel) return;
    const on = !!state.teamMode;
    panel.classList.toggle('hidden', !on);
    if (!on) return;
    const teams = state.teams || [];
    const hint = $('teamCountHint');
    if (hint) hint.textContent = `${teams.length} / ${state.maxTeams || 6}`;
    const sig = JSON.stringify(teams.map((t) => [t.id, t.name, t.color])) + '|' + (editingTeamId || '');
    if (sig === teamPanelSig) return;
    teamPanelSig = sig;
    const chips = $('teamChips');
    if (!chips) return;
    chips.innerHTML = teams.map((t) => {
      if (t.id === editingTeamId) {
        return `<div class="team-chip editing" data-id="${esc(t.id)}">
          <span class="tc-dot" style="background:${esc(t.color)}"></span>
          <input class="tc-edit-input" type="text" maxlength="12" value="${esc(t.name)}" autocomplete="off">
          <button class="tc-btn tc-save" type="button" title="저장 (Enter)">✓</button>
          <button class="tc-btn tc-cancel" type="button" title="취소 (Esc)">✕</button>
        </div>`;
      }
      return `<div class="team-chip" data-id="${esc(t.id)}" style="--tc:${esc(t.color)};--ttc:${esc(t.textColor)}">
        <span class="tc-dot" style="background:${esc(t.color)}"></span>
        <span class="tc-name">${esc(t.name)}</span>
        <button class="tc-btn tc-edit" type="button" title="이름 수정">✎</button>
        <button class="tc-btn tc-del" type="button" title="팀 삭제">✕</button>
      </div>`;
    }).join('') || '<div class="lb-empty" style="margin:0">팀이 없어요. 아래에서 팀을 추가해 주세요.</div>';
    bindTeamChipEvents();
    const inp = chips.querySelector('.tc-edit-input');
    if (inp) { inp.focus(); inp.select(); }
  }

  function bindTeamChipEvents() {
    const chips = $('teamChips');
    if (!chips) return;
    chips.querySelectorAll('.tc-edit').forEach((b) => {
      b.onclick = () => {
        editingTeamId = b.closest('.team-chip').dataset.id;
        teamPanelSig = '';
        renderTeamPanel();
      };
    });
    chips.querySelectorAll('.tc-del').forEach((b) => {
      b.onclick = () => {
        const id = b.closest('.team-chip').dataset.id;
        const t = (state.teams || []).find((x) => x.id === id);
        if (!t) return;
        if (!confirm(`'${t.name}' 팀을 삭제할까요?\n이 팀에 속한 관객은 팀을 다시 골라야 해요.`)) return;
        sendAction('team_remove', { id }, () => toast(`'${t.name}' 팀을 삭제했어요`));
      };
    });
    chips.querySelectorAll('.tc-save').forEach((b) => {
      b.onclick = () => saveTeamEdit(b.closest('.team-chip'));
    });
    chips.querySelectorAll('.tc-cancel').forEach((b) => {
      b.onclick = () => { editingTeamId = null; teamPanelSig = ''; renderTeamPanel(); };
    });
    chips.querySelectorAll('.tc-edit-input').forEach((inp) => {
      inp.addEventListener('keydown', (e) => {
        if (e.isComposing || e.keyCode === 229) return;
        if (e.key === 'Enter') { e.preventDefault(); saveTeamEdit(inp.closest('.team-chip')); }
        else if (e.key === 'Escape') { editingTeamId = null; teamPanelSig = ''; renderTeamPanel(); }
      });
    });
  }

  function saveTeamEdit(chip) {
    if (!chip) return;
    const id = chip.dataset.id;
    const inp = chip.querySelector('.tc-edit-input');
    const name = (inp ? inp.value : '').trim();
    if (!name) { toast('팀 이름을 입력해 주세요'); return; }
    editingTeamId = null;
    teamPanelSig = '';
    sendAction('team_rename', { id, name }, (res) => {
      if (res && res.team) toast(`팀 이름을 '${res.team.name}'(으)로 바꿨어요`);
    });
  }

  function addTeamFromInput() {
    const inp = $('teamAddInput');
    if (!inp) return;
    const name = inp.value.trim();
    if (!name) { toast('새 팀 이름을 입력해 주세요'); inp.focus(); return; }
    sendAction('team_add', { name }, (res) => {
      inp.value = '';
      if (res && res.team) toast(`'${res.team.name}' 팀을 추가했어요!`);
      inp.focus();
    });
  }

  function renderGameGrid() {
    const grid = $('gameGrid');
    const meta = state.gamesMeta || [];
    const cur = state.game ? state.game.id : null;
    grid.innerHTML = meta.map((g) => `
      <button type="button" class="game-card ${g.id === cur ? 'selected' : ''}" data-game="${esc(g.id)}">
        <span class="gc-top"><span class="gc-emoji">${esc(g.emoji)}</span>${esc(g.name)}</span>
        <span class="gc-desc">${esc(g.description)}</span>
      </button>`).join('');
    grid.querySelectorAll('.game-card').forEach((btn) => {
      btn.onclick = () => onSelectGame(btn.dataset.game);
    });
  }

  function renderControls() {
    const g = state.game;
    const tag = $('currentGameTag');
    const optRow = $('optionRow');
    const ctrl = $('controls');
    if (!g) {
      tag.textContent = '게임 없음';
      optRow.innerHTML = '';
      ctrl.innerHTML = '<div class="lb-empty" style="margin:0">왼쪽에서 게임을 골라 주세요!</div>';
      return;
    }
    tag.textContent = `${g.emoji} ${g.name}`;
    const defs = g.optionDefs || [];
    optRow.innerHTML = defs.map((d) => `
      <div class="option-group"><span>${esc(d.label)}</span>
        ${(d.choices || []).map((c) => `
          <button type="button" class="option-chip ${g.options[d.key] === c.value ? 'active' : ''}"
                  data-key="${esc(d.key)}" data-value="${esc(String(c.value))}">${esc(c.label)}</button>`).join('')}
      </div>`).join('');
    optRow.querySelectorAll('.option-chip').forEach((b) => {
      b.onclick = () => {
        const key = b.dataset.key;
        const d = defs.find((x) => x.key === key);
        const choice = d && (d.choices || []).find((c) => String(c.value) === b.dataset.value);
        sendAction('set_option', { key, value: choice ? choice.value : b.dataset.value });
      };
    });

    ctrl.innerHTML = (g.controls || []).map((c) => {
      const cls = c.style === 'primary' ? 'primary' : c.style === 'danger' ? 'danger' : 'ghost';
      return `<button type="button" class="btn ${cls}" data-action="${esc(c.action)}" ${c.disabled ? 'disabled' : ''}>${esc(c.label)}</button>`;
    }).join('');
    ctrl.querySelectorAll('button[data-action]').forEach((b) => {
      b.onclick = () => onControl(b.dataset.action);
    });
  }

  function renderNames() {
    const names = state.onlineNames || [];
    const track = $('namesTrack');
    if (!names.length) {
      track.style.animation = 'none';
      track.innerHTML = '<span class="name-chip">아직 없음 — QR을 찍고 입장해 주세요!</span>';
      return;
    }
    const chips = names.map((n) => `<span class="name-chip">${esc(n)}</span>`).join('');
    track.style.animation = 'none';
    track.innerHTML = chips + chips;
    track.style.animationDuration = Math.max(14, names.length * 2.2) + 's';
    void track.offsetWidth;
    track.style.animation = '';
  }

  /* ------------------------------------------------------------- stage */
  function renderStage() {
    const g = state.game;
    let key = 'lobby';
    if (g) {
      const s = g.state || {};
      key = `game|${g.id}|${g.status}|${s.round || 0}`;
      if (s.winners && s.winners.length && g.id === 'lucky_draw') key += '|w' + s.winners.map((w) => w.nickname).join(',');
      if (g.id === 'lucky_run' && s.winners) key += '|w' + s.winners.map((w) => w.nickname).join(',');
      if (g.id === 'call_puppy' && g.status === 'done') key += '|r' + (((s.results || [])[0] || {}).nickname || '');
      if (g.id === 'kart_race' && s.results) key += '|r' + s.results.slice(0, 3).map((w) => w.name).join(',') + '|' + (s.startedAt || 0);
      if (g.id === 'snowball_fight' && s.results) key += '|r' + s.results.slice(0, 3).map((w) => w.nickname).join(',') + '|' + (s.startedAt || 0);
    }
    if (key !== stageKey) {
      stageKey = key;
      mountStage();
    }
    updateStage();

    // 결과/당첨/풍선 터짐 순간에만 색종이 폭발
    const popMoment = g && g.id === 'balloon_pop' && g.status === 'popped';
    const isResult = g && (g.status === 'result' || (g.id === 'lucky_draw' && g.status === 'done') || popMoment
      || (g.id === 'lucky_run' && g.status === 'done') || (g.id === 'call_puppy' && g.status === 'done')
      || (g.id === 'kart_race' && g.status === 'done') || (g.id === 'snowball_fight' && g.status === 'done'));
    if (isResult && key !== lastConfettiKey) {
      lastConfettiKey = key;
      burstConfetti();
    }
  }

  function mountStage() {
    const stage = $('stage');
    const g = state.game;
    if (!g) { stage.innerHTML = lobbySkeleton(); fitStageText(); return; }
    if (g.status === 'idle') {
      if (g.id === 'lucky_run') { stage.innerHTML = luckyRunSkeleton(); return; }
      if (g.id === 'call_puppy') { stage.innerHTML = callPuppySkeleton(); return; }
      if (g.id === 'kart_race') { stage.innerHTML = kartRaceSkeleton(); return; }
      if (g.id === 'snowball_fight') { stage.innerHTML = snowballSkeleton(); return; }
      stage.innerHTML = readySkeleton(g); return;
    }
    if (g.status === 'result' && ['tap_rush', 'ox_quiz', 'chosung_quiz', 'balloon_pop', 'color_reflex'].includes(g.id)) {
      stage.innerHTML = resultSkeleton();
      return;
    }
    switch (g.id) {
      case 'tap_rush': stage.innerHTML = tapSkeleton(); break;
      case 'ox_quiz': stage.innerHTML = oxSkeleton(); break;
      case 'chosung_quiz': stage.innerHTML = choSkeleton(); break;
      case 'lucky_draw': stage.innerHTML = luckySkeleton(); break;
      case 'balloon_pop': stage.innerHTML = g.status === 'popped' ? balloonPoppedSkeleton() : balloonSkeleton(); break;
      case 'blind_timer': stage.innerHTML = blindSkeleton(); break;
      case 'color_reflex': stage.innerHTML = colorSkeleton(); break;
      case 'lucky_run': stage.innerHTML = luckyRunSkeleton(); break;
      case 'call_puppy': stage.innerHTML = callPuppySkeleton(); break;
      case 'kart_race': stage.innerHTML = kartRaceSkeleton(); break;
      case 'snowball_fight': stage.innerHTML = snowballSkeleton(); break;
      default: stage.innerHTML = genericSkeleton(); break;
    }
  }

  function lobbySkeleton() {
    const qr = `/api/qr.svg?room=${encodeURIComponent(ROOM)}`;
    return `<div class="stage-view lobby">
      <div class="lobby-main">
        <div class="lobby-qr-card">
          <button type="button" class="qr-frame" title="눌러서 QR 크게 보기"><img src="${qr}" alt="참가 QR 코드"></button>
          <div class="qr-caption">📱 카메라로 스캔! <span class="qr-zoom-hint">눌러서 크게 보기 🔍</span></div>
        </div>
        <div class="lobby-info">
          <div class="lobby-kicker">스마트폰으로 바로 참여 · 설치 X · 로그인 X</div>
          <h1 class="lobby-title">QR 찍고<br><span class="grad">같이 놀자!</span></h1>
          <div class="lobby-steps">
            <div class="step"><b>1</b> QR 스캔</div>
            <div class="step"><b>2</b> 닉네임 입력</div>
            <div class="step"><b>3</b> 게임 시작!</div>
          </div>
          <div class="room-code-big">방 코드 <span>${esc(ROOM)}</span></div>
          <div class="lobby-count"><b id="lobbyOnline">0</b>명 접속 중 <span class="lobby-chips" id="lobbyChips"></span></div>
          <button type="button" class="btn primary lobby-big-btn">🔍 QR 크게 보기</button>
        </div>
      </div>
      <div class="join-url-wrap">
        <span class="join-url-label">📱 접속 주소</span>
        <div class="join-url" id="lobbyJoinUrl">${esc(BOOT.joinUrl || '')}</div>
      </div>
    </div>`;
  }

  function readySkeleton(g) {
    return `<div class="stage-view game-view" style="align-items:center;justify-content:center;text-align:center;">
      <div style="font-size:clamp(64px,9vw,160px);line-height:1">${esc(g.emoji)}</div>
      <div style="font-size:clamp(32px,3.6vw,68px);font-weight:900;letter-spacing:-1.5px">${esc(g.name)}</div>
      <div style="font-size:clamp(16px,1.4vw,25px);color:var(--muted);font-weight:700;max-width:820px">${esc(g.description)}</div>
      <div style="font-size:clamp(15px,1.25vw,23px);font-weight:900;color:#ffd166;margin-top:8px">곧 시작합니다! 📱 폰을 준비해 주세요</div>
      <div class="lobby-chips" id="readyChips" style="margin-top:12px;justify-content:center"></div>
    </div>`;
  }

  function resultSkeleton() {
    return `<div class="stage-view result-screen">
      <div class="result-title">🏆 최종 순위</div>
      <div class="result-sub" id="resultSub"></div>
      <div id="resultTeamChampion" class="team-champion hidden"></div>
      <div class="podium" id="podium"></div>
      <div class="result-rest" id="resultRest"></div>
      <div class="result-note">다음 게임도 기대해 주세요! 🎉</div>
    </div>`;
  }

  function tapSkeleton() {
    return `<div class="stage-view game-view">
      <div class="g-top">
        <div class="g-title"><span class="g-emoji">⚡</span>광클 배틀 <small>탭 1회 = 1점 + 순위 보너스</small></div>
        <div class="g-badge">⏱ <b id="tapTime">0.0</b>초</div>
      </div>
      <div class="timer-bar"><div class="timer-fill" id="tapTimerBar" data-game="tap_rush"></div></div>
      <div class="tap-main">
        <div class="tap-left">
          <div class="tap-ring" id="tapRing"><div class="tap-ring-inner">
            <div class="tap-time"><span id="tapTimeBig">0</span><small>초</small></div>
          </div></div>
          <div class="tap-total">총 탭 수 <b id="tapTotal">0</b></div>
        </div>
        <div class="tap-live">
          <div class="tap-live-title">🔥 실시간 연타 순위</div>
          <div id="tapLive" class="tap-live-list"></div>
        </div>
      </div>
      <div id="countdownOverlay" class="countdown-overlay hidden">
        <div class="countdown-num" id="countdownNum">3</div>
        <div class="countdown-sub">곧 시작! 버튼을 준비하세요 ⚡</div>
      </div>
    </div>`;
  }

  function oxSkeleton() {
    return `<div class="stage-view game-view">
      <div class="g-top">
        <div class="g-title"><span class="g-emoji">⭕❌</span>OX 퀴즈</div>
        <div class="g-badge">Q <b id="oxRound">1</b> / <span id="oxTotal">5</span></div>
      </div>
      <div class="timer-bar"><div class="timer-fill" id="oxTimerBar" data-game="ox_quiz"></div></div>
      <div class="ox-question" id="oxQuestion"></div>
      <div class="ox-bottom" id="oxBottom"></div>
    </div>`;
  }

  function choSkeleton() {
    return `<div class="stage-view game-view">
      <div class="g-top">
        <div class="g-title"><span class="g-emoji">🔤</span>초성 스피드 퀴즈</div>
        <div class="g-badge">Q <b id="choRound">1</b> / <span id="choTotal">5</span></div>
      </div>
      <div class="timer-bar"><div class="timer-fill" id="choTimerBar" data-game="chosung_quiz"></div></div>
      <div class="cho-main" id="choMain"></div>
    </div>`;
  }

  function luckySkeleton() {
    return `<div class="stage-view game-view">
      <div class="g-top">
        <div class="g-title"><span class="g-emoji">🎲</span>럭키 드로우</div>
        <div class="g-badge" id="luckyBadge"></div>
      </div>
      <div class="lucky-main" id="luckyMain"></div>
    </div>`;
  }

  function balloonSkeleton() {
    return `<div class="stage-view game-view bp-view">
      <div class="g-top">
        <div class="g-title"><span class="g-emoji">🎈</span>풍선 터뜨리기 <small>펌프 1회 = 1점 + 기여 보너스</small></div>
        <div class="g-badge">압력 <b id="bpPct">0</b>%</div>
      </div>
      <div class="bp-main">
        <div class="bp-left">
          <div class="bp-stage">
            <div class="bp-shaker" id="bpShaker">
              <div class="bp-balloon" id="bpBalloon"><span class="bp-face" id="bpFace">😊</span></div>
              <div class="bp-knot"></div>
            </div>
          </div>
          <div class="bp-gauge"><div class="bp-gauge-fill" id="bpGaugeFill"></div></div>
          <div class="bp-count"><b id="bpTotal">0</b> / <span id="bpTarget">30</span>회 펌프</div>
        </div>
        <div class="bp-side">
          <div class="bp-side-title">💨 실시간 기여 순위</div>
          <div id="bpLive" class="bp-live"></div>
          <div class="bp-teams hidden" id="bpTeams"></div>
        </div>
      </div>
      <div id="bpCountdownOverlay" class="countdown-overlay hidden">
        <div class="countdown-num" id="bpCountdownNum">3</div>
        <div class="countdown-sub">풍선을 부풀릴 준비! 🎈💨</div>
      </div>
    </div>`;
  }

  function balloonPoppedSkeleton() {
    return `<div class="stage-view game-view bp-popped-view">
      <div class="bp-pop-hero">
        <div class="bp-burst-emoji">💥</div>
        <div class="bp-pop-word">팡!</div>
      </div>
      <div class="bp-popper" id="bpPopper"></div>
      <div class="bp-result-title">💨 기여 순위 &amp; 보너스</div>
      <div class="bp-results" id="bpResults"></div>
      <div class="bp-next-hint">MC가 <b>🔁 한 번 더!</b>를 누르면 다음 풍선이 시작돼요</div>
    </div>`;
  }

  function blindSkeleton() {
    return `<div class="stage-view game-view bt-view">
      <div class="g-top">
        <div class="g-title"><span class="g-emoji">⏱️</span>눈감고 10초 <small>정확히 10.00초에 '지금!' 한 번 탭</small></div>
        <div class="g-badge">제출 <b id="btSubmit">0</b> / <span id="btOnline">0</span>명</div>
      </div>
      <div class="bt-main" id="btMain"></div>
    </div>`;
  }

  function colorSkeleton() {
    return `<div class="stage-view game-view cr-view">
      <div class="g-top">
        <div class="g-title"><span class="g-emoji">🎨</span>색깔 눈치 게임 <small>글자 '색'과 같은 색을 가장 먼저!</small></div>
        <div class="g-badge">R <b id="crRound">1</b> / <span id="crTotal">5</span></div>
      </div>
      <div class="cr-main" id="crMain"></div>
    </div>`;
  }

  function luckyRunSkeleton() {
    return `<div class="stage-view game-view lr-view">
      <div class="g-top">
        <div class="g-title"><span class="g-emoji">🏃</span>경품 달리기 추첨 <small>먼저 골인하는 1~3등 당첨!</small></div>
        <div class="g-badge" id="lrBadge">🏁 출발 대기</div>
      </div>
      <div class="lr-main" id="lrMain"></div>
    </div>`;
  }

  function callPuppySkeleton() {
    return `<div class="stage-view game-view cp-view">
      <div class="g-top">
        <div class="g-title"><span class="g-emoji">🐶</span>강아지 부르기 <small>'일루와~!' 가장 크게 외친 사람에게 강아지가!</small></div>
        <div class="g-badge" id="cpBadge">🎤 측정 대기</div>
      </div>
      <div class="cp-main" id="cpMain"></div>
    </div>`;
  }

  function kartRaceSkeleton() {
    return `<div class="stage-view game-view kr-view">
      <div class="g-top">
        <div class="g-title"><span class="g-emoji">🏎️</span>팀 카트 레이스 <small>좌·우 3레인 — 부스터는 먹고 장애물은 피하라!</small></div>
        <div class="g-badge" id="krBadge">🏁 출발 대기</div>
      </div>
      <div class="kr-main" id="krMain"></div>
    </div>`;
  }

  function snowballSkeleton() {
    return `<div class="stage-view game-view sb-view">
      <div class="sb-snow-layer" id="sbSnow" aria-hidden="true"></div>
      <div class="g-top">
        <div class="g-title"><span class="g-emoji">❄️</span>눈싸움 <small>꾹~ 충전 후 떼기! 골든존에서 떼면 ⚡ 슈퍼 눈덩이!</small></div>
        <div class="g-badge" id="sbBadge">❄️ 준비</div>
      </div>
      <div class="sb-main" id="sbMain"></div>
    </div>`;
  }

  function genericSkeleton() {
    return `<div class="stage-view generic-game">
      <div class="gen-headline" id="genHeadline"></div>
      <div class="gen-big" id="genBig"></div>
      <div class="gen-sub" id="genSub"></div>
      <div class="gen-rows" id="genRows"></div>
    </div>`;
  }

  function setText(id, v) {
    const el = $(id);
    if (el && el.textContent !== String(v)) el.textContent = String(v);
  }

  /* --------------------------------------------------- update dynamic stage */
  function updateStage() {
    const g = state.game;
    if (!g) {
      setText('lobbyOnline', state.onlineCount ?? 0);
      const chips = $('lobbyChips');
      if (chips) {
        const names = state.onlineNames || [];
        chips.innerHTML = names.slice(0, 5).map((n) => `<span class="lobby-chip">${esc(n)}</span>`).join('')
          + (names.length > 5 ? `<span class="lobby-chip">+${names.length - 5}</span>` : '');
      }
      return;
    }
    const s = g.state || {};

    if (g.status === 'idle') {
      if (g.id === 'lucky_run') { updateLuckyRun(g, s); return; }
      if (g.id === 'call_puppy') { updateCallPuppy(g, s); return; }
      if (g.id === 'kart_race') { updateKartRace(g, s); return; }
      if (g.id === 'snowball_fight') { updateSnowball(g, s); return; }
      const chips = $('readyChips');
      if (chips) {
        const names = state.onlineNames || [];
        chips.innerHTML = `<span class="lobby-chip">접속 ${state.onlineCount ?? 0}명</span>`
          + names.slice(0, 8).map((n) => `<span class="lobby-chip">${esc(n)}</span>`).join('')
          + (names.length > 8 ? `<span class="lobby-chip">+${names.length - 8}</span>` : '');
      }
      return;
    }

    if (g.status === 'result' && ['tap_rush', 'ox_quiz', 'chosung_quiz', 'balloon_pop', 'color_reflex'].includes(g.id)) {
      updateResult(g);
      return;
    }

    switch (g.id) {
      case 'tap_rush': updateTap(g, s); break;
      case 'ox_quiz': updateOx(g, s); break;
      case 'chosung_quiz': updateCho(g, s); break;
      case 'lucky_draw': updateLucky(g, s); break;
      case 'balloon_pop': updateBalloon(g, s); break;
      case 'blind_timer': updateBlind(g, s); break;
      case 'color_reflex': updateColor(g, s); break;
      case 'lucky_run': updateLuckyRun(g, s); break;
      case 'call_puppy': updateCallPuppy(g, s); break;
      case 'kart_race': updateKartRace(g, s); break;
      case 'snowball_fight': updateSnowball(g, s); break;
      default: updateGeneric(g, s); break;
    }
  }

  function updateResult(g) {
    const teamOn = !!state.teamMode;
    setText('resultSub', `${g.emoji} ${g.name} 결과` + (teamOn ? ' · 👤 개인 TOP 3' : ''));
    const champEl = $('resultTeamChampion');
    if (champEl) {
      const tl = teamOn ? (state.teamLeaderboard || []) : [];
      const screen = champEl.closest('.result-screen');
      if (screen) screen.classList.toggle('has-team', tl.length > 0);
      if (tl.length) {
        champEl.classList.remove('hidden');
        const champ = tl[0];
        const others = tl.slice(1);
        champEl.innerHTML = `
          <div class="tc-crown">👑 우승 팀</div>
          <div class="tc-main">
            <span class="tc-badge" style="background:${esc(champ.color)};color:${esc(champ.textColor)}">${esc(champ.name)}</span>
            <span class="tc-total">${champ.total ?? 0}점</span>
            <span class="tc-count">${champ.count ?? 0}명</span>
          </div>
          ${others.length ? `<div class="tc-others">${others.map((t) => `<span class="tc-chip"><i style="background:${esc(t.color)}"></i>${t.rank}위 ${esc(t.name)} <b>${t.total ?? 0}점</b> · ${t.count ?? 0}명</span>`).join('')}</div>` : ''}`;
      } else {
        champEl.classList.add('hidden');
        champEl.innerHTML = '';
      }
    }
    const top = state.leaderboard || [];
    const podium = $('podium');
    const rest = $('resultRest');
    if (!podium) return;
    if (!top.length) {
      podium.innerHTML = '<div class="podium-empty">참가자가 없어요</div>';
      if (rest) rest.innerHTML = '';
      return;
    }
    const cols = [[top[1], 2, '🥈'], [top[0], 1, '🥇'], [top[2], 3, '🥉']].map(([p, place, medal]) => {
      if (!p) {
        return `<div class="podium-col p${place}"><div class="podium-block">${place}</div></div>`;
      }
      return `<div class="podium-col p${place}">
        <div class="podium-medal">${medal}</div>
        <div class="podium-name">${esc(p.nickname)}</div>
        <div class="podium-score">${p.score}점</div>
        <div class="podium-block">${place}</div>
      </div>`;
    }).join('');
    podium.innerHTML = cols;
    if (rest) {
      rest.innerHTML = top.slice(3, 10).map((p) => `<span class="rest-chip">${p.rank}위 ${esc(p.nickname)}<b>${p.score}점</b></span>`).join('');
    }
  }

  function updateTap(g, s) {
    setText('tapTotal', s.totalTaps ?? 0);
    const list = $('tapLive');
    if (list) {
      const live = s.live || [];
      if (!live.length) {
        list.innerHTML = '<div class="tap-empty">👆 아직 아무도 연타하지 않았어요!</div>';
      } else {
        const max = Math.max(1, live[0].taps);
        list.innerHTML = live.slice(0, 10).map((x) => `
          <div class="tap-row ${x.rank <= 3 ? 'r' + x.rank : ''}">
            <span class="tr-rank">${x.rank}</span>
            <span class="tr-body">
              <div class="tr-name">${esc(x.nickname)}</div>
              <div class="tr-bar"><div class="tr-fill" style="width:${Math.max(4, Math.round(x.taps / max * 100))}%"></div></div>
            </span>
            <span class="tr-count">${x.taps}</span>
          </div>`).join('');
      }
    }
    const ov = $('countdownOverlay');
    if (ov) ov.classList.toggle('hidden', g.status !== 'countdown');
    tickTimers();
  }

  function updateOx(g, s) {
    setText('oxRound', s.round ?? 0);
    setText('oxTotal', s.totalRounds ?? 0);
    const qEl = $('oxQuestion');
    const bEl = $('oxBottom');
    if (!qEl || !bEl) return;

    if (g.status === 'question') {
      qEl.textContent = s.question || '';
      bEl.innerHTML = `<div class="ox-waiting">🙋 <b>${s.answeredCount ?? 0}</b>명 답하는 중...
        <span class="ox-mini">⭕ ❌</span></div>`;
    } else if (g.status === 'reveal') {
      qEl.textContent = s.question || '';
      const bar = $('oxTimerBar');
      if (bar) { bar.style.width = '0%'; bar.classList.remove('warn'); }
      const ans = !!s.answer;
      const counts = s.counts || { O: 0, X: 0 };
      bEl.innerHTML = `<div class="ox-reveal">
        <div class="ox-answer ${ans ? 'o' : 'x'}">
          <span class="oa-mark">${ans ? 'O' : 'X'}</span>
          <span>정답은 <b style="color:${ans ? '#34d399' : '#ff5c8a'}">${ans ? 'O' : 'X'}</b>!</span>
        </div>
        <div class="ox-explain">${esc(s.explain || '')}</div>
        <div class="ox-stats">
          <span class="ox-stat o">⭕ O <b>${counts.O ?? 0}</b>명</span>
          <span class="ox-stat x">❌ X <b>${counts.X ?? 0}</b>명</span>
          <span class="ox-stat">✅ 정답 <b>${s.correctCount ?? 0}</b>명</span>
          ${s.fastest ? `<span class="ox-fastest">⚡ 가장 빠른 정답: ${esc(s.fastest)}</span>` : ''}
        </div>
      </div>`;
    }
    tickTimers();
  }

  function updateCho(g, s) {
    setText('choRound', s.round ?? 0);
    setText('choTotal', s.totalRounds ?? 0);
    const main = $('choMain');
    if (!main) return;

    if (g.status === 'question') {
      const solvers = (s.topSolvers || []).map((x) =>
        `<span class="solver-chip">${x.rank}등 ${esc(x.nickname)}<b>+${x.points}</b></span>`).join('');
      main.innerHTML = `
        <div class="cho-chosung">${esc(s.chosung || '')}</div>
        <div class="cho-hint">${esc(s.hint || '')}</div>
        <div class="cho-solved">✅ 정답자 <b>${s.solvedCount ?? 0}</b>명</div>
        <div class="cho-solvers">${solvers}</div>`;
    } else if (g.status === 'reveal') {
      const bar = $('choTimerBar');
      if (bar) { bar.style.width = '0%'; bar.classList.remove('warn'); }
      const solvers = (s.solvers || []).map((x) =>
        `<span class="solver-chip">${x.rank}등 ${esc(x.nickname)}<b>+${x.points}</b></span>`).join('');
      main.innerHTML = `
        <div class="cho-reveal-label">정답은</div>
        <div class="cho-reveal-answer">${esc(s.answer || '')}</div>
        <div class="cho-reveal-label">🎉 정답자 ${s.solvedCount ?? 0}명</div>
        <div class="cho-reveal-solvers">${solvers || '<span class="cho-none">아쉽지만 이번엔 정답자가 없어요!</span>'}</div>`;
    }
    tickTimers();
  }

  function updateLucky(g, s) {
    const badge = $('luckyBadge');
    const main = $('luckyMain');
    if (!main) return;

    if (g.status === 'rolling') {
      if (badge) badge.textContent = `🎰 추첨 중... ${s.winnersCount ?? 1}명`;
      if (!main.querySelector('.slot-machine')) {
        main.innerHTML = `<div class="slot-machine"><div class="slot-name" id="slotName">???</div></div>
          <div class="slot-sub">두근두근... 행운의 주인공은?! 🎲</div>`;
      }
      if (!rollTimer) {
        rollTimer = setInterval(() => {
          const el = $('slotName');
          const names = (state && state.game && state.game.state && state.game.state.candidates) || [];
          if (el && names.length) el.textContent = names[Math.floor(Math.random() * names.length)];
        }, 70);
      }
    } else {
      if (rollTimer) { clearInterval(rollTimer); rollTimer = null; }
      const winners = s.winners || [];
      if (badge) badge.textContent = winners.length ? `👑 당첨 ${winners.length}명` : '🎲 추첨 대기';
      if (winners.length) {
        main.innerHTML = `
          <div class="winners-grid">
            ${winners.map((w) => `
              <div class="winner-card">
                <div class="winner-crown">👑</div>
                <div class="winner-name">${esc(w.nickname)}</div>
                <div class="winner-points">+${w.points}점 🎉</div>
              </div>`).join('')}
          </div>
          <div class="slot-sub">축하합니다! 🎉</div>`;
      } else {
        main.innerHTML = '<div class="slot-sub">MC가 곧 추첨을 시작해요! 🎲</div>';
      }
    }
  }

  /* ---- 🎈 풍선 터뜨리기 ---- */
  function updateBalloon(g, s) {
    if (g.status === 'popped') { updateBalloonPopped(g, s); return; }
    const pct = Math.max(0, Math.min(100, Number(s.pressure) || 0));
    setText('bpPct', Math.round(pct));
    setText('bpTotal', s.totalPumps ?? 0);
    setText('bpTarget', s.target ?? 0);
    const fill = $('bpGaugeFill');
    if (fill) fill.style.width = pct + '%';
    const balloon = $('bpBalloon');
    if (balloon) {
      const scale = 0.58 + 0.56 * (pct / 100);
      balloon.style.transform = `scale(${scale.toFixed(3)})`;
      balloon.className = 'bp-balloon' + (pct >= 90 ? ' crit' : pct >= 65 ? ' hot' : pct >= 35 ? ' warm' : '');
      const shaker = $('bpShaker');
      if (shaker) {
        shaker.style.setProperty('--amp', (1.5 + pct / 22).toFixed(2) + 'px');
        shaker.style.setProperty('--spd', Math.max(0.16, 0.75 - pct / 160).toFixed(2) + 's');
      }
      setText('bpFace', pct >= 100 ? '💥' : pct >= 85 ? '😵' : pct >= 60 ? '😨' : pct >= 30 ? '😳' : '😊');
    }
    const live = $('bpLive');
    if (live) {
      const rows = s.live || [];
      if (!rows.length) live.innerHTML = '<div class="bp-empty">👆 아직 펌프를 누른 사람이 없어요!</div>';
      else {
        const max = Math.max(1, rows[0].pumps);
        live.innerHTML = rows.slice(0, 10).map((x) => `
          <div class="bp-row ${x.rank <= 3 ? 'r' + x.rank : ''}">
            <span class="bp-rank">${x.rank}</span>
            <span class="bp-body"><span class="bp-name">${esc(x.nickname)}</span>
              <span class="bp-bar"><i style="width:${Math.max(6, Math.round(x.pumps / max * 100))}%"></i></span></span>
            <span class="bp-num">${x.pumps}</span>
          </div>`).join('');
      }
    }
    const teams = $('bpTeams');
    if (teams) {
      const tc = s.teamContrib || [];
      teams.classList.toggle('hidden', !tc.length);
      if (tc.length) {
        const maxT = Math.max(1, ...tc.map((t) => t.pumps));
        teams.innerHTML = '<div class="bp-side-title">👥 팀별 기여</div>' + tc.map((t) => `
          <div class="bp-team-row">
            <span class="bp-team-name" style="color:${esc(t.color)}">${esc(t.name)}</span>
            <span class="bp-team-bar"><i style="width:${Math.max(4, Math.round(t.pumps / maxT * 100))}%;background:${esc(t.color)}"></i></span>
            <span class="bp-team-num">${t.pumps}</span>
          </div>`).join('');
      }
    }
    const ov = $('bpCountdownOverlay');
    if (ov) ov.classList.toggle('hidden', g.status !== 'countdown');
    tickTimers();
  }

  function updateBalloonPopped(g, s) {
    const popper = s.popper;
    const pEl = $('bpPopper');
    if (pEl) {
      pEl.innerHTML = popper
        ? `<span class="bp-popper-label">🎯 터뜨린 주인공</span><span class="bp-popper-name">${esc(popper.nickname)}</span><span class="bp-popper-bonus">+${popper.popBonus}점!</span>`
        : '';
    }
    const res = $('bpResults');
    if (res) {
      const rows = s.results || [];
      const medals = { 1: '🥇', 2: '🥈', 3: '🥉' };
      res.innerHTML = rows.slice(0, 10).map((r) => `
        <div class="bp-res-row ${r.rank <= 3 ? 'r' + r.rank : ''} ${r.popper ? 'popper' : ''}">
          <span class="bp-res-rank">${medals[r.rank] || r.rank}</span>
          <span class="bp-res-name">${esc(r.nickname)}${r.popper ? '<span class="bp-popper-tag">💥 터뜨림</span>' : ''}</span>
          <span class="bp-res-pumps">${r.pumps}회</span>
          <span class="bp-res-bonus">${r.bonus ? `기여 +${r.bonus}` : ''}${r.bonus && r.popBonus ? ' · ' : ''}${r.popBonus ? `💥 +${r.popBonus}` : ''}</span>
          <span class="bp-res-pts">+${r.points}점</span>
        </div>`).join('') || '<div class="bp-empty">기록이 없어요</div>';
    }
  }

  /* ---- ⏱️ 눈감고 10초 ---- */
  function updateBlind(g, s) {
    const main = $('btMain');
    if (!main) return;
    setText('btSubmit', s.submittedCount ?? 0);
    setText('btOnline', s.onlineCount ?? 0);
    const sig = `${g.status}|${s.round || 0}`;
    if (main.dataset.sig !== sig) {
      main.dataset.sig = sig;
      main.innerHTML = blindMainHtml(g, s);
    }
    if (g.status === 'running') {
      const names = $('btNames');
      if (names) names.innerHTML = (s.submittedNames || []).slice(0, 12).map((n) => `<span class="bt-name-chip">✅ ${esc(n)}</span>`).join('');
      setText('btSubmitInline', s.submittedCount ?? 0);
    }
    tickTimers();
  }

  function blindMainHtml(g, s) {
    if (g.status === 'countdown') {
      return `<div class="bt-count-wrap">
        <div class="bt-count-num" id="btCountNum">3</div>
        <div class="bt-count-sub">곧 시작! 정확히 10.00초를 세어 보세요 ⏱️</div>
      </div>`;
    }
    if (g.status === 'running') {
      return `<div class="bt-clock-wrap">
          <div class="bt-clockshield"><div class="bt-clock" id="btClock">0.00<small>초</small></div></div>
          <div class="bt-note" id="btNote">타이머가 3초만 보여요! 눈으로 잘 외워 두세요 👀</div>
        </div>
        <div class="bt-progress" id="btProgress"><div class="bt-progress-fill" id="btProgressFill"></div></div>
        <div class="bt-subs">
          <div class="bt-sub-count">제출 <b id="btSubmitInline">${s.submittedCount ?? 0}</b>명</div>
          <div class="bt-names" id="btNames"></div>
        </div>`;
    }
    if (g.status === 'result') {
      const rows = s.results || [];
      if (!rows.length) return '<div class="bt-empty">😴 이번엔 아무도 기록하지 못했어요!</div>';
      const medals = { 1: '🥇', 2: '🥈', 3: '🥉' };
      const top = rows.slice(0, 3);
      const rest = rows.slice(3);
      return `<div class="bt-result">
          <div class="bt-res-title">🏆 정확히 10.00초에 가장 가까운 사람은?</div>
          <div class="bt-top3">${top.map((r) => `
            <div class="bt-top-card r${r.rank}">
              <div class="bt-top-medal">${medals[r.rank] || r.rank + '위'}</div>
              <div class="bt-top-name">${esc(r.nickname)}</div>
              <div class="bt-top-time">${(r.elapsedMs / 1000).toFixed(2)}<small>초</small></div>
              <div class="bt-top-err">오차 ${(r.errorMs / 1000).toFixed(2)}초</div>
              <div class="bt-top-pts">+${r.points}점</div>
            </div>`).join('')}</div>
          <div class="bt-rest">${rest.slice(0, 12).map((r) => `<span class="bt-rest-chip">${r.rank}위 ${esc(r.nickname)} · ${(r.elapsedMs / 1000).toFixed(2)}초 (오차 ${(r.errorMs / 1000).toFixed(2)}초) <b>+${r.points}점</b></span>`).join('')}</div>
        </div>`;
    }
    return '';
  }

  /* ---- 🎨 색깔 눈치 게임 ---- */
  function colorInfo(colors, key) {
    return (colors || []).find((c) => c.key === key) || { key: key || '', name: '', icon: '', hex: '#7c5cff', text: '#ffffff' };
  }

  function updateColor(g, s) {
    setText('crRound', s.round ?? 0);
    setText('crTotal', s.totalRounds ?? 0);
    const main = $('crMain');
    if (!main) return;
    const sig = `${g.status}|${s.round || 0}`;
    if (main.dataset.sig !== sig) {
      main.dataset.sig = sig;
      main.innerHTML = colorMainHtml(g, s);
    }
    if (g.status === 'signal') {
      setText('crAnswered', `🙋 ${(s.answeredCount ?? 0) + (s.earlyCount ?? 0)}명 반응 · ✅ ${s.answeredCount ?? 0}명 선택`);
    }
    tickTimers();
  }

  function colorMainHtml(g, s) {
    const colors = s.colors || [];
    if (g.status === 'waiting') {
      return `<div class="cr-wait">
        <div class="cr-dots">${colors.map((c) => `<i style="background:${esc(c.hex)}"></i>`).join('')}</div>
        <div class="cr-wait-text">준비... 👀</div>
        <div class="cr-wait-sub">색이 나타나면 <b>같은 색</b>을 누르세요! 미리 누르면 헛손질 😵</div>
      </div>`;
    }
    if (g.status === 'signal') {
      const ink = colorInfo(colors, s.color);
      return `<div class="cr-card" style="--ink:${esc(ink.hex)}">
          <div class="cr-word" style="color:${esc(ink.hex)}">${esc(ink.name)}</div>
        </div>
        <div class="cr-rule">👉 글자 <b>색</b>과 같은 색! 글자 <b>뜻</b>에 속지 마세요 😜</div>
        <div class="cr-answered" id="crAnswered">🙋 0명 반응</div>`;
    }
    if (g.status === 'reveal') {
      const ink = colorInfo(colors, s.color);
      const wordInk = colorInfo(colors, s.word);
      const fastest = s.fastest
        ? `<div class="cr-fastest">⚡ 최속 반응: <b>${esc(s.fastest.nickname)}</b> · ${s.fastest.ms}ms</div>`
        : '<div class="cr-fastest none">⚡ 정답자 없음!</div>';
      const correctChips = (s.correct || []).map((r, i) => `<span class="cr-chip ok ${i === 0 ? 'first' : ''}">${r.rank}등 ${esc(r.nickname)} <b>${r.ms}ms</b> · +${r.points}</span>`).join('');
      const wrongChips = (s.wrong || []).map((r) => `<span class="cr-chip ng">${esc(r.nickname)} <b>${esc(colorInfo(colors, r.color).name)}</b> 선택 😅</span>`).join('');
      const earlyChips = (s.early || []).map((n) => `<span class="cr-chip early">${esc(n)} 헛손질 😵</span>`).join('');
      return `<div class="cr-reveal">
          <div class="cr-reveal-card" style="--ink:${esc(ink.hex)}">
            <div class="cr-reveal-word" style="color:${esc(ink.hex)}">${esc(wordInk.name)}</div>
            <div class="cr-reveal-ans"><span class="cr-swatch" style="background:${esc(ink.hex)}"></span>정답은 <b>${esc(ink.name)}</b>!${s.trap ? '<span class="cr-trap-tag">😜 스트룹 함정!</span>' : ''}</div>
          </div>
          <div class="cr-reveal-side">
            ${fastest}
            <div class="cr-chips">${correctChips || '<span class="cr-chip none">정답 없음</span>'}</div>
            <div class="cr-chips sub">${wrongChips}${earlyChips}</div>
          </div>
        </div>`;
    }
    return '';
  }

  /* ---- 🏃 경품 달리기 추첨 ---- */
  let lrRace = null;
  let lrRaf = null;
  let lrCheerSeq = 0;

  function lrRunnerHtml(r) {
    const team = r.team && r.team.name
      ? `<span class="lr-team" style="background:${esc(r.team.color)};color:${esc(r.team.textColor)}">${esc(r.team.name)}</span>` : '';
    return `<div class="lr-runner" data-lane="${r.lane}">
        <span class="lr-fx"></span>
        <span class="lr-runner-emoji" style="background:${esc(r.color)}">🏃</span>
        <span class="lr-runner-name">${esc(r.nickname)}${team}</span>
      </div>`;
  }

  function lrLanesHtml(runners) {
    return (runners || []).map((r) => `
      <div class="lr-lane" data-lane="${r.lane}" style="--lc:${esc(r.color)}">
        <div class="lr-lane-no">${r.lane}</div>
        <div class="lr-lane-track">
          <div class="lr-lane-line"></div>
          ${lrRunnerHtml(r)}
        </div>
      </div>`).join('');
  }

  function lrIdleHtml(s) {
    const runners = s.runners || [];
    if (!runners.length) {
      return `<div class="lr-empty">
        <div class="lr-empty-emoji">🏁</div>
        <div class="lr-empty-text">${esc(s.message || '출발할 참가자를 기다리는 중이에요!')}</div>
        <div class="lr-empty-sub">${s.excludedCount
          ? `이미 뽑힌 ${s.excludedCount}명을 제외해서 후보가 없어요 — 사이드바의 <b>🧹 당첨자 목록 초기화</b>를 누르면 다시 출발할 수 있어요!`
          : '관객이 QR로 입장하면 여기에 트랙이 나타나요!'}</div>
      </div>`;
    }
    const exNote = s.excludedCount ? `<span class="lr-exnote">🙅 이미 뽑힌 ${s.excludedCount}명 제외</span>` : '';
    return `<div class="lr-idle">
      <div class="lr-idle-hint">🏁 <b>${runners.length}명</b> 출발선 대기 중 · MC가 <b>출발!</b>을 누르면 달리기 시작! ${exNote}</div>
      <div class="lr-track lr-track-idle">
        <div class="lr-startline">출발</div>
        <div class="lr-finishline">🏁</div>
        <div class="lr-lanes">${lrLanesHtml(runners)}</div>
      </div>
    </div>`;
  }

  function lrRunningHtml(s) {
    const runners = s.runners || [];
    return `<div class="lr-running">
      <div class="lr-track">
        <div class="lr-startline">출발</div>
        <div class="lr-finishline">🏁</div>
        <div class="lr-lanes">${lrLanesHtml(runners)}</div>
      </div>
      <div class="lr-timerbar"><div class="lr-timerfill" id="lrBar"></div></div>
      <div class="lr-runinfo">⏱ <b id="lrTimer">0.0</b>초 · 🏃 <b>${runners.length}명</b> 질주 중! · 📣 응원 <b id="lrCheerCount">${s.cheerCount || 0}</b></div>
    </div>`;
  }

  function lrDoneHtml(s) {
    const winners = s.winners || [];
    if (!winners.length) {
      return '<div class="lr-empty"><div class="lr-empty-emoji">🏁</div><div class="lr-empty-text">골인한 사람이 없어요!</div></div>';
    }
    const medals = { 1: '🥇', 2: '🥈', 3: '🥉' };
    const order = [];
    if (winners[1]) order.push(winners[1]);
    order.push(winners[0]);
    if (winners[2]) order.push(winners[2]);
    const cols = order.map((w) => `
      <div class="lr-pod-col p${w.rank}">
        <div class="lr-pod-medal">${medals[w.rank] || w.rank + '위'}</div>
        <div class="lr-pod-avatar" style="background:${esc(w.color || '#7c5cff')}">🏃</div>
        <div class="lr-pod-name">${esc(w.nickname)}</div>
        <div class="lr-pod-points">${w.rank}등 · +${w.points}점 🎉</div>
        <div class="lr-pod-block">${w.rank}</div>
      </div>`).join('');
    const rest = (s.finishOrder || []).slice(winners.length, 9);
    return `<div class="lr-done">
      <div class="lr-done-title">🏆 골인! 당첨자 발표</div>
      <div class="lr-podium">${cols}</div>
      ${rest.length ? `<div class="lr-rest">${rest.map((r) => `<span class="lr-rest-chip">${r.rank}위 ${esc(r.nickname)}</span>`).join('')}</div>` : ''}
    </div>`;
  }

  function lrProgressAt(runner, elapsedMs) {
    const samples = runner.samples || [];
    if (!samples.length) return 0;
    const step = (lrRace && lrRace.sampleStepMs) || 200;
    const f = Math.max(0, elapsedMs) / step;
    const i = Math.min(samples.length - 1, Math.floor(f));
    const j = Math.min(samples.length - 1, i + 1);
    const frac = Math.max(0, Math.min(1, f - i));
    return samples[i] + (samples[j] - samples[i]) * frac;
  }

  function lrPositionRunners() {
    if (!lrRace || !state || !state.game || state.game.id !== 'lucky_run') return;
    const g = state.game;
    const now = serverNow();
    const elapsed = now - (lrRace.startedAt || now);
    lrRace.runners.forEach((r) => {
      const el = document.querySelector(`.lr-runner[data-lane="${r.lane}"]`);
      if (!el) return;
      const val = lrProgressAt(r, elapsed);
      el.style.left = (3.5 + (Math.max(0, Math.min(1000, val)) / 1000) * 90) + '%';
      const fx = el.querySelector('.lr-fx');
      if (fx) {
        let mark = '';
        if ((r.boosts || []).some((b) => elapsed >= b.at && elapsed <= b.at + b.dur)) mark = '💨';
        else if ((r.stumbles || []).some((b) => elapsed >= b.at && elapsed <= b.at + b.dur)) mark = '💫';
        if (fx.textContent !== mark) fx.textContent = mark;
      }
    });
    const remain = Math.max(0, (lrRace.endsAt || now) - now);
    setText('lrTimer', (remain / 1000).toFixed(1));
    const bar = $('lrBar');
    if (bar) {
      bar.style.width = Math.max(0, Math.min(100, remain / (lrRace.durationMs || 12000) * 100)) + '%';
      bar.classList.toggle('warn', remain < 3000);
    }
  }

  function lrLoop() {
    if (!state || !state.game || state.game.id !== 'lucky_run' || state.game.status !== 'running') {
      lrRaf = null;
      return;
    }
    lrPositionRunners();
    lrRaf = requestAnimationFrame(lrLoop);
  }

  function lrStartLoop() {
    if (!lrRaf) lrRaf = requestAnimationFrame(lrLoop);
  }

  function lrSpawnCheer(cheer) {
    const track = document.querySelector(`.lr-lane[data-lane="${cheer.lane}"] .lr-lane-track`);
    if (!track) return;
    const runner = document.querySelector(`.lr-runner[data-lane="${cheer.lane}"]`);
    const el = document.createElement('span');
    el.className = 'lr-cheer';
    el.textContent = '📣';
    el.style.left = runner ? runner.style.left : '50%';
    track.appendChild(el);
    setTimeout(() => el.remove(), 1100);
  }

  function updateLuckyRun(g, s) {
    const main = $('lrMain');
    if (!main) return;
    const status = g.status;
    const sig = [
      g.id, status, s.round || 0,
      status === 'done' ? (s.winners || []).map((w) => w.nickname).join(',') : '',
      status === 'idle' ? (s.runners || []).map((r) => r.nickname).join(',') + '|' + (s.candidateCount ?? 0) + '|' + (s.excludedCount ?? 0) : '',
    ].join('|');
    if (status === 'running') {
      if (!lrRace || lrRace.round !== s.round || lrRace.startedAt !== s.startedAt) {
        lrRace = {
          round: s.round, startedAt: s.startedAt, endsAt: s.endsAt,
          sampleStepMs: s.sampleStepMs || 200, durationMs: s.raceDurationMs || 12000,
          runners: s.runners || [],
        };
        lrCheerSeq = 0;
      }
    }
    if (main.dataset.sig !== sig) {
      main.dataset.sig = sig;
      if (status === 'idle') main.innerHTML = lrIdleHtml(s);
      else if (status === 'running') main.innerHTML = lrRunningHtml(s);
      else if (status === 'done') main.innerHTML = lrDoneHtml(s);
    }
    if (status === 'running') {
      if (lrRace) setText('lrBadge', `🏁 ${lrRace.runners.length}명 질주 중!`);
      lrStartLoop();
      lrPositionRunners();
      setText('lrCheerCount', s.cheerCount ?? 0);
      const cheer = s.lastCheer;
      if (cheer && cheer.seq && cheer.seq !== lrCheerSeq) {
        lrCheerSeq = cheer.seq;
        if (cheer.lane) lrSpawnCheer(cheer);
      }
    } else {
      if (lrRaf) { cancelAnimationFrame(lrRaf); lrRaf = null; }
      if (status === 'idle') {
        setText('lrBadge', (s.candidateCount ?? 0) > 0 ? `🏁 출발 대기 · 후보 ${s.candidateCount}명` : '🏁 출발 대기');
      } else if (status === 'done') {
        setText('lrBadge', `🏆 골인! ${(s.winners || []).length}명 당첨`);
      }
    }
  }

  /* ---- 🐶 강아지 부르기 ---- */
  function cpColHtml(e) {
    const team = e.team && e.team.name
      ? `<span class="cp-col-team" style="background:${esc(e.team.color)};color:${esc(e.team.textColor)}">${esc(e.team.name)}</span>` : '';
    return `<div class="cp-col" data-slot="${esc(String(e.slot))}">
        <div class="cp-col-score" data-score>0</div>
        <div class="cp-col-rank" data-rank></div>
        <div class="cp-meter"><div class="cp-meter-fill" data-fill></div></div>
        <div class="cp-col-name">${esc(e.nickname)}${team}</div>
      </div>`;
  }

  function cpIdleHtml(s) {
    return `<div class="cp-idle">
      <div class="cp-idle-dog">🐶</div>
      <div class="cp-idle-title">“일루와~!!” 크게 외쳐 주세요!</div>
      <div class="cp-idle-sub">MC가 <b>🎤 측정 시작</b>을 누르면 9초 동안 소리 크기를 재요.<br>마이크가 안 되면 폰의 <b>📣 손터치로 외치기!</b> 버튼을 연타!</div>
      <div class="cp-idle-count">📱 접속 <b>${s.onlineCount ?? 0}</b>명 · 1등 +${(s.rankPoints || [150, 100, 70])[0]}점 🐶</div>
    </div>`;
  }

  function cpMeasuringHtml(s) {
    const cols = (s.live || []).map(cpColHtml).join('') || '<div class="cp-empty">📱 폰으로 외치면 여기에 소리 막대가 나타나요!</div>';
    return `<div class="cp-stage">
      <div class="cp-timerbar"><div class="cp-timerfill" id="cpBar"></div></div>
      <div class="cp-cols" id="cpCols">${cols}</div>
      <div class="cp-dogrow">
        <div class="cp-dog" id="cpDog"><span class="cp-dog-bubble">왈왈! 일루와~ 🐾</span><span class="cp-dog-emoji">🐶</span></div>
      </div>
    </div>
    <div class="cp-foot"><span>⏱ <b id="cpTimer">9.0</b>초</span><span>🎤 참여 <b id="cpCount">${s.liveTotal ?? 0}</b>명</span><span>마이크 안 되면 폰 버튼 연타!</span></div>`;
  }

  function cpDoneHtml(s) {
    const res = s.results || [];
    if (!res.length) {
      return `<div class="cp-empty-big"><div class="cp-empty-emoji">😴</div><div class="cp-empty-title">아무도 소리를 내지 않았어요!</div><div class="cp-empty-sub">MC가 '🔁 다시 하기'를 누르면 다시 도전할 수 있어요</div></div>`;
    }
    const medals = { 1: '🥇', 2: '🥈', 3: '🥉' };
    const w = res[0];
    const others = res.slice(1, 3);
    const rest = res.slice(3, 12);
    const teamStats = s.teamStats || [];
    const teamBlock = teamStats.length ? `<div class="cp-teams">${teamStats.map((t) => `
        <div class="cp-team-row">
          <span class="cp-team-name" style="color:${esc(t.color)}">${esc(t.name)}</span>
          <span class="cp-team-meta">평균 <b>${t.avgScore}</b> · 최고 <b>${t.bestPeak}</b></span>
        </div>`).join('')}</div>` : '';
    return `<div class="cp-done">
      <div class="cp-winner-hero">
        <div class="cp-winner-dog">🐶</div>
        <div class="cp-winner-info">
          <div class="cp-winner-kicker">🐶 강아지 선택 우승!</div>
          <div class="cp-winner-name">${esc(w.nickname)}</div>
          <div class="cp-winner-score">소리 점수 <b>${w.score}</b> · +${w.points}점 🎉</div>
        </div>
      </div>
      ${others.length ? `<div class="cp-others">${others.map((r) => `
        <div class="cp-other-card r${r.rank}">
          <span class="cp-other-medal">${medals[r.rank] || r.rank + '위'}</span>
          <span class="cp-other-name">${esc(r.nickname)}</span>
          <span class="cp-other-score">${r.score}점</span>
          <span class="cp-other-pts">+${r.points}점</span>
        </div>`).join('')}</div>` : ''}
      ${rest.length ? `<div class="cp-rest">${rest.map((r) => `<span class="cp-rest-chip">${r.rank}위 ${esc(r.nickname)} · ${r.score}</span>`).join('')}</div>` : ''}
      ${teamBlock}
    </div>`;
  }

  function cpTickTimer() {
    if (!state || !state.game || state.game.id !== 'call_puppy') return;
    const g = state.game;
    const s = g.state || {};
    if (g.status !== 'measuring') return;
    const now = serverNow();
    const remain = Math.max(0, (s.endsAt || now) - now);
    setText('cpTimer', (remain / 1000).toFixed(1));
    const total = (s.duration || 9) * 1000;
    const bar = $('cpBar');
    if (bar) {
      bar.style.width = Math.max(0, Math.min(100, remain / total * 100)) + '%';
      bar.classList.toggle('warn', remain < 3000);
    }
  }

  function updateCallPuppy(g, s) {
    const main = $('cpMain');
    if (!main) return;
    const status = g.status;
    const live = s.live || [];
    const sig = [g.id, status, s.round || 0,
      status === 'measuring' ? live.map((x) => x.slot).join(',') : '',
      status === 'done' ? (((s.results || [])[0] || {}).nickname || '') : '',
    ].join('|');
    if (main.dataset.sig !== sig) {
      main.dataset.sig = sig;
      if (status === 'idle') main.innerHTML = cpIdleHtml(s);
      else if (status === 'measuring') main.innerHTML = cpMeasuringHtml(s);
      else if (status === 'done') main.innerHTML = cpDoneHtml(s);
    }
    if (status === 'measuring') {
      setText('cpBadge', `🎤 측정 중! ${s.liveTotal ?? 0}명 참여`);
      setText('cpCount', s.liveTotal ?? 0);
      const colsEl = $('cpCols');
      if (colsEl) {
        colsEl.querySelectorAll('.cp-col').forEach((c) => {
          const e = live.find((x) => String(x.slot) === c.dataset.slot);
          const fill = c.querySelector('[data-fill]');
          const scoreEl = c.querySelector('[data-score]');
          const rankEl = c.querySelector('[data-rank]');
          if (!e) { if (fill) fill.style.height = '0%'; return; }
          const lv = Math.max(0, Math.min(100, Number(e.level) || 0));
          if (fill) fill.style.height = Math.max(3, lv) + '%';
          if (scoreEl) scoreEl.textContent = e.score;
          if (rankEl) rankEl.textContent = e.rank === 1 ? '👑' : '#' + e.rank;
          c.classList.toggle('leader', e.rank === 1);
          c.classList.toggle('hot', lv >= 80);
        });
      }
      const dog = $('cpDog');
      if (dog) {
        const n = Math.max(1, live.length);
        const leader = live.find((x) => x.rank === 1);
        const idx = leader ? live.findIndex((x) => x.slot === leader.slot) : Math.floor((n - 1) / 2);
        const pct = n === 1 ? 50 : ((Math.max(0, idx) + 0.5) / n) * 100;
        dog.style.left = pct + '%';
        dog.classList.toggle('excited', !!leader);
      }
      cpTickTimer();
    } else if (status === 'idle') {
      setText('cpBadge', '🎤 측정 대기');
    } else if (status === 'done') {
      const res = s.results || [];
      setText('cpBadge', res.length ? `🐶 우승! ${res[0].nickname}` : '🐶 결과');
    }
  }

  /* ---- 🏎️ 팀 카트 레이스 ---- */
  let krRace = null;
  let krRaf = null;
  let krBoostSeq = 0;
  const KR_LANE_X = [16.7, 50.0, 83.3];

  function krKartHtml(k) {
    return `<div class="kr-kart" data-kid="${esc(k.kid)}" style="--kc:${esc(k.color)}">
        <span class="kr-kart-fx"></span>
        <span class="kr-kart-emoji">🏎️</span>
        <span class="kr-kart-name">${esc(k.name)}</span>
      </div>`;
  }

  function krIdleHtml(s) {
    const karts = s.karts || [];
    if (!karts.length) {
      return `<div class="kr-empty">
        <div class="kr-empty-emoji">🏎️</div>
        <div class="kr-empty-text">${esc(s.message || '출발할 카트를 기다리는 중이에요!')}</div>
        <div class="kr-empty-sub">${s.mode === 'team'
          ? '관객이 QR로 입장해 팀을 고르면 팀별 카트가 출발선에 서요!'
          : '관객이 QR로 입장하면 여기에 카트가 나타나요!'}</div>
      </div>`;
    }
    const rp = s.rankPoints || [150, 100, 70];
    const modeNote = s.mode === 'team'
      ? '팀 대표 운전수 1명이 ◀ ▶ 운전! 나머지 팀원은 🔥 응원 부스터!'
      : '모두가 각자 카트를 몰고 달려요! ◀ ▶ 3레인';
    const cards = karts.map((k) => `
      <div class="kr-grid-card" style="--kc:${esc(k.color)}">
        <span class="kr-gc-emoji">🏎️</span>
        <span class="kr-gc-name">${esc(k.name)}</span>
        <span class="kr-gc-driver">${k.driverName
          ? `운전수 <b>${esc(k.driverName)}</b>`
          : (s.mode === 'team' ? '운전수 자동 배정 대기' : '')}</span>
      </div>`).join('');
    return `<div class="kr-idle">
      <div class="kr-idle-hint">🏁 <b>${karts.length}대</b> 출발선 대기 중 · ${esc(modeNote)}</div>
      <div class="kr-idle-cards">${cards}</div>
      <div class="kr-idle-legend">
        <span>⚡ 부스터 패드 = 1.3초 가속</span>
        <span>🚧 장애물 = 1.2초 감속</span>
        <span>🥇 +${rp[0]} · 🥈 +${rp[1]} · 🥉 +${rp[2]}</span>
      </div>
    </div>`;
  }

  function krTrackHtml(s, karts, items) {
    const itemsHtml = (items || []).map((it) => `
      <div class="kr-item kr-item-${it.kind} ${it.used ? 'used' : ''}" data-item="${esc(it.id)}"
           style="left:${KR_LANE_X[it.lane] || 50}%;bottom:${(4 + Math.max(0, Math.min(1000, it.dist)) / 1000 * 87).toFixed(1)}%">${it.kind === 'boost' ? '⚡' : '🚧'}</div>`).join('');
    const kartsHtml = (karts || []).map(krKartHtml).join('');
    return `<div class="kr-track" id="krTrack">
        <div class="kr-lane-bg l0"></div><div class="kr-lane-bg l1"></div><div class="kr-lane-bg l2"></div>
        <div class="kr-finish"><span>🏁 FINISH</span></div>
        <div class="kr-start"><span>START</span></div>
        <div class="kr-mark m1"><span>250m</span></div>
        <div class="kr-mark m2"><span>500m</span></div>
        <div class="kr-mark m3"><span>750m</span></div>
        ${itemsHtml}
        ${kartsHtml}
      </div>`;
  }

  function krBoardRow(r) {
    const medal = ({ 1: '🥇', 2: '🥈', 3: '🥉' })[r.rank] || r.rank;
    const gauge = r.isTeam
      ? `<span class="kr-mini-gauge"><i style="width:${Math.max(0, Math.min(100, Number(r.cheerGauge) || 0))}%"></i></span>` : '';
    const teamBadge = r.isTeam && r.driverName ? `<small>${esc(r.driverName)}</small>` : '';
    return `<div class="kr-brow ${r.rank <= 3 ? 'r' + r.rank : ''}" data-kid="${esc(r.kid)}" style="--kc:${esc(r.color)}">
        <span class="kr-brank">${medal}</span>
        <span class="kr-bname"><i class="kr-bdot" style="background:${esc(r.color)}"></i>${esc(r.name)}${teamBadge}</span>
        ${gauge}
        <span class="kr-bdist">${r.finished ? '🏁' : Math.round(Number(r.progressPct) || 0) + '%'}</span>
        <span class="kr-bfx">${r.stun ? '💥' : ''}</span>
      </div>`;
  }

  function krRunningHtml(s) {
    const board = (s.rankings || []).map(krBoardRow).join('');
    return `<div class="kr-running">
        ${krTrackHtml(s, s.karts, s.items)}
        <div class="kr-side">
          <div class="kr-side-head"><span>🏁 실시간 순위</span><span class="kr-timer">⏱ <b id="krTimer">--</b>초</span></div>
          <div class="kr-board" id="krBoard">${board}</div>
          <div class="kr-side-foot">⚡ 부스터 · 🚧 장애물 · 🔥 응원 게이지 100% = 자동 부스트</div>
        </div>
        <div class="kr-boost-note" id="krBoostNote"></div>
      </div>`;
  }

  function krDoneHtml(s) {
    const res = s.results || [];
    if (!res.length) {
      return '<div class="kr-empty"><div class="kr-empty-emoji">🏁</div><div class="kr-empty-text">골인한 카트가 없어요!</div></div>';
    }
    const medals = { 1: '🥇', 2: '🥈', 3: '🥉' };
    const top = res.slice(0, 3);
    const rest = res.slice(3, 12);
    const order = [];
    if (top[1]) order.push(top[1]);
    order.push(top[0]);
    if (top[2]) order.push(top[2]);
    const cols = order.map((w) => `
      <div class="kr-pod-col p${w.rank}">
        <div class="kr-pod-medal">${medals[w.rank] || w.rank + '위'}</div>
        <div class="kr-pod-avatar" style="background:${esc(w.color || '#f97316')}">🏎️</div>
        <div class="kr-pod-name">${esc(w.name)}</div>
        ${w.isTeam ? `<div class="kr-pod-driver">운전수 ${esc(w.driverName)}</div>` : ''}
        <div class="kr-pod-points">${w.rank}등 · +${w.points}점 🎉</div>
        <div class="kr-pod-block">${w.rank}</div>
      </div>`).join('');
    return `<div class="kr-done">
      <div class="kr-done-title">🏆 레이스 결과!</div>
      <div class="kr-podium">${cols}</div>
      ${rest.length ? `<div class="kr-rest">${rest.map((r) => `<span class="kr-rest-chip">${r.rank}위 ${esc(r.name)}${r.isTeam ? ` <small>(${esc(r.driverName)})</small>` : ''}${r.points ? ` · +${r.points}` : ''}</span>`).join('')}</div>` : ''}
    </div>`;
  }

  function krPositionKarts() {
    if (!krRace || !state || !state.game || state.game.id !== 'kart_race') return;
    const g = state.game;
    if (g.status !== 'running') return;
    const elapsed = Math.max(0, serverNow() - krRace.snapshotAt) / 1000;
    krRace.karts.forEach((k) => {
      const el = document.querySelector(`.kr-kart[data-kid="${k.kid}"]`);
      if (!el) return;
      const speed = k.finished ? 0 : (Number(k.speed) || 0);
      const dist = Math.min(1000, (Number(k.dist) || 0) + speed * elapsed);
      el.style.left = ((KR_LANE_X[k.lane] || 50) + (Number(k.bias) || 0)) + '%';
      el.style.bottom = (4 + dist / 1000 * 87).toFixed(2) + '%';
      let mark = '';
      if (k.stun) mark = '💥';
      else if (k.padBoost || k.cheerBoost) mark = '⚡';
      const fx = el.querySelector('.kr-kart-fx');
      if (fx && fx.textContent !== mark) fx.textContent = mark;
      el.classList.toggle('stun', !!k.stun);
      el.classList.toggle('boost', !!(k.padBoost || k.cheerBoost));
      el.classList.toggle('finished', !!k.finished);
    });
    const remain = Math.max(0, (krRace.endsAt || serverNow()) - serverNow());
    setText('krTimer', (remain / 1000).toFixed(1));
  }

  function krLoop() {
    if (!state || !state.game || state.game.id !== 'kart_race' || state.game.status !== 'running') {
      krRaf = null;
      return;
    }
    krPositionKarts();
    krRaf = requestAnimationFrame(krLoop);
  }

  function krStartLoop() {
    if (!krRaf) krRaf = requestAnimationFrame(krLoop);
  }

  function krShowBoost(lb) {
    const note = $('krBoostNote');
    if (note) {
      note.textContent = `🔥 ${lb.name} 응원 부스트!`;
      note.classList.remove('show');
      void note.offsetWidth;
      note.classList.add('show');
    }
    const el = document.querySelector(`.kr-kart[data-kid="${lb.kid}"]`);
    if (el) {
      el.classList.remove('cheer-pop');
      void el.offsetWidth;
      el.classList.add('cheer-pop');
    }
  }

  function updateKartRace(g, s) {
    const main = $('krMain');
    if (!main) return;
    const status = g.status;
    const sig = [
      g.id, status, s.round || 0,
      status === 'done' ? (s.results || []).slice(0, 3).map((w) => w.name).join(',') : '',
      status === 'idle' ? (s.karts || []).map((k) => k.kid + ':' + (k.driverName || '')).join(',') : '',
    ].join('|');
    if (main.dataset.sig !== sig) {
      main.dataset.sig = sig;
      if (status === 'idle') main.innerHTML = krIdleHtml(s);
      else if (status === 'running') main.innerHTML = krRunningHtml(s);
      else if (status === 'done') main.innerHTML = krDoneHtml(s);
    }
    if (status === 'running') {
      if (!krRace || krRace.round !== s.round) krBoostSeq = 0;
      krRace = {
        round: s.round, startedAt: s.startedAt, endsAt: s.endsAt,
        limitMs: s.raceLimitMs || 24000, karts: s.karts || [], snapshotAt: serverNow(),
      };
      const done = (s.rankings || []).filter((r) => r.finished).length;
      setText('krBadge', `🏁 ${done}/${(s.karts || []).length} 골인 · 🔥 응원 ${s.cheerTotal || 0}회`);
      const board = $('krBoard');
      if (board) board.innerHTML = (s.rankings || []).map(krBoardRow).join('');
      const track = $('krTrack');
      if (track) {
        (s.items || []).forEach((it) => {
          const els = track.querySelectorAll('.kr-item');
          els.forEach((el) => { if (el.dataset.item === it.id) el.classList.toggle('used', !!it.used); });
        });
      }
      krStartLoop();
      krPositionKarts();
      const lb = s.lastBoost;
      if (lb && lb.seq && lb.seq !== krBoostSeq) {
        krBoostSeq = lb.seq;
        krShowBoost(lb);
      }
    } else {
      if (krRaf) { cancelAnimationFrame(krRaf); krRaf = null; }
      if (status === 'idle') {
        setText('krBadge', (s.karts && s.karts.length) ? `🏁 출발 대기 · ${s.karts.length}대` : '🏁 출발 대기');
      } else if (status === 'done') {
        const fin = (s.results || []).filter((r) => r.finished).length;
        setText('krBadge', fin > 0 ? `🏆 레이스 끝! ${fin}대 골인` : '🏆 레이스 결과!');
      }
    }
  }

  /* ---- ❄️ 눈싸움 ---- */
  let sbSeenSeq = 0;
  let sbLayout = {};
  let sbActorPrevScore = {};
  let sbFlakesBuilt = false;

  function sbBuildFlakes() {
    const layer = $('sbSnow');
    if (!layer || layer.dataset.built) return;
    layer.dataset.built = '1';
    const parts = [];
    for (let i = 0; i < 30; i++) {
      const left = (i * 37 + 11) % 100;
      const dur = 5.5 + ((i * 13) % 55) / 10;
      const delay = -((i * 7) % 60) / 10;
      const size = 12 + (i % 4) * 7;
      parts.push(`<span class="sb-flake" style="left:${left}%;font-size:${size}px;animation-duration:${dur.toFixed(1)}s;animation-delay:${delay.toFixed(1)}s">${i % 3 === 0 ? '❄' : (i % 3 === 1 ? '❅' : '❆')}</span>`);
    }
    layer.innerHTML = parts.join('');
  }

  function sbIdleHtml(s) {
    return `<div class="sb-idle">
      <div class="sb-idle-man">⛄</div>
      <div class="sb-idle-title">“꾹~ 눌렀다 떼면 눈덩이 발사!”</div>
      <div class="sb-idle-sub">MC가 <b>❄️ 눈싸움 시작!</b>을 누르면 ${s.duration || 20}초 동안 눈싸움이 시작돼요.<br>골든존(65~90%)에서 떼면 <b>⚡ 슈퍼 눈덩이</b> · 일반 명중 +${s.normalPoints || 10} · 슈퍼 명중 +${s.superPoints || 25}점!</div>
      <div class="sb-idle-mode">${s.mode === 'team' ? '👥 팀 대항전 — 상대 팀을 향해 던져라!' : '🎯 전원 난전 — 아무나 맞춰라!'}</div>
    </div>`;
  }

  function sbActorHtml(a) {
    const team = a.team && a.team.name
      ? `<span class="sb-actor-team" style="background:${esc(a.team.color)};color:${esc(a.team.textColor)}">${esc(a.team.name)}</span>` : '';
    return `<div class="sb-actor" data-token="${esc(a.token)}" style="--ac:${esc(a.color)};--atc:${esc(a.textColor)}">
        <div class="sb-actor-score" data-score>${a.points || 0}</div>
        <div class="sb-actor-avatar">${esc(a.avatar || '⛄')}</div>
        <div class="sb-actor-name">${esc(a.nickname)}${team}</div>
      </div>`;
  }

  function sbRunningHtml(s) {
    const actors = (s.actors || []).map(sbActorHtml).join('')
      || '<div class="sb-empty">📱 폰으로 입장하면 여기에 눈싸움 캐릭터가 나타나요!</div>';
    return `<div class="sb-running">
      <div class="sb-field" id="sbField">
        <div class="sb-snowground"></div>
        <div class="sb-actors" id="sbActors">${actors}</div>
        <div class="sb-fx" id="sbFx"></div>
      </div>
      <div class="sb-foot">
        <div class="sb-timerbar"><div class="sb-timerfill" id="sbBar"></div></div>
        <div class="sb-foot-row">
          <span>⏱ <b id="sbTimer">${s.duration || 20}.0</b>초</span>
          <span>🎯 던진 눈덩이 <b id="sbThrowCount">${s.totalThrows || 0}</b>개</span>
          <span>골든존 ${Math.round(s.goldMin || 65)}~${Math.round(s.goldMax || 90)}% = ⚡ 슈퍼 +${s.superPoints || 25}점 · 일반 +${s.normalPoints || 10}점</span>
        </div>
      </div>
    </div>`;
  }

  function sbDoneHtml(s) {
    const res = s.results || [];
    const medals = { 1: '🥇', 2: '🥈', 3: '🥉' };
    let hero = '';
    if (s.mode === 'team' && s.winnerTeam) {
      const wt = s.winnerTeam;
      const mvp = s.mvp;
      hero = `<div class="sb-team-hero" style="--wc:${esc(wt.color)}">
          <div class="sb-hero-crown">👑 우승 팀</div>
          <div class="sb-hero-team" style="background:${esc(wt.color)};color:${esc(wt.textColor)}">${esc(wt.name)}</div>
          <div class="sb-hero-total">${wt.total}점 <small>· 명중 ${wt.hits}회</small></div>
          ${mvp ? `<div class="sb-hero-mvp">⭐ MVP <b>${esc(mvp.nickname)}</b> · ${mvp.points}점 (${mvp.hits}명중)</div>` : ''}
        </div>
        <div class="sb-standings">${(s.teamStandings || []).map((t) => `<span class="sb-standing"><i style="background:${esc(t.color)}"></i>${t.rank}위 ${esc(t.name)} <b>${t.total}점</b> · ${t.hits}명중</span>`).join('')}</div>`;
    } else if (res.length) {
      const top = res.slice(0, 3);
      const order = [];
      if (top[1]) order.push(top[1]);
      order.push(top[0]);
      if (top[2]) order.push(top[2]);
      hero = `<div class="sb-podium">${order.map((w) => `
          <div class="sb-pod-col p${w.rank}">
            <div class="sb-pod-medal">${medals[w.rank] || w.rank + '위'}</div>
            <div class="sb-pod-avatar" style="background:${esc(w.color || '#38bdf8')}">${esc(w.avatar || '⛄')}</div>
            <div class="sb-pod-name">${esc(w.nickname)}</div>
            <div class="sb-pod-points">${w.points}점 · ${w.hits}명중</div>
            <div class="sb-pod-block">${w.rank}</div>
          </div>`).join('')}</div>`;
    }
    const awards = s.awards || {};
    const awardCards = [];
    if (awards.mostHits) {
      awardCards.push(`<div class="sb-award"><span class="sb-award-icon">🎯</span><div><div class="sb-award-title">최다 명중</div><div class="sb-award-name">${esc(awards.mostHits.nickname)}</div><div class="sb-award-val">${awards.mostHits.value}회 명중</div></div></div>`);
    }
    if (awards.superKing) {
      const sk = awards.superKing;
      awardCards.push(`<div class="sb-award"><span class="sb-award-icon">⚡</span><div><div class="sb-award-title">슈퍼 눈덩이 왕</div><div class="sb-award-name">${esc(sk.nickname)}</div><div class="sb-award-val">${sk.basis === 'superHits' ? `${sk.value}번 슈퍼 명중` : `슈퍼 눈덩이 ${sk.value}번`}</div></div></div>`);
    }
    const rest = s.mode === 'team' ? res.slice(0, 8) : res.slice(3, 10);
    const restHtml = res.length ? `<div class="sb-rest">${rest.map((r) => `<span class="sb-rest-chip">${r.rank}위 ${esc(r.nickname)}${r.team && r.team.name ? ` <i style="background:${esc(r.team.color)}"></i>${esc(r.team.name)}` : ''} · ${r.points}점</span>`).join('')}</div>` : '<div class="sb-rest-empty">아무도 눈덩이를 던지지 않았어요! 😅</div>';
    return `<div class="sb-done">
      <div class="sb-done-title">❄️ 눈싸움 결과!</div>
      ${hero}
      ${awardCards.length ? `<div class="sb-awards">${awardCards.join('')}</div>` : ''}
      ${restHtml}
    </div>`;
  }

  function sbComputeLayout(s) {
    const actors = s.actors || [];
    const pos = {};
    if (s.mode === 'team') {
      const groups = [];
      actors.forEach((a) => {
        const tid = (a.team && a.team.id) || '__none';
        let g = groups.find((x) => x.id === tid);
        if (!g) { g = { id: tid, members: [] }; groups.push(g); }
        g.members.push(a);
      });
      groups.forEach((g, gi) => {
        const cx = ((gi + 0.5) / groups.length) * 100;
        const n = g.members.length;
        const spread = Math.min(22, n * 5.5);
        g.members.forEach((a, mi) => {
          const x = cx + (n === 1 ? 0 : ((mi / (n - 1)) - 0.5) * spread);
          const y = 15 + (mi % 3) * 15 + (mi >= 3 ? 4 : 0);
          pos[a.token] = { x: Math.max(4, Math.min(96, x)), y };
        });
      });
    } else {
      const n = actors.length;
      actors.forEach((a, i) => {
        const x = ((i + 0.5) / Math.max(1, n)) * 100;
        const y = 16 + (i % 2) * 16 + (i % 3 === 2 ? 6 : 0);
        pos[a.token] = { x, y };
      });
    }
    return pos;
  }

  function sbPopup(x, y, text, cls) {
    const fx = $('sbFx');
    if (!fx) return;
    const el = document.createElement('div');
    el.className = 'sb-pop sb-pop-' + (cls || 'hit');
    el.textContent = text;
    el.style.left = x + '%';
    el.style.bottom = y + '%';
    fx.appendChild(el);
    setTimeout(() => el.remove(), 1100);
  }

  function sbActorEl(token) {
    const list = document.querySelectorAll('#sbActors .sb-actor');
    for (let i = 0; i < list.length; i++) {
      if (list[i].dataset.token === token) return list[i];
    }
    return null;
  }

  function sbImpact(ev, x, y) {
    const fx = $('sbFx');
    if (!fx) return;
    if (ev.hit) {
      const burst = document.createElement('div');
      burst.className = 'sb-burst' + (ev.kind === 'super' ? ' super' : '');
      burst.textContent = '💥';
      burst.style.left = x + '%';
      burst.style.bottom = y + '%';
      fx.appendChild(burst);
      setTimeout(() => burst.remove(), 650);
      sbPopup(x, y + 13, ev.kind === 'super' ? `슈퍼 +${ev.points}!` : `+${ev.points}`, ev.kind === 'super' ? 'super' : 'hit');
      const tel = ev.target ? sbActorEl(ev.target.token) : null;
      if (tel) {
        tel.classList.remove('hit');
        void tel.offsetWidth;
        tel.classList.add('hit');
        setTimeout(() => tel.classList.remove('hit'), 500);
      }
    } else {
      const puff = document.createElement('div');
      puff.className = 'sb-puff';
      puff.textContent = '❄️';
      puff.style.left = x + '%';
      puff.style.bottom = y + '%';
      fx.appendChild(puff);
      setTimeout(() => puff.remove(), 650);
      sbPopup(x, y + 11, '빗나감!', 'miss');
      const tel = ev.target ? sbActorEl(ev.target.token) : null;
      if (tel) {
        tel.classList.remove('dodge');
        void tel.offsetWidth;
        tel.classList.add('dodge');
        setTimeout(() => tel.classList.remove('dodge'), 450);
      }
    }
  }

  function sbLaunch(ev) {
    const fx = $('sbFx');
    if (!fx) return;
    const from = sbLayout[ev.token] || { x: 50, y: 20 };
    if (ev.kind === 'crumble') {
      sbPopup(from.x, from.y + 12, '💦 뭉개짐!', 'crumble');
      const el = sbActorEl(ev.token);
      if (el) {
        el.classList.remove('dodge');
        void el.offsetWidth;
        el.classList.add('dodge');
      }
      return;
    }
    let to = ev.target && sbLayout[ev.target.token];
    if (!to) to = { x: 18 + Math.random() * 64, y: 22 };
    let landX = to.x;
    let landY = to.y;
    if (!ev.hit) {
      landX = Math.max(5, Math.min(95, to.x + (Math.random() * 2 - 1) * 9));
      landY = Math.max(8, to.y + (Math.random() * 2 - 1) * 6);
    }
    const ball = document.createElement('div');
    ball.className = 'sb-ball ' + ev.kind;
    ball.textContent = ev.kind === 'super' ? '⚡❄️' : '❄️';
    ball.style.left = from.x + '%';
    ball.style.bottom = from.y + '%';
    fx.appendChild(ball);
    const dur = ev.kind === 'super' ? 460 : 400;
    const arc = ev.kind === 'super' ? 26 : 18;
    const t0 = performance.now();
    function step(t) {
      const p = Math.min(1, (t - t0) / dur);
      const x = from.x + (landX - from.x) * p;
      const y = from.y + (landY - from.y) * p + Math.sin(Math.PI * p) * arc;
      ball.style.left = x + '%';
      ball.style.bottom = y + '%';
      ball.style.transform = `translate(-50%, 50%) rotate(${Math.round(p * 540)}deg)`;
      if (p < 1) requestAnimationFrame(step);
      else {
        ball.remove();
        sbImpact(ev, landX, landY);
      }
    }
    requestAnimationFrame(step);
  }

  function sbTickTimer() {
    if (!state || !state.game || state.game.id !== 'snowball_fight') return;
    const g = state.game;
    const s = g.state || {};
    if (g.status !== 'running') return;
    const now = serverNow();
    const remain = Math.max(0, (s.endsAt || now) - now);
    setText('sbTimer', (remain / 1000).toFixed(1));
    const bar = $('sbBar');
    if (bar) {
      bar.style.width = Math.max(0, Math.min(100, remain / ((s.duration || 20) * 1000) * 100)) + '%';
      bar.classList.toggle('warn', remain < 5000);
    }
  }

  function updateSnowball(g, s) {
    const main = $('sbMain');
    if (!main) return;
    sbBuildFlakes();
    const status = g.status;
    const sig = [g.id, status, s.round || 0].join('|');
    if (main.dataset.sig !== sig) {
      main.dataset.sig = sig;
      sbSeenSeq = 0;
      sbLayout = {};
      sbActorPrevScore = {};
      if (status === 'idle') main.innerHTML = sbIdleHtml(s);
      else if (status === 'running') main.innerHTML = sbRunningHtml(s);
      else if (status === 'done') main.innerHTML = sbDoneHtml(s);
    }
    if (status === 'running') {
      const modeTxt = s.mode === 'team' ? '팀 대항전' : '전원 난전';
      setText('sbBadge', `❄️ ${modeTxt} · ${(s.actors || []).length}명 참전`);
      const actors = s.actors || [];
      const layout = sbComputeLayout(s);
      sbLayout = layout;
      const actorsEl = $('sbActors');
      if (actorsEl) {
        const tokSig = actors.map((a) => a.token).join(',');
        if (actorsEl.dataset.sig !== tokSig) {
          actorsEl.dataset.sig = tokSig;
          actorsEl.innerHTML = actors.map(sbActorHtml).join('')
            || '<div class="sb-empty">📱 폰으로 입장하면 여기에 눈싸움 캐릭터가 나타나요!</div>';
          sbActorPrevScore = {};
        }
        const els = actorsEl.querySelectorAll('.sb-actor');
        els.forEach((el) => {
          const a = actors.find((x) => x.token === el.dataset.token);
          if (!a) return;
          const p = layout[a.token] || { x: 50, y: 20 };
          el.style.left = p.x + '%';
          el.style.bottom = p.y + '%';
          const sc = el.querySelector('[data-score]');
          if (sc) sc.textContent = String(a.points || 0);
          if (sbActorPrevScore[a.token] !== undefined && (a.points || 0) > sbActorPrevScore[a.token]) {
            el.classList.remove('scored');
            void el.offsetWidth;
            el.classList.add('scored');
          }
          sbActorPrevScore[a.token] = a.points || 0;
        });
      }
      (s.recentThrows || []).forEach((ev) => {
        if (ev.seq > sbSeenSeq) {
          sbSeenSeq = ev.seq;
          sbLaunch(ev);
        }
      });
      setText('sbThrowCount', s.totalThrows || 0);
      sbTickTimer();
    } else if (status === 'idle') {
      setText('sbBadge', '❄️ 준비');
    } else if (status === 'done') {
      setText('sbBadge', s.winnerTeam ? `🏆 우승 ${s.winnerTeam.name}!` : (s.mvp ? `🏆 1위 ${s.mvp.nickname}!` : '🏆 눈싸움 끝!'));
    }
  }

  function updateGeneric(g, s) {
    setText('genHeadline', s.headline || `${g.emoji} ${g.name}`);
    setText('genBig', s.big || '');
    setText('genSub', s.sub || '');
    const rows = $('genRows');
    if (rows) {
      const list = s.rows || [];
      rows.innerHTML = list.map((r) => `<div class="gen-row"><span>${esc(r.label ?? '')}</span><b>${esc(r.value ?? '')}</b></div>`).join('');
    }
  }

  /* --------------------------------------------------------------- timers */
  function tickTimers() {
    if (!state || !state.game) return;
    const g = state.game;
    const s = g.state || {};
    const now = serverNow();

    if (g.id === 'tap_rush') {
      if (g.status === 'countdown' && s.countdownEndsAt) {
        const remain = Math.max(0, s.countdownEndsAt - now);
        setText('countdownNum', Math.max(1, Math.ceil(remain / 1000)));
      }
      if (g.status === 'running' && s.endsAt) {
        const total = (s.duration || 10) * 1000;
        const remain = Math.max(0, s.endsAt - now);
        setText('tapTimeBig', Math.ceil(remain / 1000));
        setText('tapTime', (remain / 1000).toFixed(1));
        const pct = Math.max(0, Math.min(100, remain / total * 100));
        const bar = $('tapTimerBar');
        if (bar) { bar.style.width = pct + '%'; bar.classList.toggle('warn', remain < 3000); }
        const ring = $('tapRing');
        if (ring) { ring.style.setProperty('--p', pct.toFixed(1)); ring.classList.toggle('warn', remain < 3000); }
      }
    } else if (g.id === 'ox_quiz' && g.status === 'question' && s.endsAt) {
      const total = (s.questionTime || 15) * 1000;
      const remain = Math.max(0, s.endsAt - now);
      const bar = $('oxTimerBar');
      if (bar) {
        bar.style.width = Math.max(0, Math.min(100, remain / total * 100)) + '%';
        bar.classList.toggle('warn', remain < 4000);
      }
    } else if (g.id === 'chosung_quiz' && g.status === 'question' && s.endsAt) {
      const total = (s.questionTime || 20) * 1000;
      const remain = Math.max(0, s.endsAt - now);
      const bar = $('choTimerBar');
      if (bar) {
        bar.style.width = Math.max(0, Math.min(100, remain / total * 100)) + '%';
        bar.classList.toggle('warn', remain < 5000);
      }
    } else if (g.id === 'balloon_pop') {
      if (g.status === 'countdown' && s.countdownEndsAt) {
        const remain = Math.max(0, s.countdownEndsAt - now);
        setText('bpCountdownNum', Math.max(1, Math.ceil(remain / 1000)));
      }
    } else if (g.id === 'blind_timer') {
      if (g.status === 'countdown' && s.countdownEndsAt) {
        const remain = Math.max(0, s.countdownEndsAt - now);
        setText('btCountNum', Math.max(1, Math.ceil(remain / 1000)));
      } else if (g.status === 'running' && s.startedAt) {
        const elapsed = now - s.startedAt;
        const showMs = (s.showTime || 3) * 1000;
        const clock = $('btClock');
        const note = $('btNote');
        const bar = $('btProgressFill');
        const prog = $('btProgress');
        if (clock && elapsed < showMs) {
          if (clock.classList.contains('masked')) clock.classList.remove('masked');
          clock.innerHTML = `${(elapsed / 1000).toFixed(2)}<small>초</small>`;
          if (bar) bar.style.width = Math.max(0, 100 - elapsed / showMs * 100) + '%';
          if (prog) prog.classList.remove('hidden');
          if (note) note.textContent = '타이머가 곧 사라져요! 눈으로 잘 외워 두세요 👀';
        } else if (clock) {
          if (!clock.classList.contains('masked')) {
            clock.classList.add('masked');
            clock.innerHTML = '??.??';
          }
          if (prog) prog.classList.add('hidden');
          if (note) note.textContent = '머릿속으로 10초를 세세요! 🤫 (지금! ✋ 은 딱 한 번)';
        }
      }
    } else if (g.id === 'call_puppy') {
      cpTickTimer();
    } else if (g.id === 'snowball_fight') {
      sbTickTimer();
    }
  }

  /* -------------------------------------------------------------- danmaku */
  const DM_LANES = 8;
  let laneFreeAt = new Array(DM_LANES).fill(0);

  function laneTop(i) {
    const h = Math.max(50, Math.min(96, (window.innerHeight - 150) / DM_LANES));
    return 78 + i * h;
  }

  function spawnDanmaku(msg) {
    if (!state || !state.danmakuEnabled) return;
    const layer = $('danmaku-layer');
    const el = document.createElement('div');
    el.className = 'dm';
    // 팀전 ON이면 팀 색깔 배지: [청팀] 닉네임 | 메시지
    const team = msg.team && msg.team.name ? msg.team : null;
    if (team) {
      const badge = document.createElement('span');
      badge.className = 'dm-team';
      badge.textContent = `[${team.name}]`;
      badge.style.background = team.color || '#7c5cff';
      badge.style.color = team.textColor || '#ffffff';
      el.appendChild(badge);
    }
    const nick = document.createElement('span');
    nick.className = 'dm-nick';
    nick.textContent = msg.nickname || '';
    const txt = document.createElement('span');
    txt.className = 'dm-text';
    txt.textContent = msg.text || '';
    el.appendChild(nick);
    if (team) {
      const sep = document.createElement('span');
      sep.className = 'dm-sep';
      sep.textContent = '|';
      el.appendChild(sep);
    }
    el.appendChild(txt);
    el.style.color = msg.color || '#ffd166';
    el.style.animationName = 'none';   // 폭을 재는 동안에는 애니메이션을 시작하지 않음
    layer.appendChild(el);

    const now = performance.now();
    let lane = 0;
    for (let i = 1; i < DM_LANES; i++) {
      if (laneFreeAt[i] < laneFreeAt[lane]) lane = i;
    }
    const startAt = Math.max(now, laneFreeAt[lane]);

    const layerW = layer.clientWidth || window.innerWidth;
    const w = el.offsetWidth || 300;
    const gap = 56;
    const dist = layerW + w + gap;
    const speed = Math.max(200, layerW / 7.2);     // 화면 폭을 약 7초에 걸쳐 통과
    const dur = (dist / speed) * 1000;

    el.style.top = laneTop(lane) + 'px';
    el.style.setProperty('--dm-dist', `-${dist}px`);
    // 애니메이션 이름은 길이(duration)·시작 지연(delay)을 먼저 정한 뒤 붙인다.
    // 이름을 먼저 붙이면 기본 0s 애니메이션이 곧바로 끝나 animationend → remove() 로 사라진다.
    el.style.animationDuration = dur + 'ms';
    el.style.animationDelay = Math.max(0, startAt - now) + 'ms';
    el.style.animationName = 'dm-move';

    laneFreeAt[lane] = startAt + dur + 120;   // 줄(레인)이 빌 때까지 다음 메시지는 기다림
    el.addEventListener('animationend', () => el.remove());
    setTimeout(() => el.remove(), (startAt - now) + dur + 800);
  }

  function clearDanmaku() {
    const layer = $('danmaku-layer');
    if (layer) layer.innerHTML = '';
    laneFreeAt = new Array(DM_LANES).fill(0);
  }

  /* ------------------------------------------------------------- confetti */
  const CONFETTI_COLORS = ['#ffd166', '#ff6b6b', '#4ecdc4', '#a78bfa', '#f472b6', '#60a5fa', '#bef264', '#fb923c'];

  function burstConfetti() {
    const stage = $('stage');
    if (!stage) return;
    for (let i = 0; i < 72; i++) {
      const el = document.createElement('div');
      el.className = 'confetti-piece';
      el.style.left = Math.random() * 100 + '%';
      el.style.background = CONFETTI_COLORS[i % CONFETTI_COLORS.length];
      el.style.animationDuration = (2.2 + Math.random() * 2.4) + 's';
      el.style.animationDelay = (Math.random() * 0.7) + 's';
      el.style.width = (7 + Math.random() * 8) + 'px';
      el.style.height = (11 + Math.random() * 10) + 'px';
      stage.appendChild(el);
      setTimeout(() => el.remove(), 5600);
    }
  }

  /* ---------------------------------------------------------------- toast */
  function toast(text) {
    const t = $('toast');
    if (!t) return;
    t.textContent = text;
    t.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove('show'), 2400);
  }

  /* ---------------------------------------------------------------- modal */
  function showPinModal(err) {
    $('pinModal').classList.remove('hidden');
    $('pinError').textContent = err || '';
    setTimeout(() => $('pinInput').focus(), 30);
  }
  $('pinSubmit').onclick = () => {
    const v = $('pinInput').value.trim();
    if (!v) return;
    pin = v;
    sessionStorage.setItem('qrr_host_pin', v);
    joinHost();
  };
  $('pinInput').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') $('pinSubmit').click();
  });

  /* -------------------------------------------------------------- buttons */
  $('btnTeamMode').onclick = () => {
    if (!state) return;
    const next = !state.teamMode;
    sendAction('team_toggle', { enabled: next }, () => {
      toast(next ? '👥 팀전 ON! 관객이 폰에서 팀을 직접 골라요' : '👤 개인전으로 전환했어요');
    });
  };
  $('teamAddBtn').onclick = addTeamFromInput;
  $('teamAddInput').addEventListener('keydown', (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === 'Enter') { e.preventDefault(); addTeamFromInput(); }
  });
  $('lbTabs').querySelectorAll('.lb-tab').forEach((b) => {
    b.onclick = () => { lbTab = b.dataset.tab; renderLeaderboard(); };
  });

  /* ---------------------------------------------------------- QR big modal */
  function fitUrlText(el, maxPx) {
    if (!el || !el.textContent) return;
    el.style.fontSize = '';
    const cs = getComputedStyle(el);
    const base = parseFloat(cs.fontSize) || 16;
    let size = Math.min(maxPx || base, base);
    if (!(size > 0)) size = base;
    el.style.fontSize = size.toFixed(1) + 'px';
    const range = document.createRange();
    const avail = () => {
      const c = getComputedStyle(el);
      return el.clientWidth - (parseFloat(c.paddingLeft) || 0) - (parseFloat(c.paddingRight) || 0) - 2;
    };
    let guard = 0;
    while (el.clientWidth > 0 && size > 9 && guard < 40) {
      range.selectNodeContents(el);
      const w = range.getBoundingClientRect().width;
      const a = avail();
      if (w <= a || a <= 20) break;
      size *= Math.max(0.82, Math.min(0.985, (a / w) * 0.99));
      el.style.fontSize = size.toFixed(1) + 'px';
      guard++;
    }
  }
  function fitStageText() {
    requestAnimationFrame(() => {
      const u = $('lobbyJoinUrl');
      if (u) fitUrlText(u, 40);
    });
  }
  function openQrModal() {
    const m = $('qrModal');
    if (!m) return;
    m.classList.remove('hidden');
    requestAnimationFrame(() => fitUrlText($('qrModalUrl'), 44));
    const c = $('qrModalClose');
    if (c) c.focus({ preventScroll: true });
  }
  function closeQrModal() {
    const m = $('qrModal');
    if (m) m.classList.add('hidden');
  }
  $('btnQrBig').onclick = openQrModal;
  $('qrModalClose').onclick = closeQrModal;
  $('qrModal').addEventListener('click', (e) => { if (e.target === $('qrModal')) closeQrModal(); });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !$('qrModal').classList.contains('hidden')) closeQrModal();
  });
  $('footerQrBox').onclick = openQrModal;
  $('footerQrBox').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openQrModal(); }
  });
  $('stage').addEventListener('click', (e) => {
    if (e.target && e.target.closest && e.target.closest('.qr-frame, .lobby-big-btn')) openQrModal();
  });

  $('btnDanmakuToggle').onclick = () => {
    if (!state) return;
    sendAction('danmaku_toggle', { enabled: !state.danmakuEnabled });
  };
  $('btnDanmakuClear').onclick = () => {
    clearDanmaku();
    sendAction('danmaku_clear', {});
  };
  $('btnFullscreen').onclick = () => {
    if (!document.fullscreenElement) document.documentElement.requestFullscreen?.().catch(() => {});
    else document.exitFullscreen?.().catch(() => {});
  };
  $('btnClearGame').onclick = () => {
    if (!state || !state.game) return;
    const active = !['idle', 'result', 'done'].includes(state.game.status);
    if (active && !confirm('진행 중인 게임을 멈추고 첫 화면(QR)으로 돌아갈까요?')) return;
    sendAction('clear_game', {});
  };
  $('btnResetScores').onclick = () => {
    if (!state) return;
    if (!confirm('모든 참가자의 점수를 0점으로 초기화할까요?')) return;
    sendAction('reset_scores', {});
  };

  /* ---------------------------------------------------------------- clock */
  function tickClock() {
    const d = new Date();
    setText('clock', `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`);
  }
  tickClock();
  setInterval(tickClock, 1000);
  setInterval(tickTimers, 100);
  window.addEventListener('resize', () => {
    // 레인 위치는 다음 메시지부터 새 크기로 계산, URL 글씨는 새 폭에 맞춰 다시 맞춤
    if (state && !state.game) fitStageText();
    if (!$('qrModal').classList.contains('hidden')) {
      requestAnimationFrame(() => fitUrlText($('qrModalUrl'), 44));
    }
  });

  // footer QR + 초대형 QR 모달 (QR 안의 URL·방 코드는 절대 바꾸지 않음)
  const qrSrc = `/api/qr.svg?room=${encodeURIComponent(ROOM)}`;
  $('footerQr').src = qrSrc;
  $('qrModalImg').src = qrSrc;
  $('qrModalCode').textContent = ROOM;
  $('qrModalUrl').textContent = BOOT.joinUrl || '';

  // (점검용) 개발자도구에서 연결 상태를 확인할 때 사용
  window.__qrr = { getSocket: () => socket, getState: () => state };
})();
