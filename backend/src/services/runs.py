import logging

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import select

from src.business.profile import PROFILE
from src.business.recompute import select_recompute_targets
from src.config.settings import Session, redis
from src.models.dataset import Dataset
from src.models.run import Run
from src.schemas.resources import run_view
from src.services import datasets
from src.services.audit import record

WAKE_KEY = "workbench:wake"
logger = logging.getLogger(__name__)


def require(db, run_id):
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "计算单不存在。")
    return run


def list_runs():
    with Session() as db:
        return [run_view(run) for run in db.scalars(select(Run).order_by(Run.created_at.desc(), Run.id.desc()))]


def _wake(run_id):
    try:
        with redis.pipeline() as commands:
            commands.lpush(WAKE_KEY, run_id)
            commands.ltrim(WAKE_KEY, 0, 99)
            commands.execute()
    except RedisError:
        logger.warning("Redis wake signal failed for %s. Worker will poll the database.", run_id)


def _create_run(db, dataset_id, label, parameter, actor, recompute_of_id=None):
    run = Run(
        dataset_id=dataset_id, label=label, parameter=parameter, actor=actor,
        recompute_of_id=recompute_of_id,
    )
    db.add(run)
    db.flush()
    record(db, actor, "run_queued" if recompute_of_id is None else "run_recomputed", run.id)
    return run


def submit(body, actor):
    control = PROFILE["parameter"]
    if not control["min"] <= body.parameter <= control["max"]:
        raise HTTPException(422, f"「{control['label']}」超出允许范围。")
    with Session.begin() as db:
        datasets.require(db, body.dataset_id)
        run = _create_run(db, body.dataset_id, body.label, body.parameter, actor)
        response = run_view(run)
    _wake(response["id"])
    return response


def recompute_pending(dataset_id, actor):
    """Re-queue every unsigned plan built on an ancestor of this dataset.

    Signed plans are frozen and excluded. Each recompute is a brand new run
    referencing the old one; a slow old run can never replace a newer plan
    because runs are immutable and results never overwrite each other.
    """
    with Session.begin() as db:
        from src.models.review import Review
        latest = datasets.require(db, dataset_id)
        strict_ancestor_ids = set()
        cursor = latest.supersedes_id
        while cursor:
            strict_ancestor_ids.add(cursor)
            parent = db.get(Dataset, cursor)
            cursor = parent.supersedes_id if parent else None
        if not strict_ancestor_ids:
            raise HTTPException(422, "该版本不是补录版本，没有需要重算的旧计划。")

        candidates = db.scalars(
            select(Run).where(Run.dataset_id.in_(strict_ancestor_ids))
            .order_by(Run.created_at, Run.id)
        ).all()
        reviewed = set(db.scalars(select(Review.run_id)).all())
        targets = select_recompute_targets(candidates, reviewed, strict_ancestor_ids)
        if not targets:
            raise HTTPException(409, "没有待签发的计划需要重算；已签发计划保持不变。")
        queued = []
        for old in targets:
            run = _create_run(
                db, latest.id, f"{old.label}（补录重算）", old.parameter, actor,
                recompute_of_id=old.id,
            )
            queued.append(run_view(run))
        signed_untouched = sum(
            1 for run in candidates
            if run.recompute_of_id is None and run.id in reviewed
        )
    for run in queued:
        _wake(run["id"])
    return {
        "dataset_id": latest.id,
        "recomputed": queued,
        "signed_untouched": signed_untouched,
    }
