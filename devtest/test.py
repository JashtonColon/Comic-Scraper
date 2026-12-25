import asyncio,sys,json,time
from playwright.async_api import async_playwright
S=sys.argv[1]+'/shots/'
import os; os.makedirs(S,exist_ok=True)
res=[]
def ok(n,c,x=''): res.append(bool(c)); print(('PASS ' if c else 'FAIL ')+n,x if not c else '')
async def main():
  async with async_playwright() as p:
    b=await p.chromium.launch(); cx=await b.new_context(viewport={'width':392,'height':830},device_scale_factor=2,has_touch=True,is_mobile=True)
    await cx.add_init_script(path='devtest/shim.js'); pg=await cx.new_page(); errs=[]
    pg.on('pageerror',lambda e:errs.append(str(e))); pg.on('console',lambda m:errs.append(m.text) if m.type=='error' and '404' not in m.text and 'sandboxed' not in m.text else None)
    shot=lambda n:pg.screenshot(path=S+n+'.png')
    J=pg.evaluate; w=pg.wait_for_timeout
    await pg.goto('http://localhost:'+sys.argv[2]+'/'); await J("Native.save('state','{}');Native.save('settings','{}');Native.save('catalogs','[]')"); await pg.reload(); await w(2500)
    await shot('01-first')
    ok('finds all 22 books, ignores bank PDF',await J('books.length')==22,await J('books.length')); ok('no bank statement',not await J("books.some(b=>/Bank/.test(b.name))"))
    t=await J('books.map(b=>b.title)'); ok('clean titles','Red Static #1' in t and 'The Last Icehouse' in t,t)
    ok('RAR covers made',await J("Promise.all(series['Red Static'].map(b=>fetch('/thumb/'+b.id).then(r=>r.ok))).then(a=>a.every(Boolean))"))
    async def kind(q): return await J(f"fetch('/pages/'+books.find(b=>{q}).id).then(r=>r.json())")
    ok('zip named .cbr opens',(await kind("b.series==='Neon Courier'")).get('n')==14); ok('cbt',(await kind("b.ext==='cbt'")).get('n')==14); ok('pdf',(await kind("b.ext==='pdf'")).get('n')==8); ok('fake cbz explains',(await kind("b.name==='broken'")).get('kind')=='error')
    # reader
    hid=await J("series['Harbor Lights'][0].id"); await J(f"read('{hid}')"); await w(600)
    async def tap(x,y=400): await pg.touchscreen.tap(x,y)
    await tap(370); await w(350); ok('tap right turns',await J('R.i')==1); await tap(20); await w(350); ok('tap left goes back',await J('R.i')==0)
    cdp=await cx.new_cdp_session(pg)
    async def swipe(x0,x1,y=400):
      await cdp.send('Input.dispatchTouchEvent',{'type':'touchStart','touchPoints':[{'x':x0,'y':y}]})
      for i in range(1,7): await cdp.send('Input.dispatchTouchEvent',{'type':'touchMove','touchPoints':[{'x':x0+(x1-x0)*i/6,'y':y}]})
      await cdp.send('Input.dispatchTouchEvent',{'type':'touchEnd','touchPoints':[]})
    await swipe(300,80); await w(400); ok('swipe turns',await J('R.i')==1)
    for _ in range(4): await tap(370); await w(40)
    await w(400); ok('fast taps all count',await J('R.i')==5,await J('R.i')); ok('strip in place',await J("document.querySelector('.pg[data-i=\"5\"]').getBoundingClientRect().x")==0)
    await cdp.send('Input.dispatchTouchEvent',{'type':'touchStart','touchPoints':[{'x':150,'y':400,'id':0},{'x':240,'y':400,'id':1}]})
    for i in range(1,8): await cdp.send('Input.dispatchTouchEvent',{'type':'touchMove','touchPoints':[{'x':150-12*i,'y':400,'id':0},{'x':240+12*i,'y':400,'id':1}]})
    await cdp.send('Input.dispatchTouchEvent',{'type':'touchEnd','touchPoints':[]}); z=await J('R.z'); ok('pinch zooms',2<z<4,z); await shot('02-zoom')
    await swipe(200,120); ok('zoomed drag pans, no turn',await J('R.i')==5 and await J('R.x')<0)
    await tap(196); await w(60); await tap(196); await w(400); ok('double tap resets',await J('R.z')==1,await J('R.z'))
    await tap(196); await w(700); ok('middle tap shows controls',not await J('R.bare')); await shot('03-reader')
    await pg.locator('[data-act=mode]').click(); await w(500); await shot('04-mode'); await pg.locator('[data-m=rtl]').click(); await w(500); await tap(20); await w(400); ok('manga: left goes forward',await J('R.i')==6)
    await J("act.setmode({m:'scroll'})"); await w(900); ok('scroll keeps page',await J('R.i')==6,await J('R.i')); await J("$('#roll').scrollBy(0,1400)"); await w(500); ok('scroll tracks page',await J('R.i')>6,await J('R.i')); await shot('05-scroll')
    await J("act.setmode({m:'ltr'})"); await J("LB.on('key',1)"); await w(300); i=await J('R.i')
    await J('LB.back()'); await w(200); await pg.reload(); await w(1500); ok('place survives restart',await J(f"st('{hid}').p")==i); 
    # finish + next
    await J(f"read('{hid}')"); await w(300); await J('R.i=12;show()'); await w(100); await J('turn(1)'); await w(400); await J('turn(1)'); await w(700); ok('end card',await J("!!$('.over .next')")); await pg.locator('.over [data-n="4"]').click(); await w(400); await shot('06-end'); ok('rated & finished',await J(f"st('{hid}').stars===4&&st('{hid}').done"))
    await pg.locator('.over [data-act=read]').click(); await w(700); ok('next issue opens',await J('R.b.no')==2); await J('turn(1)'); await w(300); await J('leave()')
    # rar
    rid=await J("series['Red Static'][0].id"); await J(f"read('{rid}')"); await w(2500); ok('real RAR opens',await J('R&&R.n')==14,await J('R&&R.n')); await J('R.i=4;show()'); await w(300); await J('leave()')
    # epub
    e=await J("books.find(b=>b.ext==='epub').id"); await J(f"read('{e}')"); await w(900); await shot('07-epub'); ok('epub 3 chapters',await J('R.n')==3); ok('book scripts blocked',not await J('window.PWNED')); await J("$('#chapter').contentDocument.scrollingElement.scrollTop=500"); await w(300); ok('epub place',0<await J('R.i')<1,await J('R.i')); f=await J('R.i'); await J('leave()'); await J(f"read('{e}')"); await w(700); ok('epub resumes',abs(await J('R.i')-f)<.03,(f,await J('R.i'))); await J('leave()')
    x=await J("books.find(b=>b.name==='broken').id"); await J(f"read('{x}')"); await w(400); await shot('08-broken'); await J("$('[data-act=leave]').click()")
    # populate
    await J("""(()=>{const g=(s,i,o)=>mark(series[s][i].id,o);g('Neon Courier',0,{done:true,stars:5,at:5,p:13,n:14});g('Neon Courier',1,{done:true,stars:4,at:6,p:13,n:14});g('Moss and Bramble',0,{at:Date.now()+1,p:6,n:14,stars:3});g('Harbor Lights',1,{at:Date.now()+3,p:5,n:14});g('Red Static',0,{at:Date.now()+2,p:4,n:14});mark(books.find(b=>b.ext==='epub').id,{at:9});flush();render();view.scrollTop=0})()"""); await w(1200); await shot('10-home'); await J('view.scrollTop=560'); await w(300); await shot('11-home2')
    await J("act.tab({t:'library'})"); await w(900); await shot('12-library'); await pg.fill('#q','moss bra'); await w(200); ok('search',await J("document.querySelectorAll('#found .book').length")==1); await pg.fill('#q','')
    await J("act.group()"); await w(500); await shot('13-issues'); await J("act.group();set.sort='stars';render()"); ok('sort by rating',await J("$('#found .name').textContent")=='Neon Courier',await J("$('#found .name').textContent")); await J("set.sort='name'")
    await J("push('series','Harbor Lights')"); await w(500); await shot('14-series'); await J(f"info('{hid}')"); await w(500); await shot('15-info'); await J('LB.back();LB.back()')
    await J('settings()'); await w(500); await shot('16-settings'); await J('close()'); await J("folders()"); await w(500); await shot('17-folders'); await J("act.cd({p:at+'/Documents'})"); await J('act.usefolder()'); await w(500); ok('picked folder adds PDFs',await J("books.some(b=>/Bank/.test(b.name))")); await J('act.dropfolder({i:0})'); await w(400); await J('close()'); ok('removed again',not await J("books.some(b=>/Bank/.test(b.name))"))
    await J("act.tab({t:'get'})"); await w(300); await shot('18-get')
    await J("""window.__http={'https://archive.org/metadata/pa-comics':JSON.stringify({files:[{name:'Atomic_Attack_05.cbz',size:'27482104'},{name:'Atomic_Attack_05.pdf',size:'4830513'},{name:'Atomic_Attack_06.cbz',size:'25482104'},{name:'Atomic_Attack_05.epub'}]}),'http://nas/opds':'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Series &lt;img src=x onerror=window.XSS=1&gt;</title><link type="application/atom+xml" href="/opds/s"/></entry><entry><title>Issue 1</title><author><name>Ann</name></author><link rel="http://opds-spec.org/acquisition" type="application/vnd.comicbook+zip" href="/f/1"/></entry></feed>'};window.__hold=true;act.pick({i:0})"""); await w(300); ok('pick lists cbz over pdf',await J("stack[0].a.items.length")==2 and await J("stack[0].a.items[0].dl")=='https://archive.org/download/pa-comics/Atomic_Attack_05.cbz'); await pg.locator('[data-act=feeditem]').first.click(); await w(300); await shot('19-download'); await J("window.__hold=false")
    await J("LB.back();catalogs=[{name:'Home server',url:'http://nas/opds'}];act.cat({i:0})"); await w(400); ok('opds parsed',await J("stack[0].a.items.length")==2 and await J("stack[0].a.items[1].dl")=='http://nas/f/1'); ok('feed text is escaped',not await J('window.XSS')); await J('act.addcat()'); await w(500); await shot('20-connect'); await J('close();LB.back()')
    d=await J("series['Moss and Bramble'][2].id"); await J(f"act.ask({{id:'{d}'}})"); await J(f"act.del({{id:'{d}'}})"); ok('delete',await J("series['Moss and Bramble'].length")==2)
    await J("window.__night=true;LB.on('night',true);act.tab({t:'home'})"); await w(700); await shot('21-dark'); await J("info(books.find(b=>b.series==='Red Static').id)"); await w(500); await shot('22-dark-info'); await J('close()')
    await pg.set_viewport_size({'width':1100,'height':760}); await J('render()'); await w(700); await shot('23-tablet')
    await pg.set_viewport_size({'width':392,'height':830}); await J("__access=false;render()"); await shot('24-welcome')
    print('page errors:',errs); print(sum(res),'of',len(res),'passed'); await b.close()
asyncio.run(main())
