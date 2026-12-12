import type { VisualCaptureContext, VisualCaseOptions, VisualTheme } from '../visual-test'
import * as React from 'react'
import { describeVisual, expectVisualThemes } from '../visual-test'

function ThemeProbe({ label }: { label: string }) {
  const renderTheme = document.documentElement.getAttribute('data-theme') ?? ''
  const spanRef = React.useRef<HTMLSpanElement>(null)

  React.useLayoutEffect(() => {
    if (spanRef.current) {
      spanRef.current.dataset.layoutTheme =
        document.documentElement.getAttribute('data-theme') ?? ''
    }
  }, [])

  return (
    <span ref={spanRef} data-testid="theme-probe" data-render-theme={renderTheme}>
      {label}
    </span>
  )
}

function readCanvasMetrics(context: VisualCaptureContext) {
  const canvasElement = context.canvas.element()
  const styles = getComputedStyle(canvasElement)
  return {
    theme: context.theme,
    screenshotName: context.screenshotName,
    target: context.target,
    backgroundColor: styles.backgroundColor,
    color: styles.color,
    width: styles.width,
    padding: styles.padding,
    hasPanelClass: canvasElement.classList.contains('bg-components-panel-bg'),
    hasTextClass: canvasElement.classList.contains('text-text-primary'),
    mountedCanvasCount: document.querySelectorAll('.bg-components-panel-bg').length,
  }
}

describe('visual-test helper', () => {
  const defaultThemeRuns: Array<{ theme: VisualTheme; backgroundColor: string; color: string }> = []

  describeVisual(
    'matrix',
    {
      defaultCanvas: (theme) => <ThemeProbe label={`default-${theme}`} />,
      customCanvas: {
        width: 360,
        height: 120,
        padding: 16,
        target: 'page',
        render: (theme) => <ThemeProbe label={`custom-${theme}`} />,
      } satisfies VisualCaseOptions,
    },
    {
      capture: (context) => {
        const metrics = readCanvasMetrics(context)
        const probe = context.screen.getByTestId('theme-probe').element() as HTMLElement

        expect(probe.dataset.renderTheme).toBe(context.theme)
        expect(probe.dataset.layoutTheme).toBe(context.theme)
        expect(metrics.hasPanelClass).toBe(true)
        expect(metrics.hasTextClass).toBe(true)
        expect(metrics.mountedCanvasCount).toBe(1)
        expect(metrics.screenshotName).toMatch(
          new RegExp(`^visual-test helper > matrix > \\w+-[0-9a-f]{8}-${context.theme}$`),
        )

        if (context.screenshotName.startsWith('visual-test helper > matrix > defaultCanvas-')) {
          expect(metrics.width).toBe('640px')
          expect(metrics.padding).toBe('24px')
          expect(metrics.target).toBe('canvas')
          defaultThemeRuns.push({
            theme: context.theme,
            backgroundColor: metrics.backgroundColor,
            color: metrics.color,
          })

          if (context.theme === 'light') {
            expect(metrics.backgroundColor).toBe('rgb(255, 255, 255)')
          } else {
            expect(metrics.backgroundColor).not.toBe('rgb(255, 255, 255)')
            const lightRun = defaultThemeRuns.find((run) => run.theme === 'light')
            if (lightRun) {
              expect(metrics.backgroundColor).not.toBe(lightRun.backgroundColor)
              expect(metrics.color).not.toBe(lightRun.color)
            }
          }
        }

        if (context.screenshotName.startsWith('visual-test helper > matrix > customCanvas-')) {
          expect(metrics.width).toBe('360px')
          expect(metrics.padding).toBe('16px')
          expect(metrics.target).toBe('page')
        }
      },
    },
  )

  describe('nested suite baseline naming', () => {
    describe('suite alpha', () => {
      describeVisual(
        'shared matrix',
        {
          sharedScenario: () => <span>Alpha</span>,
          explicitScenario: {
            name: 'explicit-override',
            render: () => <span>Explicit</span>,
            capture: ({ screenshotName }) => {
              expect(screenshotName).toMatch(/^explicit-override-[0-9a-f]{8}-light$/)
            },
          },
        },
        {
          themes: ['light'],
          capture: ({ screenshotName }) => {
            expect(screenshotName).toMatch(
              /^visual-test helper > nested suite baseline naming > suite alpha > shared matrix > sharedScenario-[0-9a-f]{8}-light$/,
            )
          },
        },
      )
    })

    describe('suite beta', () => {
      describeVisual(
        'shared matrix',
        {
          sharedScenario: () => <span>Beta</span>,
        },
        {
          themes: ['light'],
          capture: ({ screenshotName }) => {
            expect(screenshotName).toMatch(
              /^visual-test helper > nested suite baseline naming > suite beta > shared matrix > sharedScenario-[0-9a-f]{8}-light$/,
            )
          },
        },
      )
    })
  })

  it('waits for document.fonts.ready and two animation frames before capturing', async () => {
    const events: string[] = []
    let resolveFonts!: () => void
    const fontsReadyPromise = new Promise<void>((resolve) => {
      resolveFonts = resolve
    })

    const originalFonts = Object.getOwnPropertyDescriptor(document, 'fonts')
    Object.defineProperty(document, 'fonts', {
      configurable: true,
      value: {
        get ready() {
          return fontsReadyPromise.then(() => {
            events.push('fonts-ready')
          })
        },
      },
    })

    const rafSpy = vi
      .spyOn(window, 'requestAnimationFrame')
      .mockImplementation((callback: FrameRequestCallback) => {
        events.push('raf')
        callback(0)
        return 1
      })

    try {
      let capturedScreenshotName: string | undefined
      const pending = expectVisualThemes(() => <span>Font wait</span>, {
        name: 'font-wait',
        themes: ['light'],
        play: () => {
          events.push('play')
        },
        capture: ({ screenshotName }) => {
          capturedScreenshotName = screenshotName
          events.push(`capture:${screenshotName}`)
        },
      })

      await Promise.resolve()
      expect(events.some((event) => event.startsWith('capture:'))).toBe(false)
      resolveFonts()
      await pending

      expect(capturedScreenshotName).toMatch(/^font-wait-[0-9a-f]{8}-light$/)
      expect(events).toEqual([
        'fonts-ready',
        'raf',
        'raf',
        'play',
        'fonts-ready',
        'raf',
        'raf',
        `capture:${capturedScreenshotName}`,
      ])
    } finally {
      rafSpy.mockRestore()
      if (originalFonts) {
        Object.defineProperty(document, 'fonts', originalFonts)
      }
    }
  })

  it('restores the previous data-theme attribute and cleans up DOM even when a step throws', async () => {
    document.documentElement.removeAttribute('data-theme')

    await expect(
      expectVisualThemes(() => <span>Broken</span>, {
        play: () => {
          expect(document.documentElement.getAttribute('data-theme')).toBe('light')
          throw new Error('boom')
        },
      }),
    ).rejects.toThrow('boom')

    expect(document.documentElement.getAttribute('data-theme')).toBeNull()
    expect(document.body.querySelectorAll('.bg-components-panel-bg')).toHaveLength(0)

    document.documentElement.dataset.theme = 'light'
  })

  it('preserves distinct deterministic screenshot names for open menu and open-menu after sanitization', async () => {
    const sanitizeVitestScreenshotName = (input: string) =>
      input
        .split('/')
        .map((segment) =>
          segment
            .replace(/\s+/g, '-')
            .replace(/[^\w-]+/g, '')
            .replace(/-{2,}/g, '-'),
        )
        .join('/')

    const capturedNames: string[] = []

    await expectVisualThemes(() => <span>Open menu</span>, {
      name: 'open menu',
      themes: ['light'],
      capture: ({ screenshotName }) => {
        capturedNames.push(screenshotName)
      },
    })
    await expectVisualThemes(() => <span>Open-menu</span>, {
      name: 'open-menu',
      themes: ['light'],
      capture: ({ screenshotName }) => {
        capturedNames.push(screenshotName)
      },
    })
    await expectVisualThemes(() => <span>Open menu repeat</span>, {
      name: 'open menu',
      themes: ['light'],
      capture: ({ screenshotName }) => {
        capturedNames.push(screenshotName)
      },
    })

    const [openMenu, openHyphenMenu, repeatedOpenMenu] = capturedNames
    expect(openMenu).toMatch(/^open menu-[0-9a-f]{8}-light$/)
    expect(openHyphenMenu).toMatch(/^open-menu-[0-9a-f]{8}-light$/)
    expect(openMenu).not.toBe(openHyphenMenu)
    expect(sanitizeVitestScreenshotName(openMenu!)).not.toBe(
      sanitizeVitestScreenshotName(openHyphenMenu!),
    )
    expect(repeatedOpenMenu).toBe(openMenu!.replace(/-light$/, '-2-light'))
  })

  it('assigns distinct screenshot names to multiple unnamed captures in the same test', async () => {
    const capturedNames: string[] = []

    await expectVisualThemes((theme) => <span>First {theme}</span>, {
      capture: ({ screenshotName }) => {
        capturedNames.push(screenshotName)
      },
    })
    await expectVisualThemes((theme) => <span>Second {theme}</span>, {
      capture: ({ screenshotName }) => {
        capturedNames.push(screenshotName)
      },
    })

    expect(capturedNames).toHaveLength(4)
    const [firstLight, firstDark, secondLight, secondDark] = capturedNames
    expect(firstLight).toMatch(
      /^visual-test helper > assigns distinct screenshot names to multiple unnamed captures in the same test-[0-9a-f]{8}-light$/,
    )
    expect(firstDark).toBe(firstLight!.replace(/-light$/, '-dark'))
    expect(secondLight).toBe(firstLight!.replace(/-light$/, '-2-light'))
    expect(secondDark).toBe(firstLight!.replace(/-light$/, '-2-dark'))
    expect(new Set(capturedNames).size).toBe(4)
  })

  describe('per-test capture isolation', () => {
    it('does not leak capture counts when an earlier capture throws', async () => {
      await expect(
        expectVisualThemes(() => <span>Throws</span>, {
          name: 'isolated-capture',
          themes: ['light'],
          play: () => {
            throw new Error('boom')
          },
        }),
      ).rejects.toThrow('boom')
    })

    it('starts capture indexing fresh in a subsequent test', async () => {
      let capturedName: string | undefined

      await expectVisualThemes(() => <span>Fresh</span>, {
        name: 'isolated-capture',
        themes: ['light'],
        capture: ({ screenshotName }) => {
          capturedName = screenshotName
        },
      })

      expect(capturedName).toMatch(/^isolated-capture-[0-9a-f]{8}-light$/)
    })
  })

  it('merges default and scenario comparatorOptions and screenshotOptions and forwards them to toMatchScreenshot', async () => {
    const capturedContexts: Array<
      Pick<VisualCaptureContext, 'comparatorOptions' | 'screenshotOptions'>
    > = []

    await expectVisualThemes(
      {
        comparatorOptions: {
          allowedMismatchedPixels: 4,
        },
        screenshotOptions: {
          caret: 'initial',
        },
        render: () => <span>Strict budget</span>,
      },
      {
        name: 'merged-options',
        themes: ['light'],
        comparatorOptions: {
          threshold: 0.05,
          allowedMismatchedPixels: 20,
          allowedMismatchedPixelRatio: 0.0005,
        },
        screenshotOptions: {
          animations: 'disabled',
        },
        capture: ({ comparatorOptions, screenshotOptions }) => {
          capturedContexts.push({ comparatorOptions, screenshotOptions })
        },
      },
    )

    expect(capturedContexts).toEqual([
      {
        comparatorOptions: {
          threshold: 0.05,
          allowedMismatchedPixels: 4,
          allowedMismatchedPixelRatio: 0.0005,
        },
        screenshotOptions: {
          animations: 'disabled',
          caret: 'initial',
        },
      },
    ])

    const toMatchScreenshot = vi.fn().mockResolvedValue(undefined)
    const elementSpy = vi.spyOn(expect, 'element').mockReturnValue({
      toMatchScreenshot,
    } as unknown as ReturnType<typeof expect.element>)

    try {
      await expectVisualThemes(
        {
          comparatorOptions: {
            allowedMismatchedPixels: 4,
            allowedMismatchedPixelRatio: 0.0005,
          },
          render: () => <span>Default matcher</span>,
        },
        {
          name: 'default-matcher',
          themes: ['light'],
        },
      )

      expect(elementSpy).toHaveBeenCalledTimes(1)
      expect(toMatchScreenshot).toHaveBeenCalledWith(
        expect.stringMatching(/^default-matcher-[0-9a-f]{8}-light$/),
        {
          comparatorOptions: {
            allowedMismatchedPixels: 4,
            allowedMismatchedPixelRatio: 0.0005,
          },
        },
      )
    } finally {
      elementSpy.mockRestore()
    }
  })
})
