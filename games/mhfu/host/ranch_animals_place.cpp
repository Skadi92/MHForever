#include "ranch_animals_place.hpp"

#include <algorithm>
#include <bit>
#include <charconv>
#include <cmath>
#include <limits>

namespace mhf::mhfu::ranch {
namespace {

std::uint32_t word(std::span<const std::uint8_t> b, std::size_t at) {
    return std::uint32_t(b[at]) | std::uint32_t(b[at + 1]) << 8 | std::uint32_t(b[at + 2]) << 16 | std::uint32_t(b[at + 3]) << 24;
}

// Entry `index` of a package: u32 count, then an offset and a length for each.
std::optional<std::span<const std::uint8_t>> entry(std::span<const std::uint8_t> pack, std::uint32_t index) {
    if (pack.size() < 4 || index >= word(pack, 0) || pack.size() < 12 + std::size_t{index} * 8) return std::nullopt;
    const std::size_t at = word(pack, 4 + std::size_t{index} * 8), size = word(pack, 8 + std::size_t{index} * 8);
    if (at > pack.size() || size > pack.size() - at) return std::nullopt;
    return pack.subspan(at, size);
}

std::vector<std::string_view> words(std::string_view line) {
    std::vector<std::string_view> out;
    for (std::size_t at = 0; at < line.size();) {
        const auto start = line.find_first_not_of(" \t\r", at);
        if (start == std::string_view::npos) break;
        const auto end = std::min(line.find_first_of(" \t\r", start), line.size());
        out.push_back(line.substr(start, end - start));
        at = end;
    }
    return out;
}

// std::from_chars for float is missing from some of the compilers' libraries: whole part and fraction by hand.
std::optional<float> number(std::string_view text) {
    const bool minus = !text.empty() && text.front() == '-';
    if (minus) text.remove_prefix(1);
    const auto dot = std::min(text.find('.'), text.size());
    const std::string_view whole = text.substr(0, dot), part = dot < text.size() ? text.substr(dot + 1) : std::string_view{};
    const auto digits = [](std::string_view t) { return t.size() <= 6 && t.find_first_not_of("0123456789") == std::string_view::npos; };
    if (whole.empty() || !digits(whole) || !digits(part)) return std::nullopt;
    int value = 0, fraction = 0;
    std::from_chars(whole.data(), whole.data() + whole.size(), value);
    if (!part.empty()) std::from_chars(part.data(), part.data() + part.size(), fraction);
    const double all = value + fraction / std::pow(10.0, static_cast<double>(part.size()));
    return static_cast<float>(minus ? -all : all);
}

constexpr float kGroundCell = 250.0f;
constexpr int kGroundCells = 80; // 20000 units
constexpr std::size_t kTriangleBytes = 0x38;

int ground_cell(float v) { return std::clamp(static_cast<int>(v / kGroundCell), 0, kGroundCells - 1); }

} // namespace

std::optional<std::vector<Pen>> read_pens(std::string_view text, std::string &problem) {
    std::vector<Pen> pens;
    int line_number = 0, animals = 0;
    const auto wrong = [&](const std::string &why) {
        problem = "line " + std::to_string(line_number) + ": " + why;
        return std::nullopt;
    };
    while (!text.empty()) {
        ++line_number;
        const auto end = std::min(text.find('\n'), text.size());
        std::string_view line = text.substr(0, end);
        text.remove_prefix(std::min(end + 1, text.size()));
        const auto parts = words(line.substr(0, std::min(line.find('#'), line.size())));
        if (parts.empty()) continue;
        const std::string_view what = parts[0];
        if (what == "pen") {
            if (parts.size() != 2 || pens.size() == 32) return wrong("a pen has one name");
            pens.push_back({});
            pens.back().name = parts[1];
            continue;
        }
        if (pens.empty()) return wrong("no pen yet");
        Pen &pen = pens.back();
        if (what == "animals") {
            const auto count = parts.size() == 3 ? number(parts[2]) : std::nullopt;
            if (!count || *count < 0 || *count != std::floor(*count)) return wrong("animals <species> <count>");
            pen.animal = parts[1];
            pen.count = static_cast<int>(*count);
            animals += pen.count;
            if (animals > kMostAnimals) return wrong("more than " + std::to_string(kMostAnimals) + " animals");
            continue;
        }
        std::vector<float> values;
        for (std::size_t i = 1; i < parts.size(); ++i) {
            const auto v = number(parts[i]);
            if (!v) return wrong("not a number: " + std::string(parts[i]));
            values.push_back(*v);
        }
        if (what == "water") {
            if (values.size() != 1) return wrong("water <height>");
            pen.water = values[0];
        } else if (what == "air") {
            if (values.size() != 2 || values[0] < 0 || values[1] < values[0]) return wrong("air <low> <high>");
            pen.low = values[0], pen.high = values[1];
        } else if (what == "gate" || what == "food" || what == "wallow" || what == "climb") {
            if (values.size() != 2) return wrong(std::string(what) + " <x> <z>");
            const Spot spot{values[0], values[1]};
            if (what == "gate") pen.gate = spot;
            else if (what == "wallow") pen.wallow = spot;
            else if (what == "climb") pen.climb = spot;
            else pen.food.push_back(spot);
        } else if (what == "inside" || what == "solid") {
            if (values.size() < 6 || values.size() % 2 != 0 || values.size() > 512) return wrong("an outline is three x z pairs or more");
            Outline outline;
            for (std::size_t i = 0; i < values.size(); i += 2) outline.push_back({values[i], values[i + 1]});
            if (what == "inside") pen.inside = std::move(outline);
            else pen.solid.push_back(std::move(outline));
        } else {
            return wrong("unknown: " + std::string(what));
        }
    }
    for (const Pen &pen : pens) {
        if (pen.count > 0 && pen.inside.empty()) {
            problem = "pen " + pen.name + " has no outline";
            return std::nullopt;
        }
    }
    return pens;
}

std::optional<Ground> Ground::from_pack(std::span<const std::uint8_t> pack) {
    const auto collision = entry(pack, 5);
    const auto floor = collision ? entry(*collision, 1) : std::nullopt;
    if (!floor || floor->size() < 0x28 || word(*floor, 0) != 0x53544948u /* HITS */) return std::nullopt;
    // The triangles are the file's last part.
    const std::size_t start = std::size_t{8} + word(*floor, 0x24), end = std::min<std::size_t>(word(*floor, 4), floor->size());
    if (start >= end) return std::nullopt;
    Ground ground;
    ground.cells_.resize(static_cast<std::size_t>(kGroundCells * kGroundCells));
    for (std::size_t at = start; at + kTriangleBytes <= end; at += kTriangleBytes) {
        Triangle t;
        for (std::size_t i = 0; i < 9; ++i) t.corner[i] = std::bit_cast<float>(word(*floor, at + 4 + i * 4));
        for (std::size_t i = 0; i < 4; ++i) t.plane[i] = std::bit_cast<float>(word(*floor, at + 40 + i * 4));
        if (!(t.plane[1] > 0.05f)) continue; // on its edge, or upside down
        const auto index = static_cast<std::uint32_t>(ground.triangles_.size());
        const auto [x0, x1] = std::minmax({t.corner[0], t.corner[3], t.corner[6]});
        const auto [z0, z1] = std::minmax({t.corner[2], t.corner[5], t.corner[8]});
        for (int x = ground_cell(x0); x <= ground_cell(x1); ++x) {
            for (int z = ground_cell(z0); z <= ground_cell(z1); ++z) ground.cells_[static_cast<std::size_t>(x * kGroundCells + z)].push_back(index);
        }
        ground.triangles_.push_back(t);
    }
    return ground;
}

std::optional<Ground::Point> Ground::at(float x, float z) const {
    std::optional<Point> best;
    for (const std::uint32_t index : cells_[static_cast<std::size_t>(ground_cell(x) * kGroundCells + ground_cell(z))]) {
        const Triangle &t = triangles_[index];
        bool left = false, right = false;
        for (std::size_t i = 0; i < 3; ++i) {
            const std::size_t a = i * 3, b = (i + 1) % 3 * 3;
            const float side = (t.corner[b] - t.corner[a]) * (z - t.corner[a + 2]) - (t.corner[b + 2] - t.corner[a + 2]) * (x - t.corner[a]);
            (side > 0 ? left : right) |= std::fabs(side) > 0.5f;
        }
        if (left && right) continue;
        const float y = -(t.plane[0] * x + t.plane[2] * z + t.plane[3]) / t.plane[1];
        if (!best || y > best->y) best = Point{y, std::hypot(t.plane[0], t.plane[2]) / t.plane[1]};
    }
    return best;
}

float outside_by(const Outline &outline, float x, float z) {
    float nearest = std::numeric_limits<float>::max();
    bool in = false;
    for (std::size_t i = 0, j = outline.size() - 1; i < outline.size(); j = i++) {
        const Spot a = outline[j], b = outline[i];
        const float dx = b.x - a.x, dz = b.z - a.z, length = dx * dx + dz * dz;
        const float t = length > 0 ? std::clamp(((x - a.x) * dx + (z - a.z) * dz) / length, 0.0f, 1.0f) : 0.0f;
        nearest = std::min(nearest, std::hypot(a.x + dx * t - x, a.z + dz * t - z));
        if ((a.z > z) != (b.z > z) && x < dx * (z - a.z) / dz + a.x) in = !in;
    }
    return in ? -nearest : nearest;
}

Yard::Yard(const Pen &pen, const Ground &ground) {
    Spot top{-1e9f, -1e9f};
    low_ = {1e9f, 1e9f};
    for (const Spot &p : pen.inside) {
        low_ = {std::min(low_.x, p.x), std::min(low_.z, p.z)};
        top = {std::max(top.x, p.x), std::max(top.z, p.z)};
    }
    if (pen.inside.empty() || top.x - low_.x > 6000.0f || top.z - low_.z > 6000.0f) return;
    wide_ = static_cast<int>((top.x - low_.x) / kCell) + 2;
    deep_ = static_cast<int>((top.z - low_.z) / kCell) + 2;
    const auto cell = [&](int i, int j) { return static_cast<std::size_t>(i * deep_ + j); };
    room_.resize(static_cast<std::size_t>(wide_ * deep_));
    std::vector<char> bad(room_.size());
    for (int i = 0; i < wide_; ++i) {
        for (int j = 0; j < deep_; ++j) {
            const float x = low_.x + kCell * static_cast<float>(i), z = low_.z + kCell * static_cast<float>(j);
            float room = -outside_by(pen.inside, x, z);
            for (const Outline &solid : pen.solid) room = std::min(room, outside_by(solid, x, z));
            if (pen.gate) room = std::min(room, std::hypot(x - pen.gate->x, z - pen.gate->z) - kGateRoom);
            room_[cell(i, j)] = room;
            if (room <= 0) continue;
            const auto floor = ground.at(x, z);
            bad[cell(i, j)] = !floor || floor->slope > kSteepest || (pen.water && floor->y < *pen.water - kDeepest);
        }
    }
    constexpr int kReach = 10; // no animal needs more room than that
    for (int i = 0; i < wide_; ++i) {
        for (int j = 0; j < deep_; ++j) {
            if (!bad[cell(i, j)]) continue;
            for (int a = std::max(0, i - kReach); a <= std::min(wide_ - 1, i + kReach); ++a) {
                for (int b = std::max(0, j - kReach); b <= std::min(deep_ - 1, j + kReach); ++b) {
                    const float away = kCell * (std::hypot(static_cast<float>(a - i), static_cast<float>(b - j)) - 0.5f);
                    room_[cell(a, b)] = std::min(room_[cell(a, b)], away);
                }
            }
        }
    }
}

float Yard::room(float x, float z) const {
    const float u = (x - low_.x) / kCell, v = (z - low_.z) / kCell;
    if (!(u >= 0) || !(v >= 0) || u >= static_cast<float>(wide_ - 1) || v >= static_cast<float>(deep_ - 1)) return -1.0f;
    const int i = static_cast<int>(u), j = static_cast<int>(v);
    const float fu = u - static_cast<float>(i), fv = v - static_cast<float>(j);
    const auto at = [&](int a, int b) { return room_[static_cast<std::size_t>(a * deep_ + b)]; };
    return (at(i, j) * (1 - fv) + at(i, j + 1) * fv) * (1 - fu) + (at(i + 1, j) * (1 - fv) + at(i + 1, j + 1) * fv) * fu;
}

} // namespace mhf::mhfu::ranch
