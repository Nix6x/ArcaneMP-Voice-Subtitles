#include "protocol.h"

#include <cstdlib>

namespace captions {
namespace {

std::vector<std::string> Split(const std::string& s, char sep) {
    std::vector<std::string> out;
    size_t start = 0;
    for (;;) {
        size_t pos = s.find(sep, start);
        out.emplace_back(s.substr(start, pos == std::string::npos ? std::string::npos : pos - start));
        if (pos == std::string::npos) break;
        start = pos + 1;
    }
    return out;
}

float F(const std::string& s, float def, float lo, float hi) {
    char* end = nullptr;
    float v = std::strtof(s.c_str(), &end);
    if (end == s.c_str()) return def;
    return v < lo ? lo : (v > hi ? hi : v);
}

uint32_t Rgb(const std::string& s, uint32_t def) {
    std::string h = (!s.empty() && s[0] == '#') ? s.substr(1) : s;
    if (h.size() != 6) return def;
    char* end = nullptr;
    unsigned long v = std::strtoul(h.c_str(), &end, 16);
    return (end && *end == 0) ? static_cast<uint32_t>(v) : def;
}

}  // namespace

bool Parse(const std::string& data, State* out, bool* unload) {
    *unload = false;
    if (data.size() > 16384) return false;
    State st;
    bool versioned = false;
    for (const std::string& rec : Split(data, '\n')) {
        if (rec.empty()) continue;
        std::vector<std::string> f = Split(rec, '\x1f');
        const std::string& kind = f[0];
        if (kind == "U") {
            *unload = true;
            return true;
        } else if (kind == "V" && f.size() >= 2) {
            versioned = std::atoi(f[1].c_str()) == kProtocolVersion;
        } else if (kind == "S" && f.size() >= 10) {
            Style& s = st.style;
            s.font_px = F(f[1], 28.f, 10.f, 96.f);
            s.anchor_top = f[2] == "top";
            s.margin_pct = F(f[3], 12.f, 0.f, 90.f);
            s.max_width_pct = F(f[4], 60.f, 20.f, 100.f);
            s.bg_opacity = F(f[5], 0.6f, 0.f, 1.f);
            s.alignment = f[6] == "left" ? 1 : (f[6] == "right" ? 2 : 0);
            s.text_rgb = Rgb(f[7], s.text_rgb);
            s.outline_px = F(f[8], 2.f, 0.f, 8.f);
            s.max_rows = static_cast<int>(F(f[9], 3.f, 1.f, 10.f));
        } else if (kind == "L" && f.size() >= 7 && st.lines.size() < 10) {
            Line l;
            l.rgb = Rgb(f[1], l.rgb);
            l.tag = f[2].substr(0, 24);
            l.live = f[3] == "1";
            l.opacity = F(f[4], 1.f, 0.f, 1.f);
            l.speaker = f[5].substr(0, 40);
            l.text = f[6].substr(0, 2000);
            st.lines.push_back(std::move(l));
        }
    }
    if (!versioned) return false;
    *out = std::move(st);
    return true;
}

}  // namespace captions
