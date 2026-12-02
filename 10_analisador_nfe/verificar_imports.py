"""Valida os imports de todos os módulos antes de abrir a interface.

Uso:
    python verificar_imports.py

Retorna código 0 se tudo importar; 1 se houver falha.
Não abre janela, não toca no banco, não lê XML.
"""
from __future__ import annotations

import importlib
import platform
import sys
import traceback

MODULOS = [
    "core.config",
    "core.parser",
    "core.repository",
    "core.analyzer",
    "core.produtos",
    "core.charts",
    "core.reports",
    "core.ui_comum",
    "core.aba_produtos",
    "app",
]

DEPENDENCIAS = ["PySide6", "pandas", "matplotlib", "openpyxl", "reportlab"]


def main() -> int:
    print(f"Python {platform.python_version()} | {platform.platform()}")
    print(f"Executável: {sys.executable}")
    print("-" * 64)

    falhas: list[tuple[str, str]] = []

    for nome in MODULOS:
        try:
            importlib.import_module(nome)
            print(f"OK     {nome}")
        except Exception as exc:  # noqa: BLE001
            falhas.append((nome, f"{type(exc).__name__}: {exc}"))
            print(f"FALHA  {nome} -> {type(exc).__name__}: {exc}")

    print("-" * 64)

    for nome in DEPENDENCIAS:
        try:
            modulo = importlib.import_module(nome)
            versao = getattr(modulo, "__version__", "?")
            print(f"OK     {nome} {versao}")
        except Exception as exc:  # noqa: BLE001
            falhas.append((nome, str(exc)))
            print(f"FALHA  {nome} -> {type(exc).__name__}: {exc}")

    print("-" * 64)
    if not falhas:
        print("Todos os módulos importaram corretamente.")
        return 0

    print(f"{len(falhas)} falha(s) encontrada(s):")
    for nome, detalhe in falhas:
        print(f"  - {nome}: {detalhe}")

    print()
    print("Detalhe completo do último erro:")
    traceback.print_exc()
    return 1


if __name__ == "__main__":
    sys.exit(main())
