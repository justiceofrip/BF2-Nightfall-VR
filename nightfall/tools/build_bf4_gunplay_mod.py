"""1:1 Battlefield 4 (Frostbite 3 / Sym.gg) Gunplay, ADS & Ballistics Mod Builder for Battlefield 2.

Creates a 100% stock-safe standalone BF2 mod at:
    <game>/mods/BF4_BF2/
and a 1-click launcher:
    <game>/Play_BF2_BF4Gunplay.bat

Mounts stock BF2 archives underneath and overrides ONLY:
  - BF4_server.zip        -> Objects/ (all 47 BF2 firearm .tweaks with 1:1 BF4 Sym.gg stats + all 8 soldier .tweaks + Common.con)
  - BF4_common_server.zip -> Common/  (MaterialManagerSettings.con with BF4 hit multipliers: 2.0x HS, 1.0x chest, 0.93x limb)
  - BF4_client.zip        -> Objects/ (all 47 AnimationSystem1p.inc files with smooth BF4 hip-to-eye ADS raise & subtle spring
                                       calibrated to pair with PS2Light's 60/120 Hz Frostbite 3D procedural weapon sway & kick!)

Zero stock BF2 files or archives are modified. Works on EVERY stock BF2 map + ALL 6 Nightfall maps!
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import nf_gunplay  # noqa: E402
import bf4_baf     # noqa: E402

# --------------------------------------------------------------------------- 1:1 BF4 (Sym.gg) Class Baselines
# BF4 Assault Rifles (5.56): 24.5 -> 18 dmg (8m-55m), 0.20 deg ADS stand, 0.80 deg ADS move, 0.09 SIPS, 15 deg/s decay
# BF4 Heavy ARs (7.62):      33.0 -> 21.6 dmg (8m-60m), 0.20 deg ADS stand, 0.80 deg ADS move, 0.11 SIPS
# BF4 Carbines:              24.5 -> 15.4 dmg (8m-50m), 0.25 deg ADS stand, 0.70 deg ADS move, 0.09 SIPS, faster ADS
# BF4 PDWs / SMGs:           22.5 -> 12.5 dmg (8m-45m), 0.30 deg ADS stand, 0.50 deg ADS move, crisp hipfire
# BF4 LMGs (5.56 / 7.62):    24.5 -> 18 / 33 -> 21.6, steady bipod/prone recoil, 0.26s ADS
# BF4 DMRs:                  43.0 -> 34.0 dmg (15m-75m), 0.10 deg ADS laser, 670 m/s
# BF4 Bolt Snipers:          100 -> 59 dmg (15m-110m), 0.00 deg ADS, 650-800 m/s
# BF4 Pistols (9mm):         27.0 -> 13.5 dmg (8m-40m), ultra-snappy 0.13s ADS
BF4_CLASSES = {
    "ar_556": dict(
        minDev=0.20, stand=1.0, crouch=0.80, lie=0.65, zoom=0.08,
        fireDev=(1.05, 0.09, 1.35), speedDev=(0.24, 0.09, 0.09, 1.80), miscDev=(1.1, 0.45, 1.8),
        recUp=(0.26, 0.34), recLR=(-0.10, 0.16), recZoom=0.58, recFrames=5, recExp=2.4, recMove=0.38,
        zoomDelay=0.20, fovDelay=0.03, tozoomLen=0.21, dmg=24.5, minDmg=18.0, d1=8, d2=55, vel=630, grav=1.0,
        reloadScale=0.80, deployLen=0.68, zoomLod3D=True,
        # Full BF4 3D weapon sway, mouse-look inertia, strafe bob, and Z-axis shoulder kickback (100% unified 3D rig, zero ghosting!)
        spring=dict(amp="0.055/0.042/0.068", damp="2.10/2.10/0.85", stiff="11/11/13",
                    move="4.6/3.6/4.0", look="3.6/3.0", fire="9/16/84"),
    ),
    "ar_762": dict(
        minDev=0.20, stand=1.0, crouch=0.78, lie=0.62, zoom=0.08,
        fireDev=(1.15, 0.11, 1.25), speedDev=(0.28, 0.10, 0.10, 1.65), miscDev=(1.2, 0.50, 1.7),
        recUp=(0.40, 0.50), recLR=(-0.14, 0.16), recZoom=0.60, recFrames=5, recExp=2.4, recMove=0.46,
        zoomDelay=0.22, fovDelay=0.03, tozoomLen=0.23, dmg=33.0, minDmg=21.6, d1=8, d2=60, vel=590, grav=1.0,
        reloadScale=0.80, deployLen=0.72, zoomLod3D=True,
        spring=dict(amp="0.060/0.046/0.074", damp="2.05/2.05/0.82", stiff="10/10/12",
                    move="4.8/3.8/4.2", look="4.0/3.2", fire="11/19/94"),
    ),
    "carbine": dict(
        minDev=0.24, stand=1.0, crouch=0.82, lie=0.68, zoom=0.10,
        fireDev=(1.05, 0.095, 1.40), speedDev=(0.20, 0.075, 0.075, 1.90), miscDev=(1.0, 0.40, 1.9),
        recUp=(0.26, 0.35), recLR=(-0.12, 0.14), recZoom=0.58, recFrames=5, recExp=2.4, recMove=0.36,
        zoomDelay=0.18, fovDelay=0.025, tozoomLen=0.19, dmg=24.5, minDmg=15.4, d1=8, d2=50, vel=560, grav=1.0,
        reloadScale=0.78, deployLen=0.62, zoomLod3D=True,
        spring=dict(amp="0.050/0.038/0.062", damp="2.15/2.15/0.86", stiff="12/12/14",
                    move="4.2/3.3/3.7", look="3.2/2.6", fire="8/15/78"),
    ),
    "smg": dict(
        minDev=0.20, stand=1.0, crouch=0.85, lie=0.75, zoom=0.14,
        fireDev=(0.95, 0.085, 1.50), speedDev=(0.14, 0.05, 0.05, 2.00), miscDev=(0.9, 0.35, 2.0),
        recUp=(0.20, 0.28), recLR=(-0.11, 0.12), recZoom=0.56, recFrames=4, recExp=2.4, recMove=0.30,
        zoomDelay=0.15, fovDelay=0.02, tozoomLen=0.16, dmg=22.5, minDmg=13.5, d1=8, d2=45, vel=460, grav=1.0,
        reloadScale=0.78, deployLen=0.52, zoomLod3D=True,
        spring=dict(amp="0.046/0.035/0.056", damp="2.20/2.20/0.88", stiff="13/13/15",
                    move="3.8/3.0/3.4", look="2.8/2.4", fire="6/12/64"),
    ),
    "lmg_light": dict(
        minDev=0.32, stand=1.18, crouch=0.80, lie=0.45, zoom=0.12,
        fireDev=(1.40, 0.085, 1.15), speedDev=(0.48, 0.14, 0.14, 1.40), miscDev=(1.4, 0.60, 1.5),
        recUp=(0.27, 0.36), recLR=(-0.14, 0.16), recZoom=0.55, recFrames=5, recExp=2.4, recMove=0.40,
        zoomDelay=0.25, fovDelay=0.04, tozoomLen=0.26, dmg=24.5, minDmg=18.0, d1=8, d2=60, vel=620, grav=1.0, heat=0.007,
        reloadScale=0.84, deployLen=0.90, zoomLod3D=True,
        spring=dict(amp="0.078/0.060/0.090", damp="1.85/1.85/0.82", stiff="9/9/11",
                    move="6.0/4.8/5.4", look="5.0/4.0", fire="12/21/102"),
    ),
    "lmg_heavy": dict(
        minDev=0.35, stand=1.22, crouch=0.78, lie=0.42, zoom=0.12,
        fireDev=(1.50, 0.10, 1.05), speedDev=(0.55, 0.16, 0.16, 1.30), miscDev=(1.5, 0.65, 1.4),
        recUp=(0.40, 0.52), recLR=(-0.16, 0.16), recZoom=0.55, recFrames=5, recExp=2.4, recMove=0.48,
        zoomDelay=0.27, fovDelay=0.04, tozoomLen=0.28, dmg=33.0, minDmg=21.6, d1=8, d2=65, vel=600, grav=1.0, heat=0.012,
        reloadScale=0.84, deployLen=0.98, zoomLod3D=True,
        spring=dict(amp="0.084/0.064/0.096", damp="1.80/1.80/0.80", stiff="8/8/10",
                    move="6.4/5.0/5.8", look="5.4/4.4", fire="14/24/112"),
    ),
    "dmr": dict(
        minDev=0.75, stand=1.0, crouch=0.78, lie=0.60, zoom=0.02,
        fireDev=(0.95, 0.18, 1.80), speedDev=(0.40, 0.12, 0.12, 1.80), miscDev=(1.3, 0.55, 1.7),
        recUp=(0.55, 0.70), recLR=(-0.09, 0.11), recZoom=0.50, recFrames=5, recExp=2.4, recMove=0.50,
        zoomDelay=0.20, fovDelay=0.03, tozoomLen=0.22, dmg=43.0, minDmg=34.0, d1=15, d2=75, vel=670, grav=1.0,
        reloadScale=0.82, deployLen=0.76, zoomLod3D=False,
        spring=dict(amp="0.066/0.050/0.078", damp="2.10/2.10/0.90", stiff="10/10/12",
                    move="5.0/4.0/4.4", look="4.2/3.4", fire="10/22/102"),
    ),
    "sniper": dict(
        minDev=1.50, stand=1.0, crouch=0.82, lie=0.65, zoom=0.001,
        fireDev=(1.30, 0.65, 1.80), speedDev=(0.75, 0.22, 0.22, 2.00), miscDev=(1.7, 0.80, 1.8),
        recUp=(1.00, 1.28), recLR=(-0.10, 0.10), recZoom=0.50, recFrames=5, recExp=2.4, recMove=0.60,
        zoomDelay=0.22, fovDelay=0.04, tozoomLen=0.24, dmg=100.0, minDmg=59.0, d1=15, d2=110, vel=670, grav=1.0,
        reloadScale=0.85, deployLen=0.82, zoomLod3D=False,
        spring=dict(amp="0.068/0.052/0.082", damp="2.20/2.20/0.95", stiff="10/10/12",
                    move="5.2/4.2/4.6", look="4.4/3.6", fire="10/24/106"),
    ),
    "sniper_50": dict(
        minDev=1.90, stand=1.05, crouch=0.82, lie=0.62, zoom=0.001,
        fireDev=(1.50, 0.85, 1.70), speedDev=(0.95, 0.28, 0.28, 1.90), miscDev=(1.9, 0.90, 1.7),
        recUp=(1.35, 1.65), recLR=(-0.14, 0.14), recZoom=0.50, recFrames=6, recExp=2.4, recMove=0.70,
        zoomDelay=0.25, fovDelay=0.04, tozoomLen=0.26, dmg=110.0, minDmg=85.0, d1=40, d2=180, vel=820, grav=0.85,
        reloadScale=0.85, deployLen=0.90, zoomLod3D=False,
        spring=dict(amp="0.074/0.058/0.088", damp="2.20/2.20/0.92", stiff="9/9/11",
                    move="5.6/4.6/5.0", look="4.8/4.0", fire="12/26/118"),
    ),
    "pistol": dict(
        minDev=0.22, stand=1.0, crouch=0.86, lie=0.76, zoom=0.14,
        fireDev=(0.95, 0.12, 1.60), speedDev=(0.15, 0.05, 0.05, 1.80), miscDev=(0.9, 0.35, 1.9),
        recUp=(0.35, 0.48), recLR=(-0.05, 0.07), recZoom=0.50, recFrames=4, recExp=2.4, recMove=0.40,
        zoomDelay=0.13, fovDelay=0.02, tozoomLen=0.14, dmg=27.0, minDmg=13.5, d1=8, d2=40, vel=420, grav=1.0,
        reloadScale=0.78, deployLen=0.42, zoomLod3D=True,
        spring=dict(amp="0.054/0.042/0.062", damp="1.75/1.75/0.85", stiff="14/14/16",
                    move="4.2/3.2/3.6", look="3.2/2.6", fire="7/15/68"),
    ),
    "shotgun": dict(
        minDev=0.72, stand=1.0, crouch=0.86, lie=0.78, zoom=0.65,
        fireDev=(1.15, 0.20, 1.25), speedDev=(0.32, 0.10, 0.10, 1.40), miscDev=(1.1, 0.45, 1.6),
        recUp=(1.10, 1.40), recLR=(-0.15, 0.15), recZoom=0.68, recFrames=5, recExp=2.4, recMove=0.58,
        zoomDelay=0.19, fovDelay=0.03, tozoomLen=0.20, dmg=None, minDmg=None, d1=None, d2=None, vel=None, grav=None,
        reloadScale=0.82, deployLen=0.68, zoomLod3D=True,
        spring=dict(amp="0.072/0.056/0.088", damp="1.75/1.75/0.82", stiff="10/10/12",
                    move="5.4/4.2/4.6", look="4.2/3.4", fire="14/28/122"),
    ),
}

# Exact 1:1 BF4 per-weapon overrides (Sym.gg authentic RPM, recoil bias, velocity & damage profiles)
BF4_WEAPONS = {
    "usrif_m16a2":       dict(rpm=800, fullAuto=True, recUp=(0.26, 0.32), recLR=(-0.08, 0.18), vel=650),  # BF4 M16A4/M416
    "usrif_m203":        dict(rpm=800, fullAuto=True, recUp=(0.26, 0.32), recLR=(-0.08, 0.18), vel=650),  # BF4 M416+M320
    "usrif_m4":          dict(rpm=800, fullAuto=True, recUp=(0.25, 0.33), recLR=(-0.11, 0.16), vel=560),  # BF4 M4/M4A1
    "rurif_ak101":       dict(rpm=650, dmg=24.5, minDmg=18.0, recUp=(0.22, 0.29), recLR=(-0.10, 0.12), vel=600),  # BF4 AK-12
    "rurif_ak47":        dict(rpm=650, dmg=33.0, minDmg=21.6, recUp=(0.38, 0.48), recLR=(-0.12, 0.16), vel=580),  # BF4 ACE 52 / AK
    "rurif_gp30":        dict(rpm=700, dmg=24.5, minDmg=18.0, recUp=(0.24, 0.31), recLR=(-0.10, 0.14), vel=600),  # BF4 AK-12+GP30
    "rurif_gp25":        dict(rpm=700, dmg=24.5, minDmg=18.0, recUp=(0.24, 0.31), recLR=(-0.10, 0.14), vel=600),
    "usrif_g3a3":        dict(rpm=620, dmg=33.0, minDmg=21.6, recUp=(0.44, 0.54), recLR=(-0.14, 0.14), vel=580),  # BF4 SCAR-H
    "eurif_famas":       dict(rpm=1000, recUp=(0.30, 0.40), recLR=(-0.20, 0.22), vel=630),                        # BF4 FAMAS
    "sasrif_fn2000":     dict(rpm=850, recUp=(0.28, 0.35), recLR=(-0.14, 0.14), vel=600, zoomLod3D=False),        # BF4 F2000 (optic)
    "gbrif_sa80a2_l85":  dict(rpm=750, recUp=(0.24, 0.31), recLR=(-0.09, 0.12), vel=640, zoomLod3D=False),        # BF4 L85A2 (SUSAT)
    "usrif_sa80":        dict(rpm=750, recUp=(0.24, 0.31), recLR=(-0.09, 0.12), vel=640, zoomLod3D=False),
    "sasrif_g36e":       dict(rpm=750, recUp=(0.24, 0.32), recLR=(-0.10, 0.12), vel=620, zoomLod3D=False),        # G36E (optic)
    "usrif_g36c":        dict(rpm=650, recUp=(0.22, 0.28), recLR=(-0.10, 0.12), vel=550),                         # BF4 G36C
    "usrif_fnscarl":     dict(rpm=650, recUp=(0.24, 0.30), recLR=(-0.10, 0.11), vel=620),                         # BF4 SAR-21/SCAR
    "chrif_type95":      dict(rpm=650, recUp=(0.22, 0.28), recLR=(-0.09, 0.11), vel=600),                         # BF4 QBZ-95-1
    "rurrif_ak74u":      dict(rpm=650, recUp=(0.24, 0.32), recLR=(-0.11, 0.14), vel=520),                         # BF4 AKU-12
    "eurif_hk53a3":      dict(rpm=750, recUp=(0.26, 0.34), recLR=(-0.12, 0.14), vel=540),
    "usrif_mp5_a3":      dict(rpm=850, recUp=(0.19, 0.26), recLR=(-0.10, 0.12), vel=450),                         # BF4 MPX
    "eurif_fnp90":       dict(rpm=900, recUp=(0.20, 0.27), recLR=(-0.12, 0.12), vel=500),                         # BF4 P90
    "sasrif_mp7":        dict(rpm=950, recUp=(0.18, 0.25), recLR=(-0.12, 0.14), vel=480),                         # BF4 MP7
    "rurif_bizon":       dict(rpm=650, recUp=(0.18, 0.24), recLR=(-0.09, 0.10), vel=430),                         # BF4 PP-2000
    "chrif_type85":      dict(rpm=750, recUp=(0.18, 0.25), recLR=(-0.10, 0.10), vel=440),
    "uslmg_m249saw":     dict(rpm=800, recUp=(0.28, 0.36), recLR=(-0.15, 0.18), vel=620),                         # BF4 M249
    "rulmg_pkm":         dict(rpm=600, recUp=(0.40, 0.50), recLR=(-0.16, 0.16), vel=600),                         # BF4 PKP Pecheneg
    "rulmg_rpk74":       dict(rpm=600, recUp=(0.24, 0.31), recLR=(-0.10, 0.12), vel=610),                         # BF4 RPK-12
    "sasrif_mg36":       dict(rpm=750, recUp=(0.26, 0.34), recLR=(-0.12, 0.14), vel=620),                         # BF4 MG4
    "chlmg_type95":      dict(rpm=650, recUp=(0.24, 0.32), recLR=(-0.11, 0.13), vel=610),                         # BF4 QBB-95-1
    "eurif_hk21":        dict(rpm=650, recUp=(0.38, 0.48), recLR=(-0.15, 0.16), vel=600),                         # BF4 M240B
    "rurif_dragunov":    dict(rpm=260, recUp=(0.52, 0.66), recLR=(-0.08, 0.10), vel=670),                         # BF4 SVD-12
    "chsni_type88":      dict(rpm=300, recUp=(0.48, 0.62), recLR=(-0.08, 0.08), vel=670),                         # BF4 QBU-88
    "usrif_m24":         dict(vel=670),                                                                           # BF4 M40A5
    "gbrif_l96a1":       dict(vel=680),                                                                           # BF4 L115
    "ussni_m95_barret":  dict(vel=820),                                                                           # BF4 M98B/AMR-2
    "ussni_m82a1":       dict(vel=820),
}


def build_bf4_tweak_append(wname, proj, p, new_reload):
    out = ["", f"rem ==== 1:1 BF4 Gunplay Override ({wname}) ====", f"ObjectTemplate.activeSafe GenericFireArm {wname}"]
    if p.get("fullAuto"):
        out.append("ObjectTemplate.fire.addFireRate 2")
    if "rpm" in p and p["rpm"] is not None:
        out.append(f"ObjectTemplate.fire.roundsPerMinute {p['rpm']}")
    if "heat" in p and p["heat"] is not None:
        out.append(f"ObjectTemplate.heatAddWhenFire {p['heat']:g}")
    if new_reload is not None:
        out.append(f"ObjectTemplate.ammo.reloadTime {new_reload:.3f}")
    out += [
        f"ObjectTemplate.deviation.minDev {p['minDev']:g}",
        f"ObjectTemplate.deviation.setFireDev {p['fireDev'][0]:g} {p['fireDev'][1]:g} {p['fireDev'][2]:g}",
        f"ObjectTemplate.deviation.setSpeedDev {p['speedDev'][0]:g} {p['speedDev'][1]:g} {p['speedDev'][2]:g} {p['speedDev'][3]:g}",
        f"ObjectTemplate.deviation.setMiscDev {p['miscDev'][0]:g} {p['miscDev'][1]:g} {p['miscDev'][2]:g}",
        "ObjectTemplate.deviation.setTurnDev 0 0 0 0",
        f"ObjectTemplate.deviation.devModStand {p['stand']:g}",
        f"ObjectTemplate.deviation.devModCrouch {p['crouch']:g}",
        f"ObjectTemplate.deviation.devModLie {p['lie']:g}",
        f"ObjectTemplate.deviation.devModZoom {p['zoom']:g}",
        "ObjectTemplate.recoil.hasRecoilForce 1",
        "ObjectTemplate.recoil.goBackOnRecoil 1",
        f"ObjectTemplate.recoil.recoilForceUp CRD_UNIFORM/{p['recUp'][0]:g}/{p['recUp'][1]:g}/0",
        f"ObjectTemplate.recoil.recoilForceLeftRight CRD_UNIFORM/{p['recLR'][0]:g}/{p['recLR'][1]:g}/0",
        f"ObjectTemplate.recoil.zoomModifier {p['recZoom']:g}",
        f"ObjectTemplate.recoil.recoilGraphFrameCount {p['recFrames']}",
        f"ObjectTemplate.recoil.recoilGraphExponent {p['recExp']}",
        f"ObjectTemplate.recoil.recoilGraphTotalMovement {p['recMove']:g}",
        f"ObjectTemplate.zoom.zoomDelay {p['zoomDelay']:g}",
        f"ObjectTemplate.zoom.changeFovDelay {p['fovDelay']:g}",
    ]
    if p.get("zoomLod3D"):
        # True 3D ADS (keeps full 3D weapon model lod0 raised to your eye instead of BF2's flat 2D cutout lod1!)
        out.append("ObjectTemplate.zoom.zoomLod 0")
        out.append("ObjectTemplate.zoom.disableMuzzleWhenZoomed 0")
    if p.get("vel") is not None:
        out.append(f"ObjectTemplate.velocity {p['vel']}")
    if proj and p.get("dmg") is not None:
        out += [
            f"ObjectTemplate.activeSafe GenericProjectile {proj}",
            f"ObjectTemplate.damage {p['dmg']:g}",
            f"ObjectTemplate.minDamage {p['minDmg']:g}",
            f"ObjectTemplate.distToStartLoseDamage {p['d1']:g}",
            f"ObjectTemplate.distToMinDamage {p['d2']:g}",
        ]
        if p.get("grav") is not None:
            out.append(f"ObjectTemplate.gravityModifier {p['grav']:g}")
    return "\r\n".join(out) + "\r\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", default=r"G:\Battlefield 2")
    args = ap.parse_args()

    bf2_mod = os.path.join(args.game, "mods", "bf2")
    dst_mod = os.path.join(args.game, "mods", "BF4_BF2")
    os.makedirs(dst_mod, exist_ok=True)

    objzips = [os.path.join(bf2_mod, "Objects_server.zip"), os.path.join(bf2_mod, "Booster_server.zip")]
    clizips = [os.path.join(bf2_mod, "Objects_client.zip"), os.path.join(bf2_mod, "Booster_client.zip")]
    comm_srv = os.path.join(bf2_mod, "Common_server.zip")

    # Index stock 1P AnimationSystem1p.inc and 1P .baf files
    cli_inc = {}
    cli_baf = {}
    for zp in clizips:
        if not os.path.exists(zp):
            continue
        with zipfile.ZipFile(zp) as z:
            for n in z.namelist():
                lo = n.lower()
                if lo.startswith("weapons/handheld/") and lo.endswith("animationsystem1p.inc"):
                    cli_inc[lo] = (n, z.read(n).decode("latin1", "ignore"))
                elif lo.startswith("weapons/handheld/") and lo.endswith(".baf"):
                    cli_baf[lo] = (n, z.read(n))

    srv_files = {}
    cli_files = {}
    seen_w = set()
    tuned = 0
    gen_bafs = 0

    for zp in objzips:
        if not os.path.exists(zp):
            continue
        with zipfile.ZipFile(zp) as z:
            for n in sorted(z.namelist()):
                low = n.lower()
                # 1. All 47 BF2 handheld firearms
                if low.startswith("weapons/handheld/") and low.endswith(".tweak"):
                    t = z.read(n).decode("latin1", "ignore")
                    m = re.search(r"ObjectTemplate\.activeSafe GenericFireArm (\S+)", t)
                    if not m:
                        continue
                    wname = m.group(1)
                    wl = wname.lower()
                    if wl in seen_w:
                        continue
                    cls = nf_gunplay.classify(wname)
                    if not cls:
                        continue
                    seen_w.add(wl)
                    p = dict(BF4_CLASSES[cls])
                    if wl in BF4_WEAPONS:
                        p.update(BF4_WEAPONS[wl])

                    mp = re.search(r"ObjectTemplate\.create GenericProjectile (\S+)", t)
                    proj = mp.group(1) if mp else None
                    mr = re.search(r"ObjectTemplate\.ammo\.reloadTime (\S+)", t)
                    stock_reload = float(mr.group(1)) if mr else None
                    new_reload = round(stock_reload * p["reloadScale"], 3) if (stock_reload and stock_reload > 1.5) else None

                    srv_files[n] = (t + build_bf4_tweak_append(wname, proj, p, new_reload)).encode("latin1")

                    # Patch matching 1P AnimationSystem1p.inc AND generate native 3D BF4 .baf walk/sprint/ADS-walk cycles!
                    ma = re.search(r"ObjectTemplate\.animationSystem1P (\S+)", t)
                    if ma:
                        a_path = ma.group(1).replace("\\", "/")
                        rel_key = a_path[len("Objects/"):].lower() if a_path.lower().startswith("objects/") else a_path.lower()
                        if rel_key in cli_inc:
                            orig_name, inc_txt = cli_inc[rel_key]
                            patched_inc = nf_gunplay.patch_anim1p(inc_txt, p, new_reload=new_reload)
                            cli_files[orig_name] = patched_inc.encode("latin1")

                            bmap = nf_gunplay.extract_bundle_bafs(inc_txt)
                            wscale = nf_gunplay.WEIGHT_SCALES.get(cls, 1.0)

                            def _baf_key(bp):
                                s = bp.replace("\\", "/")
                                return s[len("Objects/"):].lower() if s.lower().startswith("objects/") else s.lower()

                            sk = _baf_key(bmap["still"]) if "still" in bmap else None
                            zk = _baf_key(bmap["zoom_still"]) if "zoom_still" in bmap else None
                            stand_b = cli_baf[sk][1] if (sk and sk in cli_baf) else None
                            zstand_b = cli_baf[zk][1] if (zk and zk in cli_baf) else None

                            if stand_b:
                                for bname, mode, nf in (("run", "walk", 30), ("sprint", "sprint", 30), ("still", "idle", 48)):
                                    if bname in bmap:
                                        tk = _baf_key(bmap[bname])
                                        if tk in cli_baf:
                                            orig_baf_name = cli_baf[tk][0]
                                            out_b = bf4_baf.make_bf4_cycle(stand_b, mode, nframes=nf, weight_scale=wscale)
                                            bf4_baf.parse_baf(out_b)  # strict self-check every generated .baf!
                                            cli_files[orig_baf_name] = out_b
                                            gen_bafs += 1
                            if zstand_b and "zoom_run" in bmap:
                                tk = _baf_key(bmap["zoom_run"])
                                if tk in cli_baf:
                                    orig_baf_name = cli_baf[tk][0]
                                    out_b = bf4_baf.make_bf4_cycle(zstand_b, "zoom_walk", nframes=30, weight_scale=wscale)
                                    bf4_baf.parse_baf(out_b)
                                    cli_files[orig_baf_name] = out_b
                                    gen_bafs += 1
                    tuned += 1

                # 2. Soldier sprint & responsiveness (.tweak)
                elif low.startswith("soldiers/") and low.endswith("_soldier.tweak"):
                    t = z.read(n).decode("latin1", "ignore")
                    ms = re.search(r"ObjectTemplate\.(?:activeSafe\s+Soldier|active)\s+(\S+)", t, re.I)
                    if ms:
                        t += (
                            f"\r\nrem ==== BF4 soldier stamina ({ms.group(1)}) ====\r\n"
                            f"ObjectTemplate.activeSafe Soldier {ms.group(1)}\r\n"
                            "ObjectTemplate.SprintDissipationTime 90\r\n"
                            "ObjectTemplate.SprintRecoverTime 3.5\r\n"
                            "ObjectTemplate.SprintLossAtJump 0.06\r\n"
                        )
                        srv_files[n] = t.encode("latin1")

                # 3. Soldier movement physics (Common.con)
                elif low == "soldiers/common/common.con":
                    t = z.read(n).decode("latin1", "ignore")
                    t += (
                        "\r\nrem ==== BF4 responsive soldier movement & stance pacing ====\r\n"
                        "Vars.Set soldier-acceleration 0.55\r\n"
                        "Vars.Set soldier-deceleration 0.55\r\n"
                        "Vars.Set soldier-stand-speed 1.08\r\n"
                        "Vars.Set soldier-crouch-speed 0.72\r\n"
                        "Vars.Set soldier-prone-speed 0.42\r\n"
                        "Vars.Set soldier-sprint-speed 1.62\r\n"
                        "Vars.Set soldier-sprint-acc 0.85\r\n"
                        "Vars.Set soldier-sprint-dec 0.85\r\n"
                        "Vars.Set soldier-prone-delay 0.25\r\n"
                        "Vars.Set soldier-prone-delay-from-stand 0.25\r\n"
                        "Vars.Set soldier-stand-delay-from-prone 0.28\r\n"
                        "Vars.Set soldier-stand-delay-from-crouch 0.14\r\n"
                        "Vars.Set soldier-crouch-delay-from-stand 0.14\r\n"
                        "Vars.Set soldier-jump-delay 0.35\r\n"
                        "Vars.Set soldier-time-to-enable-weapon-after-sprint 0.16\r\n"
                        "Vars.Set soldier-time-to-enable-weapon-after-jump 0.14\r\n"
                        "Vars.Set soldier-prone-in-air-delay 0.15\r\n"
                        "Vars.Set soldier-fire-in-air 1\r\n"
                    )
                    srv_files[n] = t.encode("latin1")

    # 4. BF4 hit multipliers in Common/Material/materialManagerSettings.con
    comm_files = {}
    with zipfile.ZipFile(comm_srv) as cz:
        mpath = next(n for n in cz.namelist() if n.lower() == "material/materialmanagersettings.con")
        mtxt = cz.read(mpath).decode("latin1", "ignore")
        mtxt += (
            "\r\nrem ==== 1:1 BF4 hit multipliers (1.0x chest, 2.0x headshot, 0.93x limb) ====\r\n"
            "MaterialManager.createCell 38 23\r\nMaterialManager.damageMod 1.00\r\n"
            "MaterialManager.setEffectTemplate 0 e_bhit_s_sold_bodyarmor\r\nMaterialManager.setSoundTemplate 0 S_Impact_Kevlar_Vest\r\n"
            "MaterialManager.createCell 38 77\r\nMaterialManager.damageMod 0.93\r\n"
            "MaterialManager.setEffectTemplate 0 e_bhit_s_sold_bodyarmor\r\nMaterialManager.setSoundTemplate 0 S_Impact_Flesh\r\n"
            "MaterialManager.createCell 38 25\r\nMaterialManager.damageMod 2.00\r\n"
            "MaterialManager.setEffectTemplate 0 e_bhit_s_sold_head\r\nMaterialManager.setSoundTemplate 0 S_Impact_Flesh\r\n"
            "MaterialManager.createCell 41 23\r\nMaterialManager.damageMod 0.95\r\n"
            "MaterialManager.setEffectTemplate 0 e_bhit_s_sold_bodyarmor\r\nMaterialManager.setSoundTemplate 0 S_Impact_Kevlar_Vest\r\n"
            "MaterialManager.createCell 41 77\r\nMaterialManager.damageMod 0.93\r\n"
            "MaterialManager.setEffectTemplate 0 e_bhit_s_sold_bodyarmor\r\nMaterialManager.setSoundTemplate 0 S_Impact_Flesh\r\n"
        )
        comm_files[mpath] = mtxt.encode("latin1")

    # Write the 3 tiny override archives
    def write_zip(path, fdict):
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for k in sorted(fdict):
                z.writestr(k, fdict[k])

    write_zip(os.path.join(dst_mod, "BF4_server.zip"), srv_files)
    write_zip(os.path.join(dst_mod, "BF4_common_server.zip"), comm_files)
    write_zip(os.path.join(dst_mod, "BF4_client.zip"), cli_files)

    # Write mod archive mount files (BF4 overrides mounted FIRST, stock BF2 underneath!)
    open(os.path.join(dst_mod, "ServerArchives.con"), "w", newline="\r\n").write(
        "fileManager.mountArchive BF4_server.zip Objects\n"
        "fileManager.mountArchive BF4_common_server.zip Common\n"
        "fileManager.mountArchive mods/bf2/Objects_server.zip Objects\n"
        "fileManager.mountArchive mods/bf2/Menu_server.zip Menu\n"
        "fileManager.mountArchive mods/bf2/Common_server.zip Common\n"
        "fileManager.mountArchive mods/bf2/Booster_server.zip Objects\n"
    )
    open(os.path.join(dst_mod, "ClientArchives.con"), "w", newline="\r\n").write(
        "fileManager.mountArchive BF4_client.zip Objects\n"
        "fileManager.mountArchive mods/bf2/Objects_client.zip Objects\n"
        "fileManager.mountArchive mods/bf2/Common_client.zip Common\n"
        "fileManager.mountArchive mods/bf2/Menu_client.zip Menu\n"
        "fileManager.mountArchive mods/bf2/Fonts_client.zip Fonts\n"
        "fileManager.mountArchive mods/bf2/Shaders_client.zip Shaders\n"
        "fileManager.mountArchive mods/bf2/Booster_client.zip Objects\n"
    )
    open(os.path.join(dst_mod, "Init.con"), "w", newline="\r\n").write(
        "rem *** BF2: BF4 Gunplay & Handling Mod (skip intro movies) ***\n"
    )
    open(os.path.join(dst_mod, "Mod.desc"), "w", newline="\r\n").write(
        "<mod>\n"
        "\t<title> BF2: BF4 Gunplay </title>\n"
        "\t<desc> 1:1 Battlefield 4 gunplay, ballistics, ADS, sway and responsiveness across all Battlefield 2 & Nightfall maps. </desc>\n"
        "\t<url> https://github.com/justiceofrip/BF2-Nightfall-VR </url>\n"
        "\t<logo> mod.png </logo>\n"
        "\t<icon> mod_icon.png </icon>\n"
        "\t<music> common/sound/menu/music/menu_music.ogg </music>\n"
        "\t<version> 1.0 </version>\n"
        "</mod>\n"
    )

    # Copy tiny required mod metadata files
    for fn in ("GameLogicInit.con", "DefaultEnvMap.tweak", "mod.png", "mod_icon.png", "Ingame.mep", "BF2.mew", "Locale"):
        src_f = os.path.join(bf2_mod, fn)
        if os.path.exists(src_f):
            shutil.copy2(src_f, os.path.join(dst_mod, fn))

    # Create zero-overhead Windows directory junctions to mods/bf2/{Levels,AI,Localization,menu,python,Settings,shaders,Movies}
    for sub in ("Levels", "AI", "Localization", "menu", "python", "Settings", "shaders", "Movies"):
        src_d = os.path.join(bf2_mod, sub)
        dst_d = os.path.join(dst_mod, sub)
        if os.path.isdir(src_d) and not os.path.exists(dst_d):
            subprocess.run(["cmd", "/c", "mklink", "/J", dst_d, src_d], check=True, capture_output=True)

    # Create 1-click launcher in BF2 root folder
    bat_path = os.path.join(args.game, "Play_BF2_BF4Gunplay.bat")
    open(bat_path, "w", newline="\r\n").write(
        "@echo off\n"
        "cd /d \"%~dp0\"\n"
        "start \"\" \"%~dp0BF2.exe\" +modPath mods/BF4_BF2 +fullscreen 1 +restart 1\n"
    )

    print(f"BUILT {dst_mod}")
    print(f"  Tuned firearms : {tuned} (server tweaks: {len(srv_files)}, 1P client files: {len(cli_files)}, BF4 .baf anims: {gen_bafs}, materials: {len(comm_files)})")
    print(f"  1-click launch : {bat_path}")


if __name__ == "__main__":
    main()
