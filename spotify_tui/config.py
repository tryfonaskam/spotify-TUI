from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlparse

APP_NAME = "spotify_tui"

CONFIG_DIR = Path.home() / ".spotify_tui"
CONFIG_FILE = CONFIG_DIR / "config.json"
TOKENS_FILE = CONFIG_DIR / "tokens.json"

AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API_BASE = "https://api.spotify.com/v1"

DEFAULT_REDIRECT_URI = "http://127.0.0.1:8888/callback"
AUTH_TIMEOUT = 180

SCOPES = [
    "user-read-playback-state",
    "user-modify-playback-state",
    "user-read-currently-playing",
    "user-read-private",
    "user-read-email",
    "user-library-read",
    "playlist-read-private",
    "playlist-read-collaborative",
]

SETUP_HELP = """\
No Spotify Client ID found.

1. Open https://developer.spotify.com/dashboard and create an app.
2. In the app settings add this Redirect URI exactly:
       http://127.0.0.1:8888/callback
3. Copy the app's Client ID, then either:
       - set the environment variable SPOTIFY_CLIENT_ID, or
       - create {config_file} containing:
             {{"client_id": "YOUR_CLIENT_ID"}}
4. Run:  python -m spotify_tui
""".format(config_file=CONFIG_FILE)


def ensure_config_dir() -> Path:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    return CONFIG_DIR


def read_json(path: Path) -> dict:
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
            return data if isinstance(data, dict) else {}
    except (FileNotFoundError, ValueError, OSError):
        return {}


def write_json(path: Path, data: dict) -> None:
    ensure_config_dir()
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def load_credentials() -> tuple[str | None, str | None]:
    config = read_json(CONFIG_FILE)
    client_id = (
        str(config.get("client_id", "")).strip()
        or os.environ.get("SPOTIFY_CLIENT_ID", "").strip()
        or None
    )
    client_secret = (
        str(config.get("client_secret", "")).strip()
        or os.environ.get("SPOTIFY_CLIENT_SECRET", "").strip()
        or None
    )
    return client_id, client_secret


def save_credentials(client_id: str, client_secret: str | None) -> None:
    data = read_json(CONFIG_FILE)
    data["client_id"] = client_id.strip()
    if client_secret:
        data["client_secret"] = client_secret.strip()
    else:
        data.pop("client_secret", None)
    write_json(CONFIG_FILE, data)


def get_redirect_uri() -> str:
    return os.environ.get("SPOTIFY_REDIRECT_URI", "").strip() or DEFAULT_REDIRECT_URI


def get_redirect_port() -> int:
    parsed = urlparse(get_redirect_uri())
    return parsed.port or 8888


def get_redirect_host() -> str:
    parsed = urlparse(get_redirect_uri())
    return parsed.hostname or "127.0.0.1"


def get_redirect_path() -> str:
    parsed = urlparse(get_redirect_uri())
    return parsed.path or "/callback"
