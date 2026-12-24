from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response

from . import db
from .auth import User, issue_token
from .backtest import InsufficientHistory, run_experiment
from .db import Database
from .schemas import (
    Credentials,
    Experiment,
    ExperimentInput,
    Info,
    Model,
    Summary,
    Token,
)

router = APIRouter()


@router.get("/info", summary="Описание сервиса")
def info() -> Info:
    return Info(
        name="Crypto Portfolio",
        description="Недельный бэктест криптопортфеля на данных Binance с учётом торговых издержек.",
        models=list(Model),
        metric="annual_sharpe",
    )


@router.post(
    "/token",
    summary="Получить JWT по логину и паролю",
    responses={401: {"description": "Неверные учётные данные"}},
)
def login(data: Credentials, request: Request, response: Response) -> Token:
    response.headers["Cache-Control"] = "no-store"
    return issue_token(data, request.app.state.settings)


protected = APIRouter(
    prefix="/experiments",
    tags=["Эксперименты"],
    responses={401: {"description": "Отсутствующий, неверный или просроченный JWT"}},
)


@protected.post("", status_code=201, summary="Рассчитать и сохранить новый эксперимент")
def create(
    spec: ExperimentInput,
    user: User,
    session: Database,
    request: Request,
    response: Response,
) -> Experiment:
    try:
        result = run_experiment(request.app.state.market, spec)
    except InsufficientHistory as error:
        raise HTTPException(422, str(error)) from error
    saved = db.store(session, user, spec, result)
    response.headers["Location"] = f"/experiments/{saved.id}"
    return Experiment.model_validate(saved)


@protected.get("", summary="История пользователя, от ранних экспериментов к поздним")
def experiments(
    user: User,
    session: Database,
    model: Model | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Summary]:
    return [
        Summary.model_validate(row)
        for row in db.history(session, user, model, limit, offset)
    ]


def owned_run(id: Annotated[int, Path(gt=0)], user: User, session: Database) -> db.Run:
    row = session.get(db.Run, id)
    if row is None:
        raise HTTPException(404, "Эксперимент не найден")
    if row.owner != user:
        raise HTTPException(403, "Эксперимент принадлежит другому пользователю")
    return row


OwnedRun = Annotated[db.Run, Depends(owned_run)]
errors = {
    403: {"description": "Чужой эксперимент"},
    404: {"description": "Эксперимент не найден"},
}


@protected.get(
    "/{id}",
    summary="Получить конфигурацию, метрики и недельные позиции",
    responses=errors,
)
def detail(row: OwnedRun) -> Experiment:
    return Experiment.model_validate(row)


@protected.delete(
    "/{id}", status_code=204, summary="Удалить свой эксперимент", responses=errors
)
def delete(row: OwnedRun, session: Database) -> Response:
    session.delete(row)
    session.commit()
    return Response(status_code=204)


router.include_router(protected)
