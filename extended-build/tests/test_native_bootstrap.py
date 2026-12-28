"""Regression for private native extraction, architecture filtering and clear errors."""
import os
from pathlib import Path
import struct
import sys
import tempfile
from unittest.mock import patch
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import native_bootstrap as n

def elf(machine=62,cls=2):
    b=bytearray(64)
    b[:4]=b"\x7fELF";b[4]=cls;b[5]=1
    struct.pack_into("<H",b,18,machine)
    return bytes(b)

with tempfile.TemporaryDirectory() as d,patch("native_bootstrap.platform.system",return_value="Linux"),patch("native_bootstrap.platform.machine",return_value="x86_64"):
    root=Path(d)
    x64=root/"lwjgl-3.3.3-natives-linux.jar"
    arm=root/"lwjgl-3.3.3-natives-linux-arm64.jar"
    glfw=root/"lwjgl-glfw-3.3.3-natives-linux.jar"
    with zipfile.ZipFile(x64,"w") as z:z.writestr("linux/x64/org/lwjgl/liblwjgl.so",elf())
    with zipfile.ZipFile(arm,"w") as z:z.writestr("linux/arm64/org/lwjgl/liblwjgl.so",elf(183))
    with zipfile.ZipFile(glfw,"w") as z:z.writestr("libglfw.so",elf())
    cp=os.pathsep.join(map(str,[x64,arm,glfw]))
    path=n.prepare(cp,root/"natives")
    assert set(p.name for p in path.iterdir())=={"liblwjgl.so","libglfw.so"}
    assert (path/"liblwjgl.so").read_bytes()==elf()
    flags0=n.jvm_args(root/"w0",path);flags1=n.jvm_args(root/"w1",path)
    assert flags0[0]!=flags1[0] and flags0[-1]==flags1[-1]
    try:n.prepare(str(arm),root/"bad")
    except RuntimeError as err:assert "no liblwjgl.so" in str(err)
    else:raise AssertionError("Wrong architecture accepted")
    assert not (root/"bad").exists()
    invalid=root/"lwjgl-4.0-natives-linux.jar"
    with zipfile.ZipFile(invalid,"w") as z:z.writestr("liblwjgl.so",elf(183))
    try:n.prepare(str(invalid),root/"invalid")
    except RuntimeError as err:assert "Incorrect ELF" in str(err)
    else:raise AssertionError("Invalid ELF accepted")
print("LWJGL NATIVE PREEXTRACTION AND WORKER ISOLATION PASS")
