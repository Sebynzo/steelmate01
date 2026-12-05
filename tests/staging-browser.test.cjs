const {chromium}=require('playwright');
const {spawn,spawnSync}=require('node:child_process');
const {mkdtempSync,rmSync,mkdirSync}=require('node:fs');
const {tmpdir}=require('node:os');
const path=require('node:path'),assert=require('node:assert/strict'),net=require('node:net');

async function main(){
  const dir=mkdtempSync(path.join(tmpdir(),'steelmate-seed-')),db=path.join(dir,'test.sqlite3');
  const python=process.env.PYTHON||'python';
  const fixture=spawnSync(python,['-c',"from app.store import Store; from app.seed import seed_demo; import sys; s=Store(sys.argv[1]); seed_demo(s); s.create_user({'name':'Recovery tester','email':'recover@example.test','password':'original-browser-password'})",db],{encoding:'utf8'});
  assert.equal(fixture.status,0,fixture.stderr);
  const probe=net.createServer();await new Promise(resolve=>probe.listen(0,'127.0.0.1',resolve));
  const port=probe.address().port;await new Promise(resolve=>probe.close(resolve));
  const server=spawn(python,['-m','app.server','--db',db,'--port',String(port)],{stdio:['ignore','inherit','inherit']});
  let browser,page;
  try{
    const base='http://127.0.0.1:'+port;
    let ready=false;
    for(let i=0;i<100;i++){try{if((await fetch(base+'/api/catalog')).ok){ready=true;break;}}catch{}await new Promise(r=>setTimeout(r,100));}
    assert.ok(ready,'server startup');
    browser=await chromium.launch({headless:true,...(process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH?{executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH}:{})});
    page=await browser.newPage({viewport:{width:1440,height:1000}});page.setDefaultTimeout(10000);
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    await page.goto(base+'/#listing');
    await page.locator('.product-card').first().waitFor();
    assert.equal(await page.locator('.product-card').count(),5);
    assert.equal(await page.getByText('Sample draft monitor',{exact:true}).count(),0);
    assert.equal(await page.locator('.product-card:has-text("out of stock") [data-action="add"]').isDisabled(),true);
    await page.locator('.product-card').filter({has:page.locator('h3',{hasText:'Sample dual dash camera'})}).locator('[data-route="product"]').first().click();
    await page.locator('.gallery-main img').waitFor();
    assert.ok(await page.locator('.gallery-main img').evaluate(img=>img.complete&&img.naturalWidth>0));
    await page.locator('[name="variant_id"]').selectOption({label:'64 GB sample · £169.95'});
    await page.locator('[data-form="add"] button').click();
    await page.locator('.header-actions [data-route="cart"]').click();
    await page.getByText('£174.90',{exact:true}).waitFor();
    await page.setViewportSize({width:390,height:844});
    await page.locator('.device-stage.mobile').waitFor();
    await page.getByText('£174.90',{exact:true}).waitFor();
    await page.locator('.cart-item [data-action="remove"]').click();
    await page.getByText('Your basket is empty.',{exact:true}).waitFor();
    await page.locator('.header-actions [data-route="auth"]').click();
    await page.locator('[data-form="login"] [name="email"]').fill('recover@example.test');
    await page.locator('[data-form="login"] [name="password"]').fill('original-browser-password');
    await page.locator('[data-form="login"] button[type="submit"]').click();
    await page.locator('.welcome-card').waitFor();
    // Generate a fixture reset token server-side; SMTP transport is separately tested.
    const reset=spawnSync(python,['-c',"from app.store import Store; import sys; print(Store(sys.argv[1]).request_reset('recover@example.test')['token'])",db],{encoding:'utf8'});
    assert.equal(reset.status,0,reset.stderr);
    const token=reset.stdout.trim();
    await page.goto(base+'/#reset?token='+token);
    await page.locator('[data-form="reset"]').waitFor();
    assert.ok(!page.url().includes(token),'reset token removed from address bar');
    await page.locator('[data-form="reset"] [name="password"]').fill('new-browser-recovery-password');
    await page.locator('[data-form="reset"] button[type="submit"]').click();
    await page.getByText('Password reset. Sign in with your new password.',{exact:true}).waitFor();
    await page.locator('[data-form="login"] [name="email"]').fill('recover@example.test');
    await page.locator('[data-form="login"] [name="password"]').fill('new-browser-recovery-password');
    await page.locator('[data-form="login"] button[type="submit"]').click();
    await page.locator('.welcome-card').waitFor();
    await page.goto(base+'/#cms-dashboard');
    await page.getByText('CMS is desktop only',{exact:true}).waitFor();
    assert.deepEqual(errors,[]);
    console.log('Seeded browser workflow passed: sample catalogue, image delivery, variants, out-of-stock, mobile cart, recovery UI and CMS desktop boundary.');
  }catch(error){
    mkdirSync('test-results',{recursive:true});
    if(page)await page.screenshot({path:'test-results/seeded-browser-failure.png',fullPage:true}).catch(()=>{});
    throw error;
  }finally{
    if(browser)await browser.close();
    if(server.exitCode===null&&server.signalCode===null){const exited=new Promise(r=>server.once('exit',r));server.kill();await exited;}
    rmSync(dir,{recursive:true,force:true});
  }
}
main().catch(e=>{console.error(e);process.exitCode=1;});
