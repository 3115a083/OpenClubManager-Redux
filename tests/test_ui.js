'use strict';
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const {test} = require('node:test');
const source = name => fs.readFileSync(require('node:path').join(__dirname, '..', 'static', name),'utf8');

function node() {
  const handlers = {};
  const attrs = new Map();
  const classes = new Set();
  return {
    handlers, attrs, classes, inert: false, hidden: true, focused: false,
    setAttribute: (key, value) => attrs.set(key, value),
    getAttribute: key => attrs.get(key),
    addEventListener: (key, fn) => {handlers[key]=fn;},
    classList: {toggle: (key, on) => on ? classes.add(key):classes.delete(key)},
    focus() {this.focused=true;},
    querySelectorAll: () => [],
  };
}

test('drawer opens, dismisses on backdrop and Escape, and releases inert state at desktop width', () => {
  const elements=Object.fromEntries(['menu-button','menu-close','sidebar','menu-backdrop','main-shell'].map(id=>[id,node()]));
  const body=node(), doc=node(), mobile=node();
  mobile.matches=true;
  const document={...doc,body,getElementById:id=>elements[id]||null,querySelector:()=>null};
  const navigator={};
  vm.runInNewContext(source('app.js'),{document,navigator,window:{matchMedia:()=>mobile,isSecureContext:false}});
  const menu=elements['menu-button'], side=elements.sidebar, main=elements['main-shell'], backdrop=elements['menu-backdrop'];
  assert.equal(side.inert,true);
  menu.handlers.click();
  assert.equal(menu.attrs.get('aria-expanded'),'true');
  assert.equal(side.inert,false);
  assert.equal(main.inert,true);
  assert.equal(backdrop.hidden,false);
  backdrop.handlers.click();
  assert.equal(menu.attrs.get('aria-expanded'),'false');
  assert.equal(main.inert,false);
  assert.equal(menu.focused,true);
  menu.handlers.click();
  doc.handlers.keydown({key:'Escape'});
  assert.equal(backdrop.hidden,true);
  menu.handlers.click();
  mobile.matches=false; mobile.handlers.change();
  assert.equal(side.inert,false);
  assert.equal(main.inert,false);
  assert.equal(body.classes.has('menu-open'),false);
});

test('service worker forwards navigation without a cache, gives a generic offline response, and ignores writes', async () => {
  const listeners={};
  let offline=false, options;
  const self={location:{origin:'https://demo.invalid'},addEventListener:(key,fn)=>listeners[key]=fn};
  vm.runInNewContext(source('sw.js'),{
    self, URL, Response,
    fetch: async (request,opts)=>{options=opts;if(offline) throw Error('offline');return new Response('Live');}
  });
  const request={url:'https://demo.invalid/mitglieder/',mode:'navigate',method:'GET'};
  let response;
  const event={request,respondWith:p=>response=p};
  listeners.fetch(event);
  assert.equal(await (await response).text(),'Live');
  assert.equal(options.cache,'no-store');
  offline=true;
  listeners.fetch(event);
  const fallback=await response;
  assert.equal(fallback.status,503);
  assert.equal(fallback.headers.get('Cache-Control'),'no-store');
  assert.match(await fallback.text(),/Keine Verbindung/);
  response=null;
  listeners.fetch({...event,request:{...request,method:'POST'}});
  assert.equal(response,null);
});
