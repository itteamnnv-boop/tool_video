/* 💰📜 Duyệt chi quảng cáo + Nhật ký thao tác — màn Quản trị (app/ad_spend.py, app/audit.py).
   - Duyệt chi: yêu cầu bật quảng cáo / tăng ngân sách chờ Quản trị duyệt; công tắc "Chỉ tạo tạm dừng — khoá chi";
     trần ngân sách VND/ngày.
   - Nhật ký: lọc theo tháng / người / loại / từ khoá, kiểm chuỗi băm (phát hiện sửa / xoá dòng), xuất CSV.
   Helper của app.js: $, api, esc, toast. */
(() => {
  'use strict';

  const S = { tab: 'spend', spend: null, log: null, f: { month: '', user: '', kind: '', query: '' } };
  const body = () => $('#auditBody');
  const KINDS = { '': 'Tất cả', ads: 'Quảng cáo', publish: 'Đăng bài', spend: 'Tốn lượt AI', admin: 'Quản trị',
                  login: 'Đăng nhập Web', fail: 'Lỗi / bị từ chối' };
  const VIA = { web: '🌐 Web', app: '🖥 Máy chủ', mcp: '🔌 MCP', auto: '⚙ Tự động' };
  const money = v => (v === null || v === undefined || v === '') ? '' : Number(v).toLocaleString('vi-VN') + 'đ';
  const isAdmin = () => !window.__VA_USER || !!window.__VA_USER.admin;
  const when = (s, a = 0, b = 16) => esc((s || '').replace('T', ' ').slice(a, b));

  async function call(name, ...args) {
    try {
      const r = await api(name, ...args);
      if (!r || r.ok === false) { toast((r && r.error) || 'Lỗi', 'error'); return null; }
      return r;
    } catch (err) { toast(String(err), 'error'); return null; }
  }

  async function show() {
    await loadSpend();
    if (S.tab === 'log') await loadLog();
    render();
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

  function badge() {
    const b = $('#sbSpendCount');
    if (b) { b.textContent = pendingCount(); b.classList.toggle('hidden', !pendingCount()); }
  }

  /* ---------------------------------------------------------------- vẽ */
  function render() {
    const el = body();
    if (!el) return;
    el.innerHTML = `
      <div class="aud-head"><h3>💰 Duyệt chi & 📜 Nhật ký</h3>
        <div class="aud-tabs">
          <button type="button" class="${S.tab === 'spend' ? 'on' : ''}" data-aud-tab="spend">Duyệt chi quảng cáo${pendingCount() ? ` <b>${pendingCount()}</b>` : ''}</button>
          <button type="button" class="${S.tab === 'log' ? 'on' : ''}" data-aud-tab="log">Nhật ký thao tác</button>
        </div></div>
      ${S.tab === 'spend' ? spendHtml() : logHtml()}`;
    bind(el);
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
      b.onclick = async () => { S.tab = b.dataset.audTab; if (S.tab === 'log' && !S.log) await loadLog(); render(); };
    });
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

  async function update(event) {
    if (event !== 'ad_spend_changed' || !isAdmin()) return;
    await loadSpend(true);
    const el = body();
    if (el && el.offsetParent && S.tab === 'spend') render();
  }

  // số yêu cầu chờ duyệt trên thanh bên (chỉ Quản trị)
  setTimeout(() => { if (isAdmin()) loadSpend(true); }, 2500);

  window.AuditUI = { show, update };
})();
