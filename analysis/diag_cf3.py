"""Descriptive look at the CF3 false alarms (after the one-time test) for model D."""
import numpy as np, pandas as pd, lib, genfix2_confirm as F
from genfix2_gap import gapaware, calib, add_variants, raw_runs, DROP, KEEP
U="/mnt/user-data/uploads/VEYRA-veins-iter2-attackgen"
best=lib.tuned("lgbm"); V,ng,tr,t2,cf,s4,R0=F.load_all(U)
c3=raw_runs("/home/claude/veyra_iter2/VEYRA-veins-iter2-attackgen/cf3_test/all_runs.parquet")
c3=gapaware(add_variants(c3[c3.seed.between(41,50)], calib(c3[c3.seed==51],"CF3")))
feats=[f if f!="rcv_ratio" else "rcv_cal" for f in lib.F if f not in DROP and f!="spd_mismatch_mean_w10"]; cols=sorted(set(KEEP+feats))
train=pd.concat([gapaware(V["veyra_train"]),gapaware(ng),gapaware(tr[tr.seed<=23])],ignore_index=True)[cols]
val=pd.concat([gapaware(V["veyra_val"]),gapaware(tr[tr.seed>=24])],ignore_index=True)[cols]
lib.F=feats; m=lib.fit("lgbm",best,lib.sub_cars(train,0.8,0),0); thr=lib.threshold(lib.raw("lgbm",m,val),(val.label==0).to_numpy())
h=c3[c3.label==0].reset_index(drop=True); h["route"]=h.sender.str.extract(r"confirm3\.(\d+)")[0].astype(int)%8
h["fl"]=lib.raw("lgbm",m,h)>thr
C=pd.DataFrame(m.predict(h[feats].to_numpy("float32"),pred_contrib=True)[:,:-1],columns=feats)
for r in [3,5,4]:
    sel=((h.route==r)&h.fl).values
    print(f"route {r}: flagged {h[h.route==r].fl.mean():.3f}; top SHAP:", C[sel].mean().sort_values(ascending=False).head(4).round(2).to_dict())
h["age"]=h.t_send-h.groupby("sender").t_send.transform("min")
print("by car age:", h.groupby(pd.cut(h.age,[-1,2,5,30,1000]),observed=True).fl.mean().round(3).to_dict())
print("by event:", h.groupby(h.event.fillna("")).fl.agg(["mean","size"]).round(3).to_dict())
print("by speed:", h.groupby(pd.cut(h.spd,[-.1,2,5,8,11,30]),observed=True).fl.mean().round(3).to_dict())
print("acl p95 train vs cf3:", round(train[train.label==0].acl.abs().quantile(.95),2), round(h.acl.abs().quantile(.95),2))
print("all flagged top SHAP:", C[h.fl.values].mean().sort_values(ascending=False).head(6).round(2).to_dict())
