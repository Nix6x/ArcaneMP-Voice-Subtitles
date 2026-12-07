// Background thread: receives caption state from the companion app over
// localhost UDP and sends a heartbeat back. Never touches the game.
#pragma once

#include <atomic>
#include <functional>

#include "protocol.h"

namespace captions {

enum class Status { Waiting, Rendering, Unsupported };

class Feed {
public:
    bool Start(std::function<void()> on_unload);
    void Stop();

    // Copy of the latest state (thread safe).
    State Snapshot();
    void SetStatus(Status s) { status_.store(s); }

private:
    void Run();

    std::atomic<bool> running_{false};
    std::atomic<Status> status_{Status::Waiting};
    std::function<void()> on_unload_;
    void* thread_ = nullptr;
};

Feed& GlobalFeed();

}  // namespace captions
