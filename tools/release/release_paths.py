"""Check Git trees, including both sides of a rename, before running release tests."""
import hashlib
import subprocess
import sys


# Only for the V2 transition. No scripts/ or migrations/pre_m3/ wildcard.
BASE = "cbbf0190a9c6ba6c36ead9a25db70d1c2ac00c16"
TARGET = "aa56d4fe9031"
V2_FILES = {
    '.gitignore': '3ae7c4a1c1c981cda809a2d1c3f24f7c8b164f37cf2c6220bc3435441b295c9a',
    'CALIBRAYT_V2_MASTER_IMPLEMENTATION_DIRECTIVE.md': 'f250ec22eff25d8bea7912a6b6704735761cfe00a85eb251b76e2fdaec41783b',
    'DEVIN_V2_003_ARCHITECTURE_DISPOSITION.md': 'b1f43a17d9dea62508cd2885a5a402112f9d43a56af7031e5deb5e9761cfb297',
    'migrations/pre_m3/README.md': '581d4e7d7cb3084aade39feb8f9873b4bbe12786401bb4e06955c73cf3e1fe30',
    'migrations/pre_m3/pre_m3_1_signing_source.py': '95effb2e1a4b6bac6f6f8a0f1317aad03b4d960c87404eddb924307fed83a048',
    'migrations/pre_m3/pre_m3_3_service_purchasing.py': 'c4dda7495f256302aa162f0fd95368e213838235ebef8396bde319eac6c044fa',
    'migrations/pre_m3/pre_m3_4_service_part_source.py': 'f7449aea9f3dcb9324d4310bf264c70a66ff625083af2ea6f74470372011d84a',
    'requirements-pilot.lock': 'fd136a2f0ca9dc403c5b4e94c4179deb6dc9f1731c13e7d83021199876c57468',
    'scripts/v2_backup_restore_drill.py': '0e38d5757a36dd8be8ae596dfadadc838efbbeddf103aab9cada67650d1eb956',
    'scripts/v2_field_test_seed.py': '5788210b4da2d7e10a20b6c7b414420404b68be012f517676d6ab6b5d6d400d1',
}


def git(*args):
    return subprocess.check_output(["git", *args])


def validate(base, candidate, target):
    roots = ("app/", "tests/", "docs/", "tools/", "calculation-engines/")
    if target:
        roots += ("migrations/versions/",)
    names = git("diff", "--no-renames", "--name-only", "-z", base, candidate, "--")
    outside = {name.decode("utf-8") for name in names.split(b"\0") if name}
    outside = {name for name in outside if not name.startswith(roots)
               and name not in ("requirements.txt", "requirements-dev.txt", "requirements-lock.txt")}
    if (base, target) != (BASE, TARGET):
        if outside:
            raise ValueError("unexpected paths: " + repr(sorted(outside)))
        return
    if outside != set(V2_FILES):
        raise ValueError("V2 manifest mismatch: " + repr(sorted(outside.symmetric_difference(V2_FILES))))
    for path, digest in V2_FILES.items():
        entry = git("ls-tree", "-z", candidate, "--", path)
        if not entry.startswith(b"100644 blob "):
            raise ValueError("expected regular file: " + path)
        if hashlib.sha256(git("cat-file", "blob", candidate + ":" + path)).hexdigest() != digest:
            raise ValueError("V2 content mismatch: " + path)


if __name__ == "__main__":
    validate(*sys.argv[1:])
