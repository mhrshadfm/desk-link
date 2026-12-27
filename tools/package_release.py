"""Packs release/ into the files attached to a GitHub Release:
Desk-Link-PC-v<version>.zip (with all license texts), Desk-Link-v<version>.apk and SHA256SUMS.txt.
Run it after tools/build_pc.ps1 and android/build_apk.ps1, with the same Python."""
import hashlib
import importlib.metadata as md
import os
import re
import shutil
import sys
import zipfile

from PyInstaller.archive.readers import CArchiveReader

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "release", "DeskLink-PC")
OUT = os.path.join(ROOT, "release", "github")
VERSION = re.search(r'VERSION = "([^"]+)"', open(os.path.join(ROOT, "pc", "config.py"), encoding="utf-8").read()).group(1)
SKIP = re.compile(r"opencv_videoio_ffmpeg.*\.dll$")  # video files only; Desk Link never opens any


def bundled_packages():
    """Python packages PyInstaller put into the app, so each one's license can go along."""
    names = {n.split(".")[0] for n in os.listdir(os.path.join(APP, "_internal"))}
    exe = CArchiveReader(os.path.join(APP, "DeskLink.exe"))
    for n in exe.toc:
        if n.endswith(".pyz"):
            names |= {m.split(".")[0] for m in exe.open_embedded_archive(n).toc}
    owners = md.packages_distributions()
    return sorted({d for n in names for d in owners.get(n, [])} | {"pyinstaller", "pywin32"}, key=str.lower)


def license_files(dist):
    for f in md.files(dist) or []:
        name = str(f).replace("\\", "/")
        if re.search(r"(?i)(licen[sc]e|copying|notice)[^/]*$", name) and not name.endswith((".py", ".pyc")):
            path = f.locate()
            if os.path.isfile(path):
                yield name.split("dist-info/")[-1].split("licenses/")[-1].replace("../", ""), path


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(OUT)
    pc = os.path.join(OUT, "Desk-Link-PC-v%s.zip" % VERSION)
    missing = []
    with zipfile.ZipFile(pc, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for folder, _, files in os.walk(APP):
            for f in files:
                p = os.path.join(folder, f)
                if not SKIP.search(f):
                    z.write(p, "Desk-Link-PC/" + os.path.relpath(p, APP).replace(os.sep, "/"))
        for f in ("LICENSE", "THIRD-PARTY-NOTICES.md"):
            z.write(os.path.join(ROOT, f), "Desk-Link-PC/" + f)
        z.write(os.path.join(sys.base_prefix, "LICENSE.txt"), "Desk-Link-PC/licenses/Python/LICENSE.txt")
        for d in bundled_packages():
            found = dict(license_files(d))
            for name, path in found.items():
                z.write(path, "Desk-Link-PC/licenses/%s/%s" % (d, name))
            if not found:
                missing.append(d)
    apk = os.path.join(OUT, "Desk-Link-v%s.apk" % VERSION)
    shutil.copyfile(os.path.join(ROOT, "release", "DeskLink.apk"), apk)
    with open(os.path.join(OUT, "SHA256SUMS.txt"), "w", encoding="ascii", newline="\n") as out:
        for p in (pc, apk):
            with open(p, "rb") as f:
                digest = hashlib.file_digest(f, "sha256").hexdigest()
            out.write("%s  %s\n" % (digest, os.path.basename(p)))
            print("%s  %.1f MB" % (os.path.basename(p), os.path.getsize(p) / 1048576))
    print("No license file found for:", ", ".join(missing) or "none (all included)")


if __name__ == "__main__":
    main()
