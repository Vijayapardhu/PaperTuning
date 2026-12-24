import { describe, expect, it, vi } from "vitest";
import { fetchArxivPapers, fetchArxivFullText, parseArxivFeed } from "../src/lib/arxiv";

const sampleFeed = `<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2301.12345</id>
    <title>Attention Is All You Need</title>
    <published>2023-01-15T00:00:00Z</published>
    <updated>2023-01-16T00:00:00Z</updated>
    <summary>This is a paper about attention mechanisms.</summary>
    <author><name>Ashish Vaswani</name></author>
    <author><name>Noam Shazeer</name></author>
    <link href="http://arxiv.org/abs/2301.12345" rel="alternate"/>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/2302.67890</id>
    <title>BERT: Pre-training of Deep Bidirectional Transformers</title>
    <published>2023-02-20T00:00:00Z</published>
    <updated>2023-02-21T00:00:00Z</updated>
    <summary>We introduce BERT for language understanding.</summary>
    <author><name>Jacob Devlin</name></author>
    <link href="http://arxiv.org/abs/2302.67890" rel="alternate"/>
  </entry>
</feed>`;

describe("parseArxivFeed", () => {
  it("parses multiple entries with authors", () => {
    const entries = parseArxivFeed(sampleFeed);
    expect(entries).toHaveLength(2);
    const e0 = entries[0];
    const e1 = entries[1];
    expect(e0).toBeDefined();
    expect(e1).toBeDefined();
    expect(e0!.id).toBe("http://arxiv.org/abs/2301.12345");
    expect(e0!.title).toBe("Attention Is All You Need");
    expect(e0!.authors).toEqual(["Ashish Vaswani", "Noam Shazeer"]);
    expect(e0!.summary).toBe("This is a paper about attention mechanisms.");
    expect(e1!.id).toBe("http://arxiv.org/abs/2302.67890");
    expect(e1!.title).toBe("BERT: Pre-training of Deep Bidirectional Transformers");
    expect(e1!.authors).toEqual(["Jacob Devlin"]);
  });

  it("returns empty array for empty feed", () => {
    const entries = parseArxivFeed("<feed xmlns='http://www.w3.org/2005/Atom'></feed>");
    expect(entries).toHaveLength(0);
  });
});

describe("fetchArxivPapers", () => {
  it("calls arXiv API and returns parsed papers", async () => {
    const fetchMock = vi.fn(async () => new Response(sampleFeed, { status: 200 }));
    const originalFetch = global.fetch;
    (global as any).fetch = fetchMock;

    try {
      const papers = await fetchArxivPapers("attention transformer", 5);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      const calledUrl = (fetchMock as any).mock.calls[0][0];
      expect(calledUrl.toString()).toContain("search_query=attention+transformer");
      expect(calledUrl.toString()).toContain("max_results=5");
      expect(papers).toHaveLength(2);
      const p0 = papers[0];
      expect(p0).toBeDefined();
      expect(p0!.id).toBe("2301.12345");
      expect(p0!.title).toBe("Attention Is All You Need");
      expect(p0!.authors).toEqual(["Ashish Vaswani", "Noam Shazeer"]);
      expect(p0!.pdfLink).toBe("https://arxiv.org/pdf/2301.12345");
    } finally {
      (global as any).fetch = originalFetch;
    }
  });

  it("throws on non-200 response", async () => {
    const fetchMock = vi.fn(async () => new Response("error", { status: 500 }));
    const originalFetch = global.fetch;
    (global as any).fetch = fetchMock;

    try {
      await expect(fetchArxivPapers("test")).rejects.toThrow("arXiv API returned HTTP 500");
    } finally {
      (global as any).fetch = originalFetch;
    }
  });
});

describe("fetchArxivFullText", () => {
  it("returns null (PDF extraction not available)", async () => {
    const result = await fetchArxivFullText("2301.12345");
    expect(result).toBeNull();
  });
});
