"""Extract static import targets from source files for later MR matching."""

import ast
import posixpath
import re
from collections.abc import Iterator
from pathlib import PurePosixPath


C_FAMILY = {".c", ".h", ".cc", ".cpp", ".cxx", ".hh", ".hpp", ".hxx", ".m", ".mm", ".cu", ".cuh"}
JS_FAMILY = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts"}
QUOTED = r"""["'](?P<target>[^"'\r\n]+)["']"""
JS_IMPORT = re.compile(
    r"""(?<![\w.$])(?:import\s*\(\s*|require\s*\(\s*|"""
    r"""(?:import|export)\s+(?:[\w*{},$\s]+?\bfrom\s+)?)"""
    + QUOTED
)
C_INCLUDE = re.compile(r'^\s*\#\s*(?:include|import)\s*(?:"([^"\n]+)"|<([^>\n]+)>)', re.M)
GO_IMPORT = re.compile(r'^\s*import\s*(?:\(([^)]*)\)|([^\r\n]+))', re.M)
RUST_MOD = re.compile(
    r'^[ \t]*(?:#\[path\s*=\s*"([^"]+)"\]\s*)?'
    r'(?:pub(?:\([^)]*\))?\s+)?mod\s+(\w+)\s*;',
    re.M,
)

# Match the target syntax for each language to avoid treating a similarly
# named keyword in another language as a file reference.
LITERAL_IMPORTS = {
    ".php": r"\b(?:include|include_once|require|require_once)\s*\(?\s*(?:__DIR__\s*\.\s*)?",
    ".rb": r"\b(?:require(?:_relative)?|load)\s*\(?\s*|\bautoload\s*\(?\s*:\w+\s*,\s*",
    ".lua": r"\b(?:require|dofile)\s*\(?\s*",
    ".jl": r"\binclude\s*\(\s*",
    ".sh": r"^[ \t]*(?:source|\.)\s+",
    ".bash": r"^[ \t]*(?:source|\.)\s+",
    ".zsh": r"^[ \t]*(?:source|\.)\s+",
    ".fish": r"^[ \t]*source\s+",
    ".r": r"\b(?:source|library|require|requireNamespace|loadNamespace)\s*\(\s*",
    ".erl": r"^[ \t]*-include(?:_lib)?\s*\(\s*",
    ".hrl": r"^[ \t]*-include(?:_lib)?\s*\(\s*",
    ".zig": r"@(?:import|cInclude)\s*\(\s*",
    ".fs": r"^[ \t]*\#(?:load|r)\s+",
    ".fsx": r"^[ \t]*\#(?:load|r)\s+",
    ".ml": r"^[ \t]*\#(?:use|load)\s+",
    ".ps1": r"^[ \t]*(?:Import-Module(?:\s+-Name)?|using\s+module)\s+",
    ".psm1": r"^[ \t]*(?:Import-Module(?:\s+-Name)?|using\s+module)\s+",
    ".dart": r"^[ \t]*(?:import|export|part)\s+",
}

NAMED_IMPORTS = {
    ".java": r"^[ \t]*import\s+(?:static\s+)?([\w.$]+(?:\.\*)?)",
    ".kt": r"^[ \t]*import\s+([\w.]+(?:\.\*)?)",
    ".kts": r"^[ \t]*import\s+([\w.]+(?:\.\*)?)",
    ".swift": r"^[ \t]*import\s+(?:(?:class|struct|enum|func|protocol|typealias|var|let)\s+)?([\w.]+)",
    ".cs": r"^[ \t]*(?:global\s+)?using\s+(?:static\s+|\w+\s*=\s*)?([\w.]+)\s*;",
    ".rs": r"^[ \t]*(?:pub\s+)?(?:use|extern\s+crate)\s+((?:\w+::)*\w+)",
    ".ml": r"^[ \t]*(?:open|include)\s+([A-Z][\w.]*)",
    ".mli": r"^[ \t]*(?:open|include)\s+([A-Z][\w.]*)",
    ".fs": r"^[ \t]*open\s+([\w.]+)",
    ".fsx": r"^[ \t]*open\s+([\w.]+)",
    ".jl": r"^[ \t]*(?:import|using)\s+([\w.]+)",
    ".pm": r"^[ \t]*(?:use|require)\s+([\w:]+)",
    ".pl": r"^[ \t]*(?:use|require)\s+([\w:]+)",
    ".ex": r"^[ \t]*(?:alias|import|require|use)\s+([A-Z][\w.]*)",
    ".exs": r"^[ \t]*(?:alias|import|require|use)\s+([A-Z][\w.]*)",
    ".r": r"\b(?:library|require)\s*\(\s*([\w.]+)",
    ".erl": r"^[ \t]*-import\s*\(\s*(\w+)",
    ".ps1": r"^[ \t]*(?:Import-Module(?:\s+-Name)?|using\s+module)\s+([\w.-]+)",
    ".psm1": r"^[ \t]*(?:Import-Module(?:\s+-Name)?|using\s+module)\s+([\w.-]+)",
}


def local_path(source: PurePosixPath, target: str) -> str:
    return posixpath.normpath(str(source.parent / target))


def literal_path(source: PurePosixPath, target: str) -> str:
    if target.startswith(("./", "../")):
        return local_path(source, target)
    return target


def python_module_paths(
    source: PurePosixPath, module: str, level: int = 0
) -> Iterator[str]:
    relative_parts = module.split(".") if module else []
    if level:
        folder = source.parent
        for _ in range(level - 1):
            if folder == PurePosixPath("."):
                return
            folder = folder.parent
        path = folder.joinpath(*relative_parts)
    else:
        path = PurePosixPath(*relative_parts)

    if module:
        yield f"{path}.py"
        yield f"{path}.pyi"
    yield str(path / "__init__.py")
    yield str(path / "__init__.pyi")


def python_imports(source: PurePosixPath, content: str) -> Iterator[str]:
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return

    importlib_aliases = {"importlib"}
    import_module_aliases = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for name in node.names:
                yield from python_module_paths(source, name.name)
                if name.name == "importlib" and name.asname:
                    importlib_aliases.add(name.asname)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            yield from python_module_paths(source, module, node.level)
            for name in node.names:
                if name.name == "*":
                    continue
                # An imported name may be a submodule or an attribute.
                yield from python_module_paths(source, ".".join(filter(None, (module, name.name))), node.level)
                if module == "importlib" and not node.level and name.name == "import_module":
                    import_module_aliases.add(name.asname or name.name)

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_builtin = isinstance(func, ast.Name) and func.id == "__import__"
        is_import_module = (
            isinstance(func, ast.Name) and func.id in import_module_aliases
        ) or (
            isinstance(func, ast.Attribute)
            and func.attr == "import_module"
            and isinstance(func.value, ast.Name)
            and func.value.id in importlib_aliases
        )
        if not (is_builtin or is_import_module):
            continue

        arguments = {arg.arg: arg.value for arg in node.keywords}
        name = node.args[0] if node.args else arguments.get("name")
        if not isinstance(name, ast.Constant) or not isinstance(name.value, str) or not name.value:
            continue
        if is_import_module and name.value.startswith("."):
            level = len(name.value) - len(name.value.lstrip("."))
            package = node.args[1] if len(node.args) > 1 else arguments.get("package")
            if isinstance(package, ast.Constant) and isinstance(package.value, str):
                parts = package.value.split(".")
                if len(parts) >= level:
                    module = ".".join(parts[:len(parts) - level + 1] + [name.value[level:]]).rstrip(".")
                    yield from python_module_paths(source, module)
            elif isinstance(package, ast.Name) and package.id == "__package__":
                yield from python_module_paths(source, name.value[level:], level)
        elif not name.value.startswith("."):
            level = node.args[4] if len(node.args) > 4 else arguments.get("level", ast.Constant(0))
            if isinstance(level, ast.Constant) and type(level.value) is int and level.value >= 0:
                yield from python_module_paths(source, name.value, level.value)


def import_targets(source: PurePosixPath, content: str) -> Iterator[str]:
    extension = source.suffix.lower()
    if extension in {".py", ".pyi", ".pyw"}:
        yield from python_imports(source, content)
        return

    if extension in C_FAMILY:
        content = re.sub(r"/\*[\s\S]*?\*/|^[ \t]*//[^\n]*", "", content, flags=re.M)
        for match in C_INCLUDE.finditer(content):
            quoted, angled = match.groups()
            if quoted:
                yield local_path(source, quoted)
                yield literal_path(source, quoted)
            else:
                yield angled
    elif extension in JS_FAMILY:
        content = re.sub(r"/\*[\s\S]*?\*/|^[ \t]*//[^\n]*", "", content, flags=re.M)
        for match in JS_IMPORT.finditer(content):
            yield literal_path(source, match["target"])
    elif extension == ".go":
        for match in GO_IMPORT.finditer(content):
            for item in re.finditer(QUOTED, match[1] or match[2]):
                yield item["target"]
    elif extension == ".rs":
        for path, module in RUST_MOD.findall(content):
            if path:
                yield local_path(source, path)
                continue
            directory = source.parent
            if source.stem not in {"lib", "main", "mod"}:
                directory /= source.stem
            yield str(directory / f"{module}.rs")
            yield str(directory / module / "mod.rs")

    literal_pattern = LITERAL_IMPORTS.get(extension)
    if literal_pattern:
        flags = re.M | (re.I if extension in {".ps1", ".psm1"} else 0)
        for match in re.finditer(f"(?:{literal_pattern}){QUOTED}", content, flags):
            target = match["target"]
            call = match[0].lstrip()
            if "__DIR__" in call:
                yield local_path(source, target.lstrip("/"))
            elif call.startswith(("require_relative", "-include(", "#load")):
                yield local_path(source, target)
            elif extension == ".dart" and ":" not in target:
                yield local_path(source, target)
            elif extension == ".zig" and target.endswith(".zig") and call.startswith("@import"):
                yield local_path(source, target)
            else:
                yield literal_path(source, target)

    named_pattern = NAMED_IMPORTS.get(extension)
    if named_pattern:
        flags = re.M | (re.I if extension in {".ps1", ".psm1"} else 0)
        for match in re.finditer(named_pattern, content, flags):
            yield match[1]


def imported_filenames(source_path: str, content: str) -> list[str]:
    """Return unique repository paths or literal package names in scan order."""
    return list(dict.fromkeys(import_targets(PurePosixPath(source_path), content)))
