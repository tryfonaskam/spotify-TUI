from __future__ import annotations

import getpass
import sys

from .api import SpotifyClient
from .app import SpotifyApp
from .auth import AuthError, TokenManager
from .config import CONFIG_FILE, SETUP_HELP, get_redirect_uri, load_credentials, save_credentials


def run_setup(existing_id: str | None, existing_secret: str | None) -> tuple[str, str | None]:
    print("\n" + "=" * 64)
    print("  Spotify TUI setup")
    print("  Create an app at https://developer.spotify.com/dashboard")
    print(f"  Add this Redirect URI exactly: {get_redirect_uri()}")
    print("=" * 64)

    default_id = existing_id or ""
    while True:
        label = f"Paste Client ID [{default_id}]: " if default_id else "Paste Client ID: "
        client_id = input(label).strip() or default_id
        if client_id:
            break
        print("Client ID is required.")

    secret = getpass.getpass("Paste Client Secret (hidden, Enter to skip): ").strip()
    if not secret and existing_secret:
        secret = existing_secret

    save_credentials(client_id, secret or None)
    print(f"Saved credentials to {CONFIG_FILE}\n")
    return client_id, secret or None


def main() -> int:
    args = sys.argv[1:]
    force_setup = any(arg in ("--setup", "-s") for arg in args)

    client_id, client_secret = load_credentials()
    first_run = not CONFIG_FILE.exists()
    interactive = sys.stdin.isatty()

    if force_setup or client_id is None or (interactive and first_run):
        try:
            client_id, client_secret = run_setup(client_id, client_secret)
        except (EOFError, KeyboardInterrupt):
            print("\nSetup cancelled.")
            return 1

    if client_id is None:
        print(SETUP_HELP)
        return 1

    manager = TokenManager(client_id, client_secret)
    try:
        manager.get_token()
    except AuthError as exc:
        print(f"\nAuthentication failed: {exc}\n")
        return 1

    SpotifyApp(SpotifyClient(manager)).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
