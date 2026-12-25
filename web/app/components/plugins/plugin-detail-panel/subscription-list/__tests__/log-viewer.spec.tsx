import type { TriggerLogEntity } from '@/app/components/workflow/block-selector/types'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { assert, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import LogViewer from '../log-viewer'

vi.mock('@/app/notifications', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}))
const createLog = (overrides: Partial<TriggerLogEntity> = {}): TriggerLogEntity => ({
  id: 'log-1',
  endpoint: 'https://example.com',
  created_at: '2024-01-01T12:34:56Z',
  request: {
    method: 'POST',
    url: 'https://example.com',
    headers: {
      Host: 'example.com',
      'User-Agent': 'vitest',
      'Content-Length': '0',
      Accept: '*/*',
      'Content-Type': 'application/json',
      'X-Forwarded-For': '127.0.0.1',
      'X-Forwarded-Host': 'example.com',
      'X-Forwarded-Proto': 'https',
      'X-Github-Delivery': '1',
      'X-Github-Event': 'push',
      'X-Github-Hook-Id': '1',
      'X-Github-Hook-Installation-Target-Id': '1',
      'X-Github-Hook-Installation-Target-Type': 'repo',
      'Accept-Encoding': 'gzip',
    },
    data: 'payload=%7B%22foo%22%3A%22bar%22%7D',
  },
  response: {
    status_code: 200,
    headers: {
      'Content-Type': 'application/json',
      'Content-Length': '2',
    },
    data: '{"ok":true}',
  },
  ...overrides,
})

beforeEach(() => {
  vi.clearAllMocks()
})

async function expandLog(user: ReturnType<typeof userEvent.setup>) {
  await user.click(
    screen.getByRole('button', { name: /pluginTrigger\.modal\.manual\.logs\.request/ }),
  )
  return waitFor(() => {
    const [request, response, ...others] = screen.getAllByRole<HTMLTextAreaElement>('textbox')
    assert(request && response && others.length === 0, 'Expected both request and response editors')
    return [request, response] as const
  })
}

describe('LogViewer', () => {
  it('should render nothing when logs are empty', () => {
    const { container } = render(<LogViewer logs={[]} />)

    expect(container.firstChild).toBeNull()
  })

  it('expands parsed request and response payloads and collapses them again', async () => {
    const user = userEvent.setup()
    render(<LogViewer logs={[createLog()]} />)

    const editors = await expandLog(user)
    expect(JSON.parse(editors[0].value)).toEqual({
      headers: createLog().request.headers,
      data: { foo: 'bar' },
    })
    expect(JSON.parse(editors[1].value)).toEqual(createLog().response)
    for (const editor of editors) expect(editor).toHaveAttribute('readonly')
    await user.click(
      screen.getByRole('button', { name: /pluginTrigger\.modal\.manual\.logs\.request/ }),
    )
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
  })

  it('should parse request data when it is raw JSON', async () => {
    const user = userEvent.setup()
    const log = createLog({ request: { ...createLog().request, data: '{"hello":1}' } })

    render(<LogViewer logs={[log]} />)

    const [requestEditor] = await expandLog(user)

    expect(JSON.parse(requestEditor.value).data).toEqual({ hello: 1 })
  })

  it('should fallback to raw payload when decoding fails', async () => {
    const user = userEvent.setup()
    const log = createLog({ request: { ...createLog().request, data: 'payload=%E0%A4%A' } })

    render(<LogViewer logs={[log]} />)

    const [requestEditor] = await expandLog(user)

    expect(JSON.parse(requestEditor.value).data).toBe('payload=%E0%A4%A')
  })

  it('should keep request data string when JSON parsing fails', async () => {
    const user = userEvent.setup()
    const log = createLog({ request: { ...createLog().request, data: '{invalid}' } })

    render(<LogViewer logs={[log]} />)

    const [requestEditor] = await expandLog(user)

    expect(JSON.parse(requestEditor.value).data).toBe('{invalid}')
  })

  it('should render raw response text and allow copying with button feedback', async () => {
    const user = userEvent.setup()
    const rawLog = {
      ...createLog(),
      response: 'plain response',
    } as unknown as TriggerLogEntity

    render(<LogViewer logs={[rawLog]} />)

    await user.click(
      screen.getByRole('button', { name: /pluginTrigger\.modal\.manual\.logs\.request/ }),
    )
    const rawResponse = screen.getByText('plain response')
    const rawBlock = rawResponse.closest('div.rounded-md')
    assert(rawBlock instanceof HTMLElement, 'Expected the raw response panel')
    await user.click(within(rawBlock).getByRole('button', { name: 'common.operation.copy' }))
    expect(await navigator.clipboard.readText()).toBe('plain response')
    expect(
      await within(rawBlock).findByRole('button', { name: 'common.operation.copied' }),
    ).toBeInTheDocument()
  })

  it('should render multiple log entries with distinct indices', () => {
    const first = createLog({ id: 'log-1' })
    const second = createLog({ id: 'log-2', created_at: '2024-01-01T12:35:00Z' })

    render(<LogViewer logs={[first, second]} />)

    expect(screen.getByText(/#1/)).toBeInTheDocument()
    expect(screen.getByText(/#2/)).toBeInTheDocument()
  })
})
