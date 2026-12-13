# Contributing to Paper Orchestra

Thank you for your interest in contributing to Paper Orchestra! This document
outlines how to report bugs, propose enhancements, and submit pull requests.

## Table of Contents

- [Getting Started](#getting-started)
- [Reporting Bugs](#reporting-bugs)
- [Proposing Enhancements](#proposing-enhancements)
- [Pull Request Process](#pull-request-process)
- [Coding Standards](#coding-standards)
- [Testing](#testing)
- [Documentation](#documentation)
- [Community](#community)

## Getting Started

1. Fork the repository on GitHub.
2. Clone your fork locally:

   ```bash
   git clone https://github.com/Vijayapardhu/PaperTuning.git
   cd PaperTuning
   ```

3. Create a Python virtual environment and install dependencies:

   ```bash
   conda create -n paper_orchestra python=3.11
   conda activate paper_orchestra
   pip install -r requirements.txt
   ```

4. Create a `.env` file from `.env.example` and add your API keys:

   ```bash
   cp .env.example .env
   ```

   Do not commit `.env` — it contains secret API keys.

## Reporting Bugs

Before filing a bug report, check the existing issues to see if it has already
been reported. When reporting a bug, include:

- A clear, descriptive title
- Steps to reproduce the behavior
- Expected vs. actual behavior
- Any error messages or stack traces (full console output)
- Your environment (OS, Python version, LaTeX distribution)
- The template used (CVPR 2025, ICLR 2025, IEEE Transactions)

## Proposing Enhancements

For feature requests or enhancements:

- Open a GitHub issue with the `enhancement` label
- Describe the proposed feature and its use case
- Explain why it is needed and how it fits the project scope
- If applicable, suggest an implementation approach

## Pull Request Process

1. Create a new branch from `main`:

   ```bash
   git checkout -b feature/your-feature-name
   ```

2. Make your changes. Keep them focused and minimal.

3. Run the test suite:

   ```bash
   python -m pytest tests/ -v
   ```

   or, if using plain asserts:

   ```bash
   python tests/test_plagiarism.py
   ```

4. Verify that all modified Python files compile:

   ```bash
   python -m py_compile utils/*.py methods/*.py methods/agents/*.py paper_writing_cli.py frontend/app.py
   ```

5. Commit your changes with a clear message:

   ```bash
   git commit -m "feat: describe your change"
   ```

6. Push to your fork and open a pull request against `main`.

7. In the PR description, explain:
   - What changed and why
   - How to test the change
   - Any related issues

All PRs are reviewed by maintainers. Be prepared to respond to review comments.

## Coding Standards

- Follow PEP 8 for Python code style.
- Use lowercase module and function names; `snake_case` for variables.
- Keep functions small and focused on one responsibility.
- All constants at the top of modules.
- Type hints are encouraged for public functions.
- Do not commit API keys or secrets. Use `.env` for local configuration.
- Generated outputs (PDFs, figures, `demo_logs/`) are gitignored — do not commit them.

## Testing

- The plagiarism module has tests in `tests/test_plagiarism.py` using plain asserts.
- Run tests before submitting a PR:

  ```bash
  python tests/test_plagiarism.py
  ```

- When adding new functionality, include tests that cover the new behavior.

## Documentation

- Update `README.md` when user-facing behavior changes.
- Keep docstrings and comments up to date.
- If you add a new LaTeX template, add it under `templates/` and update the
  template list in `README.md`.

## Community

- Follow the [Code of Conduct](CODE_OF_CONDUCT.md).
- Be respectful and constructive in issues and pull requests.
- Ask questions — we welcome contributors of all experience levels.

## License

By contributing to Paper Orchestra, you agree that your contributions will be
licensed under the Apache License 2.0 (see [LICENSE](LICENSE)).
