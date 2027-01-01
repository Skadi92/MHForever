// The ranch's animals: the pens file, the ground, a monster's pack cut down, and hours of their life in the real pens
// (host/ranch_animals_*.cpp). Everything the game would bring is made up here.

#include "ranch_animals_herd.hpp"
#include "ranch_animals_pack.hpp"
#include "ranch_animals_place.hpp"
#include "check.hpp"

#include <algorithm>
#include <bit>
#include <cmath>
#include <cstring>
#include <fstream>
#include <iterator>
#include <set>

namespace ranch = mhf::mhfu::ranch;

namespace {

using Bytes = std::vector<std::uint8_t>;
void add32(Bytes &b, std::uint32_t v) {
    for (int k = 0; k < 4; ++k) b.push_back(static_cast<std::uint8_t>(v >> (8 * k)));
}
void put32(Bytes &b, std::size_t at, std::uint32_t v) {
    for (std::size_t k = 0; k < 4; ++k) b[at + k] = static_cast<std::uint8_t>(v >> (8 * k));
}
Bytes package(const std::vector<Bytes> &files) {
    Bytes out;
    add32(out, static_cast<std::uint32_t>(files.size()));
    std::uint32_t at = 64;
    for (const Bytes &f : files) add32(out, at), add32(out, static_cast<std::uint32_t>(f.size())), at += static_cast<std::uint32_t>(f.size() + 15) & ~15u;
    out.resize(64);
    for (const Bytes &f : files) out.insert(out.end(), f.begin(), f.end()), out.resize((out.size() + 15) & ~std::size_t{15});
    return out;
}

struct V {
    float x, y, z;
};
void triangle(Bytes &b, V p, V q, V r) {
    const V u{q.x - p.x, q.y - p.y, q.z - p.z}, v{r.x - p.x, r.y - p.y, r.z - p.z};
    V n{u.y * v.z - u.z * v.y, u.z * v.x - u.x * v.z, u.x * v.y - u.y * v.x};
    const float l = std::sqrt(n.x * n.x + n.y * n.y + n.z * n.z);
    n = {n.x / l, n.y / l, n.z / l};
    add32(b, 0);
    for (const float f : {p.x, p.y, p.z, q.x, q.y, q.z, r.x, r.y, r.z, n.x, n.y, n.z, -(n.x * p.x + n.y * p.y + n.z * p.z)}) add32(b, std::bit_cast<std::uint32_t>(f));
}
void quad(Bytes &b, V a, V c, V d, V e) { triangle(b, a, c, d), triangle(b, a, d, e); } // counter-clockwise from above
// A stage pack with only what is read: a floor of these triangles.
Bytes stage(const Bytes &triangles) {
    Bytes hits{'H', 'I', 'T', 'S'};
    hits.resize(0x40);
    put32(hits, 4, static_cast<std::uint32_t>(0x40 + triangles.size()));
    put32(hits, 0x24, 0x40 - 8);
    hits.insert(hits.end(), triangles.begin(), triangles.end());
    const Bytes none(16);
    return package({none, none, none, none, none, package({none, hits})});
}
void flat(Bytes &b, float x0, float z0, float x1, float z1, float y) { quad(b, {x0, y, z0}, {x0, y, z1}, {x1, y, z1}, {x1, y, z0}); }

void test_file() {
    std::string why;
    const auto pens = ranch::read_pens("# ours\npen a\nanimals kelbi 2 # two\ninside 0 0 10.5 0 -3 12\nsolid 1 1 2 2 3 1\ngate 5 5\nfood 1 2\nfood 3 4\r\nwater -25\npen b\nair 6 300\nclimb 1 2\n", why);
    MHF_CHECK(pens && pens->size() == 2);
    if (pens) {
        const ranch::Pen &a = pens->front();
        MHF_CHECK(a.name == "a" && a.animal == "kelbi" && a.count == 2 && a.inside.size() == 3 && a.inside[1].x == 10.5f && a.inside[2].x == -3.0f);
        MHF_CHECK(a.solid.size() == 1 && a.gate && a.food.size() == 2 && a.water == -25.0f && !a.wallow);
        MHF_CHECK(pens->back().high == 300 && pens->back().climb);
    }
    for (const char *bad : {"animals kelbi 2\n", "pen a\nanimals kelbi\n", "pen a\nanimals kelbi 1.5\n", "pen a\nanimals kelbi 2\n", "pen a\ninside 0 0 1 1\n", "pen a\ninside 0 0 1 0 1 nan\n",
                            "pen a\ninside 0 0 1 0 1 1 5\n", "pen a\nfence 1 2\n", "pen a\nanimals kelbi 17\ninside 0 0 1 0 1 1\n", "pen a\ngate 1\n", "pen a\nwater 99999999\n", "pen\n", "pen a\nair 9 3\n"}) {
        why.clear();
        MHF_CHECK(!ranch::read_pens(bad, why) && !why.empty());
    }
    MHF_CHECK(ranch::read_pens("", why) && ranch::read_pens("", why)->empty());
}

void test_ground() {
    Bytes t;
    flat(t, 1000, 1000, 2000, 2000, 10);
    quad(t, {2000, 10, 1000}, {2000, 10, 2000}, {2400, 110, 2000}, {2400, 110, 1000}); // a ramp of 1 in 4
    flat(t, 2400, 1000, 3000, 2000, 110);
    flat(t, 1200, 1200, 1400, 1400, 50); // a slab over the floor
    triangle(t, {1000, 0, 1000}, {2000, 0, 1000}, {2000, 0, 2000}); // upside down
    const Bytes pack = stage(t);
    const auto ground = ranch::Ground::from_pack(pack);
    MHF_CHECK(ground.has_value());
    if (!ground) return;
    const auto near = [](std::optional<ranch::Ground::Point> p, float y) { return p && std::fabs(p->y - y) < 0.01f; };
    MHF_CHECK(near(ground->at(1500, 1700), 10) && near(ground->at(1300, 1300), 50) && near(ground->at(2100, 1500), 35) && near(ground->at(2600, 1010), 110));
    MHF_CHECK(std::fabs(ground->at(2100, 1500)->slope - 0.25f) < 0.001f);
    MHF_CHECK(!ground->at(500, 500) && !ground->at(-1e6f, 1e6f));
    for (std::size_t size = 0; size < pack.size(); size += 5) (void)ranch::Ground::from_pack({pack.data(), size}); // cut short: no crash
    MHF_CHECK(!ranch::Ground::from_pack({}));

    ranch::Pen pen;
    pen.inside = {{1100, 1100}, {2900, 1100}, {2900, 1900}, {1100, 1900}};
    pen.solid = {{{1500, 1400}, {1600, 1400}, {1600, 1500}, {1500, 1500}}};
    pen.gate = ranch::Spot{2000, 1100};
    const ranch::Yard yard(pen, *ground);
    MHF_CHECK(std::fabs(yard.room(1300, 1700) - 200) < 15 && std::fabs(yard.room(1450, 1450) - 50) < 15 && yard.room(1550, 1450) < 0);
    MHF_CHECK(yard.room(2000, 1200) < 0 && yard.room(1000, 1500) < 0 && yard.room(9000, 9000) < 0);
    pen.water = 50.0f; // over the lower floor
    MHF_CHECK(ranch::Yard(pen, *ground).room(1500, 1700) < 0 && ranch::Yard(pen, *ground).room(2700, 1500) > 50);
}

// A motion of one joint with a channel whose last key is at `frames`.
Bytes motion(int frames) {
    Bytes b;
    for (const std::uint32_t w : {0x80000002u, 1u, 0x14u + 12 + 12 + 16, 1u, 0u, 0x80000008u, 1u, 12u + 12 + 16, 0x80120008u, 2u, 28u}) add32(b, w);
    add32(b, 0), add32(b, 0);
    add32(b, static_cast<std::uint32_t>(frames) << 16), add32(b, 0);
    return b;
}
Bytes monster(const std::vector<std::pair<int, int>> &motions) {
    Bytes skeleton(12 + 16 + 3 * 0x10C), model(256), textures(128), bank;
    put32(skeleton, 0, 0xC0000000u), put32(skeleton, 4, 5);
    for (std::uint32_t j = 0; j < 3; ++j) {
        const std::size_t at = 28 + j * 0x10C;
        put32(skeleton, at + 8, 0x10C), put32(skeleton, at + 12, j);
        if (j > 0) put32(skeleton, at + 0x40, std::bit_cast<std::uint32_t>(j == 1 ? 427.0f : -427.0f)); // as a Popo's
    }
    std::memcpy(model.data(), "pmo", 4);
    put32(model, 0x1C, 2 | 7u << 16), put32(model, 0x34, 0x80);
    std::memcpy(textures.data(), ".TMH0.14", 8);
    put32(textures, 8, 3);
    bank.resize(4 * 8 + 8 + 4 * 400);
    for (std::uint32_t t = 0; t < 4; ++t) {
        put32(bank, t * 8, 100), put32(bank, t * 8 + 4, 40 + t * 400);
        for (std::uint32_t s = 0; s < 100; ++s) put32(bank, 40 + t * 400 + s * 4, 0xFFFFFFFFu);
    }
    for (const auto &[slot, frames] : motions) {
        put32(bank, 40 + static_cast<std::size_t>(slot) * 4, static_cast<std::uint32_t>(bank.size()));
        const Bytes b = motion(frames);
        bank.insert(bank.end(), b.begin(), b.end());
    }
    return package({skeleton, model, textures, bank});
}

void test_pack() {
    const Bytes pack = monster({{1, 136}, {2, 360}, {9, 86}, {40, 50}});
    const int wanted[] = {1, 9};
    const auto cut = ranch::read_monster_pack(pack, wanted);
    MHF_CHECK(cut.has_value());
    if (!cut) return;
    MHF_CHECK(cut->joints == 4 && cut->meshes == 2 && cut->materials == 7 && cut->pictures == 3 && cut->mesh == cut->model + 0x80);
    MHF_CHECK(cut->frames.size() == 2 && cut->frames.at(1) == 136 && cut->frames.at(9) == 86);
    MHF_CHECK(cut->skeleton % 64 == 0 && cut->model % 64 == 0 && cut->textures % 64 == 0 && cut->motions % 64 == 0 && cut->size == cut->bytes.size());
    const auto word = [&](std::size_t at) { return std::uint32_t(cut->bytes[at]) | std::uint32_t(cut->bytes[at + 1]) << 8 | std::uint32_t(cut->bytes[at + 2]) << 16 | std::uint32_t(cut->bytes[at + 3]) << 24; };
    const auto slot = [&](std::uint32_t t, std::uint32_t s) { return word(cut->motions + word(cut->motions + t * 8 + 4) + s * 4); };
    MHF_CHECK(word(cut->motions + 4 * 8) == 0);
    MHF_CHECK(slot(0, 2) == 0xFFFFFFFFu && slot(0, 40) == 0xFFFFFFFFu && slot(2, 1) == 0xFFFFFFFFu);
    MHF_CHECK(word(cut->skeleton + 28 + 0x10C + 0x40) == 0 && word(cut->skeleton + 28 + 2 * 0x10C + 0x40) == 0);
    const Bytes nine = motion(86);
    MHF_CHECK(std::equal(nine.begin(), nine.end(), cut->bytes.begin() + cut->motions + slot(0, 9)));
    const int missing[] = {1, 3}, wrong[] = {1, 100};
    MHF_CHECK(!ranch::read_monster_pack(pack, missing) && !ranch::read_monster_pack(pack, wrong) && !ranch::read_monster_pack({}, wanted));
    for (std::size_t size = 0; size < pack.size(); size += 3) (void)ranch::read_monster_pack({pack.data(), size}, wanted);
    for (std::size_t at = 0; at < pack.size(); at += 4) { // spoilt anywhere: refused or read, never past the end
        Bytes bad = pack;
        put32(bad, at, 0xFFFFFFF0u);
        (void)ranch::read_monster_pack(bad, wanted);
    }
}

struct Life {
    float walked = 0;
    std::set<int> motions;
};
// Plays `minutes` of a herd as the game would: each walk carries the animal by the same step.
std::vector<Life> live(ranch::Herd &herd, int minutes, bool visitor) {
    std::vector<Life> lives(herd.size());
    std::vector<ranch::Placement> last;
    for (std::size_t i = 0; i < herd.size(); ++i) last.push_back(herd.placement(i));
    float worst_room = 1e9f, worst_gap = 1e9f, worst_turn = 0, worst_step = 0;
    for (int t = 0; t < minutes * 60 * 30; ++t) {
        const float along = static_cast<float>(t) / 900.0f;
        herd.tick(visitor ? ranch::Spot{10000 + 2500 * std::sin(along), 9500 + 2200 * std::cos(along * 0.7f)} : ranch::Spot{0, 0});
        for (std::size_t i = 0; i < herd.size(); ++i) {
            const ranch::Species &kind = herd.species_of(i);
            const int slot = herd.motion(i).slot;
            lives[i].motions.insert(slot);
            float x = 0, z = 0;
            for (const ranch::Gait &g : kind.walk) {
                if (g.motion == slot) x = 3 * std::sin(g.toward), z = 3 * std::cos(g.toward);
            }
            herd.moved(i, x, z);
            const auto p = herd.placement(i);
            const float gone = std::hypot(p.x - last[i].x, p.z - last[i].z), turned = std::fabs(std::remainder(p.yaw - last[i].yaw, 6.2831853f));
            lives[i].walked += gone;
            worst_step = std::max(worst_step, gone);
            if (kind.fly == 0) worst_turn = std::max(worst_turn, turned - 1.3f * gone / kind.tight);
            worst_room = std::min(worst_room, herd.room(i));
            for (std::size_t j = 0; j < i; ++j) {
                if (&herd.pen_of(i) == &herd.pen_of(j)) worst_gap = std::min(worst_gap, herd.gap(i, j));
            }
            last[i] = p;
        }
    }
    std::printf("%d min: least room %.1f, least gap %.1f, turn past the radius %.4f, longest step %.2f\n", minutes, worst_room, worst_gap, worst_turn, worst_step);
    MHF_CHECK(worst_room > -2.0f);
    MHF_CHECK(worst_gap > 0.0f);
    MHF_CHECK(worst_turn < 0.02f);
    MHF_CHECK(worst_step < 4.0f);
    return lives;
}

void test_herd(const char *file, const char *pack) {
    std::ifstream in(file, std::ios::binary);
    const std::string text((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    std::string why;
    const auto pens = ranch::read_pens(text, why);
    MHF_CHECK(pens && !pens->empty());
    if (!pens) return;
    std::size_t asked = 0;
    ranch::Herd::Lengths lengths;
    for (const ranch::Pen &pen : *pens) {
        const ranch::Species *kind = ranch::species(pen.animal);
        MHF_CHECK(kind != nullptr);
        if (kind == nullptr) return;
        asked += static_cast<std::size_t>(pen.count);
        for (const int slot : kind->motions()) lengths[kind->name][slot] = 60 + slot * 3;
    }
    Bytes t;
    flat(t, 5000, 5000, 15000, 15000, 0);
    auto ground = ranch::Ground::from_pack(stage(t));
    if (pack != nullptr) { // by hand: ranch.pac, for its real floor
        std::ifstream real(pack, std::ios::binary);
        ground = ranch::Ground::from_pack(Bytes((std::istreambuf_iterator<char>(real)), std::istreambuf_iterator<char>()));
    }
    MHF_CHECK(ground.has_value());
    if (!ground) return;
    ranch::Herd herd(*pens, *ground, lengths);
    for (std::uint32_t seed = 1; seed <= 200; ++seed) { // every visit finds room for all
        herd.gather(seed);
        MHF_CHECK(herd.size() == asked);
    }
    herd.gather(7);
    const auto lives = live(herd, 60, false);
    for (std::size_t i = 0; i < lives.size(); ++i) {
        const ranch::Species &kind = herd.species_of(i);
        std::printf("  %s %d: %.0f units, %zu motions\n", std::string(kind.name).c_str(), herd.number_in_pen(i), lives[i].walked, lives[i].motions.size());
        MHF_CHECK(lives[i].walked > 5000);
        for (const int slot : kind.motions()) {
            const bool only_startled = std::find(kind.alert.begin(), kind.alert.end(), slot) != kind.alert.end();
            MHF_CHECK(lives[i].motions.contains(slot) || only_startled);
        }
    }
    for (std::uint32_t seed = 20; seed < 32; ++seed) herd.gather(seed), (void)live(herd, 10, true);

    ranch::Herd again(*pens, *ground, lengths);
    herd.gather(99), again.gather(99);
    for (int k = 0; k < 2000; ++k) {
        herd.tick({8600, 10900}), again.tick({8600, 10900});
        for (std::size_t i = 0; i < herd.size(); ++i) {
            herd.moved(i, 0, 2.5f), again.moved(i, 0, 2.5f);
            MHF_CHECK(herd.placement(i).x == again.placement(i).x && herd.placement(i).yaw == again.placement(i).yaw && herd.motion(i).slot == again.motion(i).slot);
        }
    }
}

} // namespace

int main(int argc, char **argv) {
    test_file();
    test_ground();
    test_pack();
    if (argc > 1) test_herd(argv[1], argc > 2 ? argv[2] : nullptr);
    return mhf::test::finish("ranch_animals");
}
