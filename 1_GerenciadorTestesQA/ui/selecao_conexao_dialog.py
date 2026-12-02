"""Seleção de conexão no login — com configuração completa embutida.

Por que este diálogo também configura:
- Trocar de máquina deixa de exigir redigitação de host, porta, banco,
  usuário e driver;
- O teste acontece ANTES de salvar, com a mensagem de erro traduzida;
- Perfil portátil: exporta/importa as conexões em um .json, que pode ser
  versionado junto do projeto (git) ou copiado via OneDrive/rede;
- A senha vai para o cofre do projeto (utils.seguranca), nunca para o .json
  exportado, salvo escolha explícita do usuário.

Contrato preservado com a MainWindow:
    dlg = SelecaoConexaoDialog(parent, usuario=usuario_logado)
    if dlg.exec() == QDialog.Accepted:
        dlg.usar_temporario   -> bool
        dlg.conexao_escolhida -> dict (id, cliente_id, nome, tipo, host, banco...)

Regra de conexão herdada do preflight:
    host com '\\' é instância nomeada e NÃO recebe ",porta".
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog,
    QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_DB = BASE_DIR / "data" / "gerenciador_config.db"

TIPOS_CONEXAO = ["sqlserver", "sqlite"]
DRIVERS_SUGERIDOS = [
    "ODBC Driver 18 for SQL Server",
    "ODBC Driver 17 for SQL Server",
    "SQL Server",
]
VERSAO_PERFIL = 1


# --------------------------------------------------------------- configuração
def _conectar_config():
    CONFIG_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(CONFIG_DB)
    conn.row_factory = sqlite3.Row
    return conn


def listar_conexoes():
    if not CONFIG_DB.exists():
        return []
    conn = _conectar_config()
    try:
        rows = conn.execute(
            "SELECT * FROM conexoes ORDER BY padrao DESC, nome"
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def obter_conexao(conexao_id):
    if not CONFIG_DB.exists():
        return None
    conn = _conectar_config()
    try:
        row = conn.execute(
            "SELECT * FROM conexoes WHERE id=?", (conexao_id,)).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def listar_clientes():
    if not CONFIG_DB.exists():
        return []
    conn = _conectar_config()
    try:
        rows = conn.execute(
            "SELECT id, nome FROM clientes WHERE ativo = 1 ORDER BY nome"
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def _gravar_senha(conexao_id, senha):
    """Grava a senha no cofre do projeto; cai para a coluna se indisponível."""
    if senha is None:
        return
    try:
        from utils.seguranca import salvar_senha
        salvar_senha(conexao_id, senha)
        return
    except Exception:
        pass
    conn = _conectar_config()
    try:
        conn.execute("UPDATE conexoes SET senha=? WHERE id=?",
                     (senha, conexao_id))
        conn.commit()
    finally:
        conn.close()


def _ler_senha(cfg):
    try:
        from utils.seguranca import obter_senha
        valor = obter_senha(cfg.get("id"), cfg.get("senha"))
        if valor:
            return valor
    except Exception:
        pass
    return cfg.get("senha") or ""


def salvar_conexao(dados, conexao_id=None):
    """Insere ou atualiza uma conexão. Devolve o id gravado."""
    conn = _conectar_config()
    try:
        if dados.get("padrao"):
            conn.execute(
                "UPDATE conexoes SET padrao=0 WHERE cliente_id IS ?",
                (dados.get("cliente_id"),))
        if conexao_id is None:
            cur = conn.execute("""
                INSERT INTO conexoes
                    (nome, cliente, tipo, host, porta, banco, usuario, senha,
                     driver, criado_em, cliente_id, padrao)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                dados["nome"], dados.get("cliente") or dados["nome"],
                dados["tipo"], dados.get(
                    "host") or "", dados.get("porta") or 1433,
                dados.get("banco") or "", dados.get("usuario") or "",
                "", dados.get("driver") or "",
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                dados.get("cliente_id"), 1 if dados.get("padrao") else 0,
            ))
            conexao_id = cur.lastrowid
        else:
            conn.execute("""
                UPDATE conexoes
                   SET nome=?, cliente=?, tipo=?, host=?, porta=?, banco=?,
                       usuario=?, driver=?, cliente_id=?, padrao=?
                 WHERE id=?
            """, (
                dados["nome"], dados.get("cliente") or dados["nome"],
                dados["tipo"], dados.get(
                    "host") or "", dados.get("porta") or 1433,
                dados.get("banco") or "", dados.get("usuario") or "",
                dados.get("driver") or "", dados.get("cliente_id"),
                1 if dados.get("padrao") else 0, conexao_id,
            ))
        conn.commit()
    finally:
        conn.close()
    if dados.get("senha"):
        _gravar_senha(conexao_id, dados["senha"])
    return conexao_id


def excluir_conexao(conexao_id):
    conn = _conectar_config()
    try:
        conn.execute("DELETE FROM conexoes WHERE id=?", (conexao_id,))
        conn.commit()
    finally:
        conn.close()


# ------------------------------------------------------------------- teste
def testar_conexao(cfg, senha=None):
    """Testa a conexão e devolve (ok: bool, mensagem: str)."""
    tipo = (cfg.get("tipo") or "").lower()

    if tipo == "sqlite":
        caminho = Path(cfg.get("banco") or "")
        if not caminho.is_absolute():
            caminho = BASE_DIR / caminho
        if caminho.suffix == "":
            caminho = caminho.with_suffix(".db")
        if not caminho.exists():
            return False, f"Arquivo SQLite não encontrado:\n{caminho}"
        try:
            conn = sqlite3.connect(str(caminho))
            try:
                total = conn.execute(
                    "SELECT COUNT(*) FROM sqlite_master").fetchone()[0]
            finally:
                conn.close()
            return True, f"SQLite OK — {caminho.name} ({total} objetos)"
        except sqlite3.Error as e:
            return False, f"SQLite inválido: {e}"

    if tipo != "sqlserver":
        return False, f"Tipo de conexão não suportado: {tipo or '(vazio)'}"

    try:
        import pyodbc
    except Exception as e:
        return False, f"pyodbc indisponível neste interpretador: {e}"

    from utils.preflight import diagnosticar, montar_servidor

    driver = cfg.get("driver") or "ODBC Driver 18 for SQL Server"
    servidor = montar_servidor(cfg.get("host"), cfg.get("porta"))
    if not servidor:
        return False, "Host não informado."
    senha_usada = senha if senha is not None else _ler_senha(cfg)
    conn_str = (
        f"DRIVER={{{driver}}};SERVER={servidor};DATABASE={cfg.get('banco')};"
        f"UID={cfg.get('usuario')};PWD={senha_usada};TrustServerCertificate=yes"
    )
    try:
        conn = pyodbc.connect(conn_str, timeout=8)
    except Exception as e:
        causa, acao = diagnosticar(e)
        return False, f"{causa}\n\n{acao}\n\nDetalhe: {str(e).splitlines()[0][:200]}"
    try:
        cur = conn.cursor()
        cur.execute("SELECT DB_NAME(), SUSER_NAME()")
        banco, login = cur.fetchone()
    finally:
        conn.close()
    return True, f"Conectado.\nBanco: {banco}\nLogin: {login}\nServidor: {servidor}"


# ------------------------------------------------------------------- formulário
class ConexaoFormDialog(QDialog):
    """Cadastro/edição de uma conexão, com teste antes de salvar."""

    def __init__(self, parent=None, conexao=None, clientes=None):
        super().__init__(parent)
        self._conexao = dict(conexao) if conexao else None
        self._clientes = clientes or []
        self.conexao_id = None

        titulo = "Editar conexão" if self._conexao else "Nova conexão"
        self.setWindowTitle(titulo)
        self.setMinimumWidth(560)

        layout = QVBoxLayout(self)

        self.cb_tipo = QComboBox()
        self.cb_tipo.addItems(TIPOS_CONEXAO)
        self.txt_nome = QLineEdit()
        self.txt_nome.setPlaceholderText(
            "Ex.: MEDTRONIC — SQL Server produção")
        self.txt_cliente = QLineEdit()
        self.cb_cliente_vinculo = QComboBox()
        self.cb_cliente_vinculo.addItem("(sem vínculo)", None)
        for c in self._clientes:
            self.cb_cliente_vinculo.addItem(c["nome"], c["id"])
        self.txt_host = QLineEdit()
        self.txt_host.setPlaceholderText("localhost  ou  SERVIDOR\\INSTANCIA")
        self.txt_porta = QLineEdit("1433")
        self.txt_banco = QLineEdit()
        self.txt_banco.setPlaceholderText(
            "GerenciadorTestePoly  ou  data/poly  (sqlite)")
        self.txt_usuario = QLineEdit()
        self.txt_senha = QLineEdit()
        self.txt_senha.setEchoMode(QLineEdit.Password)
        self.cb_driver = QComboBox()
        self.cb_driver.setEditable(True)
        self.cb_driver.addItems(DRIVERS_SUGERIDOS)
        self.chk_padrao = QCheckBox("Usar como conexão padrão deste cliente")

        form = QFormLayout()
        form.addRow("Tipo:", self.cb_tipo)
        form.addRow("Nome:", self.txt_nome)
        form.addRow("Rótulo do cliente:", self.txt_cliente)
        form.addRow("Vincular ao cliente:", self.cb_cliente_vinculo)
        form.addRow("Host / instância:", self.txt_host)
        form.addRow("Porta:", self.txt_porta)
        form.addRow("Banco:", self.txt_banco)
        form.addRow("Usuário:", self.txt_usuario)
        form.addRow("Senha:", self.txt_senha)
        form.addRow("Driver:", self.cb_driver)
        form.addRow("", self.chk_padrao)
        layout.addLayout(form)

        self.lbl_dica = QLabel(
            "Instância nomeada (com “\\”)? Deixe o host como está — a porta é "
            "resolvida pelo SQL Browser."
        )
        self.lbl_dica.setWordWrap(True)
        self.lbl_dica.setStyleSheet("color: palette(mid);")
        layout.addWidget(self.lbl_dica)

        self.lbl_resultado = QLabel("")
        self.lbl_resultado.setWordWrap(True)
        layout.addWidget(self.lbl_resultado)

        botoes = QHBoxLayout()
        self.btn_testar = QPushButton("Testar conexão")
        self.btn_testar.clicked.connect(self._testar)
        botoes.addWidget(self.btn_testar)
        botoes.addStretch(1)
        self.btn_cancelar = QPushButton("Cancelar")
        self.btn_cancelar.clicked.connect(self.reject)
        botoes.addWidget(self.btn_cancelar)
        self.btn_salvar = QPushButton("Salvar")
        self.btn_salvar.setDefault(True)
        self.btn_salvar.clicked.connect(self._salvar)
        botoes.addWidget(self.btn_salvar)
        layout.addLayout(botoes)

        self.cb_tipo.currentTextChanged.connect(self._aplicar_tipo)
        self._preencher()
        self._aplicar_tipo(self.cb_tipo.currentText())

    # --- apoio ---
    def _preencher(self):
        cfg = self._conexao
        if not cfg:
            self.txt_cliente.textChanged.connect(
                lambda t: self.txt_nome.setText(t) if not self.txt_nome.text() else None)
            return
        self.cb_tipo.setCurrentText(cfg.get("tipo") or "sqlserver")
        self.txt_nome.setText(cfg.get("nome") or "")
        self.txt_cliente.setText(cfg.get("cliente") or cfg.get("nome") or "")
        idx = self.cb_cliente_vinculo.findData(cfg.get("cliente_id"))
        if idx >= 0:
            self.cb_cliente_vinculo.setCurrentIndex(idx)
        self.txt_host.setText(cfg.get("host") or "")
        self.txt_porta.setText(str(cfg.get("porta") or 1433))
        self.txt_banco.setText(cfg.get("banco") or "")
        self.txt_usuario.setText(cfg.get("usuario") or "")
        self.cb_driver.setCurrentText(
            cfg.get("driver") or "ODBC Driver 18 for SQL Server")
        self.chk_padrao.setChecked(bool(cfg.get("padrao")))
        senha = _ler_senha(cfg)
        if senha:
            self.txt_senha.setText(senha)

    def _aplicar_tipo(self, tipo):
        sqlserver = tipo == "sqlserver"
        for w in (self.txt_host, self.txt_porta, self.txt_usuario,
                  self.txt_senha, self.cb_driver):
            w.setEnabled(sqlserver)
        self.lbl_dica.setVisible(sqlserver)
        self.txt_banco.setPlaceholderText(
            "GerenciadorTestePoly  ou  data/poly  (sqlite)")

    def _coletar(self):
        return {
            "nome": self.txt_nome.text().strip(),
            "cliente": self.txt_cliente.text().strip(),
            "tipo": self.cb_tipo.currentText(),
            "host": self.txt_host.text().strip(),
            "porta": self.txt_porta.text().strip() or 1433,
            "banco": self.txt_banco.text().strip(),
            "usuario": self.txt_usuario.text().strip(),
            "senha": self.txt_senha.text(),
            "driver": self.cb_driver.currentText().strip(),
            "cliente_id": self.cb_cliente_vinculo.currentData(),
            "padrao": self.chk_padrao.isChecked(),
        }

    def _validar(self, dados):
        if not dados["nome"]:
            return "Informe um nome para a conexão."
        if not dados["banco"]:
            return "Informe o banco (ou o caminho do arquivo, no sqlite)."
        if dados["tipo"] == "sqlserver":
            if not dados["host"]:
                return "Informe o host / instância do SQL Server."
            if not dados["usuario"]:
                return "Informe o usuário do SQL Server."
        return None

    # --- ações ---
    def _testar(self):
        dados = self._coletar()
        problema = self._validar(dados)
        if problema:
            self.lbl_resultado.setText(f"⚠ {problema}")
            return
        dados["id"] = (self._conexao or {}).get("id")
        self.lbl_resultado.setText("Testando…")
        self.btn_testar.setEnabled(False)
        try:
            ok, mensagem = testar_conexao(dados, senha=dados["senha"])
        finally:
            self.btn_testar.setEnabled(True)
        marca = "✓" if ok else "✗"
        self.lbl_resultado.setText(f"{marca} {mensagem}")

    def _salvar(self):
        dados = self._coletar()
        problema = self._validar(dados)
        if problema:
            QMessageBox.warning(self, "Cadastro de conexão", problema)
            return
        try:
            self.conexao_id = salvar_conexao(
                dados, (self._conexao or {}).get("id"))
        except Exception as e:
            QMessageBox.critical(self, "Cadastro de conexão",
                                 f"Não foi possível salvar:\n{e}")
            return
        self.accept()


# ------------------------------------------------------------------- diálogo
class SelecaoConexaoDialog(QDialog):
    """Escolha (e configuração) da conexão usada nesta sessão."""

    def __init__(self, parent=None, usuario=None):
        super().__init__(parent)
        self.usuario = usuario or {}
        self.usar_temporario = False
        self.conexao_escolhida = None

        self.setWindowTitle("Conexão de dados")
        self.setMinimumSize(820, 460)

        layout = QVBoxLayout(self)

        titulo = QLabel("Escolha a conexão desta sessão")
        titulo.setStyleSheet("font-size: 13pt; font-weight: 600;")
        layout.addWidget(titulo)

        u = self.usuario
        rotulo_usuario = u.get("nome") or u.get("login") or "?"
        perfil = u.get("perfil_nome") or "?"
        lbl = QLabel(f"Usuário: {rotulo_usuario} ({perfil})")
        layout.addWidget(lbl)

        self.tabela = QTableWidget(0, 5)
        self.tabela.setHorizontalHeaderLabels(
            ["Nome", "Tipo", "Cliente", "Destino", "Usuário"])
        self.tabela.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tabela.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tabela.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tabela.verticalHeader().setVisible(False)
        header = self.tabela.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 5):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.tabela.doubleClicked.connect(lambda _: self._usar_selecionada())
        layout.addWidget(self.tabela, 1)

        linha_botoes = QHBoxLayout()
        self.btn_novo = QPushButton("Nova…")
        self.btn_novo.clicked.connect(self._nova)
        linha_botoes.addWidget(self.btn_novo)
        self.btn_editar = QPushButton("Editar…")
        self.btn_editar.clicked.connect(self._editar)
        linha_botoes.addWidget(self.btn_editar)
        self.btn_testar = QPushButton("Testar")
        self.btn_testar.clicked.connect(self._testar)
        linha_botoes.addWidget(self.btn_testar)
        self.btn_excluir = QPushButton("Excluir")
        self.btn_excluir.clicked.connect(self._excluir)
        linha_botoes.addWidget(self.btn_excluir)

        linha_botoes.addSpacing(16)
        self.btn_exportar = QPushButton("Exportar perfil…")
        self.btn_exportar.setToolTip(
            "Grava as conexões em um .json para levar a outro computador.")
        self.btn_exportar.clicked.connect(self._exportar)
        linha_botoes.addWidget(self.btn_exportar)
        self.btn_importar = QPushButton("Importar perfil…")
        self.btn_importar.setToolTip(
            "Lê um .json exportado em outra máquina e cadastra as conexões.")
        self.btn_importar.clicked.connect(self._importar)
        linha_botoes.addWidget(self.btn_importar)
        layout.addLayout(linha_botoes)

        rodape = QHBoxLayout()
        self.btn_temporario = QPushButton("Usar banco temporário da sessão")
        self.btn_temporario.setToolTip(
            "Abre o app sem banco: nada é gravado ao fechar.")
        self.btn_temporario.clicked.connect(self._usar_temporario)
        rodape.addWidget(self.btn_temporario)
        rodape.addStretch(1)
        self.btn_cancelar = QPushButton("Cancelar")
        self.btn_cancelar.clicked.connect(self.reject)
        rodape.addWidget(self.btn_cancelar)
        self.btn_usar = QPushButton("Usar esta conexão")
        self.btn_usar.setDefault(True)
        self.btn_usar.clicked.connect(self._usar_selecionada)
        rodape.addWidget(self.btn_usar)
        layout.addLayout(rodape)

        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        layout.addWidget(self.lbl_status)

        self._carregar()

    # --- dados ---
    def _clientes_permitidos(self):
        clientes = listar_clientes()
        if (self.usuario or {}).get("perfil_nome") == "Administrador":
            return clientes
        try:
            from database.acessos import UsuarioClienteRepositorio
            vinculos = UsuarioClienteRepositorio.listar_clientes(
                self.usuario["id"], apenas_ativos=True)
            ids = {c["id"] for c in vinculos}
            filtrados = [c for c in clientes if c["id"] in ids]
            return filtrados or clientes
        except Exception:
            return clientes

    def _carregar(self, selecionar_id=None):
        clientes = self._clientes_permitidos()
        ids_permitidos = {c["id"] for c in clientes}
        conexoes = []
        for cfg in listar_conexoes():
            cid = cfg.get("cliente_id")
            if cid is None or cid in ids_permitidos or not ids_permitidos:
                conexoes.append(cfg)

        self.tabela.setRowCount(0)
        for linha, cfg in enumerate(conexoes):
            self.tabela.insertRow(linha)
            destino = cfg.get("banco") or ""
            if cfg.get("tipo") == "sqlserver" and cfg.get("host"):
                destino = f"{cfg.get('host')} · {destino}"
            valores = [
                cfg.get("nome") or "",
                cfg.get("tipo") or "",
                cfg.get("cliente") or "",
                destino,
                cfg.get("usuario") or "",
            ]
            for coluna, texto in enumerate(valores):
                item = QTableWidgetItem(str(texto))
                if coluna == 0:
                    item.setData(Qt.UserRole, cfg)
                    if cfg.get("padrao"):
                        item.setText(f"{texto}  (padrão)")
                self.tabela.setItem(linha, coluna, item)

        if self.tabela.rowCount() == 0:
            self.lbl_status.setText(
                "Nenhuma conexão cadastrada. Use “Nova…” para configurar o "
                "acesso ao banco agora, ou “Importar perfil…” para trazer as "
                "conexões de outra máquina.")
            return

        alvo = selecionar_id
        if alvo is None:
            alvo = next((c["id"] for c in conexoes if c.get("padrao")), None)
        if alvo is not None:
            for linha in range(self.tabela.rowCount()):
                cfg = self.tabela.item(linha, 0).data(Qt.UserRole)
                if cfg.get("id") == alvo:
                    self.tabela.selectRow(linha)
                    break
        else:
            self.tabela.selectRow(0)
        self.lbl_status.setText(
            f"{len(conexoes)} conexão(ões) disponível(is). "
            "Duplo clique ou “Usar esta conexão” para entrar.")

    def _selecionada(self):
        linha = self.tabela.currentRow()
        if linha < 0:
            return None
        item = self.tabela.item(linha, 0)
        return item.data(Qt.UserRole) if item else None

    # --- ações ---
    def _nova(self):
        dlg = ConexaoFormDialog(self, None, self._clientes_permitidos())
        if dlg.exec() == QDialog.Accepted and dlg.conexao_id:
            self._carregar(selecionar_id=dlg.conexao_id)
            self.lbl_status.setText("Conexão cadastrada. Teste antes de usar.")

    def _editar(self):
        cfg = self._selecionada()
        if not cfg:
            QMessageBox.information(self, "Editar conexão",
                                    "Selecione uma conexão na lista.")
            return
        dlg = ConexaoFormDialog(self, cfg, self._clientes_permitidos())
        if dlg.exec() == QDialog.Accepted and dlg.conexao_id:
            self._carregar(selecionar_id=dlg.conexao_id)
            self.lbl_status.setText("Conexão atualizada.")

    def _testar(self):
        cfg = self._selecionada()
        if not cfg:
            QMessageBox.information(self, "Testar conexão",
                                    "Selecione uma conexão na lista.")
            return
        self.lbl_status.setText("Testando conexão…")
        self.btn_testar.setEnabled(False)
        try:
            ok, mensagem = testar_conexao(cfg)
        finally:
            self.btn_testar.setEnabled(True)
        marca = "✓" if ok else "✗"
        self.lbl_status.setText(f"{marca} {mensagem.splitlines()[0]}")
        caixa = QMessageBox(self)
        caixa.setWindowTitle("Teste de conexão")
        caixa.setIcon(QMessageBox.Information if ok else QMessageBox.Warning)
        caixa.setText("Conexão OK." if ok else "Falha na conexão.")
        caixa.setDetailedText(mensagem)
        caixa.exec()

    def _excluir(self):
        cfg = self._selecionada()
        if not cfg:
            QMessageBox.information(self, "Excluir conexão",
                                    "Selecione uma conexão na lista.")
            return
        confirmacao = QMessageBox.question(
            self, "Excluir conexão",
            f"Excluir a conexão “{cfg.get('nome')}”?\n\n"
            "Os dados do banco não são afetados — apenas o cadastro.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if confirmacao != QMessageBox.Yes:
            return
        try:
            excluir_conexao(cfg["id"])
        except Exception as e:
            QMessageBox.critical(self, "Excluir conexão",
                                 f"Não foi possível excluir:\n{e}")
            return
        self._carregar()
        self.lbl_status.setText("Conexão excluída do cadastro.")

    # --- perfil portátil ---
    def _exportar(self):
        incluir_senha = QMessageBox.question(
            self, "Exportar perfil",
            "Incluir as senhas no arquivo exportado?\n\n"
            "Sem senha: o arquivo é seguro para versionar em git.\n"
            "Com senha: o arquivo fica legível — guarde com cuidado.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        guardar_senha = incluir_senha == QMessageBox.Yes

        dados = []
        for cfg in listar_conexoes():
            item = {
                "nome": cfg.get("nome"),
                "cliente": cfg.get("cliente"),
                "tipo": cfg.get("tipo"),
                "host": cfg.get("host"),
                "porta": cfg.get("porta"),
                "banco": cfg.get("banco"),
                "usuario": cfg.get("usuario"),
                "driver": cfg.get("driver"),
                "padrao": bool(cfg.get("padrao")),
                "cliente_nome": None,
            }
            for cliente in listar_clientes():
                if cliente["id"] == cfg.get("cliente_id"):
                    item["cliente_nome"] = cliente["nome"]
                    break
            if guardar_senha:
                item["senha"] = _ler_senha(cfg)
            dados.append(item)

        perfil = {
            "versao": VERSAO_PERFIL,
            "gerado_em": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "maquina": str(BASE_DIR),
            "conexoes": dados,
        }
        caminho, _ = QFileDialog.getSaveFileName(
            self, "Exportar perfil de conexões",
            str(BASE_DIR / "perfil_conexoes.json"),
            "Perfil de conexões (*.json)")
        if not caminho:
            return
        try:
            Path(caminho).write_text(
                json.dumps(perfil, indent=2, ensure_ascii=False),
                encoding="utf-8")
        except Exception as e:
            QMessageBox.critical(self, "Exportar perfil",
                                 f"Não foi possível gravar:\n{e}")
            return
        self.lbl_status.setText(f"Perfil exportado: {caminho}")

    def _importar(self):
        caminho, _ = QFileDialog.getOpenFileName(
            self, "Importar perfil de conexões", str(BASE_DIR),
            "Perfil de conexões (*.json)")
        if not caminho:
            return
        try:
            perfil = json.loads(Path(caminho).read_text(encoding="utf-8"))
        except Exception as e:
            QMessageBox.critical(self, "Importar perfil",
                                 f"Arquivo inválido:\n{e}")
            return

        conexoes = perfil.get("conexoes") or []
        if not conexoes:
            QMessageBox.warning(self, "Importar perfil",
                                "O arquivo não contém conexões.")
            return

        mapa_clientes = {c["nome"]: c["id"] for c in listar_clientes()}
        existentes = {c["nome"] for c in listar_conexoes()}
        criadas, ignoradas = 0, 0
        for item in conexoes:
            nome = item.get("nome")
            if not nome or nome in existentes:
                ignoradas += 1
                continue
            dados = {
                "nome": nome,
                "cliente": item.get("cliente") or nome,
                "tipo": item.get("tipo") or "sqlserver",
                "host": item.get("host") or "",
                "porta": item.get("porta") or 1433,
                "banco": item.get("banco") or "",
                "usuario": item.get("usuario") or "",
                "senha": item.get("senha") or "",
                "driver": item.get("driver") or "ODBC Driver 18 for SQL Server",
                "cliente_id": mapa_clientes.get(item.get("cliente_nome")),
                "padrao": bool(item.get("padrao")),
            }
            try:
                salvar_conexao(dados)
                criadas += 1
            except Exception:
                ignoradas += 1

        self._carregar()
        self.lbl_status.setText(
            f"Importação concluída: {criadas} criada(s), "
            f"{ignoradas} ignorada(s) por já existirem ou estarem inválidas.")

    # --- finalização ---
    def _usar_selecionada(self):
        cfg = self._selecionada()
        if not cfg:
            QMessageBox.information(
                self, "Conexão",
                "Selecione uma conexão ou use “Nova…” para configurar.")
            return
        self.usar_temporario = False
        self.conexao_escolhida = cfg
        self.accept()

    def _usar_temporario(self):
        self.usar_temporario = True
        self.conexao_escolhida = None
        self.accept()
