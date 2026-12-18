#pragma once

// Mods for a game's data (docs/21-mods.md): a folder, or the .zip it was made from, with a mod.json and the files of the
// game's archive it replaces. This is what the launcher and the game programs share: reading, checking and installing
// one. Applying it to the game is the game program's work (games/mhfu/host/mods.hpp).

#include <array>
#include <cstdint>
#include <filesystem>
#include <map>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace mhf::mods {

// Bytes to change in place, when they are the ones the mod expects.
struct Patch {
    std::optional<std::uint32_t> file; // in this file of the game's archive, at `at`; none: in the executable's data, at address `at`
    std::uint32_t at = 0;
    std::vector<std::uint8_t> from, to; // the same length
};

struct Mod {
    std::string id; // a-z, 0-9, '-', '_' and '.': also its folder's name
    std::string name, version, author, description;
    std::vector<std::string> games; // the releases it is for, by disc id (ULES01213)
    std::vector<Patch> patches;
    std::map<std::uint32_t, std::filesystem::path> files; // whole files replaced: number in the archive, contents
};

// mod.json's contents; std::nullopt with a sentence for the player in `error`.
std::optional<Mod> parse(std::string_view json, std::string &error);

// The number in "files/<number>[-_ .]anything", or std::nullopt.
std::optional<std::uint32_t> file_number(std::string_view name);

// The mod in an unpacked folder.
std::optional<Mod> load(const std::filesystem::path &folder, std::string &error);

// Unpacks the mod in a .zip to `<folder>/<its id>`, over the one there. Only mod.json and files/ are taken. The mod is
// complete in a hidden folder before the one it replaces goes. `game`: the release it is added to, which it must be for.
std::optional<Mod> install(const std::filesystem::path &zip, const std::filesystem::path &folder, const std::string &game, std::string &error);

// What two mods both change, for the player ("file 123"), or empty.
std::string conflict(const Mod &a, const Mod &b);

// For the game's table of its files' hashes (games/mhfu/host/mods.cpp).
std::array<std::uint8_t, 20> sha1(std::span<const std::uint8_t> data);

// What the game says of the mods it was started with, for the launcher to show: one per mod, empty when it was applied.
void write_report(const std::filesystem::path &file, const std::map<std::string, std::string> &problems);
std::map<std::string, std::string> read_report(const std::filesystem::path &file);

} // namespace mhf::mods
