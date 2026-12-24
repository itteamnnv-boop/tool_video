/* 🔌 VideoAgent MCP — Claude Code / Codex kết nối điều khiển app (app/mcp_server.py).
   1) Khung "Cho Claude điều khiển app" ở đầu màn Kết nối MCP: bật / tắt cổng, cổng, nhóm công cụ, thêm vào Claude Code,
      chép lệnh (mã bí mật đi thẳng app → Claude Code / clipboard, KHÔNG hiện trên giao diện), nhật ký lời gọi.
   2) Hộp XIN DUYỆT hiện ở mọi màn khi Claude gọi công cụ tốn lượt / đăng bài (Cho phép · Từ chối · Cho phép 1 giờ).
   Helper của app.js: $, api, esc, toast. Mở khoá quản trị: window.requireAdmin. */
(() => {
  'use strict';

  const M = { st: null, showTools: false, queue: [] };
  const box = () => $('#mcpServerBox');
  const GROUP_HINT = {
    read: 'xem dự án, thư viện, bài đăng, kế hoạch QC, Canvas, tiến trình — tự cho phép',
    draft: 'lưu bài nháp, kế hoạch QC chờ duyệt, bảng Canvas — tự cho phép',
    spend: 'tạo ảnh / video / content, chạy Canvas / workflow / Trợ lý TVC — hiện hộp xin duyệt (bật Toàn quyền: chạy luôn)',
    publish: 'đăng Fanpage, tạo chiến dịch (luôn TẠM DỪNG), xoá / dọn dữ liệu — xin duyệt từng lần (đăng bài: bật “tự xác nhận” thì không hỏi)',
  };
  const WEB = !!window.__VA_WEB;  // 🌐 đang dùng qua Giao diện Web (máy khác) — nút "Thêm vào Claude Code" chạy trên máy chủ, không dùng được
  const APPROVAL = { auto: 'tự cho phép', full: '⚡ toàn quyền', grant: 'cho phép 1 giờ', user: 'bạn duyệt', denied: 'bị từ chối', blocked: 'bị chặn' };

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
  }

  /* ---------------------------------------------------------------- khung cấu hình */
  function render() {
    const el = box();
    if (!el || !M.st) return;
    const s = M.st;
    const [cls, label] = s.running ? ['on', `Đang mở · cổng ${s.port}`] : s.error ? ['err', 'Lỗi'] : ['off', 'Đang tắt'];
    const mins = Math.ceil((s.grant_left || 0) / 60);
    el.innerHTML = `<div class="mcps">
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
            <span><b>📣 Claude / Codex tự xác nhận đăng bài</b><small>Lệnh đăng bài chạy luôn, không hiện hộp duyệt trên app — Claude tự hỏi lại bạn trước khi đăng. Fanpage bật “Mọi Fanpage phải duyệt” thì bài vẫn vào Chờ duyệt cho Quản trị. Quảng cáo, xoá dữ liệu vẫn luôn hỏi.</small></span></label>
          ${mins ? `<div class="mcps-grant">⏱ Đang cho phép nhóm tốn lượt không hỏi lại — còn ${mins} phút <button class="btn ghost sm" type="button" data-ms-revoke>Huỷ</button></div>` : ''}
          <button class="btn ghost sm mcps-toggle" type="button" data-ms-tools>${M.showTools ? '▴ Ẩn' : '▾ Xem'} ${s.tools.length} công cụ</button>
          ${M.showTools ? `<ul class="mcps-tools">${s.tools.map(t => `<li><code>${esc(t.name)}</code><span class="mcps-tag ${esc(t.group)}">${esc(t.group)}</span><small>${esc(t.desc)}</small></li>`).join('')}</ul>` : ''}</section>
      </div>
      <section class="mcps-log"><div class="mcps-row"><h4>Nhật ký Claude gọi app</h4><small class="muted">${s.calls ? `${s.calls} lời gọi trong phiên này` : ''}</small>
          <span class="mcps-sp"></span>${s.log.length ? '<button class="btn ghost sm" type="button" data-ms-clear>Xoá nhật ký</button>' : ''}</div>
        ${s.log.length ? `<table><thead><tr><th>Giờ</th><th>Công cụ</th><th>Nhóm</th><th>Duyệt</th><th>Kết quả</th></tr></thead><tbody>
          ${s.log.map(l => `<tr class="${l.ok ? '' : 'bad'}"><td>${esc((l.at || '').slice(11))}</td><td><code>${esc(l.tool)}</code>${l.caller ? `<span class="mcps-tag">${esc(l.caller)}</span>` : ''}<small title="${esc(l.args || '')}">${esc((l.args || '').slice(0, 80))}</small></td>
            <td><span class="mcps-tag ${esc(l.group)}">${esc(l.group)}</span></td><td>${esc(APPROVAL[l.approval] || l.approval || '')}</td>
            <td>${l.ok ? `✓ ${esc(l.ms)} ms` : `✗ ${esc(l.error || '')}`}</td></tr>`).join('')}</tbody></table>`
          : '<small class="muted">Chưa có lời gọi nào.</small>'}</section></div>`;
    bind(el);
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
        if (selfPub.checked && !confirm('Cho Claude / Codex tự xác nhận đăng bài (không hiện hộp duyệt trên app)?\nFanpage cần Quản trị duyệt thì bài vẫn vào Chờ duyệt; Fanpage miễn duyệt sẽ lên Facebook ngay khi Claude gọi.')) { selfPub.checked = false; return; }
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
    on('[data-ms-clear]', async () => apply(await call('mcp_server_clear_log')));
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
          không gửi cho người khác; lỡ lộ → bấm “Đổi mã”. Đóng hộp này là lệnh biến mất.</small>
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
    if (box() && box().offsetParent) render();
  }

  window.McpServerUI = { show, update };
})();
