# VEYRA operator console

A browser console that shows the whole system working as one: cars on the city map sending readings to the three
roadside units, each reading's route through the gateway (post-quantum checks, LightGBM detector, 10 s hold,
quarantine, DAG, t-of-n certificate), the DAG being built and finalised, and the RL agent changing the finalisation
threshold (FT) every 10 s.

It reads the gateway's own output (`results/run-*/events.jsonl`, written by `gateway_service.py` since 3 Dec), so
what you see is what the gateway did. Nothing in the protocol reads that file.

## Start it

From the iteration folder (any terminal; standard library only):

```
python console/serve.py
```

It opens http://localhost:8080. Use Chrome or Edge, full screen (F11) for the panel.

## Show a live run

1. Start the console as above and leave it open.
2. In the OMNeT++ shell, start veins_launchd and a live run as usual:
   ```
   python run_experiments.py --seed-start 91 --seeds 1 --configs CF5-Mixed --detector --rl --python "C:/Users/<you>/AppData/Local/Programs/Python/Python311/python.exe"
   ```
3. The console notices the new run within a few seconds, switches to it (marked LIVE) and follows it as the gateway
   writes. Scrub the timeline to look back; "Go live" returns to the newest event.

Run live demos on an unloaded laptop: the gateway's processing time is part of simulated time.

## Without the gateway (backup for the demo)

The console ships three saved runs of the same recorded live run (Vienna, CF5-Mixed seed 91, 3 Dec) replayed through
the real gateway: base paper, detector with fixed FT 10, and the full system. They play with no network and no
OMNeT++. The "Compare systems" view plays all three side by side.

Add another saved run:

```
python console/tools/add_run.py results/run-<stamp> --id myrun --label "My run" --group "Vienna" --omnet results/omnet-run-<stamp> --map vienna
```

## What is on screen

Six tabs (keys 1–6), one transport bar for time along the bottom (play, speed, scrub; Space, ←/→, Home):

| Tab | Shows |
|---|---|
| Overview | Key figures with sparklines; every reading flowing through radio → PQ checks → detector → 10 s hold → DAG → final, or into quarantine; live activity feed |
| Network map | Vienna with the 3 roadside units, cars at their reported positions with trails, readings travelling to their gateway, flagged cars; vehicle list and per-car detail |
| Detector | Every reading's LightGBM score against the alarm level; flagged cars; the 6 readings behind each flag |
| DAG ledger | The DAG per gateway with parent links, approvals against FT, finality; latest transactions; time-to-finality histogram; the three copies |
| RL agent | FT dial, the two inputs the agent reads, its 12-cell table with the current cell lit, FT over the run, every decision |
| Compare systems | The same traffic through base paper / detector + fixed FT / full system, played together |

"Ground truth" (sidebar) marks the real attackers and their attack type. The gateway never sees it; it is for
evaluation only. "Lies made permanent" and red DAG nodes are measured against the same ground truth.

## Files

- `serve.py`: local server (static files + `/api/runs`, `/api/events`, read-only)
- `app/`: the console (`index.html`, `style.css`, `app.js`, `maps/`, `runs/`)
- `tools/build_map.py`: map file from a SUMO net, building polygons and a detector site file
- `tools/add_run.py`: save a gateway run for offline playback
