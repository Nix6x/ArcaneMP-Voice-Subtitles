#include "renderer.h"

#include <windows.h>
#include <d3d12.h>
#include <dxgi1_4.h>

#include <atomic>
#include <mutex>

#include "MinHook.h"
#include "draw.h"
#include "feed.h"
#include "imgui.h"
#include "backends/imgui_impl_dx12.h"

namespace captions {
namespace {

constexpr UINT kMaxBuffers = 16;

using PresentFn = HRESULT(STDMETHODCALLTYPE*)(IDXGISwapChain3*, UINT, UINT);
using ResizeBuffersFn = HRESULT(STDMETHODCALLTYPE*)(IDXGISwapChain3*, UINT, UINT, UINT, DXGI_FORMAT, UINT);
using ExecuteCommandListsFn = void(STDMETHODCALLTYPE*)(ID3D12CommandQueue*, UINT, ID3D12CommandList* const*);

PresentFn g_present_orig = nullptr;
ResizeBuffersFn g_resize_orig = nullptr;
ExecuteCommandListsFn g_execute_orig = nullptr;
void* g_present_target = nullptr;
void* g_resize_target = nullptr;
void* g_execute_target = nullptr;

std::atomic<bool> g_disabled{false};
std::recursive_mutex g_render_mutex;

struct FrameContext {
    ID3D12CommandAllocator* allocator = nullptr;
    ID3D12Resource* backbuffer = nullptr;
    D3D12_CPU_DESCRIPTOR_HANDLE rtv{};
    UINT64 fence_value = 0;
};

struct Renderer {
    bool initialized = false;
    bool unsupported = false;
    ID3D12Device* device = nullptr;
    ID3D12CommandQueue* queue = nullptr;  // the game's direct queue, captured from ExecuteCommandLists
    ID3D12DescriptorHeap* rtv_heap = nullptr;
    ID3D12DescriptorHeap* srv_heap = nullptr;
    ID3D12GraphicsCommandList* cmd = nullptr;
    ID3D12Fence* fence = nullptr;
    HANDLE fence_event = nullptr;
    UINT64 fence_counter = 0;
    FrameContext frames[kMaxBuffers];
    UINT buffer_count = 0;
    DXGI_FORMAT format = DXGI_FORMAT_UNKNOWN;
    UINT width = 0, height = 0;
    ImFont* body = nullptr;
    ImFont* header = nullptr;
    ULONGLONG last_draw = 0;
} g;

template <typename T>
void SafeRelease(T*& p) {
    if (p) p->Release();
    p = nullptr;
}

void WaitForGpu() {
    if (!g.queue || !g.fence) return;
    UINT64 v = ++g.fence_counter;
    if (SUCCEEDED(g.queue->Signal(g.fence, v)) && g.fence->GetCompletedValue() < v) {
        g.fence->SetEventOnCompletion(v, g.fence_event);
        WaitForSingleObject(g.fence_event, 1000);
    }
}

void ReleaseBackbuffers() {
    for (UINT i = 0; i < kMaxBuffers; ++i) SafeRelease(g.frames[i].backbuffer);
}

bool CreateBackbuffers(IDXGISwapChain3* sc) {
    DXGI_SWAP_CHAIN_DESC desc{};
    if (FAILED(sc->GetDesc(&desc)) || desc.BufferCount == 0 || desc.BufferCount > kMaxBuffers) return false;
    g.buffer_count = desc.BufferCount;
    g.width = desc.BufferDesc.Width;
    g.height = desc.BufferDesc.Height;
    UINT step = g.device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
    D3D12_CPU_DESCRIPTOR_HANDLE h = g.rtv_heap->GetCPUDescriptorHandleForHeapStart();
    for (UINT i = 0; i < g.buffer_count; ++i) {
        if (FAILED(sc->GetBuffer(i, IID_PPV_ARGS(&g.frames[i].backbuffer)))) return false;
        g.frames[i].rtv = h;
        g.device->CreateRenderTargetView(g.frames[i].backbuffer, nullptr, h);
        h.ptr += step;
    }
    return true;
}

void LoadFonts() {
    ImGuiIO& io = ImGui::GetIO();
    static const ImWchar ranges[] = {0x0020, 0x024F, 0x2010, 0x2027, 0};
    ImFontConfig cfg;
    cfg.OversampleH = 2;
    cfg.OversampleV = 2;
    // Loaded large and drawn scaled, so font size changes need no texture rebuild.
    g.body = io.Fonts->AddFontFromFileTTF("C:\\Windows\\Fonts\\seguisb.ttf", 48.f, &cfg, ranges);
    g.header = io.Fonts->AddFontFromFileTTF("C:\\Windows\\Fonts\\segoeuib.ttf", 32.f, &cfg, ranges);
    if (!g.body) g.body = io.Fonts->AddFontDefault();
    if (!g.header) g.header = g.body;
}

bool Init(IDXGISwapChain3* sc) {
    if (FAILED(sc->GetDevice(IID_PPV_ARGS(&g.device)))) return false;  // not a D3D12 swap chain

    DXGI_SWAP_CHAIN_DESC desc{};
    sc->GetDesc(&desc);
    g.format = desc.BufferDesc.Format;

    D3D12_DESCRIPTOR_HEAP_DESC rtv{};
    rtv.Type = D3D12_DESCRIPTOR_HEAP_TYPE_RTV;
    rtv.NumDescriptors = kMaxBuffers;
    if (FAILED(g.device->CreateDescriptorHeap(&rtv, IID_PPV_ARGS(&g.rtv_heap)))) return false;

    D3D12_DESCRIPTOR_HEAP_DESC srv{};
    srv.Type = D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
    srv.NumDescriptors = 1;
    srv.Flags = D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
    if (FAILED(g.device->CreateDescriptorHeap(&srv, IID_PPV_ARGS(&g.srv_heap)))) return false;

    for (UINT i = 0; i < kMaxBuffers; ++i)
        if (FAILED(g.device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&g.frames[i].allocator))))
            return false;
    if (FAILED(g.device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, g.frames[0].allocator, nullptr,
                                           IID_PPV_ARGS(&g.cmd))))
        return false;
    g.cmd->Close();
    if (FAILED(g.device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&g.fence)))) return false;
    g.fence_event = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    if (!CreateBackbuffers(sc)) return false;

    IMGUI_CHECKVERSION();
    ImGui::CreateContext();
    ImGuiIO& io = ImGui::GetIO();
    io.IniFilename = nullptr;  // write nothing into the game folder
    io.LogFilename = nullptr;
    io.ConfigFlags |= ImGuiConfigFlags_NoMouse | ImGuiConfigFlags_NoMouseCursorChange;
    LoadFonts();

    ImGui_ImplDX12_InitInfo info;
    info.Device = g.device;
    info.CommandQueue = g.queue;
    info.NumFramesInFlight = static_cast<int>(g.buffer_count);
    info.RTVFormat = g.format;
    info.DSVFormat = DXGI_FORMAT_UNKNOWN;
    info.SrvDescriptorHeap = g.srv_heap;
    info.LegacySingleSrvCpuDescriptor = g.srv_heap->GetCPUDescriptorHandleForHeapStart();
    info.LegacySingleSrvGpuDescriptor = g.srv_heap->GetGPUDescriptorHandleForHeapStart();
    if (!ImGui_ImplDX12_Init(&info)) return false;
    g.initialized = true;
    return true;
}

void Shutdown() {
    if (g.initialized) {
        WaitForGpu();
        ImGui_ImplDX12_Shutdown();
        ImGui::DestroyContext();
    }
    ReleaseBackbuffers();
    for (UINT i = 0; i < kMaxBuffers; ++i) SafeRelease(g.frames[i].allocator);
    SafeRelease(g.cmd);
    SafeRelease(g.fence);
    SafeRelease(g.rtv_heap);
    SafeRelease(g.srv_heap);
    SafeRelease(g.queue);
    SafeRelease(g.device);
    if (g.fence_event) CloseHandle(g.fence_event);
    g = Renderer{};
}

void Render(IDXGISwapChain3* sc) {
    if (g.unsupported || !g.queue) return;
    if (!g.initialized && !Init(sc)) {
        g.unsupported = true;
        GlobalFeed().SetStatus(Status::Unsupported);
        return;
    }
    if (!g.frames[0].backbuffer && !CreateBackbuffers(sc)) return;

    State state = GlobalFeed().Snapshot();
    UINT idx = sc->GetCurrentBackBufferIndex();
    if (idx >= g.buffer_count) return;
    FrameContext& f = g.frames[idx];
    if (g.fence->GetCompletedValue() < f.fence_value) {
        g.fence->SetEventOnCompletion(f.fence_value, g.fence_event);
        WaitForSingleObject(g.fence_event, 100);
    }

    ImGui_ImplDX12_NewFrame();
    ImGuiIO& io = ImGui::GetIO();
    io.DisplaySize = ImVec2(static_cast<float>(g.width), static_cast<float>(g.height));
    ImGui::NewFrame();
    DrawCaptions(state, g.body, g.header);
    ImGui::Render();

    f.allocator->Reset();
    g.cmd->Reset(f.allocator, nullptr);
    D3D12_RESOURCE_BARRIER barrier{};
    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    barrier.Transition.pResource = f.backbuffer;
    barrier.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    barrier.Transition.StateBefore = D3D12_RESOURCE_STATE_PRESENT;
    barrier.Transition.StateAfter = D3D12_RESOURCE_STATE_RENDER_TARGET;
    g.cmd->ResourceBarrier(1, &barrier);
    g.cmd->OMSetRenderTargets(1, &f.rtv, FALSE, nullptr);
    g.cmd->SetDescriptorHeaps(1, &g.srv_heap);
    ImGui_ImplDX12_RenderDrawData(ImGui::GetDrawData(), g.cmd);
    barrier.Transition.StateBefore = D3D12_RESOURCE_STATE_RENDER_TARGET;
    barrier.Transition.StateAfter = D3D12_RESOURCE_STATE_PRESENT;
    g.cmd->ResourceBarrier(1, &barrier);
    g.cmd->Close();
    ID3D12CommandList* lists[] = {g.cmd};
    g_execute_orig(g.queue, 1, lists);
    f.fence_value = ++g.fence_counter;
    g.queue->Signal(g.fence, f.fence_value);

    g.last_draw = GetTickCount64();
    GlobalFeed().SetStatus(Status::Rendering);
}

HRESULT STDMETHODCALLTYPE HookPresent(IDXGISwapChain3* sc, UINT sync, UINT flags) {
    if (!g_disabled && !(flags & DXGI_PRESENT_TEST)) {
        std::lock_guard<std::recursive_mutex> lock(g_render_mutex);
        if (!g_disabled) Render(sc);
    }
    return g_present_orig(sc, sync, flags);
}

HRESULT STDMETHODCALLTYPE HookResizeBuffers(IDXGISwapChain3* sc, UINT count, UINT w, UINT h, DXGI_FORMAT fmt, UINT flags) {
    {
        std::lock_guard<std::recursive_mutex> lock(g_render_mutex);
        if (g.initialized) {
            WaitForGpu();
            ReleaseBackbuffers();  // the swap chain can't resize while we hold its buffers
        }
    }
    HRESULT hr = g_resize_orig(sc, count, w, h, fmt, flags);
    return hr;  // buffers are re-fetched on the next Present
}

void STDMETHODCALLTYPE HookExecuteCommandLists(ID3D12CommandQueue* q, UINT n, ID3D12CommandList* const* lists) {
    if (!g.queue && !g_disabled && q->GetDesc().Type == D3D12_COMMAND_LIST_TYPE_DIRECT) {
        q->AddRef();
        g.queue = q;
    }
    g_execute_orig(q, n, lists);
}

// Reads the vtable addresses from a throwaway device, queue and swap chain on a
// hidden window of our own. The game's objects are not touched here.
bool FindTargets() {
    WNDCLASSEXW wc{sizeof(wc)};
    wc.lpfnWndProc = DefWindowProcW;
    wc.hInstance = GetModuleHandleW(nullptr);
    wc.lpszClassName = L"ArcaneCaptionsProbe";
    RegisterClassExW(&wc);
    HWND hwnd = CreateWindowExW(0, wc.lpszClassName, L"", WS_OVERLAPPEDWINDOW, 0, 0, 64, 64, nullptr, nullptr,
                                wc.hInstance, nullptr);
    bool ok = false;
    ID3D12Device* dev = nullptr;
    ID3D12CommandQueue* queue = nullptr;
    IDXGIFactory4* factory = nullptr;
    IDXGISwapChain1* sc = nullptr;
    if (hwnd && SUCCEEDED(D3D12CreateDevice(nullptr, D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&dev)))) {
        D3D12_COMMAND_QUEUE_DESC qd{};
        qd.Type = D3D12_COMMAND_LIST_TYPE_DIRECT;
        DXGI_SWAP_CHAIN_DESC1 sd{};
        sd.Width = 64;
        sd.Height = 64;
        sd.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        sd.SampleDesc.Count = 1;
        sd.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
        sd.BufferCount = 2;
        sd.SwapEffect = DXGI_SWAP_EFFECT_FLIP_DISCARD;
        if (SUCCEEDED(dev->CreateCommandQueue(&qd, IID_PPV_ARGS(&queue))) &&
            SUCCEEDED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))) &&
            SUCCEEDED(factory->CreateSwapChainForHwnd(queue, hwnd, &sd, nullptr, nullptr, &sc))) {
            void** sc_vt = *reinterpret_cast<void***>(sc);
            void** q_vt = *reinterpret_cast<void***>(queue);
            g_present_target = sc_vt[8];         // IDXGISwapChain::Present
            g_resize_target = sc_vt[13];         // IDXGISwapChain::ResizeBuffers
            g_execute_target = q_vt[10];         // ID3D12CommandQueue::ExecuteCommandLists
            ok = true;
        }
    }
    SafeRelease(sc);
    SafeRelease(factory);
    SafeRelease(queue);
    SafeRelease(dev);
    if (hwnd) DestroyWindow(hwnd);
    UnregisterClassW(wc.lpszClassName, wc.hInstance);
    return ok;
}

}  // namespace

bool InstallHooks() {
    if (!FindTargets()) return false;
    if (MH_Initialize() != MH_OK) return false;
    bool ok = MH_CreateHook(g_present_target, reinterpret_cast<void*>(&HookPresent),
                            reinterpret_cast<void**>(&g_present_orig)) == MH_OK &&
              MH_CreateHook(g_resize_target, reinterpret_cast<void*>(&HookResizeBuffers),
                            reinterpret_cast<void**>(&g_resize_orig)) == MH_OK &&
              MH_CreateHook(g_execute_target, reinterpret_cast<void*>(&HookExecuteCommandLists),
                            reinterpret_cast<void**>(&g_execute_orig)) == MH_OK &&
              MH_EnableHook(MH_ALL_HOOKS) == MH_OK;
    if (!ok) {
        MH_DisableHook(MH_ALL_HOOKS);
        MH_Uninitialize();
    }
    return ok;
}

void RemoveHooks() {
    g_disabled = true;
    MH_DisableHook(MH_ALL_HOOKS);
    Sleep(200);  // let any call already inside a hook finish
    {
        std::lock_guard<std::recursive_mutex> lock(g_render_mutex);
        Shutdown();
    }
    MH_Uninitialize();
}

}  // namespace captions
