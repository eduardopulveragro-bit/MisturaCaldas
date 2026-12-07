"""Cadastro com aceite de termos e encaminhamento para a assinatura (desligado por padrão)."""
import pytest

import app as A
from src import assinatura as ass


def _usuario(**kw):
    base = {"id": "u1", "email": "t@t", "nome": "T", "admin": False, "tipo": "produtor", "onboarding_completo": True,
            "termos_versao": ass.TERMOS_VERSAO, "assinatura_status": "pendente", "assinatura_expira_em": None}
    base.update(kw)
    return base


@pytest.fixture
def cliente(monkeypatch):
    estado = {"usuario": _usuario(), "criados": []}
    monkeypatch.setattr(A.usuarios_mod, "buscar_por_id", lambda uid: estado["usuario"])
    monkeypatch.setattr(A.usuarios_mod, "contar", lambda: 1)
    monkeypatch.setattr(A.usuarios_mod, "verificar_senha", lambda e, s: estado["usuario"])

    def criar(email, nome, senha, admin=False, telefone="", extras=None):
        estado["criados"].append(extras)
        return {**estado["usuario"], "email": email, "nome": nome}

    monkeypatch.setattr(A.usuarios_mod, "criar", criar)
    c = A.app.test_client()
    c.estado = estado
    return c


def _logar(c):
    with c.session_transaction() as s:
        s["_user_id"] = "u1"


def test_desligado_nao_barra_ninguem(cliente, monkeypatch):
    monkeypatch.delenv("PAGAMENTO_ATIVO", raising=False)
    _logar(cliente)
    assert cliente.get("/").status_code == 200


def test_ligado_manda_quem_nao_pagou_para_a_assinatura(cliente, monkeypatch):
    monkeypatch.setenv("PAGAMENTO_ATIVO", "1")
    _logar(cliente)
    r = cliente.get("/")
    assert r.status_code == 302 and r.headers["Location"].endswith("/assinatura")
    assert cliente.get("/assinatura").status_code == 200
    assert cliente.get("/termos").status_code == 200 and cliente.get("/privacidade").status_code == 200
    assert cliente.get("/api/clientes").status_code == 402


def test_ligado_assinatura_ativa_passa_e_admin_sempre(cliente, monkeypatch):
    monkeypatch.setenv("PAGAMENTO_ATIVO", "1")
    _logar(cliente)
    cliente.estado["usuario"] = _usuario(assinatura_status="ativa")
    assert cliente.get("/").status_code == 200
    cliente.estado["usuario"] = _usuario(admin=True, assinatura_status="pendente")
    assert cliente.get("/").status_code == 200


def test_ligado_termos_antigos_pedem_novo_aceite(cliente, monkeypatch):
    monkeypatch.setenv("PAGAMENTO_ATIVO", "1")
    _logar(cliente)
    cliente.estado["usuario"] = _usuario(assinatura_status="ativa", termos_versao="2000-01-01")
    r = cliente.get("/")
    assert r.status_code == 302 and r.headers["Location"].endswith("/aceitar-termos")


def test_login_encaminha_para_assinatura_quando_ligado(cliente, monkeypatch):
    monkeypatch.setenv("PAGAMENTO_ATIVO", "1")
    r = cliente.post("/login", data={"email": "t@t", "senha": "123456"})
    assert r.status_code == 302 and r.headers["Location"].endswith("/assinatura")


def test_cadastro_exige_aceite_dos_termos(cliente, monkeypatch):
    monkeypatch.delenv("PAGAMENTO_ATIVO", raising=False)
    dados = {"nome": "Ana", "email": "a@a.com", "senha": "123456", "telefone": ""}
    r = cliente.post("/cadastro", data=dados)
    assert r.status_code == 200 and "aceitar os Termos" in r.get_data(as_text=True)
    assert cliente.estado["criados"] == []
    r = cliente.post("/cadastro", data={**dados, "aceito_termos": "on"})
    assert r.status_code == 302 and r.headers["Location"].endswith("/onboarding")
    extras = cliente.estado["criados"][0]
    assert extras["termos_versao"] == ass.TERMOS_VERSAO and extras["termos_aceitos_em"]


def test_cadastro_ligado_vai_direto_para_a_assinatura(cliente, monkeypatch):
    monkeypatch.setenv("PAGAMENTO_ATIVO", "1")
    r = cliente.post("/cadastro", data={"nome": "Ana", "email": "a@a.com", "senha": "123456", "aceito_termos": "on"})
    assert r.status_code == 302 and r.headers["Location"].endswith("/assinatura")


def test_assinatura_sem_provedor_avisa_que_vem_em_breve(cliente, monkeypatch):
    monkeypatch.setenv("PAGAMENTO_ATIVO", "1")
    _logar(cliente)
    r = cliente.post("/assinatura/iniciar", data={"plano": "mensal"})
    assert r.status_code == 302 and "aviso=em_breve" in r.headers["Location"]
    assert "ainda está sendo liberado" in cliente.get("/assinatura?aviso=em_breve").get_data(as_text=True)


def test_trial_libera_ate_a_data(monkeypatch):
    monkeypatch.setenv("PAGAMENTO_ATIVO", "1")
    monkeypatch.setenv("ASSINATURA_TRIAL_DIAS", "7")
    est = ass.estado_inicial_cadastro()
    assert est["assinatura_status"] == "trial"
    assert ass.tem_acesso({"assinatura_status": "trial", "assinatura_expira_em": est["assinatura_expira_em"]})
    assert not ass.tem_acesso({"assinatura_status": "trial", "assinatura_expira_em": "2000-01-01T00:00:00+00:00"})
