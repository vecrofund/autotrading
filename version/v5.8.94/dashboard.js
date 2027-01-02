
let symbol='BTCUSDT', interval='15m', marketChart, candleSeries, volumeSeries, equityChart, equitySeries, equityChartInitialized=false;
let equityRawPoints=[], equityRange='ALL', equityResizeObserver=null, equityResizeRaf=0;
function formatChartDate(ts){
 const d=new Date(Number(ts)*1000);
 if(!Number.isFinite(d.getTime())) return '—';
 return d.toLocaleString('lt-LT',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'});
}
function renderEquityRange(range){
 const allowed=['15m','1h','4h','1d','7d','1m','ALL'];
 equityRange=allowed.includes(range)?range:'ALL';
 const now=Math.floor(Date.now()/1000);
 const spans={'15m':900,'1h':3600,'4h':14400,'1d':86400,'7d':604800,'1m':2592000};
 let visible=equityRawPoints.slice();
 if(equityRange!=='ALL'){
  const cutoff=now-spans[equityRange];
  const before=equityRawPoints.filter(p=>p.time<cutoff).slice(-1);
  visible=before.concat(equityRawPoints.filter(p=>p.time>=cutoff));
 }
 if(equitySeries) equitySeries.setData(visible);
 if(equityChart){
  const ts=equityChart.timeScale();
  ts.applyOptions({rightOffset:0,fixLeftEdge:true,fixRightEdge:true,lockVisibleTimeRangeOnResize:true});
  if(visible.length>=2) ts.fitContent();
  equityChart.priceScale('right').applyOptions({autoScale:true,scaleMargins:{top:0.12,bottom:0.12}});
 }
 document.querySelectorAll('[data-equity-range]').forEach(b=>{
  const active=b.dataset.equityRange===equityRange;
  b.classList.toggle('active',active);
  b.setAttribute('aria-pressed',active?'true':'false');
 });
 const label=document.getElementById('equityRangeInfo');
 if(label){
  if(visible.length>=2) label.textContent=`${equityRange} · ${formatChartDate(visible[0].time)} — ${formatChartDate(visible[visible.length-1].time)} · ${visible.length} taškai`;
  else label.textContent=`${equityRange} · Nepakanka istorinių duomenų (${visible.length} tašk.)`;
 }
}

let activePriceLines=[]; let tradeOverlaySeries=[]; let activePositions=[]; let lastMarketPrice=0;
function fmtPrice(v){
 const n=Number(v); if(!Number.isFinite(n)) return '—';
 const digits=n>=1000?2:n>=1?4:n>=0.01?6:8;
 return n.toLocaleString('en-US',{minimumFractionDigits:0,maximumFractionDigits:digits});
}
function clearTradeLines(){
 activePriceLines.forEach(line=>{try{candleSeries.removePriceLine(line)}catch(e){}});
 activePriceLines=[];
 tradeOverlaySeries.forEach(series=>{try{marketChart.removeSeries(series)}catch(e){}});
 tradeOverlaySeries=[];
 document.getElementById('tradeLineLegend').innerHTML='';
}

function renderChartPosition(price){
 const box=document.getElementById('chartPositionOverlay');
 const p=activePositions.find(x=>x.symbol===symbol && Number(x.qty)>0);
 if(!p){box.classList.add('empty');box.innerHTML='';return;}
 const entry=Number(p.entry)||0, qty=Number(p.qty)||0, mark=Number(price)||entry;
 const margin=Number(p.margin)||0, lev=Number(p.leverage)||1, entryFee=Number(p.entry_fee)||0;
 const notional=qty*entry, pnl=qty*(mark-entry)-entryFee-qty*mark*(Number(window.currentFeeRate)||0.00055), pct=margin>0?pnl/margin*100:0;
 const capBase=Number(window.currentPortfolioCapital)||200, marginPct=capBase>0?margin/capBase*100:0;
 const cls=pnl>=0?'green':'red'; const pnlColor=pnl>=0?'#00d68f':'#ff5d73';
 box.classList.remove('empty');
 const dir=String(p.direction||'LONG').toUpperCase(), dirColor=dir==='SHORT'?'#ff5d73':'#00d68f';
 box.innerHTML=`<div class="pos-title" style="color:${dirColor}">● AKTYVI ${dir} PAPER POZICIJA · ${p.symbol}</div>
 <div class="pos-pnl ${cls}">${pnl>=0?'+':''}${pnl.toFixed(4)} USDT (${pct>=0?'+':''}${pct.toFixed(2)}%)</div>
 <div class="pos-meta">Kiekis: ${qty.toFixed(6)} · Dabartinė: ${fmtPrice(mark)}</div>
 <div class="pos-meta">Margin: ${money(margin)} USDT (${marginPct.toFixed(1)}%) · Pozicijos vertė: ${money(notional)} USDT · Svertas: ${lev}×</div>
 <div class="pos-meta">ENTRY ${fmtPrice(entry)} | SL ${fmtPrice(p.stop)} | TP ${fmtPrice(p.target)}</div>`;
}

function showTradeLines(items){
 clearTradeLines();
 const colors={entry:'#4da3ff',stop:'#ff5d73',target:'#00d68f',exit:'#f5bd4f'};
 const labels={entry:'ENTRY / Įėjimas',stop:'STOP LOSS',target:'TAKE PROFIT',exit:'EXIT / Išėjimas'};
 const valid=(items||[]).filter(x=>Number.isFinite(Number(x.price))&&Number(x.price)>0);
 for(const item of valid){
  activePriceLines.push(candleSeries.createPriceLine({
   price:Number(item.price),color:colors[item.kind]||'#fff',lineWidth:2,lineStyle:0,
   axisLabelVisible:true,title:labels[item.kind]||item.kind
  }));
 }
 document.getElementById('tradeLineLegend').innerHTML=valid
  .map(x=>`<span><b style="color:${colors[x.kind]||'#fff'}">━ ${labels[x.kind]||x.kind}:</b> ${fmtPrice(x.price)}</span>`).join('');
}
async function focusTrade(sym, lines, ts){
 symbol=sym; interval='15m';
 document.querySelectorAll('[data-interval]').forEach(x=>x.classList.toggle('selected',x.dataset.interval===interval));
 renderMarketButtons(); await loadMarket();
 showTradeLines(lines);
 if(ts){
  const t=Math.floor(new Date(ts).getTime()/1000);
  if(Number.isFinite(t)) marketChart.timeScale().setVisibleRange({from:t-60*60*24,to:t+60*60*24});
 }
 document.getElementById('dashboardView').scrollIntoView({behavior:'smooth',block:'start'});
}
function money(n){return (Number(n)||0).toFixed(2)}
function fmtTime(s){if(!s)return '—';let d=new Date(s);return isNaN(d)?s:d.toLocaleString('lt-LT',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})}
function initCharts(){
 if(!window.LightweightCharts){document.getElementById('marketInfo').textContent='Grafikų biblioteka nepasiekiama (reikia interneto).';return}
 const el=document.getElementById('marketChart');
 const equityEl=document.getElementById('equityChart');
 marketChart=LightweightCharts.createChart(el,{width:Math.max(1,el.clientWidth),height:Math.max(1,el.clientHeight||270),layout:{background:{color:'#101a29'},textColor:'#91a2b9'},grid:{vertLines:{color:'#1e2d40'},horzLines:{color:'#1e2d40'}},rightPriceScale:{borderColor:'#25364d'},timeScale:{borderColor:'#25364d',timeVisible:true},crosshair:{mode:0}});
 candleSeries=marketChart.addCandlestickSeries({upColor:'#00c98b',downColor:'#ff5d73',borderUpColor:'#00c98b',borderDownColor:'#ff5d73',wickUpColor:'#00c98b',wickDownColor:'#ff5d73'});
 volumeSeries=marketChart.addHistogramSeries({priceFormat:{type:'volume'},priceScaleId:'',scaleMargins:{top:.82,bottom:0}});
 equityChart=LightweightCharts.createChart(equityEl,{width:Math.max(1,equityEl.clientWidth),height:Math.max(1,equityEl.clientHeight||145),layout:{background:{color:'#101a29'},textColor:'#91a2b9'},grid:{vertLines:{color:'#1e2d40'},horzLines:{color:'#1e2d40'}},rightPriceScale:{borderColor:'#25364d',autoScale:true},timeScale:{visible:true,timeVisible:true,secondsVisible:false,borderColor:'#25364d',rightOffset:0},handleScroll:false,handleScale:false});
 equitySeries=equityChart.addAreaSeries({lineColor:'#00d68f',topColor:'rgba(0,214,143,.28)',bottomColor:'rgba(0,214,143,0)',lineWidth:2,lineType:1,priceLineVisible:false,lastValueVisible:true,autoscaleInfoProvider:original=>original()});
 // Resize from the actual panel/card, not only the canvas. Grid resizing can change
 // the parent first; measuring on the next animation frame avoids stale dimensions.
 const resizeCharts=()=>{
  if(equityResizeRaf) cancelAnimationFrame(equityResizeRaf);
  equityResizeRaf=requestAnimationFrame(()=>{
   equityResizeRaf=0;
   const mw=Math.max(1,el.clientWidth), mh=Math.max(160,el.clientHeight||270);
   const ew=Math.max(1,equityEl.clientWidth), eh=Math.max(110,equityEl.clientHeight||145);
   marketChart.applyOptions({width:mw,height:mh});
   equityChart.applyOptions({width:ew,height:eh});
   equityChart.timeScale().applyOptions({rightOffset:0,fixLeftEdge:true,fixRightEdge:true,lockVisibleTimeRangeOnResize:true});
   equityChart.timeScale().fitContent();
  });
 };
 if(window.ResizeObserver){
  equityResizeObserver=new ResizeObserver(resizeCharts);
  equityResizeObserver.observe(equityEl);
  const equityPanel=equityEl.closest('.dash-panel')||equityEl.parentElement;
  if(equityPanel) equityResizeObserver.observe(equityPanel);
  equityResizeObserver.observe(el);
 }else{
  window.addEventListener('resize',resizeCharts,{passive:true});
 }
 resizeCharts();
}
async function loadMarket(){
 try{let r=await fetch(`/api/market?symbol=${symbol}&interval=${interval}`);let d=await r.json();if(!r.ok)throw Error(d.error);
 const precision=Number(d.price)>=1000?2:Number(d.price)>=1?4:Number(d.price)>=0.01?6:8;
 const minMove=1/Math.pow(10,precision);
 candleSeries.applyOptions({priceFormat:{type:'price',precision,minMove}});
 const candleData=d.candles.map(c=>({time:c.time,open:c.open,high:c.high,low:c.low,close:c.close}));
 candleSeries.setData(candleData); candleSeries._lastCandles=candleData;
 volumeSeries.setData(d.candles.map(c=>({time:c.time,value:c.volume,color:c.close>=c.open?'rgba(0,201,139,.45)':'rgba(255,93,115,.45)'})));
 marketChart.timeScale().fitContent();let p=Number(d.price)||0;lastMarketPrice=p;
 const marketRangeInfo=document.getElementById('marketRangeInfo');
 if(marketRangeInfo){marketRangeInfo.textContent=candleData.length?`${interval} · ${formatChartDate(candleData[0].time)} — ${formatChartDate(candleData[candleData.length-1].time)} · ${candleData.length} žvakių`:`${interval} · Žvakių duomenų nėra`;}
 document.getElementById('marketInfo').textContent=`${symbol} · ${interval} · paskutinė kaina ${fmtPrice(p)}`;
 renderChartPosition(p);
 const pos=activePositions.find(x=>x.symbol===symbol && Number(x.qty)>0);
 if(pos) showTradeLines([{kind:'entry',price:pos.entry},{kind:'stop',price:pos.stop},{kind:'target',price:pos.target}]); else clearTradeLines();
 }catch(e){document.getElementById('marketInfo').textContent='Grafiko klaida: '+e.message}
}

let assetList=[];
function renderMarketButtons(){
 const select=document.getElementById('chartSymbolSelect');
 if(!select) return;
 const popular=['BTCUSDT','ETHUSDT','SOLUSDT','XRPUSDT','BNBUSDT','DOGEUSDT','ADAUSDT','TRXUSDT','LINKUSDT','AVAXUSDT','TONUSDT','SUIUSDT','LTCUSDT','BCHUSDT','DOTUSDT','NEARUSDT','APTUSDT','UNIUSDT','ETCUSDT','FILUSDT'];
 const bySymbol=new Map(assetList.map(a=>[a.symbol,a]));
 const preferred=popular.filter(x=>bySymbol.has(x));
 const remaining=assetList.filter(a=>!preferred.includes(a.symbol)).sort((a,b)=>a.symbol.localeCompare(b.symbol));
 const option=a=>`<option value="${a.symbol}">${a.name}/USDT</option>`;
 select.innerHTML='<option value="" disabled>Pasirinkti valiutą…</option>'+
  (preferred.length?'<optgroup label="Populiariausios rinkos">'+preferred.map(x=>option(bySymbol.get(x))).join('')+'</optgroup>':'')+
  '<optgroup label="Visos USDT poros (A–Z)">'+remaining.map(option).join('')+'</optgroup>';
 if(!bySymbol.has(symbol)) symbol=preferred[0]||assetList[0]?.symbol||'BTCUSDT';
 select.value=symbol;
 if(select.dataset.bound!=='1'){
  select.dataset.bound='1';
  select.addEventListener('change',()=>{
   const value=select.value;
   if(value && value!==symbol){symbol=value;clearTradeLines();loadMarket();}
  });
 }
}
function renderMarketSelection(selected){
 const chosen=new Set(selected);
 document.getElementById('marketSelection').innerHTML=assetList.map(a=>`<label class="market-option"><input type="checkbox" value="${a.symbol}" ${chosen.has(a.symbol)?'checked':''}><span><strong>${a.name}</strong><small>${a.symbol.replace('USDT','')}/USDT</small></span><span class="ticker">${a.ticker}</span></label>`).join('');
 updateSelectedCount();
 document.querySelectorAll('#marketSelection input').forEach(c=>c.addEventListener('change',updateSelectedCount));
}
function updateSelectedCount(){
 const n=document.querySelectorAll('#marketSelection input:checked').length;
 document.getElementById('selectedCount').textContent=n+' pasirinkta';
}
function updateSettingsPreview(){
 const cap=Number(document.getElementById('cfgCapital').value)||200;
 const pct=Number(document.getElementById('cfgMarginPct').value)||0;
 const m=cap*pct/100;
 const l=Number(document.getElementById('cfgLeverage').value)||1;
 document.getElementById('settingsPreview').textContent=`${pct.toFixed(1)}% × ${cap.toFixed(2)} USDT = ${m.toFixed(2)} USDT margin; su ${l}× svertu pozicijos vertė ${(m*l).toFixed(2)} USDT.`;
}
['cfgCapital','cfgMarginPct','cfgLeverage'].forEach(id=>document.getElementById(id).addEventListener('input',updateSettingsPreview));
document.getElementById('cfgCapital').addEventListener('input',()=>{document.getElementById('cfgMargin').max=String(Number(document.getElementById('cfgCapital').value)||200);});
document.getElementById('saveSettings').onclick=async()=>{
 const msg=document.getElementById('settingsMessage');
 try{
  const payload={starting_capital:Number(document.getElementById('cfgCapital').value),trade_margin_pct:Number(document.getElementById('cfgMarginPct').value),leverage:Number(document.getElementById('cfgLeverage').value)};
  const r=await fetch('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
  const d=await r.json();if(!r.ok)throw Error(d.error||'Nepavyko išsaugoti');
  msg.textContent='Nustatymai išsaugoti. Jie bus taikomi naujiems sandoriams.';
 }catch(e){msg.textContent=e.message}
};
async function loadMarketConfig(){
 try{
  const r=await fetch('/api/status');const d=await r.json();
  assetList=d.assets||[];renderMarketButtons();renderMarketSelection(d.selected_symbols||['BTCUSDT','XRPUSDT']);
  const c=d.settings||{starting_capital:200,trade_margin:20,leverage:3};
  document.getElementById('cfgCapital').value=c.starting_capital;
  document.getElementById('cfgMarginPct').value=c.trade_margin_pct;
  document.getElementById('cfgLeverage').value=String(c.leverage);updateSettingsPreview();
 }catch(e){document.getElementById('marketSaveMessage').textContent='Nepavyko gauti valiutų sąrašo: '+e.message}
}
document.getElementById('selectAllMarkets').onclick=()=>{document.querySelectorAll('#marketSelection input').forEach(c=>c.checked=true);updateSelectedCount()};
document.getElementById('selectDefaultMarkets').onclick=()=>{document.querySelectorAll('#marketSelection input').forEach(c=>c.checked=['BTCUSDT','XRPUSDT'].includes(c.value));updateSelectedCount()};
document.getElementById('saveMarkets').onclick=async()=>{
 const symbols=[...document.querySelectorAll('#marketSelection input:checked')].map(c=>c.value);
 const msg=document.getElementById('marketSaveMessage');
 try{
  const r=await fetch('/api/markets',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({symbols})});
  const d=await r.json();if(!r.ok)throw Error(d.error||'Nepavyko išsaugoti');
  msg.textContent='Išsaugota: '+d.symbols.map(s=>s.replace('USDT','')).join(', ')+'. Dabar gali paleisti botą.';
  symbol=d.symbols.includes(symbol)?symbol:d.symbols[0];renderMarketButtons();loadMarket();
 }catch(e){msg.textContent=e.message}
};

document.querySelectorAll('[data-interval]').forEach(b=>b.onclick=()=>{document.querySelectorAll('[data-interval]').forEach(x=>x.classList.remove('selected'));b.classList.add('selected');interval=b.dataset.interval;clearTradeLines();loadMarket()});
async function refresh(){
 try{let r=await fetch('/api/status');let d=await r.json();if(!r.ok)throw Error(d.error);
 document.getElementById('status').textContent=d.running?'● ACTIVE':'● STOPPED';document.getElementById('status').className='status'+(d.running?'':' off');
 document.getElementById('sideStatus').textContent=d.running?'Botas veikia':'Botas sustabdytas';
 window.currentPortfolioCapital=Number(d.portfolio?.starting_capital)||200; window.currentFeeRate=Number(d.fee_model?.rate)||0.00055;
  window.currentPortfolioCapital=Number(d.portfolio?.starting_capital)||200; window.currentFeeRate=Number(d.fee_model?.rate)||0.00055;
  const total=Number(d.total_pnl)||0, unreal=Number(d.unrealized_pnl)||0;
  document.getElementById('capital').innerHTML=money(d.portfolio?.equity ?? d.settings?.starting_capital ?? 200)+' <small>USDT</small>';
  const totalEl=document.getElementById('totalPnl');
  totalEl.textContent=(total>=0?'+':'')+money(total)+' USDT';
  totalEl.classList.remove('green','red');totalEl.classList.add(total>=0?'green':'red');totalEl.style.setProperty('color',total>=0?'#00d68f':'#ff5d73','important');
  const realizedValue=Number(d.realized_pnl)||0, realizedEl=document.getElementById('realized');
  realizedEl.textContent=(realizedValue>=0?'+':'')+money(realizedValue)+' USDT';
  realizedEl.classList.remove('green','red');realizedEl.classList.add(realizedValue>=0?'green':'red');realizedEl.style.setProperty('color',realizedValue>=0?'#00d68f':'#ff5d73','important');
  const unrealEl=document.getElementById('unrealized');
  unrealEl.textContent=(unreal>=0?'+':'')+money(unreal)+' USDT';
  unrealEl.classList.remove('green','red');unrealEl.classList.add(unreal>=0?'green':'red');unrealEl.style.setProperty('color',unreal>=0?'#00d68f':'#ff5d73','important');
 document.getElementById('apiCost').textContent='$'+Number(d.api_cost).toFixed(4);
 document.getElementById('winRate').textContent=Number(d.win_rate).toFixed(0)+'%';
 document.getElementById('tradeCount').textContent=d.closed_trades;
 document.getElementById('dbpath').textContent=d.db;
 let open=d.state.filter(s=>Number(s.qty)>0); activePositions=open;
 document.getElementById('noPositions').style.display=open.length?'none':'grid';
 document.getElementById('positions').innerHTML=open.map((s,i)=>{
  const dec=(d.decisions||[]).find(x=>x.symbol===s.symbol);
  const mark=Number(dec?.price)||Number(s.entry)||0;
  const qty=Number(s.qty)||0, entry=Number(s.entry)||0;
  const invested=Number(s.margin)||0;
  const entryFee=Number(s.entry_fee)||0;
  const exitFee=Number(s.estimated_exit_fee ?? qty*mark*window.currentFeeRate);
  const pnl=qty*(mark-entry)-entryFee-exitFee;
  const pct=invested>0?pnl/invested*100:0;
  const lev=Number(s.leverage)||1;
  const capitalBase=Number(d.portfolio?.starting_capital)||200;
  const marginPct=capitalBase>0?invested/capitalBase*100:0;
  const cls=pnl>=0?'green':'red'; const pnlColor=pnl>=0?'#00d68f':'#ff5d73';
  const live=s.live_analysis||{}, ent=s.entry_analysis||{};
  const forecast=live.forecast||'NEUTRAL', status=s.analysis_status||'WARNING';
  const statusColor=status==='HOLD'?'#00d68f':status==='DANGER'?'#ff9b55':'#f5c451';
  const n=v=>v===null||v===undefined||v===''?'—':Number(v).toFixed(2);
  const entryLine=Object.keys(ent).length
   ? `ENTRY: EMA20 ${n(ent.ema20)} · EMA50 ${n(ent.ema50)} · EMA200 ${n(ent.ema200)} · RSI ${n(ent.rsi)} · ADX ${n(ent.adx)} · MACD ${n(ent.macd_hist)} · ATR ${n(ent.atr)} · Vol ${n(ent.volume_ratio)}x`
   : 'ENTRY: techninis snapshot nerastas (istorinis įrašas nebuvo išsaugotas).';
  const liveLine=live.error?`LIVE analizė laikinai neprieinama: ${live.error}`
   : `LIVE: EMA20 ${n(live.ema20)} · EMA50 ${n(live.ema50)} · EMA200 ${n(live.ema200)} · RSI ${n(live.rsi)} · ADX ${n(live.adx)} · MACD ${n(live.macd_hist)} · ATR ${n(live.atr)} · Vol ${n(live.volume_ratio)}x`;
  const detail=`<tr class="position-analysis-row"><td colspan="14"><div style="padding:9px 12px;background:#0b1726;border-left:3px solid ${statusColor};border-radius:5px;margin:2px 0 7px;line-height:1.65;white-space:normal">
   <b style="color:${forecast==='BULLISH'?'#00d68f':forecast==='BEARISH'?'#ff647c':'#f5c451'}">PROGNOZĖ: ${forecast}</b>
   <span style="margin-left:12px;color:${statusColor};font-weight:800">${status}</span>
   <span style="margin-left:12px">Pasitikėjimo įvertis: ${live.confidence??'—'}%</span><br>
   <span class="muted">${entryLine}</span><br><span>${liveLine}</span><br>
   <span style="color:#aebdd0">Paaiškinimas: ${live.explanation||'Techninio paaiškinimo nėra.'}</span>
  </div></td></tr>`;
  return `<tr class="click-row" data-open-index="${i}" title="Paspausk – parodyti sandorį grafike"><td><button class="close-position" data-close-symbol="${s.symbol}" style="padding:4px 8px;font-size:10px;background:#6c2433;border-color:#a53b50;color:#fff">CLOSE</button> <button class="edit-position" data-edit-symbol="${s.symbol}" style="padding:4px 7px;font-size:10px">EDIT</button></td><td><b>${s.symbol}</b></td><td>${money(invested)} <small>USDT</small></td><td>${marginPct.toFixed(1)}%</td><td class="${cls}" style="color:${pnlColor}!important">${pnl>=0?'+':''}${money(pnl)} USDT</td><td class="${cls}" style="color:${pnlColor}!important">${pct>=0?'+':''}${pct.toFixed(2)}%</td><td><b class="${directionClass}">${direction}</b></td><td>${qty.toFixed(4)}</td><td>${fmtPrice(entry)}</td><td><span class="lev-badge">${lev.toFixed(1)}×</span></td><td class="${gross>=0?'green':'red'}">${gross>=0?'+':''}${money(gross)}</td><td class="muted">−${money(fees)}</td><td>${fmtPrice(s.stop)}</td><td>${fmtPrice(s.target)}</td></tr>${detail}`;
 }).join('');
 if(marketChart){const ld=(d.decisions||[]).find(x=>x.symbol===symbol);renderChartPosition(ld?.price||0);}
 open.forEach((s,i)=>{const row=document.querySelector(`[data-open-index="${i}"]`);if(row)row.onclick=()=>{document.querySelectorAll('#positions tr').forEach(x=>x.style.outline='');row.style.outline='1px solid #4da3ff';focusTrade(s.symbol,[{kind:'entry',price:s.entry},{kind:'stop',price:s.stop},{kind:'target',price:s.target}]);};});
 document.querySelectorAll('.edit-position').forEach(btn=>btn.onclick=async(ev)=>{
  ev.stopPropagation();
  const sym=btn.dataset.editSymbol, pos=open.find(x=>x.symbol===sym);
  const cap=Number(d.portfolio?.starting_capital)||200;
  const currentPct=Number(pos.margin||0)/cap*100;
  const pctRaw=prompt(`${sym} · Trade margin (% bendro ${cap.toFixed(2)} USDT kapitalo):`,currentPct.toFixed(1));
  if(pctRaw===null)return;
  const levRaw=prompt(`${sym} · Svertas (1–10×):`,String(Number(pos.leverage)||1));
  if(levRaw===null)return;
  try{
   const rr=await fetch('/api/position/edit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({symbol:sym,margin_pct:Number(pctRaw),leverage:Number(levRaw)})});
   const out=await rr.json();if(!rr.ok)throw Error(out.error||'Nepavyko pakeisti pozicijos');
   await refresh();
  }catch(err){alert(err.message)}
 });
 document.querySelectorAll('.close-position').forEach(btn=>btn.onclick=async(ev)=>{
  ev.stopPropagation();
  const sym=btn.dataset.closeSymbol;
  if(!confirm(`${sym}: uždaryti visą aktyvią PAPER poziciją rinkos kaina? Bus apskaičiuoti slippage ir Bybit taker mokesčiai.`))return;
  btn.disabled=true; btn.textContent='WAIT…';
  try{
   const rr=await fetch('/api/position/close',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({symbol:sym})});
   const out=await rr.json(); if(!rr.ok)throw Error(out.error||'Nepavyko pateikti uždarymo prašymo');
   alert(out.message||`${sym}: uždarymo prašymas pateiktas.`);
   await refresh();
  }catch(err){alert(err.message);btn.disabled=false;btn.textContent='CLOSE'}
 });
 let dec=d.decisions||[];document.getElementById('decisionCount').textContent=dec.length+' įrašų';
 document.getElementById('decisions').innerHTML=dec.slice(0,8).map(x=>{const src=String(x.source||'AI').toUpperCase();const cls=src==='LOCAL'?'local':src==='POSITION'?'position':'ai';const label=src==='POSITION'?'POS':src;const action=String(x.action||'').toUpperCase();const opened=x.status==='Opened';const stateText=(action==='BUY'||action==='SELL')?(opened?'Opened':'Not opened'):(action==='UPDATE'?(x.status||'—'):'—');return `<tr><td>${fmtTime(x.ts)}</td><td>${x.symbol}</td><td><span class="source-pill ${cls}">${label}</span></td><td><span class="pill ${x.action}">${x.action}</span></td><td>${(Number(x.confidence)*100).toFixed(0)}%</td><td>${fmtPrice(x.price)}</td><td><span class="pill ${opened?'BUY':'HOLD'}">${stateText}</span></td></tr>`}).join('');
 document.getElementById('analysisCount').textContent=dec.length+' įrašų';
 const openBySymbol=new Map((d.state||[]).filter(p=>Number(p.qty||0)>0).map(p=>[String(p.symbol||'').toUpperCase(),String(p.direction||'').toUpperCase()]));
 document.getElementById('fullDecisions').innerHTML=dec.map(x=>{const src=String(x.source||'AI').toUpperCase();const cls=src==='LOCAL'?'local':src==='POSITION'?'position':'ai';const label=src==='POSITION'?'POSITION':src;const a=String(x.action||'').toUpperCase();const opened=x.status==='Opened';const status=(a==='BUY'||a==='SELL')?(opened?'Opened':'Not opened'):(a==='UPDATE'?(x.status||'—'):'—');const g=x.gate_passed===0?'Blocked':x.gate_passed===1?'Passed':'—';const q=x.analysis||{};const n=v=>v===null||v===undefined?'—':Number(v).toFixed(2);const tech=Object.keys(q).length?`EMA20 ${n(q.ema20)} · EMA50 ${n(q.ema50)} · EMA200 ${n(q.ema200)}<br>RSI ${n(q.rsi)} · ADX ${n(q.adx)} · MACD ${n(q.macd_hist)}<br>ATR ${n(q.atr)} · Vol ${n(q.volume_ratio)}x<br>S ${n(q.support_20)} / R ${n(q.resistance_20)}<div class="analysis-badges"><span class="analysis-badge ${x.trend_strength==='STRONG'?'strong':x.trend_strength==='MODERATE'?'moderate':'weak'}">TREND ${x.trend_strength||'UNKNOWN'}</span><span class="analysis-badge ${x.rsi_state==='OVERBOUGHT'||x.rsi_state==='OVERSOLD'?'warning':''}">RSI ${x.rsi_state||'UNKNOWN'}</span><span class="analysis-badge">TECH ${x.technical_forecast||'UNKNOWN'}</span>${x.signal_conflict?'<span class="analysis-badge conflict">SIGNAL CONFLICT</span>':''}</div>`:'Techninių duomenų nėra';return `<tr><td>${fmtTime(x.ts)}</td><td>${x.symbol}</td><td><span class="source-pill ${cls}">${label}</span></td><td><span class="pill ${x.action}">${x.action}</span></td><td>${(Number(x.confidence)*100).toFixed(0)}%</td><td>${fmtPrice(x.price)}</td><td><span class="pill ${opened?'BUY':'HOLD'}">${status}</span></td><td>${g}${x.gate_reason?'<br>'+String(x.gate_reason).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;'):''}</td><td class="reason-cell">${tech}</td><td class="reason-cell">${(x.reason||'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')}</td></tr>`}).join('');
 document.getElementById('tradeHistoryCount').textContent=d.trades.length+' sandorių';
 document.getElementById('tradeHistory').innerHTML=d.trades.map((t,i)=>`<tr class="click-row" data-trade-index="${i}" title="Paspausk – parodyti įėjimą ir išėjimą grafike"><td>${t.symbol||''}</td><td>${fmtPrice(t.entry)}</td><td>${fmtPrice(t.exit)}</td><td>${Number(t.qty||0).toFixed(6)}</td><td class="${Number(t.pnl||0)>=0?'green':'red'}">${money(t.pnl)} USDT</td><td>${t.reason||''}</td></tr>`).join('');
 d.trades.forEach((t,i)=>{const row=document.querySelector(`[data-trade-index="${i}"]`);if(row)row.onclick=()=>focusTrade(t.symbol,[{kind:'entry',price:t.entry},{kind:'exit',price:t.exit}],t.exit_ts||null);});
 document.getElementById('stats').innerHTML=`Laimėti sandoriai <b style="float:right;color:var(--green)">${d.wins}</b><br>Pralaimėti sandoriai <b style="float:right;color:var(--red)">${d.losses}</b><br>Win rate <b style="float:right">${Number(d.win_rate).toFixed(1)}%</b><br>Uždaryti sandoriai <b style="float:right">${d.closed_trades}</b><br>API išlaidos <b style="float:right;color:var(--blue)">$${Number(d.api_cost).toFixed(4)}</b>`;
 document.getElementById('logs').innerHTML=d.logs.map(x=>`<div class="logline ${x.message.includes('ERROR')?'error':''}"><span style="color:#627994">${x.time}</span> ${x.message.replaceAll('<','&lt;')}</div>`).join('')||'Laukiama boto žurnalo…';
 if(equitySeries){let points=(d.equity_history||[]).map(x=>({time:Math.floor(Number(x.time)),value:Number(x.value)})).filter(x=>Number.isFinite(x.time)&&Number.isFinite(x.value)).sort((a,b)=>a.time-b.time);const clean=[];for(const p of points){if(clean.length&&p.time<=clean[clean.length-1].time)p.time=clean[clean.length-1].time+1;clean.push(p);}equityRawPoints=clean;renderEquityRange(equityRange);if(!equityChartInitialized){equityChartInitialized=true;}}
 }catch(e){document.getElementById('logs').textContent='DB / API klaida: '+e.message}
}
document.addEventListener('click',e=>{const b=e.target.closest('[data-equity-range]');if(b){e.preventDefault();renderEquityRange(b.dataset.equityRange);}});
document.getElementById('start').onclick=async()=>{await fetch('/api/start',{method:'POST'});refresh()};
document.getElementById('stop').onclick=async()=>{await fetch('/api/stop',{method:'POST'});refresh()};

document.querySelectorAll('.nav[data-page]').forEach(n=>n.addEventListener('click',()=>{
 document.querySelectorAll('.nav[data-page]').forEach(x=>x.classList.remove('active'));
 document.querySelectorAll('.page').forEach(x=>x.classList.remove('active'));
 n.classList.add('active');document.getElementById(n.dataset.page).classList.add('active');
 if(n.dataset.page==='dashboardView' && marketChart) marketChart.timeScale().fitContent();
}));
initCharts();loadMarketConfig().then(()=>loadMarket());refresh();setInterval(refresh,3000);setInterval(loadMarket,5000);
