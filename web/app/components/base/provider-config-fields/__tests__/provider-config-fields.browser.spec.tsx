import type { RenderableProviderConfig } from '../types'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { fullConfigs } from './fixtures'
import { ProviderConfigFormHarness } from './test-harness'

describe('ProviderConfigFields', () => {
  beforeEach(async () => {
    await page.viewport(900, 900)
  })

  it('renders all four ProviderConfig control kinds with clean accessible names, localized boolean labels, descriptions, and no premature invalid state', async () => {
    await render(<ProviderConfigFormHarness configs={fullConfigs} />)

    const endpointInput = page.getByRole('textbox', { name: 'Endpoint URL', exact: true })
    const apiKeyInput = page.getByLabelText('API Key', { exact: true })
    const verifySslGroup = page.getByRole('radiogroup', { name: 'Verify SSL', exact: true })
    const regionTrigger = page.getByRole('combobox', { name: 'Region', exact: true })
    const scopesTrigger = page.getByRole('combobox', { name: 'Scopes', exact: true })

    await expect.element(endpointInput).toBeVisible()
    await expect.element(endpointInput).toHaveAttribute('aria-required', 'true')
    await expect.element(endpointInput).toHaveAttribute('autocomplete', 'off')
    await expect.element(endpointInput).not.toHaveAttribute('aria-invalid', 'true')
    await expect.element(endpointInput).toHaveAccessibleDescription('Base URL for API requests')

    // Secret input uses password masking & ignore attributes; external help link stays outside aria-describedby
    await expect.element(apiKeyInput).toBeVisible()
    await expect.element(apiKeyInput).toHaveAttribute('type', 'password')
    await expect.element(apiKeyInput).toHaveAttribute('autocomplete', 'new-password')
    await expect.element(apiKeyInput).toHaveAttribute('data-1p-ignore', 'true')
    await expect.element(apiKeyInput).toHaveAttribute('aria-required', 'true')
    await expect.element(apiKeyInput).not.toHaveAttribute('aria-invalid', 'true')
    await expect.element(apiKeyInput).toHaveAccessibleDescription('')
    await expect
      .element(page.getByRole('link', { name: /Get your API key/ }))
      .toHaveAttribute('href', 'https://docs.example.com/api-key')

    await expect.element(verifySslGroup).toBeVisible()
    await expect.element(verifySslGroup).toHaveAttribute('aria-required', 'true')
    await expect.element(verifySslGroup).not.toHaveAttribute('aria-invalid', 'true')
    await expect.element(verifySslGroup).toHaveAccessibleDescription('Validate TLS certificates')
    await expect.element(page.getByRole('radio', { name: 'common.boolean.true' })).toBeVisible()
    await expect.element(page.getByRole('radio', { name: 'common.boolean.false' })).toBeVisible()

    await expect.element(regionTrigger).toBeVisible()
    await expect.element(regionTrigger).toHaveAttribute('aria-required', 'true')
    await expect.element(regionTrigger).not.toHaveAttribute('aria-invalid', 'true')
    await expect.element(regionTrigger).toHaveAccessibleDescription('API deployment region')

    await expect.element(scopesTrigger).toBeVisible()
    await expect.element(scopesTrigger).toHaveAttribute('aria-required', 'true')
    await expect.element(scopesTrigger).not.toHaveAttribute('aria-invalid', 'true')
  })

  it('falls back cleanly on unsafe URLs and whitespace-only localized text', async () => {
    const edgeConfigs: RenderableProviderConfig[] = [
      {
        name: 'api_key',
        type: 'secret-input',
        label: { en_US: '   ' },
        help: { en_US: 'Malicious link text' },
        url: 'javascript:alert(1)',
      },
      {
        name: 'docs_token',
        type: 'text-input',
        label: { en_US: 'Docs Token' },
        help: { en_US: '   ' },
        url: 'https://docs.example.com/token',
      },
    ]

    await render(<ProviderConfigFormHarness configs={edgeConfigs} />)

    await expect.element(page.getByLabelText('api_key', { exact: true })).toBeVisible()
    await expect.element(page.getByText('Malicious link text')).toBeVisible()
    await expect
      .element(page.getByRole('link', { name: /https:\/\/docs\.example\.com\/token/ }))
      .toHaveAttribute('href', 'https://docs.example.com/token')
    expect(document.querySelectorAll('a')).toHaveLength(1)
  })

  it('notifies onFieldChange across text, secret, boolean, single select, and multi select edits', async () => {
    const onFieldChange = vi.fn()
    await render(<ProviderConfigFormHarness configs={fullConfigs} onFieldChange={onFieldChange} />)

    await userEvent.fill(
      page.getByRole('textbox', { name: 'Endpoint URL', exact: true }),
      'https://dify.ai',
    )
    expect(onFieldChange).toHaveBeenLastCalledWith('endpoint', 'https://dify.ai')

    await userEvent.fill(page.getByLabelText('API Key', { exact: true }), 'sk-1')
    expect(onFieldChange).toHaveBeenLastCalledWith('api_key', 'sk-1')

    await userEvent.click(page.getByRole('radio', { name: 'common.boolean.false' }))
    expect(onFieldChange).toHaveBeenLastCalledWith('verify_ssl', false)

    await userEvent.click(page.getByRole('combobox', { name: 'Region', exact: true }))
    await userEvent.click(page.getByRole('option', { name: 'Europe' }))
    expect(onFieldChange).toHaveBeenLastCalledWith('region', 'eu')

    await userEvent.click(page.getByRole('combobox', { name: 'Scopes', exact: true }))
    await userEvent.click(page.getByRole('option', { name: 'Read' }))
    expect(onFieldChange).toHaveBeenLastCalledWith('scopes', ['read'])
  })

  it('surfaces stale stored single-select and multi-select defaultValues consistently', async () => {
    const onSubmit = vi.fn()
    const configs: RenderableProviderConfig[] = [
      {
        name: 'region',
        type: 'select',
        label: { en_US: 'Region' },
        options: [
          { value: 'us', label: { en_US: 'United States' } },
          { value: 'eu', label: { en_US: 'Europe' } },
        ],
      },
      {
        name: 'scopes',
        type: 'select',
        multiple: true,
        label: { en_US: 'Scopes' },
        options: [
          { value: 'read', label: { en_US: 'Read' } },
          { value: 'write', label: { en_US: 'Write' } },
        ],
      },
    ]

    await render(
      <ProviderConfigFormHarness
        configs={configs}
        defaultValues={{ region: 'legacy_region', scopes: ['deprecated_scope', 'read'] }}
        onSubmit={onSubmit}
      />,
    )

    const regionTrigger = page.getByRole('combobox', { name: 'Region', exact: true })
    await expect.element(regionTrigger).toHaveTextContent('legacy_region')
    await userEvent.click(regionTrigger)
    await expect
      .element(page.getByRole('option', { name: 'legacy_region' }))
      .toHaveAttribute('aria-selected', 'true')
    await userEvent.click(page.getByRole('option', { name: 'Europe' }))

    const scopesTrigger = page.getByRole('combobox', { name: 'Scopes', exact: true })
    await userEvent.click(scopesTrigger)
    const staleOption = page.getByRole('option', { name: 'deprecated_scope' })
    await expect.element(staleOption).toHaveAttribute('aria-selected', 'true')
    await userEvent.click(staleOption)
    await userEvent.keyboard('{Escape}')

    await userEvent.click(page.getByRole('button', { name: 'Save' }))
    expect(onSubmit).toHaveBeenCalledWith({ region: 'eu', scopes: ['read'] })
  })

  it('supports label click activation and keyboard selection across controls', async () => {
    await render(<ProviderConfigFormHarness configs={fullConfigs} />)

    await userEvent.click(page.getByText('Endpoint URL', { exact: true }))
    await expect
      .element(page.getByRole('textbox', { name: 'Endpoint URL', exact: true }))
      .toHaveFocus()

    await userEvent.click(page.getByText('Region', { exact: true }))
    const regionTrigger = page.getByRole('combobox', { name: 'Region', exact: true })
    await expect.element(regionTrigger).toHaveFocus()
    await expect.element(page.getByRole('option', { name: 'Europe' })).not.toBeInTheDocument()

    await userEvent.keyboard('{ArrowDown}')
    await expect.element(page.getByRole('option', { name: 'United States' })).toBeVisible()
    await userEvent.keyboard('{Enter}')
    await expect.element(regionTrigger).toHaveTextContent('United States')

    const trueRadio = page.getByRole('radio', { name: 'common.boolean.true' })
    await userEvent.click(trueRadio)
    await expect.element(trueRadio).toBeChecked()
    await userEvent.keyboard('{ArrowRight}')
    await expect.element(page.getByRole('radio', { name: 'common.boolean.false' })).toBeChecked()
  })

  it('disables select and shows empty placeholder when options list is empty', async () => {
    const configs: RenderableProviderConfig[] = [
      { name: 'empty_select', type: 'select', label: { en_US: 'Empty Select' }, options: [] },
      {
        name: 'empty_multi',
        type: 'select',
        multiple: true,
        label: { en_US: 'Empty Multi' },
        options: [],
      },
    ]

    await render(<ProviderConfigFormHarness configs={configs} />)

    const singleTrigger = page.getByRole('combobox', { name: 'Empty Select', exact: true })
    const multiTrigger = page.getByRole('combobox', { name: 'Empty Multi', exact: true })
    await expect.element(singleTrigger).toBeDisabled()
    await expect.element(singleTrigger).toHaveTextContent('common.dynamicSelect.noData')
    await expect.element(multiTrigger).toBeDisabled()
    await expect.element(multiTrigger).toHaveTextContent('common.dynamicSelect.noData')
  })

  it('disables all rendered controls semantically when disabled is true', async () => {
    await render(<ProviderConfigFormHarness configs={fullConfigs} disabled />)

    await expect
      .element(page.getByRole('textbox', { name: 'Endpoint URL', exact: true }))
      .toBeDisabled()
    await expect.element(page.getByLabelText('API Key', { exact: true })).toBeDisabled()
    await expect.element(page.getByRole('combobox', { name: 'Region', exact: true })).toBeDisabled()
    await expect.element(page.getByRole('combobox', { name: 'Scopes', exact: true })).toBeDisabled()
    await expect
      .element(page.getByRole('radiogroup', { name: 'Verify SSL', exact: true }))
      .toHaveAttribute('aria-disabled', 'true')
    await expect
      .element(page.getByRole('radio', { name: 'common.boolean.true' }))
      .toHaveAttribute('aria-disabled', 'true')
  })

  it('renders write-only SecretState placeholders with and without hint and never prefills legacy masked values', async () => {
    const secretConfigs: RenderableProviderConfig[] = [
      {
        name: 'key_with_hint',
        type: 'secret-input',
        required: true,
        label: { en_US: 'Key With Hint' },
        placeholder: { en_US: 'sk-...' },
      },
      {
        name: 'key_without_hint',
        type: 'secret-input',
        required: true,
        label: { en_US: 'Key Without Hint' },
        placeholder: { en_US: 'Enter token' },
      },
      {
        name: 'key_unconfigured',
        type: 'secret-input',
        required: true,
        label: { en_US: 'Key Unconfigured' },
        placeholder: { en_US: 'Enter new key' },
      },
    ]

    await render(
      <ProviderConfigFormHarness
        configs={secretConfigs}
        defaultValues={{
          key_with_hint: 'sk******6789',
          key_without_hint: '********',
          key_unconfigured: 'should-ignore',
        }}
        secrets={{
          key_with_hint: { configured: true, hint: '6789' },
          key_without_hint: { configured: true, hint: '   ' },
        }}
      />,
    )

    const withHint = page.getByLabelText('Key With Hint', { exact: true })
    const withoutHint = page.getByLabelText('Key Without Hint', { exact: true })
    const unconfigured = page.getByLabelText('Key Unconfigured', { exact: true })

    await expect.element(withHint).toHaveValue('')
    await expect
      .element(withHint)
      .toHaveAttribute(
        'placeholder',
        'common.secretInput.configuredWithHintPlaceholder:{"hint":"6789"}',
      )
    await expect.element(withHint).not.toHaveAttribute('aria-required', 'true')

    await expect.element(withoutHint).toHaveValue('')
    await expect
      .element(withoutHint)
      .toHaveAttribute('placeholder', 'common.secretInput.configuredPlaceholder')
    await expect.element(withoutHint).not.toHaveAttribute('aria-required', 'true')

    await expect.element(unconfigured).toHaveValue('')
    await expect.element(unconfigured).toHaveAttribute('placeholder', 'Enter new key')
    await expect.element(unconfigured).toHaveAttribute('aria-required', 'true')
  })
})
