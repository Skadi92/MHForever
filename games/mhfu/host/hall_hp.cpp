#include "hall_hp.hpp"

#include "mhf/psp/runtime.hpp"

#include <atomic>
#include <cstdint>

namespace mhf::mhfu {
namespace {

namespace region = psp::generated::mhfu_region_data;
constexpr std::uint32_t kUnitSpecies = 0x1E8;                 // u8, the monster's emID
constexpr std::uint32_t kSpeciesSize = 0x1D0, kSpeciesStatSet = 0x14F; // s8: 0 for small monsters
constexpr std::uint32_t kQuestFile = 0x50, kQuestFileId = 0x64;
constexpr std::uint32_t kGamePlayerPresent = 0x30, kGamePlayerStride = 0x8C, kHunters = 4;
constexpr std::uint32_t kHealth = 0;

std::atomic<int> percent{0};
std::uint32_t unit = 0, stat = ~0u; // of the hp() call under way

bool plausible(std::uint32_t address) { return address >= 0x08800000u && address < 0x0A000000u; }

void on_entry(psp::Runtime &, psp::Context &ctx) {
    unit = ctx.gpr[4];
    stat = static_cast<std::uint32_t>(static_cast<std::int16_t>(ctx.gpr[5]));
}

void on_scale(psp::Runtime &rt, psp::Context &ctx) {
    const int p = percent.load();
    if (p == 0 || stat != kHealth || !plausible(unit)) return;
    stat = ~0u;
    auto &mem = rt.memory();
    const std::uint32_t species = mem.load8(unit + kUnitSpecies);
    if (static_cast<std::int8_t>(mem.load8(*region::mh_monster_species + species * kSpeciesSize + kSpeciesStatSet)) < 1) return;
    const std::uint32_t quest = mem.load32(*region::mh_quest_object);
    if (!plausible(quest)) return;
    const std::uint32_t file = mem.load32(quest + kQuestFile);
    if (!plausible(file)) return;
    int hunters = 0;
    if (const std::uint32_t game = mem.load32(*region::mh_game_sys_ptr); plausible(game)) {
        for (std::uint32_t slot = 0; slot < kHunters; ++slot)
            if (mem.load8(game + kGamePlayerPresent + slot * kGamePlayerStride) != 0) ++hunters;
    }
    const float factor = hall_hp_factor(p, mem.load16(file + kQuestFileId), hunters, rt.adhoc_in_hall());
    if (factor < 1.0f) ctx.fpr[0] *= factor;
}

} // namespace

void set_hall_hp(int value) { percent = hall_hp_choice(value); }

void attach_hall_hp(psp::Runtime &rt, int value) {
    set_hall_hp(value);
    if constexpr (kHallHpMapped) {
        rt.register_hook("mh_monster_hp_entry", &on_entry);
        rt.register_hook("mh_monster_hp_scale", &on_scale);
    }
}

} // namespace mhf::mhfu
