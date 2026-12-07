// voice-subtitles: client side.
//
// Does nothing unless the player runs the ArcaneMP Voice Subtitles companion
// app. The app serves a small page on 127.0.0.1; this script loads it in an
// invisible web view, passes it "who is talking" from the server, and draws
// the captions it sends back above the speaker's nametag with
// Nametags.setLabel. If the app isn't running the page fails to load and the
// script quietly retries now and then.

const APP_URL = "http://127.0.0.1:47618/";
const VOICE_EVENT = "voice-subtitles:voice";
const RETRY_MS = 15000;
const MAX_LABEL_CHARS = 200;

let view = null;
let ready = false;
let retryTimer = null;
const labelled = new Set();

function parse(payload) {
  if (typeof payload === "string") {
    try {
      return JSON.parse(payload);
    } catch (_) {
      return null;
    }
  }
  return payload;
}

function clearAll() {
  for (const id of labelled) {
    try {
      Nametags.clearLabel(id);
    } catch (_) {}
  }
  labelled.clear();
}

function scheduleRetry() {
  if (retryTimer !== null) return;
  retryTimer = setTimeout(() => {
    retryTimer = null;
    connect();
  }, RETRY_MS);
}

function disconnect() {
  if (view !== null) {
    try {
      Web.destroyView(view);
    } catch (_) {}
  }
  view = null;
  ready = false;
  clearAll();
}

function connect() {
  disconnect();
  try {
    view = Web.createView(APP_URL, { width: 1, height: 1, visible: false, focus: false });
  } catch (_) {
    view = null;
    scheduleRetry();
    return;
  }
  // Keep the hidden page running so it can relay messages.
  try {
    Web.setViewOffscreen(view, true);
  } catch (_) {}

  Web.on(view, "avs:ready", () => {
    ready = true;
  });
  Web.on(view, "avs:gone", () => {
    // The page lost the app (closed or restarted): drop labels and reconnect later.
    disconnect();
    scheduleRetry();
  });
  Web.on(view, "avs:label", (msg) => {
    msg = parse(msg);
    if (!msg || typeof msg.id !== "number") return;
    const text = String(msg.text || "").slice(0, MAX_LABEL_CHARS);
    if (!text) {
      Nametags.clearLabel(msg.id);
      labelled.delete(msg.id);
      return;
    }
    const duration = typeof msg.durationMs === "number" ? msg.durationMs : 6000;
    const color = typeof msg.color === "number" ? msg.color >>> 0 : 0;
    Nametags.setLabel(msg.id, text, duration, color);
    labelled.add(msg.id);
  });
  Web.on(view, "avs:clear", (msg) => {
    msg = parse(msg);
    if (!msg || typeof msg.id !== "number") return;
    Nametags.clearLabel(msg.id);
    labelled.delete(msg.id);
  });
}

Events.on("browserLoadingFailed", (event) => {
  if (view !== null && event && event.viewId === view) {
    disconnect();
    scheduleRetry();
  }
});

Events.on(VOICE_EVENT, (payload) => {
  const msg = parse(payload);
  if (!ready || view === null || !msg || typeof msg.id !== "number") return;
  Web.emit(view, "avs:voice", {
    id: msg.id,
    name: String(msg.name || "").slice(0, 64),
    talking: !!msg.talking,
    distance: typeof msg.distance === "number" ? msg.distance : null,
  });
});

Events.on("resourceStart", (name) => {
  if (name === "voice-subtitles") connect();
});

Events.on("resourceStop", (name) => {
  if (name === "voice-subtitles") disconnect();
});
