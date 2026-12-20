(() => {
  'use strict';

  const revealItems = [...document.querySelectorAll('[data-reveal]')];
  const mediaItems = [...document.querySelectorAll('[data-reveal-media]')];
  const stepGroups = [...document.querySelectorAll('[data-steps]')];
  const observed = [...revealItems, ...mediaItems, ...stepGroups];
  if (!observed.length || !('IntersectionObserver' in window)) return;

  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  if (reduced.matches) return;

  const groups = new WeakMap();
  revealItems.forEach(item => {
    const parent = item.parentElement;
    const index = groups.get(parent) || 0;
    groups.set(parent, index + 1);
    item.style.setProperty('--reveal-index', Math.min(index, 7));
  });

  stepGroups.forEach(group => {
    [...group.querySelectorAll('[data-step]')].forEach((step, index) => {
      step.style.setProperty('--step-index', index);
    });
    group.classList.add('steps-ready');
  });

  const root = document.documentElement;
  if (revealItems.length) root.classList.add('reveal-ready');
  if (mediaItems.length) root.classList.add('media-reveal-ready');

  const observer = new IntersectionObserver((entries, instance) => {
    entries.forEach(entry => {
      if (!entry.isIntersecting) return;
      entry.target.classList.add('is-visible');
      instance.unobserve(entry.target);
    });
  }, { rootMargin: '0px 0px -8% 0px', threshold: 0.12 });

  observed.forEach(item => observer.observe(item));

  reduced.addEventListener?.('change', event => {
    if (!event.matches) return;
    observer.disconnect();
    observed.forEach(item => item.classList.add('is-visible'));
    root.classList.remove('reveal-ready', 'media-reveal-ready');
    stepGroups.forEach(group => group.classList.remove('steps-ready'));
  });
})();
