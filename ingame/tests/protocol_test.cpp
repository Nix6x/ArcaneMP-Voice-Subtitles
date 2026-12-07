#include <cassert>
#include <cstdio>

#include "protocol.h"

using namespace captions;

int main() {
    State st;
    bool unload = false;
    std::string ok =
        "V\x1f" "1\n"
        "S\x1f" "32\x1f" "top\x1f" "10\x1f" "50\x1f" "0.5\x1f" "left\x1f" "#e8e3d7\x1f" "2\x1f" "3\n"
        "L\x1f" "#7e98bd\x1f" "crosstalk\x1f" "1\x1f" "0.75\x1f" "Speaker 2\x1f" "Seventh floor\n";
    assert(Parse(ok, &st, &unload) && !unload);
    assert(st.style.font_px == 32.f && st.style.anchor_top && st.style.alignment == 1);
    assert(st.lines.size() == 1 && st.lines[0].rgb == 0x7E98BD && st.lines[0].live);
    assert(st.lines[0].speaker == "Speaker 2" && st.lines[0].text == "Seventh floor" && st.lines[0].tag == "crosstalk");

    assert(!Parse("S\x1f" "1", &st, &unload));        // no version record
    assert(!Parse("V\x1f" "99\n", &st, &unload));     // wrong version
    assert(Parse("U", &st, &unload) && unload);

    std::string clamp = "V\x1f" "1\nS\x1f" "500\x1f" "x\x1f" "-5\x1f" "5\x1f" "9\x1f" "?\x1f" "zz\x1f" "99\x1f" "0\n";
    assert(Parse(clamp, &st, &unload));
    assert(st.style.font_px == 96.f && !st.style.anchor_top && st.style.margin_pct == 0.f);
    assert(st.style.max_width_pct == 20.f && st.style.bg_opacity == 1.f && st.style.max_rows == 1);
    std::puts("protocol_test: ok");
    return 0;
}
