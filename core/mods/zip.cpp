#include "mods/zip.hpp"

// stb_image's zlib decoder, which never writes past the size it is given; its images are not used here.
#define STB_IMAGE_STATIC
#define STB_IMAGE_IMPLEMENTATION
#define STBI_ONLY_PNG
#define STBI_NO_STDIO
#include "stb_image.h"

#include <algorithm>
#include <array>

namespace mhf::mods {
namespace {

constexpr std::size_t kEndSize = 22, kCentralSize = 46, kLocalSize = 30;

std::uint32_t le16(const std::uint8_t *p) { return p[0] | static_cast<std::uint32_t>(p[1]) << 8; }
std::uint32_t le32(const std::uint8_t *p) { return le16(p) | le16(p + 2) << 16; }

bool read_at(std::ifstream &in, std::uint64_t offset, std::uint8_t *to, std::size_t size) {
    in.clear();
    in.seekg(static_cast<std::streamoff>(offset));
    return static_cast<bool>(in.read(reinterpret_cast<char *>(to), static_cast<std::streamsize>(size)));
}

} // namespace

std::uint32_t crc32(const std::uint8_t *data, std::size_t size) {
    static const auto table = [] {
        std::array<std::uint32_t, 256> t{};
        for (std::uint32_t i = 0; i < 256; ++i) {
            std::uint32_t c = i;
            for (int k = 0; k < 8; ++k) c = (c & 1u) != 0 ? 0xEDB88320u ^ (c >> 1) : c >> 1;
            t[i] = c;
        }
        return t;
    }();
    std::uint32_t crc = 0xFFFFFFFFu;
    for (std::size_t i = 0; i < size; ++i) crc = table[(crc ^ data[i]) & 0xFFu] ^ (crc >> 8);
    return ~crc;
}

std::optional<Zip> Zip::open(const std::filesystem::path &file, std::string &error) {
    Zip zip;
    zip.in_.open(file, std::ios::binary | std::ios::ate);
    if (!zip.in_) {
        error = "The file cannot be read.";
        return std::nullopt;
    }
    zip.size_ = static_cast<std::uint64_t>(zip.in_.tellg());
    error = "That file is not a .zip archive.";
    if (zip.size_ < kEndSize) return std::nullopt;

    // The end record is the last thing in the file, before a comment of at most 64 KB.
    const auto tail_size = static_cast<std::size_t>(std::min<std::uint64_t>(zip.size_, kEndSize + 0xFFFFu));
    std::vector<std::uint8_t> tail(tail_size);
    if (!read_at(zip.in_, zip.size_ - tail_size, tail.data(), tail_size)) return std::nullopt;
    std::size_t end = tail_size - kEndSize;
    while (le32(&tail[end]) != 0x06054B50u || le16(&tail[end + 20]) != tail_size - end - kEndSize) {
        if (end == 0) return std::nullopt;
        --end;
    }
    const std::uint32_t count = le16(&tail[end + 10]), directory_size = le32(&tail[end + 12]), directory = le32(&tail[end + 16]);
    if (count == 0xFFFFu || directory == 0xFFFFFFFFu) {
        error = "That .zip is too large (zip64).";
        return std::nullopt;
    }
    error = "The .zip is damaged.";
    if (directory > zip.size_ || directory_size > zip.size_ - directory) return std::nullopt;
    std::vector<std::uint8_t> central(directory_size);
    if (directory_size != 0 && !read_at(zip.in_, directory, central.data(), central.size())) return std::nullopt;
    std::size_t at = 0;
    for (std::uint32_t i = 0; i < count; ++i) {
        if (central.size() - at < kCentralSize || le32(&central[at]) != 0x02014B50u) return std::nullopt;
        const std::uint8_t *p = &central[at];
        const std::size_t name = le16(p + 28), rest = std::size_t{le16(p + 30)} + le16(p + 32);
        if (central.size() - at - kCentralSize < name + rest) return std::nullopt;
        ZipEntry e;
        e.encrypted = (le16(p + 8) & 1u) != 0;
        e.method = static_cast<std::uint16_t>(le16(p + 10));
        e.crc = le32(p + 16);
        e.packed_size = le32(p + 20);
        e.size = le32(p + 24);
        e.header_offset = le32(p + 42);
        e.name.assign(reinterpret_cast<const char *>(p + kCentralSize), name);
        std::replace(e.name.begin(), e.name.end(), '\\', '/'); // some Windows tools
        zip.entries_.push_back(std::move(e));
        at += kCentralSize + name + rest;
    }
    error.clear();
    return zip;
}

std::optional<std::vector<std::uint8_t>> Zip::read(const ZipEntry &entry, std::string &error) {
    error = "\"" + entry.name + "\" in the .zip is damaged.";
    if (entry.encrypted) {
        error = "The .zip has a password.";
        return std::nullopt;
    }
    std::uint8_t local[kLocalSize];
    if (!read_at(in_, entry.header_offset, local, sizeof local) || le32(local) != 0x04034B50u) return std::nullopt;
    const std::uint64_t data = std::uint64_t{entry.header_offset} + kLocalSize + le16(local + 26) + le16(local + 28);
    if (data > size_ || entry.packed_size > size_ - data || entry.packed_size > 0x7FFFFFFFu || entry.size > 0x7FFFFFFFu) return std::nullopt;
    std::vector<std::uint8_t> packed(entry.packed_size);
    if (!packed.empty() && !read_at(in_, data, packed.data(), packed.size())) return std::nullopt;
    std::vector<std::uint8_t> out;
    if (entry.method == 0) {
        if (entry.packed_size != entry.size) return std::nullopt;
        out = std::move(packed);
    } else if (entry.method == 8) {
        // Deflate packs at most 1032 times: a size beyond that is a lie, not worth allocating.
        if (entry.size / 1032u > entry.packed_size) return std::nullopt;
        out.resize(entry.size);
        char none = 0;
        if (stbi_zlib_decode_noheader_buffer(out.empty() ? &none : reinterpret_cast<char *>(out.data()), static_cast<int>(out.size()),
                                             reinterpret_cast<const char *>(packed.data()), static_cast<int>(packed.size())) !=
            static_cast<int>(out.size())) return std::nullopt;
    } else {
        error = "The .zip uses a compression MHForever does not read. Make it again with the usual one (Deflate).";
        return std::nullopt;
    }
    if (crc32(out.data(), out.size()) != entry.crc) return std::nullopt;
    error.clear();
    return out;
}

} // namespace mhf::mods
