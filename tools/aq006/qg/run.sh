#!/bin/bash
S=/home/aipc/aq006run/qg6
for ph in p1 p2 p3; do
  /home/aipc/aq005run/h/tools/aq005/run_qg.sh /opt/aipc/meta-outer-loop-system /home/aipc/aq006run/qg6/scratch $S/$ph.py > $S/$ph.log 2>&1
done
echo done > $S/DONE
