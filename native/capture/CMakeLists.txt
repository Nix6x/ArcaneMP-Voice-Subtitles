cmake_minimum_required(VERSION 3.20)
project(arcane_capture CXX)

# Small helper that streams one process's audio (WASAPI process loopback) to
# stdout for the subtitle app. Windows x64 only. Build with Visual Studio 2022:
#   cmake -B build -A x64 && cmake --build build --config Release
# or cross-compile with MinGW-w64:
#   cmake -B build-mingw -DCMAKE_TOOLCHAIN_FILE=../../ingame/mingw-toolchain.cmake

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_executable(arcane_capture capture.cpp)
target_compile_definitions(arcane_capture PRIVATE UNICODE _UNICODE NOMINMAX)
target_link_libraries(arcane_capture PRIVATE ole32)
if(MSVC)
  target_link_options(arcane_capture PRIVATE /SUBSYSTEM:CONSOLE)
  set_property(TARGET arcane_capture PROPERTY MSVC_RUNTIME_LIBRARY "MultiThreaded")
elseif(MINGW)
  target_link_options(arcane_capture PRIVATE -municode -static -static-libgcc -static-libstdc++)
endif()
