import type { DeploymentEdition } from '@dify/contracts/api/console/system-features/types.gen'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { Zendesk } from '../index'

let mockZendeskWidgetKey: string | undefined = 'test-key'
let mockIsProd = false
const mocks = vi.hoisted(() => ({
  scriptProps: vi.fn(),
}))

vi.mock('../../config', () => ({
  get ZENDESK_WIDGET_KEY() {
    return mockZendeskWidgetKey
  },
}))

vi.mock('@/config', () => ({
  get IS_PROD() {
    return mockIsProd
  },
}))

type ZendeskScriptProps = {
  nonce?: string
  widgetKey: string
}
vi.mock('../script', () => ({
  ZendeskScript: (props: ZendeskScriptProps) => {
    mocks.scriptProps(props)
    return null
  },
}))

function renderZendesk(edition?: DeploymentEdition) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  })
  if (edition) {
    queryClient.setQueryData(systemFeaturesQueryOptions().queryKey, {
      deployment_edition: edition,
    } as never)
  } else {
    queryClient.setQueryData(systemFeaturesQueryOptions().queryKey, undefined)
  }
  return render(
    <QueryClientProvider client={queryClient}>
      <Zendesk />
    </QueryClientProvider>,
  )
}

describe('Zendesk', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockZendeskWidgetKey = 'test-key'
    mockIsProd = false
    delete document.documentElement.dataset.cspNonce
  })

  it.each(['COMMUNITY', 'ENTERPRISE'] as const)(
    'should render nothing when deployment edition is %s',
    (deploymentEdition) => {
      const { container } = renderZendesk(deploymentEdition)
      expect(container).toBeEmptyDOMElement()
      expect(mocks.scriptProps).not.toHaveBeenCalled()
    },
  )

  it('should render nothing when ZENDESK_WIDGET_KEY is missing', () => {
    mockZendeskWidgetKey = undefined
    const { container } = renderZendesk('CLOUD')
    expect(container).toBeEmptyDOMElement()
    expect(mocks.scriptProps).not.toHaveBeenCalled()
  })

  it('should render nothing when System Features is unavailable', () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { enabled: false, retry: false } },
    })
    const { container } = render(
      <QueryClientProvider client={queryClient}>
        <Zendesk />
      </QueryClientProvider>,
    )
    expect(container).toBeEmptyDOMElement()
    expect(mocks.scriptProps).not.toHaveBeenCalled()
  })

  it.each([
    { production: false, nonce: 'test-nonce', expectedNonce: '' },
    { production: true, nonce: 'prod-nonce', expectedNonce: 'prod-nonce' },
    { production: true, nonce: null, expectedNonce: '' },
  ])('passes the CSP nonce to the widget runtime: %j', ({ production, nonce, expectedNonce }) => {
    mockIsProd = production
    if (nonce) document.documentElement.dataset.cspNonce = nonce
    renderZendesk('CLOUD')
    expect(mocks.scriptProps).toHaveBeenCalledWith({
      nonce: expectedNonce,
      widgetKey: 'test-key',
    })
  })
})
