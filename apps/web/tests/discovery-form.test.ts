import { describe, expect, it } from "vitest";
import { buildDiscoveryPayload, parseLines, validateDiscoveryForm } from "../src/lib/discovery-form";

const base = {
  provider: "seed" as const,
  query: "",
  keywordId: "",
  language: "ja",
  countryCode: "jp",
  maxItems: "10",
  seedUrls: "",
  csvContent: "",
  feedUrls: "",
};

describe("parseLines", () => {
  it("trims lines, drops blanks and handles CRLF", () => {
    expect(parseLines(" https://a.example/ \r\n\nhttps://b.example/  \n")).toEqual(["https://a.example/", "https://b.example/"]);
  });
});

describe("discovery form helpers", () => {
  it("builds seed payload", () => {
    const payload = buildDiscoveryPayload({ ...base, seedUrls: "https://a.example/\nhttps://b.example/" });
    expect(payload).toMatchObject({ provider: "seed", country_code: "JP", max_items: 10, seed_urls: ["https://a.example/", "https://b.example/"] });
    expect(payload).not.toHaveProperty("csv_content");
  });

  it("builds csv payload with keyword_id and query", () => {
    const payload = buildDiscoveryPayload({ ...base, provider: "csv", csvContent: "url\nhttps://a.example/", keywordId: "k-1", query: "certification" });
    expect(payload).toMatchObject({ provider: "csv", keyword_id: "k-1", query: "certification", csv_content: "url\nhttps://a.example/" });
  });

  it("validates each provider minimum input", () => {
    expect(validateDiscoveryForm(base)).toContain("种子 URL");
    expect(validateDiscoveryForm({ ...base, provider: "csv" })).toContain("CSV");
    expect(validateDiscoveryForm({ ...base, provider: "rss", feedUrls: "https://a.example/feed" })).toContain("过滤关键词");
    expect(validateDiscoveryForm({ ...base, provider: "rss", feedUrls: "https://a.example/feed", query: "certification" })).toBeNull();
    expect(validateDiscoveryForm({ ...base, seedUrls: "https://a.example/", maxItems: "0" })).toContain("1 到 2000");
  });
});
