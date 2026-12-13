"""Cuentas de Google: un token OAuth por cuenta en secretos/google/.

Permisos mínimos: gmail.modify (leer, etiquetar, archivar, borradores) y calendar.events.
Ningún módulo del asistente usa el envío de correo.

CLI:
  python -m asistente.google.cuentas autorizar --cuenta seria
  python -m asistente.google.cuentas estado
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from asistente.estado import RAIZ

CUENTAS = ("seria", "personal")
SCOPES = ["https://www.googleapis.com/auth/gmail.modify",
          "https://www.googleapis.com/auth/calendar.events"]
_APIS = {"gmail": "v1", "calendar": "v3"}


class CuentaNoAutorizada(Exception):
    pass


def secretos_dir() -> Path:
    return Path(os.environ.get("ASISTENTE_SECRETOS") or RAIZ / "secretos" / "google")


def ruta_token(cuenta: str) -> Path:
    return secretos_dir() / f"token_{validar_cuenta(cuenta)}.json"


def validar_cuenta(cuenta: str) -> str:
    if cuenta not in CUENTAS:
        raise ValueError(f"cuenta desconocida '{cuenta}'; válidas: {', '.join(CUENTAS)}")
    return cuenta


def cargar_correo_cfg() -> dict:
    return json.loads((RAIZ / "config" / "correo.json").read_text(encoding="utf-8"))


def _credenciales(cuenta: str):
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    ruta = ruta_token(cuenta)
    aviso = (f"la cuenta '{cuenta}' no está autorizada; ejecuta "
             f"`python -m asistente.google.cuentas autorizar --cuenta {cuenta}`")
    if not ruta.exists():
        raise CuentaNoAutorizada(aviso)
    try:
        creds = Credentials.from_authorized_user_file(str(ruta), SCOPES)
        if not creds.valid:
            if not creds.refresh_token:
                raise CuentaNoAutorizada(aviso)
            creds.refresh(Request())
            guardar_token(ruta, creds.to_json())
    except (RefreshError, ValueError) as e:
        raise CuentaNoAutorizada(f"{aviso} (token caducado o revocado: {type(e).__name__})") from e
    return creds


def servicio(cuenta: str, api: str):
    if api not in _APIS:
        raise ValueError(f"api desconocida '{api}'; válidas: {', '.join(_APIS)}")
    validar_cuenta(cuenta)
    from googleapiclient.discovery import build
    return build(api, _APIS[api], credentials=_credenciales(cuenta), cache_discovery=False)


def guardar_token(ruta: Path, contenido: str) -> None:
    """Escribe el token con permisos 600 en una carpeta 700; el reemplazo es atómico."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(ruta.parent, 0o700)
    tmp = ruta.with_name(f"{ruta.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(contenido)
    os.replace(tmp, ruta)


def _correo_de(creds) -> str:
    from googleapiclient.discovery import build
    return build("gmail", "v1", credentials=creds, cache_discovery=False) \
        .users().getProfile(userId="me").execute()["emailAddress"]


def _enmascarar(correo: str) -> str:
    usuario, _, dominio = correo.partition("@")
    return f"{usuario[:2]}***@{dominio}"


def autorizar(cuenta: str) -> str:
    from google_auth_oauthlib.flow import InstalledAppFlow

    validar_cuenta(cuenta)
    secreto = secretos_dir() / "client_secret.json"
    if not secreto.exists():
        raise FileNotFoundError(f"falta {secreto}")
    flow = InstalledAppFlow.from_client_secrets_file(str(secreto), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent select_account",
                                  authorization_prompt_message=f"Inicia sesión con la cuenta '{cuenta}': {{url}}",
                                  success_message="Autorizado. Puedes cerrar esta pestaña.")
    correo = _correo_de(creds)
    for otra in CUENTAS:
        if otra != cuenta and ruta_token(otra).exists():
            try:
                if _correo_de(_credenciales(otra)) == correo:
                    raise ValueError(f"esa cuenta ya está autorizada como '{otra}'; usa la otra cuenta")
            except CuentaNoAutorizada:
                pass
    guardar_token(ruta_token(cuenta), creds.to_json())
    return _enmascarar(correo)


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="asistente.google.cuentas", allow_abbrev=False)
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("autorizar", allow_abbrev=False)
    a.add_argument("--cuenta", required=True, choices=CUENTAS)
    sub.add_parser("estado", allow_abbrev=False)
    args = p.parse_args(argv)
    if args.cmd == "autorizar":
        try:
            print(f"AUTORIZADA {args.cuenta}: {autorizar(args.cuenta)}")
            return 0
        except (ValueError, OSError) as e:
            print(f"ERROR: {e}")
            return 21
    codigo = 0
    for c in CUENTAS:
        try:
            _credenciales(c)
            print(f"{c}: AUTORIZADA")
        except CuentaNoAutorizada as e:
            print(f"{c}: NO_AUTORIZADA ({e})")
            codigo = 21
    return codigo


if __name__ == "__main__":
    sys.exit(main())
