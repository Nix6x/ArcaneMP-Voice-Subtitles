# voice-subtitles (ArcaneMP server resource)

An optional, opt-in resource for server owners. With it installed, players who run the
[ArcaneMP Voice Subtitles](../../README.md) companion app see voice chat captions **above the
speaking player's nametag**, and the app's overlay shows player names instead of "Speaker 1".
Players without the app see no change.

## What it does

- **Server:** when a player starts or stops talking (`playerVoiceStart` / `playerVoiceStop`), it
  tells only the players who could hear them: same virtual world, within the talker's voice
  range, not muting them. It sends the talker's id, nickname, talking state and distance. No
  audio is sent anywhere, because the server never has it.
- **Client:** loads the companion app's page from `http://127.0.0.1:47618/` in an invisible web
  view. If the app isn't running, it retries every 15 seconds and does nothing else. When the app
  matches a caption to a talker, the script draws it with `Nametags.setLabel`, the documented
  API for "speech, an emote, a status" above a name. Labels are local to that player.

It uses only the public scripting API: no injection and no game memory access.

## Install

Copy the `voice-subtitles` folder into your server's `resources/` directory and restart the
server. Nothing else needs configuring.

## How captions are matched to players

The companion app transcribes the game's audio, which is one mixed stream. For each caption it
looks at who was talking while that caption was spoken. With one talker the match is certain.
With several, it uses the app's speaker separation ("Speaker 1", "Speaker 2") and learns which
voice belongs to which player over time. A caption it can't match stays in the overlay only.
