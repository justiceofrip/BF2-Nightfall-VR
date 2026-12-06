#pragma once
#include <d3d9.h>
#include <string>
#include <functional>

void Log(const char* fmt, ...);
std::string ConfigPath();
std::string GameDir();

// Original (unhooked) device methods, looked up by the device's method table.
struct DeviceOrig
{
    void** vtbl = nullptr;
    HRESULT(WINAPI* Reset)(IDirect3DDevice9*, D3DPRESENT_PARAMETERS*) = nullptr;
    HRESULT(WINAPI* Present)(IDirect3DDevice9*, const RECT*, const RECT*, HWND, const RGNDATA*) = nullptr;
    HRESULT(WINAPI* StretchRect)(IDirect3DDevice9*, IDirect3DSurface9*, const RECT*, IDirect3DSurface9*, const RECT*, D3DTEXTUREFILTERTYPE) = nullptr;
    HRESULT(WINAPI* SetRenderTarget)(IDirect3DDevice9*, DWORD, IDirect3DSurface9*) = nullptr;
    HRESULT(WINAPI* SetDepthStencilSurface)(IDirect3DDevice9*, IDirect3DSurface9*) = nullptr;
    HRESULT(WINAPI* BeginScene)(IDirect3DDevice9*) = nullptr;
    HRESULT(WINAPI* EndScene)(IDirect3DDevice9*) = nullptr;
    HRESULT(WINAPI* Clear)(IDirect3DDevice9*, DWORD, const D3DRECT*, DWORD, D3DCOLOR, float, DWORD) = nullptr;
    HRESULT(WINAPI* SetViewport)(IDirect3DDevice9*, const D3DVIEWPORT9*) = nullptr;
    HRESULT(WINAPI* SetRenderState)(IDirect3DDevice9*, D3DRENDERSTATETYPE, DWORD) = nullptr;
    HRESULT(WINAPI* SetTexture)(IDirect3DDevice9*, DWORD, IDirect3DBaseTexture9*) = nullptr;
    HRESULT(WINAPI* DrawPrimitive)(IDirect3DDevice9*, D3DPRIMITIVETYPE, UINT, UINT) = nullptr;
    HRESULT(WINAPI* DrawIndexedPrimitive)(IDirect3DDevice9*, D3DPRIMITIVETYPE, INT, UINT, UINT, UINT, UINT) = nullptr;
    HRESULT(WINAPI* DrawPrimitiveUP)(IDirect3DDevice9*, D3DPRIMITIVETYPE, UINT, const void*, UINT) = nullptr;
    HRESULT(WINAPI* DrawIndexedPrimitiveUP)(IDirect3DDevice9*, D3DPRIMITIVETYPE, UINT, UINT, UINT, const void*, D3DFORMAT, const void*, UINT) = nullptr;
    HRESULT(WINAPI* SetVertexDeclaration)(IDirect3DDevice9*, IDirect3DVertexDeclaration9*) = nullptr;
    HRESULT(WINAPI* SetFVF)(IDirect3DDevice9*, DWORD) = nullptr;
    HRESULT(WINAPI* SetVertexShader)(IDirect3DDevice9*, IDirect3DVertexShader9*) = nullptr;
    HRESULT(WINAPI* SetPixelShader)(IDirect3DDevice9*, IDirect3DPixelShader9*) = nullptr;
    HRESULT(WINAPI* PresentEx)(IDirect3DDevice9Ex*, const RECT*, const RECT*, HWND, const RGNDATA*, DWORD) = nullptr;
    HRESULT(WINAPI* ResetEx)(IDirect3DDevice9Ex*, D3DPRESENT_PARAMETERS*, D3DDISPLAYMODEEX*) = nullptr;
};
DeviceOrig* Orig(IDirect3DDevice9* dev);
void EnsureDeviceHooked(IDirect3DDevice9* dev);

// fxpatch.cpp: PS2 point-light falloff in BF2's own shaders (patched at compile time)
struct DeferredSpot
{
    float origin[3], invRange;
    float dir[3], cosOuter;
    float color[3], cosInner;
};

struct VehicleLampQuad
{
    float center[3];
    float right[3];
    float up[3];
    float normal[3];
    float halfW, halfH;
    float kind; // 0 = circular halogen headlight, 1 = superellipse ruby-red brake light
};

void FxPatch_Early();                         // before the renderer loads (install thread)
void FxPatch_Install(IDirect3DDevice9* dev);
void FxPatch_Report();
void FxPatch_BoostLightLimits(bool force = false);
void FxPatch_SetWorldCameraPhase(bool inWorld);
void FxPatch_Set1PSway(bool active, const float mCamSway[16]);
bool FxPatch_GetCameraMatrices(float outView[16], float outProj[16], float outCamPos[3]);
struct TracerBeam
{
    float tail[3];
    float head[3];
    float halfW;
    float kind; // 2.0 = US amber-crimson, 3.0 = MEC emerald-green, 4.0 = 25mm/tank molten gold
    float fade; // 0..1 intensity
};

int  FxPatch_GatherVehicleSpots(const float camPos[3], DeferredSpot* outSpots, int maxSpots,
                                VehicleLampQuad* outLamps = nullptr, int maxLamps = 0, int* outLampCount = nullptr);
int  FxPatch_GatherTracers(const float camPos[3], const float view[16], const float proj[16],
                           TracerBeam* outBeams, int maxBeams);
bool FxPatch_IsCamInVehicle(const float camPos[3], bool isFirstPerson);
bool FxPatch_IsInsideVehicleCabin(const float camPos[3]);
void FxPatch_SetLocalVehLightOff(bool off);
void FxPatch_ClearActiveVehicles();
int  FxPatch_ConsumeLocalShots();

namespace PostFX
{
    void LoadConfig();
    bool Inside();                       // true while PS2Light itself is issuing device calls

    void OnBeginScene(IDirect3DDevice9* dev);
    void OnEndScene(IDirect3DDevice9* dev);
    void OnPresent(IDirect3DDevice9* dev);
    void OnReset(IDirect3DDevice9* dev);
    IDirect3DSurface9* FilterRenderTarget(IDirect3DDevice9* dev, DWORD index, IDirect3DSurface9* surf);
    // returns the light gain for this draw (1 = draw once). Above 1 the caller re-issues the draw via Boost.
    float BeforeDraw(IDirect3DDevice9* dev, const char* kind, D3DPRIMITIVETYPE type, UINT prims);
    // re-issues an additive draw so its total contribution is g times the original (g > 1)
    void Boost(IDirect3DDevice9* dev, float g, const std::function<void()>& draw);
    // swaps BF2's 8-bit terrain light buffer for PS2Light's FP16 copy of it, so boosted light pools keep > 1
    IDirect3DBaseTexture9* FilterTexture(IDirect3DDevice9* dev, DWORD stage, IDirect3DBaseTexture9* tex);

    // state tracking (the game's device is a pure device: Get* of render states does not work)
    DWORD FilterRenderState(IDirect3DDevice9* dev, D3DRENDERSTATETYPE s, DWORD v);
    void OnFVF(IDirect3DDevice9* dev, DWORD fvf);
    void OnDecl(IDirect3DDevice9* dev, void* decl);
    void OnVS(IDirect3DDevice9* dev, void* vs);
    void OnPS(IDirect3DDevice9* dev, void* ps);
    void OnTexture(IDirect3DDevice9* dev, DWORD stage, void* tex);
    void OnClear(IDirect3DDevice9* dev, DWORD flags, D3DCOLOR color, DWORD rects);
    void OnViewport(IDirect3DDevice9* dev, const D3DVIEWPORT9* vp);
    void OnDepth(IDirect3DDevice9* dev, IDirect3DSurface9* s);
    // returns true when PS2Light performed the copy itself (game copying the backbuffer during an HDR frame)
    bool OnStretchRect(IDirect3DDevice9* dev, IDirect3DSurface9* src, const RECT* srcRect, IDirect3DSurface9* dst, const RECT* dstRect);
}
