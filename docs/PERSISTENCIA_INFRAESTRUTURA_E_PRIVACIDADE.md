# Persistência, Infraestrutura e Privacidade

O back-end do **Phishio** persiste reputação colaborativa, histórico de reportes geolocalizados e registros de consentimento no **Google Cloud Firestore**, combinando auditoria local, geolocalização offline via MaxMind GeoLite2, controles de conformidade com a LGPD e proteção contra adulteração de cabeçalhos de IP (*IP Spoofing*).

## Integração com Google Cloud Firestore

A inicialização da conexão com o banco em nuvem ocorre no carregamento do módulo [`runtime/main.py`](../runtime/main.py):

1. **Credenciais de Serviço:** lê o arquivo apontado por `SECRETS_FILE` definido em [`runtime/core/Config.py`](../runtime/core/Config.py) (`runtime/secrets`) via `service_account.Credentials.from_service_account_file`.
2. **Pool HTTP e Cliente Assíncrono:** configura um `requests.Session` com `HTTPAdapter(pool_connections=100, pool_maxsize=100)` e instancia `firestore.AsyncClient(credentials=gcp_credentials, client_options=ClientOptions())`.
3. **Variáveis de Ambiente e Event Loop:** define `GRPC_PYTHON_BUILD_SYSTEM_OPENSSL="1"` e `GOOGLE_AUTH_HTTPLIB2_MAX_RETRIES="5"`. Em ambientes Windows (`sys.platform == "win32"`), aplica `asyncio.WindowsProactorEventLoopPolicy()`.
4. **Degradação Graciosa:** caso `runtime/secrets` esteja ausente ou ocorra falha de autenticação, o erro é registrado em nível `CRITICAL`, `db` permanece `None` e os endpoints dependentes do banco passam a responder HTTP `503`.

## Modelo de Dados no Firestore

A API opera sobre três coleções principais no Firestore:

| Coleção | Chave do Documento | Campos Persistidos | Origem das Escritas |
| :--- | :--- | :--- | :--- |
| `reputacao_urls_v2` | Hash `SHA-256` da URL normalizada (`generate_firestore_id`) | `url`, `status`, `consensus_score`, `total_votos`, `votos_phishing`, `votos_seguro`, `verificado_sistema`, `score_vetorial`, `last_updated` | `POST /check_url`, `POST /reportar_url` e [`runtime/ingest_firestore.py`](../runtime/ingest_firestore.py) |
| `reports_geolocalizados` | ID gerado automaticamente pelo Firestore | `url`, `ip`, `estado`, `cidade`, `pais`, `voto`, `timestamp` (`America/Sao_Paulo`) | `POST /reportar_url` |
| `user_consent` | Hash `SHA-256` do IP do cliente com salt interno | `ip_hash`, `consent`, `versao_termo`, `user_agent`, `data_aceite`, `ultimo_ip_mascarado` | `POST /registrar_consentimento` |

## Consenso Comunitário e Auditoria de Votos (`POST /reportar_url`)

O endpoint `POST /reportar_url` ([`runtime/main.py`](../runtime/main.py)) recebe `ReportRequest` (`url: str` e `voto: int` restrito por Pydantic a `ge=-1, le=1`) e executa o fluxo unificado:

1. **Extração de IP e Geolocalização:** obtém o IP validado via `get_secure_client_ip(request)` e consulta a localização via `get_location_by_ip(client_ip)`.
2. **Registro de Evento Geolocalizado:** adiciona um documento em `reports_geolocalizados` com fuso horário `America/Sao_Paulo`.
3. **Atualização Atômica de Consenso:** executa `set(..., merge=True)` no documento `reputacao_urls_v2/{url_id}` utilizando operações atômicas `firestore.Increment`:
   - `total_votos`: `+1`
   - `votos_phishing`: `+1` se `voto == 1`, senão `0`
   - `votos_seguro`: `+1` se `voto == -1`, senão `0`
   - `consensus_score`: `+voto`
   - `last_updated`: `firestore.SERVER_TIMESTAMP`
4. **Reavaliação de Status por Consenso:** lê o documento atualizado e promove o `status` caso atinja um dos limiares:
   - `consensus_score >= 15` -> atualiza `status` para `"phishing"`.
   - `consensus_score < 0` -> atualiza `status` para `"safe"`.
5. **Log de Auditoria Local (`log_vote_audit`):** registra de forma não bloqueante (`asyncio.to_thread`) uma linha em `audit_votes.log` contendo timestamp em `America/Sao_Paulo`, `url_id`, `voto` e `novo_status`.

## Geolocalização Offline (`runtime/core/GeoLocator.py`)

Para evitar latência e dependência de APIs externas de geolocalização durante os reportes, o módulo [`GeoLocator.py`](../runtime/core/GeoLocator.py) resolve IPs localmente:

- **Base Local:** consulta `data/GeoLite2-City.mmdb` (`GEOIP_DB_PATH`) por meio de `geoip2.database.Reader`.
- **Tratamento de Rede Local:** a função `is_private_ip(ip)` usa a biblioteca padrão `ipaddress` para identificar endereços privados ou *loopback*. Para esses IPs e para `"localhost"`, retorna `{"estado": "Local", "cidade": "Local", "pais": "Local"}`.
- **Resiliência:** se `GeoLite2-City.mmdb` não existir, se o IP não constar na base (`geoip2.errors.AddressNotFoundError`) ou se ocorrer erro de leitura em disco, retorna o dicionário padronizado `{"estado": "Desconhecido", "cidade": "Desconhecido", "pais": "Desconhecido"}` sem interromper a requisição.

## Privacidade (LGPD) e Proteção contra IP Spoofing

### Registro de Consentimento e Anonimização (`POST /registrar_consentimento`)

O endpoint `POST /registrar_consentimento` registra a concordância do usuário com os termos da extensão na coleção `user_consent`:

- **Identificador Anonimizado (`ip_hash`):** gera o ID do documento com hash `SHA-256` combinando o IP extraído do cliente e um *salt* interno da aplicação.
- **Mascaramento de IP (`ultimo_ip_mascarado`):** armazena apenas o primeiro octeto visível no formato `<primeiro_octeto>.*.*.*` (`f"{client_ip.split('.')[0]}.*.*.*"`), evitando gravar o IP completo no registro de consentimento.
- **Metadados de Auditoria:** persiste `consent: True`, `versao_termo`, `user_agent` e `data_aceite` (`firestore.SERVER_TIMESTAMP`).

### Proteção contra IP Spoofing (`get_secure_client_ip`)

Para impedir que clientes mal-intencionados forjem cabeçalhos HTTP como `X-Forwarded-For` ou `X-Real-IP` para manipular a geolocalização ou a anonimização de consentimento, `get_secure_client_ip(request)` valida a origem TCP da conexão:

1. Obtém `remote_addr = request.client.host` (ou `"IP_Desconhecido"` se ausente).
2. Verifica se `X-Forwarded-For` ou `X-Real-IP` foram enviados.
3. Aceita tais cabeçalhos **somente** quando `remote_addr` pertence ao conjunto `TRUSTED_PROXIES` configurado em [`runtime/main.py`](../runtime/main.py) (priorizando o primeiro IP de `X-Forwarded-For`, ou `X-Real-IP` como alternativa).
4. Caso `remote_addr` não esteja em `TRUSTED_PROXIES`, descarta os cabeçalhos de proxy, registra um alerta `[AUDITORIA] Tentativa de IP Spoofing bloqueada!` e utiliza diretamente `remote_addr`.

### Política de CORS

O middleware `CORSMiddleware` em [`runtime/main.py`](../runtime/main.py) autoriza requisições de `http://localhost`, `http://127.0.0.1` e origens que correspondam à expressão regular `^chrome-extension://.*`.

## Empacotamento Docker e Pipeline CI/CD

### Contêiner Docker ([`Dockerfile`](../Dockerfile))

- **Imagem base:** `python:3.10-slim`.
- **Variáveis de ambiente:** `PYTHONDONTWRITEBYTECODE=1`, `PYTHONUNBUFFERED=1` e `PYTHONPATH=/app:/app/runtime`.
- **Preparo:** instala `requirements.txt`, baixa os recursos `stopwords` e `punkt` do NLTK e copia o projeto para `/app`.
- **Comando padrão:** `uvicorn runtime.main:app --host 0.0.0.0 --port 8000`.

### Esteira GitHub Actions ([`.github/workflows/pipeline.yml`](../.github/workflows/pipeline.yml))

Acionada em eventos de `push` e `pull_request` na branch `main`, com três jobs:

1. **`build-and-test-api`:** provisiona Python `3.12`, instala `requirements.txt` e dependências de teste, baixa `stopwords` e `punkt` do NLTK, grava `runtime/secrets` a partir do secret `FIREBASE_CREDENTIALS`, cria artefatos vazios/mock em `data/` (`document_map.json`, `norms.json`, `vocabulario.json`, `idf.json`, `postings.bin` e `idf_warm.db`) e executa `pytest tests/ -v --cov=runtime --cov-report=term-missing`.
2. **`package-extension`:** compacta a pasta [`extension/`](../extension) em `phishio_extension.zip` e atualiza a release com tag `latest` no GitHub (`Phishio Beta (Última Versão)`).
3. **`deploy`:** executado após `build-and-test-api` exclusivamente em `push` para `refs/heads/main`; conecta-se à VM via SSH (`VM_HOST`, `VM_USER`, `VM_SSH_KEY`), garante que o serviço `docker` esteja ativo, atualiza o repositório com `git config pull.ff only` e executa `deploy_phishio.sh`.

## Documentação Relacionada

- [Arquitetura e Motor Vetorial](ARQUITETURA_E_MOTOR_VETORIAL.md)
- [Extensão Chrome (Manifest V3)](EXTENSAO_CHROME.md)
- [Testes, Cobertura e Benchmarks](TESTES_COBERTURA_E_BENCHMARKS.md)
- [Guia de Instalação e Execução Local](GUIA_INSTALACAO_E_EXECUCAO.md)
