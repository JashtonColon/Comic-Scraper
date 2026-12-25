(()=>{const c=(n,...a)=>{const x=new XMLHttpRequest();x.open('POST','/_/'+n,false);x.send(a.join('\u0001'));return x.responseText};
const later=(n,d)=>setTimeout(()=>LB.on(n,d),30);window.__access=true;window.__night=false;window.__dl=[];
window.Native={hasAccess:()=>window.__access,askAccess(){window.__access=true;later('access',true)},night:()=>window.__night,load:n=>c('load',n),save:(n,j)=>c('save',n,j)==='true',
scan(f,e){later('scan',JSON.parse(c('scan',JSON.parse(f).join('\n'),e)))},volumes:()=>c('vols',''),listDirs:p=>c('dirs',p),remove:i=>c('remove',i)==='true',look(...a){window.__look=a},
saveThumb:(i,b)=>c('thumb',i,b)==='true',rarBegin:i=>c('rb',i)==='true',rarPage:(i,n,b)=>c('rp',i,n,b)==='true',rarEnd:i=>c('re',i)==='true',rarAbort(){c('ra','')},
http(r,u){const h=window.__http||{};const k=Object.keys(h).find(k=>u.startsWith(k));later('http',{req:r,ok:!!k,text:k?h[k]:'No answer from that address.'})},
download(r,u,n){window.__dl.push([u,n]);later('progress',{req:r,done:40,total:100});if(!window.__hold)setTimeout(()=>LB.on('downloaded',{req:r,file:n}),200)},browse(u){window.__site=u}}})();
