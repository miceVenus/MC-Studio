"""Render once per score. Publish only complete, new outputs inside the workspace."""

import base64
import html
import os
import re
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

from studio_common.atomic import publish_atomic
from studio_common.mcp import resolve
from studio_common.project import save, staged_directory

from . import engine

FORMATS = {".wav": "pcm_s16le", ".mp3": "libmp3lame", ".ogg": "libvorbis", ".flac": "flac"}
DEFAULTS = {"render": ".wav", "preview": ".html", "export": "-assets"}


def ffmpeg():
    from imageio_ffmpeg import get_ffmpeg_exe

    return get_ffmpeg_exe()


def encode(wav, dest):
    options = {".ogg": ["-q:a", "6"], ".mp3": ["-b:a", "320k"]}.get(dest.suffix, [])
    engine.command(
        ffmpeg(), "-nostdin", "-v", "error", "-n", "-i", wav, "-c:a", FORMATS[dest.suffix], *options, dest
    )
    if not dest.is_file() or not dest.stat().st_size:
        raise RuntimeError("FFmpeg did not write an audio file")


def _trim_pad(wav, doc, tail):
    """v0.10.2 sometimes adds one silent frame. Only trim an exact, flat audio timeline."""
    if doc.get("form") or any(t["instrument"] != "audio" for t in doc["tracks"]):
        return
    tempo = doc.get("tempo")
    clips = [c for t in doc["tracks"] for c in t.get("clips", [])]
    if not clips or not isinstance(tempo, (int, float)) or tempo <= 0:
        return
    end = max(c.get("start", 0) + c["length"] for c in clips)
    frames = round((60 * end / tempo + tail) * engine.RATE)
    with wave.open(str(wav)) as src:
        if src.getnframes() != frames + 1:
            return
        src.setpos(frames)
        if src.readframes(1) != bytes(src.getnchannels() * src.getsampwidth()):
            return
        src.rewind()
        trimmed = wav.with_suffix(".trim.wav")
        with wave.open(str(trimmed), "wb") as dst:
            dst.setparams(src.getparams()._replace(nframes=frames))
            for i in range(0, frames, 65536):
                dst.writeframesraw(src.readframes(min(65536, frames - i)))
    os.replace(trimmed, wav)


def render(path, doc, wav, tail):
    engine.muser("render", path, "--sample-rate", str(engine.RATE), "--tail", str(tail), "-o", wav)
    _trim_pad(wav, doc, tail)
    with wave.open(str(wav)) as src:
        frames, rate, channels = src.getnframes(), src.getframerate(), src.getnchannels()
        if not frames or rate != engine.RATE or channels != 2:
            raise RuntimeError("Expected non-empty stereo audio at 48 kHz")
        return {"sampleRate": rate, "frames": frames, "channels": channels, "seconds": frames / rate}


def _preview(folder, mixes, tail, dest):
    template = Path(__file__).with_name("preview.html").read_text(encoding="utf-8")
    buttons, players, items = [], [], []
    for index, (path, doc, info) in enumerate(mixes):
        wav = folder / f"{index}.wav"
        audio = render(path, doc, wav, tail)
        flac = wav.with_suffix(".flac")
        encode(wav, flac)
        data = base64.b64encode(flac.read_bytes()).decode("ascii")
        name = html.escape(str(info["name"]))
        buttons.append(
            f'<button aria-pressed="{str(index == 0).lower()}"><b>{"AB"[index]}</b>{name}</button>'
        )
        players.append(
            f'<audio controls preload="auto" aria-label="{name}" '
            f'{"hidden" if index else ""} src="data:audio/flac;base64,{data}"></audio>'
        )
        items.append({"source": info["source"], **audio})
    body = '<div class="mixes">' + "".join(buttons) + "</div>" + "".join(players)
    dest.write_text(template.replace("<!--mixes-->", body), encoding="utf-8")
    return {"mixes": items}


def _export(path, doc, dest, event, tail):
    if not re.fullmatch(r"[a-z0-9_][a-z0-9_.-]*:[a-z0-9_][a-z0-9_.-]*", event):
        raise ValueError("Use a lowercase resource event, e.g. --event demo:house")
    namespace, key = event.split(":")
    # Dots in event IDs are intentional. Never accept file paths in a sound event.
    if any(
        part.endswith(".") or re.fullmatch(r"(con|prn|aux|nul|com[1-9]|lpt[1-9])", part.split(".")[0])
        for part in (namespace, key)
    ):
        raise ValueError("Reserved resource name")
    rel = Path("assets") / namespace
    sound = rel / "sounds" / "music" / (key + ".ogg")
    manifest = {key: {"sounds": [{"name": f"{namespace}:music/{key}", "stream": True}]}}
    with staged_directory(dest) as stage:
        wav = stage / "render.wav"
        audio = render(path, doc, wav, tail)
        (stage / sound).parent.mkdir(parents=True)
        encode(wav, stage / sound)
        wav.unlink()
        save(stage / rel / "sounds.json", manifest)
    return {**audio, "event": event, "sound": sound.as_posix(), "manifest": (rel / "sounds.json").as_posix()}


def produce(root, action, score, *, output=None, reference=None, tail=0, event=None):
    path, doc, info = score
    stem = path.name.removesuffix(engine.SUFFIX)
    name = output if output is not None else "out/music/" + stem + DEFAULTS[action]
    dest = resolve(root, name)
    engine.unused(dest)
    if action == "export":
        details = _export(path, doc, dest, event if event is not None else "mcstudio:" + stem.lower(), tail)
    else:
        if action == "render" and dest.suffix not in FORMATS:
            raise ValueError("Render to .wav, .flac, .ogg or .mp3")
        if action == "preview" and dest.suffix != ".html":
            raise ValueError("Preview output must end in .html")
        mixes = [score]
        if reference is not None:
            mixes.insert(0, engine.load(root, reference))
        dest.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=dest.parent) as tmp:
            folder = Path(tmp)
            ready = folder / ("mix" + dest.suffix)
            if action == "preview":
                details = _preview(folder, mixes, tail, ready)
            else:
                wav = ready.with_suffix(".wav")
                details = render(path, doc, wav, tail)
                if ready != wav:
                    encode(wav, ready)
            publish_atomic(ready, dest, replace=False)
    return {"source": info["source"], "output": dest.relative_to(root).as_posix(), **details}
