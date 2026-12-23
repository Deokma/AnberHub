// Offline regression test for the actual web navigation handlers.
'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const entries=JSON.parse(fs.readFileSync('docs/catalog.json','utf8')).entries;
class Element{
 constructor(){this.dataset={};this.handlers={};this.children=[];this.value='';this.textContent='';this.hidden=false;}
 addEventListener(name,fn){this.handlers[name]=fn;}
 setAttribute(name,value){this[name]=value;}
 querySelector(){return this.small??=new Element();}
 append(...items){this.children.push(...items.flatMap(x=>x.fragment?x.children:[x]));}
 replaceChildren(){this.children=[];}
}
const sections=['','PortMaster','OldBits','OldBitsEarly','OldBitsUpcoming','Deokma'];
const tabs=sections.map(source=>{const el=new Element();el.dataset.source=source;return el;});
const elements=new Map();
const doc={querySelector:s=>{if(!elements.has(s))elements.set(s,new Element());return elements.get(s);},querySelectorAll:()=>tabs,createElement:()=>new Element(),createDocumentFragment:()=>Object.assign(new Element(),{fragment:true})};
const context=vm.createContext({document:doc,fetch:async()=>({ok:true,json:async()=>({schema:1,entries})}),setTimeout,clearTimeout,console});
vm.runInContext(fs.readFileSync('docs/app.js','utf8'),context);
setImmediate(()=>{
 const ob=entries.filter(e=>e.source==='OldBits');
 const released=ob.filter(e=>e.status==='Available'),early=ob.filter(e=>e.status==='Early access'),future=ob.filter(e=>!['Available','Early access'].includes(e.status));
 assert.ok(released.length&&early.length&&future.length);
 for(const [section,expected] of [['OldBits',released],['OldBitsEarly',early],['OldBitsUpcoming',future],['Deokma',entries.filter(e=>e.source==='Deokma')],['',entries.filter(e=>!future.includes(e))]]){
  const button=tabs.find(x=>x.dataset.source===section);
  button.handlers.click();
  const actual=vm.runInContext('found.map(e=>e.id).join(",")',context);
  assert.equal(actual,expected.map(e=>e.id).join(','));
  assert.equal(Number(button.querySelector('small').textContent),expected.length);
  assert.equal(button['aria-pressed'],'true');
 }
 tabs.find(x=>x.dataset.source==='OldBitsUpcoming').handlers.click();
 const upcoming=doc.querySelector('#cards');
 assert.equal(upcoming.children.length,Math.min(24,future.length));
 doc.querySelector('#more').handlers.click();
 assert.equal(upcoming.children.length,Math.min(48,future.length));
 doc.querySelector('#query').value=future[0].title;
 vm.runInContext('filter()',context);
 assert.ok(vm.runInContext('found.length',context)>0);
 assert.ok(vm.runInContext('found.every(e=>future(e))',context));
 console.log('OldBits web navigation, counts, pagination and search: PASS');
});

