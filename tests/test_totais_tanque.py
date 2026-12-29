from src.operacao import calcular_totais_tanque


def test_por_tanque_escreve_a_unidade_certa():
    itens = calcular_totais_tanque([{"dose": 350, "unidade": "mL", "base": "tanque"},
                                    {"dose": 2, "unidade": "kg", "base": "tanque"},
                                    {"dose": 70, "unidade": "g", "base": "tanque"}], 37.5)
    assert [i["total_unidade"] for i in itens] == ["mL", "kg", "g"]
    assert [i["dose_ha_unidade"] for i in itens] == ["mL", "kg", "g"]


def test_sem_dose_nao_inventa_total():
    for base in ("ha", "tanque"):
        item = calcular_totais_tanque([{"dose": None, "unidade": None, "base": base}], 37.5)[0]
        assert "total_tanque" not in item
