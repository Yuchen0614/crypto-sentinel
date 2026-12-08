/* dq.js — 資料品質檢查器（Data Quality）
   ════════════════════════════════════════════════════════════════════
   只做「擋掉壞資料」與「標示過舊」，不改變任何計算邏輯。
   所有檢查結果寫到 SENTINEL.dq（除錯用），畫面上用不影響版面的小標籤呈現。

   使用方式（各資料入口呼叫）：
     SENTINEL.dq.px(v, key)        → 價格 ≤ 0、NaN、Infinity 回 '—'，並記錄
     SENTINEL.dq.stale(panelId, ts, expectedMs)  → 快照超過 2×expectedMs 加「資料過舊」標籤
     SENTINEL.dq.empty(panelId, arr) → 陣列長度 0 但面板還在顯示成功 → 標「無資料」
   ════════════════════════════════════════════════════════════════════ */
'use strict';
(function (w) {
  const S = w.SENTINEL = w.SENTINEL || {};
  const DQ = S.dq = {
    issues: [],          // 最近 200 筆問題
    stale: {},           // panelId → {ts, expectedMs, flagged}
    empty: {},           // panelId → true
    counts: { px: 0, stale: 0, empty: 0 }
  };

  function push(kind, msg, detail) {
    DQ.issues.push({ kind: kind, ts: Date.now(), msg: msg, detail: detail || null });
    if (DQ.issues.length > 200) DQ.issues.shift();
    DQ.counts[kind] = (DQ.counts[kind] || 0) + 1;
  }

  /* ── 價格檢查 ────────────────────────────────────────── */
  DQ.px = function (v, key) {
    const n = (typeof v === 'number') ? v : parseFloat(v);
    if (isFinite(n) && n > 0) return n;
    if (v === null || v === undefined || v === '' || isNaN(v)) return null; // 本來就沒值，不算問題
    push('px', '價格異常：' + (key || '?') + ' = ' + v, { key: key, value: v });
    return null;
  };

  /* ── 過期快照標籤 ────────────────────────────────────── */
  /* 找到面板標題列：優先往上找最近的 .panel 裡的 .panel-head；
     找不到才退回元素自己（不然 badge 會被插進內容區、下次渲染就被洗掉） */
  function headOf(el) {
    if (!el) return null;
    if (el.querySelector) {
      const own = el.querySelector('.panel-head');
      if (own) return own;
    }
    const panel = el.closest ? el.closest('.panel') : null;
    if (panel) {
      const h = panel.querySelector('.panel-head');
      if (h) return h;
    }
    return el;
  }
  function badge(panelId, cls, text, title) {
    let el = document.getElementById(panelId);
    if (!el) return;
    const head = headOf(el);
    if (!head) return;
    let b = head.querySelector('.dq-badge[data-dq="' + cls + '"]');
    if (!b) {
      b = document.createElement('span');
      b.className = 'dq-badge ' + cls;
      b.setAttribute('data-dq', cls);
      b.style.cssText = 'font-size:10px;padding:1px 5px;border-radius:3px;margin-left:6px;white-space:nowrap;';
      head.appendChild(b);
    }
    b.textContent = text;
    b.title = title || text;
    if (cls === 'stale') b.style.background = '#f6465d22'; else b.style.background = '#88888822';
  }
  function clearBadge(panelId, cls) {
    const el = document.getElementById(panelId);
    if (!el) return;
    const head = headOf(el);
    if (!head) return;
    const b = head.querySelector('.dq-badge[data-dq="' + cls + '"]');
    if (b) b.remove();
  }

  /* stale(panelId, ts, expectedMs)：ts 是快照的時間戳（ms），expectedMs 是預期間隔。
     超過 2 倍就在面板加「資料過舊」標籤；恢復正常時自動移除。 */
  DQ.stale = function (panelId, ts, expectedMs) {
    if (!ts || !isFinite(ts)) return false;
    const age = Date.now() - ts;
    const isStale = age > expectedMs * 2;
    DQ.stale[panelId] = { ts: ts, expectedMs: expectedMs, flagged: isStale };
    if (isStale) {
      const h = Math.round(age / 3600e3);
      badge(panelId, 'stale', '資料過舊', '快照時間 ' + new Date(ts).toLocaleString('zh-TW') + '（' + h + ' 小時前，預期間隔 ' + Math.round(expectedMs / 3600e3) + ' 小時）');
      push('stale', panelId + ' 快照過舊（' + h + 'h 前）', { panelId: panelId, ts: ts });
    } else {
      clearBadge(panelId, 'stale');
    }
    return isStale;
  };

  /* empty(panelId, arr)：陣列長度 0 標「無資料」，有資料時自動移除。 */
  DQ.empty = function (panelId, arr) {
    const isEmpty = !arr || arr.length === 0;
    DQ.empty[panelId] = isEmpty;
    if (isEmpty) {
      badge(panelId, 'empty', '無資料', '這個面板目前沒有資料');
      push('empty', panelId + ' 無資料', { panelId: panelId });
    } else {
      clearBadge(panelId, 'empty');
    }
    return isEmpty;
  };

  /* 除錯：印出最近問題 */
  DQ.report = function () {
    return {
      counts: DQ.counts,
      recent: DQ.issues.slice(-20),
      stale: DQ.stale,
      empty: DQ.empty
    };
  };
})(window);
