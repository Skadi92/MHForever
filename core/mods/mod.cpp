#include "mods/mod.hpp"

#include "hash.hpp"
#include "json.hpp"
#include "mods/zip.hpp"

#include <algorithm>
#include <charconv>
#include <fstream>
#include <iterator>
#include <set>

namespace mhf::mods {
namespace fs = std::filesystem;
using launcher::Json;

namespace {

constexpr std::uint64_t kMaxFile = 64ull << 20, kMaxMod = 1024ull << 20, kMaxManifest = 4ull << 20;
constexpr std::size_t kMaxPatches = 100000, kMaxPatchBytes = 1u << 20;

bool is_id(std::string_view s) {
    return !s.empty() && s.size() <= 64 && s.front() != '.' && s.back() != '.' && std::all_of(s.begin(), s.end(), [](char c) {
        return (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' || c == '_' || c == '.';
    });
}

// A number, or text: "0x1F0", "496".
std::optional<std::uint32_t> number(const Json &j) {
    if (j.is_number()) {
        const double d = j.as_number();
        if (d < 0 || d > 4294967295.0 || d != static_cast<double>(static_cast<std::uint32_t>(d))) return std::nullopt;
        return static_cast<std::uint32_t>(d);
    }
    if (!j.is_string()) return std::nullopt;
    const std::string s = j.as_string();
    const bool hex = s.starts_with("0x") || s.starts_with("0X");
    const char *first = s.data() + (hex ? 2 : 0), *last = s.data() + s.size();
    std::uint32_t value = 0;
    const auto [end, ec] = std::from_chars(first, last, value, hex ? 16 : 10);
    if (ec != std::errc{} || end != last) return std::nullopt;
    return value;
}

// "01 FF 2a" or "01FF2A".
std::optional<std::vector<std::uint8_t>> hex_bytes(const Json &j) {
    if (!j.is_string()) return std::nullopt;
    std::vector<std::uint8_t> out;
    int high = -1;
    for (const char c : j.as_string()) {
        if (c == ' ') {
            if (high >= 0) return std::nullopt;
            continue;
        }
        const int digit = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
        if (digit < 0) return std::nullopt;
        if (high < 0) high = digit;
        else {
            out.push_back(static_cast<std::uint8_t>(high * 16 + digit));
            high = -1;
        }
    }
    if (high >= 0 || out.empty() || out.size() > kMaxPatchBytes) return std::nullopt;
    return out;
}

// Text a player reads: one line, of a sane length.
std::string line(const Json &j, std::size_t longest) {
    std::string s = j.as_string();
    std::replace_if(s.begin(), s.end(), [](char c) { return static_cast<unsigned char>(c) < 0x20; }, ' ');
    if (s.size() > longest) {
        s.resize(longest);
        while (!s.empty() && (static_cast<unsigned char>(s.back()) & 0xC0) == 0x80) s.pop_back(); // not half a character
        if (!s.empty() && static_cast<unsigned char>(s.back()) >= 0xC0) s.pop_back();
    }
    return s;
}

std::optional<std::string> read_text(const fs::path &file) {
    std::error_code ec;
    const auto size = fs::file_size(file, ec);
    if (ec || size > kMaxManifest) return std::nullopt;
    std::ifstream in(file, std::ios::binary);
    std::string text((std::istreambuf_iterator<char>(in)), {});
    if (!in && !in.eof()) return std::nullopt;
    return text;
}

bool write_file(const fs::path &file, const std::vector<std::uint8_t> &bytes) {
    std::ofstream out(file, std::ios::binary | std::ios::trunc);
    out.write(reinterpret_cast<const char *>(bytes.data()), static_cast<std::streamsize>(bytes.size()));
    out.close();
    return static_cast<bool>(out);
}

} // namespace

std::optional<Mod> parse(std::string_view text, std::string &error) {
    if (text.starts_with("\xEF\xBB\xBF")) text.remove_prefix(3); // Notepad's mark
    const auto json = Json::parse(text);
    if (!json || !json->is_object()) {
        error = "mod.json is not valid JSON.";
        return std::nullopt;
    }
    const Json &j = *json;
    if (j["format"].as_number() != 1) {
        error = j["format"].is_number() ? "This mod needs a newer MHForever." : "mod.json has no \"format\": 1.";
        return std::nullopt;
    }
    Mod mod;
    mod.id = j["id"].as_string();
    mod.name = line(j["name"], 80);
    mod.version = line(j["version"], 32);
    mod.author = line(j["author"], 80);
    mod.description = line(j["description"], 500);
    if (!is_id(mod.id)) {
        error = "mod.json needs an \"id\" made of a-z, 0-9, - and _.";
        return std::nullopt;
    }
    if (mod.name.empty()) mod.name = mod.id;
    for (const Json &g : j["games"].as_array()) {
        if (g.is_string()) mod.games.push_back(g.as_string());
    }
    if (mod.games.empty()) {
        error = "mod.json does not say which releases the mod is for (\"games\").";
        return std::nullopt;
    }
    const auto &patches = j["patches"].as_array();
    if (patches.size() > kMaxPatches) {
        error = "mod.json has too many patches.";
        return std::nullopt;
    }
    for (std::size_t i = 0; i < patches.size(); ++i) {
        const Json &p = patches[i];
        const std::string which = "Patch " + std::to_string(i + 1) + " in mod.json ";
        const bool in_file = p.has("file");
        Patch patch;
        if (in_file) patch.file = number(p["file"]);
        const auto at = number(p[in_file ? "offset" : "address"]);
        if ((in_file && !patch.file) || !at) {
            error = which + "needs a \"file\" and an \"offset\", or an \"address\".";
            return std::nullopt;
        }
        const auto from = hex_bytes(p["from"]), to = hex_bytes(p["to"]);
        if (!from || !to || from->size() != to->size()) {
            error = which + "needs \"from\" and \"to\": as many bytes in each, in hexadecimal.";
            return std::nullopt;
        }
        patch.at = *at;
        patch.from = *from;
        patch.to = *to;
        mod.patches.push_back(std::move(patch));
    }
    error.clear();
    return mod;
}

std::optional<std::uint32_t> file_number(std::string_view name) {
    std::uint32_t value = 0;
    const auto [end, ec] = std::from_chars(name.data(), name.data() + name.size(), value);
    if (ec != std::errc{} || end == name.data()) return std::nullopt;
    if (end != name.data() + name.size() && std::string_view("-_. ").find(*end) == std::string_view::npos) return std::nullopt;
    return value;
}

std::optional<Mod> load(const fs::path &folder, std::string &error) {
    const auto text = read_text(folder / "mod.json");
    if (!text) {
        error = "mod.json is missing.";
        return std::nullopt;
    }
    auto mod = parse(*text, error);
    if (!mod) return std::nullopt;
    std::error_code ec;
    for (auto it = fs::directory_iterator(folder / "files", ec); !ec && it != fs::directory_iterator(); it.increment(ec)) {
        std::error_code type;
        if (!it->is_regular_file(type)) continue;
        const std::u8string name = it->path().filename().u8string();
        const auto n = file_number(std::string_view(reinterpret_cast<const char *>(name.data()), name.size()));
        if (!n) continue;
        if (!mod->files.emplace(*n, it->path()).second) {
            error = "Two files in files/ have the number " + std::to_string(*n) + ".";
            return std::nullopt;
        }
    }
    if (mod->files.empty() && mod->patches.empty()) {
        error = "The mod changes nothing: no patches in mod.json and nothing in files/.";
        return std::nullopt;
    }
    return mod;
}

std::optional<Mod> install(const fs::path &file, const fs::path &folder, const std::string &game, std::string &error) {
    auto zip = Zip::open(file, error);
    if (!zip) return std::nullopt;
    // mod.json at the top, or in the one folder many tools wrap everything in: the nearest to the top.
    const ZipEntry *manifest = nullptr;
    const auto depth = [](const std::string &s) { return std::count(s.begin(), s.end(), '/'); };
    for (const ZipEntry &e : zip->entries()) {
        if (e.name != "mod.json" && !e.name.ends_with("/mod.json")) continue;
        if (manifest == nullptr || depth(e.name) < depth(manifest->name)) manifest = &e;
    }
    if (manifest == nullptr) {
        error = "Not a MHForever mod: there is no mod.json in the .zip.";
        return std::nullopt;
    }
    if (manifest->size > kMaxManifest) {
        error = "mod.json is too large.";
        return std::nullopt;
    }
    const auto text = zip->read(*manifest, error);
    if (!text) return std::nullopt;
    const auto parsed = parse(std::string_view(reinterpret_cast<const char *>(text->data()), text->size()), error);
    if (!parsed) return std::nullopt;
    if (std::find(parsed->games.begin(), parsed->games.end(), game) == parsed->games.end()) {
        std::string list;
        for (const auto &g : parsed->games) list += (list.empty() ? "" : ", ") + g;
        error = "This mod is for " + list.substr(0, 200) + ", not for this copy (" + game + ").";
        return std::nullopt;
    }

    std::error_code ec;
    const fs::path staged = folder / (".incoming-" + parsed->id), target = folder / parsed->id;
    const auto fail = [&](std::string why) {
        std::error_code ignored;
        fs::remove_all(staged, ignored);
        error = std::move(why);
        return std::nullopt;
    };
    fs::remove_all(staged, ec);
    fs::create_directories(staged / "files", ec);
    if (ec) return fail("Cannot write to MHForever's folder: " + ec.message());
    if (!write_file(staged / "mod.json", *text)) return fail("Cannot write to MHForever's folder. Is the disk full?");
    const std::string files = manifest->name.substr(0, manifest->name.size() - std::string_view("mod.json").size()) + "files/";
    std::uint64_t total = 0;
    std::set<std::uint32_t> seen;
    for (const ZipEntry &e : zip->entries()) {
        if (!e.name.starts_with(files)) continue;
        const std::string name = e.name.substr(files.size());
        if (name.empty() || name.find('/') != std::string::npos) continue;
        const auto n = file_number(name);
        if (!n) continue;
        if (!seen.insert(*n).second) return fail("Two files in files/ have the number " + std::to_string(*n) + ".");
        total += e.size;
        if (e.size > kMaxFile || total > kMaxMod) return fail("The mod is too large.");
        std::string why;
        const auto bytes = zip->read(e, why);
        if (!bytes) return fail(why);
        // Named by its number alone: nothing of the archive's names reaches the disk.
        if (!write_file(staged / "files" / (std::to_string(*n) + ".bin"), *bytes)) return fail("Cannot write to MHForever's folder. Is the disk full?");
    }
    std::string why;
    if (!load(staged, why)) return fail(why);

    const fs::path before = folder / (".before-" + parsed->id);
    fs::remove_all(before, ec);
    if (fs::exists(target, ec)) {
        fs::rename(target, before, ec);
        if (ec) return fail("The mod there cannot be replaced. Is the game running? (" + ec.message() + ")");
    }
    fs::rename(staged, target, ec);
    if (ec) {
        const std::string message = ec.message();
        fs::rename(before, target, ec);
        return fail("Cannot put the mod in place: " + message);
    }
    fs::remove_all(before, ec);
    return load(target, error);
}

std::string conflict(const Mod &a, const Mod &b) {
    const auto overlap = [](const Patch &p, const Patch &q) {
        return p.file == q.file && p.at < std::uint64_t{q.at} + q.to.size() && q.at < std::uint64_t{p.at} + p.to.size();
    };
    for (const auto &[n, path] : a.files) {
        if (b.files.contains(n)) return "file " + std::to_string(n);
    }
    for (const auto &[whole, parts] : {std::pair{&a, &b}, std::pair{&b, &a}}) {
        for (const Patch &p : parts->patches) {
            if (p.file && whole->files.contains(*p.file)) return "file " + std::to_string(*p.file);
        }
    }
    // Sorted, so that two mods of many patches are not compared pair by pair.
    const auto sorted = [](const Mod &m) {
        std::vector<const Patch *> v;
        for (const Patch &p : m.patches) v.push_back(&p);
        std::sort(v.begin(), v.end(), [](const Patch *p, const Patch *q) { return std::pair(p->file, p->at) < std::pair(q->file, q->at); });
        return v;
    };
    const auto x = sorted(a), y = sorted(b);
    for (std::size_t i = 0, k = 0; i < x.size() && k < y.size();) {
        if (overlap(*x[i], *y[k])) return x[i]->file ? "file " + std::to_string(*x[i]->file) : std::string("the same values of the executable");
        const auto end = [](const Patch *p) { return std::pair(p->file, p->at + std::uint64_t{p->to.size()}); };
        if (end(x[i]) < end(y[k])) ++i;
        else ++k;
    }
    return {};
}

std::array<std::uint8_t, 20> sha1(std::span<const std::uint8_t> data) {
    launcher::Sha1 h;
    h.update(data.data(), data.size());
    return h.finish();
}

void write_report(const fs::path &file, const std::map<std::string, std::string> &problems) {
    Json j(Json::Object{});
    for (const auto &[id, problem] : problems) j[id] = problem;
    std::ofstream(file, std::ios::binary | std::ios::trunc) << j.dump(true);
}

std::map<std::string, std::string> read_report(const fs::path &file) {
    std::map<std::string, std::string> out;
    if (const auto text = read_text(file)) {
        if (const auto j = Json::parse(*text); j && j->is_object()) {
            for (const auto &[id, problem] : j->as_object()) out[id] = problem.as_string();
        }
    }
    return out;
}

} // namespace mhf::mods
