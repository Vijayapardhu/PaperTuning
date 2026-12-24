# IEEE Conference 2019 (IEEEtran 2019) LaTeX Template

## Overview

Template package uploaded by an administrator and extracted automatically.
The writers fill the section skeleton of `template.tex`; do not change the
preamble, document class, or package list.

## Template Files

- `IEEEtran.cls`
- `IEEEtran_HOWTO.pdf`
- `conference_101719.pdf`
- `fig1.png`
- `template.tex`
- `template.tex` — Main LaTeX source file (detected via \documentclass)
- `guidelines.md` — This file

## Formatting rules

- Venue: IEEEtran 2019
- Page limit (total, including references): 6
- Columns: 2
- Bibliography style: plain
- Use the section commands (e.g. \section{...}) found in `template.tex`
  as the paper skeleton, and keep its existing structure and style.
- The complete document, including the reference list, must fit the page
  limit above. Budget body sections accordingly.

## Authors (1–6, evenly justified)

- `template.tex` supports 1, 2, 3, 4, 5, or 6 authors via the
  `\AuthorsOne` … `\AuthorsSix` macros defined in its preamble. The author
  chunks are placed in equal-width boxes separated by `\hfill`, so names are
  distributed evenly across the full text width for any count.
- Layouts: 1–4 authors on one line; **5 authors as 3 on the first line and
  2 on the second line, centred in the gaps of the 3**; 6 authors as two
  aligned lines of 3.
- Keep exactly ONE active `\author{...}` block matching the paper's author
  count (the others stay commented out). Do not replace it with
  `\IEEEauthorblockN`/`\and` blocks, which cluster names unevenly.
- Each macro argument is one author chunk: first line = author name;
  optional following lines = affiliation, e.g.
  `{Jane Doe\\{\footnotesize\textit{Dept. of CSE, Institute, City}}}`.
- Use the author names given in the idea file, in the given order.
