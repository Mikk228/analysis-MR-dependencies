import re
import sqlite3
import sys
from pathlib import Path
from time import perf_counter

project_root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(project_root))

from core.file_parser import MergeRequestFileReader
from tree_sitter_language_pack import (
    Pack,
    ProcessConfig,
    detect_language_from_path,
    process,
)

pack = Pack.new()

db_path = project_root / "data" / "hyperkitty.sqlite3"
output_path = Path(__file__).resolve().parent / "data" / "output_chenged_file.txt"


def imortals_find(tree, code_bytes):
    imports = []

    def node_text(node):
        return code_bytes[node.start_byte:node.end_byte].decode("utf-8")

    def visit(node):
        if node.type == "import_from_statement":
            module = node.child_by_field_name("module_name")
            if module is not None:
                imports.append(node_text(module))

        elif node.type == "preproc_include":
            target = node.child_by_field_name("path")
            if target is not None:
                imports.append(node_text(target).strip('<>"'))

        elif node.type == "import_statement":
            source = node.child_by_field_name("source")
            if source is not None:
                imports.append(node_text(source).strip("'\""))
            elif node_text(node).startswith("@import"):
                for match in re.finditer(r"""(['"])(.*?)\1""", node_text(node)):
                    imports.append(match.group(2))
            else:
                for child in node.named_children:
                    if child.type == "aliased_import":
                        child = child.child_by_field_name("name")
                    if child is not None and child.type in ("dotted_name", "identifier"):
                        imports.append(node_text(child))

        for child in node.named_children:
            visit(child)

    visit(tree.root_node)

    return [
        Path(value).name if "/" in value else value
        for value in imports
    ]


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


def main():
    result = []
    connection = sqlite3.connect(db_path)

    try:
        cursor = connection.execute(
            "SELECT id FROM merge_requests ORDER BY id"
        )

        for (mr_id,) in cursor:
            dependencies = []
            blocks = []

            print(f"MR {mr_id}: скачиваю файлы", flush=True)
            download_start = perf_counter()

            with MergeRequestFileReader(mr_id, db_path, output_path) as reader:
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
                    dependencies.extend(imortals_find(tree, code_bytes))

                    for _, name, start, end in find_blocks(source_path, source_code):
                        if name is not None:
                            blocks.append([name, start, end])

                analysis_time = perf_counter() - analysis_start
                print(f"  Анализ: {analysis_time:.2f} с", flush=True)

            result.append([mr_id, dependencies, blocks])

        return result
    finally:
        connection.close()


if __name__ == "__main__":
    result = main()
    print(result)