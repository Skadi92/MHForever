#pragma once

// A monster's pack (emmodel/emNN.pac) as the player's game has it, cut down to the motions an animal of the ranch plays:
// Kelbi's goes from 336 KB to about 130. Bytes in, bytes out.

#include <cstdint>
#include <map>
#include <optional>
#include <span>
#include <vector>

namespace mhf::mhfu::ranch {

struct MonsterPack {
    std::vector<std::uint8_t> bytes; // to be placed at a multiple of 64
    std::uint32_t size = 0;
    std::uint32_t skeleton = 0, model = 0, mesh = 0, textures = 0, motions = 0; // offsets in `bytes`
    std::uint32_t joints = 0, meshes = 0, materials = 0, pictures = 0;
    std::map<int, int> frames; // length of each motion kept, in 60ths of a second
};

// Nothing when the pack is not one, or lacks one of the motions.
[[nodiscard]] std::optional<MonsterPack> read_monster_pack(std::span<const std::uint8_t> pack, std::span<const int> motions);

} // namespace mhf::mhfu::ranch
