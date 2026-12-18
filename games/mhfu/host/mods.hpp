#pragma once

// Applies the mods the launcher starts the game with (docs/21-mods.md) to the player's own copy, in memory: the files of
// DATA.BIN they replace or patch are served in place of the disc's as the game reads them, and patches to the
// executable's data are made before it starts. The disc image is never written.

#include "data_bin.hpp"
#include "mods/mod.hpp"

#include <cstdint>
#include <functional>
#include <map>
#include <span>
#include <string>
#include <vector>

namespace mhf::mhfu {

// The executable's data in memory: what lies in [start, end), past its code.
struct ExecutableData {
    std::uint32_t start = 0, end = 0;
    std::function<void(std::uint32_t address, std::span<std::uint8_t> bytes)> read;
    std::function<void(std::uint32_t address, std::span<const std::uint8_t> bytes)> write;
};

class ModdedData {
public:
    // Applies `mods` in order, later ones over earlier ones, each wholly or not at all. `raw` reads DATA.BIN's bytes as
    // they are on the disc. Returns what went wrong, by mod id: empty when it was applied.
    std::map<std::string, std::string> apply(const DataBin &data, const DataBin::Reader &raw, const std::vector<mods::Mod> &mods,
                                             const ExecutableData &executable);

    // Puts the changed bytes over `bytes`, just read at `offset` of DATA.BIN.
    void overlay(std::uint64_t offset, std::span<std::uint8_t> bytes) const;

    [[nodiscard]] std::size_t changed_files() const noexcept { return regions_.size(); }
    [[nodiscard]] std::size_t changed_hashes() const noexcept { return hashes_; }

private:
    std::map<std::uint64_t, std::vector<std::uint8_t>> regions_; // by offset in DATA.BIN, as the disc would hold them
    std::size_t hashes_ = 0;
};

} // namespace mhf::mhfu
