#!/usr/bin/env python3
import multiprocessing
import os
import sys

if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from cp2pdf.main import run_app

if __name__ == "__main__":
    multiprocessing.freeze_support()
    try:
        sys.exit(run_app())
    except KeyboardInterrupt:
        print("\nOperation cancelled by user.")
        sys.exit(0)
