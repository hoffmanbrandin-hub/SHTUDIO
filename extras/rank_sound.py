"""Sound for the rank ladder clip (8 s, 60 fps), on the same frames as the picture. Key of D. Stems add up to the mix."""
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
D=146.83; PENT=[0,2,4,7,9]; note=lambda k:D*2*2**((12*(k//5)+PENT[k%5])/12)   # D major pentatonic, going up
spin,pops,sheen,lit=(np.zeros((N,2)) for _ in range(4))
# ---- 1. the spins: air that speeds past twice per turn and slows with the badge
DUR=96/60
for i in range(11):
    d=DUR+.1; t=T(d); x=np.clip(t/DUR,0,1); turn=1-(1-x)**4; v=(1-x)**3
    flut=.35+.65*(.5+.5*np.cos(2*np.pi*2*turn))              # edge-on, face-on
    fc=(260+1500*v**.6)*(1+.045*i)
    w=sweep_noise(d,fc,1.5)*flut*v**.85*np.minimum(1,t/.05)
    add(spin,fade(w,.02,.08),fr(6+4*i),db(-14),pan_of(i)*.9)
whole=T(1.9); w=sweep_noise(1.9,300+2200*np.sin(np.pi*np.clip(whole/1.5,0,1))**2,.9)*np.sin(np.pi*np.clip(whole/1.75,0,1))**1.6
add(spin,fade(w,.05,.1),.02,db(-14.5))                         # one wide whoosh under all of them
t=T(1.2); add(spin,fade(np.sin(2*np.pi*(48*t+18*(1-np.exp(-t*6))/6))*np.exp(-t*3.2),.01,.1),fr(6),db(-21))
# ---- 2. names and numbers: a soft pop each, its badge's material touching down, and the count ticking
MAT=["brick","stone","iron","metal","metal","metal","metal","glass","glass","metal","glass"]
for i in range(11):
    t0=fr(60+4*i); p=pan_of(i); f=note(i); t=T(.16)
    add(pops,fade(np.sin(2*np.pi*(f*t+f*.9*(1-np.exp(-t*70))/70))*np.exp(-t*30),.0015,.02),t0,db(-15),p)
    add(pops,fade(filt(rng.standard_normal(int(.012*SR)),2500,9000)*np.exp(-T(.012)*400),.0004,.004),t0,db(-20),p)
    if MAT[i] in("brick","stone"): hit=filt(rng.standard_normal(int(.12*SR)),120,900)*np.exp(-T(.12)*45)*.9
    elif MAT[i]=="glass": hit=modal(f*4,[1,2.32,4.25,6.63],[.5,.3,.16,.08],[.5,.3,.16,.1],.9)*.35
    else: hit=modal(f*3,[1,2.76,5.40,8.93],[.34,.2,.11,.05],[.5,.34,.2,.1] if MAT[i]=="metal" else [.5,.2,.08,.02],.7)*.42
    add(pops,hit,t0+.055,db(-19),p)
    m=9+i%3                                                  # ticks where the number has climbed another step
    for k in range(1,m):
        tk=48/60*(1-(1-k/m)**.25); g=(1-.55*k/m)
        b=T(.02); add(pops,fade(np.sin(2*np.pi*(2600+90*i+45*k)*b)*np.exp(-b*330),.0004,.004),t0+tk,db(-29)*g,p*.9)
# ---- 3. the sheen: a glassy run up the ladder
for i in range(11):
    c=fr(168+6*i+22); p=pan_of(i)
    for j,(r,g) in enumerate(((4,1),(6,.5),(8,.35))):
        d=.95; t=T(d); f=note(i)*r*(1+.0016*(j-1)); add(sheen,fade(np.sin(2*np.pi*f*t+rng.uniform(0,6))*np.exp(-t*5)*np.minimum(1,t/.03),.01,.05),c-.05+.012*j,db(-27.5)*g,p)
d=fr(60+56); t=T(d); w=sweep_noise(d,3200*(2.6**(t/d)),2.2)*np.sin(np.pi*t/d)**1.5; i0=int(fr(170)*SR); w=fade(w,.05,.05); a=(np.linspace(-.7,.7,len(w))+1)*np.pi/4
sheen[i0:i0+len(w),0]+=w*db(-21)*np.cos(a); sheen[i0:i0+len(w),1]+=w*db(-21)*np.sin(a)
# ---- 4. Phantom, Ascendant, Eternus: each one bigger and brighter
def riser(at,d,g,p,f0,f1):
    t=T(d); w=sweep_noise(d,f0*(f1/f0)**(t/d),1.6)*(t/d)**2.6; add(lit,fade(w,.02,.012),at-d,g,p)
def chord(at,fs,g,p,att,dec,d,bright):
    for k,f in enumerate(fs):
        for s in(-1,1):
            t=T(d); f2=f*(1+s*.0022); y=sum(np.sin(2*np.pi*f2*h*t+rng.uniform(0,6))/h**(2.1-bright)*np.exp(-t*(dec*(1+.35*(h-1)))) for h in range(1,7))
            add(lit,fade(y*(1-np.exp(-t/att)),.004,.3),at,g/len(fs),np.clip(p+s*.35,-1,1))
def boom(at,g,f0,f1,dec):
    t=T(1.6); add(lit,fade(np.sin(2*np.pi*(f1*t+(f0-f1)*(1-np.exp(-t*22))/22))*np.exp(-t*dec),.002,.2),at,g)
def bell(at,f,g,p): add(lit,modal(f,[1,2.0,2.76,4.07,5.4],[1.3,.9,.55,.3,.18],[.5,.28,.2,.12,.08],2.4),at,g,p)
a1,a2,a3=(fr(f+6) for f in(264,300,336))
riser(a1,.40,db(-20),.35,300,1800);  boom(a1,db(-17),80,46,4.5); chord(a1,[D,D*1.5,D*2,D*3],db(-12.5),.42,.02,2.3,1.9,.4);   bell(a1,D*4,db(-18.5),.44)
riser(a2,.45,db(-20),.45,450,3600);  boom(a2,db(-14),90,50,4);   chord(a2,[D*1.5,D*2,D*2*2**(4/12)],db(-12.5),.55,.02,2.1,2.0,.35);    bell(a2,D*6,db(-18),.58)
riser(a3,.60,db(-15),.5,500,8500);   boom(a3,db(-8),110,36.7,2.6)
chord(a3,[D,D*2,D*3,D*4,D*4*2**(4/12)],db(-7),.25,.012,1.25,2.3,.6); [bell(a3+.0,D*8,db(-16),.7),bell(a3+.09,D*12,db(-20),.3),bell(a3+.18,D*16,db(-23),-.1)]
t=T(.5); add(lit,fade(filt(rng.standard_normal(len(t)),4000,14000)*np.exp(-t*11),.001,.05),a3,db(-19),.45)
for k in range(26): u=rng.uniform(.1,1.7); add(lit,modal(D*8*2**(rng.choice([0,4,7,12,16,19])/12),[1,2.76],[.25,.1],[.6,.2],.5),a3+u,db(-31)*(1-u/2.2),rng.uniform(-.9,.9))
# ---- rooms, one master level for everything, and a clean end
stems={"1 Spins":spin+verb(spin,.9)*.16,"2 Names and numbers":pops+verb(pops,1.0,lo=400)*.22,"3 Sheen":sheen+verb(sheen,1.9,lo=900,hi=11000)*.5,"4 Light ups":lit+verb(lit,2.4,.02,220,9000)*.33}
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
