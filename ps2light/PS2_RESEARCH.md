# PlanetSide 2 lighting: what the game actually does

Read from the local install (`F:\SteamLibrary\steamapps\common\PlanetSide 2`) for research only: pipeline XML in
`data_x64_0.pack2`, and the D3D9 effect binaries still shipped in `assets_x64_*.pack2`, disassembled with
`D3DDisassemble` (the binaries keep their debug line info, so each instruction is tagged with its source
function: `ToneMap.fxh::ToneCurve`, `Lighting.fxh::Attenuation`, ...). No PS2 asset is copied into this mod;
PS2Light re-implements the maths.

The shipping renderer is DX11 now; the D3D9 effects are the previous generation of the same pipeline (same
function names, same pass list). Values below come from those shaders and the current pipeline XML.

## Frame order (RenderLevel 3 pipeline XML)

1. G-buffer (GBuffer0-3: albedo, normal, material, emissive/AO), RigidOpaque, Opaque, decals, water
2. HBAO
3. `GlobalLight` (sun/moon + sky probe + emissive) then `LocalLights` (every point/spot light as deferred volumes)
4. Sky, fog (half res, blurred), ground fog, clouds
5. Particles at half res (`Half3WithZ`), `PreParticleHDRGlows`, composite; full-res particles; forward emissives
6. Distortion, lens effects
7. Bloom: `Downsample1..7` (Half to 1/128, `BloomBlur`), 7-tap Gaussian H+V at each level from 1/128 up to
   1/4, `UpsampleTo32/16/8/4` (`Blur`), chromatic aberration per bloom level (`CA-Bloom*`)
8. `Iris` (lens iris / flare), then `Resolve` = `tonemap.fx`, then `PostEffect1` = `post.fx`, then AA (TAA/FXAA)

## Exposure

`ApplyExposure(c) = c * (1 / g_whitePoint)`, applied at the end of every lighting and forward-emissive
shader. There is no eye adaptation: `WhitePoint` is authored per hour in the continent's sky XML
(Indar: 4.4 at night, 4.5 at 22:00, 4.8 at dusk, 7.5 at 07:00, 11.3 at noon). Exposed scene luma 1.0 maps to
display 0.5.

## Local lights (`PointLight.fxh`, `Lighting.fxh`)

```
coef        = max(1 - d * g_range, 0)            // g_range = 1/R
attenuation = coef * coef                         // D3D9 path; patch notes say "mostly linear" since 2021
diffuse     = albedo * saturate(N.L) * attenuation * color
indirectAmt = attenuation * pow(0.5 - 0.5 * N.L, 4) * 0.02533   // wrap "bounce" on the far side
result      = BRDF(GGX + Beckmann glaze) * attenuation * color + albedo * indirectAmt * color
out         = result / WhitePoint
```

## Emissive (`globalLight.fx`, `ToneMap.fxh::TextureHdrToLinear`)

Emissive is stored in GBuffer3 as an 8-bit log intensity and decoded as `2^(8*h - 4)` (up to 16x), times
albedo. At a night WhitePoint of 4.4 a full-strength emissive is ~3.6 in exposed units: above white, so it
blooms and turns hot (see the overbright step).

## Bloom (`bloomblur.fx`, `blur.fx`, `tonemap.fx`)

- No threshold, no bright pass. The whole exposed HDR image is box-downsampled (4 taps) to 1/128; the first
  stage only clamps to 32000/stages.
- Each level gets a 7-tap Gaussian; levels are upsampled and summed from 1/128 to 1/4.
- Composite (energy-preserving):
  ```
  s      = saturate(g_bloomStrength)            // Indar: 0.15 at 00:00, 0.10 at 05:00/21:00, 0.05 at 13:00
  bloom  = bloomSum / g_BloomBlurStages
  result = scene * (1 - s * (1 - exp(-max3(scene)))) + bloom * s
  ```
  Bright pixels give some of their energy to the halo instead of only adding to it.

## Tone curve (`ToneMap.fxh::ToneCurve`)

Applied to luma, colour ratio preserved:
```
L = dot(c, (0.299, 0.587, 0.114))
x = 0.4 * log2(L)
k = x >= 0 ? 4.5 : 3.0                   // highlight / shadow sharpness
y = sign(x) * |x| / (1 + |x|^k)^(1/k)    // smooth clamp to [-1, 1]
c = saturate(c * (0.5 + 0.5 * y) / L)    // linear output
```

## Overbright colour (`tonemap.fx::OverbrightColorEffects`)

```
w      = saturate(x)                                  // x from the tone curve
avg    = (r + g + b) / 3
stdDev = 1.5 * dot(c - avg, c - avg)
yellow = dot(c, (0.28, 0.22, -0.5)) + 0.5
c      = lerp(c, (1, 1, 0), yellow * w * stdDev)      // saturated overbright colours drift to yellow...
c      = saturate(c + w*w * (1 - c))                  // ...then to white
```
This produces the hot cores PS2 lights have (red goes orange, then yellow, then white at the centre while
the bloom halo keeps the colour).

## Output (`post.fx`)

`SRGBOut` (exact sRGB encode: 12.92 below 0.0031308, else 1.055 x^(1/2.4) - 0.055), then a 16x16x16 colour
key LUT, lerped between two keys by time of day. Night keys measured from the install: mild S-curve
(0.20 -> ~0.14, 0.47 -> ~0.45, 0.73 -> ~0.77) with cool shadows (blue +0.03..0.08 at 0.2) and neutral
highlights. PS2Light uses an analytic grade with that shape, not the LUT.

## Night sky values (Indar sky XML)

Moon colour (53, 151, 255) at brightness 2.8; shadows opacity 0.5; fog colour (240, 120, 50) density 0.0015,
gradient 0.004, floor 200; haze distance 1075, strength 0.5; dome EV compensation -0.5 at night.
