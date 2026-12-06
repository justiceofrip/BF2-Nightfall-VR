# Karkand: Nightfall

A night version of Strike at Karkand for Battlefield 2 1.5, built around what makes PlanetSide 2 look good
at night: many small, hot light sources (street lamps, fires, vehicle lights, tracers, muzzle flashes)
against a dark, readable moonlit base.

Installed at `G:\Battlefield 2\mods\bf2\Levels\Karkand_Nightfall\`. No stock files are modified.

## Play

Singleplayer → Instant Battle → **Karkand: Nightfall - 16**. It also appears for 16/32/64-player
Conquest and 16-player Co-op.

Mission: US forces push north from a gas-station firebase under illumination flares to take
Hotel_Lanterns, Blackout_Square and Red_Market from MEC.

**Restart BF2 after playing Nightfall** before playing other maps. Tracer and muzzle-flash light
changes, and vehicle head/tail lights, are applied to shared weapon and vehicle templates, so they
stay active for the rest of that game session.

## What's in it

| Feature | How |
|---|---|
| Moonlit night | Custom 4096×1024 star/Milky Way sky with a moon, dark blue fog, terrain/static/dynamic light colours retuned. Moonlight is mostly sky fill, so baked shadows stay soft. |
| Street lamps | Sodium glow (hot core + wide halo) on every lamp; real dynamic light on lamps spaced ≥22 m apart. |
| Fires | Burning dumpsters and car wrecks with ember sprites, sparks and steady warm light. |
| Firebase | Fluorescent canopy tubes, floodlight, blue IR strobes. |
| City | Neon over market stalls, lit bus shelters/phone booths, red aviation beacons on tall buildings, MEC red perimeter lamps. |
| Objectives | Teal mote columns over each control point; illumination flares drifting down overhead; flak over the north. |
| Vehicles | Headlight glows + two light pools projected ahead; red tail lights (Humvee, Vodnik, BTR-90, LAV-25, T-90, M1A2). |
| Combat | Every machine-gun round is a tracer carrying a small hot light; rifles every 3rd round; muzzle-flash and explosion lights enabled and enlarged. |

## Rebuild

```powershell
<venv>\Scripts\python.exe -I nightfall\tools\build_nightfall.py --assets <dir with nf_sky.dds>
```

Options: `--no-vehicles`, `--no-combat`, `--game "G:\Battlefield 2"`.
`gen_sky.py <out>` regenerates the sky (~30 s). Close BF2 before rebuilding (it locks the level zips).

## Refractor notes learned along the way

- Particle graphs (`transparencyGraph`, `sizeGraph`, …) are cubic polynomials over particle age,
  `a/b/c/d = a·t³ + b·t² + c·t + d`, not keyframes. `0/0/0/1` is constant 1.
- Additive glow textures must be premultiplied (colour fades to black at the edge); the sun/moon flare
  shader ignores alpha.
- Steady glows need many overlapping particles that fade in and out, or the brightness steps as
  particles are replaced.
- `Lightmanager.maxLightsPerTerrainPatch / maxLightsPerStaticMesh / maxLightsPerBundledMesh /
  maxLightsPerSkinnedMesh` and `Lightmanager.lightCullDistance` exist; low caps make dense lights
  blink as the engine re-chooses which ones each object gets.
- The terrain shader doubles the sun term (`2·lightmap·sunColor + GI`).
- Texture quality Low/Medium drops the top 2/1 mip levels of every texture, particle textures included.
  A 128 px glow loads as 32×32 on Low and, stretched over a big sprite, shows facets and box edges, so
  the effect textures are 512 px (still 128 on Low) and fade to exactly zero with zero slope at the edge.
- All particles share one draw (ONE/ONE, `Particles.fx` AdditiveHigh); additive particle fog only
  darkens (`rgb * fog`), it never adds the fog colour.

## Limits (and what would lift them)

BF2's renderer has no bloom or HDR, and lights each object with a capped number of point lights.
PS2Light (`../ps2light`, installed as `dinput8.dll`) adds the PlanetSide 2 side engine-wide:

- the scene is drawn into an FP16 target; PS2's bloom, tone curve, overbright and night grade run
  right before the HUD (the HUD stays crisp)
- BF2's per-light additive passes and glow sprites are re-issued (`lightGain`, `glowGain`) so lights
  really go above white, and the terrain reads an FP16 copy of its light buffer so ground pools do too

- BF2's own light shaders get PS2's falloff `saturate(1 - d/R)^2` instead of BF2's `1 - (d/R)^2`
  plateau: PS2Light rewrites the falloff in the shader source as BF2 compiles it (both d3dx versions
  BF2 uses, every #include), so lights have hot cores that drop off fast. No game file is changed;
  the compiled shaders go to `Documents\Battlefield 2\mods\<mod>\cache_ps2light_v3` and the stock
  cache is left alone (`shaderPatch=0` in the ini turns it off).

- soft particles, as PS2's `SpriteParticleEmitter` does them: every particle fades as it reaches the surface
  behind it, `saturate((scene depth - particle depth) / particle size)`. PS2Light copies BF2's MSAA depth
  buffer into an INTZ texture (RESZ resolve) right before particles draw, and the compile-time rewrite gives
  `Particles.fx` the fade (`softParticles` in the ini). Glows no longer show a hard line where they cut
  into ceilings, walls or the ground.
- light halos are what PS2 makes them: a small hot sprite core plus bloom, not big halo sprites

Still missing for a 1:1 match: PS2's wrap bounce (a faint back-face term on lit surfaces).

## VR

Built with BF2-VR in mind: glows are world-space sprites (correct in stereo), there are no screen-space
tricks, and the night is dark but readable. If it's too dark in the headset, raise
`terrain.GIColor` / `Lightmanager.staticSkyColor` in `sky_con()` and rebuild.
