# Factory Performance Dashboard serving

Static, read-only dashboard generated from FIES by `outer_loop.intelligence.factory_performance`.

- Served by the existing private portal (`deploy/human_portal/portal.py`) at `/performance/` behind its Basic Auth. The portal stays on loopback; humans reach it with an SSH local forward: `ssh -L 8098:127.0.0.1:8098 aipc@<device-lan-ip>`, then open `http://localhost:8098/performance/`. Also `/performance/kpi.json` and `/performance/manifest.json`.
- Refresh: user timer `ai-factory-performance-refresh.timer` (every 15 min) runs `refresh.sh`: read-only FIES snapshot, generation inside bubblewrap (only the `outer_loop` package and the snapshot are visible, no network), leak scan, atomic swap of `outer-loop-home/performance-dashboard/current`. A failed run leaves the previous release in place. Last 5 releases are kept.
- Manual refresh: `systemctl --user start ai-factory-performance-refresh.service`.
- Rollback: `ln -sfn releases/<older> current` in `outer-loop-home/performance-dashboard`; to remove the route, restore the previous `/opt/aipc/human-portal/portal.py` (saved as `portal.py.pre-perf`) and `systemctl --user restart ai-factory-portal`.
- Limits: the page shows only recorded FIES facts. Cost, tokens and per-run human intervention are not recorded and show as Unavailable.
