"""Cross-check specific portfolio entries with the original indicator implementation."""
import replay as r
from fetch import DB
from datetime import datetime
import math
s=r.pd.read_csv(r.BASE/'signals.csv')
d=r.pd.read_csv(r.BASE/'trades.csv')
z=r.pd.read_csv(r.BASE/'summary.csv')
for tf in ['both','15m','5m']:
    a,b=[d.loc[d.scenario==tf+'_'+suffix].drop(columns='scenario').reset_index(drop=True) for suffix in ['pair','triple']]
    r.pd.testing.assert_frame_equal(a,b)
    for row in z[z.scenario.str.startswith(tf)].itertuples():
        assert math.isclose(a.pnl.sum(),row.net,abs_tol=1e-8)
        assert math.isclose(row.net,row.closed_net+row.open_net,abs_tol=1e-8)
print('All six runs reconcile. Baseline and triple trades identical in each pair.')
c=r.sqlite3.connect(f'file:{DB}?mode=ro',uri=True,timeout=15)
samples=[]
for sym,tf,stamp,direction in c.execute("select symbol,timeframe,candle_ts,direction from hull_signal_log where status='OPENED' order by candle_ts"):
    t=round(datetime.fromisoformat(stamp).timestamp())
    if not r.START<=t<r.END:continue
    minutes=int(tf[:-1])
    i=300+(t-r.START)//(minutes*60)
    window=r.getdata(sym,minutes).iloc[i-299:i].copy()
    window['close_time']=window.time*1000+minutes*60000-1
    sig=r.ha.indicator_signals(window)
    st=r.ha.live_indicators(window,sig,r.cfg)
    side='UP' if direction=='LONG' else 'DOWN'
    assert st['hull_direction']==side and bool(sig.iloc[-1]['confirmed_buy' if direction=='LONG' else 'confirmed_sell'])
    samples.append((r.dt(t),sym,tf,direction,st['st_direction'],st['st_direction']==side))
print(samples)
r.pd.DataFrame(samples, columns=['signal_time','symbol','interval','direction','supertrend','passes_st']).to_csv(r.BASE/'paper_check.csv',index=False)
c.close()
