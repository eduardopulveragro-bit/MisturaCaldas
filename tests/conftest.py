"""Nenhum teste pode ler ou gravar no banco real: o app carrega o .env ao ser importado."""
import pytest


@pytest.fixture(autouse=True)
def sem_banco(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_KEY", raising=False)
