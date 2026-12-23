const finite=(x)=>typeof x==='number'&&Number.isFinite(x);
const round=(x)=>Math.round((x+Number.EPSILON)*1e8)/1e8;
function positive(x,label){if(!finite(x)||x<=0)throw Error(`${label}必须为有效正数`);}
function period(n){if(!Number.isInteger(n)||n<1||n>500)throw Error('周期须为1至500的整数');}
export function ema(values,n){
 period(n);const out=Array(values.length).fill(null);let seed=[],prev=null;
 values.forEach((v,i)=>{if(!finite(v))return;if(prev===null){seed.push(v);if(seed.length===n)prev=seed.reduce((a,b)=>a+b,0)/n;}else prev+=(v-prev)*2/(n+1);out[i]=prev;});return out;
}
export function atr(bars,n=14){
 period(n);let prev=null,sum=0;return bars.map((b,i)=>{const tr=Math.max(b.high-b.low,i?Math.abs(b.high-bars[i-1].close):0,i?Math.abs(b.low-bars[i-1].close):0);if(i<n){sum+=tr;if(i===n-1)prev=sum/n;}else prev=(prev*(n-1)+tr)/n;return prev;});
}
export function validateBars(bars){
 if(!bars.length)throw Error('没有可用日线');if(bars.length>30000)throw Error('最多支持30,000条日线');const seen=new Set();
 for(const b of bars){if(!/^\d{4}-\d{2}-\d{2}$/.test(b.date)||!Number.isFinite(Date.parse(b.date+'T00:00:00Z'))||new Date(b.date+'T00:00:00Z').toISOString().slice(0,10)!==b.date)throw Error(`无效日期：${b.date}`);
 if(seen.has(b.date))throw Error(`日期重复：${b.date}`);seen.add(b.date);
 if(!['open','high','low','close','volume'].every(k=>finite(b[k]))||Math.min(b.open,b.high,b.low,b.close)<=0||b.volume<0||b.high<Math.max(b.open,b.close,b.low)||b.low>Math.min(b.open,b.close,b.high))throw Error(`${b.date} 的价格或成交量无效`);
 }return [...bars].sort((a,b)=>a.date.localeCompare(b.date));
}
export function parseCSV(text){
 const lines=text.replace(/^\uFEFF/,'').trim().split(/\r?\n/).filter(x=>x.trim());if(lines.length<2)throw Error('CSV至少需要标题和一条日线');
 const split=s=>s.split(',').map(v=>v.trim().replace(/^"(.*)"$/,'$1'));
 const headers=split(lines[0]).map(x=>x.toLowerCase());const keys=['date','open','high','low','close','volume'];
 if(!keys.every(k=>headers.includes(k)))throw Error('CSV标题需要 date,open,high,low,close,volume');
 return validateBars(lines.slice(1).map((line,i)=>{const cells=split(line),b={};if(cells.length!==headers.length)throw Error(`第${i+2}行列数不正确`);for(const k of keys){const s=cells[headers.indexOf(k)];if(!s)throw Error(`第${i+2}行缺少${k}`);b[k]=k==='date'?s:Number(s);}return b;}));
}
function monday(date,startDay=1){const d=new Date(date+'T00:00:00Z');d.setUTCDate(d.getUTCDate()-(d.getUTCDay()-startDay+7)%7);return d.toISOString().slice(0,10);}
export function weeklyBars(bars,asOf,weekStartDay=1){
 const map=new Map();for(const b of bars){if(b.date>asOf)continue;const k=monday(b.date,weekStartDay);let w=map.get(k);if(!w){w={...b};map.set(k,w);}else{w.high=Math.max(w.high,b.high);w.low=Math.min(w.low,b.low);w.close=b.close;w.volume+=b.volume;w.date=b.date;}}return [...map.values()];
}
export function macd(values){const fast=ema(values,12),slow=ema(values,26),line=values.map((_,i)=>fast[i]===null||slow[i]===null?null:fast[i]-slow[i]),signal=ema(line,9);return line.map((v,i)=>v===null||signal[i]===null?null:v-signal[i]);}
export function weeklyTrendSeries(bars,weekStartDay=1){
 if(!bars.length)return [];
 const weeks=weeklyBars(bars,bars.at(-1).date,weekStartDay),closes=weeks.map(b=>b.close),fast=ema(closes,12),slow=ema(closes,26);
 const lines=closes.map((_,i)=>fast[i]===null||slow[i]===null?null:fast[i]-slow[i]),signal=ema(lines,9);
 const hist=lines.map((v,i)=>v===null||signal[i]===null?null:v-signal[i]);
 const indices=new Map(weeks.map((w,i)=>[monday(w.date,weekStartDay),i]));
 const provisional=(values,averages,i,current,n,start=0)=>{
  if(i<start+n-1)return null;
  if(i===start+n-1)return (values.slice(start,i).reduce((a,b)=>a+b,0)+current)/n;
  return averages[i-1]+(current-averages[i-1])*2/(n+1);
 };
 return bars.map(b=>{
  const i=indices.get(monday(b.date,weekStartDay));
  if(i<34||hist[i-1]===null)return 'unknown';
  // Only prior completed weeks and this day's close enter the provisional bar.
  // Final prices of later days in the same week are never consulted.
  const line=provisional(closes,fast,i,b.close,12)-provisional(closes,slow,i,b.close,26);
  const current=line-provisional(lines,signal,i,line,9,25);
  return current>hist[i-1]?'up':current<hist[i-1]?'down':'flat';
 });
}
export function trailingEntry(direction,previous,extreme,tick){
 const units=extreme/tick,near=Math.round(units),normalized=Math.abs(units-near)<.001?near:units;
 const candidate=round((direction==='long'?Math.ceil(normalized+1):Math.floor(normalized-1))*tick);
 return previous===null?candidate:direction==='long'?Math.min(previous,candidate):Math.max(previous,candidate);
}
export function sizePosition({entry,stop,direction='long',capital,riskPct,cash,fx=1,cost=0,slippage=0,lotSize=1}){
 for(const [k,v] of Object.entries({entry,stop,capital,riskPct,fx}))positive(v,k);
 if(!['long','short'].includes(direction)||riskPct>100||![cash,cost,slippage].every(v=>finite(v)&&v>=0))throw Error('资金、费用或滑点参数无效');
 if(!Number.isSafeInteger(lotSize)||lotSize<1)throw Error('每手股数必须为正整数');
 const distance=direction==='long'?entry-stop:stop-entry;positive(distance,'止损距离');
 const budget=capital*riskPct/100,perShare=(distance+slippage)*fx;
 if(!finite(budget)||!finite(perShare)||!Number.isSafeInteger(Math.floor(budget/perShare)))throw Error('数值过大，无法安全计算整股仓位');
 const riskShares=Math.max(0,Math.floor((budget-cost)/perShare));
 const cashShares=direction==='long'?Math.max(0,Math.floor((cash-cost)/((entry+slippage)*fx))):Infinity;
 const shares=Math.floor(Math.min(riskShares,cashShares)/lotSize)*lotSize;return {shares,riskShares,cashLimited:cashShares<riskShares,budget,distance,perShare,risk:shares?shares*perShare+cost:0,notional:shares?shares*(entry+slippage)*fx+cost:0};
}
function sma(values,n){
 return values.map((_,i)=>{const w=values.slice(Math.max(0,i-n+1),i+1);return w.length===n&&w.every(finite)?w.reduce((a,b)=>a+b,0)/n:null;});
}
export function secondScreen(bars,{indicator='force',oscPeriod=5}={}){
 period(oscPeriod);if(!['force','elder-ray','stochastic','williams'].includes(indicator))throw Error('未知的第二层指标');
 const force=ema(bars.map((b,i)=>i?(b.close-bars[i-1].close)*b.volume:null),2);
 let values=force,aux=null,name='劲道指数 FI · EMA 2',rule='做多 FI < 0；卖空 FI > 0（基础零轴筛选）';
 let longs=values.map(v=>finite(v)&&v<0),shorts=values.map(v=>finite(v)&&v>0);
 if(indicator==='elder-ray'){
  const average=ema(bars.map(b=>b.close),13);
  const bear=bars.map((b,i)=>average[i]===null?null:b.low-average[i]);
  const bull=bars.map((b,i)=>average[i]===null?null:b.high-average[i]);
  values=bear;aux=bull;name='透视指标 Elder-Ray · EMA 13';rule='做多：空方力量 < 0 且回升；卖空：多方力量 > 0 且回落';
  longs=bear.map((v,i)=>finite(v)&&finite(bear[i-1])&&v<0&&v>bear[i-1]);
  shorts=bull.map((v,i)=>finite(v)&&finite(bull[i-1])&&v>0&&v<bull[i-1]);
 }else if(indicator==='stochastic'||indicator==='williams'){
  const raw=bars.map((b,i)=>{
   if(i<oscPeriod-1)return null;const w=bars.slice(i-oscPeriod+1,i+1),hi=Math.max(...w.map(x=>x.high)),lo=Math.min(...w.map(x=>x.low));
   return hi===lo?null:100*(b.close-lo)/(hi-lo);
  });
  if(indicator==='stochastic'){
   const k=sma(raw,3);values=sma(k,3);aux=k;
   name=`随机指标 Stochastic · ${oscPeriod}/3/3`;
   rule='慢速 %D < 30 做多；%D > 70 卖空（处于区域即满足，不额外要求金叉／死叉）';
   longs=values.map(v=>finite(v)&&v<30);shorts=values.map(v=>finite(v)&&v>70);
  }else{
   values=raw.map(v=>v===null?null:v-100);name=`威廉指标 Williams %R · ${oscPeriod}`;
   rule='%R < −80 做多；%R > −20 卖空';
   longs=values.map(v=>finite(v)&&v< -80);shorts=values.map(v=>finite(v)&&v> -20);
  }
 }
 return {id:indicator,name,rule,values,aux,long:longs,short:shorts,force};
}
export function analyze(input,{asOf=new Date().toISOString().slice(0,10),direction='long',atrPeriod=14,lookback=10,tick=0.01,bufferTicks=1,atrMultiple=2,weekStartDay=1,weekEndDay=5,indicator='force',oscPeriod=5}={}){
 if(![weekStartDay,weekEndDay].every(v=>Number.isInteger(v)&&v>=0&&v<=6))throw Error('周线交易日设置无效');
 period(atrPeriod);period(lookback);positive(tick,'最小报价单位');positive(atrMultiple,'ATR倍数');if(!finite(bufferTicks)||bufferTicks<0)throw Error('缓冲不能为负');
 if(!['long','short'].includes(direction))throw Error('方向无效');
 const bars=validateBars(input).filter(b=>b.date<=asOf),weeks=weeklyBars(bars,asOf,weekStartDay),hist=macd(weeks.map(b=>b.close));
 if(weeks.length<35||bars.length<Math.max(atrPeriod,lookback))throw Error('至少需要35根周线的日线历史（建议导入2年以上），才能完成周线MACD预热');
 const oscillator=secondScreen(bars,{indicator,oscPeriod}),force=oscillator.force,atrs=atr(bars,atrPeriod);
 const signals=direction==='long'?oscillator.long:oscillator.short;
 const trends=weeklyTrendSeries(bars,weekStartDay);
 const desired=direction==='long'?'up':'down';let pending=null,lastObserved=null;const events=[];
 for(let i=1;i<bars.length;i++){
  const b=bars[i],trend=trends[i],pullback=signals[i];let observed=false;
  // Existing orders come from the previous daily close. Check today's range
  // before applying the new weekly direction observed at today's close.
  if(pending!==null&&(direction==='long'?b.high>=pending:b.low<=pending)){
   lastObserved={date:b.date,price:pending,gap:direction==='long'?b.open>pending:b.open<pending};events.push({...lastObserved,type:'breakout'});pending=null;observed=true;
  }
  if(trend!==desired){if(pending!==null)events.push({date:b.date,type:'cancel',price:pending});pending=null;continue;}
  // Once armed, follow the entry while weekly direction remains valid.
  if(!observed&&(pending!==null||pullback))pending=trailingEntry(direction,pending,direction==='long'?b.high:b.low,tick);
 }
 const last=bars.at(-1),trend=trends.at(-1),pullback=signals.at(-1);
 const entry=pending??trailingEntry(direction,null,direction==='long'?last.high:last.low,tick);
 const recent=bars.slice(-lookback),extreme=direction==='long'?Math.min(...recent.map(b=>b.low)):Math.max(...recent.map(b=>b.high));
 const rawSwing=extreme+(direction==='long'?-1:1)*bufferTicks*tick,rawATR=entry+(direction==='long'?-1:1)*atrs.at(-1)*atrMultiple;
 const stopRound=v=>round((direction==='long'?Math.floor(v/tick+1e-8):Math.ceil(v/tick-1e-8))*tick);
 const status=trend!==desired?'trend-blocked':pending!==null?'pending':lastObserved?.date===last.date?'observed':'wait-pullback';
 const weekDate=weeks.at(-1).date,weekStart=monday(weekDate,weekStartDay),asOfDay=new Date(asOf+'T00:00:00Z').getUTCDay();
 const elapsed=(asOfDay-weekStartDay+7)%7,endOffset=(weekEndDay-weekStartDay+7)%7,lastOffset=(new Date(weekDate+'T00:00:00Z').getUTCDay()-weekStartDay+7)%7;
 const weeklyIsDeveloping=weekStart===monday(asOf,weekStartDay)&&(elapsed<endOffset||(elapsed===endOffset&&lastOffset<endOffset));
 const weeklyDays=bars.filter(b=>monday(b.date,weekStartDay)===weekStart).length;
 return {bars,weeks,hist,force,oscillator,atrs,last,trend,pullback,pending,entry,atr:atrs.at(-1),swingStop:stopRound(rawSwing),atrStop:stopRound(rawATR),status,lastObserved,events:events.slice(-12),weekDate,weeklyIsDeveloping,weeklyDays,weeklyNow:hist.at(-1),weeklyPrev:hist.at(-2)};
}
export function demoBars(){
 let seed=67,price=80;const random=()=>{seed=(seed*1664525+1013904223)>>>0;return seed/4294967296;};const out=[];
 for(let d=new Date('2023-01-02T00:00:00Z'),i=0;d<=new Date('2026-10-30T00:00:00Z');d.setUTCDate(d.getUTCDate()+1)){
  if([0,6].includes(d.getUTCDay()))continue;const open=price*(1+(random()-.5)*.012),close=Math.max(5,open*(1+.0007+Math.sin(i/18)*.004+(random()-.5)*.024));
  out.push({date:d.toISOString().slice(0,10),open:round(open),high:round(Math.max(open,close)*(1+random()*.014)),low:round(Math.min(open,close)*(1-random()*.014)),close:round(close),volume:Math.floor(1000000+random()*4000000)});price=close;i++;
 }return out;
}

// Exit observations use closed bars only; no claim of broker execution.
export function assessExit(input,{entryDate,entry,shares,currentStop=null,direction='long',style='medium',protection='none',breakevenATR=1,breakEvenOffset=0,tick=.01,oscPeriod=5,asOf=input.at(-1)?.date,weekStartDay=1}={}){
 positive(entry,'实际成交价');positive(shares,'持仓股数');positive(tick,'报价步长');positive(breakevenATR,'保本ATR倍数');
 if(!finite(breakEvenOffset)||breakEvenOffset<0)throw Error('保本费用预留须为非负数');
 if(!['long','short'].includes(direction)||!['medium','force','stochastic'].includes(style)||!['none','breakeven','half'].includes(protection))throw Error('退出参数无效');
 if(currentStop!==null)positive(currentStop,'现有止损');
 const bars=validateBars(input).filter(b=>b.date<=asOf),i=bars.findIndex(b=>b.date===entryDate);
 if(i<1)throw Error('成交日期须有已收盘日线，并有前一交易日数据；当日未收盘时等待日线更新');
 const trends=weeklyTrendSeries(bars,weekStartDay),vol=atr(bars,14)[i-1];
 if(trends[i]==='unknown'||!finite(vol))throw Error('成交日前历史不足，无法核对退出规则');
 const long=direction==='long',sgn=long?1:-1,roundStop=v=>round((long?Math.floor(v/tick+1e-8):Math.ceil(v/tick-1e-8))*tick);
 const rawExtreme=long?Math.min(bars[i].low,bars[i-1].low):Math.max(bars[i].high,bars[i-1].high);
 const units=rawExtreme/tick,nearest=Math.round(units),cleanExtreme=Math.abs(units-nearest)<.001?nearest*tick:rawExtreme;
 const bookStop=roundStop(cleanExtreme-sgn*tick);
 const after=bars.slice(i+1); // Entry-day extreme may precede the fill.
 let proposedStop=currentStop,favorableExtreme=entry,activated=false;
 const ratchet=v=>{if(proposedStop===null)proposedStop=v;else proposedStop=long?Math.max(proposedStop,v):Math.min(proposedStop,v);};
 for(const b of after){
  favorableExtreme=long?Math.max(favorableExtreme,b.high):Math.min(favorableExtreme,b.low);
  if(sgn*(favorableExtreme-entry)>vol*breakevenATR)activated=true;
  if(activated&&protection!=='none'){
   ratchet(roundStop(entry+sgn*breakEvenOffset));
   if(protection==='half')ratchet(roundStop((entry+favorableExtreme)/2));
  }
 }
 const fi=secondScreen(bars,{indicator:'force'}).values,stoch=secondScreen(bars,{indicator:'stochastic',oscPeriod}).values;
 const testSignal=j=>style==='medium'?trends[j]===(long?'down':'up'):style==='force'?finite(fi[j])&&(long?fi[j]>0:fi[j]<0):finite(stoch[j])&&(long?stoch[j]>70:stoch[j]<30);
 const signalHistory=bars.slice(i).flatMap((b,k)=>testSignal(i+k)?[{date:b.date,reason:style}]:[]),last=bars.at(-1);
 const latestIndicatorExit=testSignal(bars.length-1),pastSignal=signalHistory.length>0;
 const stopPassed=currentStop!==null&&(long?last.close<=currentStop:last.close>=currentStop);
 const intradayStopTouch=currentStop!==null&&(long?last.low<=currentStop:last.high>=currentStop);
 const proposedPassed=proposedStop!==null&&(long?last.close<=proposedStop:last.close>=proposedStop);
 const status=latestIndicatorExit||stopPassed?'exit-signal':pastSignal?'review-history':proposedPassed?'protection-review':currentStop===null?'missing-stop':'no-exit-signal';
 return {status,dataDate:last.date,entryDate,entry,shares,direction,style,protection,bookStop,currentStop,proposedStop,
  entryATR:vol,breakevenThreshold:entry+sgn*vol*breakevenATR,breakEvenOffset,activated,favorableExtreme,
  latestIndicatorExit,signalHistory,stopPassed,intradayStopTouch,proposedPassed,force:fi.at(-1),stochastic:stoch.at(-1),trend:trends.at(-1),
  unrealized:(last.close-entry)*sgn*shares,riskAtCurrentStop:currentStop===null?null:Math.max(0,(entry-currentStop)*sgn*shares),
  note:'保本采用成交日前ATR14×所填倍数作为平均波动的实现；50%保护仅在该门槛达到后启用。成交当天高低点不能确定在成交前或后，因此不计入利润保护。日线触及不代表成交；新保护价仅供下一时段复核，不追溯为历史挂单。'};
}

export function envelope(bars,{n=13,pct=3,lookback=100,coverageTarget=null}={}){
 period(n);period(lookback);if(!finite(pct)||pct<=0||pct>=100)throw Error('包络比例须大于0且小于100%');
 const middle=ema(bars.map(b=>b.close),n);
 const eligible=bars.map((b,i)=>({b,i})).filter(x=>middle[x.i]!==null).slice(-lookback);
 if(coverageTarget!==null){
  if(!finite(coverageTarget)||coverageTarget<=0||coverageTarget>100)throw Error('覆盖率目标须大于0且不超过100%');
  const distances=eligible.map(({b,i})=>Math.max(0,b.high/middle[i]-1,1-b.low/middle[i])*100).sort((a,b)=>a-b);
  if(distances.length)pct=Math.max(.000001,Math.ceil((distances[Math.ceil(distances.length*coverageTarget/100)-1]-1e-10)*10000)/10000);
 }
 const upper=middle.map(v=>v===null?null:v*(1+pct/100)),lower=middle.map(v=>v===null?null:v*(1-pct/100));
 const contained=eligible.filter(({b,i})=>b.high<=upper[i]+1e-9&&b.low>=lower[i]-1e-9).length;
 return {middle,upper,lower,n,pct,lookback,coverageTarget,sample:eligible.length,coverage:eligible.length?contained/eligible.length*100:null};
}

export function elderAutoEnvelope(bars,{weekStartDay=1}={}){
 const n=22,lookback=100,factor=2.7;
 const middle=ema(bars.map(bar=>bar.close),n);
 const deviations=bars.map((bar,i)=>{
  const center=middle[i];
  return center===null?null:Math.max(Math.abs(bar.high-center),Math.abs(bar.low-center))/center;
 });
 let week=null,width=null;
 const widths=bars.map((bar,i)=>{
  const currentWeek=monday(bar.date,weekStartDay);
  if(currentWeek!==week){
   const window=deviations.slice(Math.max(0,i-lookback),i);
   if(window.length===lookback&&window.every(finite)){
    const mean=window.reduce((sum,v)=>sum+v,0)/lookback;
    const variance=window.reduce((sum,v)=>sum+(v-mean)**2,0)/lookback;
    width=factor*Math.sqrt(variance);
   }
   week=currentWeek;
  }
  return width;
 });
 const upper=middle.map((v,i)=>widths[i]===null?null:v*(1+widths[i]));
 const lower=middle.map((v,i)=>widths[i]===null?null:v*(1-widths[i]));
 const eligible=bars.map((bar,i)=>({bar,i})).slice(-lookback).filter(({i})=>widths[i]!==null);
 const contained=eligible.filter(({bar,i})=>bar.high<=upper[i]&&bar.low>=lower[i]).length;
 return {middle,upper,lower,n,lookback,factor,coverageTarget:null,
  pctByBar:widths.map(v=>v===null?null:v*100),
  pct:width===null?null:width*100,sample:eligible.length,
  coverage:eligible.length?contained/eligible.length*100:null};
}
