/* 🌐 Giao diện Web — chỉ nạp khi mở app bằng trình duyệt (app/web_access.py chèn trước app.js).
   Thay window.pywebview.api bằng lời gọi HTTP (/rpc/<hàm>), sự kiện evaluate_js bằng Server-Sent Events (/events),
   hộp chọn tệp của Windows (pick_files) bằng tải tệp lên (/web/upload), mở link ngoài bằng tab mới.
   Mọi màn hình của app chạy nguyên trạng. */
(() => {
  'use strict';
  if (window.pywebview) return;  // đang trong cửa sổ app thật
  window.__VA_WEB = true;
  document.documentElement.classList.add('va-web');

  // ngrok bản miễn phí chèn trang cảnh báo trước yêu cầu không có header này → lệnh gọi nền nhận HTML thay vì JSON
  const NG = { 'ngrok-skip-browser-warning': '1' };
  const toLogin = () => { location.href = '/login'; };
  const say = (msg, level) => { if (typeof window.toast === 'function') window.toast(msg, level); };

  async function rpc(name, args, files) {
    let res;
    try {
      res = await fetch(`/rpc/${encodeURIComponent(name)}`, {
        method: 'POST', credentials: 'same-origin',
        headers: { ...NG, 'Content-Type': 'application/json', 'X-VA': '1' },
        body: JSON.stringify(files === undefined ? { args } : { args, files }),
      });
    } catch (err) { throw new Error('Mất kết nối tới máy chạy app'); }
    if (res.status === 401) { toLogin(); throw new Error('Phiên đăng nhập đã hết — đăng nhập lại'); }
    let body;
    try { body = await res.json(); } catch { throw new Error(`Lỗi máy chủ (${res.status})`); }
    if (!body.ok) throw new Error(body.error || `Lỗi (${res.status})`);
    // 🖼 lệnh cần chọn tệp (VD: Canvas ⬆ Chọn ảnh): máy chủ không mở hộp chọn tệp → chọn trên trình duyệt, tải lên,
    // gọi lại đúng lệnh kèm tệp (huỷ chọn → gọi lại với danh sách rỗng = như bấm Huỷ trong app)
    if (body.pick && files === undefined) return rpc(name, args, await pickFiles(body.pick));
    if (body.note) setTimeout(() => say(body.note, 'warn'), 0);
    if (body.files && body.files.length) setTimeout(() => takeFiles(body.files), 0);
    return body.result;
  }

  /* ---------------------------------------------------------------- chọn tệp → tải lên */
  let KINDS = null;
  const kindsReady = fetch('/web/kinds', { credentials: 'same-origin', headers: NG })
    .then(r => (r.status === 401 ? (toLogin(), null) : r.json())).then(j => { KINDS = (j && j.kinds) || {}; })
    .catch(() => { KINDS = {}; });

  function progress(text) {
    let el = document.getElementById('webUpload');
    if (!text) { if (el) el.remove(); return; }
    if (!el) {
      el = document.createElement('div');
      el.id = 'webUpload';
      el.className = 'web-upload';
      document.body.appendChild(el);
    }
    el.textContent = text;
  }

  function upload(file, kind, idx, total) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', `/web/upload?kind=${encodeURIComponent(kind)}&name=${encodeURIComponent(file.name)}`);
      xhr.setRequestHeader('X-VA', '1');
      xhr.setRequestHeader('ngrok-skip-browser-warning', '1');
      xhr.setRequestHeader('Content-Type', 'application/octet-stream');
      xhr.upload.onprogress = e => {
        const pct = e.lengthComputable ? Math.round((e.loaded / e.total) * 100) : 0;
        progress(`⬆ Đang tải lên ${total > 1 ? `${idx + 1}/${total} · ` : ''}${file.name} — ${pct}%`);
      };
      xhr.onload = () => {
        if (xhr.status === 401) { toLogin(); return reject(new Error('Phiên đăng nhập đã hết')); }
        let j = null;
        try { j = JSON.parse(xhr.responseText); } catch { /* bỏ qua */ }
        if (j && j.ok) resolve(j.path); else reject(new Error((j && j.error) || `Tải lên lỗi (${xhr.status})`));
      };
      xhr.onerror = () => reject(new Error('Mất kết nối khi tải lên'));
      xhr.send(file);
    });
  }

  function pickFiles(kind) {
    return new Promise(resolve => {
      const go = () => {
        const info = KINDS && KINDS[kind];
        if (!info) return resolve([]);
        const input = document.createElement('input');
        input.type = 'file';
        input.multiple = !!info.multi;
        input.accept = info.exts.map(e => `.${e}`).join(',');
        input.style.display = 'none';
        document.body.appendChild(input);
        let done = false;
        const finish = v => { if (done) return; done = true; input.remove(); resolve(v); };
        input.addEventListener('cancel', () => finish([]));
        input.addEventListener('change', async () => {
          const files = [...(input.files || [])];
          if (!files.length) return finish([]);
          const out = [];
          try {
            for (let i = 0; i < files.length; i++) out.push(await upload(files[i], kind, i, files.length));
          } catch (err) { say(err.message, 'error'); }
          progress('');
          finish(out);
        });
        input.click();
      };
      if (KINDS) go(); else kindsReady.then(go);
    });
  }

  /* ---------------------------------------------------------------- 📥 tải tệp về / xem thư mục
     Lệnh "Mở video / Mở thư mục / Lưu…" trên máy chủ → máy chủ trả danh sách tệp / thư mục (đã kiểm đúng không gian
     của người đăng nhập) → tệp: trình duyệt tải về; thư mục: hộp "Tệp trong thư mục" (xem, tải từng tệp, vào thư mục con). */
  const fileUrl = (path, dl) => `/web/file?p=${encodeURIComponent(path)}${dl ? '&dl=1' : ''}`;
  const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const human = n => (n >= 1073741824 ? `${(n / 1073741824).toFixed(1)} GB` : n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB`
    : n >= 1024 ? `${Math.round(n / 1024)} KB` : `${n} B`);

  function download(path, name) {
    const a = document.createElement('a');
    a.href = fileUrl(path, true);
    a.download = name || '';
    a.rel = 'noopener';
    document.body.appendChild(a);
    a.click();
    a.remove();
    say(`📥 Đang tải về: ${name || 'tệp'}`, 'ok');
  }

  function takeFiles(files) {
    const dirs = files.filter(f => f.kind === 'dir');
    files.filter(f => f.kind === 'file').forEach(f => download(f.path, f.name));
    if (dirs.length) openFolder(dirs[0].path);
  }

  async function openFolder(path) {
    let box = document.getElementById('webFolder');
    if (!box) {
      box = document.createElement('div');
      box.id = 'webFolder';
      box.className = 'web-folder';
      box.innerHTML = `<div class="wfd-card" role="dialog" aria-modal="true">
        <div class="wfd-head"><button type="button" class="wfd-up" title="Lên thư mục cha">⬆</button>
          <div class="wfd-title"></div><button type="button" class="wfd-x" title="Đóng">✕</button></div>
        <div class="wfd-body"></div></div>`;
      document.body.appendChild(box);
      box.addEventListener('click', e => {
        if (e.target === box || e.target.closest('.wfd-x')) { box.remove(); return; }
        const up = e.target.closest('.wfd-up');
        if (up && up.dataset.p) return openFolder(up.dataset.p);
        const dir = e.target.closest('[data-dir]');
        if (dir) return openFolder(dir.dataset.dir);
        const dl = e.target.closest('[data-dl]');
        if (dl) return download(dl.dataset.dl, dl.dataset.name);
      });
      document.addEventListener('keydown', function onKey(e) {
        if (e.key === 'Escape') { const b = document.getElementById('webFolder'); if (b) b.remove(); document.removeEventListener('keydown', onKey); }
      });
    }
    const body = box.querySelector('.wfd-body');
    body.innerHTML = '<div class="wfd-empty">Đang đọc thư mục…</div>';
    let j;
    try {
      const r = await fetch(`/web/ls?p=${encodeURIComponent(path)}`, { credentials: 'same-origin', headers: NG });
      if (r.status === 401) return toLogin();
      j = await r.json();
    } catch { j = { ok: false, error: 'Mất kết nối tới máy chạy app' }; }
    if (!j.ok) { body.innerHTML = `<div class="wfd-empty">${esc(j.error || 'Không đọc được thư mục')}</div>`; return; }
    box.querySelector('.wfd-title').textContent = `📁 ${j.name}`;
    box.querySelector('.wfd-title').title = j.path;
    const up = box.querySelector('.wfd-up');
    up.disabled = !j.parent;
    up.dataset.p = j.parent || '';
    const dirs = j.dirs.map(d => `<button type="button" class="wfd-dir" data-dir="${esc(d.path)}">📁 ${esc(d.name)}</button>`).join('');
    const files = j.files.map(f => {
      const src = esc(fileUrl(f.path));
      const thumb = f.kind === 'image' ? `<img loading="lazy" src="${src}" alt="">`
        : f.kind === 'video' ? `<video preload="metadata" src="${src}#t=0.1" muted playsinline controls></video>`
          : f.kind === 'audio' ? `<audio preload="none" src="${src}" controls></audio>`
            : `<div class="wfd-ico">📄</div>`;
      return `<div class="wfd-file"><div class="wfd-thumb">${thumb}</div>
        <div class="wfd-name" title="${esc(f.name)}">${esc(f.name)}</div>
        <div class="wfd-meta">${human(f.size)} · ${new Date(f.mtime * 1000).toLocaleString('vi-VN')}</div>
        <div class="wfd-acts"><a class="wfd-open" href="${src}" target="_blank" rel="noopener">Xem</a>
        <button type="button" class="wfd-dl" data-dl="${esc(f.path)}" data-name="${esc(f.name)}">⬇ Tải về</button></div></div>`;
    }).join('');
    body.innerHTML = (dirs ? `<div class="wfd-dirs">${dirs}</div>` : '')
      + (files ? `<div class="wfd-grid">${files}</div>` : (dirs ? '' : '<div class="wfd-empty">Thư mục trống</div>'))
      + (j.more ? '<div class="wfd-empty">Thư mục có quá nhiều mục — chỉ hiện 3000 mục đầu</div>' : '');
  }
  window.__vaOpenFolder = openFolder;

  // 💾 Lưu phụ đề SRT: trình duyệt tự tạo tệp (không cần hộp thoại Lưu trên máy chủ)
  function saveText(text, name, type) {
    if (!String(text || '').trim()) return Promise.resolve({ ok: false, error: 'Chưa có nội dung SRT' });
    const blob = new Blob([String.fromCharCode(0xfeff) + String(text).split(String.fromCharCode(13)).join('')], { type: type || 'text/plain;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name || 'phu-de.srt';
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
    return Promise.resolve({ ok: true, path: a.download });
  }

  // 🎵 nhạc nền Muse: "Chọn thư mục" (máy chủ) → tải tệp nhạc lên thư mục nhạc nền của mình
  async function bgm(action, ...rest) {
    if (action !== 'pick') return rpc('mhub_bgm', [action, ...rest]);
    const paths = await pickFiles('audios');
    if (!paths.length) return { ok: false, error: '' };
    const r = await rpc('mhub_bgm_add', [paths]);
    if (r && r.ok) say(`🎵 Đã thêm ${r.added.length} tệp nhạc nền`, 'ok');
    return r;
  }

  const SPECIAL = {
    save_srt: (text, name) => saveText(text, name, 'application/x-subrip;charset=utf-8'),
    mhub_bgm: (action, ...rest) => bgm(action, ...rest),
    pick_files: kind => pickFiles(kind),
    // link ngoài → tab mới của trình duyệt (không mở Chrome trên máy chủ)
    open_url: url => { window.open(url, '_blank', 'noopener'); return Promise.resolve({ ok: true }); },
    win_info: () => Promise.resolve({ frameless: false, maximized: false, web: true }),
  };

  window.pywebview = {
    api: new Proxy({}, { get: (_, name) => (...args) => (SPECIAL[name] ? SPECIAL[name](...args) : rpc(String(name), args)) }),
  };

  /* ---------------------------------------------------------------- sự kiện thời gian thực */
  let es = null;
  let lost = false;
  let restarting = false;
  function connect() {
    es = new EventSource('/events');
    es.onopen = () => {
      if (restarting) { location.reload(); return; }
      if (lost) { lost = false; say('Đã kết nối lại máy chạy app', 'ok'); }
    };
    es.onmessage = e => {
      let msg;
      try { msg = JSON.parse(e.data); } catch { return; }
      if (msg && msg.event === 'server_restarting') {  // ⬆ máy chủ khởi động lại (cập nhật) → chờ rồi tải lại trang
        restarting = true;
        let o = document.getElementById('webRestart');
        if (!o) {
          o = document.createElement('div');
          o.id = 'webRestart';
          o.className = 'web-restart';
          document.body.appendChild(o);
        }
        o.textContent = `⬆ Máy chủ đang cập nhật${msg.data && msg.data.version ? ' lên ' + msg.data.version : ''} — trang tự tải lại khi xong…`;
      }
      if (typeof window.__onBackend === 'function') window.__onBackend(msg);
    };
    es.onerror = () => {
      lost = true;
      // phiên hết hạn → EventSource không báo mã lỗi: hỏi nhẹ /web/kinds để biết có cần đăng nhập lại
      fetch('/web/kinds', { credentials: 'same-origin', headers: NG }).then(r => { if (r.status === 401) { es.close(); toLogin(); } }).catch(() => {});
    };
  }

  /* ---------------------------------------------------------------- 👥 người đang đăng nhập + quyền */
  async function loadMe() {
    try {
      const r = await fetch('/web/me', { credentials: 'same-origin', headers: NG });
      if (r.status === 401) { toLogin(); return null; }
      const j = await r.json();
      return j && j.ok ? j.user : null;
    } catch { return null; }
  }

  function applyMe(u) {
    if (!u) return;
    window.__VA_USER = u;
    fbButton(u);
    const allowed = new Set(u.views || []);
    // màn ngoài quyền: ẩn khỏi thanh bên / thanh trên (máy chủ vẫn chặn lệnh của màn đó)
    document.querySelectorAll('.sb-item[data-view]').forEach(el => el.classList.toggle('hidden', !allowed.has(el.dataset.view)));
    const who = document.getElementById('webWho');
    if (who) {
      who.textContent = `👤 ${u.name}`;
      who.title = `${u.name} (${u.username}) — ${u.role_label}${u.admin ? '' : `
Lượt tạo hôm nay: ${u.today}${u.limits.daily ? `/${u.limits.daily}` : ''}`}`;
    }
  }

  window.__vaRefreshMe = async () => {
    const u = await loadMe();
    applyMe(u);
    const cur = document.querySelector('.sb-item.active[data-view]');
    if (u && cur && cur.classList.contains('hidden')) goFirst();
  };

  function goFirst() {
    const first = [...document.querySelectorAll('.sb-item[data-view]')]
      .find(el => !el.classList.contains('hidden') && !['folder', 'help'].includes(el.dataset.view));
    if (first) first.click();
  }

  /* ---------------------------------------------------------------- nút ☰ menu + Đăng xuất */
  function chrome() {
    const top = document.querySelector('.topbar');
    if (top && !document.getElementById('webMenuBtn')) {
      const menu = document.createElement('button');
      menu.id = 'webMenuBtn';
      menu.type = 'button';
      menu.className = 'web-menu-btn';
      menu.title = 'Menu chức năng';
      menu.textContent = '☰';
      menu.onclick = e => { e.stopPropagation(); document.body.classList.toggle('web-nav-open'); };
      top.insertBefore(menu, top.firstChild);
      const out = document.createElement('button');
      out.id = 'webLogout';
      out.type = 'button';
      out.className = 'web-logout';
      out.title = 'Đăng xuất khỏi giao diện web';
      out.textContent = '⎋ Đăng xuất';
      out.onclick = async () => {
        if (!confirm('Đăng xuất khỏi giao diện web?')) return;
        await fetch('/web/logout', { method: 'POST', headers: { ...NG, 'X-VA': '1' }, credentials: 'same-origin' }).catch(() => {});
        toLogin();
      };
      const who = document.createElement('span');
      who.id = 'webWho';
      who.className = 'web-who';
      top.insertBefore(who, out.parentNode === top ? out : null);
      top.appendChild(who);
      top.appendChild(out);
    }
    // chọn 1 mục ở thanh bên (màn hẹp) → đóng menu
    const side = document.getElementById('sidebar');
    if (side) side.addEventListener('click', e => { if (e.target.closest('[data-view]')) document.body.classList.remove('web-nav-open'); });
    document.addEventListener('click', e => {
      if (document.body.classList.contains('web-nav-open') && !e.target.closest('#sidebar')) document.body.classList.remove('web-nav-open');
    });
  }

  /* ---------------------------------------------------------------- 📣 Facebook của tôi: tự kết nối page mình quản lý */
  const escH = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
  function fbButton(u) {
    let b = document.getElementById('webFb');
    if (!u || !u.publish) { if (b) b.remove(); return; }  // cần quyền đăng / QC ở ít nhất 1 màn
    if (b) return;
    const top = document.querySelector('.topbar');
    const who = document.getElementById('webWho');
    if (!top) return;
    b = document.createElement('button');
    b.id = 'webFb';
    b.type = 'button';
    b.className = 'web-fb';
    b.title = 'Kết nối Facebook của bạn — page bạn quản lý được thêm và cấp cho bạn';
    b.textContent = '📣 Facebook';
    b.onclick = () => fbDialog();
    top.insertBefore(b, who || null);
  }

  async function fbDialog() {
    const dlg = document.createElement('div');
    dlg.className = 'space-modal';
    document.body.appendChild(dlg);
    const close = () => dlg.remove();
    const call = async (name, ...args) => {
      const r = await rpc(name, args).catch(err => ({ ok: false, error: String(err.message || err) }));
      if (!r || r.ok === false) { say((r && r.error) || 'Lỗi', 'error'); return null; }
      return r.me;
    };
    const draw = me => {
      const pages = me.pages || [];
      const exp = me.expires_at ? new Date(me.expires_at).toLocaleDateString('vi-VN') : '';
      dlg.innerHTML = `<form class="space-box web-fbbox"><h3>📣 Facebook của tôi</h3>
        ${me.connected ? `<div class="web-fbme">${me.user && me.user.picture ? `<img src="${escH(me.user.picture)}" alt="">` : ''}
            <div><b>${escH(me.user ? me.user.name : '')}</b><small class="muted">${exp ? `Token hết hạn ${escH(exp)}` : (me.long_lived ? 'Token dài hạn' : 'Token ngắn hạn (vài giờ)')}</small></div></div>
          ${(me.missing_permissions || []).length ? `<p class="warn-text">Token thiếu quyền: ${escH(me.missing_permissions.join(', '))} — tạo lại token có đủ quyền.</p>` : ''}
          <div class="web-fbpages">${pages.length ? pages.map(p => `<div class="web-fbpage">${p.picture ? `<img src="${escH(p.picture)}" alt="">` : '📣'}<span>${escH(p.name || p.id)}</span></div>`).join('')
    : '<small class="muted">Chưa có page nào.</small>'}</div>
          <small class="muted">Các page này đã được cấp cho bạn: chọn được ở Quản lý bài đăng, Canvas, Workflow, Chiến dịch, Quảng cáo…</small>`
    : `<p class="muted">Kết nối Facebook của bạn để thêm các <b>page bạn đang quản lý</b> — page được cấp cho riêng bạn (Quản trị có thể cấp thêm cho người khác).</p>
          <ol class="web-fbsteps"><li>Mở <a href="${escH(me.explorer_url)}" target="_blank" rel="noopener">Graph API Explorer</a>, đăng nhập Facebook của bạn.</li>
            <li>Thêm quyền: <code>${escH((me.required || []).join(', '))}</code> → <b>Generate Access Token</b>.</li>
            <li>Sao chép token (bắt đầu bằng EAA…) và dán vào ô dưới.</li></ol>
          ${me.can_extend ? '' : '<small class="warn-text">Máy chủ chưa nhập App ID / Secret → token chỉ dùng được vài giờ. Nhờ Quản trị nhập ở Cài đặt → Facebook · Meta.</small>'}`}
        ${me.connected ? '' : '<input name="tok" type="password" autocomplete="off" placeholder="Dán User Access Token (EAA…)">'}
        <footer>${me.connected ? '<button class="btn danger sm" type="button" data-fb="out">Ngắt kết nối</button><button class="btn ghost sm" type="button" data-fb="reload">⟳ Tải lại page</button>' : ''}
          <span style="flex:1"></span><button class="btn ghost sm" type="button" data-fb="close">Đóng</button>
          ${me.connected ? '' : '<button class="btn primary sm" type="submit">Kết nối</button>'}</footer></form>`;
      const f = dlg.querySelector('form');
      const busy = on => f.querySelectorAll('button').forEach(x => { x.disabled = on; });
      f.querySelector('[data-fb="close"]').onclick = close;
      const after = async me2 => { busy(false); if (me2) { draw(me2); if (window.__vaRefreshMe) window.__vaRefreshMe(); } };
      const out = f.querySelector('[data-fb="out"]');
      if (out) out.onclick = async () => {
        if (!confirm('Ngắt kết nối Facebook? Các page chỉ bạn thêm sẽ bị gỡ khỏi danh sách.')) return;
        busy(true); after(await call('fbme_logout'));
      };
      const rl = f.querySelector('[data-fb="reload"]');
      if (rl) rl.onclick = async () => { busy(true); const m = await call('fbme_reload'); if (m) say(`Đã tải ${m.pages.length} page`, 'ok'); after(m); };
      f.onsubmit = async e => {
        e.preventDefault();
        const tok = (f.querySelector('[name="tok"]') || {}).value || '';
        if (!tok.trim()) return;
        busy(true);
        const m = await call('fbme_connect', tok);
        if (m) say(`Đã kết nối — ${m.pages.length} page`, 'ok');
        after(m);
      };
    };
    dlg.innerHTML = '<div class="space-box">⏳ Đang tải…</div>';
    dlg.addEventListener('click', e => { if (e.target === dlg) close(); });
    const me = await call('fbme_state');
    if (me) draw(me); else close();
  }

  const meReady = loadMe();
  window.addEventListener('DOMContentLoaded', async () => {
    chrome();
    applyMe(await meReady);  // ẩn màn ngoài quyền TRƯỚC khi app khởi động
    connect();
    window.dispatchEvent(new Event('pywebviewready'));
    // app mở màn mặc định (Tạo video) — tài khoản không có màn đó → chuyển sang màn đầu tiên được dùng
    const u = window.__VA_USER;
    if (u && !(u.views || []).includes('create')) {
      const t0 = Date.now();
      const wait = () => {
        const v = document.getElementById('sbVersion');
        if (v && v.textContent.startsWith('v')) goFirst();
        else if (Date.now() - t0 < 60000) setTimeout(wait, 200);
      };
      wait();
    }
  });
})();
