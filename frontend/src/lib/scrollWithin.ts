/**
 * Bring `el` to the top (or centre) of the nearest scrolling ancestor -- and
 * of nothing else.
 *
 * `Element.scrollIntoView` scrolls every ancestor that can scroll, the page
 * shell included: a divider brought into view from the chat lifted the whole
 * layout, header and all, so the header's buttons sat clipped against the
 * right panel until a reload.
 */
export function scrollWithin(
  el: Element | null | undefined,
  {
    block = 'start',
    behavior = 'auto'
  }: {
    block?: 'start' | 'center';
    behavior?: ScrollBehavior;
  } = {}
): void {
  if (!el) return;
  let box = el.parentElement;
  while (box) {
    const { overflowY } = getComputedStyle(box);
    if (
      (overflowY === 'auto' || overflowY === 'scroll') &&
      box.scrollHeight > box.clientHeight
    )
      break;
    box = box.parentElement;
  }
  if (!box) return;
  const offset =
    el.getBoundingClientRect().top -
    box.getBoundingClientRect().top +
    box.scrollTop;
  const top =
    block === 'center'
      ? offset - (box.clientHeight - el.getBoundingClientRect().height) / 2
      : offset;
  box.scrollTo({ top: Math.max(0, top), behavior });
}
