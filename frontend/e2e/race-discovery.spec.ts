import {test,expect,type Page} from '@playwright/test';

const race=(id:number,status='OFFICIAL')=>({id,name:'서울 경주 '+id,raceDate:'2027-01-02',venue:'서울',distance:1600,surface:'더트',startTime:'15:30:00',raceClass:null,weather:null,going:null,status,source:status==='SCHEDULED'?'KRA_API72_2':'KRA_API214_1'});

async function catalog(page:Page,home:unknown={asOfDate:'2027-01-02',timeZone:'Asia/Seoul',totalRaces:25,upcoming:[race(100,'SCHEDULED')],recentResults:[race(99)]}){
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url());
  if(url.pathname==='/api/races/home')return route.fulfill({json:home});
  if(url.pathname==='/api/races/venues')return route.fulfill({json:['서울','부산경남','제주']});
  if(url.pathname==='/api/races'){
   const pageNumber=Number(url.searchParams.get('page')||0);
   return route.fulfill({json:{content:Array.from({length:pageNumber===0?20:2},(_,i)=>race(pageNumber*20+i+1)),page:pageNumber,totalPages:2,totalElements:22}});
  }
  return route.fulfill({json:{content:[],page:0,totalPages:0,totalElements:40}});
 });
}

test('race filters persist through pagination, reload, reset and browser history',async({page})=>{
 await catalog(page);await page.goto('/races');
 await page.getByLabel('경주명',{exact:true}).fill('서울');
 await page.getByRole('combobox',{name:'경마장',exact:true}).selectOption('서울');
 await page.getByLabel('시작일',{exact:true}).fill('2027-01-01');
 await page.getByLabel('종료일',{exact:true}).fill('2027-01-31');
 await page.getByRole('combobox',{name:'진행 상태',exact:true}).selectOption('OFFICIAL');
 await page.getByRole('combobox',{name:'자료 출처',exact:true}).selectOption('KRA');
 await page.getByRole('combobox',{name:'정렬',exact:true}).selectOption('asc');
 const response=page.waitForResponse(r=>r.url().includes('/api/races?')&&new URL(r.url()).searchParams.get('source')==='KRA');
 await page.getByRole('button',{name:'검색 ↗',exact:true}).click();
 const query=new URL((await response).url()).searchParams;
 for(const [key,value] of Object.entries({q:'서울',venue:'서울',from:'2027-01-01',to:'2027-01-31',status:'OFFICIAL',source:'KRA',direction:'asc'}))expect(query.get(key)).toBe(value);
 await page.getByRole('button',{name:'다음 →',exact:true}).click();await expect(page).toHaveURL(/page=1/);
 await expect(page.locator('.race-card')).toHaveCount(2);
 await page.reload();await expect(page.getByRole('combobox',{name:'경마장',exact:true})).toHaveValue('서울');
 await expect(page.getByLabel('시작일',{exact:true})).toHaveValue('2027-01-01');
 await expect(page.getByRole('combobox',{name:'진행 상태',exact:true})).toHaveValue('OFFICIAL');
 await expect(page.getByRole('combobox',{name:'자료 출처',exact:true})).toHaveValue('KRA');
 await page.getByRole('button',{name:'초기화',exact:true}).click();await expect(page).toHaveURL(/\/races$/);
 await expect(page.getByLabel('경주명',{exact:true})).toHaveValue('');
 await page.goBack();await expect(page.getByLabel('경주명',{exact:true})).toHaveValue('서울');
 await expect(page.getByRole('combobox',{name:'자료 출처',exact:true})).toHaveValue('KRA');
 await page.getByLabel('종료일',{exact:true}).fill('2026-12-31');
 await page.getByRole('button',{name:'검색 ↗',exact:true}).click();
 await expect(page.getByRole('alert')).toHaveText('시작일은 종료일보다 늦을 수 없습니다.');
 await page.getByLabel('종료일',{exact:true}).fill('2027-01-31');
 await page.setViewportSize({width:375,height:812});
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBeTruthy();
 await page.screenshot({path:'../.runtime/race-filters-mobile.png',fullPage:true});
});

test('home separates scheduled races from official results and links to matching filters',async({page})=>{
 await catalog(page);await page.goto('/');
 const upcoming=page.getByRole('region',{name:'예정 경주',exact:true});
 const recent=page.getByRole('region',{name:'최근 확정 결과',exact:true});
 await expect(upcoming.locator('.race-card')).toHaveCount(1);await expect(recent.locator('.race-card')).toHaveCount(1);
 await expect(upcoming).toContainText('서울 경주 100');await expect(upcoming).toContainText('출전 예정');
 await expect(recent).toContainText('서울 경주 99');await expect(recent).toContainText('결과 확정');
 await expect(recent).not.toContainText('서울 경주 100');
 await upcoming.getByRole('link',{name:'전체 예정 경주 보기 ↗'}).click();
 await expect(page.getByRole('combobox',{name:'진행 상태',exact:true})).toHaveValue('SCHEDULED');
 await expect(page.getByLabel('시작일',{exact:true})).toHaveValue('2027-01-02');
 await expect(page.getByRole('combobox',{name:'정렬',exact:true})).toHaveValue('asc');
 await page.goto('/');await page.getByRole('link',{name:'전체 최근 확정 결과 보기 ↗'}).click();
 await expect(page.getByRole('combobox',{name:'진행 상태',exact:true})).toHaveValue('OFFICIAL');
 await expect(page.getByLabel('종료일',{exact:true})).toHaveValue('2027-01-02');
 await page.goto('/');await page.setViewportSize({width:375,height:812});
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBeTruthy();
 await page.screenshot({path:'../.runtime/home-race-sections-mobile.png',fullPage:true});
});

test('home shows separate empty states and API failures without inventing races',async({page})=>{
 await catalog(page,{asOfDate:'2027-01-02',timeZone:'Asia/Seoul',totalRaces:0,upcoming:[],recentResults:[]});
 await page.goto('/');await expect(page.getByText('오늘 이후 등록된 예정 경주가 없습니다.',{exact:true})).toBeVisible();
 await expect(page.getByText('확정된 경주 결과가 없습니다.',{exact:true})).toBeVisible();
 await expect(page.locator('.race-card')).toHaveCount(0);
 await page.route('**/api/races/home',route=>route.fulfill({status:503,json:{message:'경주 정보를 불러올 수 없습니다.'}}));
 await page.reload();await expect(page.getByRole('region',{name:'예정 경주',exact:true}).getByRole('alert')).toContainText('경주 정보를 불러올 수 없습니다.');
 await expect(page.getByRole('region',{name:'최근 확정 결과',exact:true}).getByRole('alert')).toContainText('경주 정보를 불러올 수 없습니다.');
});
