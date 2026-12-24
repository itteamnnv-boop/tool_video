/* Quản lý bài đăng Facebook — lưu mọi bài (kèm ảnh / video), sửa, đăng lại lên nhiều Fanpage (đăng ngay / lên lịch app
   tự đăng — sửa, đổi lịch, đăng ngay được / hẹn giờ trên Facebook).
   Dùng chung helper của app.js: $, $$, api, esc, toast, openModal, closeModal, baseName. */
(() => {
  'use strict';

  const P = { posts: [], types: [], schedulable: [], filter: 'all', source: '', q: '', pages: [] };
  const STATUS = { pending: 'Chờ duyệt', draft: 'Nháp', queued: 'Lên lịch', missed: 'Lỡ lịch', posted: 'Đã đăng', scheduled: 'Hẹn giờ FB', error: 'Lỗi', rejected: 'Từ chối' };
  const REVIEW_WHEN = { now: 'Đăng ngay khi duyệt', app: 'App tự đăng lúc', at: 'Facebook hẹn giờ lúc' };
  const FILTERS = [['all', 'Tất cả'], ['pending', '📥 Chờ duyệt'], ['queued', 'Lên lịch'], ['draft', 'Nháp'], ['posted', 'Đã đăng'], ['scheduled', 'Hẹn giờ FB'], ['error', 'Lỗi']];
  const inFilter = (p, f) => f === 'all' || p.status === f || (f === 'queued' && p.status === 'missed');  // lỡ lịch nằm trong Lên lịch
  // "còn 2 giờ 5 phút" / "quá giờ 3 phút"
  const left = at => {
    const s = Math.round(at - Date.now() / 1000), a = Math.abs(s);
    const txt = a < 60 ? `${a} giây` : a < 3600 ? `${Math.round(a / 60)} phút` : a < 86400 ? `${Math.floor(a / 3600)} giờ ${Math.round((a % 3600) / 60)} phút`
      : `${Math.floor(a / 86400)} ngày ${Math.round((a % 86400) / 3600)} giờ`;
    return s >= 0 ? `còn ${txt}` : `quá giờ ${txt}`;
  };
  // giá trị cho <input type="datetime-local"> theo giờ máy
  const localInput = sec => { const d = new Date(sec * 1000); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };
  const hasMedia = p => !['text', 'link'].includes(p.kind) && (p.media || []).length > 0;

  async function show() {
    await load();
    render();
  }

  async function load() {
    const res = await api('post_list');
    if (!res.ok) return toast(res.error, 'error');
    P.posts = res.posts; P.types = res.types; P.schedulable = res.schedulable; P.review = res.review || {};
    const badge = $('#sbPostCount');
    const pending = P.posts.filter(p => p.status === 'pending').length;
    if (badge) {  // có bài chờ duyệt → huy hiệu đổi màu, hiện số bài chờ duyệt
      badge.textContent = pending || P.posts.length;
      badge.classList.toggle('ps-badge-pending', pending > 0);
      badge.title = pending ? `${pending} bài chờ bạn duyệt` : '';
    }
  }

  async function loadPages() {
    const res = await api('fb_state');
    P.pages = res.ok ? (res.fb.pages || []) : [];
  }

  // ------------------------------------------------------------ danh sách
  function visible() {
    const q = P.q.trim().toLowerCase();
    const list = P.posts.filter(p => inFilter(p, P.filter) && (!P.source || p.source === P.source)
      && (!q || `${p.title} ${p.caption} ${(p.publishes || []).map(x => x.page).join(' ')}`.toLowerCase().includes(q)));
    return P.filter === 'queued' ? list.sort((a, b) => (a.schedule ? a.schedule.at : 0) - (b.schedule ? b.schedule.at : 0)) : list;
  }

  function render() {
    const counts = Object.fromEntries(FILTERS.map(([k]) => [k, P.posts.filter(p => inFilter(p, k)).length]));
    const sources = [...new Map(P.posts.map(p => [p.source, p.source_label])).entries()];
    const list = visible();
    $('#postsBody').innerHTML = `<div class="ps-toolbar card">
        <div class="ps-filters">${FILTERS.map(([k, label]) => `<button class="ps-chip ${P.filter === k ? 'on' : ''}" data-filter="${k}" type="button">${label} <b>${counts[k]}</b></button>`).join('')}</div>
        <div class="ps-tools">
          <input id="psSearch" type="search" placeholder="Tìm theo nội dung, Fanpage…" value="${esc(P.q)}">
          <select id="psSource"><option value="">Mọi nguồn</option>${sources.map(([k, l]) => `<option value="${esc(k)}" ${P.source === k ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>
          <button class="btn primary" data-act="new" type="button">+ Bài mới</button>
        </div>
      </div>
      <div class="ps-grid">${list.map(cardHtml).join('') || `<div class="empty ps-empty">${P.posts.length
        ? 'Không có bài nào khớp bộ lọc.'
        : 'Chưa có bài đăng nào. Bài đăng từ Fanpage, Workflow, Chiến dịch sẽ tự lưu ở đây — hoặc bấm “+ Bài mới” để soạn bài.'}</div>`}</div>`;
    bind();
  }

  function thumbHtml(p) {
    const m = (p.media || [])[0];
    if (!m) return `<div class="ps-thumb text"><span>${esc((p.caption || p.title || '').slice(0, 90))}</span></div>`;
    if (!m.exists) return '<div class="ps-thumb missing"><span>Thiếu file</span></div>';
    return `<div class="ps-thumb"><img src="${esc(thumbUrl(m.url, 360))}" alt="" loading="lazy" decoding="async">${m.video ? '<i class="ps-play">▶</i>' : ''}${p.media.length > 1 ? `<em>+${p.media.length - 1}</em>` : ''}</div>`;
  }

  function cardHtml(p) {
    const last = p.last_publish;
    const lastText = last ? (last.error ? `Lỗi lần cuối · ${esc(last.page)}` : `${last.scheduled ? 'Hẹn ' + esc(last.scheduled) : esc(last.at)} · ${esc(last.page)}`) : 'Chưa đăng lần nào';
    return `<div class="card ps-card" data-id="${esc(p.id)}">
      ${thumbHtml(p)}
      <div class="ps-body">
        <div class="ps-tags"><span class="ps-status ${esc(p.status)}">${esc(STATUS[p.status] || p.status)}</span>
          <span class="ps-type" title="${esc(p.type_label)}">${esc(String(p.type_label).replace(/\s*\(.*\)\s*$/, ''))}</span>
          <span class="ps-icons">${last && last.url ? '<button class="ps-ic" data-act="open" type="button" title="Mở bài trên Facebook">↗</button>' : ''}
            ${hasMedia(p) ? '<button class="ps-ic" data-act="brand" type="button" title="Chèn tên sản phẩm / công ty + nhãn “Có sử dụng AI” lên ảnh, video (chọn từ danh mục chung)">🏷</button>' : ''}
            ${window.SpaceUI && window.SpaceUI.can() ? '<button class="ps-ic" data-act="transfer" type="button" title="Chuyển cho tài khoản khác">⇄</button>' : ''}
            <button class="ps-ic ps-del" data-act="delete" type="button" title="Xoá khỏi danh sách (không xoá bài trên Facebook)">🗑</button></span></div>
        <b class="ps-title" title="${esc(p.title)}">${esc(p.title)}</b>
        <p class="ps-caption">${esc(p.caption || '(không có chữ)')}</p>
        <small class="muted">${esc(p.source_label)}${p.source_name ? ' · ' + esc(p.source_name) : ''}</small>
        ${p.brand ? `<small class="ps-brand">🏷 ${esc(p.brand.product || p.brand.company || '')}${p.brand.ai_label ? ' · nhãn AI' : ''}${p.brand.missing ? ` · <span class="warn-text">${p.brand.missing} tệp chưa chèn</span>` : ''}</small>` : ''}
        <small class="muted">${p.posted_count ? `Đã đăng ${p.posted_count} lần · ` : ''}${lastText}</small>
        ${p.schedule ? `<div class="ps-sched ${p.status === 'missed' ? 'missed' : ''}">
            <b>⏰ ${esc(p.schedule.when)}</b><span data-left="${p.schedule.at}">${p.status === 'missed' ? 'lỡ lịch — chưa đăng' : left(p.schedule.at)}</span>
            <small>→ ${esc((p.schedule.pages || []).join(', '))}</small></div>` : ''}
        ${p.review ? `<div class="ps-sched ps-review"><b>📥 Chờ duyệt · ${esc(REVIEW_WHEN[p.review.when] || '')}${p.review.when_text ? ' ' + esc(p.review.when_text) : ''}</b>
            <small>→ ${esc((p.review.pages || []).join(', ') || 'chọn Fanpage khi duyệt')}${p.review.from ? ` · từ ${esc(p.review.from)}` : ''} · ${esc(p.review.requested_at || '')}</small></div>` : ''}
        ${p.reviewed && !p.reviewed.ok ? `<small class="muted">✕ Đã từ chối · ${esc(p.reviewed.by || '')} · ${esc(p.reviewed.at || '')}</small>` : ''}
        ${p.auto && !p.auto.ok && p.auto.error ? `<small class="warn-text ps-autoerr" title="${esc(p.auto.error)}">⚠ ${esc(p.auto.how)}: ${esc(p.auto.error)}</small>` : ''}
        <div class="ps-actions">${p.status === 'pending' ? `
          ${needsReview(P.review.approver ? [] : (p.review || {}).page_ids, true)
            ? '<button class="btn ghost sm" data-act="publish" type="button" title="Đổi Fanpage / thời điểm của yêu cầu duyệt">✎ Fanpage &amp; giờ…</button>'
            : '<button class="btn primary sm" data-act="publish" type="button" title="Xem lại rồi xác nhận đăng / lên lịch">✓ Duyệt &amp; đăng…</button>'}
          <button class="btn ghost sm" data-act="edit" type="button">✎ Sửa</button>
          <button class="btn ghost sm" data-act="reject" type="button" title="Không đăng — bài vẫn giữ trong danh sách">${P.review.approver ? '✕ Từ chối' : '✕ Rút lại'}</button>` : p.schedule ? `
          <button class="btn primary sm" data-act="now" type="button" title="Đăng ngay lên ${esc((p.schedule.pages || []).join(', '))}, không chờ tới giờ">➤ Đăng ngay</button>
          <button class="btn ghost sm" data-act="publish" type="button" title="Đổi giờ / Fanpage">⏱ Đổi lịch</button>
          <button class="btn ghost sm" data-act="edit" type="button">✎ Sửa</button>
          <button class="btn ghost sm" data-act="unsched" type="button" title="Huỷ lịch — bài về Nháp">✕ Huỷ lịch</button>` : `
          <button class="btn primary sm" data-act="publish" type="button">${p.posted_count ? '↻ Đăng lại' : '➤ Đăng'}</button>
          <button class="btn ghost sm" data-act="edit" type="button">✎ Sửa</button>`}
        </div>
      </div></div>`;
  }

  // 📝 Quản trị bật duyệt bài: người không phải Quản trị đăng lên page cần duyệt → bài thành “Chờ duyệt”
  function needsReview(pageIds, anyPage) {
    const r = P.review || {};
    if (r.approver || !r.all) return false;
    const ids = (pageIds || []).map(String);
    if (!ids.length) return !!anyPage;
    return ids.some(id => !(r.off || []).includes(id));
  }

  function bind() {
    const root = $('#postsBody');
    root.oninput = e => {
      if (e.target.id === 'psSearch') {
        P.q = e.target.value;
        const pos = e.target.selectionStart;
        render();
        const s = $('#psSearch'); s.focus(); s.setSelectionRange(pos, pos);
      }
    };
    root.onchange = e => { if (e.target.id === 'psSource') { P.source = e.target.value; render(); } };
    root.onclick = async e => {
      const t = e.target.closest('button');
      if (!t) return;
      if (t.dataset.filter) { P.filter = t.dataset.filter; return render(); }
      const card = t.closest('[data-id]');
      const post = card ? P.posts.find(p => p.id === card.dataset.id) : null;
      const act = t.dataset.act;
      if (act === 'new') return openEditor(null);
      if (!post) return;
      if (act === 'edit') return openEditor(post);
      if (act === 'transfer') return window.SpaceUI.transfer('post', post.id, async () => { await load(); render(); });  // 🗂
      if (act === 'publish') return openPublish(post);
      if (act === 'brand') return openBrand(post);
      if (act === 'open') return api('open_url', post.last_publish.url);
      if (act === 'now') {
        const pages = (post.schedule.pages || []).join(', ');
        if (!confirm(`Đăng ngay “${post.title}” lên ${pages}?\n\nKhông chờ tới giờ hẹn ${post.schedule.when}.`)) return;
        t.disabled = true; t.textContent = 'Đang đăng…';
        const res = await api('post_publish_now', post.id, true);
        await load(); render();
        if (!res.ok) return toast(res.error, 'error');
        const bad = res.result.results.filter(r => r.error);
        return toast(res.result.error && !res.result.results.length ? res.result.error
          : bad.length ? `Lỗi: ${bad.map(b => `${b.page}: ${b.error}`).join('; ')}` : `Đã đăng lên ${pages}`, bad.length || res.result.error ? 'error' : 'ok');
      }
      if (act === 'reject') {
        if (!confirm(`Từ chối bài “${post.title}”? Bài không được đăng (vẫn giữ trong danh sách để sửa / đăng tay sau).`)) return;
        const res = await api('post_reject', post.id);
        if (!res.ok) return toast(res.error, 'error');
        await load(); render(); return toast('Đã từ chối bài', 'ok');
      }
      if (act === 'unsched') {
        if (!confirm(`Huỷ lịch đăng “${post.title}” (${post.schedule.when})? Bài vẫn giữ trong danh sách.`)) return;
        const res = await api('post_unschedule', post.id);
        if (!res.ok) return toast(res.error, 'error');
        await load(); render(); return toast('Đã huỷ lịch đăng', 'ok');
      }
      if (act === 'delete') {
        if (!confirm('Xoá bài này khỏi Quản lý bài đăng (kèm bản sao ảnh / video)? Bài đã đăng trên Facebook vẫn giữ nguyên.')) return;
        const res = await api('post_delete', post.id);
        if (!res.ok) return toast(res.error, 'error');
        await load(); render(); toast('Đã xoá bài khỏi danh sách', 'ok');
      }
    };
  }

  // ------------------------------------------------------------ soạn / sửa bài
  function openEditor(post) {
    const d = post ? { id: post.id, title: post.title, caption: post.caption, kind: post.kind, link: post.link || '', files: post.media.map(m => m.path) }
      : { id: '', title: '', caption: '', kind: 'feed', link: '', files: [] };
    const draw = () => {
      $('#psEditor').innerHTML = `
        <label class="field"><span>Tên bài (để quản lý)</span><input data-e="title" value="${esc(d.title)}" placeholder="VD: BOSS 1 — video cứu vườn"></label>
        <label class="field"><span>Kiểu bài</span><select data-e="kind">${P.types.map(t => `<option value="${t.value}" ${t.value === d.kind ? 'selected' : ''}>${esc(t.label)}</option>`).join('')}</select></label>
        ${d.kind === 'media' || d.kind === 'story' ? '<small class="hint">Kiểu này không đăng chữ — nội dung chỉ để bạn ghi chú.</small>' : ''}
        ${d.kind === 'dark' ? '<small class="hint">Bài ẩn không hiện trên Fanpage — dùng làm bài cho quảng cáo (chọn bài này khi tạo quảng cáo). Không hẹn giờ được.</small>' : ''}
        ${d.kind === 'link' || d.kind === 'dark' ? `<label class="field"><span>Link ${d.kind === 'link' ? '(để trống: lấy link đầu tiên trong nội dung — Facebook tự lấy ảnh xem trước)' : '(tuỳ chọn — bỏ qua nếu bài có ảnh / video)'}</span>
          <input data-e="link" value="${esc(d.link)}" placeholder="https://…"></label>` : ''}
        <label class="field"><span>Nội dung bài viết <small class="muted" id="psCount">${d.caption.length} ký tự</small></span>
          <textarea data-e="caption" rows="8" placeholder="Viết nội dung bài đăng…">${esc(d.caption)}</textarea></label>
        ${d.kind === 'text' || d.kind === 'link' ? '' : `<div class="field"><span>Ảnh / video (tối đa 10 ảnh, hoặc 1 video)</span>
          <div class="ps-media">${d.files.map((f, i) => `<span class="ps-mchip">${/\.(mp4|mov|webm|m4v)$/i.test(f) ? '🎬' : '🖼'} ${esc(baseName(f))}<button data-rm="${i}" type="button" title="Bỏ">✕</button></span>`).join('')}
            <button class="btn ghost sm" data-pick type="button">+ Chọn ảnh / video…</button></div></div>`}
        ${post && post.schedule ? `<div class="ps-sched inline"><b>⏰ Đang lên lịch ${esc(post.schedule.when)}</b><small>→ ${esc((post.schedule.pages || []).join(', '))} · lưu sửa đổi vẫn giữ lịch, tới giờ đăng nội dung mới</small></div>` : ''}
        ${post && (post.publishes || []).length ? `<div class="field"><span>Lịch sử đăng</span><div class="ps-history">${historyHtml(post)}</div></div>` : ''}
        <div class="modal-foot ps-foot">
          <button class="btn ghost" data-close type="button">Huỷ</button>
          <button class="btn ghost" data-save type="button">💾 Lưu bài</button>
          <button class="btn primary" data-save-publish type="button">${post && post.schedule ? '💾 Lưu &amp; đổi lịch…' : '💾 Lưu &amp; đăng…'}</button>
        </div>`;
    };
    openModal(post ? 'SỬA BÀI ĐĂNG' : 'BÀI MỚI', post ? post.title : 'Soạn bài đăng Facebook', '<div id="psEditor" class="ps-editor"></div>', true);
    draw();
    const body = $('#psEditor');
    body.oninput = e => {
      const k = e.target.dataset.e;
      if (!k) return;
      d[k] = e.target.value;
      if (k === 'caption') $('#psCount').textContent = `${d.caption.length} ký tự`;
    };
    body.onchange = e => { if (e.target.dataset.e === 'kind') { d.kind = e.target.value; draw(); } };
    body.onclick = async e => {
      const t = e.target.closest('button');
      if (!t) return;
      if (t.dataset.url) return api('open_url', t.dataset.url);
      if (t.dataset.close !== undefined) return closeModal();
      if (t.dataset.rm !== undefined) { d.files.splice(+t.dataset.rm, 1); return draw(); }
      if (t.dataset.pick !== undefined) {
        const files = await api('pick_files', 'products');
        d.files = [...new Set([...d.files, ...files])].slice(0, 10);
        return draw();
      }
      if (t.dataset.save !== undefined || t.dataset.savePublish !== undefined) {
        t.disabled = true;
        const res = await api('post_save', d);
        t.disabled = false;
        if (!res.ok) return toast(res.error, 'error');
        closeModal();
        await load(); render();
        toast('Đã lưu bài', 'ok');
        if (t.dataset.savePublish !== undefined) openPublish(P.posts.find(p => p.id === res.post.id) || res.post);
      }
    };
  }

  function historyHtml(post) {
    return [...post.publishes].reverse().map(x => `<div class="ps-hrow ${x.error ? 'bad' : ''}">
      <b>${esc(x.page || x.page_id)}</b>
      <small>${esc(x.at)}${x.scheduled ? ` · hẹn ${esc(x.scheduled)}` : ''}${x.by ? ` · ${esc(x.by)}` : ''}</small>
      ${x.error ? `<small class="warn-text">${esc(x.error)}</small>` : x.url ? `<button class="link" data-url="${esc(x.url)}" type="button">${esc(x.url)}</button>` : ''}
    </div>`).join('');
  }

  // ------------------------------------------------------------ đăng / đăng lại (luôn cần xác nhận)
  async function openPublish(post) {
    await loadPages();
    const pages = P.pages.filter(p => p.connected);
    const canSchedule = P.schedulable.includes(post.kind);
    const sch = post.schedule;
    const nextHour = Math.ceil(Date.now() / 3600000) * 3600 + 3600;  // mặc định: tròn giờ sau
    const rv = post.status === 'pending' ? post.review : null;  // bài chờ duyệt → điền sẵn Fanpage + thời điểm khối đăng đã chọn
    const minAt = w => Date.now() / 1000 + (w === 'at' ? 11 * 60 : 60);
    // 🏷 Quản trị tự đăng bài có ảnh / video lên page cần duyệt → phải soát chữ trên hình (máy chủ cũng kiểm)
    const textCheck = () => { const r = P.review || {}; return !!r.approver && r.all !== false && hasMedia(post)
      && [...st.pages].some(id => !(r.off || []).map(String).includes(String(id))); };
    const st = sch ? { pages: new Set(sch.page_ids), when: 'app', at: localInput(sch.at > Date.now() / 1000 + 60 ? sch.at : nextHour) }  // lỡ lịch → gợi ý giờ mới
      : rv ? { pages: new Set((rv.page_ids || []).filter(id => pages.some(p => p.id === id))),
        when: rv.when === 'at' && !canSchedule ? 'app' : (rv.when || 'now'), at: localInput(rv.at && rv.at > minAt(rv.when) ? rv.at : nextHour) }
      : { pages: new Set(), when: 'now', at: localInput(nextHour) };
    const draw = () => {
      const n = st.pages.size;
      $('#psPublish').innerHTML = `
        <div class="ps-pub-preview">${thumbHtml(post)}<div><span class="ps-type">${esc(post.type_label)}</span>
          <b>${esc(post.title)}</b><p class="ps-caption">${esc(post.caption || '(không có chữ)')}</p></div></div>
        <div class="field"><span>Đăng lên Fanpage (${n} đã chọn)</span>
          ${pages.length ? `<div class="ps-pages">${pages.map(p => `<label class="check ps-page ${st.pages.has(p.id) ? 'on' : ''}">
            <input type="checkbox" data-page="${esc(p.id)}" ${st.pages.has(p.id) ? 'checked' : ''}> ${esc(p.name)}</label>`).join('')}</div>`
            : '<div class="warn-text">Chưa có Fanpage nào bật “Kết nối” — vào Fanpage Facebook để kết nối.</div>'}</div>
        <div class="field"><span>Thời điểm</span><div class="ps-whens">
          <label class="ps-wopt ${st.when === 'now' ? 'on' : ''}"><input type="radio" name="psWhen" value="now" ${st.when === 'now' ? 'checked' : ''}>
            <b>➤ Đăng ngay</b><small>Đăng luôn khi bấm nút</small></label>
          <label class="ps-wopt ${st.when === 'app' ? 'on' : ''}"><input type="radio" name="psWhen" value="app" ${st.when === 'app' ? 'checked' : ''}>
            <b>⏰ Lên lịch</b><small>App tự đăng đúng giờ · sửa bài, đổi lịch, đăng ngay được · cần mở app lúc tới giờ</small></label>
          <label class="ps-wopt ${st.when === 'at' ? 'on' : ''} ${canSchedule ? '' : 'disabled'}"><input type="radio" name="psWhen" value="at" ${st.when === 'at' ? 'checked' : ''} ${canSchedule ? '' : 'disabled'}>
            <b>🗓 Hẹn giờ trên Facebook</b><small>${canSchedule ? 'Facebook tự đăng kể cả khi tắt app · 10 phút → 30 ngày · gửi rồi không sửa từ app được' : 'Story không hẹn giờ trên Facebook được'}</small></label></div>
          ${st.when !== 'now' ? `<div class="ps-at"><input type="datetime-local" id="psAt" value="${esc(st.at)}">
            <span class="muted" id="psAtLeft">${st.at && !isNaN(new Date(st.at)) ? left(new Date(st.at).getTime() / 1000) : ''}</span></div>` : ''}
          ${st.when === 'app' ? '<small class="muted">Mở app trễ hơn giờ hẹn quá 15 phút thì bài KHÔNG tự đăng — chuyển “Lỡ lịch” để bạn quyết định.</small>' : ''}</div>
        ${post.posted_count ? `<div class="field"><span>Đã đăng trước đó</span><div class="ps-history">${historyHtml(post)}</div></div>` : ''}
        ${textCheck() ? `<div class="ps-gallery">${post.media.filter(m => m.exists).map(m => m.video ? `<video src="${esc(m.url)}" controls preload="metadata"></video>`
            : `<img src="${esc(thumbUrl(m.url, 1024))}" alt="" loading="lazy">`).join('')}</div>
          <label class="check ps-confirm ps-textok"><input type="checkbox" id="psTextOk" ${st.textOk ? 'checked' : ''}> <span><b>👁 Đã soát chữ trên hình</b> — tên công ty / sản phẩm đúng chính tả${post.brand ? '' : ' · bài chưa chèn tên sản phẩm (nút 🏷)'}</span></label>` : ''}
        ${needsReview([...st.pages]) ? '<div class="ps-sched ps-review"><b>📥 Cần Quản trị duyệt</b><small>Bấm nút dưới để gửi duyệt — bài lên Facebook (đúng Fanpage + thời điểm đã chọn) sau khi Quản trị duyệt.</small></div>' : ''}
        <label class="check ps-confirm"><input type="checkbox" id="psConfirm"> <span>Tôi xác nhận ${needsReview([...st.pages]) ? 'gửi duyệt' : st.when === 'now' ? 'đăng' : st.when === 'app' ? 'lên lịch đăng' : 'hẹn giờ'} bài này lên <b>${n}</b> Fanpage</span></label>
        <div class="modal-foot ps-foot"><button class="btn ghost" data-close type="button">Huỷ</button>
          <button class="btn primary" data-go type="button" ${n ? '' : 'disabled'}>${needsReview([...st.pages]) ? '📤 Gửi Quản trị duyệt' : st.when === 'at' ? '🗓 Hẹn giờ trên Facebook' : st.when === 'app' ? (sch ? '⏰ Lưu lịch mới' : '⏰ Lên lịch') : '➤ Đăng ngay'}</button></div>`;
    };
    openModal(rv ? 'DUYỆT BÀI' : post.posted_count ? 'ĐĂNG LẠI' : 'ĐĂNG BÀI', post.title, '<div id="psPublish" class="ps-publish"></div>', true);
    draw();
    const box = $('#psPublish');
    box.onchange = e => {
      const t = e.target;
      if (t.dataset.page) { if (t.checked) st.pages.add(t.dataset.page); else st.pages.delete(t.dataset.page); return draw(); }
      if (t.name === 'psWhen') { st.when = t.value; return draw(); }
      if (t.id === 'psTextOk') { st.textOk = t.checked; return; }
      if (t.id === 'psAt') { st.at = t.value; const l = $('#psAtLeft'); if (l) l.textContent = isNaN(new Date(st.at)) ? '' : left(new Date(st.at).getTime() / 1000); }
    };
    box.onclick = async e => {
      const t = e.target.closest('button');
      if (!t) return;
      if (t.dataset.url) return api('open_url', t.dataset.url);
      if (t.dataset.close !== undefined) return closeModal();
      if (t.dataset.go === undefined) return;
      if (!$('#psConfirm').checked) return toast('Tick ô xác nhận trước khi đăng', 'warn');
      const textOk = textCheck() && st.textOk === true;
      if (textCheck() && !textOk) return toast('Xem kỹ chữ trên ảnh / video rồi tick “Đã soát chữ trên hình”', 'warn');
      let at = null;
      if (st.when !== 'now') {
        const ms = new Date(st.at).getTime();
        if (!st.at || isNaN(ms)) return toast('Chọn ngày giờ hẹn đăng', 'warn');
        at = Math.floor(ms / 1000);
      }
      if (st.when === 'app') {
        t.disabled = true;
        const res = await api('post_schedule', post.id, [...st.pages], at, true, textOk);
        if (!res.ok) { draw(); return toast(res.error, 'error'); }
        closeModal();
        if (res.post.status === 'pending') { P.filter = 'pending'; await load(); render(); return toast('📥 Đã gửi Quản trị duyệt lịch đăng', 'warn'); }
        P.filter = 'queued';
        await load(); render();
        return toast(`Đã lên lịch đăng lúc ${res.post.schedule.when} lên ${st.pages.size} Fanpage`, 'ok');
      }
      t.disabled = true; t.textContent = 'Đang đăng…';
      const res = await api('post_publish', post.id, [...st.pages], true, at, textOk);
      if (!res.ok) { draw(); return toast(res.error, 'error'); }
      if (res.result.pending) { closeModal(); P.filter = 'pending'; await load(); render(); return toast('📥 Đã gửi Quản trị duyệt — bài lên Facebook sau khi được duyệt', 'warn'); }
      const ok = res.result.results.filter(r => !r.error).length;
      const bad = res.result.results.filter(r => r.error);
      closeModal();
      await load(); render();
      toast(bad.length ? `Đăng được ${ok}/${res.result.results.length} Fanpage — lỗi: ${bad.map(b => `${b.page}: ${b.error}`).join('; ')}`
        : `${at ? 'Đã hẹn giờ' : 'Đã đăng'} lên ${ok} Fanpage`, bad.length ? (ok ? 'warn' : 'error') : 'ok');
    };
  }

  // ------------------------------------------------------------ 🏷 chèn tên sản phẩm / công ty / nhãn AI (từ danh mục chung)
  async function openBrand(post) {
    const res = await api('brand_catalog_get');
    if (!res.ok) return toast(res.error, 'error');
    const c = res.catalog, b = post.brand || {};
    const st = { product_id: b.product_id || '', company: post.brand ? !!b.company : !!c.company,
                 ai_label: post.brand ? !!b.ai_label : c.ai_label_default !== false, position: b.position || 'bottom' };
    const video = post.media.some(m => m.video);
    const draw = () => {
      $('#psBrand').innerHTML = `
        ${!c.products.length && !c.company ? '<div class="warn-text">Quản trị chưa nhập danh mục sản phẩm (màn Duyệt &amp; Nhật ký → 🏷 Danh mục sản phẩm).</div>' : ''}
        <div class="field"><span>Sản phẩm — chọn từ danh mục chung (không gõ tay tên)</span>
          ${c.products.length > 6 ? '<input type="search" data-bq placeholder="Tìm sản phẩm…">' : ''}
          <div class="ps-blist">
            <label class="ps-bopt ${!st.product_id ? 'on' : ''}"><input type="radio" name="psProd" value="" ${!st.product_id ? 'checked' : ''}> <i>Không chèn tên sản phẩm</i></label>
            ${c.products.map(p => `<label class="ps-bopt ${st.product_id === p.id ? 'on' : ''}" data-btext="${esc(`${p.name} ${p.line || ''}`.toLowerCase())}">
              <input type="radio" name="psProd" value="${esc(p.id)}" ${st.product_id === p.id ? 'checked' : ''}> <b>${esc(p.name)}</b>${p.line ? `<small>${esc(p.line)}</small>` : ''}</label>`).join('')}
          </div></div>
        <label class="check"><input type="checkbox" data-b="company" ${st.company ? 'checked' : ''} ${c.company ? '' : 'disabled'}> Hiện tên công ty${c.company ? `: <b>${esc(c.company)}</b>${c.logo ? ' + logo' : ''}` : ' (Quản trị chưa đặt)'}</label>
        <label class="check"><input type="checkbox" data-b="ai_label" ${st.ai_label ? 'checked' : ''}> Nhãn “${esc(c.ai_label_text || 'Có sử dụng AI')}” ở góc</label>
        <div class="ps-whens ps-bpos">${[['bottom', '⬇ Dải chữ ở dưới'], ['top', '⬆ Dải chữ ở trên']].map(([k, t]) => `<label class="ps-wopt ${st.position === k ? 'on' : ''}">
          <input type="radio" name="psPos" value="${k}" ${st.position === k ? 'checked' : ''}> <b>${t}</b></label>`).join('')}</div>
        <small class="muted">Chèn lên ${post.media.length} ảnh / video của bài, luôn từ bản gốc (chèn lại không chồng chữ). ${video ? 'Video được xử lý lại trên máy chủ — mất vài giây đến vài phút. ' : ''}Bài đã duyệt mà sửa → quay lại Chờ duyệt.</small>
        <div class="modal-foot ps-foot"><button class="btn ghost" data-close type="button">Huỷ</button>
          ${post.brand ? '<button class="btn ghost" data-unbrand type="button">↺ Bỏ chữ đã chèn</button>' : ''}
          <button class="btn primary" data-go type="button">🏷 Chèn chữ</button></div>`;
    };
    openModal('CHÈN TÊN SẢN PHẨM', post.title, '<div id="psBrand" class="ps-publish ps-brandbox"></div>', true);
    draw();
    const box = $('#psBrand');
    box.oninput = e => {
      if (e.target.dataset.bq === undefined) return;
      const v = e.target.value.trim().toLowerCase();
      box.querySelectorAll('[data-btext]').forEach(l => { l.style.display = !v || l.dataset.btext.includes(v) ? '' : 'none'; });
    };
    box.onchange = e => {
      const t = e.target;
      if (t.name === 'psProd') { st.product_id = t.value; box.querySelectorAll('.ps-bopt').forEach(l => l.classList.toggle('on', l.contains(t))); }
      else if (t.name === 'psPos') { st.position = t.value; box.querySelectorAll('.ps-bpos .ps-wopt').forEach(l => l.classList.toggle('on', l.contains(t))); }
      else if (t.dataset.b) st[t.dataset.b] = t.checked;
    };
    box.onclick = async e => {
      const t = e.target.closest('button');
      if (!t) return;
      if (t.dataset.close !== undefined) return closeModal();
      if (t.dataset.unbrand !== undefined) {
        if (!confirm('Bỏ chữ đã chèn — trả lại ảnh / video gốc?')) return;
        t.disabled = true;
        const r = await api('post_unbrand', post.id);
        if (!r.ok) { t.disabled = false; return toast(r.error, 'error'); }
        closeModal(); await load(); render(); return toast('Đã bỏ chữ — ảnh / video về bản gốc', 'ok');
      }
      if (t.dataset.go === undefined) return;
      if (!st.product_id && !st.company && !st.ai_label) return toast('Chọn sản phẩm, hoặc bật tên công ty / nhãn AI', 'warn');
      t.disabled = true; t.textContent = video ? 'Đang xử lý video…' : 'Đang chèn…';
      const r = await api('post_brand', post.id, { product_id: st.product_id, company: st.company, ai_label: st.ai_label, position: st.position });
      if (!r.ok) { t.disabled = false; t.textContent = '🏷 Chèn chữ'; return toast(r.error, 'error'); }
      closeModal(); await load(); render();
      toast('🏷 Đã chèn chữ — xem lại ảnh / video trước khi đăng', 'ok');
    };
  }

  setInterval(() => $$('#postsBody [data-left]').forEach(el => { el.textContent = left(+el.dataset.left); }), 30000);

  window.PostsPage = { show, filter: f => { P.filter = f; if (!$('#page-posts').classList.contains('hidden')) render(); }, reload: async () => { await load(); if (!$('#page-posts').classList.contains('hidden')) render(); } };
  window.addEventListener('pywebviewready', () => setTimeout(load, 1500));  // số bài trên menu ngay khi mở app
})();
