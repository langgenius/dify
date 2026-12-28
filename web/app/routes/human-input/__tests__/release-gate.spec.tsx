import { render as renderWithoutRouter, screen } from '@testing-library/react'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { Component as ConsolePage } from '../console-form.route'
import { Component as PublicV2Page } from '../form-v2/form-v2.route'

const navigation = createTestNavigation({ url: '/form/token', params: { formToken: 'token' } })
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

const config = vi.hoisted(() => ({ enabled: false, publicForm: vi.fn(), consoleForm: vi.fn() }))
vi.mock('@/config', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/config')>()),
  get ENABLE_HITL_IM() {
    return config.enabled
  },
}))
vi.mock('../form-v2/form', () => ({
  default: () => {
    config.publicForm()
    return <div>Public V2 form</div>
  },
}))
vi.mock('@/features/human-input/console/form', () => ({
  default: () => {
    config.consoleForm()
    return <div>Console V2 form</div>
  },
}))

beforeEach(() => {
  config.enabled = false
})

it('blocks the public V2 route before mounting its form when disabled', () => {
  render(<PublicV2Page />)
  expect(screen.getByRole('heading', { name: '404' })).toBeInTheDocument()
  expect(config.publicForm).not.toHaveBeenCalled()
})
it('blocks the Console V2 route before mounting its form when disabled', () => {
  render(<ConsolePage />)
  expect(screen.getByRole('heading', { name: '404' })).toBeInTheDocument()
  expect(config.consoleForm).not.toHaveBeenCalled()
})
it('allows both V2 route owners when enabled', () => {
  config.enabled = true
  render(<PublicV2Page />)
  render(<ConsolePage />)
  expect(screen.getByText('Public V2 form')).toBeInTheDocument()
  expect(screen.getByText('Console V2 form')).toBeInTheDocument()
})
