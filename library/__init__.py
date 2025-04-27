from importlib import import_module, reload
from pathlib import Path

import shutil
import os

def load_patches():
    for patch in Path("library/patch").glob("**/*.py"):
        print(f"Loading patch: {patch.stem}")
        reload(import_module(f"library.patch.{patch.stem}"))

    print("All vital's patches loaded!")

    for root, dirs, files in os.walk("."):
        for dir_name in dirs:
            if dir_name == '__pycache__':
                full_path = os.path.join(root, dir_name)
                shutil.rmtree(full_path)

    print("Cleared Cache Files")