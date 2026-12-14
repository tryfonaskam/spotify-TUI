from __future__ import annotations

import base64
import hashlib
import secrets
import threading
import time
import webbrowser
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

import requests

from . import config


class AuthError(Exception):
    pass


@dataclass
class Tokens:
    access_token: str
    refresh_token: str | None
    expires_at: float
    token_type: str = "Bearer"
    scope: str = ""

    @classmethod
    def from_response(cls, data: dict) -> "Tokens":
        return cls(
            access_token=str(data["access_token"]),
            refresh_token=data.get("refresh_token"),
            expires_at=time.time() + float(data.get("expires_in", 3600)) - 30.0,
            token_type=str(data.get("token_type", "Bearer")),
            scope=str(data.get("scope", "")),
        )


class _CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != config.get_redirect_path():
            self.send_error(404)
            return
        self.server.result = parse_qs(parsed.query)  # type: ignore[attr-defined]
        self.server.event.set()  # type: ignore[attr-defined]
        body = (
            b"<!doctype html><html><head><title>Spotify TUI</title></head>"
            b"<body style='font-family:sans-serif;padding:2rem'>"
            b"<h2>Logged in</h2><p>You can close this window and return to the terminal.</p>"
            b"</body></html>"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def _code_verifier() -> str:
    return secrets.token_urlsafe(64)[:128]


def _code_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _post_token(payload: dict) -> Tokens:
    try:
        response = requests.post(
            config.TOKEN_URL,
            data=payload,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=30,
        )
    except requests.RequestException as exc:
        raise AuthError(f"Token request failed: {exc}") from exc
    if response.status_code != 200:
        try:
            detail = response.json()
        except ValueError:
            detail = response.text.strip() or response.reason
        raise AuthError(f"Token request failed ({response.status_code}): {detail}")
    return Tokens.from_response(response.json())


def run_pkce_flow(client_id: str, client_secret: str | None = None) -> Tokens:
    verifier = _code_verifier()
    challenge = _code_challenge(verifier)
    state = secrets.token_urlsafe(16)
    redirect_uri = config.get_redirect_uri()
    host = config.get_redirect_host()
    port = config.get_redirect_port()

    params = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "scope": " ".join(config.SCOPES),
        "state": state,
        "code_challenge_method": "S256",
        "code_challenge": challenge,
    }
    authorize_url = config.AUTHORIZE_URL + "?" + urlencode(params)

    try:
        server = ThreadingHTTPServer((host, port), _CallbackHandler)
    except OSError as exc:
        raise AuthError(
            f"Cannot start the local callback server on {host}:{port} ({exc}). "
            "Free that port or set SPOTIFY_REDIRECT_URI to a registered URI."
        ) from exc

    server.result = {}  # type: ignore[attr-defined]
    server.event = threading.Event()  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    print("\nOpening your browser to authorise Spotify...")
    if not webbrowser.open(authorize_url):
        print("Could not open a browser automatically. Open this URL manually:\n")
        print(authorize_url)

    deadline = time.time() + config.AUTH_TIMEOUT
    try:
        while not server.event.is_set() and time.time() < deadline:
            server.event.wait(0.25)
    finally:
        server.shutdown()
        server.server_close()

    if not server.event.is_set():
        raise AuthError("Timed out waiting for Spotify authorisation.")

    result = server.result
    if "error" in result:
        raise AuthError("Authorisation denied: " + result["error"][0])
    if result.get("state", [""])[0] != state:
        raise AuthError("State mismatch during authorisation (possible CSRF).")
    code = result.get("code", [""])[0]
    if not code:
        raise AuthError("No authorisation code was returned.")

    return _post_token(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": verifier,
            **({"client_secret": client_secret} if client_secret else {}),
        }
    )


def _load_tokens() -> Tokens | None:
    data = config.read_json(config.TOKENS_FILE)
    if not data or "access_token" not in data:
        return None
    try:
        return Tokens(
            access_token=str(data["access_token"]),
            refresh_token=data.get("refresh_token"),
            expires_at=float(data["expires_at"]),
            token_type=str(data.get("token_type", "Bearer")),
            scope=str(data.get("scope", "")),
        )
    except (KeyError, TypeError, ValueError):
        return None


def _save_tokens(tokens: Tokens) -> None:
    config.write_json(config.TOKENS_FILE, asdict(tokens))


class TokenManager:
    def __init__(self, client_id: str, client_secret: str | None = None) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self._tokens = _load_tokens()
        self._lock = threading.Lock()

    @property
    def tokens(self) -> Tokens | None:
        return self._tokens

    def get_token(self, force_refresh: bool = False) -> str:
        with self._lock:
            if self._tokens is None:
                self._tokens = run_pkce_flow(self.client_id, self.client_secret)
                _save_tokens(self._tokens)
            elif force_refresh or self._tokens.expires_at <= time.time():
                self._tokens = self._refresh(self._tokens)
                _save_tokens(self._tokens)
            return self._tokens.access_token

    def _refresh(self, tokens: Tokens) -> Tokens:
        if not tokens.refresh_token:
            return run_pkce_flow(self.client_id, self.client_secret)
        payload = {
            "grant_type": "refresh_token",
            "refresh_token": tokens.refresh_token,
            "client_id": self.client_id,
        }
        if self.client_secret:
            payload["client_secret"] = self.client_secret
        try:
            refreshed = _post_token(payload)
        except AuthError:
            return run_pkce_flow(self.client_id, self.client_secret)
        if not refreshed.refresh_token:
            refreshed.refresh_token = tokens.refresh_token
        return refreshed
