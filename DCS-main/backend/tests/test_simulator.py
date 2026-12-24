"""La page du simulateur CUPPS doit rester du JavaScript valide (une apostrophe l'a déjà cassée)."""
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[2] / "tools" / "cupps_sim"


@pytest.fixture(autouse=True)
def fresh_flight():  # ce test n'a pas besoin de la stack
    yield


def test_panel_script_is_valid_javascript(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node absent")
    sys.path.insert(0, str(SIM))
    try:
        import cupps_sim
    finally:
        sys.path.remove(str(SIM))
    js = re.search(r"<script>(.*)</script>", cupps_sim.PANEL_HTML, re.S).group(1)
    f = tmp_path / "panel.js"
    f.write_text(js, encoding="utf-8")
    r = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
