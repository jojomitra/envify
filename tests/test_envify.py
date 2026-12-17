from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
import uuid
from pathlib import Path

from envify.cli import main, run
from envify.render import flag_labels
from envify.scan import scan

FIXTURE_DOTENV = """\
DATABASE_URL=postgres://user:pass@localhost/app
API_KEY=super-secret-api-key
UNUSED_DOTENV=never-read-anywhere
"""

FIXTURE_EXAMPLE = """\
DATABASE_URL=
API_KEY=
EXAMPLE_ONLY=
"""

FIXTURE_PY = """\
import os

database = os.environ["DATABASE_URL"]
api = os.getenv("API_KEY", "local-dev-key")
py_only = os.environ.get("PY_ONLY", "fallback")
"""

FIXTURE_TS = """\
export const db = process.env.DATABASE_URL;
const jsOnly = process.env["JS_ONLY"];
const vite = import.meta.env.VITE_URL || "http://localhost:3000";
"""

FIXTURE_JS = """\
module.exports = { db: process.env.DATABASE_URL };
"""

FIXTURE_COMPOSE = """\
services:
  app:
    image: example/app:latest
    environment:
      - DATABASE_URL=${DATABASE_URL}
      - API_KEY=${API_KEY}
      - PY_ONLY=${PY_ONLY:-default}
      - COMPOSE_ONLY=value
"""

FIXTURE_WORKFLOW = """\
name: ci
on: [push]

jobs:
  test:
    runs-on: ubuntu-latest
    env:
      DATABASE_URL: ${{ secrets.DATABASE_URL }}
      CI_FLAG: "1"
    steps:
      - run: echo ${{ secrets.SECRET_ONLY }} ${{ vars.DEPLOY_REGION }}
"""


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _build_project(root: Path) -> None:
    _write(root, ".env", FIXTURE_DOTENV)
    _write(root, ".env.example", FIXTURE_EXAMPLE)
    _write(root, "app.py", FIXTURE_PY)
    _write(root, "web/app.ts", FIXTURE_TS)
    _write(root, "web/index.js", FIXTURE_JS)
    _write(root, "docker-compose.yml", FIXTURE_COMPOSE)
    _write(root, ".github/workflows/ci.yml", FIXTURE_WORKFLOW)


def _var(result, name: str):
    for variable in result.variables:
        if variable.name == name:
            return variable
    raise AssertionError(f"variable {name!r} not found in {[v.name for v in result.variables]}")


def _kinds(variable) -> set[str]:
    return {occ.kind for occ in variable.occurrences}


class EnvifyTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def paths(self) -> tuple[Path, Path]:
        return self.root / "envify.json", self.root / "envify.html"


class ScanCoverageTests(EnvifyTestBase):
    def setUp(self) -> None:
        super().setUp()
        _build_project(self.root)
        self.result = scan(self.root)

    def test_every_source_kind_is_discovered(self) -> None:
        expected = {
            "code_js", "code_py", "dotenv",
            "compose_env", "compose_interp",
            "gha_env", "gha_secret", "gha_var",
        }
        seen = {occ.kind for var in self.result.variables for occ in var.occurrences}
        self.assertEqual(expected, seen)

    def test_scans_expected_files(self) -> None:
        # .env, .env.example, app.py, app.ts, index.js, docker-compose.yml, ci.yml
        self.assertEqual(7, self.result.files_scanned)

    def test_js_and_ts_reads(self) -> None:
        db = _var(self.result, "DATABASE_URL")
        self.assertIn("code_js", _kinds(db))
        self.assertTrue(any(o.path == "web/app.ts" for o in db.occurrences if o.kind == "code_js"))

        js_only = _var(self.result, "JS_ONLY")
        self.assertEqual({"code_js"}, _kinds(js_only))

        vite = _var(self.result, "VITE_URL")
        self.assertEqual({"code_js"}, _kinds(vite))

    def test_python_ast_reads_and_defaults(self) -> None:
        db = _var(self.result, "DATABASE_URL")
        py_db = [o for o in db.occurrences if o.kind == "code_py"]
        self.assertEqual(1, len(py_db))
        self.assertFalse(py_db[0].is_defaulted)

        api = [o for o in _var(self.result, "API_KEY").occurrences if o.kind == "code_py"]
        self.assertTrue(api and api[0].is_defaulted)

        py_only = [o for o in _var(self.result, "PY_ONLY").occurrences if o.kind == "code_py"]
        self.assertTrue(py_only and py_only[0].is_defaulted)

    def test_dotenv_and_example_files(self) -> None:
        paths = {o.path for o in _var(self.result, "DATABASE_URL").occurrences if o.kind == "dotenv"}
        self.assertEqual({".env", ".env.example"}, paths)

        example_only = _var(self.result, "EXAMPLE_ONLY")
        self.assertEqual({"dotenv"}, _kinds(example_only))
        self.assertEqual({".env.example"}, {o.path for o in example_only.occurrences})

        has_values = {o.path: o.has_value for o in _var(self.result, "DATABASE_URL").occurrences if o.kind == "dotenv"}
        self.assertTrue(has_values[".env"])
        self.assertFalse(has_values[".env.example"])

    def test_compose_env_and_interpolation(self) -> None:
        compose_only = _var(self.result, "COMPOSE_ONLY")
        self.assertEqual({"compose_env"}, _kinds(compose_only))

        py_only = _var(self.result, "PY_ONLY")
        interp = [o for o in py_only.occurrences if o.kind == "compose_interp"]
        self.assertTrue(interp and interp[0].is_defaulted)
        self.assertIn("compose_env", _kinds(py_only))

        db = _var(self.result, "DATABASE_URL")
        self.assertEqual({"compose_env", "compose_interp"}, _kinds(db) & {"compose_env", "compose_interp"})

    def test_workflow_secrets_vars_and_env(self) -> None:
        db = _var(self.result, "DATABASE_URL")
        self.assertEqual({"gha_env", "gha_secret"}, _kinds(db) & {"gha_env", "gha_secret"})

        self.assertEqual({"gha_secret"}, _kinds(_var(self.result, "SECRET_ONLY")))
        self.assertEqual({"gha_var"}, _kinds(_var(self.result, "DEPLOY_REGION")))

        ci_flag = _var(self.result, "CI_FLAG")
        self.assertEqual({"gha_env"}, _kinds(ci_flag))
        self.assertTrue(ci_flag.occurrences[0].has_value)


class DriftFlagTests(EnvifyTestBase):
    def setUp(self) -> None:
        super().setUp()
        _build_project(self.root)
        self.result = scan(self.root)

    def test_fully_linked_variable_is_clean(self) -> None:
        self.assertEqual((), flag_labels(_var(self.result, "DATABASE_URL").flags))
        self.assertEqual((), flag_labels(_var(self.result, "API_KEY").flags))

    def test_missing_in_example(self) -> None:
        for name in ("PY_ONLY", "JS_ONLY", "VITE_URL", "COMPOSE_ONLY", "UNUSED_DOTENV"):
            flags = _var(self.result, name).flags
            self.assertTrue(flags.missing_in_example, name)

        # Present only in .env.example, and fully linked variables, are not missing.
        self.assertFalse(_var(self.result, "EXAMPLE_ONLY").flags.missing_in_example)
        self.assertFalse(_var(self.result, "DATABASE_URL").flags.missing_in_example)

    def test_unused_in_code(self) -> None:
        for name in ("COMPOSE_ONLY", "UNUSED_DOTENV", "EXAMPLE_ONLY"):
            flags = _var(self.result, name).flags
            self.assertTrue(flags.unused_in_code, name)

        for name in ("DATABASE_URL", "API_KEY", "PY_ONLY", "JS_ONLY"):
            self.assertFalse(_var(self.result, name).flags.unused_in_code, name)

    def test_gha_secret_unreferenced(self) -> None:
        self.assertTrue(_var(self.result, "SECRET_ONLY").flags.gha_secret_unreferenced)
        # Referenced outside secrets too, so not flagged.
        self.assertFalse(_var(self.result, "DATABASE_URL").flags.gha_secret_unreferenced)
        self.assertFalse(_var(self.result, "DEPLOY_REGION").flags.gha_secret_unreferenced)
        self.assertFalse(_var(self.result, "CI_FLAG").flags.gha_secret_unreferenced)

    def test_check_failures(self) -> None:
        self.assertEqual(("JS_ONLY", "VITE_URL"), self.result.check_failures)


class CheckExitCodeTests(EnvifyTestBase):
    def test_check_fails_with_unprovisioned_reads(self) -> None:
        _build_project(self.root)
        json_path, html_path = self.paths()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(self.root), "--json", str(json_path), "--html", str(html_path), "--check"])
        self.assertEqual(1, code)
        self.assertTrue(json_path.is_file())
        self.assertTrue(html_path.is_file())
        self.assertIn("check FAIL", out.getvalue())

    def test_check_passes_when_provisioned(self) -> None:
        _write(self.root, "app.py", (
            "import os\n"
            "a = os.environ['PROVISIONED']\n"
            "b = os.getenv('OPTIONAL_THING', 'fallback')\n"
        ))
        _write(self.root, ".env.example", "PROVISIONED=\n")
        result = scan(self.root)
        self.assertEqual((), result.check_failures)

        json_path, html_path = self.paths()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(self.root), "--json", str(json_path), "--html", str(html_path), "--check"])
        self.assertEqual(0, code)
        self.assertIn("check ok", out.getvalue())

    def test_run_default_exit_without_check_is_zero(self) -> None:
        _build_project(self.root)
        json_path, html_path = self.paths()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run(self.root, json_path, html_path, False)
        self.assertEqual(0, code)

    def test_report_json_shape(self) -> None:
        _build_project(self.root)
        json_path, html_path = self.paths()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            run(self.root, json_path, html_path, False)
        report = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual("0.1", report["schema_version"])
        self.assertFalse(report["check"]["ok"])
        self.assertEqual(["JS_ONLY", "VITE_URL"], report["check"]["failures"])
        names = {v["name"] for v in report["variables"]}
        self.assertIn("DATABASE_URL", names)
        db = next(v for v in report["variables"] if v["name"] == "DATABASE_URL")
        self.assertEqual(
            {"kind", "path", "line", "has_value", "is_defaulted"},
            set(db["occurrences"][0]),
        )


class CanaryLeakTests(EnvifyTestBase):
    def test_no_assigned_value_ever_leaks(self) -> None:
        core = "CANARY" + uuid.uuid4().hex
        dotenv_value = f"sk_{core}_dotenv"
        py_default = f"py_{core}_default"
        js_fallback = f"js_{core}_fallback"
        compose_value = f"compose_{core}_value"
        interp_default = f"interp_{core}_default"
        gha_value = f"gha_{core}_value"

        _write(self.root, ".env", f"DOTENV_CANARY={dotenv_value}\n")
        _write(self.root, "app.py", (
            "import os\n"
            f"value = os.getenv('PY_CANARY', '{py_default}')\n"
        ))
        _write(self.root, "web/app.ts", (
            f"export const v = process.env.JS_CANARY || '{js_fallback}';\n"
        ))
        _write(self.root, "docker-compose.yml", (
            "services:\n"
            "  app:\n"
            "    environment:\n"
            f"      COMPOSE_CANARY: {compose_value}\n"
            f"      - INTERP_CANARY=${{INTERP_CANARY:-{interp_default}}}\n"
        ))
        _write(self.root, ".github/workflows/ci.yml", (
            "name: ci\n"
            "on: [push]\n"
            "jobs:\n"
            "  test:\n"
            "    runs-on: ubuntu-latest\n"
            "    env:\n"
            f"      GHA_CANARY: {gha_value}\n"
            "    steps:\n"
            "      - run: echo hi\n"
        ))

        result = scan(self.root)
        found = {v.name for v in result.variables}
        for name in ("DOTENV_CANARY", "PY_CANARY", "JS_CANARY", "COMPOSE_CANARY", "INTERP_CANARY", "GHA_CANARY"):
            self.assertIn(name, found)

        json_path, html_path = self.paths()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run(self.root, json_path, html_path, False)
        self.assertEqual(0, code)

        blobs = {
            "json": json_path.read_text(encoding="utf-8"),
            "html": html_path.read_text(encoding="utf-8"),
            "stdout": out.getvalue(),
            "stderr": err.getvalue(),
            "repr": repr(result),
        }
        sentinels = (dotenv_value, py_default, js_fallback, compose_value, interp_default, gha_value)
        for label, blob in blobs.items():
            self.assertNotIn(core, blob, f"canary core leaked into {label}")
            for sentinel in sentinels:
                self.assertNotIn(sentinel, blob, f"sentinel {sentinel!r} leaked into {label}")

        # Sanity: variable names and file paths are still reported.
        self.assertIn("DOTENV_CANARY", blobs["json"])
        self.assertIn("app.py", blobs["html"])


if __name__ == "__main__":
    unittest.main()
