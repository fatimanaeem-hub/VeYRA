import pandas as pd, numpy as np, rl_ft as R
grid = R.episodes([8, 9, 10])
rows = []
for ft in R.ACTIONS:
    df = R.evaluate(R.static(ft), grid); df["ft"] = ft; rows.append(df)
T = pd.concat(rows); T["regime"] = np.where(T.attack == "none", "honest", "attack")
T.to_csv("static_sweep_test.csv", index=False)
print(T.groupby(["ft"]).agg(reward=("reward","mean"), lat50=("honest_latency_p50","median"), fin=("honest_finalised_share","mean"),
      lies=("lies_finalised","sum"), exposed=("exposed_readings","sum")).round(3).to_string())
