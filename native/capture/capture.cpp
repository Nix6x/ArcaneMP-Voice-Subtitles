// arcane_capture: writes the sound one Windows process plays to stdout.
//
// Usage:
//   arcane_capture --pid <process id>   sound of that process (and its children)
//   arcane_capture --system             everything playing on the default output
//
// It uses WASAPI process loopback (Windows 10 2004 / build 19041 or newer),
// the same API the Windows sound mixer uses to read a process's audio after it
// has been mixed. It never opens the target process for reading or writing:
// the only handle it takes is SYNCHRONIZE, to notice when the process exits.
//
// Output on stdout (binary):
//   "AVSC"  4 bytes
//   uint32  sample rate (little endian)
//   uint32  channel count
//   then interleaved signed 16-bit samples until the process exits.
// When the process plays nothing, silence is written so the stream keeps time.
// Errors go to stderr as one line starting with "error:".
//
// Licence: same as this repository. Builds with MSVC or MinGW-w64.

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <audioclient.h>
#include <mmdeviceapi.h>
#include <propidl.h>
#include <fcntl.h>
#include <io.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#include <vector>

namespace {

// --- Declarations missing from older SDKs / MinGW (names prefixed to avoid
// clashing with the real ones where they do exist). ---

enum AvsActivationType { AVS_ACTIVATION_TYPE_DEFAULT = 0, AVS_ACTIVATION_TYPE_PROCESS_LOOPBACK = 1 };
enum AvsLoopbackMode { AVS_LOOPBACK_INCLUDE_TREE = 0, AVS_LOOPBACK_EXCLUDE_TREE = 1 };

struct AvsProcessLoopbackParams {
  DWORD TargetProcessId;
  DWORD ProcessLoopbackMode;
};
struct AvsActivationParams {
  DWORD ActivationType;
  AvsProcessLoopbackParams ProcessLoopbackParams;
};

const IID IID_AvsAsyncOp = {0x72A22D78, 0xCDE4, 0x431D, {0xB8, 0xCC, 0x84, 0x3A, 0x71, 0x19, 0x9B, 0x6D}};
const IID IID_AvsCompletionHandler = {0x41D949AB, 0x9862, 0x444A, {0x80, 0xF6, 0xC2, 0x61, 0x33, 0x4D, 0xA5, 0xEB}};
const IID IID_AvsAgileObject = {0x94EA2B94, 0xE9CC, 0x49E0, {0xC0, 0xFF, 0xEE, 0x64, 0xCA, 0x8F, 0x5B, 0x90}};
const IID IID_AvsAudioClient = {0x1CB9AD4C, 0xDBFA, 0x4C32, {0xB1, 0x78, 0xC2, 0xF5, 0x68, 0xA7, 0x03, 0xB2}};
const IID IID_AvsAudioCaptureClient = {0xC8ADBD64, 0xE71E, 0x48A0, {0xA4, 0xDE, 0x18, 0x5C, 0x39, 0x5C, 0xD3, 0x17}};
const IID IID_AvsMMDeviceEnumerator = {0xA95664D2, 0x9614, 0x4F35, {0xA7, 0x46, 0xDE, 0x8D, 0xB6, 0x36, 0x17, 0xE6}};
const CLSID CLSID_AvsMMDeviceEnumerator = {0xBCDE0395, 0xE52F, 0x467C, {0x8E, 0x3D, 0xC4, 0x57, 0x92, 0x91, 0x69, 0x2E}};

struct AvsAsyncOp : public IUnknown {
  virtual HRESULT STDMETHODCALLTYPE GetActivateResult(HRESULT* activateResult, IUnknown** activatedInterface) = 0;
};
struct AvsCompletionHandlerBase : public IUnknown {
  virtual HRESULT STDMETHODCALLTYPE ActivateCompleted(AvsAsyncOp* op) = 0;
};

using ActivateFn = HRESULT(WINAPI*)(LPCWSTR, REFIID, PROPVARIANT*, AvsCompletionHandlerBase*, AvsAsyncOp**);

class CompletionHandler final : public AvsCompletionHandlerBase {
 public:
  CompletionHandler() { done_ = CreateEventW(nullptr, TRUE, FALSE, nullptr); }
  ~CompletionHandler() { CloseHandle(done_); }

  HRESULT STDMETHODCALLTYPE QueryInterface(REFIID riid, void** out) override {
    if (!out) return E_POINTER;
    if (IsEqualIID(riid, IID_IUnknown) || IsEqualIID(riid, IID_AvsCompletionHandler) ||
        IsEqualIID(riid, IID_AvsAgileObject)) {
      *out = static_cast<AvsCompletionHandlerBase*>(this);
      AddRef();
      return S_OK;
    }
    *out = nullptr;
    return E_NOINTERFACE;
  }
  ULONG STDMETHODCALLTYPE AddRef() override { return InterlockedIncrement(&refs_); }
  ULONG STDMETHODCALLTYPE Release() override {
    ULONG n = InterlockedDecrement(&refs_);
    if (n == 0) delete this;
    return n;
  }
  HRESULT STDMETHODCALLTYPE ActivateCompleted(AvsAsyncOp* op) override {
    HRESULT hr = E_FAIL;
    IUnknown* unk = nullptr;
    if (SUCCEEDED(op->GetActivateResult(&hr, &unk)) && SUCCEEDED(hr) && unk) {
      hr = unk->QueryInterface(IID_AvsAudioClient, reinterpret_cast<void**>(&client_));
      unk->Release();
    }
    result_ = hr;
    SetEvent(done_);
    return S_OK;
  }

  HANDLE done_ = nullptr;
  HRESULT result_ = E_PENDING;
  IAudioClient* client_ = nullptr;

 private:
  LONG refs_ = 1;
};

void fail(const char* what, HRESULT hr) {
  fprintf(stderr, "error: %s (0x%08lx)\n", what, static_cast<unsigned long>(hr));
  fflush(stderr);
}

IAudioClient* activate_process_loopback(DWORD pid) {
  HMODULE mod = LoadLibraryW(L"Mmdevapi.dll");
  auto activate = mod ? reinterpret_cast<ActivateFn>(GetProcAddress(mod, "ActivateAudioInterfaceAsync")) : nullptr;
  if (!activate) {
    fail("this Windows version has no ActivateAudioInterfaceAsync", E_NOTIMPL);
    return nullptr;
  }
  AvsActivationParams params{};
  params.ActivationType = AVS_ACTIVATION_TYPE_PROCESS_LOOPBACK;
  params.ProcessLoopbackParams.TargetProcessId = pid;
  params.ProcessLoopbackParams.ProcessLoopbackMode = AVS_LOOPBACK_INCLUDE_TREE;
  PROPVARIANT pv;
  PropVariantInit(&pv);
  pv.vt = VT_BLOB;
  pv.blob.cbSize = sizeof(params);
  pv.blob.pBlobData = reinterpret_cast<BYTE*>(&params);

  auto* handler = new CompletionHandler();
  AvsAsyncOp* op = nullptr;
  HRESULT hr = activate(L"VAD\\Process_Loopback", IID_AvsAudioClient, &pv, handler, &op);
  if (FAILED(hr)) {
    fail("process loopback activation failed (needs Windows 10 version 2004 or newer)", hr);
    handler->Release();
    return nullptr;
  }
  WaitForSingleObject(handler->done_, 10000);
  IAudioClient* client = handler->client_;
  hr = handler->result_;
  if (op) op->Release();
  handler->Release();
  if (FAILED(hr) || !client) {
    fail("process loopback activation failed", FAILED(hr) ? hr : E_FAIL);
    return nullptr;
  }
  return client;
}

IAudioClient* activate_default_render() {
  IMMDeviceEnumerator* en = nullptr;
  HRESULT hr = CoCreateInstance(CLSID_AvsMMDeviceEnumerator, nullptr, CLSCTX_ALL, IID_AvsMMDeviceEnumerator,
                                reinterpret_cast<void**>(&en));
  if (FAILED(hr)) {
    fail("no audio device enumerator", hr);
    return nullptr;
  }
  IMMDevice* dev = nullptr;
  hr = en->GetDefaultAudioEndpoint(eRender, eConsole, &dev);
  en->Release();
  if (FAILED(hr)) {
    fail("no default output device", hr);
    return nullptr;
  }
  IAudioClient* client = nullptr;
  hr = dev->Activate(IID_AvsAudioClient, CLSCTX_ALL, nullptr, reinterpret_cast<void**>(&client));
  dev->Release();
  if (FAILED(hr)) {
    fail("could not open the output device", hr);
    return nullptr;
  }
  return client;
}

WAVEFORMATEX pcm16(DWORD rate, WORD channels) {
  WAVEFORMATEX f{};
  f.wFormatTag = WAVE_FORMAT_PCM;
  f.nChannels = channels;
  f.nSamplesPerSec = rate;
  f.wBitsPerSample = 16;
  f.nBlockAlign = static_cast<WORD>(channels * 2);
  f.nAvgBytesPerSec = rate * f.nBlockAlign;
  return f;
}

// How a captured frame is laid out, so it can be turned into int16.
struct Layout {
  DWORD rate = 0;
  WORD channels = 0;
  bool is_float = false;
  WORD bits = 16;
};

bool layout_of(const WAVEFORMATEX* f, Layout* out) {
  out->rate = f->nSamplesPerSec;
  out->channels = f->nChannels;
  out->bits = f->wBitsPerSample;
  if (f->wFormatTag == WAVE_FORMAT_IEEE_FLOAT) {
    out->is_float = true;
  } else if (f->wFormatTag == WAVE_FORMAT_EXTENSIBLE && f->cbSize >= 22) {
    const auto* ext = reinterpret_cast<const WAVEFORMATEXTENSIBLE*>(f);
    static const GUID kFloat = {0x00000003, 0x0000, 0x0010, {0x80, 0x00, 0x00, 0xaa, 0x00, 0x38, 0x9b, 0x71}};
    out->is_float = IsEqualGUID(ext->SubFormat, kFloat) != 0;
  } else if (f->wFormatTag != WAVE_FORMAT_PCM) {
    return false;
  }
  return out->is_float ? out->bits == 32 : (out->bits == 16 || out->bits == 24 || out->bits == 32);
}

void write_all(const void* data, size_t bytes) {
  const char* p = static_cast<const char*>(data);
  while (bytes) {
    size_t n = fwrite(p, 1, bytes, stdout);
    if (n == 0) ExitProcess(0);  // reader went away
    p += n;
    bytes -= n;
  }
}

void convert(const BYTE* src, UINT32 frames, const Layout& l, std::vector<int16_t>& out) {
  const size_t n = static_cast<size_t>(frames) * l.channels;
  out.resize(n);
  if (l.is_float) {
    const float* f = reinterpret_cast<const float*>(src);
    for (size_t i = 0; i < n; ++i) {
      float v = f[i] * 32767.0f;
      out[i] = static_cast<int16_t>(v > 32767.0f ? 32767 : (v < -32768.0f ? -32768 : v));
    }
  } else if (l.bits == 16) {
    memcpy(out.data(), src, n * 2);
  } else if (l.bits == 24) {
    for (size_t i = 0; i < n; ++i) out[i] = static_cast<int16_t>(src[i * 3 + 1] | (src[i * 3 + 2] << 8));
  } else {
    const int32_t* s = reinterpret_cast<const int32_t*>(src);
    for (size_t i = 0; i < n; ++i) out[i] = static_cast<int16_t>(s[i] >> 16);
  }
}

}  // namespace

int wmain(int argc, wchar_t** argv) {
  DWORD pid = 0;
  bool system_wide = false;
  for (int i = 1; i < argc; ++i) {
    if (wcscmp(argv[i], L"--pid") == 0 && i + 1 < argc) {
      pid = static_cast<DWORD>(wcstoul(argv[++i], nullptr, 10));
    } else if (wcscmp(argv[i], L"--system") == 0) {
      system_wide = true;
    }
  }
  if (!pid && !system_wide) {
    fprintf(stderr, "usage: arcane_capture --pid <id> | --system\n");
    return 2;
  }
  _setmode(_fileno(stdout), _O_BINARY);

  HRESULT hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
  if (FAILED(hr)) {
    fail("COM init failed", hr);
    return 1;
  }

  HANDLE target = nullptr;
  if (pid) {
    // SYNCHRONIZE only: lets us wait for the process to exit, nothing else.
    target = OpenProcess(SYNCHRONIZE, FALSE, pid);
    if (!target) {
      fail("that process is not running", HRESULT_FROM_WIN32(GetLastError()));
      return 1;
    }
  }

  IAudioClient* client = system_wide ? activate_default_render() : activate_process_loopback(pid);
  if (!client) return 1;

  HANDLE ev = CreateEventW(nullptr, FALSE, FALSE, nullptr);
  const REFERENCE_TIME buffer = 2000000;  // 200 ms
  Layout layout;
  if (system_wide) {
    WAVEFORMATEX* mix = nullptr;
    hr = client->GetMixFormat(&mix);
    if (FAILED(hr) || !layout_of(mix, &layout)) {
      fail("unsupported output format", FAILED(hr) ? hr : E_FAIL);
      return 1;
    }
    hr = client->Initialize(AUDCLNT_SHAREMODE_SHARED, AUDCLNT_STREAMFLAGS_LOOPBACK | AUDCLNT_STREAMFLAGS_EVENTCALLBACK,
                            buffer, 0, mix, nullptr);
    CoTaskMemFree(mix);
  } else {
    // Process loopback has no mix format of its own: ask for 16 kHz mono (what
    // speech recognition wants) and fall back to common rates if refused.
    const DWORD rates[] = {16000, 48000, 44100};
    const WORD chans[] = {1, 2, 2};
    const DWORD convert_flags = 0x80000000 /*AUTOCONVERTPCM*/ | 0x08000000 /*SRC_DEFAULT_QUALITY*/;
    hr = E_FAIL;
    for (int extra = 0; extra < 2 && FAILED(hr); ++extra) {
      for (int k = 0; k < 3 && FAILED(hr); ++k) {
        WAVEFORMATEX f = pcm16(rates[k], chans[k]);
        DWORD flags = AUDCLNT_STREAMFLAGS_LOOPBACK | AUDCLNT_STREAMFLAGS_EVENTCALLBACK | (extra ? convert_flags : 0);
        hr = client->Initialize(AUDCLNT_SHAREMODE_SHARED, flags, buffer, 0, &f, nullptr);
        if (SUCCEEDED(hr)) layout_of(&f, &layout);
      }
    }
  }
  if (FAILED(hr)) {
    fail("could not start audio capture", hr);
    return 1;
  }
  IAudioCaptureClient* capture = nullptr;
  if (FAILED(hr = client->SetEventHandle(ev)) ||
      FAILED(hr = client->GetService(IID_AvsAudioCaptureClient, reinterpret_cast<void**>(&capture))) ||
      FAILED(hr = client->Start())) {
    fail("could not start audio capture", hr);
    return 1;
  }

  const char magic[4] = {'A', 'V', 'S', 'C'};
  const uint32_t header[2] = {layout.rate, layout.channels};
  write_all(magic, 4);
  write_all(header, sizeof(header));
  fflush(stdout);

  LARGE_INTEGER freq, start, now;
  QueryPerformanceFrequency(&freq);
  QueryPerformanceCounter(&start);
  uint64_t frames_written = 0;
  std::vector<int16_t> samples;
  std::vector<int16_t> silence;

  for (;;) {
    if (target && WaitForSingleObject(target, 0) == WAIT_OBJECT_0) break;  // game closed
    WaitForSingleObject(ev, 100);

    UINT32 packet = 0;
    while (SUCCEEDED(capture->GetNextPacketSize(&packet)) && packet > 0) {
      BYTE* data = nullptr;
      UINT32 frames = 0;
      DWORD flags = 0;
      if (FAILED(capture->GetBuffer(&data, &frames, &flags, nullptr, nullptr))) break;
      if (flags & AUDCLNT_BUFFERFLAGS_SILENT) {
        samples.assign(static_cast<size_t>(frames) * layout.channels, 0);
      } else {
        convert(data, frames, layout, samples);
      }
      capture->ReleaseBuffer(frames);
      write_all(samples.data(), samples.size() * sizeof(int16_t));
      frames_written += frames;
    }

    // Keep time while nothing is playing: top up with silence so the reader
    // can tell that a sentence has ended.
    QueryPerformanceCounter(&now);
    const double elapsed = static_cast<double>(now.QuadPart - start.QuadPart) / freq.QuadPart;
    const uint64_t expected = static_cast<uint64_t>(elapsed * layout.rate);
    const uint64_t slack = layout.rate / 5;  // 200 ms
    if (expected > frames_written + slack) {
      const uint64_t gap = expected - frames_written - slack / 2;
      silence.assign(static_cast<size_t>(gap) * layout.channels, 0);
      write_all(silence.data(), silence.size() * sizeof(int16_t));
      frames_written += gap;
    }
    fflush(stdout);
  }

  client->Stop();
  capture->Release();
  client->Release();
  CloseHandle(ev);
  if (target) CloseHandle(target);
  CoUninitialize();
  return 0;
}
