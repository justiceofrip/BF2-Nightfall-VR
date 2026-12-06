// PS2Light post chain + HDR scene redirect + frame tracer.
//
// HDR mode (hdr=1): at the start of each frame the game's backbuffer is swapped for an FP16 render
// target of the same size and MSAA, so additive glows, stacked particles and bright lights keep values
// above 1.0 instead of clipping. Before the HUD is drawn (hudRule) -- or at EndScene / Present when no
// boundary is found -- the PlanetSide 2 chain runs from the FP16 scene into the real backbuffer and the
// rest of the frame draws there untouched.
//
// LDR mode (hdr=0): the chain runs at EndScene on the 8-bit target (once per target per frame).
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <d3d9.h>
#include <cstdio>
#include <share.h>
#include <cmath>
#include <map>
#include <set>
#include <vector>
#include "postfx.h"

#include "sh_vs_fullscreen.h"
#include "sh_ps_bloom_prep.h"
#include "sh_ps_box4.h"
#include "sh_ps_gauss7.h"
#include "sh_ps_up4.h"
#include "sh_ps_composite.h"
#include "sh_ps_copy.h"
#include "sh_ps_deferred_lights.h"
#include "sh_vs_lamp3d.h"
#include "sh_ps_lamp3d.h"

namespace PostFX
{
// ---------------------------------------------------------------- config (hot-reloaded)
struct Config
{
    int   enabled = 1;
    int   hdr = 1;                    // redirect the backbuffer into an FP16 target
    int   hudRule = 4;                // 0 none (post at EndScene), 1 first XYZRHW draw, 2 first z-off draw, 3 second BeginScene, 4 depth buffer unbound
    int   minSceneDraws = 40;         // a frame needs this many depth-tested draws to count as 3D (menus are copied untouched)
    int   minTargetWidth = 640;
    int   logFrames = 30;
    int   debugView = 0;              // 1 bloom only, 2 mark pixels above 1.0
    int   trace = 0;                  // change the value to trace the next frame into ps2light_trace.txt (F9 also works)
    // PS2 chain
    float exposure = 1.6f;            // BF2 display values -> PS2 exposed units (1/WhitePoint equivalent)
    float gamma = 2.2f;               // decode of BF2's display-referred output
    float bloomStrength = 0.15f;      // PS2 Indar: 0.15 midnight, 0.10 dawn/dusk, 0.05 noon
    float bloomClamp = 64.0f;
    float caScale = 8.0f;             // PS2 CA-Bloom: texels at the bloom level, scaled by r^2
    float vignette = 0.2f;
    int   overbright = 1;
    float grade = 1.0f;
    float contrast = 0.55f;
    float tintR = -0.01f, tintG = 0.0f, tintB = 0.04f;
    // HDR light energy: BF2's per-light additive passes and glow sprites each stay <= 1, so the HDR
    // target alone never goes over white. These gains re-issue those draws (fractional via blend factor).
    float lightGain = 2.0f;           // per-light additive passes (objects, terrain light buffer, first-person)
    float lightGainFirstPerson = 1.0f;   // the same passes on the first-person weapon/arms (lights sit right on them)
    float glowGain = 4.0f;           // additive sprites without depth writes (coronas, flares, muzzle flash, tracers)
    int   hdrLightBuffer = 1;         // feed the terrain an FP16 light buffer so boosted pools go above 1
    int   softParticles = 1;          // PS2 depth fade on BF2's particles (needs shaderPatch=1)
    float softParticleScale = 1.0f;   // fade distance multiplier (in particle sizes; live reload)
    float softParticleBias = 0.0f;    // depth bias in meters toward camera (live reload)
    // INTZ screen-space deferred vehicle SpotLights + PS2 atmospheric height fog
    int   deferredLights = 1;         // 80m conical PS2 headlight beams with gel shaping + volumetric scatter
    float spotIntensity = 2.05f;      // headlight brightness multiplier in HDR scene space
    float spotVolumetric = 0.045f;    // subtle air-scatter cone haze strength (0 = off)
    int   heightFog = 1;              // PS2 exponential height fog on world geometry (sky untouched)
    float fogDensity = 0.0028f;
    float fogHeight = 0.0f;           // 0 = auto ground-relative (camPos.y - 2.0m), else world Y base
    float fogFalloff = 0.045f;        // vertical decay rate (higher = hugs streets lower)
    float fogMax = 0.28f;             // max distant fog opacity
    float fogR = 0.012f, fogG = 0.020f, fogB = 0.040f;
    // Scalable All-Maps Nightfall (procedural starfield/moon sky + moonlight world shaders + midnight fog)
    int   globalNight = 0;            // 0 = native (day maps stay day, 6 Nightfall maps stay night; press F8 live to toggle!), 1 = force night, 2 = auto night on all maps
    float nightBrightness = 1.0f;     // moonlight ambient brightness multiplier (0.5..2.0, live reload)
    // 1:1 BF4 (Frostbite 3) unified RenderView 1P weapon kinematics (walk/sprint figure-8 sway, strafe tilt, mouse inertia, landing dip, recoil kick)
    int   bf4Sway = 1;                // 1 = enabled (auto-disabled under RFX.dll / VR and in vehicles)
    float bf4SwayScale = 1.0f;        // overall amplitude multiplier (live reload)
} g_cfg;

static FILETIME g_cfgTime;
static DWORD g_lastCfgCheck;
static int g_lastTraceValue;
static bool g_traceArm;

static float GetF(const char* key, float def)
{
    char buf[64];
    GetPrivateProfileStringA("ps2light", key, "", buf, sizeof(buf), ConfigPath().c_str());
    return buf[0] ? (float)atof(buf) : def;
}

void LoadConfig()
{
    Config c;
#define F(name) c.name = GetF(#name, c.name)
#define I(name) c.name = (int)GetF(#name, (float)c.name)
    I(enabled); I(hdr); I(hudRule); I(minSceneDraws); I(minTargetWidth); I(logFrames); I(debugView); I(trace);
    F(exposure); F(gamma); F(bloomStrength); F(bloomClamp); F(caScale); F(vignette); I(overbright);
    F(grade); F(contrast); F(tintR); F(tintG); F(tintB);
    F(lightGain); F(lightGainFirstPerson); F(glowGain); I(hdrLightBuffer); I(softParticles);
    F(softParticleScale); F(softParticleBias);
    I(deferredLights); F(spotIntensity); F(spotVolumetric);
    I(heightFog); F(fogDensity); F(fogHeight); F(fogFalloff); F(fogMax); F(fogR); F(fogG); F(fogB);
    I(globalNight); F(nightBrightness);
    I(bf4Sway); F(bf4SwayScale);
    if (c.globalNight < 0) c.globalNight = 0; if (c.globalNight > 2) c.globalNight = 2;
    if (c.nightBrightness < 0.35f) c.nightBrightness = 0.35f; if (c.nightBrightness > 2.5f) c.nightBrightness = 2.5f;
    if (c.bf4SwayScale < 0.0f) c.bf4SwayScale = 0.0f; if (c.bf4SwayScale > 2.5f) c.bf4SwayScale = 2.5f;
    if (c.lightGain < 1) c.lightGain = 1; if (c.lightGain > 16) c.lightGain = 16;
    if (c.lightGainFirstPerson < 1) c.lightGainFirstPerson = 1; if (c.lightGainFirstPerson > 16) c.lightGainFirstPerson = 16;
    if (c.glowGain < 1) c.glowGain = 1;   if (c.glowGain > 16) c.glowGain = 16;
    if (c.softParticleScale < 0.05f) c.softParticleScale = 0.05f;
    if (c.softParticleScale > 10.0f) c.softParticleScale = 10.0f;
#undef F
#undef I
    static bool loaded;
    if (loaded && c.trace != g_lastTraceValue) g_traceArm = true;   // changing the value traces the next frame
    g_lastTraceValue = c.trace;
    loaded = true;
    g_cfg = c;
    WIN32_FILE_ATTRIBUTE_DATA a;
    if (GetFileAttributesExA(ConfigPath().c_str(), GetFileExInfoStandard, &a)) g_cfgTime = a.ftLastWriteTime;
    Log("config: enabled=%d hdr=%d hudRule=%d exposure=%.2f bloom=%.2f ca=%.1f vignette=%.2f overbright=%d grade=%.2f debug=%d lightGain=%.2f glowGain=%.2f hdrLightBuffer=%d softParticles=%d (scale=%.2f bias=%.2f) deferred=%d (spot=%.2f vol=%.3f) fog=%d globalNight=%d (bright=%.2f)",
        c.enabled, c.hdr, c.hudRule, c.exposure, c.bloomStrength, c.caScale, c.vignette, c.overbright, c.grade, c.debugView,
        c.lightGain, c.glowGain, c.hdrLightBuffer, c.softParticles, c.softParticleScale, c.softParticleBias,
        c.deferredLights, c.spotIntensity, c.spotVolumetric, c.heightFog, c.globalNight, c.nightBrightness);
}

static void MaybeReloadConfig()
{
    DWORD now = GetTickCount();
    if (now - g_lastCfgCheck < 500) return;
    g_lastCfgCheck = now;
    WIN32_FILE_ATTRIBUTE_DATA a;
    if (GetFileAttributesExA(ConfigPath().c_str(), GetFileExInfoStandard, &a) && CompareFileTime(&a.ftLastWriteTime, &g_cfgTime) != 0)
        LoadConfig();
}

static bool g_inside;
bool Inside() { return g_inside; }
struct InsideScope { bool prev; InsideScope() : prev(g_inside) { g_inside = true; } ~InsideScope() { g_inside = prev; } };

// ---------------------------------------------------------------- GPU resources
struct Shaders
{
    IDirect3DVertexShader9* vs = nullptr;
    IDirect3DVertexShader9* vsLamp = nullptr;
    IDirect3DPixelShader9 *prep = nullptr, *box4 = nullptr, *gauss = nullptr, *up = nullptr, *composite = nullptr, *copy = nullptr, *deferred = nullptr, *lamp = nullptr;
    IDirect3DVertexDeclaration9* decl = nullptr;
    IDirect3DVertexDeclaration9* lampDecl = nullptr;
    IDirect3DStateBlock9* state = nullptr;
    bool ok = false;
};

struct RT
{
    IDirect3DTexture9* tex = nullptr;
    IDirect3DSurface9* surf = nullptr;
    UINT w = 0, h = 0;
    void Release() { if (surf) surf->Release(); if (tex) tex->Release(); surf = nullptr; tex = nullptr; }
    bool Create(IDirect3DDevice9* d, UINT W, UINT H, D3DFORMAT f)
    {
        w = W; h = H;
        if (FAILED(d->CreateTexture(W, H, 1, D3DUSAGE_RENDERTARGET, f, D3DPOOL_DEFAULT, &tex, nullptr))) return false;
        tex->GetSurfaceLevel(0, &surf);
        return true;
    }
};

enum { LEVELS = 7 };          // 1/2 .. 1/128, as PS2's Downsample1..7
enum { BLOOM_STAGES = 6 };    // Gaussian + sum on 1/128 .. 1/4

struct Targets
{
    RT scene;
    RT down[LEVELS];
    RT tmp[LEVELS];
    void Release() { scene.Release(); for (auto& r : down) r.Release(); for (auto& r : tmp) r.Release(); }
};

struct Frame
{
    bool active = false;          // HDR redirect running this frame
    bool postDone = false;
    unsigned scenes = 0;          // BeginScene calls since Present
    DWORD startTick = 0;
    unsigned draws = 0, zDraws = 0, hdrDraws = 0, fpDraws = 0;
    std::set<IDirect3DSurface9*> processed;   // LDR mode: targets already processed this frame
    // light boost
    bool firstPerson = false;     // past the depth-only clear that precedes the first-person weapon
    bool lightBufDone = false;    // BF2 has copied its terrain light accumulation out of the scene target
    bool lightBufFresh = false;   // ds.copy holds this frame's light buffer (FP16)
    std::set<void*> lightBufDecls;   // vertex formats used while accumulating it (terrain)
    unsigned boostLight = 0, boostGlow = 0, boostTerrain = 0;
    // soft particles & deferred lighting
    bool depthResolved = false;   // ds.softDepth holds this frame's opaque scene depth
    bool depthDirty = false;      // depth-writing draws since then
    unsigned depthResolves = 0;
    bool deferredDone = false;    // INTZ deferred SpotLights + height fog already applied this frame
    int deferredSpots = 0;
    float maxFogLum = 0.0f;       // highest non-black native D3DRS_FOGCOLOR luminance seen this 3D frame
    bool has1pSway = false;       // c248..c251 exact near-plane-independent 1P BF4 sway registers ready
    float sway1pRegs[16] = { 1,0,0,0, 0,1,0,0, 0,0,1,0, 1,1,1,1 };
};

struct DeviceState
{
    Shaders sh;
    std::map<unsigned long long, Targets> targets;
    IDirect3DSurface9* hdr = nullptr;      // FP16 stand-in for the backbuffer
    RT copy;                               // resolve of hdr for the game's own backbuffer copies
    D3DSURFACE_DESC hdrDesc = {};
    IDirect3DSurface9* bb = nullptr;       // real backbuffer (ref held during a redirected frame)
    IDirect3DSurface9* rt0 = nullptr;      // currently bound colour target 0 (tracked)
    Frame frame;
    unsigned prevFpDraws = 0;
    float lastMapFogLum = 0.0f;            // latched map fog luminance for Global Nightfall auto-detect
    bool  lastNightActive = false;
    // tracked state
    DWORD fvf = 0; void* decl = nullptr; void* vs = nullptr; void* ps = nullptr; void* tex0 = nullptr; void* tex[4] = {};
    DWORD z = 1, zw = 1, ab = 0, src = 2, dst = 1, at = 0, cull = 2, blendFactor = 0xFFFFFFFF;
    IDirect3DBaseTexture9* lightBuf = nullptr;   // the game's terrain light-buffer texture (not ref-counted)
    IDirect3DTexture9* softDepth = nullptr;      // INTZ copy of the scene depth (RESZ resolve), sampler 12
    UINT softW = 0, softH = 0;
    IDirect3DTexture9* farDepth = nullptr;       // 1x1 depth 1.0: bound whenever there is no scene depth (fade = 1)
    bool softFailed = false;
    bool broken = false;
    bool hdrFailed = false;
};
static std::map<IDirect3DDevice9*, DeviceState> g_dev;
static unsigned g_frames, g_endScenes;

// ---------------------------------------------------------------- trace
static FILE* g_trace;
static unsigned g_traceSeq;

static const char* FmtName(D3DFORMAT f)
{
    switch (f)
    {
    case D3DFMT_A8R8G8B8: return "A8R8G8B8"; case D3DFMT_X8R8G8B8: return "X8R8G8B8";
    case D3DFMT_A16B16G16R16F: return "RGBA16F"; case D3DFMT_R32F: return "R32F"; case D3DFMT_R16F: return "R16F";
    case D3DFMT_A2R10G10B10: return "A2R10G10B10"; case D3DFMT_R5G6B5: return "R5G6B5"; case D3DFMT_G16R16F: return "G16R16F";
    case D3DFMT_D24S8: return "D24S8"; case D3DFMT_D16: return "D16"; case D3DFMT_D24X8: return "D24X8";
    default: { static char b[16]; sprintf_s(b, "fmt%d", (int)f); return b; }
    }
}

static void Tr(const char* fmt, ...)
{
    if (!g_trace) return;
    fprintf(g_trace, "%5u ", g_traceSeq++);
    va_list ap; va_start(ap, fmt); vfprintf(g_trace, fmt, ap); va_end(ap);
    fputc('\n', g_trace);
}

static void SaveGlowTextures(DeviceState& ds);

static const char* SurfName(DeviceState& ds, IDirect3DSurface9* s)
{
    static char b[96];
    if (!s) return "null";
    if (s == ds.bb) return "BB";
    if (s == ds.hdr) return "HDR";
    D3DSURFACE_DESC d; s->GetDesc(&d);
    sprintf_s(b, "%p(%ux%u %s ms%d)", s, d.Width, d.Height, FmtName(d.Format), d.MultiSampleType);
    return b;
}

// ---------------------------------------------------------------- drawing helpers
static bool CreateShaders(IDirect3DDevice9* d, Shaders& s)
{
    bool ok = SUCCEEDED(d->CreateVertexShader((const DWORD*)g_vs_fullscreen, &s.vs));
    ok = ok && SUCCEEDED(d->CreateVertexShader((const DWORD*)g_vs_lamp3d, &s.vsLamp));
#define PSH(field, blob) ok = ok && SUCCEEDED(d->CreatePixelShader((const DWORD*)blob, &s.field))
    PSH(prep, g_ps_bloom_prep); PSH(box4, g_ps_box4); PSH(gauss, g_ps_gauss7); PSH(up, g_ps_up4);
    PSH(composite, g_ps_composite); PSH(copy, g_ps_copy); PSH(deferred, g_ps_deferred_lights); PSH(lamp, g_ps_lamp3d);
#undef PSH
    D3DVERTEXELEMENT9 el[] = {
        { 0, 0, D3DDECLTYPE_FLOAT4, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_POSITION, 0 },
        { 0, 16, D3DDECLTYPE_FLOAT2, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_TEXCOORD, 0 },
        D3DDECL_END() };
    ok = ok && SUCCEEDED(d->CreateVertexDeclaration(el, &s.decl));
    D3DVERTEXELEMENT9 lel[] = {
        { 0, 0, D3DDECLTYPE_FLOAT4, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_POSITION, 0 },
        { 0, 16, D3DDECLTYPE_FLOAT4, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_TEXCOORD, 0 },
        D3DDECL_END() };
    ok = ok && SUCCEEDED(d->CreateVertexDeclaration(lel, &s.lampDecl));
    s.ok = ok;
    return ok;
}

static bool CreateTargets(IDirect3DDevice9* d, Targets& t, UINT w, UINT h, D3DFORMAT sceneFmt)
{
    if (!t.scene.Create(d, w, h, sceneFmt)) return false;
    for (int i = 0; i < LEVELS; i++)
    {
        UINT bw = max(1u, w >> (i + 1)), bh = max(1u, h >> (i + 1));
        if (!t.down[i].Create(d, bw, bh, D3DFMT_A16B16G16R16F)) return false;
        if (!t.tmp[i].Create(d, bw, bh, D3DFMT_A16B16G16R16F)) return false;
    }
    return true;
}

struct V { float x, y, z, w, u, v; };

static void SetTarget(IDirect3DDevice9* d, IDirect3DSurface9* s, UINT w, UINT h)
{
    d->SetRenderTarget(0, s);
    D3DVIEWPORT9 vp = { 0, 0, w, h, 0, 1 };
    d->SetViewport(&vp);
    float hp[4] = { -1.0f / w, -1.0f / h, 0, 0 };
    d->SetVertexShaderConstantF(3, hp, 1);
}
static void SetTarget(IDirect3DDevice9* d, const RT& rt) { SetTarget(d, rt.surf, rt.w, rt.h); }

static void Quad(IDirect3DDevice9* d)
{
    static const V q[4] = { { -1, 1, 0, 1, 0, 0 }, { 1, 1, 0, 1, 1, 0 }, { -1, -1, 0, 1, 0, 1 }, { 1, -1, 0, 1, 1, 1 } };
    d->DrawPrimitiveUP(D3DPT_TRIANGLESTRIP, 2, q, sizeof(V));
}

static void Tex(IDirect3DDevice9* d, int stage, IDirect3DTexture9* t)
{
    d->SetTexture(stage, t);
    d->SetSamplerState(stage, D3DSAMP_MINFILTER, D3DTEXF_LINEAR);
    d->SetSamplerState(stage, D3DSAMP_MAGFILTER, D3DTEXF_LINEAR);
    d->SetSamplerState(stage, D3DSAMP_MIPFILTER, D3DTEXF_NONE);
    d->SetSamplerState(stage, D3DSAMP_ADDRESSU, D3DTADDRESS_CLAMP);
    d->SetSamplerState(stage, D3DSAMP_ADDRESSV, D3DTADDRESS_CLAMP);
    d->SetSamplerState(stage, D3DSAMP_SRGBTEXTURE, 0);
}

static void PS(IDirect3DDevice9* d, IDirect3DPixelShader9* ps, const RT& src)
{
    d->SetPixelShader(ps);
    float tx[4] = { 1.0f / src.w, 1.0f / src.h, (float)src.w, (float)src.h };
    d->SetPixelShaderConstantF(0, tx, 1);
}
static void P(IDirect3DDevice9* d, int reg, float a, float b = 0, float c = 0, float e = 0)
{
    float p[4] = { a, b, c, e };
    d->SetPixelShaderConstantF(reg, p, 1);
}

static bool IsGlobalNightActive(const DeviceState& ds)
{
    if (!g_cfg.enabled) return false;
    if (g_cfg.globalNight == 1) return true;
    if (g_cfg.globalNight == 2) return ds.lastMapFogLum >= 0.24f;
    return false;
}

static bool IsNightAtmosphere(const DeviceState& ds)
{
    return IsGlobalNightActive(ds) || (ds.lastMapFogLum < 0.24f);
}

// ---------------------------------------------------------------- the chain
// src: scene colour surface (may be MSAA). dst: where the final image goes (may equal src).
static void Run(IDirect3DDevice9* d, DeviceState& ds, IDirect3DSurface9* src, IDirect3DSurface9* dst, bool tonemap)
{
    InsideScope inside;
    D3DSURFACE_DESC sd; src->GetDesc(&sd);
    D3DSURFACE_DESC dd; dst->GetDesc(&dd);
    if (!ds.sh.ok && !CreateShaders(d, ds.sh)) { Log("shader creation failed"); ds.broken = true; return; }

    D3DFORMAT sceneFmt = sd.Format == D3DFMT_A16B16G16R16F ? D3DFMT_A16B16G16R16F : D3DFMT_A8R8G8B8;
    unsigned long long key = ((unsigned long long)sd.Width << 33) | ((unsigned long long)sd.Height << 1) | (sceneFmt == D3DFMT_A16B16G16R16F);
    auto it = ds.targets.find(key);
    if (it == ds.targets.end())
    {
        Targets t;
        if (!CreateTargets(d, t, sd.Width, sd.Height, sceneFmt))
        {
            Log("target creation failed for %ux%u %s", sd.Width, sd.Height, FmtName(sceneFmt));
            t.Release(); ds.broken = true; return;
        }
        Log("created post targets for %ux%u %s", sd.Width, sd.Height, FmtName(sceneFmt));
        it = ds.targets.emplace(key, t).first;
    }
    Targets& t = it->second;

    if (FAILED(d->StretchRect(src, nullptr, t.scene.surf, nullptr, D3DTEXF_NONE))) { Log("StretchRect resolve failed (%s)", FmtName(sd.Format)); ds.broken = true; return; }

    // --- state save
    if (!ds.sh.state && FAILED(d->CreateStateBlock(D3DSBT_ALL, &ds.sh.state))) { Log("CreateStateBlock failed"); ds.broken = true; return; }
    ds.sh.state->Capture();
    IDirect3DSurface9 *oldRT = nullptr, *oldRT1 = nullptr, *oldDS = nullptr;
    d->GetRenderTarget(0, &oldRT);
    d->GetRenderTarget(1, &oldRT1);
    d->GetDepthStencilSurface(&oldDS);
    D3DVIEWPORT9 oldVP; d->GetViewport(&oldVP);

    d->SetRenderTarget(1, nullptr);
    d->SetDepthStencilSurface(nullptr);
    d->SetVertexDeclaration(ds.sh.decl);
    d->SetVertexShader(ds.sh.vs);
    DWORD rs[][2] = {
        { D3DRS_ZENABLE, FALSE }, { D3DRS_ZWRITEENABLE, FALSE }, { D3DRS_ALPHABLENDENABLE, FALSE }, { D3DRS_ALPHATESTENABLE, FALSE },
        { D3DRS_CULLMODE, D3DCULL_NONE }, { D3DRS_STENCILENABLE, FALSE }, { D3DRS_FOGENABLE, FALSE }, { D3DRS_SCISSORTESTENABLE, FALSE },
        { D3DRS_COLORWRITEENABLE, 0xF }, { D3DRS_SRGBWRITEENABLE, FALSE }, { D3DRS_CLIPPLANEENABLE, 0 }, { D3DRS_FILLMODE, D3DFILL_SOLID },
        { D3DRS_SEPARATEALPHABLENDENABLE, FALSE }, { D3DRS_MULTISAMPLEANTIALIAS, FALSE }, { D3DRS_BLENDOP, D3DBLENDOP_ADD } };
    for (auto& r : rs) d->SetRenderState((D3DRENDERSTATETYPE)r[0], r[1]);
    for (int s = 0; s < 4; s++) d->SetTexture(s, nullptr);

    const Config& c = g_cfg;
    if (tonemap)
    {
        // Downsample1: scene -> 1/2, linearised and exposed
        SetTarget(d, t.down[0]); Tex(d, 0, t.scene.tex); PS(d, ds.sh.prep, t.scene); P(d, 1, c.exposure, c.gamma, c.bloomClamp); Quad(d);
        // Downsample2..7
        for (int i = 1; i < LEVELS; i++) { SetTarget(d, t.down[i]); Tex(d, 0, t.down[i - 1].tex); PS(d, ds.sh.box4, t.down[i - 1]); Quad(d); }
        // from 1/128 up to 1/4: (add upsampled coarser level) -> Gaussian H -> Gaussian V
        for (int i = LEVELS - 1; i >= 1; i--)
        {
            if (i < LEVELS - 1)
            {
                d->SetRenderState(D3DRS_ALPHABLENDENABLE, TRUE);
                d->SetRenderState(D3DRS_SRCBLEND, D3DBLEND_ONE);
                d->SetRenderState(D3DRS_DESTBLEND, D3DBLEND_ONE);
                SetTarget(d, t.down[i]); Tex(d, 0, t.down[i + 1].tex); PS(d, ds.sh.up, t.down[i + 1]); Quad(d);
                d->SetRenderState(D3DRS_ALPHABLENDENABLE, FALSE);
            }
            SetTarget(d, t.tmp[i]); Tex(d, 0, t.down[i].tex); PS(d, ds.sh.gauss, t.down[i]); P(d, 1, 1, 0); Quad(d);
            SetTarget(d, t.down[i]); Tex(d, 0, t.tmp[i].tex); PS(d, ds.sh.gauss, t.tmp[i]); P(d, 1, 0, 1); Quad(d);
        }
        // composite into the destination
        SetTarget(d, dst, dd.Width, dd.Height);
        Tex(d, 0, t.scene.tex);
        if (c.debugView == 3 && ds.softDepth)
        {
            d->SetTexture(1, ds.softDepth);
            d->SetSamplerState(1, D3DSAMP_MINFILTER, D3DTEXF_POINT);
            d->SetSamplerState(1, D3DSAMP_MAGFILTER, D3DTEXF_POINT);
            d->SetSamplerState(1, D3DSAMP_MIPFILTER, D3DTEXF_NONE);
            d->SetSamplerState(1, D3DSAMP_ADDRESSU, D3DTADDRESS_CLAMP);
            d->SetSamplerState(1, D3DSAMP_ADDRESSV, D3DTADDRESS_CLAMP);
            d->SetSamplerState(1, D3DSAMP_SRGBTEXTURE, 0);
        }
        else Tex(d, 1, t.down[1].tex);
        PS(d, ds.sh.composite, t.scene);
        P(d, 1, c.exposure, c.gamma, c.bloomStrength, 1.0f / BLOOM_STAGES);
        P(d, 2, c.caScale, c.vignette, IsNightAtmosphere(ds) ? c.grade : 0.0f, (float)c.overbright);
        P(d, 4, c.tintR, c.tintG, c.tintB, c.contrast);
        P(d, 5, 1.0f / t.down[1].w, 1.0f / t.down[1].h, (float)c.debugView, (float)sd.Width / (sd.Width + sd.Height));
        Quad(d);
    }
    else
    {
        SetTarget(d, dst, dd.Width, dd.Height); Tex(d, 0, t.scene.tex); PS(d, ds.sh.copy, t.scene); Quad(d);
    }

    // --- restore
    for (int s = 0; s < 4; s++) d->SetTexture(s, nullptr);
    d->SetRenderTarget(0, oldRT);
    d->SetRenderTarget(1, oldRT1);
    d->SetDepthStencilSurface(oldDS);
    d->SetViewport(&oldVP);
    ds.sh.state->Apply();
    if (oldRT) oldRT->Release();
    if (oldRT1) oldRT1->Release();
    if (oldDS) oldDS->Release();
}

static bool ResolveSceneDepth(IDirect3DDevice9* d, DeviceState& ds);

static void Mul4x4(const float a[16], const float b[16], double out[16])
{
    for (int r = 0; r < 4; r++)
        for (int c = 0; c < 4; c++)
            out[r * 4 + c] = (double)a[r * 4 + 0] * b[0 * 4 + c] + (double)a[r * 4 + 1] * b[1 * 4 + c]
                           + (double)a[r * 4 + 2] * b[2 * 4 + c] + (double)a[r * 4 + 3] * b[3 * 4 + c];
}

static bool Invert4x4(const double m[16], float out[16])
{
    double aug[4][8];
    for (int r = 0; r < 4; r++)
        for (int c = 0; c < 4; c++) { aug[r][c] = m[r * 4 + c]; aug[r][c + 4] = (r == c) ? 1.0 : 0.0; }
    for (int col = 0; col < 4; col++)
    {
        int piv = col;
        for (int r = col + 1; r < 4; r++)
            if (fabs(aug[r][col]) > fabs(aug[piv][col])) piv = r;
        if (fabs(aug[piv][col]) < 1e-12) return false;
        if (piv != col) for (int k = 0; k < 8; k++) std::swap(aug[col][k], aug[piv][k]);
        double inv = 1.0 / aug[col][col];
        for (int k = 0; k < 8; k++) aug[col][k] *= inv;
        for (int r = 0; r < 4; r++)
        {
            if (r == col) continue;
            double f = aug[r][col];
            for (int k = 0; k < 8; k++) aug[r][k] -= f * aug[col][k];
        }
    }
    for (int r = 0; r < 4; r++)
        for (int c = 0; c < 4; c++) out[r * 4 + c] = (float)aug[r][c + 4];
    return true;
}

// ---- 1:1 BF4 (Frostbite 3) Unified RenderView 1P Weapon Kinematics
// Computes a single rigid camera-space transform M_camSway applied to RenderView::getProj() & getViewProj()
// ONLY during the 1P draw pass (between OnClear(D3DCLEAR_ZBUFFER) and FinishHdr). Because 100% of 1P passes
// (rifle, hands/arms, optics, Z-prepass, additive light passes, muzzle flash) share this exact matrix,
// ghosting is physically impossible while delivering authentic 60/120Hz BF4 walk/sprint sway, strafe tilt,
// mouse-look inertia, landing weight dip, ADS breathing, and rearward Z-axis shoulder recoil kickback!
static bool Compute1PCamSway(float outRegs[16])
{
    static const float kIdRegs[16] = { 1,0,0,0, 0,1,0,0, 0,0,1,0, 1,1,1,1 };
    memcpy(outRegs, kIdRegs, sizeof(kIdRegs));
    if (!g_cfg.enabled || !g_cfg.bf4Sway || g_cfg.bf4SwayScale <= 0.01f) return false;
    static int s_isVr = -1;
    if (s_isVr < 0) s_isVr = (GetModuleHandleA("RFX.dll") != nullptr) ? 1 : 0;
    if (s_isVr) return false;

    float view[16], proj[16], camPos[3];
    if (!FxPatch_GetCameraMatrices(view, proj, camPos)) return false;
    float fxProj = proj[0], fyProj = proj[5];
    if (fabsf(fxProj) < 0.05f || fabsf(fyProj) < 0.05f) return false;

    LARGE_INTEGER now, freq;
    QueryPerformanceCounter(&now);
    QueryPerformanceFrequency(&freq);
    static LARGE_INTEGER s_last = {};
    static bool s_init = false;
    static float s_prevRight[3] = {}, s_prevUp[3] = {}, s_prevPos[3] = {};
    static float s_prevVy = 0.0f;
    static float s_yawLag = 0, s_yawVel = 0, s_pitchLag = 0, s_pitchVel = 0;
    static float s_strafe = 0, s_walkPhase = 0, s_moveSmooth = 0, s_sprintSmooth = 0, s_breathT = 0;
    static float s_landY = 0, s_landVel = 0;
    static float s_kickZ = 0, s_kickZVel = 0, s_kickPitch = 0, s_kickPVel = 0, s_kickRoll = 0, s_kickRVel = 0;
    static unsigned s_rng = 0x9E3779B9u;

    float rx = view[0], ry = view[4], rz = view[8];
    float ux = view[1], uy = view[5], uz = view[9];
    float fx = view[2], fy = view[6], fz = view[10];

    float dt = s_init ? (float)((double)(now.QuadPart - s_last.QuadPart) / (double)freq.QuadPart) : 0.016f;
    s_last = now;
    if (!s_init || dt > 0.15f)
    {
        s_init = true;
        s_prevRight[0] = rx; s_prevRight[1] = ry; s_prevRight[2] = rz;
        s_prevUp[0] = ux;    s_prevUp[1] = uy;    s_prevUp[2] = uz;
        s_prevPos[0] = camPos[0]; s_prevPos[1] = camPos[1]; s_prevPos[2] = camPos[2];
        s_prevVy = 0.0f;
        FxPatch_ConsumeLocalShots();
        return false;
    }
    if (dt < 0.001f) dt = 0.001f;
    if (dt > 0.05f) dt = 0.05f;

    bool inVeh = FxPatch_IsInsideVehicleCabin(camPos);
    if (inVeh)
    {
        s_prevRight[0] = rx; s_prevRight[1] = ry; s_prevRight[2] = rz;
        s_prevUp[0] = ux;    s_prevUp[1] = uy;    s_prevUp[2] = uz;
        s_prevPos[0] = camPos[0]; s_prevPos[1] = camPos[1]; s_prevPos[2] = camPos[2];
        s_prevVy = 0.0f;
        FxPatch_ConsumeLocalShots();
        return false;
    }

    // ADS blend: 0 = hipfire (proj[5] ~ 1.46-1.65), 1 = ADS (proj[5] >= 2.20)
    float ads = (proj[5] - 1.66f) / 0.60f;
    if (ads < 0.0f) ads = 0.0f;
    if (ads > 1.0f) ads = 1.0f;
    float sc = g_cfg.bf4SwayScale;

    // 1. Mouse-look inertia (critically damped 2nd-order Frostbite spring around shoulder)
    float dYaw = fx * s_prevRight[0] + fy * s_prevRight[1] + fz * s_prevRight[2];
    float dPitch = fx * s_prevUp[0] + fy * s_prevUp[1] + fz * s_prevUp[2];
    if (dYaw > 0.35f) dYaw = 0.35f; if (dYaw < -0.35f) dYaw = -0.35f;
    if (dPitch > 0.35f) dPitch = 0.35f; if (dPitch < -0.35f) dPitch = -0.35f;

    float yawTarget = -dYaw / dt * 0.036f;
    float pitchTarget = -dPitch / dt * 0.028f;
    if (yawTarget > 0.18f) yawTarget = 0.18f; if (yawTarget < -0.18f) yawTarget = -0.18f;
    if (pitchTarget > 0.13f) pitchTarget = 0.13f; if (pitchTarget < -0.13f) pitchTarget = -0.13f;

    const float wLook = 13.5f, zLook = 0.74f;
    s_yawVel += (wLook * wLook * (yawTarget - s_yawLag) - 2.0f * zLook * wLook * s_yawVel) * dt;
    s_yawLag += s_yawVel * dt;
    s_pitchVel += (wLook * wLook * (pitchTarget - s_pitchLag) - 2.0f * zLook * wLook * s_pitchVel) * dt;
    s_pitchLag += s_pitchVel * dt;

    // 2. Locomotion: unmistakable BF4 figure-8 walk sway, tactical sprint cant + stride swing, strafe bank tilt, landing dip
    float vx = (camPos[0] - s_prevPos[0]) / dt;
    float vy = (camPos[1] - s_prevPos[1]) / dt;
    float vz = (camPos[2] - s_prevPos[2]) / dt;
    float vRight = vx * rx + vy * ry + vz * rz;
    float vFwd = vx * fx + vy * fy + vz * fz;
    float hSpeed = sqrtf(vRight * vRight + vFwd * vFwd);
    if (hSpeed > 14.0f || fabsf(vy) > 18.0f) { hSpeed = 0.0f; vy = 0.0f; vRight = 0.0f; vFwd = 0.0f; } // respawn guard

    // Touchdown / jump landing dip impulse
    if (s_prevVy < -1.5f && (vy - s_prevVy) > 1.8f)
    {
        float impact = (vy - s_prevVy) * 0.22f;
        if (impact > 0.85f) impact = 0.85f;
        s_landVel -= impact * sc;
    }
    const float wLand = 17.0f, zLand = 0.66f;
    s_landVel += (-wLand * wLand * s_landY - 2.0f * zLand * wLand * s_landVel) * dt;
    s_landY += s_landVel * dt;
    if (s_landY < -0.065f) s_landY = -0.065f; if (s_landY > 0.030f) s_landY = 0.030f;

    bool shiftDown = (GetAsyncKeyState(VK_SHIFT) & 0x8000) != 0;
    float moveGoal = (hSpeed > 0.25f) ? min(hSpeed / 3.0f, 1.0f) : 0.0f;
    float sprintGoal = 0.0f;
    if (ads < 0.15f)
    {
        if (hSpeed > 4.2f) sprintGoal = min((hSpeed - 3.9f) / 1.4f, 1.0f);
        else if (shiftDown && vFwd > 1.8f) sprintGoal = 1.0f;
    }
    float sAlpha = 1.0f - expf(-dt * 9.5f);
    s_moveSmooth += (moveGoal - s_moveSmooth) * sAlpha;
    s_sprintSmooth += (sprintGoal - s_sprintSmooth) * (1.0f - expf(-dt * 8.0f));
    s_walkPhase += dt * (7.2f + 3.8f * s_sprintSmooth) * (0.20f + 0.80f * s_moveSmooth);
    if (s_walkPhase > 62.83185f) s_walkPhase -= 62.83185f;

    float strafeGoal = max(-1.0f, min(1.0f, vRight / 3.0f));
    s_strafe += (strafeGoal - s_strafe) * (1.0f - expf(-dt * 10.5f));

    // 3. Subtle BF4 ADS breathing sway
    s_breathT += dt;
    float breathAmp = ads * (1.0f - 0.5f * s_moveSmooth) * sc;
    float breathX = sinf(s_breathT * 1.45f) * 0.0018f * breathAmp;
    float breathY = sinf(s_breathT * 2.90f) * 0.0012f * breathAmp;

    // 4. Rearward Z-axis shoulder recoil kickback + muzzle pitch/roll rattle on every shot
    int shots = FxPatch_ConsumeLocalShots();
    if (shots > 0)
    {
        if (shots > 3) shots = 3;
        s_rng = s_rng * 1664525u + 1013904223u;
        float rSign = ((s_rng >> 24) & 1) ? 1.0f : -1.0f;
        float rMag = 0.65f + 0.35f * (float)((s_rng >> 16) & 255) / 255.0f;
        float adsKick = 1.0f - 0.35f * ads;
        s_kickZVel -= 0.95f * adsKick * sc * (float)shots;
        s_kickPVel += 0.65f * adsKick * sc * (float)shots;
        s_kickRVel += rSign * rMag * 0.72f * adsKick * sc;
    }
    const float wKick = 27.0f, zKick = 0.66f;
    s_kickZVel += (-wKick * wKick * s_kickZ - 2.0f * zKick * wKick * s_kickZVel) * dt;
    s_kickZ += s_kickZVel * dt;
    if (s_kickZ < -0.065f) s_kickZ = -0.065f; if (s_kickZ > 0.015f) s_kickZ = 0.015f;
    s_kickPVel += (-wKick * wKick * s_kickPitch - 2.0f * zKick * wKick * s_kickPVel) * dt;
    s_kickPitch += s_kickPVel * dt;
    if (s_kickPitch > 0.085f) s_kickPitch = 0.085f; if (s_kickPitch < -0.025f) s_kickPitch = -0.025f;
    s_kickRVel += (-24.0f * 24.0f * s_kickRoll - 2.0f * 0.62f * 24.0f * s_kickRVel) * dt;
    s_kickRoll += s_kickRVel * dt;
    if (s_kickRoll > 0.08f) s_kickRoll = 0.08f; if (s_kickRoll < -0.08f) s_kickRoll = -0.08f;

    // Combine hipfire vs tightened ADS (steady readable sights + unmistakable BF4 walk/sprint/strafe motion)
    float adsDamp = 1.0f - 0.78f * ads;
    float bobDamp = 1.0f - 0.85f * ads;
    float sinP = sinf(s_walkPhase);
    float cos2P = cosf(s_walkPhase * 2.0f);

    float bobX    = sinP  * (0.048f + 0.032f * s_sprintSmooth) * s_moveSmooth * bobDamp * sc;
    float bobY    = cos2P * (0.022f + 0.016f * s_sprintSmooth) * s_moveSmooth * bobDamp * sc;
    float bobRoll = sinP  * (0.068f + 0.045f * s_sprintSmooth) * s_moveSmooth * bobDamp * sc;
    float bobYaw  = sinP  * (0.045f + 0.035f * s_sprintSmooth) * s_moveSmooth * bobDamp * sc;

    float sprintAmt = s_sprintSmooth * (1.0f - ads) * sc;
    float yaw   = (s_yawLag * adsDamp * sc) + bobYaw + breathX * 1.1f - sprintAmt * 0.30f;
    float pitch = (s_pitchLag * adsDamp * sc) + s_kickPitch + breathY * 1.1f + s_landY * 1.6f - sprintAmt * 0.13f;
    float roll  = ((-s_yawLag * 0.70f + s_strafe * 0.115f) * adsDamp * sc) + bobRoll + s_kickRoll + sprintAmt * 0.32f;
    float tx    = (s_yawLag * 0.042f - s_strafe * 0.028f) * adsDamp * sc + bobX + breathX - sprintAmt * 0.042f;
    float ty    = (s_pitchLag * 0.030f * adsDamp * sc) + bobY + breathY + s_landY * (1.0f - 0.6f * ads) - sprintAmt * 0.042f;
    float tz    = s_kickZ;

    static int s_moveLogs = 0;
    if (s_moveLogs < 3 && hSpeed > 1.0f)
    {
        s_moveLogs++;
        Log("BF4 1P kinematics sample: hSpeed=%.2f sprint=%.2f ads=%.2f bob=(%.3f,%.3f) roll=%.3f yaw=%.3f",
            hSpeed, s_sprintSmooth, ads, bobX, bobY, roll, yaw);
    }

    // Pivot rotations around the shoulder/stock point (pivotZ = 0.24m ahead of eye in camera space)
    const float pz = 0.24f;
    float cy = cosf(yaw), sy = sinf(yaw);
    float cp = cosf(pitch), spN = -sinf(pitch);
    float cr = cosf(roll), sr = sinf(roll);
    float r00 = cr * cy + sr * spN * sy,   r01 = sr * cp,   r02 = -cr * sy + sr * spN * cy;
    float r10 = -sr * cy + cr * spN * sy,  r11 = cr * cp,   r12 = sr * sy + cr * spN * cy;
    float r20 = cp * sy,                   r21 = -spN,      r22 = cp * cy;
    // Pack explicit dot-product rows into c248..c251:
    //   pNew.x = dot(float4(pCam, 1), c248) = x*r00 + y*r10 + z*r20 + t'x
    //   pNew.y = dot(float4(pCam, 1), c249) = x*r01 + y*r11 + z*r21 + t'y
    //   pNew.z = dot(float4(pCam, 1), c250) = x*r02 + y*r12 + z*r22 + t'z
    //   c251   = (1/fx, 1/fy, fx, fy) -> 100% independent of 1P near/far plane & zero row/col ambiguity!
    outRegs[0]  = r00; outRegs[1]  = r10; outRegs[2]  = r20; outRegs[3]  = tx - pz * r20;
    outRegs[4]  = r01; outRegs[5]  = r11; outRegs[6]  = r21; outRegs[7]  = ty - pz * r21;
    outRegs[8]  = r02; outRegs[9]  = r12; outRegs[10] = r22; outRegs[11] = tz + pz - pz * r22;
    outRegs[12] = 1.0f / fxProj; outRegs[13] = 1.0f / fyProj; outRegs[14] = fxProj; outRegs[15] = fyProj;

    s_prevRight[0] = rx; s_prevRight[1] = ry; s_prevRight[2] = rz;
    s_prevUp[0] = ux;    s_prevUp[1] = uy;    s_prevUp[2] = uz;
    s_prevPos[0] = camPos[0]; s_prevPos[1] = camPos[1]; s_prevPos[2] = camPos[2];
    s_prevVy = vy;
    return true;
}

// INTZ screen-space deferred vehicle SpotLights + PS2 atmospheric height fog.
// Runs directly onto the MSAA FP16 scene target (ds.hdr) using premultiplied alpha blend
// (SRCBLEND=ONE, DESTBLEND=INVSRCALPHA) so 8x MSAA edges stay 100% sharp and all deferred
// headlight beams & fog automatically feed into PS2Light's HDR bloom + ToneCurve!
static void RunDeferredLights(IDirect3DDevice9* d, DeviceState& ds, bool isFirstPerson = false)
{
    if (ds.frame.deferredDone || ds.broken || ds.softFailed) return;
    if (!g_cfg.enabled || (!g_cfg.deferredLights && !g_cfg.heightFog)) return;
    if (!ds.frame.active || ds.frame.postDone || !ds.hdr || ds.rt0 != ds.hdr) return;
    if ((int)ds.frame.zDraws < g_cfg.minSceneDraws) return;

    float view[16], proj[16], camPos[3];
    if (!FxPatch_GetCameraMatrices(view, proj, camPos)) return;
    double vp[16]; float invVP[16];
    Mul4x4(view, proj, vp);
    if (!Invert4x4(vp, invVP)) return;

    InsideScope inside;
    if (!ds.sh.ok && !CreateShaders(d, ds.sh)) return;
    if ((!ds.frame.depthResolved || ds.frame.depthDirty) && ds.frame.depthResolves < 10)
    {
        ds.frame.depthResolves++;
        if (ResolveSceneDepth(d, ds)) { ds.frame.depthResolved = true; ds.frame.depthDirty = false; }
    }
    if (!ds.frame.depthResolved || !ds.softDepth || !ds.softW || !ds.softH) return;

    // Unified 'L' key (leaves 'F' 100% free for Battlefield 2 weapon/fire-mode switching!):
    //   On foot (1P)         : 'L' toggles your underbarrel tactical rifle flashlight ON/OFF
    //   Vehicle gunner (1P)  : 'L' toggles a forward-pointing coaxial/turret searchlight ON/OFF (past gun shield!)
    //   Vehicle driver/pilot : 'L' toggles YOUR vehicle's headlights / chopper spotlight ON/OFF (NEVER affects AI!)
    static bool s_tacLightOn = false;
    static bool s_vehLightOff = false;
    static bool s_lWasDown = false;
    bool inVeh = FxPatch_IsCamInVehicle(camPos, isFirstPerson);
    bool isGunner1P = isFirstPerson && inVeh;
    if (isFirstPerson && !inVeh && s_vehLightOff)
    {
        // Auto-clear vehicle blackout the moment you exit back to foot so nearby AI vehicles are never affected!
        s_vehLightOff = false;
        FxPatch_SetLocalVehLightOff(false);
    }
    bool lDown = (GetAsyncKeyState('L') & 0x8000) != 0;
    if (lDown && !s_lWasDown)
    {
        DWORD fgPid = 0;
        GetWindowThreadProcessId(GetForegroundWindow(), &fgPid);
        if (fgPid == GetCurrentProcessId())
        {
            if (isFirstPerson)
            {
                s_tacLightOn = !s_tacLightOn;
                Log("%s toggled %s (L key)", isGunner1P ? "gunner turret searchlight" : "underbarrel tactical flashlight",
                    s_tacLightOn ? "ON" : "OFF");
            }
            else if (inVeh)
            {
                s_vehLightOff = !s_vehLightOff;
                FxPatch_SetLocalVehLightOff(s_vehLightOff);
                Log("vehicle lights toggled %s (L key)", s_vehLightOff ? "OFF (stealth)" : "ON");
            }
        }
    }
    s_lWasDown = lDown;

    bool nightAtmo = IsNightAtmosphere(ds);
    bool tacActive = g_cfg.deferredLights && s_tacLightOn && isFirstPerson;

    DeferredSpot spots[16];
    VehicleLampQuad lampQuads[32];
    int nLamps = 0;
    int maxVehSpots = tacActive ? 15 : 16;
    // Only project automatic vehicle headlights & aircraft searchlights at night (keep daytime maps clean daytime!)
    int nSpots = (g_cfg.deferredLights && nightAtmo) ? FxPatch_GatherVehicleSpots(camPos, spots, maxVehSpots, lampQuads, 32, &nLamps) : 0;
    if (tacActive)
    {
        float rx = view[0], ry = view[4], rz = view[8];
        float ux = view[1], uy = view[5], uz = view[9];
        float fx = view[2], fy = view[6], fz = view[10];
        DeferredSpot& ts = spots[nSpots++];
        if (isGunner1P)
        {
            // Gunner turret searchlight: project 1.75m forward past gun shield/roof so it shines cleanly downrange (no roof orb!)
            ts.origin[0] = camPos[0] + ux * 0.08f + fx * 1.75f;
            ts.origin[1] = camPos[1] + uy * 0.08f + fy * 1.75f;
            ts.origin[2] = camPos[2] + uz * 0.08f + fz * 1.75f;
            ts.invRange = 1.0f / 75.0f;
            ts.dir[0] = fx; ts.dir[1] = fy; ts.dir[2] = fz;
            ts.cosOuter = 0.905f;  // ~25 deg tight military turret spotlight
            ts.cosInner = -0.976f;
            ts.color[0] = 1.18f; ts.color[1] = 1.12f; ts.color[2] = 0.98f;
        }
        else
        {
            // Infantry underbarrel Cree LED spotlight directly from the physical weapon rail
            float ads = (proj[5] - 1.70f) / 0.65f;
            if (ads < 0.0f) ads = 0.0f;
            if (ads > 1.0f) ads = 1.0f;
            float offR = 0.135f * (1.0f - ads) + 0.015f * ads;
            float offU = -0.115f * (1.0f - ads) - 0.085f * ads;
            float offF = 0.44f;
            ts.origin[0] = camPos[0] + rx * offR + ux * offU + fx * offF;
            ts.origin[1] = camPos[1] + ry * offR + uy * offU + fy * offF;
            ts.origin[2] = camPos[2] + rz * offR + uz * offU + fz * offF;
            ts.invRange = 1.0f / 48.0f;
            ts.dir[0] = fx; ts.dir[1] = fy; ts.dir[2] = fz;
            ts.cosOuter = 0.875f;  // ~29 deg soft tactical spill
            ts.cosInner = -0.968f;
            ts.color[0] = 1.12f; ts.color[1] = 1.08f; ts.color[2] = 0.98f;
        }
    }
    bool useHeightFog = (g_cfg.heightFog != 0) && IsNightAtmosphere(ds);
    TracerBeam tracers[128];
    int nTracers = g_cfg.deferredLights ? FxPatch_GatherTracers(camPos, view, proj, tracers, 128) : 0;
    if (nSpots == 0 && nTracers == 0 && !useHeightFog) { ds.frame.deferredDone = true; return; }
    ds.frame.deferredDone = true;
    ds.frame.deferredSpots = nSpots;

    D3DSURFACE_DESC sd; ds.hdr->GetDesc(&sd);
    unsigned long long key = ((unsigned long long)sd.Width << 33) | ((unsigned long long)sd.Height << 1) | 1ull;
    auto it = ds.targets.find(key);
    if (it == ds.targets.end())
    {
        Targets t;
        if (!CreateTargets(d, t, sd.Width, sd.Height, D3DFMT_A16B16G16R16F)) { t.Release(); return; }
        it = ds.targets.emplace(key, t).first;
    }
    Targets& t = it->second;
    if (FAILED(d->StretchRect(ds.hdr, nullptr, t.scene.surf, nullptr, D3DTEXF_NONE))) return;

    if (!ds.sh.state && FAILED(d->CreateStateBlock(D3DSBT_ALL, &ds.sh.state))) return;
    ds.sh.state->Capture();
    IDirect3DSurface9 *oldRT = nullptr, *oldRT1 = nullptr, *oldDS = nullptr;
    d->GetRenderTarget(0, &oldRT);
    d->GetRenderTarget(1, &oldRT1);
    d->GetDepthStencilSurface(&oldDS);
    D3DVIEWPORT9 oldVP; d->GetViewport(&oldVP);

    d->SetRenderTarget(1, nullptr);
    d->SetDepthStencilSurface(nullptr);
    d->SetVertexDeclaration(ds.sh.decl);
    d->SetVertexShader(ds.sh.vs);
    DWORD rs[][2] = {
        { D3DRS_ZENABLE, FALSE }, { D3DRS_ZWRITEENABLE, FALSE },
        { D3DRS_ALPHABLENDENABLE, TRUE }, { D3DRS_SRCBLEND, D3DBLEND_ONE }, { D3DRS_DESTBLEND, D3DBLEND_INVSRCALPHA },
        { D3DRS_ALPHATESTENABLE, FALSE }, { D3DRS_CULLMODE, D3DCULL_NONE }, { D3DRS_STENCILENABLE, FALSE },
        { D3DRS_FOGENABLE, FALSE }, { D3DRS_SCISSORTESTENABLE, FALSE }, { D3DRS_COLORWRITEENABLE, 0xF },
        { D3DRS_SRGBWRITEENABLE, FALSE }, { D3DRS_CLIPPLANEENABLE, 0 }, { D3DRS_FILLMODE, D3DFILL_SOLID },
        { D3DRS_SEPARATEALPHABLENDENABLE, FALSE }, { D3DRS_MULTISAMPLEANTIALIAS, FALSE }, { D3DRS_BLENDOP, D3DBLENDOP_ADD } };
    for (auto& r : rs) d->SetRenderState((D3DRENDERSTATETYPE)r[0], r[1]);

    SetTarget(d, ds.hdr, sd.Width, sd.Height);
    Tex(d, 0, t.scene.tex);
    d->SetTexture(1, ds.softDepth);
    d->SetSamplerState(1, D3DSAMP_MINFILTER, D3DTEXF_POINT);
    d->SetSamplerState(1, D3DSAMP_MAGFILTER, D3DTEXF_POINT);
    d->SetSamplerState(1, D3DSAMP_MIPFILTER, D3DTEXF_NONE);
    d->SetSamplerState(1, D3DSAMP_ADDRESSU, D3DTADDRESS_CLAMP);
    d->SetSamplerState(1, D3DSAMP_ADDRESSV, D3DTADDRESS_CLAMP);
    d->SetSamplerState(1, D3DSAMP_SRGBTEXTURE, 0);

    PS(d, ds.sh.deferred, t.scene);
    P(d, 1, camPos[0], camPos[1], camPos[2], (float)nSpots);
    float fogBaseY = (fabsf(g_cfg.fogHeight) > 0.01f) ? g_cfg.fogHeight : (camPos[1] - 2.0f);
    P(d, 2, useHeightFog ? g_cfg.fogDensity : 0.0f, fogBaseY, g_cfg.fogFalloff, useHeightFog ? g_cfg.fogMax : 0.0f);
    P(d, 3, g_cfg.fogR, g_cfg.fogG, g_cfg.fogB, g_cfg.spotVolumetric);
    d->SetPixelShaderConstantF(6, invVP, 4);
    if (nSpots > 0)
    {
        float spBuf[48 * 4] = {};
        for (int i = 0; i < nSpots; i++)
        {
            float* dst0 = spBuf + i * 12;
            dst0[0] = spots[i].origin[0]; dst0[1] = spots[i].origin[1]; dst0[2] = spots[i].origin[2]; dst0[3] = spots[i].invRange;
            dst0[4] = spots[i].dir[0];    dst0[5] = spots[i].dir[1];    dst0[6] = spots[i].dir[2];    dst0[7] = spots[i].cosOuter;
            dst0[8] = spots[i].color[0] * g_cfg.spotIntensity;
            dst0[9] = spots[i].color[1] * g_cfg.spotIntensity;
            dst0[10] = spots[i].color[2] * g_cfg.spotIntensity;
            dst0[11] = spots[i].cosInner;
        }
        d->SetPixelShaderConstantF(12, spBuf, nSpots * 3);
    }
    Quad(d);

    // Draw engine-native 3D INTZ-occluded physical glass headlamps/brake lights AND 1:1 PlanetSide 2 3D ribbon tracers!
    if ((nLamps > 0 || nTracers > 0) && ds.sh.vsLamp && ds.sh.lamp && ds.sh.lampDecl)
    {
        struct LampV { float x, y, z, w, u, v, kind, face; };
        float vpF[16];
        for (int k = 0; k < 16; k++) vpF[k] = (float)vp[k];
        d->SetVertexDeclaration(ds.sh.lampDecl);
        d->SetVertexShader(ds.sh.vsLamp);
        d->SetVertexShaderConstantF(0, vpF, 4);
        d->SetPixelShader(ds.sh.lamp);
        float tx[4] = { 1.0f / (float)sd.Width, 1.0f / (float)sd.Height, (float)sd.Width, (float)sd.Height };
        d->SetPixelShaderConstantF(0, tx, 1);
        d->SetTexture(0, ds.softDepth);
        d->SetSamplerState(0, D3DSAMP_MINFILTER, D3DTEXF_POINT);
        d->SetSamplerState(0, D3DSAMP_MAGFILTER, D3DTEXF_POINT);
        d->SetSamplerState(0, D3DSAMP_MIPFILTER, D3DTEXF_NONE);
        d->SetSamplerState(0, D3DSAMP_ADDRESSU, D3DTADDRESS_CLAMP);
        d->SetSamplerState(0, D3DSAMP_ADDRESSV, D3DTADDRESS_CLAMP);
        d->SetSamplerState(0, D3DSAMP_SRGBTEXTURE, 0);

        if (nLamps > 0)
        {
            LampV verts[32 * 6];
            int nv = 0;
            for (int i = 0; i < nLamps; i++)
            {
                const VehicleLampQuad& q = lampQuads[i];
                float vx = camPos[0] - q.center[0], vy = camPos[1] - q.center[1], vz = camPos[2] - q.center[2];
                float vl = sqrtf(vx * vx + vy * vy + vz * vz);
                if (vl < 0.01f) continue;
                float face = (vx * q.normal[0] + vy * q.normal[1] + vz * q.normal[2]) / vl;
                if (face <= 0.05f) continue;
                auto makeV = [&](float su, float sv) -> LampV {
                    return {
                        q.center[0] + q.right[0] * (su * q.halfW) + q.up[0] * (sv * q.halfH),
                        q.center[1] + q.right[1] * (su * q.halfW) + q.up[1] * (sv * q.halfH),
                        q.center[2] + q.right[2] * (su * q.halfW) + q.up[2] * (sv * q.halfH),
                        1.0f, su, sv, q.kind, face
                    };
                };
                LampV tl = makeV(-1, +1), tr = makeV(+1, +1), bl = makeV(-1, -1), br = makeV(+1, -1);
                verts[nv++] = tl; verts[nv++] = tr; verts[nv++] = bl;
                verts[nv++] = tr; verts[nv++] = br; verts[nv++] = bl;
            }
            if (nv > 0)
            {
                d->SetRenderState(D3DRS_SRCBLEND, D3DBLEND_SRCALPHA);
                d->SetRenderState(D3DRS_DESTBLEND, D3DBLEND_INVSRCALPHA);
                d->DrawPrimitiveUP(D3DPT_TRIANGLELIST, (UINT)(nv / 3), verts, sizeof(LampV));
            }
        }

        if (nTracers > 0)
        {
            LampV tverts[128 * 6];
            int nt = 0;
            for (int i = 0; i < nTracers; i++)
            {
                const TracerBeam& b = tracers[i];
                float dx = b.head[0] - b.tail[0], dy = b.head[1] - b.tail[1], dz = b.head[2] - b.tail[2];
                float len = sqrtf(dx * dx + dy * dy + dz * dz);
                if (len < 0.05f) continue;
                dx /= len; dy /= len; dz /= len;
                float mx = 0.5f * (b.head[0] + b.tail[0]) - camPos[0];
                float my = 0.5f * (b.head[1] + b.tail[1]) - camPos[1];
                float mz = 0.5f * (b.head[2] + b.tail[2]) - camPos[2];
                float midD = sqrtf(mx * mx + my * my + mz * mz);
                // Camera-facing ribbon side vector; guarantee crisp 2.5px+ minimum width even when firing straight ahead in 1P!
                float sx = dy * mz - dz * my;
                float sy = dz * mx - dx * mz;
                float sz = dx * my - dy * mx;
                float sl = sqrtf(sx * sx + sy * sy + sz * sz);
                if (sl < 0.08f * midD)
                {
                    sx = view[0]; sy = view[4]; sz = view[8]; sl = 1.0f;
                }
                float minWorldW = (midD * ((b.kind > 3.5f) ? 3.8f : 2.6f)) / max((float)sd.Height * proj[5], 100.0f);
                float hw = (b.halfW > minWorldW) ? b.halfW : minWorldW;
                sx = (sx / sl) * hw;
                sy = (sy / sl) * hw;
                sz = (sz / sl) * hw;
                LampV tL = { b.tail[0] - sx, b.tail[1] - sy, b.tail[2] - sz, 1.0f, 0.0f, -1.0f, b.kind, b.fade };
                LampV tR = { b.tail[0] + sx, b.tail[1] + sy, b.tail[2] + sz, 1.0f, 0.0f, +1.0f, b.kind, b.fade };
                LampV hL = { b.head[0] - sx, b.head[1] - sy, b.head[2] - sz, 1.0f, 1.0f, -1.0f, b.kind, b.fade };
                LampV hR = { b.head[0] + sx, b.head[1] + sy, b.head[2] + sz, 1.0f, 1.0f, +1.0f, b.kind, b.fade };
                tverts[nt++] = tL; tverts[nt++] = tR; tverts[nt++] = hL;
                tverts[nt++] = tR; tverts[nt++] = hR; tverts[nt++] = hL;
            }
            if (nt > 0)
            {
                d->SetRenderState(D3DRS_SRCBLEND, D3DBLEND_ONE);
                d->SetRenderState(D3DRS_DESTBLEND, D3DBLEND_ONE);
                d->DrawPrimitiveUP(D3DPT_TRIANGLELIST, (UINT)(nt / 3), tverts, sizeof(LampV));
            }
        }
    }

    d->SetTexture(0, nullptr);
    d->SetTexture(1, nullptr);
    d->SetRenderTarget(0, oldRT);
    d->SetRenderTarget(1, oldRT1);
    d->SetDepthStencilSurface(oldDS);
    d->SetViewport(&oldVP);
    ds.sh.state->Apply();
    if (oldRT) oldRT->Release();
    if (oldRT1) oldRT1->Release();
    if (oldDS) oldDS->Release();

    static int s_defLogs = 0;
    if (s_defLogs < 6 && nSpots > 0)
    {
        s_defLogs++;
        Log("deferred pass active: %d vehicle SpotLight(s) + heightFog=%d (cam=%.1f,%.1f,%.1f)",
            nSpots, g_cfg.heightFog, camPos[0], camPos[1], camPos[2]);
    }
}

// ---------------------------------------------------------------- HDR redirect
static void ReleaseHdr(DeviceState& ds)
{
    if (ds.hdr) { ds.hdr->Release(); ds.hdr = nullptr; }
    ds.prevFpDraws = ds.frame.fpDraws;
    if (ds.bb) { ds.bb->Release(); ds.bb = nullptr; }
    ds.frame = Frame();
}

// Finish the HDR part of the frame: tone map the FP16 scene into the backbuffer and draw the rest there.
static void FinishHdr(IDirect3DDevice9* d, DeviceState& ds, const char* why)
{
    if (!ds.frame.active || ds.frame.postDone) return;
    bool is3D = (int)ds.frame.zDraws >= g_cfg.minSceneDraws;
    // Fallback for vehicle / turret / free-camera frames (where BF2 does not issue a 1P weapon depth-clear)
    if (is3D && !ds.frame.deferredDone) RunDeferredLights(d, ds);
    ds.frame.postDone = true;
    if (!ds.broken) Run(d, ds, ds.hdr, ds.bb, is3D);
    // switch the bound target from the HDR surface to the real backbuffer
    if (ds.rt0 == ds.hdr)
    {
        InsideScope inside;
        D3DVIEWPORT9 vp; d->GetViewport(&vp);
        Orig(d)->SetRenderTarget(d, 0, ds.bb);
        Orig(d)->SetViewport(d, &vp);
        ds.rt0 = ds.bb;
    }
    if (g_trace) Tr("---- POST (%s) 3D=%d zDraws=%u boosted: light=%u terrain=%u glow=%u", why, is3D, ds.frame.zDraws,
                    ds.frame.boostLight, ds.frame.boostTerrain, ds.frame.boostGlow);
    static bool fxReported;
    if (is3D && !fxReported && g_frames > 300) { fxReported = true; FxPatch_Report(); }
    if (g_frames <= (unsigned)g_cfg.logFrames || (is3D && g_frames % 3000 == 0))
        Log("frame %u: post at %s, draws=%u zDraws=%u boosted light=%u terrain=%u glow=%u depthResolves=%u defSpots=%d", g_frames, why, ds.frame.draws,
            ds.frame.zDraws, ds.frame.boostLight, ds.frame.boostTerrain, ds.frame.boostGlow, ds.frame.depthResolves, ds.frame.deferredSpots);
}

static bool EnsureHdr(IDirect3DDevice9* d, DeviceState& ds)
{
    if (ds.hdrFailed) return false;
    D3DSURFACE_DESC bd; ds.bb->GetDesc(&bd);
    if (ds.hdr && ds.hdrDesc.Width == bd.Width && ds.hdrDesc.Height == bd.Height && ds.hdrDesc.MultiSampleType == bd.MultiSampleType) return true;
    if (ds.hdr) { ds.hdr->Release(); ds.hdr = nullptr; }
    InsideScope inside;
    HRESULT hr = d->CreateRenderTarget(bd.Width, bd.Height, D3DFMT_A16B16G16R16F, bd.MultiSampleType, bd.MultiSampleQuality, FALSE, &ds.hdr, nullptr);
    if (FAILED(hr))
    {
        Log("HDR target %ux%u ms=%d failed 0x%08x; staying LDR", bd.Width, bd.Height, bd.MultiSampleType, hr);
        ds.hdrFailed = true; ds.hdr = nullptr; return false;
    }
    ds.hdr->GetDesc(&ds.hdrDesc);
    Log("HDR scene target %ux%u RGBA16F ms=%d q=%u (backbuffer %s)", bd.Width, bd.Height, bd.MultiSampleType, bd.MultiSampleQuality, FmtName(bd.Format));
    return true;
}

// ---------------------------------------------------------------- hooks
void OnBeginScene(IDirect3DDevice9* d)
{
    MaybeReloadConfig();
    DeviceState& ds = g_dev[d];
    DWORD now = GetTickCount();
    if (ds.frame.scenes && now - ds.frame.startTick > 250)
    {   // no Present seen for a while (hook briefly lost): start a fresh frame
        if (ds.frame.active && !ds.frame.postDone) FinishHdr(d, ds, "stale frame");
        if (ds.bb) { ds.bb->Release(); ds.bb = nullptr; }
        ds.frame = Frame();
    }
    if (!ds.frame.scenes) { ds.frame.startTick = now; FxPatch_SetWorldCameraPhase(true); }
    ds.frame.scenes++;
    if (ds.frame.scenes == 1 && (g_frames < 10 || (g_frames % 120) == 0)) FxPatch_BoostLightLimits();
    if (g_trace) Tr("BeginScene #%u rt0=%s", ds.frame.scenes, SurfName(ds, ds.rt0));

    if (g_cfg.hudRule == 3 && ds.frame.scenes >= 2) FinishHdr(d, ds, "second BeginScene");

    if (!g_cfg.enabled || !g_cfg.hdr || ds.frame.active || ds.frame.postDone || ds.broken) return;
    InsideScope inside;
    IDirect3DSurface9* bb = nullptr;
    if (FAILED(d->GetBackBuffer(0, 0, D3DBACKBUFFER_TYPE_MONO, &bb)) || !bb) return;
    IDirect3DSurface9* cur = nullptr;
    d->GetRenderTarget(0, &cur);
    if (cur) cur->Release();
    if (cur != bb) { bb->Release(); return; }
    if (ds.bb) ds.bb->Release();
    ds.bb = bb;
    if (!EnsureHdr(d, ds)) return;
    D3DVIEWPORT9 vp; d->GetViewport(&vp);
    Orig(d)->SetRenderTarget(d, 0, ds.hdr);
    Orig(d)->SetViewport(d, &vp);
    ds.rt0 = ds.hdr;
    ds.frame.active = true;
    if (g_trace) Tr("  -> redirected BB to HDR");
}

IDirect3DSurface9* FilterRenderTarget(IDirect3DDevice9* d, DWORD index, IDirect3DSurface9* s)
{
    DeviceState& ds = g_dev[d];
    if (index == 0)
    {
        if (ds.frame.active && !ds.frame.postDone && s && s == ds.bb) s = ds.hdr;
        ds.rt0 = s;
    }
    if (g_trace) Tr("SetRenderTarget %u %s", index, SurfName(ds, s));
    return s;
}

// ---------------------------------------------------------------- soft particles
// FxPatch gives BF2's particle shaders PlanetSide 2's depth fade; they read the scene depth on sampler 12.
// BF2 renders with MSAA, so the depth buffer is copied with AMD's RESZ resolve into an INTZ texture
// (also on NVIDIA's D3D9 drivers) right before particles draw, and again if opaque draws follow.
static const D3DFORMAT kFmtINTZ = (D3DFORMAT)MAKEFOURCC('I', 'N', 'T', 'Z');
static const DWORD kRESZ = 0x7fa05000;
enum { SOFT_STAGE = 12 };

static IDirect3DTexture9* FarDepth(IDirect3DDevice9* d, DeviceState& ds)
{
    if (!ds.farDepth)
    {
        // D3DUSAGE_DYNAMIC + D3DPOOL_DEFAULT works on both D3D9 and D3D9Ex (BF2-VR); D3DPOOL_MANAGED fails on D3D9Ex.
        HRESULT hr = d->CreateTexture(1, 1, 1, D3DUSAGE_DYNAMIC, D3DFMT_R32F, D3DPOOL_DEFAULT, &ds.farDepth, nullptr);
        if (FAILED(hr))
            hr = d->CreateTexture(1, 1, 1, 0, D3DFMT_R32F, D3DPOOL_MANAGED, &ds.farDepth, nullptr);
        if (SUCCEEDED(hr) && ds.farDepth)
        {
            D3DLOCKED_RECT lr;
            if (SUCCEEDED(ds.farDepth->LockRect(0, &lr, nullptr, 0))) { *(float*)lr.pBits = 1.0f; ds.farDepth->UnlockRect(0); }
        }
    }
    return ds.farDepth;
}

static bool ResolveSceneDepth(IDirect3DDevice9* d, DeviceState& ds)
{
    IDirect3DSurface9* z = nullptr;
    if (FAILED(d->GetDepthStencilSurface(&z)) || !z) return false;
    D3DSURFACE_DESC zd; z->GetDesc(&zd); z->Release();
    if (!ds.softDepth || ds.softW != zd.Width || ds.softH != zd.Height)
    {
        if (ds.softDepth) { ds.softDepth->Release(); ds.softDepth = nullptr; }
        HRESULT hr = d->CreateTexture(zd.Width, zd.Height, 1, D3DUSAGE_DEPTHSTENCIL, kFmtINTZ, D3DPOOL_DEFAULT, &ds.softDepth, nullptr);
        Log("soft particles: scene depth %ux%u %s ms=%d -> INTZ copy %s (%08x)", zd.Width, zd.Height, FmtName(zd.Format),
            (int)zd.MultiSampleType, SUCCEEDED(hr) ? "created" : "FAILED", (unsigned)hr);
        if (FAILED(hr)) { ds.softFailed = true; return false; }
        ds.softW = zd.Width; ds.softH = zd.Height;
    }
    if (!ds.sh.state && FAILED(d->CreateStateBlock(D3DSBT_ALL, &ds.sh.state))) return false;
    ds.sh.state->Capture();
    d->SetVertexShader(nullptr);
    d->SetPixelShader(nullptr);
    d->SetFVF(D3DFVF_XYZRHW);
    DWORD rs[][2] = { { D3DRS_ZENABLE, FALSE }, { D3DRS_ZWRITEENABLE, FALSE }, { D3DRS_COLORWRITEENABLE, 0 },
        { D3DRS_ALPHABLENDENABLE, FALSE }, { D3DRS_ALPHATESTENABLE, FALSE }, { D3DRS_STENCILENABLE, FALSE },
        { D3DRS_SCISSORTESTENABLE, FALSE }, { D3DRS_CLIPPLANEENABLE, 0 }, { D3DRS_CULLMODE, D3DCULL_NONE },
        { D3DRS_CLIPPING, FALSE } };
    for (auto& r : rs) d->SetRenderState((D3DRENDERSTATETYPE)r[0], r[1]);
    d->SetTexture(0, ds.softDepth);
    static const float pt[4] = { 0.5f, 0.5f, 0.5f, 1.0f };
    d->DrawPrimitiveUP(D3DPT_POINTLIST, 1, pt, sizeof(pt));     // the driver needs a draw with the texture bound
    d->SetRenderState(D3DRS_POINTSIZE, kRESZ);                  // resolve the bound depth buffer into it
    d->SetRenderState(D3DRS_POINTSIZE, 0);
    d->SetTexture(0, nullptr);
    ds.sh.state->Apply();
    return true;
}

// Before every blended draw that does not write depth (particles among them): bind the scene depth if
// this frame has one, else the far texture. Opaque draws after a resolve mark it stale.
static void PrepareSoftDepth(IDirect3DDevice9* d, DeviceState& ds, bool hdrScene)
{
    InsideScope inside;
    IDirect3DBaseTexture9* t = FarDepth(d, ds);
    bool want = g_cfg.enabled && g_cfg.softParticles && hdrScene && ds.frame.lightBufDone && !ds.frame.firstPerson && !ds.softFailed;
    if (want && (!ds.frame.depthResolved || ds.frame.depthDirty) && ds.frame.depthResolves < 8)
    {
        ds.frame.depthResolves++;
        if (ResolveSceneDepth(d, ds)) { ds.frame.depthResolved = true; ds.frame.depthDirty = false; }
    }
    bool active = want && ds.frame.depthResolved && ds.softDepth && ds.softW && ds.softH;
    if (active) t = ds.softDepth;
    d->SetTexture(SOFT_STAGE, t);
    d->SetSamplerState(SOFT_STAGE, D3DSAMP_MINFILTER, D3DTEXF_POINT);
    d->SetSamplerState(SOFT_STAGE, D3DSAMP_MAGFILTER, D3DTEXF_POINT);
    d->SetSamplerState(SOFT_STAGE, D3DSAMP_MIPFILTER, D3DTEXF_NONE);
    d->SetSamplerState(SOFT_STAGE, D3DSAMP_ADDRESSU, D3DTADDRESS_CLAMP);
    d->SetSamplerState(SOFT_STAGE, D3DSAMP_ADDRESSV, D3DTADDRESS_CLAMP);
    d->SetSamplerState(SOFT_STAGE, D3DSAMP_SRGBTEXTURE, 0);
    float sp[4] = {
        active ? (1.0f / g_cfg.softParticleScale) : 0.0f,
        active ? g_cfg.softParticleBias : 0.0f,
        active ? (0.5f / (float)ds.softW) : 0.0f,
        active ? (0.5f / (float)ds.softH) : 0.0f
    };
    d->SetPixelShaderConstantF(31, sp, 1);
}

float BeforeDraw(IDirect3DDevice9* d, const char* kind, D3DPRIMITIVETYPE type, UINT prims)
{
    DeviceState& ds = g_dev[d];
    bool onScene = ds.rt0 && (ds.rt0 == ds.hdr || ds.rt0 == ds.bb);
    bool hdrScene = ds.frame.active && !ds.frame.postDone && ds.rt0 == ds.hdr;
    if (hdrScene)
    {
        bool hud = false;
        if (g_cfg.hudRule == 1) hud = (ds.fvf & D3DFVF_POSITION_MASK) == D3DFVF_XYZRHW && !ds.vs;
        else if (g_cfg.hudRule == 2) hud = !ds.z && (int)ds.frame.zDraws >= g_cfg.minSceneDraws;
        if (hud) { FinishHdr(d, ds, "HUD boundary"); hdrScene = false; }
    }
    ds.frame.draws++;
    if (onScene && ds.z) { ds.frame.zDraws++; if (ds.frame.firstPerson) ds.frame.fpDraws++; }
    if (ds.ab && !ds.zw) PrepareSoftDepth(d, ds, hdrScene);
    else if (ds.zw && ds.frame.depthResolved) ds.frame.depthDirty = true;

    // Bind 1P BF4 kinematics constants (c248..c251) on every vertex shader draw:
    // Exact identity during world draws (firstPerson=false), rigid 3D BF4 camera-space sway across ALL 1P shaders when firstPerson=true!
    if (ds.vs)
    {
        InsideScope inside;
        static const float kId1pRegs[16] = { 1,0,0,0, 0,1,0,0, 0,0,1,0, 1,1,1,1 };
        const float* regs = (ds.frame.firstPerson && ds.frame.has1pSway && !ds.frame.postDone) ? ds.frame.sway1pRegs : kId1pRegs;
        d->SetVertexShaderConstantF(248, regs, 4);
    }

    // Bind Global Nightfall pixel shader constants (c30) whenever a pixel shader is active during 3D rendering:
    // xyz = precomputed moonlight RGB multiplier (1,1,1 when off -> single 1-ALU mul in all world shaders!), w = active 0/1.
    if (ds.ps)
    {
        InsideScope inside;
        bool nightOn = (onScene || !ds.frame.lightBufDone) && !ds.frame.postDone && IsGlobalNightActive(ds);
        float b = g_cfg.nightBrightness;
        float np[4] = {
            nightOn ? (0.15f * b) : 1.0f,
            nightOn ? (0.20f * b) : 1.0f,
            nightOn ? (0.32f * b) : 1.0f,
            nightOn ? 1.0f : 0.0f
        };
        d->SetPixelShaderConstantF(30, np, 1);
    }

    // ---- light energy: classify BF2's additive draws in the HDR scene
    float gain = 1.0f;
    const char* cls = "";
    if (hdrScene) ds.frame.hdrDraws++;
    if (hdrScene && g_cfg.enabled)
    {
        if (!ds.frame.lightBufDone) ds.frame.lightBufDecls.insert(ds.decl);
        bool additive = ds.ab && ds.dst == D3DBLEND_ONE && (ds.src == D3DBLEND_ONE || ds.src == D3DBLEND_SRCALPHA);
        if (additive)
        {
            if (!ds.frame.lightBufDone)
            {   // terrain light accumulation (scratch, copied out by StretchRect): only worth boosting if
                // the terrain then reads our FP16 copy instead of the clamped 8-bit one
                if (g_cfg.hdrLightBuffer) { gain = g_cfg.lightGain; cls = " [terrain-light]"; ds.frame.boostTerrain++; }
            }
            else if (ds.zw)
            {   // per-light pass over meshes (depth writes on, depth test equal to the base pass)
                if (ds.frame.firstPerson) { gain = g_cfg.lightGainFirstPerson; cls = " [light-1p]"; }
                else { gain = g_cfg.lightGain; cls = " [light]"; }
                ds.frame.boostLight++;
            }
            else if (!ds.frame.lightBufDecls.count(ds.decl))
            {   // sprites/particles: coronas, flares, muzzle flashes, tracers, explosions
                gain = g_cfg.glowGain; cls = " [glow]"; ds.frame.boostGlow++;
                if (g_trace) SaveGlowTextures(ds);
            }
        }
    }
    if (g_trace)
        Tr("%s t=%d n=%u rt=%s vs=%p ps=%p fvf=%x decl=%p z=%u zw=%u ab=%u %u/%u at=%u cull=%u tex0=%p%s",
           kind, type, prims, SurfName(ds, ds.rt0), ds.vs, ds.ps, ds.fvf, ds.decl, ds.z, ds.zw, ds.ab, ds.src, ds.dst, ds.at, ds.cull, ds.tex0, cls);
    return gain;
}

void Boost(IDirect3DDevice9* d, float g, const std::function<void()>& draw)
{
    DeviceState& ds = g_dev[d];
    InsideScope inside;
    float extra = g - 1.0f;
    bool fracOk = ds.src == D3DBLEND_ONE;               // blend factor can stand in for ONE, not for SRCALPHA
    int full = fracOk ? (int)extra : (int)(extra + 0.5f);
    float frac = extra - (float)(int)extra;
    for (int i = 0; i < full; i++) draw();
    if (fracOk && frac > 0.02f)
    {
        DWORD v = (DWORD)(frac * 255.0f + 0.5f);
        d->SetRenderState(D3DRS_BLENDFACTOR, D3DCOLOR_ARGB(v, v, v, v));
        d->SetRenderState(D3DRS_SRCBLEND, D3DBLEND_BLENDFACTOR);
        draw();
        d->SetRenderState(D3DRS_SRCBLEND, ds.src);
        d->SetRenderState(D3DRS_BLENDFACTOR, ds.blendFactor);
    }
}

IDirect3DBaseTexture9* FilterTexture(IDirect3DDevice9* d, DWORD stage, IDirect3DBaseTexture9* t)
{
    if (!t) return t;
    DeviceState& ds = g_dev[d];
    if (t == ds.lightBuf && g_cfg.hdrLightBuffer && ds.frame.active && ds.frame.lightBufFresh && ds.copy.tex)
        return ds.copy.tex;
    return t;
}

void OnEndScene(IDirect3DDevice9* d)
{
    DeviceState& ds = g_dev[d];
    unsigned n = ++g_endScenes;
    if (g_trace) Tr("EndScene rt0=%s", SurfName(ds, ds.rt0));
    if (!g_cfg.enabled || ds.broken) return;

    if (ds.frame.active)
    {
        if (ds.rt0 == ds.hdr) FinishHdr(d, ds, "EndScene");
        return;
    }

    // LDR path
    IDirect3DSurface9* rt = nullptr;
    {
        InsideScope inside;
        if (FAILED(d->GetRenderTarget(0, &rt)) || !rt) return;
    }
    D3DSURFACE_DESC sd; rt->GetDesc(&sd);
    if ((int)n <= g_cfg.logFrames)
        Log("EndScene #%u rt=%s zDraws=%u draws=%u", n, SurfName(ds, rt), ds.frame.zDraws, ds.frame.draws);
    bool colour = sd.Format == D3DFMT_A8R8G8B8 || sd.Format == D3DFMT_X8R8G8B8 || sd.Format == D3DFMT_A16B16G16R16F || sd.Format == D3DFMT_A2R10G10B10;
    bool fresh = ds.frame.processed.insert(rt).second;
    if (colour && fresh && (int)sd.Width >= g_cfg.minTargetWidth && (int)ds.frame.zDraws >= g_cfg.minSceneDraws)
        Run(d, ds, rt, rt, true);
    rt->Release();
}

void OnPresent(IDirect3DDevice9* d)
{
    DeviceState& ds = g_dev[d];
    g_frames++;
    if (ds.frame.active && !ds.frame.postDone)
    {
        { InsideScope inside; Orig(d)->BeginScene(d); }
        FinishHdr(d, ds, "Present");
        { InsideScope inside; Orig(d)->EndScene(d); }
    }
    if (g_trace) { Tr("Present"); fclose(g_trace); g_trace = nullptr; Log("trace written"); }
    bool f9 = (GetAsyncKeyState(VK_F9) & 1) != 0;
    if (g_traceArm || f9)
    {
        g_traceArm = false;
        std::string p = GameDir() + "\\ps2light_trace.txt";
        g_trace = _fsopen(p.c_str(), "w", _SH_DENYWR);
        g_traceSeq = 0;
        Tr("trace of frame %u (hdr=%d hudRule=%d)", g_frames + 1, g_cfg.hdr, g_cfg.hudRule);
    }
    bool f8 = (GetAsyncKeyState(VK_F8) & 1) != 0;
    if (f8)
    {
        DWORD fgPid = 0;
        GetWindowThreadProcessId(GetForegroundWindow(), &fgPid);
        if (fgPid == GetCurrentProcessId())
        {
            // Clean live Day <-> Nightfall toggle on daytime maps: 0 (Day/Native) <-> 2 (Nightfall Auto), persisted to ps2light.ini!
            g_cfg.globalNight = (g_cfg.globalNight == 0) ? 2 : 0;
            WritePrivateProfileStringA("ps2light", "globalNight", (g_cfg.globalNight == 2) ? "2" : "0", ConfigPath().c_str());
            WIN32_FILE_ATTRIBUTE_DATA a;
            if (GetFileAttributesExA(ConfigPath().c_str(), GetFileExInfoStandard, &a)) g_cfgTime = a.ftLastWriteTime;
            const char* modeName = (g_cfg.globalNight == 2) ? "NIGHTFALL ON (daytime maps -> Nightfall)"
                                                            : "DAY / NATIVE (stock maps stay day, Nightfall maps stay night)";
            Log("Global Nightfall toggled via F8 (saved to ps2light.ini): %d - %s (mapFogLum=%.2f)", g_cfg.globalNight, modeName, ds.lastMapFogLum);
        }
    }
    static unsigned s_menuFrames = 0;
    if ((int)ds.frame.zDraws < g_cfg.minSceneDraws)
    {
        if (++s_menuFrames == 60)
        {
            FxPatch_ClearActiveVehicles();
            ds.lastMapFogLum = 0.0f;
            ds.lastNightActive = false;
        }
    }
    else
    {
        s_menuFrames = 0;
        if (ds.frame.maxFogLum > 0.001f) ds.lastMapFogLum = ds.frame.maxFogLum;
        bool nowNight = IsGlobalNightActive(ds);
        if (nowNight != ds.lastNightActive)
        {
            ds.lastNightActive = nowNight;
            Log("Global Nightfall: %s (mode=%d mapFogLum=%.2f)", nowNight ? "ACTIVE" : "INACTIVE", g_cfg.globalNight, ds.lastMapFogLum);
        }
    }
    FxPatch_SetWorldCameraPhase(true);
    ds.prevFpDraws = ds.frame.fpDraws;
    if (ds.bb) { ds.bb->Release(); ds.bb = nullptr; }
    ds.frame = Frame();
}

void OnReset(IDirect3DDevice9* d)
{
    FxPatch_ClearActiveVehicles();
    auto it = g_dev.find(d);
    if (it == g_dev.end()) return;
    DeviceState& ds = it->second;
    for (auto& kv : ds.targets) kv.second.Release();
    ds.targets.clear();
    if (ds.sh.state) { ds.sh.state->Release(); ds.sh.state = nullptr; }
    ReleaseHdr(ds);
    ds.copy.Release();
    ds.lightBuf = nullptr;
    if (ds.softDepth) { ds.softDepth->Release(); ds.softDepth = nullptr; }
    if (ds.farDepth) { ds.farDepth->Release(); ds.farDepth = nullptr; }
    ds.softW = ds.softH = 0;
    ds.rt0 = nullptr;
    ds.broken = false;
    ds.hdrFailed = false;
    Log("released post resources for reset");
}

// ---------------------------------------------------------------- state tracking
DWORD FilterRenderState(IDirect3DDevice9* d, D3DRENDERSTATETYPE s, DWORD v)
{
    DeviceState& ds = g_dev[d];
    switch (s)
    {
    case D3DRS_ZENABLE: ds.z = v; break;
    case D3DRS_ZWRITEENABLE: ds.zw = v; break;
    case D3DRS_ALPHABLENDENABLE: ds.ab = v; break;
    case D3DRS_SRCBLEND: ds.src = v; break;
    case D3DRS_DESTBLEND: ds.dst = v; break;
    case D3DRS_ALPHATESTENABLE: ds.at = v; break;
    case D3DRS_CULLMODE: ds.cull = v; break;
    case D3DRS_BLENDFACTOR: ds.blendFactor = v; break;
    case D3DRS_FOGCOLOR:
        if ((v & 0x00FFFFFF) != 0)
        {
            float r = (float)((v >> 16) & 0xFF);
            float g = (float)((v >> 8) & 0xFF);
            float b = (float)(v & 0xFF);
            float lum = (0.299f * r + 0.587f * g + 0.114f * b) / 255.0f;
            if (ds.frame.active && !ds.frame.postDone && lum > ds.frame.maxFogLum)
            {
                ds.frame.maxFogLum = lum;
                if (ds.lastMapFogLum < 0.001f) ds.lastMapFogLum = lum;
            }
            if (lum >= 0.005f && IsGlobalNightActive(ds))
                return (v & 0xFF000000) | D3DCOLOR_XRGB(14, 21, 38);
        }
        break;
    default: break;
    }
    return v;
}
void OnFVF(IDirect3DDevice9* d, DWORD fvf) { DeviceState& ds = g_dev[d]; ds.fvf = fvf; ds.decl = nullptr; }
void OnDecl(IDirect3DDevice9* d, void* decl) { DeviceState& ds = g_dev[d]; ds.decl = decl; if (decl) ds.fvf = 0; }
void OnVS(IDirect3DDevice9* d, void* vs) { g_dev[d].vs = vs; }
void OnPS(IDirect3DDevice9* d, void* ps) { g_dev[d].ps = ps; }
static const char* TexDesc(void* p)
{
    static char b[96];
    if (!p) return "null";
    IDirect3DBaseTexture9* t = (IDirect3DBaseTexture9*)p;
    if (t->GetType() == D3DRTYPE_TEXTURE)
    {
        D3DSURFACE_DESC dd; ((IDirect3DTexture9*)t)->GetLevelDesc(0, &dd);
        sprintf_s(b, "%p %ux%u %s levels=%u pool=%d", p, dd.Width, dd.Height, FmtName(dd.Format), t->GetLevelCount(), (int)dd.Pool);
    }
    else sprintf_s(b, "%p type=%d", p, (int)t->GetType());
    return b;
}

// debug: when a frame is traced, the textures bound for the glow (particle) draw are saved once as DDS
static bool g_glowTexSaved;
static void SaveGlowTextures(DeviceState& ds)
{
    if (g_glowTexSaved) return;
    g_glowTexSaved = true;
    typedef HRESULT(WINAPI* Save_t)(LPCSTR, int, IDirect3DBaseTexture9*, const PALETTEENTRY*);
    HMODULE m = GetModuleHandleA("d3dx9_25.dll");
    Save_t save = m ? (Save_t)GetProcAddress(m, "D3DXSaveTextureToFileA") : nullptr;
    for (int i = 0; i < 4; i++)
    {
        if (!ds.tex[i] || !save) continue;
        std::string p = GameDir() + "\\ps2light_glowtex_s" + std::to_string(i) + ".dds";
        HRESULT hr = save(p.c_str(), 4 /*D3DXIFF_DDS*/, (IDirect3DBaseTexture9*)ds.tex[i], nullptr);
        Log("glow texture stage %d (%s) saved: hr=%08x", i, TexDesc(ds.tex[i]), (unsigned)hr);
    }
}

void OnTexture(IDirect3DDevice9* d, DWORD stage, void* tex)
{
    DeviceState& ds = g_dev[d];
    if (stage == 0) ds.tex0 = tex;
    if (stage < 4) ds.tex[stage] = tex;
    if (g_trace && tex) Tr("  SetTexture %u %s", stage, TexDesc(tex));
}
void OnClear(IDirect3DDevice9* d, DWORD flags, D3DCOLOR color, DWORD rects)
{
    DeviceState& ds = g_dev[d];
    if (g_trace) Tr("Clear flags=%x color=%08x rects=%u rt=%s", flags, color, rects, SurfName(ds, ds.rt0));
    // the scene target is cleared again after the terrain light accumulation: the light-buffer phase is over
    // (the first clear of the scene target follows the shadow-map draws, so count only draws into the scene)
    if ((flags & D3DCLEAR_TARGET) && ds.frame.active && ds.rt0 == ds.hdr && ds.frame.hdrDraws > 0) ds.frame.lightBufDone = true;
    // a depth-only clear late in the scene: BF2 is about to draw the first-person weapon and arms.
    // Run INTZ deferred SpotLights + PS2 height fog right BEFORE this clear so world depth is 100% intact
    // and the 1P rifle/hands render cleanly on top of the headlight beams and fog!
    if (!(flags & D3DCLEAR_TARGET) && (flags & D3DCLEAR_ZBUFFER) && ds.frame.active && ds.rt0 == ds.hdr && ds.frame.lightBufDone)
    {
        if (!ds.frame.firstPerson && !ds.frame.deferredDone) RunDeferredLights(d, ds, true);
        if (!ds.frame.firstPerson)
            ds.frame.has1pSway = Compute1PCamSway(ds.frame.sway1pRegs);
        ds.frame.firstPerson = true;
        FxPatch_SetWorldCameraPhase(false);
    }
}
void OnViewport(IDirect3DDevice9* d, const D3DVIEWPORT9* vp)
{
    if (g_trace && vp) Tr("Viewport %u,%u %ux%u z%.2f-%.2f", vp->X, vp->Y, vp->Width, vp->Height, vp->MinZ, vp->MaxZ);
}
void OnDepth(IDirect3DDevice9* d, IDirect3DSurface9* s)
{
    DeviceState& ds = g_dev[d];
    if (g_trace) Tr("SetDepthStencil %s", SurfName(ds, s));
    // BF2 unbinds the depth buffer right before it draws the HUD: tone map the 3D scene there.
    if (!s && g_cfg.hudRule == 4 && ds.frame.active && !ds.frame.postDone && ds.rt0 == ds.hdr &&
        (int)ds.frame.zDraws >= g_cfg.minSceneDraws)
        FinishHdr(d, ds, "depth unbound (HUD)");
}

// BF2 draws its terrain dynamic-light accumulation into the backbuffer as scratch space and copies it
// out with StretchRect. During an HDR frame that content is in the FP16 target: resolve it and draw it
// into the game's texture (8-bit, clamped exactly as before).
bool OnStretchRect(IDirect3DDevice9* d, IDirect3DSurface9* s, const RECT* sr, IDirect3DSurface9* t, const RECT* tr)
{
    DeviceState& ds = g_dev[d];
    if (g_trace) { char a[96]; strcpy_s(a, SurfName(ds, s)); Tr("StretchRect %s -> %s", a, SurfName(ds, t)); }
    if (!(ds.frame.active && !ds.frame.postDone && s && s == ds.bb && t && ds.hdr)) return false;
    if (sr || tr) { static bool warned; if (!warned) { warned = true; Log("StretchRect from backbuffer with rects: copied whole surface"); } }

    InsideScope inside;
    if (!ds.sh.ok && !CreateShaders(d, ds.sh)) return false;
    D3DSURFACE_DESC hd; ds.hdr->GetDesc(&hd);
    if (!ds.copy.tex || ds.copy.w != hd.Width || ds.copy.h != hd.Height)
    {
        ds.copy.Release();
        if (!ds.copy.Create(d, hd.Width, hd.Height, D3DFMT_A16B16G16R16F)) { Log("copy target failed"); return false; }
    }
    if (FAILED(d->StretchRect(ds.hdr, nullptr, ds.copy.surf, nullptr, D3DTEXF_NONE))) return false;
    D3DSURFACE_DESC td; t->GetDesc(&td);
    ds.frame.lightBufDone = true;
    ds.frame.lightBufFresh = true;
    {
        IDirect3DTexture9* owner = nullptr;
        if (SUCCEEDED(t->GetContainer(__uuidof(IDirect3DTexture9), (void**)&owner)) && owner)
        {
            if (ds.lightBuf != owner) Log("terrain light buffer: texture %p (%ux%u %s) -> FP16 copy %s", owner, td.Width, td.Height,
                                          FmtName(td.Format), g_cfg.hdrLightBuffer ? "substituted" : "not substituted");
            ds.lightBuf = owner;
            owner->Release();
        }
    }

    if (!ds.sh.state && FAILED(d->CreateStateBlock(D3DSBT_ALL, &ds.sh.state))) return false;
    ds.sh.state->Capture();
    IDirect3DSurface9 *oldRT = nullptr, *oldDS = nullptr;
    d->GetRenderTarget(0, &oldRT);
    d->GetDepthStencilSurface(&oldDS);
    D3DVIEWPORT9 oldVP; d->GetViewport(&oldVP);
    d->SetDepthStencilSurface(nullptr);
    d->SetVertexDeclaration(ds.sh.decl);
    d->SetVertexShader(ds.sh.vs);
    DWORD rs[][2] = { { D3DRS_ZENABLE, FALSE }, { D3DRS_ZWRITEENABLE, FALSE }, { D3DRS_ALPHABLENDENABLE, FALSE }, { D3DRS_ALPHATESTENABLE, FALSE },
        { D3DRS_CULLMODE, D3DCULL_NONE }, { D3DRS_STENCILENABLE, FALSE }, { D3DRS_SCISSORTESTENABLE, FALSE }, { D3DRS_COLORWRITEENABLE, 0xF },
        { D3DRS_SRGBWRITEENABLE, FALSE }, { D3DRS_FOGENABLE, FALSE }, { D3DRS_CLIPPLANEENABLE, 0 } };
    for (auto& r : rs) d->SetRenderState((D3DRENDERSTATETYPE)r[0], r[1]);
    SetTarget(d, t, td.Width, td.Height);
    Tex(d, 0, ds.copy.tex);
    PS(d, ds.sh.copy, ds.copy);
    Quad(d);
    d->SetTexture(0, nullptr);
    d->SetRenderTarget(0, oldRT);
    d->SetDepthStencilSurface(oldDS);
    d->SetViewport(&oldVP);
    ds.sh.state->Apply();
    if (oldRT) oldRT->Release();
    if (oldDS) oldDS->Release();
    return true;
}
}
