// accordion.js — component พับ/กางที่ใช้ร่วมกันใน redesign core
// Markup:
// <section class="fp-accordion" data-accordion>
//   <button class="fp-accordion-head" data-accordion-head>หัวข้อ <i class="ti ti-chevron-down"></i></button>
//   <div class="fp-accordion-body">...</div>
// </section>
function setAccordionOpen(root, open) {
  if (!root) return;
  const head = root.querySelector('[data-accordion-head]');
  root.classList.toggle('open', !!open);
  head?.setAttribute('aria-expanded', String(!!open));
}

function initAccordions(scope = document) {
  scope.querySelectorAll('[data-accordion]').forEach((root) => {
    if (root.dataset.accordionBound) return;
    root.dataset.accordionBound = '1';
    const head = root.querySelector('[data-accordion-head]');
    const body = root.querySelector('.fp-accordion-body');
    if (!head || !body) return;
    if (!body.id) body.id = `acc-${Math.random().toString(36).slice(2, 9)}`;
    head.setAttribute('aria-controls', body.id);
    head.setAttribute('aria-expanded', String(root.classList.contains('open')));
    head.addEventListener('click', () => setAccordionOpen(root, !root.classList.contains('open')));
  });
}

if (typeof document !== 'undefined') {
  document.addEventListener('DOMContentLoaded', () => initAccordions());
}

export { initAccordions, setAccordionOpen };
