"""Photographs of pages: find the page, take out the perspective, even out the light. Works on a copy; NumPy and Pillow only."""
import os
import numpy as np
from PIL import Image,ImageFilter
def taken(im,path):
    """was this image made by a camera? (the photographs taken in the program itself are named photo_...)"""
    if os.path.basename(path).startswith('photo_'): return True
    try: e=im.getexif()
    except Exception: return False
    x=e.get_ifd(0x8769) if e else {}
    return bool(e and (e.get(271) or e.get(272)) and (x.get(0x829A) or x.get(0x920A) or x.get(0x829D)))          # exposure time, focal length or aperture
def uneven(im):
    """does this grey image without camera data look like a photograph of a page? Uneven light on the paper, or a page seen at an angle on a darker table; scans have neither"""
    if min(im.size)<600: return False
    k=max(im.size)/300; s=im.resize((max(1,round(im.width/k)),max(1,round(im.height/k))),Image.BOX).filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.MedianFilter(9)); a=np.asarray(s,float); h,w=a.shape; c=a[h//8:-(h//8),w//8:-(w//8)]; lo,hi=np.percentile(c,[8,92])
    step=float(np.percentile(np.abs(np.diff(np.asarray(s.filter(ImageFilter.GaussianBlur(4)),float)[h//8:-(h//8),w//8:-(w//8)],axis=1)),90))
    if lo<.8*hi and lo>.15*hi and step>.15 and (np.abs(c-np.median(c))>.06*hi).mean()>.3: return True
    Q=corners(im)
    if Q is None: return False
    P=Q*[im.width,im.height]; e=np.roll(P,-1,0)-P; t=np.degrees(np.arctan2(e[:,1],e[:,0])); t=(t+45)%90-45; ins=np.minimum(Q,1-Q)
    return bool(np.ptp(t)>1.5 and (ins>.015).sum()>=4)
def looks(im): return uneven(im) and pitch(even(im))>0          # covers and plates are left as they are
def otsu(a):
    h=np.bincount(a.ravel(),minlength=256).astype(float); w=h.cumsum(); m=(h*np.arange(256)).cumsum(); W=w[-1]; M=m[-1]
    with np.errstate(all='ignore'): v=np.nan_to_num((M*w-W*m)**2/(w*(W-w)))
    return int(v.argmax())
def blob(B):
    """the connected part of B that holds most of the middle of the picture"""
    h,w=B.shape; s=np.zeros_like(B); s[h*2//5:h*3//5,w*2//5:w*3//5]=B[h*2//5:h*3//5,w*2//5:w*3//5]
    while 1:
        n=s.copy()
        for ax in(0,1):          # spread along whole runs, first down the columns, then along the rows
            b=B if ax else B.T; q=n if ax else n.T; st=b&~np.pad(b,((0,0),(1,0)))[:,:-1]; idx=np.where(b,st.cumsum(1),0)+np.arange(b.shape[0])[:,None]*(b.shape[1]+1); hit=np.zeros(b.shape[0]*(b.shape[1]+1)+1,bool); hit[idx[q&b]]=True; f=hit[idx]&b; n=f if ax else f.T
        if (n==s).all(): return s
        s=n
def line(t,v):
    """robust straight line v=a*t+b"""
    k=np.ones(len(t),bool); best=None; R=np.random.default_rng(1)
    for _ in range(200):
        i,j=R.integers(0,len(t),2)
        if abs(t[i]-t[j])<len(t)*.2: continue
        a=(v[j]-v[i])/(t[j]-t[i]); g=np.abs(v-a*t-(v[i]-a*t[i]))<2.5
        if best is None or g.sum()>best.sum(): best=g
    if best is None or best.sum()<8: return None
    a,b=np.polyfit(t[best],v[best],1); return a,b,best.mean()
def corners(im):
    """the four corners of the page (top left, top right, bottom right, bottom left) as shares of width and height, or None when it is not clear"""
    k=480/max(im.size); s=im.resize((max(1,round(im.width*k)),max(1,round(im.height*k))),Image.BOX); s=s.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.MinFilter(7)).filter(ImageFilter.GaussianBlur(1.5)); a=np.array(s); h,w=a.shape
    t=otsu(a); C=[t]; d=a[a<=t]; u=a[a>t]          # a shadow across the page needs a lower limit, a pale table a higher one
    if len(d)>.1*a.size: C.append(otsu(d))
    if len(u)>.1*a.size: C.append(otsu(u))
    C+=[(C[0]+c)//2 for c in C[1:]]; best=None
    for t in C:
        q=frame(blob(a>t),w,h)
        if q and (best is None or q[0]>best[0]): best=q
    return (best[1]+.5)/[w,h] if best else None
def frame(m,w,h):
    """-> (quality, four corners) of the page-shaped area m, or None"""
    if not .2<m.mean()<.985: return None
    c=np.where(m.sum(0)>.25*m.sum(0).max())[0]; r=np.where(m.sum(1)>.25*m.sum(1).max())[0]; y=np.arange(h); x=np.arange(w)
    ry=r[(r>r[0]+.06*len(r))&(r<r[-1]-.06*len(r))]; cx=c[(c>c[0]+.06*len(c))&(c<c[-1]-.06*len(c))]
    if len(ry)<40 or len(cx)<40: return None
    L=line(ry,m[ry].argmax(1)); R=line(ry,w-1-m[ry][:,::-1].argmax(1)); T=line(cx,m[:,cx].argmax(0)); D=line(cx,h-1-m[::-1][:,cx].argmax(0))
    if any(q is None or q[2]<.45 for q in(L,R,T,D)): return None
    X=lambda V,H:((lambda yy:(V[0]*yy+V[1],yy))((H[0]*V[1]+H[1])/(1-H[0]*V[0])))
    Q=np.array([X(L,T),X(R,T),X(R,D),X(L,D)]); e=np.roll(Q,-1,0)-Q; n=np.hypot(*e.T); ar=abs(np.dot(Q[:,0],np.roll(Q[:,1],-1))-np.dot(Q[:,1],np.roll(Q[:,0],-1)))/2
    ang=[np.degrees(np.arccos(np.clip(np.dot(-e[i-1],e[i])/(n[i-1]*n[i]),-1,1))) for i in range(4)]
    if ar<.2*w*h or min(ang)<62 or max(ang)>118 or min(n[0],n[2])/max(n[0],n[2])<.6 or min(n[1],n[3])/max(n[1],n[3])<.6 or (Q<-.08*max(w,h)).any() or (Q[:,0]>1.08*w).any() or (Q[:,1]>1.08*h).any(): return None
    im2=Image.new('1',(w,h)); from PIL import ImageDraw
    ImageDraw.Draw(im2).polygon([tuple(p) for p in Q],fill=1); P=np.array(im2)
    if (m&P).sum()<.8*P.sum() or (m&P).sum()<.8*m.sum(): return None
    return min(q[2] for q in(L,R,T,D))+(m&P).sum()/(m|P).sum()+.3*ar/(w*h),Q
def warp(im,Q):
    """the four corners become a rectangle"""
    Q=Q*[im.width,im.height]; n=np.hypot(*(np.roll(Q,-1,0)-Q).T); W,H=round(max(n[0],n[2])),round(max(n[1],n[3])); A=[]; b=[]
    for (X,Y),(x,y) in zip([(0,0),(W,0),(W,H),(0,H)],Q): A+=[[X,Y,1,0,0,0,-x*X,-x*Y],[0,0,0,X,Y,1,-y*X,-y*Y]]; b+=[x,y]
    return im.transform((W,H),Image.PERSPECTIVE,tuple(np.linalg.solve(np.array(A,float),np.array(b,float))),Image.BICUBIC,fillcolor=255)
def even(im):
    """divide by the light on the paper, so that shadows go and the paper is white"""
    k=max(im.size)/600; s=im.resize((max(1,round(im.width/k)),max(1,round(im.height/k))),Image.BOX).filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.MedianFilter(9)).filter(ImageFilter.GaussianBlur(6))
    a=np.asarray(im,np.float32); L=np.asarray(s.resize(im.size,Image.BICUBIC),np.float32); g=a/np.maximum(L,max(16,.3*float(np.percentile(L[::8,::8],90))))
    d=float(np.percentile(g[::4,::4],1)); d=min(d,.6); return Image.fromarray(np.clip((g-d)/(.93-d)*255,0,255).astype(np.uint8))
def pitch(im):
    """distance of the text lines in pixels, or 0; looked for in many small fields, so that pictures and columns do not hide it"""
    k=max(1,im.height/1600); a=255-np.asarray(im.resize((max(1,round(im.width/k)),max(1,round(im.height/k))),Image.BOX),np.float32); h,w=a.shape; V=[]
    if h<120: return 0
    H=max(110,h//5); N=max(8,min(24,w//50))
    for t in range(0,h-H+1,max(1,H//2)):
        for i in range(N):
            r=a[t:t+H,w*i//N:w*(i+1)//N].mean(1); r=r-np.convolve(np.pad(r,30,'edge'),np.ones(61)/61,'valid'); n=len(r); f=np.fft.rfft(r,2*n); c=np.fft.irfft(f*np.conj(f))[:n//2]/(np.arange(n,n-n//2,-1)/n)
            if c[0]<60*n: continue          # blank paper
            c=c/c[0]; P=[j for j in range(8,len(c)-1) if c[j]>c[j-1] and c[j]>=c[j+1] and c[j]>.3]
            if P: q=max(c[j] for j in P); V.append(next(j for j in P if c[j]>.6*q))
    if len(V)<6: return 0
    V=np.array(V,float); n=[(np.abs(V-v)<.12*v).sum() for v in V]; m=V[int(np.argmax(n))]; g=V[np.abs(V-m)<.12*m]
    return float(np.median(g))*k if len(g)>=max(6,.35*len(V)) else 0
def edge(a): r=a.mean(1); return float(np.square(np.diff(r)).sum())
def flatten(im,p):
    """follow the text lines from strip to strip and pull them level; p: distance of the lines"""
    k=max(1,im.height/1600); a=(np.asarray(im.resize((max(1,round(im.width/k)),max(1,round(im.height/k))),Image.BOX))<140).astype(np.float32); h,w=a.shape; N=max(16,min(40,w//28)); xs=np.linspace(0,w,N+1).astype(int); S=max(3,int(.4*p/k)); H=int(max(6*p/k,h/6)); ys=np.arange(H//2,h-H//2+1,max(1,H//2)); D=[]
    c=np.stack([a[:,xs[i]:xs[i+1]].mean(1) for i in range(N)]); c[c>.75]=0; c=(np.pad(c,((0,0),(1,1)),'edge')[:,:-2]+c+np.pad(c,((0,0),(1,1)),'edge')[:,2:])/3
    for y in ys:
        t=y-H//2; b=c[:,max(0,t):t+H]; n=b.shape[1]
        for i in range(N-1):
            u=b[i]-b[i].mean(); v=b[i+1]-b[i+1].mean(); q=np.sqrt((u@u)*(v@v))
            if b[i].mean()<.03 or b[i+1].mean()<.03 or q<=0: continue
            C=[(u[max(0,-z):n-max(0,z)]@v[max(0,z):n-max(0,-z)])/q for z in range(-S,S+1)]; j=int(np.argmax(C))
            if C[j]<.45 or j in(0,2*S): continue
            z=j-S+.5*(C[j-1]-C[j+1])/(C[j-1]-2*C[j]+C[j+1]-1e-9); D.append((xs[i+1]/w*2-1,y/h*2-1,z/((xs[min(N,i+2)]-xs[i])/2)*w/2,C[j]))
    if len(D)<40: return im,False
    x,y,z,q=np.array(D).T; x0,x1=np.percentile(x,[1,99]); y0,y1=y.min(),y.max(); E=[(i,j) for i in range(6) for j in range(3) if i+j<6]
    F=lambda x,y:np.stack([x**i*y**j for i,j in E],-1); A=F(x,y); W=q.copy(); R=np.diag([.02*len(D)*.02*(1+i+j)**2 if i+j else 0 for i,j in E])
    for _ in range(12): g=np.linalg.solve(A.T@(A*W[:,None])+R,A.T@(W*z)); e=np.abs(z-A@g); W=q/(1+(e/(1.5*np.median(e)+1e-6))**2)
    X=np.linspace(-1,1,65); Y=np.linspace(-1,1,25); G=F(*np.meshgrid(X.clip(x0,x1),Y.clip(y0,y1)))@g; V=np.concatenate([np.zeros((25,1)),np.cumsum((G[:,1:]+G[:,:-1])/2*(X[1]-X[0]),1)],1); V-=V[:,32:33]; V*=k
    V-=np.median(V,1,keepdims=True)
    if np.abs(V).max()>.2*im.height or np.abs(V).max()<.1*p: return im,False
    gx=np.linspace(0,im.width,65).round().astype(int); gy=np.linspace(0,im.height,25).round().astype(int); M=[]
    for j in range(24):
        for i in range(64): M.append(((gx[i],gy[j],gx[i+1],gy[j+1]),(gx[i],gy[j]+V[j,i],gx[i],gy[j+1]+V[j+1,i],gx[i+1],gy[j+1]+V[j+1,i+1],gx[i+1],gy[j]+V[j,i+1])))
    o=im.transform(im.size,Image.MESH,[(b,tuple(map(float,q))) for b,q in M],Image.BICUBIC,fillcolor=255)
    o2=(np.asarray(o.resize((w,h),Image.BOX))<140).astype(np.float32); return (o,True) if edge(o2)>1.05*edge(a) else (im,False)
def page(im):
    """grey photograph -> (page, dots per inch as if printed at ordinary size, notes)"""
    Q=corners(im); im=warp(im,Q) if Q is not None else im; im=even(im); p=pitch(im); flat=False
    for _ in range(2):          # the second round takes what the first left over
        if p: im,f=flatten(im,p); flat|=f; p=pitch(im) or p
    d=im.height/9.5
    if p: d=min(max(p*6,im.height/14),im.height/1.5)          # lines of a book stand about a sixth of an inch apart
    return im,d,dict(found=Q is not None,lines=bool(p),flat=flat,sharp=sharp(im,d))
def sharp(im,d):
    """steepness of the letter edges at reading size; below about 60 the print is blurred"""
    z=300/d; a=np.asarray(im.resize((max(1,round(im.width*z)),max(1,round(im.height*z))),Image.LANCZOS),np.int16); g=np.abs(np.diff(a,axis=1)); return float(np.percentile(g,99))
