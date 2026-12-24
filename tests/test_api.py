"""Каждый тест получает собственную БД. Цены синтетические, без сетевых запросов."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from secrets import token_hex

import jwt
import numpy as np
import pandas as pd
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from src.api.config import ROOT, Settings
from src.api.main import create_app

SPEC = {"model": "momentum", "weeks": 2, "fee_bps": 0, "slippage_bps": 0}


@pytest.fixture(scope="module")
def bars(tmp_path_factory):
    path = tmp_path_factory.mktemp("market") / "candles.parquet"
    dates = pd.date_range("2024-01-01", periods=22 * 7 + 1, tz="UTC")
    frames = []
    for i, ticker in enumerate(["AAA", "BBB", "CCC", "DDD"]):
        # Сигнал momentum у CCC и DDD выше. За последние две недели
        # их средние доходности составят 10% и 0%, у 1/N — 2,5% и 0%.
        opens = np.full(len(dates), 100.0)
        opens[-8] = [90, 100, 105, 115][i]
        opens[-1] = opens[-8] * [1, 1, 0.98, 1.02][i]
        frames.append(
            pd.DataFrame(
                {
                    "date": dates,
                    "coin": ticker,
                    "open": opens,
                    "close": 100 * (1.001 + 0.001 * i) ** np.arange(len(dates)),
                    "quote_volume": 1000.0,
                }
            )
        )
    pd.concat(frames).to_parquet(path, index=False)
    return path


@pytest.fixture
def settings(tmp_path, bars):
    url = f"sqlite:///{tmp_path / 'test.db'}"
    config = Config(str(ROOT / "alembic.ini"))
    config.attributes["url"] = url
    command.upgrade(config, "head")
    return Settings(url, "analyst", token_hex(16), token_hex(32), bars)


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as api:
        yield api


def login(client, settings):
    res = client.post(
        "/token", json={"username": settings.username, "password": settings.password}
    )
    assert res.status_code == 200
    token = res.json()["access_token"]
    claims = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    assert claims["sub"] == settings.username
    assert claims["exp"] - claims["iat"] == res.json()["expires_in"] == 1800
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def auth(client, settings):
    return login(client, settings)


def test_info_and_openapi(client):
    info = client.get("/info")
    assert info.status_code == 200
    assert "Binance" in info.json()["description"]
    assert info.json()["metric"] == "annual_sharpe"
    assert info.json()["models"] == ["equal", "momentum", "ridge", "knn"]
    assert client.get("/docs").status_code == 200
    spec = client.get("/openapi.json").json()
    assert {"ExperimentInput", "Experiment", "Info", "Credentials", "Token"} <= spec[
        "components"
    ]["schemas"].keys()
    assert spec["paths"]["/experiments"]["post"]["security"]


def test_run_and_read(client, auth):
    response = client.post("/experiments", json=SPEC, headers=auth)
    assert response.status_code == 201
    run = response.json()
    assert run["config"] == SPEC
    assert run["weekly"][0]["assets"] == ["CCC", "DDD"]
    assert [week["net_return_pct"] for week in run["weekly"]] == [10, 0]
    assert run["weekly"][-1]["equity_usdt"] == 110
    assert run["metrics"]["return_pct"] == 10
    assert run["metrics"]["annual_sharpe"] == pytest.approx(np.sqrt(26))
    assert run["metrics"]["max_drawdown_pct"] == 0
    assert run["benchmark"]["return_pct"] == 2.5
    assert client.get(response.headers["location"], headers=auth).json() == run
    assert client.get("/experiments/999", headers=auth).status_code == 404


@pytest.mark.parametrize("model", ["equal", "ridge", "knn", "momentum"])
def test_all_strategies_charge_initial_cost(client, auth, model):
    spec = dict(SPEC, model=model)
    raw = client.post("/experiments", json=spec, headers=auth).json()
    paid = client.post(
        "/experiments", json=dict(spec, fee_bps=10, slippage_bps=5), headers=auth
    ).json()
    assert len(paid["weekly"]) == 2
    assert paid["weekly"][0]["equity_usdt"] == pytest.approx(
        raw["weekly"][0]["equity_usdt"] / 1.0015
    )
    assert paid["metrics"]["return_pct"] < raw["metrics"]["return_pct"]
    if model == "equal":
        assert paid["metrics"] == paid["benchmark"]


@pytest.mark.parametrize(
    "change",
    [
        {"model": "unknown"},
        {"fee_bps": -1},
        {"slippage_bps": 101},
        {"weeks": 1},
        {"weeks": 105},
        {"weeks": 30},
        {"weeks": True},
        {"extra": "oops"},
    ],
)
def test_bad_input(client, auth, change):
    response = client.post("/experiments", json=SPEC | change, headers=auth)
    assert response.status_code == 422
    assert client.get("/experiments", headers=auth).json() == []


def test_wrong_login(client, settings):
    for user, password in [("other", settings.password), (settings.username, "wrong")]:
        result = client.post("/token", json={"username": user, "password": password})
        assert result.status_code == 401
        assert "access_token" not in result.json()


def test_invalid_tokens_cannot_change_history(client, auth, settings):
    saved = client.post("/experiments", json=SPEC, headers=auth).json()
    path = f"/experiments/{saved['id']}"
    now = datetime.now(UTC)
    claims = {"sub": settings.username, "exp": now + timedelta(minutes=5)}
    invalid = [
        None,
        "malformed",
        jwt.encode(claims, token_hex(32), algorithm="HS256"),
        jwt.encode(
            dict(claims, exp=now - timedelta(minutes=1)),
            settings.jwt_secret,
            algorithm="HS256",
        ),
        jwt.encode({"sub": settings.username}, settings.jwt_secret, algorithm="HS256"),
        jwt.encode({"exp": claims["exp"]}, settings.jwt_secret, algorithm="HS256"),
    ]
    for token in invalid:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        assert client.get("/experiments", headers=headers).status_code == 401
        assert (
            client.post("/experiments", json=SPEC, headers=headers).status_code == 401
        )
        assert client.delete(path, headers=headers).status_code == 401
    assert client.get(path, headers=auth).json() == saved
    assert len(client.get("/experiments", headers=auth).json()) == 1


def test_filter_before_pagination(client, auth):
    expected = []
    for model in [
        "equal",
        "momentum",
        "equal",
        "momentum",
        "momentum",
        "equal",
        "momentum",
    ]:
        result = client.post("/experiments", json=dict(SPEC, model=model), headers=auth)
        if model == "momentum":
            expected.append(result.json()["id"])
    pages = []
    for offset in [0, 2]:
        rows = client.get(
            f"/experiments?model=momentum&limit=2&offset={offset}", headers=auth
        ).json()
        assert len(rows) == 2
        assert all(
            row["config"]["model"] == "momentum" and "weekly" not in row for row in rows
        )
        pages.extend(row["id"] for row in rows)
    assert pages == expected
    assert client.get("/experiments?model=knn", headers=auth).json() == []
    for invalid in ["limit=0", "limit=-1", "offset=-1", "model=invalid"]:
        assert client.get("/experiments?" + invalid, headers=auth).status_code == 422


def test_restart_and_permissions(settings):
    with TestClient(create_app(settings)) as first:
        auth = login(first, settings)
        saved = first.post("/experiments", json=SPEC, headers=auth).json()
        path = f"/experiments/{saved['id']}"
        assert first.delete(path).status_code == 401

    other = replace(settings, username="another")
    with TestClient(create_app(other)) as second:
        other_auth = login(second, other)
        assert second.get("/experiments", headers=other_auth).json() == []
        assert second.get(path, headers=other_auth).status_code == 403
        assert second.delete(path, headers=other_auth).status_code == 403

    with TestClient(create_app(settings)) as third:
        assert third.get(path, headers=auth).json() == saved
        assert third.delete(path, headers=auth).status_code == 204

    with TestClient(create_app(settings)) as fourth:
        assert fourth.get(path, headers=auth).status_code == 404
        assert fourth.get("/experiments", headers=auth).json() == []


def test_validation_never_echoes_password(client, settings):
    result = client.post("/token", json={"password": settings.password})
    assert result.status_code == 422
    assert settings.password not in result.text


def test_training_excludes_future_returns(client):
    from src.api.backtest import Market, scores
    from src.api.schemas import ExperimentInput

    market = client.app.state.market
    dates = market.features.index.unique("date")
    # Последнее наблюдение перед тестом тоже ещё не размечено на момент сигнала.
    changed = market.returns.copy()
    future = changed.index.get_level_values("date") >= dates[-3]
    changed.loc[future] = np.arange(future.sum()) * 0.1
    alternative = Market(market.features, changed)
    for model in ["ridge", "knn"]:
        spec = ExperimentInput(model=model, weeks=2)
        pd.testing.assert_series_equal(scores(market, spec), scores(alternative, spec))
