'use strict';

const $ = id => document.getElementById(id);
const apiRoot = '/astro/guide';
const ns = 'http://www.w3.org/2000/svg';
let toastTimer;
const state = {card: null};

const classLabel = {
  bright: '实亮', dark: '实暗', pending: '待核', missing: '缺测', saturated: '饱和',
};
const classTone = {bright: 'tone-bright', dark: 'tone-dark', pending: 'tone-pending',
  missing: 'tone-missing', saturated: 'tone-saturated'};
const directionLabel = {'1': '正向（东行）', '-1': '反向（西行）'};

function el(tag, value, className) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  if (className) node.className = className;
  return node;
}
async function api(url, method = 'GET', data) {
  const options = {method};
  if (data !== undefined) {
    options.headers = {'Content-Type': 'application/json'};
    options.body = JSON.stringify(data);
  }
  const response = await fetch(url, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || '请求失败');
  return result;
}
function announce(value, global = false) {
  if (!global) {$('status').textContent = value; return;}
  $('globalStatus').hidden = !value;
  $('globalStatus').textContent = value;
  clearTimeout(toastTimer);
  if (value) toastTimer = setTimeout(() => {$('globalStatus').hidden = true;}, 6000);
}
function safe(operation, area) {
  return async event => {
    try {await operation(event);}
    catch (error) {
      if (area) $(area).textContent = error.message;
      else announce(error.message, true);
    }
  };
}
function bind(id, operation, area) {$(id).addEventListener('click', safe(operation, area));}

async function listCards() {
  const cards = await api(`${apiRoot}/cards`);
  const list = $('cardList');
  list.replaceChildren();
  if (!cards.length) {list.append(el('p', '暂无工卡', 'muted')); return;}
  cards.forEach(card => {
    const button = el('button', undefined, `entry${state.card?.id === card.id ? ' selected' : ''}`);
    button.type = 'button';
    const name = el('span', card.name);
    name.append(el('small', `${card.state} · 起站 ${card.chosen_start ?? '—'}`));
    button.append(el('span', undefined, 'entry-bullet'), name);
    button.addEventListener('click', safe(() => loadCard(card.id)));
    list.append(button);
  });
}

function openDialog(payload) {
  const form = $('cardForm');
  form.reset();
  const flat = {...payload};
  flat.standard_stars = payload.standard_stars.join(' ');
  flat.raw_codes = JSON.stringify(payload.raw_codes);
  for (const field of form.elements) {
    if (field.name && flat[field.name] !== undefined) field.value = flat[field.name];
  }
  $('cardFormMessage').textContent = '';
  $('cardDialog').showModal();
}

function collectForm(form) {
  const value = Object.fromEntries(new FormData(form).entries());
  const numeric = ['slope', 'intercept_x', 'intercept_y', 'frame_width', 'frame_height',
    'background', 'radius', 'inner', 'outer', 'old_start', 'old_end', 'bright_threshold',
    'dark_threshold', 'anchor_start', 'anchor_end', 'target_sky', 'scan_min_start',
    'scan_max_start', 'scan_length'];
  numeric.forEach(key => {value[key] = Number(value[key]);});
  value.standard_stars = value.standard_stars.split(/[\s,]+/).filter(Boolean).map(Number);
  try {
    value.raw_codes = JSON.parse(value.raw_codes);
  } catch {
    throw new Error('旧片中心原码必须是 JSON 对象，如 {"23":1500,"26":500}。');
  }
  return value;
}

function renderOldFilm(card) {
  const work = card.workcard;
  $('cardName').textContent = card.name;
  $('cardFacts').textContent =
    `${work.frame_width}×${work.frame_height} px · 孔径 r${work.radius} / 环 ${work.inner}-${work.outer} · ` +
    `旧覆盖 ${work.old_start}–${work.old_end} · 亮标线 ${work.bright_threshold} / 暗标线 ${work.dark_threshold} ADU`;
  $('oldDownload').href = `${apiRoot}/cards/${card.id}/old-source.png`;
  $('oldPreview').src = `${apiRoot}/cards/${card.id}/old.png`;
  const groups = card.old_groups;
  $('oldLegend').replaceChildren(
    ...Object.entries(classLabel).map(([key, label]) =>
      el('span', `${label} ${groups[key]?.length ?? 0}`, `pill ${classTone[key]}`)));
  const groupLines = $('oldGroups');
  groupLines.replaceChildren();
  for (const key of ['bright', 'dark', 'pending', 'saturated', 'missing']) {
    if (groups[key]?.length) {
      groupLines.append(el('span', `${classLabel[key]}：${groups[key].join('、')}`, `group-line ${classTone[key]}`));
    }
  }
  const grid = $('oldReadings');
  grid.replaceChildren();
  Object.entries(card.old_readings).forEach(([station, reading]) => {
    const cell = el('div', undefined, `station-cell ${classTone[reading.class]}`);
    cell.append(el('b', `原站 ${station}`),
      el('span', `天图 ${skyText(card, Number(station))}`),
      el('span', `净光 ${fmt(reading.net)} ADU`),
      el('span', `天空 ${fmt(reading.sky)} · 峰 ${reading.peak ?? '—'}`),
      el('span', classLabel[reading.class] + (reading.reason ? `（${reading.reason}）` : '')));
    grid.append(cell);
  });
}

function skyText(card, mount) {
  const compatible = card.compatible;
  const skies = new Set(compatible.map(item => {
    if (item.direction === 1) return mount + item.anchor - 30;
    return 2 * item.anchor - mount;
  }));
  return [...skies].sort((a, b) => a - b).join(' / ');
}

function fmt(value, digits = 0) {
  return value === null || value === undefined ? '—' : Number(value).toFixed(digits);
}

function renderCandidates(card) {
  const body = $('candidateTable').querySelector('tbody');
  body.replaceChildren();
  card.candidates.forEach(item => {
    const tr = el('tr');
    tr.append(el('td', String(item.anchor)),
      el('td', directionLabel[String(item.direction)]),
      el('td', item.compatible ? '相容保留' : '证据相斥排除',
        item.compatible ? 'verdict-ok' : 'verdict-bad'));
    body.append(tr);
  });
  const origins = card.origins;
  const verdict = $('originVerdict');
  verdict.replaceChildren();
  if (!card.compatible.length) {
    verdict.append(el('p', '没有任何摆位与旧片硬证据相容，请复核工卡。', 'verdict-bad'));
    return;
  }
  if (origins.origin_anchor !== null) {
    verdict.append(el('p', `原点认定：架子原站 30 对应天图 ${origins.origin_anchor} 站（整数移位 ${origins.origin_anchor - 30}）。`));
  } else {
    verdict.append(el('p', `原点仍有多个候选：${origins.anchors.join('、')}。`));
  }
  if (origins.direction !== null) {
    verdict.append(el('p', `方向认定：${directionLabel[String(origins.direction)]}。`, 'verdict-ok'));
  } else {
    verdict.append(el('p', `东西向留待证：${origins.directions.map(d => directionLabel[String(d)]).join(' 与 ')} 都与旧证据相容。`, 'verdict-wait'));
  }
  const conflictBox = $('candidateConflicts');
  conflictBox.replaceChildren();
  card.candidates.filter(item => !item.compatible).forEach(item => {
    const lines = item.conflicts.slice(0, 4).map(c =>
      `原站${c.station}→天图${c.sky}：${c.detail}`);
    conflictBox.append(el('p',
      `排除 ${item.anchor} / ${directionLabel[String(item.direction)]}：${lines.join('；')}${item.conflicts.length > 4 ? ' …' : ''}`,
      'conflict-line'));
  });
}

function renderPlan(card) {
  const plan = card.plan;
  const work = card.workcard;
  $('planMeta').textContent =
    `目标天图 ${work.target_sky} 站 · 起站限 ${work.scan_min_start}–${work.scan_max_start} · 每条 ${work.scan_length} 站`;
  const verdict = $('planVerdict');
  verdict.replaceChildren();
  const body = $('startTable').querySelector('tbody');
  body.replaceChildren();
  $('sheetBox').hidden = true;
  $('sheetBox').replaceChildren();
  if (!plan) {
    verdict.append(el('p', '无相容摆位，无法规划。', 'verdict-bad'));
    $('signSheet').disabled = true;
    $('startInput').value = '';
    return;
  }
  $('signSheet').disabled = false;
  const chosen = plan.chosen_start;
  if (plan.both_starts.length) {
    verdict.append(el('p', `可兼得：起站 ${plan.both_starts.join('、')} 同时保证目标入片并可鉴别方向。`, 'verdict-ok'));
  } else {
    verdict.append(
      el('p', `兼得判定：保目标起站 ${plan.guarantee_starts.join('、') || '无'} ；可鉴别方向起站 ${plan.discriminating_starts.join('、') || '无'}，两集不相交，无法兼得。`, 'verdict-wait'),
      el('p', `现场真起站定为 ${chosen.start}：${chosen.commitment}`, 'verdict-ok'),
      el('p', `风险：${chosen.risk}`, 'verdict-bad'));
  }
  $('startInput').value = chosen.start;
  $('startInput').min = work.scan_min_start;
  $('startInput').max = work.scan_max_start;
  plan.starts.forEach(row => {
    const tr = el('tr', undefined, row.start === chosen.start ? 'row-chosen' : '');
    const mounts = Object.entries(row.target_mount_by_placement)
      .map(([placement, mount]) => `${placement}→原站${mount}`).join('；') || '目标不在带内';
    tr.append(el('td', String(row.start)),
      el('td', row.target_guaranteed ? '保证' : '不保证', row.target_guaranteed ? 'verdict-ok' : 'verdict-bad'),
      el('td', row.discriminates_direction ? '可鉴别' : '不可', row.discriminates_direction ? 'verdict-ok' : 'verdict-wait'),
      el('td', row.discriminator_stations.join('、') || '—'),
      el('td', mounts));
    body.append(tr);
  });
  renderSheet(card);
}

function renderSheet(card) {
  const box = $('sheetBox');
  if (!card.sheet) {box.hidden = true; box.replaceChildren(); return;}
  const sheet = card.sheet;
  box.hidden = false;
  box.replaceChildren(
    el('h3', `已签拍摄单（${sheet.id.slice(0, 8)}）`),
    el('p', `实扫原站 ${sheet.start}–${sheet.end}，共 ${sheet.length} 站。`),
    el('p', sheet.is_recommended ? '采用规划推荐起站。' : '现场改签起站，承诺与风险按规划口径标注。', 'muted'),
    el('p', `承诺：${sheet.commitment}`, 'verdict-ok'),
    el('p', `风险：${sheet.risk ?? '无'}`, sheet.risk ? 'verdict-bad' : 'verdict-ok'));
}

function renderReturns(card) {
  const host = $('returnResult');
  host.replaceChildren();
  card.returns.forEach(item => {
    const card2 = el('div', undefined, 'return-card');
    const tone = item.verdict === 'resolved' ? 'verdict-ok'
      : item.verdict === 'rejected' ? 'verdict-bad' : 'verdict-wait';
    card2.append(el('h3', `回片 ${item.id.slice(0, 8)} · ${item.source_name}`));
    card2.append(el('p', `${item.note}`, tone));
    card2.append(el('p', `覆盖原站：${item.covered_stations.join('、')}`, 'muted'));
    const groupLine = el('div');
    Object.entries(item.groups).filter(([, stations]) => stations.length)
      .forEach(([key, stations]) => groupLine.append(
        el('span', `${classLabel[key]} ${stations.join('、')}`, `group-line ${classTone[key]}`)));
    card2.append(groupLine);
    const table = el('table');
    table.append(el('thead'));
    const head = table.querySelector('thead');
    const hr = el('tr');
    ['候选摆位', '判定', '相斥证据'].forEach(text => hr.append(el('th', text)));
    head.append(hr);
    const tbody = el('tbody');
    item.candidates.forEach(candidate => {
      const tr = el('tr');
      const detail = candidate.conflicts.slice(0, 3).map(c => `原站${c.station}→天图${c.sky}`).join('；') || '—';
      tr.append(el('td', `${candidate.anchor} / ${directionLabel[String(candidate.direction)]}`),
        el('td', candidate.compatible ? '保留' : '排除', candidate.compatible ? 'verdict-ok' : 'verdict-bad'),
        el('td', detail));
      tbody.append(tr);
    });
    table.append(tbody);
    card2.append(table);
    const targetTitle = el('p', '目标天区按实际有效原像核查：', 'muted');
    card2.append(targetTitle);
    item.target_checks.forEach(check => {
      card2.append(el('p',
        `${check.anchor} / ${directionLabel[String(check.direction)]}：目标对应原站 ${check.mount_station}，` +
        `${check.in_strip ? '在回片内' : '不在回片内'}，读数 ${classLabel[check.class]}（净光 ${fmt(check.net)} ADU）` +
        `${check.reason ? `，${check.reason}` : ''}`,
        check.in_strip ? 'verdict-ok' : 'verdict-bad'));
    });
    host.append(card2);
  });
  const history = $('returnHistory');
  history.replaceChildren();
  card.returns.forEach(item => {
    const cell = el('div', undefined, 'station-cell');
    cell.append(el('b', item.id.slice(0, 8)), el('span', item.source_name),
      el('span', `覆盖 ${item.covered_stations[0]}–${item.covered_stations.at(-1)}`),
      el('span', item.note));
    history.append(cell);
  });
}

async function showCard(card) {
  state.card = card;
  $('intro').hidden = true;
  $('desk').hidden = false;
  renderOldFilm(card);
  renderCandidates(card);
  renderPlan(card);
  renderReturns(card);
  history.replaceState(null, '', `/astro/guide/?card=${card.id}`);
  await listCards();
}
async function loadCard(id) {
  await showCard(await api(`${apiRoot}/cards/${id}`));
}

bind('fillSample', async () => openDialog(await api(`${apiRoot}/sample`)));
bind('introSample', async () => openDialog(await api(`${apiRoot}/sample`)));
document.querySelectorAll('.close-dialog').forEach(button =>
  button.addEventListener('click', () => button.closest('dialog').close()));

$('cardForm').addEventListener('submit', safe(async event => {
  event.preventDefault();
  const created = await api(`${apiRoot}/cards`, 'POST', collectForm(event.currentTarget));
  $('cardDialog').close();
  await showCard(created);
  announce('工卡已分析并保存，旧原片已留档。');
}, 'cardFormMessage'));

bind('signSheet', async () => {
  const start = Number($('startInput').value);
  const updated = await api(`${apiRoot}/cards/${state.card.id}/sheet`, 'POST', {start});
  state.card = updated;
  renderPlan(updated);
  await listCards();
  announce('拍摄单已签发并随工卡保存（仅一张）。');
});

$('returnForm').addEventListener('submit', safe(async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const file = form.elements.image.files[0];
  if (!file) throw new Error('请先选择回片文件。');
  const data = new FormData();
  data.append('image', file);
  data.append('covered', $('coveredInput').value);
  const response = await fetch(`${apiRoot}/cards/${state.card.id}/returns`, {method: 'POST', body: data});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || '回片核验失败。');
  state.card = result.card;
  renderReturns(state.card);
  renderCandidates(state.card);
  announce(`回片核验完成：${result.return.verdict}`);
  form.reset();
}, 'returnMessage'));

void safe(async () => {
  const selected = new URLSearchParams(location.search).get('card');
  if (selected) await loadCard(selected);
  else await listCards();
})();
