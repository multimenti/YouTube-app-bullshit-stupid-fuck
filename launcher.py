"""PyInstaller entry script (a package's __main__ cannot be used directly)."""

import sys

from ytpl.gui import main

if __name__ == "__main__":
    sys.exit(main())
