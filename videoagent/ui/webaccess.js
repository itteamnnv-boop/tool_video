/* 🌐 Giao diện Web — khung quản lý trong màn Kết nối MCP (app/web_access.py): bật / tắt, mật khẩu, địa chỉ + mã QR mở
   bằng điện thoại, cổng, thiết bị đang đăng nhập (đăng xuất từng máy), nhật ký truy cập.
   Mở từ trình duyệt (window.__VA_WEB) → chỉ hiện ghi chú (quản lý chỉ trong cửa sổ app).
   Helper của app.js: $, api, esc, toast. Mở khoá quản trị: window.requireAdmin. */
(() => {
  'use strict';

  const W = { st: null, qrIdx: 0 };
  const box = () => $('#webAccessBox');
  const KIND = { login: 'Đăng nhập', fail: 'Sai mật khẩu', locked: 'Khoá tạm', logout: 'Đăng xuất', kick: 'Buộc đăng xuất',
    password: 'Đổi mật khẩu', start: 'Bật', stop: 'Tắt' };

  async function call(name, ...args) {
    try {
      const res = await api(name, ...args);
      if (res && res.ok === false && res.locked) {
        return (await window.requireAdmin('cấu hình Giao diện Web')) ? call(name, ...args) : null;
      }
      if (!res || res.ok === false) { toast((res && res.error) || 'Lỗi', 'error'); return null; }
      return res;
    } catch (err) { toast(String(err.message || err), 'error'); return null; }
  }

  async function show() {
    const el = box();
    if (!el) return;
    if (window.__VA_WEB) {
      el.innerHTML = `<div class="mcps wa"><header><span class="mcps-ic">🌐</span><div><h3>Giao diện Web</h3>
        <small class="muted">Bạn đang dùng giao diện web. Bật / tắt, mật khẩu và thiết bị đăng nhập chỉ chỉnh được trong cửa sổ app trên máy chủ.</small></div></header></div>`;
      return;
    }
    const r = await call('web_access_state');
    if (r) W.st = r.state;
    render();
  }

  const device = ua => {
    const s = String(ua || '');
    const os = /iPhone|iPad/.test(s) ? 'iPhone/iPad' : /Android/.test(s) ? 'Android' : /Windows/.test(s) ? 'Windows' : /Mac OS/.test(s) ? 'macOS' : /Linux/.test(s) ? 'Linux' : 'Thiết bị';
    const br = /Edg\//.test(s) ? 'Edge' : /Chrome\//.test(s) ? 'Chrome' : /Firefox\//.test(s) ? 'Firefox' : /Safari\//.test(s) ? 'Safari' : 'Trình duyệt';
    return `${os} · ${br}`;
  };

  function render() {
    const el = box();
    if (!el || !W.st || window.__VA_WEB) return;
    const s = W.st;
    const [cls, label] = s.running ? ['on', `Đang mở · cổng ${s.port}`] : s.error ? ['err', 'Lỗi'] : ['off', 'Đang tắt'];
    const lan = s.urls.filter(u => !u.includes('127.0.0.1'));
    if (W.qrIdx >= lan.length) W.qrIdx = 0;
    const qrUrl = lan[W.qrIdx];
    const qr = qrUrl && s.qr && s.qr[qrUrl];
    el.innerHTML = `<div class="mcps wa">
      <header><span class="mcps-ic">🌐</span><div><h3>Giao diện Web</h3>
        <small class="muted">Mở app bằng trình duyệt trên máy này hoặc điện thoại / máy khác cùng mạng Wi-Fi / LAN — cần mật khẩu. Đăng bài, tạo ảnh / video vẫn chạy trên máy này.</small></div>
        <span class="mcps-sp"></span><span class="mcps-pill ${cls}"><i></i>${esc(label)}</span>
        <label class="mcps-switch" title="${s.has_password ? 'Bật / tắt giao diện web' : 'Đặt mật khẩu trước'}"><input type="checkbox" data-wa-on ${s.on && s.running ? 'checked' : ''} ${s.has_password ? '' : 'disabled'}><i></i></label></header>
      ${s.error ? `<div class="mcps-err">⚠ ${esc(s.error)}</div>` : ''}
      <div class="mcps-grid">
        <section><h4>1. Tài khoản Quản trị ${s.has_password ? '<span class="wa-ok">✓ đã có</span>' : '<span class="wa-need">chưa có</span>'}</h4>
          <small class="muted">Đăng nhập web: tên <code>admin</code> + mật khẩu dưới đây. Thêm người khác, vai trò, giới hạn lượt: <a href="#" data-wa-users>👥 Người dùng</a>.</small>
          <div class="wa-pw"><input type="password" data-wa-pw placeholder="${s.has_password ? 'Mật khẩu mới' : 'Mật khẩu (ít nhất 6 ký tự)'}" autocomplete="new-password">
            <input type="password" data-wa-pw2 placeholder="Nhập lại" autocomplete="new-password">
            <button class="btn ${s.has_password ? 'ghost' : 'primary'} sm" type="button" data-wa-pw-save>${s.has_password ? 'Đổi' : 'Đặt mật khẩu'}</button></div>
          <small class="muted">Đổi mật khẩu sẽ đăng xuất admin ở mọi thiết bị. Sai 5 lần → khoá thiết bị đó 5 phút.</small>
          <h4 class="wa-h">2. Địa chỉ truy cập</h4>
          ${s.running ? `<ul class="wa-urls">${s.urls.map(u => `<li><code>${esc(u)}</code>${u.includes('127.0.0.1') ? '<small class="muted">chỉ máy này</small>' : ''}
              <button class="btn ghost sm" type="button" data-wa-copy="${esc(u)}" title="Chép địa chỉ">📋</button></li>`).join('')}</ul>`
            : '<small class="muted">Bật giao diện web để thấy địa chỉ.</small>'}
          <label class="mcps-port">Cổng <input type="number" min="1024" max="65535" data-wa-port value="${esc(s.port)}"><button class="btn ghost sm" type="button" data-wa-port-save>Lưu</button></label>
          <small class="muted">Lần đầu bật, Windows có thể hỏi quyền tường lửa — chọn <b>Mạng riêng (Private)</b> để điện thoại cùng Wi-Fi vào được.</small></section>
        <section class="wa-qrbox"><h4>Mở bằng điện thoại</h4>
          ${qr ? `<div class="wa-qr">${qr}</div><small class="muted">Quét bằng camera điện thoại (cùng Wi-Fi với máy này)</small>
              ${lan.length > 1 ? `<div class="mcps-row">${lan.map((u, i) => `<button class="btn ${i === W.qrIdx ? 'primary' : 'ghost'} sm" type="button" data-wa-qr="${i}">${esc(u.replace(/^http:\/\/|\/$/g, ''))}</button>`).join('')}</div>` : ''}`
            : `<small class="muted">${s.running ? (lan.length ? 'Thiếu thư viện segno để vẽ mã QR — nhập địa chỉ ở bên trái vào trình duyệt điện thoại.' : 'Máy này chưa kết nối mạng nội bộ (Wi-Fi / LAN).') : 'Bật giao diện web để hiện mã QR.'}</small>`}</section>
      </div>
      <section class="mcps-log"><div class="mcps-row"><h4>Thiết bị đang đăng nhập</h4><small class="muted">${s.clients ? `${s.clients} kết nối trực tiếp` : ''}</small>
          <span class="mcps-sp"></span>${s.sessions.length ? '<button class="btn ghost sm" type="button" data-wa-kick="">Đăng xuất tất cả</button>' : ''}</div>
        ${s.sessions.length ? `<table><thead><tr><th>Người dùng</th><th>Thiết bị</th><th>Địa chỉ</th><th>Đăng nhập</th><th>Dùng lần cuối</th><th></th></tr></thead><tbody>
          ${s.sessions.map(x => `<tr><td><b>${esc(x.user || '')}</b></td><td title="${esc(x.ua)}">${esc(device(x.ua))}</td><td>${esc(x.ip)}</td><td>${esc(x.created)}</td><td>${esc(x.last)}</td>
            <td><button class="btn ghost sm" type="button" data-wa-kick="${esc(x.id)}">Đăng xuất</button></td></tr>`).join('')}</tbody></table>`
          : '<small class="muted">Chưa có thiết bị nào.</small>'}</section>
      <section class="mcps-log"><div class="mcps-row"><h4>Nhật ký truy cập</h4><span class="mcps-sp"></span>
          ${s.log.length ? '<button class="btn ghost sm" type="button" data-wa-clear>Xoá nhật ký</button>' : ''}</div>
        ${s.log.length ? `<table><thead><tr><th>Giờ</th><th>Việc</th><th>Địa chỉ</th><th>Chi tiết</th></tr></thead><tbody>
          ${s.log.map(l => `<tr class="${l.kind === 'fail' || l.kind === 'locked' ? 'bad' : ''}"><td>${esc((l.at || '').slice(11))}</td><td>${esc(KIND[l.kind] || l.kind)}</td>
            <td>${esc(l.ip || '')}</td><td><small>${esc(l.detail || '')}</small></td></tr>`).join('')}</tbody></table>`
          : '<small class="muted">Chưa có gì.</small>'}</section></div>`;
    bind(el);
  }

  function bind(el) {
    const on = (sel, fn) => el.querySelectorAll(sel).forEach(b => { b.onclick = () => fn(b); });
    const apply = r => { if (r) { W.st = r.state; render(); } return r; };
    const tog = el.querySelector('[data-wa-on]');
    if (tog) {
      tog.onchange = async () => {
        const r = apply(await call('web_access_set', tog.checked, null));
        if (!r) { tog.checked = !tog.checked; return; }
        toast(r.state.running ? `Đã bật giao diện web · cổng ${r.state.port}` : 'Đã tắt giao diện web', 'ok');
      };
    }
    on('[data-wa-pw-save]', async () => {
      const a = el.querySelector('[data-wa-pw]').value, b = el.querySelector('[data-wa-pw2]').value;
      if (a.length < 6) { toast('Mật khẩu cần ít nhất 6 ký tự', 'error'); return; }
      if (a !== b) { toast('Hai lần nhập không khớp', 'error'); return; }
      if (W.st.has_password && W.st.sessions.some(x => x.user === 'admin') && !confirm('Đổi mật khẩu sẽ đăng xuất tài khoản admin ở mọi thiết bị. Tiếp tục?')) return;
      if (apply(await call('web_access_password', a))) toast('Đã lưu mật khẩu web', 'ok');
    });
    on('[data-wa-port-save]', async () => apply(await call('web_access_set', null, el.querySelector('[data-wa-port]').value)));
    on('[data-wa-copy]', async b => {
      const u = b.dataset.waCopy;
      try { await navigator.clipboard.writeText(u); toast('Đã chép địa chỉ', 'ok'); } catch { prompt('Chép địa chỉ này:', u); }
    });
    on('[data-wa-qr]', b => { W.qrIdx = Number(b.dataset.waQr) || 0; render(); });
    on('[data-wa-kick]', async b => {
      const sid = b.dataset.waKick;
      if (!sid && !confirm('Đăng xuất mọi thiết bị đang dùng giao diện web?')) return;
      const r = apply(await call('web_access_logout', sid));
      if (r) toast(`Đã đăng xuất ${r.result || 0} thiết bị`, 'ok');
    });
    on('[data-wa-clear]', async () => apply(await call('web_access_clear_log')));
    on('[data-wa-users]', () => window.navigate && window.navigate('users'));
  }

  async function update() {
    if (window.__VA_WEB) return;
    const el = box();
    if (!el || !el.offsetParent) return;
    // đang gõ mật khẩu / cổng → không vẽ lại (mất chữ đang gõ)
    if ([...el.querySelectorAll('[data-wa-pw],[data-wa-pw2],[data-wa-port]')].some(i => i === document.activeElement || (i.type === 'password' && i.value))) return;
    const r = await api('web_access_state').catch(() => null);
    if (r && r.ok) { W.st = r.state; render(); }
  }

  window.WebAccessUI = { show, update };
})();
