"""Effect textures: soft glow sprite, moon halo flare, light-pillar streak, flame core.

Sizes are 4x what they need to be on screen: BF2's Low/Medium texture quality drops the top one or two
mip levels of every texture, and a 128 px glow loaded as 32x32 gets bilinear-magnified over a large
sprite into visible facets and box edges. Every profile also fades to exactly zero with zero slope
(edge_window), so nothing is cut off at the sprite's edge even with PS2Light's glow gain on top."""
import sys
import numpy as np
from ddsio import write_dds


def radial(n=128):
    y, x = np.mgrid[0:n, 0:n]
    c = (n - 1) / 2.0
    return np.hypot(x - c, y - c) / c  # 0 at centre, 1 at edge midpoints


def edge_window(r, start=0.28, end=0.64):
    """1 inside `start`, smooth (C1) fall to exactly 0 at `end` and beyond.
    BF2's Particles.fx zooms UVs by uvScale = 1/sqrt(2) (~0.7071) so rotating billboards never
    sample outside [0,1]; the visible quad edge sits at r = 0.7071, NOT r = 1.0! Reaching exact
    zero by r = 0.64 keeps a pure-black safety margin inside the quad edge so bloom/glowGain
    can never expose a square boundary."""
    t = np.clip((r - start) / (end - start), 0, 1)
    return 1.0 - t * t * (3 - 2 * t)


def for_additive(rgba):
    """Make a texture safe for both additive blend modes BF2 uses.
    SrcAlpha*One (particles): out = a' * rgb' = a * colour  (same as straight alpha)
    One*One (sun/moon flare, ignores alpha): out = rgb' = sqrt(a) * colour, still black at the edges."""
    a = np.sqrt(np.clip(rgba[..., 3], 0, 1))
    return np.dstack([rgba[..., :3] * a[..., None], a])


def premultiplied(rgba):
    a = np.clip(rgba[..., 3], 0, 1)
    return np.dstack([rgba[..., :3] * a[..., None], a])


def glow(n=512):
    r = radial(n)
    # Radii scaled for BF2's uvScale = 1/sqrt(2) (~0.7071 visible quad edge)
    core = np.exp(-(r / 0.08) ** 2)
    mid = np.exp(-(r / 0.22) ** 2) * 0.55
    halo = np.exp(-(r / 0.38) ** 2) * 0.20
    a = np.clip(core + mid + halo, 0, 1) * edge_window(r, 0.28, 0.64)
    rgb = np.ones((n, n, 3))
    return for_additive(np.dstack([rgb, a]))


def moon_halo(n=256):
    # Skydome flare does not apply Particles.fx's 1/sqrt(2) uvScale
    r = radial(n)
    a = np.exp(-(r / 0.10) ** 2) * 0.35 + np.exp(-(r / 0.40) ** 2) * 0.12
    a *= edge_window(r, 0.5, 0.98)
    rgb = np.dstack([np.full((n, n), 0.80), np.full((n, n), 0.86), np.ones((n, n))])
    return premultiplied(np.dstack([rgb, np.clip(a, 0, 1)]))


def streak(w=128, h=1024):
    y, x = np.mgrid[0:h, 0:w]
    xr = np.abs(x - (w - 1) / 2) / ((w - 1) / 2)
    yr = np.abs(y - (h - 1) / 2) / ((h - 1) / 2)
    a = np.exp(-(xr / 0.24) ** 2) * edge_window(xr, 0.30, 0.64) * edge_window(yr, 0.20, 0.64)
    return for_additive(np.dstack([np.ones((h, w, 3)), np.clip(a, 0, 1)]))


def flame(n=256):
    # warm flickery blob used for burning-barrel cores
    r = radial(n)
    a = np.exp(-(r / 0.25) ** 2)
    rgb = np.dstack([np.ones((n, n)), 0.55 + 0.45 * np.exp(-(r / 0.15) ** 2), 0.2 + 0.6 * np.exp(-(r / 0.09) ** 2)])
    return for_additive(np.dstack([rgb, a * edge_window(r, 0.30, 0.64)]))


def head_lens(n=128):
    """Crisp flat automotive headlight glass lens (warm halogen white, circular bezel edge).
    Fits strictly inside r < 0.64 so FXCommon.fx uvScale (1/sqrt(2) = 0.7071) shows ZERO square edges."""
    r = radial(n)
    disk = 1.0 - np.clip((r - 0.44) / 0.18, 0.0, 1.0)
    disk = disk * disk * (3.0 - 2.0 * disk)
    # Subtle glass reflector brightness (hot center filament + bright lens face)
    bright = (0.72 + 0.28 * np.exp(-(r / 0.26) ** 2)) * disk
    rgb = np.dstack([np.full((n, n), 1.0), np.full((n, n), 0.95), np.full((n, n), 0.84)])
    return np.dstack([rgb * bright[..., None], np.clip(bright, 0.0, 1.0)])


def tail_lens(w=128, h=128):
    """Crisp flat automotive red brake-light / tail-lamp lens (wide rounded rectangle inside square NSAP).
    Fits strictly inside |nx| < 0.60, |ny| < 0.28 so FXCommon.fx uvScale (0.7071) shows ZERO square edges."""
    y, x = np.mgrid[0:h, 0:w]
    nx = np.abs((x - (w - 1) * 0.5) / ((w - 1) * 0.5))
    ny = np.abs((y - (h - 1) * 0.5) / ((h - 1) * 0.5))
    d = np.hypot(np.maximum(nx - 0.34, 0.0) / 0.24, np.maximum(ny - 0.10, 0.0) / 0.16)
    mask = 1.0 - np.clip((d - 0.55) / 0.40, 0.0, 1.0)
    mask = mask * mask * (3.0 - 2.0 * mask)
    core = np.exp(-((nx / 0.38) ** 2 + (ny / 0.18) ** 2))
    r = np.full((h, w), 1.0) * mask
    g = (0.08 + 0.18 * core) * mask
    b = (0.02 + 0.05 * core) * mask
    a = np.clip((0.85 + 0.15 * core) * mask, 0.0, 1.0)
    return np.dstack([r, g, b, a])


def canopy_panel(w=128, h=128):
    """Square industrial recessed ceiling light lens (matches gas_station 0.51m x 0.51m housings).
    Fits strictly inside |nx|, |ny| < 0.60 so FXCommon.fx uvScale (0.7071) shows ZERO square outer edges."""
    y, x = np.mgrid[0:h, 0:w]
    nx = np.abs((x - (w - 1) * 0.5) / ((w - 1) * 0.5))
    ny = np.abs((y - (h - 1) * 0.5) / ((h - 1) * 0.5))
    ex = 1.0 - np.clip((nx - 0.44) / 0.14, 0.0, 1.0)
    ey = 1.0 - np.clip((ny - 0.44) / 0.14, 0.0, 1.0)
    panel = (ex * ex * (3.0 - 2.0 * ex)) * (ey * ey * (3.0 - 2.0 * ey))
    core = 0.74 + 0.26 * np.exp(-(nx * nx + ny * ny) / 0.30)
    bright = np.clip(panel * core * 0.92, 0.0, 1.0)
    rgb = np.dstack([np.full((h, w), 0.90), np.full((h, w), 0.96), np.full((h, w), 1.00)])
    return np.dstack([rgb * bright[..., None], bright])


def veh_lamps(w=512, h=256):
    """Dual 3D automotive glass lamp atlas for sculpted vehicle BundledMesh lamp shells:
    - Left half  (u in [0.0, 0.5]): circular fluted halogen headlamp reflector lens (warm white-gold)
    - Right half (u in [0.5, 1.0]): superellipse faceted ruby-red brake/tail-lamp prism lens"""
    half = w // 2
    y, x = np.mgrid[0:h, 0:half]
    nx = (x - (half - 1) * 0.5) / ((half - 1) * 0.5)   # -1..1
    ny = (y - (h - 1) * 0.5) / ((h - 1) * 0.5)         # -1..1

    # ---- Left half: circular halogen headlamp glass with vertical lens fluting + hot filament bulb
    r = np.hypot(nx, ny)
    bezel = 1.0 - np.clip((r - 0.74) / 0.22, 0.0, 1.0)
    bezel = bezel * bezel * (3.0 - 2.0 * bezel)
    flute = 0.88 + 0.12 * np.cos(nx * np.pi * 11.0)
    bulb = 0.62 + 0.38 * np.exp(-(r / 0.38) ** 2)
    h_lum = np.clip(bulb * flute * bezel, 0.0, 1.0)
    h_r = h_lum * 1.00
    h_g = h_lum * (0.93 + 0.05 * np.exp(-(r / 0.30) ** 2))
    h_b = h_lum * (0.80 + 0.14 * np.exp(-(r / 0.24) ** 2))
    head = np.dstack([h_r, h_g, h_b, bezel])

    # ---- Right half: superellipse ruby-red brake-light prism glass with horizontal diffuser ribs
    se = (np.abs(nx) ** 3.2 + np.abs(ny) ** 3.2) ** (1.0 / 3.2)
    t_bezel = 1.0 - np.clip((se - 0.72) / 0.24, 0.0, 1.0)
    t_bezel = t_bezel * t_bezel * (3.0 - 2.0 * t_bezel)
    ribs = 0.86 + 0.14 * np.cos(ny * np.pi * 9.0)
    t_core = 0.65 + 0.35 * np.exp(-((nx / 0.48) ** 2 + (ny / 0.42) ** 2))
    t_lum = np.clip(t_core * ribs * t_bezel, 0.0, 1.0)
    t_r = t_lum * 1.00
    t_g = t_lum * (0.09 + 0.16 * np.exp(-(se / 0.42) ** 2))
    t_b = t_lum * (0.02 + 0.04 * np.exp(-(se / 0.35) ** 2))
    tail = np.dstack([t_r, t_g, t_b, t_bezel])

    return np.concatenate([head, tail], axis=1)


def taclight(size=128):
    """256x128 opaque gunmetal + machined knurling + chrome reflector lens texture for nf_taclight."""
    w, h = size * 2, size
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u = xx / float(w)
    v = yy / float(h)
    r = np.full((h, w), 0.14, dtype=np.float32)
    g = np.full((h, w), 0.15, dtype=np.float32)
    b = np.full((h, w), 0.17, dtype=np.float32)
    a = np.full((h, w), 0.35, dtype=np.float32)  # ColormapGloss alpha = specular glossiness

    # Left half: anodized gunmetal tube + knurled grip ridges + machined bezel rings
    knurl = 0.03 * np.sin(u * 190.0) * np.sin(v * 140.0)
    mask_knurl = (u > 0.12) & (u < 0.27)
    r[mask_knurl] += knurl[mask_knurl]
    g[mask_knurl] += knurl[mask_knurl]
    b[mask_knurl] += knurl[mask_knurl]
    # Bezel accent ring at u ~ 0.34..0.44
    bezel = (u >= 0.33) & (u <= 0.45)
    r[bezel] = 0.22; g[bezel] = 0.23; b[bezel] = 0.25; a[bezel] = 0.65

    # Right half (centered at u=0.75, v=0.50): metallic reflector dish + glass Cree LED lens
    dx = (u - 0.75) / 0.22
    dy = (v - 0.50) / 0.44
    rad = np.sqrt(dx * dx + dy * dy)
    lens = (u >= 0.50)
    refl = np.clip(1.0 - rad * 0.45, 0.25, 0.92)
    led = np.exp(-(rad / 0.24) ** 2)
    r[lens] = np.clip(refl[lens] * 0.68 + led[lens] * 0.32, 0.0, 1.0)
    g[lens] = np.clip(refl[lens] * 0.74 + led[lens] * 0.26, 0.0, 1.0)
    b[lens] = np.clip(refl[lens] * 0.80 + led[lens] * 0.15, 0.0, 1.0)
    a[lens] = 0.95
    return np.dstack([r, g, b, a])


def ps2_tracer(core_col, body_col, tail_col, w=128, h=32):
    """1:1 PlanetSide 2 beam_mask_tracer bullet streak texture (u=0 leading white-hot head -> u=1 tapered tail,
    v=0.5 razor-sharp glowing centerline with crisp Gaussian core and zero smoky/blurry fire blotches)."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u = xx / float(w - 1)                # 0 = leading bullet tip, 1 = rear tail end
    v = (yy / float(h - 1)) * 2.0 - 1.0  # -1..+1 across blade width

    # Razor-sharp radial core + thin crisp aura (PS2 beam_mask_tracer profile)
    radial_core = np.exp(-(v / 0.24) ** 2)
    radial_aura = np.exp(-(v / 0.58) ** 2) * 0.42
    radial = np.clip(radial_core + radial_aura, 0.0, 1.0)

    # Smooth nose ramp (u in [0..0.05]) + long exponential-linear tail fade (u in [0.05..1.0])
    nose = np.clip(u / 0.045, 0.0, 1.0)
    tail_fade = np.power(np.clip(1.0 - u, 0.0, 1.0), 1.45)
    alpha = np.clip(radial * nose * tail_fade, 0.0, 1.0)

    # Color transition: incandescent white-hot leading tip -> saturated body -> deep faction tail
    hot_w = np.clip(np.exp(-((u - 0.06) / 0.14) ** 2) * radial_core, 0.0, 1.0)
    tail_t = np.clip((u - 0.12) / 0.88, 0.0, 1.0)
    col = np.zeros((h, w, 3), dtype=np.float32)
    for ch in range(3):
        base = body_col[ch] * (1.0 - tail_t) + tail_col[ch] * tail_t
        col[..., ch] = np.clip(base * (1.0 - hot_w) + core_col[ch] * hot_w, 0.0, 1.0)
    return np.dstack([col, alpha])


if __name__ == "__main__":
    out = sys.argv[1]
    write_dds(out + "/nf_glow.dds", glow(), mips=True)
    write_dds(out + "/nf_moonhalo.dds", moon_halo(), mips=True)
    write_dds(out + "/nf_streak.dds", streak(), mips=True)
    write_dds(out + "/nf_flame.dds", flame(), mips=True)
    print("textures written")
