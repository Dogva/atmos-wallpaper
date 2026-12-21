"""GitHub release checks and verified Ubuntu package updates for the GTK editor."""

import hashlib
import http.client
import json
import platform
import re
import subprocess
import tempfile
import urllib.request
from pathlib import Path

from . import __version__

RELEASES = "https://github.com/Dogva/atmos-wallpaper/releases"
API = "https://api.github.com/repos/Dogva/atmos-wallpaper/releases/latest"
MAX_BYTES = 128 * 1024 * 1024


class UpdateError(Exception):
    pass


def due(prefs, now):
    last = prefs.get("updates_checked")
    return prefs.get("auto_updates", True) and (
        type(last) is not int or last <= 0 or now < last or now - last >= 86400
    )


def version_parts(version):
    if not isinstance(version, str) or not re.fullmatch(
        r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}", version
    ):
        raise UpdateError("Invalid release version.")
    return tuple(map(int, version.split(".")))


def newer(version):
    return version_parts(version) > version_parts(__version__)


class HTTPSRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise UpdateError("Insecure update redirect.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def get(url, limit):
    request = urllib.request.Request(url, headers={"User-Agent": f"Atmos-Wallpaper/{__version__}"})
    try:
        with urllib.request.build_opener(HTTPSRedirects).open(request, timeout=20) as response:
            data = response.read(limit + 1)
            if response.status != 200 or len(data) > limit:
                raise UpdateError("Unexpected download response.")
            return data
    except (OSError, http.client.HTTPException) as exc:
        raise UpdateError("Could not reach GitHub. Try again later.") from exc


def latest():
    release = json.loads(get(API, 1024 * 1024))
    tag = release.get("tag_name")
    if (
        release.get("draft") is not False
        or release.get("prerelease") is not False
        or not isinstance(tag, str)
        or not tag.startswith("v")
    ):
        raise UpdateError("Expected a published release.")
    version = tag[1:]
    return (version if newer(version) else None), release.get("assets", [])


def install(requested):
    # Always fetch fresh metadata. A cached notification cannot supply an installer.
    version, assets = latest()
    if not version or version != requested:
        raise UpdateError("The release has changed. Check again.")
    name = f"atmos-wallpaper_{version}-1_amd64.deb"
    asset = next((a for a in assets if a.get("name") == name), None)
    if not asset or platform.system() != "Linux" or platform.machine() != "x86_64":
        raise UpdateError("No matching Ubuntu package. See the release notes.")
    size, digest = asset.get("size"), asset.get("digest")
    if (
        type(size) is not int
        or not 0 < size <= MAX_BYTES
        or not isinstance(digest, str)
        or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
    ):
        raise UpdateError("GitHub did not supply a valid size and checksum.")
    data = get(f"{RELEASES}/download/v{version}/{name}", size)
    if len(data) != size or "sha256:" + hashlib.sha256(data).hexdigest() != digest:
        raise UpdateError("Package verification failed. Try again.")
    with tempfile.TemporaryDirectory(prefix="atmos-update-") as temp:
        path = Path(temp) / name
        path.write_bytes(data)
        result = subprocess.run(
            ["/usr/bin/pkexec", "/usr/bin/apt-get", "-y", "--no-remove", "install", str(path)],
            stdin=subprocess.DEVNULL,
            check=False,
        )
        if result.returncode:
            raise UpdateError("Installation cancelled or failed. You can retry in Settings.")
