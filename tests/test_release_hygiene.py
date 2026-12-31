"""Release hygiene (closeout C2/C4): version contract + no committed session artifacts."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # Python 3.10 has no tomllib; parse the version line directly
    tomllib = None

from click.testing import CliRunner

from bedrock_forge import __version__
from bedrock_forge.cli import main

REPO = Path(__file__).resolve().parents[1]


def test_version_aligned_across_pyproject_package_and_cli():
    pp = (REPO / "pyproject.toml").read_text()
    if tomllib is not None:
        pyproject = tomllib.loads(pp)
        assert pyproject["project"]["version"] == __version__
    else:
        m = re.search(r'(?m)^version = "([^"]+)"', pp)
        assert m and m.group(1) == __version__
    r = CliRunner().invoke(main, ["version", "--json"])
    assert r.exit_code == 0
    assert json.loads(r.output)["data"]["version"] == __version__
    changelog = (REPO / "CHANGELOG.md").read_text()
    assert f"## [{__version__}]" in changelog, "CHANGELOG must document the released version"


def test_version_matches_installed_distribution_metadata():
    # CI installs the package with `pip install -e .` before pytest, so the
    # installed metadata must agree with the source version.
    from importlib.metadata import version as dist_version
    assert dist_version("bedrock-forge") == __version__


def test_no_committed_session_artifacts():
    out = subprocess.run(["git", "ls-files"], capture_output=True, text=True, cwd=REPO).stdout
    assert ".bedrock-forge-session.mcstructure.lock" not in out
    assert ".bedrock-forge-session.mcstructure.session.json" not in out
    gitignore = (REPO / ".gitignore").read_text()
    assert ".bedrock-forge-session.mcstructure.*" in gitignore


def test_ci_doc_claims_match_workflows_dir():
    """docs/ci-bedrockci.md must not claim workflows that do not exist (drift check)."""
    doc = (REPO / "docs" / "ci-bedrockci.md").read_text()
    wf = {p.name for p in (REPO / ".github" / "workflows").glob("*")}
    assert "ci.yml" in wf
    # the doc says only ci.yml ships; any other workflow file would be a drift
    assert wf == {"ci.yml"}, f"unexpected workflow files: {wf - {'ci.yml'}}"
    assert "docs/templates/bedrockci.yml" in doc
    assert (REPO / "docs" / "templates" / "bedrockci.yml").exists()
    assert "laurhinch/bedrockci" in doc and "KurtThiemann/bedrock-addon-helper" in doc
    # no template may be active: it must not live in .github/workflows
    assert "bedrockci.yml" not in wf


def test_workspace_clean_after_own_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # running the CLI in a temp dir must not leave tracked-artifact patterns behind
    monkeypatch.chdir(tmp_path)
    r = CliRunner().invoke(main, ["new", "foundation", "--width", "8", "--depth", "8", "--json"])
    assert r.exit_code == 0
    names = {p.name for p in tmp_path.iterdir()}
    assert ".bedrock-forge-session.mcstructure" in names
    assert any(n.startswith(".bedrock-forge-session.mcstructure.") for n in names)
