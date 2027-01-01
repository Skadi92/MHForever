#include "ranch_animals.hpp"

#include "mhfu_region_data.hpp" // generated from this release's regions/<disc>/symbols.toml [data]
#include "ranch_animals_herd.hpp"
#include "ranch_animals_pack.hpp"
#include "ranch_animals_place.hpp"

#include "mhf/psp/abi.hpp"
#include "mhf/psp/game_files.hpp"
#include "mhf/psp/runtime.hpp"

#include <algorithm>
#include <array>
#include <bit>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <future>
#include <iterator>
#include <map>
#include <memory>
#include <optional>
#include <string>
#include <vector>

namespace mhf::mhfu {
namespace {

namespace region = psp::generated::mhfu_region_data;
using psp::Context;
using psp::Runtime;

constexpr bool kMapped = region::mh_object_ctor && region::mh_object_init && region::mh_object_model && region::mh_object_textures && region::mh_object_skeleton &&
                         region::mh_object_motion && region::mh_object_blend && region::mh_object_step && region::mh_object_pose && region::mh_draw_queue &&
                         region::mh_lights_place && region::mh_lights_set && region::mh_world_matrix && region::mh_draw_manager && region::mh_light_manager && region::mh_ranch_stage &&
                         region::mh_ge_cursor && region::mh_monster_packs && region::mh_game_sys && region::mh_player_manager;

// The game's drawn object, and a joint of its skeleton.
constexpr std::uint32_t kObjectBytes = 0x500, kJointBytes = 0x250;
constexpr std::uint32_t kMatrix = 0x10, kMaterials = 0x58, kSize = 0x60, kSkeleton = 0x80, kMotions = 0x1AC, kTurn = 0x1F4, kPosition = 0x200, kScale = 0x220;
constexpr std::uint32_t kMeshRecord = 8, kMaterialRecord = 16, kTextureRecord = 32;
constexpr std::uint32_t kLayer = 5; // with the hunter and the village's people, drawn from far to near after the scenery
constexpr std::uint32_t kLocalPlayer = 0x28, kPlayers = 0x0C;

// Our round shadow: one picture, and for each animal a matrix and the four corners of a square (u v x y z).
constexpr std::uint32_t kShadowSide = 32, kShadowPicture = kShadowSide * kShadowSide * 4, kShadowMatrix = 64, kCorner = 20, kShadowBytes = 192;
constexpr float kShadowLift = 3.0f;       // over the ground
constexpr float kShadowFades = 420.0f;    // under something that flies: this high, no shadow left

// What the thread that reads the game's files hands over.
struct Loaded {
    std::map<std::string, ranch::MonsterPack> packs;
    std::unique_ptr<ranch::Herd> herd;
    std::string missing;
};
struct Body {
    std::uint32_t object = 0, shadow = 0; // addresses
    int slot = -1;
};
struct State {
    std::vector<ranch::Pen> pens;
    std::optional<ranch::Ground> ground;
    std::future<Loaded> loading;
    std::unique_ptr<ranch::Herd> herd;
    std::map<std::string, ranch::MonsterPack> packs; // `bytes` emptied once in the game's memory
    std::map<std::string, std::uint32_t> models;     // where each pack is there, its texture records right after it
    std::uint32_t block = 0, picture = 0;
    std::vector<Body> bodies;
    bool here = false;    // the ranch is the stage in memory
    bool settled = false; // and the animals have their places for this visit
    bool off = false;     // nothing to show, and the log has said why
    std::uint32_t visits = 0;
};
State state;

std::uint32_t align(std::uint32_t v) { return (v + 63u) & ~63u; }

struct Call {
    Runtime &rt;
    const Context &ctx;
    std::uint32_t operator()(std::uint32_t function, std::initializer_list<std::uint32_t> args, std::initializer_list<float> floats = {}) const {
        Context c = ctx;
        c.set_gpr(29, (ctx.gpr[29] - 0x200u) & ~0xFu);
        std::size_t k = 4;
        for (const std::uint32_t a : args) c.gpr[k++] = a;
        k = 12;
        for (const float f : floats) c.fpr[k++] = f;
        rt.call(c, function);
        return c.gpr[2];
    }
};

void store(psprecomp::GuestMemory &m, std::uint32_t at, float v) { m.store32(at, std::bit_cast<std::uint32_t>(v)); }
float load(const psprecomp::GuestMemory &m, std::uint32_t at) { return std::bit_cast<float>(m.load32(at)); }

// Reads the models and works the pens out, away from the game's thread: the visit does not wait for it.
Loaded read_everything(const psp::RuntimeOptions &options, std::vector<ranch::Pen> pens, ranch::Ground ground) {
    Loaded out;
    std::vector<const ranch::Species *> kinds;
    for (const ranch::Pen &pen : pens) {
        const ranch::Species *kind = pen.count > 0 ? ranch::species(pen.animal) : nullptr;
        if (kind != nullptr && std::find(kinds.begin(), kinds.end(), kind) == kinds.end()) kinds.push_back(kind);
    }
    std::vector<std::uint32_t> numbers;
    for (const ranch::Species *kind : kinds) numbers.push_back(region::mh_monster_packs.value_or(0) + static_cast<std::uint32_t>(kind->monster));
    const auto files = psp::read_game_files(options, numbers);
    ranch::Herd::Lengths lengths;
    for (std::size_t i = 0; i < kinds.size(); ++i) {
        const std::string name(kinds[i]->name);
        auto pack = ranch::read_monster_pack(files[i], kinds[i]->motions());
        if (!pack) {
            out.missing += " " + name;
            continue;
        }
        lengths[kinds[i]->name] = pack->frames;
        out.packs.emplace(name, std::move(*pack));
    }
    for (ranch::Pen &pen : pens) {
        if (!out.packs.contains(pen.animal)) pen.count = 0;
    }
    out.herd = std::make_unique<ranch::Herd>(std::move(pens), std::move(ground), std::move(lengths));
    return out;
}

std::uint32_t body_bytes(const ranch::MonsterPack &pack) {
    return align(kObjectBytes + pack.joints * kJointBytes + pack.meshes * kMeshRecord + pack.materials * kMaterialRecord);
}

// One block for everything, taken at the first visit and kept: the same animals, models and memory serve every other.
bool take_memory(Runtime &rt) {
    std::uint32_t most = 0;
    for (const ranch::Pen &pen : state.pens) {
        if (const auto pack = state.packs.find(pen.animal); pack != state.packs.end()) most += static_cast<std::uint32_t>(pen.count) * body_bytes(pack->second);
    }
    std::uint32_t total = 64 + kShadowPicture + ranch::kMostAnimals * kShadowBytes + most;
    for (const auto &[name, pack] : state.packs) total += align(pack.size) + align(pack.pictures * kTextureRecord);
    const auto block = rt.allocate_kernel_block("ranch animals", total);
    if (!block) {
        std::fprintf(stderr, "[ranch] no animals: %u bytes of memory are not there\n", total);
        return false;
    }
    auto &m = rt.memory();
    std::uint32_t at = align(*block);
    state.picture = at;
    for (std::uint32_t v = 0; v < kShadowSide; ++v) {
        for (std::uint32_t u = 0; u < kShadowSide; ++u) {
            const float middle = (kShadowSide - 1) / 2.0f, away = std::hypot(static_cast<float>(u) - middle, static_cast<float>(v) - middle) / middle;
            const float dark = std::clamp(1.35f * (1.0f - away), 0.0f, 1.0f);
            m.store32(at + (v * kShadowSide + u) * 4, static_cast<std::uint32_t>(205.0f * dark * dark * (3.0f - 2.0f * dark)) << 24 | 0xFFFFFFu);
        }
    }
    at += kShadowPicture + ranch::kMostAnimals * kShadowBytes;
    for (auto &[name, pack] : state.packs) {
        state.models[name] = at;
        m.copy_in(at, pack.bytes);
        at += align(pack.size) + align(pack.pictures * kTextureRecord);
        pack.bytes = {};
    }
    state.block = at; // the bodies
    std::fprintf(stderr, "[ranch] animals: %zu species, %u bytes\n", state.packs.size(), total);
    return true;
}

// Each animal becomes an object of the game's, new at every visit.
void make_bodies(Runtime &rt, const Context &ctx) {
    if constexpr (kMapped) {
        auto &m = rt.memory();
        const Call call{rt, ctx};
        state.bodies.clear();
        std::uint32_t at = state.block;
        for (std::size_t i = 0; i < state.herd->size(); ++i) {
            const ranch::Species &kind = state.herd->species_of(i);
            const std::string name(kind.name);
            const ranch::MonsterPack &pack = state.packs.at(name);
            const std::uint32_t model = state.models.at(name), object = at, joints = object + kObjectBytes, records = joints + pack.joints * kJointBytes;
            at += body_bytes(pack);
            for (std::uint32_t b = object; b < at; b += 4) m.store32(b, 0);
            call(*region::mh_object_ctor, {object});
            call(*region::mh_object_init, {object});
            call(*region::mh_object_model, {object, records, model + pack.model, model + pack.mesh});
            call(*region::mh_object_skeleton, {object + kSkeleton, joints, model + pack.skeleton, 0}, {load(m, object + kSize), load(m, object + kSize + 4), load(m, object + kSize + 8)});
            call(*region::mh_object_textures, {object, model + align(pack.size), model + pack.textures});
            m.store32(object + kMotions, model + pack.motions);
            for (const int material : kind.hidden[state.herd->number_in_pen(i) % 2]) { // no alpha: nothing of it passes the alpha test
                if (static_cast<std::uint32_t>(material) < pack.materials) m.store8(m.load32(object + kMaterials) + static_cast<std::uint32_t>(material) * kMaterialRecord + 3, 0);
            }
            for (std::uint32_t k = 0; k < 3; ++k) store(m, object + kScale + k * 4, kind.scale);
            Body body;
            body.object = object;
            body.shadow = state.picture + kShadowPicture + static_cast<std::uint32_t>(i) * kShadowBytes;
            constexpr float kSquare[4][2] = {{-1, -1}, {1, -1}, {-1, 1}, {1, 1}};
            for (std::uint32_t k = 0; k < 4; ++k) {
                const std::uint32_t corner = body.shadow + kShadowMatrix + k * kCorner;
                const float values[5] = {(kSquare[k][0] + 1) / 2, (kSquare[k][1] + 1) / 2, kSquare[k][0], 0, kSquare[k][1]};
                for (std::uint32_t n = 0; n < 5; ++n) store(m, corner + n * 4, values[n]);
            }
            state.bodies.push_back(body);
        }
    }
}

// The three axes of something lying on the ground there, the way it faces.
struct Axes {
    std::array<float, 3> side, up, ahead;
};
Axes axes_of(const ranch::Placement &p) {
    const float sy = std::sin(p.yaw), cy = std::cos(p.yaw), sp = std::sin(p.pitch), cp = std::cos(p.pitch), sr = std::sin(p.roll), cr = std::cos(p.roll);
    const std::array<float, 3> ahead{sy * cp, sp, cy * cp}, level{cy, 0, -sy}, over{-sy * sp, cp, -cy * sp};
    Axes a{{}, {}, ahead};
    for (std::size_t k = 0; k < 3; ++k) a.side[k] = level[k] * cr + over[k] * sr, a.up[k] = over[k] * cr - level[k] * sr;
    return a;
}
void store_matrix(psprecomp::GuestMemory &m, std::uint32_t at, const Axes &a, float side, float up, float ahead, float x, float y, float z) {
    const float v[16] = {a.side[0] * side,   a.side[1] * side,   a.side[2] * side,   0, a.up[0] * up, a.up[1] * up, a.up[2] * up, 0,
                         a.ahead[0] * ahead, a.ahead[1] * ahead, a.ahead[2] * ahead, 0, x,            y,            z,            1};
    for (std::uint32_t k = 0; k < 16; ++k) store(m, at + k * 4, v[k]);
}

void place(psprecomp::GuestMemory &m, const Body &body, const ranch::Species &kind, const ranch::Placement &p) {
    const Axes axes = axes_of(p);
    store_matrix(m, body.object + kMatrix, axes, kind.scale, kind.scale, kind.scale, p.x, p.y, p.z);
    store(m, body.object + kPosition, p.x), store(m, body.object + kPosition + 4, p.y), store(m, body.object + kPosition + 8, p.z);
    m.store32(body.object + kTurn, static_cast<std::uint32_t>(static_cast<std::int32_t>(p.yaw * 65536.0f / 6.2831853f)));
    const float fades = std::clamp(1.0f - (p.y - p.ground) / kShadowFades, 0.0f, 1.0f);
    store_matrix(m, body.shadow, axes, kind.shadow_wide * fades, 1, kind.shadow_long * fades, p.x, p.ground + kShadowLift, p.z);
}

// The models have been read, or not yet.
bool ready(Runtime &rt) {
    if (state.off) return false;
    if (state.herd) return true;
    if (!state.loading.valid() || state.loading.wait_for(std::chrono::seconds(0)) != std::future_status::ready) return false;
    Loaded loaded = state.loading.get();
    if (!loaded.missing.empty()) std::fprintf(stderr, "[ranch] no model in this game for:%s\n", loaded.missing.c_str());
    state.packs = std::move(loaded.packs);
    state.off = state.packs.empty() || !take_memory(rt);
    if (state.off) state.packs.clear();
    else state.herd = std::move(loaded.herd);
    return !state.off;
}

// Once an update, when everything in the scene has moved and before it is drawn.
void on_frame(Runtime &rt, Context &ctx) {
    if constexpr (kMapped) {
        auto &m = rt.memory();
        if (!state.here || !rt.overlay_active("_ovl_lobby_task")) return;
        // On the way out the town still draws for a while, in the dark, with the stage gone: no floor, and no lights, which
        // the game's functions read from the stage.
        const std::uint32_t stages = m.load32(*region::mh_ranch_stage);
        if (!m.contains(stages, 4) || m.load32(stages) == 0 || !ready(rt)) return;
        const Call call{rt, ctx};
        ranch::Herd &herd = *state.herd;
        if (!state.settled) {
            herd.gather(static_cast<std::uint32_t>(rt.now_us()) + ++state.visits);
            make_bodies(rt, ctx);
            state.settled = true;
        }
        const std::uint32_t sys = m.load32(*region::mh_game_sys), players = m.load32(*region::mh_player_manager);
        if (!m.contains(sys, kLocalPlayer + 1) || !m.contains(players, 0x40)) return;
        const std::uint32_t player = m.load32(players + kPlayers + m.load8(sys + kLocalPlayer) % 4u * 4u);
        ranch::Spot hunter{1e6f, 1e6f};
        if (m.contains(player, kPosition + 12)) hunter = {load(m, player + kPosition), load(m, player + kPosition + 8)};
        herd.tick(hunter);
        const std::uint32_t queue = m.load32(*region::mh_draw_manager);
        for (std::size_t i = 0; i < state.bodies.size(); ++i) {
            Body &body = state.bodies[i];
            const ranch::Species &kind = herd.species_of(i);
            const auto motion = herd.motion(i);
            if (motion.slot != body.slot) {
                const bool first = body.slot < 0;
                body.slot = motion.slot;
                const auto slot = static_cast<std::uint32_t>(motion.slot);
                if (first) call(*region::mh_object_motion, {body.object, slot, 0, 0xFFFFFFFFu});
                else call(*region::mh_object_blend, {body.object, slot, 0, 0xFFFFFFFFu}, {motion.blend});
            }
            const ranch::Placement before = herd.placement(i);
            place(m, body, kind, before);
            call(*region::mh_object_step, {body.object});
            const float x = load(m, body.object + kPosition) - before.x, z = load(m, body.object + kPosition + 8) - before.z;
            const float s = std::sin(before.yaw), c = std::cos(before.yaw);
            herd.moved(i, x * c - z * s, x * s + z * c);
            place(m, body, kind, herd.placement(i));
            call(*region::mh_object_pose, {body.object + kSkeleton, body.object + kMatrix, 0, 0}, {1, 1, 1});
            call(*region::mh_draw_queue, {queue, kLayer, body.object, 0});
        }
    }
}

// An object of the scene is about to be drawn (s3). Before one of ours: its shadow on the ground, then the light where it
// stands, which the game sets for its own in a function monsters have and a plain object lacks.
void on_draw(Runtime &rt, Context &ctx) {
    if constexpr (kMapped) {
        if (!state.here || !state.settled) return;
        const std::uint32_t object = ctx.gpr[19];
        const auto body = std::find_if(state.bodies.begin(), state.bodies.end(), [&](const Body &b) { return b.object == object; });
        if (body == state.bodies.end()) return;
        auto &m = rt.memory();
        const Call call{rt, ctx};
        const auto write = [&](std::initializer_list<std::uint32_t> words) {
            std::uint32_t at = m.load32(*region::mh_ge_cursor);
            for (const std::uint32_t w : words) m.store32(at, w), at += 4;
            m.store32(*region::mh_ge_cursor, at);
        };
        call(*region::mh_world_matrix, {0, body->shadow});
        const std::uint32_t corners = body->shadow + kShadowMatrix;
        // As the game draws the hunter's: no lighting, fog, blended, its alpha test and grey, no depth written. MHForever's
        // projected shadows know the round shadows by these, and leave them out.
        write({0x17000000u, 0x1F000001u, 0x21000001u, 0xDF000032u, 0xDBFF0006u, 0xE7000001u, 0x27000000u, 0x53000003u, 0x55191919u, 0x580000FFu,
               0x1E000001u, 0x483F8000u, 0x493F8000u, 0x4A000000u, 0x4B000000u, 0xC2000000u, 0xC3000003u, 0xA0000000u | (state.picture & 0xFFFFFFu),
               0xA8000000u | (state.picture >> 24 & 0xFu) << 16 | kShadowSide, 0xB8000505u, 0xCB000000u, 0x13000000u, 0x10000000u | (corners >> 24 & 0xFu) << 16,
               0x12000183u, 0x01000000u | (corners & 0xFFFFFFu), 0x9B000000u, 0x04040004u, 0xE7000000u});
        const std::uint32_t lights = m.load32(*region::mh_light_manager);
        call(*region::mh_lights_place, {lights, object});
        call(*region::mh_lights_set, {lights, object});
        write({0x21000000u, 0xDBFFC007u});
    }
}

} // namespace

void attach_ranch_animals(Runtime &rt, const std::filesystem::path &file, std::span<const std::uint8_t> pack) {
    const auto off = [&](const std::string &why) { std::fprintf(stderr, "[ranch] no animals: %s: %s\n", file.string().c_str(), why.c_str()); };
    if (!kMapped) return off("not mapped for this release");
    std::ifstream in(file, std::ios::binary);
    if (!in) return off("cannot be read");
    const std::string text((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    std::string problem;
    auto pens = ranch::read_pens(text, problem);
    if (!pens) return off(problem);
    for (const ranch::Pen &pen : *pens) {
        if (pen.count > 0 && ranch::species(pen.animal) == nullptr) return off("no such animal: " + pen.animal);
    }
    state.ground = ranch::Ground::from_pack(pack);
    if (!state.ground) return off("the ranch's pack has no floor");
    state.pens = std::move(*pens);
    rt.register_hook("mh_animals_frame", &on_frame);
    rt.register_hook("mh_animals_draw", &on_draw);
}

void ranch_animals_arrive(Runtime &rt) {
    state.here = true;
    state.settled = false;
    if (state.off || state.herd || state.loading.valid() || !state.ground) return;
    state.loading = std::async(std::launch::async, &read_everything, rt.options(), state.pens, *state.ground);
}

void ranch_animals_leave() { state.here = false; }

} // namespace mhf::mhfu
