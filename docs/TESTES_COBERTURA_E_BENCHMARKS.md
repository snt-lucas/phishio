# Testes, Cobertura e Benchmarks

A qualidade e o desempenho do **Phishio** são validados por uma suíte automatizada em **pytest** com simulação isolada do Google Cloud Firestore, além de testes de carga distribuídos em **Locust** orientados ao SLA de resposta da API.

## Configuração do `pytest` e Isolamento com Mocks

O arquivo [`pytest.ini`](../pytest.ini) padroniza a execução dos testes na raiz do projeto:

- **`testpaths = tests`:** diretório raiz dos testes.
- **`python_files = test_*.py`:** descoberta automática dos módulos de teste.
- **`addopts = --cov=runtime --cov-report=term-missing`:** coleta de cobertura de código sobre o pacote `runtime/` com relatório de linhas não cobertas no terminal.
- **`pythonpath = . runtime`:** permite importações tanto via `runtime.main` quanto via `core.*`.

### Fixture Global `mock_firestore` ([`tests/conftest.py`](../tests/conftest.py))

A fixture `mock_firestore` possui `autouse=True` e substitui `runtime.main.db` por um `MagicMock` com métodos assíncronos (`AsyncMock`) para `collection().add`, `document().get`, `document().set` e `document().update`. Por padrão, `mock_doc.exists` é `False`, simulando um *Cache MISS* inicial sem:

- Exigir acesso de rede ou consumir cota gRPC real do Google Cloud Firestore.
- Provocar erros de `Event loop is closed` ao usar `fastapi.testclient.TestClient` em sequência.

## Pré-requisitos de Artefatos para Execução Local

Como [`runtime/main.py`](../runtime/main.py) instancia `SearchEngine()` no momento da importação do módulo, a pasta `data/` deve conter os artefatos exigidos por [`SearchEngine`](../runtime/core/SearchEngine.py) antes de invocar o `pytest`:

- `data/document_map.json`
- `data/norms.json`
- `data/idf_warm.db`
- `data/postings.bin`

Em execuções de CI ou ambientes sem a base completa indexada, é possível inicializar artefatos vazios (como faz o workflow [`.github/workflows/pipeline.yml`](../.github/workflows/pipeline.yml)) e garantir que os recursos `stopwords` e `punkt` do NLTK estejam instalados. Os testes de `SearchEngine` em [`tests/test_search_engine.py`](../tests/test_search_engine.py) continuam válidos tanto com artefatos mínimos quanto com a base completa, validando os tipos e faixas de retorno.

## Inventário de Cenários Automatizados

A suíte é composta por 9 módulos em [`tests/`](../tests):

| Arquivo | Escopo | Cenários Cobertos |
| :--- | :--- | :--- |
| [`test_api.py`](../tests/test_api.py) | Integração e SLA | `test_api_performance_and_accuracy` (aquecimento + verificação `/check_url` em `< 500 ms` com campo `score`), `test_report_url_success` (`voto: 1`), `test_report_invalid_vote` (rejeição HTTP `422` para `voto: 5`) |
| [`test_blackbox.py`](../tests/test_blackbox.py) | Caixa-preta / Fluxo E2E | `test_handshake_flow_complete` (1a chamada sem DOM -> `needs_content`; 2a chamada com DOM -> `safe`/`suspicious`/`phishing`), `test_cache_persistence_performance`, `test_false_positive_google` (simula documento verificado `safe` no Firestore) |
| [`test_client_consent.py`](../tests/test_client_consent.py) | Consentimento LGPD | `test_registrar_consentimento_sucesso` (valida chamada à coleção `user_consent` com `ip_hash`, `versao_termo` e `ultimo_ip_mascarado`), `test_registrar_consentimento_db_indisponivel` (`503` quando `db = None`), `test_registrar_consentimento_payload_invalido` (`422`) |
| [`test_config.py`](../tests/test_config.py) | Resiliência de configuração | `test_missing_secrets_file` (valida tratamento quando `SECRETS_FILE` aponta para caminho inexistente) |
| [`test_edge_cases.py`](../tests/test_edge_cases.py) | Borda e Concorrência | `test_empty_dom` (DOM `""` retorna `needs_content`), `test_null_dom` (`dom: None` retorna `200` ou `422`), `test_concurrency` (10 requisições assíncronas simultâneas via `httpx.AsyncClient` e `ASGITransport`) |
| [`test_geolocator.py`](../tests/test_geolocator.py) | Geolocalização offline | `test_geolocator_special_ips` (`127.0.0.1` retorna dicionário; IP inválido retorna `"Desconhecido"`), `test_geolocator_database_failure` (simula erro de disco no `geoip2.database.Reader` garantindo não propagação de exceção) |
| [`test_linguistic.py`](../tests/test_linguistic.py) | Motor linguístico (PLN) | `TestLinguisticEngine`: `test_process_text_standard_url`, `test_process_text_special_characters`, `test_process_text_empty_string`, `test_process_text_weird_languages` (chinês, cirílico, árabe) e `test_nltk_resources_loaded` (`stopwords` e `punkt`) |
| [`test_search_engine.py`](../tests/test_search_engine.py) | Motor vetorial | `test_cosine_similarity_ranking` (verifica dicionário TF-IDF e score em `[0.0, 1.0]`), `test_busca_paginada` (respeita `resultados_por_pagina=5`), `test_cenario_a_linkedin` (conteúdo benigno abaixo de `LIMIAR_ALERTA = 0.40`) |
| [`test_security.py`](../tests/test_security.py) | Robustez e segurança | `test_sql_nosql_injection` (query string com operador estilo NoSQL), `test_payload_ddos_dom` (DOM de 5 MB sem erro `500`), `test_malformed_url` (`javascript:alert(1)` sem erro `500`), `test_headers_exposure` (`/openapi.json` sem `x-powered-by` ou `server: uvicorn`) |

## Executando o `pytest` e Relatórios de Cobertura

Com o ambiente virtual ativado na raiz do repositório:

```bash
# Executar toda a suíte com relatório de cobertura (já configurado no pytest.ini)
pytest -v

# Executar um arquivo específico de teste
pytest tests/test_client_consent.py -v

# Gerar relatório de cobertura navegável em HTML (pasta htmlcov/)
pytest --cov=runtime --cov-report=html
```

No Windows PowerShell, certifique-se de que `.` e `runtime` estejam no `PYTHONPATH` caso execute comandos fora do `pytest.ini`:

```powershell
$env:PYTHONPATH = ".;./runtime"
pytest tests/ -v
```

## Testes de Carga e Benchmarks com Locust

Os testes de estresse estão implementados em [`tests/locustfile.py`](../tests/locustfile.py) e auxiliados pelo inicializador [`tests/start_stress_test.py`](../tests/start_stress_test.py).

### Cenário Simulado (`PhishioCheckUrlUser`)

- **Tempo de espera entre requisições:** `between(5, 10)` segundos, simulando leitura de página entre navegações.
- **Massa de URLs (`URLS_CONHECIDAS`):** lista de 50 URLs fixas (`https://example.com/cached_site_0` a `49`) para exercitar o comportamento de *Cache HIT* após as requisições iniciais.
- **Payload gerado:** `generate_random_dom()` constrói páginas HTML com 30 termos sorteados de um vocabulário típico de *phishing* (`banco`, `seguro`, `atualizacao`, `conta`, `cartao`, `token`, `urgente`, `pix`, `promocao`, `gratis`).
- **Critério de SLA no interceptador:** toda resposta com status diferente de `200` ou tempo decorrido superior a **0,5 segundos (500 ms)** é marcada como falha (`response.failure(...)`).

### Execução do Teste de Carga

1. **Inicie a API** (no Windows, utilize o script auxiliar que configura `WindowsProactorEventLoopPolicy` em `127.0.0.1:8000`):

```bash
python tests/start_stress_test.py
```

2. **Em outro terminal, execute o Locust:**

```bash
# Modo com interface Web (padrão em http://localhost:8089)
locust -f tests/locustfile.py --host=http://127.0.0.1:8000

# Modo headless (exemplo: 50 usuários simultâneos, taxa de spawn 5/s, duração 1 minuto)
locust -f tests/locustfile.py --host=http://127.0.0.1:8000 --headless -u 50 -r 5 -t 1m
```

## Documentação Relacionada

- [Arquitetura e Motor Vetorial](ARQUITETURA_E_MOTOR_VETORIAL.md)
- [Persistência, Infraestrutura e Privacidade](PERSISTENCIA_INFRAESTRUTURA_E_PRIVACIDADE.md)
- [Guia de Instalação e Execução Local](GUIA_INSTALACAO_E_EXECUCAO.md)
