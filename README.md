# Battlefield 2: Nightfall VR & All-Maps Nightfall Mod

Realistic milsim night-combat lighting engine (**PS2Light v2**) and standalone 6-map **Nightfall Pack** for **Battlefield 2 VR (`BF2-VR.exe` + `RFX.dll` + D3D9Ex)** and flat-screen **Battlefield 2 (`BF2.exe`)**.

> **Download ready-to-play ZIPs from [Releases](https://github.com/justiceofrip/BF2-Nightfall-VR/releases/latest)** — zero stock BF2 archives or `RFX.dll` files are ever modified!

---

## Downloads (Pick One from Releases)

| Package | Size | What's Inside |
| :--- | :---: | :--- |
| **`Nightfall_6Map_VR_Pack_Complete.zip`** | ~380 MB | **Complete Pack**: All 6 Nightfall maps (with auto-placed streetlamps, fires, flares, rooftop beacons & night minimaps) + `dinput8.dll` All-Maps Nightfall engine + 1-click Day/Night toggle |
| **`Karkand_Nightfall_BF2VR_Release.zip`** | ~45.5 MB | **Flagship Map + Engine**: `Karkand: Nightfall` + `dinput8.dll` All-Maps Nightfall engine + 1-click Day/Night toggle |
| **`All_Maps_Nightfall_Mod_Only.zip`** | ~215 KB | **Engine Only**: `dinput8.dll` + `ps2light.ini` + `Toggle_Nightfall_All_Maps.bat` (turns any existing stock/custom BF2 map into Nightfall at runtime) |

---

## Features

### 1. Scalable All-Maps Nightfall Engine (`dinput8.dll` / PS2Light v2)
- **Day or Night — Your Choice**: Stock BF2 maps play in **original daytime by default**. Press **`F8`** in-game (auto-saved!) or double-click **`Toggle_Nightfall_All_Maps.bat`** to switch any stock/custom daytime map to **Nightfall** live.
- **100% Procedural 3D Night Skybox**: World-locked midnight sky gradient, starfield, crisp full moon, and moonlit silhouettes of each map's existing clouds — zero custom skyboxes per map, zero UV seams, and zero VR stereo disparity.
- **FP16 HDR Night Lighting & Soft Particles**: Real-time moonlight conversion across terrain, buildings, vehicles, soldiers, roads, foliage, water, and fog while keeping 100% of dynamic lights, muzzle flashes, fires, explosions, and tracers at full HDR.
- **Grounded Military Vehicle & Aircraft Lighting**:
  - **Land Vehicles** (Abrams, T-90, Type 98, LAV-25, BTR-90, WZ551, Humvee, Vodnik, FAAV, etc.): Ground-calibrated 80 m volumetric halogen headlights + downward crimson-red rear brake-light road wash + 3D glass headlamps/taillights.
  - **Helicopters** (AH-1Z, Havoc, Z-10, UH-60, Mi-17, Z-8): Downward tactical searchlight sweeping the battlefield below + 360° port red / starboard green aviation navigation LEDs + blinking tail strobe.
  - **Fighter Jets**: Wingtip red/green aviation nav LEDs + tail anti-collision strobe (no car headlights).
  - **Realistic Milsim Tracers**: Warm amber-gold US NATO tracers and warm incandescent crimson-red MEC tracers (zero sci-fi neon green).

### 2. Standalone 6-Map Nightfall Pack (SP / Co-op / Conquest)
All 6 maps include native moonlit lighting aligned to each map's baked shadows, midnight starfield skybox, dark `groundhemi`/`envmap`/surrounding terrain, **Nightfall-tinted HUD minimaps, spawn maps, and loading screens**, 1,200 m view distance, and auto-placed realistic milsim battlefield lighting (burning wrecks, crackling fires, sodium streetlamps, floodlights, hangar lights, aviation beacons, and parachute illumination flares):
- **Karkand: Nightfall** (`Karkand_Nightfall`)
- **Sharqi Peninsula: Nightfall** (`Sharqi_Nightfall`)
- **Road to Jalalabad: Nightfall** (`NF_Road_Jalalabad`)
- **Gulf of Oman: Nightfall** (`NF_Gulf_Oman`)
- **Clean Sweep: Nightfall** (`Clean_Sweep_Nightfall`)
- **Dragon Valley: Nightfall** (`NF_Dragon_Val`)

---

## Installation (2 Steps)
1. Extract your chosen release ZIP directly into your Battlefield 2 root folder (where `BF2.exe` / `BF2-VR.exe` live).
2. Launch **`BF2-VR.exe`** (or **`BF2.exe`**) as normal! First launch compiles patched shaders once into `Documents\Battlefield 2\mods\<mod>\cache_ps2light_v15` (your stock cache is untouched).

### Using with Total-Conversion Mods (DZB2, AIX2, etc.)
- The **6 standalone Nightfall maps** are built for **vanilla `mods/bf2`** and reference vanilla BF2 kits, soldiers, weapons, and vehicles — copying those map folders into total-conversion mods like **DZB2** will crash on template mismatches.
- To play Nightfall in **DZB2** (or any other total-conversion mod), download **`All_Maps_Nightfall_Mod_Only.zip`** instead and extract it into your BF2 root folder. Launch your mod as normal on its own maps and press **`F8`** in-game (or double-click **`Toggle_Nightfall_All_Maps.bat`**) to switch any map to Nightfall live with all mod kits, weapons, and vehicles intact. *(Note: avoid overwriting an existing custom `dinput8.dll` if a mod already ships one.)*

## Controls
- **`F8`** — Toggle **Day ↔ Nightfall** live on any daytime map *(saved automatically to `ps2light.ini`)*
- **`Toggle_Nightfall_All_Maps.bat`** — Double-click in your BF2 root folder to toggle All-Maps Nightfall ON/OFF anytime
- **`L`** — Unified **Lights** toggle *(leaves **`F`** 100% free for BF2 weapon/fire-mode switching)*:
  - **On foot (1P)**: Toggles your underbarrel tactical rifle flashlight
  - **Vehicle gunner (1P)**: Toggles a forward-pointing turret searchlight past the gun shield
  - **Driver / Pilot**: Toggles your vehicle's headlights / helicopter searchlight

## Uninstall
Delete `dinput8.dll`, `ps2light.ini`, `Toggle_Nightfall_All_Maps.bat`, and any Nightfall folders in `mods\bf2\Levels\`. Zero stock BF2 files were modified.

---

## Building from Source
- **C++ / HLSL Lighting Engine (`dinput8.dll`)**: Run `ps2light\build.cmd` (requires MSVC x86 Build Tools + Windows SDK `fxc.exe`).
- **Nightfall Map Pack Builder**:
  ```bash
  python nightfall/tools/build_nightfall.py --game "G:\Battlefield 2"
  python nightfall/tools/build_nightfall_pack.py --game "G:\Battlefield 2"
  ```
