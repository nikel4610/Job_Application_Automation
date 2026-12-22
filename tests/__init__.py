"""Offline tests. Keep historical python -m tests.<experiment> commands working."""
from pathlib import Path

__path__.append(str(Path(__file__).resolve().parents[1] / "experiments"))
