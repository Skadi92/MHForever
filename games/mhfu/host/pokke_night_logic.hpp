#pragma once

// Pokke Village at night (--pokke-night): turning a stage's pack, as the game has just loaded it, from day to night.
// Only bytes in, bytes out: the hooks are in pokke_night.cpp. Tested without game data (tests/test_pokke_night.cpp).
//
// Ported from Whetstone's night village by vallode (https://github.com/vallode/mhfu-blacksmith, GPL-3.0-or-later,
// packages/whetstone/blob/village-night.c): the curves, tables and light places are its own. See THIRD_PARTY.md.

#include <array>
#include <cstdint>
#include <span>

namespace mhf::mhfu::night {

// Stage ids, as the hunter's area names them out of a quest.
inline constexpr std::uint16_t kKitchen = 0x0D, kFarm = 0x2E, kHouse = 0x42, kHall = 0x55, kPokke = 0x8B;

enum class Flame : std::uint8_t { Lantern, Fire, Forge, Candle };

// A fire or a lantern: baked into the scenery's vertex colours, and lighting the characters near it.
struct WarmLight {
    float x, y, z;
    float radius;
    float max_y; // nothing above it is lit: a doorway's light stays off the snowy roof
    float intensity;
    Flame kind;
    float halo;      // radius of its glow (the village only)
    float halo_lift; // how far above the source the glow hangs
};
[[nodiscard]] std::span<const WarmLight> warm_lights(std::uint16_t stage); // the village's or the House's, else none

// How bright a source burns at a frame (about 1), and its colour then: a flame that dims also reddens.
[[nodiscard]] float flame_level(Flame kind, std::uint32_t source, std::uint32_t frame);
[[nodiscard]] std::array<float, 3> flame_colour(Flame kind, float level);
// Smooth noise in 0..1: a new value every 2^shift frames, eased into from the last.
[[nodiscard]] float drift(std::uint32_t frame, unsigned shift, std::uint32_t seed);

// Whole size of the pack that starts with `head` (its count and its entries' offsets and lengths), 0 when it is not one.
inline constexpr std::size_t kPackHead = 4 + 32 * 8;
[[nodiscard]] std::size_t pack_size(std::span<const std::uint8_t> head);

// Grades a stage's pack in place. `stage` tells the village from the House, which share a pack; the others are known by
// their mesh and texture counts. False, and nothing changed, for any other pack.
bool grade_pack(std::span<std::uint8_t> pack, std::uint16_t stage);

// The Training School's five menu pictures, in one texture file. False, and nothing changed, for any other data.
inline constexpr std::size_t kSchoolPicturesMax = 5 * 0x20000 + 16;
bool grade_school(std::span<std::uint8_t> file);

} // namespace mhf::mhfu::night
