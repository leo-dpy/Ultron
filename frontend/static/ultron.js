// Ultron : petits comportements côté navigateur (le reste est en HTMX).
(function () {
  const root = document.documentElement;
  function setTheme(t) {
    root.dataset.theme = t;
    try { localStorage.setItem('ultron-theme', t); } catch (e) {}
    document.querySelectorAll('[data-set-theme]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.setTheme === t)));
    const ic = document.getElementById('favicon');
    if (ic) ic.href = '/static/icon-' + (t === 'light' ? 'light' : 'dark') + '.svg';
    const tc = document.querySelector('meta[name=theme-color]');
    if (tc) tc.content = t === 'light' ? '#FFFFFF' : '#07080A';
  }
  window.ultronTheme = setTheme;
  document.addEventListener('click', e => {
    const b = e.target.closest('[data-set-theme]');
    if (b) setTheme(b.dataset.setTheme);
    const c = e.target.closest('[data-copy]');
    if (c) {
      const src = document.getElementById(c.dataset.copy);
      if (src) { navigator.clipboard && navigator.clipboard.writeText(src.innerText); c.textContent = 'Copié ✓'; }
    }
  });
  setTheme(root.dataset.theme || 'dark');

  // Horloge avec secondes
  function tick() {
    const n = new Date(), p = x => String(x).padStart(2, '0');
    document.querySelectorAll('[data-clock]').forEach(el => {
      el.querySelector('.hm').textContent = p(n.getHours()) + ':' + p(n.getMinutes());
      el.querySelector('.s').textContent = p(n.getSeconds());
    });
  }
  setInterval(tick, 1000);

  // Entrée = envoyer ; Maj+Entrée = retour à la ligne
  document.addEventListener('keydown', e => {
    const t = e.target;
    if (e.key === 'Enter' && !e.shiftKey && t.matches('textarea[data-enter-submit]')) {
      e.preventDefault();
      if (t.value.trim()) htmx.trigger(t.form, 'submit');
    }
    if (e.key === 'Escape') document.querySelectorAll('[data-esc-close]').forEach(el => el.remove());
  });

  // Toasts qui disparaissent seuls
  document.body.addEventListener('htmx:afterSettle', () => {
    document.querySelectorAll('.toast[data-auto]').forEach(t => { if (!t._t) t._t = setTimeout(() => t.remove(), 6000); });
    tick();
  });
  document.addEventListener('DOMContentLoaded', tick);

  // La réponse flottante suit Léo d'une page à l'autre (fermée seulement par ✕ ou Échap)
  const CLE = 'ultron-demande';
  function retenir() {
    const f = document.querySelector('#flottant .floating[data-dem]');
    try { if (f) localStorage.setItem(CLE, f.dataset.dem); } catch (e) {}
  }
  function oublier() { try { localStorage.removeItem(CLE); } catch (e) {} }
  document.body.addEventListener('htmx:afterSettle', retenir);
  document.addEventListener('click', e => { if (e.target.closest('.floating [data-fermer]')) oublier(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') oublier(); });
  document.addEventListener('DOMContentLoaded', () => {
    let id = null; try { id = localStorage.getItem(CLE); } catch (e) {}
    const zone = document.getElementById('flottant');
    if (id && zone && !zone.children.length && window.htmx)
      htmx.ajax('GET', '/demande/' + encodeURIComponent(id) + '?cible=flottant', {target: '#flottant', swap: 'innerHTML'})
        .then(() => { if (!zone.children.length) oublier(); }).catch(oublier);
  });
})();

// Veille : onglets Exploitées / CERT-FR
document.addEventListener('click', (e) => {
  const b = e.target.closest('.onglets-f [data-f]');
  if (!b) return;
  const s = b.closest('.failles');
  s.querySelectorAll('[data-f]').forEach((x) => x.setAttribute('aria-selected', String(x === b)));
  s.querySelectorAll('[data-fz]').forEach((z) => { z.hidden = z.dataset.fz !== b.dataset.f; });
});
