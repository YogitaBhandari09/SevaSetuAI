"""Safely replace the MongoDB credentials in the root .env file.

Reads only MONGODB_URI from .env, preserves the cluster hostname, path, and
query parameters, encodes the new username/password with urllib.parse.quote_plus,
and updates ONLY the MONGODB_URI line. A timestamped backup of .env is created
outside the repository before any modification.

Never prints the connection URI, username, or password, and never logs secrets.

Usage:
    python scripts/update_mongodb_credentials.py --inspect
    python scripts/update_mongodb_credentials.py
"""

import argparse
import getpass
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus, unquote_plus

ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"
SCHEME_RE = re.compile(r"^(mongodb(?:\+srv)?)://", re.IGNORECASE)
HOSTPORT_RE = re.compile(
    r"(?P<host>\[[0-9A-Fa-f:]+\]|[^/@:?#\s]+)(?::(?P<port>\d{1,5}))?(?=/|\?|#|$)"
)
HOSTNAME_RE = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*$"
)
SAFE_RAW_USERNAME_RE = re.compile(r"^[A-Za-z0-9._~%+-]+$")
SENSITIVE_URI_RE = re.compile(r"mongodb(?:\+srv)?://\S+", re.IGNORECASE)


class CredentialSetupError(Exception):
    """Raised when the existing URI cannot be safely interpreted."""


def sanitize(message: object) -> str:
    """Remove any URI-like text from diagnostics."""
    return SENSITIVE_URI_RE.sub("[REDACTED_MONGODB_URI]", str(message))


def read_env_lines(path: Path) -> tuple[list[str], str]:
    raw = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in raw else "\n"
    return raw.splitlines(), newline


def get_mongodb_uri_value(lines: list[str]) -> str | None:
    for line in lines:
        if re.match(r"^\s*MONGODB_URI\s*=", line):
            value = line.split("=", 1)[1].strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1].strip()
            return value
    return None


def _host_candidates(rest: str, scheme: str) -> list[tuple[int, int, str, str]]:
    """Rank '@' boundaries that could precede a real MongoDB cluster hostport.

    Returns (tier, at_pos, hostport, remainder) ordered from the last '@' to the
    first. Tier 0 is an Atlas `.mongodb.net` host under `mongodb+srv://`; tier 1 is
    any other plausible dotted hostname or localhost. A strict path check avoids
    mistaking unescaped '@' characters inside a malformed password for a host.
    """
    candidates: list[tuple[int, int, str, str]] = []
    for at_pos in range(len(rest) - 1, -1, -1):
        if rest[at_pos] != "@":
            continue
        match = HOSTPORT_RE.match(rest, at_pos + 1)
        if not match:
            continue
        host = match.group("host")
        port = match.group("port")
        bare_host = host[1:-1] if host.startswith("[") else host
        ipv6_ok = host.startswith("[") and host.endswith("]") and ":" in bare_host
        if not ipv6_ok and not HOSTNAME_RE.fullmatch(bare_host):
            continue
        if not ipv6_ok and "." not in bare_host and bare_host != "localhost":
            continue
        if port is not None and not 1 <= int(port) <= 65535:
            continue
        remainder = rest[match.end():]
        if "@" in remainder.split("?", 1)[0]:
            continue
        tier = 0 if (scheme == "mongodb+srv" and bare_host.lower().endswith(".mongodb.net")) else 1
        hostport = f"{host}:{port}" if port else host
        candidates.append((tier, at_pos, hostport, remainder))
    return candidates


def parse_existing_uri(raw_uri: str) -> dict[str, object]:
    """Extract structural parts of an existing (possibly malformed) Atlas URI.

    Raises CredentialSetupError when the cluster hostname cannot be reliably
    identified; never returns or prints credentials.
    """
    raw_uri = (raw_uri or "").strip()
    scheme_match = SCHEME_RE.match(raw_uri)
    if not scheme_match:
        raise CredentialSetupError(
            "MONGODB_URI does not start with 'mongodb+srv://' or 'mongodb://'. "
            "Please copy a fresh connection URI from MongoDB Atlas."
        )

    scheme = scheme_match.group(1).lower()
    rest = raw_uri[scheme_match.end():]
    candidates = _host_candidates(rest, scheme)
    if not candidates:
        raise CredentialSetupError(
            "Could not reliably identify the MongoDB cluster hostname in MONGODB_URI. "
            "Please copy a fresh connection URI from MongoDB Atlas rather than guessing."
        )

    best_tier = min(item[0] for item in candidates)
    _, chosen_at, chosen_hostport, remainder = next(
        item for item in candidates if item[0] == best_tier
    )
    if "?" in remainder:
        path, query = remainder.split("?", 1)
    else:
        path, query = remainder, ""

    userinfo = rest[:chosen_at]
    detected_username: str | None = None
    if ":" in userinfo:
        raw_username = userinfo.split(":", 1)[0]
        if raw_username and SAFE_RAW_USERNAME_RE.fullmatch(raw_username):
            decoded = unquote_plus(raw_username)
            if decoded and quote_plus(decoded) == raw_username:
                detected_username = decoded

    return {
        "scheme": scheme,
        "hostport": chosen_hostport,
        "path": path,
        "query": query,
        "username": detected_username,
        "has_userinfo": ":" in userinfo,
    }


def validate_candidate_uri(candidate: str) -> None:
    """Validate userinfo/host syntax offline without triggering SRV DNS lookup."""
    from pymongo.errors import PyMongoError
    from pymongo.uri_parser import parse_uri

    # Downgrade +srv only for local syntax validation to avoid a DNS SRV query.
    offline_uri = re.sub(r"^mongodb\+srv://", "mongodb://", candidate, count=1, flags=re.I)
    try:
        parse_uri(offline_uri)
    except PyMongoError as error:
        raise CredentialSetupError(
            f"Reconstructed MongoDB URI failed validation: {sanitize(error)}"
        ) from None


def build_uri(parts: dict[str, object], username: str, password: str) -> str:
    encoded_user = quote_plus(username)
    encoded_pass = quote_plus(password)
    candidate = (
        f"{parts['scheme']}://{encoded_user}:{encoded_pass}@"
        f"{parts['hostport']}{parts['path']}"
    )
    if parts["query"]:
        candidate += f"?{parts['query']}"
    validate_candidate_uri(candidate)
    return candidate


def make_backup(env_path: Path) -> Path:
    backup_dir = ROOT.parent / "SevaSetuAI_env_backups"
    try:
        outside_repo = not backup_dir.resolve().is_relative_to(ROOT.resolve())
    except OSError:
        outside_repo = False
    if not outside_repo:
        backup_dir = Path.home() / "SevaSetuAI_env_backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / f".env.backup-{datetime.now():%Y%m%d-%H%M%S}"
    counter = 1
    while backup_path.exists():
        backup_path = backup_dir / f".env.backup-{datetime.now():%Y%m%d-%H%M%S}-{counter}"
        counter += 1
    shutil.copy2(env_path, backup_path)
    try:
        os.chmod(backup_path, 0o600)
    except OSError:
        pass
    return backup_path


def write_uri(env_path: Path, lines: list[str], newline: str, uri: str) -> None:
    updated = False
    new_lines: list[str] = []
    for line in lines:
        if not updated and re.match(r"^\s*MONGODB_URI\s*=", line):
            indent = line[: len(line) - len(line.lstrip())]
            new_lines.append(f"{indent}MONGODB_URI={uri}")
            updated = True
        else:
            new_lines.append(line)
    if not updated:
        new_lines.append(f"MONGODB_URI={uri}")

    content = newline.join(new_lines) + newline
    temp_path = env_path.parent / f".env.tmp-{os.getpid()}"
    try:
        temp_path.write_bytes(content.encode("utf-8"))
        os.replace(temp_path, env_path)
    finally:
        if temp_path.exists():
            temp_path.unlink()


def inspect_uri(parts: dict[str, object]) -> None:
    print("Sanitized MONGODB_URI inspection (no credentials displayed):")
    print(f"  scheme: {parts['scheme']}")
    print(f"  cluster host: {parts['hostport']}")
    print(f"  path: {parts['path'] or '(empty)'}")
    print(f"  query keys: {sorted(k for k, _ in (p.split('=', 1)[0] for p in str(parts['query']).split('&') if p))}")
    print(f"  username detected: {parts['username'] is not None}")
    print(f"  userinfo present: {parts['has_userinfo']}")


def prompt_credentials(parts: dict[str, object]) -> tuple[str, str]:
    detected = parts["username"]
    if detected:
        username_input = input(
            "New MongoDB Atlas username [Enter to keep detected username]: "
        ).strip()
        username = detected if not username_input else username_input
    else:
        username = ""
        while not username:
            username = input("MongoDB Atlas username: ").strip()
        if not SAFE_RAW_USERNAME_RE.fullmatch(username):
            raise CredentialSetupError(
                "Username contains characters that cannot be safely encoded. "
                "Use the exact database username shown in MongoDB Atlas."
            )

    for attempt in range(1, 4):
        password = getpass.getpass("New MongoDB Atlas password (hidden): ")
        if not password:
            print("Password cannot be empty. Please try again.")
            continue
        confirm = getpass.getpass("Confirm new password (hidden): ")
        if password != confirm:
            print("Passwords did not match. No changes have been made. Please try again.")
            continue
        return username, password
    raise CredentialSetupError("Password entry cancelled after 3 attempts; .env was not modified.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Update only MONGODB_URI credentials in the root .env file."
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="Print sanitized URI structure only; do not prompt or modify .env.",
    )
    args = parser.parse_args(argv)

    if not ENV_PATH.is_file():
        print(f"ERROR: Root .env file not found at {ENV_PATH}", file=sys.stderr)
        return 1

    lines, newline = read_env_lines(ENV_PATH)
    raw_uri = get_mongodb_uri_value(lines)
    if raw_uri is None or not raw_uri:
        print(
            "ERROR: MONGODB_URI is missing or empty in .env. "
            "Copy a fresh connection URI from MongoDB Atlas into .env first.",
            file=sys.stderr,
        )
        return 1

    try:
        parts = parse_existing_uri(raw_uri)
    except CredentialSetupError as error:
        print(f"ERROR: {sanitize(error)}", file=sys.stderr)
        return 1

    if args.inspect:
        inspect_uri(parts)
        return 0

    try:
        username, password = prompt_credentials(parts)
        candidate = build_uri(parts, username, password)
    except CredentialSetupError as error:
        print(f"ERROR: {sanitize(error)}", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\nCancelled; .env was not modified.")
        return 1

    backup_path = make_backup(ENV_PATH)
    print(f"Backup created outside repository: {backup_path}")
    write_uri(ENV_PATH, lines, newline, candidate)
    print(
        "Updated only MONGODB_URI in .env. "
        f"Cluster host '{parts['hostport']}' and query parameters were preserved; "
        "all other environment variables are unchanged."
    )
    print("Keep the backup private and delete it once you no longer need it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
