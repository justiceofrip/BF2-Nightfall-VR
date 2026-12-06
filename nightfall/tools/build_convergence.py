"""Build Karkand: Nightfall Convergence (Levels/Karkand_Night2142) for Battlefield 2.

Creates a completely standalone BF2 test map leaving Strike_at_Karkand and Karkand_Nightfall
100% untouched:
    <game>/mods/bf2/Levels/Karkand_Night2142/{client.zip, server.zip, Info/}

Note: "Karkand_Night2142" is exactly 17 characters (matching "Strike_at_Karkand") so all
binary terraindata.raw level references patch cleanly in-place, while Info/Karkand_Night2142.desc
presents the level in-game as "Karkand: Nightfall Convergence".

Features:
  - Full Karkand: Nightfall lighting, midnight sky/water cubemaps, darkened distant mountains,
    1,200 m zero-LOD draw distance, PS2 night-sky spectacle, BF4 gunplay + 3D underbarrel taclight.
  - Dual-Coalition Teams:
      * Team 2 (West Coalition: EU + US + 2142 EU) — mixed BF2 Euro Force & US kits + soldiers
      * Team 1 (East Coalition: MEC + PLA + 2142 PAC) — mixed BF2 MEC & China kits + soldiers
  - 6 Ported BF2142 Land Vehicles with native meshes, textures, sounds, AI, tracers, and PS2Light
    headlamp/brake-light/underglow lighting:
      * EU:  A-8 Tiger (eu_tank), AMV-2 Groundhog (eu_apc), MK-15 Bandit (eu_fav)
      * PAC: Type 32 Nekomata Hovertank (as_tank), BTR-4 Romanov (as_apc), UAZ-8 Ocelot (as_fav)
"""
import argparse
import io
import os
import re
import shutil
import sys
import zipfile

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import build_nightfall as bn        # noqa: E402
import gen_textures                 # noqa: E402
import nf_effects                   # noqa: E402
import nf_gunplay                   # noqa: E402
import port_2142                    # noqa: E402
from meshes import MeshIndex, build_bundled_taclight, build_bundled_vehicle_lamps  # noqa: E402

SRC = "Strike_at_Karkand"
NAME = "Karkand_Night2142"
assert len(SRC) == len(NAME), f"{NAME} must be {len(SRC)} chars to patch terraindata.raw in place"

# Sync build_nightfall and nf_effects globals so all textures resolve inside Karkand_Night2142
bn.NAME = NAME
nf_effects.TEX = f"Levels\\{NAME}\\Nightfall\\"

DESC = """<map gsid="0">
	<name> Karkand: Nightfall Convergence </name>
	<briefing>02:40, Karkand — Convergence (EU vs PAC). European Union + US Coalition deploys A-8 Tigers, AMV-2 Groundhogs, MK-15 Bandits and M1A2 Abrams against Pan-Asian Coalition (PAC) Type 32 Nekomata hovertanks, BTR-4 Romanovs, UAZ-8 Ocelots and T-90s. Press L for vehicle blackout, F for weapon taclight.</briefing>
	<music> common/sound/menu/music/load_MEC_music.ogg </music>
	<modes>
		<mode type="gpm_cq">
			<maptype ai="1" players="16" type="assault" locid="GAMEMODE_DESCRIPTION_assault">Night Convergence</maptype>
			<maptype ai="1" players="32" type="assault" locid="GAMEMODE_DESCRIPTION_assault">Night Convergence</maptype>
			<maptype ai="1" players="64" type="assault" locid="GAMEMODE_DESCRIPTION_assault">Night Convergence</maptype>
		</mode>
		<mode type="gpm_coop">
			<maptype ai="1" players="16" type="assault" locid="GAMEMODE_DESCRIPTION_COOP_assault">Nightfall Convergence</maptype>
		</mode>
	</modes>
</map>
"""

# Full per-faction 7-kit rosters (all 4 BF2 factions preloaded in Init.con for live spawn-screen switching!)
FACTION_KITS = {
    "US": [
        ("US_Specops",  "us_light_soldier"),
        ("US_Sniper",   "us_light_soldier"),
        ("US_Assault",  "us_heavy_soldier"),
        ("US_Support",  "us_heavy_soldier"),
        ("US_Engineer", "us_light_soldier"),
        ("US_Medic",    "us_light_soldier"),
        ("US_AT",       "us_heavy_soldier"),
    ],
    "EU": [
        ("EU_Specops",  "eu_soldier"),
        ("EU_Sniper",   "eu_soldier"),
        ("EU_Assault",  "eu_heavy_soldier"),
        ("EU_Support",  "eu_heavy_soldier"),
        ("EU_Engineer", "eu_soldier"),
        ("EU_Medic",    "eu_soldier"),
        ("EU_AT",       "eu_heavy_soldier"),
    ],
    "MEC": [
        ("MEC_Specops",  "mec_light_soldier"),
        ("MEC_Sniper",   "mec_light_soldier"),
        ("MEC_Assault",  "mec_heavy_soldier"),
        ("MEC_Support",  "mec_heavy_soldier"),
        ("MEC_Engineer", "mec_light_soldier"),
        ("MEC_Medic",    "mec_light_soldier"),
        ("MEC_AT",       "mec_heavy_soldier"),
    ],
    "CH": [
        ("CH_Specops",  "ch_light_soldier"),
        ("CH_Sniper",   "ch_light_soldier"),
        ("CH_Assault",  "ch_heavy_soldier"),
        ("CH_Support",  "ch_heavy_soldier"),
        ("CH_Engineer", "ch_light_soldier"),
        ("CH_Medic",    "ch_light_soldier"),
        ("CH_AT",       "ch_heavy_soldier"),
    ],
}

# Full BF2142 EU vs PAC Convergence rosters:
#   Team 1 (PAC 2142): 100% BF2142 PAC futuristic armor + PAC 2142 weapons (Krylov, Shuko, Park 52, Malkov, Baur, Sudnik, Takao)
#   Team 2 (EU 2142):  100% BF2142 EU futuristic armor + EU 2142 weapons (SCAR 11, Bianchi, Moretti, Turcotte, Lambert, Voss, Mitchell, Pereira)
COALITION_KITS = {
    (1, 0): ("PAC2142_Specops",  "pac_light_soldier"),
    (1, 1): ("PAC2142_Sniper",   "pac_light_soldier"),
    (1, 2): ("PAC2142_Assault",  "pac_heavy_soldier"),
    (1, 3): ("PAC2142_Support",  "pac_heavy_soldier"),
    (1, 4): ("PAC2142_Engineer", "pac_light_soldier"),
    (1, 5): ("PAC2142_Medic",    "pac_light_soldier"),
    (1, 6): ("PAC2142_AT",       "pac_heavy_soldier"),
    (2, 0): ("EU2142_Specops",   "eu2142_light_soldier"),
    (2, 1): ("EU2142_Sniper",    "eu2142_light_soldier"),
    (2, 2): ("EU2142_Assault",   "eu2142_heavy_soldier"),
    (2, 3): ("EU2142_Support",   "eu2142_heavy_soldier"),
    (2, 4): ("EU2142_Engineer",  "eu2142_light_soldier"),
    (2, 5): ("EU2142_Medic",     "eu2142_light_soldier"),
    (2, 6): ("EU2142_AT",        "eu2142_heavy_soldier"),
}


def build_faction_hud_con():
    """Add 5 clickable native BF2 faction-picker buttons (US, EU, MEC, PLA, MIX) directly onto SpawnMenu."""
    out = [
        "rem ==== Karkand: Nightfall Convergence - Live 4-Faction Spawn Screen Picker ====",
        "hudBuilder.createSplitNode SpawnMenu ConvFactionBar",
        "",
    ]
    buttons = [
        ("US",  "US",  10,  2, "US",  "flag_us",  FACTION_KITS["US"]),
        ("EU",  "EU",  68,  2, "EU",  "flag_eu",  FACTION_KITS["EU"]),
        ("MEC", "MEC", 126, 1, "MEC", "flag_mec", FACTION_KITS["MEC"]),
        ("PLA", "PLA", 184, 1, "CH",  "flag_ch",  FACTION_KITS["CH"]),
        ("MIX", "MIX", 242, 0, None,  None,       None),
    ]
    for bid, label, x, team, tname, tflag, kits in buttons:
        out += [
            f"hudBuilder.createButtonNode ConvFactionBar ConvFacBtn_{bid} {x} 542 54 18",
            "hudBuilder.setButtonNodeTexture 1 Ingame/Respawn/button_longLight3.tga",
            "hudBuilder.setButtonNodeTexture 2 Ingame/Respawn/button_longLight3.tga",
            "hudBuilder.setButtonNodeTexture 3 Ingame/Respawn/button_longLight4.tga",
            'hudBuilder.setButtonNodeConCmd "sv.autoBalanceTeam 0" 3',
        ]
        if kits is not None:
            out.append(f'hudBuilder.setButtonNodeConCmd "gameLogic.setTeamName {team} {tname}" 3')
            out.append(f'hudBuilder.setButtonNodeConCmd "gameLogic.setTeamFlag {team} {tflag}" 3')
            for slot, (kname, sname) in enumerate(kits):
                out.append(f'hudBuilder.setButtonNodeConCmd "gameLogic.setKit {team} {slot} {kname} {sname}" 3')
            out.append(f'hudBuilder.setButtonNodeConCmd "spawnManager.setPlayerTeam {team}" 3')
        else:
            out.append('hudBuilder.setButtonNodeConCmd "gameLogic.setTeamName 1 MEC" 3')
            out.append('hudBuilder.setButtonNodeConCmd "gameLogic.setTeamFlag 1 flag_mec" 3')
            out.append('hudBuilder.setButtonNodeConCmd "gameLogic.setTeamName 2 US" 3')
            out.append('hudBuilder.setButtonNodeConCmd "gameLogic.setTeamFlag 2 flag_us" 3')
            for (tm, slot), (kname, sname) in sorted(COALITION_KITS.items()):
                out.append(f'hudBuilder.setButtonNodeConCmd "gameLogic.setKit {tm} {slot} {kname} {sname}" 3')
        out += [
            'hudBuilder.setButtonNodeConCmd "sound.playSound rosePress" 0',
            'hudBuilder.setButtonNodeConCmd "sound.playSound roseOver" 1',
            f"hudBuilder.createTextNode ConvFactionBar ConvFacLbl_{bid} {x} 544 54 14",
            "hudBuilder.setTextNodeStyle Fonts/hudFontLocalBold_9.dif 0",
            "hudBuilder.setNodeColor 1 0.792 0.043 1",
            f"hudBuilder.setTextNodeString {label}",
            "",
        ]
    return "\r\n".join(out) + "\r\n"

# Verified obstacle-free asphalt coordinates for ported BF2142 vehicles
# (spawner_suffix, anchor_hint, team1_veh, team2_veh, pos_str, rot_str)
CONV_SPAWNERS = [
    # US_Firebase (Team 2 staging lot — wide-spaced >= 18m from stock LAV-25 / M1A2 / HMMWV)
    ("conv_us_eu_tank",  "gasstation", "as_tank", "eu_tank", "-158.000/161.300/-278.000", "0.000/0.000/0.000"),
    ("conv_us_eu_apc",   "gasstation", "as_apc",  "eu_apc",  "-146.500/161.300/-294.000", "0.000/0.000/0.000"),
    ("conv_us_eu_fav",   "gasstation", "as_fav",  "eu_fav",  "-146.500/161.300/-250.000", "0.000/0.000/0.000"),
    # Captured PAC Nekomata Hovertank parked cleanly ahead of the Abrams (19m clearance)
    ("conv_us_as_tank",  "gasstation", "as_tank", "as_tank", "-154.000/161.300/-310.000", "90.000/0.000/0.000"),
    # Red_Market (Team 1 East Coalition motor pool — bots drive these right into the city!)
    ("conv_mkt_as_tank", "market",     "as_tank", "eu_tank", "-155.000/149.800/214.000",  "-90.000/0.000/0.000"),
    ("conv_mkt_as_apc",  "market",     "as_apc",  "eu_apc",  "-146.000/149.800/208.000",  "-90.000/0.000/0.000"),
    ("conv_mkt_as_fav",  "market",     "as_fav",  "eu_fav",  "-156.000/149.800/204.000",  "-90.000/0.000/0.000"),
]


def inject_convergence_spawners(gpo_text):
    """Inject BF2142 vehicle ObjectSpawner templates and host instances into a GamePlayObjects.con."""
    # Find controlPointId for gasstation (US Firebase) and market (Red Market) in this gamemode file
    cp_ids = {}
    cur_obj = None
    cur_cp = None
    for line in gpo_text.splitlines():
        ls = line.strip()
        m = re.match(r"(?i)^Object\.create\s+(\S+)", ls)
        if m:
            if cur_obj and cur_cp is not None:
                low = cur_obj.lower()
                if ("gasstation" in low or "us_firebase" in low) and "gasstation" not in cp_ids:
                    cp_ids["gasstation"] = cur_cp
                elif ("market" in low or "red_market" in low) and "market" not in cp_ids:
                    cp_ids["market"] = cur_cp
            cur_obj = m.group(1)
            cur_cp = None
        elif ls.lower().startswith("object.setcontrolpointid "):
            cur_cp = ls.split()[1]
    if cur_obj and cur_cp is not None:
        low = cur_obj.lower()
        if ("gasstation" in low or "us_firebase" in low) and "gasstation" not in cp_ids:
            cp_ids["gasstation"] = cur_cp
        elif ("market" in low or "red_market" in low) and "market" not in cp_ids:
            cp_ids["market"] = cur_cp

    if not cp_ids:
        return gpo_text, 0

    # Find layer used by existing vehicle spawners (default 6)
    m_layer = re.search(r"(?i)Object\.layer\s+(\d+)", gpo_text)
    layer = m_layer.group(1) if m_layer else "6"

    tpl_blocks = []
    inst_blocks = []
    added = 0
    for sname, anchor, t1_veh, t2_veh, pos, rot in CONV_SPAWNERS:
        if anchor not in cp_ids:
            continue
        added += 1
        tpl_blocks.append(
            f"\r\nrem [ObjectSpawnerTemplate: {sname}]\r\n"
            f"ObjectTemplate.create ObjectSpawner {sname}\r\n"
            f"ObjectTemplate.activeSafe ObjectSpawner {sname}\r\n"
            f"ObjectTemplate.modifiedByUser convergence\r\n"
            f"ObjectTemplate.isNotSaveable 1\r\n"
            f"ObjectTemplate.hasMobilePhysics 0\r\n"
            f"ObjectTemplate.setObjectTemplate 1 {t1_veh}\r\n"
            f"ObjectTemplate.setObjectTemplate 2 {t2_veh}\r\n"
            f"ObjectTemplate.minSpawnDelay 20\r\n"
            f"ObjectTemplate.maxSpawnDelay 45\r\n"
        )
        inst_blocks.append(
            f"\r\n   rem [ObjectSpawner: {sname}]\r\n"
            f"   Object.create {sname}\r\n"
            f"   Object.absolutePosition {pos}\r\n"
            f"   Object.rotation {rot}\r\n"
            f"   Object.setControlPointId {cp_ids[anchor]}\r\n"
            f"   Object.layer {layer}\r\n"
        )

    if not added:
        return gpo_text, 0

    # Insert template definitions right before `if v_arg1 == host`
    m_host = re.search(r"(?im)^if\s+v_arg1\s*==\s*host\b", gpo_text)
    if not m_host:
        return gpo_text, 0
    gpo_text = gpo_text[:m_host.start()] + "".join(tpl_blocks) + "\r\n" + gpo_text[m_host.start():]

    # Insert host Object.create instances right before the final `endIf` of the host block
    idx_endif = gpo_text.lower().rfind("endif")
    if idx_endif == -1:
        return gpo_text, 0
    gpo_text = gpo_text[:idx_endif] + "".join(inst_blocks) + "\r\n" + gpo_text[idx_endif:]
    return gpo_text, added


def patch_coalition_kits(init_text):
    """Set Team 1 = CH (PLA + MEC / 2142 PAC) and Team 2 = EU (Euro Force + US / 2142 EU), matching stock GreatWall."""
    init_text = re.sub(r'(?i)gameLogic\.setTeamName\s+1\s+"[^"]+"', 'gameLogic.setTeamName 1 "CH"', init_text)
    init_text = re.sub(r'(?i)gameLogic\.setTeamName\s+2\s+"[^"]+"', 'gameLogic.setTeamName 2 "EU"', init_text)
    init_text = re.sub(r'(?i)gameLogic\.setTeamLanguage\s+1\s+"[^"]+"', 'gameLogic.setTeamLanguage 1 "Chinese"', init_text)
    init_text = re.sub(r'(?i)gameLogic\.setTeamLanguage\s+2\s+"[^"]+"', 'gameLogic.setTeamLanguage 2 "EU"', init_text)
    init_text = re.sub(r'(?i)gameLogic\.setTeamFlag\s+1\s+"[^"]+"', 'gameLogic.setTeamFlag 1 "flag_ch"', init_text)
    init_text = re.sub(r'(?i)gameLogic\.setTeamFlag\s+2\s+"[^"]+"', 'gameLogic.setTeamFlag 2 "flag_eu"', init_text)

    out = []
    for line in init_text.splitlines():
        m = re.match(r'(?i)^\s*gameLogic\.setKit\s+(\d+)\s+(\d+)\s+"[^"]+"\s+"[^"]+"', line)
        if m:
            team, slot = int(m.group(1)), int(m.group(2))
            if (team, slot) in COALITION_KITS:
                kit, sol = COALITION_KITS[(team, slot)]
                out.append(f'gameLogic.setKit {team} {slot} "{kit}" "{sol}"')
                continue
        out.append(line)
    return "\r\n".join(out) + "\r\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", default=r"G:\Battlefield 2")
    ap.add_argument("--bf2142", default=port_2142.BF2142_DEFAULT)
    args = ap.parse_args()

    mod = os.path.join(args.game, "mods", "bf2")
    src = os.path.join(mod, "Levels", SRC)
    nf_ref = os.path.join(mod, "Levels", "Karkand_Nightfall")
    dst = os.path.join(mod, "Levels", NAME)

    def load(zp):
        with zipfile.ZipFile(zp) as z:
            return {i.filename: z.read(i.filename) for i in z.infolist() if not i.is_dir()}

    client, server = load(os.path.join(src, "client.zip")), load(os.path.join(src, "server.zip"))

    def rename(files):
        out = {}
        for n, b in files.items():
            if n.lower().endswith(bn.TEXT_EXT):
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

    # ---- scan stock BF2 + Euro Force Booster objects
    objzips = [os.path.join(mod, "Objects_server.zip"), os.path.join(mod, "Booster_server.zip")]
    clizips = [os.path.join(mod, "Objects_client.zip"), os.path.join(mod, "Booster_client.zip")]
    index = bn.scan_objects(objzips)
    mesh = MeshIndex(clizips)

    # ---- port all 6 BF2142 vehicles + 4 BF2142 EU/PAC soldiers + 16 BF2142 weapons + 14 EU/PAC 2142 kits
    p2142_srv, p2142_cli, p2142_runs, p2142_ai_runs, p2142_attach = port_2142.port_vehicles(args.bf2142)
    s2142_srv, s2142_cli, s2142_runs = port_2142.port_soldiers(args.bf2142, bf2_mod_dir=mod)
    w2142_srv, w2142_cli, w2142_runs = port_2142.port_weapons(args.bf2142)
    k2142_srv, k2142_runs = port_2142.build_2142_kits()

    all_2142_srv = {}
    all_2142_srv.update(p2142_srv)
    all_2142_srv.update(w2142_srv)
    all_2142_srv.update(k2142_srv)
    all_2142_cli = {}
    all_2142_cli.update(p2142_cli)
    all_2142_cli.update(w2142_cli)
    errs = port_2142.verify_ported(all_2142_srv, all_2142_cli, bf2_mod_dir=mod)
    if errs:
        raise RuntimeError(f"BF2142 port verification failed ({len(errs)} errors): {errs[:10]}")

    server.update(all_2142_srv)
    server.update(s2142_srv)
    client.update(all_2142_cli)
    client.update(s2142_cli)

    # ---- mission: rename co-op / SP control points + inject BF2142 vehicle spawners into ALL gamemodes
    spawner_totals = {}
    for n in list(server):
        nl = n.lower()
        if re.match(r"gamemodes/(gpm_coop|sp1)/16/", nl):
            t = server[n].decode("latin1")
            for old, new in bn.CP_RENAME.items():
                t = t.replace(old, new)
            server[n] = t.encode("latin1")
        if nl.startswith("gamemodes/") and nl.endswith("gameplayobjects.con"):
            t = server[n].decode("latin1")
            t, cnt = inject_convergence_spawners(t)
            server[n] = t.encode("latin1")
            spawner_totals[n] = cnt
    coop_gpo = server[S("gamemodes/gpm_coop/16/GamePlayObjects.con")].decode("latin1")

    # Keep ai/AI.ai 100% stock BF2 (all 6 ported 2142 vehicles now bind directly to BF2's pre-registered
    # USTNK_M1A2, T90AI, Lav25, Btr90, usjep_hmmwv, and Vodnik AI templates!)

    # ---- lighting / water
    server[S("Sky.con")] = bn.sky_con().encode("latin1")
    server[S("Water.con")] = bn.WATER_CON.encode("latin1")

    # ---- Nightfall templates + combat + vehicles (BF2 + 2142) + modern BF4 gunplay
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
    # Load BF2142 EU & PAC soldiers, 16 BF2142 weapons, and 14 EU2142/PAC2142 kits BEFORE gameLogic.setKit!
    top_run_lines.extend(s2142_runs)
    top_run_lines.extend(w2142_runs)
    top_run_lines.extend(k2142_runs)

    # Load all 6 ported BF2142 vehicles at the bottom of Init.con (matching Taraba_Quarry),
    # right before NF_Templates.con / NF_Vehicles.con!
    run_lines.extend(p2142_runs)

    server[nf_dir + "NF_Templates.con"] = (
        bn.nf_effects.templates() + bn.extra_templates() + bn.vehicle_templates() + bn.nf_effects.tracer_templates()
    ).encode("latin1")
    run_lines.append("run Nightfall/NF_Templates.con")
    server[nf_dir + "NF_Combat.con"] = bn.combat_con(index).encode("latin1")
    run_lines.append("run Nightfall/NF_Combat.con")
    server[nf_dir + "NF_Vehicles.con"] = (bn.vehicle_attach() + "\r\n" + p2142_attach).encode("latin1")
    run_lines.append("run Nightfall/NF_Vehicles.con")

    gunplay_txt, anim1p_files, gunplay_count = nf_gunplay.generate(objzips, clizips, level_name=NAME)
    server[nf_dir + "NF_Gunplay.con"] = gunplay_txt.encode("latin1")
    for rel_path, content in anim1p_files.items():
        raw_inc = content if isinstance(content, bytes) else content.encode("latin1")
        if rel_path.lower().endswith(".inc"):
            server[rel_path] = raw_inc
        client[rel_path] = raw_inc
    run_lines.append("run Nightfall/NF_Gunplay.con")

    # ---- Init.con: Dual-Coalition EU/US vs MEC/PLA + 1,200 m view distance + ported vehicles + solo team switch
    init = server[S("Init.con")].decode("latin1")
    top_hdr = ("rem *** Generated by BF2Editor *** (Karkand: Nightfall Convergence)\r\n"
               "if v_arg1 == BF2Editor\r\nelse\r\n" + "\r\n".join(top_run_lines) + "\r\nendIf")
    init = init.replace("rem *** Generated by BF2Editor ***", top_hdr, 1)
    init = patch_coalition_kits(init)
    init = re.sub(r"GameLogic\.MaximumLevelViewDistance\s+\S+", "GameLogic.MaximumLevelViewDistance 1200", init, flags=re.I)
    init = re.sub(r"renderer\.globalStaticMeshLodDistanceScale\s+\S+", "renderer.globalStaticMeshLodDistanceScale 20", init, flags=re.I)
    init = re.sub(r"renderer\.globalBundleMeshLodDistanceScale\s+\S+", "renderer.globalBundleMeshLodDistanceScale 20", init, flags=re.I)
    init = re.sub(r"renderer\.globalSkinnedMeshLodDistanceScale\s+\S+", "renderer.globalSkinnedMeshLodDistanceScale 20", init, flags=re.I)
    init = re.sub(r"gameLogic\.setDefaultNumberOfTicketsEx 16 2 \d+", "gameLogic.setDefaultNumberOfTicketsEx 16 2 180", init)
    init = re.sub(r"gameLogic\.setBeforeSpawnCamera .*", "gameLogic.setBeforeSpawnCamera -198/168/-70 25/-8/0", init)
    init = init.rstrip() + ("\r\n\r\n"
                            "sv.autoBalanceTeam 0\r\n"
                            "sv.numPlayersNeededToStart 1\r\n"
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

    # ---- placed night lights + PS2 night-sky spectacle in StaticObjects.con
    so_name = S("StaticObjects.con")
    so = server[so_name].decode("latin1")
    placed, stats = bn.placements(bn.parse_objects(so), mesh, coop_gpo)
    server[so_name] = (so + placed).encode("latin1")

    # ---- no birds at night
    amb = server[S("AmbientObjects.con")].decode("latin1")
    blocks = re.split(r"(\n(?=rem |Object\.create |ObjectTemplate\.create ))", amb)
    amb = "".join(b for b in blocks if not re.search(r"(Object|ObjectTemplate)\.create (\w+ )?(\w*Bird\w*)", b))
    server[S("AmbientObjects.con")] = amb.encode("latin1")

    # ---- darken daytime groundhemi, surrounding mountains, water/env cubemaps, and minimaps
    env_cube = bn.night_env_cubemap(64)
    for n in list(client):
        low = n.lower()
        if low == "groundhemi.dds":
            client[n] = bn.night_groundhemi(client[n])
        elif low.startswith("colormaps/tx_s") and low.endswith(".dds"):
            client[n] = bn.night_surrounding_colormap(client[n])
        elif low in ("water/envmap.dds", "envmaps/envmap0.dds"):
            client[n] = env_cube
        elif low in ("hud/minimap/ingamemap.dds", "hud/minimap/commandermap.dds", "hud/minimap/commandermicromap.dds"):
            img = Image.open(io.BytesIO(client[n]))
            client[n] = bn.dds_from_image(bn.night_tint(img))
        elif low.startswith("gamemodes/") and low.endswith(".png") and "menumap" in low:
            img = Image.open(io.BytesIO(client[n]))
            buf = io.BytesIO()
            bn.night_tint(img).save(buf, format="PNG")
            client[n] = buf.getvalue()

    # ---- Nightfall procedural textures & meshes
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

    client["Objects/Nightfall/nf_taclight/meshes/nf_taclight.bundledMesh"] = build_bundled_taclight(
        "Objects/Nightfall/textures/nf_taclight.dds"
    )
    lamp_tex = "Objects/Nightfall/textures/nf_vehlamps.dds"
    for name, (_eng, _ey, cls, _fac, hx, hy, hz, tx, ty, tz, _uy) in bn.VEHICLES.items():
        _col, _ndz, _nr2, _nint, _fdz, _fr2, _fint, hr, tw, th = bn.VEHICLE_CLASSES[cls]
        lname = f"nf_lamps_{name}"
        client[f"Objects/Nightfall/{lname}/meshes/{lname}.bundledMesh"] = build_bundled_vehicle_lamps(
            hx, hy, hz, hr, tx, ty, tz, tw, th, lamp_tex
        )

    # Reuse the verified midnight sky texture from Karkand_Nightfall/client.zip (read-only!)
    with zipfile.ZipFile(os.path.join(nf_ref, "client.zip")) as nf_z:
        client[nf_dir + "nf_sky.dds"] = nf_z.read(nf_dir + "nf_sky.dds")

    # ---- write standalone level archives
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
                f.write(bn.dds_from_image(bn.night_tint(img)))
    nf_loadmap = os.path.join(nf_ref, "Info", "loadmap.png")
    if os.path.exists(nf_loadmap):
        shutil.copyfile(nf_loadmap, os.path.join(dst, "Info", "loadmap.png"))

    print(f"BUILT {dst} successfully!")
    print(f"  Ported 2142 vehicles: {len(port_2142.PORTED_VEHICLES)} ({len(p2142_srv)} srv / {len(p2142_cli)} cli files)")
    print(f"  Gunplay firearms (incl. Euro Force): {gunplay_count}")
    print(f"  Injected 2142 spawners by gamemode: {spawner_totals}")


if __name__ == "__main__":
    main()
