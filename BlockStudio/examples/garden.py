"""An original, editable BlockStudio field test for the WEB garden brief.

Uses only registry IDs. No pack textures, templates or game files are distributed.
Run python -m examples.garden to author the documents, then build with a local AoA profile.
"""
from __future__ import annotations

import argparse
import math as m
from pathlib import Path

from blockstudio import Group, Scene
from blockstudio.common import dumps, save

ORIGIN=(-96,0,-96)
SIZE=(192,256,192)
IVORY="minecraft:smooth_quartz"
BONE="minecraft:quartz_bricks"
PALE="minecraft:calcite"
BRASS="minecraft:gold_block"
BRONZE="minecraft:waxed_cut_copper"
MINT="minecraft:waxed_oxidized_cut_copper"
PASTEL="minecraft:waxed_weathered_cut_copper"
TEAL="minecraft:dark_prismarine"
GLOW="minecraft:ochre_froglight"
LAMP="aoa3:ivory_jade_lamp[lit=true,toggleable=false]"
SOUL="minecraft:sea_lantern"
GLASS="minecraft:light_blue_stained_glass"
CYAN="minecraft:cyan_stained_glass"
WATER="minecraft:water[level=0]"
STEM="aoa3:giant_plant_stem"
GARDEN="aoa3:gardencia_bricks"
ROSE="aoa3:rosidian_bricks"
SUN="aoa3:yellow_petals"
SKY="aoa3:blue_petals"
ICE="aoa3:light_blue_petals"
INK="aoa3:black_petals"
FLAME="aoa3:red_petals"
GOLD="minecraft:yellow_concrete"
LEAF="minecraft:moss_block"
PETROL="minecraft:warped_wart_block"
NIGHT="minecraft:polished_blackstone_bricks"
PLUM="minecraft:purple_terracotta"
BASALT="minecraft:polished_basalt"
VIOLET="minecraft:amethyst_block"
DUSK="minecraft:deepslate_tiles"
GREEN="minecraft:green_terracotta"
AQUA="minecraft:cyan_concrete"
CHERRY="minecraft:cherry_leaves[persistent=true]"
RED="minecraft:red_stained_glass"
FIRE="minecraft:shroomlight"
RUBY="minecraft:red_concrete"
STEEL="minecraft:polished_deepslate"
BLUSH="minecraft:pink_terracotta"
GRAY="minecraft:tuff_bricks"
VINE="minecraft:vine"
AIR="minecraft:air"
TAU=m.tau


def scene(name,**params):
    s=Scene("blockstudio:"+name,SIZE,origin=ORIGIN,space="world",params=params,seed=7421)
    s.material("stone",[(BONE,11),(IVORY,12),(PALE,4)],scale=4)
    s.material("shadow",[(DUSK,9),(NIGHT,12),(BASALT,1)],scale=6)
    s.material("copper",[(MINT,9),(PASTEL,5),(TEAL,2)],scale=5)
    s.material("bark",[(STEM,9),(GREEN,4),(LEAF,2)],scale=3)
    return s


def disk(g,x,y,z,r,block,*,ring=False,h=1):
    g.cylinder((x-r,y,z-r),(x+r,y+h-1,z+r),block,hollow=ring)


def polar(angle,r,y,x=0,z=0):
    return (round(x+r*m.cos(angle)),y,round(z+r*m.sin(angle)))


def walkArc(g,r,y,a,b,material,rad=.62,x=0,z=0):
    pts=[polar(a+(b-a)*i/24,r,y,x,z) for i in range(25)]
    g.curve(pts,material,kind="polyline",radius=rad)


def skylight(g):
    disk(g,0,111,0,8,BRONZE)
    disk(g,0,111,0,7,GLASS)
    ring=g.radial("oculus",12,(0,111,0))
    ring.line((2,0,0),(8,0,0),MINT)
    ring.block((8,1,0),BRASS)
    disk(g,0,112,0,8,IVORY,ring=True)
    disk(g,0,112,0,2,BRONZE,ring=True)
    g.box((-3,111,21),(3,111,27),BRONZE)
    g.box((-2,111,22),(2,111,26),CYAN)
    for x,z in ((-4,24),(4,24),(0,20),(0,28)):
        disk(g,x,111,z,1,IVORY)
    g.block((-2,111,26),AIR)
    g.marker("dive","trigger",(-2,112,22),to=(2,112,26),action="dive")


def sunhouse():
    s=scene("glass_hall")
    g=s.group("terrace")
    for y,r,b in ((108,28,MINT),(109,30,TEAL),(110,31,BRONZE),(111,31,"$stone")):
        disk(g,0,y,0,r,b,ring=y<111)
    for radius,ink in [(30,MINT),(29,PASTEL),(26,BRONZE),(17,ROSE),(15,BRASS),(10,TEAL)]:
        disk(g,0,111,0,radius,ink,ring=True)
    g.box((-8,110,28),(8,111,33),IVORY)
    g.box((-9,111,32),(9,111,32),BRONZE)
    g.box((-1,111,-30),(1,111,31),BONE)
    g.box((-30,111,-1),(30,111,1),BONE)
    skylight(g)
    ribs=s.group("orangery")
    # Shallow glass shell with a raised copper lantern.
    def roof(x,y,z):
        h=y-128
        if h<0:
            return
        q=(x*x+z*z)/30**2+(h/17)**2
        if 1>=q and ((x*x+z*z)/29**2+(h/16)**2>1):
            return GLASS if h<14 else CYAN
    ribs.volume((-30,128,-30),(30,145,30),roof)
    for i in range(12):
        a=(i+.5)*TAU/12
        c=ribs.group(f"rib_{i+1:02}")
        x,_,z=polar(a,29,0)
        for y,w,h,b in [(112,2,2,"$stone"),(114,2,1,BRONZE),(115,1,10,IVORY),
                         (125,1,1,BRASS),(126,2,2,PASTEL),(128,2,1,MINT)]:
            disk(c,x,y,z,w,b,h=h)
        c.line(polar(a,30,115),polar(a,30,125),BRONZE)
        c.block(polar(a,31,116),LAMP)
        c.curve([polar(a,31,127),polar(a,30,134),polar(a,23,141),polar(a,7,146)],
                "$copper",kind="bezier",radius=1.35)
        c.curve([polar(a,32,126),polar(a,31,136),polar(a,22,144),polar(a,5,147)],
                BRONZE,kind="bezier",radius=.58)
        c.curve([polar(a,29,117),polar(a+.018,29,130),polar(a+TAU/12-.018,29,130),polar(a+TAU/12,29,117)],
                MINT,kind="bezier",radius=1.15)
        c.curve([polar(a,29,119),polar(a+.07,30,125),polar(a+.19,30,127),polar(a+TAU/24,30,128)],
                BRASS,kind="bezier",radius=.58)
        c.line((x,129,z),(x,132,z),BRONZE).block((x,133,z),GLOW)
        if i%3!=2:
            for j in range(1,16):
                angle=a+TAU/12*j/16
                c.line(polar(angle,29,113),polar(angle,29,126),GLASS)
                c.block(polar(angle,29,112),MINT)
    for y,r,mat in [(127,30,IVORY),(128,31,MINT),(129,30,BRONZE),(142,17,PASTEL),
                    (145,9,MINT),(146,8,BRONZE),(147,6,TEAL),(148,5,PASTEL)]:
        disk(ribs,0,y,0,r,mat,ring=True)
    ribs.ellipsoid((-4,145,-4),(4,154,4),CYAN,hollow=True)
    for i in range(8):
        a=i*TAU/8
        ribs.curve([polar(a,5,148),polar(a,4,154),(0,157,0)],MINT,kind="bezier",radius=.75)
    ribs.line((0,154,0),(0,160,0),BRASS).block((0,161,0),GLOW)
    beds=s.group("beds")
    for sign in (-1,1):
        for i,z in enumerate((-13,-6,6,13)):
            x=sign*15
            beds.box((x-5,112,z-2),(x+5,113+i%2,z+2),GARDEN)
            beds.box((x-4,113+i%2,z-1),(x+4,113+i%2,z+1),LEAF)
            for u in range(-3,4,2):
                beds.block((x+u,114+i%2,z),"minecraft:flowering_azalea")
            beds.block((x+sign*4,114+i%2,z),GLOW)
            if i in (1,2):
                beds.marker(f"pod_{sign}_{i}","monster",(x,115+i%2,z),entity="aoa3:pod_plant")
    beds.block((14,112,-18),"aoa3:petal_crafting_station")
    beds.marker("station","workstation",(14,112,-18))
    beds.marker("treasure","chest",(16,112,-17))
    beds.block((16,112,-17),"minecraft:chest[facing=south]",nbt={"id":"minecraft:chest","Items":[]})
    # Rose trees break up the rhythm of the peripheral columns.
    for i in (1,4,7,10):
        a=i*TAU/12
        x,_,z=polar(a,23,113)
        beds.line((x,112,z),(x,119,z),"minecraft:cherry_log")
        beds.ellipsoid((x-3,117,z-3),(x+3,121,z+3),CHERRY)
    return s


def spire(g,x,z,foot,top,r,index):
    """Inverted tower. Base, repeating indented lancets and a ribbed point."""
    g=g.group(f"spire_{index}",(x,foot,z))
    height=top-foot
    neck=max(6,round(height*.39))
    for y in range(neck):
        w=round(r*(y/neck)**1.55)
        disk(g,0,y,0,w,PLUM if y%7==0 else INK,ring=w>=2)
    disk(g,0,neck,0,r,"$shadow",ring=True,h=height-neck)
    for y,thick,material in [(neck-2,0,VIOLET),(neck,1,NIGHT),(neck+1,1,PLUM),
                             (neck+3,0,BASALT),(height-5,0,ROSE),(height-3,1,NIGHT),(height-1,1,DUSK)]:
        disk(g,0,y,0,r+thick,material,ring=True)
    for j in range(4):
        a=j*TAU/4
        b=a+TAU/8
        g.line(polar(a,r,neck+5),polar(a,r,height-6),CYAN)
        for y in range(neck+5,height-5,6):
            g.block(polar(a,r,y),SOUL)
        g.line(polar(b,r+.45,neck-2),polar(b,r+.45,height-1),BASALT)
        g.curve([polar(b,0,0),polar(b,r*.47,neck*.7),polar(b,r+1,neck)],NIGHT,kind="bezier",radius=.72)
    g.block((0,0,0),VIOLET)


def black_court():
    s=scene("countervault")
    floor=s.group("arena")
    disk(floor,0,45,0,26,"$shadow",ring=True,h=2)
    disk(floor,0,47,0,27,"$shadow")
    for r,mat in ((27,STEEL),(26,PLUM),(23,BASALT),(19,ROSE),(18,VIOLET),(17,NIGHT),(7,PLUM),(6,BRONZE)):
        disk(floor,0,47,0,r,mat,ring=True)
    petals=floor.radial("inlay",6,(0,47,0),start=-90)
    for v in (-1,1):
        petals.curve([(4,0,0),(9,0,5*v),(15,0,4*v),(18,0,0)],PLUM,kind="bezier",radius=.6)
    for sign,mat,light in [(-1,BRASS,GLOW),(1,SKY,SOUL)]:
        floor.line((sign*5,47,0),(sign*26,47,0),mat)
        for r in (8,13,18,23):
            floor.block((sign*r,47,0),light)
            floor.block((sign*(r+1),47,1),mat).block((sign*(r+1),47,-1),mat)
    # Apply the water and its lining last so the vault ribs cannot intrude into the catch basin.
    pool=Group()
    pool.box((-9,46,18),(12,47,30),NIGHT)
    pool.box((-6,43,18),(6,47,30),TEAL)
    pool.box((-6,47,18),(6,47,30),IVORY)
    pool.box((-5,44,19),(5,47,29),WATER)
    for x in (-4,0,4):
        for z in (20,24,28):
            pool.block((x,43,z),SOUL)
    pool.marker("arrival","fallback_spawn",(8,48,23),facing="north")
    pool.marker("catch","mechanism",(-5,44,19),to=(5,47,29),action="safe_water")
    base=s.group("reverse_crown")
    for y in range(19,47):
        w=round(1+24*((y-19)/28)**1.64)
        disk(base,0,y,0,w,INK if y<39 else "$shadow",ring=True)
    for y,r in [(29,6),(37,14),(41,18),(44,23),(46,27)]:
        disk(base,0,y,0,r,PLUM if y<42 else NIGHT,ring=True)
    ribs=base.radial("ribs",12,(0,19,0))
    ribs.curve([(0,0,0),(4,18,0),(16,21,0),(27,27,0)],BASALT,kind="bezier",radius=1.0)
    wall=s.group("keep")
    for y,r,block in ((107,30,NIGHT),(106,31,DUSK),(105,30,PLUM),(104,29,BASALT),(100,30,NIGHT),(94,29,INK)):
        disk(wall,0,y,0,r,block,ring=True)
    for i in range(12):
        angle=(i+.5)*TAU/12
        x,_,z=polar(angle,29,0)
        y=24 if i in (1,4,7,10) else 39 if i%3==0 else 55
        spire(wall,x,z,y,108,5 if i%3==1 else 3,i)
        c=wall.group(f"ogive_{i}")
        for direction in (-1,1):
            a=angle+direction*TAU/24
            c.curve([polar(angle,29,69),polar(angle,29,90),polar(a,29,93)],NIGHT,kind="bezier",radius=1.65)
            c.curve([polar(angle,30,80),polar(a,30,95),polar(a,30,103)],PLUM,kind="bezier",radius=.8)
        c.curve([polar(angle,27,108),polar(angle,24,95),polar(angle,19,95),polar(angle,17,75)],
                 "$shadow",kind="bezier",radius=[2.8,2.1,1.4,.5])
    # Inner hanging points stay above both the combat volume and the southern sightline.
    for i in range(6):
        x,_,z=polar(-m.pi/2+i*TAU/6,16,0)
        spire(wall,x,z,71,108,3,20+i)
    for y in (70,71):
        for r in (23,24,25,26,27):
            walkArc(wall,r,y,m.pi,TAU,NIGHT)
    for a in range(0,180,15):
        wall.block(polar(m.radians(180+a),24,72),SOUL)
    # Six hanging keystones cast light into the arena.
    for i in range(6):
        x,_,z=polar(i*TAU/6,20,0)
        wall.line((x,83,z),(x,94,z),"minecraft:chain")
        wall.ellipsoid((x-1,80,z-1),(x+1,82,z+1),SOUL)
    bud=s.group("red_bud",(0,48,0))
    disk(bud,0,0,0,5,PLUM)
    disk(bud,0,1,0,4,NIGHT)
    bud.block((0,2,0),"aoa3:vinocorne_shrine")
    petals=bud.radial("husk",8,start=22.5)
    hull=[[(2,1,t*.4),(7,4,t*2.6),(5,11,t*2.5),(1,14,t*.25)] for t in (-1,0,1)]
    petals.loft(hull,FLAME,thickness=[1,2.2,1],uid="red_leaf")
    petals.curve([(1,1,0),(9,5,0),(3.5,11,0),(.6,15,0)],RED,kind="bezier",radius=.9,uid="sheen")
    petals.curve([(2,0,0),(7,1,0),(6,5,0),(6,8,0)],INK,kind="bezier",radius=[1.2,1,.8,.15],uid="claw")
    for y,r in [(3,4),(5,5),(7,5),(9,4),(11,3),(13,2)]:
        disk(bud,0,y,0,r,FIRE,ring=True)
    bud.ellipsoid((-1,13,-1),(1,15,1),RUBY)
    bud.marker("heart","mechanism",(0,9,0),action="awaken",reach=24)
    bud.marker("boss","boss",(0,0,8),facing="north")
    bud.marker("fight","boss_bounds",(-18,0,-18),to=(18,20,18),radius=18)
    bud.marker("patrol","patrol",(0,0,13),path=[(-13,0,0),(0,0,-13),(13,0,0),(0,0,13)])
    s.append("group",name="basin",nodes=pool.nodes)
    return s

def petal_rails(angle):
    # The eastern blossom opens toward the bridge.
    sine, cosine = m.sin(angle), m.cos(angle)

    def side(r, t, h):
        z = r * cosine - t * sine
        y = r * sine + t * cosine
        return [6 - h, y * .83 + 7, z]

    return [
        [side(1, w * .2, 0), side(9, w * 5, 1 + w * w), side(14, w * 5, 4 + w * w), side(17, w * .2, 7)]
        for w in (-1, 0, 1)
    ]


def wings():
    s=scene("wings")
    for sign,label,flower in ((-1,"daysee",SUN),(1,"blue_throat",SKY)):
        x=sign*64
        g=s.group(label,(x,120,0))
        disk(g,0,-3,0,10,"$bark",h=2)
        disk(g,0,-1,0,12,"$stone")
        disk(g,0,-1,0,11,TEAL,ring=True)
        disk(g,0,-1,0,7,BRONZE,ring=True)
        for r in (2,4,6,8):
            disk(g,0,-(13-r),0,r,STEM,ring=True)
        g.curve([(0,-1,0),(0,-13,4),(-9*sign,-19,7),(-20*sign,-30,0)],"$bark",
                radius=[5,3,2,1],kind="bezier")
        g.curve([(-5*sign,-4,0),(-14*sign,-19,-3),(-27*sign,-20,-4),(-33*sign,-14,0)],
                GREEN,radius=[2.6,2.2,1.4,2],kind="bezier")
        for z in (-1,1):
            g.curve([(9*sign,-1,0),(8*sign,-6,5*z),(6*sign,-15,10*z),(5*sign,-25,10*z)],
                    LEAF,radius=[1.7,1.5,.9,.2])
        if sign<0:
            petals=g.radial("rays",12,start=15)
            rails=[[(5,-2,.25*t),(11,-3+t*t*2,t*3.8),(14,-2+t*t,t*4),(18,1,.2*t)] for t in (-1,0,1)]
            petals.loft(rails,flower,thickness=[1,2.6,1],uid="petal")
            petals.curve(rails[1],GOLD,kind="bezier",radius=.45,uid="line")
            for xx in (-5,5):
                for z in (-5,5):
                    disk(g,xx,-1,z,3,GARDEN)
                    disk(g,xx,-1,z,2,LEAF)
                    g.block((xx,0,z),"minecraft:flowering_azalea")
            g.box((-6,-1,-5),(-3,-1,5),WATER)
            g.ellipsoid((-2,-1,-2),(2,2,2),SUN)
            disk(g,0,2,0,1,GLOW)
            g.marker("daysee","monster",(0,3,0),facing="east",encounter="west")
        else:
            for i in range(10):
                rails = petal_rails((i + .5) * TAU / 10)
                blade=g.group(f"blue_{i:02}")
                blade.loft(rails,flower if i%2 else ICE,thickness=[1,3,1])
                blade.curve(rails[1],AQUA,kind="bezier",radius=.45)
            g.ellipsoid((2,3,-3),(7,10,3),SKY)
            g.ellipsoid((1,4,-2),(3,9,2),SOUL)
            g.box((-2,0,-1),(0,3,1),TEAL)
            g.marker("wizard","monster",(-1,4,0),facing="west",encounter="east")
        g.marker("cache","chest",(8,0,-3))
        g.block((8,0,-3),"minecraft:chest[facing=north]",nbt={"id":"minecraft:chest","Items":[]})
    return s


def sky_flower():
    s=scene("north_crown",outer_length=24)
    tower=s.group("stem",(0,112,-56))
    for i in range(8):
        a=(i+.5)*TAU/8
        path=[polar(a+j*.42,7+round(1.5*m.sin(j)),j*8) for j in range(13)]
        tower.curve(path,"$bark",radius=[1.5 if i%2==0 else 1.2]*13)
    for i in (0,32,64,96):
        for r in range(6,10):
            disk(tower,0,i-1,0,r,MINT if r==9 else LEAF,ring=True)
        ring=tower.radial(f"buds_{i}",8,(0,i-2,0),start=i*.68)
        rails=[[(3,0,k*.2),(9,1+k*k,k*3),(13,1,k*4),(15,4,k*.1)] for k in (-1,0,1)]
        ring.loft(rails,LEAF if i<96 else GOLD,thickness=[1,2,1])
        ring.block((9,1,0),LAMP)
    for y in range(95):
        for x,z in ((-1,0),(1,0),(0,1),(0,-1)):
            tower.block((x,y,z),GLASS if y%4 else TEAL)
        tower.block((0,y,0),WATER)
    tower.block((0,-1,0),"minecraft:soul_sand")
    tower.clear((0,0,1),(0,1,1))
    tower.clear((4,0,5),(4,3,10))
    tower.box((2,-1,5),(5,-1,10),IVORY)
    tower.marker("ascent","waypoint",(4,0,4))
    crown=s.group("crown",(0,208,-56))
    for j in range(3):
        inner=j>0
        tip={"$expr":"outer_length"} if not inner else 20-j*3
        h=[5,10,13][j]
        start=[0,15,30][j]
        ring=crown.radial(["outer","inner","corona"][j],14-j*3,(0,0,0),start=start)
        rails=[[(2,-1,t*.25),(10-j,(-4+j)+abs(t)*3,t*(4.9-j*.55)),
                (14-j*2,h-5+abs(t)*2.4,t*(6.7-j)),(tip,h,.25*t)] for t in (-1,0,1)]
        ring.loft(rails,[SUN,GOLD,SUN][j],thickness=[[1,1,1],[3.4,2.8,1.15],[1,1,1]],
                  twist={"$expr":"6 + 4 * cos(index * 2)"},uid="blade")
        ring.curve(rails[1],GOLD if j!=1 else SUN,kind="bezier",radius=[1,1,.7,.35],uid="rib")
        ring.curve(rails[0],BRONZE,kind="bezier",radius=.27,uid="trim")
    crown.ellipsoid((-6,-1,-6),(6,5,6),BRONZE)
    crown.clear((3,-1,3),(6,6,6))
    crown.box((3,-1,3),(6,-1,6),BONE)
    crown.box((3,-2,4),(4,-1,5),IVORY)
    crown.clear((4,-3,3),(4,4,3))
    crown.block((4,-2,3),BONE)
    for i in range(12):
        a=i*TAU/12
        end=polar(a,5,11+i%4*2)
        crown.curve([(0,2,0),polar(a,3,7),end],BRASS,kind="bezier",radius=.62)
        x,y,z=end
        crown.ellipsoid((x-1,y-1,z-1),(x+1,y+1,z+1),GLOW)
    crown.marker("lotto","npc",(5,0,5),facing="south",profession="lotto")
    return s


def walkway(g,points,width=3,base=BONE,edge=MINT,lighting=False):
    # Exact integer foot positions, with a deterministic step distribution.
    surfaces={}
    trims={}
    for left,right in zip(points,points[1:]):
        dx,dy,dz=(b-a for a,b in zip(left,right))
        steps=max(abs(dx),abs(dz))
        for i in range(steps+1):
            t=i/steps
            x=round(left[0]+dx*t)
            z=round(left[2]+dz*t)
            y=round(left[1]+dy*t)
            along=abs(dx)>abs(dz)
            for d in range(-width//2+1,width//2+1):
                xx,zz=x+(0 if along else d),z+(d if along else 0)
                surfaces[xx,zz]=y
            for d in (-width//2,width//2+1):
                xx,zz=x+(0 if along else d),z+(d if along else 0)
                trims[xx,zz]=y
    rows=[]
    for (x,z),y in sorted(trims.items()):
        if (x,z) in surfaces:
            continue
        rows.append([x,y-1,z,1])
        if lighting and (x+3*z)%11==0:
            rows.extend(([x,y,z,1],[x,y+1,z,2]))
    for (x,z),y in sorted(surfaces.items()):
        rows.append([x,y-1,z,0])
        for j in range(4):
            rows.append([x,y+j,z,3])
    g.stamp([base,edge,LAMP,AIR],rows)


def routes():
    s=scene("promenades")
    start=s.group("south_cliff")
    # The spawn landing projects out over empty air in front. It does not bisect the sight line.
    start.box((-9,99,89),(12,103,95),GRAY)
    start.box((-9,103,89),(12,103,95),LEAF)
    start.box((-3,103,88),(3,103,94),IVORY)
    for i in range(-3,4):
        start.block((i,104,95),"minecraft:oxeye_daisy")
    start.marker("start","entrance",(0,104,88),facing="north")
    start.marker("return","trigger",(-2,104,93),to=(2,106,95),action="return")
    bridge=s.group("bridge")
    walkway(bridge,[(5,104,76),(-22,104,76)],3,IVORY,TEAL)
    walkway(bridge,[(0,104,88),(6,104,88),(6,104,76),(0,104,76),
                     (0,104,72),(0,112,56),(0,112,28)],5,IVORY,BRONZE,True)
    # Open the first two rows, otherwise the bridge lip hides the heart.
    bridge.omit((-2,103,85),(2,104,87))
    for x in (-3,3):
        bridge.curve([(x,110,32),(x,97,51),(x,103,73)],TEAL,kind="bezier",radius=.65)
    bridge.marker("door","waypoint",(0,112,30))
    for side in (-1,1):
        tag="west" if side<0 else "east"
        g=s.group(tag)
        flower=GOLD if side<0 else SKY
        walkway(g,[(side*22,112,0),(side*30,112,0),(side*49,120,0),(side*64,120,0)],5,IVORY,flower,True)
        walkway(g,[(side*64,120,0),(side*54,116,-32),(side*18,112,-56),(0,112,-56)],4,TEAL,MINT)
        steps=g.group("roots")
        route=[(side*64,120,0),(side*64,120,2),(side*64,96,26),(side*64,96,28),
               (side*62,96,28),(side*38,72,28),(side*36,72,28),(side*36,72,26),
               (side*36,48,2),(side*36,48,0),(side*17,48,0)]
        walkway(steps,route,3,STEEL,flower,True)
        for a,b in zip(route,route[1:]):
            if m.dist(a,b)>10:
                x,y,z=a
                X,Y,Z=b
                steps.curve([(x,y-3,z),((x+X)*.5,(y+Y)*.5-6,(z+Z)*.5),(X,Y-3,Z)],"$bark",radius=1.8)
        g.marker("wing","waypoint",(side*64,120,0))
        g.marker("gallery","waypoint",(side*36,72,28))
        g.marker("floor","waypoint",(side*18,48,0))
        walkway(g,[(side*36,72,28),(side*30,72,18),(side*25,72,0)],3,NIGHT,PLUM)
        walkway(g,[(side*36,48,0),(side*15,48,0)],3,DUSK,PLUM)
        g.line((side*36,47,0),(side*15,47,0),flower)
        if side>0:
            walkway(g,[(32,106,0),(53,111,0),(58,111,6)],2,TEAL,SKY)
    north=s.group("north")
    walkway(north,[(0,112,-22),(0,112,-49),(4,112,-49),(4,112,-52)],5,BONE,MINT)
    north.marker("tower","waypoint",(4,112,-52))
    # Cut the climb through the ribs and crown after all five subprojects meet.
    spiral=[(x,4) for x in range(4,-4,-1)]+[(-4,z) for z in range(4,-4,-1)]
    spiral+=[(x,-4) for x in range(-4,4)]+[(4,z) for z in range(-4,4)]
    stair=north.group("helix",(0,112,-56))
    for i in range(97):
        x,z=spiral[i%32]
        facing=("west","north","east","south")[(i//8)%4]
        stair.block((x,i-1,z),f"minecraft:quartz_stairs[facing={facing}]" if i%8 else BONE)
        stair.block((x,i-2,z),LAMP if i%4==0 else STEM)
        stair.clear((x,i,z),(x,i+3,z))
    well=north.group("well",(0,48,-26))
    well.box((-3,-1,-2),(3,-1,2),TEAL)
    well.box((-2,0,-1),(2,63,1),CYAN,hollow=True)
    well.box((-1,0,0),(-1,63,0),WATER)
    well.line((0,0,0),(0,63,0),TEAL)
    well.line((1,0,0),(1,63,0),"minecraft:ladder[facing=east]")
    well.block((-1,-1,0),"minecraft:soul_sand")
    well.clear((-1,0,1),(1,1,1))
    for y in range(0,64,8):
        well.block((0,y,1),SOUL)
    well.marker("elevator","mechanism",(-1,0,0),to=(-1,63,0),action="ascend")
    well.clear((1,64,0),(1,65,0))
    flight=s.group("flight")
    flight.clear((7,48,25),(13,56,35))
    flight.clear((-2,48,22),(2,110,26))
    flight.marker("landing","fallback_spawn",(10,48,28),facing="north")
    return s

def main_scene():
    s=scene("inverted_garden",outer_length=24)
    s.data["title"]="倒悬花园"
    for filename,label in [("glass_hall","切花大厅"),("countervault","反穹庭"),("wings","双翼"),("north_crown","北冠"),("promenades","桥廊")]:
        options={"params":{"outer_length":{"$param":"outer_length"}}} if filename=="north_crown" else {}
        s.reference(filename+".json",label,ORIGIN,**options)
    def local(p):
        return tuple(a-b for a,b in zip(p,ORIGIN))
    for key,eye,target,fov in [
        ("approach",(.5,105.62,88.5),(.5,83,0),76),
        ("bud",(.5,105.62,88.5),(.5,57,.5),48),
        ("balcony",(-22,105.62,76.5),(0,95,0),77),
        ("pool",(5.5,49.62,18.5),(0,61,0),78),
        ("oculus",(1.5,50,-9),(0,112,0),72),
        ("hall",(.5,113.62,28.5),(0,120,0),78),
        ("north",(6,209.62,-47),(0,110,6),72),
    ]:
        s.camera(key,local(eye),local(target),fov=fov)
    s.camera("portrait",local((122,156,255)),local((0,125,0)),ortho_height=238)
    return s


def analysis_plan():
    checks=[
        {"name":"south_sight","kind":"sight","from":"桥廊/south_cliff/start","to":"反穹庭/red_bud/heart",
         "target_group":"反穹庭/red_bud"},
        {"name":"window","kind":"empty","from":[-2,48,22],"to":[2,110,26]},
        {"name":"pool_sources","kind":"filled","from":[-5,44,19],"to":[5,47,29],"block":WATER},
        {"name":"fly","kind":"empty","from":[7,48,25],"to":[13,56,35]},
        {"name":"bridge","kind":"path","from":"桥廊/south_cliff/start","to":"桥廊/bridge/door"},
        {"name":"tower","kind":"path","from":"桥廊/north/tower","to":"北冠/crown/lotto"},
        {"name":"boss","kind":"path","from":[-10,48,10],"to":[10,48,10],"entity":{"width":3,"height":5}},
        {"name":"pool","kind":"path","from":[10,48,28],"to":[0,48,11]},
    ]
    for wing in ("east","west"):
        checks.extend([
            {"name":wing+"_bridge","kind":"path","from":"桥廊/bridge/door","to":f"桥廊/{wing}/wing"},
            {"name":wing+"_upper","kind":"path","from":f"桥廊/{wing}/wing","to":f"桥廊/{wing}/gallery"},
            {"name":wing+"_lower","kind":"path","from":f"桥廊/{wing}/gallery","to":f"桥廊/{wing}/floor"},
            {"name":wing+"_arena","kind":"path","from":f"桥廊/{wing}/floor","to":[0,48,11]},
            {"name":wing+"_north","kind":"path","from":f"桥廊/{wing}/wing","to":"桥廊/north/tower"}])
    return {"space":"world","checks":checks,"limit":9,"maps":[{"layer":48,"region":[-40,-36,40,36],"scale":10},
        {"layer":112,"region":[-67,-61,67,42],"scale":6,"sky":True}]}


def author(folder):
    folder=Path(folder)
    for s in (sunhouse(),black_court(),wings(),sky_flower(),routes()):
        s.save(folder/(s.data["id"].split(":")[1]+".json"))
    save(folder/"analysis.json",analysis_plan())
    return main_scene().save(folder/"garden.json")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("-o","--out",default="out/scenes/garden")
    args=parser.parse_args()
    print(dumps({"scene":str(author(args.out))}))
