"""Ponto de entrada do Gerenciador de Testes Essencial.

Este arquivo tem UMA responsabilidade: subir a aplicação. Nada de abas,
telas ou regras de negócio aqui — elas pertencem a ui/ e database/.

O que ele faz, na ordem:
1. grava tracebacks em erros.log (seção 7.1 do MANUAL_TECNICO);
2. cria a QApplication;
3. inicializa o banco de configuração (data/gerenciador_config.db);
4. aplica o tema (claro / escuro / sistema);
5. abre a MainWindow de ui/main_window.py.

Uso:
    py main.py
"""
from __future__ import annotations

import logging
import sys
import traceback
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

ARQUIVO_LOG = RAIZ / "erros.log"
logger = logging.getLogger("gerenciador")


def configurar_log():
    """Grava traceback completo em erros.log e mantém resumo no console."""
    try:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            handlers=[
                logging.FileHandler(ARQUIVO_LOG, encoding="utf-8"),
                logging.StreamHandler(sys.stdout),
            ],
        )
    except OSError as e:
        print(f"[aviso] não foi possível abrir {ARQUIVO_LOG}: {e}")

    def tratar_excecao(tipo, valor, tb):
        texto = "".join(traceback.format_exception(tipo, valor, tb))
        logger.error("Falha não tratada:\n%s", texto)
        try:
            sys.__excepthook__(tipo, valor, tb)
        except Exception:
            pass

    sys.excepthook = tratar_excecao


def criar_app():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    app.setApplicationName("Gerenciador Testes Essencial")
    app.setOrganizationName("QA")
    return app


def aplicar_tema(app):
    """Aplica o tema salvo; se falhar, segue com o padrão do sistema."""
    try:
        from utils.themes import ThemeManager
        ThemeManager.aplicar(app, "sistema")
    except Exception as e:
        logger.info("Tema não aplicado (%s). Seguindo com o padrão.", e)


def inicializar_config():
    """Garante data/gerenciador_config.db antes de qualquer tela abrir."""
    try:
        from database.connection import Database
        Database.init_config_db()
    except Exception as e:
        logger.warning("init_config_db falhou: %s", e)


def main():
    configurar_log()
    app = criar_app()
    aplicar_tema(app)
    inicializar_config()

    try:
        from ui.main_window import MainWindow
    except Exception:
        logger.exception("Não foi possível importar a MainWindow")
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.critical(
            None, "Falha ao iniciar",
            "Não foi possível carregar a janela principal.\n\n"
            f"Detalhes no arquivo:\n{ARQUIVO_LOG}")
        return 1

    try:
        janela = MainWindow()
    except SystemExit:
        return 0
    except Exception:
        logger.exception("Falha ao construir a MainWindow")
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.critical(
            None, "Falha ao iniciar",
            "A janela principal não pôde ser construída.\n\n"
            f"Detalhes no arquivo:\n{ARQUIVO_LOG}")
        return 1

    janela.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
