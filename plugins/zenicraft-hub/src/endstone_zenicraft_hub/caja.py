"""Caja 3D alineada a los ejes (AABB: axis-aligned bounding box).

Es la pieza básica de toda la protección: "¿este punto está dentro de la caja?".
Es la misma cuenta que usan los videojuegos para las colisiones.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Caja:
    x0: float
    y0: float
    z0: float
    x1: float
    y1: float
    z1: float

    @classmethod
    def desde(cls, minimo, maximo):
        return cls(*minimo, *maximo)

    def contiene(self, x: float, y: float, z: float) -> bool:
        # Un punto está dentro si está entre min y max en LOS TRES ejes
        return self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1 and self.z0 <= z <= self.z1

    def contiene_xz(self, x: float, z: float) -> bool:
        """Igual pero ignorando la altura (¿estoy encima/debajo de la caja?)."""
        return self.x0 <= x <= self.x1 and self.z0 <= z <= self.z1

    def expandida(self, n: float) -> "Caja":
        return Caja(self.x0 - n, self.y0 - n, self.z0 - n, self.x1 + n, self.y1 + n, self.z1 + n)
