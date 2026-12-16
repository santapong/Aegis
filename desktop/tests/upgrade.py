"""Synthetic direct upgrade in an isolated dpkg root, never the workstation database.

Use only locally built Aegis .debs. This check does not install dependencies
or emulate a fresh operating system. It uses the host's package status.
"""
from datetime import date
from pathlib import Path
import hashlib
from difflib import unified_diff
import json
import os
import shutil
import subprocess
import sys
import tempfile

KEY = "Local synthetic upgrade rehearsal"
PACKAGE = "aegis-desktop"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stage(prefix, deb):
    assert subprocess.check_output(["dpkg-deb", "-f", deb, "Package"], text=True).strip() == PACKAGE
    info = prefix.parent / deb.stem
    subprocess.run(["dpkg-deb", "-e", deb, info], check=True)
    assert set(p.name for p in info.iterdir()) == {"control"}
    dpkg(prefix, "--install", deb)
    launcher = prefix / "usr/bin/aegis-desktop"
    version = subprocess.check_output([launcher, "--version"], text=True).strip()
    assert version.split()[-1] == subprocess.check_output(
        ["dpkg-deb", "-f", deb, "Version"], text=True).strip()
    subprocess.run(["desktop-file-validate", prefix / "usr/share/applications/dev.draveniq.Aegis.desktop"], check=True)
    print("Isolated dpkg install", version, sha(deb))


def dpkg(prefix, action, package):
    cmd = ["fakeroot", "--", "dpkg", "--root=" + str(prefix), "--log=" + str(prefix.parent / "dpkg.log"),
           "--no-triggers", action, str(package)]
    result = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        print(result.stdout[-1300:], file=sys.stderr)
        result.check_returncode()


def app_work(directory, create):
    root = directory / "stage/usr/lib/aegis-desktop"
    sys.path[:0] = [str(root / name) for name in ("vendor", "backend", "")]
    from service import Desktop
    app = Desktop(root, directory / "data")

    def call(path, data=None):
        r = app.handle("POST" if data else "GET", path, json.dumps(data).encode(), "application/json")
        assert r.status in (200, 201), (path, r.status)
        return json.loads(r.body)
    try:
        if create:
            app.vault.create(KEY)
            today = date.today().isoformat()
            tag = call("/api/tags/", {"name": "commute", "color": "#124526"})
            call("/api/transactions/", dict(amount=871.50, type="expense", date=today,
                                            category="travel", description="รถไฟ", tag_ids=[tag["id"]]))
            call("/api/budgets/", dict(amount=982.30, name="Travel", category="travel",
                                       period_start=today, period_end=today))
            call("/api/savings-goals/", dict(name="Lease", target_amount=4000, current_amount=500))
        else:
            app.vault.unlock(KEY)
        state = {"owner": app.vault.user}
        for section in ("transactions/", "budgets/", "savings-goals/", "preferences", "views", "tags/"):
            state[section] = call("/api/" + section)
        if create:
            assert state["transactions/"][0]["tags"][0]["id"] == tag["id"]
            assert state["transactions/"][0]["amount"] == 871.5
            app.vault.backup(directory / "before.aegis")
            (directory / "before.json").write_text(json.dumps(state))
        else:
            original = json.loads((directory / "before.json").read_text())
            if original != state:
                # The only inputs here are this test's generated data.
                diff = unified_diff(json.dumps(original, indent=2, sort_keys=True).splitlines(),
                                    json.dumps(state, indent=2, sort_keys=True).splitlines(),
                                    fromfile="before", tofile="reopened", lineterm="")
                print("\n".join(diff), file=sys.stderr)
            assert original == state
    finally:
        app.close()


def run(old, new):
    assert os.getuid() != 0 and __debug__
    with tempfile.TemporaryDirectory(prefix="aegis-upgrade-") as td:
        directory = Path(td).resolve()
        prefix = directory / "stage"
        lib = prefix / "var/lib/dpkg"
        for part in ["info", "updates", "triggers", "parts"]:
            (lib / part).mkdir(parents=True)
        # The private DB contains package state only. No existing system paths
        # or live services are mounted in the test prefix.
        shutil.copyfile("/var/lib/dpkg/status", lib / "status")
        script = [sys.executable, "-IB", str(Path(__file__).resolve()), "--fixture", str(directory)]
        stage(prefix, old)
        subprocess.run([*script, "create"], check=True, timeout=30)
        vault = directory / "data/personal.aegis"
        before = sha(vault)
        assert before == sha(directory / "before.aegis")
        stage(prefix, new)
        assert before == sha(vault)
        subprocess.run([*script, "verify"], check=True, timeout=30)
        print("PASS upgrade, encrypted bytes before reopening and exact records after reopening")
        dpkg(prefix, "--remove", PACKAGE)
        assert not (prefix / "usr/bin/aegis-desktop").exists() and vault.is_file()
        # Install a clean copy of the target over a retained profile.
        info = directory / new.stem
        (info / "control").unlink()
        info.rmdir()
        stage(prefix, new)
        subprocess.run([*script, "verify"], check=True, timeout=30)
        print("PASS remove, reinstall and profile readback")


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "--fixture":
        directory = Path(sys.argv[2]).resolve(strict=True)
        assert directory.name.startswith("aegis-upgrade-") and __debug__
        app_work(directory, sys.argv[3] == "create")
    else:
        run(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve(strict=True))
