"""
Alertas de risco de incompatibilidade na calda.
Regras puras de código — sem IA. O assistente SUGERE; o agrônomo APROVA.
"""
import unicodedata


def _norm(texto: str) -> str:
    texto = texto.lower().strip()
    nfkd = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in nfkd if not unicodedata.category(c).startswith("M"))


def _textos(item: dict) -> list[str]:
    """Nome digitado + nome e princípio ativo do cadastro: marca comercial também conta (Rumo = mancozebe, Decorum = 2,4-D)."""
    return [_norm(item.get("produto", "") or ""), item.get("_principio_ativo", "") or "", item.get("_nome_cadastrado", "") or ""]


def _tem(item: dict, termos: tuple) -> bool:
    return any(t in txt for txt in _textos(item) for t in termos)


def _eh_mancozeb(item: dict) -> bool:
    return _tem(item, ("mancozeb", "unizeb", "dithane", "manzate", "pencozeb", "bravonil"))


def _eh_glifosato(item: dict) -> bool:
    return _tem(item, ("glifosato", "glyphosate", "roundup", "glifos", "touchdown", "zapp"))


def _eh_fomesafen(item: dict) -> bool:
    return _tem(item, ("fomesaf", "flexstar", "reflex"))


def _eh_24d(item: dict) -> bool:
    from src.ordenacao import _RE_24D
    termos = ("aminol", "dma 806", "u-46", "u46", "enlist", "tordon")
    return any(_RE_24D.search(txt) or any(t in txt for t in termos) for txt in _textos(item))


def verificar_incompatibilidades(itens: list[dict], vazao_L_ha: float | None) -> list[dict]:
    """
    Retorna lista de alertas de incompatibilidade.
    Cada alerta: {"nivel": "alto"|"medio", "mensagem": str}
    """
    alertas = []

    mancozeb_items = [it for it in itens if _eh_mancozeb(it)]
    glif_items = [it for it in itens if _eh_glifosato(it)]
    d24_items = [it for it in itens if _eh_24d(it)]
    fomes_items = [it for it in itens if _eh_fomesafen(it)]
    glif_wg_items = [it for it in glif_items if (it.get("formulacao") or "").upper() == "WG"]

    if fomes_items and glif_wg_items:
        alertas.append({
            "nivel": "medio",
            "mensagem": (
                f"ORDEM CRÍTICA: {fomes_items[0]['produto']} deve entrar ANTES de "
                f"{glif_wg_items[0]['produto']} (Glifosato WG). "
                "WG adicionado primeiro causa incompatibilidade na calda."
            ),
        })

    if not mancozeb_items or not glif_items:
        # Vazão baixa só alerta quando glifosato SL está junto com 2,4-D
        if glif_items and d24_items and vazao_L_ha and vazao_L_ha <= 50:
            glif = glif_items[0]
            form = (glif.get("formulacao") or "").upper()
            if form == "SL":
                alertas.append({
                    "nivel": "medio",
                    "mensagem": (
                        f"VAZÃO BAIXA ({vazao_L_ha:.0f} L/ha): com Glifosato líquido (SL) "
                        "em baixo volume aumenta o risco de precipitação. "
                        "Confirme com o agrônomo."
                    ),
                })
        return alertas

    for mc in mancozeb_items:
        for glif in glif_items:
            form_mc = (mc.get("formulacao") or "").upper()
            form_glif = (glif.get("formulacao") or "").upper()

            # Pó (WG/WP) + qualquer glifosato → risco alto
            if form_mc in ("WG", "WP", "SP"):
                alertas.append({
                    "nivel": "alto",
                    "mensagem": (
                        f"RISCO DE INCOMPATIBILIDADE: {mc['produto']} ({form_mc}) em pó "
                        f"com {glif['produto']} pode precipitar na calda. "
                        "Confirme compatibilidade com o agrônomo antes de misturar."
                    ),
                })
            # Mancozeb SC + Glifosato SL → risco médio
            elif form_glif == "SL":
                alertas.append({
                    "nivel": "medio",
                    "mensagem": (
                        f"ATENÇÃO: {mc['produto']} + {glif['produto']} (SL líquido) — "
                        "risco de incompatibilidade. Confirme com o agrônomo."
                    ),
                })

            # Agrava com baixa vazão
            if vazao_L_ha and vazao_L_ha <= 50 and form_glif == "SL":
                alertas.append({
                    "nivel": "alto",
                    "mensagem": (
                        f"VAZÃO BAIXA ({vazao_L_ha:.0f} L/ha): aumenta o risco de "
                        f"precipitação de {mc['produto']} com Glifosato líquido. "
                        "Considere aumentar o volume de calda. Confirme com o agrônomo."
                    ),
                })

    return alertas
