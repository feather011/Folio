from os import getenv
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, Integer, String, create_engine, event, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


def database_url() -> str:
    default_file = Path(__file__).resolve().parents[1] / "folio.sqlite3"
    return getenv("FOLIO_DATABASE_URL", f"sqlite:///{default_file.as_posix()}")


class Base(DeclarativeBase):
    pass


class NoteRow(Base):
    __tablename__ = "demo_notes"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    blocks: Mapped[list[dict[str, Any]]] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))
    version: Mapped[int] = mapped_column(Integer)


class Note(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    blocks: list[dict[str, Any]]
    version: int


class BlockPayload(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str = Field(min_length=1)
    type: str = Field(min_length=1)
    props: dict[str, Any]
    content: list[Any] | dict[str, Any] | None = None
    children: list["BlockPayload"]


class NoteEdit(BaseModel):
    blocks: list[BlockPayload] = Field(min_length=1, max_length=500)
    version: int = Field(ge=1)


class NoteConflict(Exception):
    pass


class KnowledgeService:
    def __init__(self, engine: Engine):
        self.engine = engine

    def read_sample(self) -> Note:
        with Session(self.engine) as session:
            return Note.model_validate(session.get_one(NoteRow, "sample"))

    def save_sample(self, edit: NoteEdit) -> Note:
        blocks = [block.model_dump(mode="json", exclude_unset=True) for block in edit.blocks]
        with Session(self.engine) as session, session.begin():
            statement = (
                update(NoteRow)
                .where(NoteRow.id == "sample", NoteRow.version == edit.version)
                .values(blocks=blocks, version=NoteRow.version + 1)
                .returning(NoteRow)
            )
            updated = session.scalars(statement).one_or_none()
            if updated is None:
                raise NoteConflict
            return Note.model_validate(updated)


def build_engine(url: str | None = None) -> Engine:
    # 正文、工具结果等可能作为绑定值写入，避免 SQL 异常附带整组参数。
    engine = create_engine(url or database_url(), pool_pre_ping=True, hide_parameters=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _record):
            cursor = connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
            finally:
                cursor.close()

    return engine
