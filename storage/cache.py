import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from config.settings import analysis_db_path, data_dir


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


def backup_cache(project_id: int) -> Path:
    if type(project_id) is not int or project_id <= 0:
        raise ValueError("неверный id проекта")

    path = analysis_db_path(project_id)
    if not path.is_file():
        raise FileNotFoundError(path)

    date = datetime.now().strftime("%Y-%m-%d_%H-%M-%S_%f")
    backup = data_dir() / "backups" / f"project_{project_id}_{date}.sqlite3"
    temp = backup.with_suffix(".tmp")

    # Открываем базу только для чтения, копируем вместе с изменениями из WAL
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        temp.touch(exist_ok=False)
        try:
            with closing(sqlite3.connect(temp)) as target:
                source.backup(target)
            temp.rename(backup)
        finally:
            temp.unlink(missing_ok=True)

    return backup
