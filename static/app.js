import { icons } from './icons.js';
import { isInstalled, requestInstall } from './pwa.js';

const app = document.querySelector('#app');
const dialog = document.querySelector('#editor');
const optionPicker = document.querySelector('#option-picker');
const toast = document.querySelector('#toast');
const roles = {admin:'Admin', acara:'Anak Acara', pj:'PJ Proker'};
const colors = {daun:'Hijau daun', tanah:'Tanah liat', rambut:'Hijau padi', bahaya:'Merah bata', info:'Hijau kebiruan', emas:'Kunyit gelap'};
const nav = [
  ['dashboard','Dashboard','LayoutDashboard'], ['timeline','Timeline','CalendarDays'],
  ['proker','Proker','Layers3'], ['checklist','Checklist','ListChecks'], ['akun','Akun','UserRound']
];
const publicPages = new Set(['dashboard','timeline','hari','proker','rundown','checklist','cari']);
const routeLabels = {
  dashboard:'Dashboard', timeline:'Timeline Besar', hari:'Detail Hari', proker:'Proker',
  rundown:'Rundown Detail', checklist:'Checklist', akun:'Akun', 'kelola-akun':'Kelola Akun',
  riwayat:'Riwayat Perubahan', cari:'Cari Jadwal', notifikasi:'Notifikasi', 'ganti-password':'Ganti Password', login:'Login',
};
const dates = Array.from({length:16}, (_,i) => `2027-01-${10+i}`);
const periodLabel = '10–25 Januari 2027';
const state = {user:null, data:null, accounts:null, history:null, notifications:null, seenNotifications:new Set(), filters:{week:'', proker:''}, query:'', error:'', pending:false};
let noticeTimeout;
let notificationRequest;
let notificationAudio;
let notificationSoundPending=false;
let notificationSoundEnabled=true;
try { notificationSoundEnabled=localStorage.getItem('acaraku-notification-sound')!=='off'; }
catch { /* Sound settings remain usable for this page without browser storage. */ }
let lastFocus;
let panelVersion = 0;
let fieldIndex = 0;
let activeSelect;

function escape(value='') {
  return String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
}
function icon(name, size=20) {
  return `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${icons[name] || ''}</svg>`;
}
function canEdit() { return ['admin','acara'].includes(state.user?.role); }
function canEditRundown(event) {
  return canEdit() || (state.user?.role==='pj' && prokerOf(event)?.assignee_id===state.user.id);
}
function currentRoute() { return (location.hash.slice(1) || 'dashboard').split('/'); }
function isGuestView() { return !state.user && !!location.hash && publicPages.has(currentRoute()[0]); }
function overviewEndpoint() { return state.user ? 'overview' : 'public/overview'; }
function routeAvailable(route) {
  const page=route.split('/')[0];
  if(page==='login') return !state.user;
  if(page==='kelola-akun') return state.user?.role==='admin';
  return Object.hasOwn(routeLabels,page) && (state.user || publicPages.has(page));
}
function navigate(route) {
  const previous=location.hash.slice(1) || 'dashboard';
  if(route===previous) return;
  history.pushState({previous},'',`#${route}`);
  routeChanged();
}
function link(route, label, kind='secondary', symbol='') {
  return `<a class="button ${kind}" href="#${route}">${symbol ? icon(symbol,17) : ''}${escape(label)}</a>`;
}
function button(label, action, kind='secondary', symbol='', args='') {
  return `<button type="button" class="button ${kind}" data-action="${action}" ${args}>${symbol ? icon(symbol,17) : ''}${escape(label)}</button>`;
}
function editButton(label, table, id, eventId='', extra='') {
  return button(label, 'form', 'secondary', id ? 'Pencil' : 'Plus',
    `data-table="${table}" data-id="${id || ''}" data-event="${eventId || ''}" ${extra}`);
}
function placeholder(title, message='', control='', symbol='CalendarDays') {
  return `<div class="empty"><span class="empty-icon">${icon(symbol,23)}</span><h3>${escape(title)}</h3>${message ? `<p>${escape(message)}</p>` : ''}${control}</div>`;
}
function failure(message, retry=true) {
  return `<div class="alert bad" role="alert">${icon('CircleAlert')}<div>${escape(message)}</div>${retry ? button('Coba lagi','reload','secondary','RefreshCw') : ''}</div>`;
}
function htmlList(rows, markup, empty) { return rows.length ? rows.map(markup).join('') : empty; }
function clock(value, sep='.') {
  return `${String(Math.floor(value/60)).padStart(2,'0')}${sep}${String(value%60).padStart(2,'0')}`;
}
function range(record) { return `${clock(record.start)}–${clock(record.end)}`; }
function duration(start, end) {
  const minutes = end-start;
  const hour = Math.floor(minutes/60);
  return [hour ? `${hour} jam` : '', minutes%60 ? `${minutes%60} menit` : ''].filter(Boolean).join(' ');
}
function eventShift(event) { return event.start>=18*60 ? 'Malam' : event.shift; }
function localDay() { return new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Jakarta'}).format(new Date()); }
function formatDay(day, opts={weekday:'long', day:'numeric',month:'long'}) {
  return new Intl.DateTimeFormat('id-ID',{...opts,timeZone:'UTC'}).format(new Date(day+'T00:00:00Z'));
}
function stamp(timestamp) {
  return new Intl.DateTimeFormat('id-ID',{dateStyle:'medium',timeStyle:'short',timeZone:'Asia/Jakarta'}).format(new Date(timestamp*1000))+' WIB';
}
function secondsUntil(day, start) {
  return Date.parse(`${day}T${clock(start, ':')}:00+07:00`)/1000;
}
function find(table, id) { return (state.data?.[table] || []).find(item=>item.id === Number(id)); }
function events() {
  return [...state.data.events].sort((a,b)=>a.day.localeCompare(b.day)||a.start-b.start||a.id-b.id);
}
function slots(eventId) {
  return state.data.slots.filter(s=>s.event_id===eventId).sort((a,b)=>a.start-b.start||a.id-b.id);
}
function items(eventId) { return state.data.items.filter(s=>s.event_id===eventId); }
function notes(eventId) { return state.data.notes.filter(s=>s.event_id===eventId).reverse(); }
function prokerOf(event) { return find('prokers',event.proker_id); }
function pj(record) {
  const assigned = state.data.people.find(person=>person.id===record.assignee_id)?.name;
  return [record.pj,assigned].filter(Boolean).join(' · ');
}
function place(event) { return event.place || prokerOf(event)?.place || ''; }
function colorClass(proker) { return `tone-${Object.hasOwn(colors, proker?.color) ? proker.color : 'daun'}`; }
function chip(text, color='neutral') { return `<span class="chip ${color}">${escape(text)}</span>`; }
function prokerChip(event) {
  const proker = prokerOf(event);
  return proker ? chip(proker.name,colorClass(proker)) : '';
}
function auditInfo(record) {
  return record.modified ? `<p class="audit">${icon('History',14)} <span>Terakhir diubah oleh ${escape(record.editor)} · ${escape(stamp(record.modified))}</span></p>` : '';
}
function touchTitle(title, subtitle, content='', eyebrow='') {
  return `<header class="page-head"><div>${eyebrow ? `<div class="eyebrow">${escape(eyebrow)}</div>` : ''}<h1>${escape(title)}</h1>${subtitle ? `<p>${escape(subtitle)}</p>` : ''}</div>${content ? `<div class="head-actions">${content}</div>` : ''}</header>`;
}
function show(message) {
  toast.innerHTML = `<span>${icon('CircleCheck',19)}${escape(message)}</span>`;
  clearTimeout(noticeTimeout);
  noticeTimeout = setTimeout(()=>{toast.textContent='';},5400);
}
async function api(url, method='GET', payload={}) {
  let response;
  try {
    response = await fetch('/api/'+url, {
      method, signal:AbortSignal.timeout(12000), ...(method==='GET' ? {} : {headers:{'Content-Type':'application/json','X-Acaraku-Request':'1'},body:JSON.stringify(payload)})
    });
  } catch {
    throw new Error('Koneksi terputus. Periksa koneksi lalu coba lagi.');
  }
  const result = await response.json().catch(()=>({error:'Server tidak mengembalikan data yang valid.'}));
  if (!response.ok) {
    const error = new Error(result.error || 'Permintaan gagal.');
    error.fields = result.fields || {};
    error.status = response.status;
    if (error.status===401 && url!=='login' && url!=='me') {
      setUser(null);
      state.data=null;
      closePanel();
      render();
      if (isGuestView()) void loadData();
    }
    throw error;
  }
  return result;
}
function setUser(user) {
  if(state.user?.id!==user?.id) {
    state.notifications=null;
    state.notificationError='';
    state.seenNotifications=new Set();
    notificationSoundPending=false;
    if(user) {
      try {
        const stored=JSON.parse(localStorage.getItem(`acaraku-notifications-${user.id}`));
        if(Array.isArray(stored)) state.seenNotifications=new Set(stored);
      } catch { /* Notifications remain usable without browser storage. */ }
    }
  }
  state.user=user;
}
function unreadNotifications() {
  return (state.notifications||[]).filter(item=>!state.seenNotifications.has(item.id)).length;
}
function updateNotificationBadge() {
  const bell=app.querySelector('[data-notification-link]');
  if(!bell) return;
  const count=unreadNotifications(), badge=bell.querySelector('.notification-badge');
  bell.setAttribute('aria-label',count ? `Notifikasi, ${count} belum dibaca` : 'Notifikasi');
  badge.hidden=!count;
  badge.textContent=count>99 ? '99+' : count;
}
function markNotificationsRead(ids) {
  for(const id of ids) state.seenNotifications.add(id);
  const visible=new Set(state.notifications.map(item=>item.id));
  state.seenNotifications=new Set([...state.seenNotifications].filter(id=>visible.has(id)));
  try {
    localStorage.setItem(`acaraku-notifications-${state.user.id}`,JSON.stringify([...state.seenNotifications]));
  } catch { /* Read status is retained during this session if storage is unavailable. */ }
}
function playPendingNotificationSound() {
  if(!notificationSoundPending||!notificationSoundEnabled||document.hidden||notificationAudio?.state!=='running') return;
  notificationSoundPending=false;
  const start=notificationAudio.currentTime;
  for(const [frequency,delay] of [[680,0],[940,.12]]) {
    const at=start+delay;
    const tone=notificationAudio.createOscillator();
    const level=notificationAudio.createGain();
    tone.frequency.value=frequency;
    level.gain.setValueAtTime(.001,at);
    level.gain.exponentialRampToValueAtTime(.10,at+.018);
    level.gain.exponentialRampToValueAtTime(.001,at+.22);
    tone.connect(level).connect(notificationAudio.destination);
    tone.addEventListener('ended',()=>{tone.disconnect();level.disconnect();},{once:true});
    tone.start(at);
    tone.stop(at+.23);
  }
}
function unlockNotificationAudio() {
  if(!state.user||state.user.temporary||!notificationSoundEnabled) return;
  const Context=window.AudioContext||window.webkitAudioContext;
  if(!Context) return;
  try {
    notificationAudio??=new Context();
    if(notificationAudio.state==='running') playPendingNotificationSound();
    else void notificationAudio.resume().then(playPendingNotificationSound).catch(()=>{});
  } catch { /* The notification list still works if audio is unavailable. */ }
}
async function loadNotifications() {
  const user=state.user;
  if(!user||user.temporary||notificationRequest===user) return;
  notificationRequest=user;
  let changed=false;
  try {
    const result=await api('notifications');
    if(state.user===user) {
      changed=!!state.notificationError||JSON.stringify(state.notifications)!==JSON.stringify(result.notifications);
      if(changed) {
        if(state.notifications && notificationSoundEnabled) {
          const previous=new Set(state.notifications.map(item=>item.id));
          if(result.notifications.some(item=>!previous.has(item.id)&&!state.seenNotifications.has(item.id)
              && (item.kind==='Pengingat'||item.route==='timeline'||item.route.startsWith('rundown/')))) {
            notificationSoundPending=true;
            playPendingNotificationSound();
          }
        }
        state.notifications=result.notifications;
      }
      state.notificationError='';
    }
  } catch(error) {
    if(state.user===user) {
      changed=state.notificationError!==error.message;
      state.notificationError=error.message;
    }
  } finally {
    if(notificationRequest===user) notificationRequest=null;
    if(state.user===user&&changed) {
      if(currentRoute()[0]==='notifikasi'&&!dialog.open) render();
      else updateNotificationBadge();
    }
  }
}
async function loadData(draw=true) {
  const user=state.user;
  const stillViewing=()=>state.user===user && (user || isGuestView());
  state.error='';
  try {
    const data=await api(overviewEndpoint());
    if(stillViewing()) state.data=data;
  } catch (error) {
    if (stillViewing() && error.status!==401) state.error=error.message;
    if (!draw) throw error;
  } finally {
    if (draw && stillViewing()) render();
  }
}
async function bootstrap() {
  state.pending=true;
  state.error='';
  render();
  try {
    setUser((await api('me')).user);
    if (!state.user.temporary) await loadData(false);
  } catch (error) {
    if (error.status===401 && isGuestView()) await loadData(false).catch(()=>{});
    else if (error.status!==401) state.error=error.message;
  } finally {
    state.pending=false;
    render();
  }
  void routeData();
  void loadNotifications();
}
function applyTheme(dark) {
  document.documentElement.dataset.theme=dark?'dark':'light';
  document.querySelector('meta[name="theme-color"]').content=dark?'#0e1e1a':'#fbfaf6';
}
try { applyTheme(localStorage.getItem('acaraku-theme')==='dark'); }
catch { applyTheme(false); }

function themeButton() {
  const dark=document.documentElement.dataset.theme==='dark';
  return `<button type="button" class="icon-button theme-toggle" data-action="toggle-theme" aria-label="Mode gelap"
    aria-pressed="${dark}">${icon('Sun')}${icon('Moon')}</button>`;
}
function brand() {
  return `<div class="brand"><img src="/static/mark.svg" alt="" width="40" height="40"><div><strong>AcaraKu KKN</strong><small>Merak Belantung</small></div></div>`;
}
function navLinks(current, mobile=false) {
  const links=state.user ? nav : nav.filter(([key])=>key!=='akun');
  if(!state.user && mobile) links.push(['login','Masuk','UserRound']);
  return links.map(([key,label,symbol])=>`<a href="#${key}" ${current===key ? 'aria-current="page"' : ''}>${icon(symbol,20)}<span>${key==='timeline'&&!mobile ? 'Timeline Besar' : label}</span></a>`).join('')
    +(mobile || state.user?.role!=='admin' ? '' : `<a href="#kelola-akun" ${current==='kelola-akun'?'aria-current="page"':''}>${icon('Users',20)}<span>Kelola Akun</span></a>`);
}
function avatar(user) {
  return `<span class="avatar" aria-hidden="true">${escape(user.name.split(/\s+/).slice(0,2).map(word=>word[0]).join('').toUpperCase())}</span>`;
}
function installButton() {
  if(isInstalled()) return '';
  return `<button type="button" class="button install-button" data-action="install-app" aria-label="Pasang aplikasi" title="Pasang aplikasi">${icon('Download',17)} <span>Pasang aplikasi</span></button>`;
}
function shell(content, current) {
  const active = ({hari:'timeline', rundown:'proker', 'kelola-akun':'kelola-akun', riwayat:'akun', 'ganti-password':'akun'})[current] || current;
  const phoneActive = active==='kelola-akun' ? 'akun' : active;
  return `<div class="layout">
    <aside class="sidebar">${brand()}<div class="sidebar-rule"></div>
      <nav aria-label="Navigasi utama">${navLinks(active)}</nav>
      <div class="sidebar-bottom"><div class="period">${icon('CalendarRange',18)}<div><b>Periode KKN</b><br>${periodLabel}</div></div>
      ${state.user ? `<a class="side-user" href="#akun">${avatar(state.user)}<span><strong>${escape(state.user.name)}</strong><small>${roles[state.user.role]}</small></span>${icon('ChevronRight',15)}</a>` :
        `<a class="guest-login" href="#login">${icon('UserRound',18)} Masuk</a>`}</div>
    </aside>
    <div class="workspace">
      <header class="topbar"><div class="topbar-mobile">${brand()}</div><span class="area-name">${icon('MapPin',17)} Desa Merak Belantung</span>
      <div class="topbar-actions">${installButton()}${themeButton()}<a class="button secondary top-search" href="#cari" aria-label="Cari jadwal">${icon('Search',18)} <span>Cari jadwal</span></a>
      ${state.user?`<a class="button icon-button top-notifications" href="#notifikasi" data-notification-link aria-label="Notifikasi" ${current==='notifikasi'?'aria-current="page"':''}>${icon('Bell',19)}<span class="notification-badge" hidden aria-hidden="true"></span></a>`:''}</div></header>
      <main id="main" class="main" tabindex="-1">${backLink(current)}${content}</main>
    </div>
    <nav class="mobile-nav" aria-label="Navigasi HP">${navLinks(phoneActive,true)}</nav>
  </div>`;
}
function authentication() {
  const first=!!state.user?.temporary;
  return `<main id="main" class="auth" tabindex="-1">
    <header class="auth-header">${brand()}<div class="topbar-actions">${installButton()}${themeButton()}</div></header>
    <div class="auth-board">
      <img src="/static/merak-belantung.webp" width="1122" height="1402" fetchpriority="high" alt="">
      <div class="auth-intro">
        <p class="auth-kicker">Kuliah Kerja Nyata</p>
        <p class="auth-place">Merak Belantung</p>
        <p class="auth-date">${icon('CalendarDays',18)} ${periodLabel}</p>
      </div>
    </div>
    <section class="auth-panel"><div class="auth-inner">
       ${state.pending ? loading() : `
       ${first ? '<h1>Ganti password pertama</h1>' : `<h1>Selamat datang<svg aria-hidden="true" width="32" height="32" viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="3.6" stroke-linecap="round"><path d="m5 13 3-10m6 15 11-10m-6 19 10-2"/></svg></h1>`}
       <p>${first ? 'Buat password baru sebelum membuka jadwal.' : 'Masuk untuk mengelola jadwal dan rundown KKN.'}</p>
       ${state.error ? failure(state.error) : ''}
       ${first ? passwordForm(true) : `<form data-kind="login">
          ${field('username','Username','','text',{required:true,autocomplete:'username',symbol:'UserRound',placeholder:'Masukkan username'})}
          ${field('password','Password','','password',{required:true,autocomplete:'current-password',symbol:'Lock',placeholder:'Masukkan password'})}
          <div class="form-error" role="alert"></div><button class="button primary wide" type="submit">Masuk ${icon('ArrowRight',19)}</button>
       </form><div class="auth-guest"><span>atau</span>${link('dashboard','Lihat Jadwal','secondary wide','CalendarDays')}</div>`}`}
    </div></section></main>`;
}
function eventCard(event, simple=false) {
  const proker=prokerOf(event);
  const person=pj(event)|| (proker ? pj(proker) : '');
  const readyRundown=slots(event.id).length;
  return `<article class="event-line ${colorClass(proker)}"><div class="event-time"><b>${clock(event.start)}</b><small>${clock(event.end)}</small></div>
    <div class="event-content">${prokerChip(event)}<h3><a href="#rundown/${event.id}">${escape(event.name)}</a></h3>
    <div class="meta">${simple ? '' : `<span class="shift-label">${escape(eventShift(event))}</span><span aria-hidden="true">·</span>`}${icon('MapPin',15)}${escape(place(event)||'Tempat belum diisi')}${person ? `<span>· PJ ${escape(person)}</span>` : ''}${simple ? '' : `<span>· ${duration(event.start,event.end)}</span>`}</div>${!simple && !readyRundown ? chip('Rundown belum dibuat','warning') : ''}</div>
    <a aria-label="Buka ${escape(event.name)}" href="#rundown/${event.id}" class="icon-button">${icon('ChevronRight',20)}</a></article>`;
}
function dashboard() {
  const today=localDay();
  const schedule=events();
  const hasToday=schedule.some(event=>event.day===today);
  const upcoming=schedule.find(event=>secondsUntil(event.day,event.start)>Date.now()/1000);
  const open=state.data.prokers.filter(proker=>!schedule.some(event=>event.proker_id===proker.id&&slots(event.id).length));
  const supplies=state.data.items;
  const agendaDay=hasToday ? today : upcoming?.day ?? schedule.at(-1)?.day;
  const agenda=schedule.filter(event=>event.day===agendaDay);
  const title=hasToday ? 'Kegiatan hari ini' : upcoming ? 'Agenda terdekat' : 'Agenda terakhir';
  const total=state.data.prokers.length;
  const nextLabel=upcoming && upcoming.day!==agendaDay
    ? `${formatDay(upcoming.day)} · ${upcoming.name}` : 'Kegiatan berikutnya';
  return `<section class="dashboard-hero" aria-labelledby="dashboard-title">
    <div class="dashboard-hero-content"><p class="hero-date">${icon('CalendarDays',17)} ${dates.includes(today)?escape(formatDay(today)):periodLabel}</p>
    <h1 id="dashboard-title">Papan Rundown Posko</h1>
    ${link('timeline','Buka Timeline','hero-button','ArrowRight')}</div>
    <div class="dashboard-hero-media"><img src="/static/foto-kelompok.jpg" width="1280" height="854" alt="Foto bersama kelompok KKN Merak Belantung"></div>
  </section>
  <div class="dashboard-grid">
    <section class="panel agenda-panel"><div class="section-head"><h2>${agendaDay?title:'Agenda'}</h2>
      ${agendaDay?`<a class="day-link" href="#hari/${agendaDay}">${escape(formatDay(agendaDay))} ${icon('ChevronRight',16)}</a>`:''}</div>
      ${upcoming ? `<a class="countdown" href="#rundown/${upcoming.id}">${icon('Timer',18)}
        <span>${escape(nextLabel)}</span>
        <strong><span data-count="${secondsUntil(upcoming.day,upcoming.start)}">—</span> lagi</strong></a>`:''}
      ${htmlList(agenda,event=>eventCard(event,true),placeholder('Belum ada kegiatan','Jadwal akan muncul setelah kegiatan ditambahkan.'))}
    </section>
    <section class="panel prep-panel"><div class="section-head"><h2>Persiapan KKN</h2></div>
      <a class="prep-link" href="#proker">${icon('Layers3',20)}<span>Rundown proker</span>${icon('ChevronRight',18)}</a>
      ${total ? `<p><b>${total-open.length} dari ${total}</b> proker memiliki rundown</p>${progress(total-open.length,total)}` : '<p>Belum ada proker.</p>'}
      ${open.length ? `<div class="chips"><small>Belum ada rundown</small>${open.map(proker=>chip(proker.name,colorClass(proker))).join('')}</div>` : ''}
      <a class="prep-link" href="#checklist">${icon('ListChecks',20)}<span>Checklist perlengkapan</span>${icon('ChevronRight',18)}</a>
      ${suppliesProgress(supplies)}
    </section>
  </div>`;
}
function suppliesProgress(supplies) {
  if(!supplies.length) return '<p class="muted">Daftar barang belum diisi.</p>';
  const ready=supplies.filter(item=>item.ready).length;
  return `<p><b>${ready} dari ${supplies.length}</b> barang siap</p>${progress(ready,supplies.length)}`;
}
function progress(value,total) {
  return `<progress class="progress" aria-label="${value} dari ${total} siap" value="${value}" max="${Math.max(1,total)}"></progress>`;
}
function timelineCards(list, empty, showDetails=false) {
  const blocks=state.data.timeline_blocks??[];
  const rendered=new Set();
  function details(event) {
    if(!showDetails) return '';
    return `${event.details ? `<p class="detail-copy">${escape(event.details)}</p>` : ''}
      <div class="row-actions">${link('rundown/'+event.id,'Rundown Detail','secondary','List')}
      ${canEdit()?editButton('Edit kegiatan','events',event.id):''}</div>${auditInfo(event)}`;
  }
  return htmlList(list,event=>{
    const block=blocks.find(item=>item.event_ids.includes(event.id));
    if(!block) return showDetails ? `<div>${eventCard(event)}${details(event)}</div>` : eventCard(event);
    if(rendered.has(block)) return '';
    rendered.add(block);
    const members=list.filter(item=>block.event_ids.includes(item.id));
    return `<article class="event-line timeline-block"><div class="event-time"><b>${clock(block.start)}</b><small>${clock(block.end)}</small></div>
      <div class="event-content"><div class="stack">${members.map(item=>`<div><h3><a href="#rundown/${item.id}">${escape(item.name)}</a></h3>
        ${showDetails?details(item):''}</div>`).join('')}</div>
      ${showDetails?'':'<p class="meta">Jam per sesi tersedia di rundown masing-masing.</p>'}</div></article>`;
  },empty);
}
function timeline() {
  const list=events(), today=localDay();
  const dayList=dates.filter((day,i)=>(!state.filters.week || String(Math.ceil(i/7))===state.filters.week)
    && (!state.filters.proker || list.some(event=>event.day===day && String(event.proker_id)===state.filters.proker)));
  return `${touchTitle('Timeline Besar',periodLabel,
    button('Unduh Timeline','download-schedule','secondary','Download')+(canEdit()?button('Tambah Kegiatan','form','primary','Plus','data-table="events"'):''))}
  <div class="filters panel"><div class="filters-group">${field('week','Minggu',state.filters.week,'select',{options:[['','Semua minggu'],['0','Hari 0 · 10 Jan'],['1','Minggu 1 · 11–17 Jan'],['2','Minggu 2 · 18–24 Jan'],['3','Minggu 3 · 25 Jan']],filter:true})}
  ${field('proker','Fokus proker',state.filters.proker,'select',{options:[['','Semua proker'],...state.data.prokers.map(p=>[p.id,p.name])],filter:true})}</div>
  ${dates.includes(today)?link('hari/'+today,'Hari ini','secondary','CalendarCheck'):''}</div>
  <div class="timeline">
  ${htmlList(dayList,day=>{
    const listOfDay=list.filter(event=>event.day===day && (!state.filters.proker || String(event.proker_id)===state.filters.proker));
    return `<section class="timeline-day ${day===today?'today':''}"><div class="date-chip"><b>${Number(day.slice(-2))}</b><small>JAN</small></div>
      <div class="day-panel panel"><div class="day-head"><div><h2><a href="#hari/${day}">${escape(formatDay(day))}</a></h2>
       <span>Hari ${dates.indexOf(day)} · ${listOfDay.length} kegiatan</span></div>${day===today?chip('Hari ini','success'):''}
       <a class="icon-button" href="#hari/${day}" aria-label="Detail ${escape(formatDay(day))}">${icon('ChevronRight')}</a></div>
       ${timelineCards(listOfDay,'<p class="muted">Belum ada kegiatan pada hari ini.</p>')}</div></section>`;
  },placeholder('Tidak ada kegiatan untuk filter ini','Pilih minggu atau proker lain.',button('Bersihkan filter','clear-filters'))) }
  </div>`;
}
function dayView(day) {
  if(!dates.includes(day)) return missing('Hari tidak ditemukan','timeline');
  const list=events().filter(event=>event.day===day);
  const shifts=['Pagi','Sore'];
  if(list.some(event=>eventShift(event)==='Malam')) shifts.push('Malam');
  return `${touchTitle(formatDay(day),'Hari '+dates.indexOf(day)+' · KKN Desa Merak Belantung',
    canEdit()?button('Tambah Kegiatan','form','primary','Plus',`data-table="events" data-day="${day}"`):'')}
    <div class="stack">${shifts.map(shift=>`<section class="panel"><div class="section-head"><div><div class="eyebrow">Shift</div><h2>${shift}</h2></div>${icon('Clock3',23)}</div>
      ${timelineCards(list.filter(event=>eventShift(event)===shift),
        placeholder('Belum ada kegiatan '+shift.toLowerCase(),'',canEdit()?button('Tambah Kegiatan','form','secondary','Plus',`data-table="events" data-day="${day}" data-shift="${shift}"`):''),true)}
    </section>`).join('')}</div>`;
}
function prokerSchedule(linked, assigned) {
  if(!linked.length) return '<p class="muted">Tanggal pelaksanaan belum diisi.</p>';
  const first=linked[0].day, last=linked.at(-1).day;
  const period=first===last ? formatDay(first) : `${formatDay(first,{day:'numeric'})}–${formatDay(last,{day:'numeric',month:'long'})}`;
  return `<details class="proker-schedule" ${assigned?'open':''}>
    <summary>${icon('CalendarDays',17)}<span>${escape(period)} · ${linked.length} kegiatan</span>${icon('ChevronDown',17)}</summary>
    ${linked.map(event=>`<a class="record-link" href="#rundown/${event.id}"><span>${escape(event.name)}
      <small>${escape(formatDay(event.day))} · ${range(event)} WIB${slots(event.id).length?' · Rundown siap':''}</small></span>${icon('ChevronRight',17)}</a>`).join('')}
  </details>`;
}
function prokerView() {
  const schedule=events();
  return `${touchTitle('Menu Proker','Program kerja, jadwal pelaksanaan, dan status rundown.',canEdit()?button('Tambah Proker','form','primary','Plus','data-table="prokers"'):'')}
  <div class="proker-list">${htmlList(state.data.prokers,proker=>{
    const linked=schedule.filter(event=>event.proker_id===proker.id);
    const detailed=linked.find(event=>slots(event.id).length);
    const assigned=state.user?.role==='pj' && proker.assignee_id===state.user.id;
    let picker='', controls='';
    if(detailed && !assigned) controls=link('rundown/'+detailed.id,'Buka Rundown','primary','List');
    if(canEdit()) {
      if(!detailed) {
        if(linked.length>1) {
          picker=field('pick-event','Pilih kegiatan',linked[0].id,'select',{
            options:linked.map(event=>[event.id,`${formatDay(event.day)} · ${event.name}`]),custom:'data-pick-event'
          });
        }
        controls=linked.length
          ? button('Buat Rundown','open-rundown','primary','Plus',`data-event="${linked[0].id}"`)
          : button('Buat Rundown','form','primary','Plus',`data-table="events" data-proker="${proker.id}" data-after="rundown"`);
      }
      controls+=editButton('Edit proker','prokers',proker.id);
    }
    const info=[pj(proker),proker.place].filter(Boolean).join(' · ');
    return `<article class="panel proker-panel ${colorClass(proker)}">
      <div class="section-head"><div><h2>${escape(proker.name)}</h2>${info?`<p>${escape(info)}</p>`:''}</div>
        ${detailed?chip('Rundown siap','success'):chip('Rundown belum dibuat','warning')}</div>
      ${prokerSchedule(linked,assigned)}${picker}
      ${controls?`<div class="row-actions">${controls}</div>`:''}
      ${auditInfo(proker)}
    </article>`;
  },placeholder('Belum ada proker','Tambahkan program kerja untuk memulai.'))}</div>`;
}
function backLink(page) {
  if(page==='dashboard') return '';
  const [,id]=currentRoute();
  const event=page==='rundown' ? find('events',id) : null;
  const fallback={hari:'timeline', rundown:event ? 'hari/'+event.day : 'timeline',
    checklist:id ? 'checklist' : 'dashboard', 'kelola-akun':'akun', riwayat:'akun', 'ganti-password':'akun'};
  const previous=history.state?.previous;
  const canGoBack=typeof previous==='string' && routeAvailable(previous);
  const destination=canGoBack ? previous : fallback[page] || 'dashboard';
  const label=routeLabels[destination.split('/')[0]];
  return `<a class="button secondary back" href="#${escape(destination)}" ${canGoBack?'data-history-back':''}>${icon('ArrowLeft',18)} Kembali ke ${escape(label)}</a>`;
}
function missing(text, route='dashboard') { return placeholder(text,'Kembali ke halaman sebelumnya.',link(route,'Kembali')); }
function slotRow(event, slot, listed) {
  const overlaps=listed.some(other=>other.id!==slot.id&&other.start<slot.end&&other.end>slot.start);
  return `<article class="slot">
    <details><summary><span class="slot-time"><b>${clock(slot.start)}</b><small>${clock(slot.end)}</small></span>
    <span class="slot-label"><strong>${escape(slot.name)}</strong><small>${escape([pj(slot)?'PJ '+pj(slot):'',place(event),duration(slot.start,slot.end)].filter(Boolean).join(' · '))}</small></span>
    ${icon('ChevronDown',16)}</summary>
    <div class="slot-details">${[['Tujuan',slot.objective],['Langkah-langkah',slot.steps],['Perlengkapan',slot.supplies],['Catatan cadangan',slot.backup]].filter(([,value])=>value).map(([label,value])=>`<div><b>${label}</b><p>${escape(value)}</p></div>`).join('')||'<p class="muted">Rincian sesi belum diisi.</p>'}
      ${canEditRundown(event)?editButton('Edit sesi','slots',slot.id,event.id):''}${auditInfo(slot)}</div></details>
    ${overlaps?`<div class="slot-warning">${icon('CircleAlert',15)} Jam tumpang tindih</div>`:''}</article>`;
}
function rundown(id) {
  const event=find('events',id);
  if(!event) return missing('Kegiatan tidak ditemukan','timeline');
  const listed=slots(event.id), proker=prokerOf(event), written=notes(event.id);
  const overlap=listed.some((slot,i)=>listed.slice(i+1).some(other=>other.start<slot.end));

  return `${touchTitle('Rundown Detail',event.name,button('Unduh Rundown','download-schedule','secondary','Download',`data-event="${event.id}"`)
    +(canEdit()?editButton('Edit kegiatan','events',event.id):''))}
   <div class="event-banner panel ${colorClass(proker)}"><div class="event-banner-top">${prokerChip(event)}${chip(formatDay(event.day))}${chip(event.ready?'Persiapan siap':'Persiapan belum siap',event.ready?'success':'warning')}</div>
   <div class="meta rundown-meta"><span>${icon('Clock3',16)} ${range(event)} WIB · ${duration(event.start,event.end)}</span>
    <span>${icon('MapPin',16)} ${escape(place(event)||'Tempat belum diisi')}</span>${pj(event)?`<span>${icon('UserRound',16)} PJ ${escape(pj(event))}</span>`:''}</div>
   ${event.details?`<p class="detail-copy">${escape(event.details)}</p>`:''}${auditInfo(event)}</div>
   <section class="panel section rundown-tone ${colorClass(proker)}" data-session-list><div class="section-head"><h2>Daftar sesi</h2>
    ${listed.length?`<div class="head-actions session-actions">
      ${button('Buka semua','toggle-sessions','secondary','ChevronDown','aria-controls="rundown-sessions" aria-expanded="false"')}
      ${canEditRundown(event)?editButton('Tambah sesi','slots','',event.id):''}</div>`:''}</div>
    ${overlap?`<div class="alert warning" role="status">${icon('CircleAlert')} Ada sesi dengan jam tumpang tindih.</div>`:''}
    <div id="rundown-sessions">${htmlList(listed,slot=>slotRow(event,slot,listed),
      placeholder('Rundown belum dibuat','Sesi akan muncul di sini setelah ditambahkan.',canEditRundown(event)?button('Buat Rundown','form','primary','Plus',`data-table="slots" data-event="${event.id}"`):'','List'))}</div>
   </section>
   <section class="panel section"><div class="section-head"><h2>Checklist persiapan</h2>${link('checklist/'+event.id,'Buka Checklist','secondary','ListChecks')}</div>
      ${suppliesProgress(items(event.id))}</section>
   ${state.user ? `<section class="panel section"><div class="section-head"><h2>Catatan &amp; Kendala</h2>${canEdit()?editButton('Tambah Catatan','notes','',event.id):''}</div>
   ${htmlList(written,note=>`<article class="note"><b>${escape(state.data.people.find(person=>person.id===note.author_id)?.name||note.editor)}</b><small>${escape(stamp(note.created))}</small>
   ${[['Kendala',note.obstacle],['Perubahan jadwal/tempat',note.change],['Catatan laporan',note.report]].filter(([,value])=>value).map(([label,value])=>`<p><strong>${label}</strong><br>${escape(value)}</p>`).join('')}</article>`,
     placeholder('Belum ada catatan','','','NotebookPen'))}</section>` : ''}`;
}
function checklist(id) {
  const list=events(), chosen=id ? find('events',id) : null;
  if(id && !chosen) return missing('Kegiatan tidak ditemukan','checklist');
  const records=chosen?items(chosen.id):state.data.items;
  const prepared=records.filter(item=>item.ready).length;
  return `${touchTitle('Checklist Persiapan',
    chosen?chosen.name:'Perlengkapan dan penanggung jawab tiap kegiatan.',canEdit()&&list.length?editButton('Tambah barang','items','',chosen?.id):'')}
  <div class="panel filters"><div class="field">
    <span id="checklist-event-label">Kegiatan</span>
    <button type="button" class="button secondary checklist-trigger" data-action="pick-checklist-event"
      aria-haspopup="dialog" aria-controls="editor" aria-labelledby="checklist-event-label checklist-event-value">
      <span id="checklist-event-value">${chosen ? escape(formatDay(chosen.day)+' · '+chosen.name) : 'Semua kegiatan'}</span>
      ${icon('ChevronDown',17)}
    </button>
  </div>
  ${records.length?`<div class="progress-group"><strong>${prepared} dari ${records.length} siap</strong>${progress(prepared,records.length)}</div>`:''}</div>
  <div class="stack">${htmlList(chosen?[chosen]:list.filter(event=>items(event.id).length),event=>`<section class="panel section">
    <div class="section-head"><div><h2>${escape(event.name)}</h2><p>${escape(formatDay(event.day))} · ${range(event)} WIB</p></div>${prokerChip(event)}</div>
    ${htmlList(items(event.id),item=>`<div class="check-row"><div class="check-line">
      ${canEdit()?`<label class="check-control"><input type="checkbox" data-toggle="${item.id}" aria-label="Tandai ${escape(item.name)} siap" ${item.ready?'checked':''}><span>${icon('Check',16)}</span></label>`:''}
      <span><strong>${escape(item.name)}</strong><small>${escape([item.quantity,pj(item)?'PJ '+pj(item):''].filter(Boolean).join(' · ')||'Jumlah dan PJ belum diisi')}</small></span></div>
      ${chip(item.ready?'Siap':'Belum siap',item.ready?'success':'warning')}${canEdit()?editButton('Edit','items',item.id,event.id):''}
      </div>${auditInfo(item)}`,placeholder('Belum ada barang','',canEdit()?editButton('Tambah barang','items','',event.id):'','ListChecks'))}
    </section>`,placeholder('Checklist masih kosong',canEdit()?'Pilih kegiatan untuk mulai mencatat perlengkapan.':'Perlengkapan tiap kegiatan akan muncul di sini setelah ditambahkan oleh tim acara.',
    canEdit()&&list.length?editButton('Tambah barang','items','',''):'','ListChecks'))}</div>`;
}
function field(name,label,value='',type='text',options={}) {
  const {required=false, autocomplete='', options:choices=[], filter=false, custom='', help=''}=options;
  const errorId="field-error-"+(++fieldIndex);
  const id=`input-${fieldIndex}`;
  const attr=`name="${name}" aria-label="${escape(label)}" aria-describedby="${errorId}" ${required?'required':''} ${autocomplete?`autocomplete="${autocomplete}"`:''} ${filter?'data-filter':''} ${custom}`;
  let input;
  if(type==='select') {
    const selected=choices.find(([key])=>String(key)===String(value))??choices[0];
    input=`<select ${attr}>${choices.map(([key,text])=>`<option value="${escape(key)}" ${String(key)===String(value)?'selected':''}>${escape(text)}</option>`).join('')}</select>
      <button type="button" class="select-trigger" data-action="pick-option" aria-haspopup="dialog"
        aria-label="${escape(label)}" aria-describedby="${errorId}-selection ${errorId}">
        <span id="${errorId}-selection">${escape(selected?.[1]??'Pilih opsi')}</span>${icon('ChevronDown',17)}
      </button>`;
  } else if(type==='textarea') {
    input=`<textarea id="${id}" ${attr} rows="3">${escape(value)}</textarea>`;
  } else {
    const password=type==='password';
    input=`<input id="${id}" ${attr} type="${type}" value="${escape(value)}" ${options.placeholder?`placeholder="${escape(options.placeholder)}"`:''} ${password&&autocomplete==='new-password'?'minlength="8" maxlength="72"':''} ${type==='date'?`min="${dates[0]}" max="${dates.at(-1)}"`:''}>`;
    if(password || options.symbol) {
      input=`<div class="field-control">${options.symbol?icon(options.symbol,19):''}${input}
        ${password?`<button class="icon-button reveal" type="button" data-action="toggle-password" aria-label="Tampilkan password" aria-controls="${id}" aria-pressed="false">${icon('Eye',19)}</button>`:''}</div>`;
    }
  }
  const caption=`${escape(label)}${required?' <span class="required" aria-hidden="true">*</span>':''}`;
  const title=type==='select' ? `<span>${caption}</span>` : `<label for="${id}">${caption}</label>`;
  return `<div class="field">${title}${input}
    ${help?`<small class="field-help">${escape(help)}</small>`:''}<small class="field-error" id="${errorId}" data-error="${name}"></small></div>`;
}
function pickOption(trigger) {
  activeSelect=trigger.previousElementSibling;
  const entries=Array.from(activeSelect.options, (option,index)=>`<li><button type="button" class="checklist-choice"
    data-action="choose-option" data-index="${index}" ${option.selected?'aria-current="true"':''} ${option.disabled?'disabled':''}>
    <span>${escape(option.textContent)}</span>${option.selected?icon('Check',17):''}</button></li>`).join('');
  optionPicker.innerHTML=`<div class="dialog-head"><h2 id="option-picker-title">${escape(trigger.getAttribute('aria-label'))}</h2>
    ${button('Kembali','close-options','secondary','ArrowLeft')}</div>
    <div class="dialog-body"><ul class="checklist-choices">${entries}</ul></div>`;
  optionPicker.showModal();
  optionPicker.querySelector('[aria-current="true"]:enabled')?.focus();
}
function chooseOption(index) {
  const select=activeSelect;
  optionPicker.close();
  if(!select?.isConnected || select.selectedIndex===index) return;
  select.selectedIndex=index;
  select.dispatchEvent(new Event('change',{bubbles:true}));
}
function passwordForm(first=false) {
  return `<form data-kind="password">
    ${field('current', first?'Password sementara':'Password saat ini','','password',{required:true,autocomplete:'current-password'})}
    ${field('password','Password baru','','password',{required:true,autocomplete:'new-password',help:'Minimal 8 karakter.'})}
    ${field('confirmation','Ulangi password baru','','password',{required:true,autocomplete:'new-password'})}
    <div class="form-error" role="alert"></div>
    <div class="row-actions"><button class="button primary" type="submit">Simpan password</button>
       ${first?button('Keluar','logout','secondary','LogOut'):''}</div></form>`;
}
function accountView() {
  const user=state.user;
  const assigned=[
    ...state.data.prokers.filter(record=>record.assignee_id===user.id).map(record=>[record.name,'PJ proker','#proker']),
    ...events().filter(record=>record.assignee_id===user.id).map(record=>[record.name,formatDay(record.day),'#rundown/'+record.id]),
    ...state.data.slots.filter(record=>record.assignee_id===user.id).map(record=>[record.name,'Sesi · '+range(record),'#rundown/'+record.event_id]),
    ...state.data.items.filter(record=>record.assignee_id===user.id).map(record=>[record.name,'Perlengkapan · '+(record.ready?'Siap':'Belum siap'),'#checklist/'+record.event_id])
  ];
  return `${touchTitle('Akun','Profil dan pengaturan akses.')}`
   +`<section class="panel account-profile"><div class="profile-row">${avatar(user)}<div><h2>${escape(user.name)}</h2><p>@${escape(user.username)} · ${roles[user.role]}</p></div></div>
    <div class="row-actions">${link('ganti-password','Ganti password','secondary','KeyRound')}
    ${user.role==='admin'?link('kelola-akun','Kelola Akun','secondary','Users'):''}${link('riwayat','Riwayat Perubahan','secondary','History')}
    ${button('Keluar','logout','secondary','LogOut')}</div></section>
    <section class="panel section"><div class="section-head"><h2>Tugas saya</h2></div>
    ${htmlList(assigned,([name,label,href])=>`<a class="record-link" href="${href}"><span><strong>${escape(name)}</strong><small>${escape(label)}</small></span>${icon('ChevronRight',17)}</a>`,
      placeholder('Belum ada tugas yang ditetapkan','Tugas muncul setelah akunmu dipilih sebagai PJ.','','ListChecks'))}</section>`;
}
function accountsView() {
  if(state.user.role!=='admin') return missing('Akses Kelola Akun terbatas','akun');
  const reset=state.usesConfiguredPassword&&state.accounts?.some(account=>account.temporary)
    ? button('Terapkan password sementara','reset-temporary-form','secondary','KeyRound') : '';
  return `${touchTitle('Kelola Akun','Atur akses Admin, Anak Acara, dan PJ Proker.',reset+button('Tambah akun','account-form','primary','Plus'))}
   <section class="panel">${state.accountsError ? failure(state.accountsError) : !state.accounts ? loading() :
     htmlList(state.accounts,account=>`<article class="account-row"><div class="profile-row">${avatar(account)}<div><h3>${escape(account.name)}</h3>
       <p>@${escape(account.username)} · ${roles[account.role]}</p></div></div>
       <div class="chips">${chip(account.active?'Aktif':'Nonaktif',account.active?'success':'warning')}${account.temporary?chip('Password sementara'):''}</div>
       ${account.id===state.user.id?'<span class="muted">Akun ini</span>':`<div class="row-actions">
         ${button('Ubah peran','account-form','secondary','Pencil',`data-id="${account.id}" data-mode="role"`)}
         ${button('Reset password','account-form','secondary','KeyRound',`data-id="${account.id}" data-mode="reset"`)}
         ${button(account.active?'Nonaktifkan':'Aktifkan','account-form','secondary','Shield',`data-id="${account.id}" data-mode="active"`)}</div>`}
       ${auditInfo(account)}</article>`,placeholder('Belum ada akun'))}</section>`;
}
function historyView() {
  return `${touchTitle('Riwayat Perubahan','Perubahan terbaru pada data AcaraKu KKN.')}
    <section class="panel">${state.historyError?failure(state.historyError):!state.history?loading():
    htmlList(state.history,item=>`<article class="history-row"><div>${icon('History',18)}<span><b>${escape(item.action)}</b> · ${escape(item.label)}</span></div>
        <small>${escape(item.editor)} · ${escape(stamp(item.time))}</small></article>`,placeholder('Belum ada perubahan','','','History'))}</section>`;
}
function notificationsView() {
  const sound=button(notificationSoundEnabled?'Suara aktif':'Suara nonaktif','toggle-notification-sound','secondary',
    notificationSoundEnabled?'Volume2':'VolumeX',`aria-label="Suara notifikasi" aria-pressed="${notificationSoundEnabled}"`);
  if(state.notificationError && !state.notifications) {
    return touchTitle('Notifikasi','',sound)+failure(state.notificationError,false)
      +button('Coba lagi','reload-notifications','secondary','RefreshCw');
  }
  if(!state.notifications) return touchTitle('Notifikasi','',sound)+loading();
  return touchTitle('Notifikasi','Perubahan jadwal, rundown, dan pengingat kegiatan.',
    sound+(unreadNotifications()?button('Tandai semua dibaca','read-notifications','secondary','Check'):''))
    +`<section class="panel">${htmlList(state.notifications,item=>{
      const unread=!state.seenNotifications.has(item.id);
      return `<a class="record-link notification-row" href="#${escape(item.route)}" data-notification-id="${escape(item.id)}">${icon(item.kind==='Pengingat'?'Clock3':'Bell',18)}
        <span><strong>${escape(item.label)}</strong><small>${escape(item.detail)} · ${escape(stamp(item.time))}</small></span>
        ${unread?chip('Baru','success'):''}${icon('ChevronRight',17)}</a>`;
    },placeholder('Belum ada notifikasi','','','Bell'))}</section>`;
}
function searchView() {
  const q=state.query.trim().toLocaleLowerCase('id-ID');
  const results=[];
  const has=(...values)=>values.some(value=>String(value||'').toLocaleLowerCase('id-ID').includes(q));
  if(q){
    for(const event of events()) {
      if(has(event.name,event.details,place(event),pj(event))) results.push([event.name,formatDay(event.day)+' · '+range(event),'rundown/'+event.id,'Kegiatan']);
    }
    for(const proker of state.data.prokers) {
      if(has(proker.name,proker.pj)) {
        const linked=events().filter(event=>event.proker_id===proker.id);
        const event=linked.find(item=>slots(item.id).length)||linked[0];
        results.push([proker.name,event?formatDay(event.day):'Tanggal belum diisi',event?'rundown/'+event.id:'proker','Proker']);
      }
    }
    for(const slot of state.data.slots) {
      if(has(slot.name,slot.objective,pj(slot))) results.push([slot.name,find('events',slot.event_id).name+' · '+range(slot),'rundown/'+slot.event_id,'Sesi']);
    }
  }
  return `${touchTitle('Cari jadwal','Cari kegiatan, proker, atau sesi rundown.')}
    <form class="panel filters" data-kind="search">${field('q','Kata kunci',state.query,'search',{required:true})}
      <button class="button primary" type="submit">${icon('Search',17)} Cari</button></form>
    <section class="panel">${htmlList(results,([title,detail,route,label])=>`<a class="record-link" href="#${route}">
      <span><strong>${escape(title)}</strong><small>${escape(detail)}</small></span>${chip(label)}${icon('ChevronRight',17)}</a>`,
      placeholder(q?'Tidak ada hasil':'Masukkan kata kunci',q?'Coba nama kegiatan, proker, atau sesi yang lain.':'Contoh: Anti-Bullying atau Pembukaan.','','Search'))}</section>`;
}
function loading() {
  return `<div class="skeleton" role="status"><span></span><span></span><span></span><p>Memuat data…</p></div>`;
}
function render() {
  if(state.pending && location.hash && currentRoute()[0]!=='login') {
    app.innerHTML=`<main class="initial" id="main" tabindex="-1">${loading()}</main>`;
    return;
  }
  if(state.pending||state.user?.temporary||(!state.user&&!isGuestView())) {
    app.innerHTML=authentication();
    return;
  }
  const [page,id]=currentRoute();
  const views={dashboard,timeline,hari:()=>dayView(id),proker:prokerView,rundown:()=>rundown(id),
    checklist:()=>checklist(id),akun:accountView,'kelola-akun':accountsView,riwayat:historyView,cari:searchView,notifikasi:notificationsView,
    'ganti-password':()=>`${touchTitle('Ganti password','Perbarui password untuk akun ini.')}<div class="panel form-panel">${passwordForm()}</div>`};
  const content=state.error ? failure(state.error) : !state.data ? loading() :
    Object.hasOwn(views,page) ? views[page]() : missing('Halaman tidak ditemukan');
  app.innerHTML=shell(content,page);
  updateNotificationBadge();
  tick();
}
function tick() {
  document.querySelectorAll('[data-count]').forEach(el=>{
    const seconds=Number(el.dataset.count)-Math.floor(Date.now()/1000);
    if(seconds<=0) {
      render();
      return;
    }
    const days=Math.floor(seconds/86400),hours=Math.floor(seconds/3600)%24,minutes=Math.floor(seconds/60)%60;
    const pad=value=>String(value).padStart(2,'0');
    el.textContent=days ? `${days} hari ${hours} jam` : `${pad(hours)}:${pad(minutes)}:${pad(seconds%60)}`;
  });
}
async function routeData() {
  if(!state.user||state.user.temporary) return;
  const [page]=currentRoute();
  if(page==='notifikasi') await loadNotifications();
  if(page==='riwayat') {
    state.historyError='';
    try { state.history=(await api('history')).history; }
    catch(error) { state.historyError=error.message; }
    if(currentRoute()[0]===page) render();
  }
  if(page==='kelola-akun'&&state.user.role==='admin') {
    state.accountsError='';
    try {
      const result=await api('accounts');
      state.accounts=result.accounts;
      state.usesConfiguredPassword=result.uses_configured_password;
    }
    catch(error) { state.accountsError=error.message; }
    if(currentRoute()[0]===page) render();
  }
}
function panel(title, body) {
  if(!dialog.open) lastFocus=document.activeElement;
  panelVersion++;
  dialog.innerHTML=`<div class="dialog-head"><h2 id="dialog-title">${escape(title)}</h2>
    ${button('Kembali','close','secondary','ArrowLeft')}</div><div class="dialog-body">${body}</div>`;
  if(!dialog.open) dialog.showModal();
  dialog.querySelector('form input, form select, textarea, button')?.focus();
}
function closePanel() {
  if(optionPicker.open) optionPicker.close();
  if(dialog.open) dialog.close();
}
dialog.addEventListener('close',()=>{if(lastFocus?.isConnected) lastFocus.focus();});
function downloadPanel(eventId) {
  const target=eventId ? `rundown/${eventId}` : 'timeline';
  const filters=new URLSearchParams(Object.entries(state.filters).filter(([,value])=>value)).toString();
  const query=!eventId&&filters ? `?${filters}` : '';
  panel(eventId?'Unduh Rundown':'Unduh Timeline',`<p class="muted">${eventId?'Pilih format berkas.':'Isi unduhan mengikuti filter Timeline.'}</p>
    <div class="row-actions download-options">
      ${['PDF','CSV'].map(format=>`<a class="button ${format==='PDF'?'primary':'secondary'}" download href="/api/public/export/${format.toLowerCase()}/${target}${escape(query)}">${icon('Download',17)} Unduh ${format}</a>`).join('')}
    </div>`);
}
function checklistPicker() {
  const [,selected]=currentRoute();
  const choice=(id,title,date='')=>{
    const active=String(id)===(selected||'');
    return `<li><button type="button" class="checklist-choice" data-action="select-checklist-event"
      data-event="${escape(id)}"${active?' aria-current="true"':''}>
      <span>${date?`<small>${escape(date)}</small>`:''}<strong>${escape(title)}</strong></span>
      ${active ? icon('Check',18) : ''}
    </button></li>`;
  };
  const choices=events().map(event=>choice(event.id,event.name,formatDay(event.day)));
  panel('Pilih kegiatan',`<ul class="checklist-choices">${choice('','Semua kegiatan')}${choices.join('')}</ul>`);
}
function updateSessionToggle(list) {
  const control=list.querySelector('[data-action="toggle-sessions"]');
  if(!control) return;
  const expanded=!!list.querySelector('.slot details[open]');
  control.setAttribute('aria-expanded',String(expanded));
  control.lastChild.textContent=expanded ? 'Tutup semua' : 'Buka semua';
}
function panelForm(kind, fields, data='', destructive='') {
  return `<form data-kind="${kind}" ${data}>${fields}<div class="form-error" role="alert"></div>
     <div class="row-actions form-actions"><button class="button primary" type="submit">Simpan</button>
       ${button('Batal','close')}${destructive}</div></form>`;
}
function recordForm(control) {
  const {table,id,event:parent,day,shift,proker,after}=control.dataset;
  const existing=id?find(table,id):null;
  const record=existing||{};
  const labels={prokers:'proker',events:'kegiatan',slots:'sesi',items:'barang',notes:'catatan'};
  const event=find('events',parent||record.event_id);
  const people=[['','Pilih akun PJ (opsional)'],...state.data.people.filter(p=>p.active||p.id===record.assignee_id).map(p=>[p.id,p.name+(p.active?'':' (nonaktif)')])];
  const names={prokers:'Nama proker',events:'Nama kegiatan',slots:'Nama sesi',items:'Nama barang'};
  const chosenProker=find('prokers',proker);
  const title=(existing?'Edit ':'Tambah ')+labels[table];
  let html=table==='notes'?'':field('name',names[table],record.name || (table==='events'?chosenProker?.name:'') ||'','text',{required:true});
  if(['slots','items','notes'].includes(table)){
    const choices=events().map(entry=>[entry.id,`${formatDay(entry.day)} · ${entry.name}`]);
    if(event) {
      html+=`<input type="hidden" name="event_id" value="${event.id}"><p class="form-context">${escape(event.name)}</p>`;
    } else {
      html+=field('event_id','Kegiatan',record.event_id,'select',{required:true,options:[['','Pilih kegiatan'],...choices]});
    }
  }
  if(table==='prokers') {
    html+=field('color','Warna proker',record.color||'daun','select',{options:Object.entries(colors)});
    if(!existing) {
      html+=`<fieldset><legend>Jadwalkan sekarang (opsional)</legend>${field('day','Tanggal pelaksanaan','','date')}
        <div class="field-pair">${field('start','Jam mulai','','time')}${field('end','Jam selesai','','time')}</div>
        ${field('shift','Shift','Pagi','select',{options:[['Pagi','Pagi'],['Sore','Sore']]})}</fieldset>`;
    } else {
      const linked=events().filter(entry=>entry.proker_id===record.id);
      html+=`<div class="form-context"><strong>Tanggal pelaksanaan</strong>${htmlList(linked,
        entry=>`<a href="#rundown/${entry.id}" data-action="close">${escape(formatDay(entry.day))} · ${range(entry)} ${icon('ArrowUpRight',14)}</a>`,
        '<p>Belum dijadwalkan.</p>')}</div>`;
    }
  }
  if(table==='events'){
    html+=field('day','Tanggal pelaksanaan',record.day||day||localDayIfValid(),'date',{required:true});
    html+=field('shift','Shift',record.shift||shift||'Pagi','select',{required:true,options:[['Pagi','Pagi'],['Sore','Sore']]});
    html+=field('proker_id','Fokus proker',record.proker_id||proker,'select',{options:[['','Tanpa proker'],...state.data.prokers.map(p=>[p.id,p.name])]});
    html+=field('details','Keterangan',record.details,'textarea');
  }
  if(table==='events'||table==='slots'){
    const lastEnd=event?slots(event.id).at(-1)?.end:null;
    const nextStart=event?(lastEnd&&lastEnd<event.end?lastEnd:event.start):null;
    const start=record.start??nextStart;
    const end=record.end===undefined?(event&&start!==null?Math.min(event.end,start+15):null):record.end;
    html+=`<div class="field-pair">${field('start','Jam mulai',start===null?'':clock(start,':'),'time',{required:true})}
       ${field('end','Jam selesai',end===null?'':clock(end,':'),'time',{required:true})}</div>
       <p class="time-preview muted" data-time-preview></p>`;
  }
  if(table==='events'||table==='prokers') html+=field('place','Tempat',record.place,'text');
  if(table==='slots') html+=field('objective','Tujuan',record.objective,'textarea')
    +field('steps','Langkah-langkah',record.steps,'textarea')+field('supplies','Perlengkapan',record.supplies,'textarea')
    +field('backup','Catatan cadangan',record.backup,'textarea');
  if(table==='items') html+=field('quantity','Jumlah',record.quantity,'text');
  if(table==='items'||table==='events') {
    html+=field('ready','Status persiapan',String(!!record.ready),'select',{options:[['false','Belum siap'],['true','Siap']]});
  }
  if(table==='notes') html+=field('obstacle','Kendala','','textarea')+field('change','Perubahan jadwal/tempat','','textarea')
    +field('report','Catatan untuk laporan','','textarea');
  else html+=field('pj','PJ',record.pj,'text',{help:'Boleh diisi peran seperti MC atau Pemateri.'})
    +field('assignee_id','Akun penanggung jawab',record.assignee_id,'select',{options:people});
  const destroy=existing ? button('Hapus '+labels[table],'confirm-delete','danger','Trash2',
    `data-id="${existing.id}" data-table="${table}"`) : '';
  panel(title,panelForm('record',html,`data-table="${table}" data-id="${id||''}" data-after="${after||''}"`,destroy));
  updateTimePreview(dialog.querySelector('form'));
}
function localDayIfValid() { const today=localDay(); return dates.includes(today)?today:''; }
function accountForm(control) {
  const {id,mode}=control.dataset;
  const record=state.accounts?.find(account=>account.id===Number(id));
  const roleOptions=Object.entries(roles);
  const passwordInput=label=>state.usesConfiguredPassword
    ? '<p>Password sementara dari konfigurasi akan digunakan.</p>'
    : field('password',label,'','password',{required:true,autocomplete:'new-password'});
  if(!id) {
    panel('Tambah akun',panelForm('account',field('name','Nama','','text',{required:true})
      +field('username','Username','','text',{required:true})
      +passwordInput('Password sementara')
      +field('role','Peran','pj','select',{options:roleOptions,required:true})));
    return;
  }
  if(!record) return;
  let html=`<p class="form-context">${escape(record.name)} · @${escape(record.username)}</p>`;
  if(mode==='role') html+=field('role','Peran',record.role,'select',{options:roleOptions});
  if(mode==='reset') html+=passwordInput('Password sementara baru');
  if(mode==='active') html+=`<p>${record.active?'Akun akan keluar dari sesi aktif dan tidak bisa login selama nonaktif.':'Akun dapat login kembali setelah diaktifkan.'}</p>`;
  panel({role:'Ubah peran',reset:'Reset password',active:record.active?'Nonaktifkan akun':'Aktifkan akun'}[mode],
    panelForm('account',html,`data-id="${record.id}" data-mode="${mode}" data-active="${record.active?'false':'true'}"`));
}
function confirmDelete(control) {
  const {table,id}=control.dataset, record=find(table,id);
  if (!record) return;
  const detail=table==='events'?' Sesi, checklist, dan catatan kegiatan ini ikut dihapus.':'';
  panel('Konfirmasi penghapusan',`<p>Hapus <strong>${escape(record.name)}</strong>?${detail}</p>
   <form data-kind="delete" data-table="${table}" data-id="${id}">
    <div class="form-error" role="alert"></div><div class="row-actions"><button class="button danger" type="submit">Hapus</button>
    ${button('Batal','close')}</div></form>`);
}
function formError(form,error) {
  if(!form.isConnected) return;
  const target=form.querySelector('.form-error');
  if(target) target.textContent=error.message;
  for(const [key,message] of Object.entries(error.fields||{})){
    const field=form.querySelector(`[data-error="${CSS.escape(key)}"]`);
    if(field){ field.textContent=message; }
    form.elements.namedItem(key)?.setAttribute('aria-invalid','true');
  }
  const first=form.querySelector('[aria-invalid="true"]');
  (first?.matches('select') && !first.getClientRects().length ? first.nextElementSibling : first)?.focus();
}
function updateTimePreview(form) {
  const preview=form?.querySelector('[data-time-preview]');
  if(!preview) return;
  const value=key=>{
    const time=form.elements.namedItem(key).value;
    if(!time) return NaN;
    const [h,m]=time.split(':').map(Number);
    return h*60+m;
  };
  const start=value('start'),end=value('end');
  preview.textContent=end>start?'Durasi '+duration(start,end):'';
}
async function save(form) {
  const kind=form.dataset.kind;
  const payload=Object.fromEntries(new FormData(form));
  if(kind==='search') { state.query=payload.q; render(); return; }
  const table=form.dataset.table, id=form.dataset.id, after=form.dataset.after;
  form.querySelectorAll('.form-error,.field-error').forEach(node=>{node.textContent='';});
  form.querySelectorAll('[aria-invalid]').forEach(node=>node.removeAttribute('aria-invalid'));
  const submit=form.querySelector('[type=submit]');
  if(submit.disabled) return;
  const old=submit.innerHTML, version=panelVersion;
  submit.disabled=true;
  submit.textContent='Memproses…';
  try {
    if(kind==='login'||kind==='password') {
      const data=await api(kind,'POST',payload);
      setUser(data.user);
      state.data=null;
      state.error='';
      if(!state.user.temporary) {
        if(kind==='password') show('Password berhasil diganti.');
        location.hash='dashboard';
        await loadData();
        void loadNotifications();
      } else render();
      return;
    }
    if(kind==='account') {
      if(id) {
        payload.action=form.dataset.mode;
        if(payload.action==='active') payload.active=form.dataset.active==='true';
      }
      await api('accounts'+(id?'/'+id:''),id?'PATCH':'POST',payload);
      if(version===panelVersion) closePanel();
      show('Perubahan akun tersimpan.');
      await routeData();
      return;
    }
    if(kind==='reset-temporary') {
      const {count}=await api('accounts/reset-temporary','POST',{});
      if(version===panelVersion) closePanel();
      show(`Password sementara diperbarui untuk ${count} akun.`);
      await routeData();
      return;
    }
    if(kind==='delete') {
      const removed=find(table,id);
      await api(`records/${table}/${id}`,'DELETE');
      if(version===panelVersion) closePanel();
      if(table==='events' && currentRoute()[0]==='rundown') location.hash='hari/'+removed.day;
      show('Data dihapus.');
      await loadData();
      return;
    }
    if(kind==='record') {
      if(Object.hasOwn(payload,'ready')) payload.ready=payload.ready==='true';
      if(table==='slots') {
        const toMin=time=>{const [hour,minute]=time.split(':').map(Number);return hour*60+minute;};
        const start=toMin(payload.start), end=toMin(payload.end);
        const clashes=slots(Number(payload.event_id)).filter(slot=>slot.id!==Number(id)&&slot.start<end&&slot.end>start);
        if(clashes.length&&form.dataset.warned!==`${start}:${end}`) {
          form.dataset.warned=`${start}:${end}`;
          form.querySelector('.form-error').textContent='Jam tumpang tindih dengan '+clashes.map(slot=>slot.name).join(', ')+'. Klik Simpan lagi jika tetap ingin menyimpan.';
          return;
        }
      }
      const result=await api(`records/${table}`+(id?'/'+id:''),id?'PATCH':'POST',payload);
      if(version===panelVersion) closePanel();
      if(after==='rundown') location.hash='rundown/'+result.id;
      show(result.warnings?.length ? result.warnings.join(' ') : 'Perubahan tersimpan.');
      await loadData();
    }
  } catch(error) {
    formError(form,error);
  } finally {
    if(submit.isConnected) {submit.disabled=false;submit.innerHTML=old;}
  }
}
async function handleAction(control) {
  const {action,event}=control.dataset;
  if(action==='toggle-theme') {
    applyTheme(document.documentElement.dataset.theme!=='dark');
    try { localStorage.setItem('acaraku-theme',document.documentElement.dataset.theme); }
    catch { /* Keep the active theme for this page. */ }
    control.setAttribute('aria-pressed',String(document.documentElement.dataset.theme==='dark'));
    return;
  }
  if(action==='toggle-password') {
    const input=document.getElementById(control.getAttribute('aria-controls'));
    const visible=input.type==='password';
    input.type=visible?'text':'password';
    control.setAttribute('aria-pressed',String(visible));
    control.innerHTML=icon(visible?'EyeOff':'Eye',19);
    return;
  }
  if(action==='install-app') {
    if(await requestInstall()) return;
    const appleMobile=/iP(ad|hone|od)/.test(navigator.userAgent)
      || (navigator.platform==='MacIntel' && navigator.maxTouchPoints>1);
    const instructions=appleMobile
      ? '<p>Di Safari, ketuk <strong>Bagikan → Tambahkan ke Layar Utama</strong>. Aktifkan <strong>Buka sebagai App Web</strong> jika tersedia, lalu ketuk <strong>Tambah</strong>.</p>'
      : '<p>Buka AcaraKu di Chrome atau Edge. Pilih ikon <strong>Pasang</strong> di bilah alamat atau buka menu browser dan pilih <strong>Pasang aplikasi</strong> atau <strong>Tambahkan ke layar utama</strong>.</p>';
    panel('Pasang AcaraKu KKN',instructions);
    return;
  }
  if(action==='pick-option') pickOption(control);
  if(action==='choose-option') chooseOption(Number(control.dataset.index));
  if(action==='close-options') optionPicker.close();
  if(action==='form') recordForm(control);
  if(action==='account-form') accountForm(control);
  if(action==='reset-temporary-form') panel('Terapkan password sementara',panelForm('reset-temporary',
    '<p>Perbarui akun yang masih memakai password sementara. Pengguna yang sudah mengganti password tetap memakai password mereka sendiri.</p>'));
  if(action==='confirm-delete') confirmDelete(control);
  if(action==='close') closePanel();
  if(action==='download-schedule') downloadPanel(event);
  if(action==='pick-checklist-event') checklistPicker();
  if(action==='select-checklist-event') {
    closePanel();
    navigate('checklist'+(event?'/'+event:''));
  }
  if(action==='reload-notifications') await loadNotifications();
  if(action==='toggle-notification-sound') {
    notificationSoundEnabled=!notificationSoundEnabled;
    notificationSoundPending=notificationSoundEnabled;
    try { localStorage.setItem('acaraku-notification-sound',notificationSoundEnabled?'on':'off'); }
    catch { /* The current page still honors the setting. */ }
    unlockNotificationAudio();
    render();
    app.querySelector('[data-action="toggle-notification-sound"]')?.focus();
  }
  if(action==='read-notifications') {
    markNotificationsRead(state.notifications.map(item=>item.id));
    render();
  }
  if(action==='clear-filters') {state.filters={week:'',proker:''};render();}
  if(action==='toggle-sessions') {
    const list=control.closest('[data-session-list]');
    const expand=control.getAttribute('aria-expanded')!=='true';
    list.querySelectorAll('.slot details').forEach(details=>{ details.open=expand; });
    updateSessionToggle(list);
  }
  if(action==='open-rundown') {
    const chosen=control.closest('.proker-panel')?.querySelector('[data-pick-event]')?.value||event;
    navigate('rundown/'+chosen);
  }
  if(action==='reload') {
    if(isGuestView()) await loadData();
    else if(!state.user) await bootstrap();
    else if(state.error) await loadData();
    else await routeData();
  }
  if(action==='logout'){
    await api('logout','POST');
    setUser(null);state.data=null;state.accounts=null;state.history=null;state.error='';state.query='';state.filters={week:'',proker:''};
    closePanel();
    history.replaceState(null,'',location.pathname);
    render();
  }
}
document.addEventListener('submit',event=>{
  if(!event.target.dataset.kind) return;
  event.preventDefault();
  void save(event.target);
});
document.addEventListener('invalid',event=>{
  const select=event.target;
  if(!select.matches('.field select')) return;
  const trigger=select.nextElementSibling;
  if(!trigger.getClientRects().length) return;
  event.preventDefault();
  trigger.setAttribute('aria-invalid','true');
  select.parentElement.querySelector('.field-error').textContent='Pilih salah satu opsi.';
  trigger.focus();
},true);
document.addEventListener('click',unlockNotificationAudio,true);
document.addEventListener('keydown',event=>{if(!event.repeat) unlockNotificationAudio();},true);
document.addEventListener('click',event=>{
  const anchor=event.target.closest('a[href^="#"]');
  if(anchor && !event.defaultPrevented && event.button===0 && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
    if(anchor.hash==='#main') {
      event.preventDefault();
      document.getElementById('main')?.focus();
      return;
    }
    const destination=anchor.hash.slice(1);
    if(anchor.hasAttribute('data-history-back')) {
      event.preventDefault();
      history.back();
      return;
    }
    if(!anchor.classList.contains('back') && destination!=='login' && routeAvailable(destination)
        && ((state.user && !state.user.temporary) || isGuestView())) {
      event.preventDefault();
      if(anchor.dataset.notificationId) markNotificationsRead([anchor.dataset.notificationId]);
      navigate(destination);
      return;
    }
  }
  const control=event.target.closest('[data-action]');
  if(control) handleAction(control).catch(error=>{
    if(error.status===401) return;
    panel('Tindakan belum selesai',failure(error.message,false)+button('Tutup','close'));
  });
});
document.addEventListener('input',event=>{
  const input=event.target;
  if(input.matches('[name=start],[name=end]')) updateTimePreview(input.form);
});
document.addEventListener('toggle',event=>{
  const list=event.target.closest('[data-session-list]');
  if(list && event.target.matches('.slot details')) updateSessionToggle(list);
},true);
document.addEventListener('change',async event=>{
  const input=event.target;
  if(input.matches('.field select')) {
    const trigger=input.nextElementSibling;
    trigger.firstElementChild.textContent=input.selectedOptions[0]?.textContent??'Pilih opsi';
    trigger.removeAttribute('aria-invalid');
    input.removeAttribute('aria-invalid');
    input.parentElement.querySelector('.field-error').textContent='';
  }
  if(input.matches('[data-filter]')) {
    state.filters[input.name]=input.value;
    render();
    const next=app.querySelector(`[data-filter][name="${input.name}"]`);
    (next?.getClientRects().length ? next : next?.nextElementSibling)?.focus();
  }
  if(input.matches('[data-toggle]')) {
    input.disabled=true;
    try {
      await api(`items/${input.dataset.toggle}/toggle`,'POST',{ready:input.checked});
      await loadData();
    } catch(error) {
      input.checked=!input.checked;
      if(error.status!==401) panel('Checklist belum tersimpan',failure(error.message,false));
    } finally {input.disabled=false;}
  }
});
function routeChanged() {
  closePanel();
  if(!state.user&&!isGuestView()) { state.data=null; state.error=''; }
  render();
  app.querySelector('main')?.focus({preventScroll:true});
  window.scrollTo(0,0);
  if(isGuestView()&&!state.pending&&!state.data&&!state.error) void loadData();
  void routeData();
}
window.addEventListener('hashchange',routeChanged);
setInterval(tick,1000);
setInterval(()=>{if(!document.hidden) void loadNotifications();},30000);
document.addEventListener('visibilitychange',()=>{
  if(document.hidden) return;
  playPendingNotificationSound();
  void loadNotifications();
});
setInterval(async ()=>{
  if(currentRoute()[0]!=='rundown'||state.pending||state.user?.temporary||dialog.open||document.hidden) return;
  const user=state.user;
  try{
    const fresh=await api(overviewEndpoint());
    if(dialog.open||currentRoute()[0]!=='rundown'||state.user!==user) return;
    if(JSON.stringify(fresh)!==JSON.stringify(state.data)){
      const opened=Array.from(document.querySelectorAll('.slot details')).map(item=>item.open);
      state.data=fresh;
      render();
      document.querySelectorAll('.slot details').forEach((item,i)=>{item.open=!!opened[i];});
    }
  }catch(error){ if(error.status!==401) show(error.message); }
},20000);
void bootstrap();
