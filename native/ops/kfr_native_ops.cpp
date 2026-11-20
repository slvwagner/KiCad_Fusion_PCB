// KiCad operations run headless on a board, outside the router adapter.
//
//   kfr_native_ops INPUT.kicad_pcb REQUEST.json OUTPUT.kicad_pcb REPORT.json
//
// Links the real pcbnew objects (pcbnew_kiface_objects) the way KiCad's own
// qa_pcbnew_tools does -- not the router adapter's QA scaffolding, whose
// mocks.cpp stubs part of ZONE_FILLER (docs/findings.md, 2026-11-20).
//
// Ops (request "op"):
//   fill  -- refill every zone exactly as kicad-cli's --refill-zones does
//            (ZONE_FILLER_TOOL::FillAllZones headless: teardrops, then fill),
//            then rebuild connectivity.  Report: per-zone fill digest and the
//            unconnected count.  The board is saved unless "save" is false.
//   judge -- one candidate check in one process: the same refill, then
//            kicad-cli's own DRC run (pcbnew_jobs_handler.cpp JobExportDrc:
//            same engine, same handler, same report writer, every severity,
//            every track error) written to "drc" beside the report, the
//            uncapped unconnected count, and each net's copper cluster count.
//            The refilled board is saved (before the DRC adds its markers)
//            unless "save" is false.
//
// Exit: 0 done, 2 refused or failed (the report says why).  The report names
// the sha256 of every input file it read.

#include <chrono>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <set>
#include <sstream>
#include <stdexcept>

#include <wx/app.h>
#include <wx/init.h>
#include <wx/log.h>
#include <wx/filename.h>

#include <json_common.h>
#include <picosha2.h>

#include <mock_pgm_base.h>
#include <pgm_base.h>
#include <build_version.h>
#include <settings/settings_manager.h>
#include <pcbnew_settings.h>
#include <project.h>
#include <board.h>
#include <board_design_settings.h>
#include <zone.h>
#include <connectivity/connectivity_data.h>
#include <drc/drc_engine.h>
#include <pcb_io/kicad_sexpr/pcb_io_kicad_sexpr.h>
#include <tool/tool_manager.h>
#include <tools/zone_filler_tool.h>
#include <board_commit.h>
#include <drc/drc_item.h>
#include <drc/drc_report.h>
#include <drawing_sheet/ds_proxy_view_item.h>
#include <footprint.h>
#include <footprint_library_adapter.h>
#include <pad.h>
#include <pcb_marker.h>
#include <project_pcb.h>
#include <netinfo.h>
#include <ratsnest/ratsnest_data.h>
#include <string_utils.h>
#include <python/scripting/pcbnew_scripting_helpers.h>

using json = nlohmann::json;
namespace fs = std::filesystem;

#ifdef _MSC_VER
// As in the router adapter: a wx assert or the Common Controls manifest check
// opens a modal box that blocks an unattended run.  Asserts in code linked into
// this exe go to stderr; init_seg(lib) runs before the exe's own static
// initialisers (not before those of KiCad's DLLs -- route_native's window
// watch covers those).
#include <wx/debug.h>
#include <wx/sysopt.h>
#pragma warning(disable : 4073)
#pragma init_seg(lib)
static void OpsAssertToStderr(const wxString& file, int line, const wxString& func,
                              const wxString& cond, const wxString& msg)
{
    std::cerr << "wx assert: " << file.ToStdString() << ":" << line << " "
              << func.ToStdString() << ": " << cond.ToStdString() << " "
              << msg.ToStdString() << "\n";
}
static const struct OPS_HOST_SETUP
{
    OPS_HOST_SETUP()
    {
        wxSetAssertHandler(OpsAssertToStderr);
        wxSystemOptions::SetOption("msw.no-manifest-check", 1);
    }
} opsHostSetup;
#endif


static std::string sha256File(const fs::path& path)
{
    std::ifstream in(path, std::ios::binary);
    std::vector<unsigned char> bytes((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    return picosha2::hash256_hex_string(bytes);
}


static json inputRecord(const fs::path& path)
{
    if (!fs::exists(path))
        return nullptr;
    return {{"path", path.string()}, {"sha256", sha256File(path)}};
}


static json zoneDigest(BOARD& board)
{
    json zones = json::array();
    for (ZONE* zone : board.Zones())
    {
        for (PCB_LAYER_ID layer : zone->GetLayerSet().Seq())
        {
            json row = {{"uuid", zone->m_Uuid.AsStdString()},
                        {"net", std::string(TO_UTF8(zone->GetNetname()))},
                        {"layer", std::string(TO_UTF8(board.GetLayerName(layer)))},
                        {"rule_area", zone->GetIsRuleArea()},
                        {"teardrop", zone->IsTeardropArea()}};
            if (!zone->HasFilledPolysForLayer(layer))
            {
                row["filled"] = false;
                zones.push_back(row);
                continue;
            }
            std::shared_ptr<SHAPE_POLY_SET> polys = zone->GetFilledPolysList(layer);
            std::ostringstream points;
            for (auto it = polys->CIterateWithHoles(); it; ++it)
                points << it->x << ',' << it->y << ';';
            row["filled"] = true;
            row["area_nm2"] = polys->Area();
            row["outlines"] = polys->OutlineCount();
            row["vertices"] = polys->FullPointCount();
            row["points_sha256"] = picosha2::hash256_hex_string(points.str());
            zones.push_back(row);
        }
    }
    return zones;
}


// net name -> number of separate copper clusters among its pads, walked over
// the engine's own connectivity exactly as the Python worker's "clusters" op
// does (connected items plus connected pads, from every pad not yet reached).
static json netClusters(BOARD& board)
{
    auto conn = board.GetConnectivity();
    std::map<std::string, std::vector<PAD*>> padsByNet;
    for (FOOTPRINT* fp : board.Footprints())
        for (PAD* pad : fp->Pads())
            if (pad->GetNetCode() > 0)
                // UTF-8, as the Python worker's names are: ToStdString goes
                // through the C locale and loses or mangles non-ASCII names
                padsByNet[std::string(TO_UTF8(pad->GetNetname()))].push_back(pad);
    json out = json::object();
    for (const auto& [net, pads] : padsByNet)
    {
        if (pads.size() < 2)
        {
            out[net] = pads.empty() ? 0 : 1;
            continue;
        }
        std::set<std::string> seen;
        int count = 0;
        for (PAD* pad : pads)
        {
            if (!seen.insert(pad->m_Uuid.AsStdString()).second)
                continue;
            ++count;
            std::vector<const BOARD_CONNECTED_ITEM*> stack{pad};
            while (!stack.empty())
            {
                const BOARD_CONNECTED_ITEM* item = stack.back();
                stack.pop_back();
                std::vector<BOARD_CONNECTED_ITEM*> reached = conn->GetConnectedItems(item);
                for (PAD* other : conn->GetConnectedPads(item))
                    reached.push_back(other);
                for (BOARD_CONNECTED_ITEM* other : reached)
                    if (seen.insert(other->m_Uuid.AsStdString()).second)
                        stack.push_back(other);
            }
        }
        out[net] = count;
    }
    return out;
}


// net name -> number of missing connections the ratsnest holds for it.  The
// count the DRC report's unconnected list would give per net if it were not
// capped at 499 rows and if its rows named repeatable items (docs/findings.md).
static json openEdges(BOARD& board)
{
    auto conn = board.GetConnectivity();
    conn->RecalculateRatsnest();
    json out = json::object();
    for (NETINFO_ITEM* net : board.GetNetInfo())
    {
        if (net->GetNetCode() <= 0)
            continue;
        RN_NET* rn = conn->GetRatsnestForNet(net->GetNetCode());
        if (rn && !rn->GetEdges().empty())
            out[std::string(TO_UTF8(net->GetNetname()))] = rn->GetEdges().size();
    }
    return out;
}


// kicad-cli's DRC run, step for step (PCBNEW_JOBS_HANDLER::JobExportDrc without
// the schematic parity option): libraries loaded, the drawing sheet set, the
// violation handler adding markers through a commit, exclusions recorded,
// RunTests with every track error, exclusions resolved, and KiCad's own
// report writer with every severity -- so the JSON has kicad-cli's shape.
static void runDrc(BOARD& board, TOOL_MANAGER& tools, const fs::path& drcPath, json& report)
{
    FOOTPRINT_LIBRARY_ADAPTER* adapter = PROJECT_PCB::FootprintLibAdapter(board.GetProject());
    adapter->AsyncLoad();
    adapter->BlockUntilLoaded();
    std::shared_ptr<DRC_ENGINE> engine = board.GetDesignSettings().m_DRCEngine;
    auto sheet = std::make_unique<DS_PROXY_VIEW_ITEM>(pcbIUScale, &board.GetPageSettings(), board.GetProject(),
                                                      &board.GetTitleBlock(), &board.GetProperties());
    sheet->SetSheetName(std::string());
    sheet->SetSheetPath(std::string());
    sheet->SetIsFirstPage(true);
    sheet->SetFileName(TO_UTF8(board.GetFileName()));
    wxString variant = board.GetCurrentVariant();
    sheet->SetVariantName(TO_UTF8(variant));
    sheet->SetVariantDesc(TO_UTF8(board.GetVariantDescription(variant)));
    engine->SetDrawingSheet(sheet.get());
    BOARD_COMMIT commit(&tools);
    engine->SetViolationHandler(
            [&](const std::shared_ptr<DRC_ITEM>& aItem, const VECTOR2I& aPos, int aLayer,
                const std::function<void(PCB_MARKER*)>& aPathGenerator)
            {
                PCB_MARKER* marker = new PCB_MARKER(aItem, aPos, aLayer);
                aPathGenerator(marker);
                commit.Add(marker);
            });
    board.RecordDRCExclusions();
    board.DeleteMARKERs(true, true);
    engine->RunTests(EDA_UNITS::MM, true, false);
    engine->ClearViolationHandler();
    commit.Push(_("DRC"), SKIP_UNDO | SKIP_SET_DIRTY);
    board.ResolveDRCExclusions(false);
    engine->SetDrawingSheet(nullptr);
    auto markers = std::make_shared<DRC_ITEMS_PROVIDER>(&board, MARKER_BASE::MARKER_DRC,
                                                        MARKER_BASE::MARKER_DRAWING_SHEET);
    auto ratsnest = std::make_shared<DRC_ITEMS_PROVIDER>(&board, MARKER_BASE::MARKER_RATSNEST);
    auto parity = std::make_shared<DRC_ITEMS_PROVIDER>(&board, MARKER_BASE::MARKER_PARITY);
    const int all = RPT_SEVERITY_ERROR | RPT_SEVERITY_WARNING | RPT_SEVERITY_EXCLUSION;
    markers->SetSeverities(all);
    ratsnest->SetSeverities(all);
    parity->SetSeverities(all);
    DRC_REPORT writer(&board, EDA_UNITS::MM, markers, ratsnest, parity);
    if (!writer.WriteJsonReport(wxString::FromUTF8(drcPath.string())))
        throw std::runtime_error("The DRC report could not be written");
    report["drc"] = {{"path", drcPath.string()}, {"sha256", sha256File(drcPath)},
                     {"violations", markers->GetCount()}, {"unconnected_items", ratsnest->GetCount()}};
}


int main(int argc, char** argv)
{
    if (argc != 5)
    {
        std::cerr << "Usage: kfr_native_ops INPUT.kicad_pcb REQUEST.json OUTPUT.kicad_pcb REPORT.json\n";
        return 2;
    }
    const fs::path input(argv[1]), requestPath(argv[2]), output(argv[3]), reportPath(argv[4]);
    if (fs::exists(output) || fs::exists(reportPath))
    {
        std::cerr << "Output exists; refusing to overwrite\n";
        return 2;
    }
    json report = {{"schema_version", 1}, {"engine", "kfr_native_ops"}};
    int code = 2;
    bool ok = false;
    try
    {
        if (fs::weakly_canonical(input) == fs::weakly_canonical(output))
            throw std::runtime_error("Source overwrite rejected");
        json request;
        std::ifstream(requestPath) >> request;
        const std::string op = request.value("op", "");
        report["op"] = op;
        fs::path project = input, rules = input, local = input;
        project.replace_extension(".kicad_pro");
        rules.replace_extension(".kicad_dru");
        local.replace_extension(".kicad_prl");
        report["inputs"] = {{"board", inputRecord(input)}, {"project", inputRecord(project)},
                            {"rules", inputRecord(rules)}, {"local_settings", inputRecord(local)},
                            {"request", inputRecord(requestPath)}};
        if (op != "fill" && op != "judge")
            throw std::runtime_error("Unknown op: " + op);
        const bool judging = op == "judge";
        fs::path drcPath = reportPath;
        drcPath.replace_extension(".drc.json");
        if (judging && fs::exists(drcPath))
            throw std::runtime_error("Output exists: " + drcPath.string());
        if (!fs::exists(project))
            throw std::runtime_error("Matching project is required");

        SetPgm(new MOCK_PGM_BASE());
        wxApp::SetInstance(new wxAppConsole);
        wxInitializer wx;
        if (!wx.IsOk())
            throw std::runtime_error("wx initialization failed");
        wxLog::SetActiveTarget(new wxLogStderr());
        Pgm().InitPgm(true, true, true);
        std::unique_ptr<BOARD> board;
        // torn down on every path, the board's project first (the settings
        // manager owns it), so a failure still ends cleanly and writes a report
        struct TEARDOWN
        {
            std::unique_ptr<BOARD>& board;
            ~TEARDOWN()
            {
                try
                {
                    if (board) board->SetProject(nullptr);
                    board.reset();
                    Pgm().Destroy();
                }
                catch (...) {}
            }
        } teardown{board};
        report["kicad_version"] = GetMajorMinorPatchVersion().ToStdString();
        Pgm().GetSettingsManager().RegisterSettings(new PCBNEW_SETTINGS, false);
        Pgm().GetSettingsManager().Load();

        // kicad-cli's own loader (pcbnew_scripting_helpers.cpp LoadBoard): the
        // project, drawing sheet, user layer names, DRC engine with the
        // project's rules, exclusions, connectivity, net classes and component
        // classes -- in KiCad's order, not a hand-made copy of it
        wxString reason;
        board.reset(LoadBoard(wxString::FromUTF8(input.string()), PCB_IO_MGR::KICAD_SEXP, true, &reason));
        if (!board)
            throw std::runtime_error("Board load failed: " + reason.ToStdString());
        if (!board->GetProject())
            throw std::runtime_error("Project load failed");
        board->GetProject()->SetReadOnly();
        report["rules_valid"] = board->GetDesignSettings().m_DRCEngine->RulesValid();
        report["before"] = {{"unconnected", board->GetConnectivity()->GetUnconnectedCount(false)}};

        // kicad-cli's own fill (pcbnew_jobs_handler.cpp JobExportDrc):
        // a bare tool manager, ZONE_FILLER_TOOL, FillAllZones headless
        {
            TOOL_MANAGER tools;
            tools.SetEnvironment(board.get(), nullptr, nullptr, nullptr, nullptr);
            tools.RegisterTool(new ZONE_FILLER_TOOL);
            auto began = std::chrono::steady_clock::now();
            tools.GetTool<ZONE_FILLER_TOOL>()->FillAllZones(nullptr, nullptr, true);
            board->BuildConnectivity();
            report["fill_ms"] = std::chrono::duration<double, std::milli>(
                    std::chrono::steady_clock::now() - began).count();
            report["after"] = {{"unconnected", board->GetConnectivity()->GetUnconnectedCount(false)}};
            if (judging)
            {
                // saved now: the refilled board, before the DRC adds its markers
                if (request.value("save", true))
                {
                    fs::path partial = output;
                    partial += ".partial";
                    PCB_IO_KICAD_SEXPR io;
                    io.SaveBoard(wxString::FromUTF8(partial.string()), board.get(), nullptr);
                    fs::rename(partial, output);
                    report["output"] = inputRecord(output);
                }
                report["unconnected"] = board->GetConnectivity()->GetUnconnectedCount(false);
                report["clusters"] = netClusters(*board);
                report["open_edges"] = openEdges(*board);
                auto drcBegan = std::chrono::steady_clock::now();
                runDrc(*board, tools, drcPath, report);
                report["drc_ms"] = std::chrono::duration<double, std::milli>(
                        std::chrono::steady_clock::now() - drcBegan).count();
            }
            tools.DeactivateTool();
        }
        if (!judging)
            report["zones"] = zoneDigest(*board);
        if (!judging && request.value("save", true))
        {
            // to a temporary name first: a save that fails halfway must not
            // leave a truncated board under the output name
            fs::path partial = output;
            partial += ".partial";
            PCB_IO_KICAD_SEXPR io;
            io.SaveBoard(wxString::FromUTF8(partial.string()), board.get(), nullptr);
            fs::rename(partial, output);
            report["output"] = inputRecord(output);
        }
        ok = true;
    }
    catch (const std::exception& error)
    {
        report["error"] = error.what();
    }
    catch (const IO_ERROR& error)
    {
        report["error"] = error.What().ToStdString();
    }
    catch (...)
    {
        report["error"] = "unknown exception";
    }
    // exit 0 only when the op and its teardown both finished
    code = ok && !report.contains("error") ? 0 : 2;
    report["exit"] = code;
    // a byte that is not UTF-8 is replaced, not thrown: the report is written
    // whatever a name or an engine message contained
    std::ofstream(reportPath) << report.dump(2, ' ', false, json::error_handler_t::replace) << '\n';
    return code;
}
