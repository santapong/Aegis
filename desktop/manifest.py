"""Generate build inputs from the current Aegis dependency declarations."""
import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def inputs(dest):
    packages = tomllib.loads((ROOT / "backend/uv.lock").read_text())["package"]
    # Some web pins predate security updates needed for offline import/PDF.
    # Only the desktop resolution moves these. The server lock stays intact.
    refreshed = {"fastapi", "starlette", "pydantic-settings", "python-multipart",
                 "weasyprint", "anyio", "brotli", "pillow", "certifi"}
    pinned = sorted({f"{p['name']}=={p['version']}" for p in packages
                     if "registry" in p["source"] and p["name"] not in refreshed})
    (dest / "constraints.txt").write_text("\n".join(pinned) + "\n")

    web = json.loads((ROOT / "frontend/package.json").read_text())
    deps = {k: v for k, v in web["dependencies"].items()
            if k not in {"next", "sharp", "@stripe/stripe-js"}}
    deps.update({k: v for k, v in web["devDependencies"].items()
                 if k in {"typescript", "@types/react", "@types/react-dom", "@types/node",
                          "tailwindcss", "@tailwindcss/postcss", "postcss"}})
    deps.update({"vite": "^7.3.0", "@fontsource-variable/plus-jakarta-sans": "^5",
                 "@fontsource/ibm-plex-sans-thai": "^5", "@fontsource-variable/jetbrains-mono": "^5"})
    manifest = dict(name="aegis-desktop-build", private=True, type="module", dependencies=deps)
    (dest / "package.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    import sys
    inputs(Path(sys.argv[1]))
