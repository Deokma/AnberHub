'use strict';
const q=document.querySelector('#query'),kind=document.querySelector('#kind'),cards=document.querySelector('#cards'),more=document.querySelector('#more');
const tabs=[...document.querySelectorAll('#sources button')];
const PAGE=24;
const released=e=>e.source==='OldBits'&&e.status==='Available';
const early=e=>e.source==='OldBits'&&e.status==='Early access';
const future=e=>e.source==='OldBits'&&!released(e)&&!early(e);
function inSection(e,section){
 if(section==='OldBits')return released(e);
 if(section==='OldBitsEarly')return early(e);
 if(section==='OldBitsUpcoming')return future(e);
 if(!section)return !future(e);
 return e.source===section;
}
const sectionNames={'':'Game library',PortMaster:'PortMaster',OldBits:'OldBits: Released',OldBitsEarly:'OldBits: Early access',OldBitsUpcoming:'OldBits: Upcoming',Deokma:'Deokma Ports'};
let entries=[],found=[],rendered=0,source='',timer;
const el=(tag,cls,text)=>{const a=document.createElement(tag);if(cls)a.className=cls;if(text)a.textContent=text;return a;};
const makeLink=(text,url)=>{const a=el('a','',text);a.href=url;a.target='_blank';a.rel='noopener noreferrer';return a;};
const own=new Set(['everlastingsummer','graveyardkeeper','harrypotter','sonicdx','tinybunny']);
function coverUrl(e){
 if(e.source==='Deokma'&&own.has(e.id.slice(7)))return 'covers/'+e.id.slice(7)+'.webp';
 if(e.source==='PortMaster'&&typeof e.cover==='string'&&/^https:\/\/raw\.githubusercontent\.com\/PortsMaster\/PortMaster-(?:New|Releases)\/refs\/heads\/main\/ports\/[A-Za-z0-9._+-]+\/[A-Za-z0-9._+-]+\.(?:png|jpe?g|webp)$/i.test(e.cover))return e.cover;
 if(e.source==='OldBits'&&/^ob:[A-Za-z0-9_-]+$/.test(e.id))return 'https://oldbits.net/media/covers/'+e.id.slice(3)+'_lb.webp';
 return '';
}
function makeCard(entry,index){
 const a=el('article','card'),frame=el('div','cover');frame.dataset.source=entry.source;
 const url=coverUrl(entry);
 if(url){
  const image=el('img');image.alt=entry.title+' artwork';image.width=320;image.height=200;
  image.loading=index<8?'eager':'lazy';image.decoding='async';image.fetchPriority=index<4?'high':'low';
  image.addEventListener('load',()=>{image.decode().catch(()=>{}).then(()=>{if(image.isConnected)image.classList.add('loaded');});},{once:true});
  image.addEventListener('error',()=>image.remove(),{once:true});
  image.src=url;frame.append(image);
 }
 a.append(frame,el('h3','',entry.title),el('div','meta',entry.source+' · '+entry.status),el('div','meta',entry.kind),el('div','meta',entry.compatible));
 const links=el('div','actions');links.append(makeLink('Details ↗',entry.info));
 if((entry.source==='PortMaster'||entry.source==='Deokma')&&entry.package&&entry.url)links.append(makeLink('Download ZIP ↗',entry.url));
 if(entry.id==='deokma:sonicdx'&&entry.package==='sonicdx-muos-r12-ui-cache-preview.zip')links.append(makeLink('R12 source ↗','https://deokma.github.io/AnberHub/download/ports/sonicdx-muos-r12-ui-cache-source.tar.gz'));
 a.append(links);return a;
}
function append(){
 const end=Math.min(rendered+PAGE,found.length),fragment=document.createDocumentFragment();
 for(let i=rendered;i<end;i++)fragment.append(makeCard(found[i],i));
 cards.append(fragment);rendered=end;more.hidden=rendered>=found.length;
 document.querySelector('#results').textContent=rendered+' of '+found.length+' games';
 document.querySelector('#empty').hidden=found.length!==0;
}
function filter(){
 cards.dataset.source=source.startsWith('OldBits')?'OldBits':source;
 const needle=q.value.trim().toLowerCase();
 found=entries.filter(e=>inSection(e,source)&&(!needle||e.title.toLowerCase().includes(needle))&&(!kind.value||(kind.value==='ready'?e.kind==='Ready to run':e.compatible==='RG40XX H / muOS')));
 rendered=0;document.querySelector("main").scrollTop=0;cards.replaceChildren();append();
}
for(const button of tabs)button.addEventListener('click',()=>{
 source=button.dataset.source;kind.value='';for(const b of tabs)b.setAttribute('aria-pressed',String(b===button));
 const name=sectionNames[source];
 document.querySelector('#heading').textContent=name;document.querySelector('#location').textContent=name;filter();
});
q.addEventListener('input',()=>{clearTimeout(timer);timer=setTimeout(filter,100);});kind.addEventListener('change',filter);more.addEventListener('click',append);
fetch('./catalog.json').then(r=>{if(!r.ok)throw Error('catalog unavailable');return r.json();}).then(data=>{
 if(data.schema!==1||!Array.isArray(data.entries))throw Error('schema');
 entries=data.entries;
 for(const b of tabs)b.querySelector('small').textContent=entries.filter(e=>inSection(e,b.dataset.source)).length;
 document.querySelector('#counts').textContent=entries.length+' catalog entries · '+entries.filter(future).length+' upcoming OldBits titles';filter();
}).catch(()=>{document.querySelector('#counts').textContent='Catalog unavailable. Try again later.';document.querySelector('#results').textContent='Unavailable';});
