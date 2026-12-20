(() => {
  'use strict';

  const root = document.querySelector('[data-service-index]');
  if (!root) return;

  const links = [...root.querySelectorAll('[data-service-link]')];
  const panels = [...root.querySelectorAll('[data-service-panel]')];
  const keys = new Set(panels.map(panel => panel.dataset.servicePanel));
  if (!links.length || !panels.length) return;

  const keyFromHash = () => {
    try {
      return decodeURIComponent(location.hash.replace(/^#/, ''));
    } catch (error) {
      return '';
    }
  };

  function activate(key) {
    if (!keys.has(key)) return;
    root.classList.add('is-enhanced');
    links.forEach(link => {
      if (link.dataset.serviceLink === key) link.setAttribute('aria-current', 'true');
      else link.removeAttribute('aria-current');
    });
    panels.forEach(panel => {
      const active = panel.dataset.servicePanel === key;
      panel.classList.toggle('is-active', active);
      panel.hidden = !active;
    });
  }

  function keyForLink(link) {
    return link.dataset.serviceLink || '';
  }

  function activeFromHash() {
    const hashKey = keyFromHash();
    if (keys.has(hashKey)) return hashKey;
    const linked = links.find(link => link.getAttribute('href') === '#' + hashKey);
    return linked ? keyForLink(linked) : links[0].dataset.serviceLink;
  }

  activate(activeFromHash());

  links.forEach(link => {
    link.addEventListener('click', event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
      event.preventDefault();
      const key = keyForLink(link);
      activate(key);
      if (key) history.replaceState(null, '', '#' + key);
    });
  });

  window.addEventListener('hashchange', () => activate(activeFromHash()));
})();
