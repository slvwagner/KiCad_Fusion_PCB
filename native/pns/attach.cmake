# Included at the end of upstream qa/tools/pns/CMakeLists.txt (KiCad 10.0.6).
# Reuses the existing PNS regression target's sources, scaffolding and
# link libraries; adds only the adapter executable.
get_target_property(PROBE_SOURCES qa_pns_regressions SOURCES)
list(REMOVE_ITEM PROBE_SOURCES qa_pns_regressions_main.cpp)
add_executable(pns_route_probe ${PROBE_SOURCES} "${CMAKE_CURRENT_LIST_DIR}/pns_route_probe.cpp")
target_compile_definitions(pns_route_probe PRIVATE PCBNEW TEST_APP_NO_MAIN)
get_target_property(PROBE_LIBRARIES qa_pns_regressions LINK_LIBRARIES)
target_link_libraries(pns_route_probe PRIVATE ${PROBE_LIBRARIES})
add_dependencies(pns_route_probe pcbnew)
