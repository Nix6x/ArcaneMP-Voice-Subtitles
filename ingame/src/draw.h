#pragma once

struct ImFont;

namespace captions {

struct State;

// Draws the caption panels with ImGui's foreground draw list, matching the
// look of the companion app's passive overlay.
void DrawCaptions(const State& state, ImFont* body, ImFont* header);

}  // namespace captions
