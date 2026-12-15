from __future__ import annotations

import csv
import io

from app.discovery.providers.base import DiscoveryProvider, ProviderError
from app.discovery.types import Candidate, DiscoveryResult

URL_HEADERS = {"url", "link", "website", "href"}
OPTIONAL_HEADERS = {
    "title": ("title", "name"),
    "description": ("description", "desc", "summary", "snippet"),
    "category": ("category", "分类"),
    "opportunity_type": ("opportunity_type", "type"),
    "language": ("language", "lang"),
    "country_code": ("country_code", "country", "countrycode"),
}


def parse_csv_candidates(content: str, *, max_rows: int) -> tuple[list[Candidate], list[str]]:
    warnings: list[str] = []
    if not isinstance(content, str) or not content.strip():
        raise ProviderError("EMPTY_IMPORT", "CSV 内容为空", retryable=False)
    cleaned = content.lstrip("\ufeff")
    try:
        rows = list(csv.reader(io.StringIO(cleaned)))
    except csv.Error as exc:
        raise ProviderError("INVALID_IMPORT", "CSV 解析失败", retryable=False) from exc

    non_empty = [row for row in rows if any(cell.strip() for cell in row)]
    if not non_empty:
        raise ProviderError("EMPTY_IMPORT", "CSV 中没有可导入的候选 URL", retryable=False)

    header: list[str] | None = None
    first_lower = [cell.strip().lower() for cell in non_empty[0]]
    if any(cell in URL_HEADERS for cell in first_lower):
        header = first_lower
        data_rows = non_empty[1:]
    else:
        data_rows = non_empty
    if not data_rows:
        raise ProviderError("EMPTY_IMPORT", "CSV 只有表头，没有候选 URL", retryable=False)

    if len(data_rows) > max_rows:
        warnings.append(f"CSV 共有 {len(data_rows)} 行，超过单次上限 {max_rows}，仅导入前 {max_rows} 行")
        data_rows = data_rows[:max_rows]

    def column_index(row: list[str], aliases: tuple[str, ...]) -> int | None:
        if header is None:
            return None
        for alias in aliases:
            if alias in header:
                return header.index(alias)
        return None

    if header is not None:
        url_idx = next((header.index(name) for name in header if name in URL_HEADERS), 0)
        optional_idx = {
            field: column_index(non_empty[0], aliases)
            for field, aliases in OPTIONAL_HEADERS.items()
        }
    else:
        url_idx = 0
        optional_idx = {field: None for field in OPTIONAL_HEADERS}

    items: list[Candidate] = []
    for row_number, row in enumerate(data_rows, start=1):
        if url_idx >= len(row):
            warnings.append(f"第 {row_number} 行缺少 URL 列，已跳过")
            continue
        raw = row[url_idx].strip()
        if not raw:
            continue

        def cell(field: str, limit: int) -> str | None:
            idx = optional_idx.get(field)
            if idx is None or idx >= len(row):
                return None
            value = row[idx].strip()
            return value[:limit] if value else None

        meta = {
            "csv_row": row_number,
            "category": cell("category", 80),
            "opportunity_type": cell("opportunity_type", 40),
            "language": cell("language", 16),
            "country_code": cell("country_code", 2),
        }
        items.append(
            Candidate(
                raw_url=raw,
                title=cell("title", 500),
                description=cell("description", 2000),
                source_url=None,
                position=row_number,
                metadata={k: v for k, v in meta.items() if v is not None},
            )
        )
    if not items:
        raise ProviderError("EMPTY_IMPORT", "CSV 中没有有效的候选 URL", retryable=False)
    return items, warnings


class CsvProvider(DiscoveryProvider):
    name = "csv"
    provider_detail = "csv_import"

    def __init__(self, csv_content: str, *, max_rows: int) -> None:
        self.csv_content = csv_content
        self.max_rows = max_rows

    async def search(
        self,
        query: str,
        language: str,
        country: str | None,
        page_token: str | None = None,
    ) -> DiscoveryResult:
        items, warnings = parse_csv_candidates(self.csv_content, max_rows=self.max_rows)
        return DiscoveryResult(
            provider=self.name,
            provider_detail=self.provider_detail,
            query=query,
            items=items,
            metadata={"warnings": warnings},
        )
