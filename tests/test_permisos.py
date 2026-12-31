import os
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]


# Por qué: la imagen copia estos scripts con el modo del checkout y los ejecuta directamente, sin `bash` delante
@pytest.mark.parametrize("script", ["entrypoint.sh", "aplicar.sh"])
def test_los_scripts_que_la_imagen_ejecuta_son_ejecutables(script):
    assert os.access(RAIZ / "scripts" / script, os.X_OK)
