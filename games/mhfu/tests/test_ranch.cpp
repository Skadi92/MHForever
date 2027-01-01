// --ranch: the checks on its pack and the records the game reads (host/ranch_logic.cpp).

#include "ranch_logic.hpp"
#include "check.hpp"

#include <cstring>
#include <vector>

namespace ranch = mhf::mhfu::ranch;

namespace {

void put32(std::vector<std::uint8_t> &b, std::size_t at, std::uint32_t v) {
    for (std::size_t k = 0; k < 4; ++k) b[at + k] = static_cast<std::uint8_t>(v >> (8 * k));
}
std::vector<std::uint8_t> made_up_pack() {
    std::vector<std::uint8_t> b(0x40 + 6 * 0x100);
    put32(b, 0, 6);
    for (std::uint32_t i = 0; i < 6; ++i) put32(b, 4 + i * 8, 0x40 + i * 0x100), put32(b, 8 + i * 8, 0x100);
    std::memcpy(b.data() + 0x40, "pmo", 4);
    std::memcpy(b.data() + 0x140, ".TMH", 4);
    std::memcpy(b.data() + 0x240, "pmo", 4);
    return b;
}

} // namespace

int main() {
    const auto good = made_up_pack();
    MHF_CHECK(!ranch::pack_problem(good));
    MHF_CHECK(ranch::pack_problem({}).has_value());
    for (std::size_t size = 0; size < good.size(); size += 7) MHF_CHECK(ranch::pack_problem({good.data(), size}).has_value()); // cut short
    for (const auto &[at, value] : std::vector<std::pair<std::size_t, std::uint32_t>>{
             {0, 5}, {4, 0xFFFFFFF0u}, {8, 0xFFFFFFFFu}, {4, 0x10}, {4, 0x44}, {8, 0x20}, {0x40, 0}, {0x140, 0}, {0x240, 0}}) {
        auto bad = good;
        put32(bad, at, value);
        MHF_CHECK(ranch::pack_problem(bad).has_value());
    }
    auto large = good;
    large.resize(ranch::kMaxPackBytes);
    MHF_CHECK(!ranch::pack_problem(large));
    large.push_back(0);
    MHF_CHECK(ranch::pack_problem(large).has_value());

    const auto door = ranch::door_record(0x1234, {1.0f, -2.0f, 0.5f, 0x8001});
    const std::array<std::uint8_t, 20> door_bytes{0x34, 0x12, 6, 0xFF, 0, 0, 0x80, 0x3F, 0, 0, 0, 0xC0, 0, 0, 0, 0x3F, 1, 0x80, 0, 0};
    MHF_CHECK(door == door_bytes);
    const auto point = ranch::point_record({ranch::kPointItemBox, {1.0f, -2.0f, 0.5f, 0x8001}, 2.0f, 9});
    const std::array<std::uint8_t, 24> point_bytes{0, 0, 7, 0, 0, 0, 0x80, 0x3F, 0, 0, 0, 0xC0, 0, 0, 0, 0x3F, 0, 0, 0, 0x40, 1, 0x80, 9, 0};
    MHF_CHECK(point == point_bytes);

    // The water: two entries of the stage's list, and where each finds its scrolling.
    const auto water = ranch::water_list(0x08012340u);
    const std::array<std::uint8_t, 32> water_bytes{6, 0, 8, 1, 0x50, 0x23, 1, 8, 6, 0, 8, 2, 0x58, 0x23, 1, 8, 8, 0, 0, 0, 64, 0, 0, 0, 8, 0, 0, 0, 0, 8, 0, 0};
    MHF_CHECK(water == water_bytes);
    MHF_CHECK(0x10000 % ranch::kRunningTurn == 0 && 0x10000 % ranch::kStillTurn == 0);
    for (const auto &[meshes, drawn] : {std::pair{0, 0}, {1, 0}, {2, 1}, {3, 2}, {4, 2}}) {
        auto pack = good;
        pack[0x240 + 0x1C] = static_cast<std::uint8_t>(meshes);
        MHF_CHECK(ranch::water_meshes(pack) == drawn);
    }

    // Before or after the table, the game's sum (modulo 2^32) lands on the entry, which stays within the slack.
    for (const std::uint32_t block : {0x08012340u, 0x08012344u, 0x09F00008u, 0x09B03F78u}) {
        const auto own = ranch::own_door(0x09B03F78u, block);
        MHF_CHECK(0x09B03F78u + own.index * 20u == own.address);
        MHF_CHECK(own.address >= block && own.address < block + ranch::kDoorBytes);
    }
    return mhf::test::finish("ranch");
}
