import glob, numpy as np, pandas as pd, lib, genfix2_gap as G
U="/mnt/user-data/uploads/VEYRA-veins-iter2-attackgen"
best=lib.tuned("lgbm")
raw0=pd.concat([G.raw_runs(f) for f in sorted(glob.glob(f"{U}/dataset-person*/all_runs.parquet"))],ignore_index=True)
def veyra(n,seeds):
    p=lib.L(n).copy(); r=raw0[raw0.seed.isin(seeds)]; p["rsu"]=r.rsu.values; p["rcv_dist"]=r.rcv_dist.values; p["config"]=p.group
    p["t_send"]=r.t_send.values; return G.gapaware(p.assign(rcv_cap=np.maximum(0,p.rcv_dist-1000)/1000))
vtr,vval=veyra("veyra_train",range(1,7)),veyra("veyra_val",(7,8))
ng=lib.L("ng_train").copy(); ng["config"]=ng.group; ng["rcv_cap"]=0.0; ng=G.gapaware(ng)
cap=lambda d: d.assign(rcv_cap=np.maximum(0,d.rcv_dist-1000)/1000)
tr=G.gapaware(cap(G.raw_runs(f"{U}/genfix_train/all_runs.parquet"))); cf=G.raw_runs(f"{U}/genfix_confirm/all_runs.parquet"); cf=G.gapaware(cap(cf[cf.seed>=17]))
feats=[f if f!="rcv_ratio" else "rcv_cap" for f in lib.F if f not in G.DROP]
cols=sorted(set(G.KEEP+feats))
train=pd.concat([vtr,ng,tr[tr.seed<=23]],ignore_index=True)[cols]; val=pd.concat([vval,tr[tr.seed>=24]],ignore_index=True)[cols]
lib.F=feats
m=lib.fit("lgbm",best,lib.sub_cars(train,0.8,0),0); thr=lib.threshold(lib.raw("lgbm",m,val),(val.label==0).to_numpy())
h=cf[cf.label==0].reset_index(drop=True); fl=lib.raw("lgbm",m,h)>thr; h["fl"]=fl
print("dev honest FPR",fl.mean().round(4))
C=pd.DataFrame(m.predict(h[feats].to_numpy("float32"),pred_contrib=True)[:,:-1],columns=feats)
print(C[fl].mean().sort_values(ascending=False).head(8).round(3).to_string())
h["age"]=h.t_send-h.groupby("sender").t_send.transform("min")
print(h.groupby(pd.cut(h.age,[-1,2,5,10,30,1000])).fl.agg(['mean','size']).round(3).to_string())
print(h.groupby(pd.cut(h.dt,[0,1.05,1.5,5,1000])).fl.agg(['mean','size']).round(3).to_string())
print(h.groupby(pd.cut(h.spd,[-.1,2,5,8,11,30])).fl.agg(['mean','size']).round(3).to_string())
# car-level 3-of-5 rule
h=h.sort_values(["sender","t_send"]); h["k5"]=h.groupby("sender").fl.transform(lambda s:s.rolling(5,min_periods=1).sum())
print("honest cars ever flagged by 3-of-5:", (h.groupby("sender").k5.max()>=3).mean().round(3), "of", h.sender.nunique())
v=val[val.label==0]
