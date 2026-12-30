#include "pokke_night.hpp"

// Ported from Whetstone's night village: see pokke_night_logic.hpp. There it is code that runs in the game; here the
// game program hooks the same places, and writes its GE commands where the game writes its own.

#include "mhfu_region_data.hpp" // generated from this release's regions/<disc>/symbols.toml [data]
#include "pokke_night_logic.hpp"

#include "mhf/psp/abi.hpp"
#include "mhf/psp/runtime.hpp"

#include <algorithm>
#include <array>
#include <atomic>
#include <bit>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <memory>
#include <optional>
#include <random>
#include <utility>
#include <vector>

namespace mhf::mhfu {
namespace {

namespace region = psp::generated::mhfu_region_data;
using psp::Context;
using psp::Runtime;
using Vec = std::array<float, 3>;

constexpr std::uint32_t kStageBeingEntered = 0x6AF0E; // u16 in GameSys
constexpr std::uint32_t kPlayerSlot = 0x28, kPlayers = 0x0C, kPlayerSlots = 6;
constexpr std::uint32_t kPlayerPosition = 0x200, kPlayerStage = 0x29A;
constexpr std::uint32_t kViewMatrix = 0xB80; // in the renderer: 4 x 4, row vectors
constexpr std::uint32_t kCollisionFloor = 0x214;
constexpr std::uint8_t kDoorKeepsPack = 0x08;
constexpr std::uint32_t kSkyLayer = 2, kSolidLayer = 5, kSolidBuckets = 32;
constexpr std::uint32_t kVillageTrackRiff = 0x252E08; // the village track's RIFF size, the same on every disc

std::atomic<PokkeNight> wanted{PokkeNight::off};
std::shared_ptr<const std::vector<std::int16_t>> music;

struct State {
    PokkeNight mode = PokkeNight::off; // as last rolled for
    bool night = false;                // the hour, when a stage loads next
    bool graded = false;               // the loaded stage is by night
    bool quest_seen = false;           // a roll is owed
    std::uint16_t stage = 0;           // the hunter's, this frame, when it is by night; 0 otherwise
    std::uint32_t frame = 0;
    Vec hunter{};
    float fly_ground = 0.0f;
    bool fly_ground_set = false;
    std::uint32_t school = 0; // the School's pictures being loaded
    std::uint32_t pending = 0; // a character's lights in the list, until its own place is known
};
State state;
std::minstd_rand dice{std::random_device{}()};

void roll() {
    state.mode = wanted.load();
    state.night = state.mode == PokkeNight::always || (state.mode == PokkeNight::sometimes && dice() % 3u == 0u);
}
void roll_if_owed(Runtime &rt) {
    if (state.mode != wanted.load() || (state.quest_seen && !rt.overlay_active("_ovl_game_task"))) {
        state.quest_seen = false;
        roll();
    }
}

// --- The display list ---

constexpr std::uint32_t command(std::uint32_t op, std::uint32_t argument) { return op << 24 | (argument & 0xFFFFFFu); }
std::uint32_t command(std::uint32_t op, float v) { return op << 24 | std::bit_cast<std::uint32_t>(v) >> 8; }

struct Vertex {
    std::uint32_t colour; // ABGR
    std::int16_t x, y, z;
};
constexpr std::uint32_t kVertexBytes = 12, kVertexType = 0x00011C; // 8888 colour, s16 position

class List {
public:
    explicit List(Runtime &rt) : mem_(rt.memory()), at_(mem_.load32(*region::mh_night_ge_list)) {}
    ~List() { mem_.store32(*region::mh_night_ge_list, at_); }
    List(const List &) = delete;
    List &operator=(const List &) = delete;
    void add(std::uint32_t word) {
        mem_.store32(at_, word);
        at_ += 4;
    }
    [[nodiscard]] std::uint32_t at() const { return at_; }

private:
    psprecomp::GuestMemory &mem_;
    std::uint32_t at_;
};

// The vertices drawn, in three buffers used in turn: the GE draws a frame's list while the next one is made.
class Arena {
public:
    static constexpr std::uint32_t kVertices = 2400, kFrames = 3, kBytes = kVertices * kVertexBytes * kFrames;
    void give(std::uint32_t block) { block_ = block; }
    void next_frame() {
        frame_ = (frame_ + 1) % kFrames;
        used_ = 0;
    }
    // Copies the vertices in and draws them as triangles, with the world matrix already set.
    void draw(Runtime &rt, List &list, const std::vector<Vertex> &vertices) {
        const auto count = static_cast<std::uint32_t>(vertices.size());
        if (count == 0 || used_ + count > kVertices) return;
        const std::uint32_t at = block_ + (frame_ * kVertices + used_) * kVertexBytes;
        used_ += count;
        auto &mem = rt.memory();
        for (std::uint32_t i = 0; i < count; ++i) {
            const Vertex &v = vertices[i];
            const std::uint32_t to = at + i * kVertexBytes;
            mem.store32(to, v.colour);
            mem.store16(to + 4, static_cast<std::uint16_t>(v.x));
            mem.store16(to + 6, static_cast<std::uint16_t>(v.y));
            mem.store16(to + 8, static_cast<std::uint16_t>(v.z));
        }
        list.add(command(0x10, (at >> 8) & 0x0F0000u));
        list.add(command(0x01, at));
        list.add(command(0x04, 3u << 16 | count));
    }

private:
    std::uint32_t block_ = 0, frame_ = 0, used_ = 0;
};
Arena arena;

std::uint32_t colour_word(float r, float g, float b) { // 0xBBGGRR
    const auto channel = [](float v) { return static_cast<std::uint32_t>(std::clamp(v, 0.0f, 1.0f) * 255.0f + 0.5f); };
    return channel(b) << 16 | channel(g) << 8 | channel(r);
}
constexpr std::uint32_t kOpaque = 0xFF000000u;

std::int16_t coordinate(float v) { return static_cast<std::int16_t>(std::clamp(v, -32767.0f, 32767.0f)); }
Vertex vertex(std::uint32_t colour, const Vec &p) { return {colour | kOpaque, coordinate(p[0]), coordinate(p[1]), coordinate(p[2])}; }

struct View {
    std::array<float, 16> m{};
    [[nodiscard]] Vec place(const Vec &p) const {
        Vec out;
        for (std::size_t c = 0; c < 3; ++c) out[c] = p[0] * m[c] + p[1] * m[4 + c] + p[2] * m[8 + c] + m[12 + c];
        return out;
    }
    [[nodiscard]] Vec right() const { return {m[0], m[4], m[8]}; } // the camera's, in the world
    [[nodiscard]] Vec up() const { return {m[1], m[5], m[9]}; }
};
std::optional<View> camera_view(Runtime &rt) {
    const auto &mem = rt.memory();
    const std::uint32_t renderer = mem.load32(*region::mh_night_renderer);
    if (!mem.contains(renderer, kViewMatrix + 64)) return std::nullopt;
    View v;
    for (std::uint32_t i = 0; i < 16; ++i) v.m[i] = std::bit_cast<float>(mem.load32(renderer + kViewMatrix + i * 4));
    return v;
}

// The world matrix: the view (its rotation scaled for s16 positions) moved by `from`; `far`: no move at all, the sky.
void world_matrix(List &list, const View &view, float scale, const Vec &from, bool far = false) {
    list.add(command(0x3A, 0u));
    for (std::size_t row = 0; row < 3; ++row)
        for (std::size_t c = 0; c < 3; ++c) list.add(command(0x3B, view.m[row * 4 + c] * scale));
    const Vec place = far ? Vec{} : view.place(from);
    for (const float v : place) list.add(command(0x3B, v));
}

// Glows: added to the picture, unlit, untextured, without fog, tested against the depth but not written to it.
void begin_glow(List &list, bool depth_test) {
    list.add(command(0x13, 0u));
    list.add(command(0x12, kVertexType));
    for (const std::uint32_t off : {0x17u, 0x1Eu, 0x22u, 0x1Du, 0x1Fu}) list.add(command(off, 0u)); // light, texture, alpha test, culling, fog
    list.add(command(0x50, 1u));
    list.add(command(0x21, 1u));
    list.add(command(0xDF, 0x0000AAu));
    list.add(command(0xE0, 0xFFFFFFu));
    list.add(command(0xE1, 0xFFFFFFu));
    list.add(command(0x23, depth_test ? 1u : 0u));
    if (depth_test) list.add(command(0xDE, 5u));
    list.add(command(0xE7, 1u));
}
void end_glow(List &list) { // as the game expects it
    for (const std::uint32_t on : {0x23u, 0x17u, 0x1Eu, 0x22u, 0x1Fu}) list.add(command(on, 1u));
    list.add(command(0x21, 0u));
    list.add(command(0xDF, 0x000032u));
    list.add(command(0xE0, 0xFFFFFFu));
    list.add(command(0xE1, 0xFFFFFFu));
    list.add(command(0xE7, 0u));
}

// --- The characters' lights ---

struct PointLight {
    Vec place{}; // in view space
    std::uint32_t diffuse = 0, ambient = 0;
};
using Three = std::array<PointLight, 3>;
constexpr std::uint32_t kLightWords = 10;
constexpr Vec kFireFade{0.25f, 0.0006f, 0.0000045f}, kFlyFade{1.0f, 0.0f, 1.0f / (80.0f * 80.0f)};

void put_light(List &list, std::uint32_t n, const PointLight &light, const Vec &fade) {
    list.add(command(0x5F + n, 0x000100u)); // a point light
    for (std::uint32_t c = 0; c < 3; ++c) list.add(command(0x63 + n * 3 + c, light.place[c]));
    for (std::uint32_t c = 0; c < 3; ++c) list.add(command(0x7B + n * 3 + c, fade[c]));
    list.add(command(0x8F + n * 3, light.ambient));
    list.add(command(0x90 + n * 3, light.diffuse));
    list.add(command(0x91 + n * 3, 0u));
}

// The three fires nearest `at`. One fades to nothing as the next comes as near, so nothing pops when they change.
Three nearest_fires(const View &view, const Vec &at) {
    const auto lights = night::warm_lights(state.stage);
    struct Near {
        float distance;
        std::uint32_t source;
        Vec place;
    };
    std::vector<Near> near;
    const float lift = state.stage == night::kHouse ? 40.0f : 70.0f;
    for (std::uint32_t i = 0; i < lights.size(); ++i) {
        const Vec p = view.place({lights[i].x, lights[i].y, lights[i].z});
        near.push_back({std::hypot(at[0] - p[0], at[1] - p[1], at[2] - p[2]), i, view.place({lights[i].x, lights[i].y + lift, lights[i].z})});
    }
    std::sort(near.begin(), near.end(), [](const Near &a, const Near &b) { return a.distance < b.distance; });
    Three out;
    const float next = near.size() > 3 ? near[3].distance : 1.0e30f;
    for (std::size_t n = 0; n < std::min<std::size_t>(3, near.size()); ++n) {
        const night::WarmLight &light = lights[near[n].source];
        const auto rgb = night::flame_colour(light.kind, night::flame_level(light.kind, near[n].source, state.frame));
        const float k = light.intensity * std::min(1.0f, (next - near[n].distance) / 320.0f);
        out[n] = {near[n].place, colour_word(rgb[0] * k, rgb[1] * k, rgb[2] * k), colour_word(rgb[0] * k * 0.14f, rgb[1] * k * 0.14f, rgb[2] * k * 0.14f)};
    }
    return out;
}

// --- The Farm's fireflies ---

constexpr std::uint32_t kFlies = 48;
constexpr float kFlyRange = 1600.0f;
struct Fly {
    float x, z, lift;
    std::uint32_t phase, speed;
};
const std::array<Fly, kFlies> &flies() {
    static const auto made = [] {
        std::array<Fly, kFlies> out{};
        std::minstd_rand random{0x466C};
        const auto between = [&](float low, float high) { return std::uniform_real_distribution<float>(low, high)(random); };
        for (std::uint32_t i = 0; i < kFlies; ++i) {
            // Of each 16: two low over the grass, five above, the rest about the hunter's head (176 units up).
            const std::uint32_t band = i % 16;
            const float lift = band >= 14 ? between(25.0f, 88.0f) : band % 3 == 0 ? between(220.0f, 347.0f) : between(140.0f, 203.0f);
            out[i] = {between(0.0f, 2 * kFlyRange), between(0.0f, 2 * kFlyRange), lift, static_cast<std::uint32_t>(random() & 255u),
                      26u + static_cast<std::uint32_t>(random() & 15u)};
        }
        return out;
    }();
    return made;
}
struct FlyNow {
    Vec from_hunter;
    float glow;
};
FlyNow fly_now(std::uint32_t i) {
    const Fly &fly = flies()[i];
    const std::uint32_t seed = i * 0x68E31DA4u + 0x17u;
    const auto wander = [&](unsigned shift, std::uint32_t k) { return night::drift(state.frame, shift, seed + k) - 0.5f; };
    // A square around the hunter: a fly that leaves it comes back on the far side, faded out at the rim.
    const auto wrap = [](float v) { return v - std::floor((v + kFlyRange) / (2 * kFlyRange)) * 2 * kFlyRange; };
    const float x = wrap(fly.x + 160.0f * wander(7, 0) + 50.0f * wander(5, 1) - state.hunter[0]);
    const float z = wrap(fly.z + 160.0f * wander(7, 2) + 50.0f * wander(5, 3) - state.hunter[2]);
    const float fade = std::max(0.0f, 1.0f - (x * x + z * z) / (kFlyRange * kFlyRange));
    const std::uint32_t t = (((state.frame * fly.speed) >> 4) + fly.phase) & 255u; // a short flash, a long wait
    float level = 0.06f;
    if (t < 56) {
        const float b = static_cast<float>(t) / 56.0f, l = 4.0f * b * (1.0f - b);
        level += 0.94f * l * l;
    }
    return {{x, fly.lift + 60.0f * wander(6, 4), z}, level * fade};
}
// The fly that lights `at` the most.
PointLight brightest_fly(const View &view, const Vec &at) {
    PointLight out;
    float best = 0.0f;
    for (std::uint32_t i = 0; i < kFlies; ++i) {
        const FlyNow fly = fly_now(i);
        const Vec p = view.place({state.hunter[0] + fly.from_hunter[0], state.fly_ground + fly.from_hunter[1], state.hunter[2] + fly.from_hunter[2]});
        const float dx = at[0] - p[0], dy = at[1] - p[1], dz = at[2] - p[2];
        const float lit = fly.glow / (kFlyFade[0] + kFlyFade[2] * (dx * dx + dy * dy + dz * dz));
        if (lit <= best) continue;
        best = lit;
        const float l = fly.glow, a = l * 0.12f;
        out = {p, colour_word(0.45f * l, 0.90f * l, 0.22f * l), colour_word(0.45f * a, 0.90f * a, 0.22f * a)};
    }
    return out;
}
void draw_fireflies(Runtime &rt, const View &view) {
    const Vec right = view.right(), up = view.up();
    std::vector<Vertex> out;
    constexpr std::uint32_t kSides = 6;
    for (std::uint32_t i = 0; i < kFlies; ++i) {
        const FlyNow fly = fly_now(i);
        const float l = fly.glow, radius = 30.0f * (0.5f + 0.5f * l);
        if (l < 0.004f) continue;
        const auto rim = [&](std::uint32_t side, float r) {
            const float a = static_cast<float>(side % kSides) * 1.0471976f, c = std::cos(a) * r, s = std::sin(a) * r;
            return Vec{fly.from_hunter[0] + right[0] * c + up[0] * s, fly.from_hunter[1] + right[1] * c + up[1] * s, fly.from_hunter[2] + right[2] * c + up[2] * s};
        };
        const std::uint32_t core = colour_word(0.95f * l, l, 0.55f * l), ring = colour_word(0.42f * l, 0.62f * l, 0.10f * l);
        for (std::uint32_t k = 0; k < kSides; ++k) {
            const Vertex a = vertex(ring, rim(k, radius * 0.22f)), b = vertex(ring, rim(k + 1, radius * 0.22f));
            const Vertex c = vertex(0, rim(k, radius)), d = vertex(0, rim(k + 1, radius));
            for (const Vertex &v : {vertex(core, fly.from_hunter), a, b, a, c, b, b, c, d}) out.push_back(v);
        }
    }
    List list(rt);
    begin_glow(list, true);
    world_matrix(list, view, 32768.0f, {state.hunter[0], state.fly_ground, state.hunter[2]});
    arena.draw(rt, list, out);
    end_glow(list);
}

// --- The sky ---

struct Star {
    std::array<Vec, 3> corner;
    Vec colour;
    std::uint32_t phase, speed;
};
constexpr float kSky = 32000.0f;
void across(const Vec &d, Vec &u, Vec &v) { // two directions square to d
    const float l = std::max(std::hypot(d[0], d[2]), 0.001f);
    u = {-d[2] / l, 0.0f, d[0] / l};
    v = {d[1] * u[2], d[2] * u[0] - d[0] * u[2], -d[1] * u[0]};
}
Vec on_sky(const Vec &d, const Vec &u, const Vec &v, float a, float b) {
    return {(d[0] + u[0] * a + v[0] * b) * kSky, (d[1] + u[1] * a + v[1] * b) * kSky, (d[2] + u[2] * a + v[2] * b) * kSky};
}
const std::vector<Star> &stars() {
    static const auto made = [] {
        constexpr Vec kTints[4] = {{0.94f, 0.96f, 1.0f}, {0.73f, 0.84f, 1.0f}, {1.0f, 0.91f, 0.75f}, {0.84f, 0.87f, 1.0f}};
        std::vector<Star> out;
        std::minstd_rand random{0x506F6B6B};
        const auto between = [&](float low, float high) { return std::uniform_real_distribution<float>(low, high)(random); };
        for (std::uint32_t i = 0; i < 112; ++i) {
            Vec d{};
            float l = 0.0f;
            while (l <= 0.2f || l > 1.0f) {
                d = {between(-1.0f, 1.0f), between(0.10f, 0.96f), between(-1.0f, 1.0f)};
                l = std::hypot(d[0], d[1], d[2]);
            }
            for (float &c : d) c /= l;
            Vec u, v;
            across(d, u, v);
            const float size = i < 20 ? 0.0046f : i < 60 ? 0.0033f : 0.0024f, bright = i < 20 ? 1.0f : i < 60 ? 0.82f : 0.61f;
            Vec tint = kTints[random() & 3u];
            for (float &c : tint) c *= bright;
            out.push_back({{on_sky(d, u, v, 0, size), on_sky(d, u, v, -0.866f * size, -0.5f * size), on_sky(d, u, v, 0.866f * size, -0.5f * size)},
                           tint, static_cast<std::uint32_t>(random() & 63u), 1u + static_cast<std::uint32_t>(random() & 1u)});
        }
        return out;
    }();
    return made;
}
void draw_sky(Runtime &rt, const View &view) {
    std::vector<Vertex> out;
    for (const Star &star : stars()) {
        const std::uint32_t t = ((state.frame >> 1) * star.speed + star.phase) & 63u;
        const float k = (148.0f + 3.0f * static_cast<float>(t < 32 ? t : 63 - t)) / 256.0f;
        for (const Vec &p : star.corner) out.push_back(vertex(colour_word(star.colour[0] * k, star.colour[1] * k, star.colour[2] * k), p));
    }
    Vec d{-0.42f, 0.34f, -0.84f}, u, v; // the moon, where its light comes from
    const float l = std::hypot(d[0], d[1], d[2]);
    for (float &c : d) c /= l;
    across(d, u, v);
    constexpr std::uint32_t kSides = 24;
    const auto disc = [&](float radius, std::uint32_t middle, std::uint32_t rim) {
        for (std::uint32_t k = 0; k < kSides; ++k) {
            const auto at = [&](std::uint32_t side) {
                const float a = static_cast<float>(side) * 6.2831853f / static_cast<float>(kSides);
                return on_sky(d, u, v, std::cos(a) * radius, std::sin(a) * radius);
            };
            out.push_back(vertex(middle, on_sky(d, u, v, 0, 0)));
            out.push_back(vertex(rim, at(k)));
            out.push_back(vertex(rim, at(k + 1)));
        }
    };
    disc(0.060f, 0x543628u, 0u); // its halo
    disc(0.021f, 0xF8F0E4u, 0xE4D4C4u);
    List list(rt);
    begin_glow(list, false); // over the sky's dome, before the mountains, which hide it
    world_matrix(list, view, 1000.0f, {}, true);
    arena.draw(rt, list, out);
    end_glow(list);
}

// --- The village's glows: halos at the fires, pools of light on the ground, mist ---

// The highest floor of the stage's collision under (x, z), among the square's heights.
std::optional<float> floor_at(const psprecomp::GuestMemory &mem, std::uint32_t floor, float x, float z) {
    constexpr float kLow = -1000.0f, kHigh = -300.0f;
    const std::uint32_t width = mem.load32(floor), depth = mem.load32(floor + 4), columns = mem.load32(floor + 8), rows = mem.load32(floor + 12);
    const std::uint32_t grid = mem.load32(floor + 0x18);
    if (width == 0 || depth == 0 || x < 0.0f || z < 0.0f) return std::nullopt;
    const auto gx = static_cast<std::uint32_t>(x / static_cast<float>(width)), gz = static_cast<std::uint32_t>(z / static_cast<float>(depth));
    if (gx >= columns || gz >= rows || !mem.contains(grid + (gx * rows + gz) * 4, 4)) return std::nullopt;
    const std::uint32_t cell = mem.load32(grid + (gx * rows + gz) * 4);
    std::optional<float> found;
    for (std::uint32_t k = 0; k < 512 && mem.contains(cell + k * 4, 4); ++k) {
        const std::uint32_t triangle = mem.load32(cell + k * 4);
        if (triangle == 0xFFFFFFFFu || !mem.contains(triangle, 0x38)) break;
        const auto number = [&](std::uint32_t at) { return std::bit_cast<float>(mem.load32(triangle + at)); };
        const float nx = number(0x28), ny = number(0x2C), nz = number(0x30), nd = number(0x34);
        if (!(ny > 0.3f)) continue;
        bool left = false, right = false; // inside, seen from above: on the same side of the three edges
        for (std::uint32_t e = 0; e < 3; ++e) {
            const std::uint32_t a = 4 + e * 12, b = 4 + (e + 1) % 3 * 12;
            const float side = (number(b) - number(a)) * (z - number(a + 8)) - (number(b + 8) - number(a + 8)) * (x - number(a));
            left |= side > 0.0f;
            right |= side < 0.0f;
        }
        if (left && right) continue;
        const float height = -(nx * x + nz * z + nd) / ny;
        if (height >= kLow && height < kHigh && (!found || height > *found)) found = height;
    }
    return found;
}

struct Pool {
    float x, y, z, radius;
    Vec colour;
};
constexpr Pool kPools[] = { // each lit by the village light of the same place in the list
    {10509.0f, -700.0f, 8533.0f, 480.0f, {0.470f, 0.243f, 0.063f}}, // round the campfire
    {10830.0f, -698.0f, 9340.0f, 420.0f, {0.376f, 0.227f, 0.071f}}, // out of the Item Shop
    {11370.0f, -696.0f, 9740.0f, 420.0f, {0.376f, 0.227f, 0.071f}}, // the Armory
    {11480.0f, -696.0f, 9370.0f, 360.0f, {0.439f, 0.227f, 0.055f}}, // the Smithy
    {8980.0f, -698.0f, 9150.0f, 400.0f, {0.353f, 0.220f, 0.071f}},  // the Gathering Hall
};
constexpr std::uint32_t kPoolRings = 3, kPoolSides = 10;
constexpr std::uint32_t kMist = 13; // points a side
constexpr float kMistCell = 340.0f, kMistX = 8200.0f, kMistZ = 7600.0f;

struct GroundPoint {
    Vec place{};
    bool on = false; // there is ground under it
};
struct MistPoint : GroundPoint {
    float low = 0, high = 0, warm = 0;
    std::uint32_t phase = 0;
};
struct Ground {
    std::uint32_t floor = 1; // the floor it lies on; 1: not laid yet
    std::array<std::array<GroundPoint, 1 + kPoolRings * kPoolSides>, std::size(kPools)> pools;
    std::array<MistPoint, kMist * kMist> mist;
};
Ground ground;

// Lays the pools and the mist on the stage's floor, once a load: hung level, the ground's rises would hide them.
void lay_ground(Runtime &rt) {
    const auto &mem = rt.memory();
    const std::uint32_t collision = mem.load32(*region::mh_night_collision);
    std::uint32_t floor = mem.contains(collision, kCollisionFloor + 4) ? mem.load32(collision + kCollisionFloor) : 0;
    if (!mem.contains(floor, 0x1C)) floor = 0;
    if (floor == ground.floor) return;
    ground.floor = floor;
    if (floor && !floor_at(mem, floor, kPools[0].x, kPools[0].z)) floor = 0; // not the village's: level
    const auto lay = [&](GroundPoint &p, float x, float level, float z, float above) {
        const auto height = floor ? floor_at(mem, floor, x, z) : std::optional<float>(level - above);
        p.on = height.has_value();
        p.place = {x, height.value_or(level) + above, z};
    };
    for (std::size_t i = 0; i < std::size(kPools); ++i) {
        const Pool &pool = kPools[i];
        lay(ground.pools[i][0], pool.x, pool.y, pool.z, 14.0f);
        for (std::uint32_t ring = 0; ring < kPoolRings; ++ring)
            for (std::uint32_t k = 0; k < kPoolSides; ++k) {
                const float reach = pool.radius * static_cast<float>(ring + 1) / static_cast<float>(kPoolRings);
                const float a = static_cast<float>(k) * 6.2831853f / static_cast<float>(kPoolSides);
                lay(ground.pools[i][1 + ring * kPoolSides + k], pool.x + std::cos(a) * reach, pool.y, pool.z + std::sin(a) * reach, 14.0f);
            }
    }
    std::minstd_rand random{0x4D697374};
    for (std::uint32_t j = 0; j < kMist; ++j)
        for (std::uint32_t i = 0; i < kMist; ++i) {
            MistPoint &p = ground.mist[j * kMist + i];
            const float x = kMistX + static_cast<float>(i) * kMistCell, z = kMistZ + static_cast<float>(j) * kMistCell;
            lay(p, x, -684.0f, z, 24.0f);
            const std::uint32_t in = std::min({i, j, kMist - 1 - i, kMist - 1 - j}); // clear at the rim: no edge shows
            const float keep = static_cast<float>(std::min(in, 3u)) / 3.0f;
            p.low = keep * static_cast<float>(random() & 63u) / 255.0f;
            p.high = keep * static_cast<float>(96u + (random() & 0x9Fu)) / 255.0f;
            p.phase = static_cast<std::uint32_t>(random() & 255u);
            p.warm = 0.0f;
            for (const Pool &pool : kPools) p.warm += std::max(0.0f, 1.0f - std::hypot(x - pool.x, z - pool.z) / 900.0f);
            p.warm = std::min(p.warm, 1.0f);
        }
}

void draw_village_glows(Runtime &rt, const View &view) {
    lay_ground(rt);
    const auto lights = night::warm_lights(night::kPokke);
    const Vec right = view.right(), up = view.up();
    std::vector<Vertex> out;
    for (std::uint32_t i = 0; i < lights.size(); ++i) { // halos, facing the camera
        const night::WarmLight &light = lights[i];
        const auto rgb = night::flame_colour(light.kind, night::flame_level(light.kind, i, state.frame));
        const float k = 0.58f * light.intensity / 0.85f;
        const Vec middle{light.x, light.y + light.halo_lift, light.z};
        constexpr std::uint32_t kSides = 16;
        const auto rim = [&](std::uint32_t side) {
            const float a = static_cast<float>(side) * 6.2831853f / static_cast<float>(kSides), c = std::cos(a) * light.halo, s = std::sin(a) * light.halo;
            return Vec{middle[0] + right[0] * c + up[0] * s, middle[1] + right[1] * c + up[1] * s, middle[2] + right[2] * c + up[2] * s};
        };
        for (std::uint32_t side = 0; side < kSides; ++side) {
            out.push_back(vertex(colour_word(rgb[0] * k, rgb[1] * k, rgb[2] * k), middle));
            out.push_back(vertex(0, rim(side)));
            out.push_back(vertex(0, rim(side + 1)));
        }
    }
    for (std::uint32_t i = 0; i < std::size(kPools); ++i) { // pools, brighter and redder with their fire
        const float l = night::flame_level(lights[i].kind, i, state.frame);
        const Vec &c = kPools[i].colour;
        const auto point = [&](std::uint32_t ring, std::uint32_t side) {
            const GroundPoint &p = ground.pools[i][ring == 0 ? 0 : 1 + (ring - 1) * kPoolSides + side % kPoolSides];
            const float k = p.on ? static_cast<float>(kPoolRings - ring) / static_cast<float>(kPoolRings) : 0.0f;
            return vertex(colour_word(c[0] * l * k, c[1] * l * l * k, c[2] * l * l * l * k), p.place);
        };
        for (std::uint32_t side = 0; side < kPoolSides; ++side) {
            for (const Vertex &v : {point(0, 0), point(1, side), point(1, side + 1)}) out.push_back(v);
            for (std::uint32_t ring = 1; ring < kPoolRings; ++ring) {
                const Vertex a = point(ring, side), b = point(ring, side + 1), e = point(ring + 1, side), f = point(ring + 1, side + 1);
                for (const Vertex &v : {a, e, f, a, f, b}) out.push_back(v);
            }
        }
    }
    std::vector<Vertex> mist;
    const auto mist_vertex = [&](std::uint32_t i, std::uint32_t j) {
        const MistPoint &p = ground.mist[j * kMist + i];
        const std::uint32_t t = ((state.frame >> 2) + p.phase) & 255u;
        const float k = static_cast<float>(t < 128 ? t : 255 - t) / 127.0f;
        float d = p.low + (p.high - p.low) * k;
        d = p.on ? d * d : 0.0f; // patches, not a flat haze
        const float w = d * p.warm;
        return vertex(colour_word(d * 0.173f + w * 0.18f, d * 0.196f + w * 0.063f, d * 0.235f), p.place);
    };
    for (std::uint32_t j = 0; j + 1 < kMist; ++j)
        for (std::uint32_t i = 0; i + 1 < kMist; ++i) {
            const Vertex a = mist_vertex(i, j), b = mist_vertex(i + 1, j), c = mist_vertex(i, j + 1), d = mist_vertex(i + 1, j + 1);
            for (const Vertex &v : {a, b, c, b, d, c}) mist.push_back(v);
        }
    List list(rt);
    begin_glow(list, true);
    world_matrix(list, view, 32768.0f, {});
    arena.draw(rt, list, out);
    // Two sheets that sway, the upper one half a cell across the lower.
    const std::uint32_t s = (state.frame >> 1) & 511u;
    const float sway = static_cast<float>(s < 256 ? s : 511 - s) * (120.0f / 255.0f) - 60.0f;
    world_matrix(list, view, 32768.0f, {sway, 0.0f, -sway});
    arena.draw(rt, list, mist);
    world_matrix(list, view, 32768.0f, {sway + kMistCell / 2, 46.0f, kMistCell / 2 - sway});
    arena.draw(rt, list, mist);
    end_glow(list);
}

// --- Hooks ---

// The Village <-> House doors keep the loaded pack by day. By night each stage loads its own, graded as itself.
void set_doors(Runtime &rt) {
    if (!rt.overlay_active("_ovl_lobby_task")) return;
    auto &mem = rt.memory();
    const bool keep = !state.graded && !state.night;
    for (const auto &[flags, to] : {std::pair{*region::mh_night_house_door, night::kHouse}, std::pair{*region::mh_night_village_door, night::kPokke}}) {
        if (mem.load16(flags - 2) != to) continue;
        const std::uint8_t now = mem.load8(flags), then = keep ? now | kDoorKeepsPack : now & ~kDoorKeepsPack;
        if (now != then) mem.store8(flags, then);
    }
}

void begin_frame(Runtime &rt) {
    const auto &mem = rt.memory();
    ++state.frame;
    state.pending = 0;
    state.stage = 0;
    arena.next_frame();
    if (rt.overlay_active("_ovl_game_task")) {
        state.quest_seen = true;
        return;
    }
    if (state.mode != wanted.load()) roll();
    set_doors(rt);
    const std::uint32_t sys = mem.load32(*region::mh_game_sys), manager = mem.load32(*region::mh_player_manager);
    if (!mem.contains(sys, kPlayerSlot + 1) || !mem.contains(manager, kPlayers + kPlayerSlots * 4)) return;
    const std::uint32_t slot = mem.load8(sys + kPlayerSlot);
    const std::uint32_t player = slot < kPlayerSlots ? mem.load32(manager + kPlayers + slot * 4) : 0;
    if (!mem.contains(player, kPlayerStage + 2)) return;
    const std::uint16_t stage = mem.load16(player + kPlayerStage);
    if (state.graded) {
        state.stage = stage;
        for (std::uint32_t c = 0; c < 3; ++c) state.hunter[c] = std::bit_cast<float>(mem.load32(player + kPlayerPosition + c * 4));
        if (stage != night::kFarm) state.fly_ground_set = false;
        else { // eased, so a step does not lift all the flies at once
            state.fly_ground += (state.hunter[1] - state.fly_ground) * (state.fly_ground_set ? 0.03f : 1.0f);
            state.fly_ground_set = true;
        }
    }
}

void on_pack(Runtime &rt, Context &ctx) { // a1 the pack, a2 whether it has just been loaded
    roll_if_owed(rt);
    if (ctx.gpr[5] == 0 || ctx.gpr[6] == 0) return;
    auto &mem = rt.memory();
    state.graded = false;
    ground.floor = 1;
    const std::uint32_t sys = mem.load32(*region::mh_game_sys);
    if (state.night && mem.contains(sys, kStageBeingEntered + 2)) {
        const std::uint8_t *head = mem.raw_pointer(ctx.gpr[5], night::kPackHead);
        const std::size_t size = head ? night::pack_size({head, night::kPackHead}) : 0;
        std::uint8_t *pack = size ? mem.raw_pointer(ctx.gpr[5], size) : nullptr;
        if (pack) state.graded = night::grade_pack({pack, size}, mem.load16(sys + kStageBeingEntered));
    }
    set_doors(rt);
}

void on_layer(Runtime &rt, Context &ctx) { // s5 the layer about to be drawn
    if (ctx.gpr[21] == 0) begin_frame(rt);
    if (ctx.gpr[21] != kSolidLayer || (state.stage != night::kPokke && state.stage != night::kFarm)) return;
    // Light 3, which the game never uses, is on through the characters' layer.
    const auto view = camera_view(rt);
    if (!view) return;
    List list(rt);
    if (state.stage == night::kFarm) put_light(list, 3, brightest_fly(*view, view->place({state.hunter[0], state.hunter[1] + 90.0f, state.hunter[2]})), kFlyFade);
    else put_light(list, 3, nearest_fires(*view, view->place(state.hunter))[2], kFireFade);
    list.add(command(0x1B, 1u));
}

// A character's lights go in before its world matrix does: once the matrix is there, they become the ones nearest it.
void place_lights(Runtime &rt, const View &view) {
    const std::uint32_t at = state.pending;
    state.pending = 0;
    if (at == 0) return;
    auto &mem = rt.memory();
    const std::uint32_t end = mem.load32(*region::mh_night_ge_list);
    if (end <= at || end - at > 0x10000) return; // another list
    const bool farm = state.stage == night::kFarm;
    const std::uint32_t first = at + (farm ? 1u : 3u) * kLightWords * 4;
    for (std::uint32_t p = first; p < first + 16 * 4 && p + 13 * 4 <= end; p += 4) {
        if (mem.load32(p) >> 24 != 0x3A) continue;
        Vec place;
        for (std::uint32_t c = 0; c < 3; ++c) {
            const std::uint32_t word = mem.load32(p + (10 + c) * 4);
            if (word >> 24 != 0x3B) return;
            place[c] = std::bit_cast<float>(word << 8);
        }
        mem.store32(*region::mh_night_ge_list, at); // written over the first ones
        {
            List list(rt);
            if (farm) put_light(list, 3, brightest_fly(view, place), kFlyFade);
            else {
                const Three three = nearest_fires(view, place);
                put_light(list, 0, three[0], kFireFade);
                put_light(list, 1, three[1], kFireFade);
                put_light(list, 3, three[2], kFireFade);
            }
        }
        mem.store32(*region::mh_night_ge_list, end);
        return;
    }
}

void on_lights(Runtime &rt, bool before_character) { // the game has written lights 0 to 2
    if (state.stage != night::kPokke && state.stage != night::kHouse && state.stage != night::kFarm) return;
    const auto view = camera_view(rt);
    if (!view) return;
    place_lights(rt, *view);
    List list(rt);
    const std::uint32_t at = list.at();
    if (state.stage == night::kFarm) { // the moon keeps 0 to 2
        put_light(list, 3, brightest_fly(*view, view->place({state.hunter[0], state.hunter[1] + 90.0f, state.hunter[2]})), kFlyFade);
    } else {
        const Three three = nearest_fires(*view, view->place(state.hunter));
        put_light(list, 0, three[0], kFireFade);
        put_light(list, 1, three[1], kFireFade);
        put_light(list, 3, three[2], kFireFade);
    }
    if (before_character) state.pending = at;
}
void on_lights_a(Runtime &rt, Context &) { on_lights(rt, true); }
void on_lights_b(Runtime &rt, Context &) { on_lights(rt, false); }

void on_bucket(Runtime &rt, Context &ctx) { // s5 the layer, s4 its bucket, just drawn
    if (state.stage == 0) return;
    const bool sky = ctx.gpr[21] == kSkyLayer && ctx.gpr[20] == 0 && (state.stage == night::kPokke || state.stage == night::kHouse);
    const bool solid = ctx.gpr[21] == kSolidLayer && ctx.gpr[20] == kSolidBuckets - 1 && (state.stage == night::kPokke || state.stage == night::kFarm);
    if (!sky && !solid) return;
    const auto view = camera_view(rt);
    if (!view) return;
    if (sky) {
        draw_sky(rt, *view);
        return;
    }
    place_lights(rt, *view);
    {
        List list(rt);
        list.add(command(0x1B, 0u));
    }
    if (state.stage == night::kFarm) draw_fireflies(rt, *view);
    else draw_village_glows(rt, *view);
}

void on_bed(Runtime &rt, Context &ctx) { // v0: 1 once the hunter has slept and gets up
    if (ctx.gpr[2] != 1) return;
    roll();
    set_doors(rt);
}

void on_school_buffer(Runtime &, Context &ctx) { state.school = ctx.gpr[2]; }
void on_school_ready(Runtime &rt, Context &) {
    const std::uint32_t at = state.school;
    state.school = 0;
    if (at == 0) return;
    roll_if_owed(rt);
    if (!state.night) return;
    // As much of it as its own table says, at most.
    const auto &mem = rt.memory();
    std::uint32_t size = 16;
    for (int i = 0; i < 5; ++i) {
        const std::uint32_t total = mem.contains(at + size, 4) ? mem.load32(at + size) : 0;
        if (total < 32 || total > 0x20000) return;
        size += total;
    }
    if (std::uint8_t *file = rt.memory().raw_pointer(at, size)) (void)night::grade_school({file, size});
}

// A 44.1 kHz 16-bit stereo WAV's samples, without the silence at its ends (it loops); null for anything else.
std::shared_ptr<const std::vector<std::int16_t>> read_wav(const std::filesystem::path &path) {
    std::ifstream in(path, std::ios::binary);
    if (!in) return nullptr;
    const std::vector<char> raw((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    const auto number = [&](std::size_t at, std::size_t bytes) {
        std::uint32_t v = 0;
        for (std::size_t k = 0; k < bytes && at + k < raw.size(); ++k) v |= std::uint32_t{static_cast<std::uint8_t>(raw[at + k])} << (8 * k);
        return v;
    };
    const auto wrong = [&]() -> std::shared_ptr<const std::vector<std::int16_t>> {
        std::fprintf(stderr, "[night] %s is not a 44.1 kHz 16-bit stereo WAV: the village keeps its music\n", path.string().c_str());
        return nullptr;
    };
    if (raw.size() < 44 || number(0, 4) != 0x46464952u || number(8, 4) != 0x45564157u) return wrong(); // RIFF, WAVE
    bool format = false;
    for (std::size_t at = 12; at + 8 <= raw.size();) {
        const std::uint32_t id = number(at, 4), size = number(at + 4, 4);
        at += 8;
        if (id == 0x20746D66u) { // "fmt "
            const std::uint32_t tag = number(at, 2);
            format = (tag == 1 || tag == 0xFFFE) && number(at + 2, 2) == 2 && number(at + 4, 4) == 44100 && number(at + 14, 2) == 16;
        } else if (id == 0x61746164u) { // "data"
            if (!format) return wrong();
            const std::size_t samples = std::min<std::size_t>(size, raw.size() - at) / 4;
            const auto quiet = [&](std::size_t i) {
                return std::abs(static_cast<std::int16_t>(number(at + i * 4, 2))) < 32 && std::abs(static_cast<std::int16_t>(number(at + i * 4 + 2, 2))) < 32;
            };
            std::size_t first = 0, last = samples;
            while (first < last && quiet(first)) ++first;
            while (last > first && quiet(last - 1)) --last;
            if (last - first < 44100) return wrong();
            auto out = std::make_shared<std::vector<std::int16_t>>();
            out->reserve((last - first) * 2);
            for (std::size_t i = first * 2; i < last * 2; ++i) out->push_back(static_cast<std::int16_t>(number(at + i * 2, 2)));
            return out;
        }
        at += size + (size & 1u);
    }
    return wrong();
}

} // namespace

bool pokke_night_mapped() {
    return region::mh_game_sys && region::mh_player_manager && region::mh_night_ge_list && region::mh_night_renderer &&
           region::mh_night_collision && region::mh_night_house_door && region::mh_night_village_door;
}

void set_pokke_night(PokkeNight mode) { wanted = mode; }

void attach_pokke_night(Runtime &rt, const std::filesystem::path &music_file, PokkeNight mode) {
    if (!pokke_night_mapped()) return;
    const auto block = rt.allocate_kernel_block("night glows", Arena::kBytes);
    if (!block) {
        std::fprintf(stderr, "[night] no memory for the glows: the village stays by day\n");
        return;
    }
    arena.give(*block);
    wanted = mode;
    roll();
    music = read_wav(music_file);
    if (music) {
        rt.set_track_replacement([](Runtime &runtime, std::uint32_t data, std::uint32_t) -> Runtime::OtherTrack {
            if (runtime.memory().load32(data + 4) != kVillageTrackRiff) return {};
            return {music, [] { return state.graded; }};
        });
    }
    rt.register_hook("mh_night_pack", &on_pack);
    rt.register_hook("mh_night_layer", &on_layer);
    rt.register_hook("mh_night_bucket", &on_bucket);
    rt.register_hook("mh_night_lights_a", &on_lights_a);
    rt.register_hook("mh_night_lights_b", &on_lights_b);
    rt.register_hook("mh_night_bed", &on_bed);
    rt.register_hook("mh_night_school_buffer", &on_school_buffer);
    rt.register_hook("mh_night_school_ready", &on_school_ready);
}

} // namespace mhf::mhfu
