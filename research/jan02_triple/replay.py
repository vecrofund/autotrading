"""Intraday closed-bar counterfactual. Run under current/.venv after fetch.py, lots.py and snapshot.py."""
import sys,os,math,json,gzip,logging,sqlite3
from collections import defaultdict, Counter
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pandas as pd
from fetch import ROOT,DATA,BASE,START,END
sys.path.insert(0,str(ROOT/'current'))
os.environ['AI_ENABLED']='false'
import hull_alpha_strategy as ha, indicators, strategy_forward as sf, ai_paper_trader as bot
import trade_intelligence as ti
logging.disable(logging.WARNING)
cfg=json.loads((BASE/'config.json').read_text())
initial=json.loads((BASE/'account.json').read_text())['equity']
lots=json.loads((BASE/'lots.json').read_text())
mtf=json.loads(gzip.decompress((BASE/'mtf.json.gz').read_bytes()))
symbols=json.loads((BASE/'symbols.json').read_text())
tz=ZoneInfo('Europe/Vilnius')
def dt(t):return datetime.fromtimestamp(t,tz).strftime('%Y-%m-%d %H:%M')
def iso(t):return datetime.fromtimestamp(t,timezone.utc).isoformat()
def getdata(s,m):
    path=DATA/f'{s}_{m}.json.gz'
    d=pd.DataFrame(json.loads(gzip.decompress(path.read_bytes())),columns=['time','open','high','low','close','volume','turnover']).astype(float)
    d['time']=d.time.astype('int64')//1000
    assert len(d)==300+(END-START)//(m*60) and d.time.iat[300]==START and d.time.iat[-1]+m*60==END,(s,m,len(d))
    assert np.isfinite(d.values).all() and (d.low>0).all() and (d.time.diff().dropna()==m*60).all()
    return d

def batch_labels(a):
    """Vectorize the 299-bar reinitialization of AT at each close (not a continuous all-day series)."""
    assert cfg['hull_alpha_period']==60 and cfg['hull_alpha_multiplier']==2
    # a[market, time, high/low/close/volume]
    h,l,c,v=a.transpose(2,0,1)
    typ=(h+l+c)/3
    prev=np.roll(c,1,axis=1)
    tr=np.maximum.reduce([h-l,abs(h-prev),abs(l-prev)])
    money=typ*v*np.sign(typ-np.roll(typ,1,axis=1))
    # Sum of 60 True Ranges and signed money flows. In each window only the
    # first ATR/MFI needs a new first-bar value as previous close is unavailable.
    def roll(x):
        cs=np.cumsum(x,axis=1)
        return cs[:,60:]-cs[:,:-60]
    def windows(x):
        return np.lib.stride_tricks.sliding_window_view(x,240,axis=1)
    flow=windows(roll(money))
    width=windows(roll(tr)/30)
    upper=windows(h[:,60:])+width
    lower=windows(l[:,60:])-width
    bullish=flow>=0
    # bars 1..299 through n-299..n-1 are the windows for closes 00:00..21:15.
    first=slice(1,1+flow.shape[1])
    correction=(h[:,first]-l[:,first]-tr[:,first])/30
    lower[:,:,0]-=correction
    upper[:,:,0]+=correction
    bullish[:,:,0]=flow[:,:,0]-money[:,first]>=0
    # Use false (undefined MFI) if all 60 typical prices were identical.
    if np.any(flow==0):
        absflow=windows(roll(abs(money)))
        bullish &= absflow>0
        bullish[:,:,0] &= (absflow[:,:,0]-abs(money[:,first]))>0
    alpha=np.empty_like(lower)
    last=0.
    for j in range(240):
        last=np.where(bullish[:,:,j],np.maximum(lower[:,:,j],last),np.minimum(upper[:,:,j],last))
        alpha[:,:,j]=last
    # At the confirmation candle, use the label on the previous bar.
    diff=alpha[:,:,2:-1]-alpha[:,:,:-3]
    buy=(diff[:,:,1:]>0)&(diff[:,:,:-1]<=0)
    sell=(diff[:,:,1:]<0)&(diff[:,:,:-1]>=0)
    ids=np.arange(1,buy.shape[2])
    oldbuy=np.max(buy[:,:,:-1]*ids,axis=2)
    oldsell=np.max(sell[:,:,:-1]*ids,axis=2)
    return np.where(buy[:,:,-1]&(oldbuy>0)&(oldsell>oldbuy+1),1,
                    np.where(sell[:,:,-1]&(oldsell>0)&(oldbuy>oldsell+1),-1,0))

def trend(series):
    c=pd.Series(series[-299:],dtype=float)
    if len(c)<200:return 0
    ema=lambda s,n:s.ewm(span=n,adjust=False).mean()
    macd=ema(c,12)-ema(c,26)
    a,b=c.iat[-1],ema(c,50).iat[-1]
    fast,hist=ema(c,20).iat[-1],(macd-ema(macd,9)).iat[-1]
    if a>b and fast>b and hist>0:return 1
    if a<b and fast<b and hist<0:return -1
    return 0

def confirmation(sym,t):
    d=markets[sym,15]
    last=d[d.time+900<=t]
    values=[trend(last.close.to_numpy())]
    for name,step in [('1h',3600),('4h',14400)]:
        prices=dict(mtf[sym][name])
        for ts,cl in zip(last.time,last.close):
            if (ts+900)%step==0:prices[ts+900]=cl
        end=t//step*step
        rows=[]
        for i in range(299):
            x=end-i*step
            if x not in prices:break
            rows.append(prices[x])
        values.append(trend(rows[::-1]) if len(rows)>=204 else 0)
    return values

def calc(names,check=False):
    candidates=[]
    verified=0
    for m in (15,5):
        seq=60*m
        for start in range(0,len(names),12):
            group=names[start:start+12]
            data=[markets[s,m] for s in group]
            labels=batch_labels(np.stack([d[['high','low','close','volume']].to_numpy() for d in data]))
            for s,d,lab in zip(group,data,labels):
                h=ha.hull_ma(d.close,cfg['hull_hma_length'],cfg['hull_hma_multiplier'])
                hull=np.sign(h-h.shift(2)).to_numpy()
                tr=pd.concat([d.high-d.low,(d.high-d.close.shift()).abs(),(d.low-d.close.shift()).abs()],axis=1).max(axis=1)
                atr=tr.rolling(60).mean() if m==15 else tr.ewm(alpha=1/14,adjust=False).mean()
                d['atr']=atr
                if check and (start==0 or s in ('NEARUSDT','XRPUSDT','ADAUSDT')):
                    for j in sorted(set([0,len(lab)//2,len(lab)-1]+list(np.flatnonzero(lab)))):
                        row=ha.indicator_signals(d.iloc[j+1:j+300]).iloc[-1]
                        exact=int(row.confirmed_buy)-int(row.confirmed_sell)
                        assert lab[j]==exact,(s,m,j,exact,lab[j])
                        verified+=1
                for j in np.flatnonzero(lab[:-1]):
                    i=int(j)+299
                    t=START+int(j)*seq
                    direction=int(lab[j])
                    window=d.iloc[i-298:i+1]
                    st=indicators.configured_supertrend(window,cfg)[-1]
                    if check:
                        last=ha.indicator_signals(window).iloc[-1]
                        assert direction==int(last.confirmed_buy)-int(last.confirmed_sell),(s,m,j)
                        assert int(last.hull_up)-int(last.hull_down)==hull[i],(s,m,j)
                        verified+=1
                    st_dir=1 if st['direction']=='UP' else -1
                    h_ok=direction==hull[i]
                    mtf_ok=True
                    if m==5 and cfg['hull_5m_require_mtf_alignment'] and h_ok:
                        mtf_ok=all(side==direction for side in confirmation(s,t))
                    price=d.open.iat[i+1]
                    gap_ok=m!=5 or abs(price-d.close.iat[i])<=cfg['hull_5m_max_entry_gap_atr']*atr.iat[i]
                    stop_ok=0<atr.iat[i]*cfg['hull_stop_atr']<=price*(1+direction*cfg['hull_slippage'])*cfg['hull_max_stop_price_pct']/100
                    tot=float(d.turnover.iloc[i+1-86400//seq:i+1].sum())
                    candidates.append(dict(time=t,local=dt(t),symbol=s,tf=m,side=direction,price=price,atr=atr.iat[i],
                        turnover=tot,hull=bool(h_ok),mtf=mtf_ok,gap=bool(gap_ok),stop_ok=bool(stop_ok),st=st_dir==direction,
                        eligible=bool(h_ok and mtf_ok and gap_ok and stop_ok)))
    print('independently verified windows:',verified,flush=True)
    return sorted(candidates,key=lambda x:(x['time'],x['tf'],-x['turnover'],x['symbol']))

markets={}
def prepare(names):
    for s in names:
        for tf in [5,15]:
            markets[s,tf]=getdata(s,tf)

if __name__=='__main__' and 'sample' in sys.argv:
    prepare(symbols[:12])
    rows=calc(symbols[:12],True)
    print(len(rows),Counter((x['tf'],x['st']) for x in rows if x['eligible']))
    sys.exit()

class Clock(datetime):
    at=START
    @classmethod
    def now(cls,tz=None):
        return cls.fromtimestamp(cls.at,tz)

fee=cfg['hull_fee_rate']
slip=cfg['hull_slippage']
key={5:sf.HULL_ALPHA_5M_KEY,15:sf.HULL_ALPHA_15M_KEY}

def position(s,t,minutes=5):
    return 299+(t-START)//(minutes*60)

def attempt(con,event,active,eq):
    s,m,sgn,t=(event[k] for k in ('symbol','tf','side','time'))
    side='LONG' if sgn==1 else 'SHORT'
    if s in active:return 'already open'
    cool=con.execute('select cooldown_until from entry_cooldowns where symbol=?',(s,)).fetchone()
    if cool and cool[0]>iso(t):return 'cooldown'
    reason=bot._hull_main_capacity_reason(con,key[m],cfg)
    if reason:return 'capacity'
    fill=event['price']*(1+sgn*slip)
    margin_pct=cfg[f'hull_{m}m_margin_pct']
    lev=cfg[f'hull_{m}m_leverage']
    dist=event['atr']*cfg['hull_stop_atr']
    stop=fill-sgn*dist
    target=sf._fixed_roi_target_price(fill,side,lev,fee,slip,cfg['hull_15m_tp_roi_pct']) if m==15 else fill+sgn*cfg['hull_5m_target_r']*dist
    rules=lots[s]
    qty=bot.round_quantity_down_to_step(eq*margin_pct/100*lev/fill,rules['qtyStep'])
    if (qty<float(rules['minOrderQty']) or qty*fill<float(rules['minNotionalValue']) or
        qty>float(rules['maxMktOrderQty']) or lev>float(rules['maxLev'])):return 'lot'
    margin=qty*fill/lev
    entry_fee=qty*fill*fee
    # Feed the production portfolio gate only the 80 completed 15m candles it can see.
    for sym in [s,*active]:
        con.execute('delete from market_candles where symbol=?',(sym,))
        j=position(sym,t,15)
        cl=markets[sym,15].close.iloc[j-79:j+1]
        con.executemany('insert into market_candles(symbol,candle_ts,close) values(?,?,?)',[(sym,str(i),float(v)) for i,v in enumerate(cl)])
    risk=ti.portfolio_risk_gate(con,s,side,qty,fill,stop,eq,bot.MAX_PORTFOLIO_STOP_RISK_PCT)
    if not risk[0]:return 'risk'
    con.execute('update portfolio set cash=cash-? where id=1',(margin+entry_fee,))
    con.execute("""INSERT OR REPLACE INTO state(symbol,cash,qty,entry,stop,target,margin,leverage,entry_fee,direction,
      initial_stop,entry_ts,strategy_source,strategy_timeframe,initial_qty,initial_margin,exit_peak_price,exit_trough_price)
      VALUES (?,0,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
      (s,qty,fill,stop,target,margin,lev,entry_fee,side,stop,iso(t),key[m],f'{m}m',qty,margin,fill,fill))
    active[s]=m
    return 'entered'

def price(s,t):
    return float(markets[s,5].close.iat[position(s,t)])

def run(events,tf,three,reverse=False,save=True):
    label=('both' if not tf else str(tf)+'m')+('_triple' if three else '_pair')
    selected=[e for e in events if e['eligible'] and (not tf or e['tf']==tf) and (not three or e['st'])]
    bytime=defaultdict(list)
    for e in selected:bytime[e['time']].append(e)
    con=bot.db()
    assert con.execute("pragma database_list").fetchone()[2]==''
    active={}
    stages=Counter()
    curve=[]
    for t in range(START,END+1,300):
        Clock.at=t
        for s,m in list(active.items()):
            if (t-START)%(m*60):continue
            row=markets[s,m].iloc[position(s,t,m)]
            closed=bot._manage_hull_main_position(con,key[m],s,iso(t),row,float(row.atr),cfg)
            if closed:del active[s]
        for e in (reversed(bytime[t]) if reverse else bytime[t]):
            eq=bot.portfolio_equity(con,{s:price(s,t) for s in active},require_quotes=True)
            result=attempt(con,e,active,eq)
            stages[result]+=1
            if save:e[label]=result
        eq=bot.portfolio_equity(con,{s:price(s,t)*(1-slip if con.execute('select direction from state where symbol=?',(s,)).fetchone()[0]=='LONG' else 1+slip) for s in active},require_quotes=True)
        curve.append((dt(t),eq))
    for s in active:
        bot.close_position(con,s,price(s,END),'END_MARK')
    final=con.execute("select cash from portfolio where id=1").fetchone()[0]
    trades=[dict(r) for r in con.execute("select symbol,strategy_timeframe,direction,entry_ts,entry,exit_ts,exit,qty,margin,pnl,reason,entry_fee,exit_fee,partial_qty,exit_be_triggered from trades order by entry_ts")]
    con.close()
    assert abs(sum(r['pnl'] for r in trades)-(final-initial))<1e-6
    assert abs(curve[-1][1]-final)<1e-6
    for r in trades:
        for k in ['entry_ts','exit_ts']:r[k]=dt(datetime.fromisoformat(r[k]).timestamp())
        r['scenario']=label
    vals=np.array([initial]+[r[1] for r in curve])
    closed=[r['pnl'] for r in trades if r['reason']!='END_MARK']
    res=dict(scenario=label,signals=len(selected),entries=len(trades),closed=len(closed),
        wins=sum(x>1e-7 for x in closed),losses=sum(x< -1e-7 for x in closed),
        be=sum(abs(x)<=1e-7 for x in closed),open_end=len(active),closed_net=sum(closed),
        open_net=final-initial-sum(closed),net=final-initial,pct=100*(final/initial-1),
        max_dd_pct=100*(1-vals/np.maximum.accumulate(vals)).max(),fees=sum(r['entry_fee']+r['exit_fee'] for r in trades),
        final=final)
    if save:
        print(label,dict(stages),{k:round(v,5) for k,v in res.items() if k!='scenario'},flush=True)
        for t in trades:print('   ',t['symbol'],t['strategy_timeframe'],t['direction'],t['entry_ts'][-5:],t['exit_ts'][-5:],round(t['pnl'],4),t['reason'])
    return res,trades,curve

def main(names):
    prepare(names)
    events=calc(names,True)
    result=[];trades=[];curves={}
    with patch.object(bot,'DB_PATH',':memory:'),patch.object(bot,'SYMBOLS',[]),patch.object(bot,'START_BALANCE',initial),patch.object(bot,'datetime',Clock),patch.object(sf,'load_config',return_value=cfg):
        for tf in [0,5,15]:
            for triple in [False,True]:
                res,rows,curve=run(events,tf,triple)
                res['skip_midnight_net']=run([e for e in events if e['time']>START],tf,triple,save=False)[0]['net']
                res['reverse_priority_net']=run(events,tf,triple,reverse=True,save=False)[0]['net']
                result.append(res)
                trades.extend(rows)
                curves[res['scenario']]=dict(curve)
    pd.DataFrame(events).to_csv(BASE/'signals.csv',index=False)
    pd.DataFrame(trades).to_csv(BASE/'trades.csv',index=False)
    pd.DataFrame(result).to_csv(BASE/'summary.csv',index=False)
    pd.DataFrame(curves).to_csv(BASE/'curves.csv',index_label='time')
    print(pd.DataFrame(result).round(4).to_string(index=False),flush=True)

if __name__=='__main__':main(symbols)
