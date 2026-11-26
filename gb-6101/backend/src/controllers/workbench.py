from redis.exceptions import RedisError
from src.config.resources import cache, engine
from src.services import cases, merges, runs, reviews


def new_case(data, user):
    with engine.begin() as db:
        return cases.create(db, data, user["username"])


def new_run(case_id, data, user):
    with engine.begin() as db:
        run = runs.enqueue(db, case_id, data.parameter, user["username"])
    try:
        cache.lpush("workbench:wake", str(run["id"]))
        cache.ltrim("workbench:wake", 0, 99)
    except RedisError:
        # The database holds the durable queue. The worker also polls it.
        pass
    return run


def new_review(run_id, data, user):
    with engine.begin() as db:
        return reviews.sign(db, run_id, data, user["username"])


def open_merge(case_id, data, user):
    with engine.begin() as db:
        return merges.create(db, case_id, data, user["username"])


def decide_merge(merge_id, data, user):
    with engine.begin() as db:
        return merges.decide(db, merge_id, data, user["username"])


def rebase_merge(merge_id, user):
    with engine.begin() as db:
        return merges.rebase(db, merge_id, user["username"])


def apply_merge(merge_id, user):
    with engine.begin() as db:
        return merges.apply(db, merge_id, user["username"])


def cancel_merge(merge_id, user):
    with engine.begin() as db:
        return merges.cancel(db, merge_id, user["username"])
