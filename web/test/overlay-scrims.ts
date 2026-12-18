/**
 * Counts visible elements painted with the modal overlay color that cover the whole viewport.
 */
export function visibleViewportScrims() {
  const probe = document.createElement('div')
  probe.style.backgroundColor = 'var(--color-background-overlay)'
  document.body.append(probe)
  const overlayColor = getComputedStyle(probe).backgroundColor
  probe.remove()
  return [...document.querySelectorAll<HTMLElement>('body *')].filter((element) => {
    const style = getComputedStyle(element)
    const bounds = element.getBoundingClientRect()
    return (
      overlayColor !== 'rgba(0, 0, 0, 0)' &&
      style.backgroundColor === overlayColor &&
      style.display !== 'none' &&
      style.visibility === 'visible' &&
      Number(style.opacity) > 0 &&
      bounds.left <= 0 &&
      bounds.top <= 0 &&
      bounds.right >= window.innerWidth &&
      bounds.bottom >= window.innerHeight
    )
  }).length
}
