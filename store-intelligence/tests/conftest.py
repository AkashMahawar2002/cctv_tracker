# tests/conftest.py — shared pytest configuration
import sys
import os

# Add app directory to path for test imports
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
