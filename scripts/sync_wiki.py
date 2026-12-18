# Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
# e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
# Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.

"""Sincroniza os documentos de docs/ para o formato da GitHub Wiki.

Converte links relativos ao repositório principal em URLs absolutas do GitHub,
mapeia referências cruzadas entre arquivos de documentação para slugs da Wiki e
gera os arquivos estruturais Home.md, _Sidebar.md e _Footer.md com validação
fail-closed e suporte ao modo --dry-run.
"""

import argparse
from dataclasses import dataclass
from pathlib import Path
import posixpath
import re
import subprocess
import sys
from typing import Optional

REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
GITHUB_REMOTE_RE = re.compile(
    r"(?:https?://github\.com/|git@github\.com:)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)
MARKDOWN_LINK_RE = re.compile(r"(!?\[[^\]]*\]\()([^)\s]+)((?:\s+\"[^\"]*\")?\))")
FENCE_RE = re.compile(r"^\s*(```|~~~)")

EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001F77F"
    "\U0001F780-\U0001F7FF"
    "\U0001F800-\U0001F8FF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA00-\U0001FA6F"
    "\U0001FA70-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0000FE0F"
    "]"
)

LOCAL_PATH_RE = re.compile(r"(?:[A-Za-z]:\\|/Users/|/home/)")
FIREBASE_SECRET_RE = re.compile(
    r"(?:-----BEGIN PRIVATE KEY-----|\"private_key\"|gserviceaccount\.com|firebase-adminsdk)",
    re.IGNORECASE,
)
IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
ALLOWED_LOCAL_IPS = frozenset({"127.0.0.1", "0.0.0.0"})
INTERNAL_SALT_OR_EMAIL_RE = re.compile(
    r"(?:phishio_salt_[a-z0-9_]+|@gmail\.com\b)", re.IGNORECASE
)

PROJECT_SITE_URL = "https://pedroluckeroth.github.io/Site-Phishio-TCC-Extension/"


@dataclass(frozen=True)
class WikiPageSpec:
    """Metadados de mapeamento entre um arquivo de docs/ e uma página da Wiki."""

    source_name: str
    slug: str
    title: str
    summary: str
    section: str


DEFAULT_PAGE_SPECS: tuple[WikiPageSpec, ...] = (
    WikiPageSpec(
        source_name="ARQUITETURA_E_MOTOR_VETORIAL.md",
        slug="Arquitetura-e-Motor-Vetorial",
        title="Arquitetura e Motor Vetorial",
        summary=(
            "Fluxo Handshake URL-First, pré-processamento linguístico (NLTK), "
            "TF-IDF com similaridade do cosseno, Tiered Storage e endpoints FastAPI."
        ),
        section="Arquitetura e Motor de Detecção",
    ),
    WikiPageSpec(
        source_name="EXTENSAO_CHROME.md",
        slug="Extensao-Chrome-Manifest-V3",
        title="Extensão Chrome (Manifest V3)",
        summary=(
            "Manifest V3, Service Worker, higienização do DOM sob demanda, "
            "máquina de estados do popup, crowdsourcing e tela de consentimento LGPD."
        ),
        section="Extensão Chrome",
    ),
    WikiPageSpec(
        source_name="PERSISTENCIA_INFRAESTRUTURA_E_PRIVACIDADE.md",
        slug="Persistencia-Infraestrutura-e-Privacidade",
        title="Persistência, Infraestrutura e Privacidade",
        summary=(
            "Integração com Google Firestore, consenso comunitário, geolocalização "
            "offline (GeoLite2), anonimização LGPD, proteção contra IP Spoofing e CI/CD."
        ),
        section="Persistência, Infraestrutura e Privacidade",
    ),
    WikiPageSpec(
        source_name="TESTES_COBERTURA_E_BENCHMARKS.md",
        slug="Testes-Cobertura-e-Benchmarks",
        title="Testes, Cobertura e Benchmarks",
        summary=(
            "Suíte pytest com mock global do Firestore, cenários de segurança e "
            "borda, relatórios de cobertura e testes de carga com Locust."
        ),
        section="Qualidade e Testes",
    ),
    WikiPageSpec(
        source_name="GUIA_INSTALACAO_E_EXECUCAO.md",
        slug="Guia-de-Instalacao-e-Execucao-Local",
        title="Guia de Instalação e Execução Local",
        summary=(
            "Pré-requisitos, configuração de credenciais e artefatos em data/, "
            "execução da API FastAPI/Docker, instalação no Chrome e sincronização da Wiki."
        ),
        section="Instalação e Operação",
    ),
)


def validate_repo_slug(repo: str) -> str:
    """Valida e normaliza o identificador 'owner/repo' do repositório GitHub.

    Args:
        repo: Nome completo do repositório no formato ``usuario/repositorio``.

    Returns:
        Identificador normalizado sem espaços nas extremidades.

    Raises:
        ValueError: Se o identificador não obedecer ao padrão ``owner/repo``.
    """
    cleaned = repo.strip()
    if not REPO_SLUG_RE.match(cleaned):
        raise ValueError(
            f"Identificador de repositório inválido: '{repo}'. "
            "Esperado formato 'usuario/repositorio'."
        )
    return cleaned


def detect_github_repo(repo_root: Optional[Path] = None) -> str:
    """Detecta o identificador 'owner/repo' a partir do remote Git 'origin'.

    Args:
        repo_root: Diretório raiz do repositório Git (padrão: diretório atual).

    Returns:
        Identificador ``owner/repo`` extraído da URL do remote ``origin``.

    Raises:
        RuntimeError: Se o comando ``git remote get-url origin`` falhar.
        ValueError: Se a URL do remote não corresponder a um repositório GitHub.
    """
    result = subprocess.run(
        ["git", "remote", "get-url", "origin"],
        cwd=str(repo_root) if repo_root else None,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        stderr = result.stderr.strip() or "erro desconhecido ao consultar remote origin"
        raise RuntimeError(f"Não foi possível detectar o remote Git 'origin': {stderr}")

    remote_url = result.stdout.strip()
    match = GITHUB_REMOTE_RE.match(remote_url)
    if not match:
        raise ValueError(
            f"URL de remote 'origin' não reconhecida como GitHub: '{remote_url}'. "
            "Informe explicitamente com --repo usuario/repositorio."
        )
    return validate_repo_slug(match.group(1))


def _extract_markdown_title(path: Path) -> str:
    """Extrai o primeiro título H1 de um arquivo Markdown ou deriva do nome."""
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return path.stem.replace("_", " ").replace("-", " ").title()


def _derive_slug_from_stem(stem: str) -> str:
    """Gera um slug compatível com URLs da GitHub Wiki a partir do nome do arquivo."""
    parts = [part for part in re.split(r"[^A-Za-z0-9]+", stem) if part]
    if not parts:
        return "Documentacao"
    return "-".join(part.capitalize() if part.isupper() else part for part in parts)


def discover_wiki_pages(
    docs_dir: Path,
    page_specs: tuple[WikiPageSpec, ...] = DEFAULT_PAGE_SPECS,
) -> list[WikiPageSpec]:
    """Descobre e ordena as páginas da Wiki a partir dos arquivos em docs/.

    Args:
        docs_dir: Diretório contendo os documentos Markdown de origem.
        page_specs: Especificações curadas para ordenação e metadados de páginas.

    Returns:
        Lista ordenada de metadados das páginas encontradas para publicação.

    Raises:
        FileNotFoundError: Se ``docs_dir`` não existir ou não for um diretório.
        ValueError: Se nenhum arquivo ``*.md`` for encontrado em ``docs_dir``.
    """
    if not docs_dir.is_dir():
        raise FileNotFoundError(f"Diretório de documentação não encontrado: {docs_dir}")

    pages: list[WikiPageSpec] = []
    known_names: set[str] = set()

    for spec in page_specs:
        candidate = docs_dir / spec.source_name
        if candidate.is_file():
            pages.append(spec)
            known_names.add(spec.source_name)

    for extra_path in sorted(docs_dir.glob("*.md"), key=lambda item: item.name.lower()):
        if extra_path.name in known_names:
            continue
        pages.append(
            WikiPageSpec(
                source_name=extra_path.name,
                slug=_derive_slug_from_stem(extra_path.stem),
                title=_extract_markdown_title(extra_path),
                summary="Documentação técnica complementar do repositório.",
                section="Documentação Adicional",
            )
        )

    if not pages:
        raise ValueError(f"Nenhum arquivo Markdown encontrado em {docs_dir}.")

    return pages


def _rewrite_link_target(
    target: str,
    repo: str,
    branch: str,
    doc_slug_map: dict[str, str],
) -> str:
    """Converte um destino de link Markdown relativo para o contexto da Wiki."""
    if target.startswith(("http://", "https://", "mailto:", "#")):
        return target

    path_part, sep, fragment = target.partition("#")
    anchor = f"#{fragment}" if sep else ""
    if not path_part:
        return target

    is_dir = path_part.endswith("/")
    normalized = posixpath.normpath(f"docs/{path_part}")
    if normalized == ".." or normalized.startswith("../"):
        return target

    if normalized.startswith("docs/"):
        doc_rel = normalized[len("docs/") :]
        if doc_rel in doc_slug_map:
            return f"{doc_slug_map[doc_rel]}{anchor}"

    if normalized == ".":
        return f"https://github.com/{repo}/tree/{branch}{anchor}"

    kind = "tree" if is_dir else "blob"
    return f"https://github.com/{repo}/{kind}/{branch}/{normalized}{anchor}"


def rewrite_markdown_links(
    markdown_text: str,
    repo: str,
    branch: str,
    doc_slug_map: dict[str, str],
) -> str:
    """Reescreve links relativos fora de blocos de código cercados.

    Args:
        markdown_text: Conteúdo Markdown original lido de ``docs/``.
        repo: Identificador ``owner/repo`` do repositório no GitHub.
        branch: Branch principal usada na composição das URLs absolutas.
        doc_slug_map: Mapa de nome de arquivo em ``docs/`` para slug na Wiki.

    Returns:
        Texto Markdown com links relativos convertidos para o contexto da Wiki.
    """
    output_lines: list[str] = []
    in_fence = False
    fence_marker = ""

    for line in markdown_text.splitlines():
        fence_match = FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ""
            output_lines.append(line)
            continue

        if in_fence:
            output_lines.append(line)
            continue

        rewritten_line = MARKDOWN_LINK_RE.sub(
            lambda m: (
                f"{m.group(1)}"
                f"{_rewrite_link_target(m.group(2), repo, branch, doc_slug_map)}"
                f"{m.group(3)}"
            ),
            line,
        )
        output_lines.append(rewritten_line)

    trailing_newline = "\n" if markdown_text.endswith("\n") else ""
    return "\n".join(output_lines) + trailing_newline


def _assert_no_emojis(content: str, label: str) -> None:
    """Bloqueia sincronização caso haja emojis ou símbolos gráficos proibidos."""
    match = EMOJI_RE.search(content)
    if match:
        raise ValueError(
            f"Emoji ou símbolo gráfico detectado em '{label}': {repr(match.group(0))}"
        )


def _assert_no_sensitive_data(content: str, label: str) -> None:
    """Bloqueia caminhos locais, credenciais, IPs não permitidos, salts ou e-mails."""
    path_match = LOCAL_PATH_RE.search(content)
    if path_match:
        raise ValueError(
            f"Caminho local de máquina detectado em '{label}': {path_match.group(0)}"
        )

    secret_match = FIREBASE_SECRET_RE.search(content)
    if secret_match:
        raise ValueError(
            f"Possível credencial ou chave privada detectada em '{label}': "
            f"{secret_match.group(0)}"
        )

    for ip_match in IPV4_RE.findall(content):
        if ip_match not in ALLOWED_LOCAL_IPS:
            raise ValueError(
                f"Endereço IPv4 não autorizado detectado em '{label}': {ip_match}"
            )

    sensitive_match = INTERNAL_SALT_OR_EMAIL_RE.search(content)
    if sensitive_match:
        raise ValueError(
            f"Dado sensível ou e-mail pessoal detectado em '{label}': "
            f"{sensitive_match.group(0)}"
        )


def _assert_valid_internal_wiki_links(generated_files: dict[str, str]) -> None:
    """Verifica se todos os links internos da Wiki apontam para slugs gerados."""
    valid_slugs = {
        filename[:-3]
        for filename in generated_files
        if filename.endswith(".md") and not filename.startswith("_")
    }

    for filename, content in generated_files.items():
        in_fence = False
        fence_marker = ""
        for line in content.splitlines():
            fence_match = FENCE_RE.match(line)
            if fence_match:
                marker = fence_match.group(1)
                if not in_fence:
                    in_fence = True
                    fence_marker = marker
                elif marker == fence_marker:
                    in_fence = False
                    fence_marker = ""
                continue

            if in_fence:
                continue

            for match in MARKDOWN_LINK_RE.finditer(line):
                target = match.group(2)
                if target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                slug_part = target.partition("#")[0]
                if slug_part not in valid_slugs:
                    raise ValueError(
                        f"Link interno inválido em '{filename}': '{target}' "
                        f"(slug '{slug_part}' não existe nas páginas geradas)."
                    )


def validate_generated_pages(generated_files: dict[str, str]) -> None:
    """Executa todas as validações fail-closed sobre as páginas geradas.

    Args:
        generated_files: Mapa ``nome_arquivo -> conteudo_markdown`` a validar.

    Raises:
        ValueError: Se alguma regra de conformidade, segurança ou integridade falhar.
    """
    for filename, content in generated_files.items():
        _assert_no_emojis(content, filename)
        _assert_no_sensitive_data(content, filename)
    _assert_valid_internal_wiki_links(generated_files)


def _group_pages_by_section(
    pages: list[WikiPageSpec],
) -> list[tuple[str, list[WikiPageSpec]]]:
    """Agrupa páginas preservando a ordem de aparição das seções."""
    grouped: dict[str, list[WikiPageSpec]] = {}
    for page in pages:
        grouped.setdefault(page.section, []).append(page)
    return list(grouped.items())


def build_home_page(pages: list[WikiPageSpec], repo: str, branch: str) -> str:
    """Constrói o conteúdo de Home.md da GitHub Wiki.

    Args:
        pages: Lista ordenada de páginas que compõem o índice.
        repo: Identificador ``owner/repo`` do repositório principal.
        branch: Branch usada nos links de referência do repositório.

    Returns:
        Conteúdo Markdown completo para a página ``Home.md``.
    """
    repo_base = f"https://github.com/{repo}"
    lines = [
        "# Phishio — Wiki Técnica (TCC PUC Minas)",
        "",
        (
            "Documentação técnica oficial do **Phishio**, sistema híbrido colaborativo "
            "para detecção de *phishing* em tempo real desenvolvido como Trabalho de "
            "Conclusão de Curso (TCC) na **Pontifícia Universidade Católica de Minas "
            "Gerais (PUC Minas)**."
        ),
        "",
        "## Visão Geral e Arquitetura Resumida",
        "",
        (
            "O projeto combina técnicas de **Recuperação de Informação** (Modelo Vetorial "
            "TF-IDF e Similaridade do Cosseno) com **Crowdsourcing** para validação "
            "comunitária de URLs suspeitas:"
        ),
        "",
        (
            "- **Back-end FastAPI:** API assíncrona com protocolo *Handshake URL-First* "
            "(`/check_url`), motor vetorial em armazenamento em camadas (*Tiered Storage*: "
            "RAM, SQLite e arquivo binário), geolocalização offline via MaxMind GeoLite2 "
            "e persistência em nuvem no **Google Cloud Firestore**."
        ),
        (
            "- **Extensão Google Chrome (Manifest V3):** cliente que monitora a navegação "
            "após aceite dos termos LGPD, extrai e higieniza o DOM apenas sob demanda "
            "(`needs_content`), exibe alertas por severidade e coleta reportes colaborativos."
        ),
        "",
        "> **Fonte Única de Verdade:** estas páginas são geradas e sincronizadas "
        f"automaticamente a partir da pasta [`docs/`]({repo_base}/tree/{branch}/docs) "
        "do repositório principal.",
        "",
        "## Mapa de Navegação",
        "",
    ]

    for section, section_pages in _group_pages_by_section(pages):
        lines.append(f"### {section}")
        lines.append("")
        lines.append("| Página | Conteúdo |")
        lines.append("| :--- | :--- |")
        for page in section_pages:
            lines.append(f"| **[{page.title}]({page.slug})** | {page.summary} |")
        lines.append("")

    lines.extend(
        [
            "## Autoria Acadêmica",
            "",
            "- **Autores:** Pedro Henrique Gomes Lückeroth e Lucas dos Santos Lima",
            "- **Orientador:** Prof. Sinaide Nunes Bezerra",
            "- **Instituição:** Pontifícia Universidade Católica de Minas Gerais (PUC Minas)",
            "",
            "## Referências do Repositório",
            "",
            f"- [README principal]({repo_base}/blob/{branch}/README.md)",
            f"- [Registro de Alterações (CHANGELOG)]({repo_base}/blob/{branch}/CHANGELOG.md)",
            f"- [Documentação de origem (docs/)]({repo_base}/tree/{branch}/docs)",
            f"- [Site do Projeto]({PROJECT_SITE_URL})",
            f"- [Releases publicadas]({repo_base}/releases)",
            f"- [Licença e Propriedade Intelectual]({repo_base}/blob/{branch}/LICENSE)",
            "",
        ]
    )
    return "\n".join(lines)


def build_sidebar_page(pages: list[WikiPageSpec], repo: str, branch: str) -> str:
    """Constrói o menu lateral fixo (_Sidebar.md) da GitHub Wiki.

    Args:
        pages: Lista ordenada de páginas exibidas na navegação lateral.
        repo: Identificador ``owner/repo`` do repositório principal.
        branch: Branch usada nos links para arquivos do repositório.

    Returns:
        Conteúdo Markdown completo para ``_Sidebar.md``.
    """
    repo_base = f"https://github.com/{repo}"
    lines = [
        "### Phishio (TCC PUC Minas)",
        "",
        "- [Início (Home)](Home)",
        "",
    ]

    for section, section_pages in _group_pages_by_section(pages):
        lines.append(f"#### {section}")
        for page in section_pages:
            lines.append(f"- [{page.title}]({page.slug})")
        lines.append("")

    lines.extend(
        [
            "#### Repositório",
            f"- [Código-fonte]({repo_base})",
            f"- [README]({repo_base}/blob/{branch}/README.md)",
            f"- [CHANGELOG]({repo_base}/blob/{branch}/CHANGELOG.md)",
            f"- [Site do Projeto]({PROJECT_SITE_URL})",
            f"- [Releases]({repo_base}/releases)",
            f"- [Licença]({repo_base}/blob/{branch}/LICENSE)",
            "",
        ]
    )
    return "\n".join(lines)


def build_footer_page(repo: str, branch: str) -> str:
    """Constrói o rodapé padrão (_Footer.md) da GitHub Wiki.

    Args:
        repo: Identificador ``owner/repo`` do repositório principal.
        branch: Branch usada nos links para ``LICENSE`` e ``docs/``.

    Returns:
        Conteúdo Markdown completo para ``_Footer.md``.
    """
    license_url = f"https://github.com/{repo}/blob/{branch}/LICENSE"
    docs_url = f"https://github.com/{repo}/tree/{branch}/docs"
    return (
        "Phishio (TCC PUC Minas) — Autoria de Pedro Henrique Gomes Lückeroth e Lucas "
        "dos Santos Lima, sob orientação do Prof. Sinaide Nunes Bezerra. "
        "Todos os direitos reservados; leitura e modificação permitidas apenas para fins "
        f"acadêmicos ([LICENSE]({license_url})). "
        f"Sincronizado automaticamente a partir de [`docs/`]({docs_url}).\n"
    )


def generate_wiki_pages(
    docs_dir: Path,
    repo: str,
    branch: str = "main",
    page_specs: tuple[WikiPageSpec, ...] = DEFAULT_PAGE_SPECS,
) -> dict[str, str]:
    """Gera e valida em memória todas as páginas da Wiki sem gravar em disco.

    Args:
        docs_dir: Diretório de origem contendo os documentos Markdown.
        repo: Identificador ``owner/repo`` do repositório GitHub.
        branch: Branch principal usada nos links absolutos.
        page_specs: Especificações curadas para ordenação e metadados das páginas.

    Returns:
        Dicionário ``nome_arquivo -> conteudo_markdown`` validado.

    Raises:
        FileNotFoundError: Se ``docs_dir`` não existir.
        ValueError: Se alguma validação fail-closed detectar erro ou vazamento.
    """
    validated_repo = validate_repo_slug(repo)
    pages = discover_wiki_pages(docs_dir, page_specs=page_specs)
    doc_slug_map = {page.source_name: page.slug for page in pages}

    generated_files: dict[str, str] = {
        "Home.md": build_home_page(pages, validated_repo, branch),
        "_Sidebar.md": build_sidebar_page(pages, validated_repo, branch),
        "_Footer.md": build_footer_page(validated_repo, branch),
    }

    for page in pages:
        raw_content = (docs_dir / page.source_name).read_text(encoding="utf-8")
        rewritten = rewrite_markdown_links(
            raw_content, validated_repo, branch, doc_slug_map
        )
        if not rewritten.endswith("\n"):
            rewritten += "\n"
        generated_files[f"{page.slug}.md"] = rewritten

    validate_generated_pages(generated_files)
    return generated_files


def sync_wiki_directory(
    docs_dir: Path,
    wiki_dir: Optional[Path],
    repo: str,
    branch: str = "main",
    clean_stale: bool = True,
    dry_run: bool = False,
    page_specs: tuple[WikiPageSpec, ...] = DEFAULT_PAGE_SPECS,
) -> list[Path]:
    """Gera, valida e grava os arquivos da Wiki em wiki_dir (ou simula em dry_run).

    Executa validação integral (fail-closed) antes de criar o diretório de destino
    ou gravar qualquer arquivo em disco.

    Args:
        docs_dir: Diretório de origem contendo os documentos Markdown.
        wiki_dir: Diretório local do checkout da Wiki de destino.
        repo: Identificador ``owner/repo`` do repositório GitHub.
        branch: Branch principal usada nos links absolutos.
        clean_stale: Se verdadeiro, remove páginas ``*.md`` obsoletas de ``wiki_dir``.
        dry_run: Se verdadeiro, valida todas as páginas sem gravar arquivos em disco.
        page_specs: Especificações curadas injetáveis para ordenação das páginas.

    Returns:
        Lista ordenada dos caminhos gravados (ou virtuais em modo ``dry_run``).

    Raises:
        ValueError: Se ``wiki_dir`` for omitido fora do modo ``dry_run`` ou se
            alguma validação de conteúdo falhar.
    """
    generated_files = generate_wiki_pages(
        docs_dir=docs_dir,
        repo=repo,
        branch=branch,
        page_specs=page_specs,
    )

    if dry_run:
        base = wiki_dir if wiki_dir is not None else Path(".")
        return sorted((base / name for name in generated_files), key=lambda p: p.name.lower())

    if wiki_dir is None:
        raise ValueError("O argumento --wiki-dir é obrigatório quando --dry-run não está ativo.")

    wiki_dir.mkdir(parents=True, exist_ok=True)
    written_paths: list[Path] = []
    for filename, content in generated_files.items():
        target_path = wiki_dir / filename
        target_path.write_text(content, encoding="utf-8", newline="\n")
        written_paths.append(target_path)

    if clean_stale:
        expected_names = set(generated_files.keys())
        for existing in wiki_dir.glob("*.md"):
            if existing.name not in expected_names:
                existing.unlink()

    return sorted(written_paths, key=lambda path: path.name.lower())


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    """Interpreta os argumentos da linha de comando.

    Args:
        argv: Lista opcional de argumentos (padrão ``sys.argv[1:]``).

    Returns:
        Namespace com as opções configuradas para a execução.
    """
    parser = argparse.ArgumentParser(
        description="Sincroniza docs/ do Phishio (TCC PUC Minas) para a GitHub Wiki."
    )
    parser.add_argument(
        "--docs-dir",
        type=Path,
        default=Path("docs"),
        help="Diretório de origem contendo os arquivos Markdown (padrão: docs).",
    )
    parser.add_argument(
        "--wiki-dir",
        type=Path,
        default=None,
        help="Diretório local do checkout .wiki.git de destino (obrigatório sem --dry-run).",
    )
    parser.add_argument(
        "--repo",
        default=None,
        help="Repositório GitHub 'usuario/repositorio' (padrão: detecta do remote origin).",
    )
    parser.add_argument(
        "--branch",
        default="main",
        help="Branch principal usada nos links absolutos (padrão: main).",
    )
    parser.add_argument(
        "--no-clean",
        action="store_true",
        help="Não remover páginas .md antigas no diretório da Wiki que não existam mais em docs/.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Valida geração, links internos e segurança em memória sem gravar arquivos.",
    )
    args = parser.parse_args(argv)
    if not args.dry_run and args.wiki_dir is None:
        parser.error("informe --wiki-dir ou utilize --dry-run para validação local.")
    return args


def main(argv: Optional[list[str]] = None) -> int:
    """Ponto de entrada CLI do gerador de Wiki.

    Args:
        argv: Lista opcional de argumentos passados ao parser CLI.

    Returns:
        Código de saída ``0`` em sucesso ou ``1`` em erro de validação/execução.
    """
    args = parse_args(argv)
    try:
        repo = validate_repo_slug(args.repo) if args.repo else detect_github_repo()
        targets = sync_wiki_directory(
            docs_dir=args.docs_dir,
            wiki_dir=args.wiki_dir,
            repo=repo,
            branch=args.branch,
            clean_stale=not args.no_clean,
            dry_run=args.dry_run,
        )
    except Exception as exc:
        print(f"[ERRO] Falha ao sincronizar Wiki: {exc}", file=sys.stderr)
        return 1

    if args.dry_run:
        print(
            f"[DRY-RUN OK] {len(targets)} páginas validadas com sucesso "
            f"(repo: {repo}, branch: {args.branch}):"
        )
    else:
        print(
            f"[OK] {len(targets)} arquivos sincronizados para a Wiki em {args.wiki_dir} "
            f"(repo: {repo}, branch: {args.branch}):"
        )

    for path in targets:
        print(f" - {path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
