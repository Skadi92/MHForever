// Applying mods to a made-up DATA.BIN and executable (no game data): what the game would read, the hashes, all or nothing.

#include "mods.hpp"

#include "check.hpp"

#include <algorithm>
#include <cstring>
#include <fstream>
#include <numeric>
#include <random>

using namespace mhf::mhfu;
using mhf::mods::Mod;
using mhf::mods::Patch;
using Bytes = std::vector<std::uint8_t>;

namespace {

constexpr std::uint32_t kBlock = DataBin::kBlockSize, kData = 0x08900000u;

void put32(Bytes &v, std::size_t at, std::uint32_t value) {
    for (int i = 0; i < 4; ++i) v[at + static_cast<std::size_t>(i)] = static_cast<std::uint8_t>(value >> (8 * i));
}

} // namespace

int main() {
    SubstitutionTable table{};
    std::iota(table.begin(), table.end(), std::uint8_t{0});
    std::mt19937 rng{3};
    std::shuffle(table.begin(), table.end(), rng);

    // File 0: 102 bytes. File 1: an overlay, 64 + 16 of code + 48 of data in one block. File 2: a movie, stored plain.
    std::vector<Bytes> files{Bytes(102, 0x11), Bytes(kBlock, 0), Bytes(kBlock, 0x22)};
    std::memcpy(files[1].data(), "MWo3", 4);
    put32(files[1], 12, 16);
    put32(files[1], 16, 48);
    std::memcpy(files[2].data(), "PSMF", 4);
    Bytes disc(4 * kBlock, 0), header(kBlock, 0);
    for (std::uint32_t i = 0; i < 4; ++i) put32(header, i * 4, i + 1);
    disc.resize(4 * kBlock);
    header[16] = 0;
    put32(header, 20, 102);
    scramble(header, table, 0);
    std::copy(header.begin(), header.end(), disc.begin());
    for (std::uint32_t i = 0; i < 3; ++i) {
        Bytes b = files[i];
        b.resize(kBlock);
        if (i != 2) scramble(b, table, i + 1);
        std::copy(b.begin(), b.end(), disc.begin() + (i + 1) * kBlock);
    }
    const DataBin::Reader raw = [&](std::uint64_t offset, std::size_t size) {
        return Bytes(disc.begin() + static_cast<std::ptrdiff_t>(offset), disc.begin() + static_cast<std::ptrdiff_t>(offset + size));
    };
    const auto data = DataBin::open(raw, disc.size(), {table});
    MHF_CHECK(data && data->files().size() == 3 && data->files()[0].size == 102);
    if (!data) return mhf::test::finish("mhfu_mods");

    // The executable's data: values, then the table of hashes.
    Bytes memory(256, 0);
    std::iota(memory.begin(), memory.begin() + 64, std::uint8_t{0});
    for (std::size_t i = 0; i < 2; ++i) {
        const auto h = mhf::mods::sha1(files[i]);
        std::copy(h.begin(), h.end(), memory.begin() + 100 + static_cast<std::ptrdiff_t>(i * 20));
    }
    const Bytes memory_before = memory;
    ExecutableData exe{kData, kData + 256,
                       [&](std::uint32_t a, std::span<std::uint8_t> b) { std::copy_n(memory.begin() + (a - kData), b.size(), b.begin()); },
                       [&](std::uint32_t a, std::span<const std::uint8_t> b) { std::copy(b.begin(), b.end(), memory.begin() + (a - kData)); }};

    const auto folder = std::filesystem::temp_directory_path() / "mhf-test-mhfu-mods";
    std::filesystem::create_directories(folder);
    const auto file = [&](const std::string &name, std::size_t size, char value) {
        std::ofstream(folder / name, std::ios::binary | std::ios::trunc) << std::string(size, value);
        return folder / name;
    };
    const auto make = [](const std::string &id) { Mod m; m.id = id; return m; };
    // What the game reads now, through the same reader.
    const auto game_reads = [&](const ModdedData &modded, std::uint32_t id) {
        const auto moved = DataBin::open([&](std::uint64_t o, std::size_t n) { Bytes b = raw(o, n); modded.overlay(o, b); return b; }, disc.size(), {table});
        return moved->read(id);
    };

    Mod whole = make("whole"), patch = make("patch"), late = make("late"), big = make("big"), code = make("code"), wrong = make("wrong"),
        outside = make("outside"), unknown = make("unknown"), overlay_data = make("overlay-data"), movie = make("movie");
    whole.files[0] = file("0", 50, 'A');
    patch.patches = {Patch{0u, 1, {'A'}, {'B'}}, Patch{std::nullopt, kData + 2, {2, 3}, {9, 9}}};
    late.patches = {Patch{0u, 1, {'B'}, {'C'}}, Patch{std::nullopt, kData + 3, {9}, {8}}};
    big.files[0] = file("big", 103, 'A');
    code.patches = {Patch{1u, 70, {0}, {1}}};
    wrong.patches = {Patch{std::nullopt, kData + 10, {10}, {1}}, Patch{0u, 0, {'?'}, {'!'}}};
    outside.patches = {Patch{std::nullopt, kData + 255, {0, 0}, {1, 1}}};
    unknown.files[3] = file("3", 1, 'A');
    overlay_data.patches = {Patch{1u, 80, {0}, {7}}};
    movie.files[2] = file("2", kBlock, 'M');

    ModdedData modded;
    const auto said = modded.apply(*data, raw, {whole, patch, big, code, wrong, outside, unknown, late, overlay_data, movie}, exe);
    for (const char *good : {"whole", "patch", "late", "overlay-data", "movie"}) MHF_CHECK(said.at(good).empty());
    for (const char *bad : {"big", "code", "wrong", "outside", "unknown"}) MHF_CHECK(!said.at(bad).empty());

    Bytes expected(102, 0);
    std::fill_n(expected.begin(), 50, std::uint8_t{'A'});
    expected[1] = 'C';
    MHF_CHECK(game_reads(modded, 0) == expected);
    MHF_CHECK(game_reads(modded, 1)[80] == 7 && game_reads(modded, 1)[70] == 0);
    Bytes film = raw(3 * kBlock, 16);
    modded.overlay(3 * kBlock, film);
    MHF_CHECK(film == Bytes(16, 'M'));
    // Read in pieces that start and end anywhere: the same bytes.
    Bytes all = raw(0, disc.size()), pieces;
    modded.overlay(0, all);
    for (std::size_t at = 0; at < disc.size(); at += 37) {
        Bytes b = raw(at, std::min<std::size_t>(37, disc.size() - at));
        modded.overlay(at, b);
        pieces.insert(pieces.end(), b.begin(), b.end());
    }
    MHF_CHECK(pieces == all);
    // The executable: patched values, and the hashes of the two files that have one.
    MHF_CHECK(memory[2] == 9 && memory[3] == 8 && memory[10] == 10 && memory[255] == 0);
    const auto h = mhf::mods::sha1(expected);
    MHF_CHECK(std::equal(h.begin(), h.end(), memory.begin() + 100) && modded.changed_hashes() == 2 && modded.changed_files() == 3);

    // No mods: nothing changes.
    memory = memory_before;
    ModdedData none;
    MHF_CHECK(none.apply(*data, raw, {}, exe).empty() && memory == memory_before && none.changed_files() == 0);
    std::filesystem::remove_all(folder);
    return mhf::test::finish("mhfu_mods");
}
