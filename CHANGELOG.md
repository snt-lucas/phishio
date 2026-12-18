# Registro de Alterações (CHANGELOG)

Todas as mudanças relevantes deste repositório (versão original de Trabalho de Conclusão de Curso — PUC Minas do projeto Phishio) estão documentadas neste arquivo.

## [1.1.0] - 2026-12-17

### Alterado no Pipeline de CI/CD (`.github/workflows/pipeline.yml`)

- **Desativação segura do deploy SSH por padrão (`deploy`):** o job `deploy` passou a exigir a condição `github.ref == 'refs/heads/main' && vars.ENABLE_DEPLOY == 'true'`. Como a infraestrutura anterior (Droplet na DigitalOcean e projeto Firebase de produção) foi encerrada e os segredos de acesso (`VM_HOST`, `VM_USER`, `VM_SSH_KEY`) não estão mais configurados no repositório, o workflow falhava com `Error: missing server host`. Com essa condição, todo o código do deploy permanece preservado para referência histórica e eventual reativação futura, ficando apenas marcado como *Skipped* nas execuções cotidianas.
- **Permissão de escrita para publicação da extensão (`package-extension`):** adicionado `permissions: contents: write` no job `package-extension` para autorizar o `GITHUB_TOKEN` a atualizar a release `latest` com `phishio_extension.zip` via `softprops/action-gh-release@v1`, corrigindo o erro HTTP `403`.
- **Continuidade da suíte de testes sem Firebase ativo (`build-and-test-api`):** mantida a execução integral do `pytest` com artefatos mínimos sintéticos em `data/` e isolamento global do Google Cloud Firestore por meio da fixture `mock_firestore` (`tests/conftest.py`), permitindo validar a API mesmo sem `secrets.FIREBASE_CREDENTIALS`.

### Adicionado

- **Automação da GitHub Wiki:** criado o workflow `.github/workflows/sync-wiki.yml` e atualizado o script `scripts/sync_wiki.py` para gerar e publicar automaticamente `Home.md`, `_Sidebar.md`, `_Footer.md` e as páginas de `docs/` na GitHub Wiki.
- **Documentação Técnica e Diagramas Editáveis:** adicionados os 5 documentos técnicos em `docs/` (`ARQUITETURA_E_MOTOR_VETORIAL.md`, `EXTENSAO_CHROME.md`, `PERSISTENCIA_INFRAESTRUTURA_E_PRIVACIDADE.md`, `TESTES_COBERTURA_E_BENCHMARKS.md` e `GUIA_INSTALACAO_E_EXECUCAO.md`) e os 4 diagramas editáveis em `docs/diagramas/` (`.drawio`).
- **Padronização de Direitos Autorais e Regras Git:** aplicados cabeçalhos de direitos autorais nos 33 arquivos de código-fonte, testes, automação e infraestrutura, além da inclusão de `artigo/` no `.gitignore`.

### Removido

- Removida a pasta legada `maintenance/` (18 arquivos de coleta, preparação de banco e métricas antigas).

---

## [1.0.0] - 2026-06-06

### Base Inicial (TCC PUC Minas)

- API FastAPI assíncrona (`runtime/main.py`) com protocolo *Handshake URL-First* (`POST /check_url`), *crowdsourcing* geolocalizado (`POST /reportar_url`), registro de consentimento LGPD (`POST /registrar_consentimento`) e redirecionamento para a landing page (`GET /extension`).
- Motor vetorial TF-IDF e Similaridade do Cosseno (`SearchEngine.py` e `Linguistic.py`) com armazenamento em camadas (*Tiered Storage*: `norms.json` + LRU em RAM, SQLite `idf_warm.db` e `postings.bin`) e geolocalização offline via MaxMind GeoLite2 (`GeoLocator.py`).
- Extensão Google Chrome Manifest V3 (`extension/`) com Service Worker, Content Script para higienização do DOM, popup interativo e tela inicial de consentimento LGPD (`welcome.html`).
- Suíte de testes automatizados em `pytest` com cobertura e testes de carga em `Locust` (`tests/`), além de `Dockerfile` e scripts de configuração (`setup.bash`, `setup.bat`).

---

## Como Proceder no Futuro

### 1. Manter o Repositório em Modo Acadêmico / Arquivamento (Atual)

Enquanto não houver servidor nem projeto Firebase ativos:

- Não defina a variável `ENABLE_DEPLOY` (ou mantenha-a como `false`) em `Settings -> Secrets and variables -> Actions -> Variables`.
- A cada `push` ou `pull_request` na branch `main`:
  - `build-and-test-api` executará os testes automatizados normalmente usando `mock_firestore`.
  - `package-extension` empacotará a pasta `extension/` e atualizará a release `latest`.
  - `deploy` será ignorado (*Skipped*) sem falhar o pipeline.

### 2. Reativar a Infraestrutura em Nuvem (Nova VM + Firebase)

Caso decida subir novamente uma VM Linux (DigitalOcean ou equivalente) e um projeto Google Firebase/Firestore:

1. **Provisionar o Firebase/Firestore:** criar uma conta de serviço com acesso ao Cloud Firestore e copiar o conteúdo do JSON de credenciais.
2. **Preparar a VM de destino:**
   - Instalar Docker e habilitar o serviço (`systemctl enable --now docker`).
   - Clonar o repositório em `/var/www/phishio`.
   - Disponibilizar os artefatos do índice em `/var/www/phishio/data/` (`document_map.json`, `norms.json`, `idf_warm.db`, `postings.bin` e opcionalmente `GeoLite2-City.mmdb`), o arquivo de credenciais em `/var/www/phishio/runtime/secrets` e o script `deploy_phishio.sh` no diretório.
   - Atualizar `API_ENDPOINT` em `extension/background.js` e `extension/welcome.js` (e `TRUSTED_PROXIES` em `runtime/main.py`, se aplicável).
3. **Configurar os Secrets do GitHub (`Settings -> Secrets and variables -> Actions -> Secrets`):**
   - `FIREBASE_CREDENTIALS`: JSON da conta de serviço do Firebase.
   - `VM_HOST`: IP ou domínio SSH do servidor.
   - `VM_USER`: usuário SSH com permissão de deploy.
   - `VM_SSH_KEY`: chave privada SSH correspondente à chave pública autorizada na VM.
4. **Habilitar o deploy (`Settings -> Secrets and variables -> Actions -> Variables`):**
   - Criar a variável `ENABLE_DEPLOY` com valor `true`.
   - No próximo `push` para `main`, o job `deploy` voltará a executar automaticamente sem necessidade de alterar o código do workflow.

### 3. Habilitar e Sincronizar a GitHub Wiki pela Primeira Vez

O GitHub só cria o repositório `.wiki.git` após uma inicialização manual única na interface web:

1. No repositório no GitHub, acesse `Settings -> Features` e confirme que **Wikis** está marcado.
2. Abra a aba **Wiki**, clique em **Create the first page** e clique em **Save Page** (qualquer texto inicial serve; ele será substituído pelo sincronizador).
3. Após fazer `git push origin main` com o workflow `.github/workflows/sync-wiki.yml`, acesse a aba **Actions**, selecione **Sincronizar Documentação com GitHub Wiki** e clique em **Run workflow** (ou faça qualquer alteração futura em `docs/`). Todas as páginas (`Home.md`, `_Sidebar.md`, `_Footer.md` e subpáginas) serão publicadas automaticamente.
