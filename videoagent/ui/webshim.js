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
    // 🖥 lệnh mở Chrome trên máy chủ (🔑 Đăng nhập model…) → xem & điều khiển ngay trên web
    if (body.result && body.result.rview) setTimeout(() => remoteView(body.result.rview), 0);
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
    rvButton(u);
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

  /* ---------------------------------------------------------------- 🖥 Màn hình từ xa (Chrome của máy chủ, chỉ Quản trị) */
  function rvButton(u) {
    let b = document.getElementById('webRv');
    if (!u || !u.admin) { if (b) b.remove(); return; }
    if (b) return;
    const top = document.querySelector('.topbar');
    if (!top) return;
    b = document.createElement('button');
    b.id = 'webRv';
    b.type = 'button';
    b.className = 'web-fb';
    b.title = 'Tình trạng máy chủ: đăng nhập profile model, Claude, ổ đĩa, tác vụ, Chrome đang mở (xem & điều khiển)';
    b.textContent = '🖥 Máy chủ';
    b.onclick = () => srvPanel();
    top.insertBefore(b, document.getElementById('webFb') || document.getElementById('webWho') || null);
  }

  const SRV_STATE = { ok: ['✅', 'Đã đăng nhập'], login: ['⚠️', 'Chưa đăng nhập'], unknown: ['❔', 'Chưa rõ'],
    error: ['❌', 'Lỗi kiểm tra'], busy: ['⏳', 'Đang bận'], '': ['·', 'Chưa kiểm tra'] };
  const ago = ts => {
    if (!ts) return '';
    const m = Math.round((Date.now() / 1000 - ts) / 60);
    return m < 1 ? 'vừa xong' : m < 60 ? `${m} phút trước` : m < 1440 ? `${Math.round(m / 60)} giờ trước` : `${Math.round(m / 1440)} ngày trước`;
  };
  const dur = s => (s < 3600 ? `${Math.round(s / 60)} phút` : s < 86400 ? `${Math.round(s / 3600)} giờ` : `${Math.round(s / 86400)} ngày`);
  const fail = err => ({ ok: false, error: String((err && err.message) || err) });

  /** 🖥 Tình trạng máy chủ (Quản trị): profile model + đăng nhập, Claude CLI, ổ đĩa, tác vụ, Chrome đang mở. */
  async function srvPanel() {
    if (document.querySelector('.web-srv')) return;
    const dlg = document.createElement('div');
    dlg.className = 'space-modal web-srv';
    dlg.innerHTML = '<div class="space-box">⏳ Đang đọc tình trạng máy chủ…</div>';
    document.body.appendChild(dlg);
    const onStatus = () => draw();
    const close = () => { document.removeEventListener('va-srv-status', onStatus); dlg.remove(); };
    dlg.addEventListener('click', e => { if (e.target === dlg) close(); });
    document.addEventListener('va-srv-status', onStatus);

    async function draw() {
      const r = await rpc('srv_status', []).catch(fail);
      if (!r || r.ok === false) { say((r && r.error) || 'Lỗi', 'error'); close(); return; }
      const s = r.status;
      const disks = (s.disks || []).map(d => `<span class="${d.low ? 'web-srv-bad' : ''}">${escH(d.drive)} còn ${d.free_gb}/${d.total_gb} GB${d.low ? ' ⚠️' : ''}</span>`).join(' · ');
      const prof = (s.profiles || []).map(p => `<div class="web-rvrow"><span><b>${escH(p.name)}</b>
          <small class="muted">${escH(p.busy ? `Đang chạy: ${p.busy}` : 'Rảnh')}</small>
          <span class="web-srv-sites">${(p.sites || []).map(x => {
            const [ic, txt] = SRV_STATE[x.state] || SRV_STATE.unknown;
            return `<span class="web-srv-site ${escH(x.state || 'none')}" title="${escH(`${txt}${x.at ? ` · ${ago(x.at)}` : ''}${x.note ? ` · ${x.note}` : ''}`)}">${ic} ${escH(x.label)}${x.state === 'login' || x.state === 'unknown'
              ? ` <button class="btn primary sm" type="button" data-srv-login="${escH(x.site)}" data-pid="${escH(p.id)}">🔑 Đăng nhập</button>` : ''}</span>`;
          }).join('') || '<small class="muted">chưa gán model</small>'}</span></span>
          <button class="btn ghost sm" type="button" data-srv-check="${escH(p.id)}" ${p.busy ? 'disabled' : ''}>Kiểm tra</button></div>`).join('');
      const chromes = (s.chromes || []).map(c => `<div class="web-rvrow"><span><b>${escH(c.name)}</b>
          <small class="muted">${escH(c.busy ? `Đang chạy: ${c.busy}` : 'Đang rảnh')}${(c.sites || []).length ? ` · ${escH(c.sites.join(', '))}` : ''}</small></span>
          <button class="btn primary sm" type="button" data-rv="${escH(c.id)}">Xem</button></div>`).join('');
      dlg.innerHTML = `<div class="space-box web-srvbox"><h3>🖥 Máy chủ <small class="muted">v${escH(s.version)} · chạy ${dur(s.uptime_s)}</small></h3>
        <div class="web-srvgrid">
          <span>🌐 Web</span><span>${s.web.sessions} phiên đăng nhập${s.ngrok.url ? ` · ngrok ${escH(s.ngrok.url)}` : ''}</span>
          <span>⚙️ Tác vụ</span><span>${s.tasks.running} đang chạy · ${s.tasks.queued} đang chờ</span>
          <span>🧠 Claude CLI</span><span class="${s.claude.logged_in ? '' : 'web-srv-bad'}">${s.claude.logged_in ? '✅ đã đăng nhập' : '⚠️ chưa đăng nhập — Quản trị đăng nhập 1 lần trên máy chủ (Remote Desktop → Cài đặt → 🖥 Máy chủ)'}</span>
          <span>💽 Ổ đĩa</span><span>${disks || '—'}</span>
          <span>🔁 Tự chạy</span><span>${s.autostart ? '✅ khi đăng nhập Windows' : '⚠️ chưa bật (Cài đặt → 🖥 Máy chủ trên máy chủ)'}${s.check_min ? ` · kiểm tra đăng nhập mỗi ${s.check_min} phút` : ''}</span>
        </div>
        <h4>Profile model <small class="muted">— kiểm tra chỉ mở trang, không gửi prompt (không tốn lượt)</small></h4>
        ${prof || '<p class="muted">Chưa có profile — Cài đặt → Profile trình duyệt.</p>'}
        <h4>Chrome đang mở <small class="muted">— xem & điều khiển khi trang đòi xác minh</small></h4>
        ${chromes || '<p class="muted">Không có Chrome nào đang mở.</p>'}
        <footer><button class="btn ghost sm" type="button" data-srv-all>Kiểm tra tất cả</button>
          <button class="btn ghost sm" type="button" data-srv-reload>↻</button>
          <button class="btn ghost sm" type="button" data-rv-close>Đóng</button></footer></div>`;
      dlg.querySelector('[data-rv-close]').onclick = close;
      dlg.querySelector('[data-srv-reload]').onclick = () => draw();
      const check = async id => {
        const res = await rpc('srv_check', [id]).catch(fail);
        say(res && res.ok !== false ? '⏳ Đang kiểm tra đăng nhập (mở Chrome của profile trên máy chủ)…' : (res && res.error) || 'Lỗi',
          res && res.ok !== false ? 'info' : 'error');
      };
      dlg.querySelector('[data-srv-all]').onclick = () => check('');
      dlg.querySelectorAll('[data-srv-check]').forEach(b => { b.onclick = () => check(b.dataset.srvCheck); });
      dlg.querySelectorAll('[data-srv-login]').forEach(b => {
        b.onclick = async () => {
          const res = await rpc('browser_login', [`${b.dataset.srvLogin}_browser`, b.dataset.pid]).catch(fail);
          if (!res || res.ok === false) say((res && res.error) || 'Lỗi', 'error');  // ok → rpc() tự mở Màn hình từ xa
        };
      });
      dlg.querySelectorAll('[data-rv]').forEach(b => {
        b.onclick = async () => {
          const res = await rpc('rview_open', [b.dataset.rv]).catch(fail);
          if (!res || res.ok === false) say((res && res.error) || 'Lỗi', 'error');  // ok → rpc() tự mở Màn hình từ xa
        };
      });
    }
    draw();
  }

  const RV_KEYS = new Set(['Enter', 'Backspace', 'Tab', 'Escape', 'Delete', 'ArrowLeft', 'ArrowUp', 'ArrowRight',
    'ArrowDown', 'Home', 'End', 'PageUp', 'PageDown']);
  function remoteView(id) {
    if (document.querySelector(`[data-rview="${id}"]`)) return;
    const dlg = document.createElement('div');
    dlg.className = 'space-modal web-rv';
    dlg.dataset.rview = id;
    dlg.innerHTML = `<div class="web-rvbox" role="dialog" aria-modal="true">
      <header><b data-rv-title>🖥 Màn hình từ xa</b><select data-rv-tabs title="Tab đang xem"></select>
        <span class="cv-sp" style="flex:1"></span>
        <button class="btn ghost sm" type="button" data-rv-nav="back" title="Lùi trang">←</button>
        <button class="btn ghost sm" type="button" data-rv-nav="reload" title="Tải lại trang">↻</button>
        <button class="btn primary sm" type="button" data-rv-done hidden>✓ Xong — lưu đăng nhập</button>
        <button class="btn ghost sm" type="button" data-rv-x>Đóng</button></header>
      <div class="web-rvscreen" tabindex="0"><img alt="" draggable="false"><p class="web-rvmsg">⏳ Đang mở Chrome trên máy chủ…</p></div>
      <small class="muted">Bấm vào ảnh rồi gõ / dán (Ctrl+V) như bình thường — thao tác chạy trên Chrome của máy chủ.
        Mật khẩu bạn gõ đi thẳng vào trang đăng nhập, app không lưu.</small></div>`;
    document.body.appendChild(dlg);
    const scr = dlg.querySelector('.web-rvscreen');
    const img = scr.querySelector('img');
    const msg = scr.querySelector('.web-rvmsg');
    const tabs = dlg.querySelector('[data-rv-tabs]');
    let seq = 0, alive = true, queue = [], timer = null, kind = '';
    const flush = () => {
      timer = null;
      if (!queue.length || !alive) return;
      const evs = queue; queue = [];
      rpc('rview_input', [id, evs]).catch(() => {});
    };
    const send = ev => { queue.push(ev); if (!timer) timer = setTimeout(flush, 60); };
    const stop = async done => {
      if (!alive) return;
      alive = false;
      flush();
      await rpc('rview_close', [id, !!done]).catch(() => {});
      dlg.remove();
      if (done) say('Đã lưu phiên đăng nhập trên máy chủ', 'ok');
    };
    dlg.querySelector('[data-rv-x]').onclick = () => stop(false);
    dlg.querySelector('[data-rv-done]').onclick = () => stop(true);
    dlg.querySelectorAll('[data-rv-nav]').forEach(b => { b.onclick = () => send({ t: 'nav', what: b.dataset.rvNav }); });
    tabs.onchange = () => send({ t: 'tab', id: tabs.value });
    const pos = e => {
      const r = img.getBoundingClientRect();
      return { x: Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), y: Math.min(1, Math.max(0, (e.clientY - r.top) / r.height)) };
    };
    const mods = e => ({ ctrl: e.ctrlKey, shift: e.shiftKey, alt: e.altKey, meta: e.metaKey });
    let down = false, lastMove = 0;
    img.addEventListener('pointerdown', e => {
      e.preventDefault(); scr.focus(); down = true;
      img.setPointerCapture(e.pointerId);
      send({ t: 'down', ...pos(e), ...mods(e), n: e.detail || 1 });
    });
    img.addEventListener('pointerup', e => { if (!down) return; down = false; send({ t: 'up', ...pos(e), ...mods(e), n: e.detail || 1 }); });
    img.addEventListener('pointermove', e => {
      const now = Date.now();
      if (now - lastMove < (down ? 40 : 150)) return;
      lastMove = now;
      send({ t: 'move', ...pos(e) });
    });
    img.addEventListener('wheel', e => { e.preventDefault(); send({ t: 'wheel', ...pos(e), dx: e.deltaX, dy: e.deltaY }); }, { passive: false });
    scr.addEventListener('keydown', e => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'v') return;  // dán: sự kiện paste gửi chữ
      if (RV_KEYS.has(e.key)) { e.preventDefault(); send({ t: 'key', key: e.key, ...mods(e) }); return; }
      if (e.key.length === 1) {
        e.preventDefault();
        if (e.ctrlKey || e.metaKey) send({ t: 'key', key: e.key, ctrl: true, shift: e.shiftKey });
        else send({ t: 'text', text: e.key });
      }
    });
    scr.addEventListener('paste', e => {
      const text = (e.clipboardData || window.clipboardData).getData('text');
      if (text) { e.preventDefault(); send({ t: 'text', text }); }
    });
    const poll = async () => {
      if (!alive) return;
      let r = null;
      try { r = await rpc('rview_frame', [id, seq]); } catch (err) { r = { ok: false, error: String(err.message || err) }; }
      if (!alive) return;
      const v = r && r.view;
      if (!r || r.ok === false || !v) {
        msg.textContent = `⚠ ${(r && r.error) || 'Mất kết nối màn hình từ xa'}`;
        msg.hidden = false;
        alive = false;
        return;
      }
      if (v.kind !== kind) {
        kind = v.kind;
        dlg.querySelector('[data-rv-done]').hidden = kind !== 'login';
        dlg.querySelector('[data-rv-title]').textContent = `🖥 ${v.title || 'Màn hình từ xa'}`;
      }
      if (v.jpeg) { img.src = `data:image/jpeg;base64,${v.jpeg}`; seq = v.seq; msg.hidden = true; }
      const opts = (v.tabs || []).map(t => `<option value="${escH(t.id)}" ${t.active ? 'selected' : ''}>${escH((t.title || t.url || 'Tab').slice(0, 60))}</option>`).join('');
      if (tabs.dataset.sig !== opts) { tabs.innerHTML = opts; tabs.dataset.sig = opts; tabs.hidden = (v.tabs || []).length < 2; }
      if (v.status === 'closed') {
        msg.textContent = v.error ? `⚠ ${v.error}` : (kind === 'login' ? '✓ Cửa sổ đăng nhập đã đóng — phiên đã lưu trên máy chủ' : 'Đã ngắt màn hình từ xa');
        msg.hidden = false;
        alive = false;
        return;
      }
      setTimeout(poll, v.jpeg ? 150 : 300);
    };
    poll();
    setTimeout(() => scr.focus(), 50);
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
