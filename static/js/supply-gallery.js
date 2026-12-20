(() => {
  'use strict';

  const section = document.querySelector('[data-gallery]');
  if (!section || !window.ResizeObserver || !window.IntersectionObserver) return;

  const gallery = section.querySelector('.supply-gallery');
  const controls = section.querySelector('.gallery-controls');
  const toggle = controls?.querySelector('[data-play]');
  const status = section.querySelector('[data-gallery-status]');
  const slides = gallery ? [...gallery.children] : [];
  const count = slides.length;
  if (!gallery || !controls || !toggle || !count) return;

  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const DWELL = 4700;
  const DURATION = 550;
  const WHEEL_IDLE = 120;
  const WHEEL_THRESHOLD = 8;
  const DRAG_THRESHOLD = 7;

  let playing = !reduced.matches;
  let visible = false;
  let position = 0;
  let stride = 0;
  let frame = 0;
  let step = null;
  let timer = 0;
  let drag = null;
  let suppressClick = false;
  let pointerIntent = null;
  let wheelNet = 0;
  let wheelTimer = 0;

  const mod = value => ((value % count) + count) % count;
  const activeIndex = () => mod(Math.round(-position));

  function paint() {
    slides.forEach((slide, index) => {
      const slot = mod(index + position + 1) - 1;
      slide.style.transform = 'translate3d(' + (slot * stride) + 'px,0,0)';
    });
  }

  function announce() {
    if (!status) return;
    const slide = slides[activeIndex()];
    status.textContent = slide.getAttribute('aria-label') || ('Slide ' + (activeIndex() + 1) + ' of ' + count);
  }

  function clearDwell() {
    if (timer) {
      clearTimeout(timer);
      timer = 0;
    }
  }

  function schedule() {
    if (step) {
      if (!frame) frame = requestAnimationFrame(tick);
      return;
    }
    cancelAnimationFrame(frame);
    frame = 0;
    if (!playing || !visible || document.hidden || drag?.active) {
      clearDwell();
      return;
    }
    if (timer) return;
    timer = setTimeout(() => {
      timer = 0;
      if (playing && visible && !document.hidden && !step && !drag?.active) {
        go(1, { auto: true });
      }
    }, DWELL);
  }

  function stopRotation() {
    if (!playing) {
      clearDwell();
      return;
    }
    setPlaying(false);
  }

  function setPlaying(value) {
    playing = value;
    toggle.setAttribute('aria-label', playing ? 'Pause automatic scrolling' : 'Start automatic scrolling');
    const icon = toggle.firstElementChild;
    if (icon) icon.className = 'bi ' + (playing ? 'bi-pause-fill' : 'bi-play-fill');
    if (!playing) clearDwell();
    schedule();
  }

  function finish(move) {
    if (move.announce) announce();
    if (move.focusSlide) {
      const link = slides[activeIndex()]?.querySelector('a, button, summary, input');
      if (link) link.focus({ preventScroll: true });
    }
    schedule();
  }

  function moveTo(target, options = {}) {
    clearDwell();
    const move = {
      from: position,
      to: target,
      delta: target - position,
      start: performance.now(),
      announce: Boolean(options.announce),
      focusSlide: Boolean(options.focusSlide),
    };
    if (reduced.matches || !stride) {
      position = target;
      paint();
      finish(move);
      return;
    }
    step = move;
    if (!frame) frame = requestAnimationFrame(tick);
  }

  function go(direction, options = {}) {
    if (!options.auto) stopRotation();
    const base = step ? step.to : Math.round(position);
    moveTo(base - direction, options);
  }

  function tick(time) {
    frame = 0;
    if (!step) {
      schedule();
      return;
    }
    const progress = Math.min(1, (time - step.start) / DURATION);
    const eased = 1 - Math.pow(1 - progress, 3);
    position = step.from + step.delta * eased;
    paint();
    if (progress >= 1) {
      const move = step;
      step = null;
      position = move.to;
      paint();
      finish(move);
      return;
    }
    frame = requestAnimationFrame(tick);
  }

  function measure() {
    const slide = slides[0];
    if (!slide) return;
    stride = slide.getBoundingClientRect().width + (parseFloat(getComputedStyle(gallery).columnGap) || 0);
  }

  gallery.classList.add('is-looping');
  controls.hidden = false;
  measure();
  paint();

  new ResizeObserver(() => {
    measure();
    paint();
  }).observe(gallery);

  new IntersectionObserver(entries => {
    visible = entries[0].isIntersecting;
    schedule();
  }).observe(gallery);

  document.addEventListener('visibilitychange', schedule);

  reduced.addEventListener('change', () => {
    if (!reduced.matches) return;
    if (step) {
      position = step.to;
      step = null;
      cancelAnimationFrame(frame);
      frame = 0;
      paint();
    }
    setPlaying(false);
  });

  // Pressing Pause stops rotation even though focus entering the carousel also stops it.
  toggle.addEventListener('pointerdown', () => {
    pointerIntent = playing;
  });
  toggle.addEventListener('click', () => {
    const intendedPause = pointerIntent === true;
    pointerIntent = null;
    if (intendedPause) {
      setPlaying(false);
      return;
    }
    setPlaying(!playing);
  });

  controls.querySelectorAll('[data-step]').forEach(button => {
    button.addEventListener('click', () => {
      go(Number(button.dataset.step), { announce: true });
    });
  });

  // Hover or focus stops rotation until the visitor explicitly presses Play.
  section.addEventListener('pointerenter', event => {
    if (event.pointerType === 'mouse') stopRotation();
  });

  section.addEventListener('focusin', event => {
    stopRotation();
    const target = event.target;
    if (!(target instanceof Element) || !target.matches(':focus-visible')) return;
    const slide = target.closest('.supply-slide');
    if (!slide || !gallery.contains(slide)) return;
    const index = slides.indexOf(slide);
    if (index < 0) return;
    if (!step && mod(Math.round(-position)) === index) return;
    step = null;
    cancelAnimationFrame(frame);
    frame = 0;
    clearDwell();
    position = -index;
    paint();
  });

  section.addEventListener('keydown', event => {
    if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    const target = event.target;
    if (!(target instanceof Element) || !section.contains(target)) return;
    if (target.closest('input, textarea, select, [contenteditable="true"]')) return;
    event.preventDefault();
    const inSlide = Boolean(target.closest('.supply-gallery'));
    go(event.key === 'ArrowRight' ? 1 : -1, { announce: true, focusSlide: inSlide });
  });

  // Drag or swipe with a pointer; vertical motion remains a normal scroll.
  gallery.addEventListener('pointerdown', event => {
    if (!event.isPrimary || event.button !== 0 || !stride) return;
    suppressClick = false;
    drag = {
      id: event.pointerId,
      active: false,
      startX: event.clientX,
      startY: event.clientY,
      x: event.clientX,
      from: position,
    };
  });

  gallery.addEventListener('pointermove', event => {
    if (!drag || drag.id !== event.pointerId) return;
    if (!drag.active) {
      const dx = event.clientX - drag.startX;
      const dy = event.clientY - drag.startY;
      if (Math.abs(dx) < DRAG_THRESHOLD) return;
      if (Math.abs(dy) > Math.abs(dx)) {
        drag = null;
        return;
      }
      drag.active = true;
      stopRotation();
      step = null;
      cancelAnimationFrame(frame);
      frame = 0;
      clearDwell();
      suppressClick = true;
      drag.x = event.clientX;
      drag.from = position;
      try {
        gallery.setPointerCapture(event.pointerId);
      } catch (error) {
        // Pointer capture is a progressive enhancement.
      }
    }
    position = drag.from + (event.clientX - drag.x) / stride;
    paint();
  });

  function release(event) {
    if (!drag || drag.id !== event.pointerId) return;
    const current = drag;
    drag = null;
    if (!current.active) return;
    if (gallery.hasPointerCapture?.(event.pointerId)) {
      gallery.releasePointerCapture(event.pointerId);
    }
    const base = Math.round(current.from);
    const travelled = position - current.from;
    const threshold = Math.max(DRAG_THRESHOLD, Math.min(48, stride * 0.16));
    let target = base;
    if (event.type !== 'pointercancel' && Math.abs(travelled * stride) >= threshold) {
      target = base - (travelled < 0 ? 1 : -1);
    }
    moveTo(target, { announce: target !== base });
  }

  window.addEventListener('pointerup', release);
  window.addEventListener('pointercancel', release);

  gallery.addEventListener('click', event => {
    if (!event.detail) return;
    if (step) {
      event.preventDefault();
      return;
    }
    if (!suppressClick) return;
    suppressClick = false;
    event.preventDefault();
  });

  // Trackpad and horizontal wheel gestures; vertical page scrolling is untouched.
  gallery.addEventListener('wheel', event => {
    if (event.ctrlKey || !event.deltaX || Math.abs(event.deltaX) <= Math.abs(event.deltaY)) return;
    event.preventDefault();
    stopRotation();
    const scale = event.deltaMode === 1 ? 16 : 1;
    wheelNet += event.deltaX * scale;
    clearTimeout(wheelTimer);
    wheelTimer = setTimeout(() => {
      wheelTimer = 0;
      const delta = wheelNet;
      wheelNet = 0;
      if (Math.abs(delta) >= WHEEL_THRESHOLD) go(delta > 0 ? 1 : -1, { announce: true });
    }, WHEEL_IDLE);
  }, { passive: false });

  setPlaying(playing);
})();
