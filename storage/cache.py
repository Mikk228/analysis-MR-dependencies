import sqlite3
from contextlib import closing
from pathlib import Path

from config.settings import analysis_db_path


def configure_cache(db: sqlite3.Connection):
    db.execute("PRAGMA busy_timeout=30000")   # если бд занята то ожидание в 30 секунд
    result = db.execute("PRAGMA journal_mode=WAL")
    mode = result.fetchone()[0]
    if mode != "wal":
        raise sqlite3.OperationalError("Не вышло включить WAL")


def prepare_cache(project_id: int) -> Path: # Cоздаст бд при первом запуске вернет путь
    if not isinstance(project_id, int) or isinstance(project_id, bool) or project_id <= 0:
        raise ValueError("неверный id проекта")

    path = analysis_db_path(project_id)
    path.parent.mkdir(parents=True, exist_ok=True)

    with closing(sqlite3.connect(path)) as db:
        configure_cache(db)

    return path
