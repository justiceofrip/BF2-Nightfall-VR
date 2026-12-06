"""Port core Battlefield 2142 land vehicles cleanly into a Battlefield 2 level archive.

Reads BF2142 archives strictly READ-ONLY from the user's local BF2142 install:
    - Objects/Vehicles_server.zip
    - Objects/Vehicles_client.zip
    - Sound_client.zip

Produces in-memory dicts of (server_files, client_files, init_run_lines, vehicle_attach_con)
ready to pack into a standalone BF2 level's server.zip / client.zip without touching any
stock BF2 or BF2142 files.
"""
import os
import re
import zipfile

BF2142_DEFAULT = r"G:\2142\Battlefield 2142 Deluxe\mods\bf2142"

# Exact per-vehicle metadata, HUD remaps, and PS2Light tagZ + rear/under glow positions.
# tagZ values sit cleanly above all stock BF2 maxChildZ values (2.30..5.00) so dinput8.dll
# identifies each ported 2142 vehicle with 100% accuracy and zero collisions.
PORTED_VEHICLES = {
    "eu_tank": {
        "faction": "us",
        "cls": "mbt",
        "tag_z": 6.10,
        "ty": 0.40, "tz": -4.16, "uy": -0.55,
        "hud_icon": r"Ingame\Vehicles\Icons\Hud\VehicleIcons\m1a2.tga",
        "minimap_icon": r"Ingame\Vehicles\Icons\Minimap\mini_Tank.tga",
        "type_icon": r"Ingame\Vehicles\Icons\Hud\MenuIcons\menuIcon_tank.tga",
        "weapon_gui_index": 14,
        "names": {
            "KILLMESSAGE_VEHICLE_eu_tank": "A-8 Tiger",
            "KILLMESSAGE_VEHICLE_eu_tank_mg": "A-8 Tiger MG",
        },
        "vexp": "e_vexp_tank",
        "tracer_mg": "p_tracer_r",
    },
    "as_tank": {
        "faction": "mec",
        "cls": "mbt",
        "tag_z": 6.50,
        "ty": 0.15, "tz": -3.40, "uy": -0.60,
        "hud_icon": r"Ingame\Vehicles\Icons\Hud\VehicleIcons\t90.tga",
        "minimap_icon": r"Ingame\Vehicles\Icons\Minimap\mini_Tank.tga",
        "type_icon": r"Ingame\Vehicles\Icons\Hud\MenuIcons\menuIcon_tank.tga",
        "weapon_gui_index": 7,
        "names": {
            "KILLMESSAGE_VEHICLE_as_tank": "Type 32 Nekomata",
            "KILLMESSAGE_VEHICLE_as_tank_mg": "Nekomata MG",
        },
        "vexp": "e_vexp_tank",
        "tracer_mg": "p_tracer_r",
    },
    "eu_apc": {
        "faction": "us",
        "cls": "apc",
        "tag_z": 6.90,
        "ty": 0.55, "tz": -3.86, "uy": -0.55,
        "hud_icon": r"Ingame\Vehicles\Icons\Hud\VehicleIcons\lav25.tga",
        "minimap_icon": r"Ingame\Vehicles\Icons\Minimap\mini_APC.tga",
        "type_icon": r"Ingame\Vehicles\Icons\Hud\MenuIcons\menuIcon_apc.tga",
        "weapon_gui_index": 15,
        "names": {
            "KILLMESSAGE_VEHICLE_eu_apc": "AMV-2 Groundhog",
            "KILLMESSAGE_VEHICLE_eu_apc_mg": "Groundhog MG",
            "KILLMESSAGE_VEHICLE_eu_apc_mortar": "Groundhog Mortar",
        },
        "vexp": "e_vexp_btr90",
        "tracer_mg": "p_tracer_r",
    },
    "as_apc": {
        "faction": "mec",
        "cls": "apc",
        "tag_z": 7.30,
        "ty": 0.35, "tz": -4.24, "uy": -0.65,
        "hud_icon": r"Ingame\Vehicles\Icons\Hud\VehicleIcons\btr90.tga",
        "minimap_icon": r"Ingame\Vehicles\Icons\Minimap\mini_APC.tga",
        "type_icon": r"Ingame\Vehicles\Icons\Hud\MenuIcons\menuIcon_apc.tga",
        "weapon_gui_index": 33,
        "names": {
            "KILLMESSAGE_VEHICLE_as_apc": "BTR-4 Romanov",
            "KILLMESSAGE_VEHICLE_as_apc_mg": "Romanov MG",
            "KILLMESSAGE_VEHICLE_as_apc_mortar": "Romanov Mortar",
        },
        "vexp": "e_vexp_btr90",
        "tracer_mg": "p_tracer_r",
    },
    "eu_fav": {
        "faction": "us",
        "cls": "buggy",
        "tag_z": 7.70,
        "ty": 0.28, "tz": -2.08, "uy": -0.45,
        "hud_icon": r"Ingame\Vehicles\Icons\Hud\VehicleIcons\hummer.tga",
        "minimap_icon": r"Ingame\Vehicles\Icons\Minimap\mini_Jeep.tga",
        "type_icon": r"Ingame\Vehicles\Icons\Hud\MenuIcons\menuIcon_jeep.tga",
        "weapon_gui_index": 0,
        "names": {
            "KILLMESSAGE_VEHICLE_eu_fav": "MK-15 Bandit",
            "KILLMESSAGE_VEHICLE_eu_fav_mg": "Bandit MG",
        },
        "vexp": "e_vexp_armoredcar_small",
        "tracer_mg": "p_tracer_r",
    },
    "as_fav": {
        "faction": "mec",
        "cls": "buggy",
        "tag_z": 8.10,
        "ty": 0.30, "tz": -1.74, "uy": -0.45,
        "hud_icon": r"Ingame\Vehicles\Icons\Hud\VehicleIcons\vodnic.tga",
        "minimap_icon": r"Ingame\Vehicles\Icons\Minimap\mini_Jeep.tga",
        "type_icon": r"Ingame\Vehicles\Icons\Hud\MenuIcons\menuIcon_jeep.tga",
        "weapon_gui_index": 0,
        "names": {
            "KILLMESSAGE_VEHICLE_as_fav": "UAZ-8 Ocelot",
            "KILLMESSAGE_VEHICLE_as_fav_mg": "Ocelot MG",
        },
        "vexp": "e_vexp_armoredcar_small",
        "tracer_mg": "p_tracer_r",
    },
}

# BF2142 armor/wheel material IDs -> verified native BF2 MaterialManagerDefine.con IDs
MAT_REMAP = {
    4300: 30,   # Armor_5_tank_front
    4301: 29,   # Armor_4_tank_sides
    4302: 28,   # Armor_3_tank_rear_top
    4350: 86,   # Tank_tracks
    4351: 86,   # Tank_tracks (hover pads)
    4399: 29,   # Tank default
    4400: 27,   # Armor_2_light_armored_vehicles
    4401: 27,   # Armor_2_light_armored_vehicles
    4402: 26,   # Armor_1_metal_plating
    4450: 102,  # Rubber_heavy
    4499: 27,   # APC default
    4500: 26,   # Armor_1_metal_plating
    4501: 1016, # Armor_Penetrable_Cloth
    4550: 102,  # Rubber_heavy
    4599: 26,   # FAV default
}

# BF2142-only ObjectTemplate.* properties not supported by BF2.exe
STRIP_OT_PROPS = {
    "helphud.helpstringkey",
    "helphud.helpsoundkey",
    "warninghud.setfirstwarningsound",
    "warninghud.setsecondwarningsound",
    "warninghud.setwarningicon",
    "warninghud.setwarningtype",
    "activedefenseenabled",
    "allowemoteanimation",
    "ammo.allowreplenish",
    "armor.empdamagenumstep",
    "armor.empleveltime",
    "armor.takesempdamage",
    "centerofmassoffset",
    "detonation.isempweapon",
    "frilatbrakemod",
    "hitimpactmodifier",
    "ignoreparentrotation",
    "maintaincameraonexittoothervehicle",
    "multiply",
    "nametolookat",
    "offsettolookat",
    "regulatevector",
    "sound.muteonfire",
    "takeoverinput",
    "vehiclehud.enablepostprocessingonguiindex",
    "vehiclehud.minimapinfo",
    "vehiclehud.showonesecondarygunnerangle",
    "vehiclehud.zoomonminimap",
    "weaponhud.enablepostprocessingonguiindex",
    "weaponhud.altguiindex",
    "weaponhud.weaponicon",
    "zoom.preventzoomwhen3p",
    "zoom.zoomoutonreload",
    "zoom.zoomwhenbusy",
}

# BF2142-only external templates to remove cleanly (along with their immediately following setPosition/setRotation)
STRIP_TEMPLATES = {
    "magneticobject",
    "ads_land",
    "e_emp_mech",
    "e_emp_fav",
    "e_as_tank_eng",
    "e_sfx_nitro",
    "e_uav_eyeglow",
    "pod_launcher_cq",
    "pod_launcher",
    "web_antigrav",
    "s_eu_tank_empshutdown",
    "s_as_tank_empshutdown",
    "s_eu_apc_empshutdown",
    "s_as_apc_empshutdown",
    "s_eu_fav_empshutdown",
    "s_as_fav_empshutdown",
    "eu_tank_emp_trigger",
    "as_tank_empeffect",
    "eu_apc_emp_effect_trigger",
    "as_apc_emp_effect_trigger",
    "eu_fav_emp_trigger",
    "as_fav_emp_trigger",
}

# BF2142 external template -> native BF2 template
REMAP_TEMPLATES = {
    "e_muzz_eu_tank": "e_muzz_tank",
    "e_muzz_as_tank": "e_muzz_tank",
    "e_muzz_eu_mg": "e_muzz_coax",
    "e_muzz_as_mounted_gun": "e_muzz_coax",
    "e_muzz_as_apc_minicoax": "e_muzz_coax",
    "e_muzz_eu_apc": "e_muzz_25mm",
    "e_muzz_eu_apc_1p": "e_muzz_25mm",
    "e_muzz_apc_mortar": "e_muzz_25mm",
    "e_muzz_sentry": "e_muzz_25mm",
    "e_muzz_eu_assault": "e_muzz_minigun",
    "e_muzz_pac_assault": "e_muzz_minigun",
    "e_muzz_unl_shotgun": "e_muzz_minigun",
}

# Pre-registered native BF2 AI templates (BF2 loads vehicle AI templates at mod startup, BEFORE any level
# loads, so custom level-defined aiTemplate names fail PlayerControlObject.cpp:771 on enter!).
AI_TEMPLATE_REMAP = {
    # EU A-8 Tiger -> M1A2 Abrams AI
    "eu_tank":                 "USTNK_M1A2",
    "eu_tank_barrel":          "M1A2MainGun",
    "eu_tank_topmg":           "USTNK_M1A2_TopMG",
    "eu_tank_cupola_firearm":  "Coaxial_BrowningAI",
    # PAC Type 32 Nekomata -> T-90 AI
    "as_tank":                 "T90AI",
    "as_tank_barrel":          "T90MainGun",
    "as_tank_topmg":           "T90_TopMG_AI",
    "as_tank_cupola_firearm":  "Coaxial_mg_mecAI",
    # EU AMV-2 Groundhog -> LAV-25 AI
    "eu_apc":                  "Lav25",
    "eu_apc_machinegun":       "Lav25AutoCannon",
    "eu_apc_emp_launcher":     "Lav25TOW",
    "eu_apc_secondposition":   "Lav25Passenger1",
    "eu_apc_grenadelauncher":  "Lav25AutoCannon",
    "eu_apc_podcannon1":       "Lav25Passenger1",
    "eu_apc_podcannon2":       "Lav25Passenger2",
    "eu_apc_podcannon3":       "Lav25Passenger3",
    "eu_apc_podcannon4":       "Lav25Passenger4",
    "eu_apc_passengergun":     "Coaxial_BrowningAI",
    # PAC BTR-4 Romanov -> BTR-90 AI
    "as_apc":                  "Btr90",
    "as_apc_machinegun":       "Btr90AutoCannon",
    "as_apc_emp_launcher":     "Btr90HJ8",
    "as_apc_secondposition":   "Btr90Passenger1",
    "as_apc_grenadelauncher":  "Btr90AutoCannon",
    "as_apc_podcannon1":       "Btr90Passenger1",
    "as_apc_podcannon2":       "Btr90Passenger2",
    "as_apc_podcannon3":       "Btr90Passenger3",
    "as_apc_podcannon4":       "Btr90Passenger4",
    "as_apc_passengergun":     "Coaxial_mg_mecAI",
    # EU MK-15 Bandit -> HMMWV AI
    "eu_fav":                  "usjep_hmmwv",
    "eu_fav_secondposition":   "HmmwvGunner",
    "eu_fav_machinegun":       "Coaxial_BrowningAI",
    "eu_fav_openposition":     "HmmwvPassenger",
    # PAC UAZ-8 Ocelot -> Vodnik AI
    "as_fav":                  "Vodnik",
    "as_fav_secondposition":   "VodnikGunner",
    "as_fav_machinegun":       "Coaxial_mg_mecAI",
    "as_fav_openposition":     "VodnikPassenger",
}

# BF2142-only AI commands to strip from Objects.ai
STRIP_AI_CMDS = {
    "aitemplateplugin.angleslowdownscale",
    "aitemplateplugin.backingspeed",
    "aitemplateplugin.brakedistance",
    "aitemplateplugin.isfloating",
    "aitemplateplugin.lookaheadtime",
    "aitemplateplugin.maxanglediffslowdown",
    "aitemplateplugin.maxbrakepercentage",
    "aitemplateplugin.minanglediffforslowdown",
    "aitemplateplugin.minspeedforlookahead",
    "aitemplateplugin.spaceneededtweak",
    "aitemplateplugin.speedatzerospace",
}

# Armor death/wreck effects to strip (replaced by native e_vexp_* + e_dstate_static_fire)
STRIP_ARMOR_EFFECTS = {
    "e_sfx_exp_close",
    "e_sfx_exp_distant",
    "p_wreck_as_apc",
    "p_wreck_as_tank",
    "p_wreck_eu_apc",
    "p_wreck_eu_fav",
}


def _remap_material_tokens(line):
    """Remap BF2142 material IDs in mapMaterial / setMaterial / defaultMaterial lines."""
    parts = line.split()
    if not parts:
        return line
    cmd = parts[0].lower()
    if cmd == "objecttemplate.mapmaterial" and len(parts) >= 4:
        try:
            mid = int(parts[3])
            if mid in MAT_REMAP:
                parts[3] = str(MAT_REMAP[mid])
        except ValueError:
            pass
        return " ".join(parts)
    if cmd in ("objecttemplate.setmaterial", "objecttemplate.defaultmaterial", "objecttemplate.armor.defaultmaterial") and len(parts) >= 2:
        try:
            mid = int(parts[1])
            if mid in MAT_REMAP:
                parts[1] = str(MAT_REMAP[mid])
        except ValueError:
            pass
        return " ".join(parts)
    if cmd == "objecttemplate.material" and len(parts) >= 2:
        # In BF2142 GenericProjectile, material 27 is Bullet_LMG; in BF2, 38 is Bullet_small_arms
        if parts[1] == "27":
            parts[1] = "38"
        else:
            try:
                mid = int(parts[1])
                if mid in MAT_REMAP:
                    parts[1] = str(MAT_REMAP[mid])
            except ValueError:
                pass
        return " ".join(parts)
    return line


# Valid BF2 NetworkableInfo names (from Common/Networkables.con)
BF2_NET_INFOS = {
    "handfirearmsinfo",
    "basicinfo",
    "springinfo",
    "kitinfo",
    "controlpointinfo",
    "projectileinfo",
    "ghostalwayswoprediction",
    "ghostalwayswithprediction",
    "lasertargetinfo",
    "destroyableobjectinfo",
}


# Bare decorative barrel submeshes exported in BF2142 as GenericFireArm with zero FireComp/AmmoComp
# (BF2.exe dereferences m_fireComp on enter and crashes immediately -> remap to SimpleObject!)
BARE_FIREARMS = {
    "as_tank_turretsmallfirearm",
    "as_fav_barrel",
}

# BF2142 camera spring mounts that relied on `regulateVECTOR` (stripped in BF2) and negative
# accelerations (-250/-250/-250, -2/15/15) -> lock rigid at 0/0/0 so turrets & 1P sights are rock-solid!
LOCK_RIGID_BLOCKS = {
    "eu_tank_hud_spring",
    "eu_tank_drivercamera",
    "as_tank_camareamount1",
    "as_tank_cameramount2",
    "as_tank_drivercamera",
    "as_tank_cupola1",
    "as_tank_cupola2",
    "eu_apc_cameramount",
    "as_apc_fp_cameramount",
    "eu_fav_camera_mount",
    "as_fav_pilot_cameramount",
}

# Exact per-weapon reticle (guiIndex/altGuiIndex) and full-auto fire fixes for all 6 BF2142 vehicles
# (In BF2, guiIndex 0 = NO crosshair, missing altGuiIndex = NO crosshair on zoom, and SingleFireComp
# without addFireRate 2 / roundsPerMinute fires single-shot only and breaks looping MG fire sounds!)
VEH_WEAPON_FIXES = {
    "eu_tank_barrel":            {"gui": 14, "alt_gui": 14, "reload": 3.0, "hud": "120MM CANNON", "rf": True},
    "eu_tank_cupola_firearm":    {"gui": 4,  "alt_gui": 4,  "rpm": 600, "fullauto": True, "mg_hud": True},
    "as_tank_turretfirearm":     {"gui": 7,  "alt_gui": 7,  "hud": "RAILGUN", "rf": True},
    "as_tank_cupola5":           {"gui": 4,  "alt_gui": 4,  "rpm": 600, "fullauto": True, "mg_hud": True},
    "eu_apc_machinegun":         {"gui": 15, "alt_gui": 15, "rpm": 300, "fullauto": True},
    "eu_apc_emplauncher":        {"gui": 0,  "alt_gui": 0},
    "eu_apc_2pos_weapon":        {"gui": 4,  "alt_gui": 4,  "mg_hud": True},
    "eu_apc_gun1":               {"gui": 4,  "alt_gui": 4,  "rpm": 600, "fullauto": True, "mg_hud": True},
    "eu_apc_gun2":               {"gui": 4,  "alt_gui": 4,  "rpm": 600, "fullauto": True, "mg_hud": True},
    "eu_apc_gun3":               {"gui": 4,  "alt_gui": 4,  "rpm": 600, "fullauto": True, "mg_hud": True},
    "eu_apc_gun4":               {"gui": 4,  "alt_gui": 4,  "rpm": 600, "fullauto": True, "mg_hud": True},
    "as_apc_fpgun":              {"gui": 33, "alt_gui": 33, "rpm": 300, "fullauto": True},
    "as_apc_emplauncher":        {"gui": 0,  "alt_gui": 0},
    "as_apc_2pos_weapon":        {"gui": 4,  "alt_gui": 4,  "mg_hud": True},
    "as_apc_podcannon1_gun":     {"gui": 4,  "alt_gui": 4,  "rpm": 600, "fullauto": True, "mg_hud": True},
    "as_apc_podcannon2_gun":     {"gui": 4,  "alt_gui": 4,  "rpm": 600, "fullauto": True, "mg_hud": True},
    "as_apc_podcannon3_gun":     {"gui": 4,  "alt_gui": 4,  "rpm": 600, "fullauto": True, "mg_hud": True},
    "as_apc_podcannon4_gun":     {"gui": 4,  "alt_gui": 4,  "rpm": 600, "fullauto": True, "mg_hud": True},
    "eu_fav_machinegun_firearm": {"gui": 4,  "alt_gui": 4,  "rpm": 600, "fullauto": True, "mg_hud": True},
    "as_fav_gun":                {"gui": 4,  "alt_gui": 4,  "rpm": 600, "fullauto": True, "mg_hud": True},
}

# Exact per-block property overrides to give every 2142 vehicle crisp, responsive native BF2 handling
BLOCK_PROP_OVERRIDES = {
    # EU A-8 Tiger: match M1A2 drag (2), vehicleType (0), snappy turret (45 deg/s) & barrel (35 deg/s), strong engine
    "eu_tank": {
        "drag": "ObjectTemplate.drag 2",
        "vehiclehud.vehicletype": "ObjectTemplate.vehicleHud.vehicleType 0",
    },
    "eu_tank_turret": {
        "setmaxspeed": "ObjectTemplate.setMaxSpeed 45/0/0",
        "setacceleration": "ObjectTemplate.setAcceleration 800/0/0",
    },
    "eu_tank_barrel_base": {
        "setmaxspeed": "ObjectTemplate.setMaxSpeed 0/35/0",
        "setacceleration": "ObjectTemplate.setAcceleration 0/800/0",
    },
    "eu_tank_engine": {
        "setmaxspeed": "ObjectTemplate.setMaxSpeed 5/0/12",
        "settorque": "ObjectTemplate.setTorque 16",
    },
    # PAC Type 32 Nekomata Hovertank: BF2 LandPlayerInputControlMap has no PIPitch/PIRoll ->
    # bind railgun pitch to PIMouseLookY and hover-turn thruster to PIMouseLookX, raise drag to stop ice-sliding!
    "as_tank": {
        "drag": "ObjectTemplate.drag 2.0",
        "vehiclehud.vehicletype": "ObjectTemplate.vehicleHud.vehicleType 0",
    },
    "as_tank_barrelbase": {
        "setinputtopitch": "ObjectTemplate.setInputToPitch PIMouseLookY",
        "setmaxspeed": "ObjectTemplate.setMaxSpeed 0/40/0",
        "setacceleration": "ObjectTemplate.setAcceleration 0/600/0",
    },
    "as_tank_turnthruster": {
        "setinputtoroll": "ObjectTemplate.setInputToRoll PIMouseLookX",
    },
    "as_tank_fwdthruster": {
        "settorque": "ObjectTemplate.setTorque 28",
    },
}


def sanitize_con_or_tweak(text, vname, cfg, sounds_needed):
    """Convert a BF2142 vehicle .con or .tweak file to 100% valid native BF2 syntax."""
    out = []
    skip_pos_rot = False
    skip_block = False
    in_bare_firearm = False
    cur_block = ""
    is_primary_weapon_seen = False
    in_projectile_block = False
    has_tracer_converge = False
    added_vexp = False
    added_eu_apc_cockpit = False

    for raw in text.splitlines():
        s = raw.strip()
        if not s:
            if not skip_block:
                out.append("")
            continue
        low = s.lower()
        if low.startswith("rem ") or low == "rem":
            if not skip_block:
                out.append(raw)
            continue

        # Track ObjectTemplate.create / activeSafe block boundaries
        m_blk = re.match(r"(?i)^ObjectTemplate\.(create|activeSafe)\s+(\S+)\s+(\S+)", s)
        if m_blk:
            if in_projectile_block and not has_tracer_converge:
                out.append("ObjectTemplate.tracerConvergeDistance 30")
            if cur_block == "eu_apc_pilotcamera" and not added_eu_apc_cockpit:
                out.append("ObjectTemplate.cockpitSubGeom 0")
                added_eu_apc_cockpit = True
            verb, cls, name = m_blk.group(1), m_blk.group(2), m_blk.group(3)
            cl = cls.lower()
            nl = name.lower()
            # Skip BF2142 `ObjectTemplate.create Sound S_*_EMPShutdown` blocks (invalid in BF2!)
            if verb.lower() == "create" and cl == "sound":
                skip_block = True
                cur_block = ""
                in_bare_firearm = False
                in_projectile_block = False
                has_tracer_converge = False
                skip_pos_rot = False
                continue
            skip_block = False
            cur_block = nl
            in_bare_firearm = (nl in BARE_FIREARMS)
            in_projectile_block = (cl == "genericprojectile")
            has_tracer_converge = False
            skip_pos_rot = False
            # Remap BF2142-only LookAtObject AND bare componentless GenericFireArms -> SimpleObject
            if cl == "lookatobject" or in_bare_firearm:
                out.append(f"ObjectTemplate.{verb} SimpleObject {name}")
            else:
                out.append(raw)
            continue

        if skip_block:
            continue

        # Skip GenericFireArm-only properties on converted bare barrel SimpleObjects
        if in_bare_firearm and low.startswith("objecttemplate.keepprojectiles"):
            continue

        # Skip setPosition / setRotation belonging to a stripped addTemplate
        if skip_pos_rot:
            if low.startswith(("objecttemplate.setposition", "objecttemplate.setrotation")):
                continue
            skip_pos_rot = False

        # Check ObjectTemplate.<prop>
        m_ot = re.match(r"(?i)^ObjectTemplate\.([A-Za-z0-9_.]+)(?:\s+(.*))?$", s)
        if m_ot:
            prop = m_ot.group(1).lower()
            rest = (m_ot.group(2) or "").strip()

            if prop in STRIP_OT_PROPS:
                continue

            # Lock unstabilized BF2142 camera spring mounts rigid at 0/0/0 (zero wobble / off-axis head spin!)
            if cur_block in LOCK_RIGID_BLOCKS:
                if prop in ("setminrotation", "setmaxrotation", "setmaxspeed", "setacceleration"):
                    out.append(f"ObjectTemplate.{m_ot.group(1)} 0/0/0")
                    continue
                if prop in ("setinputtoyaw", "setinputtopitch", "setinputtoroll", "setautomaticreset"):
                    continue

            # Strip BF2142-only spectacular armor death effects (replaced by native e_vexp_* above)
            if prop == "armor.addarmoreffectspectacular":
                continue

            # Strip BF2142-only PICameraX / PICameraY inputs (not bound in BF2 LandPlayerInputControlMap)
            if prop in ("setinputtoyaw", "setinputtopitch", "setinputtoroll") and rest.lower() in ("picamerax", "picameray"):
                continue

            # Per-block BF2 handling/control overrides (A-8 Tiger & Nekomata hovertank)
            ov = BLOCK_PROP_OVERRIDES.get(cur_block)
            if ov and prop in ov:
                out.append(ov[prop])
                continue

            if cur_block == "eu_apc_pilotcamera" and prop == "cockpitsubgeom":
                added_eu_apc_cockpit = True

            if prop == "createcomponent" and rest.lower() in ("warninghud", "helphud", "postprocess"):
                continue

            if prop == "aitemplate":
                mapped = AI_TEMPLATE_REMAP.get(rest.lower())
                if mapped:
                    out.append(f"ObjectTemplate.aiTemplate {mapped}")
                else:
                    out.append(raw)
                continue

            if prop == "setnetworkableinfo":
                if rest.lower() not in BF2_NET_INFOS:
                    out.append("ObjectTemplate.setNetworkableInfo BasicInfo")
                else:
                    out.append(raw)
                continue

            if prop == "addtemplate":
                tpl = rest.split()[0] if rest else ""
                tl = tpl.lower()
                if tl in STRIP_TEMPLATES:
                    skip_pos_rot = True
                    continue
                if tl in REMAP_TEMPLATES:
                    out.append(f"ObjectTemplate.addTemplate {REMAP_TEMPLATES[tl]}")
                    continue
                out.append(raw)
                continue

            if prop == "armor.addarmoreffect":
                parts = rest.split()
                if len(parts) >= 2:
                    eff = parts[1]
                    el = eff.lower()
                    if el in STRIP_ARMOR_EFFECTS:
                        continue
                    if el.startswith("e_vexp_"):
                        if added_vexp:
                            continue
                        added_vexp = True
                        parts[1] = cfg["vexp"]
                        out.append("ObjectTemplate.armor.addArmorEffect " + " ".join(parts))
                        out.append("ObjectTemplate.armor.addArmorEffect 0 e_dstate_static_fire 0/0.8/0 0/0/0")
                        continue
                out.append(raw)
                continue

            if prop == "detonation.endeffecttemplate":
                if rest.lower() == "e_emp_wave":
                    out.append("ObjectTemplate.detonation.endEffectTemplate e_exp_small")
                    continue
                out.append(raw)
                continue

            if prop == "tracertemplate":
                tl = rest.lower()
                if tl == "p_tracer_tank":
                    out.append("ObjectTemplate.tracerTemplate p_tracer_tank")
                else:
                    out.append(f"ObjectTemplate.tracerTemplate {cfg['tracer_mg']}")
                continue

            if prop == "tracerinterval":
                out.append("ObjectTemplate.tracerInterval 1")
                continue

            if prop == "tracerconvergedistance":
                has_tracer_converge = True
                out.append("ObjectTemplate.tracerConvergeDistance 30")
                continue

            if prop == "seatanimationsystem":
                if "driver" in rest.lower():
                    out.append("ObjectTemplate.seatAnimationSystem Objects/Vehicles/Common/Animations/3p_driver_A_animSys.inc")
                else:
                    out.append("ObjectTemplate.seatAnimationSystem Objects/Vehicles/Common/Animations/3p_coDriver_A_animSys.inc")
                continue

            if prop == "vehiclehud.vehicleicon":
                out.append(f"ObjectTemplate.vehicleHud.vehicleIcon {cfg['hud_icon']}")
                continue
            if prop == "vehiclehud.minimapicon":
                out.append(f"ObjectTemplate.vehicleHud.miniMapIcon {cfg['minimap_icon']}")
                continue
            if prop == "vehiclehud.typeicon":
                out.append(f"ObjectTemplate.vehicleHud.typeIcon {cfg['type_icon']}")
                continue
            if prop in ("vehiclehud.hudname", "weaponhud.hudname"):
                key = rest.strip('"')
                nice = cfg["names"].get(key, key.replace("KILLMESSAGE_VEHICLE_", "").replace("_", " ").upper())
                out.append(f'ObjectTemplate.{m_ot.group(1)} "{nice}"')
                continue
            if prop == "createcomponent" and rest.lower() in ("singlefirecomp", "multifirecomp"):
                out.append(raw)
                wfix = VEH_WEAPON_FIXES.get(cur_block)
                if wfix:
                    if wfix.get("rpm"):
                        out.append(f"ObjectTemplate.fire.roundsPerMinute {wfix['rpm']}")
                    if wfix.get("fullauto"):
                        out.append("ObjectTemplate.fire.addFireRate 2")
                continue

            if prop == "createcomponent" and rest.lower() == "defaultammocomp":
                out.append(raw)
                wfix = VEH_WEAPON_FIXES.get(cur_block)
                if wfix and wfix.get("reload"):
                    out.append(f"ObjectTemplate.ammo.reloadTime {wfix['reload']}")
                continue

            if prop == "weaponhud.guiindex":
                wfix = VEH_WEAPON_FIXES.get(cur_block)
                if wfix:
                    out.append(f"ObjectTemplate.weaponHud.guiIndex {wfix['gui']}")
                    out.append(f"ObjectTemplate.weaponHud.altGuiIndex {wfix['alt_gui']}")
                    if wfix.get("hud"):
                        out.append(f'ObjectTemplate.weaponHud.hudName "{wfix["hud"]}"')
                    if wfix.get("rf"):
                        out.append("ObjectTemplate.weaponHud.hasRangeFinder 1")
                    if wfix.get("mg_hud"):
                        out.append("ObjectTemplate.weaponHud.deviationFactor 5")
                        out.append("ObjectTemplate.weaponHud.maxVisualDeviation 20")
                        out.append("ObjectTemplate.weaponHud.minVisualDeviation 2")
                else:
                    if not is_primary_weapon_seen:
                        is_primary_weapon_seen = True
                        out.append(f"ObjectTemplate.weaponHud.guiIndex {cfg['weapon_gui_index']}")
                    else:
                        out.append("ObjectTemplate.weaponHud.guiIndex 4")
                continue

            if prop == "soundfilename":
                m_snd = re.match(r'^"?([^"]+)"?$', rest)
                if m_snd:
                    sp = m_snd.group(1).replace("\\", "/").lstrip("/")
                    sounds_needed.add(sp)
                    rel = sp[6:] if sp.lower().startswith("sound/") else sp
                    out.append(f'ObjectTemplate.soundFilename "objects/vehicles/sounds2142/{rel}"')
                    continue
                out.append(raw)
                continue

            if prop in ("mapmaterial", "setmaterial", "defaultmaterial", "armor.defaultmaterial", "material"):
                out.append(_remap_material_tokens(s))
                continue

        out.append(raw)

    if in_projectile_block and not has_tracer_converge:
        out.append("ObjectTemplate.tracerConvergeDistance 30")

    return "\r\n".join(out) + "\r\n"


def sanitize_ai(text):
    """Strip BF2142-only AI plugin commands, map FloatingTank -> Tank, and fill BF2-required Mobile/ControlInfo defaults."""
    out = []
    has_turn_radius = ("turnradius" in text.lower())
    has_yaw_scale = ("yawscale" in text.lower())
    for raw in text.splitlines():
        s = raw.strip()
        if not s:
            out.append("")
            continue
        toks = s.split()
        tok0 = toks[0].lower()
        if tok0 in STRIP_AI_CMDS:
            continue
        if tok0 == "aitemplateplugin.equipmenttypename" and "floatingtank" in s.lower():
            out.append("aiTemplatePlugIn.equipmentTypeName Tank")
            continue
        # BF2 ground-vehicle ControlInfo only supports PIYaw / PIMouseLookX (not PIRoll)
        if tok0 in ("aitemplateplugin.driveturncontrol", "aitemplateplugin.aimhorizontalcontrol", "aitemplateplugin.lookhorizontalcontrol") and len(toks) >= 2 and toks[1].lower() == "piroll":
            out.append(f"{toks[0]} PIYaw")
            continue
        out.append(raw)
        # Inject BF2-required Mobile plugin fields (turnRadius == 0 causes div-by-zero in BF2 bot steering!)
        if tok0 == "aitemplateplugin.create" and len(toks) >= 2 and toks[1].lower() == "mobile" and not has_turn_radius:
            out += [
                "aiTemplatePlugIn.turnRadius 5.0",
                "aiTemplatePlugIn.lodHeight 0.9",
                "aiTemplatePlugIn.isTurnable 1",
            ]
        # Inject BF2-required ControlInfo sensitivity/scale defaults omitted by BF2142
        if tok0 == "aitemplateplugin.create" and len(toks) >= 2 and toks[1].lower() == "controlinfo" and not has_yaw_scale:
            out += [
                "aiTemplatePlugIn.throttleSensitivity -1.0",
                "aiTemplatePlugIn.pitchSensitivity 0.21817",
                "aiTemplatePlugIn.rollSensitivity -0.21817",
                "aiTemplatePlugIn.yawSensitivity -2.5",
                "aiTemplatePlugIn.lookVerticalSensitivity 0.21817",
                "aiTemplatePlugIn.lookHorizontalSensitivity -0.21817",
                "aiTemplatePlugIn.throttleLookAhead 1.0",
                "aiTemplatePlugIn.pitchLookAhead 1.0",
                "aiTemplatePlugIn.rollLookAhead 1.0",
                "aiTemplatePlugIn.yawLookAhead 1.0",
                "aiTemplatePlugIn.lookVerticalLookAhead 1.0",
                "aiTemplatePlugIn.lookHorizontalLookAhead 1.0",
                "aiTemplatePlugIn.throttleScale 1.0",
                "aiTemplatePlugIn.pitchScale 10.0",
                "aiTemplatePlugIn.rollScale 10.0",
                "aiTemplatePlugIn.yawScale 0.0020",
                "aiTemplatePlugIn.lookVerticalScale 1.0",
                "aiTemplatePlugIn.lookHorizontalScale 1.0",
            ]
    return "\r\n".join(out) + "\r\n"


def port_vehicles(bf2142_mod_dir=BF2142_DEFAULT, vehicles=None):
    """Extract and convert all 6 BF2142 vehicles.

    Returns (server_files, client_files, init_run_lines, ai_run_lines, vehicle_attach_lines).
    """
    if vehicles is None:
        vehicles = list(PORTED_VEHICLES.keys())

    v_srv = zipfile.ZipFile(os.path.join(bf2142_mod_dir, "Objects", "Vehicles_server.zip"))
    v_cli = zipfile.ZipFile(os.path.join(bf2142_mod_dir, "Objects", "Vehicles_client.zip"))
    s_cli = zipfile.ZipFile(os.path.join(bf2142_mod_dir, "Sound_client.zip"))
    s2142_map = {n.lower().replace("\\", "/"): n for n in s_cli.namelist() if not n.endswith("/")}

    server_files = {}
    client_files = {}
    init_run_lines = []
    ai_run_lines = []
    attach_lines = ["rem ==== PS2Light lighting & vehicle-ID tags for ported BF2142 vehicles ===="]
    sounds_needed = set()

    for v in vehicles:
        cfg = PORTED_VEHICLES[v]
        # Canonical folder name matching BF2142's embedded texture paths (`objects/vehicles/<v>/...`)
        v_srv_entries = [n for n in v_srv.namelist() if n.lower().startswith(f"{v}/") and not n.endswith("/")]
        v_cli_entries = [n for n in v_cli.namelist() if n.lower().startswith(f"{v}/") and not n.endswith("/")]

        # Server files: base .con, .tweak, .collisionmesh, ai/Weapons.ai, ai/Objects.ai
        v_ai_weapons = []
        v_ai_objects = []
        for n in v_srv_entries:
            nl = n.lower()
            if any(skip in nl for skip in ("_np.", "_pods", "_alps", ".ske", ".baf", ".inc")):
                continue
            dst_path = f"Objects/Vehicles/{n}"
            if nl.endswith((".con", ".tweak")):
                txt = v_srv.read(n).decode("latin1", errors="ignore")
                server_files[dst_path] = sanitize_con_or_tweak(txt, v, cfg, sounds_needed).encode("latin1")
                if nl == f"{v}/{v}.con":
                    init_run_lines.append(f"run {dst_path}")
            elif nl.endswith(".ai"):
                txt = v_srv.read(n).decode("latin1", errors="ignore")
                server_files[dst_path] = sanitize_ai(txt).encode("latin1")
                if nl.endswith("weapons.ai"):
                    v_ai_weapons.append(f"run {dst_path}")
                else:
                    v_ai_objects.append(f"run {dst_path}")
            elif nl.endswith(".collisionmesh"):
                server_files[dst_path] = v_srv.read(n)
        ai_run_lines.extend(v_ai_weapons + v_ai_objects)

        # Client files: .bundledmesh + all .dds textures
        for n in v_cli_entries:
            nl = n.lower()
            if nl.endswith((".bundledmesh", ".dds")):
                # Normalize folder path to Objects/Vehicles/<n>
                client_files[f"Objects/Vehicles/{n}"] = v_cli.read(n)

        # Attach PS2Light occupancy tracker (nf_l_tail + underglow) + unique tagZ marker
        under = f"nf_l_under_{cfg['faction']}_{'sm' if cfg['cls'] == 'buggy' else 'lg'}"
        attach_lines += [
            f"ObjectTemplate.activeSafe PlayerControlObject {v}",
            f"ObjectTemplate.addTemplate nf_lamps_usjep_hmmwv",
            f"ObjectTemplate.setPosition 0.0001/-2.5/{cfg['tag_z']:.2f}",
            f"ObjectTemplate.addTemplate nf_l_tail",
            f"ObjectTemplate.setPosition 0/{cfg['ty']:.2f}/{cfg['tz'] - 0.45:.2f}",
            f"ObjectTemplate.addTemplate {under}",
            f"ObjectTemplate.setPosition 0/{cfg['uy']:.2f}/-0.30",
            "",
        ]

    # Copy all referenced BF2142 sound files into client.zip under Objects/Vehicles/Sounds2142/<relpath>
    missing_sounds = []
    for sp in sorted(sounds_needed):
        rel = sp[6:] if sp.lower().startswith("sound/") else sp
        hit = s2142_map.get(rel.lower())
        if hit:
            client_files[f"Objects/Vehicles/Sounds2142/{rel}"] = s_cli.read(hit)
        else:
            missing_sounds.append(sp)

    if missing_sounds:
        raise RuntimeError(f"Missing BF2142 sounds: {missing_sounds}")

    v_srv.close()
    v_cli.close()
    s_cli.close()

    return server_files, client_files, init_run_lines, ai_run_lines, "\r\n".join(attach_lines) + "\r\n"


def port_soldiers(bf2142_mod_dir=BF2142_DEFAULT, bf2_mod_dir=r"G:\Battlefield 2\mods\bf2"):
    """Port BF2142 EU (eu2142_light_soldier, eu2142_heavy_soldier) and PAC (pac_light_soldier,
    pac_heavy_soldier) futuristic soldier models + armor textures into BF2 using native BF2 soldier
    tweaks (100% identical v11 SkinnedMesh + 80-bone 3P / 70-bone 1P skeletons).

    Patches embedded `objects/soldiers/us/textures/` -> `objects/soldiers/e2/textures/` in-place
    (exact same byte length!) on the 2142 EU meshes so stock BF2 US soldiers stay 100% untouched.
    """
    s2142_cli = zipfile.ZipFile(os.path.join(bf2142_mod_dir, "Objects", "Soldiers_client.zip"))
    bf2_srv = zipfile.ZipFile(os.path.join(bf2_mod_dir, "Objects_server.zip"))

    def read_ci(z, path):
        pl = path.lower()
        for n in z.namelist():
            if n.lower() == pl:
                return z.read(n)
        raise KeyError(path)

    base_light_tweak = read_ci(bf2_srv, "Soldiers/US/US_LIGHT_SOLDIER.tweak").decode("latin1")
    base_heavy_tweak = read_ci(bf2_srv, "Soldiers/US/US_HEAVY_SOLDIER.tweak").decode("latin1")

    server_files = {}
    client_files = {}
    run_lines = []

    specs = [
        # (new_name, folder, src_mesh_in_2142, is_heavy, patch_us_to_e2)
        ("eu2142_light_soldier", "e2",  "Us/Meshes/us_light_soldier.skinnedmesh",  False, True),
        ("eu2142_heavy_soldier", "e2",  "Us/Meshes/us_heavy_soldier.skinnedMesh",  True,  True),
        ("pac_light_soldier",    "pac", "pac/meshes/pac_light_soldier.skinnedmesh", False, False),
        ("pac_heavy_soldier",    "pac", "pac/meshes/pac_heavy_soldier.skinnedmesh", True,  False),
    ]

    for name, folder, src_mesh, is_heavy, patch_us in specs:
        con = (
            f"GeometryTemplate.create SkinnedMesh {name}\r\n\r\n"
            f"ObjectTemplate.create Soldier {name}\r\n"
            f"ObjectTemplate.saveInSeparateFile 1\r\n"
            f"ObjectTemplate.geometry {name}\r\n\r\n"
            f"include {name}.tweak\r\n"
        )
        base_twk = base_heavy_tweak if is_heavy else base_light_tweak
        src_tpl = "us_heavy_soldier" if is_heavy else "us_light_soldier"
        twk = re.sub(re.escape(src_tpl), name, base_twk, flags=re.I)

        con_path = f"Objects/Soldiers/{folder}/{name}.con"
        twk_path = f"Objects/Soldiers/{folder}/{name}.tweak"
        server_files[con_path] = con.encode("latin1")
        server_files[twk_path] = twk.encode("latin1")
        run_lines.append(f"run {con_path}")

        mesh_bytes = read_ci(s2142_cli, src_mesh)
        if patch_us:
            # In-place 2-byte folder rename (`us` -> `e2`) keeps all binary string lengths identical!
            mesh_bytes = mesh_bytes.replace(b"objects/soldiers/us/textures/", b"objects/soldiers/e2/textures/")
            mesh_bytes = mesh_bytes.replace(b"Objects/Soldiers/Us/textures/", b"Objects/Soldiers/e2/textures/")
        client_files[f"Objects/Soldiers/{folder}/meshes/{name}.skinnedMesh"] = mesh_bytes

    # Copy all 2142 EU (`Us/textures/*` -> `Objects/Soldiers/e2/textures/*`) and PAC textures
    for n in s2142_cli.namelist():
        nl = n.lower()
        if nl.startswith("us/textures/") and nl.endswith(".dds"):
            fname = n.split("/")[-1]
            client_files[f"Objects/Soldiers/e2/textures/{fname}"] = s2142_cli.read(n)
        elif nl.startswith("pac/textures/") and nl.endswith(".dds"):
            fname = n.split("/")[-1]
            client_files[f"Objects/Soldiers/pac/textures/{fname}"] = s2142_cli.read(n)

    s2142_cli.close()
    bf2_srv.close()
    return server_files, client_files, run_lines


# 16 real BF2142 EU & PAC handheld weapons (v10 .bundledMesh + v4 .baf + 2142 sounds + verified Menu_client.zip icons)
PORTED_WEAPONS = {
    # EU 2142 arsenal
    "eu_ar_rifle":   {"name": "SCAR 11",         "ai": "usrif_m16a2",       "gui": 4, "alt_gui": 52, "muzz": "e_muzz_m4",       "slot": 3, "tracer": True,  "icon": "usrif_fnscarl.tga",    "sel": "usrif_fnscarl.tga"},
    "eu_mg":         {"name": "Bianchi FA-6",    "ai": "uslmg_m249sawAI",   "gui": 4, "alt_gui": 52, "muzz": "e_muzz_pkm",      "slot": 3, "tracer": True,  "icon": "sasrif_mg36.tga",      "sel": "sasrif_mg36.tga"},
    "eu_sni":        {"name": "Moretti SR4",     "ai": "usrif_barret",      "gui": 0, "alt_gui": 52, "muzz": "e_muzz_m4",       "slot": 3, "tracer": True,  "icon": "USSNI_M95_Barret.tga", "sel": "USSNI_M95_Barret.tga"},
    "eu_smg":        {"name": "Turcotte Rapid",  "ai": "usrif_mp5AI",       "gui": 4, "alt_gui": 52, "muzz": "e_muzz_mp5",      "slot": 3, "tracer": True,  "icon": "eurif_fnp90.tga",      "sel": "eurif_fnp90.tga"},
    "unl_carbine":   {"name": "Lambert Carbine", "ai": "usrif_m4AI",        "gui": 4, "alt_gui": 53, "muzz": "e_muzz_m4",       "slot": 3, "tracer": True,  "icon": "sasrif_fn2000.tga",    "sel": "sasrif_fn2000.tga"},
    "unl_shotgun":   {"name": "Clark 15B",       "ai": "usrif_RemingtonAI", "gui": 9, "alt_gui": 9,  "muzz": "e_muzz_shotgun",  "slot": 3, "tracer": False, "icon": "USSHT_Jackhammer.tga", "sel": "USSHT_Jackhammer.tga"},
    "unl_lar_rifle": {"name": "Voss L-AR",       "ai": "usrif_m16a2",       "gui": 4, "alt_gui": 52, "muzz": "e_muzz_m4",       "slot": 3, "tracer": True,  "icon": "sasrif_g36e.tga",      "sel": "sasrif_g36e.tga"},
    "eu_av":         {"name": "Mitchell AV-18",  "ai": "usatp_predatorAI",  "gui": 0, "alt_gui": 58, "muzz": "e_muzz_predator", "slot": 4, "tracer": False, "proj": "at_predator", "icon": "USATP_Predator.tga", "sel": "USATP_Predator.tga"},
    "eu_handgun":    {"name": "P33 Pereira",     "ai": "UsPis_92FS",        "gui": 4, "alt_gui": 52, "muzz": "e_muzz_mp5",      "slot": 2, "tracer": False, "icon": "sasrif_mp7.tga",       "sel": "USPIS_92FS.tga"},
    # PAC 2142 arsenal
    "as_ar_rifle":   {"name": "Krylov FA-37",    "ai": "RuRif_AK101",       "gui": 4, "alt_gui": 52, "muzz": "e_muzz_ak101",    "slot": 3, "tracer": True,  "icon": "CHRIF_Type95.tga",     "sel": "CHRIF_Type95.tga"},
    "as_mg":         {"name": "Shuko K-80",      "ai": "rulmg_pkmAI",       "gui": 4, "alt_gui": 52, "muzz": "e_muzz_pkm",      "slot": 3, "tracer": True,  "icon": "CHLMG_Type95.tga",     "sel": "CHLMG_Type95.tga"},
    "as_sni":        {"name": "Park 52",         "ai": "ChSni_Type88",      "gui": 0, "alt_gui": 52, "muzz": "e_muzz_ak101",    "slot": 3, "tracer": True,  "icon": "CHSNI_Type88.tga",     "sel": "CHSNI_Type88.tga"},
    "as_smg":        {"name": "Malkov RK-11",    "ai": "RuSmg_Bizon",       "gui": 4, "alt_gui": 52, "muzz": "e_muzz_mp5",      "slot": 3, "tracer": True,  "icon": "RURIF_Bizon.tga",      "sel": "RURIF_Bizon.tga"},
    "unl_har_rifle": {"name": "Baur H-AR",       "ai": "RuRif_AK101",       "gui": 4, "alt_gui": 52, "muzz": "e_muzz_ak101",    "slot": 3, "tracer": True,  "icon": "eurif_famas.tga",      "sel": "eurif_famas.tga"},
    "as_av":         {"name": "Sudnik VP",       "ai": "usatp_predatorAI",  "gui": 0, "alt_gui": 58, "muzz": "e_muzz_eryx",     "slot": 4, "tracer": False, "proj": "eryx", "icon": "CHAT_ERYX.tga", "sel": "CHAT_ERYX.tga"},
    "as_handgun":    {"name": "Takao T20",       "ai": "RuPis_Baghira",     "gui": 4, "alt_gui": 52, "muzz": "e_muzz_mp5",      "slot": 2, "tracer": False, "icon": "RURIF_Bizon.tga",      "sel": "RUPIS_Baghira.tga"},
}

STRIP_WEAPON_PROPS = {
    "allowemoteanimation",
    "allowzoomonheat",
    "deviation.mindevmodzoom",
    "fire.allowzoomonrof",
    "hitimpactmodifier",
    "weaponhud.descrstring",
    "weaponhud.hasscanprogress",
    "weaponhud.ignoretargetdistance",
    "weaponhud.renderedpicture",
    "weaponhud.specialabilityicon",
    "weaponhud.unlockicon",
    "zoom.usezoomfinetuning",
    "zoom.zoomfinetunesteps",
    "zoom.zoomfinetuningneedsunlock",
}

STRIP_WEAPON_GT_PROPS = {
    "hasadditivealpha",
    "simpleuvtranslation",
}


def sanitize_weapon_text(text, wname, cfg, sounds_needed, icon_rel, sel_icon_rel):
    """Sanitize a BF2142 handheld weapon .con / .tweak file for native BF2."""
    out = []
    skip_pos_rot = False
    in_proj = False
    has_tracer = False
    has_item_idx = False

    for raw in text.splitlines():
        s = raw.strip()
        if not s:
            out.append("")
            continue
        low = s.lower()
        if low.startswith("rem ") or low == "rem":
            out.append(raw)
            continue

        # Strip BF2142-only GeometryTemplate.* properties
        m_gt = re.match(r"(?i)^GeometryTemplate\.([A-Za-z0-9_.]+)", s)
        if m_gt and m_gt.group(1).lower() in STRIP_WEAPON_GT_PROPS:
            continue

        m_blk = re.match(r"(?i)^ObjectTemplate\.(create|activeSafe)\s+(\S+)\s+(\S+)", s)
        if m_blk:
            if in_proj and cfg.get("tracer") and not has_tracer:
                out += [
                    "ObjectTemplate.tracerTemplate p_tracer_r",
                    "ObjectTemplate.tracerInterval 2",
                    "ObjectTemplate.tracerScaler 22",
                    "ObjectTemplate.tracerSizeModifier 0.35",
                    "ObjectTemplate.tracerConvergeDistance 30",
                ]
            in_proj = (m_blk.group(2).lower() == "genericprojectile")
            has_tracer = False
            skip_pos_rot = False
            out.append(raw)
            continue

        if skip_pos_rot:
            if low.startswith(("objecttemplate.setposition", "objecttemplate.setrotation")):
                continue
            skip_pos_rot = False

        m_ot = re.match(r"(?i)^ObjectTemplate\.([A-Za-z0-9_.]+)(?:\s+(.*))?$", s)
        if m_ot:
            prop = m_ot.group(1).lower()
            rest = (m_ot.group(2) or "").strip()

            if prop in STRIP_WEAPON_PROPS or prop.startswith("sway."):
                continue
            if prop == "createcomponent" and rest.lower() == "defaultgunswaycomp":
                continue

            if prop == "aitemplate":
                out.append(f"ObjectTemplate.aiTemplate {cfg['ai']}")
                continue

            if prop == "itemindex":
                has_item_idx = True
                out.append(f"ObjectTemplate.itemIndex {cfg['slot']}")
                continue

            if prop == "projectiletemplate" and "proj" in cfg:
                out.append(f"ObjectTemplate.projectileTemplate {cfg['proj']}")
                continue

            if prop == "weaponhud.guiindex":
                out.append(f"ObjectTemplate.weaponHud.guiIndex {cfg['gui']}")
                continue
            if prop == "weaponhud.altguiindex":
                out.append(f"ObjectTemplate.weaponHud.altGuiIndex {cfg['alt_gui']}")
                continue
            if prop == "weaponhud.hudname":
                out.append(f'ObjectTemplate.weaponHud.hudName "{cfg["name"]}"')
                continue
            if prop == "weaponhud.weaponicon":
                out.append(f"ObjectTemplate.weaponHud.weaponIcon {icon_rel}")
                continue
            if prop == "weaponhud.altweaponicon":
                out.append(f"ObjectTemplate.weaponHud.altWeaponIcon {icon_rel}")
                continue
            if prop == "weaponhud.selecticon":
                out.append(f"ObjectTemplate.weaponHud.selectIcon {sel_icon_rel}")
                continue

            if prop == "addtemplate":
                tpl = rest.split()[0] if rest else ""
                tl = tpl.lower()
                if tl.startswith("e_muzz_"):
                    if any(k in tl for k in ("zoom", "reload", "rear")):
                        skip_pos_rot = True
                        continue
                    out.append(f"ObjectTemplate.addTemplate {cfg['muzz']}")
                    continue
                out.append(raw)
                continue

            if prop == "soundfilename":
                m_snd = re.match(r'^"?([^"]+)"?$', rest)
                if m_snd:
                    sp = m_snd.group(1).replace("\\", "/").lstrip("/")
                    sounds_needed.add(sp)
                    rel = sp[6:] if sp.lower().startswith("sound/") else sp
                    out.append(f'ObjectTemplate.soundFilename "objects/weapons/sounds2142/{rel}"')
                    continue
                out.append(raw)
                continue

            if prop == "material":
                if rest in ("27", "41"):
                    out.append("ObjectTemplate.material 38")
                    continue
                out.append(raw)
                continue

            if prop == "tracertemplate":
                has_tracer = True
                out.append("ObjectTemplate.tracerTemplate p_tracer_r")
                continue

        out.append(raw)

    if in_proj and cfg.get("tracer") and not has_tracer:
        out += [
            "ObjectTemplate.tracerTemplate p_tracer_r",
            "ObjectTemplate.tracerInterval 2",
            "ObjectTemplate.tracerScaler 22",
            "ObjectTemplate.tracerSizeModifier 0.35",
            "ObjectTemplate.tracerConvergeDistance 30",
        ]

    return "\r\n".join(out) + "\r\n"


def port_weapons(bf2142_mod_dir=BF2142_DEFAULT):
    """Port 16 real BF2142 EU & PAC handheld weapons (meshes, textures, 1P/3P .baf anims, sounds, HUD icons)."""
    w_srv = zipfile.ZipFile(os.path.join(bf2142_mod_dir, "Objects", "Weapons_server.zip"))
    w_cli = zipfile.ZipFile(os.path.join(bf2142_mod_dir, "Objects", "Weapons_client.zip"))
    s_cli = zipfile.ZipFile(os.path.join(bf2142_mod_dir, "Sound_client.zip"))
    m_cli = zipfile.ZipFile(os.path.join(bf2142_mod_dir, "Menu_client.zip"))

    s2142_map = {n.lower().replace("\\", "/"): n for n in s_cli.namelist() if not n.endswith("/")}
    m2142_map = {n.lower().replace("\\", "/"): n for n in m_cli.namelist() if not n.endswith("/")}

    server_files = {}
    client_files = {}
    run_lines = []
    sounds_needed = set()

    wcli_map = {n.lower().replace("\\", "/"): n for n in w_cli.namelist() if not n.endswith("/")}

    for w, cfg in PORTED_WEAPONS.items():
        # Use verified native BF2 Menu_client.zip icons (level client.zip is not mounted at Menu/)
        icon_rel = f"Ingame\\Weapons\\Icons\\Hud\\{cfg['icon']}"
        sel_rel = f"Ingame\\Weapons\\Icons\\Hud\\Selection\\{cfg['sel']}"

        prefix = f"handheld/{w}/"
        for n in w_srv.namelist():
            nl = n.lower()
            if not nl.startswith(prefix) or n.endswith("/"):
                continue
            dst_path = f"Objects/Weapons/{n}"
            if nl.endswith((".con", ".tweak")):
                txt = w_srv.read(n).decode("latin1", errors="ignore")
                san = sanitize_weapon_text(txt, w, cfg, sounds_needed, icon_rel, sel_rel)
                server_files[dst_path] = san.encode("latin1")
                if nl == f"handheld/{w}/{w}.con":
                    run_lines.append(f"run {dst_path}")
            elif nl.endswith((".inc", ".baf", ".collisionmesh")):
                raw_bytes = w_srv.read(n)
                server_files[dst_path] = raw_bytes
                if nl.endswith((".inc", ".baf")):
                    client_files[dst_path] = raw_bytes

        for n in w_cli.namelist():
            nl = n.lower()
            if not nl.startswith(prefix) or n.endswith("/"):
                continue
            if nl.endswith((".bundledmesh", ".dds")):
                raw_bytes = w_cli.read(n)
                client_files[f"Objects/Weapons/{n}"] = raw_bytes
                # Also pull any cross-folder shared .dds textures (e.g. eu_ar_rocket, sentrygun_addetive)
                if nl.endswith(".bundledmesh"):
                    for m_dds in re.finditer(rb"[A-Za-z0-9_./\\-]+\.dds", raw_bytes, re.I):
                        tp = m_dds.group(0).decode("latin1").replace("\\", "/").lstrip("/")
                        tpl = tp.lower()
                        if tpl.startswith("objects/weapons/"):
                            rel = tpl[len("objects/weapons/"):]
                            hit = wcli_map.get(rel)
                            if hit and f"Objects/Weapons/{hit}" not in client_files:
                                client_files[f"Objects/Weapons/{hit}"] = w_cli.read(hit)

    missing_sounds = []
    for sp in sorted(sounds_needed):
        rel = sp[6:] if sp.lower().startswith("sound/") else sp
        hit = s2142_map.get(rel.lower())
        if hit:
            client_files[f"Objects/Weapons/Sounds2142/{rel}"] = s_cli.read(hit)
        else:
            missing_sounds.append(sp)
    if missing_sounds:
        raise RuntimeError(f"Missing BF2142 weapon sounds: {missing_sounds[:10]}")

    w_srv.close()
    w_cli.close()
    s_cli.close()
    m_cli.close()
    return server_files, client_files, run_lines


# 14 native BF2 Kit definitions giving Team 2 full EU 2142 loadouts and Team 1 full PAC 2142 loadouts
KIT_SPECS = [
    # (kit_name, folder, geom, kitType, aiTemplate, gkit, drop, unlockIdx, sprint, hudName, icon, miniIcon, abilityIcon, items)
    # ---- EU 2142 (Team 2) ----
    ("EU2142_Specops",  "EU2142", "US_Kits", "Specops",  "Specops",  0, 10, 4, 0.2, "HUD_TEXT_MENU_SPAWN_KIT_SPECIALFORCES", "kit_Specops.tga",       "kit_Specops_outline.tga",       None,             ["Unl_Carbine", "EU_Handgun", "USHGR_M67", "c4_explosives", "kni_knife", "ParachuteLauncher"]),
    ("EU2142_Sniper",   "EU2142", "US_Kits", "Sniper",   "Sniper",   6, 16, 6, 0.2, "HUD_TEXT_MENU_SPAWN_KIT_SNIPER",        "kit_Sniper.tga",        "kit_Sniper_outline.tga",        None,             ["eu_sni",      "EU_Handgun", "USHGR_M67", "USMIN_Claymore", "kni_knife", "ParachuteLauncher"]),
    ("EU2142_Assault",  "EU2142", "US_Kits", "Assault",  "Assault",  5, 15, 1, 0.6, "HUD_TEXT_MENU_SPAWN_KIT_ASSAULT",       "kit_Light_Assault.tga", "kit_Light_Assault_outline.tga", "kevlarVest.tga", ["eu_ar_rifle", "EU_Handgun", "USHGR_M67", "hgr_smoke", "kni_knife", "ParachuteLauncher"]),
    ("EU2142_Support",  "EU2142", "US_Kits", "Support",  "Support",  4, 14, 5, 0.6, "HUD_TEXT_MENU_SPAWN_KIT_SUPPORT",       "kit_Heavy_Assault.tga", "kit_Heavy_Assault_outline.tga", "kevlarVest.tga", ["eu_mg",       "EU_Handgun", "USHGR_M67", "ammokit", "kni_knife", "ParachuteLauncher"]),
    ("EU2142_Engineer", "EU2142", "US_Kits", "Engineer", "Engineer", 2, 12, 2, 0.2, "HUD_TEXT_MENU_SPAWN_KIT_ENGINEER",      "kit_Engineer.tga",      "kit_Engineer_outline.tga",      None,             ["Unl_Shotgun", "EU_Handgun", "USHGR_M67", "wrench", "at_mine", "kni_knife", "ParachuteLauncher"]),
    ("EU2142_Medic",    "EU2142", "US_Kits", "Medic",    "Medic",    1, 11, 3, 0.2, "HUD_TEXT_MENU_SPAWN_KIT_MEDIC",         "kit_Medic.tga",         "kit_Medic_outline.tga",         None,             ["Unl_lar_rifle", "EU_Handgun", "USHGR_M67", "medikit", "defibrillator", "kni_knife", "ParachuteLauncher"]),
    ("EU2142_AT",       "EU2142", "US_Kits", "AT",       "AT",       3, 13, 0, 0.6, "HUD_TEXT_MENU_SPAWN_KIT_ANTITANK",      "kit_ATAA.tga",          "kit_ATAA_outline.tga",          "kevlarVest.tga", ["EU_SMG",      "EU_AV",      "EU_Handgun", "kni_knife", "ParachuteLauncher"]),
    # ---- PAC 2142 (Team 1) ----
    ("PAC2142_Specops",  "PAC2142", "CH_Kits", "Specops",  "Specops",  0, 10, 4, 0.2, "HUD_TEXT_MENU_SPAWN_KIT_SPECIALFORCES", "kit_Specops.tga",       "kit_Specops_outline.tga",       None,             ["as_smg",        "as_handgun", "USHGR_M67", "c4_explosives", "kni_knife", "ParachuteLauncher"]),
    ("PAC2142_Sniper",   "PAC2142", "CH_Kits", "Sniper",   "Sniper",   6, 16, 6, 0.2, "HUD_TEXT_MENU_SPAWN_KIT_SNIPER",        "kit_Sniper.tga",        "kit_Sniper_outline.tga",        None,             ["as_sni",        "as_handgun", "USHGR_M67", "USMIN_Claymore", "kni_knife", "ParachuteLauncher"]),
    ("PAC2142_Assault",  "PAC2142", "CH_Kits", "Assault",  "Assault",  5, 15, 1, 0.6, "HUD_TEXT_MENU_SPAWN_KIT_ASSAULT",       "kit_Light_Assault.tga", "kit_Light_Assault_outline.tga", "kevlarVest.tga", ["as_ar_rifle",   "as_handgun", "USHGR_M67", "hgr_smoke", "kni_knife", "ParachuteLauncher"]),
    ("PAC2142_Support",  "PAC2142", "CH_Kits", "Support",  "Support",  4, 14, 5, 0.6, "HUD_TEXT_MENU_SPAWN_KIT_SUPPORT",       "kit_Heavy_Assault.tga", "kit_Heavy_Assault_outline.tga", "kevlarVest.tga", ["as_mg",         "as_handgun", "USHGR_M67", "ammokit", "kni_knife", "ParachuteLauncher"]),
    ("PAC2142_Engineer", "PAC2142", "CH_Kits", "Engineer", "Engineer", 2, 12, 2, 0.2, "HUD_TEXT_MENU_SPAWN_KIT_ENGINEER",      "kit_Engineer.tga",      "kit_Engineer_outline.tga",      None,             ["Unl_Shotgun",   "as_handgun", "USHGR_M67", "wrench", "at_mine", "kni_knife", "ParachuteLauncher"]),
    ("PAC2142_Medic",    "PAC2142", "CH_Kits", "Medic",    "Medic",    1, 11, 3, 0.2, "HUD_TEXT_MENU_SPAWN_KIT_MEDIC",         "kit_Medic.tga",         "kit_Medic_outline.tga",         None,             ["Unl_har_rifle", "as_handgun", "USHGR_M67", "medikit", "defibrillator", "kni_knife", "ParachuteLauncher"]),
    ("PAC2142_AT",       "PAC2142", "CH_Kits", "AT",       "AT",       3, 13, 0, 0.6, "HUD_TEXT_MENU_SPAWN_KIT_ANTITANK",      "kit_ATAA.tga",          "kit_ATAA_outline.tga",          "kevlarVest.tga", ["as_smg",        "As_av",      "as_handgun", "kni_knife", "ParachuteLauncher"]),
]


def build_2142_kits():
    """Generate 14 native BF2 Kit .con files equipping EU 2142 and PAC 2142 with real BF2142 weapons."""
    server_files = {}
    run_lines = []
    for kname, folder, geom, ktype, ai, gkit, drop, uidx, sprint, hname, vicon, micon, aicon, items in KIT_SPECS:
        lines = [
            f"ObjectTemplate.create Kit {kname}",
            "ObjectTemplate.saveInSeparateFile 1",
            "ObjectTemplate.networkableInfo KitInfo",
            f"ObjectTemplate.kitType {ktype}",
            f"ObjectTemplate.aiTemplate {ai}",
            f"ObjectTemplate.geometry {geom}",
            f"ObjectTemplate.geometry.kit {gkit}",
            f"ObjectTemplate.geometry.dropGeom {drop}",
            "ObjectTemplate.setHasCollisionPhysics 1",
            "ObjectTemplate.dropHeadwear helmet",
            f"ObjectTemplate.unlockIndex {uidx}",
            "ObjectTemplate.cullRadiusScale 2.4",
            "",
        ]
        for it in items:
            lines.append(f"ObjectTemplate.addTemplate {it}")
        lines += [
            "",
            "ObjectTemplate.createComponent AbilityHud",
            "ObjectTemplate.abilityHud.ammoSound S_Resupply",
            "ObjectTemplate.abilityHud.healingSound S_Heal",
            "ObjectTemplate.abilityHud.repairingSound S_Repair",
            "",
            "ObjectTemplate.createComponent VehicleHud",
            f'ObjectTemplate.vehicleHud.hudName "{hname}"',
            f'ObjectTemplate.vehicleHud.miniMapIcon "Ingame\\Kits\\Icons\\{micon}"',
            f'ObjectTemplate.vehicleHud.vehicleIcon "Ingame\\Kits\\Icons\\{vicon}"',
            'ObjectTemplate.vehicleHud.spottedIcon "Ingame\\Player\\Icons\\Minimap\\mini_Soldier.dds"',
        ]
        if aicon:
            lines.append(f'ObjectTemplate.vehicleHud.abilityIcon "Ingame\\Weapons\\Icons\\Hud\\SpecialKitIcons\\{aicon}"')
        lines += [
            "ObjectTemplate.vehicleHud.pantingSound S_SprintBreath",
            "ObjectTemplate.vehicleHud.injurySound S_Injury",
            "ObjectTemplate.vehicleHud.vehicleType 7",
            f"ObjectTemplate.sprintStaminaDissipationFactor {sprint}",
            "",
            "ObjectTemplate.createComponent Radio",
            'ObjectTemplate.Radio.spottedMessage "infantry_spotted"',
        ]
        path = f"Objects/Kits/{folder}/{kname}.con"
        server_files[path] = ("\r\n".join(lines) + "\r\n").encode("latin1")
        run_lines.append(f"run {path}")
    return server_files, run_lines


def verify_ported(server_files, client_files, bf2_mod_dir=r"G:\Battlefield 2\mods\bf2"):
    """Static verification of ported BF2142 files against BF2's mounted archives."""
    bf2_zips = [
        zipfile.ZipFile(os.path.join(bf2_mod_dir, "Objects_server.zip")),
        zipfile.ZipFile(os.path.join(bf2_mod_dir, "Booster_server.zip")),
    ]
    bf2_templates = set()
    bf2_props = set()
    bf2_types = set()
    bf2_ai_cmds = set()
    bf2_ai_tpls = {"specops", "sniper", "assault", "support", "engineer", "medic", "at"}
    for z in bf2_zips:
        for n in z.namelist():
            nl = n.lower()
            if nl.endswith((".con", ".tweak")):
                txt = z.read(n).decode("latin1", errors="ignore")
                for m in re.finditer(r"(?i)^\s*ObjectTemplate\.create\s+(\S+)\s+(\S+)", txt, re.M):
                    bf2_types.add(m.group(1).lower())
                    bf2_templates.add(m.group(2).lower())
                for m in re.finditer(r"(?i)^\s*ObjectTemplate\.([A-Za-z0-9_.]+)", txt, re.M):
                    bf2_props.add(m.group(1).lower())
            elif nl.endswith(".ai"):
                txt = z.read(n).decode("latin1", errors="ignore")
                for line in txt.splitlines():
                    ls = line.strip()
                    if ls and not ls.lower().startswith("rem "):
                        bf2_ai_cmds.add(ls.split()[0].lower())
                for m in re.finditer(r"(?i)^\s*(?:aiTemplate|weaponTemplate)\.create\s+(\S+)", txt, re.M):
                    bf2_ai_tpls.add(m.group(1).lower())
        z.close()

    # Collect locally created templates
    local_tpls = set()
    for n, raw in server_files.items():
        if n.lower().endswith((".con", ".tweak")):
            txt = raw.decode("latin1", errors="ignore")
            for m in re.finditer(r"(?i)^\s*ObjectTemplate\.create\s+\S+\s+(\S+)", txt, re.M):
                local_tpls.add(m.group(1).lower())

    client_lower = {n.lower().replace("\\", "/") for n in client_files}
    with zipfile.ZipFile(os.path.join(bf2_mod_dir, "Menu_client.zip")) as mz:
        menu_lower = {n.lower().replace("\\", "/") for n in mz.namelist()}
    errors = []

    for n, raw in server_files.items():
        nl = n.lower()
        if nl.endswith((".con", ".tweak")):
            txt = raw.decode("latin1", errors="ignore")
            for m in re.finditer(r"(?i)^\s*ObjectTemplate\.create\s+(\S+)\s+(\S+)", txt, re.M):
                if m.group(1).lower() not in bf2_types:
                    errors.append(f"{n}: unknown BF2 create class {m.group(1)}")
            for m in re.finditer(r"(?i)^\s*ObjectTemplate\.setNetworkableInfo\s+(\S+)", txt, re.M):
                if m.group(1).lower() not in BF2_NET_INFOS:
                    errors.append(f"{n}: unknown BF2 NetworkableInfo {m.group(1)}")
            for m in re.finditer(r"(?i)^\s*ObjectTemplate\.aiTemplate\s+(\S+)", txt, re.M):
                if m.group(1).lower() not in bf2_ai_tpls:
                    errors.append(f"{n}: aiTemplate not pre-registered in BF2: {m.group(1)}")
            for line in txt.splitlines():
                ls = line.strip()
                if "material" in ls.lower() and not ls.lower().startswith("rem "):
                    for tok in re.findall(r"\b\d+\b", ls):
                        mv = int(tok)
                        if mv > 200 and mv not in (1000, 1016):
                            errors.append(f"{n}: unmapped BF2142 material ID {mv} in '{ls}'")
            # Verify zero bare GenericFireArm (without FireComp) in .tweak
            if nl.endswith(".tweak"):
                cur_fa = None
                has_fc = False
                for line in txt.splitlines():
                    ls = line.strip()
                    mb = re.match(r"(?i)^ObjectTemplate\.(?:create|activeSafe)\s+(\S+)\s+(\S+)", ls)
                    if mb:
                        if cur_fa and not has_fc:
                            errors.append(f"{n}: bare GenericFireArm without FireComp: {cur_fa}")
                        cur_fa = mb.group(2) if mb.group(1).lower() == "genericfirearm" else None
                        has_fc = False
                    elif cur_fa and "firecomp" in ls.lower():
                        has_fc = True
                if cur_fa and not has_fc:
                    errors.append(f"{n}: bare GenericFireArm without FireComp: {cur_fa}")
            for m in re.finditer(r"(?i)^\s*ObjectTemplate\.([A-Za-z0-9_.]+)", txt, re.M):
                p = m.group(1).lower()
                if p not in bf2_props:
                    errors.append(f"{n}: unknown BF2 property ObjectTemplate.{m.group(1)}")
            for m in re.finditer(r"(?i)^\s*ObjectTemplate\.addTemplate\s+(\S+)", txt, re.M):
                t = m.group(1)
                tl = t.lower()
                if not tl.startswith("s_") and tl not in local_tpls and tl not in bf2_templates:
                    errors.append(f"{n}: missing addTemplate {t}")
            for m in re.finditer(r'(?i)^\s*ObjectTemplate\.soundFilename\s+"?([^"\r\n]+)"?', txt, re.M):
                sp = m.group(1).strip().lower().replace("\\", "/").lstrip("/")
                if sp not in client_lower:
                    errors.append(f"{n}: missing sound {sp}")
            for m in re.finditer(r'(?i)^\s*ObjectTemplate\.[A-Za-z0-9_.]+\s+"?([^"\r\n]+\.(?:tga|dds))"?', txt, re.M):
                ip = m.group(1).strip().lower().replace("\\", "/").lstrip("/")
                if ip and not ip.startswith(("objects/", "common/", "levels/")):
                    stem = os.path.splitext(ip)[0]
                    if f"hud/texture/{ip}" not in menu_lower and f"hud/texture/{stem}.dds" not in menu_lower and f"hud/texture/{stem}.tga" not in menu_lower:
                        errors.append(f"{n}: missing Menu_client icon hud/texture/{ip}")
        elif nl.endswith(".ai"):
            txt = raw.decode("latin1", errors="ignore")
            for line in txt.splitlines():
                ls = line.strip()
                if ls and not ls.lower().startswith("rem "):
                    cmd = ls.split()[0].lower()
                    if cmd not in bf2_ai_cmds:
                        errors.append(f"{n}: unknown AI cmd {ls.split()[0]}")
                    if "floatingtank" in ls.lower():
                        errors.append(f"{n}: unmapped FloatingTank")

    # Verify all embedded .dds textures in every ported .bundledMesh exist in client_files (except Common\)
    for n, raw in client_files.items():
        if n.lower().endswith(".bundledmesh"):
            for m in re.finditer(rb"[A-Za-z0-9_./\\-]+\.dds", raw, re.I):
                tp = m.group(0).decode("latin1").lower().replace("\\", "/")
                if tp.startswith("common/"):
                    continue
                if tp not in client_lower:
                    errors.append(f"{n}: missing texture {tp}")

    return errors


if __name__ == "__main__":
    srv, cli, runs, ai_runs, attach = port_vehicles()
    errs = verify_ported(srv, cli)
    print(f"Ported {len(PORTED_VEHICLES)} vehicles: {len(srv)} server files, {len(cli)} client files")
    print(f"  Init runs ({len(runs)}): {runs}")
    print(f"  AI runs ({len(ai_runs)}): {len(ai_runs)} files")
    if errs:
        print(f"ERRORS ({len(errs)}):")
        for e in errs[:30]:
            print("  !", e)
        raise SystemExit(1)
    print("VERIFICATION PASSED: 0 errors!")
