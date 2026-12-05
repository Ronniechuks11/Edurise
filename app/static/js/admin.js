(() => {
  const themeKey = 'edurise-admin-appearance';
  const themeButton = document.querySelector('[data-theme-toggle]');
  const applyTheme = (theme) => {
    const selected = theme === 'dark' ? 'dark' : 'light';
    document.documentElement.dataset.adminTheme = selected;
    if (themeButton) {
      themeButton.setAttribute('aria-pressed', String(selected === 'dark'));
      themeButton.setAttribute('aria-label', selected === 'dark' ? 'Switch to light appearance' : 'Switch to dark appearance');
      themeButton.textContent = selected === 'dark' ? '☼' : '◐';
    }
  };
  let storedTheme = 'light';
  try { storedTheme = localStorage.getItem(themeKey) || 'light'; } catch (_error) { /* Storage may be disabled. */ }
  applyTheme(storedTheme);
  themeButton?.addEventListener('click', () => {
    const next = document.documentElement.dataset.adminTheme === 'dark' ? 'light' : 'dark';
    applyTheme(next);
    try { localStorage.setItem(themeKey, next); } catch (_error) { /* Keep this page's theme in memory. */ }
  });

  document.querySelectorAll('form[data-confirm]').forEach((form) => {
    form.addEventListener('submit', (event) => {
      const message = form.getAttribute('data-confirm') || 'Continue?';
      if (!window.confirm(message)) event.preventDefault();
    });
  });

  document.querySelectorAll('[data-audience-auto-submit]').forEach((field) => {
    field.addEventListener('change', () => field.form?.requestSubmit());
  });

  const localTimezoneOffset = String(new Date().getTimezoneOffset());
  document.querySelectorAll('[data-timezone-offset]').forEach((field) => {
    field.value = localTimezoneOffset;
  });

  const shell = document.querySelector('[data-admin-shell]');
  const toggle = document.querySelector('[data-sidebar-toggle]');
  if (shell && toggle) {
    toggle.addEventListener('click', () => shell.classList.toggle('sidebar-open'));
    document.addEventListener('click', (event) => {
      if (window.innerWidth <= 680 && shell.classList.contains('sidebar-open') &&
          !event.target.closest('[data-admin-sidebar]') && !event.target.closest('[data-sidebar-toggle]')) {
        shell.classList.remove('sidebar-open');
      }
    });
  }

  document.querySelectorAll('[data-copy]').forEach((button) => {
    button.addEventListener('click', async () => {
      const value = button.getAttribute('data-copy') || '';
      try {
        await navigator.clipboard.writeText(value);
        const before = button.textContent;
        button.textContent = 'Copied';
        window.setTimeout(() => { button.textContent = before; }, 1400);
      } catch (_error) {
        window.prompt('Copy this value:', value);
      }
    });
  });

  const selectAll = document.querySelector('[data-select-all]');
  if (selectAll) {
    selectAll.addEventListener('change', () => {
      document.querySelectorAll('[data-row-select]').forEach((item) => { item.checked = selectAll.checked; });
    });
  }

  // Small canvas charts are drawn from data rendered by the server; no external analytics are used.
  document.querySelectorAll('canvas[data-chart="bars"]').forEach((canvas) => {
    const labels = JSON.parse(canvas.dataset.labels || '[]');
    const values = JSON.parse(canvas.dataset.values || '[]');
    const draw = () => {
      const ratio = window.devicePixelRatio || 1;
      const width = Math.max(280, canvas.clientWidth);
      const height = Math.max(150, canvas.clientHeight || 190);
      canvas.width = width * ratio;
      canvas.height = height * ratio;
      const ctx = canvas.getContext('2d');
      ctx.scale(ratio, ratio);
      const left = 24, right = 12, top = 14, bottom = 27;
      const plotWidth = width - left - right;
      const plotHeight = height - top - bottom;
      const max = Math.max(1, ...values);
      ctx.font = '10px Satoshi, Arial, sans-serif';
      ctx.textAlign = 'center';
      for (let i = 0; i <= 3; i += 1) {
        const y = top + (plotHeight / 3) * i;
        ctx.strokeStyle = '#edf0e9';
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(width - right, y); ctx.stroke();
        ctx.fillStyle = '#9aa3ac';
        ctx.textAlign = 'right';
        ctx.fillText(String(Math.round(max * (1 - i / 3))), left - 7, y + 3);
      }
      const step = plotWidth / Math.max(values.length, 1);
      const barWidth = Math.min(35, step * 0.48);
      values.forEach((value, index) => {
        const barHeight = (value / max) * plotHeight;
        const x = left + step * index + (step - barWidth) / 2;
        const y = top + plotHeight - barHeight;
        ctx.fillStyle = '#b8d875';
        ctx.beginPath();
        if (ctx.roundRect) ctx.roundRect(x, y, barWidth, Math.max(2, barHeight), 4);
        else ctx.rect(x, y, barWidth, Math.max(2, barHeight));
        ctx.fill();
        ctx.textAlign = 'center';
        ctx.fillStyle = '#718092';
        ctx.fillText(labels[index] || '', x + barWidth / 2, height - 8);
      });
    };
    draw();
    window.addEventListener('resize', draw, { passive: true });
  });

  const editor = document.querySelector('[data-rich-editor]');
  const hiddenBody = document.querySelector('#campaign-html-body');
  const form = document.querySelector('#campaign-form');
  const templateSelect = document.querySelector('#campaign-template');
  const emailPreview = document.querySelector('[data-email-preview]');
  const updateEmailPreview = () => {
    if (!emailPreview || !editor) return;
    const subject = form?.querySelector('[name="subject"]')?.value || 'EduRise newsletter';
    const previewText = form?.querySelector('[name="preview_text"]')?.value || '';
    emailPreview.srcdoc = `<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:0;padding:16px;background:#f4f5f0;color:#101b2d;font:14px Arial,sans-serif;line-height:1.65}.email{max-width:560px;margin:auto;background:#fff;border:1px solid #e7e9e1}.brand{padding:18px 22px;background:#101b2d;color:#fff;letter-spacing:2px;font-weight:bold}.body{padding:24px}.footer{padding:18px 22px;background:#f7f6f1;color:#727c8c;font-size:11px}.body img{max-width:100%;height:auto}.subject{margin:0 auto 10px;max-width:560px;color:#101b2d;font-weight:bold}.preview{margin:0 auto 12px;max-width:560px;color:#727c8c;font-size:12px}</style></head><body><p class="subject">${subject.replace(/[<>&]/g, '')}</p><p class="preview">${previewText.replace(/[<>&]/g, '')}</p><div class="email"><div class="brand">EDURISE</div><div class="body">${editor.innerHTML}</div><div class="footer">EduRise — Digital Foundations. Stronger Schools.<br>Unsubscribe link is added on delivery.</div></div></body></html>`;
  };
  if (editor && hiddenBody && form) {
    document.querySelectorAll('[data-command]').forEach((button) => {
      button.addEventListener('click', () => {
        editor.focus();
        const command = button.dataset.command;
        let value = button.dataset.value || null;
        if (command === 'createLink') value = window.prompt('Paste a complete HTTPS link:');
        if (command === 'createLink' && value && !/^https:\/\//i.test(value)) return;
        document.execCommand(command, false, value);
      });
    });
    document.querySelector('[data-insert-image]')?.addEventListener('click', () => {
      editor.focus();
      const src = window.prompt('Image URL (complete HTTPS URL):');
      if (!src || !/^https:\/\//i.test(src)) return;
      const alt = window.prompt('Describe the image for screen readers:', 'EduRise school insight') || '';
      document.execCommand('insertHTML', false, `<p><img src="${src.replace(/"/g, '&quot;')}" alt="${alt.replace(/["<>]/g, '')}" style="max-width:100%;height:auto"></p>`);
      updateEmailPreview();
    });
    document.querySelector('[data-insert-cta]')?.addEventListener('click', () => {
      editor.focus();
      const href = window.prompt('CTA destination (complete HTTPS URL):');
      if (!href || !/^https:\/\//i.test(href)) return;
      const label = window.prompt('Button label:', 'Explore EduRise') || 'Explore EduRise';
      document.execCommand('insertHTML', false, `<p><a href="${href.replace(/"/g, '&quot;')}">${label.replace(/[<>]/g, '')}</a></p>`);
      updateEmailPreview();
    });
    templateSelect?.addEventListener('change', () => {
      const option = templateSelect.selectedOptions[0];
      if (!option || !option.value) return;
      // Template HTML is sanitised server-side before storage and before campaign use.
      editor.innerHTML = option.dataset.body || '';
      const subject = form.querySelector('[name="subject"]');
      const preview = form.querySelector('[name="preview_text"]');
      if (subject && option.dataset.subject) subject.value = option.dataset.subject;
      if (preview && option.dataset.preview) preview.value = option.dataset.preview;
      updateEmailPreview();
    });
    editor.addEventListener('input', updateEmailPreview);
    form.querySelectorAll('[name="subject"], [name="preview_text"]').forEach((field) => field.addEventListener('input', updateEmailPreview));
    updateEmailPreview();
    form.addEventListener('submit', () => { hiddenBody.value = editor.innerHTML; });
  }
})();
