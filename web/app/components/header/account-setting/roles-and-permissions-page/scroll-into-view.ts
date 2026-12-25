/** A ref that brings its element into view when it is attached. It is stable, so it runs once. */
export const scrollIntoView = (element: HTMLElement | null) => {
  element?.scrollIntoView({ block: 'nearest' })
}
