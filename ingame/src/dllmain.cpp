// ArcaneMP Voice Subtitles - experimental in-game captions.
//
// Loaded into the game only when the player explicitly asks for it from the
// companion app. It draws the companion app's captions on the game's own
// frames. It does not read or change game memory, does not touch input, and
// does not try to hide itself. Remove it from the companion app's tray menu,
// or close the game.
#include <windows.h>

#include "feed.h"
#include "renderer.h"

namespace {

HMODULE g_module = nullptr;

DWORD WINAPI Unload(LPVOID) {
    captions::RemoveHooks();
    captions::GlobalFeed().Stop();
    FreeLibraryAndExitThread(g_module, 0);
    return 0;  // not reached
}

DWORD WINAPI Startup(LPVOID) {
    // The feed calls back on its own thread when the app sends "unload";
    // hand off to a fresh thread so the feed thread can exit first.
    captions::GlobalFeed().Start([] { CloseHandle(CreateThread(nullptr, 0, Unload, nullptr, 0, nullptr)); });
    if (!captions::InstallHooks()) {
        captions::GlobalFeed().SetStatus(captions::Status::Unsupported);
    }
    return 0;
}

}  // namespace

BOOL APIENTRY DllMain(HMODULE module, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        g_module = module;
        DisableThreadLibraryCalls(module);
        HANDLE t = CreateThread(nullptr, 0, Startup, nullptr, 0, nullptr);
        if (t) CloseHandle(t);
    }
    return TRUE;
}
