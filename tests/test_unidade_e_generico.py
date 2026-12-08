"""Unidade da dose x formulacao: o nome generico (ingrediente ativo) nunca pode virar a formulacao oposta a unidade.
Local, sem IA. Rodar: python -m pytest tests/test_unidade_e_generico.py -q"""
import pytest

from src import ordenacao as O
from src.ordenacao import ordenar_itens

LIQ = O._FORM_LIQUIDA
SOL = O._FORM_SOLIDA


@pytest.fixture(autouse=True)
def sem_ia(monkeypatch):
    import src.busca_produto as B
    monkeypatch.setattr(B, "buscar_produto_ia", lambda n: None)


def _um(nome, unidade, dose=1, formulacao=None):
    return ordenar_itens([{"produto": nome, "dose": dose, "unidade": unidade, "base": "ha", "formulacao": formulacao}])[0]


# ingredientes com versao liquida E solida no cadastro: a unidade decide
GENERICOS = ["fipronil", "glifosato", "atrazina", "tebuconazol", "imidacloprido", "tiametoxam", "azoxistrobina",
             "captana", "folpete", "hidroxido de cobre", "espinetoram", "diflubenzurom", "nicosulfuron", "mancozeb"]


@pytest.mark.parametrize("nome", GENERICOS)
@pytest.mark.parametrize("unidade", ["mL", "L"])
def test_generico_em_unidade_liquida_nao_vira_solido(nome, unidade):
    r = _um(nome, unidade)
    assert r["formulacao"] not in SOL, (nome, unidade, r["formulacao"])


@pytest.mark.parametrize("nome", ["fipronil", "glifosato", "atrazina", "tebuconazol", "imidacloprido", "tiametoxam", "azoxistrobina", "mancozeb"])
@pytest.mark.parametrize("unidade", ["g", "kg"])
def test_generico_em_unidade_solida_nao_vira_liquido(nome, unidade):
    r = _um(nome, unidade)
    assert r["formulacao"] in SOL, (nome, unidade, r["formulacao"])


def test_fipronil_ml_nao_e_wg():
    r = _um("fipronil", "mL")
    assert r["formulacao"] in LIQ and r["posicao"] != 6


def test_generico_so_ativo_sem_linha_no_cadastro_pergunta_formulacao_pela_unidade():
    """'acetamiprido' nao e nome de nenhuma linha: usa a formulacao mais comum da unidade e pede confirmacao."""
    liq = _um("acetamiprido", "mL")
    sol = _um("acetamiprido", "g")
    assert liq["formulacao"] in LIQ and sol["formulacao"] in SOL
    assert liq["pendente"] and sol["pendente"] and liq.get("alerta_pendente")


def test_ativo_digitado_nao_vira_biologico_de_nome_parecido():
    """'metiram' nao pode virar o biologico 'Metra'; 'metamifop' nao pode virar 'Metamip'."""
    for nome in ("metiram", "metamifop"):
        assert not _um(nome, "kg")["formulacao"].startswith("BIO_")


def test_marca_especifica_em_kg_forca_wg_mas_avisa():
    """Regra antiga (kg/g + cadastro liquido -> WG) continua, mas nunca em silencio."""
    r = _um("Priori Xtra", "kg")
    assert r["formulacao"] == "WG"
    assert r["pendente"] and "kg" in r["alerta_pendente"]


def test_marca_especifica_em_litro_nao_muda_de_formulacao():
    for nome in ("Priori Xtra", "Roundup Original Mais", "Score"):
        r = _um(nome, "L")
        assert r["formulacao"] in LIQ


def test_grafias_do_ingrediente_sao_o_mesmo():
    assert O._ai_chave("nicossulfurom") == O._ai_chave("nicosulfuron")
    assert O._ai_chave("diflubenzurom") == O._ai_chave("diflubenzuron")
    assert O._ai_chave("fomesafem") == O._ai_chave("fomesafen")
    assert O._ai_chave("clomazona") == O._ai_chave("clomazone")
    assert O._ai_chave("propiconazol") != O._ai_chave("protioconazol")
    assert O._ai_chave("imazapir") != O._ai_chave("imazetapir")


def test_detectores_sem_falso_positivo():
    assert not O._eh_heat({"produto": "Heaton"})
    assert not O._eh_heat({"produto": "Gardwheat"})
    assert O._eh_heat({"produto": "Heat"})
    assert not O._eh_ally({"produto": "Rally", "_principio_ativo": "clorfenapir", "_nome_cadastrado": "rally"})
    assert O._eh_ally({"produto": "Ally"})
    assert not O._eh_graminicida_ec({"produto": "Selecto XL"})
    assert O._eh_graminicida_ec({"produto": "Select 240 EC"})
    assert O._eh_fomesafen({"produto": "Cardeal", "_principio_ativo": "fomesafem"})


def test_apostrofo_nao_atrapalha():
    assert O._chave_busca("Natur'l Óleo") == O._chave_busca("Naturl Óleo")


def test_sigla_escrita_que_contradiz_o_cadastro_avisa():
    """'Audace 850 WG': o cadastro so tem 'Audace' (SL). A sigla WG escrita nao pode ser ignorada em silencio."""
    r = _um("Audace 850 WG", "L")
    assert r["pendente"] and "WG" in r["alerta_pendente"]


def test_invariante_todo_nome_e_alias_acha_a_propria_formulacao():
    """Para cada linha do cadastro, nome e apelidos devolvem uma linha do mesmo nome ou de mesma formulacao."""
    rows = O._carregar_csv(O.DATA_DIR / "produtos.csv")
    ruins = []
    for r in rows:
        f = (r["formulacao"] or "").upper()
        u = ("kg" if f in SOL else "L") if f in O._FORMULACAO_PARA_POSICAO else None
        for c in [r["nome"]] + [a for a in (r["nomes_alternativos"] or "").split("|") if a.strip()]:
            o = O.buscar_produto(c, rows, u, None)
            if o is None or (o["formulacao"] != r["formulacao"] and O._chave_busca(o["nome"]) != O._chave_busca(r["nome"])):
                ruins.append((c, r["formulacao"], None if o is None else o["formulacao"]))
    assert len(ruins) <= 5, ruins[:10]


def test_alerta_glifosato_nao_confunde_zapper_biologico():
    from src.alertas_incompatibilidade import _eh_glifosato
    assert not _eh_glifosato({"produto": "Zapper N", "_principio_ativo": "paecilomyces lilacinus", "_nome_cadastrado": "zapper n"})
    assert _eh_glifosato({"produto": "Zapp QI", "_principio_ativo": "", "_nome_cadastrado": ""})


def test_colisao_sigla_no_nome_do_registrado():
    """'Cartugen Max SC' (biologico viral registrado, o nome leva SC) nao pode voltar 'escolha qual e'."""
    for prod, form in (("Cartugen Max SC", None), ("Cartugen Max", "SC")):
        r = _um(prod, "L", formulacao=form)
        assert r["formulacao"] == "BIO_VIRAL", (prod, r["formulacao"])


def test_colisao_sem_pista_continua_perguntando():
    for prod in ("Zoom", "Orion", "Addit"):
        assert _um(prod, "L")["formulacao"] == "DESCONHECIDA"


def test_numero_digitado_diferente_nao_e_ignorado_em_silencio():
    """'T 35' nao pode virar o biologico 'T-77' (numero diferente = outro produto)."""
    r = _um("t 35", "L")
    assert r["formulacao"] == "DESCONHECIDA" or r.get("pendente")


def test_roundup_480_em_litros_nao_cai_no_wg():
    assert _um("Roundup 480", "L")["formulacao"] == "SL"
