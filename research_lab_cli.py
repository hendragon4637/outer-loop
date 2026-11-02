"""Run from project root: python research_lab_cli.py --base ..."""
import sys, types
from pathlib import Path
root=Path(__file__).resolve().parent/'outer_loop'
for name,path in [('outer_loop',root),('outer_loop.intelligence',root/'intelligence')]:
    mod=types.ModuleType(name);mod.__path__=[str(path)];sys.modules.setdefault(name,mod)
from outer_loop.intelligence.research_lab import main
if __name__=='__main__':raise SystemExit(main())
