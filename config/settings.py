import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    path = Path(os.getenv("DATA_DIR") or "data")
    return PROJECT_ROOT / path


def analysis_db_path(project_id: int) -> Path:
    return data_dir() / "projects" / str(project_id) / "analysis.sqlite3"


def reports_dir(project_id: int) -> Path:
    return data_dir() / "reports" / str(project_id)


def worker_count() -> int:
    value = os.getenv("WORKER_COUNT", "").strip()
    if not value:
        return 4
    if not value.isdecimal() or int(value) < 1:
        raise ValueError("WORKER_COUNT должен быть целым числом больше нуля")
    return int(value)


word_marker = [
    "import",                 # Python, Java, JS/TS, Go, Kotlin, Swift, и др.
    "from",                   # Python: from package import name
    "__import__",             # Python: динамический импорт
    "import_module",          # Python: importlib.import_module(...)

    "#include",               # C, C++, Objective-C
    "#import",                # Objective-C
    "include",                # Julia, OCaml, PHP
    "include_once",           # PHP

    "require",                # JS (CommonJS), PHP, Ruby, Lua, Perl, Elixir
    "require_once",           # PHP
    "require_relative",       # Ruby
    "autoload",               # Ruby
    "load",                   # Ruby

    "use",                    # Rust, PHP, Perl, Elixir
    "extern crate",           # Rust
    "mod",                    # Rust: подключение модуля из файла
    "using",                  # C#, Julia
    "open",                   # F#, OCaml
    "#r",                     # F#: подключение сборки
    "#load",                  # F#: подключение скрипта

    "-import",                # Erlang
    "-include",               # Erlang
    "-include_lib",           # Erlang
    "@import",                # Zig
    "@cImport",               # Zig: импорт C-заголовков
    "Import-Module",          # PowerShell
    "using module",           # PowerShell

    "library",                # R
    "requireNamespace",       # R
    "loadNamespace",          # R
    "source",                 # R, Bash, Zsh, fish
    "dofile",                 # Lua: выполнение другого файла
    "part",                   # Dart: подключение части библиотеки
]



skip_symbol =[
    "#",                        #Python
    "/"                         # C
]
explicit_dep_symbols = [        #Настраиваемо, изменить при желании
    "!",
    "#",
]
