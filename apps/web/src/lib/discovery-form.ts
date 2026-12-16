import type { DiscoveryProviderKind } from "./types";

export function parseLines(value: string): string[] {
  return value
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
}

export interface DiscoveryFormInput {
  provider: Exclude<DiscoveryProviderKind, "search_api">;
  query: string;
  keywordId: string;
  language: string;
  countryCode: string;
  maxItems: string;
  seedUrls: string;
  csvContent: string;
  feedUrls: string;
}

export function buildDiscoveryPayload(input: DiscoveryFormInput): Record<string, unknown> {
  const payload: Record<string, unknown> = {
    provider: input.provider,
    language: input.language.trim() || undefined,
    country_code: input.countryCode.trim().toUpperCase() || undefined,
    max_items: input.maxItems.trim() ? Number(input.maxItems) : undefined,
  };
  if (input.keywordId.trim()) payload.keyword_id = input.keywordId.trim();
  if (input.query.trim()) payload.query = input.query.trim();
  if (input.provider === "seed") payload.seed_urls = parseLines(input.seedUrls);
  if (input.provider === "csv") payload.csv_content = input.csvContent;
  if (input.provider === "rss") payload.feed_urls = parseLines(input.feedUrls);
  return payload;
}

export function validateDiscoveryForm(input: DiscoveryFormInput): string | null {
  if (input.provider === "seed" && parseLines(input.seedUrls).length === 0) return "请至少填写一个种子 URL（每行一个）";
  if (input.provider === "csv" && !input.csvContent.trim()) return "请选择 CSV 文件或粘贴 CSV 内容";
  if (input.provider === "rss") {
    if (parseLines(input.feedUrls).length === 0) return "请至少填写一个 RSS 地址（每行一个）";
    if (!input.query.trim() && !input.keywordId.trim()) return "RSS 发现需要填写过滤关键词，或在下方选择关键词";
  }
  if (input.maxItems.trim()) {
    const n = Number(input.maxItems);
    if (!Number.isFinite(n) || n < 1 || n > 2000) return "单次最大数量需在 1 到 2000 之间";
  }
  return null;
}
