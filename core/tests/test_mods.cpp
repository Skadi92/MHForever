// Mods: the manifest, the .zip reader on archives made here (and damaged ones), installing over a mod, conflicts.

#include "mods/mod.hpp"
#include "mods/zip.hpp"

#include "check.hpp"

#include <fstream>
#include <string>
#include <utility>

namespace fs = std::filesystem;
using namespace mhf::mods;

namespace {

using Files = std::vector<std::pair<std::string, std::string>>;

void le(std::string &s, std::uint32_t v, int n) {
    for (int i = 0; i < n; ++i) s.push_back(static_cast<char>(v >> (8 * i)));
}
std::uint32_t crc(const std::string &s) { return crc32(reinterpret_cast<const std::uint8_t *>(s.data()), s.size()); }

// One file's record; `packed` with `method` 8 is a raw deflate stream.
std::string make_zip(const Files &files, int method = 0, const std::string &packed = {}) {
    std::string out, central;
    for (const auto &[name, text] : files) {
        const std::string &data = method == 8 ? packed : text;
        const auto offset = static_cast<std::uint32_t>(out.size());
        std::string common;
        le(common, 20, 2); le(common, 0, 2); le(common, static_cast<std::uint32_t>(method), 2); le(common, 0, 4);
        le(common, crc(text), 4); le(common, static_cast<std::uint32_t>(data.size()), 4);
        le(common, static_cast<std::uint32_t>(text.size()), 4); le(common, static_cast<std::uint32_t>(name.size()), 2); le(common, 0, 2);
        le(out, 0x04034B50u, 4);
        out += common + name + data;
        le(central, 0x02014B50u, 4); le(central, 20, 2);
        central += common;
        le(central, 0, 2); le(central, 0, 2); le(central, 0, 2); le(central, 0, 4); le(central, offset, 4);
        central += name;
    }
    const auto at = static_cast<std::uint32_t>(out.size());
    out += central;
    le(out, 0x06054B50u, 4); le(out, 0, 4);
    le(out, static_cast<std::uint32_t>(files.size()), 2); le(out, static_cast<std::uint32_t>(files.size()), 2);
    le(out, static_cast<std::uint32_t>(central.size()), 4); le(out, at, 4); le(out, 0, 2);
    return out;
}

std::string manifest(const std::string &id, const std::string &more = "") {
    return R"({"format":1,"id":")" + id + R"(","name":"Test","games":["ULES01213"])" + more + "}";
}

} // namespace

int main() {
    const fs::path base = fs::temp_directory_path() / "mhf-test-mods";
    fs::remove_all(base);
    fs::create_directories(base);
    const fs::path zip = base / "mod.zip", mods = base / "mods";
    std::string error;
    const auto put = [&](const std::string &bytes) { std::ofstream(zip, std::ios::binary | std::ios::trunc) << bytes; };
    const auto add = [&](const std::string &game = "ULES01213") { return install(zip, mods, game, error); };

    MHF_CHECK(crc("123456789") == 0xCBF43926u);

    // The manifest.
    const auto m = parse(manifest("a-1", R"(,"patches":[{"file":7,"offset":"0x10","from":"01 ff","to":"02FE"},{"address":"0x08900000","from":"00","to":"01"}])"), error);
    MHF_CHECK(m && m->patches.size() == 2 && m->patches[0].file == 7u && m->patches[0].at == 16 && m->patches[0].to[1] == 0xFE);
    MHF_CHECK(m && !m->patches[1].file && m->patches[1].at == 0x08900000u);
    for (const std::string &bad : {std::string("{"), std::string("[]"), std::string(R"({"id":"a","games":["X"]})"), std::string(R"({"format":2,"id":"a","games":["X"]})"),
                                   manifest("../up"), manifest(""), manifest(".."), manifest("Aa"), std::string(R"({"format":1,"id":"a"})"),
                                   manifest("a", R"(,"patches":[{"file":7,"offset":0,"from":"01","to":"0203"}])"),
                                   manifest("a", R"(,"patches":[{"file":-1,"offset":0,"from":"01","to":"02"}])"),
                                   manifest("a", R"(,"patches":[{"offset":0,"from":"01","to":"02"}])"),
                                   manifest("a", R"(,"patches":[{"address":1,"from":"0x","to":"02"}])")}) {
        error.clear();
        MHF_CHECK(!parse(bad, error) && !error.empty());
    }
    MHF_CHECK(file_number("12.bin") == 12u && file_number("0012-name.tmh") == 12u && file_number("12") == 12u);
    MHF_CHECK(!file_number("a12.bin") && !file_number("12a.bin") && !file_number("") && !file_number("99999999999.bin"));

    // Installing: the wrapping folder is dropped, only numbered files are taken, by number.
    put(make_zip({{"My mod/mod.json", manifest("one")}, {"My mod/files/5-sword.bin", "hello"}, {"My mod/files/../../evil.bin", "x"},
                  {"../evil.bin", "x"}, {"My mod/readme.txt", "x"}}));
    auto one = add();
    MHF_CHECK(one && one->files.size() == 1 && one->files.contains(5) && one->files.at(5) == mods / "one" / "files" / "5.bin");
    MHF_CHECK(!fs::exists(base / "evil.bin") && !fs::exists(mods / "one" / "readme.txt") && !fs::exists(mods / ".incoming-one"));
    // A deflated file ("hello" in a fixed block), over the one there.
    const std::string packed("\xCB\x48\xCD\xC9\xC9\x07\x00", 7);
    put(make_zip({{"x", "hello"}}, 8, packed));
    auto z = Zip::open(zip, error);
    MHF_CHECK(z && z->entries().size() == 1);
    const auto hello = z ? z->read(z->entries()[0], error) : std::nullopt;
    MHF_CHECK(hello && std::string(hello->begin(), hello->end()) == "hello");
    put(make_zip({{"mod.json", manifest("one")}, {"files/6.bin", "new"}}));
    one = add();
    MHF_CHECK(one && one->files.size() == 1 && one->files.contains(6));
    // Refused, and the mod there stays.
    MHF_CHECK(!add("ULUS10391") && error.find("ULES01213") != std::string::npos);
    put(make_zip({{"mod.json", manifest("one")}}));
    MHF_CHECK(!add());
    put(make_zip({{"mod.json", manifest("one")}, {"files/6.bin", "a"}, {"files/06.bin", "b"}}));
    MHF_CHECK(!add());
    put(make_zip({{"readme.txt", "x"}}));
    MHF_CHECK(!add());
    put("not a zip, but long enough to look for the end record");
    MHF_CHECK(!add());
    // Every cut and every changed byte of a good archive is refused or read, never worse.
    const std::string good = make_zip({{"mod.json", manifest("fuzz")}, {"files/6.bin", "abc"}});
    for (std::size_t i = 0; i < good.size(); ++i) {
        put(good.substr(0, i));
        MHF_CHECK(!add());
        std::string changed = good;
        changed[i] = static_cast<char>(changed[i] ^ 0xFF);
        put(changed);
        (void)add();
    }
    for (std::size_t i = 0; i < packed.size(); ++i) {
        std::string changed = packed;
        changed[i] = static_cast<char>(changed[i] ^ 0x5A);
        put(make_zip({{"x", "hello"}}, 8, changed));
        if (auto f = Zip::open(zip, error)) MHF_CHECK(!f->read(f->entries()[0], error) || i + 1 == packed.size());
    }
    const auto kept = load(mods / "one", error);
    MHF_CHECK(kept && kept->files.contains(6));

    // Conflicts.
    const auto with = [&](const std::string &patches) { return *parse(manifest("p", R"(,"patches":[)" + patches + "]"), error); };
    const Mod p1 = with(R"({"file":6,"offset":0,"from":"0000","to":"0101"})"), p2 = with(R"({"file":6,"offset":1,"from":"00","to":"01"})"),
              p3 = with(R"({"file":6,"offset":2,"from":"00","to":"01"},{"address":5,"from":"00","to":"01"})");
    MHF_CHECK(conflict(*kept, p3) == "file 6" && conflict(p1, p2) == "file 6" && conflict(p2, p1) == "file 6");
    MHF_CHECK(conflict(p1, p3).empty() && conflict(p3, p2).empty() && !conflict(p3, p3).empty());

    write_report(base / "report.json", {{"one", ""}, {"two", "No \"file\""}});
    MHF_CHECK(read_report(base / "report.json").at("two") == "No \"file\"" && read_report(base / "none").empty());
    fs::remove_all(base);
    return mhf::test::finish("mods");
}
