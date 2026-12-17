# Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
# e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
# Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.

import time
from fastapi.testclient import TestClient
from runtime.main import app

client = TestClient(app)


def test_api_performance_and_accuracy():
    """
    Testes de Integração de Sistemas: Foco no comportamento geral e nos recursos não funcionais (Performance).
    """
    client.post(
        "/check_url", json={"url": "http://warmup.com", "dom": "<html></html>"})

    start_time = time.time()

    payload = {
        "url": "https://blog.megajogos.com.br/comoganhar-creditos-gratis-megajogos/",
        "dom": "<html><body>Como ganhar créditos grátis no MegaJogos</body></html>",
    }

    response = client.post("/check_url", json=payload)

    end_time = time.time()
    execution_time_ms = (end_time - start_time) * 1000

    assert response.status_code == 200, (
        f"A API falhou com status: {response.status_code} - {response.text}"
    )

    data = response.json()
    assert "score" in data, "A resposta deve conter o ranqueamento do cosseno"

    assert execution_time_ms < 500, (
        f"Performance ruim: A API demorou {execution_time_ms:.2f}ms"
    )


def test_report_url_success():
    """Testa a rota de crowdsourcing (reportar url) com um voto válido."""
    payload = {"url": "http://phishing-confirmado.com", "voto": 1}
    response = client.post("/reportar_url", json=payload)
    assert response.status_code == 200
    assert response.json().get("success") is True


def test_report_invalid_vote():
    """Garante que a API negue votos fora do escopo permitido (-1 e 1)."""
    payload = {"url": "http://site-teste.com", "voto": 5}
    response = client.post("/reportar_url", json=payload)
    assert response.status_code == 422, "A API deve rejeitar votos diferentes de -1, 0 ou 1"
