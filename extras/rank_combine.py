"""The rank ladder as one see-through 1080x1920 clip: badges, names, player shares. combine.py <frames folder> <out.mov> [every n-th]"""
import sys,subprocess,cv2,numpy as np
import rank_labels as L
from rank_labels import R,PCT,COL,F,ease,text
from PIL import ImageFont
src,out=sys.argv[1:3]; step=int(sys.argv[3]) if len(sys.argv)>3 else 1
W,H=1080,1920; B=160; COLW=90; RISE=104; X0=90; BASE=1600
L.TW,L.TH=W,H
NAME,NUM=ImageFont.truetype(F,46),ImageFont.truetype(F,38)
def small(t): return t
NM=[np.rot90(text(r.upper(),NAME,"#ffffff")).copy() for r in R]
def sh(t):
    a=t[...,3]; return np.clip(cv2.GaussianBlur(a,(0,0),5)*.85+cv2.GaussianBlur(a,(0,0),1.5)*.5,0,.8)
L.shadow=sh
def over(pm,im,x,y):
    h,w=im.shape[:2]; x0,y0,x1,y1=max(0,x),max(0,y),min(W,x+w),min(H,y+h); s=im[y0-y:y1-y,x0-x:x1-x]; d=pm[y0:y1,x0:x1]; d*=1-s[...,3:]; d+=s
def frame(f):
    pm=np.zeros((H,W,4),np.float32)
    for i in range(11):
        cx,by=X0+i*COLW,BASE-i*RISE
        im=cv2.imread(f"{src}/{i+1:02d} {R[i]}/{f:04d}.png",-1).astype(np.float32)/255; im=im[...,[2,1,0,3]]; im[...,:3]*=im[...,3:]
        over(pm,cv2.resize(im,(B,B),interpolation=cv2.INTER_AREA),cx-B//2,by-int(B*.84))
    for i in range(11):
        cx,top=X0+i*COLW,BASE-i*RISE-int(B*.70)-TOP.get(R[i],0); a=f-(60+4*i)
        if a<=0: continue
        n=text(f"{PCT[i]*ease(a/48):.1f}%",NUM,COL[i]); k=ease(a/26); h=n.shape[0]
        L.put(pm,n,cx-n.shape[1]/2,top-h+12+(1-k)*26,k)
        t=NM[i]; k2=ease((a-8)/30); L.put(pm,t,cx-t.shape[1]/2,top-h+12-t.shape[0]+34+(1-k2)*40,k2)
    return pm
TOP={"Eternus":-14,"Oracle":-10,"Acolyte":5,"Phantom":3}
if __name__=="__main__":
    p=subprocess.Popen(["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","rgba","-s",f"{W}x{H}","-r",str(60//step),"-i","-","-c:v","prores_ks","-profile:v","4444","-pix_fmt","yuva444p10le","-alpha_bits","8","-qscale:v","9","-vendor","apl0",out],stdin=subprocess.PIPE)
    for f in range(0,480,step): p.stdin.write(L.straight(frame(f)).tobytes())
    p.stdin.close(); p.wait()
