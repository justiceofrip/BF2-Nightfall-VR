"""Refractor 2 object templates for Nightfall: glow sprites, beacons, flares, lights.

Everything here is plain .con text that the level runs at load time; no editor needed.
"""

TEX = "Levels\\Karkand_Nightfall\\Nightfall\\"


def poly(keys):
    """Refractor particle graphs are cubic polynomials over normalised age t in [0,1], written as
    a/b/c/d = a*t^3 + b*t^2 + c*t + d (stock: 0/0/0/1 is constant 1, 0/-1/1/0 is t - t^2).
    Effects here are designed as four keyframes at t = 0, 1/3, 2/3, 1; fit the exact cubic through them."""
    k = [float(v) for v in keys]
    if max(k) == min(k):
        return (0.0, 0.0, 0.0, k[0])
    t = [0.0, 1 / 3, 2 / 3, 1.0]
    m = [[ti ** 3, ti ** 2, ti, 1.0] for ti in t]
    # 4x4 solve (Gaussian elimination, tiny and dependency-free)
    a = [row[:] + [kv] for row, kv in zip(m, k)]
    for c in range(4):
        piv = max(range(c, 4), key=lambda r: abs(a[r][c]))
        a[c], a[piv] = a[piv], a[c]
        for r in range(4):
            if r != c:
                f = a[r][c] / a[c][c]
                a[r] = [x - f * y for x, y in zip(a[r], a[c])]
    return tuple(round(a[i][4] / a[i][i], 4) + 0.0 for i in range(4))


def sprite(name, *, tex="nf_glow", color=(1, 1, 1), color2=None, size=1.0, ttl=0.5, freq=8.0,
           alpha=0.25, alpha_graph=None, size_graph=None, speed=0.0, direction=(0, 1, 0), gravity=0.0,
           emit_range=(0, 0, 0), emit_radius=(0, 0, 0), wind=0.0, random_size=0.0, random_speed=0.0,
           random_dir=(0, 0, 0), air_res=0.0, prewarm=1.0, random_ttl=0.0, rot_speed=0.0, random_rot=0,
           local=False, align_speed=False, emit_time=0.0, static=None):
    c2 = color2 or color
    if alpha_graph is None and speed == 0 and not emit_range[0] and not emit_range[1]:
        # Steady glow: overlapping particles fading in and out (cubic 4.5p*t*(1-t), mean 0.75p).
        # Moving attachments (local=True, e.g. vehicle lights) use a shorter lifetime so particles
        # stay tightly locked to the moving parent.
        alive_old = max(ttl * freq, 1.0)
        ttl, freq, random_ttl = (0.25, 20.0, 0.0) if local else (1.2, 10.0, 0.0)
        peak = alpha * alive_old / (ttl * freq * 0.75)
        ag = (0.0, peak, peak, 0.0)
        prewarm = max(prewarm, 0.5 if local else 2.0)
    else:
        ag = alpha_graph or (alpha, alpha, alpha, alpha)
    sg = size_graph or (1, 1, 1, 1)
    f = lambda t: "/".join(f"{v:g}" for v in t)
    rng = lambda v: f"CRD_UNIFORM/{v:g}/0/0" if v else "CRD_NONE/0/0/0"
    return f"""
ObjectTemplate.create SpriteParticleSystem {name}
ObjectTemplate.createdInEditor 1
ObjectTemplate.showInFirstPerson 1
ObjectTemplate.showInThirdPerson 1
ObjectTemplate.emitPrio High
ObjectTemplate.lodDistance High
ObjectTemplate.qualityLevel Low
ObjectTemplate.emitterType Standard
ObjectTemplate.isLocalSystem {1 if local else 0}
ObjectTemplate.emitRadius {f(emit_radius)}
ObjectTemplate.emitRangeX {rng(emit_range[0])}
ObjectTemplate.emitRangeY {rng(emit_range[1])}
ObjectTemplate.emitRangeZ {rng(emit_range[2])}
ObjectTemplate.randomRadialDirection 0
ObjectTemplate.radialDirection 0
ObjectTemplate.emitFrequency {freq:g}
ObjectTemplate.preWarmTime {prewarm:g}
ObjectTemplate.emitTime {emit_time:g}
ObjectTemplate.emitDelay 0
ObjectTemplate.isLooping 0
ObjectTemplate.emitSpeed {speed:g}
ObjectTemplate.emitDirection {f(direction)}
ObjectTemplate.timeToLive {ttl:g}
ObjectTemplate.randomTimeToLive {random_ttl:g}
ObjectTemplate.windAffectionFactor {wind:g}
ObjectTemplate.forceToWaterSurface 0
ObjectTemplate.rotationGraph 0/0/0/1
ObjectTemplate.alignRotationToSpeed {1 if align_speed else 0}
ObjectTemplate.transparencyGraph {f(poly(ag))}
ObjectTemplate.gravity {gravity:g}
ObjectTemplate.gravityGraph 0/0/0/1
ObjectTemplate.airResistanceGraph 0/0/0/1
ObjectTemplate.emitSpeedGraph 0/0/0/1
ObjectTemplate.randomSpeed {random_speed:g}
ObjectTemplate.randomDirectionAngle {f(random_dir)}
ObjectTemplate.airResistance {air_res:g}
ObjectTemplate.collisionEnable 0
ObjectTemplate.randomSize {random_size:g}
ObjectTemplate.particleMaxSize {size:g}
ObjectTemplate.sizeGraph {f(poly(sg))}
ObjectTemplate.randomIntensity 0
ObjectTemplate.lightMapIntensityOffset 0
ObjectTemplate.lightAffectionFactor 0
ObjectTemplate.color1 {f(color)}
ObjectTemplate.color2 {f(c2)}
ObjectTemplate.colorBlendGraph 0/0/1/0
ObjectTemplate.alphaCull 0.002
ObjectTemplate.isStaticSystem {1 if (not local if static is None else static) else 0}
ObjectTemplate.particleType Additive
ObjectTemplate.drawOrder Back
ObjectTemplate.randomRotation {random_rot}
ObjectTemplate.randomRotationSpeed 0
ObjectTemplate.rotationSpeed {rot_speed:g}
ObjectTemplate.pivotOffset 0/0
ObjectTemplate.selfShadowIntensity 0
ObjectTemplate.textureName {TEX}{tex}
ObjectTemplate.animationEnable 0
"""


def effect_bundle(name, children):
    adds = "\n".join(f"ObjectTemplate.addTemplate {c}" for c in children)
    return f"""
ObjectTemplate.create EffectBundle {name}
ObjectTemplate.createdInEditor 1
ObjectTemplate.floaterMod 0
ObjectTemplate.hasMobilePhysics 0
{adds}
ObjectTemplate.setStartOnEffects 0
ObjectTemplate.setStopOnEffects 0
ObjectTemplate.timeToLive CRD_NONE/-1/0/0
ObjectTemplate.randomAgeFactor CRD_NONE/1/0/0
ObjectTemplate.startAtCreation 1
ObjectTemplate.speedFromPhysics 0
"""


def light(name, color, r1, r2, intensity, flicker=0.0, affecting_type=0, enabled=1):
    return f"""
ObjectTemplate.create LightSource {name}
ObjectTemplate.createNotInGrid 1
ObjectTemplate.createdInEditor 1
ObjectTemplate.lightType Point
ObjectTemplate.isDynamic 1
ObjectTemplate.castsStaticShadow 0
ObjectTemplate.castsDynamicShadow 0
ObjectTemplate.selfLights 1
ObjectTemplate.selfShadows 0
ObjectTemplate.supportsPerVertex 1
ObjectTemplate.supportsPerPixel 1
ObjectTemplate.supportsGlow 0
ObjectTemplate.supportsEmitter 0
ObjectTemplate.affectLightmappedObjects 1
ObjectTemplate.affectingType {affecting_type}
ObjectTemplate.attenuationRange1 {r1:g}
ObjectTemplate.attenuationRange2 {r2:g}
ObjectTemplate.color {'/'.join(f'{c:g}' for c in color)}
ObjectTemplate.speccolor {'/'.join(f'{c:g}' for c in color)}
ObjectTemplate.HDRIntensity 1
ObjectTemplate.enabled {enabled}
ObjectTemplate.objectShadows 0
ObjectTemplate.shadowIntensity 0.85
ObjectTemplate.softness 0
ObjectTemplate.intensity {intensity:g}
ObjectTemplate.flicker {flicker:g}
ObjectTemplate.scale 1/1/1
"""


def bundle(name, children):
    adds = "\n".join(f"ObjectTemplate.addTemplate {c}" for c in children)
    return f"""
ObjectTemplate.create Bundle {name}
ObjectTemplate.createdInEditor 1
ObjectTemplate.floaterMod 0
ObjectTemplate.hasMobilePhysics 0
ObjectTemplate.hasCollisionPhysics 0
{adds}
"""


SODIUM = (1.0, 0.58, 0.22)
SODIUM_HOT = (1.0, 0.82, 0.55)
MEC_RED = (1.0, 0.10, 0.05)
US_BLUE = (0.25, 0.55, 1.0)
OBJ_TEAL = (0.25, 0.95, 0.90)
FLOOD_WHITE = (0.85, 0.92, 1.0)
FIRE = (1.0, 0.45, 0.12)


def templates():
    out = ["rem ==== Karkand: Nightfall object templates (generated) ===="]

    # ---- street lamps: tiny hot sodium bulb filament inside the lamp hood + strong warm amber light pool
    out += [sprite("nf_em_sodium_core", color=SODIUM_HOT, size=0.16, ttl=0.5, freq=8, alpha=0.38),
            effect_bundle("nf_e_sodium", ["nf_em_sodium_core"]),
            light("nf_l_sodium", SODIUM, 1.5, 16, 1.45),
            bundle("nf_lamp_sodium", ["nf_e_sodium", "nf_l_sodium"]),
            bundle("nf_lamp_glow", ["nf_e_sodium"])]  # glow only: BF2 applies few dynamic lights at once

    # ---- MEC red warning beacons (slow blink) with a red pulse of light
    out += [sprite("nf_em_red_blink", color=MEC_RED, size=0.9, ttl=0.55, freq=0.8, alpha_graph=(1, 1, 0.6, 0)),
            sprite("nf_em_red_haze", color=MEC_RED, size=1.3, ttl=0.55, freq=0.8, alpha_graph=(0.22, 0.22, 0.1, 0)),
            effect_bundle("nf_e_redbeacon", ["nf_em_red_blink", "nf_em_red_haze"]),
            bundle("nf_redbeacon", ["nf_e_redbeacon"])]  # blinking ground light read as flicker: sprite only

    # ---- US blue IR strobes (fast double-flash)
    out += [sprite("nf_em_blue_strobe", color=US_BLUE, size=1.1, ttl=0.12, freq=1.6, alpha_graph=(1, 1, 0.5, 0)),
            sprite("nf_em_blue_haze", color=US_BLUE, size=1.5, ttl=0.15, freq=1.6, alpha_graph=(0.25, 0.2, 0.05, 0)),
            effect_bundle("nf_e_bluestrobe", ["nf_em_blue_strobe", "nf_em_blue_haze"]),
            bundle("nf_bluestrobe", ["nf_e_bluestrobe"])]  # strobing ground light read as flicker: sprite only

    # ---- floodlights: compact lamp face inside the housing + strong real dynamic light
    out += [sprite("nf_em_flood_core", color=FLOOD_WHITE, size=0.28, ttl=0.5, freq=8, alpha=0.28),
            effect_bundle("nf_e_flood", ["nf_em_flood_core"]),
            light("nf_l_flood", FLOOD_WHITE, 3, 22, 1.5),
            bundle("nf_floodlight", ["nf_e_flood", "nf_l_flood"])]

    # ---- objective pillars: teal motes rising in a column over each capturable flag
    out += [sprite("nf_em_pillar_motes", tex="nf_glow", color=OBJ_TEAL, size=0.35, ttl=6.0, freq=9,
                   alpha_graph=(0, 0.9, 0.7, 0), speed=4.0, direction=(0, 1, 0), emit_range=(0.6, 0, 0.6),
                   random_speed=0.4, prewarm=6),
            sprite("nf_em_pillar_beam", tex="nf_streak", color=OBJ_TEAL, size=26.0, ttl=1.0, freq=4,
                   alpha=0.035, prewarm=1),
            sprite("nf_em_pillar_base", color=OBJ_TEAL, size=1.0, ttl=0.5, freq=8, alpha=0.08),
            effect_bundle("nf_e_pillar", ["nf_em_pillar_motes", "nf_em_pillar_beam", "nf_em_pillar_base"]),
            light("nf_l_teal", OBJ_TEAL, 2, 10, 0.9),
            bundle("nf_objective_pillar", ["nf_e_pillar", "nf_l_teal"])]

    # ---- illumination flares: a magnesium flare drifting down every ~20s, plus its glare halo
    for i, (period, drift) in enumerate([(19.0, 0.35), (23.0, 0.5), (29.0, 0.25)]):
        out += [sprite(f"nf_em_flare{i}_core", color=(1.0, 0.96, 0.86), size=1.4, ttl=16.0, freq=1.0 / period,
                       alpha_graph=(0.0, 1.0, 1.0, 0.0), speed=0.0, gravity=-2.3, air_res=0.85,
                       wind=drift, prewarm=period * 0.6),
                sprite(f"nf_em_flare{i}_glare", color=(1.0, 0.92, 0.78), size=22.0, ttl=16.0, freq=1.0 / period,
                       alpha_graph=(0.0, 0.18, 0.16, 0.0), speed=0.0, gravity=-2.3, air_res=0.85,
                       wind=drift, prewarm=period * 0.6),
                effect_bundle(f"nf_e_illumflare{i}", [f"nf_em_flare{i}_core", f"nf_em_flare{i}_glare"]),
                bundle(f"nf_illumflare{i}", [f"nf_e_illumflare{i}"])]

    # ---- burning barrels / trash fires: warm flicker core + flickering light (stock smoke via ambstat_fire)
    out += [sprite("nf_em_ember_core", tex="nf_flame", color=FIRE, color2=(1.0, 0.7, 0.3), size=1.4, ttl=0.35,
                   freq=14, alpha_graph=(0.0, 0.35, 0.25, 0.0), random_size=0.5, speed=0.8,
                   emit_range=(0.4, 0, 0.4), random_ttl=0.2),
            sprite("nf_em_ember_sparks", color=(1.0, 0.6, 0.2), size=0.12, ttl=2.5, freq=6,
                   alpha_graph=(1, 0.8, 0.5, 0), speed=2.5, random_speed=1.5, random_dir=(25, 0, 25),
                   gravity=-0.3, wind=0.6, emit_range=(0.5, 0, 0.5)),
            effect_bundle("nf_e_ember", ["nf_em_ember_core", "nf_em_ember_sparks"]),
            light("nf_l_fire", FIRE, 1.5, 10, 1.3, flicker=0.0),
            bundle("nf_firelight", ["nf_e_ember", "nf_l_fire"]),
            bundle("nf_firelight_only", ["nf_l_fire"])]

    # ---- neon shop signs (subtle compact tube core + real local colored bounce, no giant halo orb)
    for nm, col in [("cyan", (0.2, 0.9, 1.0)), ("magenta", (1.0, 0.2, 0.75))]:
        out += [sprite(f"nf_em_neon_{nm}", color=col, size=0.24, ttl=0.5, freq=8, alpha=0.18),
                effect_bundle(f"nf_e_neon_{nm}", [f"nf_em_neon_{nm}"]),
                light(f"nf_l_neon_{nm}", col, 1.5, 8, 1.0),
                bundle(f"nf_neon_{nm}", [f"nf_e_neon_{nm}", f"nf_l_neon_{nm}"])]

    # ---- distant flak: punchy orange-white bursts + lingering amber cloud high over the skyline
    for i, period in enumerate([5.3, 7.1, 8.9, 10.7, 12.3, 14.1]):
        out += [sprite(f"nf_em_flak{i}_core", color=(1.0, 0.88, 0.65), size=11.0, ttl=0.22, freq=1.0 / period,
                       alpha_graph=(1.0, 0.85, 0.25, 0.0), emit_range=(40, 14, 40), prewarm=period * 0.4),
                sprite(f"nf_em_flak{i}_glow", color=(1.0, 0.48, 0.16), size=24.0, ttl=0.75, freq=1.0 / period,
                       alpha_graph=(0.42, 0.28, 0.08, 0.0), emit_range=(40, 14, 40), prewarm=period * 0.4),
                effect_bundle(f"nf_e_flak{i}", [f"nf_em_flak{i}_core", f"nf_em_flak{i}_glow"]),
                bundle(f"nf_flak{i}", [f"nf_e_flak{i}"])]

    # ---- PlanetSide 2 night-sky spectacle: sweeping AA tracer streams, falling orbital/artillery streaks,
    # distant horizon artillery flashes, and faction-colored tactical parachute flares!
    # 1) US/Allied cyan-amber AA tracer streams arcing diagonally across the night sky
    out += [sprite("nf_em_sky_aa_us", tex="nf_streak", color=(0.45, 0.85, 1.0), color2=(1.0, 0.82, 0.40),
                   size=7.5, ttl=3.4, freq=3.2, alpha_graph=(0.0, 1.0, 0.9, 0.0),
                   speed=125.0, random_speed=22.0, direction=(0.52, 0.68, 0.52), random_dir=(7, 5, 7),
                   gravity=-1.6, emit_range=(8, 2, 8), prewarm=3.0, align_speed=True),
            effect_bundle("nf_e_sky_aa_us", ["nf_em_sky_aa_us"]),
            bundle("nf_sky_aa_us", ["nf_e_sky_aa_us"])]
    # 2) MEC crimson-orange AA tracer streams streaking back across the clouds
    out += [sprite("nf_em_sky_aa_mec", tex="nf_streak", color=(1.0, 0.22, 0.08), color2=(1.0, 0.60, 0.15),
                   size=7.5, ttl=3.4, freq=2.8, alpha_graph=(0.0, 1.0, 0.9, 0.0),
                   speed=125.0, random_speed=24.0, direction=(-0.55, 0.65, -0.52), random_dir=(8, 5, 8),
                   gravity=-1.6, emit_range=(8, 2, 8), prewarm=3.0, align_speed=True),
            effect_bundle("nf_e_sky_aa_mec", ["nf_em_sky_aa_mec"]),
            bundle("nf_sky_aa_mec", ["nf_e_sky_aa_mec"])]
    # 3) High-altitude artillery / drop-pod descent streaks slicing down over the distant skyline
    for idx, (col1, col2, dvec, period) in enumerate([
        ((1.0, 0.78, 0.35), (1.0, 0.32, 0.06), (0.28, -0.92, 0.24), 8.5),
        ((0.40, 0.92, 1.0), (0.18, 0.55, 1.0), (-0.26, -0.92, -0.26), 11.7),
    ]):
        out += [sprite(f"nf_em_sky_arty{idx}_tail", tex="nf_streak", color=col1, color2=col2,
                       size=9.5, ttl=2.6, freq=1.0 / period, alpha_graph=(0.0, 1.0, 0.85, 0.0),
                       speed=95.0, random_speed=15.0, direction=dvec, random_dir=(6, 4, 6),
                       emit_range=(65, 10, 65), prewarm=period * 0.5, align_speed=True),
                sprite(f"nf_em_sky_arty{idx}_head", tex="nf_glow", color=(1.0, 0.96, 0.88), color2=col1,
                       size=3.2, ttl=2.6, freq=1.0 / period, alpha_graph=(0.0, 1.0, 0.9, 0.0),
                       speed=95.0, random_speed=15.0, direction=dvec, random_dir=(6, 4, 6),
                       emit_range=(65, 10, 65), prewarm=period * 0.5),
                effect_bundle(f"nf_e_sky_arty{idx}", [f"nf_em_sky_arty{idx}_tail", f"nf_em_sky_arty{idx}_head"]),
                bundle(f"nf_sky_arty{idx}", [f"nf_e_sky_arty{idx}"])]
    # 4) Distant horizon artillery / orbital blast flashes behind the city silhouette
    for idx, period in enumerate([7.9, 12.7]):
        out += [sprite(f"nf_em_hflash{idx}", color=(1.0, 0.65, 0.28), color2=(1.0, 0.25, 0.06),
                       size=68.0, ttl=0.55, freq=1.0 / period, alpha_graph=(0.0, 0.55, 0.18, 0.0),
                       emit_range=(75, 8, 45), prewarm=period * 0.4),
                effect_bundle(f"nf_e_hflash{idx}", [f"nf_em_hflash{idx}"]),
                bundle(f"nf_sky_hflash{idx}", [f"nf_e_hflash{idx}"])]
    # 5) Crimson & Cyan tactical signal flares drifting gently down over the outer flanks
    for tag, col, period in [("r", (1.0, 0.16, 0.08), 21.0), ("b", (0.20, 0.72, 1.0), 25.0)]:
        out += [sprite(f"nf_em_sigflare_{tag}_core", color=(1.0, 0.94, 0.92), color2=col, size=1.4, ttl=16.0,
                       freq=1.0 / period, alpha_graph=(0.0, 1.0, 1.0, 0.0), speed=0.0, gravity=-2.1,
                       air_res=0.85, wind=0.4, prewarm=period * 0.5),
                sprite(f"nf_em_sigflare_{tag}_glare", color=col, size=20.0, ttl=16.0,
                       freq=1.0 / period, alpha_graph=(0.0, 0.22, 0.18, 0.0), speed=0.0, gravity=-2.1,
                       air_res=0.85, wind=0.4, prewarm=period * 0.5),
                effect_bundle(f"nf_e_sigflare_{tag}", [f"nf_em_sigflare_{tag}_core", f"nf_em_sigflare_{tag}_glare"]),
                bundle(f"nf_sigflare_{tag}", [f"nf_e_sigflare_{tag}"])]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    print(templates())


def tracer_templates():
    """Subtle fast dynamic lights that ride along with MG & sniper tracer rounds (zero muzzle sprite fire-puffs!)."""
    return "\n".join([
        light("nf_l_tracer_r", (1.0, 0.42, 0.14), 0.3, 5.5, 0.85),
        light("nf_l_tracer_g", (1.0, 0.28, 0.08), 0.3, 5.5, 0.80),
    ]) + "\n"
