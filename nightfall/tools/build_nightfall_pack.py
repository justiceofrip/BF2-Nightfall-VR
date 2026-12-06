"""Generalized Nightfall Map Pack Builder for Battlefield 2 (BF2 VR & flat BF2).

Generates standalone Nightfall versions of top BF2 maps from stock archives (100% read-only on stock
maps & stock archives). Each generated level keeps the exact character length of its source level so
compiled binary paths in terraindata.raw patch cleanly in place without shifting offsets.

Every generated Nightfall map gets:
  - Native PS2-style moonlit Sky.con aligned to the map's own baked sunDirection & groundhemi
  - Custom midnight starfield skybox (nf_sky.dds) + tight subtle moon halo (zero fog washout)
  - Darkened groundhemi.dds, surrounding terrain tiles (tx_s0..s7), and midnight sky/water cubemaps
  - Nightfall-tinted HUD minimaps (ingameMap, commanderMap, commanderMicromap), spawn menuMaps, and loadmap
  - Auto-placed dynamic streetlamps (lamp_post, lamppost_highway_01/02), floodlights, airfield baselights,
    gas station canopy lights, hangar bay lights, watchtower lamps, rooftop red aviation beacons,
    burning dumpsters/wrecks, market neon, objective illumination flares, and distant AA sky spectacle
  - 3D sculpted weapon taclight (F) + 3D vehicle headlamp/brake shells + 1,200 m view distance
"""
import argparse
import io
import os
import re
import sys
import zipfile

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import build_nightfall as bn        # noqa: E402
import gen_textures                 # noqa: E402
import nf_effects                   # noqa: E402
import nf_gunplay                   # noqa: E402
from meshes import MeshIndex, build_bundled_taclight, build_bundled_vehicle_lamps  # noqa: E402

TEXT_EXT = bn.TEXT_EXT

# (src_folder, dst_folder_same_len, display_name, briefing)
MAP_SPECS = [
    (
        "Sharqi_Peninsula",
        "Sharqi_Nightfall",
        "Sharqi Peninsula: Nightfall",
        "02:15, Sharqi Peninsula. Power is failing across the coastal ridge as USMC and MEC forces battle for the illuminated TV Station under moonlight, burning barricades, and illumination flares.",
    ),
    (
        "Road_To_Jalalabad",
        "NF_Road_Jalalabad",
        "Road to Jalalabad: Nightfall",
        "01:50, Jalalabad. Fires rage through the narrow bazaar streets and junkyard checkpoints. Push into the city under moonlight and burning wrecks; press L to toggle vehicle headlights or your rifle taclight.",
    ),
    (
        "Gulf_of_Oman",
        "NF_Gulf_Oman",
        "Gulf of Oman: Nightfall",
        "03:05, Gulf of Oman. Launch an amphibious night assault from the blacked-out carrier deck onto the lit beachfront hotel, construction crane, and MEC airbase.",
    ),
    (
        "Operation_Clean_Sweep",
        "Clean_Sweep_Nightfall",
        "Clean Sweep: Nightfall",
        "02:45, Operation Clean Sweep. Airfield runway beacons, radar towers, and hangar floodlights pierce the midnight coastal fog as forces fight across the island bridges.",
    ),
    (
        "Dragon_Valley",
        "NF_Dragon_Val",
        "Dragon Valley: Nightfall",
        "03:20, Dragon Valley. Moonlight reflects off the river gorge as US and PLA forces clash across lit power-plant docks, mountain outposts, and airbase hangars.",
    ),
]


def make_sky_con(dst_name, src_sky_text):
    m_sun = re.search(r"Lightmanager\.sunDirection\s+([^\s\r\n]+)", src_sky_text, re.I)
    if m_sun:
        parts = [float(x) for x in m_sun.group(1).split("/")]
        sun_dir = tuple(parts[:3])
    else:
        sun_dir = bn.SUN_DIR
    moon_dir = tuple(-c for c in sun_dir)

    m_hemi = re.search(r"hemiMapManager\.setBaseHemiMap\s+\S+\s+([^\r\n]+)", src_sky_text, re.I)
    hemi_tail = m_hemi.group(1).strip() if m_hemi else "0.000000/0.000000/0.000000 2048.000000 500.000000"

    tex = f"Levels\\{dst_name}\\Nightfall\\"
    return f"""rem *** {dst_name} - PlanetSide 2 moonlit night lighting (generated) ***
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
Lightmanager.sunDirection {bn.fmt(sun_dir)}
Lightmanager.enableSun 1
Lightmanager.effectSunColor 0.16/0.26/0.40
Lightmanager.effectShadowColor 0.04/0.06/0.10
Lightmanager.defaultEffectLightAffectionFactor 1
Lightmanager.hemilerpbias 0.25
Lightmanager.maxLightsPerTerrainPatch 8
Lightmanager.maxLightsPerStaticMesh 8
Lightmanager.maxLightsPerBundledMesh 6
Lightmanager.maxLightsPerSkinnedMesh 6
Lightmanager.lightCullDistance 800
hemiMapManager.setBaseHemiMap Levels/{dst_name}/groundhemi {hemi_tail}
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
Skydome.flareDirection {bn.fmt(moon_dir)}

Renderer.fogColor 18.00/24.00/42.00
Renderer.fogStartEndAndBase 160.00/1100.00/1.50/0.18
"""


def generic_placements(objs, mesh, gpo_text, label):
    out = [
        "",
        "rem ======================================================================",
        f"rem {label} - lights, fires, beacons and flares (generated)",
        "rem ======================================================================",
    ]
    stats = {}

    def put(tpl, pos, yaw=0.0):
        stats[tpl] = stats.get(tpl, 0) + 1
        out.extend([
            f"Object.create {tpl}",
            f"Object.absolutePosition {bn.fmt(pos)}",
            f"Object.rotation {yaw:.1f}/0.0/0.0",
            "Object.layer 1",
            "",
        ])

    lit = []

    def put_lit(tpl, fallback, pos, spacing):
        if all((pos[0] - q[0]) ** 2 + (pos[2] - q[2]) ** 2 >= spacing ** 2 for q in lit):
            lit.append(pos)
            put(tpl, pos)
        elif fallback:
            put(fallback, pos)

    tall_beacons = {
        "chimney_02", "chimney_01", "lrgfactorybuilding", "cement_factory", "dock_crane",
        "house_high_04", "mi_antenna", "house_high_05", "house_high_02_v2", "house_high_02",
        "lrgstrgbuilding_01", "constcrane_55m_02", "silo_02", "midfactorybuilding",
        "us_carrier_wasp_bridge", "com_watertower", "house_high_01", "house_high_06",
    }

    market_idx = 0
    for name, pos, rot in objs:
        n = name.lower()
        yaw = rot[0]

        # Streetlamps (sodium; ~12% dead for failing power grid realism)
        heads = []
        if n == "lamp_post":
            heads = [(1.70, 2.42, 0.0)]
        elif n == "lamppost_highway_01":
            heads = [(-1.05, 2.85, 0.0)]
        elif n == "lamppost_highway_02":
            heads = [(2.15, 2.68, 0.0), (-2.15, 2.68, 0.0)]
        for hd in heads:
            if bn.h01(pos, hd) < 0.12:
                continue
            put_lit("nf_lamp_sodium", "nf_lamp_glow", bn.local_to_world(pos, yaw, hd), bn.LAMP_SPACING)

        # Airfield / military perimeter baselights
        if n == "baselight":
            put_lit("nf_lamp_sodium", "nf_lamp_glow", bn.local_to_world(pos, yaw, (0.0, 0.65, 0.0)), 32.0)

        # Tall rooftop / crane / antenna / carrier red aviation beacons
        if n in tall_beacons:
            t = mesh.top(name)
            if t:
                put("nf_redbeacon_slow", bn.local_to_world(pos, yaw, (t[0], t[1] + 0.4, t[2])))

        # Market stalls (warm tungsten/kerosene lanterns, no sci-fi cyan/magenta neon!), bus stops, floodlights, hangars
        if n.startswith("marketstand"):
            if market_idx % 2 == 0:
                put_lit("nf_lamp_sodium", "nf_lamp_glow", bn.local_to_world(pos, yaw, (0.0, 1.85, 0.0)), 22.0)
            market_idx += 1
        elif n == "bus_stop":
            put_lit("nf_fluoro", "nf_fluoro_glow", bn.local_to_world(pos, yaw, (0.0, 1.0, 0.0)), 22.0)
        elif n == "phonebooth" and bn.h01(pos) > 0.3:
            put("nf_fluoro_glow", bn.local_to_world(pos, yaw, (0.0, 0.95, -0.15)))
        elif n == "floodlight":
            put_lit("nf_floodlight", "nf_lamp_glow", bn.local_to_world(pos, yaw, (-0.07, 5.3, 0.0)), 26.0)
        elif n == "gas_station":
            for lx, lz in ((-7.70, 6.33), (-0.04, 6.33), (7.77, 6.33),
                           (-7.70, 13.21), (-0.04, 13.21), (7.77, 13.21)):
                put("nf_canopypanel", bn.local_to_world(pos, yaw, (lx, -1.86, lz)), yaw)
            put("nf_fluoro_canopy", bn.local_to_world(pos, yaw, (0.0, -2.25, 9.7)))
        elif n in ("mi_hangar_us", "mi_hangar_mec"):
            put_lit("nf_fluoro_canopy", "nf_fluoro_glow", bn.local_to_world(pos, yaw, (0.0, 3.6, 0.0)), 28.0)
        elif n in ("mi_guard_tower_mech", "mi_guard_tower_us"):
            put_lit("nf_lamp_sodium", "nf_lamp_glow", bn.local_to_world(pos, yaw, (0.0, 2.2, 0.0)), 32.0)
            t = mesh.top(name)
            if t:
                put("nf_redbeacon_slow", bn.local_to_world(pos, yaw, (t[0], t[1] + 0.35, t[2])))

        # Grounded BF2 milsim battlefield fires: burning dumpsters, vehicle wrecks, oil-drum burn barrels, stock fires
        if n in ("trash_dumpster", "lrg_trash_dumpster"):
            if bn.h01(pos, n) > 0.15:
                put("ambstat_fire", bn.local_to_world(pos, yaw, (0.0, 0.3, -0.3)))
                put_lit("nf_firelight", "nf_ember", bn.local_to_world(pos, yaw, (0.0, 1.1, 0.0)), bn.FIRE_SPACING)
        elif ("wreck" in n) and ("ship" not in n):
            if bn.h01(pos, n) > 0.10:
                put("ambStat_CivWreck_burning", pos, yaw)
                put_lit("nf_firelight_only", None, bn.local_to_world(pos, yaw, (0.0, 1.6, 0.0)), bn.FIRE_SPACING)
        elif n in ("ambstat_fire", "ambstat_civwreck_burning"):
            put_lit("nf_firelight_only", None, bn.local_to_world(pos, yaw, (0.0, 1.4, 0.0)), bn.FIRE_SPACING)
        elif ("barrel" in n or "oildrum" in n) and bn.h01(pos, n) > 0.68:
            put("ambstat_fire", bn.local_to_world(pos, yaw, (0.0, 0.4, 0.0)))
            put_lit("nf_firelight", "nf_ember", bn.local_to_world(pos, yaw, (0.0, 1.1, 0.0)), 22.0)

    # Realistic parachute illumination flares + battlefield burn fires near contested flags (zero sci-fi sky lasers/flak!)
    cps = []
    for m in re.finditer(r"Object\.create\s+(\S+)\s*\r?\n\s*Object\.absolutePosition\s+(\S+)/(\S+)/(\S+)", gpo_text):
        cp_name = m.group(1)
        if cp_name.lower().startswith("cp"):
            cps.append((cp_name, (float(m.group(2)), float(m.group(3)), float(m.group(4)))))
    if cps:
        step = max(1, len(cps) // 3)
        chosen = cps[::step][:3]
        for i, (_cp_name, c) in enumerate(chosen):
            put(f"nf_illumflare{i}", (c[0] + 10 * (i - 1), c[1] + 58, c[2] - 12))
            put_lit("nf_lamp_sodium", "nf_lamp_glow", (c[0], c[1] + 4.5, c[2]), 30.0)
            put("ambstat_fire", (c[0] + 6.5, c[1] + 0.2, c[2] + 5.5))
            put_lit("nf_firelight", "nf_ember", (c[0] + 6.5, c[1] + 1.2, c[2] + 5.5), bn.FIRE_SPACING)
        cx = sum(c[0] for _, c in cps) / len(cps)
        cy = sum(c[1] for _, c in cps) / len(cps)
        cz = sum(c[2] for _, c in cps) / len(cps)
        put("nf_sky_hflash0", (cx - 95, cy + 22, cz + 190))
        put("nf_sky_hflash1", (cx + 140, cy + 24, cz + 150))

    return "\n".join(out) + "\n", stats


def make_desc(src_desc_text, display_name, briefing):
    txt = re.sub(r"<name>.*?</name>", f"<name> {display_name} </name>", src_desc_text, count=1, flags=re.S | re.I)
    txt = re.sub(r"<briefing>.*?</briefing>", f"<briefing>{briefing}</briefing>", txt, count=1, flags=re.S | re.I)
    return txt


def build_one(game_dir, src_name, dst_name, display_name, briefing, index, mesh, shared_assets):
    assert len(src_name) == len(dst_name), f"Length mismatch: {src_name} ({len(src_name)}) != {dst_name} ({len(dst_name)})"
    mod = os.path.join(game_dir, "mods", "bf2")
    src = os.path.join(mod, "Levels", src_name)
    dst = os.path.join(mod, "Levels", dst_name)
    if not os.path.isdir(src):
        print(f"SKIP {src_name}: not found at {src}")
        return False

    print(f"\n=== Building {display_name} ({src_name} -> {dst_name}) ===")

    def load(zp):
        with zipfile.ZipFile(zp) as z:
            return {i.filename: z.read(i.filename) for i in z.infolist() if not i.is_dir()}

    client = load(os.path.join(src, "client.zip"))
    server = load(os.path.join(src, "server.zip"))

    pat_b = re.compile(re.escape(src_name).encode("ascii"), re.I)
    dst_b = dst_name.encode("ascii")

    def rename(files):
        out = {}
        for n, b in files.items():
            if n.lower().endswith(TEXT_EXT):
                b = re.sub(re.escape(src_name), dst_name, b.decode("latin1"), flags=re.I).encode("latin1")
            else:
                b = pat_b.sub(dst_b, b)
            out[n] = b
        return out

    client, server = rename(client), rename(server)
    key = {n.lower(): n for n in server}

    def S(name):
        return key[name.lower()]

    # ---- Sky.con & Water.con
    src_sky = server[S("Sky.con")].decode("latin1")
    server[S("Sky.con")] = make_sky_con(dst_name, src_sky).encode("latin1")
    if "water.con" in key:
        server[S("Water.con")] = bn.WATER_CON.encode("latin1")

    # ---- Nightfall templates, combat tracers, vehicles, taclight, gunplay
    nf_dir = "Nightfall/"
    top_run_lines = []
    run_lines = []
    for vname in bn.VEHICLES:
        lname = f"nf_lamps_{vname}"
        server[f"Objects/Nightfall/{lname}/{lname}.con"] = bn.lens_con(lname).encode("latin1")
        server[f"Objects/Nightfall/{lname}/{lname}.tweak"] = bn.lens_tweak(lname).encode("latin1")
        top_run_lines.append(f"run Objects/Nightfall/{lname}/{lname}.con")
    server["Objects/Nightfall/nf_taclight/nf_taclight.con"] = bn.taclight_con().encode("latin1")
    server["Objects/Nightfall/nf_taclight/nf_taclight.tweak"] = bn.taclight_tweak().encode("latin1")
    top_run_lines.append("run Objects/Nightfall/nf_taclight/nf_taclight.con")

    nf_effects.TEX = f"Levels\\{dst_name}\\Nightfall\\"
    server[nf_dir + "NF_Templates.con"] = (
        nf_effects.templates() + bn.extra_templates() + bn.vehicle_templates() + nf_effects.tracer_templates()
    ).encode("latin1")
    server[nf_dir + "NF_Combat.con"] = shared_assets["combat"]
    server[nf_dir + "NF_Vehicles.con"] = shared_assets["vehicles"]
    run_lines.extend([
        "run Nightfall/NF_Templates.con",
        "run Nightfall/NF_Combat.con",
        "run Nightfall/NF_Vehicles.con",
    ])

    objzips = [os.path.join(mod, "Objects_server.zip"), os.path.join(mod, "Booster_server.zip")]
    clizips = [os.path.join(mod, "Objects_client.zip"), os.path.join(mod, "Booster_client.zip")]
    gunplay_txt, anim1p_files, _ = nf_gunplay.generate(objzips, clizips, level_name=dst_name)
    server[nf_dir + "NF_Gunplay.con"] = gunplay_txt.encode("latin1")
    for rel_path, content in anim1p_files.items():
        raw_inc = content if isinstance(content, bytes) else content.encode("latin1")
        if rel_path.lower().endswith(".inc"):
            server[rel_path] = raw_inc
        client[rel_path] = raw_inc
    run_lines.append("run Nightfall/NF_Gunplay.con")

    # ---- Init.con (preserve each map's own spawn camera & teams!)
    init = server[S("Init.con")].decode("latin1")
    top_hdr = f"rem *** Generated by BF2Editor *** ({display_name})"
    if top_run_lines:
        top_hdr += "\r\nif v_arg1 == BF2Editor\r\nelse\r\n" + "\r\n".join(top_run_lines) + "\r\nendIf"
    init = init.replace("rem *** Generated by BF2Editor ***", top_hdr, 1)
    init = re.sub(r"GameLogic\.MaximumLevelViewDistance\s+\S+", "GameLogic.MaximumLevelViewDistance 1200", init, flags=re.I)
    init = re.sub(r"renderer\.globalStaticMeshLodDistanceScale\s+\S+", "renderer.globalStaticMeshLodDistanceScale 20", init, flags=re.I)
    init = re.sub(r"renderer\.globalBundleMeshLodDistanceScale\s+\S+", "renderer.globalBundleMeshLodDistanceScale 20", init, flags=re.I)
    init = re.sub(r"renderer\.globalSkinnedMeshLodDistanceScale\s+\S+", "renderer.globalSkinnedMeshLodDistanceScale 20", init, flags=re.I)
    init = init.rstrip() + (
        "\r\n\r\n"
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
        "\r\nif v_arg1 == BF2Editor\r\nelse\r\n" + "\r\n".join(run_lines) + "\r\nendIf\r\n"
    )
    server[S("Init.con")] = init.encode("latin1")

    for n in list(server):
        if n.lower() == "overgrowth/overgrowth.con":
            og = server[n].decode("latin1")
            og = re.sub(r"Overgrowth\.viewDistance\s+\S+", "Overgrowth.viewDistance 1200", og, flags=re.I)
            og = re.sub(r"Overgrowth\.viewDistanceScale\s+\S+", "Overgrowth.viewDistanceScale 4", og, flags=re.I)
            server[n] = og.encode("latin1")

    # ---- Placed Nightfall world lights appended to StaticObjects.con
    gpo_key = next(
        (key[k] for k in ("gamemodes/gpm_coop/16/gameplayobjects.con",
                          "gamemodes/sp1/16/gameplayobjects.con",
                          "gamemodes/gpm_cq/16/gameplayobjects.con",
                          "gamemodes/gpm_cq/64/gameplayobjects.con") if k in key),
        None,
    )
    gpo_text = server[gpo_key].decode("latin1") if gpo_key else ""
    so_name = S("StaticObjects.con")
    so = server[so_name].decode("latin1")
    placed, stats = generic_placements(bn.parse_objects(so), mesh, gpo_text, display_name)
    server[so_name] = (so + placed).encode("latin1")

    # ---- Remove daytime birds
    if "ambientobjects.con" in key:
        amb = server[S("AmbientObjects.con")].decode("latin1")
        blocks = re.split(r"(\n(?=rem |Object\.create |ObjectTemplate\.create ))", amb)
        amb = "".join(b for b in blocks if not re.search(r"(Object|ObjectTemplate)\.create (\w+ )?(\w*Bird\w*)", b))
        server[S("AmbientObjects.con")] = amb.encode("latin1")

    # ---- Darken groundhemi, surrounding terrain tiles, env/water cubemaps, and Nightfall minimap overlays
    env_cube = shared_assets["env_cube"]
    tinted_maps = 0
    for n in list(client):
        low = n.lower()
        if low == "groundhemi.dds":
            client[n] = bn.night_groundhemi(client[n])
        elif low.startswith("colormaps/tx_s") and low.endswith(".dds"):
            client[n] = bn.night_surrounding_colormap(client[n])
        elif (low == "water/envmap.dds" or (low.startswith("envmaps/") and low.endswith(".dds"))):
            client[n] = env_cube
        elif low in ("hud/minimap/ingamemap.dds", "hud/minimap/commandermap.dds", "hud/minimap/commandermicromap.dds", "minimap.dds"):
            img = Image.open(io.BytesIO(client[n]))
            client[n] = bn.dds_from_image(bn.night_tint(img))
            tinted_maps += 1
        elif low.startswith("gamemodes/") and low.endswith(".png") and "menumap" in low:
            img = Image.open(io.BytesIO(client[n]))
            buf = io.BytesIO()
            bn.night_tint(img).save(buf, format="PNG")
            client[n] = buf.getvalue()
            tinted_maps += 1

    # ---- Client Nightfall textures, skybox, and 3D meshes
    for rel, raw in shared_assets["client_files"].items():
        client[rel] = raw

    # ---- Write client.zip & server.zip
    os.makedirs(os.path.join(dst, "Info"), exist_ok=True)
    for zname, files in (("client.zip", client), ("server.zip", server)):
        tmp = os.path.join(dst, zname + ".tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for n in sorted(files):
                z.writestr(n, files[n])
        os.replace(tmp, os.path.join(dst, zname))

    # ---- Info/ (.desc + Nightfall-tinted menuMaps, favoriteMap, and loadmap!)
    info_src = os.path.join(src, "Info")
    desc_src = next((f for f in os.listdir(info_src) if f.lower().endswith(".desc")), None)
    if desc_src:
        raw_desc = open(os.path.join(info_src, desc_src), "r", encoding="latin1").read()
        with open(os.path.join(dst, "Info", f"{dst_name}.desc"), "w", encoding="latin1", newline="\r\n") as f:
            f.write(make_desc(raw_desc, display_name, briefing))
    for fn in os.listdir(info_src):
        low = fn.lower()
        if low.endswith(".png") and ("menumap" in low or low in ("favoritemap.png", "loadmap.png")):
            img = Image.open(os.path.join(info_src, fn))
            target = re.sub(re.escape(src_name), dst_name.lower(), fn, flags=re.I)
            with open(os.path.join(dst, "Info", target), "wb") as f:
                f.write(bn.dds_from_image(bn.night_tint(img)))
            tinted_maps += 1

    total_placed = sum(stats.values())
    print(f"  OK -> {dst} | placed={total_placed} objects ({len(stats)} types) | night-tinted overlays={tinted_maps}")
    for k, v in sorted(stats.items()):
        print(f"    {k:28s} {v}")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", default=r"G:\Battlefield 2")
    ap.add_argument("--maps", nargs="*", default=None, help="Optional subset of source map names to build")
    args = ap.parse_args()

    mod = os.path.join(args.game, "mods", "bf2")
    objzips = [os.path.join(mod, "Objects_server.zip"), os.path.join(mod, "Booster_server.zip")]
    clizips = [os.path.join(mod, "Objects_client.zip"), os.path.join(mod, "Booster_client.zip")]

    print("Scanning stock BF2 objects & meshes (once for all maps)...")
    index = bn.scan_objects(objzips)
    mesh = MeshIndex(clizips)

    # Pre-build shared Nightfall client textures, skybox, 3D meshes, and .con files once
    tdir = os.path.join(os.environ.get("TEMP", "."), "nf_tex_pack")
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

    client_files = {}
    for t in ("nf_glow", "nf_moonhalo", "nf_streak", "nf_flame", "nf_headlens", "nf_taillens",
              "nf_canopypanel", "nf_vehlamps", "nf_taclight"):
        raw = open(os.path.join(tdir, t + ".dds"), "rb").read()
        client_files["Nightfall/" + t + ".dds"] = raw
        if t in ("nf_headlens", "nf_taillens", "nf_canopypanel", "nf_vehlamps", "nf_taclight"):
            client_files[f"Objects/Nightfall/textures/{t}.dds"] = raw

    # Reuse Karkand_Nightfall's proven high-res midnight starfield skybox nf_sky.dds
    knf_client = os.path.join(mod, "Levels", "Karkand_Nightfall", "client.zip")
    with zipfile.ZipFile(knf_client) as zf:
        client_files["Nightfall/nf_sky.dds"] = zf.read("Nightfall/nf_sky.dds")

    # 3D sculpted taclight + vehicle headlamp shells
    client_files["Objects/Nightfall/nf_taclight/meshes/nf_taclight.bundledMesh"] = build_bundled_taclight(
        "Objects/Nightfall/textures/nf_taclight.dds"
    )
    lamp_tex = "Objects/Nightfall/textures/nf_vehlamps.dds"
    for name, (_eng, _ey, cls, _fac, hx, hy, hz, tx, ty, tz, _uy) in bn.VEHICLES.items():
        _col, _ndz, _nr2, _nint, _fdz, _fr2, _fint, hr, tw, th = bn.VEHICLE_CLASSES[cls]
        lname = f"nf_lamps_{name}"
        client_files[f"Objects/Nightfall/{lname}/meshes/{lname}.bundledMesh"] = build_bundled_vehicle_lamps(
            hx, hy, hz, hr, tx, ty, tz, tw, th, lamp_tex
        )

    shared_assets = {
        "combat": bn.combat_con(index).encode("latin1"),
        "vehicles": bn.vehicle_attach().encode("latin1"),
        "env_cube": bn.night_env_cubemap(64),
        "client_files": client_files,
    }

    want = {m.lower() for m in args.maps} if args.maps else None
    built = []
    for src_name, dst_name, display_name, briefing in MAP_SPECS:
        if want and src_name.lower() not in want:
            continue
        if build_one(args.game, src_name, dst_name, display_name, briefing, index, mesh, shared_assets):
            built.append(dst_name)

    print(f"\nDONE! Built {len(built)} Nightfall maps: {', '.join(built)}")


if __name__ == "__main__":
    main()
