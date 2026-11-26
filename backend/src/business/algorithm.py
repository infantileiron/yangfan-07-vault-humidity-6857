"""Rank the next shift's room humidity forecasts for manual staffing."""

from .rolling_backtest import bounded_predict, evaluate, fit_ridge
from .shift_series import TIME_FORMAT, build_series


def analyze(rows: list[dict], parameter: float) -> dict:
    if not 40 <= parameter <= 80:
        raise ValueError("湿度排班阈值应在 40% 至 80% 之间。")
    dataset = build_series(rows)
    scores = evaluate(dataset)
    model_mae = scores["model_mae"]
    baseline_mae = scores["baseline_mae"]
    use_ridge = model_mae < baseline_mae

    next_shift, skipped_forecast = dataset.next_shift_inputs()
    if not next_shift:
        raise ValueError("没有库房具备完整的滞后特征，请在晚到读数补齐后再跑。")

    if use_ridge:
        history = dataset.training_examples(dataset.cutoff)
        projections = bounded_predict(fit_ridge(history), next_shift)
        method = "滞后岭回归"
    else:
        projections = [item.current.inside_rh for item in next_shift]
        method = "沿用最新读数基线"

    result_rows = []
    for item, projection in zip(next_shift, projections):
        current = item.current
        expected = round(float(projection), 2)
        gap = round(expected - parameter, 2)
        disposition = "优先除湿巡查" if gap >= 0 else "常规巡查"
        result_rows.append({
            "sample_id": current.sample_id,
            "room": current.room,
            "shift_at": item.target_at.strftime(TIME_FORMAT),
            "now_rh": current.inside_rh,
            "forecast_rh": expected,
            "threshold_gap": gap,
            "disposition": disposition,
        })
    result_rows.sort(key=lambda row: (-row["forecast_rh"], row["room"]))
    urgent = sum(row["threshold_gap"] >= 0 for row in result_rows)

    skipped = [item.as_row() for item in skipped_forecast]
    batch = {
        "received_cutoff": dataset.cutoff.strftime(TIME_FORMAT),
        "row_count": dataset.row_count,
        "late_rows": dataset.late_count,
        "correction_rows": dataset.correction_count,
        "skipped_rooms": len(skipped),
        "backtest_skipped_cases": scores["skipped_cases"],
        "late_target_cases": scores["late_targets"],
        "corrected_target_cases": scores["corrected_targets"],
    }

    return {
        "summary": (
            f"滚动回测选用{method}。{len(result_rows)} 个可预测库房中有 {urgent} 个"
            f"达到下一班湿度巡查阈值；数据截止收到 {batch['received_cutoff']}，"
            f"晚到 {batch['late_rows']} 条、更正 {batch['correction_rows']} 条。"
        ),
        "batch": batch,
        "metrics": [
            {"label": "滞后岭回归 MAE（百分点）", "value": round(model_mae, 3)},
            {"label": "最新读数基线 MAE（百分点）", "value": round(baseline_mae, 3)},
            {"label": "共同评分库房班次", "value": scores["cases"]},
            {"label": "回测班段", "value": scores["folds"]},
            {"label": "缺特征跳过班次", "value": scores["skipped_cases"]},
            {"label": "晚到目标实测", "value": scores["late_targets"]},
            {"label": "优先巡查库房", "value": urgent},
        ],
        "rows": result_rows,
        "skipped": skipped,
        "notes": [
            "每个留出班次以发报时点冻结已知读数：发报刊头为交班端点后 30 分钟，窗口内收到的读数才算当班已知；缺特征的库房班次直接跳过，不做前值补齐。",
            "训练只纳入目标实测在发报时已收到的样本；目标实测取目标交班端点八小时后（下一班发报刊头截止时）的已收版本，晚到或更正按收到时间取版本。",
            "岭回归与最新读数基线在完全相同的留出库房班次上计算 MAE，并列时使用基线。",
            "补录或更正以新数据版本进入，重算只生成新计算单，已签发计划不会被覆盖；本页批次信息标明所用读数的收到截止时间。",
            "结果用于班长安排驻点巡查。实际设备操作由库房人员核查在场数据后决定。",
        ],
    }
