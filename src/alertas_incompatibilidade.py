"""
Alertas de risco de incompatibilidade na calda.
Regras puras de código — sem IA. O assistente SUGERE; o agrônomo APROVA.
"""
import re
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


_RE_ZAPP = re.compile(r"\bzapp\b")  # 'Zapper N' (biológico) não é Zapp (glifosato)


def _eh_glifosato(item: dict) -> bool:
    return _tem(item, ("glifosato", "glyphosate", "roundup", "glifos", "touchdown")) or any(_RE_ZAPP.search(t) for t in _textos(item))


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

    return alertas
