"""Simula caldas com produtos do cadastro escritos como o pessoal escreve (erros de ouvido, letras trocadas,
sigla junto) e confere: nada quebra, nada some, a ordem não depende da digitação, 2,4-D vem antes do glifosato SL
e quase tudo é identificado. Tudo local, sem IA."""
import random
import re
from collections import defaultdict

from src import ordenacao as O
from src.ordenacao import _carregar_csv, ordenar_itens, DATA_DIR

POS = O._FORMULACAO_PARA_POSICAO
N = O._chave_busca


def _erro(nome: str, rnd: random.Random) -> str:
    if rnd.random() > 0.4 or len(nome) < 5:
        return nome
    i = rnd.randrange(1, len(nome) - 1)
    t = rnd.choice(["del", "swap", "dup"])
    if t == "del":
        return nome[:i] + nome[i + 1:]
    if t == "swap":
        return nome[:i] + nome[i + 1] + nome[i] + nome[i + 2:]
    return nome[:i] + nome[i] + nome[i:]


def test_simulacao_de_caldas(monkeypatch):
    import src.busca_produto as B
    monkeypatch.setattr(B, "buscar_produto_ia", lambda n: None)
    rows = _carregar_csv(DATA_DIR / "produtos.csv")
    donos = defaultdict(set)
    for r in rows:
        for c in [r["nome"]] + [a for a in r["nomes_alternativos"].split("|") if a]:
            donos[N(c)].add(id(r))
    boas = [r for r in rows if len(N(r["nome"])) >= 5 and len(donos[N(r["nome"])]) == 1
            and not re.search(r"generico|genérico|\(", r["fonte"] + r["nome"], re.I) and (r["formulacao"] in POS or r["formulacao"].startswith(("BIO_", "OLEO")) or r["formulacao"] in ("FERTILIZANTE", "ADJUVANTE"))]
    rnd = random.Random(11)
    total = certo = ruim = 0
    for _ in range(60):
        alvos = rnd.sample(boas, rnd.randint(3, 8))
        itens = [{"produto": _erro(N(a["nome"]), rnd), "dose": 1, "unidade": "kg" if a["formulacao"] in ("WG", "WP", "SG", "SP") else "L", "base": "ha"} for a in alvos]
        if len({i["produto"] for i in itens}) < len(itens):
            continue
        out = ordenar_itens([dict(i) for i in itens])
        assert len(out) == len(itens)
        for it in itens:
            assert any(o.get("produto_digitado", o["produto"]) == it["produto"] for o in out)  # nada some
        embaralhado = [dict(i) for i in itens]
        rnd.shuffle(embaralhado)
        assert [N(o["produto"]) for o in ordenar_itens(embaralhado)] == [N(o["produto"]) for o in out]
        for it, a in zip(itens, alvos):
            o = next(x for x in out if x.get("produto_digitado", x["produto"]) == it["produto"])
            total += 1
            if o["formulacao"] != "DESCONHECIDA" and N(o.get("_nome_cadastrado", "")) == N(a["nome"]):
                certo += 1
            elif o["formulacao"] != "DESCONHECIDA":
                ruim += 1
        g = [i for i, x in enumerate(out) if O._glif_isolado(x)]
        d = [i for i, x in enumerate(out) if O._24d_isolado(x)]
        for gi in g:
            for di in d:
                if out[gi]["formulacao"] == "SL":
                    assert di < gi, [x["produto"] for x in out]
    assert certo / total >= 0.88, (certo, total)
    assert ruim / total <= 0.04, (ruim, total)
