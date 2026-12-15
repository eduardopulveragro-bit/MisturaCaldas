"""Datas do histórico do admin: criado_em vazio cai para data_aplicacao; formatos do Postgres; filtro por período."""
import datetime as dt
from datetime import timezone, timedelta

import app as A

BRT = timezone(timedelta(hours=-3))


def _hoje():
    return dt.datetime.now(BRT).date()


def test_criado_em_vazio_usa_data_aplicacao():
    ontem = (_hoje() - timedelta(days=1)).isoformat()
    q = A._quando_brasilia(None, ontem)
    assert q["hora"] == "" and q["rel"] == "ontem" and q["dia_iso"] == ontem and q["dias"] == 1


def test_formatos_de_timestamp_do_postgres():
    for iso in ("2026-12-10T19:45:03.95+00:00", "2026-12-10T19:45:03.950123+00", "2026-12-10 19:45:03.1+00", "2026-12-10T19:45:03Z"):
        q = A._quando_brasilia(iso, None)
        assert q["quando"] == "10/12/2026" and q["hora"] == "16:45", iso


def test_virada_de_dia_utc_para_brasilia():
    q = A._quando_brasilia("2026-12-11T01:30:00+00:00", None)
    assert q["quando"] == "10/12/2026" and q["hora"] == "22:30"


def test_sem_data_nenhuma_nao_quebra():
    assert A._quando_brasilia(None, None)["dias"] == 99999
    assert A._quando_brasilia("lixo", "tambem lixo")["quando"] == "—"


def _pagina(monkeypatch, registros):
    monkeypatch.setattr(A.usuarios_mod, "buscar_por_id", lambda i: {"id": "adm", "email": "a@a", "nome": "Adm", "admin": True,
                                                                     "tipo": "consultor", "onboarding_completo": True, "assinatura_status": "ativa"})
    monkeypatch.setattr(A.usuarios_mod, "listar", lambda: [{"id": "u1", "nome": "Ana", "admin": False}, {"id": "adm", "nome": "Adm", "admin": True}])
    monkeypatch.setattr(A.historico_mod, "listar_todos", lambda limit=200: registros)
    c = A.app.test_client()
    with c.session_transaction() as s:
        s["_user_id"] = "adm"
    r = c.get("/admin/historico")
    assert r.status_code == 200
    return r.get_data(as_text=True)


def test_pagina_com_criado_em_nulo_mostra_datas_e_atividade(monkeypatch):
    d = lambda n: (_hoje() - timedelta(days=n)).isoformat()
    regs = [{"id": str(i), "usuario_id": "u1", "criado_em": None, "data_aplicacao": d(n), "produtos": [], "talhao": f"T{i}"}
            for i, n in enumerate((0, 2, 9, 40))]
    h = _pagina(monkeypatch, regs)
    assert "Sem caldas ainda" not in h          # a última atividade aparece mesmo sem criado_em
    assert 'data-dias="0"' in h and 'data-dias="40"' in h and 'data-dias="99999"' not in h
    assert "hoje" in h and "há 9 dias" in h
    assert h.index('data-dias="0"') < h.index('data-dias="2"') < h.index('data-dias="9"')  # mais nova primeiro
