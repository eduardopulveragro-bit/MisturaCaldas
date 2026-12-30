"""Painel de caldas dentro do usuário (admin) e leitura além do teto de 1000 linhas do Supabase."""
import app as A
from src import historico as h


class _Resp:
    def __init__(self, dados):
        self.dados = dados

    def raise_for_status(self):
        pass

    def json(self):
        return self.dados


def test_contagem_passa_de_1000(monkeypatch):
    linhas = [{"usuario_id": "a"}] * 1500 + [{"usuario_id": "b"}] * 700

    def get(url, **kw):
        limite, inicio = (int(url.split(f"{p}=")[1].split("&")[0]) for p in ("limit", "offset"))
        return _Resp(linhas[inicio:inicio + min(limite, 1000)])

    monkeypatch.setattr(h, "_disponivel", lambda: True)
    monkeypatch.setattr(h.requests, "get", get)
    assert h.contar_todos() == {"a": 1500, "b": 700}


def test_painel_mostra_o_digitado_e_o_gerado(monkeypatch):
    admin = {"id": "adm", "email": "a@a", "nome": "Adm", "admin": True, "ativo": True, "onboarding_completo": True}
    ana = {"id": "ana", "email": "b@b", "nome": "Ana", "admin": False}
    monkeypatch.setattr(A.usuarios_mod, "buscar_por_id", lambda i: {"adm": admin, "ana": ana}.get(i))
    calda = {"id": "1", "usuario_id": "ana", "criado_em": "2026-12-20T13:05:00+00:00", "data_aplicacao": "2026-12-20",
             "mensagem_original": "roundap 2,5 l\n<b>oleo</b> 500 ml", "talhao": "Pivô 1",
             "produtos": [{"produto": "Roundup", "formulacao": "SL", "dose": 2.5, "unidade": "L", "base": "ha"}],
             "operacao": {"alertas_gerados": ["Alerta de teste"]}}
    monkeypatch.setattr(A.historico_mod, "listar_do_usuario", lambda uid: [dict(calda)])
    c = A.app.test_client()
    with c.session_transaction() as s:
        s["_user_id"] = "adm"
    html = c.get("/admin/usuarios/ana/caldas").get_data(as_text=True)
    assert "roundap 2,5 l\n&lt;b&gt;oleo&lt;/b&gt; 500 ml" in html
    assert "Roundup" in html and "2.5 L/ha" in html and "Alerta de teste" in html and "10:05" in html
    assert c.get("/admin/usuarios/ninguem/caldas").status_code == 404
    with c.session_transaction() as s:
        s["_user_id"] = "ana"
    assert c.get("/admin/usuarios/ana/caldas").status_code != 200


def test_alertas_mostrados_ficam_guardados_na_calda(monkeypatch):
    ana = {"id": "ana", "email": "b@b", "nome": "Ana", "admin": False, "ativo": True, "onboarding_completo": True}
    monkeypatch.setattr(A.usuarios_mod, "buscar_por_id", lambda i: ana)
    monkeypatch.setattr(A, "extrair_itens", lambda m: {"itens": [
        {"produto": "Roundup", "dose": 2.0, "unidade": "L", "base": "ha", "formulacao": None}], "alertas": []})
    monkeypatch.setattr(A, "verificar_incompatibilidades", lambda itens, vazao: [{"nivel": "medio", "mensagem": "Cuidado"}])
    salvas = []
    monkeypatch.setattr(A.historico_mod, "criar", lambda d: salvas.append(d) or {"id": "h1"})
    c = A.app.test_client()
    with c.session_transaction() as s:
        s["_user_id"] = "ana"
    assert c.post("/processar", data={"mensagem": "roundup 2 l"}).status_code == 200
    assert salvas[0]["operacao"]["alertas_gerados"] == ["Cuidado"]


def test_reordenar_atualiza_a_calda_salva(monkeypatch):
    ana = {"id": "ana", "email": "b@b", "nome": "Ana", "admin": False, "ativo": True, "onboarding_completo": True}
    monkeypatch.setattr(A.usuarios_mod, "buscar_por_id", lambda i: ana)

    class _Bloco:
        type, text = "text", '{"nomes": ["Daga", "Roundup"]}'

    class _Cliente:
        class messages:
            @staticmethod
            def create(**kw):
                return type("R", (), {"content": [_Bloco()]})()

    from src import parser
    monkeypatch.setattr(parser, "_criar_cliente", lambda: _Cliente())
    salvas = []
    monkeypatch.setattr(A.historico_mod, "atualizar", lambda *a: salvas.append(a))
    c = A.app.test_client()
    with c.session_transaction() as s:
        s["_user_id"] = "ana"
    r = c.post("/reordenar", json={"itens": [{"produto": "Roundup"}, {"produto": "Daga"}],
                                   "instrucao": "daga primeiro", "historico_id": "h1"})
    assert r.status_code == 200
    assert salvas == [("h1", "ana", {"produtos": [{"produto": "Daga"}, {"produto": "Roundup"}]})]
