from importlib import import_module, reload
from pathlib import Path

def load_patches():
    for patch in Path("library/patch").glob("**/*.py"):
        print(f"Loading patch: {patch.stem}")
        reload(import_module(f"library.patch.{patch.stem}"))

    print("All vital's patches loaded!")