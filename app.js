const $ = id => document.getElementById(id);
const state = {
  region: 'national', mode: 'dip', data: null, dipData: null, drgData: null, shDrgData: null, fjDrgData: null, hbDipData: null,
  diagnoses: [], operations: [], suggestions: { dx: [], op: [] }, switching: false,
};
const norm = value => String(value ?? '').trim().toUpperCase().replace(/\s+/g, '');

function node(tag, className = '', content = '') {
  const result = document.createElement(tag);
  if (className) result.className = className;
  if (content) result.textContent = content;
  return result;
}

function clear(element) { element.replaceChildren(); }

function exactName(code, kind) {
  return state.suggestions[kind].find(item => item.code === code)?.name ?? '';
}

async function searchDrg(kind, query) {
  const apiMode = (state.mode === 'sh_drg' || state.mode === 'fj_drg') ? state.mode : 'drg';
  const url = `./api/search?mode=${apiMode}&kind=${kind}&q=${encodeURIComponent(query)}`;
  const response = await fetch(url);
  if (!response.ok) throw new Error('编码字典查询失败');
  return (await response.json()).suggestions;
}

function renderSelected(kind) {
  const list = kind === 'dx' ? state.diagnoses : state.operations;
  const container = $(kind === 'dx' ? 'diagnosis-list' : 'operation-list');
  $(kind === 'dx' ? 'dx-count' : 'op-count').textContent = `${list.length} 项`;
  clear(container);
  list.forEach((item, index) => {
    const row = node('div', `selected-item ${index === 0 ? 'main' : ''}`);
    row.append(node('span', 'item-order', String(index + 1)));
    const body = node('div', 'item-body');
    const top = node('div', 'item-top');
    top.append(node('span', 'item-code', item.code));
    if (index === 0) top.append(node('span', 'item-tag', kind === 'dx' ? '主诊断' : '主操作'));
    if (index > 0 && item.ccType && (state.mode === 'drg' || state.mode === 'sh_drg' || state.mode === 'fj_drg')) {
      top.append(node('span', 'item-tag severity', item.ccType));
    }
    body.append(top);
    const name = item.name || exactName(item.code, kind);
    if (name) body.append(node('div', 'item-name', name));
    row.append(body);
    const remove = node('button', 'remove-item', '×');
    remove.type = 'button';
    remove.setAttribute('aria-label', `移除 ${item.code}`);
    remove.onclick = () => { list.splice(index, 1); renderSelected(kind); };
    row.append(remove);
    container.append(row);
  });
}

async function addCode(kind, rawCode, suppliedName = '', ccType = '') {
  const input = $(kind === 'dx' ? 'diagnosis-input' : 'operation-input');
  const code = norm(rawCode || input.value);
  const list = kind === 'dx' ? state.diagnoses : state.operations;
  if (!code) return;
  const codePattern = kind === 'dx' ? /^[A-Z0-9][A-Z0-9.+*]*$/i : /^[A-Z0-9][A-Z0-9.]*$/i;
  if (!codePattern.test(code)) {
    showError('请输入编码；如需按名称查找，请从下拉建议中选取。');
    return;
  }
  if (list.some(item => item.code === code)) {
    showError(`${code} 已添加，请勿重复输入。`);
    return;
  }
  const item = { code, name: suppliedName || ((state.mode === 'dip' || state.mode === 'hb_dip') ? exactName(code, kind) : ''), ccType };
  list.push(item);
  input.value = '';
  $(kind === 'dx' ? 'diagnosis-suggestions' : 'operation-suggestions').hidden = true;
  $('form-error').hidden = true;
  renderSelected(kind);
  input.focus();
  if ((state.mode === 'drg' || state.mode === 'sh_drg' || state.mode === 'fj_drg') && !suppliedName) {
    try {
      const found = (await searchDrg(kind, code)).find(result => result.code === code);
      if (found && list.includes(item)) {
        item.name = found.name;
        item.ccType = found.ccType || '';
        renderSelected(kind);
      }
    } catch (_) { /* The code remains usable even if its display name is unavailable. */ }
  }
}

function showError(message) {
  $('form-error').textContent = message;
  $('form-error').hidden = false;
}

function setupSearch(kind) {
  const input = $(kind === 'dx' ? 'diagnosis-input' : 'operation-input');
  const popup = $(kind === 'dx' ? 'diagnosis-suggestions' : 'operation-suggestions');
  let requestNumber = 0;
  input.addEventListener('input', async () => {
    const currentRequest = ++requestNumber;
    const requestMode = state.mode;
    const query = input.value.trim().toUpperCase();
    clear(popup);
    if (query.length < 2) { popup.hidden = true; return; }
    let found = [];
    if (state.mode === 'drg' || state.mode === 'sh_drg' || state.mode === 'fj_drg') {
      try { found = await searchDrg(kind, input.value.trim()); }
      catch (_) { popup.hidden = true; return; }
    } else {
      const starts = [], contains = [];
      for (const item of state.suggestions[kind]) {
        if (item.code.startsWith(query)) starts.push(item);
        else if (item.code.includes(query) || item.name.includes(input.value.trim())) contains.push(item);
        if (starts.length >= 8 && contains.length >= 4) break;
      }
      found = [...starts.slice(0, 8), ...contains.slice(0, 4)].slice(0, 10);
    }
    if (currentRequest !== requestNumber || state.mode !== requestMode ||
        input.value.trim().toUpperCase() !== query) return;
    if (!found.length) { popup.hidden = true; return; }
    for (const item of found) {
      const option = node('button', 'suggestion');
      option.type = 'button';
      option.append(node('b', '', item.code), node('small', '', item.name));
      option.addEventListener('mousedown', event => {
        event.preventDefault();
        addCode(kind, item.code, item.name, item.ccType || '');
      });
      popup.append(option);
    }
    popup.hidden = false;
  });
  input.addEventListener('keydown', event => {
    if (event.key === 'Enter') { event.preventDefault(); addCode(kind); }
    if (event.key === 'Escape') popup.hidden = true;
  });
  input.addEventListener('blur', () => setTimeout(() => { popup.hidden = true; }, 120));
}

function detail(container, label, value, extra = '') {
  const box = node('div', `result-detail ${extra}`);
  box.append(node('div', 'detail-label', label), node('div', 'detail-value', value || '—'));
  container.append(box);
}

function ruleLine(box, label, value) {
  const line = node('div', 'rule-line');
  line.append(node('em', '', label), node('code', '', value || '无'));
  box.append(line);
}

function renderDrgResult(result) {
  const isSh = result.scheme === 'sh_drg';
  const isFj = result.scheme === 'fj_drg';
  const isLocal = isSh || isFj;
  const editionLabel = isSh ? '上海 DRG 2.0' : isFj ? '福建 DRG 2.0' : 'CHS-DRG 3.0';
  const root = $('result-content');
  clear(root);
  $('trace-card').hidden = false;
  renderTrace(result.trace);
  const hero = node('div', 'result-hero');
  hero.append(node('div', `result-status ${result.hit ? '' : 'warn'}`,
    result.hit ? `分组成功 · ${editionLabel}` : `未能完成 ${editionLabel} 分组`));
  if (!result.hit) {
    hero.append(node('h3', '', isFj ? '0000 未入组' : '未入组'), node('p', '', result.message));
    root.append(hero);
    return;
  }
  const hit = result.hit;
  hero.append(node('h3', '', hit.code), node('p', '', hit.name));
  const chips = node('div', 'result-chips');
  chips.append(node('span', 'result-chip', hit.weight ? `参考权重 ${hit.weight}` : (isSh ? '参考权重：开源版不含权重' : isFj ? '参考权重：PDF 不含权重' : '参考权重：暂无参考数据')));
  chips.append(node('span', 'result-chip fee-chip',
    hit.fee ? `参考费用 ${Number(hit.fee).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} 元` : (isLocal ? '参考费用：暂无本地费用表' : '参考费用：暂无参考数据')));
  if (hit.label) chips.append(node('span', 'result-chip neutral', hit.label));
  hero.append(chips);
  root.append(hero);
  const grid = node('div', 'result-grid path-grid');
  for (const [key, label] of [['mdc', 'MDC 大类'], ['adrg', 'ADRG 核心病组'], ['drg', '最终 DRG']]) {
    const row = result.path[key];
    detail(grid, label, row ? `${row.code} · ${row.name}` : '未命中');
  }
  root.append(grid);
  const rules = node('div', 'rule-box');
  rules.append(node('strong', '', '最终病组的判断条件'));
  if (!isLocal) ruleLine(rules, 'ADRG', result.path.adrg?.rule || '先期分组');
  ruleLine(rules, 'DRG', result.path.drg?.rule || (isSh ? '上海细分组规则' : isFj ? '福建细分组规则' : '本 ADRG 的默认末档'));
  root.append(rules);
  const note = node('p', 'reference-note',
    isSh
      ? '说明：上海 DRG 2.0 规则来源于开源社区整理（底层复用 chs-2.0），不含权重与费用数据，仅供流程演示与研究参考。'
      : isFj
        ? '说明：福建 DRG 2.0 病组目录源自《福建省按病组（DRG）付费分组方案2.0版》PDF（底层复用 chs-2.0 公共骨架）；部分专科尾组（CB4/CB5/CB7/RL1/RL2/RN2）采用参考编码映射，实际结算以福建省医保局正式配置为准。'
        : '金额来自 CHS-DRG 3.0 参考表，是参考费用，不代表实际医保结算款。');
  root.append(note);
}

function renderResult(result) {
  if (result.scheme === 'drg' || result.scheme === 'sh_drg' || result.scheme === 'fj_drg') { renderDrgResult(result); return; }
  const root = $('result-content');
  clear(root);
  $('trace-card').hidden = false;
  renderTrace(result.trace);

  const isHb = result.scheme === 'hb_dip';
  const hero = node('div', 'result-hero');
  const statusText = result.status === 'matched'
    ? (isHb ? `匹配完成 · ${result.hit?.diseaseKind || '核心病种'}` : '匹配完成 · 核心病种')
    : result.status === 'comprehensive_pending'
      ? '未命中核心病种 · 待操作分类'
      : '规则检查结果';
  const status = node('div', `result-status ${result.status === 'matched' ? '' : 'warn'}`, statusText);
  hero.append(status);
  if (result.hit) {
    hero.append(node('h3', '', result.hit.key), node('p', '', result.hit.name));
    const chips = node('div', 'result-chips');
    chips.append(node('span', 'result-chip', result.hit.sectionLabel), node('span', 'result-chip neutral', `表内序号 ${result.hit.number}`));
    if (isHb && result.hit.diseaseKind) chips.append(node('span', 'result-chip neutral', result.hit.diseaseKind));
    if (isHb && result.hit.diseaseCode) chips.append(node('span', 'result-chip neutral', `原表病种编码 ${result.hit.diseaseCode}`));
    if (result.grassroots?.length) {
      chips.append(node('span', 'result-chip',
        isHb ? result.grassroots[0].name : `基层病种 · 第 ${result.grassroots[0].number} 项`));
    }
    hero.append(chips);
    root.append(hero);
    const grid = node('div', 'result-grid');
    detail(grid, '规则分类', `${result.hit.category} · ${result.hit.sectionLabel}`);
    detail(grid, '规则来源', `${result.sourceSheetName} · 第 ${result.hit.row} 行`);
    detail(grid, '输入主诊断', result.processed.principalDx);
    detail(grid, '输入主操作', result.processed.mainOperation || '未填写');
    root.append(grid);
    const rules = node('div', 'rule-box');
    rules.append(node('strong', '', '命中条件'));
    ruleLine(rules, '主诊断', result.hit.diagnosisRule);
    ruleLine(rules, '操作', result.hit.operationRule);
    if (result.hit.auxiliaryRule) ruleLine(rules, '附加条件', result.hit.auxiliaryRule);
    root.append(rules);
    if (result.alternatives.length) {
      const more = node('details', 'alternatives');
      more.append(node('summary', '', `另有 ${result.alternatives.length} 条候选规则，点击查看`));
      const list = node('ul');
      result.alternatives.forEach(item => list.append(node('li', '', `${item.key}${item.diseaseCode ? `（${item.diseaseCode}）` : ''} · ${item.name}`)));
      more.append(list);
      root.append(more);
    }
  } else {
    const fallbackTitle = result.status === 'excluded'
      ? '不纳入分组'
      : result.status === 'comprehensive_pending'
        ? '综合病种候选（待操作分类）'
        : result.status === 'unmatched'
          ? '未命中核心规则'
          : '需要核对输入';
    hero.append(node('h3', '', fallbackTitle));
    hero.append(node('p', '', result.message));
    const chips = node('div', 'result-chips');
    chips.append(node('span', 'result-chip neutral',
      result.status === 'comprehensive_pending'
        ? '当前河北目录未附 SS/ZDXCZ/ZLXCZ 分类表'
        : result.status === 'unmatched'
          ? '不自动判定为综合病种'
          : '已停止后续规则匹配'));
    hero.append(chips);
    root.append(hero);
    if (result.status === 'comprehensive_pending' && result.alternatives?.length) {
      const box = node('div', 'rule-box');
      box.append(node('strong', '', '按主诊断匹配的综合病种候选'));
      result.alternatives.forEach(item => ruleLine(box, item.key, item.name));
      root.append(box);
    } else if (result.status === 'unmatched') {
      const box = node('div', 'rule-box');
      box.append(node('strong', '', '下一步建议'), node('div', 'detail-value', '请核对主诊断、主操作及其他诊断、操作是否录入完整。'));
      root.append(box);
    }
  }
}

function renderTrace(trace) {
  const list = $('trace-list');
  clear(list);
  trace.forEach(item => {
    const row = node('div', `trace-item ${item.state}`);
    row.append(node('span', 'trace-indicator', item.state === 'passed' ? '✓' : item.state === 'blocked' ? '!' : item.state === 'info' ? 'i' : '–'));
    const body = node('div');
    body.append(node('strong', '', item.title), node('p', '', item.detail));
    row.append(body);
    list.append(row);
  });
}

function currentCase() {
  const payload = {
    mode: state.mode,
    diagnoses: state.diagnoses.map(item => item.code),
    operations: state.operations.map(item => item.code),
    sex: $('sex').value,
    age: $('age').value,
    ageDays: $('age').value === '0' ? $('age-days').value : null,
    birthWeight: $('weight').value,
    admissionWeight: $('weight').value,
    lengthOfStay: $('days').value,
  };
  if (state.mode === 'sh_drg') {
    payload.dischargeStatus = $('discharge-status').value;
    payload.newTechnique = $('new-technique').checked;
  }
  if (state.mode === 'fj_drg') {
    payload.eyeSide = $('fj-eye-side').value;
    payload.tomoSite = $('fj-tomo-site').value;
    payload.cyberKnife = $('fj-cyberknife').checked;
    payload.rad3d = $('fj-rad3d').checked;
    payload.combinedTherapy = $('fj-combined').checked;
  }
  return payload;
}

async function runGrouping() {
  $('form-error').hidden = true;
  if (!state.data) { showError('规则数据尚未加载完成。'); return; }
  if (!state.diagnoses.length) { showError('请先添加主要诊断。'); $('diagnosis-input').focus(); return; }
  if ($('weight').value.trim() && !/^\d+$/.test($('weight').value.trim())) {
    showError('入院体重只能填写数字，不要附加 g 等单位。'); $('weight').focus(); return;
  }
  if (Number($('age').value) < 0 || Number($('days').value) < 0) {
    showError('年龄和住院天数不能为负数。'); return;
  }
  const button = $('run-button');
  button.disabled = true;
  try {
    const response = await fetch('./api/group', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(currentCase()),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
    renderResult(result);
  } catch (error) {
    showError(error.message);
  } finally {
    button.disabled = false;
  }
}

function renderEmpty() {
  const root = $('result-content');
  clear(root);
  const empty = node('div', 'empty-state');
  empty.append(node('div', 'empty-icon', '◎'));
  empty.append(node('h3', '', '等待录入病例'));
  empty.append(node('p', '', state.mode === 'sh_drg'
    ? '填写主要诊断后点击“执行上海 DRG 分组”，这里会显示上海 DRG 2.0 细分组结果与判定路径。'
    : state.mode === 'fj_drg'
      ? '填写主要诊断后点击“执行福建 DRG 分组”，这里会显示福建 DRG 2.0 细分组结果与结算类型。'
      : state.mode === 'hb_dip'
        ? '填写主要诊断后点击“执行河北 DIP 分组”，这里会显示核心病种、基层/县域标识或综合病种兜底结果。'
        : state.mode === 'drg'
          ? '填写主要诊断后点击“执行 DRG 分组”，这里会显示 MDC → ADRG → DRG 的结果、参考权重和费用。'
          : '填写主要诊断后点击“执行 DIP 分组”，这里会显示命中的核心病种和依据。'));
  root.append(empty);
  $('trace-card').hidden = true;
}

function resetFormFields() {
  state.diagnoses = [];
  state.operations = [];
  $('form-error').hidden = true;
  $('sex').value = '女';
  $('age').value = '30';
  $('age-days').value = '';
  $('age-days-wrap').hidden = true;
  $('weight').value = '';
  $('days').value = '12';
  $('discharge-status').value = '';
  $('new-technique').checked = false;
  $('fj-eye-side').value = '单眼';
  $('fj-tomo-site').value = '非头颈部';
  $('fj-cyberknife').checked = false;
  $('fj-rad3d').checked = false;
  $('fj-combined').checked = false;
  $('diagnosis-input').value = '';
  $('operation-input').value = '';
}

function applyMode(mode) {
  const isSh = mode === 'sh_drg';
  const isFj = mode === 'fj_drg';
  const isHb = mode === 'hb_dip';
  const isLocal = isSh || isFj || isHb;
  const drg = mode === 'drg';
  state.region = isSh ? 'shanghai' : isFj ? 'fujian' : isHb ? 'hebei' : 'national';
  state.mode = mode;
  state.data = isSh ? state.shDrgData : isFj ? state.fjDrgData : isHb ? state.hbDipData : (drg ? state.drgData : state.dipData);
  if (isHb && state.hbDipData?.suggestions) state.suggestions = state.hbDipData.suggestions;
  else if (mode === 'dip' && state.dipData?.suggestions) state.suggestions = state.dipData.suggestions;

  $('region-select').value = state.region;
  $('national-mode-switch').hidden = isLocal;
  for (const value of ['dip', 'drg']) {
    const button = $(`mode-${value}`);
    button.classList.toggle('active', value === mode);
    button.setAttribute('aria-pressed', String(value === mode));
  }
  $('shanghai-fields').hidden = !isSh;
  $('fujian-fields').hidden = !isFj;

  const flowHref = isSh ? './flow.html?region=sh' : isFj ? './flow.html?region=fj' : isHb ? './flow.html?region=hb' : './flow.html';
  $('intro-flow-link').href = flowHref;
  $('explorer-flow-link').href = flowHref;

  if (isSh) {
    $('brand-rule').textContent = '当前规则：上海版 DRG 2.0';
    $('topbar-mode').textContent = '上海 DRG 2.0';
    $('intro-eyebrow').textContent = 'SHANGHAI-DRG · 2.0';
    $('intro-copy').textContent = '底层复用 chs-2.0（MDC/ADRG/CC），按上海 1,534 条细分组规则（含死亡转归、新技术、年龄）匹配。';
    $('input-mode-chip').textContent = '上海版 DRG 2.0';
    $('result-mode-chip').textContent = '上海版 DRG 2.0';
    $('run-label').textContent = '执行上海 DRG 分组';
    $('diagnosis-input').placeholder = '输入诊断编码，如 J18.900、C81.000、I63.000';
    $('operation-input').placeholder = '输入操作编码，如 00.6200x005';
    $('basic-hint').textContent = '上海 DRG 2.0 会读取性别、年龄、日龄、出生体重、死亡转归与新技术';
    $('dip-explorer').hidden = true;
    $('drg-explorer').hidden = true;
    $('sh-drg-explorer').hidden = false;
    $('fj-drg-explorer').hidden = true;
    $('hb-dip-explorer').hidden = true;
    $('rule-stats').textContent = `${state.shDrgData?.mdcCount || 0} 条 MDC 规则 · ${state.shDrgData?.adrgCount || 0} 条 ADRG 规则 · ${(state.shDrgData?.drgCount || 0).toLocaleString('zh-CN')} 条 DRG 规则`;
  } else if (isFj) {
    $('brand-rule').textContent = '当前规则：福建版 DRG 2.0';
    $('topbar-mode').textContent = '福建 DRG 2.0';
    $('intro-eyebrow').textContent = 'FUJIAN-DRG · 2.0';
    $('intro-copy').textContent = '底层复用 chs-2.0（MDC/ADRG/CC），对照《福建 DRG 2.0》839 行病组目录（含 ≤14/17 岁、眼科、放疗、靶向/免疫）。';
    $('input-mode-chip').textContent = '福建版 DRG 2.0';
    $('result-mode-chip').textContent = '福建版 DRG 2.0';
    $('run-label').textContent = '执行福建 DRG 分组';
    $('diagnosis-input').placeholder = '输入诊断编码，如 J18.900、Z51.001、Z51.801';
    $('operation-input').placeholder = '输入操作编码，如 92.2400x007、14.6x02';
    $('basic-hint').textContent = '福建 DRG 2.0 重点区分 ≤14/17 岁、眼科单双眼及放疗/靶向/免疫细分';
    $('dip-explorer').hidden = true;
    $('drg-explorer').hidden = true;
    $('sh-drg-explorer').hidden = true;
    $('fj-drg-explorer').hidden = false;
    $('hb-dip-explorer').hidden = true;
    $('rule-stats').textContent = `${state.fjDrgData?.mdcCount || 0} 条 MDC 规则 · ${state.fjDrgData?.adrgCount || 0} 条 ADRG 规则 · ${state.fjDrgData?.drgCount || 0} 行病组目录`;
  } else if (isHb) {
    $('brand-rule').textContent = '当前规则：河北版 DIP 2026';
    $('topbar-mode').textContent = '河北 DIP 2026';
    $('intro-eyebrow').textContent = 'HEBEI-DIP · 2026';
    $('intro-copy').textContent = '源自冀医保函〔2026〕87号附件 2，独立解析 10 张工作表（含 _KF 开放性骨折、县域基层与综合病种兜底）。';
    $('input-mode-chip').textContent = '河北版 DIP 2026';
    $('result-mode-chip').textContent = '河北版 DIP 2026';
    $('run-label').textContent = '执行河北 DIP 分组';
    $('diagnosis-input').placeholder = '输入 ICD-10 编码或诊断名称，如 H81.0、S82.210、I99.000';
    $('operation-input').placeholder = '输入操作编码或名称，如 79.2601';
    $('basic-hint').textContent = '河北 DIP 2026 读取主/其他诊断、操作、天龄与出生体重；DRG 暂缺规则配置表未接入';
    $('dip-explorer').hidden = true;
    $('drg-explorer').hidden = true;
    $('sh-drg-explorer').hidden = true;
    $('fj-drg-explorer').hidden = true;
    $('hb-dip-explorer').hidden = false;
    $('rule-stats').textContent = `${(state.hbDipData?.coreCount || 0).toLocaleString('zh-CN')} 个核心病种 · ${(state.hbDipData?.comprehensiveCount || 0).toLocaleString('zh-CN')} 个综合病种 · ${state.hbDipData?.grassrootsCount || 0} 个基层/县域病种`;
  } else {
    $('brand-rule').textContent = `当前规则：全国版 ${drg ? 'CHS-DRG' : 'CHS-DIP'} 3.0`;
    $('topbar-mode').textContent = drg ? 'CHS-DRG 3.0' : 'CHS-DIP 3.0';
    $('intro-eyebrow').textContent = drg ? 'CHS-DRG · 3.0' : 'CHS-DIP · 3.0';
    $('intro-copy').textContent = drg
      ? '按 MDC、ADRG、DRG 逐级匹配，查看病组、参考权重与费用。'
      : '录入主要诊断及诊疗信息，查看命中的核心病种规则与逐步判断依据。';
    $('input-mode-chip').textContent = drg ? '全国版 CHS-DRG 3.0' : '全国版 CHS-DIP 3.0';
    $('result-mode-chip').textContent = $('input-mode-chip').textContent;
    $('run-label').textContent = drg ? '执行 DRG 分组' : '执行 DIP 分组';
    $('diagnosis-input').placeholder = drg
      ? '输入 ICD 医保编码或诊断名称，如 J18.000'
      : '输入 ICD-10 编码或诊断名称，如 J18.900';
    $('operation-input').placeholder = drg
      ? '输入手术操作编码或名称，如 96.7201'
      : '输入操作编码或名称，如 33.2402';
    $('basic-hint').textContent = drg
      ? '年龄、性别、天龄和入院体重可能参与 DRG 规则判断'
      : '用于呈现完整病例；特殊规则会读取天龄与入院体重';
    $('dip-explorer').hidden = drg;
    $('drg-explorer').hidden = !drg;
    $('sh-drg-explorer').hidden = true;
    $('fj-drg-explorer').hidden = true;
    $('hb-dip-explorer').hidden = true;
    $('rule-stats').textContent = drg
      ? `${state.drgData?.mdcCount || 0} 条 MDC 规则 · ${state.drgData?.adrgCount || 0} 条 ADRG 规则 · ${state.drgData?.drgCount || 0} 条 DRG 规则`
      : `${state.dipData?.coreCount.toLocaleString('zh-CN') || 0} 条核心规则 · ${state.dipData?.grassrootsCount || 0} 条基层病种`;
  }
  $('form-error').hidden = true;
  for (const id of ['diagnosis-suggestions', 'operation-suggestions']) $(id).hidden = true;
  renderSelected('dx'); renderSelected('op'); renderEmpty();
}

async function switchMode(mode) {
  if (mode === state.mode || state.switching) return;
  const targetData = mode === 'sh_drg' ? state.shDrgData : mode === 'fj_drg' ? state.fjDrgData : mode === 'hb_dip' ? state.hbDipData : (mode === 'drg' ? state.drgData : state.dipData);
  if (!targetData) {
    showError('该分组方案的规则数据尚未加载完成。'); return;
  }
  const nextRegion = mode === 'sh_drg' ? 'shanghai' : mode === 'fj_drg' ? 'fujian' : mode === 'hb_dip' ? 'hebei' : 'national';
  const regionChanged = nextRegion !== state.region;
  const page = $('page-book');
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  state.switching = true;
  if (!reduced) {
    page.classList.add('mode-fade-out');
    await new Promise(resolve => setTimeout(resolve, 120));
  }
  if (regionChanged) resetFormFields();
  applyMode(mode);
  if (!reduced) {
    page.classList.remove('mode-fade-out');
    page.classList.add('mode-fade-in');
    await new Promise(resolve => setTimeout(resolve, 180));
    page.classList.remove('mode-fade-in');
  }
  state.switching = false;
}

async function fillExample(kind) {
  state.diagnoses = [];
  state.operations = [];
  $('sex').value = '女';
  $('age').value = '30';
  $('weight').value = '';
  $('days').value = '12';
  $('age-days-wrap').hidden = true;
  $('discharge-status').value = '';
  $('new-technique').checked = false;
  $('fj-eye-side').value = '单眼';
  $('fj-tomo-site').value = '非头颈部';
  $('fj-cyberknife').checked = false;
  $('fj-rad3d').checked = false;
  $('fj-combined').checked = false;
  if (kind === 'fj-peds') {
    $('sex').value = '男';
    $('age').value = '8';
    state.diagnoses.push({ code: 'J18.900', name: '肺炎' }, { code: 'N17.900', name: '急性肾衰竭', ccType: 'MCC' });
  }
  if (kind === 'fj-tomo') {
    $('sex').value = '男';
    $('age').value = '50';
    $('fj-tomo-site').value = '头颈部';
    state.diagnoses.push({ code: 'Z51.001', name: '恶性肿瘤放射治疗' });
    state.operations.push({ code: '92.2400X007', name: '螺旋断层放射治疗[TOMO]' });
  }
  if (kind === 'fj-targeted') {
    $('sex').value = '女';
    $('age').value = '58';
    state.diagnoses.push({ code: 'Z51.801', name: '恶性肿瘤靶向治疗' }, { code: 'N17.900', name: '急性肾衰竭', ccType: 'MCC' });
    state.operations.push({ code: '99.2800X006', name: '分子靶向治疗' }, { code: '99.2800X005', name: '静脉注射抗肿瘤免疫制剂治疗' });
  }
  if (kind === 'sh-age65') {
    $('sex').value = '男';
    $('age').value = '70';
    state.diagnoses.push({ code: 'J18.900', name: '肺炎' });
  }
  if (kind === 'sh-death') {
    $('sex').value = '男';
    $('age').value = '45';
    $('discharge-status').value = '死亡';
    state.diagnoses.push({ code: 'C81.000', name: '结节性淋巴细胞为主型霍奇金淋巴瘤' });
  }
  if (kind === 'sh-newtech') {
    $('sex').value = '女';
    $('age').value = '55';
    $('new-technique').checked = true;
    state.diagnoses.push({ code: 'I63.000', name: '脑梗死' });
    state.operations.push({ code: '00.6200X005', name: '经皮大脑中动脉球囊扩张成形术' });
  }
  if (kind === 'hb-county') {
    state.diagnoses.push({ code: 'H81.0', name: '梅尼埃[美尼尔]病' });
  }
  if (kind === 'hb-kf') {
    state.diagnoses.push({ code: 'S82.210', name: '开放性胫骨骨干骨折' });
    state.operations.push({ code: '79.2601', name: '胫骨骨折切开复位术' });
  }
  if (kind === 'hb-cp') {
    state.diagnoses.push({ code: 'I99.000', name: '循环系统疾病（章节兜底示例）' });
  }
  if (kind === 'conservative') state.diagnoses.push({ code: 'J18.900', name: '肺炎' });
  if (kind === 'procedure') {
    state.diagnoses.push({ code: 'J18.900', name: '肺炎' });
    state.operations.push({ code: '33.2402', name: '超声内镜下支气管穿刺活组织检查术' });
  }
  if (kind === 'tumor') {
    state.diagnoses.push({ code: 'Z51.101', name: '肿瘤化学治疗' }, { code: 'C34.901', name: '支气管恶性肿瘤' });
    state.operations.push({ code: '99.2503', name: '静脉注射化疗药物' }, { code: '99.2800X005', name: '静脉注射抗肿瘤免疫制剂治疗' });
  }
  if (kind.startsWith('drg-')) {
    $('sex').value = '男';
    $('days').value = '15';
    state.diagnoses.push({ code: 'J18.000', name: '支气管肺炎' });
    if (kind === 'drg-mcc') {
      state.diagnoses.push({ code: 'N39.000', name: '泌尿道感染', ccType: 'CC' },
        { code: 'N17.900', name: '急性肾衰竭', ccType: 'MCC' });
    }
    if (kind === 'drg-operation') {
      state.operations.push({ code: '96.7201', name: '呼吸机治疗[大于等于96小时]' },
        { code: '33.2400X001', name: '支气管镜下支气管活检' });
    }
  }
  renderSelected('dx'); renderSelected('op');
  await runGrouping();
  $('result-title').scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' });
}

function initActions() {
  setupSearch('dx'); setupSearch('op');
  $('add-diagnosis').onclick = () => addCode('dx');
  $('add-operation').onclick = () => addCode('op');
  $('run-button').onclick = runGrouping;
  $('region-select').addEventListener('change', event => {
    const val = event.target.value;
    switchMode(val === 'shanghai' ? 'sh_drg' : val === 'fujian' ? 'fj_drg' : val === 'hebei' ? 'hb_dip' : 'dip');
  });
  $('mode-dip').onclick = () => switchMode('dip');
  $('mode-drg').onclick = () => switchMode('drg');
  $('clear-button').onclick = () => {
    resetFormFields();
    renderSelected('dx'); renderSelected('op');
    renderEmpty();
  };
  $('age').addEventListener('input', () => { $('age-days-wrap').hidden = $('age').value !== '0'; });
  document.querySelectorAll('[data-example]').forEach(button => button.addEventListener('click', () => fillExample(button.dataset.example)));
}

async function init() {
  initActions();
  try {
    const response = await fetch('./api/catalog');
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    state.dipData = await response.json();
    state.data = state.dipData;
    state.suggestions = state.dipData.suggestions;
    applyMode('dip');
  } catch (error) {
    $('rule-stats').textContent = '规则加载失败';
    showError(`无法连接 Python 分组服务：${error.message}。请在项目目录的终端运行 python server.py。`);
  }
  try {
    const response = await fetch('./api/catalog?mode=drg');
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    state.drgData = await response.json();
  } catch (error) {
    showError(`DRG 规则加载失败：${error.message}`);
  }
  try {
    const response = await fetch('./api/catalog?mode=sh_drg');
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    state.shDrgData = await response.json();
  } catch (error) {
    showError(`上海 DRG 规则加载失败：${error.message}`);
  }
  try {
    const response = await fetch('./api/catalog?mode=fj_drg');
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    state.fjDrgData = await response.json();
  } catch (error) {
    showError(`福建 DRG 规则加载失败：${error.message}`);
  }
  try {
    const response = await fetch('./api/catalog?mode=hb_dip');
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    state.hbDipData = await response.json();
  } catch (error) {
    showError(`河北 DIP 规则加载失败：${error.message}`);
  }
}

init();
