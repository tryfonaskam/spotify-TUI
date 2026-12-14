# Spotify TUI

A terminal user interface for Spotify, built with
[Textual](https://github.com/Textualize/textual) and the Spotify Web API.

It lets you browse your playlists and search, and control playback
(play/pause, next/previous, seek, volume, shuffle, repeat) from the terminal.

## Requirements

- Python 3.10+
- A Spotify account
- **Spotify Premium** and an **active device** for playback control. The TUI
  does not stream audio itself; it controls a running Spotify client (desktop,
  phone, web player, etc.).

## Setup

1. Install the dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```

2. Create a Spotify app:

   - Go to <https://developer.spotify.com/dashboard> and create an app.
   - Open the app settings and add this **Redirect URI** exactly:

     ```
     http://127.0.0.1:8888/callback
     ```

3. Provide the app's **Client ID** and **Client Secret**. The easiest way is to
   run the app and paste them at the prompt (the secret input is hidden and both
   are saved to `%USERPROFILE%\.spotify_tui\config.json`):

   ```powershell
   python -m spotify_tui
   ```

   You can also set them yourself via environment variables or the config file:

   ```powershell
   $env:SPOTIFY_CLIENT_ID = "your-client-id"
   $env:SPOTIFY_CLIENT_SECRET = "your-client-secret"
   ```

   ```json
   { "client_id": "your-client-id", "client_secret": "your-client-secret" }
   ```

   The Client Secret is optional: if you leave it blank the app falls back to
   the PKCE flow, which needs only the Client ID. If provided, it is used for the
   token request and stored locally (file permissions are restricted).

   Credentials saved in `config.json` take precedence over environment
   variables, so anything you paste with `--setup` is what gets used.

## Run

```powershell
python -m spotify_tui
```

To change credentials later, run `python -m spotify_tui --setup`.

On first run a browser window opens for a one-time login. An access token is
cached at `%USERPROFILE%\.spotify_tui\tokens.json` and refreshed automatically.

## Keys

| Key     | Action                     |
| ------- | -------------------------- |
| `space` | Play / pause               |
| `←`     | Previous track             |
| `→`     | Next track                 |
| `o`     | Volume down                |
| `p`     | Volume up                  |
| `,`     | Seek back 10s              |
| `.`     | Seek forward 10s           |
| `s`     | Toggle shuffle             |
| `r`     | Cycle repeat mode          |
| `l`     | Open the live lyrics tab   |
| `g`     | Toggle the lyrics panel    |
| `/`     | Focus the search box       |
| `esc`   | Back to the library        |
| `q`     | Quit                       |

In the **Library** tab, move through playlists with the up/down arrows and press
`Enter` (or click) to start playing one. Its tracks are shown on the right; press
`Enter` on a track to play it. Up/down navigate; `←`/`→` skip tracks.

In the **Search** tab, results update live as you type (after a short debounce).
Use the dropdown to filter by **All / Tracks / Artists / Albums / Playlists**;
picking **Artists** searches artists live as you type. Press `Enter` to jump into
the results list, then use the arrows and `Enter` to play. While typing in the
search box, `←`/`→` move the text cursor instead of skipping.

To narrow results by who released a song, type a song, press `Enter` to get the
list, then type a creator or artist name in the **artist filter** box. The song
list updates live to only the results whose artist, owner or creator matches.
Press `Enter` in the filter box to jump into the filtered list.

Press `l` to open the **Lyrics** tab for the currently playing track. When synced
lyrics are available, the line being sung is highlighted and the view scrolls
along automatically. Press `g` to toggle a compact **Live Lyrics** panel next to
the main screen; press `g` again to hide it. Lyrics are fetched from the public
[LRCLIB](https://lrclib.net) API, so an internet connection is required.

## Notes and limitations

- Playback commands require Spotify Premium and a device that is already signed
  in and active. If no device is active, the app tries to transfer playback to
  the first available device.
- The now-playing bar polls every few seconds, but its progress bar animates
  smoothly between updates (with a moving shimmer, pulsing play icon, animated
  equalizer and a scrolling title for long track names).
- Authentication uses the Authorization Code flow. It works with or without a
  Client Secret: if one is supplied the app uses it, otherwise it falls back to
  PKCE. Credentials are stored locally in `config.json` and tokens in
  `tokens.json` under `%USERPROFILE%\.spotify_tui\`.
