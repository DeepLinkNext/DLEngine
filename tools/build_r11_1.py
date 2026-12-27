"""Build the standalone, standard-library-only R11.1 community archive from Git."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "tools/R11.1.md",
    "tools/r11_1.py",
    "benchmark/scripts/audit_mmlu_final.py",
    "datasets/mmlu-fixed200.json",
    "experiments/mmlu-pro-200-out8192.json",
)


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def build(directory, revision):
    commit = git("rev-parse", "--verify", "--end-of-options", revision + "^{commit}").decode().strip()
    payload = {name: git("show", commit + ":" + name) for name in FILES}
    manifest = dict(toolkit="R11.1", engine_version="2026.11.26.11", source_commit=commit,
                    files={name: dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
                           for name, data in payload.items()})
    payload["MANIFEST.json"] = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode()
    directory.mkdir(parents=True, exist_ok=True)
    archive = directory / "DLEngine-R11.1-tools.zip"
    with zipfile.ZipFile(archive, "x") as output:
        for name, content in sorted(payload.items()):
            info = zipfile.ZipInfo("R11.1/" + name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            output.writestr(info, content)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".zip.sha256").write_bytes(f"{digest}  {archive.name}\n".encode())
    print(commit, digest, archive)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--revision", default="HEAD")
    args = parser.parse_args()
    build(args.directory, args.revision)
