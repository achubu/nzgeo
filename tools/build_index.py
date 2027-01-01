import json,glob,re,collections,sys
def norm(s):
    s=s.lower().replace('_','-')
    s=re.sub(r'-?(rgba?i?|rgbnir|cog|webp|lzw).*$','',s)
    return re.sub(r'(\d)-(\d)m$',r'\1.\2m',s)
nt=lambda t:re.sub(r'\W+',' ',(t or '').lower()).strip()
S={};ST={}
for f in glob.glob('imagery/stac/**/collection.json',recursive=True):
    c=json.load(open(f))
    if 'near-infrared' in c['linz:geospatial_category']: continue
    c['_slug']=c['linz:slug']; S[norm(c['linz:slug'])]=c; ST[nt(c['title'])]=c
L={}
for f in glob.glob('basemaps-config/config/tileset/**/*.json',recursive=True):
    if re.search('elevation|hillshade|shade|charts|topo|health',f): continue
    d=json.load(open(f))
    if d.get('type')!='raster' or d.get('category') in('Elevation','Charts'): continue
    for l in d['layers']:
        s=l.get('3857')
        if not s or not s.endswith('/'): continue
        p=s.rstrip('/').split('/'); L[p[-1]]=(p[-2],l.get('title') or d.get('title'),d.get('category'))
# keep latest id per slug
by={}
for i,(sl,t,c) in sorted(L.items()): by[norm(sl)]=(i,sl,t,c)
used=set();un=[];out=[]
for n,(i,sl,t,c) in by.items():
    st=S.get(n) or ST.get(nt(t))
    if st: used.add(st['_slug']); out.append((i,sl,t,c,st))
    else: un.append((i,sl,t,c))
miss=[c for c in S.values() if c['_slug'] not in used]
if __name__=='__main__':
    print(len(L),len(by),'matched',len(out),'unmatched layers',len(un),'stac without layer',len(miss))
    for u in un: print('U',u[1],'|',u[2],'|',u[3])
    for m in miss: print('M',m['_slug'],'|',m['title'],'|',m['linz:geospatial_category'])
