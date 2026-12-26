import json,os,unicodedata,sys
root='/srv/weconomics/olymp_transfer/pkg_v9_prod'; m=root+'/media'
want={json.loads(l)['file'] for l in open(root+'/files.jsonl',encoding='utf-8')}-{'',None}
have={os.path.relpath(os.path.join(d,f),m) for d,_,fs in os.walk(m) for f in fs}
def forms(n):
    yield n
    try: yield n.encode('cp437').decode('utf-8')
    except UnicodeError: pass
idx={unicodedata.normalize('NFC',g):h for h in have for g in forms(h)}
miss=want-have; ren=[(idx.get(unicodedata.normalize('NFC',w)),w) for w in miss]
print('want',len(want),'have',len(have),'miss',len(miss),'unresolved',sum(a is None for a,_ in ren),[w for a,w in ren if a is None][:3])
if '--apply' in sys.argv and all(a for a,_ in ren):
    for a,w in ren: os.makedirs(os.path.dirname(m+'/'+w),exist_ok=True); os.link(m+'/'+a,m+'/'+w)
    print('linked',len(ren))
