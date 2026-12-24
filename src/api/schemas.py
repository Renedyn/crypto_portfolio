from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class Model(StrEnum):
    EQUAL = "equal"
    MOMENTUM = "momentum"
    RIDGE = "ridge"
    KNN = "knn"


class Info(BaseModel):
    name: str
    description: str
    models: list[Model]
    metric: str


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=128)
    password: SecretStr = Field(min_length=1, max_length=512)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Срок действия в секундах")


class ExperimentInput(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"model": "ridge", "weeks": 52, "fee_bps": 10, "slippage_bps": 5}
            ]
        },
    )
    model: Model
    weeks: int = Field(
        52, ge=2, le=104, strict=True, description="Последние полные недели снимка"
    )
    fee_bps: int = Field(
        10, ge=0, le=100, strict=True, description="Комиссия на одну сторону, б.п."
    )
    slippage_bps: int = Field(
        5, ge=0, le=100, strict=True, description="Проскальзывание, б.п."
    )


class Metrics(BaseModel):
    annual_sharpe: float | None = Field(
        description="Годовой Шарп, null при нулевой волатильности"
    )
    return_pct: float
    max_drawdown_pct: float
    mean_turnover_pct: float


class Week(BaseModel):
    entry: date
    assets: list[str]
    net_return_pct: float
    equity_usdt: float = Field(description="На конец недели при старте со 100 USDT")


class Summary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    config: ExperimentInput
    start: date
    end: date
    metrics: Metrics
    benchmark: Metrics = Field(
        description="Равные веса на том же окне и с теми же затратами"
    )


class Experiment(Summary):
    weekly: list[Week]
