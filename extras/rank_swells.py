"""The three light-ups as soft swells instead of struck bells. rank_swells.py <sound folder>: keeps stems 1, 2, 3 and 5
as they are, replaces "4 Light ups", and writes the new mix."""
import sys,os,wave,numpy as np
from scipy.signal import butter,sosfilt,sosfiltfilt,fftconvolve
SR=48000;N=SR*8;rng=np.random.default_rng(4);O=sys.argv[1];db=lambda x:10**(x/20)
F=lambda x,lo=None,hi=None,o=2:(lambda y:sosfilt(butter(o,hi,"low",fs=SR,output="sos"),y) if hi else y)(sosfilt(butter(o,lo,"high",fs=SR,output="sos"),x) if lo else x)
def rd(f):
    w=wave.open(f);b=np.frombuffer(w.readframes(w.getnframes()),np.uint8).reshape(-1,3);v=(b[:,0].astype(int)|b[:,1].astype(int)<<8|b[:,2].astype(int)<<16);return (np.where(v>=1<<23,v-(1<<24),v)/2**23).reshape(-1,2)
def save(f,x):
    v=(np.clip(x,-1,1-2**-23)*2**23).round().astype("<i4");b=v.reshape(-1,1).view("u1").reshape(-1,4)[:,:3].tobytes()
    with wave.open(f,"wb") as w: w.setnchannels(2);w.setsampwidth(3);w.setframerate(SR);w.writeframes(b)
T=np.arange(N)/SR; note=lambda s:73.42*2**(s/12)
def shape(t0,rise,hold,fall):   # no edge anywhere: a raised-cosine rise, a soft shoulder, a long fall
    x=T-t0; up=np.where(x<0,0,np.where(x<rise,.5-.5*np.cos(np.pi*np.clip(x/rise,0,1)),1)); y=np.maximum(0,x-rise-hold); return up*np.exp(-(y/fall)**1.15)
def pad(sts,t0,rise,hold,fall,bright):
    out=np.zeros((N,2)); e=shape(t0,rise,hold,fall)
    for k,st in enumerate(sts):
        for c in(0,1):
            for det in(-.0035,-.0009,.0016,.0041):
                f=note(st)*(1+det*(1 if c else -1))*(1+.0009*np.sin(2*np.pi*rng.uniform(.15,.4)*T+rng.uniform(0,6))); ph=2*np.pi*np.cumsum(f)/SR+rng.uniform(0,6)
                out[:,c]+=sum(np.sin(h*ph)/h**1.5*e**(1+.5*(h-1)) for h in range(1,bright))*(.85**k)
    return out/np.sqrt((out**2).mean(1)).max()
def sub(t0,rise,fall,f): return np.repeat((np.sin(2*np.pi*f*T)*shape(t0,rise,.05,fall))[:,None],2,1)
def air(t0,rise,fall,lo,hi):
    e=shape(t0,rise,0,fall); n=np.stack([F(rng.standard_normal(N),lo,hi,1) for _ in(0,1)],1); n/=np.sqrt((n**2).mean()); return n*e[:,None]
def verb(x,rt):
    n=int(rt*1.3*SR);t=np.arange(n)/SR;y=np.zeros_like(x)
    for c in(0,1):
        ir=F(rng.standard_normal(n)*np.exp(-6.9*t/rt)*np.minimum(1,t/.06),180,2600);ir/=np.sqrt((ir**2).sum());y[:,c]=fftconvolve(x[:,c],ir)[:N]
    return y
def verb_hi(x,rt):
    n=int(rt*1.3*SR);t=np.arange(n)/SR;y=np.zeros_like(x)
    for c in(0,1):
        ir=F(rng.standard_normal(n)*np.exp(-6.9*t/rt)*np.minimum(1,t/.05),1200,9000);ir/=np.sqrt((ir**2).sum());y[:,c]=fftconvolve(x[:,c],ir)[:N]
    return y
fr=lambda f:f/60; x=np.zeros((N,2))
# (each starts just before its badge lights and is fullest as the glow is)
for t0,sts,rise,hold,fall,bright,g,s,sg in(
    (fr(258),[0,7,12],.42,.05,.45,6,-30.5,49,-27),
    (fr(294),[3,8,12,15],.42,.08,.5,7,-28,51.9,-24.5),
    (fr(326),[0,7,12,15,19,23],.50,.25,1.05,9,-24,36.7,-19)):
    x+=pad(sts,t0,rise,hold,fall,bright)*db(g)*1.4+sub(t0+.04,rise,fall*.9,s)*db(sg)+air(t0-.15,rise+.15,fall*.5,350,1700)*db(g-13)
def shine(sts,t0,rise,hold,fall,g):   # light on metal: high, slow, never struck; each tone drifts in and out on its own
    e=shape(t0,rise,hold,fall); out=np.zeros((N,2))
    for k,st in enumerate(sts):
        for c in(0,1):
            f=note(st)*(1+rng.uniform(-.0012,.0012)); w=.62+.38*np.sin(2*np.pi*rng.uniform(.5,1.3)*T+rng.uniform(0,6)); out[:,c]+=np.sin(2*np.pi*f*T+rng.uniform(0,6))*w*.8**k
    a=air(t0,rise,fall*.8,5200,11500); sweep=.35+.65*np.exp(-((T-t0-rise)/.45)**2)   # a breath of sparkle as the glow peaks
    return out/np.sqrt((out**2).mean(1)).max()*e[:,None]*db(g)+a*sweep[:,None]*db(g-5)
hi=shine([48,55,60],fr(262),.40,.05,.5,-45)+shine([51,56,60,63],fr(298),.40,.08,.55,-42)+shine([48,55,60,63,67,71],fr(330),.48,.3,1.15,-36.5)
hi=(hi+verb_hi(hi,2.6)*.55)*db(4.5)
x=x*db(-3.5)
x=np.stack([F(x[:,c]*.9+2.3*F(x[:,c],260,2200,1),30,3800,2) for c in(0,1)],1); x=x+verb(x,3.2)*.5+hi
m=int(.9*SR); end=np.ones(N); end[-m:]=.5+.5*np.cos(np.linspace(0,np.pi,m)); x*=end[:,None]
p=f"{O}/stems/3 Sheen.wav"; y=rd(p); k=np.clip((T-4.1)/.5,0,1); save(p,y*(.5+.5*np.cos(np.pi*k))[:,None])   # its rough tail is out of the way before the swells
S=[rd(f"{O}/stems/{n}.wav") for n in("1 Spins","2 Names and numbers","3 Sheen","5 Room")]
save(f"{O}/stems/4 Light ups.wav",x); save(f"{O}/Rank ladder sound.wav",sum(S)+x)
