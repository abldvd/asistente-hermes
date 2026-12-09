"""Integra la admisión del tema en el adaptador fijado por HERMES_COMMIT."""

from pathlib import Path
import sys


def integrar(ruta: Path) -> None:
    anterior = '        table = getattr(app, "handlers", None)\n        prior = {id(h)'
    nuevo = (
        "        import sys\n"
        "        if \"/opt/asistente\" not in sys.path:\n"
        "            sys.path.insert(0, \"/opt/asistente\")\n"
        "        from asistente.tema_openrouter_gateway import registrar\n"
        "        registrar(app)\n"
        + anterior
    )
    fuente = ruta.read_text()
    if fuente.count(anterior) != 1 or nuevo in fuente:
        raise RuntimeError("Revisar el registro de handlers del adaptador Telegram.")
    ruta.write_text(fuente.replace(anterior, nuevo))


if __name__ == "__main__":
    integrar(Path(sys.argv[1]))
