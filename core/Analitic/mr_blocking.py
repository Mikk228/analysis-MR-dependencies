import argparse
import ast
import re
import sqlite3
from contextlib import closing
from pathlib import Path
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

    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                names.add(node.func.id)
            elif isinstance(node.func, ast.Attribute):
                names.add(node.func.attr)
    return names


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

        for additions, deletions, context in hunks:
            # Tables created by the collector have no source file path.
            # Check line content as well as the number to avoid matching by number alone.
            matching_addition = any(
                start <= number <= end and line.strip() and block_lines.get(number) == line
                for number, line in additions
            )
            matching_deletion = (
                any(start < number <= end for number in deletions)
                and any(
                    start <= number <= end and line.strip() and block_lines.get(number) == line
                    for number, line in context
                )
            )
            if matching_addition or matching_deletion:
                symbols.add(name[1])
                break
    return symbols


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
                earlier_symbols = set()
                results = []
                for mr_id in mr_ids:
                    entries = analysis.execute(
                        f'SELECT type, text FROM "mr_{mr_id}" '
                        "WHERE type IN ('import', 'class', 'def', 'function', 'method')"
                    )
                    blocked = any(
                        (imported_names(text) if kind == "import" else called_names(text))
                        & earlier_symbols
                        for kind, text in entries
                    )
                    results.append((mr_id, int(blocked)))
                    earlier_symbols.update(changed_symbols(analysis, source, mr_id))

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
