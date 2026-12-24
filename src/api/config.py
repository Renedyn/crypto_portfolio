"""Настройки API и Alembic. Значения окружения приоритетнее файла .env."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import URL

ROOT = Path(__file__).resolve().parents[2]


def database_url() -> str | URL:
    load_dotenv(ROOT / ".env", interpolate=False)
    if host := os.getenv("POSTGRES_HOST"):
        return URL.create(
            "postgresql+psycopg",
            username="portfolio",
            password=os.environ["POSTGRES_PASSWORD"],
            host=host,
            database="portfolio",
        )
    return os.getenv("DATABASE_URL", "sqlite:///./portfolio.db")


@dataclass(frozen=True)
class Settings:
    db_url: str | URL = field(repr=False)
    username: str
    password: str = field(repr=False)
    jwt_secret: str = field(repr=False)
    data_file: Path = ROOT / "data/processed/binance_ohlcv.parquet"

    def __post_init__(self):
        if (
            not self.username.strip()
            or len(self.username) > 128
            or not self.password.strip()
            or len(self.password) > 512
            or len(self.jwt_secret.strip()) < 32
        ):
            raise ValueError(
                "Задайте API_USERNAME, API_PASSWORD и JWT_SECRET (от 32 символов)"
            )

    @classmethod
    def from_env(cls):
        url = database_url()
        return cls(
            url,
            os.getenv("API_USERNAME", "researcher"),
            os.environ["API_PASSWORD"],
            os.environ["JWT_SECRET"],
        )
