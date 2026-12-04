#!/usr/bin/env python3
"""Stage Mountpoint for Amazon S3 for the tool runner image that can mount S3 folders.

    python3 -I stage-mountpoint.py STAGE_DIR

Writes STAGE_DIR/mountpoint/ for Dockerfile.s3-mounts to copy:

    mount-s3                 Mountpoint for Amazon S3, which mounts a session's S3 folders
    libfuse.so.2             the FUSE library mount-s3 is linked against
    licenses/mountpoint-s3/  LICENSE, NOTICE and THIRD_PARTY_LICENSES from Mountpoint's release
    licenses/libfuse2/       Debian's copyright file for libfuse2

The Dockerfile has no RUN, so it builds for ARM64 on an x86-64 machine without emulation, and
this is how the image gets them instead of a package manager. Both downloads are pinned, and
each is refused unless its SHA-256 is the one below:

- Mountpoint's ARM64 release tarball. Its hash was taken from a tarball whose signature checks
  against Mountpoint's public key, fingerprint 8AEF E705 EBE3 29C0 948C 75A6 6F1C 3B3A EF4B 030B,
  as Mountpoint's doc/INSTALL.md says to check it.
- Debian bookworm's libfuse2 ARM64 package. Its hash is the one bookworm's signed package index
  lists, and `apt-get download libfuse2:arm64` fetches the same file.

There is no fusermount: the tool runner mounts as root, and libfuse then mounts directly. Nothing
staged is setuid. Downloads are kept in CMA_IMAGE_CACHE (or ~/.cache/cma-tool-runner-image) and
checked again on every use. Needs Python 3.9 or newer and nothing outside its standard library.
"""
import hashlib
import io
import os
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

MOUNTPOINT_VERSION = "1.25.0"
MOUNTPOINT_URL = (
    "https://s3.amazonaws.com/mountpoint-s3-release/"
    f"{MOUNTPOINT_VERSION}/arm64/mount-s3-{MOUNTPOINT_VERSION}-arm64.tar.gz"
)
MOUNTPOINT_SHA256 = "947b4f7f4df7378fb6e295b0851c88d172292d52b0f819fe24d90e590c4440b4"
LIBFUSE_URL = "https://deb.debian.org/debian/pool/main/f/fuse/libfuse2_2.9.9-6+b1_arm64.deb"
LIBFUSE_SHA256 = "fd2a5bdac871b182452bdd7657e483f1d61e0616f97ee6d4e9339782a4a6803f"


def die(message):
    print(f"stage-mountpoint: {message}", file=sys.stderr)
    sys.exit(1)


def fetch(url, sha256):
    """The file at `url`, from the cache or downloaded, refused unless its SHA-256 is `sha256`."""
    cache = Path(
        os.environ.get("CMA_IMAGE_CACHE")
        or Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "cma-tool-runner-image"
    ) / "downloads"
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / url.rsplit("/", 1)[1]
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
        print(f"stage-mountpoint: downloading {url}", file=sys.stderr)
        try:
            with urllib.request.urlopen(url, timeout=120) as response:
                data = response.read()
        except OSError as error:
            die(f"could not download {url}: {error}")
        actual = hashlib.sha256(data).hexdigest()
        if actual != sha256:
            die(f"{url} has sha256 {actual}, not the pinned {sha256}; refusing it")
        with tempfile.NamedTemporaryFile(dir=cache, delete=False) as part:
            part.write(data)
        os.replace(part.name, path)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        die(f"{path} changed while it was read")
    return data


def deb_data(deb):
    """The data.tar member of a Debian package, which is an `ar` archive."""
    if not deb.startswith(b"!<arch>\n"):
        die("libfuse2's package is not an ar archive")
    offset = 8
    while offset + 60 <= len(deb):
        header = deb[offset:offset + 60]
        name = header[:16].decode().strip().rstrip("/")
        size = int(header[48:58].decode().strip())
        body = deb[offset + 60:offset + 60 + size]
        if name.startswith("data.tar"):
            return tarfile.open(fileobj=io.BytesIO(body), mode="r:*")
        offset += 60 + size + (size % 2)
    die("libfuse2's package has no data.tar")


def member(archive, name, what):
    try:
        entry = archive.getmember(name)
    except KeyError:
        die(f"{what} has no {name}")
    if not entry.isfile():
        die(f"{what}'s {name} is not a regular file")
    return archive.extractfile(entry).read()


def write(path, data, mode):
    """Write `data` with exactly `mode`, so nothing staged keeps a setuid bit from an archive."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.chmod(path, mode)


def main():
    if len(sys.argv) != 2:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        sys.exit(2)
    out = Path(sys.argv[1]) / "mountpoint"

    release = tarfile.open(fileobj=io.BytesIO(fetch(MOUNTPOINT_URL, MOUNTPOINT_SHA256)), mode="r:gz")
    what = f"Mountpoint {MOUNTPOINT_VERSION}"
    write(out / "mount-s3", member(release, "./bin/mount-s3", what), 0o755)
    for name in ("LICENSE", "NOTICE", "THIRD_PARTY_LICENSES"):
        write(out / "licenses" / "mountpoint-s3" / name, member(release, f"./{name}", what), 0o644)

    package = deb_data(fetch(LIBFUSE_URL, LIBFUSE_SHA256))
    what = "libfuse2"
    write(out / "libfuse.so.2",
          member(package, "./lib/aarch64-linux-gnu/libfuse.so.2.9.9", what), 0o644)
    write(out / "licenses" / "libfuse2" / "copyright",
          member(package, "./usr/share/doc/libfuse2/copyright", what), 0o644)
    print(f"stage-mountpoint: staged mount-s3 {MOUNTPOINT_VERSION} and libfuse2 in {out}",
          file=sys.stderr)


if __name__ == "__main__":
    main()
