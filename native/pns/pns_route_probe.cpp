// SPDX-License-Identifier: GPL-3.0-or-later
// Experimental adapter for KiCad 10.0.6's native PNS engine.
// Item conversion follows pcbnew/router/pns_kicad_iface.cpp (CERN/KiCad developers).
// Routing algorithms and rule resolution remain upstream, unmodified.
#include <filesystem>
#include <fstream>
#include <iostream>
#include <chrono>
#include <map>
#include <set>
#include <stdexcept>
#include <wx/init.h>
#include <wx/log.h>
#include <json_common.h>          // not <nlohmann/json.hpp>: on Windows kicommon.dll exports the json instances; a second copy fails the link (LNK2005, measured)
#include <pgm_base.h>
#include <settings/settings_manager.h>
#include <project.h>
#include <board.h>
#include <board_design_settings.h>
#include <footprint.h>
#include <pad.h>
#include <pcb_track.h>
#include <pcb_io/kicad_sexpr/pcb_io_kicad_sexpr.h>
#include <drc/drc_engine.h>
#include <router/pns_router.h>
#include <router/pns_kicad_iface.h>
#include <router/pns_node.h>
#include <router/pns_segment.h>
#include <router/pns_via.h>
#include <router/pns_routing_settings.h>
#include <router/pns_placement_algo.h>
#include <router/pns_optimizer.h>
#include <router/pns_line.h>

using json = nlohmann::json;
namespace fs = std::filesystem;

#ifdef _MSC_VER
// Two wx paths open a modal box that blocks an unattended run until someone
// clicks it.  A wx assert opens "wxWidgets Debug Alert" (measured: one fires
// during KiCad's static property registration in the code linked into this
// exe, before main); it is printed to stderr instead, as a console build does
// on Linux.  init_seg(lib) runs this before the exe's own user-level static
// initialisers -- not before those of KiCad's DLLs (kicommon.dll and others),
// which run when the DLL loads; an assert there would still use wx's default.
#include <wx/debug.h>
#include <wx/sysopt.h>
#pragma warning(disable : 4073)
#pragma init_seg(lib)
static void ProbeAssertToStderr(const wxString& file, int line, const wxString& func,
                                const wxString& cond, const wxString& msg)
{
    std::cerr << "wx assert: " << file.ToStdString() << ":" << line << " "
              << func.ToStdString() << ": " << cond.ToStdString() << " "
              << msg.ToStdString() << "\n";
}
static const struct PROBE_ASSERT_HANDLER
{
    PROBE_ASSERT_HANDLER()
    {
        wxSetAssertHandler(ProbeAssertToStderr);
        // wxInitializer otherwise opens a modal "no Common Controls v6
        // manifest" warning (measured); a console adapter uses no controls.
        wxSystemOptions::SetOption("msw.no-manifest-check", 1);
    }
} probeAssertHandler;
#endif

class PROBE_IFACE : public PNS_KICAD_IFACE_BASE
{
public:
    std::set<std::string> movable;
    std::vector<std::unique_ptr<BOARD_ITEM>> retired;
    json changes = json::array();
    int GetNetCode(PNS::NET_HANDLE net) const override
    { return net ? static_cast<NETINFO_ITEM*>(net)->GetNetCode() : 0; }
    wxString GetNetName(PNS::NET_HANDLE net) const override
    { return net ? static_cast<NETINFO_ITEM*>(net)->GetNetname() : wxString(); }
    void check(PNS::ITEM* item)
    {
        if (!movable.count(GetNetName(item->Net()).ToStdString()))
            throw std::runtime_error("PNS attempted to alter a protected net");
        if (item->Kind() != PNS::ITEM::SEGMENT_T && item->Kind()!=PNS::ITEM::VIA_T)
            throw std::runtime_error("Unsupported PNS item kind: "+std::to_string(int(item->Kind())));
        if (item->Parent() && item->Parent()->IsLocked())
            throw std::runtime_error("PNS attempted to alter a locked item");
        if ((item->Parent() && item->Parent()->GetParentGroup()) ||
            (item->GetSourceItem() && item->GetSourceItem()->GetParentGroup()))
            throw std::runtime_error("Grouped-track edits are outside this prototype's scope");
    }
    void assign(PCB_TRACK* track, PNS::ITEM* item)
    {
        auto* segment = static_cast<PNS::SEGMENT*>(item);
        track->SetStart(segment->Seg().A);
        track->SetEnd(segment->Seg().B);
        track->SetWidth(segment->Width());
        track->SetLayer(GetBoardLayerFromPNSLayer(segment->Layers().Start()));
        track->SetNet(static_cast<NETINFO_ITEM*>(item->Net()));
    }
    void AddItem(PNS::ITEM* item) override
    {
        // PNS reports the collision hole separately. Its physical drill is
        // serialized with the owning VIA, as in KiCad's createBoardItem path.
        if (item->Kind()==PNS::ITEM::HOLE_T)
        {
            if (!item->ParentPadVia() || item->ParentPadVia()->Kind()!=PNS::ITEM::VIA_T)
                throw std::runtime_error("Unsupported detached hole edit");
            return;
        }
        check(item);
        if (item->Kind()==PNS::ITEM::VIA_T)
        {
            auto* via=static_cast<PNS::VIA*>(item);
            if (via->ViaType()!=VIATYPE::THROUGH || via->SecondaryDrill()>0)
                throw std::runtime_error("Only ordinary through vias are supported");
            auto track=std::make_unique<PCB_VIA>(GetBoard());
            track->SetPosition(via->Pos());
            track->SetWidth(PADSTACK::ALL_LAYERS,via->Diameter(0));
            track->SetDrill(via->Drill());
            track->SetNet(static_cast<NETINFO_ITEM*>(item->Net()));
            track->SetViaType(VIATYPE::THROUGH);
            track->SetLayerPair(GetBoardLayerFromPNSLayer(via->Layers().Start()),GetBoardLayerFromPNSLayer(via->Layers().End()));
            track->Padstack().SetUnconnectedLayerMode(via->UnconnectedLayerMode());
            changes.push_back({{"action","add_via"},{"uuid",track->m_Uuid.AsString().ToStdString()},{"net",track->GetNetname().ToStdString()}});
            item->SetParent(track.get());
            GetBoard()->Add(track.release());
            return;
        }
        auto track = std::make_unique<PCB_TRACK>(GetBoard());
        assign(track.get(), item);
        if (auto* src = dynamic_cast<PCB_TRACK*>(item->GetSourceItem()))
        {
            track->SetHasSolderMask(src->HasSolderMask());
            track->SetLocalSolderMaskMargin(src->GetLocalSolderMaskMargin());
        }
        changes.push_back({{"action","add"},{"uuid",track->m_Uuid.AsString().ToStdString()},
                           {"net",track->GetNetname().ToStdString()}});
        item->SetParent(track.get());
        GetBoard()->Add(track.release());
    }
    void RemoveItem(PNS::ITEM* item) override
    {
        if (item->Kind()==PNS::ITEM::HOLE_T && item->ParentPadVia() && item->ParentPadVia()->Kind()==PNS::ITEM::VIA_T) return;
        check(item);
        if (!item->Parent()) throw std::runtime_error("Removed item has no board parent");
        auto* parent = item->Parent();
        changes.push_back({{"action","remove"},{"uuid",parent->m_Uuid.AsString().ToStdString()},
                           {"net",GetNetName(item->Net()).ToStdString()}});
        GetBoard()->Remove(parent);
        retired.emplace_back(parent);
    }
    void UpdateItem(PNS::ITEM* item) override
    {
        if (item->Kind()==PNS::ITEM::HOLE_T && item->ParentPadVia() && item->ParentPadVia()->Kind()==PNS::ITEM::VIA_T) return;
        check(item);
        auto* track = dynamic_cast<PCB_TRACK*>(item->Parent());
        if (!track || track->Type()!=PCB_TRACE_T) throw std::runtime_error("Unsupported update");
        changes.push_back({{"action","update"},{"uuid",track->m_Uuid.AsString().ToStdString()},
                           {"net",track->GetNetname().ToStdString()}});
        assign(track, item);
    }
};

static PAD* findPad(BOARD& board, const json& terminal)
{
    for (auto* fp : board.Footprints())
        if (fp->GetReference().ToStdString()==terminal.at("reference").get<std::string>())
            for (auto* pad : fp->Pads())
                if (pad->GetNumber().ToStdString()==terminal.at("pad").get<std::string>()) return pad;
    throw std::runtime_error("Terminal not found");
}

// One existing chain per candidate. Native assembly stops at pads, vias,
// branches, locks and width changes. No smart-pad or fanout movement here.
static bool optimizeChain(BOARD& board, const json& request, json& report)
{
    PCB_TRACK* seed=nullptr;
    for (auto* track:board.Tracks())
        if (track->m_Uuid.AsString().ToStdString()==request.at("segment_uuid").get<std::string>()) seed=track;
    if (!seed || seed->Type()!=PCB_TRACE_T || seed->IsLocked() || seed->GetParentGroup())
        throw std::runtime_error("Optimizer seed must be an unlocked, ungrouped straight track");
    PROBE_IFACE iface;iface.SetBoard(&board);
    PNS::ROUTING_SETTINGS settings(nullptr,"");settings.SetAllowDRCViolations(false);
    PNS::ROUTER router;router.SetInterface(&iface);router.LoadSettings(&settings);router.SyncWorld();
    auto* item=router.GetWorld()->FindItemByParent(seed);
    if (!item || item->Kind()!=PNS::ITEM::SEGMENT_T) throw std::runtime_error("Seed missing from native world");
    PNS::LINE original=router.GetWorld()->AssembleLine(static_cast<PNS::LINKED_ITEM*>(item),nullptr,true,false,false);
    if (original.ArcCount() || original.PointCount()<2 || original.CPoint(0)==original.CPoint(-1))
        throw std::runtime_error("Arcs, empty and closed chains are outside optimizer scope");
    std::vector<PCB_TRACK*> removed;
    json ids=json::array();
    for (auto* link:original.Links())
    {
        auto* track=dynamic_cast<PCB_TRACK*>(link->Parent());
        if (!track || track->Type()!=PCB_TRACE_T || track->IsLocked() || track->GetParentGroup()
            || track->GetNetCode()!=seed->GetNetCode() || track->GetLayer()!=seed->GetLayer()
            || track->GetWidth()!=seed->GetWidth()) throw std::runtime_error("Protected or mixed chain rejected");
        removed.push_back(track);ids.push_back(track->m_Uuid.AsString().ToStdString());
    }
    auto* world=router.GetWorld()->Branch();world->Remove(original);
    PNS::OPTIMIZER optimizer(world);
    optimizer.SetEffortLevel(PNS::OPTIMIZER::MERGE_SEGMENTS|PNS::OPTIMIZER::MERGE_COLINEAR|PNS::OPTIMIZER::KEEP_TOPOLOGY);
    PNS::LINE optimized;
    auto began=std::chrono::steady_clock::now();
    optimizer.Optimize(&original,&optimized);
    report["optimization_ms"]=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-began).count();
    report["chain_uuids"]=ids;report["net"]=seed->GetNetname().ToStdString();
    report["before_mm"]=original.CLine().Length()/1e6;report["after_mm"]=optimized.CLine().Length()/1e6;
    report["before_segments"]=original.SegmentCount();report["after_segments"]=optimized.SegmentCount();
    if (optimized.PointCount()<2 || optimized.ArcCount() || optimized.CPoint(0)!=original.CPoint(0)
        || optimized.CPoint(-1)!=original.CPoint(-1)) throw std::runtime_error("Optimizer moved chain anchors");
    if (world->CheckColliding(&optimized)) throw std::runtime_error("Optimized line has native collision");
    if (optimized.CLine().Length()>original.CLine().Length()
        || (optimized.CLine().Length()==original.CLine().Length() && optimized.SegmentCount()>=original.SegmentCount()))
    { report["reason"]="No shorter or simpler candidate";return false; }
    std::vector<std::unique_ptr<PCB_TRACK>> added;
    for (int i=0;i<optimized.PointCount()-1;++i)
    {
        auto track=std::make_unique<PCB_TRACK>(&board);
        track->SetStart(optimized.CPoint(i));track->SetEnd(optimized.CPoint(i+1));
        track->SetWidth(seed->GetWidth());track->SetLayer(seed->GetLayer());track->SetNet(seed->GetNet());
        added.push_back(std::move(track));
    }
    // Keep removed board items alive until the native world is destroyed.
    for (auto* track:removed) { board.Remove(track);iface.retired.emplace_back(track); }
    for (auto& track:added) board.Add(track.release());
    report["fresh_native_drc_required"]=true;report["terminal_retention_required"]=true;
    return true;
}

int main(int argc, char** argv)
{
    if (argc!=5) { std::cerr << "Usage: pns_route_probe INPUT.kicad_pcb REQUEST.json OUTPUT.kicad_pcb REPORT.json\n"; return 2; }
    if (fs::exists(argv[3]) || fs::exists(argv[4]))
    { std::cerr << "Output already exists; refusing to overwrite\n"; return 2; }
    json report = {{"engine","KiCad 10.0.6 native C++ PNS"},{"qualified",false}};
    int result=2;
    try
    {
        if (fs::weakly_canonical(argv[1])==fs::weakly_canonical(argv[3])) throw std::runtime_error("Source overwrite rejected");
        json request; std::ifstream(argv[2]) >> request;
        wxInitializer wx;
        if (!wx.IsOk()) throw std::runtime_error("wx initialization failed");
        wxLog::SetActiveTarget(new wxLogStderr());
        // KiCad deliberately returns false after setting up unit-test services.
        // See PGM_BASE::InitPgm's aIsUnitTest branch; this is not a failure.
        Pgm().InitPgm(true,true,true);
        struct PGM_CLEANUP { ~PGM_CLEANUP() { Pgm().Destroy(); } } cleanup;
        SETTINGS_MANAGER settings;
        auto projectPath=fs::path(argv[1]).replace_extension(".kicad_pro");
        if (!fs::exists(projectPath)) throw std::runtime_error("Matching project is required");
        settings.LoadProject(projectPath.string());
        PROJECT* project=settings.GetProject(projectPath.string());
        if (!project) throw std::runtime_error("Project load failed");
        project->SetReadOnly();
        PCB_IO_KICAD_SEXPR io;
        std::unique_ptr<BOARD> board(io.LoadBoard(argv[1],nullptr,nullptr));
        board->SetProject(project);
        board->SynchronizeNetsAndNetClasses(true);
        auto drc=std::make_shared<DRC_ENGINE>();
        board->GetDesignSettings().m_DRCEngine=drc;
        drc->SetBoard(board.get());
        drc->SetDesignSettings(&board->GetDesignSettings());
        auto rulesPath=fs::path(argv[1]).replace_extension(".kicad_dru");
        drc->InitEngine(fs::exists(rulesPath) ? wxFileName(rulesPath.string()) : wxFileName());
        if (request.value("operation",std::string("route"))=="optimize_chain")
        {
            bool changed=optimizeChain(*board,request,report);
            report["operation"]="optimize_chain";report["changed"]=changed;report["request"]=request;
            if (changed) io.SaveBoard(argv[3],board.get(),nullptr);
            std::ofstream(argv[4]) << report.dump(2) << '\n';
            std::cout << report.dump(2) << '\n';return changed ? 0 : 3;
        }
        PAD* from=findPad(*board,request.at("from"));
        PAD* to=findPad(*board,request.at("to"));
        if (from==to || from->GetNetCode()<=0 || from->GetNetCode()!=to->GetNetCode())
            throw std::runtime_error("Endpoints must be distinct pads on the same assigned net");
        PCB_LAYER_ID layer=UNDEFINED_LAYER;
        for (auto candidate : board->GetEnabledLayers().CuStack())
            if (board->GetLayerName(candidate).ToStdString()==request.at("layer").get<std::string>()) layer=candidate;
        if (layer==UNDEFINED_LAYER || !from->IsOnLayer(layer))
            throw std::runtime_error("Invalid starting copper layer");
        int width=request.at("width_nm").get<int>();
        if (width<=0) throw std::runtime_error("Invalid width");
        PROBE_IFACE iface;
        iface.SetBoard(board.get());
        iface.movable.insert(from->GetNetname().ToStdString());
        if (request.contains("paired_net")) iface.movable.insert(request.at("paired_net").get<std::string>());
        for (const auto& net : request.value("movable_nets",json::array())) iface.movable.insert(net.get<std::string>());
        std::map<std::string,bool> originalLocks;
        for (auto* track : board->Tracks())
        {
            originalLocks[track->m_Uuid.AsString().ToStdString()]=track->IsLocked();
            if (track->Type()!=PCB_TRACE_T || !iface.movable.count(track->GetNetname().ToStdString())) track->SetLocked(true);
        }
        PNS::ROUTING_SETTINGS routingSettings(nullptr,"");
        auto mode=request.value("mode",std::string("shove"));
        if (mode!="shove" && mode!="walkaround") throw std::runtime_error("Unknown routing mode");
        routingSettings.SetMode(mode=="shove" ? PNS::RM_Shove : PNS::RM_Walkaround);
        routingSettings.SetAllowDRCViolations(false);
        routingSettings.SetShoveVias(false);
        routingSettings.SetFixAllSegments(true);
        routingSettings.SetCornerMode(DIRECTION_45::MITERED_45);
        PNS::ROUTER router;
        router.SetInterface(&iface);
        router.LoadSettings(&routingSettings);
        router.SyncWorld();
        if (request.contains("paired_net")) router.SetMode(PNS::PNS_MODE_ROUTE_DIFF_PAIR);
        int pnsLayer=iface.GetPNSLayerFromBoardLayer(layer);
        iface.SetStartLayerFromPNS(pnsLayer);
        router.Sizes().SetTrackWidth(width);
        router.Sizes().SetDiffPairWidth(width);
        router.Sizes().SetDiffPairGap(request.value("gap_nm",250000));
        router.Sizes().SetDiffPairViaGap(request.value("via_gap_nm",250000));
        router.Sizes().SetViaDiameter(request.value("via_diameter_nm",800000));
        router.Sizes().SetViaDrill(request.value("via_drill_nm",350000));
        router.Sizes().ClearLayerPairs();
        router.Sizes().AddLayerPair(iface.GetPNSLayerFromBoardLayer(F_Cu),iface.GetPNSLayerFromBoardLayer(B_Cu));
        auto* start=router.GetWorld()->FindItemByParent(from);
        auto* end=router.GetWorld()->FindItemByParent(to);
        if (!start || !end) throw std::runtime_error("Pads missing from routing world");
        auto began=std::chrono::steady_clock::now();
        bool started=router.StartRouting(from->GetPosition(),start,pnsLayer);
        bool finished=false;
        if (started)
        {
            for (const auto& transition : request.value("transitions",json::array()))
            {
                const auto& xy=transition.at("at_nm");
                VECTOR2I point(xy.at(0).get<int>(),xy.at(1).get<int>());
                PCB_LAYER_ID target=UNDEFINED_LAYER;
                for (auto c : board->GetEnabledLayers().CuStack())
                    if (board->GetLayerName(c).ToStdString()==transition.at("layer").get<std::string>()) target=c;
                if (target==UNDEFINED_LAYER) throw std::runtime_error("Unknown transition layer");
                router.ToggleViaPlacement();
                router.Move(point,nullptr);
                // Via placement is intermediate: FixRoute may return false while accepting a segment.
                if (router.Placer()->CurrentEnd()!=point) throw std::runtime_error("Via waypoint blocked");
                router.FixRoute(point,nullptr,false,false);
                if (!router.SwitchLayer(iface.GetPNSLayerFromBoardLayer(target))) throw std::runtime_error("Layer switch rejected");
            }
            if (!to->IsOnLayer(iface.GetBoardLayerFromPNSLayer(router.GetCurrentLayer())))
                throw std::runtime_error("Target not on final routing layer");
            for (const auto& point : request.value("waypoints_nm",json::array()))
                router.Move(VECTOR2I(point.at(0).get<int>(),point.at(1).get<int>()),nullptr);
            for (int i=0;i<5;++i)
            {
                router.Move(to->GetPosition(),end);
                if (router.Placer()->CurrentEnd()==to->GetPosition()) break;
            }
            if (router.Placer()->CurrentEnd()==to->GetPosition()) finished=router.FixRoute(to->GetPosition(),end,false,false);
            if (finished) router.CommitRouting(); else router.StopRouting();
        }
        report["routing_ms"]=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-began).count();
        report["started"]=started; report["finished"]=finished;
        report["failure_reason"]=router.FailureReason().ToStdString();
        report["changes"]=iface.changes; report["request"]=request;
        if (finished)
        {
            for (auto* track : board->Tracks())
                if (auto it=originalLocks.find(track->m_Uuid.AsString().ToStdString());it!=originalLocks.end()) track->SetLocked(it->second);
            io.SaveBoard(argv[3],board.get(),nullptr);
            report["candidate_board"]=argv[3];
            report["fresh_native_drc_required"]=true;
        }
        result=finished ? 0 : 3;
    }
    catch (const std::exception& e) { report["error"]=e.what(); std::cerr << e.what() << '\n'; }
    std::ofstream(argv[4]) << report.dump(2) << '\n';
    std::cout << report.dump(2) << '\n';
    return result;
}
