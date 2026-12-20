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
    const res = await fetch('/api' + path, {
      method,
      credentials: 'same-origin',
      headers: body ? { 'Content-Type': 'application/json' } : {},
      body: body ? JSON.stringify(body) : undefined,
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

  const badge = (state) => `<span class="badge ${state}">${STATE[state]}</span>`;

  function eventCard(ev) {
    return `
      <a class="card" href="#/event/${ev.id}">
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

  async function pageDashboard(alive) {
    if (!requireAdmin()) return;
    app.innerHTML = '<div class="empty">載入中…</div>';
    const d = await api('/admin/dashboard');
    if (!alive()) return;
    const t = d.totals;
    const stat = (num, label, sub = '') =>
      `<div class="card stat"><div class="stat-num">${num}</div><div class="stat-label">${label}</div><small>${sub}</small></div>`;
    const seatRate = t.seats ? Math.round((t.registrations * 100) / t.seats) : 0;

    app.innerHTML = `
      <div class="page-head"><h1>儀表板</h1><p>活動報名狀況總覽。</p></div>
      <div class="stats">
        ${stat(t.events, '活動數', `可報名 ${d.status.open}・額滿 ${d.status.full}・截止 ${d.status.closed}`)}
        ${stat(t.students, '學生帳號數')}
        ${stat(t.registrations, '目前報名人次', `佔總名額 ${t.seats} 席的 ${seatRate}%`)}
        ${stat(t.waitlist, '候補人數')}
      </div>
      <div class="two-col wide">
        <section class="card">
          <h2>各活動報名率</h2>
          <div class="bars">${d.events.map((ev) => `
            <a class="bar-row" href="#/admin/event/${ev.id}">
              <div class="bar-head">
                <strong>${esc(ev.title)}</strong>
                ${badge(ev.state)}
              </div>
              <progress max="100" value="${Math.min(ev.fill_rate, 100)}"></progress>
              <small>${ev.registered_count} / ${ev.capacity} 人（${ev.fill_rate}%）${ev.waitlist_count ? `・候補 ${ev.waitlist_count} 人` : ''}</small>
            </a>`).join('') || '<div class="empty">尚無活動</div>'}
          </div>
        </section>
        <div class="stack">
          <section class="card">
            <h2>即將舉行</h2>
            <div class="list">${d.upcoming.map((ev) => `
              <a class="item" href="#/admin/event/${ev.id}">
                <div class="item-main"><strong>${esc(ev.title)}</strong><span>🕒 ${fmt(ev.start_time)}</span></div>
                <span>${ev.registered_count} / ${ev.capacity}</span>
              </a>`).join('') || '<span class="muted">沒有即將舉行的活動</span>'}
            </div>
          </section>
          <section class="card">
            <h2>最近報名</h2>
            <div class="list">${d.recent.map((r) => `
              <a class="item" href="#/admin/event/${r.event_id}">
                <div class="item-main"><strong>${esc(r.name)}</strong><span>${esc(r.title)}</span></div>
                <small>${fmt(r.registered_at)}</small>
              </a>`).join('') || '<span class="muted">尚無報名紀錄</span>'}
            </div>
          </section>
          <section class="card">
            <h2>活動前一天提醒</h2>
            <p class="muted">系統每分鐘自動檢查，對 24 小時內開始的活動，通知所有已報名學生（每人每活動只通知一次）。已發送 <strong>${t.reminders_sent}</strong> 則。</p>
            <button class="btn primary" id="remind-btn" type="button">立即檢查並發送提醒</button>
          </section>
        </div>
      </div>`;

    const btn = document.getElementById('remind-btn');
    btn.addEventListener('click', () => guarded(btn, async () => {
      const { sent } = await api('/admin/send-reminders', { method: 'POST' });
      toast(sent ? `已發送 ${sent} 則提醒` : '沒有需要新發送的提醒');
      route();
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
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const msg = document.getElementById('msg');
      msg.textContent = '';
      const btn = form.querySelector('button[type=submit]');
      btn.disabled = true;
      try {
        await api('/admin/events', {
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
        toast('活動已建立');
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
  }

  // ---------- 路由 ----------
  async function route() {
    const seq = ++renderSeq;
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
