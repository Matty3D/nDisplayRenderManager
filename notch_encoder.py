"""Experimental CPU NotchLC writer. Independent NumPy block fitting and MOV muxing.

Interoperability references: FFmpeg's public NotchLC decoder and FATE fixtures
https://github.com/FFmpeg/FFmpeg/blob/master/libavcodec/notchlc.c
https://fate-suite.ffmpeg.org/notchlc/
"""

from struct import pack

import lz4.block
import numpy as np


def _blocks(plane):
    h, w = plane.shape
    return plane.reshape(h // 4, 4, w // 4, 4).transpose(0, 2, 1, 3).reshape(-1, 16)


def _macros(data):
    # Put sixteen 4x4 tiles in each 16x16 macroblock, in scan order.
    h, w = data.shape
    return (
        _blocks(data)
        .reshape(h // 16, 4, w // 16, 4, 16)
        .transpose(0, 2, 1, 3, 4)
        .reshape(-1, 16, 16)
    )


def _indices(values, levels):
    lo = values.min(axis=-1)
    hi = values.max(axis=-1)
    scale = levels / np.maximum(hi - lo, 1)
    codes = np.rint((values - lo[..., None]) * scale[..., None])
    return lo, hi, codes


def _chroma(u, v):
    # Estimate the principal direction in the chroma plane using the component
    # with greatest span. Fit both coordinates with one two-bit selector.
    a, b = _macros(u), _macros(v)
    dominant = np.where((np.ptp(a, axis=2) >= np.ptp(b, axis=2))[..., None], a, b)
    first, last = dominant.argmin(axis=2), dominant.argmax(axis=2)

    def sample(channel, index):
        return np.take_along_axis(channel, index[..., None], axis=2)[..., 0]

    x, y = sample(a, first), sample(b, first)
    dx, dy = sample(a, last) - x, sample(b, last) - y
    dot = (a - x[..., None]) * dx[..., None] + (b - y[..., None]) * dy[..., None]
    selector = np.rint(np.clip(dot * (3 / np.maximum(dx * dx + dy * dy, 1))[..., None], 0, 3))
    order = [0, 1, 4, 5, 2, 3, 6, 7, 8, 9, 12, 13, 10, 11, 14, 15]
    stream = np.empty((len(a), 132), np.uint8)
    stream[:, :4] = [0, 0, 255, 255]
    tiles = stream[:, 4:].reshape(-1, 16, 8)
    tiles[:, :, :4] = np.stack((x, y, x + dx, y + dy), axis=-1)[:, order]
    tiles[:, :, 4:] = (selector.reshape(-1, 16, 4, 4) @ np.array([1, 4, 16, 64], np.float32))[
        :, order
    ]
    return stream.tobytes()


def packet(frame):
    """Encode one RGB48/RGBA64 frame, with full 4x4 chroma and 4-bit luma indices."""
    h, w, channels = frame.shape
    if w % 4 or h % 4 or channels not in (3, 4) or frame.dtype != np.uint16:
        raise ValueError("NotchLC requires 16-bit RGB or RGBA and dimensions divisible by four.")
    cols, rows = (w + 15) // 16, (h + 15) // 16
    ymap, samples, chroma, opacity = bytearray(), bytearray(), bytearray(), bytearray()
    # Work on strips aligned to 16-pixel macroblocks to bound temporary
    # arrays even for very wide LED wall renders.
    for start in range(0, h, 64):
        strip = frame[start : start + 64].astype(np.float32) / 65535
        r, g, b = (strip[:, :, i] for i in range(3))
        luma = 0.299 * r + 0.587 * g + 0.114 * b
        low, high, code = _indices(_blocks(np.rint(luma * 4095)), 15)
        # Each tile stores two 12-bit brightness endpoints. Four bits per
        # pixel select an interpolated value between those endpoints.
        control = low.astype("<u4") | (high.astype("<u4") << 12) | np.uint32(0xFF000000)
        ymap.extend(control.tobytes())
        nibbles = code.astype("u1")
        samples.extend((nibbles[:, ::2] | (nibbles[:, 1::2] << 4)).tobytes())

        def padded(values):
            plane = np.rint(np.clip(values * 255, 0, 255))
            return np.pad(plane, ((0, -len(plane) % 16), (0, -w % 16)), mode="edge")

        chroma.extend(_chroma(padded(0.5 + (b - luma) / 1.772), padded(0.5 + (r - luma) / 1.402)))
        if channels == 4:
            lo, hi, selectors = _indices(_macros(padded(strip[:, :, 3])), 7)
            shifts = np.arange(16, dtype="uint64") * 3 + 16
            word = np.bitwise_or.reduce(selectors.astype("uint64") << shifts, axis=2)
            word |= lo.astype("uint64") | (hi.astype("uint64") << 8)
            opacity.extend(word.astype("<u8").tobytes())

    n = cols * rows
    yrows = (np.arange(h // 4, dtype="<u4") * (2 * w)).tobytes()
    offsets = (np.arange(n, dtype="<u4") * 33).tobytes()
    amap = b""
    if opacity:
        words = np.empty((n, 2), dtype="<u4")
        words[:, 0] = 0xAAAAAAAA
        words[:, 1] = np.arange(n) * 32
        amap = words.tobytes()
    # The decoder expects these planes in order. The 40-byte header
    # addresses them in 32-bit words, while the final size is in bytes.
    blocks = (yrows, offsets, ymap, amap, chroma, opacity, samples)
    pos = np.cumsum([40] + list(map(len, blocks))).tolist()
    header = pack(
        "<10I",
        w,
        h,
        *(p // 4 for p in pos[1:5]),
        len(samples),
        len(chroma) // 4,
        len(opacity) // 4,
        pos[-1],
    )
    data = header + b"".join(blocks)
    compressed = lz4.block.compress(data, store_size=False)
    return pack("<4sIII", b"1CLN", len(data), len(compressed), 1) + compressed


def _atom(tag, *payload):
    data = b"".join(payload)
    return pack(">I4s", len(data) + 8, tag.encode("ascii")) + data


def write_movie(filename, frames, width, height, fps, alpha=False):
    """Write constant-rate, independently seekable video with 64-bit offsets."""
    rate, step = fps.numerator, fps.denominator
    sizes, offsets = [], []
    with open(filename, "wb") as file:
        file.write(_atom("ftyp", b"qt  \0\0\0\0qt  "))
        # Reserve a 64-bit media length. We can fill it in only after the
        # last compressed frame, since each frame has a different size.
        start = file.tell()
        file.write(pack(">I4sQ", 1, b"mdat", 0))
        for frame in frames:
            if frame.shape != (height, width, 4 if alpha else 3):
                raise ValueError("The input resolution or alpha changed during encoding.")
            coded = packet(frame)
            offsets.append(file.tell())
            sizes.append(file.write(coded))
        count = len(sizes)
        if not count:
            raise ValueError("No frames to encode.")
        end = file.tell()
        file.seek(start + 8)
        file.write(pack(">Q", end - start))
        file.seek(end)
        duration = count * step
        matrix = pack(">9I", 65536, 0, 0, 0, 65536, 0, 0, 0, 1 << 30)
        clock = pack(">5I", 0, 0, 0, rate, duration)
        mvhd = _atom(
            "mvhd", clock, pack(">IH", 65536, 256), bytes(10), matrix, bytes(24), pack(">I", 2)
        )
        tkhd = _atom(
            "tkhd",
            pack(">6I", 7, 0, 0, 1, 0, duration),
            bytes(16),
            matrix,
            pack(">II", width << 16, height << 16),
        )
        mdhd = _atom("mdhd", clock, bytes(4))
        hdlr = _atom("hdlr", bytes(4), b"mhlrvide", bytes(12), b"\x07NotchLC")
        desc = _atom(
            "nclc",
            bytes(6),
            pack(">H", 1),
            bytes(16),
            pack(
                ">HHIIIH32pHh",
                width,
                height,
                72 << 16,
                72 << 16,
                0,
                1,
                b"NotchLC",
                32 if alpha else 24,
                -1,
            ),
        )
        one = pack(">II", 0, 1)
        # The MOV sample table tells players the time, size and file offset
        # of every frame so they can seek directly to any point in the shot.
        stbl = _atom(
            "stbl",
            _atom("stsd", one, desc),
            _atom("stts", one, pack(">II", count, step)),
            _atom("stsc", one, pack(">III", 1, 1, 1)),
            _atom("stsz", pack(">III", 0, 0, count), np.array(sizes, dtype=">u4").tobytes()),
            _atom("co64", pack(">II", 0, count), np.array(offsets, dtype=">u8").tobytes()),
        )
        dinf = _atom("dinf", _atom("dref", one, _atom("url ", pack(">I", 1))))
        minf = _atom("minf", _atom("vmhd", pack(">III", 1, 0, 0)), dinf, stbl)
        track = _atom("trak", tkhd, _atom("mdia", mdhd, hdlr, minf))
        file.write(_atom("moov", mvhd, track))
    return count
