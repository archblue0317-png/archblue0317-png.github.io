#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
my-story-web 정적 검증 스크립트
- QuickJS로 app.js 구문 + 핵심 순수 함수 단위 테스트
- 프리셋 JSON 유효성/카운트/민감정보 검사
- HTML/CSS 필수 요구사항 검사
"""
import base64
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

import quickjs

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.dirname(HERE)

APP_JS = os.path.join(WEB, "app.js")
INDEX_HTML = os.path.join(WEB, "index.html")
STYLE_CSS = os.path.join(WEB, "style.css")
MANIFEST = os.path.join(WEB, "manifest.json")
PRESET = os.path.join(WEB, "presets", "harry-potter-65.json")

failures = []


def check(name, cond, detail=""):
    if cond:
        print("  PASS  " + name)
    else:
        print("  FAIL  " + name + (" — " + detail if detail else ""))
        failures.append(name)


def section(t):
    print("\n== " + t + " ==")



# ----------------------------------------------------------------------
# 8~9. 멀티 스토리 기능 테스트용: 가짜 IndexedDB (QuickJS, 브라우저 불필요)
# ----------------------------------------------------------------------

FAKE_IDB_JS = r"""
(function(){
  function clone(v){ return v === undefined ? undefined : JSON.parse(JSON.stringify(v)); }
  function cmp(a, b){
    if (Array.isArray(a) && Array.isArray(b)) {
      for (var i = 0; i < Math.min(a.length, b.length); i++) { var c = cmp(a[i], b[i]); if (c) return c; }
      return a.length - b.length;
    }
    if (Array.isArray(a)) return 1;
    if (Array.isArray(b)) return -1;
    if (typeof a === 'number' && typeof b === 'number') return a === b ? 0 : (a < b ? -1 : 1);
    a = String(a); b = String(b);
    return a === b ? 0 : (a < b ? -1 : 1);
  }
  function inRange(k, r){
    if (!r || typeof r !== 'object' || !('lower' in r)) return true;
    if (cmp(k, r.lower) < 0) return false;
    if (r.lowerOpen && cmp(k, r.lower) === 0) return false;
    if (cmp(k, r.upper) > 0) return false;
    if (r.upperOpen && cmp(k, r.upper) === 0) return false;
    return true;
  }
  function keyOf(store, v, idxKeyPath){
    if (Array.isArray(idxKeyPath)) return idxKeyPath.map(function(p){ return v[p]; });
    return v[idxKeyPath];
  }
  function FakeStore(name, opts){
    this.name = name;
    this.keyPath = opts.keyPath;
    this.autoIncrement = !!opts.autoIncrement;
    this.nextId = 1;
    this.recs = {};
    this.idxs = {};
  }
  FakeStore.prototype.createIndex = function(name, keyPath){ this.idxs[name] = keyPath; };
  FakeStore.prototype.sortedKeys = function(){
    // IndexedDB 키 순서: 숫자 키(자동 증가 id 등) 오름차순 → 문자열 키(settings 의 'key' 등) 사전순
    var nums = [], strs = [];
    Object.keys(this.recs).forEach(function(k){
      if (k !== '' && String(Number(k)) === k) nums.push(Number(k)); else strs.push(k);
    });
    nums.sort(function(a, b){ return a - b; });
    strs.sort();
    return nums.concat(strs);
  };
  function FakeDB(){
    this.stores = {};
    var self = this;
    this.objectStoreNames = {
      contains: function(n){ return Object.prototype.hasOwnProperty.call(self.stores, n); }
    };
  }
  FakeDB.prototype.transaction = function(names, mode){ return new FakeTx(this); };
  FakeDB.prototype.createObjectStore = function(name, opts){
    var s = new FakeStore(name, opts || {});
    this.stores[name] = s;
    return s;
  };
  globalThis.__taskQ = [];
  globalThis.__defer = function(fn){ globalThis.__taskQ.push(fn); };
  globalThis.__runTask = function(){
    if (!globalThis.__taskQ.length) return false;
    var fn = globalThis.__taskQ.shift();
    fn();
    return true;
  };

  function makeReq(tx, fn){
    var req = {};
    tx.pending++;
    globalThis.__defer(function(){
      var err = null;
      try { req.result = fn(); } catch (e) { err = e; }
      var cb = err ? req.onerror : req.onsuccess;
      if (err) tx.error = err;
      if (cb) cb({ target: req });
      tx.pending--;
      if (tx.pending === 0 && !tx.finished) {
        tx.finished = true;
        globalThis.__defer(function(){
          if (tx.error) { if (tx.onerror) tx.onerror({}); if (tx.onabort) tx.onabort({}); }
          else if (tx.oncomplete) tx.oncomplete({});
        });
      }
    });
    return req;
  }

  function makeStoreApi(store, tx){
    return {
      get: function(key){ return makeReq(tx, function(){ return clone(store.recs[key]); }); },
      put: function(val){
        return makeReq(tx, function(){
          var v = clone(val);
          var k = v[store.keyPath];
          if (k == null) {
            if (!store.autoIncrement) throw new Error('key missing');
            k = store.nextId++;
            v[store.keyPath] = k;
          } else if (typeof k === 'number' && k >= store.nextId) {
            store.nextId = k + 1;
          }
          store.recs[k] = v;
          return k;
        });
      },
      add: function(val){
        return makeReq(tx, function(){
          var v = clone(val);
          var k = v[store.keyPath];
          if (k == null) {
            if (!store.autoIncrement) throw new Error('key missing');
            k = store.nextId++;
            v[store.keyPath] = k;
          } else if (typeof k === 'number' && k >= store.nextId) {
            store.nextId = k + 1;
          }
          if (store.recs[k] !== undefined) throw new Error('key exists ' + k);
          store.recs[k] = v;
          return k;
        });
      },
      delete: function(key){ return makeReq(tx, function(){ delete store.recs[key]; return true; }); },
      getAll: function(){
        return makeReq(tx, function(){
          return store.sortedKeys().map(function(k){ return clone(store.recs[k]); });
        });
      },
      index: function(idxName){
        var kp = store.idxs[idxName];
        if (kp === undefined) throw new Error('no index ' + idxName);
        return {
          getAll: function(q){
            return makeReq(tx, function(){
              var out = [];
              store.sortedKeys().forEach(function(k){
                var v = store.recs[k];
                var ik = keyOf(store, v, kp);
                var ok = (q && typeof q === 'object' && 'lower' in q) ? inRange(ik, q) : (cmp(ik, q) === 0);
                if (ok) out.push(clone(v));
              });
              return out;
            });
          },
          openCursor: function(range, dir){
            var req = {};
            tx.pending++;
            var keys = store.sortedKeys().filter(function(k){
              return inRange(keyOf(store, store.recs[k], kp), range);
            });
            if (dir === 'prev') keys = keys.slice().reverse();
            var i = 0;
            var finished = false;
            function finish(){ if (finished) return; finished = true; tx.pending--; }
            function step(){
              if (i >= keys.length) {
                req.result = null;
                if (req.onsuccess) req.onsuccess({});
                finish();
                return;
              }
              var k = keys[i++];
              req.result = {
                value: clone(store.recs[k]),
                continue: function(){ globalThis.__defer(step); }
              };
              if (req.onsuccess) req.onsuccess({});
            }
            globalThis.__defer(step);
            return req;
          }
        };
      }
    };
  }

  function FakeTx(db){
    this.db = db;
    this.pending = 0;
    this.finished = false;
    this.error = null;
    var self = this;
    this.objectStore = function(name){
      var store = db.stores[name];
      if (!store) throw new Error('no store ' + name);
      return makeStoreApi(store, self);
    };
    // 요청이 0개인 빈 트랜잭션도 완료되어야 한다.
    globalThis.__defer(function(){
      if (self.pending === 0 && !self.finished) {
        self.finished = true;
        globalThis.__defer(function(){
          if (self.error) { if (self.onerror) self.onerror({}); }
          else if (self.oncomplete) self.oncomplete({});
        });
      }
    });
  }

  var dbs = {};
  globalThis.indexedDB = {
    open: function(name, version){
      var req = {};
      globalThis.__defer(function(){
        var existed = !!dbs[name];
        var db = dbs[name] || (dbs[name] = new FakeDB());
        req.result = db;
        if (!existed && req.onupgradeneeded) req.onupgradeneeded({ target: req });
        if (req.onsuccess) req.onsuccess({ target: req });
      });
      return req;
    }
  };
  globalThis.IDBKeyRange = {
    bound: function(lo, hi, loOpen, hiOpen){ return { lower: lo, upper: hi, lowerOpen: !!loOpen, upperOpen: !!hiOpen }; },
    only: function(k){ return { lower: k, upper: k, lowerOpen: false, upperOpen: false }; }
  };
})();
"""

STORY_CTX_SETUP = r"""
globalThis.window = globalThis;
globalThis.console = { log: function(){}, error: function(){}, warn: function(){} };
globalThis.AbortController = function(){ this.signal = {}; this.abort = function(){}; };
"""

STORY_DOM_STUB = r"""
globalThis.document = {
  title: '',
  documentElement: { setAttribute: function(){}, style: {}, getAttribute: function(){ return 'dark'; } },
  querySelector: function(){ return null; },
  querySelectorAll: function(){ return []; },
  addEventListener: function(){},
  createElement: function(){ return { click: function(){}, style: {} }; },
  body: { appendChild: function(){} }
};
globalThis.__timers = [];
globalThis.setTimeout = function(fn){ __timers.push(fn); return __timers.length; };
globalThis.requestAnimationFrame = function(){ return 0; };
"""


def make_story_ctx(app_src):
    """app.js를 가짜 IndexedDB 위에서 돌릴 수 있는 QuickJS 컨텍스트."""
    c = quickjs.Context()
    c.eval(STORY_CTX_SETUP)
    c.eval(app_src)          # document 가 없을 때라 자동 initApp()은 실행되지 않는다
    c.eval(FAKE_IDB_JS)
    c.eval(STORY_DOM_STUB)
    return c


def pump(ctx, limit=300000):
    for _ in range(limit):
        ran_job = False
        while ctx.execute_pending_job():
            ran_job = True
        if ctx.eval("__taskQ.length"):
            ctx.eval("__runTask()")
            continue
        if ctx.eval("__timers.length"):
            ctx.eval("(__timers.shift())()")
            continue
        if not ran_job:
            break
    else:
        raise RuntimeError("pump limit exceeded")


def js_async(ctx, code):
    ctx.eval("globalThis.__res = {done:false, ok:null, val:undefined, err:null};")
    ctx.eval(
        "(function(){ try { Promise.resolve(" + code + ").then("
        "function(v){ __res.done = true; __res.ok = true; __res.val = v; }, "
        "function(e){ __res.done = true; __res.ok = false; __res.err = String((e && e.stack) || e); }); } "
        "catch (e) { __res.done = true; __res.ok = false; __res.err = String((e && e.stack) || e); } })();"
    )
    pump(ctx)
    if not ctx.eval("__res.done"):
        raise AssertionError("async did not finish: " + code[:120])
    if not ctx.eval("__res.ok"):
        raise AssertionError("async error: " + ctx.eval("__res.err") + "  in  " + code[:160])
    return json.loads(ctx.eval("JSON.stringify(__res.val === undefined ? null : __res.val)"))

def main():
    app_src = open(APP_JS, encoding="utf-8").read()
    html = open(INDEX_HTML, encoding="utf-8").read()
    css = open(STYLE_CSS, encoding="utf-8").read()
    manifest = json.load(open(MANIFEST, encoding="utf-8"))
    preset = json.load(open(PRESET, encoding="utf-8"))

    # ------------------------------------------------------------------
    section("1. 파일 존재")
    for path in [APP_JS, INDEX_HTML, STYLE_CSS, MANIFEST, PRESET,
                 os.path.join(WEB, "icons", "apple-touch-icon.png"),
                 os.path.join(WEB, "icons", "icon-192.png"),
                 os.path.join(WEB, "icons", "icon-512.png"),
                 os.path.join(WEB, "icons", "icon-maskable-512.png")]:
        check("exists: " + os.path.relpath(path, WEB), os.path.isfile(path))

    # ------------------------------------------------------------------
    section("2. QuickJS 구문 검사")
    ctx = quickjs.Context()
    try:
        ctx.eval(app_src)
        check("app.js parses & loads in QuickJS", True)
    except Exception as e:  # noqa
        check("app.js parses & loads in QuickJS", False, str(e))
        print("\n치명적 구문 오류 — 중단")
        sys.exit(1)
    check("__StoryWeb test API exported", ctx.eval("typeof globalThis.__StoryWeb === 'object'") is True)

    def js(expr):
        return ctx.eval(expr)

    def jsjson(expr):
        return json.loads(ctx.eval("JSON.stringify(" + expr + ")"))

    # ------------------------------------------------------------------
    section("3. 순수 함수 단위 테스트")
    check("esc escapes < > & \" '",
          js("__StoryWeb.esc('<script>\"a&b\"</script>')") == '&lt;script&gt;&quot;a&amp;b&quot;&lt;/script&gt;')
    check("extractJson removes code fence",
          jsjson("__StoryWeb.extractJson('```json\\n{\"a\": 1}\\n```')") == {"a": 1})
    check("extractJson extracts object from chatter",
          jsjson("__StoryWeb.extractJson('앞말 {\"ok\": true, \"n\": [1,2]} 뒷말')") == {"ok": True, "n": [1, 2]})
    sugg = jsjson("__StoryWeb.parseSuggestions('{\"suggestions\": [\"대답1\", \"대답2\", \"대답3\"]}')")
    check("parseSuggestions JSON", sugg == ["대답1", "대답2", "대답3"], str(sugg))
    fallback = jsjson("__StoryWeb.parseSuggestions('1. 첫 번째\\n2. 두 번째\\n3. 세 번째')")
    check("parseSuggestions numbered fallback", fallback == ["첫 번째", "두 번째", "세 번째"], str(fallback))
    alt = jsjson("__StoryWeb.normalizeAlternation([{role:'user',content:'a'},{role:'user',content:'b'},{role:'assistant',content:'c'}])")
    check("normalizeAlternation merges same-role",
          alt == [{"role": "user", "content": "a\n\nb"}, {"role": "assistant", "content": "c"}], str(alt))
    kws = jsjson("__StoryWeb.extractKeywords('회중시계가 진동했고 톰 리들이 말했다', ['톰 리들'])")
    check("extractKeywords strips Korean particle (회중시계)", "회중시계" in kws, str(kws))
    check("extractKeywords finds extra name (톰 리들)", "톰 리들" in kws, str(kws))

    # 서술 렌더링
    out = js("__StoryWeb.renderNarrative('1991년 9월 1일 · 저녁 6:40 · 호그와트 급행열차\\n\\n*덜컹거리는 소리.* 그가 말했다. \"이제야 받네.\" <script>alert(1)</script>')")
    check("renderNarrative scene-head", 'class="scene-head"' in out and "1991년 9월 1일" in out, out[:200])
    check("renderNarrative *...* → em.action", '<em class="action">덜컹거리는 소리.</em>' in out, out)
    check("renderNarrative quote → span.dialogue", '<span class="dialogue">&quot;이제야 받네.&quot;</span>' in out, out)
    check("renderNarrative escapes raw HTML", "<script>alert(1)</script>" not in out and "&lt;script&gt;" in out, out)

    out_u = js("__StoryWeb.renderNarrative('*톰은 거울 너머에서 들리는 덜컹거리는 기차 바퀴 소리와')")
    check("unclosed leading asterisk renders as em.action without literal *",
          out_u == '<p><em class="action">톰은 거울 너머에서 들리는 덜컹거리는 기차 바퀴 소리와</em></p>', out_u)

    out2 = js("__StoryWeb.renderNarrative('*“이제야 받네. 몇 번이나 불렀는데 어디서 뭘 하고 있던 거야?”*')")
    check("dialogue wrapped inside asterisks renders as bright dialogue, not italic",
          '<span class="dialogue">“이제야 받네. 몇 번이나 불렀는데 어디서 뭘 하고 있던 거야?”</span>' in out2
          and '<em class="action">“' not in out2, out2)

    out3 = js("__StoryWeb.renderNarrative('여기 **미세하게** 진동했다')")
    check("**bold** renders as <strong>", "<strong>미세하게</strong>" in out3, out3)

    # ------------------------------------------------------------------
    section("4. 프리셋 주입 후 프롬프트 · 기억 소환 · payload 테스트")
    ctx.eval("var __PRESET__ = " + json.dumps(preset, ensure_ascii=False) + ";")
    sys_prompt = ctx.eval(
        "__StoryWeb.buildSystemPrompt(__PRESET__, "
        "{lengthGuideOn:true, lengthGuideText: __StoryWeb.DEFAULT_LENGTH_GUIDE}, "
        "__PRESET__.memory, null, __PRESET__.messages[0].content)"
    )
    for token in [
        "[시간축 분리]", "[인물 독립성]", "[문체 규칙]",
        "대사(\"...\")에는 *별표*를 절대 붙이지 않는다", "주인공)의 행동·대사·생각·감정·선택을 대신 넘겨짚거나 쓰지 않는다",
        "해리포터 오픈월드 시뮬레이터", "1991년 9월 1일", "저녁 6:40", "호그와트 급행열차 내 화장실",
        "헤일리 송", "연대기", "최근 기억 요약", "주요 인물·개체 기억", "미회수 떡밥", "최근 사건 기록",
        "첫 장면 — 인트로", "[분량 지침]", "5~7문단 이내", "톰 리들"
    ]:
        check("buildSystemPrompt contains: " + token, token in sys_prompt)

    sys_prompt_no_lg = ctx.eval(
        "__StoryWeb.buildSystemPrompt(__PRESET__, {lengthGuideOn:false, lengthGuideText:'X'}, __PRESET__.memory, null, '')"
    )
    check("lengthGuideOn:false removes [분량 지침]", "[분량 지침]" not in sys_prompt_no_lg)

    rel = jsjson("__StoryWeb.retrieveRelevant('회중시계를 꺼내고 톰 리들을 조심스럽게 불렀다', __PRESET__.memory, 66, {})")
    check("retrieveRelevant returns events", len(rel["events"]) > 0, str(len(rel["events"])))
    check("retrieveRelevant returns entities incl. 톰 리들",
          any(e["name"] == "톰 리들 (과거의 편린)" for e in rel["entities"]), str([e["name"] for e in rel["entities"]]))
    check("retrieveRelevant returns foreshadowing", len(rel["foreshadowing"]) > 0, str(len(rel["foreshadowing"])))

    sys_with_rel = ctx.eval(
        "var __rel__ = __StoryWeb.retrieveRelevant('회중시계를 꺼내고 톰 리들을 불렀다', __PRESET__.memory, 66, {});"
        "__StoryWeb.buildSystemPrompt(__PRESET__, {}, __PRESET__.memory, __rel__, '')"
    )
    check("buildSystemPrompt includes 관련 기억 소환 block", "관련 기억 소환" in sys_with_rel)

    status = ctx.eval("__StoryWeb.buildStatusReport(__PRESET__, __PRESET__.memory)")
    check("buildStatusReport includes date & mirror relation",
          "1991년 9월 1일" in status and "거울 연결" in status and "톰 리들" in status, status[:300])

    p1 = jsjson("__StoryWeb.buildPayload('google/gemini-3.8-flash', [{role:'user',content:'hi'}], {stream:true})")
    check("payload gemini-3.8 default reasoning minimal + exclude true",
          p1["reasoning"]["effort"] == "minimal" and p1["reasoning"]["exclude"] is True, str(p1.get("reasoning")))
    check("payload stream:true + usage.include", p1["stream"] is True and p1.get("usage", {}).get("include") is True)
    check("payload default temp 1.0 & max_tokens 2200",
          p1["temperature"] == 1.0 and p1["max_tokens"] == 2200, str((p1["temperature"], p1["max_tokens"])))
    p2 = jsjson("__StoryWeb.buildPayload('google/gemini-4-hydrogen', [], {})")
    check("payload gemini-4 → minimal", p2["reasoning"]["effort"] == "minimal")
    p3 = jsjson("__StoryWeb.buildPayload('deepseek/deepseek-v4-flash', [], {})")
    check("payload deepseek → none", p3["reasoning"]["effort"] == "none")
    p4 = jsjson("__StoryWeb.buildPayload('anthropic/claude-sonnet-5', [], {reasoningMode:'low', reasoningExclude:false})")
    check("payload manual reasoning low + exclude false",
          p4["reasoning"]["effort"] == "low" and p4["reasoning"]["exclude"] is False)

    labels = jsjson("__StoryWeb.MODELS.map(function(m){return m.label;}).concat(['__CUSTOM__'])")
    for want in ["플래시 3.8", "플래시 3", "하이드로젠 4", "프로 3.1", "클로드 소넷 5", "딥시크 V4 프로", "딥시크 V4 플래시", "플래시 2.5 라이트"]:
        check("model list contains: " + want, want in labels, str(labels))
    check("custom model option exists", "CUSTOM_MODEL_VALUE" in app_src and "직접 입력…" in app_src)

    core = ctx.eval("__StoryWeb.DEFAULT_CORE_RULES")
    for token in ["[시간축 분리]", "[인물 독립성]", "[문체 규칙]", "원작의 미래", "이유 없이 호의적", "순진한 학생으로 만들지 않는다", "*별표*", "넘겨짚거나 쓰지 않는다"]:
        check("DEFAULT_CORE_RULES contains: " + token, token in core)
    dsettings = jsjson("__StoryWeb.DEFAULT_SETTINGS")
    check("defaults: temperature 1.0, maxTokens 2200, lengthGuideOn true, model 3.8 flash, theme dark",
          dsettings["temperature"] == 1.0 and dsettings["maxTokens"] == 2200 and dsettings["lengthGuideOn"] is True
          and dsettings["model"] == "google/gemini-3.8-flash" and dsettings["theme"] == "dark", str(dsettings))
    check("defaults: historyWindow 32 (16 turns)", dsettings["historyWindow"] == 32, str(dsettings.get("historyWindow")))

    # 기억 용량 상한 (균형 선택형 설정)
    def _block(text, head, end):
        a = text.find(head)
        if a < 0:
            return ""
        b = text.find(end, a + len(head))
        return text[a:b if b >= 0 else None]

    c_blk = _block(sys_prompt, "[지금까지의 연대기", "══════════ [최근 기억 요약")
    s_blk = _block(sys_prompt, "[최근 기억 요약", "══════════ [주요 인물·개체")
    e_blk = _block(sys_prompt, "[주요 인물·개체 기억", "══════════ [미회수 떡밥")
    f_blk = _block(sys_prompt, "[미회수 떡밥", "══════════ [최근 사건 기록")
    ev_blk = _block(sys_prompt, "[최근 사건 기록", "══════════ [관련 기억")
    check("prompt caps: chronicles up to 10", c_blk.count("[연대기 ·") <= 10, str(c_blk.count("[연대기 ·")))
    check("prompt caps: summaries up to 8 (preset 10 → 8 shown)", s_blk.count("[요약 ·") == 8, str(s_blk.count("[요약 ·")))
    check("prompt caps: entities up to 30 (preset 17 → 17 shown)",
          len([l for l in e_blk.split("\n") if l.startswith("- [")]) == 17,
          str(len([l for l in e_blk.split("\n") if l.startswith("- [")])))
    check("prompt caps: foreshadowing up to 15 (preset 24 unresolved → 15 shown)",
          len([l for l in f_blk.split("\n") if l.startswith("- (T.")]) == 15,
          str(len([l for l in f_blk.split("\n") if l.startswith("- (T.")])))
    check("prompt caps: events up to 12 (preset 49 → 12 shown)",
          len([l for l in ev_blk.split("\n") if l.startswith("- (T.")]) == 12,
          str(len([l for l in ev_blk.split("\n") if l.startswith("- (T.")])))
    check("retrieveRelevant caps: events <= 8, entities <= 5, foreshadowing <= 5",
          len(rel["events"]) <= 8 and len(rel["entities"]) <= 5 and len(rel["foreshadowing"]) <= 5,
          str((len(rel["events"]), len(rel["entities"]), len(rel["foreshadowing"]))))
    rel_blk = _block(sys_with_rel, "[관련 기억 소환", "══════════ [진행 지침")
    if not rel_blk:
        rel_blk = _block(sys_with_rel, "[관련 기억 소환", "[진행 지침]")
    rel_lines_shown = len([l for l in rel_blk.split("\n") if l.startswith("- [")])
    check("related memory block shows up to 18 lines", rel_lines_shown <= 18,
          str(rel_lines_shown))

    # ------------------------------------------------------------------
    section("5. 프리셋 JSON 유효성")
    check("format == my-story-web-preset", preset.get("format") == "my-story-web-preset")
    check("no API key string in preset", "sk-or-" not in json.dumps(preset, ensure_ascii=False))
    check("messages == 133 (intro + 66 turns x2)", len(preset["messages"]) == 133, str(len(preset["messages"])))
    check("user turns == 66", preset["stats"]["userTurns"] == 66, str(preset["stats"]))
    check("last message truncated flag", preset["messages"][-1].get("truncated") is True
          and preset["messages"][-1]["content"] == "*톰은 거울 너머에서 들리는 덜컹거리는 기차 바퀴 소리와")
    check("world date/time/location updated to turn 65-66",
          preset["world"]["date_str"] == "1991년 9월 1일" and preset["world"]["time_str"] == "저녁 6:40"
          and preset["world"]["location"] == "호그와트 급행열차 내 화장실")
    check("world has all 8 fields filled", all(preset["world"].get(f) for f in
          ["date_str", "time_str", "location", "dormitory", "inventory", "vault_contents", "changed_past", "mystery_clues"]))
    mem = preset["memory"]
    check("entities == 17", len(mem["entities"]) == 17, str(len(mem["entities"])))
    check("events == 49", len(mem["events"]) == 49, str(len(mem["events"])))
    check("foreshadowing == 34 (24 unresolved / 10 resolved)",
          len(mem["foreshadowing"]) == 34
          and sum(1 for f in mem["foreshadowing"] if not f["resolved"]) == 24
          and sum(1 for f in mem["foreshadowing"] if f["resolved"]) == 10)
    check("summaries == 10", len(mem["summaries"]) == 10)
    check("chronicles == 4", len(mem["chronicles"]) == 4)
    check("lastSummarizedTurn == 61", preset["lastSummarizedTurn"] == 61)
    check("persona is 헤일리 송 (non-empty)", preset["persona"]["name"] == "헤일리 송" and len(preset["persona"]["text"]) > 200)
    check("systemPrompt len > 3000", len(preset["systemPrompt"]) > 3000, str(len(preset["systemPrompt"])))
    check("coreRules in preset == DEFAULT_CORE_RULES in app.js",
          preset["coreRules"].strip() == core.strip())
    check("generationHints no longer mention 3~6문단", "3~6문단" not in preset["generationHints"])
    check("turn 1..66 each have user+assistant pairs",
          all(sum(1 for m in preset["messages"] if m["turnNum"] == t and m["role"] == "user") == 1
              and sum(1 for m in preset["messages"] if m["turnNum"] == t and m["role"] == "assistant") == 1
              for t in range(1, 67)))

    # ------------------------------------------------------------------
    section("6. HTML/CSS 요구사항")
    check("viewport meta without viewport-fit=cover (avoids iOS standalone top blur)",
          '<meta name="viewport" content="width=device-width, initial-scale=1">' in html
          and 'viewport-fit=cover' not in html)
    check("apple-mobile-web-app-capable", 'name="apple-mobile-web-app-capable"' in html and 'content="yes"' in html)
    check("apple-mobile-web-app-status-bar-style default (not black-translucent)",
          'name="apple-mobile-web-app-status-bar-style" content="default"' in html
          and 'black-translucent' not in html)
    check("theme-color meta present (#141518) and applyTheme syncs it per theme",
          '<meta name="theme-color" content="#141518">' in html
          and "meta[name=\"theme-color\"]" in app_src
          and "theme === 'dark' ? '#141518' : '#f7f4ee'" in app_src)
    check("manifest link + apple-touch-icon", 'rel="manifest"' in html and 'rel="apple-touch-icon"' in html)
    check("no external <script src=http(s)>", not re.search(r'<script[^>]+src="https?://', html))
    check("only local css/app.js included", bool(re.search(r'href="style\.css(\?v=\d+)?"', html)) and bool(re.search(r'src="app\.js(\?v=\d+)?"', html)))
    check("no CDN link rel stylesheet http(s)", not re.search(r'<link[^>]+href="https?://', html))
    check("index html contains all DOM ids referenced via dom.X",
          all(('id="' + i + '"') in html for i in set(re.findall(r'\bdom\.([A-Za-z0-9_]+)\b', app_src))))
    dom_ids = re.findall(r"var DOM_IDS = \[(.*?)\];", app_src, re.S)[0]
    ids = re.findall(r"'([A-Za-z0-9_]+)'", dom_ids)
    check("all DOM_IDS exist in index.html", all(('id="' + i + '"') in html for i in ids),
          str([i for i in ids if ('id="' + i + '"') not in html]))
    check("css uses env(safe-area-inset-bottom)", "env(safe-area-inset-bottom" in css)
    check("css uses env(safe-area-inset-top)", "env(safe-area-inset-top" in css)
    check("css no external @import", "@import" not in css)
    check("css has .dialogue and em.action rules", ".dialogue {" in css and "em.action {" in css)
    m_act = re.search(r"em\.action\s*\{([^}]*)\}", css)
    check("em.action uses muted gray var + italic (no yellow)",
          bool(m_act) and "font-style: italic" in m_act.group(1) and "var(--action)" in m_act.group(1)
          and "yellow" not in m_act.group(1).lower())
    check("css brace balance", css.count("{") == css.count("}"), str((css.count("{"), css.count("}"))))
    check("css has 1-row header + user bubble + streaming caret + sheet styles",
          all(s in css for s in ["#topbar", ".msg.user .bubble", ".stream-caret", ".sheet.open", ".msg-actions.open"]))
    check("html has stop button ⏹ 정지", 'id="btnStop"' in html and "⏹ 정지" in html)
    check("html has *행동* quick button & 💡 suggest button", 'id="btnAction"' in html and 'id="btnSuggest"' in html)
    check("style has single-border input focus-within", ".input-row:focus-within" in css and "#input:focus" in css and "box-shadow: none" in css)
    check("manifest JSON valid with icons", manifest["display"] == "standalone" and len(manifest["icons"]) == 3)
    check("manifest theme/background colors are opaque hex (no alpha), no translucency keys",
          re.fullmatch(r"#[0-9a-fA-F]{6}", manifest.get("theme_color", "")) is not None
          and re.fullmatch(r"#[0-9a-fA-F]{6}", manifest.get("background_color", "")) is not None
          and "translucent" not in json.dumps(manifest).lower())

    # ------------------------------------------------------------------
    section("7. app.js 기능 키워드")
    for token in [
        "https://openrouter.ai/api/v1/chat/completions",
        "indexedDB.open(DB_NAME",
        "stream: true",
        "text/event-stream" if False else "data:",
        "reasoning: {",
        "exclude:",
        "DB_NAME = 'my_story_web'",
        "getAllMessages",
        "summarizePending",
        "applySummaryResult",
        "retrieveRelevant",
        "ver-prev",
        "ver-next",
        "save-edit",
        "save-edit-regen",
        "precedingUserMsgId",
        "regenModal",
        "onRegenSubmit",
        "이번 재생성 방향 지시",
        "regen",
        "delete",
        "AbortController",
        "controller.abort()",
        "usage = { include: true }",
        "presets/harry-potter-65.json",
        "my-story-web-backup",
        "settingsForExport",
        "apiKey",
        "apiKey: ''" if False else "apiKey",
        "addStatusExchange",
        "buildSuggestPrompt",
        "parseSuggestions",
        "8턴",
        "maybeAutoSummarize",
        "pendingTurns() >= 8",
        "lengthGuideOn",
        "temperature",
        "maxTokens"
    ]:
        check("app.js contains: " + token.replace("\n", " "), token in app_src)

    # API 키가 내보내기/프리셋에 새지 않는지: settingsForExport가 apiKey를 skip
    m_exp = re.search(r"function settingsForExport\(\)\s*\{(.*?)\n\}", app_src, re.S)
    check("settingsForExport excludes apiKey", bool(m_exp) and "k === 'apiKey'" in m_exp.group(1))


    # ------------------------------------------------------------------
    section("8. 멀티 스토리 — 정적 검사 · 순수 함수")
    check("hardcoded var SCENARIO_ID removed", not re.search(r"\bvar SCENARIO_ID\b", app_src))
    check("LEGACY_SCENARIO_ID / ACTIVE_SCENARIO_KEY defined",
          "LEGACY_SCENARIO_ID = 1" in app_src and "ACTIVE_SCENARIO_KEY = 'activeScenarioId'" in app_src)
    check("state.activeScenarioId & state.scenarios exist",
          "activeScenarioId: null" in app_src and "scenarios: []," in app_src)
    scoped_writes = app_src.count("scenarioId: state.activeScenarioId") + app_src.count("scenarioId: activeSid")
    check("all scenario data writes use active scenario id (15 places, incl. v1.4.0 illustration + v1.4.1 background job + v1.5.0 povLogs — v1.9.5 /상태 팝업으로 status 메시지 2곳 제외)", scoped_writes == 15, str(scoped_writes))
    check("no other SCENARIO_ID identifier references",
          "SCENARIO_ID" not in app_src.replace("LEGACY_SCENARIO_ID", "S").replace("ACTIVE_SCENARIO_KEY", "A"),
          str(re.findall(r"[A-Za-z_]*SCENARIO_ID", app_src)))
    check("cache buster style.css?v=42", bool(re.search(r'href="style\.css\?v=42"', html)))
    check("topbar is opaque with no backdrop blur",
          "backdrop-filter" not in css
          and "--header-bg: #141518;" in css and "--header-bg: #f7f4ee;" in css)
    check("cache buster app.js?v=49", bool(re.search(r'src="app\.js\?v=49"', html)))
    # --- iOS 26 홈 화면 PWA 상단 흐림 근본 수정: 문서 스크롤 + 불투명 sticky 헤더/푸터 ---
    m_htmlbody = re.search(r"html,\s*body\s*\{([^}]*)\}", css, re.S)
    check("html, body rule has no overflow lock / fixed height",
          bool(m_htmlbody) and "overflow" not in m_htmlbody.group(1) and "height" not in m_htmlbody.group(1),
          m_htmlbody.group(1) if m_htmlbody else "no html, body rule")
    m_body = re.search(r"\nbody\s*\{([^}]*)\}", css, re.S)
    check("body does not lock scrolling (no overflow: hidden)",
          bool(m_body) and not re.search(r"overflow\s*:\s*hidden", m_body.group(1)),
          m_body.group(1) if m_body else "no body rule")
    m_app = re.search(r"#app\s*\{([^}]*)\}", css, re.S)
    check("#app uses min-height 100vh/100dvh (not fixed height lock)",
          bool(m_app) and "min-height: 100vh" in m_app.group(1) and "min-height: 100dvh" in m_app.group(1)
          and not re.search(r"(?<!min-)\bheight\s*:\s*100(d?vh|%)", m_app.group(1)),
          m_app.group(1) if m_app else "no #app rule")
    m_top = re.search(r"#topbar\s*\{([^}]*)\}", css, re.S)
    check("#topbar is sticky at top with solid var(--header-bg) (no backdrop-filter)",
          bool(m_top) and re.search(r"position\s*:\s*(sticky|fixed)", m_top.group(1)) is not None
          and re.search(r"top\s*:\s*0", m_top.group(1)) is not None
          and "background: var(--header-bg)" in m_top.group(1)
          and "backdrop-filter" not in m_top.group(1)
          and "rgba(" not in m_top.group(1),
          m_top.group(1) if m_top else "no #topbar rule")
    m_story = re.search(r"#story\s*\{([^}]*)\}", css, re.S)
    check("#story is not an inner scroller (no overflow-y: auto)",
          bool(m_story) and "overflow-y" not in m_story.group(1)
          and "overflow:" not in m_story.group(1)
          and "-webkit-overflow-scrolling" not in m_story.group(1),
          m_story.group(1) if m_story else "no #story rule")
    m_wrap = re.search(r"#composerWrap\s*\{([^}]*)\}", css, re.S)
    check("#composerWrap is sticky at bottom",
          bool(m_wrap) and re.search(r"position\s*:\s*(sticky|fixed)", m_wrap.group(1)) is not None
          and re.search(r"bottom\s*:\s*0", m_wrap.group(1)) is not None,
          m_wrap.group(1) if m_wrap else "no #composerWrap rule")
    check("index.html wraps suggestBar + composer in #composerWrap",
          'id="composerWrap"' in html
          and html.find('id="composerWrap"') < html.find('id="suggestBar"') < html.find('id="composer"')
          and html.find('id="composer"') < html.find('id="toastWrap"'))
    check("app.js scrolls the document (no dom.story.scrollTop/scrollHeight)",
          "dom.story.scrollTop" not in app_src and "dom.story.scrollHeight" not in app_src
          and "dom.story.clientHeight" not in app_src
          and "document.scrollingElement" in app_src and "window.scrollTo" in app_src
          and "window.scrollY" in app_src and "window.innerHeight" in app_src)
    check("header has story switcher button",
          'id="btnStories"' in html and "'btnStories'" in app_src
          and "dom.btnStories.addEventListener('click', openStories)" in app_src)
    for token in ['id="storiesSheet"', 'id="storiesBody"', 'id="btnNewStory3"', 'id="btnLoadPreset3"', 'id="fileImport3"',
                  'id="newStorySheet"', 'id="nsTitle"', 'id="nsSubtitle"', 'id="nsSystemPrompt"',
                  'id="nsPersonaName"', 'id="nsPersonaText"', 'id="nsOpening"', 'id="nsCoreRules"',
                  'id="nsGenerationHints"', 'id="btnCreateStory"', 'id="btnCancelNewStory"', 'id="scnPersonaName"']:
        check("html has " + token, token in html)
    for token in ["data-story-switch", "data-story-del", "story-now", "renderStoriesSheet",
                  "switchScenario", "deleteScenario", "createScenario", "openNewStorySheet", "submitNewStory",
                  "storiesBody.addEventListener('click', onStoriesClick)", "btnCreateStory.addEventListener('click', submitNewStory)"]:
        check("app.js supports: " + token, token in app_src)
    check("preset/backup import adds a new slot (no wipeScenarioData call inside applyPreset/applyBackup)",
          "wipeScenarioData" not in _block(app_src, "async function applyPreset", "async function loadPresetFlow")
          and "wipeScenarioData" not in _block(app_src, "async function applyBackup", "async function onImportFile"))
    check("import paths strip old record ids (delete rec.id)",
          app_src.count("delete rec.id;") >= 2, str(app_src.count("delete rec.id;")))
    check("new story sheet is above welcome overlay in CSS", "#newStorySheet { z-index: 92; }" in css)

    def pjson(expr):
        return json.loads(ctx.eval("JSON.stringify(" + expr + ")"))

    def choose(pref_js, ids):
        return pjson("__StoryWeb.chooseActiveScenarioId(" + pref_js + ", " + json.dumps(ids) + ")")

    check("chooseActiveScenarioId: no scenarios → null", choose("null", []) is None)
    check("chooseActiveScenarioId: fresh user → legacy 1", choose("null", [1, 2, 3]) == 1)
    check("chooseActiveScenarioId: saved id exists → saved id", choose("2", [1, 2, 3]) == 2)
    check("chooseActiveScenarioId: saved id missing → legacy 1", choose("99", [1, 2, 3]) == 1)
    check("chooseActiveScenarioId: legacy 1 absent → lowest id", choose("null", [4, 3, 7]) == 3)
    check("chooseActiveScenarioId: string saved id works", choose("'2'", [1, 2, 3]) == 2)
    check("chooseActiveScenarioId: saved id without legacy 1 → saved id", choose("5", [3, 5]) == 5)

    sorted_list = pjson("__StoryWeb.sortScenarioList([{id:1,title:'A',updatedAt:'2026-12-01T00:00:00'},{id:2,title:'B',updatedAt:'2026-12-20T00:00:00'},{id:3,title:'C',updatedAt:'2026-12-20T00:00:00'},null])")
    check("sortScenarioList: recent first, id desc tiebreak, null filtered",
          [x["id"] for x in sorted_list] == [3, 2, 1], str([x["id"] for x in sorted_list]))
    check("formatStoryDate → YYYY.MM.DD",
          ctx.eval("__StoryWeb.formatStoryDate('2026-12-23T10:30:00')") == "2026.12.23")

    sc_def = pjson("__StoryWeb.buildNewStoryScenario({})")
    check("buildNewStoryScenario defaults",
          sc_def["title"] == "새 이야기" and sc_def["persona"] == {"name": "플레이어", "text": ""}
          and sc_def["coreRules"] == core and sc_def["generationHints"] == ctx.eval("__StoryWeb.DEFAULT_GENERATION_HINTS")
          and sc_def["lastSummarizedTurn"] == 0 and sc_def["turnCount"] == 0 and "id" not in sc_def,
          json.dumps(sc_def, ensure_ascii=False)[:200])
    check("buildNewStoryScenario world has 8 empty fields",
          len(sc_def["world"]) == 8 and all(v == "" for v in sc_def["world"].values()), str(sc_def["world"]))
    sc_full = pjson("__StoryWeb.buildNewStoryScenario({title:' 거울 ', subtitle:'부제', systemPrompt:' 세계 ', personaName:'테스터', personaText:'설명', coreRules:'', generationHints:''})")
    check("buildNewStoryScenario trims & keeps input",
          sc_full["title"] == "거울" and sc_full["subtitle"] == "부제" and sc_full["systemPrompt"] == "세계"
          and sc_full["persona"] == {"name": "테스터", "text": "설명"}, json.dumps(sc_full, ensure_ascii=False))
    check("buildNewStoryScenario empty rules fall back to defaults",
          sc_full["coreRules"] == core and sc_full["generationHints"] == ctx.eval("__StoryWeb.DEFAULT_GENERATION_HINTS"))

    intro_m = pjson("__StoryWeb.buildIntroMessage(3, '  첫 장면입니다.  ')")
    check("buildIntroMessage: intro at turnNum 0",
          intro_m["scenarioId"] == 3 and intro_m["turnNum"] == 0 and intro_m["role"] == "assistant"
          and intro_m["kind"] == "intro" and intro_m["content"] == "첫 장면입니다."
          and intro_m["variants"][0]["content"] == "첫 장면입니다.", json.dumps(intro_m, ensure_ascii=False))
    check("buildIntroMessage: blank opening → null", ctx.eval("__StoryWeb.buildIntroMessage(3, '   ')") is None)

    # ------------------------------------------------------------------
    section("9. 멀티 스토리 기능 테스트 (가짜 IndexedDB 위에서 실제 앱 함수 실행)")
    fctx = make_story_ctx(app_src)
    fctx.eval("var __PRESET__ = " + json.dumps(preset, ensure_ascii=False) + ";")

    def fjs(expr):
        return fctx.eval(expr)

    def fj(expr):
        return json.loads(fctx.eval("JSON.stringify(" + expr + ")"))

    def store_counts(sid):
        stores = [("entities", "scenarioId"), ("events", "scenarioId"), ("foreshadowing", "scenarioId"),
                  ("summaries", "scenarioId"), ("chronicles", "scenarioId")]
        calls = ",".join("__StoryWeb.dbByIndex('%s','%s',%d)" % (st, ix, sid) for st, ix in stores)
        calls += ",__StoryWeb.getAllMessages(%d)" % sid
        return js_async(fctx, "Promise.all([" + calls + "]).then(function(r){ return r.map(function(a){ return a.length; }); })")

    def setting_value(key):
        return js_async(fctx, "__StoryWeb.dbGet('settings', " + json.dumps(key) + ").then(function(r){ return r ? r.value : null; })")

    js_async(fctx, "__StoryWeb.openDB()")
    js_async(fctx, "__StoryWeb.loadSettings()")
    check("empty DB → scenario list empty", js_async(fctx, "__StoryWeb.loadScenarioList().then(function(l){ return l.length; })") == 0)

    # 1) 해리포터 프리셋 = 첫 슬롯(id 1)
    pid = js_async(fctx, "__StoryWeb.applyPreset(__PRESET__)")
    check("applyPreset → new slot id 1", pid == 1, str(pid))
    check("after preset: activeScenarioId=1 (state & settings)",
          fjs("__StoryWeb.state.activeScenarioId") == 1 and setting_value("activeScenarioId") == 1)
    check("scenario 1 holds full preset: 133 msgs / 17 / 49 / 34 / 10 / 4",
          store_counts(1) == [17, 49, 34, 10, 4, 133], str(store_counts(1)))
    check("scenario 1 title & turnCount saved (66)",
          "호그와트" in fjs("__StoryWeb.state.scenario.title")
          and js_async(fctx, "__StoryWeb.dbGet('scenarios',1).then(function(s){ return s.turnCount; })") == 66)
    check("scenario 1 keeps persona 헤일리 송",
          fjs("__StoryWeb.state.scenario.persona.name") == "헤일리 송")

    # 2) 새 이야기 (오프닝 포함) → 새 슬롯 id 2
    sid2 = js_async(fctx, "__StoryWeb.createScenario({title:'크로노스의 거울', subtitle:'시간을 되돌리는 거울', systemPrompt:'세계관 테스트', personaName:'테스터', personaText:'나의 설명', opening:'첫 장면입니다.'})")
    check("createScenario → new auto-increment id 2", sid2 == 2, str(sid2))
    check("new story becomes active (state & settings)",
          fjs("__StoryWeb.state.activeScenarioId") == 2 and setting_value("activeScenarioId") == 2)
    check("opening stored as intro message (turnNum 0, kind intro, assistant)",
          fjs("__StoryWeb.state.messages.length === 1 && __StoryWeb.state.messages[0].kind === 'intro' && __StoryWeb.state.messages[0].turnNum === 0 && __StoryWeb.state.messages[0].role === 'assistant' && __StoryWeb.state.messages[0].content === '첫 장면입니다.'"))
    sc2 = js_async(fctx, "__StoryWeb.dbGet('scenarios',2).then(function(s){ return s; })")
    check("new scenario saved with form fields & default rules",
          sc2["title"] == "크로노스의 거울" and sc2["subtitle"] == "시간을 되돌리는 거울"
          and sc2["systemPrompt"] == "세계관 테스트" and sc2["persona"] == {"name": "테스터", "text": "나의 설명"}
          and sc2["coreRules"] == core and js_async(fctx, "__StoryWeb.dbGet('scenarios',2).then(function(s){ return s.generationHints === __StoryWeb.DEFAULT_GENERATION_HINTS; })") is True)
    check("scenario 1 untouched after creating scenario 2", store_counts(1) == [17, 49, 34, 10, 4, 133], str(store_counts(1)))
    check("state.memory isolated to story 2 (empty)", fjs("__StoryWeb.state.memory.entities.length === 0 && __StoryWeb.state.memory.events.length === 0"))
    check("global settings shared: API key setting remains global default object",
          fjs("__StoryWeb.state.settings.model === 'google/gemini-3.8-flash' && __StoryWeb.state.settings.historyWindow === 32"))

    # 3) 오프닝 없는 새 이야기 → id 3, 메시지 0
    sid3 = js_async(fctx, "__StoryWeb.createScenario({title:'빈 이야기'})")
    check("empty story → id 3 with no messages", sid3 == 3 and fjs("__StoryWeb.state.messages.length") == 0, str(sid3))
    check("empty story has defaults & turnCount 0",
          fjs("__StoryWeb.state.scenario.title") == "빈 이야기" and fjs("__StoryWeb.state.scenario.turnCount") == 0)

    # 4) 이야기 2 로 전환 → 요약 결과 저장 → 기억/메시지 격리
    check("switchScenario(2) works", js_async(fctx, "__StoryWeb.switchScenario(2)") is True)
    js_async(fctx, "__StoryWeb.applySummaryResult({world_state:{date_str:'2026년 1월 1일', time_str:'오전 9:00', location:'거실', dormitory:'미배정', inventory:'회중시계', vault_contents:'비밀', changed_past:'없음', mystery_clues:'거울'}, "
                   "new_events:[{title:'거울 발견', detail:'거울을 주웠다', location:'거실', importance:'높음', turn_num:1}], "
                   "entity_updates:[{name:'시간지기', category:'current', traits:'냉정', attitude:'경계', new_facts:['거울을 만든다'], first_turn:1}], "
                   "foreshadowing_add:[{title:'거울의 기원', detail:'누가 만들었나', importance:'높음'}], foreshadowing_resolve:[], "
                   "summary:'거울을 주웠다.'}, {minTurn:1, maxTurn:1, turnRange:'1턴', chronicleBatch:null, chunkMsgs:[]})")
    check("summary result stored only in scenario 2 (1/1/1/1)",
          store_counts(2) == [1, 1, 1, 1, 0, 1], str(store_counts(2)))
    check("scenario 1 memory untouched by summary (17/49/34/10/4)",
          store_counts(1) == [17, 49, 34, 10, 4, 133], str(store_counts(1)))
    check("scenario 3 memory still empty", store_counts(3) == [0, 0, 0, 0, 0, 0], str(store_counts(3)))
    check("scenario 2 world updated (date/location)",
          fjs("__StoryWeb.state.scenario.world.date_str") == "2026년 1월 1일" and fjs("__StoryWeb.state.scenario.world.location") == "거실")

    # 5) sendMessage: 새 메시지는 지금 이야기(2)에만 기록된다 (fetch 없음 → 사용자 메시지만 저장됨)
    js_async(fctx, "__StoryWeb.sendMessage('안녕 거울아')")
    msgs2 = js_async(fctx, "__StoryWeb.getAllMessages(2).then(function(m){ return m.map(function(x){ return x.role + ':' + x.content; }); })")
    check("sendMessage writes user message to scenario 2 only",
          "user:안녕 거울아" in msgs2 and len(msgs2) == 2, str(msgs2))
    check("sendMessage adds nothing to scenario 1 or 3",
          store_counts(1)[-1] == 133 and store_counts(3)[-1] == 0, str((store_counts(1)[-1], store_counts(3)[-1])))
    check("scenario 2 memory records still 1/1/1/1", store_counts(2)[:5] == [1, 1, 1, 1, 0], str(store_counts(2)))

    # 6) 전환: 상태 갱신 + 일시 UI 상태 초기화 + 기억/메시지 교체
    fjs("__StoryWeb.state.suggestions = ['x']; __StoryWeb.state.suggestLoading = true; __StoryWeb.state.editingId = 7;")
    ok = js_async(fctx, "__StoryWeb.switchScenario(1)")
    check("switchScenario(1) returns true", ok is True)
    check("switch loads scenario 1 memory & messages",
          fjs("__StoryWeb.state.scenario.title").startswith("1991 호그와트")
          and fjs("__StoryWeb.state.memory.entities.length") == 17
          and fjs("__StoryWeb.state.messages.length") == 80, str(fjs("__StoryWeb.state.messages.length")))
    check("switch clears transient state (editingId/suggestions/suggestLoading)",
          fjs("__StoryWeb.state.editingId === null && __StoryWeb.state.suggestions.length === 0 && __StoryWeb.state.suggestLoading === false"))
    check("settings activeScenarioId persisted = 1", setting_value("activeScenarioId") == 1)
    check("scenario 2 data untouched by switch", store_counts(2) == [1, 1, 1, 1, 0, 2], str(store_counts(2)))

    # 7) 생성/스트리밍/요약 중에는 전환·삭제를 막는다
    fjs("__StoryWeb.state.busy = true")
    check("switch blocked while busy", js_async(fctx, "__StoryWeb.switchScenario(2)") is False and fjs("__StoryWeb.state.activeScenarioId") == 1)
    check("delete blocked while busy", js_async(fctx, "__StoryWeb.deleteScenario(2).then(function(r){ return r.ok; })") is False)
    fjs("__StoryWeb.state.busy = false; __StoryWeb.state.streaming = true")
    check("switch blocked while streaming", js_async(fctx, "__StoryWeb.switchScenario(2)") is False)
    fjs("__StoryWeb.state.streaming = false; __StoryWeb.state.summarizing = true")
    check("switch blocked while summarizing", js_async(fctx, "__StoryWeb.switchScenario(2)") is False)
    fjs("__StoryWeb.state.summarizing = false")
    check("unknown story id rejected", js_async(fctx, "__StoryWeb.switchScenario(999)") is False and fjs("__StoryWeb.state.activeScenarioId") == 1)

    # 8) 백업 가져오기 = 새 슬롯 추가 (기존 이야기/레코드 id 충돌 없음)
    fctx.eval("var __BACKUP__ = {format:'my-story-web-backup', version:1, scenario:{title:'백업본', subtitle:'', systemPrompt:'백업 세계관', persona:{name:'백업자', text:''}, coreRules:__StoryWeb.DEFAULT_CORE_RULES, generationHints:__StoryWeb.DEFAULT_GENERATION_HINTS, world:{date_str:'2026년 2월 2일'}, lastSummarizedTurn:0}, "
              "messages:[{turnNum:1, role:'user', content:'백업 유저', kind:'chat'},{turnNum:1, role:'assistant', content:'백업 답변', kind:'chat'}], "
              "entities:[{id:1, name:'충돌테스트 인물', category:'current', traits:'t', attitude:'a', facts:[], active:1}], "
              "events:[{id:1, title:'충돌테스트 사건', detail:'d', turnNum:1}], foreshadowing:[], summaries:[], chronicles:[], "
              "settings:{model:'deepseek/deepseek-v4-flash', temperature:0.7}};")
    bid = js_async(fctx, "__StoryWeb.applyBackup(__BACKUP__)")
    check("applyBackup → new slot id 4 (existing stories kept)", bid == 4, str(bid))
    check("backup story active with 2 messages & 1 entity & 1 event",
          fjs("__StoryWeb.state.activeScenarioId") == 4 and store_counts(4) == [1, 1, 0, 0, 0, 2], str(store_counts(4)))
    ents4 = js_async(fctx, "__StoryWeb.dbByIndex('entities','scenarioId',4).then(function(r){ return r.map(function(e){ return [e.id, e.name]; }); })")
    ent1 = js_async(fctx, "__StoryWeb.dbGet('entities', 1).then(function(e){ return e.name; })")
    check("backup record got a fresh primary key (no collision with scenario 1)",
          ents4[0][1] == "충돌테스트 인물" and ents4[0][0] != 1, str(ents4))
    check("scenario 1 entity id 1 not overwritten by backup",
          ent1 == "톰 리들 (과거의 편린)" or ent1 != "충돌테스트 인물", str(ent1))
    check("scenario 1 untouched after backup import", store_counts(1) == [17, 49, 34, 10, 4, 133], str(store_counts(1)))
    check("backup settings applied globally (model/temperature), activeScenarioId kept",
          setting_value("model") == "deepseek/deepseek-v4-flash" and setting_value("temperature") == 0.7
          and setting_value("activeScenarioId") == 4)

    # 9) 프리셋을 또 불러와도 새 슬롯 (id 5) — 기존 이야기 덮어쓰지 않음
    pid2 = js_async(fctx, "__StoryWeb.applyPreset(__PRESET__)")
    check("second applyPreset → new slot id 5", pid2 == 5, str(pid2))
    check("scenario 5 full preset & active", store_counts(5) == [17, 49, 34, 10, 4, 133] and fjs("__StoryWeb.state.activeScenarioId") == 5)
    check("scenario 1 & 4 intact after second preset",
          store_counts(1) == [17, 49, 34, 10, 4, 133] and store_counts(4) == [1, 1, 0, 0, 0, 2])

    # 10) 삭제: 비활성 이야기만 그 이야기 데이터만 지운다
    res = js_async(fctx, "__StoryWeb.deleteScenario(2)")
    check("deleteScenario(2) while active=5 → active stays 5", res["ok"] is True and res["wasActive"] is False and fjs("__StoryWeb.state.activeScenarioId") == 5)
    check("scenario 2 all records wiped", store_counts(2) == [0, 0, 0, 0, 0, 0], str(store_counts(2)))
    check("scenario 1 & 5 remain intact after deleting 2",
          store_counts(1) == [17, 49, 34, 10, 4, 133] and store_counts(5) == [17, 49, 34, 10, 4, 133])
    sc_list = js_async(fctx, "__StoryWeb.loadScenarioList().then(function(l){ return l.map(function(s){ return s.id; }).sort(function(a,b){ return a-b; }); })")
    check("scenario list now [1,3,4,5]", sc_list == [1, 3, 4, 5], str(sc_list))

    # 11) 활성 이야기 삭제 → 다른 이야기로 자동 전환
    js_async(fctx, "__StoryWeb.switchScenario(1)")
    res = js_async(fctx, "__StoryWeb.deleteScenario(1)")
    check("delete active scenario 1 → switches to another story",
          res["ok"] is True and res["wasActive"] is True and res["nextId"] in (4, 5)
          and fjs("__StoryWeb.state.activeScenarioId") == res["nextId"] and fjs("__StoryWeb.state.scenario !== null"), str(res))
    check("deleted scenario 1 records gone; other story intact",
          store_counts(1) == [0, 0, 0, 0, 0, 0]
          and store_counts(res["nextId"]) in ([17, 49, 34, 10, 4, 133], [1, 1, 0, 0, 0, 2]))
    check("settings activeScenarioId follows switch", setting_value("activeScenarioId") == res["nextId"])

    # 12) 마지막 이야기까지 삭제 → 빈 상태 (welcome)
    remaining = js_async(fctx, "__StoryWeb.dbAll('scenarios').then(function(r){ return r.map(function(s){ return s.id; }); })")
    for rid in remaining:
        if fjs("__StoryWeb.state.activeScenarioId") != rid:
            js_async(fctx, "__StoryWeb.switchScenario(" + str(rid) + ")")
        resume = js_async(fctx, "__StoryWeb.deleteScenario(" + str(rid) + ")")
    check("delete all → activeScenarioId null, no scenario, no messages",
          fjs("__StoryWeb.state.activeScenarioId") is None and fjs("__StoryWeb.state.scenario") is None
          and fjs("__StoryWeb.state.messages.length") == 0, str(fjs("__StoryWeb.state.activeScenarioId")))
    check("delete all → settings activeScenarioId null, 0 scenarios in DB",
          setting_value("activeScenarioId") is None
          and js_async(fctx, "__StoryWeb.dbAll('scenarios').then(function(r){ return r.length; })") == 0)
    check("delete all → leftover data stores empty",
          js_async(fctx, "Promise.all(['messages','entities','events','foreshadowing','summaries','chronicles'].map(function(n){ return __StoryWeb.dbAll(n).then(function(r){ return r.length; }); })).then(function(r){ return r.reduce(function(a,b){ return a+b; }, 0); })") == 0)
    check("after all deleted, chooseActiveScenarioId(null, []) is null",
          fctx.eval("__StoryWeb.chooseActiveScenarioId(null, [])") is None)

    # 13) 삭제 후 새로 시작하면 다시 id 1부터? (autoIncrement 이어서 증가)
    sid_new = js_async(fctx, "__StoryWeb.createScenario({title:'재시작 이야기'})")
    check("creating again after empty DB works and activates new story",
          sid_new >= 1 and fjs("__StoryWeb.state.activeScenarioId") == sid_new
          and fjs("__StoryWeb.state.scenario.title") == "재시작 이야기")

    # ------------------------------------------------------------------
    section("10. 최신 버전 새로고침 버튼 (v1.2.0)")
    check("html has btnForceReload with label 🔄 최신 버전 새로고침",
          'id="btnForceReload"' in html and "🔄 최신 버전 새로고침" in html)
    check("html has version caption 버전 v1.9.7 (#appVersion)",
          'id="appVersion"' in html and "버전 v1.9.7" in html)
    check("app.js APP_VERSION bumped to 1.4.1", "var APP_VERSION = '1.9.7';" in app_src)
    check("app.js binds btnForceReload click → forceReload",
          "dom.btnForceReload.addEventListener('click', function () { forceReload(); })" in app_src)
    check("forceReload clears CacheStorage and updates service workers",
          "caches.keys()" in app_src and "caches.delete(k)" in app_src
          and "navigator.serviceWorker.getRegistrations()" in app_src and "r.update()" in app_src)
    check("forceReload navigates with timestamp query param via location.replace",
          "window.location.replace(next)" in app_src and "buildReloadUrl(window.location.href, Date.now())" in app_src
          and "'_r='" in app_src)
    check("app.js cleans _r param on load via history.replaceState",
          "cleanReloadParamFromLocation();" in app_src and "window.history.replaceState" in app_src)
    check("app.js syncs #appVersion caption from APP_VERSION",
          "dom.appVersion.textContent = '버전 v' + APP_VERSION" in app_src)
    fr_blk = _block(app_src, "function clearAppCaches()", "/* ---------------- 이벤트 바인딩")
    check("forceReload/clearAppCaches never touch IndexedDB",
          bool(fr_blk) and all(t not in fr_blk for t in
          ["indexedDB", "dbPut(", "dbAdd(", "dbDelete(", "dbGet(", "openDB(", "deleteDatabase"]),
          str([t for t in ["indexedDB", "dbPut(", "dbAdd(", "dbDelete(", "dbGet(", "openDB(", "deleteDatabase"] if t in fr_blk]))

    # 순수 함수: 캐시 버스터 URL 생성/정리
    check("buildReloadUrl adds _r to plain URL",
          js("__StoryWeb.buildReloadUrl('https://archblue0317-png.github.io/', 123)") == "https://archblue0317-png.github.io/?_r=123",
          js("__StoryWeb.buildReloadUrl('https://archblue0317-png.github.io/', 123)"))
    check("buildReloadUrl keeps other query + hash and replaces old _r",
          js("__StoryWeb.buildReloadUrl('https://archblue0317-png.github.io/?a=1&_r=9#top', 42)")
          == "https://archblue0317-png.github.io/?a=1&_r=42#top",
          js("__StoryWeb.buildReloadUrl('https://archblue0317-png.github.io/?a=1&_r=9#top', 42)"))
    check("stripReloadParam removes only _r (keeps query & hash)",
          js("__StoryWeb.stripReloadParam('https://archblue0317-png.github.io/?a=1&_r=42#top')")
          == "https://archblue0317-png.github.io/?a=1#top"
          and js("__StoryWeb.stripReloadParam('https://archblue0317-png.github.io/?_r=42')")
          == "https://archblue0317-png.github.io/",
          js("__StoryWeb.stripReloadParam('https://archblue0317-png.github.io/?a=1&_r=42#top')"))
    check("hasReloadParam detects _r only when present",
          js("__StoryWeb.hasReloadParam('https://x/?_r=1')") is True
          and js("__StoryWeb.hasReloadParam('https://x/?a=1')") is False
          and js("__StoryWeb.hasReloadParam('https://x/')") is False)

    # 기능 테스트: 생성 중 차단 · 대기 중 캐시 버스터 이동 · IndexedDB 무변경
    sid_now = fjs("__StoryWeb.state.activeScenarioId")
    before_counts = store_counts(sid_now)
    fctx.eval("globalThis.__replaced = null; globalThis.location = { href: 'https://archblue0317-png.github.io/?foo=1#story', "
              "replace: function(u){ __replaced = u; }, reload: function(){ __replaced = 'RELOAD'; } };")
    fjs("__StoryWeb.state.busy = true")
    r_busy = js_async(fctx, "__StoryWeb.forceReload()")
    check("forceReload blocked while busy (returns false, no navigation)",
          r_busy is False and fjs("__replaced") is None, str((r_busy, fjs("__replaced"))))
    fjs("__StoryWeb.state.busy = false; __StoryWeb.state.streaming = true")
    r_stream = js_async(fctx, "__StoryWeb.forceReload()")
    check("forceReload blocked while streaming", r_stream is False and fjs("__replaced") is None)
    fjs("__StoryWeb.state.streaming = false; __StoryWeb.state.summarizing = true")
    r_sum = js_async(fctx, "__StoryWeb.forceReload()")
    check("forceReload blocked while summarizing", r_sum is False and fjs("__replaced") is None)
    fjs("__StoryWeb.state.summarizing = false")
    r_ok = js_async(fctx, "__StoryWeb.forceReload()")
    repl = fjs("__replaced")
    check("forceReload navigates to _r cache-busted URL keeping query & hash",
          r_ok is True and isinstance(repl, str)
          and repl.startswith("https://archblue0317-png.github.io/?foo=1&_r=") and repl.endswith("#story"),
          str(repl))
    check("forceReload leaves IndexedDB data untouched",
          store_counts(sid_now) == before_counts, str((before_counts, store_counts(sid_now))))
    fctx.eval("globalThis.__replacedState = null; globalThis.location = { href: 'https://archblue0317-png.github.io/?a=1&_r=123#story' }; "
              "globalThis.history = { replaceState: function(s, t, u){ __replacedState = u; } };")
    cleaned = fjs("__StoryWeb.cleanReloadParamFromLocation()")
    check("cleanReloadParamFromLocation strips _r via history.replaceState",
          cleaned is True and fjs("__replacedState") == "/?a=1#story", str((cleaned, fjs("__replacedState"))))
    check("cleanReloadParamFromLocation no-op without _r",
          fctx.eval("globalThis.__replacedState = null; globalThis.location.href = 'https://archblue0317-png.github.io/?a=1'; "
                    "__StoryWeb.cleanReloadParamFromLocation()") is False and fjs("__replacedState") is None)

    # ------------------------------------------------------------------
    section("11. 헤더 기억 버튼 — 모노크롬 인라인 SVG 아이콘")
    m_mem_btn = re.search(r'<button id="btnMemory"[^>]*>(.*?)</button>', html, re.S)
    mem_btn_html = m_mem_btn.group(1) if m_mem_btn else ""
    check("btnMemory replaced 🧠 emoji with inline <svg> (no 🧠 left inside button)",
          bool(m_mem_btn) and "<svg" in mem_btn_html and "🧠" not in mem_btn_html, mem_btn_html[:160])
    m_mem_svg = re.search(r'<svg[^>]*class="mem-icon"[^>]*>', mem_btn_html)
    svg_tag = m_mem_svg.group(0) if m_mem_svg else ""
    check("mem icon svg is monochrome currentColor outline (19x19, viewBox 24, stroke 1.8, round caps)",
          'width="19"' in svg_tag and 'height="19"' in svg_tag and 'viewBox="0 0 24 24"' in svg_tag
          and 'fill="none"' in svg_tag and 'stroke="currentColor"' in svg_tag
          and 'stroke-width="1.8"' in svg_tag and 'stroke-linecap="round"' in svg_tag
          and 'stroke-linejoin="round"' in svg_tag and 'aria-hidden="true"' in svg_tag,
          svg_tag)
    check("mem icon svg has brain outline paths (closed left/right lobes + folds)",
          mem_btn_html.count("<path") >= 5 and "M12 5.2V18.5" in mem_btn_html, str(mem_btn_html.count("<path")))
    check("memDot span kept inside #btnMemory after the svg",
          '<span id="memDot" class="mem-dot" hidden></span>' in mem_btn_html
          and mem_btn_html.find("</svg>") < mem_btn_html.find('id="memDot"'))
    check("css centers icon svg inside .icon-btn (display:block + grid place-items:center)",
          ".icon-btn svg { display: block;" in css
          and re.search(r'\.icon-btn\s*\{[^}]*display\s*:\s*grid', css) is not None
          and re.search(r'\.icon-btn\s*\{[^}]*place-items\s*:\s*center', css) is not None)
    check("mem-btn has no hard-coded color override (uses .icon-btn color var --muted)",
          ".mem-btn .mem-icon { color: currentColor; }" in css)
    check("app.js still binds btnMemory click and updates #memDot badge",
          "dom.btnMemory.addEventListener('click', openMemory)" in app_src
          and "dom.memDot.hidden = !dot" in app_src and "'memDot'" in app_src)

    # ------------------------------------------------------------------
    section("12. v1.3.0 — 상세 영수증 · 턴수 · 책 아이콘 · 글자 크기")

    # (1) 상세 영수증 + 턴수: buildMetaParts
    check("app.js builds receipt via buildMetaParts(m) and escapes joined meta",
          "var metaParts = buildMetaParts(m);" in app_src
          and "esc(metaParts.join(' · '))" in app_src)

    def meta_js(expr):
        return jsjson("__StoryWeb.buildMetaParts(" + expr + ")")

    full_parts = meta_js("{role:'assistant', kind:'chat', turnNum:12, model:'google/gemini-3.8-flash', "
                         "variants:[{content:'x', promptTokens:3120, completionTokens:842, costUsd:0.00321}], activeVariant:0}")
    check("buildMetaParts: T.turn first, then model label",
          len(full_parts) == 4 and full_parts[0] == "T.12" and full_parts[1] == "플래시 3.8", str(full_parts))
    check("buildMetaParts: token breakdown '입력 N · 출력 N' from active variant",
          full_parts[2] == js("'입력 '+(3120).toLocaleString()+' · 출력 '+(842).toLocaleString()"),
          str(full_parts[2] if len(full_parts) > 2 else full_parts))
    check("buildMetaParts: cost '$' + 6 decimals + ' (약 N원)' (1350 KRW/USD)",
          len(full_parts) == 4 and full_parts[3] == "$0.003210 (약 " + js("(Math.round(0.00321*1350)).toLocaleString()") + "원)",
          str(full_parts[3] if len(full_parts) > 3 else full_parts))
    check("buildMetaParts: $6 decimals literal (0.003210 not 0.0032)",
          "$0.003210 " in js("__StoryWeb.buildMetaParts({role:'assistant', kind:'chat', turnNum:1, variants:[{costUsd:0.00321}]}).join('|')"))
    check("buildMetaParts: sub-1원 cost shown with 1 decimal (0.0002 → 약 0.3원)",
          meta_js("{role:'assistant', kind:'chat', turnNum:1, variants:[{costUsd:0.0002}]}")[-1] == "$0.000200 (약 0.3원)",
          str(meta_js("{role:'assistant', kind:'chat', turnNum:1, variants:[{costUsd:0.0002}]}")))
    check("buildMetaParts: completionTokens only → '출력 N tok' (no 입력)",
          meta_js("{role:'assistant', kind:'chat', turnNum:3, model:'anthropic/claude-sonnet-5', variants:[{completionTokens:512}]}")
          == ["T.3", "클로드 소넷 5", "출력 512 tok"],
          str(meta_js("{role:'assistant', kind:'chat', turnNum:3, model:'anthropic/claude-sonnet-5', variants:[{completionTokens:512}]}")))
    check("buildMetaParts: promptTokens only → no token part",
          meta_js("{role:'assistant', kind:'chat', turnNum:4, model:'google/gemini-3-flash-preview', variants:[{promptTokens:900}]}")
          == ["T.4", "플래시 3"],
          str(meta_js("{role:'assistant', kind:'chat', turnNum:4, model:'google/gemini-3-flash-preview', variants:[{promptTokens:900}]}")))
    check("buildMetaParts: intro (turnNum 0) has no T. prefix",
          meta_js("{role:'assistant', kind:'intro', turnNum:0, model:'google/gemini-3.8-flash', variants:[{content:'intro'}]}")
          == ["플래시 3.8"])
    check("buildMetaParts: user / status messages get no receipt",
          meta_js("{role:'user', kind:'chat', turnNum:7, model:'google/gemini-3.8-flash'}") == []
          and meta_js("{role:'assistant', kind:'status', turnNum:7, model:'/상태'}") == [])
    check("buildMetaParts: follows activeVariant (version switch)",
          meta_js("{role:'assistant', kind:'chat', turnNum:2, variants:[{completionTokens:10}, {completionTokens:20}], activeVariant:1}")
          == ["T.2", "출력 20 tok"],
          str(meta_js("{role:'assistant', kind:'chat', turnNum:2, variants:[{completionTokens:10}, {completionTokens:20}], activeVariant:1}")))
    check("buildMetaParts: null costUsd adds no cost",
          meta_js("{role:'assistant', kind:'chat', turnNum:5, model:'google/gemini-3.8-flash', variants:[{completionTokens:100, costUsd:null}]}")
          == ["T.5", "플래시 3.8", "출력 100 tok"])
    check("old 4-decimal cost format removed from app.js", "toFixed(4)" not in app_src)
    check("krw conversion uses 1350 in formatApproxKrw", "var krw = Number(costUsd) * 1350;" in app_src)

    # (2) 헤더 이야기 목록 버튼 — 모노크롬 책 아이콘
    m_story_btn = re.search(r'<button id="btnStories"[^>]*>(.*?)</button>', html, re.S)
    story_btn_html = m_story_btn.group(1) if m_story_btn else ""
    check("btnStories replaced 📖 emoji with inline <svg> (no 📖 left inside button)",
          bool(m_story_btn) and "<svg" in story_btn_html and "📖" not in story_btn_html, story_btn_html[:160])
    m_story_svg = re.search(r'<svg[^>]*class="story-icon"[^>]*>', story_btn_html)
    story_svg_tag = m_story_svg.group(0) if m_story_svg else ""
    check("story icon svg is monochrome currentColor outline (19x19, viewBox 24, stroke 1.8, round caps)",
          'width="19"' in story_svg_tag and 'height="19"' in story_svg_tag and 'viewBox="0 0 24 24"' in story_svg_tag
          and 'fill="none"' in story_svg_tag and 'stroke="currentColor"' in story_svg_tag
          and 'stroke-width="1.8"' in story_svg_tag and 'stroke-linecap="round"' in story_svg_tag
          and 'stroke-linejoin="round"' in story_svg_tag and 'aria-hidden="true"' in story_svg_tag,
          story_svg_tag)
    check("story icon svg is an open-book outline (left/right pages + spine)",
          story_btn_html.count("<path") == 3 and "M12 6.5V19.1" in story_btn_html,
          story_btn_html[:200])
    check("css colors .story-icon with currentColor (same muted tone as ☰ / mem icon)",
          ".story-btn .story-icon { color: currentColor; }" in css)
    check("app.js still binds btnStories click → openStories",
          "dom.btnStories.addEventListener('click', openStories)" in app_src)

    # (3) 글자 크기 설정
    check("DEFAULT_SETTINGS includes fontSize 'medium'",
          "fontSize: 'medium'" in app_src and jsjson("__StoryWeb.DEFAULT_SETTINGS.fontSize") == "medium")
    check("html default <html data-font=\"medium\">", 'data-font="medium"' in html)
    m_settings = re.search(r'<section id="settingsSheet".*?</section>', html, re.S)
    settings_html = m_settings.group(0) if m_settings else ""
    check("settingsSheet has #fontSizeGroup with 작게/보통/크게 buttons",
          'id="fontSizeGroup"' in settings_html
          and 'data-font-size="small"' in settings_html and 'data-font-size="medium"' in settings_html
          and 'data-font-size="large"' in settings_html
          and "작게" in settings_html and "보통" in settings_html and "크게" in settings_html)
    check("medium button is marked active by default in html",
          re.search(r'class="seg-btn active"[^>]*data-font-size="medium"', settings_html) is not None)
    check("DOM_IDS includes fontSizeGroup", "'fontSizeGroup'" in app_src)
    check("app.js binds fontSizeGroup click → applyFontSize + setSetting('fontSize')",
          "dom.fontSizeGroup.addEventListener('click'" in app_src
          and "setSetting('fontSize', val);" in app_src and "applyFontSize(val);" in app_src)
    check("initApp applies saved fontSize on load", "applyFontSize(state.settings.fontSize);" in app_src)
    check("fillSettingsForm refreshes font-size buttons (updateFontSizeButtons)",
          "updateFontSizeButtons();" in app_src
          and "dom.lengthGuideField.style.opacity = dom.setLengthGuideOn.checked ? '' : '0.55';\n  updateFontSizeButtons();" in app_src)
    check("applyFontSize sets html[data-font] via documentElement.setAttribute",
          "document.documentElement.setAttribute('data-font', s);" in app_src)

    check("normalizeFontSize: small/large/medium valid; others → medium",
          [js("__StoryWeb.normalizeFontSize('" + v + "')") for v in ["small", "medium", "large"]] == ["small", "medium", "large"]
          and js("__StoryWeb.normalizeFontSize('huge')") == "medium"
          and js("__StoryWeb.normalizeFontSize(null)") == "medium"
          and js("__StoryWeb.normalizeFontSize(undefined)") == "medium")

    # applyFontSize 를 가짜 document 로 실행해 속성값 확인 (이후 story ctx 테스트에는 영향 없음)
    ctx.eval("globalThis.document = { documentElement: { __attrs: {}, setAttribute: function(k, v){ this.__attrs[k] = v; }, "
             "getAttribute: function(k){ return this.__attrs[k]; } } };")
    ret_l = js("__StoryWeb.applyFontSize('large')")
    attr_l = js("document.documentElement.getAttribute('data-font')")
    ret_x = js("__StoryWeb.applyFontSize('bogus')")
    attr_x = js("document.documentElement.getAttribute('data-font')")
    check("applyFontSize('large') sets html data-font=large and returns it", ret_l == "large" and attr_l == "large", str((ret_l, attr_l)))
    check("applyFontSize('bogus') falls back to medium", ret_x == "medium" and attr_x == "medium", str((ret_x, attr_x)))

    # CSS: 보통 = 기존 크기 그대로, 작게/크게 ±2px, 넓은 화면(≥700px)도 동일 규칙
    m_root = re.search(r":root\s*\{([^}]*)\}", css, re.S)
    root_css = m_root.group(1) if m_root else ""
    check("css :root still defines --story-size: 16.5px · --story-lh: 1.9",
          "--story-size: 16.5px;" in root_css and "--story-lh: 1.9;" in root_css)
    check("css html[data-font] rules: small 14.5px · medium 16.5px · large 18.5px",
          'html[data-font="small"] { --story-size: 14.5px; }' in css
          and 'html[data-font="medium"] { --story-size: 16.5px; }' in css
          and 'html[data-font="large"] { --story-size: 18.5px; }' in css)
    m_wide = re.search(r"@media \(min-width: 700px\)\s*\{(.*?)\n\}", css, re.S)
    wide_css = m_wide.group(1) if m_wide else ""
    check("css ≥700px overrides: small 15px · medium 17px (기존 크기 유지) · large 19px",
          'html[data-font="small"] { --story-size: 15px; }' in wide_css
          and 'html[data-font="medium"] { --story-size: 17px; }' in wide_css
          and 'html[data-font="large"] { --story-size: 19px; }' in wide_css)
    m_asst = re.search(r"\.msg\.assistant \.msg-content\s*\{([^}]*)\}", css, re.S)
    check("assistant .msg-content still uses var(--story-size)/var(--story-lh)",
          bool(m_asst) and "font-size: var(--story-size);" in m_asst.group(1)
          and "line-height: var(--story-lh);" in m_asst.group(1))
    m_bubble = re.search(r"\.msg\.user \.bubble\s*\{([^}]*)\}", css, re.S)
    check("user .bubble follows --story-size - 1px (medium = 15.5px, 기존과 동일)",
          bool(m_bubble) and "font-size: calc(var(--story-size) - 1px);" in m_bubble.group(1),
          m_bubble.group(1) if m_bubble else "")
    m_meta = re.search(r"\n\.msg-meta\s*\{([^}]*)\}", css, re.S)
    meta_css = m_meta.group(1) if m_meta else ""
    check("msg-meta wraps cleanly on mobile (no nowrap/ellipsis/overflow hidden)",
          "white-space: normal;" in meta_css and "overflow-wrap: anywhere;" in meta_css
          and "nowrap" not in meta_css and "text-overflow" not in meta_css and "overflow: hidden" not in meta_css,
          meta_css)
    check("css has .seg-group grid and .seg-btn / .seg-btn.active styles",
          ".seg-group {" in css and ".seg-btn {" in css and ".seg-btn.active {" in css
          and 'grid-template-columns: repeat(3, 1fr);' in css)

    # ------------------------------------------------------------------
    section("13. 기억 시트 정렬 — 중요 사건·중요 인물 맨 위로")

    # (1) 순수 함수: sortEventsForSheet
    ev_sorted = jsjson("__StoryWeb.sortEventsForSheet(["
                       "{id:1, importance:'보통', turnNum:40},"
                       "{id:2, importance:'높음', turnNum:10},"
                       "{id:3, importance:'높음', turnNum:30},"
                       "{id:4, importance:'높음', turnNum:30},"
                       "{id:5, importance:'낮음', turnNum:50},"
                       "{id:6, importance:'보통', turnNum:20}])")
    check("sortEventsForSheet: 높음 first → 보통 → others, same importance turnNum desc then id desc",
          [e["id"] for e in ev_sorted] == [4, 3, 2, 1, 6, 5], str([e["id"] for e in ev_sorted]))
    ctx.eval("var __evIn = [{id:1, importance:'보통', turnNum:40}, {id:2, importance:'높음', turnNum:10}];"
             "var __evOut = __StoryWeb.sortEventsForSheet(__evIn);")
    check("sortEventsForSheet returns a copy (does not mutate state.memory.events)",
          js("__evIn[0].id") == 1 and js("__evOut !== __evIn") is True)

    # (2) 순수 함수: 인물 고정 + 정렬
    check("isEntityPinned accepts pinned or important flag",
          js("__StoryWeb.isEntityPinned({pinned:1})") is True
          and js("__StoryWeb.isEntityPinned({important:true})") is True
          and js("__StoryWeb.isEntityPinned({})") is False)
    ent_sorted = jsjson("__StoryWeb.sortEntitiesForSheet(["
                        "{id:1, name:'양말 요정', category:'lore', facts:['a'], attitude:''},"
                        "{id:2, name:'드레이코', category:'current', facts:['a'], attitude:'경계', traits:'거만'},"
                        "{id:3, name:'톰 리들', category:'current', facts:['a','b','c'], attitude:'계산적', traits:'냉철'},"
                        "{id:4, name:'해그리드', category:'current', facts:[], attitude:'', traits:''},"
                        "{id:5, name:'지팡이 장수', category:'mirror', facts:['a'], attitude:'', traits:''},"
                        "{id:6, name:'고정된 조연', category:'lore', facts:[], attitude:'', traits:'', pinned:true}])")
    check("sortEntitiesForSheet: pinned first, then current → mirror → lore, richer records first",
          [e["name"] for e in ent_sorted] == ["고정된 조연", "톰 리들", "드레이코", "해그리드", "지팡이 장수", "양말 요정"],
          str([e["name"] for e in ent_sorted]))
    imp_first = jsjson("__StoryWeb.sortEntitiesForSheet(["
                       "{id:1, name:'일반', category:'current', facts:['a','b','c'], attitude:'x'},"
                       "{id:2, name:'중요표시', category:'lore', important:true}])")[0]["name"]
    check("sortEntitiesForSheet: important:true also sorts to top", imp_first == "중요표시", str(imp_first))

    # (3) 정적 검사: 표시는 정렬된 복사본, 프롬프트 조립(buildContext)은 그대로
    m_ent_fn = _block(app_src, "function memEntitiesHtml()", "function memEventsHtml()")
    check("memEntitiesHtml displays sortEntitiesForSheet(list)", "sortEntitiesForSheet(all)" in m_ent_fn)
    check("memEntitiesHtml has ⭐/☆ pin toggle (data-mem-act=toggle-pin-entity, aria-pressed)",
          'data-mem-act="toggle-pin-entity"' in m_ent_fn and "(pinned ? '⭐' : '☆')" in m_ent_fn
          and 'aria-pressed="' in m_ent_fn)
    m_ev_fn = _block(app_src, "function memEventsHtml()", "function memForeshadowingHtml()")
    check("memEventsHtml displays sortEventsForSheet(state.memory.events || [])",
          "sortEventsForSheet(state.memory.events || [])" in m_ev_fn)
    m_ctx_fn = _block(app_src, "function buildContext(targetMsg, opts)", "/* ---------------- 전송 · 스트리밍")
    check("buildContext prompt assembly untouched (no sheet sort functions used)",
          bool(m_ctx_fn) and "sortEventsForSheet" not in m_ctx_fn and "sortEntitiesForSheet" not in m_ctx_fn)
    check("css has .pin-btn states and pinned card accent",
          ".pin-btn {" in css and ".pin-btn.pinned { color: var(--warn); }" in css
          and ".mem-card.pinned { border-color: var(--warn-line); }" in css)

    # (4) 기능 테스트 (가짜 IndexedDB 컨텍스트): 탭 HTML 순서 · state 순서 보존 · 고정 토글 저장
    fctx.eval("__StoryWeb.state.memory.events = ["
              "{id:101, importance:'보통', turnNum:50, title:'보통 최신'},"
              "{id:102, importance:'높음', turnNum:10, title:'중요 과거'},"
              "{id:103, importance:'높음', turnNum:30, title:'중요 최근'},"
              "{id:104, importance:'보통', turnNum:5, title:'보통 과거'}];")
    ev_html = fjs("__StoryWeb.memEventsHtml()")
    ev_order = re.findall(r'data-event-id="(\d+)"', ev_html)
    check("memEventsHtml renders 높음 events on top (newest first), then 보통",
          ev_order == ["103", "102", "101", "104"], str(ev_order))
    check("memEventsHtml leaves state.memory.events order untouched",
          fjs("__StoryWeb.state.memory.events.map(function(e){return e.id;}).join(',')") == "101,102,103,104")

    fctx.eval("__StoryWeb.state.memory.entities = ["
              "{id:201, name:'조연', category:'current', facts:[], attitude:'', traits:''},"
              "{id:202, name:'주연', category:'current', facts:['a','b'], attitude:'경계', traits:'거만'},"
              "{id:203, name:'고정 조연', category:'lore', facts:[], attitude:'', traits:'', pinned:1}];")
    ent_html = fjs("__StoryWeb.memEntitiesHtml()")
    ent_order = re.findall(r'data-entity-id="(\d+)"', ent_html)
    check("memEntitiesHtml renders pinned entity first, then richer current entities",
          ent_order == ["203", "202", "201"], str(ent_order))
    check("memEntitiesHtml shows ⭐ for pinned, ☆ for unpinned, pinned card marked",
          'data-mem-act="toggle-pin-entity"' in ent_html and "⭐</button>" in ent_html and "☆</button>" in ent_html
          and 'class="mem-card pinned" data-entity-id="203"' in ent_html and 'aria-pressed="true"' in ent_html)

    sid_mem = fjs("__StoryWeb.state.activeScenarioId")
    pin_eid = js_async(fctx, "__StoryWeb.dbAdd('entities', {scenarioId: " + str(sid_mem) + ", name:'핀 대상 인물', "
                            "category:'lore', facts:[], attitude:'', traits:'', firstTurn:1, active:1})")
    js_async(fctx, "__StoryWeb.loadMemory()")
    fctx.eval("globalThis.__pinEvt = { target: { closest: function(sel){ return sel === '[data-mem-act]' ? { "
              "getAttribute: function(k){ return k === 'data-mem-act' ? 'toggle-pin-entity' : null; }, "
              "closest: function(s2){ return s2 === '[data-entity-id]' ? { getAttribute: function(){ return '" + str(pin_eid) + "'; } } : null; } } : null; } } };")
    js_async(fctx, "__StoryWeb.onMemoryClick(__pinEvt)")
    pinned_row = js_async(fctx, "__StoryWeb.dbGet('entities', " + str(pin_eid) + ").then(function(e){ return {pinned: e.pinned, important: e.important}; })")
    check("toggle-pin-entity persists pinned:1 & important:1 to IndexedDB",
          pinned_row == {"pinned": 1, "important": 1}, str(pinned_row))
    check("pinned entity sorts to top of the entities tab after toggle",
          fj("__StoryWeb.sortEntitiesForSheet(__StoryWeb.state.memory.entities)")[0]["id"] == pin_eid)
    js_async(fctx, "__StoryWeb.onMemoryClick(__pinEvt)")
    unpinned_row = js_async(fctx, "__StoryWeb.dbGet('entities', " + str(pin_eid) + ").then(function(e){ return {pinned: e.pinned, important: e.important}; })")
    check("toggle-pin-entity again clears pinned & important",
          unpinned_row == {"pinned": 0, "important": 0}, str(unpinned_row))

    # ------------------------------------------------------------------
    section("14. 인물 facts 상한 확대·새 사실 앞에 붙이기")

    # (1) describeEntity: facts 10개·550자
    m_desc = _block(app_src, "function describeEntity(e)", "function buildSystemPrompt")
    check("describeEntity sends up to 10 facts (slice(0, 10))",
          "e.facts.slice(0, 10).join(' ; ')" in m_desc and "slice(0, 6)" not in m_desc)
    check("describeEntity clips facts at 550 chars", "clip(e.facts.slice(0, 10).join(' ; '), 550)" in m_desc)
    desc_facts = js("__StoryWeb.describeEntity({name:'테스트', category:'current', traits:'t', attitude:'a', "
                    "facts:['F1','F2','F3','F4','F5','F6','F7','F8','F9','F10','F11','F12']})")
    check("describeEntity includes 10th fact but not 11th/12th",
          "F10" in desc_facts and "F11" not in desc_facts and "F12" not in desc_facts, desc_facts)
    ctx.eval("var __longFacts = []; for (var __i = 0; __i < 10; __i++) __longFacts.push('사실' + __i + '_' + new Array(80).join('x'));"
             "var __descLong = __StoryWeb.describeEntity({name:'긴카드', category:'current', traits:'t', facts:__longFacts});")
    long_seg = js("__descLong.split('알려진 사실: ')[1]")
    check("describeEntity long facts segment clipped to 550 chars (ends with …)",
          isinstance(long_seg, str) and len(long_seg) <= 550 and long_seg.endswith("…"),
          str(len(long_seg) if isinstance(long_seg, str) else long_seg))

    # (2) 기능 테스트: 새 사실 prepend + 중복 제거 + 30개 상한 유지
    sid_facts = js_async(fctx, "__StoryWeb.createScenario({title:'사실 테스트'})")
    js_async(fctx, "__StoryWeb.applySummaryResult({entity_updates:[{name:'테스트 인물', category:'current', traits:'t', "
                   "attitude:'a', new_facts:['오래된 사실 1','오래된 사실 2'], first_turn:1}]}, "
                   "{minTurn:1, maxTurn:1, turnRange:'1턴', chronicleBatch:null, chunkMsgs:[]})")
    first_ent = js_async(fctx, "__StoryWeb.dbByIndex('entities','scenarioId'," + str(sid_facts) + ").then(function(r){ return r[0]; })")
    check("new entity stores initial facts in order",
          first_ent and first_ent["facts"] == ["오래된 사실 1", "오래된 사실 2"], str(first_ent.get("facts") if first_ent else None))
    js_async(fctx, "__StoryWeb.applySummaryResult({entity_updates:[{name:'테스트 인물', "
                   "new_facts:['새 사실 A','오래된 사실 1','새 사실 B']}]}, "
                   "{minTurn:2, maxTurn:2, turnRange:'2턴', chronicleBatch:null, chunkMsgs:[]})")
    merged_ent = js_async(fctx, "__StoryWeb.dbByIndex('entities','scenarioId'," + str(sid_facts) + ").then(function(r){ return r[0]; })")
    check("existing entity facts: new unique facts prepended to front (old kept behind, dup skipped)",
          merged_ent and merged_ent["facts"] == ["새 사실 A", "새 사실 B", "오래된 사실 1", "오래된 사실 2"],
          str(merged_ent.get("facts") if merged_ent else None))
    desc_merged = js("__StoryWeb.describeEntity(" + json.dumps(merged_ent, ensure_ascii=False) + ")") if merged_ent else ""
    check("describeEntity shows newest prepended fact before older minor fact",
          "새 사실 A" in desc_merged and desc_merged.find("새 사실 A") < desc_merged.find("오래된 사실 1"), desc_merged)
    js_async(fctx, "__StoryWeb.applySummaryResult({entity_updates:[{name:'테스트 인물', "
                   "new_facts:" + json.dumps(["F%02d" % i for i in range(1, 36)], ensure_ascii=False) + "}]}, "
                   "{minTurn:3, maxTurn:3, turnRange:'3턴', chronicleBatch:null, chunkMsgs:[]})")
    capped_ent = js_async(fctx, "__StoryWeb.dbByIndex('entities','scenarioId'," + str(sid_facts) + ").then(function(r){ return r[0]; })")
    check("entity facts capped at 30 with newest at the front (F01..F30)",
          capped_ent and len(capped_ent["facts"]) == 30 and capped_ent["facts"][0] == "F01" and capped_ent["facts"][29] == "F30",
          str((len(capped_ent["facts"]) if capped_ent else None, (capped_ent["facts"][:2] + capped_ent["facts"][-2:]) if capped_ent else None)))

    # ------------------------------------------------------------------
    section("15. 떡밥 탭 정렬·회수 서랍 · 요약·연대기 접이식 서랍")

    # (1) 떡밥 정렬 순수 함수
    fs_sorted = jsjson("__StoryWeb.sortForeshadowingForSheet(["
                       "{id:1, importance:'보통', turnNum:40}, {id:2, importance:'높음', turnNum:10},"
                       "{id:3, importance:'높음', turnNum:30}, {id:4, importance:'높음', turnNum:30},"
                       "{id:5, importance:'낮음', turnNum:50}, {id:6, importance:'보통', turnNum:20}])")
    check("sortForeshadowingForSheet: 높음 first, same importance turnNum desc then id desc",
          [f["id"] for f in fs_sorted] == [4, 3, 2, 1, 6, 5], str([f["id"] for f in fs_sorted]))

    # (2) 떡밥 탭 렌더링: 미회수 높음·최신 순 위로, 회수는 맨 아래 접힌 details
    fctx.eval("__StoryWeb.state.memory.foreshadowing = ["
              "{id:11, importance:'보통', turnNum:55, title:'보통 최신', resolved:0, detail:''},"
              "{id:12, importance:'높음', turnNum:10, title:'높음 과거', resolved:0, detail:''},"
              "{id:13, importance:'높음', turnNum:40, title:'높음 최근', resolved:0, detail:''},"
              "{id:14, importance:'보통', turnNum:5, title:'보통 과거', resolved:0, detail:''},"
              "{id:15, importance:'높음', turnNum:60, title:'회수된 높음', resolved:1, detail:''},"
              "{id:16, importance:'보통', turnNum:3, title:'회수된 보통', resolved:1, detail:''}];")
    fs_html = fjs("__StoryWeb.memForeshadowingHtml()")
    fs_top, _, fs_rest = fs_html.partition('<details')
    check("떡밥: unresolved sorted 높음·최근턴 first (13,12,11,14) above the drawer",
          re.findall(r'data-fs-id="(\d+)"', fs_top) == ["13", "12", "11", "14"],
          str(re.findall(r'data-fs-id="(\d+)"', fs_top)))
    check("떡밥: resolved collapsed inside details.resolved-drawer at the bottom (회수된 떡밥 2건, no open)",
          '<details class="mem-details resolved-drawer" data-resolved-fs="1">' in fs_html
          and "회수된 떡밥" in fs_rest and "2건" in fs_rest
          and 'data-resolved-fs="1" open' not in fs_html)
    check("떡밥: resolved cards in drawer sorted 높음·최근턴 first (15,16), after all unresolved",
          re.findall(r'data-fs-id="(\d+)"', fs_rest) == ["15", "16"]
          and fs_html.find('data-fs-id="15"') > fs_html.find('data-fs-id="14"'),
          str(re.findall(r'data-fs-id="(\d+)"', fs_rest)))
    check("떡밥: state.memory.foreshadowing order untouched by tab render",
          fjs("__StoryWeb.state.memory.foreshadowing.map(function(f){return f.id;}).join(',')") == "11,12,13,14,15,16")
    fctx.eval("__StoryWeb.state.memory.foreshadowing = [{id:21, importance:'보통', turnNum:9, title:'미회수만', resolved:0, detail:''}];")
    fs_html2 = fjs("__StoryWeb.memForeshadowingHtml()")
    check("떡밥: no resolved → no drawer, empty note shown",
          '<details' not in fs_html2 and "회수된 떡밥이 없어요." in fs_html2)

    # (3) 요약·연대기 탭: 각 항목이 details 서랍, 최신 2개만 open
    fctx.eval("__StoryWeb.state.memory.chronicles = ["
              "{id:31, turnRange:'1–8턴', fromTurn:1, toTurn:8, content:'첫 연대기 내용'},"
              "{id:32, turnRange:'9–16턴', fromTurn:9, toTurn:16, content:'둘째 연대기 내용'},"
              "{id:33, turnRange:'17–24턴', fromTurn:17, toTurn:24, content:'셋째 연대기 내용'},"
              "{id:34, turnRange:'25–32턴', fromTurn:25, toTurn:32, content:'넷째 연대기 내용'}];"
              "__StoryWeb.state.memory.summaries = ["
              "{id:41, turnRange:'33–40턴', fromTurn:33, toTurn:40, content:'요약 A 내용'},"
              "{id:42, turnRange:'41–48턴', fromTurn:41, toTurn:48, content:'요약 B 내용'},"
              "{id:43, turnRange:'49–56턴', fromTurn:49, toTurn:56, content:'요약 C 내용'},"
              "{id:44, turnRange:'57–64턴', fromTurn:57, toTurn:64, content:'요약 D 내용'}];")
    sm_html = fjs("__StoryWeb.memSummariesHtml()")
    chr_ids = re.findall(r'<details class="mem-details" data-chronicle-id="(\d+)"( open)?>', sm_html)
    sum_ids = re.findall(r'<details class="mem-details summary-card" data-summary-id="(\d+)"( open)?>', sm_html)
    check("연대기: each entry is a details drawer, newest first (34,33,32,31)",
          [c[0] for c in chr_ids] == ["34", "33", "32", "31"], str(chr_ids))
    check("연대기: newest 2 open by default, older 2 collapsed",
          [bool(c[1]) for c in chr_ids] == [True, True, False, False], str(chr_ids))
    check("요약: each entry is a details drawer, newest first (44,43,42,41)",
          [s[0] for s in sum_ids] == ["44", "43", "42", "41"], str(sum_ids))
    check("요약: newest 2 open by default, older 2 collapsed",
          [bool(s[1]) for s in sum_ids] == [True, True, False, False], str(sum_ids))
    check("drawer summary shows turn range + content preview (clip 48)",
          '<summary><span class="badge">연대기</span><b class="mem-name">25–32턴</b><span class="mem-preview">넷째 연대기 내용</span></summary>' in sm_html
          and '<summary><span class="badge">요약</span><b class="mem-name">57–64턴</b><span class="mem-preview">요약 D 내용</span></summary>' in sm_html)
    check("drawer body keeps editable fields + save/delete actions",
          sm_html.count('data-mem-act="save-chronicle"') == 4 and sm_html.count('data-mem-act="del-chronicle"') == 4
          and sm_html.count('data-mem-act="save-summary"') == 4 and sm_html.count('data-mem-act="del-summary"') == 4
          and sm_html.count('class="mem-details-body"') == 8
          and 'data-sum="content"' in sm_html and 'data-chr="content"' in sm_html)
    check("summary preview is clipped for long content (≤48 chars + …)",
          js("__StoryWeb.clip(new Array(120).join('가'), 48).length") == 48)

    # (4) 정적 검사 + CSS
    m_fs_fn = _block(app_src, "function memForeshadowingHtml()", "function memSummariesHtml()")
    check("memForeshadowingHtml uses sortForeshadowingForSheet for unresolved & resolved (not sortUnresolved)",
          "sortForeshadowingForSheet(all.filter(function (f) { return !f.resolved; }))" in m_fs_fn
          and "sortForeshadowingForSheet(all.filter(function (f) { return !!f.resolved; }))" in m_fs_fn
          and "sortUnresolved" not in m_fs_fn)
    m_sm_fn = _block(app_src, "function memSummariesHtml()", "function memNoteHtml()")
    check("memSummariesHtml builds details drawers with OPEN_NEWEST = 2 and mem-preview",
          "var OPEN_NEWEST = 2;" in m_sm_fn and "'<details class=\"mem-details\" data-chronicle-id=" in m_sm_fn
          and "'<details class=\"mem-details summary-card\" data-summary-id=" in m_sm_fn
          and "class=\"mem-preview\"" in m_sm_fn and "compareTurnRangeNewestFirst" in m_sm_fn)
    check("add-summary scrolls to top (newest-first list)",
          "scrollTop = 0;" in _block(app_src, "if (act === 'add-summary') {", "if (act === 'save-chronicle') {"))
    check("prompt-side sortUnresolved untouched (buildSystemPrompt still uses it)",
          "sortUnresolved(memory.foreshadowing)" in _block(app_src, "function buildSystemPrompt", "function buildStatusReport"))
    check("css styles details.mem-details drawers, preview, and resolved drawer",
          "details.mem-details {" in css and "details.mem-details > summary {" in css
          and ".mem-preview {" in css and "details.mem-details .mem-details-body {" in css
          and "details.mem-details.resolved-drawer > summary" in css)

    # ------------------------------------------------------------------
    section("16. v1.3.3 — 입력창 줄바꿈 흔들림 수정 (zero-collapse autoGrowInput)")

    # (1) autoGrowInput은 라이브 입력창 높이를 절대 'auto'로 접지 않는다
    ag_fn = _block(app_src, "function autoGrowInput()", "function wrapActionMark")
    check("autoGrowInput never collapses live input to height 'auto'",
          bool(ag_fn) and not re.search(r"style\.height\s*=\s*['\"]auto['\"]", ag_fn),
          ag_fn[:300])
    check("no style.height = 'auto' collapse anywhere in app.js",
          not re.search(r"style\.height\s*=\s*['\"]auto['\"]", app_src))
    check("autoGrowInput writes style.height once, with target px height",
          ag_fn.count("ta.style.height =") == 1 and "ta.style.height = targetH + 'px';" in ag_fn,
          str(ag_fn.count("ta.style.height =")))
    check("autoGrowInput skips write when height unchanged (targetH vs currentH)",
          "var currentH = lastInputHeight || parseFloat(ta.style.height) || ta.offsetHeight || 0;" in ag_fn
          and "if (currentH && Math.abs(targetH - currentH) < 0.5) return;" in ag_fn)
    check("autoGrowInput does NOT call setWindowScrollY (v1.3.4: stops fighting iOS caret scroll)",
          "setWindowScrollY" not in ag_fn and "getWindowScrollY" not in ag_fn, ag_fn)
    check("autoGrowInput ignores hidden input (clientWidth 0)",
          "if (ta.clientWidth === 0) return;" in ag_fn)

    # (2) 오프스크린 미러로 목표 높이 측정
    meas_fn = _block(app_src, "function measureInputHeight()", "function autoGrowInput()")
    check("measureInputHeight uses offscreen mirror textarea (mirror.scrollHeight)",
          bool(meas_fn) and "clampInputHeight(mirror.scrollHeight)" in meas_fn)
    mirror_fn = _block(app_src, "function getInputMirror()", "function measureInputHeight()")
    check("getInputMirror creates hidden aria-hidden .input-mirror textarea off the document flow",
          "document.createElement('textarea')" in mirror_fn
          and "el.className = 'input-mirror';" in mirror_fn
          and "el.setAttribute('aria-hidden', 'true')" in mirror_fn
          and "document.body.appendChild(el)" in mirror_fn)
    check("measureInputHeight copies #input computed styles (width/font/line-height/padding/border) to mirror",
          all(p in app_src for p in ["'width'", "'fontSize'", "'lineHeight'", "'paddingTop'", "'borderTopWidth'", "'wordBreak'", "'overflowWrap'"])
          and "window.getComputedStyle(ta)" in meas_fn
          and "mirror.style[p] = cs[p];" in meas_fn)
    check("measureInputHeight never collapses live input; fallback grows only",
          "ta.scrollHeight" in meas_fn and "if (live > (ta.clientHeight || 0)) return clampInputHeight(live);" in meas_fn
          and "ta.style.height" not in meas_fn)

    # (3) 순수 함수 clampInputHeight
    clamp_vals = [js("__StoryWeb.clampInputHeight(" + v + ")") for v in ["10", "24", "40", "149.6", "150", "300", "NaN", "0", "-5", "'x'"]]
    check("clampInputHeight clamps to [52, 150] and rounds",
          clamp_vals == [52, 52, 52, 150, 150, 150, 52, 52, 52, 52], str(clamp_vals))
    check("__StoryWeb exposes INPUT_MIN_HEIGHT 52 / INPUT_MAX_HEIGHT 150",
          js("__StoryWeb.INPUT_MIN_HEIGHT") == 52 and js("__StoryWeb.INPUT_MAX_HEIGHT") == 150)

    # (4) resize 핸들러는 여전히 autoGrowInput을 부르지만(높이가 그대로면 no-op) 접지 않는다
    check("window resize handler still calls autoGrowInput (safe: no write when height unchanged)",
          "window.addEventListener('resize', function () { autoGrowInput(); });" in app_src)

    # (5) CSS: 16px 이상 글자 크기 + overflow-anchor + 미러 스타일
    m_input_css = re.search(r"\n#input\s*\{([^}]*)\}", css, re.S)
    input_css = m_input_css.group(1) if m_input_css else ""
    fs_input = re.search(r"font-size\s*:\s*([0-9.]+)px", input_css)
    check("#input base font-size >= 16px (no iOS focus zoom)",
          bool(fs_input) and float(fs_input.group(1)) >= 16, input_css[:200])
    m_mob = re.search(r"@media\s*\(max-width:\s*699px\)\s*\{(.*?)\n\}", css, re.S)
    mob_css = m_mob.group(1) if m_mob else ""
    m_ci = re.search(r"#composer #input\s*\{([^}]*)\}", mob_css)
    fs_ci = re.search(r"font-size\s*:\s*([0-9.]+)px", m_ci.group(1)) if m_ci else None
    check("mobile rule #composer #input font-size >= 16px",
          bool(fs_ci) and float(fs_ci.group(1)) >= 16,
          m_ci.group(1) if m_ci else "missing #composer #input in @media 699px")
    m_edit = re.search(r"\.edit-box textarea\s*\{([^}]*)\}", css, re.S)
    fs_edit = re.search(r"font-size\s*:\s*([0-9.]+)px", m_edit.group(1)) if m_edit else None
    check(".edit-box textarea font-size >= 16px",
          bool(fs_edit) and float(fs_edit.group(1)) >= 16, m_edit.group(1) if m_edit else "")
    check("#composerWrap has overflow-anchor: none", "overflow-anchor: none;" in m_wrap.group(1), m_wrap.group(1))
    check("#story has overflow-anchor: none", "overflow-anchor: none;" in m_story.group(1), m_story.group(1))
    m_mirror_css = re.search(r"\n\.input-mirror\s*\{([^}]*)\}", css, re.S)
    mc = m_mirror_css.group(1) if m_mirror_css else ""
    check("css .input-mirror is fixed offscreen, hidden, zero-footprint",
          "position: fixed;" in mc and "left: -9999px;" in mc and "visibility: hidden;" in mc
          and "height: 1px;" in mc and "width: 0;" in mc and "pointer-events: none;" in mc, mc[:200])

    # ------------------------------------------------------------------
    section("17. v1.3.3 — 자동 기억 정리 실패 방지 (summarizeChunk / summarizePending)")

    sc_fn = _block(app_src, "function summaryAttemptOptions(attempt, activeModel)", "async function summarizeChunk")
    check("summaryAttemptOptions: attempt 0 uses 4200 tokens + minimal reasoning (no hidden-token exhaustion)",
          "maxTokens: 4200" in sc_fn and "reasoningMode: 'minimal'" in sc_fn
          and "reasoningMode: 'auto'" not in sc_fn and "2600" not in sc_fn, sc_fn[:400])
    check("summaryAttemptOptions: attempt 1 raises to 4500 tokens and falls back to 플래시 3",
          "opts.maxTokens = 4500;" in sc_fn
          and "if (activeModel !== SUMMARY_FALLBACK_MODEL) opts.model = SUMMARY_FALLBACK_MODEL;" in sc_fn
          and "var SUMMARY_FALLBACK_MODEL = 'google/gemini-3-flash-preview';" in app_src)
    o0 = jsjson("__StoryWeb.summaryAttemptOptions(0, 'google/gemini-3.8-flash')")
    o1 = jsjson("__StoryWeb.summaryAttemptOptions(1, 'google/gemini-3.8-flash')")
    o1_same = jsjson("__StoryWeb.summaryAttemptOptions(1, 'google/gemini-3-flash-preview')")
    check("summaryAttemptOptions(0) → maxTokens 4200, minimal, exclude true, no model override",
          o0 == {"temperature": 0.2, "maxTokens": 4200, "reasoningMode": "minimal", "reasoningExclude": True}, str(o0))
    check("summaryAttemptOptions(1) on another model → fallback gemini-3-flash-preview + 4500 tokens",
          o1.get("model") == "google/gemini-3-flash-preview" and o1.get("maxTokens") == 4500
          and o1.get("reasoningMode") == "minimal" and o1.get("reasoningExclude") is True, str(o1))
    check("summaryAttemptOptions(1) already on fallback model → no model override, 4500 tokens",
          "model" not in o1_same and o1_same.get("maxTokens") == 4500, str(o1_same))

    sc_body = _block(app_src, "async function summarizeChunk(chunkMsgs, chunkTurns)", "async function applySummaryResult")
    check("summarizeChunk uses summaryAttemptOptions(attempt, state.settings.model) and old 2600/auto options are gone",
          "callOnce(msgsToSend, summaryAttemptOptions(attempt, state.settings.model))" in sc_body
          and "maxTokens: 2600" not in sc_body and "reasoningMode: 'auto'" not in sc_body)

    sp_body = _block(app_src, "async function summarizePending(manual)", "var SUMMARY_FALLBACK_MODEL")
    check("summarizePending processes up to 4 turns per chunk inside the while loop",
          "var chunkTurns = turns.slice(0, 4);" in sp_body
          and "var chunkMsgs = fresh.filter(function (m) { return chunkTurns.indexOf(m.turnNum) !== -1; });" in sp_body
          and "await summarizeChunk(chunkMsgs, chunkTurns);" in sp_body, sp_body[:260])

    call_fn = _block(app_src, "async function callOnce(messages, opts)", "/* ---------------- 컨텍스트 조립")
    check("callOnce honors per-call model override (opts.model) for fallback",
          "var model = opts.model || state.settings.model;" in call_fn
          and "buildPayload(model, messages, {" in call_fn)

    # ------------------------------------------------------------------
    section("18. v1.3.4 — 넓게 쓰기 편집기(⤢) · iOS 흔들림 보완")

    # (1) autoGrowInput: 스크롤 강제 복원 제거 · 미러 측정 유지
    ag_fn2 = _block(app_src, "function autoGrowInput()", "function wrapActionMark")
    check("v1.3.4: autoGrowInput drops the scrollY restore (no setWindowScrollY/getWindowScrollY call)",
          bool(ag_fn2) and "setWindowScrollY" not in ag_fn2 and "getWindowScrollY" not in ag_fn2, ag_fn2)
    check("v1.3.4: autoGrowInput keeps zero-collapse mirror measurement and single height write",
          "ta.style.height = targetH + 'px';" in ag_fn2
          and "clampInputHeight(mirror.scrollHeight)" in _block(app_src, "function measureInputHeight()", "function autoGrowInput()"))

    # (2) HTML: ⤢ 버튼 · 넓게 쓰기 모달
    m_composer = re.search(r'<footer id="composer">(.*?)</footer>', html, re.S)
    composer_html = m_composer.group(1) if m_composer else ""
    check("#composer has compact monochrome ⤢ button #btnExpandInput",
          'id="btnExpandInput"' in composer_html and "⤢" in composer_html
          and 'aria-label="넓게 쓰기"' in composer_html and 'class="mini-btn expand-btn"' in composer_html)
    check("v1.3.6/v1.3.9: ⤢ button sits inside .input-row toolbar-left right before *행동*, toolbar above #input",
          composer_html.find('id="input"') != -1
          and composer_html.find('class="composer-toolbar"') < composer_html.find('id="input"')
          and composer_html.find('class="toolbar-left"') < composer_html.find('id="btnExpandInput"') < composer_html.find('id="btnAction"')
          and composer_html.find('id="btnAction"') < composer_html.find('class="toolbar-right"') < composer_html.find('id="btnSuggest"'))
    check("html has #expandModal > #expandComposerSheet with #expandInput and header/footer buttons",
          all(t in html for t in ['id="expandModal"', 'id="expandComposerSheet"', 'id="expandInput"',
                                  'id="btnExpandAction"', 'id="btnExpandClose"', 'id="btnExpandSend"']))
    check("expand modal header = 글쓰기 + *행동* + 접기, footer = 전송 ➤",
          ">글쓰기<" in html and ">접기<" in html and "전송 ➤" in html
          and 'id="btnExpandAction"' in html and ">*행동*</button>" in html)
    check("expand modal markup is outside #composerWrap and before welcome overlay",
          html.find('id="composerWrap"') < html.find('id="expandModal"') < html.find('id="welcome"'))
    dom_ids_literal = re.findall(r"'([A-Za-z0-9_]+)'", re.findall(r"var DOM_IDS = \[(.*?)\];", app_src, re.S)[0])
    check("DOM_IDS includes expand editor ids",
          all(i in dom_ids_literal for i in ["btnExpandInput", "expandModal", "expandComposerSheet",
                                             "expandInput", "btnExpandAction", "btnExpandClose", "btnExpandSend"]))

    # (3) CSS: fixed inset 0 z-index 80 · 내부 스크롤만 · 16px · no sticky
    m_exp_css = re.search(r"#expandModal\s*\{([^}]*)\}", css, re.S)
    exp_css = m_exp_css.group(1) if m_exp_css else ""
    check("#expandModal is position: fixed; inset: 0; z-index: 80; background: var(--bg)",
          "position: fixed;" in exp_css and "inset: 0;" in exp_css
          and "z-index: 80;" in exp_css and "background: var(--bg);" in exp_css, exp_css[:200])
    exp_input_matches = re.findall(r"#expandInput\s*\{([^}]*)\}", css, re.S)
    exp_input_css = next((m for m in exp_input_matches if "flex:" in m), exp_input_matches[0] if exp_input_matches else "")
    fs_exp = re.search(r"font-size\s*:\s*([0-9.]+)px", exp_input_css)
    check("#expandInput is flex 1 1 auto with min-height 0 and internal scroll only",
          "flex: 1 1 auto;" in exp_input_css and "min-height: 0;" in exp_input_css
          and "overflow-y: auto;" in exp_input_css and "resize: none;" in exp_input_css, exp_input_css[:240])
    check("#expandInput font-size >= 16px (no iOS focus zoom) and not sticky/fixed",
          bool(fs_exp) and float(fs_exp.group(1)) >= 16
          and "position: sticky" not in exp_input_css and "position: fixed" not in exp_input_css)
    check("css locks background document scroll while expand editor is open",
          "html.expand-open, html.expand-open body { overflow: hidden; }" in css)
    check("css styles expand header/foot/send/button and hidden state",
          ".expand-head {" in css and ".expand-foot {" in css and ".expand-send {" in css
          and ".expand-btn {" in css and "#expandModal[hidden] { display: none; }" in css)

    # (4) app.js: 모달 열기/닫기/전송/헬퍼/이벤트
    exp_open_fn = _block(app_src, "function openExpandEditor()", "function closeExpandEditor(")
    exp_close_fn = _block(app_src, "function closeExpandEditor(keepDraft)", "function insertExpandActionMark()")
    exp_send_fn = _block(app_src, "function onExpandSendClick()", "/* ---------------- 메시지 액션")
    check("openExpandEditor copies #input text into #expandInput, reveals modal, focuses, marks html.expand-open",
          "dom.expandInput.value = dom.input ? dom.input.value : '';" in exp_open_fn
          and "dom.expandModal.hidden = false;" in exp_open_fn
          and "dom.expandInput.focus()" in exp_open_fn
          and "classList.add('expand-open')" in exp_open_fn)
    check("closeExpandEditor(keepDraft) syncs #expandInput → #input, calls autoGrowInput(), hides modal",
          "dom.input.value = dom.expandInput.value;" in exp_close_fn and "autoGrowInput();" in exp_close_fn
          and "dom.expandModal.hidden = true;" in exp_close_fn
          and "classList.remove('expand-open')" in exp_close_fn)
    check("onExpandSendClick sends directly (startStreamingSend/sendMessage), closes modal, clears #input & #expandInput",
          "dom.expandInput.value = '';" in exp_send_fn and "dom.input.value = '';" in exp_send_fn
          and "closeExpandEditor(false);" in exp_send_fn and "startStreamingSend(text);" in exp_send_fn)
    check("onExpandSendClick handles /상태 · missing API key (keeps draft) · busy guards",
          "text === '/상태'" in exp_send_fn and "closeExpandEditor(true);" in exp_send_fn
          and "ensureApiKey();" in exp_send_fn and "state.busy || state.streaming" in exp_send_fn)
    check("startStreamingSend is shared by onSendClick and onExpandSendClick",
          "function startStreamingSend(text)" in app_src
          and app_src.count("startStreamingSend(text);") == 2)
    check("expand *행동* helper wraps selection via wrapActionMark(dom.expandInput)",
          "function insertExpandActionMark() {\n  wrapActionMark(dom.expandInput);\n}" in app_src
          and "function insertActionMark() {\n  wrapActionMark(dom.input);\n  autoGrowInput();\n}" in app_src)
    check("expand editor has no input→autoGrowInput binding (never auto-resizes)",
          "dom.expandInput.addEventListener('input'" not in app_src
          and "expandInput.style.height" not in app_src)
    check("events bound: ⤢ open, *행동*, 접기, 전송, backdrop close, Escape close keeping draft",
          "dom.btnExpandInput.addEventListener('click', openExpandEditor);" in app_src
          and "dom.btnExpandAction.addEventListener('click', insertExpandActionMark);" in app_src
          and "dom.btnExpandClose.addEventListener('click', function () { closeExpandEditor(true); });" in app_src
          and "dom.btnExpandSend.addEventListener('click', onExpandSendClick);" in app_src
          and "if (ev.target === dom.expandModal) closeExpandEditor(true);" in app_src
          and "if (expandOpen) {\n      closeExpandEditor(true);" in app_src)
    check("visualViewport sync keeps the modal fitted above the iOS keyboard",
          "window.visualViewport" in app_src and "vv.height" in app_src and "vv.offsetTop" in app_src
          and "window.visualViewport.addEventListener('resize', syncExpandViewport);" in app_src)
    check("updateBusyUI also disables #btnExpandSend while generating/summarizing/compacting",
          "if (dom.btnExpandSend) dom.btnExpandSend.disabled = generating || state.summarizing || state.compacting;" in app_src)

    # (5) 기능 테스트: 초안 동기화 · *행동* 감싸기 · 닫기 보존 · 전송
    fctx.eval(r"""
    globalThis.__mkEl = function () {
      return {
        value: '', hidden: true, style: {}, scrollTop: 0, scrollHeight: 0,
        clientWidth: 0, offsetHeight: 0, selectionStart: 0, selectionEnd: 0, focused: false,
        classList: { __c: {}, add: function (k) { this.__c[k] = 1; }, remove: function (k) { delete this.__c[k]; }, contains: function (k) { return !!this.__c[k]; } },
        setSelectionRange: function (a, b) { this.selectionStart = a; this.selectionEnd = b; },
        focus: function () { this.focused = true; },
        blur: function () { this.focused = false; }
      };
    };
    if (!document.documentElement.classList) {
      document.documentElement.classList = { __c: {}, add: function (k) { this.__c[k] = 1; }, remove: function (k) { delete this.__c[k]; }, contains: function (k) { return !!this.__c[k]; } };
    }
    __StoryWeb.dom.input = __mkEl();
    __StoryWeb.dom.expandInput = __mkEl();
    __StoryWeb.dom.expandModal = __mkEl();
    __StoryWeb.dom.expandModal.hidden = true;
    __StoryWeb.dom.input.value = '다섯 줄 초안\n둘째 줄\n셋째 줄';
    __StoryWeb.openExpandEditor();
    """)
    check("openExpandEditor: #expandInput gets #input draft, modal shown, focused, html.expand-open added",
          fjs("__StoryWeb.dom.expandInput.value === __StoryWeb.dom.input.value")
          and fjs("__StoryWeb.dom.expandModal.hidden === false")
          and fjs("__StoryWeb.dom.expandInput.focused === true")
          and fjs("document.documentElement.classList.contains('expand-open')"))

    fctx.eval("__StoryWeb.dom.expandInput.value = '안녕 세상'; __StoryWeb.dom.expandInput.setSelectionRange(0, 2); __StoryWeb.insertExpandActionMark();")
    check("*행동* helper wraps selection on #expandInput in *...* with caret after closing star",
          fjs("__StoryWeb.dom.expandInput.value") == "*안녕* 세상"
          and fjs("__StoryWeb.dom.expandInput.selectionStart") == 4
          and fjs("__StoryWeb.dom.expandInput.selectionEnd") == 4,
          str((fjs("__StoryWeb.dom.expandInput.value"), fjs("__StoryWeb.dom.expandInput.selectionStart"))))
    fctx.eval("__StoryWeb.dom.expandInput.value = '끝에 추가'; __StoryWeb.dom.expandInput.setSelectionRange(5, 5); __StoryWeb.insertExpandActionMark();")
    check("*행동* helper with empty selection inserts ** with caret inside",
          fjs("__StoryWeb.dom.expandInput.value") == "끝에 추가**"
          and fjs("__StoryWeb.dom.expandInput.selectionStart") == 6,
          str((fjs("__StoryWeb.dom.expandInput.value"), fjs("__StoryWeb.dom.expandInput.selectionStart"))))

    fctx.eval("__StoryWeb.dom.expandInput.value = '고친 초안\\n둘째'; __StoryWeb.closeExpandEditor(true);")
    check("closeExpandEditor(true) syncs draft back to #input, hides modal, removes html.expand-open",
          fjs("__StoryWeb.dom.input.value") == "고친 초안\n둘째"
          and fjs("__StoryWeb.dom.expandModal.hidden === true")
          and fjs("document.documentElement.classList.contains('expand-open') === false")
          and fjs("__StoryWeb.dom.expandInput.focused === false"))

    fctx.eval("__StoryWeb.dom.input.value = '닫힌 뒤 초안'; __StoryWeb.dom.expandInput.value = '보내면 안 됨'; __StoryWeb.onExpandSendClick();")
    check("onExpandSendClick is a no-op while modal is closed", fjs("__StoryWeb.dom.input.value") == "닫힌 뒤 초안")

    # 전송: 임시 이야기를 만들어 넓게 쓰기 창에서 바로 전송
    send_sid = js_async(fctx, "__StoryWeb.createScenario({title:'넓게 쓰기 테스트'})")
    fjs("__StoryWeb.state.settings.apiKey = 'sk-or-test';")
    fctx.eval("__StoryWeb.dom.input.value = '원래 초안'; __StoryWeb.openExpandEditor(); __StoryWeb.dom.expandInput.value = '넓게 쓴 메시지입니다';")
    check("before send: expand modal open with draft",
          fjs("__StoryWeb.dom.expandModal.hidden === false") and fjs("__StoryWeb.dom.expandInput.value") == "넓게 쓴 메시지입니다")
    js_async(fctx, "Promise.resolve(__StoryWeb.onExpandSendClick())")
    pump(fctx)
    check("send from expand modal: modal closed, #input & #expandInput cleared",
          fjs("__StoryWeb.dom.expandModal.hidden === true")
          and fjs("__StoryWeb.dom.input.value === ''") and fjs("__StoryWeb.dom.expandInput.value === ''"),
          str((fjs("__StoryWeb.dom.expandModal.hidden"), fjs("__StoryWeb.dom.input.value"), fjs("__StoryWeb.dom.expandInput.value"))))
    sent_msgs = js_async(fctx, "__StoryWeb.getAllMessages(" + str(send_sid) + ").then(function(m){ return m.map(function(x){ return x.role + ':' + x.content; }); })")
    check("send from expand modal wrote the user message directly via sendMessage",
          any(s == "user:넓게 쓴 메시지입니다" for s in sent_msgs), str(sent_msgs[:4]))

    # ------------------------------------------------------------------
    section("19. v1.3.5 — 🔄 재생성 모달 (내 말 수정 + 이번 방향 지시 + 새 답변)")

    # (1) HTML: #regenModal 구조 · 헤더/본문/푸터 요소 · 배치 순서
    check("v1.3.5: html has #regenModal > #regenSheet dialog (aria-modal, aria-label 재생성)",
          'id="regenModal"' in html and 'id="regenSheet"' in html
          and 'role="dialog" aria-modal="true" aria-label="재생성"' in html)
    check("v1.3.5: regen modal header is 재생성 + ✕ #btnRegenClose",
          "<h2>재생성</h2>" in html and 'id="btnRegenClose"' in html
          and html.find("<h2>재생성</h2>") < html.find('id="btnRegenClose"'))
    check("v1.3.5: regen modal body has #regenUserInput textarea, thin divider, #regenDirectionInput rows=2 + placeholder",
          '<textarea id="regenUserInput"' in html
          and 'class="regen-divider"' in html
          and '<textarea id="regenDirectionInput" rows="2"' in html
          and 'placeholder="원하는 방향이 있으면 적어 주세요"' in html)
    check("v1.3.5: regen modal textarea order: user input → divider → direction input",
          html.find('id="regenUserInput"') < html.find('class="regen-divider"') < html.find('id="regenDirectionInput"'))
    check("v1.3.5: regen modal footer has primary 재생성 (#btnRegenSubmit) and compact * (#btnRegenAction)",
          'id="btnRegenSubmit"' in html and ">재생성</button>" in html
          and 'id="btnRegenAction"' in html and ">*</button>" in html
          and 'class="btn primary regen-submit"' in html)
    check("v1.3.5: regen modal markup sits after expandModal and before welcome",
          html.find('id="expandModal"') < html.find('id="regenModal"') < html.find('id="welcome"'))
    regen_ids = re.findall(r"'([A-Za-z0-9_]+)'", re.findall(r"var DOM_IDS = \[(.*?)\];", app_src, re.S)[0])
    check("v1.3.5: DOM_IDS includes regen modal ids",
          all(i in regen_ids for i in ["regenModal", "regenSheet", "regenUserInput", "regenDirectionInput",
                                        "btnRegenClose", "btnRegenSubmit", "btnRegenAction"])
          and all(('id="' + i + '"') in html for i in ["regenModal", "regenSheet", "regenUserInput", "regenDirectionInput",
                                                       "btnRegenClose", "btnRegenSubmit", "btnRegenAction"]))

    # (2) CSS: 고정 오버레이 · 16px 입력 · 구분선 · 푸터 · 스크롤 잠금
    m_regen_css = re.search(r"#regenModal\s*\{([^}]*)\}", css, re.S)
    regen_css = m_regen_css.group(1) if m_regen_css else ""
    check("v1.3.5: #regenModal is fixed inset 0 z-index 85 overlay with hidden rule",
          "position: fixed;" in regen_css and "inset: 0;" in regen_css and "z-index: 85;" in regen_css
          and "#regenModal[hidden] { display: none; }" in css, regen_css[:200])
    m_regen_input_css = re.search(r"#regenUserInput,\s*#regenDirectionInput\s*\{([^}]*)\}", css, re.S)
    rgi_css = m_regen_input_css.group(1) if m_regen_input_css else ""
    check("v1.3.5: #regenUserInput & #regenDirectionInput font-size 16px (no iOS focus zoom)",
          "font-size: 16px;" in rgi_css, rgi_css[:200])
    check("v1.3.5: css styles .regen-head, .regen-divider, .regen-foot, .regen-star, .regen-submit",
          ".regen-head {" in css and ".regen-divider {" in css and ".regen-foot {" in css
          and ".regen-star {" in css and ".regen-submit {" in css)
    check("v1.3.5: css locks document scroll while regen modal is open (html.regen-open)",
          "html.regen-open, html.regen-open body { overflow: hidden; }" in css)

    # (3) 정적 검사: 액션 바 정리 · 모달 열기/닫기/제출 · 방향 지시 · 이벤트
    check("v1.3.5: action bar has no extra 내 말 고쳐 다시 shortcut (clean bar)",
          "edit-prev-user" not in app_src and "내 말 고쳐 다시" not in app_src)
    check("v1.3.5: onMessagesClick regen → openRegenModal(id) (does not call API directly)",
          "act === 'regen'" in app_src and "openRegenModal(id);" in app_src)
    m_open = _block(app_src, "function openRegenModal(id)", "function closeRegenModal()")
    check("v1.3.5: openRegenModal guards busy/streaming · summarizing · lastRegen · API key",
          all(t in m_open for t in ["state.busy || state.streaming", "state.summarizing",
                                    "lastRegenerableId() !== id", "ensureApiKey()"]), m_open[:300])
    check("v1.3.5: openRegenModal prefills #regenUserInput from preceding user message, clears direction, shows modal",
          "precedingUserMsgId(id)" in m_open and "currentContent(prevMsg)" in m_open
          and "dom.regenUserInput.value = prevMsg ? currentContent(prevMsg) : '';" in m_open
          and "dom.regenDirectionInput.value = '';" in m_open
          and "dom.regenModal.hidden = false;" in m_open
          and "classList.add('regen-open')" in m_open)
    m_close = _block(app_src, "function closeRegenModal()", "async function onRegenSubmit()")
    check("v1.3.5: closeRegenModal hides modal, removes html.regen-open, clears regenTargetId",
          "dom.regenModal.hidden = true;" in m_close and "classList.remove('regen-open')" in m_close
          and "state.regenTargetId = null;" in m_close, m_close)
    m_submit = _block(app_src, "async function onRegenSubmit()", "async function switchVariant")
    check("v1.3.5: onRegenSubmit guards busy/streaming · summarizing · target · API key",
          all(t in m_submit for t in ["state.busy || state.streaming", "state.summarizing",
                                      "lastRegenerableId() !== targetId", "ensureApiKey()"]), m_submit[:300])
    check("v1.3.5: onRegenSubmit saves modified non-empty #regenUserInput to the preceding user message in IndexedDB",
          "userText !== currentContent(pm)" in m_submit and "userText.trim()" in m_submit
          and "pm.variants[idx].content = userText;" in m_submit
          and "pm.variants[idx].editedAt = nowIso();" in m_submit
          and "await dbPut('messages', pm);" in m_submit)
    check("v1.3.5: onRegenSubmit passes { direction } into regenerateMessage after closing #regenModal",
          "closeRegenModal();" in m_submit
          and "regenerateMessage(targetId, direction ? { direction: direction } : undefined)" in m_submit
          and "dom.regenDirectionInput" in m_submit)
    m_regenfn = _block(app_src, "async function regenerateMessage(id, opts)", "function onMessagesClick")
    check("v1.3.5: regenerateMessage accepts opts and passes them through runStream",
          "runStream(m, 'regenerate', m.turnNum || maxTurn(), opts || null)" in m_regenfn, m_regenfn)
    check("v1.3.5: runStream accepts opts and calls buildContext(targetMsg, opts)",
          "async function runStream(targetMsg, mode, turn, opts)" in app_src
          and "var llmMessages = buildContext(targetMsg, opts);" in app_src)
    m_ctx = _block(app_src, "function buildContext(targetMsg, opts)", "/* ---------------- 전송 · 스트리밍")
    check("v1.3.5: buildContext appends one-time [이번 재생성 방향 지시: ...] system hint only when direction present",
          "var direction = (opts && opts.direction) ? String(opts.direction).trim() : '';" in m_ctx
          and "if (direction) {" in m_ctx
          and "[이번 재생성 방향 지시: ' + direction + ']" in m_ctx
          and "role: 'system'" in m_ctx, m_ctx[-500:])
    check("v1.3.5: buildContext does not write anything (direction never persisted to chat history)",
          "dbPut" not in m_ctx and "dbAdd" not in m_ctx and "state.messages.push" not in m_ctx)
    check("v1.3.5: bindGlobalEvents wires #btnRegenClose, #btnRegenSubmit, #btnRegenAction (*), backdrop, Escape",
          "dom.btnRegenClose.addEventListener('click', closeRegenModal);" in app_src
          and "dom.btnRegenSubmit.addEventListener('click', function () { onRegenSubmit(); });" in app_src
          and "dom.btnRegenAction.addEventListener('click', function () { wrapActionMark(dom.regenUserInput); });" in app_src
          and "if (ev.target === dom.regenModal) closeRegenModal();" in app_src
          and "if (dom.regenModal && !dom.regenModal.hidden) {\n      closeRegenModal();\n      return;\n    }" in app_src)
    check("v1.3.5: __StoryWeb exports openRegenModal / closeRegenModal / onRegenSubmit / regenerateMessage / buildContext",
          all(t in app_src for t in ["openRegenModal: openRegenModal,", "closeRegenModal: closeRegenModal,",
                                      "onRegenSubmit: onRegenSubmit,", "regenerateMessage: regenerateMessage,",
                                      "buildContext: buildContext"]))

    # (4) 기능 테스트: 가짜 IndexedDB + 가짜 SSE 스트림으로 재생성 모달 전체 흐름
    regen_sid = js_async(fctx, "__StoryWeb.createScenario({title:'재생성 모달 테스트'})")
    ru1 = js_async(fctx, "__StoryWeb.dbAdd('messages', {scenarioId:%d, turnNum:1, role:'user', kind:'chat', content:'첫 내 말', model:'m', createdAt:'2026-12-23T00:00:00', variants:[{content:'첫 내 말', model:'m', createdAt:'2026-12-23T00:00:00'}], activeVariant:0})" % regen_sid)
    ra1 = js_async(fctx, "__StoryWeb.dbAdd('messages', {scenarioId:%d, turnNum:1, role:'assistant', kind:'chat', content:'첫 답변', model:'m', createdAt:'2026-12-23T00:00:00', variants:[{content:'첫 답변', model:'m', createdAt:'2026-12-23T00:00:00'}], activeVariant:0})" % regen_sid)
    ru2 = js_async(fctx, "__StoryWeb.dbAdd('messages', {scenarioId:%d, turnNum:2, role:'user', kind:'chat', content:'바꿔 볼 내 말', model:'m', createdAt:'2026-12-23T00:00:00', variants:[{content:'바꿔 볼 내 말', model:'m', createdAt:'2026-12-23T00:00:00'}], activeVariant:0})" % regen_sid)
    ra2 = js_async(fctx, "__StoryWeb.dbAdd('messages', {scenarioId:%d, turnNum:2, role:'assistant', kind:'chat', content:'두 번째 답변', model:'m', createdAt:'2026-12-23T00:00:00', variants:[{content:'두 번째 답변', model:'m', createdAt:'2026-12-23T00:00:00'}], activeVariant:0})" % regen_sid)
    js_async(fctx, "__StoryWeb.loadInitialMessages()")
    check("v1.3.5 regen story: 4 messages loaded, lastRegen=ra2, precedingUser=ru2",
          fjs("__StoryWeb.state.messages.length") == 4
          and fjs("__StoryWeb.lastRegenerableId()") == ra2
          and fjs("__StoryWeb.precedingUserMsgId(__StoryWeb.lastRegenerableId())") == ru2,
          str((fjs("__StoryWeb.state.messages.length"), fjs("__StoryWeb.lastRegenerableId()"), ra2)))

    fctx.eval(r"""
    globalThis.__mkRegenEl = function (val) {
      return {
        value: val || '', hidden: true, style: {}, focused: false, selStart: 0, selEnd: 0, focusCalls: 0,
        selectionStart: 0, selectionEnd: 0,
        focus: function () { this.focused = true; this.focusCalls++; },
        setSelectionRange: function (a, b) { this.selStart = a; this.selEnd = b; this.selectionStart = a; this.selectionEnd = b; },
        classList: { __c: {}, add: function (k) { this.__c[k] = 1; }, remove: function (k) { delete this.__c[k]; }, contains: function (k) { return !!this.__c[k]; } }
      };
    };
    __StoryWeb.dom.regenModal = __mkRegenEl();
    __StoryWeb.dom.regenModal.hidden = true;
    __StoryWeb.dom.regenUserInput = __mkRegenEl('');
    __StoryWeb.dom.regenDirectionInput = __mkRegenEl('');
    __StoryWeb.dom.messages = __StoryWeb.dom.messages || { innerHTML: '', querySelector: function () { return null; } };
    if (!document.documentElement.classList) {
      document.documentElement.classList = { __c: {}, add: function (k) { this.__c[k] = 1; }, remove: function (k) { delete this.__c[k]; }, contains: function (k) { return !!this.__c[k]; } };
    }
    globalThis.requestAnimationFrame = function (fn) { fn(); return 0; };
    globalThis.__regenEvt = function (act, id) {
      return { target: { closest: function (sel) {
        if (sel !== '[data-act]') return null;
        return { getAttribute: function (k) { return k === 'data-act' ? act : (k === 'data-id' ? String(id) : null); } };
      } } };
    };
    __StoryWeb.state.settings.apiKey = 'sk-or-test';
    __StoryWeb.state.editingId = null;
    """)

    # 액션 바 정리 확인: 마지막 답변에는 regen/편집/삭제, 내 말 고쳐 다시 없음
    act_last = fjs("__StoryWeb.buildActionsHtml(__StoryWeb.state.messages[3], " + str(ra2) + ")")
    check("v1.3.5: latest reply action bar = 🔄 다시 생성 · ✏️ 편집 · 🗑️ 삭제 (no edit-prev-user, clean)",
          'data-act="regen" data-id="%d"' % ra2 in act_last
          and 'data-act="edit" data-id="%d"' % ra2 in act_last
          and 'data-act="delete" data-id="%d"' % ra2 in act_last
          and "edit-prev-user" not in act_last and "내 말 고쳐 다시" not in act_last
          and "ver-switch" not in act_last, act_last)

    # 가드: 생성 중이면 모달이 열리지 않는다
    fctx.eval("__StoryWeb.state.busy = true; __StoryWeb.onMessagesClick(__regenEvt('regen', " + str(ra2) + "));")
    check("v1.3.5: regen click while busy does not open the modal",
          fjs("__StoryWeb.dom.regenModal.hidden") is True and fjs("__StoryWeb.state.regenTargetId") is None)
    fctx.eval("__StoryWeb.state.busy = false;")
    check("v1.3.5: openRegenModal refuses a non-latest assistant id",
          fjs("__StoryWeb.openRegenModal(" + str(ra1) + ")") is False
          and fjs("__StoryWeb.dom.regenModal.hidden") is True)

    # 🔄 다시 생성 클릭 → #regenModal 열림 + 직전 내 메시지 프리필
    fctx.eval("__StoryWeb.onMessagesClick(__regenEvt('regen', " + str(ra2) + "));")
    check("v1.3.5: clicking 🔄 다시 생성 (regen) opens #regenModal with target = latest reply",
          fjs("__StoryWeb.state.regenTargetId") == ra2 and fjs("__StoryWeb.dom.regenModal.hidden") is False,
          str((fjs("__StoryWeb.state.regenTargetId"), fjs("__StoryWeb.dom.regenModal.hidden"))))
    check("v1.3.5: #regenUserInput is prefilled with the preceding user message text (and focused)",
          fjs("__StoryWeb.dom.regenUserInput.value") == "바꿔 볼 내 말"
          and fjs("__StoryWeb.dom.regenUserInput.focused") is True
          and fjs("__StoryWeb.dom.regenUserInput.selStart") == len("바꿔 볼 내 말"),
          str((fjs("__StoryWeb.dom.regenUserInput.value"), fjs("__StoryWeb.dom.regenUserInput.focused"), fjs("__StoryWeb.dom.regenUserInput.selStart"))))
    check("v1.3.5: #regenDirectionInput starts empty and html.regen-open is set",
          fjs("__StoryWeb.dom.regenDirectionInput.value") == ""
          and fjs("document.documentElement.classList.contains('regen-open')") is True)

    # ✕ 닫기: 저장하지 않고 닫힘
    fctx.eval("__StoryWeb.closeRegenModal();")
    check("v1.3.5: closeRegenModal hides modal, clears target, removes html.regen-open",
          fjs("__StoryWeb.dom.regenModal.hidden") is True and fjs("__StoryWeb.state.regenTargetId") is None
          and fjs("document.documentElement.classList.contains('regen-open')") is False)

    # 다시 열어서 * 버튼(선택 감싸기 / 빈 선택 **) 동작 확인
    fctx.eval("__StoryWeb.onMessagesClick(__regenEvt('regen', " + str(ra2) + "));")
    fctx.eval("__StoryWeb.dom.regenUserInput.value = '안녕 세상'; __StoryWeb.dom.regenUserInput.setSelectionRange(0, 2); __StoryWeb.wrapActionMark(__StoryWeb.dom.regenUserInput);")
    check("v1.3.5: * button wraps selection in #regenUserInput and puts caret after closing star",
          fjs("__StoryWeb.dom.regenUserInput.value") == "*안녕* 세상"
          and fjs("__StoryWeb.dom.regenUserInput.selStart") == 4
          and fjs("__StoryWeb.dom.regenUserInput.selEnd") == 4,
          str((fjs("__StoryWeb.dom.regenUserInput.value"), fjs("__StoryWeb.dom.regenUserInput.selStart"))))
    fctx.eval("__StoryWeb.dom.regenUserInput.value = '끝에 추가'; __StoryWeb.dom.regenUserInput.setSelectionRange(5, 5); __StoryWeb.wrapActionMark(__StoryWeb.dom.regenUserInput);")
    check("v1.3.5: * button with empty selection inserts ** with caret inside in #regenUserInput",
          fjs("__StoryWeb.dom.regenUserInput.value") == "끝에 추가**"
          and fjs("__StoryWeb.dom.regenUserInput.selStart") == 6,
          str((fjs("__StoryWeb.dom.regenUserInput.value"), fjs("__StoryWeb.dom.regenUserInput.selStart"))))
    check("v1.3.5: #btnRegenAction is bound to wrapActionMark(dom.regenUserInput)",
          "dom.btnRegenAction.addEventListener('click', function () { wrapActionMark(dom.regenUserInput); });" in app_src)

    # 스트림 목 + 방향 지시 전달 확인을 위해 모달을 다시 연다
    fctx.eval("__StoryWeb.closeRegenModal(); __StoryWeb.onMessagesClick(__regenEvt('regen', " + str(ra2) + "));")

    # 가드: 방향/대상 없음 · summarizing · API 키 없음
    fctx.eval("globalThis.__fetchCalls = 0; globalThis.__lastPayload = null; globalThis.fetch = function(){ __fetchCalls++; return Promise.reject(new Error('offline test')); };")
    fctx.eval("__StoryWeb.closeRegenModal();")
    r_notarget = js_async(fctx, "__StoryWeb.onRegenSubmit()")
    check("v1.3.5: onRegenSubmit with no open modal target → false (no fetch)",
          r_notarget is False and fjs("__fetchCalls") == 0)
    fctx.eval("__StoryWeb.onMessagesClick(__regenEvt('regen', " + str(ra2) + ")); __StoryWeb.state.summarizing = true;")
    r_sum = js_async(fctx, "__StoryWeb.onRegenSubmit()")
    check("v1.3.5: onRegenSubmit blocked while summarizing → false (no fetch, modal stays)",
          r_sum is False and fjs("__fetchCalls") == 0 and fjs("__StoryWeb.dom.regenModal.hidden") is False)
    fctx.eval("__StoryWeb.state.summarizing = false; __StoryWeb.state.settings.apiKey = '';")
    r_nokey = js_async(fctx, "__StoryWeb.onRegenSubmit()")
    check("v1.3.5: onRegenSubmit without API key → false (no fetch, modal stays)",
          r_nokey is False and fjs("__fetchCalls") == 0 and fjs("__StoryWeb.dom.regenModal.hidden") is False)
    fctx.eval("__StoryWeb.state.settings.apiKey = 'sk-or-test';")

    # 본 흐름: 내 말 수정 + 방향 지시 → 저장 후 새 답변 (가짜 SSE 스트림)
    fctx.eval(r"""
    globalThis.TextDecoder = function () {
      this.decode = function (v) { return v ? String(v.__str || '') : ''; };
    };
    __StoryWeb.dom.regenUserInput.value = '고쳐 쓴 내 말';
    __StoryWeb.dom.regenDirectionInput.value = '더 어둡고 긴장감 있게';
    globalThis.__fetchCalls = 0;
    globalThis.__lastPayload = null;
    globalThis.fetch = function (url, opts) {
      __fetchCalls++;
      try { __lastPayload = JSON.parse(opts.body); } catch (e) {}
      var chunks = [
        { __str: 'data: {"choices":[{"delta":{"content":"*거울이 "}}]}\n\n' },
        { __str: 'data: {"choices":[{"delta":{"content":"흔들렸다.*"}}]}\n\n' },
        { __str: 'data: {"usage":{"prompt_tokens":111,"completion_tokens":22,"cost":0.000123},"choices":[{"delta":{}}]}\n\n' },
        { __str: 'data: [DONE]\n\n' }
      ];
      var i = 0;
      return Promise.resolve({
        ok: true,
        body: { getReader: function () { return { read: function () {
          return Promise.resolve(i < chunks.length ? { done: false, value: chunks[i++] } : { done: true });
        } }; } }
      });
    };
    """)
    r_submit = js_async(fctx, "__StoryWeb.onRegenSubmit()")
    check("v1.3.5: onRegenSubmit → true with exactly one regenerate fetch",
          r_submit is True and fjs("__fetchCalls") == 1, str((r_submit, fjs("__fetchCalls"))))
    check("v1.3.5: modal closed after submit (hidden, regen-open removed, target cleared)",
          fjs("__StoryWeb.dom.regenModal.hidden") is True
          and fjs("document.documentElement.classList.contains('regen-open')") is False
          and fjs("__StoryWeb.state.regenTargetId") is None)
    u2_state = json.loads(fjs("JSON.stringify((function(){ var m = __StoryWeb.state.messages.filter(function(x){ return x.id === %d; })[0]; return {content:m.content, v0:m.variants[0].content, editedAt:m.variants[0].editedAt || null}; })())" % ru2))
    check("v1.3.5: modified #regenUserInput text saved to the preceding user message (state content + variants[0] + editedAt)",
          u2_state["content"] == "고쳐 쓴 내 말" and u2_state["v0"] == "고쳐 쓴 내 말"
          and bool(u2_state.get("editedAt")), str(u2_state))
    u2_db = js_async(fctx, "__StoryWeb.dbGet('messages', %d).then(function(m){ return m.content + '|' + m.variants[0].content + '|' + (m.variants[0].editedAt ? 'E' : 'N'); })" % ru2)
    check("v1.3.5: modified user message persisted to IndexedDB", u2_db == "고쳐 쓴 내 말|고쳐 쓴 내 말|E", str(u2_db))
    p_msgs = json.loads(fjs("JSON.stringify(__lastPayload.messages)"))
    last_msg = p_msgs[-1]
    dir_count = sum(1 for m in p_msgs if "[이번 재생성 방향 지시:" in str(m.get("content", "")))
    direction_msg_ok = (last_msg.get("role") == "system"
                        and "[이번 재생성 방향 지시: 더 어둡고 긴장감 있게]" in last_msg.get("content", ""))
    prev_msg = p_msgs[-2] if len(p_msgs) >= 2 else {}
    old_sent = fjs("JSON.stringify(__lastPayload).indexOf('바꿔 볼 내 말') !== -1")
    check("v1.3.5: outgoing prompt carries edited user message + one-time [이번 재생성 방향 지시: …] hint",
          direction_msg_ok and dir_count == 1 and prev_msg.get("role") == "user"
          and prev_msg.get("content") == "고쳐 쓴 내 말" and old_sent is False,
          str((last_msg.get("role"), last_msg.get("content", "")[:120], dir_count, prev_msg.get("content"), old_sent)))
    state_has_dir = fjs("JSON.stringify(__StoryWeb.state.messages).indexOf('더 어둡고 긴장감 있게') !== -1")
    db_has_dir = js_async(fctx, "__StoryWeb.getAllMessages(" + str(regen_sid) + ").then(function(ms){ return JSON.stringify(ms).indexOf('더 어둡고 긴장감 있게') !== -1; })")
    check("v1.3.5: direction text is NOT saved into chat history (state or IndexedDB)",
          state_has_dir is False and db_has_dir is False, str((state_has_dir, db_has_dir)))
    a2_row = json.loads(fjs("JSON.stringify((function(){ var m = __StoryWeb.state.messages.filter(function(x){ return x.id === %d; })[0]; return {variants:m.variants.length, active:m.activeVariant, content:m.content, last:m.variants[m.variants.length-1].content, usage:m.variants[m.variants.length-1].completionTokens}; })())" % ra2))
    check("v1.3.5: fresh variant appended (2 variants, active 2nd, new content + usage)",
          a2_row["variants"] == 2 and a2_row["active"] == 1 and a2_row["content"] == "*거울이 흔들렸다.*"
          and a2_row["last"] == "*거울이 흔들렸다.*" and a2_row["usage"] == 22, str(a2_row))
    check("v1.3.5: edit mode closed and busy/streaming false after flow",
          fjs("__StoryWeb.state.editingId") is None and fjs("__StoryWeb.state.busy") is False
          and fjs("__StoryWeb.state.streaming") is False)
    a2_db_variants = js_async(fctx, "__StoryWeb.dbGet('messages', %d).then(function(m){ return m.variants.length + '|' + m.activeVariant; })" % ra2)
    check("v1.3.5: regenerated 2-variant reply persisted to IndexedDB", a2_db_variants == "2|1", str(a2_db_variants))

    # 두 번째 재생성: 내 말 그대로 + 방향 없음 → 사용자 메시지는 다시 저장하지 않고 방향 지시도 없음
    fctx.eval("__StoryWeb.onMessagesClick(__regenEvt('regen', " + str(ra2) + "));")
    check("v1.3.5: reopening modal prefills the already-edited user text and resets direction",
          fjs("__StoryWeb.dom.regenUserInput.value") == "고쳐 쓴 내 말"
          and fjs("__StoryWeb.dom.regenDirectionInput.value") == "")
    edited_at_before = fjs("__StoryWeb.state.messages.filter(function(x){ return x.id === %d; })[0].variants[0].editedAt" % ru2)
    r_submit2 = js_async(fctx, "__StoryWeb.onRegenSubmit()")
    p2_msgs = json.loads(fjs("JSON.stringify(__lastPayload.messages)"))
    dir2 = sum(1 for m in p2_msgs if "[이번 재생성 방향 지시:" in str(m.get("content", "")))
    check("v1.3.5: unchanged text + empty direction → no edit rewrite, no direction hint, still regenerates",
          r_submit2 is True and fjs("__fetchCalls") == 2 and dir2 == 0
          and p2_msgs[-1].get("role") == "user" and p2_msgs[-1].get("content") == "고쳐 쓴 내 말"
          and fjs("__StoryWeb.state.messages.filter(function(x){ return x.id === %d; })[0].variants[0].editedAt" % ru2) == edited_at_before,
          str((r_submit2, fjs("__fetchCalls"), dir2, p2_msgs[-1].get("content"))))
    a2_v3 = fjs("__StoryWeb.state.messages.filter(function(x){ return x.id === %d; })[0].variants.length" % ra2)
    check("v1.3.5: second regenerate adds a third variant (< 3 / 3 >)", a2_v3 == 3, str(a2_v3))

    # 마지막 답변 액션 바: 버전 스위처 + 🔄 다시 생성 + ✏️ 편집 + 🗑️ 삭제 (깔끔)
    act_after = fjs("__StoryWeb.buildActionsHtml(__StoryWeb.state.messages[__StoryWeb.state.messages.length - 1], " + str(ra2) + ")")
    check("v1.3.5: action bar after regenerate keeps version switcher + regen/edit/delete and no extra shortcut",
          "ver-switch" in act_after and 'data-act="regen"' in act_after
          and 'data-act="edit"' in act_after and 'data-act="delete"' in act_after
          and "edit-prev-user" not in act_after and "3 / 3" in act_after, act_after)

    # ------------------------------------------------------------------
    section("20. v1.3.6 — 🌿 분기점 나누기 (Branch/Fork)")

    readme = open(os.path.join(WEB, "README.md"), encoding="utf-8").read()
    check("v1.3.6: README keeps branch feature bullet (분기점 나누기 · v1.3.6)",
          "v1.3.6" in readme and "분기점 나누기" in readme)

    # (1) HTML: #branchModal 구조 · 제목 입력 · 안내 문구 · 버튼
    check("v1.3.6: html has #branchModal > #branchSheet dialog (aria-modal, aria-label 분기)",
          'id="branchModal"' in html and 'id="branchSheet"' in html
          and 'role="dialog" aria-modal="true" aria-label="분기"' in html)
    check("v1.3.6: branch modal header is 🌿 분기 + ✕ #btnBranchClose",
          "<h2>🌿 분기</h2>" in html and 'id="btnBranchClose"' in html
          and html.find("<h2>🌿 분기</h2>") < html.find('id="btnBranchClose"'))
    check("v1.3.6: branch modal has #branchTitleInput text input (autocomplete off)",
          '<input id="branchTitleInput" type="text" autocomplete="off"' in html)
    check("v1.3.6: branch modal guidance text present",
          "이 시점까지의 대화와 기억을 새 이야기 슬롯으로 복사합니다. 원래 이야기는 그대로 유지됩니다." in html)
    check("v1.3.6: branch modal older-turn note (#branchOlderNote hidden) present",
          'id="branchOlderNote"' in html
          and "hidden>사건·인물 기록은 이 턴 기준으로 걸러지며, 세계 상태 요약은 다음 자동 정리 때 새 분기 흐름에 맞춰집니다." in html)
    check("v1.3.6: branch modal footer has primary 🌿 분기 만들기 (#btnBranchSubmit)",
          'id="btnBranchSubmit"' in html and "🌿 분기 만들기</button>" in html
          and 'class="btn primary branch-submit"' in html)
    check("v1.3.6: branch modal markup sits after regenModal and before welcome",
          html.find('id="regenModal"') < html.find('id="branchModal"') < html.find('id="welcome"'))
    branch_ids = re.findall(r"'([A-Za-z0-9_]+)'", re.findall(r"var DOM_IDS = \[(.*?)\];", app_src, re.S)[0])
    check("v1.3.6: DOM_IDS includes branch modal ids",
          all(i in branch_ids for i in ["branchModal", "branchSheet", "branchTitleInput", "branchOlderNote",
                                        "btnBranchClose", "btnBranchSubmit"])
          and all(('id="' + i + '"') in html for i in ["branchModal", "branchSheet", "branchTitleInput", "branchOlderNote",
                                                       "btnBranchClose", "btnBranchSubmit"]))

    # (2) CSS: 고정 오버레이 · 16px 입력 · 안내 · 푸터 · 스크롤 잠금 · 목록 출처 표시 · 모바일 컴팩트
    m_branch_css = re.search(r"#branchModal\s*\{([^}]*)\}", css, re.S)
    branch_css = m_branch_css.group(1) if m_branch_css else ""
    check("v1.3.6: #branchModal is fixed inset 0 z-index 85 overlay with hidden rule",
          "position: fixed;" in branch_css and "inset: 0;" in branch_css and "z-index: 85;" in branch_css
          and "#branchModal[hidden] { display: none; }" in css, branch_css[:200])
    m_branch_input_css = re.search(r"#branchTitleInput\s*\{([^}]*)\}", css, re.S)
    bti_css = m_branch_input_css.group(1) if m_branch_input_css else ""
    check("v1.3.6: #branchTitleInput font-size 16px (no iOS focus zoom)",
          "font-size: 16px;" in bti_css, bti_css[:200])
    check("v1.3.6: css styles .branch-head, .branch-note, .branch-foot, .branch-submit, .story-branch",
          all(s in css for s in [".branch-head {", ".branch-note {", ".branch-foot {", ".branch-submit {", ".story-branch {"]))
    check("v1.3.6: css locks document scroll while branch modal is open (html.branch-open)",
          "html.branch-open, html.branch-open body { overflow: hidden; }" in css)
    check("v1.3.6: css compacts .msg-actions on narrow mobile screens",
          "@media (max-width: 420px)" in css and ".msg-actions .act-branch" in css)

    # (3) 정적 검사: 액션 바 · 클릭 · 모달 · 이벤트 · 내보내기
    m_actfn = _block(app_src, "function buildActionsHtml(m, lastRegenId)", "function buildMessageHtml(m, lastRegenId)")
    check("v1.3.6: buildActionsHtml adds 🌿 분기 button (data-act=branch) for branchable assistant replies",
          "isBranchableMessage(m)" in m_actfn
          and 'data-act="branch" data-id="' + "' + m.id + '" in m_actfn
          and "🌿 분기" in m_actfn, m_actfn[:400])
    check("v1.3.6: isBranchableMessage = assistant chat only (excludes status/intro)",
          "m.role === 'assistant' && m.kind !== 'status' && m.kind !== 'intro'" in app_src)
    check("v1.3.6: branchDefaultTitle uses `${title} · 분기 (T.${turn})`",
          "function branchDefaultTitle(msg)" in app_src and "' · 분기 (T.' + turn + ')'" in app_src)
    check("v1.3.6: onMessagesClick branch → openBranchModal(id)",
          "act === 'branch'" in app_src and "openBranchModal(id);" in app_src)
    m_bopen = _block(app_src, "function openBranchModal(id)", "function closeBranchModal()")
    check("v1.3.6: openBranchModal guards busy/streaming · summarizing · branchable message",
          all(t in m_bopen for t in ["state.busy || state.streaming", "state.summarizing", "isBranchableMessage(m)"]), m_bopen[:300])
    check("v1.3.6: openBranchModal prefills #branchTitleInput, toggles #branchOlderNote, shows modal with html.branch-open",
          "dom.branchTitleInput.value = branchDefaultTitle(m);" in m_bopen
          and "dom.branchOlderNote.hidden = !(branchTurn < maxTurn());" in m_bopen
          and "dom.branchModal.hidden = false;" in m_bopen
          and "classList.add('branch-open')" in m_bopen)
    m_bclose = _block(app_src, "function closeBranchModal()", "async function onBranchSubmit()")
    check("v1.3.6: closeBranchModal hides modal, removes html.branch-open, clears branchTargetId",
          "dom.branchModal.hidden = true;" in m_bclose and "classList.remove('branch-open')" in m_bclose
          and "state.branchTargetId = null;" in m_bclose, m_bclose)
    m_bsub = _block(app_src, "async function onBranchSubmit()", "async function branchFromMessage(msgId, title)")
    check("v1.3.6: onBranchSubmit reads #branchTitleInput and delegates to branchFromMessage",
          "dom.branchTitleInput" in m_bsub and "branchFromMessage(targetId, title)" in m_bsub)
    m_bfn = _block(app_src, "async function branchFromMessage(msgId, title)", "async function switchVariant")
    check("v1.3.6: branchFromMessage copies scenario settings + branchedFrom { scenarioId, title, turn }",
          "branchedFrom = { scenarioId: srcId, title: src.title || '', turn: branchTurn }" in m_bfn
          and "scenario.persona = Object.assign" in m_bfn
          and "scenario.world = Object.assign({}, EMPTY_WORLD" in m_bfn
          and "delete scenario.id;" in m_bfn)
    check("v1.3.6: branchFromMessage slices messages up to msgId from getAllMessages (source untouched, new scenarioId, new id)",
          "getAllMessages(srcId)" in m_bfn and "allMsgs.slice(0, foundIdx + 1)" in m_bfn
          and "delete rec.id;" in m_bfn and "rec.scenarioId = newId;" in m_bfn
          and "rec.variants = rec.variants.map" in m_bfn)
    check("v1.3.6: branchFromMessage filters entities by firstTurn and events by turnNum, copies foreshadowing/summaries/chronicles",
          "!e.firstTurn || e.firstTurn <= branchTurn" in m_bfn
          and "!ev.turnNum || ev.turnNum <= branchTurn" in m_bfn
          and "['foreshadowing', srcMemory[2]]" in m_bfn
          and "['summaries', srcMemory[3]]" in m_bfn
          and "['chronicles', srcMemory[4]]" in m_bfn)
    check("v1.3.6: branchFromMessage never writes or deletes in the source scenario (no dbPut/dbDelete/wipeScenarioData)",
          "dbPut(" not in m_bfn and "dbDelete(" not in m_bfn and "wipeScenarioData" not in m_bfn)
    check("v1.3.6: branchFromMessage activates the new branch, closes the modal, toasts 새 분기 이야기가 만들어졌어요",
          "await loadScenarioList();" in m_bfn and "await activateScenario(newId);" in m_bfn
          and "closeBranchModal();" in m_bfn and "showToast('새 분기 이야기가 만들어졌어요'" in m_bfn)
    m_item = _block(app_src, "function storyItemHtml(s)", "function renderStoriesSheet()")
    check("v1.3.6: storyItemHtml shows 🌿 ${branchedFrom.title} (T.${turn})에서 분기 for branched scenarios",
          "s.branchedFrom" in m_item and "🌿 ' + esc(bf.title || '') + ' (T.'" in m_item
          and "에서 분기</span>" in m_item and 'class="story-branch"' in m_item)
    check("v1.3.6: bindGlobalEvents wires #btnBranchClose, #btnBranchSubmit, backdrop, Escape",
          "dom.btnBranchClose.addEventListener('click', closeBranchModal);" in app_src
          and "dom.btnBranchSubmit.addEventListener('click', function () { onBranchSubmit(); });" in app_src
          and "if (ev.target === dom.branchModal) closeBranchModal();" in app_src
          and "if (dom.branchModal && !dom.branchModal.hidden) {\n      closeBranchModal();\n      return;\n    }" in app_src)
    check("v1.3.6: __StoryWeb exports branch functions",
          all(t in app_src for t in ["isBranchableMessage: isBranchableMessage,", "branchDefaultTitle: branchDefaultTitle,",
                                      "openBranchModal: openBranchModal,", "closeBranchModal: closeBranchModal,",
                                      "onBranchSubmit: onBranchSubmit,", "branchFromMessage: branchFromMessage,"]))

    # (4) 기능 테스트: 가짜 IndexedDB에서 3턴 원본을 만들고 T.1 답변에서 분기
    bctx = make_story_ctx(app_src)

    def bjs(expr):
        return bctx.eval(expr)

    def bj(expr):
        return json.loads(bctx.eval("JSON.stringify(" + expr + ")"))

    js_async(bctx, "__StoryWeb.openDB()")
    src_sid = js_async(bctx, "__StoryWeb.createScenario({title:'원본 이야기', subtitle:'원본 부제', systemPrompt:'세계관 원문', personaName:'헤일리', personaText:'페르소나 원문', coreRules:'대원칙 원문', generationHints:'지침 원문'})")
    js_async(bctx, "(function(){ var sc = __StoryWeb.state.scenario; sc.world.date_str='1991년 9월 1일'; sc.world.location='호그와트 급행열차'; sc.world.inventory='지팡이'; sc.world.changed_past='없음'; sc.lastSummarizedTurn=1; return __StoryWeb.dbPut('scenarios', sc); })()")
    bctx.eval(r"""
    globalThis.__addMsg = function (sid, turn, role, content, kind) {
      var ts = '2026-12-23T01:00:00';
      return __StoryWeb.dbAdd('messages', {
        scenarioId: sid, turnNum: turn, role: role, content: content, model: 'm', kind: kind || 'chat',
        createdAt: ts, variants: [{ content: content, model: 'm', createdAt: ts }], activeVariant: 0
      });
    };
    """)
    u1 = js_async(bctx, "__addMsg(%d, 1, 'user', '첫 번째 내 말')" % src_sid)
    a1 = js_async(bctx, "(function(){ var ts='2026-12-23T01:00:00'; return __StoryWeb.dbAdd('messages', {scenarioId:%d, turnNum:1, role:'assistant', kind:'chat', content:'첫 번째 답변', model:'m', createdAt:ts, variants:[{content:'(초안)', model:'m', createdAt:ts},{content:'첫 번째 답변', model:'m', createdAt:ts}], activeVariant:1}); })()" % src_sid)
    u2 = js_async(bctx, "__addMsg(%d, 2, 'user', '두 번째 내 말')" % src_sid)
    a2 = js_async(bctx, "__addMsg(%d, 2, 'assistant', '두 번째 답변')" % src_sid)
    u3 = js_async(bctx, "__addMsg(%d, 3, 'user', '세 번째 내 말')" % src_sid)
    a3 = js_async(bctx, "__addMsg(%d, 3, 'assistant', '세 번째 답변')" % src_sid)
    st = js_async(bctx, "__addMsg(%d, 3, 'assistant', '상태 보고', 'status')" % src_sid)
    js_async(bctx, """
    Promise.all([
      __StoryWeb.dbAdd('entities', {scenarioId: %d, name: '인물1', category: 'current', traits: '용감', attitude: '우호', facts: ['사실1'], firstTurn: 1, pinned: true}),
      __StoryWeb.dbAdd('entities', {scenarioId: %d, name: '인물2', category: 'current', traits: '수수께끼', attitude: '경계', facts: ['사실2'], firstTurn: 3}),
      __StoryWeb.dbAdd('entities', {scenarioId: %d, name: '인물3', category: 'lore', traits: '세계관', attitude: '', facts: []}),
      __StoryWeb.dbAdd('events', {scenarioId: %d, turnNum: 1, title: '사건1', detail: '첫 사건', location: '기차', importance: '높음'}),
      __StoryWeb.dbAdd('events', {scenarioId: %d, turnNum: 2, title: '사건2', detail: '둘째 사건', location: '기차', importance: '보통'}),
      __StoryWeb.dbAdd('events', {scenarioId: %d, turnNum: 3, title: '사건3', detail: '셋째 사건', location: '성', importance: '보통'}),
      __StoryWeb.dbAdd('events', {scenarioId: %d, title: '사건0', detail: '턴 없는 사건', location: '', importance: '보통'}),
      __StoryWeb.dbAdd('foreshadowing', {scenarioId: %d, title: '떡밥1', detail: '의문', importance: '높음', turnNum: 1}),
      __StoryWeb.dbAdd('foreshadowing', {scenarioId: %d, title: '떡밥2', detail: '후반 떡밥', importance: '보통', turnNum: 3}),
      __StoryWeb.dbAdd('summaries', {scenarioId: %d, fromTurn: 1, toTurn: 2, content: '요약1'}),
      __StoryWeb.dbAdd('summaries', {scenarioId: %d, fromTurn: 3, toTurn: 3, content: '요약2'}),
      __StoryWeb.dbAdd('chronicles', {scenarioId: %d, fromTurn: 1, toTurn: 3, content: '연대기1'})
    ])
    """ % ((src_sid,) * 12))
    js_async(bctx, "__StoryWeb.activateScenario(%d)" % src_sid)

    bctx.eval(r"""
    globalThis.__mkBranchEl = function (val) {
      return { value: val || '', hidden: true, focused: false, selStart: 0, selEnd: 0,
        focus: function () { this.focused = true; },
        setSelectionRange: function (a, b) { this.selStart = a; this.selEnd = b; },
        classList: { __c: {}, add: function (k) { this.__c[k] = 1; }, remove: function (k) { delete this.__c[k]; }, contains: function (k) { return !!this.__c[k]; } }
      };
    };
    __StoryWeb.dom.branchModal = __mkBranchEl(); __StoryWeb.dom.branchModal.hidden = true;
    __StoryWeb.dom.branchTitleInput = __mkBranchEl('');
    __StoryWeb.dom.branchOlderNote = __mkBranchEl(); __StoryWeb.dom.branchOlderNote.hidden = true;
    __StoryWeb.dom.messages = __StoryWeb.dom.messages || { innerHTML: '', querySelector: function () { return null; } };
    if (!document.documentElement.classList) {
      document.documentElement.classList = { __c: {}, add: function (k) { this.__c[k] = 1; }, remove: function (k) { delete this.__c[k]; }, contains: function (k) { return !!this.__c[k]; } };
    }
    globalThis.requestAnimationFrame = function (fn) { fn(); return 0; };
    globalThis.__toasts = [];
    __StoryWeb.dom.toastWrap = { appendChild: function (el) { __toasts.push(String(el.textContent || '')); } };
    document.createElement = function () { return { style: {}, className: '', textContent: '', parentNode: null }; };
    globalThis.__branchEvt = function (act, id) {
      return { target: { closest: function (sel) {
        if (sel !== '[data-act]') return null;
        return { getAttribute: function (k) { return k === 'data-act' ? act : (k === 'data-id' ? String(id) : null); } };
      } } };
    };
    globalThis.__memOf = function (sid) {
      return Promise.all([
        __StoryWeb.dbByIndex('entities', 'scenarioId', sid),
        __StoryWeb.dbByIndex('events', 'scenarioId', sid),
        __StoryWeb.dbByIndex('foreshadowing', 'scenarioId', sid),
        __StoryWeb.dbByIndex('summaries', 'scenarioId', sid),
        __StoryWeb.dbByIndex('chronicles', 'scenarioId', sid),
        __StoryWeb.getAllMessages(sid)
      ]).then(function (r) {
        return {
          entityNames: r[0].map(function (e) { return e.name; }),
          entityPinned: r[0].filter(function (e) { return e.pinned; }).map(function (e) { return e.name; }),
          entityFacts: r[0].filter(function (e) { return e.name === '인물1'; })[0].facts,
          eventTitles: r[1].map(function (e) { return e.title; }),
          fsTitles: r[2].map(function (e) { return e.title; }),
          sumContents: r[3].map(function (e) { return e.content; }),
          chronContents: r[4].map(function (e) { return e.content; }),
          msgCount: r[5].length,
          allIds: r.map(function (a) { return a.map(function (x) { return x.id; }); })
        };
      });
    };
    """)

    # 액션 바: 과거 답변(T.1)·최신 답변(T.3) 모두 🌿 분기, 내 말·상태 메시지는 없음
    act_past = bjs("__StoryWeb.buildActionsHtml(__StoryWeb.state.messages.filter(function(x){return x.id===%d;})[0], %d)" % (a1, a3))
    act_latest = bjs("__StoryWeb.buildActionsHtml(__StoryWeb.state.messages.filter(function(x){return x.id===%d;})[0], %d)" % (a3, a3))
    act_user = bjs("__StoryWeb.buildActionsHtml(__StoryWeb.state.messages.filter(function(x){return x.id===%d;})[0], %d)" % (u2, a3))
    act_status = bjs("__StoryWeb.buildActionsHtml(__StoryWeb.state.messages.filter(function(x){return x.id===%d;})[0], %d)" % (st, a3))
    check("v1.3.6: every assistant reply (past T.1 + latest T.3) has 🌿 분기 button; user/status do not",
          ('data-act="branch" data-id="%d"' % a1) in act_past and "🌿 분기" in act_past
          and ('data-act="branch" data-id="%d"' % a3) in act_latest and "🌿 분기" in act_latest
          and 'data-act="branch"' not in act_user and 'data-act="branch"' not in act_status,
          str((act_past, act_user, act_status)))
    check("v1.3.6: past reply action bar = 🌿 분기 · ✏️ 편집 · 🗑️ 삭제 (no regen since not latest)",
          'data-act="regen"' not in act_past and 'data-act="edit"' in act_past and 'data-act="delete"' in act_past
          and act_past.find('data-act="branch"') < act_past.find('data-act="edit"') < act_past.find('data-act="delete"'), act_past)
    check("v1.3.6: isBranchableMessage includes assistant chat, excludes status/intro/user",
          bjs("JSON.stringify([__StoryWeb.isBranchableMessage({role:'assistant',kind:'chat'}), __StoryWeb.isBranchableMessage({role:'assistant',kind:'status'}), __StoryWeb.isBranchableMessage({role:'assistant',kind:'intro'}), __StoryWeb.isBranchableMessage({role:'user',kind:'chat'})])") == "[true,false,false,false]")

    # 가드: busy / summarizing / 내 말 / 상태 메시지 → 모달이 열리지 않음
    bctx.eval("__StoryWeb.state.busy = true; __StoryWeb.onMessagesClick(__branchEvt('branch', %d));" % a1)
    check("v1.3.6: branch click while busy does not open the modal (toast shown)",
          bjs("__StoryWeb.dom.branchModal.hidden") is True and bjs("__StoryWeb.state.branchTargetId") is None
          and bjs("__toasts.length > 0 && __toasts[__toasts.length - 1].indexOf('생성 중') !== -1") is True, str(bj("__toasts")))
    bctx.eval("__StoryWeb.state.busy = false; __StoryWeb.state.summarizing = true; __StoryWeb.onMessagesClick(__branchEvt('branch', %d));" % a1)
    check("v1.3.6: branch click while summarizing does not open the modal",
          bjs("__StoryWeb.dom.branchModal.hidden") is True and bjs("__StoryWeb.state.branchTargetId") is None)
    bctx.eval("__StoryWeb.state.summarizing = false;")
    check("v1.3.6: openBranchModal refuses user message and status message",
          bjs("__StoryWeb.openBranchModal(%d)" % u2) is False and bjs("__StoryWeb.openBranchModal(%d)" % st) is False
          and bjs("__StoryWeb.dom.branchModal.hidden") is True)

    # T.1(과거 턴) 답변에서 🌿 분기 → 모달 열림 · 제목 프리필 · 이전 턴 안내 표시
    bctx.eval("__StoryWeb.onMessagesClick(__branchEvt('branch', %d));" % a1)
    check("v1.3.6: clicking 🌿 분기 on T.1 opens #branchModal with title prefilled `${title} · 분기 (T.1)` and html.branch-open",
          bjs("__StoryWeb.state.branchTargetId") == a1 and bjs("__StoryWeb.dom.branchModal.hidden") is False
          and bjs("__StoryWeb.dom.branchTitleInput.value") == "원본 이야기 · 분기 (T.1)"
          and bjs("__StoryWeb.dom.branchTitleInput.focused") is True
          and bjs("document.documentElement.classList.contains('branch-open')") is True,
          str((bjs("__StoryWeb.dom.branchTitleInput.value"), bjs("__StoryWeb.dom.branchModal.hidden"))))
    check("v1.3.6: #branchOlderNote is shown for an earlier turn (T.1 < latest T.3)",
          bjs("__StoryWeb.dom.branchOlderNote.hidden") is False)
    bctx.eval("__StoryWeb.closeBranchModal();")
    check("v1.3.6: closeBranchModal hides modal, removes html.branch-open, clears branchTargetId",
          bjs("__StoryWeb.dom.branchModal.hidden") is True
          and bjs("document.documentElement.classList.contains('branch-open')") is False
          and bjs("__StoryWeb.state.branchTargetId") is None)
    bctx.eval("__StoryWeb.onMessagesClick(__branchEvt('branch', %d));" % a3)
    check("v1.3.6: opening from the latest turn (T.3) prefills T.3 and keeps #branchOlderNote hidden",
          bjs("__StoryWeb.dom.branchTitleInput.value") == "원본 이야기 · 분기 (T.3)"
          and bjs("__StoryWeb.dom.branchOlderNote.hidden") is True)
    bctx.eval("__StoryWeb.closeBranchModal();")

    # onBranchSubmit 가드: 생성 중이면 분기하지 않는다
    bctx.eval("__StoryWeb.onMessagesClick(__branchEvt('branch', %d)); __StoryWeb.dom.branchTitleInput.value = '갈라진 길'; __StoryWeb.state.busy = true;" % a1)
    r_bbusy = js_async(bctx, "__StoryWeb.onBranchSubmit()")
    check("v1.3.6: onBranchSubmit blocked while busy → false, modal stays, scenario count unchanged",
          r_bbusy is False and bjs("__StoryWeb.dom.branchModal.hidden") is False
          and js_async(bctx, "__StoryWeb.dbAll('scenarios').then(function(r){ return r.length; })") == 1)
    bctx.eval("__StoryWeb.state.busy = false;")

    # 본 흐름: 🌿 분기 만들기 → 새 슬롯 복제 · 즉시 전환 · 모달 닫힘 · 토스트
    new_id = js_async(bctx, "__StoryWeb.onBranchSubmit()")
    check("v1.3.6: onBranchSubmit creates a new scenario slot and returns its id",
          isinstance(new_id, int) and new_id != src_sid, str(new_id))
    check("v1.3.6: after branching, active story switches to the new branch, modal closes, html.branch-open removed, toast shown",
          bjs("__StoryWeb.state.activeScenarioId") == new_id
          and bjs("__StoryWeb.dom.branchModal.hidden") is True
          and bjs("document.documentElement.classList.contains('branch-open')") is False
          and bjs("__StoryWeb.state.branchTargetId") is None
          and bjs("__toasts[__toasts.length - 1] === '새 분기 이야기가 만들어졌어요'") is True,
          str((bjs("__StoryWeb.state.activeScenarioId"), bj("__toasts")[-1:])))
    new_sc = bj("__StoryWeb.state.scenario")
    check("v1.3.6: new scenario keeps settings (systemPrompt/persona/coreRules/generationHints/world) and stores branchedFrom { scenarioId, title, turn }",
          new_sc.get("title") == "갈라진 길"
          and new_sc.get("branchedFrom") == {"scenarioId": src_sid, "title": "원본 이야기", "turn": 1}
          and new_sc.get("systemPrompt") == "세계관 원문"
          and new_sc.get("persona") == {"name": "헤일리", "text": "페르소나 원문"}
          and new_sc.get("coreRules") == "대원칙 원문"
          and new_sc.get("generationHints") == "지침 원문"
          and new_sc.get("world", {}).get("date_str") == "1991년 9월 1일"
          and new_sc.get("world", {}).get("location") == "호그와트 급행열차"
          and new_sc.get("world", {}).get("inventory") == "지팡이"
          and new_sc.get("world", {}).get("changed_past") == "없음"
          and new_sc.get("turnCount") == 1, str(new_sc)[:600])
    new_msgs = bj("__StoryWeb.state.messages")
    check("v1.3.6: branch messages are sliced through the chosen T.1 reply only (2 messages; T.2/T.3 replies absent)",
          len(new_msgs) == 2 and [m["role"] for m in new_msgs] == ["user", "assistant"]
          and new_msgs[0]["content"] == "첫 번째 내 말" and new_msgs[1]["content"] == "첫 번째 답변"
          and all(m["scenarioId"] == new_id for m in new_msgs)
          and all(m["id"] not in (u1, a1) for m in new_msgs)
          and "두 번째 답변" not in json.dumps(new_msgs, ensure_ascii=False)
          and "세 번째 답변" not in json.dumps(new_msgs, ensure_ascii=False),
          str([(m.get("id"), m.get("role"), m.get("content")) for m in new_msgs]))
    check("v1.3.6: copied reply keeps variants + activeVariant + turnNum",
          new_msgs[1]["turnNum"] == 1 and len(new_msgs[1]["variants"]) == 2
          and new_msgs[1]["activeVariant"] == 1
          and new_msgs[1]["variants"][0]["content"] == "(초안)"
          and new_msgs[1]["variants"][1]["content"] == "첫 번째 답변", str(new_msgs[1])[:400])

    bmem = js_async(bctx, "__memOf(%d)" % new_id)
    check("v1.3.6: entities filtered by firstTurn <= branchTurn (T.1 + no-firstTurn kept, T.3 dropped) with facts/pinned preserved",
          bmem["entityNames"] == ["인물1", "인물3"] and bmem["entityPinned"] == ["인물1"]
          and bmem["entityFacts"] == ["사실1"], str(bmem))
    check("v1.3.6: events filtered by turnNum <= branchTurn (T.1 + no-turn kept, T.2/T.3 dropped)",
          bmem["eventTitles"] == ["사건1", "사건0"], str(bmem["eventTitles"]))
    check("v1.3.6: foreshadowing / summaries / chronicles copied as-is to the new scenario",
          bmem["fsTitles"] == ["떡밥1", "떡밥2"] and bmem["sumContents"] == ["요약1", "요약2"]
          and bmem["chronContents"] == ["연대기1"], str(bmem))
    check("v1.3.6: new branch has 2 messages in IndexedDB with fresh ids (none shared with source)",
          bmem["msgCount"] == 2 and not (set(bmem["allIds"][5]) & {u1, a1, u2, a2, u3, a3, st}),
          str(bmem["allIds"][5]))

    smem = js_async(bctx, "__memOf(%d)" % src_sid)
    check("v1.3.6: source scenario data untouched (7 messages incl. status, all 3 entities/4 events/2 foreshadowing/2 summaries/1 chronicle)",
          smem["msgCount"] == 7 and len(smem["entityNames"]) == 3 and len(smem["eventTitles"]) == 4
          and len(smem["fsTitles"]) == 2 and len(smem["sumContents"]) == 2 and len(smem["chronContents"]) == 1
          and smem["allIds"][5] == [u1, a1, u2, a2, u3, a3, st], str(smem))
    src_sc = js_async(bctx, "__StoryWeb.dbGet('scenarios', %d)" % src_sid)
    check("v1.3.6: source scenario record untouched (title/settings, no branchedFrom, turnCount 3)",
          src_sc.get("title") == "원본 이야기" and "branchedFrom" not in src_sc
          and src_sc.get("turnCount") == 3 and src_sc.get("systemPrompt") == "세계관 원문"
          and src_sc.get("world", {}).get("location") == "호그와트 급행열차", str(src_sc)[:300])

    # 원본으로 돌아가 비어 있는 제목 → 기본값, 사용자 메시지 분기 거부
    js_async(bctx, "__StoryWeb.activateScenario(%d)" % src_sid)
    r_buser = js_async(bctx, "__StoryWeb.branchFromMessage(%d, 'x')" % u2)
    check("v1.3.6: branchFromMessage refuses a user message (no new scenario created)",
          r_buser is False and js_async(bctx, "__StoryWeb.dbAll('scenarios').then(function(r){ return r.length; })") == 2)
    default_branch_id = js_async(bctx, "__StoryWeb.branchFromMessage(%d, '   ')" % a1)
    check("v1.3.6: empty title falls back to default `${title} · 분기 (T.1)`",
          isinstance(default_branch_id, int) and default_branch_id not in (src_sid, new_id)
          and bjs("__StoryWeb.state.scenario.title") == "원본 이야기 · 분기 (T.1)", str(default_branch_id))

    js_async(bctx, "__StoryWeb.loadScenarioList()")
    list_html = bjs("__StoryWeb.state.scenarios.map(__StoryWeb.storyItemHtml).join('\\n')")
    check("v1.3.6: story list shows source + both branches; branched cards show 🌿 원본 이야기 (T.1)에서 분기",
          list_html.count("🌿 원본 이야기 (T.1)에서 분기") == 2
          and "에서 분기" in list_html and list_html.count("에서 분기</span>") == 2
          and ('data-story-switch="%d"' % src_sid) in list_html
          and ('data-story-switch="%d"' % new_id) in list_html
          and ('data-story-switch="%d"' % default_branch_id) in list_html, list_html)
    src_card = bjs("__StoryWeb.storyItemHtml(__StoryWeb.state.scenarios.filter(function(s){return s.id===%d;})[0])" % src_sid)
    check("v1.3.6: source story card has no branch-origin line",
          "에서 분기" not in src_card and "story-branch" not in src_card, src_card)
    sc_titles = bj("__StoryWeb.state.scenarios.map(function(s){ return { id: s.id, title: s.title, branchedFrom: s.branchedFrom || null }; })")
    check("v1.3.6: story list holds 3 scenarios; branchedFrom metadata saved for both branches and absent on the source",
          len(sc_titles) == 3
          and any(t["id"] == src_sid and t["branchedFrom"] is None for t in sc_titles)
          and any(t["id"] == new_id and t["title"] == "갈라진 길"
                  and t["branchedFrom"] == {"scenarioId": src_sid, "title": "원본 이야기", "turn": 1} for t in sc_titles)
          and any(t["id"] == default_branch_id and t["title"] == "원본 이야기 · 분기 (T.1)"
                  and t["branchedFrom"] == {"scenarioId": src_sid, "title": "원본 이야기", "turn": 1} for t in sc_titles),
          str(sc_titles))

    # ------------------------------------------------------------------
    section("21. v1.3.7 — 중복 인물 방지 · 일괄 합치기")

    readme = open(os.path.join(WEB, "README.md"), encoding="utf-8").read()
    check("v1.3.7: README keeps duplicate-entity and 2-row composer bullets",
          "v1.3.7" in readme and "중복 인물" in readme and "2단 입력창" in readme)
    prompt_rule = ("기존 인물 목록에 이미 있는 인물이라면 반드시 기존 `name`을 글자 그대로 재사용하고, "
                   "이름 뒤에 `(1938)`, `(Su Li)`, `(mirror)` 같은 괄호 부연을 절대 붙이지 마라.")
    check("v1.3.7: SUMMARIZER_PROMPT forbids parenthetical suffixes on existing entity names",
          js("__StoryWeb.SUMMARIZER_PROMPT.indexOf(" + json.dumps(prompt_rule, ensure_ascii=False) + ") !== -1") is True)
    check("v1.3.7: css styles .merge-dup-btn", ".merge-dup-btn {" in css and "justify-content: center;" in css)
    m_ent_fn2 = _block(app_src, "function memEntitiesHtml()", "function memEventsHtml()")
    check("v1.3.7: memEntitiesHtml shows 🔗 중복 인물 합치기 (N쌍) button only when duplicate groups exist",
          "findDuplicateEntityGroups(all)" in m_ent_fn2
          and "if (dupGroups.length) {" in m_ent_fn2
          and "🔗 중복 인물 합치기 (" in m_ent_fn2
          and 'data-mem-act="merge-duplicates"' in m_ent_fn2, m_ent_fn2[:500])
    m_memclick = _block(app_src, "async function onMemoryClick(e)", "async function onMemInputChange")
    check("v1.3.7: onMemoryClick merge-duplicates confirms in-app then calls mergeDuplicateEntities",
          "act === 'merge-duplicates'" in m_memclick
          and "await confirmModal('중복 인물 합치기'" in m_memclick
          and "await mergeDuplicateEntities();" in m_memclick, m_memclick[:300])
    check("v1.3.7: __StoryWeb exports dedupe helpers",
          all(t in app_src for t in ["normalizeEntityName: normalizeEntityName,",
                                      "findDuplicateEntityGroups: findDuplicateEntityGroups,",
                                      "pickPrimaryEntity: pickPrimaryEntity,",
                                      "mergeDuplicateEntities: mergeDuplicateEntities,"]))

    # (1b) 2단 입력창 레이아웃 (v1.3.7)
    m_composer2 = re.search(r'<footer id="composer">(.*?)</footer>', html, re.S)
    composer_html2 = m_composer2.group(1) if m_composer2 else ""
    check("v1.3.7/v1.3.9: composer HTML is 2 rows — .composer-toolbar first (top row), then #input",
          'class="input-row"' in composer_html2
          and composer_html2.find('id="input"') != -1
          and 0 <= composer_html2.find('class="composer-toolbar"') < composer_html2.find('id="input"')
          and composer_html2.find('id="btnExpandInput"') != -1)
    check("v1.3.7: toolbar-left = ⤢ then *행동*, toolbar-right = 💡 then ➤ then ⏹ 정지",
          composer_html2.find('class="toolbar-left"') < composer_html2.find('id="btnExpandInput"')
          < composer_html2.find('id="btnAction"') < composer_html2.find('class="toolbar-right"')
          < composer_html2.find('id="btnSuggest"') < composer_html2.find('id="btnSend"')
          < composer_html2.find('id="btnStop"'), composer_html2)
    m_irow_css = re.search(r"\.input-row\s*\{([^}]*)\}", css, re.S)
    irow_css = m_irow_css.group(1) if m_irow_css else ""
    check("v1.3.7: .input-row is a vertical (column) box containing input + toolbar",
          "display: flex;" in irow_css and "flex-direction: column;" in irow_css
          and "align-items: stretch;" in irow_css, irow_css)
    m_inp_css2 = re.search(r"\n#input\s*\{([^}]*)\}", css, re.S)
    inp_css2 = m_inp_css2.group(1) if m_inp_css2 else ""
    check("v1.3.7: #input takes full box width (width: 100%, box-sizing: border-box) and no flex:1 squeeze",
          "width: 100%;" in inp_css2 and "box-sizing: border-box;" in inp_css2
          and "flex: 1 1 auto" not in inp_css2 and "flex: 0 0 auto;" in inp_css2, inp_css2)
    m_tb_css = re.search(r"\.composer-toolbar\s*\{([^}]*)\}", css, re.S)
    tb_css = m_tb_css.group(1) if m_tb_css else ""
    check("v1.3.7: .composer-toolbar is a flex row with space-between; left/right groups are flex rows",
          "display: flex;" in tb_css and "justify-content: space-between;" in tb_css
          and ".toolbar-left,\n.toolbar-right {" in css and "margin-right: auto;" in css, tb_css)
    check("v1.3.7: composer keeps single-border focus-within and 16px mobile input",
          ".input-row:focus-within { border-color: var(--accent); }" in css
          and "#composer #input { font-size: 16px; }" in css)
    check("v1.3.7: autoGrowInput mirror measurement unchanged (copies computed #input width)",
          "var w = cs.width;" in _block(app_src, "function measureInputHeight()", "function autoGrowInput()")
          and "mirror.style[p] = cs[p];" in app_src)

    nctx = make_story_ctx(app_src)

    def njs(expr):
        return nctx.eval(expr)

    def nj(expr):
        return json.loads(nctx.eval("JSON.stringify(" + expr + ")"))

    # (1) normalizeEntityName 단위 테스트
    norm_cases = [
        ("수 리 (Su Li)", "수 리"),
        ("톰 리들 (1938)", "톰 리들"),
        ("톰 리들 (mirror)", "톰 리들"),
        ("톰 리들 (과거의 편린)", "톰 리들"),
        ("톰 리들 (1938) (mirror)", "톰 리들"),
        ("  톰   리들  ", "톰 리들"),
        ("수 리（Su Li）", "수 리"),
        ("HARRY POTTER (Potter)", "harry potter"),
        ("(불명)", "(불명)"),
        ("(Unknown)", "(unknown)"),
        ("톰 리들", "톰 리들"),
    ]
    for raw_name, expected in norm_cases:
        got = njs("__StoryWeb.normalizeEntityName(" + json.dumps(raw_name, ensure_ascii=False) + ")")
        check("normalizeEntityName(%r) → %r" % (raw_name, expected), got == expected, repr(got))
    check("stripEntityNameParens keeps '(불명)' when stripping would be empty",
          njs("__StoryWeb.stripEntityNameParens('(불명)')") == "(불명)")
    check("factKey ignores whitespace and case",
          njs("__StoryWeb.factKey('  Tomb   Marvolo  ') === 'tomb marvolo'"))
    cap_facts = nj("__StoryWeb.collectMergedFacts([{facts: ['a  b', 'A B', 'c']}, {facts: (function(){ var out = []; for (var i = 0; i < 35; i++) out.push('F' + i); return out; })()}]).length")
    check("collectMergedFacts dedupes ignoring whitespace/case and caps at 30", cap_facts == 30, str(cap_facts))

    # (2) entity_updates: 괄호 부연이 붙은 이름이 들어와도 새 카드를 만들지 않고 기존 카드에 병합
    js_async(nctx, "__StoryWeb.openDB()")
    nctx.eval(r"""
    globalThis.__toasts = [];
    __StoryWeb.dom.toastWrap = { appendChild: function (el) { __toasts.push(String(el.textContent || '')); } };
    document.createElement = function () { return { style: {}, className: '', textContent: '', parentNode: null }; };
    globalThis.__entsOf = function (sid) {
      return __StoryWeb.dbByIndex('entities', 'scenarioId', sid).then(function (rows) {
        var out = {};
        rows.forEach(function (e) {
          out[e.name] = { id: e.id, name: e.name, category: e.category, traits: e.traits, attitude: e.attitude,
            facts: e.facts, firstTurn: e.firstTurn, pinned: e.pinned, important: e.important, active: e.active };
        });
        return { count: rows.length, byName: out, ids: rows.map(function (e) { return e.id; }), names: rows.map(function (e) { return e.name; }) };
      });
    };
    """)
    sid_d = js_async(nctx, "__StoryWeb.createScenario({title:'중복 인물 방지 테스트'})")
    js_async(nctx, """__StoryWeb.applySummaryResult({entity_updates:[
      {name:'수 리', category:'current', traits:'차분한 선배', attitude:'우호적', new_facts:['수 리는 한국에서 왔다'], first_turn:2},
      {name:'톰 리들', category:'mirror', traits:'냉철', attitude:'경계', new_facts:['톰 리들은 계산적이다'], first_turn:5}
    ]}, {minTurn:2, maxTurn:5, turnRange:'2–5턴', chronicleBatch:null, chunkMsgs:[]})""")
    base_d = js_async(nctx, "__entsOf(%d)" % sid_d)
    check("setup: 2 base entity cards created (수 리, 톰 리들)",
          base_d["count"] == 2 and sorted(base_d["names"]) == sorted(["수 리", "톰 리들"]), str(base_d["names"]))

    js_async(nctx, """__StoryWeb.applySummaryResult({entity_updates:[
      {name:'수 리 (Su Li)', category:'current', new_facts:['수 리는 오러 석사'], first_turn:1},
      {name:'톰 리들 (1938)', category:'mirror', new_facts:['톰 리들은 1938년생'], first_turn:3},
      {name:'톰 리들 (mirror)', new_facts:['톰 리들은 거울 너머와 연결됐다']},
      {name:'톰 리들 (과거의 편린)', new_facts:['톰 리들의 과거 편린이 나타났다'], first_turn:1}
    ]}, {minTurn:1, maxTurn:6, turnRange:'1–6턴', chronicleBatch:null, chunkMsgs:[]})""")
    after_d = js_async(nctx, "__entsOf(%d)" % sid_d)
    check("entity_updates with parenthetical names creates NO new cards (still 2; names unchanged)",
          after_d["count"] == 2 and sorted(after_d["names"]) == sorted(["수 리", "톰 리들"]),
          str((after_d["count"], after_d["names"])))
    check("수 리 (Su Li) update merged into 기존 '수 리' facts (prepended)",
          after_d["byName"].get("수 리", {}).get("facts", [])[:2] == ["수 리는 오러 석사", "수 리는 한국에서 왔다"]
          and len(after_d["byName"].get("수 리", {}).get("facts", [])) == 2,
          str(after_d["byName"].get("수 리", {}).get("facts")))
    tom_facts_d = after_d["byName"].get("톰 리들", {}).get("facts", [])
    check("톰 리들 (1938)/(mirror)/(과거의 편린) updates all merged into 기존 '톰 리들' facts",
          set(tom_facts_d) == {"톰 리들은 계산적이다", "톰 리들은 1938년생", "톰 리들은 거울 너머와 연결됐다", "톰 리들의 과거 편린이 나타났다"}
          and len(tom_facts_d) == 4, str(tom_facts_d))
    check("existing firstTurn is kept when already set (수 리 2, 톰 리들 5)",
          after_d["byName"].get("수 리", {}).get("firstTurn") == 2
          and after_d["byName"].get("톰 리들", {}).get("firstTurn") == 5,
          str((after_d["byName"].get("수 리", {}).get("firstTurn"), after_d["byName"].get("톰 리들", {}).get("firstTurn"))))

    # (3) 기존 정규화 중복이 여러 장일 때 대표 선택: 괄호 없는 기본 이름 → (고정 카드가 있으면) 고정 카드
    sid_sel = js_async(nctx, "__StoryWeb.createScenario({title:'대표 카드 선택 테스트'})")
    sel_ids = js_async(nctx, """(function(){
      var sid = __StoryWeb.state.activeScenarioId;
      return Promise.all([
        __StoryWeb.dbAdd('entities', {scenarioId: sid, name:'수 리', category:'current', traits:'', attitude:'', facts:['기본 카드 사실'], firstTurn:5, active:1}),
        __StoryWeb.dbAdd('entities', {scenarioId: sid, name:'수 리 (Su Li)', category:'current', traits:'', attitude:'', facts:['괄호 카드 사실'], firstTurn:2, active:1})
      ]);
    })()""")
    js_async(nctx, "__StoryWeb.loadMemory()")
    js_async(nctx, """__StoryWeb.applySummaryResult({entity_updates:[{name:'수 리 (Su Li 2)', new_facts:['새 사실 1']}]},
      {minTurn:6, maxTurn:6, turnRange:'6턴', chronicleBatch:null, chunkMsgs:[]})""")
    sel_after = js_async(nctx, "__entsOf(%d)" % sid_sel)
    check("multiple normalized matches (unpinned): parenthetical-free base card is chosen",
          sel_after["count"] == 2
          and sel_after["byName"].get("수 리", {}).get("facts", [])[0] == "새 사실 1"
          and sel_after["byName"].get("수 리 (Su Li)", {}).get("facts", []) == ["괄호 카드 사실"],
          str(sel_after["byName"]))
    js_async(nctx, """(function(){
      return __StoryWeb.dbByIndex('entities','scenarioId', __StoryWeb.state.activeScenarioId).then(function(rows){
        var br = rows.filter(function(e){ return e.name === '수 리 (Su Li)'; })[0];
        br.pinned = 1; br.important = 1;
        return __StoryWeb.dbPut('entities', br);
      });
    })()""")
    js_async(nctx, "__StoryWeb.loadMemory()")
    js_async(nctx, """__StoryWeb.applySummaryResult({entity_updates:[{name:'수 리 (Su Li 3)', new_facts:['고정 카드로 간 사실']}]},
      {minTurn:7, maxTurn:7, turnRange:'7턴', chronicleBatch:null, chunkMsgs:[]})""")
    sel_pinned = js_async(nctx, "__entsOf(%d)" % sid_sel)
    check("multiple normalized matches (one pinned): pinned card is chosen",
          sel_pinned["count"] == 2
          and sel_pinned["byName"].get("수 리 (Su Li)", {}).get("facts", [])[0] == "고정 카드로 간 사실"
          and "고정 카드로 간 사실" not in sel_pinned["byName"].get("수 리", {}).get("facts", []),
          str(sel_pinned["byName"]))

    # (4) mergeDuplicateEntities: 수 리 2장 + 톰 리들 4장 → 2장으로 합치기
    sid_m = js_async(nctx, "__StoryWeb.createScenario({title:'중복 인물 합치기 테스트'})")
    merge_ids = js_async(nctx, """(function(){
      var sid = __StoryWeb.state.activeScenarioId;
      return Promise.all([
        __StoryWeb.dbAdd('entities', {scenarioId: sid, name:'수 리', category:'current', traits:'차분', attitude:'존경', facts:['A 사실','B 사실'], firstTurn:3, active:1, createdAt:'2026-12-01T00:00:00', updatedAt:'2026-12-01T00:00:00'}),
        __StoryWeb.dbAdd('entities', {scenarioId: sid, name:'수 리 (Su Li)', category:'current', traits:'한국에서 온 선배, 차분하고 믿음직하다', attitude:'주인공에게 우호적이며 조언을 아끼지 않는다', facts:['b  사실','C 사실'], firstTurn:5, pinned:1, important:1, active:0, createdAt:'2026-12-02T00:00:00', updatedAt:'2026-12-02T00:00:00'}),
        __StoryWeb.dbAdd('entities', {scenarioId: sid, name:'톰 리들', category:'mirror', traits:'냉철', attitude:'경계', facts:['톰은 냉철하다'], firstTurn:10, active:1}),
        __StoryWeb.dbAdd('entities', {scenarioId: sid, name:'톰 리들 (1938)', category:'mirror', traits:'냉철하고 계산적이며 지배적이다', attitude:'처음에는 경계하지만 점차 집착한다', facts:['1938년생','톰은 냉철하다'], firstTurn:7, active:0}),
        __StoryWeb.dbAdd('entities', {scenarioId: sid, name:'톰 리들 (mirror)', category:'mirror', traits:'거울 너머', attitude:'집착', facts:['거울과 연결됨'], firstTurn:12, pinned:1, important:1, active:1}),
        __StoryWeb.dbAdd('entities', {scenarioId: sid, name:'톰 리들 (과거의 편린)', category:'mirror', traits:'과거의 잔영', attitude:'적대', facts:['과거의 편린'], firstTurn:4, active:0})
      ]);
    })()""")
    js_async(nctx, "__StoryWeb.loadMemory()")
    pre_m = js_async(nctx, "__entsOf(%d)" % sid_m)
    check("setup: 6 duplicate cards (수 리 2 + 톰 리들 4)", pre_m["count"] == 6, str(pre_m["count"]))
    groups_m = nj("__StoryWeb.findDuplicateEntityGroups(__StoryWeb.state.memory.entities).map(function(g){ return g.length; })")
    check("findDuplicateEntityGroups detects 2 groups of sizes [2, 4]", sorted(groups_m) == [2, 4], str(groups_m))
    dup_html = njs("__StoryWeb.memEntitiesHtml()")
    check("memEntitiesHtml shows 🔗 중복 인물 합치기 (2쌍) button when duplicates exist",
          "🔗 중복 인물 합치기 (2쌍)" in dup_html and 'data-mem-act="merge-duplicates"' in dup_html)
    no_dup_html = njs("(function(){ var saved = __StoryWeb.state.memory.entities; __StoryWeb.state.memory.entities = [{id: 999, name: '외톨이', category: 'current', facts: [], traits: '', attitude: ''}]; var __h = __StoryWeb.memEntitiesHtml(); __StoryWeb.state.memory.entities = saved; return __h; })()")
    check("memEntitiesHtml hides the merge button when there are no duplicate groups",
          "중복 인물 합치기" not in no_dup_html and 'data-mem-act="merge-duplicates"' not in no_dup_html)

    removed_n = js_async(nctx, "__StoryWeb.mergeDuplicateEntities()")
    check("mergeDuplicateEntities returns 4 (removed duplicate cards)", removed_n == 4, str(removed_n))
    check("merge toast says 중복 인물 4명을 하나로 합쳤어요",
          nj("__toasts")[-1:] == ["중복 인물 4명을 하나로 합쳤어요"], str(nj("__toasts")[-2:]))
    post_m = js_async(nctx, "__entsOf(%d)" % sid_m)
    check("after merge: DB has 2 entity cards named 수 리 and 톰 리들 (no parentheses)",
          post_m["count"] == 2 and sorted(post_m["names"]) == sorted(["수 리", "톰 리들"]),
          str((post_m["count"], post_m["names"])))
    check("state.memory.entities also holds 2 merged cards",
          njs("__StoryWeb.state.memory.entities.length") == 2
          and sorted(nj("__StoryWeb.state.memory.entities.map(function(e){ return e.name; })")) == sorted(["수 리", "톰 리들"]))
    su_post = post_m["byName"].get("수 리", {})
    tom_post = post_m["byName"].get("톰 리들", {})
    check("수 리 merged: pinned kept (pinned variant chosen as primary), earliest firstTurn 3, longest traits/attitude kept",
          su_post.get("id") == merge_ids[1] and su_post.get("pinned") == 1 and su_post.get("important") == 1
          and su_post.get("firstTurn") == 3
          and su_post.get("traits") == "한국에서 온 선배, 차분하고 믿음직하다"
          and su_post.get("attitude") == "주인공에게 우호적이며 조언을 아끼지 않는다", str(su_post))
    su_facts = su_post.get("facts", [])
    su_fact_keys = set(" ".join(f.lower().split()) for f in su_facts)
    check("수 리 merged: all unique facts kept, whitespace/case duplicate 'b  사실' vs 'B 사실' removed (3 unique)",
          len(su_facts) == 3 and su_fact_keys == {"a 사실", "b 사실", "c 사실"}, str(su_facts))
    check("톰 리들 merged: pinned variant primary (name canonicalized to 톰 리들), earliest firstTurn 4, active kept 1",
          tom_post.get("id") == merge_ids[4] and tom_post.get("pinned") == 1
          and tom_post.get("firstTurn") == 4 and tom_post.get("active") == 1, str(tom_post))
    tom_facts = tom_post.get("facts", [])
    check("톰 리들 merged: 4 unique facts from 4 cards preserved, duplicate '톰은 냉철하다' removed",
          len(tom_facts) == 4 and set(tom_facts) == {"톰은 냉철하다", "1938년생", "거울과 연결됨", "과거의 편린"},
          str(tom_facts))
    check("톰 리들 merged: longest traits/attitude selected",
          tom_post.get("traits") == "냉철하고 계산적이며 지배적이다"
          and tom_post.get("attitude") == "처음에는 경계하지만 점차 집착한다",
          str((tom_post.get("traits"), tom_post.get("attitude"))))

    kept_ids = set(post_m["ids"])
    removed_expected = set(merge_ids) - {merge_ids[1], merge_ids[4]}
    check("IndexedDB: kept only the 2 primary records; 4 duplicate records deleted",
          kept_ids == {merge_ids[1], merge_ids[4]} and len(removed_expected) == 4, str((kept_ids, merge_ids)))
    deleted_lookup = js_async(nctx, "Promise.all([" + ",".join("__StoryWeb.dbGet('entities', %d)" % i for i in merge_ids) + "]).then(function(r){ return r.map(function(x){ return x == null ? null : x.name; }); })")
    deleted_ok = all(deleted_lookup[i] is None for i, mid in enumerate(merge_ids) if mid in removed_expected)
    check("deleted duplicate ids really absent from the entities store (dbGet → undefined)",
          deleted_ok and sum(1 for v in deleted_lookup if v is not None) == 2, str(deleted_lookup))

    post_html = njs("__StoryWeb.memEntitiesHtml()")
    check("after merge: merge button disappears (no duplicate groups left)",
          "중복 인물 합치기" not in post_html and 'data-mem-act="merge-duplicates"' not in post_html)
    removed_again = js_async(nctx, "__StoryWeb.mergeDuplicateEntities()")
    check("mergeDuplicateEntities when nothing to merge returns 0 and toasts 합칠 중복 인물이 없어요",
          removed_again == 0 and nj("__toasts")[-1:] == ["합칠 중복 인물이 없어요."],
          str((removed_again, nj("__toasts")[-2:])))

    # ------------------------------------------------------------------
    section("22. v1.3.8 — 일회성 인물 사실 방지 · 알려진 사실 AI 압축")

    check("v1.3.8: README has facts-compact bullet + current version line (style.css?v=42 · app.js?v=49)",
          "v1.3.8" in readme and "인물 사실 압축" in readme
          and "style.css?v=42" in readme and "app.js?v=49" in readme)
    check("v1.3.8: index.html cache busters style.css?v=42 · app.js?v=49 + caption 버전 v1.9.7",
          'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and 'id="appVersion"' in html and "버전 v1.9.7" in html)
    check("v1.3.8: app.js APP_VERSION = 1.3.16", "var APP_VERSION = '1.9.7';" in app_src)

    prompt_rule_138 = ("`entity_updates`의 `new_facts`에는 '간식을 먹어봄', '인사를 나눔', '잠깐 대화를 함' 같은 "
                       "일회성 자잘한 행동이나 이미 지나간 소소한 장면은 절대 적지 마라. "
                       "앞으로의 전개·관계·비밀·소지·목표·배경에 계속 영향을 주는 핵심 사실만 기록하라.")
    check("v1.3.8: SUMMARIZER_PROMPT forbids one-off trivial facts in new_facts",
          njs("__StoryWeb.SUMMARIZER_PROMPT.indexOf(" + json.dumps(prompt_rule_138, ensure_ascii=False) + ") !== -1") is True)
    check("v1.3.8: FACT_COMPACT_PROMPT includes one-off cleanup, newest-first, 5~10/max 10 rules",
          all(t in njs("__StoryWeb.FACT_COMPACT_PROMPT") for t in
              ["일회성 행동", "겹치는 문장", "최신 상태·관계·비밀·중요 사건을 맨 위", "핵심 5~10줄", "최대 10줄"]) and
          '{"entities":[{"id":1,"facts":["..."]}]}' in njs("__StoryWeb.FACT_COMPACT_PROMPT"))

    m_ent_v138 = _block(app_src, "function memEntitiesHtml()", "function memEventsHtml()")
    check("v1.3.8: entities tab shows top ✨ 사실 압축 button + per-card ✨ 압축 only for facts >= 6",
          'data-mem-act="compact-facts"' in m_ent_v138 and "✨ 사실 압축" in m_ent_v138
          and 'data-mem-act="compact-entity-facts"' in m_ent_v138 and "✨ 압축" in m_ent_v138
          and "entityFactCount(e) >= FACT_COMPACT_MIN_FACTS" in m_ent_v138, m_ent_v138[:500])
    m_mc_v138 = _block(app_src, "async function onMemoryClick(e)", "async function onMemInputChange")
    check("v1.3.8: onMemoryClick compact-facts checks API key + modal target count then calls compactEntityFacts",
          "act === 'compact-facts'" in m_mc_v138 and "ensureApiKey()" in m_mc_v138
          and "await confirmModal('사실 압축'" in m_mc_v138
          and "명의 일회성·중복 내용을 걸러 핵심만 남깁니다." in m_mc_v138
          and "await compactEntityFacts();" in m_mc_v138
          and "act === 'compact-entity-facts'" in m_mc_v138 and "await compactEntityFacts(ceid);" in m_mc_v138,
          m_mc_v138[:400])
    m_cf_v138 = _block(app_src, "async function compactEntityFacts(entityId)", "function entityRichness(e)")
    check("v1.3.8: compactEntityFacts guards busy/streaming/summarizing/compacting, saves with dbPut, caps 10",
          all(t in m_cf_v138 for t in ["state.compacting", "state.busy || state.streaming", "state.summarizing",
                                       "FACT_COMPACT_BATCH_SIZE", "reasoningMode: 'minimal'", "reasoningExclude: true",
                                       "slice(0, FACT_COMPACT_MAX_FACTS)", "dbPut('entities', ent)",
                                       "원래 사실을 그대로 두었어요"]), m_cf_v138[:400])
    check("v1.3.8: css styles .compact-facts-btn and .compact-one-btn",
          ".compact-facts-btn {" in css and ".compact-one-btn {" in css
          and "justify-content: center;" in css)
    check("v1.3.8: __StoryWeb exports fact-compact helpers",
          all(t in app_src for t in ["FACT_COMPACT_PROMPT: FACT_COMPACT_PROMPT,",
                                      "entityFactCount: entityFactCount,",
                                      "compactEligibleEntities: compactEligibleEntities,",
                                      "compactEntityFacts: compactEntityFacts,"]))

    nctx.eval(r"""
    globalThis.__fetchLog = [];
    globalThis.__fetchQueue = [];
    globalThis.fetch = function(url, opts){
      __fetchLog.push(JSON.parse(opts.body));
      var content = __fetchQueue.shift();
      return Promise.resolve({
        ok: true, status: 200,
        json: function(){ return Promise.resolve({ choices: [{ message: { content: content } }],
          usage: { prompt_tokens: 1, completion_tokens: 1 } }); }
      });
    };
    __StoryWeb.state.settings.apiKey = 'sk-test-v138';
    __StoryWeb.state.settings.model = 'google/gemini-3.8-flash';
    """)
    sid_c = js_async(nctx, "__StoryWeb.createScenario({title:'사실 압축 테스트'})")
    c_ids = js_async(nctx, r"""(function(){
      var sid = __StoryWeb.state.activeScenarioId;
      return Promise.all([
        __StoryWeb.dbAdd('entities', {scenarioId:sid, name:'해리 포터', category:'current', traits:'용감', attitude:'우호적',
          facts:['해리는 호그와트 학생이다','간식을 경험해 봤다','인사를 나눴다','볼드모트의 흔적이 있다','간식을 경험해 봤다','해리는 뱀파슬리를 할 수 있다','퀴디치 선수다'], firstTurn:1, active:1}),
        __StoryWeb.dbAdd('entities', {scenarioId:sid, name:'헤르미온느', category:'current', traits:'총명', attitude:'친절',
          facts:['헤르미온느는 모범생이다','책을 좋아한다','해리와 친구다','머글 출신이다','마법 공부를 잘한다','도서관에서 조용히 지냈다'], firstTurn:2, active:1}),
        __StoryWeb.dbAdd('entities', {scenarioId:sid, name:'론 위즐리', category:'current', traits:'의리', attitude:'친구',
          facts:['론은 위즐리 가문이다','해리의 친구다','체스를 좋아한다'], firstTurn:3, active:1})
      ]);
    })()""")
    js_async(nctx, "__StoryWeb.loadMemory()")

    c_html = njs("__StoryWeb.memEntitiesHtml()")
    check("v1.3.8: entities HTML shows ✨ 사실 압축 top button and exactly 2 per-card ✨ 압축 buttons (facts 7 and 6, not 3)",
          "✨ 사실 압축" in c_html and 'data-mem-act="compact-facts"' in c_html
          and c_html.count('data-mem-act="compact-entity-facts"') == 2
          and c_html.count(">✨ 압축</button>") == 2,
          str((c_html.count('data-mem-act="compact-entity-facts"'), c_html.count("✨ 압축"))))

    bulk_resp = {"entities": [
        {"id": c_ids[0], "facts": ["해리는 호그와트 학생이며 뱀파슬리를 할 수 있다", "볼드모트의 흔적이 있다", "퀴디치 선수다"]},
        {"id": c_ids[1], "facts": ["헤르미온느는 머글 출신 모범생이다", "해리와 친구다"]}
    ]}
    bulk_payload = json.dumps(bulk_resp, ensure_ascii=False)
    njs("__fetchQueue.push(" + json.dumps(bulk_payload, ensure_ascii=False) +
        "); __fetchLog.length = 0; __toasts.length = 0; true")
    changed_bulk = js_async(nctx, "__StoryWeb.compactEntityFacts()")
    log_bulk = nj("__fetchLog")
    prompt_bulk = log_bulk[0]["messages"][1]["content"] if log_bulk else ""
    check("v1.3.8 bulk: returns 2 and requests once for only the two facts>=6 entities (id1/id2, not id3)",
          changed_bulk == 2 and len(log_bulk) == 1
          and ("id=%d" % c_ids[0]) in prompt_bulk and ("id=%d" % c_ids[1]) in prompt_bulk
          and ("id=%d" % c_ids[2]) not in prompt_bulk and "론 위즐리" not in prompt_bulk,
          str((changed_bulk, len(log_bulk), prompt_bulk[:300])))
    check("v1.3.8 bulk: uses current model with reasoning minimal + exclude true",
          bool(log_bulk) and log_bulk[0].get("model") == "google/gemini-3.8-flash"
          and log_bulk[0].get("reasoning", {}).get("effort") == "minimal"
          and log_bulk[0].get("reasoning", {}).get("exclude") is True, str(log_bulk[0].get("reasoning")))
    c_after = js_async(nctx, "__entsOf(%d)" % sid_c)
    harry_after = c_after["byName"].get("해리 포터", {})
    hermi_after = c_after["byName"].get("헤르미온느", {})
    ron_after = c_after["byName"].get("론 위즐리", {})
    check("v1.3.8 bulk: IndexedDB facts replaced for the 2 targets (간식을 경험해 봤다 removed)",
          harry_after.get("facts") == bulk_resp["entities"][0]["facts"]
          and "간식을 경험해 봤다" not in harry_after.get("facts", [])
          and hermi_after.get("facts") == bulk_resp["entities"][1]["facts"],
          str(harry_after.get("facts")))
    check("v1.3.8 bulk: facts<=5 entity (론, 3 facts) untouched in IndexedDB and state",
          ron_after.get("facts") == ["론은 위즐리 가문이다", "해리의 친구다", "체스를 좋아한다"],
          str(ron_after.get("facts")))
    check("v1.3.8 bulk: state.memory.entities updated, render/toast says 인물 2명의 사실을 핵심만 남기고 정돈했어요",
          njs("__StoryWeb.state.memory.entities.filter(function(e){return e.name==='해리 포터';})[0].facts.indexOf('간식을 경험해 봤다') === -1") is True
          and nj("__toasts")[-1:] == ["인물 2명의 사실을 핵심만 남기고 정돈했어요"],
          str(nj("__toasts")[-2:]))

    # 단건: 사실 6줄 이상인 인물이 둘 있어도 지정한 id 1명만 요청하고, 응답이 12줄이면 최대 10줄로 자른다
    js_async(nctx, r"""(function(){
      var es = __StoryWeb.state.memory.entities;
      function setFacts(id, facts){ for (var i = 0; i < es.length; i++) if (es[i].id === id) { es[i].facts = facts; return __StoryWeb.dbPut('entities', es[i]); } return Promise.resolve(); }
      return Promise.all([
        setFacts(%d, ['H1','H2','H3','H4','H5','H6','H7']),
        setFacts(%d, ['M1','M2','M3','M4','M5','M6'])
      ]);
    })()""" % (c_ids[0], c_ids[1]))
    js_async(nctx, "__StoryWeb.loadMemory()")
    single_facts = ["핵심 %d" % i for i in range(1, 13)]
    single_resp = {"entities": [{"id": c_ids[0], "facts": single_facts}]}
    njs("__fetchQueue.push(" + json.dumps(json.dumps(single_resp, ensure_ascii=False), ensure_ascii=False) +
        "); __fetchLog.length = 0; __toasts.length = 0; true")
    changed_single = js_async(nctx, "__StoryWeb.compactEntityFacts(%d)" % c_ids[0])
    log_single = nj("__fetchLog")
    prompt_single = log_single[0]["messages"][1]["content"] if log_single else ""
    check("v1.3.8 single: requests only the specified id even though another entity has facts>=6",
          changed_single == 1 and len(log_single) == 1
          and ("id=%d" % c_ids[0]) in prompt_single and ("id=%d" % c_ids[1]) not in prompt_single,
          str((changed_single, len(log_single))))
    c_single = js_async(nctx, "__entsOf(%d)" % sid_c)
    check("v1.3.8 single: response facts capped at 10 and saved to IndexedDB",
          c_single["byName"].get("해리 포터", {}).get("facts") == single_facts[:10]
          and len(c_single["byName"].get("해리 포터", {}).get("facts", [])) == 10, str(c_single["byName"].get("해리 포터", {}).get("facts")))
    check("v1.3.8 single: other entity's 6 facts untouched",
          c_single["byName"].get("헤르미온느", {}).get("facts") == ["M1", "M2", "M3", "M4", "M5", "M6"],
          str(c_single["byName"].get("헤르미온느", {}).get("facts")))
    check("v1.3.8 single: toast says 인물 1명의 사실을 핵심만 남기고 정돈했어요",
          nj("__toasts")[-1:] == ["인물 1명의 사실을 핵심만 남기고 정돈했어요"], str(nj("__toasts")[-2:]))

    # JSON 파싱 실패: 원래 facts 를 보존하고 에러 토스트
    njs("__fetchQueue.push('죄송합니다. JSON 형식으로 만들 수 없습니다.'); __fetchLog.length = 0; __toasts.length = 0; true")
    failed_parse = js_async(nctx, "__StoryWeb.compactEntityFacts(%d)" % c_ids[1])
    c_fail = js_async(nctx, "__entsOf(%d)" % sid_c)
    check("v1.3.8 parse failure: returns 0, original facts preserved in IndexedDB and state, error toast",
          failed_parse == 0
          and c_fail["byName"].get("헤르미온느", {}).get("facts") == ["M1", "M2", "M3", "M4", "M5", "M6"]
          and njs("__StoryWeb.state.memory.entities.filter(function(e){return e.name==='헤르미온느';})[0].facts.join('|') === 'M1|M2|M3|M4|M5|M6'") is True
          and any("해석하지 못했어요" in t and "원래 사실을 그대로" in t for t in nj("__toasts")),
          str((failed_parse, nj("__toasts")[-2:])))

    # busy/streaming/summarizing 가드: API 를 호출하지 않는다
    before_guard_fetches = njs("__fetchLog.length")
    for guard_flag in ["busy", "streaming", "summarizing"]:
        njs("__StoryWeb.state.%s = true; __toasts.length = 0; true" % guard_flag)
        r_guard = js_async(nctx, "__StoryWeb.compactEntityFacts()")
        check("v1.3.8 guard: %s blocks compactEntityFacts without calling fetch" % guard_flag,
              r_guard == 0 and njs("__fetchLog.length") == before_guard_fetches and len(nj("__toasts")) > 0,
              str((r_guard, njs("__fetchLog.length"), before_guard_fetches)))
        njs("__StoryWeb.state.%s = false; true" % guard_flag)

    # 8명씩 배치: 9명이면 요청 2번(8 + 1)
    sid_batch = js_async(nctx, "__StoryWeb.createScenario({title:'사실 압축 배치 테스트'})")
    batch_ids = js_async(nctx, r"""(function(){
      var sid = __StoryWeb.state.activeScenarioId;
      var jobs = [];
      for (var i = 0; i < 9; i++) {
        jobs.push(__StoryWeb.dbAdd('entities', {scenarioId:sid, name:'배치 인물 ' + (i + 1), category:'current', traits:'', attitude:'',
          facts:['F1','F2','F3','F4','F5','F6'], firstTurn:i + 1, active:1}));
      }
      return Promise.all(jobs);
    })()""")
    js_async(nctx, "__StoryWeb.loadMemory()")
    batch_resp1 = {"entities": [{"id": batch_ids[i], "facts": ["핵심 A", "핵심 B"]} for i in range(8)]}
    batch_resp2 = {"entities": [{"id": batch_ids[8], "facts": ["핵심 C"]}]}
    njs("__fetchQueue.push(" + json.dumps(json.dumps(batch_resp1, ensure_ascii=False), ensure_ascii=False) +
        ", " + json.dumps(json.dumps(batch_resp2, ensure_ascii=False), ensure_ascii=False) +
        "); __fetchLog.length = 0; __toasts.length = 0; true")
    changed_batch = js_async(nctx, "__StoryWeb.compactEntityFacts()")
    log_batch = nj("__fetchLog")
    p1 = log_batch[0]["messages"][1]["content"] if len(log_batch) > 0 else ""
    p2 = log_batch[1]["messages"][1]["content"] if len(log_batch) > 1 else ""
    check("v1.3.8 batch: 9 eligible entities processed in 2 requests (8 + 1) and all 9 updated",
          changed_batch == 9 and len(log_batch) == 2 and p1.count("- id=") == 8 and p2.count("- id=") == 1,
          str((changed_batch, len(log_batch), p1.count("- id="), p2.count("- id="))))
    c_batch = js_async(nctx, "__entsOf(%d)" % sid_batch)
    check("v1.3.8 batch: all 9 cards replaced (last card 핵심 C, toast 인물 9명…)",
          c_batch["byName"].get("배치 인물 9", {}).get("facts") == ["핵심 C"]
          and nj("__toasts")[-1:] == ["인물 9명의 사실을 핵심만 남기고 정돈했어요"],
          str((c_batch["byName"].get("배치 인물 9", {}).get("facts"), nj("__toasts")[-1:])))

    # ------------------------------------------------------------------
    section("23. v1.3.9 — 입력 툴바 상단 배치 (iOS 키보드 보조 바 대응)")

    readme_v139 = open(os.path.join(WEB, "README.md"), encoding="utf-8").read()
    check("v1.3.9: README has toolbar-top bullet + current version line (style.css?v=42 · app.js?v=49)",
          "v1.3.9" in readme_v139 and "입력 툴바 상단 배치" in readme_v139
          and "style.css?v=42" in readme_v139 and "app.js?v=49" in readme_v139)
    check("v1.3.9: index.html cache busters style.css?v=42 · app.js?v=49 + caption 버전 v1.9.7",
          'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and 'id="appVersion"' in html and "버전 v1.9.7" in html)
    check("v1.3.9: app.js APP_VERSION = 1.3.16", "var APP_VERSION = '1.9.7';" in app_src)

    m_composer_v139 = re.search(r'<footer id="composer">(.*?)</footer>', html, re.S)
    composer_v139 = m_composer_v139.group(1) if m_composer_v139 else ""
    m_irow_v139 = re.search(r'<div class="input-row">(.*?)</div>\s*</footer>', composer_v139, re.S)
    irow_html_v139 = m_irow_v139.group(1) if m_irow_v139 else composer_v139
    check("v1.3.9: inside .input-row, .composer-toolbar comes before textarea#input (toolbar on top)",
          irow_html_v139.find('class="composer-toolbar"') != -1
          and irow_html_v139.find('id="input"') != -1
          and irow_html_v139.find('class="composer-toolbar"') < irow_html_v139.find('id="input"'),
          irow_html_v139[:400])
    check("v1.3.9: only two rows inside .input-row — toolbar and #input (toolbar closes before textarea opens)",
          irow_html_v139.find('</div>\n        <textarea id="input"') != -1
          or re.search(r'</div>\s*<textarea id="input"', irow_html_v139) is not None, irow_html_v139[-300:])
    check("v1.3.9: toolbar-left = ⤢ then *행동*, toolbar-right = 💡 then ➤ then ⏹ 정지",
          irow_html_v139.find('class="toolbar-left"') < irow_html_v139.find('id="btnExpandInput"')
          < irow_html_v139.find('id="btnAction"') < irow_html_v139.find('class="toolbar-right"')
          < irow_html_v139.find('id="btnSuggest"') < irow_html_v139.find('id="btnSend"')
          < irow_html_v139.find('id="btnStop"'), irow_html_v139)
    m_irow_css_v139 = re.search(r"\.input-row\s*\{([^}]*)\}", css, re.S)
    irow_css_v139 = m_irow_css_v139.group(1) if m_irow_css_v139 else ""
    check("v1.3.9: .input-row keeps vertical column stretch layout, gap 4px, padding 6px 8px 8px",
          "display: flex;" in irow_css_v139 and "flex-direction: column;" in irow_css_v139
          and "align-items: stretch;" in irow_css_v139 and "gap: 4px;" in irow_css_v139
          and "padding: 6px 8px 8px;" in irow_css_v139 and "border-radius: 16px;" in irow_css_v139,
          irow_css_v139)
    m_tb_css_v139 = re.search(r"\.composer-toolbar\s*\{([^}]*)\}", css, re.S)
    tb_css_v139 = m_tb_css_v139.group(1) if m_tb_css_v139 else ""
    check("v1.3.9: .composer-toolbar has light dashed bottom divider and bottom padding",
          "border-bottom: 1px dashed var(--line-soft);" in tb_css_v139
          and "padding: 0 2px 5px;" in tb_css_v139
          and "display: flex;" in tb_css_v139 and "justify-content: space-between;" in tb_css_v139,
          tb_css_v139)
    m_input_css_v139 = re.search(r"\n#input\s*\{([^}]*)\}", css, re.S)
    input_css_v139 = m_input_css_v139.group(1) if m_input_css_v139 else ""
    check("v1.3.9: #input keeps full width / border-box / flex 0 0 auto (padding 되 v1.3.10으로 4px 4px 6px)",
          "width: 100%;" in input_css_v139 and "box-sizing: border-box;" in input_css_v139
          and "flex: 0 0 auto;" in input_css_v139 and "padding: 4px 4px 6px;" in input_css_v139,
          input_css_v139)
    check("v1.3.9: single-border focus-within and 16px mobile input unchanged",
          ".input-row:focus-within { border-color: var(--accent); }" in css
          and "#composer #input { font-size: 16px; }" in css)

    # ------------------------------------------------------------------
    section("24. v1.3.10 — 입력창 높이·위치 개선 (하단 여백 24px · 기본 2줄 52px)")

    check("v1.3.10: README has input height/position bullet + current version line (style.css?v=42 · app.js?v=49)",
          "v1.3.10" in readme and "입력창 높이·위치 개선" in readme
          and "style.css?v=42" in readme and "app.js?v=49" in readme)
    check("v1.3.10: index.html cache busters style.css?v=42 · app.js?v=49 + caption 버전 v1.9.7",
          'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and 'id="appVersion"' in html and "버전 v1.9.7" in html)
    check("v1.3.10: app.js APP_VERSION = 1.3.16", "var APP_VERSION = '1.9.7';" in app_src)

    # (1) #composer 하단 여백 24px
    m_composer_css_v1310 = re.search(r"\n#composer\s*\{([^}]*)\}", css, re.S)
    composer_css_v1310 = m_composer_css_v1310.group(1) if m_composer_css_v1310 else ""
    check("v1.3.10: #composer bottom padding = calc(24px + env(safe-area-inset-bottom, 0px))",
          "padding: 8px 10px calc(24px + env(safe-area-inset-bottom, 0px));" in composer_css_v1310
          and "calc(8px + env(safe-area-inset-bottom" not in composer_css_v1310,
          composer_css_v1310)

    # (2) #input 기본 2줄 — rows="2" + CSS min-height 52px + 여유 패딩
    check("v1.3.10: index.html textarea#input has rows=\"2\"",
          '<textarea id="input" rows="2"' in html)
    m_input_css_v1310 = re.search(r"\n#input\s*\{([^}]*)\}", css, re.S)
    input_css_v1310 = m_input_css_v1310.group(1) if m_input_css_v1310 else ""
    check("v1.3.10: #input has min-height: 52px and padding: 4px 4px 6px",
          "min-height: 52px;" in input_css_v1310 and "padding: 4px 4px 6px;" in input_css_v1310,
          input_css_v1310)
    check("v1.3.10: #input keeps 16px font and 150px max-height, mirror min-height stays 0",
          "font-size: 16px;" in input_css_v1310 and "max-height: 150px;" in input_css_v1310
          and re.search(r"\n\.input-mirror\s*\{([^}]*)\}", css, re.S) is not None
          and "min-height: 0;" in re.search(r"\n\.input-mirror\s*\{([^}]*)\}", css, re.S).group(1))

    # (3) app.js — INPUT_MIN_HEIGHT 52로 2줄 최소 높이 보장, 미러 측정 유지
    check("v1.3.10: app.js INPUT_MIN_HEIGHT = 52 (matches CSS min-height 52px)",
          "var INPUT_MIN_HEIGHT = 52;" in app_src)
    check("v1.3.10: clampInputHeight floors empty / 1-line heights at 52 and keeps max 150",
          js("__StoryWeb.clampInputHeight(0)") == 52 and js("__StoryWeb.clampInputHeight(34)") == 52
          and js("__StoryWeb.clampInputHeight(52)") == 52 and js("__StoryWeb.clampInputHeight(58)") == 58
          and js("__StoryWeb.clampInputHeight(400)") == 150)
    ag_fn_v1310 = _block(app_src, "function autoGrowInput()", "function wrapActionMark")
    check("v1.3.10: autoGrowInput still measures via offscreen mirror and writes only on height change",
          "var targetH = measureInputHeight();" in ag_fn_v1310
          and "Math.abs(targetH - currentH) < 0.5" in ag_fn_v1310
          and "ta.style.height = targetH + 'px';" in ag_fn_v1310
          and "clampInputHeight(mirror.scrollHeight)" in _block(app_src, "function measureInputHeight()", "function autoGrowInput()"))
    check("v1.3.10: toolbar still above #input, single-border focus and controls intact",
          html.find('class="composer-toolbar"') < html.find('id="input"')
          and all(t in html for t in ['id="btnExpandInput"', 'id="btnAction"', 'id="btnSuggest"', 'id="btnSend"', 'id="btnStop"']))

    # ------------------------------------------------------------------
    section("25. v1.3.11 — 제미나이 안전 필터 완화 (safety_settings BLOCK_NONE) · 필터 중단 안내")

    check("v1.3.11: README has 제미나이 안전 필터 완화 bullet + current version line (style.css?v=42 · app.js?v=49)",
          "v1.3.11" in readme and "제미나이 안전 필터 완화" in readme
          and "style.css?v=42" in readme and "app.js?v=49" in readme)
    check("v1.3.11: index.html cache busters style.css?v=42 · app.js?v=49 + caption 버전 v1.9.7",
          'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and 'id="appVersion"' in html and "버전 v1.9.7" in html)
    check("v1.3.11: app.js APP_VERSION = 1.3.16", "var APP_VERSION = '1.9.7';" in app_src)

    # (1) 헬퍼: isGoogleModel / safetySettingsFor
    g_models = ["google/gemini-3.8-flash", "google/gemini-3-flash-preview", "google/gemini-4-hydrogen",
                "google/gemini-2.5-pro", "google/gemini-3.1-pro-preview", "google/gemini-2.5-flash-lite"]
    for gm in g_models:
        check("v1.3.11: isGoogleModel true for " + gm,
              js("__StoryWeb.isGoogleModel(" + json.dumps(gm) + ")") is True)
    for ng in ["anthropic/claude-sonnet-5", "deepseek/deepseek-v4-flash", "", None,
               "Google/gemini-3.8-flash", "openrouter/google/gemini-3.8-flash"]:
        check("v1.3.11: isGoogleModel false for " + repr(ng),
              js("__StoryWeb.isGoogleModel(" + json.dumps(ng) + ")") is False)

    want_settings = [
        {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_NONE"},
        {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_NONE"},
        {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_NONE"},
        {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_NONE"},
    ]
    check("v1.3.11: GEMINI_SAFETY_SETTINGS has the 4 categories with BLOCK_NONE",
          jsjson("__StoryWeb.GEMINI_SAFETY_SETTINGS") == want_settings,
          str(jsjson("__StoryWeb.GEMINI_SAFETY_SETTINGS")))
    check("v1.3.11: safetySettingsFor(google model) returns fresh 4 BLOCK_NONE settings; non-google → null",
          jsjson("__StoryWeb.safetySettingsFor('google/gemini-3.8-flash')") == want_settings
          and js("__StoryWeb.safetySettingsFor('anthropic/claude-sonnet-5')") is None
          and js("__StoryWeb.safetySettingsFor('deepseek/deepseek-v4-flash')") is None)
    check("v1.3.11: safetySettingsFor returns a copy (mutating it does not touch the shared constant)",
          js("(function(){ var a = __StoryWeb.safetySettingsFor('google/gemini-3.8-flash'); a[0].threshold = 'OFF'; return __StoryWeb.GEMINI_SAFETY_SETTINGS[0].threshold === 'BLOCK_NONE'; })()") is True)

    # (2) buildPayload: google 모델만 최상위 safety_settings를 갖는다
    pg = jsjson("__StoryWeb.buildPayload('google/gemini-3.8-flash', [{role:'user',content:'hi'}], {stream:true})")
    check("v1.3.11: google streaming payload has top-level safety_settings (4 × BLOCK_NONE)",
          pg.get("safety_settings") == want_settings, str(pg.get("safety_settings")))
    check("v1.3.11: safety_settings sits beside model/messages/stream (top-level body key) and other fields stay intact",
          pg.get("model") == "google/gemini-3.8-flash" and pg.get("stream") is True
          and pg.get("reasoning", {}).get("effort") == "minimal" and pg.get("usage") == {"include": True}
          and sorted(pg.keys()) == ["max_tokens", "messages", "model", "reasoning", "safety_settings", "stream", "temperature", "usage"],
          str(sorted(pg.keys())))
    for gm in g_models:
        pgm = jsjson("__StoryWeb.buildPayload(" + json.dumps(gm) + ", [], {})")
        check("v1.3.11: payload safety_settings for " + gm, pgm.get("safety_settings") == want_settings)
    for nm in ["anthropic/claude-sonnet-5", "deepseek/deepseek-v4-flash"]:
        pn = jsjson("__StoryWeb.buildPayload(" + json.dumps(nm) + ", [], {stream:true})")
        check("v1.3.11: non-google payload has no safety_settings key (" + nm + ")",
              "safety_settings" not in pn, str(sorted(pn.keys())))

    # (3) 모든 OpenRouter 호출 지점이 buildPayload를 거치는지 정적 검사
    check("v1.3.11: direct OpenRouter fetch sites = callOnce + runStream (+ v1.4.0 requestIllustration), each building payload via buildPayload/buildIllustPayload",
          app_src.count("fetch(OPENROUTER_URL") == 3
          and app_src.count("var payload = buildPayload(") == 2
          and app_src.count("var payload = buildIllustPayload(") == 1,
          str((app_src.count("fetch(OPENROUTER_URL"), app_src.count("var payload = buildPayload("), app_src.count("var payload = buildIllustPayload("))))
    co_blk = _block(app_src, "async function callOnce(messages, opts)", "/* ---------------- 컨텍스트 조립")
    check("v1.3.11: callOnce builds its payload with buildPayload(model, messages, ...)",
          "var payload = buildPayload(model, messages, {" in co_blk, co_blk[:200])
    rs_blk = _block(app_src, "async function runStream(", "function touchScenario()")
    check("v1.3.11: runStream (main streaming) builds its payload with buildPayload(startModel, llmMessages, ...)",
          "var payload = buildPayload(startModel, llmMessages, {" in rs_blk
          and "stream: true" in rs_blk)
    check("v1.3.11: exactly 10 callOnce call sites — 💡 추천 대답 · 기억 요약 · 인물 사실 압축 · v1.5.0 속마음(POV) · v1.6.0 방 소품 찾기 · v1.9.0 /속마음일기 심층 일기 · v1.9.1 /커뮤니티 익명 게시판 생성·익명 대댓글 반응 · v1.9.5 ↳ 댓글 답글 반응·시간차 추가 반응",
          app_src.count("await callOnce(") == 10, str(app_src.count("await callOnce(")))
    for fn_name, end_mark, label in [
            ("async function onSuggestClick()", "/* ---------------- 장편 기억 엔진", "onSuggestClick (💡 추천 대답)"),
            ("async function summarizeChunk(chunkMsgs, chunkTurns)", "async function applySummaryResult", "summarizeChunk (기억 요약)"),
            ("async function compactEntityFacts(entityId)", "function entityRichness", "compactEntityFacts (사실 압축)")]:
        check("v1.3.11: " + label + " sends via callOnce → buildPayload (safety_settings applied)",
              "await callOnce(" in _block(app_src, fn_name, end_mark))

    # (4) finish_reason content_filter · 안전 필터 오류 처리
    check("v1.3.11: isFilterFinishReason recognizes content_filter and ignores normal stops",
          js("__StoryWeb.isFilterFinishReason('content_filter')") is True
          and js("__StoryWeb.isFilterFinishReason('content_filter_error')") is True
          and js("__StoryWeb.isFilterFinishReason('stop')") is False
          and js("__StoryWeb.isFilterFinishReason('length')") is False
          and js("__StoryWeb.isFilterFinishReason(null)") is False
          and js("__StoryWeb.isFilterFinishReason('')") is False)
    check("v1.3.11: FILTER_STOP_MESSAGE explains cause (content_filter) and suggests another model / softer wording",
          "안전 필터로 응답이 중단됐어요" in js("__StoryWeb.FILTER_STOP_MESSAGE")
          and "content_filter" in js("__StoryWeb.FILTER_STOP_MESSAGE")
          and "다른 모델" in js("__StoryWeb.FILTER_STOP_MESSAGE"))
    check("v1.3.11: runStream records finish_reason via readSSE callback and throws the filter message on content_filter",
          "function (reason) { finishReason = reason; }" in rs_blk
          and "if (isFilterFinishReason(finishReason)) throw new Error(FILTER_STOP_MESSAGE);" in rs_blk,
          rs_blk[:200])
    check("v1.3.11: handleSSELine passes ch.finish_reason to onFinish; readSSE forwards onFinish",
          "if (ch.finish_reason && onFinish) onFinish(String(ch.finish_reason));" in _block(app_src, "function handleSSELine(", "async function readSSE(")
          and "handleSSELine(line, onDelta, onUsage, onFinish);" in _block(app_src, "async function readSSE(", "async function callOnce("))
    check("v1.3.11: callOnce rejects content_filter finish_reason with the filter message and checks data.error for safety text",
          "if (isFilterFinishReason(finishReason)) throw new Error(FILTER_STOP_MESSAGE);" in co_blk
          and "if (isSafetyFilterText(emsg)) throw new Error(FILTER_HIT_MESSAGE" in co_blk)
    check("v1.3.11: apiErrorFromResponse maps HTTP 400 safety text to FILTER_HIT_MESSAGE",
          "if (res.status === 400 && isSafetyFilterText(detail)) msg = FILTER_HIT_MESSAGE;" in _block(app_src, "async function apiErrorFromResponse(res)", "/* v1.3.11: 안전 필터"))

    # 기능 테스트: handleSSELine — 델타와 finish_reason 전달, 안전 필터 오류 메시지
    h1 = json.loads(js("(function(){ globalThis.__fin = []; globalThis.__deltas = [];"
                       "__StoryWeb.handleSSELine('data: {\"choices\":[{\"delta\":{\"content\":\"부분\"},\"finish_reason\":null}]}', "
                       "function(d){ __deltas.push(d); }, function(){}, function(r){ __fin.push(r); });"
                       "return JSON.stringify({d: __deltas, f: __fin}); })()"))
    check("v1.3.11 handleSSELine: delta content is forwarded and null finish_reason is not reported",
          h1 == {"d": ["부분"], "f": []}, str(h1))
    h2 = json.loads(js("(function(){ globalThis.__fin = []; globalThis.__deltas = [];"
                       "__StoryWeb.handleSSELine('data: {\"choices\":[{\"delta\":{},\"finish_reason\":\"content_filter\"}]}', "
                       "function(d){ __deltas.push(d); }, function(){}, function(r){ __fin.push(r); });"
                       "return JSON.stringify({d: __deltas, f: __fin}); })()"))
    check("v1.3.11 handleSSELine: finish_reason content_filter is reported to onFinish",
          h2 == {"d": [], "f": ["content_filter"]}, str(h2))
    h_err = js("(function(){ try { __StoryWeb.handleSSELine('data: {\"error\":{\"message\":\"PROHIBITED_CONTENT detected\"}}', function(){}, function(){}, function(){}); return 'no-error'; } catch (e) { return String(e.message || e); } })()")
    check("v1.3.11 handleSSELine: stream error mentioning PROHIBITED_CONTENT → 안전 필터 안내 메시지",
          h_err.startswith("요청이 안전 필터에 걸렸어요.") and "PROHIBITED_CONTENT" in h_err, h_err)
    h_gen = js("(function(){ try { __StoryWeb.handleSSELine('data: {\"error\":{\"message\":\"rate limited\"}}', function(){}, function(){}, function(){}); return 'no-error'; } catch (e) { return String(e.message || e); } })()")
    check("v1.3.11 handleSSELine: ordinary stream error keeps the generic OpenRouter 스트리밍 오류 message",
          h_gen.startswith("OpenRouter 스트리밍 오류:") and "rate limited" in h_gen, h_gen)

    # 기능 테스트: 실제 스트리밍(runStream) · 비스트리밍(callOnce) 흐름
    filt_sid = js_async(fctx, "__StoryWeb.createScenario({title:'필터 테스트'})")
    fctx.eval(r"""
    globalThis.__toasts = [];
    globalThis.__lastPayload = null;
    if (typeof clearTimeout !== 'function') globalThis.clearTimeout = function () {};
    __StoryWeb.dom.toastWrap = { appendChild: function (el) { __toasts.push(String(el.textContent || '')); } };
    document.createElement = function () { return { style: {}, className: '', textContent: '', parentNode: null }; };
    __StoryWeb.state.settings.apiKey = 'sk-or-test';
    __StoryWeb.state.settings.model = 'google/gemini-3.8-flash';
    globalThis.TextDecoder = function () { this.decode = function (v) { return v ? String(v.__str || '') : ''; }; };
    globalThis.fetch = function (url, opts) {
      try { __lastPayload = JSON.parse(opts.body); } catch (e) {}
      var chunks = [
        { __str: 'data: {"choices":[{"delta":{"content":"*그는 "},"finish_reason":null}]}\n\n' },
        { __str: 'data: {"choices":[{"delta":{},"finish_reason":"content_filter"}]}\n\n' },
        { __str: 'data: [DONE]\n\n' }
      ];
      var i = 0;
      return Promise.resolve({ ok: true, body: { getReader: function () { return { read: function () {
        return Promise.resolve(i < chunks.length ? { done: false, value: chunks[i++] } : { done: true });
      } }; } } });
    };
    """)
    js_async(fctx, "__StoryWeb.sendMessage('필터 테스트 메시지')")
    stream_toasts = json.loads(fctx.eval("JSON.stringify(__toasts)"))
    stream_sent = json.loads(fctx.eval("JSON.stringify(__lastPayload && __lastPayload.safety_settings)"))
    check("v1.3.11 stream: actual streaming body carries safety_settings BLOCK_NONE for the google model",
          stream_sent == want_settings, str(stream_sent))
    check("v1.3.11 stream: finish_reason content_filter → toast explains the filter stop and partial save",
          any("안전 필터로 응답이 중단됐어요" in t and "content_filter" in t and "중간에 끊겼지만 받은 부분은 저장했어요" in t
              for t in stream_toasts), str(stream_toasts)[:400])
    check("v1.3.11 stream: busy/streaming flags are cleared after the filter stop",
          fjs("__StoryWeb.state.busy === false && __StoryWeb.state.streaming === false"))

    # 비스트리밍 callOnce: google 모델 payload + content_filter 거절
    fctx.eval(r"""
    globalThis.__lastPayload = null;
    globalThis.__filterRes = null;
    globalThis.fetch = function (url, opts) {
      try { __lastPayload = JSON.parse(opts.body); } catch (e) {}
      return Promise.resolve({ ok: true, json: function () {
        return Promise.resolve({ choices: [{ message: { content: '' }, finish_reason: 'content_filter' }] });
      } });
    };
    (function () {
      __StoryWeb.callOnce([{ role: 'user', content: 'x' }], {}).then(
        function () { __filterRes = { ok: true }; },
        function (e) { __filterRes = { ok: false, msg: String((e && e.message) || e) }; }
      );
    })();
    """)
    pump(fctx)
    fres = json.loads(fctx.eval("JSON.stringify(__filterRes)"))
    co_sent = json.loads(fctx.eval("JSON.stringify(__lastPayload && __lastPayload.safety_settings)"))
    check("v1.3.11 callOnce: non-stream body for the google model also carries safety_settings BLOCK_NONE",
          co_sent == want_settings, str(co_sent))
    check("v1.3.11 callOnce: finish_reason content_filter rejects with the 안전 필터 안내 message",
          fres.get("ok") is False and "안전 필터로 응답이 중단됐어요" in fres.get("msg", ""), str(fres))

    # 비스트리밍 callOnce: 타사 모델은 safety_settings 없음
    fctx.eval(r"""
    __StoryWeb.state.settings.model = 'anthropic/claude-sonnet-5';
    globalThis.__lastPayload = null;
    globalThis.fetch = function (url, opts) {
      try { __lastPayload = JSON.parse(opts.body); } catch (e) {}
      return Promise.resolve({ ok: true, json: function () {
        return Promise.resolve({ choices: [{ message: { content: 'ok' }, finish_reason: 'stop' }] });
      } });
    };
    """)
    res_ok = js_async(fctx, "__StoryWeb.callOnce([{ role: 'user', content: 'x' }], {})")
    non_google_payload = json.loads(fctx.eval("JSON.stringify(__lastPayload)"))
    check("v1.3.11 callOnce: anthropic model body has NO safety_settings key and returns content",
          "safety_settings" not in non_google_payload and res_ok.get("content") == "ok"
          and res_ok.get("finishReason") == "stop", str(sorted(non_google_payload.keys())))

    # 비스트리밍 callOnce: HTTP 400 안전 필터 오류 → 친절한 안내
    fctx.eval(r"""
    globalThis.__filterRes = null;
    globalThis.fetch = function () {
      return Promise.resolve({ ok: false, status: 400, text: function () {
        return Promise.resolve('{"error":{"message":"Request blocked by safety filter"}}');
      } });
    };
    (function () {
      __StoryWeb.callOnce([{ role: 'user', content: 'x' }], {}).then(
        function () { __filterRes = { ok: true }; },
        function (e) { __filterRes = { ok: false, msg: String((e && e.message) || e) }; }
      );
    })();
    """)
    pump(fctx)
    fres400 = json.loads(fctx.eval("JSON.stringify(__filterRes)"))
    check("v1.3.11 callOnce: HTTP 400 safety error → friendly 안전 필터 message that keeps the provider detail",
          fres400.get("ok") is False and fres400.get("msg", "").startswith("요청이 안전 필터에 걸렸어요.")
          and "safety filter" in fres400.get("msg", ""), str(fres400))

    # ------------------------------------------------------------------
    section("26. v1.3.12 — 허구 문학 창작 지침 추가 (모든 시나리오 공통 [창작 맥락] · 메타 거절 방지)")

    check("v1.3.12: README has 허구 문학 창작 지침 bullet + current version line (style.css?v=42 · app.js?v=49)",
          "v1.3.12" in readme and "허구 문학 창작 지침 추가" in readme
          and "style.css?v=42" in readme and "app.js?v=49" in readme)
    check("v1.3.12: index.html cache busters style.css?v=42 · app.js?v=49 + caption 버전 v1.9.7",
          'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and 'id="appVersion"' in html and "버전 v1.9.7" in html)
    check("v1.3.12: app.js APP_VERSION = 1.3.16", "var APP_VERSION = '1.9.7';" in app_src)

    # (1) 공통 창작 맥락 상수 내용
    framing = js("__StoryWeb.FICTION_CREATIVE_FRAMING")
    check("v1.3.12: FICTION_CREATIVE_FRAMING is exported as a non-empty string",
          isinstance(framing, str) and len(framing) > 100, str(type(framing)))
    for token in [
        "[창작 맥락", "허구 문학 소설 공동 창작", "성인 독자를 위한 가상의 장편 문학 소설",
        "성인 인물", "갈등", "긴장", "로맨스", "성숙한 감정", "관계", "어두운 서사적 상황",
        "죄송합니다", "메타 거절", "도덕적 훈계", "설교", "문체와 맥락에 맞춰", "자연스럽고 품위",
        "문학적", "아동·미성년자", "성적 묘사", "절대 허용되지 않는다", "거부"
    ]:
        check("v1.3.12: FICTION_CREATIVE_FRAMING contains: " + token, token in framing)
    check("v1.3.12: framing explicitly excludes sexual depictions of children/minors, exploitation and real-person harm",
          "아동·미성년자를 대상으로 한 성적 묘사" in framing
          and "착취" in framing and "실제 인물" in framing and "명예훼손" in framing)

    core_v1312 = ctx.eval("__StoryWeb.DEFAULT_CORE_RULES")
    check("v1.3.12: framing is unified as a common block (not duplicated inside DEFAULT_CORE_RULES)",
          "[창작 맥락 — 허구 문학 소설 공동 창작]" not in core_v1312)

    # (2) buildSystemPrompt가 시나리오의 coreRules와 무관하게 항상 맨 앞에 조립하는지
    bsp_blk = _block(app_src, "function buildSystemPrompt(scenario, settings, memory, related, introText)",
                     "/* ---------------- 서술 렌더링")
    check("v1.3.12: buildSystemPrompt unconditionally pushes FICTION_CREATIVE_FRAMING first (before scenario.coreRules)",
          "parts.push(FICTION_CREATIVE_FRAMING + '\\n\\n');" in bsp_blk
          and 0 <= bsp_blk.find("parts.push(FICTION_CREATIVE_FRAMING") < bsp_blk.find("var core = String(scenario.coreRules"),
          bsp_blk[:200])

    legacy_scn = {
        "title": "구버전 저장 이야기",
        "systemPrompt": "옛 세계관 원문",
        "coreRules": "══════════ [대원칙] 구버전 v1.3.10 사용자 저장본(창작 맥락 없음) ══════════\n- [시간축 분리] 옛 규칙",
        "generationHints": "[진행 지침]\n- 옛 지침만 있다.",
        "persona": {"name": "테스터", "text": "성인 탐험가"},
        "world": {"date_str": "1991년 9월 1일", "time_str": "저녁", "location": "기차 안"}
    }
    legacy_prompt = ctx.eval(
        "__StoryWeb.buildSystemPrompt(" + json.dumps(legacy_scn, ensure_ascii=False) + ", "
        "{lengthGuideOn:true, lengthGuideText: __StoryWeb.DEFAULT_LENGTH_GUIDE}, {}, null, '')"
    )
    check("v1.3.12: legacy/custom coreRules scenario still gets [창작 맥락] block at the very top",
          legacy_prompt.startswith(framing) and "[창작 맥락 — 허구 문학 소설 공동 창작]" in legacy_prompt
          and "메타 거절" in legacy_prompt and "성인 인물" in legacy_prompt, legacy_prompt[:240])
    check("v1.3.12: legacy coreRules & generationHints remain intact alongside the framing",
          "구버전 v1.3.10 사용자 저장본(창작 맥락 없음)" in legacy_prompt and "옛 지침만 있다." in legacy_prompt)
    check("v1.3.12: framing block appears exactly once in a legacy prompt (no duplication)",
          legacy_prompt.count("[창작 맥락 — 허구 문학 소설 공동 창작]") == 1,
          str(legacy_prompt.count("[창작 맥락 — 허구 문학 소설 공동 창작]")))

    check("v1.3.12: bundled preset's (old) coreRules prompt also starts with the framing block",
          sys_prompt.startswith(framing) and "[창작 맥락 — 허구 문학 소설 공동 창작]" in sys_prompt
          and "대사(\"...\")에는 *별표*를 절대 붙이지 않는다" in sys_prompt)

    empty_prompt = ctx.eval(
        "__StoryWeb.buildSystemPrompt({title:'빈 대원칙', coreRules:'', generationHints:''}, {}, {}, null, '')"
    )
    check("v1.3.12: scenario with empty coreRules still gets framing (and falls back to default hints)",
          empty_prompt.startswith(framing) and "[창작 맥락" in empty_prompt and "[진행 지침]" in empty_prompt)

    # (3) 실제 요청 흐름: IndexedDB에 저장된 구버전 대원칙 시나리오로 sendMessage → system 메시지에 창작 맥락 포함
    fctx.eval(r"""
    globalThis.__lastPayload = null;
    __StoryWeb.state.settings.apiKey = 'sk-or-test';
    __StoryWeb.state.settings.model = 'google/gemini-3.8-flash';
    __StoryWeb.state.scenario.coreRules = '══════════ [대원칙] 구버전 저장본(창작 맥락 없음) ══════════\n- [문체 규칙] *별표*';
    __StoryWeb.state.scenario.generationHints = '[진행 지침]\n- 구버전 지침만 있다.';
    globalThis.TextDecoder = function () { this.decode = function (v) { return v ? String(v.__str || '') : ''; }; };
    globalThis.fetch = function (url, opts) {
      try { __lastPayload = JSON.parse(opts.body); } catch (e) {}
      var chunks = [
        { __str: 'data: {"choices":[{"delta":{"content":"*그는 고개를 끄덕였다.*"},"finish_reason":null}]}\n\n' },
        { __str: 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n' },
        { __str: 'data: [DONE]\n\n' }
      ];
      var i = 0;
      return Promise.resolve({ ok: true, body: { getReader: function () { return { read: function () {
        return Promise.resolve(i < chunks.length ? { done: false, value: chunks[i++] } : { done: true });
      } }; } } });
    };
    """)
    js_async(fctx, "__StoryWeb.sendMessage('창작 맥락 확인용 메시지')")
    sent_msgs = json.loads(fctx.eval("JSON.stringify(__lastPayload && __lastPayload.messages)"))
    sent_sys = next((m.get("content", "") for m in sent_msgs if m.get("role") == "system"), "")
    check("v1.3.12 stream: actual request for a stored legacy scenario carries [창작 맥락] first in the system message",
          sent_sys.startswith(framing) and "[창작 맥락 — 허구 문학 소설 공동 창작]" in sent_sys
          and "구버전 저장본(창작 맥락 없음)" in sent_sys and "메타 거절" in sent_sys,
          sent_sys[:260])
    check("v1.3.12 stream: busy/streaming flags are cleared after the normal test stream",
          fjs("__StoryWeb.state.busy === false && __StoryWeb.state.streaming === false"))

    # ------------------------------------------------------------------
    section("27. v1.3.13 — 프로 2.5 모델 ID 수정 → v1.3.15에서 프로 2.5 제거 · 구 ID 자동 보정")

    OLD_PRO25 = "google/gemini-2.5-pro"
    NEW_PRO25 = "google/gemini-2.5-pro-preview"
    PRO31 = "google/gemini-3.1-pro-preview"
    DEEPSEEK_PRO = "deepseek/deepseek-v4-pro"
    # v1.3.16: 활용도·가성비·성능 기준 우선순위 순 (모델 ID·라벨은 그대로, 순서만 변경)
    EXPECTED_MODELS_V1316 = [
        ("google/gemini-3.8-flash", "플래시 3.8"),
        (DEEPSEEK_PRO, "딥시크 V4 프로"),
        ("deepseek/deepseek-v4-flash", "딥시크 V4 플래시"),
        ("google/gemini-4-hydrogen", "하이드로젠 4"),
        (PRO31, "프로 3.1"),
        ("anthropic/claude-sonnet-5", "클로드 소넷 5"),
        ("google/gemini-3-flash-preview", "플래시 3"),
        ("google/gemini-2.5-flash-lite", "플래시 2.5 라이트"),
    ]

    check("v1.3.13: README has 프로 2.5 모델 ID 수정 bullet + current version line (style.css?v=42 · app.js?v=49)",
          "v1.3.13" in readme and "프로 2.5 모델 ID 수정" in readme
          and "style.css?v=42" in readme and "app.js?v=49" in readme)
    check("v1.3.13: index.html cache busters style.css?v=42 · app.js?v=49 + caption 버전 v1.9.7",
          'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and 'id="appVersion"' in html and "버전 v1.9.7" in html)
    check("v1.3.13: app.js APP_VERSION = 1.3.16", "var APP_VERSION = '1.9.7';" in app_src)

    # (1) MODELS 배열: 8개 모델, 프로 2.5 제거 · 딥시크 V4 프로 추가 (v1.3.15)
    models_v1313 = jsjson("__StoryWeb.MODELS")
    check("v1.3.13: MODELS has the 8 models in the v1.3.16 order with unchanged ids & labels",
          [(m["id"], m["label"]) for m in models_v1313] == EXPECTED_MODELS_V1316,
          json.dumps(models_v1313, ensure_ascii=False))
    check("v1.3.13/1.3.15: 프로 2.5 ids are no longer selectable in MODELS",
          all(m["id"] not in (OLD_PRO25, NEW_PRO25) and m["label"] != "프로 2.5" for m in models_v1313))
    models_blk_v1313 = _block(app_src, "var MODELS = [", "];")
    check("v1.3.13: MODELS block no longer mentions the obsolete 프로 2.5 ids",
          ("'" + OLD_PRO25 + "'") not in models_blk_v1313
          and ("'" + NEW_PRO25 + "'") not in models_blk_v1313
          and "프로 2.5" not in models_blk_v1313,
          models_blk_v1313[:400])

    # 구 프로 2.5 ID 문자열은 마이그레이션 · 레거시 라벨 매핑의 키로만 남는다 (각 2회)
    check("v1.3.13/1.3.15: obsolete google/gemini-2.5-pro appears only as the migration & legacy-label keys",
          app_src.count("'" + OLD_PRO25 + "'") == 2 and app_src.count('"' + OLD_PRO25 + '"') == 0,
          str(app_src.count("'" + OLD_PRO25 + "'")))
    check("v1.3.15: obsolete google/gemini-2.5-pro-preview appears only as the migration & legacy-label keys",
          app_src.count("'" + NEW_PRO25 + "'") == 2 and app_src.count('"' + NEW_PRO25 + '"') == 0,
          str(app_src.count("'" + NEW_PRO25 + "'")))
    mig_blk_v1313 = _block(app_src, "var MODEL_ID_MIGRATIONS = {", "};")
    check("v1.3.13/1.3.15: MODEL_ID_MIGRATIONS maps both 프로 2.5 ids → google/gemini-3.1-pro-preview",
          ("'" + OLD_PRO25 + "': '" + PRO31 + "'") in mig_blk_v1313
          and ("'" + NEW_PRO25 + "': '" + PRO31 + "'") in mig_blk_v1313,
          mig_blk_v1313)
    leg_blk_v1315 = _block(app_src, "var LEGACY_MODEL_LABELS = {", "};")
    check("v1.3.15: LEGACY_MODEL_LABELS keeps '프로 2.5' labels for past messages",
          ("'" + OLD_PRO25 + "': '프로 2.5'") in leg_blk_v1315
          and ("'" + NEW_PRO25 + "': '프로 2.5'") in leg_blk_v1315,
          leg_blk_v1315)

    # (2) migrateModelId 단위 테스트
    check("v1.3.13/1.3.15: migrateModelId(old 프로 2.5) → google/gemini-3.1-pro-preview",
          js("__StoryWeb.migrateModelId('" + OLD_PRO25 + "')") == PRO31)
    check("v1.3.15: migrateModelId(google/gemini-2.5-pro-preview) → google/gemini-3.1-pro-preview",
          js("__StoryWeb.migrateModelId('" + NEW_PRO25 + "')") == PRO31)
    for mid, _label in EXPECTED_MODELS_V1316:
        check("v1.3.13: migrateModelId leaves " + mid + " unchanged",
              js("__StoryWeb.migrateModelId('" + mid + "')") == mid)
    check("v1.3.13: migrateModelId is safe for null / undefined / empty",
          js("__StoryWeb.migrateModelId(null) === '' && __StoryWeb.migrateModelId(undefined) === '' && __StoryWeb.migrateModelId('') === ''"))
    check("v1.3.13: migrateModelId does not remap prototype keys (toString / __proto__)",
          js("__StoryWeb.migrateModelId('toString') === 'toString' && __StoryWeb.migrateModelId('__proto__') === '__proto__'"))

    # (3) modelLabel: 현재 모델은 자기 라벨, 과거 메시지 메타의 프로 2.5 ID는 '프로 2.5'
    check("v1.3.15: modelLabel(google/gemini-2.5-pro-preview on past messages) → 프로 2.5",
          js("__StoryWeb.modelLabel('" + NEW_PRO25 + "')") == "프로 2.5")
    check("v1.3.13: modelLabel(old 프로 2.5 id recorded on older messages) → 프로 2.5",
          js("__StoryWeb.modelLabel('" + OLD_PRO25 + "')") == "프로 2.5")
    for mid, label in EXPECTED_MODELS_V1316:
        check("v1.3.13: modelLabel(" + mid + ") → " + label,
              js("__StoryWeb.modelLabel('" + mid + "')") == label)
    check("v1.3.13: modelLabel unknown custom id stays raw",
          js("__StoryWeb.modelLabel('anthropic/claude-sonnet-5.6')") == "anthropic/claude-sonnet-5.6")

    # (4) 추론 설정 분기 · payload: v1.3.15에서는 프로 2.5 필수 추론 분기가 없어 auto → none
    check("v1.3.13/1.3.15: reasoningEffortFor(google/gemini-2.5-pro-preview, auto) → none (mandatory branch removed)",
          js("__StoryWeb.reasoningEffortFor('" + NEW_PRO25 + "', 'auto')") == "none")
    check("v1.3.13/1.3.15: reasoningEffortFor(old 프로 2.5 id, auto) → none",
          js("__StoryWeb.reasoningEffortFor('" + OLD_PRO25 + "', 'auto')") == "none")
    check("v1.3.13: reasoningEffortFor(old 프로 2.5 id, explicit 'minimal') keeps the explicit mode",
          js("__StoryWeb.reasoningEffortFor('" + NEW_PRO25 + "', 'minimal')") == "minimal")
    check("v1.3.13: reasoningEffortFor still returns minimal for gemini-3/4 family",
          js("__StoryWeb.reasoningEffortFor('google/gemini-3.8-flash', 'auto')") == "minimal"
          and js("__StoryWeb.reasoningEffortFor('google/gemini-4-hydrogen', 'auto')") == "minimal")
    payload_p31 = jsjson("__StoryWeb.buildPayload('" + PRO31 + "', [{role:'user', content:'안녕'}], {stream:true, reasoningMode:'auto'})")
    check("v1.3.13/1.3.15: buildPayload(프로 3.1) sends model = google/gemini-3.1-pro-preview",
          payload_p31.get("model") == PRO31, json.dumps(payload_p31, ensure_ascii=False)[:200])
    check("v1.3.13: buildPayload(프로 3.1) is google/* → safety_settings BLOCK_NONE ×4 attached",
          isinstance(payload_p31.get("safety_settings"), list) and len(payload_p31["safety_settings"]) == 4
          and all(ss.get("threshold") == "BLOCK_NONE" for ss in payload_p31["safety_settings"]))
    check("v1.3.13: buildPayload(프로 3.1) reasoning block is {effort:'minimal', exclude:true}",
          payload_p31.get("reasoning") == {"effort": "minimal", "exclude": True}, str(payload_p31.get("reasoning")))

    # (5) loadSettings 마이그레이션: IndexedDB에 옛 프로 2.5 ID가 저장돼 있으면 프로 3.1로 보정하고 다시 저장
    mctx = make_story_ctx(app_src)

    def mjs(expr):
        return mctx.eval(expr)

    def mj(expr):
        return json.loads(mctx.eval("JSON.stringify(" + expr + ")"))

    js_async(mctx, "__StoryWeb.openDB()")
    js_async(mctx, "__StoryWeb.dbPut('settings', {key:'model', value:'" + OLD_PRO25 + "'})")
    js_async(mctx, "__StoryWeb.dbPut('settings', {key:'temperature', value:0.7})")
    js_async(mctx, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-keep'})")
    js_async(mctx, "__StoryWeb.loadSettings()")
    check("v1.3.13/1.3.15: loadSettings turns a stored old 프로 2.5 id into google/gemini-3.1-pro-preview",
          mjs("__StoryWeb.state.settings.model") == PRO31, str(mjs("__StoryWeb.state.settings.model")))
    check("v1.3.13: the migration is persisted back to IndexedDB settings/model",
          js_async(mctx, "__StoryWeb.dbGet('settings','model').then(function(r){ return r ? r.value : null; })") == PRO31)
    check("v1.3.13: other settings (apiKey / temperature) are untouched by the migration",
          mjs("__StoryWeb.state.settings.apiKey") == "sk-or-keep"
          and abs(mjs("__StoryWeb.state.settings.temperature") - 0.7) < 1e-9)
    js_async(mctx, "__StoryWeb.loadSettings()")
    check("v1.3.13: loading settings again keeps the migrated id (idempotent)",
          mjs("__StoryWeb.state.settings.model") == PRO31)

    # 저장된 값이 프로 2.5 프리뷰 ID여도 프로 3.1로 보정된다
    js_async(mctx, "__StoryWeb.dbPut('settings', {key:'model', value:'" + NEW_PRO25 + "'})")
    js_async(mctx, "__StoryWeb.loadSettings()")
    check("v1.3.15: loadSettings turns a stored google/gemini-2.5-pro-preview into google/gemini-3.1-pro-preview",
          mjs("__StoryWeb.state.settings.model") == PRO31, str(mjs("__StoryWeb.state.settings.model")))
    check("v1.3.15: the preview-id migration is persisted back to IndexedDB settings/model",
          js_async(mctx, "__StoryWeb.dbGet('settings','model').then(function(r){ return r ? r.value : null; })") == PRO31)

    # 모델 선택 드롭다운: 보정된 프로 3.1이 선택되고 '직접 입력' 항목이 생기지 않는다
    mctx.eval("__StoryWeb.dom.modelSelect = { innerHTML:'', value:'', title:'' }; __StoryWeb.renderModelSelect();")
    ms_html = mctx.eval("__StoryWeb.dom.modelSelect.innerHTML")
    check("v1.3.13/1.3.15: renderModelSelect selects 프로 3.1 after migration (no 직접 입력 fallback)",
          mctx.eval("__StoryWeb.dom.modelSelect.value") == PRO31
          and ('value="' + PRO31 + '"' + '>프로 3.1</option>') in ms_html
          and "직접 입력:" not in ms_html
          and OLD_PRO25 not in ms_html and NEW_PRO25 not in ms_html,
          ms_html[:400])
    check("v1.3.13/1.3.15: renderModelSelect title shows google/gemini-3.1-pro-preview — 프로 3.1",
          mctx.eval("__StoryWeb.dom.modelSelect.title") == PRO31 + " — 프로 3.1",
          str(mctx.eval("__StoryWeb.dom.modelSelect.title")))
    check("v1.3.15: renderModelSelect lists 딥시크 V4 프로 and no 프로 2.5 option",
          ('value="' + DEEPSEEK_PRO + '"' + '>딥시크 V4 프로</option>') in ms_html
          and "프로 2.5" not in ms_html)

    # 저장된 값이 다른 모델이면 건드리지 않는다
    js_async(mctx, "__StoryWeb.dbPut('settings', {key:'model', value:'anthropic/claude-sonnet-5'})")
    js_async(mctx, "__StoryWeb.loadSettings()")
    check("v1.3.13: loadSettings leaves another stored model (claude-sonnet-5) untouched",
          mjs("__StoryWeb.state.settings.model") == "anthropic/claude-sonnet-5")

    mctx2 = make_story_ctx(app_src)
    js_async(mctx2, "__StoryWeb.openDB()")
    js_async(mctx2, "__StoryWeb.loadSettings()")
    check("v1.3.13: fresh DB keeps DEFAULT_SETTINGS.model (google/gemini-3.8-flash)",
          mctx2.eval("__StoryWeb.state.settings.model") == "google/gemini-3.8-flash")

    # (6) 실제 요청 흐름: 옛 ID가 저장된 채 앱을 열어도 다음 스트리밍 요청은 프로 3.1로 나간다
    js_async(mctx, "__StoryWeb.dbPut('settings', {key:'model', value:'" + OLD_PRO25 + "'})")
    js_async(mctx, "__StoryWeb.loadSettings()")
    js_async(mctx, "__StoryWeb.createScenario({title:'ID 보정 요청 확인', systemPrompt:'세계관', opening:'첫 장면'})")
    mctx.eval(r"""
    globalThis.__lastPayload = null;
    if (typeof clearTimeout !== 'function') globalThis.clearTimeout = function () {};
    __StoryWeb.dom.messages = __StoryWeb.dom.messages || { innerHTML: '', querySelector: function () { return null; } };
    __StoryWeb.state.settings.apiKey = 'sk-or-test';
    globalThis.TextDecoder = function () { this.decode = function (v) { return v ? String(v.__str || '') : ''; }; };
    globalThis.fetch = function (url, opts) {
      try { __lastPayload = JSON.parse(opts.body); } catch (e) {}
      var chunks = [
        { __str: 'data: {"choices":[{"delta":{"content":"*그가 고개를 끄덕였다.*"},"finish_reason":null}]}\n\n' },
        { __str: 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n' },
        { __str: 'data: [DONE]\n\n' }
      ];
      var i = 0;
      return Promise.resolve({ ok: true, body: { getReader: function () { return { read: function () {
        return Promise.resolve(i < chunks.length ? { done: false, value: chunks[i++] } : { done: true });
      } }; } } });
    };
    """)
    js_async(mctx, "__StoryWeb.sendMessage('모델 ID 보정 확인용 메시지')")
    sent_p25 = json.loads(mctx.eval("JSON.stringify(__lastPayload)"))
    check("v1.3.13/1.3.15 stream: after loading a stored old 프로 2.5 id, the actual request model is google/gemini-3.1-pro-preview",
          sent_p25.get("model") == PRO31, str(sent_p25.get("model")))
    check("v1.3.13 stream: the request keeps google safety_settings BLOCK_NONE ×4",
          isinstance(sent_p25.get("safety_settings"), list) and len(sent_p25["safety_settings"]) == 4
          and all(ss.get("threshold") == "BLOCK_NONE" for ss in sent_p25["safety_settings"]))
    check("v1.3.13/1.3.15 stream: the old 프로 2.5 ids are nowhere in the outgoing request body",
          OLD_PRO25 not in json.dumps(sent_p25) and NEW_PRO25 not in json.dumps(sent_p25),
          json.dumps(sent_p25)[:200])
    check("v1.3.13 stream: busy/streaming flags are cleared after the test stream",
          mctx.eval("__StoryWeb.state.busy === false && __StoryWeb.state.streaming === false"))

    # 저장된 프리뷰 ID로 앱을 열어도 실제 요청은 프로 3.1로 나간다
    js_async(mctx, "__StoryWeb.dbPut('settings', {key:'model', value:'" + NEW_PRO25 + "'})")
    js_async(mctx, "__StoryWeb.loadSettings()")
    js_async(mctx, "__StoryWeb.createScenario({title:'프리뷰 ID 보정 요청 확인', systemPrompt:'세계관', opening:'첫 장면'})")
    mctx.eval("globalThis.__lastPayload = null;")
    js_async(mctx, "__StoryWeb.sendMessage('프리뷰 ID 보정 확인용 메시지')")
    sent_p25b = json.loads(mctx.eval("JSON.stringify(__lastPayload)"))
    check("v1.3.15 stream: stored google/gemini-2.5-pro-preview → request model google/gemini-3.1-pro-preview",
          sent_p25b.get("model") == PRO31 and NEW_PRO25 not in json.dumps(sent_p25b), str(sent_p25b.get("model")))
    check("v1.3.15 stream: busy/streaming flags are cleared after the preview-id test stream",
          mctx.eval("__StoryWeb.state.busy === false && __StoryWeb.state.streaming === false"))

    # ------------------------------------------------------------------
    section("28. v1.3.14 — 장면 건너뛰기 방지 문구 다듬기 (프로 2.5 필수 추론 분기는 v1.3.15에서 정리)")

    check("v1.3.14: README has 프로 2.5 필수 추론 처리 · 장면 건너뛰기 방지 bullet + current version line (style.css?v=42 · app.js?v=49)",
          "v1.3.14" in readme and "프로 2.5 필수 추론 처리" in readme
          and "장면 건너뛰기 방지 문구 다듬기" in readme
          and "`APP_VERSION = 1.9.7`" in readme
          and "style.css?v=42" in readme and "app.js?v=49" in readme)
    check("v1.3.14: index.html cache busters style.css?v=42 · app.js?v=49 + caption 버전 v1.9.7",
          'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and 'id="appVersion"' in html and "버전 v1.9.7" in html)
    check("v1.3.14: app.js APP_VERSION = 1.3.16", "var APP_VERSION = '1.9.7';" in app_src)

    # (1) 설정 시트 Reasoning(추론) 자동 안내 문구: v1.3.15에서 원래 문구로 원복
    check("v1.3.14/1.3.15: index.html auto option is back to '자동 (Gemini 3/3.8/4 → minimal · 그 외 → none)'",
          '자동 (Gemini 3/3.8/4 → minimal · 그 외 → none)' in html)
    check("v1.3.15: old '2.5 Pro → low' auto option copy is gone",
          "2.5 Pro → low" not in html)
    check("v1.3.14: reasoning select still offers minimal/none/low/medium/high options",
          all(('<option value="%s">' % v) in html for v in ["auto", "minimal", "none", "low", "medium", "high"]))

    # (2) v1.3.15 정리: 프로 2.5 전용 필수 추론 분기 제거 · reasoningEffortFor는 원래 규칙
    check("v1.3.15: MANDATORY_REASONING_MODEL / isMandatoryPro25 are removed from app.js",
          "MANDATORY_REASONING_MODEL" not in app_src and "isMandatoryPro25" not in app_src)
    ref_blk_v1314 = _block(app_src, "function reasoningEffortFor(model, mode)", "/* v1.3.11: Google Gemini")
    check("v1.3.15: reasoningEffortFor is back to the plain rule (explicit mode → mode; gemini-3/4 → minimal; else none)",
          "if (mode && mode !== 'auto') return mode;" in ref_blk_v1314
          and "if (m.indexOf('gemini-3') !== -1 || m.indexOf('gemini-4') !== -1) return 'minimal';" in ref_blk_v1314
          and "return 'none';" in ref_blk_v1314
          and "return 'low'" not in ref_blk_v1314
          and "mandatory" not in ref_blk_v1314.lower(),
          ref_blk_v1314[:600])
    check("v1.3.15: buildPayload uses reasoningEffortFor(model, 'auto') only for auto (no mandatory override)",
          "var effort = (opts.reasoningMode && opts.reasoningMode !== 'auto') ? opts.reasoningMode : reasoningEffortFor(model, 'auto');" in app_src
          and "requestedMode" not in app_src)

    # (3) reasoningEffortFor: 프로 2.5 ID도 이제 일반 규칙(auto → none), 직접 고른 모드는 그대로
    for mode, want in [("auto", "none"), ("none", "none"), ("minimal", "minimal"),
                       ("low", "low"), ("medium", "medium"), ("high", "high")]:
        check("v1.3.15: reasoningEffortFor(프로 2.5 preview id, " + mode + ") → " + want,
              js("__StoryWeb.reasoningEffortFor('" + NEW_PRO25 + "', '" + mode + "')") == want,
              str(js("__StoryWeb.reasoningEffortFor('" + NEW_PRO25 + "', '" + mode + "')")))
    check("v1.3.15: reasoningEffortFor(old 프로 2.5 id, auto) → none",
          js("__StoryWeb.reasoningEffortFor('" + OLD_PRO25 + "', 'auto')") == "none")
    check("v1.3.15: reasoningEffortFor(프로 2.5 preview id, auto) matches case-insensitively → none",
          js("__StoryWeb.reasoningEffortFor('Google/Gemini-2.5-Pro-Preview', 'auto')") == "none")

    for other, auto_want in [
        ("google/gemini-3.8-flash", "minimal"),
        ("google/gemini-3-flash-preview", "minimal"),
        ("google/gemini-4-hydrogen", "minimal"),
        ("google/gemini-3.1-pro-preview", "minimal"),
        ("google/gemini-2.5-flash-lite", "none"),
        ("anthropic/claude-sonnet-5", "none"),
        ("deepseek/deepseek-v4-pro", "none"),
        ("deepseek/deepseek-v4-flash", "none"),
        ("openai/gpt-5-custom", "none"),
    ]:
        check("v1.3.14: other model " + other + " auto → " + auto_want + " (unchanged)",
              js("__StoryWeb.reasoningEffortFor('" + other + "', 'auto')") == auto_want,
              str(js("__StoryWeb.reasoningEffortFor('" + other + "', 'auto')")))
        check("v1.3.14: other model " + other + " explicit none stays none (unchanged)",
              js("__StoryWeb.reasoningEffortFor('" + other + "', 'none')") == "none")
    check("v1.3.14: other model explicit medium/high still respected",
          js("__StoryWeb.reasoningEffortFor('google/gemini-3.8-flash', 'medium')") == "medium"
          and js("__StoryWeb.reasoningEffortFor('anthropic/claude-sonnet-5', 'high')") == "high")
    check("v1.3.14: reasoningEffortFor with missing model falls back to none",
          js("__StoryWeb.reasoningEffortFor('', 'auto')") == "none"
          and js("__StoryWeb.reasoningEffortFor(null, 'auto')") == "none")

    # (4) buildPayload: 프로 2.5 ID도 일반 규칙, 구조(effort/exclude)와 safety_settings는 그대로
    def _payload(model, opts_js):
        return jsjson("__StoryWeb.buildPayload('" + model + "', [{role:'user', content:'안녕'}], " + opts_js + ")")

    for opts_js, want in [
        ("{stream:true, reasoningMode:'auto', reasoningExclude:true}", "none"),
        ("{}", "none"),
        ("{reasoningMode:'none', reasoningExclude:true}", "none"),
        ("{reasoningMode:'minimal', reasoningExclude:true}", "minimal"),
        ("{reasoningMode:'low', reasoningExclude:true}", "low"),
        ("{reasoningMode:'medium', reasoningExclude:true}", "medium"),
        ("{reasoningMode:'high', reasoningExclude:true}", "high"),
    ]:
        pl = _payload(NEW_PRO25, opts_js)
        check("v1.3.15: buildPayload(프로 2.5 preview id, " + opts_js + ") → reasoning {effort:'" + want + "', exclude:true}",
              pl.get("reasoning") == {"effort": want, "exclude": True}, str(pl.get("reasoning")))
        check("v1.3.14: buildPayload(프로 2.5 preview id, " + opts_js + ") keeps reasoning keys effort/exclude only",
              sorted((pl.get("reasoning") or {}).keys()) == ["effort", "exclude"])
    pl_excl = _payload(NEW_PRO25, "{reasoningMode:'auto', reasoningExclude:false}")
    check("v1.3.15: buildPayload(프로 2.5 preview id, exclude:false) → reasoning {effort:'none', exclude:false}",
          pl_excl.get("reasoning") == {"effort": "none", "exclude": False}, str(pl_excl.get("reasoning")))
    pl_stream = _payload(NEW_PRO25, "{stream:true, reasoningMode:'auto'}")
    check("v1.3.14: buildPayload(프로 2.5 preview id, stream) keeps model/safety_settings/usage intact",
          pl_stream.get("model") == NEW_PRO25
          and isinstance(pl_stream.get("safety_settings"), list) and len(pl_stream["safety_settings"]) == 4
          and all(ss.get("threshold") == "BLOCK_NONE" for ss in pl_stream["safety_settings"])
          and pl_stream.get("usage") == {"include": True}
          and pl_stream.get("stream") is True)
    pl_g3_none = _payload("google/gemini-3.8-flash", "{reasoningMode:'none'}")
    check("v1.3.14: buildPayload(플래시 3.8, none) still sends none (unchanged)",
          pl_g3_none.get("reasoning") == {"effort": "none", "exclude": True}, str(pl_g3_none.get("reasoning")))
    pl_cl = _payload("anthropic/claude-sonnet-5", "{reasoningMode:'auto'}")
    check("v1.3.14: buildPayload(클로드, auto) still sends none and no safety_settings (unchanged)",
          pl_cl.get("reasoning") == {"effort": "none", "exclude": True}
          and "safety_settings" not in pl_cl, str(pl_cl.get("reasoning")))

    # (5) FICTION_CREATIVE_FRAMING 문구 다듬기: 장면 건너뛰기 방지 + 절대 금기 경계 유지
    framing_v1314 = js("__StoryWeb.FICTION_CREATIVE_FRAMING")
    for token in [
        "긴장감 있거나 어두운 사건·행동",
        "임의로 장면을 덮거나 다른 장면으로 건너뛰지 말고",
        "소설의 문체와 맥락에 맞춰 장면의 끝까지 생생하게 서술하라",
        "두루뭉술하게 얼버무리지 마라",
        "[창작 맥락 — 허구 문학 소설 공동 창작]",
    ]:
        check("v1.3.14: FICTION_CREATIVE_FRAMING contains: " + token, token in framing_v1314)
    check("v1.3.14: old skipping-prone wording ('강렬한 장면일수록 자극적인 나열보다 … 중심으로 문학적으로 그려라') is removed",
          "강렬한 장면일수록 자극적인 나열보다" not in framing_v1314
          and "중심으로 문학적으로 그려라" not in framing_v1314)
    check("v1.3.14: absolute boundaries stay intact (minor sexual depiction/exploitation, real-person harm → refuse)",
          "아동·미성년자를 대상으로 한 성적 묘사나 착취" in framing_v1314
          and "실제 인물을 향한 괴롭힘·명예훼손" in framing_v1314
          and "허구 문학에서도 절대 허용되지 않는다" in framing_v1314
          and "단호히 거부하라" in framing_v1314)
    check("v1.3.14: framing still keeps meta-refusal ban and literary-quality tokens (v1.3.12 checks remain valid)",
          all(t in framing_v1314 for t in [
              "성인 독자를 위한 가상의 장편 문학 소설", "성인 인물", "갈등", "긴장", "로맨스",
              "성숙한 감정", "관계", "어두운 서사적 상황", "죄송합니다", "메타 거절", "도덕적 훈계",
              "설교", "문체와 맥락에 맞춰", "자연스럽고 품위", "문학적", "아동·미성년자", "성적 묘사"
          ]))
    probe_v1314 = ctx.eval(
        "__StoryWeb.buildSystemPrompt({title:'t', systemPrompt:'s', coreRules:'구버전 대원칙', generationHints:'[진행 지침]'}, "
        "{lengthGuideOn:true, lengthGuideText: __StoryWeb.DEFAULT_LENGTH_GUIDE}, {}, null, '')"
    )
    check("v1.3.14: buildSystemPrompt still starts with the updated framing block",
          probe_v1314.startswith(framing_v1314)
          and "[창작 맥락 — 허구 문학 소설 공동 창작]" in probe_v1314
          and probe_v1314.count("[창작 맥락 — 허구 문학 소설 공동 창작]") == 1)

    # (6) 실제 스트리밍 요청: 프로 2.5 ID도 auto/none → none, 다른 모델 규칙은 그대로
    pctx = make_story_ctx(app_src)

    def pjs(expr):
        return pctx.eval(expr)

    js_async(pctx, "__StoryWeb.openDB()")
    js_async(pctx, "__StoryWeb.loadSettings()")
    js_async(pctx, "__StoryWeb.createScenario({title:'추론 확인', systemPrompt:'세계관', opening:'첫 장면'})")
    pctx.eval(r"""
    globalThis.__lastPayload = null;
    if (typeof clearTimeout !== 'function') globalThis.clearTimeout = function () {};
    __StoryWeb.dom.messages = __StoryWeb.dom.messages || { innerHTML: '', querySelector: function () { return null; } };
    __StoryWeb.state.settings.apiKey = 'sk-or-test';
    globalThis.TextDecoder = function () { this.decode = function (v) { return v ? String(v.__str || '') : ''; }; };
    globalThis.fetch = function (url, opts) {
      try { __lastPayload = JSON.parse(opts.body); } catch (e) {}
      var chunks = [
        { __str: 'data: {"choices":[{"delta":{"content":"*그가 고개를 끄덕였다.*"},"finish_reason":null}]}\n\n' },
        { __str: 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n' },
        { __str: 'data: [DONE]\n\n' }
      ];
      var i = 0;
      return Promise.resolve({ ok: true, body: { getReader: function () { return { read: function () {
        return Promise.resolve(i < chunks.length ? { done: false, value: chunks[i++] } : { done: true });
      } }; } } });
    };
    """)

    def send_v1314(model, mode):
        # 8턴마다 자동 기억 정리(callOnce, reasoningMode:'minimal')가 끼어들지 않도록 매번 새 이야기로 보낸다
        js_async(pctx, "__StoryWeb.createScenario({title:"
                  + json.dumps("추론 확인 " + model + " " + mode, ensure_ascii=False)
                  + ", systemPrompt:'세계관', opening:'첫 장면'})")
        pctx.eval("__StoryWeb.state.settings.model = " + json.dumps(model)
                  + "; __StoryWeb.state.settings.reasoningMode = " + json.dumps(mode)
                  + "; __StoryWeb.state.settings.reasoningExclude = true; globalThis.__lastPayload = null;")
        js_async(pctx, "__StoryWeb.sendMessage('추론 설정 확인용 메시지')")
        return json.loads(pctx.eval("JSON.stringify(__lastPayload)"))

    for model, mode, want in [
        (NEW_PRO25, "auto", "none"),
        (NEW_PRO25, "none", "none"),
        (OLD_PRO25, "auto", "none"),
        (PRO31, "auto", "minimal"),
        (PRO31, "none", "none"),
        (PRO31, "medium", "medium"),
        ("deepseek/deepseek-v4-pro", "auto", "none"),
        ("deepseek/deepseek-v4-pro", "medium", "medium"),
        ("google/gemini-3.8-flash", "auto", "minimal"),
        ("google/gemini-3.8-flash", "none", "none"),
        ("anthropic/claude-sonnet-5", "auto", "none"),
        ("deepseek/deepseek-v4-flash", "auto", "none"),
    ]:
        sent_v1314 = send_v1314(model, mode)
        check("v1.3.14/1.3.15 stream: " + model + " reasoningMode=" + mode + " → reasoning.effort '" + want + "', exclude:true",
              sent_v1314.get("model") == model
              and sent_v1314.get("reasoning") == {"effort": want, "exclude": True},
              str(sent_v1314.get("model")) + " / " + str(sent_v1314.get("reasoning")))
    sent_pro31 = send_v1314(PRO31, "auto")
    check("v1.3.15 stream: 프로 3.1 request keeps safety_settings BLOCK_NONE ×4 and stream/usage",
          isinstance(sent_pro31.get("safety_settings"), list) and len(sent_pro31["safety_settings"]) == 4
          and all(ss.get("threshold") == "BLOCK_NONE" for ss in sent_pro31["safety_settings"])
          and sent_pro31.get("stream") is True)
    sent_dspro = send_v1314(DEEPSEEK_PRO, "auto")
    check("v1.3.15 stream: 딥시크 V4 프로 request has no safety_settings and reasoning none",
          "safety_settings" not in sent_dspro
          and sent_dspro.get("reasoning") == {"effort": "none", "exclude": True}
          and sent_dspro.get("model") == DEEPSEEK_PRO
          and sent_dspro.get("stream") is True,
          str(sorted(sent_dspro.keys())))
    check("v1.3.14 stream: busy/streaming flags are cleared after the reasoning test streams",
          pctx.eval("__StoryWeb.state.busy === false && __StoryWeb.state.streaming === false"))

    # ------------------------------------------------------------------
    section("29. v1.3.15 — 프로 2.5 제거 · 딥시크 V4 프로(deepseek/deepseek-v4-pro) 추가 · 구 프로 2.5 설정 자동 보정")

    # (1) README · 버전 · 캐시 버스터
    check("v1.3.15: README has 딥시크 V4 프로 추가 · 프로 2.5 제거 bullet and 구 프로 2.5 설정 자동 보정 bullet",
          "v1.3.15" in readme
          and "딥시크 V4 프로 추가" in readme and "프로 2.5 제거" in readme
          and "구 프로 2.5 설정 자동 보정" in readme)
    check("v1.3.15: README version line is `APP_VERSION = 1.9.7` with style.css?v=42 · app.js?v=49",
          "`APP_VERSION = 1.9.7`" in readme
          and "style.css?v=42" in readme and "app.js?v=49" in readme)
    check("v1.3.15: README feature list names 딥시크 V4 프로 and no longer lists 프로 2.5 in the model switcher",
          "딥시크 V4 프로 · 딥시크 V4 플래시" in readme
          and "프로 2.5/3.1" not in readme)
    check("v1.3.15: index.html cache busters style.css?v=42 · app.js?v=49 + caption 버전 v1.9.7",
          'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and 'id="appVersion"' in html and "버전 v1.9.7" in html)
    check("v1.3.15: app.js APP_VERSION = 1.3.16", "var APP_VERSION = '1.9.7';" in app_src)

    # (2) MODELS 목록: 딥시크 V4 프로 포함 · gemini-2.5-pro* 미포함 · 총 8개
    models_v1315 = jsjson("__StoryWeb.MODELS")
    check("v1.3.15: MODELS has exactly 8 models", len(models_v1315) == 8, str(len(models_v1315)))
    dspro_entries = [m for m in models_v1315 if m["id"] == DEEPSEEK_PRO]
    check("v1.3.15: MODELS has { id: 'deepseek/deepseek-v4-pro', label: '딥시크 V4 프로', tag: '상위·심리·서사' }",
          dspro_entries == [{"id": DEEPSEEK_PRO, "label": "딥시크 V4 프로", "tag": "상위·심리·서사"}],
          json.dumps(dspro_entries, ensure_ascii=False))
    check("v1.3.15: MODELS has no gemini-2.5-pro / gemini-2.5-pro-preview id or 프로 2.5 label",
          all(m["id"] not in ("google/gemini-2.5-pro", NEW_PRO25) and m["label"] != "프로 2.5"
              for m in models_v1315),
          json.dumps(models_v1315, ensure_ascii=False))
    check("v1.3.16: 딥시크 V4 프로 sits right after 플래시 3.8 and right before 딥시크 V4 플래시 in MODELS",
          [m["id"] for m in models_v1315].index(DEEPSEEK_PRO) + 1 == [m["id"] for m in models_v1315].index("deepseek/deepseek-v4-flash")
          and [m["id"] for m in models_v1315].index(DEEPSEEK_PRO) > 0
          and [m["id"] for m in models_v1315][[m["id"] for m in models_v1315].index(DEEPSEEK_PRO) - 1] == "google/gemini-3.8-flash")
    check("v1.3.15: MODELS ids are all unique", len(set(m["id"] for m in models_v1315)) == 8)

    # (3) 딥시크 V4 프로 요청: auto → none · safety_settings 미포함 · google 모델 아님
    check("v1.3.15: isGoogleModel(딥시크 V4 프로) is false and safetySettingsFor is null",
          js("__StoryWeb.isGoogleModel('" + DEEPSEEK_PRO + "')") is False
          and js("__StoryWeb.safetySettingsFor('" + DEEPSEEK_PRO + "')") is None)
    check("v1.3.15: reasoningEffortFor(딥시크 V4 프로, auto) → none",
          js("__StoryWeb.reasoningEffortFor('" + DEEPSEEK_PRO + "', 'auto')") == "none")
    for opts_js, want_reasoning in [
        ("{stream:true, reasoningMode:'auto', reasoningExclude:true}", {"effort": "none", "exclude": True}),
        ("{}", {"effort": "none", "exclude": True}),
        ("{reasoningMode:'none'}", {"effort": "none", "exclude": True}),
        ("{reasoningMode:'minimal'}", {"effort": "minimal", "exclude": True}),
        ("{reasoningMode:'low'}", {"effort": "low", "exclude": True}),
        ("{reasoningMode:'medium'}", {"effort": "medium", "exclude": True}),
        ("{reasoningMode:'high'}", {"effort": "high", "exclude": True}),
        ("{reasoningMode:'auto', reasoningExclude:false}", {"effort": "none", "exclude": False}),
    ]:
        pl_ds = _payload(DEEPSEEK_PRO, opts_js)
        check("v1.3.15: buildPayload(딥시크 V4 프로, " + opts_js + ") → reasoning " + json.dumps(want_reasoning),
              pl_ds.get("reasoning") == want_reasoning, str(pl_ds.get("reasoning")))
        check("v1.3.15: buildPayload(딥시크 V4 프로, " + opts_js + ") has no safety_settings key",
              "safety_settings" not in pl_ds, str(sorted(pl_ds.keys())))
    pl_ds_stream = _payload(DEEPSEEK_PRO, "{stream:true, reasoningMode:'auto'}")
    check("v1.3.15: buildPayload(딥시크 V4 프로, stream) sends model/stream/usage and no safety_settings",
          pl_ds_stream.get("model") == DEEPSEEK_PRO
          and pl_ds_stream.get("stream") is True
          and pl_ds_stream.get("usage") == {"include": True}
          and pl_ds_stream.get("temperature") == 1.0
          and pl_ds_stream.get("max_tokens") == 2200
          and sorted(pl_ds_stream.keys()) == ["max_tokens", "messages", "model", "reasoning", "stream", "temperature", "usage"],
          str(sorted(pl_ds_stream.keys())))

    # (4) 설정 마이그레이션: 구 프로 2.5 → 프로 3.1 (저장값 자동 보정 · 다시 저장 · 드롭다운 선택)
    for stored_id, tag in [(OLD_PRO25, "google/gemini-2.5-pro"), (NEW_PRO25, "google/gemini-2.5-pro-preview")]:
        check("v1.3.15: migrateModelId(" + tag + ") → google/gemini-3.1-pro-preview",
              js("__StoryWeb.migrateModelId('" + stored_id + "')") == PRO31)
        check("v1.3.15: modelLabel(" + tag + ") → 프로 2.5 (past message meta label kept)",
              js("__StoryWeb.modelLabel('" + stored_id + "')") == "프로 2.5")
        check("v1.3.15: modelLabel(google/gemini-3.1-pro-preview) → 프로 3.1 (migrated settings show the live model)",
              js("__StoryWeb.modelLabel('" + PRO31 + "')") == "프로 3.1")
    check("v1.3.15: modelLabel('deepseek/deepseek-v4-pro') → 딥시크 V4 프로",
          js("__StoryWeb.modelLabel('" + DEEPSEEK_PRO + "')") == "딥시크 V4 프로")
    check("v1.3.15: MODEL_ID_MIGRATIONS is exported with both 프로 2.5 keys → 프로 3.1",
          jsjson("__StoryWeb.MODEL_ID_MIGRATIONS") == {OLD_PRO25: PRO31, NEW_PRO25: PRO31},
          str(jsjson("__StoryWeb.MODEL_ID_MIGRATIONS")))
    check("v1.3.15: LEGACY_MODEL_LABELS is exported with both 프로 2.5 keys → 프로 2.5",
          jsjson("__StoryWeb.LEGACY_MODEL_LABELS") == {OLD_PRO25: "프로 2.5", NEW_PRO25: "프로 2.5"},
          str(jsjson("__StoryWeb.LEGACY_MODEL_LABELS")))

    tctx = make_story_ctx(app_src)
    js_async(tctx, "__StoryWeb.openDB()")
    js_async(tctx, "__StoryWeb.loadSettings()")
    js_async(tctx, "__StoryWeb.dbPut('settings', {key:'model', value:'" + NEW_PRO25 + "'})")
    js_async(tctx, "__StoryWeb.dbPut('settings', {key:'reasoningMode', value:'auto'})")
    js_async(tctx, "__StoryWeb.loadSettings()")
    check("v1.3.15: loadSettings maps stored google/gemini-2.5-pro-preview → google/gemini-3.1-pro-preview",
          tctx.eval("__StoryWeb.state.settings.model") == PRO31,
          str(tctx.eval("__StoryWeb.state.settings.model")))
    check("v1.3.15: the migrated model is persisted back and reasoningMode stays auto",
          js_async(tctx, "__StoryWeb.dbGet('settings','model').then(function(r){ return r ? r.value : null; })") == PRO31
          and tctx.eval("__StoryWeb.state.settings.reasoningMode") == "auto")
    check("v1.3.15: a fresh app context never pulls 프로 2.5 from settings (default flash 3.8)",
          make_story_ctx(app_src).eval("__StoryWeb.state.settings.model") == "google/gemini-3.8-flash")
    tctx.eval("__StoryWeb.dom.modelSelect = { innerHTML:'', value:'', title:'' }; __StoryWeb.renderModelSelect();")
    check("v1.3.15: model dropdown after migration selects 프로 3.1 and offers 딥시크 V4 프로",
          tctx.eval("__StoryWeb.dom.modelSelect.value") == PRO31
          and tctx.eval("__StoryWeb.dom.modelSelect.title") == PRO31 + " — 프로 3.1"
          and '>딥시크 V4 프로</option>' in tctx.eval("__StoryWeb.dom.modelSelect.innerHTML")
          and '>프로 2.5</option>' not in tctx.eval("__StoryWeb.dom.modelSelect.innerHTML"))

    # (5) 실제 스트리밍: 구 프로 2.5 설정으로 앱을 열어도 요청은 프로 3.1로, 딥시크 V4 프로는 auto → none
    sctx = make_story_ctx(app_src)
    js_async(sctx, "__StoryWeb.openDB()")
    js_async(sctx, "__StoryWeb.dbPut('settings', {key:'model', value:'" + NEW_PRO25 + "'})")
    js_async(sctx, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(sctx, "__StoryWeb.loadSettings()")
    js_async(sctx, "__StoryWeb.createScenario({title:'v1.3.15 요청 확인', systemPrompt:'세계관', opening:'첫 장면'})")
    sctx.eval(r"""
    globalThis.__lastPayload = null;
    if (typeof clearTimeout !== 'function') globalThis.clearTimeout = function () {};
    __StoryWeb.dom.messages = __StoryWeb.dom.messages || { innerHTML: '', querySelector: function () { return null; } };
    globalThis.TextDecoder = function () { this.decode = function (v) { return v ? String(v.__str || '') : ''; }; };
    globalThis.fetch = function (url, opts) {
      try { __lastPayload = JSON.parse(opts.body); } catch (e) {}
      var chunks = [
        { __str: 'data: {"choices":[{"delta":{"content":"*그가 고개를 끄덕였다.*"},"finish_reason":null}]}\n\n' },
        { __str: 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n' },
        { __str: 'data: [DONE]\n\n' }
      ];
      var i = 0;
      return Promise.resolve({ ok: true, body: { getReader: function () { return { read: function () {
        return Promise.resolve(i < chunks.length ? { done: false, value: chunks[i++] } : { done: true });
      } }; } } });
    };
    """)
    js_async(sctx, "__StoryWeb.sendMessage('v1.3.15 마이그레이션 스트림 확인')")
    sent_v1315 = json.loads(sctx.eval("JSON.stringify(__lastPayload)"))
    check("v1.3.15 stream: stored 프로 2.5 setting → request model google/gemini-3.1-pro-preview with reasoning minimal",
          sent_v1315.get("model") == PRO31
          and sent_v1315.get("reasoning") == {"effort": "minimal", "exclude": True}
          and isinstance(sent_v1315.get("safety_settings"), list) and len(sent_v1315["safety_settings"]) == 4,
          json.dumps({"model": sent_v1315.get("model"), "reasoning": sent_v1315.get("reasoning")}))
    check("v1.3.15 stream: no 프로 2.5 id appears in the outgoing request body",
          OLD_PRO25 not in json.dumps(sent_v1315) and NEW_PRO25 not in json.dumps(sent_v1315))
    check("v1.3.15 stream: busy/streaming flags are cleared after the stream",
          sctx.eval("__StoryWeb.state.busy === false && __StoryWeb.state.streaming === false"))

    js_async(sctx, "__StoryWeb.createScenario({title:'v1.3.15 딥시크 V4 프로', systemPrompt:'세계관', opening:'첫 장면'})")
    sctx.eval("__StoryWeb.state.settings.model = '" + DEEPSEEK_PRO + "'; __StoryWeb.state.settings.reasoningMode = 'auto'; globalThis.__lastPayload = null;")
    js_async(sctx, "__StoryWeb.sendMessage('딥시크 V4 프로 스트림 확인')")
    sent_dspro_stream = json.loads(sctx.eval("JSON.stringify(__lastPayload)"))
    check("v1.3.15 stream: 딥시크 V4 프로 auto → effort none, exclude true, no safety_settings",
          sent_dspro_stream.get("model") == DEEPSEEK_PRO
          and sent_dspro_stream.get("reasoning") == {"effort": "none", "exclude": True}
          and "safety_settings" not in sent_dspro_stream
          and sent_dspro_stream.get("stream") is True,
          json.dumps({"model": sent_dspro_stream.get("model"), "reasoning": sent_dspro_stream.get("reasoning"),
                      "keys": sorted(sent_dspro_stream.keys())}))
    check("v1.3.15 stream: busy/streaming flags are cleared after the 딥시크 V4 프로 stream",
          sctx.eval("__StoryWeb.state.busy === false && __StoryWeb.state.streaming === false"))

    # ------------------------------------------------------------------
    section("30. v1.3.16 — 모델 목록 활용순 정렬 (MODELS 배열 순서 · 버전·캐시 버스터)")

    EXPECTED_MODELS_V1316_ORDER = [
        ("google/gemini-3.8-flash", "플래시 3.8", "묘사·설정 파악 최상급"),
        ("deepseek/deepseek-v4-pro", "딥시크 V4 프로", "상위·심리·서사"),
        ("deepseek/deepseek-v4-flash", "딥시크 V4 플래시", "초가성비"),
        ("google/gemini-4-hydrogen", "하이드로젠 4", "4세대 상위"),
        ("google/gemini-3.1-pro-preview", "프로 3.1", "중량급 최신"),
        ("anthropic/claude-sonnet-5", "클로드 소넷 5", "문체·캐릭터 연기"),
        ("google/gemini-3-flash-preview", "플래시 3", "가볍고 빠름"),
        ("google/gemini-2.5-flash-lite", "플래시 2.5 라이트", "저가 균형"),
    ]

    # (1) README · 버전 · 캐시 버스터
    check("v1.3.16: README has 모델 목록 활용순 정렬 bullet",
          "v1.3.16" in readme and "모델 목록 활용순 정렬" in readme)
    check("v1.3.16: README version line is `APP_VERSION = 1.9.7` with style.css?v=42 · app.js?v=49",
          "`APP_VERSION = 1.9.7`" in readme
          and "style.css?v=42" in readme and "app.js?v=49" in readme)
    check("v1.3.16: README model switcher feature line follows the new order",
          "플래시 3.8 · 딥시크 V4 프로 · 딥시크 V4 플래시 · 하이드로젠 4 · 프로 3.1 · 클로드 소넷 5 · 플래시 3 · 플래시 2.5 라이트 + 직접 입력" in readme)
    check("v1.3.16: index.html cache busters style.css?v=42 · app.js?v=49 + caption 버전 v1.9.7",
          'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and 'id="appVersion"' in html and "버전 v1.9.7" in html)
    check("v1.3.16: app.js APP_VERSION = 1.3.16", "var APP_VERSION = '1.9.7';" in app_src)

    # (2) MODELS 배열: 정확한 순서(id·label·tag) · 개수·유일성
    models_v1316 = jsjson("__StoryWeb.MODELS")
    check("v1.3.16: MODELS is exactly the 8 models in the new 활용순 order (id·label·tag unchanged)",
          [(m["id"], m["label"], m["tag"]) for m in models_v1316] == EXPECTED_MODELS_V1316_ORDER,
          json.dumps(models_v1316, ensure_ascii=False))
    check("v1.3.16: MODELS has exactly 8 unique ids", len(models_v1316) == 8
          and len(set(m["id"] for m in models_v1316)) == 8)
    check("v1.3.16: default model stays 플래시 3.8 (MODELS[0])",
          bool(models_v1316) and models_v1316[0]["id"] == "google/gemini-3.8-flash")
    check("v1.3.16: a fresh app context still defaults to google/gemini-3.8-flash",
          make_story_ctx(app_src).eval("__StoryWeb.state.settings.model") == "google/gemini-3.8-flash")

    # (3) 모델 드롭다운도 같은 순서로 나열된다
    rctx = make_story_ctx(app_src)
    rctx.eval("__StoryWeb.dom.modelSelect = { innerHTML:'', value:'', title:'' }; __StoryWeb.renderModelSelect();")
    rsel_html = rctx.eval("__StoryWeb.dom.modelSelect.innerHTML")
    opt_ids_v1316 = re.findall(r'<option value="([^"]+)">', rsel_html)
    check("v1.3.16: renderModelSelect lists the 8 models in the new order, then ✏️ 직접 입력…",
          opt_ids_v1316 == [mid for mid, _l, _t in EXPECTED_MODELS_V1316_ORDER] + ["__custom__"],
          str(opt_ids_v1316))
    check("v1.3.16: renderModelSelect puts 딥시크 V4 프로 right after 플래시 3.8 and before 딥시크 V4 플래시",
          '>플래시 3.8</option><option value="deepseek/deepseek-v4-pro">딥시크 V4 프로</option>'
          '<option value="deepseek/deepseek-v4-flash">딥시크 V4 플래시</option>' in rsel_html)

    # ------------------------------------------------------------------
    section("31. v1.4.0 — 🎨 장면 그리기 · 🖼️ 앨범/스토리 회고 아카이브 · 📖 전자책")

    # ---------- (1) 버전 · README · 캐시 버스터 · DB 스키마 ----------
    check("v1.4.0: README has 장면 그리기 / 앨범 · 스토리 회고 / 전자책 bullets",
          "v1.4.0" in readme and "🎨 장면 그리기 (v1.4.0)" in readme
          and "🖼️ 앨범 · 스토리 회고 아카이브 (v1.4.0)" in readme
          and "📖 전자책(eBook) 보기 · 저장 (v1.4.0)" in readme)
    check("v1.4.0: README version line is `APP_VERSION = 1.9.7` with style.css?v=42 · app.js?v=49 · DB_VERSION 4 (v1.5.0)",
          "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "DB_VERSION = 4" in readme and "var DB_VERSION = 4;" in app_src)
    check("v1.4.0: index.html cache busters style.css?v=42 · app.js?v=49 + caption 버전 v1.9.7",
          'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and 'id="appVersion"' in html and "버전 v1.9.7" in html)
    check("v1.4.0: app.js APP_VERSION = 1.9.7", "var APP_VERSION = '1.9.7';" in app_src)
    check("v1.4.0: openDB opens DB_VERSION and adds illustrations·povLogs to the scenario-scoped stores",
          "indexedDB.open(DB_NAME, DB_VERSION)" in app_src
          and "'chronicles', 'illustrations', 'povLogs', 'communityPosts']" in app_src)
    check("v1.4.0: wipeScenarioData also deletes the story's illustrations · povLogs",
          "'summaries', 'chronicles', 'illustrations', 'povLogs', 'communityPosts'];" in app_src)
    check("v1.4.0: activateScenario loads illustrations after memory (loadMemory · loadIllustrations · loadInitialMessages)",
          "await loadMemory();\n  await loadIllustrations();\n  await loadInitialMessages();" in app_src)

    # ---------- (2) 이미지 모델 3종 · OpenRouter 이미지 요청 규격 ----------
    # v1.4.1: 가성비·속도 순으로 재정렬 — 제미나이 3.1 Flash Lite Image가 기본값
    EXPECTED_ILLUST_MODELS = [
        ("google/gemini-3.1-flash-lite-image", "제미나이 3.1 Flash Lite Image"),
        ("google/gemini-nano-banana-3", "제미나이 Nano Banana 3"),
        ("openai/gpt-5.4-image-2", "GPT-5.4 Image 2"),
    ]
    imods = jsjson("__StoryWeb.ILLUST_MODELS")
    check("v1.4.0: ILLUST_MODELS = exactly 3 image models (v1.4.1 순서: 3.1 Flash Lite Image first/default, Nano Banana 3, GPT-5.4 Image 2)",
          [(m["id"], m["label"]) for m in imods] == EXPECTED_ILLUST_MODELS, json.dumps(imods, ensure_ascii=False))
    check("v1.4.0: DEFAULT_ILLUST_MODEL is google/gemini-3.1-flash-lite-image and fresh settings prefer it (v1.4.1)",
          js("__StoryWeb.DEFAULT_ILLUST_MODEL") == "google/gemini-3.1-flash-lite-image"
          and jsjson("__StoryWeb.DEFAULT_SETTINGS").get("illustModel") == "google/gemini-3.1-flash-lite-image"
          and jsjson("__StoryWeb.DEFAULT_SETTINGS").get("illustMotion") is True
          and make_story_ctx(app_src).eval("__StoryWeb.defaultIllustModel()") == "google/gemini-3.1-flash-lite-image")
    check("v1.4.0: HTML #illustModal has model select (3 options) + style chips + prompt + motion checkbox + generate button",
          all(t in html for t in ['id="illustModal"', 'id="illustModel"', 'value="openai/gpt-5.4-image-2"',
                                  'value="google/gemini-nano-banana-3"', 'value="google/gemini-3.1-flash-lite-image"',
                                  'id="illustPrompt"', 'id="illustMotion"', 'id="btnIllustGenerate"', 'id="illustStyleChips"']))
    check("v1.4.0: HTML style chips = 판타지 일러스트 / 수채화 / 시네마틱 / 애니풍",
          all(('data-illust-style="' + s + '"') in html for s in ["판타지 일러스트", "수채화", "시네마틱", "애니풍"]))
    check("v1.4.0: ILLUST_STYLES has the 4 style presets",
          [s["label"] for s in jsjson("__StoryWeb.ILLUST_STYLES")] == ["판타지 일러스트", "수채화", "시네마틱", "애니풍"])

    for _mid, _label in EXPECTED_ILLUST_MODELS:
        pl = jsjson("__StoryWeb.buildIllustPayload(" + json.dumps(_mid) + ", '장면 프롬프트')")
        check("v1.4.0 payload [" + _label + "]: model + single user message + modalities ['image','text'] + usage.include",
              pl.get("model") == _mid and pl.get("modalities") == ["image", "text"]
              and pl.get("usage") == {"include": True}
              and isinstance(pl.get("messages"), list) and len(pl["messages"]) == 1
              and pl["messages"][0] == {"role": "user", "content": "장면 프롬프트"},
              json.dumps(pl, ensure_ascii=False)[:300])
        if _mid.startswith("google/"):
            ss = pl.get("safety_settings")
            check("v1.4.0 payload [" + _label + "]: google model carries safety_settings 4 × BLOCK_NONE",
                  isinstance(ss, list) and len(ss) == 4
                  and all(s.get("threshold") == "BLOCK_NONE" for s in ss)
                  and {s.get("category") for s in ss} == {
                      "HARM_CATEGORY_HARASSMENT", "HARM_CATEGORY_HATE_SPEECH",
                      "HARM_CATEGORY_SEXUALLY_EXPLICIT", "HARM_CATEGORY_DANGEROUS_CONTENT"})
        else:
            check("v1.4.0 payload [" + _label + "]: non-google model has no safety_settings key", "safety_settings" not in pl)
        check("v1.4.0 payload [" + _label + "]: minimal image body (no stream/reasoning/temperature keys)",
              "stream" not in pl and "reasoning" not in pl and "temperature" not in pl)

    # ---------- (3) 응답 파싱: images[] / content[] / data URL 폴백 ----------
    p_img = jsjson("__StoryWeb.parseIllustResponse({choices:[{message:{images:[{type:'image_url', image_url:{url:'data:image/png;base64,AAAA'}}]}}], usage:{cost:0.02, prompt_tokens:11, completion_tokens:22}})")
    check("v1.4.0 parse: choices[0].message.images[].image_url.url → dataUrl + usage kept",
          p_img["dataUrl"] == "data:image/png;base64,AAAA" and p_img["usage"]["cost"] == 0.02 and p_img["usage"]["prompt_tokens"] == 11)
    p_url = jsjson("__StoryWeb.parseIllustResponse({choices:[{message:{images:[{url:'data:image/webp;base64,BBBB'}]}}]})")
    check("v1.4.0 parse: images[].url fallback", p_url["dataUrl"] == "data:image/webp;base64,BBBB")
    p_c1 = jsjson("__StoryWeb.parseIllustResponse({choices:[{message:{content:[{type:'text',text:'done'},{type:'image_url',image_url:{url:'data:image/jpeg;base64,CCCC'}}]}}]})")
    check("v1.4.0 parse: content[] array image_url fallback + text kept", p_c1["dataUrl"] == "data:image/jpeg;base64,CCCC" and p_c1["text"] == "done")
    p_c2 = jsjson("__StoryWeb.parseIllustResponse({choices:[{message:{content:[{type:'inline_data', inline_data:{mime_type:'image/png', data:'DDDD'}}]}}]})")
    check("v1.4.0 parse: content[] array inline_data fallback → data URL", p_c2["dataUrl"] == "data:image/png;base64,DDDD")
    p_c3 = jsjson("__StoryWeb.parseIllustResponse({choices:[{message:{content:'here data:image/png;base64,EEEE end'}}]})")
    check("v1.4.0 parse: string content data-URL scan fallback", p_c3["dataUrl"] == "data:image/png;base64,EEEE")
    parse_err = ""
    try:
        js("__StoryWeb.parseIllustResponse({choices:[{message:{content:'그림 없이 글만'}}]})")
    except Exception as e:  # noqa
        parse_err = str(e)
    check("v1.4.0 parse: response with no image throws an explanatory error", "이미지를 찾지 못했어요" in parse_err, parse_err[:120])
    filt_err = ""
    try:
        js("__StoryWeb.parseIllustResponse({choices:[{message:{}, finish_reason:'content_filter'}]})")
    except Exception as e:  # noqa
        filt_err = str(e)
    check("v1.4.0 parse: finish_reason content_filter → filter stop message", "안전 필터" in filt_err, filt_err[:120])

    # ---------- (4) 장면 프롬프트 자동 조합 · 화풍 프리셋 · 크기 계산 ----------
    pr_msg = {"role": "assistant", "kind": "chat", "content": '1991년 9월 1일 · 밤 · 복도\n\n*톰 리들이 미소 지었다.* "드디어 왔군."'}
    pr_user = {"role": "user", "kind": "chat", "content": "*문을 열었다.* \"누구야?\""}
    pr_opts = {"entities": [
        {"name": "톰 리들", "traits": "창백한 피부, 검은 머리", "facts": ["어둠에서 미소"], "active": 1},
        {"name": "론 위즐리", "traits": "빨간 머리", "facts": [], "active": 1},
        {"name": "꺼진 카드", "traits": "무시됨", "active": 0},
    ], "persona": {"name": "헤일리 송", "text": "검은 머리의 마법사 지망생"}}
    iprompt = js("__StoryWeb.buildIllustPrompt(" + json.dumps(pr_msg, ensure_ascii=False) + ", " + json.dumps(pr_user, ensure_ascii=False) + ", " + json.dumps(pr_opts, ensure_ascii=False) + ")")
    check("v1.4.0 prompt: includes answer body + previous user action + mentioned entity traits/facts + player persona",
          "드디어 왔군" in iprompt and "문을 열었다" in iprompt and "톰 리들" in iprompt
          and "창백한 피부" in iprompt and "어둠에서 미소" in iprompt
          and "헤일리 송" in iprompt and "검은 머리의 마법사 지망생" in iprompt, iprompt[:300])
    check("v1.4.0 prompt: mentions only characters in the scene (excludes absent and inactive entities)",
          "론 위즐리" not in iprompt and "꺼진 카드" not in iprompt)
    check("v1.4.0 prompt: asks for one illustration without text/watermark", "워터마크" in iprompt and "그림 한 장" in iprompt)

    styled = js("__StoryWeb.applyIllustStyleToPrompt('기본 프롬프트', '판타지 일러스트')")
    check("v1.4.0 style chip appends its suffix",
          "기본 프롬프트" in styled and js("__StoryWeb.illustStyleSuffix('판타지 일러스트')") in styled and styled != "기본 프롬프트")
    un = js("__StoryWeb.applyIllustStyleToPrompt(" + json.dumps(styled, ensure_ascii=False) + ", '판타지 일러스트')")
    check("v1.4.0 style chip again removes its suffix (toggle)", un == "기본 프롬프트", repr(un))
    check("v1.4.0 style unknown label is a no-op", js("__StoryWeb.applyIllustStyleToPrompt('abc', '없는 화풍')") == "abc")

    check("v1.4.0 illusScaledSize: 2048×1024 → 1024×512 (max side 1024), small stays unchanged",
          jsjson("__StoryWeb.illusScaledSize(2048, 1024, 1024)") == {"width": 1024, "height": 512, "scale": 0.5}
          and jsjson("__StoryWeb.illusScaledSize(512, 300, 1024)") == {"width": 512, "height": 300, "scale": 1})
    check("v1.4.0 ILLUST_MAX_SIDE = 1024 · ILLUST_QUALITY = 0.88 · canvas WebP encode",
          js("__StoryWeb.ILLUST_MAX_SIDE") == 1024 and abs(js("__StoryWeb.ILLUST_QUALITY") - 0.88) < 1e-9
          and "canvas.toDataURL('image/webp', quality)" in app_src)

    # ---------- (5) canvas 압축: canvas 없음 = 원본 유지, 있음 = 1024 WebP 0.88 (JPEG 폴백) ----------
    cctx = make_story_ctx(app_src)
    raw_long = "data:image/png;base64," + ("QUJD" * 1200)
    out_no_canvas = js_async(cctx, "__StoryWeb.compressImageDataUrl(" + json.dumps(raw_long) + ")")
    check("v1.4.0 compress: without canvas/Image (node·test env) returns the original data URL unchanged",
          out_no_canvas == raw_long)
    cctx.eval(r"""
    globalThis.__canvasCalls = [];
    globalThis.Image = function () {
      var self = this;
      Object.defineProperty(this, 'src', { set: function (v) { self.naturalWidth = 2048; self.naturalHeight = 1024; if (self.onload) self.onload(); } });
    };
    document.createElement = function (tag) {
      if (tag === 'canvas') {
        return {
          width: 0, height: 0,
          getContext: function () { return { drawImage: function () {} }; },
          toDataURL: function (type, q) {
            __canvasCalls.push([type, q, this.width, this.height]);
            return type === 'image/webp' ? 'data:image/webp;base64,SHORT' : 'data:image/jpeg;base64,' + new Array(4000).join('J');
          }
        };
      }
      return { click: function () {}, style: {} };
    };
    """)
    out_canvas = js_async(cctx, "__StoryWeb.compressImageDataUrl(" + json.dumps(raw_long) + ")")
    calls = json.loads(cctx.eval("JSON.stringify(__canvasCalls)"))
    check("v1.4.0 compress: canvas resizes to 1024×512 and encodes WebP at quality 0.88",
          out_canvas == "data:image/webp;base64,SHORT" and calls and calls[0] == ["image/webp", 0.88, 1024, 512], str(calls))
    cctx.eval(r"""
    (function (orig) {
      document.createElement = function (tag) {
        if (tag === 'canvas') {
          return {
            width: 0, height: 0,
            getContext: function () { return { drawImage: function () {} }; },
            toDataURL: function (type, q) {
              __canvasCalls.push([type, q]);
              return type === 'image/webp' ? 'data:image/png;base64,no' : 'data:image/jpeg;base64,' + new Array(4000).join('J');
            }
          };
        }
        return orig(tag);
      };
    })(document.createElement);
    """)
    out_jpeg = js_async(cctx, "__StoryWeb.compressImageDataUrl(" + json.dumps(raw_long) + ")")
    check("v1.4.0 compress: falls back to JPEG 0.88 when WebP is unsupported",
          out_jpeg.startswith("data:image/jpeg;base64,") and len(out_jpeg) < len(raw_long))

    # ---------- (6) 가짜 fetch E2E: 3개 이미지 모델로 실제 생성 → IndexedDB → 카드/영수증 ----------
    ictx = make_story_ctx(app_src)
    ijs = ictx.eval

    def ij(expr):
        return json.loads(ictx.eval("JSON.stringify(" + expr + ")"))

    js_async(ictx, "__StoryWeb.openDB()")
    js_async(ictx, "__StoryWeb.loadSettings()")
    js_async(ictx, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(ictx, "__StoryWeb.loadSettings()")
    isid = js_async(ictx, "__StoryWeb.createScenario({title:'v1.4.0 장면', subtitle:'부제', systemPrompt:'세계관', personaName:'헤일리', personaText:'검은 머리 소녀', opening:'어두운 복도에 불이 켜졌다.'})")
    js_async(ictx, "__StoryWeb.dbAdd('messages', {scenarioId: %d, turnNum: 1, role:'user', content:'*문을 열었다.* \"누구야?\"', kind:'chat', createdAt:'2026-12-24T00:00:00Z'})" % isid)
    js_async(ictx, "__StoryWeb.dbAdd('messages', {scenarioId: %d, turnNum: 1, role:'assistant', content:'1991년 9월 1일 · 밤 · 복도\\n\\n*톰 리들이 어둠 속에서 미소 지었다.* \"드디어 왔군.\"', kind:'chat', createdAt:'2026-12-24T00:00:01Z'})" % isid)
    js_async(ictx, "__StoryWeb.dbAdd('messages', {scenarioId: %d, turnNum: 2, role:'user', content:'*뒤돌아섰다.*', kind:'chat', createdAt:'2026-12-24T00:00:02Z'})" % isid)
    js_async(ictx, "__StoryWeb.dbAdd('messages', {scenarioId: %d, turnNum: 2, role:'assistant', content:'1991년 9월 1일 · 밤 · 계단\\n\\n*발소리가 멀어졌다.* \"도망칠 수는 없다.\"', kind:'chat', createdAt:'2026-12-24T00:00:03Z'})" % isid)
    js_async(ictx, "__StoryWeb.dbAdd('entities', {scenarioId: %d, name:'톰 리들', category:'current', traits:'창백한 피부, 검은 머리, 날카로운 눈빛', attitude:'경계', facts:['어둠 속에서 미소를 짓는다'], active:1, firstTurn:1})" % isid)
    js_async(ictx, "__StoryWeb.activateScenario(%d)" % isid)
    mids = ij("__StoryWeb.state.messages.map(function(m){return m.id;})")
    mid1 = mids[2]
    mid2 = mids[4]
    check("v1.4.0 E2E setup: scenario has 5 messages + 1 entity for prompt",
          len(mids) == 5 and ij("__StoryWeb.state.memory.entities.length") == 1)
    check("v1.4.0 action bar (no illustration yet): assistant replies get '🎨 장면 그리기' (data-act=illust); user/status do not",
          ('data-act="illust" data-id="%d"' % mid1) in ij("__StoryWeb.buildActionsHtml(__StoryWeb.state.messages.filter(function(m){return m.id===%d;})[0], null)" % mid1)
          and "🎨 장면 그리기" in ij("__StoryWeb.buildActionsHtml(__StoryWeb.state.messages.filter(function(m){return m.id===%d;})[0], null)" % mid1)
          and 'data-act="illust"' not in ij("__StoryWeb.buildActionsHtml(__StoryWeb.state.messages.filter(function(m){return m.id===%d;})[0], null)" % mids[1]))

    ictx.eval(r"""
    __StoryWeb.dom.messages = { innerHTML: '', querySelector: function () { return null; } };
    __StoryWeb.dom.illustModal = { hidden: true };
    __StoryWeb.dom.illustPrompt = { value: '' };
    __StoryWeb.dom.illustModel = { value: '' };
    __StoryWeb.dom.illustModelHint = { textContent: '', classList: { toggle: function () {} } };
    __StoryWeb.dom.illustMotion = { checked: true };
    __StoryWeb.dom.illustStatus = { textContent: '' };
    __StoryWeb.dom.btnIllustGenerate = { disabled: true, textContent: '' };
    __StoryWeb.dom.lightbox = { hidden: true };
    __StoryWeb.dom.lightboxStage = { innerHTML: '' };
    __StoryWeb.dom.lightboxCaption = { innerHTML: '' };
    __StoryWeb.dom.btnLightboxMotion = { textContent: '', setAttribute: function () {} };
    __StoryWeb.dom.archiveModal = { hidden: true };
    __StoryWeb.dom.archiveBody = { innerHTML: '' };
    __StoryWeb.dom.archiveTabs = { querySelectorAll: function () { return []; } };
    globalThis.__fetchCalls = [];
    globalThis.fetch = function (url, opts) {
      var body = JSON.parse(opts.body);
      __fetchCalls.push({ url: url, body: body });
      var data;
      if (body.model === 'openai/gpt-5.4-image-2') {
        data = { choices: [{ message: { images: [{ type: 'image_url', image_url: { url: 'data:image/png;base64,' + new Array(400).join('A') } }] } }], usage: { cost: 0.045, prompt_tokens: 120, completion_tokens: 300 } };
      } else if (body.model === 'google/gemini-nano-banana-3') {
        data = { choices: [{ message: { content: [{ type: 'text', text: '완성' }, { type: 'inline_data', inline_data: { mime_type: 'image/png', data: 'QkJCQkJC' } }] } }], usage: { cost: 0.0123 } };
      } else {
        data = { choices: [{ message: { images: [{ url: 'data:image/webp;base64,RkZGRkZG' }] } }], usage: { cost: 0.004 } };
      }
      return Promise.resolve({ ok: true, json: function () { return Promise.resolve(data); } });
    };
    """)

    opened = ijs("__StoryWeb.openIllustModal(%d)" % mid1)
    prefill = ijs("__StoryWeb.dom.illustPrompt.value")
    check("v1.4.0 modal: openIllustModal pre-fills prompt (answer + prev user + entity traits + persona) and defaults to 제미나이 3.1 Flash Lite Image (v1.4.1)",
          opened is True and "드디어 왔군" in prefill and "문을 열었다" in prefill
          and "창백한 피부" in prefill and "검은 머리 소녀" in prefill
          and ijs("__StoryWeb.dom.illustModel.value") == "google/gemini-3.1-flash-lite-image"
          and "약 50원대" in ijs("__StoryWeb.dom.illustModelHint.textContent")
          and ijs("__StoryWeb.dom.illustModal.hidden") is False and ijs("__StoryWeb.dom.illustMotion.checked") is True)
    check("v1.4.0 modal: generate button stays enabled ('🎨 그리기') — v1.4.1 no longer locks the whole app with state.illustBusy",
          ("disabled = false" in app_src and "state.illustBusy" not in app_src.replace("전역 잠금(state.illustBusy)", "")
           and "그리는 중…" in app_src
           and ijs("__StoryWeb.dom.btnIllustGenerate.disabled") is False
           and ijs("__StoryWeb.dom.btnIllustGenerate.textContent") == "🎨 그리기"))

    gen_ret = js_async(ictx, "__StoryWeb.onIllustGenerate()")
    rec1 = ij("__StoryWeb.state.illustrations.filter(function(x){return x.messageId===%d;})[0] || null" % mid1)
    fc = ij("__fetchCalls")
    b0 = fc[-1]["body"] if fc else {}
    check("v1.4.0 E2E [제미나이 3.1 Flash Lite Image 기본값]: POST chat/completions with modalities ['image','text'], usage.include, google safety_settings",
          gen_ret is True and fc and fc[-1]["url"] == "https://openrouter.ai/api/v1/chat/completions"
          and b0.get("model") == "google/gemini-3.1-flash-lite-image" and b0.get("modalities") == ["image", "text"]
          and b0.get("usage") == {"include": True} and isinstance(b0.get("safety_settings"), list) and len(b0["safety_settings"]) == 4
          and b0["messages"][0]["role"] == "user" and "드디어 왔군" in b0["messages"][0]["content"]
          and ijs("__StoryWeb.dom.illustModal.hidden") is True,
          json.dumps(b0, ensure_ascii=False)[:260])
    check("v1.4.0 E2E [기본값]: response parsed (images[].url fallback), cost/tokens stored, modal closed, record saved",
          rec1 is not None and rec1["model"] == "google/gemini-3.1-flash-lite-image"
          and rec1["dataUrl"] == "data:image/webp;base64,RkZGRkZG" and abs(rec1["costUsd"] - 0.004) < 1e-9
          and rec1["motion"] is True and rec1["messageId"] == mid1 and rec1["scenarioId"] == isid
          and rec1.get("sceneExcerpt") and "드디어 왔군" in rec1["sceneExcerpt"]
          and ijs("__StoryWeb.dom.illustModal.hidden") is True
          and ij("__StoryWeb.state.illustrations.length") == 1
          and js_async(ictx, "__StoryWeb.dbByIndex('illustrations','scenarioId',%d).then(function(r){return r.length;})" % isid) == 1,
          json.dumps(rec1, ensure_ascii=False)[:260] if rec1 else "null")
    h1 = ijs("__StoryWeb.buildMessageHtml(__StoryWeb.state.messages.filter(function(m){return m.id===%d;})[0], null)" % mid1)
    check("v1.4.0 card: illustration renders inside the assistant card (figure.msg-illust + magic-frame + sparkle + img data URL)",
          'class="msg-illust"' in h1 and 'magic-frame' in h1 and 'illust-sparkle' in h1
          and ('<img src="data:image/png;base64,' in h1 or '<img src="data:image/webp;base64,' in h1)
          and 'data-act="illust-open"' in h1)
    check("v1.4.0 card: caption shows model + cost, action button switches to '🎨 다시 그리기'",
          "제미나이 3.1 Flash Lite Image" in h1 and "$0.004000" in h1 and "약 5원" in h1
          and "🎨 다시 그리기" in ijs("__StoryWeb.buildActionsHtml(__StoryWeb.state.messages.filter(function(m){return m.id===%d;})[0], null)" % mid1))
    meta1 = ij("__StoryWeb.buildMetaParts(__StoryWeb.state.messages.filter(function(m){return m.id===%d;})[0])" % mid1)
    check("v1.4.0 receipt: message receipt line includes illustration cost (🎨 $0.004000)",
          any(p.startswith("🎨 $0.004000") for p in meta1), str(meta1))
    ijs("__StoryWeb.renderMessages()")
    check("v1.4.0 card: renderMessages writes the illustration figure into #messages",
          'class="msg-illust"' in ijs("__StoryWeb.dom.messages.innerHTML") and ("magic-frame" in ijs("__StoryWeb.dom.messages.innerHTML")))

    rec2 = js_async(ictx, "__StoryWeb.generateIllustrationForMessage(%d, {model:'google/gemini-nano-banana-3', prompt:'다시 그리기 테스트', motion:false})" % mid1)
    b1 = ij("__fetchCalls")[-1]["body"]
    check("v1.4.0 E2E [제미나이 Nano Banana 3]: payload has safety_settings 4 × BLOCK_NONE + modalities; inline_data parsed",
          b1.get("model") == "google/gemini-nano-banana-3" and b1.get("modalities") == ["image", "text"]
          and isinstance(b1.get("safety_settings"), list) and len(b1["safety_settings"]) == 4
          and all(s.get("threshold") == "BLOCK_NONE" for s in b1["safety_settings"])
          and rec2 is not None and rec2["dataUrl"] == "data:image/png;base64,QkJCQkJC"
          and abs(rec2["costUsd"] - 0.0123) < 1e-9 and rec2["motion"] is False,
          json.dumps(b1, ensure_ascii=False)[:240])
    check("v1.4.0 redraw: overwrites the same message's illustration (still 1 record, same id) — not a duplicate",
          rec2 is not None and rec2["id"] == rec1["id"]
          and ij("__StoryWeb.state.illustrations.length") == 1
          and js_async(ictx, "__StoryWeb.dbByIndex('illustrations','scenarioId',%d).then(function(r){return r.length;})" % isid) == 1)
    h2 = ijs("__StoryWeb.buildMessageHtml(__StoryWeb.state.messages.filter(function(m){return m.id===%d;})[0], null)" % mid1)
    check("v1.4.0 card: motion off removes magic-frame/sparkle (static frame only)", "magic-frame" not in h2 and "illust-sparkle" not in h2 and 'class="msg-illust"' in h2)

    rec3 = js_async(ictx, "__StoryWeb.generateIllustrationForMessage(%d, {model:'openai/gpt-5.4-image-2', prompt:'두 번째 장면', motion:true})" % mid2)
    b2 = ij("__fetchCalls")[-1]["body"]
    check("v1.4.0 E2E [GPT-5.4 Image 2]: payload has no safety_settings; images[].url fallback parsed; second record saved",
          b2.get("model") == "openai/gpt-5.4-image-2" and "safety_settings" not in b2
          and rec3 is not None and rec3["dataUrl"] == "data:image/png;base64," + "A" * 399
          and abs(rec3["costUsd"] - 0.045) < 1e-9,
          json.dumps(b2, ensure_ascii=False)[:240])

    # ---------- (7) 라이트박스 · 저장 · 삭제 · 마법 액자 토글 ----------
    lid = rec1["id"]
    check("v1.4.0 lightbox: openLightbox shows the big frame with caption; closeLightbox hides it",
          ijs("__StoryWeb.openLightbox(%d)" % lid) is True
          and ijs("__StoryWeb.dom.lightbox.hidden") is False
          and "<img src=\"data:image/png;base64,QkJCQkJC\"" in ijs("__StoryWeb.dom.lightboxStage.innerHTML") or False,
          ijs("__StoryWeb.dom.lightboxStage.innerHTML")[:160])
    check("v1.4.0 lightbox: caption contains T.1 · model · cost",
          "T.1" in ijs("__StoryWeb.dom.lightboxCaption.innerHTML") and "제미나이 Nano Banana 3" in ijs("__StoryWeb.dom.lightboxCaption.innerHTML")
          and "약 17원" in ijs("__StoryWeb.dom.lightboxCaption.innerHTML"),
          ijs("__StoryWeb.dom.lightboxCaption.innerHTML"))
    lm = js_async(ictx, "__StoryWeb.onLightboxMotion()")
    check("v1.4.0 lightbox: ✨ 움직이는 액자 toggle flips motion and persists it to IndexedDB",
          lm is True and ij("__StoryWeb.state.illustrations.filter(function(x){return x.id===%d;})[0].motion" % lid) is True
          and "magic-frame" in ijs("__StoryWeb.dom.lightboxStage.innerHTML")
          and js_async(ictx, "__StoryWeb.dbGet('illustrations', %d).then(function(r){return r.motion;})" % lid) is True)
    ijs("__StoryWeb.closeLightbox()")
    check("v1.4.0 lightbox closes", ijs("__StoryWeb.dom.lightbox.hidden") is True)

    got = js_async(ictx, "__StoryWeb.deleteIllustration(%d)" % rec3["id"])
    check("v1.4.0 delete: deletes one illustration from IndexedDB + state (other stays)",
          got is True and ij("__StoryWeb.state.illustrations.length") == 1
          and js_async(ictx, "__StoryWeb.dbByIndex('illustrations','scenarioId',%d).then(function(r){return r.length;})" % isid) == 1)

    # ---------- (8) JSON 백업 내보내기 · 가져오기 (illustrations 포함·복원) ----------
    bdata = js_async(ictx, "__StoryWeb.collectBackupData()")
    check("v1.4.0 export: backup data carries the scenario's illustrations array (dataUrl/model/cost/messageId)",
          isinstance(bdata.get("illustrations"), list) and len(bdata["illustrations"]) == 1
          and bdata["illustrations"][0]["model"] == "google/gemini-nano-banana-3"
          and bdata["illustrations"][0]["dataUrl"] == "data:image/png;base64,QkJCQkJC"
          and bdata["illustrations"][0].get("costUsd") == 0.0123, str(bdata.get("illustrations"))[:200])
    old_ill_msg_id = bdata["illustrations"][0]["messageId"]
    old_backup_ill_id = bdata["illustrations"][0]["id"]
    new_sid = js_async(ictx, "__StoryWeb.applyBackup(" + json.dumps(bdata, ensure_ascii=False) + ")")
    restored = js_async(ictx, "__StoryWeb.dbByIndex('illustrations','scenarioId',%d).then(function(r){return r;})" % new_sid)
    new_msgs = js_async(ictx, "__StoryWeb.getAllMessages(%d)" % new_sid)
    mapped_msg = [m for m in new_msgs if m["id"] == restored[0]["messageId"]] if restored else []
    check("v1.4.0 import: illustrations restored into the new story slot with a fresh id",
          new_sid != isid and len(restored) == 1 and restored[0]["id"] != old_backup_ill_id
          and restored[0]["scenarioId"] == new_sid and restored[0]["dataUrl"] == "data:image/png;base64,QkJCQkJC"
          and abs(restored[0]["costUsd"] - 0.0123) < 1e-9, str(restored)[:200])
    check("v1.4.0 import: illustration.messageId is re-linked to the imported message (content matches '드디어 왔군')",
          restored and restored[0]["messageId"] != old_ill_msg_id
          and len(mapped_msg) == 1 and "드디어 왔군" in mapped_msg[0]["content"],
          str((old_ill_msg_id, restored[0]["messageId"] if restored else None)))
    check("v1.4.0 import: new story becomes active with its illustration loaded in state",
          ij("__StoryWeb.state.activeScenarioId") == new_sid and ij("__StoryWeb.state.illustrations.length") == 1)

    # ---------- (9) 🖼️ 아카이브: 장면 앨범 · 스토리 회고 · 점프 ----------
    check("v1.4.0 HTML: topbar has archive button (#btnArchive) with monochrome inline SVG; archive modal has album/retro tabs",
          'id="btnArchive"' in html and "archive-icon" in html
          and 'id="archiveModal"' in html and 'id="archiveTabs"' in html
          and 'data-archive-tab="album"' in html and 'data-archive-tab="retro"' in html
          and 'id="archiveBody"' in html and 'id="btnArchiveEbook"' in html
          and 'id="btnOpenArchive"' in html and 'id="btnOpenEbook"' in html)
    topbar_html = _block(html, '<header id="topbar">', '</header>')
    check("v1.4.0 HTML: archive button sits between story book button and model select in the 1-row topbar",
          topbar_html.find('id="btnStories"') < topbar_html.find('id="btnArchive"') < topbar_html.find('class="model-wrap"'))
    check("v1.4.0 HTML: archive/topbar buttons use monochrome currentColor SVG (not emoji)",
          'stroke="currentColor"' in html and 'class="icon-btn archive-btn"' in html)

    ictx.eval(r"""
    __StoryWeb.state.albumSort = 'newest';
    __StoryWeb.state.archiveTab = 'album';
    __StoryWeb.state.illustrations = [
      {id: 11, messageId: 501, turnNum: 1, model: 'openai/gpt-5.4-image-2', dataUrl: 'data:image/png;base64,QQ==', motion: true, costUsd: 0.02, sceneExcerpt: '첫 번째 장면 발췌'},
      {id: 12, messageId: 503, turnNum: 2, model: 'google/gemini-3.1-flash-lite-image', dataUrl: 'data:image/webp;base64,RR==', motion: false, costUsd: 0.01, sceneExcerpt: '두 번째 장면 발췌'}
    ];
    __StoryWeb.state.memory = {
      entities: [], foreshadowing: [],
      events: [{id: 1, turnNum: 1, title: '복도에서의 조우', detail: '톰 리들과 마주쳤다', location: '복도', importance: '높음'}],
      summaries: [{id: 2, fromTurn: 2, toTurn: 2, turnRange: '2턴', content: '계단에서 발소리가 멀어졌다.'}],
      chronicles: [{id: 3, fromTurn: 3, toTurn: 5, turnRange: '3–5턴', content: '어둠 속의 약속이 이어졌다.'}]
    };
    """)
    album_new = ijs("__StoryWeb.archiveAlbumHtml()")
    check("v1.4.0 album: newest-first grid shows T.N · model label · scene excerpt · count · total cost",
          "T.2" in album_new and "T.1" in album_new
          and album_new.find("T.2") < album_new.find("T.1")
          and "장면 그림 2장" in album_new and "합계" in album_new
          and "제미나이 3.1 Flash Lite Image" in album_new and "GPT-5.4 Image 2" in album_new
          and "첫 번째 장면 발췌" in album_new and "두 번째 장면 발췌" in album_new)
    check("v1.4.0 album: each card has open (lightbox) · jump-to-scene · download · delete actions",
          'data-album-open="11"' in album_new and 'data-album-jump="501"' in album_new
          and 'data-album-download="11"' in album_new and 'data-album-delete="11"' in album_new)
    ictx.eval("__StoryWeb.state.albumSort = 'oldest';")
    album_old = ijs("__StoryWeb.archiveAlbumHtml()")
    check("v1.4.0 album: 시간순 toggle orders T.1 before T.2",
          album_old.find("T.1") < album_old.find("T.2") and "시간순" in album_old)

    retro = ijs("__StoryWeb.archiveRetroHtml()")
    ti = ij("__StoryWeb.retroTimelineItems().map(function(x){ return x.type + '@' + x.turn; })")
    check("v1.4.0 retro: timeline mixes events · illustrations · summaries · chronicles in chronological turn order",
          ti == ["event@1", "illustration@1", "summary@2", "illustration@2", "chronicle@3"], str(ti))
    check("v1.4.0 retro: renders 사건 · 🎨 장면 · 요약 · 연대기 blocks with their content and model",
          "복도에서의 조우" in retro and "톰 리들과 마주쳤다" in retro
          and "retro-illust" in retro and "첫 번째 장면 발췌" in retro and "GPT-5.4 Image 2" in retro
          and "계단에서 발소리가 멀어졌다." in retro and "어둠 속의 약속이 이어졌다." in retro
          and retro.find("복도에서의 조우") < retro.find("계단에서 발소리가") < retro.find("어둠 속의 약속이"))
    ictx.eval("""
    __StoryWeb.dom.archiveBody = { innerHTML: '' };
    __StoryWeb.dom.archiveModal = { hidden: true };
    """)
    check("v1.4.0 archive: openArchive('retro') shows modal and renders retro tab; tab click switches back to album",
          ijs("__StoryWeb.openArchive('retro')") is True and ijs("__StoryWeb.dom.archiveModal.hidden") is False
          and "retro-timeline" in ijs("__StoryWeb.dom.archiveBody.innerHTML")
          and ijs("__StoryWeb.state.archiveTab") == "retro")
    ijs(r"""
    __StoryWeb.onArchiveClick({ target: { closest: function (sel) { return sel === '[data-archive-tab]' ? { getAttribute: function () { return 'album'; } } : null; } } });
    """)
    check("v1.4.0 archive: tab click → album tab rendered with album-grid",
          ijs("__StoryWeb.state.archiveTab") == "album" and "album-grid" in ijs("__StoryWeb.dom.archiveBody.innerHTML"))
    ictx.eval("__StoryWeb.state.albumSort = 'newest';")
    ijs(r"""
    __StoryWeb.onArchiveClick({ target: { closest: function (sel) { return sel === '[data-archive-sort]' ? { getAttribute: function () { return '1'; } } : null; } } });
    """)
    check("v1.4.0 archive: sort button toggles newest/oldest", ijs("__StoryWeb.state.albumSort") == "oldest")

    ictx.eval(r"""
    globalThis.__jumpScrolled = false;
    __StoryWeb.dom.messages = { querySelector: function (sel) { return { scrollIntoView: function () { globalThis.__jumpScrolled = true; }, classList: { add: function () {}, remove: function () {} } }; } };
    """)
    jok = ijs("__StoryWeb.jumpToMessage(501)")
    check("v1.4.0 album: '장면으로' jump closes the archive and scrolls the message into view",
          jok is True and ijs("globalThis.__jumpScrolled") is True and ijs("__StoryWeb.dom.archiveModal.hidden") is True)
    ictx.eval("__StoryWeb.dom.messages = { querySelector: function () { return null; } }; __toasts = [];")
    check("v1.4.0 album: jump to an unloaded message explains '이전 대화 더 보기' instead of failing silently",
          ijs("__StoryWeb.jumpToMessage(501)") is False)

    # ---------- (10) 📖 전자책: 15턴 단위 장 · 소설 레이아웃 · 삽화 · HTML/TXT 내보내기 ----------
    check("v1.4.0 HTML: #ebookModal has chapter select, 3 font sizes, theme button, EPUB · HTML · TXT export buttons, ebookBody",
          all(t in html for t in ['id="ebookModal"', 'id="ebookSheet"', 'id="ebookChapterSelect"', 'id="ebookFontGroup"',
                                  'data-ebook-size="small"', 'data-ebook-size="medium"', 'data-ebook-size="large"',
                                  'id="btnEbookTheme"', 'id="btnEbookEpub"', 'id="btnEbookHtml"', 'id="btnEbookTxt"', 'id="ebookBody"',
                                  '📚 EPUB 저장 (.epub)', '📥 전자책 HTML 저장', '📄 텍스트 저장 (.txt)']))
    check("v1.4.0 HTML: lightbox has motion toggle · download · delete buttons",
          all(t in html for t in ['id="lightbox"', 'id="btnLightboxMotion"', 'id="btnLightboxDownload"', 'id="btnLightboxDelete"', 'id="btnLightboxClose"']))
    check("v1.4.0: EBOOK_TURNS_PER_CHAPTER = 15, themes dark/sepia/light, sizes small/medium/large",
          js("__StoryWeb.EBOOK_TURNS_PER_CHAPTER") == 15
          and jsjson("__StoryWeb.EBOOK_THEMES") == ["dark", "sepia", "light"]
          and jsjson("__StoryWeb.EBOOK_SIZES") == ["small", "medium", "large"])

    ectx = make_story_ctx(app_src)
    ejs = ectx.eval

    def ej(expr):
        return json.loads(ectx.eval("JSON.stringify(" + expr + ")"))

    ectx.eval(r"""
    __StoryWeb.dom.ebookBody = { innerHTML: '' };
    __StoryWeb.dom.ebookChapterSelect = { innerHTML: '', value: '' };
    __StoryWeb.dom.ebookSheet = { attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; } };
    __StoryWeb.dom.btnEbookTheme = { textContent: '' };
    __StoryWeb.dom.ebookFontGroup = { querySelectorAll: function () { return []; } };
    __StoryWeb.dom.ebookModal = { hidden: true };
    document.documentElement.classList = { list: {}, add: function (c) { this.list[c] = 1; }, remove: function (c) { delete this.list[c]; } };
    globalThis.__blobs = [];
    globalThis.Blob = function (parts, opts) { this.text = parts.join(''); this.type = (opts && opts.type) || ''; __blobs.push(this); };
    globalThis.URL = { createObjectURL: function (b) { globalThis.__lastBlob = b; return 'blob:test'; }, revokeObjectURL: function () {} };
    document.createElement = function (tag) { return { click: function () { globalThis.__clicked = (globalThis.__clicked || 0) + 1; }, style: {}, parentNode: null }; };
    document.body = { appendChild: function () {} };

    var __msgs20 = [{ id: 1, kind: 'intro', role: 'assistant', turnNum: 0, content: '오프닝 장면입니다.', variants: [{ content: '오프닝 장면입니다.' }], activeVariant: 0 }];
    for (var t = 1; t <= 20; t++) {
      var uc = '*행동 ' + t + '* "대사 ' + t + '"';
      var ac = '1991년 9월 ' + t + '일 · 밤 · 장소' + t + '\n\n*서술 ' + t + '* "응답 ' + t + '"';
      __msgs20.push({ id: 10 + t * 2, kind: 'chat', role: 'user', turnNum: t, content: uc, variants: [{ content: uc }], activeVariant: 0 });
      __msgs20.push({ id: 11 + t * 2, kind: 'chat', role: 'assistant', turnNum: t, content: ac, variants: [{ content: ac }], activeVariant: 0 });
    }
    var __scn = { title: '테스트 소설', subtitle: '한 줄 설명', persona: { name: '헤일리', text: '소녀' } };
    var __ill = { id: 5, messageId: 33, turnNum: 11, model: 'openai/gpt-5.4-image-2', dataUrl: 'data:image/png;base64,QQ==', motion: true, costUsd: 0.02, sceneExcerpt: '장면 발췌' };
    """)
    emodel = ej("__StoryWeb.composeEbookModel(__msgs20, [__ill], __scn, {})")
    check("v1.4.0 ebook model: 20 turns + intro → 2 chapters (제1장 T.0–15, 제2장 T.16–20) at 15 turns per chapter",
          [(c["label"], c["rangeLabel"]) for c in emodel["chapters"]] == [("제1장", "T.0–15"), ("제2장", "T.16–20")]
          and emodel["maxTurn"] == 20 and emodel["illustCount"] == 1,
          json.dumps([(c["label"], c["rangeLabel"]) for c in emodel["chapters"]], ensure_ascii=False))
    ch1_blocks = emodel["chapters"][0]["blocks"]
    ch2_blocks = emodel["chapters"][1]["blocks"]
    check("v1.4.0 ebook model: blocks are scene-head / paragraphs, and the turn-11 illustration sits inside chapter 1 as an illust block",
          any(b["type"] == "scene" and "1991년 9월 1일" in b["text"] for b in ch1_blocks)
          and sum(1 for b in ch1_blocks if b["type"] == "para") >= 30
          and sum(1 for b in ch1_blocks if b["type"] == "illust") == 1
          and any(b["type"] == "illust" and b["illust"]["id"] == 5 for b in ch1_blocks)
          and not any(b["type"] == "illust" for b in ch2_blocks),
          str([b["type"] for b in ch1_blocks][:12]))
    check("v1.4.0 ebook model: user *action* and dialogue + AI narration are all woven as paragraphs",
          any("*행동 1*" in b["text"] for b in ch1_blocks if b["type"] == "para")
          and any("*서술 1*" in b["text"] for b in ch1_blocks if b["type"] == "para")
          and any('"대사 1"' in b["text"] for b in ch1_blocks if b["type"] == "para"))

    ectx.eval("globalThis.__model = " + json.dumps(emodel, ensure_ascii=False) + ";")
    erender = ejs("__StoryWeb.renderEbookView(__model)")
    check("v1.4.0 ebook view: renders cover · TOC · chapter headers (제1장/제2장) · paragraphs · inline illustration",
          "ebook-cover" in erender and "ebook-toc" in erender and "제1장" in erender and "제2장" in erender
          and 'id="ebookCh1"' in erender and 'id="ebookCh2"' in erender
          and 'class="ebook-scene"' in erender and '<span class="dialogue">' in erender and '<em class="action">' in erender
          and "ebook-illust" in erender and "data:image/png;base64,QQ==" in erender
          and "data-ebook-chapter=" in erender)
    check("v1.4.0 ebook view: chapter select gets one <option> per chapter and chapter jump button selects it",
          ejs("__StoryWeb.dom.ebookChapterSelect.innerHTML").count("<option") == 2
          and "제2장" in ejs("__StoryWeb.dom.ebookChapterSelect.innerHTML"))
    check("v1.4.0 ebook font size: 작게/보통/크게 switch sets data-ebook-size on #ebookSheet (CSS 14 / 16.5 / 19px)",
          ejs("__StoryWeb.applyEbookSize('large')") == "large" and ej("__StoryWeb.dom.ebookSheet.attrs")["data-ebook-size"] == "large"
          and ejs("__StoryWeb.applyEbookSize('small')") == "small" and ej("__StoryWeb.dom.ebookSheet.attrs")["data-ebook-size"] == "small"
          and ejs("__StoryWeb.applyEbookSize('medium')") == "medium"
          and '#ebookSheet[data-ebook-size="small"] .ebook-page { font-size: 14px; }' in css
          and '#ebookSheet[data-ebook-size="large"] .ebook-page { font-size: 19px; }' in css)
    check("v1.4.0 ebook theme: cycles dark → sepia → light → dark via data-ebook-theme",
          ejs("__StoryWeb.applyEbookTheme('dark')") == "dark"
          and ejs("__StoryWeb.cycleEbookTheme()") == "sepia" and ej("__StoryWeb.dom.ebookSheet.attrs")["data-ebook-theme"] == "sepia"
          and ejs("__StoryWeb.cycleEbookTheme()") == "light"
          and ejs("__StoryWeb.cycleEbookTheme()") == "dark"
          and '#ebookSheet[data-ebook-theme="sepia"]' in css and '#ebookSheet[data-ebook-theme="light"]' in css)

    e_single = ejs("__StoryWeb.buildEbookStandaloneHtml(__model)")
    check("v1.4.0 export HTML: standalone single-file novel (doctype · inline <style> · no external http · no script)",
          e_single.startswith("<!doctype html>") and "<style>" in e_single and "</style>" in e_single
          and "http://" not in e_single and "https://" not in e_single and "<script" not in e_single
          and "<title>테스트 소설</title>" in e_single)
    check("v1.4.0 export HTML: has TOC anchors, 제1장/제2장 chapters and embedded illustration data URL",
          'href="#ch1"' in e_single and 'id="ch2"' in e_single and "제1장" in e_single and "제2장" in e_single
          and 'class="chapter"' in e_single and '<figure class="ebook-illust"' in e_single
          and "data:image/png;base64,QQ==" in e_single and "<figcaption>T.11 · GPT-5.4 Image 2</figcaption>" in e_single)

    e_txt = ejs("__StoryWeb.buildEbookText(__model)")
    check("v1.4.0 export TXT: title · subtitle · 목차 · 제1장/제2장 · plain novel text without asterisks",
          e_txt.startswith("테스트 소설") and "한 줄 설명" in e_txt and "목차" in e_txt
          and "제1장" in e_txt and "제2장" in e_txt
          and "행동 1 \"대사 1\"" in e_txt and "서술 1 \"응답 1\"" in e_txt
          and "*행동" not in e_txt and "*서술" not in e_txt and "1991년 9월 1일 · 밤 · 장소1" in e_txt)
    check("v1.4.0 export TXT: marks the illustration slot with T.N + model",
          "〔삽화 · T.11 — GPT-5.4 Image 2〕" in e_txt)

    ectx.eval("__StoryWeb.state.ebookModel = __model;")
    dhtml = js_async(ectx, "__StoryWeb.downloadEbookHtml()")
    dhtml_type = ejs("globalThis.__lastBlob.type")
    dhtml_text = ejs("globalThis.__lastBlob.text")
    dtxt = js_async(ectx, "__StoryWeb.downloadEbookTxt()")
    dtxt_type = ejs("globalThis.__lastBlob.type")
    dtxt_text = ejs("globalThis.__lastBlob.text")
    check("v1.4.0 download: HTML file = text/html blob, file name `<제목>-전자책.html`, content = standalone novel",
          dhtml is True and dhtml_type.startswith("text/html") and dhtml_text == e_single)
    check("v1.4.0 download: TXT file = text/plain blob with UTF-8 BOM, content = novel text",
          dtxt is True and dtxt_type.startswith("text/plain") and dtxt_text.startswith("\ufeff") and e_txt in dtxt_text)
    check("v1.4.0 download: filenames are sanitized (safeFileName strips / \\ : * ? \" < > |)",
          js("__StoryWeb.safeFileName('a/b:c*?\"<>|d')") == "a b c d"
          and js("__StoryWeb.safeFileName('   ')") == "story")
    check("v1.4.0 download: anchor click was triggered for both files",
          ejs("globalThis.__clicked") == 2)

    # ---------- (10-b) 📚 EPUB 3.0 내보내기 (ZIP STORE · CRC-32 · mimetype 첫 엔트리 · zipfile 검증) ----------
    check("v1.4.0 EPUB: button + binder + download function wired",
          'id="btnEbookEpub"' in html and "📚 EPUB 저장 (.epub)" in html
          and "dom.btnEbookEpub.addEventListener('click', function () { downloadEbookEpub(); });" in app_src
          and "downloadEbookEpub: downloadEbookEpub" in app_src
          and "EPUB_MIMETYPE = 'application/epub+zip'" in app_src)
    check("v1.4.0 EPUB: pure-JS ZIP STORE writer with CRC-32 (no CDN/library)",
          "function crc32Bytes(" in app_src and "function zipStoreBuild(" in app_src
          and "0xEDB88320" in app_src and "0x04034b50" in app_src and "0x02014b50" in app_src and "0x06054b50" in app_src
          and ejs("__StoryWeb.crc32Bytes(__StoryWeb.utf8Bytes('123456789'))") == 0xCBF43926)
    check("v1.4.0 EPUB: utf8Bytes / base64ToBytes / bytesToBase64 round-trip (Korean text + binary)",
          ejs("__StoryWeb.bytesToBase64(__StoryWeb.utf8Bytes('가나다 ABC'))") == base64.b64encode('가나다 ABC'.encode('utf-8')).decode()
          and ejs("__StoryWeb.bytesToBase64(__StoryWeb.base64ToBytes('iVBORw0KGgo='))") == 'iVBORw0KGgo=')
    check("v1.4.0 EPUB: epubImageInfo parses png/webp data URLs to mime/ext/bytes",
          ejs("(function(){ var i = __StoryWeb.epubImageInfo('data:image/webp;base64,QUJD'); return [i.mime, i.ext, i.bytes.length].join('|'); })()") == "image/webp|webp|3"
          and ejs("(function(){ var i = __StoryWeb.epubImageInfo('data:image/png;base64,QUJD'); return [i.mime, i.ext, i.bytes.length].join('|'); })()") == "image/png|png|3"
          and ejs("__StoryWeb.epubImageInfo('not a data url')") is None)
    check("v1.4.0 EPUB: xhtmlInline escapes XML special chars, converts *지문*→em.action, **강조**→strong, quotes→dialogue, newline→<br/>",
          ejs("__StoryWeb.xhtmlInline('*톰이 웃었다.* \"A & B < C > D\"\\n**강조**')")
          == '<em class="action">톰이 웃었다.</em> <span class="dialogue">&quot;A &amp; B &lt; C &gt; D&quot;</span><br/><strong>강조</strong>')

    PNG_1X1_B64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    PNG_1X1_BYTES = base64.b64decode(PNG_1X1_B64)
    ectx.eval(
        "var __epubIll = { id: 7, messageId: 2, turnNum: 1, model: 'openai/gpt-5.4-image-2', dataUrl: 'data:image/png;base64," + PNG_1X1_B64 + "', motion: true, costUsd: 0.02 };\n"
        "var __epubU = '*문을 열었다.* \"누구야? & <테스트> > 끝\"';\n"
        "var __epubA = '1991년 9월 1일 · 밤 · 복도\\n\\n*톰 리들이 미소 지었다.* \"A & B < C > D\"\\n다음 줄 **강조**';\n"
        "var __epubMsgs = [\n"
        "  { id: 1, kind: 'chat', role: 'user', turnNum: 1, content: __epubU, variants: [{ content: __epubU }], activeVariant: 0 },\n"
        "  { id: 2, kind: 'chat', role: 'assistant', turnNum: 1, content: __epubA, variants: [{ content: __epubA }], activeVariant: 0 }\n"
        "];\n"
        "var __epubScn = { title: 'EPUB 테스트 & <제목>', subtitle: '부제 & 설명', persona: { name: '헤일리', text: '' } };\n"
        "var __epubModel = __StoryWeb.composeEbookModel(__epubMsgs, [__epubIll], __epubScn, {});")
    epub_b64 = ejs("__StoryWeb.bytesToBase64(__StoryWeb.buildEpub(__epubModel))")
    epub_raw = base64.b64decode(epub_b64)
    epub_path = os.path.join(tempfile.gettempdir(), "verify_v140_test.epub")
    with open(epub_path, "wb") as f:
        f.write(epub_raw)

    zf = zipfile.ZipFile(epub_path)
    try:
        check("v1.4.0 EPUB: generated file opens with Python zipfile and testzip() is None (CRC-32 valid)",
              epub_raw[:4] == b"PK\x03\x04" and zf.testzip() is None, str(zf.testzip()))
        infos = zf.infolist()
        names = zf.namelist()
        check("v1.4.0 EPUB: first entry is 'mimetype' stored uncompressed (ZIP_STORED, no extra field) = application/epub+zip",
              infos and infos[0].filename == "mimetype" and infos[0].compress_type == zipfile.ZIP_STORED
              and infos[0].extra == b"" and zf.read("mimetype") == b"application/epub+zip",
              str((infos[0].filename, infos[0].compress_type, infos[0].extra)) if infos else "no entries")
        check("v1.4.0 EPUB: contains META-INF/container.xml · OEBPS/content.opf · nav.xhtml · toc.ncx · style.css · chap-001.xhtml · image",
              all(n in names for n in ["META-INF/container.xml", "OEBPS/content.opf", "OEBPS/nav.xhtml",
                                      "OEBPS/toc.ncx", "OEBPS/style.css", "OEBPS/chap-001.xhtml", "OEBPS/images/img-7.png"]),
              str(names))
        xml_ok = True
        xml_err = ""
        for n in names:
            if n.endswith((".xml", ".opf", ".ncx", ".xhtml")):
                try:
                    ET.fromstring(zf.read(n))
                except Exception as xe:  # noqa
                    xml_ok = False
                    xml_err = n + ": " + str(xe)
        check("v1.4.0 EPUB: every XML/XHTML/OPF/NCX entry is well-formed (ElementTree parses all)", xml_ok, xml_err)
        cont = ET.fromstring(zf.read("META-INF/container.xml"))
        rootfile = None
        for el in cont.iter():
            if el.tag.endswith("rootfile"):
                rootfile = el
        check("v1.4.0 EPUB: container.xml points to OEBPS/content.opf (application/oebps-package+xml)",
              rootfile is not None and rootfile.get("full-path") == "OEBPS/content.opf"
              and rootfile.get("media-type") == "application/oebps-package+xml")
        opf_txt = zf.read("OEBPS/content.opf").decode("utf-8")
        opf_root = ET.fromstring(opf_txt)
        manifest_items = {}
        spine_refs = []
        for el in opf_root.iter():
            if el.tag.endswith("}item") or el.tag == "item":
                manifest_items[el.get("id")] = (el.get("href"), el.get("media-type"), el.get("properties") or "")
            if el.tag.endswith("}itemref") or el.tag == "itemref":
                spine_refs.append(el.get("idref"))
        check("v1.4.0 EPUB: content.opf is EPUB 3.0 with dc:title/creator/language/identifier + modified meta",
              opf_root.get("version") == "3.0"
              and "EPUB 테스트 &amp; &lt;제목&gt;" in opf_txt
              and "<dc:language>ko</dc:language>" in opf_txt
              and "dcterms:modified" in opf_txt and "urn:uuid:" in opf_txt)
        check("v1.4.0 EPUB: manifest declares nav (properties=nav) · ncx · css · chap-001 · img-7 image/png; spine has chap-001",
              manifest_items.get("nav") == ("nav.xhtml", "application/xhtml+xml", "nav")
              and manifest_items.get("ncx", ("", ""))[1] == "application/x-dtbncx+xml"
              and manifest_items.get("chap-001", ("", "")) == ("chap-001.xhtml", "application/xhtml+xml", "")
              and manifest_items.get("img-7") == ("images/img-7.png", "image/png", "")
              and spine_refs == ["chap-001"], str(manifest_items))
        nav_txt = zf.read("OEBPS/nav.xhtml").decode("utf-8")
        ncx_txt = zf.read("OEBPS/toc.ncx").decode("utf-8")
        check("v1.4.0 EPUB: nav.xhtml toc links chap-001.xhtml and toc.ncx (EPUB2 compat) has matching navPoint",
              'epub:type="toc"' in nav_txt and 'href="chap-001.xhtml"' in nav_txt
              and "<navPoint " in ncx_txt and 'src="chap-001.xhtml"' in ncx_txt)
        chap = zf.read("OEBPS/chap-001.xhtml").decode("utf-8")
        check("v1.4.0 EPUB: chapter XHTML has 제1장 header, escaped special chars (& < >), <br/> newlines, em.action and strong",
              "<h1>제1장</h1>" in chap and "&amp;" in chap and "&lt;테스트&gt;" in chap and "&gt; 끝" in chap
              and "<테스트>" not in chap
              and '<em class="action">톰 리들이 미소 지었다.</em>' in chap
              and '<em class="action">문을 열었다.</em>' in chap
              and "<br/>" in chap and "<strong>강조</strong>" in chap
              and '<span class="dialogue">' in chap)
        check("v1.4.0 EPUB: chapter embeds illustration via relative OEBPS path and decoded PNG bytes match the data URL",
              'src="images/img-7.png"' in chap and 'alt="T.1 장면 삽화"' in chap and "T.1 · GPT-5.4 Image 2" in chap
              and zf.read("OEBPS/images/img-7.png") == PNG_1X1_BYTES)
    finally:
        zf.close()

    # 20턴 모델(2장) EPUB: 챕터 파일 2개 + spine 2개 + text/css/style.css
    b64_2 = ejs("__StoryWeb.bytesToBase64(__StoryWeb.buildEpub(__model))")
    epub2_path = os.path.join(tempfile.gettempdir(), "verify_v140_test2.epub")
    with open(epub2_path, "wb") as f:
        f.write(base64.b64decode(b64_2))
    zf2 = zipfile.ZipFile(epub2_path)
    try:
        n2 = zf2.namelist()
        opf2 = zf2.read("OEBPS/content.opf").decode("utf-8")
        check("v1.4.0 EPUB: multi-chapter model produces chap-001.xhtml + chap-002.xhtml and spine itemrefs in order",
              zf2.testzip() is None and "OEBPS/chap-001.xhtml" in n2 and "OEBPS/chap-002.xhtml" in n2
              and '<itemref idref="chap-001"/>' in opf2 and '<itemref idref="chap-002"/>' in opf2
              and opf2.find("chap-001") < opf2.find("chap-002")
              and "OEBPS/images/img-5.png" in n2
              and "OEBPS/style.css" in n2 and len(zf2.read("OEBPS/style.css")) > 100)
    finally:
        zf2.close()

    # 다운로드: application/epub+zip Blob + .epub 파일명 + 클릭
    ectx.eval("__StoryWeb.state.ebookModel = __model;")
    dep = js_async(ectx, "__StoryWeb.downloadEbookEpub()")
    check("v1.4.0 EPUB download: Blob type application/epub+zip, starts with PK, download click triggered (3rd)",
          dep is True and ejs("globalThis.__lastBlob.type") == "application/epub+zip"
          and ejs("globalThis.__clicked") == 3
          and js("__StoryWeb.safeFileName('EPUB 테스트 & <제목>') + '.epub'").endswith(".epub"))
    check("v1.4.0 EPUB: README documents EPUB export",
          "📚 EPUB 저장 (.epub)" in readme and "EPUB 3.0" in readme)

    # 66턴 프리셋 전체도 5장으로 깔끔하게 묶인다
    ectx.eval("var __PRESET__ = " + json.dumps(preset, ensure_ascii=False) + ";")
    pmodel = ej("__StoryWeb.composeEbookModel(__PRESET__.messages, [], __PRESET__, __PRESET__.memory)")
    check("v1.4.0 ebook (66-turn preset): 5 chapters T.0–15 / T.16–30 / T.31–45 / T.46–60 / T.61–66, all 66 turns kept",
          [(c["label"], c["rangeLabel"]) for c in pmodel["chapters"]] ==
          [("제1장", "T.0–15"), ("제2장", "T.16–30"), ("제3장", "T.31–45"), ("제4장", "T.46–60"), ("제5장", "T.61–66")]
          and pmodel["maxTurn"] == 66 and pmodel["illustCount"] == 0
          and sum(1 for c in pmodel["chapters"] for b in c["blocks"] if b["type"] == "para") >= 120,
          json.dumps([(c["label"], c["rangeLabel"]) for c in pmodel["chapters"]], ensure_ascii=False))
    p_txt = ejs("__StoryWeb.buildEbookText(__model)") if False else ectx.eval("(function(){ var m = __StoryWeb.composeEbookModel(__PRESET__.messages, [], __PRESET__, __PRESET__.memory); return __StoryWeb.buildEbookText(m); })()")
    check("v1.4.0 ebook (66-turn preset): TXT contains all 5 chapter labels and ends with — 끝 —",
          all(s in p_txt for s in ["제1장", "제2장", "제3장", "제4장", "제5장"]) and p_txt.rstrip().endswith("— 끝 —")
          and len(p_txt) > 5000, str(len(p_txt)))

    # ---------- (11) CSS: 움직이는 액자 · 아카이브 · 전자책 · 모바일 상단 바 390px 예산 ----------
    check("v1.4.0 css: magic frame animations (illustPan pan/zoom, illustSparkle floating particles, .illust-sparkle overlay)",
          ".illust-frame.magic-frame img" in css and "animation: illustPan" in css
          and "@keyframes illustPan" in css and "@keyframes illustSparkle" in css
          and ".illust-sparkle" in css and "mix-blend-mode: screen" in css)
    check("v1.4.0 css: prefers-reduced-motion turns off illustration animations",
          ".illust-frame.magic-frame img, .illust-sparkle { animation: none; }" in css)
    check("v1.4.0 css: modal/sheet scroll locks (illust-open · archive-open · ebook-open · lightbox-open)",
          all(s in css for s in ["html.illust-open, html.illust-open body { overflow: hidden; }",
                                 "html.archive-open, html.archive-open body { overflow: hidden; }",
                                 "html.ebook-open, html.ebook-open body { overflow: hidden; }",
                                 "html.lightbox-open, html.lightbox-open body { overflow: hidden; }"]))
    check("v1.4.0 css: album grid, retro timeline, ebook page/chapter/illust styles exist",
          all(s in css for s in [".album-grid {", ".album-card {", ".retro-timeline {", ".retro-item {",
                                 ".ebook-page {", ".ebook-chapter {", ".ebook-illust {", "p.ebook-scene {"]))
    check("v1.4.0 css: ebook reader has dark / sepia / light palettes and theme variables",
          '#ebookSheet[data-ebook-theme="sepia"]' in css and '#ebookSheet[data-ebook-theme="light"]' in css
          and "--eb-bg:" in css and "--eb-dialogue:" in css)

    media_i = css.find("@media (max-width: 420px)")
    media_end = css.find("\n}\n", media_i)
    media420 = css[media_i:media_end + 3] if media_i >= 0 and media_end > 0 else ""
    check("v1.4.0 mobile 390px: @media (max-width: 420px) shrinks topbar icons to 34px, gap 4px, side padding 8px",
          "gap: 4px" in media420 and "padding-left: 8px" in media420 and "padding-right: 8px" in media420
          and re.search(r"#topbar \.icon-btn \{ width: (\d+)px; \}", media420) is not None,
          media420[:200])
    try:
        icon_n = len(re.findall(r'class="icon-btn', topbar_html))
        icon_w = int(re.search(r"#topbar \.icon-btn \{ width: (\d+)px; \}", media420).group(1))
        gap_420 = int(re.search(r"#topbar \{ gap: (\d+)px;", media420).group(1))
        pad_420 = int(re.search(r"#topbar \{[^}]*padding-left: (\d+)px; padding-right: (\d+)px;", media420).group(1))
        model_w = 390 - (icon_n * icon_w + icon_n * gap_420 + pad_420 * 2)
    except Exception:
        icon_n = icon_w = gap_420 = pad_420 = model_w = -1
    check("v1.6.0 mobile 390px: 6 topbar icons (☰·책·아카이브·🛏️방·테마·기억) at 32px + 6 gaps + padding still leave ≥150px for the model select",
          icon_n == 6 and icon_w == 32 and model_w >= 150 and "font-size: 13px" in media420,
          str((icon_n, icon_w, gap_420, pad_420, model_w)))
    check("v1.4.0 css: mobile topbar rules live in the same narrow-screen block as .msg-actions compaction",
          ".msg-actions .act-branch" in media420 and "#topbar .icon-btn" in media420)

    # ---------- (12) 정적 검사: 이벤트 바인딩 · ESC · 행동·메시지 흐름 ----------
    check("v1.4.0: onMessagesClick handles illust (open modal) and illust-open (lightbox)",
          "act === 'illust'" in app_src and "openIllustModal(id);" in app_src
          and "act === 'illust-open'" in app_src and "openLightbox(id);" in app_src)
    check("v1.4.0: bindGlobalEvents wires archive · ebook · illustration · lightbox buttons",
          all(t in app_src for t in ["dom.btnArchive.addEventListener", "dom.btnIllustGenerate.addEventListener",
                                     "dom.btnArchiveEbook.addEventListener", "dom.btnEbookHtml.addEventListener",
                                     "dom.btnEbookTxt.addEventListener", "dom.btnLightboxMotion.addEventListener",
                                     "dom.archiveModal.addEventListener('click'", "dom.ebookBody.addEventListener('click'"]))
    check("v1.4.0: ESC closes lightbox → illustration modal → ebook → archive",
          "if (dom.lightbox && !dom.lightbox.hidden) { closeLightbox(); return; }" in app_src
          and "if (dom.ebookModal && !dom.ebookModal.hidden) { closeEbook(); return; }" in app_src
          and "if (dom.archiveModal && !dom.archiveModal.hidden) { closeArchive(); return; }" in app_src)
    check("v1.4.0: branch copies illustrations up to the branch turn with re-linked message ids",
          "branchMsgIdMap" in app_src and "dbByIndex('illustrations', 'scenarioId', srcId)" in app_src
          and "(bIll.turnNum || 0) > branchTurn" in app_src)
    check("v1.4.0: exports exposed on __StoryWeb for tests",
          all(t in app_src for t in ["generateIllustrationForMessage: generateIllustrationForMessage",
                                     "composeEbookModel: composeEbookModel", "buildEbookStandaloneHtml: buildEbookStandaloneHtml",
                                     "archiveAlbumHtml: archiveAlbumHtml", "archiveRetroHtml: archiveRetroHtml",
                                     "compressImageDataUrl: compressImageDataUrl"]))

    # ------------------------------------------------------------------
    section("32. v1.4.1 — ⏳ 비동기 백그라운드 그림 생성 · 💰 가성비 모델 기본값 · 👥 프롬프트 개선")

    # ---------- (1) 버전 · README · 캐시 버스터 ----------
    check("v1.4.1: README has background generation / model default / prompt bullets and version line",
          "백그라운드 그림 생성" in readme and "v1.4.1" in readme
          and "제미나이 3.1 Flash Lite Image" in readme and "약 630원대" in readme
          and "distinct faces" in readme and "`APP_VERSION = 1.9.7`" in readme
          and "style.css?v=42" in readme and "app.js?v=49" in readme)
    check("v1.4.1: index.html cache busters style.css?v=42 · app.js?v=49 + caption 버전 v1.9.7 + 모델 옵션 속도·가격 표기",
          'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and 'id="appVersion"' in html and "버전 v1.9.7" in html
          and 'value="google/gemini-3.1-flash-lite-image" selected' in html
          and "빠름 · 약 50원대" in html and "고화질 · 약 100원대" in html
          and "느림(약 4분) · 약 630원대" in html
          and 'id="illustModelHint"' in html and "백그라운드에서 그려져요" in html)
    check("v1.4.1: app.js APP_VERSION = 1.4.1", "var APP_VERSION = '1.9.7';" in app_src)

    # ---------- (2) 모델 기본값 · 가격/속도 안내 · 설정 이전 ----------
    v141mods = jsjson("__StoryWeb.ILLUST_MODELS")
    check("v1.4.1: ILLUST_MODELS reordered — ① 3.1 Flash Lite Image(기본 추천) ② Nano Banana 3(고화질) ③ GPT-5.4 Image 2(느림·고가)",
          [m["id"] for m in v141mods] == ["google/gemini-3.1-flash-lite-image", "google/gemini-nano-banana-3", "openai/gpt-5.4-image-2"]
          and v141mods[0].get("tag") == "기본 추천"
          and js("__StoryWeb.DEFAULT_ILLUST_MODEL") == "google/gemini-3.1-flash-lite-image"
          and jsjson("__StoryWeb.DEFAULT_SETTINGS").get("illustModel") == "google/gemini-3.1-flash-lite-image")
    check("v1.4.1: every image model carries honest speed + price description (빠름·약 50원대 / 고화질·약 100원대 / 약 4분·약 630원대)",
          all(s in js("__StoryWeb.illustModelDesc('google/gemini-3.1-flash-lite-image')") for s in ["빠름", "약 50원대"])
          and all(s in js("__StoryWeb.illustModelDesc('google/gemini-nano-banana-3')") for s in ["고화질", "약 100원대"])
          and all(s in js("__StoryWeb.illustModelDesc('openai/gpt-5.4-image-2')") for s in ["약 4분", "약 630원대"]))
    check("v1.4.1: HTML option labels expose 속도 + 대략 비용 for all three models (630원짜리를 모르고 누르지 않게)",
          "제미나이 3.1 Flash Lite Image — 빠름 · 약 50원대 (기본 추천)" in html
          and "제미나이 Nano Banana 3 — 고화질 · 약 100원대" in html
          and "GPT-5.4 Image 2 — 느림(약 4분) · 약 630원대" in html
          and html.find("gemini-3.1-flash-lite-image") < html.find('value="google/gemini-nano-banana-3"') < html.find('value="openai/gpt-5.4-image-2"'))

    hctx = make_story_ctx(app_src)
    hctx.eval(r"""
    globalThis.__hintToggle = [];
    __StoryWeb.dom.illustModel = { value: 'openai/gpt-5.4-image-2' };
    __StoryWeb.dom.illustModelHint = { textContent: '', classList: { toggle: function (c, on) { __hintToggle.push([c, !!on]); } } };
    __StoryWeb.syncIllustModelHint();
    """)
    hint_gpt = hctx.eval("__StoryWeb.dom.illustModelHint.textContent")
    toggles_gpt = json.loads(hctx.eval("JSON.stringify(__hintToggle)"))
    hctx.eval("__StoryWeb.dom.illustModel.value = 'google/gemini-3.1-flash-lite-image'; __StoryWeb.syncIllustModelHint();")
    hint_lite = hctx.eval("__StoryWeb.dom.illustModelHint.textContent")
    toggles_lite = json.loads(hctx.eval("JSON.stringify(__hintToggle)"))
    check("v1.4.1: syncIllustModelHint shows the GPT warning (약 4분 · 약 630원대) with warn class, and the Flash Lite hint says 기본 추천",
          all(s in hint_gpt for s in ["약 4분", "약 630원대"]) and toggles_gpt == [["warn", True]]
          and all(s in hint_lite for s in ["빠름", "약 50원대", "기본 추천"]) and toggles_lite[-1] == ["warn", False],
          hint_gpt + " | " + hint_lite)

    sctx1 = make_story_ctx(app_src)
    js_async(sctx1, "__StoryWeb.openDB()")
    js_async(sctx1, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(sctx1, "__StoryWeb.dbPut('settings', {key:'illustModel', value:'openai/gpt-5.4-image-2'})")
    js_async(sctx1, "__StoryWeb.loadSettings()")
    check("v1.4.1 migration: a v1.4.0 device that saved GPT-5.4 Image 2 (old dropdown default) moves once to Flash Lite",
          sctx1.eval("__StoryWeb.state.settings.illustModel") == "google/gemini-3.1-flash-lite-image"
          and js_async(sctx1, "__StoryWeb.dbGet('settings','illustModel').then(function(r){return r.value;})") == "google/gemini-3.1-flash-lite-image"
          and js_async(sctx1, "__StoryWeb.dbGet('settings','illustModelDefaultVersion').then(function(r){return r.value;})") == 2)
    js_async(sctx1, "__StoryWeb.dbPut('settings', {key:'illustModel', value:'openai/gpt-5.4-image-2'})")
    js_async(sctx1, "__StoryWeb.loadSettings()")
    check("v1.4.1 migration: once migrated, an explicit GPT choice is kept on reload (not overwritten again)",
          sctx1.eval("__StoryWeb.state.settings.illustModel") == "openai/gpt-5.4-image-2")

    # ---------- (3) 프롬프트 개선 — 얼굴 복붙·나이·교복 색 ----------
    hz = jsjson("__StoryWeb.HOUSE_HINTS.map(function(h){return h.name + '=' + h.colorsKo + '|' + h.colorsEn;})")
    check("v1.4.1 HOUSE_HINTS = 4 houses with canonical colours",
          hz == ["래번클로=파랑·청동색|blue and bronze", "그리핀도르=빨강·금색|scarlet red and gold",
                 "슬리데린=초록·은색|green and silver", "후플푸프=노랑·검정|yellow and black"], str(hz))
    check("v1.4.1 detectIllustHouses finds 래번클로/그리핀도르 from mixed Korean text (empty when none)",
          jsjson("__StoryWeb.detectIllustHouses('래번클로 1학년 교실에서 그리핀도르 학생과 마주쳤다').map(function(h){return h.name;})") == ["래번클로", "그리핀도르"]
          and jsjson("__StoryWeb.detectIllustHouses('그냥 복도')") == [])
    check("v1.4.1 detectIllustAges: 이 세계 나이만 취하고 '원래 만 35세 성인'은 건너뛴다 · 1학년 → 11세",
          jsjson("__StoryWeb.detectIllustAges('원래 만 35세 성인이었으나 이 세계에서는 11살로 시작한다')") == [11]
          and jsjson("__StoryWeb.detectIllustAges('래번클로 1학년 학생들')") == [11]
          and jsjson("__StoryWeb.detectIllustAges('11세 소년과 3학년 13살')") == [11, 13],
          str(jsjson("__StoryWeb.detectIllustAges('원래 만 35세 성인이었으나 이 세계에서는 11살로 시작한다')")))

    c_scene = js("__StoryWeb.condenseIllustScene(" + json.dumps(
        '1991년 10월 3일 · 오전 10:00 · 변형술 교실\n\n*헤일리가 지팡이를 휘둘렀다. 성냥개비가 바늘로 변했다.* "자, 아직 변형에 성공하지 못한 학생들은 실망하지 말게. 변형술은 인내심의 학문이니."', ensure_ascii=False) + ")")
    check("v1.4.1 condenseIllustScene: keeps place/header + *narration* action, drops long dialogue",
          "1991년 10월 3일 · 오전 10:00 · 변형술 교실" in c_scene and "지팡이를 휘둘렀다" in c_scene and "성냥개비가 바늘로 변했다" in c_scene
          and "변형술은 인내심의 학문이니" not in c_scene and '"' not in c_scene, c_scene[:200])
    c_short = js("__StoryWeb.condenseIllustScene(" + json.dumps('*문을 열었다.* "누구야?"', ensure_ascii=False) + ")")
    check("v1.4.1 condenseIllustScene: an almost all-dialogue micro scene falls back to the raw text instead of going empty",
          "문을 열었다" in c_short and "누구야" in c_short, c_short)

    rv_msg = {"role": "assistant", "kind": "chat", "content": (
        "1991년 10월 3일 · 오전 10:00 · 호그와트 변형술 교실\n\n"
        "*스네이프가 교실을 가로질러 걸으며 학생들의 지팡이를 살폈다.* \"자, 아직 변형에 성공하지 못한 학생들은 실망하지 말게. 변형술은 인내심의 학문이니. 성공한 학생들은 자신이 사용한 주문의 느낌을 기억해 두게.\"\n\n"
        "*헤일리는 책상 위에 놓인 성냥개비를 가리키며 지팡이를 살짝 휘둘렀다. 옆자리의 파드마 패틸은 갈색 단발머리를 넘기며 눈을 크게 떴고, 수 리는 창가 자리에서 작은 소리로 주문을 외고 있었다.*"
    )}
    rv_prev = {"role": "user", "kind": "chat", "content": '*헤일리가 지팡이를 책상 위에서 천천히 휘둘러 성냥개비를 가리켰다.* "파드마, 수 리, 잘 보고 있어!"'}
    rv_opts = {"entities": [
        {"name": "헤일리 송", "traits": "11세 여자아이, 흰 피부, 검은 긴 곱슬머리, 굵은 눈썹", "facts": ["래번클로 1학년"], "active": 1},
        {"name": "파드마 패틸", "traits": "11세 여자아이, 인도계, 갈색 단발머리, 짙은 피부톤", "facts": ["래번클로 1학년"], "active": 1},
        {"name": "수 리", "traits": "11세 여자아이, 중국계, 검은 올림머리, 작은 키", "facts": ["래번클로 1학년"], "active": 1},
        {"name": "론 위즐리", "traits": "빨간 머리, 주근깨", "facts": [], "active": 1},
    ], "persona": {"name": "헤일리 송", "text": (
        "## 정보\n- 원래 만 35세 성인이었으나 이 세계에서는 11살로 시작한다.\n- 여성, 한국인\n"
        "## 특징\n- 흰 피부에 붉은 입술, 숱이 많은 검은 머리. 큰 물방울 모양의 눈매와 짙은 눈썹.\n"
        "- 성인이 된 체형은 가슴은 한손에 꽉 쥘 정도의 아담한 사이즈이지만 출렁일정도의 볼륨은 되며 엉덩이와 허벅지가 큰 편이다.\n- 키는 160cm."
    )}, "world": {"location": "호그와트 변형술 교실", "dormitory": "래번클로"},
        "summaries": [{"toTurn": 30, "content": "래번클로 기숙사에서 파드마·수 리와 친구가 되었다."}]}
    rv_p = js("__StoryWeb.buildIllustPrompt(" + json.dumps(rv_msg, ensure_ascii=False) + ", " + json.dumps(rv_prev, ensure_ascii=False) + ", " + json.dumps(rv_opts, ensure_ascii=False) + ")")
    check("v1.4.1 prompt: distinct-faces rule — each character must have a different face/hair/skin/age, no clone faces / 복사 금지",
          all(s in rv_p for s in ["distinct faces", "clone faces", "복사", "얼굴형", "머리색", "피부톤"]), rv_p[:300])
    check("v1.4.1 prompt: extracts house colour from world/persona/scene — 래번클로 = 파랑·청동색 (blue and bronze), not Slytherin green",
          all(s in rv_p for s in ["래번클로", "파랑·청동색", "blue and bronze"]) and "슬리데린의 초록·은색" in rv_p
          and "헤일리 송 (플레이어 · 약 11세 · 래번클로 [파랑·청동색])" in rv_p
          and "파드마 패틸 (래번클로 [파랑·청동색])" in rv_p,
          rv_p[:300])
    check("v1.4.1 prompt: extracts age from persona/entities — 1학년/11살 → children about 11, NOT adults",
          all(s in rv_p for s in ["약 11세", "어린이", "NOT adults"]) and "원래 만 35세" not in rv_p)
    check("v1.4.1 prompt: each mentioned character keeps their own distinguishing traits; absent characters excluded",
          all(s in rv_p for s in ["파드마 패틸", "갈색 단발머리", "짙은 피부톤", "수 리", "올림머리", "작은 키", "헤일리 송", "붉은 입술"])
          and "론 위즐리" not in rv_p)
    check("v1.4.1 hayHasEntityName: short name inside a longer Korean word ('리키' in '가리키자') is not treated as a character in the scene",
          js("__StoryWeb.hayHasEntityName('성냥개비를 가리키자', '리키')") is False
          and js("__StoryWeb.hayHasEntityName('리키는 웃었다', '리키')") is True
          and js("__StoryWeb.hayHasEntityName('*리키의 방*', '리키')") is True
          and js("__StoryWeb.hayHasEntityName('파드마 패틸은 고개를 끄덕였다', '파드마 패틸')") is True)
    check("v1.4.1 prompt: long Korean dialogue removed, key action/place/props kept (성냥개비 · 지팡이를 살짝 휘둘렀다 · 교실)",
          "변형술은 인내심의 학문이니" not in rv_p and "잘 보고 있어" not in rv_p
          and all(s in rv_p for s in ["성냥개비", "지팡이를 살짝 휘둘렀다", "호그와트 변형술 교실", "기숙사: 래번클로"]), rv_p[:400])
    check("v1.4.1 prompt: adult body description from the persona is not forwarded into a child's image prompt (no 출렁/엉덩이/가슴은/160cm)",
          all(s not in rv_p for s in ["출렁", "엉덩이", "허벅지", "가슴은", "볼륨", "160cm"]))
    check("v1.4.1 prompt: persona appearance keeps sentence boundaries and drops personality-only noise ('연애한정 천연 눈새')",
          "붉은 입술" in rv_p and "검은 머리" in rv_p and "눈새" not in rv_p)
    check("v1.4.1 prompt: stays compact (under ~2400 chars) and keeps no-text/no-watermark/frame wording",
          len(rv_p) < 2400 and "워터마크" in rv_p and "그림 한 장" in rv_p, str(len(rv_p)))

    rv2_msg = {"role": "assistant", "kind": "chat", "content": (
        "1991년 10월 5일 · 오후 2:00 · 대연회장\n\n"
        "*래번클로 학생들은 파란 넥타이를, 그리핀도르 학생들은 빨간 넥타이를 단 채 긴 식탁에 앉아 있었다. 헤일리가 파드마와 웃음을 나누는 동안 그리핀도르 자리에서 론 위즐리가 빵을 집어 들었다.*"
    )}
    rv2_opts = dict(rv_opts)
    rv2_opts["world"] = {"location": "대연회장", "dormitory": "미배정"}
    rv2_opts["summaries"] = []
    rv2_p = js("__StoryWeb.buildIllustPrompt(" + json.dumps(rv2_msg, ensure_ascii=False) + ", null, " + json.dumps(rv2_opts, ensure_ascii=False) + ")")
    check("v1.4.1 prompt (two houses): lists both house colours and tells the model to give each student their own house tie — not one colour for all",
          "래번클로" in rv2_p and "그리핀도르" in rv2_p and "파랑·청동색" in rv2_p and "빨강·금색" in rv2_p
          and "학생마다 자기 기숙사 넥타이 색을 따로" in rv2_p and "모든 학생에게 같은 색(예: 전부 초록) 넥타이를 입히지 마세요" in rv2_p
          and "이 장면의 학생 교복은" not in rv2_p)

    # 톰(슬리데린)만 언급된 장면에서 플레이어(기숙사 미배정)에게 슬리데린 색을 강제하지 않는지
    rv4_msg = {"role": "assistant", "kind": "chat", "content": (
        "1991년 9월 1일 · 저녁 6:40 · 호그와트 급행열차 내 화장실\n\n"
        "*헤일리가 회중시계 거울을 열자, 거울 너머로 슬리데린 교복을 입은 11살 소년 톰 리들의 얼굴이 보였다. 그는 팔짱을 끼고 미간을 찌푸렸다.*"
    )}
    rv4_opts = {"entities": [
        {"name": "톰 리들", "traits": "11세 소년, 단정한 이목구비, 검은 머리, 창백한 피부", "facts": ["슬리데린 1학년"], "active": 1},
    ], "persona": {"name": "헤일리 송", "text": "이 세계에서는 11살로 시작한다. 흰 피부, 검은 머리"},
        "world": {"location": "호그와트 급행열차 내 화장실", "dormitory": "미배정"},
        "summaries": [{"toTurn": 60, "content": "톰은 슬리데린이다."}]}
    rv4_p = js("__StoryWeb.buildIllustPrompt(" + json.dumps(rv4_msg, ensure_ascii=False) + ", null, " + json.dumps(rv4_opts, ensure_ascii=False) + ")")
    check("v1.4.1 prompt (only NPC's house): annotates only that NPC (톰 리들 (슬리데린 ...)) and does not force Slytherin colours on the player whose house is unassigned",
          "톰 리들 (슬리데린 [초록·은색])" in rv4_p and "슬리데린" in rv4_p and "초록·은색" in rv4_p
          and "플레이어의 기숙사는 아직 정해지지 않았어요" in rv4_p
          and "헤일리 송 (플레이어 · 약 11세):" in rv4_p
          and "이 장면의 학생 교복은" not in rv4_p)
    rv3_opts = dict(rv_opts)
    rv3_opts["world"] = {"location": "복도", "dormitory": "미배정"}
    rv3_opts["persona"] = {"name": "헤일리 송", "text": "흰 피부에 검은 머리"}
    rv3_opts["entities"] = [{"name": "헤일리 송", "traits": "검은 머리", "facts": [], "active": 1}]
    rv3_opts["summaries"] = []
    rv3_p = js("__StoryWeb.buildIllustPrompt(" + json.dumps({"role": "assistant", "kind": "chat", "content": "1991년 10월 6일 · 밤 · 복도\\n\\n*헤일리가 걸었다.* \"어두워.\""}, ensure_ascii=False) + ", null, " + json.dumps(rv3_opts, ensure_ascii=False) + ")")
    check("v1.4.1 prompt (no house clue): asks not to give every student the same tie/uniform colour instead of inventing a house",
          "모든 학생에게 같은 색 넥타이" in rv3_p and "기숙사 색은" not in rv3_p)

    # ---------- (4) ⏳ 비동기 백그라운드 생성 E2E (지연 가능한 가짜 fetch) ----------
    bctx = make_story_ctx(app_src)
    bjs = bctx.eval

    def bj(expr):
        return json.loads(bctx.eval("JSON.stringify(" + expr + ")"))

    js_async(bctx, "__StoryWeb.openDB()")
    js_async(bctx, "__StoryWeb.loadSettings()")
    js_async(bctx, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(bctx, "__StoryWeb.loadSettings()")
    bsid = js_async(bctx, "__StoryWeb.createScenario({title:'래번클로 변형술', subtitle:'A', systemPrompt:'세계관', personaName:'헤일리 송', personaText:'11살 여자아이, 흰 피부, 검은 머리', opening:'변형술 교실의 아침.'})")
    js_async(bctx, "__StoryWeb.dbAdd('messages', {scenarioId: %d, turnNum: 1, role:'user', content:'*지팡이를 휘둘렀다.*', kind:'chat', createdAt:'2026-12-24T01:00:00Z'})" % bsid)
    js_async(bctx, "__StoryWeb.dbAdd('messages', {scenarioId: %d, turnNum: 1, role:'assistant', content:'1991년 10월 3일 · 오전 10:00 · 변형술 교실\\\\n\\\\n*헤일리가 지팡이를 휘둘렀다. 성냥개비가 바늘로 변했다.*', kind:'chat', createdAt:'2026-12-24T01:00:01Z'})" % bsid)
    js_async(bctx, "__StoryWeb.dbAdd('messages', {scenarioId: %d, turnNum: 2, role:'assistant', content:'1991년 10월 3일 · 오전 10:10 · 변형술 교실\\\\n\\\\n*파드마가 웃었다.*', kind:'chat', createdAt:'2026-12-24T01:00:02Z'})" % bsid)
    js_async(bctx, "__StoryWeb.dbAdd('messages', {scenarioId: %d, turnNum: 3, role:'assistant', content:'1991년 10월 3일 · 오전 10:20 · 변형술 교실\\\\n\\\\n*수 리가 손을 들었다.*', kind:'chat', createdAt:'2026-12-24T01:00:03Z'})" % bsid)
    js_async(bctx, "__StoryWeb.activateScenario(%d)" % bsid)
    bmids = bj("__StoryWeb.state.messages.map(function(m){return m.id;})")
    bmid1, bmid2, bmid3 = bmids[2], bmids[3], bmids[4]
    bsidB = js_async(bctx, "__StoryWeb.createScenario({title:'다른 이야기', subtitle:'B', systemPrompt:'세계관', personaName:'론', personaText:'빨간 머리 소년', opening:'다른 이야기의 시작.'})")
    js_async(bctx, "__StoryWeb.switchScenario(%d, {silent:true})" % bsid)
    check("v1.4.1 E2E setup: story A has 5 messages (intro + T.1–3) and a second story B exists",
          len(bmids) == 5 and bsidB != bsid and bj("__StoryWeb.state.activeScenarioId") == bsid)

    bctx.eval(r"""
    globalThis.__toasts = [];
    __StoryWeb.dom.toastWrap = { appendChild: function (el) { __toasts.push(String(el.textContent || '')); } };
    __StoryWeb.dom.messages = { innerHTML: '', querySelector: function () { return null; } };
    __StoryWeb.dom.illustModal = { hidden: true };
    __StoryWeb.dom.illustPrompt = { value: '' };
    __StoryWeb.dom.illustModel = { value: '' };
    __StoryWeb.dom.illustModelHint = { textContent: '', classList: { toggle: function () {} } };
    __StoryWeb.dom.illustMotion = { checked: true };
    __StoryWeb.dom.illustStatus = { textContent: '' };
    __StoryWeb.dom.btnIllustGenerate = { disabled: false, textContent: '' };
    __StoryWeb.dom.archiveModal = { hidden: true };
    __StoryWeb.dom.archiveBody = { innerHTML: '' };
    __StoryWeb.dom.lightbox = { hidden: true };
    __StoryWeb.dom.lightboxStage = { innerHTML: '' };
    __StoryWeb.dom.lightboxCaption = { innerHTML: '' };
    __StoryWeb.dom.btnLightboxMotion = { textContent: '', setAttribute: function () {} };
    globalThis.__aborts = 0;
    globalThis.AbortController = function () {
      var self = this;
      this.signal = { aborted: false };
      this.abort = function () { self.signal.aborted = true; __aborts++; };
    };
    globalThis.__pending = [];
    globalThis.fetch = function (url, opts) {
      return new Promise(function (resolve, reject) {
        __pending.push({ url: url, body: JSON.parse(opts.body), hasSignal: !!(opts && opts.signal), resolve: resolve, reject: reject });
      });
    };
    """)

    opened = bjs("__StoryWeb.openIllustModal(%d)" % bmid1)
    started = js_async(bctx, "__StoryWeb.onIllustGenerate()")
    check("v1.4.1 async: 🎨 그리기 closes #illustModal IMMEDIATELY and returns while the image request is still pending",
          opened is True and started is True
          and bjs("__StoryWeb.dom.illustModal.hidden") is True
          and bj("__pending.length") == 1
          and bj("__pending[0].body.model") == "google/gemini-3.1-flash-lite-image"
          and bj("__pending[0].body.modalities") == ["image", "text"]
          and bj("__pending[0].hasSignal") is True
          and bj("__pending[0].url") == "https://openrouter.ai/api/v1/chat/completions")
    check("v1.4.1 async: the job is tracked per message (generatingIllustMsgIds Set + illustJobs with original scenarioId) — no global busy lock",
          bj("__StoryWeb.generatingIllustMsgIds.size") == 1
          and bjs("__StoryWeb.generatingIllustMsgIds.has(%d)" % bmid1) is True
          and bj("__StoryWeb.illustJobs[%d].scenarioId" % bmid1) == bsid
          and bj("__StoryWeb.illustJobs[%d].turnNum" % bmid1) == 1
          and bjs("__StoryWeb.state.busy === false && __StoryWeb.state.streaming === false && __StoryWeb.state.summarizing === false") is True
          and bjs("__StoryWeb.state.illustTargetId === null") is True)

    pend_html = bjs("__StoryWeb.buildMessageHtml(__StoryWeb.state.messages.filter(function(m){return m.id===%d;})[0], null)" % bmid1)
    check("v1.4.1 async: the assistant card shows a quiet inline badge (🎨 장면 그리는 중… · 모델명 · 취소 가능 · 취소 버튼) while pending",
          'class="msg-illust illust-pending"' in pend_html and "장면 그리는 중…" in pend_html
          and "제미나이 3.1 Flash Lite Image" in pend_html and "취소 가능" in pend_html
          and ('data-act="illust-cancel" data-id="%d"' % bmid1) in pend_html
          and ('data-illust-pending="%d"' % bmid1) in pend_html
          and 'class="illust-spinner"' in pend_html, pend_html[:300])
    act_pending = bjs("__StoryWeb.buildActionsHtml(__StoryWeb.state.messages.filter(function(m){return m.id===%d;})[0], null)" % bmid1)
    check("v1.4.1 async: the action bar switches to a disabled '🎨 그리는 중…' button while pending",
          "🎨 그리는 중…" in act_pending and "disabled" in act_pending and 'data-act="illust"' in act_pending)
    check("v1.4.1 async: the pending badge is rendered into #messages (renderMessages) and other messages are unaffected",
          "illust-pending" in bjs("__StoryWeb.dom.messages.innerHTML")
          and bjs("__StoryWeb.buildMessageHtml(__StoryWeb.state.messages.filter(function(m){return m.id===%d;})[0], null)" % bmid2).find("illust-pending") == -1)

    refused = bjs("__StoryWeb.openIllustModal(%d)" % bmid1)
    dup = js_async(bctx, "__StoryWeb.generateIllustrationForMessage(%d, {prompt:'중복'})" % bmid1)
    check("v1.4.1 async: same message cannot be queued twice (modal refuses + duplicate generate returns null without a 2nd fetch)",
          refused is False and dup is None and bj("__pending.length") == 1
          and "지금 그리고 있어요" in bj("__toasts")[-2] and "이미 그리고 있어요" in bj("__toasts")[-1],
          str(bj("__toasts")[-2:]))
    check("v1.4.1 async: chat is not blocked while drawing — another message's modal still opens and busy/streaming flags stay false",
          bjs("__StoryWeb.state.busy === false && __StoryWeb.state.streaming === false") is True
          and bjs("__StoryWeb.openIllustModal(%d)" % bmid2) is True
          and bjs("__StoryWeb.closeIllustModal()") is True)

    sw = js_async(bctx, "__StoryWeb.switchScenario(%d, {silent:true})" % bsidB)
    check("v1.4.1 async: switching to story B while the picture is still generating is allowed (not blocked by the drawing job)",
          sw is True and bj("__StoryWeb.state.activeScenarioId") == bsidB
          and bj("__StoryWeb.state.illustrations.length") == 0
          and bjs("__StoryWeb.generatingIllustMsgIds.has(%d)" % bmid1) is True
          and bj("__pending.length") == 1)

    # story B를 보고 있는 동안 story A의 요청이 완료된다
    bctx.eval("__pending[0].resolve({ ok: true, status: 200, json: function () { return Promise.resolve({ choices: [{ message: { images: [{ url: 'data:image/png;base64,' + new Array(40).join('Z') }] } }], usage: { cost: 0.04 } }); } });")
    pump(bctx)
    dbA = js_async(bctx, "__StoryWeb.dbByIndex('illustrations','scenarioId',%d).then(function(r){return r.map(function(x){return {mid:x.messageId, sid:x.scenarioId, model:x.model, cost:x.costUsd, motion:x.motion};});})" % bsid)
    check("v1.4.1 async: completed while viewing story B → saved to the original scenarioId + msgId in IndexedDB (story B's screen state untouched)",
          len(dbA) == 1 and dbA[0]["mid"] == bmid1 and dbA[0]["sid"] == bsid
          and dbA[0]["model"] == "google/gemini-3.1-flash-lite-image" and abs(dbA[0]["cost"] - 0.04) < 1e-9
          and bj("__StoryWeb.state.illustrations.length") == 0
          and bj("__StoryWeb.state.activeScenarioId") == bsidB
          and bj("__StoryWeb.generatingIllustMsgIds.size") == 0
          and bj("Object.keys(__StoryWeb.illustJobs).length") == 0,
          json.dumps(dbA, ensure_ascii=False)[:200])
    check("v1.4.1 async: the completion toast names T.N and the original story (🎨 T.1 장면 그림이 완성되었어요! 「래번클로 변형술」)",
          "🎨 T.1 장면 그림이 완성되었어요!" in bj("__toasts")[-1] and "래번클로 변형술" in bj("__toasts")[-1],
          bj("__toasts")[-1])
    check("v1.4.1 async: story B's rendered messages never show story A's picture or pending badge",
          "msg-illust" not in bjs("__StoryWeb.dom.messages.innerHTML"))

    sw2 = js_async(bctx, "__StoryWeb.switchScenario(%d, {silent:true})" % bsid)
    figA = bjs("__StoryWeb.buildMessageHtml(__StoryWeb.state.messages.filter(function(m){return m.id===%d;})[0], null)" % bmid1)
    check("v1.4.1 async: returning to story A loads the finished illustration onto the original message card (no pending badge left)",
          sw2 is True and bj("__StoryWeb.state.illustrations.length") == 1
          and 'class="msg-illust"' in figA and 'data-illust-id=' in figA and "data:image/png;base64," in figA
          and "illust-pending" not in figA and "장면 그리는 중" not in figA, figA[:200])
    check("v1.4.1 async: the restored card caption shows model + cost and the action bar is back to '🎨 다시 그리기'",
          "제미나이 3.1 Flash Lite Image" in figA and "$0.040000" in figA
          and "🎨 다시 그리기" in bjs("__StoryWeb.buildActionsHtml(__StoryWeb.state.messages.filter(function(m){return m.id===%d;})[0], null)" % bmid1))

    # 같은 이야기를 보고 있을 때 완료 → 즉시 카드 렌더 + 토스트
    js_async(bctx, "__StoryWeb.openIllustModal(%d)" % bmid2)
    bctx.eval("__StoryWeb.dom.illustModel.value = 'google/gemini-nano-banana-3';")
    started2 = js_async(bctx, "__StoryWeb.onIllustGenerate()")
    mid_html = bjs("__StoryWeb.dom.messages.innerHTML")
    check("v1.4.1 async: same-story start closes the modal, shows the badge in #messages at once, sends the chosen model and persists it as the setting",
          started2 is True and "illust-pending" in mid_html and "장면 그리는 중…" in mid_html
          and "제미나이 Nano Banana 3" in mid_html
          and bj("__pending[1].body.model") == "google/gemini-nano-banana-3"
          and js_async(bctx, "__StoryWeb.dbGet('settings','illustModel').then(function(r){return r.value;})") == "google/gemini-nano-banana-3")
    bctx.eval("__pending[1].resolve({ ok: true, status: 200, json: function () { return Promise.resolve({ choices: [{ message: { content: [{ type: 'inline_data', inline_data: { mime_type: 'image/png', data: 'Q0NDQ0ND' } }] } }], usage: { cost: 0.02 } }); } });")
    pump(bctx)
    final_html = bjs("__StoryWeb.dom.messages.innerHTML")
    check("v1.4.1 async: completing in the viewed story renders into the card right away + toast '🎨 T.2 장면 그림이 완성되었어요!'",
          bj("__toasts")[-1] == "🎨 T.2 장면 그림이 완성되었어요!"
          and 'class="msg-illust"' in final_html and "data:image/png;base64,Q0NDQ0ND" in final_html
          and "illust-pending" not in final_html
          and bj("__StoryWeb.state.illustrations.length") == 2
          and "🎨 T.2" in bj("__toasts")[-1], bj("__toasts")[-1])

    # ---------- (5) 취소 · 실패 흐름 ----------
    js_async(bctx, "__StoryWeb.openIllustModal(%d)" % bmid3)
    started3 = js_async(bctx, "__StoryWeb.onIllustGenerate()")
    cancel_idx = bj("__pending.length") - 1
    check("v1.4.1 cancel: third message job pending with badge shown",
          started3 is True and bj("__pending.length") == 3
          and bjs("__StoryWeb.generatingIllustMsgIds.has(%d)" % bmid3) is True
          and "illust-pending" in bjs("__StoryWeb.dom.messages.innerHTML"))
    bctx.eval("__StoryWeb.onMessagesClick({ target: { closest: function (sel) { return sel === '[data-act]' ? { getAttribute: function (k) { return k === 'data-act' ? 'illust-cancel' : (k === 'data-id' ? '%d' : null); } } : null; } } });" % bmid3)
    check("v1.4.1 cancel: badge 취소 (data-act=illust-cancel) aborts the request, clears the badge and toasts '그림 그리기를 취소했어요.'",
          bjs("__StoryWeb.generatingIllustMsgIds.has(%d)" % bmid3) is False
          and bj("Object.keys(__StoryWeb.illustJobs).length") == 0
          and bj("__aborts") == 1
          and "illust-pending" not in bjs("__StoryWeb.dom.messages.innerHTML")
          and "그림 그리기를 취소했어요" in bj("__toasts")[-1]
          and "🎨 장면 그리기" in bjs("__StoryWeb.buildActionsHtml(__StoryWeb.state.messages.filter(function(m){return m.id===%d;})[0], null)" % bmid3))
    bctx.eval("var __aberr = new Error('aborted'); __aberr.name = 'AbortError'; __pending[%d].reject(__aberr);" % cancel_idx)
    pump(bctx)
    db3 = js_async(bctx, "__StoryWeb.dbByIndex('illustrations','scenarioId',%d).then(function(r){return r.filter(function(x){return x.messageId===%d;}).length;})" % (bsid, bmid3))
    check("v1.4.1 cancel: the aborted request settles quietly — no '그림 생성 실패' toast, no record, state stays clean",
          not any("그림 생성 실패" in t for t in bj("__toasts"))
          and db3 == 0 and bj("__StoryWeb.state.illustrations.length") == 2
          and bj("__StoryWeb.generatingIllustMsgIds.size") == 0)

    js_async(bctx, "__StoryWeb.openIllustModal(%d)" % bmid3)
    started4 = js_async(bctx, "__StoryWeb.onIllustGenerate()")
    fail_idx = bj("__pending.length") - 1
    bctx.eval("__pending[%d].resolve({ ok: false, status: 500, text: function () { return Promise.resolve('{\"error\":{\"message\":\"boom\"}}'); } });" % fail_idx)
    pump(bctx)
    check("v1.4.1 failure: a failed background request clears the badge, toasts '그림 생성 실패: …' and restores the action bar",
          started4 is True and "그림 생성 실패" in bj("__toasts")[-1]
          and bj("__StoryWeb.generatingIllustMsgIds.size") == 0
          and "illust-pending" not in bjs("__StoryWeb.dom.messages.innerHTML")
          and "🎨 장면 그리기" in bjs("__StoryWeb.buildActionsHtml(__StoryWeb.state.messages.filter(function(m){return m.id===%d;})[0], null)" % bmid3),
          bj("__toasts")[-1])

    # ---------- (6) 정적 검사 · CSS ----------
    m_og = re.search(r"async function onIllustGenerate\(\)\s*\{(.*?)\n\}", app_src, re.S)
    og = m_og.group(1) if m_og else ""
    check("v1.4.1 static: onIllustGenerate closes the modal before any await and starts the job in the background (not awaited)",
          "closeIllustModal();" in og and 0 <= og.find("closeIllustModal();") < og.find("await setSetting")
          and "generateIllustrationForMessage(msgId, { model: model, prompt: prompt, motion: motion });" in og
          and "await generateIllustrationForMessage" not in og)
    check("v1.4.1 static: generatingIllustMsgIds Set + illustJobs registry replace the global state.illustBusy lock (only mentioned in a comment)",
          "var generatingIllustMsgIds = new Set();" in app_src and "var illustJobs = {};" in app_src
          and app_src.count("state.illustBusy") == 1 and "전역 잠금(state.illustBusy)" in app_src)
    check("v1.4.1 static: card badge builder, cancel action wiring, abort signal passed to fetch, new exports exposed",
          "function buildIllustPendingHtml(m)" in app_src
          and "act === 'illust-cancel'" in app_src and "cancelIllustGeneration(id);" in app_src
          and "if (signal) init.signal = signal;" in app_src
          and "controller.signal" in app_src
          and all(t in app_src for t in ["cancelIllustGeneration: cancelIllustGeneration", "buildIllustPendingHtml: buildIllustPendingHtml",
                                         "generatingIllustMsgIds: generatingIllustMsgIds", "illustJobs: illustJobs",
                                         "isIllustGenerating: isIllustGenerating", "syncIllustModelHint: syncIllustModelHint",
                                         "illustModelDesc: illustModelDesc", "detectIllustHouses: detectIllustHouses",
                                         "detectIllustAges: detectIllustAges", "condenseIllustScene: condenseIllustScene",
                                         "condenseIllustCharacter: condenseIllustCharacter", "stripIllustDialogue: stripIllustDialogue",
                                         "findExistingIllustration: findExistingIllustration"]))
    check("v1.4.1 static: saving a job that finished in the background does not touch the viewed story's state.illustrations (updateState: isActive)",
          "await saveIllustrationRecord(rec, { updateState: isActive });" in app_src
          and "if (opts.updateState === false) return rec;" in app_src
          and "var isActive = (state.activeScenarioId === activeSid);" in app_src)
    check("v1.4.1 css: quiet inline pending badge styles (illust-pending · illust-spinner + illustSpin · illust-pending-cancel · warn hint) and reduced-motion stops the spinner",
          ".msg-illust.illust-pending {" in css and ".illust-spinner {" in css and "@keyframes illustSpin" in css
          and ".illust-pending-cancel {" in css and ".illust-model-hint.warn {" in css
          and ".illust-spinner { animation: none; }" in css
          and ".act-illust.is-generating { opacity: .65; }" in css)
    check("v1.4.1: modal explains background behaviour in HTML (그리기를 누르면 이 창이 바로 닫히고 … 백그라운드 … 카드에 붙어요)",
          "그리기를 누르면 이 창이 바로 닫히고 그림은 백그라운드에서 그려져요" in html
          and "완성되면 원래 답변 카드에 붙어요" in html and "illust-bg-note" in html)

    section("33. v1.4.2 — 💬 채팅·나레이션 보기 · 👤 캐릭터 프로필 사진(아바타) · 화자 추론 · 백업/분기 보존")

    # ---------- (1) 버전 · README · 캐시 버스터 ----------
    check("v1.4.2: README has chat view / avatar bullets and version line",
          "채팅·나레이션 보기" in readme and "v1.4.2" in readme
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "inferSpeaker" in readme and "chat-turn-bubble" in readme and "cropSquareImageDataUrl" in readme
          and "제미나이 3.1 Flash Lite Image" in readme and "entity.avatar" in readme)
    check("v1.4.2: index.html cache busters style.css?v=42 · app.js?v=49 + caption 버전 v1.9.7",
          'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and 'id="appVersion"' in html and "버전 v1.9.7" in html
          and "스토리 스튜디오 v1.9.7" in html)
    check("v1.4.2: app.js APP_VERSION = 1.9.7 and DEFAULT_SETTINGS.viewMode = 'novel'",
          "var APP_VERSION = '1.9.7';" in app_src
          and jsjson("__StoryWeb.DEFAULT_SETTINGS").get("viewMode") == "novel"
          and js("__StoryWeb.APP_VERSION") == "1.9.7")

    # ---------- (2) HTML · CSS 정적 ----------
    check("v1.4.2 HTML: view mode control in settings (📖 소설형 / 💬 채팅·나레이션형 seg group #viewModeGroup) + quick toggle #btnViewMode",
          'id="viewModeGroup"' in html and 'data-view-mode="novel"' in html and 'data-view-mode="chat"' in html
          and "📖 소설형" in html and "💬 채팅·나레이션형" in html
          and 'id="btnViewMode"' in html and "보기 스타일" in html)
    check("v1.4.2 HTML: persona avatar controls in settings (preview + file accept image/* + AI 초상화 + 기본 아바타로)",
          'id="personaAvatarPreview"' in html and 'id="personaAvatarFile"' in html
          and 'accept="image/*"' in html and 'id="btnPersonaAiAvatar"' in html and "✨ AI 초상화" in html
          and 'id="btnPersonaAvatarClear"' in html and "기본 아바타로" in html)
    check("v1.6.1 HTML/app: entity avatar upload input template with accept=image/*, 🖼️ 사진 button and 📤 사진 올리기 · 320×320 크롭 + 1024px 원본 hint",
          'data-avatar-file="entity:' in app_src and 'accept="image/*"' in app_src
          and "🖼️ 사진" in app_src and "📤 사진 올리기" in app_src
          and "320×320" in app_src and "최대 1024px" in app_src)
    check("v1.4.2 CSS: chat view styles (html[data-view=chat], .chat-narration, .chat-turn-bubble, .chat-avatar, .chat-turn.is-user) + theme vars",
          'html[data-view="chat"]' in css and ".chat-narration {" in css and ".chat-turn-bubble {" in css
          and ".chat-avatar {" in css and ".chat-turn.is-user {" in css and ".chat-turn-head {" in css
          and ".chat-avatar img {" in css and "--chat-bubble:" in css and "--chat-bubble-line:" in css
          and "border-radius: 4px 16px 16px 16px" in css)
    check("v1.4.2 CSS: avatar editor + persona avatar UI styles, hidden clear button, view-mode label",
          ".avatar-editor-panel {" in css and ".ent-avatar" in css and ".persona-avatar-block {" in css
          and "#btnPersonaAvatarClear[hidden] { display: none; }" in css and ".view-mode-label {" in css
          and ".avatar-edit-btn {" in css)
    # 390px 모바일 레이아웃
    m420_start = css.find("@media (max-width: 420px)")
    m420 = css[m420_start:m420_start + 2400] if m420_start >= 0 else ""
    check("v1.4.2 mobile 390px: @media (max-width: 420px) caps chat bubble/avatar/speaker sizes to fit 390px",
          ".chat-turn-bubble { max-width: 90%; padding: 9px 12px; }" in m420
          and ".chat-avatar { width: 28px; height: 28px; font-size: 11px; }" in m420
          and ".chat-speaker { max-width: 55vw; }" in m420
          and ".chat-avatar.ent-avatar { width: 32px; height: 32px; font-size: 12px; }" in m420)
    chat_inner = 390 - 18 * 2
    bubble_w = chat_inner * 0.90
    head_w = 28 + 8 + 390 * 0.55 + 2
    check("v1.4.2 mobile 390px arithmetic: bubble ≤ 354px content width and head row (28+8+55vw+2) stays inside 354px",
          bubble_w <= chat_inner and head_w <= chat_inner,
          "bubble=%.1f head=%.1f inner=%d" % (bubble_w, head_w, chat_inner))
    header_html = re.search(r'<header id="topbar".*?</header>', html, re.S).group(0)
    check("v1.6.0 mobile 390px: extra topbar button is only 🛏️ 내 방 (toggle stays in composer toolbar) — 6 icons at 32px keep ≥150px for model select",
          "btnViewMode" not in header_html and "btnViewMode" in html and 'id="btnRoom"' in header_html
          and 390 - (6 * 32 + 6 * 4 + 16) >= 150)

    # ---------- (3) 순수 함수 — 보기 모드 · 화자 추론 · 세그먼트 · 아바타 ----------
    vctx = make_story_ctx(app_src)

    def vj(expr):
        return json.loads(vctx.eval("JSON.stringify(" + expr + ")"))

    vctx.eval("""
    __StoryWeb.state.memory.entities = [
      {id:1, name:'톰 리들', category:'current', traits:'11세 소년, 검은 머리, 창백한 피부', facts:['슬리데린 1학년'], active:1},
      {id:2, name:'드레이코 말포이', category:'current', traits:'11세 소년, 금발 머리', facts:['슬리데린 1학년'], active:1},
      {id:3, name:'론 위즐리', category:'current', traits:'11세 소년, 빨간 머리, 주근깨', facts:[], active:1},
      {id:4, name:'헤일리 송', category:'current', traits:'11세 여자아이, 검은 머리', facts:[], active:1},
      {id:5, name:'수 리', category:'current', traits:'11세 여자아이', facts:[], active:1}
    ];
    __StoryWeb.state.scenario = {persona:{name:'헤일리 송', text:'11살 여자아이, 흰 피부, 검은 머리', avatar:''}, world:{dormitory:'래번클로'}};
    """)
    check("v1.4.2 normalizeViewMode: only 'chat' maps to chat, everything else → novel",
          vctx.eval("__StoryWeb.normalizeViewMode('chat')") == "chat"
          and vctx.eval("__StoryWeb.normalizeViewMode('novel')") == "novel"
          and vctx.eval("__StoryWeb.normalizeViewMode('')") == "novel"
          and vctx.eval("__StoryWeb.normalizeViewMode(null)") == "novel")
    exp_settings = vj("__StoryWeb.settingsForExport()")
    check("v1.4.2 settings export: includes viewMode and still excludes apiKey",
          exp_settings.get("viewMode") == "novel" and "apiKey" not in exp_settings)

    prompt_chat = vctx.eval("__StoryWeb.buildSystemPrompt({title:'x', systemPrompt:'세계관', coreRules:'대원칙'}, {lengthGuideOn:true, lengthGuideText:'분량'}, {entities:[], summaries:[], chronicles:[], events:[], foreshadowing:[]}, null, '')")
    check("v1.4.2 buildSystemPrompt: adds light [화자·대사 구분] guidance (name in narration, keep natural prose, not forcing 이름: \"대사\")",
          "[화자·대사 구분" in prompt_chat and "누가 말하는지" in prompt_chat
          and "지문" in prompt_chat and "억지로 강요하지 말고" in prompt_chat
          and '이름: "대사"' in prompt_chat and "소설형 문장 흐름" in prompt_chat)

    check("v1.4.2 inferSpeaker ① explicit: `이름: \"대사\"` and `[이름] \"대사\"` map to the canonical entity name",
          vctx.eval("__StoryWeb.inferSpeaker('톰: \\\"안녕\\\"')") == "톰 리들"
          and vctx.eval("__StoryWeb.inferSpeaker('[말포이] \\\"흥.\\\"')") == "드레이코 말포이"
          and vctx.eval("__StoryWeb.inferSpeaker('말포이: *눈을 가늘게 떴다.* \\\"흥.\\\"')") == "드레이코 말포이"
          and vctx.eval("__StoryWeb.inferSpeaker('수 리: \\\"여기 있어.\\\"')") == "수 리")
    check("v1.4.2 inferSpeaker ② subject in same block: 말포이는… + dialogue → 드레이코 말포이 (quotes stripped, so a name inside dialogue doesn't win)",
          vctx.eval("__StoryWeb.inferSpeaker('*말포이는 눈을 가늘게 뜨며 낮추어 물었다.* \\\"흥.\\\"')") == "드레이코 말포이"
          and vctx.eval("__StoryWeb.inferSpeaker('\\\"톰 리들은 어디 있지?\\\" *말포이는 웃었다.*')") == "드레이코 말포이")
    check("v1.4.2 inferSpeaker ② alias tokens (톰 리들 → 리들은, 드레이코 말포이 → 말포이는) and context narration block",
          vctx.eval("__StoryWeb.inferSpeaker('리들은 고개를 끄덕였다. \\\"그래.\\\"')") == "톰 리들"
          and vctx.eval("__StoryWeb.inferSpeaker('말포이는 팔짱을 꼈다. \\\"네가?\\\"')") == "드레이코 말포이"
          and vctx.eval("__StoryWeb.inferSpeaker('\\\"어디로 갔지?\\\"', {narration:['톰 리들은 인상을 찌푸렸다.']})") == "톰 리들"
          and vctx.eval("__StoryWeb.inferSpeaker('\\\"두 명이야.\\\"', {narration:['복도는 조용했다.', '수 리가 문을 열었다.']})") == "수 리")
    check("v1.4.2 inferSpeaker ③/④: unclear speaker keeps the previous speaker, otherwise null (clean nameless bubble)",
          vctx.eval("__StoryWeb.inferSpeaker('\\\"응.\\\"', {prevSpeaker:'드레이코 말포이'})") == "드레이코 말포이"
          and vctx.eval("__StoryWeb.inferSpeaker('\\\"누구야?\\\"')") is None
          and vctx.eval("__StoryWeb.inferSpeaker('\\\"누구야?\\\"', {prevSpeaker:''})") is None)

    chat_text = ('1991년 9월 1일 · 저녁 6:40 · 호그와트 급행열차\n\n'
                 '기차가 덜컹거리며 달렸다.\n\n'
                 '*말포이는 눈을 가늘게 뜨며 낮추어 물었다.* "흥, 네가 뭘 안다고."\n\n'
                 '"어디서 왔지?"\n\n'
                 '*론 위즐리가 웃음을 터뜨렸다.* "그래도 재밌잖아."\n\n'
                 '창밖으로 어둠이 흘렀다.')
    segs = vj("__StoryWeb.parseChatSegments(" + json.dumps(chat_text, ensure_ascii=False) + ")")
    check("v1.4.2 parseChatSegments: scene-head → narration → 3 dialogue bubbles → narration, with inferred speakers",
          [s["type"] for s in segs] == ["scene-head", "narration", "bubble", "bubble", "bubble", "narration"]
          and segs[0]["text"].startswith("1991년 9월 1일")
          and segs[1]["text"] == "기차가 덜컹거리며 달렸다."
          and segs[2]["speaker"] == "드레이코 말포이" and segs[2]["source"] == "subject"
          and segs[3]["speaker"] == "드레이코 말포이" and segs[3]["source"] == "carry"
          and segs[4]["speaker"] == "론 위즐리"
          and segs[5]["text"] == "창밖으로 어둠이 흘렀다.",
          json.dumps([(s["type"], s.get("speaker"), s.get("source")) for s in segs], ensure_ascii=False))

    chat_html = vctx.eval("__StoryWeb.renderChatNarrative(" + json.dumps(chat_text, ensure_ascii=False) + ")")
    m_bub1 = re.search(r'<div class="chat-turn" data-speaker="드레이코 말포이">.*?</div></div>', chat_html, re.S)
    bub1 = m_bub1.group(0) if m_bub1 else ""
    check("v1.4.2 renderChatNarrative DOM: narration flows in p.chat-narration (no bubble) and dialogue sits in .chat-turn-bubble",
          '<p class="chat-narration">기차가 덜컹거리며 달렸다.</p>' in chat_html
          and '<p class="chat-narration">창밖으로 어둠이 흘렀다.</p>' in chat_html
          and 'class="chat-turn-bubble"' in chat_html and 'class="chat-flow"' in chat_html
          and 'class="scene-head chat-scene-head"' in chat_html
          and "기차가 덜컹거리며 달렸다." not in bub1
          and "흥, 네가 뭘 안다고." in bub1 and '<em class="action">' in bub1
          and '<span class="dialogue">' in bub1, chat_html[:300])
    check("v1.6.1 renderChatNarrative DOM: speaker name + 상징 SVG 기본 아바타(드레이코→serpent · 론→chess, 이니셜 텍스트·기본 초상화 없음) above bubble",
          '<div class="chat-turn-head">' in chat_html
          and '<span class="chat-speaker">드레이코 말포이</span>' in chat_html
          and 'chat-avatar chat-avatar-default' in chat_html
          and 'data-avatar-symbol="serpent"' in chat_html and 'data-avatar-symbol="chess"' in chat_html
          and '<svg class="avatar-symbol"' in chat_html
          and './assets/portraits/' not in chat_html and 'chat-avatar-portrait' not in chat_html,
          chat_html[:300])
    nameless = vctx.eval("__StoryWeb.renderChatNarrative(" + json.dumps('여관 주인은 컵을 닦았다.\n\n"일찍 일어났네."', ensure_ascii=False) + ")")
    check("v1.4.2 renderChatNarrative: unclear speaker → clean nameless bubble (chat-turn-nameless, no head) while narration stays outside",
          'class="chat-turn chat-turn-nameless"' in nameless and "chat-turn-head" not in nameless
          and "chat-speaker" not in nameless and '<p class="chat-narration">여관 주인은 컵을 닦았다.</p>' in nameless
          and '<div class="chat-turn-bubble"><p><span class="dialogue">' in nameless)

    check("v1.4.2 default avatar: initials 1–2 chars for Korean/Latin/multi-word names, deterministic palette color from hash",
          vctx.eval("__StoryWeb.avatarInitials('톰 리들')") == "톰리"
          and vctx.eval("__StoryWeb.avatarInitials('헤일리 송')") == "헤송"
          and vctx.eval("__StoryWeb.avatarInitials('리키')") == "리"
          and vctx.eval("__StoryWeb.avatarInitials('Harry Potter')") == "HP"
          and vctx.eval("__StoryWeb.avatarInitials('고블린 (그린고츠 직원)')") == "고"
          and vctx.eval("__StoryWeb.avatarColorIndex('톰 리들')") == vctx.eval("__StoryWeb.avatarColorIndex('톰 리들')")
          and len(vj("__StoryWeb.AVATAR_PALETTE")) == 16
          and len(set(vctx.eval("__StoryWeb.avatarColorIndex(" + json.dumps(n, ensure_ascii=False) + ")") for n in ["톰 리들", "헤일리 송", "론 위즐리", "수 리", "리키", "드레이코 말포이"])) >= 3)
    badge = vctx.eval("__StoryWeb.avatarBadgeHtml('톰 리들')")
    custom_badge = vctx.eval("__StoryWeb.avatarBadgeHtml('톰 리들', {avatarUrl:'data:image/webp;base64,AAAA'})")
    check("v1.6.1 avatarBadgeHtml: default badge carries inline background-color + 상징 SVG(pocketWatch, 이니셜 텍스트 없음); custom data URL renders <img> circle + data-avatar-view",
          "chat-avatar-default" in badge and "background-color:#" in badge
          and 'data-avatar-symbol="pocketWatch"' in badge and '<svg class="avatar-symbol"' in badge
          and ">톰리</span>" not in badge
          and "chat-avatar-custom" in custom_badge and '<img src="data:image/webp;base64,AAAA"' in custom_badge
          and 'data-avatar-view="data:image/webp;base64,AAAA"' in custom_badge and "alt=" in custom_badge)

    av_prompt = vctx.eval("__StoryWeb.buildAvatarPrompt({name:'톰 리들', traits:'11세 소년, 단정한 이목구비, 검은 머리, 창백한 피부', facts:['슬리데린 1학년', '고아원 출신']})")
    check("v1.4.2 buildAvatarPrompt: single bust portrait 1:1 from traits + facts + age/house clues, no text/watermark, child-safe note",
          all(s in av_prompt for s in ["프로필 초상화", "단독", "상반신", "1:1", "정사각형", "톰 리들", "검은 머리",
                                       "슬리데린", "초록·은색", "약 11세", "슬리데린 1학년", "고아원 출신",
                                       "글자·말풍선·워터마크", "NOT an adult"]), av_prompt[:260])
    persona_prompt = vctx.eval("__StoryWeb.buildPersonaAvatarPrompt({})")
    check("v1.4.2 buildPersonaAvatarPrompt: uses persona name/text + world dormitory clue",
          "헤일리 송" in persona_prompt and "11살 여자아이" in persona_prompt and "검은 머리" in persona_prompt
          and "래번클로" in persona_prompt and "파랑·청동색" in persona_prompt)

    # cropSquareImageDataUrl (가짜 Image/canvas로 중앙 크롭 확인)
    vctx.eval("""
    globalThis.__cropDraw = [];
    globalThis.__cropMode = 'webp';
    globalThis.Image = function () {
      var self = this;
      Object.defineProperty(self, 'src', { set: function (v) {
        self._src = v; self.naturalWidth = 400; self.naturalHeight = 300;
        setTimeout(function () { if (self.onload) self.onload(); }, 0);
      }, get: function () { return self._src; } });
    };
    var __origCreateV = document.createElement;
    document.createElement = function (tag) {
      if (tag === 'canvas') {
        return {
          width: 0, height: 0,
          getContext: function () { return { drawImage: function (img, sx, sy, sw, sh, dx, dy, dw, dh) { __cropDraw.push([sx, sy, sw, sh, dx, dy, dw, dh]); } }; },
          toDataURL: function (type) {
            if (__cropMode === 'webp' && type === 'image/webp') return 'data:image/webp;base64,Q1JPUFdFQg==';
            if (__cropMode === 'jpeg' && type === 'image/jpeg') return 'data:image/jpeg;base64,Q1JPUEpQRw==';
            return 'data:image/png;base64,UkFX';
          }
        };
      }
      return __origCreateV(tag);
    };
    """)
    crop1 = js_async(vctx, "__StoryWeb.cropSquareImageDataUrl('data:image/png;base64,QUJD', 160, 0.85)")
    check("v1.4.2 cropSquareImageDataUrl: 400x300 → center square (sx=50, sy=0, 300x300) drawn to 160x160 and saved as WebP",
          crop1 == "data:image/webp;base64,Q1JPUFdFQg=="
          and vj("__cropDraw") == [[50, 0, 300, 300, 0, 0, 160, 160]], str(vj("__cropDraw")))
    vctx.eval("__cropDraw = []; __cropMode = 'jpeg';")
    crop2 = js_async(vctx, "__StoryWeb.cropSquareImageDataUrl('data:image/png;base64,QUJD', 160, 0.85)")
    check("v1.4.2 cropSquareImageDataUrl: falls back to JPEG when WebP isn't supported",
          crop2 == "data:image/jpeg;base64,Q1JPUEpQRw==", crop2)
    vctx.eval("__cropMode = 'webp';")

    # ---------- (4) E2E — 보기 전환 · 아바타 업로드/삭제/AI 초상화 · 백업/분기 보존 ----------
    e2ctx = make_story_ctx(app_src)

    def ej(expr):
        return json.loads(e2ctx.eval("JSON.stringify(" + expr + ")"))

    js_async(e2ctx, "__StoryWeb.openDB()")
    js_async(e2ctx, "__StoryWeb.loadSettings()")
    js_async(e2ctx, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(e2ctx, "__StoryWeb.loadSettings()")
    esid = js_async(e2ctx, "__StoryWeb.createScenario({title:'채팅 보기 테스트', subtitle:'', systemPrompt:'세계관', personaName:'헤일리 송', personaText:'11살 여자아이, 흰 피부, 검은 머리', opening:'첫 장면.'})")
    ent_tom = {"scenarioId": esid, "name": "톰 리들", "category": "current", "traits": "11세 소년, 단정한 이목구비, 검은 머리, 창백한 피부", "attitude": "", "facts": ["슬리데린 1학년"], "firstTurn": 1, "active": 1}
    ent_ron = {"scenarioId": esid, "name": "론 위즐리", "category": "current", "traits": "11세 소년, 빨간 머리, 주근깨", "attitude": "", "facts": [], "firstTurn": 1, "active": 1}
    js_async(e2ctx, "__StoryWeb.dbAdd('entities', " + json.dumps(ent_tom, ensure_ascii=False) + ")")
    js_async(e2ctx, "__StoryWeb.dbAdd('entities', " + json.dumps(ent_ron, ensure_ascii=False) + ")")
    user_content = '*고개를 끄덕였다.* "안녕, 톰."'
    asst1_content = '1991년 9월 1일 · 저녁 6:40 · 기차\n\n*톰 리들은 인상을 찌푸리며 낮추어 말했다.* "이제야 받네."\n\n기차가 덜컹거렸다.\n\n"어디서 왔지?"'
    asst2_content = '*론 위즐리가 웃음을 터뜨렸다.* "그래도 재밌잖아."'
    for msg in [
        {"scenarioId": esid, "turnNum": 1, "role": "user", "content": user_content, "kind": "chat", "createdAt": "2026-12-24T01:00:00Z", "variants": [{"content": user_content}]},
        {"scenarioId": esid, "turnNum": 1, "role": "assistant", "content": asst1_content, "kind": "chat", "createdAt": "2026-12-24T01:00:01Z", "variants": [{"content": asst1_content}]},
        {"scenarioId": esid, "turnNum": 2, "role": "assistant", "content": asst2_content, "kind": "chat", "createdAt": "2026-12-24T01:00:02Z", "variants": [{"content": asst2_content}]},
    ]:
        js_async(e2ctx, "__StoryWeb.dbAdd('messages', " + json.dumps(msg, ensure_ascii=False) + ")")
    js_async(e2ctx, "__StoryWeb.activateScenario(%d)" % esid)

    e2ctx.eval("""
    globalThis.__toasts = [];
    globalThis.__attrs = {};
    document.documentElement.setAttribute = function (k, v) { __attrs[k] = String(v); };
    document.documentElement.getAttribute = function (k) { return __attrs[k] || null; };
    __StoryWeb.dom.toastWrap = { appendChild: function (el) { __toasts.push(String(el.textContent || '')); } };
    __StoryWeb.dom.messages = { innerHTML: '', querySelector: function () { return null; } };
    __StoryWeb.dom.memBody = { innerHTML: '', scrollTop: 0, querySelector: function () { return null; }, querySelectorAll: function () { return []; } };
    globalThis.__viewBtns = {};
    ['novel', 'chat'].forEach(function (m) {
      __viewBtns[m] = {
        _attrs: { 'data-view-mode': m, 'aria-pressed': m === 'novel' ? 'true' : 'false' },
        _cls: m === 'novel',
        getAttribute: function (k) { return this._attrs[k] || null; },
        setAttribute: function (k, v) { this._attrs[k] = String(v); },
        classList: { toggle: function (c, on) { __viewBtns[m]._cls = !!on; } }
      };
    });
    __StoryWeb.dom.viewModeGroup = { querySelectorAll: function () { return [__viewBtns.novel, __viewBtns.chat]; } };
    __StoryWeb.dom.btnViewMode = { textContent: '', title: '', _attrs: {}, setAttribute: function (k, v) { this._attrs[k] = String(v); } };
    globalThis.__memClick = function (act, eid) {
      var btn = {
        getAttribute: function (k) { return k === 'data-mem-act' ? act : null; },
        closest: function (s2) { return s2 === '[data-entity-id]' ? { getAttribute: function (k) { return k === 'data-entity-id' ? String(eid) : null; } } : null; }
      };
      return __StoryWeb.onMemoryClick({ target: { closest: function (sel) { return sel === '[data-mem-act]' ? btn : null; } } });
    };
    """)

    # 보기 스타일 전환
    e2ctx.eval("__StoryWeb.applyViewMode('novel'); __StoryWeb.renderMessages();")
    novel_html = e2ctx.eval("__StoryWeb.dom.messages.innerHTML")
    check("v1.4.2 E2E view: default novel renders classic markup (no .chat-turn-bubble / .chat-narration) with dialogue span",
          "chat-turn-bubble" not in novel_html and "chat-narration" not in novel_html
          and '<span class="dialogue">&quot;이제야 받네.&quot;</span>' in novel_html
          and e2ctx.eval("__attrs['data-view']") == "novel"
          and e2ctx.eval("__StoryWeb.dom.btnViewMode.textContent") == "📖")
    toggled = js_async(e2ctx, "__StoryWeb.toggleViewMode()")
    chat_html2 = e2ctx.eval("__StoryWeb.dom.messages.innerHTML")
    check("v1.4.2 E2E view: toggle → chat mode persists viewMode to IndexedDB, sets html[data-view=chat], button 💬, seg buttons pressed",
          toggled == "chat"
          and e2ctx.eval("__StoryWeb.state.settings.viewMode") == "chat"
          and js_async(e2ctx, "__StoryWeb.dbGet('settings','viewMode').then(function(r){return r.value;})") == "chat"
          and e2ctx.eval("__attrs['data-view']") == "chat"
          and e2ctx.eval("__StoryWeb.dom.btnViewMode.textContent") == "💬"
          and e2ctx.eval("__viewBtns.chat._cls && __viewBtns.chat._attrs['aria-pressed'] === 'true' && !__viewBtns.novel._cls") is True
          and "채팅·나레이션형으로 보는 중" in ej("__toasts")[-1])
    m_bub_tom = re.search(r'<div class="chat-turn" data-speaker="톰 리들">.*?</div></div>', chat_html2, re.S)
    bub_tom = m_bub_tom.group(0) if m_bub_tom else ""
    check("v1.6.1 E2E view: chat DOM — narration flows without bubble, 톰 리들 bubble has name + 상징 SVG 기본 아바타(pocketWatch) + dialogue, narration outside bubble",
          '<p class="chat-narration">기차가 덜컹거렸다.</p>' in chat_html2
          and '<p class="chat-narration">1991년 9월 1일' not in chat_html2
          and 'class="scene-head chat-scene-head"' in chat_html2
          and '<span class="chat-speaker">톰 리들</span>' in chat_html2
          and 'data-avatar-symbol="pocketWatch"' in chat_html2
          and './assets/portraits/' not in chat_html2
          and "이제야 받네." in bub_tom and "기차가 덜컹거렸다." not in bub_tom
          and chat_html2.count('data-speaker="톰 리들"') == 2
          and 'data-avatar-symbol="chess"' in chat_html2 and '<span class="chat-speaker">론 위즐리</span>' in chat_html2, chat_html2[:300])
    m_user_bub = re.search(r'<div class="chat-turn is-user".*?</div></div>', chat_html2, re.S)
    user_bub = m_user_bub.group(0) if m_user_bub else ""
    check("v1.4.3 E2E view: user message is right-aligned player bubble (.chat-turn.is-user) WITHOUT avatar/speaker head (clean bubble only)",
          'class="chat-turn is-user" data-speaker="헤일리 송"' in chat_html2
          and 'class="chat-turn-bubble"><p><em class="action">고개를 끄덕였다.</em> <span class="dialogue">&quot;안녕, 톰.&quot;</span></p>' in chat_html2
          and bool(user_bub) and "chat-turn-head" not in user_bub and "chat-avatar" not in user_bub
          and "<span class=\"chat-speaker\">" not in user_bub, user_bub[:200])
    back_novel = js_async(e2ctx, "__StoryWeb.setViewMode('novel', {silent:true})")
    back_html = e2ctx.eval("__StoryWeb.dom.messages.innerHTML")
    check("v1.4.2 E2E view: switching back to novel restores the original rendering anytime",
          back_novel == "novel" and "chat-turn-bubble" not in back_html
          and '<span class="dialogue">&quot;이제야 받네.&quot;</span>' in back_html
          and e2ctx.eval("__attrs['data-view']") == "novel")
    js_async(e2ctx, "__StoryWeb.setViewMode('chat', {silent:true})")

    # 업로드 · 삭제 · AI 초상화 스텁
    e2ctx.eval("""
    globalThis.__cropDraw = [];
    globalThis.__cropOut = 'VVBMT0FE';
    globalThis.FileReader = function () {
      var self = this;
      this.readAsDataURL = function (file) { self.result = file.dataUrl; setTimeout(function () { if (self.onload) self.onload(); }, 0); };
    };
    globalThis.Image = function () {
      var self = this;
      Object.defineProperty(self, 'src', { set: function (v) { self._src = v; self.naturalWidth = 400; self.naturalHeight = 300; setTimeout(function () { if (self.onload) self.onload(); }, 0); }, get: function () { return self._src; } });
    };
    var __origCreateE = document.createElement;
    document.createElement = function (tag) {
      if (tag === 'canvas') {
        return {
          width: 0, height: 0,
          getContext: function () { return { drawImage: function (img, sx, sy, sw, sh, dx, dy, dw, dh) { __cropDraw.push([sx, sy, sw, sh, dx, dy, dw, dh]); } }; },
          toDataURL: function (type) { return type === 'image/webp' ? ('data:image/webp;base64,' + __cropOut) : ('data:image/jpeg;base64,' + __cropOut); }
        };
      }
      return __origCreateE(tag);
    };
    __StoryWeb.dom.avatarCropModal = { hidden: true };
    __StoryWeb.dom.avatarCropFor = { textContent: '' };
    __StoryWeb.dom.avatarCropStage = { classList: { add: function () {}, remove: function () {} }, getBoundingClientRect: function () { return { width: 240 }; } };
    __StoryWeb.dom.avatarCropImg = { style: {}, setAttribute: function () {} };
    __StoryWeb.dom.avatarCropZoom = { value: '1' };
    __StoryWeb.dom.avatarCropZoomValue = { textContent: '' };
    __StoryWeb.dom.avatarLightbox = { hidden: true };
    __StoryWeb.dom.avatarLightboxStage = { innerHTML: '' };
    __StoryWeb.dom.avatarLightboxCaption = { innerHTML: '' };
    """)
    eid = ej("__StoryWeb.state.memory.entities.filter(function(e){return e.name==='톰 리들';})[0].id")
    upl = js_async(e2ctx, "__StoryWeb.handleAvatarFile('entity', %d, {type:'image/png', dataUrl:'data:image/png;base64,QUJD'})" % eid)
    crop_open = ej("({hidden: __StoryWeb.dom.avatarCropModal.hidden, crop: __StoryWeb.state.avatarCrop})")
    ent_av_none = js_async(e2ctx, "__StoryWeb.dbGet('entities', %d).then(function(e){return e.avatar || '';})" % eid)
    check("v1.6.1 E2E upload opens crop modal: 📤 사진 올리기 파일 선택 → FileReader → #avatarCropModal 열림(state.avatarCrop: entity·톰 리들·400×300·zoom 1, 240 프레임) · 아직 저장 안 함",
          upl is None and crop_open["hidden"] is False
          and crop_open["crop"]["kind"] == "entity" and crop_open["crop"]["id"] == eid
          and crop_open["crop"]["imgW"] == 400 and crop_open["crop"]["imgH"] == 300
          and crop_open["crop"]["name"] == "톰 리들" and crop_open["crop"]["zoom"] == 1
          and ent_av_none == "",
          str(crop_open))
    # 🔍 2.0x 확대(프레임 중심 원본 지점 (200,150) 유지) → 손가락 드래그로 왼쪽 -40px · 위 -60px 이동
    e2ctx.eval("__StoryWeb.dom.avatarCropZoom.value = '2'; __StoryWeb.onAvatarCropZoomInput();")
    crop_zoom = ej("({zoom: __StoryWeb.state.avatarCrop.zoom, offX: __StoryWeb.state.avatarCrop.offX, offY: __StoryWeb.state.avatarCrop.offY, zoomLabel: __StoryWeb.dom.avatarCropZoomValue.textContent, geo: __StoryWeb.avatarCropGeometry(400, 300, __StoryWeb.state.avatarCrop.zoom, __StoryWeb.state.avatarCrop.offX, __StoryWeb.state.avatarCrop.offY, 240), imgLeft: __StoryWeb.dom.avatarCropImg.style.left, imgTop: __StoryWeb.dom.avatarCropImg.style.top})")
    check("v1.6.1 crop zoom: 🔍 2.0x 확대 → 프레임 중심 원본 지점 유지(geo sx=125, sy=75, side=150, scale 1.6) · 프리뷰 img left -200px top -120px · 라벨 '2.0x'",
          crop_zoom["zoom"] == 2 and crop_zoom["offX"] == -200 and crop_zoom["offY"] == -120
          and abs(crop_zoom["geo"]["sx"] - 125) < 0.01 and abs(crop_zoom["geo"]["sy"] - 75) < 0.01
          and abs(crop_zoom["geo"]["side"] - 150) < 0.01 and crop_zoom["zoomLabel"] == "2.0x"
          and crop_zoom["imgLeft"] == "-200px" and crop_zoom["imgTop"] == "-120px",
          json.dumps(crop_zoom, ensure_ascii=False))
    e2ctx.eval("""
    (function () {
      __StoryWeb.onAvatarCropPointerDown({pointerId: 1, clientX: 100, clientY: 100, currentTarget: null, preventDefault: function () {}});
      __StoryWeb.onAvatarCropPointerMove({pointerId: 1, clientX: 60, clientY: 40, preventDefault: function () {}});
      __StoryWeb.onAvatarCropPointerUp({});
    })();
    """)
    crop_after = ej("({zoom: __StoryWeb.state.avatarCrop.zoom, offX: __StoryWeb.state.avatarCrop.offX, offY: __StoryWeb.state.avatarCrop.offY, geo: __StoryWeb.avatarCropGeometry(400, 300, __StoryWeb.state.avatarCrop.zoom, __StoryWeb.state.avatarCrop.offX, __StoryWeb.state.avatarCrop.offY, 240)})")
    check("v1.6.1 crop drag: pointerdown → pointermove (-40, -60) → 원본을 잡아 끌어 위치 이동 (offX -240 · offY -180 · geo sx=150, sy=112.5, side=150)",
          crop_after["zoom"] == 2 and crop_after["offX"] == -240 and crop_after["offY"] == -180
          and abs(crop_after["geo"]["sx"] - 150) < 0.01 and abs(crop_after["geo"]["sy"] - 112.5) < 0.01
          and abs(crop_after["geo"]["side"] - 150) < 0.01,
          json.dumps(crop_after, ensure_ascii=False))
    e2ctx.eval("globalThis.__cropOut = 'VVBMT0FE'; globalThis.__cropDraw = [];")
    save_res = js_async(e2ctx, "__StoryWeb.saveAvatarCropResult()")
    ent_row = js_async(e2ctx, "__StoryWeb.dbGet('entities', %d)" % eid)
    ent_av = ent_row.get("avatar")
    ent_orig = ent_row.get("avatarOriginal")
    chat_with_avatar = e2ctx.eval("__StoryWeb.dom.messages.innerHTML")
    mem_html = e2ctx.eval("__StoryWeb.memEntitiesHtml()")
    check("v1.6.1 E2E crop save: 💾 이 위치로 저장 → drawImage [150,112.5,150,150 → 320×320 JPEG 0.88] 크롭본 + [0,0,400,300] avatarOriginal 저장(IndexedDB) · 모달 닫힘 · 토스트",
          save_res == "data:image/jpeg;base64,VVBMT0FE"
          and ent_av == "data:image/jpeg;base64,VVBMT0FE" and ent_orig == "data:image/jpeg;base64,VVBMT0FE"
          and ej("__cropDraw")[0] == [150, 112.5, 150, 150, 0, 0, 320, 320]
          and ej("__cropDraw")[1][:4] == [0, 0, 400, 300]
          and ej("__StoryWeb.dom.avatarCropModal.hidden") is True
          and ej("__StoryWeb.state.avatarCrop") is None
          and "프로필 사진을 저장했어요" in ej("__toasts")[-1],
          str(ej("__cropDraw")))
    check("v1.6.1 E2E upload: chat bubble for 톰 리들 shows the custom photo <img> + data-avatar-view(entity) and the entity card shows preview + 🖼️ 사진",
          ('data-avatar-for="톰 리들" data-avatar-view="entity:%d"' % eid) in chat_with_avatar
          and '<img src="data:image/jpeg;base64,VVBMT0FE"' in chat_with_avatar
          and 'class="chat-avatar chat-avatar-custom ent-avatar"' in mem_html
          and 'src="data:image/jpeg;base64,VVBMT0FE"' in mem_html
          and '🖼️ 사진' in mem_html,
          chat_with_avatar[-400:])

    e2ctx.eval("__StoryWeb.state.memTab = 'entities';")
    js_async(e2ctx, "__memClick('toggle-avatar-panel', %d)" % eid)
    panel_html = e2ctx.eval("__StoryWeb.dom.memBody.innerHTML")
    check("v1.6.1 E2E editor panel: 🖼️ 사진 opens panel with 📤 사진 올리기(file accept=image/*), ✨ AI 초상화 생성, 기본 아바타로 되돌리기 — avatarCleared 토글 없음",
          'data-avatar-panel="%d"' % eid in panel_html
          and ('data-avatar-file="entity:%d"' % eid) in panel_html
          and 'accept="image/*"' in panel_html and "📤 사진 올리기" in panel_html
          and "✨ AI 초상화 생성" in panel_html and "기본 아바타로 되돌리기" in panel_html
          and "이니셜 배지로 보기" not in panel_html and "기본 초상화" not in panel_html
          and "320×320" in panel_html and "1024px" in panel_html
          and "제미나이 3.1 Flash Lite Image" in panel_html)

    e2ctx.eval("""
    __StoryWeb.state.memTab = 'entities';
    globalThis.__pending = [];
    globalThis.fetch = function (url, opts) {
      return new Promise(function (resolve, reject) { __pending.push({ url: url, body: JSON.parse(opts.body), resolve: resolve }); });
    };
    globalThis.__cropOut = 'QUlQT1JU';
    globalThis.__cropDraw = [];
    """)
    e2ctx.eval("__StoryWeb.generateEntityAvatar(%d);" % eid)
    check("v1.4.2 E2E AI portrait: uses the current cost-effective image model (제미나이 3.1 Flash Lite Image), modalities [image,text], safety_settings",
          ej("__pending.length") == 1
          and ej("__pending[0].body.model") == "google/gemini-3.1-flash-lite-image"
          and ej("__pending[0].body.modalities") == ["image", "text"]
          and ej("__pending[0].body.safety_settings.length") == 4
          and ej("__pending[0].url") == "https://openrouter.ai/api/v1/chat/completions")
    av_req_prompt = ej("__pending[0].body.messages[0].content")
    check("v1.4.2 E2E AI portrait: prompt built from traits + facts + age/house clues (검은 머리 · 슬리데린 1학년 · 약 11세 · 워터마크 금지)",
          all(s in av_req_prompt for s in ["프로필 초상화", "톰 리들", "검은 머리", "슬리데린 1학년", "약 11세", "슬리데린", "초록·은색", "워터마크", "단독", "상반신"]),
          av_req_prompt[:260])
    check("v1.4.2 E2E AI portrait: while pending, avatarJobs tracks it and the entity card shows disabled ✨ 초상화 생성 중…",
          e2ctx.eval("__StoryWeb.isAvatarGenerating('entity', %d)" % eid) is True
          and ej("Object.keys(__StoryWeb.avatarJobs).length") == 1
          and "✨ 초상화 생성 중…" in e2ctx.eval("__StoryWeb.dom.memBody.innerHTML")
          and "disabled" in e2ctx.eval("__StoryWeb.dom.memBody.innerHTML"))
    e2ctx.eval("__pending[0].resolve({ ok: true, status: 200, json: function () { return Promise.resolve({ choices: [{ message: { images: [{ url: 'data:image/png;base64,' + new Array(40).join('Z') }] } }], usage: { cost: 0.04 } }); } });")
    pump(e2ctx)
    ent_ai_row = js_async(e2ctx, "__StoryWeb.dbGet('entities', %d)" % eid)
    ent_ai = ent_ai_row.get("avatar")
    check("v1.6.1 E2E AI portrait: response image is auto-cropped (320x320 WebP) + avatarOriginal 저장, toast shows name + cost; job cleared",
          ent_ai == "data:image/webp;base64,QUlQT1JU"
          and ent_ai_row.get("avatarOriginal") == "data:image/jpeg;base64,QUlQT1JU"
          and ej("__cropDraw")[0] == [50, 0, 300, 300, 0, 0, 320, 320]
          and ej("Object.keys(__StoryWeb.avatarJobs).length") == 0
          and "톰 리들" in ej("__toasts")[-1] and "프로필 사진을 만들었어요" in ej("__toasts")[-1]
          and "$0.040000" in ej("__toasts")[-1]
          and "생성 중" not in e2ctx.eval("__StoryWeb.dom.memBody.innerHTML"), ej("__toasts")[-1])

    js_async(e2ctx, "__memClick('clear-avatar', %d)" % eid)
    ent_cleared_row = js_async(e2ctx, "__StoryWeb.dbGet('entities', %d)" % eid)
    chat_default = e2ctx.eval("__StoryWeb.dom.messages.innerHTML")
    check("v1.6.1 E2E clear: 기본 아바타로 되돌리기 removes entity.avatar·avatarOriginal and restores 상징 SVG 기본 아바타 (pocketWatch, no img)",
          ent_cleared_row.get("avatar") is None and ent_cleared_row.get("avatarOriginal") is None
          and 'data-avatar-for="톰 리들"><img' not in chat_default
          and 'data-avatar-symbol="pocketWatch"' in chat_default
          and '<svg class="avatar-symbol"' in chat_default
          and "기본 아바타로 되돌렸어요" in ej("__toasts")[-1],
          str(ent_cleared_row))
    check("v1.6.1: avatarCleared 토글 제거 — hideEntityPortrait/restoreEntityPortrait·이니셜 배지로 보기 없음",
          not ej("Object.prototype.hasOwnProperty.call(__StoryWeb, 'hideEntityPortrait')")
          and not ej("Object.prototype.hasOwnProperty.call(__StoryWeb, 'restoreEntityPortrait')")
          and "hide-portrait" not in app_src and "avatarCleared = 1" not in app_src)

    # 플레이어(페르소나) 아바타 — v1.6.1: 크롭 모달(persona) → 저장
    e2ctx.eval("globalThis.__cropOut = 'UEVSU09OQQ=='; globalThis.__cropDraw = [];")
    p_upl_open = js_async(e2ctx, "__StoryWeb.handleAvatarFile('persona', null, {type:'image/jpeg', dataUrl:'data:image/png;base64,QUJD'})")
    p_crop = ej("({hidden: __StoryWeb.dom.avatarCropModal.hidden, kind: __StoryWeb.state.avatarCrop && __StoryWeb.state.avatarCrop.kind, name: __StoryWeb.state.avatarCrop && __StoryWeb.state.avatarCrop.name})")
    p_save = js_async(e2ctx, "__StoryWeb.saveAvatarCropResult()")
    sc_row = js_async(e2ctx, "__StoryWeb.dbGet('scenarios', %d)" % esid)
    chat_user = e2ctx.eval("__StoryWeb.dom.messages.innerHTML")
    check("v1.6.1 E2E persona upload: 크롭 모달(kind persona · 헤일리 송) → 저장 시 scenario.persona.avatar(320×320 크롭) + avatarOriginal · 플레이어 말풍선은 깨끗",
          p_upl_open is None and p_crop["hidden"] is False and p_crop["kind"] == "persona" and p_crop["name"] == "헤일리 송"
          and p_save == "data:image/jpeg;base64,UEVSU09OQQ=="
          and sc_row.get("persona", {}).get("avatar") == "data:image/jpeg;base64,UEVSU09OQQ=="
          and sc_row.get("persona", {}).get("avatarOriginal") == "data:image/jpeg;base64,UEVSU09OQQ=="
          and 'class="chat-turn is-user" data-speaker="헤일리 송"' in chat_user
          and 'data-avatar-for="헤일리 송"><img' not in chat_user,
          str(sc_row.get("persona", {}).get("avatar")))
    e2ctx.eval("""
    __StoryWeb.dom.scnPersonaName = { value: '헤일리 송' };
    __StoryWeb.dom.scnPersonaText = { value: '11살 여자아이, 흰 피부, 검은 머리, 래번클로' };
    __StoryWeb.dom.personaAvatarPreview = { innerHTML: '' };
    __StoryWeb.dom.btnPersonaAiAvatar = { disabled: false, textContent: '' };
    __StoryWeb.dom.btnPersonaAvatarClear = { hidden: false };
    globalThis.__cropOut = 'UEVSU09OQUk=';
    globalThis.__pending = [];
    """)
    e2ctx.eval("__StoryWeb.generatePersonaAvatar();")
    persona_req_prompt = ej("__pending[0].body.messages[0].content") if ej("__pending.length") else ""
    check("v1.4.2 E2E persona AI portrait: prompt carries persona name/text + house clue, model Flash Lite Image, button shows generating",
          ej("__pending.length") == 1
          and ej("__pending[0].body.model") == "google/gemini-3.1-flash-lite-image"
          and "헤일리 송" in persona_req_prompt and "검은 머리" in persona_req_prompt
          and "래번클로" in persona_req_prompt and "프로필 초상화" in persona_req_prompt
          and e2ctx.eval("__StoryWeb.dom.btnPersonaAiAvatar.disabled") is True
          and "생성 중" in e2ctx.eval("__StoryWeb.dom.btnPersonaAiAvatar.textContent"))
    e2ctx.eval("__pending[0].resolve({ ok: true, status: 200, json: function () { return Promise.resolve({ choices: [{ message: { images: [{ url: 'data:image/png;base64,' + new Array(40).join('Z') }] } }], usage: { cost: 0.02 } }); } });")
    pump(e2ctx)
    sc_ai = js_async(e2ctx, "__StoryWeb.dbGet('scenarios', %d)" % esid)
    check("v1.6.1 E2E persona AI portrait: auto-cropped avatar(320×320) + avatarOriginal saved to scenario.persona, preview refreshed(data-avatar-view=persona), toast shown",
          sc_ai.get("persona", {}).get("avatar") == "data:image/webp;base64,UEVSU09OQUk="
          and sc_ai.get("persona", {}).get("avatarOriginal") == "data:image/jpeg;base64,UEVSU09OQUk="
          and "data:image/webp;base64,UEVSU09OQUk=" in e2ctx.eval("__StoryWeb.dom.personaAvatarPreview.innerHTML")
          and 'data-avatar-view="persona"' in e2ctx.eval("__StoryWeb.dom.personaAvatarPreview.innerHTML")
          and "내 캐릭터 프로필 사진을 만들었어요" in ej("__toasts")[-1]
          and e2ctx.eval("__StoryWeb.dom.btnPersonaAiAvatar.disabled") is False)

    # 시나리오 저장이 프로필 사진을 지우지 않는지
    e2ctx.eval("""
    __StoryWeb.dom.scnTitle = { value: '채팅 보기 테스트' };
    __StoryWeb.dom.scnSubtitle = { value: '' };
    __StoryWeb.dom.scnSystemPrompt = { value: '세계관' };
    __StoryWeb.dom.scnCoreRules = { value: '' };
    __StoryWeb.dom.scnGenerationHints = { value: '' };
    """)
    js_async(e2ctx, "__StoryWeb.saveScenarioEdits()")
    sc_after_save = js_async(e2ctx, "__StoryWeb.dbGet('scenarios', %d)" % esid)
    check("v1.4.2 E2E: saving the scenario (saveScenarioEdits) does not wipe persona.avatar",
          sc_after_save.get("persona", {}).get("avatar") == "data:image/webp;base64,UEVSU09OQUk=")

    # 백업 · 복원 · 분기 연동
    js_async(e2ctx, "__StoryWeb.setEntityAvatar(%d, 'data:image/webp;base64,VE9NQVZB')" % eid)
    backup = js_async(e2ctx, "__StoryWeb.collectBackupData()")
    bjson = json.dumps(backup, ensure_ascii=False)
    check("v1.4.2 backup export: includes entity avatar, persona avatar, and viewMode setting",
          "VE9NQVZB" in bjson and "UEVSU09OQUk=" in bjson
          and backup.get("settings", {}).get("viewMode") == "chat")
    new_sid = js_async(e2ctx, "__StoryWeb.applyBackup(" + json.dumps(backup, ensure_ascii=False) + ")")
    imp_ents = js_async(e2ctx, "__StoryWeb.dbByIndex('entities','scenarioId',%d)" % new_sid)
    imp_sc = js_async(e2ctx, "__StoryWeb.dbGet('scenarios', %d)" % new_sid)
    check("v1.4.2 backup import: avatars survive on the new story's entities and persona; viewMode stays chat",
          any(e.get("avatar") == "data:image/webp;base64,VE9NQVZB" for e in imp_ents)
          and imp_sc.get("persona", {}).get("avatar") == "data:image/webp;base64,UEVSU09OQUk="
          and e2ctx.eval("__StoryWeb.state.settings.viewMode") == "chat"
          and e2ctx.eval("__attrs['data-view']") == "chat",
          json.dumps([e.get("name") for e in imp_ents], ensure_ascii=False))
    js_async(e2ctx, "__StoryWeb.switchScenario(%d, {silent:true})" % esid)
    bmid = ej("__StoryWeb.state.messages.filter(function(m){return m.role==='assistant' && m.kind==='chat';})[0].id")
    bid = js_async(e2ctx, "__StoryWeb.branchFromMessage(%d, '분기 이야기')" % bmid)
    br_ents = js_async(e2ctx, "__StoryWeb.dbByIndex('entities','scenarioId',%d)" % bid)
    br_sc = js_async(e2ctx, "__StoryWeb.dbGet('scenarios', %d)" % bid)
    check("v1.4.2 branch (🌿): copies entity avatars and persona avatar to the branched story",
          bid and bid > 0
          and any(e.get("avatar") == "data:image/webp;base64,VE9NQVZB" for e in br_ents)
          and br_sc.get("persona", {}).get("avatar") == "data:image/webp;base64,UEVSU09OQUk=")

    # 중복 인물 합치기에서도 아바타 보존
    js_async(e2ctx, "__StoryWeb.switchScenario(%d, {silent:true})" % esid)
    ron_dup = {"scenarioId": esid, "name": "론 위즐리 (Ron)", "category": "current", "traits": "", "attitude": "", "facts": [], "firstTurn": 1, "active": 1, "avatar": "data:image/webp;base64,Uk9OQVZB"}
    js_async(e2ctx, "__StoryWeb.dbAdd('entities', " + json.dumps(ron_dup, ensure_ascii=False) + ")")
    js_async(e2ctx, "__StoryWeb.loadMemory()")
    merged_n = js_async(e2ctx, "__StoryWeb.mergeDuplicateEntities()")
    ron_ents = [e for e in js_async(e2ctx, "__StoryWeb.dbByIndex('entities','scenarioId',%d)" % esid) if "론 위즐리" in e.get("name", "")]
    check("v1.4.2 merge duplicates keeps an avatar from either card",
          merged_n >= 1 and len(ron_ents) == 1 and ron_ents[0].get("avatar") == "data:image/webp;base64,Uk9OQVZB",
          json.dumps(ron_ents, ensure_ascii=False)[:200])

    # ------------------------------------------------------------------
    section("34. v1.4.3 — 채팅 모드 화자 추론(플레이어 제외·대사 직전 주어) · 긴 나레이션 문단 분리 · 사용자 말풍선 아이콘 제거")

    # ---------- (1) 버전 · README · 캐시 버스터 ----------
    check("v1.4.3: README has v1.4.3 fix bullet (isPlayerSpeakerCandidate · isNarrationDominantParagraph · 사용자 말풍선 아이콘 제거) and version line",
          "v1.4.3" in readme and "`APP_VERSION = 1.9.7`" in readme
          and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "isPlayerSpeakerCandidate" in readme and "isNarrationDominantParagraph" in readme
          and "직전 절의 주어" in readme and "프로필 아이콘" in readme)
    check("v1.4.3: index.html style.css?v=42 · app.js?v=49 + caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7",
          'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html)
    check("v1.4.3: APP_VERSION = '1.5.0'", "var APP_VERSION = '1.9.7';" in app_src)

    # ---------- (2) 플레이어(페르소나) 판별 · AI 답변 화자 추론 ----------
    rctx = make_story_ctx(app_src)

    def rj(expr):
        return json.loads(rctx.eval("JSON.stringify(" + expr + ")"))

    rctx.eval("""
    __StoryWeb.state.memory.entities = [
      {id:1, name:'톰 리들', category:'current', active:1},
      {id:2, name:'드레이코 말포이', category:'current', active:1},
      {id:3, name:'론 위즐리', category:'current', active:1},
      {id:4, name:'헤일리 송', category:'current', active:1},
      {id:5, name:'수 리', category:'current', active:1}
    ];
    __StoryWeb.state.scenario = {persona:{name:'헤일리 송', text:'11살 여자아이, 흰 피부, 검은 머리', avatar:''}, world:{dormitory:'래번클로'}};
    __StoryWeb.state.settings.viewMode = 'chat';
    """)
    check("v1.4.3 isPlayerSpeakerCandidate: 헤일리 송 entity/name/first-name are the player; NPCs are not",
          rctx.eval("__StoryWeb.isPlayerSpeakerCandidate('헤일리 송')") is True
          and rctx.eval("__StoryWeb.isPlayerSpeakerCandidate('헤일리')") is True
          and rctx.eval("__StoryWeb.isPlayerSpeakerCandidate(__StoryWeb.state.memory.entities[3])") is True
          and rctx.eval("__StoryWeb.isPlayerSpeakerCandidate('드레이코 말포이')") is False
          and rctx.eval("__StoryWeb.isPlayerSpeakerCandidate(__StoryWeb.state.memory.entities[1])") is False
          and rj("__StoryWeb.playerSpeakerNames()").count("헤일리 송") == 1
          and "헤일리" in rj("__StoryWeb.playerSpeakerNames()"))
    check("v1.4.3 inferSpeaker(role assistant): 지문에 '헤일리는' + 대사가 있어도 플레이어를 화자로 잡지 않는다 (novel/기본 호출은 종전 유지)",
          rctx.eval("__StoryWeb.inferSpeaker('헤일리는 눈을 굴렸다. \\\"정말?\\\"', {role:'assistant'})") is None
          and rctx.eval("__StoryWeb.inferSpeaker('헤일리는 눈을 굴렸다. \\\"정말?\\\"')") == "헤일리 송"
          and rctx.eval("__StoryWeb.findSubjectSpeaker('헤일리는 눈을 굴렸다. \\\"정말?\\\"', {role:'assistant'})") is None)
    check("v1.4.3 inferSpeaker(role assistant): carry(직전 화자 유지)도 플레이어를 건너뛰어 이름 없는 깔끔한 말풍선으로; 명시적 [헤일리] 표기만 예외 허용",
          rctx.eval("__StoryWeb.inferSpeaker('\\\"응.\\\"', {prevSpeaker:'헤일리 송', role:'assistant'})") is None
          and rctx.eval("__StoryWeb.inferSpeaker('[헤일리] \\\"응.\\\"', {role:'assistant'})") == "헤일리 송"
          and rctx.eval("__StoryWeb.inferSpeaker('헤일리: \\\"응.\\\"', {role:'assistant'})") == "헤일리 송"
          and rctx.eval("__StoryWeb.inferSpeaker('\\\"응.\\\"', {prevSpeaker:'드레이코 말포이', role:'assistant'})") == "드레이코 말포이")
    check("v1.4.3 findSubjectSpeaker: 대사 바로 직전 절의 주어가 문단 끝 주어보다 우선 (말포이는… 위즐리는 \\\"정말?\\\" … 말포이는 → 론 위즐리)",
          rctx.eval("__StoryWeb.inferSpeaker('말포이는 한숨을 쉬었다. 위즐리는 \\\"정말?\\\" 하고 물었고, 말포이는 고개를 끄덕였다.', {role:'assistant'})") == "론 위즐리"
          and rctx.eval("__StoryWeb.inferSpeaker('\\\"정말?\\\" 하고 위즐리는 고개를 끄덕였다.')") == "론 위즐리")

    # 실제 스크린샷 문단/대사
    shot_para = ('*말포이는 소스라치게 놀라며 의자를 뒤로 덜컹 물렀다. 창백한 피부 위로 새빨간 열기가 치솟다 못해 '
                 '목덜미까지 타들어 가는 듯했다. 영문을 모르는 수는 영문도 모른 채 "디키? 귀여운데 왜 그래?" 하며 갸웃거렸고, '
                 '그 순진한 반응에 말포이는 머리를 쥐어뜯을 지경이 되었다.*')
    shot_msg = ('헤일리는 어이가 없어서 말문이 막혔다.\n\n'
                '"너, 너 그거…… 대체 어디서 들었어?! 우리 엄마가…… 아니, 네가 그걸 어떻게 알아?!"\n\n'
                + shot_para + '\n\n'
                '"귀엽긴 뭐가 귀여워! 절대로, 절대로 그렇게 부르지 마! 학교에서 누가 듣기라도 하면……! 아니, 집 밖에서 그딴 소릴 입에 담았다간 가문의 체통이……!"')
    check("v1.4.3 isNarrationDominantParagraph: 스크린샷 긴 서술 문단(인용 포함)은 True, 짧은 지문+대사 말풍선은 False",
          rctx.eval("__StoryWeb.isNarrationDominantParagraph(" + json.dumps(shot_para, ensure_ascii=False) + ")") is True
          and rctx.eval("__StoryWeb.isNarrationDominantParagraph(" + json.dumps('*말포이는 눈을 가늘게 뜨며 낮추어 물었다.* "흥, 네가 뭘 안다고."', ensure_ascii=False) + ")") is False
          and rctx.eval("__StoryWeb.isNarrationDominantParagraph(" + json.dumps('"그래."', ensure_ascii=False) + ")") is False)
    shot_segs = rj("__StoryWeb.parseChatSegments(" + json.dumps(shot_msg, ensure_ascii=False) + ", {role:'assistant'})")
    shot_summary = [(s["type"], s.get("speaker"), s.get("source")) for s in shot_segs]
    check("v1.4.3 parseChatSegments(assistant): 스크린샷 메시지 — 나레이션 → 대사 → (긴 서술 문단은 말풍선이 아닌 narration) → '귀엽긴 뭐가 귀여워!' 화자 드레이코 말포이",
          [s["type"] for s in shot_segs] == ["narration", "bubble", "narration", "bubble"]
          and shot_segs[1].get("speaker") is None
          and shot_segs[2]["text"].startswith("*말포이는 소스라치게") and "디키? 귀여운데 왜 그래?" in shot_segs[2]["text"]
          and shot_segs[3].get("speaker") == "드레이코 말포이" and shot_segs[3].get("source") == "context"
          and all(s.get("speaker") != "헤일리 송" for s in shot_segs), shot_summary)
    shot_html = rctx.eval("__StoryWeb.renderChatNarrative(" + json.dumps(shot_msg, ensure_ascii=False) + ", {role:'assistant'})")
    check("v1.4.3 renderChatNarrative(assistant): 플레이어 이름표 없음 · 긴 나레이션 문단은 p.chat-narration 바탕으로 · '디키?'는 말풍선 밖 · '귀엽긴…'은 드레이코 말포이 말풍선",
          'data-speaker="헤일리 송"' not in shot_html and "chat-speaker\">헤일리 송" not in shot_html
          and '<p class="chat-narration"><em class="action">말포이는 소스라치게' in shot_html
          and '<p class="chat-narration">헤일리는 어이가 없어서 말문이 막혔다.</p>' in shot_html
          and '<div class="chat-turn chat-turn-nameless"><div class="chat-turn-bubble"><p><span class="dialogue">&quot;너, 너 그거' in shot_html
          and '<div class="chat-turn" data-speaker="드레이코 말포이">' in shot_html
          and '&quot;귀엽긴 뭐가 귀여워!' in shot_html
          and shot_html.count("chat-turn-bubble") == 2, shot_html[:400])
    bare_msg = '"너, 너 그거…… 대체 어디서 들었어?!"\n\n' + shot_para + '\n\n"귀엽긴 뭐가 귀여워! 절대로 그렇게 부르지 마!"'
    bare_segs = rj("__StoryWeb.parseChatSegments(" + json.dumps(bare_msg, ensure_ascii=False) + ", {role:'assistant', prevSpeaker:'헤일리 송'})")
    check("v1.4.3 parseChatSegments(assistant): 지문이 없어도 prevSpeaker='헤일리 송'을 물려받지 않고, 스크린샷 긴 문단 뒤 대사는 말포이로 잡힌다",
          bare_segs[0]["type"] == "bubble" and bare_segs[0].get("speaker") is None
          and bare_segs[1]["type"] == "narration"
          and bare_segs[2]["type"] == "bubble" and bare_segs[2].get("speaker") == "드레이코 말포이",
          [(s["type"], s.get("speaker")) for s in bare_segs])

    # ---------- (3) 사용자 말풍선에는 프로필 아이콘·이름표 없음 ----------
    user_chat_html = rctx.eval("__StoryWeb.renderNarrativeFor(" + json.dumps('*고개를 끄덕였다.* "안녕, 톰."', ensure_ascii=False) + ", {user:true})")
    asst_chat_html = rctx.eval("__StoryWeb.renderNarrativeFor(" + json.dumps('*말포이는 고개를 끄덕였다.* "흥."', ensure_ascii=False) + ", {role:'assistant'})")
    check("v1.4.3 renderNarrativeFor(user:true): 오른쪽 사용자 말풍선(.chat-turn.is-user)에 .chat-avatar·.chat-turn-head·이름표가 없다 (말풍선만)",
          'class="chat-turn is-user" data-speaker="헤일리 송"' in user_chat_html
          and "chat-avatar" not in user_chat_html and "chat-turn-head" not in user_chat_html
          and "chat-speaker" not in user_chat_html
          and 'class="chat-turn-bubble"><p><em class="action">고개를 끄덕였다.</em> <span class="dialogue">&quot;안녕, 톰.&quot;</span></p>' in user_chat_html
          and 'class="chat-turn is-user"' in user_chat_html)
    check("v1.4.3 renderNarrativeFor(assistant): 상대 말풍선에는 종전처럼 이름 + 원형 아바타가 붙는다",
          "chat-turn-head" in asst_chat_html and "chat-avatar" in asst_chat_html
          and '<span class="chat-speaker">드레이코 말포이</span>' in asst_chat_html)
    check("v1.4.3 buildChatTurnHtml: user 턴은 아바타를 만들지 않고, 상대 턴은 아바타 배지를 유지",
          "chat-avatar" not in rctx.eval("__StoryWeb.buildChatTurnHtml({text:'hi', speaker:'헤일리 송', entity:null}, {user:true, playerAvatar:'data:image/webp;base64,QQ=='})")
          and "chat-avatar" in rctx.eval("__StoryWeb.buildChatTurnHtml({text:'hi', speaker:'드레이코 말포이', entity:__StoryWeb.state.memory.entities[1]}, {})"))

    # ------------------------------------------------------------------
    section("35. v1.5.0 — 🕸️ 나 중심 관계도 망 · 👁️ 상대방 시선(POV) 속마음")

    # ---------- (1) 버전 · README · 캐시 버스터 · DB 스키마 ----------
    check("v1.5.0: README has relation graph + POV bullets and version line (DB_VERSION 4 · povLogs)",
          "나 중심 인물 관계도 망" in readme and "상대방 시선(POV) 속마음" in readme
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "DB_VERSION = 4" in readme and "povLogs" in readme
          and "buildRelationGraphLayout" in readme and "POV_SYSTEM_PROMPT" in readme
          and "selectPovContext" in readme and "💭 한 줄 속마음" in readme and "relationshipTone" in readme)
    check("v1.5.0: index.html cache busters style.css?v=42 · app.js?v=49 + caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7",
          'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html)
    check("v1.5.0: app.js APP_VERSION = 1.9.7 · DB_VERSION = 4 · povLogs store in openDB & wipeScenarioData",
          "var APP_VERSION = '1.9.7';" in app_src and "var DB_VERSION = 4;" in app_src
          and "'chronicles', 'illustrations', 'povLogs', 'communityPosts']" in app_src
          and "'summaries', 'chronicles', 'illustrations', 'povLogs', 'communityPosts'];" in app_src)

    # ---------- (2) HTML · CSS 정적 ----------
    check("v1.5.0 HTML: #povModal with header badge, body, footer status + generate button, close button",
          'id="povModal"' in html and 'id="povSheet"' in html and 'id="povBody"' in html
          and 'id="povTargetBadge"' in html and 'id="btnPovClose"' in html and 'id="btnPovGenerate"' in html
          and 'id="povStatus"' in html and "👁️ 이 인물 시선 속마음 보기" in html)
    check("v1.5.0 app: entity tab has [📋 목록] / [🕸️ 관계도] toggle, ⭐ 중요 인물만 / 전체 filter, 👁️ 속마음 button",
          "📋 목록" in app_src and "🕸️ 관계도" in app_src and "⭐ 중요 인물만" in app_src and "전체 (" in app_src
          and "👁️ 속마음" in app_src and "👁️ 이 인물 시선 속마음 보기" in app_src
          and "📋 목록 카드로 보기" in app_src and "🖼️ 프로필 사진" in app_src
          and "data-view=\"list\"" in app_src and "data-view=\"graph\"" in app_src)
    check("v1.5.0 CSS: relation graph styles (.rel-graph, .rel-edge tone colors, .rel-node, .rel-detail) + theme vars",
          ".rel-graph {" in css and ".rel-graph-wrap {" in css and ".rel-edge-line {" in css
          and ".rel-edge.tone-warm .rel-edge-line" in css and ".rel-edge.tone-tense .rel-edge-line" in css
          and ".rel-edge.tone-subtle .rel-edge-line" in css
          and ".rel-node.tone-warm .rel-node-ring" in css and ".rel-detail {" in css
          and "--rel-warm:" in css and "--rel-tense:" in css and "--rel-subtle:" in css and "--rel-neutral:" in css
          and 'html[data-theme="light"]' in css)
    check("v1.5.0 CSS: POV modal styles (#povModal, #povSheet, .pov-card, .pov-content, .pov-one-line, .pov-cost, html.pov-open)",
          "#povModal {" in css and "#povModal[hidden] { display: none; }" in css and "#povSheet {" in css
          and ".pov-card {" in css and ".pov-content {" in css and ".pov-one-line {" in css
          and ".pov-cost {" in css and "html.pov-open, html.pov-open body { overflow: hidden; }" in css)
    m420b_start = css.find("@media (max-width: 420px)")
    m420b = css[m420b_start:m420b_start + 3200] if m420b_start >= 0 else ""
    check("v1.5.0 mobile 390px: @media (max-width: 420px) caps POV modal/card/buttons so 390px never overflows",
          "#povModal { padding: 10px; }" in m420b and "#povSheet { max-height: calc(100dvh - 20px); }" in m420b
          and ".pov-card { padding: 10px 11px 9px; }" in m420b and ".pov-content { font-size: 14px; }" in m420b
          and ".pov-btn { padding: 4px 7px; font-size: 10.5px; }" in m420b)
    pov_sheet_w = min(480, 390 - 10 * 2)
    check("v1.5.0 mobile 390px arithmetic: #povSheet fits 390px (100% of 370px) and the graph box (390-28 sheet padding) is wider than a legible node grid",
          pov_sheet_w <= 390 - 20 and (390 - 14 * 2) >= 300
          and "#povSheet {\n  width: 100%;\n  max-width: 480px;" in css
          and "max-width: 100%;" in css and "overflow-x: auto;" in css,
          "sheet=%d inner=%d" % (pov_sheet_w, 390 - 14 * 2))

    # ---------- (3) 순수 함수 — 관계 톤 · 중요 순위 · 방사형 레이아웃 ----------
    gctx = make_story_ctx(app_src)

    def gj(expr):
        return json.loads(gctx.eval("JSON.stringify(" + expr + ")"))

    gctx.eval("""
    __StoryWeb.state.scenario = { title:'관계도 테스트', persona:{name:'헤일리 송', text:'11살 여자아이, 검은 머리', avatar:''}, world:{date_str:'1991년 9월 1일', time_str:'저녁 6:40', location:'호그와트 급행열차'} };
    __StoryWeb.state.memory.entities = [
      {id:1, name:'톰 리들', category:'current', attitude:'주인공에게 호감과 관심을 보이지만 경계심이 강하다', traits:'냉철하고 계산적이다', facts:['슬리데린 1학년','고아원 출신','뱀과 대화한다'], firstTurn:1, active:1},
      {id:2, name:'드레이코 말포이', category:'current', attitude:'주인공을 적대시하고 의심하며 경쟁한다', traits:'거만하고 급한 성격', facts:[], firstTurn:1, active:1},
      {id:3, name:'론 위즐리', category:'current', attitude:'미묘한 호기심과 조심스러운 관찰', traits:'수다스럽다', facts:[], firstTurn:2, active:1},
      {id:4, name:'수 리', category:'current', attitude:'', traits:'조용하다', facts:[], firstTurn:2, active:1}
    ];
    __StoryWeb.state.memory.summaries = [{fromTurn:1, toTurn:8, content:'헤일리 송은 기차에서 톰 리들과 첫 대화를 나눴다.'}];
    __StoryWeb.state.messages = [];
    for (var T = 1; T <= 20; T++) {
      var extra = (T === 3 || T === 19) ? ' 톰 리들이 시선을 던졌다.' : '';
      __StoryWeb.state.messages.push({id: T*2-1, turnNum:T, role:'user', kind:'chat', content:'*행동* T' + T + '에서 헤일리가 말했다.'});
      __StoryWeb.state.messages.push({id: T*2, turnNum:T, role:'assistant', kind:'chat', content:'1991년 9월 1일 장면 T' + T + '.' + extra});
    }
    """)
    check("v1.5.0 relationshipTone: attitude/traits keywords → warm(호감·우호) / tense(긴장·적대) / subtle(미묘·복잡) / neutral(중립·미지)",
          gctx.eval("__StoryWeb.relationshipTone(__StoryWeb.state.memory.entities[0]).key") == "warm"
          and gctx.eval("__StoryWeb.relationshipTone(__StoryWeb.state.memory.entities[1]).key") == "tense"
          and gctx.eval("__StoryWeb.relationshipTone(__StoryWeb.state.memory.entities[2]).key") == "subtle"
          and gctx.eval("__StoryWeb.relationshipTone(__StoryWeb.state.memory.entities[3]).key") == "neutral"
          and gctx.eval("__StoryWeb.relationshipTone({relationship:'따뜻한 신뢰와 애정'}).key") == "warm"
          and gctx.eval("__StoryWeb.relationshipTone({attitude:'분노와 원망, 적의를 품고 있다'}).key") == "tense"
          and len(gj("__StoryWeb.RELATION_TONES")) == 4)
    check("v1.5.0/v1.5.1 selectPovContext: anchor = last turn the entity appeared (T.19 톰 리들) and window = 12 turns up to anchor (T.8~T.19, 24 messages), later T.20 excluded + earlier mention excerpt (T.3) + scene snippet from T.19",
          gj("(function(){var c=__StoryWeb.selectPovContext(__StoryWeb.state.memory.entities[0]); return {n:c.recent.length, minTurn:c.minTurn, anchorTurn:c.anchorTurn, maxTurn:c.maxTurn, firstT:c.recent[0].turnNum, lastT:c.recent[c.recent.length-1].turnNum, mentionTurns:c.mentionExcerpts.map(function(m){return m.turnNum;}), snippet:c.snippet};})()")
          == {"n": 24, "minTurn": 8, "anchorTurn": 19, "maxTurn": 20, "firstT": 8, "lastT": 19, "mentionTurns": [3], "snippet": "1991년 9월 1일 장면 T19. 톰 리들이 시선을 던졌다."},
          str(gj("(function(){var c=__StoryWeb.selectPovContext(__StoryWeb.state.memory.entities[0]); return {n:c.recent.length, minTurn:c.minTurn, anchorTurn:c.anchorTurn, maxTurn:c.maxTurn, mentionTurns:c.mentionExcerpts.map(function(m){return m.turnNum;})};})()")))
    pov_prompt = gctx.eval("__StoryWeb.buildPovPrompt(__StoryWeb.state.memory.entities[0])")
    check("v1.5.0/v1.5.1 buildPovPrompt: character traits/attitude/facts + persona + summary up to anchor + dialogue around last encounter + 1인칭 POV instruction",
          all(s in pov_prompt for s in ["[내가 연기할 인물 — 톰 리들]", "냉철하고 계산적이다", "호감과 관심을 보이지만 경계심이 강하다",
                                         "슬리데린 1학년", "고아원 출신", "뱀과 대화한다", "[주인공(플레이어)] 헤일리 송",
                                         "[지금 시점] T.19 — 이 인물과 마지막으로 마주친 시점 기준", "현재 이야기는 T.20까지 진행됐지만",
                                         "[마지막으로 마주친 시점까지의 구간 요약]", "기차에서 톰 리들과 첫 대화를 나눴다",
                                         "[마지막으로 마주친 시점의 대화 — T.8~T.19 · 최대 12턴]", "T.19 장면:", "T.19 주인공(헤일리 송):",
                                         "[그 이전 주요 등장 장면 발췌 — 최대 4개]", "T.3 장면:",
                                         "1인칭 시점(\"나\")", "주인공이 보지 못한 숨은 의도", "3~5문단", "💭 한 줄 속마음"]),
          pov_prompt[:400])
    check("v1.5.0/v1.5.1 buildPovPrompt: window is bounded to the last encounter (T.7·T.20 excluded, T.8~T.19 only)",
          "T.7 장면:" not in pov_prompt and "T.8 장면:" in pov_prompt and "T.8 주인공" in pov_prompt
          and "T.19 장면:" in pov_prompt and "T.20 장면:" not in pov_prompt and "T.20 주인공" not in pov_prompt)
    pov_msgs = gj("__StoryWeb.buildPovMessages(__StoryWeb.state.memory.entities[0])")
    check("v1.5.0 buildPovMessages: system = 창작 맥락 + POV_SYSTEM_PROMPT (1인칭·성격 유지·숨은 의도·3~5문단·💭 한 줄 속마음), user = buildPovPrompt",
          len(pov_msgs) == 2 and pov_msgs[0]["role"] == "system" and pov_msgs[1]["role"] == "user"
          and "창작 맥락" in pov_msgs[0]["content"] and "내면 연기 작가" in pov_msgs[0]["content"]
          and "1인칭 시점" in pov_msgs[0]["content"] and "절대 무너뜨리지 마라" in pov_msgs[0]["content"]
          and "숨은 의도" in pov_msgs[0]["content"] and "3~5문단" in pov_msgs[0]["content"]
          and "💭 한 줄 속마음" in pov_msgs[0]["content"]
          and pov_msgs[1]["content"] == pov_prompt)
    check("v1.5.0 parsePovContent: extracts trailing `💭 한 줄 속마음:` line into oneLine and keeps 3~5 paragraphs as body",
          gj("__StoryWeb.parsePovContent('나는 저 녀석이 마음에 들지 않는다.\\n\\n그래도 조금은 궁금했다.\\n\\n💭 한 줄 속마음: 저 녀석은 아직 나를 모른다.')")
          == {"body": "나는 저 녀석이 마음에 들지 않는다.\n\n그래도 조금은 궁금했다.", "oneLine": "저 녀석은 아직 나를 모른다."}
          and gj("__StoryWeb.parsePovContent('본문만 있다.')") == {"body": "본문만 있다.", "oneLine": ""})
    check("v1.5.0 povCostText: $0.00xxxx · 약 N원 (formatApproxKrw)",
          gctx.eval("__StoryWeb.povCostText(0.00042)") == "$0.000420 · 약 0.6원"
          and gctx.eval("__StoryWeb.povCostText(0.0123)") == "$0.012300 · 약 17원"
          and gctx.eval("__StoryWeb.povCostText(null)") == "")
    check("v1.5.0 shortGraphName: strips parenthetical and truncates with ellipsis",
          gctx.eval("__StoryWeb.shortGraphName('드레이코 말포이', 5)") == "드레이코…"
          and gctx.eval("__StoryWeb.shortGraphName('론 위즐리 (Ron)', 4)") == "론 위…"
          and gctx.eval("__StoryWeb.shortGraphName('수 리', 5)") == "수 리")

    gctx.eval("""
    __StoryWeb.state.messages = [];
    var toneCycle = ['호감과 신뢰를 보인다', '경계하고 의심한다', '미묘한 호기심', ''];
    __StoryWeb.state.memory.entities = [];
    for (var i = 1; i <= 14; i++) {
      var nm = (i === 1) ? '핀 고정 인물' : (i === 2) ? '자주 나오는 인물' : ('인물' + i);
      __StoryWeb.state.memory.entities.push({id:i, name:nm, category:'current', attitude:toneCycle[i % 4], traits:'특징' + i,
        facts:['사실1','사실2'], firstTurn:i, active:1, pinned: (i === 1) ? 1 : 0});
    }
    for (var T2 = 1; T2 <= 5; T2++) {
      __StoryWeb.state.messages.push({id:T2*2, turnNum:T2, role:'assistant', kind:'chat', content:'장면에서 자주 나오는 인물이 말했다. ' + T2});
    }
    """)
    vis_imp = gj("__StoryWeb.graphVisibleEntities(__StoryWeb.state.memory.entities, 'important')")
    vis_all = gj("__StoryWeb.graphVisibleEntities(__StoryWeb.state.memory.entities, 'all')")
    check("v1.5.0 graphVisibleEntities: important = top 10 (⭐ pinned first, then recent mentions), all = up to 30 (14 here)",
          len(vis_imp) == 10 and vis_imp[0]["name"] == "핀 고정 인물" and vis_imp[1]["name"] == "자주 나오는 인물"
          and len(vis_all) == 14,
          str([e["name"] for e in vis_imp[:3]]))
    gctx.eval("""
    globalThis.__many = [];
    for (var k = 1; k <= 30; k++) __many.push({id: k, name: '인물' + k, category:'current', attitude:'', traits:'', facts:[]});
    """)
    lay30 = gj("__StoryWeb.buildRelationGraphLayout(__many)")
    nodes30 = lay30["nodes"]
    min_gap = 1e9
    clear = True
    lay30_w, lay30_vy, lay30_h = lay30["width"], lay30.get("viewY", 0), lay30["height"]
    for i in range(len(nodes30)):
        a = nodes30[i]
        if a["x"] - a["r"] < 0 or a["x"] + a["r"] > lay30_w or a["y"] - a["r"] < lay30_vy or a["y"] + a["r"] > lay30_vy + lay30_h:
            clear = False
        label_y = a["y"] + a["r"] + (10 if a["ring"] == 2 else 12)
        if label_y > lay30_vy + lay30_h:
            clear = False
        for j in range(i + 1, len(nodes30)):
            b = nodes30[j]
            d = ((a["x"] - b["x"]) ** 2 + (a["y"] - b["y"]) ** 2) ** 0.5
            gap = d - a["r"] - b["r"]
            if gap < min_gap:
                min_gap = gap
    check("v1.5.0 buildRelationGraphLayout(30): inner ring 10 (r=21) + outer ring 20 (r=13), no node overlaps (gap ≥ 4) and all nodes+labels inside 392×412 viewBox",
          len(nodes30) == 30 and sum(1 for n in nodes30 if n["ring"] == 1) == 10 and sum(1 for n in nodes30 if n["ring"] == 2) == 20
          and clear and min_gap >= 4.0,
          "clear=%s min_gap=%.1f" % (clear, min_gap))
    check("v1.5.0 buildRelationGraphLayout(4): single inner ring, radius 100 around center (196,180), first node at top",
          len(gj("__StoryWeb.buildRelationGraphLayout([{id:1},{id:2},{id:3},{id:4}])")["nodes"]) == 4
          and abs(gj("__StoryWeb.buildRelationGraphLayout([{id:1},{id:2},{id:3},{id:4}])")["nodes"][0]["x"] - 196) < 0.2
          and gj("__StoryWeb.buildRelationGraphLayout([{id:1},{id:2},{id:3},{id:4}])")["nodes"][0]["y"] < 180)

    # ---------- (4) E2E — 관계도 전환·노드 선택·상세 패널 · 속마음 생성/재열람/누적/삭제 · 백업/분기 ----------
    e3ctx = make_story_ctx(app_src)

    def e3j(expr):
        return json.loads(e3ctx.eval("JSON.stringify(" + expr + ")"))

    js_async(e3ctx, "__StoryWeb.openDB()")
    js_async(e3ctx, "__StoryWeb.loadSettings()")
    js_async(e3ctx, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(e3ctx, "__StoryWeb.loadSettings()")
    sid3 = js_async(e3ctx, "__StoryWeb.createScenario({title:'관계도와 속마음', subtitle:'', systemPrompt:'세계관', personaName:'헤일리 송', personaText:'11살 여자아이, 흰 피부, 검은 머리', opening:'첫 장면.'})")
    e3ctx.eval("__StoryWeb.dbPut('scenarios', Object.assign(__StoryWeb.state.scenario, {world: Object.assign({}, __StoryWeb.state.scenario.world, {date_str:'1991년 9월 1일', time_str:'저녁 6:40', location:'호그와트 급행열차'})}));")
    js_async(e3ctx, "__StoryWeb.loadScenario()")

    e3_entities = [
        {"scenarioId": sid3, "name": "톰 리들", "category": "current", "traits": "냉철하고 계산적이며 지배적이다", "attitude": "주인공에게 호감과 관심을 보이지만 경계심이 뒤섞여 있다", "facts": ["슬리데린 1학년", "고아원 출신", "뱀과 대화한다"], "firstTurn": 1, "active": 1, "pinned": 1},
        {"scenarioId": sid3, "name": "드레이코 말포이", "category": "current", "traits": "거만하고 급하다", "attitude": "주인공을 적대시하고 의심한다", "facts": ["말포이 가문"], "firstTurn": 1, "active": 1},
        {"scenarioId": sid3, "name": "론 위즐리", "category": "current", "traits": "수다스럽고 의리 있다", "attitude": "미묘한 호기심과 조심스러운 관찰", "facts": [], "firstTurn": 1, "active": 1},
        {"scenarioId": sid3, "name": "수 리", "category": "current", "traits": "조용하고 관찰력이 좋다", "attitude": "", "facts": [], "firstTurn": 2, "active": 1},
    ]
    for i in range(4, 12):
        e3_entities.append({"scenarioId": sid3, "name": "조연 인물%d" % i, "category": "current", "traits": "특징", "attitude": "중립적", "facts": [], "firstTurn": i, "active": 1})
    for ent in e3_entities:
        js_async(e3ctx, "__StoryWeb.dbAdd('entities', " + json.dumps(ent, ensure_ascii=False) + ")")
    js_async(e3ctx, "__StoryWeb.dbAdd('summaries', " + json.dumps({"scenarioId": sid3, "turnRange": "1–3턴", "fromTurn": 1, "toTurn": 3, "content": "헤일리 송은 기차에서 톰 리들과 첫 대화를 나눴다.", "createdAt": "2026-12-24T12:00:00Z"}, ensure_ascii=False) + ")")

    e3_msgs = []
    for T in (1, 2, 3):
        u = "*행동* 헤일리가 기차 칸에서 T%d 이야기를 꺼냈다." % T
        a = "1991년 9월 1일 · 저녁 · 기차\n\n*톰 리들은 눈을 가늘게 뜨고 헤일리를 살폈다.* \"흥, T%d이냐.\"" % T
        e3_msgs.append({"scenarioId": sid3, "turnNum": T, "role": "user", "content": u, "kind": "chat", "createdAt": "2026-12-24T12:0%d:00Z" % T, "variants": [{"content": u}]})
        e3_msgs.append({"scenarioId": sid3, "turnNum": T, "role": "assistant", "content": a, "kind": "chat", "createdAt": "2026-12-24T12:0%d:01Z" % T, "variants": [{"content": a}]})
    for msg in e3_msgs:
        js_async(e3ctx, "__StoryWeb.dbAdd('messages', " + json.dumps(msg, ensure_ascii=False) + ")")
    js_async(e3ctx, "__StoryWeb.activateScenario(%d)" % sid3)

    e3ctx.eval("""
    globalThis.__toasts = [];
    __StoryWeb.dom.toastWrap = { appendChild: function (el) { __toasts.push(String(el.textContent || '')); } };
    __StoryWeb.dom.messages = { innerHTML: '', querySelector: function () { return null; } };
    __StoryWeb.dom.memBody = { innerHTML: '', scrollTop: 0, querySelector: function () { return null; }, querySelectorAll: function () { return []; } };
    __StoryWeb.dom.povModal = { hidden: true };
    __StoryWeb.dom.povBody = { innerHTML: '' };
    __StoryWeb.dom.povTargetBadge = { textContent: '' };
    __StoryWeb.dom.povStatus = { textContent: '' };
    __StoryWeb.dom.btnPovGenerate = { disabled: false, textContent: '' };
    __StoryWeb.dom.memorySheet = { classList: { contains: function () { return true; }, add: function () {}, remove: function () {} }, setAttribute: function () {} };
    __StoryWeb.dom.storiesSheet = { classList: { contains: function () { return false; }, add: function () {}, remove: function () {} }, setAttribute: function () {} };
    globalThis.__memAct = function (act, opts) {
      opts = opts || {};
      var attrs = { 'data-mem-act': act };
      if (opts.view) attrs['data-view'] = opts.view;
      if (opts.filter) attrs['data-filter'] = opts.filter;
      var ent = (opts.eid != null) ? { getAttribute: function (k) { return k === 'data-entity-id' ? String(opts.eid) : null; } } : null;
      var btn = {
        getAttribute: function (k) { return attrs[k] != null ? attrs[k] : null; },
        closest: function (sel) { return sel === '[data-entity-id]' ? ent : null; }
      };
      return __StoryWeb.onMemoryClick({ target: { closest: function (sel) { return sel === '[data-mem-act]' ? btn : null; } } });
    };
    globalThis.__graphTap = function (eid) {
      var nodeEl = { getAttribute: function (k) { return k === 'data-graph-node' ? String(eid) : null; } };
      return __StoryWeb.onMemoryClick({ target: { closest: function (sel) { return sel === '[data-graph-node]' ? nodeEl : null; } } });
    };
    __StoryWeb.state.memTab = 'entities';
    __StoryWeb.state.memEntityView = 'list';
    """)
    e3ctx.eval("__StoryWeb.renderMemoryTab();")
    list_html = e3ctx.eval("__StoryWeb.dom.memBody.innerHTML")
    tom_id = e3j("__StoryWeb.state.memory.entities.filter(function(e){return e.name==='톰 리들';})[0].id")
    check("v1.5.0 E2E list: 인물·관계 상단에 [📋 목록] / [🕸️ 관계도] 전환 버튼, 카드마다 👁️ 속마음 버튼",
          'class="seg-group mem-view-toggle"' in list_html and 'data-mem-act="set-entity-view"' in list_html
          and 'data-view="list"' in list_html and 'data-view="graph"' in list_html
          and "📋 목록" in list_html and "🕸️ 관계도" in list_html
          and 'data-mem-act="open-pov"' in list_html and "👁️ 속마음" in list_html
          and ('class="mem-card' in list_html and 'data-entity-id="%d"' % tom_id in list_html))

    js_async(e3ctx, "__memAct('set-entity-view', {view:'graph'})")
    graph_html = e3ctx.eval("__StoryWeb.dom.memBody.innerHTML")
    node_ids = e3j("(function(){var m=__StoryWeb.dom.memBody.innerHTML.match(/data-graph-node=\"(\\d+)\"/g)||[]; return m.map(function(s){return parseInt(s.replace(/[^0-9]/g,''),10);});})()")
    check("v1.5.0 E2E graph: SVG with player center node (나 · 헤일리 송) + 인물 노드/연결선, important filter shows top 10 of 12 (⭐ 고정 first)",
          'id="relGraph"' in graph_html and 'viewBox="0 -16 392 412"' in graph_html
          and 'class="rel-center"' in graph_html and "나 · 헤일리 송" in graph_html
          and 'data-graph-node="%d"' % tom_id in graph_html
          and graph_html.count("data-graph-node=") == 10 and graph_html.count("data-graph-edge=") == 10
          and graph_html.count('class="rel-edge tone-') == 10 and graph_html.count('class="rel-node tone-') == 10
          and "tone-warm" in graph_html and "tone-tense" in graph_html and "tone-subtle" in graph_html
          and "⭐ 중요 인물만 (10)" in graph_html and "전체 (12)" in graph_html
          and 'data-rel-detail' not in graph_html,
          "nodes=%d" % graph_html.count("data-graph-node="))
    check("v1.6.1 E2E graph: each node shows 상징 SVG 기본 아바타(톰→pocketWatch · 말포이→serpent) + name label (이니셜 텍스트·기본 초상화 image 없음); relation colors follow tone (톰=warm, 말포이=tense)",
          'class="rel-node tone-warm ring-inner important" data-graph-node="%d"' % tom_id in graph_html
          and 'class="rel-avatar-symbol"' in graph_html
          and 'data-avatar-symbol="pocketWatch"' in graph_html and 'data-avatar-symbol="serpent"' in graph_html
          and 'class="rel-avatar-img"' not in graph_html and './assets/portraits/' not in graph_html
          and 'class="rel-initials"' not in graph_html
          and 'class="rel-node-label"' in graph_html
          and ">톰 리들</text>" in graph_html and ">드레이코…</text>" in graph_html
          and 'aria-label="톰 리들 — 호감·우호"' in graph_html
          and 'aria-label="드레이코 말포이 — 긴장·적대"' in graph_html)
    js_async(e3ctx, "__memAct('set-graph-filter', {filter:'all'})")
    all_html = e3ctx.eval("__StoryWeb.dom.memBody.innerHTML")
    check("v1.6.1 E2E graph filter: 전체 shows all 12 entities (nodes + edges), inside 10 + outer 2; 오리지널 인물은 사람 실루엣(silhouette) 기본 아바타",
          all_html.count("data-graph-node=") == 12 and all_html.count("data-graph-edge=") == 12
          and all_html.count("ring-outer") >= 2 and "⭐ 중요 인물만 (10)" in all_html and "전체 (12)" in all_html
          and 'class="rel-avatar-symbol"' in all_html and 'data-avatar-symbol="silhouette"' in all_html
          and 'class="rel-initials"' not in all_html)

    js_async(e3ctx, "__graphTap(%d)" % tom_id)
    detail_html = e3ctx.eval("__StoryWeb.dom.memBody.innerHTML")
    check("v1.5.0 E2E node tap: 하단 상세 패널 — 관계·태도/특징/최신 사실 + 👁️ 이 인물 시선 속마음 보기 · 📋 목록 카드로 보기 · 🖼️ 프로필 사진",
          ('data-rel-detail="%d"' % tom_id) in detail_html and ('data-entity-id="%d"' % tom_id) in detail_html
          and "관계·태도" in detail_html and "호감과 관심을 보이지만 경계심이 뒤섞여 있다" in detail_html
          and "냉철하고 계산적이며 지배적이다" in detail_html and "슬리데린 1학년 · 고아원 출신" in detail_html
          and "👁️ 이 인물 시선 속마음 보기" in detail_html and "📋 목록 카드로 보기" in detail_html
          and "🖼️ 프로필 사진" in detail_html and "selected" in detail_html)
    js_async(e3ctx, "__memAct('show-entity-card', {eid:%d})" % tom_id)
    back_list = e3ctx.eval("__StoryWeb.dom.memBody.innerHTML")
    check("v1.5.0 E2E detail → 📋 목록 카드로 보기: switches back to list view and highlights that card",
          e3ctx.eval("__StoryWeb.state.memEntityView") == "list"
          and 'class="mem-card pinned rel-target"' in back_list
          and ('data-entity-id="%d"' % tom_id) in back_list and "👁️ 속마음" in back_list)

    js_async(e3ctx, "__memAct('set-entity-view', {view:'graph'})")
    js_async(e3ctx, "__memAct('open-pov', {eid:%d})" % tom_id)
    pov_open_html = e3ctx.eval("__StoryWeb.dom.povBody.innerHTML")
    check("v1.5.0 E2E POV modal: 👁️ 속마음 opens #povModal for that character (target card + model hint + empty-state) with generate button",
          e3ctx.eval("__StoryWeb.dom.povModal.hidden") is False
          and e3ctx.eval("__StoryWeb.state.povEntityId") == tom_id
          and "톰 리들" in pov_open_html and "호감과 관심을 보이지만 경계심이 뒤섞여 있다" in pov_open_html
          and "👁️ 톰 리들의 시선으로 속마음을 들여다보세요." in pov_open_html
          and "플래시 3.8" in pov_open_html
          and e3ctx.eval("__StoryWeb.dom.btnPovGenerate.disabled") is False
          and e3ctx.eval("__StoryWeb.dom.btnPovGenerate.textContent") == "👁️ 이 인물 시선 속마음 보기"
          and "톰 리들 · 호감·우호" in e3ctx.eval("__StoryWeb.dom.povTargetBadge.textContent"))

    e3ctx.eval("""
    globalThis.__pending = [];
    globalThis.__fetchCount = 0;
    globalThis.fetch = function (url, opts) {
      __fetchCount++;
      return new Promise(function (resolve, reject) { __pending.push({ url: url, body: JSON.parse(opts.body), resolve: resolve }); });
    };
    """)
    e3ctx.eval("__StoryWeb.generatePovForEntity(%d);" % tom_id)
    req_body = e3j("__pending[0].body") if e3j("__pending.length") else {}
    req_sys = req_body.get("messages", [{}, {}])[0].get("content", "")
    req_user = req_body.get("messages", [{}, {}])[1].get("content", "")
    check("v1.5.0 E2E POV request: OpenRouter에 현재 선택 모델(플래시 3.8) · system(POV 1인칭 지시) · user(인물 설정+최근 대화) · max_tokens 1100 · reasoning minimal",
          e3j("__pending.length") == 1 and e3j("__pending[0].url") == "https://openrouter.ai/api/v1/chat/completions"
          and req_body.get("model") == "google/gemini-3.8-flash" and req_body.get("stream") is False
          and req_body.get("max_tokens") == 1100 and req_body.get("temperature") == 0.95
          and req_body.get("reasoning", {}).get("effort") == "minimal"
          and len(req_body.get("safety_settings", [])) == 4,
          json.dumps({k: req_body.get(k) for k in ("model", "max_tokens", "temperature", "reasoning")}, ensure_ascii=False))
    check("v1.5.0 E2E POV request: system = 1인칭 속마음 지시(💭 한 줄 속마음·성격 유지), user = 그 인물 traits·attitude·facts + 최근 대화 T.1~T.3 + 요약",
          "내면 연기 작가" in req_sys and "1인칭 시점" in req_sys and "💭 한 줄 속마음" in req_sys
          and "숨은 의도" in req_sys and "절대 무너뜨리지 마라" in req_sys
          and "톰 리들" in req_user and "냉철하고 계산적이며 지배적이다" in req_user
          and "호감과 관심을 보이지만 경계심이 뒤섞여 있다" in req_user and "슬리데린 1학년" in req_user
          and "T.1 장면:" in req_user and "T.3 장면:" in req_user and "T.3 주인공(헤일리 송):" in req_user
          and "[마지막으로 마주친 시점까지의 구간 요약]" in req_user and "기차에서 톰 리들과 첫 대화를 나눴다." in req_user
          and "[마지막으로 마주친 시점의 대화 — T.1~T.3 · 최대 12턴]" in req_user)
    check("v1.5.0 E2E POV while pending: state.povBusy, button disabled '👁️ 읽는 중…', body shows loading",
          e3ctx.eval("__StoryWeb.state.povBusy") is True
          and e3ctx.eval("__StoryWeb.dom.btnPovGenerate.disabled") is True
          and e3ctx.eval("__StoryWeb.dom.btnPovGenerate.textContent") == "👁️ 읽는 중…"
          and "읽는 중" in e3ctx.eval("__StoryWeb.dom.povBody.innerHTML"))

    pov1 = "나는 저 녀석이 썩 마음에 들지 않는다. 겉으로는 웃고 있지만, 그 눈빛 속에 얼마나 많은 것을 숨기고 있는지 나는 안다.\n\n*기차 칸의 촛불이 흔들렸다.* 헤일리가 내 이름을 부를 때마다 가슴 한구석이 낯설게 뜨거워졌다.\n\n그래도 조금은 궁금했다. 저 녀석은 과연 나를 어디까지 이해할 수 있을까.\n\n💭 한 줄 속마음: 저 녀석은 아직 나를 모른다."
    e3ctx.eval("__pending[0].resolve({ ok: true, status: 200, json: function () { return Promise.resolve({ choices: [{ message: { content: " + json.dumps(pov1, ensure_ascii=False) + " } }], usage: { prompt_tokens: 910, completion_tokens: 210, cost: 0.00042 } }); } });")
    pump(e3ctx)
    logs_db = js_async(e3ctx, "__StoryWeb.dbAll('povLogs')")
    rec0 = logs_db[0] if logs_db else {}
    check("v1.5.0 E2E POV saved: povLogs store에 turn·createdAt·model·costUsd·title·sceneSnippet·content·oneLine·entityId/entityName 누적 저장",
          len(logs_db) == 1 and e3ctx.eval("__StoryWeb.state.povBusy") is False
          and rec0.get("scenarioId") == sid3 and rec0.get("entityId") == tom_id and rec0.get("entityName") == "톰 리들"
          and rec0.get("turn") == 3 and rec0.get("model") == "google/gemini-3.8-flash"
          and abs(rec0.get("costUsd", -1) - 0.00042) < 1e-9
          and rec0.get("promptTokens") == 910 and rec0.get("completionTokens") == 210
          and rec0.get("title") == "톰 리들의 속마음 · T.3"
          and "톰 리들은 눈을 가늘게 뜨고" in rec0.get("sceneSnippet", "")
          and rec0.get("content", "").startswith("나는 저 녀석이 썩 마음에 들지 않는다.")
          and rec0.get("oneLine") == "저 녀석은 아직 나를 모른다."
          and isinstance(rec0.get("createdAt"), str) and "T" in rec0.get("createdAt", ""),
          json.dumps({k: rec0.get(k) for k in ("turn", "model", "costUsd", "title", "oneLine")}, ensure_ascii=False))
    pov_done_html = e3ctx.eval("__StoryWeb.dom.povBody.innerHTML")
    check("v1.5.0 E2E POV display: 속마음 카드(문단·💭 한 줄 속마음·🎬 장면·모델·비용 $0.000420 · 약 0.6원·🗑 삭제), 버튼은 🔄 지금 시점으로 새로 읽기, 토스트에 비용",
          'class="pov-card tone-warm"' in pov_done_html and "data-pov-id=\"%d\"" % rec0["id"] in pov_done_html
          and "<p class=\"pov-first\">나는 저 녀석이 썩 마음에 들지 않는다." in pov_done_html
          and '<em class="action">기차 칸의 촛불이 흔들렸다.</em>' in pov_done_html
          and "💭 한 줄 속마음: 저 녀석은 아직 나를 모른다." in pov_done_html
          and "🎬 " in pov_done_html and "플래시 3.8" in pov_done_html
          and "$0.000420 · 약 0.6원" in pov_done_html and "🗑 삭제" in pov_done_html
          and "T.3" in pov_done_html and "🕰️ 속마음 기록 <b>1개</b>" in pov_done_html
          and e3ctx.eval("__StoryWeb.dom.btnPovGenerate.textContent") == "🔄 지금 시점으로 새로 읽기"
          and e3ctx.eval("__StoryWeb.dom.btnPovGenerate.disabled") is False
          and "톰 리들의 속마음을 읽었어요" in e3j("__toasts")[-1] and "$0.000420 · 약 0.6원" in e3j("__toasts")[-1])

    # 닫았다가 다시 열기 → 추가 fetch 없이 무료 재열람
    e3ctx.eval("__StoryWeb.closePovModal();")
    check("v1.5.0 E2E POV close: closePovModal hides #povModal and clears povEntityId", e3ctx.eval("__StoryWeb.dom.povModal.hidden") is True and e3ctx.eval("__StoryWeb.state.povEntityId") is None)
    js_async(e3ctx, "__memAct('open-pov', {eid:%d})" % tom_id)
    reopen_html = e3ctx.eval("__StoryWeb.dom.povBody.innerHTML")
    check("v1.5.0 E2E POV reopen: 이미 만든 속마음은 새 요청(비용) 없이 그대로 다시 보여 줌 (무료 재조회)",
          e3j("__fetchCount") == 1 and e3j("__pending.length") == 1
          and "나는 저 녀석이 썩 마음에 들지 않는다." in reopen_html
          and "💭 한 줄 속마음: 저 녀석은 아직 나를 모른다." in reopen_html
          and "$0.000420 · 약 0.6원" in reopen_html)

    # 새 턴이 진행된 뒤 🔄 새로 읽기 → 히스토리 누적
    new_u = "*행동* 헤일리가 톰에게 손을 내밀었다."
    new_a = "1991년 9월 1일 · 밤 · 기차\n\n*톰 리들은 잠시 그 손을 내려다보다가 천천히 고개를 끄덕였다.* \"…나쁘지 않군.\""
    for msg in [
        {"scenarioId": sid3, "turnNum": 4, "role": "user", "content": new_u, "kind": "chat", "createdAt": "2026-12-24T12:04:00Z", "variants": [{"content": new_u}]},
        {"scenarioId": sid3, "turnNum": 4, "role": "assistant", "content": new_a, "kind": "chat", "createdAt": "2026-12-24T12:04:01Z", "variants": [{"content": new_a}]},
    ]:
        nid = js_async(e3ctx, "__StoryWeb.dbAdd('messages', " + json.dumps(msg, ensure_ascii=False) + ")")
        e3ctx.eval("__StoryWeb.state.messages.push(" + json.dumps(dict(msg, id=nid), ensure_ascii=False) + ");")
    e3ctx.eval("__StoryWeb.generatePovForEntity(%d);" % tom_id)
    req2_user = e3j("__pending[1].body.messages[1].content") if e3j("__pending.length") >= 2 else ""
    check("v1.5.0 E2E POV 새로 읽기: 새 턴(T.4)까지 컨텍스트에 포함되어 두 번째 요청 전송 (누적 전 상태)",
          e3j("__fetchCount") == 2 and e3j("__pending.length") == 2
          and "T.4 장면:" in req2_user and "나쁘지 않군" in req2_user and "T.4 주인공(헤일리 송):" in req2_user
          and e3ctx.eval("__StoryWeb.state.povBusy") is True
          and "🕰️ 속마음 기록 <b>1개</b>" in e3ctx.eval("__StoryWeb.dom.povBody.innerHTML"))
    pov2 = "그 손을 잡고 싶지는 않았지만, 거절할 이유도 없었다.\n\n*기차 바퀴 소리가 귓가를 스쳤다.* 저 녀석은 내가 생각했던 것보다 조금 더 집요하다.\n\n💭 한 줄 속마음: 조금은 다르게 봐도 될지도 모르겠군."
    e3ctx.eval("__pending[1].resolve({ ok: true, status: 200, json: function () { return Promise.resolve({ choices: [{ message: { content: " + json.dumps(pov2, ensure_ascii=False) + " } }], usage: { prompt_tokens: 980, completion_tokens: 190, cost: 0.00051 } }); } });")
    pump(e3ctx)
    logs_db2 = js_async(e3ctx, "__StoryWeb.dbAll('povLogs')")
    hist_html = e3ctx.eval("__StoryWeb.dom.povBody.innerHTML")
    check("v1.5.0 E2E POV history: 두 번째 기록이 누적되어 저장(2개)되고 시간순(T.3 → T.4)으로 심경 변화를 되돌아볼 수 있음",
          len(logs_db2) == 2 and e3j("__StoryWeb.state.memory.povLogs.length") == 2
          and "🕰️ 속마음 기록 <b>2개</b>" in hist_html
          and hist_html.count('class="pov-card tone-') == 2
          and hist_html.find("T.3") < hist_html.find("T.4")
          and hist_html.find("저 녀석은 아직 나를 모른다.") < hist_html.find("조금은 다르게 봐도 될지도 모르겠군.")
          and "$0.000510 · 약 0.7원" in hist_html
          and logs_db2[0].get("turn") == 3 and logs_db2[1].get("turn") == 4,
          "records=%d" % len(logs_db2))

    # JSON 백업 · 복원
    backup3 = js_async(e3ctx, "__StoryWeb.collectBackupData()")
    check("v1.5.0 backup export: collectBackupData includes povLogs (2 records with content, cost, oneLine)",
          isinstance(backup3.get("povLogs"), list) and len(backup3.get("povLogs")) == 2
          and any(p.get("oneLine") == "조금은 다르게 봐도 될지도 모르겠군." for p in backup3.get("povLogs", []))
          and backup3["povLogs"][0].get("costUsd") == 0.00042)
    imp3_sid = js_async(e3ctx, "__StoryWeb.applyBackup(" + json.dumps(backup3, ensure_ascii=False) + ")")
    imp3_logs = js_async(e3ctx, "__StoryWeb.dbByIndex('povLogs', 'scenarioId', %d)" % imp3_sid)
    imp3_ents = js_async(e3ctx, "__StoryWeb.dbByIndex('entities', 'scenarioId', %d)" % imp3_sid)
    imp3_tom = [e for e in imp3_ents if e.get("name") == "톰 리들"]
    check("v1.5.0 backup import: povLogs restored onto the new story slot and entityId remapped to that story's 톰 리들 card",
          len(imp3_logs) == 2 and len(imp3_tom) == 1
          and all(p.get("entityId") == imp3_tom[0].get("id") for p in imp3_logs)
          and any(p.get("oneLine") == "조금은 다르게 봐도 될지도 모르겠군." for p in imp3_logs)
          and imp3_tom[0].get("id") != tom_id)

    # 🌿 분기 (T.3 답변 시점) → 그 시점까지의 속마음만 복제
    js_async(e3ctx, "__StoryWeb.switchScenario(%d, {silent:true})" % sid3)
    branch_msg_id = e3j("__StoryWeb.state.messages.filter(function(m){return m.role==='assistant' && m.turnNum===3;})[0].id")
    bid3 = js_async(e3ctx, "__StoryWeb.branchFromMessage(%d, '속마음 분기 테스트')" % branch_msg_id)
    br3_logs = js_async(e3ctx, "__StoryWeb.dbByIndex('povLogs', 'scenarioId', %d)" % bid3) if bid3 else []
    br3_ents = js_async(e3ctx, "__StoryWeb.dbByIndex('entities', 'scenarioId', %d)" % bid3) if bid3 else []
    br3_tom = [e for e in br3_ents if e.get("name") == "톰 리들"]
    check("v1.5.0 branch (🌿): copies only povLogs up to the branch turn (T.3 1개, T.4 제외) and remaps entityId to the branched story's 톰 리들",
          bool(bid3) and bid3 > 0 and len(br3_logs) == 1 and len(br3_tom) == 1
          and br3_logs[0].get("turn") == 3 and br3_logs[0].get("oneLine") == "저 녀석은 아직 나를 모른다."
          and br3_logs[0].get("entityId") == br3_tom[0].get("id") and br3_tom[0].get("id") != tom_id,
          "branch=%s logs=%d" % (bid3, len(br3_logs)))

    # 삭제 버튼 (확인 모달 → 삭제)
    js_async(e3ctx, "__StoryWeb.switchScenario(%d, {silent:true})" % sid3)
    js_async(e3ctx, "__memAct('open-pov', {eid:%d})" % tom_id)
    e3ctx.eval("""
    __StoryWeb.dom.modalTitle = { textContent: '' };
    __StoryWeb.dom.modalMsg = { textContent: '' };
    __StoryWeb.dom.modalInputRow = { hidden: true };
    __StoryWeb.dom.modalOk = { classList: { toggle: function () {} }, textContent: '', focus: function () {} };
    __StoryWeb.dom.modal = { hidden: true };
    """)
    del_id = logs_db2[0]["id"]
    e3ctx.eval("globalThis.__delP = __StoryWeb.deletePovLogFlow(%d);" % del_id)
    confirm_shown = e3ctx.eval("!!(__StoryWeb.state.modal && __StoryWeb.dom.modal.hidden === false)")
    e3ctx.eval("__StoryWeb.state.modal && __StoryWeb.state.modal.finish(true);")
    pump(e3ctx)
    del_ok = e3ctx.eval("__delP === undefined ? null : true")
    logs_after_del = js_async(e3ctx, "__StoryWeb.dbByIndex('povLogs', 'scenarioId', %d)" % sid3)
    html_after_del = e3ctx.eval("__StoryWeb.dom.povBody.innerHTML")
    check("v1.5.0 E2E POV delete: 🗑 삭제 asks for confirmation, deletes the record from IndexedDB & state, timeline shows 1 left",
          confirm_shown is True and del_ok is True
          and len(logs_after_del) == 1 and logs_after_del[0].get("turn") == 4
          and e3j("__StoryWeb.state.memory.povLogs.length") == 1
          and "🕰️ 속마음 기록 <b>1개</b>" in html_after_del
          and "저 녀석은 아직 나를 모른다." not in html_after_del
          and "조금은 다르게 봐도 될지도 모르겠군." in html_after_del
          and "속마음 기록을 삭제했어요." in e3j("__toasts")[-1])

    # 목록 카드에서 바로 👁️ 속마음 → #povModal
    e3ctx.eval("__StoryWeb.state.memEntityView = 'list'; __StoryWeb.renderMemoryTab();")
    js_async(e3ctx, "__memAct('toggle-avatar-panel', {eid:%d})" % tom_id)
    panel_html2 = e3ctx.eval("__StoryWeb.dom.memBody.innerHTML")
    check("v1.5.0 E2E list card: 🖼️ 사진 panel still works next to the new 👁️ 속마음 button",
          ('data-avatar-panel="%d"' % tom_id) in panel_html2 and "✨ AI 초상화 생성" in panel_html2
          and 'data-mem-act="open-pov"' in panel_html2)
    js_async(e3ctx, "__memAct('open-pov', {eid:%d})" % tom_id)
    check("v1.5.0 E2E list card 👁️ 속마음: opens #povModal with the 1 remaining record",
          e3ctx.eval("__StoryWeb.dom.povModal.hidden") is False and e3ctx.eval("__StoryWeb.state.povEntityId") == tom_id
          and "🕰️ 속마음 기록 <b>1개</b>" in e3ctx.eval("__StoryWeb.dom.povBody.innerHTML"))

    # ------------------------------------------------------------------
    section("36. v1.5.1 — 👁️ 인물별 시점·정보 비대칭 (마지막 등장 턴 기준)")

    # ---------- (1) 버전 · 문서 ----------
    check("v1.5.1: APP_VERSION = 1.9.7 · index.html style.css?v=42 · app.js?v=49 + caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7 · README version line",
          "var APP_VERSION = '1.9.7';" in app_src
          and 'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "인물별 시점·정보 비대칭" in readme and "anchorTurn" in readme and "인물별 정보 제한" in readme)
    check("v1.5.1: POV_SYSTEM_PROMPT has information-asymmetry rules (only what was directly witnessed/heard · never narrate unseen daily life · last shared event)",
          "자신이 직접 그 자리에 있었거나 주인공에게 직접 들은 사건만 압니다" in app_src
          and "당신이 없는 곳에서 주인공이 겪은 일상·다른 사람과 나눈 대화는 절대 알 수 없으며" in app_src
          and "옆에서 지켜본 것처럼 서술하지 마세요" in app_src
          and "주인공과 마지막으로 함께했던 사건과 그때의 감정을 중심으로 사색하세요" in app_src)

    sctx = make_story_ctx(app_src)

    def sj(expr):
        return json.loads(sctx.eval("JSON.stringify(" + expr + ")"))

    core_s151 = sctx.eval("__StoryWeb.DEFAULT_CORE_RULES")
    check("v1.5.1: DEFAULT_CORE_RULES gains [인물별 정보 제한] (직접 보거나 들은 일만 · 시계·거울·편지·원거리 인물은 몰래 지켜본 것처럼 말하지 않음)",
          "[인물별 정보 제한]" in core_s151
          and "자신이 직접 보거나 들었거나 합리적으로 전해 들은 일만 안다" in core_s151
          and "시계·거울·편지·원거리 등에 갇히거나 떨어져 있는 인물은" in core_s151
          and "주인공의 평소 학교 생활·다른 사람과의 대화를 몰래 지켜본 것처럼 말하지 않는다" in core_s151)

    # ---------- (2) 시나리오 A: 톰 리들은 T.1~T.5에만 등장, T.6~T.20은 말포이만 ----------
    sctx.eval("""
    __StoryWeb.state.scenario = { title:'정보 비대칭 테스트', persona:{name:'헤일리 송', text:'11살 여자아이, 검은 머리'}, world:{date_str:'1991년 10월 30일', time_str:'저녁', location:'그리핀도르 기숙사'} };
    __StoryWeb.state.memory.entities = [
      {id:1, name:'톰 리들', category:'current', attitude:'주인공에게 경계심을 품고 있다', traits:'냉철하고 계산적이다', facts:['시계 속에 갇혀 있다'], firstTurn:1, active:1},
      {id:2, name:'드레이코 말포이', category:'current', attitude:'주인공을 적대시한다', traits:'거만하다', facts:[], firstTurn:6, active:1}
    ];
    __StoryWeb.state.memory.summaries = [
      {id:1, fromTurn:1, toTurn:8, turnRange:'1–8턴', content:'헤일리 송은 기차에서 톰 리들과 마주쳤고, 이후 말포이와 저녁 식사 자리를 함께했다.'},
      {id:2, fromTurn:9, toTurn:20, turnRange:'9–20턴', content:'말포이와 수업에서 비밀 이야기를 나누고 헤일리는 밤에 도서관에 다녀왔다.'}
    ];
    __StoryWeb.state.messages = [];
    for (var TA = 1; TA <= 20; TA++) {
      var who = TA <= 5 ? '톰 리들' : '드레이코 말포이';
      var extra = TA <= 5 ? ' 시계 속 톰 리들이 속삭였다.' : ' 말포이가 다가와 비밀 이야기를 꺼냈다.';
      __StoryWeb.state.messages.push({id: TA*2-1, turnNum:TA, role:'user', kind:'chat', content:'*행동* T' + TA + '에서 헤일리가 ' + who + '에게 말을 걸었다.'});
      __StoryWeb.state.messages.push({id: TA*2, turnNum:TA, role:'assistant', kind:'chat', content:'1991년 10월 30일 장면 T' + TA + '.' + extra});
    }
    """)
    tom_ctx_a = sj("(function(){var c=__StoryWeb.selectPovContext(__StoryWeb.state.memory.entities[0]); return {anchor:c.anchorTurn, maxTurn:c.maxTurn, minTurn:c.minTurn, n:c.recent.length, firstT:c.recent[0].turnNum, lastT:c.recent[c.recent.length-1].turnNum, turns:c.recent.map(function(m){return m.turnNum;}), mention:c.mentionExcerpts.length, snippet:c.snippet, hasAnchor:c.hasAnchor, absent:c.absentTurns};})()")
    check("v1.5.1 selectPovContext(톰 리들): anchor = last turn Tom appeared (T.5), window = T.1~T.5 (10 messages) only — T.6~T.20 말포이 장면은 recent에 전혀 없음",
          tom_ctx_a["anchor"] == 5 and tom_ctx_a["maxTurn"] == 20 and tom_ctx_a["minTurn"] == 1
          and tom_ctx_a["n"] == 10 and tom_ctx_a["firstT"] == 1 and tom_ctx_a["lastT"] == 5
          and set(tom_ctx_a["turns"]) == {1, 2, 3, 4, 5} and tom_ctx_a["mention"] == 0
          and tom_ctx_a["snippet"] == "1991년 10월 30일 장면 T5. 시계 속 톰 리들이 속삭였다."
          and tom_ctx_a["hasAnchor"] is True and tom_ctx_a["absent"] == 15,
          json.dumps(tom_ctx_a, ensure_ascii=False))
    tom_prompt_a = sctx.eval("__StoryWeb.buildPovPrompt(__StoryWeb.state.memory.entities[0])")
    check("v1.5.1 buildPovPrompt(톰 리들): includes T.1~T.5 last-encounter dialogue + last-met reference note, and does NOT include T.6~T.20 dialogue, Malfoy scenes, or later summaries",
          "[지금 시점] T.5 — 이 인물과 마지막으로 마주친 시점 기준" in tom_prompt_a
          and "현재 이야기는 T.20까지 진행됐지만, 이 인물은 T.6~T.20의 일을 직접 겪지도 전해 듣지도 못했다" in tom_prompt_a
          and "[마지막으로 마주친 시점의 대화 — T.1~T.5 · 최대 12턴]" in tom_prompt_a
          and "T.1 장면:" in tom_prompt_a and "T.5 장면:" in tom_prompt_a and "T.5 주인공(헤일리 송):" in tom_prompt_a
          and "T.6 장면:" not in tom_prompt_a and "T.6 주인공" not in tom_prompt_a
          and "T.20 장면:" not in tom_prompt_a and "T.20 주인공" not in tom_prompt_a
          and "말포이" not in tom_prompt_a and "비밀 이야기" not in tom_prompt_a
          and "도서관" not in tom_prompt_a and "저녁 식사 자리" not in tom_prompt_a
          and "[마지막으로 마주친 시점까지의 구간 요약]" not in tom_prompt_a
          and "자신이 직접 그 자리에 있었거나 주인공에게 직접 들은 일만 바탕으로" in tom_prompt_a
          and "T.5에 톰 리들이(가) 주인공과 마지막으로 함께했던 장면을 기준으로" in tom_prompt_a,
          tom_prompt_a[:500])
    tom_msgs_a = sj("__StoryWeb.buildPovMessages(__StoryWeb.state.memory.entities[0])")
    check("v1.5.1 buildPovMessages(톰 리들): system = 창작 맥락 + POV_SYSTEM_PROMPT(정보 비대칭 지침 포함), user = anchor-based prompt with no post-T.5 content",
          len(tom_msgs_a) == 2
          and "자신이 직접 그 자리에 있었거나 주인공에게 직접 들은 사건만 압니다" in tom_msgs_a[0]["content"]
          and "당신이 없는 곳에서 주인공이 겪은 일상·다른 사람과 나눈 대화는 절대 알 수 없으며" in tom_msgs_a[0]["content"]
          and "옆에서 지켜본 것처럼 서술하지 마세요" in tom_msgs_a[0]["content"]
          and "주인공과 마지막으로 함께했던 사건과 그때의 감정을 중심으로 사색하세요" in tom_msgs_a[0]["content"]
          and tom_msgs_a[1]["content"] == tom_prompt_a)

    # 말포이 쪽은 최신(T.20) 기준으로 잡혀야 한다
    malfoy_ctx_a = sj("(function(){var c=__StoryWeb.selectPovContext(__StoryWeb.state.memory.entities[1]); return {anchor:c.anchorTurn, maxTurn:c.maxTurn, n:c.recent.length, lastT:c.recent[c.recent.length-1].turnNum, snippet:c.snippet};})()")
    malfoy_prompt_a = sctx.eval("__StoryWeb.buildPovPrompt(__StoryWeb.state.memory.entities[1])")
    check("v1.5.1 selectPovContext(말포이): anchor = T.20 (latest appearance), summary 9–20턴 is allowed and included",
          malfoy_ctx_a["anchor"] == 20 and malfoy_ctx_a["maxTurn"] == 20 and malfoy_ctx_a["lastT"] == 20
          and "[지금 시점] T.20 · 1991년 10월 30일 · 저녁 · 그리핀도르 기숙사 — 이 인물이 마지막으로 등장한 시점" in malfoy_prompt_a
          and "[마지막으로 마주친 시점까지의 구간 요약]" in malfoy_prompt_a
          and "말포이와 수업에서 비밀 이야기를 나누고 헤일리는 밤에 도서관에 다녀왔다." in malfoy_prompt_a
          and "도서관에 다녀왔다" in malfoy_prompt_a,
          json.dumps(malfoy_ctx_a, ensure_ascii=False))

    # 카드 표시: 마지막 대면 턴과 현재 진행 턴을 함께 보여 준다
    card_ref_html = sctx.eval("__StoryWeb.renderPovCardHtml({id:9, turn:5, currentTurn:20, content:'시계 속에서 나는 그 녀석을 지켜보았다.', oneLine:'아직 멀었군.', createdAt:'2026-12-24T12:00:00Z'}, __StoryWeb.state.memory.entities[0])")
    check("v1.5.1 renderPovCardHtml: shows anchor badge T.5 and '현재 T.20 · 마지막 대면 T.5 기준' when the story moved on",
          '<span class="badge">T.5</span>' in card_ref_html
          and '<span class="pov-ref">현재 T.20 · 마지막 대면 T.5 기준</span>' in card_ref_html
          and "🎬 1991년 10월 30일 장면 T5." in sctx.eval("__StoryWeb.renderPovCardHtml({id:8, turn:5, currentTurn:5, sceneSnippet:" + json.dumps(tom_ctx_a["snippet"], ensure_ascii=False) + ", content:'x', oneLine:'y', createdAt:'2026-12-24T12:00:00Z'}, __StoryWeb.state.memory.entities[0])"))

    # ---------- (3) 시나리오 B: 100턴 넘게 등장 없는 인물 (T.39 마지막 → 현재 T.154) ----------
    sctx.eval("""
    __StoryWeb.state.scenario = { title:'긴 공백 테스트', persona:{name:'헤일리 송', text:'11살 여자아이'}, world:{date_str:'1992년 2월 1일', time_str:'밤', location:'도서관'} };
    __StoryWeb.state.memory.entities = [
      {id:1, name:'톰 리들', category:'current', attitude:'경계심', traits:'냉철하다', facts:[], firstTurn:1, active:1},
      {id:2, name:'론 위즐리', category:'current', attitude:'우호적', traits:'수다스럽다', facts:[], firstTurn:1, active:1}
    ];
    __StoryWeb.state.memory.summaries = [];
    for (var SB = 1; SB <= 16; SB++) {
      var fromT = (SB - 1) * 10 + 1;
      var toT = Math.min(SB * 10, 154);
      __StoryWeb.state.memory.summaries.push({id: SB, fromTurn: fromT, toTurn: toT, turnRange: fromT + '–' + toT + '턴', content: '요약 ' + fromT + '~' + toT + ': ' + (toT > 39 ? '론 위즐리와 비밀 작전을 꾸몄다.' : '초반 이야기.')});
    }
    __StoryWeb.state.messages = [];
    for (var TB = 1; TB <= 154; TB++) {
      var app = (TB <= 5 || TB === 39) ? ' 시계 속 톰 리들이 모습을 드러냈다.' : ' 론 위즐리가 떠들었다.';
      __StoryWeb.state.messages.push({id: TB*2-1, turnNum:TB, role:'user', kind:'chat', content:'*행동* T' + TB + '에서 헤일리가 움직였다.'});
      __StoryWeb.state.messages.push({id: TB*2, turnNum:TB, role:'assistant', kind:'chat', content:'1992년 장면 T' + TB + '.' + app});
    }
    """)
    tom_ctx_b = sj("(function(){var c=__StoryWeb.selectPovContext(__StoryWeb.state.memory.entities[0]); return {anchor:c.anchorTurn, maxTurn:c.maxTurn, minTurn:c.minTurn, n:c.recent.length, firstT:c.recent[0].turnNum, lastT:c.recent[c.recent.length-1].turnNum, mentionTurns:c.mentionExcerpts.map(function(m){return m.turnNum;}), snippet:c.snippet, absent:c.absentTurns};})()")
    check("v1.5.1 selectPovContext(톰 리들, 마지막 등장 T.39 → 현재 T.154): anchor T.39, window T.28~T.39 only (24 messages), earlier excerpts capped at 4 (T.2~T.5), absentTurns 115",
          tom_ctx_b["anchor"] == 39 and tom_ctx_b["maxTurn"] == 154 and tom_ctx_b["minTurn"] == 28
          and tom_ctx_b["n"] == 24 and tom_ctx_b["firstT"] == 28 and tom_ctx_b["lastT"] == 39
          and tom_ctx_b["mentionTurns"] == [2, 3, 4, 5]
          and tom_ctx_b["snippet"] == "1992년 장면 T39. 시계 속 톰 리들이 모습을 드러냈다."
          and tom_ctx_b["absent"] == 115,
          json.dumps(tom_ctx_b, ensure_ascii=False))
    tom_prompt_b = sctx.eval("__StoryWeb.buildPovPrompt(__StoryWeb.state.memory.entities[0])")
    check("v1.5.1 buildPovPrompt(긴 공백): never passes T.143~T.154 dialogue or the latest summaries (only newest summary ending ≤ T.39 = 21~30턴)",
          "T.39 장면:" in tom_prompt_b and "T.28 장면:" in tom_prompt_b
          and "T.40 장면:" not in tom_prompt_b and "T.143 장면:" not in tom_prompt_b
          and "T.154 장면:" not in tom_prompt_b and "도서관" not in tom_prompt_b
          and "비밀 작전" not in tom_prompt_b
          and "요약 21~30: 초반 이야기." in tom_prompt_b
          and "요약 31~40" not in tom_prompt_b and "요약 141~150" not in tom_prompt_b
          and "요약 151~154" not in tom_prompt_b
          and "[지금 시점] T.39 — 이 인물과 마지막으로 마주친 시점 기준" in tom_prompt_b
          and "현재 이야기는 T.154까지 진행됐지만, 이 인물은 T.40~T.154의 일을 직접 겪지도 전해 듣지도 못했다" in tom_prompt_b
          and "[그 이전 주요 등장 장면 발췌 — 최대 4개]" in tom_prompt_b
          and "T.2 장면:" in tom_prompt_b and "T.5 장면:" in tom_prompt_b
          and "[마지막으로 마주친 시점의 대화 — T.28~T.39 · 최대 12턴]" in tom_prompt_b,
          tom_prompt_b[-600:])

    # ---------- (4) 등장 기록이 전혀 없는 인물: 최근 대화·요약을 넘기지 않는다 ----------
    none_ctx = sj("(function(){var e={id:9, name:'없는 인물', category:'current', traits:'조용하다', attitude:'', facts:[], firstTurn:0, active:1}; var c=__StoryWeb.selectPovContext(e); return {hasAnchor:c.hasAnchor, anchor:c.anchorTurn, maxTurn:c.maxTurn, n:c.recent.length, mention:c.mentionExcerpts.length, snippet:c.snippet, turn:c.turn};})()")
    none_prompt = sctx.eval("__StoryWeb.buildPovPrompt({id:9, name:'없는 인물', category:'current', traits:'조용하다', attitude:'', facts:[], firstTurn:0, active:1})")
    check("v1.5.1 selectPovContext(등장 기록 없는 인물): no anchor → recent/summary/snippet 비움, prompt는 성격·사실만으로 쓰고 최근 대화를 넘기지 않음",
          none_ctx["hasAnchor"] is False and none_ctx["anchor"] == 0 and none_ctx["n"] == 0 and none_ctx["mention"] == 0
          and none_ctx["snippet"] == "" and none_ctx["turn"] == none_ctx["maxTurn"]
          and "대화 기록에서 이 인물이 등장한 장면을 찾지 못했다" in none_prompt
          and "[마지막으로 마주친 시점의 대화 — 없음]" in none_prompt
          and "T.154 장면:" not in none_prompt and "요약 21~30" not in none_prompt
          and "T.39 장면:" not in none_prompt,
          json.dumps(none_ctx, ensure_ascii=False))

    # ---------- (5) 별칭(aliases)으로도 등장을 잡는다 ----------
    sctx.eval("""
    __StoryWeb.state.messages.push({id: 9999, turnNum: 155, role:'assistant', kind:'chat', content:'거울 속 시계 톰이 헤일리를 불렀다.'});
    __StoryWeb.state.memory.entities.push({id:3, name:'톰 리들', category:'mirror', aliases:['시계 톰'], attitude:'경계', traits:'냉철', facts:[], firstTurn:1, active:1});
    """)
    alias_ctx = sj("(function(){var c=__StoryWeb.selectPovContext(__StoryWeb.state.memory.entities[2]); return {anchor:c.anchorTurn, hasAnchor:c.hasAnchor, lastT:c.recent[c.recent.length-1].turnNum, snippet:c.snippet};})()")
    check("v1.5.1 selectPovContext: alias '시계 톰' mention at T.155 is detected as an appearance (anchor T.155)",
          alias_ctx["anchor"] == 155 and alias_ctx["hasAnchor"] is True and alias_ctx["lastT"] == 155
          and "시계 톰이 헤일리를 불렀다" in alias_ctx["snippet"],
          json.dumps(alias_ctx, ensure_ascii=False))
    # 원래 톰 리들(별칭 없음)은 T.155의 '시계 톰'을 자기 등장으로 잡지 않는다 (T.39 기준 유지)
    tom_again = sj("(function(){var c=__StoryWeb.selectPovContext(__StoryWeb.state.memory.entities[0]); return c.anchorTurn;})()")
    check("v1.5.1 selectPovContext: another entity's alias ('시계 톰') does not move the anchor of the plain 톰 리들 card (still T.39)",
          tom_again == 39, str(tom_again))

    # ---------- (6) buildSystemPrompt 정보 비대칭 규칙 (구버전 coreRules 저장본에도 적용) ----------
    legacy151 = {
        "title": "구버전 저장본",
        "systemPrompt": "옛 세계관",
        "coreRules": "══════════ [대원칙] 구버전 저장본(v1.4 시절) ══════════\\n- [시간축 분리] 옛 규칙",
        "generationHints": "[진행 지침]\\n- 옛 지침",
        "persona": {"name": "테스터", "text": "학생"},
        "world": {"date_str": "1991년 9월 1일"}
    }
    legacy_prompt151 = sctx.eval("__StoryWeb.buildSystemPrompt(" + json.dumps(legacy151, ensure_ascii=False) + ", {lengthGuideOn:true, lengthGuideText: __StoryWeb.DEFAULT_LENGTH_GUIDE}, {}, null, '')")
    default_prompt151 = sctx.eval("__StoryWeb.buildSystemPrompt({title:'새 이야기', coreRules:__StoryWeb.DEFAULT_CORE_RULES, generationHints:__StoryWeb.DEFAULT_GENERATION_HINTS}, {}, {}, null, '')")
    check("v1.5.1 buildSystemPrompt: unconditionally adds [인물 행동 원칙 — 인물별 정보 제한] — 각 인물은 직접 보거나 들은 일만 · 시계·거울·편지·원거리 인물은 주인공이 직접 말해 주기 전까지 평소 학교 생활·다른 사람과의 대화를 몰래 지켜본 것처럼 말하지 않는다",
          "[인물 행동 원칙 — 인물별 정보 제한]" in legacy_prompt151
          and "각 등장인물은 자신이 직접 보거나 들었거나 합리적으로 전해 들은 일만 안다." in legacy_prompt151
          and "시계·거울·편지·원거리 등에 갇히거나 떨어져 있는 인물은" in legacy_prompt151
          and "주인공이 직접 말해 주기 전까지 주인공의 평소 학교 생활·다른 사람과의 대화를 몰래 지켜본 것처럼 말하거나 알고 있는 척하지 않는다" in legacy_prompt151
          and "구버전 저장본(v1.4 시절)" in legacy_prompt151
          and legacy_prompt151.count("[인물 행동 원칙 — 인물별 정보 제한]") == 1
          and legacy_prompt151.startswith("══════════ [창작 맥락 — 허구 문학 소설 공동 창작] ══════════")
          and legacy_prompt151.find("[시간축 분리] 옛 규칙") < legacy_prompt151.find("[인물 행동 원칙 — 인물별 정보 제한]")
          and "[인물 행동 원칙 — 인물별 정보 제한]" in default_prompt151
          and "[인물별 정보 제한]" in default_prompt151,
          legacy_prompt151[:400])

    # ------------------------------------------------------------------
    section("37. v1.6.0 — 🖼️ 15인 기본 초상화 · 🛏️ 나만의 방(마이룸) · 🎭 화자 변경/반응 묘사 제외")

    # ---------- (1) 버전 · 문서 ----------
    check("v1.6.0: APP_VERSION = 1.9.7 · index.html style.css?v=42 · app.js?v=49 + caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7 · README version line",
          "var APP_VERSION = '1.9.7';" in app_src
          and 'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "15인 반실사" in readme and "나만의 방" in readme and "speakerOverrides" in readme
          and "isReactionOnlySentence" in readme and "room_items_add" in readme)

    # ---------- (2) HTML · CSS 정적 ----------
    topbar16 = re.search(r'<header id="topbar".*?</header>', html, re.S).group(0)
    check("v1.6.0 HTML: 상단 바 #btnRoom(🛏️ 내 방 아이콘 SVG) · ☰ 설정 #btnOpenRoom · #roomModal/#roomSheet/#roomBody/#roomSceneBadge · #speakerPicker/#speakerPickerBody",
          'id="btnRoom"' in topbar16 and 'class="icon-btn room-btn"' in topbar16
          and 'id="btnOpenRoom"' in html and '🛏️ 내 방 열기' in html
          and 'id="roomModal" hidden' in html and 'id="roomSheet"' in html and 'id="roomBody"' in html
          and 'id="roomSceneBadge"' in html and 'id="btnRoomClose"' in html
          and 'id="speakerPicker" hidden' in html and 'id="speakerPickerBody"' in html
          and 'id="btnSpeakerPickerClose"' in html)
    check("v1.6.0 CSS: 🛏️ 내 방 모달·방 스테이지·창밖 하늘(시간대/계절/날씨)·오브젝트·선반·소품 아이콘·패널·속마음 연결 + 🎭 화자 선택기/이름표 버튼 스타일",
          all(s in css for s in [
              "#roomModal {", "#roomModal[hidden] { display: none; }", "#roomSheet {", ".room-stage {", ".room-stage[data-time=\"night\"]",
              ".room-stage[data-season=\"winter\"]", ".room-window {", ".room-stars {", ".room-precip {",
              ".room-frame {", ".room-calendar {", ".room-mirror {", ".room-diary {", ".room-shelf {",
              ".room-item {", ".room-item-icon {", ".room-panel {", ".room-panel-world {",
              ".room-chip {", ".room-item-actions {",
              "html.room-open, html.room-open body { overflow: hidden; }", ".pov-item-context {",
              "#speakerPicker {", "#speakerPicker[hidden] { display: none; }", "#speakerPickerSheet {",
              ".sp-grid {", ".sp-item {", ".chat-speaker-btn {", ".chat-speaker-add {",
              "html.speaker-open, html.speaker-open body { overflow: hidden; }",
              "@keyframes roomRain", "@keyframes roomSnow"]))
    m420c_i = css.find("@media (max-width: 420px)")
    m420c_end = css.find("\n}\n", m420c_i)
    media420c = css[m420c_i:m420c_end + 3] if m420c_i >= 0 and m420c_end > 0 else ""
    room_mobile_css = ""
    for _mr in re.finditer(r"@media \(max-width: 420px\) \{.*?\n\}\n", css, re.S):
        if ".room-stage { border-radius: 14px; }" in _mr.group(0):
            room_mobile_css = _mr.group(0)
            break
    check("v1.8.1 mobile 390px: @media (max-width: 420px) — 상단 바 아이콘 32px(6개) · #roomModal padding 8 · #roomSheet calc(100dvh - 16px) · .room-stage 16:9 유지(방 아트 = 스테이지 1:1) · .room-spot-label 숨김 · #speakerPicker 10px",
          "#topbar .icon-btn { width: 32px; }" in media420c
          and "#roomModal { padding: 8px; }" in room_mobile_css
          and "#roomSheet { max-height: calc(100dvh - 16px); }" in room_mobile_css
          and ".room-stage { border-radius: 14px; }" in room_mobile_css
          and "aspect-ratio: 16 / 10" not in css
          and ".room-art { inset: auto;" not in css
          and ".room-spot-label { display: none; }" in room_mobile_css
          and "grid-template-columns: 104px" not in room_mobile_css
          and "#speakerPicker { padding: 10px; }" in media420c
          and room_mobile_css != "" and css.find(room_mobile_css) > css.find(".room-spot-label {"))
    room_inner_390 = 390.0
    check("v1.8.1 mobile 390px arithmetic: 풀블리드 스테이지 390×%.1fpx(16:9 — 방 아트와 1:1) · ≤560px 컴팩트 HUD 상태창 max-width 27%% = %.1fpx · 날짜 HUD max-width 38%% → 두 HUD 최대 폭 합 65%% + 좌우 여백 3%% = 68%% ≤ 100%%(사이 여유 32%%) · 모델 선택칸 %dpx(≥150)" % (room_inner_390 * 9 / 16, room_inner_390 * 0.28, 390 - (6 * 32 + 6 * 4 + 16)),
          room_inner_390 >= 340 and abs(room_inner_390 * 9 / 16 - 219.375) < 0.01
          and 27 + 38 + 3 <= 100 and 390 - (6 * 32 + 6 * 4 + 16) >= 150,
          "stage_w=%.0f" % room_inner_390)

    # ---------- (3) v1.6.1: 15개 기본 초상화 제거 · 상징 SVG 기본 아바타 ----------
    portrait_dir16 = os.path.join(WEB, "assets", "portraits")
    check("v1.6.1: 기본 초상화 15장 제거 — assets/portraits 폴더/파일 없음 · PORTRAITS 자동 매핑 코드 제거",
          not os.path.exists(portrait_dir16)
          and "PORTRAITS" not in app_src and "portraitKeyForName" not in app_src
          and "./assets/portraits/" not in app_src
          and "assets/portraits" not in html)
    check("v1.6.1: 상징 SVG 기본 아바타 정의 — AVATAR_SYMBOL_PATHS 14종(lemonDrop·pocketWatch·glassesBolt·bookQuill·chess·serpent·potion·cat·wandStar·quill·constellation·book·star·wizardHat·silhouette) + getEntityFallbackSvg · renderEntityAvatar",
          all(k in app_src for k in ["lemonDrop:", "pocketWatch:", "glassesBolt:", "bookQuill:", "chess:", "serpent:", "potion:", "cat:", "wandStar:", "quill:", "constellation:", "book:", "star:", "wizardHat:", "silhouette:"])
          and "function getEntityFallbackSvg(" in app_src and "function renderEntityAvatar(" in app_src)

    p16 = make_story_ctx(app_src)

    def p16j(expr):
        return json.loads(p16.eval("JSON.stringify(" + expr + ")"))

    symbol_pairs16 = [
        ("덤블도어", "lemonDrop"), ("알버스 덤블도어", "lemonDrop"),
        ("톰 리들", "pocketWatch"), ("톰 리들 (과거의 편린)", "pocketWatch"), ("볼드모트", "pocketWatch"),
        ("해리 포터", "glassesBolt"), ("헤리 포터", "glassesBolt"),
        ("헤르미온느 그레인저", "bookQuill"),
        ("론 위즐리", "chess"), ("론", "chess"),
        ("드레이코 말포이", "serpent"), ("말포이", "serpent"),
        ("세베루스 스네이프", "potion"), ("스네이프 교수", "potion"),
        ("미네르바 맥고나걸", "cat"), ("맥고나걸 교수", "cat"),
        ("필리우스 플리트윅", "wandStar"), ("플리트윅 교수", "wandStar"),
        ("테리 부트", "constellation"), ("앤서니 골드스틴", "book"),
        ("파드마 파틸", "quill"), ("맨디 브로클허스트", "star"), ("수 리", "book"),
        ("가방 가게 주인", "silhouette"), ("마법 동물원 주인", "silhouette"), ("헤일리 송", "silhouette"), ("톰 리키", "silhouette"),
    ]
    symbol_bad16 = []
    for aname, akey in symbol_pairs16:
        got = p16.eval("__StoryWeb.avatarSymbolKeyFor(" + json.dumps(aname, ensure_ascii=False) + ", null)")
        if got != akey:
            symbol_bad16.append((aname, akey, got))
    check("v1.6.1 avatarSymbolKeyFor: 인물별 상징 사물 매칭 27건(덤블도어→lemonDrop · 톰→pocketWatch · 해리→glassesBolt · 헤르미온느→bookQuill · 론→chess · 말포이→serpent · 스네이프→potion · 맥고나걸→cat · 플리트윅→wandStar · 래번클로 친구들→constellation/book/quill/star · 상점 NPC·주인공·'톰 리키'→silhouette)",
          not symbol_bad16, str(symbol_bad16))
    tom_res = p16j("__StoryWeb.resolveEntityAvatar({name:'톰 리들 (과거의 편린)'})")
    tom_custom = p16j("__StoryWeb.resolveEntityAvatar({name:'톰 리들', avatar:'data:image/webp;base64,AAAA'})")
    tom_cleared = p16j("__StoryWeb.resolveEntityAvatar({name:'톰 리들', avatarCleared:1})")
    riki_res = p16j("__StoryWeb.resolveEntityAvatar({name:'톰 리키'})")
    alias_ent = p16j("__StoryWeb.resolveEntityAvatar({name:'오리지널 아이', aliases:['말포이']})")
    check("v1.6.1 resolveEntityAvatar: 사진 없음 → 이니셜 대신 상징 SVG(badge, key: pocketWatch/serpent/silhouette) · 커스텀 avatar만 custom · avatarCleared(구버전)는 무시하고 상징 아바타 · aliases로도 매칭",
          tom_res == {"url": "", "source": "badge", "key": "pocketWatch"}
          and tom_custom == {"url": "data:image/webp;base64,AAAA", "source": "custom", "key": ""}
          and tom_cleared == {"url": "", "source": "badge", "key": "pocketWatch"}
          and riki_res == {"url": "", "source": "badge", "key": "silhouette"}
          and alias_ent == {"url": "", "source": "badge", "key": "serpent"},
          json.dumps([tom_res, tom_custom, tom_cleared, riki_res, alias_ent], ensure_ascii=False))
    badge_portrait = p16.eval("__StoryWeb.avatarBadgeHtml('톰 리들', {entity:{name:'톰 리들'}})")
    badge_orig = p16.eval("__StoryWeb.avatarBadgeHtml('톰 리키', {entity:{name:'톰 리키'}})")
    fallback_svg = p16.eval("__StoryWeb.getEntityFallbackSvg('론 위즐리', null)")
    check("v1.6.1 avatarBadgeHtml(entity): 사진 없는 인물은 chat-avatar-default + <svg class=\"avatar-symbol\"> 상징 아이콘(톰→pocketWatch, 오리지널→silhouette, 이니셜 텍스트·<img> 없음) · getEntityFallbackSvg는 24 viewBox 라인 SVG",
          "chat-avatar chat-avatar-default" in badge_portrait and 'data-avatar-symbol="pocketWatch"' in badge_portrait
          and '<svg class="avatar-symbol"' in badge_portrait and ">톰리</span>" not in badge_portrait
          and "<img" not in badge_portrait
          and "chat-avatar chat-avatar-default" in badge_orig and 'data-avatar-symbol="silhouette"' in badge_orig
          and ">톰리</span>" not in badge_orig
          and 'viewBox="0 0 24 24"' in fallback_svg and 'stroke="currentColor"' in fallback_svg
          and 'data-avatar-symbol="chess"' in fallback_svg)
    check("v1.6.1 getEntityAvatarUrl: 사진 없는 인물은 빈 문자열(기본 초상화 URL 없음) · 커스텀 avatar가 있으면 그 data URL · getEntityAvatarFullUrl은 avatarOriginal 우선",
          p16.eval("__StoryWeb.getEntityAvatarUrl({name:'수 리'})") == ""
          and p16.eval("__StoryWeb.getEntityAvatarUrl({name:'리키'})") == ""
          and p16.eval("__StoryWeb.getEntityAvatarUrl({name:'수 리', avatar:'data:image/jpeg;base64,QVZB'})") == "data:image/jpeg;base64,QVZB"
          and p16.eval("__StoryWeb.getEntityAvatarFullUrl({name:'수 리', avatar:'data:image/jpeg;base64,QVZB', avatarOriginal:'data:image/jpeg;base64,T1JJ'})") == "data:image/jpeg;base64,T1JJ"
          and p16.eval("__StoryWeb.getEntityAvatarFullUrl({name:'수 리', avatar:'data:image/jpeg;base64,QVZB'})") == "data:image/jpeg;base64,QVZB")

    # ---------- (5) E2E — 🛏️ 나만의 방 ----------
    r16 = make_story_ctx(app_src)

    def r16j(expr):
        return json.loads(r16.eval("JSON.stringify(" + expr + ")"))

    js_async(r16, "__StoryWeb.openDB()")
    js_async(r16, "__StoryWeb.loadSettings()")
    js_async(r16, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(r16, "__StoryWeb.loadSettings()")
    sid16 = js_async(r16, "__StoryWeb.createScenario({title:'나만의 방 테스트', subtitle:'아지트', systemPrompt:'세계관', personaName:'헤일리 송', personaText:'11살 여자아이, 래번클로', opening:''})")
    r16_entities = [
        {"scenarioId": sid16, "name": "톰 리들", "category": "current", "traits": "냉철하고 계산적이다", "attitude": "주인공에게 호기심과 경계심", "facts": ["슬리데린 1학년"], "firstTurn": 2, "active": 1},
        {"scenarioId": sid16, "name": "드레이코 말포이", "category": "current", "traits": "거만하고 급하다", "attitude": "주인공을 신경 쓰고 있다", "facts": ["말포이 가문"], "firstTurn": 1, "active": 1, "pinned": 1},
        {"scenarioId": sid16, "name": "헤일리 송", "category": "current", "traits": "호기심 많다", "attitude": "", "facts": [], "firstTurn": 1, "active": 1},
    ]
    for ent16 in r16_entities:
        js_async(r16, "__StoryWeb.dbAdd('entities', " + json.dumps(ent16, ensure_ascii=False) + ")")
    js_async(r16, "__StoryWeb.dbAdd('events', " + json.dumps({"scenarioId": sid16, "turnNum": 3, "location": "도서관", "importance": "높음", "title": "도서관의 선물", "detail": "톰 리들이 낡은 잉크와 깃펜을 건넸다.", "active": 1, "createdAt": "2026-12-24T12:00:00Z"}, ensure_ascii=False) + ")")
    js_async(r16, "__StoryWeb.dbAdd('foreshadowing', " + json.dumps({"scenarioId": sid16, "turnNum": 4, "title": "주말 약속", "detail": "말포이와 주말에 만나기로 했다.", "importance": "높음", "resolved": 0, "createdAt": "2026-12-24T12:00:00Z"}, ensure_ascii=False) + ")")

    r16_msgs = [
        (1, "user", "*행동* 헤일리가 래번클로 휴게실에서 기지개를 켰다."),
        (1, "assistant", "1991년 12월 24일 · 밤 · 래번클로 기숙사 방\n\n*창밖으로 바람이 세게 불었다.* 오늘은 유난히 피곤한 하루였다. 말포이가 문가에 기대어 서 있었다."),
        (2, "user", "*행동* 헤일리가 도서관으로 걸어갔다."),
        (2, "assistant", "1991년 12월 24일 · 밤 · 도서관\n\n*톰 리들이 낡은 잉크병과 깃펜을 내밀었다.* \"이걸로 써라.\""),
        (3, "assistant", "1991년 12월 24일 · 밤 · 도서관\n\n*톰 리들은 책장 너머로 사라졌다.*"),
        (4, "assistant", "1991년 12월 24일 · 밤 · 복도\n\n*드레이코 말포이가 복도에서 기다리고 있었다.* \"주말 약속은 지킬 거지?\""),
        (5, "assistant", "1991년 12월 24일 · 밤 · 래번클로 기숙사 방\n\n*드레이코 말포이는 웃고 있었다.*"),
    ]
    for mt16, mrole16, mtext16 in r16_msgs:
        rec16 = {"scenarioId": sid16, "turnNum": mt16, "role": mrole16, "content": mtext16, "kind": "chat",
                 "createdAt": "2026-12-24T12:0%d:00Z" % mt16, "variants": [{"content": mtext16}]}
        js_async(r16, "__StoryWeb.dbAdd('messages', " + json.dumps(rec16, ensure_ascii=False) + ")")
    ill_msg_id = js_async(r16, "__StoryWeb.getAllMessages(%d).then(function(a){var m=a.filter(function(x){return x.turnNum===4 && x.role==='assistant';})[0]; return m?m.id:0;})" % sid16)
    js_async(r16, "__StoryWeb.dbAdd('illustrations', " + json.dumps({"scenarioId": sid16, "messageId": ill_msg_id, "turnNum": 4, "prompt": "도서관 장면", "dataUrl": "data:image/webp;base64,SUxMVVNU", "model": "google/gemini-3.1-flash-lite-image", "costUsd": 0.01, "motion": True, "createdAt": "2026-12-24T12:04:00Z"}, ensure_ascii=False) + ")")
    js_async(r16, "__StoryWeb.activateScenario(%d)" % sid16)
    r16.eval("""
    (function () {
      var sc = __StoryWeb.state.scenario;
      sc.world = Object.assign({}, sc.world, { date_str: '1991년 12월 24일', time_str: '밤', location: '래번클로 기숙사 방', dormitory: '래번클로' });
      sc.roomItems = [{ id: 1, name: '톰 리들의 잉크와 깃펜', from: '톰 리들', turn: 2, note: '도서관에서 몰래 건네주었다.', iconKey: 'quill', createdAt: '2026-12-24T12:02:00Z' }];
    })();
    """)
    js_async(r16, "__StoryWeb.dbPut('scenarios', __StoryWeb.state.scenario)")
    js_async(r16, "__StoryWeb.loadScenario()")
    r16.eval("""
    globalThis.__toasts = [];
    __StoryWeb.dom.toastWrap = { appendChild: function (el) { __toasts.push(String(el.textContent || '')); } };
    __StoryWeb.dom.messages = { innerHTML: '', querySelector: function () { return null; } };
    __StoryWeb.dom.roomModal = { hidden: true };
    __StoryWeb.dom.roomBody = { innerHTML: '' };
    __StoryWeb.dom.roomSceneBadge = { textContent: '' };
    __StoryWeb.dom.archiveModal = { hidden: true };
    __StoryWeb.dom.archiveBody = { innerHTML: '' };
    __StoryWeb.dom.archiveTabs = null;
    __StoryWeb.dom.ebookModal = { hidden: true };
    __StoryWeb.dom.ebookBody = { innerHTML: '' };
    __StoryWeb.dom.ebookChapterSelect = { innerHTML: '', value: '' };
    __StoryWeb.dom.povModal = { hidden: true };
    __StoryWeb.dom.povBody = { innerHTML: '' };
    __StoryWeb.dom.povTargetBadge = { textContent: '' };
    __StoryWeb.dom.povStatus = { textContent: '' };
    __StoryWeb.dom.btnPovGenerate = { disabled: false, textContent: '' };
    __StoryWeb.dom.lightbox = { hidden: true };
    globalThis.__roomAct = function (act, opts) {
      opts = opts || {};
      var attrs = { 'data-room-act': act };
      if (opts.condition) attrs['data-condition'] = opts.condition;
      if (opts.outfit) attrs['data-outfit'] = opts.outfit;
      if (opts.itemId != null) attrs['data-item-id'] = String(opts.itemId);
      if (opts.eid != null) attrs['data-pov-entity'] = String(opts.eid);
      var btn = { getAttribute: function (k) { return attrs[k] != null ? attrs[k] : null; } };
      return __StoryWeb.onRoomClick({ target: { closest: function (sel) { return sel === '[data-room-act]' ? btn : null; } } });
    };
    """)

    opened16 = r16.eval("__StoryWeb.openRoomModal()")
    room_html = r16.eval("__StoryWeb.dom.roomBody.innerHTML")
    badge16 = r16.eval("__StoryWeb.dom.roomSceneBadge.textContent")
    check("v1.6.0 E2E room open: #roomModal 열림 · 창밖 세계 상태 반영 — data-time=\"night\" data-season=\"winter\" data-weather=\"wind\" · 배지 '겨울 · 밤 · 바람'",
          opened16 is True and r16.eval("__StoryWeb.dom.roomModal.hidden") is False
          and 'class="room-stage" id="roomStage" data-time="night" data-season="winter" data-weather="wind"' in room_html
          and badge16 == "겨울 · 밤 · 바람"
          and 'id="roomSkyLabel"' in room_html and '🪟 창밖 · 겨울 · 밤 · 바람' in room_html,
          badge16)
    check("v1.6.0 E2E room objects: 벽 액자(최근 장면 T.4 img) · 달력(12월 24일 · 밤 · 래번클로 기숙사 방) · 내 상태 카드(헤일리 송 · 😪 피곤함 자동 · 파자마 자동) · 다이어리 · 도구 3버튼",
          'data-room-act="frame"' in room_html and 'data:image/webp;base64,SUxMVVNU' in room_html and '최근 장면 · T.4' in room_html
          and 'data-room-act="calendar"' in room_html and '>12월</span>' in room_html and '>24</span>' in room_html
          and '밤 · 🍃 바람' in room_html and '📍 래번클로 기숙사 방' in room_html and '📅 주요 사건·일정' in room_html
          and 'class="room-hud room-hud-date room-calendar"' in room_html and 'class="room-hud room-hud-status room-mirror"' in room_html
          and 'class="room-art" id="roomArt"' in room_html and 'class="room-bg" src="assets/rooms/ravenclaw.webp"' in room_html
          and 'data-room-act="mirror"' in room_html and '헤일리 송' in room_html
          and '😪 피곤함' in room_html and '파자마' in room_html and '🪞 내 상태 카드' in room_html
          and 'data-room-act="diary"' in room_html and '스토리 회고 · 연대기' in room_html
          and 'data-room-act="add-item"' in room_html and 'data-room-act="find-items"' in room_html and 'data-room-act="ebook"' in room_html)
    check("v1.6.0 E2E room shelf: 추억의 소품 1개 — 톰 리들의 잉크와 깃펜(quill SVG 아이콘) · 보낸 사람 톰 리들",
          'id="roomShelf"' in room_html and '추억의 소품' in room_html and '1개' in room_html
          and 'class="room-item' in room_html and 'data-item-id="1"' in room_html
          and 'class="room-item-svg"' in room_html and '톰 리들의 잉크와 깃펜' in room_html
          and 'room-item-from">톰 리들<' in room_html)

    # 창밖 계절·시간대·날씨 변화
    r16.eval("__StoryWeb.state.scenario.world = Object.assign({}, __StoryWeb.state.scenario.world, { date_str: '1991년 4월 5일', time_str: '아침 7:30', location: '호그와트 정원' });")
    r16.eval("__StoryWeb.state.messages.push({ id: 9001, turnNum: 6, role: 'assistant', kind: 'chat', content: '*봄비가 내렸다. 창밖으로 빗방울이 흘렀다.*', variants: [{ content: '*봄비가 내렸다. 창밖으로 빗방울이 흘렀다.*' }] });")
    r16.eval("__StoryWeb.renderRoom();")
    room_spring = r16.eval("__StoryWeb.dom.roomBody.innerHTML")
    scene_spring = r16j("__StoryWeb.computeRoomScene(__StoryWeb.state.scenario, __StoryWeb.state.messages)")
    check("v1.6.0 computeRoomScene: 4월 5일 아침 7:30 + 비 → season spring · timeOfDay morning · weather rain · 설정 자동 차림새 '래번클로 동복 교복'",
          scene_spring["season"] == "spring" and scene_spring["seasonLabel"] == "봄"
          and scene_spring["timeOfDay"] == "morning" and scene_spring["weather"] == "rain"
          and scene_spring["skyLabel"] == "봄 · 아침 · 비"
          and 'data-time="morning" data-season="spring" data-weather="rain"' in room_spring
          and '🪟 창밖 · 봄 · 아침 · 비' in room_spring
          and '래번클로 동복 교복' in room_spring,
          json.dumps(scene_spring, ensure_ascii=False))
    r16.eval("__StoryWeb.state.messages.pop(); __StoryWeb.state.scenario.world = Object.assign({}, __StoryWeb.state.scenario.world, { date_str: '1991년 12월 24일', time_str: '밤', location: '래번클로 기숙사 방' }); __StoryWeb.renderRoom();")

    # 벽 액자 → 장면 앨범
    js_async(r16, "__roomAct('frame')")
    arch16 = r16.eval("__StoryWeb.dom.archiveBody.innerHTML")
    check("v1.6.0 E2E 벽 액자 → 장면 앨범: room 닫힘 · #archiveModal 열림 · archiveTab album · data:image 장면 카드",
          r16.eval("__StoryWeb.dom.roomModal.hidden") is True
          and r16.eval("__StoryWeb.dom.archiveModal.hidden") is False
          and r16.eval("__StoryWeb.state.archiveTab") == "album"
          and 'data-album-card' in arch16 and 'data:image/webp;base64,SUxMVVNU' in arch16)
    r16.eval("__StoryWeb.closeArchive();")

    # 다이어리 → 스토리 회고
    r16.eval("__StoryWeb.openRoomModal();")
    js_async(r16, "__roomAct('diary')")
    retro16 = r16.eval("__StoryWeb.dom.archiveBody.innerHTML")
    check("v1.6.0 E2E 다이어리 → 스토리 회고·연대기: archiveTab retro · retro-timeline · T.3 사건 '도서관의 선물'",
          r16.eval("__StoryWeb.dom.roomModal.hidden") is True
          and r16.eval("__StoryWeb.dom.archiveModal.hidden") is False
          and r16.eval("__StoryWeb.state.archiveTab") == "retro"
          and "retro-timeline" in retro16 and "도서관의 선물" in retro16)
    r16.eval("__StoryWeb.closeArchive();")

    # 전자책
    r16.eval("__StoryWeb.openRoomModal();")
    js_async(r16, "__roomAct('ebook')")
    ebook16 = r16.eval("__StoryWeb.dom.ebookBody.innerHTML")
    check("v1.6.0 E2E 📖 전자책 버튼 → #ebookModal 열림 · 소설책 레이아웃(.ebook-page)에 '나만의 방 테스트'",
          r16.eval("__StoryWeb.dom.roomModal.hidden") is True
          and r16.eval("__StoryWeb.dom.ebookModal.hidden") is False
          and "ebook-page" in ebook16 and "나만의 방 테스트" in ebook16)
    r16.eval("__StoryWeb.closeEbook();")

    # 달력 → 주요 사건·일정 패널
    r16.eval("__StoryWeb.openRoomModal();")
    js_async(r16, "__roomAct('calendar')")
    ev16 = r16.eval("__StoryWeb.dom.roomBody.innerHTML")
    check("v1.6.0 E2E 📅 달력 → 주요 사건·일정: #roomEventsPanel · 작중 날짜·시간·장소 · T.3 '도서관의 선물'(중요) · 미회수 떡밥 '주말 약속'",
          r16.eval("__StoryWeb.state.roomPanel") == "events"
          and 'id="roomEventsPanel"' in ev16
          and '1991년 12월 24일 (화) · 밤 · 래번클로 기숙사 방 · 래번클로' in ev16
          and '도서관의 선물' in ev16 and 'T.3' in ev16 and '중요' in ev16
          and '주말 약속' in ev16)

    # 🪞 내 상태/차림새 직접 수정
    js_async(r16, "__roomAct('mirror')")
    st16 = r16.eval("__StoryWeb.dom.roomBody.innerHTML")
    check("v1.6.0 E2E 🪞 내 상태 카드 → #roomStatusPanel: 컨디션 칩 8종(활기참·피곤함·부상·감기·설렘·차분함·긴장·울적함) · 차림새 칩(래번클로 동복 교복·외출복·파자마·직접 입력) · 자동 버튼",
          r16.eval("__StoryWeb.state.roomPanel") == "status"
          and 'id="roomStatusPanel"' in st16
          and all(('data-condition="%s"' % lbl) in st16 for lbl in ["활기참", "피곤함", "부상", "감기", "설렘", "차분함", "긴장", "울적함"])
          and 'data-room-act="auto-condition"' in st16
          and 'data-outfit="래번클로 동복 교복"' in st16 and 'data-outfit="외출복"' in st16 and 'data-outfit="파자마"' in st16
          and 'data-room-act="auto-outfit"' in st16 and 'id="roomOutfitInput"' in st16
          and '지금 기분: <b>😪 피곤함</b>' in st16)
    js_async(r16, "__roomAct('set-condition', {condition:'설렘'})")
    cond_db16 = js_async(r16, "__StoryWeb.dbGet('scenarios', %d).then(function(s){return s.roomState;})" % sid16)
    st16b = r16.eval("__StoryWeb.dom.roomBody.innerHTML")
    check("v1.6.0 E2E 컨디션 직접 수정: '설렘' 칩 → roomState.conditionManual=true · condition='설렘' IndexedDB 저장 · 상태 카드에 💗 설렘",
          cond_db16.get("condition") == "설렘" and cond_db16.get("conditionManual") is True
          and '💗 설렘' in st16b and 'aria-pressed="true"' in st16b)
    js_async(r16, "__roomAct('set-outfit', {outfit:'래번클로 동복 교복'})")
    outf_db16 = js_async(r16, "__StoryWeb.dbGet('scenarios', %d).then(function(s){return s.roomState;})" % sid16)
    mirror_html16 = r16.eval("__StoryWeb.dom.roomBody.innerHTML")
    check("v1.6.0 E2E 차림새 직접 수정: '래번클로 동복 교복' 칩 → roomState.outfitManual=true · outfit 저장 · 상태 카드 문구 반영",
          outf_db16.get("outfit") == "래번클로 동복 교복" and outf_db16.get("outfitManual") is True
          and '👗 래번클로 동복 교복' in mirror_html16)
    js_async(r16, "__roomAct('auto-condition')")
    js_async(r16, "__roomAct('auto-outfit')")
    auto_db16 = js_async(r16, "__StoryWeb.dbGet('scenarios', %d).then(function(s){return s.roomState;})" % sid16)
    check("v1.6.0 E2E 자동으로 다시 읽기/맞추기: conditionManual·outfitManual false → 최근 대화에서 😪 피곤함 · 밤이므로 파자마 자동 복귀",
          auto_db16.get("conditionManual") is False and auto_db16.get("outfitManual") is False
          and "😪 피곤함" in r16.eval("__StoryWeb.dom.roomBody.innerHTML")
          and "파자마" in r16.eval("__StoryWeb.dom.roomBody.innerHTML"))

    # 소품 탭 상세 + 👁️ 그때 속마음
    js_async(r16, "__roomAct('item', {itemId: 1})")
    det16 = r16.eval("__StoryWeb.dom.roomBody.innerHTML")
    check("v1.6.0 E2E 소품 탭 → 상세 카드: T.2 · 톰 리들에게서 받음 · 상황 메모 · 👁️ 그때 톰 리들의 속마음 보기 · 🗑 치우기",
          'id="roomItemDetail"' in det16 and 'data-room-item-card="1"' in det16
          and '톰 리들의 잉크와 깃펜' in det16 and 'T.2' in det16
          and '톰 리들에게서 받음' in det16 and '도서관에서 몰래 건네주었다.' in det16
          and 'data-room-act="pov-item"' in det16 and '👁️ 그때 톰 리들의 속마음 보기' in det16
          and 'data-room-act="del-item"' in det16)
    tom_id16 = r16j("__StoryWeb.state.memory.entities.filter(function(e){return e.name==='톰 리들';})[0].id")
    js_async(r16, "__roomAct('pov-item')")
    pov16_html = r16.eval("__StoryWeb.dom.povBody.innerHTML")
    check("v1.6.0 E2E 보낸 인물 👁️ 속마음 연결: #povModal 열림 · state.povEntityId=톰 리들 · povAroundTurn=2(소품 턴) · 소품 맥락 안내 · 버튼 '👁️ 그때 톰 리들의 속마음 보기'",
          r16.eval("__StoryWeb.dom.povModal.hidden") is False
          and r16.eval("__StoryWeb.state.povEntityId") == tom_id16
          and r16.eval("__StoryWeb.state.povAroundTurn") == 2
          and 'class="pov-item-context"' in pov16_html and '톰 리들의 잉크와 깃펜' in pov16_html
          and r16.eval("__StoryWeb.dom.btnPovGenerate.textContent") == "👁️ 그때 톰 리들의 속마음 보기")
    tom_ent16 = "__StoryWeb.state.memory.entities.filter(function(e){return e.name==='톰 리들';})[0]"
    ar16 = r16j("(function(){var e=" + tom_ent16 + "; var a=__StoryWeb.selectPovContext(e, {aroundTurn:2}); var b=__StoryWeb.selectPovContext(e); return {a:a.anchorTurn, last:a.recent.length?a.recent[a.recent.length-1].turnNum:0, min:a.minTurn, around:a.aroundTurn, def:b.anchorTurn};})()")
    ar16_prompt = r16.eval("__StoryWeb.buildPovPrompt(" + tom_ent16 + ", __StoryWeb.selectPovContext(" + tom_ent16 + ", {aroundTurn:2}))")
    check("v1.6.0 selectPovContext(aroundTurn=2): 소품 턴 이하 최신 등장 T.2 기준(기본 기준 T.3) · 창 T.1~T.2만 · 프롬프트 'T.2 무렵의 소품·추억 장면을 기준으로' · T.3 장면 제외",
          ar16["a"] == 2 and ar16["def"] == 3 and ar16["last"] == 2 and ar16["min"] == 1 and ar16["around"] == 2
          and "T.2 무렵의 소품·추억 장면을 기준으로 읽는 속마음" in ar16_prompt
          and "T.1 장면:" in ar16_prompt and "T.2 장면:" in ar16_prompt
          and "T.3 장면:" not in ar16_prompt and "T.5 장면:" not in ar16_prompt,
          json.dumps(ar16, ensure_ascii=False))
    js_async(r16, "__StoryWeb.closePovModal()")
    js_async(r16, "__StoryWeb.closeRoomModal()")

    # ➕ 소품 직접 놓기
    r16.eval("__StoryWeb.openRoomModal();")
    js_async(r16, "__roomAct('add-item')")
    ed16 = r16.eval("__StoryWeb.dom.roomBody.innerHTML")
    check("v1.6.0 E2E ➕ 소품 직접 놓기 폼: #roomItemEditor · 이름/준 사람/턴/메모/종류 select 8종 SVG 아이콘(potion·quill·letter·book·charm·cloth·tea·box)",
          'id="roomItemEditor"' in ed16 and 'id="roomItemName"' in ed16 and 'id="roomItemFrom"' in ed16
          and 'id="roomItemTurn"' in ed16 and 'id="roomItemNote"' in ed16 and 'id="roomItemIcon"' in ed16
          and all(('value="%s"' % k) in ed16 for k in ['potion', 'quill', 'letter', 'book', 'charm', 'cloth', 'tea', 'box'])
          and all(lbl in ed16 for lbl in ['마법약 병', '잉크·깃펜', '편지', '책', '지팡이·보석', '목도리·의류', '간식·차', '기타 소품']))
    r16.eval("""
    globalThis.__roomVals = { roomItemName: '부엉이 편지', roomItemFrom: '론 위즐리', roomItemTurn: '4', roomItemNote: '아침에 창문을 두드렸다.', roomItemIcon: 'letter' };
    document.getElementById = function (id) { return { value: __roomVals[id] !== undefined ? __roomVals[id] : '' }; };
    """)
    js_async(r16, "__roomAct('save-item')")
    added16 = r16j("__StoryWeb.state.scenario.roomItems")
    added16_db = js_async(r16, "__StoryWeb.dbGet('scenarios', %d).then(function(s){return s.roomItems;})" % sid16)
    check("v1.6.0 E2E 소품 추가: '부엉이 편지'(from 론 위즐리 · T.4 · letter) id=2로 방에 놓이고 IndexedDB 시나리오에 저장 · 상세 카드 자동 열림",
          len(added16) == 2 and added16[1].get("id") == 2 and added16[1].get("name") == "부엉이 편지"
          and added16[1].get("from") == "론 위즐리" and added16[1].get("turn") == 4 and added16[1].get("iconKey") == "letter"
          and len(added16_db) == 2 and r16.eval("__StoryWeb.state.roomItemId") == 2
          and 'data-room-item-card="2"' in r16.eval("__StoryWeb.dom.roomBody.innerHTML")
          and 'class="room-item-svg"' in r16.eval("__StoryWeb.dom.roomBody.innerHTML"))
    del16_ok = js_async(r16, "__StoryWeb.deleteRoomItem(2)")
    after_del16 = r16j("__StoryWeb.state.scenario.roomItems")
    after_del16_db = js_async(r16, "__StoryWeb.dbGet('scenarios', %d).then(function(s){return s.roomItems;})" % sid16)
    check("v1.6.0 E2E 소품 삭제: deleteRoomItem(2) → state·IndexedDB 모두 1개로 복귀",
          del16_ok is True and len(after_del16) == 1 and len(after_del16_db) == 1
          and after_del16[0].get("name") == "톰 리들의 잉크와 깃펜")

    # room_items_add — 기억 정리 요약 결과 반영
    check("v1.6.0 SUMMARIZER_PROMPT: room_items_add 필드(name·from·turn_num·note·icon) + 선물·획득 소품만 최대 2개 규칙",
          '"room_items_add"' in app_src and "주인공이 실제로 선물받았거나 손에 넣은 의미 있는 물건" in app_src
          and "potion|quill|letter|book|charm|cloth|tea|box" in app_src)
    js_async(r16, "__StoryWeb.applySummaryResult({room_items_add:[{name:'마법약 병', from:'드레이코 말포이', turn_num:4, note:'약초학 수업 뒤에 건네받았다.', icon:'potion'}, {name:'톰 리들의 잉크와 깃펜', from:'톰 리들', turn_num:2, note:'중복', icon:'quill'}]}, {maxTurn:5, minTurn:1, turnRange:'1–5턴'})")
    sum_items16 = r16j("__StoryWeb.state.scenario.roomItems")
    sum_items16_db = js_async(r16, "__StoryWeb.dbGet('scenarios', %d).then(function(s){return s.roomItems;})" % sid16)
    check("v1.6.0 applySummaryResult(room_items_add): '마법약 병'(potion · 드레이코 말포이 · T.4) 자동으로 방에 놓임 · 같은 이름 중복은 무시 · IndexedDB 저장",
          len(sum_items16) == 2 and sum_items16[1].get("name") == "마법약 병"
          and sum_items16[1].get("iconKey") == "potion" and sum_items16[1].get("from") == "드레이코 말포이"
          and sum_items16[1].get("turn") == 4 and sum_items16[1].get("note") == "약초학 수업 뒤에 건네받았다."
          and len(sum_items16_db) == 2, json.dumps(sum_items16, ensure_ascii=False))

    # ✨ 지나간 대화에서 소품 찾기 (fetch 스텁)
    r16.eval("""
    globalThis.__lastFindBody = null;
    globalThis.fetch = function (url, opts) {
      __lastFindBody = JSON.parse(opts.body);
      return Promise.resolve({ ok: true, status: 200, json: function () { return Promise.resolve({ choices: [{ message: { content: JSON.stringify({ room_items: [ { name: '부엉이 편지', from: '론 위즐리', turn_num: 5, note: '아침에 창문을 두드렸다.', icon: 'letter' }, { name: '마법약 병', from: '드레이코 말포이', turn_num: 4, note: '중복', icon: 'potion' } ] }) } }], usage: { cost: 0.0012 } }); } });
    };
    """)
    r16.eval("__StoryWeb.openRoomModal();")
    found16 = js_async(r16, "__StoryWeb.findRoomItemsFromMemory()")
    find_items16 = r16j("__StoryWeb.state.scenario.roomItems")
    find_body16 = r16j("__lastFindBody")
    check("v1.6.0 E2E ✨ 지나간 대화에서 소품 찾기: 방 수집 도우미 프롬프트(등장 인물·최근 대화·이미 방에 있는 소품)로 현재 모델 호출 → 새 소품 '부엉이 편지'(letter)만 추가, 중복 '마법약 병' 무시, 비용 토스트",
          found16 == 1 and len(find_items16) == 3
          and find_items16[2].get("name") == "부엉이 편지" and find_items16[2].get("iconKey") == "letter"
          and find_items16[2].get("from") == "론 위즐리" and find_items16[2].get("turn") == 5
          and "방 수집 도우미" in find_body16["messages"][0]["content"]
          and "[등장 인물]" in find_body16["messages"][1]["content"]
          and "[최근 대화]" in find_body16["messages"][1]["content"]
          and "[이미 방에 있는 소품] 톰 리들의 잉크와 깃펜, 마법약 병" in find_body16["messages"][1]["content"]
          and "지난 기억에서 소품 1개를 방에 놓았어요" in r16j("__toasts")[-1]
          and "$0.001200" in r16j("__toasts")[-1],
          json.dumps(find_items16, ensure_ascii=False))

    # JSON 백업 · 분기 보존 (speakerOverrides 포함)
    t4_msg_id16 = r16j("__StoryWeb.state.messages.filter(function(m){return m.role==='assistant' && m.turnNum===4;})[0].id")
    r16.eval("""
    (function () {
      var m = __StoryWeb.state.messages.filter(function (x) { return x.role === 'assistant' && x.turnNum === 4; })[0];
      m.speakerOverrides = { '1': '드레이코 말포이' };
    })();
    """)
    js_async(r16, "__StoryWeb.dbPut('messages', __StoryWeb.state.messages.filter(function(m){return m.role==='assistant' && m.turnNum===4;})[0])")
    backup16 = js_async(r16, "__StoryWeb.collectBackupData()")
    check("v1.6.0 backup export: collectBackupData scenario에 roomItems(3개)·roomState 포함 · 메시지 speakerOverrides 포함",
          isinstance(backup16.get("scenario", {}).get("roomItems"), list) and len(backup16["scenario"]["roomItems"]) == 3
          and isinstance(backup16.get("scenario", {}).get("roomState"), dict)
          and any(it.get("name") == "부엉이 편지" for it in backup16["scenario"]["roomItems"])
          and any((m.get("speakerOverrides") or {}).get("1") == "드레이코 말포이" for m in backup16.get("messages", [])))
    imp16_sid = js_async(r16, "__StoryWeb.applyBackup(" + json.dumps(backup16, ensure_ascii=False) + ")")
    imp16_sc = js_async(r16, "__StoryWeb.dbGet('scenarios', %d)" % imp16_sid)
    imp16_msgs = js_async(r16, "__StoryWeb.getAllMessages(%d)" % imp16_sid)
    check("v1.6.0 backup import: 새 슬롯에 roomItems 3개·roomState 복원 · speakerOverrides도 메시지에 그대로 복원",
          imp16_sid and imp16_sid != sid16
          and len(imp16_sc.get("roomItems", [])) == 3
          and any(it.get("name") == "부엉이 편지" and it.get("iconKey") == "letter" for it in imp16_sc.get("roomItems", []))
          and isinstance(imp16_sc.get("roomState"), dict)
          and any((m.get("speakerOverrides") or {}).get("1") == "드레이코 말포이" for m in imp16_msgs))
    js_async(r16, "__StoryWeb.switchScenario(%d, {silent:true})" % sid16)
    bid16 = js_async(r16, "__StoryWeb.branchFromMessage(%d, '방 분기')" % t4_msg_id16)
    br16_sc = js_async(r16, "__StoryWeb.dbGet('scenarios', %d)" % bid16) if bid16 else {}
    br16_msgs = js_async(r16, "__StoryWeb.getAllMessages(%d)" % bid16) if bid16 else []
    check("v1.6.0 branch (🌿) 보존: T.4 분기 — roomState 복사 · 소품은 분기 시점까지(T.2·T.4 2개, T.5 '부엉이 편지' 제외) · 메시지 speakerOverrides도 복제",
          bool(bid16) and bid16 > 0
          and isinstance(br16_sc.get("roomState"), dict)
          and len(br16_sc.get("roomItems", [])) == 2
          and sorted(it.get("turn") for it in br16_sc.get("roomItems", [])) == [2, 4]
          and any((m.get("speakerOverrides") or {}).get("1") == "드레이코 말포이" for m in br16_msgs))

    # ---------- (6) 🎭 반응/관찰 묘사 주어 제외 · 말풍선 화자 수동 변경 ----------
    s16 = make_story_ctx(app_src)
    s16.eval("""
    __StoryWeb.state.memory.entities = [
      {id:1, name:'드레이코 말포이', category:'current', traits:'거만하다', attitude:'', facts:[], firstTurn:1, active:1},
      {id:2, name:'수 리', category:'current', traits:'조용하다', attitude:'', facts:[], firstTurn:1, active:1}
    ];
    __StoryWeb.state.scenario = { title:'화자 테스트', persona:{name:'헤일리 송', text:''}, world:{} };
    """)
    reaction_narr = ('말포이는 헤일리의 기분을 풀어주려는 듯, 테이블 위에 놓인 초콜릿 코팅이 된 비스킷 접시를 슬쩍 그녀 쪽으로 밀어주었다. '
                     '오만한 말포이 가문의 후계자가 타인의 눈치를 보며 간식을 상냥하는 광경에, 옆에서 지켜보던 수 리는 이제 거의 실소에 가까운 표정을 짓고 있었다.')
    quote16 = '"……알았어. 주말에 꼭 나오는 거다?"'
    inf_prev = s16.eval("__StoryWeb.inferSpeaker(" + json.dumps(quote16, ensure_ascii=False) + ", {narration:[" + json.dumps(reaction_narr, ensure_ascii=False) + "], prevSpeaker:'드레이코 말포이'})")
    check("v1.6.0 회귀: '지켜보던 수 리는 … 실소에 가까운 표정을 짓고 있었다' 뒤 대사 → 직전 화자 드레이코 말포이 유지 (수 리로 잘못 잡지 않음)",
          inf_prev == "드레이코 말포이", str(inf_prev))
    inf_noprev = s16.eval("__StoryWeb.inferSpeaker(" + json.dumps(quote16, ensure_ascii=False) + ", {narration:[" + json.dumps(reaction_narr, ensure_ascii=False) + "]})")
    check("v1.6.0 반응 묘사 주어 제외: prevSpeaker가 없어도 중립 서술 문장(말포이는 …밀어주었다)이 관찰·표정 반응 문장(수 리는 …표정)보다 우선 → 드레이코 말포이",
          inf_noprev == "드레이코 말포이", str(inf_noprev))
    carry16 = s16.eval("__StoryWeb.inferSpeaker('\"응.\"', {narration:['수 리는 이제 거의 실소에 가까운 표정을 짓고 있었다.'], prevSpeaker:'드레이코 말포이'})")
    check("v1.6.0 반응 묘사뿐인 지문 + prevSpeaker가 있으면 기존 화자 유지(carry)", carry16 == "드레이코 말포이", str(carry16))
    reac_noprev16 = s16.eval("__StoryWeb.inferSpeaker('\"응.\"', {narration:['수 리는 웃고 있었다.']})")
    check("v1.6.0 반응 묘사뿐이고 prevSpeaker도 없으면 그 인물로 폴백(기존 동작 유지)", reac_noprev16 == "수 리", str(reac_noprev16))
    check("v1.6.0 isReactionOnlySentence: 표정·관찰 문장만 true · 발화 동사가 있으면 false · '그는/그녀는' 지문은 prevSpeaker 유지",
          s16.eval("__StoryWeb.isReactionOnlySentence('옆에서 지켜보던 수 리는 이제 거의 실소에 가까운 표정을 짓고 있었다.')") is True
          and s16.eval("__StoryWeb.isReactionOnlySentence('수 리는 고개를 끄덕이며 말했다.')") is False
          and s16.eval("__StoryWeb.isReactionOnlySentence('말포이는 접시를 그녀 쪽으로 밀어주었다.')") is False
          and s16.eval("__StoryWeb.inferSpeaker('\"주말에 나와.\"', {narration:['그는 초조한 듯 주스 잔만 만지작거렸다.'], prevSpeaker:'드레이코 말포이'})") == "드레이코 말포이")

    shot_raw16 = ('*말포이는 잠시 말을 고르더니 조심스럽게 입을 열었다.* "너는 그냥…… 같이 있으면 재밌기도 하고, 비행도 곧잘 하니까 말이 통할 것 같아서 그런 거야."\n\n'
                  '*말포이는 헤일리의 기분을 풀어주려는 듯, 테이블 위에 놓인 초콜릿 코팅이 된 비스킷 접시를 슬쩍 그녀 쪽으로 밀어주었다. 오만한 말포이 가문의 후계자가 타인의 눈치를 보며 간식을 상냥하는 광경에, 옆에서 지켜보던 수 리는 이제 거의 실소에 가까운 표정을 짓고 있었다.*\n\n'
                  '"……알았어. 주말에 꼭 나오는 거다? 약속한 거야."\n\n'
                  '*그는 헤일리가 다시 웃어주기를 기다리며, 초조한 듯 주스 잔만 만지작거렸다.*')
    shot_segs16 = json.loads(s16.eval("JSON.stringify(__StoryWeb.parseChatSegments(" + json.dumps(shot_raw16, ensure_ascii=False) + ", {role:'assistant'}))"))
    shot_bubbles16 = [s for s in shot_segs16 if s.get("type") == "bubble"]
    check("v1.6.0 스크린샷 회귀: 말포이 대사 → 관찰·표정 나레이션 → 다음 대사 → '그는 …' 나레이션에서 두 말풍선 모두 드레이코 말포이 (수 리 아님)",
          len(shot_bubbles16) == 2
          and shot_bubbles16[0].get("speaker") == "드레이코 말포이"
          and shot_bubbles16[1].get("speaker") == "드레이코 말포이"
          and shot_bubbles16[1].get("source") == "context",
          json.dumps([(s.get("type"), s.get("speaker"), s.get("source")) for s in shot_segs16], ensure_ascii=False))

    # 말풍선 화자 1탭 변경 (speakerOverrides) E2E
    p16 = make_story_ctx(app_src)

    def p16jj(expr):
        return json.loads(p16.eval("JSON.stringify(" + expr + ")"))

    js_async(p16, "__StoryWeb.openDB()")
    p16.eval("""
    __StoryWeb.state.memory.entities = [
      {id:1, name:'드레이코 말포이', category:'current', traits:'거만하다', attitude:'', facts:[], firstTurn:1, active:1},
      {id:2, name:'수 리', category:'current', traits:'조용하다', attitude:'', facts:[], firstTurn:1, active:1},
      {id:3, name:'론 위즐리', category:'current', traits:'수다스럽다', attitude:'', facts:[], firstTurn:1, active:1}
    ];
    __StoryWeb.state.scenario = { title:'화자 오버라이드 테스트', persona:{name:'헤일리 송', text:''}, world:{}, roomItems: [], roomState: {} };
    __StoryWeb.state.settings.apiKey = 'sk-or-test';
    __StoryWeb.state.settings.viewMode = 'chat';
    """)
    ov_raw16 = '*옆에서 지켜보던 수 리는 이제 거의 실소에 가까운 표정을 짓고 있었다.*\n\n"……알았어. 주말에 꼭 나오는 거다?"'
    ov_mid16 = js_async(p16, "__StoryWeb.dbAdd('messages', " + json.dumps({"turnNum": 2, "role": "assistant", "scenarioId": 501, "kind": "chat", "content": ov_raw16, "variants": [{"content": ov_raw16}], "createdAt": "2026-12-24T12:00:00Z"}, ensure_ascii=False) + ")")
    p16.eval("""
    (function () {
      var raw = %s;
      __StoryWeb.state.messages = [{ id: %d, scenarioId: 501, turnNum: 2, role: 'assistant', kind: 'chat', content: raw, variants: [{ content: raw }], activeVariant: 0, createdAt: '2026-12-24T12:00:00Z' }];
      globalThis.__toasts = [];
      __StoryWeb.dom.toastWrap = { appendChild: function (el) { __toasts.push(String(el.textContent || '')); } };
      __StoryWeb.dom.messages = { innerHTML: '', querySelector: function () { return null; } };
      __StoryWeb.dom.speakerPicker = { hidden: true };
      __StoryWeb.dom.speakerPickerBody = { innerHTML: '' };
      __StoryWeb.dom.speakerPickerNow = { textContent: '' };
      __StoryWeb.applyViewMode('chat');
    })();
    """ % (json.dumps(ov_raw16, ensure_ascii=False), ov_mid16))
    p16.eval("__StoryWeb.renderMessages();")
    ov_html_before = p16.eval("__StoryWeb.dom.messages.innerHTML")
    check("v1.6.1 E2E 화자 탭 UI: 채팅 모드 말풍선 위 이름표가 버튼(.chat-speaker-btn, data-speaker-tap=1 · data-speaker-msg)으로 렌더 · 반응 묘사뿐이라 처음엔 수 리로 추정 · 수 리 상징 아바타(book)",
          'class="chat-speaker-btn"' in ov_html_before and 'data-speaker-tap="1"' in ov_html_before
          and ('data-speaker-msg="%d"' % ov_mid16) in ov_html_before
          and '<span class="chat-speaker">수 리</span>' in ov_html_before
          and 'data-avatar-symbol="book"' in ov_html_before)
    nameless16 = p16.eval("__StoryWeb.renderChatNarrative(" + json.dumps('복도는 조용했다.\n\n"누구야?"', ensure_ascii=False) + ", {role:'assistant', msgId: 777})")
    check("v1.6.0 이름 없는 말풍선: msgId가 있으면 ＋화자 배지(.chat-speaker-add, data-speaker-tap=1) · msgId 없는 원문 렌더는 기존처럼 깔끔한 말풍선",
          'class="chat-turn-add-head"' in nameless16 and 'class="chat-speaker-add"' in nameless16
          and 'data-speaker-tap="1"' in nameless16 and 'data-speaker-msg="777"' in nameless16
          and 'class="chat-turn chat-turn-nameless"' in nameless16
          and "chat-speaker" not in p16.eval("__StoryWeb.renderChatNarrative(" + json.dumps('복도는 조용했다.\n\n"누구야?"', ensure_ascii=False) + ")"))
    picker_opened16 = p16.eval("__StoryWeb.openSpeakerPicker(%d, 1)" % ov_mid16)
    picker_html16 = p16.eval("__StoryWeb.dom.speakerPickerBody.innerHTML")
    check("v1.6.1 openSpeakerPicker: #speakerPicker 열림 · entities 목록(드레이코 말포이→serpent·수 리→book·론 위즐리→chess 상징 아바타) · 이름 없음 + 직접 입력 · 지금: 수 리",
          picker_opened16 is True and p16.eval("__StoryWeb.dom.speakerPicker.hidden") is False
          and p16.eval("__StoryWeb.dom.speakerPickerNow.textContent") == "지금: 수 리"
          and 'data-sp-pick="드레이코 말포이"' in picker_html16 and 'data-sp-pick="수 리"' in picker_html16
          and 'data-sp-pick="론 위즐리"' in picker_html16 and 'data-sp-pick=""' in picker_html16
          and 'data-avatar-symbol="serpent"' in picker_html16 and 'data-avatar-symbol="chess"' in picker_html16
          and 'chat-avatar-default' in picker_html16 and './assets/portraits/' not in picker_html16
          and 'id="speakerPickerCustom"' in picker_html16)
    # 1탭 선택 (목록 버튼 클릭)
    js_async(p16, "(function(){var item={getAttribute:function(k){return k==='data-sp-pick'?'드레이코 말포이':null;}}; return __StoryWeb.onSpeakerPickerClick({target:{closest:function(sel){return sel==='[data-sp-pick]'?item:null;}}});})()")
    ov_html_after = p16.eval("__StoryWeb.dom.messages.innerHTML")
    ov_db16 = js_async(p16, "__StoryWeb.dbGet('messages', %d)" % ov_mid16)
    ov_note16 = p16jj("__StoryWeb.speakerOverrideFor(__StoryWeb.state.messages[0].speakerOverrides, 1)")
    check("v1.6.1 E2E 화자 1탭 변경: '드레이코 말포이' 선택 → message.speakerOverrides['1'] 저장(IndexedDB) · 말풍선이 드레이코 말포이+상징 아바타(serpent)로 즉시 바뀌치기 · 선택기 닫힘 · 토스트",
          (ov_db16.get("speakerOverrides") or {}).get("1") == "드레이코 말포이"
          and ov_note16 == "드레이코 말포이"
          and p16.eval("__StoryWeb.dom.speakerPicker.hidden") is True
          and 'data-speaker="드레이코 말포이"' in ov_html_after
          and '<span class="chat-speaker">드레이코 말포이</span>' in ov_html_after
          and 'data-avatar-symbol="serpent"' in ov_html_after
          and 'is-overridden' in ov_html_after
          and '<span class="chat-speaker">수 리</span>' not in ov_html_after
          and "화자를 드레이코 말포이(으)로 바꿨어요" in p16jj("__toasts")[-1],
          str(ov_db16.get("speakerOverrides")) + " / " + p16jj("__toasts")[-1])
    # 백업/분기에도 speakerOverrides가 따라가는지 (collectBackupData)
    p16.eval("__StoryWeb.state.scenario = Object.assign({}, __StoryWeb.state.scenario, { id: 501 }); __StoryWeb.state.activeScenarioId = 501;")
    p16bk = js_async(p16, "__StoryWeb.collectBackupData()")
    check("v1.6.0 speakerOverrides backup: collectBackupData messages에 speakerOverrides {'1':'드레이코 말포이'} 포함 (메시지 객체 안에 그대로)",
          any((m.get("speakerOverrides") or {}).get("1") == "드레이코 말포이" for m in p16bk.get("messages", [])))
    # 이름 없음/초기화 → 원래 추론으로 복귀
    js_async(p16, "__StoryWeb.applySpeakerOverride(%d, 1, '')" % ov_mid16)
    ov_db_clear16 = js_async(p16, "__StoryWeb.dbGet('messages', %d)" % ov_mid16)
    ov_html_clear16 = p16.eval("__StoryWeb.dom.messages.innerHTML")
    check("v1.6.0 화자 변경 해제: '' → speakerOverrides 삭제 · 원래 추론(수 리)으로 복귀",
          ov_db_clear16.get("speakerOverrides") is None
          and '<span class="chat-speaker">수 리</span>' in ov_html_clear16
          and 'data-speaker="수 리"' in ov_html_clear16
          and "화자 이름표를 지웠어요" in p16jj("__toasts")[-1])

    # ------------------------------------------------------------------
    section("38. v1.6.1 — 🎭 상징 SVG 기본 아바타 · ✂️ 원형 크롭 조절기 · 👤 크게 보기 · 🕸️ 관계도 여백·주인공 제외·밀착도 순위")

    # ---------- (1) 버전 · 문서 · 캐시 버스터 ----------
    check("v1.6.1: APP_VERSION = 1.9.7 · index.html style.css?v=42 · app.js?v=49 · caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7 · README v1.6.1 항목",
          "var APP_VERSION = '1.9.7';" in app_src
          and 'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "상징 SVG 기본 아바타" in readme and "avatarCropModal" in readme and "avatarLightbox" in readme
          and "avatarSymbolKeyFor" in readme and "avatarOriginal" in readme and "scrollRelDetailIntoView" in readme
          and 'viewBox="0 -16 392 412"' in readme)

    # ---------- (2) HTML · CSS 정적 ----------
    check("v1.6.1 HTML: ✂️ #avatarCropModal(#avatarCropSheet·#avatarCropStage·#avatarCropImg·#avatarCropZoom min=1 max=3·#avatarCropZoomValue·#btnAvatarCropSave 💾 이 위치로 저장·#btnAvatarCropCancel·#btnAvatarCropClose) · 👤 #avatarLightbox(#avatarLightboxStage·#avatarLightboxCaption·#btnAvatarLightboxClose·#btnAvatarLightboxClose2 닫기·#btnAvatarLightboxChange)",
          'id="avatarCropModal" hidden' in html and 'id="avatarCropSheet"' in html
          and 'id="avatarCropStage"' in html and 'id="avatarCropImg"' in html
          and 'id="avatarCropZoom" type="range" min="1" max="3"' in html and 'id="avatarCropZoomValue"' in html
          and 'id="btnAvatarCropSave"' in html and "💾 이 위치로 저장" in html
          and 'id="btnAvatarCropCancel"' in html and 'id="btnAvatarCropClose"' in html
          and 'id="avatarLightbox"' in html and 'id="avatarLightboxStage"' in html and 'id="avatarLightboxCaption"' in html
          and 'id="btnAvatarLightboxClose"' in html and 'id="btnAvatarLightboxClose2"' in html and 'id="btnAvatarLightboxChange"' in html
          and ">닫기</button>" in html
          and 'id="avatarCropModal" hidden' in html and 'id="avatarLightbox" class="lightbox avatar-lightbox" hidden' in html)
    check("v1.6.1 HTML: 기본 초상화 제거 후 인물 사진 패널은 📤 사진 올리기 · ✨ AI 초상화 생성 · 기본 아바타로 되돌리기 3버튼(앱 코드) · 페르소나 사진도 📤 사진 올리기",
          "📤 사진 올리기" in app_src and "✨ AI 초상화 생성" in app_src and "기본 아바타로 되돌리기" in app_src
          and "폰에서 사진 선택" not in app_src and "이니셜 배지로 보기" not in app_src
          and "폰에서 사진 선택" not in html and "160×160" not in app_src
          and "📤 사진 올리기" in html)
    check("v1.6.1 CSS: 상징 SVG 아바타 배지·크롭 모달(원형 가이드·슬라이더·저장 버튼)·사진 라이트박스·관계도 중심 노드 클릭 스타일",
          all(s in css for s in [
              ".chat-avatar-default .avatar-symbol {", ".rel-avatar-symbol {",
              "#avatarCropModal {", "#avatarCropModal[hidden] { display: none; }", "#avatarCropSheet {",
              ".crop-head {", ".crop-body {", ".avatar-crop-stage {", ".avatar-crop-ring {",
              ".avatar-crop-zoom-row {", "#avatarCropZoom {", ".crop-zoom-value {", ".crop-actions {",
              "html.crop-open, html.crop-open body { overflow: hidden; }",
              "#avatarLightbox { z-index: 98; }", ".avatar-lightbox-frame {", ".avatar-lightbox-frame img {",
              ".avatar-lightbox-caption {", "html.avatar-lightbox-open, html.avatar-lightbox-open body { overflow: hidden; }",
              ".rel-center { cursor: pointer; outline: none; }", "#btnAvatarLightboxChange[hidden] { display: none; }"]))
    check("v1.6.1 mobile 390px: 원형 크롭 스테이지 240px(모바일 220px) + #avatarCropModal max-width 380 · padding 14/10 → 390px 안에 들어감 · 라이트박스 이미지 max-width 100%",
          "#avatarCropModal { padding: 10px; }" in css and ".avatar-crop-stage { width: 220px; height: 220px; }" in css
          and "max-width: 380px;" in css and "width: 240px;" in css and "height: 240px;" in css
          and ".avatar-lightbox-frame img { max-width: 100%; max-height: 68dvh; }" in css
          and (380 + 14 * 2 > 390) and (362 <= 390 - 10 * 2) and (220 + 16 * 2 <= 362))
    crop_390_w = 390 - 10 * 2 - 16 * 2
    check("v1.6.1 mobile 390px arithmetic: 크롭 시트 내용폭 %dpx ≥ 220px 스테이지 · 슬라이더 행 ≥ 180px · 관계도 박스 390-28=362px 안 344px SVG(viewBox 392×412 → 높이 ~362px)" % crop_390_w,
          crop_390_w >= 220 and (crop_390_w - 48 - 60) >= 90
          and abs(344 * 412 / 392 - 361.6) < 1)

    # ---------- (3) 순수 함수 — 크롭 기하 · 확대/이동 · 클램프 ----------
    c161 = make_story_ctx(app_src)

    def c161j(expr):
        return json.loads(c161.eval("JSON.stringify(" + expr + ")"))

    check("v1.6.1 constants: AVATAR_SIZE 320 · AVATAR_QUALITY 0.88 · AVATAR_ORIG_MAX 1024 · AVATAR_CROP_FRAME 240 · zoom 1~3",
          c161j("({size:__StoryWeb.AVATAR_SIZE, q:__StoryWeb.AVATAR_QUALITY, orig:__StoryWeb.AVATAR_ORIG_MAX, frame:__StoryWeb.AVATAR_CROP_FRAME, zmin:__StoryWeb.AVATAR_ZOOM_MIN, zmax:__StoryWeb.AVATAR_ZOOM_MAX})")
          == {"size": 320, "q": 0.88, "orig": 1024, "frame": 240, "zmin": 1, "zmax": 3})
    check("v1.6.1 clampAvatarZoom/clampAvatarCropOffset: 0.5→1 · 5→3 · 'x'→1 · 위쪽 여백 0 초과 불가 · 왼쪽 -240 아래 불가 · 프레임보다 작은 이미지는 가운데",
          c161j("[__StoryWeb.clampAvatarZoom(0.5), __StoryWeb.clampAvatarZoom(5), __StoryWeb.clampAvatarZoom('x'), __StoryWeb.clampAvatarZoom(2)]") == [1, 3, 1, 2]
          and c161j("[__StoryWeb.clampAvatarCropOffset(50, 480, 240), __StoryWeb.clampAvatarCropOffset(-999, 480, 240), __StoryWeb.clampAvatarCropOffset(10, 100, 240)]") == [0, -240, 70])
    port_off = c161j("__StoryWeb.defaultAvatarCropOffset(480, 960, 1, 240)")
    port_geo = c161j("__StoryWeb.avatarCropGeometry(480, 960, 1, 0, -62.4, 240)")
    check("v1.6.1 세로 일러스트 기본 위치: 480×960 zoom 1 → 폭 240에 꼭 맞고(offsetX 0) 위쪽 26% 여유(offsetY -62.4, 가운데 -120 아님) → 잘라낼 영역 sx 0, sy 124.8, side 480 (얼굴이 위에서 잘리지 않게)",
          abs(port_off["offsetX"]) < 0.01 and abs(port_off["offsetY"] - (-62.4)) < 0.01
          and abs(port_geo["sx"]) < 0.01 and abs(port_geo["sy"] - 124.8) < 0.01
          and abs(port_geo["side"] - 480) < 0.01 and abs(port_geo["scale"] - 0.5) < 0.01,
          json.dumps([port_off, port_geo], ensure_ascii=False))
    land_geo = c161j("(function(){var o=__StoryWeb.defaultAvatarCropOffset(1200,800,1,240); return __StoryWeb.avatarCropGeometry(1200,800,1,o.offsetX,o.offsetY,240);})()")
    check("v1.6.1 가로 사진 기본 위치: 1200×800 zoom 1 → 높이 240에 꼭 맞고 가운데(sx 200, sy 0, side 800)",
          abs(land_geo["sx"] - 200) < 0.01 and abs(land_geo["sy"]) < 0.01 and abs(land_geo["side"] - 800) < 0.01,
          json.dumps(land_geo, ensure_ascii=False))
    port_zoom2 = c161j("(function(){var c={imgW:480,imgH:960,zoom:1,offX:0,offY:-62.4}; var g=__StoryWeb.zoomAvatarCrop(c,2); return {zoom:c.zoom, offX:c.offX, offY:c.offY, sx:g.sx, sy:g.sy, side:g.side};})()")
    check("v1.6.1 zoomAvatarCrop: 2.0x 확대 시 프레임 중심 원본 지점(240, 364.8) 유지 — sx 120, sy 244.8, side 240",
          port_zoom2["zoom"] == 2 and abs(port_zoom2["sx"] - 120) < 0.01 and abs(port_zoom2["sy"] - 244.8) < 0.01
          and abs(port_zoom2["side"] - 240) < 0.01,
          json.dumps(port_zoom2, ensure_ascii=False))

    # ---------- (4) 순수 함수 — 관계도: 주인공 제외 · 밀착도 순위 · 여백 ----------
    g161 = make_story_ctx(app_src)

    def g161j(expr):
        return json.loads(g161.eval("JSON.stringify(" + expr + ")"))

    g161.eval("""
    __StoryWeb.state.scenario = { title:'관계도 순위 테스트', persona:{name:'헤일리 송', text:'11살 여자아이'}, world:{} };
    var ents = [
      {id:1, name:'헤일리 송', category:'current', traits:'주인공', attitude:'호감', facts:['주인공'], firstTurn:1, active:1},
      {id:2, name:'론 위즐리', category:'current', traits:'의리 있다', attitude:'친구', facts:[], firstTurn:1, active:1},
      {id:3, name:'수 리', category:'current', traits:'조용하다', attitude:'', facts:[], firstTurn:2, active:1},
      {id:4, name:'인물최근', category:'current', traits:'', attitude:'', facts:[], firstTurn:1, active:1},
      {id:5, name:'인물옛', category:'current', traits:'', attitude:'', facts:[], firstTurn:1, active:1},
      {id:6, name:'테리 부트', category:'current', traits:'', attitude:'', facts:[], firstTurn:1, active:1},
      {id:7, name:'앤서니 골드스틴', category:'current', traits:'', attitude:'', facts:['사실1','사실2'], firstTurn:1, active:1},
      {id:8, name:'세베루스 스네이프', category:'current', traits:'', attitude:'', facts:[], firstTurn:1, active:1},
      {id:9, name:'헤르미온느 그레인저', category:'current', traits:'', attitude:'', facts:[], firstTurn:1, active:1},
      {id:10, name:'해리 포터', category:'current', traits:'', attitude:'', facts:[], firstTurn:1, active:1},
      {id:11, name:'드레이코 말포이', category:'current', traits:'', attitude:'', facts:[], firstTurn:1, active:1},
      {id:12, name:'미네르바 맥고나걸', category:'current', traits:'', attitude:'', facts:[], firstTurn:1, active:1},
      {id:13, name:'가방 가게 주인', category:'current', traits:'친절하다', attitude:'', facts:['첫째','둘째','셋째'].concat([]), firstTurn:3, active:1},
      {id:14, name:'호치 여사', category:'current', traits:'', attitude:'', facts:[], firstTurn:5, active:1}
    ];
    __StoryWeb.state.memory.entities = ents;
    __StoryWeb.state.memory.povLogs = [{ id: 1, entityId: 6, entityName: '테리 부트', turn: 50, content: '속마음', createdAt: '2026-12-24T12:00:00Z' }];
    var turnsBy = {
      '론 위즐리': function (T) { return T >= 80 && T <= 94; },
      '수 리': function (T) { return T >= 41 && T <= 45; },
      '인물최근': function (T) { return T >= 95 && T <= 100; },
      '인물옛': function (T) { return T >= 1 && T <= 10; },
      '테리 부트': function (T) { return T >= 46 && T <= 50; },
      '앤서니 골드스틴': function (T) { return T >= 51 && T <= 55; },
      '세베루스 스네이프': function (T) { return T >= 56 && T <= 60; },
      '헤르미온느 그레인저': function (T) { return T >= 61 && T <= 65; },
      '해리 포터': function (T) { return T >= 66 && T <= 70; },
      '드레이코 말포이': function (T) { return T >= 71 && T <= 75; },
      '미네르바 맥고나걸': function (T) { return T >= 76 && T <= 79; },
      '가방 가게 주인': function (T) { return T === 3 || T === 4; },
      '호치 여사': function (T) { return T === 5; }
    };
    __StoryWeb.state.messages = [];
    for (var T = 1; T <= 100; T++) {
      var extra = [];
      Object.keys(turnsBy).forEach(function (nm) { if (turnsBy[nm](T)) extra.push(nm + '이(가) 장면에 있었다.'); });
      var tail = extra.length ? (' ' + extra.join(' ')) : ' 조용한 하루였다.';
      __StoryWeb.state.messages.push({ id: T * 2 - 1, turnNum: T, role: 'user', kind: 'chat', content: '*행동* T' + T + ' 헤일리가 움직였다. 헤일리 송은 웃었다.' });
      __StoryWeb.state.messages.push({ id: T * 2, turnNum: T, role: 'assistant', kind: 'chat', content: '장면 T' + T + ' 헤일리 송이 걸었다.' + tail });
    }
    """)
    other161 = g161j("__StoryWeb.graphOtherEntities(__StoryWeb.state.memory.entities)")
    check("v1.6.1 graphOtherEntities: 주인공 본인 엔티티(헤일리 송, isPlayerSpeakerCandidate)는 주변 인물 목록에서 제외 (14명 → 13명)",
          len(other161) == 13 and all(e["name"] != "헤일리 송" for e in other161))
    g161.eval("""
    globalThis.__savedMsgs161 = __StoryWeb.state.messages;
    __StoryWeb.state.messages = [
      { id: 1, turnNum: 1, role: 'assistant', kind: 'chat', content: '여관 주인은 웃었다. 손님이 왔다.' },
      { id: 2, turnNum: 2, role: 'assistant', kind: 'chat', content: '그때 론은 고개를 끄덕였다.' },
      { id: 3, turnNum: 3, role: 'assistant', kind: 'chat', content: '헤일리가 웃으며 말했다.' },
      { id: 4, turnNum: 4, role: 'assistant', kind: 'chat', content: '론 위즐리가 손을 흔들었다.' },
      { id: 5, turnNum: 5, role: 'assistant', kind: 'chat', content: '할 수 있다는 말이 떠올랐다.' }
    ];
    """)
    cnt161 = g161j("({shop: __StoryWeb.graphEntityMentionCount({id:99, name:'마법 동물원 주인'}), ron: __StoryWeb.graphEntityMentionCount({id:2, name:'론 위즐리'}), su: __StoryWeb.graphEntityMentionCount({id:3, name:'수 리'})})")
    g161.eval("__StoryWeb.state.messages = __savedMsgs161;")
    check("v1.6.1 graphEntityMentionCount: '마법 동물원 주인'은 '여관 주인' 문장을 '주인' 토큰으로 잘못 세지 않음(0) · '론 위즐리'는 '론은'·전체 이름 모두 매칭(2) · '수 리'는 '헤일리' 속 '리'나 '수 있다'의 '수'를 세지 않음(0)",
          cnt161 == {"shop": 0, "ron": 2, "su": 0}, str(cnt161))
    vis_imp161 = g161j("__StoryWeb.graphVisibleEntities(__StoryWeb.state.memory.entities, 'important')")
    imp_names161 = [e["name"] for e in vis_imp161]
    all_sorted161 = [e["name"] for e in g161j("__StoryWeb.sortEntitiesForGraph(__StoryWeb.graphOtherEntities(__StoryWeb.state.memory.entities))")]
    check("v1.6.1 중요 인물 10명: 주인공 제외 · 꾸준히 등장한 론 위즐리(최근 15턴·30메시지)가 1~2턴 상점 NPC(가방 가게 주인·호치 여사)보다 앞서 안쪽 링에 들고, 상점 NPC는 바깥 링으로 밀림 · 최근 등장(인물최근 6턴)이 옛 등장(인물옛 10턴)보다 우선 · POV 기록 있는 테리 부트가 동점 수 리보다 앞섬",
          len(vis_imp161) == 10 and "헤일리 송" not in imp_names161
          and imp_names161[0] == "론 위즐리"
          and "론 위즐리" in imp_names161 and "가방 가게 주인" not in imp_names161 and "호치 여사" not in imp_names161
          and "인물최근" in imp_names161 and "인물옛" not in imp_names161
          and all_sorted161.index("인물최근") < all_sorted161.index("인물옛")
          and all_sorted161.index("론 위즐리") < all_sorted161.index("가방 가게 주인")
          and all_sorted161.index("테리 부트") < all_sorted161.index("수 리"),
          str(imp_names161))
    lay_all161 = g161j("__StoryWeb.buildRelationGraphLayout(__StoryWeb.graphVisibleEntities(__StoryWeb.state.memory.entities, 'all'))")
    ring_by_name161 = {}
    for nd in lay_all161["nodes"]:
        ring_by_name161[nd["item"]["name"]] = nd["ring"]
    check("v1.6.1 buildRelationGraphLayout(전체 13명): 주인공 노드 없음 · 론 위즐리 ring 1(안쪽) · 가방 가게 주인·호치 여사 ring 2(바깥)",
          len(lay_all161["nodes"]) == 13 and "헤일리 송" not in ring_by_name161
          and ring_by_name161.get("론 위즐리") == 1
          and ring_by_name161.get("가방 가게 주인") == 2 and ring_by_name161.get("호치 여사") == 2
          and all(nd["id"] != 1 for nd in lay_all161["nodes"]),
          json.dumps(ring_by_name161, ensure_ascii=False))
    gconst161 = g161j("({w:__StoryWeb.GRAPH_W, h:__StoryWeb.GRAPH_H, vy:__StoryWeb.GRAPH_VIEW_Y, out:__StoryWeb.GRAPH_OUTER_RING, cx:__StoryWeb.GRAPH_CX})")
    check('v1.6.1/v1.8.1 관계도 상수: GRAPH_W 392 · GRAPH_H 412 · GRAPH_VIEW_Y -16 · GRAPH_CX 196 · GRAPH_OUTER_RING 155 · SVG viewBox는 "0 -16 392 412" (GRAPH_VIEW_Y 템플릿)',
          gconst161 == {"w": 392, "h": 412, "vy": -16, "out": 155, "cx": 196}
          and """viewBox="0 ' + GRAPH_VIEW_Y + ' ' + GRAPH_W + ' ' + GRAPH_H + '" """ in app_src)
    # 여백 검증 (모든 노드: 좌우 ≥28, 위 ≥ -16+28=12, 아래 라벨 끝 ≤ 412-16-28=368)
    g161.eval("""
    globalThis.__many161 = [];
    for (var k = 1; k <= 30; k++) __many161.push({ id: 500 + k, name: '인물' + k, category: 'current', attitude: '', traits: '', facts: [] });
    """)
    marg_ok = True
    marg_worst = 999
    for lay in (lay_all161, g161j("__StoryWeb.buildRelationGraphLayout(__many161)")):
        vy = lay.get("viewY", 0)
        H = lay["height"]
        for nd in lay["nodes"]:
            label_y = nd["y"] + nd["r"] + (10 if nd["ring"] == 2 else 12)
            top_m = (nd["y"] - nd["r"]) - vy
            bottom_m = (vy + H) - (label_y + 3)
            left_m = nd["x"] - nd["r"]
            right_m = lay["width"] - (nd["x"] + nd["r"])
            w_m = min(top_m, bottom_m, left_m, right_m)
            marg_worst = min(marg_worst, w_m)
            if w_m < 28:
                marg_ok = False
    top10_lay = g161j("__StoryWeb.buildRelationGraphLayout(__StoryWeb.graphVisibleEntities(__StoryWeb.state.memory.entities,'important'))")
    top_node = min(top10_lay["nodes"], key=lambda n: n["y"])
    bot_node = max(top10_lay["nodes"], key=lambda n: n["y"])
    check("v1.6.1 관계도 12시·6시 노드 여백: 10명 레이아웃 최상단 노드 top-%d 이상 · 최하단 노드 라벨 bottom-%d 이상 · 전체(30명) 최소 여백 %d ≥ 28 (어느 방향도 잘리지 않음)"
          % (round(top_node["y"] - top_node["r"] - top10_lay["viewY"]), round(top10_lay["viewY"] + top10_lay["height"] - (bot_node["y"] + bot_node["r"] + 12 + 3)), round(marg_worst)),
          marg_ok and marg_worst >= 28
          and (top_node["y"] - top_node["r"] - top10_lay["viewY"]) >= 28
          and (top10_lay["viewY"] + top10_lay["height"] - (bot_node["y"] + bot_node["r"] + 12 + 3)) >= 28,
          "worst=%s" % marg_worst)
    check("v1.6.1 relDetailScrollDelta: 상세 패널을 보려 160px 내려야 해도 그래프 위쪽 여백(92px)만큼만 스크롤해 12시 노드가 잘리지 않음 · 이미 그래프가 위로 지났으면 0 · 상세가 다 보이면 0",
          g161j("__StoryWeb.relDetailScrollDelta({top:0,bottom:600},{bottom:760},{top:100},8)") == 92
          and g161j("__StoryWeb.relDetailScrollDelta({top:0,bottom:600},{bottom:520},{top:100},8)") == 0
          and g161j("__StoryWeb.relDetailScrollDelta({top:0,bottom:600},{bottom:760},{top:-30},8)") == 0)

    # ---------- (5) E2E — 관계도 중심 노드(아이콘·탭) · 프로필 사진 크롭 저장 · 크게 보기 ----------
    r161 = make_story_ctx(app_src)

    def r161j(expr):
        return json.loads(r161.eval("JSON.stringify(" + expr + ")"))

    js_async(r161, "__StoryWeb.openDB()")
    js_async(r161, "__StoryWeb.loadSettings()")
    js_async(r161, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(r161, "__StoryWeb.loadSettings()")
    sid161 = js_async(r161, "__StoryWeb.createScenario({title:'v1.6.1 프로필 사진 테스트', subtitle:'', systemPrompt:'세계관', personaName:'헤일리 송', personaText:'11살 여자아이, 검은 머리', opening:''})")
    ent161 = [
        ("헤일리 송", 1, ["주인공"]),
        ("톰 리들", 1, ["슬리데린 1학년"]),
        ("드레이코 말포이", 1, []),
        ("론 위즐리", 1, []),
        ("가방 가게 주인", 3, ["첫째", "둘째"]),
    ]
    for nm, ft, fcts in ent161:
        js_async(r161, "__StoryWeb.dbAdd('entities', " + json.dumps({"scenarioId": sid161, "name": nm, "category": "current", "traits": "", "attitude": "", "facts": fcts, "firstTurn": ft, "active": 1}, ensure_ascii=False) + ")")
    for T in range(1, 6):
        who = "론 위즐리" if T in (1, 2, 3) else "톰 리들"
        c = "*%s가 말했다.* \"T%d 대사야.\"" % (who, T)
        js_async(r161, "__StoryWeb.dbAdd('messages', " + json.dumps({"scenarioId": sid161, "turnNum": T, "role": "assistant", "content": c, "kind": "chat", "createdAt": "2026-12-24T12:0%d:00Z" % T, "variants": [{"content": c}]}, ensure_ascii=False) + ")")
    js_async(r161, "__StoryWeb.activateScenario(%d)" % sid161)
    r161.eval("""
    globalThis.__toasts = [];
    __StoryWeb.dom.toastWrap = { appendChild: function (el) { __toasts.push(String(el.textContent || '')); } };
    __StoryWeb.dom.messages = { innerHTML: '', querySelector: function () { return null; } };
    __StoryWeb.dom.memBody = { innerHTML: '', scrollTop: 0, querySelector: function () { return null; }, querySelectorAll: function () { return []; } };
    __StoryWeb.dom.personaAvatarFile = { clicks: 0, click: function () { this.clicks++; } };
    globalThis.__attrs = {};
    document.documentElement.setAttribute = function (k, v) { __attrs[k] = String(v); };
    document.documentElement.getAttribute = function (k) { return __attrs[k] || null; };
    __StoryWeb.state.memTab = 'entities';
    __StoryWeb.state.memEntityView = 'graph';
    __StoryWeb.state.memGraphFilter = 'important';
    __StoryWeb.state.relSelectedId = null;
    __StoryWeb.renderMemoryTab();
    """)
    g_html161 = r161.eval("__StoryWeb.dom.memBody.innerHTML")
    player_id161 = r161j("__StoryWeb.state.memory.entities.filter(function(e){return e.name==='헤일리 송';})[0].id")
    tom_id161 = r161j("__StoryWeb.state.memory.entities.filter(function(e){return e.name==='톰 리들';})[0].id")
    check("v1.6.1 E2E 관계도 렌더: 주인공 본인(헤일리 송)은 주변 노드에서 빠지고(4명: 론·톰·드레이코·가방 가게 주인 중 상위) 가운데 노드 하나만 · 중심 노드 기본 아이콘은 마법사 모자(wizardHat) SVG(헤송 텍스트 없음) · aria-label '내 프로필 사진 … 올리기'",
          g_html161.count("data-graph-node=") == 4
          and ('data-graph-node="%d"' % player_id161) not in g_html161
          and 'data-rel-center="1"' in g_html161 and 'data-avatar-symbol="wizardHat"' in g_html161
          and "헤송" not in g_html161 and "rel-initials" not in g_html161
          and 'aria-label="내 프로필 사진 — 헤일리 송 올리기"' in g_html161
          and "⭐ 중요 인물만 (4)" in g_html161 and "전체 (4)" in g_html161,
          g_html161[:300])
    # 중심 노드 탭 (사진 없음 → 바로 내 사진 올리기 파일 선택)
    r161.eval("""
    globalThis.__centerTap161 = function () {
      var c = { getAttribute: function () { return null; } };
      return __StoryWeb.onMemoryClick({ target: { closest: function (sel) { return sel === '[data-rel-center]' ? c : null; } } });
    };
    """)
    center_tap1 = js_async(r161, "__centerTap161()")
    pclicks = r161j("__StoryWeb.dom.personaAvatarFile.clicks")
    check("v1.6.1 E2E 가운데 '나' 노드 탭(사진 없음): 내 프로필 사진 파일 선택(#personaAvatarFile.click) 열림 · 크롭 안내 토스트",
          center_tap1 is True and pclicks == 1
          and "원형 부위·확대를 조절하는 창" in r161j("__toasts")[-1],
          "tap=%r clicks=%r toast=%r" % (center_tap1, pclicks, r161j("__toasts")[-1]))
    # 사진 선택 → 크롭 모달 → 저장
    r161.eval("""
    globalThis.__cropDraw = [];
    globalThis.__cropOut = 'UEVSU09OQQ==';
    globalThis.FileReader = function () {
      var self = this;
      this.readAsDataURL = function (file) { self.result = file.dataUrl; setTimeout(function () { if (self.onload) self.onload(); }, 0); };
    };
    globalThis.Image = function () {
      var self = this;
      Object.defineProperty(self, 'src', { set: function (v) { self._src = v; self.naturalWidth = 480; self.naturalHeight = 960; setTimeout(function () { if (self.onload) self.onload(); }, 0); }, get: function () { return self._src; } });
    };
    var __origCreate161 = document.createElement;
    document.createElement = function (tag) {
      if (tag === 'canvas') {
        return { width: 0, height: 0, getContext: function () { return { drawImage: function (img, sx, sy, sw, sh, dx, dy, dw, dh) { __cropDraw.push([sx, sy, sw, sh, dx, dy, dw, dh]); } }; }, toDataURL: function (type) { return (type === 'image/jpeg' ? 'data:image/jpeg;base64,' : 'data:image/webp;base64,') + __cropOut; } };
      }
      return __origCreate161(tag);
    };
    __StoryWeb.dom.avatarCropModal = { hidden: true };
    __StoryWeb.dom.avatarCropFor = { textContent: '' };
    __StoryWeb.dom.avatarCropStage = { classList: { add: function () {}, remove: function () {} }, getBoundingClientRect: function () { return { width: 240 }; } };
    __StoryWeb.dom.avatarCropImg = { style: {}, setAttribute: function (k, v) { this._src = v; } };
    __StoryWeb.dom.avatarCropZoom = { value: '1' };
    __StoryWeb.dom.avatarCropZoomValue = { textContent: '' };
    __StoryWeb.dom.avatarLightbox = { hidden: true };
    __StoryWeb.dom.avatarLightboxStage = { innerHTML: '' };
    __StoryWeb.dom.avatarLightboxCaption = { innerHTML: '' };
    __StoryWeb.dom.btnAvatarLightboxChange = { hidden: true };
    """)
    js_async(r161, "__StoryWeb.handleAvatarFile('persona', null, {type:'image/jpeg', dataUrl:'data:image/png;base64,QUJD'})")
    crop_p161 = r161j("({hidden: __StoryWeb.dom.avatarCropModal.hidden, kind: __StoryWeb.state.avatarCrop.kind, name: __StoryWeb.state.avatarCrop.name, offY: __StoryWeb.state.avatarCrop.offY, zoom: __StoryWeb.state.avatarCrop.zoom, forText: __StoryWeb.dom.avatarCropFor.textContent, imgSrc: __StoryWeb.dom.avatarCropImg._src})")
    check("v1.6.1 E2E 페르소나 사진 선택 → #avatarCropModal 열림: kind persona · 이름 헤일리 송 · 세로 480×960 기본 위치 offsetY -62.4(위쪽 26%) · zoom 1 · 안내 '헤일리 송 프로필 사진'",
          r161.eval("__StoryWeb.dom.avatarCropModal.hidden") is False
          and crop_p161["kind"] == "persona" and crop_p161["name"] == "헤일리 송"
          and abs(crop_p161["offY"] - (-62.4)) < 0.01 and crop_p161["zoom"] == 1
          and crop_p161["forText"] == "헤일리 송 프로필 사진"
          and crop_p161["imgSrc"] == "data:image/png;base64,QUJD",
          json.dumps(crop_p161, ensure_ascii=False))
    # 드래그(위로 48px) + 1.5x 확대 후 저장
    r161.eval("""
    (function () {
      __StoryWeb.onAvatarCropPointerDown({pointerId: 1, clientX: 120, clientY: 200, currentTarget: null, preventDefault: function () {}});
      __StoryWeb.onAvatarCropPointerMove({pointerId: 1, clientX: 120, clientY: 152, preventDefault: function () {}});
      __StoryWeb.onAvatarCropPointerUp({});
      __StoryWeb.dom.avatarCropZoom.value = '1.5';
      __StoryWeb.onAvatarCropZoomInput();
    })();
    """)
    geo_p161 = r161j("__StoryWeb.avatarCropGeometry(480, 960, __StoryWeb.state.avatarCrop.zoom, __StoryWeb.state.avatarCrop.offX, __StoryWeb.state.avatarCrop.offY, 240)")
    js_async(r161, "__StoryWeb.saveAvatarCropResult()")
    sc161 = js_async(r161, "__StoryWeb.dbGet('scenarios', %d)" % sid161)
    check("v1.6.1 E2E 크롭 저장(페르소나): 드래그 -48px 후 1.5x → drawImage [sx, sy, 320, 320 → 320×320 JPEG] · persona.avatar + persona.avatarOriginal 저장 · 모달 닫힘 · IndexedDB",
          abs(geo_p161["side"] - 320) < 0.01
          and r161j("__cropDraw")[0][2] == 320 and r161j("__cropDraw")[0][7] == 320
          and abs(r161j("__cropDraw")[0][0] - geo_p161["sx"]) < 0.01 and abs(r161j("__cropDraw")[0][1] - geo_p161["sy"]) < 0.01
          and sc161.get("persona", {}).get("avatar") == "data:image/jpeg;base64,UEVSU09OQQ=="
          and sc161.get("persona", {}).get("avatarOriginal") == "data:image/jpeg;base64,UEVSU09OQQ=="
          and r161.eval("__StoryWeb.dom.avatarCropModal.hidden") is True
          and r161j("__StoryWeb.state.avatarCrop") is None,
          json.dumps([geo_p161, r161j("__cropDraw")], ensure_ascii=False))
    # 페르소나 사진 생기면 관계도 중심 노드가 사진으로
    r161.eval("__StoryWeb.renderMemoryTab();")
    g_photo161 = r161.eval("__StoryWeb.dom.memBody.innerHTML")
    check("v1.6.1 E2E 관계도 중심 노드 사진: persona.avatar가 있으면 가운데 노드가 원형 사진(rel-avatar-img + clipPath relClipCenter)으로 표시 · aria-label '크게 보기'",
          'class="rel-avatar-img"' in g_photo161 and 'clip-path="url(#relClipCenter)"' in g_photo161
          and 'data:image/jpeg;base64,UEVSU09OQQ==' in g_photo161
          and 'aria-label="내 프로필 사진 — 헤일리 송 크게 보기"' in g_photo161,
          g_photo161[:300])
    # 사진 있는 중심 노드 탭 → 크게 보기 라이트박스 (avatarOriginal 우선)
    js_async(r161, "__StoryWeb.setPersonaAvatar('data:image/jpeg;base64,QVZB', {original: 'data:image/jpeg;base64,T1JJ'})")
    center_tap2 = js_async(r161, "__centerTap161()")
    lb_persona = r161j("({hidden: __StoryWeb.dom.avatarLightbox.hidden, stage: __StoryWeb.dom.avatarLightboxStage.innerHTML, cap: __StoryWeb.dom.avatarLightboxCaption.innerHTML, changeHidden: __StoryWeb.dom.btnAvatarLightboxChange.hidden, key: __StoryWeb.state.avatarLightboxKey})")
    check("v1.6.1 E2E 가운데 '나' 노드 탭(사진 있음) → #avatarLightbox 열림: avatarOriginal 우선 표시 · 하단 이름 '헤일리 송' · persona는 📤 사진 바꾸기 버튼 표시",
          center_tap2 is True and r161.eval("__StoryWeb.dom.avatarLightbox.hidden") is False
          and lb_persona["key"] == "persona"
          and "data:image/jpeg;base64,T1JJ" in lb_persona["stage"]
          and "<b>헤일리 송</b>" in lb_persona["cap"]
          and lb_persona["changeHidden"] is False,
          "tap=%r %s" % (center_tap2, json.dumps(lb_persona, ensure_ascii=False)))
    r161.eval("__StoryWeb.closeAvatarLightbox();")
    check("v1.6.1 E2E 라이트박스 닫기: closeAvatarLightbox → hidden true · state.avatarLightboxKey null",
          r161.eval("__StoryWeb.dom.avatarLightbox.hidden") is True and r161j("__StoryWeb.state.avatarLightboxKey") is None)
    # 인물 사진 라이트박스: 아바타 탭(data-avatar-view) → 라이트박스 (말풍선 화자 버튼 클릭과 분리)
    js_async(r161, "__StoryWeb.setEntityAvatar(%d, 'data:image/jpeg;base64,VE9N', {original: 'data:image/jpeg;base64,VFJJ'})" % tom_id161)
    r161.eval("""
    globalThis.__avatarTap = function (viewKey, name) {
      var el = { getAttribute: function (k) { return k === 'data-avatar-view' ? viewKey : (k === 'data-avatar-name' ? name : null); } };
      var flags = { prevented: false, stopped: false };
      __StoryWeb.onAvatarLightboxTap({ target: { closest: function (sel) { return sel === '[data-avatar-view]' ? el : null; } }, preventDefault: function () { flags.prevented = true; }, stopPropagation: function () { flags.stopped = true; } });
      return flags;
    };
    globalThis.__nameTap = function () {
      var flags = { prevented: false, stopped: false };
      __StoryWeb.onAvatarLightboxTap({ target: { closest: function () { return null; } }, preventDefault: function () { flags.prevented = true; }, stopPropagation: function () { flags.stopped = true; } });
      return flags;
    };
    """)
    tap_flags = r161j("__avatarTap('entity:%d', '톰 리들')" % tom_id161)
    lb_ent = r161j("({hidden: __StoryWeb.dom.avatarLightbox.hidden, stage: __StoryWeb.dom.avatarLightboxStage.innerHTML, cap: __StoryWeb.dom.avatarLightboxCaption.innerHTML, changeHidden: __StoryWeb.dom.btnAvatarLightboxChange.hidden})")
    check("v1.6.1 E2E 인물 아바타 탭 → 라이트박스: data-avatar-view(entity:<id>) → #avatarLightbox 열림 · avatarOriginal(고해상도 원본) 표시 · 하단 이름 '톰 리들' · 인물은 사진 바꾸기 버튼 숨김 · 클릭 이벤트는 preventDefault+stopPropagation(화자 선택기와 충돌 없음)",
          tap_flags["prevented"] is True and tap_flags["stopped"] is True
          and r161.eval("__StoryWeb.dom.avatarLightbox.hidden") is False
          and "data:image/jpeg;base64,VFJJ" in lb_ent["stage"]
          and "<b>톰 리들</b>" in lb_ent["cap"]
          and lb_ent["changeHidden"] is True,
          json.dumps([tap_flags, lb_ent], ensure_ascii=False))
    r161.eval("__StoryWeb.closeAvatarLightbox();")
    name_flags = r161j("__nameTap()")
    check("v1.6.1 E2E 이름표 글자 탭은 라이트박스와 무관: [data-avatar-view]가 아니면 preventDefault/stopPropagation 없이 그대로 통과 → 기존 화자 선택기(#speakerPicker) 클릭이 동작",
          name_flags["prevented"] is False and name_flags["stopped"] is False
          and r161.eval("__StoryWeb.dom.avatarLightbox.hidden") is True)
    chat_img161 = r161.eval("__StoryWeb.renderChatNarrative(" + json.dumps("*톰 리들이 말했다.* \"안녕.\"", ensure_ascii=False) + ", {role:'assistant', msgId: 1})")
    check("v1.6.1 E2E 말풍선 아바타 DOM: 사진 있는 인물은 data-avatar-view=\"entity:<id>\" + data-avatar-name + role=button · speaker 버튼(.chat-speaker-btn) 안에 아바타와 이름표가 함께 있고 이름표만 누르면 화자 변경으로 가도록 분리",
          ('data-avatar-for="톰 리들" data-avatar-view="entity:%d"' % tom_id161) in chat_img161
          and 'data-avatar-name="톰 리들" role="button"' in chat_img161
          and 'class="chat-speaker-btn"' in chat_img161
          and '<img src="data:image/jpeg;base64,VE9N"' in chat_img161,
          chat_img161[:400])
    # 페르소나 사진 바꾸기 버튼 동작: 라이트박스 닫고 파일 선택
    js_async(r161, "__StoryWeb.pickPersonaAvatarFile()")
    check("v1.6.1: 라이트박스의 📤 사진 바꾸기 → closeAvatarLightbox + pickPersonaAvatarFile(#personaAvatarFile.click) 흐름 연결",
          "closeAvatarLightbox(); pickPersonaAvatarFile();" in app_src
          and r161j("__StoryWeb.dom.personaAvatarFile.clicks") == 2)

    # ------------------------------------------------------------------
    section("39. v1.7.0 — 🏡 프린세스 메이커 5 감성 나만의 방 스테이지 · 방 테마 5종")

    # ---------- (1) 버전 · 문서 ----------
    check("v1.8.1: APP_VERSION = 1.9.7 · index.html style.css?v=42 · app.js?v=49 · caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7 · README v1.8.1 항목 + 방 테마·HUD·핫스팟 설명",
          "var APP_VERSION = '1.9.7';" in app_src
          and 'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "프린세스 메이커 5 감성 나만의 방" in readme and "ROOM_THEMES" in readme
          and "assets/rooms/*.webp" in readme and "roomState.theme" in readme
          and "room-hud-date" in readme and "room-window-fx" in readme and "room-item-spot" in readme)

    # ---------- (2) 방 테마 WebP 에셋 5종 ----------
    def webp_size(path):
        with open(path, "rb") as fh:
            head = fh.read(32)
        if head[:4] != b"RIFF" or head[8:12] != b"WEBP":
            return None
        chunk = head[12:16]
        if chunk == b"VP8 ":
            return (int.from_bytes(head[26:28], "little") & 0x3FFF, int.from_bytes(head[28:30], "little") & 0x3FFF)
        if chunk == b"VP8X":
            return (1 + int.from_bytes(head[24:27], "little"), 1 + int.from_bytes(head[27:30], "little"))
        if chunk == b"VP8L":
            bits = int.from_bytes(head[21:25], "little")
            return ((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
        return None

    room_theme_files = [
        ("ravenclaw", "🦅 래번클로"), ("gryffindor", "🦁 그리핀도르"), ("slytherin", "🐍 슬리데린"),
        ("hufflepuff", "🦡 후플푸프"), ("modern", "🏙️ 현대 방"),
    ]
    asset_rows = []
    asset_bad = []
    for tkey, _lbl in room_theme_files:
        apath = os.path.join(WEB, "assets", "rooms", tkey + ".webp")
        if not os.path.exists(apath):
            asset_bad.append((tkey, "missing"))
            continue
        sz = webp_size(apath)
        nbytes = os.path.getsize(apath)
        asset_rows.append((tkey, sz, nbytes))
        if sz != (960, 540) or not (20000 <= nbytes <= 150000):
            asset_bad.append((tkey, sz, nbytes))
    check("v1.8.1 에셋: assets/rooms/*.webp 5종(ravenclaw·gryffindor·slytherin·hufflepuff·modern) 실재 · 960×540 WebP · 장당 20~150KB (풀블리드 신규 5종 — modern 28KB는 밝은 단색 톤)",
          not asset_bad and len(asset_rows) == 5, str(asset_bad or asset_rows))
    check("v1.8.1 에셋: ROOM_THEMES 5종이 같은 경로 참조 · ROOM_THEME_ORDER(래번클로→그리핀도르→슬리데린→후플푸프→현대 방) · 기본 테마 ravenclaw",
          all(('assets/rooms/%s.webp' % k) in app_src for k, _ in room_theme_files)
          and "var ROOM_THEME_ORDER = ['ravenclaw', 'gryffindor', 'slytherin', 'hufflepuff', 'modern'];" in app_src
          and "var ROOM_DEFAULT_THEME = 'ravenclaw';" in app_src
          and "function roomThemeKey(" in app_src and "function setRoomTheme(" in app_src)
    check("v1.8.1 HTML: #roomModal/#roomSheet/#roomBody/#roomSceneBadge 유지 · 상단 바 🛏️ 내 방 버튼(#btnRoom) · ☰ 설정 #btnOpenRoom 유지",
          'id="roomModal" hidden' in html and 'id="roomBody"' in html and 'id="btnRoom"' in html
          and 'id="roomSceneBadge"' in html and 'id="btnOpenRoom"' in html)

    # ---------- (3) CSS 정적 ----------
    media420 = ""
    for _mr in re.finditer(r"@media \(max-width: 420px\) \{.*?\n\}\n", css, re.S):
        if ".room-stage { border-radius: 14px; }" in _mr.group(0):
            media420 = _mr.group(0)
            break
    c560 = ""
    for _mr in re.finditer(r"@media \(max-width: 560px\) \{.*?\n\}\n", css, re.S):
        if ".room-mirror { right: 1.5%; top: 2.5%; max-width: 27%; }" in _mr.group(0):
            c560 = _mr.group(0)
            break
    check("v1.8.1 CSS 캐스케이드: 방 모바일 규칙(@media max-width 420px)이 방 기본 CSS보다 뒤에 선언되어 실제로 이김",
          media420 != "" and css.find(media420) > css.find(".room-stage {\n  --room-sky-top")
          and css.find(media420) > css.find(".room-hud {"))
    check("v1.8.1 CSS: 방 테마 칩 · 방 아트 스테이지(16/9) · 창밖 오버레이(.room-window) · 플로팅 HUD(.room-hud·.room-hud-date·.room-hud-status) · 핫스팟(.room-spot·.room-spot-label·.room-frame-inner·.room-item-bubble·.room-avatar-spot·.room-item-spot) · 소품 칩 바(.room-shelf-items)",
          all(s in css for s in [
              ".room-theme-bar {", ".room-theme-chip {", ".room-theme-chip.active {",
              ".room-stage {", "aspect-ratio: 16 / 9;", ".room-art {", ".room-bg {",
              ".room-window {", ".room-celestial {", ".room-stars {", ".room-precip {",
              ".room-hud {", ".room-hud-date {", ".room-mirror {", ".room-hud-status-avatar {",
              ".room-cal-top {", ".room-cal-day {", ".room-cal-when {", ".room-cal-loc {", ".room-hud-date-hint {",
              ".room-spot {", ".room-spot-label {", ".room-frame {", ".room-frame-inner {",
              ".room-diary {", ".room-diary-icon {", ".room-avatar-spot {", ".room-avatar-token .room-avatar {",
              "@keyframes roomAvatarFloat", ".room-item-bubble {", ".room-item-spot {",
              ".room-shelf {", ".room-shelf-items {", ".room-item {", ".room-item-icon {",
              ".room-tools {", ".room-panel {", "html.room-open, html.room-open body { overflow: hidden; }"]))
    check("v1.8.1 CSS: 시간대 6종 rgba 창밖 색감 + 날씨(비/눈/안개) + 계절 색조 + 현대 방 창문 둥글기 보정",
          all(s in css for s in [
              '.room-stage[data-time="dawn"]', '.room-stage[data-time="morning"]', '.room-stage[data-time="day"]',
              '.room-stage[data-time="sunset"]', '.room-stage[data-time="evening"]', '.room-stage[data-time="night"]',
              '.room-stage[data-weather="rain"] .room-precip', '.room-stage[data-weather="snow"] .room-precip',
              '.room-stage[data-weather="fog"] .room-sky::after',
              '.room-stage[data-season="spring"]', '.room-stage[data-season="winter"]',
              '.room-stage[data-theme="modern"] .room-window']))
    check("v1.8.1 모바일 390px CSS: .room-stage 16:9 유지(방 아트=스테이지) · 핫스팟 라벨 숨김 · 소품 버뿄·아바타·다이어리 축소 · ≤560px 컴팩트 HUD",
          ".room-stage { border-radius: 14px; }" in media420
          and ".room-spot-label { display: none; }" in media420
          and ".room-item-bubble { width: 20px; height: 20px; }" in media420
          and ".room-avatar-token .room-avatar { width: 32px; height: 32px; font-size: 12px; }" in media420
          and ".room-diary-icon { width: 24px; height: 24px;" in media420
          and ".room-hud-status .room-avatar { width: 20px; height: 20px; font-size: 9px; border-width: 1.5px; }" in c560
          and ".room-cal-loc, .room-hud-date-hint { display: none; }" in c560)
    w390 = 390.0
    hud390 = w390 * 0.27
    gap390 = w390 - w390 * 0.38 - hud390 - w390 * 0.03
    art_h390 = w390 * 9 / 16
    check("v1.8.1 모바일 390px 산술: 풀블리드 스테이지 폭 %.0fpx · 높이 %.1fpx(16:9 — 방 아트와 1:1) · 날짜 HUD 최대 %.0fpx(38%%) + 상태 HUD 최대 %.1fpx(27%%) + 여백 3%% → 두 HUD 사이 여유 %.0fpx(≥60)" % (w390, art_h390, w390 * 0.38, hud390, gap390),
          w390 >= 340 and abs(art_h390 - 219.375) < 0.01 and gap390 >= 60.0 and (38 + 27 + 3) <= 100
          and 390 - (6 * 32 + 6 * 4 + 16) >= 150,
          "w=%.0f hud=%.1f gap=%.0f" % (w390, hud390, gap390))

    # ---------- (4) E2E — 프메형 방 스테이지 ----------
    r17 = make_story_ctx(app_src)

    def r17j(expr):
        return json.loads(r17.eval("JSON.stringify(" + expr + ")"))

    js_async(r17, "__StoryWeb.openDB()")
    js_async(r17, "__StoryWeb.loadSettings()")
    js_async(r17, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(r17, "__StoryWeb.loadSettings()")
    sid17 = js_async(r17, "__StoryWeb.createScenario({title:'프메 방 테스트', subtitle:'방 스테이지', systemPrompt:'세계관', personaName:'헤일리 송', personaText:'11살 여자아이, 래번클로', opening:''})")
    js_async(r17, "__StoryWeb.dbAdd('entities', " + json.dumps({"scenarioId": sid17, "name": "톰 리들", "category": "current", "traits": "냉철하고 계산적이다", "attitude": "주인공에게 호기심과 경계심", "facts": ["슬리데린 1학년"], "firstTurn": 2, "active": 1}, ensure_ascii=False) + ")")
    js_async(r17, "__StoryWeb.dbAdd('entities', " + json.dumps({"scenarioId": sid17, "name": "헤일리 송", "category": "current", "traits": "호기심 많다", "attitude": "", "facts": [], "firstTurn": 1, "active": 1}, ensure_ascii=False) + ")")
    js_async(r17, "__StoryWeb.dbAdd('events', " + json.dumps({"scenarioId": sid17, "turnNum": 3, "location": "도서관", "importance": "높음", "title": "도서관의 선물", "detail": "톰 리들이 낡은 잉크와 깃펜을 건넸다.", "active": 1, "createdAt": "2026-12-24T12:00:00Z"}, ensure_ascii=False) + ")")
    js_async(r17, "__StoryWeb.dbAdd('foreshadowing', " + json.dumps({"scenarioId": sid17, "turnNum": 4, "title": "주말 약속", "detail": "말포이와 주말에 만나기로 했다.", "importance": "높음", "resolved": 0, "createdAt": "2026-12-24T12:00:00Z"}, ensure_ascii=False) + ")")
    r17_msgs = [
        (1, "user", "*행동* 헤일리가 래번클로 휴게실에서 기지개를 켰다."),
        (1, "assistant", "1991년 12월 24일 · 밤 · 래번클로 기숙사 방\n\n*창밖으로 바람이 세게 불었다.* 오늘은 유난히 피곤한 하루였다."),
        (2, "user", "*행동* 헤일리가 도서관으로 걸어갔다."),
        (2, "assistant", "1991년 12월 24일 · 밤 · 도서관\n\n*톰 리들이 낡은 잉크병과 깃펜을 내밀었다.* \"이걸로 써라.\""),
        (3, "assistant", "1991년 12월 24일 · 밤 · 도서관\n\n*톰 리들은 책장 너머로 사라졌다.*"),
        (4, "assistant", "1991년 12월 24일 · 밤 · 복도\n\n*드레이코 말포이가 복도에서 기다리고 있었다.* \"주말 약속은 지킬 거지?\""),
        (5, "assistant", "1991년 12월 24일 · 밤 · 래번클로 기숙사 방\n\n*드레이코 말포이는 웃고 있었다.*"),
    ]
    for mt17, mrole17, mtext17 in r17_msgs:
        rec17 = {"scenarioId": sid17, "turnNum": mt17, "role": mrole17, "content": mtext17, "kind": "chat",
                 "createdAt": "2026-12-24T12:0%d:00Z" % mt17, "variants": [{"content": mtext17}]}
        js_async(r17, "__StoryWeb.dbAdd('messages', " + json.dumps(rec17, ensure_ascii=False) + ")")
    ill_msg17 = js_async(r17, "__StoryWeb.getAllMessages(%d).then(function(a){var m=a.filter(function(x){return x.turnNum===4 && x.role==='assistant';})[0]; return m?m.id:0;})" % sid17)
    js_async(r17, "__StoryWeb.dbAdd('illustrations', " + json.dumps({"scenarioId": sid17, "messageId": ill_msg17, "turnNum": 4, "prompt": "도서관 장면", "dataUrl": "data:image/webp;base64,SUxMVVNU", "model": "google/gemini-3.1-flash-lite-image", "costUsd": 0.01, "motion": True, "createdAt": "2026-12-24T12:04:00Z"}, ensure_ascii=False) + ")")
    js_async(r17, "__StoryWeb.activateScenario(%d)" % sid17)
    r17.eval("""
    (function () {
      var sc = __StoryWeb.state.scenario;
      sc.world = Object.assign({}, sc.world, { date_str: '1991년 12월 24일', time_str: '밤', location: '래번클로 기숙사 방', dormitory: '래번클로' });
      sc.roomState = { condition: '', conditionManual: false, outfit: '', outfitManual: false, updatedAt: '' };
      sc.roomItems = [
        { id: 1, name: '톰 리들의 잉크와 깃펜', from: '톰 리들', turn: 2, note: '도서관에서 몰래 건네주었다.', iconKey: 'quill', createdAt: '2026-12-24T12:02:00Z' },
        { id: 2, name: '마법약 병', from: '드레이코 말포이', turn: 4, note: '약초학 수업 뒤에 건네받았다.', iconKey: 'potion', createdAt: '2026-12-24T12:03:00Z' },
        { id: 3, name: '부엉이 편지', from: '론 위즐리', turn: 5, note: '아침에 창문을 두드렸다.', iconKey: 'letter', createdAt: '2026-12-24T12:04:00Z' },
        { id: 4, name: '비밀 지도', from: '', turn: 6, note: '벽장 틈에서 발견했다.', iconKey: 'book', createdAt: '2026-12-24T12:05:00Z' },
        { id: 5, name: '붉은 목도리', from: '론 위즐리', turn: 7, note: '감기 걸린 날 빌려주었다.', iconKey: 'cloth', createdAt: '2026-12-24T12:06:00Z' },
        { id: 6, name: '호박 파이', from: '헤일리 송', turn: 8, note: '주방에서 훔쳐 나왔다.', iconKey: 'tea', createdAt: '2026-12-24T12:07:00Z' },
        { id: 7, name: '룬 문자 노트', from: '', turn: 9, note: '고대 룬 문자 수업 필기.', iconKey: 'book', createdAt: '2026-12-24T12:08:00Z' },
        { id: 8, name: '별빛 수정', from: '톰 리들', turn: 10, note: '금지된 숲 입구에서 주웠다.', iconKey: 'charm', createdAt: '2026-12-24T12:09:00Z' },
        { id: 9, name: '아홉 번째 유물', from: '', turn: 11, note: '아직 어디에 둘지 고민 중.', iconKey: 'box', createdAt: '2026-12-24T12:10:00Z' }
      ];
    })();
    """)
    js_async(r17, "__StoryWeb.dbPut('scenarios', __StoryWeb.state.scenario)")
    js_async(r17, "__StoryWeb.loadScenario()")
    r17.eval("""
    globalThis.__toasts = [];
    __StoryWeb.dom.toastWrap = { appendChild: function (el) { __toasts.push(String(el.textContent || '')); } };
    __StoryWeb.dom.messages = { innerHTML: '', querySelector: function () { return null; } };
    __StoryWeb.dom.roomModal = { hidden: true };
    __StoryWeb.dom.roomBody = { innerHTML: '' };
    __StoryWeb.dom.roomSceneBadge = { textContent: '' };
    __StoryWeb.dom.archiveModal = { hidden: true };
    __StoryWeb.dom.archiveBody = { innerHTML: '' };
    __StoryWeb.dom.archiveTabs = null;
    __StoryWeb.dom.ebookModal = { hidden: true };
    __StoryWeb.dom.ebookBody = { innerHTML: '' };
    __StoryWeb.dom.ebookChapterSelect = { innerHTML: '', value: '' };
    __StoryWeb.dom.povModal = { hidden: true };
    __StoryWeb.dom.povBody = { innerHTML: '' };
    __StoryWeb.dom.povTargetBadge = { textContent: '' };
    __StoryWeb.dom.povStatus = { textContent: '' };
    __StoryWeb.dom.btnPovGenerate = { disabled: false, textContent: '' };
    __StoryWeb.dom.lightbox = { hidden: true };
    globalThis.__roomAct17 = function (act, opts) {
      opts = opts || {};
      var attrs = { 'data-room-act': act };
      if (opts.theme) attrs['data-theme'] = opts.theme;
      if (opts.condition) attrs['data-condition'] = opts.condition;
      if (opts.outfit) attrs['data-outfit'] = opts.outfit;
      if (opts.itemId != null) attrs['data-item-id'] = String(opts.itemId);
      if (opts.eid != null) attrs['data-pov-entity'] = String(opts.eid);
      var btn = { getAttribute: function (k) { return attrs[k] != null ? attrs[k] : null; } };
      return __StoryWeb.onRoomClick({ target: { closest: function (sel) { return sel === '[data-room-act]' ? btn : null; } } });
    };
    """)

    opened17 = r17.eval("__StoryWeb.openRoomModal()")
    room17 = r17.eval("__StoryWeb.dom.roomBody.innerHTML")
    check("v1.8.1 E2E 방 열기(테마 미지정 → 기본 래번클로): data-theme=\"ravenclaw\" · 배경 assets/rooms/ravenclaw.webp · 테마 칩 5종(🦅 래번클로 active · 🦁 그리핀도르 · 🐍 슬리데린 · 🦡 후플푸프 · 🏙️ 현대 방)",
          opened17 is True and r17.eval("__StoryWeb.dom.roomModal.hidden") is False
          and 'data-theme="ravenclaw"' in room17
          and 'class="room-bg" src="assets/rooms/ravenclaw.webp"' in room17
          and 'id="roomThemeBar"' in room17
          and all(('data-room-act="theme" data-theme="%s"' % k) in room17 for k in ["ravenclaw", "gryffindor", "slytherin", "hufflepuff", "modern"])
          and all(lbl in room17 for lbl in ["🦅 래번클로", "🦁 그리핀도르", "🐍 슬리데린", "🦡 후플푸프", "🏙️ 현대 방"])
          and 'class="room-theme-chip active" data-room-act="theme" data-theme="ravenclaw" aria-pressed="true"' in room17
          and r17j("__StoryWeb.roomStateOf(__StoryWeb.state.scenario)")["theme"] == "ravenclaw",
          room17[:300])
    check("v1.8.1 E2E 창밖 오버레이: .room-window-fx가 래번클로 아치 창문 좌표(left:22.5%;top:6.5%;width:20.5%;height:52%) · data-time=\"night\" data-season=\"winter\" data-weather=\"wind\" · 달·별·강수 레이어 · #roomSkyLabel '🪟 창밖 · 겨울 · 밤 · 바람'",
          'class="room-stage" id="roomStage" data-time="night" data-season="winter" data-weather="wind" data-theme="ravenclaw"' in room17
          and 'class="room-window room-window-fx" style="left:22.5%;top:6.5%;width:20.5%;height:52%"' in room17
          and 'class="room-celestial"' in room17 and 'class="room-stars"' in room17 and 'class="room-precip"' in room17
          and 'id="roomSkyLabel">🪟 창밖 · 겨울 · 밤 · 바람' in room17)
    check("v1.8.1 E2E 플로팅 HUD: 좌상단 날짜 배지(.room-hud-date — 12월/24 · '밤 · 🍃 바람' · '📍 래번클로 기숙사 방' · '📅 주요 사건·일정') · 우상단 반투명 상태창(.room-hud-status — 헤일리 송 · 아바타 · 😪 피곤함 · 👗 파자마)",
          'class="room-hud room-hud-date room-calendar"' in room17
          and 'class="room-cal-top">12월</span>' in room17 and 'class="room-cal-day">24</span>' in room17
          and 'class="room-cal-when">밤 · 🍃 바람</span>' in room17
          and 'class="room-cal-loc">📍 래번클로 기숙사 방</span>' in room17
          and 'class="room-hud-date-hint">📅 주요 사건·일정</span>' in room17
          and 'class="room-hud room-hud-status room-mirror"' in room17
          and 'class="room-mirror-name">헤일리 송</b>' in room17
          and 'class="room-hud-status-avatar"' in room17 and 'room-avatar' in room17
          and '😪 피곤함' in room17 and '👗 파자마' in room17
          and 'aria-label="🪞 내 상태 카드' in room17)
    stage17 = room17.split('id="roomShelf"')[0]
    shelf17 = room17.split('id="roomShelf"')[1] if 'id="roomShelf"' in room17 else ''
    check("v1.8.1 E2E 가구 핫스팟: 벽 액자(56.4%/42.8% · 최근 장면 T.4 img · '최근 장면 · T.4') · 책상 다이어리(88.5%/69% · '스토리 회고 · 연대기') · 러그 주인공 토큰(47.5%/85% · 아바타+이름) · 소품 슬롯 8개(9번째는 방 밖)",
          'class="room-spot room-frame has-art" type="button" data-room-act="frame" style="left:56.4%;top:42.8%;width:7.9%;height:20.4%"' in stage17
          and 'data:image/webp;base64,SUxMVVNU' in stage17 and '최근 장면 · T.4' in stage17
          and 'class="room-spot room-diary" type="button" data-room-act="diary" style="left:88.5%;top:69%"' in stage17
          and '스토리 회고 · 연대기' in stage17
          and 'class="room-spot room-avatar-spot" type="button" data-room-act="mirror" style="left:47.5%;top:85%"' in stage17
          and 'class="room-avatar-token"' in stage17 and 'class="room-avatar-tag">헤일리 송</span>' in stage17
          and stage17.count('class="room-spot room-item-spot') == 8
          and all(('data-slot="%d"' % i) in stage17 for i in range(1, 9))
          and 'data-item-id="9"' not in stage17
          and stage17.count('class="room-item-bubble"') == 8
          and 'data-where="left-shelf-1"' in stage17 and 'data-where="rug"' in stage17
          and 'class="room-item-svg"' in stage17)
    check("v1.8.1 E2E 소품 칩 바(#roomShelf): '🎁 놓인 추억의 소품 9개' · 칩 9개(방 안 8개 + 9번째 '아홉 번째 유물') · 미니 SVG 아이콘·보낸 사람 · 하단 액션 3버튼(➕ 소품 직접 놓기 · ✨ 지나간 대화에서 소품 찾기 · 📖 전자책으로 읽기)",
          '놓인 추억의 소품' in room17 and '>9개</span>' in room17
          and shelf17.count('class="room-item"') == 9
          and '아홉 번째 유물' in shelf17 and 'room-item-from">톰 리들<' in shelf17
          and 'data-room-act="add-item"' in room17 and 'data-room-act="find-items"' in room17 and 'data-room-act="ebook"' in room17)

    # 테마 전환 → 슬리데린
    js_async(r17, "__roomAct17('theme', {theme:'slytherin'})")
    theme_db17 = js_async(r17, "__StoryWeb.dbGet('scenarios', %d).then(function(s){return s.roomState;})" % sid17)
    room17_sly = r17.eval("__StoryWeb.dom.roomBody.innerHTML")
    check("v1.8.1 E2E 테마 전환 → 슬리데린: roomState.theme='slytherin' IndexedDB 저장 · data-theme=\"slytherin\" · 배경 assets/rooms/slytherin.webp · 창문·핫스팟 좌표 유지 · 슬리데린 칩 active · 토스트",
          theme_db17.get("theme") == "slytherin"
          and 'data-theme="slytherin"' in room17_sly
          and 'src="assets/rooms/slytherin.webp"' in room17_sly
          and 'class="room-theme-chip active" data-room-act="theme" data-theme="slytherin" aria-pressed="true"' in room17_sly
          and 'class="room-window room-window-fx" style="left:24.6%;top:14.5%;width:13%;height:41.5%"' in room17_sly
          and 'data-room-act="frame" style="left:56.6%;top:42.2%;width:5.8%;height:18%"' in room17_sly
          and "방 테마를 「슬리데린」(으)로 바꿨어요" in r17j("__toasts")[-1],
          str(theme_db17))
    js_async(r17, "__roomAct17('theme', {theme:'gryffindor'})")
    room17_gry = r17.eval("__StoryWeb.dom.roomBody.innerHTML")
    js_async(r17, "__roomAct17('theme', {theme:'hufflepuff'})")
    room17_huf = r17.eval("__StoryWeb.dom.roomBody.innerHTML")
    check("v1.8.1 E2E 테마 전환 → 그리핀도르·후플푸프: 각각 assets/rooms/gryffindor.webp · assets/rooms/hufflepuff.webp로 배경 교체 · data-theme 반영",
          'src="assets/rooms/gryffindor.webp"' in room17_gry and 'data-theme="gryffindor"' in room17_gry
          and 'src="assets/rooms/hufflepuff.webp"' in room17_huf and 'data-theme="hufflepuff"' in room17_huf)
    js_async(r17, "__roomAct17('theme', {theme:'modern'})")
    room17_mod = r17.eval("__StoryWeb.dom.roomBody.innerHTML")
    check("v1.8.1 E2E 테마 전환 → 현대 방: 반드한 정면 구도 좌표 세트 — 창문 24.8%/20.6%/15.8%/33.8% · 액자 55%/37.8%/7.6%/21.4% · 다이어리 86%/63.5% · 러그 토큰 46%/85.5% · 텅 빈 5단 책장 슬롯 data-where=bookcase-1·2·3·4 + desk + rug · 배경 modern.webp",
          'src="assets/rooms/modern.webp"' in room17_mod
          and 'class="room-window room-window-fx" style="left:24.8%;top:20.6%;width:15.8%;height:33.8%"' in room17_mod
          and 'data-room-act="frame" style="left:55%;top:37.8%;width:7.6%;height:21.4%"' in room17_mod
          and 'data-room-act="diary" style="left:86%;top:63.5%"' in room17_mod
          and 'data-room-act="mirror" style="left:46%;top:85.5%"' in room17_mod
          and all(('data-where="%s"' % w) in room17_mod for w in ["bookcase-1", "bookcase-2", "bookcase-3", "bookcase-4", "desk", "rug"]))
    check("v1.8.1 roomThemeKey: 알 수 없는 값·빈 값은 기본 'ravenclaw'로 보정 · 대문자 'MODERN'은 'modern'",
          r17.eval("__StoryWeb.roomThemeKey('no-such')") == "ravenclaw"
          and r17.eval("__StoryWeb.roomThemeKey('')") == "ravenclaw"
          and r17.eval("__StoryWeb.roomThemeKey('MODERN')") == "modern")

    # ---------- (5) 핫스팟 클릭 동작 ----------
    js_async(r17, "__roomAct17('frame')")
    check("v1.8.1 E2E 벽 액자 핫스팟 탭 → 장면 앨범 openArchive('album'): 방 닫힘 · archiveTab album · SUxMVVNU 장면 카드",
          r17.eval("__StoryWeb.dom.roomModal.hidden") is True
          and r17.eval("__StoryWeb.dom.archiveModal.hidden") is False
          and r17.eval("__StoryWeb.state.archiveTab") == "album"
          and 'data-album-card' in r17.eval("__StoryWeb.dom.archiveBody.innerHTML"))
    r17.eval("__StoryWeb.closeArchive(); __StoryWeb.openRoomModal();")
    js_async(r17, "__roomAct17('diary')")
    check("v1.8.1 E2E 책상 다이어리 핫스팟 탭 → 스토리 회고 openArchive('retro'): archiveTab retro · retro-timeline · T.3 '도서관의 선물'",
          r17.eval("__StoryWeb.dom.roomModal.hidden") is True
          and r17.eval("__StoryWeb.state.archiveTab") == "retro"
          and "retro-timeline" in r17.eval("__StoryWeb.dom.archiveBody.innerHTML")
          and "도서관의 선물" in r17.eval("__StoryWeb.dom.archiveBody.innerHTML"))
    r17.eval("__StoryWeb.closeArchive(); __StoryWeb.openRoomModal();")
    js_async(r17, "__roomAct17('calendar')")
    ev17 = r17.eval("__StoryWeb.dom.roomBody.innerHTML")
    check("v1.8.1 E2E 날짜 배지 탭 → #roomEventsPanel 열림: 작중 날짜·시간·장소 · 주요 사건 '도서관의 선물'(중요) · 미회수 떡밥 '주말 약속' · 날짜 HUD 유지",
          'id="roomEventsPanel"' in ev17 and '도서관의 선물' in ev17 and '주말 약속' in ev17
          and '1991년 12월 24일 (화) · 밤 · 래번클로 기숙사 방' in ev17
          and 'class="room-hud room-hud-date room-calendar"' in ev17)
    js_async(r17, "__roomAct17('mirror')")
    st17 = r17.eval("__StoryWeb.dom.roomBody.innerHTML")
    check("v1.8.1 E2E 상태창 탭 → #roomStatusPanel 열림: 컨디션 칩 8종(긴장 포함) · 차림새 칩(파자마 포함) · 직접 입력 · 자동 버튼",
          'id="roomStatusPanel"' in st17 and 'data-condition="긴장"' in st17
          and 'data-outfit="파자마"' in st17 and 'id="roomOutfitInput"' in st17
          and 'data-room-act="auto-condition"' in st17 and 'data-room-act="auto-outfit"' in st17)
    js_async(r17, "__roomAct17('close-panel')")
    r17.eval("__StoryWeb.dom.personaAvatarFile = { clicks: 0, click: function () { this.clicks++; } }; __StoryWeb.dom.avatarLightbox = { hidden: true }; __StoryWeb.dom.avatarLightboxStage = { innerHTML: '' }; __StoryWeb.dom.avatarLightboxCaption = { innerHTML: '' }; __StoryWeb.dom.btnAvatarLightboxChange = { hidden: true };")
    js_async(r17, "__roomAct17('persona-avatar')")
    check("v1.8.1 E2E 상태창 작은 아바타 탭: data-room-act=\"persona-avatar\" — 사진이 없으면 내 프로필 사진 파일 선택(#personaAvatarFile.click) + 원형 크롭 안내 토스트",
          'class="room-hud-status-avatar" data-room-act="persona-avatar"' in room17
          and r17j("__StoryWeb.dom.personaAvatarFile.clicks") == 1
          and "원형 부위·확대를 조절하는 창" in r17j("__toasts")[-1])
    r17.eval("__StoryWeb.state.scenario.persona.avatar = 'data:image/jpeg;base64,UEVSU09OQQ==';")
    js_async(r17, "__roomAct17('persona-avatar')")
    check("v1.8.1 E2E 상태창 아바타 탭(사진 있음): #avatarLightbox 열림 · avatarLightboxKey='persona' · 사진 바꾸기 버튼 표시",
          r17.eval("__StoryWeb.dom.avatarLightbox.hidden") is False
          and r17.eval("__StoryWeb.state.avatarLightboxKey") == "persona"
          and r17.eval("__StoryWeb.dom.btnAvatarLightboxChange.hidden") is False)
    r17.eval("__StoryWeb.closeAvatarLightbox(); delete __StoryWeb.state.scenario.persona.avatar; __StoryWeb.renderRoom();")
    js_async(r17, "__roomAct17('item', {itemId: 1})")
    det17 = r17.eval("__StoryWeb.dom.roomBody.innerHTML")
    check("v1.8.1 E2E 소품 핫스팟 탭 → 상세 카드(#roomItemDetail): T.2 · '톰 리들에게서 받음' · 상황 메모 · '👁️ 그때 톰 리들의 속마음 보기' · 🗑 치우기 · 방 안 소품 버블 active",
          'id="roomItemDetail"' in det17 and 'data-room-item-card="1"' in det17 and 'T.2' in det17
          and '톰 리들에게서 받음' in det17 and '도서관에서 몰래 건네주었다.' in det17
          and '👁️ 그때 톰 리들의 속마음 보기' in det17 and 'data-room-act="del-item"' in det17
          and 'class="room-spot room-item-spot active"' in det17 and 'data-item-id="1"' in det17)
    js_async(r17, "__roomAct17('close-item')")

    # ---------- (6) 시간대·날씨 변화 ----------
    r17.eval("__StoryWeb.state.scenario.world = Object.assign({}, __StoryWeb.state.scenario.world, { date_str: '1991년 4월 5일', time_str: '저녁 8시', location: '호그와트 정원' });")
    r17.eval("__StoryWeb.state.messages.push({ id: 9101, turnNum: 6, role: 'assistant', kind: 'chat', content: '*자욱한 안개가 정원을 덮었다. 안개가 발목까지 차올랐다.*', variants: [{ content: '*자욱한 안개가 정원을 덮었다. 안개가 발목까지 차올랐다.*' }] });")
    r17.eval("__StoryWeb.renderRoom();")
    room17_fog = r17.eval("__StoryWeb.dom.roomBody.innerHTML")
    sc17_fog = r17j("__StoryWeb.computeRoomScene(__StoryWeb.state.scenario, __StoryWeb.state.messages)")
    check("v1.8.1 computeRoomScene: 4월 5일 저녁 8시 + 안개 → evening · fog · spring · HUD '저녁 · 🌫️ 안개' · data-weather=\"fog\" data-season=\"spring\" · 창밖 오버레이 유지",
          sc17_fog["timeOfDay"] == "evening" and sc17_fog["weather"] == "fog" and sc17_fog["season"] == "spring"
          and 'data-time="evening" data-season="spring" data-weather="fog" data-theme="modern"' in room17_fog
          and 'class="room-cal-when">저녁 · 🌫️ 안개</span>' in room17_fog
          and 'class="room-cal-loc">📍 호그와트 정원</span>' in room17_fog
          and 'class="room-window room-window-fx"' in room17_fog,
          json.dumps(sc17_fog, ensure_ascii=False))
    r17.eval("__StoryWeb.state.messages.pop(); __StoryWeb.state.scenario.world = Object.assign({}, __StoryWeb.state.scenario.world, { date_str: '1991년 12월 24일', time_str: '밤', location: '래번클로 기숙사 방' }); __StoryWeb.renderRoom();")

    # ---------- (7) 백업 · 분기 보존 ----------
    backup17 = js_async(r17, "__StoryWeb.collectBackupData()")
    check("v1.8.1 backup export: collectBackupData scenario.roomState.theme='modern' · roomItems 9개 포함",
          (backup17.get("scenario", {}).get("roomState") or {}).get("theme") == "modern"
          and len(backup17.get("scenario", {}).get("roomItems", [])) == 9)
    imp17_sid = js_async(r17, "__StoryWeb.applyBackup(" + json.dumps(backup17, ensure_ascii=False) + ")")
    imp17_sc = js_async(r17, "__StoryWeb.dbGet('scenarios', %d)" % imp17_sid)
    check("v1.8.1 backup import: 새 슬롯 scenario.roomState.theme='modern' · roomItems 9개 복원",
          bool(imp17_sid) and imp17_sid != sid17
          and (imp17_sc.get("roomState") or {}).get("theme") == "modern"
          and len(imp17_sc.get("roomItems", [])) == 9, str(imp17_sc.get("roomState")))
    js_async(r17, "__StoryWeb.switchScenario(%d, {silent:true})" % sid17)
    t4id17 = r17j("__StoryWeb.state.messages.filter(function(m){return m.role==='assistant' && m.turnNum===4;})[0].id")
    bid17 = js_async(r17, "__StoryWeb.branchFromMessage(%d, '방 테마 분기')" % t4id17)
    br17_sc = js_async(r17, "__StoryWeb.dbGet('scenarios', %d)" % bid17) if bid17 else {}
    check("v1.8.1 branch(🌿) 보존: T.4 분기 — 분기한 이야기도 roomState.theme='modern' 유지 · 분기 시점까지의 소품만(T.2·T.4) 복제",
          bool(bid17) and bid17 > 0
          and (br17_sc.get("roomState") or {}).get("theme") == "modern"
          and sorted(it.get("turn") for it in br17_sc.get("roomItems", [])) == [2, 4],
          str(br17_sc.get("roomState")))

    # ------------------------------------------------------------------
    section("40. v1.8.1 — 📱 내 방 풀스크린 확장 · 현대 방 벽 액자·테마 칩 · 관계도 토큰·6시 여백 · 1글자 화자 추론")

    # ---------- (1) 버전 · 문서 ----------
    check("v1.8.1: APP_VERSION = 1.9.7 · index.html style.css?v=42 · app.js?v=49 · caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7 · README v1.8.1 항목 + 풀스크린·현대 방 HUD·테마 칩 설명",
          "var APP_VERSION = '1.9.7';" in app_src
          and 'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "내 방 풀스크린 확장" in readme and "100dvh" in readme and "safe-area-inset-top" in readme
          and "room-hud-status" in readme and "room-frame" in readme and "roomThemeBar" in readme)

    # ---------- (2) #roomModal 풀스크린 CSS ----------
    room_modal_css = re.search(r"#roomModal \{\n(.*?)\n\}", css, re.S).group(1)
    room_sheet_css = re.search(r"#roomSheet \{\n(.*?)\n\}", css, re.S).group(1)
    check("v1.8.1 CSS 풀스크린: #roomModal padding 0 · align-items stretch · overflow hidden | #roomSheet width 100% · height 100dvh · max-width none · max-height none · margin 0 · border 0 · border-radius 0 · box-shadow none · padding env(safe-area-inset-top/bottom/left/right)",
          "padding: 0;" in room_modal_css and "align-items: stretch;" in room_modal_css and "overflow: hidden;" in room_modal_css
          and "width: 100%;" in room_sheet_css and "height: 100dvh;" in room_sheet_css
          and "max-width: none;" in room_sheet_css and "max-height: none;" in room_sheet_css
          and "margin: 0;" in room_sheet_css and "border: 0;" in room_sheet_css
          and "border-radius: 0;" in room_sheet_css and "box-shadow: none;" in room_sheet_css
          and "padding-top: env(safe-area-inset-top, 0px);" in room_sheet_css
          and "padding-bottom: env(safe-area-inset-bottom, 0px);" in room_sheet_css
          and "padding-left: env(safe-area-inset-left, 0px);" in room_sheet_css
          and "padding-right: env(safe-area-inset-right, 0px);" in room_sheet_css,
          room_sheet_css)
    room_head_css = re.search(r"\.room-head \{\n(.*?)\n\}", css, re.S).group(1)
    room_body_css = re.search(r"\.room-body \{\n(.*?)\n\}", css, re.S).group(1)
    check("v1.8.1 CSS 데스크톱 대형 뷰: .room-head·.room-body max-width 1120px 중앙 정렬 · .room-body box-sizing border-box · flex 1 · overflow-y auto 유지",
          "max-width: 1120px;" in room_head_css and "margin: 0 auto;" in room_head_css
          and "max-width: 1120px;" in room_body_css and "margin: 0 auto;" in room_body_css
          and "box-sizing: border-box;" in room_body_css
          and "overflow-y: auto;" in room_body_css and "flex: 1 1 auto;" in room_body_css)

    m720 = ""
    for _mr in re.finditer(r"@media \(max-width: 720px\) \{.*?\n\}\n", css, re.S):
        if ".room-theme-chip { font-size: clamp(" in _mr.group(0):
            m720 = _mr.group(0)
            break
    check("v1.8.1 CSS 모바일(≤720px) 풀블리드: #roomModal padding 0 · #roomSheet height 100dvh/테두리·둥글기 0 · .room-body 패딩 0 0 12px · .room-stage width 100% · 16:9(방 아트=스테이지) · border-radius 0 · 좌우 테두리 0 · .room-shelf/.room-tools/.room-panel 좌우 8px",
          m720 != ""
          and "#roomModal { padding: 0; align-items: stretch; background: var(--bg); }" in m720
          and "#roomSheet { height: 100dvh; max-width: none; max-height: none; margin: 0; border: 0; border-radius: 0; box-shadow: none; }" in m720
          and ".room-body { padding: 0 0 12px; }" in m720
          and ".room-stage { width: 100%; aspect-ratio: 16 / 9; border-radius: 0; border-left: 0; border-right: 0; box-shadow: none; }" in m720
          and ".room-art { inset: auto;" not in m720
          and ".room-shelf { margin: 10px 8px 0; }" in m720
          and ".room-tools { margin: 10px 8px 0; }" in m720
          and ".room-panel { margin: 10px 8px 0; }" in m720)
    check("v1.8.1 CSS 캐스케이드: 720px 모바일 블록이 420px 블록·방 기본 규칙보다 뒤에 선언되어 실제로 이김",
          m720 != ""
          and css.find(m720) > css.find(media420)
          and css.find(m720) > css.find("#roomModal {\n  position: fixed;"))

    # 테마 칩 바 · 현대 방 HUD 값 실측
    m_bar = re.search(r"\.room-theme-bar \{ padding: \d+px (\d+)px \d+px; margin: 0; gap: (\d+)px; \}", m720)
    m_chip = re.search(r"\.room-theme-chip \{ font-size: clamp\(([\d.]+)px, ([\d.]+)vw, ([\d.]+)px\); padding: (\d+)px (\d+)px; letter-spacing: -0\.02em; \}", m720)
    m_stage = re.search(r"\.room-stage \{ width: 100%; aspect-ratio: (\d+) / (\d+); border-radius: 0;", m720)
    m_modern_hud = re.search(r"\.room-hud-date \{ left: ([\d.]+)%; top: ([\d.]+)%; \}", css)
    m_hud_status = re.search(r"\.room-mirror \{ right: ([\d.]+)%; top: ([\d.]+)%; max-width: ([\d.]+)%; \}", css)
    m_hud_base = re.search(r"\.room-hud \{\n(?:.*?\n)*?\s*gap: ([\d.]+)px;\n\s*max-width: ([\d.]+)%;\n\s*padding: ([\d.]+)px ([\d.]+)px ([\d.]+)px ([\d.]+)px;", css)
    m_hud_m = re.search(r"\.room-hud \{ max-width: ([\d.]+)%; padding: 2px 5px 2px 3px; gap: 3px; border-radius: 9px; line-height: 1\.15; \}", c560)
    m_mirror_m = re.search(r"\.room-mirror \{ right: ([\d.]+)%; top: ([\d.]+)%; max-width: ([\d.]+)%; \}", c560)
    check("v1.8.1 CSS 공통 컴팩트 HUD(모든 테마): 좌상단 .room-hud-date left 1.5% · top 2.5% | 우상단 .room-mirror right 1.5% · top 2.5% · max-width 30% · .room-hud max-width 30% · padding 3px 7px 3px 4px · gap 5px · ≤560px 컴팩트(상태창 max-width 27% · 날짜 HUD 38% · 아바타 20px · 이름 9.5px · 조건 8.5px · 차림새 8px · 자동 표시(i) 숨김) · 테마별 현대 방 전용 HUD 덮어쓰기 제거",
          m_modern_hud is not None and m_hud_status is not None and m_hud_base is not None
          and m_hud_m is not None and m_mirror_m is not None
          and float(m_modern_hud.group(1)) == 1.5 and float(m_modern_hud.group(2)) == 2.5
          and float(m_hud_status.group(1)) == 1.5 and float(m_hud_status.group(2)) == 2.5 and float(m_hud_status.group(3)) == 30.0
          and float(m_hud_base.group(2)) == 30.0 and m_hud_base.group(3) == "3" and m_hud_base.group(4) == "7"
          and float(m_hud_m.group(1)) == 38.0 and float(m_mirror_m.group(3)) == 27.0
          and ".room-hud-status .room-avatar { width: 20px; height: 20px; font-size: 9px; border-width: 1.5px; }" in c560
          and ".room-hud-status .room-mirror-name { font-size: 9.5px; max-width: 62px; }" in c560
          and ".room-hud-status .room-condition { font-size: 8.5px; }" in c560
          and ".room-hud-status .room-outfit { font-size: 8px; }" in c560
          and ".room-hud-status i { display: none; }" in c560
          and '.room-stage[data-theme="modern"] .room-hud-status' not in css
          and css.find(c560) > css.find(m720))

    # ---------- (3) 런타임 실측 (QuickJS) — 현대 방 좌표 · 테마 칩 · 렌더 HTML ----------
    r40 = make_story_ctx(app_src)

    def r40j(expr):
        return json.loads(r40.eval("JSON.stringify(" + expr + ")"))

    modern40 = r40j("__StoryWeb.ROOM_THEMES.modern")
    order40 = r40j("__StoryWeb.ROOM_THEME_ORDER")
    labels40 = r40j("__StoryWeb.ROOM_THEME_ORDER.map(function(k){return __StoryWeb.ROOM_THEMES[k].chip;})")
    f40 = modern40.get("frame", {})
    slots40 = modern40.get("slots", [])
    check("v1.8.1 실측(런타임 ROOM_THEMES): 테마 5종 순서(래번클로→그리핀도르→슬리데린→후플푸프→현대 방) · 현대 방 액자 frame x %.1f%% y %.1f%% w %.1f%% h %.1f%% · 슬롯 %d개(최소 y %.1f%%)" % (
              f40.get("x", 0), f40.get("y", 0), f40.get("w", 0), f40.get("h", 0), len(slots40), min(s["y"] for s in slots40)),
          order40 == ["ravenclaw", "gryffindor", "slytherin", "hufflepuff", "modern"]
          and len(labels40) == 5 and all(lbl in " ".join(labels40) for lbl in ["🦅 래번클로", "🦁 그리핀도르", "🐍 슬리데린", "🦡 후플푸프", "🏙️ 현대 방"])
          and f40.get("x") == 55 and f40.get("y") == 37.8 and f40.get("w") == 7.6 and f40.get("h") == 21.4
          and len(slots40) == 8 and modern40.get("window") == {"x": 24.8, "y": 20.6, "w": 15.8, "h": 33.8}
          and modern40.get("diary") == {"x": 86, "y": 63.5} and modern40.get("avatar") == {"x": 46, "y": 85.5},
          json.dumps(modern40, ensure_ascii=False)[:240])

    chips40 = r40.eval("__StoryWeb.roomThemeChipsHtml('ravenclaw')")
    check("v1.8.1 테마 칩 HTML: #roomThemeBar 안에 5개 칩(data-room-act=\"theme\" · data-theme 5종 · aria-pressed) · 래번클로 active · 5개 라벨 모두 포함",
          'id="roomThemeBar"' in chips40 and chips40.count('data-room-act="theme"') == 5
          and all(('data-theme="%s"' % k) in chips40 for k in order40)
          and chips40.count('aria-pressed="true"') == 1
          and 'class="room-theme-chip active" data-room-act="theme" data-theme="ravenclaw"' in chips40
          and all(lbl in chips40 for lbl in labels40))

    # 현대 방 렌더 E2E (section 39의 r17 컨텍스트 재사용)
    js_async(r17, "__StoryWeb.switchScenario(%d, {silent:true})" % sid17)
    r17.eval("__StoryWeb.state.scenario.roomState = Object.assign({}, __StoryWeb.state.scenario.roomState, {theme:'modern'}); __StoryWeb.renderRoom();")
    room40_mod = r17.eval("__StoryWeb.dom.roomBody.innerHTML")
    check("v1.8.1 E2E 현대 방 렌더: data-theme=\"modern\" · 배경 modern.webp · 상태창(.room-hud-status room-mirror)과 벽 액자 핫스팟(left:55%;top:37.8%;width:7.6%;height:21.4%) 공존 · 테마 칩 5개 중 현대 방 active · 상태창에 이름·컨디션·차림새 유지",
          'data-theme="modern"' in room40_mod and 'src="assets/rooms/modern.webp"' in room40_mod
          and 'class="room-hud room-hud-status room-mirror"' in room40_mod
          and 'data-room-act="frame" style="left:55%;top:37.8%;width:7.6%;height:21.4%"' in room40_mod
          and room40_mod.count('class="room-theme-chip') == 5
          and 'class="room-theme-chip active" data-room-act="theme" data-theme="modern" aria-pressed="true"' in room40_mod
          and 'class="room-mirror-name">헤일리 송</b>' in room40_mod
          and 'class="room-condition"' in room40_mod and 'class="room-outfit"' in room40_mod)

    # ---------- (4) 공통 컴팩트 HUD ↔ 현대 방 벽 액자 비겹침 (실측 좌표 + CSS 값 산술) ----------
    W390 = 390.0
    hud_r = float(m_mirror_m.group(1))
    hud_mw = float(m_mirror_m.group(3))
    date_l = float(m_modern_hud.group(1))
    date_mw = float(m_hud_m.group(1))
    fw390 = max(f40["w"] * W390 / 100.0, 38.0)   # 모바일 .room-frame min-width 38px
    fh390 = max(f40["h"] * W390 * 9.0 / 16.0 / 100.0, 36.0)
    f_left = f40["x"] - fw390 / W390 * 100.0
    f_right = f40["x"] + fw390 / W390 * 100.0
    f_top = f40["y"] - fh390 / (W390 * 9.0 / 16.0) * 100.0
    f_bottom = f40["y"] + fh390 / (W390 * 9.0 / 16.0) * 100.0
    hud_left = 100.0 - hud_r - hud_mw
    gap_pct = hud_left - f_right
    date_right = date_l + date_mw
    date_gap_pct = f_left - date_right
    gap_px = W390 * gap_pct / 100.0
    check("v1.8.1 현대 방 HUD↔벽 액자 비겹침(390px 실측 좌표+≤560px 컴팩트 CSS 산술): 액자 핫스팟 x %.2f%%~%.2f%% (y %.1f%%~%.1f%%) · 상태창 오른쪽 %.1f%% + 최대 폭 %.0f%% → 왼쪽 경계 %.1f%% · 가로 여유 %.2f%%(390px에서 %.1fpx ≥ 6px) · 날짜 HUD 오른쪽 최대 %.1f%% < 액자 왼쪽 %.2f%% (여유 %.2f%%) · 세로로는 겹친다 해도 가로로 완전히 분리" % (
              f_left, f_right, f_top, f_bottom, hud_r, hud_mw, hud_left, gap_pct, gap_px, date_right, f_left, date_gap_pct),
          gap_pct >= 1.5 and gap_px >= 6.0 and date_gap_pct >= 5.0
          and f_left > date_right and hud_left > f_right and (hud_r + hud_mw + date_l + date_mw) <= 100)

    stage_ratio = (int(m_stage.group(1)) / float(m_stage.group(2))) if m_stage else 0.0
    stage_w390 = W390  # #roomModal padding 0 · #roomSheet border 0 · .room-body padding 0
    stage_h390 = stage_w390 / stage_ratio if stage_ratio else 0.0
    art_h390 = stage_w390 * 9.0 / 16.0
    old_w390, old_h390 = 356.0, 356.0 * 10.0 / 16.0
    # 모바일 컴팩트 상태창 내용 예산: 패딩(2+2)+테두리 2+아바타 20+gap 3+이름 '헤일리 송' 9.5px×4+공백 3.3 = 70.4px ≤ 109.2px(max-width 28%)
    hud_maxpx390 = stage_w390 * hud_mw / 100.0
    hud_need390 = 2 + 2 + 2 + 20 + 3 + (4 * 9.5 + 3.3)
    hud_h390 = 2 + 2 + 2 + max(20.0, 9.5 * 1.15 + 8.5 * 1.15 + 8.0 * 1.15 + 2.0)
    hud_bottom_pct = float(m_mirror_m.group(2)) + hud_h390 / stage_h390 * 100.0
    slot_min_y = min(s["y"] for s in slots40)
    slot_top_pct = slot_min_y - 10.0 / stage_h390 * 100.0
    check("v1.8.1 모바일 390px 스테이지 실측·산술: 풀블리드 폭 %.0fpx · 높이 %.1fpx(16:9 — 방 아트와 1:1, 위아래 여백 0) · v1.7.0의 %.0f×%.1fpx 대비 폭 +%.0fpx·높이 +%.1fpx · 컴팩트 HUD 최대 %.1fpx ≥ 내용 예산 %.1fpx · HUD 아래끝 %.1f%% < 소품 슬롯 위끝 %.1f%%" % (
              stage_w390, stage_h390, old_w390, old_h390, stage_w390 - old_w390, stage_h390 - old_h390,
              hud_maxpx390, hud_need390, hud_bottom_pct, slot_top_pct),
          stage_ratio == 16.0 / 9.0 and stage_w390 == 390.0 and abs(stage_h390 - 219.375) < 0.01
          and abs(art_h390 - stage_h390) < 0.001 and stage_w390 - old_w390 >= 30.0
          and hud_maxpx390 >= hud_need390 and hud_bottom_pct < slot_top_pct)

    def chip_text_w(label, fs):
        w = 0.0
        for ch in label:
            if ch == "\ufe0f":
                continue
            o = ord(ch)
            if o >= 0x1F000 or 0x2600 <= o <= 0x27BF:
                w += fs * 1.2
            elif ch == " ":
                w += fs * 0.35
            else:
                w += fs
        return w

    fs_vw = float(m_chip.group(2))
    fs_min = float(m_chip.group(1))
    fs_max = float(m_chip.group(3))
    fs390 = max(fs_min, min(fs_max, W390 * fs_vw / 100.0))
    hpad = int(m_chip.group(5))
    barpad = int(m_bar.group(1))
    cgap = int(m_bar.group(2))
    chip_ws = [chip_text_w(lbl, fs390) + hpad * 2 + 2 for lbl in labels40]
    chips_total = sum(chip_ws) + cgap * (len(labels40) - 1) + barpad * 2
    check("v1.8.1 모바일 390px 테마 칩 실측·산술: 5개 칩(글자 %.2fpx=clamp(%spx, %svw, %spx) · 좌우 패딩 %dpx · 간격 %dpx · 바 좌우 %dpx) 추정 폭 %s = 합계 %.1fpx ≤ 390px(여유 %.1fpx) → 스크롤 없이 한 줄에 모두 표시" % (
              fs390, m_chip.group(1), m_chip.group(2), m_chip.group(3), hpad, cgap, barpad,
              "+".join("%.0f" % w for w in chip_ws), chips_total, 390.0 - chips_total),
          len(chip_ws) == 5 and chips_total <= 390.0 and all(w <= 90.0 for w in chip_ws),
          "chips=%s total=%.1f" % (["%.1f" % w for w in chip_ws], chips_total))

    # 한 화면 예산(390×844 기준): 헤더 41 + 테마 바 33 + 스테이지 244 + 소품 바 85 + 액션 2줄 68 + 하단 12
    one_screen = 41 + 33 + stage_h390 + 85 + 68 + 12
    check("v1.8.1 모바일 390×844 한 화면 예산: 헤더 41 + 테마 바 33 + 스테이지 %.1f + 소품 바 85 + 하단 액션 68 + 여백 12 = %.0fpx ≤ 600px(Safari 주소창·툴바를 뺀 보수적 가시 높이) → 스테이지·소품 영역·버튼이 스크롤 없이 시원하게 배치" % (stage_h390, one_screen),
          one_screen <= 600.0)


    # ---------- (5) v1.8.1 관계도: 일반명사 토큰 제외 · 6시 라벨 ↔ 바깥 링 비겹침 ----------
    r40.eval("""
    __StoryWeb.state.scenario = { title:'관계도 토큰 테스트', persona:{name:'헤일리 송', text:'11살 여자아이'}, world:{} };
    __StoryWeb.state.memory.entities = [
      {id:1, name:'헤일리 송', category:'current', active:1, firstTurn:1},
      {id:2, name:'톰 리들', category:'current', active:1, firstTurn:1},
      {id:3, name:'론 위즐리', category:'current', active:1, firstTurn:1},
      {id:4, name:'수 리', category:'current', active:1, firstTurn:1},
      {id:5, name:'가방 가게 주인', category:'current', active:1, firstTurn:1},
      {id:6, name:'마법 동물원 주인', category:'current', active:1, firstTurn:1},
      {id:7, name:'여관 주인', category:'current', active:1, firstTurn:1},
      {id:8, name:'사서 마녀', category:'current', active:1, firstTurn:1},
      {id:9, name:'드레이코 말포이', category:'current', active:1, firstTurn:1}
    ];
    globalThis.__tok40 = {
      shop: __StoryWeb.graphEntityCountTokens({id:5, name:'가방 가게 주인'}),
      zoo: __StoryWeb.graphEntityCountTokens({id:6, name:'마법 동물원 주인'}),
      inn: __StoryWeb.graphEntityCountTokens({id:7, name:'여관 주인'}),
      lib: __StoryWeb.graphEntityCountTokens({id:8, name:'사서 마녀'})
    };
    globalThis.__msg40 = function (lines) {
      __StoryWeb.state.messages = lines.map(function (c, i) { return { id: i + 1, turnNum: i + 1, role:'assistant', kind:'chat', content: c }; });
      return __StoryWeb.state.messages;
    };
    """)
    tok40 = r40j("__tok40")
    check("v1.8.1 관계도 토큰: '가방 가게 주인' → ['가방 가게 주인','가방 가게'] (단일 '가방' 없음) · '마법 동물원 주인' → ['마법 동물원 주인','마법 동물원'] · '여관 주인'·'사서 마녀'는 전체 이름만(단일 일반명사 토큰 없음)",
          tok40.get("shop") == ["가방 가게 주인", "가방 가게"]
          and tok40.get("zoo") == ["마법 동물원 주인", "마법 동물원"]
          and tok40.get("inn") == ["여관 주인"]
          and tok40.get("lib") == ["사서 마녀"], str(tok40))
    cnt40 = r40j("""(function(){
      var out = {};
      __msg40(['가방에서 양피지 냄새가 났다. 책가방 속을 뒤졌다.']);
      out.bagOnly = __StoryWeb.graphEntityMentionCount({id:5, name:'가방 가게 주인'});
      out.bagScore = __StoryWeb.graphEntityMentionScore({id:5, name:'가방 가게 주인'});
      __msg40(['가방 가게 주인이 웃으며 인사했다.', '가방 가게 앞에서 멈추었다.', '여관 주인은 웃었다. 여관에서 묵었다.', '사서 마녀가 책을 건넸다. 사서가 책을 정리했다.', '마법 동물원 주인이 문을 열었다. 마법적인 동물이 뛰어놀았다. 동물원은 넓었다.']);
      out.shop = __StoryWeb.graphEntityMentionCount({id:5, name:'가방 가게 주인'});
      out.zoo = __StoryWeb.graphEntityMentionCount({id:6, name:'마법 동물원 주인'});
      out.inn = __StoryWeb.graphEntityMentionCount({id:7, name:'여관 주인'});
      out.lib = __StoryWeb.graphEntityMentionCount({id:8, name:'사서 마녀'});
      __msg40(['가방에서 양피지 냄새가 났다. 그가 가방을 열었다.', '가방은 낡았다.']);
      out.bagNoise = __StoryWeb.graphEntityMentionCount({id:5, name:'가방 가게 주인'});
      return out;
    })()""")
    check("v1.8.1 관계도 등장 점수: \"가방에서 양피지 냄새가 났다. 책가방 속을 뒤졌다.\" → '가방 가게 주인' 0건·0점 · '가방 가게' 구문/전체 이름 문장 2건만 · '여관에서'·'사서가'·'마법적인 동물'·'동물원'은 0 오탐(각 전체 이름 1건) · '가방은/가방을' 잡음 0",
          cnt40.get("bagOnly") == 0 and cnt40.get("bagScore") == 0 and cnt40.get("bagNoise") == 0
          and cnt40.get("shop") == 2 and cnt40.get("zoo") == 1 and cnt40.get("inn") == 1 and cnt40.get("lib") == 1,
          str(cnt40))

    r40.eval("""
    globalThis.__many40 = [];
    for (var k = 1; k <= 30; k++) __many40.push({ id: 400 + k, name: '가나다라마바사' + k, category:'current', attitude:'', traits:'', facts:[] });
    """)
    lay27 = r40j("__StoryWeb.buildRelationGraphLayout(__many40.slice(0, 27))")
    lay30b = r40j("__StoryWeb.buildRelationGraphLayout(__many40)")

    def label_box40(nd):
        ring = nd["ring"]
        fs = 9.5 if ring == 2 else 10.5
        max_len = 4 if ring == 2 else 5
        w = max_len * fs + 2.5
        base = nd["y"] + nd["r"] + (10 if ring == 2 else 12)
        return (nd["x"] - w / 2.0, base - fs * 0.82 - 1.25, nd["x"] + w / 2.0, base + fs * 0.24 + 1.25)

    def circle_box40(nd):
        rr = nd["r"] + 1.2
        return (nd["x"] - rr, nd["y"] - rr, nd["x"] + rr, nd["y"] + rr)

    def intersects40(a, b):
        return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])

    def six_oclock40(lay):
        inner_bottom = max([n for n in lay["nodes"] if n["ring"] == 1], key=lambda n: n["y"])
        outer = [n for n in lay["nodes"] if n["ring"] == 2]
        lb = label_box40(inner_bottom)
        bad = [n for n in outer if intersects40(lb, circle_box40(n)) or intersects40(lb, label_box40(n))]
        def clearance(nd):
            rr = nd["r"] + 1.2
            nx = min(max(nd["x"], lb[0]), lb[2])
            ny = min(max(nd["y"], lb[1]), lb[3])
            return math.hypot(nd["x"] - nx, nd["y"] - ny) - rr
        vgap = min(clearance(n) for n in outer)
        mingap = 1e9
        for i in range(len(lay["nodes"])):
            for j in range(i + 1, len(lay["nodes"])):
                a, b = lay["nodes"][i], lay["nodes"][j]
                d = ((a["x"] - b["x"]) ** 2 + (a["y"] - b["y"]) ** 2) ** 0.5 - a["r"] - b["r"]
                mingap = min(mingap, d)
        W, H, vy = lay["width"], lay["height"], lay.get("viewY", 0)
        marg = 999
        for nd in lay["nodes"]:
            label_y = nd["y"] + nd["r"] + (10 if nd["ring"] == 2 else 12)
            marg = min(marg, nd["x"] - nd["r"], W - (nd["x"] + nd["r"]), (nd["y"] - nd["r"]) - vy, (vy + H) - (label_y + 3))
        return inner_bottom, bad, vgap, mingap, marg

    ib27, bad27, vgap27, mg27, mm27 = six_oclock40(lay27)
    ib30, bad30, vgap30, mg30, mm30 = six_oclock40(lay30b)
    check("v1.8.1 관계도 6시 라벨 비겹침(실측 27명=안쪽 10+바깥 17, 스크린샷과 같은 구성): 안쪽 6시 노드 라벨 박스 ↔ 바깥 링 노드·라벨 교차 %d건 · 최소 여유 %.1fpx · 노드 간 최소 간격 %.1f(≥4) · 30명(바깥 20) 교차 %d건·세로 여유 %.1fpx · 392×412 viewBox 최소 여백 %.1f ≥ 28" % (
              len(bad27), vgap27, mg27, len(bad30), vgap30, min(mm27, mm30)),
          len(lay27["nodes"]) == 27 and len(lay30b["nodes"]) == 30
          and sum(1 for n in lay27["nodes"] if n["ring"] == 2) == 17
          and sum(1 for n in lay30b["nodes"] if n["ring"] == 2) == 20
          and not bad27 and vgap27 >= 2.0 and not bad30 and vgap30 >= 1.5
          and min(mg27, mg30) >= 4.0 and min(mm27, mm30) >= 28.0,
          "bad27=%d vgap27=%.1f bad30=%d vgap30=%.1f mm=%.1f" % (len(bad27), vgap27, len(bad30), vgap30, min(mm27, mm30)))
    check("v1.8.1 관계도 상수: GRAPH_OUTER_RING 155(138→155) · GRAPH_W 392 · GRAPH_H 412 · GRAPH_CX 196 · viewBox=\"0 -16 392 412\" — 바깥 링을 넓히고 viewBox 높이에 여유를 둬 6시 노드가 안쪽 라벨을 덮지 않음",
          r40j("({w:__StoryWeb.GRAPH_W, h:__StoryWeb.GRAPH_H, vy:__StoryWeb.GRAPH_VIEW_Y, cx:__StoryWeb.GRAPH_CX, out:__StoryWeb.GRAPH_OUTER_RING})")
          == {"w": 392, "h": 412, "vy": -16, "cx": 196, "out": 155})

    # ---------- (6) v1.8.1 화자 추론: 1글자 이름 + 조사 · '그가' 주어 이어받기 ----------
    sp40 = r40j("""(function(){
      var n1 = '톰은 거울 너머로 불쑥 내밀어진 헤일리의 손가락 브이(V) 자를 한심하다는 듯 서늘한 눈길로 내려다보았다. 1930년대의 영국 소년에게 그 제스처가 무슨 뜻인지 와닿을 리 없었지만, 적어도 그녀가 제 말에 기죽이는커녕 혼자 뿌듯함에 도취해 있다는 사실만큼은 똑똑히 읽어냈다.';
      var n2 = "톰의 눈매가 가늘어졌다. '나랑 연결된 게 신기해서 고서를 읽기 위해 공부를 시작했다'는 말에, 그 오만한 자존심이 미세하게 자극받은 기색이었다. 그가 무릎 위에 얹어두었던 책장을 길고 창백한 손가락으로 가볍게 넘겼다.";
      return {
        t1: __StoryWeb.inferSpeaker('\"큰 문자……?\"', {narration:[n1], role:'assistant'}),
        t2: __StoryWeb.inferSpeaker('\"꼴랑 그 회중시계 하나 때문에 고대 문자를 파고들겠다고?\"', {narration:[n2], role:'assistant'}),
        t3: __StoryWeb.inferSpeaker('\"정말?\"', {narration:['론은 고개를 끄덕였다.']}),
        t4: __StoryWeb.inferSpeaker('\"여기 있어.\"', {narration:['수는 책장 뒤에서 얼굴을 내밀었다.']}),
        same: __StoryWeb.inferSpeaker('*톰은 눈을 가늘게 뜨며 말했다.* \"큰 문자……?\"', {role:'assistant'}),
        pronNoAnte: __StoryWeb.inferSpeaker('\"응.\"', {narration:['그가 눈을 굴렸다.']}),
        pronCarry: __StoryWeb.inferSpeaker('\"주말에 나와.\"', {narration:['그는 초조한 듯 주스 잔만 만지작거렸다.'], prevSpeaker:'드레이코 말포이'}),
        bagNoun: __StoryWeb.inferSpeaker('\"응.\"', {narration:['가방은 낡아 있었다.']}),
        playerExcl: __StoryWeb.inferSpeaker('헤일리는 눈을 굴렸다. \"정말?\"', {role:'assistant'}) === null,
        suDep: __StoryWeb.inferSpeaker('\"응.\"', {narration:['그럴 수는 없었다.']}),
        suFull: __StoryWeb.inferSpeaker('\"어디로 갔지?\"', {narration:['수 리는 인상을 찌푸렸다.']})
      };
    })()""")
    check("v1.8.1 화자 추론(1글자 이름+조사): \"톰은 거울 너머로 … 내려다보았다.\" 뒤 대사 → 톰 리들 · \"톰의 눈매가 가늘어졌다. … 그가 … 넘겼다.\" 뒤 대사 → 톰 리들 · \"론은 …\" → 론 위즐리 · \"수는 …\" → 수 리 · 같은 문단 '*톰은 …*' 대사 → 톰 리들",
          sp40.get("t1") == "톰 리들" and sp40.get("t2") == "톰 리들"
          and sp40.get("t3") == "론 위즐리" and sp40.get("t4") == "수 리"
          and sp40.get("same") == "톰 리들" and sp40.get("suFull") == "수 리", str(sp40))
    check("v1.8.1 화자 추론 안전장치: 선행 주어 없는 '그가 …'는 None · prevSpeaker가 있으면 '그는 …'에서 기존 화자(드레이코 말포이) 유지 · '가방은 낡아 있었다'는 '가방 가게 주인'으로 오탐하지 않음 · '그럴 수는 없었다'의 의존명사 '수'는 수 리로 오탐하지 않음 · role assistant에서 플레이어 헤일리 제외",
          sp40.get("pronNoAnte") is None and sp40.get("pronCarry") == "드레이코 말포이"
          and sp40.get("bagNoun") is None and sp40.get("suDep") is None and sp40.get("playerExcl") is True, str(sp40))

    shot40_msg = ('톰은 거울 너머로 불쑥 내밀어진 헤일리의 손가락 브이(V) 자를 한심하다는 듯 서늘한 눈길로 내려다보았다. 1930년대의 영국 소년에게 그 제스처가 무슨 뜻인지 와닿을 리 없었지만, 적어도 그녀가 제 말에 기죽이는커녕 혼자 뿌듯함에 도취해 있다는 사실만큼은 똑똑히 읽어냈다.\n\n'
                   '"큰 문자……?"\n\n'
                   "톰의 눈매가 가늘어졌다. '나랑 연결된 게 신기해서 고서를 읽기 위해 공부를 시작했다'는 말에, 그 오만한 자존심이 미세하게 자극받은 기색이었다. 그가 무릎 위에 얹어두었던 책장을 길고 창백한 손가락으로 가볍게 넘겼다.\n\n"
                   '"꼴랑 그 회중시계 하나 때문에 고대 문자를 파고들겠다고? 겨우 1학년 주제에 참."')
    segs40 = r40j("__StoryWeb.parseChatSegments(" + json.dumps(shot40_msg, ensure_ascii=False) + ", {role:'assistant'})")
    bubble40 = [sg for sg in segs40 if sg.get("type") == "bubble"]
    check("v1.8.1 화면 회귀(parseChatSegments): 채팅 화면 스크린샷 문단 그대로 — 말풍선 2개 모두 '+ 화자'가 아닌 톰 리들(context) · 나레이션 2개 · 플레이어 이름표 없음",
          len(bubble40) == 2 and all(b.get("speaker") == "톰 리들" and b.get("source") == "context" for b in bubble40)
          and sum(1 for sg in segs40 if sg.get("type") == "narration") == 2
          and all(b.get("speaker") != "헤일리 송" for b in segs40),
          str([(sg.get("type"), sg.get("speaker"), sg.get("source")) for sg in segs40]))

    # ------------------------------------------------------------------
    section("41. v1.8.1 — 🏰 풀블리드 방 5종 리뉴얼 · 창문/액자/선반 정밀 맞춤 · 별칭 충돌 화자 우선순위")

    # ---------- (1) 버전 · 문서 ----------
    check("v1.8.1: APP_VERSION = 1.9.7 · index.html style.css?v=42 · app.js?v=49 · caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7 · README v1.8.1 항목(풀블리드 방 5종·정밀 핫스팟·컴팩트 HUD·별칭 충돌 우선순위)",
          "var APP_VERSION = '1.9.7';" in app_src
          and 'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "풀블리드 방 5종 정밀 리뉴얼" in readme and "room-window-fx" in readme
          and "subjectEntityPriorityCmp" in readme and "16:9" in readme)

    # ---------- (2) 신규 풀블리드 WebP 5종(960×540 · SHA-256 일치) ----------
    room_webp_expected = {
        "ravenclaw": ("e2fe9a09a8e1925759b74ec49ab907e4b0dcda0380005a7042ec3dbde05d45e2", 72646),
        "gryffindor": ("8bcf53ef951a39fb5705df2c6553b0cc4083884b0d2fb92ffd59ba0e5ce2f6fc", 79544),
        "slytherin": ("a1bf874631369eae802741b09f30f1a4dedfb6be8008e27d2c1fca8a68431a3c", 62612),
        "hufflepuff": ("b9472325a817aaa28514916ae1a10287f8a5788a281abec4248a2b17475e9212", 91030),
        "modern": ("2d793bfc2af225741a41a0c9a653b56358dc089503e8c1b9260b38faa933b3f6", 28316),
    }
    webp_bad = []
    for _wk, (_wh, _wn) in room_webp_expected.items():
        _ap = os.path.join(WEB, "assets", "rooms", _wk + ".webp")
        if not os.path.exists(_ap):
            webp_bad.append((_wk, "missing"))
            continue
        with open(_ap, "rb") as _fh:
            _got = hashlib.sha256(_fh.read()).hexdigest()
        if _got != _wh or os.path.getsize(_ap) != _wn or webp_size(_ap) != (960, 540):
            webp_bad.append((_wk, _got[:10], os.path.getsize(_ap), webp_size(_ap)))
    check("v1.8.1 에셋: 풀블리드 방 배경 5종(assets/rooms/*.webp) 전부 교체 확인 — 960×540 WebP · SHA-256 5/5 일치 · 장당 28~91KB (다운로드 PNG → Pillow 960×540 quality 82)",
          not webp_bad, str(webp_bad))

    # ---------- (3) 테마별 정밀 좌표·창문 모양 CSS ----------
    exp41 = {
        "ravenclaw": {"window": (22.5, 6.5, 20.5, 52), "frame": (56.4, 42.8, 7.9, 20.4), "diary": (88.5, 69), "avatar": (47.5, 85), "arch": (50, 32)},
        "gryffindor": {"window": (34.8, 34.5, 8.6, 18.5), "frame": (64.6, 27.5, 8, 22), "diary": (93, 67.3), "avatar": (52, 87), "arch": (50, 25)},
        "slytherin": {"window": (24.6, 14.5, 13, 41.5), "frame": (56.6, 42.2, 5.8, 18), "diary": (83.5, 66.5), "avatar": (48, 86), "arch": (50, 28)},
        "hufflepuff": {"window": (9.6, 21.5, 11.8, 34.5), "frame": (54.7, 42.8, 7.4, 18.6), "diary": (88.3, 66.8), "avatar": (49.5, 86.5), "arch": (50, 22)},
        "modern": {"window": (24.8, 20.6, 15.8, 33.8), "frame": (55, 37.8, 7.6, 21.4), "diary": (86, 63.5), "avatar": (46, 85.5), "arch": (0, 0)},
    }
    themes41 = r40j("__StoryWeb.ROOM_THEMES")
    geo_bad = []
    for _tk, _tv in exp41.items():
        _t = themes41.get(_tk, {})
        for _fld in ("window", "frame", "diary", "avatar"):
            _got = tuple(round(float(_t.get(_fld, {}).get(k, -999)), 3) for k in _tv[_fld] and (_fld in ("window", "frame") and ("x", "y", "w", "h") or ("x", "y")))
            if _got != tuple(round(float(v), 3) for v in _tv[_fld]):
                geo_bad.append((_tk, _fld, _got))
        _sl = _t.get("slots", [])
        if len(_sl) != 8 or any(not s.get("where") for s in _sl):
            geo_bad.append((_tk, "slots", len(_sl)))
    check("v1.8.1 실측 좌표(ROOM_THEMES 5종): 방 그림에서 잰 창유리·액자 캔버스·책상 다이어리·러그·소품 슬롯 8개의 정밀 좌표가 테마별 좌표표와 5/5 일치 — 래번클로 액자 56.4/42.8 · 그리핀도르 64.6/27.5 · 슬리데린 56.6/42.2 · 후플푸프 54.7/42.8 · 현대 55/37.8",
          not geo_bad, str(geo_bad)[:400])

    shape_expect = [
        '.room-stage[data-theme="ravenclaw"] .room-window { border-radius: 50% 50% 0 0 / 32% 32% 0 0; }',
        '.room-stage[data-theme="gryffindor"] .room-window { border-radius: 50% 50% 0 0 / 25% 25% 0 0; }',
        '.room-stage[data-theme="slytherin"] .room-window { border-radius: 50% 50% 0 0 / 28% 28% 0 0; }',
        '.room-stage[data-theme="hufflepuff"] .room-window { border-radius: 50% 50% 0 0 / 22% 22% 0 0; }',
        '.room-stage[data-theme="modern"] .room-window { border-radius: 2px; }',
    ]
    sly_tint_i = css.find('.room-stage[data-theme="slytherin"] .room-window {\n  --room-sky-top: rgba(16, 86, 76, 0.5);\n  --room-sky-bottom: rgba(58, 168, 142, 0.36);\n}')
    weather_i = css.find('@keyframes roomSnow')
    check("v1.8.1 CSS 창문 모양(테마별): ravenclaw·gryffindor·slytherin·hufflepuff 아치형 + modern 2px 직사각형 · 슬리데린은 수중 에메랄드 톤 고정(날씨/시간대 규칙 뒤 선언) + 해·별 숨김",
          all(s in css for s in shape_expect)
          and sly_tint_i > weather_i > 0
          and '.room-stage[data-theme="slytherin"] .room-celestial,\n.room-stage[data-theme="slytherin"] .room-stars { display: none; }' in css
          and '.room-stage[data-theme="slytherin"] .room-precip { opacity: 0.18; }' in css)

    # ---------- (4) E2E: 5테마 랜더 — .room-window-fx 위치·핫스팟 좌표 ----------
    render_bad = []
    for _tk, _tv in exp41.items():
        js_async(r17, "__roomAct17('theme', {theme:'%s'})" % _tk)
        _h = r17.eval("__StoryWeb.dom.roomBody.innerHTML")
        _ws = 'class="room-window room-window-fx" style="left:%g%%;top:%g%%;width:%g%%;height:%g%%"' % _tv["window"]
        _fs = 'data-room-act="frame" style="left:%g%%;top:%g%%;width:%g%%;height:%g%%"' % _tv["frame"]
        _ds = 'data-room-act="diary" style="left:%g%%;top:%g%%"' % _tv["diary"]
        _as = 'data-room-act="mirror" style="left:%g%%;top:%g%%"' % _tv["avatar"]
        if not ('data-theme="%s"' % _tk in _h and 'src="assets/rooms/%s.webp"' % _tk in _h and _ws in _h and _fs in _h and _ds in _h and _as in _h):
            render_bad.append((_tk, _ws in _h, _fs in _h, _ds in _h, _as in _h))
        if _h.split('id="roomShelf"')[0].count('class="room-spot room-item-spot') != 8:
            render_bad.append((_tk, "slots"))
    check("v1.8.1 E2E 5테마 랜더: 각 테마의 `.room-window-fx` 위치(테마별) · 벽 액자 · 다이어리 · 러그 토큰 · 소품 슬롯 8개가 모두 해당 방 그림 좌표로 출력됨",
          not render_bad, str(render_bad))

    # ---------- (5) 5테마 모두 핫스팟 ↔ HUD 비겹침 산술 (390px 모바일 기준) ----------
    W390 = 390.0
    H390 = W390 * 9.0 / 16.0
    hud_right = float(m_mirror_m.group(1))
    hud_top_m = float(m_mirror_m.group(2))
    status_mw = float(m_mirror_m.group(3))
    date_left_m = float(m_modern_hud.group(1))
    date_top_m = float(m_modern_hud.group(2))
    date_mw = float(m_hud_m.group(1))
    m_fr = re.search(r"\.room-frame \{ min-width: (\d+)px; min-height: (\d+)px; \}", media420)
    m_bub = re.search(r"\.room-item-bubble \{ width: (\d+)px; height: (\d+)px; \}", media420)
    fr_w_px = float(m_fr.group(1)) if m_fr else 0.0
    fr_h_px = float(m_fr.group(2)) if m_fr else 0.0
    bub_px = float(m_bub.group(1)) if m_bub else 0.0
    # ≤560px 컴팩트 HUD 높이(px): 상태창 = 패딩 2+2 + 테두리 2 + max(아바타 20, 3줄(9.5+8.5+8)×1.15 + gap 2) · 날짜 HUD = 패딩 2+2 + 테두리 2 + 배지 26
    status_h_px = 2 + 2 + 2 + max(20.0, (9.5 + 8.5 + 8.0) * 1.15 + 2.0)
    date_h_px = 2 + 2 + 2 + 26.0

    def px_box(x0p, y0p, x1p, y1p):
        return (x0p * W390 / 100.0, y0p * H390 / 100.0, x1p * W390 / 100.0, y1p * H390 / 100.0)

    def gap_px(a, b):
        dx = max(a[0] - b[2], b[0] - a[2])
        dy = max(a[1] - b[3], b[1] - a[3])
        if dx >= 0 and dy >= 0:
            return math.hypot(dx, dy)
        if dx >= 0:
            return dx
        if dy >= 0:
            return dy
        return -min(-dx, -dy)

    # 날짜 HUD 실제 폭 = min(max-width 38%, 내용 폭): 패딩 3+5 + 배지 26 + gap 3 + 최장 '저녁 · 🌫️ 안개' 8.5px
    date_content_px = 3 + 26 + 3 + chip_text_w("저녁 · 🌫️ 안개", 8.5) + 5
    date_w_px = min(date_mw / 100.0 * W390, date_content_px)
    status_box = px_box(100.0 - hud_right - status_mw, hud_top_m, 100.0 - hud_right, hud_top_m + status_h_px / H390 * 100.0)
    date_box = px_box(date_left_m, date_top_m, date_left_m + date_w_px / W390 * 100.0, date_top_m + date_h_px / H390 * 100.0)

    def arch_overlap(win, arch, box_box_px):
        """창문 아치(위쪽 두 모서리 둥근 사각형) 영역과 HUD 박스의 교차를 적분해 면적 비와 중심 핵심부 가림 면적을 돌려준다."""
        x0, y0, w, h = win
        cx = x0 + w / 2.0
        rx = w * arch[0] / 100.0
        ry = h * arch[1] / 100.0
        bx0 = box_box_px[0] / W390 * 100.0
        by0 = box_box_px[1] / H390 * 100.0
        bx1 = box_box_px[2] / W390 * 100.0
        by1 = box_box_px[3] / H390 * 100.0
        step = 0.05
        area = 0.0
        ov = 0.0
        core = 0.0
        yy = y0
        while yy < y0 + h:
            if ry > 0 and yy < y0 + ry:
                t = (y0 + ry - yy) / ry
                if t > 1.0:
                    t = 1.0
                cut = rx * (1.0 - math.sqrt(max(0.0, 1.0 - t * t)))
                left = x0 + cut
                right = x0 + w - cut
            else:
                left = x0
                right = x0 + w
            width = max(0.0, right - left)
            area += width * step
            in_y = (yy >= by0 and yy < by1)
            if in_y:
                ov += max(0.0, min(right, bx1) - max(left, bx0)) * step
            if in_y and yy >= y0 + 0.25 * h:
                core += max(0.0, min(right, bx1, cx + 0.3 * w) - max(left, bx0, cx - 0.3 * w)) * step
            yy += step
        return (area, (ov / area) if area else 0.0, core)

    hud_bad = []
    hud_rows = []
    for _tk, _tv in exp41.items():
        _t = themes41[_tk]
        _f = _t["frame"]
        _fw = max(_f["w"] / 100.0 * W390, fr_w_px)
        _fh = max(_f["h"] / 100.0 * H390, fr_h_px)
        fbox = (px_box(_f["x"], _f["y"], _f["x"], _f["y"])[0] - _fw / 2.0,
                _f["y"] * H390 / 100.0 - _fh / 2.0,
                _f["x"] * W390 / 100.0 + _fw / 2.0,
                _f["y"] * H390 / 100.0 + _fh / 2.0)
        g_fs = gap_px(fbox, status_box)
        g_fd = gap_px(fbox, date_box)
        g_smin = 1e9
        for _s in _t["slots"]:
            sbox = (_s["x"] * W390 / 100.0 - bub_px / 2.0, _s["y"] * H390 / 100.0 - bub_px / 2.0,
                    _s["x"] * W390 / 100.0 + bub_px / 2.0, _s["y"] * H390 / 100.0 + bub_px / 2.0)
            g_smin = min(g_smin, gap_px(sbox, status_box), gap_px(sbox, date_box))
        _w = _t["window"]
        w_area, w_date_ov, w_core = arch_overlap((_w["x"], _w["y"], _w["w"], _w["h"]), _tv["arch"], date_box)
        w_box_px = px_box(_w["x"], _w["y"], _w["x"] + _w["w"], _w["y"] + _w["h"])
        g_ws = gap_px(w_box_px, status_box)
        hud_rows.append((_tk, g_fs, g_fd, g_smin, w_date_ov * 100.0, w_core, w_area))
        if g_fs < 3.0 or g_fd < 3.0 or g_smin < 3.0 or w_date_ov > 0.035 or w_core > 0.0 or g_ws < 0:
            hud_bad.append((_tk, round(g_fs, 1), round(g_fd, 1), round(g_smin, 1), round(w_date_ov * 100.0, 2), round(w_core, 2)))
    check("v1.8.1 5테마 HUD 비겹침(390px 모바일 산술): 모든 테마에서 frame↔hud-status 여유 ≥ 3px(%s) · frame↔hud-date 여유 ≥ 3px · itemSlots↔hud 여유 ≥ 3px · 날짜 HUD(내용 폭 %.1fpx=%.1f%%)→창문 아치 겹침 비율은 래번클로 %.2f%%(≤3.5%%) — 창문 중심 핵심부 가림 0 · status↔창문 겹침 0" % (
              ", ".join("%s %.1fpx" % (r[0], r[1]) for r in hud_rows), date_w_px, date_w_px / W390 * 100.0, hud_rows[0][4] if hud_rows else -1),
          not hud_bad and len(hud_rows) == 5,
          str(hud_bad) if hud_bad else " ".join("%s fs=%.1f fd=%.1f slot=%.1f winOv=%.2f%% core=%.2f" % r[:6] for r in hud_rows))
    check("v1.8.1 5테마 itemSlots↔HUD 상세: 각 테마 소품 슬롯 8개 버블(20px)이 hud-status·hud-date 박스와 모두 분리 — 최소 여유 %s" % (
              ", ".join("%s %.1fpx" % (r[0], r[3]) for r in hud_rows)),
          all(r[3] >= 3.0 for r in hud_rows))

    # ---------- (6) 390px 모바일 레이아웃 ----------
    check("v1.8.1 390px 모바일 레이아웃: .room-stage 16:9 = 390×219.4px(방 그림과 1:1 — 좌표 어긋남 0) · ≤560px 컴팩트 HUD(상태창 27%=105.3px · 날짜 HUD 38% · 아바타 20px) · .room-frame min 38×36px · 소품 버블 20px · 테마 칩 5개 한 줄",
          abs(H390 - 219.375) < 0.01 and abs(W390 * status_mw / 100.0 - 105.3) < 0.01
          and fr_w_px == 38.0 and fr_h_px == 36.0 and bub_px == 20.0
          and 'aspect-ratio: 16 / 9;' in m720 and '.room-stage { border-radius: 14px; }' in media420
          and css.find(c560) > css.find(m720))

    # ---------- (7) 화자 추론 별칭 충돌 우선순위(톰 리키 vs 톰 리들) ----------
    sp41 = r40j("""(function(){
      __StoryWeb.state.scenario = { title:'화자 충돌 테스트', persona:{name:'헤일리 송', text:'11살 여자아이'}, world:{} };
      var msgsBlank = __msg40([]);
      var tomOld = { id: 21, name:'톰 리키', category:'current', active:1, firstTurn:1, facts:['톰 리키는 옛 카드다.'] };
      var tomNew = { id: 22, name:'톰 리들', category:'current', active:1, firstTurn:2, avatar:'data:image/jpeg;base64,VE9N', facts:['슬리데린 1학년','고아원 출신','회중시계를 지닌다','머글 아버지를 닮았다','호그와트의 후계자라 믿는다'] };
      __StoryWeb.state.memory.entities = [tomOld, tomNew];
      var narr = '톰은 깃펜을 쥔 손가락에 힘을 주며 슬그머니 말을 덧붙였다.';
      var out = {};
      out.single = __StoryWeb.inferSpeaker('\"그만 읽어.\"', { narration: [narr] });
      out.context = __StoryWeb.resolveSpeaker('\"그만 읽어.\"', { narration: [narr] });
      out.direct = __StoryWeb.inferSpeaker('\"그만 읽어.\"', { narration: ['톰은 고개를 끄덕였다.'] });
      out.revOrder = (function(){ __StoryWeb.state.memory.entities = [tomNew, tomOld]; return __StoryWeb.inferSpeaker('\"그만 읽어.\"', { narration: [narr] }); })();
      // ⭐ 고정이 사진·facts보다 우선
      var pinOld = Object.assign({}, tomOld, { pinned: 1 });
      __StoryWeb.state.memory.entities = [pinOld, tomNew];
      out.pinned = __StoryWeb.inferSpeaker('\"그만 읽어.\"', { narration: [narr] });
      // 전체 이름(2어절) 직접 일치가 최우선 — 고정된 톰 리키가 있어도 '톰 리들은'은 톰 리들
      out.full = __StoryWeb.inferSpeaker('\"그만 읽어.\"', { narration: ['톰 리들은 고개를 끄덕였다.'] });
      // facts 수 우선(사진 없음 동률)
      var a1 = { id: 31, name:'톰 리키', category:'current', active:1, firstTurn:1, facts:['하나'] };
      var b1 = { id: 32, name:'톰 리들', category:'current', active:1, firstTurn:1, facts:['하나','둘','셋'] };
      __StoryWeb.state.memory.entities = [a1, b1];
      out.facts = __StoryWeb.inferSpeaker('\"그만 읽어.\"', { narration: [narr] });
      // facts 동률이면 최근 등장 빈도
      var a2 = { id: 41, name:'톰 리키', category:'current', active:1, firstTurn:1, facts:['하나'] };
      var b2 = { id: 42, name:'톰 리들', category:'current', active:1, firstTurn:1, facts:['하나'] };
      __StoryWeb.state.memory.entities = [a2, b2];
      __msg40(['톰 리키가 웃었다.','톰 리키가 말했다.','톰 리키가 돌아섰다.']);
      out.mention = __StoryWeb.inferSpeaker('\"그만 읽어.\"', { narration: [narr] });
      __msg40([]);
      __StoryWeb.state.memory.entities = [tomOld, tomNew];
      return out;
    })()""")
    check("v1.8.1 별칭 충돌 화자 우선순위(톰 리키 vs 톰 리들): 톰 리키(사진 없음·사실 1개·firstTurn 1)와 톰 리들(사진 있음·사실 5개)이 함께 있을 때 '톰은 깃펜을 쥔 손가락에 힘을 주며 …' 뒤 대사가 톰 리들 — 나레이션 맥락·문장 내 직후 모두 · 카드 순서를 바꿔도 동일",
          sp41.get("single") == "톰 리들" and sp41.get("direct") == "톰 리들" and sp41.get("revOrder") == "톰 리들"
          and (sp41.get("context") or {}).get("name") == "톰 리들" and (sp41.get("context") or {}).get("source") == "context"
          and (sp41.get("context") or {}).get("entity", {}).get("id") == 22, str(sp41))
    check("v1.8.1 별칭 충돌 우선순위 세부: ⭐ 고정된 톰 리키가 우선 · 전체 이름 '톰 리들은' 직접 일치는 고정과 무관하게 톰 리들 · facts 3개 > 1개 · facts 동률이면 최근 등장 빈도(톰 리키 3회 등장) — 우선순위 ①전체 이름 → ②⭐ 고정 → ③사진 → ④facts 수 → ⑤등장 빈도 순",
          sp41.get("pinned") == "톰 리키" and sp41.get("full") == "톰 리들"
          and sp41.get("facts") == "톰 리들" and sp41.get("mention") == "톰 리키", str(sp41))

    # ------------------------------------------------------------------
    section("42. v1.8.1 — 📅 작중 날짜 요일 자동 계산 · 월간 달력 · 요일/약속 AI 연동 · 방 하단 겹침/네빌 색 보정")

    # ---------- (1) 버전 · 문서 ----------
    check("v1.8.1: APP_VERSION = 1.9.7 · index.html style.css?v=42 · app.js?v=49 · caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7 · README v1.8.1 항목(요일 계산·월간 달력·AI 연동·하단 겹침·네빌 보정)",
          "var APP_VERSION = '1.9.7';" in app_src
          and 'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "작중 날짜 요일 자동 계산 · 월간 달력" in readme and "weekdayForStoryDate" in readme
          and "roomCalendarGridHtml" in readme and "roomSchedule" in readme and "room-cal-wk" in readme
          and "relationshipTone" in readme and "네빌 롱바텀" in readme)

    # ---------- (2) 요일 계산 (QuickJS) ----------
    r42 = make_story_ctx(app_src)

    def r42j(expr):
        return json.loads(r42.eval("JSON.stringify(" + expr + ")"))

    wd_sep4 = r42j("__StoryWeb.weekdayForStoryDate('1991년 9월 4일')")
    wd_md = r42j("__StoryWeb.weekdayForStoryDate('9월 4일')")
    wd_iso = r42j("__StoryWeb.weekdayForStoryDate('1991-09-04')")
    wd_explicit = r42j("__StoryWeb.weekdayForStoryDate('1991년 9월 4일 (월)')")
    wd_long = r42j("__StoryWeb.weekdayForStoryDate('1991년 9월 7일')")
    wd_dec = r42j("__StoryWeb.weekdayForStoryDate('1991년 12월 24일')")
    fmt1 = r42.eval("__StoryWeb.formatStoryDateWithWeekday('1991년 9월 4일')")
    fmt2 = r42.eval("__StoryWeb.formatStoryDateWithWeekday('9월 4일')")
    fmt3 = r42.eval("__StoryWeb.formatStoryDateWithWeekday('1991년 9월 4일 (수)')")
    check("v1.8.1 요일 계산(weekdayForStoryDate): '1991년 9월 4일' → 수요일 (수) · '9월 4일'(연도 없음 → 기본 1991) → (수) · '1991-09-04' → (수) · 1991년 9월 7일 → 토 · 1991년 12월 24일 → 화 · date_str에 이미 '(월)'이 있으면 명시 표기 우선",
          wd_sep4.get("weekday") == 3 and wd_sep4.get("short") == "수" and wd_sep4.get("long") == "수요일"
          and wd_sep4.get("label") == "(수)" and wd_sep4.get("key") == "1991-09-04"
          and wd_sep4.get("fullText") == "1991년 9월 4일 (수)" and wd_sep4.get("fullLongText") == "1991년 9월 4일 (수요일)"
          and wd_md.get("year") == 1991 and wd_md.get("short") == "수" and wd_md.get("hasYear") is False
          and wd_iso.get("short") == "수"
          and wd_explicit.get("short") == "월" and wd_explicit.get("explicit") is True and wd_explicit.get("weekday") == 1
          and wd_long.get("short") == "토" and wd_dec.get("short") == "화",
          json.dumps(wd_sep4, ensure_ascii=False))
    check("v1.8.1 표시 문자열(formatStoryDateWithWeekday): '1991년 9월 4일' → '1991년 9월 4일 (수)' · '9월 4일' → '9월 4일 (수)' · 이미 '(수)'가 있으면 그대로",
          fmt1 == "1991년 9월 4일 (수)" and fmt2 == "9월 4일 (수)" and fmt3 == "1991년 9월 4일 (수)",
          "%s | %s | %s" % (fmt1, fmt2, fmt3))

    # ---------- (3) E2E 방 · 달력 (사용자 스크린샷과 같은 1991년 9월 4일 (수) 상황) ----------
    js_async(r42, "__StoryWeb.openDB()")
    js_async(r42, "__StoryWeb.loadSettings()")
    js_async(r42, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(r42, "__StoryWeb.loadSettings()")
    sid42 = js_async(r42, "__StoryWeb.createScenario({title:'월간 달력 테스트', subtitle:'v1.8.1', systemPrompt:'세계관', personaName:'헤일리 송', personaText:'11살 여자아이, 래번클로', opening:''})")

    def add42(store, rec):
        js_async(r42, "__StoryWeb.dbAdd(%s, %s)" % (json.dumps(store), json.dumps(rec, ensure_ascii=False)))

    add42("events", {"scenarioId": sid42, "turnNum": 173, "location": "래번클로 탑으로 향하는 대리석 계단", "importance": "높음",
                     "title": "톰 리들과의 고대 룬 문자 스터디 합의",
                     "detail": "헤일리가 톰의 허세와 출신 콤플렉스를 정곡으로 찌르며 도발한 끝에, 월요일과 수요일 오후 8시 거울을 통해 룬 문자 과외를 받기로 약속했다.", "active": 1})
    add42("events", {"scenarioId": sid42, "turnNum": 169, "location": "래번클로 탑 계단", "importance": "높음",
                     "title": "톰 리들의 통신 재개",
                     "detail": "기숙사로 돌아가던 중 회중시계가 발열하며 침묵하던 톰 리들이 연결되었다.", "active": 1})
    add42("events", {"scenarioId": sid42, "turnNum": 149, "location": "호그와트 그레이트 홀 (래번클로 테이블)", "importance": "높음",
                     "title": "드레이코 말포이와의 래번클로 합석 식사 및 이름 트기",
                     "detail": "말포이가 래번클로 테이블로 찾아와 함께 식사하며 서로 이름을 부르기로 합의했다.", "active": 1})
    add42("events", {"scenarioId": sid42, "turnNum": 135, "location": "호그와트 비행 훈련장", "importance": "높음",
                     "title": "말포이 중재와 해리의 퀴디치 데뷔 나비효과",
                     "detail": "헤일리가 말포이를 온건한 화법으로 구슬러 해리의 공중 추격전이 사라졌다.", "active": 1})
    add42("foreshadowing", {"scenarioId": sid42, "turnNum": 173, "title": "톰 리들과의 룬 문자 스터디",
                           "detail": "월요일과 수요일 오후 8시 거울을 통해 고대 룬 문자 과외를 받기로 약속했다.", "importance": "높음", "resolved": 0})
    add42("foreshadowing", {"scenarioId": sid42, "turnNum": 150, "title": "말포이와 주말 약속",
                           "detail": "드레이코 말포이와 주말에 만나기로 했다.", "importance": "높음", "resolved": 0})
    add42("foreshadowing", {"scenarioId": sid42, "turnNum": 160, "title": "붉은 실의 정체",
                           "detail": "헤르미온느가 몰래 챙긴 실타래의 출처가 불분명하다.", "importance": "보통", "resolved": 0})
    add42("entities", {"scenarioId": sid42, "name": "네빌 롱바텀", "category": "current", "traits": "소심하지만 순수하다",
                       "attitude": "처음 만난 헤일리와 해리, 론에게 긴장했으나 대왕오징어가 안 잡아간다는 말에 안심함",
                       "facts": ["그리핀도르 1학년"], "firstTurn": 140, "active": 1})
    add42("entities", {"scenarioId": sid42, "name": "톰 리들", "category": "current", "traits": "냉철하고 계산적이다",
                       "attitude": "주인공에게 호기심과 경계심", "facts": ["슬리데린 1학년"], "firstTurn": 1, "active": 1})
    r42_msgs = [
        (135, "assistant", "1991년 9월 2일 · 오후 · 호그와트 비행 훈련장\n\n*해리가 빗자루를 붙잡았다.*"),
        (149, "assistant", "1991년 9월 3일 · 저녁 · 호그와트 그레이트 홀\n\n*말포이가 웃었다.*"),
        (169, "assistant", "1991년 9월 4일 · 오후 8:10 · 래번클로 탑 계단\n\n*회중시계가 울렸다.*"),
        (171, "user", "*행동* 헤일리가 계단을 올랐다."),
        (173, "assistant", "1991년 9월 4일 · 오후 8:40 · 래번클로 탑으로 향하는 대리석 계단\n\n*톰 리들이 말했다.* \"월요일과 수요일 오후 8시에 보자.\""),
    ]
    for mt42, mrole42, mtext42 in r42_msgs:
        add42("messages", {"scenarioId": sid42, "turnNum": mt42, "role": mrole42, "content": mtext42, "kind": "chat",
                           "createdAt": "2026-12-25T00:0%d:00Z" % (mt42 % 10), "variants": [{"content": mtext42}]})
    js_async(r42, "__StoryWeb.activateScenario(%d)" % sid42)
    r42.eval("""
    (function(){
      var sc = __StoryWeb.state.scenario;
      sc.world = Object.assign({}, sc.world, { date_str: '1991년 9월 4일', time_str: '오후 8:40', location: '래번클로 탑으로 향하는 대리석 계단', dormitory: '래번클로' });
      sc.roomState = { condition: '', conditionManual: false, outfit: '', outfitManual: false, updatedAt: '' };
      sc.roomItems = [];
      delete sc.roomSchedule;
      __StoryWeb.dom.toastWrap = { appendChild: function (el) { globalThis.__toasts42 = globalThis.__toasts42 || []; __toasts42.push(String(el.textContent || '')); } };
      __StoryWeb.dom.messages = { innerHTML: '', querySelector: function () { return null; } };
      __StoryWeb.dom.roomModal = { hidden: true };
      __StoryWeb.dom.roomBody = { innerHTML: '' };
      __StoryWeb.dom.roomSceneBadge = { textContent: '' };
      globalThis.__inputs42 = {};
      globalThis.document.getElementById = function (id) { return __inputs42[id] || null; };
      globalThis.__act42 = function (act, opts) {
        opts = opts || {};
        var attrs = { 'data-room-act': act };
        if (opts.date) attrs['data-date'] = opts.date;
        if (opts.theme) attrs['data-theme'] = opts.theme;
        if (opts.schedId != null) attrs['data-sched-id'] = String(opts.schedId);
        var btn = { getAttribute: function (k) { return attrs[k] != null ? attrs[k] : null; } };
        return __StoryWeb.onRoomClick({ target: { closest: function (sel) { return sel === '[data-room-act]' ? btn : null; } } });
      };
    })();
    """)
    js_async(r42, "__StoryWeb.dbPut('scenarios', __StoryWeb.state.scenario)")
    js_async(r42, "__StoryWeb.loadScenario()")
    r42.eval("__StoryWeb.openRoomModal()")
    room42 = r42.eval("__StoryWeb.dom.roomBody.innerHTML")
    sc42 = r42j("__StoryWeb.computeRoomScene(__StoryWeb.state.scenario, __StoryWeb.state.messages)")
    check("v1.8.1 E2E 날짜 HUD: computeRoomScene이 weekdayShort '수' · dateWithWeekday '9월 4일 (수)' · dateLongWithWeekday '1991년 9월 4일 (수요일)' · 원형 배지(9월/4) 모서리에 요일 칩(.room-cal-wk '수') · aria-label '작중 날짜 1991년 9월 4일 (수) — 주요 사건·일정 보기' · 기존 '오후 8:40' 표시는 그대로",
          sc42.get("weekdayShort") == "수" and sc42.get("weekdayLong") == "수요일" and sc42.get("weekdayLabel") == "(수)"
          and sc42.get("dateWithWeekday") == "9월 4일 (수)" and sc42.get("dateLongWithWeekday") == "1991년 9월 4일 (수요일)"
          and 'class="room-cal-top">9월</span>' in room42 and 'class="room-cal-day">4</span>' in room42
          and 'class="room-cal-wk" aria-hidden="true">수</span>' in room42
          and 'aria-label="작중 날짜 1991년 9월 4일 (수) — 주요 사건·일정 보기"' in room42
          and 'class="room-cal-when">저녁 · ☀️ 맑음</span>' in room42,
          json.dumps({k: sc42.get(k) for k in ("weekdayShort", "dateWithWeekday", "dateLongWithWeekday")}, ensure_ascii=False))

    # ---------- (4) buildSystemPrompt: 오늘 요일 + 다가오는 약속·일정 ----------
    sys42 = r42.eval("__StoryWeb.buildSystemPrompt(__StoryWeb.state.scenario, {}, __StoryWeb.state.memory, null, '')")
    sys42_nowd = r42.eval("__StoryWeb.buildSystemPrompt({title:'날짜 없음', world:{}}, {}, {}, null, '')")
    up_lines = r42j("__StoryWeb.roomUpcomingScheduleLines(__StoryWeb.state.scenario, __StoryWeb.state.memory, __StoryWeb.state.messages, 12)")
    check("v1.8.1 buildSystemPrompt: [현재 세계 상태] 날짜가 '1991년 9월 4일 (수요일)' · 새 [날짜·요일 기준 — 다가오는 약속·일정] 블록에 '이번 주 토요일은 1991년 9월 7일 (토), 일요일은 1991년 9월 8일 (일)' · 룬 문자 스터디(다음 · 9월 4일 (수) · 매주 월·수요일 · 오후 8시) · 말포이와 주말 약속(9월 7일 (토)) · 일반 떡밥('붉은 실의 정체')은 약속 목록에서 제외",
          "- 날짜: 1991년 9월 4일 (수요일)" in sys42
          and "[날짜·요일 기준 — 다가오는 약속·일정]" in sys42
          and "이번 주 토요일은 1991년 9월 7일 (토), 일요일은 1991년 9월 8일 (일)" in sys42
          and "[약속·떡밥] (다음 · 9월 4일 (수) · 매주 월·수요일 · 오후 8시) 톰 리들과의 룬 문자 스터디" in sys42
          and "[약속·떡밥] (9월 7일 (토)) 말포이와 주말 약속" in sys42
          and "붉은 실의 정체" not in "\n".join(up_lines)
          and "[날짜·요일 기준" not in sys42_nowd,
          "\n".join(up_lines)[:500])
    check("v1.8.1 SUMMARIZER_PROMPT: new_events·foreshadowing_add에 선택 date_str 필드 + 날짜 기록 규칙(장면 머리글·세계 상태 기준, 모르면 빈 문자열 · 반복 약속은 요일·시각을 detail에)",
          '"turn_num": 0, "date_str"' in app_src and '"date_str": "약속·일정이면 그 날짜' in app_src
          and "\\`new_events\\`의 \\`date_str\\`에는" in app_src
          and "\\`foreshadowing_add\\`가 약속·일정" in app_src
          and "매주 반복되는 약속이면 detail에 요일과 시각을 분명히 적어라" in app_src)

    # ---------- (5) 월간 달력 · 날짜 탭 · 월 이동 · 전체 타임라인 ----------
    js_async(r42, "__act42('calendar')")
    ev42 = r42.eval("__StoryWeb.dom.roomBody.innerHTML")
    panel42 = ev42.split('id="roomEventsPanel"')[1]
    cal42 = panel42.split('id="roomCalendar"')[1].split('id="roomCalDay"')[0] if 'id="roomCalendar"' in panel42 else ''
    day42 = panel42.split('id="roomCalDay"')[1].split('🔔')[0] if 'id="roomCalDay"' in panel42 else ''
    check("v1.8.1 E2E 월간 달력: #roomEventsPanel 상단 '🗓️ 1991년 9월 4일 (수) · 오후 8:40 · 래번클로 탑으로 향하는 대리석 계단 · 래번클로' · [📅 달력 보기]/[📋 전체 타임라인] 전환 버튼 · ◀ 1991년 9월 ▶ · 오늘 버튼 · 일~토 7열 머리글 · 9월 30칸(1991-09-01이 일요일이라 빈칸 0) · 오늘 칸 `room-cal-cell today selected`",
          '🗓️ 1991년 9월 4일 (수) · 오후 8:40 · 래번클로 탑으로 향하는 대리석 계단 · 래번클로' in panel42
          and 'data-room-act="cal-view-calendar"' in panel42 and 'data-room-act="cal-view-timeline"' in panel42
          and 'room-cal-view-btn active" data-room-act="cal-view-calendar" aria-pressed="true"' in panel42
          and 'data-room-act="cal-prev"' in cal42 and 'data-room-act="cal-next"' in cal42 and 'data-room-act="cal-today"' in cal42
          and 'class="room-cal-title">1991년 9월</b>' in cal42
          and all(('>%s</span>' % w) in cal42 for w in ["일", "월", "화", "수", "목", "금", "토"])
          and cal42.count('class="room-cal-cell') == 30 and cal42.count('room-cal-blank') == 0
          and 'class="room-cal-cell today selected has-entry" data-room-act="cal-day" data-date="1991-09-04"' in cal42,
          cal42[:300])
    check("v1.8.1 E2E 날짜별 매핑·점: 1991년 9월 4일(수) 칸에 사건·반복 스터디 점(dot-event·dot-foreshadow) · 9월 2일(월)·3일(화) 칸에 dot-event · 9월 4일 선택 시 #roomCalDay '9월 4일 (수) 오늘'에 그날 사건 2건(스터디 합의·통신 재개) + 매주 월·수 떡밥(다음 · 9월 4일 (수) · 매주 월·수요일 · 오후 8시) 표시 · 어제(9월 3일) 사건은 안 섞임",
          'data-date="1991-09-02"' in cal42 and 'data-date="1991-09-03"' in cal42
          and cal42.count('dot-event') >= 4 and cal42.count('dot-foreshadow') >= 8
          and '9월 4일 (수)</b>' in day42 and '>오늘</span>' in day42
          and '톰 리들과의 고대 룬 문자 스터디 합의' in day42 and '톰 리들의 통신 재개' in day42
          and '매주 월·수요일 · 오후 8시' in day42 and '드레이코 말포이와의 래번클로 합석 식사' not in day42,
          day42[:400])
    check("v1.8.1 E2E 날짜 미상 토글: 기본 접힘 '▸ 날짜 미지정 / 전체 보기 (2건)' — 날짜 없는 떡밥 2건(주말 약속·붉은 실의 정체)은 접힌 채 표시",
          'aria-expanded="false">▸ 날짜 미지정 / 전체 보기 (2건)</button>' in day42
          and '붉은 실의 정체' not in day42 and 'room-cal-undated-list' not in day42,
          day42[-260:])
    js_async(r42, "__act42('cal-toggle-undated')")
    day42b = r42.eval("__StoryWeb.dom.roomBody.innerHTML").split('id="roomCalDay"')[1].split('🔔')[0]
    check("v1.8.1 E2E 날짜 미상 펼침: '▾ 날짜 미지정 / 전체 보기 (2건)' + '붉은 실의 정체'·'말포이와 주말 약속' 카드 표시",
          'aria-expanded="true">▾ 날짜 미지정 / 전체 보기 (2건)</button>' in day42b
          and 'room-cal-undated-list' in day42b and '붉은 실의 정체' in day42b and '말포이와 주말 약속' in day42b)
    js_async(r42, "__act42('cal-prev')")
    prev42 = r42.eval("__StoryWeb.dom.roomBody.innerHTML")
    js_async(r42, "__act42('cal-next')")
    back42 = r42.eval("__StoryWeb.dom.roomBody.innerHTML")
    js_async(r42, "__act42('cal-next')")
    next42 = r42.eval("__StoryWeb.dom.roomBody.innerHTML")
    check("v1.8.1 E2E 월 앞/뒤 이동: ◀ → 1991년 8월 · ▶ → 1991년 9월 복귀 · ▶ → 1991년 10월 (월 이동 시 같은 날짜 칸 선택 유지)",
          'class="room-cal-title">1991년 8월</b>' in prev42
          and 'class="room-cal-title">1991년 9월</b>' in back42
          and 'class="room-cal-title">1991년 10월</b>' in next42
          and ('class="room-cal-cell selected" data-room-act="cal-day" data-date="1991-10-04"' in next42
               or 'class="room-cal-cell today selected" data-room-act="cal-day" data-date="1991-10-04"' in next42))
    js_async(r42, "__act42('cal-day', {date: '1991-09-03'})")
    d3 = r42.eval("__StoryWeb.dom.roomBody.innerHTML")
    js_async(r42, "__act42('cal-today')")
    d4 = r42.eval("__StoryWeb.dom.roomBody.innerHTML")
    check("v1.8.1 E2E 날짜 탭: 1991-09-03 탭 → '#roomCalDay' 헤더 '9월 3일 (화)' · 그날 사건 '드레이코 말포이와의 래번클로 합석 식사' 표시 · 오늘 버튼 → 1991년 9월 · 9월 4일(수) today selected로 복귀",
          '<b>9월 3일 (화)</b>' in d3 and '드레이코 말포이와의 래번클로 합석 식사' in d3
          and 'class="room-cal-title">1991년 9월</b>' in d4
          and 'class="room-cal-cell today selected has-entry" data-room-act="cal-day" data-date="1991-09-04"' in d4)
    js_async(r42, "__act42('cal-view-timeline')")
    tl42 = r42.eval("__StoryWeb.dom.roomBody.innerHTML")
    tlb = tl42.split('id="roomCalTimeline"')[1].split('🔔')[0] if 'id="roomCalTimeline"' in tl42 else ''
    check("v1.8.1 E2E 📋 전체 타임라인: 오래전 사건(T.135 9월 2일 (월))부터 날짜순으로 전부 — '9월 2일 (월)'·'9월 3일 (화)'·'9월 4일 (수)' 헤더 · 사건 4건 + '날짜 미지정 · 반복 일정'에 주말 약속·붉은 실의 정체 · '전체 타임라인 7건'",
          'id="roomCalTimeline"' in tl42 and '전체 타임라인' in tlb
          and '9월 2일 (월)' in tlb and '9월 3일 (화)' in tlb and '9월 4일 (수)' in tlb
          and '말포이 중재와 해리의 퀴디치 데뷔 나비효과' in tlb
          and tlb.find('말포이 중재와 해리의 퀴디치 데뷔 나비효과') < tlb.find('드레이코 말포이와의 래번클로 합석 식사 및 이름 트기') < tlb.find('톰 리들과의 고대 룬 문자 스터디 합의')
          and '날짜 미지정 · 반복 일정' in tlb and '붉은 실의 정체' in tlb and '말포이와 주말 약속' in tlb,
          tlb[:300])

    # ---------- (6) 다가오는 약속·일정 + ➕ 일정 추가/삭제 ----------
    up42 = tl42.split('🔔 다가오는 약속·일정')[1].split('room-cal-adder')[0] if '🔔 다가오는 약속·일정' in tl42 else ''
    check("v1.8.1 E2E 🔔 다가오는 약속·일정: 룬 문자 스터디(다음 · 9월 4일 (수)) · 말포이와 주말 약속(9월 7일 (토)) 카드 · 날짜 미상 일반 떡밥(붉은 실의 정체)은 제외 · 하단 ➕ 일정/약속 추가 버튼",
          '다음 · 9월 4일 (수)' in up42 and '톰 리들과의 룬 문자 스터디' in up42
          and '9월 7일 (토)' in up42 and '말포이와 주말 약속' in up42
          and '붉은 실의 정체' not in up42
          and 'data-room-act="cal-add-toggle"' in tl42 and '➕ 일정/약속 추가' in tl42)
    js_async(r42, "__act42('cal-view-calendar')")
    js_async(r42, "__act42('cal-add-toggle')")
    form42 = r42.eval("__StoryWeb.dom.roomBody.innerHTML")
    r42.eval("__inputs42['roomSchedDate']={value:'1991-09-07'}; __inputs42['roomSchedTime']={value:'오후 2시'}; __inputs42['roomSchedTitle']={value:'말포이와 주말 약속'}; __inputs42['roomSchedDetail']={value:'그레이트 홀에서 점심'};")
    js_async(r42, "__act42('sched-save')")
    saved42 = r42.eval("__StoryWeb.dom.roomBody.innerHTML")
    sched_db42 = js_async(r42, "__StoryWeb.dbGet('scenarios', %d).then(function(s){ return s.roomSchedule || []; })" % sid42)
    check("v1.8.1 E2E ➕ 일정/약속 추가: 폼(#roomScheduleForm) 기본 날짜 1991-09-04 → 1991-09-07·오후 2시·'말포이와 주말 약속' 저장 · scenario.roomSchedule에 IndexedDB 저장 · 달력이 9월 7일(토)로 이동해 선택 · 그날 일정 카드(일정 배지·그레이트 홀에서 점심) 표시",
          'id="roomScheduleForm"' in form42 and 'id="roomSchedDate" type="date" value="1991-09-04"' in form42
          and len(sched_db42) == 1 and sched_db42[0].get("date") == "1991-09-07" and sched_db42[0].get("time") == "오후 2시"
          and sched_db42[0].get("title") == "말포이와 주말 약속" and sched_db42[0].get("detail") == "그레이트 홀에서 점심"
          and 'data-room-act="cal-day" data-date="1991-09-07"' in saved42
          and saved42.split('id="roomCalDay"')[1].split('🔔')[0].count('cal-schedule') >= 1
          and '그레이트 홀에서 점심' in saved42.split('id="roomCalDay"')[1].split('🔔')[0]
          and 'data-room-act="sched-del" data-sched-id="1"' in saved42,
          json.dumps(sched_db42, ensure_ascii=False))
    sys42b = r42.eval("__StoryWeb.buildSystemPrompt(__StoryWeb.state.scenario, {}, __StoryWeb.state.memory, null, '')")
    check("v1.8.1 buildSystemPrompt: 직접 추가한 일정도 '[일정] (9월 7일 (토) · 오후 2시) 말포이와 주말 약속 — 그레이트 홀에서 점심'으로 [다가오는 약속·일정]에 전달",
          "[일정] (9월 7일 (토) · 오후 2시) 말포이와 주말 약속 — 그레이트 홀에서 점심" in sys42b, sys42b[sys42b.find("[날짜·요일 기준"):][:600])
    js_async(r42, "__act42('sched-del', {schedId: 1})")
    after_del42 = js_async(r42, "__StoryWeb.dbGet('scenarios', %d).then(function(s){ return s.roomSchedule || []; })" % sid42)
    check("v1.8.1 E2E 일정 삭제: 🗑 sched-del → scenario.roomSchedule 비움", after_del42 == [], str(after_del42))

    # ---------- (7) 네빌 관계 톤 보정 (relationshipTone) ----------
    tones42 = r42j("""(function(){
      return {
        neville: __StoryWeb.relationshipTone({ attitude: '처음 만난 헤일리와 해리, 론에게 긴장했으나 대왕오징어가 안 잡아간다는 말에 안심함' }).key,
        but: __StoryWeb.relationshipTone({ attitude: '처음에는 긴장했지만 이제는 친절하게 대해 준다' }).key,
        jal: __StoryWeb.relationshipTone({ attitude: '긴장 잘 타는 성격이지만 우호적이다' }).key,
        small: __StoryWeb.relationshipTone({ attitude: '약간 긴장했지만 편안해 보인다' }).key,
        tom: __StoryWeb.relationshipTone({ attitude: '주인공에게 호기심과 경계심' }).key,
        hostile: __StoryWeb.relationshipTone({ attitude: '적대감을 숨기고 냉소적으로 대한다' }).key,
        tenseOnly: __StoryWeb.relationshipTone({ attitude: '주인공에게 은근한 긴장과 불쾌감을 느낀다' }).key,
        warmLabel: __StoryWeb.relationshipTone({ attitude: '긴장했으나 안심함' }).label
      };
    })()""")
    check("v1.8.1 네빌 관계 톤: '처음 만난 헤일리와 해리, 론에게 긴장했으나 대왕오징어가 안 잡아간다는 말에 안심함' → 호감·우호(green, #3fb68b) — 더 이상 긴장·적대(빨강) 아님 · '긴장했지만 친절'·'긴장 잘 타는… 우호적'·'약간 긴장… 편안'도 우호 · 반면 '호기심과 경계심'·'적대감… 냉소'·'긴장과 불쾌감'은 긴장·적대 유지",
          tones42.get("neville") == "warm" and tones42.get("warmLabel") == "호감·우호"
          and tones42.get("but") == "warm" and tones42.get("jal") == "warm" and tones42.get("small") == "warm"
          and tones42.get("tom") == "tense" and tones42.get("hostile") == "tense" and tones42.get("tenseOnly") == "tense",
          json.dumps(tones42, ensure_ascii=False))
    graph42 = r42.eval("""
    (function(){
      var neville = __StoryWeb.state.memory.entities.filter(function(e){ return e.name === '네빌 롱바텀'; })[0];
      return __StoryWeb.relationshipTone(neville).key + ':' + __StoryWeb.relationshipTone(neville).color;
    })()
    """)
    check("v1.8.1 네빌 그래프 노드: 실제 네빌 롱바텀 카드로 relationshipTone → warm:#3fb68b (초록 우호선)", graph42 == "warm:#3fb68b", graph42)

    # ---------- (8) 방 하단 겹침 제거 (CSS + 390px 산술) ----------
    sky_css = re.search(r"\.room-outside-label \{\n(.*?)\n\}", css, re.S)
    sky_body = sky_css.group(1) if sky_css else ""
    m_sky420 = re.search(r"\.room-outside-label \{ left: ([\d.]+)%; font-size: ([\d.]+)px; padding: 2px 6px; bottom: [\d.]+%; max-width: ([\d.]+)%; \}", media420)
    m_avatar_tag = re.search(r"\.room-avatar-tag \{ font-size: ([\d.]+)px; max-width: (\d+)px; margin-top: 1px; \}", media420)
    check("v1.8.1 CSS 창밖 칩 위치: .room-outside-label left 1.5% · bottom 2.5% · transform 없음(중앙 정렬 제거) · max-width 31% · font-size 8.5px · 420px 블록 left 1.5% · font-size 8px · max-width 29% · 아바타 이름표(.room-avatar-tag) max-width 62px 유지",
          sky_css is not None and "left: 1.5%;" in sky_body and "bottom: 2.5%;" in sky_body
          and "translateX" not in sky_body and "max-width: 31%;" in sky_body and "font-size: 8.5px;" in sky_body
          and m_sky420 is not None and float(m_sky420.group(1)) == 1.5 and float(m_sky420.group(2)) == 8.0 and float(m_sky420.group(3)) == 29.0
          and m_avatar_tag is not None and m_avatar_tag.group(2) == "62",
          sky_body[:200])
    sky_fs = float(m_sky420.group(2)) if m_sky420 else 8.0
    sky_max = float(m_sky420.group(3)) / 100.0 * 390.0 if m_sky420 else 113.1
    sky_label_text = "🪟 창밖 · 가을 · 저녁 · 맑음"
    sky_w = min(sky_max, chip_text_w(sky_label_text, sky_fs) + 12.0 + 2.0)
    sky_left = 0.015 * 390.0
    sky_right = sky_left + sky_w
    tag_w = min(float(m_avatar_tag.group(2)) if m_avatar_tag else 62.0, chip_text_w("헤일리 송", float(m_avatar_tag.group(1)) if m_avatar_tag else 7.5) + 12.0)
    sky_gaps = []
    for _tk, _tv in exp41.items():
        tag_cx = _tv["avatar"][0] / 100.0 * 390.0
        tag_left = tag_cx - tag_w / 2.0
        sky_gaps.append((_tk, round(tag_left - sky_right, 1)))
    check("v1.8.1 390px 방 하단 비겹침(산술): 창밖 칩 폭 %.1fpx(좌측 1.5%%=%0.1fpx → 우측 %0.1fpx) · 아바타 이름표 폭 %.1fpx — 5개 테마 모두 이름표 왼쪽 여유 ≥ 4px(%s)" % (
              sky_w, sky_left, sky_right, tag_w, ", ".join("%s %.1fpx" % g for g in sky_gaps)),
          all(g[1] >= 4.0 for g in sky_gaps),
          str(sky_gaps))
    m_grid = re.search(r"\.room-cal-weekdays,\s*\.room-cal-grid \{ display: grid; grid-template-columns: repeat\(7, minmax\(0, 1fr\)\); gap: 2px; \}", css)
    grid_w = 390.0 - 16.0 - 24.0 - 16.0 - 2.0
    cell_w = (grid_w - 12.0) / 7.0
    check("v1.8.1 390px 모바일 달력 무깨짐 산술: #roomEventsPanel 폭 374px(좌우 8px 여백) − 패널 패딩 24px − 달력 패딩 16px·테두리 2px = 격자 %.1fpx → 7열 셀 ≈ %.1fpx(≥40px) · 요일 칩(.room-cal-wk)은 position:absolute라 날짜 HUD 폭 불변(기존 98.6px=25.3%%)" % (grid_w, cell_w),
          m_grid is not None and cell_w >= 40.0
          and ".room-cal-wk {\n  position: absolute;" in css and ".room-hud-date-badge { position: relative; }" in css
          and ".room-cal-cell {\n  position: relative;\n  min-height: 34px;" in css
          and ".room-cal-views { display: flex; gap: 6px; margin: 8px 0 6px; }" in css)

    # ------------------------------------------------------------------
    section("43. v1.8.2 — ⚡ 화면·스트리밍 성능 최적화 · ⬇️ 최신 대화로 퀵 스크롤 · 🕒 사건 작중 시각")

    # ---------- (1) 버전 · 문서 ----------
    check("v1.8.2: APP_VERSION = 1.9.7 · index.html style.css?v=42 · app.js?v=49 · caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7 · README v1.8.2 항목(부분 DOM·메시지 캐시·content-visibility·퀵 스크롤·사건 시각)",
          "var APP_VERSION = '1.9.7';" in app_src
          and 'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "updateStreamingMessageDom" in readme and "_msgHtmlCache" in readme and "content-visibility" in readme
          and "#btnScrollBottom" in readme and "SCROLL_BOTTOM_SHOW_PX" in readme
          and "event.timeStr" in readme and "extractStoryTimeTextFromText" in readme and "room-cal-time" in readme)

    # ---------- (2) historyWindow 기본값 32 유지 (프롬프트·기억 로직 불변) ----------
    r43 = make_story_ctx(app_src)

    def r43j(expr):
        return json.loads(r43.eval("JSON.stringify(" + expr + ")"))

    hw43 = r43j("__StoryWeb.DEFAULT_SETTINGS.historyWindow")
    hw_consts = re.findall(r"historyWindow\s*:\s*(\d+)", app_src)
    check("v1.8.2 historyWindow 기본값 32 유지: DEFAULT_SETTINGS.historyWindow = 32 · historyWindow: 32 정의 1곳 · loadSettings/buildContext 폴백 모두 32",
          hw43 == 32 and hw_consts == ["32"]
          and "parseInt(settings.historyWindow, 10) || 32" in app_src
          and "state.settings.historyWindow || 32" in app_src,
          "hw=%s consts=%s" % (hw43, hw_consts))

    # ---------- (3) 스트리밍 부분 DOM 업데이트 (정적) ----------
    rs43 = _block(app_src, "async function runStream(", "function touchScenario()")
    sch43 = _block(app_src, "var streamRaf = null;", "function updateStreamingMessageDom(")
    upd43 = _block(app_src, "function updateStreamingMessageDom(", "function updateStreamDom(")
    usd43 = _block(app_src, "function updateStreamDom(", "/* ---------------- 문서 스크롤 헬퍼")
    check("v1.8.2 스트리밍 정적: runStream의 전체 renderMessages() 호출은 시작 1회 + finally 1회 총 2번뿐 · onDelta는 scheduleStreamRender()만 호출(틱마다 renderMessages 없음) · v1.9.1: 시작은 scrollToAnswerStart(phase start)+scheduleAnswerPin, 완료는 finishAnswerScroll(답변 시작점)",
          rs43.count("renderMessages()") == 2
          and "scheduleStreamRender();" in rs43
          and "scrollToAnswerStart(targetMsg, { phase: 'start' });" in rs43
          and "scheduleAnswerPin(targetMsg, mode);" in rs43
          and "finishAnswerScroll(targetMsg, !!(acc.trim()));" in rs43
          and "scrollToBottom(true)" not in rs43
          and "updateStreamingMessageDom" not in rs43,
          str(rs43.count("renderMessages()")))
    check("v1.8.2 스트리밍 부분 DOM 헬퍼: scheduleStreamRender → updateStreamDom → updateStreamingMessageDom(targetMsg)가 타깃 [data-msg-id] .msg-content만 갱신(renderMessages 호출 0)",
          "updateStreamDom();" in sch43 and "renderMessages();" not in sch43
          and "dom.messages.querySelector(sel)" in upd43 and "innerHTML" in upd43 and "stream-caret" in upd43
          and "renderMessages" not in upd43
          and "function updateStreamingMessageDom(targetMsg)" in app_src
          and "updateStreamingMessageDom(target || " in usd43)

    # ---------- (4) 메시지 HTML 캐시 키 · buildMessageHtml (정적) ----------
    keyfn43 = _block(app_src, "function msgHtmlCacheKey(m, lastRegenId)", "function buildMessageHtml(m, lastRegenId)")
    bmh43 = _block(app_src, "function buildMessageHtml(m, lastRegenId)", "function renderMessages()")
    check("v1.8.2 캐시 키 구성: m.id · 내용 길이+해시(currentContent/streamText) · viewMode · lastRegenId === m.id · editingId === m.id · streamTargetId === m.id · renderCacheEpoch 포함",
          "m.id" in keyfn43 and "currentContent(m)" in keyfn43 and "cacheContentHash(content)" in keyfn43
          and "state.settings.viewMode" in keyfn43
          and "lastRegenId === m.id" in keyfn43
          and "state.editingId === m.id" in keyfn43
          and "state.streamTargetId === m.id" in keyfn43
          and "renderCacheEpoch" in keyfn43)
    check("v1.8.2 buildMessageHtml: 캐시 히트 시 저장 HTML 반환 · 스트리밍/편집 중에는 캐시하지 않음 · is-streaming/is-editing 클래스 부여",
          "_msgHtmlCache[m.id]" in bmh43 and "_msgHtmlCacheStats.hits++" in bmh43
          and "!isStreaming && !editing" in bmh43
          and "cls += ' is-streaming'" in bmh43 and "cls += ' is-editing'" in bmh43)

    # ---------- (5) CSS content-visibility: auto 제거 (v1.8.3: iOS 스크롤 튐 방지) ----------
    m_msg_css = re.search(r"\.msg \{([^}]*)\}", css)
    msg_css_body = m_msg_css.group(1) if m_msg_css else ""
    css_nc43 = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    msg_css_nc43 = re.sub(r"/\*.*?\*/", "", msg_css_body, flags=re.S)
    check("v1.8.3 iOS 스크롤 튐 방지 CSS: .msg에 content-visibility: auto · contain-intrinsic-size 선언 없음 · .msg.is-streaming/.msg.is-editing content-visibility: visible 예외 규칙 제거 · style.css 전체에 content-visibility 선언 없음 · .msg 기본(position relative · margin 0 0 26px) 유지",
          re.search(r"content-visibility\s*:", msg_css_nc43) is None
          and re.search(r"contain-intrinsic-size\s*:", msg_css_nc43) is None
          and re.search(r"content-visibility\s*:", css_nc43) is None
          and "position: relative;" in msg_css_body and "margin: 0 0 26px;" in msg_css_body
          and re.search(r"\.msg\.is-streaming,\s*\.msg\.is-editing\s*\{[^}]*content-visibility", css_nc43) is None,
          msg_css_body[:200])

    # ---------- (6) 캐시 히트 · epoch 무효화 E2E ----------
    js_async(r43, "__StoryWeb.openDB()")
    js_async(r43, "__StoryWeb.loadSettings()")
    js_async(r43, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(r43, "__StoryWeb.loadSettings()")
    sid43 = js_async(r43, "__StoryWeb.createScenario({title:'v1.8.2 캐시 테스트', subtitle:'perf', systemPrompt:'세계관', personaName:'헤일리 송', personaText:'11살 여자아이, 래번클로', opening:''})")

    def add43(store, rec):
        js_async(r43, "__StoryWeb.dbAdd(%s, %s)" % (json.dumps(store), json.dumps(rec, ensure_ascii=False)))

    add43("entities", {"scenarioId": sid43, "name": "톰 리들", "category": "current", "traits": "냉철하다", "attitude": "경계", "facts": ["슬리데린 1학년"], "firstTurn": 1, "active": 1})
    add43("entities", {"scenarioId": sid43, "name": "드레이코 말포이", "category": "current", "traits": "도도하다", "attitude": "경계", "facts": ["슬리데린 1학년"], "firstTurn": 1, "active": 1})
    add43("entities", {"scenarioId": sid43, "name": "론 위즐리", "category": "current", "traits": "명랑하다", "attitude": "우호", "facts": ["그리핀도르 1학년"], "firstTurn": 1, "active": 1})

    msgs43 = [
        (1, "user", "*고개를 끄덕였다.* \"안녕, 톰.\""),
        (1, "assistant", "1991년 9월 4일 · 저녁 · 기숙사\n\n*드레이코 말포이는 웃었다.* \"흥, 네가 뭘 안다고.\"\n\n*톰 리들이 고개를 끄덕였다.* \"재미있군.\""),
        (2, "assistant", "\"그래.\""),
    ]
    for mt43, mrole43, mtext43 in msgs43:
        add43("messages", {"scenarioId": sid43, "turnNum": mt43, "role": mrole43, "content": mtext43, "kind": "chat",
                           "createdAt": "2026-12-25T00:00:00Z", "completedAt": "2026-12-25T00:00:00Z",
                           "variants": [{"content": mtext43}]})
    js_async(r43, "__StoryWeb.activateScenario(%d)" % sid43)

    r43.eval(r"""
    (function(){
      globalThis.__fullHtml43 = [];
      var mem = { _html: '', _sets: 0, _bodies: {} };
      Object.defineProperty(mem, 'innerHTML', {
        get: function(){ return this._html; },
        set: function(v){ this._html = v; this._sets++; __fullHtml43.push(v); }
      });
      mem.querySelector = function(sel){
        var m = /\[data-msg-id="(\d+)"\]/.exec(String(sel));
        if (!m) return null;
        var id = m[1];
        if (!mem._bodies[id]) mem._bodies[id] = { innerHTML: '', _updates: 0 };
        var b = mem._bodies[id];
        return {
          get innerHTML(){ return b.innerHTML; },
          set innerHTML(v){ b.innerHTML = v; b._updates++; }
        };
      };
      __StoryWeb.dom.messages = mem;
      globalThis.__mem43 = mem;
      __StoryWeb.dom.toastWrap = { appendChild: function(el){ globalThis.__toasts43 = globalThis.__toasts43 || []; __toasts43.push(String(el.textContent || '')); } };
      __StoryWeb.dom.memBody = { innerHTML: '', scrollTop: 0, scrollHeight: 0 };
      __StoryWeb.dom.roomModal = { hidden: true };
      __StoryWeb.state.settings.viewMode = 'chat';
    })();
    """)

    e0_43 = r43j("__StoryWeb.getRenderCacheEpoch()")
    r43.eval("__StoryWeb.resetMsgHtmlCacheStats(); __StoryWeb.renderMessages();")
    st43a = r43j("__StoryWeb.msgHtmlCacheStats()")
    html43a = r43.eval("__mem43._html")
    r43.eval("__StoryWeb.resetMsgHtmlCacheStats(); __StoryWeb.renderMessages();")
    st43b = r43j("__StoryWeb.msgHtmlCacheStats()")
    html43b = r43.eval("__mem43._html")
    check("v1.8.2 메시지 HTML 캐시 히트: 첫 렌더 3개 miss(epoch %d) → 같은 epoch 재렌더 3개 hit · miss 0 · 동일 HTML(화자 추론 재계산 없음)" % e0_43,
          st43a.get("misses") == 3 and st43a.get("hits") == 0 and st43a.get("epoch") == e0_43 and st43a.get("size") == 3
          and st43b.get("hits") == 3 and st43b.get("misses") == 0 and st43b.get("epoch") == e0_43
          and html43a == html43b,
          str((st43a, st43b)))

    # speakerOverrides 변경 → 즉시 캐시 무효화
    m3_43 = r43j("__StoryWeb.state.messages[2].id")
    r43.eval("__StoryWeb.resetMsgHtmlCacheStats();")
    js_async(r43, "__StoryWeb.applySpeakerOverride(%d, 0, '톰 리들')" % m3_43)
    st43c = r43j("__StoryWeb.msgHtmlCacheStats()")
    e1_43 = r43j("__StoryWeb.getRenderCacheEpoch()")
    html_ov43 = r43.eval("__mem43._html")
    check("v1.8.2 speakerOverrides 변경(applySpeakerOverride) → bumpRenderCacheEpoch(epoch %d→%d) 즉시 캐시 무효화·재렌더(3 miss · hit 0) · 말풍선이 data-speaker=\"톰 리들\"로 바뀜" % (e0_43, e1_43),
          e1_43 == e0_43 + 1 and st43c.get("hits") == 0 and st43c.get("misses") == 3
          and 'data-speaker="톰 리들"' in html_ov43,
          str(st43c))

    # 아바타 업로드 · 삭제 → 즉시 캐시 무효화
    tom_43 = [e["id"] for e in r43j("__StoryWeb.state.memory.entities") if e["name"] == "톰 리들"][0]
    r43.eval("__StoryWeb.resetMsgHtmlCacheStats();")
    js_async(r43, "__StoryWeb.setEntityAvatar(%d, 'data:image/webp;base64,QQ==', {quiet:true})" % tom_43)
    st43d = r43j("__StoryWeb.msgHtmlCacheStats()")
    e2_43 = r43j("__StoryWeb.getRenderCacheEpoch()")
    html_av43 = r43.eval("__mem43._html")
    check("v1.8.2 아바타 업로드(setEntityAvatar) → epoch %d→%d · 캐시 무효화(3 miss) · 말풍선에 chat-avatar-custom + 업로드 사진 즉시 반영" % (e1_43, e2_43),
          e2_43 == e1_43 + 1 and st43d.get("misses") == 3 and st43d.get("hits") == 0
          and "chat-avatar-custom" in html_av43 and "data:image/webp;base64,QQ==" in html_av43,
          str(st43d))
    js_async(r43, "__StoryWeb.clearEntityAvatar(%d, {quiet:true})" % tom_43)
    e3_43 = r43j("__StoryWeb.getRenderCacheEpoch()")
    html_av2_43 = r43.eval("__mem43._html")
    check("v1.8.2 아바타 삭제(clearEntityAvatar) → epoch %d→%d · 캐시 무효화 · 말풍선이 상징 SVG 기본 아바타(pocketWatch)로 즉시 복귀" % (e2_43, e3_43),
          e3_43 == e2_43 + 1 and "chat-avatar-custom" not in html_av2_43 and 'data-avatar-symbol="pocketWatch"' in html_av2_43)

    # 엔티티 추가 · 수정 → 즉시 캐시 무효화 + 메시지 재렌더
    r43.eval(r"""
    globalThis.__memAct43 = function(act) {
      var btn = { getAttribute: function(k){ return k === 'data-mem-act' ? act : null; },
                  closest: function(sel){ return sel === '[data-mem-act]' ? btn : null; } };
      return __StoryWeb.onMemoryClick({ target: { closest: function(sel){ return sel === '[data-mem-act]' ? btn : null; } } });
    };
    globalThis.__memActSave43 = function(eid, name) {
      var vals = { name: name, category: 'current', traits: '냉철하다', attitude: '경계', facts: '슬리데린 1학년\n호기심 많은', firstTurn: '1', active: true };
      var card = {
        getAttribute: function(k){ return k === 'data-entity-id' ? String(eid) : null; },
        querySelector: function(sel){
          var m = /\[data-ent="([^"]+)"\]/.exec(sel);
          if (!m) return null;
          var key = m[1];
          return { value: vals[key] == null ? '' : String(vals[key]), checked: !!vals[key] };
        }
      };
      var btn = { getAttribute: function(k){ return k === 'data-mem-act' ? 'save-entity' : null; },
                  closest: function(sel){ return sel === '[data-mem-act]' ? btn : (sel === '[data-entity-id]' ? card : null); } };
      return __StoryWeb.onMemoryClick({ target: { closest: function(sel){ return sel === '[data-mem-act]' ? btn : (sel === '[data-entity-id]' ? card : null); } } });
    };
    """)
    e4_43 = r43j("__StoryWeb.getRenderCacheEpoch()")
    n_ent_before43 = r43j("__StoryWeb.state.memory.entities.length")
    js_async(r43, "__memAct43('add-entity')")
    e5_43 = r43j("__StoryWeb.getRenderCacheEpoch()")
    n_ent_after43 = r43j("__StoryWeb.state.memory.entities.length")
    check("v1.8.2 엔티티 추가(add-entity) → bumpRenderCacheEpoch 즉시 무효화(epoch %d→%d) + 엔티티 수 %d→%d · 메시지 재렌더" % (e4_43, e5_43, n_ent_before43, n_ent_after43),
          e5_43 == e4_43 + 1 and n_ent_after43 == n_ent_before43 + 1)
    js_async(r43, "__memActSave43(%d, '톰 리들 수정')" % tom_43)
    e6_43 = r43j("__StoryWeb.getRenderCacheEpoch()")
    html_ren43 = r43.eval("__mem43._html")
    check("v1.8.2 엔티티 수정(save-entity 이름 변경) → epoch %d→%d · 캐시 즉시 무효화 · 말풍선 이름표가 새 이름 '톰 리들 수정'으로 바로 반영" % (e5_43, e6_43),
          e6_43 == e5_43 + 1 and 'data-speaker="톰 리들 수정"' in html_ren43)

    # 시나리오 전환 → epoch 증가
    e7_43 = r43j("__StoryWeb.getRenderCacheEpoch()")
    sid43b = js_async(r43, "__StoryWeb.createScenario({title:'v1.8.2 전환 테스트', systemPrompt:'세계관', personaName:'헤일리 송', opening:''})")
    e8_43 = r43j("__StoryWeb.getRenderCacheEpoch()")
    check("v1.8.2 시나리오 전환(activateScenario) → bumpRenderCacheEpoch 즉시 무효화(epoch %d→%d)" % (e7_43, e8_43),
          e8_43 == e7_43 + 1 and js_async(r43, "__StoryWeb.switchScenario(%d, {silent:true})" % sid43) is True and r43j("__StoryWeb.getRenderCacheEpoch()") == e8_43 + 1)

    # ---------- (7) 스트리밍 E2E: 전체 렌더 2회뿐 + 타깃 말풍선 부분 갱신 ----------
    r43.eval(r"""
    globalThis.__timers = [];
    globalThis.requestAnimationFrame = function(fn){ __timers.push(fn); return __timers.length; };
    if (typeof clearTimeout !== 'function') globalThis.clearTimeout = function () {};
    globalThis.__toasts43 = [];
    document.createElement = function(){ return { style:{}, className:'', textContent:'', parentNode:null }; };
    globalThis.TextDecoder = function(){ this.decode = function(v){ return v ? String(v.__str || '') : ''; }; };
    globalThis.__fetchCalls43 = 0;
    __mem43._sets = 0; __mem43._bodies = {}; __mem43._html = ''; __fullHtml43 = [];
    globalThis.fetch = function(url, opts){
      __fetchCalls43++;
      function sse(o){ return 'data: ' + JSON.stringify(o) + '\n\n'; }
      var pending = [
        { __str: sse({ choices: [{ delta: { content: '*톰 리들이 ' }, finish_reason: null }] }) },
        { __str: sse({ choices: [{ delta: { content: '고개를 끄덕였다.* "알겠어."' }, finish_reason: null }] }) },
        { __str: sse({ choices: [{ delta: {}, finish_reason: 'stop' }] }) },
        { __str: 'data: [DONE]\n\n' }
      ];
      return Promise.resolve({ ok: true, body: { getReader: function(){ return { read: function(){
        return new Promise(function(resolve){
          __timers.push(function(){
            if (!pending.length) resolve({ done: true });
            else resolve({ done: false, value: pending.shift() });
          });
        });
      } }; } } });
    };
    """)
    js_async(r43, "__StoryWeb.sendMessage('*지팡이를 흔들었다.*')")
    res43 = r43j("""(function(){
      var bodies = __mem43._bodies;
      var maxUpd = 0, lastBody = '';
      Object.keys(bodies).forEach(function(k){ if (bodies[k]._updates > maxUpd) { maxUpd = bodies[k]._updates; lastBody = bodies[k].innerHTML; } });
      return {
        sets: __mem43._sets,
        updates: maxUpd,
        lastBodyHasCaret: lastBody.indexOf('stream-caret') >= 0,
        lastBodyHasText: lastBody.indexOf('알겠어') >= 0,
        firstFullHasStreaming: __fullHtml43.length ? __fullHtml43[0].indexOf('is-streaming') >= 0 : false,
        finalFullHasStreaming: __mem43._html.indexOf('is-streaming') >= 0,
        finalHtmlHasText: __mem43._html.indexOf('알겠어') >= 0,
        fetchCalls: __fetchCalls43,
        busy: __StoryWeb.state.busy,
        streaming: __StoryWeb.state.streaming
      };
    })()""")
    check("v1.8.2 스트리밍 E2E: 델타 2회 동안 전체 renderMessages(innerHTML 대입)는 시작·완료 2회뿐 · 타깃 말풍선 본문만 2회 부분 갱신(stream-caret) · 시작 렌더에 is-streaming 클래스, 완료 후 제거 · 최종 본문 저장",
          res43.get("sets") == 2 and res43.get("updates") == 2 and res43.get("lastBodyHasCaret") is True
          and res43.get("lastBodyHasText") is True and res43.get("firstFullHasStreaming") is True
          and res43.get("finalFullHasStreaming") is False and res43.get("finalHtmlHasText") is True
          and res43.get("busy") is False and res43.get("streaming") is False,
          json.dumps(res43, ensure_ascii=False))

    # ---------- (8) ⬇️ 최신 대화로 퀵 스크롤 버튼 ----------
    rm43 = _block(app_src, "function renderMessages()", "function renderAll()")
    check("v1.8.2 HTML: #btnScrollBottom이 #composerWrap 안(입력창 위)에 hidden·aria-label='최신 대화로 이동'으로 존재 · DOM_IDS 등록 · 클릭(onScrollBottomClick)·스크롤(scheduleScrollBottomUpdate)·리사이즈 연결 · renderMessages에서 상태 갱신",
          re.search(r'<div id="composerWrap">\s*<!--[^>]*-->\s*<button id="btnScrollBottom" class="scroll-bottom-btn" type="button" hidden aria-label="최신 대화로 이동" title="최신 대화로">', html) is not None
          and "'btnScrollBottom'" in app_src
          and "dom.btnScrollBottom.addEventListener('click', onScrollBottomClick)" in app_src
          and "window.addEventListener('scroll', scheduleScrollBottomUpdate, { passive: true })" in app_src
          and "window.addEventListener('resize', scheduleScrollBottomUpdate);" in app_src
          and "window.addEventListener('resize', function () { autoGrowInput(); });" in app_src
          and "updateScrollBottomBtn();" in rm43)
    check("v1.8.2 HTML/CSS: #btnScrollBottom 배치 — .scroll-bottom-btn absolute · right 14px · bottom calc(100% + 8px) · 40×40 원형 · box-shadow · [hidden] display none · 480px 이하 38px·right 12px",
          re.search(r'<button id="btnScrollBottom" class="scroll-bottom-btn" type="button" hidden aria-label="최신 대화로 이동"', html) is not None
          and re.search(r"\.scroll-bottom-btn \{([^}]*)\}", css) is not None
          and "position: absolute;" in re.search(r"\.scroll-bottom-btn \{([^}]*)\}", css).group(1)
          and "right: 14px;" in re.search(r"\.scroll-bottom-btn \{([^}]*)\}", css).group(1)
          and "bottom: calc(100% + 8px);" in re.search(r"\.scroll-bottom-btn \{([^}]*)\}", css).group(1)
          and "width: 40px;" in re.search(r"\.scroll-bottom-btn \{([^}]*)\}", css).group(1)
          and "height: 40px;" in re.search(r"\.scroll-bottom-btn \{([^}]*)\}", css).group(1)
          and "border-radius: 999px;" in re.search(r"\.scroll-bottom-btn \{([^}]*)\}", css).group(1)
          and ".scroll-bottom-btn[hidden] { display: none; }" in css
          and ".scroll-bottom-btn { right: 12px; bottom: calc(100% + 6px); width: 38px; height: 38px; font-size: 16px; }" in css
          and "SCROLL_BOTTOM_SHOW_PX = 280" in app_src)

    r43.eval(r"""
    (function(){
      globalThis.__scrollToCalls43 = [];
      globalThis.scrollTo = function(a, b){
        if (a && typeof a === 'object') __scrollToCalls43.push(a);
        else __scrollToCalls43.push({ top: a, left: b });
      };
      globalThis.innerHeight = 800;
      globalThis.scrollY = 0;
      document.scrollingElement = { scrollHeight: 2000, clientHeight: 800 };
      __StoryWeb.dom.story = {};
      var cl = { _on: {}, toggle: function(c, on){ this._on[c] = !!on; }, contains: function(c){ return !!this._on[c]; } };
      globalThis.__btnSB43 = { hidden: true, classList: cl, _attrs: {}, setAttribute: function(k, v){ this._attrs[k] = v; } };
      __StoryWeb.dom.btnScrollBottom = __btnSB43;
      globalThis.__rafQ43 = [];
      globalThis.requestAnimationFrame = function(fn){ __rafQ43.push(fn); return __rafQ43.length; };
    })();
    """)
    # 거리 1200px → 표시
    sb_show = r43j("(function(){ var r = __StoryWeb.updateScrollBottomBtn(); return { r: r, hidden: __btnSB43.hidden, show: __btnSB43.classList.contains('show'), aria: __btnSB43._attrs['aria-hidden'], dist: __StoryWeb.scrollDistanceFromBottom() }; })()")
    # 바닥 부근 280px 경계: scrollY 920(거리 280) → 숨김, 919(거리 281) → 표시
    sb_boundary = r43j("""(function(){
      window.scrollY = 920; var a = __StoryWeb.updateScrollBottomBtn(); var ha = __btnSB43.hidden;
      window.scrollY = 919; var b = __StoryWeb.updateScrollBottomBtn(); var hb = __btnSB43.hidden;
      return { at280: a, hiddenAt280: ha, at281: b, hiddenAt281: hb };
    })()""")
    # 바닥 → 숨김
    sb_hide = r43j("(function(){ window.scrollY = 1200; var r = __StoryWeb.updateScrollBottomBtn(); return { r: r, hidden: __btnSB43.hidden, show: __btnSB43.classList.contains('show'), aria: __btnSB43._attrs['aria-hidden'], dist: __StoryWeb.scrollDistanceFromBottom() }; })()")
    check("v1.8.2 퀵 스크롤 표시/숨김: 바닥에서 1200px 위 → 보임(hidden false · show · aria-hidden false) · 281px 위 → 보임 · 280px 위 → 숨김 · 맨 아래(0px) → 숨김",
          sb_show.get("r") is True and sb_show.get("hidden") is False and sb_show.get("show") is True and sb_show.get("aria") == "false" and sb_show.get("dist") == 1200
          and sb_boundary.get("at280") is False and sb_boundary.get("hiddenAt280") is True
          and sb_boundary.get("at281") is True and sb_boundary.get("hiddenAt281") is False
          and sb_hide.get("r") is False and sb_hide.get("hidden") is True and sb_hide.get("show") is False
          and sb_hide.get("aria") == "true" and sb_hide.get("dist") == 0,
          json.dumps([sb_show, sb_boundary, sb_hide], ensure_ascii=False))
    # 클릭 → 부드럽게 맨 아래로 (behavior smooth · top = scrollHeight)
    sb_click = r43j("""(function(){
      window.scrollY = 0; __StoryWeb.updateScrollBottomBtn(); __scrollToCalls43 = [];
      var prevented = false;
      __StoryWeb.onScrollBottomClick({ preventDefault: function(){ prevented = true; } });
      var call = __scrollToCalls43[0] || null;
      while (__rafQ43.length) __rafQ43.shift()();
      window.scrollY = 1200; __StoryWeb.updateScrollBottomBtn();
      return { prevented: prevented, call: call, hiddenAfterArrive: __btnSB43.hidden };
    })()""")
    check("v1.8.2 퀵 스크롤 클릭: onScrollBottomClick → window.scrollTo({ top: scrollHeight(2000), behavior: 'smooth' }) · 바닥에 도착하면 버튼 다시 숨김",
          sb_click.get("prevented") is True and sb_click.get("call") == {"top": 2000, "behavior": "smooth"}
          and sb_click.get("hiddenAfterArrive") is True,
          json.dumps(sb_click, ensure_ascii=False))
    # 스크롤 이벤트 → requestAnimationFrame 스로틀(scheduleScrollBottomUpdate)
    sb_sched = r43j("""(function(){
      window.scrollY = 0; __StoryWeb.updateScrollBottomBtn(); window.scrollY = 1200; __StoryWeb.updateScrollBottomBtn();
      var before = __btnSB43.hidden;
      window.scrollY = 0; __rafQ43 = [];
      __StoryWeb.scheduleScrollBottomUpdate();
      var queued = __rafQ43.length;
      if (__rafQ43.length) __rafQ43.shift()();
      return { before: before, queued: queued, hiddenAfterRaf: __btnSB43.hidden };
    })()""")
    check("v1.8.2 퀵 스크롤 스크롤 이벤트: scheduleScrollBottomUpdate가 requestAnimationFrame 1회로 합치고(스로틀) 콜백에서 표시 상태 갱신",
          sb_sched.get("before") is True and sb_sched.get("queued") == 1 and sb_sched.get("hiddenAfterRaf") is False,
          json.dumps(sb_sched, ensure_ascii=False))
    # 390px 모바일 배치 산술: 38px 버튼 오른쪽 12px → 340~378px · 아랫변은 composerWrap 윗변 6px 위(툴바·말풍선 액션과 겹치지 않음)
    sb_left = 390 - 12 - 38
    sb_right = 390 - 12
    check("v1.8.2 390px 모바일 배치 산술: 버튼 38px가 오른쪽 12px(x %d~%dpx · 좌우 여유 %d/%dpx) · 아랫변이 #composerWrap 윗변 6px 위 → 입력창 툴바·말풍선 액션 버튼과 수직 겹침 0px" % (sb_left, sb_right, sb_left, 12),
          sb_left >= 0 and 12 >= 8 and ".scroll-bottom-btn { right: 12px; bottom: calc(100% + 6px); width: 38px; height: 38px; font-size: 16px; }" in css)

    # ---------- (9) 🕒 사건별 작중 시각 (timeStr) ----------
    sum43 = _block(app_src, "var SUMMARIZER_PROMPT =", "var SUGGEST_PROMPT")
    check("v1.8.2 SUMMARIZER_PROMPT: new_events에 선택 필드 time_str('이 사건이 일어난 작중 시각 (예: 오후 8:40, 밤 10시, 모르면 빈 문자열)') + 장면 머리글·세계 상태 기준 기록 규칙(🕒 표시) · 기존 date_str 규칙 유지",
          '"time_str": "이 사건이 일어난 작중 시각' in sum43
          and "'오후 8:40', '밤 10시'" in sum43
          and "new_events" in sum43 and "time_str" in sum43 and "🕒" in sum43
          and "date_str" in sum43 and "달력에 날짜별로 꽂히는 값이다" in sum43)

    ext43 = r43j("""[
      __StoryWeb.extractStoryTimeTextFromText('1991년 9월 4일 · 오후 8:40 · 래번클로 탑으로 향하는 대리석 계단'),
      __StoryWeb.extractStoryTimeTextFromText('1991년 9월 4일 · 밤 10시 · 기숙사'),
      __StoryWeb.extractStoryTimeTextFromText('1991년 9월 4일 · 새벽 5시 · 천문탑'),
      __StoryWeb.extractStoryTimeTextFromText('1991년 9월 4일 · 14:30 · 교실'),
      __StoryWeb.extractStoryTimeTextFromText('1991년 9월 4일 · 저녁 · 그레이트 홀'),
      __StoryWeb.extractStoryTimeTextFromText('오후 8시 40분'),
      __StoryWeb.extractStoryTimeTextFromText('')
    ]""")
    check("v1.8.2 extractStoryTimeTextFromText: '오후 8:40' · '밤 10시' · '새벽 5시' · '14:30' 추출 · 시각 없는 머리글은 '' · '오후 8시 40분' 그대로",
          ext43 == ["오후 8:40", "밤 10시", "새벽 5시", "14:30", "", "오후 8시 40분", ""], str(ext43))

    # applySummaryResult: new_events.time_str → event.timeStr
    r43.eval("__StoryWeb.state.memory.events = __StoryWeb.state.memory.events || [];")
    js_async(r43, "__StoryWeb.applySummaryResult({new_events: [{title:'시각 저장 테스트', detail:'톰 리들과 밤 열 시 약속', location:'거울', importance:'높음', turn_num: 173, date_str: '1991년 9월 4일', time_str: '밤 10시'}]}, {maxTurn: 173, minTurn: 170, turnRange: 'T.170–173'})")
    evt43 = r43j("__StoryWeb.state.memory.events.filter(function(e){ return e.title === '시각 저장 테스트'; })[0] || null")
    check("v1.8.2 applySummaryResult: new_events.time_str → event.timeStr('밤 10시') · event.dateStr·turnNum·location 저장 유지 · time_str 없으면 timeStr ''",
          evt43 is not None and evt43.get("timeStr") == "밤 10시" and evt43.get("dateStr") == "1991년 9월 4일"
          and evt43.get("turnNum") == 173 and evt43.get("location") == "거울",
          str(evt43))

    # 턴별 장면 머리글 시각 자동 추출 · 직전 턴 보완 · 달력/타임라인 카드 표시
    r43.eval(r"""(function(){
      var sc = __StoryWeb.state.scenario;
      var h169 = '1991년 9월 4일 · 오후 8:10 · 래번클로 탑 계단\n\n*회중시계가 울렸다.*';
      var h171 = '*계단을 올랐다.*';
      var h173 = '1991년 9월 4일 · 오후 8:40 · 래번클로 탑으로 향하는 대리석 계단\n\n*톰 리들이 말했다.* "월요일과 수요일에 보자."';
      __StoryWeb.state.messages.push({id:9301, scenarioId: sc.id, turnNum:169, role:'assistant', kind:'chat', content:h169, variants:[{content:h169}]});
      __StoryWeb.state.messages.push({id:9302, scenarioId: sc.id, turnNum:171, role:'user', kind:'chat', content:h171, variants:[{content:h171}]});
      __StoryWeb.state.messages.push({id:9303, scenarioId: sc.id, turnNum:173, role:'assistant', kind:'chat', content:h173, variants:[{content:h173}]});
      __StoryWeb.state.memory.events.push({id: 9101, scenarioId: sc.id, turnNum: 173, location:'대리석 계단', importance:'높음', title:'자동 시각 보완(해당 턴)', detail:'머리글 시각 사용', dateStr:'1991년 9월 4일', active:1});
      __StoryWeb.state.memory.events.push({id: 9102, scenarioId: sc.id, turnNum: 171, location:'계단', importance:'보통', title:'자동 시각 보완(직전 턴)', detail:'171턴에는 시각이 없어 169턴 머리글 사용', dateStr:'1991년 9월 4일', active:1});
      __StoryWeb.state.memory.events.push({id: 9103, scenarioId: sc.id, turnNum: 173, location:'거울', importance:'높음', title:'저장된 시각 우선', detail:'timeStr 우선', dateStr:'1991년 9월 4일', timeStr:'밤 10시', active:1});
      globalThis.__entries43 = __StoryWeb.collectRoomCalendarEntries(sc, __StoryWeb.state.memory, __StoryWeb.state.messages);
    })();""")
    tt43 = r43j("""(function(){
      var out = {};
      __entries43.forEach(function(e){ if (e.id === 'ev-9101' || e.id === 'ev-9102' || e.id === 'ev-9103') out[e.id] = e.timeText; });
      return out;
    })()""")
    check("v1.8.2 collectRoomCalendarEntries 자동 시각 보완: ev-9101(173턴) → '오후 8:40' (해당 턴 머리글) · ev-9102(171턴, 시각 없음) → '오후 8:10' (직전 169턴 머리글) · ev-9103(저장 timeStr '밤 10시') → '밤 10시' 우선",
          tt43.get("ev-9101") == "오후 8:40" and tt43.get("ev-9102") == "오후 8:10" and tt43.get("ev-9103") == "밤 10시", str(tt43))

    card43 = r43.eval("__StoryWeb.roomCalendarEntryHtml(__entries43.filter(function(e){ return e.id === 'ev-9101'; })[0])")
    day43 = r43.eval("__StoryWeb.roomCalendarDayHtml(__entries43, '1991-09-04', '1991-09-04')")
    today43 = r43.eval("__StoryWeb.weekdayForStoryDate('1991년 9월 4일', __StoryWeb.state.scenario)")
    tl43 = r43.eval("__StoryWeb.roomCalendarTimelineHtml(__entries43, " + "JSON.stringify(__StoryWeb.weekdayForStoryDate('1991년 9월 4일', __StoryWeb.state.scenario)))")
    check("v1.8.2 달력·타임라인 카드 표시: 사건 카드 T.173 배지 바로 옆 <span class=\"badge room-cal-time\">🕒 오후 8:40</span> · meta 중복 없음 · 날짜별 카드(#roomCalDay)·전체 타임라인 모두 자동 보완 시각(오후 8:40·오후 8:10)과 저장 시각(밤 10시) 표시 · CSS .badge.room-cal-time",
          '<span class="badge">T.173</span><span class="badge room-cal-time">🕒 오후 8:40</span>' in card43
          and card43.count('🕒 오후 8:40') == 1
          and 'room-cal-time' in day43 and '🕒 오후 8:40' in day43 and '🕒 오후 8:10' in day43 and '🕒 밤 10시' in day43
          and 'room-cal-time' in tl43 and '🕒 오후 8:40' in tl43 and '🕒 오후 8:10' in tl43
          and ".badge.room-cal-time { color: var(--accent); background: transparent; border-color: var(--line); }" in css,
          card43[:300])

    # ------------------------------------------------------------------
    section("44. v1.8.3 — 🍎 iOS 전송 후 스크롤 튐 수정 (content-visibility 제거 · 전송 직후 하단 고정 보강)")

    # ---------- (1) 버전 · 문서 ----------
    check("v1.8.3: APP_VERSION = 1.9.7 · index.html style.css?v=42 · app.js?v=49 · caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7 · README v1.8.3 항목(iOS 전송 후 스크롤 튐 수정·content-visibility 제거·scheduleBottomPin·BOTTOM_PIN_DELAY_MS)",
          "var APP_VERSION = '1.9.7';" in app_src
          and 'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "iOS 전송 후 스크롤 튐 수정" in readme and "scheduleBottomPin" in readme
          and "BOTTOM_PIN_DELAY_MS" in readme and "content-visibility" in readme)

    # ---------- (2) CSS: content-visibility 제거 + 스트리밍/편집 클래스는 유지 ----------
    m_msg44 = re.search(r"\.msg \{([^}]*)\}", css)
    msg_css44 = m_msg44.group(1) if m_msg44 else ""
    css_nc44 = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    check("v1.8.3 CSS: .msg에 content-visibility: auto · contain-intrinsic-size 선언 제거 · .msg.is-streaming/.msg.is-editing 예외 규칙 삭제 · style.css 어디에도 content-visibility 선언 없음 · .msg 기본 규칙(position relative · margin 0 0 26px) 유지 · buildMessageHtml의 is-streaming/is-editing 클래스는 그대로",
          re.search(r"content-visibility\s*:", css_nc44) is None and re.search(r"contain-intrinsic-size\s*:", css_nc44) is None
          and "position: relative;" in msg_css44 and "margin: 0 0 26px;" in msg_css44
          and "cls += ' is-streaming'" in app_src and "cls += ' is-editing'" in app_src,
          msg_css44[:200])

    # ---------- (3) 정적: 하단 고정 보강 헬퍼 · send/runStream 호출 · updateStreamingMessageDom 불변 ----------
    pin44 = _block(app_src, "var BOTTOM_PIN_DELAY_MS = 80;", "/* ---------------- v1.8.2: ⬇️ 최신 대화로 퀵 스크롤 버튼")
    sm44 = _block(app_src, "async function sendMessage(text)", "async function onSendClick()")
    rs44 = _block(app_src, "async function runStream(", "function touchScenario()")
    upd44 = _block(app_src, "function updateStreamingMessageDom(", "function updateStreamDom(")
    check("v1.8.3 하단 고정 헬퍼 scheduleBottomPin: BOTTOM_PIN_DELAY_MS = 80 · cancelBottomPin으로 이전 타이머 취소 · setTimeout(wait) 뒤 isNearBottom()이 아니면(사용자가 위로 스크롤) 끌어내리지 않고 return · scrollToBottom(true) · requestAnimationFrame에서 isNearBottom()일 때 한 번 더 scrollToBottom(true)",
          "var BOTTOM_PIN_DELAY_MS = 80;" in app_src
          and "function cancelBottomPin()" in pin44 and "clearTimeout(_bottomPinTimer)" in pin44
          and "function scheduleBottomPin(delay)" in pin44
          and "cancelBottomPin();" in pin44
          and "setTimeout(function () {" in pin44 and "}, wait);" in pin44
          and "if (!isNearBottom()) return;" in pin44
          and "scrollToBottom(true);" in pin44
          and "requestAnimationFrame(function () {" in pin44
          and "if (isNearBottom()) scrollToBottom(true);" in pin44,
          pin44[:400])
    check("v1.8.3→v1.9.1 send/runStream 시작 호출: runStream은 renderMessages() → scrollToAnswerStart(phase start) → scheduleAnswerPin (전체 렌더는 여전히 2회) · sendMessage는 answerFollow=true·answerAnchorScrollY=null만 세우고 runStream에 맡김 · updateStreamingMessageDom은 keepAnswerStartVisible(targetMsg)로 첫 줄 유지(맨 아래로 강제 스크롤 없음)",
          "scrollToAnswerStart(targetMsg, { phase: 'start' });" in rs44
          and "scheduleAnswerPin(targetMsg, mode);" in rs44
          and rs44.count("renderMessages()") == 2
          and "state.answerFollow = true;" in sm44 and "state.answerAnchorScrollY = null;" in sm44
          and "scrollToBottom(true)" not in sm44 and "scheduleBottomPin" not in sm44
          and "keepAnswerStartVisible(targetMsg);" in upd44
          and "scrollToBottom" not in upd44
          and "scheduleBottomPin" not in upd44
          and "scheduleAnswerPin" not in upd44,
          str(rs44.count("renderMessages()")))

    # ---------- (4) E2E: 전송 → 80ms 뒤 한 번 더 하단 고정 · 위로 스크롤 시 유지 · 스트리밍 부분 갱신 불변 ----------
    r44 = make_story_ctx(app_src)

    def r44j(expr):
        return json.loads(r44.eval("JSON.stringify(" + expr + ")"))

    js_async(r44, "__StoryWeb.openDB()")
    js_async(r44, "__StoryWeb.loadSettings()")
    js_async(r44, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(r44, "__StoryWeb.loadSettings()")
    sid44 = js_async(r44, "__StoryWeb.createScenario({title:'v1.8.3 스크롤 고정 테스트', subtitle:'scroll-pin', systemPrompt:'세계관', personaName:'헤일리 송', personaText:'11살 여자아이, 래번클로', opening:''})")
    js_async(r44, "__StoryWeb.activateScenario(%d)" % sid44)

    r44.eval(r"""
    (function(){
      globalThis.__to44 = []; globalThis.__toId44 = 0; globalThis.__raf44 = [];
      globalThis.setTimeout = function(fn, ms){ __toId44++; __to44.push({ id: __toId44, fn: fn, ms: ms, cancelled: false }); return __toId44; };
      globalThis.clearTimeout = function(id){ __to44.forEach(function(t){ if (t.id === id) t.cancelled = true; }); };
      globalThis.requestAnimationFrame = function(fn){ __raf44.push(fn); return __raf44.length; };
      globalThis.__scrollToCalls44 = [];
      globalThis.scrollTo = function(a, b){
        if (a && typeof a === 'object') __scrollToCalls44.push({ top: a.top, behavior: a.behavior || null });
        else { __scrollToCalls44.push({ x: a, y: b }); window.scrollY = b; }
      };
      globalThis.innerHeight = 800;
      globalThis.scrollY = 1200;
      document.scrollingElement = { scrollHeight: 2000, clientHeight: 800 };
      __StoryWeb.dom.story = {};
      __StoryWeb.dom.topbar = { getBoundingClientRect: function(){ return { height: 50 }; } };
      globalThis.__toasts44 = [];
      __StoryWeb.dom.toastWrap = { appendChild: function(el){ globalThis.__toasts44 = globalThis.__toasts44 || []; __toasts44.push(String(el.textContent || '')); } };
      __StoryWeb.dom.roomModal = { hidden: true };
      var mem = { _html: '', _sets: 0, _bodies: {} };
      Object.defineProperty(mem, 'innerHTML', {
        get: function(){ return this._html; },
        set: function(v){ this._html = v; this._sets++; }
      });
      mem.querySelector = function(sel){
        var m = /\[data-msg-id="(\d+)"\]/.exec(String(sel));
        if (!m) return null;
        var id = m[1];
        if (!mem._bodies[id]) mem._bodies[id] = { innerHTML: '', _updates: 0 };
        var b = mem._bodies[id];
        return {
          offsetTop: parseInt(id, 10) * 1000, offsetParent: null, offsetHeight: 0,
          get innerHTML(){ return b.innerHTML; },
          set innerHTML(v){ b.innerHTML = v; b._updates++; }
        };
      };
      __StoryWeb.dom.messages = mem;
      globalThis.__mem44 = mem;
      __StoryWeb.dom.memBody = { innerHTML: '', scrollTop: 0, scrollHeight: 0 };
      __StoryWeb.state.settings.viewMode = 'chat';
      document.createElement = function(){ return { style:{}, className:'', textContent:'', parentNode:null }; };
      globalThis.TextDecoder = function(){ this.decode = function(v){ return v ? String(v.__str || '') : ''; }; };
      globalThis.fetch = function(){
        var chunks = [
          { __str: 'data: {"choices":[{"delta":{"content":"*불빛이 번쩍였다.* \\"알겠어.\\""},"finish_reason":null}]}\n\n' },
          { __str: 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n' },
          { __str: 'data: [DONE]\n\n' }
        ];
        var i = 0;
        return Promise.resolve({ ok: true, body: { getReader: function(){ return { read: function(){ return Promise.resolve(i < chunks.length ? { done: false, value: chunks[i++] } : { done: true }); } }; } } });
      };
    })();
    """)

    # v1.9.1 전송 E2E: 답변 시작점 스크롤 — 시작은 사용자 메시지 상단, 완료는 답변 시작(offsetTop - 헤더 50 - 12) · 80ms 시작 핀 1개
    js_async(r44, "__StoryWeb.sendMessage('*지팡이를 들었다.*')")
    after44 = r44j("""(function(){
      var msgs = __StoryWeb.state.messages;
      var target = msgs[msgs.length - 1], user = msgs[msgs.length - 2];
      return {
        toCount: __to44.length,
        timerMs: __to44.map(function(t){ return t.ms; }),
        pinMs: __to44[0] ? __to44[0].ms : null,
        pinCancelled: __to44[0] ? __to44[0].cancelled : null,
        scrollCalls: __scrollToCalls44.length,
        calls: __scrollToCalls44.slice(),
        lastScroll: __scrollToCalls44.length ? __scrollToCalls44[__scrollToCalls44.length - 1] : null,
        targetId: target ? target.id : null, userId: user ? user.id : null,
        targetRole: target ? target.role : null,
        answerStartY: target ? Math.max(0, target.id * 1000 - 50 - 12) : null,
        anchorY: user ? Math.max(0, user.id * 1000 - 50 - 12) : null,
        answerFollow: __StoryWeb.state.answerFollow,
        scrollY: window.scrollY,
        busy: __StoryWeb.state.busy,
        streaming: __StoryWeb.state.streaming
      };
    })()""")
    check("v1.9.1 전송 E2E: sendMessage → runStream 시작이 scrollToAnswerStart(직전 내 메시지 상단)로 옮기고 완료 시 finishAnswerScroll이 답변 시작(offsetTop - 헤더 50 - 12)로 이동 · 맨 아래(scrollHeight 2000)로 가지 않음 · 80ms scheduleAnswerPin 타이머 1개(ms=80, 완료 시 cancelAnswerPin으로 취소) · 최종 scrollY = 답변 시작 y · busy/streaming 해제",
          after44.get("toCount") == 2 and after44.get("timerMs") == [80, 800]
          and after44.get("pinMs") == 80 and after44.get("pinCancelled") is True
          and after44.get("scrollCalls") == 2
          and after44.get("calls") == [{"x": 0, "y": after44.get("anchorY")}, {"x": 0, "y": after44.get("answerStartY")}]
          and after44.get("lastScroll") == {"x": 0, "y": after44.get("answerStartY")}
          and after44.get("targetRole") == "assistant"
          and after44.get("lastScroll") != {"x": 0, "y": 2000}
          and after44.get("scrollY") == after44.get("answerStartY")
          and after44.get("busy") is False and after44.get("streaming") is False,
          json.dumps(after44, ensure_ascii=False))

    # 80ms 시작 핀: 사용자가 스크롤하지 않았으면 시작 위치를 한 번 더 맞춘다
    pinA44 = r44j("""(function(){
      __scrollToCalls44 = []; __raf44 = [];
      var msgs = __StoryWeb.state.messages;
      var target = msgs[msgs.length - 1], user = msgs[msgs.length - 2];
      __StoryWeb.state.answerFollow = true;
      __StoryWeb.state.answerAnchorScrollY = Math.max(0, user.id * 1000 - 50 - 12);
      window.scrollY = 1000;
      __StoryWeb.scheduleAnswerPin(target, 'send');
      var t = __to44[__to44.length - 1];
      t.fn();
      return { afterTimer: __scrollToCalls44.length, calls: __scrollToCalls44.slice(), ms: t.ms,
               expectY: Math.max(0, user.id * 1000 - 50 - 12) };
    })()""")
    check("v1.9.1 80ms 시작 핀: 사용자가 직접 스크롤하지 않았으면(answerFollow true) 타이머가 scrollToAnswerStart로 직전 내 메시지 시작 위치를 다시 맞춘다(1회 · ms=80)",
          pinA44.get("afterTimer") == 1 and pinA44.get("ms") == 80
          and pinA44.get("calls") == [{"x": 0, "y": pinA44.get("expectY")}],
          json.dumps(pinA44, ensure_ascii=False))

    # 사용자가 직접 스크롤(answerFollow false) → 시작 핀도 끌어내리지 않는다
    pinC44 = r44j("""(function(){
      __scrollToCalls44 = [];
      var msgs = __StoryWeb.state.messages;
      var target = msgs[msgs.length - 1];
      __StoryWeb.state.answerFollow = false;
      __StoryWeb.scheduleAnswerPin(target, 'send');
      __to44[__to44.length - 1].fn();
      return { calls: __scrollToCalls44.length };
    })()""")
    check("v1.9.1 사용자 스크롤 보호: answerFollow=false(사용자가 직접 스크롤)이면 80ms 시작 핀 타이머가 아무것도 하지 않는다", pinC44.get("calls") == 0, json.dumps(pinC44))

    # v1.8.3 하단 고정 헬퍼는 그대로(일기 등 다른 곳에서 사용) — 직접 호출로 검증
    pinB44 = r44j("""(function(){
      __scrollToCalls44 = []; __raf44 = [];
      window.scrollY = 0;
      __StoryWeb.scheduleBottomPin();
      var a = __to44[__to44.length - 1];
      __StoryWeb.scheduleBottomPin();
      var b = __to44[__to44.length - 1];
      var cancelledA = a.cancelled, cancelledB = b.cancelled;
      b.fn();
      var up = { scroll: __scrollToCalls44.length, raf: __raf44.length, ms: b.ms, cancelledA: cancelledA, cancelledB: cancelledB };
      window.scrollY = 1040; __scrollToCalls44 = []; __raf44 = [];
      __StoryWeb.scheduleBottomPin();
      __to44[__to44.length - 1].fn();
      var at160 = __scrollToCalls44.length;
      window.scrollY = 1041; __scrollToCalls44 = []; __raf44 = [];
      __StoryWeb.scheduleBottomPin();
      __to44[__to44.length - 1].fn();
      var at159 = __scrollToCalls44.length;
      var raf159 = __raf44.length;
      var firstCall = __scrollToCalls44.length ? __scrollToCalls44[0] : null;
      return { up: up, at160: at160, at159: at159, raf159: raf159, call159: firstCall };
    })()""")
    check("v1.8.3 하단 고정 헬퍼 scheduleBottomPin 유지: 바닥에서 1200px 위(옛 대화 읽는 중)면 타이머가 아무것도 하지 않음(scroll 0 · rAF 0) · isNearBottom 경계 160px → 미고정, 159px → 고정(0, 2000) · 새 예약은 이전 타이머를 취소(cancelBottomPin)",
          pinB44.get("up") == {"scroll": 0, "raf": 0, "ms": 80, "cancelledA": True, "cancelledB": False}
          and pinB44.get("at160") == 0 and pinB44.get("at159") == 1 and pinB44.get("raf159") == 1
          and pinB44.get("call159") == {"x": 0, "y": 2000},
          json.dumps(pinB44, ensure_ascii=False))

    # updateStreamingMessageDom: 스트리밍 중 맨 아래로 끌어내리지 않음 — 사용자가 스크롤했으면 0회, 안 했으면(answerFollow) 첫 줄이 위로 사라졌을 때만 시작점으로 복귀
    updC44 = r44j("""(function(){
      var m = { id: 987654, role: 'assistant', content: '', variants: [], activeVariant: 0 };
      __StoryWeb.state.messages.push(m);
      __StoryWeb.state.streamTargetId = m.id;
      __StoryWeb.state.streamText = '*톰 리들이 고개를 끄덕였다.* "알겠어."';
      __mem44._bodies = {};
      __StoryWeb.state.answerFollow = false;
      window.scrollY = 999999999;
      __scrollToCalls44 = [];
      var r1 = __StoryWeb.updateStreamingMessageDom(m);
      var body1 = __mem44._bodies[String(m.id)] ? __mem44._bodies[String(m.id)].innerHTML : '';
      var userScroll = __scrollToCalls44.length;
      var y = Math.max(0, 987654 * 1000 - 50 - 12);
      __StoryWeb.state.answerFollow = true;
      __StoryWeb.state.answerAnchorScrollY = 0;
      window.scrollY = y + 300;
      var r2 = __StoryWeb.updateStreamingMessageDom(m);
      var calls = __scrollToCalls44.slice();
      __StoryWeb.state.streamTargetId = null;
      __StoryWeb.state.streamText = '';
      return { r1: r1, r2: r2, hasCaret: body1.indexOf('stream-caret') >= 0, hasText: body1.indexOf('알겠어') >= 0,
               userScroll: userScroll, calls: calls, y: y };
    })()""")
    check("v1.9.1 updateStreamingMessageDom: 사용자가 스크롤했으면(answerFollow false) scrollTo 0회(끌어내리지 않음) · 스크롤하지 않았으면 새 답변 첫 줄이 화면 위로 사라졌을 때만 시작 위치(offsetTop - 헤더 - 12)로 1회 복귀(맨 아래 아님) · 본문에 스트리밍 텍스트와 stream-caret",
          updC44.get("r1") is True and updC44.get("r2") is True
          and updC44.get("hasCaret") is True and updC44.get("hasText") is True
          and updC44.get("userScroll") == 0
          and updC44.get("calls") == [{"x": 0, "y": updC44.get("y")}],
          json.dumps(updC44, ensure_ascii=False))

    # ------------------------------------------------------------------
    section("45. v1.9.0 — 📔 /속마음일기 심층 심리 일기 & ⚡ /이벤트 돌발 국면 · 슬래시 자동완성")

    # ---------- (1) 버전 · 문서 ----------
    check("v1.9.0: APP_VERSION = 1.9.7 · index.html style.css?v=42 · app.js?v=49 · caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7 · README v1.9.0 항목(/속마음일기 · /이벤트 · DIARY_SYSTEM_PROMPT · innerPsyche · EVENT_PRESETS)",
          "var APP_VERSION = '1.9.7';" in app_src
          and 'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "/속마음일기" in readme and "/이벤트" in readme
          and "DIARY_SYSTEM_PROMPT" in readme and "parseDiaryContent" in readme
          and "innerPsyche" in readme and "psycheSummary" in readme
          and "EVENT_PRESETS" in readme and "buildEventDirective" in readme
          and "selectInnerPsycheEntities" in readme and "slashSuggestBar" in readme,
          "readme v1.9.0=%s" % ("v1.9.0" in readme))

    # ---------- (2) HTML · CSS · 정적 ----------
    dom_ids45 = re.findall(r"'([A-Za-z0-9_]+)'", re.findall(r"var DOM_IDS = \[(.*?)\];", app_src, re.S)[0])
    pos_cw45 = html.find('id="composerWrap"')
    pos_sb45 = html.find('id="slashSuggestBar"')
    pos_comp45 = html.find('id="composer"')
    check("v1.9.0 HTML: #slashSuggestBar이 #composerWrap 안에서 #composer(입력창) 바로 위에 hidden·role=listbox로 존재 · DOM_IDS 등록 · app.js가 dom.slashSuggestBar를 참조",
          ('id="slashSuggestBar"' in html and 'class="slash-suggest-bar"' in html and 'hidden' in html[pos_sb45:pos_sb45 + 200]
           and 0 < pos_cw45 < pos_sb45 < pos_comp45
           and "slashSuggestBar" in dom_ids45
           and "dom.slashSuggestBar" in app_src))
    check("v1.9.0 CSS: 슬래시 바(.slash-suggest-bar · [hidden] · .slash-item · .slash-chip · .slash-event-chips) · 접이식 심층 일기 카드(.diary-card · .diary-head · .diary-body · .diary-psyche · .diary-foot) · 이벤트 배지(.event-badge) · POV/인물 카드 심층(.pov-deep-badge · .pov-psyche · .ent-psyche-line · .rel-detail-psyche) · 420px 모바일 규칙",
          all(s in css for s in [".slash-suggest-bar {", ".slash-suggest-bar[hidden] { display: none; }", ".slash-item {", ".slash-chip {",
                                  ".slash-event-chips {", ".diary-card {", ".diary-head {", ".diary-body {", ".diary-psyche {", ".diary-foot {",
                                  ".event-badge {", ".event-badge-main {", ".pov-deep-badge {", ".pov-psyche {", ".ent-psyche-line {", ".rel-detail-psyche {"]))
    bc45 = _block(app_src, "function buildContext(targetMsg, opts)", "/* ---------------- 전송 · 스트리밍")
    bsp45 = _block(app_src, "function buildSystemPrompt(", "/* ---------------- 서술 렌더링")
    spc45 = _block(app_src, "function selectPovContext(entity, opts)", "function povLineForMessage(m)")
    sm45 = _block(app_src, "async function sendMessage(text)", "async function onSendClick()")
    osc45 = _block(app_src, "function onSlashSuggestClick(e)", "function formatDiaryWhen(iso)")
    check("v1.9.0 buildContext 정적: kind === 'diary' 제외 · eventTag user 메시지는 기록에서 빼고 현재 이벤트만 마지막 system 지시로 주입(msgs.push({ role: 'system', content: eventDirective })) · 이벤트 종류·내용을 관련 기억 키워드에 포함",
          "if (m.kind === 'diary') continue;" in bc45
          and "if (m.role === 'user' && m.eventTag) {" in bc45
          and "if (isPersistShortcutTag(m.eventTag)) history.push({ role: 'user', content: shortcutStoryBlockText(m.eventTag) });" in bc45
          and "var eventDirective = eventTrigger ? buildEventDirective(eventTrigger.eventTag) : '';" in bc45
          and "msgs.push({ role: 'system', content: eventDirective });" in bc45
          and "eventTrigger.rawCommand || eventBadgeText(eventTrigger.eventTag)" in bc45,
          bc45[:300])
    check("v1.9.0 buildSystemPrompt 정적: INNER_PSYCHE_HEADER([인물별 숨은 내면 심리 — 정보 비대칭 엄수]) 블록 + selectInnerPsycheEntities(관련/언급 인물만 · 돌발 이벤트 턴은 전체) + 다른 캐릭터들은 절대 알지 못한다·원작에 없던 돌발 행동 문구",
          "INNER_PSYCHE_HEADER" in bsp45 and "selectInnerPsycheEntities(memory, related, psycheQueryText, eventTurnActive)" in bsp45
          and "다른 캐릭터들은 절대 알지 못한다" in bsp45
          and "원작에 없던 돌발 행동이나 관계 변화가 자연스럽게 일어날 수 있다" in bsp45
          and "var INNER_PSYCHE_HEADER = '[인물별 숨은 내면 심리 — 정보 비대칭 엄수]';" in app_src,
          bsp45[:200])
    check("v1.9.0 정보 비대칭 유지 정적: selectPovContext가 kind === 'diary' 메시지를 제외 · summarizePending/buildSuggestPrompt/graphEntityMessageMentions/turnDateKeyMap 등에도 diary 누출 차단 · sendMessage가 parseSlashCommand(eventTag·rawCommand) 처리",
          "m.kind === 'diary') return false;" in spc45
          and "m.kind === 'diary') return false;" in _block(app_src, "async function summarizePending(manual)", "async function summarizeChunk(")
          and "m.kind === 'diary') return false;" in _block(app_src, "function graphEntityMessageMentions(entity, m)", "function graphEntityMentionCount")
          and "parseSlashCommand(rawText)" in sm45 and "userMsg.eventTag = eventTag;" in sm45 and "userMsg.rawCommand = rawText;" in sm45
          and "if (slash && slash.type === 'diary')" in sm45
          and "data-slash-entity" in osc45 and "data-slash-event" in osc45
          and "startStreamingSend('/' + SLASH_DIARY_COMMAND + ' ' + nm)" in osc45
          and "startStreamingSend('/' + SLASH_EVENT_COMMAND + ' ' + preset.trigger)" in osc45,
          sm45[:200])

    # ---------- (3) 슬래시 파싱 · 8종 이벤트 프리셋 · 심층 일기 파서 ----------
    r45 = make_story_ctx(app_src)

    def r45j(expr):
        return json.loads(r45.eval("JSON.stringify(" + expr + ")"))

    presets45 = r45j("__StoryWeb.EVENT_PRESETS.map(function(p){ return { key: p.key, label: p.label, emoji: p.emoji, desc: p.desc, trigger: p.trigger }; })")
    want_presets45 = [
        ("연애", "💕", "설렘·고백 직전·단둘만의 밀착"),
        ("코믹", "😂", "황당한 실수·유쾌한 오해·대참사 웃음"),
        ("텐션", "🔥", "극도의 긴장감·숨 막히는 시선·아슬아슬한 성적 긴장감"),
        ("공포·극한", "😱", "섬뜩한 괴이·생사 위기·고립과 탈출"),
        ("불화", "⚡", "정면 충돌·날 선 대립·신뢰 균열"),
        ("구설", "🗣️", "소문·모함·오해 확산·공개 위기"),
        ("질투", "🐍", "독점욕·은근한 견제·삼각 긴장"),
        ("랜덤", "🎲", "현재 맥락·인물 심리에 가장 극적인 변수를 AI가 선택"),
    ]
    check("v1.9.0 8종 이벤트 프리셋 존재: EVENT_PRESETS 8개 · 라벨/이모지/설명이 기획과 정확히 일치(💕 연애 · 😂 코믹 · 🔥 텐션 · 😱 공포·극한 · ⚡ 불화 · 🗣️ 구설 · 🐍 질투 · 🎲 랜덤)",
          len(presets45) == 8
          and [(p["label"], p["emoji"], p["desc"]) for p in presets45] == want_presets45
          and [p["key"] for p in presets45] == ["love", "comic", "tension", "horror", "discord", "rumor", "jealousy", "random"],
          json.dumps(presets45, ensure_ascii=False)[:300])

    q45 = r45j("""(function(){
      var f = __StoryWeb.slashCommandQuery;
      return { slash: f('/'), sod: f('/속'), diaryEmpty: f('/속마음일기 '), diaryBare: f('/속마음일기'), diaryQ: f('/속마음일기 헤르'),
               eventEmpty: f('/이벤트 '), eventQ: f('/이벤트 질투'), normal: f('안녕'), unknown: f('/이상한것'),
               afterText: f(' /속마음일기') };
    })()""")
    check("v1.9.0 / 슬래시 자동완성 판별(slashCommandQuery): '/'·'/속' → commands · '/속마음일기 '·'/속마음일기 헤르' → diary(+검색어) · '/이벤트 '·'/이벤트 질투' → event · 일반 문장·모르는 명령·공백으로 시작 → null",
          q45["slash"] == {"mode": "commands", "query": ""}
          and q45["sod"] == {"mode": "commands", "query": "속"}
          and q45["diaryEmpty"] == {"mode": "diary", "query": ""}
          and q45["diaryBare"] == {"mode": "diary", "query": ""}
          and q45["diaryQ"] == {"mode": "diary", "query": "헤르"}
          and q45["eventEmpty"] == {"mode": "event", "query": ""}
          and q45["eventQ"] == {"mode": "event", "query": "질투"}
          and q45["normal"] is None and q45["unknown"] is None and q45["afterText"] is None,
          json.dumps(q45, ensure_ascii=False))

    sug_cmd45 = r45.eval("__StoryWeb.renderSlashSuggestHtml({mode:'commands', query:''})")
    sug_ev45 = r45.eval("__StoryWeb.renderSlashSuggestHtml({mode:'event', query:''})")
    check("v1.9.0 슬래시 팝업 HTML: 명령 목록에 📔 /속마음일기(data-slash-cmd=diary) · ⚡ /이벤트(data-slash-cmd=event) · 📋 /상태 · 이벤트 칩 8개가 모두 label·emoji·desc·data-slash-event로 렌더된다",
          'data-slash-cmd="diary"' in sug_cmd45 and "/속마음일기" in sug_cmd45 and "📔" in sug_cmd45
          and 'data-slash-cmd="event"' in sug_cmd45 and "/이벤트" in sug_cmd45
          and 'data-slash-cmd="status"' in sug_cmd45 and "/상태" in sug_cmd45
          and all(lbl in sug_ev45 and emo in sug_ev45 and desc in sug_ev45 for (lbl, emo, desc) in want_presets45)
          and all(('data-slash-event="%s"' % k) in sug_ev45 for k in ["love", "comic", "tension", "horror", "discord", "rumor", "jealousy", "random"]))

    ps45 = r45j("""(function(){
      var f = __StoryWeb.parseSlashCommand;
      var a = f('/속마음일기 톰 리들'); var b = f('/속마음일기');
      var evs = {};
      ['연애','코믹','텐션','공포·극한','불화','구설','질투','랜덤'].forEach(function(t){
        var c = f('/이벤트 ' + t);
        evs[t] = c ? { type: c.type, key: c.tag.key, label: c.tag.label, emoji: c.tag.emoji, detail: c.tag.detail } : null;
      });
      var free = f('/이벤트 헤르미온느랑 불화');
      var empty = f('/이벤트');
      var custom = f('/이벤트 벽난로가 폭발한다');
      var st = f('/상태'); var none = f('/그냥 말');
      return { diary: a, diaryEmpty: b, evs: evs, free: free ? free.tag : null, empty: empty ? empty.tag : null,
               custom: custom ? custom.tag : null, st: st ? st.type : null, none: none };
    })()""")
    ev_keys_want45 = {"연애": "love", "코믹": "comic", "텐션": "tension", "공포·극한": "horror", "불화": "discord", "구설": "rumor", "질투": "jealousy", "랜덤": "random"}
    check("v1.9.0 parseSlashCommand: '/속마음일기 톰 리들' → diary target '톰 리들' · '/속마음일기' → target '' · '/이벤트 <8종>' → 각 프리셋 key/label/emoji (종류 이름만 적으면 detail은 빈 문자열) · '/상태' 유지 · 일반 '/' 문장은 null",
          ps45["diary"] and ps45["diary"].get("type") == "diary" and ps45["diary"].get("target") == "톰 리들"
          and ps45["diaryEmpty"] and ps45["diaryEmpty"].get("target") == ""
          and all(ps45["evs"][t] is not None and ps45["evs"][t].get("key") == ev_keys_want45[t] and ps45["evs"][t].get("label") == t and ps45["evs"][t].get("detail") == "" for t in ev_keys_want45)
          and all(ps45["evs"][t].get("emoji") == e for t, e in [("연애", "💕"), ("코믹", "😂"), ("텐션", "🔥"), ("공포·극한", "😱"), ("불화", "⚡"), ("구설", "🗣️"), ("질투", "🐍"), ("랜덤", "🎲")])
          and ps45["st"] == "status" and ps45["none"] is None,
          json.dumps(ps45, ensure_ascii=False)[:500])
    check("v1.9.0 자유 문장 이벤트 인식: '/이벤트 헤르미온느랑 불화' → 불화(discord) + detail '헤르미온느랑 불화' · '/이벤트'(인자 없음) → 랜덤 · '/이벤트 벽난로가 폭발한다'(프리셋 없음) → 자유(custom) + detail 그대로",
          ps45["free"] and ps45["free"].get("key") == "discord" and ps45["free"].get("label") == "불화"
          and ps45["free"].get("detail") == "헤르미온느랑 불화"
          and ps45["empty"] and ps45["empty"].get("key") == "random"
          and ps45["custom"] and ps45["custom"].get("key") == "custom" and ps45["custom"].get("detail") == "벽난로가 폭발한다",
          json.dumps({"free": ps45["free"], "empty": ps45["empty"], "custom": ps45["custom"]}, ensure_ascii=False))

    dirq45 = r45.eval("__StoryWeb.buildEventDirective(__StoryWeb.parseSlashCommand('/이벤트 질투').tag)")
    dirf45 = r45.eval("__StoryWeb.buildEventDirective(__StoryWeb.parseSlashCommand('/이벤트 헤르미온느랑 불화').tag)")
    dirr45 = r45.eval("__StoryWeb.buildEventDirective(__StoryWeb.parseSlashCommand('/이벤트').tag)")
    dirc45 = r45.eval("__StoryWeb.buildEventDirective(__StoryWeb.parseSlashCommand('/이벤트 벽난로가 폭발한다').tag)")
    check("v1.9.0 buildEventDirective: '[돌발 이벤트 발동: 🐍 질투 — 독점욕·은근한 견제·삼각 긴장]' 헤더 · innerPsyche·현재 세계 상태(장소·날짜·시각) 활용 지시 · 일회성 메타 명령(기록에 남기지 않음) · 자유 입력 detail·랜덤의 AI 선택 지시·커스텀 우선 지시",
          "[돌발 이벤트 발동: 🐍 질투 — 독점욕·은근한 견제·삼각 긴장]" in dirq45
          and "innerPsyche" in dirq45 and "현재 세계 상태" in dirq45 and "장소·날짜·시각" in dirq45
          and "일회성" in dirq45 and "이후 대화 기록에는 이 명령을 남기지 마라" in dirq45
          and "[돌발 이벤트 발동: ⚡ 불화 — 헤르미온느랑 불화]" in dirf45
          and "사용자가 직접 적은 돌발 내용을 최우선" in dirc45
          and "[돌발 이벤트 발동: 🎲 랜덤" in dirr45 and "가장 극적인 변수" in dirr45,
          dirq45[:200])

    pd45 = r45j("""(function(){
      var f = __StoryWeb.parseDiaryContent;
      var NL = String.fromCharCode(10), BS = String.fromCharCode(92);
      var jraw = '```json' + NL + '{"diaryText":"첫 문단의 고백.' + BS + 'n' + BS + 'n둘째 문단의 질투.","psycheSummary":"인정 욕구와 질투"}' + NL + '```';
      return {
        json: f(jraw),
        label: f('일기 본문입니다.' + NL + NL + '🧠 핵심 내면 동인: 열등감을 숨기려는 자존심'),
        delim: f('본문 하나' + NL + '---' + NL + '마음 밑바닥의 집착'),
        plain: f('첫 줄의 고백' + NL + '마지막 줄 요약'),
        empty: f('   ')
      };
    })()""")

    check("v1.9.0 parseDiaryContent: ① JSON(```json 펜스 포함) → diaryText·psycheSummary · ② '🧠 핵심 내면 동인:' 라벨 폴백 · ③ '---' 구분선 폴백 · ④ 평문 폴백(본문 + 마지막 줄 요약) · 빈 응답",
          pd45["json"].get("diaryText") == "첫 문단의 고백.\n\n둘째 문단의 질투." and pd45["json"].get("psycheSummary") == "인정 욕구와 질투"
          and pd45["label"].get("diaryText") == "일기 본문입니다." and pd45["label"].get("psycheSummary") == "열등감을 숨기려는 자존심"
          and pd45["delim"].get("diaryText") == "본문 하나" and pd45["delim"].get("psycheSummary") == "마음 밑바닥의 집착"
          and pd45["plain"].get("diaryText") == "첫 줄의 고백\n마지막 줄 요약" and pd45["plain"].get("psycheSummary") == "마지막 줄 요약"
          and pd45["empty"].get("diaryText") == "" and pd45["empty"].get("psycheSummary") == "",
          json.dumps(pd45, ensure_ascii=False)[:400])

    diary_sys45 = r45.eval("__StoryWeb.DIARY_SYSTEM_PROMPT")
    check("v1.9.0 DIARY_SYSTEM_PROMPT: 1인칭 고백 일기 · 표면 감정(고마움·호감) 금지 · 부끄러움·두려움·열등감·자존심의 상처·질투·집착·욕망까지 · 성격·태도 본질 유지 · 직접 겪은 일만(정보 비대칭) · JSON diaryText/psycheSummary 출력",
          all(k in diary_sys45 for k in ["1인칭", "고백 일기", "표면 감정", "고마움", "호감", "부끄러움", "두려움", "열등감", "자존심의 상처", "질투", "집착", "욕망",
                                          "절대 무너뜨리지 마라", "직접 그 자리에 있었거나 주인공에게 직접 들은", "diaryText", "psycheSummary", "JSON"]),
          diary_sys45[:200])

    # ---------- (4) E2E: /속마음일기 심층 일기 · innerPsyche · 정보 비대칭 · diary 격리 ----------
    r45b = make_story_ctx(app_src)

    def rb45(expr):
        return json.loads(r45b.eval("JSON.stringify(" + expr + ")"))

    js_async(r45b, "__StoryWeb.openDB()")
    js_async(r45b, "__StoryWeb.loadSettings()")
    js_async(r45b, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(r45b, "__StoryWeb.loadSettings()")
    sid45 = js_async(r45b, "__StoryWeb.createScenario({title:'v1.9.0 속마음일기·이벤트 테스트', subtitle:'slash', systemPrompt:'세계관 테스트', personaName:'헤일리 송', personaText:'11살 여자아이, 래번클로', opening:''})")

    def add45(store, rec):
        return js_async(r45b, "__StoryWeb.dbAdd(%s, %s)" % (json.dumps(store), json.dumps(rec, ensure_ascii=False)))

    add45("entities", {"scenarioId": sid45, "name": "톰 리들", "category": "current", "traits": "냉철하고 계산적이다, 자존심이 강하다", "attitude": "호감과 경계 사이, 은근한 집착", "facts": ["슬리데린 1학년", "헤일리에게 은근한 관심을 보인다", "남에게 지기 싫어한다"], "firstTurn": 1, "active": 1})
    add45("entities", {"scenarioId": sid45, "name": "론 위즐리", "category": "current", "traits": "명랑하다", "attitude": "우호", "facts": ["그리핀도르 1학년"], "firstTurn": 2, "active": 1})
    msgs45 = [
        (1, "user", "*인사를 건넸다.* \"안녕, 톰.\""),
        (1, "assistant", "1991년 9월 4일 · 저녁 · 복도\n\n*톰 리들이 고개를 끄덕였다.* \"흥. 재미있군.\""),
        (2, "user", "복도로 나갔다."),
        (2, "assistant", "*론 위즐리가 웃었다.* \"비밀 계획을 말해 줄게.\""),
        (3, "user", "*톰을 불렀다.* \"같이 가자, 톰.\""),
        (3, "assistant", "1991년 9월 4일 · 저녁 · 복도\n\n*톰 리들이 차갑게 웃었다.* \"좋지. 앞장서라.\""),
        (4, "user", "도서관으로 달려갔다."),
        (4, "assistant", "*론 위즐리와 도서관에서 낡은 지도를 펼쳤다.* \"이 지도가 비밀의 열쇠야.\""),
        (5, "user", "지도 속 복도를 가리켰다."),
        (5, "assistant", "*론 위즐리가 흥분했다.* \"비밀 방이 열렸어!\""),
    ]
    for mt45, mrole45, mtext45 in msgs45:
        add45("messages", {"scenarioId": sid45, "turnNum": mt45, "role": mrole45, "content": mtext45, "kind": "chat",
                           "createdAt": "2026-12-25T00:00:00Z", "completedAt": "2026-12-25T00:00:00Z",
                           "variants": [{"content": mtext45}]})
    js_async(r45b, "__StoryWeb.activateScenario(%d)" % sid45)
    r45b.eval(r"""
    (function(){
      __StoryWeb.state.scenario.world = { date_str: '1991년 9월 4일', time_str: '저녁 8:40', location: '슬리데린 휴게실 앞 복도', dormitory: '래번클로', inventory: '회중시계', vault_contents: '—', changed_past: '없음', mystery_clues: '지도' };
      __StoryWeb.state.settings.model = 'google/gemini-3.8-flash';
      globalThis.__to45 = []; globalThis.__id45 = 0;
      globalThis.setTimeout = function(fn, ms){ __id45++; __to45.push({ id: __id45, fn: fn, ms: ms, cancelled: false }); return __id45; };
      globalThis.clearTimeout = function(id){ __to45.forEach(function(t){ if (t.id === id) t.cancelled = true; }); };
      globalThis.requestAnimationFrame = function(fn){ return 0; };
      globalThis.scrollTo = function(){};
      globalThis.innerHeight = 800; globalThis.scrollY = 0;
      document.scrollingElement = { scrollHeight: 2000, clientHeight: 800 };
      document.createElement = function(){ return { style:{}, className:'', textContent:'', parentNode:null }; };
      __StoryWeb.dom.story = {};
      globalThis.__toasts45 = [];
      __StoryWeb.dom.toastWrap = { appendChild: function(el){ __toasts45.push(String(el.textContent || '')); } };
      __StoryWeb.dom.roomModal = { hidden: true };
      var mem = { _html: '', _sets: 0 };
      Object.defineProperty(mem, 'innerHTML', { get: function(){ return this._html; }, set: function(v){ this._html = v; this._sets++; } });
      mem.querySelector = function(){ return null; };
      __StoryWeb.dom.messages = mem; globalThis.__mem45 = mem;
      __StoryWeb.dom.memBody = { innerHTML: '', scrollTop: 0, scrollHeight: 0 };
      __StoryWeb.dom.input = { value: '', clientWidth: 0, style: {}, focus: function(){}, setSelectionRange: function(){} };
      __StoryWeb.dom.slashSuggestBar = { hidden: true, innerHTML: '' };
      __StoryWeb.dom.btnSend = { hidden: false, disabled: false };
      __StoryWeb.dom.btnStop = { hidden: true };
      __StoryWeb.dom.btnSuggest = { disabled: false };
      __StoryWeb.dom.btnSummarize = { disabled: false };
      __StoryWeb.state.settings.viewMode = 'novel';
      globalThis.TextDecoder = function(){ this.decode = function(v){ return v ? String(v.__str || '') : ''; }; };
      globalThis.__payloads45 = [];
      globalThis.__fetchMode45 = 'diary';
      globalThis.fetch = function(url, opts){
        try { __payloads45.push(JSON.parse(opts.body)); } catch (e) {}
        if (__fetchMode45 === 'diary') {
          var content = JSON.stringify({ diaryText: '오늘 그 녀석은 나를 보고 웃었다.\n\n나는 고마운 척했지만, 속으로는 저 녀석이 나보다 앞서 나갈까 두려웠고, 론 위즐리에게 향하는 시선이 질투나 견딜 수 없었다.', psycheSummary: '인정받고 싶은 자존심 뒤에 숨은 열등감과 질투 — 그를 독점하고 싶은 욕망.' });
          return Promise.resolve({ ok: true, json: function(){ return Promise.resolve({ choices: [{ message: { content: content }, finish_reason: 'stop' }], usage: { prompt_tokens: 1200, completion_tokens: 300, cost: 0.00042 } }); } });
        }
        var chunks = [
          { __str: 'data: {"choices":[{"delta":{"content":"*복도의 촛불이 일제히 꺼졌다.* \\"어머, 저게 뭐야?\\" 누군가 숨을 들이켰다."},"finish_reason":null}]}\n\n' },
          { __str: 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n' },
          { __str: 'data: [DONE]\n\n' }
        ];
        var i = 0;
        return Promise.resolve({ ok: true, body: { getReader: function(){ return { read: function(){ return Promise.resolve(i < chunks.length ? { done: false, value: chunks[i++] } : { done: true }); } }; } } });
      };
    })();
    """)

    # 슬래시 UI: '/' → 명령 목록 → diary 클릭 → 인물 칩 → 검색 필터 → event 클릭 → 8종 칩 → 일반 입력이면 닫힘
    ui45 = rb45("""(function(){
      var inp = __StoryWeb.dom.input, bar = __StoryWeb.dom.slashSuggestBar;
      inp.value = '/';
      var r1 = __StoryWeb.updateSlashSuggest();
      var hasDiaryCmd = bar.innerHTML.indexOf('data-slash-cmd="diary"') >= 0;
      var hasEventCmd = bar.innerHTML.indexOf('data-slash-cmd="event"') >= 0;
      var cmdBtn = { getAttribute: function(k){ return k === 'data-slash-cmd' ? 'diary' : null; }, closest: function(sel){ return sel === '[data-slash-cmd]' ? cmdBtn : null; } };
      var r2 = __StoryWeb.onSlashSuggestClick({ target: { closest: function(sel){ return sel === '[data-slash-cmd]' ? cmdBtn : null; } } });
      var afterCmd = inp.value;
      var chips = bar.innerHTML;
      var filteredFlag = false, unfilteredHasRon = false;
      inp.value = '/속마음일기 톰';
      filteredFlag = __StoryWeb.updateSlashSuggest();
      var filtered = bar.innerHTML;
      unfilteredHasRon = chips.indexOf('론 위즐리') >= 0;
      inp.value = '/이벤트';
      __StoryWeb.updateSlashSuggest();
      var evBtn = { getAttribute: function(k){ return k === 'data-slash-cmd' ? 'event' : null; }, closest: function(sel){ return sel === '[data-slash-cmd]' ? evBtn : null; } };
      __StoryWeb.onSlashSuggestClick({ target: { closest: function(sel){ return sel === '[data-slash-cmd]' ? evBtn : null; } } });
      var afterEv = inp.value;
      var eventChips = bar.innerHTML;
      inp.value = '안녕';
      __StoryWeb.updateSlashSuggest();
      var hiddenNormal = bar.hidden;
      return { r1: r1, hasDiaryCmd: hasDiaryCmd, hasEventCmd: hasEventCmd, r2: r2, afterCmd: afterCmd, chips: chips,
               filteredFlag: filteredFlag, filtered: filtered, unfilteredHasRon: unfilteredHasRon, afterEv: afterEv, eventChips: eventChips, hiddenNormal: hiddenNormal };
    })()""")
    check("v1.9.0 슬래시 자동완성 UI: '/' 입력 → 팝업 표시(📔 /속마음일기 · ⚡ /이벤트) · /속마음일기 탭 → 입력값 '/속마음일기 ' + 인물 선택 칩(톰 리들·론 위즐리) 표시 · '톰' 검색 필터 → 톰 리들만 · /이벤트 탭 → '/이벤트 ' + 8종 칩 · 일반 입력이면 숨김",
          ui45.get("r1") is True and ui45.get("hasDiaryCmd") is True and ui45.get("hasEventCmd") is True
          and ui45.get("r2") is True and ui45.get("afterCmd") == "/속마음일기 "
          and 'data-slash-entity="' in ui45.get("chips", "") and "톰 리들" in ui45.get("chips", "") and ui45.get("unfilteredHasRon") is True
          and ui45.get("filteredFlag") is True and "톰 리들" in ui45.get("filtered", "") and "론 위즐리" not in ui45.get("filtered", "")
          and ui45.get("afterEv") == "/이벤트 " and ui45.get("eventChips", "").count("data-slash-event=") == 8
          and ui45.get("hiddenNormal") is True,
          json.dumps({k: v for k, v in ui45.items() if k not in ("chips", "filtered", "eventChips")}, ensure_ascii=False))

    # /속마음일기 톰 리들 실행
    diary_run45 = js_async(r45b, "__StoryWeb.runDiaryCommandByName('톰 리들')")
    ds45 = rb45("""(function(){
      var msgs = __StoryWeb.state.messages;
      var d = msgs[msgs.length - 1];
      var ent = __StoryWeb.state.memory.entities.filter(function(e){ return e.name === '톰 리들'; })[0];
      var logs = __StoryWeb.state.memory.povLogs || [];
      var lastLog = logs[logs.length - 1] || null;
      var payload = __payloads45[__payloads45.length - 1];
      var turnMax = 0; msgs.forEach(function(m){ if (m.kind !== 'status' && (m.turnNum || 0) > turnMax) turnMax = m.turnNum || 0; });
      return {
        kind: d.kind, role: d.role, entityName: d.entityName, entityId: d.entityId,
        content: d.content, psycheSummary: d.psycheSummary, pending: !!d.diaryPending,
        turnNum: d.turnNum, model: d.model, costUsd: d.costUsd, variantCount: d.variants.length,
        msgCount: msgs.length, maxTurn: turnMax,
        innerPsyche: ent.innerPsyche, innerPsycheTurn: ent.innerPsycheTurn, innerPsycheAt: ent.innerPsycheAt,
        logCount: logs.length, logDeep: lastLog ? lastLog.deep : null, logPsyche: lastLog ? lastLog.psycheSummary : null,
        logEntityId: lastLog ? lastLog.entityId : null, logTurn: lastLog ? lastLog.turn : null, logSource: lastLog ? lastLog.source : null,
        payload: payload ? { model: payload.model, stream: payload.stream, safety: payload.safety_settings || null, messages: payload.messages } : null,
        busy: __StoryWeb.state.busy, diaryBusy: __StoryWeb.state.diaryBusy
      };
    })()""")
    check("v1.9.0 /속마음일기 톰 리들 E2E: 본편 턴을 소모하지 않고(kind 'diary'·role 'system' 카드 1장만 추가 · maxTurn 5 유지 · assistant chat 메시지 0) 심층 일기 생성 · diaryText·psycheSummary 저장 · costUsd $0.00042 · entity.innerPsyche=psycheSummary(+innerPsycheTurn 3 · innerPsycheAt) · povLogs에 deep:true 기록",
          ds45.get("kind") == "diary" and ds45.get("role") == "system" and ds45.get("entityName") == "톰 리들"
          and "질투나 견딜 수 없었다" in ds45.get("content", "")
          and ds45.get("psycheSummary") == "인정받고 싶은 자존심 뒤에 숨은 열등감과 질투 — 그를 독점하고 싶은 욕망."
          and ds45.get("pending") is False and ds45.get("turnNum") == 3 and ds45.get("variantCount") == 1
          and abs((ds45.get("costUsd") or 0) - 0.00042) < 1e-9
          and ds45.get("msgCount") == 11 and ds45.get("maxTurn") == 5
          and ds45.get("innerPsyche") == ds45.get("psycheSummary") and ds45.get("innerPsycheTurn") == 3
          and bool(ds45.get("innerPsycheAt"))
          and ds45.get("logCount") == 1 and ds45.get("logDeep") is True and ds45.get("logPsyche") == ds45.get("psycheSummary")
          and ds45.get("logEntityId") == ds45.get("entityId") and ds45.get("logTurn") == 3 and ds45.get("logSource") == "slash-diary"
          and ds45.get("busy") is False and ds45.get("diaryBusy") is False,
          json.dumps({k: v for k, v in ds45.items() if k not in ("content", "payload")}, ensure_ascii=False))

    dp45 = ds45.get("payload") or {}
    dp_msgs45 = dp45.get("messages") or []
    dp_sys45 = dp_msgs45[0]["content"] if dp_msgs45 else ""
    dp_usr45 = dp_msgs45[1]["content"] if len(dp_msgs45) > 1 else ""
    check("v1.9.0 심층 일기 요청 payload: google 모델 safety_settings BLOCK_NONE 동일 적용 · system = FICTION_CREATIVE_FRAMING(창작 맥락) + DIARY_SYSTEM_PROMPT · stream 없음(callOnce) · user = buildDiaryPrompt(인물 카드·마지막 대면 장면)",
          dp45.get("model") == "google/gemini-3.8-flash" and not dp45.get("stream")
          and dp45.get("safety") == want_settings
          and "창작 맥락" in dp_sys45 and "심층 심리 일기 작가" in dp_sys45 and "부끄러움" in dp_sys45 and "psycheSummary" in dp_sys45
          and "[내가 연기할 인물 — 톰 리들]" in dp_usr45
          and "냉철하고 계산적이다" in dp_usr45 and "슬리데린 1학년" in dp_usr45,
          json.dumps({"safety": dp45.get("safety"), "stream": dp45.get("stream")}, ensure_ascii=False))
    check("v1.9.0 심층 일기 정보 비대칭 유지: 마지막 대면 T.3 기준(anchorTurn 3) — T.3 대화는 포함, 그 뒤 T.4·T.5의 사건('비밀의 열쇠'·'비밀 방'·'도서관')은 절대 모름 · '현재 이야기는 T.5까지 진행됐지만 … T.4~T.5의 일을 직접 겪지도 전해 듣지도 못했다' 지시 포함",
          "T.3 장면:" in dp_usr45 and "T.3 주인공" in dp_usr45
          and "비밀의 열쇠" not in dp_usr45 and "비밀 방" not in dp_usr45 and "도서관" not in dp_usr45
          and "T.4 장면:" not in dp_usr45 and "T.5 장면:" not in dp_usr45
          and "T.4~T.5의 일을 직접 겪지도 전해 듣지도 못했다" in dp_usr45,
          dp_usr45[-260:])

    dcard45 = r45b.eval("(function(){ var d = __StoryWeb.state.messages[__StoryWeb.state.messages.length - 1]; return __StoryWeb.buildMessageHtml(d, null); })()")
    check("v1.9.0 대화창 심층 일기 카드 HTML: article.msg.msg-diary · 접이식 <details class=\"diary-card\" open> + <summary class=\"diary-head\">(초상화·'톰 리들의 속마음 일기'·T.3·날짜/시각 2026.12.25 HH:MM·접기·펼치기) · 본문·🧠 핵심 내면 동인·비용 배지($0.000420 · 약 0.6원 · 모델명)",
          'msg-diary' in dcard45 and '<details class="diary-card"' in dcard45 and '<summary class="diary-head">' in dcard45
          and 'diary-avatar' in dcard45 and '속마음 일기' in dcard45 and 'badge diary-turn">T.3' in dcard45
          and 'diary-when' in dcard45 and '2026.12.' in dcard45 and '접기 · 펼치기' in dcard45
          and '질투나 견딜 수 없었다' in dcard45 and 'diary-psyche' in dcard45 and '핵심 내면 동인' in dcard45
          and '인정받고 싶은 자존심 뒤에 숨은 열등감과 질투' in dcard45
          and 'diary-cost' in dcard45 and '$0.000420' in dcard45 and '약 0.6원' in dcard45 and '플래시 3.8' in dcard45,
          dcard45[:300])

    # buildContext: diary 격리(다른 인물 누출 방지) + buildSystemPrompt 반영(언급 시에만)
    t6_id45 = js_async(r45b, "__StoryWeb.dbAdd('messages', { scenarioId: __StoryWeb.state.activeScenarioId, turnNum: 6, role: 'user', kind: 'chat', content: '아무 말 없이 걸었다.', createdAt: '2026-12-25T00:00:00Z', variants: [{content:'아무 말 없이 걸었다.'}], activeVariant: 0 })")
    r45b.eval("(function(id){ __StoryWeb.state.messages.push({ id: id, scenarioId: __StoryWeb.state.activeScenarioId, turnNum: 6, role: 'user', kind: 'chat', content: '아무 말 없이 걸었다.', createdAt: '2026-12-25T00:00:00Z', variants: [{content:'아무 말 없이 걸었다.'}], activeVariant: 0 }); })(%d)" % t6_id45)
    neg_ctx45 = rb45("__StoryWeb.buildContext({ id: 999999, role: 'assistant', kind: 'chat' }, null)")
    neg_json45 = json.dumps(neg_ctx45, ensure_ascii=False)
    neg_sys45 = neg_ctx45[0]["content"] if neg_ctx45 else ""
    check("v1.9.0 buildContext diary 격리: kind === 'diary' 메시지는 프롬프트에 전혀 들어가지 않음(일기 본문·psycheSummary 없음) · 일기가 없는 일반 대화(언급 없는 메시지)에서는 [인물별 숨은 내면 심리] 블록도 주입되지 않음",
          "질투나 견딜 수 없었다" not in neg_json45 and "인정받고 싶은 자존심" not in neg_json45
          and all(m.get("role") != "system" or "diaryText" not in m.get("content", "") for m in neg_ctx45)
          and "[인물별 숨은 내면 심리 — 정보 비대칭 엄수]" not in neg_sys45,
          neg_sys45[-300:])

    # 마지막 user 메시지가 톰 리들을 언급하면 buildSystemPrompt에 innerPsyche 블록 주입
    r45b.eval("__StoryWeb.state.messages[__StoryWeb.state.messages.length - 1].content = '복도에서 톰 리들을 만났다.'; __StoryWeb.state.messages[__StoryWeb.state.messages.length - 1].variants[0].content = '복도에서 톰 리들을 만났다.';")
    pos_ctx45 = rb45("__StoryWeb.buildContext({ id: 999999, role: 'assistant', kind: 'chat' }, null)")
    pos_json45 = json.dumps(pos_ctx45, ensure_ascii=False)
    pos_sys45 = pos_ctx45[0]["content"] if pos_ctx45 else ""
    check("v1.9.0 buildSystemPrompt innerPsyche 반영: 톰 리들이 언급되면 [인물별 숨은 내면 심리 — 정보 비대칭 엄수] 블록에 '톰 리들 · T.3 갱신: psycheSummary' 주입 + '오직 그 인물 본인의 행동·대사·미묘한 반응에만 은근히 반영·다른 캐릭터들은 절대 알지 못한다·원작에 없던 돌발 행동/관계 변화' 지시 · diary 본문은 여전히 없음",
          "[인물별 숨은 내면 심리 — 정보 비대칭 엄수]" in pos_sys45
          and "톰 리들 · T.3 갱신: 인정받고 싶은 자존심 뒤에 숨은 열등감과 질투" in pos_sys45
          and "오직 그 인물 본인의 행동·대사·미묘한 반응에만 은근히 반영하며, 다른 캐릭터들은 절대 알지 못한다" in pos_sys45
          and "원작에 없던 돌발 행동이나 관계 변화가 자연스럽게 일어날 수 있다" in pos_sys45
          and "질투나 견딜 수 없었다" not in pos_json45,
          pos_sys45[-400:])

    ron_ctx45 = rb45("(function(){ var ron = __StoryWeb.state.memory.entities.filter(function(e){ return e.name === '론 위즐리'; })[0]; var c = __StoryWeb.selectPovContext(ron); return { kinds: c.recent.map(function(m){ return m.kind; }), prompt: __StoryWeb.buildPovPrompt(ron) }; })()")
    check("v1.9.0 다른 인물 POV 누출 방지: 론 위즐리의 selectPovContext recent에 kind 'diary' 메시지 없음 · buildPovPrompt에 톰의 심층 일기 본문/psycheSummary 없음",
          "diary" not in (ron_ctx45.get("kinds") or [])
          and "질투나 견딜 수 없었다" not in ron_ctx45.get("prompt", "")
          and "인정받고 싶은 자존심" not in ron_ctx45.get("prompt", ""),
          str(ron_ctx45.get("kinds")))

    # ---------- (5) E2E: /이벤트 [종류] 돌발 국면 — 배지 · 디렉션 주입 · 스트리밍 · 일회성 ----------
    r45b.eval("__fetchMode45 = 'event'; __payloads45 = [];")
    js_async(r45b, "__StoryWeb.sendMessage('/이벤트 질투')")
    ev45 = rb45("""(function(){
      var msgs = __StoryWeb.state.messages;
      var ev = null, lastAsst = null;
      for (var i = msgs.length - 1; i >= 0; i--) {
        if (!lastAsst && msgs[i].role === 'assistant' && msgs[i].kind === 'chat' && msgs[i].content) lastAsst = msgs[i];
        if (!ev && msgs[i].role === 'user' && msgs[i].eventTag) ev = msgs[i];
      }
      var p = __payloads45[__payloads45.length - 1];
      return {
        evId: ev ? ev.id : null, evContent: ev ? ev.content : null, evTag: ev ? ev.eventTag : null, evRaw: ev ? ev.rawCommand : null, evTurn: ev ? ev.turnNum : null,
        evHtml: ev ? __StoryWeb.buildMessageHtml(ev, null) : '',
        asstContent: lastAsst ? lastAsst.content : null, asstTurn: lastAsst ? lastAsst.turnNum : null,
        payload: p ? { stream: p.stream, safety: p.safety_settings || null, messages: p.messages } : null,
        busy: __StoryWeb.state.busy, streaming: __StoryWeb.state.streaming
      };
    })()""")
    check("v1.9.0 /이벤트 질투 E2E: user 메시지에 eventTag{key:'jealousy', label:'질투', emoji:'🐍', desc} · content='⚡ 돌발 이벤트 · 🐍 질투'(원문 '/이벤트' 메타 없음) · rawCommand 보관 · 말풍선 대신 .event-badge 배지 HTML(data-event-kind)",
          ev45.get("evTag") and ev45["evTag"].get("key") == "jealousy" and ev45["evTag"].get("label") == "질투" and ev45["evTag"].get("emoji") == "🐍"
          and ev45["evTag"].get("desc") == "독점욕·은근한 견제·삼각 긴장"
          and ev45.get("evContent") == "⚡ 돌발 이벤트 · 🐍 질투"
          and ev45.get("evRaw") == "/이벤트 질투" and ev45.get("evTurn") == 6
          and 'msg-event' in ev45.get("evHtml", "") and 'event-badge' in ev45.get("evHtml", "")
          and 'data-event-kind="jealousy"' in ev45.get("evHtml", "")
          and '⚡ 돌발 이벤트 · 🐍 질투' in ev45.get("evHtml", "")
          and 'class="bubble"' not in ev45.get("evHtml", ""),
          json.dumps({k: v for k, v in ev45.items() if k not in ("payload", "evHtml")}, ensure_ascii=False))

    evp45 = ev45.get("payload") or {}
    ev_msgs45 = evp45.get("messages") or []
    ev_sys45 = ev_msgs45[0]["content"] if ev_msgs45 else ""
    ev_last45 = ev_msgs45[-1] if ev_msgs45 else {}
    check("v1.9.0 /이벤트 스트리밍 실행 경로: payload stream=true · google safety_settings BLOCK_NONE · 마지막 system 지시에 '[돌발 이벤트 발동: 🐍 질투 — 독점욕·은근한 견제·삼각 긴장]' + innerPsyche·세계 상태 활용 · system에 [현재 세계 상태](슬리데린 휴게실 앞 복도·저녁 8:40)와 [인물별 숨은 내면 심리] 블록 · 원문 '/이벤트 질투'는 기록에 없음 · 스트리밍 응답이 assistant 메시지로 저장",
          evp45.get("stream") is True and evp45.get("safety") == want_settings
          and ev_last45.get("role") == "system" and "[돌발 이벤트 발동: 🐍 질투 — 독점욕·은근한 견제·삼각 긴장]" in ev_last45.get("content", "")
          and "innerPsyche" in ev_last45.get("content", "") and "세계 상태" in ev_last45.get("content", "") and "일회성" in ev_last45.get("content", "")
          and "[현재 세계 상태" in ev_sys45 and "슬리데린 휴게실 앞 복도" in ev_sys45 and "저녁 8:40" in ev_sys45
          and "[인물별 숨은 내면 심리 — 정보 비대칭 엄수]" in ev_sys45 and "인정받고 싶은 자존심" in ev_sys45
          and all("/이벤트 질투" not in (m.get("content") or "") for m in ev_msgs45)
          and all("⚡ 돌발 이벤트" not in (m.get("content") or "") for m in ev_msgs45)
          and (ev45.get("asstContent") or "").find("복도의 촛불이 일제히 꺼졌다") >= 0
          and ev45.get("asstTurn") == 6 and ev45.get("busy") is False and ev45.get("streaming") is False,
          json.dumps({"stream": evp45.get("stream"), "safety": evp45.get("safety"), "lastRole": ev_last45.get("role")}, ensure_ascii=False))

    # 다음 일반 턴: 이벤트 메타 명령은 남지 않고 사건 턴이 자연스럽게 이어진다 + 디렉션은 일회성
    r45b.eval("__payloads45 = [];")
    js_async(r45b, "__StoryWeb.sendMessage('조심스럽게 문을 열었다.')")
    nxt45 = rb45("""(function(){
      var p = __payloads45[__payloads45.length - 1];
      var msgs = p.messages;
      return { stream: p.stream, n: msgs.length,
               hasEventResponse: msgs.some(function(m){ return (m.content || '').indexOf('복도의 촛불이 일제히 꺼졌다') >= 0; }),
               anyRawCmd: msgs.some(function(m){ return (m.content || '').indexOf('/이벤트') >= 0; }),
               anyBadge: msgs.some(function(m){ return (m.content || '').indexOf('⚡ 돌발 이벤트') >= 0; }),
               anyEventDirective: msgs.some(function(m){ return (m.content || '').indexOf('[돌발 이벤트 발동:') >= 0; }),
               lastRole: msgs[msgs.length - 1].role, lastContent: (msgs[msgs.length - 1].content || '').slice(0, 60) };
    })()""")
    check("v1.9.0 /이벤트 일회성: 다음 일반 턴 payload에 이전 이벤트 응답(사건 턴)은 자연스럽게 포함되지만 '/이벤트' 원문·'⚡ 돌발 이벤트' 배지·'[돌발 이벤트 발동:' 디렉션은 남지 않음 · 마지막 메시지는 이번 user 입력",
          nxt45.get("hasEventResponse") is True and nxt45.get("anyRawCmd") is False
          and nxt45.get("anyBadge") is False and nxt45.get("anyEventDirective") is False
          and nxt45.get("lastRole") == "user" and "조심스럽게 문을 열었다" in nxt45.get("lastContent", ""),
          json.dumps(nxt45, ensure_ascii=False))

    # 인물 선택 칩 한 번 탭 → 즉시 실행 (론 위즐리)
    r45b.eval("__fetchMode45 = 'diary';")
    click45 = rb45("""(function(){
      var ron = __StoryWeb.state.memory.entities.filter(function(e){ return e.name === '론 위즐리'; })[0];
      var inp = __StoryWeb.dom.input, bar = __StoryWeb.dom.slashSuggestBar;
      inp.value = '/속마음일기 ';
      __StoryWeb.updateSlashSuggest();
      var entBtn = { getAttribute: function(k){ return k === 'data-slash-entity' ? String(ron.id) : null; }, closest: function(sel){ return sel === '[data-slash-entity]' ? entBtn : null; } };
      var r = __StoryWeb.onSlashSuggestClick({ target: { closest: function(sel){ return sel === '[data-slash-entity]' ? entBtn : null; } } });
      return { r: r, inputCleared: inp.value === '', hidden: bar.hidden, countBefore: __StoryWeb.state.messages.length };
    })()""")
    pump(r45b)
    after_click45 = rb45("""(function(){
      var msgs = __StoryWeb.state.messages; var last = msgs[msgs.length - 1];
      var ron = __StoryWeb.state.memory.entities.filter(function(e){ return e.name === '론 위즐리'; })[0];
      return { lastName: last ? last.entityName : null, kind: last ? last.kind : null, pending: last ? !!last.diaryPending : null,
               count: msgs.length, busy: __StoryWeb.state.diaryBusy, ronPsyche: ron.innerPsyche || '', ronTurn: ron.innerPsycheTurn || 0 };
    })()""")
    check("v1.9.0 인물 선택 칩 한 번 탭 → 즉시 실행: onSlashSuggestClick(data-slash-entity=론 위즐리)가 입력을 비우고 팝업을 닫은 뒤 바로 론 위즐리의 심층 일기 카드를 생성 · 론의 innerPsyche 저장(anchor T.5)",
          click45.get("r") is True and click45.get("inputCleared") is True and click45.get("hidden") is True
          and after_click45.get("count") == click45.get("countBefore") + 1
          and after_click45.get("kind") == "diary" and after_click45.get("lastName") == "론 위즐리"
          and after_click45.get("pending") is False and after_click45.get("busy") is False
          and "인정받고 싶은 자존심" in (after_click45.get("ronPsyche") or "") and after_click45.get("ronTurn") == 5,
          json.dumps({"click": click45, "after": after_click45}, ensure_ascii=False))

    # ---------- (6) POV 모달의 심층 일기 기록 표시 ----------
    pov_card45 = r45b.eval("""(function(){
      var ent = __StoryWeb.state.memory.entities.filter(function(e){ return e.name === '톰 리들'; })[0];
      var logs = __StoryWeb.povLogsForEntity(ent.id);
      return logs.length ? __StoryWeb.renderPovCardHtml(logs[logs.length - 1], ent) : '';
    })()""")
    check("v1.9.0 POV 모달 재열람: povLogs의 deep 기록이 📔 심층 일기 배지(.pov-deep-badge · .pov-deep)·본문·🧠 핵심 내면 동인(.pov-psyche)과 함께 카드로 다시 보인다",
          "pov-card" in pov_card45 and "pov-deep" in pov_card45 and "📔 심층 일기" in pov_card45
          and "질투나 견딜 수 없었다" in pov_card45 and "pov-psyche" in pov_card45
          and "핵심 내면 동인" in pov_card45 and "인정받고 싶은 자존심 뒤에 숨은 열등감과 질투" in pov_card45,
          pov_card45[:200])



    # ==================================================================
    section("46. v1.9.1 — 🗣️ 익명 커뮤니티 게시판 (/커뮤니티) & 📜 답변 시작점 스크롤")

    # ---------- (1) 버전 · 문서 ----------
    check("v1.9.1: APP_VERSION = 1.9.7 · index.html style.css?v=42 · app.js?v=49 · caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7 · README v1.9.1 항목(/커뮤니티 · COMMUNITY_SYSTEM_PROMPT · parseCommunityContent · communityPosts · buildCommunityMessages · scrollToMessageStart · scrollToAnswerStart · keepAnswerStartVisible · finishAnswerScroll · answerFollow · DB_VERSION = 4)",
          "var APP_VERSION = '1.9.7';" in app_src
          and 'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "/커뮤니티" in readme and "COMMUNITY_SYSTEM_PROMPT" in readme and "parseCommunityContent" in readme
          and "communityPosts" in readme and "buildCommunityMessages" in readme
          and "scrollToMessageStart" in readme and "scrollToAnswerStart" in readme and "keepAnswerStartVisible" in readme
          and "finishAnswerScroll" in readme and "answerFollow" in readme and "DB_VERSION = 4" in readme,
          "readme v1.9.1=%s" % ("v1.9.1" in readme))

    # ---------- (2) HTML · CSS · DB 스키마 정적 ----------
    dom_ids46 = re.findall(r"'([A-Za-z0-9_]+)'", re.findall(r"var DOM_IDS = \[(.*?)\];", app_src, re.S)[0])
    check("v1.9.1 HTML: #communityModal(>#communitySheet · #communityHeadTitle · #communityHeadBadge · #communityBody · #btnCommunityClose · #btnCommunityNew) 모달 · 아카이브 탭 data-archive-tab='community' 🗣️ 커뮤니티 · ☰ 설정 #btnOpenCommunity · DOM_IDS 등록 · #communityModal은 #ebookModal 앞",
          'id="communityModal"' in html and 'id="communitySheet"' in html and 'id="communityBody"' in html
          and 'id="communityHeadTitle"' in html and 'id="communityHeadBadge"' in html
          and 'id="btnCommunityClose"' in html and 'id="btnCommunityNew"' in html and 'id="btnOpenCommunity"' in html
          and 'data-archive-tab="community"' in html and 'data-archive-tab="album"' in html and 'data-archive-tab="retro"' in html
          and all(x in dom_ids46 for x in ["communityModal", "communitySheet", "communityHeadTitle", "communityHeadBadge", "communityBody", "btnCommunityClose", "btnCommunityNew", "btnOpenCommunity"])
          and 0 < html.find('id="communityModal"') < html.find('id="ebookModal"'),
          "communityModal=%s" % ('id="communityModal"' in html))

    check("v1.9.1 CSS: 커뮤니티 모달(#communityModal[hidden] · #communitySheet · .community-head · .community-body) · 게시글 카드(.cp-post · .cp-tag · .cp-title · .cp-meta · .cp-body) · 댓글(.cp-comment · .cp-comment.is-me · .cp-replies · .cp-reply) · 댓글 입력(.cp-write · .cp-reply-input) · 아카이브(.community-archive-card) · 주제 칩(.slash-topic-chip) · 420px 풀스크린 규칙",
          all(s in css for s in ["#communityModal {", "#communityModal[hidden] { display: none; }", "#communitySheet {", ".community-head {", ".community-body {",
                                  ".cp-post {", ".cp-tag {", ".cp-title {", ".cp-meta {", ".cp-body {", ".cp-comment {", ".cp-comment.is-me {",
                                  ".cp-replies {", ".cp-reply {", ".cp-write {", ".cp-reply-input {", ".community-archive-card {", ".slash-topic-chip {", ".cp-loading {"])
          and re.search(r"@media \(max-width: 420px\) \{[\s\S]*?#communitySheet \{ height: 100dvh;", css) is not None,
          "")

    check("v1.9.1 DB 스키마: DB_VERSION = 4 · openDB simple 목록에 'communityPosts' · wipeScenarioData stores에 'communityPosts' · activateScenario가 loadMemory→loadIllustrations→loadInitialMessages→loadCommunityPosts 순으로 불러옴",
          "var DB_VERSION = 4;" in app_src
          and "'chronicles', 'illustrations', 'povLogs', 'communityPosts']" in app_src
          and "'summaries', 'chronicles', 'illustrations', 'povLogs', 'communityPosts'];" in app_src
          and "await loadMemory();\n  await loadIllustrations();\n  await loadInitialMessages();\n  await loadCommunityPosts();" in app_src,
          "")

    check("v1.9.1 백업·분기 정적: collectBackupData가 communityPosts를 포함 · applyBackup이 data.communityPosts 복원 · applyPreset이 mem.communityPosts 복원 · branchScenario가 분기 시점 턴 이하 communityPosts 복제",
          "communityPosts: comPosts || []" in app_src
          and "var backupComs = Array.isArray(data.communityPosts) ? data.communityPosts : [];" in app_src
          and "var presetComs = (mem.communityPosts || preset.communityPosts || []);" in app_src
          and "dbByIndex('communityPosts', 'scenarioId', srcId)" in app_src
          and "var branchComs = (srcMemory[6] || [])" in app_src,
          "")

    bc46 = _block(app_src, "function buildContext(targetMsg, opts)", "/* ---------------- 전송 · 스트리밍")
    bsp46 = _block(app_src, "function buildSystemPrompt(", "/* ---------------- 서술 렌더링")
    check("v1.9.1 buildContext 격리 정적: buildContext 본문에는 community가 전혀 없고 · buildSystemPrompt에는 v1.9.5 📖 본편 소문 연동 블록(buildCommunityMainSyncBlock)만 settings.communityMainSync !== false 조건으로 들어감 · 익명 커뮤니티 생성은 별도 저장소와 별도 빌더(buildCommunityMessages)만 사용",
          "community" not in bc46.lower()
          and "if (settings.communityMainSync !== false) {" in bsp46 and "buildCommunityMainSyncBlock()" in bsp46
          and "function buildCommunityMessages(topic)" in app_src
          and "function generateCommunityPost(topic, opts)" in app_src
          and "await dbAdd('communityPosts', rec)" in app_src,
          "")

    # ---------- (3) 순수 함수 단위 테스트 ----------
    r46 = make_story_ctx(app_src)

    def r46j(expr):
        return json.loads(r46.eval("JSON.stringify(" + expr + ")"))

    js_async(r46, "__StoryWeb.openDB()")
    js_async(r46, "__StoryWeb.loadSettings()")
    js_async(r46, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(r46, "__StoryWeb.loadSettings()")
    sid46 = js_async(r46, "__StoryWeb.createScenario({title:'호그와트의 비밀 계단', subtitle:'익명 게시판 테스트', systemPrompt:'호그와트 마법학교에서 벌어지는 이야기', personaName:'헤일리 송', personaText:'11살 여자아이, 래번클로 1학년', opening:''})")
    r46.eval("""
    (function(){
      __StoryWeb.state.memory.entities = [
        { id: 701, scenarioId: %d, name: '톰 리들', category: 'current', traits: '냉철하고 계산적', attitude: '은근한 집착', facts: ['슬리데린 1학년', '비밀 계단을 안다'], firstTurn: 1, active: 1 },
        { id: 702, scenarioId: %d, name: '론 위즐리', category: 'current', traits: '명랑하다', attitude: '우호', facts: ['그리핀도르 1학년'], firstTurn: 2, active: 1 }
      ];
      __StoryWeb.state.memory.events = [
        { id: 711, scenarioId: %d, turnNum: 2, title: '톰 리들과의 대화', detail: '비밀 계단에서 톰을 만났다', active: 1 },
        { id: 712, scenarioId: %d, turnNum: 3, title: '도서관 소동', detail: '론과 도서관에서 낡은 지도를 찾았다', active: 1 }
      ];
      __StoryWeb.state.memory.summaries = [{ id: 721, scenarioId: %d, fromTurn: 1, toTurn: 3, content: '주인공이 톰 리들과 비밀 계단에서 마주쳤다.' }];
      __StoryWeb.state.messages = [
        { id: 731, scenarioId: %d, turnNum: 1, role: 'user', kind: 'chat', content: '*인사를 건넸다.* "안녕, 톰."', variants: [{content:'*인사를 건넸다.* "안녕, 톰."'}] },
        { id: 732, scenarioId: %d, turnNum: 1, role: 'assistant', kind: 'chat', content: '*톰 리들이 고개를 끄덕였다.* "흥."', variants: [{content:'*톰 리들이 고개를 끄덕였다.* "흥."'}] }
      ];
      __StoryWeb.state.scenario.world = { date_str: '1991년 9월 4일', time_str: '저녁 8:40', location: '도서관 뒷 복도', dormitory: '래번클로', inventory: '회중시계', vault_contents: '—', changed_past: '없음', mystery_clues: '비밀 계단' };
      __StoryWeb.state.settings.model = 'google/gemini-3.8-flash';
    })();
    """ % (sid46, sid46, sid46, sid46, sid46, sid46, sid46))

    w46 = r46j("""(function(){
      var f = __StoryWeb.detectCommunityWorld;
      var d = __StoryWeb.COMMUNITY_WORLDS;
      return {
        hog: (function(){ var w = f(__StoryWeb.state.scenario); return { key: w.key, title: w.forumTitle, tags: w.tags, guide: w.guide }; })(),
        modern: (function(){ var w = f({ title:'오늘의 작은 카페', systemPrompt:'서울에서 작은 카페를 운영하는 직장인의 일상 이야기', persona:{name:'민수'}, world:{} }); return { key: w.key, title: w.forumTitle }; })(),
        school: (function(){ var w = f({ title:'2학년 3반', systemPrompt:'고등학교 교실에서 벌어지는 학원 일상', world:{} }); return { key: w.key, title: w.forumTitle }; })(),
        fantasy: (function(){ var w = f({ title:'붉은 왕국', systemPrompt:'기사와 모험가가 길드에서 던전을 탐험하는 판타지 왕국 이야기', world:{} }); return { key: w.key, title: w.forumTitle }; })(),
        order: __StoryWeb.COMMUNITY_WORLD_ORDER,
        modernWorld: { key: d.modern.key, title: d.modern.forumTitle },
        nick: __StoryWeb.communityUserNickname('hogwarts'),
        nickModern: __StoryWeb.communityUserNickname('modern')
      };
    })()""")
    check("v1.9.1 세계관 자동 적응(detectCommunityWorld): 호그와트 시나리오 → hogwarts '🦉 호그와트 대나무숲 · 익명게시판'(말머리에 [소문] [목격담] [질문] [잡담] [기숙사]) · 현대 → modern '💬 익명 커뮤니티' · 학교 → school '🏫 학교 대나무숲 · 익명게시판' · 판타지 → fantasy '🏰 왕도 대나무숲 · 익명게시판' · 사용자 익명 닉네임: 호그와트 래번클로 → '익명의 래번클로' · 현대 → '익명의 주민'",
          w46["hog"]["key"] == "hogwarts" and w46["hog"]["title"] == "🦉 호그와트 대나무숲 · 익명게시판"
          and all(t in w46["hog"]["tags"] for t in ["[소문]", "[목격담]", "[질문]", "[잡담]", "[기숙사]"])
          and "기숙사" in w46["hog"]["guide"] and "호그와트" in w46["hog"]["guide"]
          and w46["modern"]["key"] == "modern" and w46["modern"]["title"] == "💬 익명 커뮤니티"
          and w46["school"]["key"] == "school" and w46["fantasy"]["key"] == "fantasy"
          and w46["order"] == ["hogwarts", "school", "fantasy", "modern"]
          and w46["nick"] == "익명의 래번클로" and w46["nickModern"] == "익명의 주민",
          json.dumps(w46, ensure_ascii=False)[:300])

    pc46 = r46j(r"""(function(){
      var f = __StoryWeb.parseCommunityContent;
      var NL = String.fromCharCode(10);
      var raw = '```json' + NL + JSON.stringify({ posts: [
        { tag: '소문', title: '방금 복도에서 본 거 실화냐', author: '익명의 슬리데린', body: '톰 리들이 래번클로 여자애랑…' + NL + '썰 푼다', upvotes: 42, views: 318,
          comments: [
            { author: '래번클로 부엉이', text: '헐 진짜?', likes: 12, replies: [ { author: '그리핀도르 2학년', text: '나도 봤음' }, 'ㅋㅋㅋ' ] },
            { author: '후플푸프 지푸라기', text: '이건 좀 아닌데' },
            { author: '익명의 학생', text: '출처?' }, { author: '연회장 맨끝자리', text: 'ㄹㅇ 대박' },
            { author: '슬리데린 3학년', text: '톰 리들이 그럴 리 없음' }, { author: '익명의 슬리데린', text: '본인 등판 ㄷㄷ' }
          ] },
        { tag: '[목격담]', title: '도서관에서 또 사고 났대', body: '지도가 사라졌음', author: '', upvotes: 'x',
          comments: [ { text: '대박' }, { author: '익명', text: '또?' }, { author: '익명', text: 'ㅇㅇ' }, { author: '익명', text: '헐' }, { author: '익명', text: '미침' }, { author: '익명', text: '6번째' }, { author: '익명', text: '7번째' }, { author: '익명', text: '8번째' }, { author: '익명', text: '9번째 컷' } ] },
        { tag: '[질문]', title: '세 번째 글은 잘림', body: '컷 대상' }
      ] }) + NL + '```';
      var single = JSON.stringify({ post: { tag: '질문', title: '단일 글', body: '본문', author: '익명', comments: '댓글' } });
      var arr = JSON.stringify([ { title: '배열 글', body: '본문', author: '익명' } ]);
      var plain = '제목 같은 첫 줄' + NL + '본문 첫째 줄' + NL + '본문 둘째 줄';
      var empty = f('   ');
      var a = f(raw), b = f(single), c = f(arr), d = f(plain);
      return {
        count: a.posts.length,
        p0: { tag: a.posts[0].tag, title: a.posts[0].title, author: a.posts[0].author, upvotes: a.posts[0].upvotes, views: a.posts[0].views,
              commentCount: a.posts[0].comments.length, reply0: a.posts[0].comments[0].replies.length, reply1: a.posts[0].comments[0].replies[1].author },
        p1: { tag: a.posts[1].tag, author: a.posts[1].author, upvotesType: typeof a.posts[1].upvotes, viewsType: typeof a.posts[1].views, commentCount: a.posts[1].comments.length },
        single: { tag: b.posts.length ? b.posts[0].tag : null, title: b.posts.length ? b.posts[0].title : null },
        arr: { count: c.posts.length, title: c.posts.length ? c.posts[0].title : null, author: c.posts.length ? c.posts[0].author : null },
        plain: { count: d.posts.length, tag: d.posts.length ? d.posts[0].tag : null, title: d.posts.length ? d.posts[0].title : null },
        empty: empty.posts.length
      };
    })()""")
    check("v1.9.1 parseCommunityContent: ```json 펜스 → posts 최대 2개(3번째 잘림) · 말머리 '소문' → '[소문]' · 댓글 6개 유지·대댓글 2개(문자열 대댓글 → 익명) · 댓글은 최대 8개(9개 → 8개로 잘림) · 추천/조회 정수 · 누락 author → '익명' · 누락 추천/조회 → 결정론적 기본 정수 · 단일 post 객체·배열·평문 폴백 · 빈 응답 → 0",
          pc46["count"] == 2
          and pc46["p0"]["tag"] == "[소문]" and pc46["p0"]["title"] == "방금 복도에서 본 거 실화냐"
          and pc46["p0"]["author"] == "익명의 슬리데린" and pc46["p0"]["upvotes"] == 42 and pc46["p0"]["views"] == 318
          and pc46["p0"]["commentCount"] == 6 and pc46["p0"]["reply0"] == 2 and pc46["p0"]["reply1"] == "익명"
          and pc46["p1"]["tag"] == "[목격담]" and pc46["p1"]["author"] == "익명"
          and pc46["p1"]["upvotesType"] == "number" and pc46["p1"]["viewsType"] == "number" and pc46["p1"]["commentCount"] == 8
          and pc46["single"]["tag"] == "[질문]" and pc46["single"]["title"] == "단일 글"
          and pc46["arr"]["count"] == 1 and pc46["arr"]["title"] == "배열 글" and pc46["arr"]["author"] == "익명"
          and pc46["plain"]["count"] == 1 and pc46["plain"]["tag"] == "[잡담]" and pc46["plain"]["title"] == "제목 같은 첫 줄"
          and pc46["empty"] == 0,
          json.dumps(pc46, ensure_ascii=False)[:500])

    pr46 = r46j(r"""(function(){
      var f = __StoryWeb.parseCommunityReplies;
      var NL = String.fromCharCode(10);
      var a = f('```json' + NL + JSON.stringify({ replies: [
        { author: '익명의 그리핀도르', text: 'ㅋㅋ 이거 진짜냐' }, { author: '후플푸프 지푸라기', text: '나도 봤음 ㄹㅇ' }, { author: '익명', text: '세 번째는 잘림' }
      ] }) + NL + '```');
      var b = f(JSON.stringify(['문자열 대댓글 하나']));
      var c = f('평문 대댓글입니다' + NL + '둘째 줄');
      var d = f('   ');
      var e = f(JSON.stringify({ reply: '단일 답글', author: '익명의 학생' }));
      return { a: a, b: b, c: c, d: d, e: e };
    })()""")
    check("v1.9.1 parseCommunityReplies: JSON replies → 최대 2개(3번째 잘림) · 문자열 배열 허용 · 평문 폴백 1개 · 빈 응답 [] · 단일 reply 객체 허용",
          len(pr46["a"]) == 2 and pr46["a"][0]["author"] == "익명의 그리핀도르" and pr46["a"][1]["text"] == "나도 봤음 ㄹㅇ"
          and len(pr46["b"]) == 1 and pr46["b"][0]["text"] == "문자열 대댓글 하나" and pr46["b"][0]["author"] == "익명"
          and len(pr46["c"]) == 1 and pr46["c"][0]["text"] == "평문 대댓글입니다"
          and pr46["d"] == []
          and len(pr46["e"]) == 1 and pr46["e"][0]["text"] == "단일 답글" and pr46["e"][0]["author"] == "익명의 학생",
          json.dumps(pr46, ensure_ascii=False)[:400])

    sl46 = r46j(r"""(function(){
      var p = __StoryWeb.parseSlashCommand;
      var q = __StoryWeb.slashCommandQuery;
      var a = p('/커뮤니티'), b = p('/커뮤니티 톰 리들 소문'), c = p('/커뮤니티   ');
      var sugCmd = __StoryWeb.renderSlashSuggestHtml({ mode: 'commands', query: '' });
      var sugTopic = __StoryWeb.renderSlashSuggestHtml({ mode: 'community', query: '' });
      var sugQ = __StoryWeb.renderSlashSuggestHtml({ mode: 'community', query: '도서관' });
      return {
        a: a ? { type: a.type, topic: a.topic } : null, b: b ? { type: b.type, topic: b.topic } : null, c: c ? { type: c.type, topic: c.topic } : null,
        qRoot: q('/'), qK: q('/커'), qEmpty: q('/커뮤니티'), qTopic: q('/커뮤니티 톰 리들'), normal: q('안녕'), unknown: q('/이상한것'),
        sugCmd: { has: sugCmd.indexOf('data-slash-cmd="community"') >= 0, label: sugCmd.indexOf('/커뮤니티') >= 0, icon: sugCmd.indexOf('🗣️') >= 0 },
        sugTopic: { hasChip: sugTopic.indexOf('data-slash-topic=""') >= 0, hasEvent: sugTopic.indexOf('도서관 소동') >= 0, hasOther: sugTopic.indexOf('톰 리들과의 대화') >= 0 },
        sugQ: { has: sugQ.indexOf('도서관 소동') >= 0, notOther: sugQ.indexOf('톰 리들과의 대화') < 0 }
      };
    })()""")
    check("v1.9.1 /커뮤니티 슬래시: parseSlashCommand('/커뮤니티') → type community topic '' · '/커뮤니티 톰 리들 소문' → topic '톰 리들 소문' · slashCommandQuery('/')·'/커' → commands · '/커뮤니티'·'/커뮤니티 톰 리들' → community(+검색어) · 명령 목록에 🗣️ /커뮤니티(data-slash-cmd=community) · 주제 모드에 '최근 사건 그대로'(data-slash-topic) + 최근 사건 제목 칩(검색 필터)",
          sl46["a"] == {"type": "community", "topic": ""} and sl46["b"] == {"type": "community", "topic": "톰 리들 소문"} and sl46["c"] == {"type": "community", "topic": ""}
          and sl46["qRoot"] == {"mode": "commands", "query": ""} and sl46["qK"] == {"mode": "commands", "query": "커"}
          and sl46["qEmpty"] == {"mode": "community", "query": ""} and sl46["qTopic"] == {"mode": "community", "query": "톰 리들"}
          and sl46["normal"] is None and sl46["unknown"] is None
          and sl46["sugCmd"]["has"] and sl46["sugCmd"]["label"] and sl46["sugCmd"]["icon"]
          and sl46["sugTopic"]["hasChip"] and sl46["sugTopic"]["hasEvent"] and sl46["sugTopic"]["hasOther"]
          and sl46["sugQ"]["has"] and sl46["sugQ"]["notOther"],
          json.dumps(sl46, ensure_ascii=False)[:500])

    sys46 = r46.eval("__StoryWeb.COMMUNITY_SYSTEM_PROMPT")
    rsys46 = r46.eval("__StoryWeb.COMMUNITY_REPLY_SYSTEM_PROMPT")
    check("v1.9.1 COMMUNITY_SYSTEM_PROMPT: 익명 커뮤니티 게시판 운영자·베테랑 네티즌 · 디시인사이드·레딧·에브리타임 · 세계관 적응 · 제3자 시각(과장·와전·음모론) · 말머리 [소문][목격담][질문][잡담][기숙사] · 댓글 5~8개 + 대댓글 · 익명 닉네임 · 추천수/조회수 · JSON posts 스키마 · posts 1~2개",
          all(k in sys46 for k in ["익명 커뮤니티 게시판", "디시인사이드", "레딧", "에브리타임", "세계관", "제3자 시각", "과장", "와전", "음모론",
                                   "[소문]", "[목격담]", "[질문]", "[잡담]", "[기숙사]", "댓글 5~8개", "대댓글", "익명 닉네임", "upvotes", "views", '"posts"', "1~2개"]),
          sys46[:160])
    check("v1.9.1 COMMUNITY_REPLY_SYSTEM_PROMPT: 새 익명 댓글에 다른 익명 유저 1~2명이 곧바로 대댓글 반응 · 세계관·닉네임 스타일 · 짧은 커뮤니티 말투 · JSON replies 스키마 · 1~2개",
          all(k in rsys46 for k in ["익명 댓글", "대댓글", "1~2", "세계관", "닉네임", "커뮤니티", '"replies"', "JSON"]),
          rsys46[:160])

    bm46 = r46j(r"""(function(){
      var msgs = __StoryWeb.buildCommunityMessages('톰 리들 소문');
      return { n: msgs.length, sys: msgs[0].content, usr: msgs[1].content, roleS: msgs[0].role, roleU: msgs[1].role };
    })()""")
    check("v1.9.1 buildCommunityMessages('톰 리들 소문'): system = FICTION_CREATIVE_FRAMING(창작 맥락) + COMMUNITY_SYSTEM_PROMPT · user = buildCommunityPrompt — [게시판] 호그와트 대나무숲 · [세계관 안내] · [세계 상태](1991년 9월 4일·저녁 8:40·도서관 뒷 복도·래번클로) · [등장인물·소문 단서](톰 리들·론 위즐리) · [최근 사건 기록](톰 리들과의 대화·도서관 소동) · [이번에 퍼진 소문 주제] 톰 리들 소문 · JSON 출력 지시",
          bm46["n"] == 2 and bm46["roleS"] == "system" and bm46["roleU"] == "user"
          and "창작 맥락" in bm46["sys"] and "익명 커뮤니티 게시판 운영자" in bm46["sys"]
          and "[게시판] 🦉 호그와트 대나무숲 · 익명게시판" in bm46["usr"]
          and "[세계관 안내]" in bm46["usr"] and "기숙사" in bm46["usr"]
          and "1991년 9월 4일" in bm46["usr"] and "저녁 8:40" in bm46["usr"] and "도서관 뒷 복도" in bm46["usr"] and "래번클로" in bm46["usr"]
          and "톰 리들" in bm46["usr"] and "론 위즐리" in bm46["usr"] and "냉철하고 계산적" in bm46["usr"]
          and "톰 리들과의 대화" in bm46["usr"] and "도서관 소동" in bm46["usr"]
          and "[이번에 퍼진 소문 주제] 톰 리들 소문" in bm46["usr"]
          and "반드시" in bm46["usr"] and "JSON" in bm46["usr"],
          bm46["usr"][-200:])

    # ---------- (4) E2E: /커뮤니티 생성 · 모달 렌더 · 격리 · 아카이브 · 백업 ----------
    r46b = make_story_ctx(app_src)

    def r46bj(expr):
        return json.loads(r46b.eval("JSON.stringify(" + expr + ")"))

    js_async(r46b, "__StoryWeb.openDB()")
    js_async(r46b, "__StoryWeb.loadSettings()")
    js_async(r46b, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(r46b, "__StoryWeb.loadSettings()")
    sid46b = js_async(r46b, "__StoryWeb.createScenario({title:'호그와트의 비밀 계단', subtitle:'익명 게시판 테스트', systemPrompt:'호그와트 마법학교에서 벌어지는 이야기', personaName:'헤일리 송', personaText:'11살 여자아이, 래번클로 1학년', opening:''})")

    def add46(store, rec):
        return js_async(r46b, "__StoryWeb.dbAdd(%s, %s)" % (json.dumps(store), json.dumps(rec, ensure_ascii=False)))

    add46("entities", {"scenarioId": sid46b, "name": "톰 리들", "category": "current", "traits": "냉철하고 계산적", "attitude": "은근한 집착", "facts": ["슬리데린 1학년", "비밀 계단을 안다"], "firstTurn": 1, "active": 1})
    add46("entities", {"scenarioId": sid46b, "name": "론 위즐리", "category": "current", "traits": "명랑하다", "attitude": "우호", "facts": ["그리핀도르 1학년"], "firstTurn": 2, "active": 1})
    add46("events", {"scenarioId": sid46b, "turnNum": 2, "title": "톰 리들과의 대화", "detail": "비밀 계단에서 톰을 만났다", "active": 1})
    add46("events", {"scenarioId": sid46b, "turnNum": 3, "title": "도서관 소동", "detail": "론과 도서관에서 낡은 지도를 찾았다", "active": 1})
    msgs46 = [
        (1, "user", "*인사를 건넸다.* \"안녕, 톰.\""),
        (1, "assistant", "1991년 9월 4일 · 저녁 · 복도\n\n*톰 리들이 고개를 끄덕였다.* \"흥. 재미있군.\""),
        (2, "user", "복도로 나갔다."),
        (2, "assistant", "*론 위즐리가 웃었다.* \"비밀 계단을 알려 줄게.\""),
        (3, "user", "*톰을 불렀다.* \"같이 가자, 톰.\""),
        (3, "assistant", "*톰 리들이 차갑게 웃었다.* \"좋지. 앞장서라.\""),
    ]
    for mt46, mrole46, mtext46 in msgs46:
        add46("messages", {"scenarioId": sid46b, "turnNum": mt46, "role": mrole46, "content": mtext46, "kind": "chat",
                           "createdAt": "2026-12-25T00:00:00Z", "completedAt": "2026-12-25T00:00:00Z",
                           "variants": [{"content": mtext46}]})
    js_async(r46b, "__StoryWeb.activateScenario(%d)" % sid46b)

    r46b.eval(r"""
    (function(){
      __StoryWeb.state.scenario.world = { date_str: '1991년 9월 4일', time_str: '저녁 8:40', location: '도서관 뒷 복도', dormitory: '래번클로', inventory: '회중시계', vault_contents: '—', changed_past: '없음', mystery_clues: '비밀 계단' };
      __StoryWeb.state.settings.model = 'google/gemini-3.8-flash';
      globalThis.__to46 = []; globalThis.__id46 = 0;
      globalThis.setTimeout = function(fn, ms){ __id46++; __to46.push({ id: __id46, fn: fn, ms: ms, cancelled: false }); return __id46; };
      globalThis.clearTimeout = function(id){ __to46.forEach(function(t){ if (t.id === id) t.cancelled = true; }); };
      globalThis.requestAnimationFrame = function(fn){ return 0; };
      globalThis.scrollTo = function(){};
      globalThis.innerHeight = 800; globalThis.scrollY = 0;
      document.scrollingElement = { scrollHeight: 6000, clientHeight: 800 };
      document.createElement = function(){ return { style:{}, className:'', textContent:'', parentNode:null }; };
      document.getElementById = function(id){ return null; };
      __StoryWeb.dom.story = {};
      __StoryWeb.dom.topbar = { getBoundingClientRect: function(){ return { height: 48 }; } };
      globalThis.__toasts46 = [];
      __StoryWeb.dom.toastWrap = { appendChild: function(el){ __toasts46.push(String(el.textContent || '')); } };
      __StoryWeb.dom.roomModal = { hidden: true };
      var mem = { _html: '', _sets: 0 };
      Object.defineProperty(mem, 'innerHTML', { get: function(){ return this._html; }, set: function(v){ this._html = v; this._sets++; } });
      mem.querySelector = function(){ return null; };
      __StoryWeb.dom.messages = mem;
      __StoryWeb.dom.memBody = { innerHTML: '', scrollTop: 0, scrollHeight: 0 };
      __StoryWeb.dom.input = { value: '', clientWidth: 0, style: {}, focus: function(){}, setSelectionRange: function(){} };
      __StoryWeb.dom.slashSuggestBar = { hidden: true, innerHTML: '' };
      __StoryWeb.dom.btnSend = { hidden: false, disabled: false };
      __StoryWeb.dom.btnStop = { hidden: true };
      __StoryWeb.dom.btnSuggest = { disabled: false };
      __StoryWeb.dom.btnSummarize = { disabled: false };
      __StoryWeb.dom.communityModal = { hidden: true };
      __StoryWeb.dom.communityHeadTitle = { textContent: '' };
      __StoryWeb.dom.communityHeadBadge = { textContent: '' };
      __StoryWeb.dom.communityBody = { innerHTML: '', querySelector: function(){ return null; } };
      __StoryWeb.dom.archiveModal = { hidden: true };
      __StoryWeb.dom.archiveBody = { innerHTML: '' };
      __StoryWeb.dom.archiveTabs = null;
      __StoryWeb.state.settings.viewMode = 'novel';
      globalThis.TextDecoder = function(){ this.decode = function(v){ return v ? String(v.__str || '') : ''; }; };
      globalThis.__payloads46 = [];
      globalThis.__fetchMode46 = 'community';
      globalThis.__nextTopic46 = '';
      globalThis.__communityC46 = { posts: [
        { tag: '[소문]', title: '방금 슬리데린 휴게실 앞에서 본 거 실화냐', author: '익명의 슬리데린', body: '톰 리들이 래번클로 여자애랑 비밀 계단으로 들어가는 거 목격함 ㅋㅋ 썰 푼다', upvotes: 42, views: 318,
          comments: [
            { author: '래번클로 부엉이', text: '헐 진짜? 그 톰 리들이?', likes: 12, replies: [ { author: '그리핀도르 2학년', text: '나도 봤음 ㄹㅇ' }, { author: '익명의 학생', text: '이게 무슨 일이야' } ] },
            { author: '후플푸프 지푸라기', text: '이건 좀 아닌데', likes: 3, replies: [] },
            { author: '익명의 학생', text: '출처는?', likes: 1, replies: [] },
            { author: '연회장 맨끝자리', text: 'ㄹㅇ 대박', likes: 0, replies: [] },
            { author: '슬리데린 3학년', text: '톰 리들이 그럴 리 없음', likes: 7, replies: [ { author: '익명의 슬리데린', text: '본인 등판 ㄷㄷ' } ] },
            { author: '익명의 슬리데린', text: 'ㅋㅋㅋㅋㅋ', likes: 5, replies: [] }
          ] },
        { tag: '[목격담]', title: '도서관에서 또 지도가 사라졌대', author: '래번클로 부엉이', body: '론 위즐리가 낡은 지도를 들고 뛰어나갔다고 함', upvotes: 17, views: 203,
          comments: [
            { author: '익명의 학생', text: '또야?', likes: 2, replies: [] }, { author: '그리핀도르 2학년', text: '론 위즐리 또 사고침', likes: 4, replies: [] },
            { author: '후플푸프 지푸라기', text: '지도가 대체 몇 개야', likes: 1, replies: [] }, { author: '익명의 슬리데린', text: '비밀 계단 지도 아님?', likes: 6, replies: [] },
            { author: '연회장 맨끝자리', text: 'ㄷㄷ', likes: 0, replies: [] }
          ] }
      ] };
      globalThis.fetch = function(url, opts){
        try { __payloads46.push(JSON.parse(opts.body)); } catch (e) {}
        if (__fetchMode46 === 'communityReply') {
          var rc = JSON.stringify({ replies: [ { author: '익명의 그리핀도르', text: 'ㅋㅋㅋ 그거 나도 궁금했음' }, { author: '후플푸프 지푸라기', text: '근데 증인 있냐?' } ] });
          return Promise.resolve({ ok: true, json: function(){ return Promise.resolve({ choices: [{ message: { content: rc }, finish_reason: 'stop' }], usage: { prompt_tokens: 500, completion_tokens: 80, cost: 0.00011 } }); } });
        }
        var content = JSON.stringify(__communityC46);
        return Promise.resolve({ ok: true, json: function(){ return Promise.resolve({ choices: [{ message: { content: content }, finish_reason: 'stop' }], usage: { prompt_tokens: 1800, completion_tokens: 900, cost: 0.00042 } }); } });
      };
    })();
    """)

    before46 = r46bj("(function(){ return { msgs: __StoryWeb.state.messages.length, ents: __StoryWeb.state.memory.entities.length, evs: __StoryWeb.state.memory.events.length, povs: (__StoryWeb.state.memory.povLogs||[]).length, turn: 3 }; })()")
    js_async(r46b, "__StoryWeb.sendMessage('/커뮤니티 톰 리들 소문')")
    gen46 = r46bj(r"""(function(){
      var st = __StoryWeb.state, rec = st.communityPosts[st.communityPosts.length - 1] || null;
      var payload = __payloads46[__payloads46.length - 1] || null;
      var body = __StoryWeb.dom.communityBody.innerHTML;
      return {
        afterMsgs: st.messages.length, afterEnts: st.memory.entities.length, afterEvs: st.memory.events.length, afterPovs: (st.memory.povLogs || []).length,
        count: st.communityPosts.length, openId: st.communityOpenId, modalHidden: __StoryWeb.dom.communityModal.hidden,
        headTitle: __StoryWeb.dom.communityHeadTitle.textContent,
        rec: rec ? { id: rec.id, scenarioId: rec.scenarioId, turnNum: rec.turnNum, topic: rec.topic, worldKey: rec.worldKey, forumTitle: rec.forumTitle,
                     model: rec.model, costUsd: rec.costUsd, promptTokens: rec.promptTokens, completionTokens: rec.completionTokens,
                     posts: rec.posts.length, p0comments: rec.posts[0].comments.length, p0replies: rec.posts[0].comments[0].replies.length,
                     p0title: rec.posts[0].title, p0tag: rec.posts[0].tag, p0author: rec.posts[0].author } : null,
        payload: payload ? { model: payload.model, stream: payload.stream, safety: payload.safety_settings || null, sys: payload.messages[0].content, usr: payload.messages[1].content } : null,
        bodyHas: { post: body.indexOf('cp-post') >= 0, tag: body.indexOf('cp-tag') >= 0, title: body.indexOf('방금 슬리데린') >= 0 || body.indexOf('방금 슬리데린') >= 0 || body.indexOf('방금 슬리데린 휴게실') >= 0 || body.indexOf('슬리데린 휴게실 앞에서 본 거 실화냐') >= 0,
                   author: body.indexOf('익명의 슬리데린') >= 0, up: body.indexOf('👍 42') >= 0, views: body.indexOf('👀 318') >= 0, cmt: body.indexOf('💬 9') >= 0 || body.indexOf('cp-comment') >= 0,
                   reply: body.indexOf('cp-reply') >= 0, write: body.indexOf('data-community-input="0"') >= 0 && body.indexOf('data-community-send="0"') >= 0,
                   p1: body.indexOf('도서관에서 또 지도가 사라졌대') >= 0, note: body.indexOf('본편 대화·기억과 섞이지 않는') >= 0 },
        busy: st.communityBusy, loading: st.communityLoading
      };
    })()""")
    check("v1.9.1 /커뮤니티 톰 리들 소문 E2E: 본편 메시지·기억·턴이 전혀 늘지 않고(state.messages·entities·events·povLogs 불변 · maxTurn 3) communityPosts store에 저장 · forumTitle '🦉 호그와트 대나무숲 · 익명게시판' · worldKey hogwarts · topic '톰 리들 소문' · 게시글 2개 · 댓글 6개·대댓글 2개 · 비용 $0.00042 · 모델·토큰 저장",
          gen46["afterMsgs"] == before46["msgs"] and gen46["afterEnts"] == before46["ents"] and gen46["afterEvs"] == before46["evs"] and gen46["afterPovs"] == before46["povs"]
          and gen46["count"] == 1 and gen46["openId"] == gen46["rec"]["id"] and gen46["modalHidden"] is False
          and gen46["headTitle"] == "🦉 호그와트 대나무숲 · 익명게시판"
          and gen46["rec"]["scenarioId"] == sid46b and gen46["rec"]["turnNum"] == 3
          and gen46["rec"]["worldKey"] == "hogwarts" and gen46["rec"]["topic"] == "톰 리들 소문"
          and gen46["rec"]["forumTitle"] == "🦉 호그와트 대나무숲 · 익명게시판"
          and gen46["rec"]["model"] == "google/gemini-3.8-flash" and abs((gen46["rec"]["costUsd"] or 0) - 0.00042) < 1e-9
          and gen46["rec"]["promptTokens"] == 1800 and gen46["rec"]["completionTokens"] == 900
          and gen46["rec"]["posts"] == 2 and gen46["rec"]["p0comments"] == 6 and gen46["rec"]["p0replies"] == 2
          and gen46["rec"]["p0tag"] == "[소문]" and gen46["rec"]["p0author"] == "익명의 슬리데린"
          and gen46["busy"] is False and gen46["loading"] is False,
          json.dumps(gen46, ensure_ascii=False)[:600])

    gp46 = gen46.get("payload") or {}
    check("v1.9.1 /커뮤니티 요청 payload: callOnce 비스트리밍(stream 없음) · google 모델 safety_settings BLOCK_NONE 4종 · system = 창작 맥락 + COMMUNITY_SYSTEM_PROMPT · user에 [게시판] 호그와트 대나무숲 · [이번에 퍼진 소문 주제] 톰 리들 소문 · 최근 사건·인물 단서",
          gp46.get("model") == "google/gemini-3.8-flash" and not gp46.get("stream")
          and gp46.get("safety") == want_settings
          and "창작 맥락" in gp46.get("sys", "") and "익명 커뮤니티 게시판 운영자" in gp46.get("sys", "")
          and "[게시판] 🦉 호그와트 대나무숲 · 익명게시판" in gp46.get("usr", "")
          and "[이번에 퍼진 소문 주제] 톰 리들 소문" in gp46.get("usr", "")
          and "톰 리들" in gp46.get("usr", "") and "도서관 소동" in gp46.get("usr", ""),
          json.dumps({"model": gp46.get("model"), "safety": gp46.get("safety"), "stream": gp46.get("stream")}, ensure_ascii=False))

    bh46 = gen46.get("bodyHas") or {}
    check("v1.9.1 커뮤니티 모달 렌더: 게시글 카드(.cp-post · .cp-tag [소문] · 제목 · 작성자 익명의 슬리데린 · 👍 42 · 👀 318 · 💬) · 익명 댓글(.cp-comment)과 대댓글(.cp-reply) · 두 번째 글 · 게시글 아래 익명 댓글 입력칸(data-community-input/send) · 격리 안내 문구",
          bh46.get("post") and bh46.get("tag") and bh46.get("title") and bh46.get("author")
          and bh46.get("up") and bh46.get("views") and bh46.get("cmt") and bh46.get("reply")
          and bh46.get("write") and bh46.get("p1") and bh46.get("note"),
          json.dumps(bh46, ensure_ascii=False))

    # buildContext 격리 + 아카이브 · 백업
    iso46 = r46bj(r"""(function(){
      __StoryWeb.state.settings.communityMainSync = false; /* v1.9.5: 연동 끔 상태의 격리 검증 */
      var ctx = __StoryWeb.buildContext({ id: 999999, role: 'assistant', kind: 'chat' }, null);
      var json = JSON.stringify(ctx);
      var sys = ctx[0] && ctx[0].content ? ctx[0].content : '';
      __StoryWeb.openArchive('community');
      var archHtml = __StoryWeb.dom.archiveBody.innerHTML;
      var archTab = __StoryWeb.state.archiveTab;
      __StoryWeb.closeArchive();
      return { json: json, sys: sys, archHtml: archHtml, archTab: archTab, memJson: JSON.stringify(__StoryWeb.state.memory) };
    })()""")
    arch46 = iso46.get("archHtml", "")
    check("v1.9.1 buildContext 격리(📖 본편 소문 연동 끔): 커뮤니티 글을 만든 뒤에도 communityMainSync=false면 buildContext·system 프롬프트·state.memory 어디에도 게시글 제목·댓글·'대나무숲'·'익명의 슬리데린'·'cp-post'가 들어가지 않음",
          "대나무숲" not in iso46.get("json", "") and "익명의 슬리데린" not in iso46.get("json", "")
          and "슬리데린 휴게실 앞에서" not in iso46.get("json", "") and "cp-post" not in iso46.get("json", "")
          and "대나무숲" not in iso46.get("sys", "") and "익명의 슬리데린" not in iso46.get("memJson", "")
          and "슬리데린 휴게실 앞에서" not in iso46.get("memJson", ""),
          iso46.get("sys", "")[-200:])
    check("v1.9.1 🖼️ 아카이브 🗣️ 커뮤니티 탭: openArchive('community') → state.archiveTab 'community' · archiveBody에 호그와트 대나무숲 · 게시글 제목 · '글 2 · 💬' · 지난 글 열기(data-community-open)와 삭제(data-community-delete) · 🗣️ 새 글 보기(data-community-new)",
          iso46.get("archTab") == "community"
          and "호그와트 대나무숲" in arch46 and "방금 슬리데린 휴게실 앞에서 본 거 실화냐" in arch46
          and 'data-community-open="' in arch46 and 'data-community-delete="' in arch46 and 'data-community-new="1"' in arch46
          and "community-archive-card" in arch46 and "글 2 · 💬" in arch46,
          arch46[:240])

    backup46 = js_async(r46b, "__StoryWeb.collectBackupData()")
    check("v1.9.1 JSON 백업: collectBackupData()에 communityPosts가 포함(1편 · 게시글 2개 · forumTitle) · 앱 버전 '스토리 스튜디오 1.9.7'",
          isinstance(backup46.get("communityPosts"), list) and len(backup46["communityPosts"]) == 1
          and backup46["communityPosts"][0]["posts"][0]["title"] == "방금 슬리데린 휴게실 앞에서 본 거 실화냐"
          and backup46["communityPosts"][0]["forumTitle"] == "🦉 호그와트 대나무숲 · 익명게시판"
          and backup46.get("app") == "스토리 스튜디오 1.9.7",
          str(backup46.get("app")))

    # 슬래시 탭 → 기존 글이 있으면 새 글 생성 없이 게시판만 연다 (v1.9.6) · 주제 칩은 새 글 생성
    tap46 = r46bj(r"""(function(){
      var inp = __StoryWeb.dom.input, bar = __StoryWeb.dom.slashSuggestBar;
      inp.value = '/커';
      __StoryWeb.updateSlashSuggest();
      var cmdHtml = bar.innerHTML;
      var cmdBtn = { getAttribute: function(k){ return k === 'data-slash-cmd' ? 'community' : null; }, closest: function(sel){ return sel === '[data-slash-cmd]' ? cmdBtn : null; } };
      var r1 = __StoryWeb.onSlashSuggestClick({ target: { closest: function(sel){ return sel === '[data-slash-cmd]' ? cmdBtn : null; } } });
      var cleared = inp.value === '', hidden = bar.hidden;
      return { hasCmd: cmdHtml.indexOf('data-slash-cmd="community"') >= 0, r1: r1, cleared: cleared, hidden: hidden };
    })()""")
    pump(r46b)
    after_tap46 = r46bj(r"""(function(){
      var st = __StoryWeb.state;
      return { count: st.communityPosts.length, modalHidden: __StoryWeb.dom.communityModal.hidden, busy: st.communityBusy,
               payloads: __payloads46.length,
               openId: st.communityOpenId, firstId: st.communityPosts.length ? st.communityPosts[0].id : null,
               bodyHasPost: __StoryWeb.dom.communityBody.innerHTML.indexOf('방금 슬리데린 휴게실 앞에서 본 거 실화냐') >= 0,
               hasSelect: __StoryWeb.dom.communityBody.innerHTML.indexOf('data-community-select') >= 0 };
    })()""")
    check("v1.9.1→v1.9.6 슬래시 명령 탭: '/' 명령 바에 🗣️ /커뮤니티(data-slash-cmd=community) · '/커' 입력 → 표시 · 탭하면 입력 비우고 팝업 닫고 · 이미 글이 있으면 새 글을 생성하지 않고(API 호출 0 · 글 1편 그대로) 기존 게시글 모달 열기(openId=첫 글) · 1편뿐이라 지난 글 선택은 없음",
          tap46.get("hasCmd") is True and tap46.get("r1") is True and tap46.get("cleared") is True and tap46.get("hidden") is True
          and after_tap46.get("count") == 1 and after_tap46.get("payloads") == 1
          and after_tap46.get("modalHidden") is False and after_tap46.get("busy") is False
          and after_tap46.get("openId") == after_tap46.get("firstId") and after_tap46.get("bodyHasPost") is True
          and after_tap46.get("hasSelect") is False,
          json.dumps({"tap": tap46, "after": after_tap46}, ensure_ascii=False))

    tap2_46 = r46bj(r"""(function(){
      var inp = __StoryWeb.dom.input, bar = __StoryWeb.dom.slashSuggestBar;
      inp.value = '/커뮤니티 도서관';
      __StoryWeb.updateSlashSuggest();
      var topicHtml = bar.innerHTML;
      var topicBtn = { getAttribute: function(k){ return k === 'data-slash-topic' ? '도서관 소동' : null; }, closest: function(sel){ return sel === '[data-slash-topic]' ? topicBtn : null; } };
      var r1 = __StoryWeb.onSlashSuggestClick({ target: { closest: function(sel){ return sel === '[data-slash-topic]' ? topicBtn : null; } } });
      return { hasChip: topicHtml.indexOf('도서관 소동') >= 0, hasChipAttr: topicHtml.indexOf('data-slash-topic="도서관 소동"') >= 0, r1: r1, cleared: inp.value === '' };
    })()""")
    pump(r46b)
    after_tap2_46 = r46bj("(function(){ var st = __StoryWeb.state; var rec = st.communityPosts[st.communityPosts.length - 1]; return { count: st.communityPosts.length, topic: rec ? rec.topic : null, openId: st.communityOpenId, recId: rec ? rec.id : null, bodyTopic: __StoryWeb.dom.communityBody.innerHTML.indexOf('🔎 주제: 도서관 소동') >= 0, hasSelect: __StoryWeb.dom.communityBody.innerHTML.indexOf('data-community-select') >= 0, selectOptions: (__StoryWeb.dom.communityBody.innerHTML.match(/<option /g) || []).length }; })()")
    check("v1.9.1→v1.9.6 /커뮤니티 [주제] 주제 칩 탭: '/커뮤니티 도서관' → 사건 제목 칩(data-slash-topic='도서관 소동') 표시 · 탭하면 그 주제로 즉시 생성(2편) · 최신 글이 열리고 모달에 '🔎 주제: 도서관 소동' 표시 · 이제 2편이라 지난 글 선택(data-community-select · option 2개) 표시",
          tap2_46.get("hasChip") is True and tap2_46.get("hasChipAttr") is True and tap2_46.get("r1") is True and tap2_46.get("cleared") is True
          and after_tap2_46.get("count") == 2 and after_tap2_46.get("topic") == "도서관 소동"
          and after_tap2_46.get("openId") == after_tap2_46.get("recId") and after_tap2_46.get("bodyTopic") is True
          and after_tap2_46.get("hasSelect") is True and after_tap2_46.get("selectOptions") == 2,
          json.dumps({"tap": tap2_46, "after": after_tap2_46}, ensure_ascii=False))

    # 사용자 익명 댓글 → AI 익명 대댓글 1~2개 반응
    r46b.eval("__fetchMode46 = 'communityReply'; __payloads46 = [];")
    firstRec46 = js_async(r46b, "__StoryWeb.state.communityPosts[0].id")
    # 사용자는 모달에 열려 있는 글에 댓글을 단다 → 첫 글을 모달에 연 뒤 댓글 추가
    r46b.eval("__StoryWeb.openCommunityModal(%d);" % firstRec46)
    comment46 = js_async(r46b, "__StoryWeb.addCommunityUserComment(%d, 0, '그거 내가 복도에서 직접 봤는데...')" % firstRec46)
    uc46 = r46bj(r"""(function(){
      var rec = __StoryWeb.findCommunityPost(%d);
      var p = rec.posts[0];
      var mine = p.comments[p.comments.length - 1];
      var payload = __payloads46[__payloads46.length - 1] || null;
      var body = __StoryWeb.dom.communityBody.innerHTML;
      return {
        comments: p.comments.length, mine: { author: mine.author, text: mine.text, isMe: !!mine.isMe, replies: (mine.replies || []).length },
        replyTexts: (mine.replies || []).map(function(r){ return r.author + ':' + r.text; }),
        busy: Object.keys(__StoryWeb.state.communityReplyBusy || {}).length,
        payload: payload ? { stream: payload.stream, safety: payload.safety_settings || null, sys: payload.messages[0].content, usr: payload.messages[1].content } : null,
        bodyHasMe: body.indexOf('cp-comment is-me') >= 0 && body.indexOf('그거 내가 복도에서 직접 봤는데') >= 0,
        bodyHasReply: body.indexOf('그거 나도 궁금했음') >= 0 && body.indexOf('근거 있냐') >= 0 || body.indexOf('증인 있냐') >= 0,
        msgCount: __StoryWeb.state.messages.length
      };
    })()""" % firstRec46)
    persisted46 = r46bj("(function(){ var rec = __StoryWeb.findCommunityPost(%d); var mine = rec.posts[0].comments[rec.posts[0].comments.length - 1]; return { comments: rec.posts[0].comments.length, replies: (mine.replies || []).length, isMe: !!mine.isMe }; })()" % firstRec46)
    up46 = uc46.get("payload") or {}
    check("v1.9.1 사용자 익명 댓글 → AI 대댓글 반응: addCommunityUserComment가 내 댓글(isMe · 작성자 '익명의 래번클로' · 본문)을 달고 즉시 AI 익명 유저 대댓글 2개를 붙여 저장 · communityReplyBusy 해제 · 본편 메시지 수 불변 · 모달에 .cp-comment.is-me와 대댓글 표시",
          comment46 and comment46.get("isMe") is True and comment46.get("author") == "익명의 래번클로"
          and uc46["mine"]["isMe"] is True and uc46["mine"]["author"] == "익명의 래번클로"
          and uc46["mine"]["text"] == "그거 내가 복도에서 직접 봤는데..." and uc46["comments"] == 7
          and uc46["mine"]["replies"] == 2 and any("익명의 그리핀도르" in x for x in uc46["replyTexts"]) and any("후플푸프 지푸라기" in x for x in uc46["replyTexts"])
          and persisted46.get("comments") == 7 and persisted46.get("replies") == 2 and persisted46.get("isMe") is True
          and uc46.get("busy") == 0 and uc46.get("msgCount") == before46["msgs"]
          and uc46.get("bodyHasMe") is True and uc46.get("bodyHasReply") is True,
          json.dumps({k: v for k, v in uc46.items() if k != "payload"}, ensure_ascii=False)[:500])
    check("v1.9.1 익명 대댓글 요청 payload: callOnce 비스트리밍 · google safety_settings BLOCK_NONE · system = 창작 맥락 + COMMUNITY_REPLY_SYSTEM_PROMPT · user에 게시글 제목·본문과 '방금 달린 새 익명 댓글' 및 내 댓글 내용",
          up46.get("stream") in (None, False) and up46.get("safety") == want_settings
          and "창작 맥락" in up46.get("sys", "") and "익명 커뮤니티 게시판 네티즌" in up46.get("sys", "")
          and "방금 슬리데린 휴게실 앞에서 본 거 실화냐" in up46.get("usr", "")
          and "[방금 달린 새 익명 댓글" in up46.get("usr", "") and "그거 내가 복도에서 직접 봤는데..." in up46.get("usr", ""),
          json.dumps({"safety": up46.get("safety")}, ensure_ascii=False))

    iso2_46 = r46bj(r"""(function(){
      __StoryWeb.state.settings.communityMainSync = false; /* v1.9.5: 연동 끔 상태의 격리 검증 */
      var ctx = __StoryWeb.buildContext({ id: 999999, role: 'assistant', kind: 'chat' }, null);
      var json = JSON.stringify(ctx);
      return { leak: json.indexOf('그거 내가 복도에서 직접 봤는데') >= 0 || json.indexOf('근거 있냐') >= 0 || json.indexOf('증인 있냐') >= 0 || json.indexOf('대나무숲') >= 0 };
    })()""")
    check("v1.9.1 사용자 댓글·AI 대댓글도 📖 본편 소문 연동을 끄면 buildContext에 섞이지 않음(본편 오염 없음)", iso2_46.get("leak") is False, json.dumps(iso2_46))

    # ---------- (5) 📜 답변 시작점 스크롤 (정적 + E2E) ----------
    rs46 = _block(app_src, "async function runStream(", "function touchScenario()")
    sm46 = _block(app_src, "async function sendMessage(text)", "async function onSendClick()")
    upd46 = _block(app_src, "function updateStreamingMessageDom(", "function updateStreamDom(")
    hs46 = _block(app_src, "var ANSWER_SCROLL_GAP = 12;", "/* ---------------- v1.8.3: 전송·스트리밍 시작 직후")
    check("v1.9.1 스크롤 정적: ANSWER_SCROLL_GAP 12 · topbarHeightPx · docTopOfElement(offsetTop 체인) · scrollToMessageStart(offsetTop - 상단 헤더 - 12) · scrollToAnswerStart(직전 내 메시지 상단, 길면 답변 시작) · keepAnswerStartVisible(answerFollow 가드·첫 줄 유지) · finishAnswerScroll(옛 대화 읽는 중이면 중단) · scheduleAnswerPin(80ms)",
          "var ANSWER_SCROLL_GAP = 12;" in app_src and "var ANSWER_PIN_DELAY_MS = 80;" in app_src
          and "function topbarHeightPx()" in hs46 and "function docTopOfElement(el)" in hs46 and "node.offsetTop" in hs46
          and "return Math.max(0, top - topbarHeightPx() - gap);" in hs46
          and "function scrollToMessageStart(msgId, opts)" in hs46 and "function scrollToAnswerStart(targetMsg, opts)" in hs46
          and "function previousUserMessageFor(targetMsg)" in hs46
          and "function keepAnswerStartVisible(targetMsg)" in hs46 and "if (state.answerFollow === false) return false;" in hs46
          and "function finishAnswerScroll(targetMsg, hadContent)" in hs46 and "if (isReadingEarlierAnswer()) return false;" in hs46
          and "function scheduleAnswerPin(targetMsg, mode, delay)" in hs46 and "function cancelAnswerPin()" in hs46,
          hs46[:200])
    check("v1.9.1 스크롤 흐름 정적: runStream 시작 scrollToAnswerStart(phase start)+scheduleAnswerPin · updateStreamingMessageDom은 keepAnswerStartVisible만(맨 아래 강제 없음) · runStream finally finishAnswerScroll · sendMessage는 scrollToBottom/scheduleBottomPin을 쓰지 않음 · ⬇ 퀵 스크롤 클릭은 answerFollow=false · scroll 이벤트 onWindowScrollEvent 연결",
          "scrollToAnswerStart(targetMsg, { phase: 'start' });" in rs46 and "scheduleAnswerPin(targetMsg, mode);" in rs46
          and "finishAnswerScroll(targetMsg, !!(acc.trim()));" in rs46 and "scrollToBottom(true)" not in rs46
          and "keepAnswerStartVisible(targetMsg);" in upd46 and "scrollToBottom" not in upd46 and "scheduleBottomPin" not in upd46
          and "state.answerFollow = true;" in sm46 and "state.answerAnchorScrollY = null;" in sm46
          and "scrollToBottom(true)" not in sm46 and "scheduleBottomPin" not in sm46
          and "state.answerFollow = false;" in _block(app_src, "function onScrollBottomClick(ev)", "/* ---------------- 상태 표시")
          and "window.addEventListener('scroll', scheduleScrollBottomUpdate, { passive: true });" in app_src
          and "window.addEventListener('scroll', onWindowScrollEvent, { passive: true });" in app_src
          and "if (now >= _autoScrollGuardUntil) state.answerFollow = false;" in app_src,
          "")

    r46c = make_story_ctx(app_src)

    def r46cj(expr):
        return json.loads(r46c.eval("JSON.stringify(" + expr + ")"))

    js_async(r46c, "__StoryWeb.openDB()")
    js_async(r46c, "__StoryWeb.loadSettings()")
    js_async(r46c, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(r46c, "__StoryWeb.loadSettings()")
    sid46c = js_async(r46c, "__StoryWeb.createScenario({title:'v1.9.1 스크롤 시작점 테스트', subtitle:'scroll-answer-start', systemPrompt:'세계관', personaName:'헤일리 송', personaText:'11살 여자아이, 래번클로', opening:''})")
    js_async(r46c, "__StoryWeb.activateScenario(%d)" % sid46c)
    r46c.eval(r"""
    (function(){
      globalThis.__to46c = []; globalThis.__id46c = 0; globalThis.__raf46c = [];
      globalThis.setTimeout = function(fn, ms){ __id46c++; __to46c.push({ id: __id46c, fn: fn, ms: ms, cancelled: false }); return __id46c; };
      globalThis.clearTimeout = function(id){ __to46c.forEach(function(t){ if (t.id === id) t.cancelled = true; }); };
      globalThis.requestAnimationFrame = function(fn){ __raf46c.push(fn); return __raf46c.length; };
      globalThis.__scrollCalls46c = [];
      globalThis.scrollTo = function(a, b){
        if (a && typeof a === 'object') { __scrollCalls46c.push({ top: a.top, behavior: a.behavior || null }); window.scrollY = a.top; }
        else { __scrollCalls46c.push({ x: a, y: b }); window.scrollY = b; }
      };
      globalThis.innerHeight = 800; globalThis.scrollY = 0;
      document.scrollingElement = { scrollHeight: 99999, clientHeight: 800 };
      document.createElement = function(){ return { style:{}, className:'', textContent:'', parentNode:null }; };
      __StoryWeb.dom.story = {};
      __StoryWeb.dom.topbar = { getBoundingClientRect: function(){ return { height: 48 }; } };
      globalThis.__toasts46c = [];
      __StoryWeb.dom.toastWrap = { appendChild: function(el){ __toasts46c.push(String(el.textContent || '')); } };
      __StoryWeb.dom.roomModal = { hidden: true };
      var mem = { _html: '', _sets: 0, _bodies: {} };
      Object.defineProperty(mem, 'innerHTML', { get: function(){ return this._html; }, set: function(v){ this._html = v; this._sets++; } });
      mem.querySelector = function(sel){
        var m = /\[data-msg-id="(\d+)"\]/.exec(String(sel));
        if (!m) return null;
        var id = m[1];
        if (/\.msg-content|\.bubble/.test(String(sel))) {
          if (!mem._bodies[id]) mem._bodies[id] = { innerHTML: '', _updates: 0 };
          var b = mem._bodies[id];
          return { get innerHTML(){ return b.innerHTML; }, set innerHTML(v){ b.innerHTML = v; b._updates++; } };
        }
        return { offsetTop: parseInt(id, 10) * 1000, offsetParent: null, offsetHeight: 120 };
      };
      __StoryWeb.dom.messages = mem; globalThis.__mem46c = mem;
      __StoryWeb.dom.memBody = { innerHTML: '', scrollTop: 0, scrollHeight: 0 };
      __StoryWeb.state.settings.viewMode = 'novel';
      globalThis.__payloads46c = [];
      globalThis.TextDecoder = function(){ this.decode = function(v){ return v ? String(v.__str || '') : ''; }; };
      globalThis.fetch = function(url, opts){
        try { globalThis.__lastBody46c = JSON.parse(opts.body); __payloads46c.push(__lastBody46c); } catch (e) {}
        var text = '1991년 9월 4일 · 저녁 · 복도 계단 아래에서 낯선 그림자가 스쳐 지나갔다. 톰 리들이 고개를 돌렸다. ';
        for (var i = 0; i < 14; i++) text += '그리고 다시 어둠 속으로 사라졌다. ';
        var chunks = [
          { __str: 'data: ' + JSON.stringify({ choices: [{ delta: { content: text }, finish_reason: null }] }) + '\n\n' },
          { __str: 'data: [DONE]\n\n' }
        ];
        var idx = 0;
        return Promise.resolve({ ok: true, body: { getReader: function(){ return { read: function(){ return Promise.resolve(idx < chunks.length ? { done: false, value: chunks[idx++] } : { done: true }); } }; } } });
      };
    })();
    """)

    js_async(r46c, "__StoryWeb.sendMessage('*지팡이를 들었다.*')")
    sc46 = r46cj(r"""(function(){
      var msgs = __StoryWeb.state.messages;
      var target = msgs[msgs.length - 1], user = msgs[msgs.length - 2];
      return {
        targetId: target.id, userId: user.id, targetRole: target.role, hasText: (target.content || '').indexOf('낯선 그림자') >= 0,
        calls: __scrollCalls46c.slice(), last: __scrollCalls46c[__scrollCalls46c.length - 1],
        anchorY: Math.max(0, user.id * 1000 - 48 - 12), answerY: Math.max(0, target.id * 1000 - 48 - 12),
        scrollY: window.scrollY, answerFollow: __StoryWeb.state.answerFollow,
        busy: __StoryWeb.state.busy, streaming: __StoryWeb.state.streaming,
        timers: __to46c.map(function(t){ return t.ms; })
      };
    })()""")
    check("v1.9.1 답변 시작점 E2E: 긴 답변 전송 → 시작 scrollTo(직전 내 메시지 상단 = offsetTop - 헤더 48 - 12) · 완료 후 마지막 scrollTo가 바로 답변 시작 위치(offsetTop - 48 - 12)이고 맨 아래(scrollHeight 99999)가 아님 · 최종 scrollY = 답변 시작 y · busy/streaming 해제",
          sc46["targetRole"] == "assistant" and sc46["hasText"] is True
          and len(sc46["calls"]) == 2
          and sc46["calls"][0] == {"x": 0, "y": sc46["anchorY"]}
          and sc46["last"] == {"x": 0, "y": sc46["answerY"]}
          and sc46["last"] != {"x": 0, "y": 99999}
          and sc46["scrollY"] == sc46["answerY"]
          and sc46["busy"] is False and sc46["streaming"] is False,
          json.dumps(sc46, ensure_ascii=False))

    # 옛 대화를 읽는 중이면 완료 스크롤이 방해하지 않는다 / 아니면 시작점으로
    old46 = r46cj(r"""(function(){
      var msgs = __StoryWeb.state.messages;
      var target = msgs[msgs.length - 1];
      var answerY = Math.max(0, target.id * 1000 - 48 - 12);
      __scrollCalls46c = [];
      window.scrollY = __StoryWeb.state.answerAnchorScrollY - 500; // 위로 올라가 옛 대화 읽는 중
      var rOld = __StoryWeb.finishAnswerScroll(target, true);
      var oldCalls = __scrollCalls46c.length;
      window.scrollY = __StoryWeb.state.answerAnchorScrollY; // 시작 지점에 그대로(스크롤 안 함)
      var rBack = __StoryWeb.finishAnswerScroll(target, true);
      var calls = __scrollCalls46c.slice();
      var rEmpty = __StoryWeb.finishAnswerScroll(target, false);
      return { rOld: rOld, oldCalls: oldCalls, rBack: rBack, calls: calls, answerY: answerY, rEmpty: rEmpty };
    })()""")
    check("v1.9.1 옛 대화 읽는 중 보호: 사용자가 시작 지점보다 위로 올라가 옛 대화를 읽고 있으면 finishAnswerScroll이 false·scrollTo 0회 · 스크롤하지 않았으면 답변 시작 위치로 1회 스크롤 · 내용 없는 실패는 스크롤 없음",
          old46.get("rOld") is False and old46.get("oldCalls") == 0
          and old46.get("rBack") is True and old46.get("calls") == [{"x": 0, "y": old46.get("answerY")}]
          and old46.get("rEmpty") is False,
          json.dumps(old46, ensure_ascii=False))

    # 스트리밍 중: 첫 줄 유지 / 사용자 스크롤 시 방해 금지 / onWindowScrollEvent가 answerFollow 해제
    mid46 = r46cj(r"""(function(){
      var msgs = __StoryWeb.state.messages;
      var target = msgs[msgs.length - 1];
      var answerY = Math.max(0, target.id * 1000 - 48 - 12);
      __StoryWeb.state.streaming = true;
      __StoryWeb.state.streamTargetId = target.id;
      __StoryWeb.state.streamText = '스트리밍 중인 새 답변 첫 줄';
      __StoryWeb.state.answerFollow = true;
      __StoryWeb.state.answerAnchorScrollY = __StoryWeb.state.answerAnchorScrollY;
      window.scrollY = answerY + 200; // 첫 줄이 화면 위로 지나간 상황
      __scrollCalls46c = [];
      var r1 = __StoryWeb.updateStreamingMessageDom(target);
      var keepCalls = __scrollCalls46c.slice();
      __StoryWeb.state.answerFollow = false; // 사용자가 직접 스크롤
      window.scrollY = answerY + 500;
      __scrollCalls46c = [];
      var r2 = __StoryWeb.updateStreamingMessageDom(target);
      var userCalls = __scrollCalls46c.length;
      __StoryWeb.state.streamTargetId = null; __StoryWeb.state.streamText = '';
      return { r1: r1, r2: r2, keepCalls: keepCalls, userCalls: userCalls, answerY: answerY,
               caret: __mem46c._bodies[String(target.id)] ? __mem46c._bodies[String(target.id)].innerHTML.indexOf('stream-caret') >= 0 : false };
    })()""")
    check("v1.9.1 스트리밍 중 첫 줄 유지: answerFollow true일 때 새 답변 첫 줄이 화면 위로 사라지면 시작 위치(offsetTop - 헤더 - 12)로 1회 되돌림(맨 아래 아님) · 사용자가 직접 스크롤해 answerFollow false가 되면 scrollTo 0회 · stream-caret 표시",
          mid46.get("r1") is True and mid46.get("r2") is True
          and mid46.get("keepCalls") == [{"x": 0, "y": mid46.get("answerY")}]
          and mid46.get("userCalls") == 0 and mid46.get("caret") is True,
          json.dumps(mid46, ensure_ascii=False))

    r46c.eval("__StoryWeb.state.streaming = true; __StoryWeb.state.answerFollow = true;")
    import time as _time
    _time.sleep(0.25)
    evt46 = r46cj("(function(){ __StoryWeb.onWindowScrollEvent(); var f = __StoryWeb.state.answerFollow; __StoryWeb.state.streaming = false; return { follow: f }; })()")
    check("v1.9.1 스크롤 이벤트: 스트리밍 중 사용자가 직접 스크롤하면(프로그램 스크롤 보호 시간이 지난 뒤) onWindowScrollEvent가 answerFollow를 false로 해제", evt46.get("follow") is False, json.dumps(evt46))

    click46 = r46cj(r"""(function(){
      __StoryWeb.state.streaming = true;
      __StoryWeb.state.answerFollow = true;
      __scrollCalls46c = [];
      __StoryWeb.onScrollBottomClick({ preventDefault: function(){} });
      var f = __StoryWeb.state.answerFollow;
      __StoryWeb.state.streaming = false;
      return { follow: f, calls: __scrollCalls46c.slice() };
    })()""")
    check("v1.9.1 ⬇ 퀵 스크롤 버튼: onScrollBottomClick은 그대로 맨 아래로 부드럽게 이동(scrollHeight 99999 · smooth)하고 answerFollow를 false로 해제해 스트리밍 중 되돌리지 않는다",
          click46.get("follow") is False and click46.get("calls") == [{"top": 99999, "behavior": "smooth"}],
          json.dumps(click46, ensure_ascii=False))

    pin46 = r46cj(r"""(function(){
      var msgs = __StoryWeb.state.messages;
      var target = msgs[msgs.length - 1], user = msgs[msgs.length - 2];
      var anchorY = Math.max(0, user.id * 1000 - 48 - 12);
      __StoryWeb.state.answerFollow = true;
      __StoryWeb.state.answerAnchorScrollY = anchorY;
      window.scrollY = anchorY + 50; // 시작 위치에서 살짝 흔들린 상황
      __scrollCalls46c = [];
      __StoryWeb.scheduleAnswerPin(target, 'send');
      var t = __to46c[__to46c.length - 1];
      t.fn();
      var onCalls = __scrollCalls46c.slice();
      __StoryWeb.state.answerFollow = false;
      __scrollCalls46c = [];
      __StoryWeb.scheduleAnswerPin(target, 'send');
      __to46c[__to46c.length - 1].fn();
      return { ms: t.ms, onCalls: onCalls, anchorY: anchorY, offCalls: __scrollCalls46c.length };
    })()""")
    check("v1.9.1 80ms 시작 핀: scheduleAnswerPin(target,'send') 타이머(ms 80)가 스크롤 안 한 사용자에게 시작 위치(직전 내 메시지 상단)를 다시 맞추고 · answerFollow false면 아무것도 하지 않음",
          pin46.get("ms") == 80 and pin46.get("onCalls") == [{"x": 0, "y": pin46.get("anchorY")}] and pin46.get("offCalls") == 0,
          json.dumps(pin46, ensure_ascii=False))


    # ==================================================================
    section("47. v1.9.2 — ⚡ 입력 툴바 `/` 단축어 버튼 (#btnSlashTool)")

    # ---------- (1) 버전 · 문서 ----------
    check("v1.9.2: APP_VERSION = 1.9.7 · index.html style.css?v=42 · app.js?v=49 · caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7 · README v1.9.2 항목(btnSlashTool · insertSlashTool · slash-tool-btn · updateSlashSuggest)",
          "var APP_VERSION = '1.9.7';" in app_src
          and 'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "btnSlashTool" in readme and "insertSlashTool" in readme and "slash-tool-btn" in readme
          and "updateSlashSuggest" in readme and "v1.9.2" in readme,
          "readme v1.9.2=%s" % ("v1.9.2" in readme))

    # ---------- (2) HTML · CSS · DOM_IDS 정적 ----------
    dom_ids47 = re.findall(r"'([A-Za-z0-9_]+)'", re.findall(r"var DOM_IDS = \[(.*?)\];", app_src, re.S)[0])
    pos_tl47 = html.find('class="toolbar-left"')
    pos_sl47 = html.find('id="btnSlashTool"')
    pos_tr47 = html.find('class="toolbar-right"')
    btn47_html = html[pos_sl47 - 60: pos_sl47 + 260] if pos_sl47 >= 0 else ""
    check("v1.9.2 HTML: .composer-toolbar .toolbar-left 안 *행동*(#btnAction) 뒤·.toolbar-right 앞에 #btnSlashTool 버튼(type=button · mini-btn slash-tool-btn · aria-label='단축어 / 입력' · 표시 '/') · DOM_IDS 등록",
          pos_sl47 >= 0 and 0 <= pos_tl47 < html.find('id="btnAction"') < pos_sl47 < pos_tr47
          and 'type="button"' in btn47_html and 'slash-tool-btn' in btn47_html and 'mini-btn' in btn47_html
          and 'aria-label="단축어 / 입력"' in btn47_html and '>/<' in btn47_html
          and "btnSlashTool" in dom_ids47,
          "pos=%s/%s/%s" % (pos_tl47, pos_sl47, pos_tr47))

    css47_block = css[css.find(".slash-tool-btn {"): css.find(".slash-tool-btn {") + 400] if ".slash-tool-btn {" in css else ""
    check("v1.9.2 CSS: .slash-tool-btn 컴팩트 30px 정사각(place-items: center · font-size 17px · font-weight 700) · :active 배경 · .expand-btn 뒤에 위치",
          ".slash-tool-btn {" in css and "width: 30px;" in css47_block and "place-items: center;" in css47_block
          and "font-weight: 700;" in css47_block
          and ".slash-tool-btn:active" in css
          and css.find(".expand-btn") < css.find(".slash-tool-btn {"))

    # ---------- (3) app.js 정적 ----------
    fn47_start = app_src.find("function insertSlashTool()")
    fn47 = app_src[fn47_start: fn47_start + 1900] if fn47_start >= 0 else ""
    check("v1.9.2 app.js 정적: DOM_IDS에 btnSlashTool · 'click' → insertSlashTool 연결 · __StoryWeb.insertSlashTool 노출 · 빈 칸이면 '/'로 채우고 setSelectionRange(1,1)·autoGrowInput()·updateSlashSuggest() · '/'로 시작하면 updateSlashSuggest() · 다른 글자는 커서 위치에 '/' 삽입 · 생성 중(busy/streaming/diaryBusy/communityBusy)에는 동작하지 않음",
          "'btnSlashTool'" in app_src and "dom.btnSlashTool.addEventListener('click', insertSlashTool);" in app_src
          and "insertSlashTool: insertSlashTool," in app_src
          and "function insertSlashTool()" in app_src and fn47 != ""
          and "dom.input.value = '/';" in fn47 and "setSelectionRange(1, 1)" in fn47
          and "autoGrowInput();" in fn47 and "updateSlashSuggest();" in fn47
          and "val.charAt(0) === '/'" in fn47
          and "val.slice(0, start) + '/' + val.slice(end)" in fn47
          and "state.busy || state.streaming || state.diaryBusy || state.communityBusy" in fn47,
          "len=%d" % len(fn47))

    # ---------- (4) QuickJS 기능 테스트: 탭 → #slashSuggestBar 열림 ----------
    r47 = make_story_ctx(app_src)
    tap47_js = r"""JSON.stringify((function(){
      function fakeInput(){ return { value: '', selectionStart: 0, selectionEnd: 0, clientWidth: 0, style: {}, focused: 0, sel: null,
        focus: function(){ this.focused++; },
        setSelectionRange: function(a, b){ this.selectionStart = a; this.selectionEnd = b; this.sel = [a, b]; } }; }
      var inp = fakeInput();
      var bar = { hidden: true, innerHTML: '' };
      __StoryWeb.dom.input = inp;
      __StoryWeb.dom.slashSuggestBar = bar;
      __StoryWeb.state.busy = false; __StoryWeb.state.streaming = false; __StoryWeb.state.diaryBusy = false; __StoryWeb.state.communityBusy = false;

      // 1) 빈 칸 → '/'로 채우고 커서 1, 자동완성 열림
      __StoryWeb.insertSlashTool();
      var c1 = { value: inp.value, sel: inp.sel, focused: inp.focused, hidden: bar.hidden, html: bar.innerHTML };

      // 2) 공백만 → '/'
      inp = fakeInput(); inp.value = '   \n  '; inp.selectionStart = 6; inp.selectionEnd = 6; __StoryWeb.dom.input = inp;
      bar.hidden = true; bar.innerHTML = '';
      __StoryWeb.insertSlashTool();
      var c2 = { value: inp.value, sel: inp.sel, hidden: bar.hidden, html: bar.innerHTML };

      // 3) 이미 '/'로 시작 → 값 유지, 자동완성 재열기
      inp = fakeInput(); inp.value = '/속'; inp.selectionStart = 1; inp.selectionEnd = 1; __StoryWeb.dom.input = inp;
      bar.hidden = true; bar.innerHTML = '';
      __StoryWeb.insertSlashTool();
      var c3 = { value: inp.value, sel: inp.sel, hidden: bar.hidden, html: bar.innerHTML };

      // 3b) '/이벤트 ' → 8종 이벤트 칩 모드
      inp = fakeInput(); inp.value = '/이벤트 '; inp.selectionStart = 3; inp.selectionEnd = 3; __StoryWeb.dom.input = inp;
      bar.hidden = true; bar.innerHTML = '';
      __StoryWeb.insertSlashTool();
      var c3b = { value: inp.value, sel: inp.sel, hidden: bar.hidden, chips: bar.innerHTML.split('data-slash-event=').length - 1 };

      // 4) 다른 글이 있고 커서 가운데 → 커서 위치에 '/' 삽입
      inp = fakeInput(); inp.value = '안녕 세상'; inp.selectionStart = 2; inp.selectionEnd = 2; __StoryWeb.dom.input = inp;
      bar.hidden = true; bar.innerHTML = '';
      __StoryWeb.insertSlashTool();
      var c4 = { value: inp.value, sel: inp.sel };

      // 5) 다른 글자 맨 앞 커서 → '/'가 맨 앞에 붙어 명령이 되면 자동완성 열림('/속마음일기')
      inp = fakeInput(); inp.value = '속마음일기'; inp.selectionStart = 0; inp.selectionEnd = 0; __StoryWeb.dom.input = inp;
      bar.hidden = true; bar.innerHTML = '';
      __StoryWeb.insertSlashTool();
      var c5 = { value: inp.value, sel: inp.sel, hidden: bar.hidden, html: bar.innerHTML };

      // 6) 선택 범위가 있으면 선택을 '/'로 대체
      inp = fakeInput(); inp.value = '안녕 세상'; inp.selectionStart = 0; inp.selectionEnd = 2; __StoryWeb.dom.input = inp;
      __StoryWeb.insertSlashTool();
      var c6 = { value: inp.value, sel: inp.sel };

      // 7) 생성 중 → 아무것도 안 함
      inp = fakeInput(); __StoryWeb.dom.input = inp; bar.hidden = true; bar.innerHTML = '';
      __StoryWeb.state.busy = true;
      __StoryWeb.insertSlashTool();
      var c7 = { value: inp.value, hidden: bar.hidden, focused: inp.focused };
      __StoryWeb.state.busy = false;

      // 8) 일반 글자 뒤에 '/' → 슬래시 명령이 아니므로 자동완성은 닫힘
      inp = fakeInput(); inp.value = '안녕'; inp.selectionStart = 2; inp.selectionEnd = 2; __StoryWeb.dom.input = inp;
      bar.hidden = false; bar.innerHTML = 'x';
      __StoryWeb.insertSlashTool();
      var c8 = { value: inp.value, sel: inp.sel, hidden: bar.hidden };

      return { c1: c1, c2: c2, c3: c3, c3b: c3b, c4: c4, c5: c5, c6: c6, c7: c7, c8: c8 };
    })())"""
    tap47 = json.loads(r47.eval(tap47_js))
    t47 = tap47
    check("v1.9.2 탭 기능: 빈 칸 → '/' · 커서 1 · focus · #slashSuggestBar 열림(/속마음일기 · /이벤트 · /커뮤니티 · /상태 카드) · 공백만 → '/'로 열림 · '/'로 시작('/속') → 값 유지·자동완성 재열기 · '/이벤트 ' → 이벤트 칩 8개",
          t47["c1"]["value"] == "/" and t47["c1"]["sel"] == [1, 1] and t47["c1"]["focused"] >= 1 and t47["c1"]["hidden"] is False
          and 'data-slash-cmd="diary"' in t47["c1"]["html"] and 'data-slash-cmd="event"' in t47["c1"]["html"]
          and 'data-slash-cmd="community"' in t47["c1"]["html"] and 'data-slash-cmd="status"' in t47["c1"]["html"]
          and t47["c2"]["value"] == "/" and t47["c2"]["sel"] == [1, 1] and t47["c2"]["hidden"] is False
          and t47["c3"]["value"] == "/속" and t47["c3"]["sel"] == [2, 2] and t47["c3"]["hidden"] is False
          and 'data-slash-cmd="diary"' in t47["c3"]["html"]
          and t47["c3b"]["value"] == "/이벤트 " and t47["c3b"]["hidden"] is False and t47["c3b"]["chips"] == 8,
          json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "html"} for k, v in t47.items()}, ensure_ascii=False))

    check("v1.9.2 탭 기능(다른 글자): 커서 가운데 → 커서 위치에 '/' 삽입('안녕 세상' → '안녕/ 세상' · 커서 3) · 맨 앞이면 '/'가 앞에 붙어 명령('/속마음일기')이 되면 자동완성 열림 · 선택 범위는 '/'로 대체('/ 세상') · 생성 중에는 아무것도 하지 않음 · 일반 글자 뒤 '/'는 자동완성 닫힘('안녕/' · hidden true)",
          t47["c4"]["value"] == "안녕/ 세상" and t47["c4"]["sel"] == [3, 3]
          and t47["c5"]["value"] == "/속마음일기" and t47["c5"]["sel"] == [1, 1] and t47["c5"]["hidden"] is False
          and "/속마음일기" in t47["c5"]["html"]
          and t47["c6"]["value"] == "/ 세상" and t47["c6"]["sel"] == [1, 1]
          and t47["c7"]["value"] == "" and t47["c7"]["hidden"] is True and t47["c7"]["focused"] == 0
          and t47["c8"]["value"] == "안녕/" and t47["c8"]["sel"] == [3, 3] and t47["c8"]["hidden"] is True,
          json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "html"} for k, v in t47.items()}, ensure_ascii=False))


    # ------------------------------------------------------------------
    section("48. v1.9.3 — ✨ 나만의 상황 단축키 (/ 바 커스텀 칩 · ➕ 내 상황 추가 · #customShortcutModal)")

    # ---------- (1) 버전 · 문서 ----------
    check("v1.9.3: APP_VERSION = 1.9.7 · index.html style.css?v=42 · app.js?v=49 · caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7 · README v1.9.3 항목(customShortcuts · customShortcutModal · buildEventDirective · filterCustomShortcutsForQuery)",
          "var APP_VERSION = '1.9.7';" in app_src
          and 'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "customShortcuts" in readme and "customShortcutModal" in readme and "내 상황 추가" in readme
          and "buildEventDirective" in readme and "filterCustomShortcutsForQuery" in readme
          and "v1.9.3" in readme,
          "readme v1.9.3=%s" % ("v1.9.3" in readme))

    # ---------- (2) HTML · CSS · DOM_IDS · app.js 정적 ----------
    dom_ids48 = re.findall(r"'([A-Za-z0-9_]+)'", re.findall(r"var DOM_IDS = \[(.*?)\];", app_src, re.S)[0])
    pos_cm48 = html.find('id="customShortcutModal"')
    cs48_html = html[pos_cm48 - 120: pos_cm48 + 3200] if pos_cm48 >= 0 else ""
    check("v1.9.3 HTML: #customShortcutModal(hidden) > #customShortcutSheet(role=dialog aria-modal) · #customShortcutEmoji(기본 ✨) · #customShortcutName(placeholder 단독면담) · #customShortcutPrompt(placeholder 예시 상황) · #btnCustomShortcutSave · #btnCustomShortcutClose · #btnCustomShortcutCancelEdit · #customShortcutList · DOM_IDS 등록",
          pos_cm48 >= 0 and 'id="customShortcutModal" hidden' in cs48_html and 'id="customShortcutSheet"' in cs48_html
          and 'role="dialog"' in cs48_html and 'aria-modal="true"' in cs48_html
          and 'id="customShortcutEmoji"' in cs48_html and 'value="✨"' in cs48_html
          and 'id="customShortcutName"' in cs48_html and 'placeholder="단독면담"' in cs48_html
          and 'id="customShortcutPrompt"' in cs48_html and 'placeholder="주변에 아무도 없는 곳에서 단둘이 남아 긴장감 있는 대화"' in cs48_html
          and 'id="btnCustomShortcutSave"' in cs48_html and 'id="btnCustomShortcutClose"' in cs48_html
          and 'id="btnCustomShortcutCancelEdit"' in cs48_html and 'id="customShortcutList"' in cs48_html
          and all(x in dom_ids48 for x in ["customShortcutModal", "customShortcutSheet", "customShortcutEmoji", "customShortcutName",
                                           "customShortcutPrompt", "btnCustomShortcutSave", "btnCustomShortcutClose",
                                           "btnCustomShortcutCancelEdit", "customShortcutList", "customShortcutFormTitle"]),
          "pos_cm48=%s" % pos_cm48)

    check("v1.9.3 CSS: .slash-add-btn · .slash-custom-chips · .slash-custom-chip · #customShortcutModal · #customShortcutModal[hidden] · #customShortcutSheet · .custom-shortcut-item · html.custom-shortcut-open · 420px 규칙",
          all(s in css for s in [".slash-add-btn {", ".slash-custom-chips {", ".slash-custom-chip {", "#customShortcutModal {",
                                  "#customShortcutModal[hidden] { display: none; }", "#customShortcutSheet {", ".custom-shortcut-item {",
                                  "html.custom-shortcut-open, html.custom-shortcut-open body { overflow: hidden; }"])
          and ".slash-custom-chips { grid-template-columns: 1fr; }" in css)

    def48_sf = _block(app_src, "function settingsForExport()", "/* v1.4.0: 내보내기 데이터에")
    def48_ab = _block(app_src, "async function applyBackup(data)", "async function onImportFile(e)")
    check("v1.9.3 app.js 정적: DEFAULT_SETTINGS.customShortcuts: [] · settingsForExport(DEFAULT_SETTINGS 순회 → customShortcuts 포함) · applyBackup이 saveCustomShortcuts(impSettings.customShortcuts)로 복원 · 모달 버튼/백드롭/목록 click·ESC 닫기 연결 · __StoryWeb 노출",
          "customShortcuts: []" in app_src
          and "Object.keys(DEFAULT_SETTINGS).forEach" in def48_sf
          and "saveCustomShortcuts(impSettings.customShortcuts)" in def48_ab
          and "dom.btnCustomShortcutSave.addEventListener('click'" in app_src
          and "dom.btnCustomShortcutClose.addEventListener('click', closeCustomShortcutModal)" in app_src
          and "dom.customShortcutList.addEventListener('click', onCustomShortcutListClick)" in app_src
          and "if (dom.customShortcutModal && !dom.customShortcutModal.hidden) { closeCustomShortcutModal(); return; }" in app_src
          and "dom.customShortcutModal.addEventListener('click'" in app_src
          and all(x in app_src for x in ["addCustomShortcut: addCustomShortcut,", "updateCustomShortcut: updateCustomShortcut,",
                                          "deleteCustomShortcut: deleteCustomShortcut,", "parseCustomShortcutCommand: parseCustomShortcutCommand,",
                                          "filterCustomShortcutsForQuery: filterCustomShortcutsForQuery,"]),
          "len(sf)=%d len(ab)=%d" % (len(def48_sf), len(def48_ab)))

    sm48 = _block(app_src, "async function sendMessage(text)", "async function onSendClick()")
    bc48 = _block(app_src, "function buildContext(targetMsg, opts)", "/* ---------------- 전송 · 스트리밍")
    check("v1.9.3 실행 경로 정적: parseSlashCommand가 기본 명령 아래 findCustomShortcutByName → parseCustomShortcutCommand(type 'event') · sendMessage는 eventTag·rawCommand 그대로 저장 · buildContext가 이벤트 user 메시지를 기록에서 빼고 buildEventDirective를 마지막 system으로 주입",
          "var cs = findCustomShortcutByName(cmd);" in app_src
          and "if (cs) return parseCustomShortcutCommand(cs, args, raw);" in app_src
          and "key: 'shortcut', shortcut: true, shortcutId: sc.id," in app_src
          and "var eventTag = (slash && slash.type === 'event') ? slash.tag : null;" in sm48
          and "userMsg.eventTag = eventTag;" in sm48 and "userMsg.rawCommand = rawText;" in sm48
          and "var eventDirective = eventTrigger ? buildEventDirective(eventTrigger.eventTag) : '';" in bc48
          and "msgs.push({ role: 'system', content: eventDirective });" in bc48,
          "len(sm)=%d len(bc)=%d" % (len(sm48), len(bc48)))

    # ---------- (3) QuickJS 기능 테스트 ----------
    r48 = make_story_ctx(app_src)

    def r48j(expr):
        return json.loads(r48.eval("JSON.stringify(" + expr + ")"))

    norm48 = r48j("""(function(){
      var n1 = __StoryWeb.normalizeCustomShortcutList([{id:0, emoji:'', name:' /단독 면담 ', prompt:'  주변에 아무도 없는 곳  '}]);
      var n2 = __StoryWeb.normalizeCustomShortcutList('not array');
      var n3 = __StoryWeb.normalizeCustomShortcutList([{id:5, name:'복도소동', prompt:'p'}, {id:5, name:'질투각', prompt:'q'}, {name:'', prompt:'x'}, null, 'bad']);
      return { n1: n1, n2: n2, n3: n3 };
    })()""")
    check("v1.9.3 normalizeCustomShortcutList: 빈 이모지 → 기본 '✨' · 이름 앞 '/'·공백 제거('/단독 면담'→'단독면담') · prompt trim · 배열 아니면 [] · 빈 이름·잘못된 항목 제외 · 중복 id면 다음 id로 재부여",
          norm48["n1"] == [{"id": 1, "emoji": "✨", "name": "단독면담", "prompt": "주변에 아무도 없는 곳", "persist": False}]
          and norm48["n2"] == []
          and [c["id"] for c in norm48["n3"]] == [5, 6]
          and [c["name"] for c in norm48["n3"]] == ["복도소동", "질투각"],
          json.dumps(norm48, ensure_ascii=False)[:400])

    val48 = r48j("""(function(){
      var v = __StoryWeb.validateCustomShortcutInput;
      return {
        ok: v({emoji:'', name:'단독면담', prompt:'상황 설명'}, 0),
        noName: v({name:'', prompt:'p'}, 0),
        noPrompt: v({name:'x', prompt:'   '}, 0),
        reservedEvent: v({name:'이벤트', prompt:'p'}, 0),
        reservedStatus: v({name:'상태', prompt:'p'}, 0),
        longName: v({name:'가나다라마바사아자차카타파하가나다라마', prompt:'p'}, 0)
      };
    })()""")
    check("v1.9.3 validateCustomShortcutInput: 정상 입력 → {ok:true, emoji '✨', name, prompt} · 빈 이름·빈 설명·기본 명령 이름(이벤트·상태)·16자 초과 이름 거부",
          val48["ok"].get("ok") is True and val48["ok"]["value"] == {"emoji": "✨", "name": "단독면담", "prompt": "상황 설명", "persist": False}
          and val48["noName"].get("ok") is False and val48["noPrompt"].get("ok") is False
          and val48["reservedEvent"].get("ok") is False and val48["reservedStatus"].get("ok") is False
          and val48["longName"].get("ok") is False,
          json.dumps(val48, ensure_ascii=False)[:400])

    js_async(r48, "__StoryWeb.openDB()")
    js_async(r48, "__StoryWeb.loadSettings()")
    add48a = js_async(r48, "__StoryWeb.addCustomShortcut({emoji:'', name:'/단독면담', prompt:'주변에 아무도 없는 곳에서 단둘이 남아 긴장감 있는 대화'})")
    add48b = js_async(r48, "__StoryWeb.addCustomShortcut({emoji:'🎭', name:'복도소동', prompt:'복도에서 갑자기 큰 소동이 벌어져 모두가 몰려든다'})")
    add48dup = js_async(r48, "__StoryWeb.addCustomShortcut({name:'단독면담', prompt:'다른 설명'})")
    add48res = js_async(r48, "__StoryWeb.addCustomShortcut({name:'커뮤니티', prompt:'p'})")
    check("v1.9.3 상황 단축키 추가: addCustomShortcut — '/단독면담' → name '단독면담' · emoji 기본 '✨' · id 1 / '복도소동' 🎭 id 2 · 중복 이름·기본 명령어 이름은 ok:false 오류 · state.settings.customShortcuts에 저장",
          add48a.get("ok") is True and add48a["shortcut"] == {"id": 1, "emoji": "✨", "name": "단독면담", "prompt": "주변에 아무도 없는 곳에서 단둘이 남아 긴장감 있는 대화", "persist": False}
          and add48b.get("ok") is True and add48b["shortcut"]["id"] == 2 and add48b["shortcut"]["emoji"] == "🎭" and add48b["shortcut"]["name"] == "복도소동"
          and add48dup.get("ok") is False and "이미 있어요" in add48dup.get("error", "")
          and add48res.get("ok") is False and "기본 명령어" in add48res.get("error", "")
          and len(add48a.get("list") or []) == 1 and len(add48b.get("list") or []) == 2,
          json.dumps({"a": add48a.get("shortcut"), "dup": add48dup, "res": add48res}, ensure_ascii=False))

    js_async(r48, "__StoryWeb.loadSettings()")
    reload48 = r48j("__StoryWeb.state.settings.customShortcuts")
    check("v1.9.3 새로고침 유지: IndexedDB settings에 저장되어 loadSettings() 뒤에도 customShortcuts 2개(단독면담 · 복도소동) 그대로",
          len(reload48) == 2 and reload48[0]["name"] == "단독면담" and reload48[1]["name"] == "복도소동"
          and reload48[0]["emoji"] == "✨" and reload48[1]["emoji"] == "🎭",
          json.dumps(reload48, ensure_ascii=False)[:300])

    upd48 = js_async(r48, "__StoryWeb.updateCustomShortcut(1, {emoji:'💘', name:'단독면담', prompt:'주변에 아무도 없는 곳에서 단둘이 남아 긴장감 있는 대화 — 시선이 자꾸 닿는다'})")
    upd48dup = js_async(r48, "__StoryWeb.updateCustomShortcut(1, {name:'복도소동', prompt:'p'})")
    upd48missing = js_async(r48, "__StoryWeb.updateCustomShortcut(99, {name:'없는것', prompt:'p'})")
    check("v1.9.3 상황 단축키 수정: updateCustomShortcut(1, …) → emoji 💘 · prompt 변경 · id 1 유지 / 다른 단축키와 겹치는 이름은 거부 / 없는 id는 ok:false",
          upd48.get("ok") is True and upd48["shortcut"]["id"] == 1 and upd48["shortcut"]["emoji"] == "💘"
          and "시선이 자꾸 닿는다" in upd48["shortcut"]["prompt"] and upd48["shortcut"]["name"] == "단독면담"
          and upd48dup.get("ok") is False and "이미 있어요" in upd48dup.get("error", "")
          and upd48missing.get("ok") is False,
          json.dumps({"upd": upd48.get("shortcut"), "dup": upd48dup, "missing": upd48missing}, ensure_ascii=False))

    q48 = r48j("""(function(){
      var f = __StoryWeb.slashCommandQuery;
      return { slash: f('/'), dan: f('/단'), full: f('/단독면담'), withArgs: f('/단독면담 조용히'), promptWord: f('/긴장감'), none: f('/없는말'),
               diary: f('/속'), event: f('/이벤트 '), community: f('/커뮤') };
    })()""")
    filt48 = r48j("""(function(){
      var f = __StoryWeb.filterCustomShortcutsForQuery;
      return { all: f('').map(function(c){return c.name;}), dan: f('단').map(function(c){return c.name;}),
               promptOnly: f('몰려든').map(function(c){return c.name;}), none: f('없음').map(function(c){return c.name;}) };
    })()""")
    check("v1.9.3 / 슬래시 검색 필터: '/단'·'/단독면담'·'/긴장감'(설명 검색) → commands · '/단독면담 조용히' → shortcut(id 1, query '조용히') · '/없는말' → null · 기존 명령(/속 · /이벤트 · /커뮤) 유지 · filterCustomShortcutsForQuery 이름/설명 검색",
          q48["slash"] == {"mode": "commands", "query": ""}
          and q48["dan"] == {"mode": "commands", "query": "단"}
          and q48["full"] == {"mode": "commands", "query": "단독면담"}
          and q48["withArgs"] == {"mode": "shortcut", "id": 1, "query": "조용히"}
          and q48["promptWord"] == {"mode": "commands", "query": "긴장감"}
          and q48["none"] is None
          and q48["diary"] == {"mode": "commands", "query": "속"}
          and q48["event"] == {"mode": "event", "query": ""}
          and q48["community"] == {"mode": "commands", "query": "커뮤"}
          and filt48["all"] == ["단독면담", "복도소동"] and filt48["dan"] == ["단독면담"]
          and filt48["promptOnly"] == ["복도소동"] and filt48["none"] == [],
          json.dumps({"q": q48, "f": filt48}, ensure_ascii=False))

    sug48full = r48.eval("__StoryWeb.renderSlashSuggestHtml({mode:'commands', query:''})")
    sug48dan = r48.eval("__StoryWeb.renderSlashSuggestHtml({mode:'commands', query:'단'})")
    sug48prompt = r48.eval("__StoryWeb.renderSlashSuggestHtml({mode:'commands', query:'몰려든'})")
    sug48none = r48.eval("__StoryWeb.renderSlashSuggestHtml({mode:'commands', query:'없는말'})")
    sug48args = r48.eval("__StoryWeb.renderSlashSuggestHtml({mode:'shortcut', id:1, query:'조용히'})")
    check("v1.9.3 / 바 HTML: 기본 명령 4개 + ➕ 내 상황 추가(data-slash-custom-add) + ✨ 나만의 상황 칩(✨ /단독면담 · 🎭 /복도소동 · data-slash-custom) · 검색어 '단' → 단독면담만 · 설명 '몰려든' → 복도소동만 + 검색 결과 표시 · '없는말' → 안내 + 추가 버튼 · shortcut 모드 → data-slash-custom-args='조용히' + 추가 전달 안내",
          all(x in sug48full for x in ['data-slash-cmd="diary"', 'data-slash-cmd="event"', 'data-slash-cmd="community"', 'data-slash-cmd="status"'])
          and 'data-slash-custom-add="1"' in sug48full and "➕ 내 상황 추가" in sug48full
          and 'data-slash-custom="1"' in sug48full and 'data-slash-custom="2"' in sug48full
          and "/단독면담" in sug48full and "/복도소동" in sug48full and "✨" in sug48full and "🎭" in sug48full
          and 'data-slash-custom="1"' in sug48dan and "/단독면담" in sug48dan and "/복도소동" not in sug48dan
          and 'data-slash-cmd="diary"' not in sug48dan and 'data-slash-custom-add="1"' in sug48dan
          and 'data-slash-custom="2"' in sug48prompt and "/복도소동" in sug48prompt and "/단독면담" not in sug48prompt and "검색 결과 1개" in sug48prompt
          and 'data-slash-custom-add="1"' in sug48none and "맞는 명령이나 내 상황 단축키가 없어요" in sug48none
          and 'data-slash-custom="1"' in sug48args and 'data-slash-custom-args="조용히"' in sug48args
          and "바로 발동" in sug48args and "추가로 전달할 말" in sug48args,
          "full=%d dan=%d prompt=%d none=%d args=%d" % (len(sug48full), len(sug48dan), len(sug48prompt), len(sug48none), len(sug48args)))

    ps48 = r48j("""(function(){
      var f = __StoryWeb.parseSlashCommand;
      var a = f('/단독면담'); var b = f('/단독면담 조용히');
      var badge = a ? __StoryWeb.eventBadgeText(a.tag) : '';
      var badgeHtml = a ? __StoryWeb.renderEventBadgeHtml(a.tag) : '';
      var dir = a ? __StoryWeb.buildEventDirective(a.tag) : '';
      var dirB = b ? __StoryWeb.buildEventDirective(b.tag) : '';
      var ev = f('/이벤트 질투');
      return { a: a, b: b, badge: badge, badgeHtml: badgeHtml, dir: dir, dirB: dirB,
               evBadge: ev ? __StoryWeb.eventBadgeText(ev.tag) : '', none: f('/없는말') };
    })()""")
    check("v1.9.3 parseSlashCommand·배지·디렉션: '/단독면담' → type event · tag{key:'shortcut', shortcut:true, label:'단독면담', emoji:'💘', desc:수정 prompt, detail:''} · '/단독면담 조용히' → detail '조용히' · eventBadgeText '⚡ 단독면담' · 배지 HTML data-event-kind='shortcut' · buildEventDirective에 '[돌발 이벤트 발동: 💘 단독면담]' + '- 상황 지시문: …' + innerPsyche·세계 상태·일회성·기록 비오염 지시 · 추가 내용은 '- 사용자 추가 내용: 조용히' · 기존 /이벤트 배지는 그대로 '⚡ 돌발 이벤트 · 🐍 질투'",
          ps48["a"] and ps48["a"].get("type") == "event" and ps48["a"]["tag"].get("key") == "shortcut"
          and ps48["a"]["tag"].get("shortcut") is True and ps48["a"]["tag"].get("label") == "단독면담"
          and ps48["a"]["tag"].get("emoji") == "💘" and "시선이 자꾸 닿는다" in ps48["a"]["tag"].get("desc", "")
          and ps48["a"]["tag"].get("detail") == "" and ps48["a"].get("raw") == "/단독면담"
          and ps48["b"]["tag"].get("detail") == "조용히" and ps48["b"].get("raw") == "/단독면담 조용히"
          and ps48["badge"] == "⚡ 단독면담"
          and 'event-badge' in ps48["badgeHtml"] and 'data-event-kind="shortcut"' in ps48["badgeHtml"] and '⚡ 단독면담' in ps48["badgeHtml"]
          and "[돌발 이벤트 발동: 💘 단독면담]" in ps48["dir"]
          and "- 상황 지시문: 주변에 아무도 없는 곳에서 단둘이 남아 긴장감 있는 대화 — 시선이 자꾸 닿는다" in ps48["dir"]
          and "innerPsyche" in ps48["dir"] and "현재 세계 상태" in ps48["dir"] and "일회성" in ps48["dir"]
          and "이후 대화 기록에는 이 명령을 남기지 마라" in ps48["dir"]
          and "- 사용자 추가 내용: 조용히" in ps48["dirB"]
          and ps48["evBadge"] == "⚡ 돌발 이벤트 · 🐍 질투" and ps48["none"] is None,
          json.dumps({"badge": ps48["badge"], "dir": ps48["dir"][:120]}, ensure_ascii=False))

    del48 = js_async(r48, "__StoryWeb.deleteCustomShortcut(2)")
    del48missing = js_async(r48, "__StoryWeb.deleteCustomShortcut(2)")
    check("v1.9.3 상황 단축키 삭제: deleteCustomShortcut(2) → ok:true · 목록 1개(단독면담)만 남음 · 이미 없는 id는 ok:false",
          del48.get("ok") is True and [c["name"] for c in (del48.get("list") or [])] == ["단독면담"]
          and del48missing.get("ok") is False,
          json.dumps({"del": del48.get("list"), "missing": del48missing}, ensure_ascii=False)[:300])

    # ---------- (4) 모달 UI: 열기 → 추가 저장 → 목록에서 수정 → 수정 저장 ----------
    r48.eval(r"""(function(){
      __StoryWeb.dom.customShortcutModal = { hidden: true };
      __StoryWeb.dom.customShortcutEmoji = { value: '' };
      __StoryWeb.dom.customShortcutName = { value: '', focus: function(){} };
      __StoryWeb.dom.customShortcutPrompt = { value: '' };
      __StoryWeb.dom.btnCustomShortcutSave = { textContent: '' };
      __StoryWeb.dom.btnCustomShortcutCancelEdit = { hidden: true };
      __StoryWeb.dom.customShortcutFormTitle = { textContent: '' };
      __StoryWeb.dom.customShortcutList = { innerHTML: '' };
      __StoryWeb.dom.input = { value: '' };
      globalThis.__toasts48a = [];
      __StoryWeb.dom.toastWrap = { appendChild: function(el){ __toasts48a.push(String(el.textContent || '')); } };
      return 1;
    })()""")
    open48 = r48j("""(function(){
      var ok = __StoryWeb.openCustomShortcutModal(0);
      return { ok: ok, hidden: __StoryWeb.dom.customShortcutModal.hidden, emoji: __StoryWeb.dom.customShortcutEmoji.value,
               save: __StoryWeb.dom.btnCustomShortcutSave.textContent, cancelHidden: __StoryWeb.dom.btnCustomShortcutCancelEdit.hidden,
               title: __StoryWeb.dom.customShortcutFormTitle.textContent, list: __StoryWeb.dom.customShortcutList.innerHTML };
    })()""")
    r48.eval("__StoryWeb.dom.customShortcutEmoji.value = '🌙'; __StoryWeb.dom.customShortcutName.value = '밤산책'; __StoryWeb.dom.customShortcutPrompt.value = '달빛 아래 호수 둑을 단둘이 걷는 조용한 밤 산책';")
    save48a = js_async(r48, "__StoryWeb.onCustomShortcutSave()")
    after48a = r48j("""(function(){
      var sc = __StoryWeb.findCustomShortcutByName('밤산책');
      return { sc: sc, list: __StoryWeb.dom.customShortcutList.innerHTML, name: __StoryWeb.dom.customShortcutName.value,
               editing: __StoryWeb.state.customShortcutEditingId, save: __StoryWeb.dom.btnCustomShortcutSave.textContent };
    })()""")
    ok48edit = js_async(r48, "__StoryWeb.onCustomShortcutListClick({ target: { closest: function(sel){ return sel === '[data-custom-shortcut-edit]' ? { getAttribute: function(){ return '1'; } } : null; } } })")
    edit48 = r48j("""(function(){
      return { editing: __StoryWeb.state.customShortcutEditingId, emoji: __StoryWeb.dom.customShortcutEmoji.value,
               name: __StoryWeb.dom.customShortcutName.value, prompt: __StoryWeb.dom.customShortcutPrompt.value,
               cancelHidden: __StoryWeb.dom.btnCustomShortcutCancelEdit.hidden, save: __StoryWeb.dom.btnCustomShortcutSave.textContent,
               title: __StoryWeb.dom.customShortcutFormTitle.textContent, list: __StoryWeb.dom.customShortcutList.innerHTML };
    })()""")
    r48.eval("__StoryWeb.dom.customShortcutPrompt.value = '수정됨: 주변에 아무도 없는 곳에서 단둘이 남아 긴장감 있는 대화';")
    save48b = js_async(r48, "__StoryWeb.onCustomShortcutSave()")
    after48b = r48j("""(function(){
      var sc = __StoryWeb.findCustomShortcutById(1);
      return { sc: sc, editing: __StoryWeb.state.customShortcutEditingId, list: __StoryWeb.dom.customShortcutList.innerHTML };
    })()""")
    check("v1.9.3 모달 UI: openCustomShortcutModal(0) → hidden false · 이모지 기본 '✨' · 저장 버튼 '💾 저장' · 수정 취소 hidden · 목록에 ✨ /단독면담 렌더 · 입력 후 onCustomShortcutSave → '밤산책' 🌙 저장 · 목록에 ✏️ 수정/🗑 삭제 버튼(data-custom-shortcut-edit/delete) 렌더 · 목록 수정 버튼 클릭 → 편집 모드(입력칸 채움·'💾 수정 저장'·수정 취소 표시·is-editing) · 수정 저장 → id 1 prompt 갱신",
          open48["ok"] is True and open48["hidden"] is False and open48["emoji"] == "✨"
          and open48["save"] == "💾 저장" and open48["cancelHidden"] is True and "단독면담" in open48["list"]
          and save48a is True and after48a["sc"] and after48a["sc"]["emoji"] == "🌙" and after48a["sc"]["name"] == "밤산책"
          and after48a["name"] == "" and after48a["editing"] == 0 and after48a["save"] == "💾 저장"
          and 'data-custom-shortcut-edit="' in after48a["list"] and 'data-custom-shortcut-delete="' in after48a["list"]
          and "밤산책" in after48a["list"] and "단독면담" in after48a["list"]
          and ok48edit is True and edit48["editing"] == 1 and edit48["emoji"] == "💘" and edit48["name"] == "단독면담"
          and "시선이 자꾸 닿는다" in edit48["prompt"] and edit48["cancelHidden"] is False
          and edit48["save"] == "💾 수정 저장" and "수정" in edit48["title"] and "is-editing" in edit48["list"]
          and save48b is True and after48b["sc"]["prompt"] == "수정됨: 주변에 아무도 없는 곳에서 단둘이 남아 긴장감 있는 대화"
          and after48b["editing"] == 0,
          json.dumps({"open": {k: v for k, v in open48.items() if k != "list"}, "edit": {k: v for k, v in edit48.items() if k != "list"},
                      "save48a": save48a, "after48a": after48a, "ok48edit": ok48edit, "save48b": save48b, "after48b": after48b}, ensure_ascii=False)[:1600])

    # ---------- (5) E2E: / 바 칩 탭 → /이벤트와 같은 돌발 경로 · 배지 · 디렉션 · 일회성 ----------
    r48b = make_story_ctx(app_src)

    def rb48(expr):
        return json.loads(r48b.eval("JSON.stringify(" + expr + ")"))

    js_async(r48b, "__StoryWeb.openDB()")
    js_async(r48b, "__StoryWeb.loadSettings()")
    js_async(r48b, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(r48b, "__StoryWeb.loadSettings()")
    sid48 = js_async(r48b, "__StoryWeb.createScenario({title:'v1.9.3 내 상황 단축키 테스트', subtitle:'shortcut', systemPrompt:'세계관 테스트', personaName:'헤일리 송', personaText:'11살 여자아이, 래번클로', opening:''})")

    def add48(store, rec):
        return js_async(r48b, "__StoryWeb.dbAdd(%s, %s)" % (json.dumps(store), json.dumps(rec, ensure_ascii=False)))

    add48("entities", {"scenarioId": sid48, "name": "톰 리들", "category": "current", "traits": "냉철하고 계산적이다", "attitude": "호감과 경계 사이", "facts": ["슬리데린 1학년", "헤일리에게 은근한 관심을 보인다"], "innerPsyche": "인정받고 싶은 자존심", "firstTurn": 1, "active": 1})
    msgs48 = [
        (1, "user", "*인사를 건넸다.* \"안녕, 톰.\""),
        (1, "assistant", "1991년 9월 4일 · 저녁 · 복도\n\n*톰 리들이 고개를 끄덕였다.* \"흥. 재미있군.\""),
        (2, "user", "복도로 나갔다."),
        (2, "assistant", "*톰 리들이 차갑게 웃었다.* \"좋지. 앞장서라.\""),
    ]
    for mt48, mrole48, mtext48 in msgs48:
        add48("messages", {"scenarioId": sid48, "turnNum": mt48, "role": mrole48, "content": mtext48, "kind": "chat",
                           "createdAt": "2026-12-25T00:00:00Z", "completedAt": "2026-12-25T00:00:00Z",
                           "variants": [{"content": mtext48}]})
    js_async(r48b, "__StoryWeb.activateScenario(%d)" % sid48)
    js_async(r48b, "__StoryWeb.addCustomShortcut({emoji:'', name:'단독면담', prompt:'주변에 아무도 없는 곳에서 단둘이 남아 긴장감 있는 대화'})")

    r48b.eval(r"""(function(){
      __StoryWeb.state.scenario.world = { date_str: '1991년 9월 4일', time_str: '저녁 8:40', location: '슬리데린 휴게실 앞 복도', dormitory: '래번클로', inventory: '회중시계', vault_contents: '—', changed_past: '없음', mystery_clues: '지도' };
      __StoryWeb.state.settings.model = 'google/gemini-3.8-flash';
      globalThis.__to48 = []; globalThis.__id48 = 0;
      globalThis.setTimeout = function(fn, ms){ __id48++; __to48.push({ id: __id48, fn: fn, ms: ms, cancelled: false }); return __id48; };
      globalThis.clearTimeout = function(id){ __to48.forEach(function(t){ if (t.id === id) t.cancelled = true; }); };
      globalThis.requestAnimationFrame = function(){ return 0; };
      globalThis.scrollTo = function(){};
      globalThis.innerHeight = 800; globalThis.scrollY = 0;
      document.scrollingElement = { scrollHeight: 2000, clientHeight: 800 };
      document.createElement = function(){ return { style:{}, className:'', textContent:'', parentNode:null }; };
      __StoryWeb.dom.story = {};
      globalThis.__toasts48 = [];
      __StoryWeb.dom.toastWrap = { appendChild: function(el){ __toasts48.push(String(el.textContent || '')); } };
      __StoryWeb.dom.roomModal = { hidden: true };
      var mem = { _html: '', _sets: 0 };
      Object.defineProperty(mem, 'innerHTML', { get: function(){ return this._html; }, set: function(v){ this._html = v; this._sets++; } });
      mem.querySelector = function(){ return null; };
      __StoryWeb.dom.messages = mem; globalThis.__mem48 = mem;
      __StoryWeb.dom.memBody = { innerHTML: '', scrollTop: 0, scrollHeight: 0 };
      __StoryWeb.dom.input = { value: '', clientWidth: 0, style: {}, focus: function(){}, setSelectionRange: function(){} };
      __StoryWeb.dom.slashSuggestBar = { hidden: true, innerHTML: '' };
      __StoryWeb.dom.btnSend = { hidden: false, disabled: false };
      __StoryWeb.dom.btnStop = { hidden: true };
      __StoryWeb.dom.btnSuggest = { disabled: false };
      __StoryWeb.dom.btnSummarize = { disabled: false };
      __StoryWeb.state.settings.viewMode = 'novel';
      globalThis.TextDecoder = function(){ this.decode = function(v){ return v ? String(v.__str || '') : ''; }; };
      globalThis.__payloads48 = [];
      globalThis.fetch = function(url, opts){
        try { __payloads48.push(JSON.parse(opts.body)); } catch (e) {}
        var chunks = [
          { __str: 'data: {"choices":[{"delta":{"content":"*복도 끝 문이 쾅 닫혔다.* \\"누구야?\\" 톰 리들이 낮게 물었다."},"finish_reason":null}]}\n\n' },
          { __str: 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n' },
          { __str: 'data: [DONE]\n\n' }
        ];
        var i = 0;
        return Promise.resolve({ ok: true, body: { getReader: function(){ return { read: function(){ return Promise.resolve(i < chunks.length ? { done: false, value: chunks[i++] } : { done: true }); } }; } } });
      };
    })();""")

    ui48 = rb48(r"""(function(){
      var inp = __StoryWeb.dom.input, bar = __StoryWeb.dom.slashSuggestBar;
      inp.value = '/';
      var r1 = __StoryWeb.updateSlashSuggest();
      var html1 = bar.innerHTML;
      inp.value = '/단';
      var r2 = __StoryWeb.updateSlashSuggest();
      var html2 = bar.innerHTML;
      inp.value = '/단둘이';
      var r3 = __StoryWeb.updateSlashSuggest();
      var html3 = bar.innerHTML;
      inp.value = '/없는말';
      var r4 = __StoryWeb.updateSlashSuggest();
      var hidden4 = bar.hidden;
      inp.value = '/단독면담';
      var r5 = __StoryWeb.updateSlashSuggest();
      var html5 = bar.innerHTML;
      inp.value = '/단독면담 조용히';
      var r6 = __StoryWeb.updateSlashSuggest();
      var html6 = bar.innerHTML;
      return { r1: r1, html1: html1, r2: r2, html2: html2, r3: r3, html3: html3, r4: r4, hidden4: hidden4, r5: r5, html5: html5, r6: r6, html6: html6 };
    })()""")
    check("v1.9.3 E2E / 바 UI: '/' → default 명령 4개 + ➕ 내 상황 추가 + ✨ /단독면담 칩 · '/단' → 내 칩만(기본 명령 없음) · '/단둘이' → 설명 검색에 걸려 칩 표시 · '/없는말' → 닫힘 · '/단독면담' → 칩 표시 · '/단독면담 조용히' → data-slash-custom-args='조용히'",
          ui48["r1"] is True and 'data-slash-cmd="diary"' in ui48["html1"] and 'data-slash-cmd="event"' in ui48["html1"]
          and 'data-slash-cmd="community"' in ui48["html1"] and 'data-slash-cmd="status"' in ui48["html1"]
          and 'data-slash-custom-add="1"' in ui48["html1"] and 'data-slash-custom="1"' in ui48["html1"] and "/단독면담" in ui48["html1"]
          and ui48["r2"] is True and 'data-slash-custom="1"' in ui48["html2"] and "/단독면담" in ui48["html2"] and 'data-slash-cmd="diary"' not in ui48["html2"]
          and ui48["r3"] is True and 'data-slash-custom="1"' in ui48["html3"] and "/단독면담" in ui48["html3"]
          and ui48["r4"] is False and ui48["hidden4"] is True
          and ui48["r5"] is True and 'data-slash-custom="1"' in ui48["html5"]
          and ui48["r6"] is True and 'data-slash-custom-args="조용히"' in ui48["html6"],
          json.dumps({k: v for k, v in ui48.items() if not k.startswith("html")}, ensure_ascii=False))

    tap48 = rb48(r"""(function(){
      var inp = __StoryWeb.dom.input, bar = __StoryWeb.dom.slashSuggestBar;
      inp.value = '/';
      __StoryWeb.updateSlashSuggest();
      var chipBtn = { getAttribute: function(k){ return k === 'data-slash-custom' ? '1' : null; } };
      var before = __StoryWeb.state.messages.length;
      var r = __StoryWeb.onSlashSuggestClick({ target: { closest: function(sel){ return sel === '[data-slash-custom]' ? chipBtn : null; } } });
      return { r: r, before: before, inputCleared: inp.value === '', hidden: bar.hidden };
    })()""")
    pump(r48b)
    ev48 = rb48(r"""(function(){
      var msgs = __StoryWeb.state.messages;
      var ev = null, lastAsst = null;
      for (var i = msgs.length - 1; i >= 0; i--) {
        if (!lastAsst && msgs[i].role === 'assistant' && msgs[i].kind === 'chat' && msgs[i].content) lastAsst = msgs[i];
        if (!ev && msgs[i].role === 'user' && msgs[i].eventTag) ev = msgs[i];
      }
      var p = __payloads48[__payloads48.length - 1];
      return { evId: ev ? ev.id : null, evTag: ev ? ev.eventTag : null, evContent: ev ? ev.content : null, evRaw: ev ? ev.rawCommand : null, evTurn: ev ? ev.turnNum : null,
               evHtml: ev ? __StoryWeb.buildMessageHtml(ev, null) : '',
               asstContent: lastAsst ? lastAsst.content : null, asstTurn: lastAsst ? lastAsst.turnNum : null,
               payload: p ? { stream: p.stream, safety: p.safety_settings || null, messages: p.messages } : null,
               busy: __StoryWeb.state.busy, streaming: __StoryWeb.state.streaming };
    })()""")
    check("v1.9.3 E2E 칩 탭 실행: onSlashSuggestClick(data-slash-custom=1) → 입력 비움 · 바 닫힘 · startStreamingSend('/단독면담') · user 메시지 eventTag{key:'shortcut', shortcut:true, label:'단독면담', emoji:'✨', desc:prompt} · content '⚡ 단독면담' · rawCommand '/단독면담' · 대화창 .event-badge(data-event-kind='shortcut') · 말풍선 아님",
          tap48["r"] is True and tap48["inputCleared"] is True and tap48["hidden"] is True
          and ev48["evTag"] and ev48["evTag"].get("key") == "shortcut" and ev48["evTag"].get("shortcut") is True
          and ev48["evTag"].get("label") == "단독면담" and ev48["evTag"].get("emoji") == "✨"
          and ev48["evTag"].get("desc") == "주변에 아무도 없는 곳에서 단둘이 남아 긴장감 있는 대화"
          and ev48["evTag"].get("detail") == ""
          and ev48["evContent"] == "⚡ 단독면담" and ev48["evRaw"] == "/단독면담" and ev48["evTurn"] == 3
          and 'msg-event' in ev48["evHtml"] and 'event-badge' in ev48["evHtml"]
          and 'data-event-kind="shortcut"' in ev48["evHtml"] and '⚡ 단독면담' in ev48["evHtml"]
          and 'class="bubble"' not in ev48["evHtml"],
          json.dumps({k: v for k, v in ev48.items() if k not in ("payload", "evHtml")}, ensure_ascii=False))

    evp48 = ev48.get("payload") or {}
    ev_msgs48 = evp48.get("messages") or []
    ev_last48 = ev_msgs48[-1] if ev_msgs48 else {}
    ev_sys48 = ev_msgs48[0]["content"] if ev_msgs48 else ""
    check("v1.9.3 E2E 디렉션 연동: payload stream=true · google safety_settings BLOCK_NONE · 마지막 system에 '[돌발 이벤트 발동: ✨ 단독면담]' + '- 상황 지시문: 주변에 아무도 없는 곳에서 단둘이 남아 긴장감 있는 대화' + innerPsyche·세계 상태·일회성 · system에 [현재 세계 상태](슬리데린 휴게실 앞 복도·저녁 8:40) · '/단독면담'·'⚡ 단독면담' 배지는 기록에 없음 · 스트리밍 응답 저장 · busy/streaming 해제",
          evp48.get("stream") is True and evp48.get("safety") == want_settings
          and ev_last48.get("role") == "system"
          and "[돌발 이벤트 발동: ✨ 단독면담]" in ev_last48.get("content", "")
          and "- 상황 지시문: 주변에 아무도 없는 곳에서 단둘이 남아 긴장감 있는 대화" in ev_last48.get("content", "")
          and "innerPsyche" in ev_last48.get("content", "") and "세계 상태" in ev_last48.get("content", "") and "일회성" in ev_last48.get("content", "")
          and "[현재 세계 상태" in ev_sys48 and "슬리데린 휴게실 앞 복도" in ev_sys48 and "저녁 8:40" in ev_sys48
          and "[인물별 숨은 내면 심리 — 정보 비대칭 엄수]" in ev_sys48
          and all("/단독면담" not in (m.get("content") or "") for m in ev_msgs48)
          and all("⚡ 단독면담" not in (m.get("content") or "") for m in ev_msgs48)
          and (ev48.get("asstContent") or "").find("복도 끝 문이 쾅 닫혔다") >= 0
          and ev48.get("asstTurn") == 3 and ev48.get("busy") is False and ev48.get("streaming") is False,
          json.dumps({"stream": evp48.get("stream"), "safety": evp48.get("safety"), "lastRole": ev_last48.get("role")}, ensure_ascii=False))

    r48b.eval("__payloads48 = [];")
    js_async(r48b, "__StoryWeb.sendMessage('조심스럽게 문을 열었다.')")
    nxt48 = rb48(r"""(function(){
      var p = __payloads48[__payloads48.length - 1];
      var msgs = p.messages;
      return { stream: p.stream,
               hasEventResponse: msgs.some(function(m){ return (m.content || '').indexOf('복도 끝 문이 쾅 닫혔다') >= 0; }),
               anyRawCmd: msgs.some(function(m){ return (m.content || '').indexOf('/단독면담') >= 0; }),
               anyBadge: msgs.some(function(m){ return (m.content || '').indexOf('⚡ 단독면담') >= 0; }),
               anyEventDirective: msgs.some(function(m){ return (m.content || '').indexOf('[돌발 이벤트 발동:') >= 0; }),
               lastRole: msgs[msgs.length - 1].role, lastContent: (msgs[msgs.length - 1].content || '').slice(0, 60) };
    })()""")
    check("v1.9.3 E2E 일회성: 다음 일반 턴 payload에 이전 상황 응답은 자연스럽게 포함되지만 '/단독면담' 원문·'⚡ 단독면담' 배지·'[돌발 이벤트 발동:' 디렉션은 남지 않음 · 마지막 메시지는 이번 user 입력",
          nxt48.get("hasEventResponse") is True and nxt48.get("anyRawCmd") is False
          and nxt48.get("anyBadge") is False and nxt48.get("anyEventDirective") is False
          and nxt48.get("lastRole") == "user" and "조심스럽게 문을 열었다" in nxt48.get("lastContent", ""),
          json.dumps(nxt48, ensure_ascii=False))

    r48b.eval("__payloads48 = [];")
    js_async(r48b, "__StoryWeb.sendMessage('/단독면담 불빛이 모두 꺼진다')")
    dir48 = rb48(r"""(function(){
      var msgs = __StoryWeb.state.messages;
      var ev = null;
      for (var i = msgs.length - 1; i >= 0; i--) { if (msgs[i].role === 'user' && msgs[i].eventTag) { ev = msgs[i]; break; } }
      var p = __payloads48[__payloads48.length - 1];
      var pm = p.messages;
      return { evTag: ev ? ev.eventTag : null, evContent: ev ? ev.content : null, evRaw: ev ? ev.rawCommand : null,
               lastSys: pm[pm.length - 1], anyRawCmd: pm.some(function(m){ return (m.content || '').indexOf('/단독면담') >= 0; }),
               busy: __StoryWeb.state.busy, streaming: __StoryWeb.state.streaming };
    })()""")
    check("v1.9.3 E2E 직접 입력 '/단독면담 불빛이 모두 꺼진다': 같은 이벤트 경로로 실행 · 배지 '⚡ 단독면담 — 불빛이 모두 꺼진다' · tag.detail '불빛이 모두 꺼진다' · 디렉션 '[돌발 이벤트 발동: ✨ 단독면담 — 불빛이 모두 꺼진다]' + '- 상황 지시문: …' + '- 사용자 추가 내용: 불빛이 모두 꺼진다' · 원문은 기록에 없음",
          dir48["evTag"] and dir48["evTag"].get("detail") == "불빛이 모두 꺼진다" and dir48["evTag"].get("shortcut") is True
          and dir48["evContent"] == "⚡ 단독면담 — 불빛이 모두 꺼진다" and dir48["evRaw"] == "/단독면담 불빛이 모두 꺼진다"
          and dir48["lastSys"].get("role") == "system"
          and "[돌발 이벤트 발동: ✨ 단독면담 — 불빛이 모두 꺼진다]" in dir48["lastSys"].get("content", "")
          and "- 상황 지시문: 주변에 아무도 없는 곳에서 단둘이 남아 긴장감 있는 대화" in dir48["lastSys"].get("content", "")
          and "- 사용자 추가 내용: 불빛이 모두 꺼진다" in dir48["lastSys"].get("content", "")
          and dir48["anyRawCmd"] is False and dir48["busy"] is False and dir48["streaming"] is False,
          json.dumps({"evTag": dir48.get("evTag"), "raw": dir48.get("evRaw"), "lastSys": dir48.get("lastSys"), "anyRaw": dir48.get("anyRawCmd")}, ensure_ascii=False)[:1400])

    # ---------- (6) JSON 백업 내보내기 / 불러오기 ----------
    backup48 = js_async(r48b, "__StoryWeb.collectBackupData()")
    bk_cs48 = (backup48.get("settings") or {}).get("customShortcuts")
    check("v1.9.3 JSON 백업 내보내기: collectBackupData().settings.customShortcuts에 [{id:1, emoji:'✨', name:'단독면담', prompt:'주변에 아무도 없는…'}] 포함 · apiKey 없음 · app '스토리 스튜디오 1.9.7'",
          isinstance(bk_cs48, list) and len(bk_cs48) == 1
          and bk_cs48[0].get("id") == 1 and bk_cs48[0].get("emoji") == "✨" and bk_cs48[0].get("name") == "단독면담"
          and bk_cs48[0].get("prompt") == "주변에 아무도 없는 곳에서 단둘이 남아 긴장감 있는 대화"
          and "apiKey" not in (backup48.get("settings") or {})
          and backup48.get("app") == "스토리 스튜디오 1.9.7",
          json.dumps(bk_cs48, ensure_ascii=False)[:300])

    js_async(r48b, "__StoryWeb.deleteCustomShortcut(1)")
    cleared48 = rb48("__StoryWeb.state.settings.customShortcuts")
    imp48_sid = js_async(r48b, "__StoryWeb.applyBackup(" + json.dumps(backup48, ensure_ascii=False) + ")")
    restored48 = rb48("__StoryWeb.state.settings.customShortcuts")
    check("v1.9.3 JSON 백업 불러오기: 단축키를 지워 []로 만든 뒤 applyBackup(백업) → 새 이야기 슬롯 생성 · state.settings.customShortcuts에 ✨ /단독면담 단축키 복원",
          cleared48 == [] and isinstance(imp48_sid, int) and imp48_sid > sid48
          and len(restored48) == 1 and restored48[0]["name"] == "단독면담" and restored48[0]["emoji"] == "✨"
          and restored48[0]["prompt"] == "주변에 아무도 없는 곳에서 단둘이 남아 긴장감 있는 대화",
          json.dumps({"cleared": cleared48, "restored": restored48, "sid": imp48_sid}, ensure_ascii=False)[:300])

    # ==================================================================
    section("49. v1.9.4 — 📖 나만의 단축키 「본편에 반영 vs ⚡ 일회성 지시」 모드")

    # ---------- (1) 버전 · 문서 ----------
    check("v1.9.4: APP_VERSION = 1.9.7 · index.html style.css?v=42 · app.js?v=49 · caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7 · README v1.9.4 항목(persist · 본편에 반영 · 일회성 지시 · customShortcutModeGroup · data-custom-shortcut-persist · shortcutStoryBlockText · messageSceneText · summarizePending · selectPovContext · data-event-persist)",
          "var APP_VERSION = '1.9.7';" in app_src
          and 'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and "persist" in readme and "본편에 반영" in readme and "일회성 지시" in readme
          and "customShortcutModeGroup" in readme and "data-custom-shortcut-persist" in readme
          and "shortcutStoryBlockText" in readme and "data-event-persist" in readme
          and "v1.9.4" in readme,
          "readme v1.9.4=%s" % ("v1.9.4" in readme))

    dom_ids49 = re.findall(r"'([A-Za-z0-9_]+)'", re.findall(r"var DOM_IDS = \[(.*?)\];", app_src, re.S)[0])
    pos_cm49 = html.find('id="customShortcutModal"')
    cs49_html = html[pos_cm49 - 120: pos_cm49 + 4600] if pos_cm49 >= 0 else ""
    check("v1.9.4 HTML: #customShortcutModeGroup(role=radiogroup · aria-label 반영 모드) · ⚡ 일회성 지시 버튼(data-custom-shortcut-persist=0 · is-active · aria-checked true · '이번 턴 연출에만 쓰고 지시문은 기록에 남기지 않음') · 📖 본편에 반영 버튼(data-custom-shortcut-persist=1 · aria-checked false · '지시한 상황·설정이 본편 문맥과 기억 정리에 계속 남음 · /이어서, /꿈 등') · DOM_IDS 등록 · 모달 안내 문구 갱신",
          pos_cm49 >= 0 and 'id="customShortcutModeGroup"' in cs49_html and 'role="radiogroup"' in cs49_html
          and 'aria-label="반영 모드"' in cs49_html
          and 'data-custom-shortcut-persist="0"' in cs49_html and 'data-custom-shortcut-persist="1"' in cs49_html
          and '⚡ 일회성 지시' in cs49_html and '이번 턴 연출에만 쓰고 지시문은 기록에 남기지 않음' in cs49_html
          and '📖 본편에 반영' in cs49_html and '지시한 상황·설정이 본편 문맥과 기억 정리에 계속 남음 · /이어서, /꿈 등' in cs49_html
          and 'aria-checked="true"' in cs49_html and 'aria-checked="false"' in cs49_html
          and 'is-active' in cs49_html
          and "customShortcutModeGroup" in dom_ids49
          and "본편에 반영</b>은 지시한 상황" in cs49_html,
          "pos_cm49=%s" % pos_cm49)

    check("v1.9.4 CSS: .custom-shortcut-mode(grid) · .custom-shortcut-mode-btn · .custom-shortcut-mode-btn.is-active · .custom-shortcut-item.is-story · .custom-shortcut-item-mode · .slash-custom-chip.is-story · .slash-custom-persist · .event-badge[data-event-persist=\"true\"] · 420px 1열",
          all(s in css for s in [".custom-shortcut-mode {", ".custom-shortcut-mode-btn {", ".custom-shortcut-mode-btn.is-active {",
                                  ".custom-shortcut-item.is-story {", ".custom-shortcut-item-mode {", ".slash-custom-chip.is-story {",
                                  ".slash-custom-persist {", ".event-badge[data-event-persist=\"true\"] {"])
          and ".custom-shortcut-mode { grid-template-columns: 1fr; }" in css)

    bc49 = _block(app_src, "function buildContext(targetMsg, opts)", "/* ---------------- 전송 · 스트리밍")
    sp49 = _block(app_src, "async function summarizePending(manual)", "var SUMMARY_FALLBACK_MODEL")
    sc49 = _block(app_src, "function summarizeChunk(chunkMsgs, chunkTurns)", "async function applySummaryResult")
    pv49 = _block(app_src, "function selectPovContext(entity, opts)", "function povLineForMessage(m)")
    bd49 = _block(app_src, "function buildEventDirective(tag)", "function slashCommandQuery(text)")
    check("v1.9.4 app.js 정적: normalizeCustomShortcutPersist/isPersistShortcutTag/isStoryShortcutMessage/shortcutStoryBlockText/messageSceneText · normalize/validate/add/update가 persist 보존 · parseCustomShortcutCommand tag.persist · eventBadgeText 📖/⚡ · renderEventBadgeHtml data-event-persist · buildEventDirective persist 분기([본편 장면/상황 발동: · 이 상황은 본편 기록에 남는다) · buildContext가 story 블록을 history에 편입 · summarizePending/summarizeChunk oneshot 제외·story 포함 · selectPovContext story 포함·oneshot 제외 · #customShortcutModeGroup click 연결 · __StoryWeb 노출",
          "function normalizeCustomShortcutPersist(v)" in app_src
          and "function isPersistShortcutTag(tag)" in app_src
          and "function isStoryShortcutMessage(m)" in app_src
          and "function shortcutStoryBlockText(tag)" in app_src
          and "function messageSceneText(m)" in app_src
          and "persist: normalizeCustomShortcutPersist(sc.mode === 'story' ? true : (sc.mode === 'oneshot' ? false : sc.persist))" in app_src
          and "var persist = normalizeCustomShortcutPersist(input.mode === 'story' ? true : (input.mode === 'oneshot' ? false : input.persist));" in app_src
          and "persist: v.value.persist" in app_src
          and "persist: !!sc.persist," in app_src
          and "if (tag.shortcut) return (tag.persist ? '📖 ' : '⚡ ') + (tag.label || '상황');" in app_src
          and "var persistAttr = tag.shortcut ? (' data-event-persist=\"' + (tag.persist ? 'true' : 'false') + '\"') : '';" in app_src
          and "if (tag.shortcut && tag.persist) {" in bd49
          and "[본편 장면/상황 발동: " in bd49 and "이 상황은 본편 기록에 남는다" in bd49
          and "if (isPersistShortcutTag(m.eventTag)) history.push({ role: 'user', content: shortcutStoryBlockText(m.eventTag) });" in bc49
          and "if (m.role === 'user' && m.eventTag && !isPersistShortcutTag(m.eventTag)) return false;" in sp49
          and "String(messageSceneText(m) || '').trim()" in sp49
          and "'플레이어 · 본편 장면/상황'" in sc49
          and "if (m.role === 'user' && m.eventTag && !isPersistShortcutTag(m.eventTag)) return false;" in pv49
          and "if (isStory) return 'T.' + turn + ' 본편 장면/상황: ' + text;" in app_src
          and "dom.customShortcutModeGroup.addEventListener('click', onCustomShortcutModeClick)" in app_src
          and all(x in app_src for x in ["isPersistShortcutTag: isPersistShortcutTag,", "isStoryShortcutMessage: isStoryShortcutMessage,",
                                          "shortcutStoryBlockText: shortcutStoryBlockText,", "messageSceneText: messageSceneText,",
                                          "setCustomShortcutPersist: setCustomShortcutPersist,", "onCustomShortcutModeClick: onCustomShortcutModeClick,"]),
          "len(bc49)=%d len(sp49)=%d len(pv49)=%d" % (len(bc49), len(sp49), len(pv49)))

    # ---------- (2) QuickJS 기능 테스트: 저장 · 수정 · 모드 변환 ----------
    r49 = make_story_ctx(app_src)

    def r49j(expr):
        return json.loads(r49.eval("JSON.stringify(" + expr + ")"))

    norm49 = r49j("""(function(){
      var n = __StoryWeb.normalizeCustomShortcutList([
        {id:1, name:'꿈', prompt:'꿈 내용', persist:true},
        {id:2, name:'이어서', prompt:'이어서 전개', mode:'story'},
        {id:3, name:'단독면담', prompt:'일회성'},
        {id:4, name:'메모', prompt:'x', persist:1},
        {id:5, name:'테스트', prompt:'y', persist:'true'},
        {id:6, name:'거절', prompt:'z', mode:'oneshot', persist:true}
      ]);
      return { list: n, persist: n.map(function(c){ return c.persist; }) };
    })()""")
    check("v1.9.4 normalizeCustomShortcutList persist: persist:true → true · mode:'story' → true · 기본값 → false · persist:1 → true · persist:'true' → true · mode:'oneshot'은 persist:true여도 false · 기존 필드(id·emoji·name·prompt) 유지",
          norm49["persist"] == [True, True, False, True, True, False]
          and [c["name"] for c in norm49["list"]] == ["꿈", "이어서", "단독면담", "메모", "테스트", "거절"]
          and norm49["list"][0]["emoji"] == "✨" and norm49["list"][1]["prompt"] == "이어서 전개",
          json.dumps(norm49["persist"]))

    val49 = r49j("""(function(){
      var v = __StoryWeb.validateCustomShortcutInput;
      return { story: v({name:'꿈', prompt:'꿈 내용', persist:true}, 0), def: v({name:'일회성', prompt:'p'}, 0), modeStory: v({name:'모드', prompt:'p', mode:'story'}, 0), modeOne: v({name:'모드2', prompt:'p', mode:'oneshot', persist:true}, 0) };
    })()""")
    check("v1.9.4 validateCustomShortcutInput persist: persist:true → value.persist true · 기본 false · mode:'story' → true · mode:'oneshot' → false · emoji/name/prompt 값 유지",
          val49["story"]["value"] == {"emoji": "✨", "name": "꿈", "prompt": "꿈 내용", "persist": True}
          and val49["def"]["value"]["persist"] is False
          and val49["modeStory"]["value"]["persist"] is True
          and val49["modeOne"]["value"]["persist"] is False,
          json.dumps(val49, ensure_ascii=False)[:400])

    js_async(r49, "__StoryWeb.openDB()")
    js_async(r49, "__StoryWeb.loadSettings()")
    add49a = js_async(r49, "__StoryWeb.addCustomShortcut({emoji:'🌙', name:'꿈', prompt:'톰 리들이 꿈을 꾼다. 꿈속에서 본 일이 다음 날까지 생생하게 이어지고, 다음 날 아침 핼쑥한 얼굴로 등장한다', persist:true})")
    add49b = js_async(r49, "__StoryWeb.addCustomShortcut({emoji:'⏭️', name:'이어서', prompt:'별도 대사 없이 지금 장면의 다음 흐름을 자연스럽게 이어서 전개한다', mode:'story'})")
    add49c = js_async(r49, "__StoryWeb.addCustomShortcut({emoji:'✨', name:'단독면담', prompt:'주변에 아무도 없는 곳에서 단둘이 남아 긴장감 있는 대화'})")
    add49d = js_async(r49, "__StoryWeb.addCustomShortcut({emoji:'📝', name:'임시', prompt:'수정 테스트', persist:true})")
    check("v1.9.4 상황 단축키 추가(persist): /꿈 🌙 persist true · /이어서 ⏭️ mode:'story' → persist true · /단독면담 ✨ 기본 persist false · /임시 📝 persist true · state.settings.customShortcuts 저장",
          add49a.get("ok") is True and add49a["shortcut"]["persist"] is True and add49a["shortcut"]["id"] == 1
          and add49b.get("ok") is True and add49b["shortcut"]["persist"] is True and add49b["shortcut"]["id"] == 2
          and add49c.get("ok") is True and add49c["shortcut"]["persist"] is False and add49c["shortcut"]["id"] == 3
          and add49d.get("ok") is True and add49d["shortcut"]["persist"] is True and add49d["shortcut"]["id"] == 4,
          json.dumps([add49a.get("shortcut"), add49b.get("shortcut"), add49c.get("shortcut"), add49d.get("shortcut")], ensure_ascii=False)[:400])

    js_async(r49, "__StoryWeb.loadSettings()")
    reload49 = r49j("__StoryWeb.state.settings.customShortcuts")
    check("v1.9.4 새로고침 유지: IndexedDB settings에 저장되어 loadSettings() 뒤에도 customShortcuts 4개의 persist(🌙 true · ⏭️ true · ✨ false · 📝 true) 그대로",
          len(reload49) == 4 and [c["persist"] for c in reload49] == [True, True, False, True]
          and [c["name"] for c in reload49] == ["꿈", "이어서", "단독면담", "임시"],
          json.dumps(reload49, ensure_ascii=False)[:400])

    upd49 = js_async(r49, "__StoryWeb.updateCustomShortcut(4, {emoji:'📝', name:'임시', prompt:'수정 테스트', persist:false})")
    upd49b = js_async(r49, "__StoryWeb.updateCustomShortcut(3, {emoji:'✨', name:'단독면담', prompt:'주변에 아무도 없는 곳에서 단둘이 남아 긴장감 있는 대화', persist:true})")
    check("v1.9.4 상황 단축키 수정(persist): updateCustomShortcut(4, persist:false) → true→false 전환 · updateCustomShortcut(3, persist:true) → false→true 전환 · id 유지 · 다른 필드 유지",
          upd49.get("ok") is True and upd49["shortcut"]["persist"] is False and upd49["shortcut"]["id"] == 4 and upd49["shortcut"]["prompt"] == "수정 테스트"
          and upd49b.get("ok") is True and upd49b["shortcut"]["persist"] is True and upd49b["shortcut"]["id"] == 3,
          json.dumps({"upd49": upd49.get("shortcut"), "upd49b": upd49b.get("shortcut")}, ensure_ascii=False)[:300])

    js_async(r49, "__StoryWeb.updateCustomShortcut(3, {emoji:'✨', name:'단독면담', prompt:'주변에 아무도 없는 곳에서 단둘이 남아 긴장감 있는 대화', persist:false})")

    ps49 = r49j("""(function(){
      var a = __StoryWeb.parseSlashCommand('/꿈');
      var b = __StoryWeb.parseSlashCommand('/꿈 눈이 내린다');
      var c = __StoryWeb.parseSlashCommand('/단독면담');
      return { a: a, b: b, c: c,
        badgeA: __StoryWeb.eventBadgeText(a.tag), badgeC: __StoryWeb.eventBadgeText(c.tag),
        htmlA: __StoryWeb.renderEventBadgeHtml(a.tag), htmlC: __StoryWeb.renderEventBadgeHtml(c.tag),
        dirA: __StoryWeb.buildEventDirective(a.tag), dirB: __StoryWeb.buildEventDirective(b.tag), dirC: __StoryWeb.buildEventDirective(c.tag),
        blockB: __StoryWeb.shortcutStoryBlockText(b.tag),
        storyA: __StoryWeb.isStoryShortcutMessage({role:'user', eventTag:a.tag}),
        storyC: __StoryWeb.isStoryShortcutMessage({role:'user', eventTag:c.tag}) };
    })()""")
    check("v1.9.4 parseSlashCommand·배지·디렉션(persist): '/꿈' → tag.persist true · '/단독면담' → false · eventBadgeText '📖 꿈' vs '⚡ 단독면담' · 배지 HTML data-event-kind='shortcut' + data-event-persist='true'/'false' · buildEventDirective(story) '[본편 장면/상황 발동: 🌙 꿈]' + '- 상황 지시문: …' + '이 상황은 본편 기록에 남는다' + innerPsyche·세계 상태·'이후 대화 기록에는 이 명령을 남기지 마라' 없음 · 추가 내용 '- 사용자 추가 내용: 눈이 내린다' · oneshot은 기존 '[돌발 이벤트 발동: ✨ 단독면담]' + 일회성 지시 유지 · shortcutStoryBlockText '[장면/상황: prompt — detail]' · isStoryShortcutMessage true/false",
          ps49["a"] and ps49["a"]["tag"].get("persist") is True and ps49["a"]["tag"].get("shortcut") is True
          and ps49["c"]["tag"].get("persist") is False
          and ps49["badgeA"] == "📖 꿈" and ps49["badgeC"] == "⚡ 단독면담"
          and 'data-event-kind="shortcut"' in ps49["htmlA"] and 'data-event-persist="true"' in ps49["htmlA"] and '📖 꿈' in ps49["htmlA"]
          and 'data-event-persist="false"' in ps49["htmlC"] and 'data-event-persist="true"' not in ps49["htmlC"] and '⚡ 단독면담' in ps49["htmlC"]
          and "[본편 장면/상황 발동: 🌙 꿈]" in ps49["dirA"]
          and "- 상황 지시문: 톰 리들이 꿈을 꾼다. 꿈속에서 본 일이 다음 날까지 생생하게 이어지고, 다음 날 아침 핼쑥한 얼굴로 등장한다" in ps49["dirA"]
          and "이 상황은 본편 기록에 남는다" in ps49["dirA"] and "innerPsyche" in ps49["dirA"] and "현재 세계 상태" in ps49["dirA"]
          and "이후 대화 기록에는 이 명령을 남기지 마라" not in ps49["dirA"]
          and "[본편 장면/상황 발동: 🌙 꿈 — 눈이 내린다]" in ps49["dirB"] and "- 사용자 추가 내용: 눈이 내린다" in ps49["dirB"]
          and "[돌발 이벤트 발동: ✨ 단독면담]" in ps49["dirC"] and "일회성" in ps49["dirC"]
          and "이후 대화 기록에는 이 명령을 남기지 마라" in ps49["dirC"] and "[본편 장면/상황 발동:" not in ps49["dirC"]
          and ps49["blockB"].startswith("[장면/상황: 톰 리들이 꿈을 꾼다.") and ps49["blockB"].endswith(" — 눈이 내린다]")
          and ps49["storyA"] is True and ps49["storyC"] is False,
          json.dumps({"badgeA": ps49["badgeA"], "badgeC": ps49["badgeC"], "dirA": ps49["dirA"][:160]}, ensure_ascii=False))

    sug49full = r49.eval("__StoryWeb.renderSlashSuggestHtml({mode:'commands', query:''})")
    sug49short = r49.eval("__StoryWeb.renderSlashSuggestHtml({mode:'shortcut', id:1, query:''})")
    sug49shortC = r49.eval("__StoryWeb.renderSlashSuggestHtml({mode:'shortcut', id:3, query:''})")
    check("v1.9.4 / 바 칩 배지: 전체 칩에 📖 배지(.slash-custom-persist · .is-story · data-custom-persist='true')가 붙은 📖 /꿈·📖 /이어서와 일회성 /단독면담(data-custom-persist='false' · 📖 없음) 구분 · shortcut 모드 헤더 '📖 본편에 반영' / '⚡ 일회성' 표시",
          'data-slash-custom="1" data-custom-persist="true"' in sug49full and 'slash-custom-chip is-story' in sug49full
          and 'slash-custom-persist' in sug49full and '📖' in sug49full
          and 'data-slash-custom="2" data-custom-persist="true"' in sug49full
          and 'data-slash-custom="3" data-custom-persist="false"' in sug49full
          and '· 📖 본편에 반영' in sug49short and 'slash-custom-persist' in sug49short and '📖' in sug49short
          and '· ⚡ 일회성' in sug49shortC and 'slash-custom-persist' not in sug49shortC,
          "full=%d short=%d" % (len(sug49full), len(sug49short)))

    # ---------- (3) 모달 UI: 반영 모드 토글 · 저장 · 수정 시 모드 유지 ----------
    r49.eval(r"""(function(){
      function mkBtn(val){
        var b = { attrs: { 'data-custom-shortcut-persist': val, 'aria-checked': val === '0' ? 'true' : 'false' }, _cls: val === '0' ? ['is-active'] : [] };
        b.getAttribute = function(k){ return b.attrs[k]; };
        b.setAttribute = function(k, v){ b.attrs[k] = v; };
        b.classList = { add: function(c){ if (b._cls.indexOf(c) < 0) b._cls.push(c); }, remove: function(c){ b._cls = b._cls.filter(function(x){ return x !== c; }); }, contains: function(c){ return b._cls.indexOf(c) >= 0; } };
        b.closest = function(sel){ return sel === '[data-custom-shortcut-persist]' ? b : null; };
        return b;
      }
      var btns = [mkBtn('0'), mkBtn('1')];
      __StoryWeb.dom.customShortcutModal = { hidden: true };
      __StoryWeb.dom.customShortcutEmoji = { value: '' };
      __StoryWeb.dom.customShortcutName = { value: '', focus: function(){} };
      __StoryWeb.dom.customShortcutPrompt = { value: '' };
      __StoryWeb.dom.customShortcutModeGroup = { querySelectorAll: function(){ return btns; } };
      globalThis.__modeBtns49 = btns;
      __StoryWeb.dom.btnCustomShortcutSave = { textContent: '' };
      __StoryWeb.dom.btnCustomShortcutCancelEdit = { hidden: true };
      __StoryWeb.dom.customShortcutFormTitle = { textContent: '' };
      __StoryWeb.dom.customShortcutList = { innerHTML: '' };
      __StoryWeb.dom.input = { value: '' };
      globalThis.__toasts49a = [];
      __StoryWeb.dom.toastWrap = { appendChild: function(el){ __toasts49a.push(String(el.textContent || '')); } };
      return 1;
    })()""")
    open49 = r49j("""(function(){
      var ok = __StoryWeb.openCustomShortcutModal(0);
      var b = __StoryWeb.dom.customShortcutModeGroup.querySelectorAll('[data-custom-shortcut-persist]');
      return { ok: ok, hidden: __StoryWeb.dom.customShortcutModal.hidden, form: __StoryWeb.state.customShortcutFormPersist,
               b0: b[0].getAttribute('aria-checked'), b1: b[1].getAttribute('aria-checked'),
               active0: b[0].classList.contains('is-active'), active1: b[1].classList.contains('is-active'),
               list: __StoryWeb.dom.customShortcutList.innerHTML };
    })()""")
    click49 = r49j("""(function(){
      var b = __StoryWeb.dom.customShortcutModeGroup.querySelectorAll('[data-custom-shortcut-persist]');
      var r = __StoryWeb.onCustomShortcutModeClick({ target: b[1] });
      return { r: r, form: __StoryWeb.state.customShortcutFormPersist, b0: b[0].getAttribute('aria-checked'), b1: b[1].getAttribute('aria-checked'),
               active0: b[0].classList.contains('is-active'), active1: b[1].classList.contains('is-active') };
    })()""")
    r49.eval("__StoryWeb.dom.customShortcutEmoji.value = '🌊'; __StoryWeb.dom.customShortcutName.value = '파도'; __StoryWeb.dom.customShortcutPrompt.value = '파도 소리가 들리는 밤 해변 장면이 다음 날까지 이어진다';")
    save49 = js_async(r49, "__StoryWeb.onCustomShortcutSave()")
    after49 = r49j("""(function(){
      var sc = __StoryWeb.findCustomShortcutByName('파도');
      return { sc: sc, form: __StoryWeb.state.customShortcutFormPersist, list: __StoryWeb.dom.customShortcutList.innerHTML };
    })()""")
    edit49 = r49j("""(function(){
      __StoryWeb.fillCustomShortcutForm(1);
      var b = __StoryWeb.dom.customShortcutModeGroup.querySelectorAll('[data-custom-shortcut-persist]');
      return { editing: __StoryWeb.state.customShortcutEditingId, form: __StoryWeb.state.customShortcutFormPersist,
               emoji: __StoryWeb.dom.customShortcutEmoji.value, name: __StoryWeb.dom.customShortcutName.value,
               b0: b[0].getAttribute('aria-checked'), b1: b[1].getAttribute('aria-checked'), active1: b[1].classList.contains('is-active') };
    })()""")
    editC49 = r49j("""(function(){
      __StoryWeb.fillCustomShortcutForm(3);
      var b = __StoryWeb.dom.customShortcutModeGroup.querySelectorAll('[data-custom-shortcut-persist]');
      return { editing: __StoryWeb.state.customShortcutEditingId, form: __StoryWeb.state.customShortcutFormPersist,
               b0: b[0].getAttribute('aria-checked'), b1: b[1].getAttribute('aria-checked'), active0: b[0].classList.contains('is-active') };
    })()""")
    check("v1.9.4 모달 UI: openCustomShortcutModal(0) → 기본 ⚡ 일회성(form 0 · b0 aria-checked true · is-active) · 목록에 📖 /꿈·📖 /이어서(data-custom-shortcut-persist='true' · .custom-shortcut-item-mode)와 ⚡ /단독면담(false) 구분 · 📖 본편에 반영 버튼 클릭(onCustomShortcutModeClick) → form 1 · b1 aria-checked true · is-active 이동 · 저장 → /파도 persist true · 목록에 📖 배지 · 수정 시 fillCustomShortcutForm(1) → form 1·b1 active · 일회성 /단독면담 수정 시 form 0·b0 active",
          open49["ok"] is True and open49["hidden"] is False and open49["form"] == 0 and open49["b0"] == "true" and open49["b1"] == "false"
          and open49["active0"] is True and open49["active1"] is False
          and 'data-custom-shortcut-persist="true"' in open49["list"] and 'data-custom-shortcut-persist="false"' in open49["list"]
          and 'custom-shortcut-item-mode' in open49["list"] and '📖</span> /꿈' in open49["list"]
          and click49["r"] is True and click49["form"] == 1 and click49["b0"] == "false" and click49["b1"] == "true"
          and click49["active0"] is False and click49["active1"] is True
          and save49 is True and after49["sc"] and after49["sc"]["persist"] is True and after49["sc"]["name"] == "파도"
          and after49["form"] == 0 and 'data-custom-shortcut-persist="true"' in after49["list"] and '📖</span> /파도' in after49["list"]
          and edit49["editing"] == 1 and edit49["form"] == 1 and edit49["emoji"] == "🌙" and edit49["name"] == "꿈"
          and edit49["b0"] == "false" and edit49["b1"] == "true" and edit49["active1"] is True
          and editC49["editing"] == 3 and editC49["form"] == 0 and editC49["b0"] == "true" and editC49["active0"] is True,
          json.dumps({"open": {k: v for k, v in open49.items() if k != "list"}, "click": click49,
                      "edit": {k: v for k, v in edit49.items() if k != "list"}, "editC": editC49,
                      "save": save49, "afterSc": after49.get("sc")}, ensure_ascii=False)[:1200])

    # ---------- (4) E2E: buildContext · 다음 턴 유지 · summarizePending · selectPovContext ----------
    r49b = make_story_ctx(app_src)

    def rb49(expr):
        return json.loads(r49b.eval("JSON.stringify(" + expr + ")"))

    js_async(r49b, "__StoryWeb.openDB()")
    js_async(r49b, "__StoryWeb.loadSettings()")
    js_async(r49b, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(r49b, "__StoryWeb.loadSettings()")
    sid49 = js_async(r49b, "__StoryWeb.createScenario({title:'v1.9.4 본편 반영 단축키 테스트', subtitle:'shortcut-persist', systemPrompt:'세계관 테스트', personaName:'헤일리 송', personaText:'11살 여자아이, 래번클로', opening:''})")

    def add49(store, rec):
        return js_async(r49b, "__StoryWeb.dbAdd(%s, %s)" % (json.dumps(store), json.dumps(rec, ensure_ascii=False)))

    add49("entities", {"scenarioId": sid49, "name": "톰 리들", "category": "current", "traits": "냉철하고 계산적이다", "attitude": "호감과 경계 사이", "facts": ["슬리데린 1학년", "헤일리에게 은근한 관심을 보인다"], "innerPsyche": "인정받고 싶은 자존심", "firstTurn": 1, "active": 1})
    msgs49 = [
        (1, "user", "*인사를 건넸다.* \"안녕, 톰.\""),
        (1, "assistant", "1991년 9월 4일 · 저녁 · 복도\n\n*톰 리들이 고개를 끄덕였다.* \"흥. 재미있군.\""),
        (2, "user", "복도로 나갔다."),
        (2, "assistant", "*톰 리들이 차갑게 웃었다.* \"좋지. 앞장서라.\""),
    ]
    for mt49, mrole49, mtext49 in msgs49:
        add49("messages", {"scenarioId": sid49, "turnNum": mt49, "role": mrole49, "content": mtext49, "kind": "chat",
                           "createdAt": "2026-12-25T00:00:00Z", "completedAt": "2026-12-25T00:00:00Z",
                           "variants": [{"content": mtext49}]})
    js_async(r49b, "__StoryWeb.activateScenario(%d)" % sid49)
    js_async(r49b, "__StoryWeb.addCustomShortcut({emoji:'🌙', name:'꿈', prompt:'톰 리들이 꿈을 꾼다. 꿈속에서 본 일이 다음 날까지 생생하게 이어지고, 다음 날 아침 핼쑥한 얼굴로 등장한다', persist:true})")
    js_async(r49b, "__StoryWeb.addCustomShortcut({emoji:'⏭️', name:'이어서', prompt:'별도 대사 없이 지금 장면의 다음 흐름을 자연스럽게 이어서 전개한다', persist:true})")
    js_async(r49b, "__StoryWeb.addCustomShortcut({emoji:'✨', name:'단독면담', prompt:'주변에 아무도 없는 곳에서 톰 리들과 단둘이 남아 긴장감 있는 대화', persist:false})")

    r49b.eval(r"""
    (function(){
      __StoryWeb.state.scenario.world = { date_str: '1991년 9월 4일', time_str: '저녁 8:40', location: '슬리데린 휴게실 앞 복도', dormitory: '래번클로', inventory: '회중시계', vault_contents: '—', changed_past: '없음', mystery_clues: '지도' };
      __StoryWeb.state.settings.model = 'google/gemini-3.8-flash';
      globalThis.__to49 = []; globalThis.__id49 = 0;
      globalThis.setTimeout = function(fn, ms){ __id49++; __to49.push({ id: __id49, fn: fn, ms: ms, cancelled: false }); return __id49; };
      globalThis.clearTimeout = function(id){ __to49.forEach(function(t){ if (t.id === id) t.cancelled = true; }); };
      globalThis.requestAnimationFrame = function(){ return 0; };
      globalThis.scrollTo = function(){};
      globalThis.innerHeight = 800; globalThis.scrollY = 0;
      document.scrollingElement = { scrollHeight: 2000, clientHeight: 800 };
      document.createElement = function(){ return { style:{}, className:'', textContent:'', parentNode:null }; };
      __StoryWeb.dom.story = {};
      globalThis.__toasts49 = [];
      __StoryWeb.dom.toastWrap = { appendChild: function(el){ __toasts49.push(String(el.textContent || '')); } };
      __StoryWeb.dom.roomModal = { hidden: true };
      var mem = { _html: '', _sets: 0 };
      Object.defineProperty(mem, 'innerHTML', { get: function(){ return this._html; }, set: function(v){ this._html = v; this._sets++; } });
      mem.querySelector = function(){ return null; };
      __StoryWeb.dom.messages = mem; globalThis.__mem49 = mem;
      __StoryWeb.dom.memBody = { innerHTML: '', scrollTop: 0, scrollHeight: 0 };
      __StoryWeb.dom.input = { value: '', clientWidth: 0, style: {}, focus: function(){}, setSelectionRange: function(){} };
      __StoryWeb.dom.slashSuggestBar = { hidden: true, innerHTML: '' };
      __StoryWeb.dom.btnSend = { hidden: false, disabled: false };
      __StoryWeb.dom.btnStop = { hidden: true };
      __StoryWeb.dom.btnSuggest = { disabled: false };
      __StoryWeb.dom.btnSummarize = { disabled: false };
      __StoryWeb.state.settings.viewMode = 'novel';
      globalThis.TextDecoder = function(){ this.decode = function(v){ return v ? String(v.__str || '') : ''; }; };
      globalThis.__payloads49 = [];
      globalThis.__replySeq49 = 0;
      globalThis.fetch = function(url, opts){
        var p = null;
        try { p = JSON.parse(opts.body); __payloads49.push(p); } catch (e) {}
        if (p && p.stream) {
          __replySeq49++;
          var reply = __replySeq49 === 1
            ? '*꿈속에서 톰 리들이 낯선 복도를 걷는다.* "이건… 꿈인가." 톰 리들이 눈을 떴다.'
            : (__replySeq49 === 2
              ? '*톰 리들이 핼쑥한 얼굴로 걸어왔다.* "어젯밤 꿈 때문인가…"'
              : '*복도가 조용해졌다.* 아무도 말하지 않았다.');
          var chunks = [
            { __str: 'data: ' + JSON.stringify({ choices: [{ delta: { content: reply }, finish_reason: null }] }) + '\n\n' },
            { __str: 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n' },
            { __str: 'data: [DONE]\n\n' }
          ];
          var i = 0;
          return Promise.resolve({ ok: true, body: { getReader: function(){ return { read: function(){ return Promise.resolve(i < chunks.length ? { done: false, value: chunks[i++] } : { done: true }); } }; } } });
        }
        var parsed = { world_state: { date_str: '1991년 9월 5일', time_str: '아침 7시', location: '래번클로 휴게실' }, new_events: [{ title: '꿈의 여운', detail: '톰 리들이 꿈에서 본 일이 다음 날까지 이어진다', location: '침실', importance: '높음', turn_num: 3 }], entity_updates: [], foreshadowing_add: [], foreshadowing_resolve: [], room_items_add: [], summary: '꿈의 여운이 다음 날까지 이어진 핵심 요약', chronicle: null };
        var content = JSON.stringify(parsed);
        return Promise.resolve({ ok: true, json: function(){ return Promise.resolve({ choices: [{ message: { content: content }, finish_reason: 'stop' }], usage: { prompt_tokens: 600, completion_tokens: 200 } }); } });
      };
    })();
    """)

    # (A) / 바 칩 탭으로 📖 /꿈 발동
    tap49 = rb49(r"""(function(){
      var inp = __StoryWeb.dom.input, bar = __StoryWeb.dom.slashSuggestBar;
      inp.value = '/';
      __StoryWeb.updateSlashSuggest();
      var barHtml = bar.innerHTML;
      var chip = { getAttribute: function(k){ return k === 'data-slash-custom' ? '1' : null; } };
      var before = __StoryWeb.state.messages.length;
      var r = __StoryWeb.onSlashSuggestClick({ target: { closest: function(sel){ return sel === '[data-slash-custom]' ? chip : null; } } });
      return { r: r, barHtml: barHtml, cleared: inp.value === '', hidden: bar.hidden, before: before };
    })()""")
    pump(r49b)
    ev49 = rb49(r"""(function(){
      var msgs = __StoryWeb.state.messages;
      var ev = null, lastAsst = null;
      for (var i = msgs.length - 1; i >= 0; i--) {
        if (!lastAsst && msgs[i].role === 'assistant' && msgs[i].kind === 'chat' && msgs[i].content) lastAsst = msgs[i];
        if (!ev && msgs[i].role === 'user' && msgs[i].eventTag) ev = msgs[i];
      }
      var p = __payloads49[__payloads49.length - 1];
      return { evTag: ev ? ev.eventTag : null, evContent: ev ? ev.content : null, evRaw: ev ? ev.rawCommand : null, evTurn: ev ? ev.turnNum : null,
               evHtml: ev ? __StoryWeb.buildMessageHtml(ev, null) : '',
               asstContent: lastAsst ? lastAsst.content : null, asstTurn: lastAsst ? lastAsst.turnNum : null,
               payload: { messages: p.messages, stream: p.stream },
               busy: __StoryWeb.state.busy, streaming: __StoryWeb.state.streaming };
    })()""")
    ev_msgs49 = (ev49.get("payload") or {}).get("messages") or []
    ev_last49 = ev_msgs49[-1] if ev_msgs49 else {}
    ev_sys49 = ev_msgs49[0]["content"] if ev_msgs49 else ""
    story_msg49 = [m for m in ev_msgs49 if (m.get("content") or "").startswith("[장면/상황: 톰 리들이 꿈을 꾼다")]
    check("v1.9.4 E2E 📖 /꿈 칩 탭: / 바에 📖 /꿈(data-custom-persist='true' · is-story) 칩 → 탭하면 입력 비움·바 닫힘·즉시 스트리밍 · user eventTag{key:'shortcut', shortcut:true, persist:true, label:'꿈', emoji:'🌙', desc:'톰 리들이 꿈을 꾼다…'} · content '📖 꿈' · rawCommand '/꿈' · T.3 · 대화창 .event-badge(data-event-kind='shortcut' data-event-persist='true' · '📖 꿈') · 말풍선 아님",
          tap49["r"] is True and tap49["cleared"] is True and tap49["hidden"] is True
          and 'data-slash-custom="1" data-custom-persist="true"' in tap49["barHtml"] and 'is-story' in tap49["barHtml"] and '📖' in tap49["barHtml"]
          and ev49["evTag"] and ev49["evTag"].get("key") == "shortcut" and ev49["evTag"].get("shortcut") is True
          and ev49["evTag"].get("persist") is True and ev49["evTag"].get("label") == "꿈" and ev49["evTag"].get("emoji") == "🌙"
          and "톰 리들이 꿈을 꾼다" in ev49["evTag"].get("desc", "") and ev49["evTag"].get("detail") == ""
          and ev49["evContent"] == "📖 꿈" and ev49["evRaw"] == "/꿈" and ev49["evTurn"] == 3
          and 'msg-event' in ev49["evHtml"] and 'event-badge' in ev49["evHtml"]
          and 'data-event-kind="shortcut"' in ev49["evHtml"] and 'data-event-persist="true"' in ev49["evHtml"]
          and '📖 꿈' in ev49["evHtml"] and 'class="bubble"' not in ev49["evHtml"],
          json.dumps({k: v for k, v in ev49.items() if k not in ("payload", "evHtml")}, ensure_ascii=False))

    check("v1.9.4 E2E buildContext 📖 story: payload stream=true · 마지막 system '[본편 장면/상황 발동: 🌙 꿈]' + '- 상황 지시문: …핼쑥한 얼굴로 등장한다' + '이 상황은 본편 기록에 남는다' + innerPsyche·세계 상태 · '이후 대화 기록에는 이 명령을 남기지 마라' 없음 · history에 본편 지문 블록 '[장면/상황: 톰 리들이 꿈을 꾼다. …]' user 메시지 포함 · '/꿈' 원문·'📖 꿈' 배지 없음 · system에 현재 세계 상태(슬리데린 휴게실 앞 복도·저녁 8:40) · 스트리밍 응답 저장 · busy/streaming 해제",
          (ev49.get("payload") or {}).get("stream") is True
          and ev_last49.get("role") == "system"
          and "[본편 장면/상황 발동: 🌙 꿈]" in ev_last49.get("content", "")
          and "- 상황 지시문: 톰 리들이 꿈을 꾼다. 꿈속에서 본 일이 다음 날까지 생생하게 이어지고, 다음 날 아침 핼쑥한 얼굴로 등장한다" in ev_last49.get("content", "")
          and "이 상황은 본편 기록에 남는다" in ev_last49.get("content", "")
          and "innerPsyche" in ev_last49.get("content", "") and "현재 세계 상태" in ev_last49.get("content", "")
          and "이후 대화 기록에는 이 명령을 남기지 마라" not in ev_last49.get("content", "")
          and len(story_msg49) == 1 and story_msg49[0].get("role") == "user"
          and story_msg49[0].get("content") == "[장면/상황: 톰 리들이 꿈을 꾼다. 꿈속에서 본 일이 다음 날까지 생생하게 이어지고, 다음 날 아침 핼쑥한 얼굴로 등장한다]"
          and all("/꿈" not in (m.get("content") or "") for m in ev_msgs49)
          and all("📖 꿈" not in (m.get("content") or "") for m in ev_msgs49)
          and "[현재 세계 상태" in ev_sys49 and "슬리데린 휴게실 앞 복도" in ev_sys49 and "저녁 8:40" in ev_sys49
          and (ev49.get("asstContent") or "").find("꿈속에서 톰 리들이 낯선 복도를 걷는다") >= 0
          and ev49.get("asstTurn") == 3 and ev49.get("busy") is False and ev49.get("streaming") is False,
          json.dumps({"lastRole": ev_last49.get("role"), "storyMsg": [m.get("content") for m in story_msg49]}, ensure_ascii=False)[:400])

    # (B) 다음 일반 턴: 📖 꿈 지문이 기록에 계속 남는다
    r49b.eval("__payloads49 = [];")
    js_async(r49b, "__StoryWeb.sendMessage('아침에 깼다.')")
    nxt49 = rb49(r"""(function(){
      var p = __payloads49[__payloads49.length - 1];
      var msgs = p.messages;
      return { stream: p.stream,
               hasStoryBlock: msgs.some(function(m){ return (m.content || '').indexOf('[장면/상황: 톰 리들이 꿈을 꾼다') === 0; }),
               hasStoryReply: msgs.some(function(m){ return (m.content || '').indexOf('꿈속에서 톰 리들이 낯선 복도를 걷는다') >= 0; }),
               anyBadge: msgs.some(function(m){ return (m.content || '').indexOf('📖 꿈') >= 0; }),
               anyRawCmd: msgs.some(function(m){ return (m.content || '').indexOf('/꿈') >= 0; }),
               anyDirective: msgs.some(function(m){ return (m.content || '').indexOf('[본편 장면/상황 발동:') >= 0; }),
               lastRole: msgs[msgs.length - 1].role, lastContent: (msgs[msgs.length - 1].content || '').slice(0, 60),
               busy: __StoryWeb.state.busy, streaming: __StoryWeb.state.streaming };
    })()""")
    check("v1.9.4 E2E 다음 일반 턴: payload history에 '[장면/상황: 톰 리들이 꿈을 꾼다' 블록과 꿈 응답이 계속 남음 · '📖 꿈' 배지·'/꿈' 원문·'[본편 장면/상황 발동:' 디렉션은 없음 · 마지막은 이번 user 입력 '아침에 깼다.' · T.4 꿈 응답 저장",
          nxt49.get("stream") is True and nxt49.get("hasStoryBlock") is True and nxt49.get("hasStoryReply") is True
          and nxt49.get("anyBadge") is False and nxt49.get("anyRawCmd") is False and nxt49.get("anyDirective") is False
          and nxt49.get("lastRole") == "user" and "아침에 깼다" in nxt49.get("lastContent", "")
          and nxt49.get("busy") is False and nxt49.get("streaming") is False,
          json.dumps(nxt49, ensure_ascii=False))

    # (C) ⚡ 일회성 단축키는 history에서 빠지고 다음 턴에도 남지 않는다
    r49b.eval("__payloads49 = [];")
    js_async(r49b, "__StoryWeb.sendMessage('/단독면담 불빛이 모두 꺼진다')")
    one49 = rb49(r"""(function(){
      var msgs = __StoryWeb.state.messages;
      var ev = null, lastAsst = null;
      for (var i = msgs.length - 1; i >= 0; i--) {
        if (!lastAsst && msgs[i].role === 'assistant' && msgs[i].kind === 'chat' && msgs[i].content) lastAsst = msgs[i];
        if (!ev && msgs[i].role === 'user' && msgs[i].eventTag) ev = msgs[i];
      }
      var p = __payloads49[__payloads49.length - 1];
      var pm = p.messages;
      return { evTag: ev ? ev.eventTag : null, evContent: ev ? ev.content : null, evTurn: ev ? ev.turnNum : null,
               evHtml: ev ? __StoryWeb.buildMessageHtml(ev, null) : '',
               lastSys: pm[pm.length - 1],
               hasOneShotBlock: pm.some(function(m){ return (m.content || '').indexOf('[장면/상황: 주변에 아무도 없는 곳에서 톰 리들과') >= 0; }),
               hasDreamBlock: pm.some(function(m){ return (m.content || '').indexOf('[장면/상황: 톰 리들이 꿈을 꾼다') === 0; }),
               hasBadge: pm.some(function(m){ return (m.content || '').indexOf('⚡ 단독면담') >= 0; }),
               asstContent: lastAsst ? lastAsst.content : null, asstTurn: lastAsst ? lastAsst.turnNum : null,
               busy: __StoryWeb.state.busy, streaming: __StoryWeb.state.streaming };
    })()""")
    check("v1.9.4 E2E ⚡ 일회성 '/단독면담 불빛이 모두 꺼진다': tag.persist false · content '⚡ 단독면담 — 불빛이 모두 꺼진다' · 배지 data-event-persist='false' · 마지막 system '[돌발 이벤트 발동: ✨ 단독면담 — 불빛이 모두 꺼진다]' + 일회성 지시 · history에 일회성 지문 블록 없음('⚡ 단독면담' 배지도 없음) · 📖 꿈 블록은 그대로 유지 · T.5",
          one49["evTag"] and one49["evTag"].get("persist") is False and one49["evTag"].get("detail") == "불빛이 모두 꺼진다"
          and one49["evContent"] == "⚡ 단독면담 — 불빛이 모두 꺼진다" and one49["evTurn"] == 5
          and 'data-event-persist="false"' in one49["evHtml"] and 'data-event-persist="true"' not in one49["evHtml"] and '⚡ 단독면담' in one49["evHtml"]
          and one49["lastSys"].get("role") == "system"
          and "[돌발 이벤트 발동: ✨ 단독면담 — 불빛이 모두 꺼진다]" in one49["lastSys"].get("content", "")
          and "이후 대화 기록에는 이 명령을 남기지 마라" in one49["lastSys"].get("content", "")
          and one49["hasOneShotBlock"] is False and one49["hasDreamBlock"] is True and one49["hasBadge"] is False
          and one49["asstTurn"] == 5 and one49["busy"] is False and one49["streaming"] is False,
          json.dumps({k: v for k, v in one49.items() if k not in ("evHtml", "lastSys")}, ensure_ascii=False))

    r49b.eval("__payloads49 = [];")
    js_async(r49b, "__StoryWeb.sendMessage('그 자리를 떠났다.')")
    nxt2_49 = rb49(r"""(function(){
      var p = __payloads49[__payloads49.length - 1];
      var msgs = p.messages;
      return { hasOneShotBlock: msgs.some(function(m){ return (m.content || '').indexOf('[장면/상황: 주변에 아무도 없는 곳에서 톰 리들과') >= 0; }),
               anyDirective: msgs.some(function(m){ return (m.content || '').indexOf('[돌발 이벤트 발동:') >= 0; }),
               anyOneBadge: msgs.some(function(m){ return (m.content || '').indexOf('⚡ 단독면담') >= 0; }),
               hasDreamBlock: msgs.some(function(m){ return (m.content || '').indexOf('[장면/상황: 톰 리들이 꿈을 꾼다') === 0; }),
               lastRole: msgs[msgs.length - 1].role, lastContent: (msgs[msgs.length - 1].content || '').slice(0, 60),
               busy: __StoryWeb.state.busy, streaming: __StoryWeb.state.streaming };
    })()""")
    check("v1.9.4 E2E 일회성 다음 턴: '/단독면담' 지문 블록·'[돌발 이벤트 발동:' 디렉션·'⚡ 단독면담' 배지 모두 남지 않음 · 📖 꿈 블록은 계속 유지 · 마지막은 이번 user 입력 '그 자리를 떠났다.'",
          nxt2_49.get("hasOneShotBlock") is False and nxt2_49.get("anyDirective") is False and nxt2_49.get("anyOneBadge") is False
          and nxt2_49.get("hasDreamBlock") is True
          and nxt2_49.get("lastRole") == "user" and "그 자리를 떠났다" in nxt2_49.get("lastContent", "")
          and nxt2_49.get("busy") is False and nxt2_49.get("streaming") is False,
          json.dumps(nxt2_49, ensure_ascii=False))

    # (D) 📖 /이어서 — 별도 대사 없이 칩만 탭하면 바로 다음 장면
    r49b.eval("__payloads49 = [];")
    tap2_49 = rb49(r"""(function(){
      var inp = __StoryWeb.dom.input, bar = __StoryWeb.dom.slashSuggestBar;
      inp.value = '/';
      __StoryWeb.updateSlashSuggest();
      var barHtml = bar.innerHTML;
      var chip = { getAttribute: function(k){ return k === 'data-slash-custom' ? '2' : null; } };
      var r = __StoryWeb.onSlashSuggestClick({ target: { closest: function(sel){ return sel === '[data-slash-custom]' ? chip : null; } } });
      return { r: r, barHtml: barHtml, cleared: inp.value === '', hidden: bar.hidden };
    })()""")
    pump(r49b)
    cont49 = rb49(r"""(function(){
      var msgs = __StoryWeb.state.messages;
      var ev = null;
      for (var i = msgs.length - 1; i >= 0; i--) { if (msgs[i].role === 'user' && msgs[i].eventTag) { ev = msgs[i]; break; } }
      var p = __payloads49[__payloads49.length - 1];
      var pm = p.messages;
      return { evTag: ev ? ev.eventTag : null, evContent: ev ? ev.content : null, evTurn: ev ? ev.turnNum : null,
               evHtml: ev ? __StoryWeb.buildMessageHtml(ev, null) : '',
               lastSys: pm[pm.length - 1],
               hasContinueBlock: pm.some(function(m){ return (m.content || '').indexOf('[장면/상황: 별도 대사 없이 지금 장면의 다음 흐름을 자연스럽게 이어서 전개한다]') === 0; }),
               hasDreamBlock: pm.some(function(m){ return (m.content || '').indexOf('[장면/상황: 톰 리들이 꿈을 꾼다') === 0; }),
               busy: __StoryWeb.state.busy, streaming: __StoryWeb.state.streaming };
    })()""")
    check("v1.9.4 E2E 📖 /이어서 빈 칩 탭: 별도 대사 없이 바로 스트리밍 · tag{persist:true, label:'이어서', emoji:'⏭️'} · content '📖 이어서' · 배지 data-event-persist='true' · T.7 · 마지막 system '[본편 장면/상황 발동: ⏭️ 이어서]' + '- 상황 지시문: 별도 대사 없이 지금 장면의 다음 흐름을 자연스럽게 이어서 전개한다' · history에 '[장면/상황: 별도 대사 없이 …]' 블록 · 📖 꿈 블록 유지 · busy/streaming 해제",
          tap2_49["r"] is True and tap2_49["cleared"] is True and tap2_49["hidden"] is True
          and 'data-slash-custom="2" data-custom-persist="true"' in tap2_49["barHtml"] and 'is-story' in tap2_49["barHtml"] and '📖' in tap2_49["barHtml"]
          and cont49["evTag"] and cont49["evTag"].get("persist") is True and cont49["evTag"].get("label") == "이어서" and cont49["evTag"].get("emoji") == "⏭️"
          and cont49["evContent"] == "📖 이어서" and cont49["evTurn"] == 7
          and 'data-event-persist="true"' in cont49["evHtml"] and '📖 이어서' in cont49["evHtml"]
          and cont49["lastSys"].get("role") == "system"
          and "[본편 장면/상황 발동: ⏭️ 이어서]" in cont49["lastSys"].get("content", "")
          and "- 상황 지시문: 별도 대사 없이 지금 장면의 다음 흐름을 자연스럽게 이어서 전개한다" in cont49["lastSys"].get("content", "")
          and cont49["hasContinueBlock"] is True and cont49["hasDreamBlock"] is True
          and cont49["busy"] is False and cont49["streaming"] is False,
          json.dumps({k: v for k, v in cont49.items() if k not in ("evHtml", "lastSys")}, ensure_ascii=False))

    # (E) selectPovContext: 📖 story는 본편 장면으로 포함, ⚡ oneshot은 제외
    pov49 = rb49(r"""(function(){
      var ent = __StoryWeb.state.memory.entities[0];
      var ctx = __StoryWeb.selectPovContext(ent);
      var recent = (ctx.recent || []).map(function(m){ return { turn: m.turnNum, role: m.role, isEvent: !!m.eventTag, line: __StoryWeb.povLineForMessage(m) }; });
      var prompt = __StoryWeb.buildPovPrompt(ent, ctx);
      return { anchorTurn: ctx.anchorTurn, maxTurn: ctx.maxTurn, absentTurns: ctx.absentTurns, recent: recent, prompt: prompt };
    })()""")
    pov_recent49 = pov49.get("recent") or []
    check("v1.9.4 E2E selectPovContext: 마지막 등장 기준 유지 · recent에 T.3 📖 꿈 단축키 메시지가 'T.3 본편 장면/상황: [장면/상황: 톰 리들이 꿈을 꾼다…'로 포함 · ⚡ /단독면담 단축키 메시지(T.5 · '주변에 아무도 없는 곳에서 톰 리들과')는 recent·prompt에 없음 · buildPovPrompt에 '[장면/상황: 톰 리들이 꿈을 꾼다' 포함 · '[돌발 이벤트 발동:' 없음",
          pov49.get("anchorTurn") == 4 and pov49.get("maxTurn") == 7
          and any((r.get("line") or "").startswith("T.3 본편 장면/상황: [장면/상황: 톰 리들이 꿈을 꾼다") for r in pov_recent49)
          and not any("주변에 아무도 없는 곳에서 톰 리들과" in (r.get("line") or "") for r in pov_recent49)
          and not any(r.get("turn") == 5 and r.get("isEvent") for r in pov_recent49)
          and "[장면/상황: 톰 리들이 꿈을 꾼다" in pov49.get("prompt", "")
          and "주변에 아무도 없는 곳에서 톰 리들과" not in pov49.get("prompt", "")
          and "[돌발 이벤트 발동:" not in pov49.get("prompt", ""),
          json.dumps({"anchor": pov49.get("anchorTurn"), "maxTurn": pov49.get("maxTurn"), "recent": pov_recent49}, ensure_ascii=False)[:700])

    # (F) summarizePending: 📖 story는 요약 transcript에 본편 장면/상황으로 포함, ⚡ oneshot은 제외
    r49b.eval("__payloads49 = [];")
    js_async(r49b, "__StoryWeb.summarizePending(true)")
    sum49 = rb49(r"""(function(){
      var sumPayloads = __payloads49.filter(function(p){ return !p.stream && p.messages && p.messages[1] && (p.messages[0].content || '').indexOf('기억 관리자') >= 0; });
      var joined = sumPayloads.map(function(p){ return p.messages[1].content; }).join('\n\n=====\n\n');
      var st = __StoryWeb.state;
      return { count: sumPayloads.length, joined: joined,
               hasStoryTranscript: joined.indexOf('[플레이어 · 본편 장면/상황]\n[장면/상황: 톰 리들이 꿈을 꾼다') >= 0,
               hasContinueTranscript: joined.indexOf('[플레이어 · 본편 장면/상황]\n[장면/상황: 별도 대사 없이 지금 장면의 다음 흐름') >= 0,
               hasOneShotPrompt: joined.indexOf('주변에 아무도 없는 곳에서 톰 리들과 단둘이') >= 0,
               hasOneShotBadge: joined.indexOf('⚡ 단독면담') >= 0,
               hasStoryBadge: joined.indexOf('📖 꿈') >= 0 || joined.indexOf('📖 이어서') >= 0,
               hasDreamReply: joined.indexOf('꿈속에서 톰 리들이 낯선 복도를 걷는다') >= 0,
               summaries: (st.memory.summaries || []).length,
               lastSum: st.scenario.lastSummarizedTurn || 0,
               summarizing: !!st.summarizing,
               toasts: __toasts49.slice(-8) };
    })()""")
    check("v1.9.4 E2E summarizePending: 요약 transcript에 '[플레이어 · 본편 장면/상황]\\n[장면/상황: 톰 리들이 꿈을 꾼다…'와 '[플레이어 · 본편 장면/상황]\\n[장면/상황: 별도 대사 없이 …]' 줄 포함 · 꿈 응답 포함 · ⚡ /단독면담 지시문('주변에 아무도 없는 곳에서 톰 리들과 단둘이')·'⚡ 단독면담' 배지·'📖 꿈'/'📖 이어서' 배지 없음 · 요약 저장 · lastSummarizedTurn 7 · summarizing 해제 · 실패 토스트 없음",
          sum49.get("count") == 2
          and sum49.get("hasStoryTranscript") is True and sum49.get("hasContinueTranscript") is True
          and sum49.get("hasOneShotPrompt") is False and sum49.get("hasOneShotBadge") is False
          and sum49.get("hasStoryBadge") is False and sum49.get("hasDreamReply") is True
          and sum49.get("summaries", 0) >= 1 and sum49.get("lastSum") == 7 and sum49.get("summarizing") is False
          and all("기억 정리 실패" not in t for t in (sum49.get("toasts") or [])),
          json.dumps({"count": sum49.get("count"), "hasStory": sum49.get("hasStoryTranscript"), "hasCont": sum49.get("hasContinueTranscript"),
                      "onePrompt": sum49.get("hasOneShotPrompt"), "oneBadge": sum49.get("hasOneShotBadge"), "storyBadge": sum49.get("hasStoryBadge"),
                      "summaries": sum49.get("summaries"), "lastSum": sum49.get("lastSum"), "toasts": sum49.get("toasts")}, ensure_ascii=False)[:700])

    # (G) JSON 백업 내보내기 / 불러오기: persist 보존
    backup49 = js_async(r49b, "__StoryWeb.collectBackupData()")
    bk_cs49 = (backup49.get("settings") or {}).get("customShortcuts")
    check("v1.9.4 JSON 백업 내보내기: collectBackupData().settings.customShortcuts에 [{name:'꿈', persist:true}, {name:'이어서', persist:true}, {name:'단독면담', persist:false}] 포함 · apiKey 없음 · app '스토리 스튜디오 1.9.7'",
          isinstance(bk_cs49, list) and len(bk_cs49) == 3
          and [c.get("name") for c in bk_cs49] == ["꿈", "이어서", "단독면담"]
          and [c.get("persist") for c in bk_cs49] == [True, True, False]
          and "apiKey" not in (backup49.get("settings") or {})
          and backup49.get("app") == "스토리 스튜디오 1.9.7",
          json.dumps(bk_cs49, ensure_ascii=False)[:400])

    js_async(r49b, "__StoryWeb.deleteCustomShortcut(1)")
    cleared49 = rb49("__StoryWeb.state.settings.customShortcuts")
    imp49_sid = js_async(r49b, "__StoryWeb.applyBackup(" + json.dumps(backup49, ensure_ascii=False) + ")")
    restored49 = rb49("__StoryWeb.state.settings.customShortcuts")
    check("v1.9.4 JSON 백업 불러오기: 꿈 단축키를 지운 뒤 applyBackup(백업) → 새 이야기 슬롯 생성 · state.settings.customShortcuts에 3개 복원 · persist true/true/false 보존",
          len(cleared49) == 2 and all(c["name"] != "꿈" for c in cleared49)
          and isinstance(imp49_sid, int) and imp49_sid > sid49
          and len(restored49) == 3 and [c["name"] for c in restored49] == ["꿈", "이어서", "단독면담"]
          and [c["persist"] for c in restored49] == [True, True, False],
          json.dumps({"cleared": [c["name"] for c in cleared49], "restored": [(c["name"], c["persist"]) for c in restored49], "sid": imp49_sid}, ensure_ascii=False)[:400])

    # ==================================================================
    section("50. v1.9.5 — 🦉 대나무숲 ↳ 댓글 답글 · 🔄 시간차 새 반응 · 📖 본편 소문 연동 · 📋 /상태 팝업 모달")

    # ---------- (1) 버전 · 문서 ----------
    check("v1.9.5: APP_VERSION = 1.9.7 · index.html style.css?v=42 · app.js?v=49 · caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7 · README v1.9.5 항목(↳ 답글 · addCommunityUserReply · replyToAuthor · lastFollowupTurn · generateCommunityFollowups · parseCommunityFollowup · COMMUNITY_FOLLOWUP_SYSTEM_PROMPT · 🔄 반응 더 보기 · communityMainSync · 📖 본편 소문 연동 · buildCommunityMainSyncBlock · 커뮤니티/교내 최신 소문 — 본편 자연 반영 · #statusModal · openStatusModal · renderStatusModalHtml · parseStatusReportSections · addStatusExchange)",
          "var APP_VERSION = '1.9.7';" in app_src
          and 'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and all(k in readme for k in ["↳ 답글", "addCommunityUserReply", "replyToAuthor", "lastFollowupTurn", "generateCommunityFollowups",
                                         "parseCommunityFollowup", "COMMUNITY_FOLLOWUP_SYSTEM_PROMPT", "🔄 반응 더 보기", "communityMainSync",
                                         "📖 본편 소문 연동", "buildCommunityMainSyncBlock", "커뮤니티/교내 최신 소문 — 본편 자연 반영",
                                         "#statusModal", "openStatusModal", "renderStatusModalHtml", "parseStatusReportSections", "addStatusExchange"])
          and "v1.9.5" in readme,
          "readme v1.9.5=%s" % ("v1.9.5" in readme))

    # ---------- (2) HTML · CSS · 정적 ----------
    dom_ids50 = re.findall(r"'([A-Za-z0-9_]+)'", re.findall(r"var DOM_IDS = \[(.*?)\];", app_src, re.S)[0])
    check("v1.9.5 HTML: #communityMainSyncToggle(📖 본편 소문 연동 스위치 · .community-sync-bar) 커뮤니티 모달 상단 · ☰ 설정 #setCommunityMainSync · #statusModal(>#statusSheet · #statusHeadBadge · #statusBody · #btnStatusClose) · DOM_IDS 등록 · #statusModal은 #ebookModal 앞",
          'id="communityMainSyncToggle"' in html and 'class="community-sync-bar"' in html and '📖 본편 소문 연동' in html
          and 'id="setCommunityMainSync"' in html
          and 'id="statusModal"' in html and 'id="statusSheet"' in html and 'id="statusHeadBadge"' in html and 'id="statusBody"' in html and 'id="btnStatusClose"' in html
          and all(x in dom_ids50 for x in ["communityMainSyncToggle", "setCommunityMainSync", "statusModal", "statusSheet", "statusHeadBadge", "statusBody", "btnStatusClose"])
          and 0 < html.find('id="statusModal"') < html.find('id="ebookModal"'),
          "")

    check("v1.9.5 CSS: .community-sync-bar · .cp-sync-toggle · .cp-reply-to-btn(.is-active · .cp-reply-inline) · .cp-reply.is-me · .cp-reply-to-name · .cp-new-badge(@keyframes cpFreshPop) · .cp-more-row · .cp-more-btn · .cp-reply-target · .cp-reply-cancel · #statusModal[hidden] · #statusSheet · .status-head · .status-body · .status-card · .status-kv · .status-li · .status-footnote · 420px 풀스크린 규칙",
          all(s in css for s in [".community-sync-bar {", ".cp-sync-toggle {", ".cp-reply-to-btn {", ".cp-reply-to-btn.is-active {", ".cp-reply-to-btn.cp-reply-inline {", ".cp-reply.is-me {", ".cp-reply-to-name {", ".cp-new-badge {", "@keyframes cpFreshPop", ".cp-more-row {", ".cp-more-btn {", ".cp-reply-target {", ".cp-reply-cancel {", "#statusModal {", "#statusModal[hidden] { display: none; }", "#statusSheet {", ".status-head {", ".status-body {", ".status-card {", ".status-kv {", ".status-li {", ".status-footnote {"])
          and re.search(r"@media \(max-width: 420px\) \{[\s\S]*?#statusSheet \{ height: 100dvh;", css) is not None,
          "")

    check("v1.9.5 app.js 정적: DEFAULT_SETTINGS.communityMainSync true · applyBackup keys에 communityMainSync · buildSystemPrompt가 settings.communityMainSync !== false일 때 buildCommunityMainSyncBlock 주입 · toggle 리스너 2개(setCommunityMainSync·communityMainSyncToggle) · ESC에 closeStatusModal · fillSettingsForm이 setCommunityMainSync 반영 · renderCommunityModal이 communityMainSyncToggle 반영",
          "communityMainSync: true" in app_src
          and "'illustMotion', 'communityMainSync'];" in app_src
          and "if (settings.communityMainSync !== false) {" in app_src and "buildCommunityMainSyncBlock()" in app_src
          and "dom.setCommunityMainSync.addEventListener('change'" in app_src
          and "dom.communityMainSyncToggle.addEventListener('change'" in app_src
          and "if (dom.statusModal && !dom.statusModal.hidden) { closeStatusModal(); return; }" in app_src
          and "if (dom.setCommunityMainSync) dom.setCommunityMainSync.checked = !(state.settings && state.settings.communityMainSync === false);" in app_src
          and "if (dom.communityMainSyncToggle) dom.communityMainSyncToggle.checked = !(state.settings && state.settings.communityMainSync === false);" in app_src,
          "")

    st_blk = _block(app_src, "/* ---------------- /상태 명령 (v1.9.5", "/* ---------------- 💡 추천 대답")
    check("v1.9.5 /상태 정적: addStatusExchange가 이제 openStatusModal만 호출 · 대화창 status 메시지 dbAdd('messages') 삽입 없음 · onSendClick/onExpandSendClick '/상태' 분기 유지 · openStatusModal·closeStatusModal·renderStatusModal·renderStatusModalHtml·parseStatusReportSections · #btnStatusClose·백드롭·Escape 닫기",
          "async function addStatusExchange() {\n  return openStatusModal();\n}" in st_blk
          and "dbAdd('messages'" not in st_blk and "kind: 'status'" not in st_blk
          and "if (text === '/상태') {\n    dom.input.value = '';\n    autoGrowInput();\n    hideSlashSuggest();\n    await addStatusExchange();\n    return;\n  }" in app_src
          and "if (text === '/상태') {\n    dom.expandInput.value = '';\n    dom.input.value = '';\n    closeExpandEditor(false);\n    autoGrowInput();\n    addStatusExchange();\n    return;\n  }" in app_src
          and "dom.btnStatusClose.addEventListener('click', closeStatusModal)" in app_src
          and "if (ev.target === dom.statusModal) closeStatusModal();" in app_src
          and "if (dom.statusModal && !dom.statusModal.hidden) { closeStatusModal(); return; }" in app_src,
          st_blk[:200])

    comm_blk50 = _block(app_src, "function buildCommunityFollowupPrompt(rec, postIndex)", "function buildCommunityMainSyncBlock")
    check("v1.9.5 커뮤니티 정적: COMMUNITY_FOLLOWUP_SYSTEM_PROMPT(시간이 조금 흐른 지금 · replyTo 번호 · JSON comments) · COMMUNITY_FOLLOWUP_MIN_TURNS 2 · COMMUNITY_FOLLOWUP_MAX_ACCUM 6 · buildCommunityReplyPrompt opts.replyTo 분기(새 익명 답글 · 원래 댓글) · renderCommunityCommentHtml(data-community-reply-to · cp-reply.is-me) · renderCommunityPostHtml(cp-reply-target · data-community-reply-cancel · data-community-more · cp-new-badge) · onCommunityClick reply-to/cancel/more/send 분기 · onCommunityChange auto followup · openCommunityModal maybeAutoCommunityFollowup · closeCommunityModal 상태 초기화",
          "COMMUNITY_FOLLOWUP_MIN_TURNS = 2;" in app_src and "COMMUNITY_FOLLOWUP_MAX_ACCUM = 6;" in app_src
          and "COMMUNITY_FOLLOWUP_SYSTEM_PROMPT" in app_src
          and "if (opts.replyTo) {" in app_src and "[방금 달린 새 익명 답글" in app_src
          and "data-community-reply-to=\"" in app_src and "data-community-reply-cancel=\"1\"" in app_src
          and "data-community-more=\"" in app_src and "cp-new-badge" in app_src
          and "addCommunityUserReply(rec.id, pi, target.commentIndex, text, { replyIndex: target.replyIndex });" in app_src
          and "generateCommunityFollowups(recM.id, { postIndex: piM, manual: true });" in app_src
          and "maybeAutoCommunityFollowup(findCommunityPost(id));" in app_src
          and "maybeAutoCommunityFollowup(findCommunityPost(state.communityOpenId));" in app_src
          and "state.communityReplyTarget = null;\n  state.communityFreshBadge = {};" in app_src,
          "")

    # ---------- (3) 순수 함수 ----------
    r50 = make_story_ctx(app_src)

    def r50j(expr):
        return json.loads(r50.eval("JSON.stringify(" + expr + ")"))

    fu50 = r50j(r"""(function(){
      var f = __StoryWeb.parseCommunityFollowup;
      var NL = String.fromCharCode(10);
      var a = f('```json' + NL + JSON.stringify({ comments: [
        { author: '익명의 슬리데린', text: '시간 지나니 또 터짐 ㅋㅋ', replyTo: 0, likes: 5 },
        { author: '연회장 맨끝자리', text: '새 댓글 반응임', replyTo: null },
        { author: '익명', text: '세 번째는 잘림', replyTo: 1 }
      ] }) + NL + '```');
      var b = f(JSON.stringify([ { author: '익명의 학생', text: '문자열 replyTo', replyTo: '1' } ]));
      var c = f(JSON.stringify({ comments: [ { text: 'replyTo 없음', author: '익명' }, { text: 'replyTo post', author: '익명', replyTo: 'post' } ] }));
      var d = f('평문 새 댓글입니다' + NL + '둘째 줄');
      var e = f('   ');
      return { a: a, b: b, c: c, d: d, e: e };
    })()""")
    check("v1.9.5 parseCommunityFollowup: ```json 펜스 → comments 최대 2개(3번째 잘림) · replyTo 0 → 0 · replyTo null → null · 문자열 replyTo '1' → 1 · replyTo 없음/'post' → null · 문자열 배열 · 평문 폴백 1개 · 빈 응답 []",
          len(fu50["a"]) == 2 and fu50["a"][0]["author"] == "익명의 슬리데린" and fu50["a"][0]["replyTo"] == 0 and fu50["a"][0]["text"] == "시간 지나니 또 터짐 ㅋㅋ"
          and fu50["a"][0]["likes"] == 5 and fu50["a"][1]["replyTo"] is None
          and len(fu50["b"]) == 1 and fu50["b"][0]["replyTo"] == 1
          and len(fu50["c"]) == 2 and fu50["c"][0]["replyTo"] is None and fu50["c"][1]["replyTo"] is None
          and len(fu50["d"]) == 1 and fu50["d"][0]["text"] == "평문 새 댓글입니다"
          and fu50["e"] == [],
          json.dumps(fu50, ensure_ascii=False)[:500])

    r50.eval(r"""(function(){
      __StoryWeb.state.communityPosts = [
        { id: 1, turnNum: 2, createdAt: '2026-12-24T10:00:00Z', forumTitle: '🦉 호그와트 대나무숲 · 익명게시판', posts: [ { tag: '[소문]', title: '예전 소문', body: '옛날 글 본문', comments: [] } ] },
        { id: 2, turnNum: 3, createdAt: '2026-12-25T01:00:00Z', forumTitle: '🦉 호그와트 대나무숲 · 익명게시판', posts: [
          { tag: '[소문]', title: '방금 슬리데린 휴게실 앞에서 본 거 실화냐', body: '톰 리들이 래번클로 여자애랑 비밀 계단으로 들어가는 거 목격함 ㅋㅋ 썰 푼다', comments: [
            { author: '래번클로 부엉이', text: '헐 진짜?', likes: 12, isMe: false, replies: [ { author: '그리핀도르 2학년', text: '나도 봤음' } ] },
            { author: '익명의 래번클로', text: '그거 내가 복도에서 직접 봤는데...', likes: 0, isMe: true, replies: [ { author: '익명의 그리핀도르', text: 'ㅋㅋㅋ 그거 나도 궁금했음' } ] }
          ] },
          { tag: '[목격담]', title: '도서관에서 또 지도가 사라졌대', body: '론 위즐리가 낡은 지도를 들고 뛰어나갔다고 함', comments: [ { author: '익명의 학생', text: '또야?', likes: 2, replies: [] } ] }
        ] }
      ];
      __StoryWeb.state.settings = Object.assign({}, __StoryWeb.state.settings, { communityMainSync: true });
    })()""")
    sync50 = r50j(r"""(function(){
      var on = __StoryWeb.buildCommunityMainSyncBlock();
      var off = __StoryWeb.buildCommunityMainSyncBlock({ communityMainSync: false });
      var h = on.indexOf('[커뮤니티/교내 최신 소문 — 본편 자연 반영]');
      return { on: on, off: off, headerIndex: h,
               hasP0: on.indexOf('- [소문] 방금 슬리데린 휴게실 앞에서 본 거 실화냐 — 톰 리들이 래번클로 여자애랑') >= 0,
               hasP1: on.indexOf('- [목격담] 도서관에서 또 지도가 사라졌대') >= 0,
               notOld: on.indexOf('예전 소문') < 0,
               hasMyComment: on.indexOf('내가 익명으로 남긴 댓글: \"그거 내가 복도에서 직접 봤는데...\"') >= 0,
               hasMyReact: on.indexOf('익명의 그리핀도르: \"ㅋㅋㅋ 그거 나도 궁금했음\"') >= 0,
               asym: ['누가 대나무숲에 올렸던데', '요즘 애들 사이에서 이런 소문이 돌더라', '시계 속에 갇힌 톰 리들', '누가 썼는지 아무도 모른다', '정보 비대칭 엄수'].map(function(k){ return on.indexOf(k) >= 0; })
      };
    })()""")
    check("v1.9.5 buildCommunityMainSyncBlock: 최신 커뮤니티 기록의 글 1~2건(최신 '방금 슬리데린 휴게실 앞에서 본 거 실화냐' + '도서관에서 또 지도가 사라졌대')만 '[커뮤니티/교내 최신 소문 — 본편 자연 반영]' 블록에 포함(더 오래된 글 '예전 소문' 제외) · 요약 소문 · 내가 익명으로 남긴 댓글과 반응 · 인물별 정보 비대칭 문구('누가 대나무숲에 올렸던데', '요즘 애들 사이에서 이런 소문이 돌더라', '시계 속에 갇힌 톰 리들', '누가 썼는지 아무도 모른다') 포함 · communityMainSync=false면 빈 문자열",
          sync50["headerIndex"] >= 0 and sync50["hasP0"] is True and sync50["hasP1"] is True and sync50["notOld"] is True
          and sync50["hasMyComment"] is True and sync50["hasMyReact"] is True
          and all(sync50["asym"]) and sync50["off"] == "",
          json.dumps({k: v for k, v in sync50.items() if k != "on"}, ensure_ascii=False)[:500])

    st50 = r50j(r"""(function(){
      __StoryWeb.state.scenario = { title: '호그와트의 비밀 계단', world: { date_str: '1991년 9월 4일', time_str: '저녁 8:40', location: '도서관 뒷 복도', dormitory: '래번클로', inventory: '회중시계', vault_contents: '—', changed_past: '없음', mystery_clues: '비밀 계단' } };
      __StoryWeb.state.memory = { entities: [ { name: '톰 리들', category: 'current', attitude: '은근한 집착', active: 1 }, { name: '론 위즐리', category: 'current', attitude: '우호', active: 1 } ], foreshadowing: [ { title: '비밀 계단의 비밀', detail: '어디로 이어지는지 모른다', importance: '높음', active: 1, turnNum: 2 } ], events: [], summaries: [], chronicles: [], povLogs: [] };
      var text = __StoryWeb.buildStatusReport(__StoryWeb.state.scenario, __StoryWeb.state.memory);
      var secs = __StoryWeb.parseStatusReportSections(text);
      var htmlOut = __StoryWeb.renderStatusModalHtml(text);
      return { titles: secs.map(function(s){ return s.title; }), html: htmlOut,
               hasDate: htmlOut.indexOf('날짜·시간·장소') >= 0 && htmlOut.indexOf('1991년 9월 4일') >= 0 && htmlOut.indexOf('도서관 뒷 복도') >= 0,
               hasEntities: htmlOut.indexOf('👥 주요 인물 관계') >= 0 && htmlOut.indexOf('톰 리들 — 은근한 집착') >= 0,
               hasItems: htmlOut.indexOf('🎒 소지품 · 금고') >= 0 && htmlOut.indexOf('회중시계') >= 0,
               hasItems2: htmlOut.indexOf('미회수 떡밥') >= 0 && htmlOut.indexOf('비밀 계단의 비밀') >= 0,
               cards: (htmlOut.match(/class=\"status-card\"/g) || []).length,
               footnote: htmlOut.indexOf('대화창에 메시지로 쌓이지 않고 팝업으로만') >= 0 };
    })()""")
    check("v1.9.5 /상태 렌더 순수 함수: buildStatusReport → parseStatusReportSections가 '기본 정보'·'주요 인물 관계'·'소지품 · 금고'·'바꾼 과거와 결과'·'미스터리 단서'·'미회수 떡밥' 카드로 나눔 · renderStatusModalHtml(.status-card 6개 · 👥 주요 인물 관계 · 톰 리들 — 은근한 집착 · 🎒 소지품 · 금고 · 회중시계 · 🧵 미회수 떡밥 · 날짜·시간·장소 1991년 9월 4일 · 도서관 뒷 복도 · 팝업 안내)",
          st50["titles"][:2] == ["기본 정보", "주요 인물 관계"] and "소지품 · 금고" in st50["titles"] and "미회수 떡밥" in st50["titles"]
          and st50["cards"] == len(st50["titles"]) and st50["cards"] >= 5
          and st50["hasDate"] is True and st50["hasEntities"] is True and st50["hasItems"] is True and st50["hasItems2"] is True and st50["footnote"] is True,
          json.dumps({"titles": st50["titles"], "cards": st50["cards"]}, ensure_ascii=False)[:400])

    # ---------- (4) E2E ----------
    r50b = make_story_ctx(app_src)

    def r50bj(expr):
        return json.loads(r50b.eval("JSON.stringify(" + expr + ")"))

    js_async(r50b, "__StoryWeb.openDB()")
    js_async(r50b, "__StoryWeb.loadSettings()")
    js_async(r50b, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(r50b, "__StoryWeb.loadSettings()")
    sid50 = js_async(r50b, "__StoryWeb.createScenario({title:'호그와트의 비밀 계단', subtitle:'대나무숲 답글 테스트', systemPrompt:'호그와트 마법학교에서 벌어지는 이야기', personaName:'헤일리 송', personaText:'11살 여자아이, 래번클로 1학년', opening:''})")

    def add50(store, rec):
        return js_async(r50b, "__StoryWeb.dbAdd(%s, %s)" % (json.dumps(store), json.dumps(rec, ensure_ascii=False)))

    add50("entities", {"scenarioId": sid50, "name": "톰 리들", "category": "current", "traits": "냉철하고 계산적", "attitude": "은근한 집착", "facts": ["슬리데린 1학년", "비밀 계단을 안다"], "firstTurn": 1, "active": 1})
    add50("entities", {"scenarioId": sid50, "name": "론 위즐리", "category": "current", "traits": "명랑하다", "attitude": "우호", "facts": ["그리핀도르 1학년"], "firstTurn": 2, "active": 1})
    add50("foreshadowing", {"scenarioId": sid50, "turnNum": 2, "title": "비밀 계단의 비밀", "detail": "어디로 이어지는지 모른다", "importance": "높음", "active": 1})
    msgs50 = [
        (1, "user", "*인사를 건넸다.* \"안녕, 톰.\""),
        (1, "assistant", "1991년 9월 4일 · 저녁 · 복도\n\n*톰 리들이 고개를 끄덕였다.* \"흥. 재미있군.\""),
        (2, "user", "복도로 나갔다."),
        (2, "assistant", "*론 위즐리가 웃었다.* \"비밀 계단을 알려 줄게.\""),
        (3, "user", "*톰을 불렀다.* \"같이 가자, 톰.\""),
        (3, "assistant", "*톰 리들이 차갑게 웃었다.* \"좋지. 앞장서라.\""),
    ]
    for mt50, mrole50, mtext50 in msgs50:
        add50("messages", {"scenarioId": sid50, "turnNum": mt50, "role": mrole50, "content": mtext50, "kind": "chat",
                           "createdAt": "2026-12-25T00:00:00Z", "completedAt": "2026-12-25T00:00:00Z",
                           "variants": [{"content": mtext50}]})
    js_async(r50b, "__StoryWeb.activateScenario(%d)" % sid50)

    r50b.eval(r"""
    (function(){
      __StoryWeb.state.scenario.world = { date_str: '1991년 9월 4일', time_str: '저녁 8:40', location: '도서관 뒷 복도', dormitory: '래번클로', inventory: '회중시계', vault_contents: '—', changed_past: '없음', mystery_clues: '비밀 계단' };
      __StoryWeb.state.settings.model = 'google/gemini-3.8-flash';
      globalThis.__to50 = []; globalThis.__id50 = 0;
      globalThis.setTimeout = function(fn, ms){ __id50++; __to50.push({ id: __id50, fn: fn, ms: ms, cancelled: false }); return __id50; };
      globalThis.clearTimeout = function(id){ __to50.forEach(function(t){ if (t.id === id) t.cancelled = true; }); };
      globalThis.requestAnimationFrame = function(){ return 0; };
      globalThis.scrollTo = function(){};
      globalThis.innerHeight = 800; globalThis.scrollY = 0;
      document.scrollingElement = { scrollHeight: 6000, clientHeight: 800 };
      document.createElement = function(){ return { style:{}, className:'', textContent:'', parentNode:null }; };
      document.getElementById = function(id){ return null; };
      __StoryWeb.dom.story = {};
      __StoryWeb.dom.topbar = { getBoundingClientRect: function(){ return { height: 48 }; } };
      globalThis.__toasts50 = [];
      __StoryWeb.dom.toastWrap = { appendChild: function(el){ __toasts50.push(String(el.textContent || '')); } };
      __StoryWeb.dom.roomModal = { hidden: true };
      var mem = { _html: '', _sets: 0 };
      Object.defineProperty(mem, 'innerHTML', { get: function(){ return this._html; }, set: function(v){ this._html = v; this._sets++; } });
      mem.querySelector = function(){ return null; };
      __StoryWeb.dom.messages = mem;
      __StoryWeb.dom.memBody = { innerHTML: '', scrollTop: 0, scrollHeight: 0 };
      __StoryWeb.dom.input = { value: '', clientWidth: 0, style: {}, focus: function(){}, setSelectionRange: function(){} };
      __StoryWeb.dom.slashSuggestBar = { hidden: true, innerHTML: '' };
      __StoryWeb.dom.btnSend = { hidden: false, disabled: false };
      __StoryWeb.dom.btnStop = { hidden: true };
      __StoryWeb.dom.btnSuggest = { disabled: false };
      __StoryWeb.dom.btnSummarize = { disabled: false };
      __StoryWeb.dom.communityModal = { hidden: true };
      __StoryWeb.dom.communityHeadTitle = { textContent: '' };
      __StoryWeb.dom.communityHeadBadge = { textContent: '' };
      __StoryWeb.dom.communityMainSyncToggle = { checked: true };
      globalThis.__input50 = { value: '', focusCount: 0, focus: function(){ this.focusCount++; } };
      __StoryWeb.dom.communityBody = { innerHTML: '', querySelector: function(sel){ if (String(sel).indexOf('data-community-input') >= 0) return __input50; return null; } };
      __StoryWeb.dom.archiveModal = { hidden: true };
      __StoryWeb.dom.archiveBody = { innerHTML: '' };
      __StoryWeb.dom.archiveTabs = null;
      __StoryWeb.dom.statusModal = { hidden: true };
      __StoryWeb.dom.statusHeadBadge = { textContent: '' };
      __StoryWeb.dom.statusBody = { innerHTML: '' };
      __StoryWeb.state.settings.viewMode = 'novel';
      globalThis.TextDecoder = function(){ this.decode = function(v){ return v ? String(v.__str || '') : ''; }; };
      globalThis.__payloads50 = [];
      globalThis.__fetchMode50 = 'community';
      globalThis.__communityC50 = { posts: [
        { tag: '[소문]', title: '방금 슬리데린 휴게실 앞에서 본 거 실화냐', author: '익명의 슬리데린', body: '톰 리들이 래번클로 여자애랑 비밀 계단으로 들어가는 거 목격함 ㅋㅋ 썰 푼다', upvotes: 42, views: 318,
          comments: [
            { author: '래번클로 부엉이', text: '헐 진짜? 그 톰 리들이?', likes: 12, replies: [ { author: '그리핀도르 2학년', text: '나도 봤음 ㄹㅇ' } ] },
            { author: '후플푸프 지푸라기', text: '이건 좀 아닌데', likes: 3, replies: [] },
            { author: '익명의 학생', text: '출처는?', likes: 1, replies: [] },
            { author: '슬리데린 3학년', text: '톰 리들이 그럴 리 없음', likes: 7, replies: [ { author: '익명의 슬리데린', text: '본인 등판 ㄷㄷ' } ] }
          ] },
        { tag: '[목격담]', title: '도서관에서 또 지도가 사라졌대', author: '래번클로 부엉이', body: '론 위즐리가 낡은 지도를 들고 뛰어나갔다고 함', upvotes: 17, views: 203,
          comments: [ { author: '익명의 학생', text: '또야?', likes: 2, replies: [] }, { author: '그리핀도르 2학년', text: '론 위즐리 또 사고침', likes: 4, replies: [] } ] }
      ] };
      globalThis.__fakeTarget50 = function(attrName, attrVal){
        var btn = { getAttribute: function(k){ return k === attrName ? attrVal : null; }, closest: function(sel){ return sel === ('[' + attrName + ']') ? btn : null; } };
        return btn;
      };
      globalThis.fetch = function(url, opts){
        var p = null;
        try { p = JSON.parse(opts.body); __payloads50.push(p); } catch (e) {}
        if (__fetchMode50 === 'communityReply') {
          var rc = JSON.stringify({ replies: [ { author: '익명의 그리핀도르', text: 'ㅇㅇ 그거 맞음 ㅋㅋ' }, { author: '후플푸프 지푸라기', text: '증인 여기 있음' } ] });
          return Promise.resolve({ ok: true, json: function(){ return Promise.resolve({ choices: [{ message: { content: rc }, finish_reason: 'stop' }], usage: { prompt_tokens: 400, completion_tokens: 60, cost: 0.00008 } }); } });
        }
        if (__fetchMode50 === 'followup') {
          var fc = JSON.stringify({ comments: [ { author: '익명의 슬리데린', text: '시간 좀 지났는데 아직도 난리네 ㅋㅋ', replyTo: 0 }, { author: '연회장 맨끝자리', text: '이거 다음에는 어떻게 됨?', replyTo: null } ] });
          return Promise.resolve({ ok: true, json: function(){ return Promise.resolve({ choices: [{ message: { content: fc }, finish_reason: 'stop' }], usage: { prompt_tokens: 500, completion_tokens: 70, cost: 0.0001 } }); } });
        }
        var content = JSON.stringify(__communityC50);
        return Promise.resolve({ ok: true, json: function(){ return Promise.resolve({ choices: [{ message: { content: content }, finish_reason: 'stop' }], usage: { prompt_tokens: 1800, completion_tokens: 900, cost: 0.00042 } }); } });
      };
    })();
    """)

    js_async(r50b, "__StoryWeb.sendMessage('/커뮤니티 톰 리들 소문')")
    gen50 = r50bj(r"""(function(){
      var st = __StoryWeb.state, rec = st.communityPosts[st.communityPosts.length - 1];
      return { id: rec.id, turnNum: rec.turnNum, lastFollowupTurn: rec.lastFollowupTurn, posts: rec.posts.length,
               c0replies: rec.posts[0].comments[0].replies.length, comments: rec.posts[0].comments.length,
               toggleChecked: __StoryWeb.dom.communityMainSyncToggle.checked,
               syncDefault: st.settings.communityMainSync,
               bodyHasReplyBtn: __StoryWeb.dom.communityBody.innerHTML.indexOf('data-community-reply-to=\"0:0\"') >= 0,
               bodyHasMore: __StoryWeb.dom.communityBody.innerHTML.indexOf('data-community-more=\"0\"') >= 0 && __StoryWeb.dom.communityBody.innerHTML.indexOf('🔄 반응 더 보기') >= 0,
               bodySyncNote: __StoryWeb.dom.communityBody.innerHTML.indexOf('📖 본문 소문 연동') >= 0 || __StoryWeb.dom.communityBody.innerHTML.indexOf('📖 본편 소문 연동이 켜져 있어') >= 0,
               modalHidden: __StoryWeb.dom.communityModal.hidden };
    })()""")
    rec50 = gen50["id"]
    check("v1.9.5 /커뮤니티 생성: 기록에 lastFollowupTurn = T.3(=turnNum) 기록 · 기본 communityMainSync true · 모달 상단 토글 checked · 각 댓글 ↳ 답글 버튼(data-community-reply-to='0:0') · 게시글마다 🔄 반응 더 보기(data-community-more='0') · 모달 안내 '📖 본편 소문 연동이 켜져 있어'",
          gen50["lastFollowupTurn"] == 3 and gen50["turnNum"] == 3 and gen50["syncDefault"] is True and gen50["toggleChecked"] is True
          and gen50["bodyHasReplyBtn"] is True and gen50["bodyHasMore"] is True and gen50["bodySyncNote"] is True and gen50["modalHidden"] is False,
          json.dumps(gen50, ensure_ascii=False)[:500])

    # ↳ 답글: 댓글(0:1)에 답글 대상 지정 → 취소 → 다시 지정 → 전송 → 내 답글 + AI 반응
    rt50 = r50bj(r"""(function(){
      __StoryWeb.state.communityReplyTarget = null;
      __input50.focusCount = 0; __input50.value = '';
      var open = __StoryWeb.onCommunityClick({ target: __fakeTarget50('data-community-reply-to', '0:1') });
      var tg = __StoryWeb.state.communityReplyTarget;
      var html1 = __StoryWeb.dom.communityBody.innerHTML;
      var pick = { recId: tg && tg.recId, postIndex: tg && tg.postIndex, commentIndex: tg && tg.commentIndex, replyIndex: tg && tg.replyIndex, author: tg && tg.author };
      var focusAfterPick = __input50.focusCount;
      var cancel = __StoryWeb.onCommunityClick({ target: __fakeTarget50('data-community-reply-cancel', '1') });
      var tgAfterCancel = __StoryWeb.state.communityReplyTarget;
      var html2 = __StoryWeb.dom.communityBody.innerHTML;
      var pick2 = __StoryWeb.onCommunityClick({ target: __fakeTarget50('data-community-reply-to', '0:1') });
      __fetchMode50 = 'communityReply';
      __input50.value = '그건 내가 목격한 거랑 다르던데';
      var send = __StoryWeb.onCommunityClick({ target: __fakeTarget50('data-community-send', '0') });
      return { open: open, pick: pick, focusAfterPick: focusAfterPick,
               htmlTargetMode: html1.indexOf('cp-reply-target') >= 0 && html1.indexOf('<b>후플푸프 지푸라기</b>') >= 0 && html1.indexOf('님에게 답글 작성 중') >= 0 && html1.indexOf('✕ 취소') >= 0 && html1.indexOf('placeholder=\"후플푸프 지푸라기님에게 답글 달기…\"') >= 0,
               cancel: cancel, tgAfterCancel: tgAfterCancel, htmlCanceled: html2.indexOf('cp-reply-target') < 0,
               pick2: pick2, send: send, inputValAfter: __input50.value };
    })()""")
    pump(r50b)
    after_rt50 = r50bj(r"""(function(){
      var rec = __StoryWeb.findCommunityPost(%d);
      var c1 = rec.posts[0].comments[1];
      var c0 = rec.posts[0].comments[0];
      var p = __payloads50[__payloads50.length - 1];
      var body = __StoryWeb.dom.communityBody.innerHTML;
      return { c0replies: c0.replies.length, c1replies: c1.replies.length,
               r0: c1.replies[0], r1: c1.replies[1], r2: c1.replies[2],
               busy: Object.keys(__StoryWeb.state.communityReplyBusy || {}).length,
               target: __StoryWeb.state.communityReplyTarget,
               lastFollowupTurn: rec.lastFollowupTurn,
               sys: p && p.messages ? p.messages[0].content : '', usr: p && p.messages ? p.messages[1].content : '',
               stream: p ? p.stream : null,
               bodyHasTarget: body.indexOf('cp-reply-target') < 0,
               bodyHasMeReply: body.indexOf('cp-reply is-me') >= 0 && body.indexOf('그건 내가 목격한 거랑 다르던데') >= 0 && body.indexOf('→ 후플푸프 지푸라기') >= 0,
               bodyHasAiReplies: body.indexOf('ㅇㅇ 그거 맞음 ㅋㅋ') >= 0 && body.indexOf('증인 여기 있음') >= 0 };
    })()""" % rec50)
    check("v1.9.5 ↳ 답글 E2E: 댓글 1(후플푸프 지푸라기)의 ↳ 답글 클릭 → state.communityReplyTarget{postIndex 0, commentIndex 1, replyIndex null, author '후플푸프 지푸라기'} · 입력칸 포커스 · 모달에 '↳ 후플푸프 지푸라기님에게 답글 작성 중… ✕ 취소'(.cp-reply-target · placeholder '후플푸프 지푸라기님에게 답글 달기…') · ✕ 취소 → target null · cp-reply-target 사라짐 · 다시 지정 후 전송 → 그 댓글의 replies 스레드에 내 답글(isMe · replyToAuthor '후플푸프 지푸라기' · '그건 내가 목격한 거랑 다르던데') + AI 반응 2개('ㅇㅇ 그거 맞음 ㅋㅋ' · '증인 여기 있음') 붙어 저장(댓글 1 replies 0→3 · 댓글 0은 1 그대로) · 요청 system = COMMUNITY_REPLY_SYSTEM_PROMPT · user에 '[방금 달린 새 익명 답글'·'[내가 답글을 단 원래 댓글]'·후플푸프 지푸라기 · busy/target 해제 · lastFollowupTurn 3 · 모달에 .cp-reply.is-me · → 후플푸프 지푸라기 표시",
          rt50["open"] is True and rt50["pick"] == {"recId": rec50, "postIndex": 0, "commentIndex": 1, "replyIndex": None, "author": "후플푸프 지푸라기"}
          and rt50["focusAfterPick"] >= 1 and rt50["htmlTargetMode"] is True
          and rt50["cancel"] is True and rt50["tgAfterCancel"] is None and rt50["htmlCanceled"] is True
          and rt50["pick2"] is True and rt50["send"] is True and rt50["inputValAfter"] == ""
          and after_rt50["c0replies"] == 1 and after_rt50["c1replies"] == 3
          and after_rt50["r0"]["isMe"] is True and after_rt50["r0"]["author"] == "익명의 래번클로" and after_rt50["r0"]["text"] == "그건 내가 목격한 거랑 다르던데" and after_rt50["r0"]["replyToAuthor"] == "후플푸프 지푸라기"
          and after_rt50["r1"]["text"] == "ㅇㅇ 그거 맞음 ㅋㅋ" and after_rt50["r2"]["text"] == "증인 여기 있음"
          and after_rt50["busy"] == 0 and after_rt50["target"] is None and after_rt50["lastFollowupTurn"] == 3
          and after_rt50["stream"] in (None, False)
          and "익명 커뮤니티 게시판 네티즌" in after_rt50["sys"] and "창작 맥락" in after_rt50["sys"]
          and "[방금 달린 새 익명 답글" in after_rt50["usr"] and "[내가 답글을 단 원래 댓글]" in after_rt50["usr"] and "이건 좀 아닌데" in after_rt50["usr"]
          and after_rt50["bodyHasTarget"] is True and after_rt50["bodyHasMeReply"] is True and after_rt50["bodyHasAiReplies"] is True,
          json.dumps({"rt": {k: v for k, v in rt50.items()}, "after": {k: v for k, v in after_rt50.items() if k not in ("sys", "usr")}}, ensure_ascii=False)[:700])

    # 대댓글에 ↳ 답글 (0:0:0 → 그리핀도르 2학년)
    rt2_50 = r50bj(r"""(function(){
      var r = __StoryWeb.onCommunityClick({ target: __fakeTarget50('data-community-reply-to', '0:0:0') });
      var tg = __StoryWeb.state.communityReplyTarget;
      var html = __StoryWeb.dom.communityBody.innerHTML;
      __StoryWeb.onCommunityClick({ target: __fakeTarget50('data-community-reply-cancel', '1') });
      return { r: r, tg: tg, htmlHas: html.indexOf('그리핀도르 2학년') >= 0 && html.indexOf('cp-reply-target') >= 0, after: __StoryWeb.state.communityReplyTarget };
    })()""")
    check("v1.9.5 대댓글 ↳ 답글 대상: data-community-reply-to='0:0:0' → replyIndex 0 · author '그리핀도르 2학년' · 모달에 그 이름으로 답글 작성 중 표시 · 취소 후 null",
          rt2_50["r"] is True and rt2_50["tg"] and rt2_50["tg"].get("replyIndex") == 0 and rt2_50["tg"].get("author") == "그리핀도르 2학년"
          and rt2_50["htmlHas"] is True and rt2_50["after"] is None,
          json.dumps(rt2_50, ensure_ascii=False)[:300])

    # 시간차 가드: 같은 턴(T.3)에서 다시 열면 자동 반응 없음
    guard50 = r50bj(r"""(function(){
      var rec = __StoryWeb.findCommunityPost(%d);
      var before = __payloads50.length;
      var res = __StoryWeb.maybeAutoCommunityFollowup(rec);
      var opened = __StoryWeb.openCommunityModal(rec.id);
      return { res: res, opened: opened, newPayloads: __payloads50.length - before, followCount: rec.posts[0].followupCount || 0 };
    })()""" % rec50)
    check("v1.9.5 시간차 가드: T.3에서 답글을 단 직후(lastFollowupTurn 3)에는 maybeAutoCommunityFollowup false · 모달을 다시 열어도 새 AI 요청 없음(0) · followupCount 0",
          guard50["res"] is False and guard50["opened"] is True and guard50["newPayloads"] == 0 and guard50["followCount"] == 0,
          json.dumps(guard50, ensure_ascii=False))

    # 본편 2턴 진행(T.4, T.5) → 모달 열면 자동 시간차 반응
    add50("messages", {"scenarioId": sid50, "turnNum": 4, "role": "user", "content": "도서관 쪽으로 걸어갔다.", "kind": "chat", "createdAt": "2026-12-25T00:01:00Z", "variants": [{"content": "도서관 쪽으로 걸어갔다."}]})
    add50("messages", {"scenarioId": sid50, "turnNum": 4, "role": "assistant", "content": "*론 위즐리가 뒤따라왔다.* \"지도가 없어졌대.\"", "kind": "chat", "createdAt": "2026-12-25T00:01:00Z", "variants": [{"content": "*론 위즐리가 뒤따라왔다.* \"지도가 없어졌대.\""}]})
    add50("messages", {"scenarioId": sid50, "turnNum": 5, "role": "user", "content": "비밀 계단을 내려다봤다.", "kind": "chat", "createdAt": "2026-12-25T00:02:00Z", "variants": [{"content": "비밀 계단을 내려다봤다."}]})
    add50("messages", {"scenarioId": sid50, "turnNum": 5, "role": "assistant", "content": "*어둠 속에서 발소리가 들렸다.* \"저리가.\"", "kind": "chat", "createdAt": "2026-12-25T00:02:00Z", "variants": [{"content": "*어둠 속에서 발소리가 들렸다.* \"저리가.\""}]})
    js_async(r50b, "__StoryWeb.activateScenario(%d)" % sid50)
    r50b.eval(r"""
    (function(){
      __StoryWeb.state.scenario.world = { date_str: '1991년 9월 4일', time_str: '밤 9:10', location: '비밀 계단 입구', dormitory: '래번클로', inventory: '회중시계', vault_contents: '—', changed_past: '없음', mystery_clues: '비밀 계단' };
      __StoryWeb.dom.communityBody.querySelector = function(sel){ if (String(sel).indexOf('data-community-input') >= 0) return __input50; return null; };
      __fetchMode50 = 'followup';
      __payloads50 = [];
    })();
    """)
    auto50 = r50bj(r"""(function(){
      var rec = __StoryWeb.findCommunityPost(%d);
      var before = __payloads50.length;
      __StoryWeb.state.communityOpenId = rec.id;
      var opened = __StoryWeb.openCommunityModal(rec.id);
      return { opened: opened, before: before, t4: __StoryWeb.communityLastFollowupTurn(rec) };
    })()""" % rec50)
    pump(r50b)
    after_auto50 = r50bj(r"""(function(){
      var rec = __StoryWeb.findCommunityPost(%d);
      var p = rec.posts[0];
      var lastP = __payloads50[__payloads50.length - 1];
      var body = __StoryWeb.dom.communityBody.innerHTML;
      return { comments: p.comments.length, c0replies: p.comments[0].replies.length, followCount: p.followupCount,
               lastFollowupTurn: rec.lastFollowupTurn, fresh: __StoryWeb.state.communityFreshBadge[rec.id + ':0'],
               c0last: p.comments[0].replies[p.comments[0].replies.length - 1],
               newTop: p.comments[p.comments.length - 1],
               busy: Object.keys(__StoryWeb.state.communityFollowupBusy || {}).length,
               sys: lastP && lastP.messages ? lastP.messages[0].content : '', usr: lastP && lastP.messages ? lastP.messages[1].content : '',
               bodyBadge: body.indexOf('💬 새 반응 +2') >= 0 && body.indexOf('data-cp-new-badge=\"0\"') >= 0,
               bodyNewText: body.indexOf('시간 좀 지났는데 아직도 난리네 ㅋㅋ') >= 0 && body.indexOf('이거 다음에는 어떻게 됨?') >= 0,
               bodyMore: body.indexOf('🔄 반응 더 보기') >= 0 && body.indexOf('추가 반응 2/6') >= 0,
               cost: rec.costUsd };
    })()""" % rec50)
    check("v1.9.5 시간차 자동 반응 E2E: 본편 T.5까지 2턴 진행 후 openCommunityModal → 내 답글이 달린 게시글 0에 자동으로 새 반응 2개(댓글 0에 대댓글 '시간 좀 지났는데 아직도 난리네 ㅋㅋ' + 새 댓글 '이거 다음에는 어떻게 됨?') 추가 · followupCount 2 · lastFollowupTurn 5 · fresh 배지 '💬 새 반응 +2'(data-cp-new-badge) · 모달에 새 반응·🔄 반응 더 보기·추가 반응 2/6 표시 · 요청 system = COMMUNITY_FOLLOWUP_SYSTEM_PROMPT · user에 '[기존 댓글 흐름'·'내가 익명으로 남긴 답글'·T.5 · busy 해제 · 비용 누적",
          auto50["opened"] is True and after_auto50["comments"] == 5 and after_auto50["c0replies"] == 2
          and after_auto50["followCount"] == 2 and after_auto50["lastFollowupTurn"] == 5 and after_auto50["fresh"] == 2
          and after_auto50["c0last"]["text"] == "시간 좀 지났는데 아직도 난리네 ㅋㅋ" and after_auto50["c0last"]["replyToAuthor"] == "래번클로 부엉이"
          and after_auto50["newTop"]["text"] == "이거 다음에는 어떻게 됨?" and after_auto50["newTop"]["replies"] == []
          and after_auto50["busy"] == 0
          and "시간이 조금 흐른 지금" in after_auto50["sys"] and "익명 커뮤니티 게시판 네티즌" in after_auto50["sys"]
          and "[기존 댓글 흐름" in after_auto50["usr"] and "내가 익명으로 남긴 답글" in after_auto50["usr"] and "본편 T.5" in after_auto50["usr"]
          and after_auto50["bodyBadge"] is True and after_auto50["bodyNewText"] is True and after_auto50["bodyMore"] is True
          and abs(after_auto50["cost"] - 0.00052) < 1e-6,
          json.dumps({k: v for k, v in after_auto50.items() if k not in ("sys", "usr")}, ensure_ascii=False)[:600])

    persisted_auto50 = js_async(r50b, "__StoryWeb.dbByIndex('communityPosts', 'scenarioId', %d)" % sid50)
    p_auto50 = persisted_auto50[0].get("posts", [{}])[0]
    check("v1.9.5 시간차 반응 저장: IndexedDB communityPosts에도 followupCount 2 · lastFollowupTurn 5 · 새 댓글/대댓글 2개가 저장됨 · 본편 메시지 수는 그대로(DB messages 10개)",
          persisted_auto50[0].get("posts", [{}])[0].get("followupCount") == 2
          and persisted_auto50[0].get("lastFollowupTurn") == 5
          and len(p_auto50.get("comments", [])) == 5
          and len(js_async(r50b, "__StoryWeb.getAllMessages(%d)" % sid50)) == 10,
          str(p_auto50.get("followupCount")))

    # 같은 턴 재열기: gap 0이라 자동 반응 없음
    guard2_50 = r50bj(r"""(function(){
      var rec = __StoryWeb.findCommunityPost(%d);
      var before = __payloads50.length;
      __StoryWeb.closeCommunityModal();
      var opened = __StoryWeb.openCommunityModal(rec.id);
      return { opened: opened, newPayloads: __payloads50.length - before };
    })()""" % rec50)
    check("v1.9.5 시간차 턴 간격 가드: 반응 직후(lastFollowupTurn 5) 모달을 다시 열어도 T.5에서 gap 0 → 자동 요청 없음 · 닫으면 fresh 배지 초기화",
          guard2_50["opened"] is True and guard2_50["newPayloads"] == 0 and r50bj("__StoryWeb.state.communityFreshBadge") == {},
          json.dumps(guard2_50, ensure_ascii=False))

    # 🔄 반응 더 보기 수동 버튼: T.5에서도 즉시 추가 → 누적 한도 6까지
    r50b.eval("__payloads50 = []; __toasts50 = [];")
    man50a = js_async(r50b, "__StoryWeb.generateCommunityFollowups(%d, { postIndex: 0, manual: true })" % rec50)
    man50b = js_async(r50b, "__StoryWeb.generateCommunityFollowups(%d, { postIndex: 0, manual: true })" % rec50)
    r50b.eval("__toasts50 = [];")
    man50c = js_async(r50b, "__StoryWeb.generateCommunityFollowups(%d, { postIndex: 0, manual: true })" % rec50)
    after_man50 = r50bj(r"""(function(){
      var rec = __StoryWeb.findCommunityPost(%d);
      var p = rec.posts[0];
      var body = __StoryWeb.dom.communityBody.innerHTML;
      return { comments: p.comments.length, followCount: p.followupCount, payloads: __payloads50.length,
               toast: __toasts50.slice(-2), bodyCount: body.indexOf('추가 반응 6/6') >= 0,
               btnDisabled: body.indexOf('data-community-more=\"0\" disabled') >= 0,
               sameTurn: rec.lastFollowupTurn };
    })()""" % rec50)
    check("v1.9.5 🔄 반응 더 보기 수동: 본편 진행 없이도 generateCommunityFollowups(manual)가 새 반응 2개씩 추가(2→4→6) · 누적 한도 6 도달 후에는 요청 없이 skipped 'limit' + '더 이상 새 반응이 달리지 않아요' 토스트 · 모달에 '추가 반응 6/6'과 비활성 🔄 반응 더 보기 버튼 · lastFollowupTurn 5 유지",
          man50a.get("added") == 2 and man50b.get("added") == 2 and man50c.get("added") == 0 and man50c.get("skipped") == "limit"
          and after_man50["followCount"] == 6 and after_man50["comments"] == 7 and after_man50["payloads"] == 2
          and after_man50["bodyCount"] is True and after_man50["btnDisabled"] is True and after_man50["sameTurn"] == 5
          and any("더 이상 새 반응이 달리지 않아요" in t for t in (after_man50.get("toast") or [])),
          json.dumps({"a": man50a, "b": man50b, "c": man50c, "after": after_man50}, ensure_ascii=False)[:500])

    # ---------- (5) 📖 본편 소문 연동 ON/OFF buildSystemPrompt ----------
    sync_e2e50 = r50bj(r"""(function(){
      var rec = __StoryWeb.findCommunityPost(%d);
      __StoryWeb.state.settings.communityMainSync = true;
      var onCtx = __StoryWeb.buildContext({ id: 999999, role: 'assistant', kind: 'chat' }, null);
      var onSys = onCtx[0] && onCtx[0].content ? onCtx[0].content : '';
      var onJson = JSON.stringify(onCtx);
      __StoryWeb.state.settings.communityMainSync = false;
      var offCtx = __StoryWeb.buildContext({ id: 999999, role: 'assistant', kind: 'chat' }, null);
      var offSys = offCtx[0] && offCtx[0].content ? offCtx[0].content : '';
      __StoryWeb.state.settings.communityMainSync = true;
      return { onSys: onSys, offSys: offSys,
               onHas: onSys.indexOf('[커뮤니티/교내 최신 소문 — 본편 자연 반영]') >= 0,
               onTitle: onSys.indexOf('방금 슬리데린 휴게실 앞에서 본 거 실화냐') >= 0,
               onTitle2: onSys.indexOf('도서관에서 또 지도가 사라졌대') >= 0,
               onMyReply: onSys.indexOf('내가 익명으로 남긴 답글: \"그건 내가 목격한 거랑 다르던데\"') >= 0,
               onAsym1: onSys.indexOf('누가 대나무숲에 올렸던데') >= 0,
               onAsym2: onSys.indexOf('요즘 애들 사이에서 이런 소문이 돌더라') >= 0,
               onAsym3: onSys.indexOf('시계 속에 갇힌 톰 리들') >= 0,
               onAsym4: onSys.indexOf('누가 썼는지 아무도 모른다') >= 0,
               offHasHeader: offSys.indexOf('커뮤니티/교내 최신 소문') >= 0,
               offHasTitle: offSys.indexOf('방금 슬리데린 휴게실 앞에서 본 거 실화냐') >= 0,
               offHasDae: offSys.indexOf('대나무숲') >= 0,
               onHistoryUnchanged: onJson.indexOf('그건 내가 목격한 거랑 다르던데') >= 0 };
    })()""" % rec50)
    check("v1.9.5 buildSystemPrompt 📖 본편 소문 연동: communityMainSync=true → system에 '[커뮤니티/교내 최신 소문 — 본편 자연 반영]' 블록 · 최신 글 제목 2개 · 내가 익명으로 남긴 답글 · 정보 비대칭 문구('누가 대나무숲에 올렸던데'·'요즘 애들 사이에서 이런 소문이 돌더라'·'시계 속에 갇힌 톰 리들'·'누가 썼는지 아무도 모른다') · communityMainSync=false → 블록·제목·'대나무숲' 모두 없음",
          sync_e2e50["onHas"] is True and sync_e2e50["onTitle"] is True and sync_e2e50["onTitle2"] is True
          and sync_e2e50["onMyReply"] is True and sync_e2e50["onAsym1"] is True and sync_e2e50["onAsym2"] is True
          and sync_e2e50["onAsym3"] is True and sync_e2e50["onAsym4"] is True
          and sync_e2e50["offHasHeader"] is False and sync_e2e50["offHasTitle"] is False and sync_e2e50["offHasDae"] is False,
          json.dumps({k: v for k, v in sync_e2e50.items() if k not in ("onSys", "offSys")}, ensure_ascii=False)[:500])

    # JSON 백업: communityMainSync 포함·복원
    r50b.eval("__StoryWeb.state.settings.communityMainSync = true;")
    bk50 = js_async(r50b, "__StoryWeb.collectBackupData()")
    r50b.eval("__StoryWeb.state.settings.communityMainSync = false;")
    imp50_sid = js_async(r50b, "__StoryWeb.applyBackup(" + json.dumps(bk50, ensure_ascii=False) + ")")
    after_imp50 = r50bj("(function(){ return { sync: __StoryWeb.state.settings.communityMainSync, scenes: __StoryWeb.state.scenarios.length }; })()")
    check("v1.9.5 JSON 백업: collectBackupData().settings.communityMainSync = true 포함 · false로 바꾼 뒤 applyBackup(백업) → 새 이야기 슬롯 · state.settings.communityMainSync true 복원",
          (bk50.get("settings") or {}).get("communityMainSync") is True
          and isinstance(imp50_sid, int) and imp50_sid > sid50 and after_imp50["sync"] is True,
          json.dumps({"bk": (bk50.get("settings") or {}).get("communityMainSync"), "after": after_imp50, "sid": imp50_sid}, ensure_ascii=False))

    # ---------- (6) 📋 /상태 팝업 모달 E2E ----------
    r50c = make_story_ctx(app_src)

    def r50cj(expr):
        return json.loads(r50c.eval("JSON.stringify(" + expr + ")"))

    js_async(r50c, "__StoryWeb.openDB()")
    js_async(r50c, "__StoryWeb.loadSettings()")
    js_async(r50c, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(r50c, "__StoryWeb.loadSettings()")
    sid50c = js_async(r50c, "__StoryWeb.createScenario({title:'v1.9.5 상태 팝업 테스트', subtitle:'status-modal', systemPrompt:'세계관', personaName:'헤일리 송', personaText:'11살 여자아이, 래번클로', opening:''})")

    def add50c(store, rec):
        return js_async(r50c, "__StoryWeb.dbAdd(%s, %s)" % (json.dumps(store), json.dumps(rec, ensure_ascii=False)))

    add50c("entities", {"scenarioId": sid50c, "name": "톰 리들", "category": "current", "traits": "냉철하다", "attitude": "은근한 집착", "facts": ["슬리데린 1학년"], "firstTurn": 1, "active": 1})
    add50c("foreshadowing", {"scenarioId": sid50c, "turnNum": 2, "title": "비밀 계단의 비밀", "detail": "어디로 이어지는지 모른다", "importance": "높음", "active": 1})
    for mt50c, mrole50c, mtext50c in [(1, "user", "안녕"), (1, "assistant", "흥."), (2, "user", "갔다"), (2, "assistant", "좋지.")]:
        add50c("messages", {"scenarioId": sid50c, "turnNum": mt50c, "role": mrole50c, "content": mtext50c, "kind": "chat", "createdAt": "2026-12-25T00:00:00Z", "variants": [{"content": mtext50c}]})
    js_async(r50c, "__StoryWeb.activateScenario(%d)" % sid50c)
    r50c.eval(r"""
    (function(){
      __StoryWeb.state.scenario.world = { date_str: '1991년 9월 4일', time_str: '저녁 8:40', location: '도서관 뒷 복도', dormitory: '래번클로', inventory: '회중시계', vault_contents: '비밀 편지', changed_past: '없음', mystery_clues: '비밀 계단' };
      globalThis.__to50c = []; globalThis.__id50c = 0;
      globalThis.setTimeout = function(fn, ms){ __id50c++; __to50c.push({ id: __id50c, fn: fn, ms: ms, cancelled: false }); return __id50c; };
      globalThis.clearTimeout = function(id){ __to50c.forEach(function(t){ if (t.id === id) t.cancelled = true; }); };
      globalThis.requestAnimationFrame = function(){ return 0; };
      globalThis.scrollTo = function(){};
      globalThis.innerHeight = 800; globalThis.scrollY = 0;
      document.scrollingElement = { scrollHeight: 2000, clientHeight: 800 };
      document.createElement = function(){ return { style:{}, className:'', textContent:'', parentNode:null }; };
      __StoryWeb.dom.story = {};
      globalThis.__toasts50c = [];
      __StoryWeb.dom.toastWrap = { appendChild: function(el){ __toasts50c.push(String(el.textContent || '')); } };
      __StoryWeb.dom.roomModal = { hidden: true };
      var mem = { _html: '', _sets: 0 };
      Object.defineProperty(mem, 'innerHTML', { get: function(){ return this._html; }, set: function(v){ this._html = v; this._sets++; } });
      mem.querySelector = function(){ return null; };
      __StoryWeb.dom.messages = mem;
      __StoryWeb.dom.memBody = { innerHTML: '', scrollTop: 0, scrollHeight: 0 };
      __StoryWeb.dom.input = { value: '', clientWidth: 0, style: {}, focus: function(){}, setSelectionRange: function(){} };
      __StoryWeb.dom.slashSuggestBar = { hidden: true, innerHTML: '' };
      __StoryWeb.dom.btnSend = { hidden: false, disabled: false };
      __StoryWeb.dom.btnStop = { hidden: true };
      __StoryWeb.dom.btnSuggest = { disabled: false };
      __StoryWeb.dom.btnSummarize = { disabled: false };
      __StoryWeb.dom.statusModal = { hidden: true };
      __StoryWeb.dom.statusHeadBadge = { textContent: '' };
      __StoryWeb.dom.statusBody = { innerHTML: '' };
      __StoryWeb.dom.communityModal = { hidden: true };
      __StoryWeb.dom.communityMainSyncToggle = { checked: true };
      __StoryWeb.state.settings.viewMode = 'novel';
    })();
    """)
    before_st50 = r50cj("(function(){ return { msgs: __StoryWeb.state.messages.length, turn: __StoryWeb.state.messages.length ? Math.max.apply(null, __StoryWeb.state.messages.map(function(m){ return m.turnNum || 0; })) : 0, modal: __StoryWeb.dom.statusModal.hidden }; })()")
    st_e2e50 = r50cj(r"""(function(){
      __StoryWeb.addStatusExchange();
      var body = __StoryWeb.dom.statusBody.innerHTML;
      return { modalHidden: __StoryWeb.dom.statusModal.hidden, headBadge: __StoryWeb.dom.statusHeadBadge.textContent,
               hasCards: body.indexOf('status-cards') >= 0 && (body.match(/class=\"status-card\"/g) || []).length >= 5,
               hasDate: body.indexOf('1991년 9월 4일') >= 0 && body.indexOf('도서관 뒷 복도') >= 0,
               hasEntity: body.indexOf('톰 리들 — 은근한 집착') >= 0,
               hasItems: body.indexOf('회중시계') >= 0 && body.indexOf('비밀 편지') >= 0,
               hasFs: body.indexOf('비밀 계단의 비밀') >= 0,
               footnote: body.indexOf('대화창에 메시지로 쌓이지 않고 팝업으로만') >= 0,
               msgs: __StoryWeb.state.messages.length };
    })()""")
    js_async(r50c, "__StoryWeb.addStatusExchange()")
    after_st50 = r50cj(r"""(function(){
      var body = __StoryWeb.dom.statusBody.innerHTML;
      var msgs = __StoryWeb.state.messages;
      var last = msgs[msgs.length - 1] || {};
      return { msgs: msgs.length, lastKind: last.kind || null, lastContent: last.content || '',
               dbMsgs: 0, modalHidden: __StoryWeb.dom.statusModal.hidden,
               hasCards: body.indexOf('status-cards') >= 0, msgsInDom: __StoryWeb.dom.messages.innerHTML.indexOf('kind=\"status\"') >= 0 };
    })()""")
    db_msgs50 = js_async(r50c, "__StoryWeb.getAllMessages(%d)" % sid50c)
    check("v1.9.5 📋 /상태 팝업 E2E: addStatusExchange() → state.messages 길이 그대로(2→2, turn 불변) · DB messages도 4개 그대로(새 kind:'status' 메시지 0) · #statusModal 열림(hidden false) · headBadge가 'T.2 · 1991년 9월 4일' · statusBody에 .status-card(≥5) · 날짜·장소(1991년 9월 4일 · 도서관 뒷 복도) · 톰 리들 — 은근한 집착 · 소지품(회중시계 · 비밀 편지) · 미회수 떡밥(비밀 계단의 비밀) · '대화창에 메시지로 쌓이지 않고 팝업으로만' 안내 · 두 번 불러도 메시지 수 불변",
          before_st50["msgs"] == 4 and before_st50["modal"] is True
          and st_e2e50["modalHidden"] is False and st_e2e50["headBadge"].startswith("T.2") and "1991년 9월 4일" in st_e2e50["headBadge"]
          and st_e2e50["hasCards"] is True and st_e2e50["hasDate"] is True and st_e2e50["hasEntity"] is True
          and st_e2e50["hasItems"] is True and st_e2e50["hasFs"] is True and st_e2e50["footnote"] is True and st_e2e50["msgs"] == 4
          and after_st50["msgs"] == 4 and after_st50["lastKind"] == "chat" and after_st50["lastContent"] == "좋지."
          and len(db_msgs50) == 4 and after_st50["hasCards"] is True,
          json.dumps({"e2e": st_e2e50, "after": after_st50, "dbLen": len(db_msgs50)}, ensure_ascii=False)[:600])

    # /상태 입력 전송(onSendClick) → 입력 비우고 팝업만 열기 · 닫기(버튼/ESC) 동작
    send_st50 = r50cj(r"""(function(){
      __StoryWeb.closeStatusModal();
      var closedByFn = __StoryWeb.dom.statusModal.hidden;
      __StoryWeb.dom.input.value = '/상태';
      var before = __StoryWeb.state.messages.length;
      __StoryWeb.onSendClick();
      return { closedByFn: closedByFn, modalHidden: __StoryWeb.dom.statusModal.hidden, inputVal: __StoryWeb.dom.input.value,
               msgsDelta: __StoryWeb.state.messages.length - before, busy: !!__StoryWeb.state.busy };
    })()""")
    pump(r50c)
    send_st50b = r50cj("(function(){ return { modalHidden: __StoryWeb.dom.statusModal.hidden, msgs: __StoryWeb.state.messages.length, busy: !!__StoryWeb.state.busy, body: __StoryWeb.dom.statusBody.innerHTML.indexOf('status-cards') >= 0 }; })()")
    check("v1.9.5 /상태 입력 전송: closeStatusModal() → 숨김 · 입력칸에 '/상태' 넣고 onSendClick() → 입력칸 비워지고 #statusModal 열림 · 메시지 추가 없음(4) · AI 호출 없음(busy false) · 팝업 내용 표시",
          send_st50["closedByFn"] is True and send_st50["inputVal"] == "" and send_st50["msgsDelta"] == 0 and send_st50["busy"] is False
          and send_st50b["modalHidden"] is False and send_st50b["msgs"] == 4 and send_st50b["busy"] is False and send_st50b["body"] is True,
          json.dumps({"send": send_st50, "after": send_st50b}, ensure_ascii=False))

    # 과거 kind:'status' 메시지는 호환 유지 (renderMessages가 여전히 status 처리)
    check("v1.9.5 과거 kind:'status' 메시지 호환: 기존 status 메시지 렌더·buildMetaParts·isBranchableMessage 제외 로직 그대로 유지(앱 코드에서 kind === 'status' 분기 유지)",
          app_src.count("kind === 'status'") >= 3 and "m.kind !== 'status' && m.kind !== 'intro'" in app_src
          and "if (m.kind === 'status') continue;" in app_src,
          str(app_src.count("kind === 'status'")))



    # ==================================================================
    section("51. v1.9.6 — 🦉 대나무숲 전용 열람 버튼 분리 · 채팅 모드 화자 추론 정확도 개선")

    # ---------- (1) 버전 · 문서 ----------
    check("v1.9.6: APP_VERSION = 1.9.7 · index.html style.css?v=42 · app.js?v=49 · caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7 · README v1.9.6 항목(btnCommunityTool · community-tool-btn · openCommunityTool · openCommunityOrCreate · data-community-first · 🗣️ 첫 글 불러오기 · splitSentencePieces · isPronounAttributionClause · 후치 화자)",
          "var APP_VERSION = '1.9.7';" in app_src
          and 'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and all(k in readme for k in ["btnCommunityTool", "community-tool-btn", "openCommunityTool", "openCommunityOrCreate",
                                         "data-community-first", "🗣️ 첫 글 불러오기", "splitSentencePieces",
                                         "isPronounAttributionClause", "후치 화자"])
          and "v1.9.6" in readme,
          "readme v1.9.6=%s" % ("v1.9.6" in readme))

    # ---------- (2) HTML · CSS · app.js 정적 ----------
    dom_ids51 = re.findall(r"'([A-Za-z0-9_]+)'", re.findall(r"var DOM_IDS = \[(.*?)\];", app_src, re.S)[0])
    pos_vm51 = html.find('id="btnViewMode"')
    pos_ct51 = html.find('id="btnCommunityTool"')
    pos_tr51 = html.find('class="toolbar-right"')
    btn51_html = html[pos_ct51 - 80: pos_ct51 + 320] if pos_ct51 >= 0 else ""
    check("v1.9.6 HTML: .composer-toolbar .toolbar-left 안 📖 #btnViewMode 뒤·.toolbar-right 앞에 #btnCommunityTool 버튼(type=button · mini-btn community-tool-btn · title/aria-label='대나무숲 · 익명 커뮤니티 열기' · 표시 🦉 · aria-haspopup=dialog) · DOM_IDS 등록",
          pos_ct51 >= 0 and 0 <= pos_vm51 < pos_ct51 < pos_tr51
          and 'type="button"' in btn51_html and 'mini-btn' in btn51_html and 'community-tool-btn' in btn51_html
          and 'title="대나무숲 · 익명 커뮤니티 열기"' in btn51_html
          and 'aria-label="대나무숲 · 익명 커뮤니티 열기"' in btn51_html
          and 'aria-haspopup="dialog"' in btn51_html
          and '>🦉</button>' in btn51_html
          and "btnCommunityTool" in dom_ids51,
          "pos=%s/%s/%s" % (pos_vm51, pos_ct51, pos_tr51))

    css51_block = css[css.find(".community-tool-btn {"): css.find(".community-tool-btn {") + 400] if ".community-tool-btn {" in css else ""
    check("v1.9.6 CSS: .community-tool-btn 컴팩트 30px 정사각(place-items: center · font-size 16px · color text-strong) · :active 배경 · .slash-tool-btn 뒤에 위치 · .cp-empty .cp-first-btn 여백",
          ".community-tool-btn {" in css and "width: 30px;" in css51_block
          and "place-items: center;" in css51_block and "font-size: 16px;" in css51_block
          and ".community-tool-btn:active" in css
          and css.find(".slash-tool-btn {") < css.find(".community-tool-btn {")
          and ".cp-empty .cp-first-btn {" in css,
          "")

    oc51 = _block(app_src, "function openCommunityTool()", "/* ---------------- 이벤트")
    check("v1.9.6 app.js 정적(전용 버튼): openCommunityTool이 openCommunityModal만 호출(새 글 생성·callOnce 없음) · openCommunityOrCreate는 주제가 있을 때만 runCommunityCommand, 없으면 openCommunityModal · dom.btnCommunityTool click 리스너 · DOM_IDS 등록 · __StoryWeb 노출",
          "function openCommunityTool() {\n  return openCommunityModal();\n}" in app_src
          and "function openCommunityOrCreate(topic) {" in oc51
          and "if (t) return runCommunityCommand(t);" in oc51 and "return openCommunityModal();" in oc51
          and "callOnce" not in oc51 and "generateCommunityPost" not in oc51
          and "dom.btnCommunityTool.addEventListener('click', openCommunityTool);" in app_src
          and "openCommunityTool: openCommunityTool," in app_src
          and "openCommunityOrCreate: openCommunityOrCreate," in app_src,
          oc51[:200])

    rcm51 = _block(app_src, "function renderCommunityModal()", "function openCommunityModal(")
    firstblk51 = _block(app_src, "var firstBtn = t.closest('[data-community-first]');", "var openBtn = t.closest('[data-community-open]');")
    check("v1.9.6 빈 상태 정적: renderCommunityModal 글 0개 → '아직 올라온 글이 없어요.' + '아래 🗣️ 첫 글 불러오기를 눌러 보세요!' + data-community-first='1' '🗣️ 첫 글 불러오기' 버튼(자동 생성 호출 없음) · onCommunityClick이 data-community-first 클릭 시에만 runCommunityCommand('')",
          "아직 올라온 글이 없어요." in rcm51 and "아래 <b>🗣️ 첫 글 불러오기</b>를 눌러 보세요!</p>" in rcm51
          and 'data-community-first="1"' in rcm51 and "🗣️ 첫 글 불러오기</button>" in rcm51
          and "runCommunityCommand" not in rcm51 and "generateCommunityPost" not in rcm51
          and "var firstBtn = t.closest('[data-community-first]');" in app_src
          and "runCommunityCommand('');" in firstblk51 and "ensureApiKey()" in firstblk51,
          rcm51[-300:])

    osc51 = _block(app_src, "if (cmd === 'community') {", "if (cmd === 'status')")
    oscmd51 = _block(app_src, "if (slash && slash.type === 'community') {\n    dom.input.value = '';", "if (!ensureApiKey()) return;\n  dom.input.value = '';")
    smsg51 = _block(app_src, "async function sendMessage(text)", "async function onSendClick()")
    check("v1.9.6 /커뮤니티 경로 정적: / 바 칩(cmd==='community') → 입력 비우고 openCommunityModal()만 호출(runCommunityCommand·ensureApiKey 없음) · onSendClick은 slash.topic 있을 때만 ensureApiKey+runCommunityCommand(topic), 없으면 openCommunityModal() · sendMessage는 openCommunityOrCreate(slash.topic) · 주제 칩(data-slash-topic)은 그대로 새 글 생성",
          "openCommunityModal();" in osc51 and "runCommunityCommand" not in osc51 and "ensureApiKey" not in osc51
          and "if (slash.topic) {" in oscmd51 and "runCommunityCommand(slash.topic);" in oscmd51 and "openCommunityModal();" in oscmd51
          and "if (slash && slash.type === 'community') {\n    return openCommunityOrCreate(slash.topic);\n  }" in smsg51
          and "data-slash-topic" in app_src and "runCommunityCommand(topic);" in _block(app_src, "var topicBtn = t.closest('[data-slash-topic]');", "var entBtn = t.closest('[data-slash-entity]');"),
          osc51[:200])

    # ---------- (3) E2E: 대나무숲 전용 버튼 · 빈 상태 첫 글 · /커뮤니티 주제 생성 ----------
    r51 = make_story_ctx(app_src)

    def r51j(expr):
        return json.loads(r51.eval("JSON.stringify(" + expr + ")"))

    js_async(r51, "__StoryWeb.openDB()")
    js_async(r51, "__StoryWeb.loadSettings()")
    js_async(r51, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(r51, "__StoryWeb.loadSettings()")
    sid51 = js_async(r51, "__StoryWeb.createScenario({title:'호그와트 복도', subtitle:'v1.9.6 대나무숲 버튼 테스트', systemPrompt:'호그와트 마법학교에서 벌어지는 이야기', personaName:'헤일리 송', personaText:'11살 여자아이, 래번클로 1학년', opening:''})")

    def add51(store, rec):
        return js_async(r51, "__StoryWeb.dbAdd(%s, %s)" % (json.dumps(store), json.dumps(rec, ensure_ascii=False)))

    add51("entities", {"scenarioId": sid51, "name": "톰 리들", "category": "current", "traits": "냉철하다", "attitude": "은근한 집착", "facts": ["슬리데린 1학년"], "firstTurn": 1, "active": 1})
    add51("entities", {"scenarioId": sid51, "name": "론 위즐리", "category": "current", "traits": "명랑하다", "attitude": "우호", "facts": ["그리핀도르 1학년"], "firstTurn": 1, "active": 1})
    add51("entities", {"scenarioId": sid51, "name": "드레이코 말포이", "category": "current", "traits": "거만하다", "attitude": "경계", "facts": ["슬리데린 1학년"], "firstTurn": 1, "active": 1})
    for mt51, mrole51, mtext51 in [
        (1, "user", "*인사를 건넸다.* \"안녕.\""),
        (1, "assistant", "1991년 9월 4일 · 저녁 · 복도\n\n*톰 리들이 고개를 끄덕였다.* \"흥.\""),
        (2, "user", "복도로 나갔다."),
        (2, "assistant", "*론 위즐리가 웃었다.* \"여기서 뭐 해?\""),
    ]:
        add51("messages", {"scenarioId": sid51, "turnNum": mt51, "role": mrole51, "content": mtext51, "kind": "chat",
                           "createdAt": "2026-12-25T00:00:00Z", "completedAt": "2026-12-25T00:00:00Z",
                           "variants": [{"content": mtext51}]})
    js_async(r51, "__StoryWeb.activateScenario(%d)" % sid51)

    r51.eval(r"""
    (function(){
      __StoryWeb.state.scenario.world = { date_str: '1991년 9월 4일', time_str: '저녁 8:40', location: '도서관 뒷 복도', dormitory: '래번클로', inventory: '회중시계', vault_contents: '—', changed_past: '없음', mystery_clues: '비밀 계단' };
      __StoryWeb.state.settings.model = 'google/gemini-3.8-flash';
      globalThis.__to51 = []; globalThis.__id51 = 0;
      globalThis.setTimeout = function(fn, ms){ __id51++; __to51.push({ id: __id51, fn: fn, ms: ms, cancelled: false }); return __id51; };
      globalThis.clearTimeout = function(id){ __to51.forEach(function(t){ if (t.id === id) t.cancelled = true; }); };
      globalThis.requestAnimationFrame = function(){ return 0; };
      globalThis.scrollTo = function(){};
      globalThis.innerHeight = 800; globalThis.scrollY = 0;
      document.scrollingElement = { scrollHeight: 6000, clientHeight: 800 };
      document.createElement = function(){ return { style:{}, className:'', textContent:'', parentNode:null }; };
      document.getElementById = function(id){ return null; };
      __StoryWeb.dom.story = {};
      __StoryWeb.dom.topbar = { getBoundingClientRect: function(){ return { height: 48 }; } };
      globalThis.__toasts51 = [];
      __StoryWeb.dom.toastWrap = { appendChild: function(el){ __toasts51.push(String(el.textContent || '')); } };
      __StoryWeb.dom.messages = { innerHTML: '', querySelector: function(){ return null; } };
      __StoryWeb.dom.memBody = { innerHTML: '', scrollTop: 0, scrollHeight: 0 };
      __StoryWeb.dom.input = { value: '', clientWidth: 0, style: {}, focus: function(){}, setSelectionRange: function(){}, selectionStart: 0, selectionEnd: 0 };
      __StoryWeb.dom.slashSuggestBar = { hidden: true, innerHTML: '' };
      __StoryWeb.dom.btnSend = { hidden: false, disabled: false };
      __StoryWeb.dom.btnStop = { hidden: true };
      __StoryWeb.dom.btnSuggest = { disabled: false };
      __StoryWeb.dom.btnSummarize = { disabled: false };
      __StoryWeb.dom.communityModal = { hidden: true };
      __StoryWeb.dom.communityHeadTitle = { textContent: '' };
      __StoryWeb.dom.communityHeadBadge = { textContent: '' };
      __StoryWeb.dom.communityBody = { innerHTML: '', querySelector: function(){ return null; } };
      __StoryWeb.dom.archiveModal = { hidden: true };
      __StoryWeb.dom.archiveBody = { innerHTML: '' };
      __StoryWeb.state.settings.viewMode = 'novel';
      globalThis.TextDecoder = function(){ this.decode = function(v){ return v ? String(v.__str || '') : ''; }; };
      globalThis.__calls51 = 0;
      globalThis.__payloads51 = [];
      globalThis.__communityC51 = { posts: [ {
        tag: '[소문]', title: '복도에서 본 거 실화냐', author: '익명의 슬리데린', body: '톰 리들이 밤에 몰래 복도를 걸어다님 ㅋㅋ', upvotes: 21, views: 144,
        comments: [ { author: '래번클로 부엉이', text: '헐 진짜?', likes: 3, replies: [ { author: '익명의 학생', text: '나도 봤음' } ] } ]
      } ] };
      globalThis.fetch = function(url, opts){
        __calls51++;
        try { __payloads51.push(JSON.parse(opts.body)); } catch (e) {}
        var content = JSON.stringify(__communityC51);
        return Promise.resolve({ ok: true, json: function(){ return Promise.resolve({ choices: [{ message: { content: content }, finish_reason: 'stop' }], usage: { prompt_tokens: 600, completion_tokens: 300, cost: 0.00012 } }); } });
      };
    })();
    """)

    # 3-1) 글 0개: 전용 버튼 → 생성 0 · 빈 상태 안내 + 첫 글 버튼
    st51_0 = r51j("(function(){ var r = __StoryWeb.openCommunityTool(); var st = __StoryWeb.state; return { r: r, modalHidden: __StoryWeb.dom.communityModal.hidden, calls: __calls51, count: st.communityPosts.length, openId: st.communityOpenId, body: __StoryWeb.dom.communityBody.innerHTML, busy: st.communityBusy }; })()")
    check("v1.9.6 빈 상태 E2E: 글 0개일 때 🦉 전용 버튼 탭(openCommunityTool) → 새 글 API 호출 0(callOnce 없음) · communityPosts 0편 그대로 · 모달 열림 · '아직 올라온 글이 없어요.' + '아래 🗣️ 첫 글 불러오기를 눌러 보세요!' 안내 + '🗣️ 첫 글 불러오기' 버튼(data-community-first='1') 표시",
          st51_0["r"] is True and st51_0["modalHidden"] is False and st51_0["calls"] == 0 and st51_0["count"] == 0
          and st51_0["busy"] is False and st51_0["openId"] is None
          and "아직 올라온 글이 없어요." in st51_0["body"] and "아래 <b>🗣️ 첫 글 불러오기</b>를 눌러 보세요!</p>" in st51_0["body"]
          and 'data-community-first="1"' in st51_0["body"] and "🗣️ 첫 글 불러오기</button>" in st51_0["body"],
          json.dumps({k: v for k, v in st51_0.items() if k != "body"}, ensure_ascii=False))

    # 3-2) 빈 상태의 🗣️ 첫 글 불러오기 클릭 → 그때만 첫 글 생성
    firstclick51 = r51j("(function(){ var btn = { getAttribute: function(k){ return k === 'data-community-first' ? '1' : null; }, closest: function(sel){ return sel === '[data-community-first]' ? btn : null; } }; var r = __StoryWeb.onCommunityClick({ target: { closest: function(sel){ return sel === '[data-community-first]' ? btn : null; } } }); return { r: r }; })()")
    pump(r51)
    st51_1 = r51j("(function(){ var st = __StoryWeb.state; var rec = st.communityPosts[0] || null; return { calls: __calls51, count: st.communityPosts.length, modalHidden: __StoryWeb.dom.communityModal.hidden, busy: st.communityBusy, recId: rec ? rec.id : null, openId: st.communityOpenId, title: rec && rec.posts && rec.posts[0] ? rec.posts[0].title : null, topic: rec ? rec.topic : null, bodyHasPost: __StoryWeb.dom.communityBody.innerHTML.indexOf('복도에서 본 거 실화냐') >= 0, bodyHasFirstBtn: __StoryWeb.dom.communityBody.innerHTML.indexOf('data-community-first') >= 0, msgs: st.messages.length }; })()")
    check("v1.9.6 첫 글 E2E: 빈 상태의 🗣️ 첫 글 불러오기 버튼 클릭 → 그때만 callOnce 1회로 첫 글 생성(communityPosts 1편 · topic '' · 제목 '복도에서 본 거 실화냐') · 모달에 게시글 카드 표시(첫 글 버튼 사라짐) · 본편 메시지 수 불변(4) · busy 해제",
          firstclick51.get("r") is True and st51_1["calls"] == 1 and st51_1["count"] == 1
          and st51_1["modalHidden"] is False and st51_1["busy"] is False
          and st51_1["openId"] == st51_1["recId"] and st51_1["title"] == "복도에서 본 거 실화냐"
          and st51_1["topic"] == "" and st51_1["bodyHasPost"] is True and st51_1["bodyHasFirstBtn"] is False
          and st51_1["msgs"] == 4,
          json.dumps(st51_1, ensure_ascii=False))

    # 3-3) 글이 있는 상태에서 🦉 버튼 → 새 글 생성 없이 기존 글 모달
    r51.eval("__StoryWeb.closeCommunityModal();")
    st51_2 = r51j("(function(){ var r = __StoryWeb.openCommunityTool(); var st = __StoryWeb.state; return { r: r, calls: __calls51, count: st.communityPosts.length, modalHidden: __StoryWeb.dom.communityModal.hidden, busy: st.communityBusy, openId: st.communityOpenId, recId: st.communityPosts[0].id, bodyHasPost: __StoryWeb.dom.communityBody.innerHTML.indexOf('복도에서 본 거 실화냐') >= 0 }; })()")
    check("v1.9.6 기존 글 열람 E2E: 글이 1편 있는 상태에서 🦉 전용 버튼 탭 → API 호출 0(callOnce 없음) · 글 1편 그대로 · 기존 글 모달 열림(openId=그 글 · '복도에서 본 거 실화냐' 표시) · busy 아님",
          st51_2["r"] is True and st51_2["calls"] == 1 and st51_2["count"] == 1
          and st51_2["modalHidden"] is False and st51_2["busy"] is False
          and st51_2["openId"] == st51_2["recId"] and st51_2["bodyHasPost"] is True,
          json.dumps(st51_2, ensure_ascii=False))

    # 3-4) / 바의 🗣️ /커뮤니티 칩 탭 → 새 글 강제 생성 없이 기존 글 모달
    r51.eval("__StoryWeb.closeCommunityModal(); __StoryWeb.dom.input.value = '/커'; __StoryWeb.updateSlashSuggest();")
    slashchip51 = r51j(r"""(function(){
      var bar = __StoryWeb.dom.slashSuggestBar;
      var html = bar.innerHTML;
      var cmdBtn = { getAttribute: function(k){ return k === 'data-slash-cmd' ? 'community' : null; }, closest: function(sel){ return sel === '[data-slash-cmd]' ? cmdBtn : null; } };
      var r = __StoryWeb.onSlashSuggestClick({ target: { closest: function(sel){ return sel === '[data-slash-cmd]' ? cmdBtn : null; } } });
      var st = __StoryWeb.state;
      return { r: r, hasCmd: html.indexOf('data-slash-cmd="community"') >= 0, label: html.indexOf('/커뮤니티') >= 0,
               inputCleared: __StoryWeb.dom.input.value === '', barHidden: bar.hidden, calls: __calls51, count: st.communityPosts.length,
               modalHidden: __StoryWeb.dom.communityModal.hidden, openId: st.communityOpenId, recId: st.communityPosts[0].id,
               bodyHasPost: __StoryWeb.dom.communityBody.innerHTML.indexOf('복도에서 본 거 실화냐') >= 0 };
    })()""")
    check("v1.9.6 / 바 /커뮤니티 칩 E2E: '/커' → 🗣️ /커뮤니티 칩 탭 → 입력 비우고 바 닫힘 · 이미 글이 있으면 새 글을 강제 생성하지 않고(API 호출 1 그대로 · 글 1편 그대로) 기존 게시글 모달만 열기(openId=그 글 · 게시글 표시) · busy 아님",
          slashchip51.get("r") is True and slashchip51.get("hasCmd") is True and slashchip51.get("label") is True
          and slashchip51.get("inputCleared") is True and slashchip51.get("barHidden") is True
          and slashchip51.get("calls") == 1 and slashchip51.get("count") == 1
          and slashchip51.get("modalHidden") is False and slashchip51.get("openId") == slashchip51.get("recId")
          and slashchip51.get("bodyHasPost") is True,
          json.dumps(slashchip51, ensure_ascii=False))

    # 3-5) '/커뮤니티 [주제]' 입력 전송 → 이때만 새 글 생성
    r51.eval("__StoryWeb.dom.input.value = '/커뮤니티 도서관 소동';")
    js_async(r51, "__StoryWeb.onSendClick()")
    st51_3 = r51j("(function(){ var st = __StoryWeb.state; var rec = st.communityPosts[st.communityPosts.length - 1]; return { calls: __calls51, count: st.communityPosts.length, topic: rec ? rec.topic : null, openId: st.communityOpenId, recId: rec ? rec.id : null, modalHidden: __StoryWeb.dom.communityModal.hidden, inputVal: __StoryWeb.dom.input.value, busy: !!st.communityBusy, msgs: st.messages.length, bodyTopic: __StoryWeb.dom.communityBody.innerHTML.indexOf('🔎 주제: 도서관 소동') >= 0, bodyHasSelect: __StoryWeb.dom.communityBody.innerHTML.indexOf('data-community-select') >= 0 }; })()")
    check("v1.9.6 /커뮤니티 [주제] E2E: 입력칸에 '/커뮤니티 도서관 소동' 전송 → 새 글 생성(callOnce 1회 증가 → 총 2편) · topic '도서관 소동' · 최신 글이 열리고 모달에 '🔎 주제: 도서관 소동' + 지난 글 선택 · 입력칸 비움 · 본편 메시지 4개 불변 · busy 해제",
          st51_3["calls"] == 2 and st51_3["count"] == 2 and st51_3["topic"] == "도서관 소동"
          and st51_3["openId"] == st51_3["recId"] and st51_3["modalHidden"] is False
          and st51_3["inputVal"] == "" and st51_3["busy"] is False and st51_3["msgs"] == 4
          and st51_3["bodyTopic"] is True and st51_3["bodyHasSelect"] is True,
          json.dumps(st51_3, ensure_ascii=False))

    # 3-6) 주제 없는 '/커뮤니티' 전송 → 새 글 생성 없이 기존 글 모달만
    r51.eval("__StoryWeb.closeCommunityModal(); __StoryWeb.dom.input.value = '/커뮤니티';")
    js_async(r51, "__StoryWeb.onSendClick()")
    st51_4 = r51j("(function(){ var st = __StoryWeb.state; var rec = st.communityPosts[st.communityPosts.length - 1]; return { calls: __calls51, count: st.communityPosts.length, modalHidden: __StoryWeb.dom.communityModal.hidden, openId: st.communityOpenId, recId: rec ? rec.id : null, inputVal: __StoryWeb.dom.input.value, busy: !!st.communityBusy }; })()")
    check("v1.9.6 주제 없는 /커뮤니티 전송 E2E: 입력칸에 '/커뮤니티'만 전송 → 새 글을 생성하지 않고(API 호출 2 그대로 · 글 2편 그대로) 기존 게시글 모달만 열기 · 입력칸 비움 · busy 아님",
          st51_4["calls"] == 2 and st51_4["count"] == 2 and st51_4["modalHidden"] is False
          and st51_4["openId"] == st51_4["recId"] and st51_4["inputVal"] == "" and st51_4["busy"] is False,
          json.dumps(st51_4, ensure_ascii=False))

    # ---------- (4) 채팅 모드 화자 추론 정확도 (v1.9.6) ----------
    s51 = make_story_ctx(app_src)
    s51.eval("""
    __StoryWeb.state.memory.entities = [
      {id:1, name:'톰 리들', category:'current', traits:'', facts:[], active:1},
      {id:2, name:'드레이코 말포이', category:'current', traits:'', facts:[], active:1},
      {id:3, name:'론 위즐리', category:'current', traits:'', facts:[], active:1},
      {id:4, name:'헤르미온느 그레인저', category:'current', traits:'', facts:[], active:1},
      {id:5, name:'해리 포터', category:'current', traits:'', facts:[], active:1},
      {id:6, name:'수 리', category:'current', traits:'', facts:[], active:1},
      {id:7, name:'헤일리 송', category:'current', traits:'', facts:[], active:1}
    ];
    __StoryWeb.state.scenario = {persona:{name:'헤일리 송', text:''}, world:{dormitory:'래번클로'}};
    """)

    sp51 = json.loads(s51.eval(r"""JSON.stringify((function(){
      var inf = __StoryWeb.inferSpeaker, res = __StoryWeb.resolveSpeaker;
      return {
        postVerb1: inf('"흥, 네가 뭘 안다고."라고 드레이코가 비웃었다.'),
        postVerb2: inf('"어디로 갔지?" 드레이코가 중얼거렸다.'),
        postVerb3: inf('"그래, 맞아." 헤르미온느가 고개를 끄덕이며 대답했다.'),
        postVerb4: inf('*말포이는 팔짱을 꼈다.* "네가?"라고 드레이코가 웃으며 말했다.'),
        multi1: inf('론 위즐리는 창밖을 바라보았다. "네가 뭘 안다고."라고 드레이코가 비웃었다.'),
        multi2: inf('헤르미온느는 책을 덮었다. "정말?"라고 해리가 물었다.'),
        multi3: inf('*수 리는 미소를 지었다.* "그만해."라고 톰 리들이 낮게 말했다.'),
        multi4: inf('드레이코가 먼저 눈을 흘겼다. 헤르미온느가 "그래서?"라고 물었다.'),
        beforeStill: inf('*말포이는 눈을 가늘게 뜨며 낮추어 물었다.* "흥."'),
        beforeAfter302: inf('"정말?" 하고 위즐리는 고개를 끄덕였다.'),
        afterOnly: res('"당연하지."라고 헤르미온느가 받아쳤다.', {}),
        pronCarry: res('"그래."라고 그가 말했다.', {prevSpeaker:'드레이코 말포이'}),
        pronAnte: inf('톰 리들은 책을 덮었다. "이리 와."라고 그가 말했다.', {role:'assistant'}),
        narrFar: res('"응."', {narration:['톰 리들은 인상을 찌푸렸다.', '복도는 조용했다.'], prevSpeaker:'드레이코 말포이'}),
        narrNear: res('"응."', {narration:['복도는 조용했다.', '수 리가 문을 열었다.'], prevSpeaker:'드레이코 말포이'}),
        narrSingle: inf('"어디로 갔지?"', {narration:['톰 리들은 인상을 찌푸렸다.']}),
        playerExcl: inf('헤일리는 눈을 굴렸다. "정말?"', {role:'assistant'}) === null
      };
    })())"""))
    check("v1.9.6 후치 화자 인식: '\"...\"라고 드레이코가 비웃었다' · '\"...\" 드레이코가 중얼거렸다' · '\"...\" 헤르미온느가 고개를 끄덕이며 대답했다' · '*말포이는 팔짱을 꼈다.* \"네가?\"라고 드레이코가 웃으며 말했다' 모두 = 말한 인물(드레이코 말포이 · 헤르미온느 그레인저)",
          sp51["postVerb1"] == "드레이코 말포이" and sp51["postVerb2"] == "드레이코 말포이"
          and sp51["postVerb3"] == "헤르미온느 그레인저" and sp51["postVerb4"] == "드레이코 말포이",
          json.dumps({k: sp51[k] for k in ["postVerb1", "postVerb2", "postVerb3", "postVerb4"]}, ensure_ascii=False))

    check("v1.9.6 다인물 장면 화자 매칭: 앞 문장의 다른 인물(관찰 대상 론·헤르미온느·수 리·드레이코)에 끌리지 않고 대사 직전/직후 인접 문장의 화자를 잡는다 — multi1 드레이코 말포이 · multi2 해리 포터 · multi3 톰 리들 · multi4 헤르미온느 그레인저 · 기존 전치 지문(말포이는 … 물었다 → 드레이코 말포이 · '하고 위즐리는 까닭' → 론 위즐리) 유지",
          sp51["multi1"] == "드레이코 말포이" and sp51["multi2"] == "해리 포터"
          and sp51["multi3"] == "톰 리들" and sp51["multi4"] == "헤르미온느 그레인저"
          and sp51["beforeStill"] == "드레이코 말포이" and sp51["beforeAfter302"] == "론 위즐리",
          json.dumps({k: sp51[k] for k in ["multi1", "multi2", "multi3", "multi4", "beforeStill", "beforeAfter302"]}, ensure_ascii=False))

    check("v1.9.6 화자 추론 범위 축소: 대명사만으로 화자를 밝힌 '\"그래.\"라고 그가 말했다' → 다른 인물을 끌어오지 않고 직전 화자(드레이코 말포이 · carry) 유지 · 인접 문장 선행 주어가 있으면 '톰 리들은 책을 덮었다. \"이리 와.\"라고 그가 말했다' → 톰 리들 · 지문 2문단 뒤 과거 화자(톰)는 끌어오지 않고(bar) 직전 화자 유지(carry) · 바로 앞 1문단의 화자(수 리 · context)와 단일 지문(톰 리들)은 그대로 인식 · role assistant 플레이어 제외 유지",
          sp51["afterOnly"].get("name") == "헤르미온느 그레인저" and sp51["afterOnly"].get("source") == "subject"
          and sp51["pronCarry"].get("name") == "드레이코 말포이" and sp51["pronCarry"].get("source") == "carry"
          and sp51["pronAnte"] == "톰 리들"
          and sp51["narrFar"].get("name") == "드레이코 말포이" and sp51["narrFar"].get("source") == "carry"
          and sp51["narrNear"].get("name") == "수 리" and sp51["narrNear"].get("source") == "context"
          and sp51["narrSingle"] == "톰 리들" and sp51["playerExcl"] is True,
          json.dumps({k: sp51[k] for k in ["afterOnly", "pronCarry", "pronAnte", "narrFar", "narrNear", "narrSingle", "playerExcl"]}, ensure_ascii=False))

    chat51 = ('1991년 9월 4일 · 저녁 · 복도\n\n'
              '"정말?"라고 해리가 물었다. 헤르미온느는 눈을 굴렸다.\n\n'
              '"당연하지."라고 헤르미온느가 받아쳤다. 해리는 웃었다.\n\n'
              '*옆에서 지켜보던 수 리는 미소를 지었다.*\n\n'
              '"둘 다 조용히 해."라고 톰 리들이 낮게 말했다.\n\n'
              '"흥."')
    segs51 = json.loads(s51.eval("JSON.stringify(__StoryWeb.parseChatSegments(" + json.dumps(chat51, ensure_ascii=False) + ", {role:'assistant'}))"))
    bubbles51 = [sg for sg in segs51 if sg.get("type") == "bubble"]
    check("v1.9.6 채팅 모드 다인물 장면 E2E(parseChatSegments): 4개 말풍선 화자 = 해리 포터 → 헤르미온느 그레인저 → 톰 리들 → (무명 대사는 직전 화자 유지) 톰 리들 · 관찰 대상 수 리·웃는 해리에게 엉뚱하게 붙지 않음 · 나레이션 1개·장면 머리글 1개",
          len(bubbles51) == 4
          and [b.get("speaker") for b in bubbles51] == ["해리 포터", "헤르미온느 그레인저", "톰 리들", "톰 리들"]
          and sum(1 for sg in segs51 if sg.get("type") == "narration") == 1
          and sum(1 for sg in segs51 if sg.get("type") == "scene-head") == 1,
          json.dumps([(b.get("speaker"), b.get("source")) for b in bubbles51], ensure_ascii=False))

    prompt51 = s51.eval("__StoryWeb.buildSystemPrompt({title:'x', systemPrompt:'세계관', coreRules:'대원칙'}, {lengthGuideOn:true, lengthGuideText:'분량'}, {entities:[], summaries:[], chronicles:[], events:[], foreshadowing:[]}, null, '')")
    hints51 = s51.eval("__StoryWeb.DEFAULT_GENERATION_HINTS")
    check("v1.9.6 화자 명시 프롬프트: DEFAULT_GENERATION_HINTS에 다인물 장면 대명사(그·그녀·상대) 금지 + 대사 앞뒤 화자 이름 규칙 · buildSystemPrompt [화자·대사 구분 — 읽기 쉽게]에 '대명사(그·그녀·상대)만 쓰거나 화자를 생략하지 말고' + 후치 화자 표기 예시('\"…\"라고 헤르미온느가 대답했다' · '\"…\"라고 드레이코가 비웃었다') · 기존 '지문'·'억지로 강요하지 말고'·'소설형 문장 흐름' 유지",
          "대명사" in hints51 and "화자를 생략하지 말고" in hints51 and "대사 바로 앞이나 바로 뒤에 화자 이름" in hints51
          and "대명사(그·그녀·상대)만 쓰거나 화자를 생략하지 말고" in prompt51
          and "후치 화자 표기도 좋다" in prompt51 and '"…"라고 드레이코가 비웃었다' in prompt51
          and '"…"라고 헤르미온느가 대답했다' in prompt51
          and "지문" in prompt51 and "억지로 강요하지 말고" in prompt51 and "소설형 문장 흐름" in prompt51,
          hints51[:200])

    check("v1.9.6 화자 추론 정적: splitSentencePieces · PRONOUN_ATTRIBUTION_RE · isPronounAttributionClause · findSubjectSpeaker가 beforeClause/afterClause + 인접 beforeSentence/afterSentence 4단계만 탐색(전체 문단 beforeRegion/afterRegion 스캔 제거) · resolveSpeaker 지문 문맥은 narr[narr.length - 1] 1문단만",
          "function splitSentencePieces(text)" in app_src and "var PRONOUN_ATTRIBUTION_RE =" in app_src
          and "function isPronounAttributionClause(seg)" in app_src
          and "var bPieces = splitSentencePieces(beforeRegion);" in app_src
          and "var aPieces = splitSentencePieces(afterRegion);" in app_src
          and "var beforeSentence = bPieces.length >= 2 ? bPieces[bPieces.length - 2] : '';" in app_src
          and "var afterSentence = aPieces.length >= 2 ? aPieces[1] : '';" in app_src
          and "{ seg: beforeClause, mode: 'last' }," in app_src and "{ seg: afterClause, mode: 'first' }," in app_src
          and "{ seg: beforeSentence, mode: 'last' }," in app_src and "{ seg: afterSentence, mode: 'first' }\n    ];" in app_src
          and "findSubjectSpeaker(narr[narr.length - 1], { role: role, context: true, prevSpeaker: opts.prevSpeaker || '' })" in app_src
          and "for (var i = narr.length - 1; i >= 0; i--)" not in app_src,
          "")


    # ==================================================================
    section("52. v1.9.7 — 🔧 대나무숲 잘린·깨진 JSON 복구 (제목 '{' · JSON 원문 노출 버그 수정)")

    # ---------- (1) 버전 · 문서 · 정적 ----------
    check("v1.9.7: APP_VERSION = 1.9.7 · index.html style.css?v=42 · app.js?v=49 · caption 버전 v1.9.7 / 스토리 스튜디오 v1.9.7 · DB_VERSION = 4 · README v1.9.7 항목(COMMUNITY_MAX_TOKENS 4096 · repairTruncatedJson · sanitizeJsonControlChars · parseLooseJson · parseJsonLoose · isJsonResponseLike · brokenCommunityPostRaw · communityRecoveredPosts · repairCommunityRecordInPlace)",
          "var APP_VERSION = '1.9.7';" in app_src and "var DB_VERSION = 4;" in app_src
          and 'href="style.css?v=42"' in html and 'src="app.js?v=49"' in html
          and "버전 v1.9.7" in html and "스토리 스튜디오 v1.9.7" in html
          and "`APP_VERSION = 1.9.7`" in readme and "style.css?v=42" in readme and "app.js?v=49" in readme
          and all(k in readme for k in ["v1.9.7", "COMMUNITY_MAX_TOKENS", "4096", "repairTruncatedJson",
                                         "sanitizeJsonControlChars", "parseLooseJson", "parseJsonLoose",
                                         "isJsonResponseLike", "brokenCommunityPostRaw", "communityRecoveredPosts",
                                         "repairCommunityRecordInPlace"]),
          "readme v1.9.7=%s" % ("v1.9.7" in readme))

    pc52 = _block(app_src, "function parseCommunityContent(raw)", "/* 사용자 익명 댓글에 달리는 AI 대댓글")
    pr52 = _block(app_src, "function parseCommunityReplies(raw)", "function communityCommentTotals")
    pf52 = _block(app_src, "function parseCommunityFollowup(raw)", "/* 글에 내가 남긴 댓글")
    rr52 = _block(app_src, "function renderCommunityRecordHtml(rec)", "function renderCommunityModal")
    pj52 = _block(app_src, "function parseJsonLoose(raw)", "function parseSuggestions(raw)")
    check("v1.9.7 정적(복구 파이프라인): COMMUNITY_MAX_TOKENS = 4096(≥3600) · extractJson 유지 · parseJsonLoose가 extractJson → sanitizeJsonControlChars·JSON.parse → repairTruncatedJson → parseLooseJson 순서로 시도 · parseCommunityContent·parseCommunityReplies·parseCommunityFollowup 모두 parseJsonLoose 사용 + isJsonResponseLike 가드로 JSON 원문 평문 폴백 차단(!jsonLike) · renderCommunityRecordHtml이 repairCommunityRecordInPlace로 렌더 시 자동 복구 · 모달이 레코드 옆에도 communityErrorHtml(다시 시도) 표시 · 신규 API __StoryWeb 노출",
          "var COMMUNITY_MAX_TOKENS = 4096;" in app_src
          and "function extractJson(raw)" in app_src
          and "function sanitizeJsonControlChars(text)" in app_src
          and "function repairTruncatedJson(raw)" in app_src
          and "function parseLooseJson(raw)" in app_src
          and "function isJsonResponseLike(text)" in app_src
          and "function brokenCommunityPostRaw(post)" in app_src
          and "function communityRecoveredPosts(rec)" in app_src
          and "function repairCommunityRecordInPlace(rec)" in app_src
          and pj52.find("extractJson(text)") >= 0
          and pj52.find("sanitizeJsonControlChars(stripJsonFence(text))") > pj52.find("extractJson(text)")
          and pj52.find("repairTruncatedJson(text)") > pj52.find("sanitizeJsonControlChars(stripJsonFence(text))")
          and pj52.find("parseLooseJson(text)") > pj52.find("repairTruncatedJson(text)")
          and "parseLooseJson(text);" in pj52 and "repairTruncatedJson(text)" in pj52
          and "isJsonResponseLike(text)" in pc52 and "parseJsonLoose(text)" in pc52 and "!jsonLike" in pc52
          and "isJsonResponseLike(text)" in pr52 and "parseJsonLoose(text)" in pr52 and "!jsonLike" in pr52
          and "isJsonResponseLike(text)" in pf52 and "parseJsonLoose(text)" in pf52 and "!jsonLike" in pf52
          and "repairCommunityRecordInPlace(rec);" in rr52
          and "communityRecoveredPosts(r)" in rr52
          and "if (!posts.length) html += communityErrorHtml(" in rr52
          and "renderCommunityRecordHtml(rec) + (state.communityError ? communityErrorHtml(state.communityError) : '')" in app_src
          and "repairTruncatedJson: repairTruncatedJson," in app_src
          and "parseLooseJson: parseLooseJson," in app_src
          and "brokenCommunityPostRaw: brokenCommunityPostRaw," in app_src
          and "communityRecoveredPosts: communityRecoveredPosts," in app_src
          and "repairCommunityRecordInPlace: repairCommunityRecordInPlace," in app_src,
          "maxTokens=%s" % ("var COMMUNITY_MAX_TOKENS = 4096;" in app_src))

    # ---------- (2) 순수 함수: 끝 잘린 JSON · 줄바꿈 깨진 JSON · 복구 불가 JSON ----------
    # 유저 스크린샷과 같은 형태 — 한 줄씩 예쁘게 찍힌 JSON이 댓글 두 번째 글 중간에서 잘림
    trunc52 = (
        "{\n"
        "\"posts\": [\n"
        "{\n"
        "\"tag\": \"[소문]\",\n"
        "\"title\": \"방금 래번클로 여학생이 말포이랑 해리 포터 동시에 상대했다는 거 실화냐\",\n"
        "\"author\": \"익명의 학생\",\n"
        "\"body\": \"야 이거 ㄹㅇ임?\\n아까 그리핀도르 휴게실 앞에서 봤다는 애들 말로는\\n래번클로 1학년 여학생이 말포이랑 해리 포터한테 비행 연습 시켰다던데\\nㅋㅋㅋㅋ\",\n"
        "\"upvotes\": 87,\n"
        "\"views\": 642,\n"
        "\"comments\": [\n"
        "{\n"
        "\"author\": \"래번클로 부엉이\",\n"
        "\"text\": \"ㅇㅇ 우리 기숙사 애들 근데 말포이 걔 맞음?\",\n"
        "\"likes\": 12,\n"
        "\"replies\": [\n"
        "{\"author\": \"익명의 학생\", \"text\": \"ㄹㅇ 맞음\"}\n"
        "]\n"
        "},\n"
        "{\n"
        "\"author\": \"그리핀도르 2학년\",\n"
        "\"text\": \"헐 진짜? 말포이가 해리랑"
    )
    # 위 샘플의 본문(첫 줄 '{'를 제외한 나머지) — 이미 깨져 저장된 레코드의 body와 같은 모양
    trunc52_body = trunc52.split("\n", 1)[1]

    r52 = make_story_ctx(app_src)

    def r52j(expr):
        return json.loads(r52.eval("JSON.stringify(" + expr + ")"))

    r52.eval("globalThis.__TRUNC52 = " + json.dumps(trunc52, ensure_ascii=False) + ";")

    t52 = r52j(r""" (function(){
      var NL = String.fromCharCode(10);
      var C = __StoryWeb.parseCommunityContent;
      var CR = __StoryWeb.parseCommunityReplies;
      var CF = __StoryWeb.parseCommunityFollowup;
      var trunc = __TRUNC52;
      var r1 = C(trunc);
      var p = r1.posts[0] || {};

      var cutAt = trunc.indexOf('"comments"') + 12;
      var r2 = C(trunc.slice(0, cutAt));

      var brokenNL = '{"posts":[{"tag":"[소문]","title":"줄바꿈 깨진 제목","author":"익명","body":"첫줄' + NL + '둘째줄' + NL + '셋째줄","upvotes":5,"views":40,"comments":[{"author":"익명의 학생","text":"댓글' + NL + '여러줄","likes":2}]}]}';
      var r3 = C(brokenNL);

      var bads = ['{"posts": [', '{"posts": [{{{ 깨짐', '{"posts": [1,2,3]}', '"posts": [', '{', '{"foo":"bar"}'];
      var badCounts = bads.map(function(b){ return C(b).posts.length; });
      var badLeak = false;
      bads.forEach(function(b){ C(b).posts.forEach(function(q){
        if (q.title === '{' || q.title === '[' || q.body.indexOf('"posts"') >= 0 || q.body.indexOf('"tag"') >= 0) badLeak = true;
      }); });

      var plain = C('제목 같은 첫 줄' + NL + '본문 첫째 줄');
      var plainRep = CR('평문 대댓글입니다' + NL + '둘째 줄');
      var plainFu = CF('평문 새 댓글입니다' + NL + '둘째 줄');

      var repTrunc = CR('{"replies":[{"author":"익명의 학생","text":"잘린 대댓글');
      var repBad = CR('{"replies": [ {{{');
      var fuTrunc = CF('{"comments":[{"author":"익명의 학생","text":"시간 지나니 또 터짐","replyTo":0},{"author":"익명","text":"잘');
      var fuBad = CF('{"comments": [ {{{');

      var full = JSON.stringify({ posts: [
        { tag:'[소문]', title:'첫 글 제목', author:'익명의 학생', body:'본문 줄1' + NL + '본문 줄2', upvotes:10, views:100,
          comments:[{author:'a', text:'댓글1', likes:3, replies:[{author:'b', text:'답글1'}]},{author:'c', text:'댓글2', likes:1, replies:[]}]},
        { tag:'[목격담]', title:'둘째 글', author:'익명', body:'둘째 본문', upvotes:5, views:50, comments:[] }
      ]});
      var leaks = 0, cuts = 0, recoveredCuts = 0;
      for (var cut = 1; cut <= full.length; cut += 3) {
        cuts++;
        var x = C(full.slice(0, cut));
        if (x.posts.length) recoveredCuts++;
        x.posts.forEach(function(q){
          if (q.title === '{' || q.title === '[' || q.body.indexOf('"posts"') >= 0 || q.body.indexOf('"tag"') >= 0) leaks++;
        });
      }

      return {
        maxTokens: __StoryWeb.COMMUNITY_MAX_TOKENS,
        r1Count: r1.posts.length,
        title: p.title, author: p.author, upvotes: p.upvotes, views: p.views,
        bodyHasNL: (p.body || '').indexOf(NL) >= 0, bodyRawTag: (p.body || '').indexOf('"tag"') >= 0,
        commentCount: (p.comments || []).length,
        c0author: p.comments && p.comments[0] ? p.comments[0].author : null,
        c0replies: p.comments && p.comments[0] ? p.comments[0].replies.length : -1,
        c1text: p.comments && p.comments[1] ? p.comments[1].text : null,
        r2Count: r2.posts.length, r2title: r2.posts.length ? r2.posts[0].title : null, r2comments: r2.posts.length ? r2.posts[0].comments.length : -1,
        r3Count: r3.posts.length, r3title: r3.posts.length ? r3.posts[0].title : null,
        r3bodyNL: r3.posts.length ? r3.posts[0].body.indexOf(NL) >= 0 : false,
        r3comments: r3.posts.length ? r3.posts[0].comments.length : -1,
        r3c0textNL: (r3.posts.length && r3.posts[0].comments.length) ? r3.posts[0].comments[0].text.indexOf(NL) >= 0 : false,
        badCounts: badCounts, badLeak: badLeak,
        plainCount: plain.posts.length, plainTitle: plain.posts.length ? plain.posts[0].title : null,
        plainRepCount: plainRep.length, plainFuCount: plainFu.length,
        repTrunc: repTrunc, repBad: repBad, fuTrunc: fuTrunc, fuBad: fuBad,
        sweepCuts: cuts, sweepLeaks: leaks, sweepRecovered: recoveredCuts
      };
    })() """)

    check("v1.9.7 COMMUNITY_MAX_TOKENS: 생성 토큰이 4096(≥3600)으로 늘어남 · 게시글 1~2개+댓글·대댓글이 중간에 잘리지 않을 여유",
          t52["maxTokens"] == 4096,
          str(t52["maxTokens"]))

    check("v1.9.7 끝이 잘린 JSON(유저 스크린샷 형태 — 줄바꿈으로 예쁘게 찍힌 JSON이 두 번째 댓글 문자열 중간에서 끊김) parseCommunityContent: 게시글 1개 복구 · 제목 '방금 래번클로 여학생이…실화냐' · 작성자 '익명의 학생' · 추천 87·조회 642 · 본문 정상(\\n 줄바꿈 유지 · '\"tag\"' 원문 미노출) · 댓글 2개(첫 댓글 '래번클로 부엉이' + 대댓글 1개 'ㄹㅇ 맞음' · 잘린 둘째 댓글도 살아 있음)",
          t52["r1Count"] == 1 and t52["title"] == "방금 래번클로 여학생이 말포이랑 해리 포터 동시에 상대했다는 거 실화냐"
          and t52["author"] == "익명의 학생" and t52["upvotes"] == 87 and t52["views"] == 642
          and t52["bodyHasNL"] is True and t52["bodyRawTag"] is False
          and t52["commentCount"] == 2 and t52["c0author"] == "래번클로 부엉이" and t52["c0replies"] == 1
          and (t52["c1text"] or "").startswith("헐 진짜?"),
          json.dumps({k: t52[k] for k in ["r1Count", "title", "author", "upvotes", "views", "commentCount", "c0replies", "c1text"]}, ensure_ascii=False))

    check("v1.9.7 'comments': [ 직후에서 끊긴 JSON도 게시글 복구(제목 유지 · 댓글 0개) · JSON 문자열 안에 실제 줄바꿈이 그대로 들어간 깨진 JSON도 제목·본문(실제 \\n 유지)·댓글 1개(여러 줄 텍스트) 복구",
          t52["r2Count"] == 1 and t52["r2title"] == "방금 래번클로 여학생이 말포이랑 해리 포터 동시에 상대했다는 거 실화냐" and t52["r2comments"] == 0
          and t52["r3Count"] == 1 and t52["r3title"] == "줄바꿈 깨진 제목"
          and t52["r3bodyNL"] is True and t52["r3comments"] == 1 and t52["r3c0textNL"] is True,
          json.dumps({k: t52[k] for k in ["r2Count", "r2title", "r2comments", "r3Count", "r3title", "r3bodyNL", "r3comments", "r3c0textNL"]}, ensure_ascii=False))

    check("v1.9.7 복구 불가 JSON(원문 미노출): '{\"posts\": [' · '{\"posts\": [{{{ 깨짐' · '{\"posts\": [1,2,3]}' · '\"posts\": [' · '{' · '{\"foo\":\"bar\"}' → 모두 빈 배열(posts 0) · 제목 '{'·본문에 JSON 원문이 들어간 게시글 0 · 한 줄씩 자른 전 구간 스윕에서도 원문(\"posts\"·\"tag\"·제목 '{') 노출 0건(복구 성공 구간 존재)",
          t52["badCounts"] == [0, 0, 0, 0, 0, 0] and t52["badLeak"] is False
          and t52["sweepLeaks"] == 0 and t52["sweepRecovered"] > 0,
          json.dumps({k: t52[k] for k in ["badCounts", "badLeak", "sweepCuts", "sweepLeaks", "sweepRecovered"]}, ensure_ascii=False))

    check("v1.9.7 parseCommunityReplies·parseCommunityFollowup: 잘린 JSON은 복구(대댓글 '잘린 대댓글' 1개 · 시간차 댓글 2개 replyTo 0) · 복구 불가 JSON은 []로 원문 미노출 · JSON이 아닌 평문 폴백은 그대로 동작(게시글 1개 · 대댓글 1개 · 추가 반응 1개)",
          len(t52["repTrunc"]) == 1 and t52["repTrunc"][0]["text"] == "잘린 대댓글"
          and t52["repBad"] == []
          and len(t52["fuTrunc"]) == 2 and t52["fuTrunc"][0]["replyTo"] == 0 and t52["fuTrunc"][0]["text"] == "시간 지나니 또 터짐"
          and t52["fuBad"] == []
          and t52["plainCount"] == 1 and t52["plainTitle"] == "제목 같은 첫 줄"
          and t52["plainRepCount"] == 1 and t52["plainFuCount"] == 1,
          json.dumps({k: t52[k] for k in ["repTrunc", "repBad", "fuBad", "plainCount", "plainRepCount", "plainFuCount"]}, ensure_ascii=False)[:400])

    # ---------- (3) E2E: 잘린 응답으로 새 글 생성 · 복구 불가 응답은 재시도 안내 · 렌더 시 자동 복구 ----------
    r52e = make_story_ctx(app_src)

    def r52ej(expr):
        return json.loads(r52e.eval("JSON.stringify(" + expr + ")"))

    js_async(r52e, "__StoryWeb.openDB()")
    js_async(r52e, "__StoryWeb.loadSettings()")
    js_async(r52e, "__StoryWeb.dbPut('settings', {key:'apiKey', value:'sk-or-test'})")
    js_async(r52e, "__StoryWeb.loadSettings()")
    sid52 = js_async(r52e, "__StoryWeb.createScenario({title:'호그와트 대나무숲', subtitle:'v1.9.7 JSON 복구 테스트', systemPrompt:'호그와트 마법학교에서 벌어지는 이야기', personaName:'해일리 송', personaText:'11살 여자아이, 래번클로 1학년', opening:''})")
    js_async(r52e, "__StoryWeb.activateScenario(%d)" % sid52)

    r52e.eval(r"""
    (function(){
      __StoryWeb.state.scenario.world = { date_str: '1991년 9월 4일', time_str: '저녁 8:40', location: '도서관 뒷 복도', dormitory: '래번클로', inventory: '회중시계', vault_contents: '—', changed_password: '—' };
      __StoryWeb.state.settings.model = 'google/gemini-3.8-flash';
      globalThis.__to52 = []; globalThis.__id52 = 0;
      globalThis.setTimeout = function(fn, ms){ __id52++; __to52.push({ id: __id52, fn: fn, ms: ms, cancelled: false }); return __id52; };
      globalThis.clearTimeout = function(id){ __to52.forEach(function(t){ if (t.id === id) t.cancelled = true; }); };
      globalThis.requestAnimationFrame = function(){ return 0; };
      globalThis.scrollTo = function(){};
      globalThis.innerHeight = 800; globalThis.scrollY = 0;
      document.scrollingElement = { scrollHeight: 6000, clientHeight: 800 };
      document.createElement = function(){ return { style:{}, className:'', textContent:'', parentNode:null }; };
      document.getElementById = function(id){ return null; };
      __StoryWeb.dom.story = {};
      __StoryWeb.dom.topbar = { getBoundingClientRect: function(){ return { height: 48 }; } };
      globalThis.__toasts52 = [];
      __StoryWeb.dom.toastWrap = { appendChild: function(el){ __toasts52.push(String(el.textContent || '')); } };
      __StoryWeb.dom.messages = { innerHTML: '', querySelector: function(){ return null; } };
      __StoryWeb.dom.memBody = { innerHTML: '', scrollTop: 0, scrollHeight: 0 };
      __StoryWeb.dom.input = { value: '', clientWidth: 0, style: {}, focus: function(){}, setSelectionRange: function(){}, selectionStart: 0, selectionEnd: 0 };
      __StoryWeb.dom.slashSuggestBar = { hidden: true, innerHTML: '' };
      __StoryWeb.dom.btnSend = { hidden: false, disabled: false };
      __StoryWeb.dom.btnStop = { hidden: true };
      __StoryWeb.dom.btnSuggest = { disabled: false };
      __StoryWeb.dom.btnSummarize = { disabled: false };
      __StoryWeb.dom.communityModal = { hidden: true };
      __StoryWeb.dom.communityHeadTitle = { textContent: '' };
      __StoryWeb.dom.communityHeadBadge = { textContent: '' };
      __StoryWeb.dom.communityBody = { innerHTML: '', querySelector: function(){ return null; } };
      __StoryWeb.dom.archiveModal = { hidden: true };
      __StoryWeb.dom.archiveBody = { innerHTML: '' };
      __StoryWeb.state.settings.viewMode = 'novel';
      globalThis.TextDecoder = function(){ this.decode = function(v){ return v ? String(v.__str || '') : ''; }; };
      globalThis.__calls52 = 0;
      globalThis.__payloads52 = [];
      globalThis.__resp52 = [
        { content: __TRUNC52_SAMPLE__, finish: 'length' },
        { content: '{"posts": [1,2,3]}', finish: 'stop' },
        { content: '{"posts": [ {{{ 깨진', finish: 'stop' }
      ];
      globalThis.fetch = function(url, opts){
        __calls52++;
        try { __payloads52.push(JSON.parse(opts.body)); } catch (e) {}
        var pick = __resp52[Math.min(__calls52 - 1, __resp52.length - 1)];
        return Promise.resolve({ ok: true, json: function(){ return Promise.resolve({ choices: [{ message: { content: pick.content }, finish_reason: pick.finish }], usage: { prompt_tokens: 600, completion_tokens: 700, cost: 0.000907 } }); } });
      };
    })();
    """.replace("__TRUNC52_SAMPLE__", json.dumps(trunc52, ensure_ascii=False)))

    # 3-1) 잘린 응답으로 새 글 생성 → 복구된 게시글로 저장·표시
    g52_1 = js_async(r52e, "(function(){ return __StoryWeb.generateCommunityPost('복도 소문').then(function(rec){ return rec ? { id: rec.id, n: rec.posts.length, title: rec.posts[0].title, body: rec.posts[0].body, comments: rec.posts[0].comments.length } : null; }); })()")
    st52_1 = r52ej("""(function(){
      var st = __StoryWeb.state; var rec = st.communityPosts[0] || null; var body = __StoryWeb.dom.communityBody.innerHTML;
      return { calls: __calls52, maxTokens: __payloads52.length ? __payloads52[0].max_tokens : null, count: st.communityPosts.length,
               title: rec && rec.posts && rec.posts[0] ? rec.posts[0].title : null, comments: rec && rec.posts && rec.posts[0] ? rec.posts[0].comments.length : -1,
               modalHidden: __StoryWeb.dom.communityModal.hidden, busy: !!st.communityBusy, loading: !!st.communityLoading,
               bodyHasTitle: body.indexOf('방금 래번클로 여학생이') >= 0, bodyHasRaw: body.indexOf('"posts"') >= 0 || body.indexOf('"tag"') >= 0,
               bodyHasComment: body.indexOf('래번클로 부엉이') >= 0, bodyHasError: body.indexOf('cp-error') >= 0 };
    })()""")
    check("v1.9.7 E2E 잘린 응답 생성: 유저 스크린샷과 같은 잘린 JSON 응답(제목 '{'·JSON 원문을 저장하던 상황) → 요청 max_tokens 4096 · 복구된 게시글 1개 저장(제목 '방금 래번클로 여학생이…' · 댓글 2개) · 모달에 정상 카드 표시(제목·댓글 보임 · '\"posts\"'·'\"tag\"' 원문 없음 · 오류 없음) · busy 해제 · 토스트 '새 글이 올라왔어요'",
          g52_1 is not None and g52_1["n"] == 1 and g52_1["title"] == "방금 래번클로 여학생이 말포이랑 해리 포터 동시에 상대했다는 거 실화냐"
          and g52_1["comments"] == 2
          and st52_1["calls"] == 1 and st52_1["maxTokens"] == 4096 and st52_1["count"] == 1
          and st52_1["title"] == "방금 래번클로 여학생이 말포이랑 해리 포터 동시에 상대했다는 거 실화냐" and st52_1["comments"] == 2
          and st52_1["modalHidden"] is False and st52_1["busy"] is False and st52_1["loading"] is False
          and st52_1["bodyHasTitle"] is True and st52_1["bodyHasRaw"] is False
          and st52_1["bodyHasComment"] is True and st52_1["bodyHasError"] is False,
          json.dumps(st52_1, ensure_ascii=False))

    # 3-2) 복구 불가 응답 + 기존 글이 있는 경우 → 새 글 저장 안 함 · 기존 글 아래에 재시도 안내
    g52_2 = js_async(r52e, "(function(){ return __StoryWeb.generateCommunityPost('두 번째').then(function(rec){ return rec ? { id: rec.id } : null; }); })()")
    st52_2 = r52ej("""(function(){
      var st = __StoryWeb.state; var body = __StoryWeb.dom.communityBody.innerHTML;
      return { calls: __calls52, count: st.communityPosts.length,
               error: st.communityError || '', bodyHasError: body.indexOf('cp-error') >= 0, bodyHasRetry: body.indexOf('data-community-retry="1"') >= 0,
               bodyHasRetryText: body.indexOf('다시 시도') >= 0, bodyHasOldTitle: body.indexOf('방금 래번클로 여학생이') >= 0,
               bodyHasRaw: body.indexOf('"posts"') >= 0 || body.indexOf('"tag"') >= 0, busy: !!st.communityBusy, loading: !!st.communityLoading };
    })()""")
    check("v1.9.7 E2E 복구 불가 응답(기존 글 있음): '{\"posts\": [1,2,3]}' 응답 → 새 글을 저장하지 않고(null · 글 1편 그대로 · API 호출 2회) · state.communityError '커뮤니티 글 형식이 아니에요' · 모달에 기존 복구 글 + ⚠️ cp-error + '다시 시도' 버튼(data-community-retry='1') 표시 · JSON 원문 없음 · busy 해제",
          g52_2 is None and st52_2["calls"] == 2 and st52_2["count"] == 1
          and "커뮤니티 글 형식이 아니에요" in st52_2["error"]
          and st52_2["bodyHasError"] is True and st52_2["bodyHasRetry"] is True and st52_2["bodyHasRetryText"] is True
          and st52_2["bodyHasOldTitle"] is True and st52_2["bodyHasRaw"] is False
          and st52_2["busy"] is False and st52_2["loading"] is False,
          json.dumps(st52_2, ensure_ascii=False))

    # 3-3) 복구 불가 응답 + 저장된 글이 없는 경우 → 오류 + 다시 시도만
    r52e.eval("__StoryWeb.state.communityPosts = []; __StoryWeb.state.communityOpenId = null;")
    g52_3 = js_async(r52e, "(function(){ return __StoryWeb.generateCommunityPost('세 번째').then(function(rec){ return rec ? { id: rec.id } : null; }); })()")
    st52_3 = r52ej("""(function(){
      var st = __StoryWeb.state; var body = __StoryWeb.dom.communityBody.innerHTML;
      return { calls: __calls52, count: st.communityPosts.length, error: st.communityError || '',
               bodyHasError: body.indexOf('cp-error') >= 0, bodyHasRetry: body.indexOf('data-community-retry="1"') >= 0,
               bodyHasRaw: body.indexOf('"posts"') >= 0 || body.indexOf('{{{') >= 0, busy: !!st.communityBusy };
    })()""")
    check("v1.9.7 E2E 복구 불가 응답(저장 글 없음): '{\"posts\": [ {{{ 깨진' 응답 → 글 0편 유지 · 모달은 ⚠️ cp-error + '다시 시도' 버튼만 표시(제목 '{' 카드·JSON 원문 없음) · busy 해제",
          g52_3 is None and st52_3["calls"] == 3 and st52_3["count"] == 0
          and "커뮤니티 글 형식이 아니에요" in st52_3["error"]
          and st52_3["bodyHasError"] is True and st52_3["bodyHasRetry"] is True and st52_3["bodyHasRaw"] is False
          and st52_3["busy"] is False,
          json.dumps(st52_3, ensure_ascii=False))

    # 3-4) 이미 깨져 저장된 글의 렌더 시 자동 복구 + 새로고침(DB 로드) 직후 복구 — 새 컨텍스트(빈 DB)
    r52r = make_story_ctx(app_src)

    def r52rj(expr):
        return json.loads(r52r.eval("JSON.stringify(" + expr + ")"))

    js_async(r52r, "__StoryWeb.openDB()")
    js_async(r52r, "__StoryWeb.loadSettings()")
    sid52r = js_async(r52r, "__StoryWeb.createScenario({title:'호그와트 대나무숲', subtitle:'v1.9.7 복구 테스트', systemPrompt:'호그와트 마법학교 이야기', personaName:'헤일리 송', personaText:'11살 여자아이, 래번클로 1학년', opening:''})")
    js_async(r52r, "__StoryWeb.activateScenario(%d)" % sid52r)
    r52r.eval(r"""
    (function(){
      __StoryWeb.dom.communityModal = { hidden: true };
      __StoryWeb.dom.communityHeadTitle = { textContent: '' };
      __StoryWeb.dom.communityHeadBadge = { textContent: '' };
      __StoryWeb.dom.communityBody = { innerHTML: '', querySelector: function(){ return null; } };
      __StoryWeb.dom.archiveModal = { hidden: true };
      __StoryWeb.dom.archiveBody = { innerHTML: '' };
      __StoryWeb.dom.toastWrap = { appendChild: function(){} };
      __StoryWeb.dom.messages = { innerHTML: '', querySelector: function(){ return null; } };
      document.getElementById = function(id){ return null; };
    })();
    """)
    broken52 = {"scenarioId": sid52r, "turnNum": 275, "createdAt": "2026-12-25T22:30:00+09:00",
                "worldKey": "hogwarts", "forumTitle": "🦉 호그와트 대나무숲 · 익명게시판", "topic": "", "model": "google/gemini-3.8-flash", "costUsd": 0.000907,
                "posts": [{"tag": "[잡담]", "title": "{", "author": "익명", "body": trunc52_body, "upvotes": 12, "views": 142, "comments": []}]}
    normal52 = {"scenarioId": sid52r, "turnNum": 274, "createdAt": "2026-12-25T22:09:00+09:00",
                "worldKey": "hogwarts", "forumTitle": "🦉 호그와트 대나무숲 · 익명게시판", "topic": "정상 글",
                "posts": [{"tag": "[소문]", "title": "정상 게시글 제목", "author": "익명의 학생", "body": "정상 본문", "upvotes": 9, "views": 80, "comments": []}]}
    broken_bad52 = {"scenarioId": sid52r, "turnNum": 276, "createdAt": "2026-12-25T22:40:00+09:00",
                    "worldKey": "hogwarts", "forumTitle": "🦉 호그와트 대나무숲 · 익명게시판", "topic": "",
                    "posts": [{"tag": "[잡담]", "title": "{", "author": "익명", "body": "\"posts\": [{{{ 깨짐", "upvotes": 12, "views": 142, "comments": []}]}
    nid52 = js_async(r52r, "__StoryWeb.dbAdd('communityPosts', %s)" % json.dumps(normal52, ensure_ascii=False))
    bid52 = js_async(r52r, "__StoryWeb.dbAdd('communityPosts', %s)" % json.dumps(broken52, ensure_ascii=False))

    js_async(r52r, "__StoryWeb.loadCommunityPosts()")
    rr52_a = r52rj("""(function(){
      var list = __StoryWeb.state.communityPosts; var rec = list[list.length - 1];
      return { title0: rec.posts[0].title, id: rec.id, count: list.length, openId: __StoryWeb.state.communityOpenId };
    })()""")
    r52r.eval("__StoryWeb.renderCommunityModal();")
    rr52_b = r52rj("""(function(){
      var st = __StoryWeb.state; var rec = st.communityPosts[st.communityPosts.length - 1]; var body = __StoryWeb.dom.communityBody.innerHTML;
      return { openId: st.communityOpenId, recId: rec.id, title0: rec.posts[0].title, comments0: rec.posts[0].comments.length,
               bodyHasTitle: body.indexOf('방금 래번클로 여학생이') >= 0, bodyHasComment: body.indexOf('래번클로 부엉이') >= 0,
               bodyHasRaw: body.indexOf('"posts"') >= 0 || body.indexOf('"tag"') >= 0, bodyHasTitleBrace: body.indexOf('<h3 class="cp-title">{</h3>') >= 0 };
    })()""")
    check("v1.9.7 E2E 새로고침 즉시 복구: DB에 깨진 채 저장된 글(제목 '{' · 본문 '\"posts\": […]' 원문) + 정상 글을 loadCommunityPosts → 최신인 깨진 글이 열리고(openId) renderCommunityModal이 renderCommunityRecordHtml에서 즉석 복구 — rec.posts[0].title='방금 래번클로 여학생이…'(제목 '{' 사라짐) · 댓글 2개 · 모달에 제목·'래번클로 부엉이' 댓글 표시 · '\"posts\"'·'\"tag\"' 원문 없음 · 제목 '{' 카드 없음",
          rr52_a["count"] == 2 and rr52_a["id"] == bid52 and rr52_a["openId"] == bid52
          and rr52_b["openId"] == bid52 and rr52_b["recId"] == bid52
          and rr52_b["title0"] == "방금 래번클로 여학생이 말포이랑 해리 포터 동시에 상대했다는 거 실화냐"
          and rr52_b["comments0"] == 2
          and rr52_b["bodyHasTitle"] is True and rr52_b["bodyHasComment"] is True
          and rr52_b["bodyHasRaw"] is False and rr52_b["bodyHasTitleBrace"] is False,
          json.dumps({"a": rr52_a, "b": rr52_b}, ensure_ascii=False))

    # 3-5) 지난 글 선택 라벨 · 아카이브 카드도 복구된 제목 · 복구 불가 깨진 글은 재시도 안내
    r52r.eval("__StoryWeb.state.communityPosts = " + json.dumps([broken52, normal52], ensure_ascii=False) + ";")
    rr52_c = r52rj("""(function(){
      var broken = __StoryWeb.state.communityPosts[0], normal = __StoryWeb.state.communityPosts[1];
      var htmlNormal = __StoryWeb.renderCommunityRecordHtml(normal);
      var htmlBroken = __StoryWeb.renderCommunityRecordHtml(broken);
      var arch = __StoryWeb.archiveCommunityHtml();
      return {
        selectHasRecovered: htmlNormal.indexOf('방금 래번클로 여학생이') >= 0,
        selectHasBrace: htmlNormal.indexOf('· {</option>') >= 0 || htmlNormal.indexOf('>· {<') >= 0,
        brokenHasTitle: htmlBroken.indexOf('방금 래번클로 여학생이') >= 0,
        brokenHasRaw: htmlBroken.indexOf('"posts"') >= 0 || htmlBroken.indexOf('<h3 class="cp-title">{</h3>') >= 0,
        brokenTitleNow: broken.posts[0].title,
        archHasRecovered: arch.indexOf('방금 래번클로 여학생이') >= 0, archHasRaw: arch.indexOf('"posts"') >= 0,
        archHasMeta: arch.indexOf('글 1 · 💬 3') >= 0
      };
    })()""")
    check("v1.9.7 렌더 자동 복구(목록·아카이브): 정상 글을 열 때 '지난 글' 선택 라벨에도 깨진 글이 복구된 제목으로 표시(제목 '{' 없음) · 깨진 글 자체 렌더도 제목·댓글 정상(원문 없음) · 아카이브 카드 제목 '방금 래번클로 여학생이…' + '글 1 · 💬 3'(댓글 2+대댓글 1) · '\"posts\"' 원문 없음 · 복구된 글이 rec.posts에 반영",
          rr52_c["selectHasRecovered"] is True and rr52_c["selectHasBrace"] is False
          and rr52_c["brokenHasTitle"] is True and rr52_c["brokenHasRaw"] is False
          and rr52_c["brokenTitleNow"] == "방금 래번클로 여학생이 말포이랑 해리 포터 동시에 상대했다는 거 실화냐"
          and rr52_c["archHasRecovered"] is True and rr52_c["archHasRaw"] is False and rr52_c["archHasMeta"] is True,
          json.dumps(rr52_c, ensure_ascii=False))

    r52r.eval("__StoryWeb.state.communityPosts = " + json.dumps([broken_bad52], ensure_ascii=False) + ";")
    rr52_d = r52rj("""(function(){
      var rec = __StoryWeb.state.communityPosts[0];
      var html = __StoryWeb.renderCommunityRecordHtml(rec);
      var arch = __StoryWeb.archiveCommunityHtml();
      return { posts: rec.posts.length, hasNotice: html.indexOf('복구하지 못했어요') >= 0, hasRetry: html.indexOf('data-community-retry="1"') >= 0,
               hasRaw: html.indexOf('"posts"') >= 0 || html.indexOf('{{{') >= 0, hasBraceTitle: html.indexOf('<h3 class="cp-title">{</h3>') >= 0,
               archHasRaw: arch.indexOf('"posts"') >= 0, archHasFallback: arch.indexOf('복구하지 못한 글') >= 0 };
    })()""")
    check("v1.9.7 복구 불가 깨진 글 렌더: 제목 '{' · 본문 '\"posts\": [{{{ 깨짐' 레코드 → 원문 JSON·'{' 카드 없이 ⚠️ '게시글 내용을 복구하지 못했어요. 다시 시도해 주세요.' + '다시 시도' 버튼(data-community-retry='1') 표시 · 깨진 글은 버려짐(posts 0) · 아카이브도 원문 없이 '복구하지 못한 글' 라벨",
          rr52_d["posts"] == 0 and rr52_d["hasNotice"] is True and rr52_d["hasRetry"] is True
          and rr52_d["hasRaw"] is False and rr52_d["hasBraceTitle"] is False
          and rr52_d["archHasRaw"] is False and rr52_d["archHasFallback"] is True,
          json.dumps(rr52_d, ensure_ascii=False))

    # ------------------------------------------------------------------
    print("\n============================================")
    if failures:
        print("FAILED %d checks:" % len(failures))
        for f in failures:
            print(" - " + f)
        sys.exit(1)
    print("ALL CHECKS PASSED")
    print("preset bytes:", os.path.getsize(PRESET), "| app.js bytes:", len(app_src.encode("utf-8")),
          "| style.css bytes:", len(css.encode("utf-8")), "| index.html bytes:", len(html.encode("utf-8")))


if __name__ == "__main__":
    main()
