#!/usr/bin/env bash
set -euo pipefail
LAB=${LAB:-/home/aipc/business-sim-lab}
VENDING_COMMIT=f9a1d7efde193de2242ed5afb1f3a326e362c75d
MARKET_COMMIT=9a651c7632685e4aeb2956dfe315df0cec6e8a92
mkdir -p "$LAB"/{vendors,environments/{vending,mesa,simpy,marketplace},evidence,results,logs}
clone_pin(){ local url=$1 dir=$2 sha=$3; if [ ! -d "$dir/.git" ]; then git clone --filter=blob:none "$url" "$dir"; fi; git -C "$dir" fetch --depth 1 origin "$sha"; git -C "$dir" checkout --detach "$sha"; test "$(git -C "$dir" rev-parse HEAD)" = "$sha"; }
clone_pin https://github.com/ProsusAI/vending-bench.git "$LAB/vendors/vending-bench" "$VENDING_COMMIT"
clone_pin https://github.com/microsoft/multi-agent-marketplace.git "$LAB/vendors/magentic-marketplace" "$MARKET_COMMIT"
uv venv --clear --python python3.12 "$LAB/environments/vending/.venv"
uv venv --clear --python python3.12 "$LAB/environments/mesa/.venv"
uv pip install --python "$LAB/environments/mesa/.venv/bin/python" mesa==3.3.0
uv venv --clear --python python3.12 "$LAB/environments/simpy/.venv"
uv pip install --python "$LAB/environments/simpy/.venv/bin/python" simpy==4.1.1
uv venv --clear --python python3.12 "$LAB/environments/marketplace/.venv"
uv pip install --python "$LAB/environments/marketplace/.venv/bin/python" -e "$LAB/vendors/magentic-marketplace/packages/magentic-marketplace" pytest==8.4.2 pytest-asyncio==1.2.0 pytest-dotenv==0.5.2
"$LAB/scripts/resource-check.sh"
