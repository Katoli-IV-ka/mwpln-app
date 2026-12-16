"use strict";

window.planMotion = (() => {
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const styles = getComputedStyle(document.documentElement);
  const tokens = ["press", "feedback", "content", "panel", "chart"];
  const duration = Object.fromEntries(tokens.map(name => [
    name, Number.parseFloat(styles.getPropertyValue("--motion-" + name)),
  ]));
  const easing = {
    out: styles.getPropertyValue("--motion-out").trim(),
    in: styles.getPropertyValue("--motion-in").trim(),
  };
  const running = new Set();
  const current = new WeakMap();
  let copyNumber = 0;
  const timingReady = tokens.every(name => Number.isFinite(duration[name]));
  const enabled = () => timingReady && !reduced.matches && typeof Element.prototype.animate === "function";

  function animate(element, frames, timing = "content", { delay = 0, direction = "out" } = {}) {
    if (!element || !enabled()) return null;
    current.get(element)?.cancel();
    const animation = element.animate(frames, {
      duration: duration[timing], easing: easing[direction], delay, fill: "backwards",
    });
    running.add(animation);
    current.set(element, animation);
    const cleanup = () => {
      running.delete(animation);
      if (current.get(element) === animation) current.delete(element);
    };
    animation.finished.then(cleanup, cleanup);
    return animation;
  }

  reduced.addEventListener("change", event => {
    if (event.matches) for (const animation of running) animation.cancel();
  });

  function enter(element, { x = 0, y = 6, delay = 0, timing = "content" } = {}) {
    return animate(element, [
      { transform: `translate3d(${x}px, ${y}px, 0)`, opacity: .1 },
      { transform: "translate3d(0, 0, 0)", opacity: 1 },
    ], timing, { delay });
  }

  function number(element, value) {
    if (element.textContent === value) return;
    element.textContent = value;
    element.classList.add("motion-counter");
    animate(element, [
      { opacity: .35, transform: "translateY(3px)" },
      { opacity: 1, transform: "translateY(0)" },
    ], "feedback");
  }

  function visible(rect, bounds) {
    return rect.width && rect.height && rect.bottom > bounds.top && rect.top < bounds.bottom;
  }

  function screenBounds(root) {
    if (getComputedStyle(root).overflowY === "visible")
      return { top: 0, bottom: innerHeight };
    const bounds = root.getBoundingClientRect();
    return { top: Math.max(0, bounds.top), bottom: Math.min(innerHeight, bounds.bottom) };
  }

  // Decorative copies disappear on finish or cancel and never receive input.
  function exit(element, rect = null) {
    if (!enabled() || !element.isConnected) return;
    rect ||= element.getBoundingClientRect();
    if (!visible(rect, { top: 0, bottom: innerHeight })) return;
    const clone = element.cloneNode(true);
    clone.removeAttribute("id");
    for (const child of clone.querySelectorAll("[id]")) child.removeAttribute("id");
    for (const child of [clone, ...clone.querySelectorAll("*")]) {
      for (const { name } of [...child.attributes])
        if (name.startsWith("data-")) child.removeAttribute(name);
    }
    const wrapper = document.createElement("div");
    wrapper.className = "motion-ghost-layer";
    wrapper.inert = true;
    wrapper.setAttribute("aria-hidden", "true");
    clone.classList.add("motion-ghost");
    Object.assign(clone.style, {
      left: rect.left + "px", top: rect.top + "px", width: rect.width + "px",
      height: rect.height + "px", overflow: "hidden",
    });
    wrapper.append(clone);
    document.body.append(wrapper);
    const effect = animate(clone, [
      { opacity: .8, transform: "translateY(0)" },
      { opacity: 0, transform: "translateY(-4px)" },
    ], "feedback", { direction: "in" });
    effect.finished.then(() => wrapper.remove(), () => wrapper.remove());
  }

  function rows(root, selector, key, render, { removed } = {}) {
    if (!enabled() || root.classList.contains("day-order-active")) return render();
    const before = new Map();
    const bounds = screenBounds(root);
    for (const element of root.querySelectorAll(selector)) {
      const rect = element.getBoundingClientRect();
      if (visible(rect, bounds)) before.set(key(element), { rect, element });
      if (before.size >= 30) break;
    }

    // Collect the one real deletion while its styles and geometry are available.
    const retired = removed && before.get(removed);
    if (retired) exit(retired.element, retired.rect);

    render();
    const after = [];
    for (const element of root.querySelectorAll(selector)) {
      const rect = element.getBoundingClientRect();
      if (visible(rect, bounds)) after.push({ element, rect });
      if (after.length >= 30) break;
    }
    let entering = 0;
    for (const { element, rect } of after) {
      if (element.contains(document.activeElement)) continue;
      const previous = before.get(key(element));
      if (!previous) {
        enter(element, { delay: Math.min(entering++, 3) * 18 });
        continue;
      }
      if (previous.element.dataset.completed !== element.dataset.completed) {
        animate(element.querySelector(".task-check svg, .habit-check svg"), [
          { scale: .65 }, { scale: 1 },
        ], "content");
      }
      const x = previous.rect.left - rect.left;
      const y = previous.rect.top - rect.top;
      if (Math.abs(x) + Math.abs(y) > 1) {
        animate(element, [
          { transform: `translate3d(${x}px, ${y}px, 0)` },
          { transform: "translate3d(0, 0, 0)" },
        ]);
      }
    }
  }

  function drawChart(wrapper) {
    const layer = wrapper.querySelector(".motion-chart-reveal");
    const chart = layer.querySelector("svg");
    // Equal and opposite transforms reveal the line without changing its geometry.
    animate(layer, [{ transform: "translateX(-100%)" }, { transform: "translateX(0)" }], "chart");
    animate(chart, [{ transform: "translateX(100%)" }, { transform: "translateX(0)" }], "chart");
  }

  function copyChart(svg) {
    if (!enabled()) return null;
    const clone = svg.cloneNode(true);
    clone.classList.add("motion-chart-previous");
    clone.removeAttribute("role");
    clone.removeAttribute("aria-label");
    clone.setAttribute("aria-hidden", "true");
    clone.querySelector("[data-chart-cursor]")?.removeAttribute("data-chart-cursor");
    const prefix = "motion-chart-" + ++copyNumber + "-";
    for (const node of clone.querySelectorAll("[id]")) node.id = prefix + node.id;
    for (const node of clone.querySelectorAll("*")) {
      for (const attribute of ["fill", "stroke", "filter", "href"]) {
        const value = node.getAttribute(attribute);
        if (!value) continue;
        const next = attribute === "href" && value.startsWith("#")
          ? "#" + prefix + value.slice(1)
          : value.replace(/url\(#([^)]+)\)/g, (_, id) => `url(#${prefix}${id})`);
        if (next !== value) node.setAttribute(attribute, next);
      }
    }
    return clone;
  }

  function updateChart(wrapper, previous) {
    if (!enabled()) return;
    const layer = wrapper.querySelector(".motion-chart-reveal");
    const svg = layer.querySelector("svg");
    current.get(layer)?.cancel();
    wrapper.querySelector(".motion-chart-previous")?.remove();
    if (previous) {
      wrapper.append(previous);
      const fade = animate(previous, [{ opacity: .85 }, { opacity: 0 }], "chart");
      fade.finished.then(() => previous.remove(), () => previous.remove());
    }
    animate(svg, [{ opacity: .28, transform: "translateY(2px)" },
      { opacity: 1, transform: "translateY(0)" }], "chart");
  }

  const previousValues = new WeakMap();
  const fieldSelector = "textarea, input:not([type=checkbox]):not([type=radio]):not([type=hidden]), select, [contenteditable]";
  document.addEventListener("focusin", event => {
    const field = event.target;
    if (!field.matches(fieldSelector)) return;
    previousValues.set(field, (field.value ?? field.textContent).trim());
    animate(field, [{ opacity: .72 }, { opacity: 1 }], "feedback");
  });
  document.addEventListener("input", event => {
    const field = event.target;
    if (!field.matches(fieldSelector) || event.isComposing) return;
    const value = (field.value ?? field.textContent).trim();
    const previous = previousValues.get(field);
    previousValues.set(field, value);
    if (previous !== undefined && (Boolean(previous) !== Boolean(value) || field.type === "number"))
      animate(field, [{ opacity: .64 }, { opacity: 1 }], "feedback");
  });

  const panelSelector = ".composer-modal-card, .period-popover > div, .project-add-content, " +
    ".project-settings-dialog, .habit-add-content, .habit-view-card, .home-block-dialog, .task-edit-dialog";
  const panels = ".composer-popover, .period-popover, .project-add-panel, .project-settings-overlay, " +
    ".habit-add-panel, .habit-view-overlay, .home-block-overlay, .task-edit-overlay, .heatmap-popover";
  new MutationObserver(records => {
    if (!enabled()) return;
    const changed = new Set();
    const selected = new Set();
    for (const record of records) {
      if (record.attributeName === "hidden") changed.add(record.target);
      else if (record.target.matches('[aria-pressed="true"]')) selected.add(record.target);
    }
    for (const control of selected)
      animate(control, [{ scale: .96 }, { scale: 1 }], "feedback");
    for (const panel of changed) {
      if (!panel.matches(panels) || panel.hidden) continue;
      const contents = panel.querySelectorAll(panelSelector);
      if (panel.matches(".heatmap-popover") || !CSS.supports("transition-behavior", "allow-discrete"))
        enter(panel, { y: 3, timing: "panel" });
      for (const content of contents) enter(content, { y: 8, timing: "panel" });
    }
  }).observe(document.body, { attributes: true, subtree: true, attributeFilter: ["hidden", "aria-pressed"] });

  return { animate, enter, exit, number, rows, drawChart, copyChart, updateChart, enabled };
})();
