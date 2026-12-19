/* 🎉 QR 레크리에이션 — 관객 스마트폰(/play) 스크립트 */
(() => {
  'use strict';

  const BOOT = window.__BOOT__ || {};
  const ROOM = String(BOOT.room || '4829');
  const STORE_TOKEN = 'qrr_token_v1';
  const STORE_NICK = 'qrr_nick_v1';
  const STORE_TEAM = `qrr_team_v1_${ROOM}`;

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));

  let socket = null;
  let me = null;                 // {token, nickname}
  let state = null;
  let clockOffset = 0;
  let playKey = '';
  let lastScore = null;
  let localTaps = 0;
  let joinBusy = false;
  let toastTimer = null;
  let dmCooldownEnd = 0;
  let confettiFired = false;

  // 팀전 상태 (입장 화면 팀 선택 + 참가 중 팀 변경)
  let joinTeamMode = false;
  let joinTeams = [];
  let selectedTeamId = '';
  let teamSheetOpen = false;
  let roomPollTimer = null;

  const serverNow = () => Date.now() + clockOffset;

  /* ------------------------------------------------------------ storage */
  function saveSession() {
    try {
      if (me) { localStorage.setItem(STORE_TOKEN, me.token); localStorage.setItem(STORE_NICK, me.nickname); }
    } catch (e) { /* 사파리 프라이빗 모드 등 */ }
  }
  function clearStoredSession() {
    try { localStorage.removeItem(STORE_TOKEN); } catch (e) { /* ignore */ }
  }
  function loadSession() {
    try { return { token: localStorage.getItem(STORE_TOKEN) || '', nick: localStorage.getItem(STORE_NICK) || '' }; }
    catch (e) { return { token: '', nick: '' }; }
  }
  function loadTeamSelection() {
    try { return localStorage.getItem(STORE_TEAM) || ''; } catch (e) { return ''; }
  }
  function saveTeamSelection(id) {
    try {
      if (id) localStorage.setItem(STORE_TEAM, id); else localStorage.removeItem(STORE_TEAM);
    } catch (e) { /* ignore */ }
  }

  /* -------------------------------------------------------------- socket */
  function connectSocket() {
    socket = io({
      transports: ['polling', 'websocket'],   // 폴링 먼저 → WebSocket 자동 업그레이드 (방화벽 대비)
      reconnection: true,
      reconnectionDelay: 400,
      reconnectionDelayMax: 3000,
      timeout: 10000,
    });
    socket.on('connect', () => {
      $('reconnectBar').classList.add('hidden');
      setConnState('🟢 연결됨');
      if (me && me.token) doJoin(me.nickname, me.token, true);   // 재연결 시 기존 닉네임·점수 세션 유지
    });
    socket.on('disconnect', () => {
      $('reconnectBar').classList.remove('hidden');
      setConnState('🔴 연결이 끊겼어요');
    });
    socket.on('connect_error', () => setConnState('🟡 연결 중...'));
    socket.on('state', (st) => setState(st));
    socket.on('kicked', () => {
      clearStoredSession();
      me = null;
      $('view-main').classList.add('hidden');
      $('view-join').classList.remove('hidden');
      showJoinError('방에서 나가졌어요.');
      refreshRoomInfo();
    });
  }

  function doJoin(nickname, token, silent) {
    if (joinBusy) return;
    joinBusy = true;
    const teamId = selectedTeamId && joinTeams.some((t) => t.id === selectedTeamId) ? selectedTeamId : undefined;
    socket.emit('player:join', { room: ROOM, token: token || undefined, nickname, teamId }, (res) => {
      joinBusy = false;
      if (!res) {
        if (!silent) showJoinError('연결이 불안정해요. 다시 시도해 주세요');
        return;
      }
      if (!res.ok) {
        if (silent && res.error !== 'team_required') { clearStoredSession(); me = null; }
        if (res.error === 'team_required') refreshRoomInfo();
        showJoinError(res.message || '입장할 수 없어요');
        return;
      }
      me = { token: res.token, nickname: res.nickname };
      saveSession();
      showMain();
      if (res.state) setState(res.state);
      if (!silent) toast(`${me.nickname}님, 환영해요! 🎉`);
    });
  }

  function showMain() {
    $('view-join').classList.add('hidden');
    $('view-main').classList.remove('hidden');
    $('meNick').textContent = (me && me.nickname) || '-';
    playKey = '';
    lastScore = null;
  }

  function setConnState(text) {
    const el = $('connState');
    if (el) el.textContent = text;
  }
  function showJoinError(msg) {
    const el = $('joinError');
    if (el) el.textContent = msg || '';
  }

  /* --------------------------------------------------------- join screen */
  function initJoin() {
    $('joinRoomCode').textContent = ROOM;
    const roomOk = BOOT.roomExists !== false;
    if (!roomOk) {
      $('joinRoomState').textContent = '❌ 없는 방';
      showJoinError('방을 찾을 수 없어요. QR 코드를 다시 찍어 주세요!');
    } else {
      $('joinRoomState').textContent = '🟢 열림';
    }
    const saved = loadSession();
    const nickInput = $('nickInput');
    if (saved.nick) nickInput.value = saved.nick;
    updateNickCount();

    // 팀전 정보: 서버가 내려 준 초기값 → /api/config 폴링으로 실시간 반영
    selectedTeamId = loadTeamSelection();
    applyRoomInfo({ teamMode: BOOT.teamMode, teams: BOOT.teams });
    const grid = $('joinTeamGrid');
    if (grid) {
      grid.addEventListener('click', (e) => {
        const b = e.target.closest('.team-pick');
        if (!b) return;
        selectJoinTeam(b.dataset.team);
      });
    }
    roomPollTimer = setInterval(() => {
      if (me && !$('view-main').classList.contains('hidden')) return;   // 이미 입장함 → state로 받음
      refreshRoomInfo();
    }, 2500);

    nickInput.addEventListener('input', updateNickCount);
    $('joinForm').addEventListener('submit', (e) => {
      e.preventDefault();
      if (!roomOk) { showJoinError('방을 찾을 수 없어요. QR 코드를 다시 찍어 주세요!'); return; }
      const nick = nickInput.value.trim().replace(/\s+/g, ' ');
      if (!nick) { showJoinError('닉네임을 입력해 주세요!'); nickInput.focus(); return; }
      if (nick.length > 10) { showJoinError('닉네임은 최대 10자까지 가능해요'); return; }
      if (joinTeamMode && joinTeams.length && !selectedTeamId) {
        showJoinError('👥 내 팀을 먼저 골라 주세요!');
        const box = $('joinTeamBox');
        if (box) box.scrollIntoView({ behavior: 'smooth', block: 'center' });
        return;
      }
      showJoinError('');
      $('joinBtn').disabled = true;
      $('joinBtn').textContent = '들어가는 중...';
      socket.emit('player:join', { room: ROOM, token: saved.token || undefined, nickname: nick, teamId: selectedTeamId || undefined }, (res) => {
        $('joinBtn').disabled = false;
        $('joinBtn').textContent = '입장하기 🚀';
        if (!res) { showJoinError('연결이 불안정해요. 다시 시도해 주세요'); return; }
        if (!res.ok) {
          if (res.error === 'team_required') refreshRoomInfo();
          showJoinError(res.message || '입장할 수 없어요');
          return;
        }
        if (saved.token && res.token !== saved.token) clearStoredSession();  // 새 토큰으로 교체
        me = { token: res.token, nickname: res.nickname };
        saveSession();
        showMain();
        if (res.state) setState(res.state);
        toast(`${me.nickname}님, 환영해요! 🎉`);
      });
    });

    // 저장된 세션으로 자동 재입장 (폰 잠깐 껐다 켜도 점수 유지)
    if (saved.token && saved.nick && roomOk) {
      $('joinBtn').textContent = '다시 입장 중...';
      setTimeout(() => {
        $('joinBtn').textContent = '입장하기 🚀';
      }, 1500);
    }
  }

  /* --------------------------------------------------------- team (join) */
  function applyRoomInfo(info) {
    if (!info) return;
    joinTeamMode = !!info.teamMode;
    joinTeams = Array.isArray(info.teams) ? info.teams : [];
    if (joinTeamMode && joinTeams.length && selectedTeamId && !joinTeams.some((t) => t.id === selectedTeamId)) {
      selectedTeamId = '';
      saveTeamSelection('');
    }
    renderJoinTeams();
  }

  function refreshRoomInfo() {
    if (BOOT.roomExists === false && !me) return;
    fetch(`/api/config?room=${encodeURIComponent(ROOM)}`, { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (d && d.ok) applyRoomInfo(d); })
      .catch(() => { /* 오프라인 등 – 다음 폴링에서 재시도 */ });
  }

  function selectJoinTeam(id) {
    if (!id) return;
    selectedTeamId = id;
    saveTeamSelection(id);
    showJoinError('');
    renderJoinTeams();
    if (navigator.vibrate) { try { navigator.vibrate(12); } catch (e) { /* ignore */ } }
  }

  function teamButtonsHtml(teams, currentId) {
    return teams.map((t) => {
      const sel = t.id === currentId;
      return `<button type="button" class="team-pick ${sel ? 'selected' : ''}" data-team="${esc(t.id)}"
        style="--tc:${esc(t.color)};--ttc:${esc(t.textColor)}" aria-pressed="${sel ? 'true' : 'false'}">
        <span class="tp-dot"></span>
        <span class="tp-name">${esc(t.name)}</span>
        <span class="tp-check">✓</span>
      </button>`;
    }).join('');
  }

  function renderJoinTeams() {
    const box = $('joinTeamBox');
    if (!box) return;
    const show = joinTeamMode;
    box.classList.toggle('hidden', !show);
    if (!show) return;
    const grid = $('joinTeamGrid');
    if (grid) grid.innerHTML = teamButtonsHtml(joinTeams, selectedTeamId);
    const hint = $('joinTeamHint');
    if (hint) {
      if (!joinTeams.length) hint.textContent = 'MC가 팀을 준비 중이에요. 잠시 후 다시 나타나요!';
      else if (selectedTeamId) {
        const t = joinTeams.find((x) => x.id === selectedTeamId);
        hint.textContent = t ? `선택한 팀: ${t.name}` : '';
      } else hint.textContent = '팀을 고르면 입장 버튼이 활성화돼요!';
    }
  }

  function updateNickCount() {
    const v = $('nickInput').value;
    $('nickCount').textContent = v.length;
  }

  /* -------------------------------------------------------------- state */
  function setState(st) {
    if (!st) return;
    state = st;
    clockOffset = (st.serverNow || Date.now()) - Date.now();
    if (st.teamMode && st.you && st.you.teamId) {
      selectedTeamId = st.you.teamId;
      saveTeamSelection(selectedTeamId);
    }
    renderMain();
  }

  function renderMain() {
    renderMeBar();
    renderTeamBar();
    renderPlayStage();
    renderDanmakuBar();
  }

  /* ------------------------------------------------------ team (in game) */
  function renderTeamBar() {
    const bar = $('teamBar');
    if (!bar) return;
    const on = !!state.teamMode;
    bar.classList.toggle('hidden', !on);
    if (!on) { if (teamSheetOpen) closeTeamSheet(); return; }
    const y = state.you || {};
    const badge = $('myTeamBadge');
    const info = $('myTeamInfo');
    if (y.teamId && y.teamName) {
      badge.textContent = y.teamName;
      badge.style.background = y.teamColor || '#7c5cff';
      badge.style.color = y.teamTextColor || '#fff';
      badge.classList.remove('none');
      info.innerHTML = `팀 총점 <b>${y.teamTotal ?? 0}</b>점 · <b>${y.teamRank ?? '-'}</b>등 <small>(${y.teamCount ?? 0}명)</small>`;
    } else {
      badge.textContent = '팀 선택';
      badge.style.background = 'rgba(255, 209, 102, .25)';
      badge.style.color = '#ffe6a8';
      badge.classList.add('none');
      info.innerHTML = '<span class="team-join-prompt">👆 눌러서 내 팀을 골라 주세요!</span>';
    }
    if (teamSheetOpen) renderTeamSheet();
  }

  function renderTeamSheet() {
    const grid = $('teamSheetGrid');
    const teams = (state && state.teams) || [];
    const cur = (state && state.you && state.you.teamId) || '';
    if (grid) {
      grid.innerHTML = teamTeamsEmpty(teams) ? '<div class="ts-empty">지금은 고를 수 있는 팀이 없어요.<br>MC가 팀을 만들면 여기에 바로 나타나요!</div>' : teamButtonsHtml(teams, cur);
    }
  }
  function teamTeamsEmpty(teams) { return !teams || !teams.length; }

  function openTeamSheet() {
    if (!state || !state.teamMode) return;
    teamSheetOpen = true;
    renderTeamSheet();
    $('teamSheet').classList.remove('hidden');
  }
  function closeTeamSheet() {
    teamSheetOpen = false;
    const s = $('teamSheet');
    if (s) s.classList.add('hidden');
  }
  function chooseTeam(id) {
    if (!id) return;
    socket.emit('player:set_team', { teamId: id }, (res) => {
      if (res && res.ok) {
        selectedTeamId = res.teamId || id;
        saveTeamSelection(selectedTeamId);
        toast(`'${res.teamName || ''}' 팀으로 변경! 👥`);
        if (navigator.vibrate) { try { navigator.vibrate(15); } catch (e) { /* ignore */ } }
        closeTeamSheet();
      } else if (res) {
        toast(res.message || '팀을 바꿀 수 없어요');
      } else {
        toast('전송 실패! 다시 시도해 주세요');
      }
    });
  }

  function renderMeBar() {
    const y = state.you || {};
    $('meNick').textContent = y.nickname || (me && me.nickname) || '-';
    const scoreEl = $('meScore');
    const newScore = y.score ?? 0;
    if (lastScore !== null && newScore > lastScore) {
      scoreEl.classList.remove('bump'); void scoreEl.offsetWidth; scoreEl.classList.add('bump');
    }
    lastScore = newScore;
    scoreEl.textContent = newScore;
    $('meRank').textContent = y.rank ?? '-';
    $('meTotal').textContent = state.totalPlayers ?? 0;
  }

  /* ----------------------------------------------------------- play stage */
  function renderPlayStage() {
    if (!state) return;
    const g = state.game;
    let key = 'wait';
    if (g) {
      key = `g|${g.id}|${g.status}|${(g.state && g.state.round) || 0}`;
      const meS = g.me || {};
      if (g.id === 'ox_quiz' && g.status === 'question') key += `|a:${meS.answered ? (meS.myAnswer ? 'O' : 'X') : '-'}`;
      if (g.id === 'chosung_quiz' && g.status === 'question') key += `|s:${meS.solved ? '1' : '0'}`;
    }
    if (key !== playKey) {
      const prev = playKey;
      playKey = key;
      mountPlayStage();
      onKeyChange(prev, key);
    }
    updatePlayStage();
  }

  function onKeyChange(prev, key) {
    if (key.includes('|tap_rush|countdown')) localTaps = 0;
    if (key.includes('|lucky_draw|done')) {
      const g = state.game;
      if (g && g.me && g.me.won && !confettiFired) { confettiFired = true; burstConfetti(); }
    }
    if (!key.includes('|lucky_draw|')) confettiFired = false;
  }

  function mountPlayStage() {
    const g = state.game;
    const stage = $('playStage');
    if (!g) { stage.innerHTML = waitingSkeleton(null); return; }
    if (g.status === 'idle') { stage.innerHTML = waitingSkeleton(g); return; }
    switch (g.id) {
      case 'tap_rush': stage.innerHTML = tapView(g); bindTap(g); break;
      case 'ox_quiz': stage.innerHTML = oxView(g); bindOx(); break;
      case 'chosung_quiz': stage.innerHTML = choView(g); bindCho(); break;
      case 'lucky_draw': stage.innerHTML = luckyView(g); break;
      default: stage.innerHTML = genericView(g); bindGeneric(g); break;
    }
  }

  function waitingSkeleton(g) {
    if (g) {
      return `<div class="p-stage-view p-center">
        <div class="p-emoji">${esc(g.emoji)}</div>
        <div class="p-title">${esc(g.name)}</div>
        <div class="p-sub">${esc(g.description)}</div>
        <div class="p-waiting-pill">⏳ MC가 시작 버튼을 누르면 시작돼요!</div>
        <div class="p-tip">아래 📣 입력창으로 무대에 응원 메시지를 보내 보세요!</div>
      </div>`;
    }
    return `<div class="p-stage-view p-center">
      <div class="p-emoji">🎮</div>
      <div class="p-title">잠시만 기다려 주세요!</div>
      <div class="p-sub">MC가 게임을 고르면<br>여기에 바로 나타나요</div>
      <div class="p-tip">📣 아래 입력창으로 무대에 한마디 남겨 보세요!</div>
    </div>`;
  }

  /* ---- Tap Rush ---- */
  function tapView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    if (g.status === 'countdown') {
      return `<div class="p-stage-view p-center">
        <div class="p-big-num" id="ptCountdownNum">3</div>
        <div class="p-title">곧 시작!</div>
        <div class="p-sub">버튼을 준비하세요 ⚡<br>${s.duration}초 동안 최대한 많이!</div>
      </div>`;
    }
    if (g.status === 'running') {
      return `<div class="p-stage-view p-tap">
        <div class="pt-head">
          <span class="pt-title">⚡ 광클 배틀</span>
          <span class="pt-timer" id="ptTimer">${s.duration}초</span>
        </div>
        <div class="pt-timerbar"><div id="ptTimerFill"></div></div>
        <div class="pt-count">내 탭 <b id="ptCount">0</b>회</div>
        <div class="pt-live" id="ptLive"></div>
        <button class="tap-btn" id="tapBtn" type="button">
          <span class="tap-btn-emoji">👆</span>
          <span class="tap-btn-label">연타!!</span>
        </button>
      </div>`;
    }
    if (g.status === 'result') {
      const r = meS.result;
      if (!r) {
        return `<div class="p-stage-view p-center">
          <div class="p-emoji">😴</div>
          <div class="p-title">이번엔 탭을 못 했어요!</div>
          <div class="p-sub">다음 게임에서 꼭 참여해 보세요!</div>
        </div>`;
      }
      const medals = { 1: '🥇', 2: '🥈', 3: '🥉' };
      return `<div class="p-stage-view p-center p-result-card">
        <div class="p-emoji">${medals[r.rank] || '🏁'}</div>
        <div class="p-title">광클 결과!</div>
        <div class="prc-main"><b>${r.taps}</b>회 · <b>${r.rank}위</b></div>
        <div class="prc-breakdown">
          <span>탭 ${r.taps}점</span>
          <span>보너스 +${r.bonus}점</span>
          <span class="total">+${r.points}점 획득!</span>
        </div>
        <div class="p-tip">최종 등수는 무대 화면에서 확인하세요 🏆</div>
      </div>`;
    }
    return waitingSkeleton(g);
  }

  function bindTap(g) {
    if (g.status !== 'running') return;
    localTaps = (g.me && g.me.taps) || 0;
    const btn = $('tapBtn');
    if (btn) btn.addEventListener('pointerdown', onTapPress);
  }

  function onTapPress(e) {
    e.preventDefault();
    if (!state || !state.game || state.game.status !== 'running') return;
    localTaps += 1;
    const c = $('ptCount');
    if (c) c.textContent = localTaps;
    const btn = $('tapBtn');
    if (btn) {
      btn.classList.add('pressed');
      clearTimeout(btn._pt);
      btn._pt = setTimeout(() => btn.classList.remove('pressed'), 55);
    }
    if (navigator.vibrate) { try { navigator.vibrate(6); } catch (err) { /* ignore */ } }
    spawnPlusOne(e);
    socket.emit('player:input', { type: 'tap' });
  }

  function spawnPlusOne(e) {
    const stage = $('playStage');
    if (!stage) return;
    const rect = stage.getBoundingClientRect();
    const el = document.createElement('div');
    el.className = 'tap-plus';
    el.textContent = '+1';
    el.style.left = ((e.clientX || rect.left + rect.width / 2) - rect.left) + 'px';
    el.style.top = ((e.clientY || rect.top + rect.height / 2) - rect.top) + 'px';
    stage.appendChild(el);
    setTimeout(() => el.remove(), 480);
  }

  /* ---- OX Quiz ---- */
  function oxView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    if (g.status === 'question') {
      if (meS.answered) {
        const ans = !!meS.myAnswer;
        return `<div class="p-stage-view p-ox">
          <div class="po-top"><span class="po-round">Q <b>${s.round}</b>/${s.totalRounds}</span><span class="po-timer" id="poTimer"></span></div>
          <div class="po-timerbar"><div id="poTimerFill"></div></div>
          <div class="po-question">${esc(s.question)}</div>
          <div class="po-answered">
            <div class="poa-mark ${ans ? 'o' : 'x'}">${ans ? 'O' : 'X'}</div>
            <div class="poa-text">${ans ? '⭕ O (맞다)' : '❌ X (아니다)'} 선택 완료!</div>
            <div class="poa-sub">⏳ 다른 친구들을 기다리는 중...</div>
          </div>
        </div>`;
      }
      return `<div class="p-stage-view p-ox">
        <div class="po-top"><span class="po-round">Q <b>${s.round}</b>/${s.totalRounds}</span><span class="po-timer" id="poTimer"></span></div>
        <div class="po-timerbar"><div id="poTimerFill"></div></div>
        <div class="po-question">${esc(s.question)}</div>
        <div class="po-buttons">
          <button class="ox-btn ox-o" data-ans="true" type="button"><span>O</span><small>맞다</small></button>
          <button class="ox-btn ox-x" data-ans="false" type="button"><span>X</span><small>아니다</small></button>
        </div>
        <div class="po-hint">⏱ 빠를수록 스피드 보너스 최대 +${s.speedBonusMax}점!</div>
      </div>`;
    }
    if (g.status === 'reveal') {
      const correct = !!s.answer;
      const ok = !!meS.correct;
      const noAns = meS.answered !== true || meS.myAnswer == null;
      let title, pointsLine;
      if (ok) { title = '정답! 🎉'; pointsLine = `+${meS.gained}점 <small>(기본 ${s.basePoints} + 스피드 ${meS.bonus})</small>`; }
      else if (noAns) { title = '시간 초과! ⏰'; pointsLine = '이번 문제는 답하지 못했어요'; }
      else { title = '땡! 😅'; pointsLine = '다음 문제에서 만회해 보자!'; }
      const counts = s.counts || { O: 0, X: 0 };
      return `<div class="p-stage-view p-ox-reveal ${ok ? 'ok' : 'no'}">
        <div class="por-title">${title}</div>
        <div class="por-answer">정답은 <b class="${correct ? 'o' : 'x'}">${correct ? '⭕ O (맞다)' : '❌ X (아니다)'}</b></div>
        <div class="por-points">${pointsLine}</div>
        <div class="por-explain">${esc(s.explain || '')}</div>
        <div class="por-stats">⭕ O ${counts.O}명 · ❌ X ${counts.X}명 · ✅ 정답 ${s.correctCount}명</div>
      </div>`;
    }
    if (g.status === 'result') {
      return doneCard('⭕❌', 'OX 퀴즈 끝!', '최종 등수는 무대 화면에서 확인하세요 🏆');
    }
    return waitingSkeleton(g);
  }

  function bindOx() {
    document.querySelectorAll('.ox-btn').forEach((btn) => {
      btn.onclick = () => {
        if (!state || !state.game || state.game.status !== 'question') return;
        const val = btn.dataset.ans === 'true';
        document.querySelectorAll('.ox-btn').forEach((b) => { b.disabled = true; });
        btn.classList.add('chosen');
        if (navigator.vibrate) { try { navigator.vibrate(15); } catch (err) { /* ignore */ } }
        socket.emit('player:input', { type: 'answer', value: val }, (res) => {
          if (res && res.ok === false && res.message) toast(res.message);
        });
      };
    });
  }

  /* ---- Chosung Quiz ---- */
  function choView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    if (g.status === 'question') {
      if (meS.solved) {
        return `<div class="p-stage-view p-cho">
          <div class="pc-top"><span class="pc-round">Q <b>${s.round}</b>/${s.totalRounds}</span><span class="pc-timer" id="pcTimer"></span></div>
          <div class="pc-timerbar"><div id="pcTimerFill"></div></div>
          <div class="pc-chosung">${esc(s.chosung)}</div>
          <div class="pc-hint">${esc(s.hint)}</div>
          <div class="pc-solved">
            <div class="pcs-emoji">🎉</div>
            <div class="pcs-title">정답!</div>
            <div class="pcs-line"><b>${meS.myRank}등</b> · +${meS.points}점 획득!</div>
            <div class="pcs-sub">정답: ${esc(meS.myAnswer || '')}</div>
          </div>
        </div>`;
      }
      return `<div class="p-stage-view p-cho">
        <div class="pc-top"><span class="pc-round">Q <b>${s.round}</b>/${s.totalRounds}</span><span class="pc-timer" id="pcTimer"></span></div>
        <div class="pc-timerbar"><div id="pcTimerFill"></div></div>
        <div class="pc-chosung">${esc(s.chosung)}</div>
        <div class="pc-hint">${esc(s.hint)}</div>
        <div class="pc-status" id="pcStatus">✅ 정답자 ${s.solvedCount ?? 0}명</div>
        <div class="pc-solvers" id="pcTopSolvers"></div>
        <form class="pc-form" id="pcForm" autocomplete="off">
          <input id="pcInput" class="pc-input" type="text" maxlength="20" placeholder="정답 입력!" enterkeyhint="send" autocomplete="off" autocapitalize="off" spellcheck="false">
          <button class="pc-submit" id="pcSubmit" type="submit">제출</button>
        </form>
        <div class="pc-feedback" id="pcFeedback"></div>
      </div>`;
    }
    if (g.status === 'reveal') {
      const solvers = (s.solvers || []).map((x) =>
        `<span class="pcs-chip">${x.rank}등 ${esc(x.nickname)}<b>+${x.points}</b></span>`).join('');
      const ok = meS.solved === true;
      return `<div class="p-stage-view p-cho-reveal ${ok ? 'ok' : 'no'}">
        <div class="pcr-title">${ok ? `정답! ${meS.myRank}등 🎉` : '아쉽지만...'}</div>
        <div class="pcr-answer">${esc(s.answer || '')}</div>
        <div class="pcr-points">${ok ? `+${meS.points}점 획득!` : '다음 문제는 꼭 맞혀 보자! 💪'}</div>
        <div class="pcr-solvers">${solvers || '<span class="pcr-none">이번엔 정답자가 없었어요</span>'}</div>
      </div>`;
    }
    if (g.status === 'result') {
      return doneCard('🔤', '초성 퀴즈 끝!', '최종 등수는 무대 화면에서 확인하세요 🏆');
    }
    return waitingSkeleton(g);
  }

  function bindCho() {
    const form = $('pcForm');
    if (!form) return;
    form.addEventListener('submit', (e) => {
      e.preventDefault();
      submitGuess();
    });
    const input = $('pcInput');
    if (input) setTimeout(() => input.focus({ preventScroll: true }), 120);
  }

  function submitGuess() {
    const input = $('pcInput');
    if (!input) return;
    const text = input.value.trim();
    if (!text) { input.focus(); return; }
    const btn = $('pcSubmit');
    if (btn) btn.disabled = true;
    socket.emit('player:input', { type: 'guess', text }, (res) => {
      if (btn) btn.disabled = false;
      if (!res) { toast('전송 실패! 다시 시도해 주세요'); return; }
      if (res.ok && res.correct) {
        input.value = '';
        input.blur();
        showGain(res.points);
        if (navigator.vibrate) { try { navigator.vibrate([20, 30, 40]); } catch (err) { /* ignore */ } }
      } else if (res.ok && res.correct === false) {
        const fb = $('pcFeedback');
        if (fb) {
          fb.textContent = res.message || '땡! 다시 도전!';
          fb.classList.remove('shake'); void fb.offsetWidth; fb.classList.add('shake');
        }
        input.select();
        if (navigator.vibrate) { try { navigator.vibrate(40); } catch (err) { /* ignore */ } }
      } else if (res.ok && res.already) {
        toast(res.message || '이미 정답!');
      } else {
        toast(res.message || '잠시 후 다시 시도해 주세요');
      }
    });
  }

  /* ---- Lucky Draw ---- */
  function luckyView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    if (g.status === 'rolling') {
      return `<div class="p-stage-view p-center p-lucky">
        <div class="pl-dice">🎲</div>
        <div class="p-title">추첨 중...</div>
        <div class="p-sub">두근두근! 행운의 주인공은?!</div>
        <div class="p-waiting-pill">🍀 ${s.winnersCount}명 추첨 · 당첨 시 +${s.bonus}점</div>
      </div>`;
    }
    if (g.status === 'done' || g.status === 'result') {
      const winners = s.winners || [];
      if (meS.won) {
        return `<div class="p-stage-view p-center p-lucky-won">
          <div class="plw-crown">👑</div>
          <div class="plw-title">당첨! 🎉</div>
          <div class="plw-points">+${meS.myBonus}점</div>
          <div class="p-sub">축하합니다! 무대 화면에 이름이 떴어요!</div>
        </div>`;
      }
      const names = winners.map((w) => `<span class="plw-chip">👑 ${esc(w.nickname)}</span>`).join('');
      return `<div class="p-stage-view p-center p-lucky">
        <div class="pl-dice dim">🎲</div>
        <div class="p-title">아쉽지만 다음 기회에! 🍀</div>
        <div class="p-sub">당첨자: ${winners.length ? names : '없음'}</div>
      </div>`;
    }
    return waitingSkeleton(g);
  }

  /* ---- Generic plugin game ---- */
  function genericView(g) {
    return `<div class="p-stage-view p-generic">
      <div class="pg-headline" id="pgHeadline"></div>
      <div class="pg-big" id="pgBig"></div>
      <div class="pg-message" id="pgMessage"></div>
      <button class="pg-action hidden" id="pgAction" type="button"></button>
    </div>`;
  }

  function bindGeneric(g) {
    const btn = $('pgAction');
    if (!btn) return;
    btn.onclick = () => {
      const meS = (state.game && state.game.me) || {};
      btn.disabled = true;
      socket.emit('player:input', { type: meS.actionType || 'poke' }, (res) => {
        btn.disabled = false;
        if (res && res.ok) {
          if (res.points) showGain(res.points);
          if (res.already) toast('이미 참여했어요!');
        } else if (res && res.message) toast(res.message);
      });
    };
  }

  function updateGenericView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    const set = (id, v) => { const el = $(id); if (el && v != null && el.textContent !== String(v)) el.textContent = String(v); };
    set('pgHeadline', s.headline || `${g.emoji} ${g.name}`);
    set('pgBig', meS.big || s.big || '');
    set('pgMessage', s.message || '');
    const btn = $('pgAction');
    if (btn) {
      const label = meS.actionLabel || (meS.actionType ? '참여하기' : '');
      if (label) {
        btn.classList.remove('hidden');
        btn.textContent = label;
        btn.disabled = !!meS.pressed;
      } else {
        btn.classList.add('hidden');
      }
    }
  }

  function doneCard(emoji, title, sub) {
    const y = state.you || {};
    return `<div class="p-stage-view p-center p-result-card">
      <div class="p-emoji">${emoji}</div>
      <div class="p-title">${title}</div>
      <div class="prc-main">내 점수 <b>${y.score ?? 0}</b>점 · <b>${y.rank ?? '-'}위</b></div>
      <div class="p-tip">${sub || ''}</div>
    </div>`;
  }

  /* ------------------------------------------------- update stage dynamic */
  function updatePlayStage() {
    const g = state.game;
    if (!g) return;
    const s = g.state || {};
    const meS = g.me || {};

    if (g.status === 'idle') return;

    if (g.id === 'tap_rush') {
      if (g.status === 'running') {
        localTaps = Math.max(localTaps, meS.taps || 0);
        const c = $('ptCount');
        if (c) c.textContent = localTaps;
        const live = $('ptLive');
        if (live) {
          const list = s.live || [];
          live.innerHTML = list.length
            ? list.map((x, i) => `<span class="ptl-item">${i + 1}위 ${esc(x.nickname)} <b>${x.taps}</b></span>`).join('')
            : '';
        }
      }
      tickPlayTimers();
      return;
    }
    if (g.id === 'ox_quiz') { tickPlayTimers(); return; }
    if (g.id === 'chosung_quiz') {
      if (g.status === 'question' && !meS.solved) {
        const st = $('pcStatus');
        if (st) st.textContent = `✅ 정답자 ${s.solvedCount ?? 0}명`;
        const sol = $('pcTopSolvers');
        if (sol) sol.innerHTML = (s.topSolvers || []).map((x) => `<span class="pcs-chip small">${x.rank}등 ${esc(x.nickname)}</span>`).join('');
      }
      tickPlayTimers();
      return;
    }
    if (g.id === 'lucky_draw') return;
    updateGenericView(g);
  }

  /* ------------------------------------------------------ timers (phone) */
  function tickPlayTimers() {
    if (!state || !state.game) return;
    const g = state.game;
    const s = g.state || {};
    const now = serverNow();

    if (g.id === 'tap_rush') {
      if (g.status === 'countdown' && s.countdownEndsAt) {
        const n = Math.max(1, Math.ceil((s.countdownEndsAt - now) / 1000));
        const el = $('ptCountdownNum');
        if (el && el.textContent !== String(n)) el.textContent = n;
      } else if (g.status === 'running' && s.endsAt) {
        const total = (s.duration || 10) * 1000;
        const remain = Math.max(0, s.endsAt - now);
        const t = $('ptTimer'); if (t) t.textContent = (remain / 1000).toFixed(1) + '초';
        const f = $('ptTimerFill'); if (f) {
          f.style.width = Math.max(0, Math.min(100, remain / total * 100)) + '%';
          f.classList.toggle('warn', remain < 3000);
        }
      }
    } else if (g.id === 'ox_quiz' && g.status === 'question' && s.endsAt) {
      const total = (s.questionTime || 15) * 1000;
      const remain = Math.max(0, s.endsAt - now);
      const t = $('poTimer'); if (t) { t.textContent = Math.ceil(remain / 1000) + '초'; t.classList.toggle('warn', remain < 5000); }
      const f = $('poTimerFill'); if (f) {
        f.style.width = Math.max(0, Math.min(100, remain / total * 100)) + '%';
        f.classList.toggle('warn', remain < 5000);
      }
    } else if (g.id === 'chosung_quiz' && g.status === 'question' && s.endsAt) {
      const total = (s.questionTime || 20) * 1000;
      const remain = Math.max(0, s.endsAt - now);
      const t = $('pcTimer'); if (t) { t.textContent = Math.ceil(remain / 1000) + '초'; t.classList.toggle('warn', remain < 5000); }
      const f = $('pcTimerFill'); if (f) {
        f.style.width = Math.max(0, Math.min(100, remain / total * 100)) + '%';
        f.classList.toggle('warn', remain < 5000);
      }
    }
  }

  /* ------------------------------------------------------------- danmaku */
  function renderDanmakuBar() {
    const enabled = state.danmakuEnabled !== false;
    const en = $('dmEnabled');
    if (en) en.textContent = enabled ? '' : '🔇 지금은 MC가 탄막을 꺼 두었어요';
    if (enabled && state.danmakuCooldownRemaining > 0) {
      dmCooldownEnd = Math.max(dmCooldownEnd, Date.now() + state.danmakuCooldownRemaining * 1000);
    }
    updateCooldownUI();
  }

  function updateDmCount() {
    const input = $('dmInput');
    $('dmCount').textContent = `${input.value.length}/30`;
  }

  function sendDanmaku() {
    if (!state) return;
    const input = $('dmInput');
    const text = input.value.trim();
    if (!text) { toast('보낼 메시지를 입력해 주세요'); input.focus(); return; }
    if (Date.now() < dmCooldownEnd) { toast('잠깐! 2초에 한 번만 보낼 수 있어요 😄'); return; }
    const btn = $('dmSend');
    btn.disabled = true;
    socket.emit('player:danmaku', { text }, (res) => {
      if (res && res.ok) {
        input.value = '';
        updateDmCount();
        startCooldown((state && state.danmakuCooldown) || 2);
        toast('📣 전송 완료! 무대 화면을 확인하세요');
      } else if (res) {
        if (res.retryIn) startCooldown(res.retryIn);
        toast(res.message || '전송할 수 없어요');
        btn.disabled = Date.now() < dmCooldownEnd;
      } else {
        toast('전송 실패! 다시 시도해 주세요');
        btn.disabled = false;
      }
    });
  }

  function startCooldown(sec) {
    dmCooldownEnd = Math.max(dmCooldownEnd, Date.now() + Math.max(0, sec) * 1000);
    updateCooldownUI();
  }

  function updateCooldownUI() {
    const remain = Math.max(0, dmCooldownEnd - Date.now());
    const el = $('dmCooldown');
    const btn = $('dmSend');
    if (remain > 0.05) {
      if (el) el.textContent = `⏳ ${remain.toFixed(1)}초 후 전송`;
      if (btn) btn.disabled = true;
    } else {
      if (el) el.textContent = '';
      if (btn) btn.disabled = false;
    }
  }

  /* ------------------------------------------------------------- extras */
  function setText(id, v) { const el = $(id); if (el) el.textContent = String(v); }

  function toast(text) {
    const t = $('toast');
    if (!t) return;
    t.textContent = text;
    t.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove('show'), 2200);
  }

  function showGain(amount) {
    const el = $('gainPop');
    if (!el || !amount) return;
    el.textContent = `+${amount}점`;
    el.classList.remove('show');
    void el.offsetWidth;
    el.classList.add('show');
  }

  const CONFETTI_COLORS = ['#ffd166', '#ff6b6b', '#4ecdc4', '#a78bfa', '#f472b6', '#60a5fa', '#bef264', '#fb923c'];
  function burstConfetti() {
    const layer = $('confetti');
    if (!layer) return;
    for (let i = 0; i < 48; i++) {
      const el = document.createElement('div');
      el.className = 'confetti-piece';
      el.style.left = Math.random() * 100 + '%';
      el.style.background = CONFETTI_COLORS[i % CONFETTI_COLORS.length];
      el.style.animationDuration = (1.8 + Math.random() * 1.8) + 's';
      el.style.animationDelay = (Math.random() * 0.5) + 's';
      layer.appendChild(el);
      setTimeout(() => el.remove(), 4400);
    }
  }

  /* --------------------------------------------------------------- boot */
  function boot() {
    initJoin();
    connectSocket();
    $('dmInput').addEventListener('input', updateDmCount);
    $('dmInput').addEventListener('keydown', (e) => {
      if (e.isComposing || e.keyCode === 229) return;   // 한글 조합 중 Enter는 글자 확정용
      if (e.key === 'Enter') { e.preventDefault(); sendDanmaku(); }
    });
    $('dmSend').addEventListener('click', sendDanmaku);

    // 팀전: 상단 팀 배지/버튼을 누르면 내 팀 선택 시트가 열림
    $('teamPickBtn').addEventListener('click', openTeamSheet);
    $('teamSheetClose').addEventListener('click', closeTeamSheet);
    $('teamSheet').addEventListener('click', (e) => { if (e.target === $('teamSheet')) closeTeamSheet(); });
    $('teamSheetGrid').addEventListener('click', (e) => {
      const b = e.target.closest('.team-pick');
      if (b) chooseTeam(b.dataset.team);
    });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && teamSheetOpen) closeTeamSheet(); });

    setInterval(() => { updateCooldownUI(); tickPlayTimers(); }, 100);

    // 저장된 세션이 있으면 연결되자마자 조용히 재입장
    const saved = loadSession();
    if (saved.token && saved.nick && BOOT.roomExists !== false) {
      socket.on('connect', () => {
        if (!me) doJoin(saved.nick, saved.token, true);
      });
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();

  // (점검용) 개발자도구에서 연결 상태를 확인할 때 사용
  window.__qrr = { getSocket: () => socket, getState: () => state, getMe: () => me };
})();
