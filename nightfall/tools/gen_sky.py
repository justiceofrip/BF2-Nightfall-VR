"""Procedural night skydome for Karkand: Nightfall.

Refractor 2 skydome mapping (calibrated against 5 stock maps):
    u = (168 - azimuth + domeRotation) / 360      azimuth measured from +Z toward +X
    v = 1 - elevation / 90                          v=0 zenith, v=1 horizon
We ship with domeRotation 0.
"""
import math
import sys
import numpy as np
from PIL import Image

sys.path.insert(0, __file__.rsplit("\\", 1)[0].rsplit("/", 1)[0])
from ddsio import write_dds

W, H = 4096, 1024
rng = np.random.default_rng(20261202)

# ----------------------------------------------------------------- geometry
def dir_from(az, el):
    az, el = np.radians(az), np.radians(el)
    return np.stack([np.cos(el) * np.sin(az), np.sin(el), np.cos(el) * np.cos(az)], -1)

def to_uv(az, el):
    return ((168.0 - az) % 360.0) / 360.0, 1.0 - el / 90.0

u = (np.arange(W) + 0.5) / W
v = (np.arange(H) + 0.5) / H
AZ = (168.0 - u[None, :] * 360.0) % 360.0
EL = 90.0 * (1.0 - v[:, None])
AZ = np.broadcast_to(AZ, (H, W))
EL = np.broadcast_to(EL, (H, W))
D = dir_from(AZ, EL)  # H x W x 3

def smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)

# ----------------------------------------------------------------- 3D value noise (seamless on the sphere)
_perm = rng.random((64, 64, 64)).astype(np.float32)

def vnoise(p):
    p = p.astype(np.float32)
    i = np.floor(p).astype(np.int64)
    f = p - i
    f = f * f * (3 - 2 * f)
    out = 0
    for dx in (0, 1):
        for dy in (0, 1):
            for dz in (0, 1):
                w = (f[..., 0] if dx else 1 - f[..., 0]) * (f[..., 1] if dy else 1 - f[..., 1]) * (f[..., 2] if dz else 1 - f[..., 2])
                out = out + w * _perm[(i[..., 0] + dx) % 64, (i[..., 1] + dy) % 64, (i[..., 2] + dz) % 64]
    return out

def fbm(p, octaves=5, lac=2.03, gain=0.5):
    s, a, norm = 0, 1.0, 0
    for o in range(octaves):
        s = s + a * vnoise(p * (lac ** o) + o * 7.31)
        norm += a
        a *= gain
    return s / norm

# ----------------------------------------------------------------- base gradient
def lerp3(a, b, t):
    return a + (b - a) * t[..., None]

horizon = np.array([0.120, 0.135, 0.200])   # matches fog colour
low     = np.array([0.060, 0.062, 0.125])
mid     = np.array([0.028, 0.030, 0.072])
zenith  = np.array([0.010, 0.012, 0.032])
e = EL
col = lerp3(horizon, low, smooth(0, 9, e))
col = lerp3(col, mid, smooth(7, 32, e))
col = lerp3(col, zenith, smooth(28, 85, e))

# atmospheric horizon haze
col += np.array([0.030, 0.036, 0.050]) * np.exp(-np.maximum(e, 0) / 3.0)[..., None]

# warm firelight glow over the burning city (north, MEC side) + faint distant glow south-east
def az_falloff(center, width):
    d = np.abs(((AZ - center + 180) % 360) - 180)
    return np.exp(-(d / width) ** 2)

fire = az_falloff(5, 38) * np.exp(-np.maximum(e, 0) / 5.5)
col += np.array([0.150, 0.060, 0.018]) * fire[..., None]
col += np.array([0.070, 0.030, 0.010]) * (az_falloff(140, 20) * np.exp(-np.maximum(e, 0) / 3.5))[..., None]

# ----------------------------------------------------------------- nebula / galactic band
pole = np.array([0.35, 0.55, -0.76]); pole /= np.linalg.norm(pole)
bandlat = np.degrees(np.arcsin(np.clip((D * pole).sum(-1), -1, 1)))
n1 = fbm(D * 3.0 + 11.0, 6)
n2 = fbm(D * 6.5 + 3.0, 5)
n3 = fbm(D * 14.0 - 5.0, 4)
band = np.exp(-(bandlat / (13.0 + 8.0 * (n1 - 0.5))) ** 2)
clouds = smooth(0.38, 0.78, n1 * 0.6 + n2 * 0.4) * band
dust = smooth(0.48, 0.70, n3 * 0.5 + n2 * 0.5) * np.exp(-(bandlat / 4.5) ** 2)
mixc = smooth(0.35, 0.65, fbm(D * 2.2 + 40.0, 4))
violet = np.array([0.075, 0.068, 0.095])  # milky way: neutral, faintly warm core
teal = np.array([0.050, 0.062, 0.090])
neb = lerp3(violet, teal, mixc) * (clouds * (1 - 0.75 * dust))[..., None]
neb *= smooth(4, 25, e)[..., None]          # extinction near horizon
col += neb * 0.85
glowcore = np.exp(-(bandlat / 3.0) ** 2) * smooth(0.45, 0.8, n2) * smooth(6, 30, e)
col += np.array([0.070, 0.060, 0.055]) * (glowcore * (1 - dust))[..., None]

# ----------------------------------------------------------------- stars
img = col.copy()
deg_per_px_u = 360.0 / W
deg_per_px_v = 90.0 / H

def splat(az, el, rgb, sigma_deg):
    cu, cv = to_uv(az, el)
    px, py = cu * W, cv * H
    sx = max(sigma_deg / (deg_per_px_u * max(math.cos(math.radians(el)), 0.05)), 0.45)
    sy = max(sigma_deg / deg_per_px_v, 0.45)
    rx, ry = int(math.ceil(sx * 3.5)) + 1, int(math.ceil(sy * 3.5)) + 1
    ys = np.arange(int(py) - ry, int(py) + ry + 1)
    xs = np.arange(int(px) - rx, int(px) + rx + 1)
    ys = ys[(ys >= 0) & (ys < H)]
    if len(ys) == 0:
        return
    gx = np.exp(-0.5 * (((xs + 0.5) - px) / sx) ** 2)
    gy = np.exp(-0.5 * (((ys + 0.5) - py) / sy) ** 2)
    g = gy[:, None] * gx[None, :]
    g /= g.max()
    img[ys[:, None], xs[None, :] % W] += g[..., None] * rgb

NSTAR = 22000
zz = rng.uniform(-0.05, 1.0, NSTAR)
az_s = rng.uniform(0, 360, NSTAR)
el_s = np.degrees(np.arcsin(zz))
ds = dir_from(az_s, el_s)
lat_s = np.degrees(np.arcsin(ds @ pole))
keep = rng.random(NSTAR) < (0.45 + 0.55 * np.exp(-(lat_s / 14.0) ** 2))
temps = [np.array([0.75, 0.85, 1.00]), np.array([0.95, 0.97, 1.00]), np.array([1.00, 0.93, 0.80]),
         np.array([1.00, 0.75, 0.55]), np.array([0.70, 0.80, 1.00])]
tprob = [0.25, 0.40, 0.20, 0.07, 0.08]
from PIL import ImageFilter

sel = keep & (el_s > 0.5)
az_k, el_k = az_s[sel], el_s[sel]
mag = np.minimum(rng.pareto(2.2, sel.sum()) * 0.05 + 0.02, 1.6)
ext = smooth(0.5, 14.0, el_k)
cols = np.array(temps)[rng.choice(5, size=sel.sum(), p=tprob)]
energy = cols * (mag * ext)[:, None]
uu, vv = to_uv(az_k, el_k)
px, py = uu * W - 0.5, vv * H - 0.5
x0, y0 = np.floor(px).astype(int), np.floor(py).astype(int)
fx, fy = px - x0, py - y0
star = np.zeros((H, W, 3))
halo = np.zeros((H, W, 3))
for dx, dy, wgt in ((0, 0, (1 - fx) * (1 - fy)), (1, 0, fx * (1 - fy)), (0, 1, (1 - fx) * fy), (1, 1, fx * fy)):
    yy = np.clip(y0 + dy, 0, H - 1)
    np.add.at(star, (yy, (x0 + dx) % W), energy * wgt[:, None])
bright = mag > 0.6
np.add.at(halo, (np.clip(y0[bright], 0, H - 1), x0[bright] % W), energy[bright] * 0.9)

def blur(a, r):
    k = np.exp(-0.5 * (np.arange(-int(3 * r) - 1, int(3 * r) + 2) / r) ** 2)
    k /= k.sum()
    pad = len(k) // 2
    b = np.concatenate([a[:, -pad:], a, a[:, :pad]], 1)          # wrap horizontally (360 degrees)
    b = sum(k[i] * b[:, i:i + a.shape[1]] for i in range(len(k)))
    b = np.concatenate([np.repeat(b[:1], pad, 0), b, np.repeat(b[-1:], pad, 0)], 0)
    return sum(k[i] * b[i:i + a.shape[0]] for i in range(len(k)))

# a star of peak `mag` should keep that peak after the blur: compensate for the kernel's energy spread
img += blur(star, 0.7) * (2 * math.pi * 0.7 ** 2)
img += blur(halo, 4.0) * 3.0

# ----------------------------------------------------------------- celestial bodies
STAR_LIGHT = np.array([0.55, -0.72, -0.42])  # local light dir for planets (lit from below-right: sun under horizon)
STAR_LIGHT /= np.linalg.norm(STAR_LIGHT)

def body(az0, el0, radius, shade_fn, haze=1.0):
    """Draw a sphere covering `radius` degrees around (az0, el0)."""
    c = dir_from(np.array(az0), np.array(el0))
    up = np.array([0.0, 1.0, 0.0])
    e1 = np.cross(up, c); e1 /= np.linalg.norm(e1)
    e2 = np.cross(c, e1)
    # bounding box in texture
    cu, cv = to_uv(az0, el0)
    span_u = (radius * 1.3) / (360.0 * max(math.cos(math.radians(el0 + radius)), 0.05))
    span_v = (radius * 1.3) / 90.0
    x0, x1 = int((cu - span_u) * W) - 2, int((cu + span_u) * W) + 3
    y0, y1 = max(int((cv - span_v) * H) - 2, 0), min(int((cv + span_v) * H) + 3, H)
    xs = np.arange(x0, x1) % W
    sub = D[y0:y1][:, xs]
    x = (sub * e1).sum(-1); y = (sub * e2).sum(-1); z = (sub * c).sum(-1)
    theta = np.degrees(np.arccos(np.clip(z, -1, 1)))
    r = theta / radius
    phi = np.arctan2(y, x)
    px, py = r * np.cos(phi), r * np.sin(phi)
    inside = np.clip(1 - px * px - py * py, 0, 1)
    nz = np.sqrt(inside)
    n = np.stack([px, py, nz], -1)
    # anti-aliased edge (~0.6 px)
    edge_px = radius / (deg_per_px_v * 0.8)
    alpha = np.clip((1 - r) * edge_px, 0, 1)
    rgb, glow = shade_fn(n, px, py, r)
    elv = EL[y0:y1][:, xs]
    ext = (0.35 + 0.65 * smooth(0, 22, elv))[..., None] * haze
    rgb = rgb * ext
    region = img[y0:y1][:, xs]
    region = region * (1 - alpha[..., None]) + rgb * alpha[..., None]
    region += glow * ext
    img[y0:y1, xs] = region

def gas_giant(n, px, py, r):
    tilt = math.radians(-17)
    lat = (py * math.cos(tilt) - px * math.sin(tilt))
    lon = (px * math.cos(tilt) + py * math.sin(tilt))
    lat_s = lat / np.maximum(np.sqrt(np.clip(1 - lon * lon, 1e-4, 1)), 1e-3)
    warp = fbm(np.stack([lon * 2.0, lat * 9.0, np.full_like(lat, 3.3)], -1), 4) - 0.5
    b = lat_s * 7.5 + warp * 1.6
    bands = 0.5 + 0.5 * np.sin(b * 2.6) * 0.6 + 0.25 * np.sin(b * 6.1 + 1.3)
    fine = fbm(np.stack([lon * 9.0, lat * 40.0, np.full_like(lat, 8.0)], -1), 3)
    pale = np.array([0.78, 0.74, 0.90]); dark = np.array([0.24, 0.22, 0.48]); teal_ = np.array([0.30, 0.55, 0.70])
    t = np.clip(bands * 0.8 + (fine - 0.5) * 0.5, 0, 1)
    base = dark + (pale - dark) * t[..., None]
    tealmix = smooth(0.55, 0.9, np.sin(b * 1.1 + 0.4) * 0.5 + 0.5)
    base = base + (teal_ - base) * (0.45 * tealmix)[..., None]
    # storm
    sd = ((lon - 0.25) / 0.13) ** 2 + ((lat + 0.32) / 0.06) ** 2
    base = base * (1 - 0.45 * np.exp(-sd))[..., None] + np.array([0.85, 0.55, 0.60]) * (0.35 * np.exp(-sd))[..., None]
    ndl = (n * STAR_LIGHT).sum(-1)
    lit = smooth(-0.08, 0.55, ndl)
    ambient = 0.055 + 0.03 * n[..., 2]
    rgb = base * (lit * 0.95 + ambient)[..., None]
    # atmosphere rim on lit limb
    rim = (1 - n[..., 2]) ** 3 * smooth(-0.3, 0.6, ndl)
    rgb = rgb + np.array([0.35, 0.50, 0.85]) * (rim * 0.55)[..., None]
    # outer glow halo (outside the disk)
    halo = np.exp(-np.maximum(r - 1, 0) / 0.05) * (r > 1) * smooth(-0.5, 0.6, (px * STAR_LIGHT[0] + py * STAR_LIGHT[1]) / np.maximum(r, 1e-3))
    glow = np.array([0.10, 0.16, 0.30]) * halo[..., None]
    return rgb, glow

def ice_moon(n, px, py, r):
    cr = fbm(np.stack([px * 6, py * 6, n[..., 2] * 6 + 20], -1), 5)
    base = np.array([0.80, 0.90, 0.98]) * (0.75 + 0.35 * cr)[..., None]
    ndl = (n * STAR_LIGHT).sum(-1)
    rgb = base * (smooth(-0.05, 0.4, ndl) * 1.0 + 0.03)[..., None]
    return rgb, np.zeros_like(rgb)

def red_world(n, px, py, r):
    cr = fbm(np.stack([px * 4, py * 4, n[..., 2] * 4 + 50], -1), 4)
    base = np.array([0.85, 0.45, 0.30]) * (0.7 + 0.5 * cr)[..., None]
    ndl = (n * np.array([0.1, -0.3, 0.95])).sum(-1)
    return base * (smooth(-0.1, 0.5, ndl) * 0.9 + 0.04)[..., None], np.zeros_like(base)

MOON_AZ, MOON_EL = math.degrees(math.atan2(0.260104, 0.540216)), math.degrees(math.asin(0.80032))

def moon(n, px, py, r):
    m = fbm(np.stack([px * 3.0, py * 3.0, n[..., 2] * 3 + 90], -1), 5)
    cr = fbm(np.stack([px * 11.0, py * 11.0, n[..., 2] * 11 + 9], -1), 3)
    base = np.array([0.93, 0.95, 1.00]) * (0.78 + 0.22 * smooth(0.35, 0.65, m) + 0.12 * (cr - 0.5))[..., None]
    L = np.array([-0.35, 0.15, 0.92]); L /= np.linalg.norm(L)
    ndl = (n * L).sum(-1)
    rgb = base * (smooth(-0.15, 0.25, ndl) * 1.15 + 0.02)[..., None]
    halo = np.exp(-np.maximum(r - 1, 0) / 0.35) * (r > 1)
    return rgb, np.array([0.20, 0.24, 0.32]) * halo[..., None]

# moon halo on the sky (wide)
md = dir_from(np.array(MOON_AZ), np.array(MOON_EL))
ang = np.degrees(np.arccos(np.clip((D * md).sum(-1), -1, 1)))
img += np.array([0.050, 0.060, 0.090]) * np.exp(-ang / 9.0)[..., None]
img += np.array([0.020, 0.024, 0.040]) * np.exp(-ang / 30.0)[..., None]

# (sci-fi bodies removed: realistic Earth night)
body(MOON_AZ, MOON_EL, 1.1, moon)

# low dark cloud banks hugging the horizon, under-lit by the city fires
cl = fbm(np.stack([D[..., 0] * 5, D[..., 1] * 30, D[..., 2] * 5], -1) + 70, 5)
cmask = smooth(0.52, 0.72, cl) * np.exp(-np.maximum(e - 2, 0) / 4.0) * smooth(-1, 1.5, e)
underlit = np.array([0.07, 0.065, 0.085]) + np.array([0.20, 0.08, 0.02]) * fire[..., None] * 1.6
img = img * (1 - 0.8 * cmask[..., None]) + underlit * (0.8 * cmask[..., None])

# ----------------------------------------------------------------- output
img = np.clip(img, 0, 1)
img = img + (rng.random(img.shape) + rng.random(img.shape) - 1.0) / 255.0  # dither against banding
img = np.clip(img, 0, 1)
rgba = np.concatenate([img, np.ones((H, W, 1))], -1)
out = sys.argv[1]
write_dds(out + ".dds", rgba)
Image.fromarray((img * 255).astype(np.uint8)).save(out + "_preview.png")
print("moon az/el", MOON_AZ, MOON_EL, "horizon rgb", (horizon * 255).round())
