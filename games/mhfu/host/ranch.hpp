#pragma once

// --ranch <folder or .pac>: a second place behind Pokke Farm's door, reached with Triangle (Square still goes to the
// Farm). Its pack is ours (docs/06-mhfu-module.md): the game opens a quest stage from the town, and while that door is
// the one taken the pack in memory is replaced before the game reads it. Quests on that stage are untouched.

#include <filesystem>

namespace mhf::psp {
class Runtime;
}

namespace mhf::mhfu {

// Without a usable pack the option does nothing, and says so once.
void attach_ranch(psp::Runtime &runtime, const std::filesystem::path &pack);

} // namespace mhf::mhfu
