(() => {
  const header = document.querySelector('[data-header]');
  const navToggle = document.querySelector('[data-nav-toggle]');
  const nav = document.querySelector('[data-nav]');
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (!reducedMotion && 'IntersectionObserver' in window) document.documentElement.classList.add('motion-ready');

  const updateHeader = () => {
    if (header) header.classList.toggle('is-scrolled', window.scrollY > 24);
  };
  updateHeader();
  window.addEventListener('scroll', updateHeader, { passive: true });

  if (navToggle && nav) {
    navToggle.addEventListener('click', () => {
      const isOpen = navToggle.getAttribute('aria-expanded') === 'true';
      navToggle.setAttribute('aria-expanded', String(!isOpen));
      navToggle.setAttribute('aria-label', isOpen ? 'Open navigation' : 'Close navigation');
      nav.classList.toggle('is-open', !isOpen);
    });
    nav.querySelectorAll('a').forEach((link) => link.addEventListener('click', () => {
      navToggle.setAttribute('aria-expanded', 'false');
      navToggle.setAttribute('aria-label', 'Open navigation');
      nav.classList.remove('is-open');
    }));
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') {
        navToggle.setAttribute('aria-expanded', 'false');
        nav.classList.remove('is-open');
      }
    });
  }

  const revealItems = document.querySelectorAll('[data-reveal]');
  revealItems.forEach((item) => {
    const delay = item.getAttribute('data-delay');
    if (delay) item.style.setProperty('--delay', `${Math.min(Number(delay), 500)}ms`);
  });
  if (reducedMotion || !('IntersectionObserver' in window)) {
    revealItems.forEach((item) => item.classList.add('is-visible'));
  } else {
    const observer = new IntersectionObserver((entries, activeObserver) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add('is-visible');
          activeObserver.unobserve(entry.target);
        }
      });
    }, { threshold: 0.12, rootMargin: '0px 0px -35px 0px' });
    revealItems.forEach((item) => observer.observe(item));
  }

  // Improve form feedback without replacing server-side validation.
  document.querySelectorAll('form[novalidate]').forEach((form) => {
    form.addEventListener('submit', (event) => {
      if (!form.reportValidity()) event.preventDefault();
    });
  });

  // Keep WhatsApp enquiries relevant to the service selected on the contact form.
  const enquiryForm = document.querySelector('.enquiry-form');
  const whatsappLinks = document.querySelectorAll('[data-whatsapp-link]');
  const updateWhatsAppLinks = () => {
    if (!whatsappLinks.length) return;
    const service = enquiryForm?.querySelector('[name="enquiry_type"]')?.value || 'a school project';
    const stage = enquiryForm?.querySelector('[name="school_stage"]')?.value || '';
    const detail = stage ? ` (${stage})` : '';
    const message = `Hello EduRise, I would like to discuss ${service}${detail}. Please let me know the next steps.`;
    whatsappLinks.forEach((link) => {
      const number = link.getAttribute('data-whatsapp-number');
      if (number) link.href = `https://wa.me/${number}?text=${encodeURIComponent(message)}`;
    });
  };
  enquiryForm?.querySelectorAll('[name="enquiry_type"], [name="school_stage"]').forEach((field) => {
    field.addEventListener('change', updateWhatsAppLinks);
  });
  updateWhatsAppLinks();
})();
