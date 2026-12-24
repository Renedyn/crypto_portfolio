"""Создать .env с разными случайными секретами для локального запуска."""

from pathlib import Path
from secrets import token_hex


def main():
    root = Path(__file__).resolve().parents[1]
    path = root / ".env"
    template = (root / ".env.example").read_text(encoding="utf-8")
    keys = {"API_PASSWORD", "JWT_SECRET", "POSTGRES_PASSWORD"}
    lines = []
    for line in template.splitlines():
        if line.partition("=")[0] in keys:
            line = f"{line.partition('=')[0]}={token_hex(32)}"
        lines.append(line)
    try:
        path.touch(mode=0o600, exist_ok=False)
    except FileExistsError:
        raise SystemExit(
            ".env уже существует. Проверьте настройки по .env.example."
        ) from None
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Создан .env для локального запуска. Не добавляйте его в Git.")


if __name__ == "__main__":
    main()
