#pragma once

// --hall-solo-hp <percent>: in an offline Gathering Hall quest, the large monsters have that percent of their health
// (docs/06-mhfu-module.md section 9). The game's hp(unit, stat) of game_task multiplies the monster's base health by its
// row of the quest's stat table; the hook takes the result down before it is rounded, so health and its maximum are set
// from it as the game sets them, once at the spawn.

#include "hall_hp_logic.hpp"
#include "mhfu_region_data.hpp" // generated from this release's regions/<disc>/symbols.toml [data]

namespace mhf::psp {
class Runtime;
}

namespace mhf::mhfu {

inline constexpr bool kHallHpMapped = psp::generated::mhfu_region_data::mh_monster_species.has_value() &&
                                      psp::generated::mhfu_region_data::mh_quest_object.has_value() &&
                                      psp::generated::mhfu_region_data::mh_game_sys_ptr.has_value();

void attach_hall_hp(psp::Runtime &runtime, int percent);
void set_hall_hp(int percent); // the in-game menu changes it while playing; a monster already out keeps its health

} // namespace mhf::mhfu
