"""Janela principal com abas — login, conexão, escopo de clientes e exportação.

Ordem das abas (7) — garantida por _garantir_ordem_abas():
    0 Ciclos · 1 Casos do Ciclo · 2 Execução · 3 Melhorias
    4 Relatórios & KPIs · 5 Base de Conhecimento · 6 Chamados

Robustez:
- _on_aba() despacha por WIDGET, não por índice: reordenar abas nunca faz o
  clique cair na aba errada;
- _garantir_ordem_abas() reposiciona Base de Conhecimento antes de Chamados
  mesmo que as linhas addTab sejam coladas fora de ordem;
- recursos opcionais (conexao_wizard, perfis, preflight, backup) degradam
  sem derrubar o app.

Exportação:
- Menu Relatórios → "Exportar Chamados + KB em PDF..."
- utils/relatorio_pdf.py monta o documento, agrupado por módulo.
"""
import logging
import traceback
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QCoreApplication, Signal
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QTabWidget, QComboBox, QLabel, QDialog,
    QMessageBox, QWidget, QVBoxLayout, QPushButton, QPlainTextEdit,
    QFileDialog,
)

from .ciclos_widget import CiclosWidget
from .casos_widget import CasosWidget
from .execucao_widget import ExecucaoWidget
from .relatorios_widget import RelatoriosWidget
from .melhorias_widget import MelhoriasWidget
from .kb_widget import KbWidget
from .chamados_widget import ChamadosWidget
from .modulos_dialog import ModulosDialog
from .usuarios_dialog import UsuariosDialog
from .clientes_dialog import ClientesDialog
from .conexoes_dialog import ConexoesDialog
from .tipos_ciclo_dialog import TiposCicloDialog
from .tipos_teste_dialog import TiposTesteDialog
from .login_dialog import LoginDialog
from .usuarios_acessos_dialog import UsuariosAcessosDialog
from .selecao_conexao_dialog import SelecaoConexaoDialog

# ---- Recursos OPCIONAIS ----
try:
    from .conexao_wizard import ConexaoWizardDialog
except Exception:
    ConexaoWizardDialog = None

try:
    from utils import perfis
except Exception:
    perfis = None

from utils.themes import ThemeManager
from database.models import ClienteRepositorio
from database.acessos import UsuarioClienteRepositorio
from database.connection import Database, SESSAO_MEMORIA

logger = logging.getLogger(__name__)


class AbaIndisponivel(QWidget):
    """Substitui uma aba cuja construção falhou, mantendo a interface."""

    cicloMudou = Signal(object)

    def __init__(self, titulo, erro, parent=None):
        super().__init__(parent)
        self._titulo = titulo
        self._erro = str(erro)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        rotulo = QLabel(f"Aba '{titulo}' indisponível")
        rotulo.setStyleSheet("font-size: 15pt; font-weight: 600;")
        rotulo.setWordWrap(True)
        layout.addWidget(rotulo)

        explicacao = QLabel(
            "Não foi possível carregar esta aba. As demais continuam "
            "funcionando normalmente.<br><br>"
            "Use <b>Configurações → Diagnóstico de Conexão...</b> para ver a "
            "causa e o que fazer."
        )
        explicacao.setWordWrap(True)
        layout.addWidget(explicacao)

        detalhe = QPlainTextEdit()
        detalhe.setReadOnly(True)
        detalhe.setPlainText(self._erro)
        detalhe.setMaximumHeight(180)
        layout.addWidget(detalhe)
        layout.addStretch(1)

    def carregar(self, *args, **kwargs):
        return None

    def carregar_ciclos(self, *args, **kwargs):
        return None

    def ciclo_atual(self):
        return None

    def definir_ciclo(self, *args, **kwargs):
        return None


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Gerenciador Testes Essencial — Virada de Versão")
        self.resize(1280, 800)

        self._avisos = []
        self._relatorio_saude = None
        self._backup_info = None
        self.conexao_ok = True

        self._executar_backup_inicial()

        dlg = LoginDialog(None)
        if dlg.exec() != QDialog.Accepted or not dlg.usuario:
            raise SystemExit(0)
        self.usuario_logado = dlg.usuario

        if not self._usuario_e_admin():
            try:
                tem_clientes = bool(UsuarioClienteRepositorio.listar_clientes(
                    self.usuario_logado["id"], apenas_ativos=True))
            except Exception:
                tem_clientes = False
            if not tem_clientes:
                QMessageBox.warning(
                    self, "Sem acesso",
                    "Seu usuário não possui clientes vinculados.\n"
                    "Solicite ao administrador o vínculo em:\n"
                    "Configurações → Usuários e Acessos...")
                raise SystemExit(0)

        self.conexao_ok = self._selecionar_conexao_inicial()

        self._criar_menu()

        # ---------- ABAS ----------
        self.tabs = QTabWidget()
        self.ciclos = self._criar_aba("Ciclos", lambda: CiclosWidget())
        self.casos = self._criar_aba("Casos do Ciclo", lambda: CasosWidget())
        self.execucao = self._criar_aba("Execução", lambda: ExecucaoWidget())
        self.melhorias = self._criar_aba(
            "Melhorias", lambda: MelhoriasWidget())
        self.relatorios = self._criar_aba(
            "Relatórios & KPIs", lambda: RelatoriosWidget())
        self.base_conhecimento = self._criar_aba(
            "Base de Conhecimento",
            lambda: KbWidget(usuario_logado=self.usuario_logado))
        self.chamados = self._criar_aba(
            "Chamados",
            lambda: ChamadosWidget(usuario_logado=self.usuario_logado))

        self.tabs.addTab(self.ciclos, "Ciclos")
        self.tabs.addTab(self.casos, "Casos do Ciclo")
        self.tabs.addTab(self.execucao, "Execução")
        self.tabs.addTab(self.melhorias, "Melhorias")
        self.tabs.addTab(self.relatorios, "Relatórios & KPIs")
        self.tabs.addTab(self.base_conhecimento, "Base de Conhecimento")
        self.tabs.addTab(self.chamados, "Chamados")
        self._garantir_ordem_abas()

        self.setCentralWidget(self.tabs)
        self.setWindowState(Qt.WindowMaximized)

        self._conectar_sinal(self.ciclos.cicloMudou, self.casos.definir_ciclo,
                             "ciclos→casos")
        self._conectar_sinal(self.ciclos.cicloMudou, self.execucao.definir_ciclo,
                             "ciclos→execução")
        self.tabs.currentChanged.connect(self._on_aba)

        self.statusBar().showMessage("Pronto")

        self.lbl_usuario = QLabel("")
        self.statusBar().addPermanentWidget(self.lbl_usuario)

        self.cb_cliente = QComboBox()
        self.cb_cliente.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.cb_cliente.setMinimumContentsLength(18)
        self.cb_cliente.currentIndexChanged.connect(self._trocar_cliente)
        self.statusBar().addPermanentWidget(self.cb_cliente)

        self.lbl_conexao = QLabel("")
        self.statusBar().addPermanentWidget(self.lbl_conexao)

        self.btn_saude = QPushButton("")
        self.btn_saude.setFlat(True)
        self.btn_saude.setCursor(Qt.PointingHandCursor)
        self.btn_saude.clicked.connect(self._abrir_diagnostico_conexao)
        self.statusBar().addPermanentWidget(self.btn_saude)

        self._seguro("Nome do usuário no rodapé", self._mostrar_usuario)
        self._seguro("Cliente permitido", self._garantir_cliente_permitido)
        self._seguro("Seletor de clientes", self._preencher_seletor_clientes)
        self._seguro("Conexão ativa no rodapé", self._mostrar_conexao_ativa)

        self._avaliar_saude_conexao()
        self._atualizar_saude_visual()

        if self._backup_info is not None and self._backup_info.copiados:
            self.statusBar().showMessage(
                f"Backup automático: {len(self._backup_info.copiados)} "
                f"arquivo(s) copiado(s) para data/backups", 6000)

    # ---------- Infra de robustez ----------
    def _registrar_aviso(self, mensagem):
        texto = str(mensagem or "").strip()
        if not texto:
            return
        if texto not in self._avisos:
            self._avisos.append(texto)
        try:
            self.statusBar().showMessage(texto[:200], 12000)
        except Exception:
            pass

    def _seguro(self, rotulo, funcao, *args, **kwargs):
        try:
            return funcao(*args, **kwargs)
        except Exception as e:
            logger.exception("Falha em: %s", rotulo)
            self._registrar_aviso(f"{rotulo}: {e}")
            return None

    def _criar_aba(self, titulo, fabrica):
        try:
            return fabrica()
        except Exception as e:
            logger.error("Falha ao construir a aba %s", titulo)
            traceback.print_exc()
            self._registrar_aviso(f"Aba '{titulo}' indisponível: {e}")
            return AbaIndisponivel(titulo, e)

    def _conectar_sinal(self, sinal, slot, rotulo):
        try:
            sinal.connect(slot)
        except Exception as e:
            self._registrar_aviso(f"Sinal não conectado ({rotulo}): {e}")

    def _garantir_ordem_abas(self):
        """Fixa a ordem visual: Base de Conhecimento antes de Chamados."""
        desejada = [
            (self.ciclos, "Ciclos"),
            (self.casos, "Casos do Ciclo"),
            (self.execucao, "Execução"),
            (self.melhorias, "Melhorias"),
            (self.relatorios, "Relatórios & KPIs"),
            (self.base_conhecimento, "Base de Conhecimento"),
            (self.chamados, "Chamados"),
        ]
        for destino, (widget, titulo) in enumerate(desejada):
            atual = self.tabs.indexOf(widget)
            if atual < 0:
                self.tabs.insertTab(destino, widget, titulo)
                continue
            if atual != destino:
                self.tabs.removeTab(atual)
                self.tabs.insertTab(destino, widget, titulo)

    # ---------- Backup ----------
    def _executar_backup_inicial(self):
        try:
            from utils import backup as backup_mod
            self._backup_info = backup_mod.executar_backup()
            if not self._backup_info.sucesso:
                detalhe = "; ".join(
                    f"{origem}: {erro}"
                    for origem, erro in self._backup_info.erros)
                self._registrar_aviso(f"Backup incompleto — {detalhe}")
        except Exception as e:
            self._backup_info = None
            self._registrar_aviso(f"Backup não executado: {e}")

    # ---------- Sessão / escopo ----------
    def _usuario_e_admin(self):
        return (self.usuario_logado or {}).get("perfil_nome") == "Administrador"

    def _mostrar_usuario(self):
        u = self.usuario_logado or {}
        nome = u.get("nome") or u.get("login") or "?"
        perfil = u.get("perfil_nome") or "?"
        self.lbl_usuario.setText(f"Usuário: {nome} ({perfil})   ")

    # ---------- Seleção de conexão ----------
    def _aplicar_escolha_conexao(self, dlg):
        try:
            if dlg.usar_temporario:
                Database.definir_conexao_sessao(SESSAO_MEMORIA)
                return None
            cx = dlg.conexao_escolhida
            if not cx:
                return None
            Database.definir_conexao_sessao(cx["id"])
            if cx.get("cliente_id"):
                Database.definir_cliente_ativo(cx["cliente_id"])
            Database.init_db()
            return None
        except Exception as e:
            logger.error("Falha ao aplicar a conexão escolhida")
            traceback.print_exc()
            return str(e)

    def _cair_para_memoria(self, motivo):
        try:
            Database.definir_conexao_sessao(SESSAO_MEMORIA)
            Database.init_db()
        except Exception as e:
            self._registrar_aviso(f"Banco temporário indisponível: {e}")
        self.conexao_ok = False
        self._registrar_aviso(
            "Conexão indisponível — usando banco temporário da sessão "
            "(nada será salvo ao fechar). " + motivo)

    def _garantir_conexao_configurada(self):
        if perfis is None or ConexaoWizardDialog is None:
            return True
        try:
            existentes = perfis.ler_conexoes()
        except Exception as e:
            existentes = []
            self._registrar_aviso(f"Leitura do config.db falhou: {e}")
        if existentes:
            return True

        QMessageBox.information(
            self, "Primeira configuração",
            "Nenhuma conexão de banco está cadastrada nesta máquina.\n\n"
            "Vou abrir o assistente para você informar servidor, banco e "
            "usuário — e testar a conexão antes de salvar.")

        dlg = ConexaoWizardDialog(self, titulo="Configurar acesso ao banco")
        if dlg.exec() != QDialog.Accepted or not dlg.conexao_salva:
            return False
        self._registrar_aviso("Conexão configurada nesta máquina.")
        self._avaliar_saude_conexao()
        return True

    def _selecionar_conexao_inicial(self):
        if not self._garantir_conexao_configurada():
            self._cair_para_memoria("Nenhuma conexão foi configurada.")
            return False

        try:
            dlg = SelecaoConexaoDialog(None, usuario=self.usuario_logado)
            aceito = dlg.exec() == QDialog.Accepted
        except Exception as e:
            logger.error("Falha ao abrir a seleção de conexão")
            traceback.print_exc()
            self._cair_para_memoria(f"Diálogo de conexão falhou: {e}")
            return False

        if not aceito:
            self._cair_para_memoria("Nenhuma conexão foi escolhida.")
            return False

        erro = self._aplicar_escolha_conexao(dlg)
        if erro:
            self._cair_para_memoria(erro)
            try:
                from utils.preflight import diagnosticar
                causa, acao = diagnosticar(erro)
            except Exception:
                causa, acao = "Falha ao conectar", ""
            caixa = QMessageBox(self)
            caixa.setWindowTitle("Conexão indisponível")
            caixa.setIcon(QMessageBox.Warning)
            caixa.setText(
                "Não foi possível abrir o banco da conexão escolhida.\n"
                "O app vai continuar aberto com o banco temporário da sessão "
                "(os dados NÃO serão salvos ao fechar).")
            caixa.setInformativeText(causa)
            caixa.setDetailedText(f"{erro}\n\n{acao}".strip())
            caixa.exec()
            return False
        return True

    def _trocar_conexao(self):
        try:
            dlg = SelecaoConexaoDialog(self, usuario=self.usuario_logado)
            if dlg.exec() != QDialog.Accepted:
                return
        except Exception as e:
            QMessageBox.warning(self, "Trocar Conexão",
                                f"Não foi possível abrir a seleção:\n{e}")
            return

        erro = self._aplicar_escolha_conexao(dlg)
        if erro:
            try:
                from utils.preflight import diagnosticar
                causa, acao = diagnosticar(erro)
            except Exception:
                causa, acao = "Falha ao conectar", ""
            QMessageBox.warning(
                self, "Conexão não alterada",
                f"{causa}\n\nDetalhe: {erro}\n\n{acao}")
            return

        self.conexao_ok = True
        self._seguro("Seletor de clientes", self._preencher_seletor_clientes)
        self._seguro("Conexão ativa", self._mostrar_conexao_ativa)
        self._recarregar()
        self._avaliar_saude_conexao()
        self._atualizar_saude_visual()
        self.statusBar().showMessage("Conexão da sessão alterada.", 3000)

    def _mostrar_conexao_ativa(self):
        estado = Database.conexao_sessao_ativa()

        if estado == SESSAO_MEMORIA:
            self.lbl_conexao.setText(
                "Conexão: banco temporário da sessão (dados não salvos)   ")
            return

        cfg = Database._get_conexao_sessao()
        origem = "sessão"
        if cfg is None:
            cliente = Database._get_cliente_ativo()
            cfg = None
            if cliente.get("id"):
                cfg = Database._get_conexao_padrao_cliente(cliente["id"])
            origem = "padrão do cliente"

        if cfg:
            destino = cfg.get("banco") or ""
            if cfg.get("tipo") == "sqlserver" and cfg.get("host"):
                destino = f"{cfg['host']} · {destino}"
            self.lbl_conexao.setText(
                f"Conexão: {cfg.get('nome')} ({cfg.get('tipo')}) [{origem}]   ")
            self.lbl_conexao.setToolTip(destino)
        else:
            self.lbl_conexao.setText("Conexão: banco temporário da sessão   ")

    # ---------- Saúde da conexão ----------
    def _avaliar_saude_conexao(self):
        try:
            from utils.preflight import verificar
            self._relatorio_saude = verificar()
        except Exception as e:
            self._relatorio_saude = None
            self._registrar_aviso(f"Pré-verificação indisponível: {e}")

    def _atualizar_saude_visual(self):
        rel = self._relatorio_saude
        if rel is None:
            self.btn_saude.setText("Diagnóstico indisponível")
            self.btn_saude.setToolTip(
                "A pré-verificação não pôde ser executada. "
                "Clique para tentar novamente.")
            return
        self.btn_saude.setText(
            "Conexão OK" if rel.ok else "Conexão com problema — clique")
        self.btn_saude.setToolTip(rel.resumo())
        if not rel.ok:
            self._registrar_aviso(rel.resumo())

    def _abrir_diagnostico_conexao(self):
        try:
            from utils.preflight import verificar
            rel = verificar()
        except Exception as e:
            QMessageBox.critical(
                self, "Diagnóstico de Conexão",
                f"Não foi possível executar a pré-verificação:\n{e}")
            return
        self._relatorio_saude = rel
        self._atualizar_saude_visual()

        caixa = QMessageBox(self)
        caixa.setWindowTitle("Diagnóstico de Conexão")
        caixa.setIcon(
            QMessageBox.Information if rel.ok else QMessageBox.Warning)
        caixa.setText("Conexão pronta para uso." if rel.ok
                      else "A conexão precisa de atenção.")
        caixa.setInformativeText(rel.resumo())
        caixa.setDetailedText(rel.texto())
        caixa.exec()

    # ---------- Clientes permitidos ----------
    def _clientes_permitidos(self):
        if self._usuario_e_admin():
            try:
                return ClienteRepositorio.listar(apenas_ativos=True)
            except Exception:
                return []
        try:
            return UsuarioClienteRepositorio.listar_clientes(
                self.usuario_logado["id"], apenas_ativos=True)
        except Exception:
            return []

    def _garantir_cliente_permitido(self):
        permitidos = self._clientes_permitidos()
        if not permitidos:
            return
        ids = {c["id"] for c in permitidos}
        ativo = Database._get_cliente_ativo()
        if not ativo.get("id") or ativo["id"] not in ids:
            Database.definir_cliente_ativo(permitidos[0]["id"])
            Database.init_db()

    # ---------- Menu ----------
    def _criar_menu(self):
        barra = self.menuBar()

        menu_cadastro = barra.addMenu("Cadastro")
        acao_modulos = menu_cadastro.addAction("Módulos...")
        acao_modulos.triggered.connect(self._abrir_modulos)
        acao_clientes = menu_cadastro.addAction("Clientes...")
        acao_clientes.triggered.connect(self._abrir_clientes)
        acao_usuarios = menu_cadastro.addAction("Usuários...")
        acao_usuarios.triggered.connect(self._abrir_usuarios)

        menu_config = barra.addMenu("Configurações")
        acao_tipos_ciclo = menu_config.addAction("Tipos de Ciclo...")
        acao_tipos_ciclo.triggered.connect(self._abrir_tipos_ciclo)
        acao_tipos_teste = menu_config.addAction("Tipos de Teste...")
        acao_tipos_teste.triggered.connect(self._abrir_tipos_teste)
        acao_conexoes = menu_config.addAction("Conexões a Bancos...")
        acao_conexoes.triggered.connect(self._abrir_conexoes)

        acao_trocar_conexao = menu_config.addAction("Trocar Conexão...")
        acao_trocar_conexao.setToolTip(
            "Escolhe outra conexão de dados para esta sessão.")
        acao_trocar_conexao.triggered.connect(self._trocar_conexao)

        if ConexaoWizardDialog is not None:
            acao_assistente = menu_config.addAction(
                "Assistente de Nova Conexão...")
            acao_assistente.setToolTip(
                "Cadastra uma conexão nova com teste antes de salvar.")
            acao_assistente.triggered.connect(self._abrir_assistente_conexao)

        if perfis is not None:
            menu_config.addSeparator()
            acao_exportar = menu_config.addAction(
                "Exportar Perfil de Conexões...")
            acao_exportar.setToolTip(
                "Gera um arquivo com as conexões desta máquina, para "
                "reutilizar em outra estação.")
            acao_exportar.triggered.connect(self._exportar_perfis)
            acao_importar = menu_config.addAction(
                "Importar Perfil de Conexões...")
            acao_importar.setToolTip(
                "Traz as conexões de um perfil exportado em outra máquina.")
            acao_importar.triggered.connect(self._importar_perfis)

        menu_config.addSeparator()
        acao_diagnostico = menu_config.addAction("Diagnóstico de Conexão...")
        acao_diagnostico.setToolTip(
            "Verifica driver, rede, login e permissões em poucos segundos.")
        acao_diagnostico.triggered.connect(self._abrir_diagnostico_conexao)

        if self._usuario_e_admin():
            acao_usuarios_acessos = menu_config.addAction(
                "Usuários e Acessos...")
            acao_usuarios_acessos.triggered.connect(
                self._abrir_usuarios_acessos)

        menu_relatorios = barra.addMenu("Relatórios")
        acao_pdf = menu_relatorios.addAction(
            "Exportar Chamados + Base de Conhecimento (PDF)...")
        acao_pdf.setToolTip(
            "Gera um PDF com todos os chamados e artigos da base de "
            "conhecimento, organizados por módulo.")
        acao_pdf.triggered.connect(self._exportar_relatorio_pdf)

        menu_tema = barra.addMenu("Tema")
        acao_claro = menu_tema.addAction("Claro")
        acao_escuro = menu_tema.addAction("Escuro")
        acao_sistema = menu_tema.addAction("Sistema (segue o Windows)")
        acao_claro.triggered.connect(lambda: self._trocar_tema("claro"))
        acao_escuro.triggered.connect(lambda: self._trocar_tema("escuro"))
        acao_sistema.triggered.connect(lambda: self._trocar_tema("sistema"))

    # ---------- Exportação PDF ----------
    def _exportar_relatorio_pdf(self):
        try:
            from utils.relatorio_pdf import gerar_pdf
        except Exception as e:
            QMessageBox.critical(
                self, "Exportar PDF",
                "O módulo de exportação não está instalado.\n\n"
                "Crie o arquivo utils/relatorio_pdf.py.\n\n"
                f"Detalhe: {e}")
            return

        sugestao = str(Path.home() /
                       f"chamados_kb_{datetime.now():%Y%m%d_%H%M}.pdf")
        caminho, _ = QFileDialog.getSaveFileName(
            self, "Exportar chamados e base de conhecimento",
            sugestao, "Documento PDF (*.pdf)")
        if not caminho:
            return
        if not caminho.lower().endswith(".pdf"):
            caminho += ".pdf"

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            ok, mensagem, stats = gerar_pdf(caminho)
        except Exception as e:
            logger.exception("Falha na exportação do PDF")
            ok, mensagem, stats = False, f"Erro inesperado: {e}", {}
        finally:
            QApplication.restoreOverrideCursor()

        if not ok:
            QMessageBox.warning(self, "Exportar PDF", mensagem)
            return

        self.statusBar().showMessage(mensagem, 8000)
        caixa = QMessageBox(self)
        caixa.setWindowTitle("Exportar PDF")
        caixa.setIcon(QMessageBox.Information)
        caixa.setText("Relatório gerado com sucesso.")
        caixa.setInformativeText(
            f"{stats.get('chamados', 0)} chamado(s) e "
            f"{stats.get('artigos', 0)} artigo(s) em "
            f"{stats.get('modulos', 0)} módulo(s).")
        caixa.setDetailedText(f"Arquivo:\n{stats.get('caminho')}")
        caixa.exec()

    # ---------- Handlers ----------
    def _abrir_assistente_conexao(self):
        if ConexaoWizardDialog is None:
            QMessageBox.information(
                self, "Assistente de Conexão",
                "O módulo do assistente não está instalado nesta cópia.\n"
                "Use Configurações → Conexões a Bancos... para cadastrar.")
            return

        dlg = ConexaoWizardDialog(self, titulo="Nova conexão")
        if dlg.exec() != QDialog.Accepted:
            return

        self._seguro("Seletor de clientes", self._preencher_seletor_clientes)
        self._avaliar_saude_conexao()
        self._atualizar_saude_visual()

        if getattr(dlg, "importou", False):
            QMessageBox.information(
                self, "Perfil importado",
                "Conexões importadas. Use Configurações → Trocar Conexão... "
                "para usar uma delas agora.")
            return
        if not getattr(dlg, "conexao_salva", None):
            return
        QMessageBox.information(
            self, "Conexão criada",
            f"Conexão '{dlg.conexao_salva['nome']}' cadastrada.\n\n"
            "Use Configurações → Trocar Conexão... para usá-la agora.")

    def _exportar_perfis(self):
        if perfis is None:
            return
        caminho, _ = QFileDialog.getSaveFileName(
            self, "Exportar perfil de conexões",
            str(Path.home() /
                f"conexoes{getattr(perfis, 'EXTENSAO', '.json')}"),
            "Perfil de conexões (*.gtqconfig.json);;JSON (*.json)")
        if not caminho:
            return

        resposta = QMessageBox.question(
            self, "Incluir senhas no arquivo?",
            "Exportar também as senhas?\n\n"
            "Não (recomendado): apenas servidor, banco e usuário.\n\n"
            "Sim: as senhas saem em texto legível no arquivo.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        ok, mensagem, _ = perfis.exportar(
            caminho, incluir_senha=resposta == QMessageBox.Yes)
        (QMessageBox.information if ok else QMessageBox.warning)(
            self, "Exportar perfil", mensagem)

    def _importar_perfis(self):
        if perfis is None:
            return
        caminho, _ = QFileDialog.getOpenFileName(
            self, "Importar perfil de conexões", str(Path.home()),
            "Perfil de conexões (*.gtqconfig.json);;JSON (*.json)")
        if not caminho:
            return

        resposta = QMessageBox.question(
            self, "Substituir conexões existentes?",
            "Se já existir conexão com o mesmo nome nesta máquina:\n\n"
            "Sim: substituir pelos dados do arquivo.\n"
            "Não: manter a atual e ignorar a do arquivo.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        ok, mensagem, detalhes = perfis.importar(
            caminho, substituir=resposta == QMessageBox.Yes)
        texto = mensagem + ("\n\n" + "\n".join(detalhes) if detalhes else "")
        (QMessageBox.information if ok else QMessageBox.warning)(
            self, "Importar perfil", texto)
        if ok:
            self._seguro("Seletor de clientes",
                         self._preencher_seletor_clientes)
            self._avaliar_saude_conexao()
            self._atualizar_saude_visual()

    def _abrir_modulos(self):
        dlg = ModulosDialog(self)
        dlg.exec()
        self._seguro("Casos após módulos",
                     self.casos.definir_ciclo, self._ciclo_seguro())
        self._seguro("Execução após módulos",
                     self.execucao.definir_ciclo, self._ciclo_seguro())

    def _abrir_usuarios(self):
        dlg = UsuariosDialog(self)
        dlg.exec()
        self._seguro("Casos após usuários",
                     self.casos.definir_ciclo, self._ciclo_seguro())
        self._seguro("Execução após usuários",
                     self.execucao.definir_ciclo, self._ciclo_seguro())

    def _abrir_clientes(self):
        dlg = ClientesDialog(self)
        dlg.exec()
        self._recarregar()

    def _abrir_conexoes(self):
        dlg = ConexoesDialog(self)
        dlg.exec()
        self._recarregar()
        self._avaliar_saude_conexao()
        self._atualizar_saude_visual()

    def _abrir_tipos_ciclo(self):
        dlg = TiposCicloDialog(self)
        dlg.exec()
        self._seguro("Recarregar ciclos", self.ciclos.carregar)

    def _abrir_tipos_teste(self):
        dlg = TiposTesteDialog(self)
        dlg.exec()
        self._seguro("Casos após tipos de teste",
                     self.casos.definir_ciclo, self._ciclo_seguro())

    def _abrir_usuarios_acessos(self):
        dlg = UsuariosAcessosDialog(self, usuario_logado=self.usuario_logado)
        dlg.exec()
        self._seguro("Seletor de clientes", self._preencher_seletor_clientes)
        self._recarregar()

    def _ciclo_seguro(self):
        try:
            return self.ciclos.ciclo_atual()
        except Exception as e:
            self._registrar_aviso(f"Leitura do ciclo atual falhou: {e}")
            return None

    def _recarregar(self):
        self._seguro("Seletor de clientes", self._preencher_seletor_clientes)
        self._seguro("Conexão ativa", self._mostrar_conexao_ativa)
        self._seguro("Aba Ciclos", self.ciclos.carregar)
        ciclo = self._ciclo_seguro()
        self._seguro("Aba Casos", self.casos.definir_ciclo, ciclo)
        self._seguro("Aba Execução", self.execucao.definir_ciclo, ciclo)
        self._seguro("Aba Melhorias", self.melhorias.carregar)
        self._seguro("Aba Relatórios", self.relatorios.carregar_ciclos)
        self._seguro("Aba Base de Conhecimento",
                     self.base_conhecimento.carregar)
        self._seguro("Aba Chamados", self.chamados.carregar)

    # ---------- Seletor de clientes ----------
    def _preencher_seletor_clientes(self):
        self.cb_cliente.blockSignals(True)
        self.cb_cliente.clear()
        for c in self._clientes_permitidos():
            self.cb_cliente.addItem(c["nome"], c["id"])
        ativo = Database._get_cliente_ativo()
        if ativo and ativo.get("id"):
            idx = self.cb_cliente.findData(ativo["id"])
            if idx >= 0:
                self.cb_cliente.setCurrentIndex(idx)
        self.cb_cliente.blockSignals(False)
        self.cb_cliente.setMinimumContentsLength(18)
        self.cb_cliente.adjustSize()

    def _trocar_cliente(self, index):
        cliente_id = self.cb_cliente.itemData(index)
        if cliente_id is None:
            return
        try:
            if Database.conexao_sessao_ativa() != SESSAO_MEMORIA:
                Database.limpar_conexao_sessao()
            Database.definir_cliente_ativo(cliente_id)
            Database.init_db()
        except Exception as e:
            try:
                from utils.preflight import diagnosticar
                causa, acao = diagnosticar(e)
            except Exception:
                causa, acao = "Falha ao abrir o banco", ""
            QMessageBox.warning(
                self, "Não foi possível abrir o banco do cliente",
                f"{causa}\n\nDetalhe: {e}\n\n{acao}")
            self._registrar_aviso(f"Cliente não alterado: {e}")
            self._seguro("Seletor de clientes",
                         self._preencher_seletor_clientes)
            return

        self._seguro("Conexão ativa", self._mostrar_conexao_ativa)
        self._recarregar()
        self._avaliar_saude_conexao()
        self._atualizar_saude_visual()
        self.statusBar().showMessage(
            f"Cliente ativo: {self.cb_cliente.currentText()}", 3000)

    def _trocar_tema(self, tema):
        app = QCoreApplication.instance()
        ThemeManager.aplicar(app, tema)
        self.statusBar().showMessage(f"Tema alterado para: {tema}", 3000)

    def _on_aba(self, index):
        """Recarrega a aba ativa despachando por WIDGET (imune a reordenação)."""
        widget = self.tabs.widget(index)
        if widget is None:
            return
        if widget is self.ciclos:
            self._seguro("Aba Ciclos", self.ciclos.carregar)
        elif widget is self.casos:
            self._seguro("Aba Casos", self.casos.definir_ciclo,
                         self._ciclo_seguro())
        elif widget is self.execucao:
            self._seguro("Aba Execução", self.execucao.definir_ciclo,
                         self._ciclo_seguro())
        elif widget is self.melhorias:
            self._seguro("Aba Melhorias", self.melhorias.carregar)
        elif widget is self.relatorios:
            self._seguro("Aba Relatórios", self.relatorios.carregar_ciclos)

        elif widget is self.chamados:
            self._seguro("Aba Chamados", self.chamados.carregar)

        elif widget is self.base_conhecimento:
            self._seguro("Aba Base de Conhecimento",
                         self.base_conhecimento.carregar)
