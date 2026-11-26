import { api } from '../api/workspace.js';
import { table } from '../components/common/table.js';
import { empty, exportButton, heading } from '../components/common/heading.js';
import { bindForm, notice } from '../hooks/forms.js';
import { datasetKinds } from '../constants/enums.js';
import { navigate } from '../router/routes.js';
import { columnNames } from '../types/profile.js';
import { escapeHtml as e } from '../utils/format.js';

export async function datasetsPage(profile, account, id) {
  const items = await api.datasets();
  const active = items.find(item => item.id === id) || items[0];
  const detail = active && await api.dataset(active.id);
  const versionSelector = items.map(item => {
    const kind = datasetKinds[item.kind] || item.kind;
    return `<a class="version ${active?.id === item.id ? 'current' : ''}" href="#datasets/${item.id}">
      <strong>${e(item.name)}</strong>
      <span>${e(kind)} · ${item.count} 行 · ${e(item.checksum.slice(0, 8))}</span></a>`;
  }).join('');
  const supplementOptions = items
    .filter(item => item.id !== active?.id)
    .map(item => `<option value="${e(item.id)}">${e(item.name)}（${e(item.checksum.slice(0, 8))}）</option>`)
    .join('');
  const intake = account.role === 'analyst' ? `<details class="intake" ${items.length ? '' : 'open'}>
    <summary>导入 / 补录 CSV</summary>
    <form id="import-form">
      <label>版本名称<input name="name" maxlength="100" required></label>
      ${items.length ? `<label class="checkline">
        <input type="checkbox" name="is_supplement"> 晚到记录或更正（合并到既有版本，保留收到时间与原读数）
      </label>
      <label>被补录的既有版本<select name="supersedes_id" disabled>${supplementOptions ||
        '<option value="">暂无其他版本</option>'}</select></label>` : ''}
      <label>选取 CSV 文件<input name="file" type="file" accept=".csv,text/csv" required></label>
      <p class="muted">表头字段按此顺序排列，收到时间与原读数为可选列，旧六列表仍可导入</p>
      <code class="header-example">${e(columnNames(profile.columns))}</code>
      <div class="form-error" data-error role="alert"></div><button type="submit">保存版本</button>
    </form></details>` : '';

  const lineage = detail?.supersedes_id ?
    `<p class="muted">补录自版本 <a href="#datasets/${e(detail.supersedes_id)}">${e(detail.supersedes_id.slice(0, 8))}</a>，合并保留全部收到时间与原读数。</p>` : '';
  const recompute = account.role === 'analyst' && detail?.kind === 'supplement' ?
    `<button type="button" class="button" id="recompute-btn">重算待签计划</button>` : '';

  return {
    html: heading(profile.labels.datasets, profile.upstream,
      detail ? exportButton('/datasets/' + detail.id + '/csv', 'input.csv', '下载原始数据') : '') +
      `<div class="board"><aside class="side"><h2>数据版本</h2>${versionSelector || '<p>尚无数据</p>'}${intake}</aside>
      <section class="work">${detail ? `<div class="work-head"><div><h2>${e(detail.name)}</h2>
      <p class="muted">共 ${detail.count} 行 · 预览前 ${Math.min(detail.count, 18)} 行 ·
        ${e(datasetKinds[detail.kind] || detail.kind)}</p></div>
      ${recompute}</div>${lineage}
      ${table(profile.columns, detail.rows.slice(0, 18))}` :
      empty('还没有可读样本', '分析员可上传符合字段要求的 CSV 文件。')}

      <details class="details"><summary>采集口径</summary><p>${e(profile.workflow)}</p>
      <ul>${profile.pain_points.map(point => `<li>${e(point)}</li>`).join('')}</ul></details></section></div>`,
    mount(root, refresh) {
      const form = root.querySelector('#import-form');
      if (form) {
        const toggle = form.querySelector('[name=is_supplement]');
        const select = form.querySelector('[name=supersedes_id]');
        if (toggle) toggle.onchange = () => { select.disabled = !toggle.checked; };
      }
      bindForm(root, 'import-form', async data => {
        const file = data.get('file');
        if (!file || file.size > 4_000_000) throw new Error('请选择不超过 4 MB 的 CSV 文件。');
        const isSupplement = data.get('is_supplement') === 'on';
        const supersedesId = isSupplement ? data.get('supersedes_id') : null;
        if (isSupplement && !supersedesId) throw new Error('请选择被补录的既有版本。');
        const saved = await api.upload({
          name: data.get('name'), csv: await file.text(),
          supersedes_id: supersedesId,
        });
        notice(saved.created
          ? (isSupplement ? '已合并补录，生成新版本，旧版本保持不变。' : '已保存新版本。')
          : '数据内容已存在，已打开原版本。');
        if (id === saved.id) refresh();
        else navigate('datasets', saved.id);
      });
      const recomputeBtn = root.querySelector('#recompute-btn');
      if (recomputeBtn) recomputeBtn.onclick = async () => {
        recomputeBtn.disabled = true;
        try {
          const outcome = await api.recompute(detail.id);
          notice(`已重算 ${outcome.recomputed.length} 个待签计划，已签发 ${outcome.signed_untouched} 个保持不变。`);
          navigate('runs');
        } catch (error) {
          notice(error.message, 'error');
          recomputeBtn.disabled = false;
        }
      };
    },
  };
}
