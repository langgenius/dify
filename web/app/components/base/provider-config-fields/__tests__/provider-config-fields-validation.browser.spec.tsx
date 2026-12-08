import type { RenderableProviderConfig } from '../types'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { fullConfigs } from './fixtures'
import { ProviderConfigFormHarness } from './test-harness'

describe('ProviderConfigFields validation', () => {
  beforeEach(async () => {
    await page.viewport(900, 900)
  })

  it('validates all four control kinds, marks them invalid with descriptions, focuses the first invalid control, and submits typed values via Form onFormSubmit', async () => {
    const onSubmit = vi.fn()
    await render(<ProviderConfigFormHarness configs={fullConfigs} onSubmit={onSubmit} />)

    await userEvent.click(page.getByRole('button', { name: 'Save' }))
    expect(onSubmit).not.toHaveBeenCalled()

    const endpointInput = page.getByRole('textbox', { name: 'Endpoint URL', exact: true })
    const apiKeyInput = page.getByLabelText('API Key', { exact: true })
    const verifySslGroup = page.getByRole('radiogroup', { name: 'Verify SSL', exact: true })
    const regionTrigger = page.getByRole('combobox', { name: 'Region', exact: true })
    const scopesTrigger = page.getByRole('combobox', { name: 'Scopes', exact: true })

    await expect.element(endpointInput).toHaveFocus()
    await expect.element(endpointInput).toHaveAttribute('aria-invalid', 'true')
    await expect
      .element(endpointInput)
      .toHaveAccessibleDescription(/Base URL for API requests.*fieldRequired/)
    await expect.element(apiKeyInput).toHaveAttribute('aria-invalid', 'true')
    await expect.element(apiKeyInput).toHaveAccessibleDescription(/fieldRequired/)
    await expect.element(verifySslGroup).toHaveAttribute('aria-invalid', 'true')
    await expect
      .element(verifySslGroup)
      .toHaveAccessibleDescription(/Validate TLS certificates.*fieldRequired/)
    await expect.element(regionTrigger).toHaveAttribute('aria-invalid', 'true')
    await expect
      .element(regionTrigger)
      .toHaveAccessibleDescription(/API deployment region.*fieldRequired/)
    await expect.element(scopesTrigger).toHaveAttribute('aria-invalid', 'true')
    await expect.element(scopesTrigger).toHaveAccessibleDescription(/fieldRequired/)

    await userEvent.fill(endpointInput, 'https://api.dify.ai')
    await userEvent.fill(apiKeyInput, 'sk-live-secret')
    await expect.element(endpointInput).not.toHaveAttribute('aria-invalid', 'true')
    await expect.element(apiKeyInput).not.toHaveAttribute('aria-invalid', 'true')

    await userEvent.click(page.getByRole('button', { name: 'Save' }))
    expect(onSubmit).not.toHaveBeenCalled()
    await expect.element(page.getByRole('radio', { name: 'common.boolean.true' })).toHaveFocus()

    await userEvent.click(page.getByRole('radio', { name: 'common.boolean.false' }))
    await expect.element(verifySslGroup).not.toHaveAttribute('aria-invalid', 'true')

    await userEvent.click(page.getByRole('button', { name: 'Save' }))
    expect(onSubmit).not.toHaveBeenCalled()
    await expect.element(regionTrigger).toHaveFocus()

    await userEvent.click(regionTrigger)
    await userEvent.click(page.getByRole('option', { name: 'Europe' }))
    await expect.element(regionTrigger).not.toHaveAttribute('aria-invalid', 'true')

    await userEvent.click(page.getByRole('button', { name: 'Save' }))
    expect(onSubmit).not.toHaveBeenCalled()
    await expect.element(scopesTrigger).toHaveFocus()

    await userEvent.click(scopesTrigger)
    await userEvent.click(page.getByRole('option', { name: 'Read' }))
    await userEvent.click(page.getByRole('option', { name: 'Write' }))
    await userEvent.keyboard('{Escape}')
    await expect
      .element(scopesTrigger)
      .toHaveTextContent('common.dynamicSelect.selected:{"count":2}')
    await expect.element(scopesTrigger).not.toHaveAttribute('aria-invalid', 'true')

    await userEvent.click(page.getByRole('button', { name: 'Save' }))
    expect(onSubmit).toHaveBeenCalledTimes(1)
    expect(onSubmit).toHaveBeenCalledWith({
      endpoint: 'https://api.dify.ai',
      api_key: 'sk-live-secret',
      verify_ssl: false,
      region: 'eu',
      scopes: ['read', 'write'],
    })
  })

  it('rejects whitespace-only required strings', async () => {
    const onSubmit = vi.fn()
    const configs: RenderableProviderConfig[] = [
      {
        name: 'api_key',
        type: 'secret-input',
        required: true,
        label: { en_US: 'API Key' },
      },
    ]

    await render(<ProviderConfigFormHarness configs={configs} onSubmit={onSubmit} />)

    const apiKeyInput = page.getByLabelText('API Key', { exact: true })
    await userEvent.fill(apiKeyInput, '   ')
    await userEvent.click(page.getByRole('button', { name: 'Save' }))

    expect(onSubmit).not.toHaveBeenCalled()
    await expect.element(apiKeyInput).toHaveAttribute('aria-invalid', 'true')
  })

  it('preserves untouched multi-select server errors when sibling fields change', async () => {
    const siblingConfigs: RenderableProviderConfig[] = [
      { name: 'endpoint', type: 'text-input', label: { en_US: 'Endpoint URL' } },
      {
        name: 'scopes',
        type: 'select',
        multiple: true,
        required: true,
        label: { en_US: 'Scopes' },
        options: [{ value: 'read', label: { en_US: 'Read' } }],
      },
    ]

    await render(
      <ProviderConfigFormHarness
        configs={siblingConfigs}
        initialErrors={{ scopes: 'Server rejected scopes' }}
      />,
    )

    const endpointInput = page.getByRole('textbox', { name: 'Endpoint URL', exact: true })
    const scopesTrigger = page.getByRole('combobox', { name: 'Scopes', exact: true })

    await expect.element(scopesTrigger).toHaveAttribute('aria-invalid', 'true')
    await expect.element(scopesTrigger).toHaveAccessibleDescription('Server rejected scopes')

    await userEvent.fill(endpointInput, 'https://api.example.com')
    await expect.element(scopesTrigger).toHaveAttribute('aria-invalid', 'true')
    await expect.element(scopesTrigger).toHaveAccessibleDescription('Server rejected scopes')
  })

  it('does not prematurely validate untouched multi-select under Form onChange', async () => {
    const siblingConfigs: RenderableProviderConfig[] = [
      { name: 'endpoint', type: 'text-input', label: { en_US: 'Endpoint URL' } },
      {
        name: 'scopes',
        type: 'select',
        multiple: true,
        required: true,
        label: { en_US: 'Scopes' },
        options: [{ value: 'read', label: { en_US: 'Read' } }],
      },
    ]

    await render(<ProviderConfigFormHarness configs={siblingConfigs} validationMode="onChange" />)

    const endpointInput = page.getByRole('textbox', { name: 'Endpoint URL', exact: true })
    const scopesTrigger = page.getByRole('combobox', { name: 'Scopes', exact: true })

    await userEvent.fill(endpointInput, 'https://api.example.com')
    await expect.element(scopesTrigger).not.toHaveAttribute('aria-invalid', 'true')
  })

  it('validates on blur under Form onBlur and keeps multi-select error across sibling edits', async () => {
    const siblingConfigs: RenderableProviderConfig[] = [
      { name: 'endpoint', type: 'text-input', required: true, label: { en_US: 'Endpoint URL' } },
      {
        name: 'scopes',
        type: 'select',
        multiple: true,
        required: true,
        label: { en_US: 'Scopes' },
        options: [{ value: 'read', label: { en_US: 'Read' } }],
      },
    ]

    await render(<ProviderConfigFormHarness configs={siblingConfigs} validationMode="onBlur" />)

    const endpointInput = page.getByRole('textbox', { name: 'Endpoint URL', exact: true })
    const scopesTrigger = page.getByRole('combobox', { name: 'Scopes', exact: true })

    await userEvent.click(endpointInput)
    await userEvent.tab()
    await expect.element(endpointInput).toHaveAttribute('aria-invalid', 'true')

    await userEvent.click(page.getByRole('button', { name: 'Save' }))
    await expect.element(scopesTrigger).toHaveAttribute('aria-invalid', 'true')

    await userEvent.fill(endpointInput, 'https://api.example.com')
    await expect.element(scopesTrigger).toHaveAttribute('aria-invalid', 'true')
  })

  it('blocks submit when user deselects all items from a required multi-select, and submits boolean false defaults and untouched optional fields cleanly', async () => {
    const onSubmit = vi.fn()
    const configs: RenderableProviderConfig[] = [
      { name: 'note', type: 'text-input', label: { en_US: 'Note' } },
      {
        name: 'verify_ssl',
        type: 'boolean',
        required: true,
        default: false,
        label: { en_US: 'Verify SSL' },
      },
      {
        name: 'region',
        type: 'select',
        label: { en_US: 'Region' },
        options: [{ value: 'us', label: { en_US: 'United States' } }],
      },
      {
        name: 'scopes',
        type: 'select',
        multiple: true,
        required: true,
        label: { en_US: 'Scopes' },
        options: [{ value: 'read', label: { en_US: 'Read' } }],
      },
    ]

    await render(
      <ProviderConfigFormHarness
        configs={configs}
        defaultValues={{ scopes: ['read'] }}
        onSubmit={onSubmit}
      />,
    )

    await userEvent.click(page.getByRole('button', { name: 'Save' }))
    expect(onSubmit).toHaveBeenLastCalledWith({
      note: '',
      verify_ssl: false,
      scopes: ['read'],
    })

    const scopesTrigger = page.getByRole('combobox', { name: 'Scopes', exact: true })
    await userEvent.click(scopesTrigger)
    await userEvent.click(page.getByRole('option', { name: 'Read' }))
    await userEvent.keyboard('{Escape}')

    await userEvent.click(page.getByRole('button', { name: 'Save' }))
    expect(onSubmit).toHaveBeenCalledTimes(1)
    await expect.element(scopesTrigger).toHaveAttribute('aria-invalid', 'true')
  })

  it('displays Form server errors cleanly and restores client validation after editing', async () => {
    const onSubmit = vi.fn()
    const configs: RenderableProviderConfig[] = [
      {
        name: 'api_key',
        type: 'secret-input',
        required: true,
        label: { en_US: 'API Key' },
      },
    ]

    await render(
      <ProviderConfigFormHarness
        configs={configs}
        initialErrors={{ api_key: 'Invalid API key from server' }}
        onSubmit={onSubmit}
      />,
    )

    const apiKeyInput = page.getByLabelText('API Key', { exact: true })
    await expect.element(apiKeyInput).toHaveAttribute('aria-invalid', 'true')
    await expect.element(apiKeyInput).toHaveAccessibleDescription('Invalid API key from server')

    await userEvent.fill(apiKeyInput, 'sk-temp')
    await userEvent.clear(apiKeyInput)
    await userEvent.click(page.getByRole('button', { name: 'Save' }))

    expect(onSubmit).not.toHaveBeenCalled()
    await expect.element(apiKeyInput).toHaveAttribute('aria-invalid', 'true')
    await expect.element(apiKeyInput).toHaveAccessibleDescription(/fieldRequired/)
    await expect.element(page.getByText('Invalid API key from server')).not.toBeInTheDocument()
  })

  it('allows blank configured required secrets on edit, omits unchanged secrets, and sends updated secrets via secret_updates', async () => {
    const onSubmitSecretPayload = vi.fn()
    const configs: RenderableProviderConfig[] = [
      {
        name: 'endpoint',
        type: 'text-input',
        required: true,
        label: { en_US: 'Endpoint URL' },
      },
      {
        name: 'api_key',
        type: 'secret-input',
        required: true,
        label: { en_US: 'API Key' },
      },
    ]

    await render(
      <ProviderConfigFormHarness
        configs={configs}
        defaultValues={{ endpoint: 'https://api.dify.ai', api_key: 'sk******6789' }}
        secrets={{ api_key: { configured: true, hint: '6789' } }}
        onSubmitSecretPayload={onSubmitSecretPayload}
      />,
    )

    // Submit without touching configured secret: passes validation and omits api_key from secret_updates
    await userEvent.click(page.getByRole('button', { name: 'Save' }))
    expect(onSubmitSecretPayload).toHaveBeenCalledTimes(1)
    expect(onSubmitSecretPayload).toHaveBeenLastCalledWith({
      credentials: { endpoint: 'https://api.dify.ai' },
      secret_updates: {},
    })

    // Whitespace-only input on configured required secret is rejected
    const apiKeyInput = page.getByLabelText('API Key', { exact: true })
    await userEvent.fill(apiKeyInput, '   ')
    await userEvent.click(page.getByRole('button', { name: 'Save' }))
    expect(onSubmitSecretPayload).toHaveBeenCalledTimes(1)
    await expect.element(apiKeyInput).toHaveAttribute('aria-invalid', 'true')

    // Replacing the secret sends only the new value in secret_updates
    await userEvent.clear(apiKeyInput)
    await userEvent.fill(apiKeyInput, 'sk-rotated-9999')
    await userEvent.click(page.getByRole('button', { name: 'Save' }))
    expect(onSubmitSecretPayload).toHaveBeenCalledTimes(2)
    expect(onSubmitSecretPayload).toHaveBeenLastCalledWith({
      credentials: { endpoint: 'https://api.dify.ai' },
      secret_updates: { api_key: 'sk-rotated-9999' },
    })
  })

  it('blocks blank unconfigured required secrets and submits create payloads with credentials and secret_updates', async () => {
    const onSubmitSecretPayload = vi.fn()
    const configs: RenderableProviderConfig[] = [
      {
        name: 'endpoint',
        type: 'text-input',
        required: true,
        label: { en_US: 'Endpoint URL' },
      },
      {
        name: 'api_key',
        type: 'secret-input',
        required: true,
        label: { en_US: 'API Key' },
      },
      {
        name: 'optional_secret',
        type: 'secret-input',
        required: false,
        label: { en_US: 'Optional Secret' },
      },
    ]

    await render(
      <ProviderConfigFormHarness
        configs={configs}
        defaultValues={{ endpoint: 'https://api.dify.ai' }}
        secrets={{
          api_key: { configured: false, hint: null },
          optional_secret: { configured: false, hint: null },
        }}
        onSubmitSecretPayload={onSubmitSecretPayload}
      />,
    )

    const apiKeyInput = page.getByLabelText('API Key', { exact: true })
    await userEvent.click(page.getByRole('button', { name: 'Save' }))
    expect(onSubmitSecretPayload).not.toHaveBeenCalled()
    await expect.element(apiKeyInput).toHaveAttribute('aria-invalid', 'true')

    await userEvent.fill(apiKeyInput, 'sk-created-1234')
    await userEvent.fill(page.getByLabelText('Optional Secret', { exact: true }), '   ')
    await userEvent.click(page.getByRole('button', { name: 'Save' }))
    expect(onSubmitSecretPayload).toHaveBeenCalledTimes(1)
    expect(onSubmitSecretPayload).toHaveBeenLastCalledWith({
      credentials: { endpoint: 'https://api.dify.ai' },
      secret_updates: { api_key: 'sk-created-1234' },
    })
  })
})
