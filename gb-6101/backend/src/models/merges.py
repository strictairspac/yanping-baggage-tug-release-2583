from sqlalchemy import JSON, BigInteger, Column, ForeignKey, Integer, String, Table
from .base import metadata


merge_sessions = Table(
    "merge_sessions", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("code", String(48), unique=True, nullable=False),
    Column("case_id", ForeignKey("cases.id"), nullable=False, index=True),
    Column("status", String(16), nullable=False, index=True),
    Column("left_case_id", Integer, nullable=False),
    Column("right_case_id", Integer, nullable=False),
    Column("left_title", String(120), nullable=False),
    Column("right_title", String(120), nullable=False),
    Column("base_payload", JSON, nullable=False),
    Column("intents", JSON, nullable=False),
    Column("plan", JSON, nullable=False),
    Column("conflict_total", Integer, nullable=False),
    Column("created_by", String(48), nullable=False),
    Column("created_at", BigInteger, nullable=False),
    Column("applied_at", BigInteger, nullable=True),
)

merge_decisions = Table(
    "merge_decisions", metadata,
    Column("session_id", ForeignKey("merge_sessions.id"), primary_key=True),
    Column("conflict_key", String(300), primary_key=True),
    Column("choice", String(40), nullable=False),
    Column("actor", String(48), nullable=False),
    Column("created_at", BigInteger, nullable=False),
)
