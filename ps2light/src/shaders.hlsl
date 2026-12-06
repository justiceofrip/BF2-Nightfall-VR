// PS2Light post-processing shaders (D3D9, vs_3_0 / ps_3_0).
// The maths follows PlanetSide 2's own post chain (see PS2_RESEARCH.md): thresholdless energy-preserving
// bloom down to 1/128, the log-luma ToneCurve, OverbrightColorEffects, exact sRGB out, then a night grade.

float4 g_texel   : register(c0);   // xy = 1/sourceSize, zw = sourceSize
float4 g_params  : register(c1);   // pass-specific
float4 g_params2 : register(c2);   // pass-specific
float4 g_halfpix : register(c3);   // xy = -1/destSize (D3D9 half-pixel offset in clip space)
float4 g_params3 : register(c4);   // pass-specific
float4 g_params4 : register(c5);   // pass-specific

sampler2D s0 : register(s0);
sampler2D s1 : register(s1);

struct VSOut { float4 pos : POSITION; float2 uv : TEXCOORD0; };

VSOut vs_fullscreen(float4 pos : POSITION, float2 uv : TEXCOORD0)
{
    VSOut o;
    o.pos = float4(pos.xy + g_halfpix.xy * float2(1, -1), 0, 1);
    o.uv = uv;
    return o;
}

static const float3 LUMA = float3(0.299, 0.587, 0.114);   // PS2 MathUtil.fxh::Luma

float Max3(float3 c) { return max(c.r, max(c.g, c.b)); }

// BF2 renders display-referred values; bring them into linear, exposed PS2 units.
// g_params.x = exposure (1/WhitePoint equivalent), g_params.y = decode gamma, g_params.z = clamp
float3 SceneToLinear(float3 c, float exposure, float gamma)
{
    // Guard against FP16 NaN, Inf, or negative outputs from stock BF2 shaders:
    c = (c > 0.0 && c < 65000.0) ? c : 0.0;
    return pow(c, gamma) * exposure;
}

// ---- first bloom stage: scene -> 1/2, 4 bilinear taps (a 4x4 box), linearised per tap
float4 ps_bloom_prep(float2 uv : TEXCOORD0) : COLOR
{
    float2 t = g_texel.xy;
    float3 s = 0;
    s += min(SceneToLinear(tex2D(s0, uv + t * float2(-1, -1)).rgb, g_params.x, g_params.y), g_params.z);
    s += min(SceneToLinear(tex2D(s0, uv + t * float2( 1, -1)).rgb, g_params.x, g_params.y), g_params.z);
    s += min(SceneToLinear(tex2D(s0, uv + t * float2(-1,  1)).rgb, g_params.x, g_params.y), g_params.z);
    s += min(SceneToLinear(tex2D(s0, uv + t * float2( 1,  1)).rgb, g_params.x, g_params.y), g_params.z);
    return float4(s * 0.25, 1);
}

// ---- BloomBlur: 4 bilinear taps one source texel out (box downsample)
float4 ps_box4(float2 uv : TEXCOORD0) : COLOR
{
    float2 t = g_texel.xy;
    float3 s = tex2D(s0, uv + t * float2(-1, -1)).rgb + tex2D(s0, uv + t * float2(1, -1)).rgb
             + tex2D(s0, uv + t * float2(-1, 1)).rgb + tex2D(s0, uv + t * float2(1, 1)).rgb;
    return float4(s * 0.25, 1);
}

// ---- SevenTapGaussian, separable. g_params.xy = direction in texels
float4 ps_gauss7(float2 uv : TEXCOORD0) : COLOR
{
    float2 d = g_params.xy * g_texel.xy;
    float3 s = tex2D(s0, uv).rgb * (20.0 / 64);
    s += (tex2D(s0, uv + d).rgb + tex2D(s0, uv - d).rgb) * (15.0 / 64);
    s += (tex2D(s0, uv + d * 2).rgb + tex2D(s0, uv - d * 2).rgb) * (6.0 / 64);
    s += (tex2D(s0, uv + d * 3).rgb + tex2D(s0, uv - d * 3).rgb) * (1.0 / 64);
    return float4(s, 1);
}

// ---- Blur (upsample): 4 bilinear taps half a source texel out; drawn additively into the next level
float4 ps_up4(float2 uv : TEXCOORD0) : COLOR
{
    float2 t = g_texel.xy * 0.5;
    float3 s = tex2D(s0, uv + t * float2(-1, -1)).rgb + tex2D(s0, uv + t * float2(1, -1)).rgb
             + tex2D(s0, uv + t * float2(-1, 1)).rgb + tex2D(s0, uv + t * float2(1, 1)).rgb;
    return float4(s * 0.25, 1);
}

// ---- plain copy (HDR target -> backbuffer for frames that are not 3D, e.g. menus)
float4 ps_copy(float2 uv : TEXCOORD0) : COLOR
{
    return float4(tex2D(s0, uv).rgb, 1);
}

// ---- PS2 ToneMap.fxh::ToneCurve (on luma, colour ratio kept). Returns x for the overbright step.
float3 ToneCurve(float3 c, out float x)
{
    float L = max(dot(c, LUMA), 1e-6);
    x = 0.4 * log2(L);
    float k = x >= 0 ? 4.5 : 3.0;
    float ax = abs(x);
    float y = sign(x) * ax / pow(1 + pow(ax, k), 1 / k);
    return saturate(c * (0.5 + 0.5 * y) / L);
}

// ---- PS2 tonemap.fx::OverbrightColorEffects
float3 Overbright(float3 c, float x)
{
    float w = saturate(x);
    float avg = dot(c, 1.0 / 3);
    float3 dv = c - avg;
    float stdDev = 1.5 * dot(dv, dv);
    float yellowness = dot(c, float3(0.28, 0.22, -0.5)) + 0.5;
    c = lerp(c, float3(1, 1, 0), yellowness * w * stdDev);
    return saturate(c + w * w * (1 - c));
}

float3 SRGBOut(float3 c)
{
    c = saturate(c);
    return c <= 0.0031308 ? c * 12.92 : 1.055 * pow(c, 1 / 2.4) - 0.055;
}

// ---- composite: scene + bloom (energy preserving) -> ToneCurve -> Overbright -> sRGB -> grade
// s0 = scene (full res, display-referred), s1 = bloom sum (1/4 res, linear exposed)
// g_params : x = exposure, y = decode gamma, z = bloom strength, w = 1/stages
// g_params2: x = CA scale (bloom texels), y = vignette, z = grade amount, w = overbright on/off
// g_params3: xyz = shadow tint (sRGB units), w = contrast
// g_params4: xy = bloom texel size, z = debug view, w = aspect (w / (w + h))
float4 ps_composite(float2 uv : TEXCOORD0) : COLOR
{
    float3 scene = SceneToLinear(tex2D(s0, uv).rgb, g_params.x, g_params.y);

    // CA-Bloom: red sampled further out, blue further in (PS2 bloom.fx)
    float2 grad = uv * 2 - 1;
    float ca = dot(grad, grad) * g_params4.x * g_params2.x;
    float3 bOut = tex2D(s1, lerp(uv, 0.5, -ca)).rgb;
    float3 bIn  = tex2D(s1, lerp(uv, 0.5,  ca)).rgb;
    float3 bloom = bOut * float3(1, 0.5, 0) + bIn * float3(0, 0.5, 1);
    bloom *= g_params.w;

    if (g_params4.z > 2.5)                                                         // debug: INTZ scene depth
    {
        float d = tex2D(s1, uv).r;
        // Nonlinear hardware depth is clustered near 1.0; remap ~[0.90..1.0] into visible contrast + cyan sky
        float vis = saturate(1.0 - pow(saturate(d), 48.0));
        return d > 0.9999 ? float4(0.0, 0.25, 0.4, 1) : float4(vis, vis, vis, 1);
    }
    if (g_params4.z > 0.5 && g_params4.z < 1.5) return float4(SRGBOut(bloom), 1);   // debug: bloom only
    if (g_params4.z > 1.5)                                                         // debug: over-range
    {
        float m = Max3(tex2D(s0, uv).rgb);
        return m > 1.001 ? float4(1, 0, 1, 1) : float4(tex2D(s0, uv).rgb * 0.5, 1);
    }

    float s = g_params.z;
    float3 c = scene * (1 - s * (1 - exp(-Max3(scene)))) + bloom * s;

    // lens vignette (PS2 tonemap.fx LensVignette shape)
    float2 a = float2(g_params4.w, 1 - g_params4.w);
    float2 p = grad * a;
    c *= 1 - g_params2.y * saturate(dot(p, p) / dot(a, a));

    float x;
    c = ToneCurve(c, x);
    // PS2 starts the overbright drift at exposed luma 1; BF2 content is authored LDR, so its ordinary
    // bright surfaces land there too. Start it at BF2's display white (= exposure) so only real
    // over-range light (fires, lamps, stacked glows) turns yellow/white.
    if (g_params2.w > 0.5) c = Overbright(c, x - 0.4 * log2(max(g_params.x, 1e-3)));
    c = SRGBOut(c);

    // night grade (shape measured from PS2's night colour keys): S-curve + cool shadows
    float3 sc = c * c * (3 - 2 * c);
    float3 g = lerp(c, sc, g_params3.w);
    float lum = dot(g, LUMA);
    float shadowW = saturate(lum * (1 - lum) * (1 - lum) * 6.75);
    g += g_params3.xyz * shadowW;
    c = lerp(c, g, g_params2.z);
    return float4(saturate(c), 1);
}

// ---- INTZ screen-space deferred vehicle SpotLights + PS2 atmospheric exponential height fog
// Runs directly over the MSAA FP16 scene target with premultiplied alpha blend (ONE / INVSRCALPHA):
//   RGB = deferred spotlight illumination + volumetric beam scatter + fogColor * fogAmt
//   A   = fogAmt  (0 where clear -> pure additive headlights with 100% MSAA preservation!)
// s0 = resolved HDR scene color (albedo estimation), s1 = INTZ hardware depth (point-sampled)
// c1 = (camPos.xyz, spotCount)
// c2 = (fogDensity, fogBaseY, fogHeightFalloff, fogMaxOpacity)
// c3 = (fogColor.rgb, volScatterStrength)
// c6..c9   = row_major invViewProj
// c12..c59 = up to 16 spotlights x 3 float4s (forward headlights + rear brake-light ground spill + 1P taclight):
//   [i*3+0] = (origin.xyz, invRange)
//   [i*3+1] = (dir.xyz,    cosOuter)
//   [i*3+2] = (color.rgb,  cosInner)
row_major float4x4 g_invVP : register(c6);
float4 g_spots[48]         : register(c12);

float3 ReconstructWorldPos(float2 uv, out float depth)
{
    depth = tex2D(s1, uv).r;
    float4 clip = float4(uv.x * 2.0 - 1.0, 1.0 - uv.y * 2.0, depth, 1.0);
    float4 worldH = mul(clip, g_invVP);
    return worldH.xyz / max(abs(worldH.w), 1e-5) * (worldH.w >= 0 ? 1.0 : -1.0);
}

float4 ps_deferred_lights(float2 uv : TEXCOORD0) : COLOR
{
    float d;
    float3 worldPos = ReconstructWorldPos(uv, d);
    bool isSky = (d >= 0.99985);

    float3 camPos = g_params.xyz;
    int spotCount = (int)(g_params.w + 0.5);

    float3 viewVec = worldPos - camPos;
    float viewDist = isSky ? 180.0 : length(viewVec);
    float3 Vray = viewVec / max(length(viewVec), 1e-4); // cam -> pixel
    float3 V = -Vray;                                   // pixel -> cam

    // Quantization-proof 5-tap min-slope world normal reconstruction (eliminates 24-bit D24S8
    // horizontal zebra-banding / pixelation on grazing roads while keeping building corners sharp!).
    float3 N = float3(0, 1, 0);
    if (!isSky && spotCount > 0)
    {
        float2 stepUV = g_texel.xy * clamp(1.5 + viewDist * 0.08, 1.5, 5.0);
        float dL, dR, dU, dD;
        float3 pL = ReconstructWorldPos(uv - float2(stepUV.x, 0), dL);
        float3 pR = ReconstructWorldPos(uv + float2(stepUV.x, 0), dR);
        float3 pU = ReconstructWorldPos(uv - float2(0, stepUV.y), dU);
        float3 pD = ReconstructWorldPos(uv + float2(0, stepUV.y), dD);
        float3 dx = (abs(dR - d) < abs(d - dL)) ? (pR - worldPos) : (worldPos - pL);
        float3 dy = (abs(dD - d) < abs(d - dU)) ? (pD - worldPos) : (worldPos - pU);
        float3 cr = cross(dy, dx);
        float crLen = length(cr);
        if (crLen > 1e-5)
        {
            N = cr / crLen;
            if (dot(N, V) < 0) N = -N;
        }
        // Smooth flat-ground normals at all distances so grazing headlights stay glass-smooth from every camera angle,
        // while vertical walls/vehicles/props (N.y < 0.6) keep full crisp directional shading!
        float flatGround = smoothstep(0.60, 0.90, N.y);
        N = normalize(lerp(N, float3(0, 1, 0), flatGround * 0.90));
    }

    // Estimate surface albedo from the night-lit scene so colored walls/roads/tanks keep their hue
    // under the headlight beam while pitch-black shadowed asphalt still illuminates cleanly.
    float3 rawScene = tex2D(s0, uv).rgb;
    float3 sceneCol = (rawScene > 0.0 && rawScene < 65000.0) ? rawScene : 0.0;
    float3 albedo = lerp(float3(0.32, 0.33, 0.35), saturate(sceneCol * 2.0), 0.50);

    float3 spotAccum = 0;
    float3 volAccum = 0;
    float volStrength = g_halfpix.w; // c3.w

    [loop]
    for (int i = 0; i < 16; i++)
    {
        if (i >= spotCount) break;
        float4 L0 = g_spots[i * 3 + 0];
        float4 L1 = g_spots[i * 3 + 1];
        float4 L2 = g_spots[i * 3 + 2];

        // Build spotlight local tangent basis for PS2 headlight-gel / tactical flashlight shaping
        float3 upRef = abs(L1.y) > 0.95 ? float3(1, 0, 0) : float3(0, 1, 0);
        float3 sRight = normalize(cross(upRef, L1.xyz));
        float3 sUp = cross(L1.xyz, sRight);
        bool isRound = (L2.w < 0.0);
        float cosIn = abs(L2.w);

        // 1) Surface illumination (skip sky dome)
        if (!isSky)
        {
            float3 toPix = worldPos - L0.xyz;
            float dist = length(toPix);
            float coef = saturate(1.0 - dist * L0.w);
            if (coef > 0.0)
            {
                float3 Ldir = toPix / max(dist, 1e-4);
                float cosAng = dot(Ldir, L1.xyz);
                float spotAtt = smoothstep(L1.w, cosIn, cosAng);
                spotAtt *= pow(max(spotAtt, 1e-6), 0.35);
                if (spotAtt > 0.0)
                {
                    float uGel = dot(Ldir, sRight);
                    float vGel = dot(Ldir, sUp);
                    float gel;
                    if (isRound)
                    {
                        // Circular Cree tactical weapon-light lens: hot central beam + smooth circular spill
                        gel = 0.85 + 0.35 * exp(-(uGel * uGel + vGel * vGel) * 26.0);
                    }
                    else
                    {
                        // PS2 Gel_Headlight automotive shaping: smooth upper horizon fade + twin-beam road lobes
                        float topCut = smoothstep(0.28, -0.06, vGel);
                        float twinLobe = 0.82 + 0.26 * exp(-pow((abs(uGel) - 0.13) * 4.5, 2.0));
                        gel = topCut * twinLobe;
                    }

                    // Pure smooth PS2 Lighting.fxh falloff + wrap bounce (no high-freq depth-normal specular!)
                    float radAtt = coef * coef;
                    float nl = dot(N, -Ldir);
                    float w = saturate(0.5 - 0.5 * nl);
                    float w2 = w * w;
                    float diff = saturate(nl) + w2 * w2 * 0.02533;
                    // Smooth grazing floor so flat asphalt stays silky-smooth while walls/backfaces still shade properly
                    float shaded = lerp(0.45 * saturate(nl + 0.65), diff, 0.72);
                    spotAccum += L2.rgb * (radAtt * spotAtt * gel * shaded) * albedo;
                }
            }
        }

        // 2) Smooth analytical volumetric beam air-scatter (continuous depth fade: zero hard arc on road!)
        if (volStrength > 0.0001)
        {
            float3 oc = L0.xyz - camPos;
            float tMid = clamp(dot(oc + L1.xyz * (isRound ? 5.5 : 10.0), Vray), 1.5, 55.0);
            [unroll]
            for (int k = 0; k < 2; k++)
            {
                float tk = (k == 0) ? (tMid * 0.55) : tMid;
                float depthFade = smoothstep(tk - 3.5, tk + 9.5, viewDist);
                if (depthFade > 0.001)
                {
                    float3 sp = camPos + Vray * tk;
                    float3 toS = sp - L0.xyz;
                    float sd = length(toS);
                    float sc = saturate(1.0 - sd * L0.w * 1.45);
                    if (sc > 0.0)
                    {
                        float3 sdir = toS / max(sd, 1e-4);
                        float cone = smoothstep(L1.w, cosIn, dot(sdir, L1.xyz));
                        float topC = isRound ? 1.0 : smoothstep(0.28, -0.06, dot(sdir, sUp));
                        float nearFade = saturate(sd * 0.35) * smoothstep(isRound ? 1.2 : 2.0, isRound ? 6.0 : 10.0, tk);
                        volAccum += L2.rgb * (sc * sc * cone * topC * nearFade * depthFade * volStrength * (isRound ? 0.32 : 0.5));
                    }
                }
            }
        }
    }

    // 3) PlanetSide 2 atmospheric exponential height fog (C1-smooth near ramp: zero 12m ring on road!)
    float fogAmt = 0.0;
    float3 fogCol = g_halfpix.rgb; // c3.rgb
    if (!isSky && g_params2.w > 0.001 && g_params2.x > 0.0)
    {
        float hAbove = max(worldPos.y - g_params2.y, 0.0);
        float hFactor = exp(-hAbove * g_params2.z);
        float nearRamp = smoothstep(4.0, 52.0, viewDist);
        fogAmt = nearRamp * saturate(1.0 - exp(-viewDist * g_params2.x * (0.30 + 0.70 * hFactor))) * g_params2.w;
    }

    // Premultiplied output for SRCBLEND=ONE, DESTBLEND=INVSRCALPHA:
    //   final = (spotAccum + volAccum + fogCol * fogAmt) + scene * (1 - fogAmt)
    return float4(spotAccum + volAccum + fogCol * fogAmt, fogAmt);
}

// ---- Engine-native 3D INTZ-occluded physical glass headlamps & ruby-red brake lights
// Rendered directly from each occupied vehicle's live world matrix (zero BF2 frustum/LOD pop-in!).
row_major float4x4 g_lampVP : register(c0);

struct LampVSOut
{
    float4 pos  : POSITION;
    float4 uv   : TEXCOORD0; // xy = local [-1,1], z = kind (0=headlight, 1=brake), w = facing dot
    float4 clip : TEXCOORD1;
};

LampVSOut vs_lamp3d(float4 pos : POSITION, float4 uv : TEXCOORD0)
{
    LampVSOut o;
    o.pos = mul(pos, g_lampVP);
    o.uv = uv;
    o.clip = o.pos;
    return o;
}

float4 ps_lamp3d(LampVSOut i) : COLOR
{
    // Exact linear-meter INTZ occlusion against scene depth (s0) so lamps hide behind hulls/walls
    float invW = 1.0 / max(i.clip.w, 1e-5);
    float2 ndc = i.clip.xy * invW;
    float2 suv = float2(ndc.x * 0.5 + 0.5, 0.5 - ndc.y * 0.5) + g_texel.xy * 0.5;
    float myZ = i.clip.z * invW;
    float sceneZ = tex2D(s0, suv).r;
    float myDist = 0.041 / max(1.000045 - myZ, 1e-5);
    float scDist = 0.041 / max(1.000045 - sceneZ, 1e-5);
    float vis = saturate((scDist + 0.18 - myDist) * 5.0);
    if (vis <= 0.01) discard;

    float2 p = i.uv.xy;
    float kind = i.uv.z;
    float face = smoothstep(0.05, 0.45, i.uv.w);

    if (kind >= 4.5)
    {
        // Milsim / PS2-style crisp aviation navigation LEDs (5=starboard green, 6=port red, 7=tail white/red strobe)
        float r = length(p);
        float rim = smoothstep(1.0, 0.35, r);
        if (rim <= 0.01) discard;
        float core = exp(-r * r * 5.0);
        float3 baseCol = (kind < 5.5) ? float3(0.15, 2.8, 0.45)
                       : (kind < 6.5) ? float3(3.2, 0.18, 0.08)
                                      : float3(3.8, 3.6, 3.2);
        float3 col = lerp(baseCol, float3(5.5, 5.5, 5.5), core * 0.65);
        return float4(col, rim * vis);
    }
    else if (kind >= 1.5)
    {
        // 1:1 PlanetSide 2 beam_mask_tracer ribbon (u in [0..1] tail->head, v in [-1..1] across width, w = intensity)
        float u = saturate(p.x);
        float v = p.y;
        float core = exp(-(v * v) * 18.0);
        float aura = exp(-(v * v) * 3.8) * 0.36;
        float radial = core + aura;
        // Clean bullet-nose tip at u=1, smooth razor taper to 0 at u=0 tail
        float nose = smoothstep(1.0, 0.90, u);
        float tail = pow(u, 1.35);
        float mask = radial * nose * tail * i.uv.w * vis;
        if (mask <= 0.004) discard;
        float hot = exp(-pow((u - 0.92) / 0.16, 2.0)) * core;
        float3 bodyCol, tailCol, tipCol;
        if (kind < 2.5)
        {   // US / Allied NATO: warm incandescent amber-gold tracer streak
            tipCol  = float3(5.8, 5.4, 4.2);
            bodyCol = float3(4.5, 2.35, 0.42);
            tailCol = float3(3.0, 0.72, 0.08);
        }
        else if (kind < 3.5)
        {   // MEC / East: realistic warm incandescent crimson-red tracer streak (no neon green!)
            tipCol  = float3(5.8, 4.8, 3.6);
            bodyCol = float3(4.4, 1.15, 0.18);
            tailCol = float3(2.8, 0.20, 0.04);
        }
        else
        {   // 25mm APC autocannon / tank: heavy molten-gold bolt
            tipCol  = float3(6.8, 6.2, 4.6);
            bodyCol = float3(5.0, 2.8, 0.55);
            tailCol = float3(3.4, 0.75, 0.08);
        }
        float3 col = lerp(tailCol, bodyCol, saturate(u * 1.4));
        col = lerp(col, tipCol, saturate(hot));
        return float4(col * mask, 0.0);
    }
    else if (kind < 0.5)
    {
        // Circular fluted warm-halogen automotive headlamp lens with incandescent filament hotspot
        float r = length(p);
        float rim = smoothstep(1.0, 0.72, r);
        if (rim <= 0.01) discard;
        float core = exp(-r * r * 3.8);
        float flutes = 0.90 + 0.10 * cos(p.x * 22.0);
        float3 col = lerp(float3(1.8, 1.45, 0.95), float3(6.5, 5.8, 4.4), core) * flutes * (0.55 + 0.45 * face);
        return float4(col, rim * vis);
    }
    else
    {
        // Rounded-rectangle ruby-red LED/incandescent brake-light lens
        float2 q = abs(p);
        float sd = length(max(q - float2(0.55, 0.40), 0.0)) + min(max(q.x - 0.55, q.y - 0.40), 0.0);
        float rim = smoothstep(0.45, 0.18, sd);
        if (rim <= 0.01) discard;
        float core = exp(-dot(p * float2(0.85, 1.25), p * float2(0.85, 1.25)) * 2.2);
        float3 col = lerp(float3(1.6, 0.08, 0.04), float3(4.8, 0.32, 0.14), core) * (0.55 + 0.45 * face);
        return float4(col, rim * vis);
    }
}
