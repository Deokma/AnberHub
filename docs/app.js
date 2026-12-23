'use strict';
const q=document.querySelector('#query'),source=document.querySelector('#source'),kind=document.querySelector('#kind'),cards=document.querySelector('#cards'),more=document.querySelector('#more');
let entries=[],limit=36;
const el=(tag,cls,text)=>{const a=document.createElement(tag);if(cls)a.className=cls;if(text)a.textContent=text;return a;};
function render(){
 const needle=q.value.trim().toLowerCase();
 const found=entries.filter(e=>(!source.value||source.value===e.source)&&(!needle||e.title.toLowerCase().includes(needle))&&(!kind.value||(kind.value==='ready'?e.kind==='Ready to run':e.compatible==='RG40XX H / muOS')));
 document.querySelector('#results').textContent=found.length+' results';cards.replaceChildren();
 for(const entry of found.slice(0,limit)){
  const a=el('article','card');if(entry.source==='Deokma'){const key=entry.id.slice(7);if(['everlastingsummer','graveyardkeeper','harrypotter','sonicdx','tinybunny'].includes(key)){const img=el('img','port-cover');img.src='https://deokma.github.io/assets/img/port-'+key+'-cover.webp';img.alt=entry.title+' cover';img.loading='lazy';a.append(img);}}a.append(el('span','tag',entry.source),el('h3','',entry.title),el('div','meta',entry.kind+' • '+entry.status),el('div','meta',entry.compatible));
  const l=el('a','','Project information ↗');l.href=entry.info;l.target='_blank';l.rel='noopener noreferrer';a.append(l);
  if((entry.source==='PortMaster'||entry.source==='Deokma')&&entry.package&&entry.url){const b=el('a','',entry.source==='Deokma'?'Download port ZIP ↗':'Official port package ↗');b.href=entry.url;b.target='_blank';b.rel='noopener noreferrer';a.append(b);} cards.append(a);
 }more.hidden=limit>=found.length;
}
for(const input of [q,source,kind])input.addEventListener(input===q?'input':'change',()=>{limit=36;render();});more.addEventListener('click',()=>{limit+=36;render();});
fetch('./catalog.json').then(r=>{if(!r.ok)throw Error('catalog unavailable');return r.json();}).then(data=>{if(data.schema!==1||!Array.isArray(data.entries))throw Error('schema');entries=data.entries;document.querySelector('#counts').textContent=entries.length+' catalog entries • '+entries.filter(e=>e.source==='PortMaster').length+' PortMaster • '+entries.filter(e=>e.source==='OldBits').length+' OldBits • '+entries.filter(e=>e.source==='Deokma').length+' Deokma';render();}).catch(()=>{document.querySelector('#counts').textContent='Catalog unavailable. Try again later.';});
