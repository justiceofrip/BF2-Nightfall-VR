"""Build the Karkand: Nightfall level for Battlefield 2 from the stock Strike at Karkand archives.

Reads the stock level read-only and writes a new, separate level folder:
    <game>/mods/bf2/Levels/Karkand_Nightfall/{client.zip, server.zip, Info/}

The new name has exactly the same length as "Strike_at_Karkand", so the level paths
compiled into terraindata.raw can be patched in place.
"""
import argparse
import hashlib
import io
import math
import os
import re
import sys
import zipfile

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from ddsio import write_dds          # noqa: E402
from meshes import MeshIndex       # noqa: E402
import nf_effects                    # noqa: E402
import nf_gunplay                    # noqa: E402
import gen_textures                  # noqa: E402

SRC = "Strike_at_Karkand"
NAME = "Karkand_Nightfall"
assert len(SRC) == len(NAME)
TEXT_EXT = (".con", ".ai", ".tai", ".desc", ".cfg", ".emi", ".tweak", ".txt", ".inc")

# Moonlight comes from where Karkand's sun was, so baked lightmap shadows still agree with it.
SUN_DIR = (-0.260104, -0.80032, -0.540216)
MOON_DIR = tuple(-c for c in SUN_DIR)

CP_RENAME = {  # co-op / single-player mission
    "CPNAME_SK_SP16_gasstation": "US_Firebase",
    "CPNAME_SK_SP16_hotel": "Hotel_Lanterns",
    "CPNAME_SK_SP16_square": "Blackout_Square",
    "CPNAME_SK_SP16_market": "Red_Market",
}


def fmt(v):
    return "/".join(f"{x:.3f}" for x in v)


def h01(*k):
    """Deterministic 0..1 hash so every build places the same broken / flickering lamps."""
    return int(hashlib.md5(repr(k).encode()).hexdigest()[:8], 16) / 0xFFFFFFFF


def local_to_world(pos, yaw_deg, local):
    t = math.radians(yaw_deg)
    lx, ly, lz = local
    return (pos[0] + lx * math.cos(t) + lz * math.sin(t),
            pos[1] + ly,
            pos[2] - lx * math.sin(t) + lz * math.cos(t))


def parse_objects(con_text):
    objs = []
    for blk in re.split(r"\n(?=Object\.create )", con_text):
        m = re.match(r"Object\.create (\S+)", blk)
        p = re.search(r"absolutePosition (\S+)/(\S+)/(\S+)", blk)
        if not (m and p):
            continue
        r = re.search(r"Object\.rotation (\S+)/(\S+)/(\S+)", blk)
        objs.append((m.group(1), tuple(map(float, p.groups())), tuple(map(float, r.groups())) if r else (0.0, 0.0, 0.0)))
    return objs


# --------------------------------------------------------------------------- lighting
def sky_con():
    tex = f"Levels\\{NAME}\\Nightfall\\"
    return f"""rem *** Karkand: Nightfall - PlanetSide 2 moonlit night lighting (generated) ***
rem Matches PS2 Indar/Hossin midnight (R=53, G=151, B=255 electric-blue moonlight over deep dark shadows)
Lightmanager.init
Lightmanager.skycolor 0.06/0.09/0.16
Lightmanager.ambientcolor 0.05/0.075/0.13
Lightmanager.sunColor 0.09/0.21/0.36
Lightmanager.sunSpecColor 0.35/0.65/1.00
if v_arg1 == BF2Editor
LightSettings.TerrainSunColor 0.08/0.19/0.34
LightSettings.TerrainSkyColor 0.05/0.075/0.13
else
terrain.sunColor 0.08/0.19/0.34
terrain.GIColor 0.05/0.075/0.13
endIf
Lightmanager.staticSunColor 0.10/0.23/0.40
Lightmanager.staticSpecularColor 0.25/0.50/0.85
Lightmanager.staticSkyColor 0.06/0.09/0.15
Lightmanager.singlePointColor 0.00/0.00/0.00
Lightmanager.sunDirection {fmt(SUN_DIR)}
Lightmanager.enableSun 1
Lightmanager.effectSunColor 0.16/0.26/0.40
Lightmanager.effectShadowColor 0.04/0.06/0.10
Lightmanager.defaultEffectLightAffectionFactor 1
Lightmanager.hemilerpbias 0.25
rem PS2-style night = lots of small lights. Stock caps make BF2 keep re-picking which lights an
rem object gets (lights blink as you move) and cull lights near the player's view distance (pop-in).
Lightmanager.maxLightsPerTerrainPatch 8
Lightmanager.maxLightsPerStaticMesh 8
Lightmanager.maxLightsPerBundledMesh 6
Lightmanager.maxLightsPerSkinnedMesh 6
Lightmanager.lightCullDistance 800
hemiMapManager.setBaseHemiMap Levels/{NAME}/groundhemi 0.000000/0.000000/0.000000 2048.000000 500.000000
Lightmanager.treeAmbientColor 0.04/0.06/0.10
Lightmanager.treeSunColor 0.08/0.18/0.32
Lightmanager.treeSkyColor 0.06/0.09/0.15

if v_arg1 == BF2Editor
else
run /Common/Sky/SkyDome/skydome.con
run /Common/Sky/Flare/flaresprite.con
endIf

Skydome.skyTemplate skydome
Skydome.cloudTemplate cloudlayer
Skydome.hasCloudLayer 0
Skydome.hasCloudLayer2 0
Skydome.scrolldirection 0/0
Skydome.scrolldirection2 0/0
Skydome.cloudTexture common\\textures\\cloud\\Cloud03
Skydome.cloudTexture2
Skydome.skyTexture {tex}nf_sky
Skydome.domeRotation 0
Skydome.fadeCloudsDistances 900/500
Skydome.cloudLerpFactors 0.5/0.5
Skydome.flareTexture {tex}nf_moonhalo
Skydome.flareDirection {fmt(MOON_DIR)}

Renderer.fogColor 18.00/24.00/42.00
Renderer.fogStartEndAndBase 160.00/1100.00/1.50/0.18
"""


WATER_CON = """rem *** Karkand: Nightfall water ***
renderer.waterScroll 0.1/0.1
renderer.waterAnimSpeed 50
renderer.waterColor 0.008/0.015/0.032
renderer.waterSpecularColor 0.35/0.48/0.75/0.85
renderer.waterSpecularPower 48
renderer.waterFogColor 6.00/10.00/20.00
renderer.waterFogStartEndAndBase 18.00/260.00/1.00/0.60
terrain.waterSunIntensity 0.25
"""


# --------------------------------------------------------------------------- vehicles
# Approximate lamp positions (object space: +Z forward, +Y up), from mesh bounds.
# Vehicle class profiles modeled directly after PlanetSide 2's data_x64_0.pack2 headlight definitions:
#   buggy (PS2 Harasser)            -> usjep_hmmwv, jep_vodnik
#   apc   (PS2 Sunderer/Lightning)  -> usapc_lav25, apc_btr90
#   mbt   (PS2 Vanguard/Prowler)    -> ustnk_m1a2, rutnk_t90
VEHICLE_CLASSES = {
    # class: (color, near_dz, near_r2, near_int, far_dz, far_r2, far_int, head_r, tail_w, tail_h)
    # Modeled directly after PlanetSide 2's data_x64_0.pack2 vehicle headlights (Harasser / Sunderer / Vanguard / Prowler):
    #   - Two-stage forward road beam (near bumper pool + long-throw street beam, powered by 12-light uncap!)
    #   - Red rear taillight bounce + PS2 faction undercarriage glow
    #   - ALL dynamic lights use BF2's native affectingType 2 + enabled 0 (ON when occupied, OFF when empty/destroyed!)
    #   - Sculpted 3D convex glass headlight & brake-light BundledMesh shells flush on each vehicle's exact hull Z
    #     (ZERO floating orbs, ZERO floating 2D rectangles, ZERO angle culling; toggled ON/OFF in RaShaderBM.fx!)
    "buggy": ((0.90, 0.93, 0.98), 3.6, 15.0, 1.65, 13.0, 24.0, 1.45, 0.120, 0.18, 0.085),
    "apc":   ((0.84, 0.91, 0.98), 4.2, 18.0, 1.80, 15.0, 28.0, 1.60, 0.130, 0.20, 0.090),
    "mbt":   ((0.88, 0.92, 0.96), 4.8, 20.0, 1.95, 17.0, 32.0, 1.75, 0.140, 0.22, 0.095),
}

VEHICLES = {
    # name: (engine_name, eng_y, class, faction, headlamp x, y, z, tail x, y, z, under_y)
    # Exact front/rear hull Z measured directly at each lamp's (x, y) from each vehicle's .bundledMesh!
    "usjep_hmmwv": ("USJEP_HMMWV_Engine", -0.2962, "buggy", "us",  0.66, 0.14, 2.315, 0.84, 0.26, -2.415, -0.55),
    "jep_vodnik":  ("JEP_VODNIK_Engine",   0.0000, "buggy", "mec", 0.78, 0.20, 2.953, 0.92, 0.36, -2.795, -0.70),
    "apc_btr90":   ("APC_BTR90_Engine",    0.2429, "apc",   "mec", 0.88, 0.72, 4.015, 1.15, 0.76, -3.775, -0.95),
    "usapc_lav25": ("USAPC_LAV25_Engine",  0.0000, "apc",   "us",  0.76, 0.54, 3.104, 1.05, 0.56, -3.160, -0.45),
    "rutnk_t90":   ("RUTNK_T90_Engine",    0.0000, "mbt",   "mec", 1.25, 0.16, 3.339, 1.40, 0.30, -3.563, -1.10),
    "ustnk_m1a2":  ("USTNK_M1A2_Engine",   0.0000, "mbt",   "us",  1.38, 0.42, 3.918, 1.54, 0.55, -3.956, -0.35),
}


def nsap_lens(name, tex, size, color, alpha=0.80, static=False):
    """3D rigid non-screen-aligned particle quad (NEVER camera-facing billboard, NEVER vanishes walking side-to-side,
    Z-buffered, CullMode=NONE, locked in local space)."""
    c = "/".join(f"{x:g}" for x in color)
    return f"""
ObjectTemplate.create NonScreenAlignedParticleSystem {name}
ObjectTemplate.createdInEditor 1
ObjectTemplate.showInFirstPerson 1
ObjectTemplate.showInThirdPerson 1
ObjectTemplate.emitPrio High
ObjectTemplate.lodDistance High
ObjectTemplate.qualityLevel Low
ObjectTemplate.emitterType Standard
ObjectTemplate.isLocalSystem {0 if static else 1}
ObjectTemplate.emitRadius 0/0/0
ObjectTemplate.emitRangeX CRD_NONE/0/0/0
ObjectTemplate.emitRangeY CRD_NONE/0/0/0
ObjectTemplate.emitRangeZ CRD_NONE/0/0/0
ObjectTemplate.randomRadialDirection 0
ObjectTemplate.radialDirection 0
ObjectTemplate.emitFrequency 4
ObjectTemplate.preWarmTime {0.5 if static else 0}
ObjectTemplate.emitTime 0
ObjectTemplate.emitDelay 0
ObjectTemplate.isLooping 1
ObjectTemplate.emitSpeed 0
ObjectTemplate.emitDirection 0/1/0
ObjectTemplate.timeToLive 0.26
ObjectTemplate.randomTimeToLive 0
ObjectTemplate.windAffectionFactor 0
ObjectTemplate.forceToWaterSurface 0
ObjectTemplate.rotationGraph 0/0/0/0
ObjectTemplate.alignRotationToSpeed 0
ObjectTemplate.transparencyGraph 0/0/0/{alpha:g}
ObjectTemplate.gravity 0
ObjectTemplate.gravityGraph 0/0/0/1
ObjectTemplate.airResistanceGraph 0/0/0/1
ObjectTemplate.emitSpeedGraph 0/0/0/1
ObjectTemplate.randomSpeed 0
ObjectTemplate.randomDirectionAngle 0/0/0
ObjectTemplate.airResistance 0
ObjectTemplate.collisionEnable 0
ObjectTemplate.randomSize 0
ObjectTemplate.particleMaxSize {size:g}
ObjectTemplate.sizeGraph 0/0/0/1
ObjectTemplate.randomIntensity 0
ObjectTemplate.lightMapIntensityOffset 0
ObjectTemplate.lightAffectionFactor 0
ObjectTemplate.color1 {c}
ObjectTemplate.color2 {c}
ObjectTemplate.colorBlendGraph 0/0/1/0
ObjectTemplate.alphaCull 0.002
ObjectTemplate.isStaticSystem {1 if static else 0}
ObjectTemplate.particleType Additive
ObjectTemplate.drawOrder Back
ObjectTemplate.randomRotation 0
ObjectTemplate.randomRotationSpeed 0
ObjectTemplate.rotationSpeed 0
ObjectTemplate.pivotOffset 0/0
ObjectTemplate.selfShadowIntensity 0
ObjectTemplate.textureName {nf_effects.TEX}{tex}
ObjectTemplate.animationEnable 0
"""


def vehicle_templates():
    s = ["rem ==== PlanetSide 2 vehicle-class lighting + sculpted 3D HDR glass lenses (native affectingType 2: ON only when occupied!) ===="]
    # ---- vehicles: PS2-parity occupied-only lighting (taillights + faction underglow + close bumper fill;
    # long-throw 78-92m conical headlight beams with automotive gel cutoff are rendered natively via PS2Light's
    # INTZ screen-space deferred SpotLight pass in dinput8.dll -- zero floating far-point-light orbs!)
    s += [nf_effects.light("nf_l_tail", (1.0, 0.06, 0.03), 0.3, 5.0, 1.20, affecting_type=2, enabled=0),
          # PS2 VEH_UnderCarriageLight faction underglow (US electric blue, MEC crimson-red)
          nf_effects.light("nf_l_under_us_sm",  (0.08, 0.42, 1.00), 0.4, 4.6, 0.85, affecting_type=2, enabled=0),
          nf_effects.light("nf_l_under_us_lg",  (0.08, 0.42, 1.00), 0.6, 5.6, 0.95, affecting_type=2, enabled=0),
          nf_effects.light("nf_l_under_mec_sm", (1.00, 0.12, 0.03), 0.4, 4.6, 0.85, affecting_type=2, enabled=0),
          nf_effects.light("nf_l_under_mec_lg", (1.00, 0.12, 0.03), 0.6, 5.6, 0.95, affecting_type=2, enabled=0)]
    for cls, (col, _ndz, nr2, nint, _fdz, _fr2, _fint, _hr, _tw, _th) in VEHICLE_CLASSES.items():
        # Subtle close-range bumper fill only; the real 80m directional headlight cone comes from PS2Light deferred SpotLights!
        s += [nf_effects.light(f"nf_l_{cls}_near", col, 1.0, min(nr2, 9.0), min(nint, 0.65), affecting_type=2, enabled=0)]

    return "\n".join(s) + "\n"


def lens_con(name):
    return (f"GeometryTemplate.create BundledMesh {name}\r\n\r\n"
            f"ObjectTemplate.create SimpleObject {name}\r\n"
            f"ObjectTemplate.saveInSeparateFile 1\r\n"
            f"ObjectTemplate.geometry {name}\r\n\r\n"
            f"include {name}.tweak\r\n")


def lens_tweak(name):
    # Rigid BundledMesh (BundledMesh.fx / AlphaNoHemiLight) with StaticGloss=99 so PS2Light's
    # RaShaderBM.fx patch keeps it 100% invisible when empty and ignites it into HDR emissive when occupied.
    return (f"GeometryTemplate.compressVertexData 1\r\n"
            f"GeometryTemplate.maxTextureRepeat 16\r\n"
            f"GeometryTemplate.setSpecularStaticGloss 0 0 0 99\r\n"
            f"ObjectTemplate.activeSafe SimpleObject {name}\r\n"
            f"ObjectTemplate.saveInSeparateFile 1\r\n"
            f"ObjectTemplate.cullRadiusScale 50\r\n"
            f"ObjectTemplate.geometry {name}\r\n"
            f"ObjectTemplate.hasMobilePhysics 0\r\n"
            f"ObjectTemplate.hasCollisionPhysics 0\r\n")


def tracer_mesh_con(name):
    return (f"GeometryTemplate.create MeshParticleMesh {name}\r\n\r\n"
            f"ObjectTemplate.create Particle {name}\r\n"
            f"ObjectTemplate.saveInSeparateFile 1\r\n"
            f"ObjectTemplate.geometry {name}\r\n\r\n"
            f"include {name}.tweak\r\n")


def tracer_mesh_tweak(name):
    return (f"ObjectTemplate.activeSafe Particle {name}\r\n"
            f"ObjectTemplate.saveInSeparateFile 1\r\n"
            f"ObjectTemplate.geometry {name}\r\n"
            f"ObjectTemplate.usedOnTransparentSurface 0\r\n"
            f"ObjectTemplate.collisionGroups 63\r\n"
            f"ObjectTemplate.timeToLive CRD_NONE/15/0/0\r\n"
            f"ObjectTemplate.sizeModifier 1/1/1\r\n"
            f"ObjectTemplate.transparencyGraph 0/0/0/1\r\n"
            f"ObjectTemplate.transparency CRD_NONE/0/0/0\r\n"
            f"ObjectTemplate.particleType Additive\r\n"
            f"ObjectTemplate.lightAffectionFactor 0\r\n")


def taclight_con():
    return ("GeometryTemplate.create BundledMesh nf_taclight\r\n\r\n"
            "ObjectTemplate.create SimpleObject nf_taclight\r\n"
            "ObjectTemplate.saveInSeparateFile 1\r\n"
            "ObjectTemplate.geometry nf_taclight\r\n\r\n"
            "include nf_taclight.tweak\r\n")


def taclight_tweak():
    return ("ObjectTemplate.activeSafe SimpleObject nf_taclight\r\n"
            "ObjectTemplate.saveInSeparateFile 1\r\n"
            "ObjectTemplate.geometry nf_taclight\r\n"
            "ObjectTemplate.floaterMod 0\r\n"
            "ObjectTemplate.hasMobilePhysics 0\r\n"
            "ObjectTemplate.hasCollisionPhysics 0\r\n")


def vehicle_attach():
    out = ["rem ==== attach occupied-only realistic military vehicle lighting (rear brake light + 3D lamp shells; no sci-fi underglow) ===="]
    for name, (_eng, _eng_y, cls, fac, hx, hy, hz, tx, ty, tz, uy) in VEHICLES.items():
        out += [f"ObjectTemplate.activeSafe PlayerControlObject {name}",
                f"ObjectTemplate.addTemplate nf_lamps_{name}",
                f"ObjectTemplate.setPosition 0.0001/-2.5/0",
                f"ObjectTemplate.addTemplate nf_l_tail",
                f"ObjectTemplate.setPosition 0/{ty:.2f}/{tz - 0.45:.2f}", ""]
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- combat lights + tracers
def combat_con(index):
    """Enable explosion LightSources (strictly finite-TTL spawned explosions only -- NEVER persistent
    muzzle-flash or vehicle damage-state LightSources, because BF2 LightSources ignore startAtCreation 0
    and stay permanently ON 24/7 on every weapon and vehicle!) plus denser tracers."""
    out = ["rem ==== combat lighting: explosions and tracers (generated) ===="]
    for name, kind, r2 in index["effect_lights"]:
        if kind == "explosion":
            # Keep BF2's native transient flash (affectingType 1, enabled 0) so explosions flash brightly
            # on detonation and extinguish cleanly with the fireball instead of lingering for the full smoke TTL!
            out += [f"ObjectTemplate.activeSafe LightSource {name}", "ObjectTemplate.enabled 0",
                    "ObjectTemplate.affectingType 1", "ObjectTemplate.supportsPerPixel 1",
                    f"ObjectTemplate.attenuationRange2 {max(r2 * 1.8, 16):g}"]
    out.append("")
    out.append("rem ==== infantry & MG tracers: proven p_tracer_r/g visible + PS2Light 3D barrel-to-target ribbon ====")
    for proj, color, interval, size, add_light in index["tracers"]:
        out += [f"ObjectTemplate.activeSafe GenericProjectile {proj}",
                f"ObjectTemplate.tracerTemplate {color}", f"ObjectTemplate.tracerInterval {interval}",
                "ObjectTemplate.tracerScaler 32", "ObjectTemplate.maxTracerScaler 40",
                "ObjectTemplate.minTracerScaler 12", "ObjectTemplate.tracerConvergeDistance 30",
                f"ObjectTemplate.tracerSizeModifier {size:g}"]
        if add_light:  # MGs & sniper rifles carry a subtle flying dynamic light past walls
            out.append(f"ObjectTemplate.addTemplate nf_l_tracer_{'r' if color.endswith('_r') else 'g'}")
    out.append("")
    out.append("rem ==== 25mm APC autocannons: crisp proven p_tracer_tank bolts centered on cannon barrel ====")
    for apc_proj in ("USAPC_LAV25_Barrel_Projectile", "APC_BTR90__Barrel_Projectile"):
        out += [f"ObjectTemplate.activeSafe GenericProjectile {apc_proj}",
                "ObjectTemplate.tracerTemplate p_tracer_tank",
                "ObjectTemplate.tracerInterval 1",
                "ObjectTemplate.tracerScaler 18", "ObjectTemplate.maxTracerScaler 22",
                "ObjectTemplate.minTracerScaler 10", "ObjectTemplate.tracerConvergeDistance 35",
                "ObjectTemplate.tracerSizeModifier 0.45"]
    out.append("")
    out.append("rem ==== vehicle coax/cupola MG velocity tuning (connects needle tail right back to barrel!) ====")
    for veh_mg in ("Coaxial_Browning", "Coaxial_mg_mec", "Coaxial_mg_china", "HMG_M2HB", "CHHMG_KORD", "chhmg_type85"):
        out += [f"ObjectTemplate.activeSafe GenericFireArm {veh_mg}",
                "ObjectTemplate.velocity 380"]
    out.append("")
    out.append("rem ==== physical 3D SureFire underbarrel tactical flashlight mounted on infantry rifles/SMGs/LMGs (press L!) ====")
    for wname, (mx, my, mz) in index.get("taclight_weapons", []):
        z_back = 0.16 if mz >= 0.38 else 0.11
        out += [f"ObjectTemplate.activeSafe GenericFireArm {wname}",
                "ObjectTemplate.addTemplate nf_taclight",
                f"ObjectTemplate.setPosition {mx + 0.016:.4f}/{my - 0.038:.4f}/{max(mz - z_back, 0.12):.4f}"]
    return "\n".join(out) + "\n"


def scan_objects(objects_server_zips):
    """Find effect LightSources, bullet projectiles, and primary infantry muzzle positions."""
    effect_lights, projectiles, tac_weapons = [], {}, {}
    for zp in objects_server_zips:
        z = zipfile.ZipFile(zp)
        for n in z.namelist():
            low = n.lower()
            if not low.endswith((".tweak", ".con")):
                continue
            is_fx = low.startswith("effects/")
            is_wpn = low.startswith("weapons/") or "/vehicles/" in "/" + low
            if not (is_fx or is_wpn):
                continue
            t = z.read(n).decode("latin1")
            cur, cur_kind = None, None
            want_muzz_pos = False
            cur_firearm = None
            for line in t.splitlines():
                m = re.match(r"ObjectTemplate\.(?:create|activeSafe) (\w+) (\S+)", line)
                if m:
                    cur, cur_kind = m.group(2), m.group(1)
                    want_muzz_pos = False
                    if cur_kind == "GenericFireArm" and low.startswith("weapons/handheld/"):
                        cur_firearm = cur
                    elif cur_kind != "GenericFireArm":
                        cur_firearm = None
                    if cur_kind == "GenericProjectile":
                        projectiles.setdefault(cur.lower(), {"name": cur, "path": low})
                    continue
                if cur_firearm and re.match(r"ObjectTemplate\.addTemplate e_muzz_", line, re.I):
                    want_muzz_pos = True
                    continue
                if want_muzz_pos:
                    want_muzz_pos = False
                    mp = re.match(r"ObjectTemplate\.setPosition ([^/]+)/([^/]+)/(\S+)", line)
                    if mp:
                        wlow = cur_firearm.lower()
                        if any(wlow.startswith(p) for p in ("usrif_", "rurif_", "rurrif_", "chrif_", "eurif_",
                                                            "sasrif_", "gbrif_", "uslmg_", "rulmg_", "chlmg_")) and \
                           not any(b in wlow for b in ("m203", "gp25", "gp30", "sni", "m24", "l96", "dragunov", "m95")):
                            tac_weapons[wlow] = (cur_firearm, tuple(map(float, mp.groups())))
                if is_fx and cur_kind == "LightSource":
                    m = re.match(r"ObjectTemplate\.attenuationRange2 (\S+)", line)
                    if m and low.startswith("effects/impacts/explosions/"):
                        effect_lights.append((cur, "explosion", float(m.group(1))))
                if cur_kind == "GenericProjectile":
                    m = re.match(r"ObjectTemplate\.(tracer\w+) (\S+)", line)
                    if m:
                        projectiles[cur.lower()][m.group(1)] = m.group(2)
    seen = set()
    effect_lights = [e for e in effect_lights if not (e[0].lower() in seen or seen.add(e[0].lower()))]

    tracers = []
    handheld_re = re.compile(r"weapons/handheld/([^/]+)/")
    skip_non_bullet = ("shotgun", "sht", "remington", "benelli", "jackhammer", "saiga", "protecta", "norinco",
                       "gp25", "gp30", "m203", "rgl", "_gl", "grenade", "hgr", "flare", "smoke", "flashbang",
                       "knife", "kni_", "c4_", "at_mine", "claymore", "ammokit", "medikit", "defib", "wrench",
                       "at_", "eryx", "smaw", "predator", "javelin", "stinger", "igla", "zipline", "grappling")
    for key, p in projectiles.items():
        path = p["path"]
        if any(s in key or s in path for s in skip_non_bullet):
            continue
        us = any(path.startswith(f"weapons/handheld/{pre}") for pre in ("us", "eu", "gb", "sas")) \
            or "coax_projectile" == key or "m2hb" in key or "m134" in key
        color = "p_tracer_r"
        is_sniper = any(s in key or s in path for s in ("sni", "m24", "l96", "dragunov", "type88", "m82", "m95", "svd"))
        is_pistol = "pis_" in path or "pis_" in key
        if "tracerTemplate" in p:  # machine guns / vehicle MGs: crisp glowing streak + subtle dynamic light
            if "tank" in p["tracerTemplate"]:
                continue
            tracers.append((p["name"], color, 1, 3.0, True))
        elif handheld_re.search(path):  # ALL infantry rifles, carbines, SMGs, snipers, pistols: sleek PS2 needle!
            sz = 3.0 if is_sniper else (1.8 if is_pistol else 2.2)
            tracers.append((p["name"], color, 1, sz, is_sniper))
    return {"effect_lights": effect_lights, "tracers": sorted(tracers), "taclight_weapons": sorted(tac_weapons.values())}


# --------------------------------------------------------------------------- placed lights
LAMP_SPACING = 28.0   # metres between street lamps that cast real light (prevents BF2 light-slot flicker)
FIRE_SPACING = 18.0


def placements(objs, mesh, gpo_text):
    out = ["", "rem ======================================================================",
           "rem Karkand: Nightfall - lights, fires and beacons (generated)",
           "rem ======================================================================"]
    stats = {}

    def put(tpl, pos, yaw=0.0):
        stats[tpl] = stats.get(tpl, 0) + 1
        out.extend([f"Object.create {tpl}", f"Object.absolutePosition {fmt(pos)}",
                    f"Object.rotation {yaw:.1f}/0.0/0.0", "Object.layer 1", ""])

    lit = []  # positions that already cast a dynamic light

    def put_lit(tpl, fallback, pos, spacing):
        """BF2 only applies a handful of dynamic lights at a time, so dense clusters make lights pop
        in and out as the camera moves. Keep real lights spread out; the rest are glow-only."""
        if all((pos[0] - q[0]) ** 2 + (pos[2] - q[2]) ** 2 >= spacing ** 2 for q in lit):
            lit.append(pos)
            put(tpl, pos)
        elif fallback:
            put(fallback, pos)

    # street lamps: sodium; ~15% dead, a few flicker (power grid is failing)
    for name, pos, rot in objs:
        n = name.lower()
        heads = []
        if n == "lamp_post":
            heads = [(1.70, 2.42, 0.0)]
        elif n == "lamppost_highway_02":
            heads = [(2.15, 2.68, 0.0), (-2.15, 2.68, 0.0)]
        for hd in heads:
            if h01(pos, hd) < 0.15:
                continue
            put_lit("nf_lamp_sodium", "nf_lamp_glow", local_to_world(pos, rot[0], hd), LAMP_SPACING)

    # aviation warning lights on the skyline
    tall = {"chimney_02", "chimney_01", "lrgfactorybuilding", "cement_factory", "dock_crane", "house_high_04",
            "mi_antenna", "house_high_05", "house_high_02_v2", "house_high_02", "lrgstrgbuilding_01"}
    for name, pos, rot in objs:
        if name.lower() in tall:
            t = mesh.top(name)
            if t:
                put("nf_redbeacon_slow", local_to_world(pos, rot[0], (t[0], t[1] + 0.4, t[2])))

    # bazaar: realistic warm tungsten/kerosene market stall lanterns (no sci-fi cyan/magenta neon!)
    for i, (name, pos, rot) in enumerate([o for o in objs if o[0].lower().startswith("marketstand")]):
        if i % 2 == 0:
            put_lit("nf_lamp_sodium", "nf_lamp_glow", local_to_world(pos, rot[0], (0.0, 1.85, 0.0)), 22.0)
    for name, pos, rot in objs:
        n = name.lower()
        if n == "bus_stop":
            put("nf_fluoro", local_to_world(pos, rot[0], (0.0, 1.0, 0.0)))
        elif n == "phonebooth" and h01(pos) > 0.3:
            put("nf_fluoro_glow", local_to_world(pos, rot[0], (0.0, 0.95, -0.15)))
        elif n == "floodlight":
            put("nf_floodlight", local_to_world(pos, rot[0], (-0.07, 5.3, 0.0)))
        elif n == "gas_station":
            for lx, lz in ((-7.70, 6.33), (-0.04, 6.33), (7.77, 6.33),
                           (-7.70, 13.21), (-0.04, 13.21), (7.77, 13.21)):
                put("nf_canopypanel", local_to_world(pos, rot[0], (lx, -1.86, lz)), rot[0])
            put("nf_fluoro_canopy", local_to_world(pos, rot[0], (0.0, -2.25, 9.7)))

    # realistic BF2 milsim battlefield fires: burning dumpsters, vehicle wrecks, oil-drum barrel fires, and burning rubble
    for name, pos, rot in objs:
        n = name.lower()
        if n in ("trash_dumpster", "lrg_trash_dumpster"):
            put("ambstat_fire", local_to_world(pos, rot[0], (0.0, 0.3, -0.3)))
            put_lit("nf_firelight", "nf_ember", local_to_world(pos, rot[0], (0.0, 1.1, 0.0)), FIRE_SPACING)
        elif ("wreck" in n) and ("ship" not in n):
            put("ambStat_CivWreck_burning", pos, rot[0])
            put_lit("nf_firelight_only", None, local_to_world(pos, rot[0], (0.0, 1.6, 0.0)), FIRE_SPACING)
        elif n in ("ambstat_fire", "ambstat_civwreck_burning"):
            put_lit("nf_firelight_only", None, local_to_world(pos, rot[0], (0.0, 1.4, 0.0)), FIRE_SPACING)
        elif ("barrel" in n or "oildrum" in n) and h01(pos, n) > 0.72:
            put("ambstat_fire", local_to_world(pos, rot[0], (0.0, 0.4, 0.0)))
            put_lit("nf_firelight", "nf_ember", local_to_world(pos, rot[0], (0.0, 1.1, 0.0)), 22.0)

    # mission markers from the co-op layout (grounded BF2 milsim: parachute illumination flares + burn barrels, zero sci-fi sky streaks!)
    cps = {m.group(1): tuple(map(float, m.group(2, 3, 4))) for m in re.finditer(
        r"Object\.create (\S+)\s*\n\s*Object\.absolutePosition (\S+)/(\S+)/(\S+)", gpo_text)}

    for i, cp in enumerate(("Hotel_Lanterns", "Blackout_Square", "Red_Market")):
        if cp in cps:
            c = cps[cp]
            put(f"nf_illumflare{i}", (c[0] + 12 * (i - 1), c[1] + 62, c[2] - 15))
            # Grounded battlefield burn fire near each contested objective
            put("ambstat_fire", (c[0] + 6.5, c[1] + 0.2, c[2] + 5.5))
            put_lit("nf_firelight", "nf_ember", (c[0] + 6.5, c[1] + 1.2, c[2] + 5.5), FIRE_SPACING)
    if "Red_Market" in cps:
        c = cps["Red_Market"]
        # Subtle distant horizon artillery muzzle flashes behind the city silhouette only (no sci-fi falling orbital streaks!)
        put("nf_sky_hflash0", (c[0] - 80, c[1] + 22, c[2] + 185))
        put("nf_sky_hflash1", (c[0] + 135, c[1] + 24, c[2] + 145))
    return "\n".join(out) + "\n", stats


def extra_templates():
    E = nf_effects
    s = []
    # flickering sodium lamp: tight bulb core, irregular blink and flickering light
    s += [E.bundle("nf_ember", ["nf_e_ember"])]
    s += [E.sprite("nf_em_sodium_flick", color=E.SODIUM_HOT, size=0.22, ttl=0.09, freq=3.3,
                   alpha_graph=(1, 0.2, 1, 0), random_ttl=0.07),
          E.effect_bundle("nf_e_sodium_flick", ["nf_em_sodium_core", "nf_em_sodium_flick"]),
          E.light("nf_l_sodium_flick", E.SODIUM, 1.5, 14, 1.25, flicker=0.8),
          E.bundle("nf_lamp_flicker", ["nf_e_sodium_flick", "nf_l_sodium_flick"])]
    # rooftop aviation obstruction lights: crisp red warning bulb on chimneys/antennas (no 2.5m haze ball)
    s += [E.sprite("nf_em_avi_blink", color=E.MEC_RED, size=0.38, ttl=0.9, freq=0.5, alpha_graph=(1, 1, 0.7, 0)),
          E.effect_bundle("nf_e_avi", ["nf_em_avi_blink"]),
          E.bundle("nf_redbeacon_slow", ["nf_e_avi"])]
    # fluorescent tubes (cool white): pure real dynamic lights + horizontal NSAP ceiling panels (zero BundledMesh culling!)
    fl = (0.86, 0.96, 0.98)
    s += [nsap_lens("nf_nsap_canopypanel", "nf_canopypanel", 0.72, fl, alpha=0.80, static=True),
          E.effect_bundle("nf_e_canopypanel", ["nf_nsap_canopypanel"]),
          E.bundle("nf_canopypanel", ["nf_e_canopypanel"]),
          E.light("nf_l_fluoro", fl, 2, 10, 1.3),
          E.light("nf_l_fluoro_dim", fl, 1, 6, 0.9),
          E.light("nf_l_canopy", fl, 3.0, 18, 1.40),
          E.bundle("nf_fluoro", ["nf_l_fluoro"]),
          E.bundle("nf_fluoro_dim", ["nf_l_fluoro_dim"]),
          E.bundle("nf_fluoro_canopy", ["nf_l_canopy"]),
          E.bundle("nf_fluoro_glow", ["nf_l_fluoro_dim"])]
    return "\n".join(s) + "\n"


# --------------------------------------------------------------------------- menu art
def night_surrounding_colormap(raw_dds):
    """Darken BF2's un-lightmapped surrounding terrain tiles (Colormaps/tx_s0..tx_s7.dds) from sunlit
    daytime desert tan to deep moonlit midnight slate-indigo so distant mountains never glow at night."""
    img = Image.open(io.BytesIO(raw_dds)).convert("RGBA")
    a = np.asarray(img, dtype=np.float32) / 255.0
    lum = a[..., :3] @ np.array([0.30, 0.59, 0.11], dtype=np.float32)
    # Match darkened moonlit night terrain (~11% brightness, cool midnight blue-indigo tint)
    r = np.clip((lum * 0.075 + a[..., 0] * 0.030), 0.0, 1.0)
    g = np.clip((lum * 0.105 + a[..., 1] * 0.035), 0.0, 1.0)
    b = np.clip((lum * 0.195 + a[..., 2] * 0.045), 0.0, 1.0)
    out = np.dstack([r, g, b, np.ones_like(r)])
    tmp = os.path.join(os.environ.get("TEMP", "."), "nf_surr.dds")
    write_dds(tmp, out, mips=True)
    with open(tmp, "rb") as f:
        return f.read()


def night_env_cubemap(size=64):
    """Generate a native D3D9 6-face uncompressed A8R8G8B8 midnight moonlit sky cubemap DDS
    (replaces stock daytime desert Water/EnvMap.dds and Envmaps/EnvMap0.dds so river water and
    metallic reflections show dark glossy midnight-blue water instead of glowing daytime sand!)."""
    import struct
    # Standard 128-byte DDS header for 6-face cubemap (no mips, A8R8G8B8)
    hdr = bytearray(128)
    struct.pack_into("<4s7I", hdr, 0, b"DDS ", 124,
                     0x00001007,  # CAPS | HEIGHT | WIDTH | PIXELFORMAT
                     size, size, size * 4, 0, 1)
    # DDS_PIXELFORMAT at offset 76: size=32, flags=RGB|ALPHAPIXELS (0x41), fourCC=0, bits=32, BGRA masks
    struct.pack_into("<8I", hdr, 76, 32, 0x41, 0, 32, 0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000)
    # caps1 = COMPLEX | TEXTURE (0x1008), caps2 = CUBEMAP | ALLFACES (0xFE00)
    struct.pack_into("<2I", hdr, 108, 0x1008, 0xFE00)

    moon = np.array(MOON_DIR, dtype=np.float32)
    moon /= max(float(np.linalg.norm(moon)), 1e-6)
    lin = (np.arange(size, dtype=np.float32) + 0.5) / size * 2.0 - 1.0
    uu, vv = np.meshgrid(lin, lin)
    # D3D9 cubemap face basis vectors: +X, -X, +Y, -Y, +Z, -Z
    faces = [
        (np.ones_like(uu), -vv, -uu),
        (-np.ones_like(uu), -vv, uu),
        (uu, np.ones_like(uu), vv),
        (uu, -np.ones_like(uu), -vv),
        (uu, -vv, np.ones_like(uu)),
        (-uu, -vv, -np.ones_like(uu)),
    ]
    body = bytearray()
    for fx, fy, fz in faces:
        inv = 1.0 / np.sqrt(fx * fx + fy * fy + fz * fz)
        dx, dy, dz = fx * inv, fy * inv, fz * inv
        up = np.clip(dy, 0.0, 1.0)
        # Midnight horizon (0.045, 0.075, 0.145) -> zenith (0.015, 0.028, 0.068), dark navy below horizon
        horizon = np.exp(-np.abs(dy) * 4.5)
        r = 0.016 + 0.032 * horizon + np.where(dy < 0, -0.008, 0.0)
        g = 0.028 + 0.052 * horizon + np.where(dy < 0, -0.014, 0.0)
        b = 0.068 + 0.085 * horizon + np.where(dy < 0, -0.032, 0.0)
        # Subtle warm city glow on the northern horizon + cool silver moon glint
        mdot = np.clip(dx * moon[0] + dy * moon[1] + dz * moon[2], 0.0, 1.0)
        glint = np.power(mdot, 24.0) * 0.35 + np.power(mdot, 4.0) * 0.05
        r = np.clip(r + glint * 0.72, 0.0, 1.0)
        g = np.clip(g + glint * 0.85, 0.0, 1.0)
        b = np.clip(b + glint * 1.00, 0.0, 1.0)
        bgra = np.empty((size, size, 4), dtype=np.uint8)
        bgra[..., 0] = (b * 255.0).astype(np.uint8)
        bgra[..., 1] = (g * 255.0).astype(np.uint8)
        bgra[..., 2] = (r * 255.0).astype(np.uint8)
        bgra[..., 3] = 255
        body += bgra.tobytes()
    return bytes(hdr) + bytes(body)


def dds_from_image(img, path_or_buf=None):
    a = np.asarray(img.convert("RGBA")).astype(np.float32) / 255.0
    buf = io.BytesIO()
    tmp = os.path.join(os.environ.get("TEMP", "."), "nf_tmp.dds")
    write_dds(tmp, a, mips=False)
    with open(tmp, "rb") as f:
        return f.read()


def night_tint(img):
    a = np.asarray(img.convert("RGB")).astype(np.float32) / 255.0
    lum = a @ np.array([0.3, 0.59, 0.11])
    night = np.stack([lum * 0.55, lum * 0.68, lum * 1.05], -1) * 0.85 + a * 0.15
    return Image.fromarray(np.clip(night * 255, 0, 255).astype(np.uint8))


def loading_art(sky_png, size=512):
    sky = Image.open(sky_png).convert("RGB")
    w, h = sky.size
    # crop a window around the moon and the city fire glow
    crop = sky.crop((int(w * 0.22), 0, int(w * 0.22) + h, h)).resize((size, size), Image.LANCZOS)
    a = np.asarray(crop).astype(np.float32) / 255.0 * 1.6
    yy = np.linspace(0, 1, size)[:, None]
    a = a * (1 - 0.6 * np.clip((yy - 0.7) / 0.3, 0, 1))[..., None]
    return Image.fromarray(np.clip(a * 255, 0, 255).astype(np.uint8))


DESC = f"""<map gsid="0">
	<name> Karkand: Nightfall </name>
	<briefing>02:40, Karkand. The grid is failing and the city burns. MEC holds the lit avenues; US forces push north from a firebase at the gas station under illumination flares. Seize the Hotel, Blackout Square and the Red Market before dawn. Every muzzle flash gives you away.</briefing>
	<music> common/sound/menu/music/load_MEC_music.ogg </music>
	<modes>
		<mode type="gpm_cq">
			<maptype ai="1" players="16" type="assault" locid="GAMEMODE_DESCRIPTION_assault">Night assault</maptype>
			<maptype players="32" type="assault" locid="GAMEMODE_DESCRIPTION_assault">Night assault</maptype>
			<maptype players="64" type="assault" locid="GAMEMODE_DESCRIPTION_assault">Night assault</maptype>
		</mode>
		<mode type="gpm_coop">
			<maptype ai="1" players="16" type="assault" locid="GAMEMODE_DESCRIPTION_COOP_assault">Operation Nightfall</maptype>
		</mode>
	</modes>
</map>
"""


# --------------------------------------------------------------------------- main
def night_groundhemi(dds_bytes):
    """Darken and cool-tint stock daytime desert groundhemi.dds while preserving baked alpha occlusion.
    Soldiers (RaShaderSM) and vehicles (RaShaderBM) sample groundhemi.dds as their base ambient; leaving
    Karkand's bright sandy daytime hemimap (RGB up to 0.74) made every soldier glow in the dark."""
    img = Image.open(io.BytesIO(dds_bytes)).convert("RGBA")
    a = np.asarray(img).astype(np.float32) / 255.0
    rgb = a[..., :3]
    lum = rgb @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    # Match moonlit terrain GI (~0.07-0.12 cool blue-grey) so soldiers sit naturally in the night
    night_rgb = np.stack([lum * 0.18, lum * 0.21, lum * 0.33], -1) * 0.85 + rgb * 0.04
    out = np.dstack([np.clip(night_rgb, 0.0, 1.0), a[..., 3]])
    tmp = os.path.join(os.environ.get("TEMP", "."), "nf_groundhemi.dds")
    write_dds(tmp, out, mips=True)
    with open(tmp, "rb") as f:
        return f.read()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", default=r"G:\Battlefield 2")
    ap.add_argument("--assets", default=None, help="folder holding nf_sky.dds and nf_sky_preview.png (reuses installed Nightfall sky if omitted)")
    ap.add_argument("--no-vehicles", action="store_true")
    ap.add_argument("--no-combat", action="store_true")
    args = ap.parse_args()

    mod = os.path.join(args.game, "mods", "bf2")
    src = os.path.join(mod, "Levels", SRC)
    dst = os.path.join(mod, "Levels", NAME)

    def load(zp):
        z = zipfile.ZipFile(zp)
        return {i.filename: z.read(i.filename) for i in z.infolist() if not i.is_dir()}

    client, server = load(os.path.join(src, "client.zip")), load(os.path.join(src, "server.zip"))

    def rename(files):
        out = {}
        for n, b in files.items():
            if n.lower().endswith(TEXT_EXT):
                b = re.sub(SRC, NAME, b.decode("latin1"), flags=re.I).encode("latin1")
            else:
                for variant in (SRC, SRC.lower(), SRC.upper()):
                    b = b.replace(variant.encode(), NAME.encode())
            out[n] = b
        return out

    client, server = rename(client), rename(server)
    key = {n.lower(): n for n in server}

    def S(name):
        return key[name.lower()]

    # ---- scan stock objects
    objzips = [os.path.join(mod, "Objects_server.zip"), os.path.join(mod, "Booster_server.zip")]
    clizips = [os.path.join(mod, "Objects_client.zip"), os.path.join(mod, "Booster_client.zip")]
    index = scan_objects(objzips)
    mesh = MeshIndex(clizips)

    # ---- mission: rename the co-op / SP control points
    for n in list(server):
        if re.match(r"gamemodes/(gpm_coop|sp1)/16/", n, re.I):
            t = server[n].decode("latin1")
            for old, new in CP_RENAME.items():
                t = t.replace(old, new)
            server[n] = t.encode("latin1")
    coop_gpo = server[S("gamemodes/gpm_coop/16/GamePlayObjects.con")].decode("latin1")

    # ---- lighting / water
    server[S("Sky.con")] = sky_con().encode()
    server[S("Water.con")] = WATER_CON.encode()

    # ---- templates + combat + vehicles + modern gunplay, appended to Init.con
    nf_dir = "Nightfall/"
    top_run_lines = []
    run_lines = []
    if not args.no_vehicles:
        for vname in VEHICLES:
            lname = f"nf_lamps_{vname}"
            server[f"Objects/Nightfall/{lname}/{lname}.con"] = lens_con(lname).encode("latin1")
            server[f"Objects/Nightfall/{lname}/{lname}.tweak"] = lens_tweak(lname).encode("latin1")
            top_run_lines.append(f"run Objects/Nightfall/{lname}/{lname}.con")
    server["Objects/Nightfall/nf_taclight/nf_taclight.con"] = taclight_con().encode("latin1")
    server["Objects/Nightfall/nf_taclight/nf_taclight.tweak"] = taclight_tweak().encode("latin1")
    top_run_lines.append("run Objects/Nightfall/nf_taclight/nf_taclight.con")
    server[nf_dir + "NF_Templates.con"] = (nf_effects.templates() + extra_templates() + vehicle_templates() + nf_effects.tracer_templates()).encode()
    run_lines.append("run Nightfall/NF_Templates.con")
    if not args.no_combat:
        server[nf_dir + "NF_Combat.con"] = combat_con(index).encode()
        run_lines.append("run Nightfall/NF_Combat.con")
    if not args.no_vehicles:
        server[nf_dir + "NF_Vehicles.con"] = vehicle_attach().encode()
        run_lines.append("run Nightfall/NF_Vehicles.con")
    gunplay_txt, anim1p_files, gunplay_count = nf_gunplay.generate(objzips, clizips, level_name=NAME)
    server[nf_dir + "NF_Gunplay.con"] = gunplay_txt.encode("latin1")
    for rel_path, content in anim1p_files.items():
        raw_inc = content if isinstance(content, bytes) else content.encode("latin1")
        if rel_path.lower().endswith(".inc"):
            server[rel_path] = raw_inc
        client[rel_path] = raw_inc
    run_lines.append("run Nightfall/NF_Gunplay.con")
    init = server[S("Init.con")].decode("latin1")
    top_hdr = "rem *** Generated by BF2Editor *** (Karkand: Nightfall)"
    if top_run_lines:
        top_hdr += "\r\nif v_arg1 == BF2Editor\r\nelse\r\n" + "\r\n".join(top_run_lines) + "\r\nendIf"
    init = init.replace("rem *** Generated by BF2Editor ***", top_hdr, 1)
    init = re.sub(r"GameLogic\.MaximumLevelViewDistance\s+\S+", "GameLogic.MaximumLevelViewDistance 1200", init, flags=re.I)
    init = re.sub(r"renderer\.globalStaticMeshLodDistanceScale\s+\S+", "renderer.globalStaticMeshLodDistanceScale 20", init, flags=re.I)
    init = re.sub(r"renderer\.globalBundleMeshLodDistanceScale\s+\S+", "renderer.globalBundleMeshLodDistanceScale 20", init, flags=re.I)
    init = re.sub(r"renderer\.globalSkinnedMeshLodDistanceScale\s+\S+", "renderer.globalSkinnedMeshLodDistanceScale 20", init, flags=re.I)
    init = re.sub(r"gameLogic\.setDefaultNumberOfTicketsEx 16 2 \d+", "gameLogic.setDefaultNumberOfTicketsEx 16 2 150", init)
    init = re.sub(r"gameLogic\.setBeforeSpawnCamera .*", "gameLogic.setBeforeSpawnCamera -198/168/-70 25/-8/0", init)
    init = init.rstrip() + ("\r\n\r\n"
                            "GameLogic.MaximumLevelViewDistance 1200\r\n"
                            "renderer.globalStaticMeshLodDistanceScale 20\r\n"
                            "renderer.globalBundleMeshLodDistanceScale 20\r\n"
                            "renderer.globalSkinnedMeshLodDistanceScale 20\r\n"
                            "renderer.minCullDistance 1200\r\n"
                            "renderer.maxLightsPerBundledMesh 12\r\n"
                            "renderer.maxLightsPerStaticMesh 12\r\n"
                            "renderer.maxLightsPerSkinnedMesh 12\r\n"
                            "renderer.maxLightsPerTerrainPatch 12\r\n"
                            "renderer.lightCullDistance 800\r\n"
                            "\r\nif v_arg1 == BF2Editor\r\nelse\r\n" + "\r\n".join(run_lines) + "\r\nendIf\r\n")
    server[S("Init.con")] = init.encode("latin1")
    for n in list(server):
        if n.lower() == "overgrowth/overgrowth.con":
            og = server[n].decode("latin1")
            og = re.sub(r"Overgrowth\.viewDistance\s+\S+", "Overgrowth.viewDistance 1200", og, flags=re.I)
            og = re.sub(r"Overgrowth\.viewDistanceScale\s+\S+", "Overgrowth.viewDistanceScale 4", og, flags=re.I)
            server[n] = og.encode("latin1")

    # ---- placed lights appended to StaticObjects.con
    so_name = S("StaticObjects.con")
    so = server[so_name].decode("latin1")
    placed, stats = placements(parse_objects(so), mesh, coop_gpo)
    server[so_name] = (so + placed).encode("latin1")

    # ---- no birds at night
    amb = server[S("AmbientObjects.con")].decode("latin1")
    blocks = re.split(r"(\n(?=rem |Object\.create |ObjectTemplate\.create ))", amb)
    amb = "".join(b for b in blocks if not re.search(r"(Object|ObjectTemplate)\.create (\w+ )?(\w*Bird\w*)", b))
    server[S("AmbientObjects.con")] = amb.encode("latin1")

    # ---- darken daytime groundhemi.dds, surrounding mountains (tx_s0..s7), water/env cubemaps, and HUD minimaps
    env_cube = night_env_cubemap(64)
    for n in list(client):
        low = n.lower()
        if low == "groundhemi.dds":
            client[n] = night_groundhemi(client[n])
            print("darkened groundhemi.dds for night ambient")
        elif low.startswith("colormaps/tx_s") and low.endswith(".dds"):
            client[n] = night_surrounding_colormap(client[n])
            print("darkened surrounding mountain tile:", n)
        elif low in ("water/envmap.dds", "envmaps/envmap0.dds"):
            client[n] = env_cube
            print("replaced daytime cubemap with midnight sky:", n)
        elif low in ("hud/minimap/ingamemap.dds", "hud/minimap/commandermap.dds", "hud/minimap/commandermicromap.dds"):
            img = Image.open(io.BytesIO(client[n]))
            client[n] = dds_from_image(night_tint(img))
            print("night-tinted minimap:", n)
        elif low.startswith("gamemodes/") and low.endswith(".png") and "menumap" in low:
            img = Image.open(io.BytesIO(client[n]))
            buf = io.BytesIO()
            night_tint(img).save(buf, format="PNG")
            client[n] = buf.getvalue()

    # ---- client assets
    tdir = os.path.join(os.environ.get("TEMP", "."), "nf_tex")
    os.makedirs(tdir, exist_ok=True)
    gen_textures.write_dds(os.path.join(tdir, "nf_glow.dds"), gen_textures.glow(), mips=True)
    gen_textures.write_dds(os.path.join(tdir, "nf_moonhalo.dds"), gen_textures.moon_halo(), mips=True)
    gen_textures.write_dds(os.path.join(tdir, "nf_streak.dds"), gen_textures.streak(), mips=True)
    gen_textures.write_dds(os.path.join(tdir, "nf_flame.dds"), gen_textures.flame(), mips=True)
    gen_textures.write_dds(os.path.join(tdir, "nf_headlens.dds"), gen_textures.head_lens(), mips=True)
    gen_textures.write_dds(os.path.join(tdir, "nf_taillens.dds"), gen_textures.tail_lens(), mips=True)
    gen_textures.write_dds(os.path.join(tdir, "nf_canopypanel.dds"), gen_textures.canopy_panel(), mips=True)
    gen_textures.write_dds(os.path.join(tdir, "nf_vehlamps.dds"), gen_textures.veh_lamps(), mips=True)
    gen_textures.write_dds(os.path.join(tdir, "nf_taclight.dds"), gen_textures.taclight(), mips=True)
    for t in ("nf_glow", "nf_moonhalo", "nf_streak", "nf_flame", "nf_headlens", "nf_taillens",
              "nf_canopypanel", "nf_vehlamps", "nf_taclight"):
        raw = open(os.path.join(tdir, t + ".dds"), "rb").read()
        client[nf_dir + t + ".dds"] = raw
        if t in ("nf_headlens", "nf_taillens", "nf_canopypanel", "nf_vehlamps", "nf_taclight"):
            client[f"Objects/Nightfall/textures/{t}.dds"] = raw

    # ---- sculpted 3D SureFire underbarrel tactical flashlight
    from meshes import build_bundled_vehicle_lamps, build_bundled_taclight
    client["Objects/Nightfall/nf_taclight/meshes/nf_taclight.bundledMesh"] = build_bundled_taclight("Objects/Nightfall/textures/nf_taclight.dds")
    lamp_tex = "Objects/Nightfall/textures/nf_vehlamps.dds"
    for name, (_eng, _ey, cls, _fac, hx, hy, hz, tx, ty, tz, _uy) in VEHICLES.items():
        _col, _ndz, _nr2, _nint, _fdz, _fr2, _fint, hr, tw, th = VEHICLE_CLASSES[cls]
        lname = f"nf_lamps_{name}"
        bm_bytes = build_bundled_vehicle_lamps(hx, hy, hz, hr, tx, ty, tz, tw, th, lamp_tex)
        client[f"Objects/Nightfall/{lname}/meshes/{lname}.bundledMesh"] = bm_bytes
    if args.assets:
        client[nf_dir + "nf_sky.dds"] = open(os.path.join(args.assets, "nf_sky.dds"), "rb").read()
    else:
        existing_client = zipfile.ZipFile(os.path.join(dst, "client.zip"))
        client[nf_dir + "nf_sky.dds"] = existing_client.read(nf_dir + "nf_sky.dds")
        existing_client.close()

    # ---- write level
    os.makedirs(os.path.join(dst, "Info"), exist_ok=True)
    for zname, files in (("client.zip", client), ("server.zip", server)):
        tmp = os.path.join(dst, zname + ".tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for n in sorted(files):
                z.writestr(n, files[n])
        os.replace(tmp, os.path.join(dst, zname))

    info_src = os.path.join(src, "Info")
    with open(os.path.join(dst, "Info", f"{NAME}.desc"), "w", newline="\r\n") as f:
        f.write(DESC)
    for fn in os.listdir(info_src):
        low = fn.lower()
        if low.endswith(".png") and ("menumap" in low or low == "favoritemap.png"):
            img = Image.open(os.path.join(info_src, fn))
            target = fn.replace("strike_at_karkand", NAME.lower())
            with open(os.path.join(dst, "Info", target), "wb") as f:
                f.write(dds_from_image(night_tint(img)))
    if args.assets:
        with open(os.path.join(dst, "Info", "loadmap.png"), "wb") as f:
            f.write(dds_from_image(loading_art(os.path.join(args.assets, "nf_sky_preview.png"))))

    print("built", dst)
    print("effect lights tuned:", len(index["effect_lights"]), " tracer weapons:", len(index["tracers"]),
          " gunplay firearms:", gunplay_count, " 1P anim overrides:", len(anim1p_files))
    for k, v in sorted(stats.items()):
        print(f"  {k:28s} {v}")


if __name__ == "__main__":
    main()
