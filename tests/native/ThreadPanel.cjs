// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
// Private DOM unit fixture. Feed the two-person TeamTests participants result
// to stdin and make jsdom 27 available to Node. No actual browser is used.
const {JSDOM} = require('jsdom');
const assert = require('node:assert/strict');
const fs=require('node:fs');
const view=fs.readFileSync('wild_boar_proxy/desktop_panel.html','utf-8');
const data=JSON.parse(fs.readFileSync(0,'utf-8'));
assert.equal(data.participants.length, 2);
assert.equal(data.roles.length, 10);
let tests=0;
function run(writes,group,theme) {
 const dom = new JSDOM(view,{runScripts:'outside-only'});
 const w=dom.window,d=w.document;
 const sent=[];
 const parent={postMessage:(frame,origin)=>sent.push({frame,origin})};
 Object.defineProperty(w,'parent',{value:parent});
 const send = (packet,sender=parent,origin='https://host.invalid')=>w.dispatchEvent(
    new w.MessageEvent('message',{source:sender,origin,data:{jsonrpc:'2.0',...packet}}));
 const id=k=>d.getElementById(k);
 const enable={id:1,result:{hostCapabilities:{experimental:writes?{'openai/message':{}}:{},message:{text:{}}},hostContext:{theme}}};
 const roster=structuredClone(data);
 if (group > 1) roster.participants[1].role = 'Свободная';
 if (group===1) roster.participants.pop();
 if (group>=3) {
   roster.participants.push({name:'<script>fake</script>',aliases:['@foo'],role:'Сканер',model:'glm-5.3'});
   if (group===4) roster.participants.push({name:'Кими',aliases:['Ким'],role:'Глубокий анализ',model:'kimi'});
 }
 w.eval(d.querySelector('script').textContent);
 assert.equal(sent.shift().frame.method,'ui/initialize');
 send(enable,{});
 assert.equal(sent.length,0);
 send(enable);
 assert.equal(sent.shift().frame.method,'ui/notifications/initialized');
 const frame={method:'ui/notifications/tool-result',params:{structuredContent:roster,content:[],isError:false}};
 send(frame,parent,'https://foreign.invalid');
 assert.ok(id('controls').hidden);
 send(frame);
 assert.equal(id('controls').hidden,false);
 assert.equal(id('modes').hidden,group===1);
 assert.equal(d.querySelectorAll('.person').length,group);
 assert.equal(d.querySelectorAll('script').length,1);
 assert.equal(d.documentElement.dataset.theme,theme);
 function insert(){
    const draft=id('draft').textContent;
    id('insert').click();
    id('insert').click();
    if(!writes){assert.equal(sent.length,0);assert.ok(id('status').textContent.includes('Скопируй'));return;}
    assert.equal(sent.length,1);
    const {frame:f,origin}=sent.shift();
    assert.equal(origin,'https://host.invalid');
    assert.equal(f.method,'ui/message');
    assert.equal(f.params.role,'user');
    assert.equal(f.params.content[0].text,draft);
    assert.equal(f.params._meta['openai/message'].send,false);
    assert.equal(f.params._meta['openai/message'].target,'active');
    send({id:f.id,result:{}});
    assert.ok(id('status').textContent.includes('Черновик'));
 }
 for(let index=0;index<group;index++){
    id('direct').click();
    d.querySelectorAll('.person')[index].click();
    assert.ok(id('draft').textContent.includes(roster.participants[index].name));
    for(const entry of roster.roles) {
      if (!index && entry.value === 'free') {
        assert.equal(id('role').querySelector('option[value=free]'), null);
        continue;
      }
      id('role').value=entry.value;
      id('role').dispatchEvent(new w.Event('change'));
      assert.ok(id('draft').textContent.includes(entry.title));
      insert();tests++;
    }
    if(index) {
      id('delegate').click();
      assert.equal(d.querySelectorAll('.person').length,group-1);
      assert.ok(id('draft').textContent.startsWith('Codex,'));
      assert.ok(id('draft').textContent.includes(roster.participants[index].name));
      assert.ok(id('draft').textContent.includes('free'));
      insert();tests++;
      id('chain').click();
      for(const entry of ['build','handoff','audit']){
        id('scenario').value=entry;id('scenario').dispatchEvent(new w.Event('change'));
        assert.ok(id('draft').textContent.includes(roster.participants[index].name));
        assert.equal(/\((developer|reasoner|researcher)\)/.test(id('draft').textContent), index !== 1);
        insert();tests++;
      }
    }
 }
 assert.equal(sent.length,0);
 send({method:'ui/notifications/tool-result',params:{isError:true}});
 assert.equal(id('controls').hidden,true);
 w.close();
}
for(const group of [1,2,3,4]) for(const writes of [true,false]) for(const theme of ['dark','light'])run(writes,group,theme);
console.log('PASS', tests,'scenarios, isolated DOM events, only active drafts, 0 transmissions');
