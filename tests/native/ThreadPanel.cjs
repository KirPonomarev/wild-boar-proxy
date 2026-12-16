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
assert.equal(data.customStep, true);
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
   if (group===4) {
     // Extra words after a short name must not complete a different recipient.
     roster.participants[1].name='Ёж Дозор';
     roster.participants[2].name='Ёж Дозор и';
     roster.participants.push({name:'Ёж Дозор реализацию',aliases:['Ким'],role:'Глубокий анализ',model:'kimi'});
   }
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
 assert.equal(id('role').querySelector('option[value=custom]'), null);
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
      function chooseCustom() {
        id('role').value='custom';
        id('role').dispatchEvent(new w.Event('change'));
        assert.equal(id('oneStep').hidden,false);
        assert.equal(id('instruction').value,'');
        assert.equal(id('insert').disabled,true);
        id('insert').click();
        assert.equal(sent.length,0);
      }
      function enter(text) {
        id('instruction').value=text;
        id('instruction').dispatchEvent(new w.Event('input'));
      }
      const direction='Дай ответ "кратко".\nПроверь только расчёт.';
      const name=roster.participants[index].name;
      chooseCustom();
      enter('  ');
      assert.equal(id('draft').textContent,'');
      enter('x'.repeat(4097));
      assert.equal(id('insert').disabled,true);
      enter(direction);
      assert.equal(id('draft').textContent,'$wbp /custom @'+name+' '+JSON.stringify(direction)+' ');
      insert();tests++;
      id('delegate').click();
      assert.equal(id('instruction').value,direction);
      assert.ok(id('draft').textContent.includes('@'+name+','));
      assert.ok(id('draft').textContent.includes(JSON.stringify(direction)));
      insert();tests++;
      id('chain').click();
      assert.equal(id('instruction').value,'');
      assert.equal(id('oneStep').hidden,true);
      assert.ok(!id('draft').textContent.includes('расчёт'));
      id('direct').click();
      chooseCustom(); enter(direction);
      d.querySelectorAll('.person')[index-1].click();
      assert.equal(id('instruction').value,'');
      assert.equal(id('oneStep').hidden,true);
      assert.ok(!id('draft').textContent.includes('расчёт'));
      d.querySelectorAll('.person')[index].click();
      id('role').value='free';id('role').dispatchEvent(new w.Event('change'));
      id('delegate').click();
      assert.equal(d.querySelectorAll('.person').length,group-1);
      assert.ok(id('draft').textContent.startsWith('Codex,'));
      assert.ok(id('draft').textContent.includes('@'+roster.participants[index].name+','));
      assert.ok(id('draft').textContent.includes('free'));
      insert();tests++;
      id('chain').click();
      for(const entry of ['build','handoff','audit']){
        id('scenario').value=entry;id('scenario').dispatchEvent(new w.Event('change'));
        assert.ok(id('draft').textContent.includes('@'+roster.participants[index].name+','));
        assert.equal(/\((developer|reasoner|researcher)\)/.test(id('draft').textContent), index !== 1);
        insert();tests++;
      }
    }
 }
 assert.equal(sent.length,0);
 if(group>=2) {
    id('delegate').click();
    assert.equal(id('handoff').hidden,false);
    assert.equal(id('additional').hidden,group===2);
    if(group>2) {
      id('second').selectedIndex=1;
      id('second').dispatchEvent(new w.Event('change'));
      assert.equal(id('insert').disabled,true);
    }
    id('quote').value='    @Дип, "не поручение"\n';
    id('quote').dispatchEvent(new w.Event('input'));
    assert.equal(id('insert').disabled,true);
    id('task').value='Оцени текст';
    id('task').dispatchEvent(new w.Event('input'));
    assert.ok(id('draft').textContent.includes(JSON.stringify(id('quote').value)));
    assert.ok(id('cost').textContent.includes(group===2?'1 платный':'2 платных'));
    if(group>2) assert.ok(id('draft').textContent.includes('@'+id('second').value));
    assert.equal(d.querySelectorAll('script').length,1);
    insert();tests++;
    id('direct').click();
    assert.equal(id('quote').value,'');
    assert.equal(id('task').value,'');
    assert.equal(id('second').value,'');
    assert.ok(!id('draft').textContent.includes('не поручение'));
 }
 if(group>1) {
    id('direct').click();d.querySelectorAll('.person')[1].click();
    id('role').value='custom';id('role').dispatchEvent(new w.Event('change'));
    id('instruction').value='Исчезни';id('instruction').dispatchEvent(new w.Event('input'));
    assert.ok(id('draft').textContent.includes('Исчезни'));
    if(writes) {
      id('insert').click();
      const stale=sent.shift().frame;
      assert.equal(stale.params._meta['openai/message'].send,false);
      assert.equal(id('instruction').disabled,true);
      send(frame);send({id:stale.id,result:{}});
    } else send(frame);
    assert.equal(id('instruction').value,'');
    assert.equal(id('instruction').disabled,false);
    assert.ok(!id('draft').textContent.includes('Исчезни'));
    assert.ok(!id('status').textContent.includes('Черновик в чате'));
    const old=structuredClone(frame);
    delete old.params.structuredContent.customStep;
    send(old);d.querySelectorAll('.person')[1].click();
    assert.equal(id('role').querySelector('option[value=custom]'),null);
 }
 send({method:'ui/notifications/tool-result',params:{isError:true}});
 assert.equal(id('controls').hidden,true);
 assert.equal(id('draft').textContent,'');
 id('insert').click();assert.equal(sent.length,0);
 w.close();
}
for(const group of [1,2,3,4]) for(const writes of [true,false]) for(const theme of ['dark','light'])run(writes,group,theme);
console.log('PASS', tests,'scenarios, isolated DOM events, only active drafts, 0 transmissions');
