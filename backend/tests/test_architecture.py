"""Enforce the hard rule: only the time gate may touch the raw store."""
import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
ALLOWED = {APP / "data" / "time_gate.py", APP / "data" / "store.py",
           APP / "data" / "loaders.py", APP / "data" / "local_files.py", APP / "live" / "oanda.py", APP / "main.py"}  # main only wires up the store


def test_no_module_bypasses_the_time_gate():
    offenders = []
    for path in APP.rglob("*.py"):
        if path in ALLOWED:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            if any(n.endswith("store") or ".store" in n for n in names):
                offenders.append(str(path.relative_to(APP)))
    assert not offenders, f"Read data via get_data_as_of(), not the store: {offenders}"
