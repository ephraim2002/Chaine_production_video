#!/usr/bin/env python3
"""Atelier BD animée : l'interface graphique de bd_animee.py.

  python interface.py                 ouvre l'atelier dans le navigateur
  python interface.py --port 9000     sur un autre port
  python interface.py --sans-navigateur
"""
import argparse, os, signal, sys, threading, urllib.request, webbrowser
from pathlib import Path

os.chdir(Path(__file__).resolve().parent)

try:
    from atelier import production, serveur
except ModuleNotFoundError as e:
    sys.exit(f"Il manque « {e.name} ». Activez l'environnement, puis installez : source .venv/bin/activate && pip install -r requirements.txt")


def main():
    a = argparse.ArgumentParser(description="Atelier BD animée")
    a.add_argument("--port", type=int, default=8420)
    a.add_argument("--sans-navigateur", action="store_true")
    o = a.parse_args()
    adresse = f"http://127.0.0.1:{o.port}"
    try:
        s = serveur.ouvrir(o.port)
    except OSError:
        try:                            # déjà ouvert : on montre la fenêtre au lieu d'échouer
            with urllib.request.urlopen(f"{adresse}/api/etat", timeout=3) as r:
                deja = r.headers.get("Server", "").startswith("Atelier")
        except OSError:
            deja = False
        if not deja:
            sys.exit(f"Le port {o.port} est déjà pris. Essayez : python interface.py --port {o.port + 1}")
        print(f"L'atelier est déjà ouvert : {adresse}")
        if not o.sans_navigateur:
            webbrowser.open(adresse)
        return
    print(f"Atelier ouvert : {adresse}\nLaissez ce terminal ouvert. Ctrl+C pour fermer.", flush=True)
    if not o.sans_navigateur:
        threading.Timer(0.5, webbrowser.open, [adresse]).start()
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=s.shutdown).start())
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        print("\nFermeture de l'atelier.")
    finally:
        production.tout_arreter()


if __name__ == "__main__":
    main()
