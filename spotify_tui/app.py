from __future__ import annotations

import asyncio

from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.widgets import DataTable, Footer, Header, Input, Select, TabbedContent, TabPane

from .api import SpotifyClient, SpotifyError
from .widgets import NowPlayingBar, ms_to_clock


def _text(value: object) -> str:
    return "" if value is None else str(value)


class SpotifyApp(App):
    CSS_PATH = "styles.tcss"
    TITLE = "Spotify TUI"
    SUB_TITLE = "loading your library…"

    BINDINGS = [
        Binding("space", "toggle_play", "Play/Pause"),
        Binding("left", "previous_track", "Prev", priority=True),
        Binding("right", "next_track", "Next", priority=True),
        Binding("o", "volume_down", "Vol -"),
        Binding("p", "volume_up", "Vol +"),
        Binding("comma", "seek_back", "Seek -10s", show=False),
        Binding("full_stop", "seek_forward", "Seek +10s", show=False),
        Binding("s", "toggle_shuffle", "Shuffle"),
        Binding("r", "cycle_repeat", "Repeat"),
        Binding("slash", "focus_search", "Search"),
        Binding("escape", "focus_library", "Back"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, client: SpotifyClient) -> None:
        super().__init__()
        self.client = client
        self._state: dict | None = None
        self._current_playlist: str | None = None
        self._playlist_ids: dict[str, str] = {}
        self._track_uris: dict[str, str] = {}
        self._search_items: dict[str, tuple[str, str]] = {}
        self._search_rows: list[dict] = []
        self._search_timer = None
        self._syncing_filter = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with TabbedContent(initial="tab-library"):
            with TabPane("Library", id="tab-library"):
                with Horizontal(id="library-body"):
                    yield DataTable(id="playlists", cursor_type="row")
                    yield DataTable(id="tracks", cursor_type="row")
            with TabPane("Search", id="tab-search"):
                with Horizontal(id="search-controls"):
                    yield Input(
                        placeholder="Search live — type an artist, track, album or playlist",
                        id="search-input",
                    )
                    yield Select(
                        [
                            ("All", "all"),
                            ("Tracks", "track"),
                            ("Artists", "artist"),
                            ("Albums", "album"),
                            ("Playlists", "playlist"),
                        ],
                        value="all",
                        allow_blank=False,
                        id="search-type",
                    )
                    yield Input(
                        placeholder="Filter results by artist / creator…",
                        id="artist-filter",
                    )
                yield DataTable(id="search-results", cursor_type="row")
        yield NowPlayingBar(id="now-playing")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#playlists", DataTable).add_columns("Playlist", "Tracks")
        self.query_one("#tracks", DataTable).add_columns("#", "Title", "Artist", "Album", "Time")
        self.query_one("#search-results", DataTable).add_columns("Type", "Title", "Detail")
        self.query_one("#playlists", DataTable).focus()
        self.load_playlists()
        self.refresh_now_playing()
        self.set_interval(4.0, self.refresh_now_playing)

    @property
    def now_bar(self) -> NowPlayingBar:
        return self.query_one(NowPlayingBar)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action in ("previous_track", "next_track") and isinstance(
            self.focused, (Input, Select)
        ):
            return False
        return True

    @work(exclusive=True, group="playlists")
    async def load_playlists(self) -> None:
        try:
            items = await asyncio.to_thread(self.client.playlists)
        except SpotifyError as exc:
            self.notify(str(exc), severity="error", title="Playlists")
            return
        table = self.query_one("#playlists", DataTable)
        table.clear()
        self._playlist_ids.clear()
        for index, playlist in enumerate(items):
            if not playlist:
                continue
            key = str(index)
            name = _text(playlist.get("name")) or "(untitled playlist)"
            total = (playlist.get("tracks") or {}).get("total")
            table.add_row(name, "" if total is None else str(total), key=key)
            playlist_id = playlist.get("id")
            if playlist_id:
                self._playlist_ids[key] = playlist_id
        if not items:
            self.notify("No playlists in your library.", severity="warning", title="Library")

    @work(exclusive=True, group="tracks")
    async def load_tracks(self, playlist_id: str) -> None:
        try:
            items = await asyncio.to_thread(self.client.playlist_tracks, playlist_id)
        except SpotifyError as exc:
            if exc.status == 403:
                self.notify(
                    "Spotify wouldn't share this playlist's tracks (403). It may still play.",
                    severity="warning",
                    title="Tracks",
                )
            else:
                self.notify(str(exc), severity="error", title="Tracks")
            return
        table = self.query_one("#tracks", DataTable)
        table.clear()
        self._track_uris.clear()
        shown = 0
        for entry in items:
            if not entry:
                continue
            track = entry.get("track") or entry.get("item") or {}
            uri = track.get("uri")
            if not uri:
                continue
            shown += 1
            key = str(shown)
            artists = ", ".join(a.get("name", "") for a in track.get("artists", []))
            if not artists:
                artists = (track.get("show") or {}).get("name", "")
            album = (track.get("album") or {}).get("name", "")
            table.add_row(
                str(shown),
                _text(track.get("name")) or "(unplayable)",
                artists,
                album,
                ms_to_clock(track.get("duration_ms")),
                key=key,
            )
            self._track_uris[key] = uri
        if not shown:
            self.notify("This playlist has no playable tracks.", severity="warning", title="Tracks")

    @work(exclusive=True, group="nowplaying")
    async def refresh_now_playing(self) -> None:
        try:
            state = await asyncio.to_thread(self.client.playback_state)
        except SpotifyError:
            self._state = None
            self.now_bar.show_state(None)
            return
        self._state = state
        self.now_bar.show_state(state)
        item = (state or {}).get("item")
        if item:
            artists = ", ".join(a.get("name", "") for a in item.get("artists", []))
            title = _text(item.get("name"))
            self.sub_title = f"{title} — {artists}" if artists else title
        else:
            self.sub_title = "Idle"

    @work(group="control")
    async def run_command(self, name: str, *args, **kwargs) -> None:
        method = getattr(self.client, name)
        try:
            await asyncio.to_thread(method, *args, **kwargs)
        except SpotifyError as exc:
            if self._is_no_device(exc):
                if await self._transfer_to_device():
                    try:
                        await asyncio.to_thread(method, *args, **kwargs)
                    except SpotifyError as retry_exc:
                        self.notify(str(retry_exc), severity="error", title="Playback")
            else:
                self.notify(str(exc), severity="error", title="Playback")
        self.refresh_now_playing()

    @staticmethod
    def _is_no_device(exc: SpotifyError) -> bool:
        return (exc.reason or "").upper() == "NO_ACTIVE_DEVICE" or "NO_ACTIVE_DEVICE" in str(
            exc
        ).upper() or "NO ACTIVE DEVICE" in str(exc).upper()

    async def _transfer_to_device(self) -> bool:
        try:
            devices = await asyncio.to_thread(self.client.devices)
        except SpotifyError as exc:
            self.notify(str(exc), severity="error", title="Devices")
            return False
        if not devices:
            self.notify(
                "No Spotify device found. Open the Spotify app on a device, then try again.",
                severity="warning",
                title="Playback",
            )
            return False
        device = next((d for d in devices if d.get("is_active")), devices[0])
        device_id = device.get("id")
        if not device_id:
            self.notify("Could not determine the active device.", severity="error", title="Playback")
            return False
        try:
            await asyncio.to_thread(self.client.transfer, device_id, False)
        except SpotifyError as exc:
            self.notify(str(exc), severity="error", title="Playback")
            return False
        self.notify(f"Connected to {device.get('name', 'device')}", title="Playback")
        await asyncio.sleep(0.5)
        return True

    def action_toggle_play(self) -> None:
        state = self._state or {}
        self.run_command("pause" if state.get("is_playing") else "play")

    def action_next_track(self) -> None:
        self.run_command("next_track")

    def action_previous_track(self) -> None:
        self.run_command("previous_track")

    def _seek(self, delta_ms: int) -> None:
        state = self._state or {}
        item = state.get("item") or {}
        duration = item.get("duration_ms") or 0
        position = max(0, (state.get("progress_ms") or 0) + delta_ms)
        if duration:
            position = min(position, max(0, duration - 1000))
        self.run_command("seek", position)

    def action_seek_back(self) -> None:
        self._seek(-10_000)

    def action_seek_forward(self) -> None:
        self._seek(10_000)

    def _volume(self, delta: int) -> None:
        device = (self._state or {}).get("device") or {}
        volume = device.get("volume_percent")
        volume = 50 if volume is None else volume
        self.run_command("set_volume", max(0, min(100, volume + delta)))

    def action_volume_down(self) -> None:
        self._volume(-10)

    def action_volume_up(self) -> None:
        self._volume(10)

    def action_toggle_shuffle(self) -> None:
        self.run_command("set_shuffle", not (self._state or {}).get("shuffle_state", False))

    def action_cycle_repeat(self) -> None:
        order = ["off", "context", "track"]
        current = (self._state or {}).get("repeat_state", "off")
        nxt = order[(order.index(current) + 1) % len(order)] if current in order else "off"
        self.run_command("set_repeat", nxt)

    def action_focus_search(self) -> None:
        self.query_one(TabbedContent).active = "tab-search"
        self.query_one("#search-input", Input).focus()

    def action_focus_library(self) -> None:
        self.query_one(TabbedContent).active = "tab-library"
        self.query_one("#playlists", DataTable).focus()

    @on(DataTable.RowSelected, "#playlists")
    def _playlist_selected(self, event: DataTable.RowSelected) -> None:
        playlist_id = self._playlist_ids.get(str(event.row_key.value))
        if not playlist_id:
            return
        self._current_playlist = playlist_id
        self.load_tracks(playlist_id)
        self.run_command("play", context_uri=f"spotify:playlist:{playlist_id}")
        self.query_one("#tracks", DataTable).focus()

    @on(DataTable.RowSelected, "#tracks")
    def _track_selected(self, event: DataTable.RowSelected) -> None:
        uri = self._track_uris.get(str(event.row_key.value))
        if not uri:
            return
        if self._current_playlist:
            self.run_command(
                "play",
                context_uri=f"spotify:playlist:{self._current_playlist}",
                offset_uri=uri,
            )
        else:
            self.run_command("play", uris=[uri])

    @on(Input.Changed, "#search-input")
    def _search_changed(self, event: Input.Changed) -> None:
        self._schedule_search()

    @on(Input.Submitted, "#search-input")
    def _search_submitted(self, event: Input.Submitted) -> None:
        self._cancel_search_timer()
        self.perform_search(event.value, True)

    @on(Select.Changed, "#search-type")
    def _search_type_changed(self, event: Select.Changed) -> None:
        query = self.query_one("#search-input", Input).value
        if query.strip():
            self._cancel_search_timer()
            self.perform_search(query)

    def _cancel_search_timer(self) -> None:
        if self._search_timer is not None:
            self._search_timer.stop()
            self._search_timer = None

    def _schedule_search(self) -> None:
        self._cancel_search_timer()
        self._search_timer = self.set_timer(0.35, self._run_live_search)

    def _run_live_search(self) -> None:
        self._search_timer = None
        query = self.query_one("#search-input", Input).value
        if query.strip():
            self.perform_search(query)
        else:
            self._search_rows = []
            self.query_one("#search-results", DataTable).clear()
            self._search_items.clear()

    def _search_types(self) -> str:
        value = str(self.query_one("#search-type", Select).value)
        return {
            "all": "track,artist,album,playlist",
            "track": "track",
            "artist": "artist",
            "album": "album",
            "playlist": "playlist",
        }.get(value, "track,artist,album,playlist")

    @work(exclusive=True, group="search")
    async def perform_search(self, query: str, focus_results: bool = False) -> None:
        query = (query or "").strip()
        if not query:
            return
        self._set_artist_filter("")
        types = self._search_types()
        try:
            data = await asyncio.to_thread(self.client.search, query, types)
        except SpotifyError as exc:
            self.notify(str(exc), severity="error", title="Search")
            return

        rows: list[dict] = []

        for track in (data.get("tracks") or {}).get("items", []):
            if not track:
                continue
            uri = track.get("uri")
            if not uri:
                continue
            artists = ", ".join(a.get("name", "") for a in track.get("artists", []))
            rows.append(
                {
                    "kind": "Track",
                    "uri": uri,
                    "title": _text(track.get("name")) or "?",
                    "detail": artists,
                    "creators": artists.lower(),
                }
            )

        for artist in (data.get("artists") or {}).get("items", []):
            if not artist:
                continue
            uri = artist.get("uri")
            if not uri:
                continue
            genres = ", ".join((artist.get("genres") or [])[:3])
            followers = (artist.get("followers") or {}).get("total")
            detail = genres or (f"{followers:,} followers" if followers else "")
            name = _text(artist.get("name")) or "?"
            rows.append(
                {
                    "kind": "Artist",
                    "uri": uri,
                    "title": name,
                    "detail": detail,
                    "creators": name.lower(),
                }
            )

        for album in (data.get("albums") or {}).get("items", []):
            if not album:
                continue
            uri = album.get("uri")
            if not uri:
                continue
            artists = ", ".join(a.get("name", "") for a in album.get("artists", []))
            rows.append(
                {
                    "kind": "Album",
                    "uri": uri,
                    "title": _text(album.get("name")) or "?",
                    "detail": artists,
                    "creators": artists.lower(),
                }
            )

        for playlist in (data.get("playlists") or {}).get("items", []):
            if not playlist:
                continue
            uri = playlist.get("uri")
            if not uri:
                continue
            owner = (playlist.get("owner") or {}).get("display_name", "")
            rows.append(
                {
                    "kind": "Playlist",
                    "uri": uri,
                    "title": _text(playlist.get("name")) or "?",
                    "detail": owner,
                    "creators": owner.lower(),
                }
            )

        self._search_rows = rows
        self._render_search_results(focus_results)
        if not rows:
            self.notify("No results.", severity="warning", title="Search")

    def _render_search_results(self, focus_results: bool = False) -> None:
        table = self.query_one("#search-results", DataTable)
        table.clear()
        self._search_items.clear()
        needle = self.query_one("#artist-filter", Input).value.strip().lower()
        index = 0
        for row in self._search_rows:
            if needle and needle not in row["creators"]:
                continue
            index += 1
            key = str(index)
            table.add_row(row["kind"], row["title"], row["detail"], key=key)
            self._search_items[key] = (row["kind"].lower(), row["uri"])
        if focus_results and index:
            table.focus()

    def _set_artist_filter(self, value: str) -> None:
        field = self.query_one("#artist-filter", Input)
        if field.value == value:
            return
        self._syncing_filter = True
        try:
            field.value = value
        finally:
            self._syncing_filter = False

    @on(Input.Changed, "#artist-filter")
    def _artist_filter_changed(self, event: Input.Changed) -> None:
        if self._syncing_filter:
            return
        self._render_search_results()

    @on(Input.Submitted, "#artist-filter")
    def _artist_filter_submitted(self, event: Input.Submitted) -> None:
        self._render_search_results(focus_results=True)

    @on(DataTable.RowSelected, "#search-results")
    def _search_result_selected(self, event: DataTable.RowSelected) -> None:
        entry = self._search_items.get(str(event.row_key.value))
        if not entry:
            return
        kind, uri = entry
        if kind == "track":
            self.run_command("play", uris=[uri])
        else:
            self.run_command("play", context_uri=uri)
