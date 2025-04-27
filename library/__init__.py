import os
import shutil
from importlib import import_module, reload
from pathlib import Path


def load_patches():
    """
    Loads all Python patches from the 'library/patch' directory and clears Python cache files.
    """
    patch_directory = Path("library/patch")
    if not patch_directory.exists():
        print("No patches found in 'library/patch'.")
        return

    patches_loaded = 0
    for patch in patch_directory.glob("**/*.py"):
        print(f"Loading patch: {patch.stem}")
        reload(import_module(f"library.patch.{patch.stem}"))
        patches_loaded += 1

    if patches_loaded:
        print(f"All vital patches loaded! ({patches_loaded} patch(es))")
    else:
        print("No patches were loaded.")

    # Clear Python cache files (__pycache__) in the current working directory
    cleared_cache_files = 0
    for root, dirs, _ in os.walk("."):
        if '__pycache__' in dirs:
            full_path = os.path.join(root, '__pycache__')
            shutil.rmtree(full_path)
            cleared_cache_files += 1

    if cleared_cache_files:
        print(f"Cleared {cleared_cache_files} cache directory(ies).")
    else:
        print("No cache directories found to clear.")