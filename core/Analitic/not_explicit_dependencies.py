import sqlite3
import sys
from pathlib import Path
import re
project_root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(project_root))
from config.settings import skip_symbol
from core.file_parser import MergeRequestFileReader
from core.file_parser import MergeRequestFileReader
from tree_sitter_language_pack import (
    ProcessConfig,
    StructureKind,
    detect_language_from_path,
    process,
    Pack
)
pack = Pack.new()
##db_path = "data/hyperkitty.sqlite3"
##output_changed_file_path = "core/Analitic/merge_request_changed_file/chenged_file"

db_path = Path(__file__).resolve().parent.parent.parent / "data" / "hyperkitty.sqlite3"
output_path = Path(__file__).resolve().parent / "data" / "output_chenged_file.txt"
connection = sqlite3.connect(db_path)



def imortals_find(path, code):
    language = detect_language_from_path(str(path))
    if language is None:
        return []

    code_bytes = code.encode("utf-8")
    tree = pack.parser(language).parse(code_bytes)
    if tree is None:
        raise ValueError("Не удалось разобрать код")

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
    try:
        cursor = connection.execute(
            "SELECT id FROM merge_requests ORDER BY id LIMIT 1 OFFSET 1"
        )
        row = cursor.fetchone()
        if row is None:
            print("В таблице меньше двух merge requests")
            return None

        mr_id = row[0]
        dependencies = []
        blocks = []

        with MergeRequestFileReader(mr_id, db_path, output_path) as reader:
            while (saved_path := reader.get_next_file()) is not None:
                source_path = reader.files[reader.current_index - 1]
                formatted_code = saved_path.read_text(encoding="utf-8")

                dependencies.extend(imortals_find(source_path, formatted_code) or [])

                for _, name, start, end in find_blocks(source_path, formatted_code):
                    if name is not None:
                        blocks.append([name, start, end])

        return [mr_id, dependencies, blocks]
    finally:
        connection.close()


if __name__ == "__main__":
    result = main()
    if result is not None:
        print(result)
