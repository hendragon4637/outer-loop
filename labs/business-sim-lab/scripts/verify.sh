#!/usr/bin/env bash
set -euo pipefail
LAB=${LAB:-/home/aipc/business-sim-lab}
"$LAB/scripts/resource-check.sh"
test "$(git -C "$LAB/vendors/vending-bench" rev-parse HEAD)" = f9a1d7efde193de2242ed5afb1f3a326e362c75d
test "$(git -C "$LAB/vendors/magentic-marketplace" rev-parse HEAD)" = 9a651c7632685e4aeb2956dfe315df0cec6e8a92
for f in vending-run1 mesa-run1 simpy-run1 marketplace-run1; do test -s "$LAB/results/$f.json"; done
python3 - "$LAB" <<'PY'
import json, pathlib, sys
lab=pathlib.Path(sys.argv[1]).resolve(); protected=[pathlib.Path('/home/aipc/aq007run'),pathlib.Path('/home/aipc/aq007seal'),pathlib.Path('/opt/aipc/meta-outer-loop-system')]
for p in lab.rglob('*'):
    if p.is_symlink():
        target=p.resolve()
        assert not any(target==q or q in target.parents for q in protected), (p,target)
for f in ['vending-run1','mesa-run1','simpy-run1','marketplace-run1']:
    d=json.loads((lab/'results'/f'{f}.json').read_text()); required={'schema_version','simulator','scenario_id','seed','start_state','end_state','simulated_revenue','simulated_costs','simulated_profit_loss','resource_utilization','status','execution_time_seconds','limitations'}; assert required <= d.keys(), (f,required-d.keys()); assert d['status']=='success'
print('result_schema=ok protected_symlinks=none')
PY
if ps -eo args | grep -E '[o]pencode|[p]romptfoo|[o]llama|[v]llm|[l]lama-server' >/dev/null; then echo 'FAIL: prohibited process detected'; exit 1; fi
if systemctl --user --no-pager --plain --state=running --type=scope 2>/dev/null | grep -q 'business-sim'; then echo 'FAIL: lab scope remains running'; exit 1; fi
echo 'verification=PASS'
