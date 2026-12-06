(() => {
  const popup = document.querySelector('[data-site-popup]');
  if (!popup) return;

  const popupId = popup.dataset.popupId;
  const frequency = popup.dataset.frequency || 'once_session';
  const sessionKey = `edurise-popup-session-${popupId}`;
  const dayKey = `edurise-popup-day-${popupId}`;
  const calendarDate = new Date();
  const today = `${calendarDate.getFullYear()}-${String(calendarDate.getMonth() + 1).padStart(2, '0')}-${String(calendarDate.getDate()).padStart(2, '0')}`;
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const closeButton = popup.querySelector('[data-popup-close]');
  const dialog = popup.querySelector('.site-popup-dialog');
  let returnFocus = null;
  let opened = false;
  let scrollPosition = 0;

  const wasDismissed = () => {
    try {
      if (frequency === 'once_session') return sessionStorage.getItem(sessionKey) === '1';
      if (frequency === 'once_day') return localStorage.getItem(dayKey) === today;
    } catch (_error) {
      // Storage may be unavailable in private browsing; the popup still works.
    }
    return false;
  };

  const rememberDismissal = () => {
    try {
      if (frequency === 'once_session') sessionStorage.setItem(sessionKey, '1');
      if (frequency === 'once_day') localStorage.setItem(dayKey, today);
    } catch (_error) {
      // Ignore storage restrictions without blocking the close action.
    }
  };

  const openPopup = () => {
    if (opened || wasDismissed()) return;
    opened = true;
    returnFocus = document.activeElement;
    scrollPosition = window.scrollY || window.pageYOffset || 0;
    popup.hidden = false;
    document.body.classList.add('site-popup-open');
    // Fixed-body locking also prevents background movement in mobile Safari.
    document.body.style.position = 'fixed';
    document.body.style.top = `-${scrollPosition}px`;
    document.body.style.width = '100%';
    requestAnimationFrame(() => {
      popup.classList.add('is-open');
      closeButton?.focus({ preventScroll: true });
    });
  };

  const closePopup = (remember = true) => {
    if (!opened) return;
    opened = false;
    popup.classList.remove('is-open');
    document.body.classList.remove('site-popup-open');
    document.body.style.position = '';
    document.body.style.top = '';
    document.body.style.width = '';
    window.scrollTo(0, scrollPosition);
    if (remember) rememberDismissal();
    const finish = () => {
      popup.hidden = true;
      if (returnFocus && typeof returnFocus.focus === 'function') {
        returnFocus.focus({ preventScroll: true });
      }
    };
    if (reduceMotion) finish();
    else window.setTimeout(finish, 240);
  };

  closeButton?.addEventListener('click', () => closePopup());
  popup.querySelector('[data-popup-backdrop]')?.addEventListener('click', () => closePopup());
  // A visitor who follows the announcement action has already engaged with it.
  popup.querySelector('.site-popup-action')?.addEventListener('click', rememberDismissal);

  document.addEventListener('keydown', (event) => {
    if (!opened) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      closePopup();
      return;
    }
    if (event.key === 'Tab' && dialog) {
      const focusable = [...dialog.querySelectorAll('a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])')]
        .filter((element) => !element.hasAttribute('hidden'));
      if (!focusable.length) {
        event.preventDefault();
        dialog.focus();
        return;
      }
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
  });

  if (!wasDismissed()) {
    window.setTimeout(openPopup, reduceMotion ? 500 : 1100);
  }
})();
