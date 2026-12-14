import argparse
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from time import perf_counter

if __package__:
    from .mr_blocking import ANALYSIS_DB_PATH, OUTPUT_PATH, PROJECT_ROOT, SOURCE_DB_PATH, imported_names
else:
    from mr_blocking import ANALYSIS_DB_PATH, OUTPUT_PATH, PROJECT_ROOT, SOURCE_DB_PATH, imported_names

sys.path.insert(0, str(PROJECT_ROOT))

from core.file_parser import MergeRequestFileReader
from tree_sitter_language_pack import (
    Pack,
    ProcessConfig,
    detect_language_from_path,
    process,
)

pack = Pack.new()

IMPORT_TYPES = {
    "import_statement", "import_from_statement", "preproc_include",
    "import_declaration", "use_declaration", "namespace_use_declaration",
}
CALL_TYPES = {"call", "call_expression", "method_invocation", "function_call_expression",
              "member_call_expression", "new_expression", "object_creation_expression"}


def reference_nodes(root, types=IMPORT_TYPES | CALL_TYPES):
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type in types:
            yield node
        stack.extend(reversed(node.named_children))


def imortals_find(tree, code_bytes):
    return [code_bytes[node.start_byte:node.end_byte].decode("utf-8")
            for node in reference_nodes(tree.root_node, IMPORT_TYPES)]


def find_blocks(path, source):
    language = detect_language_from_path(str(path))
    if language is None:
        return

    result = process(source, ProcessConfig(language=language))
    stack = list(reversed(result.structure))

    while stack:
        item = stack.pop()
        stack.extend(reversed(item.children))
        kind = str(item.kind)
        if kind in ("Class", "Function", "Method"):
            span = item.span
            start = span.start_line + 1
            end = span.end_line + int(span.end_column > 0)
            yield kind, item.name, start, end


def tree_nodes(path, source, language):
    for _, name, start, end in find_blocks(path, source):
        if name:
            yield "block", name, start, end

    root = pack.parser(language).parse(source.encode()).root_node
    for node in reference_nodes(root):
        start, end = node.start_point.row + 1, node.end_point.row + 1
        if node.type in CALL_TYPES:
            func = next((node.child_by_field_name(field) for field in
                         ("function", "method", "name", "constructor", "type")
                         if node.child_by_field_name(field)), None)
            if func is None:
                continue
            name = re.search(r"(\w+)$", func.text.decode())
            if not name:
                continue
            if name[1] not in {"require", "require_relative", "include"}:
                line = func.end_point.row + 1
                yield "call", name[1], line, line
                continue
        text = node.text.decode()
        for module in re.findall(r"""["'<`]([^"'<>\s`]+)["'>`]""", text):
            yield "module", module, start, end
        for name in imported_names(re.sub(r"""["'<`].*?["'>`]""", "", text)):
            yield "import", name, start, end


def save_results(mr_id, rows, analysis_db_path=ANALYSIS_DB_PATH):
    analysis_db_path = Path(analysis_db_path)
    table_name = f'"mr_{int(mr_id)}"'
    analysis_db_path.parent.mkdir(parents=True, exist_ok=True)

    with closing(sqlite3.connect(analysis_db_path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(f"DROP TABLE IF EXISTS {table_name}")
        connection.execute(f"""
            CREATE TABLE {table_name} (
                mr_id INTEGER NOT NULL,
                type TEXT NOT NULL,
                text TEXT NOT NULL,
                start_line INTEGER,
                end_line INTEGER
            )
        """)
        connection.executemany(
            f"""
            INSERT INTO {table_name} (mr_id, type, text, start_line, end_line)
            VALUES (?, ?, ?, ?, ?)
            """,
            rows,
        )


def main(
    mr_id,
    source_db_path=SOURCE_DB_PATH,
    analysis_db_path=ANALYSIS_DB_PATH,
    output_path=OUTPUT_PATH,
):
    """Скачивает файлы MR и сохраняет его импорты/блоки в таблицу mr_<id>.

    Пути необязательны: по умолчанию - прежние константы, поэтому старые
    вызовы main(mr_id) работают как раньше. CI передает свои пути.
    """
    rows = []
    dependencies = []
    blocks = []
    block_types = {"Function": "def", "Class": "class", "Method": "method"}

    print(f"MR {mr_id}: скачиваю файлы", flush=True)
    download_start = perf_counter()

    # Качаем только то, что tree-sitter умеет разбирать (без картинок, .po и т.п.)
    with MergeRequestFileReader(
        mr_id,
        source_db_path,
        output_path,
        path_filter=lambda path: detect_language_from_path(path) is not None,
    ) as reader:
        download_time = perf_counter() - download_start
        print(
            f"  Скачано файлов: {len(reader.contents)} за {download_time:.2f} с",
            flush=True,
        )

        analysis_start = perf_counter()

        for source_path, source_code in reader.contents:
            language = detect_language_from_path(source_path)
            if language is None:
                continue

            code_bytes = source_code.encode("utf-8")
            tree = pack.parser(language).parse(code_bytes)
            for import_text in imortals_find(tree, code_bytes):
                dependencies.append(import_text)
                rows.append((mr_id, "import", import_text, None, None))

            lines = source_code.splitlines(keepends=True)
            for kind, name, start, end in find_blocks(source_path, source_code):
                if name is not None:
                    blocks.append([name, start, end])
                    block_text = "".join(lines[start - 1:end]).rstrip("\r\n")
                    rows.append((mr_id, block_types[kind], block_text, start, end))

        analysis_time = perf_counter() - analysis_start
        print(f"  Анализ: {analysis_time:.2f} с", flush=True)

    save_results(mr_id, rows, analysis_db_path)
    print(f"  Записано в SQLite (mr_{mr_id}): {len(rows)}")
    return [mr_id, dependencies, blocks]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mr_id", type=int)
    args = parser.parse_args()
    print(main(args.mr_id))
