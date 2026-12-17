# Arquitetura e Motor Vetorial

O **Phishio** adota uma arquitetura híbrida cliente-servidor que integra **Recuperação de Informação (Modelo Vetorial TF-IDF e Similaridade do Cosseno)** e **Crowdsourcing (reputação colaborativa)** para detectar páginas de *phishing* em tempo real. O núcleo do back-end é servido por uma API assíncrona em **FastAPI** ([`runtime/main.py`](../runtime/main.py), versão `1.0.0`) acoplada ao módulo [`SearchEngine`](../runtime/core/SearchEngine.py) e ao cliente assíncrono do **Google Cloud Firestore**.

## Visão Geral da Arquitetura Híbrida

A divisão de responsabilidades busca conciliar baixa latência em URLs já conhecidas com capacidade de generalização textual para páginas inéditas (*Zero-Hour Phishing*):

1. **Camada de Reputação e Cache (Google Cloud Firestore):** armazena vereditos consolidados por autoridade do sistema e votos acumulados da comunidade na coleção `reputacao_urls_v2`.
2. **Camada de Análise Vetorial (Motor TF-IDF + Cosseno):** executa pré-processamento linguístico, cálculo de pesos TF-IDF e ranqueamento por similaridade do cosseno contra uma base indexada localmente em arquitetura *Tiered Storage*.

```mermaid
flowchart TD
    A["Extensão Chrome (Manifest V3)"] -->|"1. Handshake URL-First: POST /check_url (apenas URL)"| B["FastAPI (/check_url)"]
    B --> C["Normalização + SHA-256 (generate_firestore_id)"]
    C --> D{"Consulta Firestore (reputacao_urls_v2)"}
    D -->|"verificado_sistema == True"| E["Cache HIT Autoridade (status + consensus_score)"]
    D -->|"consensus_score >= 15"| F["Cache HIT Comunidade (phishing)"]
    D -->|"consensus_score < 0"| G["Cache HIT Comunidade (safe)"]
    D -->|"Ausente ou 0 <= score < 15"| H{"DOM fornecido no payload?"}
    H -->|"Não / Vazio"| I["Retorna status: needs_content (score 0.0)"]
    I -->|"2. Content Script extrai e higieniza DOM"| A
    A -->|"3. Reenvio completo: POST /check_url (url, content, dom)"| B
    H -->|"Sim"| J["Linguistic.process_text (HTML -> Tokens Stemmed)"]
    J --> K["SearchEngine.gerar_vetor_consulta_tfidf"]
    K --> L["SearchEngine.ranquear_documentos_completo (Top 20 termos)"]
    L --> M{"Classificação por Limiar de Cosseno"}
    M -->|"score > 0.75"| N["phishing"]
    M -->|"0.4 < score <= 0.75"| O["suspicious"]
    M -->|"score <= 0.4 ou sem resultados"| P["safe"]
    N --> Q["Persiste verificado_sistema=True no Firestore"]
    O --> Q
    P --> Q
```

## Protocolo Handshake URL-First (`POST /check_url`)

Para evitar a transmissão desnecessária do código HTML/DOM em toda navegação, a verificação opera em duas fases opcionais via endpoint `POST /check_url` ([`runtime/main.py`](../runtime/main.py)):

### 1. Normalização e Desduplicação da URL

A função `generate_firestore_id(url: str) -> str` gera identificadores determinísticos para maximizar *Cache HITs* independentemente de variações superficiais de endereço:

1. Converte a string para minúsculas e remove espaços nas extremidades (`lower().strip()`).
2. Remove os prefixos `https://`, `http://` e `www.`.
3. Descarta parâmetros de consulta (`?`) e fragmentos (`#`).
4. Remove barras finais (`rstrip("/")`).
5. Calcula o resumo criptográfico **SHA-256** em UTF-8.

### 2. Regras de Decisão no Cache do Firestore

Com o `doc_id` calculado, a API consulta `db.collection("reputacao_urls_v2").document(doc_id)`:

| Condição no Documento | Comportamento | Resposta Retornada |
| :--- | :--- | :--- |
| `verificado_sistema == True` | *Cache HIT* de autoridade | `status` gravado no banco e `consensus_score` |
| `consensus_score >= 15` | *Cache HIT* comunitário positivo para ameaça | `status = "phishing"` e `consensus_score` |
| `consensus_score < 0` | *Cache HIT* comunitário positivo para segurança | `status = "safe"` e `consensus_score` |
| Documento inexistente ou `0 <= consensus_score < 15` | *Cache MISS* / *Cache NEUTRAL* | Prossegue para verificação de conteúdo |

### 3. Solicitação de Conteúdo ou Acionamento Vetorial

- Caso `request.dom` esteja ausente ou vazio após `strip()`, a API responde imediatamente com `{"status": "needs_content", "score": 0.0}`.
- Caso `request.dom` seja enviado, a API define `texto_base = request.content if request.content else request.dom` e despacha a vetorização e o ranqueamento para threads separadas via `asyncio.to_thread`, evitando bloquear o *event loop* assíncrono do FastAPI.

## Pré-processamento Linguístico (`runtime/core/Linguistic.py`)

A função [`process_text(conteudo_html: str) -> list[str]`](../runtime/core/Linguistic.py) implementa o pipeline de Processamento de Linguagem Natural (PLN) responsável por transformar HTML bruto em radicais normalizados:

1. **Remoção de tags não textuais:** utiliza `BeautifulSoup(conteudo_html, 'html.parser')` e remove os elementos `<script>` e `<style>` com `.decompose()`, extraindo o texto visível com `get_text(separator=' ')`.
2. **Separação de delimitadores técnicos:** substitui `.`, `/`, `-` e `_` por espaços em branco via expressão regular `[./\-_]`.
3. **Filtragem léxica:** mantém apenas letras latinas e caracteres acentuados da língua portuguesa (`a-zA-Záéíóúàèìòùãõâêîôûç`) e converte tudo para minúsculas.
4. **Tokenização e remoção de ruído:** divide o texto por espaços (`split()`) e descarta tokens com comprimento menor ou igual a 2 caracteres (`len(token) > 2`) ou presentes no conjunto `STOPWORDS`.
5. **Stopwords customizadas:** combina `nltk.corpus.stopwords.words('portuguese')` com os termos web `{"http", "https", "www", "com", "br", "net", "org", "gov", "edu"}`.
6. **Stemming:** aplica `nltk.stem.SnowballStemmer("portuguese")` sobre cada token remanescente.

Na inicialização do módulo, os recursos `corpora/stopwords` e `tokenizers/punkt` do NLTK são verificados e baixados automaticamente caso não estejam presentes no ambiente.

## Motor Vetorial TF-IDF, Similaridade do Cosseno e Limiares

A classe [`SearchEngine`](../runtime/core/SearchEngine.py) executa a recuperação e o ranqueamento de documentos indexados:

### Vetorização da Consulta

Em `gerar_vetor_consulta_tfidf(query_string)`:

1. Extrai a lista de radicais com `process_text(query_string)`.
2. Computa a frequência absoluta de cada termo na página analisada (`tf`).
3. Consulta o peso IDF (`get_idf_weight(termo)`) e inclui no vetor esparso apenas termos presentes no vocabulário com `idf > 0`:

```text
peso(termo, consulta) = tf(termo, consulta) * idf(termo)
```

### Poda de Consulta e Similaridade do Cosseno

Em `ranquear_documentos_completo(consulta_tfidf)`:

1. **Poda de consulta (*Query Pruning*):** ordena os termos do vetor de consulta por peso TF-IDF decrescente e seleciona no máximo os **20 termos** mais discriminatórios (`[:20]`).
2. **Recuperação de *postings*:** para cada termo focado, lê o mapa `{doc_id: tf}` e calcula `vetor_doc[termo] = tf * idf_termo`.
3. **Cálculo da norma da consulta:** calcula `norma_query = sqrt(sum(p ** 2 for p in consulta_tfidf.values()))`.
4. **Similaridade do Cosseno:** para cada documento candidato, recupera sua norma pré-calculada em `self.doc_norms` (com fallback `1.0`) e calcula:

```text
score(consulta, doc) = sum(consulta_tfidf[t] * vetor_doc[t]) / (norma_query * norma_doc)
```

5. Ordena os pares `(doc_id, score)` em ordem decrescente de similaridade (mantendo apenas `score > 0`).

### Limiares de Classificação e Gravação Automática

No endpoint `POST /check_url` ([`runtime/main.py`](../runtime/main.py)), o maior score retornado (`resultados[0][1]`) determina o veredito final:

| Faixa de Similaridade (`maior_score`) | Status Atribuído | Comportamento na Base |
| :--- | :--- | :--- |
| `maior_score > 0.75` | `phishing` | Persiste no Firestore com `verificado_sistema: True` e `score_vetorial` |
| `0.4 < maior_score <= 0.75` | `suspicious` | Persiste no Firestore com `verificado_sistema: True` e `score_vetorial` |
| `maior_score <= 0.4` | `safe` | Persiste no Firestore com `verificado_sistema: True` e `score_vetorial` |
| Lista de resultados vazia | `safe` | Retorna `score = 0.0` sem gravação em cache |

A classe `SearchEngine` também disponibiliza o método utilitário `buscar(query_string, pagina=1, resultados_por_pagina=10)` para consultas paginadas com resolução de URL via `get_document_url`.

## Armazenamento em Camadas (Tiered Storage)

Para viabilizar consultas de baixa latência sem carregar integralmente um índice invertido monolítico em memória RAM, o sistema particiona os artefatos de [`DATA_DIR`](../runtime/core/Config.py) (`data/`) em três camadas:

| Camada | Artefato / Mecanismo | Conteúdo Armazenado | Estratégia de Acesso |
| :--- | :--- | :--- | :--- |
| **Hot (RAM)** | `data/norms.json` | Normas L2 pré-calculadas por `doc_id` | Carregado integralmente na inicialização (`self.doc_norms`), seguido de `gc.collect()` |
| **Hot (RAM)** | `@lru_cache(maxsize=10000)` | Pesos IDF e URLs de documentos mais consultados | Cache em memória para `get_idf_weight` e `get_document_url` |
| **Warm (SSD / SQLite)** | `data/idf_warm.db` | Tabela `idf_table(term TEXT PRIMARY KEY, weight REAL, offset INTEGER, length INTEGER)` com índice `idx_term` | Consulta indexada via `sqlite3.connect(..., check_same_thread=False)` |
| **Cold (SSD / Binário)** | `data/postings.bin` | Listas de *postings* serializadas em JSON UTF-8 compacto | Leitura direta por byte-offset (`seek(offset)` + `read(length)`) protegida por `threading.Lock()` |
| **Streaming Sob Demanda** | `data/document_map.json` | Mapeamento `doc_id -> URL` | Leitura em fluxo via `ijson.kvitems` em `get_document_url` |

## Contrato de Endpoints da API FastAPI

A aplicação FastAPI expõe quatro rotas principais em [`runtime/main.py`](../runtime/main.py):

| Método e Rota | Modelo de Entrada (Pydantic) | Modelo / Formato de Resposta | Códigos HTTP | Finalidade |
| :--- | :--- | :--- | :--- | :--- |
| `GET /extension` | Nenhum | `RedirectResponse` para a página do projeto | `301` | Redirecionamento para a landing page da extensão |
| `POST /check_url` | `CheckUrlRequest` (`url: Optional[str]`, `dom: Optional[str] = ""`, `content: Optional[str] = ""`) | `CheckUrlResponse` (`status: str`, `score: float`) | `200`, `422`, `500`, `503` | Handshake URL-First, consulta ao cache e análise vetorial |
| `POST /reportar_url` | `ReportRequest` (`url: str`, `voto: int` no intervalo `[-1, 1]`) | JSON `{"success": true, "message": ...}` | `200`, `422`, `500`, `503` | Registro de reporte geolocalizado e atualização do consenso |
| `POST /registrar_consentimento` | `ConsentRequest` (`versao_termos: str`, `user_agent: Optional[str] = "Desconhecido"`) | JSON `{"success": true, "message": ...}` | `200`, `422`, `500`, `503` | Registro de aceite LGPD com hash de IP |

Em caso de falha na inicialização do cliente Firestore (`db is None`), todas as rotas `POST` retornam HTTP `503` imediatamente.

## Ingestão Auxiliar em Nuvem (`runtime/ingest_firestore.py`)

Além dos fluxos principais da API, o repositório inclui o módulo auxiliar [`runtime/ingest_firestore.py`](../runtime/ingest_firestore.py) para envio assíncrono de dados filtrados para a coleção `reputacao_urls_v2` no Firestore:

- **`process_term(termo, num_postings, data, start_task)`:** aplica filtro heurístico com limite `MAX_POSTINGS_LIMIT = 15000` para evitar documentos acima do limite de tamanho do Firestore (`PULADO_PESADO`) e registra métricas de processamento em `ingestion_metrics.csv`.
- **`batch_upload_index(index_data)`:** limita o envio a `MAX_TERMS_LIMIT = 19500` entradas e executa as tarefas concorrentes com `asyncio.gather`.

## Documentação Relacionada

- [Extensão Chrome (Manifest V3)](EXTENSAO_CHROME.md)
- [Persistência, Infraestrutura e Privacidade](PERSISTENCIA_INFRAESTRUTURA_E_PRIVACIDADE.md)
- [Testes, Cobertura e Benchmarks](TESTES_COBERTURA_E_BENCHMARKS.md)
- [Guia de Instalação e Execução Local](GUIA_INSTALACAO_E_EXECUCAO.md)
