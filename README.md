# ArcaneMP-Voice-Subtitles
A tool to use alongside ArcaneMP to offer live transcriptions of players speeches around you. Run locally on the client as servers do not have permission for accessing player voice audio.

## How captions are made

Everything runs on your own PC, and works on any server (no server add-on needed):

1. **Capture.** A small helper (`arcane_capture.exe`) uses Windows *process loopback* to read only the sound Hogwarts Legacy plays, which includes ArcaneMP's voice chat. It doesn't inject, hook or read the game's memory. Needs Windows 10 version 2004 or newer. If that doesn't work for you, set **Listen to** to *Everything you hear*.
2. **Voice activity detection.** Silero VAD (MIT) cuts the stream into turns at short pauses.
3. **Who's talking.** Each turn gets a voice fingerprint (3D-Speaker CAM++ via sherpa-onnx, Apache-2.0). Voices are grouped into Speaker 1, Speaker 2… for the session, each with its own colour and line. A long turn whose halves sound like two different people is tagged **crosstalk**.
4. **Transcription.** faster-whisper (MIT) turns each turn into text. While someone is still talking, a live preview updates about once a second.

The first time a Whisper model size is used, it is downloaded (tiny 75 MB, small about 485 MB). Nothing is recorded or sent anywhere.

> **Best accuracy:** in ArcaneMP's Audio settings turn on **Mute all game sound**. Voice chat keeps playing and Whisper only hears voices. The app reminds you if game sound is drowning voices out.

Measured on a 4-core cloud CPU with the tiny English model, two speakers and overlapping speech: captions became final about **1.2 s** after someone stopped talking (0.6 s pause detection + 0.6 s work). Both speakers were kept apart correctly, and the overlap was tagged as crosstalk. Bigger models are more accurate but slower on a CPU; an NVIDIA GPU makes `small` to `large-v3-turbo` fast.

**NVIDIA GPU:** CTranslate2 needs the CUDA 12 cuBLAS and cuDNN 9 libraries on your PATH. If they aren't found, the app says so and uses the CPU instead.

## Two ways to show captions

| | **Overlay** (recommended) | **In-game** (experimental) |
| --- | --- | --- |
| How | A transparent, click-through window on top of the game | A DLL loaded into the game draws captions on its frames |
| Touches the game | No | Yes: hooks DirectX 12 in `HogwartsLegacy.exe` |
| Fullscreen | Windowed and borderless; exclusive fullscreen may hide it | Also exclusive fullscreen |
| Risk | None to the game | Can crash the game, may look like tampering to ArcaneMP or a server |
| Package | `ArcaneMP-Voice-Subtitles-Overlay` | `ArcaneMP-Voice-Subtitles-InGame` |

Both use the same app, settings and caption style. The in-game package only adds the DLL; it
stays off until you accept its risk notice, and is only loaded when you pick **Load captions into
the game** from the tray menu. If it stops working, the overlay takes over again. Details and
risks: [ingame/README.md](ingame/README.md).

## Captions above nametags

On servers that install the optional [`voice-subtitles` resource](arcanemp-resource/voice-subtitles/README.md), captions also appear **above the speaking player's nametag**, and the overlay shows player names instead of "Speaker 1". It uses ArcaneMP's own scripting API (`Nametags.setLabel`), so nothing is injected and nothing changes for players without the app.

How it fits together:

1. The server resource tells each player who near them starts and stops talking. This is ArcaneMP's own talking signal, and no audio is involved.
2. Its client script loads a small page from this app (`http://127.0.0.1:47618/`) in an invisible web view. The page relays over a local WebSocket that only accepts that page.
3. The app matches each caption to whoever was talking while it was said. With several talkers it learns which voice ("Speaker 2") belongs to which player.
4. The client script draws the caption above that player's name. It follows them and hides behind cover the same way the name does.

Turn it off under Settings → In the game. On servers without the resource it does nothing.

## Subtitle overlay

The companion app shows subtitles in a transparent window that sits on top of the game. Clicks and key presses go straight through it to the game, and it never takes focus. It is styled after the ArcaneMP launcher: dark navy panels, hairline gold borders, Marcellus headings and Source Sans 3 text (both bundled, SIL Open Font License).

> Run the game in **windowed** or **borderless windowed** mode if captions don't show. Exclusive fullscreen can hide every other window, the overlay included.

### Crowds

When several players talk at once:

- Each speaker gets a stable colour (the four house colours first) and their own line, up to 4 at once, newest at the bottom.
- Someone who keeps talking extends their own line instead of pushing others off. Long lines keep the newest words.
- When two people are mid-sentence at the same time, both lines get a small **crosstalk** tag.

### Run from source

Requires 64-bit Python 3.10+ on Windows.

```
pip install -r requirements.txt
python -m arcane_subtitles --demo
```

### Build the Windows packages

```
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

This builds `dist\ArcaneMP-Voice-Subtitles-Overlay.zip` and `dist\ArcaneMP-Voice-Subtitles-InGame.zip` (needs Visual Studio 2022 with C++, and CMake). The **Windows build** GitHub Actions workflow does the same and uploads both as artifacts.

The app lives in the system tray. Right-click the tray icon for:

- **Captions: listening / waiting for the game / …**: what speech recognition is doing (hover for details)
- **Listen to voice chat**: turn captioning on or off
- **Show subtitles**: hide or show the overlay
- **Settings…**: font, colours, position, timing, crowd options, Whisper options and in-game mode. Changes show live over the game with two sample lines; Save keeps them, Cancel puts things back.
- **Clear subtitles** / **Show demo lines** / **About and warnings…** / **Quit**
- In-game build only, once turned on: **Load captions into the game** / **Remove captions from the game**

On first launch the app shows a short notice about what it does and the grey areas (other players haven't agreed to be transcribed, captions can be wrong, no published ArcaneMP rule on companion tools).

Options: `--demo` plays sample lines, `--settings` opens the settings window on start, `--config PATH` uses another settings file, `--listen-wav FILE` captions a WAV file instead of the game (for testing).

### Settings

Saved to `%APPDATA%\ArcaneMP-Voice-Subtitles\settings.json`.

| Group | Settings |
| --- | --- |
| Text | font, font size, text and speaker colours (or a colour per speaker), outline width, panel opacity |
| Position | monitor, top or bottom of screen, distance from that edge, alignment, max line width |
| Timing & crowds | how long a line stays, fade-out time, speakers shown at once, max rows per line, one line per speaker, crosstalk tag |
| Listening | Hogwarts Legacy only or everything you hear, live previews while people talk, tell voices apart, Whisper model (tiny to large-v3 / large-v3-turbo), CPU / NVIDIA GPU / Auto, precision, language |
| In the game | captions above nametags (servers with the resource), and the experimental in-game mode (in-game build only, behind a risk notice) |

### Sending lines to the overlay

Any local process can put subtitles on screen by sending one JSON object per UDP packet to `127.0.0.1:47615` (port is `feed_port` in the settings file):

```json
{"text": "Seventh floor, past the", "speaker": "Speaker 2", "id": "utt-12", "final": false}
{"text": "Seventh floor, past the tapestry.", "speaker": "Speaker 2", "id": "utt-12", "final": true}
{"clear": true}
```

Only `text` is required. Add `"crosstalk": true/false` to override the overlay's own guess. Reuse an `id` to update a line in place while it is still being transcribed; a line only starts its on-screen countdown once it is `final`. From Python:

```python
from arcane_subtitles.feed import send_line
send_line("Hello there", speaker="Speaker 1")
```

### Tests

```
pip install pytest
QT_QPA_PLATFORM=offscreen pytest
```

`tools/eval_captions.py` runs the real models on a scripted two-person conversation (with overlap) built from two WAV files, and prints each caption, its speaker label and the latency. The Windows CI runs it with `tiny.en`.

The server resource's scripts have Node tests: `node --test arcanemp-resource/voice-subtitles/tests/scripts.test.mjs`.

The DLL's message parser has its own test: `g++ -std=c++17 -Iingame/src ingame/tests/protocol_test.cpp ingame/src/protocol.cpp && ./a.out`.
