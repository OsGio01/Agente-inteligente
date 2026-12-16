"""Configuración compartida de las pruebas."""

import os

# Ejecuta Qt sin pantalla para que las pruebas funcionen en cualquier entorno.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
