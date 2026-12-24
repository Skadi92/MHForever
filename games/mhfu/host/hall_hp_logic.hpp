#pragma once

// --hall-solo-hp: what large monsters' health is multiplied by in a Gathering Hall quest (hall_hp.hpp).

#include <cstdint>

namespace mhf::mhfu {

inline constexpr int kHallHpPercents[] = {50, 60, 70, 80}; // the choices besides 0, off

// The quests of the Gathering Hall: low rank (1-1999, the first level's from 1), high rank (2000-2999) and G rank
// (3000-3999). The village's (10000-11999), the Training School's, the treasure hunts and the event quests keep
// their health.
constexpr bool hall_quest(std::uint16_t id) { return id >= 1 && id < 4000; }

// The percent of their health the quest's large monsters keep with `hunters` hunters (1-4): `percent` for one hunter,
// up in even steps to all of it for four, as the hall's quests are made for four. 1 when it doesn't apply: off (0), not
// a hall quest, or online, which isn't done yet.
constexpr float hall_hp_factor(int percent, std::uint16_t quest_id, int hunters, bool online) {
    if (percent <= 0 || percent >= 100 || online || !hall_quest(quest_id)) return 1.0f;
    if (hunters < 1) hunters = 1;
    if (hunters > 4) hunters = 4;
    return (static_cast<float>(percent) + static_cast<float>(100 - percent) * static_cast<float>(hunters - 1) / 3.0f) / 100.0f;
}

// A setting's value as one of the choices: 0, or the nearest of kHallHpPercents.
constexpr int hall_hp_choice(int value) {
    if (value <= 0) return 0;
    int best = kHallHpPercents[0];
    for (const int p : kHallHpPercents)
        if ((p > value ? p - value : value - p) < (best > value ? best - value : value - best)) best = p;
    return best;
}

} // namespace mhf::mhfu
