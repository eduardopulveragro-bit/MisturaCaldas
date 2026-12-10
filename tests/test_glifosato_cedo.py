"""Glifosato SL de maior volume logo após o adjuvante (sem produto de risco) e correção de unidade impossível."""
from src import ordenacao as o


def _ordem(lista):
    itens = [{"produto": n, "dose": d, "unidade": u} for n, d, u in lista]
    return o.ordenar_itens(itens)


def _nomes(r):
    return [i["produto"] for i in r]


BASE = [("Adjuvante", 0.05, "L"), ("Crucial", 2.5, "L"), ("Diflumax", 0.15, "L"), ("Mess", 0.3, "L"), ("Concorde", 1, "L")]


def test_glifosato_logo_apos_adjuvante_sem_risco():
    assert _nomes(_ordem(BASE))[:2] == ["Adjuvante", "Crucial"]


def test_daga_e_graminicida_pelo_ingrediente_ativo():
    r = _ordem(BASE + [("Daga", 1.2, "L")])
    n = _nomes(r)
    assert n[:2] == ["Adjuvante", "Crucial"]
    daga = next(i for i in r if i["produto"] == "Daga")
    assert "pré-diluir" in daga.get("alerta_prediluicao", "")
    assert n.index("Daga") < n.index("Mess")


def test_graminicida_e_abamectina_nao_impedem_glifosato_cedo():
    for extra in (("Select", 0.4, "L"), ("Vertimec", 0.3, "L"), ("Kennox", 0.4, "L")):
        assert _nomes(_ordem(BASE + [extra]))[:2] == ["Adjuvante", "Crucial"]


def test_heat_primeiro_e_glifosato_logo_depois():
    n = _nomes(_ordem(BASE + [("Heat", 50, "g")]))
    assert n[:4] == ["Adjuvante", "Heat", "Crucial", "Diflumax"]


def test_produtos_de_risco_mantem_glifosato_depois():
    # com esses produtos o comportamento anterior continua: glifosato não vai para logo depois do adjuvante
    for extra in (("2,4-D Aminol", 1, "L"), ("Flexstar", 1, "L"), ("Unizeb Gold", 1.5, "kg"), ("Ally", 5, "g")):
        n = _nomes(_ordem(BASE + [extra]))
        assert n.index("Crucial") > 1, extra
    n = _nomes(_ordem(BASE + [("2,4-D Aminol", 1, "L")]))
    assert n.index("2,4-D Aminol") < n.index("Crucial")


def test_dose_em_ml_impossivel_vira_litro_sem_aviso():
    r = _ordem([("Mess", 0.3, "mL"), ("Diflumax", 0.150, "mL"), ("Adjuvante", 0.05, "mL"), ("Engeo Pleno S", 200, "mL")])
    por_nome = {i["produto"]: i for i in r}
    for n in ("Mess", "Diflumax", "Adjuvante"):
        assert por_nome[n]["unidade"] == "L" and not por_nome[n].get("alerta_unidade")  # corrige sem alerta
    assert por_nome["Engeo Pleno S"]["unidade"] == "mL"


def test_glifosato_em_ml_com_numero_pequeno_vira_litro():
    r = _ordem([("Crucial", 2.5, "mL")])
    assert r[0]["unidade"] == "L"


def test_dose_em_litro_impossivel_vira_ml():
    # 150 L/ha de um SC nao existe: era 150 mL
    r = o.ordenar_itens([{"produto": "Diflumax", "dose": 150, "unidade": "L", "base": "ha"}])
    assert r[0]["unidade"] == "mL" and not r[0].get("alerta_unidade")
    r = o.ordenar_itens([{"produto": "Orthene 750 BR", "dose": 50, "unidade": "kg", "base": "ha"}])
    assert r[0]["unidade"] == "g"


def test_dose_por_tanque_grande_nao_e_corrigida():
    # 100 L de glifosato por tanque de 40 ha = 2,5 L/ha: legitimo
    r = o.ordenar_itens([{"produto": "Crucial", "dose": 100, "unidade": "L"}], por_tanque=True, area_ha=40)
    assert r[0]["unidade"] == "L"
    # sem base e cabendo como dose por tanque: mantem
    r = o.ordenar_itens([{"produto": "Crucial", "dose": 100, "unidade": "L"}], area_ha=40)
    assert r[0]["unidade"] == "L"
    # 250 L de SC por tanque de 20 ha = 12,5 L/ha: impossivel
    r = o.ordenar_itens([{"produto": "Diflumax", "dose": 250, "unidade": "L"}], por_tanque=True, area_ha=20)
    assert r[0]["unidade"] == "mL"


def test_doses_normais_nao_mudam():
    r = o.ordenar_itens([{"produto": "Crucial", "dose": 2.5, "unidade": "L", "base": "ha"},
                         {"produto": "Unizeb Gold", "dose": 2, "unidade": "kg", "base": "ha"},
                         {"produto": "Concorde", "dose": 10, "unidade": "L", "base": "ha"}])
    assert [i["unidade"] for i in r] == ["L", "kg", "L"] or sorted(i["unidade"] for i in r) == ["L", "L", "kg"]


def test_limites_por_tipo_de_produto():
    def u(nome, dose, un):
        return o.ordenar_itens([{"produto": nome, "dose": dose, "unidade": un, "base": "ha"}])[0]["unidade"]
    assert u("Diflumax", 8, "L") == "L"        # SC até 10 L/ha passa
    assert u("Diflumax", 12, "L") == "mL"      # acima de 10 L/ha: era mL
    assert u("Adjuvante", 6, "L") == "mL"      # adjuvante: máximo 5 L/ha
    assert u("Adjuvante", 0.5, "L") == "L"
    assert u("Concorde", 20, "L") == "L"       # fertilizante pode ir alto
    assert u("Crucial", 2, "mL") == "L"        # SL abaixo de 50 mL: era litro
    assert u("Diflumax", 5, "mL") == "L"       # SC abaixo de 10 mL: era litro
    assert u("Diflumax", 150, "mL") == "mL"
