"""Index all tracked files in the user's checkout. No source text or secrets in the manifest."""

import csv, hashlib, json, re, subprocess
from pathlib import Path
from collections import Counter, defaultdict

root = Path(__file__).resolve().parents[1]
repo = root.parents[2] / 'reference' / 'dsh-Go'
target = root / 'docs' / 'dsh-source'
target.mkdir(parents=True, exist_ok=True)


def git(*args):
    return subprocess.check_output(['git', '-C', repo, *args])


paths = git('ls-files', '-z').decode().strip('\0').split('\0')
groups = defaultdict(Counter)
seen = Counter()
lines = Counter()
code = set(
    "dart ts js kt mjs cjs c cc cpp h hpp go rs py sh bash kts java swift ets diff patch vue html tsx jsx mm m css lua ps1 rb scala proto pl cmake gradle s sql".split()
)
keys = [
    'agent',
    'harness',
    'prompt',
    'tool',
    'approval',
    'permission',
    'session',
    'memory',
    'skill',
    'transcript',
    'subprocess',
    'shell',
    'bash',
    'spawn',
    'stdout',
    'stderr',
    'exitCode',
    'mcp',
    'inbox',
    'checkpoint',
    'compact',
    'steer',
    'cancel',
    'sandbox',
    'writeFile',
    'terminal',
    'replay',
    'model',
    'bridge',
    'workspace',
    'provider',
    'plugin',
    'runtime',
]
rx = re.compile(r'\b(' + '|'.join(keys) + r')\b', re.I)
symbols = re.compile(
    r'(?m)^\s*(?:export |abstract |public |private |internal |override |final |async |sealed |data |static )*(?:enum|class|interface|function|struct|fun|type|def|mixin|extension|trait|actor|object)\s+([A-Za-z_$][A-Za-z0-9_$]*)'
)
with (target / 'inventory.tsv').open('w', encoding='utf-8-sig', newline='') as f:
    w = csv.writer(f, delimiter='\t')
    w.writerow(
        (
            'path',
            'category',
            'bytes',
            'lines',
            'sha256',
            'top-level symbols (first 12)',
            'framework keywords',
        )
    )
    for name in paths:
        p = repo / name
        if p.is_symlink():
            blob = p.readlink().as_posix().encode()
        elif not p.is_file():
            raise RuntimeError(name)
        else:
            blob = p.read_bytes()
        ext = p.suffix.lower().lstrip('.')
        try:
            text = blob.decode("utf-8-sig") if b'\0' not in blob else None
        except UnicodeDecodeError:
            text = None
        if text is None:
            kind = 'binary'
            n = 0
            syms = []
            tags = []
        else:
            n = text.count('\n') + int(bool(text) and not text.endswith('\n'))
            kind = (
                'code'
                if ext in code
                or p.name in {'Makefile', 'Dockerfile', 'CMakeLists.txt'}
                or text.startswith('#!')
                else 'data_or_docs'
            )
            if kind == 'code' and re.search(
                r'(^|/)(test[s]?|integration_test|__tests__|testdata)/|_test\.|\.test\.|\.spec\.',
                name,
            ):
                kind = 'test'
            elif kind == 'code' and re.search(
                r'/gen/|\.g\.dart$|\.freezed\.dart$|/generated/|^sdk/plugin-kit/types/', name
            ):
                kind = 'generated'
            syms = list(dict.fromkeys(symbols.findall(text)))[:12] if kind == 'code' else []
            tags = sorted(set(x.lower() for x in rx.findall(text)))
        w.writerow(
            [
                name,
                kind,
                len(blob),
                n,
                hashlib.sha256(blob).hexdigest(),
                ','.join(syms),
                ','.join(tags),
            ]
        )
        seen[kind] += 1
        lines[kind] += n
        group = (
            '/'.join(name.split('/')[:2])
            if name.count('/') >= 2
            else name.split('/')[0]
            if '/' in name
            else '(root)'
        )
        groups[group][kind] += 1
        groups[group]['lines'] += n
out = dict(
    revision=git("rev-parse", "HEAD").decode().strip(),
    files=len(paths),
    counts=dict(seen),
    lines=dict(lines),
    modules=dict(groups),
)
(target / 'modules.json').write_text(json.dumps(out, indent=2, ensure_ascii=False) + '\n', 'utf-8')
print(out['revision'], out['files'], seen, lines)
for name in sorted(groups):
    if groups[name]['code'] > 30:
        print(name, dict(groups[name]))
