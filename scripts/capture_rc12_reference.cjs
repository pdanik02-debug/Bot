const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const [source,output,width="1600",height="900"] = process.argv.slice(2);
(async () => {
  fs.mkdirSync(output,{recursive:true});
  const browser=await chromium.launch({channel:'msedge',args:['--no-sandbox','--disable-dev-shm-usage']});
  const page=await browser.newPage({viewport:{width:Number(width),height:Number(height)},offline:true});
  await page.route('**/*',route=>route.abort());
  await page.setContent(fs.readFileSync(source,'utf8'));
  const items=await page.evaluate(()=>[
    ...Object.entries(routes).flatMap(([page,tabs])=>tabs.map(tab=>({page,tab}))),
    {page:'events',tab:'new-regular'},{page:'events',tab:'new-capt'}
  ]);
  for(const [index,item] of items.entries()){
    item.code=await page.evaluate(({page,tab})=>{state.page=page;state.tab=tab;render();return code()},item);
    await page.screenshot({path:path.join(output,String(index+1).padStart(2,'0')+'.png'),animations:'disabled'});
  }
  fs.writeFileSync(path.join(output,'routes.json'),JSON.stringify(items,null,2));
  await browser.close();
})().catch(e=> {console.error(e);process.exit(1)});
