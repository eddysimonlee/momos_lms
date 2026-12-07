'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const source = readFileSync(join(__dirname,'v1.js'),'utf8');
function helpers() {
  const ctx=vm.createContext({});
  const esc=source.split('\n').find(l=>l.trimStart().startsWith('const esc ='));
  const body=source.split('// >>> responsive-photos')[1].split('// <<< responsive-photos')[0];
  vm.runInContext(esc+'\n'+body+';globalThis.photos={photoImageHTML,photoFigureHTML,photoZoomHTML}',ctx);
  return ctx.photos;
}
const photo={src:'v1_photos/screen.webp',caption:'작업 <예시>',width:1200,height:800,
  variants:[{src:'v1_photos/small.webp',width:480},{src:'v1_photos/screen.webp',width:960}],
  zoom:{src:'v1_photos/zoom.webp',width:1200,height:800}};
test('screen photos expose sizes, intrinsic ratio and lazy loading without requesting zoom',()=>{
  const h=helpers(),before=JSON.stringify(photo),html=h.photoFigureHTML(photo,'same-key','<figcaption>원본 설명</figcaption>');
  assert.match(html,/srcset="v1_photos\/small.webp 480w, v1_photos\/screen.webp 960w"/);
  assert.match(html,/width="1200" height="800"/);assert.match(html,/loading="lazy" decoding="async"/);
  assert.match(html,/max-width:min\(100%, 1200px\)/);
  assert.match(html,/data-photo-open="same-key"/);assert.match(html,/&lt;예시&gt;/);
  assert.ok(html.indexOf('<img ')<html.indexOf('<figcaption>'));
  assert.doesNotMatch(html,/zoom.webp|data-mark|checkbox/);assert.equal(JSON.stringify(photo),before);
});
test('readable diagrams use full width and zoom loads only inside the zoom view',()=>{
  const h=helpers(),full=h.photoFigureHTML({...photo,readable:true},'guide','caption');
  assert.match(full,/v1-photo-wide/);assert.match(full,/v1-photo-document/);assert.match(full,/534px/);
  const zoom=h.photoZoomHTML(photo);assert.match(zoom,/src="v1_photos\/zoom.webp"/);assert.match(zoom,/실제 크기 보기/);
  assert.doesNotMatch(zoom,/loading="lazy"|data-pop-reopen|checkbox/);
});
test('legacy retained JPG photos still render and can be enlarged',()=>{
  const h=helpers(),p={src:'v1_photos/123456789abc.jpg',caption:'과거 사진'};
  assert.match(h.photoImageHTML(p),/123456789abc.jpg/);assert.doesNotMatch(h.photoImageHTML(p),/srcset/);
  assert.match(h.photoZoomHTML(p),/123456789abc.jpg/);
});
test('layout contains complete photos, caps small sources and supports keyboard zoom',()=>{
  const css=readFileSync(join(__dirname,'v1.html'),'utf8');
  assert.match(css,/object-fit:scale-down/);assert.match(css,/\.v1-photo-document img[^}]*max-width:100%/);
  assert.match(source,/pop\.kind === 'photo'/);assert.match(source,/origin\.focus\(\{preventScroll: true\}\)/);
  assert.match(source,/e\.key !== 'Tab' \|\| pop\?\.kind !== 'photo'/);
});
