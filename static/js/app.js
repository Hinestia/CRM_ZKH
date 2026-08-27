/* Небольшие помощники интерфейса поверх HTMX. */
(function () {
  'use strict';

  var MODAL_ROOT = 'modal-root';

  function closeModal() {
    var root = document.getElementById(MODAL_ROOT);
    if (root) root.innerHTML = '';
  }

  // Esc закрывает открытое модальное окно.
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') closeModal();
  });

  // Клик по подложке закрывает окно, клик внутри — нет.
  document.addEventListener('click', function (event) {
    if (event.target && event.target.classList.contains('dialog-backdrop')) {
      closeModal();
    }
  });

  // Кнопки с data-close-modal внутри partial-шаблонов.
  document.addEventListener('click', function (event) {
    var trigger = event.target.closest('[data-close-modal]');
    if (trigger) {
      event.preventDefault();
      closeModal();
    }
  });

  // Ответ 204 + HX-Redirect обрабатывает сам HTMX; здесь только уборка
  // контейнера, если сервер вернул пустое тело.
  document.body.addEventListener('htmx:afterSwap', function (event) {
    if (event.detail.target.id === MODAL_ROOT && !event.detail.target.innerHTML.trim()) {
      closeModal();
    }
  });

  // Уведомления гаснут через 5 секунд.
  window.setTimeout(function () {
    var box = document.getElementById('messages');
    if (box) box.remove();
  }, 5000);
})();
