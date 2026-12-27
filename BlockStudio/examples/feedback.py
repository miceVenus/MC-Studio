"""Reversible pixel → component → local edit → fixed camera comparison on the garden example."""
import argparse
import hashlib
from pathlib import Path

from blockstudio import Document, Project, StudioError, compare_views, export_template, pick, render
from blockstudio.common import dumps, load, require, save
from blockstudio.config import profile


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def changed(old,new,prefix):
    modifications={q for q in old.grid.keys() | new.grid.keys() if old.grid.get(q)!=new.grid.get(q)}
    outside=[p for p in modifications if not any(cell and cell.group.startswith(prefix)
             for cell in (old.grid.get(p),new.grid.get(p)))]
    require(not outside,"Unexpected change outside selected petals",examples=outside[:8])
    require(old.markers==new.markers and old.entities==new.entities,"Unrelated marker or entity changed")
    return {"affected":len(modifications),"unrelated":len(outside),"unchanged_markers":len(old.markers)}


def run(scene,image,output,settings=None,x=805,y=100):
    catalog,assets=profile(settings)
    root=Path(output)
    original=Document.read(scene)
    # Document makes all changes in memory. Pass a file name to Project to persist edits with undo.
    project=Project(original,catalog=catalog,strict=bool(settings))
    start=project.scene
    hit=pick(image,x,y)
    require(hit["hit"] and hit["group"].startswith("北冠/crown/outer["),"Choose a visible outer petal",pixel=[x,y])
    camera={"eye":[133,279,105],"target":[96,213,40],"projection":"ortho","ortho_height":52,
            "width":1000,"height":800,"group":"北冠/crown"}
    reports={}
    def capture(tag):
        folder=root/tag
        result=render(project.scene,folder,assets=assets,camera=camera)
        file=Path(result["shots"]["hero"])
        reports[tag]={"png":file.relative_to(root).as_posix(),"sha256":digest(file)}
        return load(file.with_suffix(".camera.json"))
    camera=capture("original")
    edit=project.patch_pixel(image,x,y,{"set":{"params.outer_length":18}})
    reports["single_edit"]={"target":edit["change"]["target"],"delta":edit["delta"],"work":edit["incremental"],
                            **changed(start,project.scene,hit["group"])}
    capture("one_short")
    try:
        project.patch_pixel(image,x,y,{"set":{"params.outer_length":16}},dry_run=True)
    except StudioError as exc:
        require(exc.code=="stale_image","Unexpected failure",detail=exc.as_dict())
        reports["stale_image_rejected"]=True
    else:
        raise RuntimeError("Stale image unexpectedly accepted")
    # Start a separate design branch. No instance patch from the first trial enters this branch.
    project=Project(original,catalog=catalog,strict=bool(settings))
    project.patch({"target":"$scene","set":{"params.outer_length":18}})
    short=project.scene
    capture("all_short")
    result=project.patch({"target":"$scene","set":{"params.outer_length":24}})
    reports["all_edit"]={"delta":result["delta"],"work":result["incremental"],
                         **changed(short,project.scene,"北冠/crown/outer[")}
    capture("restored")
    reports["identical_png"]=reports["restored"]["sha256"]==reports["original"]["sha256"]
    reports["identical_nbt"]=export_template(start)==export_template(project.scene)
    reports["identical_source"]=Document.read(scene)==original
    require(all(reports["identical_"+key] for key in ("png","nbt","source")),"Reversibility check failed")
    for a,b,k in (("original","one_short","single"),("all_short","restored","all")):
        compare_views(root/a/"hero.png",root/b/"hero.png",root/k)
    save(root/"edit.json",{"set":{"params.outer_length":18}})
    save(root/"report.json",{"hit":hit,"camera":camera,**reports})
    return {"ok":True,"report":str(root/"report.json"),"target":hit["component"]["uid"],
            "one_changed":reports["single_edit"]["affected"],"all_changed":reports["all_edit"]["affected"],
            "reversible":True}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene",default="out/scenes/garden/garden.json")
    parser.add_argument("--image",default="out/inverted_garden/review/portrait.png")
    parser.add_argument("--output",default="out/inverted_garden/feedback")
    parser.add_argument("--profile")
    parser.add_argument("--pixel",type=int,nargs=2,default=[805,100])
    args=parser.parse_args()
    print(dumps(run(args.scene,args.image,args.output,args.profile,*args.pixel)))
