# In-game mode (experimental)

`arcane_captions_ingame.dll` draws the companion app's captions inside Hogwarts Legacy's own
frames, so they also show in exclusive fullscreen. **The passive overlay is the recommended
path.** Use this only if the overlay doesn't work for you.

## Risks

- It is loaded into `HogwartsLegacy.exe` and hooks DirectX 12 (`IDXGISwapChain::Present`,
  `ResizeBuffers` and `ID3D12CommandQueue::ExecuteCommandLists`). ArcaneMP already hooks the same
  swap chain for its own overlay, so the two can clash and crash the game.
- ArcaneMP verifies its build and resources and runs its own protection (HermesGuard). A foreign
  DLL in the game process may look like tampering, and a server may kick or ban you for it.
- Not tested against ArcaneMP or every game update. Use it at your own risk, and only on servers
  that allow it.

## What it does and doesn't do

- Draws caption panels with Dear ImGui on top of each frame. Nothing else.
- Never reads or writes game memory, never touches input, writes no files, makes no network
  connections other than `127.0.0.1` to the companion app.
- Loads with the ordinary `LoadLibraryW` route and makes no attempt to hide.
- Off by default. The app asks before it can be turned on (Settings → In-game mode), and the DLL
  is only loaded when you pick **Load captions into the game** from the tray menu.
- **Remove captions from the game** in the tray menu unhooks and unloads it. If it stops
  answering, the passive overlay takes over again automatically.

## How it talks to the app

Localhost UDP only. The app sends the caption state to port 47616 (format in
[`src/protocol.h`](src/protocol.h)); the DLL sends a heartbeat to port 47617 saying whether it is
`waiting`, `rendering` or `unsupported`. The app hides its own overlay only while the DLL says
`rendering`.

## Build

Visual Studio 2022 with the C++ workload, and CMake:

```
cmake -S ingame -B ingame/build -A x64
cmake --build ingame/build --config Release --target arcane_captions_ingame
```

From Linux with MinGW-w64: `cmake -S ingame -B build-mingw -DCMAKE_TOOLCHAIN_FILE=ingame/mingw-toolchain.cmake -DCMAKE_BUILD_TYPE=Release`.

Dependencies are fetched by CMake: [Dear ImGui](https://github.com/ocornut/imgui) v1.91.9 (MIT)
and [MinHook](https://github.com/TsudaKageyu/minhook) v1.3.4 (BSD-2-Clause).
