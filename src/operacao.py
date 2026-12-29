"""
Extração de parâmetros operacionais da mensagem — SEM IA.
Detecta área por tanque, vazão, ponta, pressão e tipo de gota via regex.
Calcula totais por tanque.
"""
import re


def extrair_operacao(texto: str) -> dict:
    """Extrai parametros operacionais do texto livre (regex)."""
    resultado = {}

    # "tanque para 50 ha" / "tanque 50ha" / "tq 27 ha"
    m = re.search(
        r"(?:tanque|tq|tk)\s*(?:para|p/)?\s*(\d+(?:[,\.]\d+)?)\s*h[aá]",
        texto, re.IGNORECASE,
    )
    if m:
        resultado["area_tanque_ha"] = float(m.group(1).replace(",", "."))

    # "vazão 80 l/ha" / "vazão - 60l" / "vazao 75l"
    m = re.search(
        r"vaz[aã]o\s*[-:]?\s*(\d+(?:[,\.]\d+)?)\s*l(?:/h[aá])?",
        texto, re.IGNORECASE,
    )
    if m:
        resultado["vazao_L_ha"] = float(m.group(1).replace(",", "."))

    # "ponta - Leque HI 35" / "ponta TT110015"
    m = re.search(
        r"ponta\s*[-:]?\s*(.+?)(?:\n|pressão|press|vazão|vaz|$)",
        texto, re.IGNORECASE,
    )
    if m:
        resultado["ponta"] = m.group(1).strip().rstrip("-: ")

    # "pressão max 2,5 bar" / "pressao - 3 bar"
    m = re.search(
        r"press[aã]o\s*(?:max|m[aá]x\.?)?\s*[-:]?\s*(\d+(?:[,\.]\d+)?)\s*bar",
        texto, re.IGNORECASE,
    )
    if m:
        resultado["pressao_bar"] = float(m.group(1).replace(",", "."))

    # "gota fina" / "gota média" / "gota grossa"
    m = re.search(r"gota\s+(fina|m[eé]dia|grossa|ultra\s*fina)", texto, re.IGNORECASE)
    if m:
        resultado["tipo_gota"] = m.group(1).lower()

    # Área total (ex: "dessecação 54 ha" / "receita 40ha")
    if "area_tanque_ha" not in resultado:
        m = re.search(r"(\d+(?:[,\.]\d+)?)\s*h[aá]\b", texto, re.IGNORECASE)
        if m:
            resultado["area_tanque_ha"] = float(m.group(1).replace(",", "."))

    return resultado


def soma_doses_sem_base(itens: list[dict]) -> float:
    """Soma, em litros (kg e g tratados como litros), das doses cuja base (ha/tanque) não foi informada."""
    total = 0.0
    for it in itens:
        if it.get("base"):
            continue
        dose = it.get("dose")
        if not isinstance(dose, (int, float)) or isinstance(dose, bool) or dose <= 0:
            continue
        unidade = (it.get("unidade") or "").lower()
        total += dose / 1000 if unidade in ("ml", "g", "gr") else dose
    return total


_UNIDADE_ESCRITA = {"l": "L", "lt": "L", "ml": "mL", "kg": "kg", "g": "g", "gr": "g"}


def calcular_totais_tanque(itens: list[dict], area_ha: float) -> list[dict]:
    """Adiciona 'total_tanque' e 'total_formatado' a cada item.
    Quando base='tanque': dose já é o total; calcula dose/ha de volta.
    """
    for item in itens:
        dose = item.get("dose")
        if not isinstance(dose, (int, float)) or not dose:
            continue  # sem dose não há total (antes aparecia "0 ?")
        unidade = (item.get("unidade") or "").lower()
        base = item.get("base") or ""

        if base == "tanque" and area_ha:
            # Dose informada é o total por carga — calcula equivalente por ha
            escrita = _UNIDADE_ESCRITA.get(unidade, unidade)
            item["total_tanque"] = dose
            item["total_unidade"] = escrita
            item["dose_ha_calculada"] = round(dose / area_ha, 4)
            item["dose_ha_unidade"] = escrita
            continue

        total = dose * area_ha
        if unidade in ("l", "lt"):
            item["total_tanque"] = round(total, 2)
            item["total_unidade"] = "L"
        elif unidade == "ml":
            if total >= 1000:
                item["total_tanque"] = round(total / 1000, 2)
                item["total_unidade"] = "L"
            else:
                item["total_tanque"] = round(total, 0)
                item["total_unidade"] = "mL"
        elif unidade in ("kg",):
            item["total_tanque"] = round(total, 2)
            item["total_unidade"] = "kg"
        elif unidade in ("g", "gr"):
            if total >= 1000:
                item["total_tanque"] = round(total / 1000, 2)
                item["total_unidade"] = "kg"
            else:
                item["total_tanque"] = round(total, 0)
                item["total_unidade"] = "g"
        else:
            item["total_tanque"] = round(total, 2)
            item["total_unidade"] = unidade

    return itens


_RE_VELOCIDADE = re.compile(
    r"^\s*(\d{1,2}(?:[.,]\d+)?)(?:\s*(?:a|até|-|–)\s*(\d{1,2}(?:[.,]\d+)?))?\s*(?:km\s*/?\s*h)?\s*$", re.I
)


def ler_velocidade(texto: str) -> str | None:
    """Velocidade de trabalho do formulário, em km/h: "18", "18,5" ou uma faixa "16 a 20"."""
    m = _RE_VELOCIDADE.match(texto or "")
    if not m:
        return None
    valores = [v for v in m.groups() if v]
    if any(float(v.replace(",", ".")) <= 0 for v in valores):
        return None
    return " a ".join(valores)
