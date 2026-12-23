# PlotterSlicer Coding Style & Architecture Mandate

All current and future code in PlotterSlicer must follow these rules:

## 1. Strict ASCII / Keyboard-Only Characters
- Every character in code and comments must be typeable on a standard US QWERTY keyboard.
- Use ONLY straight double quotes (`"`) and straight single quotes (`'`).
- Never use Unicode math symbols, smart quotes, emojis, or em-dashes in code or comments (use `approx`, `<=`, `!=`, `->`, `--`).

## 2. Modular OOP & No "Mariana Trench" Nesting
- Split logical components into separate, focused files inside `src/` (e.g., separate files for line-art extraction, colour clustering, shading/hatching, calibration tests, UI panels). Never dump unrelated logic into one giant file.
- Keep nesting shallow (max 2 to 3 levels) using early returns, guard clauses, and small focused helper functions/methods.
- Use Python `abc.ABC` base classes where multiple strategies share state or behaviour (e.g., shading modes, calibration tests), and let concrete subclasses override the specific behaviour.
- Separate core domain/algorithmic classes from runner/manager/UI wiring classes.
- Use lightweight `@dataclass` or `NamedTuple` structs to bundle data cleanly instead of boilerplate getter/setter classes.

## 3. Human Commenting Style
- No robotic docstring bloat: do NOT put verbose `Args:` / `Returns:` blocks on every method, and never state the obvious.
- Author header: use `# @author Alexey Ivanov` at the top of project files (no student IDs, since this repo is GPLv3). In `main.py`, include a short plain-English note explaining how the app boots and runs.
- Keep inline comments brief, practical, and grounded in what the block actually does.
- Use simple ASCII section dividers in entry/driver files (e.g., `# ---- Basic config ----` and `# ---------- MAIN ----------`).
- Keep console/log messages casual and hands-on.

## 4. Syntax & Formatting Habits
- Vertically align `=` signs in `__init__` or config blocks when assigning 3+ fields in a row.
- Keep simple guard clauses and swaps compact on single lines (e.g., `if not pts: return []`, `a, b = b, a`).
- Prefer the Python standard library over unnecessary extra dependencies unless actually needed.
