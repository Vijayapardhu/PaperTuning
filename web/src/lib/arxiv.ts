/**
 * arXiv API client. Free, no API key required.
 * Docs: https://export.arxiv.org/api/help/
 *
 * Uses native fetch (Node 18+) and a minimal XML parser for the Atom feed
 * returned by arXiv. No external dependencies.
 */

const ARXIV_API = "https://export.arxiv.org/api";

export { parseArxivFeed };

/**
 * Minimal XML parser for the arXiv Atom feed. Handles the subset of XML
 * used by arXiv: nested elements, attributes, and text content. Not a
 * general-purpose XML parser but sufficient for the arXiv API response.
 */
function parseArxivFeed(xml: string): Array<Record<string, any>> {
  const entries: Array<Record<string, any>> = [];

  // Split into <entry>...</entry> blocks
  const entryRegex = /<entry>([\s\S]*?)<\/entry>/g;
  let entryMatch: RegExpExecArray | null;

  while ((entryMatch = entryRegex.exec(xml)) !== null) {
    const entryXml: string = entryMatch[1]!;
    const entry: Record<string, any> = {};

    // Parse <id>http://arxiv.org/abs/XXXX.YYYY</id>
    const idMatch = entryXml.match(/<id>([\s\S]*?)<\/id>/);
    if (idMatch) entry.id = idMatch[1]!.trim();

    // Parse <title>...</title>
    const titleMatch = entryXml.match(/<title>([\s\S]*?)<\/title>/);
    if (titleMatch) entry.title = titleMatch[1]!.trim();

    // Parse <summary>...</summary>
    const summaryMatch = entryXml.match(/<summary>([\s\S]*?)<\/summary>/);
    if (summaryMatch) entry.summary = summaryMatch[1]!.trim();

    // Parse <published>...</published> and <updated>...</updated>
    const publishedMatch = entryXml.match(/<published>([\s\S]*?)<\/published>/);
    if (publishedMatch) entry.published = publishedMatch[1]!.trim();

    const updatedMatch = entryXml.match(/<updated>([\s\S]*?)<\/updated>/);
    if (updatedMatch) entry.updated = updatedMatch[1]!.trim();

    // Parse <author><name>...</name></author> (may be multiple)
    const authors: string[] = [];
    const authorRegex = /<author>([\s\S]*?)<\/author>/g;
    let authorMatch: RegExpExecArray | null;
    while ((authorMatch = authorRegex.exec(entryXml)) !== null) {
      const authorXml: string = authorMatch[1]!;
      const nameMatch = authorXml.match(/<name>([\s\S]*?)<\/name>/);
      if (nameMatch) authors.push(nameMatch[1]!.trim());
    }
    entry.authors = authors;

    // Parse <link href="..." />
    const linkMatch = entryXml.match(/<link\s+[^>]*href="([^"]*)"/);
    if (linkMatch) entry.link = linkMatch[1]!;

    entries.push(entry);
  }

  return entries;
}

/**
 * Fetch papers from arXiv by search query.
 * Returns parsed arXiv entries.
 */
export async function fetchArxivPapers(
  query: string,
  maxResults: number = 10,
): Promise<Array<{
  id: string;
  title: string;
  authors: string[];
  summary: string;
  published: string;
  updated: string;
  link: string;
  pdfLink: string;
}>> {
  const url = new URL(`${ARXIV_API}/query`);
  url.searchParams.set("search_query", query);
  url.searchParams.set("start", "0");
  url.searchParams.set("max_results", String(maxResults));
  url.searchParams.set("sortBy", "submittedDate");
  url.searchParams.set("sortOrder", "descending");

  const res = await fetch(url.toString(), {
    headers: { "User-Agent": "paper-orchestra/1.0" },
    signal: AbortSignal.timeout(30_000),
  });

  if (!res.ok) {
    throw new Error(`arXiv API returned HTTP ${res.status}`);
  }

  const xml = await res.text();
  const entries = parseArxivFeed(xml);

  return entries.map((entry) => {
    const idRaw: string = entry.id || "";
    const shortId = idRaw.split("/abs/").pop() || idRaw.split("/").pop() || "";

    return {
      id: shortId,
      title: entry.title || "",
      authors: entry.authors || [],
      summary: entry.summary || "",
      published: entry.published || "",
      updated: entry.updated || "",
      link: entry.link || idRaw,
      pdfLink: `https://arxiv.org/pdf/${shortId}`,
    };
  });
}

/**
 * Fetch full text PDF from arXiv.
 * Returns null because PDF text extraction requires a library (pdf-parse)
 * that isn't installed. Callers should handle null gracefully.
 */
export async function fetchArxivFullText(_arxivId: string): Promise<string | null> {
  // PDF text extraction is not available without pdf-parse or similar.
  // Return null so callers can fall back to using the abstract only.
  return null;
}
