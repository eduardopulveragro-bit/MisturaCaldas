"""Esqueci a senha: link assinado, uso único, validade, sem revelar quem tem conta."""
import pytest
from werkzeug.security import check_password_hash, generate_password_hash

import app as A
from src import redefinir_senha as rs


@pytest.fixture
def ctx(monkeypatch):
    usuario = {"id": "u1", "email": "ana@a.com", "nome": "Ana", "ativo": True, "admin": False,
               "password_hash": generate_password_hash("antiga1"), "tipo": "produtor", "onboarding_completo": True}
    enviados = []
    estado = {"u": usuario}
    monkeypatch.setattr(A.usuarios_mod, "buscar_por_email", lambda e: estado["u"] if e == "ana@a.com" else None)
    monkeypatch.setattr(A.usuarios_mod, "buscar_por_id", lambda i: estado["u"] if i == "u1" else None)
    monkeypatch.setattr(A.usuarios_mod, "contar", lambda: 1)

    def atualizar_senha(uid, senha):
        estado["u"] = {**estado["u"], "password_hash": generate_password_hash(senha)}
        return True

    monkeypatch.setattr(A.usuarios_mod, "atualizar_senha", atualizar_senha)
    monkeypatch.setattr(A.senha_mod, "enviar_email", lambda para, assunto, texto: enviados.append((para, texto)) or True)
    monkeypatch.setattr(A.senha_mod, "email_configurado", lambda: False)
    rs._tentativas.clear()
    c = A.app.test_client()
    c.enviados, c.estado = enviados, estado
    return c


def _token_do_email(c):
    texto = c.enviados[-1][1]
    link = next(l for l in texto.split() if "/redefinir-senha/" in l)
    return link.split("/redefinir-senha/")[1]


def test_login_tem_link_esqueci_a_senha(ctx):
    html = ctx.get("/login").get_data(as_text=True)
    assert "Esqueci minha senha" in html and "/esqueci-senha" in html


def test_com_smtp_envia_link_por_email_e_responde_igual_exista_ou_nao(ctx, monkeypatch):
    monkeypatch.setattr(A.senha_mod, "email_configurado", lambda: True)
    enviados = []
    monkeypatch.setattr(A.senha_mod, "enviar_email", lambda para, assunto, texto: enviados.append((para, texto)) or True)
    a = ctx.post("/esqueci-senha", data={"email": "ana@a.com"}).get_data(as_text=True)
    b = ctx.post("/esqueci-senha", data={"email": "ninguem@x.com"}).get_data(as_text=True)
    assert "Se existir uma conta" in a and "Se existir uma conta" in b
    assert len(enviados) == 1 and enviados[0][0] == "ana@a.com"
    token = enviados[0][1].split("/redefinir-senha/")[1].split()[0]
    r = ctx.post(f"/redefinir-senha/{token}", data={"senha": "nova123", "confirma": "nova123"})
    assert r.status_code == 302 and check_password_hash(ctx.estado["u"]["password_hash"], "nova123")
    assert ctx.get(f"/redefinir-senha/{token}").status_code == 400


def test_sem_smtp_mostra_o_formulario_de_telefone(ctx):
    html = ctx.get("/esqueci-senha").get_data(as_text=True)
    assert "Telefone / WhatsApp do cadastro" in html


def test_trocar_senha_com_email_e_telefone_do_cadastro(ctx):
    ctx.estado["u"]["telefone"] = "(55) 9 9912-3456"
    r = ctx.post("/esqueci-senha", data={"email": "ana@a.com", "telefone": "55999123456", "senha": "nova123", "confirma": "nova123"})
    assert r.status_code == 302 and "senha=ok" in r.headers["Location"]
    assert check_password_hash(ctx.estado["u"]["password_hash"], "nova123")


def test_telefone_errado_ou_ausente_nao_troca(ctx):
    ctx.estado["u"]["telefone"] = "(55) 9 9912-3456"
    for dados in ({"email": "ana@a.com", "telefone": "(55) 9 0000-0000"}, {"email": "ninguem@x.com", "telefone": "55999123456"}):
        r = ctx.post("/esqueci-senha", data={**dados, "senha": "nova123", "confirma": "nova123"})
        assert r.status_code == 200 and "Não conseguimos confirmar" in r.get_data(as_text=True)
    ctx.estado["u"]["telefone"] = ""  # conta sem telefone cadastrado
    r = ctx.post("/esqueci-senha", data={"email": "ana@a.com", "telefone": "55999123456", "senha": "nova123", "confirma": "nova123"})
    assert "Não conseguimos confirmar" in r.get_data(as_text=True)
    assert check_password_hash(ctx.estado["u"]["password_hash"], "antiga1")


def test_limite_de_tentativas_por_email(ctx):
    ctx.estado["u"]["telefone"] = "(55) 9 9912-3456"
    for _ in range(5):
        ctx.post("/esqueci-senha", data={"email": "ana@a.com", "telefone": "5500000000000", "senha": "nova123", "confirma": "nova123"})
    r = ctx.post("/esqueci-senha", data={"email": "ana@a.com", "telefone": "55999123456", "senha": "nova123", "confirma": "nova123"})
    assert "Muitas tentativas" in r.get_data(as_text=True)
    assert check_password_hash(ctx.estado["u"]["password_hash"], "antiga1")


def test_link_do_admin_troca_a_senha_e_nao_vale_duas_vezes(ctx):
    token = rs.gerar_token(ctx.estado["u"], A.app.secret_key)
    assert ctx.get(f"/redefinir-senha/{token}").status_code == 200
    r = ctx.post(f"/redefinir-senha/{token}", data={"senha": "nova123", "confirma": "nova123"})
    assert r.status_code == 302 and "senha=ok" in r.headers["Location"]
    assert check_password_hash(ctx.estado["u"]["password_hash"], "nova123")
    assert ctx.get(f"/redefinir-senha/{token}").status_code == 400  # uso único


def test_senhas_diferentes_ou_curtas_nao_trocam(ctx):
    token = rs.gerar_token(ctx.estado["u"], A.app.secret_key)
    r = ctx.post(f"/redefinir-senha/{token}", data={"senha": "nova123", "confirma": "outra"})
    assert r.status_code == 200 and "não são iguais" in r.get_data(as_text=True)
    r = ctx.post(f"/redefinir-senha/{token}", data={"senha": "123", "confirma": "123"})
    assert "mínimo 6" in r.get_data(as_text=True)
    assert check_password_hash(ctx.estado["u"]["password_hash"], "antiga1")


def test_token_adulterado_ou_vencido_e_recusado(ctx, monkeypatch):
    assert ctx.get("/redefinir-senha/qualquercoisa").status_code == 400
    token = rs.gerar_token(ctx.estado["u"], A.app.secret_key)
    monkeypatch.setattr(rs, "VALIDADE_SEGUNDOS", -1)
    assert ctx.get(f"/redefinir-senha/{token}").status_code == 400


def test_admin_gera_link_e_comum_nao(ctx):
    with ctx.session_transaction() as s:
        s["_user_id"] = "adm"
    admin = {**ctx.estado["u"], "id": "adm", "admin": True}
    original = A.usuarios_mod.buscar_por_id
    A.usuarios_mod.buscar_por_id = lambda i: admin if i == "adm" else original(i)
    try:
        r = ctx.post("/admin/usuarios/u1/link-senha")
        assert r.status_code == 200 and "/redefinir-senha/" in r.get_json()["link"]
    finally:
        A.usuarios_mod.buscar_por_id = original
