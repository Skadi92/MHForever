#include "ranch_animals_pack.hpp"

#include <algorithm>
#include <bit>
#include <cmath>

namespace mhf::mhfu::ranch {
namespace {

constexpr std::uint32_t kNone = 0xFFFFFFFFu;
constexpr std::uint32_t kSlots = 100; // of a table of motions
constexpr std::uint32_t kMagicPmo = 0x006F6D70u, kMagicTmh = 0x484D542Eu;

// Little-endian words of a file, 0 past its end (`bad` then).
struct Reader {
    std::span<const std::uint8_t> b;
    bool bad = false;
    std::uint32_t half(std::size_t at) {
        if (at + 2 > b.size()) return bad = true, 0;
        return std::uint32_t(b[at]) | std::uint32_t(b[at + 1]) << 8;
    }
    std::uint32_t word(std::size_t at) { return half(at) | half(at + 2) << 16; }
};

void put(std::vector<std::uint8_t> &out, std::size_t at, std::uint32_t v) {
    for (std::size_t k = 0; k < 4; ++k) out[at + k] = static_cast<std::uint8_t>(v >> (8 * k));
}

// A motion: u32 tag, parts, bytes, loops, f32 loop start; then for each joint a tag, channels, bytes; for each channel a
// tag, keys, bytes and the keys (s16 value, frame, slopes). Its last frame.
int last_frame(Reader &m, std::size_t motion) {
    const std::size_t end = motion + m.word(motion + 8);
    int last = 0;
    std::size_t joint = motion + 0x14;
    for (std::uint32_t j = m.word(motion + 4); j > 0 && joint + 12 <= end && !m.bad; --j) {
        std::size_t channel = joint + 12;
        for (std::uint32_t c = m.word(joint + 4); c > 0 && channel + 12 <= end && !m.bad; --c) {
            const std::uint32_t keys = m.word(channel + 4);
            if (keys > 0 && keys < 0x10000) last = std::max(last, static_cast<int>(m.half(channel + 12 + (keys - 1) * 8 + 2)));
            channel += std::max(12u, m.word(channel + 8));
        }
        joint += std::max(12u, m.word(joint + 8));
    }
    return last;
}

// The bank: pairs of u32 (slots, offset of the table) up to a 0, two tables (slots 0 to 99, 100 to 199) for each part of
// the skeleton; a table is the offsets of its motions, from the start of the bank. The same bank with `wanted` alone.
std::vector<std::uint8_t> shorter_bank(std::span<const std::uint8_t> bank, std::span<const int> wanted, std::map<int, int> &frames) {
    Reader m{bank};
    std::uint32_t tables = 0;
    while (tables < 16 && m.word(tables * 8) != 0) ++tables;
    if (tables == 0 || m.bad) return {};
    std::size_t size = tables * 8 + 8;
    std::vector<std::uint8_t> out(size + std::size_t{tables} * kSlots * 4, 0);
    for (std::uint32_t t = 0; t < tables; ++t) {
        if (m.word(t * 8) != kSlots) return {};
        const std::uint32_t from = m.word(t * 8 + 4);
        put(out, t * 8, kSlots);
        put(out, t * 8 + 4, static_cast<std::uint32_t>(size));
        for (std::uint32_t s = 0; s < kSlots; ++s) put(out, size + s * 4, kNone);
        for (const int slot : wanted) {
            if (t % 2 != 0) break;
            const std::uint32_t at = m.word(from + static_cast<std::uint32_t>(slot) * 4);
            if (m.bad) return {};
            if (at == kNone) continue; // this part of the skeleton keeps still
            const std::uint32_t length = m.word(std::size_t{at} + 8);
            if (m.bad || length < 0x14 || length > bank.size() - at) return {};
            frames[slot] = std::max(frames[slot], last_frame(m, at));
            put(out, size + static_cast<std::size_t>(slot) * 4, static_cast<std::uint32_t>(out.size()));
            out.insert(out.end(), bank.begin() + at, bank.begin() + at + length);
            out.resize((out.size() + 3) & ~std::size_t{3});
        }
        size += kSlots * 4;
    }
    const bool all = std::all_of(wanted.begin(), wanted.end(), [&](int slot) { return frames.contains(slot) && frames.at(slot) > 0; });
    return all && !m.bad ? out : std::vector<std::uint8_t>{};
}

// The skeleton: a header of 12 bytes, a record of 16, then one for each joint (u32 kind, count, bytes, its number, parent,
// child, sibling; its rest position at +0x3C). Joint 1 is where a motion moves the whole animal from and joint 2 its
// body. A Popo's rest 427 up and 427 down, which cancel out; but motions that do not move joint 1 leave it there, and the
// Popo stands that high in the air. Both are put at nothing, as every other monster of the ranch has them.
void stand_on_the_ground(std::span<std::uint8_t> skeleton) {
    Reader r{skeleton};
    const std::size_t first = 12 + 16 + 0x10C, second = first + 0x10C;
    if (skeleton.size() < second + 0x10C || r.word(first + 8) != 0x10C || r.word(first + 12) != 1 || r.word(second + 8) != 0x10C || r.word(second + 12) != 2) return;
    const auto rest = [&](std::size_t joint, std::size_t axis) { return std::bit_cast<float>(r.word(joint + 0x3C + axis * 4)); };
    for (std::size_t axis = 0; axis < 3; ++axis) {
        if (std::fabs(rest(first, axis) + rest(second, axis)) > 0.01f) return;
    }
    for (const std::size_t joint : {first, second}) std::fill_n(skeleton.begin() + static_cast<std::ptrdiff_t>(joint) + 0x3C, 12, std::uint8_t{0});
}

} // namespace

std::optional<MonsterPack> read_monster_pack(std::span<const std::uint8_t> pack, std::span<const int> motions) {
    Reader r{pack};
    if (r.word(0) < 4 || r.word(0) > 64) return std::nullopt;
    std::span<const std::uint8_t> part[4];
    for (std::size_t i = 0; i < 4; ++i) {
        const std::size_t at = r.word(4 + i * 8), size = r.word(8 + i * 8);
        if (r.bad || at > pack.size() || size > pack.size() - at || size < 64) return std::nullopt;
        part[i] = pack.subspan(at, size);
    }
    if (std::any_of(motions.begin(), motions.end(), [](int slot) { return slot < 0 || slot >= static_cast<int>(kSlots); })) return std::nullopt;
    MonsterPack out;
    const auto bank = shorter_bank(part[3], motions, out.frames);
    Reader skeleton{part[0]}, model{part[1]}, textures{part[2]};
    if (bank.empty() || model.word(0) != kMagicPmo || textures.word(0) != kMagicTmh) return std::nullopt;
    const auto add = [&](std::span<const std::uint8_t> bytes) {
        out.bytes.resize((out.bytes.size() + 63) & ~std::size_t{63});
        const auto at = static_cast<std::uint32_t>(out.bytes.size());
        out.bytes.insert(out.bytes.end(), bytes.begin(), bytes.end());
        return at;
    };
    out.skeleton = add(part[0]);
    stand_on_the_ground(out.bytes);
    out.model = add(part[1]);
    out.textures = add(part[2]);
    out.motions = add(bank);
    out.size = static_cast<std::uint32_t>(out.bytes.size());
    out.mesh = out.model + model.word(0x34);
    out.joints = skeleton.word(4) - (skeleton.word(0) >> 31);
    out.meshes = model.half(0x1C);
    out.materials = model.half(0x1E);
    out.pictures = textures.word(8);
    if (skeleton.bad || model.bad || textures.bad || model.word(0x34) >= part[1].size() || out.joints - 1 > 255 || out.meshes - 1 > 63 ||
        out.materials - 1 > 63 || out.pictures - 1 > 63)
        return std::nullopt;
    return out;
}

} // namespace mhf::mhfu::ranch
