"""Nome digitado errado aparece corrigido na ordem; produtos vindos das sugestões são reconhecidos."""
from src import ordenacao as o


def _um(nome, un="L"):
    return o.ordenar_itens([{"produto": nome, "dose": 1, "unidade": un}])[0]


def test_nome_errado_aparece_corrigido():
    for digitado, esperado in (("roundap", "Roundup"), ("Roudup", "Roundup"), ("Roundap WG", "Roundup WG"),
                               ("crusial", "Crucial"), ("nimbos", "Nimbus")):
        r = _um(digitado)
        assert r["produto"] == esperado, (digitado, r["produto"])
        assert r["produto_digitado"] == digitado


def test_nome_certo_nao_muda():
    for nome in ("Roundup", "Score", "Glifosato", "Engeo Pleno S"):
        assert _um(nome)["produto"] == nome


def test_produtos_das_sugestoes():
    for nome, forma in (("P-51", "FERTILIZANTE"), ("Vital", "FERTILIZANTE"), ("Mo Simbiose", "FERTILIZANTE"),
                        ("Tebuco 430", "SC"), ("Difenoconazol 250", "EC"), ("Metarizium", "BIO_FUNGICO")):
        assert _um(nome)["formulacao"] == forma, nome


def test_nao_inventa_sigla_nem_troca_nome_distante():
    assert _um("Maxcell")["produto"] == "Maxcel"
    assert _um("Mees")["produto"] == "Mees"
    assert _um("Starter Manganês")["produto"] == "Starter Manganês"
    assert _um("Ares")["produto"] == "Ares"
