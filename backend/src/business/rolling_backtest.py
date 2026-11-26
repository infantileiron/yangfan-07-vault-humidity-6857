"""Expanding-origin backtest with point-in-time visibility.

Each fold starts at a publication (issue) time. Ridge coefficients only fit
room/shifts whose target actual had already been received by then. Validation
walks the fold's issue shifts one by one; a room/shift is skipped when its
lagged readings have not arrived at issue time. Ridge and the persistence
baseline are scored on exactly the same validation cases, using the target
version visible eight hours after the target handoff.
"""

import numpy as np
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .shift_series import DatasetSeries, Example, ShiftInputs, ON_TIME_GRACE, SHIFT


def fit_ridge(examples: list[Example]):
    model = make_pipeline(StandardScaler(), Ridge(alpha=2.0))
    model.fit([example.inputs.features for example in examples],
              [example.actual_rh for example in examples])
    return model


def bounded_predict(model, inputs: list[ShiftInputs]) -> np.ndarray:
    return np.clip(model.predict([item.features for item in inputs]), 0, 100)


def evaluate(dataset: DatasetSeries) -> dict:
    grid = dataset.grid()
    # Fold boundaries come from the full shift grid; each fold only scores
    # issue shifts whose 16h scoring horizon has elapsed by the dataset
    # cutoff, and whose training target was already received at issue time.
    if len(grid) < 18:
        raise ValueError("滚动回测至少需要 18 个班次端点，请提交更多连续读数。")
    cutoff_index = max(8, len(grid) // 2)
    boundary_indexes = list(range(cutoff_index, len(grid), 3))
    if len(boundary_indexes) < 3:
        raise ValueError("滚动回测至少需要三段留出班次，请提交更多连续读数。")

    model_errors: list[float] = []
    persistence_errors: list[float] = []
    scored_folds = 0
    skipped_cases = 0
    late_targets = 0
    corrected_targets = 0

    for fold, start_index in enumerate(boundary_indexes):
        start = grid[start_index]
        end_index = boundary_indexes[fold + 1] if fold + 1 < len(boundary_indexes) else None
        end = grid[end_index] if end_index is not None else None
        train = dataset.training_examples(start)
        if len(train) < 8:
            continue
        model = fit_ridge(train)

        issue_times = [
            endpoint for endpoint in grid[start_index:end_index]
            if endpoint + SHIFT * 2 + ON_TIME_GRACE <= dataset.cutoff
        ]
        fold_cases = 0
        for issue_at in issue_times:
            examples, skipped = dataset.issue_examples(issue_at)
            skipped_cases += len(skipped)
            if not examples:
                continue
            forecasts = bounded_predict(model, [example.inputs for example in examples])
            for example, forecast in zip(examples, forecasts):
                model_errors.append(abs(example.actual_rh - float(forecast)))
                persistence_errors.append(
                    abs(example.actual_rh - example.inputs.current.inside_rh)
                )
                target_at = example.inputs.target_at
                late_targets += example.target_received_at > target_at + ON_TIME_GRACE
                corrected_targets += example.target_corrected
                fold_cases += 1
        if fold_cases:
            scored_folds += 1

    if scored_folds < 3 or not model_errors:
        raise ValueError("可评分的留出班次不足，请在晚到读数补齐后再跑。")

    return {
        "model_mae": float(np.mean(model_errors)),
        "baseline_mae": float(np.mean(persistence_errors)),
        "cases": len(model_errors),
        "folds": scored_folds,
        "skipped_cases": skipped_cases,
        "late_targets": late_targets,
        "corrected_targets": corrected_targets,
    }
