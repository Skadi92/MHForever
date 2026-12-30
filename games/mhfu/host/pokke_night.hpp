#pragma once

// --pokke-night, --pokke-night-always: Pokke Village, the House, the Farm, the Kitchen, the Gathering Hall and the
// Training School by night. The stages' packs are graded in memory as they load (pokke_night_logic.hpp); the fires
// light the characters, and the sky, the glows, the mist and the Farm's fireflies are drawn into the game's own
// display list (docs/06-mhfu-module.md). Nothing is saved and nothing is sent: other players see their own village.
//
// Ported from Whetstone's night village by vallode: see pokke_night_logic.hpp.

#include <filesystem>

namespace mhf::psp {
class Runtime;
}

namespace mhf::mhfu {

enum class PokkeNight { off, sometimes, always }; // sometimes: one time in three after a quest or a night's sleep

[[nodiscard]] bool pokke_night_mapped();
// `music`: a 44.1 kHz 16-bit stereo WAV of the player's, played in the village and the House by night. Without the
// file the village keeps its own music.
void attach_pokke_night(psp::Runtime &runtime, const std::filesystem::path &music, PokkeNight mode);
void set_pokke_night(PokkeNight mode); // the in-game menu; shows when a stage loads next

} // namespace mhf::mhfu
