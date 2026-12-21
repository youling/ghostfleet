"""Pack and verify task-bound Runner inputs and outputs without extra dependencies."""

import argparse
import base64
import binascii
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
from tempfile import TemporaryDirectory, mkdtemp
import time
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile


SCHEMA = "runner-file-handoff/v1"
MANIFEST = "manifest.json"
MAX_FILES = 32
MAX_BYTES = 1024**3
MAX_ARCHIVE = MAX_BYTES + 128 * 1024
MAX_TRANSPORT = MAX_ARCHIVE + 1024**2
MAX_INLINE = 45_000
MAX_TTL = 86_400
CHUNK = 1024**2
TASK = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/@#-]{0,119}")
HASH = re.compile(r"[0-9a-f]{64}")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
DIRECTIONS = ("input", "output")
ZIP_END = struct.Struct("<4s4H2LH")


def file_name(name):
    if (not isinstance(name, str) or not NAME.fullmatch(name) or name.endswith(".")
            or name.split(".", 1)[0].upper() in RESERVED):
        raise ValueError("Invalid or reserved portable file name")
    return name


def fields_are_unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate manifest field")
        result[key] = value
    return result


def copy_bytes(source, dest, maximum):
    digest = sha256()
    size = 0
    while block := source.read(CHUNK):
        size += len(block)
        if size > maximum:
            raise ValueError("Payload exceeds its byte budget")
        dest.write(block)
        digest.update(block)
    return size, digest.hexdigest()


def bounded_zip(source, max_members):
    size = source.seek(0, os.SEEK_END)
    start = max(0, size - ZIP_END.size - 65_535)
    source.seek(start)
    trailer = source.read()
    end = trailer.rfind(b"PK\x05\x06")
    if end < 0 or end + ZIP_END.size > len(trailer):
        raise ValueError("Archive end record is missing")
    _, disk, directory_disk, entries_on_disk, entries, index_size, index_offset, comment = ZIP_END.unpack_from(trailer, end)
    if (disk or directory_disk or entries_on_disk != entries or not 1 <= entries <= max_members
            or index_size > 128 * 1024 or index_offset + index_size != start + end
            or end + ZIP_END.size + comment != len(trailer)):
        raise ValueError("Archive directory exceeds bounds or has an unsupported layout")
    return ZipFile(source)


def make_bundle(output, files, task, direction, ttl, now=None):
    now = int(time.time()) if now is None else now
    if not TASK.fullmatch(task) or direction not in DIRECTIONS or not 1 <= ttl <= MAX_TTL:
        raise ValueError("Invalid task, direction or validity window")
    if not 1 <= len(files) <= MAX_FILES:
        raise ValueError("Bundle file count is outside the supported range")
    names = [file_name(p.name) for p in files]
    if len(set(name.casefold() for name in names)) != len(names):
        raise ValueError("Duplicate portable file name")

    manifest = {"schema": SCHEMA, "task": task, "direction": direction, "created": now,
                "expires": now + ttl, "files": []}
    dest = output.open("xb")
    try:
        with dest, ZipFile(dest, "w", compression=ZIP_STORED) as archive:
            budget = MAX_BYTES
            for name, path in zip(names, files):
                if path.is_symlink() or not path.is_file():
                    raise ValueError("Inputs must be regular files")
                with path.open("rb") as source, archive.open(f"files/{name}", "w", force_zip64=True) as member:
                    if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                        raise ValueError("Inputs must be regular files")
                    size, digest = copy_bytes(source, member, budget)
                budget -= size
                manifest["files"].append({"name": name, "bytes": size, "sha256": digest})
            archive.writestr(MANIFEST, json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n")
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    with output.open("rb") as source:
        digest = file_digest(source, "sha256").hexdigest()
    return {"task": task, "direction": direction, "expires": manifest["expires"], "sha256": digest}


def checked_manifest(archive, task, direction, now):
    members = archive.infolist()
    files = {info.filename: info for info in members}
    if len(members) != len(files) or not 2 <= len(members) <= MAX_FILES + 1 or MANIFEST not in files:
        raise ValueError("Unexpected or duplicate bundle members")
    if any(info.compress_type != ZIP_STORED or info.flag_bits & 1 for info in members):
        raise ValueError("Bundle members must be unencrypted and uncompressed")
    if files[MANIFEST].file_size > 16 * 1024:
        raise ValueError("Manifest exceeds its byte budget")
    record = json.loads(archive.read(MANIFEST), object_pairs_hook=fields_are_unique)
    if not isinstance(record, dict) or set(record) != {"schema", "task", "direction", "created", "expires", "files"}:
        raise ValueError("Invalid manifest shape")
    if record["schema"] != SCHEMA or record["task"] != task or record["direction"] != direction:
        raise ValueError("Bundle task or direction does not match the dispatch")
    created, expires = record["created"], record["expires"]
    if (type(created) is not int or type(expires) is not int or created > now + 60
            or not 0 < expires - created <= MAX_TTL or expires <= now):
        raise ValueError("Bundle is expired or outside the allowed validity window")
    if not isinstance(record["files"], list) or len(record["files"]) != len(members) - 1:
        raise ValueError("Manifest does not match the bundle contents")
    seen = set()
    budget = MAX_BYTES
    for entry in record["files"]:
        if not isinstance(entry, dict) or set(entry) != {"name", "bytes", "sha256"}:
            raise ValueError("Invalid manifest file entry")
        name = file_name(entry["name"])
        if name.casefold() in seen or f"files/{name}" not in files:
            raise ValueError("Manifest lists a missing or duplicate file")
        size, digest = entry["bytes"], entry["sha256"]
        if (type(size) is not int or not 0 <= size <= budget or size != files[f"files/{name}"].file_size
                or not isinstance(digest, str) or not HASH.fullmatch(digest)):
            raise ValueError("Manifest has an invalid file size or digest")
        seen.add(name.casefold())
        budget -= size
    return record


def receive(bundle, expected, task, direction, job_temp, now=None):
    if not HASH.fullmatch(expected) or not TASK.fullmatch(task) or direction not in DIRECTIONS:
        raise ValueError("Expected a task, direction and SHA-256 from the dispatch")
    now = int(time.time()) if now is None else now
    with bundle.open("rb") as source:
        if os.fstat(source.fileno()).st_size > MAX_ARCHIVE:
            raise ValueError("Bundle exceeds its byte budget")
        if file_digest(source, "sha256").hexdigest() != expected:
            raise ValueError("Bundle SHA-256 differs from dispatch")
        source.seek(0)
        with bounded_zip(source, MAX_FILES + 1) as archive:
            record = checked_manifest(archive, task, direction, now)
            destination = Path(mkdtemp(prefix="runner-handoff-", dir=job_temp))
            try:
                for entry in record["files"]:
                    name = entry["name"]
                    target = destination / name
                    with archive.open(f"files/{name}") as content, target.open("xb") as file:
                        size, digest = copy_bytes(content, file, entry["bytes"])
                    if (size, digest) != (entry["bytes"], entry["sha256"]):
                        raise ValueError("Unpacked file digest is incorrect")
                    if os.name != "nt":
                        target.chmod(0o400)
            except BaseException:
                shutil.rmtree(destination)
                raise
    return {"task": task, "sha256": expected, "files": len(record["files"]), "path": str(destination)}


def input_archive(options, temporary):
    if options.bundle is not None:
        return options.bundle
    output = temporary / "bundle.zip"
    if options.inline:
        encoded = os.environ.get("RUNNER_HANDOFF_INLINE", "")
        if not 1 <= len(encoded) <= MAX_INLINE:
            raise ValueError("Inline bundle exceeds the allowed dispatch payload")
        output.write_bytes(base64.b64decode(encoded, validate=True))
    else:
        if options.artifact.stat().st_size > MAX_TRANSPORT:
            raise ValueError("Provider archive exceeds its byte budget")
        with options.artifact.open("rb") as packed, bounded_zip(packed, 1) as transport:
            members = transport.infolist()
            if (len(members) != 1 or members[0].filename != "bundle.zip" or members[0].flag_bits & 1
                    or members[0].compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                    or members[0].file_size > MAX_ARCHIVE):
                raise ValueError("Expected exactly one bounded bundle.zip in the provider archive")
            with transport.open(members[0]) as source, output.open("xb") as dest:
                copy_bytes(source, dest, MAX_ARCHIVE)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    pack = commands.add_parser("pack")
    pack.add_argument("--direction", choices=DIRECTIONS, required=True)
    pack.add_argument("--task", required=True)
    pack.add_argument("--ttl", type=int, default=3600)
    pack.add_argument("bundle", type=Path)
    pack.add_argument("files", type=Path, nargs="+")
    encode = commands.add_parser("dispatch-input")
    encode.add_argument("bundle", type=Path)
    encode.add_argument("--task", required=True)
    stage = commands.add_parser("receive")
    choices = stage.add_mutually_exclusive_group(required=True)
    choices.add_argument("--bundle", type=Path)
    choices.add_argument("--artifact", type=Path)
    choices.add_argument("--inline", action="store_true")
    stage.add_argument("--direction", choices=DIRECTIONS, required=True)
    stage.add_argument("--task", required=True)
    stage.add_argument("--sha256", required=True)
    stage.add_argument("--job-temp", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "pack":
            result = make_bundle(args.bundle, args.files, args.task, args.direction, args.ttl)
        elif args.command == "dispatch-input":
            if not TASK.fullmatch(args.task) or args.bundle.stat().st_size > MAX_INLINE * 3 // 4:
                raise ValueError("Invalid task or oversized inline bundle")
            content = args.bundle.read_bytes()
            encoded = base64.b64encode(content).decode("ascii")
            if len(encoded) > MAX_INLINE:
                raise ValueError("Bundle is larger than the allowed dispatch payload")
            result = {"task": args.task, "bundle_sha256": sha256(content).hexdigest(), "bundle_inline": encoded}
        else:
            with TemporaryDirectory(prefix="runner-handoff-transport-", dir=args.job_temp) as temp:
                bundle = input_archive(args, Path(temp))
                result = receive(bundle, args.sha256, args.task, args.direction, args.job_temp)
        print(json.dumps(result, sort_keys=True))
    except (OSError, ValueError, RuntimeError, BadZipFile, binascii.Error) as exc:
        parser.exit(1, f"handoff rejected: {exc}\n")


if __name__ == "__main__":
    main()
