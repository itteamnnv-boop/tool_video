/* 👥 Người dùng — tài khoản đăng nhập Giao diện Web (app/users.py): vai trò, màn được dùng, giới hạn lượt, khoá,
   đổi mật khẩu, xoá. Dữ liệu dùng chung (mỗi tác vụ ghi tên người tạo). Chỉ trong cửa sổ app (web gọi users_* bị chặn).
   Helper của app.js: $, api, esc, toast. Mở khoá quản trị: window.requireAdmin. */
(() => {
  'use strict';

  const U = { meta: null, users: [], groups: [], pages: [], sessions: {}, web: null, edit: null, gedit: null, pw: null, pedit: null,
    q: '', fRole: '', fGroup: '', roleHelp: false };  // tìm / lọc / bảng giải thích vai trò (giữ khi vẽ lại)
  const body = () => $('#usersBody');

  async function call(name, ...args) {
    try {
      const res = await api(name, ...args);
      if (res && res.ok === false && res.locked) {
        return (await window.requireAdmin('quản lý người dùng')) ? call(name, ...args) : null;
      }
      if (!res || res.ok === false) { toast((res && res.error) || 'Lỗi', 'error'); return null; }
      return res;
    } catch (err) { toast(String(err.message || err), 'error'); return null; }
  }

  async function load() {
    if (!U.meta) U.meta = await call('users_meta');
    const r = await call('users_list');
    if (r) { U.users = r.users; U.groups = r.groups || []; U.pages = r.pages || []; U.sessions = r.sessions || {}; U.usage = r.usage || {}; }
    const w = await api('web_access_state').catch(() => null);
    U.web = w && w.ok ? w.state : null;
  }

  async function show() {
    const el = body();
    if (!el) return;
    if (window.__VA_WEB) {
      el.innerHTML = '<div class="usr"><p class="muted">Quản lý người dùng chỉ làm được trong cửa sổ app trên máy chủ.</p></div>';
      return;
    }
    await load();
    render();
  }

  const roleLabel = r => (U.meta && U.meta.roles[r] ? U.meta.roles[r].label : r);
  const limText = l => `${l.concurrent ? `${l.concurrent} cùng lúc` : 'không giới hạn cùng lúc'} · ${l.daily ? `${l.daily} lượt/ngày` : 'không giới hạn/ngày'}`;

  const initials = name => {
    const w = String(name || '?').trim().split(/\s+/).filter(Boolean);
    return ((w[0] || '?')[0] + (w.length > 1 ? w[w.length - 1][0] : '')).toUpperCase();
  };
  const scrNames = list => list.map(s => U.meta.screens[s] || s);
  const mb = n => (n === undefined ? '—' : `${n} MB`);

  function scrText(u) {
    if (u.admin) return '<span>Tất cả màn</span>';
    const names = scrNames(u.screens);
    if (!names.length) return '<span class="warn-text">Chưa có màn nào</span>';
    const head = names.slice(0, 3).join(', ');
    const acts = u.acts || {};  // rê chuột: từng màn + thao tác được phép
    const detail = u.screens.map(s => {
      const a = acts[s];
      return `${U.meta.screens[s] || s}: ${a ? (a.length ? a.map(x => ACT_LABEL[x] || x).join(', ') : 'chỉ xem') : ''}`;
    }).join('\n');
    return `<span title="${esc(detail)}">${esc(head)}${names.length > 3 ? ` <b class="usr-more-n">+${names.length - 3}</b>` : ''}${u.custom_screens ? ' <i class="muted">(tuỳ chỉnh)</i>' : ''}</span>`;
  }

  /** 📣 tóm tắt page được dùng: pages = null (tất cả) | [id…]; admin = tất cả. */
  const pageName = id => (U.pages.find(p => p.id === id) || {}).name || id;
  function pageText(pages, admin) {
    if (admin || pages == null) return '<span title="Dùng được mọi Fanpage">📣 Tất cả page</span>';
    const ids = pages.filter(id => U.pages.some(p => p.id === id));
    if (!ids.length) return '<span class="warn-text" title="Chưa được đăng / tương tác Fanpage nào">📣 Chưa có page</span>';
    return `<span title="${esc(ids.map(pageName).join('\n'))}">📣 ${ids.length} page</span>`;
  }
  const hasPage = (pages, id) => pages == null || pages.includes(id);

  function rowHtml(u) {
    const sess = U.sessions[u.username] || 0;
    const usage = U.usage ? U.usage[u.username] : undefined;
    const hint = (U.meta.roles[u.role] || {}).hint || '';
    return `<div class="usr-row ${u.disabled ? 'off' : ''}" data-u-row data-q="${esc(`${u.name} ${u.username}`.toLowerCase())}" data-role="${esc(u.role)}" data-group="${esc(u.group || '')}">
      <div class="usr-av ${esc(u.role)}">${esc(initials(u.name))}</div>
      <div class="usr-main">
        <div class="usr-l1"><b class="usr-name">${esc(u.name)}</b><span class="mono muted">${esc(u.username)}</span>
          <span class="usr-tag ${esc(u.role)}" title="${esc(hint)}">${esc(roleLabel(u.role))}</span>
          ${u.group_name ? `<span class="usr-chip" title="${u.own ? 'Thuộc nhóm nhưng dùng quyền riêng' : 'Dùng quyền của nhóm'}">👥 ${esc(u.group_name)}${u.own ? ' · chỉnh riêng' : ''}</span>` : ''}
          ${u.disabled ? '<span class="usr-tag off">đã khoá</span>' : ''}</div>
        <div class="usr-l2">${scrText(u)}<span class="usr-dot">·</span>${pageText(u.pages, u.admin)}<span class="usr-dot">·</span><span>${u.admin ? 'Không giới hạn' : esc(limText(u.limits))}</span></div>
      </div>
      <div class="usr-meta">
        <span title="Lượt tạo hôm nay">⚡ ${u.today} lượt</span>
        <span title="Dung lượng thư mục video của người này">💾 ${esc(mb(usage))}</span>
        <span class="${sess ? 'on' : 'muted'}" title="Số thiết bị đang đăng nhập Giao diện Web">${sess ? `● ${sess} thiết bị` : '○ không online'}</span>
      </div>
      <div class="usr-act"><button class="btn ghost sm" type="button" data-u-edit="${esc(u.username)}">Sửa</button>
        <div class="usr-more"><button class="btn ghost sm" type="button" data-u-more title="Thêm thao tác">⋯</button>
          <div class="usr-menu" hidden>
            <button type="button" data-u-pw="${esc(u.username)}">🔑 Đổi mật khẩu</button>
            <button type="button" data-u-lock="${esc(u.username)}">${u.disabled ? '🔓 Mở khoá' : '🔒 Khoá tài khoản'}</button>
            <button type="button" class="danger" data-u-del="${esc(u.username)}" title="Video / ảnh đã tạo vẫn giữ">🗑 Xoá tài khoản</button>
          </div></div></div>
    </div>`;
  }

  function render() {
    const el = body();
    if (!el || !U.meta) return;
    const web = U.web;
    const online = U.users.filter(u => U.sessions[u.username]).length;
    const host = U.usage ? U.usage[''] : undefined;
    const drawer = U.edit || U.gedit || U.pw || U.pedit;
    el.innerHTML = `<div class="usr">
      <header class="usr-head"><span class="usr-ic">👥</span>
        <div class="usr-title"><h2>Người dùng</h2>
          <p class="muted">Tài khoản đăng nhập <b>Giao diện Web</b> — mỗi người có không gian riêng (video, ảnh, Canvas, bài đăng…). Cửa sổ app trên máy này luôn toàn quyền.
            <button type="button" class="usr-link" data-u-roles>ⓘ Vai trò là gì?</button></p></div>
        <span class="usr-sp"></span>
        <button class="btn ghost sm" type="button" data-u-gnew>＋ Thêm nhóm</button>
        <button class="btn primary sm" type="button" data-u-new>＋ Thêm người dùng</button></header>
      ${web && !web.running ? `<div class="usr-note">🌐 Giao diện Web đang tắt — bật ở <a href="#" data-u-go="mcp">Kết nối MCP → Giao diện Web</a> để mọi người đăng nhập được.</div>` : ''}
      <div class="usr-stats">
        <div class="usr-stat"><b>${U.users.length}</b><span>người dùng</span></div>
        <div class="usr-stat"><b class="${online ? 'on' : ''}">${online}</b><span>đang đăng nhập</span></div>
        <div class="usr-stat"><b>${(U.groups || []).length}</b><span>nhóm</span></div>
        <div class="usr-stat" title="Dữ liệu cũ (trước khi có người dùng) thuộc không gian Máy chủ — chọn “🗂” trên thanh trên cùng để xem không gian từng người"><b>${esc(mb(host))}</b><span>Máy chủ</span></div>
      </div>
      <div class="usr-roles" data-u-rolehelp ${U.roleHelp ? '' : 'hidden'}>${Object.entries(U.meta.roles).map(([k, r]) => `<div class="usr-role"><span class="usr-tag ${k}">${esc(r.label)}</span><small>${esc(r.hint)}</small></div>`).join('')}
        <small class="muted usr-roles-note">Chọn “🗂” trên thanh trên cùng để xem không gian của từng người; nút ⇄ ở thư viện / bài đăng để chuyển cho người khác.</small></div>
      ${groupsHtml()}
      ${pagesHtml()}
      ${U.users.length ? `<div class="usr-tools">
          <input type="search" class="usr-search" data-u-q placeholder="🔍 Tìm tên / tên đăng nhập…" value="${esc(U.q || '')}">
          <label>Vai trò<select data-u-frole><option value="">Tất cả</option>${Object.entries(U.meta.roles).map(([k, r]) => `<option value="${k}" ${U.fRole === k ? 'selected' : ''}>${esc(r.label)}</option>`).join('')}</select></label>
          ${(U.groups || []).length ? `<label>Nhóm<select data-u-fgroup><option value="">Tất cả</option><option value="-" ${U.fGroup === '-' ? 'selected' : ''}>Không nhóm</option>${U.groups.map(g => `<option value="${esc(g.id)}" ${U.fGroup === g.id ? 'selected' : ''}>${esc(g.name)}</option>`).join('')}</select></label>` : ''}
          <span class="usr-sp"></span><small class="muted" data-u-count></small></div>
        <div class="usr-list">${U.users.map(rowHtml).join('')}<div class="usr-empty sm" data-u-nomatch hidden>Không có người dùng nào khớp bộ lọc.</div></div>`
    : '<div class="usr-empty">Chưa có người dùng nào. Bấm “＋ Thêm người dùng” — tài khoản đầu tiên nên là Quản trị.</div>'}
    </div>
    ${drawer ? `<div class="usr-drawer-bg" data-u-close></div><aside class="usr-drawer">${U.pw ? pwHtml() : U.pedit ? pageFormHtml() : formHtml()}</aside>` : ''}`;
    bind(el);
    filterRows(el);
  }

  function filterRows(el) {
    const q = (U.q || '').trim().toLowerCase();
    let shown = 0;
    const rows = el.querySelectorAll('[data-u-row]');
    rows.forEach(r => {
      const g = r.dataset.group;
      const ok = (!q || r.dataset.q.includes(q)) && (!U.fRole || r.dataset.role === U.fRole)
        && (!U.fGroup || (U.fGroup === '-' ? !g : g === U.fGroup));
      r.hidden = !ok;
      shown += ok;
    });
    const none = el.querySelector('[data-u-nomatch]');
    if (none) none.hidden = shown > 0;
    const cnt = el.querySelector('[data-u-count]');
    if (cnt) cnt.textContent = shown === rows.length ? `${rows.length} người` : `${shown} / ${rows.length} người`;
    el.querySelectorAll('[data-u-gfilter]').forEach(c => c.classList.toggle('on', c.dataset.uGfilter === U.fGroup));
  }

  const groupSum = g => `Theo nhóm “${g.name}”: ${g.role_label} · ${g.admin ? 'mọi màn' : `${g.screens.length} màn`} · ${g.admin || g.pages == null ? 'tất cả page' : `${g.pages.filter(id => U.pages.some(p => p.id === id)).length} page`} · ${g.admin ? 'không giới hạn' : limText(g.limits)}`;

  /** Ô quyền dùng chung cho người dùng / nhóm: vai trò, giới hạn, màn được dùng. cfg = {role, screens: null|[..], limits}. */
  /* ---- phân quyền theo màn + thao tác: {màn: [edit|spend|publish]} */
  const ACT_KEYS = ['edit', 'spend', 'publish'];
  const ACT_LABEL = { edit: 'Tạo & sửa', spend: 'Tạo bằng AI', publish: 'Đăng / QC' };
  const ACT_HINT = { edit: 'Lưu, sửa, xoá, sắp xếp… trong màn', spend: 'Tạo video / ảnh / nội dung, chạy Canvas, Workflow… (tốn lượt AI)',
    publish: 'Đăng Fanpage, hẹn giờ, bật / tắt quảng cáo, đổi ngân sách, duyệt đăng' };
  const applic = () => U.meta.applicable || Object.fromEntries(Object.keys(U.meta.screens).map(s => [s, ['edit']]));
  /** Quyền mẫu của vai trò {màn: [thao tác]}. */
  const rolePerms = k => {
    const r = U.meta.roles[k] || U.meta.roles.viewer;
    return r.perms || Object.fromEntries(r.screens.map(s => [s, ['edit']]));
  };
  /** cfg.screens (null | list cũ | dict) → dict; null → mẫu của vai trò. */
  const toPerms = (screens, roleKey) => {
    if (screens == null) return rolePerms(roleKey);
    if (Array.isArray(screens)) {
      const preset = rolePerms(roleKey);
      return Object.fromEntries(screens.map(s => [s, (preset[s] || ['edit']).filter(a => (applic()[s] || []).includes(a))]));
    }
    return screens;
  };

  function matrixHtml(perms, custom) {
    const ap = applic();
    return `<table class="usr-matrix"><thead><tr><th>Màn</th><th title="Thấy và mở được màn (bỏ hết ô bên phải = chỉ xem)">Dùng</th>
        ${ACT_KEYS.map(a => `<th title="${esc(ACT_HINT[a])}">${esc(ACT_LABEL[a])}</th>`).join('')}</tr></thead><tbody>
      ${Object.entries(U.meta.screens).map(([k, l]) => {
    const on = Object.prototype.hasOwnProperty.call(perms, k);
    const acts = perms[k] || [];
    return `<tr data-u-mrow="${k}" class="${on ? '' : 'no'}"><td>${esc(l)}</td>
          <td><input type="checkbox" name="scr" value="${k}" ${on ? 'checked' : ''} ${custom ? '' : 'disabled'}></td>
          ${ACT_KEYS.map(a => ((ap[k] || []).includes(a)
    ? `<td><input type="checkbox" name="act" data-s="${k}" value="${a}" ${on && acts.includes(a) ? 'checked' : ''} ${custom && on ? '' : 'disabled'}></td>`
    : '<td class="na" title="Màn này không có thao tác này">·</td>')).join('')}</tr>`;
  }).join('')}</tbody></table>`;
  }

  function permHtml(cfg) {
    const roleKey = U.meta.roles[cfg.role] ? cfg.role : 'viewer';
    const role = U.meta.roles[roleKey];
    const admin = roleKey === 'admin';
    const custom = cfg.screens != null && !admin;  // Quản trị luôn mọi màn — bỏ qua “tuỳ chỉnh” cũ còn lưu
    const perms = custom ? toPerms(cfg.screens, roleKey) : rolePerms(roleKey);
    const lim = { ...U.meta.limits, ...(cfg.limits || {}) };
    return `<div class="usr-grid">
        <label>Vai trò<select name="role">${Object.entries(U.meta.roles).map(([k, r]) => `<option value="${k}" ${k === roleKey ? 'selected' : ''}>${esc(r.label)}</option>`).join('')}</select>
          <small class="muted" data-u-hint>${esc(role.hint)}</small></label>
        <label>Tác vụ chạy cùng lúc<input type="number" min="0" max="99" name="concurrent" value="${esc(lim.concurrent)}" ${admin ? 'disabled' : ''}><small class="muted" data-u-lim>${admin ? 'Quản trị không giới hạn' : '0 = không giới hạn'}</small></label>
        <label>Lượt tạo mỗi ngày<input type="number" min="0" max="999" name="daily" value="${esc(lim.daily)}" ${admin ? 'disabled' : ''}><small class="muted" data-u-lim>${admin ? 'Quản trị không giới hạn' : '0 = không giới hạn'}</small></label>
      </div>
      <div class="usr-admin-note" data-u-adminnote ${admin ? '' : 'hidden'}>👑 Quản trị dùng được mọi màn (kể cả Cài đặt, Kết nối MCP, Người dùng), không giới hạn tác vụ / lượt tạo.</div>
      <fieldset class="usr-screens ${custom ? '' : 'off'}" ${admin ? 'hidden' : ''}><legend>Quyền theo màn
          <label class="usr-inline"><input type="checkbox" name="custom" ${custom ? 'checked' : ''}> tuỳ chỉnh (bỏ tick = theo mẫu của vai trò)</label></legend>
        <div class="usr-mtools" data-u-mtools ${custom ? '' : 'hidden'}>
          <button type="button" class="btn ghost sm" data-u-mall="full">✅ Đầy đủ tất cả</button>
          <button type="button" class="btn ghost sm" data-u-mall="view">👁 Chỉ xem tất cả</button>
          <button type="button" class="btn ghost sm" data-u-mall="none">✕ Bỏ hết</button>
          <small class="muted">Tick “Dùng” = mở màn với đủ chức năng; bỏ bớt ô bên phải để hạn chế (bỏ hết = chỉ xem).</small></div>
        <div data-u-matrix>${matrixHtml(perms, custom)}</div>
        <small class="muted">Cài đặt, tài khoản AI, cài công cụ, Kết nối MCP, Người dùng, cập nhật app: chỉ Quản trị.</small></fieldset>
      ${pagesFieldHtml(cfg.pages === undefined ? null : cfg.pages, admin)}`;
  }

  /** 📣 Fanpage được dùng: pages = null (tất cả) | [id…]. */
  function pagesFieldHtml(pages, admin) {
    const all = pages == null;
    const list = U.pages.length
      ? `<div class="usr-plist" data-u-plist>${U.pages.map(p => `<label class="usr-pitem ${p.connected ? '' : 'off'}">
          <input type="checkbox" name="pg" value="${esc(p.id)}" ${all || pages.includes(p.id) ? 'checked' : ''} ${all ? 'disabled' : ''}>
          ${p.picture ? `<img src="${esc(p.picture)}" alt="">` : '<span class="usr-pic">📣</span>'}
          <span>${esc(p.name || p.id)}${p.connected ? '' : ' <small class="muted">(chưa kết nối)</small>'}</span></label>`).join('')}</div>`
      : '<small class="warn-text">Chưa tải danh sách Fanpage — vào Cài đặt → Facebook · Meta → tải page.</small>';
    return `<fieldset class="usr-pages" data-u-pages ${admin ? 'hidden' : ''}><legend>📣 Fanpage được dùng</legend>
        <div class="usr-pmode">
          <label class="usr-inline"><input type="radio" name="pmode" value="all" ${all ? 'checked' : ''}> Tất cả page</label>
          <label class="usr-inline"><input type="radio" name="pmode" value="pick" ${all ? '' : 'checked'}> Chỉ page được chọn</label>
          <span class="usr-sp"></span>
          <button type="button" class="btn ghost sm" data-u-pall="1" ${all ? 'hidden' : ''}>Chọn hết</button>
          <button type="button" class="btn ghost sm" data-u-pall="0" ${all ? 'hidden' : ''}>Bỏ hết</button></div>
        ${list}
        <small class="muted">Chỉ thấy, đăng bài, hẹn giờ, chạy quảng cáo, duyệt đăng (Canvas, Workflow, Chiến dịch, TVC…) với các page này.</small></fieldset>`;
  }

  /** 📣 Danh sách Fanpage + ai được dùng; "Sửa" → tick người / nhóm cho page. */
  function pagesHtml() {
    if (!U.pages.length) return '';
    const groups = U.groups || [];
    return `<section class="usr-groups usr-fp">
      <div class="usr-gh"><h3>📣 Quản lý Fanpage</h3><small class="muted">Ai được đăng / tương tác page nào · Quản trị luôn dùng mọi page</small></div>
      <div class="usr-fplist">${U.pages.map(p => {
    const gs = groups.filter(g => !g.admin && hasPage(g.pages, p.id)).map(g => `👥 ${g.name}`);
    const us = U.users.filter(u => !u.admin && !u.by_group && hasPage(u.pages, p.id)).map(u => u.name);
    const who = [...gs, ...us];
    return `<div class="usr-fprow">
          ${p.picture ? `<img src="${esc(p.picture)}" alt="">` : '<span class="usr-pic">📣</span>'}
          <div class="usr-fpmain"><span><b>${esc(p.name || p.id)}</b>${p.connected ? '' : ' <small class="muted">(chưa kết nối)</small>'}
            ${(p.by || []).length ? ` <small class="usr-chip" title="Người dùng tự kết nối Facebook của họ — luôn dùng được page này">🔗 do ${esc(p.by.map(n => (U.users.find(x => x.username === n) || {}).name || n).join(', '))} tự kết nối</small>` : ''}</span>
            <small class="${who.length ? 'muted' : 'warn-text'}">${who.length ? esc(who.join(' · ')) : 'Chỉ Quản trị'}</small></div>
          <button class="btn ghost sm" type="button" data-u-pedit="${esc(p.id)}">Sửa</button></div>`;
  }).join('')}</div></section>`;
  }

  function pageFormHtml() {
    const p = U.pages.find(x => x.id === U.pedit);
    if (!p) return '';
    const groups = (U.groups || []).filter(g => !g.admin);
    const own = U.users.filter(u => !u.admin && !u.by_group);
    const via = U.users.filter(u => !u.admin && u.by_group);
    return `<form class="usr-form" data-u-pform><h3>📣 Ai được dùng “${esc(p.name || p.id)}”</h3>
      ${groups.length ? `<fieldset class="usr-pages"><legend>Nhóm</legend><div class="usr-plist">${groups.map(g => `<label class="usr-pitem">
          <input type="checkbox" name="pg_g" value="${esc(g.id)}" ${hasPage(g.pages, p.id) ? 'checked' : ''}><span>👥 ${esc(g.name)} <small class="muted">${g.members.length} người</small></span></label>`).join('')}</div></fieldset>` : ''}
      <fieldset class="usr-pages"><legend>Người dùng (quyền riêng)</legend>${own.length ? `<div class="usr-plist">${own.map(u => `<label class="usr-pitem">
          <input type="checkbox" name="pg_u" value="${esc(u.username)}" ${hasPage(u.pages, p.id) ? 'checked' : ''}><span>${esc(u.name)} <small class="mono muted">${esc(u.username)}</small></span></label>`).join('')}</div>`
    : '<small class="muted">Không có ai — mọi người đang theo nhóm.</small>'}</fieldset>
      ${via.length ? `<small class="muted">Theo nhóm (đổi ở nhóm): ${esc(via.map(u => `${u.name} (${u.group_name})`).join(', '))}</small>` : ''}
      <small class="muted">Người / nhóm đang “Tất cả page” mà bỏ tick → chuyển sang “Chỉ page được chọn” (giữ mọi page khác).${(p.by || []).length ? ' Người tự kết nối page này luôn dùng được (bỏ tick không gỡ).' : ''}</small>
      <footer><button class="btn ghost sm" type="button" data-u-cancel>Huỷ</button><button class="btn primary sm" type="submit">Lưu</button></footer></form>`;
  }

  function formHtml() {
    if (U.gedit) return groupFormHtml();
    const isNew = U.edit === '__new';
    const u = isNew ? { username: '', name: '', group: null, own: false, cfg: { role: U.users.length ? 'editor' : 'admin', screens: null, limits: { ...U.meta.limits }, pages: [] } }
      : U.users.find(x => x.username === U.edit);
    if (!u) return '';
    const groups = U.groups || [];
    const g = groups.find(x => x.id === u.group);
    return `<form class="usr-form" data-u-form data-kind="user">
      <h3>${isNew ? 'Thêm người dùng' : `Sửa “${esc(u.name)}”`}</h3>
      <div class="usr-grid">
        <label>Tên đăng nhập<input name="username" value="${esc(u.username)}" ${isNew ? '' : 'disabled'} placeholder="vd: lan.mkt" autocomplete="off"></label>
        <label>Tên hiển thị<input name="name" value="${esc(u.name === u.username ? '' : u.name)}" placeholder="vd: Lan — Marketing"></label>
        ${groups.length ? `<label>Nhóm<select name="group"><option value="">— Không nhóm (quyền riêng) —</option>${groups.map(x => `<option value="${esc(x.id)}" ${x.id === u.group ? 'selected' : ''}>${esc(x.name)}</option>`).join('')}</select>
          <small class="muted">Thành viên dùng quyền của nhóm</small></label>` : ''}
        ${isNew ? `<label>Mật khẩu<input type="password" name="password" autocomplete="new-password" placeholder="ít nhất 6 ký tự"></label>
          <label>Nhập lại<input type="password" name="password2" autocomplete="new-password"></label>` : ''}
      </div>
      <div class="usr-ginfo" data-u-ginfo ${g ? '' : 'hidden'}><span>👥 <span data-u-gsum>${g ? esc(groupSum(g)) : ''}</span></span>
        <label class="usr-inline"><input type="checkbox" name="own" ${u.own ? 'checked' : ''}> Chỉnh riêng cho người này</label></div>
      <div class="usr-perm" data-u-perm ${g && !u.own ? 'hidden' : ''}>${permHtml(u.cfg || { role: u.role, screens: u.custom_screens ? u.screens : null, limits: u.limits, pages: u.pages })}</div>
      <footer><button class="btn ghost sm" type="button" data-u-cancel>Huỷ</button><button class="btn primary sm" type="submit">${isNew ? 'Tạo tài khoản' : 'Lưu'}</button></footer>
    </form>`;
  }

  function groupFormHtml() {
    const isNew = U.gedit === '__new';
    const g = isNew ? { name: '', cfg: { role: 'editor', screens: null, limits: { ...U.meta.limits }, pages: [] }, members: [] }
      : (U.groups || []).find(x => x.id === U.gedit);
    if (!g) return '';
    const names = g.members.map(n => (U.users.find(x => x.username === n) || {}).name || n);
    return `<form class="usr-form" data-u-form data-kind="group">
      <h3>${isNew ? 'Thêm nhóm' : `Sửa nhóm “${esc(g.name)}”`}</h3>
      <div class="usr-grid"><label>Tên nhóm<input name="gname" value="${esc(g.name)}" placeholder="vd: Marketing" maxlength="40" autocomplete="off"></label></div>
      <div class="usr-perm" data-u-perm>${permHtml(g.cfg)}</div>
      <small class="muted">${isNew ? 'Thêm người vào nhóm ở form Sửa người dùng → ô “Nhóm”.'
    : `${g.members.length} thành viên${names.length ? `: ${esc(names.join(', '))}` : ''} — lưu là áp ngay cho mọi thành viên (trừ người “chỉnh riêng”).`}</small>
      <footer><button class="btn ghost sm" type="button" data-u-cancel>Huỷ</button><button class="btn primary sm" type="submit">${isNew ? 'Tạo nhóm' : 'Lưu nhóm'}</button></footer>
    </form>`;
  }

  function groupsHtml() {
    const groups = U.groups || [];
    if (!groups.length) {
      return '<div class="usr-hint">👥 <b>Nhóm</b> — đặt quyền 1 lần cho nhiều người (vd: Marketing, Thiết kế). Bấm “＋ Thêm nhóm” rồi chọn nhóm cho từng người.</div>';
    }
    return `<section class="usr-groups">
      <div class="usr-gh"><h3>👥 Nhóm</h3><small class="muted">Bấm vào nhóm để lọc danh sách · người trong nhóm dùng vai trò, màn, giới hạn của nhóm</small></div>
      <div class="usr-glist">${groups.map(g => `<div class="usr-gcard" data-u-gfilter="${esc(g.id)}" title="Bấm để chỉ xem thành viên nhóm này">
          <div class="usr-gtop"><b>${esc(g.name)}</b><span class="usr-tag ${esc(g.role)}">${esc(g.role_label)}</span></div>
          <small class="muted">${g.admin ? 'Mọi màn' : `${g.screens.length} màn${g.custom_screens ? ' (tuỳ chỉnh)' : ''}`} · ${pageText(g.pages, g.admin)} · ${g.admin ? 'Không giới hạn' : esc(limText(g.limits))}</small>
          <div class="usr-gbot"><small>${g.members.length} thành viên</small>
            <span class="usr-gact"><button class="btn ghost sm" type="button" data-u-gedit="${esc(g.id)}">Sửa</button>
            <button class="btn danger sm" type="button" data-u-gdel="${esc(g.id)}" title="Xoá nhóm (thành viên quay về quyền riêng)">🗑</button></span></div></div>`).join('')}</div>
    </section>`;
  }

  function pwHtml() {
    const u = U.users.find(x => x.username === U.pw);
    if (!u) return '';
    return `<form class="usr-form" data-u-pwform><h3>Đổi mật khẩu “${esc(u.name)}”</h3>
      <div class="usr-grid"><label>Mật khẩu mới<input type="password" name="p1" autocomplete="new-password"></label>
        <label>Nhập lại<input type="password" name="p2" autocomplete="new-password"></label></div>
      <small class="muted">Người này sẽ bị đăng xuất ở mọi thiết bị.</small>
      <footer><button class="btn ghost sm" type="button" data-u-cancel>Huỷ</button><button class="btn primary sm" type="submit">Đổi mật khẩu</button></footer></form>`;
  }

  const closeMenus = el => el.querySelectorAll('.usr-menu').forEach(m => { m.hidden = true; });
  let globalBound = false;
  function bindGlobal() {  // 1 lần: bấm ra ngoài → đóng menu ⋯; Esc → đóng ngăn sửa
    if (globalBound) return;
    globalBound = true;
    document.addEventListener('click', e => {
      const el = body();
      if (el && !e.target.closest('.usr-more')) closeMenus(el);
    });
    document.addEventListener('keydown', e => {
      const el = body();
      if (e.key !== 'Escape' || !el || !el.offsetParent) return;
      if (el.querySelector('.usr-menu:not([hidden])')) { closeMenus(el); return; }
      if (U.edit || U.gedit || U.pw || U.pedit) { U.edit = null; U.gedit = null; U.pw = null; U.pedit = null; render(); }
    });
  }

  function bind(el) {
    const on = (sel, fn) => el.querySelectorAll(sel).forEach(b => { b.onclick = e => { e.preventDefault(); fn(b); }; });
    const apply = r => { if (r) { U.users = r.users; if (r.groups) U.groups = r.groups; } return r; };
    const open = (edit, gedit, pw, pedit = null) => { U.edit = edit; U.gedit = gedit; U.pw = pw; U.pedit = pedit; render(); };
    on('[data-u-pedit]', b => open(null, null, null, b.dataset.uPedit));
    const pf2 = el.querySelector('[data-u-pform]');
    if (pf2) {
      pf2.onsubmit = async e => {
        e.preventDefault();
        const users = [...pf2.querySelectorAll('[name="pg_u"]:checked')].map(x => x.value);
        const groups = [...pf2.querySelectorAll('[name="pg_g"]:checked')].map(x => x.value);
        if (apply(await call('users_page_access', U.pedit, users, groups))) { toast('Đã lưu quyền page', 'ok'); U.pedit = null; show(); }
      };
    }
    on('[data-u-new]', () => { open('__new', null, null); el.querySelector('[name="username"]').focus(); });
    on('[data-u-edit]', b => open(b.dataset.uEdit, null, null));
    on('[data-u-pw]', b => { open(null, null, b.dataset.uPw); el.querySelector('[name="p1"]').focus(); });
    on('[data-u-cancel]', () => open(null, null, null));
    on('[data-u-gnew]', () => { open(null, '__new', null); el.querySelector('[name="gname"]').focus(); });
    on('[data-u-gedit]', b => open(null, b.dataset.uGedit, null));
    on('[data-u-gdel]', async b => {
      const g = (U.groups || []).find(x => x.id === b.dataset.uGdel);
      if (!g || !confirm(`Xoá nhóm “${g.name}”? ${g.members.length ? `${g.members.length} thành viên sẽ quay về quyền riêng của họ.` : 'Nhóm chưa có thành viên.'}`)) return;
      if (apply(await call('users_group_delete', g.id))) { toast('Đã xoá nhóm', 'ok'); if (U.gedit === g.id) U.gedit = null; show(); }
    });
    on('[data-u-go]', b => window.navigate && window.navigate(b.dataset.uGo));
    on('[data-u-roles]', () => {
      U.roleHelp = !U.roleHelp;
      const p = el.querySelector('[data-u-rolehelp]');
      if (p) p.hidden = !U.roleHelp;
    });
    on('[data-u-close]', () => open(null, null, null));
    on('[data-u-more]', b => {
      const m = b.nextElementSibling, was = !m.hidden;
      closeMenus(el);
      m.hidden = was;
    });
    const q = el.querySelector('[data-u-q]'), fr = el.querySelector('[data-u-frole]'), fg = el.querySelector('[data-u-fgroup]');
    if (q) q.oninput = () => { U.q = q.value; filterRows(el); };
    if (fr) fr.onchange = () => { U.fRole = fr.value; filterRows(el); };
    if (fg) fg.onchange = () => { U.fGroup = fg.value; filterRows(el); };
    el.querySelectorAll('[data-u-gfilter]').forEach(c => {
      c.onclick = e => {
        if (e.target.closest('button')) return;  // Sửa / Xoá của thẻ nhóm
        U.fGroup = U.fGroup === c.dataset.uGfilter ? '' : c.dataset.uGfilter;
        if (fg) fg.value = U.fGroup;
        filterRows(el);
      };
    });
    bindGlobal();
    on('[data-u-lock]', async b => {
      const u = U.users.find(x => x.username === b.dataset.uLock);
      if (!u.disabled && !confirm(`Khoá “${u.name}”? Người này bị đăng xuất và không đăng nhập được nữa (tác vụ đang chạy vẫn chạy tiếp).`)) return;
      if (apply(await call('users_update', u.username, { disabled: !u.disabled }))) { toast(u.disabled ? 'Đã mở khoá' : 'Đã khoá tài khoản', 'ok'); show(); }
    });
    on('[data-u-del]', async b => {
      const u = U.users.find(x => x.username === b.dataset.uDel);
      if (!confirm(`Xoá tài khoản “${u.name}”? Video / ảnh / bài đăng người này đã tạo vẫn giữ nguyên.`)) return;
      if (apply(await call('users_delete', u.username))) { toast('Đã xoá tài khoản', 'ok'); show(); }
    });
    const form = el.querySelector('[data-u-form]');
    if (form) {
      const kind = form.dataset.kind;
      const role = form.querySelector('[name="role"]'), custom = form.querySelector('[name="custom"]');
      const gsel = form.querySelector('[name="group"]'), own = form.querySelector('[name="own"]');
      const sync = () => {
        if (kind === 'user') {  // thuộc nhóm → ẩn ô quyền (dùng của nhóm) trừ khi “chỉnh riêng”
          const g = (U.groups || []).find(x => x.id === (gsel ? gsel.value : ''));
          form.querySelector('[data-u-ginfo]').hidden = !g;
          if (g) form.querySelector('[data-u-gsum]').textContent = groupSum(g);
          form.querySelector('[data-u-perm]').hidden = !!g && !own.checked;
        }
        const r = U.meta.roles[role.value];
        const admin = role.value === 'admin';
        form.querySelector('[data-u-hint]').textContent = r.hint;
        const fs = form.querySelector('.usr-screens');
        fs.hidden = admin;
        fs.classList.toggle('off', !custom.checked);
        form.querySelector('[data-u-adminnote]').hidden = !admin;
        const pfs = form.querySelector('[data-u-pages]');  // 📣 Quản trị: mọi page → ẩn
        if (pfs) {
          pfs.hidden = admin;
          const all = (form.querySelector('[name="pmode"]:checked') || {}).value !== 'pick';
          pfs.querySelectorAll('[name="pg"]').forEach(c => { c.disabled = all; if (all) c.checked = true; });
          pfs.querySelectorAll('[data-u-pall]').forEach(b => { b.hidden = all; });
        }
        form.querySelectorAll('[name="concurrent"],[name="daily"]').forEach(i => { i.disabled = admin; });
        form.querySelectorAll('[data-u-lim]').forEach(s => { s.textContent = admin ? 'Quản trị không giới hạn' : '0 = không giới hạn'; });
        form.querySelector('[data-u-mtools]').hidden = !custom.checked;
        if (!custom.checked) {  // theo vai trò → hiện quyền mẫu (khoá)
          form.querySelector('[data-u-matrix]').innerHTML = matrixHtml(rolePerms(role.value), false);
        } else {
          form.querySelectorAll('[data-u-mrow]').forEach(tr => {
            const on = tr.querySelector('[name="scr"]');
            on.disabled = false;
            tr.classList.toggle('no', !on.checked);
            tr.querySelectorAll('[name="act"]').forEach(a => { a.disabled = !on.checked; });
          });
        }
      };
      // bảng quyền: tick “Dùng” → đủ thao tác của màn; bỏ → bỏ hết; tick thao tác → tự tick “Dùng”
      form.addEventListener('change', e => {
        const t = e.target;
        if (t.name === 'scr') {
          t.closest('tr').querySelectorAll('[name="act"]').forEach(a => { a.checked = t.checked; });
          sync();
        }
        if (t.name === 'pmode') sync();
      });
      form.querySelectorAll('[data-u-mall]').forEach(b => {
        b.onclick = () => {
          const mode = b.dataset.uMall;
          form.querySelectorAll('[name="scr"]').forEach(cb => { cb.checked = mode !== 'none'; });
          form.querySelectorAll('[name="act"]').forEach(cb => { cb.checked = mode === 'full'; });
          sync();
        };
      });
      form.querySelectorAll('[data-u-pall]').forEach(b => {
        b.onclick = () => form.querySelectorAll('[name="pg"]').forEach(c => { c.checked = b.dataset.uPall === '1'; });
      });
      role.onchange = () => {  // đổi vai trò khi đang tuỳ chỉnh → điền mẫu của vai trò mới (sửa tiếp được)
        if (custom.checked && role.value !== 'admin') form.querySelector('[data-u-matrix]').innerHTML = matrixHtml(rolePerms(role.value), true);
        sync();
      };
      custom.onchange = () => {
        if (custom.checked) form.querySelector('[data-u-matrix]').innerHTML = matrixHtml(rolePerms(role.value), true);
        sync();
      };
      if (gsel) gsel.onchange = sync;
      if (own) own.onchange = sync;
      form.onsubmit = async e => {
        e.preventDefault();
        const f = new FormData(form);
        const admin = role.value === 'admin';  // Quản trị: mọi màn, không giới hạn → không gửi màn / giới hạn (ô bị khoá)
        const perm = {
          role: role.value,
          screens: custom.checked && !admin ? Object.fromEntries([...form.querySelectorAll('[name="scr"]:checked')].map(x => [x.value,
            [...form.querySelectorAll(`[name="act"][data-s="${x.value}"]:checked`)].map(a => a.value)])) : null,
        };
        if (!admin) perm.limits = { concurrent: Number(f.get('concurrent') || 0), daily: Number(f.get('daily') || 0) };
        if (!admin && form.querySelector('[data-u-pages]')) {  // 📣 null = tất cả page
          perm.pages = f.get('pmode') === 'pick' ? [...form.querySelectorAll('[name="pg"]:checked')].map(x => x.value) : null;
        }
        let r;
        if (kind === 'group') {
          const isNew = U.gedit === '__new';
          r = await call('users_group_save', isNew ? '' : U.gedit, { name: String(f.get('gname') || '').trim(), ...perm });
          if (apply(r)) { toast(isNew ? 'Đã tạo nhóm' : 'Đã lưu nhóm — áp ngay cho thành viên', 'ok'); U.gedit = null; show(); }
          return;
        }
        const inGroup = !!(gsel && gsel.value);
        const data = { name: f.get('name') || '', own: inGroup && own.checked };
        if (gsel) data.group = gsel.value || null;
        if (!inGroup || own.checked) Object.assign(data, perm);  // theo nhóm → giữ nguyên quyền riêng đã lưu
        if (U.edit === '__new') {
          if ((f.get('password') || '') !== (f.get('password2') || '')) { toast('Hai lần nhập mật khẩu không khớp', 'error'); return; }
          r = await call('users_create', String(f.get('username') || '').trim().toLowerCase(), { ...data, password: f.get('password') || '' });
        } else {
          r = await call('users_update', U.edit, data);
        }
        if (apply(r)) { toast(U.edit === '__new' ? 'Đã tạo tài khoản' : 'Đã lưu', 'ok'); U.edit = null; show(); }
      };
    }
    const pf = el.querySelector('[data-u-pwform]');
    if (pf) {
      pf.onsubmit = async e => {
        e.preventDefault();
        const a = pf.querySelector('[name="p1"]').value, b = pf.querySelector('[name="p2"]').value;
        if (a.length < 6) { toast('Mật khẩu cần ít nhất 6 ký tự', 'error'); return; }
        if (a !== b) { toast('Hai lần nhập mật khẩu không khớp', 'error'); return; }
        if (apply(await call('users_password', U.pw, a))) { toast('Đã đổi mật khẩu', 'ok'); U.pw = null; show(); }
      };
    }
  }

  async function update() {
    const el = body();
    if (window.__VA_WEB || !el || !el.offsetParent || U.edit || U.gedit || U.pw || U.pedit) return;  // đang sửa → không vẽ lại
    await load();
    render();
  }

  window.UsersPage = { show, update };

  /* ---------------------------------------------------------------- 🗂 không gian riêng: ô chọn + Chuyển cho… */
  async function spaceInit() {
    const r = await api('space_state').catch(() => null);
    if (!r || !r.ok) return;
    window.__VA_SPACE = r;
    if (typeof window.renderVideoList === 'function' && r.spaces.length > 1) window.renderVideoList();  // hiện nút ⇄
    let el = document.getElementById('spaceSel');
    if (r.spaces.length > 1) {
      if (!el) {
        el = document.createElement('label');
        el.id = 'spaceSel';
        el.className = 'space-sel';
        const right = document.querySelector('.top-right');
        if (right) right.insertBefore(el, right.firstChild);
      }
      el.title = 'Đang xem không gian (dữ liệu, lịch sử) của ai — Quản trị chuyển để xem / hỗ trợ từng người';
      el.innerHTML = `🗂 <select>${r.spaces.map(s => `<option value="${esc(s.id)}" ${s.id === r.space ? 'selected' : ''}>${esc(s.name)}</option>`).join('')}</select>`;
      el.querySelector('select').onchange = async e => {
        const x = await api('space_set', e.target.value).catch(err => ({ ok: false, error: String(err) }));
        if (!x || !x.ok) { toast((x && x.error) || 'Lỗi', 'error'); return; }
        const cur = document.querySelector('.sb-item.active[data-view]');
        try { sessionStorage.setItem('vaAfterRefresh', JSON.stringify({ view: cur ? cur.dataset.view : '', note: `Đang xem không gian của ${x.name}` })); } catch { /* bỏ qua */ }
        location.reload();
      };
    } else if (el) el.remove();
    let bar = document.getElementById('spaceBar');
    if (!r.own) {
      if (!bar) {
        bar = document.createElement('div');
        bar.id = 'spaceBar';
        bar.className = 'space-bar';
        document.body.insertBefore(bar, document.body.firstChild);
      }
      bar.innerHTML = `👁 Đang xem không gian của <b>${esc(r.name)}</b> — dữ liệu, lịch sử và việc tạo mới đều thuộc không gian này.`;
    } else if (bar) bar.remove();
  }

  const WHAT = { post: 'Bài đăng', video: 'Video', images: 'Bộ ảnh', canvas: 'Canvas', fcanvas: 'Grok Canvas', workflow: 'Workflow' };
  const COPYABLE = ['canvas', 'fcanvas', 'workflow'];

  function transfer(kind, id, after) {
    const r = window.__VA_SPACE;
    if (!r || r.spaces.length < 2) return;
    const dlg = document.createElement('div');
    dlg.className = 'space-modal';
    const what = WHAT[kind] || 'Mục';
    const copyable = COPYABLE.includes(kind);
    dlg.innerHTML = `<form class="space-box"><h3>${copyable ? 'Chép / chuyển' : 'Chuyển'} cho tài khoản khác</h3>
      <p class="muted">${what} từ không gian <b>${esc(r.name)}</b> sang:</p>
      <select name="to">${r.spaces.filter(s => s.id !== r.space).map(s => `<option value="${esc(s.id)}">${esc(s.name)}</option>`).join('')}</select>
      ${copyable ? `<label class="space-opt"><input type="radio" name="mode" value="copy" checked> <span><b>Chép</b> <small class="muted">— giữ bản gốc ở đây, bên kia có 1 bản mới (kèm ảnh / video)</small></span></label>
        <label class="space-opt"><input type="radio" name="mode" value="move"> <span><b>Chuyển</b> <small class="muted">— bản gốc rời khỏi không gian này (lịch hẹn chạy không đi theo)</small></span></label>`
    : '<p class="muted">(di chuyển, không chép)</p>'}
      <footer><button class="btn ghost sm" type="button" data-x>Huỷ</button><button class="btn primary sm" type="submit">Xong</button></footer></form>`;
    document.body.appendChild(dlg);
    dlg.querySelector('[data-x]').onclick = () => dlg.remove();
    dlg.querySelector('form').onsubmit = async e => {
      e.preventDefault();
      const to = dlg.querySelector('[name="to"]').value;
      const copy = copyable && (dlg.querySelector('[name="mode"]:checked') || {}).value === 'copy';
      const btn = dlg.querySelector('[type="submit"]');
      btn.disabled = true;
      btn.textContent = '⏳ Đang làm…';
      const x = await api('space_transfer', kind, id, to, copy).catch(err => ({ ok: false, error: String(err) }));
      if (!x || !x.ok) { btn.disabled = false; btn.textContent = 'Xong'; toast((x && x.error) || 'Lỗi', 'error'); return; }
      dlg.remove();
      toast(`Đã ${copy ? 'chép' : 'chuyển'} cho ${(r.spaces.find(s => s.id === to) || {}).name || to}`, 'ok');
      if (after) after();
    };
  }

  window.SpaceUI = { init: spaceInit, transfer, can: () => !!(window.__VA_SPACE && window.__VA_SPACE.spaces.length > 1) };

  /* ---------------------------------------------------------------- 💾 sao lưu / khôi phục Canvas, Workflow */
  window.BackupUI = {
    /** Hỏi kiểu sao lưu → true (đầy đủ) / false (chỉ quy trình) / null (huỷ). */
    ask(title) {
      return new Promise(resolve => {
        const dlg = document.createElement('div');
        dlg.className = 'space-modal';
        dlg.innerHTML = `<form class="space-box"><h3>💾 ${esc(title)}</h3>
          <label class="space-opt"><input type="radio" name="bk" value="1" checked> <span><b>Đầy đủ</b> <small class="muted">— kèm ảnh / video đã tạo (tệp lớn)</small></span></label>
          <label class="space-opt"><input type="radio" name="bk" value="0"> <span><b>Chỉ quy trình</b> <small class="muted">— khối, dây nối, prompt, ảnh tải lên (tệp nhẹ)</small></span></label>
          <p class="muted">Tệp .zip khôi phục được ở bất kỳ tài khoản / máy nào bằng nút “⬆ Khôi phục” (luôn tạo bản mới, không ghi đè).</p>
          <footer><button class="btn ghost sm" type="button" data-x>Huỷ</button><button class="btn primary sm" type="submit">⬇ Sao lưu</button></footer></form>`;
        document.body.appendChild(dlg);
        dlg.querySelector('[data-x]').onclick = () => { dlg.remove(); resolve(null); };
        dlg.querySelector('form').onsubmit = e => {
          e.preventDefault();
          const full = dlg.querySelector('[name="bk"]:checked').value === '1';
          dlg.remove();
          resolve(full);
        };
      });
    },
    /** Chờ lệnh sao lưu → báo kết quả (web: trình duyệt tự tải tệp về). */
    async run(promise) {
      toast('⏳ Đang đóng gói bản sao lưu…');
      const res = await Promise.resolve(promise).catch(err => ({ ok: false, error: String(err) }));
      if (!res) return null;
      if (res.ok === false) { toast(res.error || 'Lỗi', 'error'); return null; }
      if (res.web) toast(`📥 Bản sao lưu: ${res.name}`, 'ok');
      else if (res.path) toast(`Đã lưu bản sao lưu: ${res.path}`, 'ok');
      return res;
    },
    /** Kết quả khôi phục → báo; true = có mục mới (vẽ lại danh sách). */
    restored(res) {
      if (!res) return false;
      if (res.ok === false) { toast(res.error || 'Lỗi', 'error'); return false; }
      if (!(res.done || []).length) return false;
      toast(`Đã khôi phục: ${res.note}`, 'ok');
      return true;
    },
  };
  window.addEventListener('pywebviewready', () => setTimeout(spaceInit, 300));

  /* ---------------------------------------------------------------- người tạo ở thư viện / ⏳ (lọc "Của tôi") */
  const OWN = { on: {} };
  const me = () => (window.__VA_USER ? window.__VA_USER.username : '');  // cửa sổ app = '' (Máy chủ)
  window.OwnerUI = {
    me,
    name: o => (o ? (window.__VA_OWNERS || {})[o] || o : 'Máy chủ'),
    multi: list => Object.keys(window.__VA_OWNERS || {}).length > 0 || (list || []).some(x => x && x.owner),
    ok: (key, owner) => !OWN.on[key] || (owner || '') === me(),
    tag: owner => `<span class="own-tag" title="Người tạo">👤 ${esc(window.OwnerUI.name(owner))}</span>`,
    /** Nút "Mọi người / Của tôi" đặt sau phần tử anchor (tạo 1 lần); onChange vẽ lại danh sách. */
    filter(key, anchor, list, onChange) {
      if (!anchor || key === 'library' || key === 'imglib') return;  // 🗂 thư viện đã riêng từng không gian
      let el = document.getElementById(`ownFilter-${key}`);
      if (!window.OwnerUI.multi(list)) { if (el) el.remove(); OWN.on[key] = false; return; }
      if (!el) {
        el = document.createElement('span');
        el.id = `ownFilter-${key}`;
        el.className = 'own-filter';
        anchor.insertAdjacentElement('afterend', el);
        el.addEventListener('click', e => {
          const b = e.target.closest('[data-own]');
          if (!b) return;
          OWN.on[key] = b.dataset.own === '1';
          onChange();
        });
      }
      el.innerHTML = `<button type="button" class="${OWN.on[key] ? '' : 'on'}" data-own="0">Mọi người</button><button type="button" class="${OWN.on[key] ? 'on' : ''}" data-own="1">Của tôi</button>`;
    },
  };
})();
