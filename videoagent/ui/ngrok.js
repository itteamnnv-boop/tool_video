/* 🌍 Truy cập từ Internet (ngrok) — khung dưới 🌐 Giao diện Web trong màn Kết nối MCP (app/ngrok_tunnel.py):
   authtoken (chỉ gửi lên, không bao giờ hiện lại), tên miền cố định, tự mở khi mở app, bật / tắt, đường dẫn công khai + QR,
   nhật ký. Mở từ trình duyệt (window.__VA_WEB) → không hiện. Helper của app.js: $, api, esc, toast, navigate. */
(() => {
  'use strict';

  const N = { st: null };
  const box = () => $('#ngrokBox');

  async function call(name, ...args) {
    try {
      const res = await api(name, ...args);
      if (res && res.ok === false && res.locked) {
        return (await window.requireAdmin('cấu hình ngrok')) ? call(name, ...args) : null;
      }
      if (!res || res.ok === false) { toast((res && res.error) || 'Lỗi', 'error'); if (res && res.state) N.st = res.state; return null; }
      return res;
    } catch (err) { toast(String(err.message || err), 'error'); return null; }
  }

  async function show() {
    const el = box();
    if (!el) return;
    if (window.__VA_WEB) { el.innerHTML = ''; return; }
    const r = await call('ngrok_state');
    if (r) N.st = r.state;
    render();
  }

  function render() {
    const el = box();
    if (!el || !N.st || window.__VA_WEB) return;
    const s = N.st;
    const ready = s.installed && s.has_token && s.web_port;
    const [cls, label] = s.running ? (s.url ? ['on', 'Đang mở ra Internet'] : ['off', 'Đang kết nối…']) : s.error ? ['err', 'Lỗi'] : ['off', 'Đang tắt'];
    const need = !s.installed ? 'Chưa cài ngrok — <a href="#" data-ng-setup>cài ở 🧰 Cài đặt công cụ</a>'
      : !s.web_port ? 'Bật 🌐 Giao diện Web ở trên trước'
        : !s.has_token ? 'Dán authtoken bên dưới trước' : '';
    el.innerHTML = `<div class="mcps ngk">
      <header><span class="mcps-ic">🌍</span><div><h3>Truy cập từ Internet (ngrok)</h3>
        <small class="muted">Mở Giao diện Web ra Internet có https — dùng app từ ngoài công ty / 4G. Vẫn phải đăng nhập tài khoản; chỉ cổng Giao diện Web được mở (MCP và cổng nội bộ khác thì không).</small></div>
        <span class="mcps-sp"></span><span class="mcps-pill ${cls}"><i></i>${esc(label)}</span>
        <label class="mcps-switch" title="${ready ? 'Bật / tắt truy cập từ Internet' : 'Chưa đủ điều kiện'}"><input type="checkbox" data-ng-on ${s.running ? 'checked' : ''} ${ready || s.running ? '' : 'disabled'}><i></i></label></header>
      ${need ? `<div class="ngk-need">⚠ ${need}</div>` : ''}
      ${s.error ? `<div class="mcps-err">⚠ ${esc(s.error)}</div>` : ''}
      <div class="mcps-grid">
        <section><h4>1. Authtoken ${s.has_token ? '<span class="wa-ok">✓ đã có</span>' : '<span class="wa-need">chưa có</span>'}</h4>
          <div class="wa-pw"><input type="password" data-ng-token placeholder="${s.has_token ? 'Dán token mới để thay' : 'Dán authtoken ngrok'}" autocomplete="off">
            <button class="btn ${s.has_token ? 'ghost' : 'primary'} sm" type="button" data-ng-token-save>Lưu</button>
            ${s.has_token ? '<button class="btn ghost sm" type="button" data-ng-token-clear>Xoá</button>' : ''}</div>
          <small class="muted">Lấy ở dashboard ngrok → <b>Your Authtoken</b>. Token chỉ lưu trên máy này, không hiện lại trên giao diện.</small>
          <h4 class="wa-h">2. Tên miền cố định</h4>
          <div class="wa-pw"><input data-ng-domain value="${esc(s.domain)}" placeholder="vd: ten-cua-ban.ngrok-free.app">
            <button class="btn ghost sm" type="button" data-ng-domain-save>Lưu</button></div>
          <small class="muted">Dashboard ngrok → <b>Domains</b> (tài khoản miễn phí có 1 tên miền cố định). Bỏ trống = đường dẫn ngẫu nhiên mỗi lần mở.</small>
          <label class="upd-auto"><input type="checkbox" data-ng-auto ${s.auto ? 'checked' : ''}> Tự mở ngrok khi mở app (khi Giao diện Web đang bật)</label>
          ${s.installed ? `<small class="muted">ngrok ${esc(s.version || '')}</small>` : ''}</section>
        <section class="wa-qrbox"><h4>Đường dẫn công khai</h4>
          ${s.url ? `<code class="ngk-url">${esc(s.url)}</code>
            <div class="mcps-row"><button class="btn ghost sm" type="button" data-ng-copy>📋 Chép</button><button class="btn ghost sm" type="button" data-ng-open>↗ Mở thử</button></div>
            ${s.qr ? `<div class="wa-qr">${s.qr}</div>` : ''}
            <small class="muted">Lần đầu mở, ngrok miễn phí hiện trang cảnh báo — bấm <b>Visit Site</b> rồi đăng nhập bình thường.</small>`
            : `<small class="muted">${s.running ? 'Đang chờ ngrok…' : 'Bật công tắc để mở.'}</small>`}</section>
      </div>
      <section class="mcps-log"><div class="mcps-row"><h4>Nhật ký</h4></div>
        ${s.log.length ? `<table><tbody>${s.log.map(l => `<tr><td>${esc(l.at)}</td><td>${esc(l.text)}</td></tr>`).join('')}</tbody></table>` : '<small class="muted">Chưa có gì.</small>'}</section></div>`;
    bind(el);
  }

  function bind(el) {
    const on = (sel, fn) => el.querySelectorAll(sel).forEach(b => { b.onclick = e => { e.preventDefault(); fn(b); }; });
    const apply = r => { if (r) { N.st = r.state; render(); } return r; };
    const tog = el.querySelector('[data-ng-on]');
    if (tog) {
      tog.onchange = async () => {
        tog.disabled = true;
        const r = apply(await call('ngrok_set', tog.checked));
        if (!r) { render(); return; }
        if (r.state.url) toast(`Đã mở ra Internet: ${r.state.url}`, 'ok');
        else if (!r.state.running) toast('Đã tắt truy cập từ Internet', 'ok');
      };
    }
    on('[data-ng-token-save]', async () => {
      const inp = el.querySelector('[data-ng-token]');
      const v = inp.value.trim();
      if (!v) { toast('Dán authtoken trước', 'error'); return; }
      const r = await call('ngrok_token', v);
      inp.value = '';
      if (apply(r)) toast('Đã lưu authtoken', 'ok');
    });
    on('[data-ng-token-clear]', async () => {
      if (!confirm('Xoá authtoken ngrok khỏi máy này? (ngrok đang mở sẽ tắt)')) return;
      apply(await call('ngrok_clear_token'));
    });
    on('[data-ng-domain-save]', async () => {
      if (apply(await call('ngrok_save', el.querySelector('[data-ng-domain]').value, null))) toast('Đã lưu tên miền', 'ok');
    });
    const auto = el.querySelector('[data-ng-auto]');
    if (auto) auto.onchange = async () => apply(await call('ngrok_save', null, auto.checked));
    on('[data-ng-copy]', async () => {
      try { await navigator.clipboard.writeText(N.st.url); toast('Đã chép đường dẫn', 'ok'); } catch { prompt('Chép đường dẫn này:', N.st.url); }
    });
    on('[data-ng-open]', () => api('open_url', N.st.url));
    on('[data-ng-setup]', () => window.navigate && window.navigate('setup'));
  }

  async function update() {
    if (window.__VA_WEB) return;
    const el = box();
    if (!el || !el.offsetParent) return;
    const typing = [...el.querySelectorAll('[data-ng-token],[data-ng-domain]')]
      .some(i => i === document.activeElement || (i.dataset.ngToken !== undefined && i.value));
    if (typing) return;  // đang gõ token / tên miền → không vẽ lại (mất chữ đang gõ)
    const r = await api('ngrok_state').catch(() => null);
    if (r && r.ok) { N.st = r.state; render(); }
  }

  window.NgrokUI = { show, update };
})();
