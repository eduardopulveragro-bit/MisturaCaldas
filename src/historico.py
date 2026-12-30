"""CRUD de histórico de caldas — Supabase."""
import os
import uuid
from datetime import datetime, timedelta, timezone

import requests


def _disponivel() -> bool:
    return bool(os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_SERVICE_KEY"))


def _headers():
    key = os.environ.get("SUPABASE_SERVICE_KEY", "")
    return {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }


def _url(path: str = "") -> str:
    return os.environ.get("SUPABASE_URL", "").rstrip("/") + path


PAGINA = 1000  # máximo de linhas que o Supabase devolve por consulta


def _buscar_tudo(consulta: str) -> list[dict]:
    """GET paginado em historico_caldas: `consulta` sem limit/offset e com order estável."""
    linhas: list[dict] = []
    while True:
        r = requests.get(
            _url("/rest/v1/historico_caldas") + f"?{consulta}&limit={PAGINA}&offset={len(linhas)}",
            headers=_headers(), timeout=15,
        )
        r.raise_for_status()
        lote = r.json()
        linhas.extend(lote)
        if len(lote) < PAGINA:
            return linhas


def listar(usuario_id: str, cliente_id: str | None = None) -> list[dict]:
    if not _disponivel():
        return []
    filtro = f"usuario_id=eq.{usuario_id}"
    if cliente_id:
        filtro += f"&cliente_id=eq.{cliente_id}"
    r = requests.get(
        _url("/rest/v1/historico_caldas")
        + f"?{filtro}"
        + "&order=data_aplicacao.desc,criado_em.desc"
        + "&select=*",
        headers=_headers(), timeout=10,
    )
    r.raise_for_status()
    return r.json()


def hoje_brasilia() -> str:
    """Data de hoje no horário de Brasília (o servidor roda em UTC: depois das 21h a data viraria a de amanhã)."""
    return (datetime.now(timezone.utc) - timedelta(hours=3)).strftime("%Y-%m-%d")


def criar(dados: dict) -> dict:
    if not _disponivel():
        raise RuntimeError("Supabase não configurado — histórico não disponível")
    row = {
        "id": str(uuid.uuid4()),
        "usuario_id": dados["usuario_id"],
        "data_aplicacao": dados.get("data_aplicacao") or hoje_brasilia(),
        "criado_em": dados.get("criado_em") or datetime.now(timezone.utc).isoformat(),
        "cultura": (dados.get("cultura") or "").strip(),
        "talhao": (dados.get("talhao") or "").strip(),
        "area_ha": _float_ou_none(dados.get("area_ha")),
        "vazao_l_ha": _float_ou_none(dados.get("vazao_L_ha") or dados.get("vazao_l_ha")),
        "produtos": dados.get("produtos"),
        "operacao": dados.get("operacao"),
        "temp_amb": _float_ou_none(dados.get("temp_amb")),
        "rh_amb": _float_ou_none(dados.get("rh_amb")),
        "delta_t": _float_ou_none(dados.get("delta_t")),
        "notas": (dados.get("notas") or "").strip(),
        "mensagem_original": (dados.get("mensagem_original") or "").strip(),
    }
    if dados.get("cliente_id"):
        row["cliente_id"] = dados["cliente_id"]
    r = requests.post(
        _url("/rest/v1/historico_caldas"),
        headers=_headers(), json=row, timeout=10,
    )
    if not r.ok and r.status_code == 400 and "criado_em" in r.text:
        # tabela sem a coluna criado_em: salva sem ela (a data fica só em data_aplicacao)
        row.pop("criado_em", None)
        r = requests.post(
            _url("/rest/v1/historico_caldas"),
            headers=_headers(), json=row, timeout=10,
        )
    if not r.ok and r.status_code == 400 and "mensagem_original" in r.text:
        # Coluna ainda não existe no banco — salva sem ela
        row.pop("mensagem_original", None)
        r = requests.post(
            _url("/rest/v1/historico_caldas"),
            headers=_headers(), json=row, timeout=10,
        )
    if not r.ok and r.status_code == 400 and "cliente_id" in r.text:
        # Coluna cliente_id ainda não migrada — salva sem ela
        import logging as _log
        _log.getLogger(__name__).error("historico_caldas sem coluna cliente_id: calda salva sem fazenda. Rode /migrate-db-historico")
        row.pop("cliente_id", None)
        r = requests.post(
            _url("/rest/v1/historico_caldas"),
            headers=_headers(), json=row, timeout=10,
        )
    if not r.ok:
        import logging as _log
        _log.getLogger(__name__).error("historico criar %s: %s", r.status_code, r.text)
        raise RuntimeError(f"Supabase {r.status_code}: {r.text}")
    return r.json()[0]


def atualizar(historico_id: str, usuario_id: str, dados: dict) -> dict | None:
    """Atualiza só os campos informados. Devolve None se o registro não existe ou não é do usuário."""
    if not _disponivel():
        raise RuntimeError("Supabase não configurado — histórico não disponível")
    try:
        historico_id = str(uuid.UUID(str(historico_id)))
    except ValueError:
        return None
    row: dict = {}
    for k in ("data_aplicacao", "cultura", "talhao", "notas", "mensagem_original"):
        if dados.get(k) is not None:
            row[k] = str(dados[k]).strip()
    for k in ("produtos", "operacao", "cliente_id"):
        if dados.get(k) is not None:
            row[k] = dados[k]
    for destino, origens in (("area_ha", ("area_ha",)), ("vazao_l_ha", ("vazao_L_ha", "vazao_l_ha")),
                             ("temp_amb", ("temp_amb",)), ("rh_amb", ("rh_amb",)), ("delta_t", ("delta_t",))):
        for o in origens:
            if dados.get(o) is not None:
                row[destino] = _float_ou_none(dados[o])
                break
    if not row:
        return {"id": historico_id}
    url = _url("/rest/v1/historico_caldas") + f"?id=eq.{historico_id}&usuario_id=eq.{usuario_id}"
    r = requests.patch(url, headers=_headers(), json=row, timeout=10)
    for coluna in ("mensagem_original", "cliente_id"):
        if not r.ok and r.status_code == 400 and coluna in r.text and coluna in row:
            row.pop(coluna)
            r = requests.patch(url, headers=_headers(), json=row, timeout=10)
    if not r.ok:
        import logging as _log
        _log.getLogger(__name__).error("historico atualizar %s: %s", r.status_code, r.text)
        raise RuntimeError(f"Supabase {r.status_code}: {r.text}")
    registros = r.json()
    return registros[0] if registros else None


def excluir(historico_id: str, usuario_id: str) -> bool:
    if not _disponivel():
        return False
    r = requests.delete(
        _url("/rest/v1/historico_caldas")
        + f"?id=eq.{historico_id}&usuario_id=eq.{usuario_id}",
        headers={**_headers(), "Prefer": "return=minimal"}, timeout=10,
    )
    r.raise_for_status()
    return True


def listar_todos(limit: int = 200) -> list[dict]:
    """Retorna todas as caldas de todos os usuários (uso admin)."""
    if not _disponivel():
        return []
    # data_aplicacao sempre existe; criado_em (com horário) pode estar vazio nas caldas antigas
    for ordem in ("data_aplicacao.desc,criado_em.desc.nullslast", "data_aplicacao.desc"):
        r = requests.get(
            _url("/rest/v1/historico_caldas")
            + f"?order={ordem}&limit={limit}"
            + "&select=*",
            headers=_headers(), timeout=15,
        )
        if r.status_code != 400:
            break
    r.raise_for_status()
    return r.json()


def contar_todos() -> dict:
    """Retorna {usuario_id: count} para todos os usuários."""
    if not _disponivel():
        return {}
    contagem: dict = {}
    for row in _buscar_tudo("select=usuario_id&order=id"):
        uid = row.get("usuario_id")
        if uid:
            contagem[uid] = contagem.get(uid, 0) + 1
    return contagem


def listar_do_usuario(usuario_id: str) -> list[dict]:
    """Todas as caldas de um usuário, sem o teto de 1000 (uso admin)."""
    if not _disponivel():
        return []
    return _buscar_tudo(f"usuario_id=eq.{usuario_id}&select=*&order=data_aplicacao.desc,id")


def migrar_tabela() -> dict:
    """Adiciona colunas que podem estar ausentes em tabelas criadas antes dessas features."""
    if not _disponivel():
        return {"status": 503, "body": "Supabase não configurado"}
    sql = """
    ALTER TABLE historico_caldas
      ADD COLUMN IF NOT EXISTS operacao jsonb,
      ADD COLUMN IF NOT EXISTS temp_amb float,
      ADD COLUMN IF NOT EXISTS rh_amb float,
      ADD COLUMN IF NOT EXISTS delta_t float,
      ADD COLUMN IF NOT EXISTS notas text NOT NULL DEFAULT '',
      ADD COLUMN IF NOT EXISTS talhao text NOT NULL DEFAULT '',
      ADD COLUMN IF NOT EXISTS mensagem_original text NOT NULL DEFAULT '',
      ADD COLUMN IF NOT EXISTS cliente_id uuid REFERENCES clientes(id) ON DELETE SET NULL;
    """
    r = requests.post(
        _url("/rest/v1/rpc/exec_sql"),
        headers={**_headers(), "Prefer": ""},
        json={"query": sql},
        timeout=15,
    )
    return {"status": r.status_code, "body": r.text}


def criar_tabela() -> dict:
    """Cria a tabela historico_caldas no Supabase via SQL (uso único no /init-db-historico)."""
    if not _disponivel():
        return {"status": 503, "body": "Supabase não configurado"}
    sql = """
    CREATE TABLE IF NOT EXISTS historico_caldas (
      id uuid DEFAULT gen_random_uuid() PRIMARY KEY,
      usuario_id uuid NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
      cliente_id uuid REFERENCES clientes(id) ON DELETE SET NULL,
      data_aplicacao date NOT NULL DEFAULT CURRENT_DATE,
      cultura text NOT NULL DEFAULT '',
      talhao text NOT NULL DEFAULT '',
      area_ha float,
      vazao_l_ha float,
      produtos jsonb,
      operacao jsonb,
      temp_amb float,
      rh_amb float,
      delta_t float,
      notas text NOT NULL DEFAULT '',
      criado_em timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX IF NOT EXISTS historico_caldas_usuario_idx ON historico_caldas(usuario_id);
    CREATE INDEX IF NOT EXISTS historico_caldas_data_idx ON historico_caldas(data_aplicacao DESC);
    """
    r = requests.post(
        _url("/rest/v1/rpc/exec_sql"),
        headers={**_headers(), "Prefer": ""},
        json={"query": sql},
        timeout=15,
    )
    return {"status": r.status_code, "body": r.text}


def _float_ou_none(valor):
    if valor is None or valor == "":
        return None
    try:
        return float(str(valor).replace(",", "."))
    except (ValueError, TypeError):
        return None
