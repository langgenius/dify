import type { ComponentProps } from 'react'
import type { CustomCollectionBackend } from '@/app/components/tools/types'
import { Sheet, SheetContent } from '@langgenius/dify-ui/sheet'
import { QueryClient } from '@tanstack/react-query'
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { StrictMode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { emojiCatalogOptions } from '@/app/components/base/icon-picker/emoji-data'
import { AuthHeaderPrefix, AuthType } from '@/app/components/tools/types'
import { toast } from '@/app/notifications'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { CustomCollectionForm } from '../index'

function CustomCollectionSheet({
  onOpenChange,
  ...props
}: ComponentProps<typeof CustomCollectionForm> & { onOpenChange?: (open: boolean) => void }) {
  return (
    <Sheet defaultOpen disablePointerDismissal onOpenChange={onOpenChange}>
      <SheetContent>
        <CustomCollectionForm {...props} />
      </SheetContent>
    </Sheet>
  )
}

const onPricingUrlUpdate = vi.hoisted(() => vi.fn())

const parseParamsSchemaMock = vi.hoisted(() =>
  vi.fn<
    typeof import('@/service/console').consoleClient.workspaces.current.toolProvider.api.schema.post
  >(),
)
const previewToolApiMock = vi.hoisted(() =>
  vi.fn<
    typeof import('@/service/console').consoleClient.workspaces.current.toolProvider.api.test.pre.post
  >(),
)
const deleteToolMock = vi.hoisted(() =>
  vi.fn<
    typeof import('@/service/console').consoleClient.workspaces.current.toolProvider.api.delete.post
  >(),
)
// boundary: generated schema-parse, delete and preview transport responses; form, sheet, and mutation behavior remain real.
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'workspaces.current.toolProvider.api.schema.post': parseParamsSchemaMock,
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.toolProvider.api.test.pre.post': previewToolApiMock,
      'workspaces.current.toolProvider.api.delete.post': deleteToolMock,
    }),
  }
})

vi.mock('@/context/i18n', async () => {
  const actual = await vi.importActual<typeof import('@/context/i18n')>('@/context/i18n')
  return {
    ...actual,
    useDocLink: () => (path?: string) => `https://docs.example.com${path ?? ''}`,
  }
})

function render(...args: Parameters<typeof renderWithConsoleQuery>) {
  args[0] = <NuqsTestingAdapter onUrlUpdate={onPricingUrlUpdate}>{args[0]}</NuqsTestingAdapter>
  return renderWithConsoleQuery(...args)
}

describe('CustomCollectionForm', () => {
  const mockOnOpenChange = vi.fn()
  const mockOnSave = vi.fn()
  const mockOnDeleted = vi.fn()
  const toastNotifySpy = vi.spyOn(toast, 'error').mockReturnValue('toast-error')

  beforeEach(() => {
    vi.clearAllMocks()
    toastNotifySpy.mockClear()
    parseParamsSchemaMock.mockResolvedValue({
      credentials_schema: [],
      parameters_schema: [],
      schema_type: 'openapi',
      warning: {},
    })
    previewToolApiMock.mockReset()
    deleteToolMock.mockReset().mockResolvedValue({ result: 'success' })
  })

  const renderModal = ({
    payload,
  }: {
    payload?: Omit<CustomCollectionBackend, 'privacy_policy' | 'custom_disclaimer' | 'labels'> &
      Partial<CustomCollectionBackend>
  } = {}) =>
    render(
      <CustomCollectionSheet
        payload={payload && { privacy_policy: '', custom_disclaimer: '', labels: [], ...payload }}
        onOpenChange={mockOnOpenChange}
        onSave={mockOnSave}
        onDeleted={mockOnDeleted}
      />,
    )

  // Tests for Add mode (no payload)
  describe('Add Mode', () => {
    it('should show error when provider name is missing', async () => {
      const user = userEvent.setup()
      renderModal()

      const schemaInput = screen.getByPlaceholderText('tools.createTool.schemaPlaceHolder')
      await user.clear(schemaInput)
      await user.click(schemaInput)
      await user.paste('{}')
      await waitFor(() => {
        expect(parseParamsSchemaMock).toHaveBeenCalledWith({ body: { schema: '{}' } })
      })

      await user.click(screen.getByText('common.operation.save'))

      await waitFor(() => {
        expect(toastNotifySpy).toHaveBeenCalledWith(
          'common.errorMsg.fieldRequired:{"field":"tools.createTool.name"}',
        )
      })
      expect(mockOnSave).not.toHaveBeenCalled()
    })

    it('should show error when schema is missing', async () => {
      const user = userEvent.setup()
      renderModal()

      const providerInput = screen.getByPlaceholderText('tools.createTool.toolNamePlaceHolder')
      await user.clear(providerInput)
      await user.click(providerInput)
      await user.paste('provider')

      await user.click(screen.getByText('common.operation.save'))

      await waitFor(() => {
        expect(toastNotifySpy).toHaveBeenCalledWith(
          'common.errorMsg.fieldRequired:{"field":"tools.createTool.schema"}',
        )
      })
      expect(mockOnSave).not.toHaveBeenCalled()
    })

    it('should save a valid custom collection', async () => {
      const user = userEvent.setup()
      renderModal()
      const providerInput = screen.getByPlaceholderText('tools.createTool.toolNamePlaceHolder')
      await user.clear(providerInput)
      await user.click(providerInput)
      await user.paste('provider')

      const schemaInput = screen.getByPlaceholderText('tools.createTool.schemaPlaceHolder')
      await user.clear(schemaInput)
      await user.click(schemaInput)
      await user.paste('{}')

      // Wait for parseParamsSchema to be called and state to be updated
      await waitFor(() => {
        expect(parseParamsSchemaMock).toHaveBeenCalledWith({ body: { schema: '{}' } })
      })

      // Flush pending state updates from parseParamsSchema promise resolution

      await act(async () => {
        await user.click(screen.getByText('common.operation.save'))
      })

      await waitFor(() => {
        expect(mockOnSave).toHaveBeenCalledWith(
          expect.objectContaining({
            provider: 'provider',
            schema: '{}',
            schema_type: 'openapi',
            icon: {
              content: '🕵️',
              background: '#FEF7C3',
            },
            credentials: {
              auth_type: 'none',
            },
            labels: [],
          }),
        )
        expect(toastNotifySpy).not.toHaveBeenCalled()
      })
    })

    it('names the tags picker by its visible label and submits the picked tag', async () => {
      const user = userEvent.setup()
      renderModal()
      const providerInput = screen.getByPlaceholderText('tools.createTool.toolNamePlaceHolder')
      await user.click(providerInput)
      await user.paste('provider')
      const schemaInput = screen.getByPlaceholderText('tools.createTool.schemaPlaceHolder')
      await user.click(schemaInput)
      await user.paste('{}')
      await waitFor(() => {
        expect(parseParamsSchemaMock).toHaveBeenCalledWith({ body: { schema: '{}' } })
      })

      const tagsTrigger = screen.getByRole('combobox', { name: 'tools.createTool.toolInput.label' })
      expect(tagsTrigger).toHaveTextContent('tools.createTool.toolInput.labelPlaceholder')
      await user.click(tagsTrigger)
      await user.click(await screen.findByRole('option', { name: 'pluginTags.tags.search' }))
      await user.keyboard('{Escape}')
      await waitFor(() => {
        expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
      })
      expect(mockOnOpenChange).not.toHaveBeenCalled()
      expect(tagsTrigger).toHaveFocus()
      expect(tagsTrigger).toHaveTextContent('pluginTags.tags.search')

      await act(async () => {
        await user.click(screen.getByText('common.operation.save'))
      })

      await waitFor(() => {
        expect(mockOnSave).toHaveBeenCalledWith(expect.objectContaining({ labels: ['search'] }))
      })
    })

    it('should close when cancel is clicked', async () => {
      const user = userEvent.setup()
      renderModal()

      await user.click(screen.getByText('common.operation.cancel'))

      expect(mockOnOpenChange).toHaveBeenCalled()
    })
  })

  // Tests for Edit mode (with payload)
  describe('Edit Mode', () => {
    const editPayload = {
      provider: 'existing-provider',
      credentials: {
        auth_type: AuthType.apiKeyHeader,
        api_key_header: 'X-Api-Key',
        api_key_header_prefix: AuthHeaderPrefix.bearer,
        api_key_value: 'secret-key',
      },
      schema_type: 'openapi',
      schema: '{"openapi": "3.0.0"}',
      icon: { content: '🔧', background: '#FFCC00' },
      privacy_policy: 'https://example.com/privacy',
      custom_disclaimer: 'Use at your own risk',
      labels: ['api', 'tools'],
      tools: [
        {
          operation_id: 'getUsers',
          summary: 'Get all users',
          method: 'GET',
          server_url: 'https://api.example.com/users',
          parameters: [
            {
              name: 'limit',
              label: { en_US: 'Limit', zh_Hans: '限制' },
              human_description: { en_US: '', zh_Hans: '' },
              llm_description: '',
              type: 'number',
              form: 'llm',
              required: false,
            },
          ],
        },
      ],
    }

    it('should delete the original provider only after confirmation', async () => {
      const user = userEvent.setup()
      renderModal({ payload: editPayload })
      const name = screen.getByPlaceholderText('tools.createTool.toolNamePlaceHolder')
      await user.clear(name)
      await user.type(name, 'unsaved-name')

      await user.click(screen.getByText('common.operation.delete'))
      const confirm = await screen.findByRole('alertdialog')
      expect(deleteToolMock).not.toHaveBeenCalled()
      await user.click(within(confirm).getByRole('button', { name: 'common.operation.confirm' }))

      await waitFor(() => expect(mockOnDeleted).toHaveBeenCalledOnce())
      expect(deleteToolMock).toHaveBeenCalledWith({ body: { provider: 'existing-provider' } })
    })

    it('should save with original_provider when saving in edit mode', async () => {
      const user = userEvent.setup()
      renderModal({ payload: editPayload })

      expect(screen.getByPlaceholderText('tools.createTool.schemaPlaceHolder')).toHaveValue(
        editPayload.schema,
      )
      // Change the provider name
      const providerInput = screen.getByPlaceholderText('tools.createTool.toolNamePlaceHolder')
      await user.clear(providerInput)
      await user.click(providerInput)
      await user.paste('updated-provider')

      await act(async () => {
        await user.click(screen.getByText('common.operation.save'))
      })

      await waitFor(() => {
        expect(mockOnSave).toHaveBeenCalledWith(
          expect.objectContaining({
            provider: 'updated-provider',
            original_provider: 'existing-provider',
          }),
        )
      })
    })

    it('should strip credential fields when auth_type is none on save', async () => {
      const user = userEvent.setup()
      const payloadWithNoneAuth = {
        ...editPayload,
        credentials: {
          auth_type: AuthType.none,
          api_key_header: 'should-be-removed',
          api_key_header_prefix: AuthHeaderPrefix.bearer,
          api_key_value: 'should-be-removed',
        },
      }

      renderModal({ payload: payloadWithNoneAuth })

      await act(async () => {
        await user.click(screen.getByText('common.operation.save'))
      })

      await waitFor(() => {
        expect(mockOnSave).toHaveBeenCalledWith(
          expect.objectContaining({
            credentials: {
              auth_type: AuthType.none,
            },
          }),
        )
        // These fields should NOT be present
        const callArg = mockOnSave.mock.calls[0]![0]
        expect(callArg.credentials.api_key_header).toBeUndefined()
        expect(callArg.credentials.api_key_header_prefix).toBeUndefined()
        expect(callArg.credentials.api_key_value).toBeUndefined()
      })
    })

    it('skips parsing the initial schema under StrictMode and parses after a user edit', async () => {
      const user = userEvent.setup()
      render(
        <StrictMode>
          <CustomCollectionSheet
            payload={editPayload}
            onOpenChange={mockOnOpenChange}
            onSave={mockOnSave}
            onDeleted={mockOnDeleted}
          />
        </StrictMode>,
      )

      expect(screen.getByText('getUsers')).toBeInTheDocument()
      expect(parseParamsSchemaMock).not.toHaveBeenCalled()

      const schemaInput = screen.getByPlaceholderText('tools.createTool.schemaPlaceHolder')
      await user.clear(schemaInput)
      await user.click(schemaInput)
      await user.paste('{"openapi": "3.1.0"}')

      await waitFor(() => {
        expect(parseParamsSchemaMock).toHaveBeenCalledExactlyOnceWith({
          body: { schema: '{"openapi": "3.1.0"}' },
        })
      })
    })
  })

  // Tests for Schema parsing
  describe('Schema Parsing', () => {
    it('should parse schema and update params when schema changes', async () => {
      const user = userEvent.setup()
      parseParamsSchemaMock.mockResolvedValueOnce({
        credentials_schema: [],
        parameters_schema: [
          {
            author: '',
            openapi: {},
            operation_id: 'newOp',
            summary: 'New operation',
            method: 'POST',
            server_url: 'https://api.example.com/new',
            parameters: [],
          },
        ],
        schema_type: 'swagger',
        warning: {},
      })

      renderModal()

      const schemaInput = screen.getByPlaceholderText('tools.createTool.schemaPlaceHolder')
      await user.clear(schemaInput)
      await user.click(schemaInput)
      await user.paste('{"swagger": "2.0"}')

      await waitFor(() => {
        expect(parseParamsSchemaMock).toHaveBeenCalledWith({
          body: { schema: '{"swagger": "2.0"}' },
        })
      })

      await waitFor(() => {
        expect(screen.getByText('newOp')).toBeInTheDocument()
      })
    })

    it('should handle schema parse error and reset params', async () => {
      const user = userEvent.setup()
      parseParamsSchemaMock.mockRejectedValueOnce(new Error('Parse error'))
      renderModal({
        payload: {
          provider: 'provider',
          credentials: { auth_type: AuthType.none },
          schema_type: 'openapi',
          schema: '{}',
          icon: { content: '🔧', background: '#fff' },
          tools: [
            {
              operation_id: 'previousOp',
              summary: 'Previous operation',
              method: 'GET',
              server_url: 'https://example.com',
              parameters: [],
            },
          ],
        },
      })
      expect(screen.getByText('previousOp')).toBeInTheDocument()

      const schemaInput = screen.getByPlaceholderText('tools.createTool.schemaPlaceHolder')
      await user.clear(schemaInput)
      await user.click(schemaInput)
      await user.paste('invalid schema')

      await waitFor(() => {
        expect(parseParamsSchemaMock).toHaveBeenCalledWith({ body: { schema: 'invalid schema' } })
      })

      await waitFor(() => expect(screen.queryByText('previousOp')).not.toBeInTheDocument())
    })
  })

  // Tests for Icon Section
  describe('Icon Section', () => {
    it('saves the confirmed icon without submitting the collection from the picker', async () => {
      const user = userEvent.setup()
      const client = new QueryClient()
      client.setQueryData(emojiCatalogOptions.queryKey, [])
      render(<CustomCollectionSheet onSave={mockOnSave} />, { queryClient: client })
      await user.type(
        screen.getByPlaceholderText('tools.createTool.toolNamePlaceHolder'),
        'provider',
      )
      fireEvent.change(screen.getByPlaceholderText('tools.createTool.schemaPlaceHolder'), {
        target: { value: '{}' },
      })
      await waitFor(() =>
        expect(parseParamsSchemaMock).toHaveBeenCalledWith({ body: { schema: '{}' } }),
      )
      await user.click(screen.getByRole('button', { name: 'tools.createTool.changeIcon' }))
      await user.click(screen.getByRole('radio', { name: 'app.iconPicker.color.green' }))
      await user.click(screen.getByRole('button', { name: 'app.iconPicker.ok' }))
      expect(mockOnSave).not.toHaveBeenCalled()
      await waitFor(() =>
        expect(
          screen.queryByRole('dialog', { name: 'app.iconPicker.title' }),
        ).not.toBeInTheDocument(),
      )
      await user.click(screen.getByRole('button', { name: 'common.operation.save' }))
      expect(mockOnSave).toHaveBeenCalledExactlyOnceWith(
        expect.objectContaining({ icon: { content: '🕵️', background: '#F3FEE7' } }),
      )
      client.clear()
    })
  })

  // Tests for Credentials Modal

  // Tests for Test API Modal
  describe('Test API Modal', () => {
    const payloadWithTools = {
      provider: 'test-provider',
      credentials: { auth_type: AuthType.none },
      schema_type: 'openapi',
      schema: '{}',
      icon: { content: '🔧', background: '#FFCC00' },
      tools: [
        {
          operation_id: 'testOp',
          summary: 'Test operation',
          method: 'POST',
          server_url: 'https://api.example.com/test',
          parameters: [],
        },
        {
          operation_id: 'secondOp',
          summary: 'Second operation',
          method: 'GET',
          server_url: 'https://api.example.com/second',
          parameters: [],
        },
      ],
    }

    it('opens the API tester via SheetTrigger without submitting the collection, and restores focus on close', async () => {
      const user = userEvent.setup()
      previewToolApiMock.mockResolvedValueOnce({ result: 'preview ok' })
      renderModal({ payload: payloadWithTools })

      const firstRow = screen.getByRole('row', { name: /testOp/ })
      const firstTestButton = within(firstRow).getByRole('button', {
        name: 'tools.createTool.availableTools.test',
      })
      await user.click(firstTestButton)

      const testDialog = await screen.findByRole('dialog', { name: 'tools.test.title testOp' })
      expect(within(testDialog).getByRole('status')).toHaveTextContent(
        'tools.test.testResultPlaceholder',
      )
      expect(mockOnSave).not.toHaveBeenCalled()

      await user.click(within(testDialog).getByRole('button', { name: 'tools.test.title' }))
      await waitFor(() => {
        expect(within(testDialog).getByRole('status')).toHaveTextContent('preview ok')
      })
      expect(mockOnSave).not.toHaveBeenCalled()

      await user.click(within(testDialog).getByRole('button', { name: 'common.operation.close' }))
      await waitFor(() => {
        expect(
          screen.queryByRole('dialog', { name: 'tools.test.title testOp' }),
        ).not.toBeInTheDocument()
      })
      expect(mockOnOpenChange).not.toHaveBeenCalled()
      expect(mockOnSave).not.toHaveBeenCalled()
      expect(firstTestButton).toHaveFocus()

      const secondRow = screen.getByRole('row', { name: /secondOp/ })
      const secondTestButton = within(secondRow).getByRole('button', {
        name: 'tools.createTool.availableTools.test',
      })
      await user.click(secondTestButton)
      const secondTestDialog = await screen.findByRole('dialog', {
        name: 'tools.test.title secondOp',
      })
      expect(within(secondTestDialog).getByRole('status')).toHaveTextContent(
        'tools.test.testResultPlaceholder',
      )
    })

    it('should display tool information in the table', () => {
      renderModal({ payload: payloadWithTools })

      expect(screen.getByText('testOp')).toBeInTheDocument()
      expect(screen.getByText('Test operation')).toBeInTheDocument()
      expect(screen.getByText('POST')).toBeInTheDocument()
    })
  })

  // Tests for Privacy Policy and Custom Disclaimer
  describe('Privacy Policy and Custom Disclaimer', () => {
    it('should include privacy policy and custom disclaimer in save payload', async () => {
      const user = userEvent.setup()
      renderModal()

      const providerInput = screen.getByPlaceholderText('tools.createTool.toolNamePlaceHolder')
      await user.clear(providerInput)
      await user.click(providerInput)
      await user.paste('test-provider')

      const schemaInput = screen.getByPlaceholderText('tools.createTool.schemaPlaceHolder')
      await user.clear(schemaInput)
      await user.click(schemaInput)
      await user.paste('{}')

      const privacyInput = screen.getByPlaceholderText('tools.createTool.privacyPolicyPlaceholder')
      await user.clear(privacyInput)
      await user.click(privacyInput)
      await user.paste('https://privacy.example.com')

      const disclaimerInput = screen.getByPlaceholderText(
        'tools.createTool.customDisclaimerPlaceholder',
      )
      await user.clear(disclaimerInput)
      await user.click(disclaimerInput)
      await user.paste('My disclaimer')

      await waitFor(() => {
        expect(parseParamsSchemaMock).toHaveBeenCalledWith({ body: { schema: '{}' } })
      })

      await act(async () => {
        await user.click(screen.getByText('common.operation.save'))
      })

      await waitFor(() => {
        expect(mockOnSave).toHaveBeenCalledWith(
          expect.objectContaining({
            privacy_policy: 'https://privacy.example.com',
            custom_disclaimer: 'My disclaimer',
          }),
        )
      })
    })
  })

  // Tests for Props

  // Tests for getPath helper function
  describe('URL Path Extraction', () => {
    const payloadWithVariousUrls = (serverUrl: string) => ({
      provider: 'test-provider',
      credentials: { auth_type: AuthType.none },
      schema_type: 'openapi',
      schema: '{}',
      icon: { content: '🔧', background: '#FFCC00' },
      tools: [
        {
          operation_id: 'testOp',
          summary: 'Test',
          method: 'GET',
          server_url: serverUrl,
          parameters: [],
        },
      ],
    })

    it('should extract path from full URL', () => {
      renderModal({ payload: payloadWithVariousUrls('https://api.example.com/users/list') })

      expect(screen.getByText('/users/list')).toBeInTheDocument()
    })

    it('should handle URL with encoded characters', () => {
      renderModal({ payload: payloadWithVariousUrls('https://api.example.com/users%20list') })

      expect(screen.getByText('/users list')).toBeInTheDocument()
    })

    it('should handle invalid URL by returning the original string', () => {
      renderModal({ payload: payloadWithVariousUrls('not-a-valid-url') })

      // Should show the original string
      // Should show the original string
      expect(screen.getByText('not-a-valid-url')).toBeInTheDocument()
    })
  })

  // Tests for Schema spec link
  describe('Schema Spec Link', () => {
    it('should render swagger spec link', () => {
      renderModal()

      const link = screen.getByText('tools.createTool.viewSchemaSpec')
      expect(link.closest('a')).toHaveAttribute('href', 'https://swagger.io/specification/')
      expect(link.closest('a')).toHaveAttribute('target', '_blank')
    })
  })
})
