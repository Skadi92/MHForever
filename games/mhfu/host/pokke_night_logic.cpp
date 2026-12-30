#include "pokke_night_logic.hpp"

// Ported from Whetstone's night village: see pokke_night_logic.hpp.

#include <algorithm>
#include <bit>
#include <cstddef>
#include <unordered_set>

namespace mhf::mhfu::night {
namespace {

using Bytes = std::span<std::uint8_t>;

// Little-endian access; a read past the end gives 0 and a write there does nothing.
std::uint32_t get16(std::span<const std::uint8_t> b, std::size_t at) {
    return at + 2 <= b.size() ? static_cast<std::uint32_t>(b[at] | b[at + 1] << 8) : 0u;
}
std::uint32_t get32(std::span<const std::uint8_t> b, std::size_t at) {
    return at + 4 <= b.size() ? get16(b, at) | get16(b, at + 2) << 16 : 0u;
}
float get_float(std::span<const std::uint8_t> b, std::size_t at) { return std::bit_cast<float>(get32(b, at)); }
float get_s16(std::span<const std::uint8_t> b, std::size_t at) {
    return static_cast<float>(static_cast<std::int16_t>(get16(b, at)));
}
void put16(Bytes b, std::size_t at, std::uint32_t v) {
    if (at + 2 > b.size()) return;
    b[at] = static_cast<std::uint8_t>(v);
    b[at + 1] = static_cast<std::uint8_t>(v >> 8);
}
void put32(Bytes b, std::size_t at, std::uint32_t v) {
    if (at + 4 > b.size()) return;
    put16(b, at, v);
    put16(b, at + 2, v >> 16);
}
void put_float(Bytes b, std::size_t at, float v) { put32(b, at, std::bit_cast<std::uint32_t>(v)); }

std::uint32_t rounded(float v, float most) { return static_cast<std::uint32_t>(std::clamp(v, 0.0f, most) + 0.5f); }
std::uint8_t byte(float v) { return static_cast<std::uint8_t>(rounded(v, 255.0f)); }

float hash01(std::uint32_t n) {
    n = (n << 13) ^ n;
    n = n * (n * n * 15731u + 789221u) + 1376312589u;
    return static_cast<float>((n >> 8) & 0xFFFFu) / 65535.0f;
}

constexpr WarmLight kVillageLights[] = {
    {10509.0f, -720.0f, 8533.0f, 520.0f, -480.0f, 0.85f, Flame::Fire, 190.0f, 10.0f},     // the campfire
    {10960.0f, -600.0f, 9208.0f, 460.0f, -480.0f, 0.85f, Flame::Lantern, 170.0f, 45.0f},  // Item Shop
    {11500.0f, -600.0f, 9614.0f, 460.0f, -480.0f, 0.85f, Flame::Lantern, 170.0f, 45.0f},  // Armory
    {11600.0f, -610.0f, 9240.0f, 400.0f, -480.0f, 0.78f, Flame::Forge, 170.0f, 45.0f},    // Smithy
    {8880.0f, -620.0f, 9080.0f, 440.0f, -440.0f, 0.72f, Flame::Lantern, 170.0f, 45.0f},   // Gathering Hall
    {10120.0f, -140.0f, 11450.0f, 400.0f, 50.0f, 0.70f, Flame::Lantern, 170.0f, 45.0f},   // the House
};
constexpr WarmLight kHouseLights[] = {
    {1926.0f, 50.0f, 781.0f, 520.0f, 350.0f, 0.95f, Flame::Fire, 0.0f, 0.0f},    // the hearth
    {1917.0f, 45.0f, 1176.0f, 380.0f, 350.0f, 0.88f, Flame::Candle, 0.0f, 0.0f}, // the dresser's candles
};

// --- The light and fog block (a pack's fourth entry) ---

constexpr float kFogNear = 500.0f, kVillageFogFar = 9000.0f;
constexpr float kFarmFogFar = 26000.0f; // the Farm's far shore and peaks are much further off
constexpr float kSunHeight = 1.0e6f;    // the shadows' sun, straight up: they gather under the feet

void put_vector(Bytes b, std::size_t at, float x, float y, float z) {
    put_float(b, at, x);
    put_float(b, at + 4, y);
    put_float(b, at + 8, z);
}
void put_fog_colour(Bytes b) { // the sky's dark end
    b[2] = 0x04;
    b[3] = 0x06;
    b[4] = 0x10;
}

void outdoor_lighting(Bytes b, float fog_far, bool fires) {
    put_fog_colour(b);
    b[5] = 0xFF;
    put_float(b, 0x06, kFogNear);
    put_float(b, 0x0A, fog_far);
    // Three directions, their colours, three ambient terms: a pale key from the moon, a faint fill, little ambient.
    put_vector(b, 0x0E, 0.42f, -0.60f, 0.84f);
    put_vector(b, 0x32, 0.42f, 0.50f, 0.66f);
    put_vector(b, 0x1A, -0.30f, -0.50f, -1.0f);
    put_vector(b, 0x3E, 0.14f, 0.17f, 0.23f);
    put_vector(b, 0x4A, 0.03f, 0.04f, 0.06f);
    put_vector(b, 0x56, 0.035f, 0.04f, 0.05f);
    put_vector(b, 0x62, 0.02f, 0.02f, 0.03f);
    put_vector(b, 0x6E, 0.015f, 0.015f, 0.02f);
    if (fires) { // the fires take the first two lights: the moon goes to the third
        put_vector(b, 0x26, 0.42f, -0.60f, 0.84f);
        put_vector(b, 0x4A, 0.34f, 0.40f, 0.56f);
    }
    put_float(b, 0x7E, kSunHeight);
    put32(b, 0x92, 0x00FFFFFFu); // the lens flare
    put32(b, 0x96, 0x00FFFFFFu);
}

void kitchen_lighting(Bytes b) {
    put_fog_colour(b);
    put_vector(b, 0x32, 0.52f, 0.40f, 0.28f);
    put_vector(b, 0x3E, 0.36f, 0.27f, 0.18f);
    put_vector(b, 0x4A, 0.12f, 0.10f, 0.09f);
    put_vector(b, 0x56, 0.08f, 0.07f, 0.07f);
    put_vector(b, 0x62, 0.05f, 0.045f, 0.045f);
    put_vector(b, 0x6E, 0.07f, 0.06f, 0.06f);
    put_float(b, 0x7E, kSunHeight);
}

void house_lighting(Bytes b) {
    put_vector(b, 0x26, 0.0f, -1.0f, 0.2f);
    put_vector(b, 0x32, 0.16f, 0.15f, 0.20f);
    put_vector(b, 0x3E, 0.06f, 0.06f, 0.10f);
    put_vector(b, 0x4A, 0.62f, 0.52f, 0.54f);
    put_vector(b, 0x56, 0.14f, 0.12f, 0.13f);
    put_vector(b, 0x62, 0.12f, 0.10f, 0.11f);
    put_vector(b, 0x6E, 0.12f, 0.10f, 0.11f);
}

// --- Palettes (the second entry, a .TMH texture file) ---

using Colour = std::array<std::uint8_t, 4>;

enum class Role { Keep, Grade, Sky, Far, Cloud, Flare, Black, Shadow, Embers };

Role texture_role(std::uint16_t stage, std::uint32_t i) {
    switch (stage) {
    case kPokke:
        if (i == 6 || i == 34 || i == 35) return Role::Keep; // flames, sparks, glows
        if (i == 15) return Role::Sky;
        if (i == 16 || i == 17) return Role::Far;
        if (i == 40) return Role::Cloud;
        if (i == 38) return Role::Flare;
        if (i == 30) return Role::Shadow;
        if (i == 14) return Role::Embers;
        return Role::Grade;
    case kHouse: // the village's pack: only what the window shows, and the sunbeams
        if (i == 15) return Role::Sky;
        if (i == 17) return Role::Far;
        if (i == 40) return Role::Cloud;
        if (i == 14) return Role::Embers;
        if (i == 37) return Role::Black;
        return Role::Keep;
    case kFarm:
        if (i == 1) return Role::Sky;
        if (i == 19 || i == 20) return Role::Far;
        if (i == 21 || i == 33) return Role::Cloud;
        if (i == 38) return Role::Flare;
        if (i == 36) return Role::Black; // the rainbow
        return Role::Grade;
    case kHall: // torchlit already: only what is past its doorways, and the daylight falling in
        if (i == 1) return Role::Far;
        if (i == 20) return Role::Grade;
        if (i == 27 || i == 28) return Role::Black;
        return Role::Keep;
    default: // the Kitchen: the view through its windows and the sunbeams
        if (i == 13) return Role::Far;
        if (i == 18 || (i >= 20 && i <= 28)) return Role::Grade;
        if (i == 42) return Role::Black;
        return Role::Keep;
    }
}

float luma(const Colour &c) { return 0.299f * c[0] + 0.587f * c[1] + 0.114f * c[2]; }

// Less saturation, dark colours crushed harder than light ones, and a cool tint that grows with brightness: only what
// would catch the moon reads as blue.
void night_curve(Colour &c, float gain) {
    const float l = luma(c), t = l / 255.0f, k = (0.07f + 0.33f * t) * gain;
    const auto channel = [&](std::uint8_t v) { return (l + (static_cast<float>(v) - l) * 0.35f) * k; };
    c[0] = byte(channel(c[0]) * (0.84f - 0.22f * t));
    c[1] = byte(channel(c[1]) * (0.92f - 0.08f * t));
    c[2] = byte(channel(c[2]) + 2.0f);
}

// The campfire's logs share the foliage's texture: its orange embers stay lit, its yellow flowers do not.
bool is_ember(const Colour &c) { return c[0] >= 170 && c[0] >= c[2] + 70 && c[1] >= 60 && c[1] * 20 < c[0] * 17; }

// The GE's palette formats (565, 5551, 4444, 8888): each channel's shift and width.
constexpr std::uint8_t kEntryBits[4][4][2] = {{{0, 5}, {5, 6}, {11, 5}, {0, 0}},
                                              {{0, 5}, {5, 5}, {10, 5}, {15, 1}},
                                              {{0, 4}, {4, 4}, {8, 4}, {12, 4}},
                                              {{0, 8}, {8, 8}, {16, 8}, {24, 8}}};

Colour read_entry(Bytes palette, std::uint32_t format, std::size_t i) {
    const std::uint32_t v = format == 3 ? get32(palette, i * 4) : get16(palette, i * 2);
    Colour out{};
    for (std::size_t k = 0; k < 4; ++k) {
        const std::uint32_t mask = (1u << kEntryBits[format][k][1]) - 1u;
        out[k] = mask ? static_cast<std::uint8_t>(((v >> kEntryBits[format][k][0]) & mask) * 255u / mask) : std::uint8_t{255};
    }
    return out;
}
void write_entry(Bytes palette, std::uint32_t format, std::size_t i, const Colour &c) { // to the nearest step
    std::uint32_t v = 0;
    for (std::size_t k = 0; k < 4; ++k) {
        const std::uint32_t mask = (1u << kEntryBits[format][k][1]) - 1u;
        v |= ((c[k] * mask + 127u) / 255u) << kEntryBits[format][k][0];
    }
    if (format == 3) put32(palette, i * 4, v);
    else put16(palette, i * 2, v);
}

// One texture of a .TMH file.
struct Picture {
    std::size_t end = 0;     // where the next one starts; 0: the file ends or makes no sense here
    std::size_t pixels = 0;  // its pixel header: format at +8, the pixels at +16
    std::uint32_t format = 0, entries = 0;
    Bytes palette; // empty without one
};
Picture picture_at(Bytes file, std::size_t at) {
    Picture p;
    const std::size_t total = get32(file, at);
    if (total < 32 || at > file.size() || total > file.size() - at) return p;
    p.end = at + total;
    p.pixels = at + 16;
    const std::size_t header = p.pixels + get32(file, p.pixels);
    if (get32(file, at + 12) == 0 || header < p.pixels || header + 16 > p.end) return p;
    p.format = get32(file, header + 8);
    p.entries = get32(file, header + 12);
    const std::size_t room = p.end - header - 16, size = p.format == 3 ? 4 : 2;
    if (p.format > 3 || p.entries > room / size) return p;
    p.palette = file.subspan(header + 16, p.entries * size);
    return p;
}

// A texture pack names what it replaces by a hash of the pixels, often whatever the palette: its daytime picture would
// cover the graded one. The first pixel moves to the nearest other colour, so the texture is no longer the pack's.
void unlike_day(Bytes file, const Picture &p) {
    const std::uint32_t kind = get32(file, p.pixels + 8);
    const std::uint32_t mask = kind == 4 ? 0xFu : kind == 5 ? 0xFFu : 0u;
    const std::size_t at = p.pixels + 16;
    if (mask == 0 || at >= file.size()) return;
    const std::uint32_t now = file[at] & mask;
    if (now >= p.entries) return;
    const Colour from = read_entry(p.palette, p.format, now);
    std::uint32_t best = now;
    int least = 0x7FFFFFFF;
    for (std::uint32_t i = 0; i < p.entries && i <= mask; ++i) {
        if (i == now) continue;
        const Colour other = read_entry(p.palette, p.format, i);
        int far = 0;
        for (std::size_t k = 0; k < 4; ++k) far += (from[k] - other[k]) * (from[k] - other[k]);
        if (far < least) {
            least = far;
            best = i;
        }
    }
    file[at] = static_cast<std::uint8_t>((file[at] & ~mask) | best);
}

void grade_palettes(Bytes file, std::uint16_t stage) {
    const std::uint32_t count = get32(file, 8);
    std::size_t at = 16;
    for (std::uint32_t i = 0; i < count; ++i) {
        const Picture p = picture_at(file, at);
        if (p.end == 0) return;
        at = p.end;
        const Role role = texture_role(stage, i);
        if (role == Role::Keep || p.palette.empty()) continue;
        // A 16-bit palette has no room for the sky's few dark steps or a faint alpha.
        if (p.format != 3 && (role == Role::Sky || role == Role::Shadow || role == Role::Black)) continue;
        float low = 255.0f, high = 0.0f;
        if (role == Role::Sky) {
            for (std::uint32_t c = 0; c < p.entries; ++c) {
                const float l = luma(read_entry(p.palette, p.format, c));
                low = std::min(low, l);
                high = std::max(high, l);
            }
        }
        const float span = high - low > 1.0f ? high - low : 1.0f;
        for (std::uint32_t c = 0; c < p.entries; ++c) {
            Colour e = read_entry(p.palette, p.format, c);
            const float l = luma(e);
            switch (role) {
            case Role::Sky: { // its shapes, on a few dark steps
                const float t = (l - low) / span;
                e = {byte(2.0f + t * 7.0f), byte(3.0f + t * 10.0f), byte(9.0f + t * 16.0f), e[3]};
                break;
            }
            case Role::Far: {
                const float k = l * (0.04f + 0.11f * l / 255.0f);
                e = {byte(k * 0.72f + 1.0f), byte(k * 0.86f + 2.0f), byte(k + 6.0f), e[3]};
                break;
            }
            case Role::Cloud:
                e = {byte(l * 0.050f + 2.0f), byte(l * 0.065f + 3.0f), byte(l * 0.095f + 8.0f), e[3]};
                break;
            case Role::Flare:
                e = {byte(e[0] * 0.08f), byte(e[1] * 0.12f), byte(e[2] * 0.20f), e[3]};
                break;
            case Role::Black: e = {0, 0, 0, 0}; break;
            case Role::Shadow: // the sun's shadows off the buildings: the moon's are far fainter
                e = {2, 3, 6, static_cast<std::uint8_t>((e[3] * 80) >> 8)};
                break;
            case Role::Embers:
                if (is_ember(e)) break;
                [[fallthrough]];
            default: night_curve(e, 1.0f);
            }
            write_entry(p.palette, p.format, c, e);
        }
        unlike_day(file, p);
    }
}

// --- Vertex colours (the first and third entries, .pmo models): the stage's baked daylight ---

enum class Mesh { Skip, Shade, Village, House, Room, Glare };

constexpr std::uint32_t kAdditiveBlend = 0xDF0000A2u;

Mesh mesh_mode(std::uint16_t stage, bool moving, std::uint32_t mesh, std::uint32_t blend) {
    if (moving) {
        if (stage == kHall) return mesh == 0 ? Mesh::Glare : Mesh::Skip; // the daylight in its doorway
        if (stage != kPokke && stage != kFarm) return Mesh::Skip;
        return blend == kAdditiveBlend ? Mesh::Skip : Mesh::Shade;
    }
    switch (stage) {
    case kPokke: return mesh == 0 ? Mesh::Skip : Mesh::Village; // 0 is the sky
    case kFarm: return mesh == 0 ? Mesh::Skip : Mesh::Shade;
    case kHouse: return mesh < 15 ? Mesh::Skip : mesh < 18 ? Mesh::Shade : Mesh::House;
    case kHall: return mesh == 0 ? Mesh::Shade : Mesh::Skip;
    default: return mesh < 2 ? Mesh::Shade : Mesh::Room;
    }
}

float warmth_from(std::span<const WarmLight> lights, float x, float y, float z, float y_scale) {
    float warmth = 0.0f;
    for (const WarmLight &light : lights) {
        if (y >= light.max_y) continue;
        const float dx = x - light.x, dy = (y - light.y) * y_scale, dz = z - light.z;
        const float q = (dx * dx + dy * dy + dz * dz) / (light.radius * light.radius);
        if (q >= 1.0f) continue;
        // Near the inverse square of a flame, brought to nothing at the radius.
        float part = 1.25f * light.intensity * (1.0f - q) * (1.0f - q) / (1.0f + 3.0f * q);
        part *= std::min(1.0f, (light.max_y - y) / 60.0f);
        warmth += part;
    }
    return std::min(warmth, 1.0f);
}

using Rgb = std::array<float, 3>; // 0..1

// The Kitchen by day has the snow's blue light baked near its openings: that goes, the fire's side stays.
void room_shade(Rgb &c) {
    const float cool = std::min((c[2] - c[0]) / 0.08f, 1.0f);
    if (cool <= 0.0f) return;
    const float l = 0.299f * c[0] + 0.587f * c[1] + 0.114f * c[2];
    float k = l > 0.35f ? (0.35f + (l - 0.35f) * 0.25f) / l : 1.0f;
    k = 1.0f + (k - 1.0f) * cool;
    c[2] += (c[0] - c[2]) * cool;
    for (float &v : c) v *= k;
}

Rgb night_vertex(Rgb c, Mesh mode, float warmth, float mottle) {
    Rgb keep{0.34f, 0.35f, 0.44f};
    if (mode == Mesh::Glare) keep = {0.03f, 0.04f, 0.07f};
    if (mode == Mesh::Room) keep = {0.66f, 0.58f, 0.54f};
    if (mode == Mesh::Shade || mode == Mesh::Village) { // what was dim by day goes much darker than what was open
        const float k = 0.34f + 0.66f * std::max({c[0], c[1], c[2]});
        keep = {k * 0.92f, k * 0.96f, k};
    }
    if (mode == Mesh::Room) room_shade(c);
    // Firelight: pale gold at the heart, ember red at the edge, where the shade's blue goes so the two make no purple.
    const float edge = std::min(warmth * 2.0f, 1.0f);
    keep[0] *= mottle;
    keep[1] *= mottle * (1.0f - 0.30f * edge);
    keep[2] *= mottle * (1.0f - 0.80f * edge);
    return {c[0] * keep[0] + std::min(warmth * 1.7f, 1.0f), c[1] * keep[1] + 0.78f * warmth * (0.25f + 0.75f * warmth),
            c[2] * keep[2] + 0.47f * warmth * warmth * warmth};
}

// Where a GE vertex type keeps things.
struct VertexLayout {
    std::uint32_t colour_format = 0, colour = 0, position_size = 0, position = 0, index_size = 0, stride = 0;
    explicit VertexLayout(std::uint32_t type) {
        constexpr std::uint32_t kSize[4] = {0, 1, 2, 4}, kColour[8] = {0, 0, 0, 0, 2, 2, 2, 4};
        const auto align = [](std::uint32_t v, std::uint32_t to) { return to > 1 ? (v + to - 1) & ~(to - 1) : v; };
        const std::uint32_t uv = kSize[type & 3], normal = kSize[(type >> 5) & 3], weight = kSize[(type >> 9) & 3];
        colour_format = (type >> 2) & 7;
        const std::uint32_t colour_size = kColour[colour_format];
        position_size = kSize[(type >> 7) & 3];
        index_size = kSize[(type >> 11) & 3];
        std::uint32_t at = weight ? weight * (((type >> 14) & 7) + 1) : 0;
        at = align(at, uv) + uv * 2;
        colour = align(at, colour_size);
        at = align(colour + colour_size, normal) + normal * 3;
        position = align(at, position_size);
        stride = align(position + position_size * 3, std::max({weight, uv, colour_size, normal, position_size}));
    }
};

class ModelGrader {
public:
    ModelGrader(Bytes model, std::uint16_t stage, bool moving) : model_(model), stage_(stage), moving_(moving) {
        for (std::size_t k = 0; k < 3; ++k) scale_[k] = get_float(model, 0x10 + k * 4) / 32768.0f;
    }

    void run() {
        const std::uint32_t meshes = get16(model_, 0x1C), mesh_table = get32(model_, 0x20), group_table = get32(model_, 0x24);
        const std::uint32_t lists = get32(model_, 0x34);
        for (std::uint32_t m = 0; m < meshes; ++m) {
            const std::size_t mesh = std::size_t{mesh_table} + m * 0x18;
            if (mesh + 0x18 > model_.size()) return;
            const Mesh mode = mesh_mode(stage_, moving_, m, get32(model_, mesh + 12));
            if (mode == Mesh::Skip) continue;
            const std::uint32_t groups = get16(model_, mesh + 20), first = get16(model_, mesh + 22);
            for (std::uint32_t g = 0; g < groups; ++g) {
                const std::size_t group = std::size_t{group_table} + std::size_t{first + g} * 16;
                if (group + 16 > model_.size()) break;
                walk(std::size_t{lists} + get32(model_, group + 4), mode);
            }
        }
    }

private:
    // Reads a group's GE commands and grades the vertices each draw takes.
    void walk(std::size_t at, Mesh mode) {
        constexpr std::size_t kNone = ~std::size_t{0};
        std::size_t origin = at, vertices = kNone, indices = kNone;
        std::uint32_t base = 0, type = 0;
        bool typed = false;
        for (; at + 4 <= model_.size(); at += 4) {
            const std::uint32_t word = get32(model_, at), arg = word & 0xFFFFFFu;
            switch (word >> 24) {
            case 0x14: origin = at; break;
            case 0x10: base = (arg & 0xFF0000u) << 8; break;
            case 0x01: vertices = origin + (base | arg); break;
            case 0x02: indices = origin + (base | arg); break;
            case 0x12:
                type = arg;
                typed = true;
                break;
            case 0x0B: return;
            case 0x04: {
                if (!typed || vertices == kNone) break;
                const VertexLayout layout(type);
                const std::uint32_t count = arg & 0xFFFFu;
                draw(layout, vertices, layout.index_size ? indices : kNone, count, mode);
                if (layout.index_size == 0) vertices += std::size_t{count} * layout.stride;
                else if (indices != kNone) indices += std::size_t{count} * layout.index_size;
                break;
            }
            default: break;
            }
        }
    }

    void draw(const VertexLayout &layout, std::size_t vertices, std::size_t indices, std::uint32_t count, Mesh mode) {
        if (layout.colour_format < 6 || layout.stride == 0) return; // no 4444 or 8888 colour
        std::uint32_t used = count;
        if (indices != ~std::size_t{0}) {
            used = 0;
            for (std::uint32_t k = 0; k < count; ++k) {
                const std::size_t at = indices + std::size_t{k} * layout.index_size;
                if (at + layout.index_size > model_.size()) break;
                used = std::max(used, (layout.index_size == 1 ? model_[at] : get16(model_, at)) + 1u);
            }
        }
        for (std::uint32_t v = 0; v < used; ++v) {
            const std::size_t vertex = vertices + std::size_t{v} * layout.stride;
            if (vertex + layout.stride > model_.size()) return;
            grade(layout, vertex, mode);
        }
    }

    void grade(const VertexLayout &layout, std::size_t vertex, Mesh mode) {
        const std::size_t colour = vertex + layout.colour;
        if (!seen_.insert(colour).second) return; // draws share vertices: each once
        float warmth = 0.0f, mottle = 1.0f;
        if ((mode == Mesh::Village || mode == Mesh::House) && layout.position_size == 2) {
            const std::size_t at = vertex + layout.position;
            const float x = get_s16(model_, at) * scale_[0], y = get_s16(model_, at + 2) * scale_[1], z = get_s16(model_, at + 4) * scale_[2];
            warmth = warmth_from(warm_lights(stage_), x, y, z, mode == Mesh::Village ? 2.0f : 1.0f);
            if (mode == Mesh::Village) { // moonlight through broken cloud: a few percent darker or lighter
                const auto key = [&](std::size_t p) {
                    return static_cast<std::uint32_t>(static_cast<std::int32_t>(static_cast<std::int16_t>(get16(model_, p))));
                };
                mottle = 0.90f + 0.18f * hash01((key(at) * 73856093u) ^ (key(at + 4) * 83492791u));
            }
        }
        if (layout.colour_format == 6) {
            const std::uint32_t v = get16(model_, colour);
            const Rgb out = night_vertex({static_cast<float>(v & 15) / 15.0f, static_cast<float>((v >> 4) & 15) / 15.0f, static_cast<float>((v >> 8) & 15) / 15.0f}, mode, warmth, mottle);
            put16(model_, colour, rounded(out[0] * 15.0f, 15.0f) | rounded(out[1] * 15.0f, 15.0f) << 4 | rounded(out[2] * 15.0f, 15.0f) << 8 | (v & 0xF000u));
        } else {
            const Rgb out = night_vertex({model_[colour] / 255.0f, model_[colour + 1] / 255.0f, model_[colour + 2] / 255.0f}, mode, warmth, mottle);
            for (std::size_t k = 0; k < 3; ++k) model_[colour + k] = byte(out[k] * 255.0f);
        }
    }

    Bytes model_;
    std::uint16_t stage_;
    bool moving_;
    std::array<float, 3> scale_{};
    std::unordered_set<std::size_t> seen_;
};

constexpr std::uint32_t kPmo = 0x006F6D70u, kTmh = 0x484D542Eu; // "pmo", ".TMH"

} // namespace

std::span<const WarmLight> warm_lights(std::uint16_t stage) {
    if (stage == kPokke) return kVillageLights;
    if (stage == kHouse) return kHouseLights;
    return {};
}

float drift(std::uint32_t frame, unsigned shift, std::uint32_t seed) {
    const std::uint32_t cell = frame >> shift;
    float f = static_cast<float>(frame & ((1u << shift) - 1u)) / static_cast<float>(1u << shift);
    f = f * f * (3.0f - 2.0f * f);
    const float a = hash01(cell * 0x9E3779B1u + seed), b = hash01((cell + 1u) * 0x9E3779B1u + seed);
    return a + (b - a) * f;
}

float flame_level(Flame kind, std::uint32_t source, std::uint32_t frame) {
    const std::uint32_t seed = source * 0x2C1B3C6Du + 0x51u;
    switch (kind) {
    case Flame::Fire: { // it dances, and now and then a gust flattens it
        const float level = 0.80f + 0.16f * drift(frame, 3, seed) + 0.08f * drift(frame, 1, seed + 3u);
        const float gust = drift(frame, 6, seed + 11u);
        return gust < 0.16f ? level * (0.50f + gust * (0.50f / 0.16f)) : level;
    }
    case Flame::Forge: { // up and down like bellows
        const float b = drift(frame, 5, seed);
        return 0.70f + 0.34f * b * b + 0.05f * drift(frame, 1, seed + 5u);
    }
    case Flame::Candle: return 0.84f + 0.12f * drift(frame, 2, seed) + 0.04f * drift(frame, 1, seed + 7u);
    default: { // a lantern barely moves, and once in a while falters
        const float level = 0.92f + 0.06f * drift(frame, 5, seed), falter = drift(frame, 7, seed + 9u);
        return falter < 0.07f ? level * (0.60f + falter * (0.40f / 0.07f)) : level;
    }
    }
}

std::array<float, 3> flame_colour(Flame kind, float level) {
    constexpr float kColours[4][3] = {{1.0f, 0.66f, 0.32f}, {1.0f, 0.54f, 0.18f}, {1.0f, 0.40f, 0.10f}, {1.0f, 0.62f, 0.28f}};
    const float *c = kColours[static_cast<std::size_t>(kind)];
    return {c[0] * level, c[1] * level * level, c[2] * level * level * level};
}

std::size_t pack_size(std::span<const std::uint8_t> head) {
    const std::uint32_t count = get32(head, 0);
    if (count < 4 || count > 32 || head.size() < 4 + std::size_t{count} * 8) return 0;
    std::size_t size = 0;
    for (std::uint32_t i = 0; i < count; ++i) {
        size = std::max(size, std::size_t{get32(head, 4 + i * 8)} + get32(head, 8 + i * 8));
    }
    return size;
}

bool grade_pack(std::span<std::uint8_t> pack, std::uint16_t stage) {
    const std::size_t size = pack_size(pack.first(std::min(pack.size(), kPackHead)));
    if (size == 0 || size > pack.size()) return false;
    std::array<Bytes, 4> entry;
    for (std::size_t i = 0; i < 4; ++i) entry[i] = pack.subspan(get32(pack, 4 + i * 8), get32(pack, 8 + i * 8));
    if (entry[0].size() < 0x40 || get32(entry[0], 0) != kPmo || entry[1].size() < 0x20 || get32(entry[1], 0) != kTmh ||
        entry[2].size() < 0x40 || get32(entry[2], 0) != kPmo || entry[3].size() < 0xAA || get16(entry[3], 0) != 2)
        return false;
    struct Shape {
        std::uint16_t stage;
        std::uint32_t still, moving, textures;
    };
    constexpr Shape kShapes[] = {{kPokke, 22, 20, 42}, {kPokke, 22, 21, 42}, // 21: a mod's Item Box in the village
                                 {kFarm, 9, 73, 44}, {kKitchen, 7, 47, 49}, {kHall, 4, 9, 29}};
    const auto *shape = std::find_if(std::begin(kShapes), std::end(kShapes), [&](const Shape &s) {
        return get16(entry[0], 0x1C) == s.still && get16(entry[2], 0x1C) == s.moving && get32(entry[1], 8) == s.textures;
    });
    if (shape == std::end(kShapes)) return false;
    if (shape->stage != kPokke) stage = shape->stage;
    else if (stage != kPokke && stage != kHouse) return false;

    switch (stage) {
    case kHouse: house_lighting(entry[3]); break;
    case kKitchen: kitchen_lighting(entry[3]); break;
    case kHall: put_float(entry[3], 0x7E, kSunHeight); break; // its fog and torchlight stay
    case kFarm: outdoor_lighting(entry[3], kFarmFogFar, false); break;
    default: outdoor_lighting(entry[3], kVillageFogFar, true);
    }
    grade_palettes(entry[1], stage);
    ModelGrader(entry[0], stage, false).run();
    ModelGrader(entry[2], stage, true).run();
    return true;
}

bool grade_school(std::span<std::uint8_t> file) {
    constexpr std::uint32_t kPictures = 5;
    if (get32(file, 0) != kTmh || get32(file, 8) != kPictures) return false;
    std::array<Picture, kPictures> pictures;
    std::size_t at = 16;
    for (Picture &p : pictures) {
        p = picture_at(file, at);
        if (p.end == 0 || p.palette.empty() || p.format != 3 || p.entries > 256) return false;
        at = p.end;
    }
    for (std::size_t i = 0; i < pictures.size(); ++i) {
        const float gain = i == 2 || i == 4 ? 1.25f : 1.9f; // the school's front and the path up are outdoors
        for (std::uint32_t c = 0; c < pictures[i].entries; ++c) {
            Colour e = read_entry(pictures[i].palette, 3, c);
            night_curve(e, gain);
            write_entry(pictures[i].palette, 3, c, e);
        }
        unlike_day(file, pictures[i]);
    }
    return true;
}

} // namespace mhf::mhfu::night
