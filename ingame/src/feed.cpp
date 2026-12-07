#include "feed.h"

#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>

#include <mutex>
#include <string>

namespace captions {
namespace {

std::mutex g_mutex;
State g_state;

const char* StatusName(Status s) {
    switch (s) {
        case Status::Rendering: return "rendering";
        case Status::Unsupported: return "unsupported";
        default: return "waiting";
    }
}

}  // namespace

Feed& GlobalFeed() {
    static Feed feed;
    return feed;
}

bool Feed::Start(std::function<void()> on_unload) {
    on_unload_ = std::move(on_unload);
    running_ = true;
    thread_ = CreateThread(
        nullptr, 0,
        [](LPVOID self) -> DWORD {
            static_cast<Feed*>(self)->Run();
            return 0;
        },
        this, 0, nullptr);
    return thread_ != nullptr;
}

void Feed::Stop() {
    running_ = false;
    if (thread_) {
        WaitForSingleObject(static_cast<HANDLE>(thread_), 2000);
        CloseHandle(static_cast<HANDLE>(thread_));
        thread_ = nullptr;
    }
}

State Feed::Snapshot() {
    std::lock_guard<std::mutex> lock(g_mutex);
    return g_state;
}

void Feed::Run() {
    WSADATA wsa;
    if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) return;

    SOCKET rx = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    SOCKET tx = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    sockaddr_in local{};
    local.sin_family = AF_INET;
    local.sin_addr.s_addr = htonl(INADDR_LOOPBACK);  // localhost only
    local.sin_port = htons(kStatePort);
    sockaddr_in hb = local;
    hb.sin_port = htons(kHeartbeatPort);

    if (rx == INVALID_SOCKET || bind(rx, reinterpret_cast<sockaddr*>(&local), sizeof(local)) != 0) {
        if (rx != INVALID_SOCKET) closesocket(rx);
        if (tx != INVALID_SOCKET) closesocket(tx);
        WSACleanup();
        return;
    }
    DWORD timeout_ms = 250;
    setsockopt(rx, SOL_SOCKET, SO_RCVTIMEO, reinterpret_cast<const char*>(&timeout_ms), sizeof(timeout_ms));

    std::string buf(16384, '\0');
    ULONGLONG last_beat = 0;
    bool unload = false;
    while (running_ && !unload) {
        int n = recv(rx, &buf[0], static_cast<int>(buf.size()), 0);
        if (n > 0) {
            State st;
            if (Parse(buf.substr(0, n), &st, &unload) && !unload) {
                std::lock_guard<std::mutex> lock(g_mutex);
                g_state = std::move(st);
            }
        }
        ULONGLONG now = GetTickCount64();
        if (now - last_beat >= 1000) {
            last_beat = now;
            std::string msg = std::string("arcane-ingame 1 ") + StatusName(status_.load());
            sendto(tx, msg.c_str(), static_cast<int>(msg.size()), 0, reinterpret_cast<sockaddr*>(&hb), sizeof(hb));
        }
    }
    closesocket(rx);
    closesocket(tx);
    WSACleanup();
    if (unload && on_unload_) on_unload_();
}

}  // namespace captions
