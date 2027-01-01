#pragma once

// What the ranch is made of besides its pack (ranch.hpp): the checks on the pack, and the records the game reads for a
// door and for a place's points. Bytes in, bytes out: nothing of the game here.

#include <array>
#include <cstdint>
#include <optional>
#include <span>
#include <string>

namespace mhf::mhfu::ranch {

// The largest pack taken. The Farm's own is 702,464 bytes at most of its upgrades, in the same memory.
inline constexpr std::size_t kMaxPackBytes = 760 * 1024;

struct Place {
    float x = 0, y = 0, z = 0;
    std::uint16_t angle = 0; // 0 looks toward +z, 0x8000 toward -z
};
struct Point {
    std::uint16_t type = 0;
    Place place{};
    float radius = 0;
    std::uint16_t door = 0; // for a door, its entry in the town's table
};
inline constexpr std::uint16_t kPointDoor = 1, kPointItemBox = 7;

// Where things are, in the place's own model (art/blend, layout.json of the ranch).
inline constexpr Place kEntrance{10000.0f, 0.0f, 12750.0f, 0x8000};
inline constexpr Place kExit{10000.0f, 0.0f, 12950.0f, 0};
inline constexpr float kExitRadius = 220.0f;
inline constexpr Place kItemBox{10430.0f, 0.0f, 10830.0f, 0};
inline constexpr float kItemBoxRadius = 240.0f; // from its middle: the hunter is stopped up to 195 away, at its corners

inline constexpr std::uint32_t kDoorBytes = 20, kPointBytes = 24;

// The water, in the pack's second model (tools/ranch/build_pack.py): mesh 1 runs, mesh 2 is still. The game draws them
// from a list of its own form, which scrolls their picture: frames for a whole turn, at 30 a second. The game's count
// of frames is 16 bits wide: with a power of two the picture does not jump when it starts again.
inline constexpr std::uint8_t kRunningWater = 1, kStillWater = 2;
inline constexpr std::uint16_t kRunningTurn = 64, kStillTurn = 2048;
inline constexpr std::uint8_t kAlphaReference = 8; // the stage's 0x80 hides what is less than half opaque
inline constexpr std::uint32_t kListEntry = 8, kScrollBytes = 8, kWaterBytes = 2 * (kListEntry + kScrollBytes);

// Two entries of a stage's list, then what they point to; `address` is where this is put.
[[nodiscard]] std::array<std::uint8_t, kWaterBytes> water_list(std::uint32_t address);
// How many of those entries the pack has a mesh for (a good pack: pack_problem).
[[nodiscard]] std::uint16_t water_meshes(std::span<const std::uint8_t> pack);

// Why the game could not load this stage pack; nothing when it can.
[[nodiscard]] std::optional<std::string> pack_problem(std::span<const std::uint8_t> pack);

[[nodiscard]] std::array<std::uint8_t, kDoorBytes> door_record(std::uint16_t stage, const Place &arrival);
[[nodiscard]] std::array<std::uint8_t, kPointBytes> point_record(const Point &point);

// The game finds a door at table + index * 20, whatever the index. Where in `block` (kDoorBytes of slack needed) an
// entry of our own can be, and its index.
struct OwnDoor {
    std::uint32_t address = 0, index = 0;
};
[[nodiscard]] OwnDoor own_door(std::uint32_t table, std::uint32_t block);

} // namespace mhf::mhfu::ranch
