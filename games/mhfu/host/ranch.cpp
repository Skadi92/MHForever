#include "ranch.hpp"

#include "mhfu_region_data.hpp" // generated from this release's regions/<disc>/symbols.toml [data]
#include "ranch_animals.hpp"
#include "ranch_logic.hpp"

#include "mhf/psp/abi.hpp"
#include "mhf/psp/runtime.hpp"

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <span>
#include <string>
#include <utility>
#include <vector>

namespace mhf::mhfu {
namespace {

namespace region = psp::generated::mhfu_region_data;
using psp::Context;
using psp::Runtime;

constexpr bool kMapped = region::mh_ranch_doors && region::mh_ranch_stage && region::mh_ranch_first_pack && region::mh_ranch_music && region::mh_game_sys && region::mh_text_manager_ptr;
constexpr bool kGuideMapped = region::mh_text_get && region::mh_guide_colon_text && region::mh_font_ptr && region::mh_font_print_at &&
                              region::mh_font_text_width && region::mh_guide_format && region::mh_guide_box && region::mh_guide_button;

constexpr std::uint16_t kVillage = 139, kFarm = 46;
constexpr std::uint16_t kHost = 216;                  // the quest stage the ranch is opened as
constexpr std::uint16_t kFarmToVillage = 9;           // the town's door that arrives before the Farm's
constexpr std::uint32_t kCurrentStage = 0x6AF0E;      // u16 in GameSys
constexpr std::uint32_t kTownDoor = 0x24;             // the door being taken, in the town's state
constexpr std::uint32_t kStageId = 0x288;             // u16 in the stage manager, whose first word is the stage
constexpr std::uint32_t kStageInfo = 0x28;            // in a stage's vtable: its info
constexpr std::uint32_t kInfoPoints = 0x10, kInfoExitCount = 0x3D, kInfoPointCount = 0x3E, kInfoSoundCount = 0x3F, kInfoObjectCount = 0x40;
constexpr std::uint32_t kStageRender = 0x48;          // in the vtable: what it draws: u16 and u16 counts, then the two lists
constexpr std::uint32_t kRenderMoving = 2, kRenderScenery = 4, kRenderMovingList = 8;
constexpr std::uint32_t kEntryReference = 2;          // u8 in an entry of a list: what is less opaque is not drawn
constexpr std::uint32_t kFades = 4;                   // the scenery's mesh where one ground fades over another
constexpr std::uint32_t kSquare = 0x8000, kTriangle = 0x1000;
constexpr char kName[] = "Ranch"; // the same word in the game's five languages

struct State {
    std::vector<std::uint8_t> pack;
    ranch::OwnDoor door;
    std::uint32_t points = 0, name = 0, water = 0;
    bool chosen = false; // Triangle at the Farm's door, this frame
    bool ranch = false;  // the host stage loaded, or about to be, is the ranch
};
State state;

std::uint32_t call(Runtime &rt, const Context &ctx, std::uint32_t function, std::initializer_list<std::uint32_t> args) {
    Context c = ctx;
    std::size_t k = 4;
    for (const std::uint32_t a : args) c.gpr[k++] = a;
    rt.call(c, function);
    return c.gpr[2];
}

// A door of the village to the Farm.
bool farm_door(Runtime &rt, std::uint32_t door) {
    const auto &m = rt.memory();
    const std::uint32_t sys = m.load32(*region::mh_game_sys);
    return m.contains(door, ranch::kDoorBytes) && m.load16(door) == kFarm && m.contains(sys, kCurrentStage + 2) && m.load16(sys + kCurrentStage) == kVillage;
}

// The hunter is at a door (s2) and the game tests the buttons (a0). Triangle becomes Square, so the door opens as doors
// do, refused with the game's words when a quest is taken; the next hook says which door.
void on_buttons(Runtime &rt, Context &ctx) {
    state.chosen = (ctx.gpr[4] & (kTriangle | kSquare)) == kTriangle && farm_door(rt, ctx.gpr[18]);
    if (state.chosen) ctx.set_gpr(4, (ctx.gpr[4] & ~kTriangle) | kSquare);
}
void on_door(Runtime &, Context &ctx) { // a1 the door the warp takes
    if (!std::exchange(state.chosen, false)) return;
    ctx.set_gpr(5, state.door.index);
    state.ranch = true;
}

bool going_there(Runtime &rt) {
    const auto &m = rt.memory();
    const std::uint32_t town = m.load32(*region::mh_text_manager_ptr);
    return rt.overlay_active("_ovl_lobby_task") && m.contains(town, kTownDoor + 4) && m.load32(town + kTownDoor) == state.door.index;
}

// A file is about to be given memory: s1 the file, s2 its slot (0 the stage's pack), a2 its size.
void on_load(Runtime &rt, Context &ctx) {
    if (!state.ranch || ctx.gpr[18] != 0) return;
    if (ctx.gpr[17] != region::mh_ranch_first_pack.value_or(0) + kHost || !going_there(rt)) {
        state.ranch = false; // another place
        ranch_animals_leave();
        return;
    }
    ctx.set_gpr(6, std::max(ctx.gpr[6], static_cast<std::uint32_t>(state.pack.size())));
}

// A stage's pack is in memory and not read yet: a0 the stage manager, a1 the pack.
void on_pack(Runtime &rt, Context &ctx) {
    auto &m = rt.memory();
    const std::uint32_t stages = ctx.gpr[4], pack = ctx.gpr[5];
    if (!state.ranch || pack == 0 || m.load16(stages + kStageId) != kHost || !going_there(rt)) return;
    m.copy_in(pack, state.pack);
    ranch_animals_arrive(rt);
    // The overlay is read again each time the stage is entered, so what changes here lasts for this visit.
    const std::uint32_t stage = m.load32(stages);
    const std::uint32_t info = call(rt, ctx, m.load32(m.load32(stage) + kStageInfo), {stage});
    if (!m.contains(info, kInfoObjectCount + 1)) return;
    m.store32(info + kInfoPoints, state.points);
    m.store8(info + kInfoPointCount, 2);
    for (const std::uint32_t count : {kInfoExitCount, kInfoSoundCount, kInfoObjectCount}) m.store8(info + count, 0); // the quest stage's, at its own places
    const std::uint32_t render = call(rt, ctx, m.load32(m.load32(stage) + kStageRender), {stage});
    if (!m.contains(render, kRenderMovingList + 4)) return;
    const std::uint32_t fades = m.load32(render + kRenderScenery) + kFades * ranch::kListEntry;
    if (m.load16(render) > kFades && m.contains(fades, ranch::kListEntry)) m.store8(fades + kEntryReference, ranch::kAlphaReference);
    m.store32(render + kRenderMovingList, state.water);
    m.store16(render + kRenderMoving, ranch::water_meshes(state.pack));
}

// Which of the town's places a stage is (a1 the map, 0 the town's; a2 the stage): its music, its guide, the list of its people.
void on_index(Runtime &rt, Context &ctx) {
    if (state.ranch && ctx.gpr[5] == 0 && (ctx.gpr[6] & 0xFFFF) == kHost && rt.overlay_active("_ovl_lobby_task")) ctx.set_gpr(6, kFarm);
}

// The place's people are about to be made (s4 the stage, s6 how many): the Farm's Felynes stay at the Farm.
void on_people(Runtime &, Context &ctx) {
    if (state.ranch && (ctx.gpr[20] & 0xFFFF) == kHost) ctx.set_gpr(22, 0);
}

// The town has picked the stage's music (s0 the player): the Farm's.
void on_track(Runtime &rt, Context &ctx) {
    if constexpr (kMapped) {
        auto &m = rt.memory();
        if (!state.ranch || m.load16(m.load32(*region::mh_ranch_stage) + kStageId) != kHost) return;
        const std::uint32_t farm = *region::mh_ranch_music + kFarm * 4u;
        m.store16(ctx.gpr[16] + 0x0C, m.load16(farm));
        m.store32(ctx.gpr[16] + 0x10, m.load16(farm + 2));
    }
}

// "Select destination" looks up which of its lines can be chosen from the place it was opened at (a0, which is the second
// byte of the menu, s1). The ranch's exit is the Farm's, so the Farm's line is greyed, and choosing it would be taken for
// a change of hall, as a hall's own line is. The ranch is given a place of its own, from which every line can be chosen.
void on_destination(Runtime &rt, Context &ctx) {
    if constexpr (kMapped) {
        constexpr std::uint32_t kFromFarm = 1, kFromRanch = 15, kAllLines = 4; // 4: the game's row without a greyed line
        auto &m = rt.memory();
        if (!state.ranch || m.load16(m.load32(*region::mh_game_sys) + kCurrentStage) != kHost) return;
        if (ctx.gpr[4] != kFromFarm && ctx.gpr[4] != kFromRanch) return;
        m.store8(ctx.gpr[17] + 1, kFromRanch);
        ctx.set_gpr(4, kAllLines);
    }
}

// The action guide picks the words of a door to the village (v0 the stage): the Farm's, "Return to Pokke Village".
void on_return(Runtime &, Context &ctx) {
    if (state.ranch && ctx.gpr[2] == kHost) ctx.set_gpr(2, kFarm);
}

// The action guide has drawn a door's line (s0 the door, s2 the frame's width, s4 the cockpit): a second one below, as
// the guide draws the hall's.
void on_guide(Runtime &rt, Context &ctx) {
    if constexpr (kGuideMapped) {
        if (!farm_door(rt, ctx.gpr[16])) return;
        constexpr std::uint32_t kLineY = 0x20, kHeight = 0x10, kTextX = 0x24, kButtonX = 0x10, kTriangleSprite = 0x34, kFrameColour = 0x801D3905, kAlpha = 0x535;
        const auto &m = rt.memory();
        const std::uint32_t texts = m.load32(*region::mh_text_manager_ptr), font = m.load32(*region::mh_font_ptr), cockpit = ctx.gpr[20];
        if (texts == 0 || font == 0 || cockpit == 0) return;
        const std::uint32_t colon = call(rt, ctx, *region::mh_text_get, {texts, m.load16(*region::mh_guide_colon_text)});
        call(rt, ctx, *region::mh_font_print_at, {font, kTextX, kLineY + 2, *region::mh_guide_format, colon, state.name});
        const auto text = static_cast<std::int32_t>(call(rt, ctx, *region::mh_font_text_width, {font, state.name}));
        const std::int32_t width = std::max<std::int32_t>(static_cast<std::int16_t>(ctx.gpr[18]), (text + 4) * 7 + 0x24);
        call(rt, ctx, *region::mh_guide_box, {cockpit, 0, kLineY, static_cast<std::uint32_t>(width), kHeight, kFrameColour, 0});
        const auto alpha = static_cast<std::uint32_t>(static_cast<std::int32_t>(static_cast<std::int8_t>(m.load8(cockpit + kAlpha))));
        call(rt, ctx, *region::mh_guide_button, {cockpit, kButtonX, kLineY, kTriangleSprite, alpha, 0x14});
    }
}

} // namespace

void attach_ranch(Runtime &rt, const std::filesystem::path &given) {
    if constexpr (kMapped) {
        std::error_code ec;
        const std::filesystem::path file = std::filesystem::is_directory(given, ec) ? given / "ranch.pac" : given;
        const auto off = [&](const std::string &why) { std::fprintf(stderr, "[ranch] off: %s: %s\n", file.string().c_str(), why.c_str()); };
        std::ifstream in(file, std::ios::binary);
        if (!in) return off("cannot be read");
        state.pack.assign(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
        if (const auto problem = ranch::pack_problem(state.pack)) return off(*problem);

        constexpr std::uint32_t kPoints = 2, kBlock = 2 * ranch::kDoorBytes + kPoints * ranch::kPointBytes + ranch::kWaterBytes + sizeof kName;
        const auto block = rt.allocate_kernel_block("ranch", kBlock);
        if (!block) return off("no memory");
        auto &m = rt.memory();
        state.points = *block;
        m.copy_in(state.points, ranch::point_record({ranch::kPointDoor, ranch::kExit, ranch::kExitRadius, kFarmToVillage}));
        m.copy_in(state.points + ranch::kPointBytes, ranch::point_record({ranch::kPointItemBox, ranch::kItemBox, ranch::kItemBoxRadius, 0}));
        state.door = ranch::own_door(*region::mh_ranch_doors, state.points + kPoints * ranch::kPointBytes);
        m.copy_in(state.door.address, ranch::door_record(kHost, ranch::kEntrance));
        state.water = state.points + kPoints * ranch::kPointBytes + 2 * ranch::kDoorBytes;
        m.copy_in(state.water, ranch::water_list(state.water));
        state.name = state.water + ranch::kWaterBytes;
        for (std::uint32_t i = 0; i < sizeof kName; ++i) m.store8(state.name + i, static_cast<std::uint8_t>(kName[i]));

        attach_ranch_animals(rt, file.parent_path() / "ranch-pens.txt", state.pack);
        rt.register_hook("mh_ranch_buttons", &on_buttons);
        rt.register_hook("mh_ranch_door", &on_door);
        rt.register_hook("mh_ranch_track", &on_track);
        rt.register_hook("mh_ranch_load", &on_load);
        rt.register_hook("mh_ranch_pack", &on_pack);
        rt.register_hook("mh_ranch_index", &on_index);
        rt.register_hook("mh_ranch_destination", &on_destination);
        rt.register_hook("mh_ranch_people", &on_people);
        rt.register_hook("mh_ranch_return", &on_return);
        rt.register_hook("mh_ranch_guide", &on_guide);
        std::fprintf(stderr, "[ranch] on: %s, %zu bytes\n", file.string().c_str(), state.pack.size());
    } else {
        std::fprintf(stderr, "[ranch] off: not mapped for this release\n");
        (void)rt, (void)given;
    }
}

} // namespace mhf::mhfu
