import { afterEach, describe, expect, it } from 'vite-plus/test'
import { cleanup, render } from 'vitest-browser-react'
import { PasswordField, PasswordFieldGroup, PasswordFieldInput } from '../../password-field'
import { ScrollArea, ScrollAreaContent, ScrollAreaViewport } from '../../scroll-area'
import { CSPProvider } from '../index'

const BASE_UI_STYLE_SELECTOR = 'style[data-precedence="base-ui:low"]'

function findInjectedStyle(fragment: string) {
  return Array.from(document.querySelectorAll<HTMLStyleElement>('style')).find((style) =>
    style.textContent?.includes(fragment),
  )
}

function clearBaseUiStyles() {
  for (const style of document.querySelectorAll<HTMLStyleElement>(BASE_UI_STYLE_SELECTOR)) {
    style.remove()
  }
}

describe('CSPProvider', () => {
  afterEach(async () => {
    await cleanup()
    clearBaseUiStyles()
  })

  it('prevents inline style elements from being injected when disableStyleElements is true', async () => {
    clearBaseUiStyles()

    await render(
      <CSPProvider disableStyleElements>
        <ScrollArea>
          <ScrollAreaViewport>
            <ScrollAreaContent>Scrollable content</ScrollAreaContent>
          </ScrollAreaViewport>
        </ScrollArea>
        <PasswordField>
          <PasswordFieldGroup>
            <PasswordFieldInput aria-label="Password" autoComplete="current-password" />
          </PasswordFieldGroup>
        </PasswordField>
      </CSPProvider>,
    )

    expect(findInjectedStyle('base-ui-disable-scrollbar')).toBeUndefined()
    expect(findInjectedStyle('base-ui-hide-native-reveal')).toBeUndefined()
  })

  it('applies nonce to inline style elements injected by Dify UI components', async () => {
    clearBaseUiStyles()

    await render(
      <CSPProvider nonce="dify-test-nonce">
        <ScrollArea>
          <ScrollAreaViewport>
            <ScrollAreaContent>Scrollable content</ScrollAreaContent>
          </ScrollAreaViewport>
        </ScrollArea>
        <PasswordField>
          <PasswordFieldGroup>
            <PasswordFieldInput aria-label="Password" autoComplete="current-password" />
          </PasswordFieldGroup>
        </PasswordField>
      </CSPProvider>,
    )

    const scrollbarStyle = findInjectedStyle('base-ui-disable-scrollbar')
    const revealStyle = findInjectedStyle('base-ui-hide-native-reveal')

    expect(scrollbarStyle).toBeDefined()
    expect(scrollbarStyle?.nonce || scrollbarStyle?.getAttribute('nonce')).toBe('dify-test-nonce')
    expect(revealStyle).toBeDefined()
    expect(revealStyle?.nonce || revealStyle?.getAttribute('nonce')).toBe('dify-test-nonce')
  })
})
