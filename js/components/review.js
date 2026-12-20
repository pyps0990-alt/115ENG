// 逐題檢討：一次只顯示一題，可以前後翻，最後一題按「完成檢討」
import { esc } from '../util.js';
import { icon } from '../icons.js';
import { store } from '../storage.js';

// items: [{ html, mount?(el) }]；emptyText：沒有題目要檢討時顯示的文字
// modes：[{ label, items }]，有的話在標題下面顯示切換鈕（例如「答錯 3｜全部 25」），一開始用第 start 個
export function mountReview(host, { title, items: itemsIn, modes = null, start = 0, emptyText = '這次全部答對，沒有需要檢討的題目。', onDone, onExit }) {
  let i = 0;
  let m = start;
  let items = modes ? modes[m].items : itemsIn;
  let seen = new Set([0]); // 看過的題目（換檢討範圍時重算）
  const box = document.createElement('div');
  box.className = 'review';
  host.replaceChildren(box);

  // 換題：捲到標題卡（題號點看得到），已經在畫面裡就不動
  // 換題：進度列一直黏在上方；題目開頭如果被捲到進度列底下，捲回來讓題目從頭看
  const scrollTop = () => {
    const t = box.querySelector('.review-top'), b = box.querySelector('[data-body]');
    if (!t || !b) return;
    const off = t.getBoundingClientRect().bottom + 8, top = b.getBoundingClientRect().top;
    if (top < off) scrollBy({ top: top - off });
  };
  const draw = () => {
    const n = items.length;
    const last = i >= n - 1;
    seen.add(i);
    const left = n - seen.size;
    box.innerHTML = `
      <div class="review-intro">
        <h2>${esc(title)}</h2>
        ${modes ? `<div class="seg review-seg" role="group" aria-label="檢討範圍">${modes.map((x, k) => `<button type="button" data-mode="${k}" aria-pressed="${k === m}">${esc(x.label)}</button>`).join('')}</div>` : ''}
      </div>
      <div class="card review-top">
        <div class="review-head">
          <button class="btn small ghost" type="button" data-exit>${icon.back} 離開檢討</button>
          ${n ? `<span class="review-count">第 ${i + 1} / ${n} 題${n > 1 ? `<small>${left ? `還有 ${left} 題沒看` : '全部看過了'}</small>` : ''}</span>` : ''}
        </div>
        ${n > 1 && n <= 40 ? `<ol class="review-dots" aria-label="題目：${n - left} 題看過、${left} 題還沒看">${items.map((_, k) => `<li><button type="button" data-goto="${k}" class="${k === i ? 'now' : seen.has(k) ? 'seen' : ''}" aria-label="第 ${k + 1} 題${k === i ? '（目前）' : seen.has(k) ? '（看過）' : '（還沒看）'}"${k === i ? ' aria-current="step"' : ''}></button></li>`).join('')}</ol>`
        : n > 40 ? `<div class="review-bar"><span style="--w:${(seen.size / n) * 100}%"></span></div>` : ''}
      </div>
      <div class="review-body" data-body>${n ? items[i].html : `<div class="empty"><div class="big">${icon.check}</div><p>${esc(emptyText)}</p></div>`}</div>
      <div class="review-nav">
        ${n ? `<button class="btn ghost" type="button" data-prev ${i === 0 ? 'disabled' : ''}>${icon.back} 上一題</button>` : '<span></span>'}
        <button class="btn primary" type="button" data-next>${last ? `${icon.check} 完成檢討` : `下一題 ${icon.arrowR}`}</button>
      </div>`;
    if (n && items[i].mount) items[i].mount(box.querySelector('[data-body]'));
    box.querySelector('[data-exit]').onclick = () => onExit?.();
    box.querySelectorAll('[data-mode]').forEach((b) => b.addEventListener('click', () => { m = Number(b.dataset.mode); items = modes[m].items; i = 0; seen = new Set([0]); draw(); }));
    box.querySelectorAll('[data-goto]').forEach((b) => b.addEventListener('click', () => { i = Number(b.dataset.goto); draw(); box.querySelector(`[data-goto="${i}"]`)?.focus(); }));
    box.querySelector('[data-prev]')?.addEventListener('click', () => { i--; draw(); scrollTop(); });
    box.querySelector('[data-next]').onclick = () => {
      if (last) { onDone?.(); return; }
      i++; draw(); scrollTop();
    };
  };
  draw();
}

// 第一次正式測驗檢討完：記在裝置上，也寫回 Firestore（換裝置也記得）
export function completeReview(unit) {
  store.setReviewed(unit);
  import('../firebase.js')
    .then((fb) => fb.markReviewed((store.student() || {}).key, unit))
    .catch((e) => console.warn('Firestore 檢討紀錄寫入失敗', e));
}
