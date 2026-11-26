from pydantic import BaseModel, Field


class MergeInput(BaseModel):
    left_case_id: int = Field(gt=0)
    right_case_id: int = Field(gt=0)


class DecisionInput(BaseModel):
    conflict_key: str = Field(min_length=1, max_length=400)
    choice: str = Field(min_length=1, max_length=40)


class MergeEntry(BaseModel):
    id: int
    code: str
    case_id: int
    status: str
    left_case_id: int
    right_case_id: int
    left_title: str
    right_title: str
    conflict_total: int
    decided: int
    created_by: str
    created_at: int
    applied_at: int | None


class MergeDetail(MergeEntry):
    plan: dict
    decisions: dict[str, str]
    stale: bool
