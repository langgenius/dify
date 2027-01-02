import type { Page } from '@playwright/test'

declare global {
  // oxlint-disable-next-line typescript/consistent-type-definitions -- Augment the browser Window interface.
  interface Window {
    __hiddenContent?: string[]
  }
}

/**
 * Records content that React hides again after showing it. A Suspense boundary marks such content
 * with an inline `display: none !important`, which users see as the page flashing back to loading.
 */
export async function recordHiddenContent(page: Page) {
  await page.addInitScript(() => {
    const hiddenContent: string[] = (window.__hiddenContent = [])
    const getContent = (element: HTMLElement) => {
      const copy = element.cloneNode(true) as HTMLElement
      // One loading indicator replacing another hides no content.
      copy.querySelectorAll('[role="progressbar"]').forEach((indicator) => indicator.remove())
      return copy.textContent.trim()
    }
    new MutationObserver((mutations) => {
      for (const { target } of mutations) {
        if (!(target instanceof HTMLElement) || !target.closest('#root')) continue
        if (target.style.getPropertyPriority('display') !== 'important') continue
        const content = target.style.display === 'none' ? getContent(target) : ''
        if (content) hiddenContent.push(content.slice(0, 100))
      }
    }).observe(document, { attributes: true, attributeFilter: ['style'], subtree: true })
  })
}

export const getHiddenContent = (page: Page) => page.evaluate(() => window.__hiddenContent ?? [])
