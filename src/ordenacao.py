"""
Motor de ordenação — SEM IA. Usa produtos.csv e regras_ordem.csv.
A IA extrai dados (inclusive formulação); o CÓDIGO decide a ordem.
"""
import csv
import re
import unicodedata
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).parent.parent / "data"

# Mapa formulação → posição (extraído de regras_ordem.csv)
_FORMULACAO_PARA_POSICAO = {
    "SG": 3, "SP": 4, "WP": 5, "WG": 6, "EG": 6,
    "CS": 7, "ZC": 7, "SC": 8, "OD": 9, "SE": 10,
    "EC": 11, "EO": 13, "EW": 14, "ME": 15, "SL": 16,
}


_CSV_CACHE: dict = {}


def _carregar_csv(caminho: Path) -> list[dict]:
    """Lê o CSV; reaproveita a leitura enquanto o arquivo não mudar (o catálogo tem milhares de linhas)."""
    chave = str(caminho)
    try:
        mtime = Path(caminho).stat().st_mtime_ns
    except OSError:
        mtime = None
    guardado = _CSV_CACHE.get(chave)
    if guardado and mtime is not None and guardado[0] == mtime:
        return guardado[1]
    with open(caminho, encoding="utf-8", newline="") as f:
        linhas = list(csv.DictReader(f))
    if mtime is not None:
        _CSV_CACHE[chave] = (mtime, linhas)
    return linhas


def _normalizar(texto: str) -> str:
    texto = texto.lower().strip()
    nfkd = unicodedata.normalize('NFKD', texto)
    return ''.join(c for c in nfkd if not unicodedata.category(c).startswith('M'))


_FORM_SOLIDA = {"WG", "WP", "SG", "SP", "EG"}
_FORM_LIQUIDA = {"SL", "SC", "EC", "EW", "ME", "SE", "OD", "CS", "EO", "ZC"}
_FORM_OLEO = {"OLEO", "OLEO_MINERAL", "OLEO_VEGETAL", "OLEO_LARANJA"}


def _melhor_match(matches: list[dict], unidade: str | None) -> dict:
    """Quando há vários matches, usa a unidade da dose para desambiguar."""
    if len(matches) == 1 or not unidade:
        return matches[0]
    u = unidade.lower()
    eh_solida = u in ("kg", "g", "gr")
    for p in matches:
        form = (p.get("formulacao") or "").upper()
        if eh_solida and form in _FORM_SOLIDA:
            return p
        if not eh_solida and form in _FORM_LIQUIDA:
            return p
    return matches[0]


_OLEO_GENERICO = {
    "nome": "Óleo", "nomes_alternativos": "Oleo|óleo|oleo",
    "registro_mapa": "", "formulacao": "OLEO", "posicao": "12",
    "fonte": "generico", "data_conferencia": "", "principio_ativo": "",
}

_SIGLAS_NOME = {"sc", "ec", "wg", "sl", "wp", "se", "cs", "gr", "ew", "od", "fs", "sp", "sg", "me", "eo", "eg", "zc"}


@lru_cache(maxsize=None)
def _tokens_base(texto_norm: str) -> tuple:
    """Palavras do nome sem sigla de formulação nem concentração ('select 240 ec' -> ('select',))."""
    return tuple(t for t in texto_norm.split() if t not in _SIGLAS_NOME and not re.fullmatch(r"[\d,.%]+", t))


def _chave_busca(texto: str) -> str:
    """Nome normalizado para comparar: sem acento/maiúscula, espaço duplicado ou hífen ('U-46' = 'U 46', 'Herbi D-480' = 'Herbi D 480')."""
    return " ".join(_normalizar(texto).replace("'", "").replace("’", "").replace("-", " ").split())


_CAND_CACHE: dict = {"ref": None, "val": None}


def _candidatos(produtos: list[dict]) -> list[tuple[str, dict]]:
    if _CAND_CACHE["ref"] is produtos:
        return _CAND_CACHE["val"]
    out = []
    for p in produtos:
        for c in [p["nome"]] + str(p.get("nomes_alternativos") or "").split("|"):
            n = _chave_busca(c)
            if n:
                out.append((n, p))
    _CAND_CACHE["ref"], _CAND_CACHE["val"] = produtos, out
    return out


def _linhas_unicas(linhas: list[dict]) -> list[dict]:
    vistos, saida = set(), []
    for p in linhas:
        if id(p) not in vistos:
            vistos.add(id(p)); saida.append(p)
    return saida


def _eh_generico(p: dict, chave: str) -> bool:
    """O nome digitado é só o ingrediente ativo ('glifosato', 'mancozeb'), não uma marca?"""
    if "generico" in _normalizar(p.get("fonte") or ""):
        return True
    ativos = {_normalizar(a).strip() for a in re.split(r"[+/]", p.get("principio_ativo") or "")}
    if chave in ativos or any(chave == a.split(" ")[0] or (len(chave) >= 5 and a.startswith(chave)) for a in ativos if a):
        return True
    ck = _ai_chave(chave)
    return len(ck) >= 5 and any(_ai_chave(a) == ck for a in ativos if a)


def _ai_chave(texto: str) -> str:
    """Ingrediente ativo em forma canônica (sem sal/parênteses/hífen, grafia pelo som, sem a vogal/'m'/'n' final):
    'nicossulfurom' = 'nicosulfuron', 'diflubenzurom' = 'diflubenzuron', 'captana' = 'captano', 'fomesafem' = 'fomesafen'."""
    t = re.sub(r"\(.*?\)", " ", _normalizar(texto or ""))
    t = re.sub(r"[\s,\-]+", "", t)
    t = _fon(t) if t else ""
    return re.sub(r"[aiumn]$", "", t)


def _formas_do_ingrediente(alvo: str, unidade: str | None, produtos: list[dict]) -> dict[str, int]:
    """Quantas linhas do cadastro têm esse ingrediente ativo (sozinho), por formulação compatível com a unidade."""
    contagem: dict[str, int] = {}
    if not alvo:
        return contagem
    for r in produtos:
        f = (r.get("formulacao") or "").upper()
        pa = r.get("principio_ativo") or ""
        if f in _FORMULACAO_PARA_POSICAO and "+" not in pa and _ai_chave(pa) == alvo and not _conflita(r, unidade, None):
            contagem[f] = contagem.get(f, 0) + 1
    return contagem


def _generico_pela_unidade(p: dict, unidade: str | None, produtos: list[dict]) -> dict | None:
    """Nome só do ingrediente ativo ('fipronil') com dose em mL/L ou kg/g, mas o cadastro só tem a formulação oposta
    na linha achada: usa a formulação mais comum, entre os produtos com esse ingrediente, que combina com a unidade.
    (O ingrediente é comparado pela grafia canônica: 'nicosulfuron' e 'nicossulfurom' são o mesmo.)"""
    pa = p.get("principio_ativo") or ""
    if "+" in pa:
        return None
    contagem = _formas_do_ingrediente(_ai_chave(pa), unidade, produtos)
    if not contagem:
        return None  # o cadastro não tem esse ingrediente na formulação da unidade: fica a linha achada
    form = max(contagem, key=lambda f: (contagem[f], f))
    achado = dict(p)
    achado.update(formulacao=form, posicao=str(_FORMULACAO_PARA_POSICAO[form]), _forma_unidade=True)
    return achado


def _conflita(p: dict, unidade: str | None, formulacao_msg: str | None) -> bool:
    """O produto achado contradiz a sigla escrita na mensagem ou a unidade da dose?"""
    form = (p.get("formulacao") or "").upper()
    sigla = (formulacao_msg or "").strip().upper()
    # "Nitrato de Calcio SL": a sigla escrita não contradiz categorias (fertilizante, bio, óleo, adjuvante)
    if sigla.lower() in _SIGLAS_NOME and form in _FORMULACAO_PARA_POSICAO and sigla != form:
        return True
    u = (unidade or "").lower()
    if u in ("kg", "g", "gr") and form in _FORM_LIQUIDA:
        return True
    if u in ("l", "lt", "ml") and form in _FORM_SOLIDA:
        return True
    return False


def _distancia(a: str, b: str) -> int:
    """Distância de edição (inserir, apagar, trocar uma letra ou trocar duas letras vizinhas de lugar)."""
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[-1][-1]


def _sigla_dica(chave: str, formulacao_msg: str | None) -> str | None:
    """Sigla de formulação que o usuário indicou: a da mensagem ou a escrita junto do nome."""
    sig = (formulacao_msg or "").strip().lower()
    if sig in _SIGLAS_NOME:
        return sig.upper()
    return next((t.upper() for t in chave.split() if t in _SIGLAS_NOME), None)


def _aproximado(chave: str, cands: list[tuple[str, dict]], unidade, formulacao_msg) -> dict | None:
    """Erro de digitação óbvio ('Roudp' -> 'Roundup'): só aceita um candidato claramente melhor que os demais."""
    if len(chave) < 5:
        return None
    ntok = len(chave.split())
    pontuados: dict[str, tuple[int, float, list[dict]]] = {}
    palavras = chave.split()
    for n, p in cands:
        if n[:1] != chave[:1] or abs(len(n) - len(chave)) > 3 or len(n.split()) != ntok:
            continue
        # palavra curta ou número diferente é outro produto (sulfato de mn x zn, 240 x 480), não erro de digitação
        if any(a != b and (min(len(a), len(b)) < 4 or any(c.isdigit() for c in a + b) or _distancia(a, b) > 2)
               for a, b in zip(palavras, n.split())):
            continue
        dist = _distancia(chave, n)
        r = SequenceMatcher(None, chave, n).ratio()
        if r >= 0.8 or dist <= 1:
            atual = pontuados.setdefault(n, (dist, r, []))
            atual[2].append(p)
    if not pontuados:
        return None
    ordem = sorted(pontuados.items(), key=lambda kv: (kv[1][0], -kv[1][1]))
    melhor_txt, (d1, r1, linhas) = ordem[0]
    linhas = _linhas_unicas(linhas)
    hint = _sigla_dica(chave, formulacao_msg)
    if hint and len({(p.get("formulacao") or "").upper() for p in linhas}) > 1:
        filtradas = [p for p in linhas if (p.get("formulacao") or "").upper() == hint]
        linhas = filtradas or linhas
    escolhido = _melhor_match(linhas, unidade)
    if _conflita(escolhido, unidade, hint):
        return None
    for txt, (d2, r2, outras) in ordem[1:]:
        if (d2 <= d1 or r1 - r2 < 0.04) and any((o.get("formulacao") or "") != (escolhido.get("formulacao") or "") for o in outras):
            return None
    achado = dict(escolhido)
    achado["_corrigido_para"] = escolhido["nome"]
    return achado


@lru_cache(maxsize=None)
def _fon(palavra: str) -> str:
    """Como o nome SOA (c=k=qu, s=z=ss, x=ch, y=i, ph=f, h mudo, lh/nh, o~u, e~i): para casar erro de escrita de ouvido."""
    t = palavra
    for a, b in (("ph", "f"), ("th", "t"), ("ck", "k"), ("qu", "k"), ("ch", "x"), ("sh", "x"), ("lh", "li"), ("nh", "ni"),
                 ("gu", "g"), ("ss", "s"), ("sc", "s")):
        t = t.replace(a, b)
    t = re.sub(r"c(?=[ei])", "s", t)
    t = re.sub(r"g(?=[ei])", "j", t)
    t = t.replace("c", "k").replace("z", "s").replace("y", "i").replace("w", "v").replace("h", "")
    t = t.replace("o", "u").replace("e", "i")
    return re.sub(r"(.)\1+", r"\1", t)


_FON_CACHE: dict = {"ref": None, "val": None}


def _bigramas(t: str) -> frozenset:
    return frozenset(t[i:i + 2] for i in range(len(t) - 1))


def _chaves_fonicas(cands: list[tuple[str, dict]]) -> list[tuple[str, frozenset, tuple, dict, str, bool]]:
    if _FON_CACHE["ref"] is cands:
        return _FON_CACHE["val"]
    out = []
    for n, p in cands:
        base = _tokens_base(n)
        if not base:
            continue
        k = "".join(_fon(t) for t in base)
        nums = tuple(t for t in n.split() if re.fullmatch(r"[\d,.%]+", t))
        out.append((k, _bigramas(k), nums, p, " ".join(base), n == _chave_busca(p["nome"])))
    _FON_CACHE["ref"], _FON_CACHE["val"] = cands, out
    return out


_AMBIGUO = {"_ambiguo": True}


def _fonetico(chave: str, cands: list[tuple[str, dict]], unidade, formulacao_msg, produtos=None, recursivo=True) -> dict | None:
    """Erro de escrita de ouvido ('Roundape', 'Zafera' -> 'Zaphyra', 'Kolisio'): compara pelo som, ignorando espaço,
    sigla e concentração. Só aceita se UM nome ficar claramente mais perto (no som e, no empate, nas letras).
    Devolve None se nada parece; _AMBIGUO se há dois nomes igualmente parecidos (não chuta)."""
    chave = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", chave)  # 'zura806sl' -> 'zura 806 sl'
    base = _tokens_base(chave)
    nums = tuple(t for t in chave.split() if re.fullmatch(r"[\d,.%]+", t))
    if not base:
        return None
    qk = "".join(_fon(t) for t in base)
    variantes = [(qk, "".join(base))]
    base_sem_soltas = [t for t in base if len(t) > 2]  # sigla errada ('700 g', 'glifosato wj', 'coh w albaugh')
    if base_sem_soltas and len(base_sem_soltas) != len(base):
        variantes.append(("".join(_fon(t) for t in base_sem_soltas), "".join(base_sem_soltas)))
    for v, cru in list(variantes):
        sufixo = next((sg for sg in _SIGLAS_NOME if v.endswith(_fon(sg)) and len(v) - len(_fon(sg)) >= 6), None)
        if sufixo:
            variantes.append((v[: -len(_fon(sufixo))], cru[: -len(sufixo)]))  # sigla colada no fim ('elatusarcsc')
    perto: list[tuple[int, dict, str, str, bool, bool]] = []  # (distancia no som, linha, letras do cadastro, letras digitadas, é o nome e não apelido)
    for q, cru_q in variantes:
        L = len(q)
        if L < 3 or (L == 3 and len(cru_q) < 4):
            continue  # som de 3 letras só vale para nome escrito com 4+ letras ('mees' = 'mess')
        tol = 0 if L == 3 else 1 if L <= 8 else 2 if L <= 14 else 3
        bq = _bigramas(q)
        for k, bk, cn, p, base_c, eh_nome in _chaves_fonicas(cands):
            cru_c = base_c.replace(" ", "")
            if abs(len(k) - L) > tol or (L == 4 and k[:1] != q[:1]) or (L == 3 and k != q):
                continue
            if nums and cn and not set(nums) <= set(cn):
                continue  # número diferente = outro produto (240 x 480)
            if len(bq & bk) < min(L, len(k)) - 1 - 3 * tol:
                continue
            d = 0 if k == q else _distancia(q, k)
            if d <= tol:
                perto.append((d, p, base_c, cru_q, eh_nome, bool(nums and cn and set(nums) <= set(cn))))
    if not perto:
        return None
    melhor = min(d for d, *_ in perto)
    bases_perto: set[str] = set()
    por_linha: dict[int, tuple[float, dict]] = {}  # uma entrada por produto, com a melhor semelhança de letras
    for d, p, base_c, cru_q, eh_nome, num_ok in perto:
        if d == melhor:
            # nome pesa mais que apelido; o número digitado (720, 240...) pesa mais ainda
            r = SequenceMatcher(None, cru_q, base_c.replace(" ", "")).ratio() + (0.08 if eh_nome else 0.0) + (0.12 if num_ok else 0.0)
            if id(p) not in por_linha or r > por_linha[id(p)][0]:
                por_linha[id(p)] = (r, p)
            bases_perto.add(base_c)
    candidatos = sorted(por_linha.values(), key=lambda v: -v[0])
    nomes = {_normalizar(p["nome"]) for _, p in candidatos}
    hint = _sigla_dica(chave, formulacao_msg)
    if len(bases_perto) == 1 and len(nomes) > 1 and recursivo and produtos:
        # mesma marca em versões diferentes ('Vertimec' x 'Vertimec 18 EC'): resolve como se o nome estivesse certo
        pedido = " ".join([next(iter(bases_perto)), *nums] + ([hint.lower()] if hint else []))  # mantém número e sigla digitados
        r = buscar_produto(pedido, produtos, unidade, formulacao_msg, _colada=False)
        if r:
            r = dict(r)
            r["_corrigido_para"] = r["nome"]
            return r
    if len(nomes) > 1:
        sem_conflito = [v for v in candidatos if not _conflita(v[1], unidade, None)]  # kg/g descarta líquido, L/mL descarta sólido
        candidatos = sem_conflito or candidatos
        nomes = {_normalizar(p["nome"]) for _, p in candidatos}
    if len(nomes) > 1:
        formas = {(p.get("formulacao") or "").upper() for _, p in candidatos}
        if len(formas) > 1:
            # a sigla escrita junto ('Stiger WG') tira o empate se só um nome tem essa formulação
            com_sigla = [v for v in candidatos if hint and (v[1].get("formulacao") or "").upper() == hint]
            if len({_normalizar(p["nome"]) for _, p in com_sigla}) == 1:
                candidatos = com_sigla
            elif len(candidatos) > 1 and candidatos[0][0] - candidatos[1][0] < 0.06:
                # nomes igualmente parecidos e formulações diferentes: melhor perguntar do que chutar
                # (se a semelhança é fraca, 2+ letras de diferença, deixa a regra do prefixo decidir)
                return _AMBIGUO if melhor <= 1 else None
            else:
                candidatos = candidatos[:1]
        else:
            candidatos = candidatos[:1]  # mesma formulação: a ordem da calda não muda; vale o mais parecido (com confirmação)
    linhas = _linhas_unicas([p for _, p in candidatos])
    hint = _sigla_dica(chave, formulacao_msg)
    if hint and len({(p.get("formulacao") or "").upper() for p in linhas}) > 1:
        linhas = [p for p in linhas if (p.get("formulacao") or "").upper() == hint] or linhas
    escolhido = _melhor_match(linhas, unidade)
    if _conflita(escolhido, unidade, hint):
        return None
    achado = dict(escolhido)
    achado["_corrigido_para"] = escolhido["nome"]
    return achado


def sugerir_aproximados(tokens: list[str], produtos: list[dict], aceita=None, limite: int = 8) -> list[tuple[dict, str]]:
    """Lista de sugestões para a caixa de busca quando nada casa 'ao pé da letra': compara pelo som, aceita erro de
    escrita e prefixo ('mes' -> Mess, 'kolisio' -> Colisio). Devolve [(linha, nome_que_casou)], mais parecidos primeiro."""
    base = _tokens_base(" ".join(tokens))
    q = "".join(_fon(t) for t in base)
    L = len(q)
    if L < 3:
        return []
    tol = 0 if L == 3 else 1 if L <= 8 else 2 if L <= 14 else 3
    melhores: dict[int, tuple[tuple, dict, str]] = {}
    for k, bk, cn, p, base_c, eh_nome in _chaves_fonicas(_candidatos(produtos)):
        if aceita and not aceita(p):
            continue
        if k == q:
            d = 0.0
        elif L >= 4 and k.startswith(q):
            d = 0.5  # ainda digitando
        elif L > 3 and abs(len(k) - L) <= tol and _distancia(q, k) <= tol:
            d = float(_distancia(q, k))
        else:
            continue
        pontos = (d, 0 if eh_nome else 1, len(k))
        if id(p) not in melhores or pontos < melhores[id(p)][0]:
            melhores[id(p)] = (pontos, p, base_c)
    return [(p, b) for _, p, b in sorted(melhores.values(), key=lambda v: v[0])[:limite]]


_AI_CACHE: dict = {"ref": None, "val": None}


def _mapa_ingredientes(produtos: list[dict]) -> dict[str, list[dict]]:
    """Ingrediente ativo canônico (só os de um ativo e de defensivo de calda) -> linhas do cadastro."""
    if _AI_CACHE["ref"] is produtos:
        return _AI_CACHE["val"]
    mapa: dict[str, list[dict]] = {}
    for r in produtos:
        pa = r.get("principio_ativo") or ""
        if (r.get("formulacao") or "").upper() in _FORMULACAO_PARA_POSICAO and pa and "+" not in pa:
            k = _ai_chave(pa)
            if len(k) >= 5:
                mapa.setdefault(k, []).append(r)
    _AI_CACHE["ref"], _AI_CACHE["val"] = produtos, mapa
    return mapa


def _por_ingrediente(chave: str, unidade: str | None, produtos: list[dict]) -> dict | None:
    """'acetamiprido', 'metamifope': nome é só o ingrediente ativo e o cadastro não tem linha com esse nome.
    Usa a formulação mais comum desse ingrediente que combina com a unidade da dose (sempre pede confirmação)."""
    k = _ai_chave(chave)
    linhas = _mapa_ingredientes(produtos).get(k) if len(k) >= 5 else None
    if not linhas:
        return None
    contagem = _formas_do_ingrediente(k, unidade, produtos)
    sem_unidade = not contagem
    if sem_unidade:  # nenhuma formulação compatível com a unidade: mostra a mais comum e avisa
        contagem = {}
        for r in linhas:
            f = (r.get("formulacao") or "").upper()
            contagem[f] = contagem.get(f, 0) + 1
    form = max(contagem, key=lambda f: (contagem[f], f))
    base = next(r for r in linhas if (r.get("formulacao") or "").upper() == form)
    achado = dict(base)
    achado.update(formulacao=form, posicao=str(_FORMULACAO_PARA_POSICAO[form]), registro_mapa="", nome=chave.title(),
                  nomes_alternativos="", fonte="nome genérico (ingrediente ativo do cadastro)", data_conferencia="pendente",
                  _alerta=(f"nome genérico — só cadastrado como {form}, mas a unidade é {unidade} — confirme a formulação"
                           if sem_unidade and unidade else f"nome genérico — formulação {form} (a mais comum desse ingrediente) — confirme"))
    return achado


def _por_prefixo(chave: str, cands: list[tuple[str, dict]], unidade, formulacao_msg) -> dict | None:
    """'Premio Star' -> 'Premio': o nome cadastrado é o começo do que foi digitado (variante da mesma marca).
    Não vale o inverso nem o meio do nome ('Now Force' não é 'Force'; 'Azimut' não é 'Azimut Supra')."""
    q = _tokens_base(chave)
    if len(q) < 2:
        return None
    achados = []
    for n, p in cands:
        c = _tokens_base(n)
        # nome com concentração ("Platinum 600 FS") já é uma variante específica, não vale como a marca "Platinum"
        if (0 < len(c) < len(q) and q[:len(c)] == c and len(" ".join(c)) >= 4
                and not any(re.fullmatch(r"[\d,.%]+", t) for t in n.split())):
            achados.append((len(c), p))
    if not achados:
        return None
    maior = max(t for t, _ in achados)
    linhas = _linhas_unicas([p for t, p in achados if t == maior])
    if len({(p.get("formulacao") or "").upper() for p in linhas}) != 1:
        return None
    escolhido = _melhor_match(linhas, unidade)
    if _conflita(escolhido, unidade, _sigla_dica(chave, formulacao_msg)):
        return None
    achado = dict(escolhido)
    achado["_corrigido_para"] = escolhido["nome"]
    return achado


def buscar_produto(nome: str, produtos: list[dict], unidade: str | None = None, formulacao_msg: str | None = None,
                   _colada: bool = True) -> dict | None:
    """Acha o produto pelo nome ou apelido cadastrado.
    1) nome idêntico; 2) mesmo nome ignorando sigla/concentração; 3) erro de digitação óbvio.
    Nome que apenas CONTÉM outro não vale: 'Now Force' não é 'Force' e 'Azimut' não é 'Azimut Supra'.
    Quando há mais de um achado, a unidade da dose (kg/g → sólido, L/mL → líquido) desempata."""
    chave = _chave_busca(nome)
    # Óleo genérico: "oleo" / "óleo" / "oil" sem qualificador → sempre OLEO
    cands = _candidatos(produtos)
    if chave in ("oleo", "oil") or (4 <= len(chave) <= 5 and " " not in chave and _distancia(chave, "oleo") <= 1
                                    and not any(n == chave for n, _ in cands)):
        return _OLEO_GENERICO  # inclui "olio", "oleu", "oelo" (mas não o produto "Olea")

    exatos = _linhas_unicas([p for n, p in cands if n == chave])
    if exatos:
        # quem digita o nome exato de um produto cai na linha dele, não na que só o tem como apelido
        donos_do_nome = [p for p in exatos if _chave_busca(p["nome"]) == chave]
        if donos_do_nome:
            exatos = donos_do_nome
        sig = (formulacao_msg or "").strip().lower()
        if sig in _SIGLAS_NOME:
            mesmos = [p for p in exatos if (p.get("formulacao") or "").lower() == sig]
            if mesmos:
                return _melhor_match(mesmos, unidade)
            # "Glifosato" + "wg" na mensagem: procura o cadastro "glifosato wg"
            com_sigla = _linhas_unicas([p for n, p in cands if n == f"{chave} {sig}"])
            if com_sigla:
                return _melhor_match(com_sigla, unidade)
            # nome genérico (ingrediente ativo) com outra formulação escrita: vale a formulação da mensagem
            if all(_eh_generico(p, chave) for p in exatos):
                achado = dict(exatos[0])
                achado.update(formulacao=sig.upper(), posicao=str(_FORMULACAO_PARA_POSICAO[sig.upper()]), _forma_msg=True)
                return achado
        escolhido = _melhor_match(exatos, unidade)
        if _conflita(escolhido, unidade, None) and all(_eh_generico(p, chave) for p in exatos):
            ajustado = _generico_pela_unidade(escolhido, unidade, produtos)
            if ajustado:
                return ajustado
        return escolhido

    base = _tokens_base(chave)
    if base:
        pares_todos = [(n, p) for n, p in cands if _tokens_base(n) == base]
        so_nome = [(n, p) for n, p in pares_todos if n == _chave_busca(p["nome"])]
        digitados = {t for t in chave.split() if re.fullmatch(r"[\d,.%]+", t)}

        def _filtra_numero(lista):
            if not digitados:
                return lista
            # "aldicarb 15" prefere a linha que tem o 15, não a do 150
            com_numero = [(n, p) for n, p in lista if digitados <= set(n.split())]
            if com_numero:
                return com_numero
            if len(" ".join(base)) < 4:
                # nome curto + número que não existe no cadastro ('T 35' x 'T-77'): é outro produto, não erro de digitação
                return [(n, p) for n, p in lista if not any(re.fullmatch(r"[\d,.%]+", t) for t in n.split())]
            return lista  # nome longo: o número pode ser só erro de digitação ('Rufast 1000 EC' = 'Rufast 100 EC')

        pares = _filtra_numero(so_nome or pares_todos)  # a linha que TEM esse nome vale mais que a que só o tem como apelido
        iguais = _linhas_unicas([p for _, p in pares])
        if iguais and unidade and all(_conflita(p, unidade, None) for p in iguais):
            # 'Roundup 480' em litros: o cadastro de nome igual é WG, mas um apelido da versão líquida combina com a unidade
            alt = _linhas_unicas([p for _, p in _filtra_numero(pares_todos) if not _conflita(p, unidade, None)])
            iguais = alt or iguais
        if iguais:
            if len({(p.get("formulacao") or "").upper() for p in iguais}) == 1:
                escolhido = _melhor_match(iguais, unidade)
                if _conflita(escolhido, unidade, None) and all(_eh_generico(p, chave) for p in iguais):
                    ajustado = _generico_pela_unidade(escolhido, unidade, produtos)  # 'captana' em mL não pode ser o WP
                    if ajustado:
                        return ajustado
                # a sigla escrita ('Audace 850 WG') contradiz o único cadastro achado ('Audace' = SL): não é em silêncio
                dica = _sigla_dica(chave, formulacao_msg)
                forma = (escolhido.get("formulacao") or "").upper()
                if dica and dica in _FORMULACAO_PARA_POSICAO and forma in _FORMULACAO_PARA_POSICAO and dica != forma:
                    escolhido = dict(escolhido)
                    escolhido["_alerta"] = f"você escreveu {dica}, mas o cadastro de {escolhido['nome']} é {forma} — confirme"
                return escolhido
            # linhas com formulações diferentes: vale a sigla escrita junto do nome ou na mensagem
            dicas = {t.upper() for t in chave.split() if t in _SIGLAS_NOME}
            if formulacao_msg:
                dicas.add(formulacao_msg.strip().upper())
            filtradas = [p for p in iguais if (p.get("formulacao") or "").upper() in dicas]
            if filtradas and len({(p.get("formulacao") or "").upper() for p in filtradas}) == 1:
                return _melhor_match(filtradas, unidade)

    # Só o ingrediente ativo ('acetamiprido'), sem linha com esse nome: formulação pela unidade, com confirmação
    # (antes da busca aproximada, que trocaria 'metiram' por um biológico de nome parecido)
    por_ingr = _por_ingrediente(chave, unidade, produtos) if _colada else None
    if por_ingr:
        return por_ingr

    # "Adjuvante <marca desconhecida>": cai no adjuvante genérico
    if chave.startswith("adjuvante "):
        generico = next((p for p in produtos if _normalizar(p["nome"]).startswith("adjuvante (generico")), None)
        if generico:
            return generico

    # sigla colada no nome ("NimitzEC"): separa e procura de novo, só aceita se a formulação bater
    if _colada:
        palavras = chave.split()
        m = re.fullmatch(r"(.{4,}?)(sc|ec|wg|sl|wp|se|cs|od|sg|sp|ew|me|eo)", palavras[-1]) if palavras else None
        if m:
            sep = " ".join(palavras[:-1] + [m.group(1)])
            r = buscar_produto(sep + " " + m.group(2), produtos, unidade, m.group(2).upper(), _colada=False)  # 'cypressec' -> 'cypress ec'
            if not (r and (r.get("formulacao") or "").upper() == m.group(2).upper()):
                r = buscar_produto(sep, produtos, unidade, m.group(2).upper(), _colada=False)
            if r and (r.get("formulacao") or "").upper() == m.group(2).upper():
                return r

    colado = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", chave)  # 'maxapac250' -> 'maxapac 250'
    if colado != chave and _colada:
        r = buscar_produto(colado, produtos, unidade, formulacao_msg, _colada=False)
        if r:
            return r
    por_prefixo = _por_prefixo(chave, cands, unidade, formulacao_msg)
    por_som = _fonetico(chave, cands, unidade, formulacao_msg, produtos, _colada)
    if por_som is _AMBIGUO:
        return None  # dois nomes igualmente parecidos: melhor perguntar do que chutar
    if por_som:
        # "Torban Puls" começa com "Torban", mas o nome inteiro é parecido com "Torban Plus": vale o mais completo
        return por_som
    return por_prefixo or _aproximado(chave, cands, unidade, formulacao_msg)


def _posicao_por_formulacao(formulacao: str | None) -> int | None:
    """Converte sigla de formulação para posição na ordem de adição."""
    if not formulacao:
        return None
    return _FORMULACAO_PARA_POSICAO.get(formulacao.strip().upper())


_FORM_ESPECIAL_POSICAO = {
    "OLEO": 12, "OLEO_MINERAL": 12, "OLEO_VEGETAL": 12, "OLEO_LARANJA": 12,
    "ADJUVANTE": 2, "FERTILIZANTE": 18,
    "CONDICIONADOR": 2, "ANTIESPUMANTE": 19,
    "BIO_BACTERIANO": 20, "BIO_FUNGICO": 21, "BIO_VIRAL": 22,
}


def _eh_auxiliar_de_calda(p: dict) -> bool:
    f = (p.get("formulacao") or "").upper()
    return f in ("ADJUVANTE", "FERTILIZANTE") or f.startswith("OLEO")


def _colisao_categoria(nome: str, produtos: list[dict]) -> list[dict]:
    """O mesmo nome existe como adjuvante/óleo/fertilizante E como produto registrado (ex.: Zoom óleo x Zoom fungicida)?
    Devolve as linhas em conflito (vazio se não há conflito)."""
    base = _tokens_base(_chave_busca(nome))
    if not base:
        return []
    linhas = _linhas_unicas([p for n, p in _candidatos(produtos) if _tokens_base(n) == base])
    registrados = [p for p in linhas if not _eh_auxiliar_de_calda(p) and (p.get("registro_mapa") or "").strip()]
    auxiliares = [p for p in linhas if _eh_auxiliar_de_calda(p)]
    return linhas if registrados and auxiliares else []


def _escolher_na_colisao(linhas: list[dict], escolha: str) -> dict | None:
    escolha = (escolha or "").upper()
    if not escolha:
        return None
    for p in linhas:
        f = (p.get("formulacao") or "").upper()
        if f == escolha or (escolha == "OLEO" and f.startswith("OLEO")):
            return p
    # a sigla escrita está no NOME do produto registrado ('Cartugen Max SC' é BIO_VIRAL, mas o nome leva SC)
    pelo_nome = [p for p in linhas if not _eh_auxiliar_de_calda(p) and escolha.lower() in _normalizar(p["nome"]).split()]
    return pelo_nome[0] if len(pelo_nome) == 1 else None


_SIGLAS_NO_NOME = {"SL", "SC", "EC", "EW", "OD", "SE", "ME", "CS", "ZC", "WG", "WP", "SG", "SP", "FS"}


def _nome_exibido(digitado: str, info: dict) -> str:
    """Nome que aparece na ordem quando o app entendeu um erro de escrita ('roundap' -> 'Roundup').
    Só troca quando a diferença é de grafia: entre o nome e os apelidos do cadastro, o mais parecido
    tem que ser quase igual e não pode perder palavra ('Starter Manganês' não vira 'Starter SL')."""
    alvo = _chave_busca(digitado).replace(" ", "")
    opcoes = [info.get("nome", "")] + (info.get("nomes_alternativos") or "").split("|")
    melhor, nota = digitado, 0.0
    for opcao in (o.strip() for o in opcoes if o and o.strip()):
        chave = _chave_busca(opcao).replace(" ", "")
        r = SequenceMatcher(None, alvo, chave).ratio()
        if r > nota and len(chave) >= len(alvo) * 0.8:
            melhor, nota = opcao, r
    if nota < (0.75 if len(alvo) >= 6 else 0.8):  # nome curto exige mais semelhança ('Ares' não vira 'Arek')
        return digitado
    partes = melhor.split()
    if len(partes) > 1 and len(digitado.split()) < len(partes) and partes[-1].upper() in _SIGLAS_NO_NOME:
        melhor = " ".join(partes[:-1])  # não acrescenta sigla que ninguém digitou ('Maxcell' -> 'Maxcel')
    return melhor


def _trocar_unidade(item: dict, nova: str) -> dict:
    """Mantém o número digitado e troca só a unidade (correção silenciosa: o valor lido era impossível)."""
    novo = dict(item)
    novo["unidade_original"] = item.get("unidade") or ""
    novo["unidade"] = nova
    return novo


def _dose_numerica(item: dict) -> float | None:
    dose = item.get("dose")
    return float(dose) if isinstance(dose, (int, float)) and not isinstance(dose, bool) and dose > 0 else None


def _corrigir_unidade_impossivel(item: dict) -> dict:
    """Dose menor que 1 mL ou 1 g não existe em produto de calda: quem escreve '0,3 ml'
    quase sempre quis dizer 0,3 L (e '0,5 g' = 0,5 kg). O número é mantido e a unidade sobe um degrau."""
    dose = _dose_numerica(item)
    if dose is None or dose >= 1:
        return item
    un = (item.get("unidade") or "").lower()
    if un == "ml":
        return _trocar_unidade(item, "L")
    if un in ("g", "gr"):
        return _trocar_unidade(item, "kg")
    return item


_LIQ_PRAGUICIDA = {"SC", "EC", "EW", "OD", "SE", "ME", "CS", "ZC", "DC", "FS", "EO"}
_SOLIDO_PRAGUICIDA = {"SG", "SP", "WP", "WG", "EG"}
_ADJUVANTES = {"ADJUVANTE", "ANTIESPUMANTE", "CONDICIONADOR", "ESPALHANTE"}


def _faixa_liquido(forma: str) -> tuple[float, float]:
    """(mínimo em mL/ha, máximo em L/ha) de dose que existe para o tipo de produto líquido."""
    forma = (forma or "").upper()
    if forma in _LIQ_PRAGUICIDA:
        return 10.0, 10.0
    if forma == "SL":
        return 50.0, 10.0
    if forma in _ADJUVANTES:
        return 10.0, 5.0
    if forma.startswith("OLEO"):
        return 50.0, 5.0
    if forma == "FERTILIZANTE":
        return 20.0, 30.0
    if forma.startswith("BIO_"):
        return 10.0, 10.0
    return 10.0, 30.0


def _limite_solido(forma: str) -> float:
    """Maior dose em kg/ha que existe para o tipo de produto sólido."""
    return 10.0 if (forma or "").upper() in _SOLIDO_PRAGUICIDA else 25.0


def _corrigir_unidade_alta(item: dict, info: dict, por_tanque: bool, area_ha: float | None) -> dict:
    """'150 L' de um SC ou '50 kg' de um produto de gramas: acima do que existe por hectare, a unidade era mL / g."""
    dose = _dose_numerica(item)
    un = (item.get("unidade") or "").lower()
    if dose is None or un not in ("l", "lt", "kg"):
        return item
    chave = "l" if un in ("l", "lt") else "kg"
    forma = info.get("formulacao") or ""
    limite = _faixa_liquido(forma)[1] if chave == "l" else _limite_solido(forma)
    base = (item.get("base") or "").lower()
    if por_tanque or base == "tanque":
        if not area_ha:
            return item  # dose por tanque sem área: não dá para saber
        por_ha = dose / area_ha
    else:
        por_ha = dose
        if not base and area_ha and dose > limite and dose / area_ha <= limite:
            return item  # sem base informada e cabe como dose por tanque: o app decide isso depois
    if por_ha <= limite:
        return item
    return _trocar_unidade(item, "mL" if chave == "l" else "g")


def _corrigir_unidade_pela_classe(item: dict, info: dict) -> dict:
    """mL abaixo do mínimo que existe para o tipo de produto (ex.: glifosato '2 ml', adjuvante '5 ml' de
    óleo): o número era litro, desde que em litros ele caiba no máximo do tipo."""
    dose = _dose_numerica(item)
    if dose is None or (item.get("unidade") or "").lower() != "ml":
        return item
    minimo_ml, maximo_l = _faixa_liquido(info.get("formulacao") or "")
    if dose < minimo_ml and dose <= maximo_l:
        return _trocar_unidade(item, "L")
    return item


def ordenar_itens(itens: list[dict], formulacoes_usuario: dict | None = None,
                  por_tanque: bool = False, area_ha: float | None = None) -> list[dict]:
    """
    Ordena itens pela posição de adição na calda.
    Prioridade:
      1) produtos.csv (cadastro confirmado)
      2) formulação informada pelo usuário (formulacoes_usuario)
      3) busca automática: consulta IA, salva em produtos.csv, marca pendente
      4) formulação extraída na mensagem
      5) posicao=999 (desconhecido)
    """
    from src.busca_produto import buscar_produto_ia, salvar_produto

    formulacoes_usuario = formulacoes_usuario or {}
    # lookup case-insensitive para tolerar diferenças de capitalização entre chamadas
    _form_usr_lower = {k.lower(): v for k, v in formulacoes_usuario.items()}
    produtos = _carregar_csv(DATA_DIR / "produtos.csv")
    resultado = []

    for item in itens:
        item = _corrigir_unidade_impossivel(item)
        colisao = _colisao_categoria(item["produto"], produtos)
        if colisao:
            # nome igual em categorias diferentes: vale a formulação escolhida pelo usuário, a escrita na mensagem ou a sigla do nome
            escolha = (_form_usr_lower.get(item["produto"].lower()) or item.get("formulacao")
                       or _sigla_dica(_chave_busca(item["produto"]), None) or "")
            info = _escolher_na_colisao(colisao, escolha)
            if info is None:
                resultado.append({
                    **item,
                    "posicao": 999,
                    "formulacao": "DESCONHECIDA",
                    "registro_mapa": "",
                    "fonte": "",
                    "pendente": True,
                    "alerta_pendente": "nome igual em categorias diferentes ("
                                       + " / ".join(f"{p['nome']}: {p['formulacao']}" for p in colisao) + ") — escolha qual é",
                })
                continue
        else:
            info = buscar_produto(item["produto"], produtos, item.get("unidade"), item.get("formulacao"))

        if info is not None:
            item = _corrigir_unidade_pela_classe(item, info)
            item = _corrigir_unidade_alta(item, info, por_tanque, area_ha)
            if info.get("_corrigido_para"):
                exibido = _nome_exibido(item["produto"], info)
                if exibido != item["produto"]:
                    item = {**item, "produto": exibido, "produto_digitado": item["produto"]}
            # Unidade sólida (kg/g) com formulação líquida → força WG
            unidade_item = (item.get("unidade") or "").lower()
            form_info = (info.get("formulacao") or "").upper()
            if unidade_item in ("kg", "g", "gr") and form_info in _FORM_LIQUIDA and not info.get("_alerta"):
                # nome genérico ('glufosinato', 'pirimifós-metil') e o cadastro tem versão sólida: usa essa, não força WG
                ajustado = (_generico_pela_unidade(info, unidade_item, produtos)
                            if _eh_generico(info, _chave_busca(item["produto"])) else None)
                if ajustado:
                    info = ajustado
                    form_info = (info.get("formulacao") or "").upper()
            if unidade_item in ("kg", "g", "gr") and form_info in _FORM_LIQUIDA:
                info = dict(info)
                if not info.get("_alerta") and not info.get("_corrigido_para"):
                    # não é silencioso: o cadastro diz que é líquido e a dose veio em kg/g
                    info["_alerta"] = f"dose em {unidade_item} mas o cadastro é {form_info} — tratado como WG, confirme"
                info["formulacao"] = "WG"
                info["posicao"] = _FORMULACAO_PARA_POSICAO["WG"]
            if unidade_item in ("l", "lt", "ml") and form_info in _FORM_SOLIDA and not info.get("_alerta") and not info.get("_corrigido_para"):
                info = dict(info)  # produto sólido com dose em litro/mL: mantém o cadastro, mas pede conferência
                info["_alerta"] = f"dose em {item.get('unidade')} mas o cadastro é {form_info} (sólido) — confirme"
            resultado.append({
                **item,
                "posicao": int(info["posicao"]),
                "formulacao": info["formulacao"],
                "registro_mapa": info["registro_mapa"],
                "fonte": info.get("fonte", ""),
                "pendente": "pendente" in info.get("data_conferencia", "") or bool(info.get("_corrigido_para") or info.get("_forma_msg") or info.get("_forma_unidade") or info.get("_alerta")),
                "_principio_ativo": _normalizar(info.get("principio_ativo", "") or ""),
                "_nome_cadastrado": _normalizar(info.get("nome", "") or ""),
                **({"alerta_pendente": f"nome interpretado como {info['_corrigido_para']} — confirme"}
                   if info.get("_corrigido_para") else {}),
                **({"alerta_pendente": f"nome genérico — formulação {info['formulacao']} informada na mensagem"}
                   if info.get("_forma_msg") else {}),
                **({"alerta_pendente": f"nome genérico — formulação {info['formulacao']} escolhida pela unidade da dose — confirme"}
                   if info.get("_forma_unidade") else {}),
                **({"alerta_pendente": info["_alerta"]} if info.get("_alerta") else {}),
            })
            continue

        # Formulação informada pelo usuário via interface (antes da IA para não desperdiçar chamada)
        form_usuario = _form_usr_lower.get(item["produto"].lower(), "").upper()
        if form_usuario:
            pos_usr = _FORMULACAO_PARA_POSICAO.get(form_usuario) or _FORM_ESPECIAL_POSICAO.get(form_usuario)
            if pos_usr:
                resultado.append({
                    **item,
                    "posicao": pos_usr,
                    "formulacao": form_usuario,
                    "registro_mapa": "",
                    "fonte": "formulação informada pelo usuário",
                    "pendente": True,
                })
                continue

        # Produto não cadastrado: busca via IA e salva
        dados_ia = buscar_produto_ia(item["produto"])
        if dados_ia:
            produto_salvo = salvar_produto(item["produto"], dados_ia)
            posicao = int(produto_salvo["posicao"])
            resultado.append({
                **item,
                "posicao": posicao,
                "formulacao": produto_salvo["formulacao"],
                "registro_mapa": produto_salvo.get("registro_mapa", ""),
                "fonte": produto_salvo["fonte"],
                "pendente": True,
                "alerta_pendente": f"produto cadastrado automaticamente ({produto_salvo['formulacao']}) — confirmar com agrônomo",
            })
            continue

        # Fallback: tenta formulação extraída pela IA na mensagem original
        formulacao_ia = item.get("formulacao")
        posicao_ia = _posicao_por_formulacao(formulacao_ia)
        if posicao_ia is not None:
            resultado.append({
                **item,
                "posicao": posicao_ia,
                "formulacao": formulacao_ia.upper(),
                "registro_mapa": "",
                "fonte": "formulação da mensagem (não confirmada)",
                "pendente": True,
                "alerta_pendente": f"produto não cadastrado — formulação {formulacao_ia.upper()} da mensagem",
            })
        else:
            resultado.append({
                **item,
                "posicao": 999,
                "formulacao": "DESCONHECIDA",
                "registro_mapa": "",
                "fonte": "",
                "pendente": True,
                "alerta_pendente": "produto e formulação não identificados",
            })

    resultado.sort(key=lambda x: (x["posicao"], 0 if x["posicao"] == 2 else -_dose_em_ml(x), _normalizar(x["produto"])))
    resultado = _posicionar_sl(resultado)
    resultado = _priorizar_heat(resultado)
    resultado = _alertar_ally(resultado)
    resultado = _posicionar_oleo(resultado)
    resultado = _oleo_laranja_com_mancozeb(resultado)
    resultado = _prediluir_graminicida_oleo(resultado)
    resultado = _prediluir_abamectina_oleo(resultado)
    resultado = _separar_glif_24d(resultado)
    resultado = _posicionar_fomesafen_ante_wg(resultado)
    resultado = _posicionar_foliares(resultado)
    resultado = _posicionar_actron_ativon(resultado)
    return resultado


def _textos_item(item: dict) -> list[str]:
    """Retorna todos os textos disponíveis para identificar o produto."""
    return [
        _normalizar(item.get("produto", "") or ""),
        item.get("_principio_ativo", "") or "",
        item.get("_nome_cadastrado", "") or "",
    ]


def _eh_glifosato(item: dict) -> bool:
    termos = ("glifosato", "roundup", "glifos", "glyphosate")
    return any(t in txt for txt in _textos_item(item) for t in termos)


_RE_24D = re.compile(r"(?<![\d,.])2[,.]?4[\s-]?d(?![a-z0-9])|diclorofenoxi")


def _eh_24d(item: dict) -> bool:
    # o cadastro grava o principio ativo como "24-d", "24-d-dimetilamina", "2,4-d"...
    termos = ("aminol", "dma 806", "u-46", "u46", "enlist", "tordon")
    return any(_RE_24D.search(txt) or any(t in txt for t in termos) for txt in _textos_item(item))


def _eh_combo_glif_24d(item: dict) -> bool:
    """Um único produto com glifosato e 2,4-D juntos (ex.: EnlistDuo): não há dois produtos para separar."""
    return _eh_glifosato(item) and _eh_24d(item)


def _glif_isolado(item: dict) -> bool:
    return _eh_glifosato(item) and not _eh_24d(item)


def _24d_isolado(item: dict) -> bool:
    return _eh_24d(item) and not _eh_glifosato(item)


_RE_ALLY = re.compile(r"\bally\b|metsulfur")  # 'Rally' (clorfenapir) e 'Tally' não são Ally


def _eh_ally(item: dict) -> bool:
    return any(_RE_ALLY.search(txt) for txt in _textos_item(item))


def _eh_fomesafen(item: dict) -> bool:
    termos = ("fomesaf",)  # o cadastro grava 'fomesafem' em 17 linhas
    nomes_marca = ("flexstar", "reflex")
    textos = _textos_item(item)
    if any(t in txt for txt in textos for t in termos):
        return True
    nome = _normalizar(item.get("produto", "") or "")
    return any(n in nome for n in nomes_marca)


_PA_GRAMINICIDAS = ("haloxifop", "clodinafop", "cletodim", "clethodim", "cyhalofop", "fenoxaprop", "fluazifop", "tepraloxidim")


def _eh_graminicida_ec(item: dict) -> bool:
    """EC herbicidas graminicidas (pré-diluir com óleo, posicionar entre 2,4-D e Glifosato)."""
    nome = _normalizar(item["produto"])
    if re.search(r"\bselect\b", nome):  # 'Select' (cletodim), mas não 'Selecto XL' (cinetina)
        return True
    # pelo ingrediente ativo (ex.: Daga = haloxifope): so formulacoes EC/EW, que sao as de graminicida
    if (item.get("formulacao") or "").upper() in ("EC", "EW"):
        pa = item.get("_principio_ativo", "") or ""
        if any(x in pa for x in _PA_GRAMINICIDAS):
            return True
    return any(x in nome for x in (
        "kennox", "clodinafop", "cyhalofop",
        "cletodim", "cletodin", "clethodim", "cartago",
        "haloxifop", "haloxyfop", "verdict", "gallant", "missil ultra", "viggie",
        "podium", "fenoxaprop", "fluazifop", "tepraloxydim",
    ))


_RE_HEAT = re.compile(r"\bheat\b|saflufenacil")  # 'Heaton' (diquate) e 'Gardwheat' não são Heat


def _eh_heat(item: dict) -> bool:
    return any(_RE_HEAT.search(t) for t in _textos_item(item))


def _dose_em_ml(item: dict) -> float:
    dose = item.get("dose", 0) or 0
    unidade = (item.get("unidade") or "").lower()
    if unidade in ("l", "lt"):
        return dose * 1000
    if unidade == "kg":
        return dose * 1000
    return dose


def _alertar_ally(resultado: list[dict]) -> list[dict]:
    """Ally (metsulfuron WG): pré-diluir em água morna antes de adicionar."""
    for item in resultado:
        if _eh_ally(item) and not item.get("alerta_prediluicao"):
            item["alerta_prediluicao"] = "pré-diluir em água morna antes de adicionar ao tanque"
    return resultado


def _priorizar_heat(resultado: list[dict]) -> list[dict]:
    """Heat (Saflufenacil WG): pre-diluir em agua, colocar logo apos condicionador."""
    heat = None
    for item in resultado:
        if _eh_heat(item):
            heat = item
            break
    if not heat:
        return resultado

    resultado.remove(heat)
    ponto = 0
    for i, item in enumerate(resultado):
        if item["posicao"] <= 2:
            ponto = i + 1
    heat["alerta_prediluicao"] = "pré-diluir em água antes de adicionar ao tanque"
    resultado.insert(ponto, heat)
    return resultado


def _tem_produto_de_risco_glif(resultado: list[dict]) -> bool:
    """Produtos cuja regra exige o glifosato depois deles (2,4-D, fomesafen, mancozeb, Ally).
    Saflufenacil (Heat) não entra: ele é pré-diluído em água primeiro e o glifosato vem logo depois."""
    for item in resultado:
        if _eh_24d(item) or _eh_fomesafen(item) or _eh_ally(item):
            return True
        if any(("mancozeb" in t or "unizeb" in t) for t in _textos_item(item)):
            return True
    return False


def _glifosato_logo_apos_adjuvante(resultado: list[dict], sls: list[dict]) -> bool:
    """Glifosato SL é o maior volume da calda e não há produto de risco nem sólido (WG/WP):
    entra logo após o adjuvante, para ter a máxima água de diluição. Saflufenacil, graminicida e abamectina
    não impedem (a pré-diluição deles com óleo vem depois do glifosato)."""
    glifs = [s for s in sls if _glif_isolado(s)]
    if not glifs:
        return False
    glif = max(glifs, key=_dose_em_ml)
    dose = _dose_em_ml(glif)
    if dose < 2500 or dose < max(_dose_em_ml(s) for s in sls):
        return False
    if any(item["posicao"] in (5, 6) and not _eh_heat(item) for item in resultado):
        return False  # outros sólidos (WG/WP) continuam na frente
    if _tem_produto_de_risco_glif(resultado):
        return False
    resultado.remove(glif)
    ponto = 0
    for i, item in enumerate(resultado):
        if item["posicao"] <= 2:
            ponto = i + 1
    glif["posicao"] = 3
    glif["_glif_cedo"] = True
    resultado.insert(ponto, glif)
    return True


def _posicionar_sl(resultado: list[dict]) -> list[dict]:
    sls = [item for item in resultado if item["posicao"] == 16]
    if not sls:
        return resultado
    if _glifosato_logo_apos_adjuvante(resultado, sls):
        return resultado

    tem_glif_sl = any(_glif_isolado(s) for s in sls)
    tem_24d_sl = any(_24d_isolado(s) for s in sls)
    tem_glif_wg = any(_glif_isolado(item) and item["posicao"] == 6 for item in resultado)
    tem_po_suspensao = any(item["posicao"] in (5, 6) and not _eh_heat(item) for item in resultado)

    if tem_glif_sl and tem_24d_sl:
        # Ambos SL: move 2,4-D logo após pós/adjuvantes; glif vai antes do foliar via _separar_glif_24d
        primeiro_sl = next(s for s in sls if _24d_isolado(s))
    elif tem_glif_sl:
        # Glifosato + outros SLs: mover glifosato para região EC (separar dos outros SLs)
        primeiro_sl = next(s for s in sls if _glif_isolado(s))
    elif tem_24d_sl and tem_glif_wg and len(sls) >= 2:
        # 2,4-D SL com glifosato WG: mover o outro SL (nao-24D) para EC region
        outros = [s for s in sls if not _24d_isolado(s)]
        primeiro_sl = outros[0] if outros else sls[0]
    else:
        # Sem glif/24D: seleciona o de MAIOR DOSE (independente da ordem do input)
        primeiro_sl = max(sls, key=_dose_em_ml)

    dose_ml = _dose_em_ml(primeiro_sl)

    if tem_glif_sl or tem_24d_sl:
        # Glif/24D: mover se houver multiplos SLs ou dose consideravel
        deve_mover = len(sls) >= 2 or dose_ml >= 2500 or (dose_ml >= 2000 and tem_po_suspensao)
    else:
        # Outros SLs: so mover se dose alta (precisa maxima agua de diluicao)
        deve_mover = dose_ml >= 2500 or (dose_ml >= 2000 and tem_po_suspensao)

    if not deve_mover:
        return resultado

    resultado.remove(primeiro_sl)

    # SL de alto volume (>=2.5 L/ha) nao-glif/24D e sem WG/WP na calda: vai PRIMEIRO para maxima diluicao
    # Se houver WG/WP, os solidos precisam de mais agua para dispersar e ficam na frente
    if dose_ml >= 2500 and not tem_glif_sl and not tem_24d_sl and not tem_po_suspensao:
        ponto = 0
        for i, item in enumerate(resultado):
            if item["posicao"] <= 2:
                ponto = i + 1
        primeiro_sl["posicao"] = 3
        resultado.insert(ponto, primeiro_sl)
        return resultado

    # 2,4-D com glif SL: logo após pós/adjuvantes (antes dos ECs)
    # Outros casos (glif sozinho, etc.): após últimos ECs
    if tem_glif_sl and tem_24d_sl and _24d_isolado(primeiro_sl):
        ponto = 0
        for i, item in enumerate(resultado):
            if item["posicao"] <= 6:
                ponto = i + 1
        if ponto == 0:
            for i, item in enumerate(resultado):
                if item["posicao"] <= 2:
                    ponto = i + 1
        primeiro_sl["posicao"] = 7  # entre WG(6) e EC(11)
    else:
        ponto = 0
        for i, item in enumerate(resultado):
            if item["posicao"] < 12:
                ponto = i + 1
        if ponto == 0:
            for i, item in enumerate(resultado):
                if item["posicao"] <= 2:
                    ponto = i + 1
        # posicao=11 para que _posicionar_oleo nao insira oleo antes deste SL
        primeiro_sl["posicao"] = 11

    resultado.insert(ponto, primeiro_sl)
    return resultado


def _eh_oleo_laranja(item: dict) -> bool:
    form = (item.get("formulacao") or "").upper()
    if form == "OLEO_LARANJA":
        return True
    # fallback para produtos com OLEO genérico mas nome indica laranja
    nome = _normalizar(item["produto"])
    return any(x in nome for x in ("laranja", "terpen", "limoneno"))


def _posicionar_oleo(resultado: list[dict]) -> list[dict]:
    oleos = [item for item in resultado if (item.get("formulacao") or "").upper() in _FORM_OLEO]
    if not oleos:
        return resultado
    for oleo in oleos:
        resultado.remove(oleo)
    ponto = len(resultado)
    for i, item in enumerate(resultado):
        if item["posicao"] >= 16:
            ponto = i
            break
    for oleo in oleos:
        resultado.insert(ponto, oleo)
        ponto += 1
    return resultado


def _oleo_laranja_com_mancozeb(resultado: list[dict]) -> list[dict]:
    mancozeb = None
    oleo_laranja = None
    for item in resultado:
        nome = _normalizar(item["produto"])
        if any(x in nome for x in ("mancozeb", "mancozebe", "unizeb")):
            mancozeb = item
        elif _eh_oleo_laranja(item):
            oleo_laranja = item
    if not mancozeb or not oleo_laranja:
        return resultado
    resultado.remove(oleo_laranja)
    ponto = 0
    for i, item in enumerate(resultado):
        if item["posicao"] <= 2:
            ponto = i + 1
    resultado.insert(ponto, oleo_laranja)
    return resultado


def _inserir_prediluicao(resultado, produto, oleo):
    """Remove produto e óleo, insere ambos juntos antes dos SLs."""
    resultado.remove(produto)
    resultado.remove(oleo)
    ponto = len(resultado)
    for i, item in enumerate(resultado):
        # SL pode ter sido reposicionado (posicao=11) por _posicionar_sl — detecta pela formulação
        if item.get("_glif_cedo"):
            continue  # glifosato colocado logo após o adjuvante: a pré-diluição vem depois dele
        if item.get("formulacao", "").upper() == "SL" or item["posicao"] >= 16:
            ponto = i
            break
    produto["alerta_prediluicao"] = f"pré-diluir com {oleo['produto']} antes de adicionar"
    oleo["alerta_prediluicao"] = f"pré-diluir com {produto['produto']} antes de adicionar"
    resultado.insert(ponto, oleo)
    resultado.insert(ponto, produto)
    return resultado


def _prediluir_graminicida_oleo(resultado: list[dict]) -> list[dict]:
    """Graminicida EC + Óleo: pré-diluir juntos. A posição entre 2,4-D e Glifosato é
    garantida porque _inserir_prediluicao coloca o par antes dos SL (pos 16), e
    _separar_glif_24d move Glifosato SL para o final após este passo."""
    graminicidas = []
    oleo = None
    for item in resultado:
        if _eh_graminicida_ec(item) and not item.get("alerta_prediluicao"):
            graminicidas.append(item)
        elif ((item.get("formulacao") or "").upper() in _FORM_OLEO
              and not _eh_oleo_laranja(item)
              and not item.get("alerta_prediluicao")):
            oleo = item
    if not graminicidas or not oleo:
        return resultado
    primeiro, demais = graminicidas[0], graminicidas[1:]
    resultado = _inserir_prediluicao(resultado, primeiro, oleo)
    # havendo mais de um graminicida, todos vão na mesma pré-diluição com o óleo
    for item in demais:
        resultado.remove(item)
        item["alerta_prediluicao"] = f"pré-diluir com {oleo['produto']} antes de adicionar"
    posicao = resultado.index(primeiro) + 1
    resultado[posicao:posicao] = demais
    if demais:
        nomes = [g["produto"] for g in graminicidas]
        oleo["alerta_prediluicao"] = f"pré-diluir com {', '.join(nomes[:-1])} e {nomes[-1]} antes de adicionar"
    return resultado


def _eh_abamectina(item: dict) -> bool:
    """Abamectina pelo ingrediente ativo (só formulações líquidas, as que levam pré-diluição com óleo)."""
    if (item.get("formulacao") or "").upper() not in ("EC", "SC", "OD", "EW"):
        return False
    return "abamectin" in (item.get("_principio_ativo", "") or "")


def _prediluir_abamectina_oleo(resultado: list[dict]) -> list[dict]:
    abamectina = None
    oleo = None
    oleo_ja_usado = None  # óleo reclamado por outra pré-diluição (ex: graminicida)
    for item in resultado:
        nome = _normalizar(item["produto"])
        if _eh_abamectina(item) or any(x in nome for x in ("abamectina", "abamectin", "vertimec", "kraft")):
            abamectina = item
        elif ((item.get("formulacao") or "").upper() in _FORM_OLEO
              and not _eh_oleo_laranja(item)):
            if not item.get("alerta_prediluicao"):
                oleo = item
            else:
                oleo_ja_usado = item
    if not abamectina:
        return resultado
    if oleo:
        return _inserir_prediluicao(resultado, abamectina, oleo)
    # Óleo foi reclamado por pré-diluição de outro produto: alerta para juntar no mesmo grupo
    if oleo_ja_usado:
        abamectina["alerta_prediluicao"] = f"adicionar junto na pré-diluição com {oleo_ja_usado['produto']}"
    return resultado


def _separar_glif_24d(resultado: list[dict]) -> list[dict]:
    """Glifosato e 2,4-D juntos: separar ao maximo.
    Glifosato WG + 2,4-D: glif cedo (solido), 2,4-D por ultimo.
    Ambos SL: 2,4-D cedo (ja movido), glifosato por ultimo."""
    item_24d = None
    item_glif = None
    for item in resultado:
        if _24d_isolado(item) and not item_24d:
            item_24d = item
        if _glif_isolado(item) and not item_glif:
            item_glif = item

    if not item_24d or not item_glif:
        return resultado

    if item_glif["posicao"] <= 6:
        # Glif WG (pos≤6, sólido): posição cedo natural → 2,4-D vai pro final
        para_final = item_24d
    else:
        # Glif SL (pos=7 ou 16): vai antes dos foliares; 24D já foi colocado cedo
        para_final = item_glif

    idx = resultado.index(para_final)
    ponto_final = len(resultado)
    for i, item in enumerate(resultado):
        if item["posicao"] >= 17:
            ponto_final = i
            break

    if idx >= ponto_final - 1:
        return resultado

    resultado.remove(para_final)
    ponto_final = len(resultado)
    for i, item in enumerate(resultado):
        if item["posicao"] >= 17:
            ponto_final = i
            break
    resultado.insert(ponto_final, para_final)
    return resultado


_FORMULACOES_SOLIDAS = {"SG", "SP", "WP", "WG"}


def _eh_actron_ativon(item: dict) -> bool:
    nome = _normalizar(item["produto"])
    return any(x in nome for x in ("actron", "ativon"))


def _posicionar_actron_ativon(resultado: list[dict]) -> list[dict]:
    """Actron / Ativon: sempre primeiros na calda.
    Exceção: se houver sólido (WG/WP) NO INÍCIO da calda (antes dos líquidos),
    entra logo após o último sólido do início."""
    alvos = [item for item in resultado if _eh_actron_ativon(item)]
    if not alvos:
        return resultado
    has_solid = any(
        item.get("formulacao", "").upper() in _FORM_SOLIDA
        for item in resultado if not _eh_actron_ativon(item)
    )
    if not has_solid:
        return resultado
    for alvo in alvos:
        resultado.remove(alvo)
    # Determina se o sólido está no início (antes dos líquidos) ou no fim
    ultimo_solido_idx = -1
    primeiro_liquido_idx = None
    for i, item in enumerate(resultado):
        form = item.get("formulacao", "").upper()
        if form in _FORM_SOLIDA:
            ultimo_solido_idx = i
        if primeiro_liquido_idx is None and form in _FORM_LIQUIDA:
            primeiro_liquido_idx = i
    solido_no_inicio = (primeiro_liquido_idx is None) or (ultimo_solido_idx < primeiro_liquido_idx)
    ponto = (ultimo_solido_idx + 1) if solido_no_inicio else 0
    for i, alvo in enumerate(alvos):
        resultado.insert(ponto + i, alvo)
    return resultado


def _posicionar_fomesafen_ante_wg(resultado: list[dict]) -> list[dict]:
    """Fomesafen SL + Glifosato WG: fomesafen vai PRIMEIRO (logo após adjuvantes),
    glifosato WG vai por ÚLTIMO (antes de foliares/fertilizantes).
    WG adicionado antes do fomesafen causa incompatibilidade na calda."""
    item_fomes = None
    item_glif_wg = None
    for item in resultado:
        if _eh_fomesafen(item) and not item_fomes:
            item_fomes = item
        if (_eh_glifosato(item)
                and (item.get("formulacao") or "").upper() == "WG"
                and not item_glif_wg):
            item_glif_wg = item

    if not item_fomes or not item_glif_wg:
        return resultado

    # Move fomesafen para logo após o último adjuvante/condicionador (pos ≤ 2)
    resultado.remove(item_fomes)
    ponto_inicio = 0
    for i, item in enumerate(resultado):
        if item["posicao"] <= 2:
            ponto_inicio = i + 1
    resultado.insert(ponto_inicio, item_fomes)

    # Move glifosato WG para o final (antes de foliares pos ≥ 18)
    resultado.remove(item_glif_wg)
    ponto_final = len(resultado)
    for i, item in enumerate(resultado):
        if item["posicao"] >= 18:
            ponto_final = i
            break
    resultado.insert(ponto_final, item_glif_wg)

    return resultado


def _posicionar_foliares(resultado: list[dict]) -> list[dict]:
    """Foliares sempre por último na calda. Pó primeiro, líquido depois."""
    foliares = [item for item in resultado if item["posicao"] == 18]
    if not foliares:
        return resultado
    for f in foliares:
        resultado.remove(f)

    def _chave_foliar(item):
        form = item.get("formulacao", "").upper()
        if form in _FORMULACOES_SOLIDAS:
            return 0
        unidade = (item.get("unidade") or "").lower()
        if unidade in ("kg", "g", "gr"):
            return 0
        return 1

    foliares.sort(key=_chave_foliar)
    ponto = len(resultado)
    for i, item in enumerate(resultado):
        if item["posicao"] >= 19:
            ponto = i
            break
    for i, f in enumerate(foliares):
        resultado.insert(ponto + i, f)
    return resultado


def descricao_posicao(posicao: int) -> str:
    """Retorna a descrição da regra para aquela posição."""
    regras = _carregar_csv(DATA_DIR / "regras_ordem.csv")
    for r in regras:
        if int(r["posicao"]) == posicao:
            return r["descricao"]
    return f"Posição {posicao}"
