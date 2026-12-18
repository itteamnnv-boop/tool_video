/* ⬆ Cập nhật trong app (app/updater.py, app/api/update.py): nút ⬆ trên thanh trên cùng khi có bản mới, hộp cập nhật
   (ghi chú thay đổi, tải phần thay đổi, Cập nhật & khởi động lại), mục "⬆ Kiểm tra cập nhật" trong menu ▾.
   Chỉ cửa sổ app / Quản trị web. Helper của app.js: $, api, esc, toast. */
(() => {
  'use strict';

  const U = { st: null, open: false };
  const allowed = () => !window.__VA_WEB || !!(window.__VA_USER && window.__VA_USER.admin);

  async function call(name, ...args) {
    try {
      const r = await api(name, ...args);
      if (!r || r.ok === false) { toast((r && r.error) || 'Lỗi', 'error'); return null; }
      if (r.state) U.st = r.state;
      return r;
    } catch (err) { toast(String(err.message || err), 'error'); return null; }
  }

  function badge() {
    let b = document.getElementById('updateBtn');
    const s = U.st;
    const show = allowed() && s && (s.state === 'available' || s.state === 'downloading' || s.state === 'ready');
    if (!show) { if (b) b.remove(); return; }
    if (!b) {
      b = document.createElement('button');
      b.id = 'updateBtn';
      b.type = 'button';
      b.className = 'upd-badge';
      b.onclick = () => open(false);
      const anchor = document.getElementById('refreshBtn');
      if (anchor && anchor.parentNode) anchor.parentNode.insertBefore(b, anchor);
      else document.querySelector('.topbar')?.appendChild(b);
    }
    b.textContent = s.state === 'ready' ? `⬆ ${s.latest} sẵn sàng` : `⬆ ${s.latest}`;
    b.title = s.state === 'ready' ? 'Đã tải xong — bấm để cập nhật & khởi động lại' : `Có bản mới ${s.latest} — bấm để xem`;
  }

  function body() {
    const s = U.st || {};
    if (!s.supported) {
      return `<p class="muted">Đang chạy từ mã nguồn — cập nhật trong app chỉ dùng cho bản đã cài (VideoAgent.exe).</p>
        <footer><span class="upd-sp"></span><button class="btn ghost sm" type="button" data-u="close">Đóng</button></footer>`;
    }
    const pct = s.need_mb ? Math.min(100, Math.round((s.done_mb / s.need_mb) * 100)) : 0;
    const head = `<div class="upd-ver"><span>Đang dùng <b>${esc(s.current)}</b></span>
      ${s.latest ? `<span>Mới nhất <b>${esc(s.latest)}</b>${s.date ? ` <small class="muted">· ${esc(s.date)}</small>` : ''}</span>` : ''}
      ${s.checked ? `<small class="muted">kiểm tra lúc ${esc(s.checked)}</small>` : ''}</div>`;
    const newer = s.latest && s.latest !== s.current;
    let main = '';
    if (s.state === 'checking') main = '<p>Đang kiểm tra…</p>';
    else if (s.state === 'latest') main = '<p class="upd-ok">✓ Đang dùng bản mới nhất.</p>';
    else if (s.state === 'error') main = `<p class="upd-err">⚠ ${esc(s.error)}</p>`;
    else if (s.state === 'restarting') main = '<p>Đang áp dụng bản mới và khởi động lại…</p>';
    if (newer && s.notes && ['available', 'downloading', 'ready', 'error'].includes(s.state)) {
      main += `<div class="upd-notes"><b>Thay đổi trong bản ${esc(s.latest)}</b><pre>${esc(s.notes)}</pre></div>`;
    }
    if (s.state === 'downloading') {
      main += `<div class="upd-bar"><i style="width:${pct}%"></i></div>
        <small class="muted">${s.files ? `${s.files} tệp thay đổi · ` : ''}${esc(s.done_mb)} / ${esc(s.need_mb)} MB</small>`;
    }
    if (s.state === 'ready') main += `<p class="upd-ok">✓ Đã tải xong${s.files ? ` ${s.files} tệp thay đổi (${esc(s.need_mb)} MB)` : ''} — sẵn sàng cập nhật.</p>`;
    const acts = [];
    if (!['checking', 'downloading', 'restarting'].includes(s.state)) acts.push('<button class="btn ghost sm" type="button" data-u="check">Kiểm tra lại</button>');
    if (s.state === 'available' || (s.state === 'error' && newer && !s.ready)) acts.push('<button class="btn primary sm" type="button" data-u="download">⬇ Tải bản mới</button>');
    if (s.state === 'downloading') acts.push('<button class="btn ghost sm" type="button" data-u="cancel">Dừng tải</button>');
    if (s.state === 'ready') acts.push('<button class="btn primary sm" type="button" data-u="apply">⬆ Cập nhật &amp; khởi động lại</button>');
    return `${head}${main}
      <label class="upd-auto"><input type="checkbox" data-u="auto" ${s.auto ? 'checked' : ''}> Tự kiểm tra bản mới (khi mở app + mỗi 6 giờ)</label>
      <small class="muted">Chỉ tải tệp thay đổi, có chữ ký số — bản cập nhật không do bạn phát hành sẽ bị từ chối. Bản mới không mở được → tự trả về bản cũ. Dữ liệu, tài khoản, cài đặt giữ nguyên.</small>
      <footer>${acts.join('')}<span class="upd-sp"></span><button class="btn ghost sm" type="button" data-u="close">Đóng</button></footer>`;
  }

  function poll() {  // đang tải: hỏi trạng thái mỗi giây (không phụ thuộc sự kiện — lỡ 1 sự kiện vẫn cập nhật đúng)
    const busy = U.st && (U.st.state === 'downloading' || U.st.state === 'checking');
    if (busy && !U.timer) {
      U.timer = setInterval(async () => {
        const r = await api('update_state').catch(() => null);
        if (r && r.ok) { U.st = r.state; render(); }
      }, 1000);
    } else if (!busy && U.timer) {
      clearInterval(U.timer);
      U.timer = 0;
    }
  }

  function render() {
    poll();
    badge();
    const dlg = document.getElementById('updateModal');
    if (!dlg) return;
    dlg.querySelector('.upd-box').innerHTML = `<h3>⬆ Cập nhật ứng dụng</h3>${body()}`;
    bind(dlg);
  }

  function bind(dlg) {
    dlg.querySelectorAll('[data-u]').forEach(el => {
      const k = el.dataset.u;
      if (k === 'auto') { el.onchange = async () => { await call('update_settings', el.checked, null); render(); }; return; }
      el.onclick = async () => {
        if (k === 'close') { close(); return; }
        if (k === 'check') { U.st = { ...(U.st || {}), state: 'checking' }; render(); await call('update_check'); render(); return; }
        if (k === 'download') { await call('update_download'); render(); return; }
        if (k === 'cancel') { await call('update_cancel'); render(); return; }
        if (k === 'apply') {
          let busy = { items: [] };
          try { busy = await api('app_busy'); } catch { /* vẫn cho cập nhật */ }
          const items = (busy && busy.items) || [];
          const msg = `Cập nhật lên bản ${U.st.latest} và khởi động lại app?` + (items.length
            ? `\n\nĐang có ${items.length} việc chạy — sẽ bị DỪNG:\n• ${items.join('\n• ')}` : '');
          if (!confirm(msg)) return;
          const r = await call('update_apply');
          if (r) toast(`Đang cập nhật lên ${U.st.latest} — app sẽ tự mở lại`, 'ok');
          render();
        }
      };
    });
  }

  async function open(check) {
    if (!allowed()) return;
    let dlg = document.getElementById('updateModal');
    if (!dlg) {
      dlg = document.createElement('div');
      dlg.id = 'updateModal';
      dlg.className = 'upd-modal';
      dlg.innerHTML = '<div class="upd-box"></div>';
      dlg.addEventListener('click', e => { if (e.target === dlg) close(); });
      document.body.appendChild(dlg);
    }
    U.open = true;
    if (!U.st) await call('update_state');
    render();
    if (check && U.st && U.st.supported && !['downloading', 'ready', 'restarting'].includes(U.st.state)) {
      U.st = { ...U.st, state: 'checking' };
      render();
      await call('update_check');
      render();
    }
  }

  function close() {
    U.open = false;
    const dlg = document.getElementById('updateModal');
    if (dlg) dlg.remove();
  }

  async function boot() {
    if (!allowed()) return;
    const r = await api('update_boot').catch(() => null);
    if (!r || !r.ok) return;
    U.st = r.state;
    if (r.updated_from) toast(`Đã cập nhật lên bản ${r.state.current} (từ ${r.updated_from})`, 'ok');
    if (r.rolled_back) toast(`⚠ Cập nhật không thành công: ${r.rolled_back}`, 'error');
    badge();
  }

  function update(state) {
    if (state) U.st = state;
    render();
  }

  window.UpdateUI = { allowed, open, boot, update };
})();
