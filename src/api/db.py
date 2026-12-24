from collections.abc import Iterator
from datetime import date
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import JSON, Date, Index, String, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, defer, mapped_column

from .schemas import ExperimentInput, Model


class Base(DeclarativeBase):
    pass


class Run(Base):
    __tablename__ = "experiments"
    __table_args__ = (
        Index("ix_experiments_owner_model_id", "owner", "model", "id"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(String(128))
    model: Mapped[str] = mapped_column(String(20))
    weeks: Mapped[int]
    fee_bps: Mapped[int]
    slippage_bps: Mapped[int]
    start: Mapped[date] = mapped_column(Date)
    end: Mapped[date] = mapped_column(Date)
    metrics: Mapped[dict] = mapped_column(JSON)
    benchmark: Mapped[dict] = mapped_column(JSON)
    weekly: Mapped[list[dict]] = mapped_column(JSON)

    @property
    def config(self) -> ExperimentInput:
        return ExperimentInput.model_validate(self, from_attributes=True)


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine, expire_on_commit=False) as session:
        yield session


Database = Annotated[Session, Depends(get_session)]


def store(session: Session, owner: str, spec: ExperimentInput, result: dict) -> Run:
    run = Run(owner=owner, **spec.model_dump(mode="json"), **result)
    session.add(run)
    session.commit()
    return run


def history(
    session: Session, owner: str, model: Model | None, limit: int, offset: int
) -> list[Run]:
    query = select(Run).options(defer(Run.weekly)).where(Run.owner == owner)
    if model is not None:
        query = query.where(Run.model == model)
    return list(session.scalars(query.order_by(Run.id).limit(limit).offset(offset)))
