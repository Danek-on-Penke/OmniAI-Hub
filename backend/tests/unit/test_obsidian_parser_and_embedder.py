"""Unit tests for Obsidian Markdown parser, LocalDeterministicEmbedder, and inline @mentions."""

from __future__ import annotations

import math

from app.memory.context_builder import extract_inline_mentions
from app.memory.embeddings import EMBEDDING_DIM, LocalDeterministicEmbedder
from app.memory.obsidian_parser import extract_graph_links, parse_obsidian_markdown


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_obsidian_parser_extracts_frontmatter_tags_wikilinks_and_heading_chunks() -> None:
    raw = """---
title: Архитектура маршрутизации
tags:
  - architecture
  - routing
type: architecture_ref
created: 2026-11-25
---

# Архитектура маршрутизации

Вводный абзац про [[Proxy Isolation|прокси]] и #безопасность.

```python
# Этот комментарий не является заголовком H1
#not_a_tag
def route():
    return "[[not_a_wikilink]]"
```

## Гибридный поиск

Использует [[Obsidian RAG#RRF]] и таблицы:

| Компонент | Роль |
| :--- | :--- |
| FTS5 | BM25 лексический поиск |
| sqlite-vec | Векторный поиск |

### Детали чанкинга

Финальное примечание #rag-engine.
"""
    parsed = parse_obsidian_markdown(rel_path="notes/routing.md", raw_text=raw)
    assert parsed.title == "Архитектура маршрутизации"
    assert parsed.frontmatter["type"] == "architecture_ref"
    assert parsed.frontmatter["created"] == "2026-11-25"
    assert set(parsed.tags) == {"architecture", "routing", "безопасность", "rag-engine"}
    assert "not_a_tag" not in parsed.tags
    assert parsed.outgoing_links == ["Proxy Isolation", "Obsidian RAG#RRF"]
    assert "[[not_a_wikilink]]" not in str(parsed.outgoing_links)
    assert len(parsed.chunks) == 3
    assert parsed.chunks[0].heading_path == "Архитектура маршрутизации"
    assert parsed.chunks[1].heading_path == "Архитектура маршрутизации > Гибридный поиск"
    assert "| FTS5 | BM25 лексический поиск |" in parsed.chunks[1].content
    assert parsed.chunks[2].heading_path == "Архитектура маршрутизации > Гибридный поиск > Детали чанкинга"


def test_obsidian_parser_splits_oversized_section_with_overlap_and_prefix() -> None:
    para = "Асинхронный шлюз маршрутизирует запросы между локальными и облачными провайдерами. " * 12
    raw = "# Большая секция\n\n" + "\n\n".join(f"Абзац {i}. {para}" for i in range(1, 8))
    parsed = parse_obsidian_markdown(
        rel_path="notes/large.md",
        raw_text=raw,
        max_chunk_tokens=300,
        overlap_tokens=60,
    )
    assert len(parsed.chunks) >= 3
    assert parsed.chunks[1].content.startswith("[Большая секция]\n")


def test_local_deterministic_embedder_is_1024d_normalized_and_semantically_coherent() -> None:
    embedder = LocalDeterministicEmbedder()
    v1 = embedder.embed_one_sync("Маршрутизация прокси и защита от утечки DNS на Windows")
    v2 = embedder.embed_one_sync("Маршрутизатор прокси-трафика для защиты DNS Windows")
    v3 = embedder.embed_one_sync("Рецепт приготовления домашнего яблочного пирога в духовке")

    assert len(v1) == EMBEDDING_DIM
    norm1 = math.sqrt(sum(x * x for x in v1))
    assert math.isclose(norm1, 1.0, rel_tol=1e-5)
    assert v1 == embedder.embed_one_sync("Маршрутизация прокси и защита от утечки DNS на Windows")
    assert _cosine(v1, v2) > _cosine(v1, v3)


def test_extract_inline_mentions_supports_quoted_and_unquoted_refs() -> None:
    prompt = (
        "Проверь "
        "@skill:meta-feature-delivery "
        'и @obsidian:"гибридный поиск" '
        "плюс "
        "@obsidian:notes/arch.md "
        "и @file:backend/app/main.py "
        "@skill:meta-feature-delivery"
    )
    skills, obs, files = extract_inline_mentions(prompt)
    assert skills == ["meta-feature-delivery"]
    assert obs == ["гибридный поиск", "notes/arch.md"]
    assert files == ["backend/app/main.py"]


def test_extract_graph_links_parses_wikilinks_and_relative_markdown_links() -> None:
    raw = """---
tags: [graph]
---
See [[Target Note|Alias]] and [[Another#Heading]] plus [Guide](../Daily/Guide.md#step-1).
Ignore [External](https://example.com/a.md), [Anchor](#local), and ![Img](pic.png).

```markdown
[[CodeFenceLink]] and [Code](ignored.md)
```
"""
    links = extract_graph_links(raw)
    assert links == [
        ("Target Note", "wikilink"),
        ("Another", "wikilink"),
        ("../Daily/Guide.md", "markdown"),
    ]
