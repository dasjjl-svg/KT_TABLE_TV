#!/usr/bin/env python3
import datetime
import hashlib
import json
import os
import pathlib
import posixpath
import shutil
import tarfile
import time
import urllib.request


ROOT = pathlib.Path(__file__).resolve().parents[5]
COMMIT = "793c58ba801e0ec6ed0c3b71d1a1f091a42d299c"
INDEX = ROOT / "runtime/lineage-23.2/kernel/android-common-review/source-index.json"
DESTINATION = pathlib.Path("${LINEAGE_SOURCE_ROOT}/kernel-source")
RUNTIME = ROOT / "runtime/lineage-23.2/kernel/android-common-full"
URL = "https://android.googlesource.com/kernel/common/+archive/" + COMMIT + ".tar.gz"
BUDGET = 3 * 1024 ** 3
RESERVE = 40 * 1024 ** 3


def timestamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def check_space():
    available = {"physical_SSD": shutil.disk_usage(ROOT).free,
                 "source_volume": shutil.disk_usage(DESTINATION).free}
    if min(available.values()) < RESERVE:
        raise RuntimeError("Less than 40 GiB available: " + repr(available))
    return available


def sha256(path):
    result = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def clean_name(name):
    if name.startswith("/") or "\\" in name:
        raise ValueError("Unsafe archive path: " + name)
    normalized = posixpath.normpath(name)
    if normalized == ".." or normalized.startswith("../"):
        raise ValueError("Archive path leaves source: " + name)
    return normalized


def check_members(archive, compressed_bytes):
    members = archive.getmembers()
    if len(members) > 150000:
        raise ValueError("Unexpected source archive member count")
    names, links = {}, set()
    expanded = 0
    for member in members:
        name = clean_name(member.name)
        if name == "." and member.isdir():
            continue
        if name in names:
            raise ValueError("Duplicate archive path: " + name)
        if not (member.isfile() or member.isdir() or member.issym() or member.islnk()):
            raise ValueError("Unsupported archive entry: " + name)
        if member.isfile():
            expanded += member.size
            if compressed_bytes + expanded > BUDGET:
                raise ValueError("Download plus expanded files exceed the 3 GiB budget")
        if member.issym() or member.islnk():
            if member.linkname.startswith("/"):
                raise ValueError("Absolute archive link: " + name)
            target = member.linkname if member.islnk() else posixpath.join(posixpath.dirname(name), member.linkname)
            clean_name(target)
            links.add(name)
        names[name] = member
    for name in names:
        ancestor = posixpath.dirname(name)
        while ancestor:
            if ancestor in links:
                raise ValueError("Archive entry is below a link: " + name)
            ancestor = posixpath.dirname(ancestor)
    return names, expanded


def main():
    RUNTIME.mkdir(parents=True, exist_ok=True)
    DESTINATION.mkdir(parents=True, exist_ok=True)
    archive_path = DESTINATION / ("android-common-" + COMMIT + ".tar.gz")
    source = DESTINATION / ("android-common-" + COMMIT)
    record = {"started_at": timestamp(), "repository": "https://android.googlesource.com/kernel/common",
              "commit": COMMIT, "archive_url": URL, "source": str(source), "archive": str(archive_path),
              "budget_bytes": BUDGET, "minimum_free_bytes": RESERVE,
              "source_code_executed": False, "kernel_built": False, "device_modified": False,
              "old_source_or_outputs_modified": False, "status": "preparing"}
    record_path = RUNTIME / "source-archive.json"

    def save():
        record["updated_at"] = timestamp()
        record_path.write_text(json.dumps(record, indent=2) + "\n")

    try:
        index = json.loads(INDEX.read_text())
        if index["commit"] != COMMIT or len(index["files"]) != 7:
            raise ValueError("Unexpected source-reference identity")
        for row in index["files"]:
            local = INDEX.parent / "source" / row["path"]
            if local.stat().st_size != row["bytes"] or sha256(local) != row["sha256"]:
                raise ValueError("Previously verified original changed: " + row["path"])
        record["source_index_sha256"] = sha256(INDEX)
        record["free_before"] = check_space()
        save()
        if source.exists():
            raise ValueError("Destination already exists; refusing to replace it")
        if not archive_path.exists():
            partial = archive_path.with_suffix(archive_path.suffix + ".partial")
            if partial.exists():
                raise ValueError("A partial download already exists: " + str(partial))
            request = urllib.request.Request(URL, headers={"User-Agent": "CT1105-source-verifier/1.0"})
            start, total, reported = time.monotonic(), 0, 0
            with urllib.request.urlopen(request, timeout=60) as response, partial.open("xb") as output:
                if response.geturl() != URL:
                    raise ValueError("Unexpected archive redirect")
                record["http_content_type"] = response.headers.get("Content-Type")
                record["http_content_disposition"] = response.headers.get("Content-Disposition")
                record["status"] = "downloading"
                save()
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > 768 * 1024 ** 2 or time.monotonic() - start > 1800:
                        raise ValueError("Archive download size or time limit exceeded")
                    output.write(chunk)
                    if total - reported >= 32 * 1024 ** 2:
                        reported = total
                        record["downloaded_bytes"] = total
                        record["free_now"] = check_space()
                        save()
                        print("ACK archive downloaded", total, "bytes", flush=True)
                output.flush()
                os.fsync(output.fileno())
            partial.rename(archive_path)
        record["archive_bytes"] = archive_path.stat().st_size
        record["archive_sha256"] = sha256(archive_path)
        record["free_before_validation"] = check_space()
        record["status"] = "validating_archive"
        save()
        with tarfile.open(archive_path, "r:gz") as archive:
            names, expanded = check_members(archive, record["archive_bytes"])
            record["archive_members"] = len(names)
            record["expanded_regular_file_bytes"] = expanded
            record["total_archive_and_regular_bytes"] = expanded + record["archive_bytes"]
            record["reference_comparison"] = []
            for row in index["files"]:
                member = names.get(row["path"])
                if member is None or not member.isfile():
                    raise ValueError("Original reference absent from archive: " + row["path"])
                raw = archive.extractfile(member).read()
                actual = hashlib.sha256(raw).hexdigest()
                if len(raw) != row["bytes"] or actual != row["sha256"]:
                    raise ValueError("Archive reference mismatch: " + row["path"])
                record["reference_comparison"].append({"path": row["path"], "sha256": actual, "matched": True})
            record["status"] = "extracting_verified_archive"
            save()
            temporary = source.with_name("." + source.name + ".extracting-" + str(os.getpid()))
            temporary.mkdir()
            extracted, checked = 0, 0
            for name, member in names.items():
                if member.issym() or member.islnk():
                    continue
                target = temporary / name
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.extractfile(member) as incoming, target.open("xb") as outgoing:
                        shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
                    if target.stat().st_size != member.size:
                        raise ValueError("Extracted size mismatch: " + name)
                    os.chmod(target, member.mode & 0o777)
                    extracted += member.size
                    if extracted - checked >= 128 * 1024 ** 2:
                        checked = extracted
                        check_space()
                        print("ACK source extracted", extracted, "bytes", flush=True)
            for name, member in names.items():
                target = temporary / name
                if member.issym():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.symlink(member.linkname, target)
                elif member.islnk():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.link(temporary / clean_name(member.linkname), target)
            for row in index["files"]:
                if sha256(temporary / row["path"]) != row["sha256"]:
                    raise ValueError("Extracted reference mismatch: " + row["path"])
            record["free_after"] = check_space()
            temporary.rename(source)
        record["status"] = "complete_source_verified_against_7_original_files"
        record["full_archive_extracted"] = True
        save()
        print(json.dumps({"status": record["status"], "receipt": str(record_path), "source": str(source)}, indent=2))
        return 0
    except Exception as error:
        record["status"] = "failed"
        record["error"] = str(error)
        save()
        print(json.dumps({"status": "failed", "error": str(error), "receipt": str(record_path)}, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
