"""Ayudante de VoiceStudio para la skill guiones-voicestudio (API local, sin clave en loopback).

Subcomandos (salida JSON; códigos 0 ok, 20 denegado, 21 error):
  motores                                   motor activo y motores disponibles con sus etiquetas
  importar --libro RUTA --carpeta DIR       divide el libro en DIR/capitulos/NN.txt + DIR/indice.json
  validar  --guion F --motor ID [--voces "Narrador,Ana"]   quita etiquetas que el motor leería en voz alta
  plan     --guion F                        cómo entiende VoiceStudio el guion (capítulos, voces)
  perfiles                                  nombres de las voces guardadas
  renderizar --guion F --motor ID [--opciones JSON]   genera el audiolibro (largo: lanzar en segundo plano)
  trabajos | reanudar --id JOB              renders interrumpidos
  unir     --carpeta DIR --salida F         junta DIR/NN.md en orden en un solo guion
  comparar --original F --marcado F         ¿el texto marcado dice las mismas palabras que el original?
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BASE = "http://127.0.0.1:3900"
ESTATICOS = {
    "omnivoice": {"emocion": "none", "reacciones": ["[laughter]", "[sigh]"]},
    "indextts2": {"emocion": "graded", "reacciones": []},
}
UTILES = {"[laughter]", "[sigh]", "[breath]"}
COMUNES = {"[slow]", "[/slow]", "[fast]", "[/fast]", "[emphasis]", "[/emphasis]", "[spell]", "[/spell]"}
_ETIQUETA = re.compile(r"\[\[[^\]]+\]\]|\[[^\[\]]*\]")
_PAUSA = re.compile(r"^\[\s*pause(\s+\d+(\.\d+)?\s*(ms|s)?)?\s*\]$", re.IGNORECASE)
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


class Error(Exception):
    def __init__(self, mensaje: str, codigo: int = 21):
        super().__init__(mensaje)
        self.codigo = codigo


def _pedir(metodo: str, ruta: str, cuerpo: bytes | None = None, tipo: str = "application/json",
           timeout: int | None = 60):
    req = urllib.request.Request(BASE + ruta, data=cuerpo, method=metodo,
                                 headers={"Content-Type": tipo} if cuerpo is not None else {})
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise Error(f"VoiceStudio respondió {e.code}: {e.read()[:300].decode('utf-8', 'replace')}")
    except urllib.error.URLError:
        raise Error("VoiceStudio no responde: ábrelo y vuelve a intentarlo")


def _json(metodo: str, ruta: str, datos: dict | None = None) -> dict:
    cuerpo = json.dumps(datos).encode() if datos is not None else None
    with _pedir(metodo, ruta, cuerpo) as r:
        return json.load(r)


def motores() -> dict:
    d = _json("GET", "/engines/tts")
    lista = [{"id": b["id"], "emocion": b["expression_caps"]["emotion"],
              "reacciones": b["expression_caps"]["tags"]}
             for b in d["backends"] if b.get("available")]
    return {"activo": d.get("active"), "motores": lista}


def _motor(id_: str) -> dict:
    try:
        for m in motores()["motores"]:
            if m["id"] == id_:
                return m
    except Error:
        pass
    if id_ in ESTATICOS:
        return {"id": id_, **ESTATICOS[id_]}
    raise Error(f"motor desconocido: {id_}")


def _dividir(script: str) -> list[tuple[str, str]]:
    caps, titulo, lineas = [], None, []
    for linea in script.splitlines():
        if re.match(r"^[ \t]*#[ \t]+\S", linea):
            if titulo is not None or "".join(lineas).strip():
                caps.append((titulo or "Prólogo", "\n".join(lineas).strip()))
            titulo, lineas = linea.lstrip()[1:].strip(), []
        else:
            lineas.append(linea)
    if titulo is not None or "".join(lineas).strip():
        caps.append((titulo or "Prólogo", "\n".join(lineas).strip()))
    return [c for c in caps if c[1]]


def _capitulos_txt(texto: str) -> str:
    return re.sub(r"(?im)^[ \t]*((chapter|cap[ií]tulo)\s+[\w.]+.*)$", r"# \1", texto)


def importar(libro: Path, carpeta: Path) -> dict:
    datos = libro.read_bytes()
    try:
        limite = uuid.uuid4().hex
        cuerpo = (f"--{limite}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{libro.name}\"\r\n"
                  "Content-Type: application/octet-stream\r\n\r\n").encode() + datos + f"\r\n--{limite}--\r\n".encode()
        with _pedir("POST", "/audiobook/import", cuerpo, f"multipart/form-data; boundary={limite}", 300) as r:
            script = json.load(r)["text"]
    except Error:
        if libro.suffix.lower() not in {".txt", ".md"}:
            raise
        script = _capitulos_txt(datos.decode("utf-8", "replace"))
    caps = _dividir(script)
    if not caps:
        raise Error("no he encontrado texto en el libro")
    indice = []
    (carpeta / "capitulos").mkdir(parents=True, exist_ok=True)
    for n, (titulo, texto) in enumerate(caps, 1):
        (carpeta / "capitulos" / f"{n:02d}.txt").write_text(texto + "\n", encoding="utf-8")
        indice.append({"n": n, "titulo": titulo, "palabras": len(texto.split())})
    (carpeta / "indice.json").write_text(json.dumps(indice, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"capitulos": len(indice), "palabras": sum(c["palabras"] for c in indice), "indice": indice}


def validar(guion: Path, motor_id: str, voces: set[str]) -> dict:
    m = _motor(motor_id)
    reacciones = set(m["reacciones"])
    texto = _THINK.sub("", guion.read_text(encoding="utf-8")).strip()
    avisos: list[str] = []

    def decidir(mt: re.Match) -> str:
        e = mt.group(0)
        bajo = e.lower()
        if e.startswith("[[") or bajo in COMUNES or _PAUSA.match(e) or e in reacciones:
            return e
        if bajo.startswith("[voice:"):
            nombre = e[7:-1].strip()
            if voces and nombre and nombre not in voces:
                avisos.append(f"voz fuera del reparto: {nombre}")
            return e
        if bajo.startswith("[emotion:"):
            if m["emocion"] == "none":
                avisos.append(f"quitado {e} (el motor {motor_id} no usa emociones)")
                return ""
            return "[emotion:" + e[9:-1].strip()[:200] + "]"
        avisos.append(f"quitada etiqueta desconocida {e}")
        return ""

    texto = _ETIQUETA.sub(decidir, texto)
    texto = re.sub(r"[ \t]{2,}", " ", texto)
    lineas, vistos = [], 0
    for linea in texto.splitlines():
        if re.match(r"^[ \t]*#[ \t]+\S", linea):
            vistos += 1
        lineas.append(linea)
    if not texto.lstrip().startswith("# "):
        avisos.append("el guion no empieza por '# Título'")
    guion.write_text("\n".join(lineas).rstrip() + "\n", encoding="utf-8")
    return {"guion": str(guion), "capitulos": vistos, "avisos": avisos}


def plan(guion: Path) -> dict:
    d = _json("POST", "/audiobook/plan", {"text": guion.read_text(encoding="utf-8")})
    voces = sorted({s.get("voice_id") or "(defecto)" for c in d["chapters"] for s in c["spans"]})
    return {"capitulos": d["chapter_count"], "titulos": [c["title"] for c in d["chapters"]], "voces": voces}


def perfiles() -> dict:
    lista = _json("GET", "/profiles")
    return {p["name"]: p["id"] for p in lista}


def _eventos(r):
    for crudo in r:
        linea = crudo.decode("utf-8", "replace").strip()
        if linea.startswith("data:"):
            yield json.loads(linea[5:])


def _seguir(r) -> int:
    salida = None
    for ev in _eventos(r):
        t = ev.get("type")
        if t in {"started", "chapter", "chapter_error", "assembling", "mastering", "stopped"}:
            print(json.dumps(ev, ensure_ascii=False), flush=True)
        elif t == "error":
            raise Error(f"VoiceStudio: {ev.get('error')}")
        elif t == "done":
            salida = ev.get("output")
    print(json.dumps({"ok": True, "salida": salida}, ensure_ascii=False))
    return 0


def renderizar(guion: Path, motor_id: str, opciones: dict) -> int:
    activo = motores()["activo"]
    if activo != motor_id:
        raise Error(f"en VoiceStudio está activo '{activo}', no '{motor_id}': cámbialo en la app", 20)
    texto = guion.read_text(encoding="utf-8")
    usadas = {v.strip() for v in re.findall(r"\[voice:([^\]\[]*)\]", texto, re.IGNORECASE) if v.strip()}
    disponibles = {k.lower(): v for k, v in perfiles().items()}
    faltan = sorted(v for v in usadas if v.lower() not in disponibles)
    if faltan:
        raise Error("faltan estas voces en VoiceStudio (crea un perfil con ese nombre): " + ", ".join(faltan))
    cuerpo = {"text": texto, "voice_map": {v: disponibles[v.lower()] for v in usadas},
              "line_gap_ms": 250, "paragraph_gap_ms": 350, "trim_edges": True, "format": "m4b", **opciones}
    with _pedir("POST", "/audiobook", json.dumps(cuerpo).encode(), timeout=None) as r:
        return _seguir(r)


def unir(carpeta: Path, salida: Path) -> dict:
    partes = sorted(p for p in carpeta.glob("*.md") if re.fullmatch(r"\d+", p.stem))
    if not partes:
        raise Error(f"no hay capítulos en {carpeta}")
    salida.write_text("\n\n".join(p.read_text(encoding="utf-8").strip() for p in partes) + "\n", encoding="utf-8")
    return {"salida": str(salida), "capitulos": len(partes)}


def _palabras(texto: str) -> list[str]:
    sin = _ETIQUETA.sub(" ", _THINK.sub("", texto))
    sin = re.sub(r"(?m)^[ \t]*#[ \t]+", "", sin)
    return sin.split()


def comparar(original: Path, marcado: Path) -> dict:
    a = _palabras(original.read_text(encoding="utf-8"))
    b = _palabras(marcado.read_text(encoding="utf-8"))
    cambios = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if op != "equal":
            cambios.append({"op": op, "original": " ".join(a[i1:i2])[:200], "marcado": " ".join(b[j1:j2])[:200]})
    return {"identico": not cambios, "cambios": cambios[:30], "total_cambios": len(cambios)}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("motores"); sub.add_parser("perfiles"); sub.add_parser("trabajos")
    p = sub.add_parser("importar"); p.add_argument("--libro", required=True); p.add_argument("--carpeta", required=True)
    p = sub.add_parser("validar"); p.add_argument("--guion", required=True); p.add_argument("--motor", required=True)
    p.add_argument("--voces", default="")
    p = sub.add_parser("plan"); p.add_argument("--guion", required=True)
    p = sub.add_parser("renderizar"); p.add_argument("--guion", required=True); p.add_argument("--motor", required=True)
    p.add_argument("--opciones", default="{}")
    p = sub.add_parser("reanudar"); p.add_argument("--id", required=True)
    p = sub.add_parser("unir"); p.add_argument("--carpeta", required=True); p.add_argument("--salida", required=True)
    p = sub.add_parser("comparar"); p.add_argument("--original", required=True); p.add_argument("--marcado", required=True)
    a = ap.parse_args()
    try:
        if a.cmd == "motores":
            try:
                res = motores()
            except Error:
                res = {"activo": None, "voicestudio": False,
                       "motores": [{"id": k, **v} for k, v in ESTATICOS.items()]}
            for m in res["motores"]:
                m["para_el_prompt"] = [t for t in m["reacciones"] if t in UTILES]
        elif a.cmd == "importar":
            res = importar(Path(a.libro), Path(a.carpeta))
        elif a.cmd == "validar":
            res = validar(Path(a.guion), a.motor, {v.strip() for v in a.voces.split(",") if v.strip()})
        elif a.cmd == "plan":
            res = plan(Path(a.guion))
        elif a.cmd == "perfiles":
            res = {"voces": [{"nombre": n, "id": i} for n, i in sorted(perfiles().items())]}
        elif a.cmd == "trabajos":
            res = _json("GET", "/audiobook/jobs")
        elif a.cmd == "unir":
            res = unir(Path(a.carpeta), Path(a.salida))
        elif a.cmd == "comparar":
            res = comparar(Path(a.original), Path(a.marcado))
        elif a.cmd == "renderizar":
            return renderizar(Path(a.guion), a.motor, json.loads(a.opciones))
        else:
            with _pedir("POST", f"/audiobook/resume/{a.id}", b"", timeout=None) as r:
                return _seguir(r)
        print(json.dumps(res, ensure_ascii=False))
        return 0
    except Error as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        return e.codigo
    except (OSError, ValueError, KeyError) as e:
        print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
        return 21


if __name__ == "__main__":
    sys.exit(main())
