import re, difflib
HEAD = re.compile(r'^#{1,4} .*Weconomics.*$', re.M)
def strip(s):
    """Убрать вставки Weconomics: раздел с заголовком до следующего заголовка/«Схема проверки»,
    абзац, начинающийся с **…Weconomics.**"""
    out = s
    while True:
        m = HEAD.search(out)
        if not m:
            break
        rest = out[m.end():]
        n = re.search(r'^(#{1,4} |Схема проверки)', rest, re.M)
        end = m.end() + (n.start() if n else len(rest))
        out = out[:m.start()] + out[end:]
    paras = re.split(r'\n\s*\n', out)
    paras = [p for p in paras if not re.match(r'\s*(?:[а-я]\)\s*)?\*\*[^*]*Weconomics[^*]*\*\*', p)]
    out = '\n\n'.join(paras)
    return re.sub(r'\n{3,}', '\n\n', out).strip()
def norm(s):
    return re.sub(r'[\s$\\{}]+', '', s or '').replace('­', '')
def sim(a, b):
    return difflib.SequenceMatcher(None, norm(a), norm(b), autojunk=False).ratio()
