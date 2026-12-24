/**
 * Similarity comparison between run outputs and the paper corpus.
 *
 * Uses character-level n-gram Jaccard similarity:
 *   similarity = |intersection(ngrams(run), ngrams(paper))| / |union(ngrams(run), ngrams(paper))|
 *
 * Flagged passages are run text segments that share n-grams with a paper,
 * indicating potential copying.
 */

const NGRAM_SIZE = 5;

/**
 * Normalize text: lowercase, collapse whitespace, strip non-alphanumeric.
 */
function normalize(text: string): string {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

/**
 * Generate character n-grams from text.
 * Returns a Set of n-gram strings.
 */
function ngrams(text: string, n: number = NGRAM_SIZE): Set<string> {
  const normalized = normalize(text);
  const grams = new Set<string>();
  for (let i = 0; i <= normalized.length - n; i++) {
    grams.add(normalized.slice(i, i + n));
  }
  return grams;
}

/**
 * Jaccard similarity between two sets (0.0 to 1.0).
 */
function jaccard(a: Set<string>, b: Set<string>): number {
  if (a.size === 0 && b.size === 0) return 1.0;
  if (a.size === 0 || b.size === 0) return 0.0;

  let intersection = 0;
  const smaller = a.size <= b.size ? a : b;
  const larger = a.size <= b.size ? b : a;
  for (const item of smaller) {
    if (larger.has(item)) intersection++;
  }
  return intersection / (a.size + b.size - intersection);
}

/**
 * Find run text passages that share n-grams with a paper.
 * Splits run text into sentences and flags any sentence that shares
 * >= threshold n-grams with the paper.
 */
function flaggedPassages(
  runText: string,
  paperText: string,
  threshold: number = 0.3,
): Array<{ passage: string; paperPassage: string; score: number }> {
  const paperGrams = ngrams(paperText);
  const sentences = runText.split(/[.!?]+/).filter((s) => s.trim().length > 0);
  const flagged: Array<{ passage: string; paperPassage: string; score: number }> = [];

  for (const sentence of sentences) {
    const sentenceGrams = ngrams(sentence);
    const sim = jaccard(sentenceGrams, paperGrams);
    if (sim >= threshold) {
      flagged.push({
        passage: sentence.trim(),
        paperPassage: "", // filled by caller if needed
        score: Math.round(sim * 100),
      });
    }
  }

  return flagged;
}

/**
 * Compare a run's text content against a paper's full text.
 * Returns similarity score (0-100) and flagged passages.
 */
export function compareRunToPaper(
  runText: string,
  paperText: string,
): {
  similarity: number; // 0-100
  flaggedPassages: Array<{ passage: string; paperPassage: string; score: number }>;
} {
  const runGrams = ngrams(runText);
  const paperGrams = ngrams(paperText);
  const similarity = Math.round(jaccard(runGrams, paperGrams) * 100);
  const flagged = flaggedPassages(runText, paperText);

  return { similarity, flaggedPassages: flagged };
}

/**
 * Compare a run against multiple papers, returning sorted results.
 */
export function compareRunToCorpus(
  runText: string,
  papers: Array<{ id: string; title: string; fullText: string | null }>,
): Array<{
  paperId: string;
  paperTitle: string;
  similarity: number;
  flaggedPassages: Array<{ passage: string; paperPassage: string; score: number }>;
}> {
  const results = papers
    .filter((p) => p.fullText && p.fullText.length > 0)
    .map((p) => {
      const result = compareRunToPaper(runText, p.fullText!);
      return {
        paperId: p.id,
        paperTitle: p.title,
        similarity: result.similarity,
        flaggedPassages: result.flaggedPassages,
      };
    })
    .sort((a, b) => b.similarity - a.similarity);

  return results;
}
