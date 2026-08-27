# SPDX-FileCopyrightText: (c) 2026 jaltez (https://github.com/jaltez)
# SPDX-License-Identifier: GPL-3.0-or-later
#
# MOBI/AZW3 -> EPUB conversion built on KindleUnpack
# (https://github.com/kevinhendricks/KindleUnpack, GPL v3),
# vendored verbatim in kindle2epub_lib/kindleunpack/.

"""MOBI/AZW3 to EPUB helpers."""

import glob
import os
import struct
import tempfile

from kindle2epub_lib.kindleunpack import kindleunpack


def mobi_metadata(data):
    """Return (title, author) from a decrypted MOBI byte string."""
    title = author = None
    try:
        # record 0: PalmDOC header + MOBI header + EXTH
        rec0_off, _ = struct.unpack(">II", data[78:86])
        rec0 = data[rec0_off:]
        if rec0[16:20] == b"MOBI":
            hlen = struct.unpack(">I", rec0[20:24])[0]
            flags = struct.unpack(">I", rec0[0x10 + 0x80:0x10 + 0x84])[0] if hlen > 0x80 else 0
            if flags & 0x40:
                exth_off = 0x10 + 0x80 + 0x20  # EXTH starts right after the 128-byte header
                if rec0[exth_off:exth_off + 4] == b"EXTH":
                    cnt = struct.unpack(">I", rec0[exth_off + 8:exth_off + 12])[0]
                    pos = exth_off + 12
                    for _ in range(cnt):
                        etype, elen = struct.unpack(">II", rec0[pos:pos + 8])
                        val = rec0[pos + 8:pos + elen]
                        if etype == 503 and not title:
                            title = val.decode("utf-8", "replace")
                        elif etype == 100 and not author:
                            author = val.decode("utf-8", "replace")
                        pos += elen
        if not title:
            title = data[0:32].split(b"\x00")[0].decode("latin-1", "replace")
    except (struct.error, IndexError, UnicodeDecodeError):
        pass
    return title or "book", author or "Unknown"


def mobi_to_epub(data, epubver="3"):
    """Convert a decrypted MOBI/AZW3 byte string to (title, epub_bytes)."""
    title, _ = mobi_metadata(data)
    with tempfile.TemporaryDirectory(prefix="kindle2epub-") as tmp:
        infile = os.path.join(tmp, "book.mobi")
        outdir = os.path.join(tmp, "out")
        with open(infile, "wb") as f:
            f.write(data)
        os.makedirs(outdir, exist_ok=True)
        kindleunpack.unpackBook(infile, outdir, epubver=epubver)
        epubs = glob.glob(os.path.join(outdir, "**", "*.epub"), recursive=True)
        if not epubs:
            raise RuntimeError("KindleUnpack produced no EPUB")
        with open(epubs[0], "rb") as f:
            return title, f.read()
