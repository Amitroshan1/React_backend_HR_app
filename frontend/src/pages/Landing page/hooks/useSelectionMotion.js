import { useLayoutEffect, useRef, useState } from "react";

// Keep the selected node in its normal layout. Only the decorative plate moves.
export function useSelectionIndicator(selected) {
  const ref = useRef(null);

  useLayoutEffect(() => {
    const group = ref.current;
    const button = group?.querySelector('[aria-pressed="true"]');
    if (!group || !button) return undefined;

    const position = () => {
      group.style.setProperty("--selection-x", `${button.offsetLeft}px`);
      group.style.setProperty("--selection-y", `${button.offsetTop}px`);
      group.style.setProperty("--selection-width", `${button.offsetWidth}px`);
      group.style.setProperty("--selection-height", `${button.offsetHeight}px`);
    };

    position();
    if (typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(position);
    observer.observe(group);
    for (const item of group.children) observer.observe(item);
    return () => observer.disconnect();
  }, [selected]);

  return ref;
}

export function useDirectionalSelection() {
  const [{ index, direction }, setSelection] = useState({ index: 0, direction: 1 });
  const select = (next) => {
    setSelection((current) => next === current.index
      ? current
      : { index: next, direction: Math.sign(next - current.index) });
  };
  return [index, select, direction];
}
