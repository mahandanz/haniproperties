/* ============================================================
   Hani Properties — unit photos in the tap-to-open rows
   unit-pics.js  |  v1.1 (29 Nov 2026) - finds pic2/pic3 in the folder

   Used by the area pages (EN + BM), commercial.html, land.html
   and search.html. Each unit row carries the CSV "image" value in
   <div class="row-pics" data-pics="...">. Nothing is downloaded
   until the visitor taps the row open; then up to MAX photos load.
   No photos (or a broken link) -> the /images/update.png placeholder.
   Tap a photo to see it full screen (swipe / arrows / Esc).
   ============================================================ */
(function () {
  const MAX = 3;
  const PLACEHOLDER = '/images/update.png';
  const BM = document.documentElement.lang === 'ms';
  const T = BM
    ? { close: 'Tutup', prev: 'Gambar sebelum', next: 'Gambar seterusnya', photo: 'Gambar' }
    : { close: 'Close', prev: 'Previous photo', next: 'Next photo', photo: 'Photo' };

  /* Same rules as the old photo cards: "|" between photos; a bare file name
     (e.g. "2.jpg") uses the folder of the photo before it. */
  function list(raw) {
    raw = String(raw || '').trim();
    const out = [];
    let base = '';
    if (raw && raw !== '-') {
      raw.split('|').forEach(p => {
        p = p.trim();
        if (!p) return;
        if (!/^https?:\/\//i.test(p) && p.charAt(0) !== '/') p = p.indexOf('/') < 0 && base ? base + p : '/' + p;
        base = p.slice(0, p.lastIndexOf('/') + 1);
        out.push(p);
      });
    }
    return out.length ? out.slice(0, MAX) : [PLACEHOLDER];
  }

  function css() {
    const s = document.createElement('style');
    s.textContent = `
      .row-pics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;margin:0 0 12px}
      .row-pics:empty{display:none}
      .row-pics.one{grid-template-columns:minmax(0,1fr);max-width:150px}
      .row-pic{display:block;width:100%;aspect-ratio:4/3;padding:0;border:0;border-radius:8px;overflow:hidden;background:#f0ede8;cursor:zoom-in}
      .row-pic img{display:block;width:100%;height:100%;object-fit:cover}
      .row-pics.one .row-pic img{object-fit:contain}
      .pv{position:fixed;inset:0;z-index:500;background:rgba(12,12,10,.92);display:flex;align-items:center;justify-content:center;touch-action:pan-y}
      .pv[hidden]{display:none}
      .pv img{max-width:94vw;max-height:84vh;border-radius:6px;object-fit:contain;user-select:none}
      .pv button{position:absolute;border:0;background:rgba(255,255,255,.14);color:#fff;font-size:22px;width:44px;height:44px;border-radius:50%;cursor:pointer}
      .pv button:hover{background:rgba(255,255,255,.26)}
      .pv .pv-x{top:14px;right:14px;font-size:17px}
      .pv .pv-p{left:12px;top:50%;transform:translateY(-50%)}
      .pv .pv-n{right:12px;top:50%;transform:translateY(-50%)}
      .pv .pv-c{position:absolute;bottom:18px;left:0;right:0;text-align:center;color:rgba(255,255,255,.75);font:600 13px 'DM Sans',sans-serif}
    `;
    document.head.appendChild(s);
  }

  /* ── Full-screen viewer ── */
  let pv, pvImg, pvCount, pvList = [], pvAt = 0, touchX = null;
  function viewer() {
    if (pv) return;
    pv = document.createElement('div');
    pv.className = 'pv'; pv.hidden = true;
    pv.setAttribute('role', 'dialog'); pv.setAttribute('aria-modal', 'true');
    pv.innerHTML =
      `<img alt=""><button type="button" class="pv-x" aria-label="${T.close}">✕</button>` +
      `<button type="button" class="pv-p" aria-label="${T.prev}">‹</button>` +
      `<button type="button" class="pv-n" aria-label="${T.next}">›</button><div class="pv-c"></div>`;
    document.body.appendChild(pv);
    pvImg = pv.querySelector('img'); pvCount = pv.querySelector('.pv-c');
    pvImg.onerror = () => { pvImg.onerror = null; pvImg.src = PLACEHOLDER; };
    pv.querySelector('.pv-x').onclick = close;
    pv.querySelector('.pv-p').onclick = e => { e.stopPropagation(); step(-1); };
    pv.querySelector('.pv-n').onclick = e => { e.stopPropagation(); step(1); };
    pv.addEventListener('click', e => { if (e.target === pv) close(); });
    pv.addEventListener('touchstart', e => { touchX = e.touches[0].clientX; }, { passive: true });
    pv.addEventListener('touchend', e => {
      if (touchX === null) return;
      const dx = e.changedTouches[0].clientX - touchX; touchX = null;
      if (Math.abs(dx) > 40) step(dx < 0 ? 1 : -1);
    });
    document.addEventListener('keydown', e => {
      if (pv.hidden) return;
      if (e.key === 'Escape') close();
      else if (e.key === 'ArrowLeft') step(-1);
      else if (e.key === 'ArrowRight') step(1);
    });
  }
  function show() {
    pvImg.src = pvList[pvAt];
    const many = pvList.length > 1;
    pv.querySelector('.pv-p').hidden = !many;
    pv.querySelector('.pv-n').hidden = !many;
    pvCount.textContent = many ? `${pvAt + 1} / ${pvList.length}` : '';
  }
  function step(d) { pvAt = (pvAt + d + pvList.length) % pvList.length; show(); }
  function open(listArr, at) {
    viewer(); pvList = listArr; pvAt = at; show();
    pv.hidden = false; document.documentElement.style.overflow = 'hidden';
  }
  function close() { pv.hidden = true; document.documentElement.style.overflow = ''; }

  /* ── Fill a row's photo strip the first time it opens ── */
  function fill(card) {
    const box = card && card.querySelector('.row-pics');
    if (!box || box.dataset.done) return;
    box.dataset.done = '1';
    const pics = list(box.dataset.pics);
    const alt = ((card.querySelector('.card-name') || {}).textContent || '').trim();
    box.classList.toggle('one', pics.length === 1);
    box.innerHTML = pics.map((src, i) =>
      `<button type="button" class="row-pic" data-i="${i}" aria-label="${T.photo} ${i + 1}">` +
      `<img src="${src.replace(/"/g, '&quot;')}" alt="${alt.replace(/"/g, '&quot;')}" ` +
      `onerror="this.onerror=null;this.src='${PLACEHOLDER}'"></button>`).join('');
    box.querySelectorAll('.row-pic').forEach(b => {
      b.onclick = () => open(pics, +b.dataset.i);
    });
    if (pics[0] !== PLACEHOLDER) more(box, pics, alt);
  }

  /* The CSV usually lists only pic1.jpg, but the folder may also hold
     pic2.jpg, pic3.jpg... (same idea as the old lightbox.js). Try the next
     numbers one by one and add each photo that exists, up to MAX. */
  function more(box, pics, alt) {
    const m = pics[pics.length - 1].match(/^(.*?)(\d+)(\.[a-z0-9]+)$/i);
    if (!m || pics.length >= MAX) return;
    const n = parseInt(m[2], 10) + 1;
    const num = m[2].length > 1 && m[2][0] === '0' ? String(n).padStart(m[2].length, '0') : String(n);
    const src = m[1] + num + m[3];
    const probe = new Image();
    probe.onload = () => {
      if (!box.isConnected) return;
      pics.push(src);
      const i = pics.length - 1;
      box.classList.remove('one');
      box.insertAdjacentHTML('beforeend',
        `<button type="button" class="row-pic" data-i="${i}" aria-label="${T.photo} ${i + 1}">` +
        `<img src="${src.replace(/"/g, '&quot;')}" alt="${alt.replace(/"/g, '&quot;')}"></button>`);
      box.lastElementChild.onclick = () => open(pics, i);
      more(box, pics, alt);
    };
    probe.src = src;
  }

  css();
  window.UnitPics = { fill, list };

  // A row opened before this file loaded (e.g. a #unit link) still gets its photos
  function fillOpen() { document.querySelectorAll('.card.open').forEach(fill); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fillOpen);
  else fillOpen();
  window.addEventListener('load', () => setTimeout(fillOpen, 600));
})();
