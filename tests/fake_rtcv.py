"""
Stands in for RTC's FileStub in the tests: writes a corrupted copy of target.jar into the
FileStub folder, the way a Blast does, and returns its path. Nothing is clicked.
"""
import random
import shutil
import zipfile
from pathlib import Path


def blast(target_jar, out_dir, classes=5, seed=None, identical=False):
    """Flip a few bytes inside `classes` random .class entries (the 4-byte class header is
    left alone). identical=True copies the jar unchanged, like a blast that did nothing."""
    rng = random.Random(seed)
    out = Path(out_dir) / f"{rng.getrandbits(48):012x}_corrupted.jar"
    if identical:
        shutil.copyfile(target_jar, out)
        return out
    with zipfile.ZipFile(target_jar) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        names = [i.filename for i in zin.infolist() if i.filename.endswith(".class")]
        hit = set(rng.sample(names, min(classes, len(names))))
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename in hit:
                b = bytearray(data)
                for _ in range(4):
                    b[rng.randrange(4, len(b))] ^= rng.randrange(1, 256)
                data = bytes(b)
            zout.writestr(item, data)
    return out
