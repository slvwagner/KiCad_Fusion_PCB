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
//
// Exit: 0 done, 2 refused or failed (the report says why).  The report names
// the sha256 of every input file it read.

#include <chrono>
#include <filesystem>
#include <fstream>
#include <iostream>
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
                        {"net", zone->GetNetname().ToStdString()},
                        {"layer", board.GetLayerName(layer).ToStdString()},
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
        if (op != "fill")
            throw std::runtime_error("Unknown op: " + op);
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
            tools.DeactivateTool();
        }
        report["zones"] = zoneDigest(*board);
        report["after"] = {{"unconnected", board->GetConnectivity()->GetUnconnectedCount(false)}};
        if (request.value("save", true))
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
    std::ofstream(reportPath) << report.dump(2) << '\n';
    return code;
}
