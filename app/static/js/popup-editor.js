(() => {
  const form = document.querySelector('.popup-editor-form');
  if (!form) return;

  const imageInput = form.querySelector('[data-popup-image-input]');
  const removeImage = form.querySelector('[data-remove-image]');
  const uploadPreview = form.querySelector('[data-image-preview]');
  const uploadPlaceholder = form.querySelector('[data-image-placeholder]');
  const previewImageWrap = form.querySelector('[data-preview-image-wrap]');
  const previewImage = form.querySelector('[data-preview-image]');
  const previewCard = form.querySelector('[data-popup-preview-card]');
  const previewModal = document.querySelector('[data-popup-preview-modal]');
  const modalContent = document.querySelector('[data-popup-preview-modal-content]');
  let selectedImageUrl = null;

  const updateText = (inputSelector, outputSelector, fallback = '') => {
    const input = form.querySelector(inputSelector);
    const output = previewCard?.querySelector(outputSelector);
    if (!input || !output) return;
    const value = input.value.trim();
    output.textContent = value || fallback;
    output.hidden = !value && !fallback;
  };

  form.querySelector('[data-preview-headline]')?.addEventListener('input', () => {
    updateText('[data-preview-headline]', '[data-preview-headline-copy]', 'Your announcement headline');
  });
  form.querySelector('[data-preview-description]')?.addEventListener('input', () => {
    updateText('[data-preview-description]', '[data-preview-description-copy]', 'Your short announcement description will appear here.');
  });
  form.querySelector('[data-preview-additional]')?.addEventListener('input', () => {
    updateText('[data-preview-additional]', '[data-preview-additional-copy]');
  });
  form.querySelector('[data-preview-button-text]')?.addEventListener('input', (event) => {
    const button = previewCard?.querySelector('[data-preview-button]');
    const label = previewCard?.querySelector('[data-preview-button-copy]');
    if (!button || !label) return;
    label.textContent = event.currentTarget.value.trim();
    button.hidden = !event.currentTarget.value.trim();
  });

  imageInput?.addEventListener('change', () => {
    const file = imageInput.files?.[0];
    if (!file) return;
    if (selectedImageUrl) URL.revokeObjectURL(selectedImageUrl);
    selectedImageUrl = URL.createObjectURL(file);
    [uploadPreview, previewImage].forEach((image) => {
      if (image) image.src = selectedImageUrl;
    });
    uploadPreview?.removeAttribute('hidden');
    uploadPlaceholder?.setAttribute('hidden', '');
    previewImageWrap?.removeAttribute('hidden');
    if (removeImage) {
      removeImage.checked = false;
      removeImage.disabled = false;
    }
  });

  removeImage?.addEventListener('change', () => {
    if (!removeImage.checked) return;
    uploadPreview?.setAttribute('hidden', '');
    uploadPlaceholder?.removeAttribute('hidden');
    previewImageWrap?.setAttribute('hidden', '');
    if (imageInput) imageInput.value = '';
  });

  const closeModal = () => {
    if (!previewModal) return;
    previewModal.hidden = true;
    document.body.classList.remove('popup-preview-open');
    modalContent?.replaceChildren();
    form.querySelector('[data-open-popup-preview]')?.focus({ preventScroll: true });
  };

  form.querySelector('[data-open-popup-preview]')?.addEventListener('click', () => {
    if (!previewCard || !modalContent || !previewModal) return;
    modalContent.replaceChildren(previewCard.cloneNode(true));
    previewModal.hidden = false;
    document.body.classList.add('popup-preview-open');
    previewModal.querySelector('[data-close-popup-preview]')?.focus({ preventScroll: true });
  });
  previewModal?.querySelector('[data-close-popup-preview]')?.addEventListener('click', closeModal);
  previewModal?.addEventListener('click', (event) => {
    if (event.target === previewModal) closeModal();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && previewModal && !previewModal.hidden) closeModal();
  });
  window.addEventListener('beforeunload', () => {
    if (selectedImageUrl) URL.revokeObjectURL(selectedImageUrl);
  });
})();
