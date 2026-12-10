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


def test_dose_em_ml_impossivel_vira_litro_com_aviso():
    r = _ordem([("Mess", 0.3, "mL"), ("Diflumax", 0.150, "mL"), ("Adjuvante", 0.05, "mL"), ("Engeo Pleno S", 200, "mL")])
    por_nome = {i["produto"]: i for i in r}
    for n in ("Mess", "Diflumax", "Adjuvante"):
        assert por_nome[n]["unidade"] == "L" and por_nome[n]["alerta_unidade"]
    assert por_nome["Engeo Pleno S"]["unidade"] == "mL" and not por_nome["Engeo Pleno S"].get("alerta_unidade")


def test_glifosato_em_ml_com_numero_pequeno_vira_litro():
    r = _ordem([("Crucial", 2.5, "mL")])
    assert r[0]["unidade"] == "L"
