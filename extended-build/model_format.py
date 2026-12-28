"""Portable AYN checkpoint layout shared by checkpoint tools and PyTorch."""
import math
import struct
import zlib
import hashlib
from pathlib import Path

INPUTS, ACTIONS, FEATURES, EMBED = 896, 19, 60, 64
WIDTHS = (128, 256, 384, 512, 768, 1024, 1536)
ARCHITECTURES = {"ayn4":64, "compact":128, "deep":256, "large":384, "wide":512, "xl":768, "xxl":1024, "ultra":1536}
# Layer order is the wire format: row-major weights, then bias, for each layer.
def deep_layers(width):
    if width not in WIDTHS:raise ValueError("Unsupported AYN5 width")
    h=width//2
    return ((52,64),(64,64),(128,64),(320,width),(width,width),(width,h),
            (h,h),(h,ACTIONS),(h,h),(h,1),(FEATURES,64),(64,64),(h,64),(192,64),(64,1))
def deep_weights(width):
    return sum((a+1)*b for a,b in deep_layers(width))
LEGACY_SIZE=21864
PREVIOUS_SIZE=24+4*((INPUTS+1)*64+(64+1)*20)
MODEL_SIZE=PREVIOUS_SIZE+4*(24*(64+FEATURES)+24+24)
FORMATS={(0x41594E32,64,64,ACTIONS):LEGACY_SIZE,
         (0x41594E33,INPUTS,64,ACTIONS):PREVIOUS_SIZE,
         (0x41594E34,INPUTS,64,ACTIONS):MODEL_SIZE}
FORMATS.update({(0x41594E35,INPUTS,w,ACTIONS):24+4*deep_weights(w) for w in WIDTHS})

def inspect(data, verify=True):
    if len(data)<24:raise ValueError("Truncated model")
    key=struct.unpack_from(">4I",data)
    if FORMATS.get(key)!=len(data):raise ValueError("Invalid AYN2/3/4/5 model format")
    if verify:
        if zlib.crc32(data[16:-8])!=struct.unpack(">Q",data[-8:])[0]:raise ValueError("Invalid model checksum")
        # Reject NaN and infinity in all formats.
        if not all(math.isfinite(x[0]) for x in struct.iter_unpack(">f",data[16:-8])):raise ValueError("Nonfinite model weights")
    return (key[0]&255)-48,key[2],(len(data)-24)//4

def details(path):
    data=Path(path).read_bytes()
    version,width,count=inspect(data)
    return dict(format=version,width=width,parameters=count,sha256=hashlib.sha256(data).hexdigest())

def migrate_legacy(data):
    """Byte-exact port of NeuralPolicy.read's deterministic AYN2/3 migration.
    Keep the original file and SHA for provenance, use migrated weights for inference.
    """
    ver,width,_=inspect(data)
    if ver>=4:return data
    source=data[16:-8];payload=bytearray(MODEL_SIZE-24)
    if ver==3:payload[:len(source)]=source
    else:
        for j in range(64):
            payload[j*INPUTS*4:j*INPUTS*4+64*4]=source[j*64*4:(j+1)*64*4]
        offset=INPUTS*64*4
        payload[offset:offset+len(source)-64*64*4]=source[64*64*4:]
    # Java Random.nextDouble; the original Java migration initializes only its
    # pointer head with this seeded generator. All migrated predictions match.
    seed=(76429381^0x5DEECE66D)&((1<<48)-1)
    def next_bits(bits):
        nonlocal seed
        seed=(seed*0x5DEECE66D+11)&((1<<48)-1)
        return seed>>(48-bits)
    def double():
        return ((next_bits(26)<<27)+next_bits(27))/(1<<53)
    start=(PREVIOUS_SIZE-24)//4;bias=start+24*(64+FEATURES);end=bias+24
    scale=math.sqrt(6.0/(64+FEATURES+24))
    for i in range(start,bias):struct.pack_into(">f",payload,i*4,(double()*2-1)*scale)
    for i in range(end,end+24):struct.pack_into(">f",payload,i*4,(double()*2-1)*.12)
    return struct.pack(">4I",0x41594E34,INPUTS,64,ACTIONS)+payload+struct.pack(">Q",zlib.crc32(payload))
