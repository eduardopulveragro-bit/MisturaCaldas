"""Esqueci a senha: link assinado, de uso único e com validade, enviado por e-mail.

O link não precisa de coluna nova no banco: o token é assinado com a chave do app e amarrado à senha atual do usuário.
Quando a senha muda, o token antigo deixa de valer sozinho (uso único), e quem não conhece o hash da senha não consegue
forjar um token mesmo com a chave fraca.
"""
import hashlib
import logging
import os
import smtplib
import time
from email.message import EmailMessage

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

logger = logging.getLogger(__name__)

VALIDADE_SEGUNDOS = 60 * 60  # 1 hora
_SAL = "fieldmix-redefinir-senha"
_tentativas: dict[str, list[float]] = {}


def _serializador(chave: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(chave, salt=_SAL)


def _marca_da_senha(usuario: dict) -> str:
    return hashlib.sha256((usuario.get("password_hash") or "").encode()).hexdigest()[:24]


def gerar_token(usuario: dict, chave: str) -> str:
    return _serializador(chave).dumps({"uid": usuario["id"], "ph": _marca_da_senha(usuario)})


def ler_token(token: str, chave: str) -> dict | None:
    """Devolve {'uid', 'ph'} se a assinatura e a validade estiverem ok, senão None."""
    try:
        return _serializador(chave).loads(token, max_age=VALIDADE_SEGUNDOS)
    except (BadSignature, SignatureExpired):
        return None


def token_vale_para(usuario: dict | None, dados: dict | None) -> bool:
    return bool(usuario and dados and usuario.get("ativo", True) and dados.get("uid") == usuario["id"]
                and dados.get("ph") == _marca_da_senha(usuario))


def pode_pedir(chave: str, limite: int = 5, janela: int = 3600) -> bool:
    """Limite simples de pedidos por e-mail ou IP (em memória)."""
    agora = time.time()
    recentes = [t for t in _tentativas.get(chave, []) if agora - t < janela]
    if len(recentes) >= limite:
        _tentativas[chave] = recentes
        return False
    recentes.append(agora)
    _tentativas[chave] = recentes
    return True


def email_configurado() -> bool:
    return bool(os.environ.get("SMTP_HOST") and os.environ.get("SMTP_USER") and os.environ.get("SMTP_PASSWORD"))


def enviar_email(para: str, assunto: str, texto: str) -> bool:
    """Envia por SMTP (ex.: Gmail com senha de app). Devolve False sem lançar erro se não estiver configurado."""
    if not email_configurado():
        logger.warning("SMTP não configurado: e-mail para %s não enviado", para)
        return False
    msg = EmailMessage()
    msg["Subject"] = assunto
    msg["From"] = os.environ.get("EMAIL_REMETENTE") or os.environ["SMTP_USER"]
    msg["To"] = para
    msg.set_content(texto)
    try:
        porta = int(os.environ.get("SMTP_PORT", "587"))
        with smtplib.SMTP(os.environ["SMTP_HOST"], porta, timeout=15) as s:
            s.starttls()
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.send_message(msg)
        return True
    except Exception as e:
        logger.error("Falha ao enviar e-mail de redefinição: %s", e)
        return False
