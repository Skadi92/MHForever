#pragma once

// Where the ranch's animals live: the pens file beside the pack (tools/ranch/make_pens.py) and the ground of the pack's
// own collision. Nothing of the game here.

#include <array>
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace mhf::mhfu::ranch {

struct Spot {
    float x = 0, z = 0;
};
using Outline = std::vector<Spot>;

struct Pen {
    std::string name;
    std::string animal; // a name of species() (ranch_animals_herd.hpp)
    int count = 0;
    Outline inside;             // what the animal must stay within: the fence's inner face
    std::vector<Outline> solid; // feeder, shelter, logs
    std::optional<Spot> gate;
    std::vector<Spot> food;      // where heads go down more often
    std::optional<Spot> wallow;  // where a Mosswine lies down
    std::optional<float> water;  // height of the surface
    // For what flies: the two heights over the ground that are free of perches, and the place where it can change.
    float low = 0, high = 0;
    std::optional<Spot> climb;
};

inline constexpr int kMostAnimals = 16;

// The pens file, one item a line: "pen <name>", then for that pen "animals <species> <count>", "inside", "solid" (x z
// pairs), "gate", "food", "wallow", "climb" (x z), "water <y>", "air <low> <high>". '#' starts a comment. Nothing, and `problem` says why, when a line
// is wrong: a file half read would put animals through fences.
[[nodiscard]] std::optional<std::vector<Pen>> read_pens(std::string_view text, std::string &problem);

// The floor of a stage pack (its second collision file).
class Ground {
public:
    [[nodiscard]] static std::optional<Ground> from_pack(std::span<const std::uint8_t> pack);

    struct Point {
        float y = 0;
        float slope = 0; // rise over run of the triangle there
    };
    [[nodiscard]] std::optional<Point> at(float x, float z) const;

private:
    struct Triangle {
        std::array<float, 9> corner{};
        std::array<float, 4> plane{}; // normal and d
    };
    std::vector<Triangle> triangles_;
    std::vector<std::vector<std::uint32_t>> cells_;
};

// How far every place of a pen is from what an animal must not touch: fence, gate, solids, steep or missing ground, deep
// water. Negative where it must not be.
class Yard {
public:
    Yard() = default;
    Yard(const Pen &pen, const Ground &ground);

    [[nodiscard]] float room(float x, float z) const;
    [[nodiscard]] Spot low() const { return low_; }
    [[nodiscard]] Spot high() const { return {low_.x + kCell * static_cast<float>(wide_ - 1), low_.z + kCell * static_cast<float>(deep_ - 1)}; }

    static constexpr float kCell = 20.0f;
    static constexpr float kGateRoom = 130.0f;  // kept free in front of the gate
    static constexpr float kSteepest = 0.5f;    // the terraces' ramps are under that, their rock faces over 1
    static constexpr float kDeepest = 36.0f;    // of water, which a Hermitaur wades

private:
    Spot low_;
    int wide_ = 0, deep_ = 0;
    std::vector<float> room_;
};

// Distance from a place to an outline, negative inside it.
[[nodiscard]] float outside_by(const Outline &outline, float x, float z);

} // namespace mhf::mhfu::ranch
