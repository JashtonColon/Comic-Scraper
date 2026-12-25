"""Draws original placeholder comics in every supported format for testing."""
import cairocffi as c, random, math, io, os, sys, zipfile, tarfile, subprocess, textwrap
from PIL import Image
root=sys.argv[1]; W,H=900,1370
def rgb(h): return [int(h[i:i+2],16)/255 for i in (1,3,5)]
def poly(x,p,col):
    x.move_to(*p[0]); [x.line_to(*q) for q in p[1:]]; x.close_path(); x.set_source_rgb(*rgb(col)); x.fill()
def scene(x,X,Y,w,h,pal,r,kind,hero=True):
    x.save(); x.rectangle(X,Y,w,h); x.clip(); g=c.LinearGradient(0,Y,0,Y+h); g.add_color_stop_rgb(0,*rgb(pal[0])); g.add_color_stop_rgb(1,*rgb(pal[1])); x.set_source(g); x.paint()
    sx,sy,sr=X+w*r.uniform(.25,.75),Y+h*r.uniform(.2,.4),min(w,h)*r.uniform(.14,.24); x.arc(sx,sy,sr,0,7); x.set_source_rgb(*rgb(pal[2])); x.fill()
    for d in range(3):
        col=pal[3+d]; base=Y+h*(.55+.14*d); pts=[(X,Y+h)]
        if kind=='city':
            q=X-20
            while q<X+w: bw=w*r.uniform(.07,.17); top=base-h*r.uniform(0,.3); pts+=[(q,top),(q+bw,top)]; q+=bw
        elif kind=='sea': pts+=[(X+i*w/60,base+h*.12+math.sin(i*.5+d*2)*h*.02) for i in range(61)]
        else:
            q=X
            while q<X+w*1.1: pts.append((q,base+h*r.uniform(-.16,.1))); q+=w*r.uniform(.08,.2)
        pts.append((X+w,Y+h)); poly(x,pts,col)
        if kind=='city' and d==2:
            for _ in range(int(w*h/6000)): x.rectangle(X+r.random()*w,Y+h*r.uniform(.8,.98),6,9); x.set_source_rgb(*rgb(pal[2])); x.fill()
    if hero:
        s=h*r.uniform(.3,.46); a,b=X+w*r.uniform(.3,.7),Y+h*.99
        poly(x,[(a-s*.12,b),(a-s*.16,b-s*.6),(a,b-s*.72),(a+s*.16,b-s*.6),(a+s*.12,b)],pal[6]); poly(x,[(a-s*.14,b-s*.62),(a-s*.6,b-s*.35),(a-s*.45,b-s*.1),(a-s*.1,b-s*.3)],pal[7])
        x.arc(a,b-s*.82,s*.12,0,7); x.set_source_rgb(*rgb(pal[6])); x.fill()
    x.restore()
def text(x,s,X,Y,size,col,maxw=None):
    x.select_font_face('League Gothic'); x.set_font_size(size)
    if maxw:
        e=x.text_extents(s)[2]
        if e>maxw: x.set_font_size(size*maxw/e)
    x.move_to(X,Y); x.set_source_rgb(*rgb(col)); x.show_text(s)
def out(sf,fmt='JPEG'):
    im=Image.frombuffer('RGBA',(W,H),bytes(sf.get_data()),'raw','BGRA',0,1).convert('RGB'); b=io.BytesIO(); im.save(b,fmt,quality=85); return b.getvalue()
def cover(t,n,pal,kind,seed):
    sf=c.ImageSurface(c.FORMAT_ARGB32,W,H); x=c.Context(sf); scene(x,0,0,W,H,pal,random.Random(seed),kind); lines=t.upper().split('|'); y=60
    for l in lines:
        x.select_font_face('League Gothic'); x.set_font_size(100); size=min(330,100*(W-90)/x.text_extents(l)[2]); y+=size*.74; text(x,l,48,y,size,pal[8]); y+=26
    x.rectangle(0,H-110,150,110); x.set_source_rgb(1,1,1); x.fill(); text(x,str(n),40,H-24,96,'#111111'); return out(sf)
SAY=['Something moved out there.','We should have turned back.','Hold on to the rope!','Is that the signal?','Not tonight.','Listen. It stopped.','You came back for me.','Run!']
def page(pal,kind,seed,n):
    r=random.Random(seed*100+n); sf=c.ImageSurface(c.FORMAT_ARGB32,W,H); x=c.Context(sf); x.set_source_rgb(1,1,1); x.paint(); M,G=40,18; y=M
    rows=r.choice([[1.3,1,1],[1,1.5],[1,1,1],[.8,1.4,.8]]); T=sum(rows)
    for q in rows:
        h=(H-2*M-G*(len(rows)-1))*q/T; cols=r.choice([[1],[1.4,1],[1,1.5],[1,1]]); X=M
        for k in cols:
            w=(W-2*M-G*(len(cols)-1))*k/sum(cols); scene(x,X,y,w,h,pal,r,kind,r.random()<.75); x.rectangle(X,y,w,h); x.set_source_rgb(.05,.06,.1); x.set_line_width(5); x.stroke()
            if r.random()<.6:
                s=r.choice(SAY); x.select_font_face('League Gothic'); x.set_font_size(38); tw=x.text_extents(s)[2]
                if tw+30<w: x.rectangle(X+12,y+12,tw+28,56); x.set_source_rgb(1,1,.93); x.fill_preserve(); x.set_source_rgb(.05,.06,.1); x.set_line_width(3); x.stroke(); text(x,s,X+26,y+53,38,'#111111')
            X+=w+G
        y+=h+G
    text(x,str(n),W-M-26,H-10,26,'#333333'); return out(sf)
P={'harbor':['#0F3B4C','#E98A5B','#FFE3A3','#2A6272','#174858','#0B2C38','#F4EFE6','#D94F3D','#FFE3A3'],'city':['#2B1E57','#D8507D','#FFD98A','#4A2B78','#2C1B52','#170F30','#FFFFFF','#35C2C9','#FFFFFF'],'moss':['#BFE3D0','#F6F0C4','#FF9F68','#6FA98A','#3D7A61','#1F4B3D','#20262E','#E2483D','#1F4B3D'],'mars':['#5A1326','#F0803C','#FFF0C9','#B23A2E','#7E2026','#47101E','#F5F7FA','#2C7DA0','#FFF0C9'],'ice':['#DCEFFA','#7FB4DD','#FFFFFF','#4E86B8','#2F5F92','#1B3A63','#F2B134','#C8312B','#1B3A63']}
B=[('Harbor Lights','HARBOR|LIGHTS','harbor','sea',5),('Neon Courier','NEON|COURIER','city','city',4),('Moss and Bramble','MOSS AND|BRAMBLE','moss','hill',3),('Red Static','RED|STATIC','mars','hill',6)]
def pages(t,p,k,seed,n,num): return [('%d.jpg'%(i),cover(t,num,P[p],k,seed) if i==1 else page(P[p],k,seed,i)) for i in range(1,n+1)]
def mk(f): os.makedirs(os.path.dirname(f),exist_ok=True); return f
sd=0
for s,t,p,k,n in B:
    for i in range(1,n+1):
        sd+=1; ps=pages(t,p,k,sd,14,i); f=f'{root}/Comics/{s}/{s.replace(" ","_")}_{i:03d}'
        if s=='Red Static':   # genuine RAR
            d=mk(f'{root}/../tmp/{sd}/x'); [open(os.path.dirname(d)+'/'+a,'wb').write(b) for a,b in ps]; mk(f); subprocess.run(['rar','a','-inul','-ep',os.path.abspath(f)+'.cbr','.'],cwd=os.path.dirname(d),check=True)
        elif s=='Moss and Bramble':
            with tarfile.open(mk(f+'.cbt'),'w') as z:
                for a,b in ps: q=tarfile.TarInfo(a); q.size=len(b); z.addfile(q,io.BytesIO(b))
        else:                  # Neon Courier: a zip wearing a .cbr name
            with zipfile.ZipFile(mk(f+('.cbr' if s=='Neon Courier' else '.cbz')),'w') as z: [z.writestr(a,b) for a,b in ps]
ps=pages('THE LAST|ICEHOUSE','ice','hill',50,12,1)
with zipfile.ZipFile(mk(f'{root}/Download/The Last Icehouse (2024) (digital).cbz'),'w') as z: [z.writestr('pages/'+a,b) for a,b in ps]
im=[Image.open(io.BytesIO(b)) for _,b in pages('PAPER|MOONS','city','hill',60,8,1)]; im[0].save(mk(f'{root}/Comics/Paper Moons.pdf'),save_all=True,append_images=im[1:])
with zipfile.ZipFile(f'{root}/Comics/The Tidekeeper.epub','w') as z:
    z.writestr('mimetype','application/epub+zip'); z.writestr('META-INF/container.xml','<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OPS/b.opf"/></rootfiles></container>')
    z.writestr('OPS/b.opf','<package xmlns="http://www.idpf.org/2007/opf"><manifest>'+''.join(f'<item id="c{i}" href="t/c{i}.xhtml"/>' for i in range(3))+'</manifest><spine>'+''.join(f'<itemref idref="c{i}"/>' for i in range(3))+'</spine></package>'); z.writestr('OPS/i/cover.jpg',cover('THE|TIDEKEEPER',1,P['harbor'],'sea',70))
    for i in range(3): z.writestr(f'OPS/t/c{i}.xhtml','<html xmlns="http://www.w3.org/1999/xhtml"><body><h1>Chapter %d</h1><script>parent.PWNED=1;document.title="ran"</script>%s</body></html>'%(i+1,'<p>The lamp had burned for forty years without anyone asking who filled it. Ines asked on the first night of the storm, and the harbor went quiet to hear the answer.</p>'*14))
os.makedirs(f'{root}/Documents',exist_ok=True); im[1].save(f'{root}/Documents/Bank statement.pdf'); open(f'{root}/Download/broken.cbz','wb').write(b'<html>not a comic</html>')
