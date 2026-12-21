"""Generate a local 2D material index from the user's installed structure data.
No textures, entity data, block states or game runtime are needed by the viewer.
Run with Python + nbtlib after changing Minecraft versions.
"""
import gzip
import io
import os
from pathlib import Path
import re
import zipfile

import nbtlib

ROOT = Path(__file__).resolve().parent
PRISM = Path(os.environ.get("PRISM_ROOT", Path(os.environ["APPDATA"])/"PrismLauncher"))
DATA = "data/minecraft/structure/"


def category(block):
    if block in ("air", "cave_air", "structure_void", "structure_block", "jigsaw", "barrier"):
        return 0
    for i, words in enumerate((
        "path gravel", "log stem fence barrel door trapdoor", "planks wood slab stairs",
        "stone brick cobble andesite", "sandstone sand", "wheat beetroot carrot potato farmland hay",
        "leaves vine grass_block moss", "water ice", "snow quartz", "obsidian",
        "netherrack magma lava", "gold_block bell", "chest", "terracotta clay", "torch lantern fire"
    ), 1):
        if any(word in block for word in words.split()):
            if "sandstone" in block:
                return 5
            if "stone" in block or "brick" in block:
                return 4
            return i
    return 16


def project(data):
    nbt = nbtlib.File.parse(io.BytesIO(gzip.decompress(data)))
    palette = nbt["palette"] if "palette" in nbt else nbt["palettes"][0]
    kinds = [category(str(p.get("id", p.get("Name"))).split(":")[-1]) for p in palette]
    columns = {}
    chest = (-1,-1)
    for block in nbt["blocks"]:
        x, y, z = map(int, block["pos"])
        kind = kinds[int(block["state"])]
        if kind == 13:
            chest = (x,z)
        if kind and y >= columns.get((x,z), (-1,))[0]:
            columns[x,z] = (y,kind)
    w, _, d = map(int, nbt["size"])
    cells = " ".join(f"{x} {z} {y} {k}" for (x,z),(y,k) in columns.items())
    return f"{w} {d} {chest[0]} {chest[1]} {len(columns)} {cells}"


if __name__ == "__main__":
    text = (ROOT/"village_layout264.inc").read_text().split("names[] =")[1]
    names = re.findall(r'"([^"]*)"', text)
    with zipfile.ZipFile(PRISM/"libraries/com/mojang/minecraft/26.4/minecraft-26.4-client.jar") as jar:
        extra = sorted(k[len(DATA):-4] for k in jar.namelist() if k.startswith(
            (DATA+"shipwreck/", DATA+"ruined_portal/")) and k.endswith(".nbt"))
        index = {}
        rows = []
        for i, name in enumerate(names+extra):
            key = DATA + name + ".nbt"
            if key not in jar.namelist():
                continue
            if name not in index:
                index[name] = project(jar.read(key))
            rows.append(f"{i} {name} {index[name]}")
        (ROOT/"area.map").write_text("\n".join(rows)+"\n", encoding="ascii")
        print(len(index), "projections,", len(names), "layout slots")
