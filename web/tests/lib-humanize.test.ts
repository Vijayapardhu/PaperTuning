import { describe, expect, it } from "vitest";
import { humanizeText } from "../src/lib/humanize";

describe("humanizeText", () => {
  it("returns empty string for empty input", () => {
    expect(humanizeText("")).toBe("");
  });

  it("returns text unchanged when all options disabled", () => {
    const text = "The quick brown fox jumps over the lazy dog.";
    expect(humanizeText(text, { lexicalSubstitution: false, syntacticRestructuring: false, nGramDisruption: false, stripZeroWidth: false, substitutionRate: 0 })).toBe(text);
  });

  it("strips zero-width Unicode characters", () => {
    const text = "Hello\u200B world\u200C\u200D test\uFEFF";
    const result = humanizeText(text, { lexicalSubstitution: false, syntacticRestructuring: false, nGramDisruption: false, stripZeroWidth: true, substitutionRate: 0 });
    expect(result).toBe("Hello world test");
  });

  it("substitutes common AI phrases", () => {
    const text = "It is important to note that the results are significant.";
    const result = humanizeText(text, { lexicalSubstitution: true, syntacticRestructuring: false, nGramDisruption: false, stripZeroWidth: false, substitutionRate: 1 });
    // substitutionRate=1 means always replace
    expect(result).not.toContain("it is important to note");
  });

  it("restructures sentence openers", () => {
    const text = "In conclusion, the results show that X is better than Y.";
    const result = humanizeText(text, { lexicalSubstitution: false, syntacticRestructuring: true, nGramDisruption: false, stripZeroWidth: false, substitutionRate: 1 });
    expect(result).not.toMatch(/^In conclusion/i);
  });

  it("disrupts n-gram phrases", () => {
    const text = "In order to achieve the goal, we need to work hard.";
    const result = humanizeText(text, { lexicalSubstitution: false, syntacticRestructuring: false, nGramDisruption: true, stripZeroWidth: false, substitutionRate: 1 });
    expect(result).not.toContain("In order to");
    expect(result).toContain("to");
  });

  it("preserves LaTeX math blocks", () => {
    const text = "The equation $E = mc^2$ is famous.";
    const result = humanizeText(text, { lexicalSubstitution: true, syntacticRestructuring: true, nGramDisruption: true, stripZeroWidth: false, substitutionRate: 1 });
    expect(result).toContain("$E = mc^2$");
  });

  it("preserves LaTeX display math", () => {
    const text = "The formula $$\int_0^1 x^2 dx = \\frac{1}{3}$$ is classic.";
    const result = humanizeText(text, { lexicalSubstitution: true, syntacticRestructuring: true, nGramDisruption: true, stripZeroWidth: false, substitutionRate: 1 });
    // Math display math should be preserved (not modified by substitutions)
    expect(result).toContain("int_0^1");
    expect(result).toContain("\\frac{1}{3}");
    expect(result).toContain("is classic.");
  });

  it("preserves code blocks", () => {
    const text = "Here is code:\n```python\nprint('hello')\n```\nEnd of code.";
    const result = humanizeText(text, { lexicalSubstitution: true, syntacticRestructuring: true, nGramDisruption: true, stripZeroWidth: false, substitutionRate: 1 });
    expect(result).toContain("print('hello')");
  });

  it("preserves citation commands", () => {
    const text = "As shown in \\cite{smith2020} and \\cite{jones2021}, the result holds.";
    const result = humanizeText(text, { lexicalSubstitution: true, syntacticRestructuring: true, nGramDisruption: true, stripZeroWidth: false, substitutionRate: 1 });
    expect(result).toContain("\\cite{smith2020}");
    expect(result).toContain("\\cite{jones2021}");
  });

  it("handles empty text gracefully", () => {
    expect(humanizeText("")).toBe("");
  });

  it("handles text with no matches", () => {
    const text = "The cat sat on the mat.";
    const result = humanizeText(text, { lexicalSubstitution: true, syntacticRestructuring: true, nGramDisruption: true, stripZeroWidth: false, substitutionRate: 1 });
    expect(result).toContain("cat");
    expect(result).toContain("sat");
    expect(result).toContain("mat");
  });

  it("substitution rate of 0 means no changes", () => {
    const text = "It is important to note that the results are significant.";
    const result = humanizeText(text, { lexicalSubstitution: true, syntacticRestructuring: true, nGramDisruption: true, stripZeroWidth: false, substitutionRate: 0 });
    expect(result).toBe(text);
  });

  it("uses default options when none provided", () => {
    const text = "It is important to note that the results are significant.";
    const result = humanizeText(text);
    // With defaults, substitutionRate=0.25, so sometimes it changes, sometimes not
    // Just verify it returns a string
    expect(typeof result).toBe("string");
    expect(result.length).toBeGreaterThan(0);
  });
});
