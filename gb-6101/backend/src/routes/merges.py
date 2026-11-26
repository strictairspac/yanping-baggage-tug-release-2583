from fastapi import APIRouter, Depends

from src.config.resources import engine
from src.controllers import workbench
from src.controllers.access import identity, merge_member, operator, reviewer
from src.schemas.merges import DecisionInput, MergeDetail, MergeEntry, MergeInput
from src.services import merges

case_router = APIRouter(prefix="/cases", tags=["Merge"])
router = APIRouter(prefix="/merges", tags=["Merge"])


@case_router.post("/{case_id}/merges", response_model=MergeDetail, status_code=201)
def open_merge(case_id: int, form: MergeInput, user=Depends(operator)):
    return workbench.open_merge(case_id, form, user)


@case_router.get("/{case_id}/merges", response_model=list[MergeEntry], dependencies=[Depends(identity)])
def list_merges(case_id: int):
    with engine.connect() as db:
        return merges.list_for_case(db, case_id)


@router.get("/{merge_id}", response_model=MergeDetail, dependencies=[Depends(identity)])
def merge_detail(merge_id: int):
    with engine.connect() as db:
        return merges.get(db, merge_id)


@router.post("/{merge_id}/decisions", response_model=MergeDetail)
def decide(merge_id: int, form: DecisionInput, user=Depends(reviewer)):
    return workbench.decide_merge(merge_id, form, user)


@router.post("/{merge_id}/rebase", response_model=MergeDetail)
def rebase(merge_id: int, user=Depends(merge_member)):
    return workbench.rebase_merge(merge_id, user)


@router.post("/{merge_id}/apply", response_model=MergeDetail)
def apply(merge_id: int, user=Depends(operator)):
    return workbench.apply_merge(merge_id, user)


@router.post("/{merge_id}/cancel", response_model=MergeDetail)
def cancel(merge_id: int, user=Depends(operator)):
    return workbench.cancel_merge(merge_id, user)
