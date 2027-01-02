import {useEffect,useState} from 'react';
import {Link,useParams} from 'react-router-dom';
import {api} from './api';
import {useAuth} from './auth';
import type {Race} from './api';
type Metrics=Record<string,number|number[]>;
type ModelScope={cutoffDate:string;historyCutoffDate:string;historyVersion:string;supportedMeets:string[];support:{meet:string;venue:string;supported:boolean}[]};
type Result={modelKind:string;disclaimer:string;scores:{horseId:number;horseName:string;score:number;knownStarts:number|null}[];info:{firstDate:string|null;cutoffDate:string;historyCutoffDate:string;historyVersion:string;supportedMeets:string[];trainingRaces:number|null;holdoutMetrics:Metrics|null;marketBaselineMetrics:Metrics|null}|null};
const pct=(m:Metrics|null|undefined,key:string)=>m&&typeof m[key]==='number'?(m[key] as number).toFixed(3):'—';
export function Prediction(){
 const {id}=useParams();const {user}=useAuth();
 const [race,setRace]=useState<Race|null>(null);
 const [scope,setScope]=useState<ModelScope|null>(null),[scopeError,setScopeError]=useState('');
 const [result,setResult]=useState<Result|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 useEffect(()=>{setResult(null);setError('');setRace(null);api<{race:Race}>('/races/'+id).then(d=>setRace(d.race)).catch(()=>setRace(null));},[id,user]);
 const real=!!race?.source?.startsWith('KRA_');
 useEffect(()=>{let active=true;setScope(null);setScopeError('');if(real)api<ModelScope>('/races/prediction-model').then(data=>{if(active)setScope(data);}).catch(()=>{if(active)setScopeError('모델 지원 범위와 전적 이력을 확인할 수 없습니다. 잠시 후 다시 시도하세요.');});return()=>{active=false;};},[real,id]);
 const supported=!!scope?.support.some(s=>s.venue===race?.venue&&s.supported);
 return <section><Link className="breadcrumb" to={'/races/'+id}>← 경주 상세</Link>
  <div className="eyebrow">{real?'EXPERIMENTAL · KRA OPEN DATA MODEL':'EXPERIMENTAL · SYNTHETIC DATA ONLY'}</div><h1>경주 예측 실험실</h1>
  {real
   ?<div className="notice">한국마사회 공개 자료(AI학습용 경주결과)로 학습한 실험 모델입니다. 배당 등 시장 정보는 입력에 넣지 않았습니다. 모델 학습과 전적 이력은 별도로 갱신하며 해당 경주 이전 날짜의 전적만 사용합니다. 점수는 입상 확률이 아니며 실제 결과나 수익을 보장하지 않습니다.</div>
   :<div className="notice">합성 데이터만으로 학습·평가한 실험 모델입니다. 실제 예측 능력은 검증되지 않았습니다. 점수는 입상 확률로 보장되지 않으며, 실제 결과나 수익을 보장하지 않습니다.</div>}
  <p className="sub">{real?'출주마의 보존 전적(한국마사회 마번 기준)·기수/조교사 과거 3위 이내 비율·부담중량·마체중·게이트·두수·나이·성별·거리를 입력으로 계산합니다.':'출주마의 해당 경주 이전 전적과 거리를 바탕으로 계산합니다.'}</p>
  {real&&<p className="small-note">완료 경주의 점수는 결과 자료를 이용한 사후 계산입니다. 당시 출주표·마체중의 공개 시각을 재현하지 않으며, 학습 기간 안의 경주는 학습에 포함됐을 수 있어 실제 사전 예측 성능으로 해석할 수 없습니다.</p>}
  {real&&scope&&<div className="model-scope"><p>경마장 지원 범위: {scope.support.map(s=>`${s.venue} ${s.supported?'실험 예측 지원':'미지원'}`).join(' · ')}</p><p className="small-note">가중치 학습 마감 {scope.cutoffDate} · 전적 이력 기준일 {scope.historyCutoffDate}</p>{!supported&&<p className="notice" role="status">이 경마장은 현재 모델의 학습 범위에 포함되지 않아 예측 점수를 제공하지 않습니다. 결과·전적 조회는 계속 이용할 수 있습니다.</p>}</div>}
  {real&&scopeError&&<p className="notice error" role="alert">{scopeError}</p>}
  {user?<button disabled={busy||(real&&!supported)} onClick={async()=>{setBusy(true);setError('');setResult(null);try{setResult(await api<Result>('/races/'+id+'/prediction',{method:'POST'}));}catch(e){setError((e as Error).message);}finally{setBusy(false);}}}>{busy?'점수 계산 중…':'출주마 예측 점수 계산 ↗'}</button>:<Link className="button" to="/login">로그인하고 예측 실험하기 ↗</Link>}
  {error&&<p className="notice error" role="alert">{error}</p>}
  {user&&result&&<div className="prediction-result"><h2>예측 점수 순위</h2><p className="sub">{result.disclaimer}</p>
   {result.info&&<div className="model-info"><p className="small-note">모델: {result.modelKind} · 학습 자료 {result.info.firstDate??'?'} ~ {result.info.cutoffDate} · 경주 {result.info.trainingRaces?.toLocaleString()??'?'}개</p>
    <p className="small-note">전적 이력 기준일 {result.info.historyCutoffDate} · {result.info.historyVersion==='embedded'?'초기 내장 이력을 사용 중입니다.':'가중치 학습과 별도로 갱신한 이력입니다.'} 아래 지표는 가중치 학습 당시 평가이며 새 이력의 평가 결과가 아닙니다.</p>
    <div className="table-wrap" role="region" aria-label="모델 홀드아웃 지표" tabIndex={0}><table><thead><tr><th scope="col">구분</th><th scope="col">ROC-AUC</th><th scope="col">AP</th><th scope="col">상위 3두 적중</th></tr></thead>
     <tbody><tr><th scope="row">이 모델(시장 정보 없음)</th><td>{pct(result.info.holdoutMetrics,'rocAuc')}</td><td>{pct(result.info.holdoutMetrics,'averagePrecision')}</td><td>{pct(result.info.holdoutMetrics,'top3Recall')}</td></tr>
     <tr><th scope="row">배당 순위만(시장 기준선)</th><td>{pct(result.info.marketBaselineMetrics,'rocAuc')}</td><td>{pct(result.info.marketBaselineMetrics,'averagePrecision')}</td><td>{pct(result.info.marketBaselineMetrics,'top3Recall')}</td></tr></tbody></table></div>
    <p className="small-note">홀드아웃은 학습 기간 마지막 20% 개최일의 결과이며 미래 성능 보장이 아닙니다. 시장 기준선은 결과 자료의 단승 배당 순위로 계산한 사후 비교이며, 예측 시점에 이용 가능했던 배당을 검증한 결과가 아닙니다. 상위 3두 적중은 실제 3위 이내 말 중 모델이 고른 3두에 포함된 비율입니다.</p></div>}
   {result.scores.map((s,i)=><div className="score-row" key={s.horseId}><span className="rank">{i+1}</span><Link to={'/horses/'+s.horseId}>{s.horseName} ↗</Link><meter min={0} max={1} value={s.score} aria-label={s.horseName+' 모델 점수'}/><b>{s.score.toFixed(3)}</b>{s.knownStarts!=null&&<small>{s.knownStarts===0?'보존 전적 없음':'보존 전적 '+s.knownStarts+'회'}</small>}</div>)}
  </div>}
 </section>;
}
