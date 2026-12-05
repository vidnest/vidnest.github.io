#!/usr/bin/env python3
"""VidNest free-first offline renderer. Piper TTS + optional Pollinations images + FFmpeg QA."""
import argparse, hashlib, json, math, re, shutil, subprocess, sys, time, urllib.parse, urllib.request
from pathlib import Path

FPS=30
PAD=.35
SIZES={"9:16":(720,1280),"16:9":(1280,720),"1:1":(1080,1080)}
COLORS=["172a46","203a43","34304a","3b4252","243447","283618"]
STYLE="cinematic composition, detailed environment, natural lighting, no text, no logos, no watermark"

def run(cmd,cwd=None,capture=False):
    p=subprocess.run(cmd,cwd=cwd,capture_output=True,text=True)
    if p.returncode: raise RuntimeError(f"Command failed: {' '.join(map(str,cmd))}\n{p.stderr[-2000:]}")
    return p.stdout if capture else p.stderr

def probe(p):
    return json.loads(run(["ffprobe","-v","error","-show_format","-show_streams","-of","json",str(p)],capture=True))

def duration(p): return float(probe(p)["format"]["duration"])

def split_scenes(text,max_words=38):
    text=text.replace("\r\n","\n").strip()
    paras=[p.strip() for p in re.split(r"\n\s*\n",text) if p.strip()]
    if len(paras)==1 and "\n" in paras[0]: paras=[p.strip() for p in paras[0].splitlines() if p.strip()]
    out=[]
    for para in paras:
        cur=[]
        for sentence in re.split(r"(?<=[.!?])\s+",re.sub(r"\s+"," ",para)):
            if cur and len(" ".join(cur+[sentence]).split())>max_words:
                out.append(" ".join(cur)); cur=[]
            cur.append(sentence)
        if cur: out.append(" ".join(cur))
    return out

def valid_image(path):
    try:
        s=next(x for x in probe(path)["streams"] if x["codec_type"]=="video")
        return int(s["width"])>=256 and int(s["height"])>=256
    except Exception: return False

def valid_audio(path):
    try:
        info=probe(path)
        stream=next(s for s in info["streams"] if s["codec_type"]=="audio")
        return float(info["format"]["duration"])>0 and int(stream.get("sample_rate",0))>0
    except Exception: return False

def valid_clip(path,w,h,expected_seconds):
    try:
        info=probe(path)
        stream=next(s for s in info["streams"] if s["codec_type"]=="video")
        return (int(stream["width"])==w and int(stream["height"])==h
                and abs(float(info["format"]["duration"])-expected_seconds)<=.12)
    except Exception: return False

def fallback_image(path,w,h,i):
    run(["ffmpeg","-y","-v","error","-f","lavfi","-i",f"color=c=0x{COLORS[i%len(COLORS)]}:s={w}x{h}","-frames:v","1",str(path)])
    return "fallback"

def image_for(text,path,w,h,i,mock):
    if mock: return fallback_image(path,w,h,i)
    prompt=urllib.parse.quote(f"{text[:260]}, {STYLE}",safe="")
    url=f"https://image.pollinations.ai/prompt/{prompt}?width=768&height=768&seed={i+2701}&nologo=true"
    raw=path.with_suffix(".download")
    try:
        for attempt in range(3):
            try:
                req=urllib.request.Request(url,headers={"User-Agent":"VidNest-Cloud-Renderer/2.0"})
                with urllib.request.urlopen(req,timeout=180) as r: raw.write_bytes(r.read())
                if not raw.stat().st_size: raise RuntimeError("empty image response")
                run(["ffmpeg","-y","-v","error","-i",str(raw),"-frames:v","1",str(path)])
                if valid_image(path): return "ai"
                raise RuntimeError("invalid image dimensions")
            except Exception:
                if attempt==2: raise
                time.sleep(2**attempt)
    except Exception as e:
        print(f"[vidnest] image fallback for scene {i+1}: {e}",flush=True)
        return fallback_image(path,w,h,i)
    finally: raw.unlink(missing_ok=True)

def make_voice(text,path,model,mock):
    if mock:
        sec=max(1.5,len(text.split())*.36)
        run(["ffmpeg","-y","-v","error","-f","lavfi","-i",f"sine=frequency=220:duration={sec:.3f}:sample_rate=48000","-af","volume=0.12","-ac","1",str(path)])
        return
    if not shutil.which("piper") or not model.exists(): raise RuntimeError("Piper or its voice model is missing")
    p=subprocess.run(["piper","--model",str(model),"--output_file",str(path)],input=text,text=True,capture_output=True)
    if p.returncode: raise RuntimeError(p.stderr[-1200:])
    tmp=path.with_suffix(".48k.wav")
    run(["ffmpeg","-y","-v","error","-i",str(path),"-ar","48000","-ac","1",str(tmp)])
    tmp.replace(path)

def render_clip(img,out,w,h,sec,index):
    frames=max(1,round(sec*FPS)); bw=int(w*1.5)//2*2; bh=int(h*1.5)//2*2
    z="min(1+0.00055*on,1.12)" if index%2==0 else "max(1.12-0.00055*on,1)"
    vf=f"scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={w}x{h}:fps={FPS},format=yuv420p"
    run(["ffmpeg","-y","-v","error","-loop","1","-i",str(img),"-vf",vf,"-frames:v",str(frames),"-an","-c:v","libx264","-preset","veryfast","-crf","23","-r",str(FPS),"-pix_fmt","yuv420p",str(out)])

def pad_audio(src,out,sec):
    run(["ffmpeg","-y","-v","error","-i",str(src),"-af",f"apad=whole_dur={sec:.6f}","-t",f"{sec:.6f}","-ar","48000","-ac","1",str(out)])

def ass_time(t):
    cs=round(t*100); hh,rem=divmod(cs,360000); mm,rem=divmod(rem,6000); ss,cc=divmod(rem,100)
    return f"{hh}:{mm:02d}:{ss:02d}.{cc:02d}"

def captions(scenes,starts,audio_durs,w,h,path):
    size=int(h*(.038 if h>w else .045)); margin=int(h*(.17 if h>w else .08))
    head=("[Script Info]\nScriptType: v4.00+\n"+f"PlayResX: {w}\nPlayResY: {h}\nWrapStyle: 2\n\n"+
    "[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n"+
    f"Style: Cap,Arial,{size},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,1,2,{int(w*.07)},{int(w*.07)},{margin},1\n\n"+
    "[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n")
    lines=[]
    for text,start,dur in zip(scenes,starts,audio_durs):
        n=5 if h>w else 8; words=text.split(); chunks=[" ".join(words[i:i+n]) for i in range(0,len(words),n)]
        total=max(1,sum(len(x) for x in chunks)); t=start
        for chunk in chunks:
            d=dur*len(chunk)/total; safe=chunk.replace("{","(").replace("}",")")
            lines.append(f"Dialogue: 0,{ass_time(t)},{ass_time(t+d)},Cap,,0,0,0,,{safe}"); t+=d
    path.write_text(head+"\n".join(lines)+"\n",encoding="utf-8")

def qa(out,w,h,expected):
    info=probe(out); streams=info["streams"]
    v=next((s for s in streams if s["codec_type"]=="video"),None); a=next((s for s in streams if s["codec_type"]=="audio"),None)
    checks=[]
    def add(n,ok,d): checks.append({"check":n,"pass":bool(ok),"detail":d})
    add("video stream",v is not None,str(bool(v))); add("audio stream",a is not None,str(bool(a)))
    if v:
        add("H.264",v["codec_name"]=="h264",v["codec_name"])
        add("resolution",int(v["width"])==w and int(v["height"])==h,f'{v["width"]}x{v["height"]}')
        n,d=v["r_frame_rate"].split("/"); rate=float(n)/float(d)
        add("30 fps",abs(rate-FPS)<.02,f"{rate:.3f}")
    if a: add("AAC 48 kHz",a["codec_name"]=="aac" and int(a["sample_rate"])==48000,f'{a["codec_name"]} {a["sample_rate"]}')
    actual=float(info["format"]["duration"]); add("duration",abs(actual-expected)<=.30,f"{actual:.2f}s / {expected:.2f}s")
    if v and a and v.get("duration") and a.get("duration"):
        diff=abs(float(v["duration"])-float(a["duration"])); add("A/V duration alignment",diff<=.20,f"{diff:.3f}s")
    dec=subprocess.run(["ffmpeg","-v","error","-i",str(out),"-f","null","-"],capture_output=True,text=True)
    add("full decode",dec.returncode==0,dec.stderr[-400:] or "no decode errors")
    return checks,actual

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("script",type=Path); ap.add_argument("--aspect",choices=SIZES,default="9:16")
    ap.add_argument("--out",type=Path,default=Path("vidnest-output.mp4"))
    ap.add_argument("--work",type=Path,default=Path("vidnest-work"))
    ap.add_argument("--voice-model",type=Path,default=Path("models/en_US-lessac-medium.onnx"))
    ap.add_argument("--mock",action="store_true")
    args=ap.parse_args()
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"): raise SystemExit("ffmpeg and ffprobe are required")
    scenes=split_scenes(args.script.read_text(encoding="utf-8"))
    if not scenes: raise SystemExit("Script is empty")
    w,h=SIZES[args.aspect]; work=args.work.resolve(); work.mkdir(parents=True,exist_ok=True)
    out=args.out.resolve(); out.parent.mkdir(parents=True,exist_ok=True)
    starts=[]; ads=[]; clips=[]; wavs=[]; cursor=0.; counts={"ai":0,"fallback":0}
    print(f"[vidnest] {len(scenes)} scenes · {w}x{h}")
    for i,scene in enumerate(scenes):
        key=hashlib.sha256(f"{scene}|{args.aspect}|{args.mock}|{args.voice_model}".encode()).hexdigest()[:16]
        img=work/f"{key}.png"; voice=work/f"{key}.wav"; clip=work/f"{key}.mp4"; padded=work/f"{key}.padded.wav"
        if not valid_audio(voice):
            voice.unlink(missing_ok=True)
            make_voice(scene,voice,args.voice_model,args.mock)
        if not valid_audio(voice): raise RuntimeError(f"scene {i+1}: generated narration is invalid")
        source="cached" if valid_image(img) else image_for(scene,img,w,h,i,args.mock)
        if source in counts: counts[source]+=1
        ad=duration(voice); frames=math.ceil((ad+PAD)*FPS); sec=frames/FPS
        if not valid_clip(clip,w,h,sec):
            clip.unlink(missing_ok=True)
            render_clip(img,clip,w,h,sec,i)
        if not valid_audio(padded):
            padded.unlink(missing_ok=True)
            pad_audio(voice,padded,sec)
        if not valid_audio(padded): raise RuntimeError(f"scene {i+1}: padded narration is invalid")
        starts.append(cursor); ads.append(ad); cursor+=sec; clips.append(clip); wavs.append(padded)
        print(f"[vidnest] scene {i+1}/{len(scenes)} complete · voice {ad:.2f}s")
    (work/"vlist.txt").write_text("".join(f"file '{p.name}'\n" for p in clips))
    (work/"alist.txt").write_text("".join(f"file '{p.name}'\n" for p in wavs))
    run(["ffmpeg","-y","-v","error","-f","concat","-safe","0","-i","alist.txt","-c","copy","master.wav"],cwd=work)
    captions(scenes,starts,ads,w,h,work/"captions.ass")
    run(["ffmpeg","-y","-v","error","-f","concat","-safe","0","-i","vlist.txt","-i","master.wav","-vf","ass=captions.ass","-af","loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000","-map","0:v:0","-map","1:a:0","-c:v","libx264","-preset","veryfast","-crf","24","-pix_fmt","yuv420p","-r",str(FPS),"-c:a","aac","-b:a","128k","-ar","48000","-movflags","+faststart",str(out)],cwd=work)
    checks,actual=qa(out,w,h,cursor)
    report={"output":out.name,"aspect":args.aspect,"resolution":f"{w}x{h}","scenes":len(scenes),
    "duration_seconds":round(actual,2),"image_sources":counts,"tts":"mock tone" if args.mock else "Piper offline TTS",
    "caption_timing":"phrase-level approximation; not word-level forced alignment",
    "passed":all(x["pass"] for x in checks),"checks":checks}
    rp=out.with_suffix(".report.json"); rp.write_text(json.dumps(report,indent=2))
    for x in checks: print(f"  {'PASS' if x['pass'] else 'FAIL'} {x['check']}: {x['detail']}")
    print(f"[vidnest] {'ALL CHECKS PASSED' if report['passed'] else 'QA FAILED'} · {out}")
    return 0 if report["passed"] else 1

if __name__=="__main__":
    try: raise SystemExit(main())
    except Exception as exc:
        print(f"[vidnest] FATAL: {exc}",file=sys.stderr); raise SystemExit(1)
