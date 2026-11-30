"""Descriptive breakdown of the CF2 false alarms for the frozen winner (C + gap), after the one-time test."""
import numpy as np, pandas as pd, lib, genfix2_confirm as F
from genfix2_gap import gapaware, calib, add_variants, raw_runs, DROP, KEEP
U="/mnt/user-data/uploads/VEYRA-veins-iter2-attackgen"
best=lib.tuned("lgbm"); V,ng,tr,t2,cf,s4,R0=F.load_all(U)
c2=raw_runs("/home/claude/genfix2_data/genfix2_confirm2/all_runs.parquet"); cal=c2[c2.seed==36]
c2=gapaware(add_variants(c2[c2.seed.between(26,35)], calib(cal,"CF2")))
feats=[f if f!="rcv_ratio" else "rcv_cal" for f in lib.F if f not in DROP]; cols=sorted(set(KEEP+feats))
train=pd.concat([gapaware(V["veyra_train"]),gapaware(ng),gapaware(tr[tr.seed<=23])],ignore_index=True)[cols]
val=pd.concat([gapaware(V["veyra_val"]),gapaware(tr[tr.seed>=24])],ignore_index=True)[cols]
lib.F=feats; m=lib.fit("lgbm",best,lib.sub_cars(train,0.8,0),0); thr=lib.threshold(lib.raw("lgbm",m,val),(val.label==0).to_numpy())
h=c2[c2.label==0].reset_index(drop=True); h["fl"]=lib.raw("lgbm",m,h)>thr
print("CF2 honest FPR", round(h.fl.mean()*100,2))
h["age"]=h.t_send-h.groupby("sender").t_send.transform("min")
for name,k in [("rsu",h.rsu),("car age (s)",pd.cut(h.age,[-1,2,5,30,1000])),("gap before reading (s)",pd.cut(h.dt,[0,1.05,1.5,5,1000])),
               ("speed (m/s)",pd.cut(h.spd,[-.1,2,5,8,11,30])),("distance to RSU (m)",pd.cut(h.rcv_dist,[0,100,300,450,2000]))]:
    t=h.groupby(k,observed=True).fl.agg(["mean","size"]); t["share_of_FA"]=h.groupby(k,observed=True).fl.sum()/h.fl.sum()
    print("\n",name); print(t.round(3).to_string())
C=pd.DataFrame(m.predict(h[feats].to_numpy("float32"),pred_contrib=True)[:,:-1],columns=feats)
print("\nmean SHAP on flagged:"); print(C[h.fl.values].mean().sort_values(ascending=False).head(6).round(3).to_string())

# same model on the training-area validation data and on the dev roads, by car age
raw0=pd.concat([raw_runs(f) for f in sorted(__import__("glob").glob(f"{U}/dataset-person*/all_runs.parquet"))],ignore_index=True)
vv=V["veyra_val"].copy(); vv["t_send"]=raw0[raw0.seed.isin((7,8))].t_send.values; vv=gapaware(vv)
for name,d in [("VEYRA val (route0)",vv),("TR val",gapaware(tr[tr.seed>=24])),("dev CF",gapaware(cf))]:
    x=d[d.label==0].copy(); x["fl"]=lib.raw("lgbm",m,x)>thr; x["age"]=x.t_send-x.groupby("sender").t_send.transform("min")
    print(name, "honest FPR by car age:", x.groupby(pd.cut(x.age,[-1,2,5,30,1000]),observed=True).fl.mean().round(3).to_dict())
a=pd.concat([raw0[raw0.seed<=6], tr[tr.seed<=23]]); a["age"]=a.t_send-a.groupby("sender").t_send.transform("min")
print("training: lie share among readings with car age <= 2 s:", round(a[a.age<=2].label.mean(),3), "| overall:", round(a.label.mean(),3))
