#!/bin/bash
# usage: run.sh WORKTREE(ro as /w) ; scratch = /home/aipc/aq006b/scratch
S=/home/aipc/aq006b; WT=${1:?}
for ph in r1 r2 r3; do /home/aipc/aq005run/h/tools/aq005/run_qg.sh $WT $S/scratch $S/code/$ph.py > $S/$ph.log 2>&1; done
echo done > $S/DONE
