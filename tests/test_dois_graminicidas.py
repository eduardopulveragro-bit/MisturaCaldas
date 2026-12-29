from src.ordenacao import ordenar_itens


def _ordem(*nomes):
    return ordenar_itens([{"produto": n, "dose": 0.5, "unidade": "L"} for n in nomes], {})


def test_dois_graminicidas_vao_juntos_com_o_oleo():
    ordem = _ordem("Daga", "Select", "Mess")
    nomes = [i["produto"] for i in ordem]
    assert nomes == ["Daga", "Select", "Mess"]
    assert all(i.get("alerta_prediluicao") for i in ordem)
    assert ordem[2]["alerta_prediluicao"] == "pré-diluir com Daga e Select antes de adicionar"


def test_um_graminicida_continua_igual():
    ordem = _ordem("Select", "Mess")
    assert [i["alerta_prediluicao"] for i in ordem] == [
        "pré-diluir com Mess antes de adicionar", "pré-diluir com Select antes de adicionar"]
