#!/usr/bin/env python3
"""Classify buttons by purpose (label), not position. Usage: classify.py [--write]"""
import re, sys, pathlib, json, collections
ROOT = pathlib.Path(__file__).resolve().parents[2] / 'app' / 'templates'
WRITE = '--write' in sys.argv
DESTR = re.compile(r'^(delete|remove|void|retire|reject|decline|discard|clear all|archive)\b', re.I)
PLAIN = re.compile(r'^(←\s*|&larr;\s*)?(back|cancel|close|skip|not now)\b', re.I)
PRIM = re.compile(r'^(save|add|create|update|submit|send|confirm|sign in|generate|record|start|apply|calculate|continue|approve|finish|upload|log in|set up|mark delivered|mark reviewed|create the|use this)\b', re.I)
tag_re = re.compile(r'<(button|a)\b([^>]*?)>(.*?)</\1>', re.S|re.I)
reg = []
def in_td(text, pos):
    return text.rfind('<td', 0, pos) > text.rfind('</td', 0, pos)
def classify(kind, attrs, label, intd):
    cm = re.search(r'class="([^"]*)"', attrs)
    classes = cm.group(1).split() if cm else []
    if kind == 'a':
        if not cm or not set(classes) <= {'button', 'button-link'}: return None
    else:
        if classes and set(classes) != {'button'}: return None
    if '{{' in label or '{%' in label or '<' in label: return 'skip-dynamic'
    lab = re.sub(r'\s+', ' ', label).strip()
    if DESTR.match(lab): return 'button-destructive'
    if PLAIN.match(lab): return 'button-plain'
    if kind == 'button' and not intd and re.search(r'type="submit"|^(?!.*type=)', attrs) and PRIM.match(lab): return 'button-primary'
    return 'default'
counts = collections.Counter()
for p in sorted(ROOT.rglob('*.html')):
    s = p.read_text(); out = []; last = 0; changed = False
    for m in tag_re.finditer(s):
        kind = m.group(1).lower(); attrs = m.group(2); label = m.group(3)
        if kind == 'a' and 'button' not in attrs: continue
        r = classify(kind, attrs, label, in_td(s, m.start()))
        if r is None: counts['other-class'] += 1; continue
        counts[r] += 1
        lab = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', label)).strip()[:50]
        reg.append((str(p.relative_to(ROOT)), kind, lab, r))
        if r in ('skip-dynamic', 'default'): continue
        cm = re.search(r'class="([^"]*)"', attrs)
        if cm:
            new_attrs = attrs.replace(cm.group(0), f'class="{cm.group(1)} {r}"')
        else:
            new_attrs = attrs.rstrip() + f' class="{r}"' if not attrs.endswith('/') else attrs
            new_attrs = (' ' + new_attrs.lstrip()) if not new_attrs.startswith(' ') else new_attrs
        full = f'<{m.group(1)}{new_attrs}>{label}</{m.group(1)}>'
        out.append(s[last:m.start()]); out.append(full); last = m.end(); changed = True
    if changed and WRITE:
        out.append(s[last:]); p.write_text(''.join(out))
print(dict(counts))
json.dump(reg, open('/tmp/button_register.json','w'), indent=0)
