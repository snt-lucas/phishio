# Extensão Chrome (Manifest V3)

O cliente do **Phishio** é uma extensão para o navegador Google Chrome construída sobre o padrão **Manifest V3**, responsável por orquestrar o protocolo *Handshake URL-First*, extrair e higienizar o DOM apenas quando necessário, exibir alertas visuais em tempo real no popup e coletar o consentimento LGPD e os votos colaborativos dos usuários.

## Estrutura de Arquivos e Manifesto

Todos os arquivos da extensão residem na pasta [`extension/`](../extension):

| Arquivo / Diretório | Papel na Extensão |
| :--- | :--- |
| [`manifest.json`](../extension/manifest.json) | Definição Manifest V3 (`version: "1.0"`), permissões, Service Worker, Content Script e popup |
| [`background.js`](../extension/background.js) | Service Worker: controle de estado por aba, comunicação HTTP com a API e atualização de ícones/badges |
| [`content.js`](../extension/content.js) | Content Script injetado em `document_idle` para iniciar o handshake e higienizar o DOM |
| [`popup.html`](../extension/popup.html), [`popup.css`](../extension/popup.css), [`popup.js`](../extension/popup.js) | Interface do popup, máquina de estados de alerta, toggle de proteção e fluxo de *crowdsourcing* |
| [`welcome.html`](../extension/welcome.html), [`welcome.css`](../extension/welcome.css), [`welcome.js`](../extension/welcome.js) | Tela de boas-vindas e coleta obrigatória do aceite LGPD |
| [`icons/`](../extension/icons), [`images/`](../extension/images), [`fonts/`](../extension/fonts) | Ícones PNG/SVG de estado do escudo (16, 32, 48 e 128 px) e fonte `Righteous` |

### Permissões Declaradas no `manifest.json`

- **`storage`:** armazena localmente em `chrome.storage.local` as flags `lgpdConsent`, `protectionActive`, `totalAvaliacoes`, o estado por aba (`status_<tabId>`) e a trava local de voto duplicado (`voted_<base64>`).
- **`activeTab` e `tabs`:** permite consultar a URL da aba ativa, recarregar a página ao reativar a proteção, retornar à página anterior (`chrome.tabs.goBack`) e abrir a aba de consentimento na instalação.
- **`management`:** utilizada exclusivamente no botão de recusa da tela LGPD ([`welcome.js`](../extension/welcome.js)) para invocar `chrome.management.uninstallSelf({ showConfirmDialog: true })`.
- **`host_permissions: ["<all_urls>"]`:** habilita a injeção do Content Script em todas as páginas HTTP/HTTPS visitadas pelo usuário.

## Service Worker (`extension/background.js`)

O script de background centraliza toda a comunicação de rede com o back-end FastAPI e o gerenciamento visual da extensão:

### Ciclo de Instalação e Consentimento Inicial

No evento `chrome.runtime.onInstalled` (gatilhos `"install"` e `"update"`), o Service Worker verifica `chrome.storage.local` para `lgpdConsent`. Caso seja `undefined`, define `lgpdConsent: false` e `protectionActive: false` e abre [`welcome.html`](../extension/welcome.html) em uma nova aba.

### Roteamento de Mensagens e Limpeza de Estado

O listener `chrome.runtime.onMessage` trata três ações distintas:

1. **`analisarPagina`:** verifica se `lgpdConsent` é verdadeiro e se `protectionActive !== false`. Caso negativo, chama `limparBadge(sender.tab.id)` e responde `{ needsContent: false, protectionActive: false }`. Caso positivo, executa `verificarRapida(request.url, sender.tab.id, sendResponse)`.
2. **`enviarDadosCompletos`:** encaminha o payload `{ url, content, dom }` para `processarAnaliseCompleta(request.dados, sender.tab.id)`.
3. **`reportUrl`:** envia o voto para `/reportar_url` via `enviarReporteParaAPI(request.url, request.vote)` e, em caso de sucesso HTTP, incrementa `totalAvaliacoes` em `chrome.storage.local`.

Quando uma aba é fechada, o listener `chrome.tabs.onRemoved` remove a chave `status_${tabId}` do armazenamento local.

### Fluxo Handshake e Timeout de Análise Completa

- **`verificarRapida`:** marca a aba como em análise (`setAnalizandoStatus`), envia `POST /check_url` contendo apenas `{ url }`. Se o servidor retornar `status === "needs_content"` ou `"unknown"` (ou se ocorrer erro na requisição), responde `{ needsContent: true, protectionActive: true }` ao Content Script. Para qualquer outro veredito (`safe`, `suspicious`, `phishing`), grava `status_${tabId}` e atualiza ícone e badge.
- **`processarAnaliseCompleta`:** envia `POST /check_url` com o objeto completo `{ url, content, dom }`, utilizando `AbortController` com timeout máximo de **15.000 ms** (15 segundos). Ao receber resposta `ok`, grava `status_${tabId}` e atualiza a interface.

### Estados Visuais de Ícone e Badge

A função `atualizarInterface(status, tabId)` e os auxiliares `setAnalizandoStatus` e `limparBadge` controlam os indicadores na barra do navegador:

| Estado | Texto do Badge | Cor do Badge | Conjunto de Ícones |
| :--- | :--- | :--- | :--- |
| Em análise (`setAnalizandoStatus`) | `...` | `#808080` | `icons/shield-inactive-*.png` |
| Seguro (`safe` / `secure`) | `""` (vazio) | `#757575` | `icons/shield-safe-*.png` |
| Suspeito (`suspect` / `suspicious`) | `!` | `#F7E96D` | `icons/shield-warning-*.png` |
| Perigoso (`phishing`) | `X` | `#F04646` | `icons/shield-danger-*.png` |
| Proteção desativada / sem LGPD (`limparBadge`) | `""` (vazio) | N/A | `icons/shield-inactive-48.png` |

## Content Script e Higienização do DOM (`extension/content.js`)

O script [`content.js`](../extension/content.js) é executado automaticamente após o carregamento da página (`run_at: "document_idle"`):

1. **Guardas de entrada (`iniciarAnalise`):** interrompe a execução se `window.location.href` não iniciar com `"http"` (ignorando `chrome://`, `about:`, `file://`) ou se `document.body` não existir.
2. **Handshake com timeout:** chama `sendMessageComTimeout({ action: "analisarPagina", url }, 10000)` aguardando até **10.000 ms** (10 segundos) pela resposta do Service Worker.
3. **Higienização sob demanda (`coletarEEnviarConteudo`):** executada somente quando `resposta.needsContent` é verdadeiro:
   - Clona a árvore DOM a partir de `document.documentElement.cloneNode(true)`.
   - Remove elementos multimídia e executáveis do clone: `script`, `style`, `svg`, `img`, `video`, `audio`, `canvas` e `iframe`.
   - Extrai `textoConteudo = document.body.innerText || ""` e `textoDom = cloneDoc.outerHTML || ""`.
   - Envia `{ action: "enviarDadosCompletos", dados: { url, content: textoConteudo, dom: textoDom } }` ao Service Worker.

## Interface Popup e Fluxo de Crowdsourcing (`extension/popup.html` e `extension/popup.js`)

O popup ([`popup.html`](../extension/popup.html) + [`popup.js`](../extension/popup.js)) reflete o estado da proteção e permite que o usuário envie feedback comunitário:

### Máquina de Estados da Interface

Ao abrir o popup (`DOMContentLoaded`), `updateDisplayState()` consulta `lgpdConsent`, `protectionActive` e `status_<tabId>`:

1. **LGPD não aceita (`lgpdConsent !== true`):** desabilita o interruptor `protection-toggle`, exibe a tela inativa (`showOffScreen`) e altera o rótulo para `"Aceite os Termos (LGPD) para usar"`.
2. **Proteção desligada (`protectionActive === false` ou `undefined`):** exibe `showOffScreen()` com o contador local de sites avaliados (`totalAvaliacoes`).
3. **Site Seguro (`showSecureScreen`):** exibe escudo verde e botão `"Reportar site suspeito"`, que leva à tela de feedback.
4. **Site Suspeito (`showSuspeitoScreen`):** exibe escudo amarelo de cautela com dois botões diretos de votação: `"Reportar site seguro"` (`voto: -1`) e `"Reportar site suspeito"` (`voto: 1`).
5. **Phishing Detectado (`showPerigoScreen`):** exibe escudo vermelho com alerta categórico e três ações:
   - **`Voltar` (`danger-back-btn`):** chama `chrome.tabs.goBack(tabs[0].id)` com fallback para `https://www.google.com` caso não haja histórico anterior.
   - **`Ignorar (não recomendado)` (`danger-ignore-btn`):** fecha o popup.
   - **`Reportar como classificação incorreta` (`false-positive-link`):** abre a tela de feedback para contestação.

### Fluxo de Feedback e Controle de Voto Duplicado

A função `realizarReporte(voto, botaoClicado)` gerencia o envio de votos colaborativos:

1. Gera uma chave local `voted_${btoa(urlAtual)}` e verifica em `chrome.storage.local` se o navegador já reportou aquela URL. Caso positivo, bloqueia o botão e informa que o voto já foi computado.
2. Envia `{ action: "reportUrl", url: urlAtual, vote: voto }` ao Service Worker.
3. Em resposta `success: true`, marca `voted_${btoa(urlAtual)} = true` e exibe `showSuccessMessage()`, oferecendo o botão `"Sair deste site"` (para votos de ameaça/suspeito) ou `"Concluir"` (para votos de segurança).
4. Em caso de falha na requisição, restaura o botão e injeta uma mensagem de erro inline no popup.

### Alternância da Proteção (`protection-toggle`)

Quando o usuário altera a chave `protection-toggle`:
- **Desativação:** grava `protectionActive: false`, limpa o badge e define os ícones inativos na aba ativa.
- **Reativação:** grava `protectionActive: true` e recarrega a aba ativa (`chrome.tabs.reload(tabId)`) para disparar uma nova análise completa.

## Tela de Consentimento LGPD (`extension/welcome.html` e `extension/welcome.js`)

A página de boas-vindas explica ao usuário que o Phishio analisa endereços e conteúdo de páginas para detecção de golpes e registra o IP apenas quando há denúncia/reporte por questões de análise de segurança:

- **Botão de aceite (`btn-agree`):** envia `POST /registrar_consentimento` com `{ versao_termos: "v1.0", user_agent: navigator.userAgent }`. Se a API responder com sucesso, grava `lgpdConsent: true` e `protectionActive: true` em `chrome.storage.local`, exibe mensagem de confirmação e fecha a aba automaticamente após 1 segundo. Em falha de comunicação com a API, exibe alerta e reabilita o botão.
- **Botão de recusa (`btn-decline`):** aciona `chrome.management.uninstallSelf({ showConfirmDialog: true })`, solicitando ao usuário a remoção da extensão.

## Configuração do Endpoint da API

A constante `API_ENDPOINT` está definida diretamente no topo de [`extension/background.js`](../extension/background.js) e dentro do listener `DOMContentLoaded` de [`extension/welcome.js`](../extension/welcome.js).

Para executar a extensão apontando para uma instância local da API FastAPI durante o desenvolvimento, altere `API_ENDPOINT` em ambos os arquivos para:

```javascript
const API_ENDPOINT = "http://127.0.0.1:8000";
```

Após a alteração, recarregue a extensão na página `chrome://extensions` do Google Chrome.

## Documentação Relacionada

- [Arquitetura e Motor Vetorial](ARQUITETURA_E_MOTOR_VETORIAL.md)
- [Persistência, Infraestrutura e Privacidade](PERSISTENCIA_INFRAESTRUTURA_E_PRIVACIDADE.md)
- [Guia de Instalação e Execução Local](GUIA_INSTALACAO_E_EXECUCAO.md)
