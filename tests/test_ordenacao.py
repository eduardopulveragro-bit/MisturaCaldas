"""
Testes de ordenação baseados em pares.csv.
Cada linha do arquivo é um caso: ordem original → ordem corrigida esperada.
NÃO ajustar as regras para passar nos testes; listar divergências para revisão.
"""
import csv
from pathlib import Path
import pytest

from src.ordenacao import ordenar_itens

DATA_DIR = Path(__file__).parent.parent / "data"


def _carregar_pares() -> list[tuple[list[str], list[str]]]:
    """Lê pares.csv e retorna lista de (original, corrigido)."""
    pares = []
    caminho = DATA_DIR / "pares.csv"
    with open(caminho, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            original = [p.strip() for p in row["ordem_original"].split("|")]
            corrigido = [p.strip() for p in row["ordem_corrigida"].split("|")]
            pares.append((original, corrigido))
    return pares


def _nomes_ordenados(nomes: list[str]) -> list[str]:
    """Converte lista de nomes em itens mínimos, ordena e retorna nomes."""
    itens = [{"produto": n, "dose": 1, "unidade": "L", "base": "ha"} for n in nomes]
    return [it["produto"] for it in ordenar_itens(itens)]


def test_todos_os_pares():
    """
    Roda todos os pares de pares.csv.
    Imprime taxa de acerto e cada divergência para revisão do especialista.
    NÃO falha o suite só por divergências — elas são listadas para revisão.
    """
    pares = _carregar_pares()
    acertos = 0
    divergencias = []

    for i, (original, esperado) in enumerate(pares):
        obtido = _nomes_ordenados(original)
        if obtido == esperado:
            acertos += 1
        else:
            divergencias.append({
                "par": i + 1,
                "original": original,
                "esperado": esperado,
                "obtido": obtido,
            })

    total = len(pares)
    taxa = acertos / total * 100 if total > 0 else 0

    print(f"\n{'=' * 60}")
    print(f"RESULTADO: {acertos}/{total} acertos ({taxa:.1f}%)")
    if divergencias:
        print(f"\nDIVERGÊNCIAS ({len(divergencias)}) — revisar com especialista:")
        for d in divergencias:
            print(f"\n  Par {d['par']}:")
            print(f"    Original : {' → '.join(d['original'])}")
            print(f"    Esperado : {' → '.join(d['esperado'])}")
            print(f"    Obtido   : {' → '.join(d['obtido'])}")
    else:
        print("Nenhuma divergência.")
    print("=" * 60)

    # O teste só falha se NENHUM par passou (indica problema estrutural)
    assert total > 0, "pares.csv está vazio"
    assert acertos > 0, f"Zero acertos em {total} pares — verifique produtos.csv e regras"


# Testes unitários individuais para regressão
@pytest.mark.parametrize("entrada,esperado", [
    (["Score", "Engeo Pleno S"], ["Engeo Pleno S", "Score"]),  # EC(11) antes de SC(8) → errado
    (["Roundup Original DI", "Lannate 25 WP"], ["Lannate 25 WP", "Roundup Original DI"]),  # SL(16) depois de WP(5)
    (["Opera Ultra", "Engeo Pleno S", "Ally"], ["Ally", "Engeo Pleno S", "Opera Ultra"]),
])
def test_ordem_parametrizado(entrada, esperado):
    obtido = _nomes_ordenados(entrada)
    assert obtido == esperado, (
        f"\nEntrada : {entrada}"
        f"\nEsperado: {esperado}"
        f"\nObtido  : {obtido}"
    )


def test_produto_nao_cadastrado():
    """Produto desconhecido deve ficar no final (posicao=999) e pendente=True."""
    itens = [{"produto": "ProdutoXXX_Inexistente", "dose": 1, "unidade": "L", "base": "ha"}]
    resultado = ordenar_itens(itens)
    assert resultado[0]["pendente"] is True
    assert resultado[0]["posicao"] == 999


def test_ordenacao_sem_ia():
    """Garante que ordenar_itens não importa nem chama anthropic."""
    import sys
    # anthropic NÃO deve ser importado pelo módulo de ordenação
    from src import ordenacao
    codigo = Path(ordenacao.__file__).read_text(encoding="utf-8")
    assert "anthropic" not in codigo, "Módulo de ordenação não deve chamar IA"


def test_calculos_taxa():
    """Taxa L/ha = vazão × 600 / (velocidade × faixa)"""
    from src.calculo import calcular_taxa_L_ha
    # 0.8 * 600 / (18 * 17) = 480 / 306 ≈ 1.57
    resultado = calcular_taxa_L_ha(0.8, 18, 17)
    assert abs(resultado - 1.57) < 0.01


def test_calculos_totais():
    """Verifica cálculo de totais por carga."""
    from src.calculo import calcular_totais_por_carga
    itens = [{"produto": "A", "dose": 2.0, "unidade": "L", "base": "ha", "posicao": 8}]
    resultado, ha_por_carga = calcular_totais_por_carga(itens, taxa_L_ha=2.0, volume_tanque_L=2000)
    assert ha_por_carga == 1000.0
    assert resultado[0]["qtd_por_carga"] == 2000.0


def test_24d_vai_antes_do_glifosato_sl():
    """Glifosato SL + 2,4-D (cadastrado como "24-d-dimetilamina"): 2,4-D primeiro, glifosato depois do óleo."""
    assert _nomes_ordenados(["Adjuvante", "Roundup Transorb R", "Óleo Vegetal", "Decorum"]) == [
        "Adjuvante", "Decorum", "Óleo Vegetal", "Roundup Transorb R"]
    assert _nomes_ordenados(["Roundup Transorb R", "24-D 806 SL Crotect"]) == ["24-D 806 SL Crotect", "Roundup Transorb R"]


def test_glifosato_wg_com_24d_mantem_wg_primeiro():
    assert _nomes_ordenados(["Decorum", "Glifosato WG"]) == ["Glifosato WG", "Decorum"]


def test_24d_de_varias_marcas_e_escritas_vai_antes_do_glifosato_sl():
    for d in ["24D", "2,4-D", "U 46", "Herbi D 480", "DMA 806 BR", "Aminol 806", "Decorum"]:
        o = _nomes_ordenados(["Roundup Original Mais", d, "Óleo mineral"])
        assert o.index(d) < o.index("Roundup Original Mais"), (d, o)


def test_hifen_vale_como_espaco_na_busca():
    from src.ordenacao import _chave_busca
    assert _chave_busca("Herbi D-480") == _chave_busca("herbi d 480")


def test_erros_de_escrita_comuns_acham_o_produto_certo():
    """Quem escreve errado (de ouvido, letra a menos, letra trocada, espaço) ainda cai no produto certo, pedindo confirmação."""
    import src.busca_produto as B
    from src.ordenacao import _carregar_csv, buscar_produto, DATA_DIR
    produtos = _carregar_csv(DATA_DIR / "produtos.csv")
    casos = [("cletodin", "L", "Cletodim"), ("Vertimek", "L", "Vertimec"), ("zafera", "kg", "Zafera"), ("afera", "kg", "Zafera"),
             ("select frce", "L", "Select Force"), ("torban puls", "L", "Torban Plus"), ("sphere mx", "L", "Sphere Max"),
             ("Stiger WG", "kg", "Stinger WG"), ("actrom", "L", "Actron"), ("azimute", "L", "Azimut")]
    for digitado, unidade, esperado in casos:
        achado = buscar_produto(digitado, produtos, unidade, None)
        assert achado is not None and achado["nome"] == esperado, (digitado, achado and achado["nome"])


def test_nome_ambiguo_nao_chuta():
    from src.ordenacao import _carregar_csv, buscar_produto, DATA_DIR
    produtos = _carregar_csv(DATA_DIR / "produtos.csv")
    assert buscar_produto("xyzabc", produtos, "L", None) is None


def test_caixa_de_busca_sugere_por_som_e_entende_a_categoria():
    """'mes oleo' (Mess, escrito errado com o tipo junto) e erros de escrita aparecem nas sugestões."""
    from src.ordenacao import _carregar_csv, sugerir_aproximados, DATA_DIR
    produtos = _carregar_csv(DATA_DIR / "produtos.csv")
    nomes = [p["nome"] for p, _ in sugerir_aproximados(["mes"], produtos, aceita=lambda p: p["formulacao"].startswith("OLEO"))]
    assert nomes[:1] == ["Mess"], nomes
    assert "Zafera" in [p["nome"] for p, _ in sugerir_aproximados(["zafra"], produtos)]


def test_alertas_reconhecem_marca_comercial_pelo_principio_ativo(monkeypatch):
    """Rumo (mancozebe), Decorum (2,4-D) e Zafera (glifosato) disparam os mesmos alertas que o nome genérico."""
    import src.busca_produto as B
    from src.alertas_incompatibilidade import verificar_incompatibilidades
    monkeypatch.setattr(B, "buscar_produto_ia", lambda n: None)

    def alertas(nomes, vazao=None):
        itens = [{"produto": n, "dose": 1, "unidade": "L", "base": "ha"} for n in nomes]
        return verificar_incompatibilidades(ordenar_itens(itens), vazao)

    assert any("Rumo" in a["mensagem"] for a in alertas(["Rumo", "Roundup Original Mais"]))
    assert alertas(["Decorum", "Roundup Transorb R"], 40) == []  # alerta de vazão baixa foi retirado
    assert not any("VAZÃO" in a["mensagem"] for a in alertas(["Rumo", "Roundup Original Mais"], 40))
    assert any(a["nivel"] == "alto" for a in alertas(["Unizeb Gold", "Zafera"]))


def test_mesmo_nome_em_categorias_diferentes_pergunta_qual_e(monkeypatch):
    """Zoom existe como óleo (Nufarm) e como fungicida SC: sem sigla o app pergunta; a escolha ou a sigla decidem."""
    import src.busca_produto as B
    monkeypatch.setattr(B, "buscar_produto_ia", lambda n: None)

    def run(nome, usr=None):
        return ordenar_itens([{"produto": nome, "dose": 1, "unidade": "L", "base": "ha"}], usr)[0]

    assert run("Zoom")["formulacao"] == "DESCONHECIDA" and "nome igual" in run("Zoom")["alerta_pendente"]
    assert run("Zoom", {"Zoom": "OLEO"})["formulacao"] == "OLEO_MINERAL"
    assert run("Zoom", {"Zoom": "SC"})["formulacao"] == "SC"
    assert run("zoom sc")["formulacao"] == "SC" and run("Zoom óleo")["formulacao"] == "OLEO_MINERAL"
    assert run("Kraton")["formulacao"] == "EC"  # Kraton é lufenuron, não adjuvante
