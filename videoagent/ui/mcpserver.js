/* 🔌 VideoAgent MCP — Claude Code / Codex kết nối điều khiển app (app/mcp_server.py).
   1) Khung "Cho Claude điều khiển app" ở đầu màn Kết nối MCP: bật / tắt cổng, cổng, nhóm công cụ, thêm vào Claude Code,
      chép lệnh (mã bí mật đi thẳng app → Claude Code / clipboard, KHÔNG hiện trên giao diện).
      📜 Nhật ký theo dõi: lời gọi đang chạy (đồng hồ chạy), các bước nhận → duyệt → chạy → xong / lỗi, nơi gọi + IP + đường vào,
      phiên kết nối, sai mã; lọc theo nơi gọi / công cụ / chỉ lỗi / từ khoá, bấm 1 dòng xem chi tiết, xuất CSV.
   2) Hộp XIN DUYỆT hiện ở mọi màn khi Claude gọi công cụ tốn lượt / đăng bài (Cho phép · Từ chối · Cho phép 1 giờ).
   Helper của app.js: $, api, esc, toast. Mở khoá quản trị: window.requireAdmin. */
(() => {
  'use strict';

  const M = { st: null, showTools: false, queue: [], lg: null, lf: { caller: '', tool: '', err: false, q: '' }, open: '', t0: {} };
  const box = () => $('#mcpServerBox');
  const GROUP_HINT = {
    read: 'xem dự án, thư viện, bài đăng, kế hoạch QC, Canvas, tiến trình — tự cho phép',
    draft: 'lưu bài nháp, kế hoạch QC chờ duyệt, bảng Canvas — tự cho phép',
    spend: 'tạo ảnh / video / content, chạy Canvas / workflow / Trợ lý TVC — hiện hộp xin duyệt (bật Toàn quyền: chạy luôn)',
    publish: 'đăng Fanpage, tạo chiến dịch (luôn TẠM DỪNG), xoá / dọn dữ liệu — xin duyệt từng lần (đăng bài: bật “tự xác nhận” thì không hỏi)',
  };
  const WEB = !!window.__VA_WEB;  // 🌐 đang dùng qua Giao diện Web (máy khác) — nút "Thêm vào Claude Code" chạy trên máy chủ, không dùng được
  const APPROVAL = { auto: 'tự cho phép', full: '⚡ toàn quyền', grant: 'cho phép 1 giờ', user: 'bạn duyệt', self: '📣 Claude tự xác nhận', denied: 'bị từ chối', blocked: 'bị chặn' };
  const VIA = { local: '🖥 Máy chủ', web: '🌐 Giao diện Web', ngrok: '🌍 Internet (ngrok)' };
  const EVENT = {  // dòng không phải lời gọi công cụ
    session: '🔗 Phiên mới', session_end: '⏏ Đóng phiên', unauthorized: '🔒 Sai mã bí mật', locked: '⛔ Khoá IP',
    upload: '⬆ Tải tệp lên', download: '⬇ Tải tệp về',
  };
  const STAGE = { received: 'Nhận yêu cầu', allowed: 'Được phép', waiting: '⏳ Chờ duyệt', approved: 'Đã duyệt', running: '⚙ Đang chạy',
    done: '✓ Xong', error: '✗ Lỗi', denied: '✗ Bị từ chối', timeout: '⌛ Hết hạn duyệt' };

  async function call(name, ...args) {
    try {
      const res = await api(name, ...args);
      if (res && res.ok === false && res.locked) {
        return (await window.requireAdmin('cấu hình MCP cho Claude')) ? call(name, ...args) : null;
      }
      if (!res || res.ok === false) { toast((res && res.error) || 'Lỗi', 'error'); return null; }
      return res;
    } catch (err) { toast(String(err), 'error'); return null; }
  }

  async function show() {
    const r = await call('mcp_server_state');
    if (r) M.st = r.state;
    render();
    queuePending();
    loadLogs();
  }

  /* ---------------------------------------------------------------- khung cấu hình */
  function render() {
    const el = box();
    if (!el || !M.st) return;
    const s = M.st;
    const [cls, label] = s.running ? ['on', `Đang mở · cổng ${s.port}`] : s.error ? ['err', 'Lỗi'] : ['off', 'Đang tắt'];
    const mins = Math.ceil((s.grant_left || 0) / 60);
    if (!el.querySelector('[data-ms-cfg]')) {  // khung nhật ký giữ nguyên khi trạng thái đổi (ô tìm không mất con trỏ)
      el.innerHTML = `<div class="mcps"><div class="mcps-cfg" data-ms-cfg></div>${logShell()}</div>`;
      bindLog(el);
    }
    el.querySelector('[data-ms-cfg]').innerHTML = `
      <header><span class="mcps-ic">🔌</span><div><h3>Cho Claude / Codex điều khiển app</h3>
        <small class="muted">Claude Code và Codex kết nối vào app qua MCP, có mã bí mật riêng — ${s.remote ? '🌍 máy chủ và máy khác qua ngrok' : 'chỉ trên máy chủ (127.0.0.1)'}. ${s.full ? '⚡ Đang bật Toàn quyền: tạo ảnh / video chạy luôn; quảng cáo, xoá dữ liệu vẫn chờ bạn duyệt.' : 'Tạo ảnh / video chờ bạn duyệt.'} ${s.self_publish ? '📣 Đăng bài: Claude / Codex tự xác nhận (không hỏi trên app).' : 'Đăng bài chờ bạn duyệt.'}</small></div>
        <span class="mcps-sp"></span><span class="mcps-pill ${cls}"><i></i>${esc(label)}</span>
        <label class="mcps-switch" title="Bật / tắt cổng MCP"><input type="checkbox" data-ms-on ${s.on ? 'checked' : ''}><i></i></label></header>
      ${s.error ? `<div class="mcps-err">⚠ ${esc(s.error)}</div>` : ''}
      <div class="mcps-grid">
        <section><h4>1. Kết nối Claude Code / Codex</h4>
          ${WEB ? `<div class="mcps-row"><button class="btn primary sm" type="button" data-ms-reveal ${s.running ? '' : 'disabled'} title="Nhập lại mật khẩu Quản trị → hiện lệnh có mã bí mật để dán vào Terminal trên máy bạn">🔑 Lấy lệnh kết nối</button>
            <button class="btn ghost sm" type="button" data-ms-reset title="Tạo mã bí mật mới — mọi máy đã nối phải thêm lại">♻ Đổi mã</button></div>`
          : `<div class="mcps-row"><button class="btn primary sm" type="button" data-ms-add ${s.running ? '' : 'disabled'} title="Chạy “claude mcp add” ngay trong app">➕ Thêm vào Claude Code</button>
            <button class="btn primary sm" type="button" data-ms-codex ${s.running && s.codex && s.codex.installed ? '' : 'disabled'} title="${s.codex && s.codex.installed ? 'Ghi VideoAgent vào ~/.codex/config.toml (mã bí mật đi thẳng vào tệp)' : 'Chưa thấy Codex CLI trên máy'}">➕ ${s.codex && s.codex.added ? 'Cập nhật' : 'Thêm vào'} Codex</button>
            <button class="btn ghost sm" type="button" data-ms-copy ${s.running ? '' : 'disabled'} title="Chép lệnh (có mã bí mật) vào clipboard">📋 Chép lệnh</button>
            <button class="btn ghost sm" type="button" data-ms-reset title="Tạo mã bí mật mới — app tự cập nhật Claude Code / Codex đã thêm">🔑 Đổi mã</button></div>`}
          <code class="mcps-cmd" title="Mã bí mật đã che">${esc(WEB && s.remote_command ? s.remote_command : s.command)}</code>
          <small class="muted">${WEB ? (s.remote_url ? 'Dán lệnh vào Terminal trên máy bạn (đã cài Claude Code), rồi gõ <code>/mcp</code> để thấy <b>videoagent</b>.' : 'Để nối từ máy bạn: bật “Cho nối qua ngrok” bên dưới và bật ngrok ở cửa sổ app trên máy chủ.') : `Sau khi thêm: Claude Code gõ <code>/mcp</code>, Codex gõ <code>/mcp</code> (hoặc <code>codex mcp list</code>) để thấy <b>videoagent</b>${s.codex && s.codex.added ? ' · Codex: ✓ đã thêm' : ''}.`} App phải đang mở thì mới gọi được.</small>
          <label class="mcps-grp mcps-remote"><input type="checkbox" data-ms-remote ${s.remote ? 'checked' : ''}>
            <span><b>🌍 Cho nối từ máy khác qua ngrok</b><small>${s.remote ? (s.remote_url ? `Địa chỉ: <code>${esc(s.remote_url)}</code> — vẫn bắt buộc đúng mã bí mật; sai mã nhiều lần → khoá địa chỉ đó 15 phút.` : '⚠ Chưa có đường ngrok — bật ngrok ở cửa sổ app trên máy chủ (Giao diện Web → ngrok).') : 'Claude Code / Codex trên máy cá nhân nối vào app trên máy chủ qua link ngrok của Giao diện Web (đường /mcp).'}</small></span></label>
          <label class="mcps-port">Cổng <input type="number" min="1024" max="65535" data-ms-port value="${esc(s.port)}"><button class="btn ghost sm" type="button" data-ms-port-save>Lưu</button></label></section>
        <section><h4>2. Nhóm công cụ được mở</h4>
          ${Object.entries(s.all_groups).map(([k, l]) => `<label class="mcps-grp"><input type="checkbox" data-ms-grp="${k}" ${s.groups.includes(k) ? 'checked' : ''}>
            <span><b>${esc(l)}</b><small>${esc(GROUP_HINT[k] || '')}</small></span></label>`).join('')}
          <label class="mcps-grp mcps-full"><input type="checkbox" data-ms-full ${s.full ? 'checked' : ''}>
            <span><b>⚡ Toàn quyền cho Claude / Codex</b><small>Nhóm tốn lượt chạy luôn, không hiện hộp xin duyệt. Đăng bài (trừ khi bật ô dưới), quảng cáo, xoá dữ liệu vẫn hỏi. Mọi lời gọi vẫn ghi nhật ký.</small></span></label>
          <label class="mcps-grp mcps-full"><input type="checkbox" data-ms-selfpub ${s.self_publish ? 'checked' : ''}>
            <span><b>📣 Claude / Codex tự xác nhận đăng bài</b><small>Lệnh đăng bài chạy luôn, không hiện hộp duyệt trên app — Claude tự hỏi lại bạn trước khi đăng. Claude cũng được <b>duyệt & đăng bài Chờ duyệt do Claude / máy chủ tạo</b> (post_approve; bài có ảnh / video phải xác nhận đã soát chữ trên hình) — bài của tài khoản nhân viên vẫn do Quản trị duyệt tay. Quảng cáo, xoá dữ liệu vẫn luôn hỏi.</small></span></label>
          ${mins ? `<div class="mcps-grant">⏱ Đang cho phép nhóm tốn lượt không hỏi lại — còn ${mins} phút <button class="btn ghost sm" type="button" data-ms-revoke>Huỷ</button></div>` : ''}
          <button class="btn ghost sm mcps-toggle" type="button" data-ms-tools>${M.showTools ? '▴ Ẩn' : '▾ Xem'} ${s.tools.length} công cụ</button>
          ${M.showTools ? `<ul class="mcps-tools">${s.tools.map(t => `<li><code>${esc(t.name)}</code><span class="mcps-tag ${esc(t.group)}">${esc(t.group)}</span><small>${esc(t.desc)}</small></li>`).join('')}</ul>` : ''}</section>
      </div>`;
    bind(el.querySelector('[data-ms-cfg]'));
    const n = el.querySelector('[data-ms-calls]');
    if (n) n.textContent = s.calls ? `${s.calls} lời gọi từ lúc mở app${s.sessions ? ` · ${s.sessions} phiên đang mở` : ''}` : '';
  }

  /* ---------------------------------------------------------------- 📜 nhật ký theo dõi */
  function logShell() {
    return `<section class="mcps-log"><div class="mcps-row"><h4>📜 Nhật ký theo dõi MCP</h4><small class="muted" data-ms-calls></small>
        <span class="mcps-sp"></span><button class="btn ghost sm" type="button" data-ms-csv>⬇ Xuất CSV</button>
        <button class="btn ghost sm" type="button" data-ms-clear>Xoá nhật ký</button></div>
      <div class="mcps-lf"><select data-lf="caller"><option value="">Mọi nơi gọi</option></select>
        <select data-lf="tool"><option value="">Mọi công cụ</option></select>
        <label><input type="checkbox" data-lf="err"> Chỉ lỗi</label>
        <input type="search" data-lf="q" placeholder="Tìm (tham số, kết quả, IP, mã…)">
        <small class="muted" data-ms-count></small></div>
      <div data-ms-rows><small class="muted">Đang tải…</small></div></section>`;
  }

  function bindLog(el) {
    const f = M.lf;
    el.querySelectorAll('[data-lf]').forEach(inp => {
      const k = inp.dataset.lf;
      const go = () => { f[k] = inp.type === 'checkbox' ? inp.checked : inp.value; loadLogs(); };
      if (k === 'q') {
        let t = 0;
        inp.oninput = () => { clearTimeout(t); t = setTimeout(go, 300); };
      } else inp.onchange = go;
    });
    el.querySelector('[data-ms-csv]').onclick = async () => {
      const r = await call('mcp_server_log_csv', f.caller, f.tool, f.err, f.q);
      if (!r) return;
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([r.csv], { type: 'text/csv;charset=utf-8' }));
      a.download = r.name;
      document.body.appendChild(a);
      a.click();
      setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
    };
    el.querySelector('[data-ms-clear]').onclick = async () => {
      if (!confirm('Xoá toàn bộ nhật ký theo dõi MCP?')) return;
      const r = await call('mcp_server_clear_log');
      if (r) { M.st = r.state; M.open = ''; render(); loadLogs(); }
    };
    el.querySelector('[data-ms-rows]').onclick = ev => {
      if (ev.target.closest('.mcps-det')) return;  // bấm trong chi tiết (chọn chữ) không đóng
      const tr = ev.target.closest('[data-ms-row]');
      if (!tr) return;
      M.open = M.open === tr.dataset.msRow ? '' : tr.dataset.msRow;
      drawRows();
    };
  }

  let loading = 0;
  async function loadLogs() {
    if (!box()) return;
    const my = ++loading;
    const f = M.lf;
    const r = await api('mcp_server_logs', 500, f.caller, f.tool, f.err, f.q).catch(() => null);
    if (my !== loading || !r || !r.ok) return;
    M.lg = r;
    const now = Date.now();
    M.t0 = {};
    (r.live || []).forEach(x => { M.t0[x.id] = now - (x.elapsed || 0) * 1000; });
    drawRows();
  }

  let reloadT = 0;
  const loadSoon = () => { clearTimeout(reloadT); reloadT = setTimeout(loadLogs, 400); };

  const secs = ms => (ms >= 1000 ? `${(ms / 1000).toFixed(ms >= 10000 ? 0 : 1)} s` : `${ms || 0} ms`);
  const toolCell = l => {
    const ev = l.kind && l.kind !== 'call';
    return `${ev ? `<b>${esc(EVENT[l.tool] || l.tool)}</b>` : `<code>${esc(l.tool)}</code>`}${l.method ? ` <code class="mcps-meth">${esc(l.method)}</code>` : ''}
      ${l.group ? `<span class="mcps-tag ${esc(l.group)}">${esc(l.group)}</span>` : ''}<small title="${esc(l.args || '')}">${esc((l.args || '').slice(0, 90))}</small>`;
  };
  const whoCell = l => `${l.caller ? `<b>${esc(l.caller)}</b>` : '<span class="muted">—</span>'}<small>${esc(VIA[l.via] || l.via || '')}${l.ip ? ` · ${esc(l.ip)}` : ''}</small>`;

  function detail(l, live) {
    const steps = (l.steps || []).map(x => `<li class="st-${esc(x.step)}"><span>+${esc(x.t)} s</span><b>${esc(STAGE[x.step] || x.step)}</b>${x.note && x.note !== STAGE[x.step] ? ` — ${esc(x.note)}` : ''}</li>`).join('');
    const meta = [`Mã: <code>${esc(l.id || '')}</code>`, `Lúc: ${esc(l.at || '')}`,
      l.ip || l.via ? `Từ: ${esc(VIA[l.via] || l.via || '')}${l.ip ? ` · ${esc(l.ip)}` : ''}` : '',
      !live && l.kind === 'call' ? `Tổng ${secs(l.ms)} · chờ duyệt ${secs(l.wait_ms)} · chạy ${secs(l.run_ms)}` : ''].filter(Boolean).join(' · ');
    return `<tr class="mcps-det"><td colspan="6"><div class="mcps-meta">${meta}</div>
      ${steps ? `<ol class="mcps-steps">${steps}</ol>` : ''}
      ${l.args ? `<div><b>Tham số</b><pre>${esc(l.args)}</pre></div>` : ''}
      ${l.result ? `<div><b>Kết quả trả Claude</b><pre>${esc(l.result)}</pre></div>` : ''}
      ${l.error ? `<div class="mcps-err"><b>Lỗi:</b> ${esc(l.error)}</div>` : ''}</td></tr>`;
  }

  function drawRows() {
    const el = box();
    const rowsEl = el && el.querySelector('[data-ms-rows]');
    if (!rowsEl || !M.lg) return;
    const g = M.lg;
    const f = M.lf;
    for (const [k, list, all] of [['caller', g.callers, 'Mọi nơi gọi'], ['tool', g.tools, 'Mọi công cụ']]) {
      const sel = el.querySelector(`[data-lf="${k}"]`);
      const vals = [...new Set([...(list || []), f[k]].filter(Boolean))];
      sel.innerHTML = `<option value="">${all}</option>` + vals.map(v => `<option value="${esc(v)}">${esc(EVENT[v] || v)}</option>`).join('');
      sel.value = f[k];
    }
    const live = g.live || [];
    el.querySelector('[data-ms-count]').textContent = `${g.rows.length} dòng${live.length ? ` · ${live.length} đang chạy` : ''} · giữ ${g.max} dòng gần nhất`;
    if (!g.rows.length && !live.length) {
      rowsEl.innerHTML = `<small class="muted">${f.caller || f.tool || f.err || f.q ? 'Không có dòng nào khớp bộ lọc.' : 'Chưa có lời gọi nào.'}</small>`;
      return;
    }
    const liveHtml = live.map(l => `<tr class="live${M.open === l.id ? ' open' : ''}" data-ms-row="${esc(l.id)}"><td>${esc((l.at || '').slice(11))}</td>
        <td>${whoCell(l)}</td><td>${toolCell(l)}</td><td>${esc(STAGE[l.stage] || l.stage || '')}</td>
        <td><span data-ms-el="${esc(l.id)}">${Math.round(l.elapsed || 0)} s</span></td><td>⏳ đang xử lý</td></tr>${M.open === l.id ? detail(l, true) : ''}`).join('');
    const rowHtml = g.rows.map(l => `<tr class="${l.ok ? '' : 'bad'} ${l.kind && l.kind !== 'call' ? 'ev' : ''}${M.open === l.id ? ' open' : ''}" data-ms-row="${esc(l.id || '')}">
        <td>${esc((l.at || '').slice(5).replace('T', ' ').slice(0, 14))}</td><td>${whoCell(l)}</td><td>${toolCell(l)}</td>
        <td>${l.kind && l.kind !== 'call' ? '' : esc(APPROVAL[l.approval] || l.approval || '')}${l.wait_ms >= 1000 ? `<small>chờ ${secs(l.wait_ms)}</small>` : ''}</td>
        <td>${l.kind && l.kind !== 'call' ? '' : secs(l.ms)}</td>
        <td>${l.ok ? `✓${l.result ? ` <small title="${esc(l.result)}">${esc(l.result.slice(0, 70))}</small>` : ''}` : `✗ ${esc((l.error || '').slice(0, 120))}`}</td></tr>
        ${M.open && M.open === l.id ? detail(l, false) : ''}`).join('');
    rowsEl.innerHTML = `<table><thead><tr><th>Giờ</th><th>Nơi gọi</th><th>Công cụ / sự kiện</th><th>Duyệt</th><th>Thời gian</th><th>Kết quả</th></tr></thead>
      <tbody>${liveHtml}${rowHtml}</tbody></table>`;
    tick();
  }

  let ticker = 0;
  function tick() {  // ⏳ đồng hồ của lời gọi đang chạy
    clearInterval(ticker);
    if (!Object.keys(M.t0).length) return;
    ticker = setInterval(() => {
      const el = box();
      if (!el || !el.offsetParent) { clearInterval(ticker); return; }
      el.querySelectorAll('[data-ms-el]').forEach(s => {
        const t0 = M.t0[s.dataset.msEl];
        if (t0) s.textContent = `${Math.round((Date.now() - t0) / 1000)} s`;
      });
    }, 1000);
  }

  function bind(el) {
    const on = (sel, fn) => el.querySelectorAll(sel).forEach(b => { b.onclick = () => fn(b); });
    const apply = r => { if (r) { M.st = r.state; render(); } return r; };
    const tog = el.querySelector('[data-ms-on]');
    if (tog) {
      tog.onchange = async () => {
        const r = apply(await call('mcp_server_set', tog.checked, null, null));
        if (!r) { tog.checked = !tog.checked; return; }
        toast(r.state.running ? `Đã mở cổng MCP ${r.state.port}` : 'Đã tắt cổng MCP', 'ok');
      };
    }
    el.querySelectorAll('[data-ms-grp]').forEach(cb => {
      cb.onchange = async () => {
        const groups = [...el.querySelectorAll('[data-ms-grp]')].filter(x => x.checked).map(x => x.dataset.msGrp);
        if (!apply(await call('mcp_server_set', null, null, groups))) cb.checked = !cb.checked;
      };
    });
    const full = el.querySelector('[data-ms-full]');
    if (full) {
      full.onchange = async () => {
        if (full.checked && !confirm('Bật Toàn quyền? Claude / Codex sẽ tạo ảnh / video / content, chạy Canvas, workflow, Trợ lý TVC (tốn lượt AI) mà không hỏi bạn.\nĐăng bài, quảng cáo và xoá dữ liệu vẫn luôn hỏi.')) { full.checked = false; return; }
        const r = apply(await call('mcp_server_set', null, null, null, full.checked));
        if (!r) { full.checked = !full.checked; return; }
        toast(r.state.full ? '⚡ Đã bật Toàn quyền cho Claude / Codex' : 'Đã tắt Toàn quyền — tốn lượt lại hỏi duyệt', 'ok');
      };
    }
    const selfPub = el.querySelector('[data-ms-selfpub]');
    if (selfPub) {
      selfPub.onchange = async () => {
        if (selfPub.checked && !confirm('Cho Claude / Codex tự xác nhận đăng bài (không hiện hộp duyệt trên app)?\n• Claude được duyệt & đăng bài Chờ duyệt do Claude / máy chủ tạo (bài có ảnh / video phải xác nhận đã soát chữ).\n• Bài của tài khoản nhân viên vẫn do Quản trị duyệt tay; Fanpage miễn duyệt lên Facebook ngay khi Claude gọi.')) { selfPub.checked = false; return; }
        const r = apply(await call('mcp_server_set', null, null, null, null, null, selfPub.checked));
        if (!r) { selfPub.checked = !selfPub.checked; return; }
        toast(r.state.self_publish ? '📣 Claude / Codex tự xác nhận đăng bài' : 'Đăng bài qua MCP lại hỏi duyệt trên app', 'ok');
      };
    }
    on('[data-ms-codex]', async b => {
      b.disabled = true;
      const r = apply(await call('mcp_server_add_codex'));
      b.disabled = false;
      if (r) toast('Đã thêm VideoAgent vào Codex — mở Codex, gõ /mcp để kiểm tra', 'ok');
    });
    on('[data-ms-port-save]', async () => apply(await call('mcp_server_set', null, el.querySelector('[data-ms-port]').value, null)));
    on('[data-ms-add]', async b => {
      b.disabled = true;
      const r = apply(await call('mcp_server_add_claude'));
      b.disabled = false;
      if (r) toast('Đã thêm VideoAgent vào Claude Code — mở Claude Code, gõ /mcp để kiểm tra', 'ok');
    });
    on('[data-ms-copy]', async () => { if (apply(await call('mcp_server_copy'))) toast('Đã chép lệnh — dán vào Terminal để thêm vào Claude Code', 'ok'); });
    on('[data-ms-reset]', async () => {
      if (!confirm('Tạo mã bí mật mới? App tự cập nhật Claude Code / Codex đã thêm; nơi khác phải thêm lại.')) return;
      const r = apply(await call('mcp_server_reset_token'));
      if (r) {
        const up = (r.result && r.result.updated) || [];
        toast(up.length ? `Đã đổi mã — đã cập nhật ${up.join(', ')}` : 'Đã đổi mã — bấm “Thêm vào…” để kết nối lại', 'ok');
      }
    });
    const remote = el.querySelector('[data-ms-remote]');
    if (remote) {
      remote.onchange = async () => {
        if (remote.checked && !confirm('Cho Claude Code / Codex ở máy khác nối vào app qua link ngrok?\nAi có lệnh kết nối (mã bí mật) đều điều khiển được app — chỉ dán lệnh trên máy của bạn.')) { remote.checked = false; return; }
        const r = apply(await call('mcp_server_set', null, null, null, null, remote.checked));
        if (!r) { remote.checked = !remote.checked; return; }
        toast(r.state.remote ? '🌍 Đã cho nối qua ngrok' : 'Đã tắt nối qua ngrok', 'ok');
      };
    }
    on('[data-ms-reveal]', () => reveal());
    on('[data-ms-revoke]', async () => apply(await call('mcp_server_revoke')));
    on('[data-ms-tools]', () => { M.showTools = !M.showTools; render(); });
  }

  /* ---------------------------------------------------------------- 🔑 lấy lệnh kết nối (Giao diện Web, Quản trị) */
  function reveal() {
    const dlg = document.createElement('div');
    dlg.className = 'mcps-modal';
    dlg.innerHTML = `<form class="mcps-modal-box" autocomplete="off"><header><span class="mcps-ic">🔑</span><div><b>Lấy lệnh kết nối MCP</b>
        <small>Nhập lại mật khẩu tài khoản Quản trị của bạn</small></div></header>
      <input type="password" class="mcps-pw" data-rv-pw placeholder="Mật khẩu" autocomplete="current-password">
      <div data-rv-out></div>
      <footer><span class="mcps-sp"></span><button class="btn ghost sm" type="button" data-rv-close>Đóng</button>
        <button class="btn primary sm" type="submit" data-rv-go>Hiện lệnh</button></footer></form>`;
    document.body.appendChild(dlg);
    const form = dlg.querySelector('form');
    const pw = dlg.querySelector('[data-rv-pw]');
    const close = () => dlg.remove();
    dlg.querySelector('[data-rv-close]').onclick = close;
    pw.focus();
    form.onsubmit = async ev => {
      ev.preventDefault();
      const r = await call('mcp_server_reveal_token', pw.value);
      pw.value = '';
      if (!r) return;
      pw.remove();
      dlg.querySelector('[data-rv-go]').remove();
      const out = dlg.querySelector('[data-rv-out]');
      out.innerHTML = `${r.note ? `<div class="mcps-err">⚠ ${esc(r.note)}</div>` : ''}
        <textarea class="mcps-reveal" readonly rows="4" data-rv-cmd></textarea>
        <small class="muted">Đã từng thêm <b>videoagent</b> trên máy bạn? Chạy trước <code>claude mcp remove --scope user videoagent</code>.
          Dán lệnh vào Terminal trên máy bạn (đã cài Claude Code) rồi gõ <code>/mcp</code>. Lệnh có mã bí mật cho quyền điều khiển app —
          không gửi cho người khác; lỡ lộ → bấm “Đổi mã”. Đóng hộp này là lệnh biến mất.<br>
          🍎 Mac: bấm Chép rồi dán thẳng vào Terminal — đừng dán qua Ghi chú / Tin nhắn (dấu nháy bị đổi thành “ ” làm mất mã → lỗi 403 / 404 “Dynamic Client Registration”).
          Không thêm bằng “Add custom connector” của Claude Desktop / claude.ai (app không dùng đăng nhập OAuth).</small>
        <div class="mcps-row"><button class="btn primary sm" type="button" data-rv-copy>📋 Chép</button></div>`;
      const ta = out.querySelector('[data-rv-cmd]');
      ta.value = r.command;
      ta.select();
      out.querySelector('[data-rv-copy]').onclick = async () => {
        ta.select();
        try { await navigator.clipboard.writeText(ta.value); } catch (_) { document.execCommand('copy'); }
        toast('Đã chép lệnh — dán vào Terminal trên máy bạn', 'ok');
      };
    };
  }

  /* ---------------------------------------------------------------- hộp xin duyệt (mọi màn) */
  function queuePending() {
    if (!canApprove()) return;
    for (const p of (M.st && M.st.pending) || []) if (!M.queue.some(q => q.rid === p.rid)) M.queue.push(p);
    drawApproval();
  }

  function drawApproval() {
    let dlg = $('#mcpsApproval');
    const p = M.queue[0];
    if (!p) { if (dlg) dlg.remove(); return; }
    if (!dlg) {
      dlg = document.createElement('div');
      dlg.id = 'mcpsApproval';
      dlg.className = 'mcps-modal';
      document.body.appendChild(dlg);
    }
    const publish = p.group === 'publish';
    dlg.innerHTML = `<div class="mcps-modal-box ${publish ? 'publish' : ''}">
      <header><span class="mcps-ic">${publish ? '📣' : '💳'}</span><div><b>${esc(p.caller || 'Claude Code')} muốn: <code>${esc(p.tool)}</code></b>
        <small>${esc(p.group_label)} · ${esc((p.at || '').slice(11))}${M.queue.length > 1 ? ` · còn ${M.queue.length - 1} yêu cầu khác` : ''}</small></div></header>
      <pre>${esc(p.summary)}</pre>
      <small class="muted">${publish ? 'Thao tác này đăng / tạo trên Facebook — chỉ chạy khi bạn bấm Cho phép.' : 'Thao tác này dùng lượt / tài khoản AI của bạn.'} Không trả lời trong 5 phút → tự huỷ.</small>
      <footer><button class="btn ghost sm mcps-deny" type="button" data-mc="deny">✗ Từ chối</button><span class="mcps-sp"></span>
        ${p.allow_grant ? '<button class="btn ghost sm" type="button" data-mc="grant" title="Không hỏi lại nhóm tốn lượt trong 1 giờ">✓ Cho phép 1 giờ</button>' : ''}
        ${p.allow_always ? '<button class="btn ghost sm" type="button" data-mc="always" title="Đăng bài này và từ nay Claude / Codex đăng bài không hỏi lại (Fanpage cần Quản trị duyệt thì bài vẫn vào Chờ duyệt). Tắt ở Kết nối MCP.">✓ Cho phép · không hỏi lại</button>' : ''}
        <button class="btn primary sm" type="button" data-mc="allow">✓ Cho phép</button></footer></div>`;
    dlg.querySelectorAll('[data-mc]').forEach(b => {
      b.onclick = async () => {
        const how = b.dataset.mc;
        const r = await call('mcp_server_approve', p.rid, how !== 'deny', how === 'grant', how === 'always');
        M.queue = M.queue.filter(q => q.rid !== p.rid);
        if (r && how === 'always') toast('📣 Từ nay Claude / Codex đăng bài không hỏi lại — tắt ở Kết nối MCP', 'ok');
        if (r) { M.st = r.state; render(); }
        drawApproval();
      };
    });
  }

  // 🌐 Giao diện Web: chỉ Quản trị duyệt được (máy chủ cũng chặn lệnh duyệt của tài khoản khác)
  const canApprove = () => !window.__VA_USER || !!window.__VA_USER.admin;

  async function update(event, data) {
    if (!canApprove()) return;
    if (event === 'mcp_server_approval' && data && data.rid) {
      if (!M.queue.some(q => q.rid === data.rid)) M.queue.push(data);
      drawApproval();
      return;
    }
    const r = await api('mcp_server_state').catch(() => null);
    if (!r || !r.ok) return;
    M.st = r.state;
    const alive = new Set(M.st.pending.map(x => x.rid));  // yêu cầu đã hết hạn / đã trả lời ở nơi khác → bỏ khỏi hộp
    M.queue = M.queue.filter(q => alive.has(q.rid));
    drawApproval();
    if (box() && box().offsetParent) { render(); loadSoon(); }
  }

  window.McpServerUI = { show, update };
})();
