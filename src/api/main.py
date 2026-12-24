from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine

from .backtest import Market
from .config import Settings
from .routes import router


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        config = settings or Settings.from_env()
        app.state.settings = config
        app.state.market = Market.load(config.data_file)
        app.state.engine = create_engine(config.db_url, pool_pre_ping=True)
        try:
            yield
        finally:
            app.state.engine.dispose()

    api = FastAPI(
        title="Crypto Portfolio",
        description=(
            "Сравнение стратегий с равновзвешенным портфелем. "
            "Получите access_token через POST /token и вставьте его в Authorize. "
            "POST /experiments рассчитывает результат и сохраняет его в истории."
        ),
        version="1.0.0",
        lifespan=lifespan,
    )

    @api.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Если не хватает поля, стандартная ошибка может содержать всё тело с паролем.
        details = [
            {key: error[key] for key in ("type", "loc", "msg")}
            for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": details})

    api.include_router(router)
    return api


app = create_app()
