'use strict';
const $ = s => document.querySelector(s);
function el(tag, props = {}, ...kids) {
  const n = Object.assign(document.createElement(tag), props);
  n.append(...kids.flat(Infinity).filter(k => k !== null && k !== undefined && k !== false));
  return n;
}
const card = (...kids) => el('div', { className: 'card' }, ...kids);
const btn = (text, onclick, cls = '') => el('button', { textContent: text, onclick, className: cls, type: 'button' });
const h2 = t => el('h2', { textContent: t });
const table = (head, rows, cls = '') => el('div', { className: 'scroll' }, el('table', { className: cls },
  head ? el('tr', {}, head.map(t => el('th', { textContent: t }))) : null,
  rows.map(r => el('tr', {}, r.map(c => el('td', {}, c))))));
let ME = null, toastTimer;
const go2 = h => { if (location.hash === h) route(); else location.hash = h; };
function toast(text) {
  const t = $('#toast'); t.textContent = text; t.style.display = 'block';
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.style.display = 'none', 3500);
}
async function api(path, body) {
  let r, data;
  try {
    r = await fetch('/api' + path, body ? { method: 'POST', headers: { 'X-App': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
    data = await r.json();
  } catch (e) { toast('网络不通，这一步没有保存'); throw e; }
  if (!r.ok) {
    if (r.status === 401 && path !== '/login') { ME = null; loginView(); }
    if (path !== '/me') toast(data.error);
    throw new Error(data.error);
  }
  return data;
}
const show = (...nodes) => { document.querySelectorAll('.closebig').forEach(b => b.remove()); $('#page').replaceChildren(...nodes.flat().filter(Boolean)); scrollTo(0, 0); };
const ROLE = { admin: '管理员', director: '总监兼工艺师', engineer: '工艺师' };

function header() {
  const links = !ME || ME.mustChange ? [] : ME.role === 'admin'
    ? [['总览', '#overview'], ['结果', '#results'], ['会议', '#meeting'], ['审题', '#review'], ['题包', '#packs'], ['账号', '#users']]
    : ME.role === 'director' ? [['我的任务', '#home'], ['总览', '#overview'], ['结果', '#results'], ['会议', '#meeting'], ['审题', '#review']]
    : [['我的任务', '#home'], ['会议投票', '#meeting']];
  $('#top').replaceChildren(el('b', { textContent: '工件难度评审' }),
    ...links.map(([t, h]) => btn(t, () => { go2(h); })),
    ...(ME ? [el('span', { textContent: `${ME.name}（${ROLE[ME.role]}）` }), btn('改密码', passwordView),
      btn('退出', async () => { await api('/logout', {}); ME = null; history.replaceState(null, '', '/'); loginView(); })] : []));
}
function form(title, fields, label, submit) {
  const inputs = fields.map(([name, type]) => el('input', { type, placeholder: name, className: 'wide', autocomplete: type === 'password' ? 'current-password' : 'username' }));
  const f = el('form', { className: 'card', style: 'max-width:420px;margin:40px auto' }, h2(title),
    inputs.map(i => el('p', {}, i)), el('button', { className: 'main', textContent: label }));
  f.onsubmit = e => { e.preventDefault(); submit(inputs.map(i => i.value)).catch(() => {}); };
  return f;
}
function loginView() {
  header();
  show(form('登录', [['账号', 'text'], ['密码', 'password']], '登录', async ([login, password]) => {
    ME = await api('/login', { login, password }); history.replaceState(null, '', '/'); route();
  }));
}
function passwordView() {
  show(form(ME.mustChange ? '首次登录，请改密码' : '改密码', [['原密码', 'password'], ['新密码（至少 8 位）', 'password'], ['再输一次新密码', 'password']], '确定', async ([old, a, b]) => {
    if (a !== b) return toast('两次新密码不一样');
    await api('/password', { old, new: a }); toast('已修改，请用新密码登录'); ME = null; loginView();
  }));
}

/* ---------- 工艺师看板 ---------- */
async function home() {
  const packs = await api('/packs');
  const open = packs.filter(p => !p.locked);
  const done = open.reduce((a, p) => a + p.done, 0), total = open.reduce((a, p) => a + p.total, 0);
  const bar = (a, b) => el('div', { className: 'bar' }, el('i', { style: `width:${b ? 100 * a / b : 0}%` }));
  show(el('div', { className: 'narrow' },
    card(h2('我的任务'), el('div', { textContent: `总进度 ${done} / ${total}，已提交 ${open.filter(p => p.submitted).length} / ${open.length} 套` }), bar(done, total),
      el('p', { className: 'muted', textContent: '每套可以分几次做，自动保存。按自己的经验独立作答，没经验的选“没做过”。整套做完点“提交”。' })),
    el('div', { className: 'tiles' }, packs.map(p => card(
      el('b', { textContent: `${p.no}. ${p.title}` }),
      el('div', { className: 'muted', textContent: p.locked ? '暂未开放' : `${p.done} / ${p.total} 题 · 约 ${p.minutes} 分钟${p.due ? ' · 建议 ' + p.due + ' 前完成' : ''}` }),
      p.locked ? null : bar(p.done, p.total),
      el('p', {}, p.locked ? null : btn(p.submitted ? '查看（已提交）' : p.done ? '继续答题' : '开始', () => { go2('#pack/' + p.id); }, p.submitted ? '' : 'main'))))) ));
}

/* ---------- 看图 ---------- */
const SVG = 'http://www.w3.org/2000/svg';
function viewer(title, file, marks = []) {
  const img = el('img', { src: '/img/' + file, alt: title, draggable: false });
  const stage = el('div', { className: 'stage' }, img), view = el('div', { className: 'view' }, stage);
  let k = 1, x = 0, y = 0, fit = 1, last = new Map(), overlay = null, current = marks;
  const paint = () => stage.style.transform = `translate(${x}px,${y}px) scale(${k})`;
  const reset = () => {
    if (!img.naturalWidth || !view.clientWidth) return;
    fit = Math.min(view.clientWidth / img.naturalWidth, view.clientHeight / img.naturalHeight);
    k = fit; x = (view.clientWidth - img.naturalWidth * k) / 2; y = (view.clientHeight - img.naturalHeight * k) / 2; paint();
  };
  const zoom = (f, cx = view.clientWidth / 2, cy = view.clientHeight / 2) => {
    const n = Math.min(Math.max(k * f, fit * .8), 8); x = cx - (cx - x) * n / k; y = cy - (cy - y) * n / k; k = n; paint();
  };
  const draw = list => {   // 框出部位：坐标是占整图的比例
    current = list; if (!img.naturalWidth) return;
    overlay && overlay.remove();
    overlay = document.createElementNS(SVG, 'svg');
    overlay.setAttribute('width', img.naturalWidth); overlay.setAttribute('height', img.naturalHeight);
    for (const [a, b, c, d, label] of list) {
      const e = document.createElementNS(SVG, 'ellipse');
      Object.entries({ cx: (a + c) / 2 * img.naturalWidth, cy: (b + d) / 2 * img.naturalHeight, rx: (c - a) / 2 * img.naturalWidth, ry: (d - b) / 2 * img.naturalHeight, fill: 'none', stroke: '#d71e1e', 'stroke-width': Math.max(3, img.naturalWidth / 500) }).forEach(([n, v]) => e.setAttribute(n, v));
      overlay.append(e);
      if (label) {
        const t = document.createElementNS(SVG, 'text');
        Object.entries({ x: a * img.naturalWidth, y: b * img.naturalHeight - 4, fill: '#d71e1e', 'font-size': img.naturalWidth / 45, 'font-weight': 700 }).forEach(([n, v]) => t.setAttribute(n, v));
        t.textContent = label; overlay.append(t);
      }
    }
    stage.append(overlay);
  };
  img.onload = () => { reset(); draw(current); };
  view.addEventListener('wheel', e => { e.preventDefault(); const r = view.getBoundingClientRect(); zoom(e.deltaY < 0 ? 1.2 : 1 / 1.2, e.clientX - r.left, e.clientY - r.top); }, { passive: false });
  view.onpointerdown = e => { last.set(e.pointerId, [e.clientX, e.clientY]); view.setPointerCapture(e.pointerId); };
  view.onpointermove = e => {           // 单指拖动，双指缩放
    if (!last.has(e.pointerId)) return;
    const before = [...last.values()], was = last.get(e.pointerId);
    last.set(e.pointerId, [e.clientX, e.clientY]);
    if (last.size === 1) { x += e.clientX - was[0]; y += e.clientY - was[1]; return paint(); }
    const after = [...last.values()], dist = p => Math.hypot(p[0][0] - p[1][0], p[0][1] - p[1][1]), r = view.getBoundingClientRect();
    if (dist(before)) zoom(dist(after) / dist(before), (after[0][0] + after[1][0]) / 2 - r.left, (after[0][1] + after[1][1]) / 2 - r.top);
  };
  view.onpointerup = view.onpointercancel = e => last.delete(e.pointerId);
  const full = () => {
    view.classList.add('big');
    const close = btn('关闭大图', () => { view.classList.remove('big'); close.remove(); reset(); }, 'closebig');
    document.body.append(close); reset();
  };
  const node = card(el('div', { className: 'vbar' }, el('b', { textContent: title }), btn('放大', () => zoom(1.3)), btn('缩小', () => zoom(1 / 1.3)), btn('复位', reset), btn('全屏看', full)), view);
  node.setImage = (newFile, newTitle) => { overlay && overlay.remove(); overlay = null; img.src = '/img/' + newFile; if (newTitle) node.querySelector('b').textContent = newTitle; };
  node.mark = draw;
  return node;
}
function diagram(kind) {
  // 剖面图：斜线为实体，红色为题目在变的尺寸
  const K = '#1c2733', R = '#c62828', red = `stroke="${R}" stroke-width="1.5" fill="none"`, line = `stroke="${K}" stroke-width="2"`;
  const hatch = '<defs><pattern id="h" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="8" stroke="#8a99a8" stroke-width="1.5"/></pattern></defs>';
  const text = (x, y, t, c = R, a = 'middle') => `<text x="${x}" y="${y}" text-anchor="${a}" fill="${c}" font-size="13">${t}</text>`;
  const solid = d => `<path d="${d}" fill="url(#h)" ${line}/>`, open = d => `<path d="${d}" fill="#fff" ${line}/>`, plain = d => `<path d="${d}" fill="none" ${line}/>`;
  const blank = d => `<path d="${d}" fill="#fff"/>`, thin = d => `<path d="${d}" fill="none" stroke="${K}" stroke-width="1.2"/>`;
  const center = d => `<path d="${d}" fill="none" stroke="${K}" stroke-width="1" stroke-dasharray="12 3 3 3"/>`, mark = d => `<path d="${d}" ${red}/>`;
  const body = h => solid(`M30 35 H210 V${35 + h} H30 Z`), hole = (x, w, h) => open(`M${x} 35 V${35 + h} H${x + w} V35`);
  const dimH = (x1, x2, y, t) => mark(`M${x1} ${y} H${x2} M${x1} ${y - 6} V${y + 6} M${x2} ${y - 6} V${y + 6}`) + text((x1 + x2) / 2, y - 8, t);
  const dimV = (x, y1, y2, t) => mark(`M${x} ${y1} V${y2} M${x - 6} ${y1} H${x + 6} M${x - 6} ${y2} H${x + 6}`) + text(x + 9, (y1 + y2) / 2 + 5, t, R, 'start');
  const zig = (x, y1, n, s) => thin(`M${x} ${y1} ` + `l${-s} 5 l${s} 5 `.repeat(n)), face = d => `<path d="${d}" stroke="${R}" stroke-width="3" fill="none"/>`;
  const ring = (x, y, r, f) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${f}" ${line}/>`;
  const svg = {
    blind: () => body(115) + hole(95, 50, 90) + open('M95 125 L120 138 L145 125') + dimH(95, 145, 22, '孔径') + dimV(225, 35, 125, '深'),
    through: () => body(90) + blank('M95 33 H145 V127 H95 Z') + plain('M95 35 V125 M145 35 V125') + dimH(95, 145, 22, '孔径') + dimV(225, 35, 125, '长'),
    thread: () => body(115) + hole(95, 50, 95) + zig(95, 40, 7, 8) + zig(145, 40, 7, -8) + dimH(87, 153, 22, '规格') + dimV(225, 35, 110, '牙深'),
    threadthrough: () => body(80) + blank('M95 33 H145 V117 H95 Z') + plain('M95 35 V115 M145 35 V115') + zig(95, 35, 8, 8) + zig(145, 35, 8, -8) + dimH(87, 153, 22, '规格') + dimV(225, 35, 115, '牙长'),
    pipe: () => body(115) + open('M80 35 L95 120 H145 L160 35') + zig(84, 45, 6, 7) + zig(156, 45, 6, -7) + dimH(80, 160, 22, '规格') + text(120, 167, '画的是圆锥管牙；圆柱管牙不带锥度', K),
    extthread: () => solid('M30 60 H110 V70 H205 L212 77 V113 L205 120 H110 V130 H30 Z') + thin('M110 78 H212 M110 112 H212') + dimH(110, 212, 50, '牙长') + dimV(226, 70, 120, '规格'),
    stephole: () => body(100) + blank('M80 33 H160 V80 H140 V137 H100 V80 H80 Z') + plain('M80 35 V80 H100 V135 M160 35 V80 H140 V135') + center('M120 25 V145') + text(120, 160, '例：台阶孔（其他结构见文字）', K),
    pitch: () => solid('M30 50 H210 V130 H30 Z') + ring(73, 90, 18, '#fff') + ring(167, 90, 18, '#fff') + center('M73 40 V140 M167 40 V140 M40 90 H200') + dimH(73, 167, 32, '孔距'),
    slot: () => body(115) + hole(85, 60, 75) + dimH(85, 145, 22, '槽宽') + dimV(225, 35, 110, '深'),
    slottypes: () => solid('M8 60 H78 V130 H8 Z') + open('M33 60 V85 H20 V108 H66 V85 H53 V60') + text(43, 150, 'T 形槽', K) + solid('M96 60 H166 V130 H96 Z') + open('M118 60 L108 100 H154 L144 60') + text(131, 150, '燕尾槽', K)
      + ring(219, 95, 35, 'url(#h)') + ring(219, 95, 25, '#fff') + ring(219, 95, 15, 'url(#h)') + text(219, 150, '环形槽', K) + text(131, 40, '例：其他形状见文字', K),
    pocket: () => plain('M20 30 H130 V130 H20 Z') + plain('M46 45 H104 Q115 45 115 56 V104 Q115 115 104 115 H46 Q35 115 35 104 V56 Q35 45 46 45 Z') + face('M104 45 Q115 45 115 56') + text(75, 150, '俯视：内角 R')
      + solid('M150 50 H165 V100 H215 V50 H230 V115 H150 Z') + dimV(240, 50, 100, '深') + text(190, 150, '剖面', K),
    wall: () => solid('M30 150 H210 V120 H135 V40 H105 V120 H30 Z') + dimH(105, 135, 26, '壁厚') + dimV(225, 40, 120, '高') + text(60, 80, '两侧悬空', K),
    ribwall: () => thin('M10 45 H76 V53 H10 Z') + text(43, 38, '两端悬空', K) + solid('M104 25 H112 V75 H104 Z') + thin('M112 45 H172 V53 H112') + text(146, 38, '一端连侧壁', K)
      + solid('M192 25 H200 V75 H192 Z') + solid('M248 25 H256 V75 H248 Z') + thin('M200 45 H248 M200 53 H248') + text(224, 90, '两端连侧壁', K)
      + thin('M40 118 H220 V126 H40 Z') + solid('M80 126 H88 V148 H80 Z') + solid('M126 126 H134 V148 H126 Z') + solid('M172 126 H180 V148 H172 Z') + text(130, 111, '带加强筋', K) + text(130, 166, '（都是从上往下看）', K),
    shell: () => solid('M30 40 H215 V135 H203 V52 H165 V100 H157 V52 H127 V100 H119 V52 H88 V100 H80 V52 H42 V135 H30 Z') + mark('M203 40 V28 M215 40 V28 M203 28 H215') + text(205, 20, '壳壁厚') + dimV(232, 52, 100, '筋高')
      + mark('M119 108 H127 M119 102 V114 M127 102 V114') + text(123, 128, '筋厚') + dimH(30, 215, 160, '外形长边'),
    plate: () => solid('M20 80 H220 V94 H20 Z') + dimV(232, 80, 94, '厚') + dimH(20, 220, 62, '长边'),
    boss: () => solid('M30 145 H210 V115 H140 V45 H100 V115 H30 Z') + center('M120 32 V152') + dimH(100, 140, 26, '直径') + dimV(225, 45, 115, '高') + text(62, 80, '圆凸台', K) + face('M92 115 H100 V107 M148 115 H140 V107') + text(168, 104, '根部'),
    rectboss: () => solid('M20 145 H130 V115 H90 V55 H60 V115 H20 Z') + dimH(60, 90, 38, '宽') + dimV(140, 55, 115, '高') + plain('M175 60 H250 V130 H175 Z M203 72 H222 V118 H203 Z') + text(212, 150, '俯视', K),
    shaft: () => solid('M30 70 H210 V110 H30 Z') + center('M18 90 H222') + dimH(30, 210, 54, '长') + dimV(226, 70, 110, '直径'),
    stepshaft: () => solid('M25 50 H135 V68 H215 V112 H135 V130 H25 Z') + center('M12 90 H232') + face('M135 50 V68 M135 112 V130 M150 68 H205') + text(80, 40, '大段（基准）', K) + text(180, 58, '小段') + text(135, 148, '台阶端面'),
    height: () => body(75) + dimV(225, 35, 110, '尺寸'),
    flat: () => body(70) + face('M30 35 H210') + text(120, 24, '要求的面') + text(120, 130, '长边尺寸见题目', K),
    para: () => body(70) + face('M30 35 H210') + text(120, 24, '要求的面') + text(120, 125, '底面是基准', K),
    perp: () => solid('M60 30 H180 V125 H60 Z') + face('M180 30 V125') + text(188, 80, '要求的面', R, 'start') + text(120, 145, '底面是基准', K),
    sym: () => body(80) + hole(90, 60, 35) + center('M120 22 V125') + dimH(30, 90, 142, 'A') + dimH(150, 210, 142, 'B') + text(120, 166, '例：对称度，A 和 B 要相等', K),
    contour2: () => plain('M40 35 H190 Q210 35 210 60 V75 H160 Q145 75 145 90 V130 H60 Q40 130 40 110 Z') + face('M160 75 Q145 75 145 90') + text(158, 104, '内凹圆角', R, 'start') + text(95, 85, '俯视', K),
    surface3: () => solid('M30 140 V80 Q75 30 120 75 T210 60 V140 Z') + face('M30 80 Q75 30 120 75 T210 60') + text(120, 25, '连续曲面'),
    wire: () => solid('M30 45 H210 V120 H30 Z') + blank('M112 43 H128 V122 H112 Z') + plain('M112 45 V120 M128 45 V120') + dimH(112, 128, 32, '缝宽') + dimV(225, 45, 120, '厚'),
  }[kind];
  if (!svg) return null;
  const d = el('div'); d.innerHTML = `<svg viewBox="0 0 275 172" role="img" aria-label="示意图">${hatch}${svg()}</svg>`;   // 固定内容，无用户输入
  return d;
}

/* ---------- 答题 ---------- */
async function packView(id, reviewing, at = 0) {
  const d = await api('/pack/' + id), P = d.pack, locked = !!d.submitted || reviewing;
  const count = p => p.rows.filter(r => (d.answers[r[0]] || []).some(Boolean)).length;
  const total = P.pages.reduce((a, p) => a + p.rows.length, 0);
  const counter = el('b'), nav = card();
  nav.className = 'card nav';
  let page = at;
  const progress = () => {
    counter.textContent = `已答 ${P.pages.reduce((a, p) => a + count(p), 0)} / ${total}` + (d.submitted ? '（已提交）' : '');
    nav.querySelectorAll('[data-i]').forEach(b => { const i = +b.dataset.i, p = P.pages[i - 1]; b.className = [i === page ? 'cur' : '', p && count(p) === p.rows.length ? 'done' : ''].join(' '); });
  };
  const go = i => { page = i; render(); };
  let section = '';
  const numbered = (t, i) => { const b = btn(t, () => go(i)); b.dataset.i = i; return b; };
  nav.append(numbered('说明', 0));
  P.pages.forEach((p, i) => { if (p.section !== section) { section = p.section; nav.append(el('span', { textContent: section })); } nav.append(numbered(i + 1, i + 1)); });

  const save = async (qid, value, flag) => {
    await api('/answer', { pack: id, qid, value, flag });
    d.answers[qid] = [value, flag]; progress();
  };
  function row(p, r) {
    const [qid, , label, hint, own] = r, cur = () => d.answers[qid] || ['', ''];
    const cell = el('td');
    if (p.type === 'text') {
      const t = el('textarea', { rows: 2, value: cur()[0], disabled: locked });
      t.onchange = () => save(qid, t.value, '').catch(() => {});
      return [el('tr', {}, el('td', {}, label, t))];
    }
    const paint = () => cell.querySelectorAll('[data-v]').forEach(b => b.classList.toggle('on', b.dataset.v === cur()[0]));
    for (const v of (own || p.options || P.options)) {
      const b = btn(v, () => save(qid, v, cur()[1]).then(paint, () => {}), 'opt'); b.dataset.v = v; b.disabled = locked; cell.append(b);
    }
    const flag = btn('存疑', async () => {
      const text = prompt('这题哪里看不懂或不现实？（清空后确定 = 取消存疑）', cur()[1]);
      if (text === null) return;
      await save(qid, cur()[0], text.trim()); flag.classList.toggle('on', !!text.trim()); flag.title = text.trim();
    }, 'flag' + (cur()[1] ? ' on' : ''));
    flag.disabled = locked; flag.title = cur()[1]; cell.append(flag); paint();
    return [el('tr', {}, el('td', {}, label, el('small', { textContent: hint })), cell)];
  }
  function reviewBox(p) {
    const cur = d.reviews[p.id] || ['', ''];
    const send = () => { d.reviews[p.id] = cur; api('/review', { pack: id, page: p.id, verdict: cur[0], text: cur[1] }).then(() => toast('已记录'), () => {}); };
    const t = el('textarea', { rows: 2, value: cur[1], placeholder: '哪里要改、缺什么细分、公差怎么给' });
    t.onchange = () => { cur[1] = t.value; send(); };
    const row = el('div', {}, ['可以用', '要修改', '不要这页'].map(v => {
      const b = btn(v, () => { cur[0] = v; row.querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b)); send(); }, 'opt' + (cur[0] === v ? ' on' : ''));
      return b;
    }));
    return [el('h3', { textContent: '审题意见（工艺师看不到）' }), row, el('p', {}, t)];
  }
  function noteBox(p) {
    const cur = d.notes[p.id] || ['', []];
    const send = () => { d.notes[p.id] = cur; api('/note', { pack: id, page: p.id, text: cur[0], reasons: cur[1] }).catch(() => {}); };
    const out = [];
    if (p.reasons) {
      out.push(el('p', { textContent: '主要难在哪？（可多选）' }), el('div', {}, p.reasons.map(r => {
        const b = btn(r, () => { cur[1] = cur[1].includes(r) ? cur[1].filter(x => x !== r) : [...cur[1], r]; b.classList.toggle('on'); send(); }, 'opt' + (cur[1].includes(r) ? ' on' : ''));
        b.disabled = locked; return b;
      })));
    }
    const t = el('textarea', { rows: 2, value: cur[0], disabled: locked });
    t.onchange = () => { cur[0] = t.value; send(); };
    out.push(el('p', { textContent: '备注（选填：这一页缺了哪种常见情况、哪题条件不对，写一句）' }), t);
    return out;
  }
  function pictures(p) {
    if (!p.images) return null;
    const im = p.images;
    if (!im.features) return el('div', { className: 'pair' }, viewer(im.cropTitle || '局部图（标了尺寸）', im.crop), viewer('整张原图', im.original, im.marks || []));
    // 整件题：点特征切换局部图，并在原图上框出位置
    const left = viewer(`局部图：${im.features[0].name}`, im.features[0].crop), right = viewer('整张原图', im.original, [im.features[0].mark]);
    const tabs = im.features.map((f, i) => btn(f.name, e => {
      left.setImage(f.crop, `局部图：${f.name}`); right.mark([f.mark]); tabs.forEach(b => b.classList.toggle('on', b === e.target));
    }, 'opt' + (i ? '' : ' on')));
    return [card(el('b', { textContent: '关键特征（点一个看一个）：' }), tabs), el('div', { className: 'pair' }, left, right)];
  }
  const body = el('div');
  async function submit() {
    if (!confirm('提交后就不能再改了，确定提交这套题？')) return;
    await api('/submit', { pack: id }); toast('已提交'); go2('#home');
  }
  function render() {
    document.querySelectorAll('.closebig').forEach(b => b.remove());
    const p = P.pages[page - 1];
    const wrap = n => el('div', { className: p && p.images ? '' : 'narrow' }, n);
    if (!page) {
      body.replaceChildren(wrap(card(h2(`${P.no}. ${P.title}`), P.intro.map(t => el('div', { textContent: t })),
        el('p', { className: 'muted', textContent: `共 ${total} 题，约 ${P.est_minutes} 分钟。` }), btn('开始答题', () => go(1), 'main'))));
    } else {
      let group = null, rows = [];
      const answer = card();
      const flush = () => { if (rows.length) answer.append(table(null, [], 'q')); if (rows.length) answer.lastChild.firstChild.append(...rows); rows = []; };
      for (const r of p.rows) {
        if (r[1] !== group) { flush(); group = r[1]; if (group) answer.append(el('h3', { textContent: group })); }
        rows.push(...row(p, r));
      }
      flush();
      answer.append(...(reviewing ? reviewBox(p) : p.type === 'text' ? [] : noteBox(p)), el('p', {}, btn('上一页', () => go(page - 1)), ' ',
        page < P.pages.length ? btn('下一页', () => go(page + 1), 'main') : locked ? null : btn('提交这套题', () => submit().catch(() => {}), 'main')));
      const headCard = card(el('div', { className: 'fixed' }, el('div', {}, h2(`${page}. ${p.title}`), p.ask ? el('h3', { textContent: '这题问：' + p.ask }) : null,
        (p.fixed || []).map(t => el('div', { textContent: t }))), diagram(p.diagram)));
      body.replaceChildren(wrap([headCard, pictures(p), answer].flat().filter(Boolean)));
    }
    progress(); scrollTo(0, 0);
  }
  show(card(el('div', { className: 'vbar' }, el('b', { textContent: P.title }), counter, btn(reviewing ? '回审题列表' : '回任务列表', () => go2(reviewing ? '#review' : '#home')))), nav, body);
  render();
}

/* ---------- 管理员 ---------- */
async function overview() {
  const d = await api('/overview');
  const admin = ME.role === 'admin';
  const cell = (u, p) => {
    const s = u.packs[p.id];
    return el('div', {}, el('div', { className: s.submitted ? 'ok' : '', textContent: s.submitted ? '已提交' : `${s.done}/${s.total}` }),
      s.submitted && admin ? btn('退回', async () => { if (confirm(`退回 ${u.name} 的“${p.title}”？`)) { await api('/return', { user: u.id, pack: p.id }); overview(); } }, 'flag') : null);
  };
  const file = el('input', { type: 'file', accept: '.json' }), who = el('select', {}, d.people.map(u => el('option', { value: u.id, textContent: u.name })));
  const load = async () => {
    if (!file.files[0]) return toast('先选文件');
    let data; try { data = JSON.parse(await file.files[0].text()); } catch (e) { return toast('文件不是结果文件'); }
    const r = await api('/import', { user: +who.value, data }); toast(`导入 ${r.count} 题，` + (r.left ? `还缺 ${r.left} 题，由本人补答后提交` : '已答全，直接算已提交')); overview();
  };
  show(card(h2('进度总览'), table(['工艺师', ...d.packs.map(p => `${p.no}. ${p.title}${p.locked ? '（锁）' : ''}`)], d.people.map(u => [u.name, ...d.packs.map(p => cell(u, p))]))),
    card(h2('收数据'), el('p', { textContent: '导出当前全部答案、上会清单、结论表，以及与上次导出相比的变化。只统计已提交的套题；6 人中 5 人一致才锁定。' }),
      el('a', { href: '/api/export' }, btn('导出 Excel', () => {}, 'main'))),
    card(h2('前后一致性（复查题）'), table(['姓名', '一致 / 总数'], d.consistency.map(c => [c.name, `${c.same} / ${c.total}`]))),
    card(h2('存疑最多的题'), d.flagged.length ? table(['题号', '人数'], d.flagged.map(f => [f.qid, f.n])) : el('div', { className: 'muted', textContent: '还没有' })),
    admin && card(h2('导入旧答卷'), el('p', { textContent: '第一批、第二批离线网页导出的结果文件，可以记到某位工艺师名下。' }), who, ' ', file, ' ', btn('导入', () => load().catch(() => {}))));
}
async function results() {
  const all = await api('/results');
  const packNames = Object.fromEntries((await api('/packs')).map(p => [p.id, p.title]));
  const states = ['接近一致', '上会讨论', '题目存疑', '暂定', '锁定', '未收齐'];
  const stateSel = el('select', {}, el('option', { value: '', textContent: '要处理的' }), states.map(s => el('option', { value: s, textContent: s })));
  const packSel = el('select', {}, el('option', { value: '', textContent: '全部题包' }), Object.entries(packNames).map(([v, t]) => el('option', { value: v, textContent: t })));
  const box = el('div');
  const pick = () => all.filter(r => (!packSel.value || r.pack === packSel.value) && (stateSel.value ? r.state === stateSel.value : !['锁定', '未收齐'].includes(r.state) && !r.conclusion));
  const render = () => {
    const list = pick();
    box.replaceChildren(el('p', { textContent: `${list.length} 题` + (list.length > 200 ? '，先显示前 200 题' : '') }),
      table(['题目', '各人答案', '结论', '会上结论', '投票'], list.slice(0, 200).map(r => {
        const sel = el('select', {}, el('option', { value: '', textContent: '未定' }), r.options.filter(o => o !== '没做过').map(o => el('option', { value: o, textContent: o, selected: o === r.conclusion })));
        const note = el('input', { value: r.note, placeholder: '说明' });
        const send = () => api('/conclude', { qid: r.qid, value: sel.value, note: note.value }).then(() => { r.conclusion = sel.value; r.note = note.value; toast('已记录'); }, () => {});
        sel.onchange = note.onchange = send;
        return [el('div', {}, `${packNames[r.pack]} · ${r.title}`, el('small', { textContent: `${r.group} ${r.label} ${r.hint}` })),
          el('div', {}, Object.entries(r.answers).map(([n, v]) => el('small', { textContent: `${n}：${v || '—'}` })), r.flags.map(f => el('small', { className: 'warn', textContent: '存疑 ' + f }))),
          `${r.state}${r.level ? ' ' + r.level : ''}`, el('div', {}, sel, note),
          btn(r.open ? '关闭投票' : '开放投票', async e => { await api('/open-vote', { qids: [r.qid], open: !r.open }); r.open = !r.open; e.target.textContent = r.open ? '关闭投票' : '开放投票'; })];
      })));
  };
  stateSel.onchange = packSel.onchange = render;
  show(card(h2('结果与分歧'), packSel, ' ', stateSel), card(box));
  render();
}
async function meeting() {
  const items = await api('/meeting');
  const boss = ME.role !== 'engineer';
  show(el('div', { className: 'narrow' }, card(h2('会议'), el('div', { textContent: items.length ? `开放投票 ${items.length} 题` : '现在没有开放投票的题' }), btn('刷新', () => meeting())),
    items.map(i => {
      const cell = el('div', {}, i.options.map(o => {
        const b = btn(o, async () => { await api('/vote', { qid: i.qid, value: o }); cell.querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b)); }, 'opt' + (i.vote === o ? ' on' : ''));
        b.disabled = ME.role === 'admin'; return b;
      }));
      const text = o => Object.entries(o || {}).map(([k, v]) => `${k}×${v}`).join('  ') || '—';
      return [card(el('b', { textContent: `${i.pack} · ${i.title}` }), i.fixed.map(t => el('div', { className: 'muted', textContent: t })),
        el('div', { textContent: `${i.group} ${i.label}　${i.hint}` }),
        boss ? el('div', { textContent: `原始答案 ${text(i.dist)}　本次投票 ${text(i.tally)}` + (i.conclusion ? `　结论 ${i.conclusion}` : '') }) : null, cell),
        i.images ? el('div', { className: 'pair' }, viewer('局部图', i.images.crop || i.images.features[0].crop), viewer('整张原图', i.images.original, i.images.marks || [])) : null];
    })));
}
async function review() {
  const d = await api('/reviews');
  show(el('div', { className: 'narrow' }, card(h2('审题'), el('p', { textContent: '逐套逐页看题目，每页点“可以用 / 要修改 / 不要这页”，要改的写一句。这里不答题。' }),
    table(['题包', '页数', '已审', '有意见', ''], d.packs.map(p => [`${p.no}. ${p.title}`, p.pages, p.reviewed, p.change, btn('审这套', () => go2('#check/' + p.id))]))),
    card(h2('意见汇总'), d.items.length ? table(['页', '意见', '谁'], d.items.map(i => [`${i.pack} · ${i.title}`, `${i.verdict}　${i.text}`, i.name])) : el('div', { className: 'muted', textContent: '还没有' }))));
}
async function packsAdmin() {
  const packs = await api('/packs');
  show(card(h2('题包'), table(['题包', '题数', '状态', '建议完成日期', ''], packs.map(p => {
    const open = el('select', {}, el('option', { value: '0', textContent: '已开放' }), el('option', { value: '1', textContent: '锁住' }));
    open.value = p.locked ? '1' : '0';
    const due = el('input', { type: 'date', value: p.due });
    return [`${p.no}. ${p.title}`, p.total, open, due, el('div', {}, btn('保存', async () => { await api('/pack-state', { pack: p.id, locked: open.value === '1', due: due.value }); toast('已保存'); packsAdmin(); }), ' ',
      btn('预览', () => go2('#check/' + p.id)))];
  }))));
}
async function users() {
  const list = await api('/users');
  const login = el('input', { placeholder: '账号' }), name = el('input', { placeholder: '姓名' });
  const role = el('select', {}, Object.entries(ROLE).reverse().map(([v, t]) => el('option', { value: v, textContent: t })));
  show(card(h2('账号'), table(['账号', '姓名', '角色', '状态', ''], list.map(u => {
    const n = el('input', { value: u.name });
    n.onchange = () => api('/user', { id: u.id, name: n.value }).then(() => toast('已改名'));
    return [u.login, n, ROLE[u.role], u.active ? '启用' : '停用', el('div', {},
      btn('重置密码', async () => { if (confirm(`重置 ${u.name} 的密码？`)) { const r = await api('/user', { id: u.id, reset: true }); alert(`${u.login} 的临时密码：${r.password}\n只显示这一次`); } }), ' ',
      btn(u.active ? '停用' : '启用', async () => { await api('/user', { id: u.id, active: !u.active }); users(); }))];
  }))), card(h2('新增账号'), login, ' ', name, ' ', role, ' ', btn('新增', async () => {
    const r = await api('/user', { login: login.value, name: name.value, role: role.value }); alert(`临时密码：${r.password}\n只显示这一次`); users();
  }, 'main')));
}

async function route() {
  try {
    if (!ME) ME = await api('/me');
  } catch (e) { return loginView(); }
  header();
  if (ME.mustChange) return passwordView();
  const [view, id] = location.hash.slice(1).split('/');
  const allowed = { admin: ['overview', 'results', 'meeting', 'packs', 'users', 'check', 'review'], director: ['home', 'overview', 'results', 'meeting', 'pack', 'check', 'review'], engineer: ['home', 'meeting', 'pack'] }[ME.role];
  const name = allowed.includes(view) ? view : allowed[0];
  try {
    await { overview, results, meeting, packs: packsAdmin, users, home, review, pack: () => packView(id, false), check: () => packView(id, true) }[name]();
  } catch (e) { console.error(e); }
}
addEventListener('hashchange', () => { if (ME) route(); });
route();
