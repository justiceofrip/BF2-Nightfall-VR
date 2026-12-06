"""Modern BC2 / BF3 / BF4-style gunplay & soldier responsiveness overhaul for Karkand: Nightfall.

Why stock BF2 (Refractor 2) feels "turn-based" (stop, crouch, wait, tap-fire):
  1. Huge invisible ADS RNG cone: stock devModZoom is 0.75-1.0 (barely tighter than hipfire!),
     devModStand is 1.5-3.5, setSpeedDev adds +1.0..3.0 deg the moment you strafe, and
     setFireDev/setMiscDev decay at 0.05 (taking 2+ seconds to settle after a burst or step).
  2. Heavy armor sponge wall: MaterialManager cell (38, 23) cuts small-arms damage by 34% (0.66x),
     turning 25-dmg M4s into 7-shot kills and 19-dmg MP5s into 8-shot waterguns.
  3. Sluggish soldier acceleration (0.2), 0.7s dead-trigger after hopping a curb, 0.8s prone locks,
     and 8s sprint / 20s stamina recovery.

This generates Nightfall/NF_Gunplay.con (100% map-local -- never modifies stock BF2 archives):
  - Laser-crisp first-shot ADS (bullets go where your sights point), smooth strafe-peeking,
    fast 0.25s burst recovery, and realistic hipfire vs ADS distinction.
  - Skillful, controllable vertical recoil with tight horizontal sway instead of random cone RNG.
  - Modern BF3/BF4 TTK (~240-320ms on ARs/SMGs: 4-shot close / 5-shot long, 2-shot headshots).
  - Responsive soldier acceleration, counter-strafing, stance transitions, and fluid sprint.
"""
import os
import re
import sys
import zipfile

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import bf4_baf  # noqa: E402

WEIGHT_SCALES = {
    "pistol": 0.78, "smg": 0.85, "carbine": 0.96, "ar_556": 1.00,
    "ar_762": 1.10, "shotgun": 1.12, "dmr": 1.12, "sniper": 1.18,
    "sniper_50": 1.25, "lmg_light": 1.20, "lmg_heavy": 1.28,
}


def extract_bundle_bafs(inc_text):
    """Return dict mapping bundle name ('still', 'run', 'sprint', 'zoom_still', 'zoom_run') -> original .baf path."""
    res = {}
    cur = None
    for raw in inc_text.splitlines():
        lo = raw.strip().lower()
        if lo.startswith("animationsystem.createbundle "):
            cur = lo.split(None, 1)[1].strip()
        elif lo.startswith("animationbundle.addanimation ") and cur in ("still", "run", "sprint", "zoom_still", "zoom_run"):
            if cur not in res:
                res[cur] = raw.strip().split(None, 1)[1].strip()
    return res


PROFILES = {
    "ar_556": dict(
        minDev=0.28, stand=1.0, crouch=0.85, lie=0.70, zoom=0.12,
        fireDev=(1.10, 0.11, 1.00), speedDev=(0.28, 0.10, 0.10, 1.40), miscDev=(1.2, 0.5, 1.5),
        recUp=(0.35, 0.48), recLR=(-0.10, 0.10), recZoom=0.60, recFrames=5, recExp=2.5, recMove=0.45,
        zoomDelay=0.22, fovDelay=0.04, tozoomLen=0.24, dmg=30, minDmg=21, d1=28, d2=80, vel=600,
        reloadScale=0.82, deployLen=0.72,
        spring=dict(amp="0.055/0.042/0.068", damp="2.10/2.10/0.85", stiff="11/11/13",
                    move="4.6/3.6/4.0", look="3.6/3.0", fire="9/16/84"),
    ),
    "carbine": dict(
        minDev=0.26, stand=1.0, crouch=0.85, lie=0.72, zoom=0.14,
        fireDev=(1.10, 0.12, 1.05), speedDev=(0.22, 0.08, 0.08, 1.50), miscDev=(1.1, 0.45, 1.6),
        recUp=(0.32, 0.45), recLR=(-0.11, 0.11), recZoom=0.60, recFrames=5, recExp=2.5, recMove=0.42,
        zoomDelay=0.20, fovDelay=0.04, tozoomLen=0.22, dmg=29, minDmg=19, d1=22, d2=70, vel=560, rpm=750,
        reloadScale=0.80, deployLen=0.66,
        spring=dict(amp="0.050/0.038/0.062", damp="2.15/2.15/0.86", stiff="12/12/14",
                    move="4.2/3.3/3.7", look="3.2/2.6", fire="8/15/78"),
    ),
    "ar_762": dict(
        minDev=0.30, stand=1.0, crouch=0.82, lie=0.68, zoom=0.12,
        fireDev=(1.25, 0.14, 0.90), speedDev=(0.32, 0.11, 0.11, 1.30), miscDev=(1.3, 0.55, 1.4),
        recUp=(0.48, 0.65), recLR=(-0.14, 0.14), recZoom=0.62, recFrames=5, recExp=2.5, recMove=0.52,
        zoomDelay=0.23, fovDelay=0.04, tozoomLen=0.25, dmg=36, minDmg=25, d1=32, d2=90, vel=620, rpm=650,
        reloadScale=0.82, deployLen=0.76,
        spring=dict(amp="0.060/0.046/0.074", damp="2.05/2.05/0.82", stiff="10/10/12",
                    move="4.8/3.8/4.2", look="4.0/3.2", fire="11/19/94"),
    ),
    "smg": dict(
        minDev=0.22, stand=1.0, crouch=0.88, lie=0.78, zoom=0.18,
        fireDev=(0.95, 0.09, 1.15), speedDev=(0.16, 0.06, 0.06, 1.60), miscDev=(1.0, 0.40, 1.7),
        recUp=(0.24, 0.34), recLR=(-0.10, 0.10), recZoom=0.60, recFrames=4, recExp=2.5, recMove=0.35,
        zoomDelay=0.17, fovDelay=0.03, tozoomLen=0.19, dmg=26, minDmg=15, d1=16, d2=55, vel=480,
        reloadScale=0.80, deployLen=0.56,
        spring=dict(amp="0.046/0.035/0.056", damp="2.20/2.20/0.88", stiff="13/13/15",
                    move="3.8/3.0/3.4", look="2.8/2.4", fire="6/12/64"),
    ),
    "lmg_light": dict(
        minDev=0.38, stand=1.20, crouch=0.82, lie=0.55, zoom=0.16,
        fireDev=(1.50, 0.09, 0.80), speedDev=(0.55, 0.16, 0.16, 1.10), miscDev=(1.5, 0.65, 1.3),
        recUp=(0.30, 0.44), recLR=(-0.13, 0.13), recZoom=0.58, recFrames=5, recExp=2.5, recMove=0.45,
        zoomDelay=0.26, fovDelay=0.05, tozoomLen=0.28, dmg=29, minDmg=20, d1=30, d2=85, vel=580, heat=0.008,
        reloadScale=0.85, deployLen=0.96,
        spring=dict(amp="0.072/0.056/0.082", damp="1.95/1.95/0.92", stiff="10/10/12",
                    move="5.6/4.4/5.0", look="4.4/3.6", fire="10/18/92"),
    ),
    "lmg_heavy": dict(
        minDev=0.40, stand=1.25, crouch=0.80, lie=0.52, zoom=0.15,
        fireDev=(1.60, 0.12, 0.75), speedDev=(0.65, 0.18, 0.18, 1.00), miscDev=(1.6, 0.70, 1.2),
        recUp=(0.44, 0.60), recLR=(-0.15, 0.15), recZoom=0.58, recFrames=5, recExp=2.5, recMove=0.52,
        zoomDelay=0.28, fovDelay=0.05, tozoomLen=0.30, dmg=38, minDmg=26, d1=35, d2=95, vel=600, rpm=600, heat=0.015,
        reloadScale=0.85, deployLen=1.05,
        spring=dict(amp="0.076/0.058/0.086", damp="2.00/2.00/0.90", stiff="9/9/11",
                    move="5.8/4.6/5.2", look="4.8/3.8", fire="12/22/100"),
    ),
    "dmr": dict(
        minDev=0.80, stand=1.0, crouch=0.80, lie=0.65, zoom=0.03,
        fireDev=(1.00, 0.22, 1.50), speedDev=(0.45, 0.15, 0.15, 1.50), miscDev=(1.4, 0.60, 1.5),
        recUp=(0.62, 0.82), recLR=(-0.10, 0.10), recZoom=0.52, recFrames=5, recExp=2.5, recMove=0.55,
        zoomDelay=0.22, fovDelay=0.04, tozoomLen=0.24, dmg=52, minDmg=38, d1=45, d2=120, vel=860,
        reloadScale=0.85, deployLen=0.80,
        spring=dict(amp="0.064/0.048/0.074", damp="2.20/2.20/1.00", stiff="11/11/13",
                    move="4.8/3.8/4.2", look="3.8/3.2", fire="9/20/95"),
    ),
    "sniper": dict(
        minDev=1.60, stand=1.0, crouch=0.85, lie=0.70, zoom=0.003,
        fireDev=(1.40, 0.70, 1.60), speedDev=(0.80, 0.25, 0.25, 1.80), miscDev=(1.8, 0.85, 1.6),
        recUp=(1.10, 1.40), recLR=(-0.12, 0.12), recZoom=0.52, recFrames=5, recExp=2.5, recMove=0.65,
        zoomDelay=0.24, fovDelay=0.05, tozoomLen=0.26, dmg=92, minDmg=65, d1=60, d2=180, vel=950,
        reloadScale=0.88, deployLen=0.86,
        spring=dict(amp="0.066/0.050/0.078", damp="2.40/2.40/1.05", stiff="11/11/13",
                    move="5.0/4.0/4.4", look="4.0/3.4", fire="8/22/98"),
    ),
    "sniper_50": dict(
        minDev=2.00, stand=1.05, crouch=0.85, lie=0.65, zoom=0.003,
        fireDev=(1.60, 0.90, 1.50), speedDev=(1.00, 0.30, 0.30, 1.70), miscDev=(2.0, 0.95, 1.5),
        recUp=(1.50, 1.85), recLR=(-0.16, 0.16), recZoom=0.52, recFrames=6, recExp=2.5, recMove=0.75,
        zoomDelay=0.26, fovDelay=0.05, tozoomLen=0.28, dmg=125, minDmg=90, d1=80, d2=240, vel=1000,
        reloadScale=0.88, deployLen=0.95,
        spring=dict(amp="0.072/0.056/0.086", damp="2.40/2.40/1.00", stiff="10/10/12",
                    move="5.4/4.4/4.8", look="4.4/3.8", fire="10/25/110"),
    ),
    "pistol": dict(
        minDev=0.24, stand=1.0, crouch=0.88, lie=0.78, zoom=0.16,
        fireDev=(1.00, 0.14, 1.30), speedDev=(0.18, 0.06, 0.06, 1.50), miscDev=(1.0, 0.40, 1.6),
        recUp=(0.40, 0.55), recLR=(-0.06, 0.06), recZoom=0.52, recFrames=4, recExp=2.5, recMove=0.45,
        zoomDelay=0.15, fovDelay=0.03, tozoomLen=0.17, dmg=30, minDmg=18, d1=16, d2=50, vel=520,
        reloadScale=0.80, deployLen=0.46,
        spring=dict(amp="0.050/0.040/0.056", damp="1.75/1.75/0.95", stiff="15/15/17",
                    move="3.8/3.0/3.4", look="2.6/2.2", fire="5/13/60"),
    ),
    "shotgun": dict(
        minDev=0.80, stand=1.0, crouch=0.88, lie=0.80, zoom=0.68,
        fireDev=(1.20, 0.22, 1.00), speedDev=(0.35, 0.12, 0.12, 1.20), miscDev=(1.2, 0.50, 1.4),
        recUp=(1.20, 1.55), recLR=(-0.18, 0.18), recZoom=0.70, recFrames=5, recExp=2.5, recMove=0.65,
        zoomDelay=0.20, fovDelay=0.04, tozoomLen=0.22, dmg=None, minDmg=None, d1=None, d2=None, vel=None,
        reloadScale=0.85, deployLen=0.72,
        spring=dict(amp="0.068/0.054/0.084", damp="1.75/1.75/0.90", stiff="11/11/13",
                    move="5.0/4.0/4.4", look="3.6/3.0", fire="13/26/115"),
    ),
}


def classify(wname):
    lo = wname.lower()
    # Note: usrgl_m203 / rurgl_gp30 / rurgl_gp25 are the grenade launchers (rgl_),
    # whereas usrif_m203 / rurif_gp30 / rurif_gp25 are the US & MEC Assault RIFLES!
    if any(k in lo for k in ("kni_", "hgr_", "c4", "medikit", "ammokit", "wrench", "defib", "mine",
                             "claymore", "at_", "atp_", "eryx", "smaw", "rpg", "rgl_", "gl_",
                             "smoke", "flash", "grappling", "zipline", "nvg", "binoc", "parachute",
                             "simrad", "gbgr_", "sasgr_")):
        return None
    if "pis_" in lo:
        return "pistol"
    if "sht_" in lo or "remington" in lo or "benelli" in lo:
        return "shotgun"
    if "pkm" in lo or "hk21" in lo:
        return "lmg_heavy"
    if "lmg_" in lo or "mg36" in lo:
        return "lmg_light"
    if "m95" in lo or "m82" in lo:
        return "sniper_50"
    if lo.endswith("_m24") or "l96" in lo:
        return "sniper"
    if "dragunov" in lo or "type88" in lo:
        return "dmr"
    if any(k in lo for k in ("mp5", "bizon", "type85", "fnp90", "mp7")):
        return "smg"
    if any(k in lo for k in ("ak101", "ak47", "g3a3", "gp30", "gp25")):
        return "ar_762"
    if any(k in lo for k in ("_m4", "g36c", "scarl", "ak74u", "type95", "hk53")):
        return "carbine"
    if "rif_" in lo:
        return "ar_556"
    return None


def patch_anim1p(inc_text, prof, new_reload=None, baf_remap=None):
    """Upgrade stock 1P AnimationSystem1p.inc for 1:1 BF4 (Frostbite 3) weapon feel:
    - True smooth 3D raise-from-hip-to-eye ADS via animationTrigger.fadeInTime on Trigger zoom
      and removing the janky 2-frame zoomTransition snap stub.
    - Native 3D BF4 figure-8 walk, across-the-chest tactical sprint, and steady ADS walk .baf cycles
      with BF4 cycle timings (walk 0.74s, sprint 0.54s, ADS walk 0.78s) and silky fadeIn/fadeOut.
    - Full weighty native cameraSpring for mouse-look inertia, strafe weight, and Z-axis recoil kick (zero ghosting!)."""
    sp = prof["spring"]
    spring_block = [
        "animationSystem.cameraSpring.use 1",
        f"animationSystem.cameraSpring.amplitude {sp['amp']}",
        f"animationSystem.cameraSpring.zoomDamping {sp['damp']}",
        f"animationSystem.cameraSpring.stiffness {sp['stiff']}",
        f"animationSystem.cameraSpring.move {sp['move']}",
        f"animationSystem.cameraSpring.look {sp['look']}",
        f"animationSystem.cameraSpring.fire {sp['fire']}",
    ]
    remap_lo = {k.lower().replace("\\", "/"): v for k, v in (baf_remap or {}).items()}
    anim_lengths = {"deploy": prof["deployLen"], "run": 0.740, "sprint": 0.540, "zoom_run": 0.780}
    if new_reload is not None:
        anim_lengths["reload"] = new_reload

    lines = inc_text.splitlines()
    out = []
    inserted_spring = False
    cur_anim = None
    cur_bundle = None
    cur_trigger = None
    anim_len_set = False
    zf_abrupt_set = False
    zf_fadein_set = False
    bundle_fadein_set = False
    zoom_trig_fade_set = False

    def remap_line(line):
        if not remap_lo:
            return line
        parts = line.strip().split(None, 1)
        if len(parts) == 2:
            key = parts[1].strip().replace("\\", "/").lower()
            if key in remap_lo:
                return f"{parts[0]} {remap_lo[key]}"
        return line

    def flush_anim():
        nonlocal cur_anim, anim_len_set
        if cur_anim in anim_lengths and not anim_len_set:
            out.append(f"animationManager.length {anim_lengths[cur_anim]:.3f}")
        cur_anim = None
        anim_len_set = False

    def flush_bundle():
        nonlocal cur_bundle, zf_abrupt_set, zf_fadein_set, bundle_fadein_set
        if cur_bundle == "zoom_fire":
            if not zf_abrupt_set:
                out.append("animationBundle.abruptPlayback 1")
            if not zf_fadein_set:
                out.append("animationBundle.fadeInTime 0.001")
        cur_bundle = None
        zf_abrupt_set = False
        zf_fadein_set = False
        bundle_fadein_set = False

    def flush_trigger():
        nonlocal cur_trigger, zoom_trig_fade_set
        cur_trigger = None
        zoom_trig_fade_set = False

    for raw in lines:
        ln = raw.rstrip("\r\n")
        lo = ln.strip().lower()

        if lo.startswith("animationsystem.cameraspring."):
            if not inserted_spring:
                out.extend(spring_block)
                inserted_spring = True
            continue

        if lo.startswith("animationsystem.createanimation "):
            flush_anim()
            out.append(remap_line(ln))
            if "deploy.baf" in lo:
                cur_anim = "deploy"
            elif "reload.baf" in lo and "reload_start" not in lo and "reload_end" not in lo:
                cur_anim = "reload"
            elif "zoom_run.baf" in lo:
                cur_anim = "zoom_run"
            elif "sprint.baf" in lo:
                cur_anim = "sprint"
            elif "_run.baf" in lo:
                cur_anim = "run"
            continue

        if lo.startswith("animationsystem.createbundle "):
            flush_anim()
            flush_bundle()
            out.append(ln)
            cur_bundle = lo.split(None, 1)[1].strip()
            continue

        if lo.startswith("animationsystem.createtrigger "):
            flush_anim()
            flush_bundle()
            flush_trigger()
            parts = lo.split()
            cur_trigger = parts[-1] if len(parts) >= 3 else ""
            if cur_trigger == "zoom":
                out.append("animationSystem.createTrigger MessageTrigger zoom_reload")
                out.append("animationTrigger.addBundle reload")
                out.append("animationTrigger.message 2")
                out.append("")
                out.append(ln)
                out.append(f"animationTrigger.fadeInTime {prof['tozoomLen']:.2f}")
                out.append("animationTrigger.addChild zoom_reload")
                zoom_trig_fade_set = True
                continue
            out.append(ln)
            continue

        if cur_anim in anim_lengths and lo.startswith("animationmanager.length "):
            out.append(f"animationManager.length {anim_lengths[cur_anim]:.3f}")
            anim_len_set = True
            continue

        if cur_trigger == "zoom" and lo.startswith("animationtrigger.fadeintime "):
            if not zoom_trig_fade_set:
                out.append(f"animationTrigger.fadeInTime {prof['tozoomLen']:.2f}")
                zoom_trig_fade_set = True
            continue
        if cur_trigger == "root" and lo == "animationtrigger.addbundle zoomtransition":
            continue

        if cur_bundle in ("deploy", "run", "sprint", "zoom_run"):
            if lo.startswith("animationbundle.fadeouttime "):
                out.append("animationBundle.fadeOutTime 0.18")
                continue
            if lo.startswith("animationbundle.fadeintime "):
                out.append("animationBundle.fadeInTime 0.14")
                bundle_fadein_set = True
                continue
            if lo.startswith("animationbundle.addanimation "):
                if not bundle_fadein_set and cur_bundle in ("run", "sprint", "zoom_run"):
                    out.append("animationBundle.fadeInTime 0.14")
                    bundle_fadein_set = True
                out.append(remap_line(ln))
                continue
        if cur_bundle == "still" and lo.startswith("animationbundle.addanimation "):
            out.append(remap_line(ln))
            continue
        if cur_bundle == "zoom_still" and lo.startswith("animationbundle.addanimation "):
            out.append(f"animationBundle.fadeInTime {prof['tozoomLen'] * 0.85:.2f}")
            out.append(remap_line(ln))
            continue
        if cur_bundle == "zoom_fire":
            if lo.startswith("animationbundle.abruptplayback "):
                out.append("animationBundle.abruptPlayback 1")
                zf_abrupt_set = True
                continue
            if lo.startswith("animationbundle.fadeintime "):
                out.append("animationBundle.fadeInTime 0.001")
                zf_fadein_set = True
                continue
            if lo.startswith("animationbundle.addanimation "):
                if not zf_abrupt_set:
                    out.append("animationBundle.abruptPlayback 1")
                    zf_abrupt_set = True
                if not zf_fadein_set:
                    out.append("animationBundle.fadeInTime 0.001")
                    zf_fadein_set = True

        out.append(ln)

    flush_anim()
    flush_bundle()
    flush_trigger()
    if not inserted_spring:
        out = spring_block + [""] + out
    return "\r\n".join(out) + "\r\n"


def generate(objects_server_zips, objects_client_zips=(), level_name="Karkand_Nightfall"):
    # Index stock AnimationSystem1p.inc & 1P .baf files (read-only)
    cli_inc = {}
    cli_baf = {}
    blurscope_geoms = set()
    for zp in objects_client_zips:
        z = zipfile.ZipFile(zp)
        for n in z.namelist():
            lo = n.lower()
            if lo.endswith("animationsystem1p.inc"):
                cli_inc[lo] = z.read(n).decode("latin1", "ignore")
            elif lo.startswith("weapons/handheld/") and lo.endswith(".baf"):
                cli_baf[lo] = z.read(n)
            elif lo.startswith("weapons/handheld/") and lo.endswith(".bundledmesh"):
                data = z.read(n)
                if b"blurscope" in data.lower():
                    blurscope_geoms.add(lo.rsplit("/", 1)[1][:-len(".bundledmesh")])

    out = [
        "rem ======================================================================",
        "rem Karkand: Nightfall - Modern BC2 / BF3 / BF4 Gunplay, 3D Iron Sights & Movement",
        "rem ======================================================================",
        "",
        "rem ---- Weighted, responsive soldier movement (natural run speed -- NOT sped up!)",
        "Vars.Set phy-soldier-speed-factor 1.00",
        "Vars.Set phy-soldier-acceleration 0.34",
        "Vars.Set phy-soldier-deceleration 0.55",
        "Vars.Set phy-soldier-air-movement-factor 0.14",
        "Vars.Set fire-delay-after-jump 0.25",
        "Vars.Set prone-delay-after-jump 0.35",
        "Vars.Set jump-delay-after-prone 0.45",
        "Vars.Set stand-delay-from-prone 0.35",
        "Vars.Set prone-delay-from-stand 0.40",
        "Vars.Set sprint-recharge-delay-after-jump 0.25",
        "Vars.Set camera-movement-speed-on-prone 0.25",
        "Vars.Set camera-movement-speed-on-crouch 0.30",
        "Vars.Set camera-movement-speed-on-stand 0.25",
        "",
    ]

    for sol in ("us_light_soldier", "us_heavy_soldier", "mec_light_soldier", "mec_heavy_soldier"):
        out += [
            f"ObjectTemplate.activeSafe Soldier {sol}",
            "ObjectTemplate.SprintDissipationTime 60",
            "ObjectTemplate.SprintRecoverTime 4",
            "ObjectTemplate.SprintLossAtJump 0.08",
            "",
        ]

    # Balanced BF3/BF4 hit multipliers: remove BF2's 34% heavy-armor bullet sponge wall (0.66 -> 0.88)
    # while preserving stock impact effects & kevlar/flesh hit sounds verbatim!
    out += [
        "rem ---- Hit multipliers: clean BF3/BF4 TTK (subtle 12% armor edge, 2.3x headshots)",
        "MaterialManager.createCell 38 23",
        "MaterialManager.damageMod 0.88",
        "MaterialManager.setEffectTemplate 0 e_bhit_s_sold_bodyarmor",
        "MaterialManager.setSoundTemplate 0 S_Impact_Kevlar_Vest",
        "MaterialManager.createCell 38 77",
        "MaterialManager.damageMod 0.85",
        "MaterialManager.setEffectTemplate 0 e_bhit_s_sold_bodyarmor",
        "MaterialManager.setSoundTemplate 0 S_Impact_Flesh",
        "MaterialManager.createCell 38 25",
        "MaterialManager.damageMod 2.3",
        "MaterialManager.setEffectTemplate 0 e_bhit_s_sold_head",
        "MaterialManager.setSoundTemplate 0 S_Impact_Flesh",
        "MaterialManager.createCell 41 23",
        "MaterialManager.damageMod 0.85",
        "MaterialManager.setEffectTemplate 0 e_bhit_s_sold_bodyarmor",
        "MaterialManager.setSoundTemplate 0 S_Impact_Kevlar_Vest",
        "MaterialManager.createCell 41 77",
        "MaterialManager.damageMod 0.85",
        "MaterialManager.setEffectTemplate 0 e_bhit_s_sold_bodyarmor",
        "MaterialManager.setSoundTemplate 0 S_Impact_Flesh",
        "",
    ]

    seen_w, seen_p = set(), set()
    anim1p_files = {}
    tuned = 0
    for zp in objects_server_zips:
        z = zipfile.ZipFile(zp)
        for n in sorted(z.namelist()):
            if not (n.lower().startswith("weapons/handheld/") and n.lower().endswith(".tweak")):
                continue
            t = z.read(n).decode("latin1", "ignore")
            m = re.search(r"ObjectTemplate\.activeSafe GenericFireArm (\S+)", t)
            if not m:
                continue
            wname = m.group(1)
            if wname.lower() in seen_w:
                continue
            cls = classify(wname)
            if not cls:
                continue
            seen_w.add(wname.lower())
            p = PROFILES[cls]
            mp = re.search(r"ObjectTemplate\.create GenericProjectile (\S+)", t)
            proj = mp.group(1) if mp else None
            mr = re.search(r"ObjectTemplate\.ammo\.reloadTime (\S+)", t)
            stock_reload = float(mr.group(1)) if mr else None
            # Scale sluggish 3.2-6.7s magazine reloads down to snappy BF3/BF4 pacing (~2.1-4.5s),
            # leaving shell-by-shell tube shotguns (<= 1.5s per shell) untouched!
            new_reload = round(stock_reload * p["reloadScale"], 3) if (stock_reload and stock_reload > 1.5) else None

            out.append(f"rem ---- {wname} ({cls})")
            out.append(f"ObjectTemplate.activeSafe GenericFireArm {wname}")
            # M16A2 & US Assault M16+M203: add full-auto (BF3 M16A3 feel) while keeping burst & semi toggleable
            if wname.lower() in ("usrif_m16a2", "usrif_m203"):
                out += ["ObjectTemplate.fire.roundsPerMinute 800",
                        "ObjectTemplate.fire.addFireRate 2"]
            elif "rpm" in p and not (wname.lower() == "usrif_g3a3"):
                out.append(f"ObjectTemplate.fire.roundsPerMinute {p['rpm']}")
            if "heat" in p:
                out.append(f"ObjectTemplate.heatAddWhenFire {p['heat']:g}")
            if new_reload is not None:
                out.append(f"ObjectTemplate.ammo.reloadTime {new_reload:.3f}")

            # Modern ADS & movement spread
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
            ]
            # Crisp controllable vertical recoil + fast snap-back + snappy ADS
            out += [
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
            # True 3D ADS (keeps full 3D weapon model lod0 raised to your eye instead of BF2's flat 2D cutout lod1)
            # on all iron-sight & reflex-sight weapons; keep optical scopes (snipers, DMRs, F2000, L85, G36E) on lod1!
            OPTIC_SCOPES = {"sasrif_fn2000", "gbrif_sa80a2_l85", "usrif_sa80", "sasrif_g36e"}
            if cls not in ("dmr", "sniper", "sniper_50") and wname.lower() not in OPTIC_SCOPES:
                out.append("ObjectTemplate.zoom.zoomLod 0")
                out.append("ObjectTemplate.zoom.disableMuzzleWhenZoomed 0")
            if p["vel"] is not None:
                out.append(f"ObjectTemplate.velocity {p['vel']}")

            # Map-local 1P weapon handling & native 3D BF4 .baf animations under Levels/<level>/Nightfall/Anim1p/
            ma = re.search(r"ObjectTemplate\.animationSystem1P (\S+)", t)
            if ma:
                a_path = ma.group(1).replace("\\", "/")
                rel_key = a_path[len("Objects/"):].lower() if a_path.lower().startswith("objects/") else a_path.lower()
                if rel_key in cli_inc:
                    inc_raw = cli_inc[rel_key]
                    bmap = extract_bundle_bafs(inc_raw)
                    wscale = WEIGHT_SCALES.get(cls, 1.0)
                    baf_remap = {}

                    def _strip_obj(bp):
                        s = bp.replace("\\", "/")
                        return s[len("Objects/"):].lower() if s.lower().startswith("objects/") else s.lower()

                    stand_bytes = cli_baf.get(_strip_obj(bmap["still"])) if "still" in bmap else None
                    zstand_bytes = cli_baf.get(_strip_obj(bmap["zoom_still"])) if "zoom_still" in bmap else None
                    if stand_bytes:
                        if "run" in bmap:
                            rel_b = f"Nightfall/Anim1p/{wname.lower()}_bf4_walk.baf"
                            anim1p_files[rel_b] = bf4_baf.make_bf4_cycle(stand_bytes, "walk", nframes=30, weight_scale=wscale)
                            baf_remap[bmap["run"]] = f"Levels/{level_name}/{rel_b}"
                        if "sprint" in bmap:
                            rel_b = f"Nightfall/Anim1p/{wname.lower()}_bf4_sprint.baf"
                            anim1p_files[rel_b] = bf4_baf.make_bf4_cycle(stand_bytes, "sprint", nframes=30, weight_scale=wscale)
                            baf_remap[bmap["sprint"]] = f"Levels/{level_name}/{rel_b}"
                        rel_b = f"Nightfall/Anim1p/{wname.lower()}_bf4_idle.baf"
                        anim1p_files[rel_b] = bf4_baf.make_bf4_cycle(stand_bytes, "idle", nframes=48, weight_scale=wscale)
                        baf_remap[bmap["still"]] = f"Levels/{level_name}/{rel_b}"
                    if zstand_bytes and "zoom_run" in bmap:
                        rel_b = f"Nightfall/Anim1p/{wname.lower()}_bf4_zwalk.baf"
                        anim1p_files[rel_b] = bf4_baf.make_bf4_cycle(zstand_bytes, "zoom_walk", nframes=30, weight_scale=wscale)
                        baf_remap[bmap["zoom_run"]] = f"Levels/{level_name}/{rel_b}"

                    out_rel = f"Nightfall/Anim1p/{wname.lower()}_1p.inc"
                    anim1p_files[out_rel] = patch_anim1p(inc_raw, p, new_reload=new_reload, baf_remap=baf_remap)
                    out.append(f"ObjectTemplate.animationSystem1P Levels/{level_name}/{out_rel}")

            if proj and proj.lower() not in seen_p and p["dmg"] is not None:
                seen_p.add(proj.lower())
                out += [
                    f"ObjectTemplate.activeSafe GenericProjectile {proj}",
                    f"ObjectTemplate.damage {p['dmg']}",
                    f"ObjectTemplate.minDamage {p['minDmg']}",
                    f"ObjectTemplate.distToStartLoseDamage {p['d1']}",
                    f"ObjectTemplate.distToMinDamage {p['d2']}",
                ]
            out.append("")
            tuned += 1

    return "\n".join(out) + "\n", anim1p_files, tuned
