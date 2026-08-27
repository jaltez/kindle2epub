#!/usr/bin/env python3
# SPDX-FileCopyrightText: (c) 2026 jaltez (https://github.com/jaltez)
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Standalone Amazon Kindle book (AZW / AZW3 / MOBI / KFX) to DRM-free EPUB converter.
# No Calibre, no Kindle app UI, no GUI.
#
# Decryption of modern (voucher-based) KFX books delegates to Satsuoni's
# MSIXKFXArchiver (GPL v3), the open-source archiver maintained in the
# DeDRM_tools fork, because the V10024 voucher envelope cannot be unlocked
# with the public voucher math alone. The archiver is fetched once, checksum
# verified, and run by `kindle2epub --setup`.
#
# KFX -> EPUB conversion uses jhowell's KFX Input plugin library (kfxlib,
# GPL v3), vendored verbatim in kindle2epub_lib/kfxlib.
#
# MOBI/AZW3 DRM removal is from DeDRM_tools (mobidedrm.py, GPL v3),
# vendored verbatim in kindle2epub_lib/.

"""Convert Amazon Kindle books (.azw, .azw3, .mobi, .kfx, .kfx-zip) to DRM-free EPUB.

Usage:
    kindle2epub book.azw                # -> "Book Title.epub" in the current directory
    kindle2epub book.azw -o out.epub
    kindle2epub --setup                 # one-time: download the KFX DRM archiver
    kindle2epub --setup -d "C:/Users/you/Documents/My Kindle Content"   # + extract keys & decrypt
"""

import argparse
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

DRMION = b"\xeaDRMION\xee"
CONT = b"CONT"
ZIP_SIG = b"PK\x03\x04"
BOOKMOBI = b"BOOKMOBI"
TEXtREAd = b"TEXtREAd"


ARCHIVER_RELEASE = "v10.0.30"
ARCHIVER_RELEASE_URL = (
    "https://github.com/Satsuoni/DeDRM_tools/releases/download/"
    + ARCHIVER_RELEASE + "/DeDRM_tools.zip")
ARCHIVER_ZIP_SHA256 = "980bfc17715b998afc5995d6a308e5998681a3ad1a59fa6dd97ab6c414d8f0d6"
ARCHIVER_EXE_SHA256 = "c1dcb811ee55cd07583fd9f588ed28a84a01a3274c4b70a287af727470965ceb"
ARCHIVER_EXE_NAME = "MSIXKFXArchiverMobi1_22920.exe"


class ToolError(Exception):
    pass


def _log(msg):
    print(msg, file=sys.stderr)


def _state_dir():
    base = os.environ.get("XDG_DATA_HOME")
    if not base:
        base = os.path.join(os.path.expanduser("~"), ".local", "share")
    d = os.path.join(base, "kindle2epub")
    os.makedirs(d, exist_ok=True)
    return d


_STATE = _state_dir()


def _kindle_app_running():
    """True if the Amazon Kindle Windows app is currently running."""
    try:
        out = subprocess.check_output(
            ["tasklist.exe", "/FI", "IMAGENAME eq Kindle.exe"],
            stderr=subprocess.DEVNULL, timeout=30).decode("utf-8", "replace")
        return "Kindle.exe" in out
    except (OSError, subprocess.SubprocessError):
        return False  # not on Windows / tool unavailable: cannot tell


def _sniff(path):
    """Return one of: kfx-drm, kfx, kfx-zip, mobi, unknown."""
    if not os.path.isfile(path):
        raise ToolError("input file not found: %s" % path)
    try:
        with open(path, "rb") as f:
            head = f.read(80)
    except OSError:
        raise ToolError("cannot read %s" % path)
    if head[:8] == DRMION:
        return "kfx-drm"
    if head[:4] == CONT:
        return "kfx"
    if head[:4] == ZIP_SIG:
        return "kfx-zip"
    if head[0x3C:0x3C + 8] == BOOKMOBI or head[0x3C:0x3C + 8] == TEXtREAd:
        return "mobi"
    return "unknown"


def _sanitize_filename(name):
    name = re.sub(r'[\\/:*?"<>|]', "_", name or "").strip()
    return name or "book"


# ---------------------------------------------------------------------------
# KFX path
# ---------------------------------------------------------------------------

def _archiver_exe():
    return os.path.join(_STATE, "krf_archiver", ARCHIVER_EXE_NAME)


def _archiver_available():
    p = _archiver_exe()
    if not os.path.isfile(p):
        return False
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest() == ARCHIVER_EXE_SHA256


def setup_archiver(content_dir=None, force=False):
    """Download (once) and verify the KRF archiver; optionally run it."""
    exe = _archiver_exe()
    if not _archiver_available() or force:
        if os.path.isfile(exe) and not force:
            _log(">> Archiver checksum mismatch - re-downloading.")
        _log(">> Downloading KFX DRM archiver %s ..." % ARCHIVER_RELEASE)
        tmpdir = tempfile.mkdtemp(prefix="kindle2epub-")
        zippath = os.path.join(tmpdir, "DeDRM_tools.zip")
        try:
            urllib.request.urlretrieve(ARCHIVER_RELEASE_URL, zippath)
            with open(zippath, "rb") as f:
                if hashlib.sha256(f.read()).hexdigest() != ARCHIVER_ZIP_SHA256:
                    raise ToolError("DeDRM_tools.zip checksum mismatch - aborting")
            with zipfile.ZipFile(zippath) as zf:
                zf.extract(ARCHIVER_EXE_NAME, tmpdir)
            src = os.path.join(tmpdir, ARCHIVER_EXE_NAME)
            with open(src, "rb") as f:
                if hashlib.sha256(f.read()).hexdigest() != ARCHIVER_EXE_SHA256:
                    raise ToolError("archiver exe checksum mismatch - aborting")
            os.makedirs(os.path.dirname(exe), exist_ok=True)
            shutil.copyfile(src, exe)
            _log(">> Archiver installed and verified.")
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
    if content_dir:
        run_archiver(content_dir)
    return 0


def _winpath(p):
    """Translate a WSL path to a Windows path when running under WSL."""
    try:
        out = subprocess.check_output(["wslpath", "-w", p],
                                      stderr=subprocess.DEVNULL).decode().strip()
        if out:
            return out
    except (OSError, subprocess.CalledProcessError):
        pass
    return p.replace("/", "\\")


def _win_cwd():
    """A Windows-accessible directory to run the archiver from (WSL-safe)."""
    for base in ("/mnt/c/Users", "/mnt/c"):
        if os.path.isdir(base):
            return base
    return None


def run_archiver(content_dir):
    """Run the KRF archiver over a Kindle content folder.

    The archiver is a Windows binary; on WSL it runs through interop and its
    outputs land next to the books: <name>.kfx-zip (DRM-free) and
    kindle2epub.k4i (account keyfile, reusable).
    """
    exe = _archiver_exe()
    if not _archiver_available():
        _log(">> Archiver missing or corrupted - downloading it again.")
        setup_archiver()
        if not _archiver_available():
            raise ToolError(
                "could not install the KFX DRM archiver. Check your internet "
                "connection and re-run `kindle2epub --setup`.")
    if not os.path.isdir(content_dir):
        raise ToolError(
            "content directory not found: %s\n"
            "This is the folder the Kindle app downloads your books to - it "
            "contains one <ASIN>_EBOK subfolder per book. In the Kindle app "
            "check Settings to see where it stores content." % content_dir)
    if _kindle_app_running():
        raise ToolError(
            "the Amazon Kindle app is currently running and holds the "
            "TPM-protected keys.\nClose it completely (also check the "
            "notification area / tray) and run this command again.")
    content_w = _winpath(os.path.abspath(content_dir))
    k4i = os.path.join(content_dir, "kindle2epub.k4i")
    k4i_w = _winpath(k4i)
    cwd = _win_cwd()
    _log(">> Decrypting Kindle books in %s ..." % content_dir)
    _log(">> (Make sure the Amazon Kindle app is closed.)")
    _log(">> Unlocking books (this can take a minute per book)...")
    rc = subprocess.call([exe, content_w, content_w, k4i_w],
                         cwd=cwd,
                         stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    produced = [f for f in os.listdir(content_dir) if f.endswith(".kfx-zip")]
    if rc != 0 and not produced:
        raise ToolError(
            "the KFX DRM archiver failed (exit code %d).\n"
            "Common causes:\n"
            "  - The Kindle app version no longer matches the pinned archiver\n"
            "    (supported: Amazon Kindle 1.0.22920). Update the pinned release "
            "and checksums in kindle2epub.py from https://github.com/Satsuoni/DeDRM_tools/releases\n"
            "  - The Kindle app is not signed in, or has no downloaded books.\n"
            "  - The app was running after all (it must be fully closed)." % rc)
    if not produced:
        raise ToolError(
            "the archiver ran but produced no decrypted books.\n"
            "Make sure the Kindle app is signed in and the books are fully "
            "downloaded (open one in the app once), then re-run.")
    _log(">> Unlocked %d book(s)." % len(produced))
    with open(os.path.join(_STATE, "contentdir"), "w") as f:
        f.write(os.path.abspath(content_dir) + "\n")
    return content_dir


def _auto_unlock(book_path):
    """Fallback: run the unlock step automatically when possible.

    Returns the path of the decrypted kfx-zip, or None.
    """
    marker = os.path.join(_STATE, "contentdir")
    content = None
    if os.path.isfile(marker):
        with open(marker) as f:
            content = f.read().strip()
    folder = os.path.dirname(os.path.abspath(book_path))
    parent = os.path.dirname(folder)
    for cand in (parent if parent != folder else None, content):
        if not cand or not os.path.isdir(cand):
            continue
        if not _archiver_available():
            continue
        _log(">> No decrypted copy found - running the unlock step...")
        try:
            run_archiver(cand)
        except ToolError as e:
            _log(">> Unlock step failed: %s" % e)
            continue
        return _find_decrypted_zip(book_path)
    return None


def _find_decrypted_zip(book_path):
    """Locate the decrypted kfx-zip produced for a book, if any."""
    folder = os.path.dirname(os.path.abspath(book_path))
    base = os.path.splitext(os.path.basename(book_path))[0]
    candidates = [
        os.path.join(folder, base + ".kfx-zip"),
        os.path.join(os.path.dirname(folder), base + ".kfx-zip"),
        os.path.join(_STATE, "decrypted", base + ".kfx-zip"),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return None


def _voucher_math_key(voucher_path):
    """Try to unlock a DRM voucher with pure-Python math (older envelopes).

    Returns the 16-byte book key or None.
    """
    from kindle2epub_lib import ion as dion
    k4i = _locate_k4i()
    serials = _load_serials()
    secrets = _load_k4i_secrets(k4i)
    dsn = None
    if k4i:
        import json
        try:
            with open(k4i) as f:
                d = json.load(f)
            dsn = d.get("DSN_clear")
        except (ValueError, OSError):
            pass
    pids = list(serials)
    for sec in secrets:
        if dsn:
            pids.append(dsn + sec)
        for s in serials:
            pids.append(s + sec)
    for pid in pids:
        try:
            with open(voucher_path, "rb") as f:
                data = f.read()
            v = dion.DrmIonVoucher(io.BytesIO(data), pid[:32], pid[32:])
            v.parse()
            v.decryptvoucher()
            if v.secretkey:
                return v.secretkey
        except Exception:
            continue
    return None


def _decrypt_drmion(book_path, voucher_path, key, resources):
    """Decrypt a DRMION container (Envelope@2.0, AES-128-CBC + LZMA pages).

    Returns the plaintext CONT container bytes.
    """
    import lzma
    from kindle2epub_lib import ion as dion
    from Cryptodome.Cipher import AES
    from Cryptodome.Util.Padding import unpad

    with open(book_path, "rb") as f:
        data = f.read()
    if data[:8] != DRMION:
        raise ToolError("not a DRMION file")
    parser = dion.BinaryIonParser(io.BytesIO(data[8:]))
    dion.addprottable(parser)
    out = io.BytesIO()
    try:
        while parser.hasnext():
            t = parser.next()
            if t != 0xB:
                continue
            tn = parser.gettypename()
            if "Envelope" not in tn or "Index" in tn:
                continue
            parser.stepin()
            while parser.hasnext():
                parser.next()
                tn2 = parser.gettypename()
                if "EncryptedPage" not in tn2:
                    continue
                parser.stepin()
                ct = iv = None
                while parser.hasnext():
                    parser.next()
                    if parser.getfieldname() == "cipher_text":
                        ct = parser.lobvalue()
                    elif parser.getfieldname() == "cipher_iv":
                        iv = parser.lobvalue()
                parser.stepout()
                if ct and iv:
                    msg = unpad(AES.new(key[:16], AES.MODE_CBC, iv[:16]).decrypt(ct), 16)
                    if msg[0] == 0:
                        msg = lzma.LZMADecompressor(
                            format=lzma.FORMAT_ALONE).decompress(msg[1:])
                    out.write(msg)
            parser.stepout()
    except Exception as e:
        # trailing bytes after enddoc are not ION; that is expected
        if "readtypeid" not in str(e):
            raise
    return out.getvalue()


def _epub_title(epub_bytes):
    try:
        with zipfile.ZipFile(io.BytesIO(epub_bytes)) as zf:
            for n in zf.namelist():
                if n.endswith(".opf"):
                    text = zf.read(n).decode("utf-8", "replace")
                    m = re.search(r"<dc:title[^>]*>([^<]+)</dc:title>", text)
                    if m:
                        return m.group(1).strip()
    except (zipfile.BadZipFile, OSError):
        pass
    return None


def _convert_kfx(path, out_epub):
    from kindle2epub_lib.kfxlib.yj_book import YJ_Book

    book = YJ_Book(path)
    data = book.convert_to_epub()
    with open(out_epub, "wb") as f:
        f.write(data)
    return _epub_title(data)


def convert_kfx_book(book_path, out_epub):
    kind = _sniff(book_path)
    if kind == "kfx-zip":
        return _convert_kfx(book_path, out_epub)

    folder = os.path.dirname(os.path.abspath(book_path))
    if kind == "kfx-drm":
        # find the voucher
        vouchers = [f for f in os.listdir(folder) if f.endswith(".voucher")]
        voucher_path = os.path.join(folder, vouchers[0]) if vouchers else None
        key = voucher_path and _voucher_math_key(voucher_path)
        if not key:
            # voucher math failed (new V10024 envelopes): need the archiver
            dec = _find_decrypted_zip(book_path)
            if not dec:
                dec = _auto_unlock(book_path)
            if not dec:
                raise ToolError(
                    "book uses the new KFX DRM voucher, which requires the "
                    "one-time unlock step.\n"
                    "Close the Amazon Kindle app and run:\n"
                    "  kindle2epub --setup -d \"%s\"\n"
                    "then convert again." % os.path.dirname(folder))
            _log(">> Using decrypted copy from the unlock step.")
            return _convert_kfx(dec, out_epub)
        # pure-Python path: decrypt the main container, then convert the folder
        tmp = tempfile.mkdtemp(prefix="kindle2epub-")
        try:
            base = os.path.splitext(os.path.basename(book_path))[0]
            plain = _decrypt_drmion(book_path, voucher_path, key, None)
            plain_path = os.path.join(tmp, base + ".azw")
            with open(plain_path, "wb") as f:
                f.write(plain)
            for fn in os.listdir(folder):
                if fn.endswith(".res"):
                    shutil.copyfile(os.path.join(folder, fn),
                                    os.path.join(tmp, fn))
                elif fn.endswith(".azw.md"):
                    md = _decrypt_drmion(os.path.join(folder, fn),
                                         voucher_path, key, None)
                    with open(os.path.join(tmp, fn), "wb") as f:
                        f.write(md)
            return _convert_kfx(tmp, out_epub)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    if kind == "kfx":
        # plain container(s): convert the folder
        return _convert_kfx(folder, out_epub)

    raise ToolError("not a KFX book: %s" % book_path)


# ---------------------------------------------------------------------------
# MOBI / AZW3 path
# ---------------------------------------------------------------------------

def _load_serials():
    p = os.path.join(_STATE, "kindle.serials")
    if os.path.isfile(p):
        with open(p) as f:
            return [ln.strip() for ln in f if ln.strip()]
    return []


def _load_k4i_secrets(k4i):
    secrets = []
    if k4i and os.path.isfile(k4i):
        import json
        try:
            with open(k4i) as f:
                d = json.load(f)
            for k in ("kindle.account.tokens", "kindle.account.secrets"):
                v = d.get(k)
                if isinstance(v, str):
                    try:
                        v = bytes.fromhex(v).decode("ascii", "replace")
                    except ValueError:
                        pass
                    if v:
                        secrets.append(v)
                elif isinstance(v, list):
                    for item in v:
                        try:
                            item = bytes.fromhex(item).decode("ascii", "replace")
                        except ValueError:
                            pass
                        if item:
                            secrets.append(item)
            for k in ("kindle.account.new_secrets",
                      "kindle.account.clear_old_secrets"):
                v = d.get(k) or []
                secrets.extend(v)
        except (ValueError, OSError):
            pass
    return secrets


def _locate_k4i():
    for p in (os.path.join(_STATE, "decrypted", "kindle.k4i"),
              os.path.join(_STATE, "kindle.k4i")):
        if os.path.isfile(p):
            return p
    marker = os.path.join(_STATE, "contentdir")
    if os.path.isfile(marker):
        with open(marker) as f:
            content = f.read().strip()
        if content:
            p = os.path.join(content, "kindle2epub.k4i")
            if os.path.isfile(p):
                return p
    return None


def _mobi_exth_tokens(data):
    """Extract (rec209, token) from a MOBI byte string (EXTH 209/205)."""
    import struct
    rec0_off, _ = struct.unpack(">II", data[78:86])
    rec0 = data[rec0_off:]
    if rec0[16:20] != b"MOBI":
        return None, None
    hlen = struct.unpack(">I", rec0[20:24])[0]
    if hlen <= 0x80:
        return None, None
    flags = struct.unpack(">I", rec0[0x10 + 0x80:0x10 + 0x84])[0]
    if not flags & 0x40:
        return None, None
    pos = rec0.find(b"EXTH", 0x10)
    if pos < 0:
        return None, None
    cnt = struct.unpack(">I", rec0[pos + 8:pos + 12])[0]
    rec209 = token = None
    p = pos + 12
    for _ in range(cnt):
        etype, elen = struct.unpack(">II", rec0[p:p + 8])
        val = rec0[p + 8:p + elen]
        if etype == 209:
            rec209 = val
        elif etype == 205:
            token = val
        p += elen
    return rec209, token


def _mobi_pids(book_path):
    """Build the pid list for a MOBI book from registered serials."""
    from kindle2epub_lib import kgenpids

    with open(book_path, "rb") as f:
        data = f.read()
    rec209, token = _mobi_exth_tokens(data)
    pids = []
    for serial in _load_serials():
        try:
            pids.extend(kgenpids.getKindlePids(rec209, token, serial))
        except Exception:
            pids.append(serial)
    return pids


def convert_mobi_book(book_path, out_epub):
    from kindle2epub_lib import mobidedrm
    from kindle2epub_lib.mobitools import mobi_to_epub

    pids = _mobi_pids(book_path)
    try:
        data = mobidedrm.getUnencryptedBook(book_path, pids)
    except mobidedrm.DrmException as e:
        raise ToolError(
            "MOBI decryption failed: %s\n"
            "Add your Kindle serial(s) to %s/kindle.serials (one per line) "
            "or run `kindle2epub --add-serial XXXX` and retry." % (e, _STATE))
    title, epub = mobi_to_epub(data)
    with open(out_epub, "wb") as f:
        f.write(epub)
    return title


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _write_output(book_path, convert_fn, output):
    """Run a conversion; with no explicit output, name the file by book title.

    Returns the output path.
    """
    if output:
        convert_fn(book_path, output)
        return output
    tmp = tempfile.mkdtemp(prefix="kindle2epub-")
    tmp_out = os.path.join(tmp, "out.epub")
    title = convert_fn(book_path, tmp_out)
    out = os.path.join(os.getcwd(),
                       _sanitize_filename(title or "book") + ".epub")
    shutil.move(tmp_out, out)
    shutil.rmtree(tmp, ignore_errors=True)
    return out


def _dispatch_kfx(book, output):
    return _write_output(book, convert_kfx_book, output)


def _dispatch_mobi(book, output):
    return _write_output(book, convert_mobi_book, output)


def _main_impl():
    parser = argparse.ArgumentParser(
        prog="kindle2epub",
        description="Convert Amazon Kindle books (AZW/AZW3/MOBI/KFX) to DRM-free EPUB.",
        epilog="No Calibre, no Kindle app, no GUI.")
    parser.add_argument("book", nargs="?", help="input book file or book folder")
    parser.add_argument("-o", "--output", help="output .epub path")
    parser.add_argument("--setup", action="store_true",
                        help="download the KFX DRM archiver (one-time); "
                             "with -d, also unlock your books")
    parser.add_argument("-d", "--content-dir",
                        help="Kindle content folder (with --setup)")
    parser.add_argument("--add-serial", metavar="SERIAL",
                        help="register a Kindle device serial for MOBI/AZW3 books")
    args = parser.parse_args()

    if args.add_serial:
        serial = args.add_serial.strip().upper()
        if len(serial) != 16 or not re.match(r"^[A-Z0-9]+$", serial):
            raise ToolError(
                "that does not look like a Kindle serial: expected 16 "
                "letters/digits, e.g. B0A0123456789012. Find it on the back "
                "of the device or in Settings > Device Info.")
        p = os.path.join(_STATE, "kindle.serials")
        serials = _load_serials()
        if serial not in serials:
            with open(p, "a") as f:
                f.write(serial + "\n")
            _log(">> Registered serial %s" % serial)
        else:
            _log(">> Serial %s was already registered." % serial)
        return 0

    if args.setup:
        rc = setup_archiver(args.content_dir)
        if not args.content_dir:
            _log(">> Archiver ready. Next, unlock your books (Kindle app closed):")
            _log(">>   kindle2epub --setup -d \"<kindle content folder>\"")
        return rc

    if not args.book:
        parser.print_help()
        return 1

    book = args.book
    if os.path.isdir(book):
        azws = [os.path.join(book, f) for f in sorted(os.listdir(book))
                if f.lower().endswith(".azw")]
        if not azws:
            raise ToolError(
                "no .azw file found in %s\n"
                "Pass the book file itself, its <ASIN>_EBOK folder, or run "
                "`kindle2epub --setup -d <content folder>` first." % book)
        book = azws[0]

    kind = _sniff(book)
    try:
        if kind in ("kfx", "kfx-drm", "kfx-zip"):
            out = _dispatch_kfx(book, args.output)
        elif kind == "mobi":
            out = _dispatch_mobi(book, args.output)
        else:
            raise ToolError(
                "unrecognized book format (expected AZW/AZW3/MOBI/KFX). "
                "Got header bytes: %r" % open(book, "rb").read(8))
    except ToolError:
        raise
    except Exception as e:
        raise ToolError("conversion of %s failed: %s" % (book, e))

    _log(">> Wrote: " + out)
    return 0


def main():
    try:
        return _main_impl()
    except ToolError as e:
        _log("error: %s" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
