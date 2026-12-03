"""Los minijuegos. Cada uno hereda de base.Juego (ver base.py)."""

from .guerra import Guerra
from .parkour import Parkour
from .sumo import Sumo
from .tntrun import TntRun

__all__ = ["Guerra", "Parkour", "Sumo", "TntRun"]
