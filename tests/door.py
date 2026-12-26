# A stand-in for the program: the real server, with a list instead of downloads
import json,sys,time; from pathlib import Path; sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from app import server,links
log=open(sys.argv[1],'a',encoding='utf-8',buffering=1)
def d(data): u=links.clean(data.get('url')); log.write(f'{u} {json.dumps({**links.details(data),"quality":data.get("quality")})}\n'); return 'İndirme başladı (1080p)'
server.LocalServer('dogru-kod',d,lambda:None,port=int(sys.argv[3])); log.write('READY\n'); time.sleep(float(sys.argv[2]))
