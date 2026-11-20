// SPDX-License-Identifier: GPL-3.0-or-later
// Experimental adapter for KiCad 10.0.6's native PNS engine.
// Item conversion follows pcbnew/router/pns_kicad_iface.cpp (CERN/KiCad developers).
// Routing algorithms and rule resolution remain upstream, unmodified.
#include <filesystem>
#include <fstream>
#include <iostream>
#include <chrono>
#include <cmath>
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
#include <connectivity/connectivity_data.h>
#include <ratsnest/ratsnest_data.h>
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
#include <router/pns_meander.h>
#include <router/pns_meander_placer_base.h>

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

static PAD* nearestPadOfNet(BOARD& board, int netCode, const VECTOR2I& anchor)
{
    PAD* best=nullptr;
    double bestDist=0;
    for (auto* fp : board.Footprints())
        for (auto* pad : fp->Pads())
            if (pad->GetNetCode()==netCode)
            {
                double d=(pad->GetPosition()-anchor).EuclideanNorm();
                if (!best || d<bestDist) { best=pad; bestDist=d; }
            }
    return best;
}


// Are a and b joined?  GetConnectedPads lists only pads touching the item
// itself (measured: false for a pad joined through a chain of tracks), so the
// ratsnest decides: the net has no open edge left.  Stricter than "a meets
// b" on a net with more pads -- a stricter "finished" refuses, never passes.
static bool padsConnected(BOARD& board, PAD* a, PAD* b)
{
    if (a->GetNetCode()!=b->GetNetCode()) return false;
    auto conn=board.GetConnectivity();
    conn->RecalculateRatsnest();
    RN_NET* net=conn->GetRatsnestForNet(a->GetNetCode());
    return net && net->GetEdges().empty();
}


// Did the pair being placed really advance to p?  When the gateways do not
// fit, DIFF_PAIR_PLACER::routeHead keeps the previous trace and still reports
// it as fitting (m_currentTraceOk is sticky), and FixRoute would commit that
// stale stretch again -- neither its return value nor new changes prove
// progress (found in review against the 10.0.6 source).  The trace's own two
// ends do: their midpoint must lie within one pair pitch of p.
// Distance (nm) from p to the midpoint of the placed pair's two ends; -1 when
// the placer holds no two-line trace, -2 when a line has no segment yet.
static double pairEndGap(PNS::ROUTER& router, const VECTOR2I& p)
{
    double sx=0, sy=0;
    int lines=0;
    const PNS::ITEM_SET traces=router.Placer()->Traces();   // by value: keep it alive for the loop
    for (PNS::ITEM* item : traces.CItems())
    {
        auto* line=dynamic_cast<PNS::LINE*>(item);
        if (!line) return -1;
        if (line->PointCount()<2) return -2;
        sx+=line->CPoint(-1).x; sy+=line->CPoint(-1).y;
        ++lines;
    }
    if (lines!=2) return -1;
    return std::hypot(sx/2-p.x,sy/2-p.y);
}

static bool pairReached(PNS::ROUTER& router, const VECTOR2I& p, json* trace=nullptr)
{
    double gap=pairEndGap(router,p);
    if (trace) trace->push_back(gap);
    // a pair's ends sit side by side across the cursor, or one behind the
    // other on a diagonal: two pitches covers both, a stale trace is a whole
    // click (millimetres) away
    int pitch=router.Sizes().DiffPairWidth()+router.Sizes().DiffPairGap();
    return gap>=0 && gap<=2.0*pitch;
}


// operation "diff_pair": route the pair whose one member is from -> to.
// The partner net comes from the board (DpCoupledNet: net-name suffixes), and
// width/gap from the board's rules (ImportSizes: DIFF_PAIR_GAP constraints and
// netclass) -- never from the request, so no rule is relaxed here.  Finished
// means FixRoute snapped onto the target pair AND both nets' end pads are then
// connected (DIFF_PAIR_PLACER::Move sets its current end to the cursor, so
// "current end reached the target" proves nothing in this mode).
static int diffPair(BOARD& board, const json& request, json& report, const char* outPath,
                    PCB_IO_KICAD_SEXPR& io)
{
    PAD* from=findPad(board,request.at("from"));
    PAD* to=findPad(board,request.at("to"));
    if (from==to || from->GetNetCode()<=0 || from->GetNetCode()!=to->GetNetCode())
        throw std::runtime_error("Endpoints must be distinct pads on the same assigned net");
    PCB_LAYER_ID layer=UNDEFINED_LAYER;
    for (auto candidate : board.GetEnabledLayers().CuStack())
        if (board.GetLayerName(candidate).ToStdString()==request.at("layer").get<std::string>()) layer=candidate;
    if (layer==UNDEFINED_LAYER || !from->IsOnLayer(layer))
        throw std::runtime_error("Invalid starting copper layer");
    PROBE_IFACE iface;
    iface.SetBoard(&board);
    // the board answers, not the router's rule resolver: that one exists only
    // after SyncWorld (measured: asking it earlier was an access violation)
    NETINFO_ITEM* coupled=board.DpCoupledNet(from->GetNet());
    wxString complement;
    int polarity=board.MatchDpSuffix(from->GetNetname(),complement);
    if (!coupled || coupled->GetNetCode()<=0)
        throw std::runtime_error("Net has no differential partner on this board: "+from->GetNetname().ToStdString());
    PAD* fromN=nearestPadOfNet(board,coupled->GetNetCode(),from->GetPosition());
    PAD* toN=nearestPadOfNet(board,coupled->GetNetCode(),to->GetPosition());
    if (!fromN || !toN || fromN==toN)
        throw std::runtime_error("Partner net has no distinct pads near both ends");
    report["pair"]={{"net",from->GetNetname().ToStdString()},{"partner",coupled->GetNetname().ToStdString()},
                    {"polarity",polarity},
                    {"partner_from",(fromN->GetParentFootprint()->GetReference()+"."+fromN->GetNumber()).ToStdString()},
                    {"partner_to",(toN->GetParentFootprint()->GetReference()+"."+toN->GetNumber()).ToStdString()}};
    board.BuildConnectivity();
    report["before"]={{"net_connected",padsConnected(board,from,to)},
                      {"partner_connected",padsConnected(board,fromN,toN)}};
    // "finished" below means both nets end connected; that proves this op did
    // it only when neither was connected to begin with
    // (sizes_only routes nothing, and is also asked about a routed pair)
    if (!request.value("sizes_only",false)
            && (report["before"]["net_connected"].get<bool>() || report["before"]["partner_connected"].get<bool>()))
        throw std::runtime_error("Both nets of the pair must be open before routing");
    iface.movable.insert(from->GetNetname().ToStdString());
    iface.movable.insert(coupled->GetNetname().ToStdString());
    for (const auto& net : request.value("movable_nets",json::array())) iface.movable.insert(net.get<std::string>());
    std::map<std::string,bool> originalLocks;
    for (auto* track : board.Tracks())
    {
        originalLocks[track->m_Uuid.AsString().ToStdString()]=track->IsLocked();
        if (track->Type()!=PCB_TRACE_T || !iface.movable.count(track->GetNetname().ToStdString())) track->SetLocked(true);
    }
    PNS::ROUTING_SETTINGS routingSettings(nullptr,"");
    auto mode=request.value("mode",std::string("walkaround"));
    if (mode=="shove")
        // measured: DIFF_PAIR_PLACER in shove mode ran past 300 s on a 2-layer
        // board where walkaround answered in 3.5 s; refused, not risked
        throw std::runtime_error("diff_pair shove mode is not supported (hangs); use walkaround");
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
    router.SetMode(PNS::PNS_MODE_ROUTE_DIFF_PAIR);
    int pnsLayer=iface.GetPNSLayerFromBoardLayer(layer);
    iface.SetStartLayerFromPNS(pnsLayer);
    auto* start=router.GetWorld()->FindItemByParent(from);
    auto* end=router.GetWorld()->FindItemByParent(to);
    if (!start || !end) throw std::runtime_error("Pads missing from routing world");
    // ImportSizes always returns true; where no rule resolves it falls back to
    // the board minimums.  The sources KiCad names are reported as they are.
    iface.ImportSizes(router.Sizes(),start,from->GetNet(),from->GetPosition());
    if (router.Sizes().DiffPairWidth()<=0 || router.Sizes().DiffPairGap()<=0)
        throw std::runtime_error("Board rules gave no sizes for this pair");
    report["sizes_nm"]={{"width",router.Sizes().DiffPairWidth()},{"gap",router.Sizes().DiffPairGap()},
                        {"via_gap",router.Sizes().DiffPairViaGap()},
                        {"width_source",router.Sizes().GetDiffPairWidthSource().ToStdString()},
                        {"gap_source",router.Sizes().GetDiffPairGapSource().ToStdString()}};
    if (request.value("sizes_only",false))
    {
        // what the router would use, so the caller plans its corridor and
        // measures coupling with the same numbers -- nothing is routed
        report["sizes_only"]=true;
        return 3;
    }
    router.Sizes().ClearLayerPairs();
    router.Sizes().AddLayerPair(iface.GetPNSLayerFromBoardLayer(F_Cu),iface.GetPNSLayerFromBoardLayer(B_Cu));
    auto began=std::chrono::steady_clock::now();
    bool started=router.StartRouting(from->GetPosition(),start,pnsLayer);
    bool fixed=false;
    const bool breakout=request.contains("end_at_nm");
    int clicks=0;
    if (started)
    {
        // Waypoints are clicks, as a user builds a long pair: a Move that
        // really reached the click (pairReached) is committed by FixRoute
        // (which returns false while not on the target, but commits); one
        // that did not is skipped, so nothing stale is committed twice.
        int skipped=0;
        json reach=json::array();          // per click: nm from the pair's end to it
        for (const auto& point : request.value("waypoints_nm",json::array()))
        {
            VECTOR2I p(point.at(0).get<int>(),point.at(1).get<int>());
            router.Move(p,nullptr);
            if (!pairReached(router,p,&reach)) { ++skipped; continue; }
            router.FixRoute(p,nullptr,false,false);
            ++clicks;
        }
        report["committed_clicks"]=clicks;
        report["skipped_clicks"]=skipped;
        if (breakout)
        {
            // Couple only to the breakout point, where the pair splits towards
            // end pads that are not side by side; force-finish commits there.
            const auto& xy=request.at("end_at_nm");
            VECTOR2I split(xy.at(0).get<int>(),xy.at(1).get<int>());
            router.Move(split,nullptr);
            if (pairReached(router,split,&reach))
                fixed=router.FixRoute(split,nullptr,false,true);
        }
        else
            for (int i=0;i<5 && !fixed;++i)
            {
                router.Move(to->GetPosition(),end);
                fixed=router.FixRoute(to->GetPosition(),end,false,false);
            }
        report["click_reach_nm"]=reach;
        if (fixed) router.CommitRouting(); else router.StopRouting();
    }
    // every committed click is already on the board (FixRoute -> CommitPlacement);
    // when the last stretch to the breakout does not fit, the legs start where
    // the committed coupled copper ends
    report["breakout_fixed"]=fixed;
    if (breakout && (fixed || clicks>0))
    {
        // Each leg: single-ended from its own end pad back to the free end of
        // its net's new coupled copper, at the pair's width, same layer.
        // new copper = tracks that did not exist before this op (PNS extends
        // segments in place while clicking, reported as updates, not adds --
        // measured: an adds-only set found a "free end" beside the start)
        json legs=json::array();
        bool legsOk=true;
        for (auto [pad, origin] : {std::pair<PAD*,PAD*>{to,from},std::pair<PAD*,PAD*>{toN,fromN}})
        {
            std::map<std::pair<int,int>,int> ends;
            std::map<std::pair<int,int>,PCB_TRACK*> owner;
            for (auto* track : board.Tracks())
                if (track->Type()==PCB_TRACE_T && track->GetNetCode()==pad->GetNetCode()
                        && !originalLocks.count(track->m_Uuid.AsString().ToStdString()))
                    for (VECTOR2I p : {track->GetStart(),track->GetEnd()})
                    { ends[{p.x,p.y}]++; owner[{p.x,p.y}]=track; }
            PCB_TRACK* tail=nullptr; VECTOR2I free; double farthest=-1;
            for (const auto& [p,count] : ends)
                if (count==1)
                {
                    VECTOR2I q(p.first,p.second);
                    double d=(q-origin->GetPosition()).EuclideanNorm();
                    if (d>farthest) { farthest=d; free=q; tail=owner[p]; }
                }
            json leg={{"pad",(pad->GetParentFootprint()->GetReference()+"."+pad->GetNumber()).ToStdString()}};
            bool legOk=false;
            if (tail && pad->IsOnLayer(tail->GetLayer()))
            {
                router.SetMode(PNS::PNS_MODE_ROUTE_SINGLE);
                router.SyncWorld();
                router.Sizes().SetTrackWidth(router.Sizes().DiffPairWidth());
                auto* padItem=router.GetWorld()->FindItemByParent(pad);
                auto* tailItem=router.GetWorld()->FindItemByParent(tail);
                int legLayer=iface.GetPNSLayerFromBoardLayer(tail->GetLayer());
                iface.SetStartLayerFromPNS(legLayer);
                if (padItem && tailItem && router.StartRouting(pad->GetPosition(),padItem,legLayer))
                {
                    // as in the plain route: FixRoute calls any same-net end
                    // "reached", wherever the head stopped, so the head's own
                    // end must be on the free end first
                    for (int i=0;i<5;++i)
                    {
                        router.Move(free,tailItem);
                        if (router.Placer()->CurrentEnd()==free) break;
                    }
                    if (router.Placer()->CurrentEnd()==free)
                        legOk=router.FixRoute(free,tailItem,false,false);
                    if (legOk) router.CommitRouting(); else router.StopRouting();
                }
                leg["free_end_nm"]={free.x,free.y};
            }
            else
                leg["refused"]=tail ? "end pad is not on the pair's layer" : "no free end of new copper";
            leg["fixed"]=legOk;
            legsOk=legsOk && legOk;
            legs.push_back(leg);
        }
        report["legs"]=legs;
        fixed=legsOk;
    }
    board.BuildConnectivity();
    bool netOk=padsConnected(board,from,to), partnerOk=padsConnected(board,fromN,toN);
    bool finished=fixed && netOk && partnerOk;
    report["routing_ms"]=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-began).count();
    report["started"]=started; report["fixed"]=fixed; report["finished"]=finished;
    report["after"]={{"net_connected",netOk},{"partner_connected",partnerOk}};
    report["failure_reason"]=router.FailureReason().ToStdString();
    report["changes"]=iface.changes;
    // the temporary locks never reach a saved board, finished or partial
    for (auto* track : board.Tracks())
        if (auto it=originalLocks.find(track->m_Uuid.AsString().ToStdString());it!=originalLocks.end()) track->SetLocked(it->second);
    if (finished)
    {
        io.SaveBoard(outPath,&board,nullptr);
        report["candidate_board"]=outPath;
    }
    else if (request.value("save_partial",false))
    {
        // diagnostics only: the unfinished state under its own name, never a
        // candidate (the caller sees exit 3)
        std::string partial=std::string(outPath)+".partial.kicad_pcb";
        io.SaveBoard(partial,&board,nullptr);
        report["partial_board"]=partial;
    }
    return finished ? 0 : 3;
}


// A net's length as KiCad's length-matching DRC judges it
// (drc_test_provider_matched_length: route + via + pad-to-die, with vias
// optimised, tracks merged and paths inside pads straightened), in nm.
// BOARD::GetTrackLength gives exactly those parts, for the copper connected
// to one track -- so the net must be one piece: a net with an open edge is
// refused, never measured as one of its islands.  This is neither the copper
// centreline sum nor a figure to guess from outside (docs/findings.md).
static double ruleLength(BOARD& board, NETINFO_ITEM* net)
{
    auto conn=board.GetConnectivity();
    conn->RecalculateRatsnest();
    RN_NET* rn=conn->GetRatsnestForNet(net->GetNetCode());
    if (!rn || !rn->GetEdges().empty())
        throw std::runtime_error("Net is not fully routed: "+net->GetNetname().ToStdString());
    for (auto* track : board.Tracks())
        if (track->GetNetCode()==net->GetNetCode() && track->Type()==PCB_TRACE_T)
        {
            auto parts=board.GetTrackLength(*track);
            return std::get<1>(parts)+std::get<2>(parts);
        }
    throw std::runtime_error("Net has no track: "+net->GetNetname().ToStdString());
}

static json ruleLengths(BOARD& board, const json& request, NETINFO_ITEM* net)
{
    board.BuildConnectivity();
    json out=json::object();
    out[net->GetNetname().ToStdString()]=ruleLength(board,net);
    for (const auto& name : request.value("report_nets",json::array()))
    {
        NETINFO_ITEM* other=board.FindNet(wxString::FromUTF8(name.get<std::string>()));
        if (!other || other->GetNetCode()<=0) throw std::runtime_error("Unknown net: "+name.get<std::string>());
        out[name.get<std::string>()]=ruleLength(board,other);
    }
    return out;
}


// operation "tune": lengthen one net to a target length with meanders, by
// KiCad's own MEANDER_PLACER (the GUI's tuning-pattern object is a mock in
// this link and is not used; the result is plain tracks, not an editable
// pattern).  The request names the net, two points on one of its tracks
// (meanders go between them) and the target window min/opt/max -- required,
// because the placer's default target is "unconstrained" and would report
// TUNED for anything.  The board is written only when the placer says TUNED,
// the change was committed and the net has no more open edges than before.
static int tune(BOARD& board, const json& request, json& report, const char* outPath,
                PCB_IO_KICAD_SEXPR& io)
{
    const std::string netName=request.at("net").get<std::string>();
    NETINFO_ITEM* net=board.FindNet(wxString::FromUTF8(netName));
    if (!net || net->GetNetCode()<=0) throw std::runtime_error("Unknown net: "+netName);
    auto point=[&](const char* key)
    { const auto& xy=request.at(key); return VECTOR2I(xy.at(0).get<int>(),xy.at(1).get<int>()); };
    report["rule_length_nm"]={{"before",ruleLengths(board,request,net)}};
    if (request.value("measure_only",false))
    {
        // the lengths the caller plans its target from; nothing is routed
        report["measure_only"]=true;
        return 3;
    }
    VECTOR2I a=point("start_nm"), b=point("end_nm");
    if (a==b) throw std::runtime_error("Start and end must differ");
    const auto& target=request.at("target_length_nm");
    long long tmin=target.at("min").get<long long>(), topt=target.at("opt").get<long long>(),
              tmax=target.at("max").get<long long>();
    if (!(tmin>0 && tmin<=topt && topt<=tmax)) throw std::runtime_error("Target must satisfy 0 < min <= opt <= max");
    // the layer is part of the address: two tracks of one net can lie over
    // each other on different layers
    PCB_LAYER_ID layer=UNDEFINED_LAYER;
    for (auto candidate : board.GetEnabledLayers().CuStack())
        if (board.GetLayerName(candidate).ToStdString()==request.at("layer").get<std::string>()) layer=candidate;
    if (layer==UNDEFINED_LAYER) throw std::runtime_error("Unknown copper layer");
    PCB_TRACK* seed=nullptr;
    int best=0;
    for (auto* track : board.Tracks())
    {
        if (track->GetNetCode()!=net->GetNetCode()) continue;
        if (track->Type()==PCB_ARC_T) throw std::runtime_error("Arcs on the tuned net are outside scope");
        if (track->Type()!=PCB_TRACE_T || track->GetLayer()!=layer) continue;
        int d=SEG(track->GetStart(),track->GetEnd()).Distance(a);
        if (!seed || d<best) { seed=track; best=d; }
    }
    if (!seed || best>seed->GetWidth()/2) throw std::runtime_error("No track of the net at the start point");
    if (SEG(seed->GetStart(),seed->GetEnd()).Distance(b)>seed->GetWidth()/2)
        // the placer meanders one straight stretch; a far end elsewhere would
        // silently tune a different part of the path
        throw std::runtime_error("Start and end must lie on the same track");
    auto openEdges=[&]()
    {
        board.BuildConnectivity();
        auto conn=board.GetConnectivity();
        conn->RecalculateRatsnest();
        RN_NET* rn=conn->GetRatsnestForNet(net->GetNetCode());
        return rn ? (int) rn->GetEdges().size() : -1;
    };
    int edgesBefore=openEdges();
    PROBE_IFACE iface;
    iface.SetBoard(&board);
    iface.movable.insert(netName);
    std::map<std::string,bool> originalLocks;
    for (auto* track : board.Tracks())
    {
        originalLocks[track->m_Uuid.AsString().ToStdString()]=track->IsLocked();
        if (track->Type()!=PCB_TRACE_T || track->GetNetCode()!=net->GetNetCode()) track->SetLocked(true);
    }
    PNS::ROUTING_SETTINGS routingSettings(nullptr,"");
    routingSettings.SetMode(PNS::RM_Walkaround);
    routingSettings.SetAllowDRCViolations(false);
    routingSettings.SetShoveVias(false);
    PNS::ROUTER router;
    router.SetInterface(&iface);
    router.LoadSettings(&routingSettings);
    router.SyncWorld();
    router.SetMode(PNS::PNS_MODE_TUNE_SINGLE);
    int pnsLayer=iface.GetPNSLayerFromBoardLayer(seed->GetLayer());
    iface.SetStartLayerFromPNS(pnsLayer);
    auto* item=router.GetWorld()->FindItemByParent(seed);
    if (!item) throw std::runtime_error("Track missing from routing world");
    iface.ImportSizes(router.Sizes(),item,net,a);
    PNS::MEANDER_SETTINGS settings=board.GetDesignSettings().m_SingleTrackMeanderSettings;
    settings.m_targetLength.SetMin(tmin);
    settings.m_targetLength.SetOpt(topt);
    settings.m_targetLength.SetMax(tmax);
    settings.m_cornerStyle=PNS::MEANDER_STYLE_CHAMFER;      // segments only: arcs are not written here
    settings.m_keepEndpoints=true;
    // as the GUI does before tuning (pcb_tuning_pattern.cpp): the placer's
    // length calculation dereferences this (measured: access violation in
    // Move with it left null)
    settings.m_netClass=seed->GetEffectiveNetClass();
    if (!settings.m_netClass) throw std::runtime_error("The net has no effective netclass");
    if (request.contains("min_amplitude_nm")) settings.m_minAmplitude=request.at("min_amplitude_nm").get<int>();
    if (request.contains("max_amplitude_nm")) settings.m_maxAmplitude=request.at("max_amplitude_nm").get<int>();
    if (request.contains("spacing_nm")) settings.m_spacing=request.at("spacing_nm").get<int>();
    if (request.contains("single_sided")) settings.m_singleSided=request.at("single_sided").get<bool>();
    report["meander"]={{"min_amplitude_nm",settings.m_minAmplitude},{"max_amplitude_nm",settings.m_maxAmplitude},
                       {"spacing_nm",settings.m_spacing},{"single_sided",settings.m_singleSided},
                       {"style","chamfer"}};
    report["target_length_nm"]={{"min",tmin},{"opt",topt},{"max",tmax}};
    auto began=std::chrono::steady_clock::now();
    bool started=router.StartRouting(a,item,pnsLayer);
    bool fixed=false;
    std::string status="not_started";
    long long length=-1;
    if (started)
    {
        auto* placer=dynamic_cast<PNS::MEANDER_PLACER_BASE*>(router.Placer());
        if (!placer) throw std::runtime_error("The router gave no meander placer");
        placer->UpdateSettings(settings);
        router.Move(b,nullptr);
        auto got=placer->TuningStatus();
        status=got==PNS::MEANDER_PLACER_BASE::TUNED ? "tuned"
              : got==PNS::MEANDER_PLACER_BASE::TOO_SHORT ? "too_short" : "too_long";
        length=placer->TuningLengthResult();
        // the placer commits whatever it holds; only a TUNED result is fixed
        if (got==PNS::MEANDER_PLACER_BASE::TUNED)
            fixed=router.FixRoute(b,nullptr,true,false);
        if (router.RoutingInProgress()) router.StopRouting();
    }
    for (auto* track : board.Tracks())
        if (auto it=originalLocks.find(track->m_Uuid.AsString().ToStdString());it!=originalLocks.end()) track->SetLocked(it->second);
    int edgesAfter=openEdges();
    bool finished=fixed && status=="tuned" && edgesAfter<=edgesBefore && !iface.changes.empty();
    report["routing_ms"]=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-began).count();
    report["started"]=started; report["status"]=status; report["fixed"]=fixed; report["finished"]=finished;
    report["tuned_length_nm"]=length;
    report["open_edges"]={{"before",edgesBefore},{"after",edgesAfter}};
    report["failure_reason"]=router.FailureReason().ToStdString();
    report["changes"]=iface.changes;
    report["editable_pattern"]=false;
    report["rule_length_nm"]["after"]=ruleLengths(board,request,net);
    if (finished)
    {
        io.SaveBoard(outPath,&board,nullptr);
        report["candidate_board"]=outPath;
    }
    return finished ? 0 : 3;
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
        // The tuning-pattern generator is a QA mock in this link: its
        // properties are dropped on load and not written back, so saving such
        // a board would silently strip every existing pattern's parameters.
        if (!board->Generators().empty())
            throw std::runtime_error("Board holds generator items (tuning patterns); this build cannot save them intact");
        if (request.value("operation",std::string("route"))=="optimize_chain")
        {
            bool changed=optimizeChain(*board,request,report);
            report["operation"]="optimize_chain";report["changed"]=changed;report["request"]=request;
            if (changed) io.SaveBoard(argv[3],board.get(),nullptr);
            std::ofstream(argv[4]) << report.dump(2) << '\n';
            std::cout << report.dump(2) << '\n';return changed ? 0 : 3;
        }
        if (request.value("operation",std::string("route"))=="tune")
        {
            report["operation"]="tune";report["request"]=request;
            result=tune(*board,request,report,argv[3],io);
            std::ofstream(argv[4]) << report.dump(2) << '\n';
            return result;
        }
        if (request.value("operation",std::string("route"))=="diff_pair")
        {
            report["operation"]="diff_pair";report["request"]=request;
            result=diffPair(*board,request,report,argv[3],io);
            std::ofstream(argv[4]) << report.dump(2) << '\n';
            return result;
        }
        if (request.contains("paired_net"))
            // the old in-route switch to diff-pair mode: its completion check is
            // trivially true in that mode and its gap came from the request
            throw std::runtime_error("paired_net is retired; use operation diff_pair");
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
