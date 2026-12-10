# Third-party notices

The HAL-1000 Windows build (`HAL-1000-windows-x64.zip`) bundles the components listed below.
HAL-1000 itself is MIT-licensed; see `LICENSE`. Each component keeps its own licence, and the
full text of each sits in the `licenses/` folder beside this file, both in the repository and
inside the zip.

Unless a version is given, the component is the one shipped with Python 3.14.3.

| Component | Where it is in the build | Licence | Licence text |
|---|---|---|---|
| Python | `python314.dll` | PSF License 2.0 | `licenses/PSF-2.0.txt` |
| Qt 6.12.1 (Core, Gui, Widgets), PySide6 6.12.1, Shiboken6 6.12.1 | `_internal/PySide6`, `_internal/shiboken6` | GNU Lesser General Public License v3 | `licenses/LGPL-3.0.txt` and `licenses/GPL-3.0.txt`, which it refers to |
| PyInstaller 6.22.3 bootloader | `HAL-1000.exe` | GNU GPL v2 or later, with PyInstaller's bootloader exception | `licenses/GPL-2.0-PyInstaller-bootloader.txt` |
| OpenSSL 3.0.18 | `libcrypto-3*.dll`, `libssl-3*.dll` | Apache License 2.0 | `licenses/Apache-2.0.txt` |
| libffi 8 | `libffi-8.dll` | MIT | `licenses/MIT-libffi.txt` |
| expat | `pyexpat.pyd` | MIT | `licenses/MIT-expat.txt` |
| zlib | linked into `python314.dll` | zlib licence | `licenses/zlib.txt` |
| bzip2 | `_bz2.pyd` | BSD-style | `licenses/bzip2.txt` |
| liblzma (XZ Utils) | `_lzma.pyd` | BSD Zero Clause Licence | `licenses/COPYING-xz.txt` |
| Zstandard | `_zstd.pyd` | BSD 3-Clause or GPL v2 | `licenses/BSD-zstd.txt` |
| libmpdec (mpdecimal) 4.0.0 | `_decimal.pyd` | BSD 2-Clause | https://www.bytereef.org/mpdecimal/ |
| Unicode Character Database | `unicodedata.pyd` | Unicode License v3 | `licenses/Unicode-3.0.txt` |
| Microsoft Visual C++ and Universal C runtimes | `VCRUNTIME140*.dll`, `ucrtbase.dll`, `api-ms-win-core-*.dll` | Microsoft Visual Studio redistributable terms | distributed unmodified |

The Qt libraries and PySide6 are loaded from their own files and are not modified: a compatible
build of the same libraries can be dropped into `_internal/PySide6` in place of the bundled one.

This file is a plain inventory of what the build contains. It is not legal advice.
