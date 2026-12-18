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

// Tâches : glisser vers la gauche ou la droite pour supprimer
(() => {
  let t = null, x0 = 0, y0 = 0, dx = 0, actif = false;
  document.addEventListener('pointerdown', (e) => {
    const el = e.target.closest('.tache');
    if (!el || e.target.closest('button')) return;
    t = el; x0 = e.clientX; y0 = e.clientY; dx = 0; actif = false;
  });
  document.addEventListener('pointermove', (e) => {
    if (!t) return;
    dx = e.clientX - x0;
    const dy = e.clientY - y0;
    if (!actif && Math.abs(dx) > 10 && Math.abs(dx) > Math.abs(dy)) { actif = true; t.classList.add('glisse'); }
    if (actif) { t.style.transform = `translateX(${dx}px)`; t.style.opacity = String(Math.max(0.25, 1 - Math.abs(dx) / 260)); }
  });
  const fin = () => {
    if (!t) return;
    const el = t; t = null;
    el.classList.remove('glisse');
    if (actif && Math.abs(dx) > Math.min(110, el.offsetWidth * 0.35)) {
      el.style.transform = `translateX(${dx > 0 ? '' : '-'}110%)`; el.style.opacity = '0';
      setTimeout(() => htmx.ajax('POST', `/taches/${el.dataset.id}/supprimer`, {target: '#taches', swap: 'innerHTML'}), 180);
    } else { el.style.transform = ''; el.style.opacity = ''; }
    actif = false;
  };
  document.addEventListener('pointerup', fin);
  document.addEventListener('pointercancel', fin);
})();

// Notifications : abonner le téléphone (une fois l'autorisation donnée)
(() => {
  const ok = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  const b64 = (s) => { const p = '='.repeat((4 - s.length % 4) % 4); const r = atob((s + p).replace(/-/g, '+').replace(/_/g, '/'));
    return Uint8Array.from([...r].map((c) => c.charCodeAt(0))); };
  async function abonner() {
    const reg = await navigator.serviceWorker.ready;
    let abo = await reg.pushManager.getSubscription();
    if (!abo) {
      const {cle} = await (await fetch('/notifs/cle', {credentials: 'include'})).json();
      abo = await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: b64(cle)});
    }
    await fetch('/notifs/abonner', {method: 'POST', credentials: 'include', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(abo)});
  }
  function afficher() {
    document.querySelectorAll('[data-notifs]').forEach((z) => {
      z.hidden = !ok || Notification.permission === 'granted';
      if (ok && Notification.permission === 'denied') {
        z.querySelector('[data-notifs-etat]').textContent = 'Notifications bloquées : autorise-les dans les réglages du navigateur pour Ultron.';
        z.querySelector('[data-notifs-activer]').hidden = true;
      }
    });
  }
  document.addEventListener('click', async (e) => {
    if (!e.target.closest('[data-notifs-activer]')) return;
    try { if (await Notification.requestPermission() === 'granted') await abonner(); } catch (x) { console.warn(x); }
    afficher();
  });
  document.addEventListener('DOMContentLoaded', () => {
    afficher();
    if (ok && Notification.permission === 'granted') abonner().catch(() => {});   // garde l'abonnement à jour
  });
})();

// Trajets : une seule lecture de la position, à l'ouverture de la page (jamais en continu)
document.addEventListener('DOMContentLoaded', () => {
  const z = document.querySelector('[data-geo]');
  if (!z || !window.htmx) return;
  const sans = () => htmx.ajax('GET', z.dataset.geo, {target: z, swap: 'innerHTML'});
  if (!('geolocation' in navigator)) return sans();
  navigator.geolocation.getCurrentPosition(
    (p) => htmx.ajax('POST', z.dataset.geo, {target: z, swap: 'innerHTML', values: {lat: p.coords.latitude, lon: p.coords.longitude}}),
    sans, {enableHighAccuracy: false, maximumAge: 300000, timeout: 8000});
});
