"""A finite garden for WEB, sculpted with height fields, CSG and parametric petals."""
from __future__ import annotations

import argparse
import json
import math as m
from random import Random

from blockstudio import Group, Scene

STONE = "minecraft:stone"
SLATE = "minecraft:deepslate"
TUFF = "minecraft:tuff"
BASALT = "minecraft:smooth_basalt"
MOSS = "minecraft:moss_block"
TEAL = "minecraft:warped_wart_block"
LEAF = "minecraft:green_terracotta"
LIGHT = "minecraft:ochre_froglight"
SEA = "minecraft:sea_lantern"
WOOD = "minecraft:stripped_dark_oak_log"
ROOT = "minecraft:dark_oak_wood"
BRICK = "minecraft:stone_bricks"
RUIN = "minecraft:mossy_stone_bricks"
WATER = "minecraft:water[level=0]"
AZALEA = "minecraft:flowering_azalea_leaves[persistent=true]"
AMETHYST = "minecraft:amethyst_block"
SIZE = (57, 52, 55)


def island(s):
    """The southern edge lowers to an enclosed spring. A dry trail crosses it."""
    land = s.group("island")
    heights = []
    for z in range(55):
        row = []
        for x in range(57):
            d = m.hypot((x-28)/27, (z-26)/25)
            d += .026*m.sin(.52*x) + .024*m.cos(.64*z)
            if d > 1:
                row.append(0)
                continue
            shelf = 1 - min(1, max(0, (z - 33 + 1.3*m.sin(.3*x)) / 5))
            rolling = m.sin(x*.38+z*.22) + 1.1*m.sin(x*.53-z*.24) + .7*m.cos(z*.78)
            hill = max(0, min(1, (1-d)*3.8))
            h = round(4 + hill*shelf*(8.1 + rolling + .2*(26-z)))
            if m.hypot((x-28)/15,(z-42)/5.6)<1:
                h = 3
            row.append(h)
        heights.append(row)
    land.terrain((0,1,0),(56,24,54), "$stone", top=MOSS, soil=TUFF, depth=2, heights=heights)
    land.volume((0,0,0),(56,0,54),lambda x,y,z:BASALT if heights[z][x] else None)
    land.volume((0,4,35),(56,4,51),lambda x,y,z:WATER if heights[z][x]==3 else None)
    # The same cutter clips rock and soil. Keep the pool outside the opening intact.
    cavity = Group()
    cavity.ellipsoid((19,3,15),(37,10,34),STONE)
    cavity.curve([(28,6,23),(28,6,31),(28,6,38)],STONE,radius=[3.8,3.6,3.3])
    s.carve(cavity)
    vault = s.group("vault")
    vault.ellipsoid((20,4,17),(36,4,32), "$stone")
    vault.box((24,4,18),(32,4,32), BRICK)
    vault.box((26,4,25),(30,4,38), BRICK)
    vault.box((27,4,37),(29,4,49), "minecraft:spruce_planks")
    vault.clear((27,5,20),(29,7,48))
    vault.box((26,5,19),(30,5,20), BASALT)
    vault.block((28,6,20), SEA)
    vault.marker("heart","objective",(28,6,20))
    vault.marker("sanctum","waypoint",(28,5,22),facing="north")
    for x,z in ((23,22),(33,22),(23,28),(33,28)):
        vault.box((x,5,z),(x,8,z), AMETHYST)
        vault.block((x,7,z), SEA)
    # A vaulted entrance cut out of a masonry slab. Reuse the arch farther inside.
    arch = s.prefab("arch")
    body = Group().box((-5,0,0),(5,4,1),BRICK)
    body.cylinder((-5,0,0),(5,9,1), BRICK, axis="z")
    opening = Group().box((-3,0,-1),(3,3,2),STONE)
    opening.cylinder((-3,0,-1),(3,7,2),STONE,axis="z")
    arch.boolean("difference",body,opening,cut="air")
    arch.block((0,8,1),LIGHT)
    vault.instance("arch","outer",(28,5,36))
    vault.instance("arch","inner",(28,5,28))
    for x in (24,32):
        vault.box((x,4,36),(x,5,38),BASALT)
        vault.block((x,6,38),LIGHT)
    for z in (39,43,47):
        for x in (26,30):
            vault.box((x,4,z),(x,5,z),WOOD)
            vault.block((x,6,z),"minecraft:lantern")
    vault.weather((19,4,15),(37,14,39), {BRICK:"$patina"},intensity=.53,scale=3.5,wetness=.8,
                  protect=[[(27,4,20),(29,4,38)]])
    s.marker("trail","entrance",(28,5,48),facing="north")
    s.check("path",from_="trail",to="vault/sanctum")
    s.check("clear",from_=(27,5,21),to=(29,7,48))
    s.check("expect",at="vault/heart",block=SEA)
    return heights


def frame(center, angle, scale=1, tilt=.49):
    """Local flower axes. The blossom opens toward the path, not straight up."""
    cs,sn = m.cos(angle),m.sin(angle)
    ct,st = m.cos(tilt),m.sin(tilt)
    def project(r,w=0,h=0):
        a=cs*r-sn*w
        b=sn*r+cs*w
        return (center[0]+a*scale, center[1]+(h*ct-b*st)*scale, center[2]+(b*ct+h*st)*scale)
    return project


def petal(g, f, length, width, arc, material, vein, thickness):
    # Rows follow the midrib, columns follow the cross section.
    patch=[]
    for r,w,y in [(0,.35,0),(.32,1,-2),(.81,1.12,.6),(1,.06,arc)]:
        patch.append([f(length*r, width*w*t, y+abs(t)*w*1.55) for t in (-1,-.25,.25,1)])
    g.surface(patch,material,radius=thickness)
    g.curve([f(length*r,0,h+.7) for r,h in ((0,0),(.32,-2),(.8,.6),(1,arc))],
            vein,kind="bezier",radius=.15)


def flower(parent, center, radius, n, shade, lining, accent):
    s = radius/16
    for i in range(n):
        angle=i*2*m.pi/n
        f=frame(center,angle,s)
        petal(parent,f,16,6,3+.7*(i%3),shade,lining,.63)
    for i in range(n-2):
        angle=(i+.4)*2*m.pi/(n-2)
        petal(parent,frame(center,angle,s),10.6,4.7,6.1,lining,accent,.55)
    # Domed seed head from a Python parameterization, flattened to stamp data.
    seed=frame(center,0,s)
    def dome(u,v):
        a=u*m.tau
        r=4.4*m.cos(v*m.pi/2)
        return seed(r*m.cos(a),r*m.sin(a),1.4+3.3*m.sin(v*m.pi/2))
    parent.parametric(dome,"$pollen",steps=(54,18),radius=.74)
    for i in range(9):
        f=frame(center,i*m.tau/9,s)
        parent.curve([f(2,0,2),f(3.3,0,4.8),f(4,0,6+(i%3)*.45)],"minecraft:yellow_terracotta",
                     radius=.52,kind="bezier")
        parent.block(tuple(round(x) for x in f(4,0,6+(i%3)*.45)),LIGHT)


def growth(s, heights):
    plant=s.group("moon_orchid")
    centers=[(27,11,25),(24,19,22),(26,25,20),(31,31,22),(29,35,24)]
    plant.curve(centers,"$stem",radius=[3.6,2.45,2.0,2.3,3.2])
    for j in range(5):
        path=[]
        for x,y,z in centers:
            a=y*.19+j*m.tau/5
            path.append((x+2.3*m.cos(a), y, z+2.3*m.sin(a)))
        plant.curve(path,TEAL if j%2 else MOSS,radius=.78)
    roots=s.group("roots")
    for i in range(11):
        a=i*m.tau/11+.12
        x,z=round(27+19*m.cos(a)),round(23+16*m.sin(a))
        # Keep the arch's approach clear and roots above the play space.
        if z>=35 and 23<=x<=33:
            continue
        h=heights[z][x]
        path=[(26,18,23),(26+7*m.cos(a-.28),16,23+7*m.sin(a-.28)),
              (26+13*m.cos(a+.15),13,23+12*m.sin(a+.15)),(x,max(5,h),z)]
        roots.curve(path,"$root",radius=[2.4,1.65,1.3,.7])
        roots.curve([(x,y+1.05,z) for x,y,z in path],MOSS,radius=.42)
    # Long tendrils shed small hanging lights.
    for x, y, z in ((16, 26, 22), (37, 25, 26), (35, 25, 16), (21, 24, 16)):
        path=[(27,26,22),(x,y,z),(x+1,y-4,z+1),(x-1,y-7,z+2)]
        plant.curve(path,LEAF,radius=[1.15,.8,.6,.15])
        plant.block((x-1,y-8,z+2),SEA)
    for i in range(7):
        f=frame((25,19+i%3,22),i*m.tau/7,1,tilt=.04)
        petal(plant,f,12+(i%3),4,4+(i%2),"$leaf",MOSS,.55)
    flower(s.group("crown"),(29,35,24),16,10,"$violet","$rose","minecraft:pink_concrete")
    smaller=s.group("satellite")
    smaller.curve([(12,9,32),(10,14,31),(12,20,33)],"$stem",radius=[1.7,1,.92])
    flower(smaller,(12,20,33),7,7,"minecraft:cyan_terracotta","minecraft:light_blue_concrete",SEA)
    rng=Random(132)
    for i in range(76):
        x,z=rng.randint(4,52),rng.randint(3,49)
        if 18 < x < 39 and 15 < z < 51:
            continue
        y=heights[z][x]
        if y < 4:
            continue
        top=y+rng.choice([1,1,2,2,3])
        smaller.ellipsoid((x-1,y,z-1),(x+1,top,z+1),AZALEA if i%3 else MOSS)
        if i%5==0:
            smaller.block((x,top+1,z), "minecraft:pearlescent_froglight")


def design():
    s=Scene("blockstudio:starbloom",SIZE,title="星蕊谷",seed=2701)
    s.material("stone",[[SLATE,5],[TUFF,3],[BASALT,2]],scale=5,detail=.32)
    s.material("patina",[[RUIN,5],["minecraft:cracked_stone_bricks",3],[TUFF,1]])
    s.material("stem",[[TEAL,3],[MOSS,6],[LEAF,2]],scale=5)
    s.material("root",[[ROOT,7],["minecraft:spruce_wood",3]],scale=3)
    s.material("leaf",[[TEAL,6],["minecraft:waxed_weathered_copper",2],[MOSS,3]],scale=5)
    s.material("violet",[["minecraft:magenta_terracotta",3],["minecraft:purpur_block",5],
                         ["minecraft:magenta_concrete",2]],scale=6,detail=.09)
    s.material("rose",[["minecraft:pink_concrete",4],["minecraft:pink_wool",5],
                       ["minecraft:cherry_planks",2]],scale=4,detail=.09)
    s.material("pollen",[["minecraft:yellow_concrete",4],["minecraft:orange_concrete",3],[LIGHT,1]])
    heights=island(s)
    growth(s,heights)
    s.check("connected")
    s.camera("under_arch",(28.5,6.62,36.5),(28.5,6.6,19),fov=74)
    s.camera("nectar",(45,47,44),(29,36,24),fov=76)
    s.camera("trailhead",(35,10,61),(26,22,26),fov=70)
    return s


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",default="out/scenes/starbloom.json")
    args=parser.parse_args()
    scene=design()
    print(json.dumps({"scene":str(scene.save(args.out)),"id":scene.data["id"]}))
