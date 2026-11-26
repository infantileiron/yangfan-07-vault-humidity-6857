import { escapeHtml as e } from '../utils/format.js';

/**
 * Explain which reading batch a run used: receipt cutoff, late and corrected
 * rows, and the room/shifts skipped because features were still missing.
 */
export function batchPanel(result) {
  const batch = result?.batch;
  if (!batch) return '';
  const skippedRows = Array.isArray(result.skipped) ? result.skipped : [];
  return `<section class="batch" aria-label="读数批次">
    <h3>本单使用的读数批次</h3>
    <dl class="meta batch-meta">
      <dt>收到截止时间</dt><dd>${e(batch.received_cutoff)}</dd>
      <dt>读数条数</dt><dd>${e(batch.row_count)}</dd>
      <dt>晚到读数</dt><dd>${e(batch.late_rows)} 条</dd>
      <dt>更正读数</dt><dd>${e(batch.correction_rows)} 条</dd>
      <dt>预测跳过库房</dt><dd>${e(batch.skipped_rooms)} 个</dd>
      <dt>回测跳过班次</dt><dd>${e(batch.backtest_skipped_cases)} 个库房班次</dd>
      <dt>晚到目标实测</dt><dd>${e(batch.late_target_cases)} 个</dd>
    </dl>
    ${skippedRows.length ? `<details class="details" open><summary>跳过的库房班次（${skippedRows.length}）</summary>
      <div class="table-scroll" tabindex="0"><table>
        <thead><tr><th scope="col">库房</th><th scope="col">交班端点</th><th scope="col">原因</th></tr></thead>
        <tbody>${skippedRows.map(row => `<tr><td>${e(row.room)}</td>
          <td>${e(row.shift_at ?? '—')}</td><td>${e(row.reason)}</td></tr>`).join('')}</tbody>
      </table></div></details>` : ''}
    <p class="muted">特征只取各发报时点前已收到的读数，缺特征的库房班次跳过，不做前值补齐；
      实测以目标交班八小时后的已收版本为准。</p>
  </section>`;
}
