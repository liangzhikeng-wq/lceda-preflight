import json, sys, collections

def parse(path):
    docs = []
    cur = None
    for ln in open(path, encoding='utf8'):
        ln = ln.rstrip('\n')
        if not ln:
            continue
        head, _, rest = ln.partition('||')
        body = rest[:-1] if rest.endswith('|') else rest
        h = json.loads(head)
        b = json.loads(body) if body else {}
        if h['type'] == 'DOCHEAD':
            cur = {'head': b, 'recs': []}
            docs.append(cur)
        else:
            cur['recs'].append((h, b))
    return docs

if __name__ == '__main__':
    docs = parse(sys.argv[1])
    print(len(docs), 'docs')
    c = collections.Counter(d['head'].get('docType') for d in docs)
    print(c)
    page = [d for d in docs if d['head'].get('docType') == 'SCH_PAGE']
    print('page docs', len(page))
    for d in page:
        cc = collections.Counter(h['type'] for h, b in d['recs'])
        print(cc)
        shown = collections.Counter()
        for h, b in d['recs']:
            if shown[h['type']] < 2 and h['type'] in ('COMPONENT', 'WIRE', 'LINE', 'PIN', 'NETLABEL', 'OBJ'):
                shown[h['type']] += 1
                print(h, json.dumps(b, ensure_ascii=False)[:500])
        keys = collections.Counter(b.get('key') for h, b in d['recs'] if h['type'] == 'ATTR')
        print(keys.most_common(40))
