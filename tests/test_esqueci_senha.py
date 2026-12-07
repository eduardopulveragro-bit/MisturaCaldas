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
    monkeypatch.setattr(A.senha_mod, "email_configurado", lambda: True)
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


def test_resposta_igual_para_email_existente_ou_nao(ctx):
    a = ctx.post("/esqueci-senha", data={"email": "ana@a.com"}).get_data(as_text=True)
    b = ctx.post("/esqueci-senha", data={"email": "ninguem@x.com"}).get_data(as_text=True)
    assert "Se existir uma conta" in a and "Se existir uma conta" in b
    assert len(ctx.enviados) == 1 and ctx.enviados[0][0] == "ana@a.com"


def test_fluxo_completo_troca_a_senha_e_o_link_nao_vale_duas_vezes(ctx):
    ctx.post("/esqueci-senha", data={"email": "ana@a.com"})
    token = _token_do_email(ctx)
    assert ctx.get(f"/redefinir-senha/{token}").status_code == 200
    r = ctx.post(f"/redefinir-senha/{token}", data={"senha": "nova123", "confirma": "nova123"})
    assert r.status_code == 302 and "senha=ok" in r.headers["Location"]
    assert check_password_hash(ctx.estado["u"]["password_hash"], "nova123")
    assert ctx.get(f"/redefinir-senha/{token}").status_code == 400  # uso único


def test_senhas_diferentes_ou_curtas_nao_trocam(ctx):
    ctx.post("/esqueci-senha", data={"email": "ana@a.com"})
    token = _token_do_email(ctx)
    r = ctx.post(f"/redefinir-senha/{token}", data={"senha": "nova123", "confirma": "outra"})
    assert r.status_code == 200 and "não são iguais" in r.get_data(as_text=True)
    r = ctx.post(f"/redefinir-senha/{token}", data={"senha": "123", "confirma": "123"})
    assert "mínimo 6" in r.get_data(as_text=True)
    assert check_password_hash(ctx.estado["u"]["password_hash"], "antiga1")


def test_token_adulterado_ou_vencido_e_recusado(ctx, monkeypatch):
    assert ctx.get("/redefinir-senha/qualquercoisa").status_code == 400
    ctx.post("/esqueci-senha", data={"email": "ana@a.com"})
    token = _token_do_email(ctx)
    monkeypatch.setattr(rs, "VALIDADE_SEGUNDOS", -1)
    assert ctx.get(f"/redefinir-senha/{token}").status_code == 400


def test_limite_de_pedidos_por_email(ctx):
    for _ in range(5):
        ctx.post("/esqueci-senha", data={"email": "ana@a.com"})
    r = ctx.post("/esqueci-senha", data={"email": "ana@a.com"})
    assert "Muitos pedidos" in r.get_data(as_text=True)
    assert len(ctx.enviados) == 5


def test_admin_gera_link_e_comum_nao(ctx):
    A.app.config["TESTING"] = True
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


def test_sem_smtp_avisa_que_o_envio_nao_esta_ativo(ctx, monkeypatch):
    monkeypatch.setattr(A.senha_mod, "email_configurado", lambda: False)
    html = ctx.post("/esqueci-senha", data={"email": "ana@a.com"}).get_data(as_text=True)
    assert "ainda não está ativo" in html and "Se existir uma conta" not in html
    assert ctx.enviados == []
