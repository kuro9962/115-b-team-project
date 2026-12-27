(() => {
  'use strict';

  const app = document.getElementById('app');
  const nav = document.getElementById('nav');
  const toastEl = document.getElementById('toast');

  let me = null;          // 目前登入者，未登入為 null
  let unread = 0;         // 未讀通知數
  let currentPage = 'home';
  let renderSeq = 0;      // 避免慢回應覆蓋較新的頁面
  let returnTo = '#/';    // 登入後要回到的頁面

  // ---------- 工具 ----------
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmt = (t) => (t ? t.replace('T', ' ').replace(/-/g, '/').slice(0, 16) : '');
  const pad = (n) => String(n).padStart(2, '0');
  const toInput = (d) =>
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;

  const STATE = {
    open: '可報名',
    full: '已額滿',
    closed: '報名截止',
    registered: '已報名',
    waitlisted: '候補中',
  };

  let toastTimer;
  function toast(msg, isError = false) {
    toastEl.textContent = msg;
    toastEl.className = 'toast show' + (isError ? ' error' : '');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toastEl.className = 'toast'; }, 2600);
  }

  async function api(path, { method = 'GET', body } = {}) {
    const isFile = body instanceof Blob;  // 上傳圖片時直接送檔案內容，其餘送 JSON
    const res = await fetch('/api' + path, {
      method,
      credentials: 'same-origin',
      headers: body ? { 'Content-Type': isFile ? body.type : 'application/json' } : {},
      body: body ? (isFile ? body : JSON.stringify(body)) : undefined,
    });
    let data = null;
    try { data = await res.json(); } catch { /* 非 JSON 回應 */ }
    if (!res.ok) throw new Error((data && data.error) || '發生未知錯誤');
    return data;
  }

  async function refreshMe() {
    try {
      const d = await api('/me');
      me = d.user;
      unread = d.unread || 0;
    } catch { /* 暫時連不上就沿用目前狀態 */ }
  }

  // 按下按鈕期間停用，避免重複送出
  async function guarded(btn, fn) {
    btn.disabled = true;
    try { await fn(); } catch (e) { toast(e.message, true); } finally { btn.disabled = false; }
  }

  // ---------- 共用片段 ----------
  const quotaHtml = (ev) => `
    <div class="quota">
      <div class="quota-text"><span>剩餘名額 <strong>${ev.remaining}</strong></span>${ev.waitlist_count ? `<span>候補 ${ev.waitlist_count} 人</span>` : ''}<span>上限 ${ev.capacity} 人</span></div>
      <progress max="${ev.capacity}" value="${Math.min(ev.registered_count, ev.capacity)}"></progress>
    </div>`;

  // 卡片上的海報：背景放模糊放大的同一張圖，前景完整顯示，任何比例的海報都不會被裁掉文字
  const posterHtml = (ev) => (ev.poster_url
    ? `<div class="poster">
         <img class="poster-bg" src="${esc(ev.poster_url)}" alt="" aria-hidden="true" loading="lazy">
         <img class="poster-fg" src="${esc(ev.poster_url)}" alt="${esc(ev.title)} 海報" loading="lazy">
       </div>`
    : `<div class="poster poster-empty" data-c="${ev.id % 6}" aria-hidden="true"><span>🎟️</span></div>`);

  const POSTER_TYPES = ['image/jpeg', 'image/png', 'image/webp'];
  const POSTER_MAX = 5 * 1024 * 1024;
  function checkPosterFile(file) {
    if (!POSTER_TYPES.includes(file.type)) return '海報只接受 JPG、PNG 或 WebP 圖片';
    if (file.size > POSTER_MAX) return '海報檔案太大，上限 5 MB';
    return '';
  }
  const uploadPoster = (eventId, file) => api(`/admin/events/${eventId}/poster`, { method: 'PUT', body: file });

  const badge = (state) => `<span class="badge ${state}">${STATE[state]}</span>`;

  function eventCard(ev) {
    return `
      <a class="card" href="#/event/${ev.id}">
        ${posterHtml(ev)}
        <div class="card-title"><h3>${esc(ev.title)}</h3>${badge(ev.state)}</div>
        <ul class="meta">
          <li>🕒 ${fmt(ev.start_time)}</li>
          <li>📍 ${esc(ev.location)}</li>
          <li>⏰ 報名截止 ${fmt(ev.deadline)}</li>
        </ul>
        ${quotaHtml(ev)}
        <div class="card-foot"><span>查看詳情</span><span>→</span></div>
      </a>`;
  }

  // ---------- 導覽列 ----------
  function renderNav(page) {
    const link = (href, label, key) =>
      `<a href="${href}" class="${page === key ? 'active' : ''}">${label}</a>`;
    let html = link('#/', '活動列表', 'home');
    if (me && me.role === 'user') {
      html += link('#/my', '我的報名', 'my');
      html += link('#/notifications', `🔔 通知${unread ? ` <span class="dot">${unread}</span>` : ''}`, 'notifications');
    }
    if (me && me.role === 'admin') {
      html += link('#/admin/dashboard', '儀表板', 'dashboard');
      html += link('#/admin', '後台管理', 'admin');
    }
    if (me) {
      const roleLabel = me.role === 'admin' ? '管理員' : '學生';
      html += `<span class="who">${esc(me.name)}${me.name === roleLabel ? '' : `（${roleLabel}）`}</span>
               <button class="link" id="logout-btn" type="button">登出</button>`;
    } else {
      html += link('#/login', '登入', 'login') + link('#/register', '註冊', 'register');
    }
    nav.innerHTML = html;
    const out = document.getElementById('logout-btn');
    if (out) out.addEventListener('click', async () => {
      try { await api('/logout', { method: 'POST' }); } catch { /* 忽略 */ }
      me = null;
      toast('已登出');
      location.hash = '#/';
      route();
    });
  }

  // ---------- 頁面：活動列表 ----------
  async function pageHome(alive) {
    app.innerHTML = '<div class="empty">載入中…</div>';
    const { events } = await api('/events');
    if (!alive()) return;
    app.innerHTML = `
      <div class="page-head"><h1>活動列表</h1><p>找到喜歡的活動，點擊卡片查看介紹並報名。</p></div>
      ${events.length
        ? `<div class="grid">${events.map(eventCard).join('')}</div>`
        : '<div class="empty">目前沒有任何活動。</div>'}`;
  }

  // ---------- 頁面：活動詳情 ----------
  function actionHtml(ev) {
    if (!me) return '<a class="btn primary" href="#/login">登入後報名</a>';
    if (me.role === 'admin') return '<button class="btn" disabled>管理員帳號不能報名</button>';
    switch (ev.state) {
      case 'registered':
        return '<button class="btn" disabled>已報名，不可重複報名</button>' +
          (ev.can_cancel ? '<button class="btn danger" id="cancel-btn">取消報名</button>' : '');
      case 'waitlisted':
        return `<button class="btn" disabled>候補中，目前第 ${ev.waitlist_position} 位</button>
                <button class="btn danger" id="leave-wait-btn">取消候補</button>`;
      case 'closed': return '<button class="btn" disabled>報名已截止</button>';
      case 'full': return '<button class="btn primary" id="waitlist-btn">名額已額滿，加入候補</button>';
      default: return '<button class="btn primary" id="signup-btn">立即報名</button>';
    }
  }

  async function pageEvent(id, alive) {
    app.innerHTML = '<div class="empty">載入中…</div>';
    const { event: ev } = await api('/events/' + id);
    if (!alive()) return;
    app.innerHTML = `
      <a class="back" href="#/">← 返回活動列表</a>
      <article class="card detail">
       <div class="detail-layout${ev.poster_url ? ' with-poster' : ''}">
        ${ev.poster_url ? `<a class="detail-poster" href="${esc(ev.poster_url)}" target="_blank" rel="noopener" title="點擊以原尺寸開啟海報">
            <img src="${esc(ev.poster_url)}" alt="${esc(ev.title)} 海報"></a>` : ''}
        <div class="detail-body">
        <div class="detail-head"><h1>${esc(ev.title)}</h1>${badge(ev.state)}</div>
        <div class="info-grid">
          <div class="info-item"><small>活動時間</small>${fmt(ev.start_time)}</div>
          <div class="info-item"><small>地點</small>${esc(ev.location)}</div>
          <div class="info-item"><small>報名截止</small>${fmt(ev.deadline)}</div>
        </div>
        ${quotaHtml(ev)}
        <div>
          <h2>活動介紹</h2>
          <p class="desc">${esc(ev.description) || '（尚無介紹）'}</p>
        </div>
        <div class="actions">${actionHtml(ev)}</div>
        ${me && me.role === 'user' && (ev.state === 'full' || ev.state === 'waitlisted')
          ? '<p class="note">名額已滿。有人取消報名時，系統會依候補順序自動遞補，並傳送通知給你。</p>' : ''}
        </div>
       </div>
      </article>`;

    const joinWait = document.getElementById('waitlist-btn');
    if (joinWait) joinWait.addEventListener('click', () => guarded(joinWait, async () => {
      try {
        await api(`/events/${ev.id}/waitlist`, { method: 'POST' });
        toast('已加入候補名單');
      } finally {
        route();
      }
    }));
    const leaveWait = document.getElementById('leave-wait-btn');
    if (leaveWait) leaveWait.addEventListener('click', () => {
      if (!confirm('確定要取消候補嗎？')) return;
      guarded(leaveWait, async () => {
        await api('/waitlist/' + ev.my_waitlist_id, { method: 'DELETE' });
        toast('已取消候補');
        route();
      });
    });

    const signup = document.getElementById('signup-btn');
    if (signup) signup.addEventListener('click', () => guarded(signup, async () => {
      try {
        await api(`/events/${ev.id}/register`, { method: 'POST' });
        toast('報名成功！');
      } finally {
        route(); // 無論成功或失敗（例如剛好額滿）都重新載入最新狀態
      }
    }));
    const cancel = document.getElementById('cancel-btn');
    if (cancel) cancel.addEventListener('click', () => {
      if (!confirm('確定要取消報名嗎？')) return;
      guarded(cancel, async () => {
        await api('/registrations/' + ev.my_registration_id, { method: 'DELETE' });
        toast('已取消報名');
        route();
      });
    });
  }

  // ---------- 頁面：登入 / 註冊 ----------
  function goAfterAuth() {
    location.hash = me.role === 'admin' ? '#/admin/dashboard' : returnTo;
  }

  function pageLogin() {
    if (me) { location.hash = '#/'; return; }
    app.innerHTML = `
      <div class="card auth-box">
        <h1>登入</h1>
        <form class="form" id="login-form" novalidate>
          <div class="field"><label for="email">Email</label><input id="email" type="email" autocomplete="username" required></div>
          <div class="field"><label for="password">密碼</label><input id="password" type="password" autocomplete="current-password" required></div>
          <div class="form-msg" id="msg"></div>
          <button class="btn primary" type="submit">登入</button>
        </form>
        <div class="hint">
          <span>Demo 測試帳號（密碼皆為 1234），點擊可自動填入：</span>
          <div class="actions">
            <button class="btn small" type="button" data-fill="student@test.com">學生 student@test.com</button>
            <button class="btn small" type="button" data-fill="admin@test.com">管理員 admin@test.com</button>
          </div>
        </div>
        <div>還沒有帳號？<a href="#/register">立即註冊</a></div>
      </div>`;
    const form = document.getElementById('login-form');
    app.querySelectorAll('[data-fill]').forEach((b) => b.addEventListener('click', () => {
      form.elements.email.value = b.dataset.fill;
      form.elements.password.value = '1234';
    }));
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const msg = document.getElementById('msg');
      msg.textContent = '';
      const btn = form.querySelector('button[type=submit]');
      btn.disabled = true;
      try {
        const data = await api('/login', { method: 'POST', body: { email: form.elements.email.value, password: form.elements.password.value } });
        me = data.user;
        toast(`歡迎回來，${me.name}`);
        goAfterAuth();
      } catch (err) {
        msg.textContent = err.message;
      } finally {
        btn.disabled = false;
      }
    });
  }

  function pageRegister() {
    if (me) { location.hash = '#/'; return; }
    app.innerHTML = `
      <div class="card auth-box">
        <h1>註冊學生帳號</h1>
        <form class="form" id="reg-form" novalidate>
          <div class="field"><label for="name">姓名</label><input id="name" maxlength="30" autocomplete="name" required></div>
          <div class="field"><label for="email">Email</label><input id="email" type="email" autocomplete="username" required></div>
          <div class="field"><label for="password">密碼（至少 4 碼）</label><input id="password" type="password" autocomplete="new-password" required></div>
          <div class="form-msg" id="msg"></div>
          <button class="btn primary" type="submit">註冊並登入</button>
        </form>
        <div>已有帳號？<a href="#/login">前往登入</a></div>
      </div>`;
    const form = document.getElementById('reg-form');
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const msg = document.getElementById('msg');
      msg.textContent = '';
      const btn = form.querySelector('button[type=submit]');
      btn.disabled = true;
      try {
        const data = await api('/register', {
          method: 'POST',
          body: { name: form.elements.name.value, email: form.elements.email.value, password: form.elements.password.value },
        });
        me = data.user;
        toast('註冊成功，已自動登入');
        goAfterAuth();
      } catch (err) {
        msg.textContent = err.message;
      } finally {
        btn.disabled = false;
      }
    });
  }

  // ---------- 頁面：我的報名 ----------
  async function pageMy(alive) {
    if (!me) { location.hash = '#/login'; return; }
    if (me.role === 'admin') {
      app.innerHTML = '<div class="empty">管理員帳號沒有「我的報名」。<br><a class="btn primary" href="#/admin">前往後台管理</a></div>';
      return;
    }
    app.innerHTML = '<div class="empty">載入中…</div>';
    const { registrations, waitlist } = await api('/my-registrations');
    if (!alive()) return;
    app.innerHTML = `
      <div class="page-head"><h1>我的報名</h1><p>共 ${registrations.length} 筆報名紀錄。</p></div>
      ${registrations.length ? `<div class="list">${registrations.map((r) => `
        <div class="item">
          <div class="item-main">
            <a href="#/event/${r.event_id}"><strong>${esc(r.title)}</strong></a>
            <span>🕒 ${fmt(r.start_time)}　📍 ${esc(r.location)}</span>
            <span>報名時間 ${fmt(r.registered_at)}</span>
          </div>
          <div class="item-side">
            ${r.can_cancel
              ? `<button class="btn danger small" data-cancel="${r.registration_id}">取消報名</button>`
              : '<span class="badge closed">活動已開始</span>'}
          </div>
        </div>`).join('')}</div>`
        : '<div class="empty">你還沒有報名任何活動。<br><a class="btn primary" href="#/">去逛逛活動</a></div>'}
      ${waitlist.length ? `
        <h2 class="section-title">候補中（${waitlist.length}）</h2>
        <div class="list">${waitlist.map((w) => `
          <div class="item">
            <div class="item-main">
              <a href="#/event/${w.event_id}"><strong>${esc(w.title)}</strong></a>
              <span>🕒 ${fmt(w.start_time)}　📍 ${esc(w.location)}</span>
              <span>目前排第 <strong>${w.position}</strong> 位，有名額時會自動遞補並通知你</span>
            </div>
            <div class="item-side">
              <span class="badge waitlisted">候補中</span>
              <button class="btn danger small" data-leave="${w.waitlist_id}">取消候補</button>
            </div>
          </div>`).join('')}</div>` : ''}`;
    app.querySelectorAll('[data-cancel]').forEach((btn) => btn.addEventListener('click', () => {
      if (!confirm('確定要取消報名嗎？')) return;
      guarded(btn, async () => {
        await api('/registrations/' + btn.dataset.cancel, { method: 'DELETE' });
        toast('已取消報名，名額已釋出');
        route();
      });
    }));
    app.querySelectorAll('[data-leave]').forEach((btn) => btn.addEventListener('click', () => {
      if (!confirm('確定要取消候補嗎？')) return;
      guarded(btn, async () => {
        await api('/waitlist/' + btn.dataset.leave, { method: 'DELETE' });
        toast('已取消候補');
        route();
      });
    }));
  }

  // ---------- 頁面：通知 ----------
  async function pageNotifications(alive) {
    if (!me) { location.hash = '#/login'; return; }
    if (me.role === 'admin') {
      app.innerHTML = '<div class="empty">管理員帳號沒有通知。<br><a class="btn primary" href="#/admin/dashboard">前往儀表板</a></div>';
      return;
    }
    app.innerHTML = '<div class="empty">載入中…</div>';
    const { notifications } = await api('/notifications');
    if (!alive()) return;
    const ICON = { reminder: '⏰', promoted: '🎉' };
    app.innerHTML = `
      <div class="page-head"><h1>通知</h1><p>活動前一天提醒，以及候補遞補結果會顯示在這裡。</p></div>
      ${notifications.length ? `<div class="list">${notifications.map((n) => `
        <a class="item ${n.is_read ? '' : 'unread'}" href="#/event/${n.event_id}">
          <div class="item-main">
            <strong>${ICON[n.type] || '🔔'} ${esc(n.message)}</strong>
            <span>${fmt(n.created_at)}</span>
          </div>
          ${n.is_read ? '' : '<span class="badge registered">新</span>'}
        </a>`).join('')}</div>`
        : '<div class="empty">目前沒有通知。</div>'}`;
    if (unread) {  // 開啟頁面即視為已讀；畫面上保留「新」標示直到離開此頁
      try { await api('/notifications/read', { method: 'POST' }); } catch { /* 忽略 */ }
      unread = 0;
      renderNav('notifications');
    }
  }

  // ---------- 頁面：後台管理 ----------
  function requireAdmin() {
    if (!me) { location.hash = '#/login'; return false; }
    if (me.role !== 'admin') {
      app.innerHTML = '<div class="empty">需要管理員權限才能進入後台。<br><a class="btn primary" href="#/">返回活動列表</a></div>';
      return false;
    }
    return true;
  }

  // ---------- 頁面：儀表板（每 5 秒自動更新，圖表帶動畫）----------
  const PALETTE = ['#4f46e5', '#06b6d4', '#f59e0b', '#ec4899', '#10b981', '#8b5cf6', '#ef4444', '#0ea5e9'];
  const colorOf = (id) => (id == null ? '#94a3b8' : PALETTE[id % PALETTE.length]);
  const PIE_C = 2 * Math.PI * 40;  // 圓餅圖（甜甜圈）半徑 40 的周長
  const LIVE_MS = 5000;
  let live = null;                 // 目前儀表板的即時更新狀態；離開頁面時清除

  function stopLive() {
    if (live) { clearInterval(live.timer); live.stopped = true; live = null; }
  }

  // 在 ms 毫秒內，把 0 → 1 的進度（含緩動）交給 onFrame；回傳的物件可用 cancel 中止
  function tween(ms, onFrame) {
    const token = { cancel: false };
    const t0 = performance.now();
    const step = (now) => {
      if (token.cancel) return;
      const k = Math.min((now - t0) / ms, 1);
      onFrame(1 - Math.pow(1 - k, 3));
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
    return token;
  }

  // 數字由舊值滾動到新值
  function setNumber(el, to) {
    const from = Number(el.dataset.v ?? 0);
    el.dataset.v = to;
    if (el._tw) el._tw.cancel = true;
    if (from === to) { el.textContent = to; return; }
    el._tw = tween(700, (k) => { el.textContent = Math.round(from + (to - from) * k); });
  }

  function updateColumns(box, events) {
    const key = events.map((e) => e.id).join(',');
    if (live.colKey !== key) {  // 活動清單改變才重建；否則只更新數值，讓長條平滑變化
      box.innerHTML = events.map((ev) => `
        <div class="col-group" data-id="${ev.id}">
          <div class="col-track">
            <div class="col"><span class="val"></span><div class="bar cap"></div></div>
            <div class="col"><span class="val"></span><div class="bar reg"></div></div>
            <div class="col"><span class="val"></span><div class="bar wait"></div></div>
          </div>
          <a class="col-label" href="#/admin/event/${ev.id}"><strong>${esc(ev.title)}</strong><small></small></a>
        </div>`).join('');
      void box.offsetHeight;  // 先讓瀏覽器以高度 0 渲染一次，之後設定高度才會有動畫
      live.colKey = key;
    }
    const max = Math.max(1, ...events.map((e) => Math.max(e.capacity, e.waitlist_count)));
    const LABELS = ['名額上限', '已報名', '候補'];
    events.forEach((ev) => {
      const g = box.querySelector(`[data-id="${ev.id}"]`);
      const vals = [ev.capacity, ev.registered_count, ev.waitlist_count];
      g.querySelectorAll('.col').forEach((col, i) => {
        col.querySelector('.val').textContent = vals[i];
        col.title = `${ev.title}　${LABELS[i]}：${vals[i]}`;
        col.querySelector('.bar').style.height = `${(vals[i] / max) * 100}%`;
      });
      g.querySelector('small').textContent = `${ev.registered_count} / ${ev.capacity}（${ev.fill_rate}%）`;
    });
  }

  function updatePie(svg, items) {
    const slices = items.slice().sort((a, b) => (a.id ?? Infinity) - (b.id ?? Infinity));  // 固定順序，排名變動時扇形不會亂跳
    const key = slices.map((s) => String(s.id)).join(',');
    const pie = live.pie;
    if (pie.key !== key) {
      svg.innerHTML = '<circle cx="60" cy="60" r="40" fill="none" stroke="#e5e7eb" stroke-width="20"></circle>' +
        slices.map((s) => `<circle data-key="${s.id}" cx="60" cy="60" r="40" fill="none" stroke="${colorOf(s.id)}"
          stroke-width="20" transform="rotate(-90 60 60)" stroke-dasharray="0 ${PIE_C}"><title></title></circle>`).join('');
      pie.key = key;
      pie.cur = {};
      pie.els = {};
      slices.forEach((s) => { pie.cur[s.id] = 0; pie.els[s.id] = svg.querySelector(`[data-key="${s.id}"]`); });
    }
    slices.forEach((s) => {
      pie.els[s.id].querySelector('title').textContent =
        `${s.title}：熱度 ${s.heat}（${Math.round(s.share * 1000) / 10}%）`;
    });
    const from = { ...pie.cur };
    if (pie.token) pie.token.cancel = true;
    pie.token = tween(800, (k) => {
      let acc = 0;
      slices.forEach((s) => {
        const v = from[s.id] + (s.share - from[s.id]) * k;
        pie.cur[s.id] = v;
        const len = v * PIE_C;
        pie.els[s.id].setAttribute('stroke-dasharray', `${len} ${PIE_C - len}`);
        pie.els[s.id].setAttribute('stroke-dashoffset', String(-acc * PIE_C));
        acc += v;
      });
    });
  }

  function updateDashboard(d) {
    const t = d.totals;
    const seatRate = t.seats ? Math.round((t.registrations * 100) / t.seats) : 0;
    const q = (sel) => app.querySelector(sel);
    setNumber(q('[data-stat="events"]'), t.events);
    setNumber(q('[data-stat="students"]'), t.students);
    setNumber(q('[data-stat="registrations"]'), t.registrations);
    setNumber(q('[data-stat="waitlist"]'), t.waitlist);
    q('[data-sub="events"]').textContent = `可報名 ${d.status.open}・額滿 ${d.status.full}・截止 ${d.status.closed}`;
    q('[data-sub="registrations"]').textContent = `佔總名額 ${t.seats} 席的 ${seatRate}%`;
    q('#reminders-sent').textContent = t.reminders_sent;

    updateColumns(q('#columns'), d.events);

    // 熱門活動：圓餅圖 + 排行
    const items = d.popular.items;
    const empty = !items.length;
    q('#pie-box').classList.toggle('hidden', empty);
    q('#pie-empty').classList.toggle('hidden', !empty);
    if (!empty) {
      updatePie(q('#pie'), items);
      setNumber(q('#pie-total'), d.popular.total);
      const MEDAL = ['🥇', '🥈', '🥉'];
      q('#rank').innerHTML = items.map((s, i) => `
        <li>
          <span class="swatch" data-color="${colorOf(s.id)}"></span>
          <span class="rank-name">${s.id == null ? '' : `<span class="rank-no">${MEDAL[i] || i + 1}</span>`}${s.id == null
            ? esc(s.title) : `<a href="#/admin/event/${s.id}">${esc(s.title)}</a>`}${i === 0 && s.id != null ? ' <span class="badge open">🔥 最熱門</span>' : ''}</span>
          <span class="rank-val"><strong>${s.heat}</strong><small>${Math.round(s.share * 1000) / 10}%</small></span>
        </li>`).join('');
      q('#rank').querySelectorAll('.swatch').forEach((el) => { el.style.background = el.dataset.color; });
    } else {
      q('#rank').innerHTML = '';
    }

    q('#upcoming').innerHTML = d.upcoming.map((ev) => `
      <a class="item" href="#/admin/event/${ev.id}">
        <div class="item-main"><strong>${esc(ev.title)}</strong><span>🕒 ${fmt(ev.start_time)}</span></div>
        <span>${ev.registered_count} / ${ev.capacity}</span>
      </a>`).join('') || '<span class="muted">沒有即將舉行的活動</span>';
    q('#recent').innerHTML = d.recent.map((r) => `
      <a class="item" href="#/admin/event/${r.event_id}">
        <div class="item-main"><strong>${esc(r.name)}</strong><span>${esc(r.title)}</span></div>
        <small>${fmt(r.registered_at)}</small>
      </a>`).join('') || '<span class="muted">尚無報名紀錄</span>';
  }

  async function pageDashboard(alive) {
    if (!requireAdmin()) return;
    app.innerHTML = '<div class="empty">載入中…</div>';
    const first = await api('/admin/dashboard');
    if (!alive()) return;

    app.innerHTML = `
      <div class="page-head">
        <h1>儀表板</h1>
        <p><span class="live-dot" id="live-dot"></span><span id="live-status">即時更新中</span></p>
      </div>
      <div class="stats">
        <div class="card stat"><div class="stat-num" data-stat="events">0</div><div class="stat-label">活動數</div><small data-sub="events"></small></div>
        <div class="card stat"><div class="stat-num" data-stat="students">0</div><div class="stat-label">學生帳號數</div><small></small></div>
        <div class="card stat"><div class="stat-num" data-stat="registrations">0</div><div class="stat-label">目前報名人次</div><small data-sub="registrations"></small></div>
        <div class="card stat"><div class="stat-num" data-stat="waitlist">0</div><div class="stat-label">候補人數</div><small></small></div>
      </div>
      <div class="two-col wide">
        <section class="card">
          <h2>各活動名額與報名數據</h2>
          <div class="legend">
            <span><i class="sw cap"></i>名額上限</span><span><i class="sw reg"></i>已報名</span><span><i class="sw wait"></i>候補</span>
          </div>
          <div class="columns" id="columns"></div>
        </section>
        <section class="card">
          <h2>🔥 當前熱門活動</h2>
          <div class="pie-box" id="pie-box">
            <div class="pie">
              <svg id="pie" viewBox="0 0 120 120" role="img" aria-label="熱門活動圓餅圖"></svg>
              <div class="pie-center"><strong id="pie-total" data-v="0">0</strong><small>總熱度</small></div>
            </div>
          </div>
          <div class="muted hidden" id="pie-empty">目前沒有尚未開始且有人報名的活動。</div>
          <ol class="rank" id="rank"></ol>
          <p class="muted">熱度 = 已報名人數 + 候補人數，只統計尚未開始的活動。</p>
        </section>
      </div>
      <div class="three-col">
        <section class="card"><h2>即將舉行</h2><div class="list" id="upcoming"></div></section>
        <section class="card"><h2>最近報名</h2><div class="list" id="recent"></div></section>
        <section class="card">
          <h2>活動前一天提醒</h2>
          <p class="muted">系統每分鐘自動檢查，對 24 小時內開始的活動，通知所有已報名學生（每人每活動只通知一次）。已發送 <strong id="reminders-sent">0</strong> 則。</p>
          <button class="btn primary" id="remind-btn" type="button">立即檢查並發送提醒</button>
        </section>
      </div>`;

    stopLive();
    live = { colKey: null, pie: { key: null, cur: {}, els: {}, token: null }, timer: null, stopped: false, busy: false };
    updateDashboard(first);
    const stamp = () => {
      document.getElementById('live-status').textContent =
        `即時更新中，每 ${LIVE_MS / 1000} 秒刷新（最後更新 ${new Date().toLocaleTimeString('zh-TW', { hour12: false })}）`;
    };
    stamp();

    const mine = live;
    mine.timer = setInterval(async () => {
      if (mine.stopped || mine.busy || document.hidden) return;
      mine.busy = true;
      const dot = document.getElementById('live-dot');
      try {
        const d = await api('/admin/dashboard');
        if (mine.stopped) return;
        updateDashboard(d);
        stamp();
        if (dot) dot.classList.remove('off');
      } catch {
        if (dot) dot.classList.add('off');
        const s = document.getElementById('live-status');
        if (s && !mine.stopped) s.textContent = '連線中斷，稍後自動重試';
      } finally {
        mine.busy = false;
      }
    }, LIVE_MS);

    const btn = document.getElementById('remind-btn');
    btn.addEventListener('click', () => guarded(btn, async () => {
      const { sent } = await api('/admin/send-reminders', { method: 'POST' });
      toast(sent ? `已發送 ${sent} 則提醒` : '沒有需要新發送的提醒');
      updateDashboard(await api('/admin/dashboard'));
    }));
  }

  async function pageAdmin(alive) {
    if (!requireAdmin()) return;
    app.innerHTML = '<div class="empty">載入中…</div>';
    const { events } = await api('/events');
    if (!alive()) return;

    const start = new Date(); start.setDate(start.getDate() + 7); start.setHours(14, 0, 0, 0);
    const deadline = new Date(); deadline.setDate(deadline.getDate() + 5); deadline.setHours(23, 59, 0, 0);

    app.innerHTML = `
      <div class="page-head"><h1>後台管理</h1><p>新增活動，或點擊活動查看報名名單。</p></div>
      <div class="two-col">
        <section class="card">
          <h2>新增活動</h2>
          <form class="form" id="event-form" novalidate>
            <div class="field"><label for="title">活動名稱</label><input id="title" maxlength="100" required></div>
            <div class="field"><label for="start_time">活動時間</label><input id="start_time" type="datetime-local" value="${toInput(start)}" required></div>
            <div class="field"><label for="location">地點</label><input id="location" maxlength="100" required></div>
            <div class="row-2">
              <div class="field"><label for="deadline">報名截止</label><input id="deadline" type="datetime-local" value="${toInput(deadline)}" required></div>
              <div class="field"><label for="capacity">名額上限</label><input id="capacity" type="number" min="1" max="10000" value="30" required></div>
            </div>
            <div class="field"><label for="description">簡介</label><textarea id="description" rows="4" maxlength="2000"></textarea></div>
            <div class="field">
              <label for="poster">活動海報（選填，JPG / PNG / WebP，5 MB 以內）</label>
              <input id="poster" type="file" accept="image/jpeg,image/png,image/webp">
              <img id="poster-preview" class="poster-preview hidden" alt="海報預覽">
            </div>
            <div class="form-msg" id="msg"></div>
            <button class="btn primary" type="submit">建立活動</button>
          </form>
        </section>
        <section>
          <h2>所有活動（${events.length}）</h2>
          <div class="list">${events.map((ev) => `
            <a class="item" href="#/admin/event/${ev.id}">
              <div class="item-main">
                <strong>${esc(ev.title)}</strong>
                <span>🕒 ${fmt(ev.start_time)}　📍 ${esc(ev.location)}</span>
              </div>
              <div class="item-side">
                <span>已報名 <strong>${ev.registered_count}</strong> / ${ev.capacity}${ev.waitlist_count ? `・候補 ${ev.waitlist_count}` : ''}</span>
                <span>查看名單 →</span>
              </div>
            </a>`).join('') || '<div class="empty">尚未建立任何活動。</div>'}
          </div>
        </section>
      </div>`;

    const form = document.getElementById('event-form');
    const posterInput = form.elements.poster;
    const preview = document.getElementById('poster-preview');
    posterInput.addEventListener('change', () => {
      const msg = document.getElementById('msg');
      msg.textContent = '';
      if (preview.src.startsWith('blob:')) URL.revokeObjectURL(preview.src);
      const file = posterInput.files[0];
      const problem = file ? checkPosterFile(file) : '';
      if (!file || problem) {
        msg.textContent = problem;
        if (problem) posterInput.value = '';
        preview.removeAttribute('src');
        preview.classList.add('hidden');
        return;
      }
      preview.src = URL.createObjectURL(file);
      preview.classList.remove('hidden');
    });

    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const msg = document.getElementById('msg');
      msg.textContent = '';
      const btn = form.querySelector('button[type=submit]');
      btn.disabled = true;
      try {
        const file = posterInput.files[0];
        const problem = file ? checkPosterFile(file) : '';
        if (problem) throw new Error(problem);
        const { event: created } = await api('/admin/events', {
          method: 'POST',
          body: {
            title: form.elements.title.value,
            start_time: form.elements.start_time.value,
            location: form.elements.location.value,
            deadline: form.elements.deadline.value,
            capacity: form.elements.capacity.value,
            description: form.elements.description.value,
          },
        });
        if (file) {
          try {
            await uploadPoster(created.id, file);
            toast('活動已建立，海報已上傳');
          } catch (upErr) {
            toast(`活動已建立，但海報上傳失敗：${upErr.message}（可到該活動的名單頁重新上傳）`, true);
          }
        } else {
          toast('活動已建立');
        }
        route();
      } catch (err) {
        msg.textContent = err.message;
        btn.disabled = false;
      }
    });
  }

  async function pageAdminEvent(id, alive) {
    if (!requireAdmin()) return;
    app.innerHTML = '<div class="empty">載入中…</div>';
    const { event: ev, registrations, waitlist } = await api(`/admin/events/${id}/registrations`);
    if (!alive()) return;
    app.innerHTML = `
      <a class="back" href="#/admin">← 返回後台管理</a>
      <article class="card detail">
        <div class="detail-head"><h1>${esc(ev.title)}</h1>${badge(ev.state === 'registered' ? 'open' : ev.state)}</div>
        <div class="info-grid">
          <div class="info-item"><small>活動時間</small>${fmt(ev.start_time)}</div>
          <div class="info-item"><small>地點</small>${esc(ev.location)}</div>
          <div class="info-item"><small>報名截止</small>${fmt(ev.deadline)}</div>
        </div>
        ${quotaHtml(ev)}
        <h2>活動海報</h2>
        <div class="poster-admin">
          ${ev.poster_url
            ? `<a href="${esc(ev.poster_url)}" target="_blank" rel="noopener"><img class="poster-thumb" src="${esc(ev.poster_url)}" alt="${esc(ev.title)} 海報"></a>`
            : '<div class="poster-thumb poster-empty" data-c="' + (ev.id % 6) + '" aria-hidden="true"><span>🎟️</span></div>'}
          <div class="poster-actions">
            <p class="muted">${ev.poster_url ? '已設定海報。上傳新圖片會取代目前的海報。' : '尚未設定海報，活動卡片會顯示預設圖樣。'}<br>格式：JPG、PNG、WebP，5 MB 以內。</p>
            <input id="poster-input" class="hidden" type="file" accept="image/jpeg,image/png,image/webp">
            <div class="actions">
              <button class="btn primary small" id="poster-upload" type="button">${ev.poster_url ? '更換海報' : '上傳海報'}</button>
              ${ev.poster_url ? '<button class="btn danger small" id="poster-remove" type="button">移除海報</button>' : ''}
            </div>
          </div>
        </div>
        <h2>報名名單（${registrations.length} 人）</h2>
        ${registrations.length ? `
          <div class="table-wrap"><table>
            <thead><tr><th>#</th><th>姓名</th><th>Email</th><th>報名時間</th></tr></thead>
            <tbody>${registrations.map((r, i) => `
              <tr><td>${i + 1}</td><td>${esc(r.name)}</td><td>${esc(r.email)}</td><td>${fmt(r.registered_at)}</td></tr>`).join('')}
            </tbody>
          </table></div>` : '<div class="empty">目前尚無人報名。</div>'}
        <h2>候補名單（${waitlist.length} 人）</h2>
        ${waitlist.length ? `
          <div class="table-wrap"><table>
            <thead><tr><th>順位</th><th>姓名</th><th>Email</th><th>加入候補時間</th></tr></thead>
            <tbody>${waitlist.map((w) => `
              <tr><td>${w.position}</td><td>${esc(w.name)}</td><td>${esc(w.email)}</td><td>${fmt(w.joined_at)}</td></tr>`).join('')}
            </tbody>
          </table></div>` : '<div class="empty">目前沒有人候補。</div>'}
      </article>`;

    const pickBtn = document.getElementById('poster-upload');
    const fileInput = document.getElementById('poster-input');
    pickBtn.addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', () => {
      const file = fileInput.files[0];
      if (!file) return;
      const problem = checkPosterFile(file);
      if (problem) { toast(problem, true); fileInput.value = ''; return; }
      guarded(pickBtn, async () => {
        await uploadPoster(ev.id, file);
        toast('海報已更新');
        route();
      });
    });
    const removeBtn = document.getElementById('poster-remove');
    if (removeBtn) removeBtn.addEventListener('click', () => {
      if (!confirm('確定要移除這張海報嗎？')) return;
      guarded(removeBtn, async () => {
        await api(`/admin/events/${ev.id}/poster`, { method: 'DELETE' });
        toast('海報已移除');
        route();
      });
    });
  }

  // ---------- 路由 ----------
  async function route() {
    const seq = ++renderSeq;
    stopLive();
    const alive = () => seq === renderSeq;
    await refreshMe();  // 同步登入狀態（含 session 失效）與未讀通知數
    if (!alive()) return;
    const parts = (location.hash.slice(1) || '/').split('/').filter(Boolean);
    const [a, b, c] = parts;
    let page = 'home';
    if (a === 'login') page = 'login';
    else if (a === 'register') page = 'register';
    else if (a === 'my') page = 'my';
    else if (a === 'notifications') page = 'notifications';
    else if (a === 'admin') page = b === 'dashboard' ? 'dashboard' : 'admin';
    currentPage = page;
    renderNav(page);
    if (page !== 'login' && page !== 'register') returnTo = location.hash || '#/';
    window.scrollTo(0, 0);

    try {
      if (!a) await pageHome(alive);
      else if (a === 'event' && /^\d+$/.test(b || '')) await pageEvent(b, alive);
      else if (a === 'login') pageLogin();
      else if (a === 'register') pageRegister();
      else if (a === 'my') await pageMy(alive);
      else if (a === 'notifications') await pageNotifications(alive);
      else if (a === 'admin' && !b) await pageAdmin(alive);
      else if (a === 'admin' && b === 'dashboard' && !c) await pageDashboard(alive);
      else if (a === 'admin' && b === 'event' && /^\d+$/.test(c || '')) await pageAdminEvent(c, alive);
      else app.innerHTML = '<div class="empty">找不到這個頁面。<br><a class="btn primary" href="#/">返回首頁</a></div>';
    } catch (e) {
      if (alive()) app.innerHTML = `<div class="empty">${esc(e.message)}<br><a class="btn" href="#/">返回首頁</a></div>`;
    }
  }

  window.addEventListener('hashchange', route);

  // 每 30 秒更新一次未讀通知數；有新通知時跳出提示
  setInterval(async () => {
    if (!me) return;
    const before = unread;
    await refreshMe();
    if (unread !== before) renderNav(currentPage);
    if (unread > before) toast('你有新通知');
  }, 30000);

  route();
})();
