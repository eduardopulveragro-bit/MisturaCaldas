"""Flask app — interface web na porta 3002."""
from datetime import datetime, timezone
import re
import json as _json
import logging
import os
import time
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, render_template, request, jsonify, Response, redirect, url_for, session
from flask_login import LoginManager, UserMixin, login_required, login_user, logout_user, current_user

_ENV_PATH = Path(__file__).parent / ".env"
load_dotenv(_ENV_PATH, override=True)

from src.parser import extrair_itens
from src.ordenacao import ordenar_itens
from src.operacao import extrair_operacao, calcular_totais_tanque, soma_doses_sem_base, ler_velocidade
from src.alertas_incompatibilidade import verificar_incompatibilidades
from src import assinatura as assinatura_mod
from src import redefinir_senha as senha_mod
from src import clientes as clientes_mod
from src import usuarios as usuarios_mod
from src import historico as historico_mod
from src import sugestoes as sugestoes_mod

_handlers = [logging.StreamHandler()]
if os.path.isdir("logs"):
    _handlers.append(logging.FileHandler("logs/app.log", encoding="utf-8"))
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=_handlers,
)
logger = logging.getLogger(__name__)

app = Flask(__name__)
_secret = os.environ.get("SECRET_KEY", "")
if not _secret:
    logger.warning("SECRET_KEY não definida — usando chave insegura. Defina SECRET_KEY em produção.")
    _secret = "dev-secret-troque-em-producao"
app.secret_key = _secret

login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = ""

# Rate limiting simples em memória: 15 req/min por usuário em /processar
_RATE_LIMIT_MAX = 15
_RATE_LIMIT_JANELA = 60  # segundos
_rate_hits: dict = defaultdict(list)


def _verificar_rate_limit(user_id: str) -> bool:
    agora = time.time()
    hits = _rate_hits[user_id]
    _rate_hits[user_id] = [t for t in hits if agora - t < _RATE_LIMIT_JANELA]
    if len(_rate_hits[user_id]) >= _RATE_LIMIT_MAX:
        return False
    _rate_hits[user_id].append(agora)
    return True


class User(UserMixin):
    def __init__(self, data: dict):
        self.id = data["id"]
        self.email = data["email"]
        self.nome = data.get("nome", "")
        self.admin = data.get("admin", False)
        self.tipo = data.get("tipo", "produtor")
        self.onboarding_completo = data.get("onboarding_completo", False)
        self.termos_versao = data.get("termos_versao")
        self.assinatura_status = data.get("assinatura_status")
        self.assinatura_expira_em = data.get("assinatura_expira_em")


@login_manager.user_loader
def carregar_usuario(user_id: str):
    data = usuarios_mod.buscar_por_id(user_id)
    return User(data) if data else None


@app.before_request
def redirecionar_dominio_antigo():
    host = request.host or ""
    if "mistura-caldas" in host:
        nova_url = request.url.replace(host, "fieldmix.vercel.app", 1)
        return redirect(nova_url, 301)


@login_manager.unauthorized_handler
def nao_autorizado():
    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"erro": "Sessão expirada. Faça login novamente.", "redirect": "/login"}), 401
    return redirect(url_for("login"))


_SKIP_ONBOARDING = {
    "login", "logout", "cadastro", "setup",
    "onboarding", "onboarding_equipamentos",
    "static", "favicon", "webhook",
    "init_db", "init_db_historico", "migrate_db", "migrate_db_historico",
    "historico", "api_historico_listar", "api_historico_criar", "api_historico_excluir",
    "admin_usuarios", "admin_criar_usuario", "admin_toggle_usuario", "admin_excluir_usuario", "admin_historico",
    "admin_sugestoes", "admin_sugestoes_aprovar", "admin_sugestoes_rejeitar", "init_db_sugestoes",
}


_LIVRES_SEM_ASSINATURA = {
    "login", "logout", "cadastro", "setup", "static", "favicon", "webhook", "webhook_pagamento",
    "termos", "privacidade", "assinatura", "assinatura_iniciar", "aceitar_termos", "esqueci_senha", "redefinir_senha",
    "init_db", "migrate_db", "migrate_db_historico", "init_db_historico", "init_db_sugestoes",
}


@app.before_request
def verificar_assinatura():
    """Com PAGAMENTO_ATIVO ligado: termos em dia e assinatura vigente, senão vai para a tela certa. Desligado, não faz nada."""
    if not assinatura_mod.pagamento_ativo() or not request.endpoint:
        return None
    ep = request.endpoint
    if ep in _LIVRES_SEM_ASSINATURA or ep.startswith("static") or not current_user.is_authenticated:
        return None
    usuario = vars(current_user)
    if current_user.admin:
        return None
    if not assinatura_mod.termos_em_dia(usuario):
        return redirect(url_for("aceitar_termos"))
    if not assinatura_mod.tem_acesso(usuario):
        if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.path.startswith("/api/"):
            return jsonify({"erro": "Assinatura necessária.", "redirect": "/assinatura"}), 402
        return redirect(url_for("assinatura"))
    return None


@app.before_request
def verificar_onboarding():
    if not request.endpoint:
        return None
    ep = request.endpoint
    if ep in _SKIP_ONBOARDING or ep.startswith("static"):
        return None
    if (current_user.is_authenticated
            and not current_user.onboarding_completo
            and not session.get("onboarding_done")):
        return redirect(url_for("onboarding"))


@app.route("/favicon.ico")
def favicon():
    return Response(status=204)


# ── Auth ─────────────────────────────────────────────────────────────────────

@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("index"))
    if usuarios_mod.contar() == 0:
        return redirect(url_for("setup"))
    erro = None
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        senha = request.form.get("senha", "")
        usuario = usuarios_mod.verificar_senha(email, senha)
        if usuario:
            login_user(User(usuario), remember=True)
            if assinatura_mod.pagamento_ativo() and not usuario.get("admin"):
                if not assinatura_mod.termos_em_dia(usuario):
                    return redirect(url_for("aceitar_termos"))
                if not assinatura_mod.tem_acesso(usuario):
                    return redirect(url_for("assinatura"))
            return redirect(url_for("index"))
        erro = "Email ou senha incorretos."
    aviso = "Senha alterada. Entre com a nova senha." if request.args.get("senha") == "ok" else None
    return render_template("login.html", erro=erro, aviso=aviso)


@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))


@app.route("/init-db")
@login_required
def init_db():
    """Cria a tabela usuarios no Supabase. Visitar uma vez após o deploy."""
    if not current_user.admin:
        return jsonify({"erro": "Acesso negado"}), 403
    resultado = usuarios_mod.criar_tabela()
    if resultado["status"] == 200:
        return jsonify({"ok": True, "msg": "Tabela usuarios criada com sucesso."})
    return jsonify({"ok": False, "status": resultado["status"], "detalhe": resultado["body"]}), 500


@app.route("/migrate-db")
@login_required
def migrate_db():
    """Adiciona colunas tipo/onboarding_completo se não existirem. Idempotente."""
    if not current_user.admin:
        return jsonify({"erro": "Acesso negado"}), 403
    resultado = usuarios_mod.migrar_tabela()
    if resultado["status"] in (200, 201, 204):
        return jsonify({"ok": True, "msg": "Migração aplicada (ou já estava atualizada)."})
    return jsonify({"ok": False, "status": resultado["status"], "detalhe": resultado["body"]}), 500


@app.route("/migrate-db-historico")
@login_required
def migrate_db_historico():
    """Adiciona colunas ausentes em historico_caldas. Idempotente."""
    if not current_user.admin:
        return jsonify({"erro": "Acesso negado"}), 403
    resultado = historico_mod.migrar_tabela()
    if resultado["status"] in (200, 201, 204):
        return jsonify({"ok": True, "msg": "Migração historico_caldas aplicada."})
    return jsonify({"ok": False, "status": resultado["status"], "detalhe": resultado["body"]}), 500


@app.route("/init-db-historico")
@login_required
def init_db_historico():
    """Cria a tabela historico_caldas no Supabase. Visitar uma vez após o deploy."""
    if not current_user.admin:
        return jsonify({"erro": "Acesso negado"}), 403
    resultado = historico_mod.criar_tabela()
    if resultado["status"] in (200, 201, 204):
        return jsonify({"ok": True, "msg": "Tabela historico_caldas criada com sucesso."})
    return jsonify({"ok": False, "status": resultado["status"], "detalhe": resultado["body"]}), 500


@app.route("/cadastro", methods=["GET", "POST"])
def cadastro():
    if current_user.is_authenticated:
        return redirect(url_for("index"))
    if usuarios_mod.contar() == 0:
        return redirect(url_for("setup"))
    erro = None
    if request.method == "POST":
        nome = request.form.get("nome", "").strip()
        email = request.form.get("email", "").strip()
        senha = request.form.get("senha", "")
        telefone = request.form.get("telefone", "").strip()
        if not nome or not email or not senha:
            erro = "Preencha todos os campos."
        elif len(senha) < 6:
            erro = "Senha deve ter no mínimo 6 caracteres."
        elif request.form.get("aceito_termos") != "on":
            erro = "Para criar a conta é preciso aceitar os Termos de Uso e a Política de Privacidade."
        else:
            try:
                extras = {
                    "termos_versao": assinatura_mod.TERMOS_VERSAO,
                    "termos_aceitos_em": datetime.now(timezone.utc).isoformat(),
                    **assinatura_mod.estado_inicial_cadastro(),
                }
                u = usuarios_mod.criar(email, nome, senha, admin=False, telefone=telefone, extras=extras)
                login_user(User(u), remember=True)
                if assinatura_mod.pagamento_ativo():
                    return redirect(url_for("assinatura"))
                return redirect(url_for("onboarding"))
            except Exception as e:
                logger.exception("Erro ao criar usuário: %s", e)
                if "duplicate" in str(e).lower() or "unique" in str(e).lower():
                    erro = "Este email já está cadastrado."
                else:
                    erro = "Erro ao criar conta. Tente novamente."
    return render_template("cadastro.html", erro=erro)


@app.route("/setup", methods=["GET", "POST"])
def setup():
    if usuarios_mod.contar() > 0:
        return redirect(url_for("login"))
    erro = None
    if request.method == "POST":
        nome = request.form.get("nome", "").strip()
        email = request.form.get("email", "").strip()
        senha = request.form.get("senha", "")
        if not nome or not email or not senha:
            erro = "Preencha todos os campos."
        elif len(senha) < 6:
            erro = "Senha deve ter no mínimo 6 caracteres."
        else:
            try:
                u = usuarios_mod.criar(email, nome, senha, admin=True)
                login_user(User(u), remember=True)
                return redirect(url_for("onboarding"))
            except Exception as e:
                logger.exception("Erro ao criar primeiro admin: %s", e)
                erro = "Erro ao criar usuário. Verifique as configurações do Supabase."
    return render_template("setup.html", erro=erro)


# ── Esqueci a senha ──────────────────────────────────────────────────────────

def _telefone_confere(guardado, digitado) -> bool:
    """Compara só os números (ignora máscara, +55 e o 9 a mais do celular)."""
    def norm(t):
        d = re.sub(r"\D", "", str(t or ""))
        return d[2:] if len(d) > 11 and d.startswith("55") else d
    a, b = norm(guardado), norm(digitado)
    if len(a) < 10 or len(b) < 10:
        return False
    return a == b or (a[:2] == b[:2] and a[-8:] == b[-8:])


@app.route("/esqueci-senha", methods=["GET", "POST"])
def esqueci_senha():
    """Nova senha dentro do app: confirma e-mail + telefone/WhatsApp do cadastro e já troca a senha."""
    if current_user.is_authenticated:
        return redirect(url_for("index"))
    erro = None
    por_email = senha_mod.email_configurado()
    if request.method == "POST" and por_email:
        # caminho principal: link de uso único enviado ao e-mail da conta; a resposta é a mesma exista a conta ou não
        email = request.form.get("email", "").strip().lower()
        ip = request.headers.get("x-forwarded-for", request.remote_addr or "").split(",")[0].strip()
        if not email or "@" not in email:
            erro = "Informe o e-mail da sua conta."
        elif not (senha_mod.pode_pedir("email:" + email) and senha_mod.pode_pedir("ip:" + ip, limite=15)):
            erro = "Muitos pedidos seguidos. Tente de novo em alguns minutos."
        else:
            try:
                usuario = usuarios_mod.buscar_por_email(email)
                if usuario and usuario.get("ativo", True):
                    link = url_for("redefinir_senha", token=senha_mod.gerar_token(usuario, app.secret_key), _external=True)
                    senha_mod.enviar_email(
                        usuario["email"], "FieldMix — criar nova senha",
                        f"Olá, {usuario.get('nome') or ''}!\n\nPara criar uma nova senha no FieldMix, abra o link abaixo "
                        f"(vale por 1 hora e funciona uma única vez):\n\n{link}\n\n"
                        "Se você não pediu isso, ignore este e-mail: sua senha continua a mesma.",
                    )
            except Exception as e:
                logger.exception("esqueci-senha: %s", e)
            return render_template("esqueci_senha.html", modo="enviado", erro=None, whatsapp=None)
    elif request.method == "POST":
        # enquanto o envio de e-mail não estiver configurado: confirma e-mail + telefone do cadastro
        email = request.form.get("email", "").strip().lower()
        telefone = request.form.get("telefone", "").strip()
        nova = request.form.get("senha", "")
        confirma = request.form.get("confirma", "")
        ip = request.headers.get("x-forwarded-for", request.remote_addr or "").split(",")[0].strip()
        if not email or not telefone or not nova:
            erro = "Preencha o e-mail, o telefone e a nova senha."
        elif not (senha_mod.pode_pedir("email:" + email) and senha_mod.pode_pedir("ip:" + ip, limite=15)):
            erro = "Muitas tentativas seguidas. Tente de novo em alguns minutos."
        elif len(nova) < 6:
            erro = "A nova senha deve ter no mínimo 6 caracteres."
        elif nova != confirma:
            erro = "As senhas não são iguais."
        else:
            usuario = None
            try:
                usuario = usuarios_mod.buscar_por_email(email)
            except Exception as e:
                logger.exception("esqueci-senha: %s", e)
            if (usuario and usuario.get("ativo", True) and _telefone_confere(usuario.get("telefone"), telefone)
                    and usuarios_mod.atualizar_senha(usuario["id"], nova)):
                return redirect(url_for("login", senha="ok"))
            erro = ("Não conseguimos confirmar os dados. Confira o e-mail e o telefone cadastrados. "
                    "Se não tiver telefone cadastrado ou não lembrar, fale com o suporte.")
    return render_template("esqueci_senha.html", modo="email" if por_email else "telefone", erro=erro,
                           whatsapp=assinatura_mod.dados_empresa().get("whatsapp"))


@app.route("/redefinir-senha/<token>", methods=["GET", "POST"])
def redefinir_senha(token):
    dados = senha_mod.ler_token(token, app.secret_key)
    usuario = usuarios_mod.buscar_por_id(dados["uid"]) if dados else None
    if not senha_mod.token_vale_para(usuario, dados):
        return render_template("redefinir_senha.html", invalido=True, erro=None, token=token), 400
    erro = None
    if request.method == "POST":
        nova = request.form.get("senha", "")
        confirma = request.form.get("confirma", "")
        if len(nova) < 6:
            erro = "A senha deve ter no mínimo 6 caracteres."
        elif nova != confirma:
            erro = "As senhas não são iguais."
        elif usuarios_mod.atualizar_senha(usuario["id"], nova):
            return redirect(url_for("login", senha="ok"))
        else:
            erro = "Não foi possível salvar a nova senha. Tente de novo."
    return render_template("redefinir_senha.html", invalido=False, erro=erro, token=token)


@app.route("/admin/usuarios/<user_id>/link-senha", methods=["POST"])
@login_required
def admin_link_senha(user_id):
    """Gera um link de nova senha para o administrador enviar ao usuário (ex.: pelo WhatsApp)."""
    if not current_user.admin:
        return jsonify({"erro": "Acesso negado"}), 403
    usuario = usuarios_mod.buscar_por_id(user_id)
    if not usuario:
        return jsonify({"erro": "Usuário não encontrado"}), 404
    token = senha_mod.gerar_token(usuario, app.secret_key)
    return jsonify({"link": url_for("redefinir_senha", token=token, _external=True), "validade_minutos": 60})


# ── Termos, assinatura e pagamento (desligado por padrão: PAGAMENTO_ATIVO) ───

@app.route("/termos")
def termos():
    return render_template("legal.html", titulo="Termos de Uso", conteudo="legal/termos.html",
                           versao=assinatura_mod.TERMOS_VERSAO, empresa=assinatura_mod.dados_empresa())


@app.route("/privacidade")
def privacidade():
    return render_template("legal.html", titulo="Política de Privacidade", conteudo="legal/privacidade.html",
                           versao=assinatura_mod.TERMOS_VERSAO, empresa=assinatura_mod.dados_empresa())


@app.route("/aceitar-termos", methods=["GET", "POST"])
@login_required
def aceitar_termos():
    """Quem já tem conta e ainda não aceitou a versão atual dos termos (ou conta antiga)."""
    erro = None
    if request.method == "POST":
        if request.form.get("aceito_termos") == "on":
            usuarios_mod.atualizar(current_user.id, {
                "termos_versao": assinatura_mod.TERMOS_VERSAO,
                "termos_aceitos_em": datetime.now(timezone.utc).isoformat(),
            })
            current_user.termos_versao = assinatura_mod.TERMOS_VERSAO
            return redirect(url_for("index"))
        erro = "Para continuar é preciso aceitar os Termos de Uso e a Política de Privacidade."
    return render_template("aceitar_termos.html", erro=erro)


@app.route("/assinatura")
@login_required
def assinatura():
    return render_template("assinatura.html", planos=assinatura_mod.PLANOS, empresa=assinatura_mod.dados_empresa(),
                           status=getattr(current_user, "assinatura_status", None),
                           ativa=assinatura_mod.tem_acesso(vars(current_user)),
                           aviso=request.args.get("aviso"))


@app.route("/assinatura/iniciar", methods=["POST"])
@login_required
def assinatura_iniciar():
    plano = request.form.get("plano", "")
    if plano not in {p["id"] for p in assinatura_mod.PLANOS}:
        return redirect(url_for("assinatura"))
    link = assinatura_mod.criar_checkout(vars(current_user), plano)
    if link:
        return redirect(link)
    return redirect(url_for("assinatura", aviso="em_breve"))


@app.route("/webhook/pagamento", methods=["POST"])
def webhook_pagamento():
    """Receberá o aviso do provedor de pagamento (assinatura paga, cancelada, atrasada). Ainda sem provedor."""
    return jsonify({"erro": "Pagamento ainda não configurado."}), 501


# ── Onboarding ───────────────────────────────────────────────────────────────

@app.route("/onboarding", methods=["GET", "POST"])
@login_required
def onboarding():
    if current_user.onboarding_completo and not session.get("onboarding_tipo"):
        return redirect(url_for("index"))
    if request.method == "POST":
        tipo = request.form.get("tipo")
        if tipo not in ("produtor", "consultor"):
            return render_template("onboarding_tipo.html", erro="Escolha um tipo.")
        session["onboarding_tipo"] = tipo
        return redirect(url_for("onboarding_equipamentos"))
    return render_template("onboarding_tipo.html")


@app.route("/onboarding/equipamentos", methods=["GET", "POST"])
@login_required
def onboarding_equipamentos():
    if current_user.onboarding_completo and not session.get("onboarding_tipo"):
        return redirect(url_for("index"))
    if request.method == "POST":
        tipo = session.pop("onboarding_tipo", "produtor")

        fazendas_raw = request.form.get("fazendas_json")
        if fazendas_raw:
            # Fluxo consultor: múltiplas fazendas
            try:
                fazendas = _json.loads(fazendas_raw)
            except _json.JSONDecodeError:
                fazendas = []
            usuarios_mod.atualizar_onboarding(current_user.id, tipo, {"fazendas": fazendas})
            for fazenda in fazendas:
                nome_fazenda = (fazenda.get("nome") or "").strip()
                pulverizadores = fazenda.get("pulverizadores") or []
                for i, pulv in enumerate(pulverizadores):
                    modelo = (pulv.get("nome") or pulv.get("modelo") or "").strip()
                    if not modelo and not nome_fazenda:
                        continue
                    if nome_fazenda and len(pulverizadores) == 1:
                        nome_cliente = nome_fazenda
                    elif nome_fazenda:
                        nome_cliente = f"{nome_fazenda} — {modelo}" if modelo else f"{nome_fazenda} {i+1}"
                    else:
                        nome_cliente = modelo
                    try:
                        clientes_mod.criar({
                            "nome": nome_cliente,
                            "usuario_id": current_user.id,
                            "equipamentos": [{
                                "modelo": modelo,
                                "volume_tanque_L": pulv.get("volume_tanque_L"),
                                "pontas": pulv.get("pontas") or [],
                                "calibracao": "",
                            }],
                            "configs": [{"descricao": "Padrão", "vazao_L_ha": pulv.get("vazao_L_ha"), "area_tanque_ha": pulv.get("area_tanque_ha")}]
                                     if pulv.get("vazao_L_ha") else [],
                        })
                    except Exception as e:
                        logger.warning("Onboarding: erro ao criar cliente '%s': %s", nome_cliente, e)
        else:
            # Fluxo produtor: fazenda única + pulverizadores
            try:
                pulverizadores = _json.loads(request.form.get("pulverizadores_json", "[]"))
            except _json.JSONDecodeError:
                pulverizadores = []
            try:
                talhoes = _json.loads(request.form.get("talhoes_json", "[]"))
            except _json.JSONDecodeError:
                talhoes = []
            usuarios_mod.atualizar_onboarding(current_user.id, tipo, {"pulverizadores": pulverizadores, "talhoes": talhoes})
            nome_fazenda = request.form.get("nome_fazenda", "").strip()
            for i, pulv in enumerate(pulverizadores):
                modelo = (pulv.get("nome") or pulv.get("modelo") or "").strip()
                if not modelo and not nome_fazenda:
                    continue
                if nome_fazenda and len(pulverizadores) == 1:
                    nome_cliente = nome_fazenda
                elif nome_fazenda:
                    nome_cliente = f"{nome_fazenda} — {modelo}" if modelo else f"{nome_fazenda} {i+1}"
                else:
                    nome_cliente = modelo
                try:
                    clientes_mod.criar({
                        "nome": nome_cliente,
                        "usuario_id": current_user.id,
                        "equipamentos": [{
                            "modelo": modelo,
                            "volume_tanque_L": pulv.get("volume_tanque_L"),
                            "pontas": pulv.get("pontas") or [],
                            "calibracao": "",
                        }],
                        "configs": [{"descricao": "Padrão", "vazao_L_ha": pulv.get("vazao_L_ha"), "area_tanque_ha": pulv.get("area_tanque_ha")}]
                                 if pulv.get("vazao_L_ha") else [],
                    })
                except Exception as e:
                    logger.warning("Onboarding: erro ao criar cliente '%s': %s", nome_cliente, e)
        session["onboarding_done"] = True
        return redirect(url_for("index"))
    tipo_onboarding = session.get("onboarding_tipo", current_user.tipo)
    return render_template("onboarding_equipamentos.html", tipo_onboarding=tipo_onboarding)


# ── App principal ─────────────────────────────────────────────────────────────

@app.route("/")
@login_required
def index():
    return render_template("index.html")


# ── Admin usuários ────────────────────────────────────────────────────────────

def _telefone_para_exibir(telefone) -> tuple:
    """('(55) 9 9999-9999', 'https://wa.me/5555999999999') a partir do que foi digitado; ('', None) se não houver número."""
    import re as _re
    d = _re.sub(r"\D", "", str(telefone or ""))
    if len(d) > 11 and d.startswith("55"):
        d = d[2:]
    if len(d) not in (10, 11):
        return (str(telefone or "").strip(), None)
    if len(d) == 11:
        fmt = f"({d[:2]}) {d[2]} {d[3:7]}-{d[7:]}"
    else:
        fmt = f"({d[:2]}) {d[2:6]}-{d[6:]}"
    return (fmt, f"https://wa.me/55{d}")


@app.route("/admin/usuarios")
@login_required
def admin_usuarios():
    if not current_user.admin:
        return redirect(url_for("index"))
    usuarios = usuarios_mod.listar()
    contagem_caldas = historico_mod.contar_todos()
    for u in usuarios:
        u["telefone_fmt"], u["whatsapp_link"] = _telefone_para_exibir(u.get("telefone"))
        u["num_caldas"] = contagem_caldas.get(u["id"], 0)
    return render_template("admin_usuarios.html", usuarios=usuarios)


@app.route("/admin/usuarios/<user_id>/caldas")
@login_required
def admin_usuario_caldas(user_id):
    """Trecho HTML com as caldas de um usuário, aberto dentro da linha dele na lista de usuários."""
    if not current_user.admin:
        return "Acesso negado", 403
    if not usuarios_mod.buscar_por_id(user_id):
        return "Usuário não encontrado", 404
    registros = historico_mod.listar_do_usuario(user_id)
    frequencia: dict = {}
    for r in registros:
        r.update({f"_{k}": v for k, v in _quando_brasilia(r.get("criado_em"), r.get("data_aplicacao")).items()})
        for p in (r.get("produtos") or []):
            nome = (p.get("produto") or "").strip()
            if nome:
                frequencia[nome] = frequencia.get(nome, 0) + 1
    registros.sort(key=lambda r: (r["_dia_iso"], r["_hora"]), reverse=True)
    produtos = sorted(frequencia.items(), key=lambda x: x[1], reverse=True)
    return render_template("_caldas_usuario.html", registros=registros, produtos=produtos)


@app.route("/admin/usuarios/criar", methods=["POST"])
@login_required
def admin_criar_usuario():
    if not current_user.admin:
        return jsonify({"erro": "Acesso negado"}), 403
    nome = request.form.get("nome", "").strip()
    email = request.form.get("email", "").strip()
    senha = request.form.get("senha", "")
    admin = request.form.get("admin") == "on"
    if nome and email and senha:
        try:
            usuarios_mod.criar(email, nome, senha, admin=admin)
        except Exception as e:
            logger.error("Erro ao criar usuário: %s", e)
    return redirect(url_for("admin_usuarios"))


@app.route("/admin/usuarios/<user_id>/toggle", methods=["POST"])
@login_required
def admin_toggle_usuario(user_id):
    if not current_user.admin:
        return jsonify({"erro": "Acesso negado"}), 403
    if user_id == current_user.id:
        return redirect(url_for("admin_usuarios"))
    usuario = usuarios_mod.buscar_por_id(user_id)
    if usuario:
        usuarios_mod.atualizar_ativo(user_id, not usuario.get("ativo", True))
    return redirect(url_for("admin_usuarios"))


@app.route("/admin/usuarios/<user_id>/excluir", methods=["POST"])
@login_required
def admin_excluir_usuario(user_id):
    if not current_user.admin:
        return jsonify({"erro": "Acesso negado"}), 403
    if user_id == current_user.id:
        return redirect(url_for("admin_usuarios"))
    usuario = usuarios_mod.buscar_por_id(user_id)
    if usuario and not usuario.get("ativo", True):
        usuarios_mod.excluir(user_id)
    return redirect(url_for("admin_usuarios"))


_RE_DATA_HORA = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:[.,](\d+))?)?)?\s*(Z|[+-]\d{2}(?::?\d{2})?)?$"
)


def _quando_brasilia(criado_em, data_aplicacao=None):
    """Quando a calda foi feita, no horário de Brasília (UTC-3, sem horário de verão).
    Usa criado_em (com hora); se estiver vazio ou ilegível, cai para data_aplicacao (só a data).
    Devolve dict: quando 'dd/mm/aaaa', hora 'hh:mm' ('' se só há a data), rel 'hoje/ontem/há N dias',
    dias (de calendário até hoje; 99999 sem data), dia_iso 'aaaa-mm-dd' ('' sem data)."""
    from datetime import datetime, timezone, timedelta
    fuso = timezone(timedelta(hours=-3))
    hoje = datetime.now(fuso).date()
    vazio = {"quando": "—", "hora": "", "rel": "", "dias": 99999, "dia_iso": ""}

    def com_data(d, hora=""):
        dias = (hoje - d).days
        rel = "hoje" if dias == 0 else "ontem" if dias == 1 else f"há {dias} dias" if dias > 1 else ""
        return {"quando": d.strftime("%d/%m/%Y"), "hora": hora, "rel": rel, "dias": max(dias, 0), "dia_iso": d.isoformat()}

    m = _RE_DATA_HORA.match(str(criado_em or "").strip())
    if m and m.group(4):  # tem horário: converte para Brasília
        ano, mes, dia, hh, mm, ss, frac, tz = m.groups()
        try:
            dt = datetime(int(ano), int(mes), int(dia), int(hh), int(mm), int(ss or 0), tzinfo=timezone.utc)
            if tz and tz != "Z":
                sinal = -1 if tz[0] == "-" else 1
                dig = tz[1:].replace(":", "")
                dt = dt - sinal * timedelta(hours=int(dig[:2]), minutes=int(dig[2:4] or 0))
            local = dt.astimezone(fuso)
            return com_data(local.date(), local.strftime("%H:%M"))
        except ValueError:
            pass
    m = _RE_DATA_HORA.match(str(data_aplicacao or "").strip())
    if m:
        try:
            return com_data(datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).date())
        except ValueError:
            pass
    return vazio


@app.route("/admin/historico")
@login_required
def admin_historico():
    if not current_user.admin:
        return redirect(url_for("index"))
    from datetime import datetime, timezone
    registros = historico_mod.listar_todos(limit=1000)
    todos_usuarios = usuarios_mod.listar()
    usuarios_map = {u["id"]: u["nome"] for u in todos_usuarios}
    for r in registros:
        r["_usuario_nome"] = usuarios_map.get(r.get("usuario_id"), "—")
        q = _quando_brasilia(r.get("criado_em"), r.get("data_aplicacao"))
        r["_quando"], r["_hora"], r["_rel"], r["_dias"], r["_dia_iso"] = q["quando"], q["hora"], q["rel"], q["dias"], q["dia_iso"]
    # mais nova primeiro: dia e, dentro do dia, o horário (caldas sem horário ficam depois das com horário)
    registros.sort(key=lambda r: (r["_dia_iso"], r["_hora"]), reverse=True)
    # última atividade e contagem por usuário (uma passagem)
    ultima: dict = {}
    caldas_por_usuario: dict = {}
    for r in registros:
        uid = r.get("usuario_id")
        if not uid:
            continue
        caldas_por_usuario[uid] = caldas_por_usuario.get(uid, 0) + 1
        ts = r.get("_dia_iso") or ""
        if ts and (uid not in ultima or ts > ultima[uid]):
            ultima[uid] = ts
    agora = datetime.now(timezone.utc).date()
    atividade_usuarios = []
    for u in todos_usuarios:
        if u.get("admin"):
            continue
        ts = ultima.get(u["id"])
        if ts:
            dias = (agora - datetime.strptime(ts, "%Y-%m-%d").date()).days
        else:
            dias = None
        fmt, wa = _telefone_para_exibir(u.get("telefone"))
        atividade_usuarios.append({
            "id": u["id"],
            "telefone_fmt": fmt,
            "whatsapp_link": wa,
            "nome": u["nome"],
            "ultima_calda": ts,
            "dias_sem_calda": dias,
            "num_caldas": caldas_por_usuario.get(u["id"], 0),
        })
    atividade_usuarios.sort(key=lambda x: (x["dias_sem_calda"] is None, x["dias_sem_calda"] or 9999))
    ativos_30d = sum(1 for u in atividade_usuarios if u["dias_sem_calda"] is not None and u["dias_sem_calda"] <= 30)
    sem_atividade = sum(1 for u in atividade_usuarios if u["dias_sem_calda"] is None or u["dias_sem_calda"] > 30)
    total_ha = sum(r["area_ha"] for r in registros if r.get("area_ha"))
    return render_template(
        "admin_historico.html",
        registros=registros,
        atividade_usuarios=atividade_usuarios,
        ativos_30d=ativos_30d,
        sem_atividade=sem_atividade,
        total_ha=int(total_ha) if total_ha else 0,
    )


# ── Admin sugestões ───────────────────────────────────────────────────────────

@app.route("/admin/sugestoes")
@login_required
def admin_sugestoes():
    if not current_user.admin:
        return redirect(url_for("index"))
    pendentes = sugestoes_mod.listar_pendentes()
    usuarios_map = {u["id"]: u["nome"] for u in usuarios_mod.listar()}
    for s in pendentes:
        ids = s.get("usuario_ids") or []
        s["_usuarios_nomes"] = [usuarios_map.get(uid, uid[:8]) for uid in ids]
    return render_template("admin_sugestoes.html", sugestoes=pendentes)


@app.route("/admin/sugestoes/<sugestao_id>/aprovar", methods=["POST"])
@login_required
def admin_sugestoes_aprovar(sugestao_id):
    if not current_user.admin:
        return redirect(url_for("index"))
    nome = request.form.get("nome", "").strip()
    formulacao = request.form.get("formulacao", "").strip().upper()
    if nome and formulacao:
        from src.busca_produto import salvar_produto
        from src.ordenacao import _FORMULACAO_PARA_POSICAO, _FORM_ESPECIAL_POSICAO
        posicao = _FORMULACAO_PARA_POSICAO.get(formulacao) or _FORM_ESPECIAL_POSICAO.get(formulacao) or 999
        import csv as _csv
        from datetime import date as _date
        caminho = Path(__file__).parent / "data" / "produtos.csv"
        hoje = _date.today().strftime("%Y-%m-%d")
        try:
            ja_existe = False
            with open(caminho, encoding="utf-8", newline="") as _f:
                for _row in _csv.DictReader(_f):
                    if _row["nome"].lower().strip() == nome.lower().strip():
                        ja_existe = True
                        break
            if not ja_existe:
                with open(caminho, "a", encoding="utf-8", newline="") as _f:
                    _w = _csv.DictWriter(_f, fieldnames=["nome","nomes_alternativos","registro_mapa","formulacao","posicao","fonte","data_conferencia","principio_ativo"])
                    _w.writerow({"nome": nome, "nomes_alternativos": "", "registro_mapa": "", "formulacao": formulacao, "posicao": str(posicao), "fonte": f"aprovado pelo admin", "data_conferencia": hoje, "principio_ativo": ""})
        except OSError as _e:
            logger.warning("Erro ao salvar produto aprovado: %s", _e)
        sugestoes_mod.atualizar_status(sugestao_id, "aprovado")
    return redirect(url_for("admin_sugestoes"))


@app.route("/admin/sugestoes/<sugestao_id>/rejeitar", methods=["POST"])
@login_required
def admin_sugestoes_rejeitar(sugestao_id):
    if not current_user.admin:
        return redirect(url_for("index"))
    sugestoes_mod.atualizar_status(sugestao_id, "rejeitado")
    return redirect(url_for("admin_sugestoes"))


@app.route("/init-db-sugestoes")
@login_required
def init_db_sugestoes():
    if not current_user.admin:
        return jsonify({"erro": "Acesso negado"}), 403
    resultado = sugestoes_mod.criar_tabela()
    return jsonify(resultado)


# ── API ───────────────────────────────────────────────────────────────────────

@app.route("/processar", methods=["POST"])
@login_required
def processar():
    if not _verificar_rate_limit(current_user.id):
        return jsonify({"erro": "Muitas requisições. Aguarde um momento e tente novamente."}), 429

    mensagem = request.form.get("mensagem", "").strip()

    if not mensagem:
        return jsonify({"erro": "Mensagem vazia"}), 400

    if len(mensagem) > 4000:
        return jsonify({"erro": "Mensagem muito longa (máximo 4000 caracteres)"}), 400

    try:
        dados_extraidos = extrair_itens(mensagem)
    except EnvironmentError as e:
        return jsonify({"erro": str(e)}), 500
    except ValueError as e:
        return jsonify({"erro": str(e)}), 422

    itens = dados_extraidos["itens"]
    alertas = dados_extraidos["alertas"]

    if not itens:
        # Fallback: tratar cada linha como nome de produto (sem dose)
        import re as _re
        linhas = [l.strip() for l in _re.split(r'[\n,;]+', mensagem) if l.strip()]
        for linha in linhas:
            # ignora tokens que são só números ou muito curtos
            if len(linha) >= 2 and not _re.fullmatch(r'[\d.,\s]+', linha):
                itens.append({
                    "produto": linha,
                    "dose": None,
                    "unidade": None,
                    "base": None,
                    "formulacao": None,
                })

    if not itens:
        return jsonify({"erro": "Nenhum produto encontrado na mensagem"}), 422

    formulacoes_raw = request.form.get("formulacoes", "").strip()
    formulacoes_usuario = {}
    if formulacoes_raw:
        try:
            formulacoes_usuario = _json.loads(formulacoes_raw)
        except _json.JSONDecodeError:
            pass

    operacao = extrair_operacao(mensagem)

    form_vazao = request.form.get("vazao", "").strip()
    form_area = request.form.get("area", "").strip()
    # só valores reais e positivos: -5, nan, inf ou 1e9 gerariam totais absurdos ou JSON inválido
    for campo, texto, limite in (("vazao_L_ha", form_vazao, 5000), ("area_tanque_ha", form_area, 10000)):
        if texto:
            try:
                valor = float(texto.replace(",", "."))
            except ValueError:
                continue
            if 0 < valor <= limite:
                operacao[campo] = valor

    velocidade = ler_velocidade(request.form.get("velocidade", ""))
    if velocidade:
        operacao["velocidade_km_h"] = velocidade

    doses_por_tanque = request.form.get("doses_por_tanque") == "on"
    itens_ordenados = ordenar_itens(itens, formulacoes_usuario, por_tanque=doses_por_tanque,
                                    area_ha=operacao.get("area_tanque_ha"))

    # Registra sugestões: produtos onde o usuário selecionou a formulação manualmente
    for it in itens_ordenados:
        if it.get("fonte") == "formulação informada pelo usuário":
            try:
                sugestoes_mod.registrar(it["produto"], it.get("formulacao", ""), current_user.id)
            except Exception:
                pass

    # Sem base informada, dose que por hectare passaria da taxa de aplicação só pode ser dose por tanque
    soma_por_ha = None if doses_por_tanque else soma_doses_sem_base(itens_ordenados)
    inferido_por_tanque = bool(
        soma_por_ha and operacao.get("vazao_L_ha") and soma_por_ha > operacao["vazao_L_ha"]
    )
    for item in itens_ordenados:
        if doses_por_tanque:
            item["base"] = "tanque"
        elif not item.get("base"):
            item["base"] = "tanque" if inferido_por_tanque else "ha"

    area = operacao.get("area_tanque_ha")
    if area:
        calcular_totais_tanque(itens_ordenados, area)

    vazao = operacao.get("vazao_L_ha")
    alertas_incomp = verificar_incompatibilidades(itens_ordenados, vazao)
    if inferido_por_tanque:
        alertas_incomp.insert(0, {
            "nivel": "medio",
            "mensagem": (
                f"Doses lidas como POR TANQUE: por hectare a soma seria {soma_por_ha:g} L/ha, "
                f"acima da taxa de aplicação ({vazao:g} L/ha). Se na verdade são por hectare, confira a taxa."
            ),
        })

    # Guarda junto da calda os alertas mostrados, para o administrador ver o mesmo que o usuário viu
    if alertas_incomp:
        operacao["alertas_gerados"] = [a["mensagem"] for a in alertas_incomp]

    # Fazenda escolhida no formulário: só vale se pertencer ao usuário logado
    cliente_id_form = request.form.get("cliente_id", "").strip() or None
    if cliente_id_form:
        cliente_form = clientes_mod.buscar(cliente_id_form)
        if not cliente_form or (cliente_form.get("usuario_id") and cliente_form["usuario_id"] != current_user.id):
            cliente_id_form = None

    # Registrar a calda automaticamente. Se o formulário informa o registro da geração anterior
    # (mesma fazenda e talhão), atualiza esse registro em vez de criar outro.
    historico_id = None
    try:
        campos = {
            "usuario_id": current_user.id,
            "cliente_id": cliente_id_form,
            "talhao": request.form.get("talhao", "").strip()[:120],
            "mensagem_original": mensagem,
            "cultura": (operacao.get("cultura") or "").strip() or None,
            "vazao_L_ha": operacao.get("vazao_L_ha"),
            "area_ha": operacao.get("area_tanque_ha"),
            "produtos": [
                {
                    "produto": it["produto"],
                    "formulacao": it.get("formulacao", ""),
                    "dose": it.get("dose"),
                    "unidade": it.get("unidade", ""),
                    "base": it.get("base"),
                    "dose_tanque": it.get("dose_tanque"),
                    "dose_tanque_unidade": it.get("dose_tanque_unidade", ""),
                    "dose_ha_calculada": it.get("dose_ha_calculada"),
                    "dose_ha_unidade": it.get("dose_ha_unidade", ""),
                    "total_tanque": it.get("total_tanque"),
                    "total_unidade": it.get("total_unidade", ""),
                    "pendente": it.get("pendente", False),
                    "alerta": it.get("alerta_pendente", ""),
                    "alerta_prediluicao": it.get("alerta_prediluicao", ""),
                }
                for it in itens_ordenados
            ],
            "operacao": operacao if operacao else None,
        }
        registro = None
        historico_id_form = request.form.get("historico_id", "").strip()
        if historico_id_form:
            registro = historico_mod.atualizar(historico_id_form, current_user.id, campos)
        if not registro:
            registro = historico_mod.criar(campos)
        historico_id = (registro or {}).get("id")
    except Exception as e:
        logger.warning("auto-historico: %s", e)

    return jsonify({
        "historico_id": historico_id,
        "ordem": [
            {
                "posicao": it["posicao"],
                "produto": it["produto"],
                "formulacao": it.get("formulacao", "—"),
                "dose": it.get("dose", "—"),
                "unidade": it.get("unidade", "—"),
                "base": it.get("base", "—"),
                "alerta_prediluicao": it.get("alerta_prediluicao", ""),
                "total_tanque": it.get("total_tanque"),
                "total_unidade": it.get("total_unidade", ""),
                "dose_ha_calculada": it.get("dose_ha_calculada"),
                "dose_ha_unidade": it.get("dose_ha_unidade", ""),
                "pergunta": it.get("alerta_pendente", "") if it.get("formulacao") == "DESCONHECIDA" else "",
                # seguem junto para não se perderem quando a tela regrava o histórico (salvar ou reordenar)
                "pendente": it.get("pendente", False),
                "alerta": it.get("alerta_pendente", ""),
            }
            for it in itens_ordenados
        ],
        "alertas": alertas,
        "alertas_incompatibilidade": alertas_incomp,
        "operacao": operacao if operacao else None,
    })


@app.route("/reordenar", methods=["POST"])
@login_required
def reordenar():
    dados = request.json or {}
    itens = dados.get("itens", [])
    instrucao = (dados.get("instrucao") or "").strip()
    if not itens or not instrucao:
        return jsonify({"erro": "dados insuficientes"}), 400

    nomes = [it["produto"] for it in itens]
    lista = "\n".join(
        f"- {nome} ({it.get('formulacao') or '?'})"
        for nome, it in zip(nomes, itens)
    )
    prompt = (
        f"Você está reordenando produtos em uma calda de pulverização agrícola.\n\n"
        f"Lista atual:\n{lista}\n\n"
        f"Instrução: {instrucao}\n\n"
        f"Retorne SOMENTE JSON com a chave \"nomes\" contendo todos os {len(itens)} nomes de produtos na nova ordem.\n"
        f"Use exatamente os mesmos nomes da lista. Mova só o(s) produto(s) mencionado(s); mantenha os demais na mesma ordem relativa.\n"
        f'Exemplo: {{"nomes": ["Prod A", "Prod B", "Prod C"]}}'
    )
    try:
        from src.parser import _criar_cliente, _limpar_markdown
        cliente = _criar_cliente()
        resp = cliente.messages.create(
            model="claude-haiku-5-5",
            max_tokens=400,
            messages=[{"role": "user", "content": prompt}],
        )
        texto = ""
        for bloco in resp.content:
            if getattr(bloco, "type", None) == "text":
                texto = bloco.text.strip()
        texto = _limpar_markdown(texto)
        nomes_novos = _json.loads(texto).get("nomes", [])
        if len(nomes_novos) != len(itens):
            raise ValueError(f"nomes retornados={len(nomes_novos)} esperado={len(itens)}")
        # Mapeia nome → item original (case-insensitive, aceita correspondência parcial)
        nome_para_item = {n.lower(): it for n, it in zip(nomes, itens)}
        nova_lista = []
        usados = set()
        for nome_novo in nomes_novos:
            chave = nome_novo.lower()
            if chave not in nome_para_item:
                # Tenta match parcial
                match = next((k for k in nome_para_item if k.startswith(chave[:4]) and k not in usados), None)
                if not match:
                    raise ValueError(f"nome desconhecido: {nome_novo!r}")
                chave = match
            if chave in usados:
                raise ValueError(f"nome duplicado: {nome_novo!r}")
            usados.add(chave)
            nova_lista.append(nome_para_item[chave])
        # A calda já salva passa a mostrar a ordem nova (atualizar só mexe em registro do próprio usuário)
        if dados.get("historico_id"):
            try:
                historico_mod.atualizar(dados["historico_id"], current_user.id, {"produtos": nova_lista})
            except Exception as e:
                logger.warning("reordenar-historico: %s", e)
        return jsonify({"itens": nova_lista})
    except Exception as e:
        logger.warning("reordenar: %s", e)
        return jsonify({"erro": "Não consegui entender a instrução. Tente ser mais específico."}), 400


@app.route("/delta-t")
@login_required
def delta_t():
    return render_template("delta_t.html")


_BUSCA_CACHE: dict = {"mtime": None, "dados": []}


def _dados_busca() -> list:
    """Linhas do catálogo já normalizadas para a busca; refeito só quando o produtos.csv muda."""
    import csv as _csv
    from src.ordenacao import _normalizar
    caminho = Path(__file__).parent / "data" / "produtos.csv"
    mtime = caminho.stat().st_mtime_ns
    if _BUSCA_CACHE["mtime"] == mtime:
        return _BUSCA_CACHE["dados"]
    dados = []
    with open(caminho, encoding="utf-8", newline="") as f:
        for row in _csv.DictReader(f):
            nome = row.get("nome", "").strip()
            candidatos = [nome] + [x.strip() for x in (row.get("nomes_alternativos", "") or "").split("|") if x.strip()]
            dados.append((row, nome, candidatos, [_normalizar(c) for c in candidatos], _normalizar(row.get("principio_ativo", "") or "")))
    _BUSCA_CACHE["mtime"], _BUSCA_CACHE["dados"] = mtime, dados
    return dados


_TIPOS_NA_BUSCA = {
    "oleo": lambda r, c: (r.get("formulacao") or "").upper().startswith("OLEO"),
    "oleos": lambda r, c: (r.get("formulacao") or "").upper().startswith("OLEO"),
    "adjuvante": lambda r, c: (r.get("formulacao") or "").upper() == "ADJUVANTE",
    "fertilizante": lambda r, c: (r.get("formulacao") or "").upper() == "FERTILIZANTE",
    "foliar": lambda r, c: (r.get("formulacao") or "").upper() == "FERTILIZANTE",
    "biologico": lambda r, c: (r.get("formulacao") or "").upper().startswith("BIO_"),
    "vegetal": lambda r, c: (r.get("formulacao") or "").upper() == "OLEO_VEGETAL",
    "mineral": lambda r, c: (r.get("formulacao") or "").upper() == "OLEO_MINERAL",
}
for _cl in ("herbicida", "fungicida", "inseticida", "acaricida", "nematicida"):
    _TIPOS_NA_BUSCA[_cl] = (lambda cl: lambda r, c: c.lower().startswith(cl))(_cl)


def _sugestoes_aproximadas(tokens: list) -> list:
    """Nada casou 'ao pé da letra' (nome escrito errado, ou com a categoria junto: 'mes oleo'): sugere pelo som.
    Palavras como óleo/adjuvante/herbicida dizem o que é o produto: filtram as sugestões e saem do nome."""
    from src.ordenacao import _carregar_csv, sugerir_aproximados, DATA_DIR
    from src.classe_produto import classe_do_produto
    tipos = [_TIPOS_NA_BUSCA[t] for t in tokens if t in _TIPOS_NA_BUSCA]
    nome_tokens = [t for t in tokens if t not in _TIPOS_NA_BUSCA] or list(tokens)
    produtos = _carregar_csv(DATA_DIR / "produtos.csv")

    def classe(p):
        return classe_do_produto(p.get("formulacao", ""), p.get("principio_ativo", ""), p.get("fonte", "")) or ""

    achados = []
    if tipos:
        achados = sugerir_aproximados(nome_tokens, produtos, aceita=lambda p: all(t(p, classe(p)) for t in tipos))
    if not achados:
        achados = sugerir_aproximados(nome_tokens, produtos)
    saida = []
    for i, (p, _) in enumerate(achados):
        saida.append((i, p["nome"].lower(), True, {
            "nome": p["nome"], "formulacao": p.get("formulacao", ""),
            "principio_ativo": p.get("principio_ativo", ""), "classe": classe(p),
        }))
    return saida


@app.route("/api/produtos/buscar", methods=["GET"])
@login_required
def api_buscar_produtos():
    from src.ordenacao import _normalizar
    from src.classe_produto import classe_do_produto
    q = _normalizar(request.args.get("q", ""))
    tokens = q.split()
    if len(q) < 2:
        return jsonify([])
    try:
        dados = _dados_busca()
    except OSError:
        return jsonify([])
    resultados = []
    for row, nome, candidatos, normas, pa in dados:
        # cada termo digitado precisa aparecer no candidato (nome ou apelido) ou no princípio ativo
        def _pontuar(c):
            total = 0
            for t in tokens:
                if c.startswith(t):
                    continue
                if any(w.startswith(t) for w in c.split()):
                    total += 1
                elif t in c:
                    total += 2
                elif t in pa:
                    total += 3
                else:
                    return None
            return total

        pontos = [_pontuar(c) for c in normas]
        validos = [p for p in pontos if p is not None]
        if not validos:
            continue
        score = min(validos) - (1 if q in normas else 0)

        # mostra o nome cadastrado se ele casa; senão o nome comercial (apelido) que casou
        if pontos[0] is not None:
            exibir = nome
        else:
            idx = min((i for i, p in enumerate(pontos) if p is not None),
                      key=lambda i: (pontos[i], len(candidatos[i]), i))
            exibir = candidatos[idx]
        resultados.append((score, exibir.lower(), exibir == nome, {
            "nome": exibir,
            "formulacao": row.get("formulacao", ""),
            "principio_ativo": row.get("principio_ativo", ""),
            "classe": classe_do_produto(
                row.get("formulacao", ""), row.get("principio_ativo", ""), row.get("fonte", "")),
        }))

    if not resultados:
        resultados = _sugestoes_aproximadas(tokens)

    # a linha dona do nome vem antes de quem só o tem como apelido; nome igual com a mesma formulação aparece uma vez
    resultados.sort(key=lambda r: (r[0], r[1], not r[2]))
    vistos, lista = set(), []
    for _, _, _, item in resultados:
        chave = (item["nome"].lower(), (item["formulacao"] or "").upper())
        if chave in vistos:
            continue
        vistos.add(chave)
        lista.append(item)
        if len(lista) == 10:
            break
    return jsonify(lista)


@app.route("/clientes")
@login_required
def pagina_clientes():
    return render_template("clientes.html")


@app.route("/api/clientes", methods=["GET"])
@login_required
def api_listar_clientes():
    return jsonify(clientes_mod.listar(current_user.id))


@app.route("/api/clientes", methods=["POST"])
@login_required
def api_criar_cliente():
    dados = request.get_json(silent=True) or {}
    if not dados.get("nome", "").strip():
        return jsonify({"erro": "Nome é obrigatório"}), 400
    dados["usuario_id"] = current_user.id
    try:
        cliente = clientes_mod.criar(dados)
    except Exception as e:
        logger.exception("Erro ao criar cliente: %s", e)
        return jsonify({"erro": str(e)}), 500
    return jsonify(cliente), 201


@app.route("/api/clientes/<cliente_id>", methods=["GET"])
@login_required
def api_buscar_cliente(cliente_id):
    cliente = clientes_mod.buscar(cliente_id)
    if not cliente:
        return jsonify({"erro": "Cliente não encontrado"}), 404
    if cliente.get("usuario_id") and cliente["usuario_id"] != current_user.id:
        return jsonify({"erro": "Acesso negado"}), 403
    return jsonify(cliente)


@app.route("/api/clientes/<cliente_id>", methods=["PUT"])
@login_required
def api_atualizar_cliente(cliente_id):
    dados = request.get_json(silent=True) or {}
    if not dados.get("nome", "").strip():
        return jsonify({"erro": "Nome é obrigatório"}), 400
    cliente_existente = clientes_mod.buscar(cliente_id)
    if not cliente_existente:
        return jsonify({"erro": "Cliente não encontrado"}), 404
    if cliente_existente.get("usuario_id") and cliente_existente["usuario_id"] != current_user.id:
        return jsonify({"erro": "Acesso negado"}), 403
    dados["usuario_id"] = current_user.id
    cliente = clientes_mod.atualizar(cliente_id, dados)
    if not cliente:
        return jsonify({"erro": "Cliente não encontrado"}), 404
    return jsonify(cliente)


@app.route("/api/clientes/<cliente_id>", methods=["DELETE"])
@login_required
def api_excluir_cliente(cliente_id):
    cliente_existente = clientes_mod.buscar(cliente_id)
    if not cliente_existente:
        return jsonify({"erro": "Cliente não encontrado"}), 404
    if cliente_existente.get("usuario_id") and cliente_existente["usuario_id"] != current_user.id:
        return jsonify({"erro": "Acesso negado"}), 403
    if clientes_mod.excluir(cliente_id):
        return jsonify({"ok": True})
    return jsonify({"erro": "Cliente não encontrado"}), 404


@app.route("/historico")
@login_required
def historico():
    return render_template("historico.html")


@app.route("/api/historico", methods=["GET"])
@login_required
def api_historico_listar():
    cliente_id = request.args.get("cliente_id") or None
    registros = historico_mod.listar(current_user.id, cliente_id=cliente_id)
    return jsonify(registros)


@app.route("/api/historico", methods=["POST"])
@login_required
def api_historico_criar():
    dados = request.get_json(silent=True) or {}
    dados["usuario_id"] = current_user.id
    try:
        registro = None
        if dados.get("historico_id"):
            # campos em branco do modal não podem apagar o que a geração automática já gravou
            preenchidos = {k: v for k, v in dados.items() if v not in ("", None)}
            registro = historico_mod.atualizar(dados["historico_id"], current_user.id, preenchidos)
        if registro:
            return jsonify(registro), 200
        registro = historico_mod.criar(dados)
        return jsonify(registro), 201
    except Exception as e:
        logger.exception("Erro ao salvar histórico: %s", e)
        return jsonify({"erro": str(e)}), 500


@app.route("/api/historico/<historico_id>", methods=["DELETE"])
@login_required
def api_historico_excluir(historico_id):
    try:
        historico_mod.excluir(historico_id, current_user.id)
        return jsonify({"ok": True})
    except Exception as e:
        logger.exception("Erro ao excluir histórico: %s", e)
        return jsonify({"erro": str(e)}), 500


@app.route("/webhook", methods=["POST"])
def webhook():
    """Webhook Z-API — recebe mensagens do WhatsApp."""
    from src.whatsapp import processar_webhook

    payload = request.get_json(silent=True)
    if not payload:
        return jsonify({"status": "ok"}), 200

    resultado = processar_webhook(payload)
    logger.info("webhook resultado=%s", resultado)
    return jsonify(resultado), 200


@app.errorhandler(Exception)
def erro_geral(e):
    logger.exception("Erro não tratado: %s", e)
    return jsonify({"erro": str(e)}), 500


if __name__ == "__main__":
    os.makedirs("logs", exist_ok=True)
    app.run(port=3002, debug=True)
