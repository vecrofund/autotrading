"""Public Bybit Linear history for a fixed, closed-bar research window. No credentials."""
from pathlib import Path
import json,sqlite3,time,gzip,threading,concurrent.futures,requests,sys
from datetime import datetime
ROOT=Path(__file__).resolve().parents[2]
BASE=Path(__file__).parent
DATA=BASE/"bars"
DATA.mkdir(exist_ok=True)
DB=ROOT/'version/v5.10.7.3/paper_trading.sqlite3'
START=int(datetime.fromisoformat('2027-01-02T00:00:00+02:00').timestamp())
END=int(datetime.fromisoformat('2027-01-02T21:15:00+02:00').timestamp())
lock=threading.Lock()
last=0.
local=threading.local()
def get(symbol,interval):
    global last
    path=DATA/f'{symbol}_{interval}.json.gz'
    if path.exists():return
    if not hasattr(local,'session'):local.session=requests.Session()
    step=interval*60
    n=(END-START)//step + 300
    for attempt in range(5):
        with lock:
            time.sleep(max(0,last+.25-time.monotonic()))
            last=time.monotonic()
        try:
            resp=local.session.get('https://api.bybit.com/v5/market/kline',params=dict(
                category='linear',symbol=symbol,interval=interval,end=END*1000-1,limit=n),timeout=15)
            resp.raise_for_status()
            body=resp.json()
            assert body['retCode']==0 and body['result']['symbol']==symbol,body.get('retMsg')
            bars=sorted(body['result']['list'],key=lambda x:int(x[0]))
            assert bars and int(bars[-1][0])//1000==END//step*step-step,(symbol,bars[-1][0] if bars else 'empty')
            assert all(int(b[0])-int(a[0])==step*1000 for a,b in zip(bars,bars[1:])), 'gap'
            path.write_bytes(gzip.compress(json.dumps(bars).encode()))
            if len(bars)!=n: print('short',symbol,interval,len(bars),n,flush=True)
            return
        except Exception as e:
            if attempt==4:print('FAILED',symbol,interval,str(e)[:150],flush=True);return
            time.sleep(2**attempt)
if __name__=='__main__':
    with sqlite3.connect(f'file:{DB}?mode=ro',uri=True,timeout=20) as c:
        symbols=[r[0] for r in c.execute('select distinct symbol from hull_live_indicators order by 1')]
    (BASE/'symbols.json').write_text(json.dumps(symbols))
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        jobs=[pool.submit(get,s,m) for s in symbols for m in (5,15)]
        for i,j in enumerate(concurrent.futures.as_completed(jobs),1):
            j.result()
            if i%100==0 or i==len(jobs): print(i,len(jobs),flush=True)
