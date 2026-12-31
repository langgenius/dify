import type { consoleClient } from '@/service/console'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { Component as BackstageFormRoute } from '@/app/routes/human-input/backstage-form.route'

type FormInput = { params: { form_token: string } }
type SubmitInput = Parameters<typeof consoleClient.form.humanInput.byFormToken.post>[0]

const { fetchForm, submitForm, fetchV2Form, submitV2Form, publicRequest, logout } = vi.hoisted(
  () => ({
    fetchForm: vi.fn<(input: FormInput) => Promise<Record<string, unknown>>>(),
    submitForm: vi.fn<(input: SubmitInput) => Promise<Record<string, unknown>>>(),
    fetchV2Form: vi.fn(),
    submitV2Form: vi.fn(),
    publicRequest: vi.fn(),
    logout: vi.fn(),
  }),
)

// Load the real code-split renderer before assertions start their interaction deadlines.
beforeAll(async () => {
  await import('@/app/components/base/markdown/streamdown-wrapper')
})

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'account.profile.get': () =>
        Promise.resolve({
          id: 'editor-account',
          name: 'Workspace Editor',
          email: 'editor@example.com',
          avatar: '',
          avatar_url: null,
          is_password_set: true,
        }),
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'logout.post': () => logout(),
      'form.humanInput.byFormToken.get': fetchForm,
      'form.humanInput.byFormToken.post': submitForm,
      'form.humanInput.v2.byFormToken.get': fetchV2Form,
      'form.humanInput.v2.byFormToken.post': submitV2Form,
    }),
  }
})

vi.mock('@/service/share', () => ({
  getHumanInputForm: publicRequest,
  submitHumanInputForm: publicRequest,
}))
vi.mock('@/app/components/base/amplitude/utils', () => ({ resetUser: vi.fn() }))
vi.mock('@/hooks/use-document-title', () => ({ default: vi.fn() }))

const classicDefinition = (overrides: Record<string, unknown> = {}) => ({
  form_content: '# Review {{#start.title#}}\n\n{{#$output.response#}}',
  rendered_content: '# Review the request\n\n{{#$output.response#}}',
  inputs: [
    {
      type: 'paragraph',
      output_variable_name: 'response',
      default: { type: 'variable', selector: ['start', 'count'], value: '' },
    },
  ],
  user_actions: [{ id: 'approve', title: 'Approve', button_style: 'primary' }],
  default_values: { response: 42 },
  expiration_time: Math.floor(Date.now() / 1000) + 3600,
  node_title: 'Approval',
  display_in_ui: false,
  ...overrides,
})

// A fresh router at the URL is what a copied, refreshed or directly opened link gets.
const openLink = (token = 'backstage-token') => {
  const router = createMemoryRouter(
    [{ path: '/human-input/backstage/:formToken', Component: BackstageFormRoute }],
    { initialEntries: [`/human-input/backstage/${encodeURIComponent(token)}`] },
  )
  return render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
}

describe('Backstage form page', () => {
  beforeEach(() => {
    fetchForm.mockReset().mockResolvedValue(classicDefinition())
    submitForm.mockReset().mockResolvedValue({})
    fetchV2Form.mockReset()
    submitV2Form.mockReset()
    publicRequest.mockReset()
    logout.mockReset().mockResolvedValue({ result: 'success' })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('opens a classic form directly and submits it through the Console API', async () => {
    const user = userEvent.setup()
    openLink()

    const response = await screen.findByRole('textbox', { name: 'Review the request' })
    expect(response).toHaveValue('42')
    expect(fetchForm.mock.calls[0]?.[0]).toEqual({ params: { form_token: 'backstage-token' } })
    await user.clear(response)
    await user.type(response, 'Approved by an admin')
    await user.click(screen.getByRole('button', { name: 'Approve' }))

    expect(await screen.findByText('share.humanInput.thanks')).toBeInTheDocument()
    expect(submitForm).toHaveBeenCalledOnce()
    expect(submitForm.mock.calls[0]?.[0]).toEqual({
      params: { form_token: 'backstage-token' },
      body: { inputs: { response: 'Approved by an admin' }, action: 'approve' },
    })
    expect(fetchV2Form).not.toHaveBeenCalled()
    expect(submitV2Form).not.toHaveBeenCalled()
    expect(publicRequest).not.toHaveBeenCalled()
  })

  it('returns to this page after switching from an account without access', async () => {
    const user = userEvent.setup()
    const replace = vi.spyOn(window.location, 'replace').mockImplementation(() => {})
    fetchForm.mockRejectedValue({ status: 404, data: { body: { code: 'not_found' } } })
    openLink('token/1')

    await user.click(await screen.findByRole('button', { name: 'share.humanInput.switchAccount' }))

    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
    await vi.waitFor(() =>
      expect(replace).toHaveBeenCalledExactlyOnceWith(
        `/signin?redirect_url=${encodeURIComponent('/human-input/backstage/token%2F1')}`,
      ),
    )
  })

  it.each([
    ['human_input_form_submitted', 'share.humanInput.completed'],
    ['human_input_form_expired', 'share.humanInput.expired'],
  ])('reports a closed form for %s', async (code, message) => {
    const user = userEvent.setup()
    submitForm.mockRejectedValue({ status: 412, data: { body: { code } } })
    openLink()

    await user.click(await screen.findByRole('button', { name: 'Approve' }))

    expect(await screen.findByText(message)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
  })
})
