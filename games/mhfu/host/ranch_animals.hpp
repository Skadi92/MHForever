#pragma once

// A few small monsters in the ranch's pens, drawn and animated by the game's own functions but moved by us
// (ranch_animals_herd.hpp): no monster of the game, no AI, and only while the ranch is the place shown. Their models come
// from the player's own game when the ranch is first visited.

#include <cstdint>
#include <filesystem>
#include <span>

namespace mhf::psp {
class Runtime;
}

namespace mhf::mhfu {

// `pens`: the file that says who lives where (ranch_animals_place.hpp), `pack` the ranch's own stage. Without a usable
// file the pens stay empty, and the log says so once.
void attach_ranch_animals(psp::Runtime &runtime, const std::filesystem::path &pens, std::span<const std::uint8_t> pack);

// The ranch is the stage in memory from now on; or no longer.
void ranch_animals_arrive(psp::Runtime &runtime);
void ranch_animals_leave();

} // namespace mhf::mhfu
