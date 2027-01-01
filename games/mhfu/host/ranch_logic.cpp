#include "ranch_logic.hpp"

#include <bit>
#include <cstring>

namespace mhf::mhfu::ranch {
namespace {

std::uint32_t word(std::span<const std::uint8_t> bytes, std::size_t at) {
    return std::uint32_t{bytes[at]} | std::uint32_t{bytes[at + 1]} << 8 | std::uint32_t{bytes[at + 2]} << 16 | std::uint32_t{bytes[at + 3]} << 24;
}

template <std::size_t N> void put16(std::array<std::uint8_t, N> &out, std::size_t at, std::uint16_t v) {
    out[at] = static_cast<std::uint8_t>(v);
    out[at + 1] = static_cast<std::uint8_t>(v >> 8);
}
template <std::size_t N> void put(std::array<std::uint8_t, N> &out, std::size_t at, float v) {
    const auto bits = std::bit_cast<std::uint32_t>(v);
    put16(out, at, static_cast<std::uint16_t>(bits));
    put16(out, at + 2, static_cast<std::uint16_t>(bits >> 16));
}

} // namespace

std::optional<std::string> pack_problem(std::span<const std::uint8_t> pack) {
    // Scenery, textures, props, light, camera, collision: count, then an offset and a length each.
    constexpr std::uint32_t kEntries = 6, kTable = 4 + kEntries * 8;
    constexpr const char *kMagic[kEntries] = {"pmo", ".TMH", "pmo", nullptr, nullptr, nullptr};
    constexpr std::uint32_t kLeast[kEntries] = {0x40, 0x10, 0x40, 170, 0x60, 0x10};
    if (pack.size() > kMaxPackBytes) return "it is " + std::to_string(pack.size()) + " bytes, more than " + std::to_string(kMaxPackBytes);
    if (pack.size() < kTable || word(pack, 0) != kEntries) return "it is not a stage pack of six files";
    for (std::uint32_t i = 0; i < kEntries; ++i) {
        const std::uint32_t at = word(pack, 4 + i * 8), size = word(pack, 8 + i * 8);
        const std::string name = "its file " + std::to_string(i);
        if (at < kTable || at % 16 != 0 || at > pack.size() || size > pack.size() - at) return name + " is outside the pack";
        if (size < kLeast[i]) return name + " is too short";
        if (kMagic[i] != nullptr && std::memcmp(pack.data() + at, kMagic[i], std::strlen(kMagic[i])) != 0) return name + " is not what the game reads there";
    }
    return std::nullopt;
}

std::array<std::uint8_t, kDoorBytes> door_record(std::uint16_t stage, const Place &arrival) {
    constexpr std::uint8_t kFade = 2, kOfflineTown = 4; // what the village's door to the Farm has; 8 would keep the pack
    std::array<std::uint8_t, kDoorBytes> out{};
    put16(out, 0, stage);
    out[2] = kFade | kOfflineTown;
    out[3] = 0xFF; // not one of the hall's doors
    put(out, 4, arrival.x);
    put(out, 8, arrival.y);
    put(out, 12, arrival.z);
    put16(out, 16, arrival.angle);
    return out;
}

std::array<std::uint8_t, kPointBytes> point_record(const Point &point) {
    std::array<std::uint8_t, kPointBytes> out{};
    put16(out, 2, point.type);
    put(out, 4, point.place.x);
    put(out, 8, point.place.y);
    put(out, 12, point.place.z);
    put(out, 16, point.radius);
    put16(out, 20, point.place.angle);
    put16(out, 22, point.door);
    return out;
}

std::array<std::uint8_t, kWaterBytes> water_list(std::uint32_t address) {
    constexpr std::uint8_t kScroll = 6;
    constexpr std::uint16_t kBackwards = 8; // the picture goes toward greater V, which is down the fall
    std::array<std::uint8_t, kWaterBytes> out{};
    const auto entry = [&](std::uint32_t k, std::uint8_t mesh, std::uint16_t turn) {
        const std::uint32_t at = k * kListEntry, scroll = 2 * kListEntry + k * kScrollBytes;
        out[at] = kScroll;
        out[at + 2] = kAlphaReference;
        out[at + 3] = mesh;
        put16(out, at + 4, static_cast<std::uint16_t>(address + scroll));
        put16(out, at + 6, static_cast<std::uint16_t>((address + scroll) >> 16));
        put16(out, scroll, kBackwards);
        put16(out, scroll + 4, turn); // +2 the same across, 0: not at all
    };
    entry(0, kRunningWater, kRunningTurn);
    entry(1, kStillWater, kStillTurn);
    return out;
}

std::uint16_t water_meshes(std::span<const std::uint8_t> pack) {
    constexpr std::size_t kSecondModel = 4 + 2 * 8, kMeshCount = 0x1C;
    const std::size_t at = word(pack, kSecondModel) + kMeshCount;
    const auto meshes = static_cast<std::uint16_t>(pack[at] | pack[at + 1] << 8);
    return static_cast<std::uint16_t>(meshes > kStillWater ? 2 : meshes > kRunningWater ? 1 : 0);
}

OwnDoor own_door(std::uint32_t table, std::uint32_t block) {
    OwnDoor out{block, 0};
    while ((static_cast<std::int64_t>(out.address) - static_cast<std::int64_t>(table)) % static_cast<std::int64_t>(kDoorBytes) != 0) out.address += 4;
    out.index = static_cast<std::uint32_t>(static_cast<std::int32_t>((static_cast<std::int64_t>(out.address) - static_cast<std::int64_t>(table)) / static_cast<std::int64_t>(kDoorBytes)));
    return out;
}

} // namespace mhf::mhfu::ranch
