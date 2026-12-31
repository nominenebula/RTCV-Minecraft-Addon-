"""
Keeps a corrupted jar as only what differs from the clean game jar, and rebuilds it.

A FileStub blast changes 50-200 of a jar's ~21,000 files, yet each kept run used to store
the whole 40 MB jar. A patch keeps just the changed files (well under 1 MB) and the list
needed to put the jar back together from the clean jar of the same Minecraft version.
Every rebuilt file has exactly the content it had in the corrupted jar; rebuild() checks
that before it hands the jar over. (The jar file itself isn't byte-identical, because the
zip is packed differently, but nothing inside it differs.)

A patch is a zip: patch.json (the manifest) plus files/<name> for each changed file.
"""
import hashlib
import json
import os
import zipfile
from pathlib import Path

PATCH_NAME = "corruption.patch"
FORMAT = 1


class PatchError(Exception):
    pass


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def content_digest(jar):
    """One fingerprint of every file in the jar, in order: its name and its content."""
    h = hashlib.sha256()
    with zipfile.ZipFile(jar) as z:
        for info in z.infolist():
            h.update(info.filename.encode("utf-8") + b"\0")
            h.update(hashlib.sha1(z.read(info)).digest())
    return h.hexdigest()


def changed_files(clean_jar, corrupted_jar):
    """Names of files that are new or different in the corrupted jar. Only the zips'
    tables are read (each file's checksum and size), so this takes a fraction of a second."""
    with zipfile.ZipFile(clean_jar) as zc, zipfile.ZipFile(corrupted_jar) as zx:
        clean = {i.filename: (i.CRC, i.file_size) for i in zc.infolist()}
        return [i.filename for i in zx.infolist()
                if not i.is_dir() and clean.get(i.filename) != (i.CRC, i.file_size)]


def make_patch(clean_jar, corrupted_jar, out, verify=False):
    """Write the patch to `out`. verify=True also rebuilds the jar and compares every
    file's content (slower, a few seconds; done before a full jar is ever deleted).
    Returns the manifest."""
    out = Path(out)
    tmp = out.with_name(out.name + ".tmp")
    with zipfile.ZipFile(clean_jar) as zc, zipfile.ZipFile(corrupted_jar) as zx:
        clean = {i.filename: (i.CRC, i.file_size) for i in zc.infolist()}
        order, stored = [], []
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zp:
            for info in zx.infolist():
                order.append(info.filename)
                if info.is_dir():
                    continue
                if clean.get(info.filename) != (info.CRC, info.file_size):
                    zp.writestr("files/" + info.filename, zx.read(info))
                    stored.append(info.filename)
            in_order = set(order)
            manifest = {
                "format": FORMAT,
                "base_sha256": sha256_file(clean_jar),
                "corrupted_sha256": sha256_file(corrupted_jar),
                "content_digest": content_digest(corrupted_jar),
                "stored": stored,
                "removed": [n for n in clean if n not in in_order],
                "order": order,
            }
            zp.writestr("patch.json", json.dumps(manifest))
    if verify:
        check = out.with_name(out.name + ".check.jar")
        try:
            rebuild(clean_jar, tmp, check)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
        finally:
            check.unlink(missing_ok=True)
    os.replace(tmp, out)
    return manifest


def read_manifest(patch):
    try:
        with zipfile.ZipFile(patch) as zp:
            m = json.loads(zp.read("patch.json"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as e:
        raise PatchError(f"the patch can't be read: {e}") from e
    if m.get("format") != FORMAT:
        raise PatchError(f"unknown patch format {m.get('format')!r}")
    return m


def rebuild(clean_jar, patch, out_jar):
    """Put the corrupted jar back together at `out_jar` and check every file's content.
    Raises PatchError if the clean jar doesn't fit this patch."""
    m = read_manifest(patch)
    out_jar = Path(out_jar)
    tmp = out_jar.with_name(out_jar.name + ".tmp")
    stored = set(m["stored"])
    try:
        with zipfile.ZipFile(patch) as zp, zipfile.ZipFile(clean_jar) as zc, \
                zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zo:
            clean = {i.filename: i for i in zc.infolist()}
            for name in m["order"]:
                if name.endswith("/"):
                    zo.writestr(zipfile.ZipInfo(name), b"")
                    continue
                src = clean.get(name)
                if name in stored:
                    data = zp.read("files/" + name)
                elif src is not None:
                    data = zc.read(src)
                else:
                    raise PatchError(f"the clean jar has no '{name}': it isn't the jar this run was made from")
                info = zipfile.ZipInfo(name, date_time=src.date_time if src else (1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                zo.writestr(info, data)
        if content_digest(tmp) != m["content_digest"]:
            raise PatchError("the rebuilt jar doesn't match the corrupted one (wrong clean jar?)")
        os.replace(tmp, out_jar)
    finally:
        tmp.unlink(missing_ok=True)
    return m
