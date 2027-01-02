from fetch import BASE,requests,time,json
lots={}
cursor=''
for _ in range(10):
    page=requests.get('https://api.bybit.com/v5/market/instruments-info',
        params=dict(category='linear',limit=1000,cursor=cursor),timeout=15).json()
    assert page['retCode']==0
    for row in page['result']['list']:
        lots[row['symbol']]=dict(**row['lotSizeFilter'],maxLev=row['leverageFilter']['maxLeverage'])
    cursor=page['result'].get('nextPageCursor')
    if not cursor:break
    time.sleep(.5)
symbols=json.loads((BASE/'symbols.json').read_text())
print(len(lots),'missing',set(symbols)-lots.keys())
(BASE/'lots.json').write_text(json.dumps({s:lots[s] for s in symbols if s in lots}))
