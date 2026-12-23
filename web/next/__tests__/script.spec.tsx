import { render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import Script from '../script'

type HappyDomWindow = Window & {
  happyDOM?: {
    settings: {
      disableJavaScriptFileLoading: boolean
    }
  }
}

describe('Script compatibility shim', () => {
  let previousFileLoading = false

  beforeEach(() => {
    const happyWindow = window as HappyDomWindow
    if (happyWindow.happyDOM) {
      previousFileLoading = happyWindow.happyDOM.settings.disableJavaScriptFileLoading
      happyWindow.happyDOM.settings.disableJavaScriptFileLoading = true
    }
  })

  afterEach(() => {
    const happyWindow = window as HappyDomWindow
    if (happyWindow.happyDOM) {
      happyWindow.happyDOM.settings.disableJavaScriptFileLoading = previousFileLoading
    }
    document.head
      .querySelectorAll('script#inline-first, script#inline-second, script#ext-test')
      .forEach((node) => node.remove())
  })

  it('appends inline scripts imperatively in order, preserves nonce, and deduplicates by id', () => {
    const onLoadFirst = vi.fn()
    const onReadyFirst = vi.fn()

    const { rerender } = render(
      <>
        <Script
          id="inline-first"
          nonce="csp-nonce-123"
          onLoad={onLoadFirst}
          onReady={onReadyFirst}
        >
          {'window.__first = 1;'}
        </Script>
        <Script
          id="inline-second"
          dangerouslySetInnerHTML={{
            __html: 'window.__second = 2;',
          }}
        />
      </>,
    )

    expect(onLoadFirst).toHaveBeenCalledTimes(1)
    expect(onReadyFirst).toHaveBeenCalledTimes(1)

    const scripts = Array.from(
      document.head.querySelectorAll<HTMLScriptElement>('script#inline-first, script#inline-second'),
    )
    expect(scripts.map((node) => node.id)).toEqual(['inline-first', 'inline-second'])
    expect(scripts[0]?.nonce).toBe('csp-nonce-123')
    expect(scripts[0]?.text).toBe('window.__first = 1;')
    expect(scripts[0]?.dataset.loaded).toBe('true')
    expect(scripts[1]?.text).toBe('window.__second = 2;')

    // Re-rendering with the same id must keep the original executed script element.
    rerender(
      <Script id="inline-first" nonce="csp-nonce-123">
        {'window.__first = 999;'}
      </Script>,
    )
    expect(document.head.querySelectorAll('script#inline-first')).toHaveLength(1)
    expect(document.head.querySelector<HTMLScriptElement>('script#inline-first')?.text).toBe(
      'window.__first = 1;',
    )
  })

  it('appends external scripts to document.head with security attributes', () => {
    const appended: HTMLScriptElement[] = []
    const appendSpy = vi.spyOn(document.head, 'appendChild').mockImplementation((node) => {
      if (node instanceof HTMLScriptElement) appended.push(node)
      return node
    })

    try {
      render(
        <Script
          id="ext-test"
          src="https://example.com/widget.js"
          nonce="nonce-ext"
          crossOrigin="anonymous"
          data-domain="dify.ai"
        />,
      )

      expect(appended).toHaveLength(1)
      const extScript = appended[0]
      expect(extScript?.id).toBe('ext-test')
      expect(extScript?.src).toBe('https://example.com/widget.js')
      expect(extScript?.nonce).toBe('nonce-ext')
      expect(extScript?.crossOrigin).toBe('anonymous')
      expect(extScript?.getAttribute('data-domain')).toBe('dify.ai')
    } finally {
      appendSpy.mockRestore()
    }
  })

  it('loads a failed script again on the next mount', () => {
    const first = render(<Script id="ext-test" type="text/plain" src="https://cdn.test/a.js" onError={vi.fn()} />)
    const failed = document.querySelector('script#ext-test')!
    failed.dispatchEvent(new Event('error'))
    first.unmount()
    const onError = vi.fn()

    render(<Script id="ext-test" type="text/plain" src="https://cdn.test/a.js" onError={onError} />)
    const retried = document.querySelector('script#ext-test')!

    expect(retried).not.toBe(failed)
    retried.dispatchEvent(new Event('error'))
    expect(onError).toHaveBeenCalledOnce()
  })

  it('is ready at once when the script finished loading between two mounts', () => {
    const first = render(<Script id="ext-test" type="text/plain" src="https://cdn.test/a.js" />)
    first.unmount()
    document.querySelector('script#ext-test')!.dispatchEvent(new Event('load'))
    const onReady = vi.fn()

    render(<Script id="ext-test" type="text/plain" src="https://cdn.test/a.js" onReady={onReady} />)

    expect(onReady).toHaveBeenCalledOnce()
  })
})
