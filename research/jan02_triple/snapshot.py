from fetch import *
import collections
c=sqlite3.connect(f'file:{DB}?mode=ro',uri=True,timeout=25)
symbols=json.loads((BASE/'symbols.json').read_text())
out={}
for sym in symbols:
    out[sym]={}
    for tf,step in [('1h',3600),('4h',14400)]:
        out[sym][tf]=[[ts//1000+step,cl] for ts,cl in c.execute('SELECT candle_open_ms,close FROM market_mtf_candles WHERE symbol=? AND timeframe=? AND candle_open_ms<? ORDER BY 1',(sym,tf,END*1000))]
for tf in ['1h','4h']:
    print(tf,collections.Counter(out[s][tf][-1][0]//3600 for s in symbols).most_common(10))
(BASE/'mtf.json.gz').write_bytes(gzip.compress(json.dumps(out).encode()))
equity=c.execute("SELECT equity FROM decisions WHERE ts < '2027-01-01T22' and equity is not null ORDER BY ts DESC LIMIT 1").fetchone()[0]
(BASE/'account.json').write_text(json.dumps({'equity':equity}))
c.close()
sys.path.insert(0,str(ROOT/'current'))
import strategy_forward
(BASE/'config.json').write_text(json.dumps(strategy_forward.load_config(),indent=2))
