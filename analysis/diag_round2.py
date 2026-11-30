import glob, numpy as np, pandas as pd, lib, genfix2_dev as G
U="/mnt/user-data/uploads/VEYRA-veins-iter2-attackgen"
best=lib.tuned("lgbm")
raw0=pd.concat([G.raw_runs(f) for f in sorted(glob.glob(f"{U}/dataset-person*/all_runs.parquet"))],ignore_index=True)
tr=G.raw_runs(f"{U}/genfix_train/all_runs.parquet"); cf=G.raw_runs(f"{U}/genfix_confirm/all_runs.parquet"); cf=cf[cf.seed>=17]
ng=lib.L("ng_train").copy(); ng["config"]=ng.group
vtr=lib.L("veyra_train").copy(); vtr["config"]=vtr.group; vval=lib.L("veyra_val").copy(); vval["config"]=vval.group
feats=[f for f in lib.F if f not in G.DROP+["rcv_ratio"]]
cols=sorted(set(G.KEEP+feats))
train=pd.concat([vtr,ng,tr[tr.seed<=23]],ignore_index=True)[cols]; val=pd.concat([vval,tr[tr.seed>=24]],ignore_index=True)[cols]
lib.F=feats
m=lib.fit("lgbm",best,lib.sub_cars(train,0.8,0),0); thr=lib.threshold(lib.raw("lgbm",m,val),(val.label==0).to_numpy())
h=cf[cf.label==0].reset_index(drop=True); s=lib.raw("lgbm",m,h); fl=s>thr
print("dev honest FPR",fl.mean().round(4), "n",len(h))
C=m.predict(h[feats].to_numpy("float32"),pred_contrib=True)[:, :-1]
contrib=pd.DataFrame(C,columns=feats)
print("mean SHAP (log-odds) on FLAGGED honest dev readings, top 10:")
print(contrib[fl].mean().sort_values(ascending=False).head(10).round(3).to_string())
# train honest (TR + veyra) vs dev honest distribution of top features
th=pd.concat([vtr[vtr.label==0],tr[(tr.label==0)&(tr.seed<=23)]])
top=contrib[fl].mean().sort_values(ascending=False).head(6).index
for f in top:
    a,b=th[f].astype(float),h[f].astype(float)
    print(f"{f:24s} train p50 {a.median():8.3f} p95 {a.quantile(.95):8.3f} | dev p50 {b.median():8.3f} p95 {b.quantile(.95):8.3f} | dev flagged p50 {b[fl].median():8.3f}")
# by event / speed / heading rate
h["fl"]=fl
print(h.groupby(pd.cut(h.spd,[0,2,5,8,11,14,30])).fl.agg(['mean','size']).round(3).to_string())
print(h.groupby(pd.cut(h.hed_rate.abs(),[-.01,2,5,10,20,45,400])).fl.agg(['mean','size']).round(3).to_string())
print("by run time since car's first reading");
h["age"]=h.t_send-h.groupby("sender").t_send.transform("min")
print(h.groupby(pd.cut(h.age,[-1,2,5,10,30,1000])).fl.agg(['mean','size']).round(3).to_string())
print(h.groupby("event").fl.agg(['mean','size']).round(3).to_string())
print("cars: share of flagged readings per car (top)"); pc=h.groupby("sender").fl.mean().sort_values(ascending=False); print(pc.describe().round(3).to_string()); print((pc>0.5).mean())
