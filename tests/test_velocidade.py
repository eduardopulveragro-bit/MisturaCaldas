from src.operacao import ler_velocidade


def test_le_velocidade_simples_e_faixa():
    assert ler_velocidade("18") == "18"
    assert ler_velocidade("18,5 km/h") == "18,5"
    assert ler_velocidade("16 a 20") == "16 a 20"
    assert ler_velocidade("16-20km/h") == "16 a 20"


def test_ignora_vazio_ou_sem_sentido():
    for texto in ("", "   ", "rapido", "-5", "0", "1000", "18 L/ha"):
        assert ler_velocidade(texto) is None
