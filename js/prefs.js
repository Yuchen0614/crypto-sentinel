/* prefs.js — 狀態保存與還原（大規模優化 C 核心）
   目的：切頁回來＝你離開前的畫面。用 localStorage 的 cs.ui.* 保存，
   網址參數優先（?symbol=ETHUSDT 會蓋過還原值），SENTINEL.resetUiPrefs() 可清掉。
   不要改變任何現有邏輯，只做「保存」與「還原」。 */
(function (w) {
  'use strict';
  const S = w.SENTINEL = w.SENTINEL || {};
  const NS = 'cs.ui.';
  const P = S.prefs = {
    get(k, dflt) {
      try {
        const v = localStorage.getItem(NS + k);
        return v === null ? dflt : JSON.parse(v);
      } catch (e) { return dflt; }
    },
    set(k, v) {
      try { localStorage.setItem(NS + k, JSON.stringify(v)); } catch (e) {}
    },
    del(k) { try { localStorage.removeItem(NS + k); } catch (e) {} },
    keys() {
      const out = [];
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (k && k.startsWith(NS)) out.push(k.slice(NS.length));
      }
      return out;
    },
    clear() {
      P.keys().forEach(k => P.del(k));
    }
  };

  /* 網址參數優先：?symbol=XXX 會蓋過還原值 */
  P.urlParam = function (name) {
    const m = new URLSearchParams(location.search).get(name);
    return m || null;
  };

  /* 還原一個欄位：如果網址有參數就用參數，否則用保存值，再否則用預設 */
  P.restore = function (key, urlName, dflt) {
    const u = P.urlParam(urlName || key);
    if (u !== null) return u;
    const saved = P.get(key, null);
    return saved !== null ? saved : dflt;
  };

  /* 儲存一個欄位（在變更時呼叫） */
  P.save = function (key, value) {
    P.set(key, value);
  };

  /* 捲動位置保存/還原（用元素 id 或 selector） */
  P.saveScroll = function (id) {
    const el = document.getElementById(id) || document.querySelector(id);
    if (el) P.set('scroll.' + id, el.scrollTop);
  };
  P.restoreScroll = function (id) {
    const el = document.getElementById(id) || document.querySelector(id);
    const v = P.get('scroll.' + id, 0);
    if (el && v) el.scrollTop = v;
  };

  /* 綁定一個 input/select 的變更事件，自動保存 */
  P.bind = function (el, key, evt) {
    if (!el) return;
    const e = evt || 'change';
    el.addEventListener(e, () => {
      const v = el.type === 'checkbox' ? el.checked : el.value;
      P.save(key, v);
    });
    // 還原
    const saved = P.get(key, null);
    if (saved !== null) {
      if (el.type === 'checkbox') el.checked = saved;
      else el.value = saved;
    }
  };

  /* 綁定一個分段鈕（.seg button）的點擊，自動保存 */
  P.bindSeg = function (container, key, attr) {
    if (!container) return;
    const a = attr || 'data-v';
    container.addEventListener('click', e => {
      const b = e.target.closest('button');
      if (!b) return;
      P.save(key, b.getAttribute(a) || b.textContent.trim());
    });
    // 還原
    const saved = P.get(key, null);
    if (saved !== null) {
      const btn = container.querySelector('button[' + a + '="' + saved + '"]') ||
        Array.from(container.querySelectorAll('button')).find(b => b.textContent.trim() === saved);
      if (btn) btn.click();
    }
  };

  /* 全域快捷鍵（1~5 切頁、/ 聚焦搜尋、Esc 關彈窗） */
  P.bindKeys = function () {
    document.addEventListener('keydown', e => {
      if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return;
      const pages = ['index.html', 'onchain.html', 'signals.html', 'report.html', 'orders.html'];
      if (e.key >= '1' && e.key <= '5') {
        const i = parseInt(e.key) - 1;
        if (pages[i] && !location.pathname.endsWith(pages[i])) {
          location.href = pages[i];
        }
      } else if (e.key === '/') {
        const q = document.querySelector('input[type=search], input[placeholder*="搜尋"], input[placeholder*="搜索"]');
        if (q) { e.preventDefault(); q.focus(); }
      }
    });
  };

  /* 自動綁定：頁面載入後執行 */
  P.auto = function () {
    // 還原捲動位置
    ['col-b', 'col-c', 'oc-page', 'sg-page', 'rpRoot'].forEach(id => {
      P.restoreScroll(id);
      const el = document.getElementById(id);
      if (el) el.addEventListener('scroll', () => P.saveScroll(id), { passive: true });
    });
    // 綁定快捷鍵
    P.bindKeys();
  };

  /* 清除所有偏好 */
  S.resetUiPrefs = function () {
    P.clear();
    location.reload();
  };

  /* 列出所有偏好（除錯用） */
  S.uiPrefs = function () {
    const out = {};
    P.keys().forEach(k => { out[k] = P.get(k); });
    return out;
  };

  // 自動啟動
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', P.auto);
  } else {
    P.auto();
  }
})(window);
