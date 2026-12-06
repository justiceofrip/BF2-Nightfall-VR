====================================================================
  BATTLEFIELD 2: NIGHTFALL PACK + ALL-MAPS NIGHTFALL MOD
  For BF2 VR (BF2-VR.exe + RFX.dll) & Flat BF2 (BF2.exe)
  Powered by PS2Light v2 (FP16 HDR + Procedural Night Engine)
====================================================================

WHAT'S INCLUDED
---------------
1. 6 Full Nightfall Maps (mods/bf2/Levels/)
   Each standalone map includes native moonlit lighting, custom midnight
   starfield skybox, auto-placed streetlamps, floodlights, rooftop red
   aviation beacons, burning wrecks/dumpsters/barrels, parachute
   illumination flares, 3D weapon taclight (L), 3D vehicle headlamps &
   red rear brake-light glow, 1,200 m view distance, and Nightfall-
   tinted HUD minimaps, spawn maps, and loading screens (SP / Co-op / CQ):
     - Karkand: Nightfall           (Karkand_Nightfall)
     - Sharqi Peninsula: Nightfall  (Sharqi_Nightfall)
     - Road to Jalalabad: Nightfall (NF_Road_Jalalabad)
     - Gulf of Oman: Nightfall      (NF_Gulf_Oman)
     - Clean Sweep: Nightfall       (Clean_Sweep_Nightfall)
     - Dragon Valley: Nightfall     (NF_Dragon_Val)

2. Scalable All-Maps Nightfall Engine (dinput8.dll + ps2light.ini)
   - Automatically converts EVERY remaining stock/Booster/custom BF2 map
     to Nightfall at runtime — no custom skyboxes per map required!
   - 100% procedural 3D world-locked night skybox (midnight navy gradient,
     starfield, crisp full moon, dark moonlit clouds) — zero UV seams
     and zero VR stereo eye mismatch.
   - Real-time moonlight conversion across terrain, buildings, roads,
     vehicles, soldiers, foliage, water, and fog while keeping 100% of
     dynamic lights, muzzle flashes, explosions, tracers, and headlights
     at full PlanetSide 2 FP16 HDR brightness.
   - Universal 80m volumetric vehicle headlights + rear crimson brake-light
     road glow on all land vehicles, plus downward tactical searchlights &
     red/green aviation navigation LEDs on helicopters (and nav LEDs on jets).
   - Native BF2 VR (BF2-VR.exe + RFX.dll + D3D9Ex) & flat BF2.exe
     compatible. Zero stock BF2 files or RFX.dll files are modified.


INSTALLATION (2 STEPS)
----------------------
1. Extract this ZIP directly into your Battlefield 2 root folder
   (the folder containing BF2.exe and/or BF2-VR.exe):
     - dinput8.dll                   -> <BF2 Root>\dinput8.dll
     - ps2light.ini                  -> <BF2 Root>\ps2light.ini
     - Toggle_Nightfall_All_Maps.bat -> <BF2 Root>\Toggle_Nightfall_All_Maps.bat
     - mods\bf2\Levels\...           -> standalone Nightfall map folders

2. Launch BF2-VR.exe (or BF2.exe) as normal!
   - First launch compiles shaders once into a separate cache folder
     (Documents\Battlefield 2\mods\bf2\cache_ps2light_v15) — your stock
     shader cache is untouched.
   - Stock BF2 maps play in original DAYTIME by default; pick any of the
     6 ": Nightfall" maps for full Nightfall combat, OR tap F8 in-game on
     ANY daytime map to switch it to Nightfall live!


SWITCHING DAY <-> NIGHTFALL (2 EASY WAYS)
-----------------------------------------
  1. In-Game Hotkey: Press F8 at any time on any daytime map to flip
     Day <-> Nightfall live (your choice is saved automatically!).
  2. One-Click Toggle: Double-click Toggle_Nightfall_All_Maps.bat in
     your Battlefield 2 folder before or during play.

CONTROLS (LIVE IN-GAME)
-----------------------
  F8   Toggle Day <-> Nightfall live on any stock/custom daytime map (saved!)
  L    Toggle lights ON / OFF (unified key — leaves F free for weapons!):
         On foot           -> toggles your underbarrel rifle flashlight
         Vehicle gunner 1P -> toggles a forward-pointing turret searchlight
         Driver / Pilot    -> toggles your vehicle headlights / chopper light


CONFIGURATION (ps2light.ini — LIVE HOT-RELOAD)
----------------------------------------------
Edit ps2light.ini in your BF2 root folder (updates live within 0.5 s):
  globalNight=0         0 = Native (default: day maps stay day, Nightfall
                            maps stay night; press F8 live to toggle!)
                        2 = Auto (automatically converts all day maps to night)
                        1 = Force Nightfall on all maps
  nightBrightness=1.0   Moonlight brightness (0.5 darker .. 1.5 brighter)
  bloomStrength=0.10    HDR bloom strength
  caScale=2.5           Subtle bloom chromatic aberration
  exposure=1.55         HDR exposure


UNINSTALL
---------
Delete dinput8.dll, ps2light.ini, and any Nightfall folders inside
mods\bf2\Levels\. (Optional: delete cache_ps2light_v15 in Documents.)
No stock Battlefield 2 files were ever modified.
