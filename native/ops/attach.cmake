# Included at the end of upstream qa/tools/pcbnew_tools/CMakeLists.txt (KiCad 10.0.6).
# Same link set as qa_pcbnew_tools: the real pcbnew objects, not the router
# adapter's QA scaffolding (whose mocks stub part of ZONE_FILLER).
add_executable(kfr_native_ops
    ${CMAKE_SOURCE_DIR}/qa/mocks/kicad/common_mocks.cpp
    "${CMAKE_CURRENT_LIST_DIR}/kfr_native_ops.cpp")
target_include_directories(kfr_native_ops PRIVATE
    ${CMAKE_SOURCE_DIR}
    ${CMAKE_SOURCE_DIR}/include
    ${CMAKE_SOURCE_DIR}/pcbnew
    ${CMAKE_SOURCE_DIR}/qa/mocks/include
    ${CMAKE_SOURCE_DIR}/thirdparty/picosha2
    ${INC_AFTER})
add_dependencies(kfr_native_ops pcbnew)
target_link_libraries(kfr_native_ops
    pcbnew_kiface_objects
    qa_pcbnew_utils
    3d-viewer
    connectivity
    pcbcommon
    pnsrouter
    gal
    dxflib_qcad
    tinyspline_lib
    nanosvg
    idf3
    common
    qa_utils
    markdown_lib
    scripting
    ${PCBNEW_IO_LIBRARIES}
    ${wxWidgets_LIBRARIES}
    ${GDI_PLUS_LIBRARIES}
    ${PYTHON_LIBRARIES}
    Boost::headers
    ${PCBNEW_EXTRA_LIBS})
