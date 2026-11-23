"""Una llamada aislada a Ollama: prompt en archivo -> respuesta en archivo.

Cada ejecución empieza con el contexto limpio (hace de "subagente" local).
Uso:
  llamar.py --modelo M --prompt P.txt --salida S.md [--sistema SYS.txt] [--num-ctx 32768] [--temperatura 0.8]
  llamar.py --modelo M --descargar        (libera la GPU: keep_alive 0)
Salida JSON. Códigos: 0 ok, 20 juego abierto, 21 error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

OLLAMA = "http://127.0.0.1:11434/api"
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def _post(ruta: str, cuerpo: dict, timeout: int) -> dict:
    req = urllib.request.Request(f"{OLLAMA}/{ruta}", data=json.dumps(cuerpo).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _hay_juego() -> bool:
    """Usa la detección del asistente si se ejecuta desde E:\\asistente-hermes; si no, no bloquea."""
    try:
        from asistente.juego import hay_juego, procesos_activos, gpu_para_juego
        from asistente.estado import cargar_config
        cfg = cargar_config()
        return hay_juego(procesos_activos(), cfg["juegos"], gpu_para_juego(), cfg["umbral_gpu"])
    except Exception:
        return False


def _salir(datos: dict, codigo: int) -> int:
    print(json.dumps(datos, ensure_ascii=False))
    return codigo


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--modelo", required=True)
    ap.add_argument("--prompt")
    ap.add_argument("--sistema")
    ap.add_argument("--salida")
    ap.add_argument("--num-ctx", type=int, default=32768)
    ap.add_argument("--temperatura", type=float, default=0.8)
    ap.add_argument("--descargar", action="store_true")
    a = ap.parse_args()
    try:
        if a.descargar:
            _post("generate", {"model": a.modelo, "keep_alive": 0}, 60)
            return _salir({"ok": True, "descargado": a.modelo}, 0)
        if not (a.prompt and a.salida):
            return _salir({"ok": False, "error": "faltan --prompt y --salida"}, 21)
        if _hay_juego():
            return _salir({"ok": False, "error": "hay un juego abierto; no cargo el modelo en la GPU"}, 20)
        mensajes = []
        if a.sistema:
            mensajes.append({"role": "system", "content": Path(a.sistema).read_text(encoding="utf-8")})
        mensajes.append({"role": "user", "content": Path(a.prompt).read_text(encoding="utf-8")})
        r = _post("chat", {"model": a.modelo, "messages": mensajes, "stream": False, "think": False,
                           "options": {"num_ctx": a.num_ctx, "temperature": a.temperatura}}, 3600)
        texto = _THINK.sub("", r["message"]["content"]).strip()
        if not texto:
            return _salir({"ok": False, "error": "el modelo devolvió una respuesta vacía"}, 21)
        destino = Path(a.salida)
        destino.parent.mkdir(parents=True, exist_ok=True)
        tmp = destino.with_name(destino.name + ".tmp")
        tmp.write_text(texto + "\n", encoding="utf-8")
        os.replace(tmp, destino)
        return _salir({"ok": True, "salida": str(destino), "palabras": len(texto.split())}, 0)
    except urllib.error.URLError as e:
        return _salir({"ok": False, "error": f"Ollama no responde ({e.reason})"}, 21)
    except (OSError, ValueError, KeyError) as e:
        return _salir({"ok": False, "error": f"{type(e).__name__}: {e}"}, 21)


if __name__ == "__main__":
    sys.exit(main())
