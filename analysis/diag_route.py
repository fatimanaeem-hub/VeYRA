import numpy as np, pandas as pd, lib, genfix2_confirm as F
from genfix2_gap import gapaware, calib, add_variants, raw_runs, DROP, KEEP
U="/mnt/user-data/uploads/VEYRA-veins-iter2-attackgen"
best=lib.tuned("lgbm"); V,ng,tr,t2,cf,s4,R0=F.load_all(U)
c2=raw_runs("/home/claude/genfix2_data/genfix2_confirm2/all_runs.parquet")
c2=gapaware(add_variants(c2[c2.seed.between(26,35)], calib(c2[c2.seed==36],"CF2")))
feats=[f if f!="rcv_ratio" else "rcv_cal" for f in lib.F if f not in DROP]; cols=sorted(set(KEEP+feats))
train=pd.concat([gapaware(V["veyra_train"]),gapaware(ng),gapaware(tr[tr.seed<=23])],ignore_index=True)[cols]
val=pd.concat([gapaware(V["veyra_val"]),gapaware(tr[tr.seed>=24])],ignore_index=True)[cols]
lib.F=feats; m=lib.fit("lgbm",best,lib.sub_cars(train,0.8,0),0); thr=lib.threshold(lib.raw("lgbm",m,val),(val.label==0).to_numpy())
h=c2[(c2.label==0)].reset_index(drop=True); h["route"]=h.sender.str.extract(r"confirm2\.(\d+)")[0].astype(int)%8
h["fl"]=lib.raw("lgbm",m,h)>thr
print(h.groupby("route").fl.agg(["mean","size"]).round(3).to_string())
C=pd.DataFrame(m.predict(h[feats].to_numpy("float32"),pred_contrib=True)[:,:-1],columns=feats)
r1=(h.route==1).values
print("SHAP on route-1 flagged readings:"); print(C[r1&h.fl.values].mean().sort_values(ascending=False).head(6).round(3).to_string())
print(h[r1][["spd_mismatch_mean_w10","spd","road_edge","road_edge_jump","rcv_cal","rcv_dist","kin_err_mean_w10","spd_std_w"]].describe().round(3).to_string())
print("others:"); print(h[~r1][["spd_mismatch_mean_w10","road_edge","road_edge_jump","rcv_cal","spd_std_w"]].describe().round(3).to_string())
