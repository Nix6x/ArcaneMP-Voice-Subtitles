// D3D12 present hook that draws captions on top of the game's frame.
#pragma once

namespace captions {

// Installs the hooks. Returns false (and changes nothing) if D3D12 is not
// available or the hooks cannot be created.
bool InstallHooks();

// Disables the hooks, waits for the GPU and frees everything we created.
void RemoveHooks();

}  // namespace captions
