(function () {
  'use strict';

  // Empêche toute double inscription des écouteurs si app.js est évalué deux fois.
  if (window.__atelierAppInit) return;
  window.__atelierAppInit = true;

  var SLOT_ACTIVE_CLS = 'min-h-[44px] rounded border-2 border-primary bg-primary text-on-primary tabular-nums text-label-md font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary';
  var SLOT_INACTIVE_CLS = 'min-h-[44px] rounded border border-sage bg-success-container text-on-success-container hover:border-primary tabular-nums text-label-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary';

  function qs(sel, root) { return (root || document).querySelector(sel); }
  function qsa(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

  function setHidden(el, hidden) {
    if (!el) return;
    el.toggleAttribute('hidden', hidden);
    el.classList.toggle('hidden', hidden);
  }

  function prefersReducedMotion() {
    return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  }

  function showReportError(dialogIdCode, message) {
    var box = document.getElementById('report-error-' + dialogIdCode);
    if (!box) return;
    box.textContent = message;
    setHidden(box, false);
  }

  function hideReportError(form) {
    if (!form) return;
    var code = form.getAttribute('data-report-form');
    var box = code ? document.getElementById('report-error-' + code) : null;
    if (box) {
      box.textContent = '';
      setHidden(box, true);
    }
  }

  // CSRF pour toutes les requêtes HTMX.
  document.addEventListener('htmx:configRequest', function (event) {
    var meta = document.querySelector('meta[name="csrf-token"]');
    if (meta) {
      event.detail.headers['X-CSRF-Token'] = meta.getAttribute('content') || '';
    }
  });

  document.addEventListener('htmx:beforeSwap', function (event) {
    var xhr = event.detail.xhr;
    if (!xhr) return;

    // Session expirée pendant une action HTMX dans l'espace salon : Flask-Login
    // redirige (302 suivi par fetch) vers /salon/connexion. On navigue alors vers
    // la page de connexion complète au lieu de l'imbriquer dans un fragment.
    if (
      xhr.responseURL &&
      xhr.responseURL.indexOf('/salon/connexion') !== -1 &&
      window.location.pathname.indexOf('/salon/') === 0 &&
      window.location.pathname !== '/salon/connexion'
    ) {
      event.detail.shouldSwap = false;
      window.location.assign(xhr.responseURL);
      return;
    }

    var elt = event.detail.elt;
    var target = event.detail.target;
    var status = xhr.status || 0;

    // Erreur de report côté salon (400/409) : on garde la fenêtre ouverte et on affiche
    // le message DANS la fenêtre au lieu de remplacer tout l'agenda (ce qui la fermait).
    var reportForm = elt && elt.closest ? elt.closest('[data-report-form]') : null;
    if (reportForm && status >= 400) {
      event.detail.shouldSwap = false;
      event.detail.isError = true;
      var message = 'Impossible d\'enregistrer ce report. Choisissez un autre créneau.';
      try {
        var parsed = new DOMParser().parseFromString(xhr.responseText || '', 'text/html');
        var alertNode = parsed.querySelector('#agenda-content [role="alert"]');
        if (alertNode && alertNode.textContent.trim()) {
          message = alertNode.textContent.trim();
        }
      } catch (e) { /* message par défaut conservé */ }
      showReportError(reportForm.getAttribute('data-report-form'), message);
      return;
    }

    // Un fragment de créneaux ne doit jamais être remplacé par une page d'erreur complète.
    var isSlotsTarget = target && (
      (target.hasAttribute && target.hasAttribute('data-slot-input')) ||
      target.id === 'creneaux-grid' ||
      target.id === 'report-creneaux'
    );
    if (isSlotsTarget && status >= 400) {
      event.detail.shouldSwap = false;
      return;
    }

    // Les erreurs de formulaire (login 401, conflit 409, validation 400) doivent s'afficher.
    if (status >= 400 && status < 500 && !event.detail.boosted) {
      event.detail.shouldSwap = true;
      event.detail.isError = false;
    }
  });

  document.addEventListener('click', function (event) {
    var btn = event.target.closest('button, [data-toggle-target], [data-copy-code], [data-open-dialog], [data-close-dialog]');
    if (!btn || btn.disabled) return;

    // Menus mobiles (client / salon).
    if (btn.matches('button[aria-controls]')) {
      var controls = btn.getAttribute('aria-controls');
      if (controls === 'client-mobile-nav' || controls === 'salon-nav') {
        var nav = document.getElementById(controls);
        if (!nav) return;
        var willHide = !nav.hasAttribute('hidden');
        setHidden(nav, willHide);
        btn.setAttribute('aria-expanded', String(!willHide));
        return;
      }
    }

    // Sélection d'un créneau (réservation publique ou fenêtre de report).
    if (btn.matches('button[data-start-min]')) {
      var targetSel = btn.getAttribute('data-slot-target') || '#field-start-min';
      var target = qs(targetSel) || document.getElementById(targetSel.replace(/^#/, ''));
      if (target) {
        target.value = btn.getAttribute('value') || btn.getAttribute('data-start-min') || '';
      }
      var group = btn.closest('[data-slots-group]') || document;
      qsa('button[data-start-min]', group).forEach(function (b) {
        b.setAttribute('aria-pressed', 'false');
        b.className = SLOT_INACTIVE_CLS;
      });
      btn.setAttribute('aria-pressed', 'true');
      btn.className = SLOT_ACTIVE_CLS;
      if (btn.closest('#booking-form')) {
        qsa('[data-summary-time]').forEach(function (el) { el.textContent = btn.textContent.trim(); });
      }
      hideReportError(btn.closest('[data-report-form]'));
      return;
    }

    // Panneau dépliant.
    var toggleSel = btn.getAttribute('data-toggle-target');
    if (toggleSel) {
      var targetPanel = qs(toggleSel);
      if (!targetPanel) return;
      var willHidePanel = !targetPanel.hasAttribute('hidden');
      setHidden(targetPanel, willHidePanel);
      qsa('[data-toggle-target]').forEach(function (other) {
        if (other.getAttribute('data-toggle-target') === toggleSel) {
          other.setAttribute('aria-expanded', String(!willHidePanel));
        }
      });
      btn.setAttribute('aria-expanded', String(!willHidePanel));
      return;
    }

    // Ouverture d'une fenêtre modale native.
    var openId = btn.getAttribute('data-open-dialog');
    if (openId) {
      var dlgOpen = document.getElementById(openId);
      if (!dlgOpen) return;
      hideReportError(qs('[data-report-form]', dlgOpen));
      if (typeof dlgOpen.showModal === 'function') {
        if (!dlgOpen.open) dlgOpen.showModal();
      } else {
        dlgOpen.setAttribute('open', '');
      }
      var firstField = qs('input:not([type="hidden"]), select', dlgOpen);
      if (firstField) firstField.focus({ preventScroll: true });
      return;
    }

    // Fermeture d'une fenêtre modale.
    var closeId = btn.getAttribute('data-close-dialog');
    if (closeId) {
      var dlgClose = document.getElementById(closeId);
      if (!dlgClose) return;
      if (typeof dlgClose.close === 'function') {
        if (dlgClose.open) dlgClose.close();
      } else {
        dlgClose.removeAttribute('open');
      }
      return;
    }

    // Copie du code de rendez-vous.
    var copyCode = btn.getAttribute('data-copy-code');
    if (copyCode) {
      var label = document.getElementById('copy-label');
      var doLabel = function (ok) {
        if (!label) return;
        label.textContent = ok ? 'Code copié !' : 'Copie impossible';
        window.setTimeout(function () { label.textContent = 'Copier le code'; }, 2000);
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(copyCode).then(function () { doLabel(true); }, function () { doLabel(false); });
      } else {
        doLabel(false);
      }
    }
  });

  // Fermeture au clic extérieur (light-dismiss) pour les navigateurs sans `closedby`
  // (Modern Web Guidance : vérifier que le clic est hors de la boîte du dialog).
  if (!('closedBy' in window.HTMLDialogElement.prototype)) {
    document.addEventListener('click', function (event) {
      var dialog = event.target;
      if (!dialog || dialog.tagName !== 'DIALOG' || !dialog.open) return;
      var rect = dialog.getBoundingClientRect();
      var insideBox = (
        rect.top <= event.clientY && event.clientY <= rect.top + rect.height &&
        rect.left <= event.clientX && event.clientX <= rect.left + rect.width
      );
      if (!insideBox) dialog.close();
    });
  }

  // Protège l'envoi d'un report si aucun créneau n'est sélectionné (ou pendant le chargement).
  document.addEventListener('submit', function (event) {
    var form = event.target;
    if (!form || !form.hasAttribute || !form.hasAttribute('data-report-form')) return;
    var code = form.getAttribute('data-report-form');
    var hidden = document.getElementById('report-start-min-' + code);
    if (form.getAttribute('data-slots-loading') === 'true') {
      event.preventDefault();
      showReportError(code, 'Les créneaux se chargent, un instant…');
      return;
    }
    if (hidden && !hidden.value) {
      event.preventDefault();
      showReportError(code, 'Choisissez un créneau dans la liste ci-dessus.');
    }
  });

  document.addEventListener('change', function (event) {
    var t = event.target;
    if (!t || !t.matches) return;

    if (t.matches('input[name="service_id"]') && t.checked) {
      qsa('[data-summary-service]').forEach(function (el) { el.textContent = t.getAttribute('data-label') || ''; });
      qsa('[data-summary-duration]').forEach(function (el) { el.textContent = (t.getAttribute('data-duration') || '') + ' min'; });
      qsa('[data-summary-price]').forEach(function (el) { el.textContent = t.getAttribute('data-price') || ''; });
    }
    if (t.matches('input[name="stylist_id"]') && t.checked) {
      qsa('[data-summary-stylist]').forEach(function (el) { el.textContent = t.getAttribute('data-label') || ''; });
    }
    if (t.matches('input[type="date"][name="date"]')) {
      var bookingForm = t.closest('#booking-form');
      if (bookingForm) {
        var parts = (t.value || '').split('-');
        var pretty = parts.length === 3 ? parts[2] + '/' + parts[1] + '/' + parts[0] : (t.value || '');
        qsa('[data-summary-date]').forEach(function (el) { el.textContent = pretty; });
      }
    }
  });

  // Pendant le chargement des créneaux d'un report, on vide l'ancien choix pour éviter
  // d'envoyer un horaire qui appartient à une autre date.
  document.addEventListener('htmx:beforeRequest', function (event) {
    var elt = event.detail.elt;
    // Ignore les dates incomplètes pendant la saisie au clavier de l'année (ex. an 2, 20, 200).
    if (elt && elt.matches && elt.matches('input[type="date"]')) {
      var m = (elt.value || '').match(/^(\d{4})-(\d{2})-(\d{2})$/);
      if (!m || Number(m[1]) < 1920 || Number(m[1]) > 2100) {
        event.preventDefault();
        return;
      }
    }
    if (elt && elt.matches && elt.matches('[data-report-form] input[type="date"]')) {
      var form = elt.closest('[data-report-form]');
      form.setAttribute('data-slots-loading', 'true');
      var code = form.getAttribute('data-report-form');
      var hidden = document.getElementById('report-start-min-' + code);
      if (hidden) hidden.value = '';
      hideReportError(form);
    }
  });

  ['htmx:afterRequest', 'htmx:sendError', 'htmx:responseError'].forEach(function (evtName) {
    document.addEventListener(evtName, function (event) {
      var elt = event.detail && event.detail.elt;
      if (elt && elt.matches && elt.matches('[data-report-form] input[type="date"]')) {
        var form = elt.closest('[data-report-form]');
        form.removeAttribute('data-slots-loading');
      }
    });
  });

  document.addEventListener('htmx:afterSwap', function (event) {
    var target = event.detail && event.detail.target;
    if (!target) return;

    if (target.id === 'creneaux-grid') {
      var sm = document.getElementById('field-start-min');
      if (sm && !qs('#creneaux-grid button[data-start-min][aria-pressed="true"]')) {
        sm.value = '';
        qsa('[data-summary-time]').forEach(function (el) { el.textContent = 'À choisir'; });
      }
    }
    if (target.id === 'report-creneaux') {
      var rm = document.getElementById('report-start-min');
      if (rm && !qs('#report-creneaux button[data-start-min][aria-pressed="true"]')) {
        rm.value = '';
      }
    }
    if (target.hasAttribute && target.hasAttribute('data-slot-input')) {
      var input = qs(target.getAttribute('data-slot-input'));
      if (input && !qs('button[data-start-min][aria-pressed="true"]', target)) {
        input.value = '';
      }
    }
  });

  // Après un rechargement classique (ex. « Convertir » en liste d'attente ou erreur
  // dans Paramètres), la zone d'action ou d'information doit être visible à l'écran :
  // sinon la page revenait tout en haut et donnait l'impression que rien ne s'était passé.
  function revealFeedback() {
    var selectors = [
      '#settings-error:not([hidden])',
      '#saved-services:not([hidden])',
      '#saved-stylists:not([hidden])',
      '#saved-hours:not([hidden])',
      '#convert-success',
      '#convert-modal:not([hidden])',
      'main [role="alert"]:not([hidden])'
    ];
    for (var i = 0; i < selectors.length; i++) {
      var el = document.querySelector(selectors[i]);
      if (!el || !el.getClientRects().length) continue;
      var rect = el.getBoundingClientRect();
      var vh = window.innerHeight || document.documentElement.clientHeight;
      if (rect.top < 0 || rect.bottom > vh) {
        el.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'start' });
      }
      el.classList.add('reveal-highlight');
      window.setTimeout(function (node) {
        return function () { node.classList.remove('reveal-highlight'); };
      }(el), 2500);
      return;
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { window.setTimeout(revealFeedback, 120); });
  } else {
    window.setTimeout(revealFeedback, 120);
  }
})();
