import type { FormProps } from '@langgenius/dify-ui/form'
import type { FormSchema, SchemaFormValues } from '../types'
import { Form } from '@langgenius/dify-ui/form'
import { useRef, useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render as renderBrowser } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { SchemaFormFields } from '../schema-fields'
import { FormTypeEnum } from '../types'
import { useSchemaFormValues } from '../use-schema-form-values'

const fake = setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        plugin: {
          parameters: {
            dynamicOptions: { get: () => ({ options: [] }) },
          },
        },
      },
    },
  },
}))

const dynamicOptions = () => fake.console.workspaces.current.plugin.parameters.dynamicOptions.get

function renderWithProviders(ui: React.ReactElement) {
  const { wrapper: Providers } = createConsoleQueryWrapper()
  return renderBrowser(<Providers>{ui}</Providers>)
}

function TestSchemaForm({
  schemas,
  initialOverrides,
  onSubmit,
  maskPristineSecrets = false,
  trimRequiredStrings = false,
  validationMode,
  fieldWarnings,
  serverErrorOnSubmit,
}: {
  schemas: FormSchema[]
  initialOverrides?: SchemaFormValues
  onSubmit: (values: SchemaFormValues) => void
  maskPristineSecrets?: boolean
  trimRequiredStrings?: boolean
  validationMode?: FormProps['validationMode']
  fieldWarnings?: Record<string, string | string[] | undefined>
  serverErrorOnSubmit?: Record<string, string>
}) {
  const { values, handleValueChange, getSubmitValues } = useSchemaFormValues(
    schemas,
    initialOverrides,
  )
  const [errors, setErrors] = useState<Record<string, string>>({})
  const rejectedOnceRef = useRef(false)

  return (
    <Form
      errors={errors}
      validationMode={validationMode}
      onFormSubmit={() => {
        if (serverErrorOnSubmit && !rejectedOnceRef.current) {
          rejectedOnceRef.current = true
          setErrors({ ...serverErrorOnSubmit })
          return
        }
        onSubmit(getSubmitValues({ maskPristineSecrets }))
      }}
    >
      <SchemaFormFields
        schemas={schemas}
        values={values}
        onValueChange={handleValueChange}
        trimRequiredStrings={trimRequiredStrings}
        fieldWarnings={fieldWarnings}
      />
      <button type="submit">Save</button>
      {serverErrorOnSubmit && (
        <button type="button" onClick={() => setErrors({ ...serverErrorOnSubmit })}>
          Apply server error
        </button>
      )}
    </Form>
  )
}

describe('SchemaFormFields with dify-ui Form', () => {
  beforeEach(async () => {
    await page.viewport(1280, 900)
  })

  it('skips hidden fields, focuses the first visible invalid field, and restores client validation after server errors clear', async () => {
    const onSubmit = vi.fn()
    const schemas: FormSchema[] = [
      {
        name: 'hidden_token',
        label: 'Hidden token',
        type: FormTypeEnum.secretInput,
        required: true,
        show_on: [{ variable: 'mode', value: 'advanced' }],
      },
      {
        name: 'token',
        label: 'API token',
        type: FormTypeEnum.secretInput,
        required: true,
        description: 'Paste your API token',
      },
      {
        name: 'later',
        label: 'Later field',
        type: FormTypeEnum.textInput,
        required: true,
      },
    ]

    await renderWithProviders(
      <TestSchemaForm
        schemas={schemas}
        initialOverrides={{ mode: 'basic' }}
        onSubmit={onSubmit}
        serverErrorOnSubmit={{ token: 'Token was rejected' }}
      />,
    )

    const tokenInput = page.getByLabelText('API token')
    await expect.element(page.getByLabelText('Hidden token')).not.toBeInTheDocument()
    await expect.element(tokenInput).toHaveAttribute('type', 'password')

    await page.getByRole('button', { name: 'Save' }).click()
    expect(onSubmit).not.toHaveBeenCalled()
    await expect.element(tokenInput).toHaveFocus()
    await expect.element(tokenInput).toBeInvalid()
    await expect
      .element(tokenInput)
      .toHaveAccessibleDescription(
        'Paste your API token common.errorMsg.fieldRequired:{"field":"API token"}',
      )
    await expect
      .element(page.getByText('common.errorMsg.fieldRequired:{"field":"Later field"}'))
      .toBeVisible()

    await tokenInput.fill('rejected-token')
    await expect.element(tokenInput).not.toBeInvalid()
    await expect.element(tokenInput).toHaveAccessibleDescription('Paste your API token')

    await page.getByRole('button', { name: 'Apply server error' }).click()
    await expect.element(tokenInput).toBeInvalid()
    await expect
      .element(tokenInput)
      .toHaveAccessibleDescription('Paste your API token Token was rejected')

    await tokenInput.fill('')
    await expect.element(page.getByText('Token was rejected')).not.toBeInTheDocument()
    await page.getByRole('button', { name: 'Save' }).click()
    await expect.element(tokenInput).toHaveFocus()
    await expect.element(tokenInput).toBeInvalid()
    await expect
      .element(tokenInput)
      .toHaveAccessibleDescription(
        'Paste your API token common.errorMsg.fieldRequired:{"field":"API token"}',
      )

    await tokenInput.fill('valid-token')
    await page.getByLabelText('Later field').fill('ready')
    await page.getByRole('button', { name: 'Save' }).click()
    await expect.element(page.getByText('Token was rejected')).toBeVisible()
    await tokenInput.fill('final-token')
    await expect.element(page.getByText('Token was rejected')).not.toBeInTheDocument()
    await page.getByRole('button', { name: 'Save' }).click()
    expect(onSubmit).toHaveBeenCalledExactlyOnceWith({
      mode: 'basic',
      token: 'final-token',
      later: 'ready',
    })
  })

  it('handles text, secret masking, number, select, radio, boolean, and checkbox controls', async () => {
    const onSubmit = vi.fn()
    const schemas: FormSchema[] = [
      {
        name: 'secret_key',
        label: 'Secret key',
        type: FormTypeEnum.secretInput,
        required: true,
        default: 'existing-masked',
      },
      {
        name: 'count',
        label: 'Count',
        type: FormTypeEnum.textNumber,
        required: true,
        default: 0,
      },
      {
        name: 'provider',
        label: 'Provider',
        type: FormTypeEnum.select,
        required: true,
        options: [
          { label: 'Alpha', value: 'alpha' },
          { label: 'Beta', value: 'beta' },
        ],
      },
      {
        name: 'auth_mode',
        label: 'Auth mode',
        type: FormTypeEnum.radio,
        required: true,
        showRadioUI: true,
        default: 'system',
        options: [
          { label: 'System', value: 'system' },
          { label: 'Custom', value: 'custom' },
        ],
      },
      {
        name: 'enabled',
        label: 'Enabled',
        type: FormTypeEnum.boolean,
        required: true,
        default: false,
      },
      {
        name: 'scopes',
        label: 'Scopes',
        type: FormTypeEnum.checkbox,
        required: true,
        options: [
          { label: 'Read', value: 'read' },
          { label: 'Write', value: 'write' },
        ],
      },
    ]

    await renderWithProviders(
      <TestSchemaForm schemas={schemas} onSubmit={onSubmit} maskPristineSecrets />,
    )

    // Submit while required select and checkbox are empty -> blocked
    await page.getByRole('button', { name: 'Save' }).click()
    expect(onSubmit).not.toHaveBeenCalled()

    await page.getByRole('combobox', { name: 'Provider' }).click()
    await page.getByRole('option', { name: 'Beta' }).click()
    await page.getByRole('radio', { name: 'Custom' }).click()
    await page.getByRole('checkbox', { name: 'Read' }).click()

    await page.getByRole('button', { name: 'Save' }).click()
    expect(onSubmit).toHaveBeenCalledExactlyOnceWith({
      secret_key: '[__HIDDEN__]',
      count: 0,
      provider: 'beta',
      auth_mode: 'custom',
      enabled: false,
      scopes: ['read'],
    })
  })

  it('loads dynamic-select options, handles error state, and supports keyboard selection', async () => {
    const request = createDeferred<{
      options: Array<{ label: { en_US: string }; value: string }>
    }>()
    dynamicOptions().mockReturnValueOnce(request.promise)

    const onSubmit = vi.fn()
    const schemas: FormSchema[] = [
      {
        name: 'repo',
        label: 'Repository',
        type: FormTypeEnum.dynamicSelect,
        required: true,
        dynamicSelectParams: {
          plugin_id: 'plugin-1',
          provider: 'provider-1',
          action: 'provider',
          parameter: 'repo',
          credential_id: 'cred-1',
        },
      },
    ]

    await renderWithProviders(<TestSchemaForm schemas={schemas} onSubmit={onSubmit} />)
    await expect.element(page.getByText('common.dynamicSelect.loading')).toBeVisible()

    request.resolve({ options: [{ label: { en_US: 'Dify Repo' }, value: 'dify' }] })
    const trigger = page.getByRole('combobox', { name: 'Repository' })
    await expect.element(trigger).toBeEnabled()
    await page.getByText('Repository').click()
    await expect.element(trigger).toHaveFocus()
    await userEvent.keyboard('{ArrowDown}')
    await expect.element(page.getByRole('option', { name: 'Dify Repo' })).toHaveFocus()
    await userEvent.keyboard('{Enter}')

    await page.getByRole('button', { name: 'Save' }).click()
    expect(onSubmit).toHaveBeenCalledExactlyOnceWith({ repo: 'dify' })

    // Error state in a fresh render
    dynamicOptions().mockImplementationOnce(() => {
      throw apiError({ status: 500, message: 'Failed' })
    })
    await renderWithProviders(
      <TestSchemaForm
        schemas={[
          {
            ...schemas[0]!,
            name: 'failing_repo',
            label: 'Failing repo',
            dynamicSelectParams: { ...schemas[0]!.dynamicSelectParams!, parameter: 'failing_repo' },
          },
        ]}
        onSubmit={vi.fn()}
      />,
    )
    const failingTrigger = page.getByRole('combobox', { name: 'Failing repo' })
    await expect.element(failingTrigger).toBeEnabled()
    await failingTrigger.click()
    await expect.element(page.getByText('common.dynamicSelect.error')).toBeVisible()
  })
})
