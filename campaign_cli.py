"""Standalone entrypoint to avoid eager importing optional factory graph dependencies."""
import sys, types
from pathlib import Path
root=Path(__file__).resolve().parent/'outer_loop'
for name, folder in [('outer_loop',root),('outer_loop.intelligence',root/'intelligence')]:
    mod=types.ModuleType(name);mod.__path__=[str(folder)];sys.modules.setdefault(name,mod)
from outer_loop.intelligence.campaigns import main
if __name__=='__main__':sys.exit(main())
