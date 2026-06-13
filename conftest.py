# conftest.py — root-level pytest configuration
# Adds the project root to sys.path so `lambda.*` imports resolve correctly.
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))
