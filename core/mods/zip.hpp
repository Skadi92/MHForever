#pragma once

// Reads a .zip archive (stored and deflated files), for the mods a player adds (mod.hpp). The archive comes from anywhere,
// so nothing in it is trusted: every offset and size is checked, a file's CRC too, and nothing is ever written to a path
// the archive names.

#include <cstdint>
#include <filesystem>
#include <fstream>
#include <optional>
#include <string>
#include <vector>

namespace mhf::mods {

struct ZipEntry {
    std::string name; // with '/'; folders end with one
    std::uint32_t size = 0;
    std::uint32_t packed_size = 0;
    std::uint32_t crc = 0;
    std::uint32_t header_offset = 0;
    std::uint16_t method = 0; // 0 stored, 8 deflated
    bool encrypted = false;
};

class Zip {
public:
    // std::nullopt with a sentence in `error` when the file is not a zip this reads.
    static std::optional<Zip> open(const std::filesystem::path &file, std::string &error);
    [[nodiscard]] const std::vector<ZipEntry> &entries() const noexcept { return entries_; }
    // A file's contents; std::nullopt with a sentence in `error` when it is damaged.
    std::optional<std::vector<std::uint8_t>> read(const ZipEntry &entry, std::string &error);

private:
    std::ifstream in_;
    std::uint64_t size_ = 0;
    std::vector<ZipEntry> entries_;
};

std::uint32_t crc32(const std::uint8_t *data, std::size_t size);

} // namespace mhf::mods
