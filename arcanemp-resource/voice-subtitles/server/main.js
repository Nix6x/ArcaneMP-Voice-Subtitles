// voice-subtitles: server side.
//
// Clients can't see who else is talking, so the server tells each player who
// near them started or stopped talking. Only players who could hear the
// talker are told: same virtual world, within the talker's voice range, and
// not muting them. No audio is involved; this is the same "is talking" signal
// ArcaneMP already tracks.

const EVENT = "voice-subtitles:voice";
const RANGE_SLACK = 1.1; // tell players slightly beyond the range edge too

function distance(a, b) {
  const pa = a.position;
  const pb = b.position;
  if (!pa || !pb) return Infinity;
  return Math.hypot(pa.x - pb.x, pa.y - pb.y, pa.z - pb.z);
}

function listenersFor(talker) {
  let range = 2500;
  try {
    range = Voice.getPlayerRange(talker);
  } catch (_) {}
  const out = [];
  for (const listener of PlayerManager.getAll()) {
    if (listener.id === talker.id) continue;
    if (listener.virtualWorld !== talker.virtualWorld) continue;
    let muted = false;
    try {
      muted = Voice.isLocallyMuted(listener, talker) || Voice.isPlayerDeaf(listener);
    } catch (_) {}
    if (muted) continue;
    const d = distance(listener, talker);
    if (d <= range * RANGE_SLACK) out.push({ listener, distance: d });
  }
  return out;
}

function announce(talker, talking) {
  for (const { listener, distance: d } of listenersFor(talker)) {
    listener.emit(
      EVENT,
      JSON.stringify({
        id: talker.id,
        name: talker.nickname || "",
        talking,
        distance: Number.isFinite(d) ? Math.round(d) : null,
      })
    );
  }
}

const talking = new Set();

Events.on("playerVoiceStart", (player) => {
  talking.add(player.id);
  announce(player, true);
});

Events.on("playerVoiceStop", (player) => {
  talking.delete(player.id);
  announce(player, false);
});

// No playerVoiceStop fires for someone who disconnects mid-sentence.
Events.on("playerDisconnected", (player) => {
  if (!talking.delete(player.id)) return;
  Events.emitAllClients(EVENT, JSON.stringify({ id: player.id, name: player.nickname || "", talking: false, distance: null }));
});

Events.on("resourceStart", (name) => {
  if (name === "voice-subtitles") console.log("voice-subtitles ready: captions above nametags for players running the companion app");
});
