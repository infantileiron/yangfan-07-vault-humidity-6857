"""Pure selection rule for post-supplement recomputation.

Kept free of framework/storage imports so the rule can be checked in isolation.
"""


def select_recompute_targets(runs, reviewed_ids, strict_ancestor_ids):
    """Return the runs that must be re-queued after a supplement import.

    Only original (never-recomputed) unsigned runs built on a strictly older
    ancestor dataset qualify. Signed plans and runs already based on the new
    batch are left untouched, so a slow old computation can never replace a
    newer plan: every recompute is itself a separate, immutable run.
    """
    targets = []
    for run in runs:
        if run.recompute_of_id is not None:
            continue
        if run.dataset_id not in strict_ancestor_ids:
            continue
        if run.id in reviewed_ids:
            continue
        targets.append(run)
    return targets
