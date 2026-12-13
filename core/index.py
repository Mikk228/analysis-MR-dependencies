"""Индекс изменённых определений и новых ссылок. Координаты относятся к HEAD."""
import ast
from bisect import bisect_left
import re
from pathlib import PurePosixPath

from core.Analitic.mr_blocking import changed_hunks, imported_names

LANGUAGES = {"javascript", "typescript", "tsx", "c", "cpp", "ruby", "go", "java", "rust", "php"}
IMPORT_TYPES = {
    "import_statement", "import_from_statement", "preproc_include",
    "import_declaration", "use_declaration", "namespace_use_declaration",
}
CALL_TYPES = {"call", "call_expression", "method_invocation", "function_call_expression",
              "member_call_expression", "new_expression", "object_creation_expression"}


def python_nodes(source):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield "block", node.name, node.lineno, node.end_lineno
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            if isinstance(node, ast.ImportFrom) and node.module:
                yield "module", node.module, node.lineno, node.lineno
            for alias in node.names:
                kind = "module" if isinstance(node, ast.Import) else "import"
                yield kind, alias.name, alias.lineno, alias.end_lineno
        elif isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute)):
            func = node.func
            yield "call", func.id if isinstance(func, ast.Name) else func.attr, func.end_lineno, func.end_lineno


def tree_nodes(path, source, language):
    from core.Analitic.not_explicit_dependencies import find_blocks, pack

    for _, name, start, end in find_blocks(path, source):
        if name:
            yield "block", name, start, end

    root = pack.parser(language).parse(source.encode()).root_node
    stack = [root]
    while stack:
        node = stack.pop()
        stack.extend(node.named_children)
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
        elif node.type not in IMPORT_TYPES:
            continue
        text = node.text.decode()
        for module in re.findall(r"""["'<`]([^"'<>\s`]+)["'>`]""", text):
            yield "module", module, start, end
        for name in imported_names(re.sub(r"""["'<`].*?["'>`]""", "", text)):
            yield "import", name, start, end


def intersects(lines, start, end):
    pos = bisect_left(lines, start)
    return pos < len(lines) and lines[pos] <= end


def analyze_file(client, mr, change):
    path = change["new_path"]
    if change["deleted_file"]:
        return []
    entries = []
    if change["new_file"] or change["renamed_file"]:
        entries.append(("file", path, path, 1))
    if path.endswith(".py"):
        language = "python"
    else:
        from tree_sitter_language_pack import detect_language_from_path
        language = detect_language_from_path(path)
        if language not in LANGUAGES:
            return entries

    if change.get("too_large") or change.get("collapsed"):
        raise ValueError(f"{path} — GitLab ограничил diff")
    hunks = list(changed_hunks(change["diff"]))
    if not hunks:
        if not change["diff"] and (change["renamed_file"] or change["a_mode"] != change["b_mode"]):
            return entries
        raise ValueError(f"{path} — отсутствует текстовый diff")
    added = sorted(n for additions, _, _ in hunks for n, line in additions if line.strip())
    deleted = sorted(n for _, deletions, _ in hunks for n in deletions)
    source = client.raw_file(mr["source_project_id"], path, mr["sha"])
    nodes = python_nodes(source) if language == "python" else tree_nodes(path, source, language)
    for kind, name, start, end in nodes:
        if intersects(added, start, end) or (
            kind == "block" and intersects(deleted, start + 1, end)
        ):
            entries.append((kind, name, path, start))
    return sorted(set(entries))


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
