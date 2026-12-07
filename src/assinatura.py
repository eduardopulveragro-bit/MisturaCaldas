"""Assinatura, aceite dos termos e (futuro) pagamento.

Tudo isso fica DESLIGADO por padrão: com PAGAMENTO_ATIVO ausente, ninguém é barrado nem mandado para a tela de
pagamento. O cadastro já pede o aceite dos termos e grava a versão aceita. Para ligar a cobrança, defina no Vercel
PAGAMENTO_ATIVO=1 (e, quando existir um provedor, implemente criar_checkout e o webhook).
"""
import os
from datetime import datetime, timedelta, timezone

import requests

# Mude esta versão sempre que os termos ou a política mudarem: quem aceitou outra versão é convidado a aceitar de novo
# (só quando PAGAMENTO_ATIVO está ligado).
TERMOS_VERSAO = "2026-12-06"

# Valores de exemplo: preços reais e provedor ainda não definidos.
PLANOS = [
    {"id": "mensal", "nome": "Mensal", "preco": os.environ.get("PLANO_MENSAL_PRECO", "a definir"), "periodo": "por mês"},
    {"id": "anual", "nome": "Anual", "preco": os.environ.get("PLANO_ANUAL_PRECO", "a definir"), "periodo": "por ano"},
]

STATUS_COM_ACESSO = {"ativa"}


def pagamento_ativo() -> bool:
    return os.environ.get("PAGAMENTO_ATIVO", "").strip().lower() in ("1", "true", "sim", "on")


def trial_dias() -> int:
    try:
        return max(0, int(os.environ.get("ASSINATURA_TRIAL_DIAS", "0")))
    except ValueError:
        return 0


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def _parse(ts) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None


def termos_em_dia(usuario: dict) -> bool:
    return (usuario.get("termos_versao") or "") == TERMOS_VERSAO


def tem_acesso(usuario: dict) -> bool:
    """Com a cobrança desligada, todo mundo tem acesso. Admin sempre tem."""
    if not pagamento_ativo() or usuario.get("admin"):
        return True
    status = (usuario.get("assinatura_status") or "").lower()
    expira = _parse(usuario.get("assinatura_expira_em"))
    if status in STATUS_COM_ACESSO:
        return expira is None or expira > _agora()
    if status == "trial":
        return expira is not None and expira > _agora()
    return False


def estado_inicial_cadastro() -> dict:
    """Campos de assinatura de uma conta nova: teste grátis se ASSINATURA_TRIAL_DIAS > 0, senão aguarda pagamento."""
    dias = trial_dias()
    if dias:
        return {"assinatura_status": "trial", "assinatura_expira_em": (_agora() + timedelta(days=dias)).isoformat()}
    return {"assinatura_status": "pendente"}


def migrar_tabela(supa_url: str, headers: dict) -> dict:
    """Colunas novas da tabela usuarios (idempotente). Chamada por /migrate-db.
    Quem já tinha conta fica com assinatura 'ativa' (não é barrado ao ligar a cobrança); contas novas nascem 'pendente'
    ou 'trial' pelo código (estado_inicial_cadastro)."""
    sql = """
    ALTER TABLE usuarios
      ADD COLUMN IF NOT EXISTS termos_versao text,
      ADD COLUMN IF NOT EXISTS termos_aceitos_em timestamptz,
      ADD COLUMN IF NOT EXISTS assinatura_status text NOT NULL DEFAULT 'ativa',
      ADD COLUMN IF NOT EXISTS assinatura_plano text,
      ADD COLUMN IF NOT EXISTS assinatura_expira_em timestamptz,
      ADD COLUMN IF NOT EXISTS pagamento_cliente_id text;
    """
    r = requests.post(f"{supa_url}/rest/v1/rpc/exec_sql", headers={**headers, "Prefer": ""}, json={"query": sql}, timeout=15)
    return {"status": r.status_code, "body": r.text}


def criar_checkout(usuario: dict, plano_id: str) -> str | None:
    """Devolve a URL de pagamento do provedor, ou None enquanto nenhum provedor estiver configurado.

    Quando escolher o provedor (Mercado Pago, Asaas, Stripe...), crie aqui a cobrança/assinatura e devolva o link;
    o webhook deve então marcar assinatura_status='ativa' (e assinatura_expira_em) do usuário.
    """
    return None


def dados_empresa() -> dict:
    return {
        "nome": os.environ.get("EMPRESA_RAZAO_SOCIAL", "FieldMix"),
        "cnpj": os.environ.get("EMPRESA_CNPJ", ""),
        "email": os.environ.get("EMPRESA_EMAIL", ""),
        "cidade": os.environ.get("EMPRESA_CIDADE", ""),
        "whatsapp": os.environ.get("SUPORTE_WHATSAPP", ""),
    }
