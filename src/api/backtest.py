"""Недельный эксперимент из ML.ipynb. Параметры выбраны на валидации в чекпоинте 3."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.neighbors import KNeighborsRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .schemas import ExperimentInput, Metrics, Model, Week

DAY = pd.Timedelta(days=1)
WEEK = 7 * DAY
BASE = ["ret_1", "ret_7", "ret_28"]


@dataclass(frozen=True)
class Market:
    features: pd.DataFrame
    returns: pd.Series

    @classmethod
    def load(cls, path: Path):
        bars = pd.read_parquet(
            path, columns=["date", "coin", "open", "close", "quote_volume"]
        )
        days = pd.date_range(bars.date.min(), bars.date.max(), name="date")

        def panel(column):
            return bars.pivot(index="date", columns="coin", values=column).reindex(days)

        opens, closes, volume = panel("open"), panel("close"), panel("quote_volume")
        signals = {
            f"ret_{n}": closes.pct_change(n, fill_method=None) for n in (1, 7, 28)
        }
        for n in (7, 28):
            signals[f"vol_{n}"] = signals["ret_1"].rolling(n).std()
        signals["volume_ratio"] = volume / volume.rolling(28).mean()

        # Вход в понедельник. Последняя доступная для сигнала свеча — суббота.
        entries = days[(days.weekday == 0) & (days + WEEK <= days.max())]
        features = (
            pd.DataFrame(
                {
                    key: values.shift(2).loc[entries].stack()
                    for key, values in signals.items()
                }
            )
            .replace([np.inf, -np.inf], np.nan)
            .dropna()
            .sort_index()
        )
        realized = (opens.shift(-7) / opens - 1).stack().reindex(features.index)
        weeks = features.index.unique("date")
        if (
            len(weeks) == 0
            or not np.isfinite(realized).all()
            or not (weeks[1:] - weeks[:-1] == WEEK).all()
        ):
            raise ValueError(
                "Проверьте календарь и цены входа и выхода в снимке Binance"
            )
        return cls(features, realized)


class InsufficientHistory(ValueError):
    pass


def scores(market: Market, spec: ExperimentInput) -> pd.Series:
    x = market.features
    dates = x.index.get_level_values("date")
    weeks = dates.unique()
    if len(weeks) < spec.weeks:
        raise InsufficientHistory("Недостаточно полных недель для оценки")
    start = weeks[-spec.weeks]
    test = x.loc[dates >= start]
    if spec.model in (Model.EQUAL, Model.MOMENTUM):
        return test["ret_7"]

    # Обучаемся один раз. До сигнала должны быть известны и вход, и выход.
    train = dates + WEEK <= start - DAY
    if train.sum() < 10:
        raise InsufficientHistory("Недостаточно прошлых наблюдений для обучения")
    realized = market.returns.loc[train]
    target = realized - realized.groupby(level="date").transform("mean")
    if spec.model == Model.RIDGE:
        columns, estimator = BASE, Ridge(alpha=10_000)
    else:
        columns, estimator = list(x.columns), KNeighborsRegressor(n_neighbors=10)
    pipeline = make_pipeline(StandardScaler(), estimator)
    pipeline.fit(x.loc[train, columns], target)
    return pd.Series(pipeline.predict(test[columns]), index=test.index)


def weights(signal: pd.Series, equal: bool) -> pd.DataFrame:
    table = signal.unstack("coin").sort_index(axis=1)
    selected = table.notna()
    if not equal:
        count = (selected.sum(axis=1) + 1) // 2
        selected = table.rank(axis=1, ascending=False, method="first").le(count, axis=0)
    return selected.div(selected.sum(axis=1), axis=0)


def simulate(w: pd.DataFrame, returns: pd.Series, cost: float):
    growth = w * (1 + returns.unstack("coin").reindex_like(w).fillna(0))
    factor = growth.sum(axis=1)
    # Веса до сделки дрейфуют с ценой. В первую неделю весь капитал в USDT.
    before = growth.div(factor, axis=0).shift(1, fill_value=0)
    fee = pd.Series(0.0, index=w.index)
    for _ in range(8):
        turnover = w.mul(1 - fee, axis=0).sub(before).abs().sum(axis=1)
        fee = cost * turnover

    net = (1 - fee) * factor - 1
    equity = (1 + net).cumprod()
    vol = net.std(ddof=1)
    metrics = Metrics(
        annual_sharpe=round(float(np.sqrt(52) * net.mean() / vol), 6)
        if vol > 0
        else None,
        return_pct=round(float((equity.iloc[-1] - 1) * 100), 6),
        max_drawdown_pct=round(
            float((equity / equity.cummax().clip(lower=1) - 1).min() * 100), 6
        ),
        mean_turnover_pct=round(float(turnover.mean() * 100), 6),
    )
    return metrics, net, equity


def run_experiment(market: Market, spec: ExperimentInput) -> dict:
    signal = scores(market, spec)
    cost = (spec.fee_bps + spec.slippage_bps) / 10_000
    chosen = weights(signal, equal=spec.model == Model.EQUAL)
    metrics, net, equity = simulate(chosen, market.returns, cost)
    benchmark, _, _ = simulate(weights(signal, equal=True), market.returns, cost)
    weekly = [
        Week(
            entry=day.date(),
            assets=list(row.index[row > 0]),
            net_return_pct=round(float(net.loc[day] * 100), 6),
            equity_usdt=round(float(equity.loc[day] * 100), 6),
        ).model_dump(mode="json")
        for day, row in chosen.iterrows()
    ]
    return {
        "start": chosen.index[0].date(),
        "end": (chosen.index[-1] + WEEK).date(),
        "metrics": metrics.model_dump(),
        "benchmark": benchmark.model_dump(),
        "weekly": weekly,
    }
