// ==UserScript==
// @name         empr 加速桥 · AtomGit 直链
// @namespace    https://ytpdre.github.io/empr/
// @version      1.0.1
// @description  让 empr GLB 浏览器通过 AtomGit 镜像以 HTTP Range 高速取流；AtomGit 直链无 CORS，本脚本用 GM_xmlhttpRequest 绕过并校验长度。
// @author       marvis
// @match        https://ytpdre.github.io/empr/*
// @match        https://*.atomgit.net/motion/*
// @match        https://*.atomgit.net/*
// @match        https://atomgit.com/aztcd/motion/pages/empr*
// @grant        GM_xmlhttpRequest
// @grant        unsafeWindow
// @connect      atomgit.com
// @connect      file-cdn.gitcode.com
// @connect      raw.atomgit.com
// @run-at       document-start
// @noframes
// ==/UserScript==

(function () {
  'use strict';

  const W = typeof unsafeWindow !== 'undefined' ? unsafeWindow : window;
  if (W.__emprBridge && W.__emprBridge.version) return;

  const CONNECT = ['atomgit.com', 'file-cdn.gitcode.com', 'raw.atomgit.com'];

  function fetchRange(url, start, end, timeout) {
    const t = timeout || 60000;
    const want = end - start + 1;
    return new Promise((resolve, reject) => {
      try {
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
          onerror() { reject(new Error('网络错误')); },
          ontimeout() { reject(new Error('超时')); },
          onabort() { reject(new Error('中止')); }
        });
      } catch (e) { reject(e); }
    });
  }

  const bridge = {
    version: '1.0.0',
    supports: true,
    connect: CONNECT,
    fetchRange: fetchRange,
    /* 便捷：从 url 列表里挑第一个可用的做一次 1 字节探测 */
    probe: async function (urls) {
      for (const u of urls) {
        try {
          const ab = await fetchRange(u, 0, 0, 15000);
          if (ab && ab.byteLength === 1) return u;
        } catch (e) { /* 下一个 */ }
      }
      return null;
    }
  };

  try {
    Object.defineProperty(W, '__emprBridge', { value: bridge, writable: false, configurable: false });
  } catch (e) {
    W.__emprBridge = bridge;
  }
  console.log('[empr bridge] ready v' + bridge.version);
})();
