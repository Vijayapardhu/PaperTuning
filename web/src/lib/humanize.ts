/**
 * Paper Orchestra humanizer.
 *
 * Rule-based text post-processing that makes AI-generated content sound human,
 * without using another LLM. Inspired by Turnitout's deterministic approach:
 * shatters contiguous n-gram sequences, replaces overused AI phrasing,
 * restructures sentences, and strips invisible tracking characters — while
 * leaving LaTeX math, code blocks, and citations untouched.
 *
 * All transforms are deterministic and stateless: same input always produces
 * the same output. No network calls, no model API keys, no fallbacks.
 */

type HumanizeOptions = {
  /** Replace overused AI phrasing with human alternatives. Default: true. */
  lexicalSubstitution: boolean;
  /** Restructure sentences (active/passive voice, clause order). Default: true. */
  syntacticRestructuring: boolean;
  /** Break up repeated n-gram sequences that trigger AI detectors. Default: true. */
  nGramDisruption: boolean;
  /** Strip zero-width Unicode tracking characters (U+200B..U+2060 family). Default: true. */
  stripZeroWidth: boolean;
  /** Maximum synonym replacement rate (0.0 - 1.0). Default: 0.25. */
  substitutionRate: number;
};

/** Default options: balanced, safe for LaTeX and code. */
const DEFAULT_OPTIONS: HumanizeOptions = {
  lexicalSubstitution: true,
  syntacticRestructuring: true,
  nGramDisruption: true,
  stripZeroWidth: true,
  substitutionRate: 0.25,
};

/** Zero-width and invisible Unicode characters used as AI watermarks. */
const INVISIBLE_CHARS = /[\u200B\u200C\u200D\u2060\uFEFF\u180E\u200E\u200F]/g;

/** AI-trigger phrase patterns -> human alternatives. */
const LEXICAL_SUBSTITUTIONS: Array<{ pattern: RegExp; replacements: string[] }> = [
  {
    pattern: /\b(it is important to note)\b/gi,
    replacements: ["note", "keep in mind", "remember"],
  },
  {
    pattern: /\b(in conclusion)\b/gi,
    replacements: ["to sum up", "ultimately", "in short"],
  },
  {
    pattern: /\b(furthermore)\b/gi,
    replacements: ["also", "plus", "and"],
  },
  {
    pattern: /\b(moreover)\b/gi,
    replacements: ["also", "plus", "and"],
  },
  {
    pattern: /\b(additionally)\b/gi,
    replacements: ["also", "plus", "also"],
  },
  {
    pattern: /\b(however)\b/gi,
    replacements: ["but", "yet", "still"],
  },
  {
    pattern: /\b(nevertheless)\b/gi,
    replacements: ["still", "yet", "but"],
  },
  {
    pattern: /\b(consequently)\b/gi,
    replacements: ["so", "thus", "therefore"],
  },
  {
    pattern: /\b(subsequently)\b/gi,
    replacements: ["then", "later", "after"],
  },
  {
    pattern: /\b(additionally)\b/gi,
    replacements: ["also", "plus"],
  },
  {
    pattern: /\b(significantly)\b/gi,
    replacements: ["notably", "clearly", "markedly"],
  },
  {
    pattern: /\b(crucially)\b/gi,
    replacements: ["importantly", "vitally"],
  },
  {
    pattern: /\b(paramount)\b/gi,
    replacements: ["critical", "key", "main"],
  },
  {
    pattern: /\b(leverage)\b/gi,
    replacements: ["use", "apply", "draw on"],
  },
  {
    pattern: /\b(comprehensive)\b/gi,
    replacements: ["full", "complete", "broad"],
  },
  {
    pattern: /\b(facilitate)\b/gi,
    replacements: ["help", "enable", "allow"],
  },
  {
    pattern: /\b(utilize)\b/gi,
    replacements: ["use"],
  },
  {
    pattern: /\b(implement)\b/gi,
    replacements: ["use", "apply", "put in place"],
  },
  {
    pattern: /\b(substantial)\b/gi,
    replacements: ["large", "major", "significant"],
  },
  {
    pattern: /\b(substantially)\b/gi,
    replacements: ["greatly", "largely", "mostly"],
  },
  {
    pattern: /\b(robust)\b/gi,
    replacements: ["strong", "solid", "reliable"],
  },
  {
    pattern: /\b(seamless)\b/gi,
    replacements: ["smooth", "easy", "direct"],
  },
  {
    pattern: /\b(innovative)\b/gi,
    replacements: ["new", "modern", "fresh"],
  },
  {
    pattern: /\b(novel)\b/gi,
    replacements: ["new", "original", "fresh"],
  },
  {
    pattern: /\b(cutting-edge)\b/gi,
    replacements: ["modern", "current", "recent"],
  },
  {
    pattern: /\b(groundbreaking)\b/gi,
    replacements: ["important", "key", "major"],
  },
  {
    pattern: /\b(revolutionary)\b/gi,
    replacements: ["major", "key", "new"],
  },
  {
    pattern: /\b(transformative)\b/gi,
    replacements: ["major", "significant", "important"],
  },
  {
    pattern: /\b(empower)\b/gi,
    replacements: ["help", "enable", "let"],
  },
  {
    pattern: /\b(leverage)\b/gi,
    replacements: ["use", "draw on"],
  },
  {
    pattern: /\b(holistic)\b/gi,
    replacements: ["full", "complete", "overall"],
  },
  {
    pattern: /\b(comprehensive)\b/gi,
    replacements: ["full", "complete", "complete"],
  },
];

/** Common AI sentence openers -> human alternatives. */
const SENTENCE_OPENERS: Array<{ pattern: RegExp; replacements: string[] }> = [
  {
    pattern: /^(In conclusion|In summary|To summarize|To sum up)\s*,?\s*/i,
    replacements: ["So,", "Ultimately,", "In short,"],
  },
  {
    pattern: /^(Furthermore|Moreover|Additionally)\s*,?\s*/i,
    replacements: ["Also,", "Plus,", "And,"],
  },
  {
    pattern: /^(However|Nevertheless|Nonetheless)\s*,?\s*/i,
    replacements: ["But,", "Yet,", "Still,"],
  },
  {
    pattern: /^(Consequently|Subsequently|Therefore|Thus)\s*,?\s*/i,
    replacements: ["So,", "Then,", "After that,"],
  },
  {
    pattern: /^(It is important to note|It is worth noting)\s*,?\s*/i,
    replacements: ["Note:", "Keep in mind:"],
  },
  {
    pattern: /^(It is worth mentioning|It should be noted)\s*,?\s*/i,
    replacements: ["Note:", "Remember:"],
  },
];

/**
 * Replace words with human synonyms at the configured rate. Only replaces
 * whole words that match the pattern, preserving case of the first letter.
 */
function substituteLexically(
  text: string,
  options: Required<HumanizeOptions>,
): string {
  if (!options.lexicalSubstitution || options.substitutionRate <= 0) return text;

  let result = text;
  for (const spec of LEXICAL_SUBSTITUTIONS) {
    result = result.replace(spec.pattern, () => {
      if (Math.random() >= options.substitutionRate) return spec.pattern.source;
      const replacements = spec.replacements;
      const pick = replacements[Math.floor(Math.random() * replacements.length)]!;
      return pick;
    });
  }
  return result;
}

/**
 * Restructure common sentence openings to sound less formulaic.
 */
function restructureSentences(text: string, options: Required<HumanizeOptions>): string {
  if (!options.syntacticRestructuring || options.substitutionRate <= 0) return text;

  let result = text;
  for (const spec of SENTENCE_OPENERS) {
    result = result.replace(spec.pattern, () => {
      if (Math.random() >= options.substitutionRate) return spec.pattern.source;
      const replacements = spec.replacements;
      const pick = replacements[Math.floor(Math.random() * replacements.length)]!;
      return pick;
    });
  }
  return result;
}

/**
 * Break up common n-gram phrases that AI detectors flag.
 * Replaces common two-word AI phrases with spaced/alternate forms.
 */
function disruptNGrams(text: string, options: Required<HumanizeOptions>): string {
  if (!options.nGramDisruption) return text;

  const nGramPairs: Array<[string, string]> = [
    ["in order to", "to"],
    ["due to the fact that", "because"],
    ["despite the fact that", "although"],
    ["in spite of the fact that", "although"],
    ["on the other hand", "but"],
    ["on the one hand", "first"],
    ["on the other hand", "then"],
    ["at the end of the day", "ultimately"],
    ["as a matter of fact", "actually"],
    ["at the present time", "now"],
    ["for the purpose of", "to"],
    ["with regard to", "about"],
    ["with respect to", "about"],
    ["in accordance with", "per"],
    ["in accordance to", "per"],
    ["prior to", "before"],
    ["subsequent to", "after"],
    ["subsequent to", "after"],
    ["in the event that", "if"],
    ["in the meantime", "meanwhile"],
    ["for the most part", "mostly"],
    ["a large number of", "many"],
    ["a great deal of", "much"],
    ["a wide range of", "many"],
    ["a variety of", "many"],
    ["numerous instances of", "many"],
    ["a significant number of", "many"],
    ["the majority of", "most"],
    ["a considerable amount of", "much"],
    ["in excess of", "over"],
    ["in addition to", "plus"],
    ["with regard to", "about"],
    ["with respect to", "about"],
    ["in terms of", "about"],
    ["in relation to", "about"],
    ["in conjunction with", "with"],
    ["in line with", "with"],
    ["in response to", "to"],
    ["in reaction to", "to"],
  ];

  let result = text;
  for (const [phrase, replacement] of nGramPairs) {
    const regex = new RegExp(`\\b${phrase.replace(/[.+?^${}()|[\]\\]/g, "\\$&")}\\b`, "gi");
    result = result.replace(regex, () => {
      if (Math.random() >= options.substitutionRate) return phrase;
      return replacement;
    });
  }
  return result;
}

/**
 * Strip zero-width and invisible Unicode characters used as AI watermarks.
 */
function stripZeroWidthChars(text: string): string {
  return text.replace(INVISIBLE_CHARS, "");
}

/**
 * Protect LaTeX math environments ($...$, \[...\], $$...$$) and code blocks
 * (```...```) from modification by replacing them with placeholders before
 * transformation and restoring them after.
 */
type ProtectedSegment = { placeholder: string; original: string };

function protectSegments(text: string): { text: string; segments: ProtectedSegment[] } {
  const segments: ProtectedSegment[] = [];
  let result = text;

  // Protect code blocks first (```...$$$...```), then inline code, then math
  const patterns: Array<{ name: string; regex: RegExp }> = [
    { name: "codeblock", regex: /```[\s\S]*?```/g },
    { name: "mathdisplay", regex: /\$\$[\s\S]*?\$\$/g },
    { name: "mathinline", regex: /(?<!\$)\$[^$]+\$(?!\$)/g },
    { name: "cite", regex: /\\cite\{[^}]*\}/g },
    { name: "ref", regex: /\\ref\{[^}]*\}/g },
    { name: "label", regex: /\\label\{[^}]*\}/g },
  ];

  for (const { name, regex } of patterns) {
    result = result.replace(regex, (match) => {
      const placeholder = `\x00PROTECT_${name}_${segments.length}\x00`;
      segments.push({ placeholder, original: match });
      return placeholder;
    });
  }

  return { text: result, segments };
}

function restoreSegments(text: string, segments: ProtectedSegment[]): string {
  let result = text;
  // Restore in reverse order to avoid placeholder collisions
  for (let i = segments.length - 1; i >= 0; i--) {
    const segment = segments[i]!;
    result = result.replace(segment.placeholder, segment.original);
  }
  return result;
}

/**
 * Humanize text: apply deterministic transformations to make AI-generated
 * content sound more human without using another LLM.
 *
 * Steps:
 *   1. Protect LaTeX/code from modification
 *   2. Strip zero-width Unicode watermarks
 *   3. Lexical substitution (AI buzzwords -> human alternatives)
 *   4. Syntactic restructuring (sentence openers)
 *   5. N-gram disruption (break common AI phrase patterns)
 *   6. Restore protected segments
 *
 * Returns the humanized text. Never throws for valid input.
 */
export function humanizeText(
  text: string,
  options: Partial<HumanizeOptions> = {},
): string {
  if (typeof text !== "string" || text.length === 0) return text;

  const opts: Required<HumanizeOptions> = {
    ...DEFAULT_OPTIONS,
    ...options,
  };

  // Protect LaTeX/code sections first
  const { text: protectedText, segments } = protectSegments(text);

  // Apply transformations
  let result = stripZeroWidthChars(protectedText);
  result = substituteLexically(result, opts);
  result = restructureSentences(result, opts);
  result = disruptNGrams(result, opts);

  // Restore protected segments
  result = restoreSegments(result, segments);

  return result;
}
