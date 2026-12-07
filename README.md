# ArcaneMP-Voice-Subtitles
A tool to use alongside ArcaneMP to offer live transcriptions of players speeches around you. Run locally on the client as servers do not have permission for accessing player voice audio.

## Subtitle overlay

The companion app shows subtitles in a transparent window that sits on top of the game. Clicks and key presses go straight through it to the game, and it never takes focus.

> Run the game in **windowed** or **borderless windowed** mode. Exclusive fullscreen hides every other window, the overlay included.

### Run it

Requires Python 3.10+ on Windows.

```
pip install -r requirements.txt
python -m arcane_subtitles --demo
```

The app lives in the system tray. Right-click the tray icon for:

- **Show subtitles**: hide or show the overlay
- **Settings…**: font, colours, position, timing and Whisper options. Changes show live over the game with two sample lines; OK saves, Cancel puts things back.
- **Clear subtitles** / **Show demo lines** / **Quit**

Options: `--demo` plays sample lines, `--settings` opens the settings window on start, `--config PATH` uses another settings file.

### Settings

Saved to `%APPDATA%\ArcaneMP-Voice-Subtitles\settings.json`.

| Group | Settings |
| --- | --- |
| Text | font, font size, text and speaker colours, outline width, background box opacity |
| Position | monitor, top or bottom of screen, distance from that edge, alignment, max line width |
| Timing | how long a line stays, how many lines at once, fade-out time |
| Speech recognition | Whisper model (tiny to large-v3 / large-v3-turbo), run on CPU, NVIDIA GPU or Auto, precision, language |

The speech recognition settings are stored for the transcription engine to read; the overlay itself doesn't load a model.

### Sending lines to the overlay

Any local process can put subtitles on screen by sending one JSON object per UDP packet to `127.0.0.1:47615` (port is `feed_port` in the settings file):

```json
{"text": "Seventh floor, past the", "speaker": "Tobias", "id": "utt-12", "final": false}
{"text": "Seventh floor, past the tapestry.", "speaker": "Tobias", "id": "utt-12", "final": true}
{"clear": true}
```

Only `text` is required. Reuse an `id` to update a line in place while it is still being transcribed; a line only starts its on-screen countdown once it is `final`. From Python:

```python
from arcane_subtitles.feed import send_line
send_line("Hello there", speaker="Seren")
```

### Tests

```
pip install pytest
QT_QPA_PLATFORM=offscreen pytest
```
