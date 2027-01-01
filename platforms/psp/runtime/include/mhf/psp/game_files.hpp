#pragma once

// Files of the game for host code: a model it hands to the game's own functions, say.

#include <cstdint>
#include <span>
#include <vector>

namespace mhf::psp {

struct RuntimeOptions;

// Files of DATA.BIN by their numbers, as the game gets them: the player's mods in place of its own. It opens the disc image
// for itself and touches nothing of a running game, so that host code can read on a thread of its own. A file that cannot
// be read comes back empty.
[[nodiscard]] std::vector<std::vector<std::uint8_t>> read_game_files(const RuntimeOptions &options, std::span<const std::uint32_t> numbers);

} // namespace mhf::psp
