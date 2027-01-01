import sys,json
sys.path.insert(0,__import__('os').path.dirname(__file__))
from build_index import *
H={'tauranga-city_urban_2022_0.1m_RGB':'tauranga_2022_0.1m','wellington-city_urban_2021_0-075m_RGB':'wellington_2021_0.075m','upper-hutt_urban_2017_0-10m':'upper-hutt_2017_0.1m','chatham-islands_digital-globe_2014-2019_0-5m':'chatham-islands_2014-2019_0.42m','waikato_urban_2021_0-1m_RGB':'waikato_2021_0.1m','canterbury-mackenzie_rural_2021_0-3m_RGB':'mackenzie_2021_0.3m','canterbury_rural_2019_0-3m_RGB':'canterbury_2019_0.3m','canterbury-waitaki_rural_2021_0-3m_RGB':'waitaki_2021_0.3m','north-island_2023_10m':'north-island_20230220_10m','north-island-pre-cyclone-gabrielle_2022_10m':'north-island_20221122_10m','nz-nearshore-islands_satellite_2010-2021_0-5m_RGB':'nearshore-islands_2010-2021_0.5m'}
bs={c['_slug']:c for c in miss}
import datetime
def loc(s): # UTC -> NZ calendar date
    d=datetime.datetime.fromisoformat(s.replace('Z','+00:00'))
    from zoneinfo import ZoneInfo
    return d.astimezone(ZoneInfo('Pacific/Auckland')).date().isoformat()
R=[];left=[]
for i,sl,t,c in un:
    if sl in H: out.append((i,sl,t,c,bs.pop(H[sl])))
    elif sl=='northland_2003_0.75m': R.append([i,t,'2003-01-01','2003-12-31',.75,[172.4,-36.5,175.0,-34.3],'r','',1])
    elif sl.startswith('new_zealand_sentinel'): R.append([i,t,'2019-01-01','2020-12-31',10,[166,-47.6,179,-34],'s','',1])
    else: left.append(sl)
K={'scanned-aerial-photos':'h','urban-aerial-photos':'u','rural-aerial-photos':'r','satellite-imagery':'s'}
for i,sl,t,c,st in out:
    iv=st['extent']['temporal']['interval']; a=min(x[0] for x in iv if x[0]); b=max(x[1] for x in iv if x[1])
    bb=st['extent']['spatial']['bbox']
    bb=[bb[0][0],bb[0][1],bb[0][2],bb[0][3]]
    lic=', '.join(p['name'] for p in st['providers'] if 'licensor' in p['roles'])
    R.append([i,st['title'],loc(a),loc(b),st['gsd'],[round(x,4) for x in bb],K.get(st['linz:geospatial_category'],'r'),lic,0])
for r in R: # LINZ's metadata has the wrong year for this one
    if 'Cyclone Gabrielle 10m' in r[1] and 'Pre' not in r[1]: r[2],r[3]='2023-02-18','2023-02-21'
R.sort(key=lambda r:(r[2],r[3]))
json.dump(R,open('surveys.json','w'),separators=(',',':'),ensure_ascii=False)
print(len(R),'left',left,'miss',list(bs)); print(min(r[2] for r in R),max(r[3] for r in R))
