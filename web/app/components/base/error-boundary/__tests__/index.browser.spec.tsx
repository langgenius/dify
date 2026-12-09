import type { ReactNode } from 'react'
import {
  QueryClientProvider,
  QueryErrorResetBoundary,
  queryOptions,
  useQuery,
  useSuspenseQuery,
} from '@tanstack/react-query'
import axe from 'axe-core'
import { createInstance } from 'i18next'
import { Suspense, useState } from 'react'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import common from '@/i18n/locales/en-US/common.json'
import { createTestQueryClient } from '@/test/query-client'
import ErrorBoundary from '../index'

vi.unmock('react-i18next')

function Content({ failed = true }: { failed?: boolean }) {
  if (failed) throw new Error('Render unavailable')
  return <div>Recovered content</div>
}

async function renderBoundary(ui: ReactNode) {
  const i18n = createInstance()
  await i18n.init({ lng: 'en-US', resources: { 'en-US': { common } }, keySeparator: false })
  return render(<I18nextProvider i18n={i18n}>{ui}</I18nextProvider>)
}

beforeEach(() => {
  // boundary: React reports caught render errors to the console; keep expected failures quiet.
  vi.spyOn(console, 'error').mockImplementation(() => {})
})
afterEach(() => vi.restoreAllMocks())

it('recovers the failed content when the user retries', async () => {
  function Recovery() {
    const [failed, setFailed] = useState(true)
    return (
      <ErrorBoundary showDetails={false} onReset={() => setFailed(false)}>
        <Content failed={failed} />
      </ErrorBoundary>
    )
  }
  await renderBoundary(<Recovery />)
  await expect.element(page.getByText('Something went wrong')).toBeVisible()
  await page.getByRole('button', { name: 'Try Again', exact: true }).click()
  await expect.element(page.getByText('Recovered content')).toBeVisible()
  await expect
    .element(page.getByRole('button', { name: 'Try Again', exact: true }))
    .not.toBeInTheDocument()
})

it('renders custom recovery guidance and omits disabled recovery actions', async () => {
  await renderBoundary(
    <ErrorBoundary
      showDetails={false}
      enableRecovery={false}
      isolate={false}
      customTitle="Service unavailable"
      customMessage="Contact the workspace owner"
    >
      <Content />
    </ErrorBoundary>,
  )
  await expect.element(page.getByText('Service unavailable')).toBeVisible()
  await expect.element(page.getByText('Contact the workspace owner')).toBeVisible()
  await expect
    .element(page.getByRole('button', { name: /Try Again|Reload Page/ }))
    .not.toBeInTheDocument()
})

it('reports a caught render failure to the embedding owner', async () => {
  const onError = vi.fn()
  await renderBoundary(
    <ErrorBoundary showDetails={false} onError={onError}>
      <Content />
    </ErrorBoundary>,
  )
  await expect.element(page.getByText('Something went wrong')).toBeVisible()
  expect(onError).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({ message: 'Render unavailable' }),
    expect.objectContaining({ componentStack: expect.any(String) }),
  )
})

it('makes diagnostic details available when requested', async () => {
  await renderBoundary(
    <ErrorBoundary showDetails>
      <Content />
    </ErrorBoundary>,
  )
  const details = page.getByText('Error Details (Development Only)')
  await expect.element(details).toBeVisible()
  await details.click()
  await expect.element(page.getByText('Error: Render unavailable', { exact: true })).toBeVisible()
})

it('can recover through a custom fallback action', async () => {
  function CustomRecovery() {
    const [failed, setFailed] = useState(true)
    return (
      <ErrorBoundary
        onReset={() => setFailed(false)}
        fallback={(error, reset) => (
          <section aria-label="Recovery">
            <p>{error.message}</p>
            <button type="button" onClick={reset}>
              Reconnect
            </button>
          </section>
        )}
      >
        <Content failed={failed} />
      </ErrorBoundary>
    )
  }
  await renderBoundary(<CustomRecovery />)
  await expect
    .element(page.getByRole('region', { name: 'Recovery' }))
    .toHaveTextContent('Render unavailableReconnect')
  await page.getByRole('button', { name: 'Reconnect' }).click()
  await expect.element(page.getByText('Recovered content')).toBeVisible()
})

it('keeps caller-provided static fallback content available', async () => {
  await renderBoundary(
    <ErrorBoundary fallback={<a href="/support">Get support</a>}>
      <Content />
    </ErrorBoundary>,
  )
  await expect
    .element(page.getByRole('link', { name: 'Get support' }))
    .toHaveAttribute('href', '/support')
})

it('recovers when the caller changes the reset key, while equal key values preserve the failure', async () => {
  function KeyedRecovery() {
    const [key, setKey] = useState(0)
    const [failed, setFailed] = useState(true)
    return (
      <>
        <button type="button" onClick={() => setFailed(false)}>
          Retry data with same key
        </button>
        <button type="button" onClick={() => setKey(1)}>
          Switch resource
        </button>
        <ErrorBoundary showDetails={false} resetKeys={[key]}>
          <Content failed={failed} />
        </ErrorBoundary>
      </>
    )
  }
  await renderBoundary(<KeyedRecovery />)
  await expect.element(page.getByText('Something went wrong')).toBeVisible()
  await page.getByRole('button', { name: 'Retry data with same key' }).click()
  await expect.element(page.getByText('Something went wrong')).toBeVisible()
  await expect.element(page.getByText('Recovered content')).not.toBeInTheDocument()
  await page.getByRole('button', { name: 'Switch resource' }).click()
  await expect.element(page.getByText('Recovered content')).toBeVisible()
})

it.each([[], undefined, ['first']])(
  'recovers when the embedding owner removes reset keys (%s)',
  async (resetKeys) => {
    function ResetKeys() {
      const [removed, setRemoved] = useState(false)
      return (
        <>
          <button type="button" onClick={() => setRemoved(true)}>
            Remove resource
          </button>
          <ErrorBoundary showDetails={false} resetKeys={removed ? resetKeys : ['first', 'second']}>
            <Content failed={!removed} />
          </ErrorBoundary>
        </>
      )
    }
    await renderBoundary(<ResetKeys />)
    await expect.element(page.getByText('Something went wrong')).toBeVisible()
    await page.getByRole('button', { name: 'Remove resource' }).click()
    await expect.element(page.getByText('Recovered content')).toBeVisible()
  },
)

it('recovers when the caller replaces failed children and enables prop-based reset', async () => {
  function ReplaceChildren() {
    const [replaced, setReplaced] = useState(false)
    return (
      <>
        <button type="button" onClick={() => setReplaced(true)}>
          Replace content
        </button>
        <ErrorBoundary showDetails={false} resetOnPropsChange>
          {replaced ? <div>Replacement content</div> : <Content />}
        </ErrorBoundary>
      </>
    )
  }
  await renderBoundary(<ReplaceChildren />)
  await expect.element(page.getByText('Something went wrong')).toBeVisible()
  await page.getByRole('button', { name: 'Replace content' }).click()
  await expect.element(page.getByText('Replacement content')).toBeVisible()
})

function parseRgbaChannels(cssColor: string) {
  const match = cssColor.match(/rgba?\(([^)]+)\)/)
  if (!match) throw new Error(`Unexpected CSS color format: ${cssColor}`)
  const [r = 0, g = 0, b = 0, a = 1] = match[1]!
    .split(/[\s,/]+/)
    .filter(Boolean)
    .map(Number)
  return { r, g, b, a }
}

function relativeLuminance(rgb: { r: number; g: number; b: number }) {
  const linearize = (channel: number) => {
    const srgb = channel / 255
    return srgb <= 0.03928 ? srgb / 12.92 : ((srgb + 0.055) / 1.055) ** 2.4
  }
  return 0.2126 * linearize(rgb.r) + 0.7152 * linearize(rgb.g) + 0.0722 * linearize(rgb.b)
}

function compositeOver(
  fg: { r: number; g: number; b: number; a: number },
  bg: { r: number; g: number; b: number },
) {
  return {
    r: fg.r * fg.a + bg.r * (1 - fg.a),
    g: fg.g * fg.a + bg.g * (1 - fg.a),
    b: fg.b * fg.a + bg.b * (1 - fg.a),
  }
}

function SuspenseQueryPanel({
  queryKey,
  queryFn,
}: {
  queryKey: readonly string[]
  queryFn: () => Promise<string>
}) {
  const { data } = useSuspenseQuery(queryOptions({ queryKey, queryFn }))
  return <div>{data}</div>
}

it('resets and retries a failed useSuspenseQuery when the user clicks Try Again without an outer QueryErrorResetBoundary', async () => {
  const queryClient = createTestQueryClient()
  onTestFinished(() => queryClient.clear())
  const queryFn = vi
    .fn<() => Promise<string>>()
    .mockRejectedValueOnce(new Error('Initial query failure'))
    .mockResolvedValueOnce('Loaded suspense query content')

  await renderBoundary(
    <QueryClientProvider client={queryClient}>
      <ErrorBoundary showDetails={false}>
        <Suspense fallback={<div>Loading query</div>}>
          <SuspenseQueryPanel queryKey={['error-boundary-suspense-retry']} queryFn={queryFn} />
        </Suspense>
      </ErrorBoundary>
    </QueryClientProvider>,
  )

  await expect.element(page.getByText('Something went wrong')).toBeVisible()
  expect(queryFn).toHaveBeenCalledTimes(1)

  await page.getByRole('button', { name: 'Try Again', exact: true }).click()

  await expect.element(page.getByText('Loaded suspense query content')).toBeVisible()
  expect(queryFn).toHaveBeenCalledTimes(2)
  await expect
    .element(page.getByRole('button', { name: 'Try Again', exact: true }))
    .not.toBeInTheDocument()
})

it('resets and recovers a throwOnError useQuery across multiple failed attempts', async () => {
  const queryClient = createTestQueryClient()
  onTestFinished(() => queryClient.clear())
  const queryFn = vi
    .fn<() => Promise<string>>()
    .mockRejectedValueOnce(new Error('First failure'))
    .mockRejectedValueOnce(new Error('Second failure'))
    .mockResolvedValueOnce('Recovered throwOnError content')

  function ThrowOnErrorPanel() {
    const { data, isPending } = useQuery(
      queryOptions({
        queryKey: ['error-boundary-throw-on-error-retry'],
        queryFn,
        throwOnError: true,
      }),
    )
    if (isPending) return <div>Loading query</div>
    return <div>{data}</div>
  }

  await renderBoundary(
    <QueryClientProvider client={queryClient}>
      <ErrorBoundary showDetails={false}>
        <ThrowOnErrorPanel />
      </ErrorBoundary>
    </QueryClientProvider>,
  )

  await expect.element(page.getByText('Something went wrong')).toBeVisible()
  expect(queryFn).toHaveBeenCalledTimes(1)

  await page.getByRole('button', { name: 'Try Again', exact: true }).click()
  await expect.element(page.getByText('Something went wrong')).toBeVisible()
  expect(queryFn).toHaveBeenCalledTimes(2)

  await page.getByRole('button', { name: 'Try Again', exact: true }).click()
  await expect.element(page.getByText('Recovered throwOnError content')).toBeVisible()
  expect(queryFn).toHaveBeenCalledTimes(3)
})

it('resets query errors when resetKeys change', async () => {
  const queryClient = createTestQueryClient()
  onTestFinished(() => queryClient.clear())
  const queryFn = vi
    .fn<() => Promise<string>>()
    .mockRejectedValueOnce(new Error('Keyed query failed'))
    .mockResolvedValueOnce('Recovered via resetKeys')

  function KeyedOwner() {
    const [attempt, setAttempt] = useState(0)
    return (
      <>
        <button type="button" onClick={() => setAttempt((prev) => prev + 1)}>
          Advance reset key
        </button>
        <ErrorBoundary showDetails={false} resetKeys={[attempt]}>
          <Suspense fallback={<div>Loading keyed query</div>}>
            <SuspenseQueryPanel queryKey={['error-boundary-reset-keys-query']} queryFn={queryFn} />
          </Suspense>
        </ErrorBoundary>
      </>
    )
  }

  await renderBoundary(
    <QueryClientProvider client={queryClient}>
      <KeyedOwner />
    </QueryClientProvider>,
  )

  await expect.element(page.getByText('Something went wrong')).toBeVisible()
  expect(queryFn).toHaveBeenCalledTimes(1)

  await page.getByRole('button', { name: 'Advance reset key' }).click()
  await expect.element(page.getByText('Recovered via resetKeys')).toBeVisible()
  expect(queryFn).toHaveBeenCalledTimes(2)
})

it('isolates query error resets to the retried ErrorBoundary without leaking to siblings', async () => {
  const queryClient = createTestQueryClient()
  onTestFinished(() => queryClient.clear())
  const queryFnA = vi
    .fn<() => Promise<string>>()
    .mockRejectedValueOnce(new Error('A failed'))
    .mockResolvedValueOnce('Boundary A recovered')
  const queryFnB = vi
    .fn<() => Promise<string>>()
    .mockRejectedValueOnce(new Error('B failed'))
    .mockResolvedValueOnce('Boundary B recovered')

  await renderBoundary(
    <QueryClientProvider client={queryClient}>
      <QueryErrorResetBoundary>
        <section aria-label="Section A">
          <ErrorBoundary showDetails={false} customTitle="Boundary A failed">
            <Suspense fallback={<div>Loading A</div>}>
              <SuspenseQueryPanel queryKey={['sibling-a']} queryFn={queryFnA} />
            </Suspense>
          </ErrorBoundary>
        </section>
        <section aria-label="Section B">
          <ErrorBoundary showDetails={false} customTitle="Boundary B failed">
            <Suspense fallback={<div>Loading B</div>}>
              <SuspenseQueryPanel queryKey={['sibling-b']} queryFn={queryFnB} />
            </Suspense>
          </ErrorBoundary>
        </section>
      </QueryErrorResetBoundary>
    </QueryClientProvider>,
  )

  const sectionA = page.getByRole('region', { name: 'Section A' })
  const sectionB = page.getByRole('region', { name: 'Section B' })
  await expect.element(sectionA.getByText('Boundary A failed')).toBeVisible()
  await expect.element(sectionB.getByText('Boundary B failed')).toBeVisible()

  await sectionA.getByRole('button', { name: 'Try Again', exact: true }).click()

  await expect.element(sectionA.getByText('Boundary A recovered')).toBeVisible()
  await expect.element(sectionB.getByText('Boundary B failed')).toBeVisible()
  expect(queryFnA).toHaveBeenCalledTimes(2)
  expect(queryFnB).toHaveBeenCalledTimes(1)
})

it('keeps diagnostic details readable and dark-surface styled in dark mode', async () => {
  onTestFinished(() => {
    document.documentElement.dataset.theme = 'light'
  })
  document.documentElement.dataset.theme = 'dark'

  const screen = await renderBoundary(
    <div className="bg-background-body p-4">
      <ErrorBoundary showDetails>
        <Content />
      </ErrorBoundary>
    </div>,
  )

  await page.getByText('Error Details (Development Only)').click()
  const errorPre = page.getByText('Error: Render unavailable', { exact: true })
  const stackLabel = page.getByText('Component Stack:', { exact: true })
  await expect.element(errorPre).toBeVisible()
  await expect.element(stackLabel).toBeVisible()

  const detailsCard = errorPre.element().closest('div')?.parentElement
  const stackPre = stackLabel.element().nextElementSibling
  const surface = screen.container.firstElementChild as HTMLElement
  expect(detailsCard).not.toBeNull()
  expect(stackPre).not.toBeNull()

  const surfaceBg = parseRgbaChannels(getComputedStyle(surface).backgroundColor)
  const cardBg = compositeOver(
    parseRgbaChannels(getComputedStyle(detailsCard!).backgroundColor),
    surfaceBg,
  )
  const errorFg = compositeOver(
    parseRgbaChannels(getComputedStyle(errorPre.element()).color),
    cardBg,
  )
  const stackFg = compositeOver(parseRgbaChannels(getComputedStyle(stackPre!).color), cardBg)

  expect(relativeLuminance(cardBg)).toBeLessThan(0.1)
  expect(relativeLuminance(errorFg)).toBeGreaterThan(0.7)
  expect(relativeLuminance(stackFg)).toBeGreaterThan(0.5)

  const contrastResults = await axe.run(screen.container, {
    runOnly: { type: 'rule', values: ['color-contrast'] },
  })
  expect(contrastResults.violations).toEqual([])
})
