#!/usr/bin/env python3
"""Punto de arranque del panel NCam.

Sirve la API y la interfaz en UN SOLO puerto (por defecto 8080).

    python run.py                 # usa panel.json
    python run.py -p 9000         # otro puerto
    python run.py -c otro.json    # otra configuración
"""
from __future__ import annotations

import argparse

import uvicorn

from app.config import load_config
from app.main import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Panel web moderno multi-CAID para NCam")
    parser.add_argument("-c", "--config", help="ruta al archivo de configuración (panel.json)")
    parser.add_argument("-p", "--port", type=int, help="puerto del panel (un solo puerto para API + UI)")
    parser.add_argument("--host", default="0.0.0.0", help="dirección de escucha (por defecto 0.0.0.0)")
    args = parser.parse_args()

    cfg = load_config(args.config)
    if args.port:
        cfg.port = args.port

    uvicorn.run(create_app(cfg), host=args.host, port=cfg.port, log_level="info")


if __name__ == "__main__":
    main()
