"""Build a single offline, deterministic Windows pilot from a fixed public set."""
import base64
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
FILES = (
    "Invoke-InDesktop.ps1", "Read-DesktopExit.ps1", "Test-Session.ps1",
    "baseline/WindowsBaseline.psm1", "baseline/Read-FleetSecurity.ps1", "baseline/events.xml",
    "fixed_job/adapter.py", "fixed_job/desktop_cli.py", "fixed_job/fixed.py", "fixed_job/job_tree.py",
)


def build():
    template = (ROOT / "Pilot.ps1.in").read_bytes().replace(b"\r\n", b"\n")
    if template.count(b"@FILES@") != 1:
        raise ValueError("INVALID_TEMPLATE")
    files = {}
    for name in FILES:
        path = ROOT / name
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("UNSAFE_INPUT")
        data = path.read_bytes().replace(b"\r\n", b"\n")
        files[name] = [sha256(data).hexdigest(), base64.b64encode(data).decode("ascii")]
    return template.replace(b"@FILES@", json.dumps(files, separators=(",", ":")).encode("ascii"))


if __name__ == "__main__":
    output = Path(sys.argv[1])
    package = build()
    with output.open("xb") as stream:
        stream.write(package)
    print(sha256(package).hexdigest(), output.name)
