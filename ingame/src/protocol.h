// Caption state sent by the companion app (arcane_subtitles/ingame.py) to this DLL.
//
// One UDP datagram on 127.0.0.1:47616 holds the whole state. Records are
// separated by '\n' and fields by '\x1f' (ASCII unit separator):
//
//   V <ver>
//   S <font_px> <anchor> <margin_pct> <max_width_pct> <bg_opacity> <alignment> <text_rgb> <outline_px> <max_rows>
//   L <rgb> <tag> <live 0|1> <opacity 0..1> <speaker> <text>      (zero or more)
//   U                                                             (unload the DLL)
//
// The DLL answers with a heartbeat to 127.0.0.1:47617 once a second:
//   "arcane-ingame 1 <status>"   status = waiting | rendering | unsupported
#pragma once

#include <cstdint>
#include <string>
#include <vector>

namespace captions {

constexpr int kProtocolVersion = 1;
constexpr uint16_t kStatePort = 47616;
constexpr uint16_t kHeartbeatPort = 47617;

struct Style {
    float font_px = 28.f;
    bool anchor_top = false;
    float margin_pct = 12.f;
    float max_width_pct = 60.f;
    float bg_opacity = 0.6f;
    int alignment = 0;  // 0 center, 1 left, 2 right
    uint32_t text_rgb = 0xE8E3D7;
    float outline_px = 2.f;
    int max_rows = 3;
};

struct Line {
    uint32_t rgb = 0xC7B58B;
    std::string tag;
    bool live = false;
    float opacity = 1.f;
    std::string speaker;
    std::string text;
};

struct State {
    Style style;
    std::vector<Line> lines;
};

// Parses one datagram. Returns false if it is not a valid state message.
// Sets *unload when the datagram asks the DLL to unload.
bool Parse(const std::string& data, State* out, bool* unload);

}  // namespace captions
