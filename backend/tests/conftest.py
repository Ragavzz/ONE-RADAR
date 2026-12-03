"""Test configuration and shared fixtures for One Radar backend."""

import os
import sys
from pathlib import Path

# Ensure backend root is always on sys.path
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Default environment for tests if not provided
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost/test")

