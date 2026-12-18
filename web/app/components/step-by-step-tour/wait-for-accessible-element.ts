// Wait until the active modal releases its background before opening or focusing tour UI.
// After a release, run on the next task so the closing modal finishes returning focus first.
export function waitForAccessibleElement(element: HTMLElement, onReady: () => void) {
  const view = element.ownerDocument.defaultView ?? window
  let observer: MutationObserver | undefined
  let readyTimeout: number | undefined
  function check() {
    observer?.disconnect()
    const boundary = element.closest('[aria-hidden="true"], [inert]')
    if (boundary) {
      observer ??= new MutationObserver(check)
      observer.observe(boundary, { attributeFilter: ['aria-hidden', 'inert'] })
    } else if (observer) {
      readyTimeout = view.setTimeout(onReady)
    } else {
      onReady()
    }
  }
  check()
  return () => {
    observer?.disconnect()
    view.clearTimeout(readyTimeout)
  }
}
