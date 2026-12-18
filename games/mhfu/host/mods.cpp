#include "mods.hpp"

#include <algorithm>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iterator>
#include <optional>

namespace mhf::mhfu {
namespace {

std::string hex(std::uint32_t v) {
    char text[16];
    std::snprintf(text, sizeof text, "0x%08X", static_cast<unsigned>(v));
    return text;
}

std::optional<std::vector<std::uint8_t>> read_whole(const std::filesystem::path &file) {
    std::ifstream in(file, std::ios::binary);
    if (!in) return std::nullopt;
    std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(in)), {});
    if (in.bad()) return std::nullopt;
    return bytes;
}

// The files the disc stores as they are although DATA.BIN is scrambled: the movies.
bool stored_plain(const DataBin::Reader &raw, const FileEntry &file) {
    if (file.size < 4) return false;
    const auto head = raw(std::uint64_t{file.first_block} * DataBin::kBlockSize, 4);
    return head.size() == 4 && std::memcmp(head.data(), "PSMF", 4) == 0;
}

} // namespace

std::map<std::string, std::string> ModdedData::apply(const DataBin &data, const DataBin::Reader &raw, const std::vector<mods::Mod> &mods,
                                                     const ExecutableData &executable) {
    struct File {
        std::vector<std::uint8_t> original, now;
        bool plain = false;
    };
    std::map<std::uint32_t, File> files;            // what the mods applied so far changed
    std::map<std::uint32_t, std::uint8_t> memory;   // and in the executable's data
    std::map<std::string, std::string> problems;

    for (const mods::Mod &mod : mods) {
        std::string problem;
        std::map<std::uint32_t, File> mine;
        std::map<std::uint32_t, std::uint8_t> my_memory;
        // The file as the mods before this one left it.
        const auto open = [&](std::uint32_t id) -> File * {
            if (const auto it = mine.find(id); it != mine.end()) return &it->second;
            if (id >= data.files().size() || data.files()[id].size == 0) {
                problem = "The game has no file " + std::to_string(id) + ".";
                return nullptr;
            }
            if (const auto it = files.find(id); it != files.end()) return &mine.emplace(id, it->second).first->second;
            File f;
            const FileEntry &entry = data.files()[id];
            f.plain = stored_plain(raw, entry);
            if (f.plain) f.original = raw(std::uint64_t{entry.first_block} * DataBin::kBlockSize, entry.size);
            else f.original = data.read(id);
            f.now = f.original;
            return &mine.emplace(id, std::move(f)).first->second;
        };
        for (const auto &[id, path] : mod.files) {
            File *f = open(id);
            if (f == nullptr) break;
            auto bytes = read_whole(path);
            if (!bytes) {
                problem = "The mod's file " + std::to_string(id) + " cannot be read. Add the mod again.";
                break;
            }
            // Every file keeps its place and size in DATA.BIN; the game's buffers are made for that size too.
            if (bytes->size() > f->original.size()) {
                problem = "File " + std::to_string(id) + " is too large: " + std::to_string(bytes->size()) + " bytes, " +
                          std::to_string(f->original.size()) + " in the game.";
                break;
            }
            bytes->resize(f->original.size());
            f->now = std::move(*bytes);
        }
        for (std::size_t i = 0; problem.empty() && i < mod.patches.size(); ++i) {
            const mods::Patch &p = mod.patches[i];
            const std::string mismatch = "Patch " + std::to_string(i + 1) + " expects other values: the mod is for another version, or another mod changed them.";
            if (p.file) {
                File *f = open(*p.file);
                if (f == nullptr) break;
                if (p.at > f->now.size() || p.to.size() > f->now.size() - p.at) problem = "Patch " + std::to_string(i + 1) + " is past the end of file " + std::to_string(*p.file) + ".";
                else if (!std::equal(p.from.begin(), p.from.end(), f->now.begin() + p.at)) problem = mismatch;
                else std::copy(p.to.begin(), p.to.end(), f->now.begin() + p.at);
                continue;
            }
            if (p.at < executable.start || p.at >= executable.end || p.to.size() > executable.end - p.at) {
                problem = "Patch " + std::to_string(i + 1) + " is at " + hex(p.at) + ", outside the executable's data (" + hex(executable.start) + " to " + hex(executable.end) + ").";
                break;
            }
            std::vector<std::uint8_t> now(p.from.size());
            executable.read(p.at, now);
            for (std::size_t k = 0; k < now.size(); ++k) {
                const auto address = static_cast<std::uint32_t>(p.at + k);
                if (const auto it = my_memory.find(address); it != my_memory.end()) now[k] = it->second;
                else if (const auto before = memory.find(address); before != memory.end()) now[k] = before->second;
            }
            if (now != p.from) problem = mismatch;
            else for (std::size_t k = 0; k < now.size(); ++k) my_memory[static_cast<std::uint32_t>(p.at + k)] = p.to[k];
        }
        // The game's code runs recompiled: an overlay's code cannot be changed by its file, only its data.
        for (const auto &[id, f] : mine) {
            if (!problem.empty()) break;
            const auto header = parse_overlay_header(f.original);
            if (!header) continue;
            const std::size_t code = std::min<std::size_t>(f.original.size(), OverlayHeader::kSize + std::size_t{header->text_size});
            if (!std::equal(f.original.begin(), f.original.begin() + static_cast<std::ptrdiff_t>(code), f.now.begin())) {
                problem = "It changes program code (file " + std::to_string(id) + "), which MHForever cannot do: only data.";
            }
        }
        if (problem.empty()) {
            for (auto &[id, f] : mine) files[id] = std::move(f);
            for (const auto &[address, value] : my_memory) memory[address] = value;
        }
        problems[mod.id] = problem;
    }

    for (const auto &[address, value] : memory) executable.write(address, std::span(&value, 1));

    // The game checks one load in twenty against its own table of the files' SHA-1, and reads a file that differs again and
    // again: a changed file's hash there becomes the new contents'. Releases that do not check have no such entry.
    std::vector<std::uint8_t> image(executable.end - executable.start);
    if (!files.empty() && !image.empty()) executable.read(executable.start, image);
    std::optional<std::size_t> table; // found with the first file it holds; an entry is the file's number times 20 bytes
    for (auto &[id, f] : files) {
        if (f.now == f.original) continue;
        const auto before = mods::sha1(f.original), after = mods::sha1(f.now);
        if (!table) {
            const auto at = static_cast<std::size_t>(std::search(image.begin(), image.end(), before.begin(), before.end()) - image.begin());
            if (at < image.size() && at >= std::size_t{id} * 20) table = at - std::size_t{id} * 20;
        }
        if (const std::size_t at = table.value_or(0) + std::size_t{id} * 20;
            table && at + 20 <= image.size() && std::equal(before.begin(), before.end(), image.begin() + static_cast<std::ptrdiff_t>(at))) {
            executable.write(executable.start + static_cast<std::uint32_t>(at), after);
            ++hashes_;
        }
        const FileEntry &entry = data.files()[id];
        f.now.resize((f.now.size() + 3) & ~std::size_t{3});
        if (data.table() && !f.plain) scramble(f.now, *data.table(), entry.first_block);
        regions_[std::uint64_t{entry.first_block} * DataBin::kBlockSize] = std::move(f.now);
    }
    return problems;
}

void ModdedData::overlay(std::uint64_t offset, std::span<std::uint8_t> bytes) const {
    if (regions_.empty() || bytes.empty()) return;
    const std::uint64_t end = offset + bytes.size();
    auto it = regions_.upper_bound(offset);
    if (it != regions_.begin()) --it; // the one that starts at or before the read
    for (; it != regions_.end() && it->first < end; ++it) {
        const std::uint64_t from = std::max(offset, it->first), to = std::min(end, it->first + it->second.size());
        if (from >= to) continue;
        std::copy_n(it->second.begin() + static_cast<std::ptrdiff_t>(from - it->first), to - from,
                    bytes.begin() + static_cast<std::ptrdiff_t>(from - offset));
    }
}

} // namespace mhf::mhfu
