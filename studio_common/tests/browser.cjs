'use strict';
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const assert=require('node:assert/strict');
const paths=[__dirname,path.dirname(process.execPath),path.resolve(path.dirname(process.execPath),'..')];
const {chromium}=require(require.resolve('playwright',{paths}));
async function offline(run){
  let browser,last;
  for(const channel of process.platform==='win32'?['msedge','chrome',undefined]:[undefined,'chrome']){
    try{
      browser=await chromium.launch({channel,headless:true,args:['--disable-background-networking','--disable-extensions']});
      break;
    }catch(err){last=err;}
  }
  if(!browser)throw last;
  const errors=[];
  try{
    const page=await browser.newPage({viewport:{width:1440,height:900}});
    page.on('pageerror',e=>{errors.push(e.message);console.error(e);});
    await page.route(/^https?:/,r=>{errors.push(r.request().url());return r.abort();});
    page.setDefaultTimeout(9000);
    const open=async file=>page.goto(pathToFileURL(path.resolve(file)).href);
    const result=await run(page,open);
    assert.deepEqual(errors,[]);
    return result;
  }finally{await browser.close();}
}
module.exports={offline};
