const flowBook = document.getElementById('flow-book');
const initialParams = new URLSearchParams(window.location.search);
const initRegion = initialParams.get('region');
let activeFlow = initRegion === 'sh' ? 'sh_drg' : initRegion === 'fj' ? 'fj_drg' : initRegion === 'hb' ? 'hb_dip' : 'dip';
let lastNationalFlow = 'dip';
let turning = false;

function showFlow(mode) {
  activeFlow = mode;
  const isSh = mode === 'sh_drg';
  const isFj = mode === 'fj_drg';
  const isHb = mode === 'hb_dip';
  const isLocal = isSh || isFj || isHb;
  if (!isLocal) lastNationalFlow = mode;
  document.getElementById('dip-flow').hidden = mode !== 'dip';
  document.getElementById('drg-flow').hidden = mode !== 'drg';
  document.getElementById('sh-drg-flow').hidden = !isSh;
  document.getElementById('fj-drg-flow').hidden = !isFj;
  document.getElementById('hb-dip-flow').hidden = !isHb;
  document.getElementById('flow-national-switch').hidden = isLocal;
  document.getElementById('three-way-diff').hidden = mode === 'dip' || isHb;
  document.getElementById('flow-brand-rule').textContent =
    isSh ? '当前流程：上海 DRG 2.0' : isFj ? '当前流程：福建 DRG 2.0' : isHb ? '当前流程：河北 DIP 2026' : `当前流程：${mode === 'drg' ? 'CHS-DRG' : 'CHS-DIP'} 3.0`;
  document.getElementById('flow-region-select').value = isSh ? 'shanghai' : isFj ? 'fujian' : isHb ? 'hebei' : 'national';
  for (const value of ['dip', 'drg']) {
    const button = document.getElementById(`flow-mode-${value}`);
    button.classList.toggle('active', value === mode);
    button.setAttribute('aria-pressed', String(value === mode));
  }
}

async function turnFlow(mode) {
  if (turning || mode === activeFlow) return;
  turning = true;
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (!reduced) {
    flowBook.classList.add('page-turn-out');
    await new Promise(resolve => setTimeout(resolve, 220));
  }
  showFlow(mode);
  if (!reduced) {
    flowBook.classList.remove('page-turn-out');
    flowBook.classList.add('page-turn-in');
    await new Promise(resolve => setTimeout(resolve, 380));
    flowBook.classList.remove('page-turn-in');
  }
  turning = false;
  window.scrollTo({ top: 0, behavior: reduced ? 'auto' : 'smooth' });
}

document.getElementById('flow-region-select').addEventListener('change', event => {
  const val = event.target.value;
  turnFlow(val === 'shanghai' ? 'sh_drg' : val === 'fujian' ? 'fj_drg' : val === 'hebei' ? 'hb_dip' : lastNationalFlow);
});
document.getElementById('flow-mode-dip').addEventListener('click', () => turnFlow('dip'));
document.getElementById('flow-mode-drg').addEventListener('click', () => turnFlow('drg'));
showFlow(activeFlow);
