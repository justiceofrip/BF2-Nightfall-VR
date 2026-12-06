// PS2Light: engine-level lighting layer for Battlefield 2 (Refractor 2, Direct3D 9).
//
// Loaded as dinput8.dll from the game folder (BF2.exe and BF2-VR.exe both import DINPUT8).
// DirectInput is forwarded to the system DLL. A worker thread patches the IDirect3D9(Ex) method
// tables so every device the process creates -- including the D3D9Ex device BF2-VR creates directly
// from System32 -- gets PS2Light's device hooks. The hooks are pass-through except where PostFX
// redirects the scene into an HDR target and runs the PlanetSide 2 post chain.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <intrin.h>
#include <d3d9.h>
#include <cstdio>
#include <share.h>
#include <cstdarg>
#include <vector>
#include "postfx.h"
extern "C" IMAGE_DOS_HEADER __ImageBase;

// ---------------------------------------------------------------- logging / config
static char g_dir[MAX_PATH];
static FILE* g_log;
static CRITICAL_SECTION g_logLock;

void Log(const char* fmt, ...)
{
    if (!g_log) return;
    EnterCriticalSection(&g_logLock);
    SYSTEMTIME st; GetLocalTime(&st);
    fprintf(g_log, "[%02d:%02d:%02d.%03d] ", st.wHour, st.wMinute, st.wSecond, st.wMilliseconds);
    va_list ap; va_start(ap, fmt); vfprintf(g_log, fmt, ap); va_end(ap);
    fputc('\n', g_log); fflush(g_log);
    LeaveCriticalSection(&g_logLock);
}

std::string GameDir() { return g_dir; }
std::string ConfigPath() { return std::string(g_dir) + "\\ps2light.ini"; }

// ---------------------------------------------------------------- dinput8 forwarding
typedef HRESULT(WINAPI* DirectInput8Create_t)(HINSTANCE, DWORD, REFIID, LPVOID*, LPUNKNOWN);
static DirectInput8Create_t g_realDI8;

static void LoadRealDinput()
{
    if (g_realDI8) return;
    char sys[MAX_PATH]; GetSystemDirectoryA(sys, MAX_PATH);
    strcat_s(sys, "\\dinput8.dll");
    HMODULE m = LoadLibraryA(sys);
    if (m) g_realDI8 = (DirectInput8Create_t)GetProcAddress(m, "DirectInput8Create");
}

extern "C" HRESULT WINAPI PS2L_DirectInput8Create(HINSTANCE h, DWORD v, REFIID r, LPVOID* o, LPUNKNOWN u)
{
    LoadRealDinput();
    return g_realDI8 ? g_realDI8(h, v, r, o, u) : E_FAIL;
}

// ---------------------------------------------------------------- vtable patching
static void* PatchSlot(void** vtbl, int index, void* fn)
{
    void* old = vtbl[index];
    if (old == fn) return nullptr;
    DWORD prot;
    VirtualProtect(&vtbl[index], sizeof(void*), PAGE_EXECUTE_READWRITE, &prot);
    vtbl[index] = fn;
    VirtualProtect(&vtbl[index], sizeof(void*), prot, &prot);
    return old;
}

enum { D3D9_CreateDevice = 16, D3D9Ex_CreateDeviceEx = 20 };
enum {
    DEV_Reset = 16, DEV_Present = 17, DEV_StretchRect = 34, DEV_SetRenderTarget = 37, DEV_SetDepthStencilSurface = 39,
    DEV_BeginScene = 41, DEV_EndScene = 42, DEV_Clear = 43, DEV_SetViewport = 47, DEV_SetRenderState = 57,
    DEV_SetTexture = 65, DEV_DrawPrimitive = 81, DEV_DrawIndexedPrimitive = 82, DEV_DrawPrimitiveUP = 83,
    DEV_DrawIndexedPrimitiveUP = 84, DEV_SetVertexDeclaration = 87, DEV_SetFVF = 89, DEV_SetVertexShader = 92,
    DEV_SetPixelShader = 107, DEVEX_PresentEx = 121, DEVEX_ResetEx = 132
};

static std::vector<DeviceOrig*> g_devVtbls;
static CRITICAL_SECTION g_hookLock;

DeviceOrig* Orig(IDirect3DDevice9* self)
{
    void** v = *(void***)self;
    for (auto* d : g_devVtbls) if (d->vtbl == v) return d;
    return nullptr;
}

#define IN_PS2L PostFX::Inside()
static void HookSwapChain(IDirect3DDevice9* dev);

static HRESULT WINAPI H_Reset(IDirect3DDevice9* d, D3DPRESENT_PARAMETERS* pp)
{
    PostFX::OnReset(d);
    HRESULT hr = Orig(d)->Reset(d, pp);
    if (SUCCEEDED(hr)) HookSwapChain(d);
    Log("Reset -> 0x%08x (%ux%u ms=%d windowed=%d)", hr, pp ? pp->BackBufferWidth : 0, pp ? pp->BackBufferHeight : 0,
        pp ? pp->MultiSampleType : 0, pp ? pp->Windowed : 0);
    return hr;
}
static HRESULT WINAPI H_ResetEx(IDirect3DDevice9Ex* d, D3DPRESENT_PARAMETERS* pp, D3DDISPLAYMODEEX* m)
{
    PostFX::OnReset(d);
    HRESULT hr = Orig(d)->ResetEx(d, pp, m);
    if (SUCCEEDED(hr)) HookSwapChain(d);
    Log("ResetEx -> 0x%08x", hr);
    return hr;
}
static HRESULT WINAPI H_Present(IDirect3DDevice9* d, const RECT* a, const RECT* b, HWND w, const RGNDATA* r)
{
    if (!IN_PS2L) PostFX::OnPresent(d);
    return Orig(d)->Present(d, a, b, w, r);
}
static HRESULT WINAPI H_PresentEx(IDirect3DDevice9Ex* d, const RECT* a, const RECT* b, HWND w, const RGNDATA* r, DWORD f)
{
    if (!IN_PS2L) PostFX::OnPresent(d);
    return Orig(d)->PresentEx(d, a, b, w, r, f);
}
static HRESULT WINAPI H_StretchRect(IDirect3DDevice9* d, IDirect3DSurface9* s, const RECT* sr, IDirect3DSurface9* t, const RECT* tr, D3DTEXTUREFILTERTYPE f)
{
    if (!IN_PS2L && PostFX::OnStretchRect(d, s, sr, t, tr)) return D3D_OK;
    return Orig(d)->StretchRect(d, s, sr, t, tr, f);
}
static HRESULT WINAPI H_SetRenderTarget(IDirect3DDevice9* d, DWORD i, IDirect3DSurface9* s)
{
    if (!IN_PS2L) s = PostFX::FilterRenderTarget(d, i, s);
    return Orig(d)->SetRenderTarget(d, i, s);
}
static HRESULT WINAPI H_SetDepthStencilSurface(IDirect3DDevice9* d, IDirect3DSurface9* s)
{
    if (!IN_PS2L) PostFX::OnDepth(d, s);
    return Orig(d)->SetDepthStencilSurface(d, s);
}
static HRESULT WINAPI H_BeginScene(IDirect3DDevice9* d)
{
    static bool first = true;
    if (first) { first = false; Log("first BeginScene through PS2Light (device %p table %p)", d, *(void**)d); }
    HRESULT hr = Orig(d)->BeginScene(d);
    if (!IN_PS2L && SUCCEEDED(hr)) PostFX::OnBeginScene(d);
    return hr;
}
static HRESULT WINAPI H_EndScene(IDirect3DDevice9* d)
{
    if (!IN_PS2L) PostFX::OnEndScene(d);
    return Orig(d)->EndScene(d);
}
static HRESULT WINAPI H_Clear(IDirect3DDevice9* d, DWORD n, const D3DRECT* r, DWORD f, D3DCOLOR c, float z, DWORD s)
{
    if (!IN_PS2L) PostFX::OnClear(d, f, c, n);
    return Orig(d)->Clear(d, n, r, f, c, z, s);
}
static HRESULT WINAPI H_SetViewport(IDirect3DDevice9* d, const D3DVIEWPORT9* vp)
{
    if (!IN_PS2L) PostFX::OnViewport(d, vp);
    return Orig(d)->SetViewport(d, vp);
}
static HRESULT WINAPI H_SetRenderState(IDirect3DDevice9* d, D3DRENDERSTATETYPE s, DWORD v)
{
    if (!IN_PS2L) v = PostFX::FilterRenderState(d, s, v);
    return Orig(d)->SetRenderState(d, s, v);
}
static HRESULT WINAPI H_SetTexture(IDirect3DDevice9* d, DWORD st, IDirect3DBaseTexture9* t)
{
    if (!IN_PS2L) { PostFX::OnTexture(d, st, t); t = PostFX::FilterTexture(d, st, t); }
    return Orig(d)->SetTexture(d, st, t);
}
// Draw hooks: PostFX decides a light gain; above 1 the same draw is issued again (additive passes only).
#define DRAW_HOOK(kind, CALL)                                                   \
    if (IN_PS2L) return CALL;                                                   \
    float g = PostFX::BeforeDraw(d, kind, t, n);                                \
    HRESULT hr = CALL;                                                          \
    if (g > 1.01f && SUCCEEDED(hr)) PostFX::Boost(d, g, [&] { CALL; });         \
    return hr;
static HRESULT WINAPI H_DrawPrimitive(IDirect3DDevice9* d, D3DPRIMITIVETYPE t, UINT a, UINT n)
{
    DRAW_HOOK("DP", Orig(d)->DrawPrimitive(d, t, a, n))
}
static HRESULT WINAPI H_DrawIndexedPrimitive(IDirect3DDevice9* d, D3DPRIMITIVETYPE t, INT b, UINT mi, UINT nv, UINT si, UINT n)
{
    DRAW_HOOK("DIP", Orig(d)->DrawIndexedPrimitive(d, t, b, mi, nv, si, n))
}
static HRESULT WINAPI H_DrawPrimitiveUP(IDirect3DDevice9* d, D3DPRIMITIVETYPE t, UINT n, const void* v, UINT st)
{
    DRAW_HOOK("DPUP", Orig(d)->DrawPrimitiveUP(d, t, n, v, st))
}
static HRESULT WINAPI H_DrawIndexedPrimitiveUP(IDirect3DDevice9* d, D3DPRIMITIVETYPE t, UINT mi, UINT nv, UINT n, const void* i, D3DFORMAT f, const void* v, UINT st)
{
    DRAW_HOOK("DIPUP", Orig(d)->DrawIndexedPrimitiveUP(d, t, mi, nv, n, i, f, v, st))
}
#undef DRAW_HOOK
static HRESULT WINAPI H_SetVertexDeclaration(IDirect3DDevice9* d, IDirect3DVertexDeclaration9* x)
{
    if (!IN_PS2L) PostFX::OnDecl(d, x);
    return Orig(d)->SetVertexDeclaration(d, x);
}
static HRESULT WINAPI H_SetFVF(IDirect3DDevice9* d, DWORD f)
{
    if (!IN_PS2L) PostFX::OnFVF(d, f);
    return Orig(d)->SetFVF(d, f);
}
static HRESULT WINAPI H_SetVertexShader(IDirect3DDevice9* d, IDirect3DVertexShader9* s)
{
    if (!IN_PS2L) PostFX::OnVS(d, s);
    return Orig(d)->SetVertexShader(d, s);
}
static HRESULT WINAPI H_SetPixelShader(IDirect3DDevice9* d, IDirect3DPixelShader9* s)
{
    if (!IN_PS2L) PostFX::OnPS(d, s);
    return Orig(d)->SetPixelShader(d, s);
}

// True if p is code inside the system d3d9.dll (the runtime's own functions: safe to chain to).
static bool IsSystemD3D9(void* p)
{
    static HMODULE sys;
    if (!sys)
    {
        char path[MAX_PATH]; GetSystemDirectoryA(path, MAX_PATH); strcat_s(path, "\\d3d9.dll");
        sys = GetModuleHandleA(path);
    }
    MEMORY_BASIC_INFORMATION mbi = {};
    return sys && VirtualQuery(p, &mbi, sizeof(mbi)) && mbi.AllocationBase == (void*)sys;
}

// Claim every slot we need in the device's method table. The D3D9 runtime keeps a per-device dispatch
// table on the heap and rewrites entries with its own functions after creation (and possibly later), so
// this runs again from the watch thread: any slot the runtime put back is re-claimed, chaining to the
// runtime function it now holds. Slots taken by another module (an overlay) are left alone and logged,
// because that module may already chain to us and re-claiming would recurse.
static int g_reclaims;
void HookDeviceTable(IDirect3DDevice9* dev, bool ex)
{
    EnterCriticalSection(&g_hookLock);
    void** v = *(void***)dev;
    DeviceOrig* o = Orig(dev);
    bool fresh = !o;
    if (fresh) { o = new DeviceOrig(); o->vtbl = v; g_devVtbls.push_back(o); }
    int claimed = 0;
#define HOOK(slot, field, fn) \
    if (v[slot] != (void*)fn && (fresh || IsSystemD3D9(v[slot]))) { o->field = (decltype(o->field))PatchSlot(v, slot, (void*)fn); claimed++; }
    HOOK(DEV_Reset, Reset, H_Reset);
    HOOK(DEV_Present, Present, H_Present);
    HOOK(DEV_StretchRect, StretchRect, H_StretchRect);
    HOOK(DEV_SetRenderTarget, SetRenderTarget, H_SetRenderTarget);
    HOOK(DEV_SetDepthStencilSurface, SetDepthStencilSurface, H_SetDepthStencilSurface);
    HOOK(DEV_BeginScene, BeginScene, H_BeginScene);
    HOOK(DEV_EndScene, EndScene, H_EndScene);
    HOOK(DEV_Clear, Clear, H_Clear);
    HOOK(DEV_SetViewport, SetViewport, H_SetViewport);
    HOOK(DEV_SetRenderState, SetRenderState, H_SetRenderState);
    HOOK(DEV_SetTexture, SetTexture, H_SetTexture);
    HOOK(DEV_DrawPrimitive, DrawPrimitive, H_DrawPrimitive);
    HOOK(DEV_DrawIndexedPrimitive, DrawIndexedPrimitive, H_DrawIndexedPrimitive);
    HOOK(DEV_DrawPrimitiveUP, DrawPrimitiveUP, H_DrawPrimitiveUP);
    HOOK(DEV_DrawIndexedPrimitiveUP, DrawIndexedPrimitiveUP, H_DrawIndexedPrimitiveUP);
    HOOK(DEV_SetVertexDeclaration, SetVertexDeclaration, H_SetVertexDeclaration);
    HOOK(DEV_SetFVF, SetFVF, H_SetFVF);
    HOOK(DEV_SetVertexShader, SetVertexShader, H_SetVertexShader);
    HOOK(DEV_SetPixelShader, SetPixelShader, H_SetPixelShader);
    if (ex)
    {
        HOOK(DEVEX_PresentEx, PresentEx, H_PresentEx);
        HOOK(DEVEX_ResetEx, ResetEx, H_ResetEx);
    }
#undef HOOK
    if (claimed && (fresh || g_reclaims++ < 20))
        Log("%s device table %p: claimed %d slots (EndScene chains to %p)", fresh ? "hooked" : "re-claimed", v, claimed, o->EndScene);
    LeaveCriticalSection(&g_hookLock);
}

// ---- swap chain Present: BF2 presents through the implicit swap chain, not IDirect3DDevice9::Present
typedef HRESULT(WINAPI* SwapPresent_t)(IDirect3DSwapChain9*, const RECT*, const RECT*, HWND, const RGNDATA*, DWORD);
struct SwapHook { void** vtbl; IDirect3DSwapChain9* sc; IDirect3DDevice9* dev; SwapPresent_t Present; };
static std::vector<SwapHook> g_swaps;
enum { SC_Present = 3 };

static HRESULT WINAPI H_SwapPresent(IDirect3DSwapChain9* sc, const RECT* a, const RECT* b, HWND w, const RGNDATA* r, DWORD f)
{
    SwapPresent_t orig = nullptr; IDirect3DDevice9* dev = nullptr;
    EnterCriticalSection(&g_hookLock);
    void** v = *(void***)sc;
    for (auto& s : g_swaps) if (s.vtbl == v) { orig = s.Present; if (s.sc == sc) dev = s.dev; }
    LeaveCriticalSection(&g_hookLock);
    if (dev && !IN_PS2L) PostFX::OnPresent(dev);
    return orig(sc, a, b, w, r, f);
}

static void ClaimSwapTables()
{
    EnterCriticalSection(&g_hookLock);
    for (auto& s : g_swaps)
    {
        void** v = s.vtbl;
        if (v[SC_Present] != (void*)H_SwapPresent && IsSystemD3D9(v[SC_Present]))
        {
            s.Present = (SwapPresent_t)PatchSlot(v, SC_Present, (void*)H_SwapPresent);
            for (auto& o : g_swaps) if (o.vtbl == v) o.Present = s.Present;
            if (g_reclaims++ < 40) Log("claimed swap chain table %p Present (chains to %p)", v, s.Present);
        }
    }
    LeaveCriticalSection(&g_hookLock);
}

// Called on the game thread (device creation, after Reset).
static void HookSwapChain(IDirect3DDevice9* dev)
{
    IDirect3DSwapChain9* sc = nullptr;
    if (FAILED(dev->GetSwapChain(0, &sc)) || !sc) { Log("GetSwapChain failed"); return; }
    EnterCriticalSection(&g_hookLock);
    void** v = *(void***)sc;
    bool known = false;
    for (auto& s : g_swaps) if (s.sc == sc && s.vtbl == v) known = true;
    if (!known)
    {
        SwapHook h = { v, sc, dev, nullptr };
        for (auto& s : g_swaps) if (s.vtbl == v && s.Present) h.Present = s.Present;
        if (v[SC_Present] != (void*)H_SwapPresent) h.Present = (SwapPresent_t)PatchSlot(v, SC_Present, (void*)H_SwapPresent);
        g_swaps.push_back(h);
        Log("hooked swap chain %p table %p Present (chains to %p)", sc, v, h.Present);
    }
    LeaveCriticalSection(&g_hookLock);
    sc->Release();
}

struct Watched { IDirect3DDevice9* dev; bool ex; void* foreign[3]; };
static std::vector<Watched> g_watched;
static const int kWatchSlots[3] = { DEV_BeginScene, DEV_EndScene, DEV_Present };

static void** ReadTable(void* obj)
{
    __try { return *(void***)obj; } __except (EXCEPTION_EXECUTE_HANDLER) { return nullptr; }
}

static DWORD WINAPI WatchThread(LPVOID)
{
    for (;;)
    {
        Sleep(100);
        EnterCriticalSection(&g_hookLock);
        std::vector<Watched> list = g_watched;
        LeaveCriticalSection(&g_hookLock);
        for (size_t i = 0; i < list.size(); i++)
        {
            void** v = ReadTable(list[i].dev);
            if (!v) continue;
            HookDeviceTable(list[i].dev, list[i].ex);
            ClaimSwapTables();
            for (int s = 0; s < 3; s++)
            {
                void* f = v[kWatchSlots[s]];
                if (IsSystemD3D9(f) || f == list[i].foreign[s]) continue;
                MEMORY_BASIC_INFORMATION mbi = {}; char mod[MAX_PATH] = "?";
                if (VirtualQuery(f, &mbi, sizeof(mbi)) && mbi.AllocationBase) GetModuleFileNameA((HMODULE)mbi.AllocationBase, mod, MAX_PATH);
                if (mbi.AllocationBase != (void*)&__ImageBase)
                    Log("device table %p slot %d now held by %p (%s)", v, kWatchSlots[s], f, mod);
                EnterCriticalSection(&g_hookLock);
                g_watched[i].foreign[s] = f;
                LeaveCriticalSection(&g_hookLock);
            }
        }
    }
}

static void HookDevice(IDirect3DDevice9* dev, bool ex)
{
    HookDeviceTable(dev, ex);
    HookSwapChain(dev);
    EnterCriticalSection(&g_hookLock);
    g_watched.push_back({ dev, ex, {} });
    static bool started;
    if (!started) { started = true; CloseHandle(CreateThread(nullptr, 0, WatchThread, nullptr, 0, nullptr)); }
    LeaveCriticalSection(&g_hookLock);
}

// Fallback when an overlay (e.g. Discord, Steam, RTSS) wraps Direct3DCreate9/CreateDevice so
// Hook_CreateDevice never fires: D3DXCreateEffect still receives the live IDirect3DDevice9*.
void EnsureDeviceHooked(IDirect3DDevice9* dev)
{
    if (!dev) return;
    EnterCriticalSection(&g_hookLock);
    bool known = false;
    for (auto& w : g_watched) if (w.dev == dev) { known = true; break; }
    LeaveCriticalSection(&g_hookLock);
    if (known) return;

    bool isEx = false;
    IDirect3DDevice9Ex* exDev = nullptr;
    if (SUCCEEDED(dev->QueryInterface(__uuidof(IDirect3DDevice9Ex), (void**)&exDev)) && exDev)
    {
        isEx = true;
        exDev->Release();
    }
    Log("late-hooked device %p (ex=%d) via D3DXCreateEffect (CreateDevice was bypassed by an overlay)", dev, isEx);
    FxPatch_Install(dev);
    HookDevice(dev, isEx);
}

typedef HRESULT(WINAPI* CreateDevice_t)(IDirect3D9*, UINT, D3DDEVTYPE, HWND, DWORD, D3DPRESENT_PARAMETERS*, IDirect3DDevice9**);
typedef HRESULT(WINAPI* CreateDeviceEx_t)(IDirect3D9Ex*, UINT, D3DDEVTYPE, HWND, DWORD, D3DPRESENT_PARAMETERS*, D3DDISPLAYMODEEX*, IDirect3DDevice9Ex**);
struct ApiVtbl { void** vtbl; CreateDevice_t CreateDevice; CreateDeviceEx_t CreateDeviceEx; };
static ApiVtbl g_api[2];

static ApiVtbl* FindApi(void* self)
{
    void** v = *(void***)self;
    for (auto& a : g_api) if (a.vtbl == v) return &a;
    return nullptr;
}

static HRESULT WINAPI Hook_CreateDevice(IDirect3D9* d3d, UINT a, D3DDEVTYPE t, HWND w, DWORD f, D3DPRESENT_PARAMETERS* pp, IDirect3DDevice9** out)
{
    HRESULT hr = FindApi(d3d)->CreateDevice(d3d, a, t, w, f, pp, out);
    Log("CreateDevice -> 0x%08x  %ux%u fmt=%d ms=%d windowed=%d flags=0x%x autoDepth=%d fmt=%d", hr, pp->BackBufferWidth, pp->BackBufferHeight,
        pp->BackBufferFormat, pp->MultiSampleType, pp->Windowed, f, pp->EnableAutoDepthStencil, pp->AutoDepthStencilFormat);
    if (SUCCEEDED(hr) && out && *out) { FxPatch_Install(*out); HookDevice(*out, false); }
    return hr;
}

static HRESULT WINAPI Hook_CreateDeviceEx(IDirect3D9Ex* d3d, UINT a, D3DDEVTYPE t, HWND w, DWORD f, D3DPRESENT_PARAMETERS* pp, D3DDISPLAYMODEEX* m, IDirect3DDevice9Ex** out)
{
    HRESULT hr = FindApi(d3d)->CreateDeviceEx(d3d, a, t, w, f, pp, m, out);
    Log("CreateDeviceEx -> 0x%08x  %ux%u fmt=%d ms=%d windowed=%d flags=0x%x", hr, pp->BackBufferWidth, pp->BackBufferHeight,
        pp->BackBufferFormat, pp->MultiSampleType, pp->Windowed, f);
    if (SUCCEEDED(hr) && out && *out) { FxPatch_Install(*out); HookDevice(*out, true); }
    return hr;
}

static DWORD WINAPI InstallThread(LPVOID)
{
    char sys[MAX_PATH]; GetSystemDirectoryA(sys, MAX_PATH);
    strcat_s(sys, "\\d3d9.dll");
    HMODULE d3d9 = LoadLibraryA(sys);    // pin the system DLL; vtables live in it
    if (!d3d9) { Log("cannot load %s", sys); return 0; }
    auto create9 = (IDirect3D9 * (WINAPI*)(UINT))GetProcAddress(d3d9, "Direct3DCreate9");
    auto create9ex = (HRESULT(WINAPI*)(UINT, IDirect3D9Ex**))GetProcAddress(d3d9, "Direct3DCreate9Ex");

    EnterCriticalSection(&g_hookLock);
    if (IDirect3D9* api = create9 ? create9(D3D_SDK_VERSION) : nullptr)
    {
        void** v = *(void***)api;
        g_api[0].vtbl = v;
        g_api[0].CreateDevice = (CreateDevice_t)PatchSlot(v, D3D9_CreateDevice, (void*)Hook_CreateDevice);
        Log("IDirect3D9 vtable %p patched", v);
        api->Release();
    }
    IDirect3D9Ex* apiEx = nullptr;
    if (create9ex && SUCCEEDED(create9ex(D3D_SDK_VERSION, &apiEx)))
    {
        void** v = *(void***)apiEx;
        if (v == g_api[0].vtbl)
        {   // one class implements both; CreateDevice already hooked
            g_api[0].CreateDeviceEx = (CreateDeviceEx_t)PatchSlot(v, D3D9Ex_CreateDeviceEx, (void*)Hook_CreateDeviceEx);
            g_api[1] = g_api[0];
        }
        else
        {
            g_api[1].vtbl = v;
            g_api[1].CreateDevice = (CreateDevice_t)PatchSlot(v, D3D9_CreateDevice, (void*)Hook_CreateDevice);
            g_api[1].CreateDeviceEx = (CreateDeviceEx_t)PatchSlot(v, D3D9Ex_CreateDeviceEx, (void*)Hook_CreateDeviceEx);
        }
        Log("IDirect3D9Ex vtable %p patched (shared=%d)", v, v == g_api[0].vtbl);
        apiEx->Release();
    }
    LeaveCriticalSection(&g_hookLock);
    FxPatch_Early();
    return 0;
}

static LONG WINAPI UnhandledCrashFilter(EXCEPTION_POINTERS* ep)
{
    if (ep && ep->ExceptionRecord && ep->ContextRecord)
    {
        DWORD code = ep->ExceptionRecord->ExceptionCode;
        // Ignore SetThreadName (0x406D1388), OutputDebugString (0x40010006/A), RPC, and breakpoints
        if (code == 0x406D1388 || code == 0x40010006 || code == 0x4001000A ||
            code == EXCEPTION_BREAKPOINT || code == EXCEPTION_SINGLE_STEP)
            return EXCEPTION_CONTINUE_SEARCH;
        static LONG s_crashLogs = 0;
        if (InterlockedIncrement(&s_crashLogs) > 8) return EXCEPTION_CONTINUE_SEARCH;
        void* addr = ep->ExceptionRecord->ExceptionAddress;
        HMODULE mod = nullptr;
        char modName[MAX_PATH] = "?";
        if (GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                               (LPCSTR)addr, &mod) && mod)
        {
            GetModuleFileNameA(mod, modName, MAX_PATH);
        }
        const char* base = strrchr(modName, '\\');
        DWORD rva = mod ? (DWORD)((BYTE*)addr - (BYTE*)mod) : 0;
        DWORD* sp = (DWORD*)ep->ContextRecord->Esp;
        Log("CRASH: code=0x%08X eip=%p (%s+0x%X) eax=%08X ecx=%08X edx=%08X esp=%p",
            code, addr, base ? base + 1 : modName, rva,
            ep->ContextRecord->Eax, ep->ContextRecord->Ecx, ep->ContextRecord->Edx, sp);
        if (code == EXCEPTION_ACCESS_VIOLATION && ep->ExceptionRecord->NumberParameters >= 2)
            Log("CRASH: access=%s target=%p",
                ep->ExceptionRecord->ExceptionInformation[0] ? "WRITE" : "READ",
                (void*)ep->ExceptionRecord->ExceptionInformation[1]);
        if (sp && !IsBadReadPtr(sp, 32))
            Log("CRASH stack: %08X %08X %08X %08X %08X %08X %08X %08X",
                sp[0], sp[1], sp[2], sp[3], sp[4], sp[5], sp[6], sp[7]);
    }
    return EXCEPTION_CONTINUE_SEARCH;
}

typedef int (WINAPI* MessageBoxA_t)(HWND, LPCSTR, LPCSTR, UINT);
typedef void (WINAPI* ExitProcess_t)(UINT);
static MessageBoxA_t g_origMessageBoxA = nullptr;
static ExitProcess_t g_origExitProcess = nullptr;

static int WINAPI Hook_MessageBoxA(HWND w, LPCSTR text, LPCSTR cap, UINT type)
{
    Log("MSGBOX: [%s] %s (ret=%p)", cap ? cap : "", text ? text : "", _ReturnAddress());
    return g_origMessageBoxA ? g_origMessageBoxA(w, text, cap, type) : IDOK;
}

static void WINAPI Hook_ExitProcess(UINT code)
{
    Log("EXITPROCESS: code=%u (ret=%p)", code, _ReturnAddress());
    if (g_origExitProcess) g_origExitProcess(code);
}

static void HookMainExeIat()
{
    BYTE* base = (BYTE*)GetModuleHandleA(nullptr);
    if (!base) return;
    auto* dos = (IMAGE_DOS_HEADER*)base;
    if (dos->e_magic != IMAGE_DOS_SIGNATURE) return;
    auto* nt = (IMAGE_NT_HEADERS*)(base + dos->e_lfanew);
    auto& dir = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
    if (!dir.VirtualAddress) return;
    for (auto* imp = (IMAGE_IMPORT_DESCRIPTOR*)(base + dir.VirtualAddress); imp->Name; imp++)
    {
        const char* dll = (const char*)(base + imp->Name);
        if (_stricmp(dll, "USER32.dll") != 0 && _stricmp(dll, "KERNEL32.dll") != 0) continue;
        auto* oft = (IMAGE_THUNK_DATA*)(base + (imp->OriginalFirstThunk ? imp->OriginalFirstThunk : imp->FirstThunk));
        auto* ft = (IMAGE_THUNK_DATA*)(base + imp->FirstThunk);
        for (; oft->u1.AddressOfData; oft++, ft++)
        {
            if (IMAGE_SNAP_BY_ORDINAL(oft->u1.Ordinal)) continue;
            const char* name = (const char*)((IMAGE_IMPORT_BY_NAME*)(base + oft->u1.AddressOfData))->Name;
            if (strcmp(name, "MessageBoxA") == 0)
            {
                DWORD p; VirtualProtect(&ft->u1.Function, sizeof(void*), PAGE_EXECUTE_READWRITE, &p);
                g_origMessageBoxA = (MessageBoxA_t)(uintptr_t)ft->u1.Function;
                ft->u1.Function = (ULONG_PTR)Hook_MessageBoxA;
                VirtualProtect(&ft->u1.Function, sizeof(void*), p, &p);
            }
            else if (strcmp(name, "ExitProcess") == 0)
            {
                DWORD p; VirtualProtect(&ft->u1.Function, sizeof(void*), PAGE_EXECUTE_READWRITE, &p);
                g_origExitProcess = (ExitProcess_t)(uintptr_t)ft->u1.Function;
                ft->u1.Function = (ULONG_PTR)Hook_ExitProcess;
                VirtualProtect(&ft->u1.Function, sizeof(void*), p, &p);
            }
        }
    }
}

BOOL WINAPI DllMain(HINSTANCE inst, DWORD reason, LPVOID)
{
    if (reason == DLL_PROCESS_ATTACH)
    {
        DisableThreadLibraryCalls(inst);
        GetModuleFileNameA(inst, g_dir, MAX_PATH);
        if (char* s = strrchr(g_dir, '\\')) *s = 0;
        InitializeCriticalSection(&g_logLock);
        InitializeCriticalSection(&g_hookLock);
        char logPath[MAX_PATH]; sprintf_s(logPath, "%s\\ps2light.log", g_dir);
        g_log = _fsopen(logPath, "w", _SH_DENYWR);   // readable while the game runs
        SetUnhandledExceptionFilter(UnhandledCrashFilter);
        HookMainExeIat();
        char exe[MAX_PATH]; GetModuleFileNameA(nullptr, exe, MAX_PATH);
        Log("PS2Light v2 loaded into %s", exe);
        PostFX::LoadConfig();
        // Patch before the game creates its device (seconds later); not from DllMain (loader lock).
        CloseHandle(CreateThread(nullptr, 0, InstallThread, nullptr, 0, nullptr));
    }
    return TRUE;
}
