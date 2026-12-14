import argparse
import ast
import re
import sqlite3
from bisect import bisect_left, bisect_right
from collections import defaultdict
from contextlib import closing
from pathlib import Path, PurePosixPath
from textwrap import dedent


SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parents[1]
SOURCE_DB_PATH = PROJECT_ROOT / "data" / "hyperkitty.sqlite3"
ANALYSIS_DB_PATH = SCRIPT_DIR / "data" / "mr_analysis.sqlite3"
OUTPUT_PATH = SCRIPT_DIR / "data" / "output_chenged_file.txt"


MR_TABLE = re.compile(r"mr_(\d+)")
HUNK = re.compile(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
BLOCK_NAME = re.compile(
    r"\b(?:class|def|function)\s+(?:self\.|[\w:]+::)?(\w+)"
)
METHOD_NAME = re.compile(r"^\s*(?:(?:async|static|public|private|protected)\s+)*(\w+)\s*\(")
CALL_NAME = re.compile(r"\b([A-Za-z_]\w*)\s*\(")
IDENTIFIER = re.compile(r"\b[A-Za-z_]\w*\b")


def imported_names(text):
    text = re.sub(r"\bas\s+\w+", "", text)
    return set(IDENTIFIER.findall(text)) - {
        "from", "import", "include", "require", "require_relative", "use",
    }


def called_names(text):
    try:
        tree = ast.parse(dedent(text))
    except SyntaxError:
        # The database also contains Ruby and other non-Python blocks.
        lines = text.splitlines()
        body = "\n".join(line for line in lines[1:] if BLOCK_NAME.match(line.lstrip()) is None)
        return set(CALL_NAME.findall(body))

    return {name for name, _ in python_calls(tree)}


def python_calls(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                yield node.func.id, node.func.end_lineno
            elif isinstance(node.func, ast.Attribute):
                yield node.func.attr, node.func.end_lineno


def changed_hunks(diff):
    for hunk in re.split(r"(?m)(?=^@@ )", diff):
        header, _, body = hunk.partition("\n")
        match = HUNK.match(header)
        if match is None:
            continue
        line_number = int(match[1])
        additions, deletions, context = [], [], []
        for line in body.split("\n"):
            if line.startswith("+"):
                additions.append((line_number, line[1:]))
                line_number += 1
            elif line.startswith(" "):
                context.append((line_number, line[1:]))
                line_number += 1
            elif line.startswith("-"):
                deletions.append(line_number)
        yield additions, deletions, context


def touches_change(hunks, start, end, *, block=True, block_lines=None):
    """В старой БД нет путей, поэтому дополнительно сверяем текст блока."""
    def matches(lines):
        # Строки внутри одного hunk уже отсортированы по номеру.
        for pos in range(bisect_left(lines, (start,)), len(lines)):
            n, line = lines[pos]
            if n > end:
                break
            if line.strip() and (block_lines is None or block_lines.get(n) == line):
                return True
        return False

    for additions, deletions, context in hunks:
        if matches(additions):
            return True
        pos = bisect_right(deletions, start)
        if block and pos < len(deletions) and deletions[pos] <= end:
            if block_lines is None or matches(context):
                return True
    return False


def changed_symbols(analysis, source, mr_id):
    blocks = analysis.execute(
        f'SELECT type, text, start_line, end_line FROM "mr_{mr_id}" '
        "WHERE type IN ('class', 'def', 'function', 'method')"
    )
    hunks = [
        hunk
        for (diff,) in source.execute(
            "SELECT diff FROM changed_files WHERE merge_request_id = ? AND diff IS NOT NULL",
            (mr_id,),
        )
        for hunk in changed_hunks(diff)
    ]
    symbols = set()
    for kind, text, start, end in blocks:
        if start is None or end is None:
            continue
        name = BLOCK_NAME.search(text)
        if name is None and kind == "method":
            name = METHOD_NAME.match(text)
        if name is None:
            continue
        block_lines = dict(enumerate(text.split("\n"), start))

        if touches_change(hunks, start, end, block_lines=block_lines):
            symbols.add(name[1])
    return symbols


def module_matches(module, path):
    file = PurePosixPath(path)
    name = module.lstrip("./")
    if not name:
        return False
    if "/" not in name and not name.endswith(file.suffix):
        name = name.replace(".", "/")
    candidates = [path, str(file.with_suffix(""))]
    if file.stem in {"index", "__init__"}:
        candidates.append(str(file.parent))
    return any(candidate == name or candidate.endswith("/" + name) for candidate in candidates)


def dependency_reasons(requests):
    """Общий проход по MR от старых к новым для SQLite и GitLab CI.

    Для каждого MR сначала проверяем ссылки, затем добавляем его определения.
    Запись индекса содержит тип, имя, путь и строку.
    """
    earlier_symbols = defaultdict(list)
    files = []
    for mr_id, entries in requests:
        reasons = set()
        for kind, name, path, line in entries:
            if kind in {"import", "call"}:
                for other, location in earlier_symbols.get(name, ()):
                    detail = f" ({location}) ← {path}:{line}" if path else ""
                    reasons.add(f"!{other} — {name}{detail}")
            if kind in {"module", "import"}:
                for other, file in files:
                    if module_matches(name, file):
                        reasons.add(f"!{other} — файл {file} ← {path}:{line} ({name})")
        yield mr_id, sorted(reasons)
        for kind, name, path, line in entries:
            if kind == "block":
                earlier_symbols[name].append((mr_id, f"{path}:{line}"))
            elif kind == "file":
                files.append((mr_id, path))


def database_entries(analysis, source, mr_id):
    """Старые таблицы mr_<id> хранят текст блоков без путей к файлам."""
    entries = []
    for kind, text in analysis.execute(
        f'SELECT type, text FROM "mr_{mr_id}" '
        "WHERE type IN ('import', 'class', 'def', 'function', 'method')"
    ):
        names = imported_names(text) if kind == "import" else called_names(text)
        ref = "import" if kind == "import" else "call"
        entries.extend((ref, name, None, None) for name in names)
    entries.extend(("block", name, None, None) for name in changed_symbols(analysis, source, mr_id))
    return entries


def analyze(analysis_path, source_path):
    with closing(sqlite3.connect(analysis_path.resolve().as_uri() + "?mode=rw", uri=True)) as analysis:
        with closing(sqlite3.connect(source_path.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            with analysis:
                analysis.execute("BEGIN IMMEDIATE")
                table_names = analysis.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
                mr_ids = sorted(
                    int(match[1])
                    for (name,) in table_names
                    if (match := MR_TABLE.fullmatch(name)) is not None
                    and name == f"mr_{int(match[1])}"
                )
                requests = ((mid, database_entries(analysis, source, mid)) for mid in mr_ids)
                results = [(mid, int(bool(reasons))) for mid, reasons in dependency_reasons(requests)]

                analysis.execute("""
                    CREATE TABLE IF NOT EXISTS mr_blocking (
                        mr_id INTEGER PRIMARY KEY,
                        blocked INTEGER NOT NULL CHECK (blocked IN (0, 1))
                    )
                """)
                analysis.execute("DELETE FROM mr_blocking")
                analysis.executemany("INSERT INTO mr_blocking (mr_id, blocked) VALUES (?, ?)", results)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--analysis-db", type=Path, default=ANALYSIS_DB_PATH)
    parser.add_argument("--source-db", type=Path, default=SOURCE_DB_PATH)
    args = parser.parse_args()

    for mr_id, blocked in analyze(args.analysis_db, args.source_db):
        status = "заблокирован" if blocked else "не заблокирован"
        print(f"MR {mr_id}: {status}")
