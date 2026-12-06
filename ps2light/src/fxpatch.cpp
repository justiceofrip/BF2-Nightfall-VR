// FxPatch: gives BF2's own lighting shaders PlanetSide 2's point-light falloff, at load time.
//
// BF2 ships its shaders as .fx source (Shaders_client.zip) and compiles them through d3dx9_25.dll.
// PS2Light hooks RendDX9's imports of D3DXCreateEffect / D3DXCreateEffectCompiler and rewrites the
// falloff expressions in the source text (and in every #include, through a wrapping include handler)
// before they reach the compiler. No archive or file of the game is modified.
//
// BF2 falloffs (all for one light pass):            PS2 (LocalLights, D3D9 path):
//   1 - saturate(d^2 / R^2)   most shaders            att = saturate(1 - d/R)^2
//   1 - saturate(d * A)       RaShaderSM (A = 1/R^2, used as if 1/R: treated as d^2 / R^2 here)
// Every match becomes ps2l_att(d^2 / R^2), defined at the top of each effect.
//
// Compile tiers per effect: A = patched; B = patched with ps_1_x targets promoted to ps_2_0 (ps_1_x has
// no sqrt; those techniques are fallbacks for 2004 hardware); C = original source. Logged per effect.
//
// BF2 caches compiled effects (Documents\Battlefield 2\mods\<mod>\cache). RendDX9's fopen and
// CreateDirectoryA are hooked so PS2Light's compiled shaders live in cache_ps2light_v1 next to it: the
// stock cache is never read for patched shaders and never written with them.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <d3d9.h>
#include <intrin.h>
#include <cstdio>
#include <cstring>
#include <cctype>
#include <cmath>
#include <algorithm>
#include <string>
#include <vector>
#include <map>
#include <regex>
#include "postfx.h"

namespace
{
struct XMacro { LPCSTR Name; LPCSTR Definition; };
struct XInclude
{
    virtual HRESULT __stdcall Open(int type, LPCSTR name, LPCVOID parent, LPCVOID* data, UINT* bytes) = 0;
    virtual HRESULT __stdcall Close(LPCVOID data) = 0;
};
struct XBuffer : IUnknown
{
    virtual LPVOID __stdcall GetBufferPointer() = 0;
    virtual DWORD __stdcall GetBufferSize() = 0;
};

typedef HRESULT(WINAPI* CreateEffect_t)(IDirect3DDevice9*, LPCVOID, UINT, const XMacro*, XInclude*, DWORD, void*, IUnknown**, XBuffer**);
typedef HRESULT(WINAPI* CreateEffectCompiler_t)(LPCSTR, UINT, const XMacro*, XInclude*, DWORD, IUnknown**, XBuffer**);
typedef FILE* (__cdecl* fopen_t)(const char*, const char*);
typedef BOOL(WINAPI* CreateDirectoryA_t)(LPCSTR, LPSECURITY_ATTRIBUTES);

// [0] = d3dx9_24 (RendDX9 loads it at run time and compiles the Ra shaders with it), [1] = d3dx9_25 (imported)
CreateEffect_t g_ce[2];
CreateEffectCompiler_t g_cec[2];
const char* kD3dx[2] = { "d3dx9_24.dll", "d3dx9_25.dll" };
fopen_t g_origFopen;
CreateDirectoryA_t g_origCreateDirectoryA;
IDirect3DDevice9* g_dev;
int g_mode = 1;            // shaderPatch from the ini (read once at install)
const char* kCacheDir = "cache_ps2light_v17";   // v17: clean 1P rendering (zero c248 ghosting; native BF4 3D cameraSpring + zoomLod 0 ADS)
unsigned g_stat[3], g_unchanged, g_origFailed;

const char* kHelper =
    "float ps2l_att(float q) { float t = saturate(1.0 - sqrt(saturate(q))); return t * t; }\n"
    "float ps2l_ndotl(float nl) { float w = saturate(0.5 - 0.5 * nl); float w2 = w * w; return saturate(nl) + w2 * w2 * 0.02533; }\n";

// ---------------------------------------------------------------- text patching
bool IdentChar(char c) { return isalnum((unsigned char)c) || c == '_' || c == '.'; }

std::string Lower(std::string s) { for (auto& c : s) c = (char)tolower((unsigned char)c); return s; }

bool IsAttExpr(const std::string& e)
{
    std::string l = Lower(e);
    bool dist = l.find("dot(") != std::string::npos || l.find("length(") != std::string::npos ||
                l.find("lensqr") != std::string::npos || l.find("distsqr") != std::string::npos;
    bool att = l.find("atten") != std::string::npos || l.find("attsqrinv") != std::string::npos ||
               l.find("invdotandlightatt.b") != std::string::npos || l.find("tanlightvec.w") != std::string::npos;
    return dist && att;
}

std::string Trim(const std::string& s)
{
    size_t a = s.find_first_not_of(" \t\r\n"), b = s.find_last_not_of(" \t\r\n");
    return a == std::string::npos ? std::string() : s.substr(a, b - a + 1);
}

// index of the ')' matching the '(' at s[open], or npos
size_t MatchParen(const std::string& s, size_t open)
{
    int depth = 0;
    for (size_t i = open; i < s.size(); i++)
    {
        if (s[i] == '(') depth++;
        else if (s[i] == ')' && --depth == 0) return i;
    }
    return std::string::npos;
}

// "length(X) * A" (one length) -> "dot(X, X) * A": every BF2 attenuation constant is 1/R^2
std::string ToSquared(const std::string& expr)
{
    std::string e = Trim(expr);
    if (e.compare(0, 7, "length(") != 0) return e;
    size_t close = MatchParen(e, 6);
    if (close == std::string::npos) return e;
    std::string x = e.substr(7, close - 7);
    std::string rest = Trim(e.substr(close + 1));
    if (rest.empty() || rest[0] != '*' || Lower(rest).find("length(") != std::string::npos) return e;
    return "dot(" + x + ", " + x + ") " + rest;
}

// "1", "1.0", "1.f" ... ending exactly at s[end-1]; returns its start or npos
size_t OneBefore(const std::string& s, size_t end)
{
    size_t i = end;
    while (i > 0 && (s[i - 1] == '0' || s[i - 1] == '.' || s[i - 1] == 'f')) i--;
    if (i == 0 || s[i - 1] != '1') return std::string::npos;
    i--;
    if (i > 0 && IdentChar(s[i - 1])) return std::string::npos;
    std::string tok = s.substr(i, end - i);
    static const std::regex one("^1(\\.0*)?f?$");
    return std::regex_match(tok, one) ? i : std::string::npos;
}

size_t SkipWs(const std::string& s, size_t i) { while (i < s.size() && (s[i] == ' ' || s[i] == '\t')) i++; return i; }

// one operand: identifier/number with member access, calls and indexing, or a parenthesised group
size_t ParseOperand(const std::string& s, size_t i)
{
    i = SkipWs(s, i);
    if (i >= s.size()) return std::string::npos;
    if (s[i] == '(')
    {
        size_t c = MatchParen(s, i);
        return c == std::string::npos ? c : c + 1;
    }
    size_t st = i;
    while (i < s.size())
    {
        if (IdentChar(s[i])) { i++; continue; }
        if (s[i] == '(') { size_t c = MatchParen(s, i); if (c == std::string::npos) return c; i = c + 1; continue; }
        if (s[i] == '[') { size_t c = s.find(']', i); if (c == std::string::npos) return c; i = c + 1; continue; }
        break;
    }
    return i > st ? i : std::string::npos;
}

// operand ('*' operand)*
size_t ParseProduct(const std::string& s, size_t i)
{
    size_t j = ParseOperand(s, i);
    while (j != std::string::npos)
    {
        size_t k = SkipWs(s, j);
        if (k < s.size() && s[k] == '*') j = ParseOperand(s, k + 1);
        else break;
    }
    return j;
}

// Rewrites every "1 - T" where T is a light distance^2 times an attenuation constant:
//   1 - saturate(q)   1 - (q)   1 - q   (q = dot(l,l)*att, length(l)*att, lenSqr*att ...)
// including the ones inside saturate(1 - q), which then wrap an already-saturated value.
// ---------------------------------------------------------------- soft particles
// PlanetSide 2's SpriteParticleEmitter fades every particle against the scene depth:
//   depth_fade = saturate((scene_view_depth - particle_view_depth) / (particle_size * softness))
// BF2's Particles.fx has no depth input, so the vertex shader is given the particle's view depth, its
// fade scale and the two projection terms that turn a depth-buffer value back into view depth; the pixel
// shaders read PS2Light's copy of the scene depth (INTZ, sampler s12) and fade: additive particles by
// colour, alpha-blended ones by alpha. PS2Light binds a 1x1 "far" depth whenever no scene depth exists,
// so the fade is then 1 and particles look exactly as before.
static const char* kSoftHelper =
    "\nsampler2D ps2l_sceneDepth : register(s12);\n"
    "float4 ps2l_softParams : register(c31);\n"
    "float ps2l_soft(float4 soft, float4 scr)\n"
    "{\n"
    "\tfloat2 uv = scr.xy / scr.w * float2(0.5, -0.5) + 0.5 + ps2l_softParams.zw;\n"
    "\tfloat d = tex2D(ps2l_sceneDepth, uv).r;\n"
    "\tfloat sceneZ = soft.w / min(d - soft.z, -1e-7);\n"
    "\tfloat fade = saturate((sceneZ - soft.x + ps2l_softParams.y) * soft.y * ps2l_softParams.x);\n"
    "\treturn ps2l_softParams.x > 0.0 ? fade : 1.0;\n"
    "}\n";

size_t MatchBrace(const std::string& s, size_t open)
{
    int depth = 0;
    for (size_t i = open; i < s.size(); i++)
    {
        if (s[i] == '{') depth++;
        else if (s[i] == '}' && --depth == 0) return i;
    }
    return std::string::npos;
}

void PatchParticles(std::string& s, unsigned& count)
{
    size_t st = s.find("struct VS_PARTICLE_OUTPUT");
    size_t vs = s.find("Out.HPos = mul(pos, myWP);");
    if (st == std::string::npos || vs == std::string::npos || s.find("ps2l_soft") != std::string::npos) return;
    // vertex shader: positive view depth (Out.HPos.w, LH/RH-invariant), 1 / particle size,
    // and projection z terms (myWP[2][2] * myWP[2][3] is always zf/(zf-zn), LH/RH-invariant)
    std::string vsAdd = "\n\tOut.ps2lScreen = Out.HPos;\n"
                        "\tOut.ps2lSoft = float4(Out.HPos.w, 1.0 / max(size, 0.05), myWP[2][2] * myWP[2][3], myWP[3][2]);\n";
    s.insert(vs + strlen("Out.HPos = mul(pos, myWP);"), vsAdd);
    // output struct: two free interpolators (BF2 uses TEXCOORD0-5)
    size_t end = s.find("};", st);
    if (end == std::string::npos) return;
    s.insert(end, "\tfloat4 ps2lSoft : TEXCOORD6;\n\tfloat4 ps2lScreen : TEXCOORD7;\n");
    s.insert(st, kSoftHelper);
    // pixel shaders taking the particle input: fade before they return
    static const std::regex fn(R"((vec4|float4)\s+(psParticle\w*)\s*\(\s*VS_PARTICLE_OUTPUT\s+input[^)]*\)\s*:\s*COLOR\s*\{)");
    size_t from = 0;
    for (;;)
    {
        std::smatch m;
        std::string tail = s.substr(from);
        if (!std::regex_search(tail, m, fn)) break;
        size_t open = from + m.position(0) + m.length(0) - 1;
        size_t close = MatchBrace(s, open);
        if (close == std::string::npos) break;
        size_t ret = s.find("return color;", open);
        if (ret != std::string::npos && ret < close)
        {
            bool additive = m[2].str().find("Additive") != std::string::npos;
            std::string fade = additive ? "color.rgb *= ps2l_soft(input.ps2lSoft, input.ps2lScreen);\n\t"
                                        : "color.a *= ps2l_soft(input.ps2lSoft, input.ps2lScreen);\n\t";
            s.insert(ret, fade);
            close += fade.size();
            count++;
        }
        from = close + 1;
    }
    count++;
}

// PS2 wrap bounce on local point lights: saturate(N.L) + pow(0.5 - 0.5 * N.L, 4) * 0.02533.
// Also prevents negative N.L from subtracting light in FP16 terrain light accumulation.
bool ReplaceAll(std::string& s, const char* from, const char* to, unsigned& count)
{
    size_t fl = strlen(from), tl = strlen(to), p = 0;
    bool hit = false;
    while ((p = s.find(from, p)) != std::string::npos)
    {
        s.replace(p, fl, to);
        p += tl;
        count++;
        hit = true;
    }
    return hit;
}

void PatchWrapBounce(std::string& s, unsigned& count)
{
    // Prevent stock SkinnedMesh.fx / SkinnedMesh_r3x0.fx / SkinnedMesh_dx9.dfx / RaShaderSM.fx / RaShaderBM.fx
    // from producing FP16 NaN (which poisons additive _POINTLIGHT_ blending: base + NaN = NaN -> pitch black!).
    ReplaceAll(s, "rimDiff = pow(rimDiff,3);", "rimDiff = pow(max(saturate(rimDiff), 1e-4),3);", count);
    ReplaceAll(s, "rimDiff = pow(rimDiff, 3);", "rimDiff = pow(max(saturate(rimDiff), 1e-4), 3);", count);
    ReplaceAll(s, "pow(dot(expnormal.rgb, indata.HalfVec), 36)",
                  "pow(max(saturate(dot(expnormal.rgb, indata.HalfVec)), 1e-4), 36)", count);
    ReplaceAll(s, "pow(dot(expnormal.rgb, indata.HalfVec), 16)",
                  "pow(max(saturate(dot(expnormal.rgb, indata.HalfVec)), 1e-4), 16)", count);
    ReplaceAll(s, "pow(dot(normal.rgb, indata.HalfVec), 36)",
                  "pow(max(saturate(dot(normal.rgb, indata.HalfVec)), 1e-4), 36)", count);
    // RaShaderSM.fx & RaShaderBM.fx: guard degenerate vertex tangents (cross==0 -> normalize(0)=NaN!)
    ReplaceAll(s, "\tvec3 binormal = normalize(cross(input.Tan, input.Normal)) * flip;",
                  "\tvec3 ps2l_cr = cross(input.Tan, input.Normal);\r\n\tvec3 binormal = (dot(ps2l_cr, ps2l_cr) > 1e-10 ? normalize(ps2l_cr) : vec3(0, 1, 0)) * flip;", count);
    ReplaceAll(s, "\tvec3 binormal = normalize(cross(unpackedTan, unpackedNormal)) * flip;",
                  "\tvec3 ps2l_cr = cross(unpackedTan, unpackedNormal);\r\n\tvec3 binormal = (dot(ps2l_cr, ps2l_cr) > 1e-10 ? normalize(ps2l_cr) : vec3(0, 1, 0)) * flip;", count);
    ReplaceAll(s, "\tvec3 binormal = normalize(cross(indata.Tan, indata.Normal));",
                  "\tvec3 ps2l_cr = cross(indata.Tan, indata.Normal);\r\n\tvec3 binormal = (dot(ps2l_cr, ps2l_cr) > 1e-10 ? normalize(ps2l_cr) : vec3(0, 1, 0));", count);
    // RaShaderBM.fx: prevent rsqrt(0)/pow(neg) NaN -> black roof/hull blotches when lightVec == -eyeVec or dot > 1!
    ReplaceAll(s, "\t\ttanNormal.xyz = normalize(tanNormal.xyz);",
                  "\t\ttanNormal.xyz = normalize(tanNormal.xyz + vec3(0, 0, 1e-5));", count);
    ReplaceAll(s, "\t\tlightVec = fastNormalize(lightVec);",
                  "\t\tlightVec = normalize(lightVec + 1e-5);", count);
    ReplaceAll(s, "\t\thalfVec = fastNormalize(halfVec, (NVIDIA || RAPATH < 1) ? NRMMATH : NRMCUBE);",
                  "\t\thalfVec = normalize(halfVec + 1e-5);", count);
    ReplaceAll(s, "Out.Interpolated[__HVECINTERPIDX].xyz = normalize(Out.Interpolated[__HVECINTERPIDX].xyz);",
                  "Out.Interpolated[__HVECINTERPIDX].xyz = normalize(Out.Interpolated[__HVECINTERPIDX].xyz + 1e-5);", count);
    ReplaceAll(s, "Out.Interpolated[__ENVMAPINTERPIDX].w = pow((R0 + (1.0 - R0) * (1.0 - dot(worldEyeVec, getWorldNormal(input)))), 2);",
                  "Out.Interpolated[__ENVMAPINTERPIDX].w = pow(max(R0 + (1.0 - R0) * saturate(1.0 - dot(worldEyeVec, getWorldNormal(input))), 1e-4), 2);", count);
    ReplaceAll(s, "\toutColor.rgb = (outColor.rgb > 0.0 && outColor.rgb < 65000.0) ? outColor.rgb : 0.0;\r\n\toutColor.a *= Transparency.a;",
                  "\toutColor.rgb = clamp(outColor.rgb, 0.0, 65000.0);\r\n\toutColor.a *= Transparency.a;", count);
    // RaShaderSM.fx: guard zero-length normal / lightVec / HalfVec and pow(0, SpecularPower)
    ReplaceAll(s, "\t\tnormal.xyz = normalize(normal.xyz);",
                  "\t\tnormal.xyz = normalize(normal.xyz + vec3(0, 0, 1e-5));", count);
    ReplaceAll(s, "\t\tlightVec = normalize(lightVec);",
                  "\t\tlightVec = normalize(lightVec + 1e-6);", count);
    ReplaceAll(s, "\tscalar specular = pow(saturate(dot(normalize(input.HalfVecAndOccShadow.xyz), normal)), SpecularPower);",
                  "\tscalar specular = pow(max(saturate(dot(normalize(input.HalfVecAndOccShadow.xyz + 1e-6), normal)), 1e-4), max(SpecularPower, 1.0));", count);
    // Universal FP16 ROP guard for RaShaderSM.fx & SkinnedMesh_dx9.dfx: strip NaN/Inf/negative BEFORE additive blend!
    ReplaceAll(s, "\toutColor.a = diffuseTex.a*Transparency.a;\r\n\r\n\treturn outColor;",
                  "\toutColor.rgb = clamp(outColor.rgb, 0.0, 65000.0);\r\n\toutColor.a = diffuseTex.a*Transparency.a;\r\n\r\n\treturn outColor;", count);
    ReplaceAll(s, "\toutColor.a = diffuseTex.a*Transparency.a;\n\n\treturn outColor;",
                  "\toutColor.rgb = clamp(outColor.rgb, 0.0, 65000.0);\n\toutColor.a = diffuseTex.a*Transparency.a;\n\n\treturn outColor;", count);
    ReplaceAll(s, "\treturn totalcolor;",
                  "\ttotalcolor.rgb = clamp(totalcolor.rgb, 0.0, 65000.0);\n\treturn totalcolor;", count);
    // commonVertexLight.fx (terrain Hi/Shared, StaticMesh vertex point/spot lights)
    ReplaceAll(s, "scalar intensity = dot(lvec, normal) * radialAtt;",
                  "scalar intensity = ps2l_ndotl(dot(lvec, normal)) * radialAtt;", count);
    ReplaceAll(s, "scalar intensity = dot(lvec, normal) * radialAtt * conicalAtt;",
                  "scalar intensity = ps2l_ndotl(dot(lvec, normal)) * radialAtt * conicalAtt;", count);
    // RaShaderSTM.fx & STM1_4.fx (getPointPixelLighting: point-light only)
    ReplaceAll(s, "vec3 pointDiff = saturate(dot(compNormal.xyz, normLightVec)) * Lights[0].color;",
                  "vec3 pointDiff = ps2l_ndotl(dot(compNormal.xyz, normLightVec)) * Lights[0].color;", count);
    // RaShaderBM.fx (guard with _POINTLIGHT_ so sun/moon directional pass stays untouched)
    ReplaceAll(s, "vec4 dot3Light = saturate(dot(lightVec, normal));",
                  "#if _POINTLIGHT_\n\tvec4 dot3Light = ps2l_ndotl(dot(lightVec, normal));\n#else\n\tvec4 dot3Light = saturate(dot(lightVec, normal));\n#endif", count);
    // RaShaderSM.fx (guard with _POINTLIGHT_)
    ReplaceAll(s, "scalar dot3Light = saturate(dot(lightVec, normal));",
                  "#if _POINTLIGHT_\n\tscalar dot3Light = ps2l_ndotl(dot(lightVec, normal));\n#else\n\tscalar dot3Light = saturate(dot(lightVec, normal));\n#endif", count);
    // SkinnedMesh.fx (PV point/spot lights)
    ReplaceAll(s, "outdata.Diffuse = dot(lvecNormalized, Normal);",
                  "outdata.Diffuse = ps2l_ndotl(dot(lvecNormalized, Normal));", count);
    ReplaceAll(s, "outdata.Diffuse = dot(lvecnorm,Normal) * lightColor;",
                  "outdata.Diffuse = ps2l_ndotl(dot(lvecnorm,Normal)) * lightColor;", count);
    // RaShaderSM.fx (!_HASNORMALMAP_ vertex point light: DICE omitted attenuation completely, making
    // distant/non-normalmapped soldiers glow at full point-light brightness across the whole map!)
    ReplaceAll(s,
        "\tvec4 lighting = lit(dot(normalize(lVec), input.Normal), dot(normalize(hVec), input.Normal), SpecularPower);\r\n"
        "\tOut.DiffuseAndHemiLerp.rgb = (lighting.y * Lights[0].color) * 0.5;\r\n"
        "\t#if _POINTLIGHT_\r\n"
        "\t\tOut.Specular = (lighting.z * Lights[0].color * /*StaticGloss*/0.15) * 0.5;",
        "\tscalar nl = dot(normalize(lVec), input.Normal);\r\n"
        "\tvec4 lighting = lit(nl, dot(normalize(hVec), input.Normal), SpecularPower);\r\n"
        "\tOut.DiffuseAndHemiLerp.rgb = (lighting.y * Lights[0].color) * 0.5;\r\n"
        "\t#if _POINTLIGHT_\r\n"
        "\t\tscalar vAtt = ps2l_att(dot(lVec, lVec) * Lights[0].attenuation);\r\n"
        "\t\tOut.DiffuseAndHemiLerp.rgb = (ps2l_ndotl(nl) * vAtt * Lights[0].color) * 0.5;\r\n"
        "\t\tOut.Specular = (lighting.z * vAtt * Lights[0].color * /*StaticGloss*/0.15) * 0.5;", count);
    // LF fallback for the same RaShaderSM.fx block
    ReplaceAll(s,
        "\tvec4 lighting = lit(dot(normalize(lVec), input.Normal), dot(normalize(hVec), input.Normal), SpecularPower);\n"
        "\tOut.DiffuseAndHemiLerp.rgb = (lighting.y * Lights[0].color) * 0.5;\n"
        "\t#if _POINTLIGHT_\n"
        "\t\tOut.Specular = (lighting.z * Lights[0].color * /*StaticGloss*/0.15) * 0.5;",
        "\tscalar nl = dot(normalize(lVec), input.Normal);\n"
        "\tvec4 lighting = lit(nl, dot(normalize(hVec), input.Normal), SpecularPower);\n"
        "\tOut.DiffuseAndHemiLerp.rgb = (lighting.y * Lights[0].color) * 0.5;\n"
        "\t#if _POINTLIGHT_\n"
        "\t\tscalar vAtt = ps2l_att(dot(lVec, lVec) * Lights[0].attenuation);\n"
        "\t\tOut.DiffuseAndHemiLerp.rgb = (ps2l_ndotl(nl) * vAtt * Lights[0].color) * 0.5;\n"
        "\t\tOut.Specular = (lighting.z * vAtt * Lights[0].color * /*StaticGloss*/0.15) * 0.5;", count);
    // RaShaderBM.fx (!_HASPERPIXELLIGHTING_ vertex point light: DICE wrote d/R^2 instead of 1 - d^2/R^2!)
    ReplaceAll(s, "scalar attenuation = length(Lights[0].pos - getWorldPos(input)) * Lights[0].attenuation;",
                  "vec3 pLVec = Lights[0].pos - getWorldPos(input); scalar attenuation = ps2l_att(dot(pLVec, pLVec) * Lights[0].attenuation);", count);
    // RaShaderLeaf.fx (trees, ferns, overgrowth bushes): DICE used LdotN=1 and ps_1_3 mul_x4(t0, v0+v0) = 4x
    // brightness, which in FP16 HDR + lightGain turns bushes near any light into nuclear yellow-white fire!
    // Replace LdotN=1 with two-sided leaf diffuse scaled by 0.22 to cancel the 4x and match terrain/buildings.
    ReplaceAll(s, "float LdotN\t= 1;//saturate( (dot(normal, -normalize(lightVec))));",
                  "float LdotN = 0.22 * (0.35 + 0.65 * abs(dot(normal, normalize(lightVec))));", count);
    // Undergrowth.fx: DICE sums up to 4 omnidirectional point lights (no N.L), multiplies by 4x (*2 then *2),
    // and relied on the 8-bit backbuffer clamping to 1.0. Scale at the source and saturate diffuse foliage output.
    ReplaceAll(s, ") * pointLightColor[i];",
                  ") * pointLightColor[i] * 0.28;", count);
    ReplaceAll(s, "terrainColor.rgb = base.rgb * terrainColor.rgb * terrainLight.rgb * 2;",
                  "terrainColor.rgb = saturate(base.rgb * terrainColor.rgb * terrainLight.rgb * 2);", count);
    ReplaceAll(s, "outcol.rgb = color;",
                  "outcol.rgb = saturate(color);", count);
    // RaShaderBMadditive.fx (Alpha_One emissive BundledMeshes):
    // Stock BF2 sets ZFunc = ALWAYS (draws through walls and hulls!) and omits CullMode = NONE.
    ReplaceAll(s, "\t\tZFunc = ALWAYS;\r\n\t\tAlphaTestEnable \t= TRUE;",
                  "\t\tZEnable = true;\r\n\t\tZFunc = LESSEQUAL;\r\n\t\tCullMode = NONE;\r\n\t\tAlphaTestEnable \t= TRUE;", count);
    ReplaceAll(s, "\t\tZFunc = ALWAYS;\n\t\tAlphaTestEnable \t= TRUE;",
                  "\t\tZEnable = true;\n\t\tZFunc = LESSEQUAL;\n\t\tCullMode = NONE;\n\t\tAlphaTestEnable \t= TRUE;", count);
    // RaShaderBM.fx: rigid 3D emissive sculpted glass vehicle headlight & brake-light lenses.
    // BundledMesh.fx/AlphaNoHemiLight with setSpecularStaticGloss >= 50 (stock meshes use 0..4)
    // renders in the base pass as crisp Z-buffered 3.8x HDR emissive (zero billboards, zero angle fade;
    // PS2Light's thresholdless 1/128 bloom + OverbrightColorEffects create natural halogen/brake glare).
    // Occupied-only visibility is toggled natively via child local transform [child+0xCC] in Hook_PcoHandleMessage.
    ReplaceAll(s, "\toutColor.a *= Transparency.a;\r\n\treturn outColor;",
                  "#if _HASSTATICGLOSS_\r\n"
                  "\t#if _POINTLIGHT_\r\n"
                  "\t\toutColor.rgb *= (1.0 - step(50.0, StaticGloss));\r\n"
                  "\t#else\r\n"
                  "\t\tscalar ps2l_em = step(50.0, StaticGloss);\r\n"
                  "\t\toutColor.rgb = lerp(outColor.rgb, diffuseCol.rgb * 3.8, ps2l_em);\r\n"
                  "\t#endif\r\n"
                  "#endif\r\n"
                  "\toutColor.rgb = clamp(outColor.rgb, 0.0, 65000.0);\r\n"
                  "\toutColor.a *= Transparency.a;\r\n\treturn outColor;", count);
    ReplaceAll(s, "\toutColor.a *= Transparency.a;\n\treturn outColor;",
                  "#if _HASSTATICGLOSS_\n"
                  "\t#if _POINTLIGHT_\n"
                  "\t\toutColor.rgb *= (1.0 - step(50.0, StaticGloss));\n"
                  "\t#else\n"
                  "\t\tscalar ps2l_em = step(50.0, StaticGloss);\n"
                  "\t\toutColor.rgb = lerp(outColor.rgb, diffuseCol.rgb * 3.8, ps2l_em);\n"
                  "\t#endif\n"
                  "#endif\n"
                  "\toutColor.rgb = clamp(outColor.rgb, 0.0, 65000.0);\n"
                  "\toutColor.a *= Transparency.a;\n\treturn outColor;", count);
}

// ---------------------------------------------------------------- Scalable All-Maps Nightfall
// Converts ANY BF2 daytime map into Nightfall at runtime (zero custom skyboxes, zero stock archive edits).
// Controlled live via c30 (ps2l_nightParams: xyz=precomputed moonlight RGB multiplier, w=active 0..1) and F8 hotkey.
// World shaders pay only 1 ALU instruction (mul), staying cleanly inside ps_2_0's 64-slot limit even on RaShaderSM!
static const char* kNightHelper =
    "#ifndef PS2L_NIGHT_DEFINED\n"
    "#define PS2L_NIGHT_DEFINED\n"
    "float4 ps2l_nightParams : register(c30);\n"
    "float3 ps2l_nightSun()     { return ps2l_nightParams.xyz; }\n"
    "float3 ps2l_nightGI()      { return ps2l_nightParams.xyz; }\n"
    "float3 ps2l_nightWorld()   { return ps2l_nightParams.xyz; }\n"
    "float3 ps2l_nightObj()     { return ps2l_nightParams.xyz; }\n"
    "float3 ps2l_nightFoliage() { return ps2l_nightParams.xyz; }\n"
    "float3 ps2l_nightWater()   { return ps2l_nightParams.xyz; }\n"
    "float3 ps2l_nightFog3(float3 c) { return lerp(c, float3(0.055, 0.082, 0.149), ps2l_nightParams.w); }\n"
    "float4 ps2l_nightFog4(float4 c) { return float4(lerp(c.rgb, float3(0.055, 0.082, 0.149), ps2l_nightParams.w), c.a); }\n"
    "#endif\n";

static const char* kNightSkyHelper =
    "float4 ps2l_nightSky(float4 orig, float3 wdir)\n"
    "{\n"
    "\tfloat3 d = normalize(wdir);\n"
    "\tfloat elev = saturate(d.y);\n"
    "\tfloat horizFade = saturate(elev * 4.5);\n"
    "\tfloat3 sky = lerp(float3(0.055, 0.082, 0.149), float3(0.005, 0.010, 0.025), saturate(elev * 2.1));\n"
    "\tfloat cloudMask = saturate((dot(orig.rgb, float3(0.299, 0.587, 0.114)) - 0.52) * 2.2) * horizFade;\n"
    "\tsky = lerp(sky, float3(0.052, 0.075, 0.125), cloudMask * 0.40);\n"
    "\tfloat3 sc = d * 155.0;\n"
    "\tfloat3 fl = frac(sc);\n"
    "\tfloat3 p3 = frac((sc - fl) * float3(0.1031, 0.1030, 0.0973));\n"
    "\tfloat h = frac(dot(p3, float3(127.1, 311.7, 74.7)));\n"
    "\tfloat3 f = fl - 0.5;\n"
    "\tfloat star = saturate((h - 0.990) * 160.0) * saturate(1.0 - dot(f, f) * 14.0) * horizFade * (1.0 - cloudMask * 0.75);\n"
    "\tsky += float3(0.72, 0.80, 0.92) * (star * 0.95);\n"
    "\tfloat md = saturate(dot(d, float3(0.46, 0.58, -0.67)));\n"
    "\tfloat m2 = md * md; float m4 = m2 * m2; float m8 = m4 * m4; float m16 = m8 * m8; float m32 = m16 * m16; float m64 = m32 * m32; float m128 = m64 * m64;\n"
    "\tsky += float3(0.20, 0.28, 0.44) * (m128 * 0.14) + float3(0.76, 0.83, 0.95) * saturate((md - 0.99945) * 4500.0);\n"
    "\tsky *= saturate(ps2l_nightParams.z * 3.125);\n"
    "\treturn float4(lerp(orig.rgb, sky, ps2l_nightParams.w), orig.a);\n"
    "}\n";

void PatchGlobalNight(std::string& s, unsigned& count)
{
    if (s.find("ps2l_nightParams") != std::string::npos) return;
    bool hit = false;
    bool isSky = false;

    // 1. SkyDome.fx: 100% procedural 3D world-locked night skybox (midnight navy + stars + moon + moonlit clouds)
    if (s.find("vsSkyDome(") != std::string::npos)
    {
        isSky = true;
        auto addWorldDirField = [&](const char* structName) {
            size_t p = s.find(structName);
            if (p == std::string::npos) return;
            size_t e = s.find("};", p);
            if (e != std::string::npos) { s.insert(e, "\tfloat3 WorldDir : TEXCOORD3;\n"); hit = true; count++; }
        };
        addWorldDirField("struct VS_OUTPUT {");
        addWorldDirField("struct VS_OUTPUTNoClouds {");
        addWorldDirField("struct VS_OUTPUTDualClouds {");
        hit |= ReplaceAll(s, "\treturn Out;", "\tOut.WorldDir = input.Pos.xyz;\n\treturn Out;", count);
        hit |= ReplaceAll(s, "return vec4(lerp(sky.rgb,cloud.rgb,cloud.a), 1);",
                             "return ps2l_nightSky(vec4(lerp(sky.rgb,cloud.rgb,cloud.a), 1), indata.WorldDir);", count);
        hit |= ReplaceAll(s, "return tex2D(samplerClamp, indata.Tex0);",
                             "return ps2l_nightSky(tex2D(samplerClamp, indata.Tex0), indata.WorldDir);", count);
        hit |= ReplaceAll(s, "\treturn sky;",
                             "\treturn ps2l_nightSky(sky, indata.WorldDir);", count);
        hit |= ReplaceAll(s, "return lerp(sky, tmp, tmp.a);",
                             "return ps2l_nightSky(lerp(sky, tmp, tmp.a), indata.WorldDir);", count);
        hit |= ReplaceAll(s, "return vec4(rgb, 1);",
                             "return vec4(rgb * (1.0 - ps2l_nightParams.w), 1);", count);
    }

    // 2. TerrainShader_Hi.fx: replace ZFillLightmap inline ps_1_4 asm with HLSL ps_2_0 + moonlight sun & midnight fog
    if (s.find("Hi_PS_FullDetail(") != std::string::npos)
    {
        size_t tech = s.find("technique Hi_Terrain");
        if (tech != std::string::npos)
        {
            const char* zfFn =
                "vec4 ps2l_PS_ZFillLightmap(Shared_VS2PS_ZFillLightmap indata) : COLOR\n"
                "{\n"
                "\tvec4 r1 = tex2D(sampler0Clamp, indata.Tex0);\n"
                "\treturn vec4(r1.z * vGIColor.rgb * ps2l_nightGI(), saturate(r1.y));\n"
                "}\n\n";
            s.insert(tech, zfFn);
            size_t p0 = s.find("PixelShaderConstantF[0] = (vGIColor);", tech);
            if (p0 != std::string::npos)
            {
                size_t p1 = s.find("};", p0);
                if (p1 != std::string::npos && p1 - p0 < 400)
                {
                    s.replace(p0, (p1 + 2) - p0, "PixelShader = compile ps_2_0 ps2l_PS_ZFillLightmap();");
                    hit = true; count++;
                }
            }
        }
        hit |= ReplaceAll(s, "2*accumlights.w * vSunColor.rgb + accumlights.rgb;",
                             "2*accumlights.w * (vSunColor.rgb * ps2l_nightSun()) + accumlights.rgb;", count);
        hit |= ReplaceAll(s, "2 * accumlights.w * vSunColor + accumlights;",
                             "2 * accumlights.w * vec4(vSunColor.rgb * ps2l_nightSun(), vSunColor.a) + accumlights;", count);
        hit |= ReplaceAll(s, "lerp(FogColor, outColor*2,",
                             "lerp(ps2l_nightFog3(FogColor.rgb), outColor*2,", count);
        hit |= ReplaceAll(s, "saturate(lightmap.z * vGIColor*2) * 0.5;",
                             "saturate(lightmap.z * vec4(vGIColor.rgb * ps2l_nightGI(), vGIColor.a)*2) * 0.5;", count);
    }

    // 3. TerrainShader_Shared.fx: low-detail distant terrain & underwater fog
    if (s.find("Shared_PS_LowDetail(") != std::string::npos)
    {
        hit |= ReplaceAll(s, "2 * accumlights.w * vSunColor + accumlights;",
                             "2 * accumlights.w * vec4(vSunColor.rgb * ps2l_nightSun(), vSunColor.a) + accumlights;", count);
        hit |= ReplaceAll(s, "return lerp(outColor*4, terrainWaterColor, indata.BlendValueAndWater.w);",
                             "return lerp(outColor*4, ps2l_nightFog4(terrainWaterColor), indata.BlendValueAndWater.w);", count);
        hit |= ReplaceAll(s, "return vec4(lerp(outColor*2, terrainWaterColor, indata.BlendValueAndWater.w),1);",
                             "return vec4(lerp(outColor*2, ps2l_nightFog3(terrainWaterColor.rgb), indata.BlendValueAndWater.w),1);", count);
        hit |= ReplaceAll(s, "lerp(FogColor, terrainWaterColor, indata.WaterAndFog.y);",
                             "lerp(ps2l_nightFog4(FogColor), ps2l_nightFog4(terrainWaterColor), indata.WaterAndFog.y);", count);
    }

    // 4. RaShaderSTM.fx: static meshes / buildings (base pass only; _POINTLIGHT_ returns earlier at line 468!)
    if (s.find("psStaticMesh(") != std::string::npos)
    {
        hit |= ReplaceAll(s, "#endif //if _POINTLIGHT_",
                             "\tFinalColor.rgb *= ps2l_nightWorld();\n#endif //if _POINTLIGHT_", count);
    }

    // 5. RaShaderBM.fx: vehicles, weapons, props (base pass only; BEFORE sculpted emissive glass lenses!)
    if (s.find("outColor.a *= attenuation;") != std::string::npos && s.find("_HASSTATICGLOSS_") != std::string::npos)
    {
        hit |= ReplaceAll(s, "\toutColor.a *= attenuation;",
                             "\toutColor.a *= attenuation;\n#else\n\toutColor.rgb *= ps2l_nightObj();", count);
    }

    // 6. RaShaderSM.fx: soldiers / skinned meshes (base pass only; _POINTLIGHT_ untouched!)
    if (s.find("outColor.a = diffuseTex.a*Transparency.a;") != std::string::npos)
    {
        hit |= ReplaceAll(s, "outColor.a = diffuseTex.a*Transparency.a;",
                             "#if !_POINTLIGHT_\n\toutColor.rgb *= ps2l_nightObj();\n#endif\n\toutColor.a = diffuseTex.a*Transparency.a;", count);
    }

    // 7. RaShaderRoad.fx & RaShaderRoadDetail.fx: road sunlight -> moonlight (accumlights point lights untouched!)
    if (s.find("float4(TerrainSunColor,1)") != std::string::npos)
    {
        hit |= ReplaceAll(s, "float4(TerrainSunColor,1)",
                             "float4(TerrainSunColor * ps2l_nightSun(), 1)", count);
    }

    // 8. RaShaderLeaf.fx: trees/bushes (force HLSL basicPixelShader over NVIDIA/unshadowed ps_1_3 asm; base pass only!)
    if (s.find("vec4 outCol = diffuseMap * vertexColor * 2;") != std::string::npos)
    {
        hit |= ReplaceAll(s, "#if !NVIDIA", "#if 1", count);
        hit |= ReplaceAll(s, "#if 0", "#if 1", count);
        hit |= ReplaceAll(s, "\treturn outCol;",
                             "#ifndef _POINTLIGHT_\n\toutCol.rgb *= ps2l_nightFoliage();\n#endif\n\treturn outCol;", count);
    }

    // 9. RaShaderTrunkOG.fx & RaShaderTrunkSTMDetail.fx: tree trunks
    if (s.find("float3 color = diffuseMap.rgb * VsOut.Color.rgb;") != std::string::npos)
    {
        hit |= ReplaceAll(s, "float3 color = diffuseMap.rgb * VsOut.Color.rgb;",
                             "float3 color = diffuseMap.rgb * VsOut.Color.rgb * ps2l_nightFoliage();", count);
    }
    if (s.find("return vec4(vertexColor.rgb * diffuseMap * 4, VsOut.Color.a * 2);") != std::string::npos)
    {
        hit |= ReplaceAll(s, "return vec4(vertexColor.rgb * diffuseMap * 4, VsOut.Color.a * 2);",
                             "return vec4(vertexColor.rgb * diffuseMap.rgb * 4 * ps2l_nightFoliage(), VsOut.Color.a * 2);", count);
    }

    // 10. Undergrowth.fx: grass/shrubs (sun + GI -> moonlight, dynamic pointColor untouched!)
    if (s.find("terrainLightMap.y * vSunColor * terrainShadow + pointColor") != std::string::npos)
    {
        hit |= ReplaceAll(s, "(terrainLightMap.y * vSunColor * terrainShadow + pointColor) * 2 + (terrainLightMap.z * vGIColor);",
                             "(terrainLightMap.y * (vSunColor.rgb * ps2l_nightSun()) * terrainShadow.rgb + pointColor) * 2 + (terrainLightMap.z * (vGIColor.rgb * ps2l_nightGI()));", count);
        hit |= ReplaceAll(s, "float3 light = indata.SunLight * terrainShadow;",
                             "float3 light = (indata.SunLight * ps2l_nightSun()) * terrainShadow.rgb;", count);
        hit |= ReplaceAll(s, "color = base * indata.TerrainColor * 2;",
                             "color = base.rgb * indata.TerrainColor * 2 * ps2l_nightFoliage();", count);
    }

    // 11. RaShaderWaterBase.fx: ocean/rivers/lakes
    if (s.find("COLOR_ENVMAP_RATIO + lerpMod") != std::string::npos)
    {
        hit |= ReplaceAll(s, "\treturn finalColor;",
                             "\tfinalColor.rgb *= ps2l_nightWater();\n\treturn finalColor;", count);
    }

    if (hit)
    {
        std::string hdr = kNightHelper;
        if (isSky) hdr += kNightSkyHelper;
        s.insert(0, hdr);
    }
}

std::string PatchText(const std::string& src, int tier, unsigned& count)
{
    std::string s = src;
    PatchParticles(s, count);
    PatchWrapBounce(s, count);
    PatchGlobalNight(s, count);
    size_t pos = 0;
    static const std::regex one("^1(\\.0*)?f?$");
    for (;;)
    {
        size_t p = s.find('1', pos);
        if (p == std::string::npos) break;
        pos = p + 1;
        if (p > 0 && IdentChar(s[p - 1])) continue;
        size_t e = p + 1;
        while (e < s.size() && (s[e] == '0' || s[e] == '.' || s[e] == 'f')) e++;
        if (!std::regex_match(s.substr(p, e - p), one)) continue;
        size_t b = p;                                  // operator before the 1: must not bind tighter
        while (b > 0 && (s[b - 1] == ' ' || s[b - 1] == '\t')) b--;
        if (b > 0 && (s[b - 1] == '*' || s[b - 1] == '/' || s[b - 1] == '.')) continue;
        size_t m = SkipWs(s, e);
        if (m >= s.size() || s[m] != '-') continue;
        size_t ts = SkipWs(s, m + 1);
        size_t te = ParseProduct(s, ts);
        if (te == std::string::npos || te <= ts) continue;
        std::string t = s.substr(ts, te - ts);
        std::string q;
        if (t.compare(0, 8, "saturate") == 0)
        {
            size_t o = SkipWs(t, 8);
            if (o >= t.size() || t[o] != '(' || MatchParen(t, o) != t.size() - 1) continue;   // saturate(q) only
            q = t.substr(o + 1, t.size() - o - 2);
        }
        else if (t[0] == '(' && MatchParen(t, 0) == t.size() - 1) q = t.substr(1, t.size() - 2);
        else q = t;
        if (!IsAttExpr(q)) continue;
        std::string rep = "ps2l_att(" + ToSquared(q) + ")";
        s.replace(p, te - p, rep);
        pos = p + rep.size();
        count++;
    }
    if (tier >= 1)
    {
        // Promote HLSL `compile ps_1_x` (and `ps_2_0 -> ps_2_b` on tier 2) and `compile vs_1_1 -> vs_2_0` (needed for c248..c251!)
        static const std::regex ps1("(\\bcompile\\s+)ps_1_[1-4]\\b");
        s = std::regex_replace(s, ps1, tier >= 2 ? "$1ps_2_b" : "$1ps_2_0");
        static const std::regex vs1("(\\bcompile\\s+)vs_1_1\\b");
        s = std::regex_replace(s, vs1, "$1vs_2_0");
        if (tier >= 2)
        {
            static const std::regex ps2("(\\bcompile\\s+)ps_2_0\\b");
            s = std::regex_replace(s, ps2, "$1ps_2_b");
        }
    }
    return s;
}

// ---------------------------------------------------------------- include wrapper
struct PatchInclude : XInclude
{
    XInclude* inner = nullptr;
    int tier = 0;
    unsigned count = 0;
    std::string names;
    std::map<const void*, const void*> owned;    // our buffer -> the game's buffer

    HRESULT __stdcall Open(int type, LPCSTR name, LPCVOID parent, LPCVOID* data, UINT* bytes) override
    {
        HRESULT hr = inner->Open(type, name, parent, data, bytes);
        if (FAILED(hr) || !*data) return hr;
        if (names.size() < 200) { if (!names.empty()) names += ","; names += name ? name : "?"; }
        std::string src((const char*)*data, *bytes);
        unsigned before = count;
        std::string p = PatchText(src, tier, count);
        if (p == src) return hr;
        (void)before;
        char* buf = (char*)malloc(p.size() + 1);
        memcpy(buf, p.data(), p.size()); buf[p.size()] = 0;
        owned[buf] = *data;
        *data = buf; *bytes = (UINT)p.size();
        return hr;
    }
    HRESULT __stdcall Close(LPCVOID data) override
    {
        auto it = owned.find(data);
        if (it == owned.end()) return inner->Close(data);
        HRESULT hr = inner->Close(it->second);
        free((void*)data);
        owned.erase(it);
        return hr;
    }
};

bool IsBinaryEffect(LPCVOID src, UINT len)
{
    return len >= 4 && *(const DWORD*)src == 0xFEFF0901;
}

std::string FirstLine(const std::string& s)
{
    size_t e = s.find_first_of("\r\n");
    std::string l = s.substr(0, e == std::string::npos ? 80 : (e < 80 ? e : 80));
    return l;
}

std::string ErrText(XBuffer* b)
{
    if (!b) return std::string();
    std::string t((const char*)b->GetBufferPointer(), b->GetBufferSize());
    if (t.size() > 300) t.resize(300);
    for (auto& c : t) if (c == '\n' || c == '\r') c = ' ';
    return t;
}

struct Variant
{
    std::string text;
    std::vector<XMacro> macros;
    std::vector<std::string> macroStore;
    PatchInclude* inc = nullptr;    // kept alive: an effect compiler may read includes after creation
    unsigned count = 0;
};

// Builds the source/macros/include for a tier (0 = patched, 1 = ps_1_x->ps_2_0, 2 = ps_1_x/ps_2_0->ps_2_b)
Variant* MakeVariant(LPCVOID src, UINT len, const XMacro* macros, XInclude* inc, int tier)
{
    Variant* v = new Variant();
    std::string s((const char*)src, len);
    size_t bom = (s.size() >= 3 && (unsigned char)s[0] == 0xEF && (unsigned char)s[1] == 0xBB && (unsigned char)s[2] == 0xBF) ? 3 : 0;
    std::string body = PatchText(s.substr(bom), tier, v->count);
    v->text = s.substr(0, bom) + kHelper + body;
    if (macros)
    {
        static const std::regex ps1("^ps_1_[1-4]$");
        for (const XMacro* m = macros; m->Name; m++) v->macroStore.push_back(m->Definition ? m->Definition : "");
        size_t i = 0;
        for (const XMacro* m = macros; m->Name; m++, i++)
        {
            if (tier >= 1 && v->macroStore[i] == "vs_1_1") v->macroStore[i] = "vs_2_0";
            if (tier == 1 && std::regex_match(v->macroStore[i], ps1)) v->macroStore[i] = "ps_2_0";
            else if (tier >= 2 && (std::regex_match(v->macroStore[i], ps1) || v->macroStore[i] == "ps_2_0")) v->macroStore[i] = "ps_2_b";
            v->macros.push_back({ m->Name, m->Definition ? v->macroStore[i].c_str() : nullptr });
        }
        v->macros.push_back({ nullptr, nullptr });
    }
    if (inc)
    {
        v->inc = new PatchInclude();
        v->inc->inner = inc;
        v->inc->tier = tier;
    }
    return v;
}

void LogResult(int tier, const Variant* v, const std::string& first, const std::string& err)
{
    int statIdx = (tier <= 0) ? 0 : ((tier <= 2) ? 1 : 2);
    g_stat[statIdx]++;
    unsigned n = v ? v->count + (v->inc ? v->inc->count : 0) : 0;
    const char* what[] = { "patched", "patched (ps_1_x promoted to ps_2_0)", "patched (promoted to ps_2_b)", "ORIGINAL (patch did not compile)" };
    Log("fx %s: %u falloff(s) [%s] includes=%s%s%s", what[tier < 4 ? tier : 3], n, first.c_str(),
        v && v->inc ? v->inc->names.c_str() : "-", err.empty() ? "" : " err: ", err.c_str());
}

// ---------------------------------------------------------------- hooks
int g_calls;
void LogCall(const char* kind, LPCVOID src, UINT len, XInclude* inc, const XMacro* macros)
{
    if (g_calls++ >= 400 || !src) return;
    bool bin = IsBinaryEffect(src, len);
    std::string mac;
    for (const XMacro* m = macros; m && m->Name && mac.size() < 120; m++) { mac += m->Name; mac += " "; }
    Log("fx call %s len=%u %s inc=%p macros=[%s] first=[%s]", kind, len, bin ? "binary" : "source", inc, mac.c_str(),
        bin ? "" : FirstLine(std::string((const char*)src, len)).c_str());
}

HRESULT DoCreateEffect(int ver, IDirect3DDevice9* dev, LPCVOID src, UINT len, const XMacro* macros, XInclude* inc, DWORD flags,
                              void* pool, IUnknown** eff, XBuffer** errs)
{
    if (dev) EnsureDeviceHooked(dev);
    // LogCall("effect", src, len, inc, macros);
    if (!g_mode || !src || IsBinaryEffect(src, len))
        return g_ce[ver](dev, src, len, macros, inc, flags, pool, eff, errs);
    std::string first = FirstLine(std::string((const char*)src, len));
    std::string lastErr;
    for (int tier = 0; tier < 3; tier++)
    {
        Variant* v = MakeVariant(src, len, macros, inc, tier);
        XBuffer* e = nullptr;
        HRESULT hr = g_ce[ver](dev, v->text.data(), (UINT)v->text.size(), macros ? v->macros.data() : nullptr,
                                        v->inc, flags, pool, eff, &e);
        unsigned n = v->count + (v->inc ? v->inc->count : 0);
        if (SUCCEEDED(hr))
        {
            if (n) LogResult(tier, v, first, std::string()); else g_unchanged++;
            if (errs) *errs = e; else if (e) e->Release();
            return hr;
        }
        lastErr = ErrText(e);
        if (e) e->Release();
        if (!n) break;     // nothing of ours in it: the original fails the same way
    }
    HRESULT hr = g_ce[ver](dev, src, len, macros, inc, flags, pool, eff, errs);
    if (SUCCEEDED(hr)) LogResult(3, nullptr, first, lastErr);
    else g_origFailed++;   // original also fails (e.g. RaShaderSM's intentional FOOBAR on ps_1_3+ATI)
    return hr;
}

HRESULT DoCreateEffectCompiler(int ver, LPCSTR src, UINT len, const XMacro* macros, XInclude* inc, DWORD flags, IUnknown** comp, XBuffer** errs)
{
    // LogCall("compiler", src, len, inc, macros);
    if (!g_mode || !src || IsBinaryEffect(src, len))
        return g_cec[ver](src, len, macros, inc, flags, comp, errs);
    std::string first = FirstLine(std::string(src, len));
    std::string lastErr;
    for (int tier = 0; tier < 3; tier++)
    {
        Variant* v = MakeVariant(src, len, macros, inc, tier);
        const XMacro* mac = macros ? v->macros.data() : nullptr;
        // the compiler only parses here; shaders compile later in CompileEffect. Trial-compile the
        // whole effect now so a failing tier falls back instead of breaking the game's shader.
        if (g_dev)
        {
            IUnknown* trial = nullptr; XBuffer* e = nullptr;
            HRESULT th = g_ce[ver](g_dev, v->text.data(), (UINT)v->text.size(), mac, v->inc, flags, nullptr, &trial, &e);
            if (trial) trial->Release();
            if (FAILED(th))
            {
                lastErr = ErrText(e);
                if (e) e->Release();
                if (!(v->count + (v->inc ? v->inc->count : 0))) break;
                continue;
            }
            if (e) e->Release();
        }
        unsigned before = v->inc ? v->inc->count : 0;
        if (v->inc) v->inc->count = 0;    // recount on the real parse
        HRESULT hr = g_cec[ver](v->text.data(), (UINT)v->text.size(), mac, v->inc, flags, comp, errs);
        if (v->inc && !v->inc->count) v->inc->count = before;
        if (SUCCEEDED(hr))
        {
            if (v->count + (v->inc ? v->inc->count : 0)) LogResult(tier, v, first, std::string()); else g_unchanged++;
            return hr;
        }
        if (errs && *errs) { lastErr = ErrText(*errs); (*errs)->Release(); *errs = nullptr; }
    }
    HRESULT hr = g_cec[ver](src, len, macros, inc, flags, comp, errs);
    if (SUCCEEDED(hr)) LogResult(3, nullptr, first, lastErr);
    else g_origFailed++;   // original also fails (intentional engine skip)
    return hr;
}

// "...\mods\<mod>\cache\..." or "...\mods\<mod>\cache" -> "...\mods\<mod>\cache_ps2light_v1\..."
// (only the shader cache folder of a mod; nothing else is redirected)
int g_redirLogged;
bool RedirectCache(const char* path, std::string& out)
{
    if (!path || !g_mode) return false;
    static const std::regex re("([\\\\/]mods[\\\\/][^\\\\/]+[\\\\/])cache(?=[\\\\/]|$)", std::regex::icase);
    std::string p(path);
    if (!std::regex_search(p, re)) return false;
    out = std::regex_replace(p, re, std::string("$1") + kCacheDir, std::regex_constants::format_first_only);
    if (g_redirLogged++ < 4) Log("shader cache redirected: %s", out.c_str());
    return true;
}
bool RedirectCacheW(const wchar_t* path, std::wstring& out)
{
    if (!path || !g_mode) return false;
    static const std::wregex re(L"([\\\\/]mods[\\\\/][^\\\\/]+[\\\\/])cache(?=[\\\\/]|$)", std::regex::icase);
    std::wstring p(path);
    if (!std::regex_search(p, re)) return false;
    std::wstring dir(kCacheDir, kCacheDir + strlen(kCacheDir));
    out = std::regex_replace(p, re, L"$1" + dir, std::regex_constants::format_first_only);
    if (g_redirLogged++ < 4) Log("shader cache redirected: %ls", out.c_str());
    return true;
}

FILE* __cdecl H_fopen(const char* path, const char* mode)
{
    std::string r;
    return g_origFopen(RedirectCache(path, r) ? r.c_str() : path, mode);
}

BOOL WINAPI H_CreateDirectoryA(LPCSTR path, LPSECURITY_ATTRIBUTES sa)
{
    std::string r;
    return g_origCreateDirectoryA(RedirectCache(path, r) ? r.c_str() : path, sa);
}

// kernel32 file calls (BF2.exe's file manager and the CRT under fopen)
decltype(&CreateFileA) g_CreateFileA;   decltype(&CreateFileW) g_CreateFileW;
decltype(&CreateDirectoryW) g_CreateDirectoryW;
decltype(&GetFileAttributesA) g_GetFileAttributesA; decltype(&GetFileAttributesW) g_GetFileAttributesW;
decltype(&FindFirstFileA) g_FindFirstFileA; decltype(&FindFirstFileW) g_FindFirstFileW;

HANDLE WINAPI H_CreateFileA(LPCSTR p, DWORD a, DWORD s, LPSECURITY_ATTRIBUTES sa, DWORD c, DWORD f, HANDLE t)
{ std::string r; return g_CreateFileA(RedirectCache(p, r) ? r.c_str() : p, a, s, sa, c, f, t); }
HANDLE WINAPI H_CreateFileW(LPCWSTR p, DWORD a, DWORD s, LPSECURITY_ATTRIBUTES sa, DWORD c, DWORD f, HANDLE t)
{ std::wstring r; return g_CreateFileW(RedirectCacheW(p, r) ? r.c_str() : p, a, s, sa, c, f, t); }
BOOL WINAPI H_CreateDirectoryW(LPCWSTR p, LPSECURITY_ATTRIBUTES sa)
{ std::wstring r; return g_CreateDirectoryW(RedirectCacheW(p, r) ? r.c_str() : p, sa); }
DWORD WINAPI H_GetFileAttributesA(LPCSTR p)
{ std::string r; return g_GetFileAttributesA(RedirectCache(p, r) ? r.c_str() : p); }
DWORD WINAPI H_GetFileAttributesW(LPCWSTR p)
{ std::wstring r; return g_GetFileAttributesW(RedirectCacheW(p, r) ? r.c_str() : p); }
HANDLE WINAPI H_FindFirstFileA(LPCSTR p, LPWIN32_FIND_DATAA d)
{ std::string r; return g_FindFirstFileA(RedirectCache(p, r) ? r.c_str() : p, d); }
HANDLE WINAPI H_FindFirstFileW(LPCWSTR p, LPWIN32_FIND_DATAW d)
{ std::wstring r; return g_FindFirstFileW(RedirectCacheW(p, r) ? r.c_str() : p, d); }

// ---------------------------------------------------------------- import table patching
void* PatchIAT(HMODULE mod, const char* dll, const char* func, void* hook)
{
    auto base = (BYTE*)mod;
    auto nt = (IMAGE_NT_HEADERS*)(base + ((IMAGE_DOS_HEADER*)mod)->e_lfanew);
    auto& dir = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
    if (!dir.VirtualAddress) return nullptr;
    for (auto imp = (IMAGE_IMPORT_DESCRIPTOR*)(base + dir.VirtualAddress); imp->Name; imp++)
    {
        if (_stricmp((const char*)(base + imp->Name), dll) != 0 || !imp->OriginalFirstThunk) continue;
        auto oft = (IMAGE_THUNK_DATA*)(base + imp->OriginalFirstThunk);
        auto ft = (IMAGE_THUNK_DATA*)(base + imp->FirstThunk);
        for (; oft->u1.AddressOfData; oft++, ft++)
        {
            if (IMAGE_SNAP_BY_ORDINAL(oft->u1.Ordinal)) continue;
            auto ibn = (IMAGE_IMPORT_BY_NAME*)(base + oft->u1.AddressOfData);
            if (strcmp((const char*)ibn->Name, func) != 0) continue;
            void* old = (void*)ft->u1.Function;
            if (old == hook) return nullptr;
            DWORD pr;
            VirtualProtect(&ft->u1.Function, sizeof(void*), PAGE_READWRITE, &pr);
            ft->u1.Function = (ULONG_PTR)hook;
            VirtualProtect(&ft->u1.Function, sizeof(void*), pr, &pr);
            return old;
        }
    }
    return nullptr;
}

template<class T> void Hook(HMODULE m, const char* dll, const char* fn, T hook, T& orig)
{
    void* o = PatchIAT(m, dll, fn, (void*)hook);
    if (o && !orig) orig = (T)o;
}

// Export table patch: every later GetProcAddress (and every later import binding) gets the hook.
// Returns the original function, or nullptr if the export is missing or already hooked.
void* PatchEAT(HMODULE mod, const char* func, void* hook)
{
    auto base = (BYTE*)mod;
    auto nt = (IMAGE_NT_HEADERS*)(base + ((IMAGE_DOS_HEADER*)mod)->e_lfanew);
    auto& dir = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_EXPORT];
    if (!dir.VirtualAddress) return nullptr;
    auto exp = (IMAGE_EXPORT_DIRECTORY*)(base + dir.VirtualAddress);
    auto names = (DWORD*)(base + exp->AddressOfNames);
    auto ords = (WORD*)(base + exp->AddressOfNameOrdinals);
    auto funcs = (DWORD*)(base + exp->AddressOfFunctions);
    for (DWORD i = 0; i < exp->NumberOfNames; i++)
    {
        if (strcmp((const char*)(base + names[i]), func) != 0) continue;
        DWORD* slot = &funcs[ords[i]];
        void* old = base + *slot;
        if (old == hook) return nullptr;
        DWORD pr;
        VirtualProtect(slot, sizeof(DWORD), PAGE_READWRITE, &pr);
        *slot = (DWORD)((BYTE*)hook - base);          // 32-bit process: the RVA wraps around
        VirtualProtect(slot, sizeof(DWORD), pr, &pr);
        return old;
    }
    return nullptr;
}

HRESULT WINAPI H_CreateEffect24(IDirect3DDevice9* d, LPCVOID s, UINT l, const XMacro* m, XInclude* i, DWORD f, void* p, IUnknown** e, XBuffer** r)
{ return DoCreateEffect(0, d, s, l, m, i, f, p, e, r); }
HRESULT WINAPI H_CreateEffect25(IDirect3DDevice9* d, LPCVOID s, UINT l, const XMacro* m, XInclude* i, DWORD f, void* p, IUnknown** e, XBuffer** r)
{ return DoCreateEffect(1, d, s, l, m, i, f, p, e, r); }
HRESULT WINAPI H_CreateEffectCompiler24(LPCSTR s, UINT l, const XMacro* m, XInclude* i, DWORD f, IUnknown** c, XBuffer** r)
{ return DoCreateEffectCompiler(0, s, l, m, i, f, c, r); }
HRESULT WINAPI H_CreateEffectCompiler25(LPCSTR s, UINT l, const XMacro* m, XInclude* i, DWORD f, IUnknown** c, XBuffer** r)
{ return DoCreateEffectCompiler(1, s, l, m, i, f, c, r); }
CreateEffect_t kHookCE[2] = { H_CreateEffect24, H_CreateEffect25 };
CreateEffectCompiler_t kHookCEC[2] = { H_CreateEffectCompiler24, H_CreateEffectCompiler25 };
void HookCacheFileCalls()
{
    static bool fileDone;
    if (fileDone) return;
    HMODULE fileMods[] = { GetModuleHandleA(nullptr), GetModuleHandleA("MSVCR71.dll") };
    for (HMODULE m : fileMods)
    {
        if (!m) continue;
        Hook(m, "KERNEL32.dll", "CreateFileA", (decltype(g_CreateFileA))H_CreateFileA, g_CreateFileA);
        Hook(m, "KERNEL32.dll", "CreateFileW", (decltype(g_CreateFileW))H_CreateFileW, g_CreateFileW);
        Hook(m, "KERNEL32.dll", "CreateDirectoryA", (CreateDirectoryA_t)H_CreateDirectoryA, g_origCreateDirectoryA);
        Hook(m, "KERNEL32.dll", "CreateDirectoryW", (decltype(g_CreateDirectoryW))H_CreateDirectoryW, g_CreateDirectoryW);
        Hook(m, "KERNEL32.dll", "GetFileAttributesA", (decltype(g_GetFileAttributesA))H_GetFileAttributesA, g_GetFileAttributesA);
        Hook(m, "KERNEL32.dll", "GetFileAttributesW", (decltype(g_GetFileAttributesW))H_GetFileAttributesW, g_GetFileAttributesW);
        Hook(m, "KERNEL32.dll", "FindFirstFileA", (decltype(g_FindFirstFileA))H_FindFirstFileA, g_FindFirstFileA);
        Hook(m, "KERNEL32.dll", "FindFirstFileW", (decltype(g_FindFirstFileW))H_FindFirstFileW, g_FindFirstFileW);
        Hook(m, "MSVCR71.dll", "fopen", (fopen_t)H_fopen, g_origFopen);
    }
    fileDone = true;
    Log("fx patch: shader cache file calls redirected to %s (CreateFileW=%p CreateFileA=%p)", kCacheDir, g_CreateFileW, g_CreateFileA);
}
// Fix 2005 DICE engine vehicle-light lifecycle in BF2.exe & BF2-VR.exe:
// Hook PlayerControlObject::handleMessage directly in its single vtable slot (0x008E81F8 -> 0x005A7570,
// verified byte-identical in both BF2.exe and BF2-VR.exe) so EVERY enter (msg 4) and exit/destroy (msg 5)
// — player, bot, or network — toggles:
//   1) All child LightSources (vtable 0x009096E8) via LightSource::handleMessage (0x0067D500)
//   2) Sculpted 3D headlight & brake-light glass shells (nf_lamps_<veh>, tagged by local x=0.0001)
//      via the child's REAL 4x4 local transform pointer [child+0xCC] (translation at floats [12..14]),
//      followed by BF2's exact dirty-transform/bounds helpers (0x0071D410 & 0x0071ADF0).
typedef void(__thiscall* PcoHandleMsg_t)(void* obj, int msg, void* sender, int arg);
typedef void(__thiscall* ObjVoidFn_t)(void* obj);
typedef void(__thiscall* ProjUpdate_t)(void* proj, int a1, int a2);
typedef const float* (__thiscall* ObjGetPos_t)(void* obj);
PcoHandleMsg_t g_origPcoHandleMsg = nullptr;
PcoHandleMsg_t g_origLightHandleMsg = nullptr;
ProjUpdate_t g_origProjUpdate = nullptr;
int g_pcoLightLogs = 0;

struct ActiveTracer
{
    void* proj;
    float spawn[3];
    float cur[3];
    float kind; // 2.0=US, 3.0=MEC, 4.0=25mm/tank
    DWORD lastMs;
};
ActiveTracer g_tracers[128] = {};
int g_tracerLogCount = 0;

struct ActiveVehicle
{
    void* pco;
    uintptr_t expectedVtbl;
    int vehKind; // 0 = ground vehicle, 1 = helicopter (searchlight + nav LEDs), 2 = jet (nav LEDs only)
    float bumperY;
    float bumperZ;
    float range;
    float color[3];
    // Physical 3D headlight & brake-light (or aircraft wingtip/tail nav LED) layout in vehicle local space
    float hx, hy, hz, hr;
    float tx, ty, tz, tw, th;
};
std::vector<ActiveVehicle> g_activeVehicles;
CRITICAL_SECTION g_vehLock;
bool g_vehLockInit = false;

static void EnsureVehLock()
{
    if (!g_vehLockInit) { InitializeCriticalSection(&g_vehLock); g_vehLockInit = true; }
}

static void RegisterVehiclePco(void* pco, uintptr_t vtbl, float maxChildZ, float minChildZ, int directChildren)
{
    EnsureVehLock();
    EnterCriticalSection(&g_vehLock);
    for (auto& v : g_activeVehicles)
    {
        if (v.pco == pco) { v.expectedVtbl = vtbl; LeaveCriticalSection(&g_vehLock); return; }
    }
    if (g_activeVehicles.size() >= 32) g_activeVehicles.erase(g_activeVehicles.begin());
    ActiveVehicle av = {};
    av.pco = pco;
    av.expectedVtbl = vtbl;
    // Disjoint aircraft detection verified from Objects_server.zip:
    //   Helicopters (AH-1Z, Havoc, Z-10, UH-60, Mi-17, Z-8): tail rotor minZ = -8.30 .. -12.64
    //   Jets (F-18, F-15, F-35B, MiG-29, Su-34, J-10, Su-30): maxZ = 6.03 .. 9.41, minZ = -5.40 .. -8.50
    //   Land vehicles (all tanks, APCs, jeeps, AA): minZ = -1.88 .. -5.00, maxZ <= 5.00
    if (minChildZ < -7.5f && maxChildZ < 5.7f)
    {   // Helicopter: tactical downward searchlight + port red / starboard green / tail anti-collision nav LEDs
        av.vehKind = 1;
        av.hx = 2.65f; av.hy = -0.15f; av.hz = 0.25f; av.hr = 0.16f;
        av.tx = 0.0f;  av.ty = 1.05f;  av.tz = minChildZ * 0.90f; av.tw = 0.30f; av.th = 0.30f;
        av.bumperY = -1.15f; av.bumperZ = 2.60f; av.range = 165.0f;
        av.color[0] = 0.96f; av.color[1] = 0.98f; av.color[2] = 1.00f;
        g_activeVehicles.push_back(av);
        LeaveCriticalSection(&g_vehLock);
        return;
    }
    if (maxChildZ > 5.7f && minChildZ < -5.2f)
    {   // Fighter jet: crisp aviation wingtip nav LEDs + tail strobe only (no car headlamps!)
        av.vehKind = 2;
        av.hx = 4.60f; av.hy = -0.10f; av.hz = -1.20f; av.hr = 0.18f;
        av.tx = 0.0f;  av.ty = 1.60f;  av.tz = minChildZ * 0.90f; av.tw = 0.34f; av.th = 0.34f;
        av.range = 0.0f;
        g_activeVehicles.push_back(av);
        LeaveCriticalSection(&g_vehLock);
        return;
    }
    av.vehKind = 0;
    // Exact per-vehicle ground-relative (minY-calibrated!) 3D headlight, brake-light, and projector mounts
    // verified directly from Objects_client.zip .bundledMesh bounds & Objects_server.zip PCO maxZ:
    if (maxChildZ >= 1.60f && maxChildZ < 1.90f)
    {   // JEEP_FAAV (maxZ=1.74, minY=-1.04, bodyZ=[-2.16, 1.80])
        av.hx = 0.62f; av.hy = 0.08f; av.hz = 1.84f; av.hr = 0.105f;
        av.tx = 0.68f; av.ty = 0.12f; av.tz = -2.20f; av.tw = 0.16f; av.th = 0.075f;
        av.bumperY = 0.30f; av.bumperZ = 1.95f; av.range = 76.0f;
    }
    else if (maxChildZ >= 1.90f && maxChildZ < 2.18f)
    {   // JEP_Paratrooper / JEP_MEC_Paratrooper (maxZ=2.04..2.07, minY=-0.83, bodyZ=[-2.49, 2.02])
        av.hx = 0.68f; av.hy = 0.22f; av.hz = 2.06f; av.hr = 0.110f;
        av.tx = 0.76f; av.ty = 0.28f; av.tz = -2.53f; av.tw = 0.17f; av.th = 0.080f;
        av.bumperY = 0.48f; av.bumperZ = 2.18f; av.range = 78.0f;
    }
    else if (maxChildZ >= 2.18f && maxChildZ < 2.45f)
    {   // USJEP_HMMWV (maxZ=2.30, minY=-1.00, bodyZ=[-2.46, 2.31])
        av.hx = 0.66f; av.hy = 0.14f; av.hz = 2.34f; av.hr = 0.110f;
        av.tx = 0.84f; av.ty = 0.26f; av.tz = -2.50f; av.tw = 0.17f; av.th = 0.080f;
        av.bumperY = 0.40f; av.bumperZ = 2.44f; av.range = 78.0f;
    }
    else if (maxChildZ >= 2.45f && maxChildZ < 2.65f)
    {   // JEP_Nanjing (maxZ=2.53, minY=-1.60, bodyZ=[-2.53, 2.68])
        av.hx = 0.68f; av.hy = -0.40f; av.hz = 2.72f; av.hr = 0.110f;
        av.tx = 0.72f; av.ty = -0.32f; av.tz = -2.57f; av.tw = 0.17f; av.th = 0.080f;
        av.bumperY = -0.18f; av.bumperZ = 2.82f; av.range = 78.0f;
    }
    else if (maxChildZ >= 2.65f && maxChildZ < 2.92f)
    {   // JEP_VODNIK / USAAV_M6 (maxZ=2.77..2.84, minY=-1.18, bodyZ=[-2.94, 3.04])
        av.hx = 0.78f; av.hy = 0.05f; av.hz = 3.08f; av.hr = 0.115f;
        av.tx = 0.88f; av.ty = 0.15f; av.tz = -2.98f; av.tw = 0.17f; av.th = 0.080f;
        av.bumperY = 0.22f; av.bumperZ = 3.18f; av.range = 80.0f;
    }
    else if (maxChildZ >= 2.92f && maxChildZ < 3.35f)
    {   // RUTNK_T90 (maxZ=3.15, minY=-1.71!, front fenders z=3.36 y=0.02, rear fenders z=-3.56 y=0.11)
        av.hx = 1.15f; av.hy = 0.05f; av.hz = 3.42f; av.hr = 0.125f;
        av.tx = 1.22f; av.ty = 0.16f; av.tz = -3.62f; av.tw = 0.20f; av.th = 0.090f;
        av.bumperY = -0.22f; av.bumperZ = 3.55f; av.range = 92.0f;
    }
    else if (maxChildZ >= 3.35f && maxChildZ < 3.58f)
    {   // TNK_Type98 PLA MBT (maxZ=3.56, minY=-1.66!, front z=3.95 y=0.06, rear z=-4.19 y=0.63)
        av.hx = 1.18f; av.hy = 0.08f; av.hz = 4.00f; av.hr = 0.125f;
        av.tx = 1.28f; av.ty = 0.58f; av.tz = -4.24f; av.tw = 0.20f; av.th = 0.090f;
        av.bumperY = -0.20f; av.bumperZ = 4.12f; av.range = 92.0f;
    }
    else if (maxChildZ >= 3.58f && maxChildZ < 3.80f)
    {   // USTNK_M1A2 Abrams / AAV_Tunguska (maxZ=3.59..3.65, minY=-0.72, bodyZ=[-3.96, 3.96])
        av.hx = 1.18f; av.hy = 0.50f; av.hz = 4.01f; av.hr = 0.125f;
        av.tx = 1.40f; av.ty = 0.72f; av.tz = -4.01f; av.tw = 0.20f; av.th = 0.090f;
        av.bumperY = 0.72f; av.bumperZ = 4.12f; av.range = 92.0f;
    }
    else if (maxChildZ >= 3.80f && maxChildZ < 4.50f)
    {   // USAPC_LAV25 / APC_WZ551 (maxZ=4.00, minY=-0.86, bodyZ=[-3.31, 3.22])
        av.hx = 0.90f; av.hy = 0.48f; av.hz = 3.36f; av.hr = 0.115f;
        av.tx = 0.98f; av.ty = 0.56f; av.tz = -3.40f; av.tw = 0.18f; av.th = 0.080f;
        av.bumperY = 0.62f; av.bumperZ = 3.48f; av.range = 86.0f;
    }
    else if (maxChildZ >= 4.50f && maxChildZ < 5.60f)
    {   // APC_BTR90 (maxZ=5.00, minY=-1.51!, bodyZ=[-3.76, 3.94])
        av.hx = 0.88f; av.hy = 0.10f; av.hz = 4.02f; av.hr = 0.120f;
        av.tx = 1.08f; av.ty = 0.18f; av.tz = -3.82f; av.tw = 0.19f; av.th = 0.085f;
        av.bumperY = -0.05f; av.bumperZ = 4.12f; av.range = 88.0f;
    }
    else if (maxChildZ >= 5.90f && maxChildZ < 6.30f)
    {   // Ported BF2142 EU_TANK (A-8 Tiger, tagZ=6.10)
        av.hx = 1.35f; av.hy = 0.35f; av.hz = 4.10f; av.hr = 0.130f;
        av.tx = 1.35f; av.ty = 0.40f; av.tz = -4.16f; av.tw = 0.20f; av.th = 0.090f;
        av.bumperY = 1.10f; av.bumperZ = 4.22f; av.range = 92.0f;
    }
    else if (maxChildZ >= 6.30f && maxChildZ < 6.70f)
    {   // Ported BF2142 as_tank (Type 32 Nekomata Hovertank, tagZ=6.50)
        av.hx = 1.15f; av.hy = 0.15f; av.hz = 3.40f; av.hr = 0.125f;
        av.tx = 1.20f; av.ty = 0.15f; av.tz = -3.40f; av.tw = 0.20f; av.th = 0.090f;
        av.bumperY = 0.95f; av.bumperZ = 3.52f; av.range = 92.0f;
    }
    else if (maxChildZ >= 6.70f && maxChildZ < 7.10f)
    {   // Ported BF2142 eu_apc (AMV-2 Groundhog, tagZ=6.90)
        av.hx = 1.10f; av.hy = 0.35f; av.hz = 3.55f; av.hr = 0.120f;
        av.tx = 1.15f; av.ty = 0.55f; av.tz = -3.86f; av.tw = 0.19f; av.th = 0.085f;
        av.bumperY = 1.10f; av.bumperZ = 3.68f; av.range = 88.0f;
    }
    else if (maxChildZ >= 7.10f && maxChildZ < 7.50f)
    {   // Ported BF2142 as_apc (BTR-4 Romanov, tagZ=7.30)
        av.hx = 0.95f; av.hy = 0.55f; av.hz = 3.80f; av.hr = 0.120f;
        av.tx = 1.15f; av.ty = 0.35f; av.tz = -4.24f; av.tw = 0.19f; av.th = 0.085f;
        av.bumperY = 1.15f; av.bumperZ = 4.25f; av.range = 88.0f;
    }
    else if (maxChildZ >= 7.50f && maxChildZ < 7.90f)
    {   // Ported BF2142 eu_fav (MK-15 Bandit, tagZ=7.70)
        av.hx = 0.68f; av.hy = 0.18f; av.hz = 2.29f; av.hr = 0.110f;
        av.tx = 0.80f; av.ty = 0.28f; av.tz = -2.08f; av.tw = 0.17f; av.th = 0.080f;
        av.bumperY = 0.85f; av.bumperZ = 2.38f; av.range = 78.0f;
    }
    else if (maxChildZ >= 7.90f && maxChildZ < 8.40f)
    {   // Ported BF2142 as_fav (UAZ-8 Ocelot, tagZ=8.10)
        av.hx = 0.65f; av.hy = 0.22f; av.hz = 1.92f; av.hr = 0.110f;
        av.tx = 0.65f; av.ty = 0.30f; av.tz = -1.74f; av.tw = 0.17f; av.th = 0.080f;
        av.bumperY = 0.85f; av.bumperZ = 2.02f; av.range = 78.0f;
    }
    else
    {   // Generic fallback for any other BF2 vehicle on any map
        bool heavy = (maxChildZ > 3.2f || directChildren >= 18);
        float fz = (maxChildZ > 1.8f && maxChildZ < 6.0f) ? (maxChildZ + 0.08f) : (heavy ? 3.40f : 2.45f);
        av.hx = heavy ? 0.90f : 0.70f; av.hy = heavy ? 0.45f : 0.20f; av.hz = fz; av.hr = 0.13f;
        av.tx = heavy ? 1.05f : 0.85f; av.ty = heavy ? 0.50f : 0.30f; av.tz = -fz; av.tw = 0.19f; av.th = 0.085f;
        av.bumperY = heavy ? 1.18f : 0.95f; av.bumperZ = fz + 0.20f; av.range = heavy ? 88.0f : 78.0f;
    }
    bool heavyCol = (av.range >= 85.0f);
    av.color[0] = 1.00f;
    av.color[1] = heavyCol ? 0.92f : 0.88f;
    av.color[2] = heavyCol ? 0.78f : 0.70f;
    g_activeVehicles.push_back(av);
    LeaveCriticalSection(&g_vehLock);
}

static void UnregisterVehiclePco(void* pco)
{
    if (!g_vehLockInit) return;
    EnterCriticalSection(&g_vehLock);
    g_activeVehicles.erase(
        std::remove_if(g_activeVehicles.begin(), g_activeVehicles.end(), [pco](const ActiveVehicle& v) { return v.pco == pco; }),
        g_activeVehicles.end());
    LeaveCriticalSection(&g_vehLock);
}

static void ToggleLampsOnRootSEH(void* root, int /*msg*/, int& nLamps, float& maxZ, float& minZ, int& directChildren)
{
    __try
    {
        if (!root) return;
        void* child = *(void**)((BYTE*)root + 0x30);
        int safety = 0;
        while (child && ++safety < 256)
        {
            directChildren++;
            uintptr_t cvt = *(uintptr_t*)child;
            if (cvt != 0x009096E8)
            {
                float* m = *(float**)((BYTE*)child + 0xCC);
                if (m)
                {
                    if (fabsf(m[14]) < 16.0f)
                    {
                        if (m[14] > maxZ) maxZ = m[14];
                        if (m[14] < minZ) minZ = m[14];
                    }
                    // Keep any legacy BF2 SimpleObject nf_lamps_* permanently hidden underground at y=-2.5;
                    // physical 3D glass headlamps & brake lights are now rendered natively by PS2Light (zero pop-in!).
                    if (m[12] > 0.00005f && m[12] < 0.00015f && m[14] > -0.001f && m[14] < 0.001f &&
                        (m[13] < -1.5f || (m[13] > -0.05f && m[13] < 0.05f)))
                    {
                        nLamps++;
                    }
                }
            }
            child = *(void**)((BYTE*)child + 0x2C);
        }
    }
    __except (EXCEPTION_EXECUTE_HANDLER) {}
}

static void* FindRootObjectSEH(void* obj)
{
    __try
    {
        void* cur = obj;
        for (int hops = 0; cur && hops < 6; hops++)
        {
            void* par = *(void**)((BYTE*)cur + 0x28);
            if (!par) return cur;
            cur = par;
        }
        return cur;
    }
    __except (EXCEPTION_EXECUTE_HANDLER) { return nullptr; }
}

static uintptr_t ReadVtblSEH(void* obj)
{
    __try { return obj ? *(uintptr_t*)obj : 0; }
    __except (EXCEPTION_EXECUTE_HANDLER) { return 0; }
}

static void OnVehicleLifecycle(void* root, int msg, const char* src)
{
    if (!root) return;
    uintptr_t vt = ReadVtblSEH(root);
    if (!vt) return;
    int nLamps = 0, directChildren = 0;
    float maxZ = 0.0f, minZ = 0.0f;
    ToggleLampsOnRootSEH(root, msg, nLamps, maxZ, minZ, directChildren);
    if (msg == 4 && (nLamps > 0 || directChildren >= 6))
        RegisterVehiclePco(root, vt, maxZ, minZ, directChildren);
    else if (msg == 5)
        UnregisterVehiclePco(root);
    if ((nLamps > 0 || directChildren >= 6) && g_pcoLightLogs < 24)
    {
        g_pcoLightLogs++;
        Log("vehicle light (%s): root=%p vt=%p msg=%d -> %d 3D lamp shell(s), children=%d, Z=[%.2f..%.2f] (active=%u)",
            src, root, (void*)vt, msg, nLamps, directChildren, minZ, maxZ, (unsigned)g_activeVehicles.size());
    }
}

void __fastcall Hook_LightHandleMessage(void* ls, void* /*edx*/, int msg, void* sender, int arg)
{
    if (g_origLightHandleMsg) g_origLightHandleMsg(ls, msg, sender, arg);
    if (msg == 4 || msg == 5)
    {
        void* root = FindRootObjectSEH(ls);
        if (root && root != ls) OnVehicleLifecycle(root, msg, "LS");
    }
}

void __fastcall Hook_PcoHandleMessage(void* pco, void* /*edx*/, int msg, void* sender, int arg)
{
    if (msg == 4 || msg == 5)
    {
        void* root = FindRootObjectSEH(pco);
        // Never let a child passenger/gunner seat's msg=5 turn off the root vehicle's headlights while
        // the driver is still inside! Only allow msg=5 from the root object itself (or from LS hook).
        if (root && (msg == 4 || pco == root)) OnVehicleLifecycle(root, msg, "PCO");
    }
    if (g_origPcoHandleMsg) g_origPcoHandleMsg(pco, msg, sender, arg);
}

static volatile LONG g_localShotCounter = 0;
static float g_lastCamPos[3] = { 0, 0, 0 };
static bool g_hasLastCamPos = false;

static void RecordProjectileSEH(void* proj)
{
    __try
    {
        if (!proj) return;
        BYTE* tpl = *(BYTE**)((BYTE*)proj + 0x164);
        if (!tpl) return;
        float scaler = *(float*)(tpl + 0x254);
        if (!(scaler > 0.1f && scaler < 500.0f)) return;
        // Verified from BF2.exe GenericProjectileTemplate::save() (+0x08 interface offset -> +0x264):
        //   tpl + 0x254 = tracerScaler (float)
        //   tpl + 0x264 = tracerTemplate (MSVC 7.1 std::string: buf/ptr at +0x268, len at +0x278, cap at +0x27C)
        DWORD len = *(DWORD*)(tpl + 0x278);
        if (len < 4 || len > 48) return;
        DWORD cap = *(DWORD*)(tpl + 0x27C);
        const char* s = (cap >= 16) ? *(const char**)(tpl + 0x268) : (const char*)(tpl + 0x268);
        if (!s) return;
        float kind = 2.0f; // US amber-crimson
        for (DWORD i = 0; i + 1 < len; i++)
        {
            if (s[i] == '_' && (s[i + 1] == 'g' || s[i + 1] == 'G')) { kind = 3.0f; break; }
            if ((s[i] == 't' || s[i] == 'T') && i + 3 < len && (s[i + 1] == 'a' || s[i + 1] == 'A') &&
                (s[i + 2] == 'n' || s[i + 2] == 'N') && (s[i + 3] == 'k' || s[i + 3] == 'K')) { kind = 4.0f; break; }
        }
        const float* sp = (const float*)((BYTE*)proj + 0x1C8);
        void** vt = *(void***)proj;
        const float* pp = ((ObjGetPos_t)vt[0x68 / 4])(proj);
        if (!pp) return;
        if (!(fabsf(pp[0]) < 8192.0f && fabsf(pp[1]) < 4096.0f && fabsf(pp[2]) < 8192.0f)) return;
        if (!(fabsf(sp[0]) < 8192.0f && fabsf(sp[1]) < 4096.0f && fabsf(sp[2]) < 8192.0f)) return;

        // Exact BF2.exe GenericProjectile::update (0x00613618..0x0061390E) barrel-converged tracer position:
        //   trWrap = (*(void**)(proj + 0x210))[+4]
        //   realTracerObj = trWrap->vt[0x0C/4](*(DWORD*)0x0091C16C)
        //   trPos = realTracerObj->vt[0x80/4]() + 12 (mat[12..14] = offset +0x30)
        // Because BF2 computes trPos = projPos + barrelOffset * (1 - dist/convergeDist),
        // dividing (trPos - projPos) by (1 - dist/convergeDist) reconstructs the EXACT 3D barrel tip
        // (zero left-offset on LAV-25/BTR-90 cannons AND zero 20-ft gap on Humvee M2HB & infantry rifles!)
        const float* cp = pp;
        float bSpawn[3] = { sp[0], sp[1], sp[2] };
        bool hasBarrel = false;
        void* trNode = *(void**)((BYTE*)proj + 0x210);
        void* trWrap = trNode ? *(void**)((BYTE*)trNode + 4) : nullptr;
        if (trWrap)
        {
            typedef void* (__thiscall* Qi_t)(void*, DWORD);
            void** wvt = *(void***)trWrap;
            DWORD typeId = *(DWORD*)0x0091C16C;
            void* realObj = wvt ? ((Qi_t)wvt[0x0C / 4])(trWrap, typeId) : nullptr;
            if (realObj)
            {
                void** rvt = *(void***)realObj;
                const float* mat = rvt ? ((ObjGetPos_t)rvt[0x80 / 4])(realObj) : nullptr;
                if (mat)
                {
                    const float* tp = mat + 12;
                    if (fabsf(tp[0]) < 8192.0f && fabsf(tp[1]) < 4096.0f && fabsf(tp[2]) < 8192.0f)
                    {
                        cp = tp;
                        float dx = pp[0] - sp[0], dy = pp[1] - sp[1], dz = pp[2] - sp[2];
                        float dist = sqrtf(dx * dx + dy * dy + dz * dz);
                        float conv = *(float*)(tpl + 0x2A8);
                        if (conv > 1.0f && dist < conv * 0.85f)
                        {
                            float t = 1.0f - (dist / conv);
                            if (t > 0.15f)
                            {
                                float ox = (tp[0] - pp[0]) / t;
                                float oy = (tp[1] - pp[1]) / t;
                                float oz = (tp[2] - pp[2]) / t;
                                if (ox * ox + oy * oy + oz * oz < 4.5f * 4.5f)
                                {
                                    bSpawn[0] = sp[0] + ox;
                                    bSpawn[1] = sp[1] + oy;
                                    bSpawn[2] = sp[2] + oz;
                                    hasBarrel = true;
                                }
                            }
                        }
                    }
                }
            }
        }

        DWORD now = GetTickCount();
        EnsureVehLock();
        EnterCriticalSection(&g_vehLock);
        int freeSlot = -1, oldestSlot = 0;
        DWORD oldestAge = 0;
        for (int i = 0; i < 128; i++)
        {
            if (g_tracers[i].proj == proj)
            {
                if (hasBarrel)
                {
                    g_tracers[i].spawn[0] = bSpawn[0]; g_tracers[i].spawn[1] = bSpawn[1]; g_tracers[i].spawn[2] = bSpawn[2];
                }
                g_tracers[i].cur[0] = cp[0]; g_tracers[i].cur[1] = cp[1]; g_tracers[i].cur[2] = cp[2];
                g_tracers[i].lastMs = now;
                LeaveCriticalSection(&g_vehLock);
                return;
            }
            DWORD age = now - g_tracers[i].lastMs;
            if (!g_tracers[i].proj || age > 80) { if (freeSlot < 0) freeSlot = i; }
            else if (age >= oldestAge) { oldestAge = age; oldestSlot = i; }
        }
        int idx = (freeSlot >= 0) ? freeSlot : oldestSlot;
        g_tracers[idx].proj = proj;
        g_tracers[idx].spawn[0] = bSpawn[0]; g_tracers[idx].spawn[1] = bSpawn[1]; g_tracers[idx].spawn[2] = bSpawn[2];
        g_tracers[idx].cur[0] = cp[0];       g_tracers[idx].cur[1] = cp[1];       g_tracers[idx].cur[2] = cp[2];
        g_tracers[idx].kind = kind;
        g_tracers[idx].lastMs = now;
        if (g_hasLastCamPos)
        {
            float ddx = sp[0] - g_lastCamPos[0], ddy = sp[1] - g_lastCamPos[1], ddz = sp[2] - g_lastCamPos[2];
            if (ddx * ddx + ddy * ddy + ddz * ddz < 1.55f * 1.55f)
                InterlockedIncrement(&g_localShotCounter);
        }
        static int s_infLog = 0;
        if ((kind < 3.5f && s_infLog < 4) || g_tracerLogCount < 4)
        {
            if (kind < 3.5f) s_infLog++;
            g_tracerLogCount++;
            Log("PS2 barrel tracer: tpl=%.*s kind=%.0f barrel=%d spawn=(%.1f,%.1f,%.1f) cur=(%.1f,%.1f,%.1f)",
                (int)len, s, kind, hasBarrel ? 1 : 0, bSpawn[0], bSpawn[1], bSpawn[2], cp[0], cp[1], cp[2]);
        }
        LeaveCriticalSection(&g_vehLock);
    }
    __except (EXCEPTION_EXECUTE_HANDLER) {}
}

void __fastcall Hook_ProjUpdate(void* proj, void* /*edx*/, int a1, int a2)
{
    if (g_origProjUpdate) g_origProjUpdate(proj, a1, a2);
    RecordProjectileSEH(proj);
}

typedef int(__thiscall* CmdSetPlayerTeam_t)(void*);
static CmdSetPlayerTeam_t g_origSetPlayerTeam = nullptr;

static void ForceLocalTeamSwitchSEH(int reqTeam)
{
    __try
    {
        if (reqTeam != 1 && reqTeam != 2) return;
        void* pmgr = *(void**)0x00A08F60;
        void* hudMgr = *(void**)0x00A10890;
        if (!pmgr || !hudMgr) return;
        typedef void* (__thiscall* GetPtr_t)(void*);
        typedef int(__thiscall* GetInt_t)(void*);
        typedef void(__thiscall* SetTeam_t)(void*, int, int);
        typedef void(__thiscall* RefreshTeam_t)(void*, int);

        void* localPlayer = ((GetPtr_t)(*(void***)pmgr)[0x30 / 4])(pmgr);
        void* spawnIf = ((GetPtr_t)(*(void***)hudMgr)[0x240 / 4])(hudMgr);
        if (!localPlayer || !spawnIf) return;

        int curTeam = ((GetInt_t)(*(void***)localPlayer)[0xE4 / 4])(localPlayer);
        if (curTeam != reqTeam)
        {
            ((SetTeam_t)(*(void***)localPlayer)[0xE0 / 4])(localPlayer, reqTeam, 0);
            *(BYTE*)((BYTE*)spawnIf + 4) = 0; // clear stuck pendingTeamSwitch flag
            BYTE* refreshFn = (BYTE*)0x007A2000;
            if (refreshFn[0] == 0x55 && refreshFn[1] == 0x8B && refreshFn[2] == 0xEC && refreshFn[3] == 0x53)
                ((RefreshTeam_t)0x007A2000)(spawnIf, reqTeam);
            int afterTeam = ((GetInt_t)(*(void***)localPlayer)[0xE4 / 4])(localPlayer);
            Log("SP/Coop team switch unlocked: %d -> %d (now %d)", curTeam, reqTeam, afterTeam);
        }
        else
        {
            *(BYTE*)((BYTE*)spawnIf + 4) = 0;
        }
    }
    __except (EXCEPTION_EXECUTE_HANDLER)
    {
        Log("SP/Coop team switch exception for reqTeam=%d", reqTeam);
    }
}

static void ClearPendingTeamSwitchSEH()
{
    __try
    {
        void* hudMgr = *(void**)0x00A10890;
        if (!hudMgr) return;
        typedef void* (__thiscall* GetPtr_t)(void*);
        void* spawnIf = ((GetPtr_t)(*(void***)hudMgr)[0x240 / 4])(hudMgr);
        if (spawnIf) *(BYTE*)((BYTE*)spawnIf + 4) = 0;
    }
    __except (EXCEPTION_EXECUTE_HANDLER) {}
}

int __fastcall Hook_SetPlayerTeam(void* cmd, void* /*edx*/)
{
    int reqTeam = -1;
    int argc = -1;
    __try
    {
        if (cmd)
        {
            argc = *(int*)((BYTE*)cmd + 0x20);
            if (argc == 1)
            {
                int* arg0 = *(int**)((BYTE*)cmd + 0x24);
                if (arg0) reqTeam = *arg0;
            }
        }
    }
    __except (EXCEPTION_EXECUTE_HANDLER) { reqTeam = -1; }

    Log("spawnManager.setPlayerTeam called: argc=%d reqTeam=%d", argc, reqTeam);
    ClearPendingTeamSwitchSEH();
    int r = g_origSetPlayerTeam ? g_origSetPlayerTeam(cmd) : 0;
    if (reqTeam == 1 || reqTeam == 2)
        ForceLocalTeamSwitchSEH(reqTeam);
    return r;
}

void PatchPcoVehicleLights()
{
    static bool done;
    if (done) return;
    done = true;
    __try
    {
        BYTE* ls = (BYTE*)0x0067D500;
        BYTE* d1 = (BYTE*)0x0071D410;
        BYTE* d2 = (BYTE*)0x0071ADF0;
        void** pcoSlot  = (void**)0x008E81F8; // PlayerControlObject vtable + 0x100
        void** lsSlot   = (void**)0x009097E8; // LightSource vtable + 0x100
        void** projSlot = (void**)0x008F86B4; // GenericProjectile::update (0x006133F0, identical in BF2 & BF2-VR!)
        void** teamSlot = (void**)0x0092EC6C; // spawnManager.setPlayerTeam vtable[23] (0x0076F6C4, identical in BF2 & BF2-VR!)
        if (ls[0] != 0x55 || ls[1] != 0x8B || ls[2] != 0xEC || ls[3] != 0x56) return;
        if (d1[0] != 0x85 || d1[1] != 0xC9 || d2[0] != 0x8B || d2[1] != 0xC1) return;
        int hooked = 0;
        if (*pcoSlot == (void*)0x005A7570)
        {
            DWORD old = 0;
            if (VirtualProtect(pcoSlot, sizeof(void*), PAGE_READWRITE, &old))
            {
                g_origPcoHandleMsg = (PcoHandleMsg_t)*pcoSlot;
                *pcoSlot = (void*)&Hook_PcoHandleMessage;
                VirtualProtect(pcoSlot, sizeof(void*), old, &old);
                hooked++;
            }
        }
        if (*lsSlot == (void*)0x0067D500)
        {
            DWORD old = 0;
            if (VirtualProtect(lsSlot, sizeof(void*), PAGE_READWRITE, &old))
            {
                g_origLightHandleMsg = (PcoHandleMsg_t)*lsSlot;
                *lsSlot = (void*)&Hook_LightHandleMessage;
                VirtualProtect(lsSlot, sizeof(void*), old, &old);
                hooked++;
            }
        }
        if (*projSlot == (void*)0x006133F0)
        {
            DWORD old = 0;
            if (VirtualProtect(projSlot, sizeof(void*), PAGE_READWRITE, &old))
            {
                g_origProjUpdate = (ProjUpdate_t)*projSlot;
                *projSlot = (void*)&Hook_ProjUpdate;
                VirtualProtect(projSlot, sizeof(void*), old, &old);
                hooked++;
            }
        }
        if (*teamSlot == (void*)0x0076F6C4)
        {
            DWORD old = 0;
            if (VirtualProtect(teamSlot, sizeof(void*), PAGE_READWRITE, &old))
            {
                g_origSetPlayerTeam = (CmdSetPlayerTeam_t)*teamSlot;
                *teamSlot = (void*)&Hook_SetPlayerTeam;
                VirtualProtect(teamSlot, sizeof(void*), old, &old);
                hooked++;
            }
        }
        if (hooked)
            Log("vehicle, barrel-tracer & SP team-switch hooks: patched %d/4 vtable slots (PCO=0x008E81F8 LS=0x009097E8 PROJ=0x008F86B4 TEAM=0x0092EC6C)", hooked);
    }
    __except (EXCEPTION_EXECUTE_HANDLER) {}
}

// ---------------------------------------------------------------- BF2 RenderView Camera + BF4-style Smooth ADS FOV
// RendDX9.dll owns dice.hfe.Rend.RenderView (vtable RVA 0x21C968) with:
//   g_renderer = *(void**)(rendBase + 0x23B970)
//   World RenderView* = *(void**)(renderer + 0xF8)
//   slot  7 (RVA 0x1C2BD0): setFov(float)
//   slot 25 (RVA 0x1C2E70): const float* getCamToWorld()
//   slot 26 (RVA 0x1C2E80): const float* getView()
//   slot 27 (RVA 0x1C3150): const float* getProj()
// Hooking RenderView::setFov gives native BF4-style smooth eased ADS FOV (auto-disabled under RFX.dll / VR),
// and reading the World RenderView directly gives 100% exact View/Proj/CamPos every frame for INTZ deferred SpotLights!
typedef void(__thiscall* RvSetFov_t)(void* rv, float fov);
typedef const float* (__thiscall* RvGetMat_t)(void* rv);
RvSetFov_t g_origRvSetFov = nullptr;
RvGetMat_t g_origRvGetProj = nullptr;
RvGetMat_t g_origRvGetViewProj = nullptr;
BYTE* g_rendBase = nullptr;
void* g_rvVtbl = nullptr;
int g_smoothAdsFov = 1;
float g_adsFovTau = 0.055f; // ~95% settled in 165ms, ~99% in 250ms (BF4 FovTransitionTime feel)
bool g_fovInit = false;
float g_curFov = 0.0f;
LARGE_INTEGER g_fovFreq = {};
LARGE_INTEGER g_fovLast = {};
bool g_camLogged = false;

// Unified 1P RenderView kinematics: applied ONLY between OnClear(D3DCLEAR_ZBUFFER) and FinishHdr
// so 100% of 1P meshes (weapon, hands/arms, optics, Z-prepass, additive lights, muzzle flash) receive
// the exact same rigid camera-space transform (zero ghosting possible!).
bool  g_1pSwayActive = false;
float g_1pCamSway[16] = { 1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1 };
float g_swayProj[16] = { 1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1 };
float g_swayViewProj[16] = { 1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1 };
void* g_savedRv = nullptr;
float g_savedRvProj[16] = {};
float g_savedRvVp[16] = {};
unsigned g_rvProjHits = 0, g_rvVpHits = 0;
bool g_rvSwayLogged = false;

static void MulMat4Row(const float a[16], const float b[16], float out[16])
{
    for (int r = 0; r < 4; r++)
        for (int c = 0; c < 4; c++)
            out[r * 4 + c] = a[r * 4 + 0] * b[0 * 4 + c] + a[r * 4 + 1] * b[1 * 4 + c]
                           + a[r * 4 + 2] * b[2 * 4 + c] + a[r * 4 + 3] * b[3 * 4 + c];
}

const float* __fastcall Hook_RvGetProj(void* rv, void* /*edx*/)
{
    const float* orig = g_origRvGetProj ? g_origRvGetProj(rv) : nullptr;
    if (!g_1pSwayActive || !orig) return orig;
    g_rvProjHits++;
    MulMat4Row(g_1pCamSway, orig, g_swayProj);
    return g_swayProj;
}

const float* __fastcall Hook_RvGetViewProj(void* rv, void* /*edx*/)
{
    if (!g_1pSwayActive) return g_origRvGetViewProj ? g_origRvGetViewProj(rv) : nullptr;
    if (!rv || !g_origRvGetProj) return g_origRvGetViewProj ? g_origRvGetViewProj(rv) : nullptr;
    void** vt = *(void***)rv;
    const float* view = ((RvGetMat_t)vt[26])(rv);
    const float* origProj = g_origRvGetProj(rv);
    if (!view || !origProj) return g_origRvGetViewProj ? g_origRvGetViewProj(rv) : nullptr;
    g_rvVpHits++;
    MulMat4Row(g_1pCamSway, origProj, g_swayProj);
    MulMat4Row(view, g_swayProj, g_swayViewProj);
    return g_swayViewProj;
}

static void* GetWorldRenderViewSEH()
{
    __try
    {
        if (!g_rendBase || !g_rvVtbl) return nullptr;
        void* renderer = *(void**)(g_rendBase + 0x23B970);
        if (!renderer) return nullptr;
        void* rv = *(void**)((BYTE*)renderer + 0xF8);
        if (!rv || *(void**)rv != g_rvVtbl) return nullptr;
        return rv;
    }
    __except (EXCEPTION_EXECUTE_HANDLER) { return nullptr; }
}

void __fastcall Hook_RvSetFov(void* rv, void* /*edx*/, float fov)
{
    if (g_smoothAdsFov && rv && rv == GetWorldRenderViewSEH() && fov > 0.10f && fov < 2.40f)
    {
        LARGE_INTEGER now;
        QueryPerformanceCounter(&now);
        if (!g_fovFreq.QuadPart) QueryPerformanceFrequency(&g_fovFreq);
        double dt = g_fovInit ? (double)(now.QuadPart - g_fovLast.QuadPart) / (double)g_fovFreq.QuadPart : 1.0;
        if (!g_fovInit || dt > 0.25 || fabsf(fov - g_curFov) > 0.90f)
        {
            g_curFov = fov;
            g_fovInit = true;
            g_fovLast = now;
        }
        else if (dt > 0.0005)
        {
            float alpha = 1.0f - expf(-(float)dt / g_adsFovTau);
            g_curFov += (fov - g_curFov) * alpha;
            if (fabsf(fov - g_curFov) < 0.0004f) g_curFov = fov;
            g_fovLast = now;
        }
        fov = g_curFov;
    }
    if (g_origRvSetFov) g_origRvSetFov(rv, fov);
}

static void HookRenderViewSEH(HMODULE rend)
{
    __try
    {
        BYTE* base = (BYTE*)rend;
        void** vt = (void**)(base + 0x21C968);
        // Verify RenderView vtable slot 8 (getFov: D9 41 24 C3) & slot 25 (getCamToWorld: 8D 41 3C C3)
        BYTE* getFov = (BYTE*)vt[8];
        BYTE* getC2W = (BYTE*)vt[25];
        if (getFov[0] != 0xD9 || getFov[1] != 0x41 || getFov[2] != 0x24 || getFov[3] != 0xC3) return;
        if (getC2W[0] != 0x8D || getC2W[1] != 0x41 || getC2W[2] != 0x3C || getC2W[3] != 0xC3) return;
        g_rendBase = base;
        g_rvVtbl = (void*)vt;
        if (g_smoothAdsFov && GetModuleHandleA("RFX.dll") == nullptr && vt[7] != (void*)&Hook_RvSetFov)
        {
            DWORD old = 0;
            if (VirtualProtect(&vt[7], sizeof(void*), PAGE_READWRITE, &old))
            {
                g_origRvSetFov = (RvSetFov_t)vt[7];
                vt[7] = (void*)&Hook_RvSetFov;
                VirtualProtect(&vt[7], sizeof(void*), old, &old);
            }
        }
        // Hook RenderView::getProj (slot 27) & RenderView::getViewProj (slot 33) on flat-screen (never under RFX.dll/VR)
        // for unified, zero-ghosting 1P BF4 weapon kinematics across ALL 1P shaders (weapon, hands, lights, muzzle)!
        if (GetModuleHandleA("RFX.dll") == nullptr)
        {
            BYTE* getProj = (BYTE*)vt[27];
            BYTE* getVp   = (BYTE*)vt[33];
            if (getProj[0] == 0x56 && getProj[1] == 0x8B && getProj[2] == 0xF1 && getProj[3] == 0xE8 && vt[27] != (void*)&Hook_RvGetProj)
            {
                DWORD old = 0;
                if (VirtualProtect(&vt[27], sizeof(void*), PAGE_READWRITE, &old))
                {
                    g_origRvGetProj = (RvGetMat_t)vt[27];
                    vt[27] = (void*)&Hook_RvGetProj;
                    VirtualProtect(&vt[27], sizeof(void*), old, &old);
                }
            }
            if (getVp[0] == 0x56 && getVp[1] == 0x8B && getVp[2] == 0xF1 && getVp[3] == 0x80 && getVp[4] == 0xBE && vt[33] != (void*)&Hook_RvGetViewProj)
            {
                DWORD old = 0;
                if (VirtualProtect(&vt[33], sizeof(void*), PAGE_READWRITE, &old))
                {
                    g_origRvGetViewProj = (RvGetMat_t)vt[33];
                    vt[33] = (void*)&Hook_RvGetViewProj;
                    VirtualProtect(&vt[33], sizeof(void*), old, &old);
                }
            }
        }
        Log("RenderView locked: vtbl=%p setFovHook=%p getProjHook=%p getVpHook=%p (smoothAdsFov=%d tau=%.3fs)",
            g_rvVtbl, g_origRvSetFov, g_origRvGetProj, g_origRvGetViewProj, g_smoothAdsFov, g_adsFovTau);
    }
    __except (EXCEPTION_EXECUTE_HANDLER) {}
}
}

static void PatchRvMemorySEH(bool apply)
{
    __try
    {
        if (apply)
        {
            void* rv = GetWorldRenderViewSEH();
            if (!rv || !g_origRvGetProj) return;
            void** vt = *(void***)rv;
            const float* view = ((RvGetMat_t)vt[26])(rv);
            const float* origProj = g_origRvGetProj(rv);
            const float* origVp = g_origRvGetViewProj ? g_origRvGetViewProj(rv) : (const float*)((BYTE*)rv + 0xFC);
            if (!view || !origProj || !origVp) return;
            memcpy(g_savedRvProj, (BYTE*)rv + 0x13C, 64);
            memcpy(g_savedRvVp,   (BYTE*)rv + 0xFC,  64);
            g_savedRv = rv;
            MulMat4Row(g_1pCamSway, origProj, g_swayProj);
            MulMat4Row(view, g_swayProj, g_swayViewProj);
            memcpy((BYTE*)rv + 0x13C, g_swayProj, 64);
            memcpy((BYTE*)rv + 0xFC,  g_swayViewProj, 64);
        }
        else if (g_savedRv)
        {
            void* rv = g_savedRv;
            g_savedRv = nullptr;
            if (*(void**)rv == g_rvVtbl)
            {
                memcpy((BYTE*)rv + 0x13C, g_savedRvProj, 64);
                memcpy((BYTE*)rv + 0xFC,  g_savedRvVp,   64);
            }
        }
    }
    __except (EXCEPTION_EXECUTE_HANDLER) { g_savedRv = nullptr; }
}

void FxPatch_SetWorldCameraPhase(bool inWorld)
{
    if (inWorld && g_1pSwayActive)
    {
        PatchRvMemorySEH(false);
        g_1pSwayActive = false;
    }
}

void FxPatch_Set1PSway(bool active, const float mCamSway[16])
{
    if (active && mCamSway)
    {
        memcpy(g_1pCamSway, mCamSway, 64);
        PatchRvMemorySEH(true);
        g_1pSwayActive = true;
    }
    else
    {
        if (g_1pSwayActive && !g_rvSwayLogged && (g_rvProjHits > 0 || g_rvVpHits > 0))
        {
            g_rvSwayLogged = true;
            Log("BF4 1P RenderView kinematics active: getProjHits=%u getViewProjHits=%u (unified zero-ghosting)", g_rvProjHits, g_rvVpHits);
        }
        PatchRvMemorySEH(false);
        g_1pSwayActive = false;
    }
}

bool FxPatch_GetCameraMatrices(float outView[16], float outProj[16], float outCamPos[3])
{
    __try
    {
        void* rv = GetWorldRenderViewSEH();
        if (!rv) return false;
        void** vt = *(void***)rv;
        const float* c2w  = ((RvGetMat_t)vt[25])(rv);
        const float* view = ((RvGetMat_t)vt[26])(rv);
        const float* proj = g_origRvGetProj ? g_origRvGetProj(rv) : ((RvGetMat_t)vt[27])(rv);
        if (!c2w || !view || !proj) return false;
        memcpy(outView, view, 64);
        memcpy(outProj, proj, 64);
        outCamPos[0] = c2w[12]; outCamPos[1] = c2w[13]; outCamPos[2] = c2w[14];
        g_lastCamPos[0] = c2w[12]; g_lastCamPos[1] = c2w[13]; g_lastCamPos[2] = c2w[14];
        g_hasLastCamPos = true;
        if (!g_camLogged)
        {
            g_camLogged = true;
            Log("deferred World RenderView active: rv=%p eye=(%.1f,%.1f,%.1f) proj00=%.3f proj11=%.3f",
                rv, outCamPos[0], outCamPos[1], outCamPos[2], outProj[0], outProj[5]);
        }
        return true;
    }
    __except (EXCEPTION_EXECUTE_HANDLER) { return false; }
}

static bool g_localVehLightOff = false;
static void* g_blackoutVehPco = nullptr;

static void ToggleChildLightsSEH(void* root, bool enable)
{
    __try
    {
        if (!root || !g_origLightHandleMsg) return;
        void* child = *(void**)((BYTE*)root + 0x30);
        int safety = 0;
        while (child && ++safety < 256)
        {
            if (*(uintptr_t*)child == 0x009096E8) // LightSource (nf_l_tail, nf_l_under_*)
                g_origLightHandleMsg(child, enable ? 4 : 5, nullptr, 0);
            child = *(void**)((BYTE*)child + 0x2C);
        }
    }
    __except (EXCEPTION_EXECUTE_HANDLER) {}
}

void FxPatch_SetLocalVehLightOff(bool off)
{
    g_localVehLightOff = off;
    if (!off && g_blackoutVehPco)
    {
        ToggleChildLightsSEH(g_blackoutVehPco, true);
        g_blackoutVehPco = nullptr;
    }
}

bool FxPatch_IsCamInVehicle(const float camPos[3], bool /*isFirstPerson*/)
{
    if (!g_vehLockInit) return false;
    bool nearVeh = false;
    EnterCriticalSection(&g_vehLock);
    for (const auto& av : g_activeVehicles)
    {
        __try
        {
            BYTE* p = (BYTE*)av.pco;
            if (!p || *(uintptr_t*)p != av.expectedVtbl) continue;
            const float* w = (const float*)(p + 0x88);
            float dx = w[12] - camPos[0], dy = w[13] - camPos[1], dz = w[14] - camPos[2];
            if (dx * dx + dy * dy + dz * dz < 6.0f * 6.0f) { nearVeh = true; break; }
        }
        __except (EXCEPTION_EXECUTE_HANDLER) {}
    }
    LeaveCriticalSection(&g_vehLock);
    return nearVeh;
}

// Tight 1.85m cabin check: true ONLY when the local camera is literally seated inside a vehicle cockpit/turret
// (never triggered by walking past a parked Humvee/APC at spawn!).
bool FxPatch_IsInsideVehicleCabin(const float camPos[3])
{
    if (!g_vehLockInit) return false;
    bool inside = false;
    EnterCriticalSection(&g_vehLock);
    for (const auto& av : g_activeVehicles)
    {
        __try
        {
            BYTE* p = (BYTE*)av.pco;
            if (!p || *(uintptr_t*)p != av.expectedVtbl) continue;
            const float* w = (const float*)(p + 0x88);
            float dx = w[12] - camPos[0], dy = w[13] - camPos[1], dz = w[14] - camPos[2];
            if (dx * dx + dy * dy + dz * dz < 1.85f * 1.85f) { inside = true; break; }
        }
        __except (EXCEPTION_EXECUTE_HANDLER) {}
    }
    LeaveCriticalSection(&g_vehLock);
    return inside;
}

void FxPatch_ClearActiveVehicles()
{
    if (!g_vehLockInit) return;
    EnterCriticalSection(&g_vehLock);
    g_activeVehicles.clear();
    memset(g_tracers, 0, sizeof(g_tracers));
    LeaveCriticalSection(&g_vehLock);
    g_localVehLightOff = false;
    g_blackoutVehPco = nullptr;
    InterlockedExchange(&g_localShotCounter, 0);
}

int FxPatch_ConsumeLocalShots()
{
    return (int)InterlockedExchange(&g_localShotCounter, 0);
}

int FxPatch_GatherTracers(const float camPos[3], const float view[16], const float proj[16],
                          TracerBeam* outBeams, int maxBeams)
{
    if (!g_vehLockInit || !outBeams || maxBeams <= 0) return 0;
    DWORD now = GetTickCount();
    float rx = view[0], ry = view[4], rz = view[8];
    float ux = view[1], uy = view[5], uz = view[9];
    float fx = view[2], fy = view[6], fz = view[10];
    float ads = (proj[5] - 1.70f) / 0.65f;
    if (ads < 0.0f) ads = 0.0f;
    if (ads > 1.0f) ads = 1.0f;

    int count = 0;
    EnterCriticalSection(&g_vehLock);
    for (int i = 0; i < 128 && count < maxBeams; i++)
    {
        ActiveTracer& tr = g_tracers[i];
        if (!tr.proj) continue;
        DWORD age = now - tr.lastMs;
        if (age > 75) { tr.proj = nullptr; continue; }

        float vx = tr.cur[0] - tr.spawn[0], vy = tr.cur[1] - tr.spawn[1], vz = tr.cur[2] - tr.spawn[2];
        float dist = sqrtf(vx * vx + vy * vy + vz * vz);
        if (dist < 0.15f) continue;
        float dx = vx / dist, dy = vy / dist, dz = vz / dist;

        float sx = tr.spawn[0] - camPos[0], sy = tr.spawn[1] - camPos[1], sz = tr.spawn[2] - camPos[2];
        bool isLocal1P = (sx * sx + sy * sy + sz * sz) < 1.35f * 1.35f;

        float tx, ty, tz;
        float maxTrail = (tr.kind > 3.5f) ? 14.0f : 11.0f;
        if (isLocal1P && dist < 24.0f)
        {
            // Anchor tail cleanly right at the 1P weapon barrel tip so 1P shots visibly zip out of your own gun!
            float offR = 0.115f * (1.0f - ads);
            float offU = -0.088f * (1.0f - ads) - 0.052f * ads;
            float offF = 0.60f;
            float mx = camPos[0] + rx * offR + ux * offU + fx * offF;
            float my = camPos[1] + ry * offR + uy * offU + fy * offF;
            float mz = camPos[2] + rz * offR + uz * offU + fz * offF;
            float tBlend = (dist < 14.0f) ? 0.0f : ((dist - 14.0f) / 10.0f);
            float farTx = tr.cur[0] - dx * maxTrail;
            float farTy = tr.cur[1] - dy * maxTrail;
            float farTz = tr.cur[2] - dz * maxTrail;
            tx = mx + (farTx - mx) * tBlend;
            ty = my + (farTy - my) * tBlend;
            tz = mz + (farTz - mz) * tBlend;
        }
        else if (dist < 22.0f)
        {
            // Tank coax, Humvee M2HB, LAV-25/BTR-90 25mm, and nearby bots: start 25cm off the actual barrel tip!
            float lead = 0.25f;
            if (dist > maxTrail + 4.0f) lead = dist - maxTrail;
            tx = tr.spawn[0] + dx * lead;
            ty = tr.spawn[1] + dy * lead;
            tz = tr.spawn[2] + dz * lead;
        }
        else
        {
            tx = tr.cur[0] - dx * maxTrail;
            ty = tr.cur[1] - dy * maxTrail;
            tz = tr.cur[2] - dz * maxTrail;
        }

        float midx = 0.5f * (tx + tr.cur[0]) - camPos[0];
        float midy = 0.5f * (ty + tr.cur[1]) - camPos[1];
        float midz = 0.5f * (tz + tr.cur[2]) - camPos[2];
        float camD = sqrtf(midx * midx + midy * midy + midz * midz);
        if (camD > 950.0f) continue;

        float baseW = (tr.kind > 3.5f) ? 0.030f : 0.014f; // exact PS2 2.8cm rifle needle / 6cm 25mm bolt
        float pxFloor = camD * ((tr.kind > 3.5f) ? 0.0020f : 0.0014f);
        float hw = (baseW > pxFloor) ? baseW : pxFloor;
        if (isLocal1P && camD < 8.0f) hw = baseW * 0.85f; // razor-crisp right in front of 1P sight

        TracerBeam& b = outBeams[count++];
        b.tail[0] = tx; b.tail[1] = ty; b.tail[2] = tz;
        b.head[0] = tr.cur[0]; b.head[1] = tr.cur[1]; b.head[2] = tr.cur[2];
        b.halfW = hw;
        b.kind = tr.kind;
        b.fade = (age > 45) ? (1.0f - (float)(age - 45) / 30.0f) : 1.0f;
    }
    LeaveCriticalSection(&g_vehLock);
    return count;
}

static bool ReadVehicleSpotSEH(const ActiveVehicle& av, DeferredSpot& outHead, bool& hasHead, DeferredSpot& outBrake, bool& hasBrake, VehicleLampQuad outQuads[4], int& nQuads, float& outDistSq, const float camPos[3])
{
    hasHead = false; hasBrake = false; nQuads = 0;
    __try
    {
        BYTE* p = (BYTE*)av.pco;
        if (!p || *(uintptr_t*)p != av.expectedVtbl) return false;
        if (*(void**)(p + 0x28) != nullptr) return false; // must remain a root vehicle object
        const float* w = (const float*)(p + 0x88);        // Object::m_worldTransform (row-major LH 4x4)
        float rx = w[0], ry = w[1], rz = w[2];
        float ux = w[4], uy = w[5], uz = w[6];
        float fx = w[8], fy = w[9], fz = w[10];
        float px = w[12], py = w[13], pz = w[14];
        float r2 = rx * rx + ry * ry + rz * rz;
        float u2 = ux * ux + uy * uy + uz * uz;
        float f2 = fx * fx + fy * fy + fz * fz;
        if (!(r2 > 0.8f && r2 < 1.25f && u2 > 0.8f && u2 < 1.25f && f2 > 0.8f && f2 < 1.25f)) return false;
        if (!(fabsf(px) < 4096.0f && fabsf(py) < 4096.0f && fabsf(pz) < 4096.0f)) return false;

        float cx = px - camPos[0], cy = py - camPos[1], cz = pz - camPos[2];
        outDistSq = cx * cx + cy * cy + cz * cz;
        float maxDist = (av.vehKind > 0) ? 550.0f : 300.0f;
        if (outDistSq > maxDist * maxDist) return false;

        if (av.vehKind == 1 || av.vehKind == 2)
        {
            // Aircraft (Helicopter / Jet): 360-degree camera-facing aviation navigation LEDs (port red, starboard green, tail strobe)
            auto fillLed = [&](float lx, float ly, float lz, float rad, float kind)
            {
                if (nQuads >= 4) return;
                VehicleLampQuad& q = outQuads[nQuads++];
                q.center[0] = px + rx * lx + ux * ly + fx * lz;
                q.center[1] = py + ry * lx + uy * ly + fy * lz;
                q.center[2] = pz + rz * lx + uz * ly + fz * lz;
                float vx = camPos[0] - q.center[0], vy = camPos[1] - q.center[1], vz = camPos[2] - q.center[2];
                float vl = sqrtf(vx * vx + vy * vy + vz * vz);
                if (vl < 0.01f) { nQuads--; return; }
                vx /= vl; vy /= vl; vz /= vl;
                // Camera-facing tangent basis so aviation LEDs are visible from every angle in flight
                float upx = 0.0f, upy = 1.0f, upz = 0.0f;
                if (fabsf(vy) > 0.95f) { upx = 1.0f; upy = 0.0f; }
                float crx = upy * vz - upz * vy, cry = upz * vx - upx * vz, crz = upx * vy - upy * vx;
                float crl = sqrtf(crx * crx + cry * cry + crz * crz);
                if (crl > 1e-4f) { crx /= crl; cry /= crl; crz /= crl; }
                float cux = vy * crz - vz * cry, cuy = vz * crx - vx * crz, cuz = vx * cry - vy * crx;
                q.right[0] = crx; q.right[1] = cry; q.right[2] = crz;
                q.up[0] = cux;    q.up[1] = cuy;    q.up[2] = cuz;
                q.normal[0] = vx; q.normal[1] = vy; q.normal[2] = vz;
                q.halfW = rad; q.halfH = rad; q.kind = kind;
            };
            // Port (left -X) = Red nav LED (kind 6.0), Starboard (right +X) = Green nav LED (kind 5.0)
            fillLed(-av.hx, av.hy, av.hz, av.hr, 6.0f);
            fillLed(+av.hx, av.hy, av.hz, av.hr, 5.0f);
            // Tail anti-collision strobe beacon (blinks realistically at ~1.2 Hz!)
            DWORD tMs = GetTickCount() % 850;
            if (tMs < 240)
                fillLed(av.tx, av.ty, av.tz, av.tw * 0.5f, 7.0f);

            if (av.vehKind == 1)
            {
                // Helicopter tactical downward searchlight (sweeps ground ahead & below the chopper!)
                float ox = px + ux * av.bumperY + fx * av.bumperZ;
                float oy = py + uy * av.bumperY + fy * av.bumperZ;
                float oz = pz + uz * av.bumperY + fz * av.bumperZ;
                float dx = fx * 0.52f - ux * 0.85f;
                float dy = fy * 0.52f - uy * 0.85f;
                float dz = fz * 0.52f - uz * 0.85f;
                float dl = sqrtf(dx * dx + dy * dy + dz * dz);
                if (dl > 0.01f) { dx /= dl; dy /= dl; dz /= dl; }
                outHead.origin[0] = ox; outHead.origin[1] = oy; outHead.origin[2] = oz;
                outHead.invRange = 1.0f / av.range;
                outHead.dir[0] = dx; outHead.dir[1] = dy; outHead.dir[2] = dz;
                outHead.cosOuter = 0.895f;  // ~26 deg focused chopper searchlight cone
                outHead.color[0] = av.color[0]; outHead.color[1] = av.color[1]; outHead.color[2] = av.color[2];
                outHead.cosInner = -0.972f; // negative => round searchlight cone (no automotive horizon cut)
                hasHead = true;
            }
            return true;
        }

        // Ground vehicle: forward halogen headlight beam + rear crimson brake-light road glow
        float ox = px + ux * av.bumperY + fx * av.bumperZ;
        float oy = py + uy * av.bumperY + fy * av.bumperZ;
        float oz = pz + uz * av.bumperY + fz * av.bumperZ;

        float dx = fx - ux * 0.085f;
        float dy = fy - uy * 0.085f;
        float dz = fz - uz * 0.085f;
        float dl = sqrtf(dx * dx + dy * dy + dz * dz);
        if (dl < 0.01f) return false;
        dx /= dl; dy /= dl; dz /= dl;

        outHead.origin[0] = ox; outHead.origin[1] = oy; outHead.origin[2] = oz;
        outHead.invRange = 1.0f / av.range;
        outHead.dir[0] = dx; outHead.dir[1] = dy; outHead.dir[2] = dz;
        outHead.cosOuter = 0.7986f; // ~37 deg soft wide road spread
        outHead.color[0] = av.color[0]; outHead.color[1] = av.color[1]; outHead.color[2] = av.color[2];
        outHead.cosInner = 0.9455f; // ~19 deg warm automotive core
        hasHead = true;

        float bx = px + ux * (av.ty + 0.16f) + fx * (av.tz - 0.32f);
        float by = py + uy * (av.ty + 0.16f) + fy * (av.tz - 0.32f);
        float bz = pz + uz * (av.ty + 0.16f) + fz * (av.tz - 0.32f);
        float bdx = -fx - ux * 0.56f;
        float bdy = -fy - uy * 0.56f;
        float bdz = -fz - uz * 0.56f;
        float bdl = sqrtf(bdx * bdx + bdy * bdy + bdz * bdz);
        if (bdl > 0.01f) { bdx /= bdl; bdy /= bdl; bdz /= bdl; }
        outBrake.origin[0] = bx; outBrake.origin[1] = by; outBrake.origin[2] = bz;
        outBrake.invRange = 1.0f / 12.5f;
        outBrake.dir[0] = bdx; outBrake.dir[1] = bdy; outBrake.dir[2] = bdz;
        outBrake.cosOuter = 0.32f;   // wide ~71 deg ruby-red street wash behind rear deck
        outBrake.color[0] = 1.05f; outBrake.color[1] = 0.045f; outBrake.color[2] = 0.020f;
        outBrake.cosInner = -0.82f;  // negative => round symmetric glow
        hasBrake = true;

        auto fillQ = [&](VehicleLampQuad& q, float lx, float ly, float lz, float hw, float hh, float nSign, float kind)
        {
            q.center[0] = px + rx * lx + ux * ly + fx * lz;
            q.center[1] = py + ry * lx + uy * ly + fy * lz;
            q.center[2] = pz + rz * lx + uz * ly + fz * lz;
            q.right[0] = rx; q.right[1] = ry; q.right[2] = rz;
            q.up[0] = ux;    q.up[1] = uy;    q.up[2] = uz;
            q.normal[0] = fx * nSign; q.normal[1] = fy * nSign; q.normal[2] = fz * nSign;
            q.halfW = hw; q.halfH = hh; q.kind = kind;
        };
        fillQ(outQuads[0], -av.hx, av.hy, av.hz, av.hr, av.hr, +1.0f, 0.0f);
        fillQ(outQuads[1], +av.hx, av.hy, av.hz, av.hr, av.hr, +1.0f, 0.0f);
        fillQ(outQuads[2], -av.tx, av.ty, av.tz, av.tw * 0.5f, av.th * 0.5f, -1.0f, 1.0f);
        fillQ(outQuads[3], +av.tx, av.ty, av.tz, av.tw * 0.5f, av.th * 0.5f, -1.0f, 1.0f);
        nQuads = 4;
        return true;
    }
    __except (EXCEPTION_EXECUTE_HANDLER) { return false; }
}

static bool IsPcoAliveSEH(void* pco, uintptr_t expectedVtbl)
{
    __try { return pco && *(uintptr_t*)pco == expectedVtbl; }
    __except (EXCEPTION_EXECUTE_HANDLER) { return false; }
}

int FxPatch_GatherVehicleSpots(const float camPos[3], DeferredSpot* outSpots, int maxSpots,
                               VehicleLampQuad* outLamps, int maxLamps, int* outLampCount)
{
    if (outLampCount) *outLampCount = 0;
    if (!g_vehLockInit || !outSpots || maxSpots <= 0) return 0;
    struct Cand { void* pco; DeferredSpot head; bool hasHead; DeferredSpot brake; bool hasBrake; VehicleLampQuad q[4]; int nq; float d2; };
    std::vector<Cand> cands;
    EnterCriticalSection(&g_vehLock);
    for (size_t i = 0; i < g_activeVehicles.size(); )
    {
        Cand c;
        c.pco = g_activeVehicles[i].pco;
        if (ReadVehicleSpotSEH(g_activeVehicles[i], c.head, c.hasHead, c.brake, c.hasBrake, c.q, c.nq, c.d2, camPos))
        {
            cands.push_back(c);
            i++;
        }
        else
        {
            if (!IsPcoAliveSEH(g_activeVehicles[i].pco, g_activeVehicles[i].expectedVtbl))
                g_activeVehicles.erase(g_activeVehicles.begin() + i);
            else i++;
        }
    }
    LeaveCriticalSection(&g_vehLock);
    std::sort(cands.begin(), cands.end(), [](const Cand& a, const Cand& b) { return a.d2 < b.d2; });
    // Tight 6.0m radius: blackout ONLY applies to the vehicle the local camera is actually sitting inside (NEVER nearby AI tanks!)
    if (g_localVehLightOff && !cands.empty() && cands[0].d2 < 6.0f * 6.0f)
    {
        if (g_blackoutVehPco != cands[0].pco)
        {
            if (g_blackoutVehPco) ToggleChildLightsSEH(g_blackoutVehPco, true);
            g_blackoutVehPco = cands[0].pco;
            ToggleChildLightsSEH(g_blackoutVehPco, false);
        }
        cands.erase(cands.begin());
    }
    else if (!g_localVehLightOff && g_blackoutVehPco)
    {
        ToggleChildLightsSEH(g_blackoutVehPco, true);
        g_blackoutVehPco = nullptr;
    }
    int outN = 0;
    int lc = 0;
    for (size_t i = 0; i < cands.size(); i++)
    {
        if (cands[i].hasHead && outN < maxSpots)
            outSpots[outN++] = cands[i].head;
        if (outLamps)
        {
            for (int k = 0; k < cands[i].nq && lc < maxLamps; k++) outLamps[lc++] = cands[i].q[k];
        }
    }
    for (size_t i = 0; i < cands.size() && outN < maxSpots; i++)
    {
        if (cands[i].hasBrake && cands[i].d2 < 95.0f * 95.0f)
            outSpots[outN++] = cands[i].brake;
    }
    if (outLampCount) *outLampCount = lc;
    return outN;
}

// Called once, early (before BF2's renderer starts): loads BF2's two D3DX DLLs from the game folder
// and patches their exports, so RendDX9's run-time lookups of d3dx9_24 get PS2Light's hooks too.
void FxPatch_Early()
{
    g_mode = (int)GetPrivateProfileIntA("ps2light", "shaderPatch", 1, ConfigPath().c_str());
    g_smoothAdsFov = (int)GetPrivateProfileIntA("ps2light", "smoothAdsFov", 1, ConfigPath().c_str());
    if (GetModuleHandleA("RFX.dll") != nullptr) g_smoothAdsFov = 0; // never alter VR stereo FOV
    char fbuf[32] = "";
    if (GetPrivateProfileStringA("ps2light", "adsFovTime", "", fbuf, sizeof(fbuf), ConfigPath().c_str()) > 0)
    {
        float t = (float)atof(fbuf);
        if (t >= 0.03f && t <= 0.60f) g_adsFovTau = t / 3.0f;
    }
    PatchPcoVehicleLights();
    if (!g_mode) { Log("shaderPatch=0: BF2 light shaders left as they are"); return; }
    HookCacheFileCalls();
    for (int v = 0; v < 2; v++)
    {
        HMODULE m = LoadLibraryA((GameDir() + "\\" + kD3dx[v]).c_str());   // BF2's own copy; pinned
        if (!m) { Log("fx patch: %s not found", kD3dx[v]); continue; }
        if (void* o = PatchEAT(m, "D3DXCreateEffect", (void*)kHookCE[v])) g_ce[v] = (CreateEffect_t)o;
        if (void* o = PatchEAT(m, "D3DXCreateEffectCompiler", (void*)kHookCEC[v])) g_cec[v] = (CreateEffectCompiler_t)o;
        Log("fx patch: %s exports hooked (CreateEffect=%p Compiler=%p)", kD3dx[v], g_ce[v], g_cec[v]);
    }
}

// Called from CreateDevice (or late-hooked via D3DXCreateEffect): the renderer DLL is loaded.
void FxPatch_Install(IDirect3DDevice9* dev)
{
    if (!g_dev && dev) g_dev = dev;
    static bool done;
    if (done) return;
    if (!g_mode) { done = true; return; }
    HookCacheFileCalls();
    const char* mods[] = { "RendDX9.dll", "RendDX9x2.dll" };
    int hooked = 0;
    for (const char* name : mods)
    {
        HMODULE m = GetModuleHandleA(name);
        if (!m) continue;
        // if RendDX9 was bound after the export patch these already point at the hooks (no-op then)
        Hook(m, "d3dx9_25.dll", "D3DXCreateEffect", kHookCE[1], g_ce[1]);
        Hook(m, "d3dx9_25.dll", "D3DXCreateEffectCompiler", kHookCEC[1], g_cec[1]);
        HookRenderViewSEH(m);
        Hook(m, "MSVCR71.dll", "fopen", (fopen_t)H_fopen, g_origFopen);
        Hook(m, "KERNEL32.dll", "CreateDirectoryA", (CreateDirectoryA_t)H_CreateDirectoryA, g_origCreateDirectoryA);
        hooked++;
        Log("fx patch: hooked %s (CreateEffect=%p Compiler=%p fopen=%p CreateDirectoryA=%p)", name, g_ce[1], g_cec[1],
            g_origFopen, g_origCreateDirectoryA);
    }
    if (!g_ce[0] || !g_cec[0] || !g_ce[1] || !g_cec[1]) Log("fx patch: WARNING missing D3DX originals (24: %p %p, 25: %p %p)", g_ce[0], g_cec[0], g_ce[1], g_cec[1]);
    if (!hooked) Log("fx patch: no BF2 renderer DLL loaded; light shaders unpatched");
    done = hooked > 0;
}

void FxPatch_Report()
{
    Log("fx summary: %u patched, %u patched with ps_1_x promoted, %u left original, %u without patch, %u intentional engine skips",
        g_stat[0], g_stat[1], g_stat[2], g_unchanged, g_origFailed);
}

// Lift Refractor 2's hardcoded 2005 dynamic light caps (VideoSettings sets 2 on High / 3 on Ultra per
// terrain patch, static mesh, bundled mesh, and skinned mesh, causing severe light flickering whenever
// vehicles + streetlamps + canopy lights overlap). Reads maxLights / lightCullDistance from ps2light.ini.
static void** FindLightManagerSlot(HMODULE rend)
{
    auto base = (BYTE*)rend;
    auto nt = (IMAGE_NT_HEADERS*)(base + ((IMAGE_DOS_HEADER*)rend)->e_lfanew);
    DWORD imgSize = nt->OptionalHeader.SizeOfImage;
    // Signature of RendDX9's renderer.maxLightsPerBundledMesh getter:
    //   8B 0D [imm32]   mov ecx, [g_lightManager]
    //   8B 01           mov eax, [ecx]
    //   FF 50 60        call dword ptr [eax+60h]
    //   89 06           mov [esi], eax
    for (DWORD i = 0x1000; i + 16 < imgSize && i < 0x1E0000; i++)
    {
        if (base[i] == 0x8B && base[i + 1] == 0x0D &&
            base[i + 6] == 0x8B && base[i + 7] == 0x01 &&
            base[i + 8] == 0xFF && base[i + 9] == 0x50 && base[i + 10] == 0x60 &&
            base[i + 11] == 0x89 && base[i + 12] == 0x06)
        {
            return *(void***)(base + i + 2);
        }
    }
    return nullptr;
}

static void ApplyLightLimitsSEH(void* lm, int maxLights, float cullDist, int outOld[4], int outNew[4])
{
    __try
    {
        void** vt = *(void***)lm;
        typedef int(__thiscall* GetInt_t)(void*);
        typedef void(__thiscall* SetInt_t)(void*, int);
        typedef void(__thiscall* SetFlt_t)(void*, float);
        auto getBM = (GetInt_t)vt[0x60 / 4];
        auto getSM = (GetInt_t)vt[0x68 / 4];
        auto getSk = (GetInt_t)vt[0x70 / 4];
        auto getTP = (GetInt_t)vt[0x78 / 4];
        outOld[0] = getBM(lm); outOld[1] = getSM(lm); outOld[2] = getSk(lm); outOld[3] = getTP(lm);
        if (outOld[0] >= maxLights && outOld[1] >= maxLights && outOld[2] >= maxLights && outOld[3] >= maxLights)
        {
            for (int i = 0; i < 4; i++) outNew[i] = outOld[i];
            return;
        }
        ((SetInt_t)vt[0x5C / 4])(lm, maxLights);
        ((SetInt_t)vt[0x64 / 4])(lm, maxLights);
        ((SetInt_t)vt[0x6C / 4])(lm, maxLights);
        ((SetInt_t)vt[0x74 / 4])(lm, maxLights);
        ((SetFlt_t)vt[0x54 / 4])(lm, cullDist);
        outNew[0] = getBM(lm); outNew[1] = getSM(lm); outNew[2] = getSk(lm); outNew[3] = getTP(lm);
    }
    __except (EXCEPTION_EXECUTE_HANDLER)
    {
        outOld[0] = -1;
    }
}

void FxPatch_BoostLightLimits(bool force)
{
    static int s_target = -1;
    static float s_cull = 800.0f;
    static void** s_slot = nullptr;
    static bool s_searched = false;
    static int s_logged = 0;
    if (s_target < 0)
    {
        s_target = (int)GetPrivateProfileIntA("ps2light", "maxLights", 12, ConfigPath().c_str());
        char buf[32] = "";
        if (GetPrivateProfileStringA("ps2light", "lightCullDistance", "", buf, sizeof(buf), ConfigPath().c_str()) > 0)
            s_cull = (float)atof(buf);
        if (s_target < 0) s_target = 0;
        if (s_target > 32) s_target = 32;
        if (s_cull < 50.0f) s_cull = 50.0f;
    }
    if (s_target == 0) return;
    if (!s_searched)
    {
        HMODULE rend = GetModuleHandleA("RendDX9.dll");
        if (!rend) rend = GetModuleHandleA("RendDX9x2.dll");
        if (!rend) return;
        s_searched = true;
        s_slot = FindLightManagerSlot(rend);
        if (!s_slot) { Log("light limits: g_lightManager signature not found in renderer"); return; }
    }
    if (!s_slot) return;
    void* lm = *s_slot;
    if (!lm) return;
    int oldV[4] = { -1, -1, -1, -1 }, newV[4] = { -1, -1, -1, -1 };
    ApplyLightLimitsSEH(lm, s_target, s_cull, oldV, newV);
    if (oldV[0] < 0) return;
    bool changed = oldV[0] != newV[0] || oldV[1] != newV[1] || oldV[2] != newV[2] || oldV[3] != newV[3];
    if ((changed || force) && s_logged++ < 8)
        Log("Refractor 2 dynamic light caps raised: BM %d->%d SM %d->%d Sk %d->%d Terrain %d->%d (cull=%.0fm)",
            oldV[0], newV[0], oldV[1], newV[1], oldV[2], newV[2], oldV[3], newV[3], s_cull);
}
