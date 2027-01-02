"""Sound for the rank ladder clip (8 s, 60 fps), on the same frames as the picture. Dark, gritty, D minor. Stems add up to the mix."""
import os, sys, wave, numpy as np
from scipy.signal import butter, sosfilt, fftconvolve, lfilter
SR=48000; N=SR*8; rng=np.random.default_rng(11); OUT=sys.argv[1] if len(sys.argv)>1 else "."
fr=lambda f:f/60
pan_of=lambda i:-.72+1.44*i/10
db=lambda x:10**(x/20)
def add(bus,x,t,gain=1,pan=0):
    i=int(t*SR); x=x[:max(0,N-i)]; a=(pan+1)*np.pi/4; bus[i:i+len(x),0]+=x*gain*np.cos(a); bus[i:i+len(x),1]+=x*gain*np.sin(a)
def T(d): return np.arange(int(d*SR))/SR
def filt(x,lo=None,hi=None,o=2):
    if lo: x=sosfilt(butter(o,lo,"high",fs=SR,output="sos"),x)
    if hi: x=sosfilt(butter(o,hi,"low",fs=SR,output="sos"),x)
    return x
def fade(x,a=.002,r=.01):
    n,m=int(a*SR),int(r*SR); x=x.copy(); x[:n]*=np.linspace(0,1,n); x[-m:]*=np.linspace(1,0,m); return x
def sweep_noise(d,fc,q):  # noise through a moving band (state variable filter); fc: Hz per sample
    x=rng.standard_normal(int(d*SR)); lo=ba=0.; y=np.empty_like(x); g=np.tan(np.pi*np.minimum(fc,18000)/SR); k=1/q
    for n in range(len(x)):
        a1=1/(1+g[n]*(g[n]+k)); v3=x[n]-lo; v1=a1*ba+g[n]*a1*v3; v2=lo+g[n]*v1; ba=2*v1-ba; lo=2*v2-lo; y[n]=v1*k
    return y
def modal(f0,ratios,decs,amps,d):
    t=T(d); return fade(sum(a*np.sin(2*np.pi*f0*r*t+p)*np.exp(-t/c) for r,c,a,p in zip(ratios,decs,amps,rng.uniform(0,6,len(ratios)))),.0008,.02)
def verb(x,rt,pre=.012,lo=250,hi=7500):
    n=int(rt*1.3*SR); t=np.arange(n)/SR; out=np.zeros_like(x)
    for c in (0,1):
        ir=filt(rng.standard_normal(n)*np.exp(-6.9*t/rt)*np.minimum(1,t/.01),lo,hi); ir/=np.sqrt((ir**2).sum()); w=fftconvolve(x[:,c],ir)[:N]; p=int(pre*SR); out[p:,c]=w[:N-p]
    return out
D=73.42; note=lambda st:D*2**(st/12)          # D2, D minor
spin,pops,sheen,lit,bed=(np.zeros((N,2)) for _ in range(5))
def grit(x,k): return np.tanh(x*k)/np.tanh(k)
def lp(x,f): return filt(x,None,f)
# ---- 1. the spins: heavy slabs of metal turning, low air and a rusty bearing under it
DUR=96/60
for i in range(11):
    d=DUR+.1; t=T(d); x=np.clip(t/DUR,0,1); turn=1-(1-x)**4; v=(1-x)**3; flut=.3+.7*(.5+.5*np.cos(4*np.pi*turn))
    w=sweep_noise(d,(130+720*v**.6)*(1+.03*i),1.7)*flut*v**.8*np.minimum(1,t/.05)
    add(spin,fade(grit(w,1.6),.02,.08),fr(6+4*i),db(-13),pan_of(i)*.85)
    ph=np.cumsum(14+95*v)/SR; rasp=(np.diff(np.floor(ph),prepend=0)>0).astype(float)*rng.uniform(.3,1,len(t))   # teeth catching, slower and slower
    r=lfilter([1],[1,-2*.985*np.cos(2*np.pi*(640+37*i)/SR),.985**2],rasp)+.6*lfilter([1],[1,-2*.98*np.cos(2*np.pi*(1510+61*i)/SR),.98**2],rasp)
    add(spin,fade(lp(r/np.abs(r).max(),3200)*v**.5*np.minimum(1,t/.05),.01,.1),fr(6+4*i),db(-25),pan_of(i))
t=T(1.9); w=sweep_noise(1.9,110+620*np.sin(np.pi*np.clip(t/1.5,0,1))**2,1.)*np.sin(np.pi*np.clip(t/1.75,0,1))**1.5; add(spin,fade(grit(w,1.5),.05,.1),.02,db(-13))
t=T(1.5); add(spin,fade(grit(np.sin(2*np.pi*(38*t+34*(1-np.exp(-t*12))/12))*np.exp(-t*3),2),.004,.1),fr(6),db(-17))
# ---- 2. names and numbers: a typewriter slams each one in; the counter is a mechanical tick
MAT=["brick","stone","iron","metal","metal","metal","metal","glass","glass","metal","glass"]
WALK=[0,3,5,7,8,7,10,12,14,15,19]                          # the low string under them: a minor walk upwards
def slam(hi):
    d=.16; t=T(d); n=rng.standard_normal(len(t)); k=filt(n,900,hi)*np.exp(-t*210)+.5*np.concatenate([np.zeros(int(.021*SR)),filt(n,1300,hi)*np.exp(-t*260)])[:len(t)]
    return fade(grit(k*.8+.9*np.sin(2*np.pi*(95*t+70*(1-np.exp(-t*90))/90))*np.exp(-t*32),1.8),.0004,.02)
def string(f,d=.9):  # plucked, like an upright bass
    p=int(SR/f); ex=lp(rng.uniform(-1,1,p),1400); b=np.zeros(int(d*SR)); b[:p]=ex/np.abs(ex).max()
    a=np.zeros(p+2); a[0]=1; a[p]=-.5*.992; a[p+1]=-.5*.992; y=lfilter([1],a,b); return fade(y/np.abs(y).max(),.002,.1)
for i in range(11):
    t0=fr(60+4*i); p=pan_of(i); add(pops,slam(5200+250*i),t0,db(-13.5),p)
    add(pops,lp(string(note(WALK[i])*2),1800),t0,db(-16.5),p*.5)
    if MAT[i] in("brick","stone"): hit=filt(rng.standard_normal(int(.16*SR)),70,600)*np.exp(-T(.16)*34)
    else: hit=modal(note(WALK[i])*(6.1 if MAT[i]=="glass" else 4.3),[1,1.47,2.09,2.76,3.9],[.5,.34,.22,.14,.08],[.5,.36,.3,.2,.1],1.)*.5
    add(pops,lp(hit,3600),t0+.05,db(-20),p)
    m=9+i%3
    for k in range(1,m):
        tk=48/60*(1-(1-k/m)**.25); b=T(.03); c=filt(rng.standard_normal(len(b)),1100,4200)*np.exp(-b*420)+.5*np.sin(2*np.pi*(520+14*i)*b)*np.exp(-b*190)
        add(pops,fade(c,.0004,.006),t0+tk,db(-28)*(1-.5*k/m),p*.9)
# ---- 3. the sheen: light dragged along a blade
d=fr(60+66); t=T(d); env=np.sin(np.pi*np.clip(t/d,0,1))**1.3; n=rng.standard_normal(len(t))*(.55+.45*lp(rng.standard_normal(len(t)),45)*14)
w=sum(g*lfilter([1-r],[1,-2*r*np.cos(2*np.pi*f/SR),r*r],n)*(.6+.4*np.sin(2*np.pi*(.9+.4*j)*t+j)) for j,(f,r,g) in enumerate(((587,.9992,1),(873,.9990,.9),(1318,.9988,.8),(2093,.998,.6),(3271,.997,.4))))
w=w/np.abs(w).max()*env+.14*sweep_noise(d,900*(3.4**(t/d)),2.5)*env; w=fade(w,.05,.08); a=(np.linspace(-.7,.7,len(w))+1)*np.pi/4; i0=int(fr(166)*SR)
sheen[i0:i0+len(w),0]+=w*db(-17)*np.cos(a); sheen[i0:i0+len(w),1]+=w*db(-17)*np.sin(a)
for i in range(11): add(sheen,modal(note([0,1,3,5,7,8,10,12,13,15,19][i])*8,[1,2.41,3.87],[.4,.2,.1],[.5,.2,.1],.8),fr(168+6*i+22),db(-31),pan_of(i))
# ---- 4. Phantom, Ascendant, Eternus: bells in the fog, then brass
def drag(at,d,g,p,f0,f1):   # air sucked in before the hit
    t=T(d); w=sweep_noise(d,f0*(f1/f0)**(t/d),1.3)*(t/d)**3; add(lit,fade(grit(w,1.8),.02,.008),at-d,g,p)
def boom(at,g,f0,f1,dec):
    t=T(2.3); x=np.sin(2*np.pi*(f1*t+(f0-f1)*(1-np.exp(-t*20))/20))*np.exp(-t*dec); k=lp(rng.standard_normal(len(t)),420)*np.exp(-t*16)*2.2; add(lit,fade(grit(x+k,2.4),.0015,.2),at,g)
def toll(at,f,g,p,d=3.2):   # a church bell: hum, prime, minor third, fifth, octave
    add(lit,lp(modal(f,[.5,1,1.19,1.5,2,2.52,3.01,4.1],[2.2,1.5,1.2,.8,.75,.45,.3,.16],[.45,.5,.42,.2,.4,.2,.16,.1],d),5200),at,g,p)
def clang(at,f,g,p):   # an iron door behind the bell
    add(lit,fade(grit(lp(modal(f,[1,1.41,1.93,2.57,3.31,4.6],[.55,.42,.3,.22,.14,.08],[.5,.45,.4,.3,.25,.15],1.4),4800)*2,2.2),.0006,.1),at,g,p)
def brass(at,sts,g,att,dec,d,top):
    for k,st in enumerate(sts):
        for s in(-1,1):
            t=T(d); f=note(st)*(1+s*.003)*(1+.0015*np.sin(2*np.pi*4.6*t)*np.minimum(1,t/.6)); ph=2*np.pi*np.cumsum(f)/SR
            e=(1-np.exp(-t/att))*np.exp(-t*dec); y=sum(np.sin(h*ph)/h*(e**(1+.22*(h-1))) for h in range(1,top)); add(lit,fade(grit(y*.9,1.7),.004,.3),at,g/len(sts),np.clip(s*.45,-1,1))
a1,a2,a3=(fr(f+6) for f in(264,300,336))
drag(a1,.45,db(-19),.3,160,900);  boom(a1,db(-15),75,41,4);  toll(a1,note(12),db(-15),.4);  brass(a1,[0,7],db(-18),.05,2.2,2.0,7)
clang(a1,note(12)*2.9,db(-25),.42)
drag(a2,.45,db(-17),.4,200,1500); boom(a2,db(-12.5),80,46,3.6); toll(a2,note(15),db(-13.5),.5); brass(a2,[3,8,12],db(-13.5),.035,1.8,2.1,9)
clang(a2,note(15)*2.9,db(-21),.52)
drag(a3,.60,db(-11),.3,140,3800); boom(a3,db(-6.5),105,34,2.1)
brass(a3,[-12,0,3,7,11],db(-4.5),.018,1.05,2.35,13)        # D minor with a major seventh: the noir chord
toll(a3,note(12),db(-9),.25); clang(a3,note(12)*2.3,db(-14),.5); toll(a3+.03,note(0),db(-11),-.2); add(lit,lp(modal(310,[1,1.83,2.71,4.17,5.9],[.6,.4,.25,.16,.08],[.5,.4,.35,.25,.2],1.5),4200),a3,db(-15),.45)
# ---- 5. the room: a low drone, crackle, something breathing in the pipes
t=T(8); dr=sum(g*np.sin(2*np.pi*note(s)*(1+.002*np.sin(2*np.pi*.11*t+s))*t+s) for s,g in((-12,.7),(0,.6),(7,.22),(12,.1))); dr=grit(dr*(.75+.25*np.sin(2*np.pi*.23*t)),1.8)
swell=np.minimum(1,t/.7)*(.55+.45*np.clip((t-2.6)/2.6,0,1))*np.where(t>a3,np.maximum(.45,np.exp(-(t-a3)*.9)),1)
for c in(0,1): bed[:,c]+=dr*swell*db(-25)+sweep_noise(8,210+90*np.sin(2*np.pi*.17*t+c*1.3),1.1)*swell*db(-31)
for k in range(150): u=rng.uniform(0,7.6); b=T(.004); add(bed if u<2.2 else np.zeros((N,2)),fade(rng.standard_normal(len(b))*np.exp(-b*1400),.0002,.001),u,db(rng.uniform(-40,-24)),rng.uniform(-.8,.8))
# ---- rooms, one master level for everything, and a clean end
stems={"1 Spins":spin+verb(spin,1.2,hi=2600)*.2,"2 Names and numbers":pops+verb(pops,1.3,.018,200,3000)*.28,"3 Sheen":sheen+verb(sheen,2.2,.02,300,4200)*.5,"4 Light ups":lit+verb(lit,2.8,.025,130,3200)*.42,"5 Room":bed}
def eq(x,low,mid): return np.stack([low*x[:,c]+(mid-low)*filt(x[:,c],260,5200,1) for c in (0,1)],1)   # mids forward: phones play nothing under 250 Hz
for k,(lo_,mi_) in {"1 Spins":(1.25,2.1),"2 Names and numbers":(1.1,2.1),"3 Sheen":(1.2,4.),"4 Light ups":(.5,3.4),"5 Room":(1.1,4.6)}.items(): stems[k]=eq(stems[k],lo_,mi_)
end=np.ones(N); m=int(.45*SR); end[-m:]=.5+.5*np.cos(np.linspace(0,np.pi,m))
for k in stems: stems[k]=np.stack([filt(stems[k][:,c],28) for c in(0,1)],1)*end[:,None]
mix=sum(stems.values()); g=db(-3)/np.abs(mix).max()
def save(name,x):
    v=(np.clip(x+(rng.random(x.shape)-rng.random(x.shape))/2**23,-1,1-2**-23)*2**23).astype("<i4"); b=v.reshape(-1,1).view("u1").reshape(-1,4)[:,:3].tobytes()
    with wave.open(os.path.join(OUT,name),"wb") as w: w.setnchannels(2); w.setsampwidth(3); w.setframerate(SR); w.writeframes(b)
os.makedirs(os.path.join(OUT,"stems"),exist_ok=True); save("Rank ladder sound.wav",mix*g)
for k,x in stems.items():
    x=x*g; save(f"stems/{k}.wav",x); print(f"{k:22s} peak {20*np.log10(np.abs(x).max()):6.1f} dB")
rms=lambda a,b:20*np.log10(np.sqrt((( mix*g)[int(a*SR):int(b*SR)]**2).mean())+1e-9)
for n,a,b in(("spins",.1,1.0),("names",1.0,2.4),("sheen",2.8,4.1),("phantom",a1,a1+.4),("ascendant",a2,a2+.4),("eternus",a3,a3+.5),("tail",7.2,7.6),("last",7.95,8)): print(f"{n:10s} {rms(a,b):6.1f} dB")
