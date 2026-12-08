"""Punto de entrada del ejecutable: doble clic = abre el visor en el navegador."""
import multiprocessing
import sys

from rpyview.cli import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main(sys.argv[1:]))
