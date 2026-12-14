from __future__ import annotations

from typing import Any

import requests

from . import config
from .auth import TokenManager


class SpotifyError(Exception):
    def __init__(self, message: str, status: int | None = None, reason: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.reason = reason


class SpotifyClient:
    def __init__(self, tokens: TokenManager) -> None:
        self.tokens = tokens
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json"})

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json_body: dict | None = None,
        retry: bool = True,
    ) -> Any:
        token = self.tokens.get_token()
        url = config.API_BASE + path
        try:
            response = self.session.request(
                method,
                url,
                headers={"Authorization": f"Bearer {token}"},
                params=params,
                json=json_body,
                timeout=30,
            )
        except requests.RequestException as exc:
            raise SpotifyError(f"Network error: {exc}") from exc

        if response.status_code == 401 and retry:
            self.tokens.get_token(force_refresh=True)
            return self._request(method, path, params=params, json_body=json_body, retry=False)

        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After", "a few")
            raise SpotifyError(
                f"Rate limited by Spotify. Try again in {retry_after} seconds.", status=429
            )

        if response.status_code == 204 or not response.content:
            if response.ok:
                return None

        if not response.ok:
            message = response.text.strip() or f"HTTP {response.status_code}"
            reason = None
            try:
                payload = response.json()
                error = payload.get("error", payload)
                if isinstance(error, dict):
                    message = error.get("message", message)
                    reason = error.get("reason")
                else:
                    message = str(error)
            except ValueError:
                pass
            raise SpotifyError(message, status=response.status_code, reason=reason)

        try:
            return response.json()
        except ValueError:
            return None

    def me(self) -> dict:
        return self._request("GET", "/me") or {}

    def devices(self) -> list[dict]:
        data = self._request("GET", "/me/player/devices") or {}
        return data.get("devices", [])

    def playback_state(self) -> dict | None:
        return self._request("GET", "/me/player")

    def currently_playing(self) -> dict | None:
        return self._request("GET", "/me/player/currently-playing")

    def play(
        self,
        *,
        uris: list[str] | None = None,
        context_uri: str | None = None,
        offset_uri: str | None = None,
        position_ms: int | None = None,
    ) -> None:
        body: dict[str, Any] = {}
        if context_uri:
            body["context_uri"] = context_uri
        if uris:
            body["uris"] = uris
        if offset_uri:
            body["offset"] = {"uri": offset_uri}
        if position_ms is not None:
            body["position_ms"] = int(position_ms)
        self._request("PUT", "/me/player/play", json_body=body or None)

    def pause(self) -> None:
        self._request("PUT", "/me/player/pause")

    def next_track(self) -> None:
        self._request("POST", "/me/player/next")

    def previous_track(self) -> None:
        self._request("POST", "/me/player/previous")

    def seek(self, position_ms: int) -> None:
        self._request("PUT", "/me/player/seek", params={"position_ms": int(position_ms)})

    def set_volume(self, percent: int) -> None:
        self._request(
            "PUT", "/me/player/volume", params={"volume_percent": max(0, min(100, int(percent)))}
        )

    def set_shuffle(self, enabled: bool) -> None:
        self._request("PUT", "/me/player/shuffle", params={"state": "true" if enabled else "false"})

    def set_repeat(self, state: str) -> None:
        self._request("PUT", "/me/player/repeat", params={"state": state})

    def transfer(self, device_id: str, play: bool = False) -> None:
        self._request(
            "PUT", "/me/player", json_body={"device_ids": [device_id], "play": bool(play)}
        )

    def _paged(
        self,
        path: str,
        *,
        params: dict | None = None,
        limit: int = 50,
        max_items: int = 2000,
    ) -> list[dict]:
        items: list[dict] = []
        offset = 0
        while True:
            query = dict(params or {})
            query.update({"limit": limit, "offset": offset})
            data = self._request("GET", path, params=query) or {}
            batch = data.get("items", [])
            items.extend(batch)
            offset += limit
            if not data.get("next") or not batch or offset >= max_items:
                break
        return items

    def playlists(self, limit: int = 50) -> list[dict]:
        return self._paged("/me/playlists", limit=limit)

    def playlist_tracks(self, playlist_id: str, limit: int = 50) -> list[dict]:
        return self._paged(f"/playlists/{playlist_id}/items", limit=limit)

    def albums(self, limit: int = 50) -> list[dict]:
        return self._paged("/me/albums", limit=limit)

    def search(self, query: str, types: str = "track,album,playlist", limit: int = 10) -> dict:
        capped = max(1, min(limit, 10))
        return (
            self._request(
                "GET",
                "/search",
                params={"q": query, "type": types, "limit": capped},
            )
            or {}
        )
