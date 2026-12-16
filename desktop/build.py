#!/usr/bin/python3
"""Build one Ubuntu 24.04 amd64 .deb in a new, executable staging directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from manifest import ROOT, inputs

NAME = "aegis-desktop"
APP = "dev.draveniq.Aegis"
VERSION = "0.1.0-6"
ROUTERS = set(("__init__ budgets calendar cashflow dashboard debts financial_ledger "
               "gantt investments notifications plans preferences reports savings_goals transactions trips views").split())
SERVICES = set(("__init__ ai_endpoints finance_reads money_activity money_ledger notification_service recurrence "
                "transaction_scope url_safety view_engine view_presets").split())


def run(*args, cwd=ROOT):
    subprocess.run(args, cwd=cwd, check=True)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def allowed_backend(p):
    if p.suffix != ".py" or p.name.startswith("."):
        return False
    sub = str(p.parent)
    if sub == "backend/app":
        return p.stem in {"__init__", "cache", "config", "database"}
    if sub == "backend/app/routers":
        return p.stem in ROUTERS
    if sub == "backend/app/services":
        return p.stem in SERVICES
    return sub in {"backend/app/models", "backend/app/schemas", "backend/app/services/cashflow",
                   "backend/alembic/versions"} or str(p) == "backend/alembic/env.py"


def sources():
    names = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--",
         "backend/app", "backend/alembic", "frontend/src", "desktop"], cwd=ROOT,
    ).decode().split("\0")
    for name in sorted(set(names) - {""}):
        p = Path(name)
        if any(part.startswith(".") for part in p.parts):
            continue
        if allowed_backend(p) or (p.parts[:2] == ("frontend", "src") and
                                  p.suffix in {".tsx", ".ts", ".json", ".css"}):
            yield p
        if p.parts[:2] == ("desktop", "ui") and p.suffix in {".tsx", ".ts", ".css"}:
            yield p
        if p.parts[:2] == ("desktop", "native") and p.suffix in {".py", ".html"}:
            yield p
    for name in ["frontend/public/brand/aegis-union-icon.svg", "frontend/public/brand/horizon-landscape.png",
                 "frontend/public/docs/example-cash-import.csv", "frontend/public/fonts/aegis-syne.woff2",
                 "frontend/public/fonts/OFL-Syne.txt", "frontend/package.json", "backend/uv.lock", "LICENSE",
                 "desktop/index.html", "desktop/tsconfig.json", "desktop/vite.config.mjs",
                 "desktop/package-lock.json", "desktop/requirements.in", "desktop/requirements.lock",
                 "desktop/build.py", "desktop/manifest.py", "desktop/SQLCipher-LICENSE.txt",
                 "desktop/" + APP + ".desktop"]:
        yield Path(name)


def copy(src, target):
    if src.is_symlink() or not src.is_file():
        raise ValueError(f"Missing or linked input: {src}")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, target)


def frontend_licenses(work, doc):
    notices = []
    for name, package in json.loads((work / "package-lock.json").read_text())["packages"].items():
        if not name or not (work / name).is_dir():
            continue
        notices.append(f"\n{name}  {package['version']}  {package.get('license', '')}\n")
        for path in sorted((work / name).glob("*")):
            if path.is_file() and path.name.lower().split(".")[0] in {"license", "licence", "notice", "copying"}:
                notices.append(path.read_text(errors="replace"))
    (doc / "frontend-notices.txt").write_text("\n".join(notices))


def compile_web(work, dest, doc, version):
    inputs(work)
    run("npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund",
        "--maxsockets=4", "--fetch-retries=1", "--fetch-timeout=20000", cwd=work)
    run("node", "node_modules/typescript/bin/tsc", "--pretty", "false", cwd=work)
    os.environ["AEGIS_PACKAGE_VERSION"] = version
    run("node", "node_modules/vite/bin/vite.js", "build", cwd=work)
    frontend_licenses(work, doc)
    (work / "dist").rename(dest)


def build(work, output, version):
    package = work / "package"
    dest = package / "usr/lib" / NAME
    doc = package / "usr/share/doc" / NAME
    client = work / "client"
    launcher = package / "usr/share/applications" / (APP + ".desktop")
    targets = {
        "LICENSE": doc / "copyright",
        # Bind the packaged routers to the unlocked vault. Never ship the
        # server authentication module or its network providers.
        "desktop/native/owner.py": dest / "backend/app/auth.py",
        "desktop/SQLCipher-LICENSE.txt": doc / "SQLCipher-LICENSE.txt",
        "desktop/" + APP + ".desktop": launcher,
        "frontend/public/brand/aegis-union-icon.svg":
            package / "usr/share/icons/hicolor/scalable/apps" / (APP + ".svg"),
        "frontend/public/brand/horizon-landscape.png": client / "public/horizon-landscape.png",
        "frontend/public/docs/example-cash-import.csv": client / "public/docs/example-cash-import.csv",
        "frontend/public/fonts/aegis-syne.woff2": client / "public/fonts/aegis-syne.woff2",
        "frontend/public/fonts/OFL-Syne.txt": doc / "OFL-Syne.txt",
    }
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    inventory = {p: digest(ROOT / p) for p in sources()}
    for p, sha in inventory.items():
        if str(p) in targets:
            target = targets[str(p)]
        elif p.parts[0] == "backend" and p.suffix == ".py":
            target = dest / p
        elif p.parts[:2] == ("desktop", "native"):
            target = dest / p.name
        elif p.parts[:2] == ("frontend", "src"):
            target = client / p.relative_to("frontend")
        elif p.parts[0] == "desktop" and p.suffix in {".ts", ".tsx", ".css", ".json", ".html", ".mjs"}:
            target = client / p.relative_to("desktop")
        else:
            continue
        copy(ROOT / p, target)
        if digest(target) != sha:
            raise RuntimeError(f"Source changed while copying: {p}")

    run("desktop-file-validate", launcher)
    compile_web(client, dest / "web", doc, version)
    vendor = dest / "vendor"
    run("uv", "pip", "install", "--no-config", "--no-progress", "--only-binary=:all:",
        "--python", "/usr/bin/python3", "--target", vendor, "--link-mode=copy",
        "--require-hashes", "-r", HERE / "requirements.lock", cwd=work)
    shutil.rmtree(vendor / "bin", ignore_errors=True)
    for path in sorted(vendor.rglob("*"), reverse=True):
        if path.is_dir() and path.name in {"__pycache__", "tests", "test"}:
            shutil.rmtree(path)
    (dest / "VERSION").write_text(version + "\n")
    (doc / "SOURCE.sha256").write_text(f"# working files at {revision}\n" + "".join(
        f"{sha}  {p}\n" for p, sha in inventory.items()))
    (package / "usr/bin").mkdir()
    (package / "usr/bin" / NAME).symlink_to("../lib/aegis-desktop/launch.py")
    for path in package.rglob("*"):
        if path.is_symlink():
            if path != package / "usr/bin" / NAME:
                raise RuntimeError(f"Unexpected package link: {path}")
            continue
        if path.name.startswith(".env") or path.suffix in {".db", ".sqlite", ".aegis", ".key", ".pyc", ".log"}:
            raise RuntimeError(f"Unexpected file: {path}")
        path.chmod(0o755 if path.is_dir() or path == dest / "launch.py" else 0o644)
    install_size = int(subprocess.check_output(["du", "-sk", package]).split()[0])
    control = package / "DEBIAN"
    control.mkdir()
    control.chmod(0o755)
    (control / "control").write_text(f"""Package: {NAME}
Version: {version}
Architecture: amd64
Maintainer: Aegis local builds <aegis@localhost>
Installed-Size: {install_size}
Section: utils
Priority: optional
Depends: python3 (>= 3.12), python3 (<< 3.13), python3-gi, gir1.2-gtk-4.0 (>= 4.10), gir1.2-webkit-6.0 (>= 2.44), gir1.2-soup-3.0, libpango-1.0-0, libpangoft2-1.0-0, libharfbuzz0b, libffi8, libstdc++6, libgcc-s1, libc6 (>= 2.38), zlib1g, tzdata, fonts-noto-core
Description: Aegis personal finance desktop application
 Manage transactions, budgets, goals, reports and cash planning in a
 private, encrypted offline vault. Built for Ubuntu 24.04 on amd64.
""")
    (control / "control").chmod(0o644)
    if inventory != {p: digest(ROOT / p) for p in sources()}:
        raise RuntimeError("Source changed during build. Reconcile before packaging.")
    filename = f"{NAME}_{version}_amd64.deb"
    artifact = work / filename
    run("dpkg-deb", "--root-owner-group", "--threads-max=2", "-Zxz", "-z4", "--build", package, artifact)
    output.mkdir(exist_ok=True, parents=True)
    with (output / filename).open("xb") as out, artifact.open("rb") as src:
        shutil.copyfileobj(src, out)
    print(digest(output / filename), filename)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--version", default=VERSION)
    args = parser.parse_args()
    if not re.fullmatch(r"\d+\.\d+\.\d+-\d+", args.version):
        parser.error("Use a numeric major.minor.patch-build version")
    if sys.version_info[:2] != (3, 12) or os.uname().machine != "x86_64":
        parser.error("Build with /usr/bin/python3 on Ubuntu 24.04 amd64")
    with tempfile.TemporaryDirectory(prefix="aegis-build-") as tmp:
        build(Path(tmp), args.output.absolute(), args.version)
