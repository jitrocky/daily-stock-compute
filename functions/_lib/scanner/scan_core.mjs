import {analyze,ema,sizePosition,elderAutoEnvelope} from './core.mjs';
import {createInterface} from 'node:readline';
import {pathToFileURL} from 'node:url';

export function classifyAnalysis(a,direction='long'){
 if(a.trend!==(direction==='long'?'up':'down'))return 'filtered';
 if(a.status==='observed')return 'observed';
 if(a.status==='pending'&&!a.pullback)return 'active-watch';
 if(a.status==='pending'&&a.pullback){
  if(![a.entry,a.swingStop,a.atrStop].every(v=>Number.isFinite(v)&&v>0)||[a.swingStop,a.atrStop].some(stop=>direction==='long'?stop>=a.entry:stop<=a.entry))return 'invalid-stops';
  return 'match';
 }return 'filtered';
}
export function evaluateQuote(data,direction='long'){
 const a=analyze(data.bars,{asOf:data.scanDate,direction,atrPeriod:14,lookback:10,atrMultiple:2,tick:.01,bufferTicks:1});
 const priceEma13=ema(a.bars.map(bar=>bar.close),13).at(-1);
 const passesPriceEma=Number.isFinite(priceEma13)&&(direction==='long'?a.last.close<priceEma13:a.last.close>priceEma13);
 const setup=classifyAnalysis(a,direction);
 const classification=setup==='match'&&!passesPriceEma?'filtered':setup;
 const plans=data.sizing?Object.fromEntries(['swing','atr'].map(method=>{const stop=method==='swing'?a.swingStop:a.atrStop;try{return [method,sizePosition({entry:a.entry,stop,direction,...data.sizing,fx:1})];}catch(e){return [method,{shares:null,error:e.message}];}})):null;
 const recent=a.bars.slice(-20),turnover=recent.reduce((sum,b)=>sum+b.close*b.volume,0)/recent.length;
 // Elder profit target: opposite AutoEnvelope band (EMA22, 100-day deviation
 // stdev x2.7, width reset weekly) -- long takes profit at the upper band,
 // short at the lower band. If that band is not beyond the pending entry
 // (price already extended past the channel), fall back to a volatility
 // measured move of entry +/- 2xATR14 (same ATR multiple as the ATR stop).
 const env=elderAutoEnvelope(a.bars),channelUpper=env.upper.at(-1),channelLower=env.lower.at(-1);
 const band=direction==='long'?channelUpper:channelLower;
 const bandValid=Number.isFinite(band)&&(direction==='long'?band>a.entry:band<a.entry);
 const rawTarget=bandValid?band:a.entry+(direction==='long'?1:-1)*2*a.atr;
 const target=Math.round(rawTarget*100)/100;
 const targetMethod=bandValid?(direction==='long'?'autoEnvelopeUpper':'autoEnvelopeLower'):'atr2x';
 const targetPct=(target/a.last.close-1)*100;
 return {symbol:data.symbol,name:data.name,currency:data.currency,quoteSource:data.source,dataDate:a.last.date,
  direction,classification,priceEma13,swingShares:plans?.swing.shares??null,atrShares:plans?.atr.shares??null,sizing:plans,sizingParameters:data.sizing??null,trend:a.trend,force:a.force.at(-1),status:a.status,
  entry:a.entry,target,targetPct,targetMethod,channelUpper,channelLower,swingStop:a.swingStop,atrStop:a.atrStop,atr:a.atr,
  weeklyNow:a.weeklyNow,weeklyPrev:a.weeklyPrev,weekDate:a.weekDate,weeklyIsDeveloping:a.weeklyIsDeveloping,
  avg20Turnover:turnover,lastClose:a.last.close,
  swingDistance:Math.abs(a.entry-a.swingStop),atrDistance:Math.abs(a.entry-a.atrStop)};
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
 const input=createInterface({input:process.stdin,crlfDelay:Infinity});
 for await(const line of input){
  try{const data=JSON.parse(line);process.stdout.write(JSON.stringify({ok:true,result:{...evaluateQuote(data),short:evaluateQuote(data,'short')}})+'\n');}
  catch(e){process.stdout.write(JSON.stringify({ok:false,error:e.message})+'\n');}
 }
}
