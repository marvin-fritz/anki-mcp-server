from pathlib import Path


ROOT = Path(__file__).parents[1]


def test_public_root_contains_required_files():
    required = {
        ".gitignore",
        "LICENSE",
        "README.md",
        "anki_client.py",
        "config.py",
        "models.py",
        "requirements.txt",
        "server.py",
        "tests",
    }
    assert required <= {path.name for path in ROOT.iterdir()}


def test_public_files_contain_no_local_user_path():
    checked = [ROOT / "README.md"] + list(ROOT.glob("*.py"))
    checked += list((ROOT / "tests").glob("*.py"))
    local_home = str(Path.home())
    for path in checked:
        assert local_home not in path.read_text(encoding="utf-8")


def test_readme_uses_public_paths_and_mentions_license():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "/ABSOLUTER/PFAD/anki-mcp-server" in readme
    assert "/Users/" not in readme
    assert "MIT" in readme
    assert "Alpha Anki Basic" in readme


def test_mit_license_and_ignore_rules_exist():
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in license_text
    assert "Copyright (c) 2026 marvin-fritz" in license_text
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in (
        ".DS_Store",
        ".venv/",
        "__pycache__/",
        ".pytest_cache/",
        ".env",
        ".superpowers/",
    ):
        assert pattern in ignore
