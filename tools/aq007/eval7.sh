#!/bin/bash
# usage: eval7.sh LABEL ARTIFACT_DIR TASKFILE... ; artifact files <task>_<arm>_r<rep>.html ; env CROSSFLAG=--cross ; run on the AI device
set -e; L=$1; A=$2; shift 2; [[ "$L" =~ ^[A-Za-z0-9_]+$ ]] || { echo "bad LABEL: $L" >&2; exit 2; }; R=/home/aipc/aq007run; NODE=/home/aipc/.nvm/versions/node/v22.22.1/bin/node; H=${H7:-/home/aipc/aq007run/h7}
rm -rf $R/pages_$L $R/out_$L; mkdir -p $R/pages_$L $R/out_$L; cp $A/*.html $R/pages_$L/
python3 - $R $L "$@" <<'PY'
import json,glob,os,sys
R,L=sys.argv[1:3]; m={}
for f in glob.glob(f'{R}/pages_{L}/*.html'):
    i=os.path.basename(f)[:-5]; m[i]=i.split('_')[0]
json.dump(m,open(f'{R}/pages_{L}/map.json','w'))
json.dump({"artifacts":[{"id":os.path.basename(f)[:-5],"path":f} for f in sorted(glob.glob(f'{R}/pages_{L}/*.html'))]},open(f'{R}/out_{L}/manifest.json','w'))
ts=[]
for f in sys.argv[3:]: ts+=json.load(open(f))["tasks"]
json.dump({"tasks":ts},open(f"{R}/out_{L}/tasks_used.json","w"))
PY
cd /home/aipc/aq005run/probe
timeout 1500 $NODE probe.js --manifest $R/out_$L/manifest.json --out $R/out_$L --shots >/dev/null && timeout 600 $NODE probe_extra.js --manifest $R/out_$L/manifest.json --out $R/out_$L
cp $H/tools/aq007/behavior7.js ./behavior7.js
timeout 1800 $NODE behavior7.js --manifest $R/out_$L/manifest.json --tasks $R/out_$L/tasks_used.json --map $R/pages_$L/map.json --out $R/out_$L/behavior.json $CROSSFLAG
cd $R; python3 $H/tools/aq007/score7.py --probe out_$L/probe.json --extra out_$L/extra.json --behavior out_$L/behavior.json --tasks $R/out_$L/tasks_used.json --map pages_$L/map.json --out out_$L/scores.json
