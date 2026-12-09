from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from http.cookies import SimpleCookie
from datetime import datetime, timedelta
from html import escape as esc
import sqlite3, secrets, hashlib, hmac, time, os, io, base64, qrcode
DB=Path(os.environ.get('CINEMA_DB',Path(__file__).with_name('cinema.db'))); SESS={}
def db():
 c=sqlite3.connect(DB,timeout=10);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');return c
def pw(p,s=None):
 s=s or secrets.token_hex(16);return s+':'+hashlib.pbkdf2_hmac('sha256',p.encode(),bytes.fromhex(s),120000).hex()
def init():
 with db() as c:
  c.executescript('''CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,email TEXT UNIQUE,name TEXT,hash TEXT,role TEXT); CREATE TABLE IF NOT EXISTS movies(id INTEGER PRIMARY KEY,title TEXT,duration INTEGER,genre TEXT); CREATE TABLE IF NOT EXISTS rooms(id INTEGER PRIMARY KEY,name TEXT UNIQUE,rows INTEGER,cols INTEGER); CREATE TABLE IF NOT EXISTS shows(id INTEGER PRIMARY KEY,movie INTEGER REFERENCES movies,room INTEGER REFERENCES rooms,start TEXT,price INTEGER); CREATE TABLE IF NOT EXISTS bookings(id INTEGER PRIMARY KEY,user INTEGER REFERENCES users,show INTEGER REFERENCES shows,status TEXT,total INTEGER,expires REAL); CREATE TABLE IF NOT EXISTS occupied(show INTEGER REFERENCES shows,seat TEXT,booking INTEGER REFERENCES bookings,PRIMARY KEY(show,seat)); CREATE TABLE IF NOT EXISTS tickets(code TEXT PRIMARY KEY,booking INTEGER REFERENCES bookings,seat TEXT,used INTEGER DEFAULT 0,UNIQUE(booking,seat));''')
  if not c.execute('SELECT 1 FROM users').fetchone():
   c.executemany('INSERT INTO users(email,name,hash,role) VALUES(?,?,?,?)',[(f'{e}@cinema.local',n,pw('Demo123!'),r) for e,n,r in [('khach','Khách demo','customer'),('admin','Quản trị rạp','admin'),('staff','Nhân viên soát vé','staff')]])
   c.executemany('INSERT INTO movies(title,duration,genre) VALUES(?,?,?)',[('Hành trình sao xa',112,'Khoa học viễn tưởng'),('Ngày nắng trở lại',98,'Tình cảm'),('Thành phố ánh đèn',105,'Phiêu lưu')]);c.executemany('INSERT INTO rooms(name,rows,cols) VALUES(?,?,?)',[('Phòng 01',5,8),('Phòng 02',4,8)]);c.executemany('INSERT INTO shows(movie,room,start,price) VALUES(?,?,?,?)',[(1,1,'2027-01-15T10:00',85000),(2,2,'2027-01-15T14:00',75000),(3,1,'2027-01-15T18:00',95000)])
def expire(c):
 c.execute("DELETE FROM occupied WHERE booking IN (SELECT id FROM bookings WHERE status='HELD' AND expires<=?)",(time.time(),));c.execute("UPDATE bookings SET status='EXPIRED' WHERE status='HELD' AND expires<=?",(time.time(),))
S='SELECT s.*,m.title,m.duration,m.genre,r.name room_name,r.rows,r.cols FROM shows s JOIN movies m ON m.id=s.movie JOIN rooms r ON r.id=s.room'
def seats(s):return [f'{chr(65+i)}{j+1}' for i in range(s['rows']) for j in range(s['cols'])]
def e(x):return esc(str(x),quote=True)
def money(x):return f'{x:,}'.replace(',','.')+' đ'
def date(x):return x.replace('T',' · ')
def table(head,rs):return '<table><thead><tr>'+''.join(f'<th>{e(h)}</th>' for h in head)+'</tr></thead><tbody>'+''.join('<tr>'+''.join(f'<td>{v}</td>' for v in r)+'</tr>' for r in rs)+'</tbody></table>'
def form(action,fields,button):return f'<form method="post" action="{action}">{fields}<button>{button}</button></form>'
def field(label,n,val='',typ='text'):return f'<label>{label}<input name="{n}" type="{typ}" value="{e(val)}" required></label>'
def hidden(n,v):return f'<input type="hidden" name="{n}" value="{e(v)}">'
def qr(code):
 b=io.BytesIO();qrcode.make(code).save(b,format='PNG');return 'data:image/png;base64,'+base64.b64encode(b.getvalue()).decode()
CSS=Path(__file__).with_name('style.css').read_text(encoding='utf-8')
class Problem(Exception):
 def __init__(self,msg,status=400):super().__init__(msg);self.status=status
class Handler(BaseHTTPRequestHandler):
 def send(self,body,status=200,cookie=None):
  self.send_response(status);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Cache-Control','no-store')
  if cookie:self.send_header('Set-Cookie',cookie)
  self.end_headers();self.wfile.write(body.encode())
 def redirect(self,url,cookie=None):
  self.send_response(303);self.send_header('Location',url)
  if cookie:self.send_header('Set-Cookie',cookie)
  self.end_headers()
 def page(self,title,body,status=200):
  u=self.user;links=[('/', 'Lịch chiếu')]
  if u:
   if u['role']=='customer':links.append(('/history','Vé của tôi'))
   if u['role']=='admin':links.append(('/admin','Quản trị rạp'))
   if u['role'] in ('admin','staff'):links.append(('/verify','Soát vé'))
   links.append(('/logout','Đăng xuất'))
  else:links.append(('/login','Đăng nhập'))
  who=e(u['name']) if u else 'Khách truy cập';nav=''.join(f'<a href="{p}">{t}</a>' for p,t in links)
  self.send(f'<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title} | CinemaFlow</title><style>{CSS}</style><header><div><b>CinemaFlow</b><small>Đặt vé trực tuyến · Quản lý rạp chiếu</small></div><nav>{nav}</nav><small>{who}</small></header><main>{body}</main><footer>CinemaFlow · Nguyên mẫu học thuật · Dữ liệu và thanh toán mô phỏng</footer></html>',status)
 def auth(self,*roles):
  if not self.user:raise Problem('Vui lòng đăng nhập.',401)
  if roles and self.user['role'] not in roles:raise Problem('Không có quyền truy cập.',403)
 def handle_all(self,method):
  cookie=SimpleCookie(self.headers.get('Cookie',''));self.user=SESS.get(cookie['session'].value) if 'session' in cookie else None
  u=self.user;url=urlparse(self.path);path=url.path;q=parse_qs(url.query);p=parse_qs(self.rfile.read(int(self.headers.get('Content-Length',0))).decode()) if method=='POST' else q
  g=lambda k,d='':p.get(k,[d])[0]
  try:
   with db() as c:
    if path=='/logout':
     if 'session' in cookie:SESS.pop(cookie['session'].value,None)
     return self.redirect('/login','session=; Max-Age=0; Path=/; HttpOnly; SameSite=Lax')
    if path=='/login':
     if method=='POST':
      r=c.execute('SELECT * FROM users WHERE email=?',(g('email').lower(),)).fetchone()
      if not r or not hmac.compare_digest(r['hash'],pw(g('password'),r['hash'].split(':')[0])):raise Problem('Sai email hoặc mật khẩu.',401)
      t=secrets.token_urlsafe(32);SESS[t]=dict(r);return self.redirect('/admin' if r['role']=='admin' else '/verify' if r['role']=='staff' else '/',f'session={t}; Path=/; HttpOnly; SameSite=Lax')
     return self.page('Đăng nhập','<div class="panel login"><div class="eyebrow">Tài khoản</div><h1>Đăng nhập</h1><p class="muted">Tài khoản mẫu: khach, admin, staff @cinema.local</p>'+form('/login',field('Email','email','khach@cinema.local','email')+field('Mật khẩu','password','Demo123!','password'),'Đăng nhập')+'<p><a href="/register">Đăng ký tài khoản khách</a></p></div>')
    if path=='/register':
     if method=='POST':
      if not g('name').strip() or '@' not in g('email') or len(g('password'))<8:raise Problem('Thông tin đăng ký không hợp lệ.')
      c.execute('INSERT INTO users(email,name,hash,role) VALUES(?,?,?,?)',(g('email').lower(),g('name'),pw(g('password')),'customer'));c.commit();return self.redirect('/login')
     return self.page('Đăng ký','<div class="panel login"><h1>Đăng ký</h1>'+form('/register',field('Họ tên','name')+field('Email','email','','email')+field('Mật khẩu (ít nhất 8 ký tự)','password','','password'),'Tạo tài khoản')+'</div>')
    if path=='/':
     cards=''.join(f'<div class="card"><div class="art">{e(s["title"])}</div><span class="tag">{e(s["genre"])}</span><h3>{e(s["title"])}</h3><p class="muted">{s["duration"]} phút · {e(s["room_name"])}<br>{date(s["start"])}</p><div class="row"><b>{money(s["price"])}</b><a class="btn" href="/seats?id={s["id"]}">Chọn ghế</a></div></div>' for s in c.execute(S+' ORDER BY s.start'))
     return self.page('Lịch chiếu','<div class="hero"><div class="eyebrow">Rạp CinemaFlow · Lịch mô phỏng</div><h1>Chọn bộ phim yêu thích</h1><p class="muted">Tra cứu suất chiếu, chọn ghế và nhận vé điện tử.</p></div><h2>Suất chiếu đang mở</h2><div class="grid">'+cards+'</div>')
    if path=='/seats':
     expire(c);s=c.execute(S+' WHERE s.id=?',(g('id'),)).fetchone()
     if not s:raise Problem('Không tìm thấy suất.',404)
     occ={r['seat']:r['status'] for r in c.execute('SELECT seat,status FROM occupied JOIN bookings ON bookings.id=occupied.booking WHERE occupied.show=?',(s['id'],))};cells=''.join(f'<label class="seat {"held" if occ.get(x)=="HELD" else ""}"><input type="checkbox" name="seat" value="{x}" {"disabled" if x in occ else ""}><span>{x}</span></label>' for x in seats(s))
     body=f'<div class="eyebrow">Bước 1 · Chọn ghế</div><h1>{e(s["title"])}</h1><p class="muted">{date(s["start"])} · {e(s["room_name"])}</p><form action="/hold" method="post">{hidden("show",s["id"])}<div class="two"><div class="panel"><h2>Sơ đồ ghế</h2><div class="screen">MÀN HÌNH CHIẾU</div><div class="seatgrid" style="grid-template-columns:repeat({s["cols"]},1fr)">{cells}</div><div class="legend">Xám nhạt: trống · Xanh: đang chọn · Vàng: đang giữ · Xám đậm: đã bán</div></div><div class="panel"><h2>Thông tin đặt vé</h2><p>Giá mỗi ghế: {money(s["price"])}</p><p>Ghế đã chọn: <b id="selected">Chưa chọn</b></p><p>Tổng thanh toán</p><div class="money" id="total">0 đ</div><p class="muted">Giữ ghế tối đa 5 phút. Thanh toán mô phỏng.</p><button>Giữ ghế và tiếp tục</button></div></div></form><script>document.querySelectorAll("input[name=seat]").forEach(x=>x.onchange=()=>{{let a=[...document.querySelectorAll("input[name=seat]:checked")];document.querySelector("#selected").textContent=a.map(x=>x.value).join(", ")||"Chưa chọn";document.querySelector("#total").textContent=(a.length*{s["price"]}).toLocaleString("vi-VN")+" đ"}})</script>'
     return self.page('Chọn ghế',body)
    if path=='/hold' and method=='POST':
     self.auth('customer');c.execute('BEGIN IMMEDIATE');expire(c);s=c.execute(S+' WHERE s.id=?',(g('show'),)).fetchone();chosen=p.get('seat',[])
     if not s or not chosen or len(chosen)>8 or len(set(chosen))!=len(chosen) or not set(chosen)<=set(seats(s)):raise Problem('Chọn từ 1 đến 8 ghế hợp lệ.')
     if c.execute('SELECT 1 FROM occupied WHERE show=? AND seat IN ('+','.join('?'*len(chosen))+')',[s['id'],*chosen]).fetchone():raise Problem('Ghế đã được giữ hoặc bán.',409)
     bid=c.execute("INSERT INTO bookings(user,show,status,total,expires) VALUES(?,?,'HELD',?,?)",(u['id'],s['id'],s['price']*len(chosen),time.time()+300)).lastrowid;c.executemany('INSERT INTO occupied VALUES(?,?,?)',[(s['id'],x,bid) for x in chosen]);c.commit();return self.redirect('/checkout?id='+str(bid))
    if path=='/checkout':
     self.auth('customer');expire(c);b=c.execute('SELECT * FROM bookings WHERE id=? AND user=?',(g('id'),u['id'])).fetchone()
     if not b or b['status']!='HELD':raise Problem('Đơn không còn hiệu lực.',409)
     s=c.execute(S+' WHERE s.id=?',(b['show'],)).fetchone();ch=', '.join(r[0] for r in c.execute('SELECT seat FROM occupied WHERE booking=?',(b['id'],)));return self.page('Thanh toán',f'<div class="eyebrow">Bước 2 · Xác nhận thanh toán</div><h1>Đơn đặt vé #{b["id"]}</h1><div class="two"><div class="panel"><h2>{e(s["title"])}</h2><p>{date(s["start"])} · {e(s["room_name"])}</p><p>Ghế: <b>{ch}</b></p><span class="tag">Đã giữ ghế · 5 phút</span></div><div class="panel"><p>Tổng giá trị đơn</p><div class="money">{money(b["total"])}</div><p>Không phát sinh giao dịch tiền thật.</p>'+form('/pay',hidden('id',b['id'])+hidden('success',1),'Xác nhận thanh toán')+form('/pay',hidden('id',b['id'])+hidden('success',0),'Hủy / thất bại')+'</div></div>')
    if path=='/pay' and method=='POST':
     self.auth('customer');c.execute('BEGIN IMMEDIATE');expire(c);b=c.execute('SELECT * FROM bookings WHERE id=? AND user=?',(g('id'),u['id'])).fetchone()
     if not b:raise Problem('Không tìm thấy đơn.',404)
     if b['status']=='PAID':return self.redirect('/ticket?id='+str(b['id']))
     if b['status']!='HELD':raise Problem('Đơn không còn hiệu lực.',409)
     if g('success')!='1':c.execute('DELETE FROM occupied WHERE booking=?',(b['id'],));c.execute("UPDATE bookings SET status='CANCELLED' WHERE id=?",(b['id'],));c.commit();return self.redirect('/history')
     c.execute("UPDATE bookings SET status='PAID' WHERE id=?",(b['id'],));c.executemany('INSERT INTO tickets(code,booking,seat) VALUES(?,?,?)',[('CIN-'+secrets.token_hex(5).upper(),b['id'],r[0]) for r in c.execute('SELECT seat FROM occupied WHERE booking=?',(b['id'],))]);c.commit();return self.redirect('/ticket?id='+str(b['id']))
    if path=='/ticket':
     self.auth('customer');b=c.execute("SELECT b.*,m.title,s.start,r.name room_name FROM bookings b JOIN shows s ON s.id=b.show JOIN movies m ON m.id=s.movie JOIN rooms r ON r.id=s.room WHERE b.id=? AND b.user=? AND b.status='PAID'",(g('id'),u['id'])).fetchone()
     if not b:raise Problem('Không tìm thấy vé.',404)
     ts=''.join(f'<div class="ticket row"><div><span class="tag">{"Đã sử dụng" if t["used"] else "Vé hợp lệ"}</span><h3>Ghế {e(t["seat"])}</h3><b>{e(t["code"])}</b><p class="muted">Mã dùng một lần</p></div><img alt="QR vé" src="{qr(t["code"])}"></div>' for t in c.execute('SELECT * FROM tickets WHERE booking=?',(b['id'],)))
     return self.page('Vé điện tử',f'<div class="eyebrow">Bước 3 · Vé điện tử</div><h1>Đặt vé thành công</h1><div class="two"><div class="panel"><h2>{e(b["title"])}</h2><p>{date(b["start"])} · {e(b["room_name"])}</p><p>Đơn #{b["id"]} · {money(b["total"])}</p><div class="notice">Thanh toán mô phỏng thành công. Vé đã được lưu.</div><a class="btn" href="/history">Xem lịch sử đặt vé</a></div><div class="panel"><h2>Vé của bạn</h2>{ts}</div></div>')
    if path=='/history':
     self.auth('customer');expire(c);rs=c.execute('SELECT b.*,m.title,s.start FROM bookings b JOIN shows s ON s.id=b.show JOIN movies m ON m.id=s.movie WHERE b.user=? ORDER BY b.id DESC',(u['id'],));return self.page('Lịch sử','<h1>Lịch sử đặt vé</h1><div class="panel">'+table(['Đơn','Phim','Suất','Trạng thái','Giá trị','Chi tiết'],[(r['id'],e(r['title']),date(r['start']),r['status'],money(r['total']),f'<a href="/ticket?id={r["id"]}">Xem vé</a>' if r['status']=='PAID' else '') for r in rs])+'</div>')
    if path=='/verify':
     self.auth('admin','staff');msg='';status=200
     if method=='POST':
      c.execute('BEGIN IMMEDIATE');t=c.execute('SELECT * FROM tickets WHERE code=?',(g('code').strip(),)).fetchone()
      if not t or t['used']:msg='<div class="notice error">'+('Vé đã được sử dụng.' if t else 'Mã vé không tồn tại.')+'</div>';status=409
      else:c.execute('UPDATE tickets SET used=1 WHERE code=?',(t['code'],));msg=f'<div class="notice">Vé hợp lệ – ghế {e(t["seat"])}. Đã đánh dấu sử dụng.</div>'
     return self.page('Soát vé','<div class="eyebrow">Nhân viên rạp</div><h1>Xác thực vé điện tử</h1><div class="panel"><p>Nhập mã trên vé. Mỗi mã chỉ được sử dụng một lần.</p>'+form('/verify',field('Mã vé','code',g('code')),'Xác thực vé')+msg+'</div>',status)
    if path.startswith('/admin'):return self.admin(c,method,path,g)
    raise Problem('Không tìm thấy trang.',404)
  except Problem as ex:self.page('Thông báo',f'<h1>Thông báo</h1><div class="notice error">{e(ex)}</div><a class="btn secondary" href="javascript:history.back()">Quay lại</a>',ex.status)
  except (ValueError,sqlite3.IntegrityError):self.page('Thông báo','<h1>Dữ liệu không hợp lệ hoặc đã tồn tại</h1><a href="/">Quay lại</a>',400)
 def do_GET(self):self.handle_all('GET')
 def do_POST(self):self.handle_all('POST')
 def admin(self,c,method,path,g):
  self.auth('admin');tab=g('tab','sales');movies=c.execute('SELECT * FROM movies').fetchall();rooms=c.execute('SELECT * FROM rooms').fetchall();shows=c.execute(S+' ORDER BY s.start').fetchall()
  if method=='POST':
   c.execute('BEGIN IMMEDIATE')
   if path=='/admin/movie':
    title=g('title').strip();duration=int(g('duration'));genre=g('genre').strip()
    if not title or not genre or not 30<=duration<=300:raise Problem('Dữ liệu phim không hợp lệ.')
    if g('id'):
     if c.execute('SELECT 1 FROM shows WHERE movie=?',(g('id'),)).fetchone():raise Problem('Phim đã xếp lịch, không được sửa thông tin.',409)
     c.execute('UPDATE movies SET title=?,duration=?,genre=? WHERE id=?',(title,duration,genre,g('id')))
    else:c.execute('INSERT INTO movies(title,duration,genre) VALUES(?,?,?)',(title,duration,genre))
    c.commit();return self.redirect('/admin?tab=movies')
   if path=='/admin/room':
    nr,nc=int(g('rows')),int(g('cols'))
    if not g('name').strip() or not 1<=nr<=10 or not 1<=nc<=12:raise Problem('Kích thước phòng không hợp lệ.')
    c.execute('INSERT INTO rooms(name,rows,cols) VALUES(?,?,?)',(g('name'),nr,nc));c.commit();return self.redirect('/admin?tab=rooms')
   if path=='/admin/show':
    m=c.execute('SELECT * FROM movies WHERE id=?',(g('movie'),)).fetchone();r=c.execute('SELECT * FROM rooms WHERE id=?',(g('room'),)).fetchone();start=datetime.fromisoformat(g('start'));price=int(g('price'))
    if not m or not r or price<=0:raise Problem('Dữ liệu suất không hợp lệ.')
    if g('id') and c.execute('SELECT 1 FROM bookings WHERE show=?',(g('id'),)).fetchone():raise Problem('Suất đã có đơn, không được đổi lịch.',409)
    for o in c.execute(S+' WHERE s.room=? AND s.id<>?',(r['id'],int(g('id') or 0))):
     t=datetime.fromisoformat(o['start']);end=t+timedelta(minutes=o['duration']+15)
     if start<end and t<start+timedelta(minutes=m['duration']+15):raise Problem('Trùng lịch phòng chiếu (gồm 15 phút vệ sinh).',409)
    if g('id'):c.execute('UPDATE shows SET movie=?,room=?,start=?,price=? WHERE id=?',(m['id'],r['id'],g('start'),price,g('id')))
    else:c.execute('INSERT INTO shows(movie,room,start,price) VALUES(?,?,?,?)',(m['id'],r['id'],g('start'),price))
    c.commit();return self.redirect('/admin?tab=shows')
  tabs='<div class="tabs">'+''.join(f'<a class="{"active" if k==tab else ""}" href="/admin?tab={k}">{v}</a>' for k,v in [('sales','Tổng quan'),('movies','Phim'),('rooms','Phòng chiếu'),('shows','Suất chiếu')])+'</div>'
  if tab=='movies':
   m=next((x for x in movies if str(x['id'])==g('edit')),None);fields=hidden('id',m['id'] if m else '')+field('Tên phim','title',m['title'] if m else '')+field('Thể loại','genre',m['genre'] if m else '')+field('Thời lượng (phút)','duration',m['duration'] if m else 100,'number');body='<div class="two"><div class="panel"><h2>Danh mục phim</h2>'+table(['Phim','Phút','Thể loại',''],[(e(x['title']),x['duration'],e(x['genre']),f'<a href="/admin?tab=movies&edit={x["id"]}">Sửa</a>') for x in movies])+'</div><div class="panel"><h2>Thêm / sửa phim</h2>'+form('/admin/movie',fields,'Lưu phim')+'</div></div>'
  elif tab=='rooms':body='<div class="two"><div class="panel"><h2>Phòng chiếu</h2>'+table(['Phòng','Hàng','Cột','Sức chứa'],[(e(x['name']),x['rows'],x['cols'],x['rows']*x['cols']) for x in rooms])+'</div><div class="panel"><h2>Thêm phòng</h2>'+form('/admin/room',field('Tên phòng','name')+field('Số hàng','rows',5,'number')+field('Số ghế mỗi hàng','cols',8,'number'),'Thêm phòng')+'</div></div>'
  elif tab=='shows':
   s=next((x for x in shows if str(x['id'])==g('edit')),None);fields=hidden('id',s['id'] if s else '')+'<label>Phim<select name="movie">'+''.join(f'<option value="{x["id"]}" {"selected" if s and s["movie"]==x["id"] else ""}>{e(x["title"])}</option>' for x in movies)+'</select></label><label>Phòng<select name="room">'+''.join(f'<option value="{x["id"]}" {"selected" if s and s["room"]==x["id"] else ""}>{e(x["name"])}</option>' for x in rooms)+'</select></label>'+field('Thời điểm','start',s['start'] if s else '2027-01-15T10:30','datetime-local')+field('Giá vé','price',s['price'] if s else 85000,'number');body='<div class="two"><div class="panel"><h2>Lịch chiếu</h2>'+table(['Phim','Thời gian','Phòng','Giá',''],[(e(x['title']),date(x['start']),e(x['room_name']),money(x['price']),f'<a href="/admin?tab=shows&edit={x["id"]}">Sửa</a>') for x in shows])+'</div><div class="panel"><h2>Thêm / sửa suất chiếu</h2>'+form('/admin/show',fields,'Lưu suất chiếu')+'</div></div>'
  else:
   rs=c.execute("SELECT s.id,m.title,s.start,r.name room_name,COUNT(t.code) n,COALESCE(SUM(CASE WHEN t.code IS NOT NULL THEN s.price ELSE 0 END),0) revenue FROM shows s JOIN movies m ON m.id=s.movie JOIN rooms r ON r.id=s.room LEFT JOIN bookings b ON b.show=s.id AND b.status='PAID' LEFT JOIN tickets t ON t.booking=b.id GROUP BY s.id ORDER BY s.start").fetchall();body=f'<div class="grid"><div class="kpi">Doanh thu mô phỏng<b>{money(sum(x["revenue"] for x in rs))}</b></div><div class="kpi">Vé đã bán<b>{sum(x["n"] for x in rs)}</b></div><div class="kpi">Suất chiếu<b>{len(rs)}</b></div></div><div class="panel"><h2>Doanh thu theo suất chiếu</h2>'+table(['Phim','Thời gian','Phòng','Vé','Doanh thu'],[(e(x['title']),date(x['start']),e(x['room_name']),x['n'],money(x['revenue'])) for x in rs])+'</div>'
  return self.page('Quản trị rạp','<div class="eyebrow">Khu vực quản trị</div><h1>Quản lý rạp chiếu</h1><p class="muted">Điều hành danh mục phim, phòng, lịch chiếu và doanh thu.</p>'+tabs+body)
class CinemaServer(ThreadingHTTPServer):
 request_queue_size=64
 daemon_threads=True
if __name__=='__main__':
 init();port=int(os.environ.get('PORT','8000'));print(f'CinemaFlow: http://127.0.0.1:{port}',flush=True);CinemaServer(('127.0.0.1',port),Handler).serve_forever()
