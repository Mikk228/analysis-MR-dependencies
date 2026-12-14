# Contributing to MR Guard

MR Guard runs in GitLab CI. Development happens on GitHub through issues and pull requests.
Please follow the [Code of Conduct](CODE_OF_CONDUCT.md). Report vulnerabilities through
[the security policy](SECURITY.md) before sharing any details publicly.

## Choose a starting point

- **An unexpected verdict** — use the incorrect detection form. Show two small changes, which MR opened first, and which one should be blocked.
- **A crash or broken report** — use the bug form. Include a sanitized error and the command you ran.
- **A new language or feature** — describe the expected behavior and a case that should still pass.

Use invented project names and code. Omit tokens, private URLs, production diffs, and database files.

## Run the tests

Start from an up-to-date copy of `main`. Use Python 3.12 to match the CI image.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r ci/requirements.txt
python -m unittest discover -s tests -v
```

The tests simulate GitLab HTTP responses. They do not need a GitLab token or a live project.
Tree-sitter may download grammars on first use. The full `requirements.txt` also installs
dependencies for the older database import tools.

## Where to make changes

| Change | Implementation | Tests |
| --- | --- | --- |
| GitLab API and retries | [Client](core/gitlab.py) | [Collector](tests/test_collector.py) |
| Snapshot and SQLite cache | [Sync](core/sync.py) | [Database](tests/test_database.py) |
| Changed definitions and references | [Index](core/index.py), [Tree-sitter parser](core/Analitic/not_explicit_dependencies.py) | [Index](tests/test_index.py) |
| Blocking decisions | [Rules](core/Analitic/mr_blocking.py), [explicit links](core/Analitic/explicit_dependencies.py), [guard](core/guard.py) | [Guard](tests/test_guard.py) |
| CLI and reports | [Analyzer](core/analyzer.py), [CLI](core/ci.py) | [Pipeline](tests/test_analyzer.py) |

For a detection fix, add a failing example first. For instance, a new call to a function
changed in an older MR should block the caller. The same call in unchanged context should pass.
Check the reported MR number, file, and line as well as the verdict.

For a new Tree-sitter language, verify extension detection, add the grammar to `LANGUAGES`
in `core/index.py`, and inspect the nodes used for imports, calls, and declarations.
The [Dockerfile](Dockerfile) reads that list at build time. Test with a minimal diff and rebuild
the image to verify that the parser works offline.

## Submit a pull request

1. Create a focused branch, for example `fix/unchanged-call` or `feat/kotlin-imports`.
2. Keep commits small. Use a short subject such as `fix: ignore calls outside changed lines`.
3. Run the tests. For changes to the image or CI template, also run the [setup checks](README.md) you can perform.
4. Open a PR against `main`. Describe the behavior before and after the change, list the checks you ran, and call out any untested GitLab behavior.

GitHub Actions runs the Python suite. A real GitLab Runner is still needed to verify job rules, credentials, artifacts, and merge protection.
