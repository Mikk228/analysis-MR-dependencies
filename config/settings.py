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
