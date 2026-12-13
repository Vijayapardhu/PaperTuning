# IEEE Transactions LaTeX Template

## Overview

This template is based on the official IEEE Transactions LaTeX2e template (`IEEEtran.cls`), suitable for IEEE journal and conference submissions.

## Template Files

- `template.tex` — Main LaTeX source file
- `IEEEtran.cls` — IEEEtran document class file
- `guidelines.md` — Template documentation

## Structure

The template includes:
- Title, authors, and affiliations
- Abstract and IEEEkeywords environment
- Section headings (Introduction, Related Work, Methodology, Experiments, Conclusion)
- Equations with `\begin{equation}` and labels
- Citations with `\cite{key}`
- Figures with `\includegraphics` and figure environments
- References section using `\bibliography` and `IEEEtran.bST`

## Usage

```latex
\documentclass[conference]{IEEEtran}
```

Or for journal submissions:
```latex
\documentclass[journal]{IEEEtran}
```

## Key Differences from CVPR/ICLR Templates

- IEEE Transactions uses `IEEEtran.cls` class instead of conference-specific `.sty` files
- Bibliography style is `IEEEtran.bST`
- Uses `IEEEkeywords` instead of standard `\keywords`
- Supports `\IEEEpubid` for copyright notices
- Appendix format uses `\appendix` with lettered sections

## Required LaTeX Packages

On MiKTeX, install:
- `psnfss` (for Times font)
- `amsmath`, `amsfonts`, `amssymb`
- `cite`
- `booktabs`
- `graphicx`

## Citation Style

IEEE uses numbered citations (e.g., [1], [2]) rather than author-year style.

## Example Citation

```latex
\cite{key1,key2}
```

## BibTeX Style File

The recommended `.bst` file is `IEEEtran.bST`.
