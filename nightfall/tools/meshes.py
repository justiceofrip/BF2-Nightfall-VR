"""Read vertex positions from BF2 .staticmesh / .bundledmesh (enough for bounds and tops)."""
import io
import struct
import zipfile
import numpy as np


def positions(data):
    o = 21
    (g,) = struct.unpack_from("<I", data, o); o += 4 + 4 * g
    (na,) = struct.unpack_from("<I", data, o); o += 4 + 8 * na
    vf, st, nv = struct.unpack_from("<3I", data, o); o += 12
    v = np.frombuffer(data[o:o + st * nv], dtype=np.float32).reshape(nv, st // 4)
    return v[:, :3].copy()


class MeshIndex:
    def __init__(self, zip_paths):
        self.zips = []
        self.where = {}
        for zp in zip_paths:
            z = zipfile.ZipFile(zp)
            self.zips.append(z)
            for n in z.namelist():
                low = n.lower()
                if low.endswith(".staticmesh") and "/meshes/" in low:
                    name = low.rsplit("/", 1)[1][:-len(".staticmesh")]
                    self.where.setdefault(name, (z, n))
        self.cache = {}

    def verts(self, name):
        name = name.lower()
        if name not in self.cache:
            hit = self.where.get(name)
            self.cache[name] = positions(hit[0].read(hit[1])) if hit else None
        return self.cache[name]

    def top(self, name, band=0.4):
        """(x, y, z) centre of the topmost slab of the mesh in object space."""
        p = self.verts(name)
        if p is None:
            return None
        ymax = p[:, 1].max()
        s = p[p[:, 1] > ymax - band]
        return float(s[:, 0].mean()), float(ymax), float(s[:, 2].mean())

    def bounds(self, name):
        p = self.verts(name)
        if p is None:
            return None
        return p.min(0), p.max(0)


def build_bundled_quad(w, h, tex_path, plane="z"):
    """Build a minimal BF2 v10 BundledMesh flat 3D double-sided quad (StaticMesh.fx / Alpha_One -> RaShaderBMadditive.fx).
    Rigidly bolted to vehicles/buildings in 3D space -- NEVER rotates like a camera-facing billboard orb.
    plane: 'z' (vertical facing +Z, headlights), '-z' (facing -Z, brake lights), '-y' (horizontal facing -Y, ceiling panels)."""
    hw, hh = w * 0.5, h * 0.5
    if plane == "z":
        pts = [(hw, hh, 0.0), (-hw, -hh, 0.0), (hw, -hh, 0.0), (-hw, hh, 0.0)]
        nrm, tan = (0.0, 0.0, 1.0), (0.0, -1.0, 0.0)
    elif plane == "-z":
        pts = [(-hw, hh, 0.0), (hw, -hh, 0.0), (-hw, -hh, 0.0), (hw, hh, 0.0)]
        nrm, tan = (0.0, 0.0, -1.0), (0.0, -1.0, 0.0)
    elif plane == "-y":
        pts = [(hw, 0.0, hh), (-hw, 0.0, -hh), (hw, 0.0, -hh), (-hw, 0.0, hh)]
        nrm, tan = (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)
    else:
        raise ValueError(plane)
    uvs = [(1.0, 0.0), (0.0, 1.0), (1.0, 1.0), (0.0, 0.0)]

    def pstr(s):
        b = s.encode("ascii")
        return struct.pack("<I", len(b)) + b

    out = bytearray()
    out += struct.pack("<5I", 0, 10, 0, 0, 0)        # v10 header (matches glow2..6 / glow_dalian / xpak2)
    out += b"\x00"                                   # b_flag
    out += struct.pack("<3I", 1, 1, 6)               # 1 geom, 1 lod, 6 vertex attrs
    for attr in ((0, 0, 2, 0), (0, 12, 2, 3), (0, 24, 4, 2), (0, 28, 1, 5), (0, 36, 2, 6), (255, 0, 17, 0)):
        out += struct.pack("<4H", *attr)
    out += struct.pack("<3I", 4, 48, 4)              # format=4, stride=48, vnum=4
    for p, uv in zip(pts, uvs):
        out += struct.pack("<3f3f4s2f3f", p[0], p[1], p[2], nrm[0], nrm[1], nrm[2], b"\x00\x00\x00\x00", uv[0], uv[1], tan[0], tan[1], tan[2])
    # Double-sided (both CW and CCW windings) so it renders regardless of inherited D3D9 CullMode
    out += struct.pack("<I12H", 12, 0, 3, 1, 0, 1, 2, 0, 1, 3, 0, 2, 1)
    out += struct.pack("<I", 8)                      # lod header constant
    xs, ys, zs = [p[0] for p in pts], [p[1] for p in pts], [p[2] for p in pts]
    # Pad AABB by +/-1.5m on every axis: flat zero-thickness tiny AABBs get spuriously dropped by
    # BF2's frustum/screen-size culler (causing one headlight to vanish or canopy panels to pop!).
    pad = 1.5
    out += struct.pack("<6f", min(xs) - pad, min(ys) - pad, min(zs) - pad, max(xs) + pad, max(ys) + pad, max(zs) + pad)
    # v10 drops the 12-byte v6 radius/pivot field before (rigNum=1, matNum=1, alphaMode=1)
    # Use BundledMesh.fx / AlphaNoHemiLight (100% rigid 3D mesh, NEVER billboards or view-angle fades
    # like StaticMesh.fx/Alpha_One -> BMadditive!). Paired with setSpecularStaticGloss 0 0 0 99 in
    # the .tweak, PS2Light's RaShaderBM.fx patch renders it as crisp Z-buffered 3.8x HDR emissive.
    out += struct.pack("<3I", 1, 1, 1)
    out += pstr("BundledMesh.fx")
    out += pstr("AlphaNoHemiLight")
    out += struct.pack("<I", 2)
    out += pstr(tex_path)
    out += pstr("Common\\Textures\\SpecularLUT_pow36.dds")
    out += struct.pack("<6I", 0, 0, 12, 4, 0, 0)     # vstart=0, istart=0, inum=12, vnum=4
    return bytes(out)


def build_bundled_vehicle_lamps(hx, hy, hz, hr, tx, ty, tz, tw, th, tex_path):
    """Build ONE rigid BF2 v10 BundledMesh containing 4 sculpted 3D convex glass lenses
    (L/R circular domed halogen headlights + L/R beveled superellipse ruby-red brake lights)
    flush against the vehicle's exact measured 3D hull surface.
    Uses BundledMesh.fx / AlphaNoHemiLight (Z-buffered, NEVER billboards, NEVER vanishes side-to-side).
    Paired with setSpecularStaticGloss 0 0 0 100 and PS2Light's RaShaderBM.fx patch, it stays 100%
    invisible when empty and ignites into crisp HDR emissive lenses the instant the vehicle is occupied."""
    import math

    verts = []   # (x, y, z, nx, ny, nz, u, v, tx, ty, tz)
    tris = []    # (i0, i1, i2)

    def add_dome(cx, cy, cz, rx, ry, dz, u0, v0, ru, rv, superellipse=False, segs=16):
        """3D 2-ring convex domed glass lens (center + mid ring + flush outer rim)."""
        sgn = 1.0 if dz >= 0.0 else -1.0
        base = len(verts)
        verts.append((cx, cy, cz + dz, 0.0, 0.0, sgn, u0, v0, 0.0, -1.0, 0.0))

        def shape_xy(ang):
            ca, sa = math.cos(ang), math.sin(ang)
            if superellipse:
                # Rounded automotive rectangle (n = 3.2 superellipse)
                p = 2.0 / 3.2
                sx = math.copysign(abs(ca) ** p, ca)
                sy = math.copysign(abs(sa) ** p, sa)
                return sx, sy
            return ca, sa

        for ring_s, ring_z in ((0.62, 0.72 * dz), (1.0, 0.18 * dz)):
            for k in range(segs):
                ang = 2.0 * math.pi * k / segs
                sx, sy = shape_xy(ang)
                px = cx + sx * rx * ring_s
                py = cy + sy * ry * ring_s
                pz = cz + ring_z
                # Smooth outward dome normal
                nx, ny, nz = sx * 0.35 * ring_s, sy * 0.35 * ring_s, sgn
                inv = 1.0 / math.sqrt(nx * nx + ny * ny + nz * nz)
                u = u0 + sx * ru * ring_s
                v = v0 - sy * rv * ring_s
                verts.append((px, py, pz, nx * inv, ny * inv, nz * inv, u, v, 0.0, -1.0, 0.0))

        r1 = base + 1
        r2 = base + 1 + segs
        for k in range(segs):
            kn = (k + 1) % segs
            # Inner fan + outer quad strip (both windings so D3D9 CullMode never drops faces;
            # opaque vehicle hull Z-buffer occludes from behind!)
            for a, b, c in ((base, r1 + k, r1 + kn),
                            (r1 + k, r2 + k, r2 + kn),
                            (r1 + k, r2 + kn, r1 + kn)):
                tris.append((a, b, c))
                tris.append((a, c, b))

    # Left & Right circular convex halogen headlights (left half of nf_vehlamps.dds: u in [0.0, 0.5])
    # Seated +2.5cm proud of the measured hull Z so Z-buffer never clips the domed glass lens!
    for side in (-1.0, 1.0):
        add_dome(side * hx, hy, hz + 0.025, hr, hr, +0.028, 0.25, 0.50, 0.24, 0.48, superellipse=False)

    # Left & Right beveled superellipse red brake/tail-lights (right half of nf_vehlamps.dds: u in [0.5, 1.0])
    for side in (-1.0, 1.0):
        add_dome(side * tx, ty, tz - 0.025, tw * 0.5, th * 0.5, -0.024, 0.75, 0.50, 0.24, 0.48, superellipse=True)

    def pstr(s):
        b = s.encode("ascii")
        return struct.pack("<I", len(b)) + b

    vnum = len(verts)
    inum = len(tris) * 3
    out = bytearray()
    out += struct.pack("<5I", 0, 10, 0, 0, 0)
    out += b"\x00"
    out += struct.pack("<3I", 1, 1, 6)
    for attr in ((0, 0, 2, 0), (0, 12, 2, 3), (0, 24, 4, 2), (0, 28, 1, 5), (0, 36, 2, 6), (255, 0, 17, 0)):
        out += struct.pack("<4H", *attr)
    out += struct.pack("<3I", 4, 48, vnum)
    for x, y, z, nx, ny, nz, u, v, tnx, tny, tnz in verts:
        out += struct.pack("<3f3f4s2f3f", x, y, z, nx, ny, nz, b"\x00\x00\x00\x00", u, v, tnx, tny, tnz)
    out += struct.pack("<I", inum)
    for a, b, c in tris:
        out += struct.pack("<3H", a, b, c)
    out += struct.pack("<I", 8)
    # Full-vehicle AABB so BF2 frustum/LOD culler NEVER drops the lamp lenses at any angle or distance
    out += struct.pack("<6f", -3.5, -2.5, -5.5, 3.5, 2.5, 5.5)
    out += struct.pack("<3I", 1, 1, 1)
    out += pstr("BundledMesh.fx")
    # Alpha (NOT AlphaNoHemiLight!) preserves _HASSTATICGLOSS_=1 in RendDX9 so StaticGloss=99 triggers our 3.8x HDR emissive!
    out += pstr("Alpha")
    out += struct.pack("<I", 2)
    out += pstr(tex_path)
    out += pstr("Common\\Textures\\SpecularLUT_pow36.dds")
    out += struct.pack("<6I", 0, 0, inum, vnum, 0, 0)
    return bytes(out)


def build_bundled_taclight(tex_path):
    """Build a 2-geom (geom0=1P, geom1=3P) BF2 v10 BundledMesh SureFire-style underbarrel tactical flashlight
    (Picatinny rail clamp + machined 12-sided anodized aluminum body + flared knurled bezel + recessed lens).
    Uses BundledMesh.fx / ColormapGloss (alphaMode=0 opaque metal) matching stock silencer.bundledmesh."""
    import math

    verts = []
    tris = []

    def add_v(x, y, z, nx, ny, nz, u, v):
        inv = 1.0 / max(math.sqrt(nx * nx + ny * ny + nz * nz), 1e-6)
        verts.append((x, y, z, nx * inv, ny * inv, nz * inv, u, v, 0.0, 1.0, 0.0))

    def add_quad(i0, i1, i2, i3):
        for a, b, c in ((i0, i1, i2), (i0, i2, i3)):
            tris.append((a, b, c))
            tris.append((a, c, b))

    # 1) Cylindrical body + flared knurled bezel + rear tailcap + front lens dish (12 radial segments)
    segs = 12
    # Profile rings: (z, radius, u_coord) -- left half u in [0.05..0.45] is dark anodized knurled gunmetal
    rings = [
        (-0.085, 0.012, 0.06),
        (-0.080, 0.015, 0.10),
        (+0.038, 0.015, 0.28),
        (+0.044, 0.020, 0.34),
        (+0.082, 0.020, 0.44),
        (+0.082, 0.016, 0.46),
        (+0.074, 0.015, 0.46),
    ]
    ring_bases = []
    for rz, rr, ru in rings:
        base = len(verts)
        ring_bases.append(base)
        for k in range(segs):
            ang = 2.0 * math.pi * k / segs
            ca, sa = math.cos(ang), math.sin(ang)
            add_v(ca * rr, sa * rr, rz, ca, sa, 0.0, ru, k / float(segs))
    for ri in range(len(rings) - 1):
        b0, b1 = ring_bases[ri], ring_bases[ri + 1]
        for k in range(segs):
            kn = (k + 1) % segs
            add_quad(b0 + k, b1 + k, b1 + kn, b0 + kn)

    # Rear tailcap disc (z = -0.085)
    c_back = len(verts)
    add_v(0.0, 0.0, -0.086, 0.0, 0.0, -1.0, 0.08, 0.5)
    for k in range(segs):
        kn = (k + 1) % segs
        tris.append((c_back, ring_bases[0] + kn, ring_bases[0] + k))
        tris.append((c_back, ring_bases[0] + k, ring_bases[0] + kn))

    # Front glass lens + chrome reflector disc (right half u in [0.55..0.95], v in [0.1..0.9])
    c_lens = len(verts)
    add_v(0.0, 0.0, 0.076, 0.0, 0.0, 1.0, 0.75, 0.50)
    r_lens = len(verts)
    for k in range(segs):
        ang = 2.0 * math.pi * k / segs
        ca, sa = math.cos(ang), math.sin(ang)
        add_v(ca * 0.0155, sa * 0.0155, 0.075, ca * 0.15, sa * 0.15, 1.0, 0.75 + ca * 0.22, 0.50 - sa * 0.44)
    for k in range(segs):
        kn = (k + 1) % segs
        tris.append((c_lens, r_lens + k, r_lens + kn))
        tris.append((c_lens, r_lens + kn, r_lens + k))

    # 2) Top Picatinny rail mount clamp box gripping the underbarrel handguard
    x0, x1, y0, y1, z0, z1 = -0.011, 0.011, 0.011, 0.032, -0.052, 0.022
    faces = [
        ((-1, 0, 0), [(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)]),
        ((+1, 0, 0), [(x1, y0, z1), (x1, y1, z1), (x1, y1, z0), (x1, y0, z0)]),
        ((0, +1, 0), [(x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0)]),
        ((0, 0, +1), [(x0, y0, z1), (x0, y1, z1), (x1, y1, z1), (x1, y0, z1)]),
        ((0, 0, -1), [(x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z0)]),
    ]
    for (nx, ny, nz), pts in faces:
        b = len(verts)
        for (px, py, pz), (u, v) in zip(pts, ((0.12, 0.1), (0.12, 0.9), (0.24, 0.9), (0.24, 0.1))):
            add_v(px, py, pz, nx, ny, nz, u, v)
        add_quad(b, b + 1, b + 2, b + 3)

    def pstr(s):
        b = s.encode("ascii")
        return struct.pack("<I", len(b)) + b

    vnum = len(verts)
    inum = len(tris) * 3
    out = bytearray()
    out += struct.pack("<5I", 0, 10, 0, 0, 0)
    out += b"\x00"
    out += struct.pack("<3I", 2, 1, 1)  # 2 geoms (geom0=1P, geom1=3P), 1 lod each (matches silencer.bundledmesh!)
    out += struct.pack("<I", 6)
    for attr in ((0, 0, 2, 0), (0, 12, 2, 3), (0, 24, 4, 2), (0, 28, 1, 5), (0, 36, 2, 6), (255, 0, 17, 0)):
        out += struct.pack("<4H", *attr)
    out += struct.pack("<3I", 4, 48, vnum)
    for x, y, z, nx, ny, nz, u, v, tnx, tny, tnz in verts:
        out += struct.pack("<3f3f4s2f3f", x, y, z, nx, ny, nz, b"\x00\x00\x00\x00", u, v, tnx, tny, tnz)
    out += struct.pack("<I", inum)
    for a, b, c in tris:
        out += struct.pack("<3H", a, b, c)
    out += struct.pack("<I", 8)
    # 2 LOD headers (geom0 lod0 + geom1 lod0)
    for _ in range(2):
        out += struct.pack("<6fI", -0.25, -0.25, -0.25, 0.25, 0.25, 0.25, 1)
    # 2 LOD material tables (opaque metal ColormapGloss)
    for _ in range(2):
        out += struct.pack("<2I", 1, 0)  # matNum=1, alphaMode=0 (Opaque)
        out += pstr("BundledMesh.fx")
        out += pstr("ColormapGloss")
        out += struct.pack("<I", 2)
        out += pstr(tex_path)
        out += pstr("Common\\Textures\\SpecularLUT_pow36.dds")
        out += struct.pack("<6I", 0, 0, inum, vnum, 0, 0)
    return bytes(out)


def build_ps2_tracer_mesh(tex_path, half_w=0.0115, length=0.42):
    """Build a 1:1 PlanetSide 2 razor-thin 3D tapered cross-blade needle tracer (BF2 MeshParticleMesh v10).
    In BF2's GenericProjectile tracer frame, Z=0 is the leading bullet tip and +Z extends BACKWARD toward
    the gun barrel (scaled along Z by tracerScaler and X/Y by tracerSizeModifier).
    Exact PS2 width (~2.3cm from data_x64_0.pack2 StreamTrail Size=0.0225m), two orthogonal intersecting
    longitudinal blades so it stays razor-sharp from 1P, side, and overhead views with zero fire-puff blur."""
    verts = []
    tris = []

    def add_v(x, y, z, nx, ny, nz, u, v):
        verts.append((x, y, z, nx, ny, nz, u, v, 0.0, 0.0, 1.0))

    # Longitudinal profile from bullet head (Z=0, u=0) backward to razor tail tip (Z=+length, u=1)
    # Multi-segment taper gives crisp bright nose + slender needle body + clean pinpoint tail.
    profile = [
        (0.000 * length, 0.35 * half_w, 0.00),
        (0.060 * length, 1.00 * half_w, 0.08),
        (0.320 * length, 0.82 * half_w, 0.34),
        (0.700 * length, 0.45 * half_w, 0.72),
        (1.000 * length, 0.08 * half_w, 1.00),
    ]
    # 3 longitudinal star blades at 0, 60, 120 deg so looking nearly down the barrel in 1P still reads crisp & round
    import math
    for deg in (0.0, 60.0, 120.0):
        rad = math.radians(deg)
        cx, cy = math.cos(rad), math.sin(rad)
        nx, ny = -cy, cx
        base = len(verts)
        for z, hw, u in profile:
            add_v(-cx * hw, -cy * hw, z, nx, ny, 0.0, u, 0.0)
            add_v(+cx * hw, +cy * hw, z, nx, ny, 0.0, u, 1.0)
        for s in range(len(profile) - 1):
            a = base + s * 2
            b = a + 1
            c = a + 2
            d = a + 3
            tris.append((a, b, d))
            tris.append((a, d, c))
            tris.append((a, d, b))
            tris.append((a, c, d))

    def pstr(s):
        b = s.encode("ascii")
        return struct.pack("<I", len(b)) + b

    vnum = len(verts)
    inum = len(tris) * 3
    out = bytearray()
    out += struct.pack("<5I", 0, 10, 0, 0, 0)
    out += b"\x00"
    out += struct.pack("<3I", 1, 1, 6)
    for attr in ((0, 0, 2, 0), (0, 12, 2, 3), (0, 24, 4, 2), (0, 28, 1, 5), (0, 36, 2, 6), (255, 0, 17, 0)):
        out += struct.pack("<4H", *attr)
    out += struct.pack("<3I", 4, 48, vnum)
    for x, y, z, nx, ny, nz, u, v, tnx, tny, tnz in verts:
        out += struct.pack("<3f3f4s2f3f", x, y, z, nx, ny, nz, b"\x00\x00\x00\x00", u, v, tnx, tny, tnz)
    out += struct.pack("<I", inum)
    for a, b, c in tris:
        out += struct.pack("<3H", a, b, c)
    out += struct.pack("<I", 8)
    out += struct.pack("<6f", -half_w, -half_w, 0.0, half_w, half_w, length)
    out += struct.pack("<3I", 1, 1, 0)  # rigNum=1, matNum=1, alphaMode=0 (matches stock p_tracer_r.bundledmesh!)
    out += pstr("StaticMesh.fx")
    out += pstr("")
    out += struct.pack("<I", 2)
    out += pstr(tex_path)
    out += pstr("Common\\Textures\\SpecularLUT_pow36.dds")
    out += struct.pack("<6I", 0, 0, inum, vnum, 0, 0)
    return bytes(out)
