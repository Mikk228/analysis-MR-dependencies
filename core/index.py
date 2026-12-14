"""Индекс изменённых определений и новых ссылок. Координаты относятся к HEAD."""
import ast

from core.Analitic.mr_blocking import changed_hunks, module_matches, python_calls, touches_change
from core.Analitic.not_explicit_dependencies import detect_language_from_path, tree_nodes

LANGUAGES = {"javascript", "typescript", "tsx", "c", "cpp", "ruby", "go", "java", "rust", "php"}


def python_nodes(source):
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield "block", node.name, node.lineno, node.end_lineno
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            if isinstance(node, ast.ImportFrom) and node.module:
                yield "module", node.module, node.lineno, node.lineno
            for alias in node.names:
                kind = "module" if isinstance(node, ast.Import) else "import"
                yield kind, alias.name, alias.lineno, alias.end_lineno
    for name, line in python_calls(tree):
        yield "call", name, line, line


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
    source = client.raw_file(mr["source_project_id"], path, mr["sha"])
    nodes = python_nodes(source) if language == "python" else tree_nodes(path, source, language)
    for kind, name, start, end in nodes:
        if touches_change(hunks, start, end, block=kind == "block"):
            entries.append((kind, name, path, start))
    return sorted(set(entries))
