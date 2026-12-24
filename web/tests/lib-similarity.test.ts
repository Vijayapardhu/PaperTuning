import { describe, expect, it } from "vitest";
import { compareRunToPaper, compareRunToCorpus } from "../src/lib/similarity";

describe("compareRunToPaper", () => {
  it("returns 100 for identical text", () => {
    const text = "The quick brown fox jumps over the lazy dog.";
    const result = compareRunToPaper(text, text);
    expect(result.similarity).toBe(100);
  });

  it("returns 0 for completely different text", () => {
    const result = compareRunToPaper(
      "The quick brown fox jumps over the lazy dog.",
      "Quantum computing uses qubits for superposition.",
    );
    expect(result.similarity).toBe(0);
  });

  it("flags passages that match the paper", () => {
    const runText =
      "The quick brown fox jumps over the lazy dog. This is unrelated text.";
    const paperText = "The quick brown fox jumps over the lazy dog.";
    const result = compareRunToPaper(runText, paperText);
    expect(result.similarity).toBeGreaterThan(0);
    expect(result.flaggedPassages.length).toBeGreaterThan(0);
    const fp0 = result.flaggedPassages[0];
    expect(fp0).toBeDefined();
    expect(fp0!.passage).toContain("quick brown fox");
  });

  it("returns empty flagged passages when nothing matches", () => {
    const result = compareRunToPaper(
      "Completely unrelated text about quantum physics.",
      "The quick brown fox jumps over the lazy dog.",
    );
    expect(result.similarity).toBe(0);
    expect(result.flaggedPassages).toHaveLength(0);
  });

  it("handles empty text", () => {
    const result = compareRunToPaper("", "Some text here.");
    expect(result.similarity).toBe(0);
    expect(result.flaggedPassages).toHaveLength(0);
  });
});

describe("compareRunToCorpus", () => {
  it("returns sorted results by similarity descending", () => {
    const papers = [
      {
        id: "paper1",
        title: "Paper One",
        fullText: "The quick brown fox jumps over the lazy dog.",
      },
      {
        id: "paper2",
        title: "Paper Two",
        fullText: "Quantum computing uses qubits.",
      },
    ];

    const results = compareRunToCorpus(
      "The quick brown fox jumps over the lazy dog.",
      papers,
    );

    expect(results).toHaveLength(2); // both papers have fullText
    const r0 = results[0];
    expect(r0).toBeDefined();
    expect(r0!.paperId).toBe("paper1");
    expect(r0!.similarity).toBe(100);
  });

  it("filters out papers without fullText", () => {
    const papers = [
      {
        id: "paper1",
        title: "Paper One",
        fullText: null,
      },
      {
        id: "paper2",
        title: "Paper Two",
        fullText: "The quick brown fox.",
      },
    ];

    const results = compareRunToCorpus("The quick brown fox.", papers);
    expect(results).toHaveLength(1);
    const r0 = results[0];
    expect(r0).toBeDefined();
    expect(r0!.paperId).toBe("paper2");
  });

  it("returns empty array when no papers have fullText", () => {
    const papers = [
      { id: "p1", title: "One", fullText: null },
      { id: "p2", title: "Two", fullText: null },
    ];

    const results = compareRunToCorpus("some text", papers);
    expect(results).toHaveLength(0);
  });
});
