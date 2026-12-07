"""CRUD de usuários via Supabase."""
import os
from urllib.parse import quote

import requests
from werkzeug.security import check_password_hash, generate_password_hash

_SUPA_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
_SUPA_KEY = os.environ.get("SUPABASE_SERVICE_KEY", "")


def _disponivel() -> bool:
    return bool(_SUPA_URL and _SUPA_KEY)


def _headers() -> dict:
    return {
        "apikey": _SUPA_KEY,
        "Authorization": f"Bearer {_SUPA_KEY}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }


def buscar_por_email(email: str) -> dict | None:
    if not _disponivel():
        return None
    r = requests.get(
        f"{_SUPA_URL}/rest/v1/usuarios?email=eq.{quote(email.lower().strip())}&select=*",
        headers=_headers(), timeout=10,
    )
    r.raise_for_status()
    rows = r.json()
    return rows[0] if rows else None


def buscar_por_id(user_id: str) -> dict | None:
    if not _disponivel():
        return None
    r = requests.get(
        f"{_SUPA_URL}/rest/v1/usuarios?id=eq.{user_id}&select=*",
        headers=_headers(), timeout=10,
    )
    r.raise_for_status()
    rows = r.json()
    return rows[0] if rows else None


def listar() -> list[dict]:
    if not _disponivel():
        return []
    r = requests.get(
        f"{_SUPA_URL}/rest/v1/usuarios?select=*&order=criado_em.asc",
        headers=_headers(), timeout=10,
    )
    r.raise_for_status()
    return r.json()


def contar() -> int:
    if not _disponivel():
        return 0
    r = requests.get(
        f"{_SUPA_URL}/rest/v1/usuarios?select=id",
        headers={**_headers(), "Prefer": "count=exact"}, timeout=10,
    )
    r.raise_for_status()
    content_range = r.headers.get("content-range", "0/0")
    try:
        return int(content_range.split("/")[-1])
    except (ValueError, IndexError):
        return len(r.json())


def criar(email: str, nome: str, senha: str, admin: bool = False, telefone: str = "", extras: dict | None = None) -> dict:
    row = {
        "email": email.lower().strip(),
        "nome": nome.strip(),
        "password_hash": generate_password_hash(senha),
        "ativo": True,
        "admin": admin,
        "plano": "trial",
        "telefone": telefone.strip(),
    }
    row.update(extras or {})
    r = requests.post(
        f"{_SUPA_URL}/rest/v1/usuarios",
        headers=_headers(), json=row, timeout=10,
    )
    # colunas que o banco ainda não tem (falta rodar /migrate-db): cria a conta mesmo assim, sem elas
    for _ in range(8):
        if r.ok or r.status_code != 400:
            break
        faltando = [c for c in list(row) if c != "email" and c in r.text]
        if not faltando:
            break
        for c in faltando:
            row.pop(c, None)
        r = requests.post(
            f"{_SUPA_URL}/rest/v1/usuarios",
            headers=_headers(), json=row, timeout=10,
        )
    r.raise_for_status()
    return r.json()[0]


def atualizar_senha(user_id: str, senha: str) -> bool:
    return atualizar(user_id, {"password_hash": generate_password_hash(senha)})


def atualizar(user_id: str, campos: dict) -> bool:
    """PATCH de campos soltos do usuário (aceite de termos, assinatura...)."""
    r = requests.patch(
        f"{_SUPA_URL}/rest/v1/usuarios?id=eq.{user_id}",
        headers={**_headers(), "Prefer": "return=minimal"}, json=campos, timeout=10,
    )
    return r.ok


def verificar_senha(email: str, senha: str) -> dict | None:
    usuario = buscar_por_email(email)
    if not usuario or not usuario.get("ativo"):
        return None
    if check_password_hash(usuario["password_hash"], senha):
        return usuario
    return None


def excluir(user_id: str) -> None:
    requests.delete(
        f"{_SUPA_URL}/rest/v1/usuarios?id=eq.{user_id}",
        headers={**_headers(), "Prefer": "return=minimal"}, timeout=10,
    ).raise_for_status()


def atualizar_ativo(user_id: str, ativo: bool) -> None:
    requests.patch(
        f"{_SUPA_URL}/rest/v1/usuarios?id=eq.{user_id}",
        headers={**_headers(), "Prefer": "return=minimal"},
        json={"ativo": ativo}, timeout=10,
    ).raise_for_status()


def atualizar_onboarding(user_id: str, tipo: str, config_equipamento=None) -> bool:
    payload: dict = {"tipo": tipo, "onboarding_completo": True}
    try:
        r = requests.patch(
            f"{_SUPA_URL}/rest/v1/usuarios?id=eq.{user_id}",
            headers={**_headers(), "Prefer": "return=minimal"},
            json=payload, timeout=10,
        )
        if not r.ok:
            import logging
            logging.getLogger(__name__).error("atualizar_onboarding falhou: %s %s", r.status_code, r.text)
            return False
        r.raise_for_status()
        return True
    except Exception as e:
        import logging
        logging.getLogger(__name__).error("atualizar_onboarding exception: %s", e)
        return False


def migrar_tabela() -> dict:
    """Adiciona colunas tipo e onboarding_completo se ainda não existirem."""
    if not _disponivel():
        return {"status": 503, "body": "Supabase não configurado"}
    sql = """
    ALTER TABLE usuarios
      ADD COLUMN IF NOT EXISTS tipo text NOT NULL DEFAULT 'produtor',
      ADD COLUMN IF NOT EXISTS onboarding_completo boolean NOT NULL DEFAULT false;
    """
    r = requests.post(
        f"{_SUPA_URL}/rest/v1/rpc/exec_sql",
        headers={**_headers(), "Prefer": ""},
        json={"query": sql},
        timeout=15,
    )
    if r.status_code in (200, 201, 204):  # colunas de termos e assinatura
        from src.assinatura import migrar_tabela as _migrar_assinatura
        return _migrar_assinatura(_SUPA_URL, _headers())
    return {"status": r.status_code, "body": r.text}


def criar_tabela() -> dict:
    """Cria a tabela usuarios via RPC exec_sql do Supabase (uso único no /init-db)."""
    sql = """
    CREATE TABLE IF NOT EXISTS usuarios (
      id uuid DEFAULT gen_random_uuid() PRIMARY KEY,
      email text UNIQUE NOT NULL,
      nome text NOT NULL,
      password_hash text NOT NULL,
      ativo boolean DEFAULT true,
      admin boolean DEFAULT false,
      tipo text NOT NULL DEFAULT 'produtor',
      onboarding_completo boolean NOT NULL DEFAULT false,
      plano text DEFAULT 'trial',
      criado_em timestamptz DEFAULT now()
    );
    """
    r = requests.post(
        f"{_SUPA_URL}/rest/v1/rpc/exec_sql",
        headers={**_headers(), "Prefer": ""},
        json={"query": sql},
        timeout=15,
    )
    return {"status": r.status_code, "body": r.text}
