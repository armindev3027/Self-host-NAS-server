import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {afterEach, beforeEach, test} from 'node:test';
import ts from 'typescript';

// Compile the real client with the project's TypeScript dependency. This runs
// on the supported Node 20/22 toolchains without a TS runtime/test dependency.
const source=await readFile(new URL('../src/api/client.ts',import.meta.url),'utf8');
const compiled=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
const {apiFetch,ApiError}=await import('data:text/javascript;base64,'+Buffer.from(compiled).toString('base64'));
const originalFetch=globalThis.fetch;
const originalDocument=globalThis.document;
beforeEach(()=>{globalThis.document={documentElement:{lang:'en'}};});
afterEach(()=>{globalThis.fetch=originalFetch;globalThis.document=originalDocument;});

for(const lang of ['fa','en']){
  for(const method of ['GET','POST','PUT','DELETE']){
    test(`${lang}: ${method} network loss gives actionable guidance without retry`,async()=>{
      document.documentElement.lang=lang;
      let calls=0;
      globalThis.fetch=async()=>{calls++;throw new TypeError('synthetic connection loss');};
      await assert.rejects(apiFetch('/api/test',{method}),error=>{
        assert(error instanceof ApiError);
        assert.equal(error.status,0);
        assert.equal(error.code,method==='GET'?'connection_unavailable':'request_outcome_unknown');
        assert.match(error.message,method==='GET'?(lang==='fa'?/اتصال شبکه/:/network connection/):(lang==='fa'?/ممکن است درخواست انجام شده باشد/:/may have taken effect/));
        if(method!=='GET')assert.match(error.message,lang==='fa'?/پیش از تکرار/:/before trying again/);
        return true;
      });
      assert.equal(calls,1);
    });
  }
}

test('successful request preserves payload, CSRF headers and same-origin credentials',async()=>{
  globalThis.fetch=async(path,options)=>{
    assert.equal(path,'/api/test');
    assert.equal(options.headers.get('X-Requested-With'),'SelfHostNAS');
    assert.equal(options.headers.get('Content-Type'),'application/json');
    assert.equal(options.credentials,'same-origin');
    assert.equal(options.body,'{"confirmed":true}');
    return Response.json({operation_id:'synthetic-id'});
  };
  assert.deepEqual(await apiFetch('/api/test',{method:'POST',body:'{"confirmed":true}'}),{operation_id:'synthetic-id'});
});

test('an unreadable success response does not falsely report mutation failure or retry',async()=>{
  let calls=0;
  globalThis.fetch=async()=>{calls++;return new Response('truncated JSON',{status:200});};
  await assert.rejects(apiFetch('/api/test',{method:'POST'}),error=>error.code==='request_outcome_unknown');
  assert.equal(calls,1);
});

test('an unreadable GET response asks for refresh',async()=>{
  globalThis.fetch=async()=>new Response('truncated JSON',{status:200});
  await assert.rejects(apiFetch('/api/test'),error=>error.code==='invalid_response'&&error.message.includes('Refresh'));
});

test('intentional cancellation preserves the AbortError',async()=>{
  const controller=new AbortController();
  const cancellation=new DOMException('Cancelled','AbortError');
  globalThis.fetch=async()=>{controller.abort();throw cancellation;};
  await assert.rejects(apiFetch('/api/test',{method:'POST',signal:controller.signal}),error=>error===cancellation);
});

test('cancelling a response body read preserves the AbortError',async()=>{
  const cancellation=new DOMException('Cancelled','AbortError');
  globalThis.fetch=async()=>({ok:true,json:async()=>{throw cancellation;}});
  await assert.rejects(apiFetch('/api/test',{method:'POST'}),error=>error===cancellation);
});

test('Persian administrative outage explains unconfirmed outcome and history',async()=>{
  document.documentElement.lang='fa';
  globalThis.fetch=async()=>Response.json({code:'administrative_service_unavailable',detail:'Administrative service is unavailable; no action was confirmed.'},{status:503});
  await assert.rejects(apiFetch('/api/test',{method:'POST'}),error=>{
    assert.equal(error.status,503);
    assert.equal(error.code,'administrative_service_unavailable');
    assert.match(error.message,/نتیجه عملیات تأیید نشده/);
    assert.match(error.message,/گزارش عملیات/);
    return true;
  });
});

test('structured validation errors retain field details',async()=>{
  globalThis.fetch=async()=>Response.json({detail:[{loc:['body','name'],msg:'Field required'}]},{status:422});
  await assert.rejects(apiFetch('/api/test',{method:'POST'}),error=>error.status===422&&error.message==='name: Field required');
});
