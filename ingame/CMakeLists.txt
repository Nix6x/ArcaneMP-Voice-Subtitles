cmake_minimum_required(VERSION 3.20)
project(arcane_captions_ingame CXX C)

# Experimental in-game caption renderer for ArcaneMP Voice Subtitles.
# Windows x64 only. Build with Visual Studio 2022 or MinGW-w64:
#   cmake -B build -A x64 && cmake --build build --config Release

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

include(FetchContent)
# Point these at local copies to build offline:
#   -DFETCHCONTENT_SOURCE_DIR_IMGUI=... -DFETCHCONTENT_SOURCE_DIR_MINHOOK=...
FetchContent_Declare(imgui GIT_REPOSITORY https://github.com/ocornut/imgui.git GIT_TAG v1.91.9)      # MIT
FetchContent_Declare(minhook GIT_REPOSITORY https://github.com/TsudaKageyu/minhook.git GIT_TAG v1.3.4) # BSD-2-Clause
FetchContent_GetProperties(imgui)
if(NOT imgui_POPULATED)
  FetchContent_Populate(imgui)
endif()
FetchContent_GetProperties(minhook)
if(NOT minhook_POPULATED)
  FetchContent_Populate(minhook)
endif()

add_library(arcane_captions_ingame SHARED
  src/dllmain.cpp
  src/renderer.cpp
  src/feed.cpp
  src/draw.cpp
  src/protocol.cpp
  ${imgui_SOURCE_DIR}/imgui.cpp
  ${imgui_SOURCE_DIR}/imgui_draw.cpp
  ${imgui_SOURCE_DIR}/imgui_tables.cpp
  ${imgui_SOURCE_DIR}/imgui_widgets.cpp
  ${imgui_SOURCE_DIR}/backends/imgui_impl_dx12.cpp
  ${minhook_SOURCE_DIR}/src/buffer.c
  ${minhook_SOURCE_DIR}/src/hook.c
  ${minhook_SOURCE_DIR}/src/trampoline.c
  ${minhook_SOURCE_DIR}/src/hde/hde64.c
)
target_include_directories(arcane_captions_ingame PRIVATE
  src ${imgui_SOURCE_DIR} ${minhook_SOURCE_DIR}/include)
target_compile_definitions(arcane_captions_ingame PRIVATE
  WIN32_LEAN_AND_MEAN NOMINMAX UNICODE _UNICODE IMGUI_DISABLE_DEMO_WINDOWS IMGUI_DISABLE_DEBUG_TOOLS)
target_link_libraries(arcane_captions_ingame PRIVATE d3d12 dxgi d3dcompiler ws2_32)
if(MINGW)
  target_link_options(arcane_captions_ingame PRIVATE -static -static-libgcc -static-libstdc++)
  set_target_properties(arcane_captions_ingame PROPERTIES PREFIX "")
  set_source_files_properties(${imgui_SOURCE_DIR}/backends/imgui_impl_dx12.cpp PROPERTIES
    COMPILE_OPTIONS "-include;${CMAKE_CURRENT_SOURCE_DIR}/src/mingw_compat.h")
endif()

# Small host-side test of the message parser (runs anywhere).
add_executable(protocol_test tests/protocol_test.cpp src/protocol.cpp)
target_include_directories(protocol_test PRIVATE src)
