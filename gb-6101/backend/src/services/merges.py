from time import time
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import delete, func, insert, select, update

from src.domain import merge as merge_engine
from src.domain.inputs import validate as validate_payload
from src.models.cases import cases
from src.models.merges import merge_decisions, merge_sessions
from src.utils.serial import canonical_json
from . import audit
from . import cases as case_service

SUMMARY_COLUMNS = [
    column for column in merge_sessions.c if column.name not in ("base_payload", "intents", "plan")
]


def _labels(left_title, right_title):
    return {"left": f"甲组（{left_title}）", "right": f"乙组（{right_title}）"}


def _row(db, session_id, *, lock=False):
    statement = select(merge_sessions).where(merge_sessions.c.id == session_id)
    if lock:
        statement = statement.with_for_update()
    row = db.execute(statement).mappings().first()
    if row is None:
        raise HTTPException(404, "合入批次不存在")
    return dict(row)


def _decisions(db, session_id):
    rows = db.execute(
        select(merge_decisions).where(merge_decisions.c.session_id == session_id)
    ).mappings()
    return {row["conflict_key"]: row["choice"] for row in rows}


def _live_payload(db, case_id):
    return db.execute(select(cases.c.payload).where(cases.c.id == case_id)).scalar_one()


def _stale(db, session):
    return canonical_json(_live_payload(db, session["case_id"])) != canonical_json(session["base_payload"])


def _detail(db, session, *, stale=None):
    decisions = _decisions(db, session["id"])
    if stale is None:
        stale = session["status"] == "open" and _stale(db, session)
    return {
        "id": session["id"],
        "code": session["code"],
        "case_id": session["case_id"],
        "status": session["status"],
        "left_case_id": session["left_case_id"],
        "right_case_id": session["right_case_id"],
        "left_title": session["left_title"],
        "right_title": session["right_title"],
        "conflict_total": session["conflict_total"],
        "decided": len(decisions),
        "plan": session["plan"],
        "decisions": decisions,
        "stale": _stale(db, session) if stale is None else stale,
        "created_by": session["created_by"],
        "created_at": session["created_at"],
        "applied_at": session["applied_at"],
    }


def get(db, session_id):
    return _detail(db, _row(db, session_id))


def list_for_case(db, case_id):
    decided = (
        select(func.count())
        .where(merge_decisions.c.session_id == merge_sessions.c.id)
        .correlate(merge_sessions)
        .scalar_subquery()
        .label("decided")
    )
    statement = (
        select(*SUMMARY_COLUMNS, decided)
        .where(merge_sessions.c.case_id == case_id)
        .order_by(merge_sessions.c.id.desc())
        .limit(50)
    )
    return [dict(row) for row in db.execute(statement).mappings()]


def create(db, case_id, data, actor):
    if data.left_case_id == data.right_case_id:
        raise HTTPException(422, "两份改动稿须来自不同的资料")
    target = case_service.get(db, case_id)
    left = case_service.get(db, data.left_case_id)
    right = case_service.get(db, data.right_case_id)
    base = target["payload"]
    labels = _labels(left["title"], right["title"])
    intents = {
        "left": merge_engine.extract_intents(base, left["payload"]),
        "right": merge_engine.extract_intents(base, right["payload"]),
    }
    plan = merge_engine.build_plan(base, intents, labels)
    if not plan["auto"] and not plan["conflicts"]:
        raise HTTPException(422, "两份改动稿与现用资料一致，没有需要合入的内容")
    change = db.execute(insert(merge_sessions).values(
        code=f"MERGE-{uuid4().hex[:12].upper()}",
        case_id=case_id,
        status="open",
        left_case_id=left["id"],
        right_case_id=right["id"],
        left_title=left["title"],
        right_title=right["title"],
        base_payload=base,
        intents=intents,
        plan=plan,
        conflict_total=len(plan["conflicts"]),
        created_by=actor,
        created_at=int(time()),
    ))
    session_id = change.inserted_primary_key[0]
    audit.record(db, "open_merge", actor, "merge", session_id)
    return _detail(db, _row(db, session_id), stale=False)


def decide(db, session_id, data, actor):
    session = _row(db, session_id, lock=True)
    if session["status"] != "open":
        raise HTTPException(409, "合入批次已结束，不能再核定")
    if _stale(db, session):
        raise HTTPException(409, "核对期间现用资料已有改动，请先同步核对基准")
    conflict = next((item for item in session["plan"]["conflicts"] if item["key"] == data.conflict_key), None)
    if conflict is None:
        raise HTTPException(404, "该冲突不在当前合入方案中")
    if data.choice not in [option["id"] for option in conflict["options"]]:
        raise HTTPException(422, "核定选项不在可选范围")
    exists = db.execute(select(merge_decisions).where(
        merge_decisions.c.session_id == session_id,
        merge_decisions.c.conflict_key == data.conflict_key,
    )).first()
    if exists:
        db.execute(update(merge_decisions).where(
            merge_decisions.c.session_id == session_id,
            merge_decisions.c.conflict_key == data.conflict_key,
        ).values(choice=data.choice, actor=actor, created_at=int(time())))
    else:
        db.execute(insert(merge_decisions).values(
            session_id=session_id, conflict_key=data.conflict_key,
            choice=data.choice, actor=actor, created_at=int(time()),
        ))
    audit.record(db, "decide_merge", actor, "merge", session_id)
    return _detail(db, _row(db, session_id), stale=False)


def rebase(db, session_id, actor):
    session = _row(db, session_id, lock=True)
    if session["status"] != "open":
        raise HTTPException(409, "合入批次已结束，不能再同步")
    live = _live_payload(db, session["case_id"])
    if canonical_json(live) == canonical_json(session["base_payload"]):
        return _detail(db, session, stale=False)
    new_plan = merge_engine.build_plan(live, session["intents"], session["plan"]["labels"])
    changed = merge_engine.changed_keys(session["base_payload"], live)
    keep, _dropped = merge_engine.decision_survivors(session["plan"], new_plan, changed)
    db.execute(delete(merge_decisions).where(
        merge_decisions.c.session_id == session_id,
        merge_decisions.c.conflict_key.notin_(keep),
    ))
    db.execute(update(merge_sessions).where(merge_sessions.c.id == session_id).values(
        base_payload=live,
        plan=new_plan,
        conflict_total=len(new_plan["conflicts"]),
    ))
    audit.record(db, "rebase_merge", actor, "merge", session_id)
    return _detail(db, _row(db, session_id), stale=False)


def apply(db, session_id, actor):
    session = _row(db, session_id, lock=True)
    if session["status"] != "open":
        raise HTTPException(409, "合入批次已结束")
    case = db.execute(
        select(cases).where(cases.c.id == session["case_id"]).with_for_update()
    ).mappings().first()
    if canonical_json(case["payload"]) != canonical_json(session["base_payload"]):
        raise HTTPException(409, "核对期间现用资料已有改动，请先同步核对基准")
    decisions = _decisions(db, session_id)
    pending = [item for item in session["plan"]["conflicts"] if item["key"] not in decisions]
    if pending:
        raise HTTPException(409, f"还有 {len(pending)} 处冲突未核定，核完才能一次性切换生效资料")
    final = merge_engine.assemble(session["base_payload"], session["plan"], decisions)
    try:
        validate_payload(final)
    except ValueError as exc:
        raise HTTPException(422, f"合入结果未通过资料校验：{exc}") from exc
    db.execute(update(cases).where(cases.c.id == session["case_id"]).values(payload=final))
    db.execute(update(merge_sessions).where(merge_sessions.c.id == session_id).values(
        status="applied", applied_at=int(time()),
    ))
    audit.record(db, "apply_merge", actor, "merge", session_id)
    return _detail(db, _row(db, session_id), stale=False)


def cancel(db, session_id, actor):
    session = _row(db, session_id, lock=True)
    if session["status"] != "open":
        raise HTTPException(409, "合入批次已结束")
    db.execute(update(merge_sessions).where(merge_sessions.c.id == session_id).values(status="cancelled"))
    audit.record(db, "cancel_merge", actor, "merge", session_id)
    return _detail(db, _row(db, session_id), stale=False)
