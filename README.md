# kindle2epub

Turn Amazon Kindle books (`.azw`, `.azw3`, `.mobi`, `.kfx`, `.kfx-zip`) into
DRM-free `.epub` files from the command line. No Calibre, no Kindle app, no GUI.

    kindle2epub book.azw                # -> "Book Title.epub"

Built on three open-source foundations, all GPL v3, vendored or fetched with
checksum verification:

- **Satsuoni's MSIXKFXArchiver** (from the
  [DeDRM_tools fork](https://github.com/Satsuoni/DeDRM_tools)) unlocks books
  from the *Microsoft Store Kindle app* — the only source of downloadable
  Kindle books since Amazon removed "Download & Transfer via USB" in
  February 2025.
- **jhowell's [KFX Input](https://www.mobileread.com/forums/showthread.php?t=291290)**
  library (`kfxlib`) converts KFX to EPUB.
- **[DeDRM_tools](https://github.com/noDRM/DeDRM_tools)** (`mobidedrm`,
  `kgenpids`, `alfcrypto`, `aescbc`) removes DRM from classic MOBI/AZW3, and
  **[KindleUnpack](https://github.com/kevinhendricks/KindleUnpack)** converts
  them to EPUB.

## Requirements

| Requirement | Details |
|---|---|
| **Python** | 3.8+ |
| **Windows + the Kindle app** | only for *unlocking* KFX books: the *Amazon Kindle: Reading App* from the Microsoft Store, signed in, with books downloaded. kindle2epub itself runs fine from WSL. |
| **A Kindle serial number** | only for classic MOBI/AZW3 books (see below) |

No Calibre. No Adobe Digital Editions. No GUI.

## Install

**With [pipx](https://pypa.github.io/pipx/)** (recommended) — one command,
an isolated environment, and `kindle2epub` is put on your `PATH`:

```sh
pipx install "git+https://github.com/jaltez/kindle2epub"
```

**From a checkout** (editable install, for hacking on the code):

```sh
git clone https://github.com/jaltez/kindle2epub
cd kindle2epub
python3 -m venv .venv
.venv/bin/pip install -e .
```

## Use

Convert a book (unlocked KFX book, decrypted `.kfx-zip`, plain KFX, or a
classic MOBI/AZW3 file):

```sh
kindle2epub book.azw
# -> writes "Book Title.epub" in the current directory

kindle2epub book.azw -o /path/to/output.epub
```

You can also pass a book *folder* (an `<ASIN>_EBOK` directory) instead of the
`.azw` file inside it.

### Unlocking KFX books from the Kindle app (one-time per batch)

Books downloaded by the Microsoft Store Kindle app use Amazon's latest KFX
DRM, which cannot be unlocked by file math alone — the app's own crypto
engine must do it. `kindle2epub` drives Satsuoni's GPL archiver to do exactly
that:

```sh
kindle2epub --setup -d "<kindle content folder>"
```

What happens:

1. The archiver is downloaded from the DeDRM_tools release and verified
   against two pinned SHA-256 checksums (zip and binary).
2. It runs over your Kindle content folder and produces, **next to each
   book**, `<name>.kfx-zip` with the DRM removed, plus `kindle2epub.k4i`
   (your account keyfile — back it up, see below).
3. From then on, `kindle2epub "<folder>/<name>_EBOK/<name>_EBOK.azw"` converts
   directly. If a decrypted copy is missing, kindle2epub tries to run the
   unlock step again automatically.

Run `--setup -d ...` again any time you download new books; already-unlocked
books are skipped.

**Important:** close the Amazon Kindle app completely before unlocking — it
holds the TPM-protected keys the archiver needs. kindle2epub checks for the
running app and tells you.

**Which content folder?** The folder where the Kindle app downloads your
books. You chose it when you first set up the app (check the app's settings);
it is the one containing one `<ASIN>_EBOK` subfolder per book. Common spots
are `Documents\My Kindle Content` or a custom folder such as a second drive.

### Classic MOBI/AZW3 books

These need a Kindle device serial number. Register it once:

```sh
kindle2epub --add-serial B0A0123456789012
kindle2epub oldbook.azw3
```

**Where to find the serial (16 letters/digits, usually starts with `B0`):**

- e-ink Kindles: **Settings → Device Options → Device Info** on the device,
  or the sticker on the back / the box.
- Register as many serials as you have devices — all are tried on each book.
- The book must have been issued to one of those devices (downloaded "for
  USB transfer" to it back when Amazon still offered that).

Unencrypted MOBI files (e.g. from Project Gutenberg) convert without any
serial.

## Troubleshooting

| Symptom | Fix |
|---|---|
| "the Amazon Kindle app is currently running" | Close it completely — including the tray/notification area — and re-run. |
| Archiver fails (exit code ≠ 0, no books unlocked) | (a) app wasn't fully closed, (b) app not signed in or no books downloaded — open a book in the app once, (c) app version newer than the pinned archiver — see below. |
| "archiver checksum mismatch" / corrupted download | Delete `~/.local/share/kindle2epub/krf_archiver/` and run `kindle2epub --setup` again. |
| Kindle app updated past **1.0.22920** | Grab the newest [DeDRM_tools release](https://github.com/Satsuoni/DeDRM_tools/releases), update `ARCHIVER_*` constants in `kindle2epub.py` (URL + two SHA-256 checksums + exe name). |
| "book uses the new KFX DRM voucher" | Run the unlock step: `kindle2epub --setup -d "<content folder>"`, then convert again. |
| MOBI: "no good pid" / decryption failed | Register the serial of the device the book was downloaded for: `kindle2epub --add-serial XXXX`. |
| Running from WSL | Works; pass the content folder as a WSL path (`/mnt/s/...`). The archiver runs through Windows interop automatically. |

## How it works

1. **Sniff** the input: DRMION (encrypted KFX), `CONT` (plain KFX), PalmDB
   (`BOOKMOBI`/`TEXtREAd`), or zip.
2. **Unlock**:
   - *Classic MOBI/AZW3*: Mobipocket DRM is removed in-process
     (`mobidedrm`) using PIDs derived from your device serial(s).
   - *KFX*: for older voucher envelopes, the voucher is unwrapped with
     pure-Python ADEPT-style math (`ion.py`). For the current envelope
     version the archiver produces decrypted containers, because the
     voucher is locked to the app's TPM-protected account secret.
3. **Convert**:
   - *KFX* → EPUB via `kfxlib` (full structural conversion: parts, CSS,
     fonts, images, TOC, fixed layouts).
   - *MOBI/AZW3* → EPUB via KindleUnpack (KF8 preferred).

## Back up your keyfile

`kindle2epub.k4i` (written next to your books by the unlock step) contains your
account DSN and secrets. Treat it like a password: keep a backup, never
publish it. Books you have already unlocked keep working without it, but new
downloads need it or a fresh `--setup` run with the app installed and signed
in.

## Limitations

- **KFX unlocking needs Windows** with the Microsoft Store Kindle app. The
  conversion itself runs anywhere.
- Print Replica books convert to fixed-layout EPUB; heavy-graphics titles may
  render imperfectly.
- Topaz (TPZ/AZW1) and dictionary/notebook KFX variants are not supported.

## Files

| Path | Purpose |
|------|---------|
| `kindle2epub.py` | Entry point — the `kindle2epub` CLI |
| `kindle2epub_lib/kfxlib/` | KFX Input conversion library by jhowell (vendored, GPL-3.0) |
| `kindle2epub_lib/kindleunpack/` | MOBI/AZW3 unpacker by Kevin Hendricks (vendored, GPL-3.0) |
| `kindle2epub_lib/ion.py`, `kfxtables.py` | KFX DRM voucher code from Satsuoni's DeDRM fork (vendored, GPL-3.0) |
| `kindle2epub_lib/mobidedrm.py` + friends | MOBI DRM removal from DeDRM_tools (vendored, GPL-3.0) |
| `kindle2epub_lib/mobitools.py` | MOBI/AZW3 → EPUB glue |
| `pyproject.toml` | Project metadata + dependencies |
| `LICENSE` | GPL-3.0-or-later |

State (archiver, serials, content-dir marker) lives in `$XDG_DATA_HOME/kindle2epub/`
(`~/.local/share/kindle2epub/` if unset). The archiver also creates a temporary
`C:\Data` staging folder on Windows; it can be deleted.

## Attribution

The DRM and conversion heavy lifting in this project is entirely the work of
the DeDRM community: **Satsuoni** (MSIXKFXArchiver, KFX V10024 research),
**jhowell** (KFX Input, all KFX format knowledge), **Apprentice Alf, Harper,
Sakuya, The Dark Reverser et al.** (DeDRM_tools, mobidedrm), and **Kevin
Hendricks** (KindleUnpack). This repo wires their GPL-3.0 code into a
standalone CLI, in the same spirit as my
[acsm2epub](https://github.com/jaltez/acsm2epub).

## Legal

This software is free under GPL-3.0-or-later. It is not approved by Amazon.

Removing DRM may be restricted in your jurisdiction. Use this only for
interoperability with eBooks you have legitimately acquired.
