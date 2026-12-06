"""Write uncompressed 32-bit A8R8G8B8 DDS files that Refractor 2 accepts."""
import struct
import numpy as np


def _downsample(img):
    h, w = img.shape[:2]
    h2, w2 = max(1, h // 2), max(1, w // 2)
    img = img[: h2 * 2, : w2 * 2].astype(np.float32)
    if h > 1 and w > 1:
        return (img[0::2, 0::2] + img[1::2, 0::2] + img[0::2, 1::2] + img[1::2, 1::2]) / 4
    if h > 1:
        return (img[0::2] + img[1::2]) / 2
    return (img[:, 0::2] + img[:, 1::2]) / 2


def write_dds(path, rgba, mips=False):
    """rgba: float array HxWx4 in 0..1 (or uint8). Writes BGRA 32bpp DDS."""
    a = np.asarray(rgba)
    if a.dtype != np.uint8:
        a = np.clip(np.round(a * 255.0), 0, 255).astype(np.uint8)
    h, w = a.shape[:2]
    levels = [a]
    if mips:
        cur = a.astype(np.float32)
        while cur.shape[0] > 1 or cur.shape[1] > 1:
            cur = _downsample(cur)
            levels.append(np.clip(np.round(cur), 0, 255).astype(np.uint8))
    flags = 0x1 | 0x2 | 0x4 | 0x1000 | 0x8  # caps|height|width|pixelformat|pitch
    caps = 0x1000
    if mips:
        flags |= 0x20000
        caps |= 0x8 | 0x400000
    hdr = struct.pack("<4sIIIIIII", b"DDS ", 124, flags, h, w, w * 4, 0, len(levels) if mips else 0)
    hdr += b"\0" * 44
    hdr += struct.pack("<II4sIIIII", 32, 0x41, b"\0\0\0\0", 32, 0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000)
    hdr += struct.pack("<IIIII", caps, 0, 0, 0, 0)
    assert len(hdr) == 128
    with open(path, "wb") as f:
        f.write(hdr)
        for lv in levels:
            bgra = lv[..., [2, 1, 0, 3]]
            f.write(np.ascontiguousarray(bgra).tobytes())
