"""Read CourtListener's huge .csv.bz2 files a stretch at a time, on several cores and in any order.

A bz2 file is a row of blocks of at most 900 KB of text, each decodable alone and each starting with the same 48 bits. So a
worker can fetch any stretch of the file, find the marks (they are not on byte boundaries), and decode the blocks between them.
A row belongs to the stretch it starts in: together the stretches give every row once.
"""
import bz2
import csv
import io
import re

from .courtlistener import _get

STRETCH = 16 << 20                 # bytes of the compressed file for one job: about 100 MB of text
_OVER = 6 << 20                    # read past the end, for the row that starts in this stretch and ends in the next
_MARK, _LAST = 0x314159265359, 0x177245385090
_ROW = re.compile(rb'\n(?="\d+","(?:19|20)\d\d-\d\d-\d\d )')   # every table here starts with an id and a date


def _inside(shift):
    """The whole bytes of the mark when it starts `shift` bits into a byte."""
    seven = (_MARK << (8 - shift)).to_bytes(7, "big")
    return re.compile(re.escape(seven[1:6] if shift else seven[:6]))


_AT = [(s, _inside(s)) for s in range(8)]


def marks(data):
    """The bit at which each block starts."""
    out = set()
    for shift, inside in _AT:
        for m in inside.finditer(data):
            byte = m.start() - bool(shift)
            if byte >= 0 and byte + 7 <= len(data) and int.from_bytes(data[byte:byte + 7], "big") >> (8 - shift) & ((1 << 48) - 1) == _MARK:
                out.add(byte * 8 + shift)
    return sorted(out)


def block(data, start, end):
    """The text of the block in bits start..end: rewritten as a bz2 file of its own, whose checksum is the block's."""
    bits = end - start
    value = int.from_bytes(data[start // 8:(end + 7) // 8], "big") >> (-end % 8) & ((1 << bits) - 1)
    checksum = value >> (bits - 80) & 0xFFFFFFFF
    value, bits = (value << 80) | (_LAST << 32) | checksum, bits + 80
    pad = -bits % 8
    return bz2.decompress(b"BZh9" + (value << pad).to_bytes((bits + pad) // 8, "big"))


def stretch(url, start, total, size=STRETCH, over=_OVER, get=_get):
    """The CSV rows that start in `size` bytes from `start`, as bytes. The file's first stretch begins with the header."""
    data = get(url, start, min(total, start + size + over) - 1)
    found, out = marks(data), []
    if start + len(data) >= total:
        found.append(_end(data))
    for a, b in zip(found, found[1:]):
        try:
            text = block(data, a, b)
        except (OSError, ValueError):
            continue               # 48 bits that only look like a mark
        if a >= size * 8:          # the next stretch: only the end of our last row is wanted
            row = _ROW.search(text)
            if row:
                out.append(text[:row.start() + 1])
                break
        out.append(text)
    raw = b"".join(out)
    first = _ROW.search(raw) if start else None
    return raw[first.end():] if first else b"" if start else raw


def _end(data):
    """The bit at which the last block of the whole file ends."""
    tail = int.from_bytes(data[-20:], "big")
    return next(len(data) * 8 - 80 - pad for pad in range(8) if tail >> (pad + 32) & ((1 << 48) - 1) == _LAST)


def rows(raw):
    return csv.reader(io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8", errors="replace", newline=""), doublequote=False, escapechar="\\")
