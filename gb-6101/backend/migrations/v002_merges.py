from sqlalchemy import inspect, text

from src.models import merges  # noqa: F401  # 注册合入相关表
from src.models.base import metadata


def upgrade(connection):
    # 版本 2：合入批次表 + 执行批次的受理资料快照列，幂等。
    metadata.create_all(connection)
    columns = {column["name"] for column in inspect(connection).get_columns("runs")}
    if "payload" not in columns:
        connection.execute(text("ALTER TABLE runs ADD COLUMN payload JSON"))
    if "payload_digest" not in columns:
        connection.execute(text("ALTER TABLE runs ADD COLUMN payload_digest VARCHAR(64)"))
