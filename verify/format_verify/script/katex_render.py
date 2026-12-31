import os
import sys
from pathlib import Path

for _c in [Path(__file__).resolve(), *Path(__file__).resolve().parents]:
    if (_c / "SKILL.md").exists():
        _ROOT = str(_c)
        break
else:
    _ROOT = str(Path(__file__).resolve().parents[2])
for _p in (_ROOT, os.path.join(_ROOT, "lib")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import lib.boot as _boot
_boot.setup()

import os, sys

import os
import subprocess


def _find_node():
    import shutil as _s
    return _s.which('node')


def _find_node_modules():
    # canonical: skill ROOT node_modules only (self-contained, preferred)
    cand = os.path.normpath(os.path.join(_ROOT, 'node_modules'))
    return cand if os.path.isdir(cand) else None


def _install_katex():
    """npm install katex into skill ROOT node_modules. Returns True on success."""
    import shutil as _s
    npm = _s.which('npm')
    if not npm:
        return False
    try:
        r = subprocess.run([npm, 'install', 'katex', '--no-save', '--no-audit',
                            '--no-fund'],
                           cwd=_ROOT, capture_output=True, text=True,
                           encoding='utf-8', timeout=600)
    except Exception:
        return False
    return r.returncode == 0 and _find_node_modules() is not None


def run_render_check(md_file):
    """Render a Markdown path or open text stream. Only confirmed success returns []."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    # katex_validate.js lives at the skill ROOT (parent of format/), not in
    # format/ — search both so the real render check is found either way.
    js_cands = [
        os.path.join(script_dir, 'katex_validate.js'),
        os.path.normpath(os.path.join(script_dir, '..', 'katex_validate.js')),
    ]
    js = next((c for c in js_cands if os.path.exists(c)), None)
    if not js:
        return ['[render] katex_validate.js missing — genuine LaTeX syntax '
                'errors NOT checked (heuristic-only fallback)']
    node = _find_node()
    if not node:
        return ['[render] node not found — genuine LaTeX syntax errors NOT '
                'checked (heuristic-only fallback)']
    nm = _find_node_modules()
    if not nm:
        if _install_katex():
            nm = _find_node_modules()
        else:
            return ['[render] katex node_modules missing at skill root and '
                    'auto-install failed — run: npm install katex --no-save '
                    '--no-audit --no-fund in the skill root — genuine LaTeX '
                    'syntax errors NOT checked (heuristic-only fallback)']
    env = dict(os.environ)
    env['NODE_PATH'] = nm
    try:
        source = md_file.read() if hasattr(md_file, "read") else None
        r = subprocess.run([node, js, '-' if source is not None else md_file],
                           input=source, capture_output=True, text=True,
                           encoding='utf-8', env=env, timeout=180)
    except Exception as e:
        return [f'[render] failed to run node: {e}']
    if r.returncode == 0 and r.stdout.strip() == 'KATEX RENDER OK' and not r.stderr.strip():
        return []
    errors = [line for line in (r.stdout + '\n' + r.stderr).splitlines()
              if line.strip() and not line.startswith('KATEX RENDER')]
    return errors or [f'[render] no confirmed KaTeX result (exit {r.returncode})']
