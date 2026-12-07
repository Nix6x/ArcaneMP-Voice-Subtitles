#include "draw.h"

#include <algorithm>
#include <cctype>
#include <cfloat>
#include <string>
#include <vector>

#include "imgui.h"
#include "imgui_internal.h"  // ImTextCharFromUtf8
#include "protocol.h"

namespace captions {
namespace {

constexpr uint32_t kNavy = 0x090E17;
constexpr uint32_t kGold = 0xC7B58B;
constexpr uint32_t kInkSoft = 0xA8A598;

ImU32 Col(uint32_t rgb, float alpha) {
    int a = static_cast<int>(alpha * 255.f + 0.5f);
    a = a < 0 ? 0 : (a > 255 ? 255 : a);
    return IM_COL32((rgb >> 16) & 0xFF, (rgb >> 8) & 0xFF, rgb & 0xFF, a);
}

uint32_t Lighter(uint32_t rgb, float k) {
    auto ch = [&](int shift) {
        float v = static_cast<float>((rgb >> shift) & 0xFF) * k;
        return static_cast<uint32_t>(v > 255.f ? 255.f : v) << shift;
    };
    return ch(16) | ch(8) | ch(0);
}

std::vector<std::string> Words(const std::string& text) {
    std::vector<std::string> out;
    std::string cur;
    for (char c : text) {
        if (c == ' ') {
            if (!cur.empty()) out.push_back(cur), cur.clear();
        } else {
            cur += c;
        }
    }
    if (!cur.empty()) out.push_back(cur);
    return out;
}

float Width(ImFont* f, float size, const std::string& s) {
    return f->CalcTextSizeA(size, FLT_MAX, 0.f, s.c_str()).x;
}

std::vector<std::string> Wrap(ImFont* f, float size, const std::string& text, float max_w) {
    std::vector<std::string> rows;
    std::string row;
    for (const std::string& w : Words(text)) {
        std::string candidate = row.empty() ? w : row + " " + w;
        if (!row.empty() && Width(f, size, candidate) > max_w) {
            rows.push_back(row);
            row = w;
        } else {
            row = candidate;
        }
    }
    if (!row.empty()) rows.push_back(row);
    return rows;
}

std::string Upper(const std::string& s) {
    std::string out = s;
    for (char& c : out)
        if (static_cast<unsigned char>(c) < 0x80) c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
    return out;
}

// Text drawn one glyph at a time with extra spacing, for the small caps captions.
float SpacedWidth(ImFont* f, float size, const std::string& s, float spacing) {
    float w = 0.f;
    const char* p = s.c_str();
    const char* end = p + s.size();
    while (p < end) {
        unsigned int c = 0;
        int n = ImTextCharFromUtf8(&c, p, end);
        if (n <= 0) break;
        w += f->CalcTextSizeA(size, FLT_MAX, 0.f, p, p + n).x + spacing;
        p += n;
    }
    return w > 0 ? w - spacing : 0.f;
}

void DrawSpaced(ImDrawList* dl, ImFont* f, float size, ImVec2 pos, ImU32 col, const std::string& s, float spacing) {
    const char* p = s.c_str();
    const char* end = p + s.size();
    while (p < end) {
        unsigned int c = 0;
        int n = ImTextCharFromUtf8(&c, p, end);
        if (n <= 0) break;
        dl->AddText(f, size, pos, col, p, p + n);
        pos.x += f->CalcTextSizeA(size, FLT_MAX, 0.f, p, p + n).x + spacing;
        p += n;
    }
}

void DrawOutlined(ImDrawList* dl, ImFont* f, float size, ImVec2 pos, ImU32 col, ImU32 outline, float px,
                  const std::string& s) {
    if (px > 0.f) {
        static const float kDirs[8][2] = {{-1, 0}, {1, 0}, {0, -1}, {0, 1}, {-.7f, -.7f}, {.7f, -.7f}, {-.7f, .7f}, {.7f, .7f}};
        for (const auto& d : kDirs) dl->AddText(f, size, ImVec2(pos.x + d[0] * px, pos.y + d[1] * px), outline, s.c_str());
    }
    dl->AddText(f, size, pos, col, s.c_str());
}

struct Block {
    const Line* line;
    std::vector<std::string> rows;
    std::string header;  // "SPEAKER 1  ·  CROSSTALK" parts drawn separately
    float w = 0.f, h = 0.f;
};

}  // namespace

void DrawCaptions(const State& state, ImFont* body, ImFont* header) {
    if (state.lines.empty() || !body) return;
    if (!header) header = body;
    const Style& s = state.style;
    ImGuiIO& io = ImGui::GetIO();
    ImDrawList* dl = ImGui::GetForegroundDrawList();

    const float k = s.font_px / 28.f;
    const float size = s.font_px;
    const float hsize = std::max(11.f, s.font_px * 0.5f);
    const float hspacing = hsize * 0.25f;
    const float pad_x = 18.f * k, pad_y = 9.f * k, header_gap = 3.f * k, line_gap = 8.f * k;
    const float line_h = size * 1.25f;
    const float header_h = hsize * 1.3f;
    const float max_text_w = io.DisplaySize.x * s.max_width_pct / 100.f - 2 * pad_x;
    const std::string sep = "\xC2\xB7";  // ·

    std::vector<Block> blocks;
    float total_h = 0.f;
    for (const Line& l : state.lines) {
        Block b{&l};
        b.rows = Wrap(body, size, l.text, max_text_w);
        if (static_cast<int>(b.rows.size()) > s.max_rows) {
            b.rows.erase(b.rows.begin(), b.rows.end() - s.max_rows);
            b.rows.front() = "\xE2\x80\xA6" + b.rows.front();  // …
        }
        float text_w = 0.f;
        for (const auto& r : b.rows) text_w = std::max(text_w, Width(body, size, r));
        float head_w = 0.f;
        if (!l.speaker.empty()) head_w += SpacedWidth(header, hsize, Upper(l.speaker), hspacing);
        if (!l.tag.empty()) {
            if (head_w > 0) head_w += SpacedWidth(header, hsize, "  " + sep + "  ", hspacing);
            head_w += SpacedWidth(header, hsize, Upper(l.tag), hspacing);
        }
        b.w = std::max(text_w, head_w) + 2 * pad_x;
        b.h = b.rows.size() * line_h + 2 * pad_y + ((head_w > 0) ? header_h + header_gap : 0.f);
        total_h += b.h;
        blocks.push_back(std::move(b));
    }
    total_h += line_gap * (blocks.size() - 1);

    const float margin = io.DisplaySize.y * s.margin_pct / 100.f;
    float y = s.anchor_top ? margin : io.DisplaySize.y - margin - total_h;
    const float margin_x = io.DisplaySize.x * (100.f - s.max_width_pct) / 200.f;

    for (const Block& b : blocks) {
        const Line& l = *b.line;
        const float a = l.opacity;
        float x0 = s.alignment == 1 ? margin_x : (s.alignment == 2 ? io.DisplaySize.x - margin_x - b.w : (io.DisplaySize.x - b.w) / 2);
        ImVec2 p0(x0, y), p1(x0 + b.w, y + b.h);
        if (s.bg_opacity > 0.f) {
            dl->AddRectFilled(p0, p1, Col(kNavy, s.bg_opacity * a));
            dl->AddRect(p0, p1, Col(kGold, (0.18f + 0.25f * s.bg_opacity) * a));
        }
        if (!l.speaker.empty())
            dl->AddRectFilled(p0, ImVec2(p0.x + std::max(2.f, 3.f * k), p1.y), Col(l.rgb, (l.live ? 1.f : 0.45f) * a));

        float ty = y + pad_y;
        if (!l.speaker.empty() || !l.tag.empty()) {
            std::string name = Upper(l.speaker), tag = Upper(l.tag), mid = "  " + sep + "  ";
            float hw = (name.empty() ? 0 : SpacedWidth(header, hsize, name, hspacing)) +
                       (!name.empty() && !tag.empty() ? SpacedWidth(header, hsize, mid, hspacing) : 0) +
                       (tag.empty() ? 0 : SpacedWidth(header, hsize, tag, hspacing));
            float hx = s.alignment == 1 ? x0 + pad_x : (s.alignment == 2 ? x0 + b.w - pad_x - hw : x0 + (b.w - hw) / 2);
            if (!name.empty()) {
                DrawSpaced(dl, header, hsize, ImVec2(hx, ty), Col(Lighter(l.rgb, 1.35f), a), name, hspacing);
                hx += SpacedWidth(header, hsize, name, hspacing);
            }
            if (!tag.empty()) {
                if (!name.empty()) {
                    DrawSpaced(dl, header, hsize, ImVec2(hx, ty), Col(kInkSoft, a), mid, hspacing);
                    hx += SpacedWidth(header, hsize, mid, hspacing);
                }
                DrawSpaced(dl, header, hsize, ImVec2(hx, ty), Col(kInkSoft, a), tag, hspacing);
            }
            ty += header_h + header_gap;
        }
        for (const auto& r : b.rows) {
            float rw = Width(body, size, r);
            float rx = s.alignment == 1 ? x0 + pad_x : (s.alignment == 2 ? x0 + b.w - pad_x - rw : x0 + (b.w - rw) / 2);
            DrawOutlined(dl, body, size, ImVec2(rx, ty), Col(s.text_rgb, a), IM_COL32(0, 0, 0, static_cast<int>(220 * a)),
                         s.outline_px * 0.5f, r);
            ty += line_h;
        }
        y += b.h + line_gap;
    }
}

}  // namespace captions
