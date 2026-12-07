// Runs the resource's scripts against small fakes of the ArcaneMP globals.
// node --test arcanemp-resource/voice-subtitles/tests/scripts.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const here = new URL("..", import.meta.url);
const read = (p) => readFileSync(new URL(p, here), "utf8");

function fakeEvents() {
  const handlers = {};
  return {
    handlers,
    on(name, fn) { (handlers[name] ??= []).push(fn); return () => {}; },
    fire(name, ...args) { for (const fn of handlers[name] ?? []) fn(...args); },
    allClients: [],
    emitAllClients(name, payload) { this.allClients.push([name, payload]); },
  };
}

function player(id, x, world = 0, nickname = `p${id}`) {
  return { id, nickname, virtualWorld: world, position: { x, y: 0, z: 0 }, sent: [], emit(n, p) { this.sent.push([n, JSON.parse(p)]); } };
}

test("server tells only players who can hear the talker", () => {
  const Events = fakeEvents();
  const talker = player(1, 0);
  const near = player(2, 1000);
  const far = player(3, 9000);
  const otherWorld = player(4, 100, 7);
  const muting = player(5, 200);
  const players = [talker, near, far, otherWorld, muting];
  const ctx = {
    Events,
    console: { log() {} },
    PlayerManager: { getAll: () => players },
    Voice: {
      getPlayerRange: () => 2500,
      isLocallyMuted: (l, t) => l === muting && t === talker,
      isPlayerDeaf: () => false,
    },
    JSON, Math, Number, Set,
  };
  vm.runInNewContext(read("server/main.js"), ctx);
  Events.fire("playerVoiceStart", talker);
  assert.deepEqual(near.sent, [["voice-subtitles:voice", { id: 1, name: "p1", talking: true, distance: 1000 }]]);
  for (const p of [talker, far, otherWorld, muting]) assert.equal(p.sent.length, 0, `player ${p.id}`);
  Events.fire("playerVoiceStop", talker);
  assert.equal(near.sent[1][1].talking, false);
  // Disconnect mid-sentence still clears them.
  Events.fire("playerVoiceStart", talker);
  Events.fire("playerDisconnected", talker);
  assert.equal(Events.allClients.length, 1);
  assert.equal(JSON.parse(Events.allClients[0][1]).talking, false);
});

function clientContext() {
  const Events = fakeEvents();
  const views = [];
  const timers = [];
  const labels = new Map();
  const Web = {
    nextId: 1,
    createView(url, opts) { const v = { id: this.nextId++, url, opts, on: {}, emitted: [], offscreen: false, destroyed: false }; views.push(v); return v.id; },
    setViewOffscreen(id, on) { views.find((v) => v.id === id).offscreen = on; },
    destroyView(id) { views.find((v) => v.id === id).destroyed = true; return true; },
    on(id, name, fn) { views.find((v) => v.id === id).on[name] = fn; },
    emit(id, name, payload) { views.find((v) => v.id === id).emitted.push([name, payload]); return true; },
  };
  const Nametags = {
    setLabel(id, text, dur, color) { labels.set(id, { text, dur, color }); },
    clearLabel(id) { labels.delete(id); },
  };
  const ctx = {
    Events, Web, Nametags, JSON, String, Number, Set,
    setTimeout(fn, ms) { timers.push({ fn, ms }); return timers.length; },
  };
  vm.runInNewContext(read("client/main.js"), ctx);
  return { Events, views, timers, labels };
}

test("client relays talking and draws labels", () => {
  const { Events, views, labels } = clientContext();
  Events.fire("resourceStart", "voice-subtitles");
  assert.equal(views.length, 1);
  const v = views[0];
  assert.equal(v.url, "http://127.0.0.1:47618/");
  assert.equal(v.opts.visible, false);
  assert.equal(v.offscreen, true);

  // Nothing is relayed before the page says it's ready.
  Events.fire("voice-subtitles:voice", { id: 9, name: "Nix", talking: true, distance: 300 });
  assert.equal(v.emitted.length, 0);
  v.on["avs:ready"]();
  Events.fire("voice-subtitles:voice", JSON.stringify({ id: 9, name: "Nix", talking: true, distance: 300 }));
  // (objects from the script's own realm: compare as JSON)
  assert.deepEqual(JSON.parse(JSON.stringify(v.emitted)), [["avs:voice", { id: 9, name: "Nix", talking: true, distance: 300 }]]);

  v.on["avs:label"]({ id: 9, text: "Over here!", durationMs: 0, color: 0xffc7ac63 });
  assert.deepEqual({ ...labels.get(9) }, { text: "Over here!", dur: 0, color: 0xffc7ac63 });
  v.on["avs:clear"]({ id: 9 });
  assert.equal(labels.has(9), false);

  // Bad input from the page is ignored.
  v.on["avs:label"]({ id: "9", text: "x" });
  v.on["avs:label"]("not json");
  assert.equal(labels.size, 0);
});

test("client retries quietly when the app isn't running", () => {
  const { Events, views, timers, labels } = clientContext();
  Events.fire("resourceStart", "voice-subtitles");
  const v = views[0];
  v.on["avs:ready"]();
  v.on["avs:label"]({ id: 3, text: "hi", durationMs: 1000 });
  Events.fire("browserLoadingFailed", { viewId: v.id });
  assert.equal(v.destroyed, true);
  assert.equal(labels.size, 0, "labels are cleared");
  assert.equal(timers.length, 1);
  assert.equal(timers[0].ms, 15000);
  timers[0].fn();
  assert.equal(views.length, 2);

  // App closes later: the page reports it, labels go, and a retry is queued.
  views[1].on["avs:ready"]();
  views[1].on["avs:gone"]();
  assert.equal(views[1].destroyed, true);
  assert.equal(timers.length, 2);
});
