"""Run dip-inspection overlay chart regressions in PR CI."""

import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js required")
def test_dip_overlay_javascript():
    suite = Path(__file__).parent / "dip_overlay.test.cjs"
    result = subprocess.run(
        ["node", "--test", str(suite)], capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js required")
def test_share_detail_link_javascript():
    suite = Path(__file__).parent / "share_detail.test.cjs"
    result = subprocess.run(
        ["node", "--test", str(suite)], capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
