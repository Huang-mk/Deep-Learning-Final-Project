"""Small offline line-pair classifier. Geometry uses page coordinates, not image pixels."""
from functools import lru_cache
from pathlib import Path

import numpy as np

WEIGHTS=Path(__file__).resolve().parents[1]/"models"/"paragraph.npz"


def features(a,b,ta,tb,right):
    h=max(a[3]-a[1],.01)
    w=max(right-a[0],h)
    atext,btext=ta.strip(),tb.strip()
    return [
        max(-1.,min((b[1]-a[3])/h,3.)),
        min((b[3]-b[1])/h,3.),
        max(-5.,min((b[0]-a[0])/h,5.)),
        max(-5.,min((b[2]-a[2])/h,5.)),
        min((a[2]-a[0])/h,65.)/30,
        min((b[2]-b[0])/h,65.)/30,
        min(1.5,(a[2]-a[0])/w), min(1.5,(b[2]-b[0])/w),
        min(10.,max(0.,(right-a[2])/h))/5,
        float(atext.endswith(('.', '。','!','！','？','?',':','：',';','；'))),
        float(atext.endswith(('-', '‐',',','，'))),
        float(btext[:1].islower()), float(btext[:1].isdigit()),
        float(atext[:1].isdigit()), float(abs(a[0]-b[0])<.25*h),
    ]


@lru_cache(1)
def load():
    if not WEIGHTS.exists():
        return None
    with np.load(WEIGHTS,allow_pickle=False) as data:
        return tuple(data[k] for k in ('w0','b0','w1','b1','w2','b2'))


def probability(a,b,ta,tb,right):
    weights=load()
    if weights is None:
        return None
    w0,b0,w1,b1,w2,b2=weights
    x=np.asarray(features(a,b,ta,tb,right),dtype=np.float32)
    x=np.maximum(x@w0+b0,0)
    x=np.maximum(x@w1+b1,0)
    return float(1/(1+np.exp(-np.clip((x@w2+b2)[0],-50,50))))
