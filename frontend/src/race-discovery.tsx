import {useState} from 'react';
import {Link, useSearchParams} from 'react-router-dom';
import {useLoad, type Page, type Race} from './api';
import {raceStatus, sourceLabel} from './racing';

export type HomeRaces = {
 asOfDate:string; timeZone:string; totalRaces:number;
 upcoming:Race[]; recentResults:Race[];
};

function RaceCard({race:r}:{race:Race}) {
 return <Link className="race-card" to={'/races/'+r.id}>
  <div className="card-top"><time dateTime={r.raceDate}>{r.raceDate}{r.startTime&&' · '+r.startTime.slice(0,5)}</time><span className="pill">{raceStatus[r.status]||r.status}</span></div>
  <h3>{r.name}</h3><p>{r.venue} · {sourceLabel(r.source)}</p>
  <div className="card-bottom"><span>{r.surface} · {r.distance.toLocaleString()}m</span><b>↗</b></div>
 </Link>;
}

export function HomeRaceSections({data,error}:{data:HomeRaces|null;error:string}) {
 const sections = [
  {key:'upcoming',title:'예정 경주',eyebrow:'UPCOMING RACES',races:data?.upcoming,
   empty:'오늘 이후 등록된 예정 경주가 없습니다.',
   query:new URLSearchParams({status:'SCHEDULED',from:data?.asOfDate||'',direction:'asc'})},
  {key:'results',title:'최근 확정 결과',eyebrow:'OFFICIAL RESULTS',races:data?.recentResults,
   empty:'확정된 경주 결과가 없습니다.',
   query:new URLSearchParams({status:'OFFICIAL',to:data?.asOfDate||'',direction:'desc'})}
 ];
 return <>{sections.map(s=><section key={s.key} aria-labelledby={'home-'+s.key}>
  <div className="section-title"><div><div className="eyebrow">{s.eyebrow}</div><h2 id={'home-'+s.key}>{s.title}</h2></div>
   {data&&<Link to={'/races?'+s.query}>전체 {s.title} 보기 ↗</Link>}</div>
  {data&&<p className="small-note">한국 시간 {data.asOfDate} 기준 · {s.key==='upcoming'?'오늘을 포함한 출전 예정, 이른 개최일순':'오늘까지 결과가 확정된 경주, 최신 개최일순'}</p>}
  {error?<p className="notice error" role="alert">{error}</p>:!data?<p className="notice" role="status">경주를 불러오는 중입니다…</p>:
   s.races?.length?<div className="race-grid">{s.races.map(r=><RaceCard key={r.id} race={r}/>)}</div>:<p className="notice">{s.empty}</p>}
 </section>)}</>;
}

const fields = ['q','date','from','to','venue','status','source','direction'] as const;

function RaceFilters({params,venues,onSearch,onReset}:{
 params:URLSearchParams;venues:string[];onSearch:(next:URLSearchParams)=>void;onReset:()=>void;
}) {
 const [values,setValues]=useState(()=>Object.fromEntries(fields.map(k=>[k,params.get(k)||(k==='direction'?'desc':'')]))) ;
 const [error,setError]=useState('');
 const change=(key:string,value:string)=>{setValues(v=>({...v,[key]:value}));setError('');};
 return <form className="race-filters" onSubmit={event=>{
  event.preventDefault();
  if(values.from&&values.to&&values.from>values.to){setError('시작일은 종료일보다 늦을 수 없습니다.');return;}
  const next=new URLSearchParams();
  for(const key of fields){if(values[key])next.set(key,values[key]);}
  onSearch(next);
 }}>
  <label className="race-query" htmlFor="race-search">경주명<input id="race-search" value={values.q} maxLength={150} placeholder="경주명 전체 또는 일부" onChange={e=>change('q',e.target.value)}/></label>
  <label htmlFor="race-venue">경마장<select id="race-venue" value={values.venue} onChange={e=>change('venue',e.target.value)}>
   <option value="">전체 경마장</option>{values.venue&&!venues.includes(values.venue)&&<option value={values.venue}>{values.venue}</option>}
   {venues.map(v=><option key={v} value={v}>{v}</option>)}
  </select></label>
  <label htmlFor="race-date">개최일<input id="race-date" type="date" value={values.date} onChange={e=>change('date',e.target.value)}/></label>
  <label htmlFor="race-from">시작일<input id="race-from" type="date" value={values.from} onChange={e=>change('from',e.target.value)}/></label>
  <label htmlFor="race-to">종료일<input id="race-to" type="date" value={values.to} onChange={e=>change('to',e.target.value)}/></label>
  <label htmlFor="race-status">진행 상태<select id="race-status" value={values.status} onChange={e=>change('status',e.target.value)}>
   <option value="">전체 상태</option>{Object.entries(raceStatus).map(([key,label])=><option key={key} value={key}>{label}</option>)}
  </select></label>
  <label htmlFor="race-source">자료 출처<select id="race-source" value={values.source} onChange={e=>change('source',e.target.value)}>
   <option value="">전체 출처</option><option value="KRA">한국마사회</option><option value="SYNTHETIC">가상 샘플</option><option value="OTHER">기타 자료</option>
  </select></label>
  <label htmlFor="race-order">정렬<select id="race-order" value={values.direction} onChange={e=>change('direction',e.target.value)}>
   <option value="desc">최신 개최일순</option><option value="asc">이른 개최일순</option>
  </select></label>
  <div className="race-filter-actions"><button>검색 ↗</button><button type="button" className="secondary" onClick={onReset}>초기화</button>
   <span>기간은 시작일·종료일을 포함합니다. 개최일을 지정하면 해당 날짜로 더 좁힙니다.</span></div>
  {error&&<p className="notice error" role="alert">{error}</p>}
 </form>;
}

export function RaceList() {
 const [params,setParams]=useSearchParams();
 const page=Number(params.get('page')||0);
 const query=new URLSearchParams();
 for(const key of fields){const value=params.get(key);if(value)query.set(key,value);}
 query.set('page',String(page));
 const {data,error}=useLoad<Page<Race>>('/races?'+query);
 const venues=useLoad<string[]>('/races/venues');
 const move=(nextPage:number)=>{const next=new URLSearchParams(query);next.set('page',String(nextPage));setParams(next);};
 return <section><div className="eyebrow">RACES & RESULTS</div><h1>경주와 그 순간의 기록</h1>
  <p className="sub">경마장·기간·진행 상태·자료 출처를 조합해 경주를 찾아보세요.</p>
  <RaceFilters key={params.toString()} params={params} venues={venues.data||[]} onSearch={setParams} onReset={()=>setParams({})}/>
  {venues.error&&<p className="small-note" role="status">경마장 목록을 불러오지 못했습니다. 다른 조건으로 검색하거나 새로고침해 주세요.</p>}
  <div className="list-top"><span>총 <b>{data?.totalElements??'—'}</b>경주 · 페이지당 20건</span><span>조건을 적용한 주소를 공유할 수 있습니다.</span></div>
  {error?<p className="notice error" role="alert">{error}</p>:!data?<p className="notice" role="status">데이터를 불러오는 중입니다…</p>:null}
  {data?.content.length===0&&<p className="notice">검색 결과가 없습니다</p>}
  <h2 className="sr">경주 목록</h2><div className="race-grid">{data?.content.map(r=><RaceCard key={r.id} race={r}/>)}</div>
  {data&&<div className="pager"><button disabled={page===0} onClick={()=>move(page-1)}>← 이전</button><span>{page+1} / {Math.max(data.totalPages,1)}</span><button disabled={page+1>=data.totalPages} onClick={()=>move(page+1)}>다음 →</button></div>}
 </section>;
}
