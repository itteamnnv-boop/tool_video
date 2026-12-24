/* 📝💰📜 Duyệt bài + Duyệt chi quảng cáo + Nhật ký thao tác — màn Quản trị (app/post_review.py, app/ad_spend.py, app/audit.py).
   - Duyệt bài: bài Chờ duyệt của mọi tài khoản; Duyệt & đăng (đúng Fanpage + thời điểm người gửi chọn, đổi được) / Từ chối;
     công tắc "Mọi Fanpage phải duyệt" + page miễn duyệt (thử nghiệm).
   - Duyệt chi: yêu cầu bật quảng cáo / tăng ngân sách chờ Quản trị duyệt; công tắc "Chỉ tạo tạm dừng — khoá chi";
     trần ngân sách VND/ngày.
   - Nhật ký: lọc theo tháng / người / loại / từ khoá, kiểm chuỗi băm (phát hiện sửa / xoá dòng), xuất CSV.
   Helper của app.js: $, api, esc, toast. */
(() => {
  'use strict';

  const S = { tab: 'posts', spend: null, posts: null, open: '', log: null, f: { month: '', user: '', kind: '', query: '' },
              brand: null, bdraft: null, bdirty: false };
  const RV_WHEN = { now: '➤ Đăng ngay', app: '⏰ App tự đăng lúc…', at: '🗓 Hẹn giờ trên Facebook lúc…' };
  const localInput = sec => { const d = new Date(sec * 1000); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };
  const body = () => $('#auditBody');
  const KINDS = { '': 'Tất cả', ads: 'Quảng cáo', publish: 'Đăng bài', spend: 'Tốn lượt AI', admin: 'Quản trị',
                  login: 'Đăng nhập Web', fail: 'Lỗi / bị từ chối' };
  const VIA = { web: '🌐 Web', app: '🖥 Máy chủ', mcp: '🔌 MCP', auto: '⚙ Tự động' };
  const money = v => (v === null || v === undefined || v === '') ? '' : Number(v).toLocaleString('vi-VN') + 'đ';
  const isAdmin = () => !window.__VA_USER || !!window.__VA_USER.admin;
  const when = (s, a = 0, b = 16) => esc((s || '').replace('T', ' ').slice(a, b));
  // ảnh / video bài Chờ duyệt của tài khoản khác (url đã có ?v=… → nối thêm bằng &)
  const mUrl = (m, sp, extra = '') => `${m.url}${m.url.includes('?') ? '&' : '?'}sp=${encodeURIComponent(sp || '')}${extra}`;
  const hasMedia = p => !['text', 'link'].includes(p.kind) && (p.media || []).length > 0;

  async function call(name, ...args) {
    try {
      const r = await api(name, ...args);
      if (!r || r.ok === false) { toast((r && r.error) || 'Lỗi', 'error'); return null; }
      return r;
    } catch (err) { toast(String(err), 'error'); return null; }
  }

  async function show() {
    await Promise.all([loadSpend(), loadPosts()]);
    if (S.tab === 'log') await loadLog();
    render();
  }

  async function loadPosts(quiet) {
    const r = quiet ? await api('admin_post_pending').catch(() => null) : await call('admin_post_pending');
    if (r && r.ok !== false) S.posts = r;
    badge();
  }

  async function loadSpend(quiet) {
    const r = quiet ? await api('admin_spend_state').catch(() => null) : await call('admin_spend_state');
    if (r && r.ok !== false) S.spend = r;
    badge();
  }

  async function loadLog() {
    const f = S.f;
    const r = await call('admin_audit_list', f.month, f.user, f.query, f.kind, 500);
    if (r) { S.log = r; if (!f.month && r.verify) f.month = r.verify.month; }
  }

  const pendingCount = () => (S.spend ? S.spend.requests.filter(x => x.status === 'pending').length : 0);
  const postCount = () => (S.posts ? S.posts.posts.length : 0);

  function badge() {
    const b = $('#sbSpendCount');
    const n = pendingCount() + postCount();
    if (b) { b.textContent = n; b.classList.toggle('hidden', !n); b.title = `${postCount()} bài chờ duyệt · ${pendingCount()} yêu cầu duyệt chi`; }
  }

  /* ---------------------------------------------------------------- vẽ */
  function render() {
    const el = body();
    if (!el) return;
    el.innerHTML = `
      <div class="aud-head"><h3>📝 Duyệt & 📜 Nhật ký</h3>
        <div class="aud-tabs">
          <button type="button" class="${S.tab === 'posts' ? 'on' : ''}" data-aud-tab="posts">Duyệt bài đăng${postCount() ? ` <b>${postCount()}</b>` : ''}</button>
          <button type="button" class="${S.tab === 'spend' ? 'on' : ''}" data-aud-tab="spend">Duyệt chi quảng cáo${pendingCount() ? ` <b>${pendingCount()}</b>` : ''}</button>
          <button type="button" class="${S.tab === 'log' ? 'on' : ''}" data-aud-tab="log">Nhật ký thao tác</button>
          <button type="button" class="${S.tab === 'brand' ? 'on' : ''}" data-aud-tab="brand">🏷 Danh mục sản phẩm</button>
        </div></div>
      ${S.tab === 'posts' ? postsHtml() : S.tab === 'spend' ? spendHtml() : S.tab === 'brand' ? brandHtml() : logHtml()}`;
    bind(el);
  }

  const keyOf = p => `${p.space}|${p.id}`;

  function postsHtml() {
    const d = S.posts;
    if (!d) return '<div class="muted">Đang tải…</div>';
    const rv = d.review || { all: true, off: [] };
    const off = new Set((rv.off || []).map(String));
    const cards = d.posts.map(p => {
      const r = p.review || {};
      const m = (p.media || [])[0];
      const open = S.open === keyOf(p);
      return `<div class="aud-post ${open ? 'open' : ''}" data-rv-key="${esc(keyOf(p))}">
        ${m && m.exists ? `${m.video ? `<video class="aud-thumb" src="${esc(mUrl(m, p.space))}" muted preload="metadata"></video>` : `<img class="aud-thumb" src="${esc(mUrl(m, p.space, '&thumb=240'))}" alt="" loading="lazy">`}` : `<div class="aud-thumb text">${esc((p.caption || p.title || '').slice(0, 60))}</div>`}
        <div class="aud-pbody">
          <div class="aud-ptags"><span class="aud-chip pending">Chờ duyệt</span><span>${esc(p.type_label || '')}</span>
            <span>👤 ${esc(p.space || 'Máy chủ')}</span><span>${esc(p.source_label || '')}${r.from ? ' · ' + esc(r.from) : ''}</span>
            ${p.brand ? `<span class="aud-chip approved" title="Chữ đóng từ danh mục chung">🏷 ${esc(p.brand.product || p.brand.company || 'Nhãn AI')}${p.brand.missing ? ` · ${p.brand.missing} tệp chưa chèn` : ''}</span>`
              : hasMedia(p) ? '<span class="aud-chip pending" title="Chữ trên hình (nếu có) do AI tạo — soát kỹ">Chưa chèn tên SP</span>' : ''}</div>
          <b>${esc(p.title || '')}</b>
          <p class="aud-cap-text">${esc(p.caption || '(không có chữ)')}</p>
          <small>Gửi bởi ${esc(r.by || '')} · ${esc(r.requested_at || '')} → ${esc((r.pages || []).join(', ') || 'chưa chọn Fanpage')} · ${esc(RV_WHEN[r.when] || '')}${r.when_text ? ' ' + esc(r.when_text) : ''}</small>
          ${p.media && p.media.length > 1 ? `<small>${p.media.length} ảnh / video</small>` : ''}
          ${open ? approveForm(p, d) : `<div class="aud-pact">
            <button class="btn primary sm" type="button" data-rv-open>✓ Duyệt &amp; đăng…</button>
            <button class="btn ghost sm" type="button" data-rv-no>✗ Từ chối</button></div>`}
        </div></div>`;
    }).join('');
    return `
      <div class="aud-cfg">
        <label class="aud-lock"><input type="checkbox" data-rv-all ${rv.all ? 'checked' : ''}>
          <span><b>📝 Mọi Fanpage phải Quản trị duyệt bài</b><small>Bật: bài từ người dùng thường, Claude / Codex (MCP), Workflow / Canvas tự đăng, Chiến dịch, lịch cũ… đều vào Chờ duyệt — Quản trị duyệt mới lên Facebook. Quản trị tự đăng không cần chờ.</small></span></label>
        ${rv.all && d.pages.length ? `<details class="aud-off"><summary>Page miễn duyệt (page thử nghiệm) — ${off.size}</summary>
          <div class="aud-off-list">${d.pages.map(pg => `<label class="check"><input type="checkbox" data-rv-off="${esc(pg.id)}" ${off.has(String(pg.id)) ? 'checked' : ''}> ${esc(pg.name)}</label>`).join('')}</div></details>` : ''}
      </div>
      ${cards ? `<div class="aud-posts">${cards}</div>` : '<div class="aud-empty">Không có bài nào chờ duyệt.</div>'}`;
  }

  function approveForm(p, d) {
    const r = p.review || {};
    const f = S.form || {};
    const pages = d.pages.filter(pg => pg.connected);
    const canAt = (d.schedulable || []).includes(p.kind);
    const nextHour = Math.ceil(Date.now() / 3600000) * 3600 + 3600;
    const media = (p.media || []).filter(m => m.exists);
    return `<div class="aud-form">
      ${hasMedia(p) ? `<div class="aud-gallery">${media.map(m => m.video ? `<video src="${esc(mUrl(m, p.space))}" controls preload="metadata"></video>`
        : `<img src="${esc(mUrl(m, p.space, '&thumb=1024'))}" alt="" loading="lazy">`).join('')}</div>
      <label class="check aud-textok"><input type="checkbox" data-rv-text ${f.text ? 'checked' : ''}>
        <span><b>👁 Đã soát chữ trên hình</b> — tên công ty, tên sản phẩm đúng chính tả; không còn chữ sai do AI vẽ</span></label>` : ''}
      <div class="aud-off-list">${pages.map(pg => `<label class="check"><input type="checkbox" data-rv-page="${esc(pg.id)}" ${f.pages.has(String(pg.id)) ? 'checked' : ''}> ${esc(pg.name)}</label>`).join('')
        || '<span class="warn-text">Chưa có Fanpage nào bật Kết nối</span>'}</div>
      <div class="aud-whens">${Object.entries(RV_WHEN).map(([k, t]) => `<label class="check"><input type="radio" name="rvWhen" value="${k}" ${f.when === k ? 'checked' : ''} ${k === 'at' && !canAt ? 'disabled' : ''}> ${t}</label>`).join('')}
        ${f.when !== 'now' ? `<input type="datetime-local" data-rv-at value="${esc(f.at || localInput(r.at || nextHour))}">` : ''}</div>
      <div class="aud-pact">
        <button class="btn primary sm" type="button" data-rv-ok>✓ Xác nhận duyệt</button>
        <button class="btn ghost sm" type="button" data-rv-cancel>Huỷ</button></div></div>`;
  }

  /* ---------------------------------------------------------------- 🏷 danh mục sản phẩm chung (app/brand_catalog.py) */
  async function loadBrand() {
    const r = await call('brand_catalog_get');
    if (r) setBrand(r.catalog);
  }

  function setBrand(c) {
    S.brand = c;
    S.bdraft = { company: c.company || '', ai_label_default: c.ai_label_default !== false, ai_label_text: c.ai_label_text || 'Có sử dụng AI',
                 products: (c.products || []).map(p => ({ ...p })) };
    S.bdirty = false;
  }

  function brandHtml() {
    const c = S.bdraft, b = S.brand;
    if (!c) return '<div class="muted">Đang tải…</div>';
    return `<div class="aud-note muted">Nguồn DUY NHẤT cho chữ tên công ty / tên sản phẩm đóng lên ảnh &amp; video (Quản lý bài đăng → nút 🏷). Người dùng chỉ CHỌN từ đây, không gõ tay — tránh chữ sai do AI vẽ. Khi duyệt bài có ảnh / video, Quản trị phải tick “Đã soát chữ trên hình”.</div>
      <div class="br-grid">
        <label class="field"><span>Tên công ty</span><input data-br="company" value="${esc(c.company)}" maxlength="80" placeholder="VD: Công ty CP Nông Nghiệp Việt"></label>
        <div class="field"><span>Logo (hiện cạnh tên sản phẩm)</span><div class="br-logo">${b.logo_data ? `<img src="${b.logo_data}" alt="logo">` : '<i class="muted">Chưa có</i>'}
          <button class="btn ghost sm" type="button" data-br-logo>Chọn ảnh…</button>${b.logo_data ? '<button class="btn ghost sm" type="button" data-br-logo-rm>Bỏ logo</button>' : ''}</div></div>
        <div class="field"><span>Nhãn AI ở góc ảnh / video</span><div class="br-ai">
          <label class="check"><input type="checkbox" data-br="ai_label_default" ${c.ai_label_default ? 'checked' : ''}> Mặc định bật (người dùng tắt được)</label>
          <input data-br="ai_label_text" value="${esc(c.ai_label_text)}" maxlength="40" placeholder="Có sử dụng AI"></div></div>
      </div>
      <div class="br-tools"><b>Sản phẩm (${c.products.length})</b>
        <input type="search" data-br-q placeholder="Tìm sản phẩm…">
        <button class="btn ghost sm" type="button" data-br-add>+ Thêm</button>
        <button class="btn ghost sm" type="button" data-br-import title="Cột “Tên sản phẩm” (bắt buộc) + “Dòng phụ”; không có tiêu đề: cột 1 = tên, cột 2 = dòng phụ">📥 Nhập Excel / CSV…</button>
        <label class="check"><input type="checkbox" data-br-replace> thay toàn bộ danh mục</label>
      </div>
      <table class="aud-table br-table"><thead><tr><th>#</th><th>Tên sản phẩm (đúng như trên bao bì)</th><th>Dòng phụ (loại phân, quy cách…)</th><th></th></tr></thead><tbody>
        ${c.products.map((p, i) => `<tr data-br-row="${i}" data-br-text="${esc(`${p.name} ${p.line || ''}`.toLowerCase())}"><td>${i + 1}</td>
          <td><input data-br-name value="${esc(p.name)}" maxlength="60"></td><td><input data-br-line value="${esc(p.line || '')}" maxlength="80"></td>
          <td><button class="btn ghost sm" type="button" data-br-del title="Xoá sản phẩm">🗑</button></td></tr>`).join('')
          || '<tr><td colspan="4" class="aud-empty">Chưa có sản phẩm — bấm “+ Thêm” hoặc nhập Excel / CSV.</td></tr>'}
      </tbody></table>
      <div class="aud-pact"><button class="btn primary" type="button" data-br-save ${S.bdirty ? '' : 'disabled'}>💾 Lưu danh mục</button>
        <small class="muted">${b.updated_at ? `Lưu lần cuối ${esc(b.updated_at)} · ${esc(b.updated_by || '')}` : 'Chưa lưu lần nào'}</small></div>`;
  }

  function bindBrand(el) {
    if (S.tab !== 'brand' || !S.bdraft) return;
    const c = S.bdraft;
    const dirty = () => { S.bdirty = true; const sv = el.querySelector('[data-br-save]'); if (sv) sv.disabled = false; };
    el.querySelectorAll('[data-br]').forEach(i => {
      const k = i.dataset.br;
      i.oninput = i.onchange = () => { c[k] = i.type === 'checkbox' ? i.checked : i.value; dirty(); };
    });
    el.querySelectorAll('[data-br-row]').forEach(row => {
      const p = c.products[+row.dataset.brRow];
      row.querySelector('[data-br-name]').oninput = e => { p.name = e.target.value; dirty(); };
      row.querySelector('[data-br-line]').oninput = e => { p.line = e.target.value; dirty(); };
      row.querySelector('[data-br-del]').onclick = () => { c.products.splice(+row.dataset.brRow, 1); S.bdirty = true; render(); };
    });
    const q = el.querySelector('[data-br-q]');
    if (q) q.oninput = () => {
      const v = q.value.trim().toLowerCase();
      el.querySelectorAll('[data-br-row]').forEach(r => { r.style.display = !v || r.dataset.brText.includes(v) ? '' : 'none'; });
    };
    const add = el.querySelector('[data-br-add]');
    if (add) add.onclick = () => {
      c.products.push({ name: '', line: '' }); S.bdirty = true; render();
      const last = [...body().querySelectorAll('[data-br-name]')].pop();
      if (last) last.focus();
    };
    const save = el.querySelector('[data-br-save]');
    if (save) save.onclick = async () => {
      save.disabled = true;
      const r = await call('admin_brand_save', { company: c.company, ai_label_default: c.ai_label_default, ai_label_text: c.ai_label_text,
                                                 products: c.products.filter(p => (p.name || '').trim()) });
      if (r) { setBrand(r.catalog); toast(`🏷 Đã lưu danh mục — ${r.catalog.products.length} sản phẩm`, 'ok'); }
      render();
    };
    const logo = el.querySelector('[data-br-logo]');
    if (logo) logo.onclick = async () => {
      const files = await api('pick_files', 'image');
      if (!files || !files.length) return;
      const r = await call('admin_brand_logo', files[0]);
      if (r) { const keep = S.bdirty ? S.bdraft : null; setBrand(r.catalog); if (keep) { S.bdraft = keep; S.bdirty = true; } toast('Đã đặt logo', 'ok'); render(); }
    };
    const logoRm = el.querySelector('[data-br-logo-rm]');
    if (logoRm) logoRm.onclick = async () => {
      if (!confirm('Bỏ logo công ty? (ảnh / video đã chèn chữ giữ nguyên)')) return;
      const r = await call('admin_brand_logo', '');
      if (r) { const keep = S.bdirty ? S.bdraft : null; setBrand(r.catalog); if (keep) { S.bdraft = keep; S.bdirty = true; } render(); }
    };
    const imp = el.querySelector('[data-br-import]');
    if (imp) imp.onclick = async () => {
      if (S.bdirty && !confirm('Danh mục có thay đổi chưa lưu — nhập tệp sẽ bỏ các thay đổi đó. Tiếp tục?')) return;
      const replace = !!(el.querySelector('[data-br-replace]') || {}).checked;
      if (replace && !confirm('THAY TOÀN BỘ danh mục bằng sản phẩm trong tệp? Sản phẩm không có trong tệp sẽ bị xoá khỏi danh mục.')) return;
      const files = await api('pick_files', 'sheet');
      if (!files || !files.length) return;
      const r = await call('admin_brand_import', files[0], replace);
      if (r) { setBrand(r.catalog); toast(`📥 Đã nhập ${r.catalog.imported} dòng — danh mục có ${r.catalog.products.length} sản phẩm`, 'ok'); }
      render();
    };
  }

  function spendHtml() {
    const s = S.spend;
    if (!s) return '<div class="muted">Đang tải…</div>';
    const rows = s.requests.map(r => `<tr class="aud-st-${esc(r.status)}">
        <td>${when(r.at)}</td>
        <td>${esc(r.by)}<small>${esc(VIA[r.via] || r.via || '')}</small></td>
        <td>${esc(r.label)}${r.result ? `<small>${esc(r.result)}</small>` : ''}</td>
        <td class="num">${money(r.amount)}</td>
        <td><span class="aud-chip ${esc(r.status)}">${esc(r.status_label)}</span>
          ${r.decided_by ? `<small>${esc(r.decided_by)} · ${when(r.decided_at, 5)}</small>` : ''}
          ${r.note ? `<small>“${esc(r.note)}”</small>` : ''}</td>
        <td class="act">${r.status === 'pending' && s.can_decide ? `
          <button class="btn primary sm" type="button" data-aud-ok="${esc(r.id)}" ${s.lock ? 'disabled title="Đang khoá chi"' : ''}>✓ Duyệt chi</button>
          <button class="btn ghost sm" type="button" data-aud-no="${esc(r.id)}">✗ Từ chối</button>` : ''}</td></tr>`).join('');
    return `
      <div class="aud-cfg">
        <label class="aud-lock"><input type="checkbox" data-aud-lock ${s.lock ? 'checked' : ''} ${s.can_decide ? '' : 'disabled'}>
          <span><b>🔒 Chỉ tạo tạm dừng — khoá chi</b><small>Bật: không duyệt được yêu cầu nào; mọi quảng cáo chỉ được tạo ở trạng thái tạm dừng.</small></span></label>
        <label class="aud-cap"><span><b>Trần ngân sách</b><small>VND / ngày cho mỗi quảng cáo — vượt trần bị từ chối ngay (0 = không giới hạn)</small></span>
          <input type="number" min="0" step="50000" value="${esc(s.cap)}" data-aud-cap ${s.can_decide ? '' : 'disabled'}>
          <button class="btn ghost sm" type="button" data-aud-cap-save ${s.can_decide ? '' : 'disabled'}>Lưu</button></label>
      </div>
      <p class="muted aud-note">Bật quảng cáo, chạy ngay / theo lịch và tăng ngân sách không chạy ngay: app tạo quảng cáo ở trạng thái TẠM DỪNG rồi gửi yêu cầu vào đây. Chỉ Quản trị duyệt; duyệt xong app mới gửi lệnh lên Meta. Tắt quảng cáo / giảm ngân sách chạy ngay. Yêu cầu tự hết hạn sau 72 giờ.</p>
      ${rows ? `<table class="aud-table"><thead><tr><th>Lúc gửi</th><th>Người gửi</th><th>Nội dung</th><th>Ngân sách/ngày</th><th>Trạng thái</th><th></th></tr></thead><tbody>${rows}</tbody></table>`
             : '<div class="aud-empty">Chưa có yêu cầu duyệt chi nào.</div>'}`;
  }

  function logHtml() {
    const l = S.log;
    if (!l) return '<div class="muted">Đang tải…</div>';
    const f = S.f;
    const months = [...new Set([f.month, ...(l.months || [])].filter(Boolean))];
    const v = l.verify || {};
    const rows = l.rows.map(r => `<tr class="${r.ok ? '' : 'bad'}">
        <td>${when(r.at, 0, 19)}</td>
        <td>${esc(r.who)}<small>${esc(VIA[r.via] || r.via || '')}${r.ip ? ' · ' + esc(r.ip) : ''}</small></td>
        <td><code>${esc(r.action)}</code>${r.target ? `<small>${esc(r.target)}</small>` : ''}</td>
        <td>${r.ok ? '✓' : `✗ <small>${esc(r.error)}</small>`}</td>
        <td><small class="aud-det" title="${esc(JSON.stringify(r.detail || ''))}">${esc(r.detail ? JSON.stringify(r.detail).slice(0, 140) : '')}</small></td></tr>`).join('');
    return `
      <div class="aud-filter">
        <select data-aud-f="month">${months.map(m => `<option ${m === f.month ? 'selected' : ''}>${esc(m)}</option>`).join('')}</select>
        <select data-aud-f="kind">${Object.entries(KINDS).map(([k, t]) => `<option value="${k}" ${k === f.kind ? 'selected' : ''}>${t}</option>`).join('')}</select>
        <input type="text" placeholder="Tài khoản (đúng tên)" value="${esc(f.user)}" data-aud-f="user">
        <input type="text" placeholder="Tìm (lệnh, id, nội dung…)" value="${esc(f.query)}" data-aud-f="query">
        <button class="btn ghost sm" type="button" data-aud-go>Lọc</button>
        <button class="btn ghost sm" type="button" data-aud-csv>⬇ Xuất CSV</button>
        <span class="aud-verify ${v.ok ? 'ok' : 'bad'}" title="Mỗi dòng mang mã băm của dòng trước — sửa / xoá dòng giữa chừng sẽ bị phát hiện">
          ${v.ok ? `✓ Nhật ký tháng ${esc(v.month)} nguyên vẹn (${v.lines} dòng)` : `⚠ Nhật ký tháng ${esc(v.month)} bị sửa / xoá từ dòng ${v.broken_at}`}</span>
      </div>
      ${rows ? `<table class="aud-table log"><thead><tr><th>Thời điểm</th><th>Người thao tác</th><th>Thao tác</th><th>Kết quả</th><th>Chi tiết</th></tr></thead><tbody>${rows}</tbody></table>`
             : '<div class="aud-empty">Không có dòng nào khớp bộ lọc.</div>'}
      <p class="muted aud-note">Hiện tối đa 500 dòng mới nhất; xuất CSV lấy tối đa 5.000 dòng. Tệp gốc: thư mục dữ liệu app → audit/YYYY-MM.jsonl.</p>`;
  }

  /* ---------------------------------------------------------------- thao tác */
  async function reloadLog(el) {
    el.querySelectorAll('[data-aud-f]').forEach(i => { S.f[i.dataset.audF] = i.value.trim(); });
    await loadLog();
    render();
  }

  function bind(el) {
    el.querySelectorAll('[data-aud-tab]').forEach(b => {
      b.onclick = async () => {
        if (S.tab === 'brand' && S.bdirty && b.dataset.audTab !== 'brand' && !confirm('Danh mục có thay đổi chưa lưu — bỏ thay đổi?')) return;
        if (S.tab === 'brand' && b.dataset.audTab !== 'brand') { S.bdirty = false; S.bdraft = null; }
        S.tab = b.dataset.audTab;
        if (S.tab === 'log' && !S.log) await loadLog();
        if (S.tab === 'brand' && !S.bdraft) await loadBrand();
        render();
      };
    });
    bindPosts(el);
    bindBrand(el);
    const lock = el.querySelector('[data-aud-lock]');
    if (lock) {
      lock.onchange = async () => {
        if (!lock.checked && !confirm('Tắt khoá chi? Quản trị sẽ duyệt được các yêu cầu bật quảng cáo / tăng ngân sách (tiêu tiền thật).')) { lock.checked = true; return; }
        const r = await call('admin_spend_config', lock.checked, null);
        if (r) { S.spend = r; render(); toast(r.lock ? '🔒 Đã khoá chi — chỉ tạo tạm dừng' : 'Đã mở khoá chi', 'ok'); }
        else lock.checked = !lock.checked;
      };
    }
    const capSave = el.querySelector('[data-aud-cap-save]');
    if (capSave) {
      capSave.onclick = async () => {
        const r = await call('admin_spend_config', null, el.querySelector('[data-aud-cap]').value);
        if (r) { S.spend = r; render(); toast(`Trần ngân sách: ${r.cap ? money(r.cap) + '/ngày' : 'không giới hạn'}`, 'ok'); }
      };
    }
    el.querySelectorAll('[data-aud-ok]').forEach(b => {
      b.onclick = async () => {
        const req = S.spend.requests.find(x => x.id === b.dataset.audOk);
        if (!req || !confirm(`Duyệt chi?\n\n${req.label}\n\nApp sẽ gửi lệnh lên Meta ngay — quảng cáo bắt đầu TIÊU TIỀN THẬT.`)) return;
        b.disabled = true;
        const r = await call('admin_spend_decide', req.id, true, '');
        if (r) {
          const good = r.request.status === 'approved';
          toast(good ? `✓ ${r.request.result}` : `Meta báo lỗi: ${r.request.result}`, good ? 'ok' : 'error');
        }
        await loadSpend();
        render();
      };
    });
    el.querySelectorAll('[data-aud-no]').forEach(b => {
      b.onclick = async () => {
        const note = prompt('Lý do từ chối (không bắt buộc):', '');
        if (note === null) return;
        if (await call('admin_spend_decide', b.dataset.audNo, false, note)) toast('Đã từ chối — quảng cáo vẫn tạm dừng', 'ok');
        await loadSpend();
        render();
      };
    });
    const go = el.querySelector('[data-aud-go]');
    if (go) go.onclick = () => reloadLog(el);
    el.querySelectorAll('select[data-aud-f]').forEach(s => { s.onchange = () => reloadLog(el); });
    el.querySelectorAll('input[data-aud-f]').forEach(i => { i.onkeydown = e => { if (e.key === 'Enter') reloadLog(el); }; });
    const csv = el.querySelector('[data-aud-csv]');
    if (csv) {
      csv.onclick = async () => {
        el.querySelectorAll('[data-aud-f]').forEach(i => { S.f[i.dataset.audF] = i.value.trim(); });
        const f = S.f;
        const r = await call('admin_audit_csv', f.month, f.user, f.query, f.kind);
        if (!r) return;
        const a = document.createElement('a');
        a.href = URL.createObjectURL(new Blob([r.csv], { type: 'text/csv;charset=utf-8' }));
        a.download = r.name;
        document.body.appendChild(a);
        a.click();
        setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
      };
    }
  }

  function bindPosts(el) {
    const all = el.querySelector('[data-rv-all]');
    if (all) {
      all.onchange = async () => {
        if (!all.checked && !confirm('Tắt duyệt bài? Mọi người có quyền đăng sẽ đăng THẲNG lên Fanpage, Workflow / Canvas tự đăng được.')) { all.checked = true; return; }
        const r = await call('admin_review_config', all.checked, null);
        if (r) { S.posts.review = r.review; render(); toast(r.review.all ? '📝 Đã bật duyệt bài cho mọi Fanpage' : 'Đã tắt duyệt bài', r.review.all ? 'ok' : 'warn'); }
        else all.checked = !all.checked;
      };
    }
    el.querySelectorAll('[data-rv-off]').forEach(c => {
      c.onchange = async () => {
        const ids = [...el.querySelectorAll('[data-rv-off]')].filter(x => x.checked).map(x => x.dataset.rvOff);
        const r = await call('admin_review_config', null, ids);
        if (r) { S.posts.review = r.review; toast(c.checked ? 'Page này đăng không cần duyệt' : 'Page này cần duyệt bài', 'ok'); }
      };
    });
    const find = t => { const k = t.closest('[data-rv-key]').dataset.rvKey; return S.posts.posts.find(p => keyOf(p) === k); };
    el.querySelectorAll('[data-rv-open]').forEach(b => {
      b.onclick = () => {
        const p = find(b); const r = p.review || {};
        S.open = keyOf(p);
        S.form = { pages: new Set((r.page_ids || []).map(String)), when: r.when || 'now', at: r.at ? localInput(r.at) : '', text: false };
        render();
      };
    });
    el.querySelectorAll('[data-rv-cancel]').forEach(b => { b.onclick = () => { S.open = ''; render(); }; });
    el.querySelectorAll('[data-rv-page]').forEach(c => {
      c.onchange = () => { if (c.checked) S.form.pages.add(c.dataset.rvPage); else S.form.pages.delete(c.dataset.rvPage); };
    });
    el.querySelectorAll('input[name="rvWhen"]').forEach(c => { c.onchange = () => { S.form.when = c.value; render(); }; });
    const atIn = el.querySelector('[data-rv-at]');
    if (atIn) atIn.onchange = () => { S.form.at = atIn.value; };
    const textIn = el.querySelector('[data-rv-text]');
    if (textIn) textIn.onchange = () => { S.form.text = textIn.checked; };
    el.querySelectorAll('[data-rv-ok]').forEach(b => {
      b.onclick = async () => {
        const p = find(b); const f = S.form;
        if (!f.pages.size) return toast('Chọn ít nhất 1 Fanpage', 'warn');
        if (hasMedia(p) && !f.text) return toast('Xem kỹ chữ trên ảnh / video rồi tick “Đã soát chữ trên hình”', 'warn');
        let at = null;
        if (f.when !== 'now') {
          const v = (el.querySelector('[data-rv-at]') || {}).value || f.at;
          const ms = new Date(v).getTime();
          if (!v || isNaN(ms)) return toast('Chọn ngày giờ', 'warn');
          at = Math.floor(ms / 1000);
        }
        const names = S.posts.pages.filter(pg => f.pages.has(String(pg.id))).map(pg => pg.name).join(', ');
        if (!confirm(`Duyệt bài “${p.title}” của ${p.space || 'Máy chủ'}?\n\n${RV_WHEN[f.when]}${at ? ' ' + new Date(at * 1000).toLocaleString('vi-VN') : ''} → ${names}`)) return;
        b.disabled = true;
        const r = await call('admin_post_approve', p.space, p.id, [...f.pages], f.when, at, hasMedia(p) && f.text === true);
        if (r) {
          const res = r.result || {};
          const bad = (res.results || []).filter(x => x.error);
          toast(bad.length ? `Lỗi: ${bad.map(x => `${x.page}: ${x.error}`).join('; ')}`
            : f.when === 'app' ? '✓ Đã duyệt — app tự đăng đúng giờ' : f.when === 'at' ? '✓ Đã duyệt — Facebook tự đăng đúng giờ' : '✓ Đã duyệt & đăng', bad.length ? 'error' : 'ok');
          S.open = '';
        }
        await loadPosts();
        render();
      };
    });
    el.querySelectorAll('[data-rv-no]').forEach(b => {
      b.onclick = async () => {
        const p = find(b);
        if (!confirm(`Từ chối bài “${p.title}” của ${p.space || 'Máy chủ'}? Bài không được đăng (người gửi vẫn sửa / gửi lại được).`)) return;
        if (await call('admin_post_reject', p.space, p.id)) toast('Đã từ chối bài', 'ok');
        await loadPosts();
        render();
      };
    });
  }

  async function update(event) {
    if (!isAdmin()) return;
    if (event === 'ad_spend_changed') await loadSpend(true);
    else if (event === 'post_review_changed') await loadPosts(true);
    else return;
    const el = body();
    if (el && el.offsetParent && !S.open && S.tab !== 'log' && S.tab !== 'brand') render();  // đang gõ danh mục → không vẽ lại
  }

  // số yêu cầu chờ duyệt trên thanh bên (chỉ Quản trị)
  setTimeout(() => { if (isAdmin()) { loadSpend(true); loadPosts(true); } }, 2500);

  window.AuditUI = { show, update };
})();
