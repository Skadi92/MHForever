// Pokke by night (games/mhfu/host/pokke_night_logic.hpp): which packs are graded, that a broken one is left alone, and
// that flames stay in their range. Made-up packs: no game data.

#include "check.hpp"
#include "pokke_night_logic.hpp"

#include <bit>
#include <vector>

using namespace mhf::mhfu::night;

namespace {

using File = std::vector<std::uint8_t>;
void put(File &f, std::size_t at, std::uint32_t v, std::size_t bytes = 4) {
    for (std::size_t k = 0; k < bytes; ++k) f[at + k] = static_cast<std::uint8_t>(v >> (8 * k));
}

File model(std::uint16_t meshes) { // no groups: its header only
    File f(0x40 + meshes * std::size_t{0x18});
    put(f, 0, 0x006F6D70);
    for (std::size_t k = 0; k < 3; ++k) put(f, 0x10 + k * 4, std::bit_cast<std::uint32_t>(1000.0f));
    put(f, 0x1C, meshes, 2);
    put(f, 0x20, 0x40);
    return f;
}
constexpr std::size_t kPicture = 16 + 16 + 16 + 16 + 4 * 4; // header, pixel header, 16 bytes of pixels, palette header, 4 colours
File textures(std::uint32_t count) {
    File f(16 + count * kPicture);
    put(f, 0, 0x484D542E);
    put(f, 8, count);
    for (std::uint32_t i = 0; i < count; ++i) {
        const std::size_t at = 16 + i * kPicture;
        put(f, at, kPicture);
        put(f, at + 12, 1);
        put(f, at + 16, 32); // the pixels' part: its header and 16 bytes
        put(f, at + 24, 5);  // 8-bit indices
        put(f, at + 48 + 8, 3); // 8888
        put(f, at + 48 + 12, 4);
        for (std::size_t c = 0; c < 4; ++c) put(f, at + 64 + c * 4, 0xFF000000u | static_cast<std::uint32_t>(0x404040 * c + 0x202020));
    }
    return f;
}
File pack(std::uint16_t still, std::uint16_t moving, std::uint32_t pictures) {
    const File parts[4] = {model(still), textures(pictures), model(moving), [] { File f(0xAA); put(f, 0, 2, 2); return f; }()};
    File out(4 + 4 * 8);
    put(out, 0, 4);
    for (std::size_t i = 0; i < 4; ++i) {
        put(out, 4 + i * 8, static_cast<std::uint32_t>(out.size()));
        put(out, 8 + i * 8, static_cast<std::uint32_t>(parts[i].size()));
        out.insert(out.end(), parts[i].begin(), parts[i].end());
    }
    return out;
}

} // namespace

int main() {
    // The village: darker, its flames' texture (6) as it was.
    const File day = pack(22, 20, 42);
    File village = day;
    MHF_CHECK(pack_size(village) == village.size());
    MHF_CHECK(grade_pack(village, kPokke));
    const std::size_t first = 4 + 32 + (0x40 + 22 * 0x18) + 16;
    MHF_CHECK(village[first + 64 + 12] < day[first + 64 + 12] / 2);            // the lightest colour
    MHF_CHECK(village[first + 64 + 12 + 3] == 0xFF);                           // its alpha
    MHF_CHECK(village[first + 32] == 1);                                       // one pixel moved to the nearest colour
    for (std::size_t k = 0; k < kPicture; ++k) MHF_CHECK(village[first + 6 * kPicture + k] == day[first + 6 * kPicture + k]);
    // The House draws from the same pack, and keeps nearly all of it.
    File house = day;
    MHF_CHECK(grade_pack(house, kHouse));
    MHF_CHECK(house != village && house[first + 64 + 12] == day[first + 64 + 12]);
    // The same pack for another stage, another pack, and broken ones: nothing changes.
    File other = day;
    MHF_CHECK(!grade_pack(other, 0x11) && other == day);
    File unknown = pack(3, 4, 5);
    const File unknown_day = unknown;
    MHF_CHECK(!grade_pack(unknown, kPokke) && unknown == unknown_day);
    File cut = day;
    cut.resize(cut.size() / 2);
    const File cut_day = cut;
    MHF_CHECK(!grade_pack(cut, kPokke) && cut == cut_day);
    MHF_CHECK(!grade_pack({}, kPokke));
    // Garbage in a model's tables: no read or write outside it.
    File wild = day;
    for (std::size_t at = 4 + 32 + 0x20; at < 4 + 32 + 0x40 + 22 * 0x18; ++at) wild[at] = static_cast<std::uint8_t>(at * 37);
    (void)grade_pack(wild, kPokke);
    // The School's five pictures.
    File school = textures(5);
    const File school_day = school;
    MHF_CHECK(grade_school(school) && school != school_day);
    File four = textures(4);
    MHF_CHECK(!grade_school(four));
    // Flames.
    for (const Flame kind : {Flame::Lantern, Flame::Fire, Flame::Forge, Flame::Candle})
        for (std::uint32_t frame = 0; frame < 20000; ++frame) {
            const float level = flame_level(kind, 1, frame);
            MHF_CHECK(level > 0.3f && level < 1.15f);
        }
    MHF_CHECK(warm_lights(kPokke).size() == 6 && warm_lights(kHouse).size() == 2 && warm_lights(kFarm).empty());
    return mhf::test::finish("mhfu_pokke_night");
}
