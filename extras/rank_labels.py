"""Names and player shares for the rank ladder: one see-through clip per rank, a full-frame set, and the preview."""
import os, subprocess, sys, cv2, numpy as np
from PIL import Image, ImageDraw, ImageFont
R=["Initiate","Seeker","Acolyte","Sentinel","Mystic","Ritualist","Emissary","Oracle","Phantom","Ascendant","Eternus"]
PCT=[1.1,4.6,20.5,27.9,20.7,10.6,6.2,4.1,3.0,1.0,0.2]   # Season 2, Jan 1 2027
COL=["#d98468","#b9aca4","#9fb4ba","#e8a45a","#dfe6f0","#ffc93c","#9fe0ea","#b9c4ff","#a58bff","#ffb04a","#4ff0d0"]
F="/home/claude/vidgrab/studio/fonts/Anton-400.ttf"; W,H=2560,1440; TW,TH=222,700; PAD=60; N=480
NAME,NUM=ImageFont.truetype(F,82),ImageFont.truetype(F,60); ABOVE=5
def ease(x): x=min(1,max(0,x)); return 1-(1-x)**4
def text(s,font,col):
    b=font.getbbox(s); im=Image.new("RGBA",(b[2]-b[0]+40,b[3]-b[1]+40)); ImageDraw.Draw(im).text((20-b[0],20-b[1]),s,font=font,fill=col); return np.asarray(im).astype(np.float32)/255
def shadow(t):
    a=t[...,3]; return np.clip(cv2.GaussianBlur(a,(0,0),7)*.85+cv2.GaussianBlur(a,(0,0),2)*.5,0,.8)
def put(pm,t,x,y,k):  # premultiplied
    h,w=t.shape[:2]; x,y=int(round(x)),int(round(y)); y0,y1=max(0,y),min(TH,y+h); x0,x1=max(0,x),min(TW,x+w)
    if y1<=y0 or x1<=x0 or k<=0: return
    c=t[y0-y:y1-y,x0-x:x1-x]; sh=shadow(t)[y0-y:y1-y,x0-x:x1-x]*k; d=pm[y0:y1,x0:x1]
    d[...,:3]*=(1-sh)[...,None]; d[...,3]=1-(1-d[...,3])*(1-sh)
    a=c[...,3:]*k; d[...,:3]=d[...,:3]*(1-a)+c[...,:3]*a; d[...,3:]=1-(1-d[...,3:])*(1-a)
NM=[np.rot90(text(r.upper(),NAME,"#ffffff")).copy() for r in R]
def tile(i,f):
    """above: the badge is under the tile's bottom edge; below: over its top edge"""
    pm=np.zeros((TH,TW,4),np.float32); a=f-(60+4*i); up=i<ABOVE
    if a<=0: return pm
    k=ease(a/26); n=text(f"{PCT[i]*ease(a/48):.1f}%",NUM,COL[i]); s=(1-k)*46*(1 if up else -1)
    h=n.shape[0]; ny=TH-PAD-h+12 if up else PAD-12
    put(pm,n,(TW-n.shape[1])/2,ny+s,k)
    k2=ease((a-8)/30); t=NM[i]; s2=(1-k2)*70*(1 if up else -1)
    put(pm,t,(TW-t.shape[1])/2,(TH-PAD-h-t.shape[0]+36 if up else PAD+h-36)+s2,k2); return pm
def straight(pm,order=(0,1,2)):
    a=pm[...,3:]; c=pm[...,:3][...,list(order)]/np.maximum(a,1e-4); return (np.dstack([c,a]).clip(0,1)*255+.5).astype(np.uint8)
def enc(path,w,h): return subprocess.Popen(["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","rgba","-s",f"{w}x{h}","-r","60","-i","-","-c:v","prores_ks","-profile:v","4444","-pix_fmt","yuva444p10le","-alpha_bits","8","-qscale:v","10","-vendor","apl0",path],stdin=subprocess.PIPE)
def place(i):
    cx=(20+i*167+83.5)*4/3; y=(1080-60-i*72)*4/3; x=int(round(cx-TW/2)); return x,int(round(y-274-TH+PAD if i<ABOVE else y+6-PAD))
def main():
    os.makedirs("labels",exist_ok=True); last=60+4*10+60
    ps=[enc(f"labels/{i+1:02d} {r} label.mov",TW,TH) for i,r in enumerate(R)]
    pv=subprocess.Popen(["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s","1920x1080","-r","30","-i","-","-c:v","libx264","-crf","17","-pix_fmt","yuv420p","ladder2.mp4"],stdin=subprocess.PIPE)
    cap=cv2.VideoCapture("ladder.mp4"); keep=None
    for f in range(N):
        if f<=last:
            pm=np.zeros((H,W,4),np.float32); raw=[]
            for i in range(11):
                t=tile(i,f); raw.append(straight(t).tobytes()); x,y=place(i); y0,y1=max(0,y),min(H,y+TH); x0,x1=max(0,x),min(W,x+TW); pm[y0:y1,x0:x1]+=t[y0-y:y1-y,x0-x:x1-x]
            keep=cv2.resize(pm,(1920,1080),interpolation=cv2.INTER_AREA)
        for p,b in zip(ps,raw): p.stdin.write(b)
        if f%2==0:
            b=cap.read()[1].astype(np.float32)/255; o=b*(1-keep[...,3:])+keep[...,[2,1,0]]; o=(o.clip(0,1)*255).astype(np.uint8); pv.stdin.write(o.tobytes())
            if f in(70,110,300,354): cv2.imwrite(f"l2-{f}.png",o)
    for p in [pv,*ps]: p.stdin.close(); p.wait()
if __name__=="__main__": main()
