# Guia de Instalação e Execução Local

Este guia descreve os passos necessários para preparar o ambiente Python, configurar as credenciais do Firebase/Firestore, inicializar os artefatos de dados locais, executar a API FastAPI e carregar a extensão no Google Chrome em ambiente local.

## Pré-requisitos

- **Python:** versão `3.10` ou superior (o [`Dockerfile`](../Dockerfile) utiliza `python:3.10-slim` e a esteira CI utiliza `3.12`).
- **Gerenciador de pacotes:** `pip` atualizado.
- **Git:** para clonagem do repositório e sincronização da Wiki.
- **Navegador:** Google Chrome (para instalação da extensão Manifest V3 sem compactação).
- **Credencial Firebase/GCP:** arquivo JSON de conta de serviço (*Service Account*) com acesso ao Google Cloud Firestore.
- **Opcional:** Docker (para execução em contêiner) e banco MaxMind `GeoLite2-City.mmdb` (para geolocalização offline de IPs públicos).

## Configuração do Ambiente Python

### Opção A: Scripts Automatizados

O repositório fornece scripts de inicialização na raiz:

- **Linux / macOS:**

```bash
chmod +x setup.bash
./setup.bash
```

O [`setup.bash`](../setup.bash) cria o ambiente virtual `venv/`, atualiza o `pip`, instala [`requirements.txt`](../requirements.txt), baixa os pacotes `stopwords` e `punkt` do NLTK e executa uma verificação final de artefatos (pulada automaticamente quando o índice bruto não está presente localmente).

- **Windows:**

```cmd
setup.bat
```

O [`setup.bat`](../setup.bat) executa as etapas de criação do `venv`, atualização do `pip`, instalação das dependências, download dos recursos do NLTK e verificação final de artefatos (pulada automaticamente quando não há índice bruto a migrar).

### Opção B: Instalação Manual

**Linux / macOS:**

```bash
python3 -m venv venv
source venv/bin/activate
python3 -m pip install --upgrade pip
pip install -r requirements.txt
python3 -m nltk.downloader stopwords punkt
```

**Windows (PowerShell):**

```powershell
py -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python -m nltk.downloader stopwords punkt
```

## Credenciais do Firebase e Artefatos de Dados

### 1. Credencial de Conta de Serviço (`runtime/secrets`)

1. No Console do Firebase ou Google Cloud Platform, gere uma chave privada JSON para uma conta de serviço com permissões no Cloud Firestore.
2. Salve o arquivo exatamente como `runtime/secrets` (sem extensão, conforme definido em `SECRETS_FILE = RUNTIME_DIR / 'secrets'` em [`runtime/core/Config.py`](../runtime/core/Config.py)).
3. Nunca versione `runtime/secrets` no Git; o caminho já está listado no [`.gitignore`](../.gitignore).

### 2. Artefatos do Motor Vetorial em `data/`

O módulo [`SearchEngine`](../runtime/core/SearchEngine.py) exige os seguintes arquivos dentro da pasta `data/` na raiz do projeto:

- `data/document_map.json`
- `data/norms.json`
- `data/idf_warm.db`
- `data/postings.bin`
- `data/GeoLite2-City.mmdb` (opcional; quando ausente, [`GeoLocator.py`](../runtime/core/GeoLocator.py) retorna `"Desconhecido"` para IPs externos e `"Local"` para endereços locais).

Para desenvolvimento local ou execução da suíte de testes sem a base completa de produção, crie os artefatos mínimos equivalentes aos usados no pipeline de CI:

**Linux / macOS:**

```bash
mkdir -p data
echo '{}' > data/document_map.json
echo '{}' > data/norms.json
echo '{}' > data/vocabulario.json
echo '{}' > data/idf.json
touch data/postings.bin
touch data/idf_warm.db
```

**Windows (PowerShell):**

```powershell
New-Item -ItemType Directory -Force -Path data | Out-Null
'{}' | Set-Content -Encoding utf8 data/document_map.json
'{}' | Set-Content -Encoding utf8 data/norms.json
'{}' | Set-Content -Encoding utf8 data/vocabulario.json
'{}' | Set-Content -Encoding utf8 data/idf.json
New-Item -ItemType File -Force -Path data/postings.bin | Out-Null
New-Item -ItemType File -Force -Path data/idf_warm.db | Out-Null
```

Se desejar apenas validar a inicialização de `SearchEngine` em ambiente sem tabelas populadas no `idf_warm.db`, note que as consultas retornarão `0.0` (capturando `sqlite3.OperationalError` internamente com log) até que `data/idf_warm.db` seja populado com a tabela `idf_table(term, weight, offset, length)` e acompanhado dos respectivos artefatos `data/postings.bin` e `data/norms.json`.

## Execução da API FastAPI

### Execução Local em Desenvolvimento

**Linux / macOS:**

```bash
source venv/bin/activate
cd runtime
python3 -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

**Windows (PowerShell):**

```powershell
.\venv\Scripts\Activate.ps1
Set-Location runtime
python -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

Para executar o servidor otimizado para testes de carga no Windows (usando `WindowsProactorEventLoopPolicy` em `127.0.0.1:8000`), execute a partir da raiz:

```powershell
python tests/start_stress_test.py
```

### Execução via Docker

Com os diretórios `data/` e o arquivo `runtime/secrets` preparados localmente:

```bash
docker build -t phishio-api .
docker run --rm -p 8000:8000 \
  -v "$(pwd)/data:/app/data" \
  -v "$(pwd)/runtime/secrets:/app/runtime/secrets:ro" \
  phishio-api
```

### Verificação Rápida da API

Após iniciar o servidor, acesse a documentação interativa Swagger UI em `http://127.0.0.1:8000/docs` ou teste o endpoint `/check_url`:

```bash
curl -X POST "http://127.0.0.1:8000/check_url" \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com", "dom": "<html><body>Teste</body></html>"}'
```

## Instalação da Extensão no Google Chrome

1. Caso queira apontar a extensão para sua API local em `http://127.0.0.1:8000`, ajuste a constante `API_ENDPOINT` em [`extension/background.js`](../extension/background.js) e [`extension/welcome.js`](../extension/welcome.js) antes de carregar a pasta (ou mantenha o endpoint configurado se estiver validando contra o servidor publicado).
2. Abra o Google Chrome e navegue até `chrome://extensions`.
3. Ative a chave **Modo do desenvolvedor** no canto superior direito.
4. Clique em **Carregar sem compactação** no canto superior esquerdo e selecione a pasta `extension/` deste repositório.
5. Na primeira instalação, a aba de boas-vindas (`welcome.html`) será aberta para registro do consentimento LGPD antes de habilitar a proteção.

## Sincronização da GitHub Wiki (`scripts/sync_wiki.py`)

A documentação técnica em [`docs/`](../docs) é a fonte única de verdade para a Wiki do repositório no GitHub, gerada e validada pelo script [`scripts/sync_wiki.py`](../scripts/sync_wiki.py).

### 1. Validação Local sem Escrita (`--dry-run`)

Antes de sincronizar com o checkout `.wiki.git`, valide a geração das páginas, a reescrita de links e as checagens de segurança:

```bash
python scripts/sync_wiki.py --dry-run
```

### 2. Sincronização Manual com a Wiki do GitHub

```bash
git clone https://github.com/snt-lucas/phishio.wiki.git ../phishio-wiki
python scripts/sync_wiki.py --wiki-dir ../phishio-wiki
cd ../phishio-wiki
git status
git diff
git add .
git commit -m "docs(wiki): sincroniza documentacao tecnica a partir de docs/"
git push origin HEAD
```

## Documentação Relacionada

- [Arquitetura e Motor Vetorial](ARQUITETURA_E_MOTOR_VETORIAL.md)
- [Extensão Chrome (Manifest V3)](EXTENSAO_CHROME.md)
- [Persistência, Infraestrutura e Privacidade](PERSISTENCIA_INFRAESTRUTURA_E_PRIVACIDADE.md)
- [Testes, Cobertura e Benchmarks](TESTES_COBERTURA_E_BENCHMARKS.md)
