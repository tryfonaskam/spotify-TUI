from __future__ import annotations

import time

from rich.style import Style
from rich.text import Text
from textual.containers import VerticalScroll
from textual.widgets import Static

from .lyrics import Lyrics


def ms_to_clock(ms: float | int | None) -> str:
    total = max(0, int((ms or 0) / 1000))
    minutes, seconds = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


def progress_bar(progress: float | int | None, duration: float | int | None, width: int = 28) -> str:
    if not duration or duration <= 0:
        return "─" * width
    ratio = max(0.0, min(1.0, float(progress or 0) / float(duration)))
    filled = int(ratio * width)
    return "█" * filled + "─" * (width - filled)


def _artist_line(item: dict) -> str:
    artists = ", ".join(a.get("name", "") for a in item.get("artists", []) if a.get("name"))
    if artists:
        return artists
    show = item.get("show") or {}
    return show.get("name", "")


def _hex_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        round(a[0] + (b[0] - a[0]) * t),
        round(a[1] + (b[1] - a[1]) * t),
        round(a[2] + (b[2] - a[2]) * t),
    )


_BAR_START = _hex_rgb("#0f9d58")
_BAR_END = _hex_rgb("#8ef5b0")
_BAR_EMPTY = _hex_rgb("#333a36")
_EQ = "▁▂▃▄▅▆▇█"
_TICK = 1 / 12


class NowPlayingBar(Static):
    """Bottom bar with a smoothly animated progress bar and marquee title."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._name = ""
        self._artists = ""
        self._duration_ms = 0
        self._progress_base = 0.0
        self._progress_at = time.monotonic()
        self._display_progress = 0.0
        self._playing = False
        self._shuffle = False
        self._repeat = "off"
        self._volume: int | None = None
        self._device_name: str | None = None
        self._phase = 0
        self._marquee = 0.0
        self._has_track = False

    def on_mount(self) -> None:
        self.set_interval(_TICK, self._tick)

    def show_state(self, state: dict | None) -> None:
        self._device_name = ((state or {}).get("device") or {}).get("name") or None
        if not state or not state.get("item"):
            self._has_track = False
            self._playing = False
            self.update(
                Text(
                    "◌  No active playback — pick a track in the Library tab to start.",
                    style="dim",
                )
            )
            return

        item = state["item"]
        name = item.get("name") or "Unknown"
        if name != self._name:
            self._marquee = 0.0
        self._name = name
        self._artists = _artist_line(item)
        self._duration_ms = int(item.get("duration_ms") or 0)
        self._progress_base = float(state.get("progress_ms") or 0)
        self._progress_at = time.monotonic()
        self._display_progress = self._progress_base
        self._playing = bool(state.get("is_playing"))
        self._shuffle = bool(state.get("shuffle_state"))
        self._repeat = state.get("repeat_state") or "off"
        self._volume = (state.get("device") or {}).get("volume_percent")
        self._has_track = True
        self._refresh_display()

    def _tick(self) -> None:
        self._phase += 1
        if not self._has_track or not self._playing:
            return
        if self._duration_ms:
            elapsed = (time.monotonic() - self._progress_at) * 1000
            self._display_progress = min(
                self._duration_ms, self._progress_base + elapsed
            )
        self._marquee += 0.5
        self._refresh_display()

    def _refresh_display(self) -> None:
        width = max(8, self.size.width or 40)
        content = Text.assemble(self._title_line(width), "\n", self._bar_line(width))
        self.update(content)

    def _meta(self) -> str:
        parts = [
            f"shuffle {'on' if self._shuffle else 'off'}",
            f"repeat {self._repeat}",
        ]
        if self._volume is not None:
            parts.append(f"vol {self._volume}%")
        if self._device_name:
            parts.append(f"on {self._device_name}")
        return " · ".join(parts)

    def _title_line(self, width: int) -> Text:
        if self._playing:
            pulse = (self._phase // 3) % 2
            icon = "▶"
            icon_style = "bold #1ed760" if pulse == 0 else "bold #0f9d58"
            equalizer = "".join(
                _EQ[(self._phase + i * 2) % len(_EQ)] for i in range(4)
            )
            eq_style = "#1ed760"
        else:
            icon = "⏸"
            icon_style = "bold #e0b341"
            equalizer = _EQ[0] * 4
            eq_style = "#4a4a4a"

        headline = self._name
        if self._artists:
            headline += " — " + self._artists

        prefix_len = 2 + len(equalizer) + 1
        avail = max(4, width - prefix_len)
        meta = self._meta()
        meta_part = ""

        if len(headline) > avail:
            scroll_src = headline + "    " + headline + "    "
            start = int(self._marquee) % (len(headline) + 4)
            display = scroll_src[start : start + avail]
        else:
            display = headline
            remaining = avail - len(headline)
            if remaining >= len(meta) + 2:
                meta_part = " " * (remaining - len(meta)) + meta

        line = Text()
        line.append(icon, style=icon_style)
        line.append(" ")
        line.append(equalizer, style=eq_style)
        line.append(" ")
        line.append(display, style="bold")
        if meta_part:
            line.append(meta_part, style="dim")
        return line

    def _bar_line(self, width: int) -> Text:
        left = ms_to_clock(self._display_progress)
        right = ms_to_clock(self._duration_ms)
        bar_width = max(1, width - len(left) - len(right) - 2)
        line = Text()
        line.append(left, style="dim")
        line.append(" ")
        line.append(self._build_bar(bar_width))
        line.append(" ")
        line.append(right, style="dim")
        return line

    def _build_bar(self, width: int) -> Text:
        bar = Text()
        if not self._duration_ms:
            bar.append("─" * width, style="dim")
            return bar

        ratio = max(0.0, min(1.0, self._display_progress / self._duration_ms))
        filled = int(round(ratio * width))
        if ratio > 0 and filled == 0:
            filled = 1

        shimmer: float | None = None
        if self._playing:
            span = width + 8
            shimmer = (self._phase * 0.8) % span - 4

        for i in range(width):
            if i < filled:
                color = _mix(_BAR_START, _BAR_END, i / max(1, width - 1))
                style = Style(color=f"#{color[0]:02x}{color[1]:02x}{color[2]:02x}")
                if shimmer is not None and abs(i - shimmer) <= 1.5:
                    style = Style(color="white", bold=True)
                if i == filled - 1:
                    style = Style(color="#d7ffe8", bold=True)
                bar.append("━", style=style)
            else:
                bar.append(
                    "━", style=Style(color=f"#{_BAR_EMPTY[0]:02x}{_BAR_EMPTY[1]:02x}{_BAR_EMPTY[2]:02x}")
                )
        return bar


class LyricsView(VerticalScroll):
    """Scrolling lyrics pane that highlights the currently sung line."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._lyrics: Lyrics | None = None
        self._loading = False
        self._has_track = False
        self._playing = False
        self._duration_ms = 0
        self._progress_base = 0.0
        self._progress_at = time.monotonic()
        self._current_index: int | None = None
        self._lyrics_id: int | None = None

    def compose(self):
        yield Static(classes="lyrics-text")

    def on_mount(self) -> None:
        self.set_interval(_TICK, self._tick)

    @property
    def _text_widget(self) -> Static:
        return self.query_one(".lyrics-text", Static)

    def show_state(self, state: dict | None, lyrics: Lyrics | None, loading: bool = False) -> None:
        item = (state or {}).get("item")
        self._has_track = bool(item)
        self._lyrics = lyrics
        self._loading = loading
        if item:
            self._progress_base = float((state or {}).get("progress_ms") or 0)
            self._progress_at = time.monotonic()
            self._duration_ms = int(item.get("duration_ms") or 0)
            self._playing = bool((state or {}).get("is_playing"))
        else:
            self._progress_base = 0.0
            self._duration_ms = 0
            self._playing = False

        lyrics_id = id(lyrics) if lyrics is not None else None
        if lyrics_id != self._lyrics_id:
            self._lyrics_id = lyrics_id
            self._current_index = None
            self.scroll_to(y=0, animate=False)
        self._refresh()

    def _tick(self) -> None:
        if not self._has_track or not self._playing or not self._lyrics:
            return
        if not self._lyrics.is_synced:
            return
        progress = self._progress_base
        if self._duration_ms:
            elapsed = (time.monotonic() - self._progress_at) * 1000
            progress = min(self._duration_ms, self._progress_base + elapsed)
        index = self._lyrics.index_at(progress)
        if index != self._current_index:
            self._current_index = index
            self._refresh()

    def _refresh(self) -> None:
        widget = self._text_widget
        if not self._has_track:
            widget.update(Text("◌  No active playback — play a track to see live lyrics.", style="dim"))
            return
        if self._lyrics is None:
            message = "Loading lyrics…" if self._loading else "No lyrics found for this track."
            widget.update(Text(message, style="dim"))
            return
        if self._lyrics.is_empty:
            widget.update(Text("♪  Instrumental track — no lyrics.", style="dim"))
            return
        if self._lyrics.instrumental and not self._lyrics.is_synced and not self._lyrics.plain:
            widget.update(Text("♪  Instrumental track — no lyrics.", style="dim"))
            return

        if self._lyrics.is_synced:
            self._refresh_synced()
        else:
            self._refresh_plain()

    def _refresh_synced(self) -> None:
        lyrics = self._lyrics
        if lyrics is None:
            return
        progress = self._progress_base
        if self._playing and self._duration_ms:
            elapsed = (time.monotonic() - self._progress_at) * 1000
            progress = min(self._duration_ms, self._progress_base + elapsed)
        index = lyrics.index_at(progress)
        self._current_index = index

        content = Text()
        for position, line in enumerate(lyrics.synced):
            if position:
                content.append("\n")
            if index is not None and position == index:
                content.append(line.text, style="bold #1ed760")
            elif index is not None and position < index:
                content.append(line.text, style="dim")
            else:
                content.append(line.text)
        self._text_widget.update(content)

        if index is not None:
            height = self.size.height or 0
            target = max(0, index - max(0, height // 2 - 1))
            self.scroll_to(y=target, animate=False)

    def _refresh_plain(self) -> None:
        lyrics = self._lyrics
        if lyrics is None:
            return
        content = Text()
        for position, line in enumerate(lyrics.plain):
            if position:
                content.append("\n")
            content.append(line)
        self._text_widget.update(content)
