// hall_hp_logic.hpp: which quests --hall-solo-hp takes down, and by how much.

#include "hall_hp_logic.hpp"

#include "check.hpp"

int main() {
    using namespace mhf::mhfu;
    // The hall's quests only.
    MHF_CHECK(!hall_quest(0) && hall_quest(1) && hall_quest(999) && hall_quest(1000) && hall_quest(2001) && hall_quest(3999) && !hall_quest(4000));
    MHF_CHECK(!hall_quest(10101) && !hall_quest(11001) && !hall_quest(20001) && !hall_quest(30001));
    MHF_CHECK(hall_hp_factor(50, 10101, 1, false) == 1.0f); // a village quest
    MHF_CHECK(hall_hp_factor(50, 4001, 1, false) == 1.0f);  // a treasure hunt
    // Off, or online, changes nothing.
    MHF_CHECK(hall_hp_factor(0, 1001, 1, false) == 1.0f);
    MHF_CHECK(hall_hp_factor(50, 1001, 1, true) == 1.0f);
    // The percent for one hunter, all of it for four, even steps between.
    MHF_CHECK(hall_hp_factor(50, 1001, 1, false) == 0.5f);
    MHF_CHECK(hall_hp_factor(70, 3001, 1, false) == 0.7f);
    MHF_CHECK(hall_hp_factor(40, 1001, 3, false) > 0.79f && hall_hp_factor(40, 1001, 3, false) < 0.81f);
    MHF_CHECK(hall_hp_factor(50, 1001, 4, false) == 1.0f);
    MHF_CHECK(hall_hp_factor(50, 1001, 0, false) == 0.5f); // no hunter read: as one
    MHF_CHECK(hall_hp_factor(50, 1001, 9, false) == 1.0f);
    // A setting's value comes to one of the choices.
    MHF_CHECK(hall_hp_choice(0) == 0 && hall_hp_choice(-5) == 0);
    MHF_CHECK(hall_hp_choice(50) == 50 && hall_hp_choice(80) == 80);
    MHF_CHECK(hall_hp_choice(1) == 50 && hall_hp_choice(64) == 60 && hall_hp_choice(100) == 80);
    return mhf::test::finish("mhfu hall hp");
}
