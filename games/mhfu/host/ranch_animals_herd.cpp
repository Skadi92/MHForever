#include "ranch_animals_herd.hpp"

#include <algorithm>
#include <cmath>
#include <numbers>
#include <utility>

namespace mhf::mhfu::ranch {
namespace {

constexpr float kPi = std::numbers::pi_v<float>;
constexpr float kStride = 10.0f;      // between two points of a path
constexpr float kEase = 50.0f;        // a turn sets in over that distance
constexpr float kSpace = 20.0f;       // left between two animals, besides their own width
constexpr float kBrush = 4.0f;        // while one sets off beside the other
constexpr float kSurprise = 380.0f;   // the hunter this close is noticed
constexpr float kForgotten = 560.0f;  // and this far, can surprise again
constexpr int kTries = 14;
constexpr float kCruise = 2.2f;       // an insect's flight, in units an update

float angle(float a) { return std::remainder(a, 2 * kPi); }

// Scales are the species table's, sizes measured on the models in their own motions (units of the game, scaled).
const std::vector<Species> &all_species() {
    static const std::vector<Species> table = [] {
        std::vector<Species> t;
        Species kelbi;
        kelbi.name = "kelbi", kelbi.monster = 3, kelbi.scale = 1.0f;
        kelbi.front = 62, kelbi.back = 60, kelbi.half_width = 42, kelbi.turn = 110, kelbi.tight = 60;
        kelbi.stand = 1, kelbi.look = {5, 3, 6}, kelbi.eat = {2}, kelbi.walk = {{9, 0}}, kelbi.alert = {5};
        kelbi.shadow_wide = 46, kelbi.shadow_long = 92;
        kelbi.hidden[0] = {3, 4, 6, 8}, kelbi.hidden[1] = {0, 1, 2, 5, 7};
        t.push_back(kelbi);
        Species anteka = kelbi; // the same bones and the same motions
        anteka.name = "anteka", anteka.monster = 69, anteka.scale = 1.3f;
        anteka.front = 78, anteka.back = 68, anteka.half_width = 52, anteka.turn = 130, anteka.tight = 58;
        anteka.shadow_wide = 62, anteka.shadow_long = 118;
        anteka.hidden[0] = anteka.hidden[1] = {};
        t.push_back(anteka);
        Species mosswine;
        mosswine.name = "mosswine", mosswine.monster = 4, mosswine.scale = 1.2f;
        mosswine.front = 100, mosswine.back = 40, mosswine.half_width = 58, mosswine.turn = 110, mosswine.tight = 65;
        mosswine.stand = 1, mosswine.look = {10, 6}, mosswine.eat = {7}, mosswine.walk = {{2, 0}, {8, 0}}, mosswine.alert = {10};
        mosswine.rest = {{70, 70, 73}, {71, 71, 72}}, mosswine.rests_in_wallow = true;
        mosswine.shadow_wide = 66, mosswine.shadow_long = 120;
        t.push_back(mosswine);
        Species hermitaur;
        hermitaur.name = "hermitaur", hermitaur.monster = 66, hermitaur.scale = 0.35f;
        hermitaur.front = 25, hermitaur.back = 0, hermitaur.half_width = 135, hermitaur.turn = 90, hermitaur.tight = 45;
        hermitaur.stand = 1, hermitaur.look = {5, 6}, hermitaur.walk = {{2, 0}, {15, -kPi / 2}, {16, kPi / 2}}, hermitaur.alert = {7, 8};
        hermitaur.rest = {{33, 31, 32}};
        hermitaur.shadow_wide = 130, hermitaur.shadow_long = 105;
        t.push_back(hermitaur);
        Species ceanataur = hermitaur; // another shell on the same bones and motions
        ceanataur.name = "ceanataur", ceanataur.monster = 73;
        t.push_back(ceanataur);
        Species popo;
        popo.name = "popo", popo.monster = 70, popo.scale = 1.1f * 0.8f; // 0.8: the game's own small ones
        popo.front = 205, popo.back = 105, popo.half_width = 125, popo.turn = 240, popo.tight = 170;
        popo.stand = 1, popo.look = {5, 6, 21, 22}, popo.eat = {4}, popo.walk = {{11, 0}}, popo.alert = {5};
        popo.shadow_wide = 130, popo.shadow_long = 250;
        t.push_back(popo);
        Species hornetaur;
        hornetaur.name = "hornetaur", hornetaur.monster = 24, hornetaur.scale = 0.8f;
        hornetaur.half_width = 75;
        hornetaur.stand = 1, hornetaur.fly = 2, hornetaur.rest = {{17, 5, 6}};
        hornetaur.shadow_wide = 48, hornetaur.shadow_long = 55;
        hornetaur.hidden[0] = hornetaur.hidden[1] = {3, 4, 6, 7};
        t.push_back(hornetaur);
        return t;
    }();
    return table;
}

} // namespace

std::vector<int> Species::motions() const {
    std::vector<int> all{stand};
    all.insert(all.end(), look.begin(), look.end());
    all.insert(all.end(), eat.begin(), eat.end());
    for (const Gait &g : walk) all.push_back(g.motion);
    for (const Rest &r : rest) all.insert(all.end(), {r.down, r.still, r.up});
    all.insert(all.end(), alert.begin(), alert.end());
    if (fly != 0) all.push_back(fly);
    std::sort(all.begin(), all.end());
    all.erase(std::unique(all.begin(), all.end()), all.end());
    return all;
}

const Species *species(std::string_view name) {
    const auto &all = all_species();
    const auto it = std::find_if(all.begin(), all.end(), [&](const Species &s) { return s.name == name; });
    return it != all.end() ? &*it : nullptr;
}

Herd::Herd(std::vector<Pen> pens, Ground ground, Lengths lengths) : pens_(std::move(pens)), ground_(std::move(ground)), lengths_(std::move(lengths)) {
    for (const Pen &pen : pens_) yards_.emplace_back(pen, ground_);
}

std::uint32_t Herd::next() { // xorshift
    seed_ ^= seed_ << 13;
    seed_ ^= seed_ >> 17;
    seed_ ^= seed_ << 5;
    return seed_;
}

int Herd::ticks_of(const Animal &a, int slot) const {
    const auto of = lengths_.find(a.species->name);
    if (of == lengths_.end() || !of->second.contains(slot)) return 30;
    return std::max(2, static_cast<int>(static_cast<float>(of->second.at(slot)) / kTickFrames));
}

bool Herd::fits(const Animal &a, float x, float z, float yaw) const {
    const Species &s = *a.species;
    const float sx = std::sin(yaw), sz = std::cos(yaw);
    for (const float along : {s.front, 0.0f, -s.back}) {
        if (yards_[a.pen].room(x + sx * along, z + sz * along) < s.half_width) return false;
    }
    return true;
}

bool Herd::clear_of_others(const Animal &a, float x, float z, float yaw, float space) const {
    const auto apart = [&](const Animal &b, float bx, float bz, float byaw) {
        const float need = a.species->half_width + b.species->half_width + space;
        const float reach = need + std::max(a.species->front, a.species->back) + std::max(b.species->front, b.species->back);
        if (std::fabs(x - bx) > reach || std::fabs(z - bz) > reach) return true;
        for (const float i : {a.species->front, 0.0f, -a.species->back}) {
            for (const float j : {b.species->front, 0.0f, -b.species->back}) {
                const float dx = x + std::sin(yaw) * i - bx - std::sin(byaw) * j, dz = z + std::cos(yaw) * i - bz - std::cos(byaw) * j;
                if (dx * dx + dz * dz < need * need) return false;
            }
        }
        return true;
    };
    for (const Animal &b : animals_) {
        if (&b == &a || b.pen != a.pen) continue;
        if (!apart(b, b.x, b.z, b.yaw)) return false;
        // And all of the way it still has to go.
        for (std::size_t k = static_cast<std::size_t>(b.gone / kStride); k < b.path.size(); k += 3) {
            if (!apart(b, b.path[k].x, b.path[k].z, b.path[k].toward - b.offset)) return false;
        }
        if (!b.path.empty() && !apart(b, b.path.back().x, b.path.back().z, b.path.back().toward - b.offset)) return false;
    }
    return true;
}

// One stretch of a path on, turning on that radius at the sharpest, and into it little by little.
Herd::Waypoint Herd::on(float turn, Waypoint at, float wanted, float &bend) {
    const float sharpest = 1.0f / turn;
    bend += std::clamp(std::clamp(wanted, -sharpest, sharpest) - bend, -sharpest * kStride / kEase, sharpest * kStride / kEase);
    at.toward += bend * kStride;
    at.x += std::sin(at.toward) * kStride, at.z += std::cos(at.toward) * kStride;
    return at;
}

// Whether an animal that stops there can always walk on: it only turns as it goes, so it needs room for a whole circle
// to one side. On that circle the same holds everywhere, so none ends up with its nose in a corner, nor two face to face
// for ever: the last to come has its way out.
bool Herd::can_leave(const Animal &a, Waypoint from) const {
    for (const float side : {-1.0f, 1.0f}) {
        Waypoint at = from;
        float bend = 0;
        bool free = true;
        for (float gone = 0; free && gone < 2 * kPi * a.species->tight + kEase; gone += kStride) {
            at = on(a.species->tight, at, side, bend);
            free = fits(a, at.x, at.z, at.toward - a.offset) && clear_of_others(a, at.x, at.z, at.toward - a.offset, kBrush);
        }
        if (free) return true;
    }
    return false;
}

// Straight on, or turning to one side, as far as there is room and no farther than `length`: what is left to an animal
// that stands among things. Too short a walk is none.
bool Herd::stroll(Animal &a, const Gait &gait, float turn, float side, float length, std::vector<Waypoint> &path) const {
    path.clear();
    a.offset = gait.toward;
    Waypoint at{a.x, a.z, a.yaw + gait.toward};
    path.push_back(at);
    float bend = 0;
    std::size_t good = 0;
    for (float gone = 0; gone < length; gone += kStride) {
        at = on(turn, at, side, bend);
        if (!fits(a, at.x, at.z, at.toward - gait.toward) || !clear_of_others(a, at.x, at.z, at.toward - gait.toward, path.size() < 20 ? kBrush : kSpace)) break;
        path.push_back(at);
        if (path.size() % 4 == 0 && can_leave(a, at)) good = path.size();
    }
    path.resize(good);
    return static_cast<float>(good) * kStride > turn * 0.6f;
}

// The way to a place: turn toward it on the species' own radius, then straight on. Each point of it must be free.
bool Herd::plan(Animal &a, const Gait &gait, Spot target, std::vector<Waypoint> &path) const {
    path.clear();
    a.offset = gait.toward;
    Waypoint at{a.x, a.z, a.yaw + gait.toward};
    path.push_back(at);
    float bend = 0;
    const float far = std::hypot(target.x - at.x, target.z - at.z) * 1.5f + a.species->turn * 4;
    for (float gone = 0; gone < far; gone += kStride) {
        const float left = std::hypot(target.x - at.x, target.z - at.z);
        if (left < 2 * kStride) break;
        const float off = angle(std::atan2(target.x - at.x, target.z - at.z) - at.toward);
        at = on(a.species->turn, at, off / 40.0f, bend);
        if (!fits(a, at.x, at.z, at.toward - gait.toward) || !clear_of_others(a, at.x, at.z, at.toward - gait.toward, path.size() < 20 ? kBrush : kSpace)) return false;
        path.push_back(at);
    }
    return std::hypot(target.x - at.x, target.z - at.z) < 2 * kStride && can_leave(a, at);
}

bool Herd::go(Animal &a, const Spot *away_from) {
    const Pen &pen = pens_[a.pen];
    const Yard &yard = yards_[a.pen];
    const Spot low = yard.low(), high = yard.high();
    std::vector<Waypoint> path;
    const auto take = [&](const Gait &gait) {
        a.path = std::move(path);
        a.gone = 0;
        a.steps = {{gait.motion, 0, 8, true}};
        return true;
    };
    for (int i = 0; i < kTries; ++i) {
        Spot to{low.x + (high.x - low.x) * random(), low.z + (high.z - low.z) * random()};
        const auto near = [&](const Spot &spot, float within) {
            const float turn = 2 * kPi * random(), off = within * std::sqrt(random());
            to = {spot.x + std::cos(turn) * off, spot.z + std::sin(turn) * off};
        };
        if (away_from != nullptr) {
        } else if (a.species->rests_in_wallow && pen.wallow && random() < 0.35f) {
            near(*pen.wallow, 60);
        } else if (!pen.food.empty() && random() < 0.5f) {
            near(pen.food[next() % pen.food.size()], 260);
        }
        if (std::hypot(to.x - a.x, to.z - a.z) < a.species->turn * 1.1f) continue;
        if (away_from != nullptr && std::hypot(to.x - away_from->x, to.z - away_from->z) < std::hypot(a.x - away_from->x, a.z - away_from->z) + 80.0f) continue;
        const Gait &gait = a.species->walk[next() % a.species->walk.size()];
        if (plan(a, gait, to, path)) return take(gait);
    }
    for (int i = 0; i < 6 && away_from == nullptr; ++i) {
        const Gait &gait = a.species->walk[next() % a.species->walk.size()];
        const float turn = i < 3 ? a.species->turn : a.species->tight;
        if (stroll(a, gait, turn, static_cast<float>(i % 3) - 1.0f, a.species->turn * (1.5f + 2.0f * random()), path)) return take(gait);
    }
    a.offset = 0;
    return false;
}

void Herd::gather(std::uint32_t seed) {
    seed_ = seed * 2654435761u | 1u;
    for (int i = 0; i < 4; ++i) (void)next();
    animals_.clear();
    for (std::size_t p = 0; p < pens_.size(); ++p) {
        const Species *kind = species(pens_[p].animal);
        if (kind == nullptr) continue;
        const std::size_t before = animals_.size();
        for (int tries = 0; tries < 8; ++tries) { // the first ones may have left no room for the last
            animals_.resize(before);
            bool all = true;
            for (int n = 0; n < pens_[p].count && all; ++n) all = settle(*kind, p, n);
            if (all) break;
        }
    }
    for (Animal &a : animals_) {
        // Not all of them busy with the same thing when the hunter arrives.
        if (a.species->fly == 0 && random() < 0.5f) choose(a);
        else if (a.species->fly == 0) a.steps = {{a.species->stand, 10 + static_cast<int>(60 * random()), 0}};
        begin(a);
    }
}

bool Herd::settle(const Species &kind, std::size_t pen, int number) {
    const Spot low = yards_[pen].low(), high = yards_[pen].high();
    Animal a;
    a.species = &kind, a.pen = pen, a.number = number;
    a.pace = 0.7f + 0.8f * random();
    a.slot = kind.stand;
    a.lift = a.lift_to = std::max(pens_[pen].low, pens_[pen].high);
    a.circle = 160;
    for (int i = 0; i < 400; ++i) {
        a.x = low.x + (high.x - low.x) * random(), a.z = low.z + (high.z - low.z) * random();
        a.yaw = 2 * kPi * random() - kPi;
        if (!fits(a, a.x, a.z, a.yaw) || !clear_of_others(a, a.x, a.z, a.yaw, kSpace) || (kind.fly == 0 && !can_leave(a, {a.x, a.z, a.yaw}))) continue;
        animals_.push_back(std::move(a));
        return true;
    }
    return false;
}

void Herd::begin(Animal &a) {
    if (a.steps.empty()) return;
    a.slot = a.steps.front().slot;
    a.blend = a.steps.front().blend;
}

void Herd::choose(Animal &a) {
    const Species &s = *a.species;
    const auto pause = [&](float seconds) { return static_cast<int>(30 * seconds * a.pace * (0.6f + 0.8f * random())); };
    a.steps.clear();
    const Pen &pen = pens_[a.pen];
    const bool in_wallow = !s.rests_in_wallow || (pen.wallow && std::hypot(a.x - pen.wallow->x, a.z - pen.wallow->z) < 110.0f);
    const float what = random();
    const bool just_walked = std::exchange(a.walked, false);
    if (just_walked && in_wallow && !s.rest.empty() && what < (s.rests_in_wallow ? 0.75f : 0.3f) && yards_[a.pen].room(a.x, a.z) > s.half_width + 75.0f) {
        const Rest &rest = s.rest[next() % s.rest.size()];
        const int still = pause(7);
        if (rest.still == rest.down) { // its own last part goes on by itself
            a.steps = {{rest.down, ticks_of(a, rest.down) + still, 10}};
        } else {
            const int turn = ticks_of(a, rest.still);
            a.steps = {{rest.down, ticks_of(a, rest.down), 10}, {rest.still, std::max(1, still / turn) * turn, 4}};
        }
        a.steps.push_back({rest.up, ticks_of(a, rest.up), 4});
        a.steps.push_back({s.stand, pause(2), 8});
        return;
    }
    if (!just_walked && what < 0.45f && go(a, nullptr)) return;
    if (!s.eat.empty() && what < 0.72f) {
        const int slot = s.eat[next() % s.eat.size()];
        a.steps = {{slot, ticks_of(a, slot) * (1 + static_cast<int>(next() % 2)), 12}, {s.stand, pause(1.5f), 12}};
        return;
    }
    if (!s.look.empty() && what < 0.9f) {
        const int slot = s.look[next() % s.look.size()];
        a.steps = {{slot, ticks_of(a, slot), 8}, {s.stand, pause(1.5f), 8}};
        return;
    }
    a.steps = {{s.stand, pause(4), 8}};
}

// The hunter is suddenly close: head up, a look round, and sometimes a few steps away.
void Herd::startle(Animal &a, Spot hunter) {
    const Species &s = *a.species;
    a.calm = 30 * 12 + static_cast<int>(next() % 200);
    if (s.alert.empty() || a.steps.empty() || a.steps.front().walk) return;
    const auto down = std::find_if(s.rest.begin(), s.rest.end(), [&](const Rest &r) { return a.slot == r.down || a.slot == r.still || a.slot == r.up; });
    if (down != s.rest.end()) { // up first, when it is lying and not already on its way
        if (a.slot == down->still && a.steps.front().ticks > 20 && (down->still != down->down || a.steps.front().ticks < 30 * 7)) a.steps.front().ticks = 1;
        return;
    }
    if (random() < 0.35f && go(a, &hunter)) return;
    const int slot = s.alert[next() % s.alert.size()];
    a.steps = {{s.stand, 14, 6}, {slot, ticks_of(a, slot), 8}, {s.stand, 30, 8}};
}

// Round the middle of its pen, hovering now and then; down to the ground, or up over the perches, where there is room to.
void Herd::fly(Animal &a) {
    const Species &s = *a.species;
    const Pen &pen = pens_[a.pen];
    const Rest &rest = s.rest.front();
    const auto toward = [](float &v, float to, float step) { v += std::clamp(to - v, -step, step); };
    if (!a.steps.empty()) { // landing, on the ground, taking off
        if (--a.steps.front().ticks > 0) return;
        a.steps.erase(a.steps.begin());
        if (!a.steps.empty()) return begin(a);
        a.linger = 60;
    }
    const float climbs = pen.climb ? std::hypot(a.x - pen.climb->x, a.z - pen.climb->z) : 1e9f;
    if (a.lift != a.lift_to) { // on its way up or down, or to the place for it
        a.speed_to = climbs < 40.0f ? 0.0f : kCruise;
        if (a.speed == 0 && climbs < 60.0f) toward(a.lift, a.lift_to, 1.7f);
        if (a.lift == a.lift_to) a.speed_to = kCruise, a.linger = 90;
    } else if (--a.linger <= 0) {
        const float what = random();
        a.linger = static_cast<int>(30 * (3 + 6 * random()));
        a.speed_to = what < 0.25f ? 0.0f : kCruise * (0.8f + 0.6f * random());
        a.circle = 145 + 35 * random();
        // Mostly up, where the hunter sees it over the door and the fence.
        if (const bool up = a.lift > pen.low; pen.climb && pen.high > pen.low && what > (up ? 0.85f : 0.55f)) a.lift_to = up ? pen.low : pen.high, a.speed_to = kCruise;
        if (what > 0.35f && what < 0.55f && a.lift == pen.low) { // down for a while
            const int turn = ticks_of(a, rest.still);
            a.steps = {{s.stand, 24, 14}, {rest.down, ticks_of(a, rest.down), 8}, {rest.still, turn * (2 + static_cast<int>(next() % 4)), 4}, {rest.up, ticks_of(a, rest.up), 4}};
            a.speed = a.speed_to = 0;
            return begin(a);
        }
    }
    toward(a.speed, a.speed_to, 0.06f);
    const Spot low = yards_[a.pen].low(), high = yards_[a.pen].high();
    const Spot middle{(low.x + high.x) / 2, (low.z + high.z) / 2};
    const float off = std::hypot(a.x - middle.x, a.z - middle.z), out = std::atan2(a.x - middle.x, a.z - middle.z);
    const float heading = out + kPi / 2 - std::clamp((a.circle - off) / 80.0f, -1.2f, 1.2f);
    a.yaw = angle(a.yaw + std::clamp(angle(heading - a.yaw), -0.06f, 0.06f));
    const float x = a.x + std::sin(a.yaw) * a.speed, z = a.z + std::cos(a.yaw) * a.speed;
    if (fits(a, x, z, a.yaw)) a.x = x, a.z = z;
    const int slot = a.speed > 0.8f ? s.fly : s.stand;
    if (slot != a.slot) a.slot = slot, a.blend = 14;
}

void Herd::tick(Spot hunter) {
    for (Animal &a : animals_) {
        if (a.species->fly != 0) {
            fly(a);
            continue;
        }
        a.calm = std::max(0, a.calm - 1);
        const float away = std::hypot(hunter.x - a.x, hunter.z - a.z);
        if (away > kForgotten) a.near = false;
        if (away < kSurprise && !a.near) {
            a.near = true;
            if (a.calm == 0) {
                startle(a, hunter);
                begin(a);
                continue;
            }
        }
        if (a.steps.empty()) {
            choose(a);
            begin(a);
            continue;
        }
        Step &step = a.steps.front();
        const bool over = step.walk ? a.gone >= kStride * static_cast<float>(a.path.size() - 1) : --step.ticks <= 0;
        if (!over) continue;
        if (step.walk) a.path.clear(), a.gone = 0, a.walked = true;
        a.steps.erase(a.steps.begin());
        if (a.steps.empty()) choose(a);
        begin(a);
    }
}

void Herd::moved(std::size_t i, float x, float z) {
    Animal &a = animals_[i];
    const float far = std::hypot(x, z);
    if (!(far < 40.0f) || a.species->fly != 0) return; // a motion starting over, not a step
    if (!a.steps.empty() && a.steps.front().walk && a.path.size() > 1) {
        a.gone = std::min(a.gone + far, kStride * static_cast<float>(a.path.size() - 1));
        const auto k = std::min(static_cast<std::size_t>(a.gone / kStride), a.path.size() - 2);
        const Waypoint &from = a.path[k], &to = a.path[k + 1];
        const float t = a.gone / kStride - static_cast<float>(k);
        a.x = from.x + (to.x - from.x) * t, a.z = from.z + (to.z - from.z) * t;
        a.yaw = angle(from.toward + (to.toward - from.toward) * t - a.offset);
        return;
    }
    const float c = std::cos(a.yaw), s = std::sin(a.yaw);
    const float nx = a.x + c * x + s * z, nz = a.z - s * x + c * z;
    if (far > 0.01f && fits(a, nx, nz, a.yaw) && clear_of_others(a, nx, nz, a.yaw, kBrush) && can_leave(a, {nx, nz, a.yaw})) a.x = nx, a.z = nz;
}

Placement Herd::placement(std::size_t i) const {
    const Animal &a = animals_[i];
    const Species &s = *a.species;
    Placement p;
    p.x = a.x, p.z = a.z, p.yaw = a.yaw;
    const auto middle = ground_.at(a.x, a.z);
    p.ground = middle ? middle->y : 0;
    p.y = p.ground + a.lift;
    if (s.fly != 0) return p;
    // Where its feet are: on a slope the body lies along it.
    const float length = (s.front + s.back) * 0.4f, width = s.half_width * 0.6f, fx = std::sin(a.yaw), fz = std::cos(a.yaw);
    const auto y = [&](float ahead, float side) {
        const auto g = ground_.at(a.x + fx * ahead + fz * side, a.z + fz * ahead - fx * side);
        return g ? g->y : p.ground;
    };
    const float ahead = length + width, front = y(ahead, 0), back = y(-ahead, 0), left = y(0, width), right = y(0, -width);
    p.pitch = std::atan2(front - back, 2 * ahead);
    p.roll = std::atan2(left - right, 2 * width);
    p.y = p.ground = (front + back + left + right) / 4;
    return p;
}

float Herd::room(std::size_t i) const {
    const Animal &a = animals_[i];
    float least = 1e9f;
    for (const float along : {a.species->front, 0.0f, -a.species->back}) {
        least = std::min(least, yards_[a.pen].room(a.x + std::sin(a.yaw) * along, a.z + std::cos(a.yaw) * along) - a.species->half_width);
    }
    return least;
}

float Herd::gap(std::size_t i, std::size_t j) const {
    const Animal &a = animals_[i], &b = animals_[j];
    float least = 1e9f;
    for (const float p : {a.species->front, 0.0f, -a.species->back}) {
        for (const float q : {b.species->front, 0.0f, -b.species->back}) {
            least = std::min(least, std::hypot(a.x + std::sin(a.yaw) * p - b.x - std::sin(b.yaw) * q, a.z + std::cos(a.yaw) * p - b.z - std::cos(b.yaw) * q));
        }
    }
    return least - a.species->half_width - b.species->half_width;
}

} // namespace mhf::mhfu::ranch
