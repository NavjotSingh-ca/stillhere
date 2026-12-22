"""The program that goes into the download.

Started by double-clicking, it opens the window. Given arguments, it behaves
like the command, which is how the build is tested.
"""

import os
import sys

from stillhere.cli import main
from stillhere.window import open_window

if __name__ == "__main__":
    if len(sys.argv) > 1:
        # A windowed program has no console to print to on Windows.
        for name in ("stdout", "stderr"):
            if getattr(sys, name) is None:
                setattr(sys, name, open(os.devnull, "w"))
        sys.exit(main())
    open_window()
