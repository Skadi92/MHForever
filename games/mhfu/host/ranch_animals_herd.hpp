#pragma once

// What the ranch's animals do: each one stands, looks about, eats, rests and walks on its own rhythm, along paths worked
// out before the first step so that its body keeps to its pen and away from the others. The same seed gives the same life.
// Nothing of the game here: the motions are numbers of the monster's own bank, and how far a step carries the animal comes
// from whoever plays them.

#include "ranch_animals_place.hpp"

#include <cstdint>
#include <map>
#include <span>
#include <string_view>
#include <vector>

namespace mhf::mhfu::ranch {

inline constexpr float kTickFrames = 2.0f; // a motion is told in 60ths of a second, the game advances 30 times a second

// A way of walking: the motion, and where it carries the body, as an angle from its front (a Hermitaur also walks sideways).
struct Gait {
    int motion = 0;
    float toward = 0;
};
// Going down to rest, resting, getting up again.
struct Rest {
    int down = 0, still = 0, up = 0;
};

struct Species {
    std::string_view name;
    int monster = 0; // emNN
    float scale = 1; // the game's own size for it
    // The body on the ground, as circles along its length: how far before and behind its middle, how wide.
    float front = 0, back = 0, half_width = 0;
    float turn = 100;  // the radius it likes to turn on
    float tight = 60;  // and the smallest, among things: its feet slide a little
    int stand = 0;
    std::vector<int> look; // once through: looking round, sniffing the air
    std::vector<int> eat;  // over and over
    std::vector<Gait> walk;
    std::vector<Rest> rest;
    std::vector<int> alert; // the hunter comes close
    bool rests_in_wallow = false;
    int fly = 0; // flies with this motion, `stand` is then hovering
    float shadow_wide = 0, shadow_long = 0; // half sizes
    // Materials of the model not to draw, for animals 0, 2, 4... and 1, 3, 5... of a pen: a Kelbi's pack holds both sexes.
    std::vector<int> hidden[2];

    [[nodiscard]] std::vector<int> motions() const; // all of the above, each once
};
[[nodiscard]] const Species *species(std::string_view name);

struct Placement {
    float x = 0, y = 0, z = 0;
    float yaw = 0;                // 0 faces +z
    float pitch = 0, roll = 0;    // the slope of the ground under its feet
    float ground = 0;             // y, or what is under it when it flies
};

class Herd {
public:
    // `frames`: the length of each species' motions, in 60ths of a second, by species then motion.
    using Lengths = std::map<std::string_view, std::map<int, int>>;
    Herd(std::vector<Pen> pens, Ground ground, Lengths lengths);

    // New places and new habits for everyone. Fewer animals than asked when a pen has no room for them.
    void gather(std::uint32_t seed);

    [[nodiscard]] std::size_t size() const { return animals_.size(); }
    [[nodiscard]] const Species &species_of(std::size_t i) const { return *animals_[i].species; }
    [[nodiscard]] int number_in_pen(std::size_t i) const { return animals_[i].number; }
    [[nodiscard]] const Pen &pen_of(std::size_t i) const { return pens_[animals_[i].pen]; }

    // One update of the game: decides, then say for each what to play...
    void tick(Spot hunter);
    struct Motion {
        int slot = 0;
        float blend = 0; // frames to mix it in over
    };
    [[nodiscard]] Motion motion(std::size_t i) const { return {animals_[i].slot, animals_[i].blend}; }
    // ... and how far the motion carried it this time, seen from the animal (x to its left side or right, z ahead).
    void moved(std::size_t i, float x, float z);
    [[nodiscard]] Placement placement(std::size_t i) const;

    // Free room around its body: below 0 it would stand in something.
    [[nodiscard]] float room(std::size_t i) const;
    [[nodiscard]] float gap(std::size_t i, std::size_t j) const; // between two bodies

private:
    struct Step {
        int slot = 0;
        int ticks = 0;
        float blend = 8;
        bool walk = false;
    };
    struct Waypoint {
        float x = 0, z = 0, toward = 0;
    };
    struct Animal {
        const Species *species = nullptr;
        std::size_t pen = 0;
        int number = 0;
        float x = 0, z = 0, yaw = 0;
        float pace = 1; // how long it lingers
        std::vector<Step> steps; // the first is the one going on
        int slot = 0;
        float blend = 0;
        std::vector<Waypoint> path;
        float gone = 0;   // along the path
        float offset = 0; // of the gait
        int calm = 0;     // ticks before the hunter can surprise it again
        bool near = false;
        bool walked = false;
        // Flying.
        float lift = 0, lift_to = 0, speed = 0, speed_to = 0, circle = 0;
        int linger = 0;
    };

    [[nodiscard]] float random() { return static_cast<float>(next() >> 8) / 16777216.0f; } // 0 to 1, 1 excluded
    std::uint32_t next();
    [[nodiscard]] int ticks_of(const Animal &a, int slot) const;
    [[nodiscard]] bool fits(const Animal &a, float x, float z, float yaw) const;
    [[nodiscard]] bool clear_of_others(const Animal &a, float x, float z, float yaw, float space) const;
    [[nodiscard]] static Waypoint on(float turn, Waypoint at, float wanted, float &bend);
    [[nodiscard]] bool can_leave(const Animal &a, Waypoint from) const;
    bool plan(Animal &a, const Gait &gait, Spot target, std::vector<Waypoint> &path) const;
    bool stroll(Animal &a, const Gait &gait, float turn, float side, float length, std::vector<Waypoint> &path) const;
    // A walk somewhere else in the pen, farther from `away_from` if given. False when no way was found in a few tries.
    bool go(Animal &a, const Spot *away_from);
    bool settle(const Species &kind, std::size_t pen, int number);
    void begin(Animal &a);
    void choose(Animal &a);
    void startle(Animal &a, Spot hunter);
    void fly(Animal &a);

    std::vector<Pen> pens_;
    std::vector<Yard> yards_;
    Ground ground_;
    Lengths lengths_;
    std::vector<Animal> animals_;
    std::uint32_t seed_ = 1;
};

} // namespace mhf::mhfu::ranch
