"""Prepare the exact Linux LWJGL binaries from Gradle's resolved classpath.

Avoid concurrent JNI extraction, shared /tmp caches and noexec /tmp mounts.
No downloads and no system-library modifications.
"""
import os
from pathlib import Path, PurePosixPath
import platform
import shutil
import struct
import zipfile


def prepare(classpath, dest):
    """Extract only the current CPU's LWJGL .so files before any JVM starts."""
    if platform.system()!="Linux":
        return None
    architectures={
        "x86_64":("x64","linux",2,62), "amd64":("x64","linux",2,62),
        "aarch64":("arm64","linux-arm64",2,183), "arm64":("arm64","linux-arm64",2,183),
        "armv7l":("arm32","linux-arm32",1,40), "i686":("x86","linux-x86",1,3),
    }
    spec=architectures.get(platform.machine().lower())
    if not spec:
        return None
    arch,classifier,elfclass,machine=spec
    dest=Path(dest).resolve()
    dest.mkdir(mode=0o700,parents=True,exist_ok=False)
    found={}
    try:
        for entry in classpath.split(os.pathsep):
            jar=Path(entry)
            # Do not unpack other platforms, unrelated jars, or path components.
            if not jar.name.startswith("lwjgl") or "-natives-" not in jar.name or jar.suffix!=".jar":
                continue
            with zipfile.ZipFile(jar) as z:
                for member in z.infolist():
                    name=member.filename
                    filename=PurePosixPath(name).name
                    if member.is_dir() or not filename.startswith("lib") or ".so" not in filename:
                        continue
                    if not (name.startswith(f"linux/{arch}/") or
                            ("/" not in name and jar.name.endswith(f"-natives-{classifier}.jar"))):
                        continue
                    blob=z.read(member)
                    if (len(blob)<20 or blob[:4]!=b"\x7fELF" or blob[4]!=elfclass or blob[5]!=1 or
                            struct.unpack_from("<H",blob,18)[0]!=machine):
                        raise RuntimeError(f"Incorrect ELF architecture: {jar.name}:{name}")
                    target=dest/filename
                    if filename in found:
                        if target.read_bytes()!=blob:
                            raise RuntimeError(f"Conflicting LWJGL binaries: {filename} from {jar.name} and {found[filename]}")
                        continue
                    with target.open("xb") as f:f.write(blob)
                    target.chmod(0o500)
                    found[filename]=jar.name
        if "liblwjgl.so" not in found:
            raise RuntimeError("Gradle classpath has no liblwjgl.so for Linux "+arch+
                ". Check the LWJGL native JARs (natives-"+classifier+") and Gradle dependency cache.")
        return dest
    except Exception:
        shutil.rmtree(dest,ignore_errors=True)
        raise


def jvm_args(directory, native_dir=None):
    """Isolate all per-process temporary extraction; reuse read-only verified LWJGL files."""
    path=Path(directory).resolve()
    path.mkdir(mode=0o700,parents=True,exist_ok=True)
    args=["-Djava.io.tmpdir="+str(path),"-Dorg.lwjgl.system.SharedLibraryExtractPath="+str(path/"lwjgl")]
    if native_dir is not None:
        args.append("-Dorg.lwjgl.librarypath="+str(Path(native_dir).resolve()))
    return args
