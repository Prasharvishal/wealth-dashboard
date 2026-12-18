"""Create a Cloudflare module containing only public PWA assets."""

from base64 import b64encode
import json
from pathlib import Path

from icons import icon

ROOT = Path(__file__).resolve().parent
TYPES = {
    "manifest.webmanifest": "application/manifest+json",
    "sw.js": "application/javascript",
    "install.js": "application/javascript",
    "install.css": "text/css",
    "offline.html": "text/html",
}


def build():
    assets = {
        name: {"type": content_type, "body": (ROOT / name).read_text(), "binary": False}
        for name, content_type in TYPES.items()
    }
    for size in (192, 512):
        assets[f"icon-{size}.png"] = {
            "type": "image/png",
            "body": b64encode(icon(size)).decode(),
            "binary": True,
        }
    return "export const assets = " + json.dumps(assets, separators=(",", ":")) + ";\n"


if __name__ == "__main__":
    print(build(), end="")
