"""Classe agronômica do produto (Herbicida, Fungicida...) inferida do cadastro, sem IA."""
import re
import unicodedata

_CLASSES = ("herbicida", "fungicida", "inseticida", "acaricida", "nematicida", "regulador")

_ROTULO = {
    "herbicida": "Herbicida", "fungicida": "Fungicida", "inseticida": "Inseticida",
    "acaricida": "Acaricida", "nematicida": "Nematicida", "regulador": "Regulador",
    "adjuvante": "Adjuvante", "fertilizante": "Fertilizante", "biologico": "Biológico",
}

_POR_FORMULACAO = {
    "OLEO": "adjuvante", "OLEO_MINERAL": "adjuvante", "OLEO_VEGETAL": "adjuvante",
    "OLEO_LARANJA": "adjuvante", "ADJUVANTE": "adjuvante", "FERTILIZANTE": "fertilizante",
    "BIO_BACTERIANO": "biologico", "BIO_FUNGICO": "biologico", "BIO_VIRAL": "biologico",
}

# Radicais de princípios ativos (sem acento) → classe. Só entram os de classificação inequívoca.
_RADICAIS = {
    "herbicida": [
        "glifosat", "glyphosat", "glufosinat", "glufosinate", "sulfosat", "sulfossat", "2,4-d", "dicamba",
        "atrazin", "simazin", "ametrin", "diuron", "tebuthiuron", "tebutiurom", "hexazinon", "mesotrion",
        "tembotrion", "topramezon", "isoxaflutol", "clomazon", "sulfentrazon", "flumioxazin", "saflufenacil",
        "carfentrazon", "oxifluorfen", "oxyfluorfen", "fomesafen", "lactofen", "bentazon", "imazetapir",
        "imazapic", "imazapir", "imazamox", "metsulfuron", "nicosulfuron", "halosulfuron", "clorimuron",
        "cloransulam", "diclosulam", "flumetsulam", "trifloxissulfuron", "piroxsulam", "pyroxsulam",
        "iodosulfuron", "mesosulfuron", "clorsulfuron", "sulfosulfuron", "cletodim", "clethodim", "setoxidim",
        "tepraloxidim", "haloxifop", "fluazifop", "fenoxaprop", "quizalofop", "propaquizafop", "cihalofop",
        "clopiralid", "clopyralid", "triclopir", "fluroxipir", "picloram", "aminopiralid", "paraquat",
        "diquat", "ioxinil", "bromoxinil", "pendimetalin", "trifluralin", "metolacloro", "acetoclor",
        "alacloro", "linuron", "metribuzin", "prometrin", "indaziflam", "piroxasulfon", "penoxsulam",
        "bispiribaque", "amicarbazon", "tiencarbazon", "bicyclopyrone", "isoxaben", "flazassulfuron",
        "florpyrauxifen", "halauxifen", "diflufenican", "fluroxipir", "oxadiazon", "napropamid",
        "sulfuron", "sulfurom", "tribenur", "mcpa", "alaclor", "acifluorf", "flumicloraque", "pinoxaden", "clodinafop", "imazapi", "imazaquim", "oxifluorf",
        "metribuzi", "cyhalofop", "trifloxisulfur", "sulcotrion", "fluazifop", "tiobencarb",
    ],
    "fungicida": [
        "conazol", "conazole", "strobin", "mancozeb", "clorotalonil", "chlorothalonil", "tiofanato",
        "carbendazim", "tiram", "captana", "fluxapiroxad", "benzovindiflupir", "boscalid", "carboxin",
        "fluopiram", "isopirazam", "bixafen", "fenpropimorf", "procloraz", "iprodiona", "procimidona",
        "ciprodinil", "pirimetanil", "fludioxonil", "metalaxil", "mefenoxam", "cimoxanil", "dimetomorf",
        "fluazinam", "cobre", "ditianona", "folpete", "propineb", "zoxamida", "mandipropamid", "fenamidona",
        "ametoctradin", "picarbutrazox", "fentina", "pencicuron", "validamicin", "kasugamicin", "metiram",
        "tricyclazol", "triciclazol", "isotianil", "pidiflumetofen", "fenpiraz", "inpyrfluxam",
        "flutriafol", "fluopyram", "fluindapir", "pydiflumetofen", "flutianil", "propamocarb", "fluopicolid", "kresoxim", "captan", "cyflufenamid", "pyriofenone", "fenpirozamin", "fosetil",
    ],
    "inseticida": [
        "trina", "tiametoxam", "imidacloprid", "acetamiprid", "clotianidin", "tiacloprid", "dinotefuran",
        "flupyradifuron", "sulfoxaflor", "clorantraniliprol", "ciantraniliprol", "flubendiamid",
        "tetraniliprol", "ciclaniliprol", "emamectin", "espinosad", "espinetoram", "indoxacarb",
        "metoxifenozid", "metomil", "tiodicarb", "acefato", "clorpirifos", "profenofos", "malation",
        "fipronil", "teflubenzur", "diflubenzur", "lufenur", "novalur", "triflumur", "clorfenapir",
        "pimetrozin", "buprofezin", "piriproxifem", "flonicamid", "espirotetramat", "spirotetramat",
        "lepimectin", "etiprol", "broflanilide", "azadiractin", "bacillus thuringiensis", "lambda",
        "triflumezopirim", "metaflumizone", "cartap", "benfuracarbe", "lufenuron",
        "fenitrothion", "clorfluazur", "fluvalinat", "dimetoato", "pirimicarb", "pirimifos", "diafentiur", "espinosin", "metamidofos",
        "lambda", "cipermetr", "zeta-cipermetr", "tiametox",
    ],
    "acaricida": [
        "propargito", "fenpiroximat", "piridabem", "cihexatin", "hexitiazox", "etoxazol", "clofentezin",
        "espirodiclofen", "ciflumetofen", "cienopirafen", "bifenazat", "acequinocil", "diafentiuron",
        "fenazaquin", "amitraz", "milbemectin", "spirodiclofen",
    ],
    "nematicida": ["tioxazafem", "fluensulfon", "cadusafos", "etoprofos"],
    "regulador": ["etefon", "etefom", "ethephon", "paclobutrazol", "trinexapac", "mepiquat", "mepiquate", "clormequat"],
}

_ABAMECTINA = "abamectin"
_AMBOS = {"enxofre": {"fungicida", "acaricida"}, "spiromesifen": {"inseticida", "acaricida"},
          "espiromesifen": {"inseticida", "acaricida"}}
_SUFIXOS = {"trina", "conazol", "conazole", "strobin", "sulfuron", "sulfurom"}


def _norm(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", (texto or "").lower())
    return "".join(c for c in texto if not unicodedata.category(c).startswith("M"))


def _classe_do_ativo(ativo: str) -> set[str]:
    if _ABAMECTINA in ativo:
        return {"inseticida", "acaricida"}
    for chave, classes in _AMBOS.items():
        if chave in ativo:
            return set(classes)
    for classe, radicais in _RADICAIS.items():
        for r in radicais:
            achou = r in ativo if r in _SUFIXOS else re.search(r"(?<![a-z])" + re.escape(r), ativo)
            if achou:
                return {classe}
    return set()


def _por_principio_ativo(pa: str) -> set[str]:
    classes: set[str] = set()
    for parte in re.split(r"\s*\+\s*", _norm(pa)):
        classes |= _classe_do_ativo(parte)
    return classes


def _por_fonte(fonte: str) -> set[str]:
    f = _norm(fonte)
    return {c for c in _CLASSES if re.search(r"\b" + c + r"\b", f)}


def classe_do_produto(formulacao: str, principio_ativo: str, fonte: str = "") -> str:
    """Rótulo da classe ("Herbicida", "Inseticida/Acaricida"...) ou "" se não for possível afirmar."""
    especial = _POR_FORMULACAO.get((formulacao or "").upper())
    if especial:
        return _ROTULO[especial]
    classes = _por_principio_ativo(principio_ativo) or _por_fonte(fonte)
    if not classes:
        return "Fertilizante" if "fertilizante" in _norm(fonte) else ""
    ordem = [c for c in _CLASSES if c in classes][:2]
    return "/".join(_ROTULO[c] for c in ordem)
