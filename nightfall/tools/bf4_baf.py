"""Native Battlefield 2 (.baf v4) 1P Skeletal Animation Generator for 1:1 BF4 Weapon Movement.

Animates bone 1 (`torus` in 1p_setup.ske -- the single root parent of L_collar, R_collar, and all
16 weapon submeshes mesh1..mesh16) directly inside native BF2 .baf v4 keyframe files:
  - 100% engine-native 3D skeletal interpolation (zero shader hacks, zero ghosting possible!)
  - Hands, sleeves, rifle, optics, muzzle flash, and shadows move as one locked 3D skeleton
  - Generates smooth periodic BF4 figure-8 walk, across-the-chest tactical sprint, steady ADS walk,
    and organic breathing idle cycles for every BF2 firearm from its own stock stand / zoom_stand pose.
"""
import math
import struct


def parse_baf(data):
    """Parse BF2 .baf v4 binary into (ver, bone_ids, nframes, prec, bones_dict)."""
    off = 0
    ver, nbones = struct.unpack_from("<IH", data, off)
    off += 6
    if ver != 4:
        raise ValueError(f"Unsupported BAF version {ver}")
    bone_ids = list(struct.unpack_from(f"<{nbones}H", data, off))
    off += 2 * nbones
    nframes = struct.unpack_from("<I", data, off)[0]
    off += 4
    prec = data[off]
    off += 1
    bones = {}
    for bid in bone_ids:
        _bwords = struct.unpack_from("<H", data, off)[0]
        off += 2
        chans = []
        for _ in range(7):
            cwords = struct.unpack_from("<H", data, off)[0]
            off += 2
            end_ch = off + cwords * 2
            vals = []
            while len(vals) < nframes:
                hdr, _cw = data[off], data[off + 1]
                off += 2
                rle = (hdr & 0x80) != 0
                cnt = hdr & 0x7F
                if rle:
                    v = struct.unpack_from("<h", data, off)[0]
                    off += 2
                    vals.extend([v] * cnt)
                else:
                    raw = struct.unpack_from(f"<{cnt}h", data, off)
                    off += 2 * cnt
                    vals.extend(raw)
            if off != end_ch:
                raise ValueError(f"BAF channel size mismatch: {off} != {end_ch}")
            chans.append(vals)
        bones[bid] = chans
    return ver, bone_ids, nframes, prec, bones


def _encode_channel(vals):
    """Encode a list of <= 127 int16 samples into BF2 .baf v4 RLE/raw channel words."""
    n = len(vals)
    if n == 0 or n > 127:
        raise ValueError(f"Unsupported channel frame count {n}")
    if all(v == vals[0] for v in vals):
        # Single RLE chunk: 2 uint16 words (hdr+chunkWords, value)
        return struct.pack("<HBBh", 2, 0x80 | n, 2, vals[0]), 2
    # Single raw chunk: 1 + n uint16 words
    cw = 1 + n
    return struct.pack(f"<HBB{n}h", cw, n, cw, *vals), cw


def encode_baf(ver, bone_ids, nframes, prec, bones):
    """Encode (ver, bone_ids, nframes, prec, bones_dict) into valid BF2 .baf v4 bytes."""
    out = [
        struct.pack("<IH", ver, len(bone_ids)),
        struct.pack(f"<{len(bone_ids)}H", *bone_ids),
        struct.pack("<IB", nframes, prec),
    ]
    for bid in bone_ids:
        chans = bones[bid]
        cbytes = []
        total_words = 0
        for ch in chans:
            cb, cw = _encode_channel(ch)
            cbytes.append(cb)
            total_words += cw
        out.append(struct.pack("<H", total_words))
        out.extend(cbytes)
    return b"".join(out)


def _clamp16(v):
    iv = int(round(v))
    return -32767 if iv < -32767 else (32767 if iv > 32767 else iv)


def _qmul(a, b):
    """Hamilton product a * b for (x, y, z, w) quaternions."""
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def _euler_quat(rx, ry, rz):
    """Build normalized (x, y, z, w) quaternion from pitch(rx), yaw(ry), roll(rz) in radians.
    Verified against stock 1p_m4_sprint.baf:
      rx < 0 dips muzzle down, ry > 0 swings muzzle left across chest, rz > 0 banks top of gun left."""
    cx, sx = math.cos(rx * 0.5), math.sin(rx * 0.5)
    cy, sy = math.cos(ry * 0.5), math.sin(ry * 0.5)
    cz, sz = math.cos(rz * 0.5), math.sin(rz * 0.5)
    qx = (sx, 0.0, 0.0, cx)
    qy = (0.0, sy, 0.0, cy)
    qz = (0.0, 0.0, sz, cz)
    return _qmul(_qmul(qy, qx), qz)


def make_bf4_cycle(base_baf_bytes, mode, nframes=30, weight_scale=1.0):
    """Generate a seamless periodic BF4 1P animation from a stock stand / zoom_stand .baf.

    mode:
      - 'walk'      : authentic BF4 figure-8 walking pendulum (horizontal swing + double-step dip + bank)
      - 'sprint'    : authentic BF4 across-the-chest tactical sprint cant + energetic wide figure-8 stride
      - 'zoom_walk' : steady, laser-readable BF4 tactical ADS walk step sway
      - 'idle'      : subtle lifelike BF4 breathing motion
    """
    ver, bone_ids, _orig_nf, prec, orig_bones = parse_baf(base_baf_bytes)
    if 1 not in orig_bones:
        return base_baf_bytes

    pscale = float(1 << prec)
    qscale = 32767.0
    sc = weight_scale

    # Preserve exact frame-0 grip/arms/hands/weapon-submesh pose across all other bones
    new_bones = {}
    for bid in bone_ids:
        if bid == 1:
            continue
        new_bones[bid] = [[orig_bones[bid][c][0]] * nframes for c in range(7)]

    # Base pose of bone 1 (torus)
    t0 = [orig_bones[1][c][0] for c in range(7)]
    qb = (t0[0] / qscale, t0[1] / qscale, t0[2] / qscale, t0[3] / qscale)
    qlen = math.sqrt(sum(c * c for c in qb)) or 1.0
    qb = tuple(c / qlen for c in qb)
    px0, py0, pz0 = t0[4] / pscale, t0[5] / pscale, t0[6] / pscale

    t_chans = [[] for _ in range(7)]
    for f in range(nframes):
        # Seamless periodic phase [0 .. 2*pi)
        u = (2.0 * math.pi * f) / float(nframes)
        s1 = math.sin(u)
        c1 = math.cos(u)
        s2 = math.sin(2.0 * u)
        c2 = math.cos(2.0 * u)

        if mode == "walk":
            # Authentic BF4 figure-8 walking pendulum: smooth horizontal arc, dip at each footfall, natural bank
            dx = 0.032 * s1 * sc
            dy = -0.015 * c2 * sc - 0.004 * sc
            dz = 0.008 * s2 * sc
            rx = math.radians(-2.0 * c2 - 0.5) * sc
            ry = math.radians(-3.2 * s1) * sc
            rz = math.radians(5.2 * s1) * sc
        elif mode == "sprint":
            # Authentic BF4 tactical across-the-chest sprint cant + energetic wide figure-8 stride
            dx = (-0.036 + 0.056 * s1) * sc
            dy = (-0.044 - 0.024 * c2) * sc
            dz = (-0.012 + 0.014 * s2) * sc
            rx = math.radians(-11.5 - 3.0 * c2) * sc
            ry = math.radians(22.0 - 5.2 * s1) * sc
            rz = math.radians(16.0 + 7.2 * s1) * sc
        elif mode == "zoom_walk":
            # Tight, steady BF4 ADS tactical walk (sights stay clean & centered while strafe-peeking)
            dx = 0.0055 * s1 * sc
            dy = -0.0030 * c2 * sc
            dz = 0.0015 * s2 * sc
            rx = math.radians(-0.45 * c2) * sc
            ry = math.radians(-0.55 * s1) * sc
            rz = math.radians(1.25 * s1) * sc
        else:  # 'idle'
            dx = 0.0018 * s1 * sc
            dy = 0.0028 * c1 * sc
            dz = 0.0
            rx = math.radians(0.42 * c1) * sc
            ry = math.radians(0.28 * s1) * sc
            rz = math.radians(0.35 * s1) * sc

        qd = _euler_quat(rx, ry, rz)
        q = _qmul(qd, qb)
        ql = math.sqrt(sum(c * c for c in q)) or 1.0
        q = tuple(c / ql for c in q)
        if q[3] < 0.0:
            q = tuple(-c for c in q)

        t_chans[0].append(_clamp16(q[0] * qscale))
        t_chans[1].append(_clamp16(q[1] * qscale))
        t_chans[2].append(_clamp16(q[2] * qscale))
        t_chans[3].append(_clamp16(q[3] * qscale))
        t_chans[4].append(_clamp16((px0 + dx) * pscale))
        t_chans[5].append(_clamp16((py0 + dy) * pscale))
        t_chans[6].append(_clamp16((pz0 + dz) * pscale))

    new_bones[1] = t_chans
    return encode_baf(ver, bone_ids, nframes, prec, new_bones)
