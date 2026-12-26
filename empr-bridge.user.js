// ==UserScript==
// @name         empr 加速桥 · AtomGit 直链
// @namespace    https://ytpdre.github.io/empr/
// @version      1.2.1
// @description  让 empr / empr2 GLB 浏览器通过 AtomGit 镜像以 HTTP Range 高速取流；AtomGit 直链无 CORS，本脚本用 GM_xmlhttpRequest 绕过并校验长度。
// @author       marvis
// @match        https://ytpdre.github.io/*
// @match        https://atomgit.com/aztcd/motion/pages/*
// @match        https://*.atomgit.net/*
// @grant        GM_xmlhttpRequest
// @grant        unsafeWindow
// @connect      atomgit.com
// @connect      *.atomgit.com
// @connect      gitcode.com
// @connect      *.gitcode.com
// @connect      atomgit.net
// @connect      *.atomgit.net
// @updateURL    https://ytpdre.github.io/empr2/empr-bridge.user.js
// @downloadURL  https://ytpdre.github.io/empr2/empr-bridge.user.js
// @run-at       document-start
// @noframes
// ==/UserScript==

(function () {
  'use strict';

  const VERSION = '1.2.1';
  const W = (typeof unsafeWindow !== 'undefined' && unsafeWindow) ? unsafeWindow : window;
  const D = W.document;

  // 已有更新的桥实例则不覆盖（旧标签页重复注入时保护）
  if (W.__emprBridge && W.__emprBridge.version) return;

  const CONNECT = ['atomgit.com', '*.atomgit.com', 'gitcode.com', '*.gitcode.com', 'atomgit.net', '*.atomgit.net'];

  function hostOf(url) {
    try { return new URL(url, location.href).hostname; } catch (e) { return ''; }
  }
  function granted(host) {
    if (!host) return false;
    return CONNECT.some(p => p === host || (p.startsWith('*.') && host.endsWith(p.slice(1))));
  }

  function fetchRange(url, start, end, timeout) {
    const t = timeout || 60000;
    const want = end - start + 1;
    return new Promise((resolve, reject) => {
      try {
        if (typeof GM_xmlhttpRequest !== 'function') {
          reject(new Error('GM_xmlhttpRequest 不可用（@grant 未生效或管理器不支持，如部分手机端扩展）'));
          return;
        }
        const host = hostOf(url);
        if (!granted(host)) {
          // 缺 @connect 时的失败最常见，直接把原因抛给页面，便于状态栏显示
          reject(new Error('未授权域名 ' + host + '（脚本 @connect 未覆盖）'));
          return;
        }
        GM_xmlhttpRequest({
          method: 'GET',
          url: url,
          headers: { Range: 'bytes=' + start + '-' + end },
          responseType: 'arraybuffer',
          timeout: t,
          onload(res) {
            if (res.status !== 206 && res.status !== 200) {
              reject(new Error('HTTP ' + res.status));
              return;
            }
            const buf = res.response;
            if (!buf || !buf.byteLength) { reject(new Error('空响应')); return; }
            if (buf.byteLength !== want) {
              reject(new Error('长度不符 ' + buf.byteLength + '/' + want));
              return;
            }
            resolve(buf);
          },
          onerror() { reject(new Error('网络错误（可能是 @connect 未覆盖跳转域名）')); },
          ontimeout() { reject(new Error('超时')); },
          onabort() { reject(new Error('中止')); }
        });
      } catch (e) { reject(e); }
    });
  }

  const bridge = {
    version: VERSION,
    name: 'empr-bridge',
    supports: true,
    connect: CONNECT,
    fetchRange: fetchRange,
    probe: async function (urls) {
      for (const u of urls) {
        try {
          const ab = await fetchRange(u, 0, 0, 15000);
          if (ab && ab.byteLength === 1) return u;
        } catch (e) { /* 试下一个 */ }
      }
      return null;
    }
  };

  // 兼容 Tampermonkey / Violentmonkey / Userscripts：优先定义到页面上下文
  let ok = false;
  try {
    Object.defineProperty(W, '__emprBridge', { value: bridge, writable: true, configurable: true });
    ok = true;
  } catch (e) { ok = false; }
  if (!ok) {
    try { W.__emprBridge = bridge; ok = true; } catch (e) { ok = false; }
  }
  if (!ok) {
    try { window.__emprBridge = bridge; ok = true; } catch (e) { ok = false; }
  }

  // 页面若已先启动，靠事件 + 全局标记让它重新检测；页面也会轮询兜底
  try {
    if (D && D.documentElement) D.documentElement.setAttribute('data-empr-bridge', VERSION);
    const ev = new (W.CustomEvent || CustomEvent)('empr-bridge-ready', { detail: { version: VERSION } });
    (D || document).dispatchEvent(ev);
  } catch (e) { /* 忽略 */ }

  console.log('[empr bridge] ready v' + VERSION + (ok ? '' : '（但未能写入页面上下文！）'));
})();