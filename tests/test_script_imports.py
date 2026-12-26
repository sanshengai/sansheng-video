"""Scripts must import when loaded by path from another directory, as external callers and tests do."""
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
LOAD = (
    "import importlib.util, sys\n"
    "spec = importlib.util.spec_from_file_location('loaded_by_path', sys.argv[1])\n"
    "mod = importlib.util.module_from_spec(spec); sys.modules['loaded_by_path'] = mod\n"
    "spec.loader.exec_module(mod)\n"
)
USES_DELIVERY = sorted(
    p.name for p in SCRIPTS.glob("*.py") if "\nimport export_web_delivery" in p.read_text(encoding="utf-8")
)


def load(path, cwd):
    return subprocess.run([sys.executable, "-c", LOAD, str(path)], cwd=cwd, capture_output=True, text=True, timeout=60)


def test_the_guard_covers_real_scripts():
    assert "assemble_edl.py" in USES_DELIVERY


@pytest.mark.parametrize("name", USES_DELIVERY)
def test_script_loads_from_another_directory(name, tmp_path):
    result = load(SCRIPTS / name, tmp_path)
    assert result.returncode == 0, result.stderr[-600:]


def test_the_probe_rejects_a_bare_sibling_import(tmp_path):
    (tmp_path / "pkg").mkdir()
    bad = tmp_path / "pkg" / "bad.py"
    bad.write_text("import export_web_delivery\n", encoding="utf-8")
    result = load(bad, tmp_path)
    assert result.returncode != 0 and "ModuleNotFoundError" in result.stderr
