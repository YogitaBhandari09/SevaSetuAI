"""Offline tests for scripts/update_mongodb_credentials.py (synthetic URIs only)."""

import builtins
import importlib.util
from pathlib import Path
from urllib.parse import parse_qsl, unquote_plus, urlsplit

from pymongo.uri_parser import parse_uri

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "update_mongodb_credentials.py"
SPEC = importlib.util.spec_from_file_location("update_mongodb_credentials", SCRIPT)
updater = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(updater)


def _load(monkeypatch, tmp_path: Path, mongodb_uri: str):
    repo = tmp_path / "repo"
    repo.mkdir()
    env = repo / ".env"
    env.write_text(
        "GEMINI_API_KEY=synthetic-not-real\n"
        "DATABASE_URL=postgresql+psycopg://u:p@localhost:5432/db\n"
        "LANGSMITH_PROJECT=SevaSetuAI\n"
        f"MONGODB_URI={mongodb_uri}\n"
        "MONGODB_DB=sevasetu_ai\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(updater, "ROOT", repo)
    monkeypatch.setattr(updater, "ENV_PATH", env)
    return env


def test_parses_malformed_atlas_uri_with_unescaped_at_in_password():
    parts = updater.parse_existing_uri(
        "mongodb+srv://sevasetu_user:p@ss/word@sevasetuai.xlmmxhx.mongodb.net/"
        "?retryWrites=true&w=majority&appName=Cluster0"
    )
    assert parts["scheme"] == "mongodb+srv"
    assert parts["hostport"] == "sevasetuai.xlmmxhx.mongodb.net"
    assert parts["path"] == "/"
    assert parts["query"] == "retryWrites=true&w=majority&appName=Cluster0"
    assert parts["username"] == "sevasetu_user"


def test_rejects_uri_without_identifiable_host():
    try:
        updater.parse_existing_uri("mongodb+srv://broken-hostinfo")
    except updater.CredentialSetupError as error:
        assert "fresh connection URI from MongoDB Atlas" in str(error)
    else:
        raise AssertionError("Expected CredentialSetupError")


def test_updates_only_mongodb_uri_and_encodes_credentials(monkeypatch, tmp_path, capsys):
    old_uri = (
        "mongodb+srv://sevasetu_user:old@pass@sevasetuai.xlmmxhx.mongodb.net/"
        "?retryWrites=true&w=majority&appName=Cluster0"
    )
    env = _load(monkeypatch, tmp_path, old_uri)
    new_password = "N3w@P/ss:w?rd#+%"
    monkeypatch.setattr(builtins, "input", lambda _prompt: "")
    monkeypatch.setattr(updater.getpass, "getpass", lambda _prompt: new_password)

    assert updater.main([]) == 0

    output = capsys.readouterr().out
    assert new_password not in output
    assert old_uri not in output
    assert "sevasetuai.xlmmxhx.mongodb.net" in output

    lines = env.read_text(encoding="utf-8").splitlines()
    new_uri = next(line.split("=", 1)[1] for line in lines if line.startswith("MONGODB_URI="))
    assert new_uri != old_uri
    assert "GEMINI_API_KEY=synthetic-not-real" in lines
    assert "DATABASE_URL=postgresql+psycopg://u:p@localhost:5432/db" in lines
    assert "LANGSMITH_PROJECT=SevaSetuAI" in lines
    assert "MONGODB_DB=sevasetu_ai" in lines

    parts = urlsplit(new_uri)
    assert parts.scheme == "mongodb+srv"
    assert parts.hostname == "sevasetuai.xlmmxhx.mongodb.net"
    assert parts.path == "/"
    assert dict(parse_qsl(parts.query)) == {
        "retryWrites": "true", "w": "majority", "appName": "Cluster0",
    }
    assert parts.username == "sevasetu_user"
    assert unquote_plus(parts.password) == new_password
    # RFC 3986 validation via pymongo (offline syntax check with non-SRV scheme)
    parsed = parse_uri(new_uri.replace("mongodb+srv://", "mongodb://", 1))
    assert parsed["username"] == "sevasetu_user"
    assert parsed["password"] == new_password

    backups = list((tmp_path / "SevaSetuAI_env_backups").glob(".env.backup-*"))
    assert len(backups) == 1
    assert old_uri in backups[0].read_text(encoding="utf-8")
