import type { Credential, ModelProvider } from '../../declarations'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { screen } from '@testing-library/react'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import { ConfigurationMethodEnum } from '../../declarations'
import ModelModal from '../index'

let mockLanguage = 'en_US'
let mockAvailableCredentials: Credential[] | undefined = []
let mockDeleteCredentialId: string | null = null

const mockCloseConfirmDelete = vi.fn()
const mockHandleConfirmDelete = vi.fn()

vi.mock('../../model-auth/hooks/use-credential-data', () => ({
  useCredentialData: () => ({
    isLoading: false,
    credentialData: {
      credentials: {},
      available_credentials: mockAvailableCredentials,
    },
  }),
}))

vi.mock('../../model-auth/hooks/use-auth', () => ({
  useAuth: () => ({
    handleSaveCredential: vi.fn(),
    handleConfirmDelete: mockHandleConfirmDelete,
    deleteCredentialId: mockDeleteCredentialId,
    closeConfirmDelete: mockCloseConfirmDelete,
    openConfirmDelete: vi.fn(),
    doingAction: false,
    doingActionRef: { current: false },
    handleActiveCredential: vi.fn(),
  }),
}))

vi.mock('../../model-auth/hooks/use-model-form-schemas', () => ({
  useModelFormSchemas: () => ({
    formSchemas: [],
    formValues: {},
    modelNameAndTypeFormSchemas: [],
  }),
}))

vi.mock('@/hooks/use-i18n', () => ({
  useRenderI18nObject: () => (value: Record<string, string>) => value[mockLanguage] || value.en_US,
}))

vi.mock('../../hooks', () => ({
  useLanguage: () => mockLanguage,
}))

const createProvider = (overrides: Partial<ModelProvider> = {}): ModelProvider =>
  ({
    provider: 'openai',
    label: { en_US: 'OpenAI', zh_Hans: 'OpenAI' },
    help: {
      title: { en_US: 'Help', zh_Hans: '帮助' },
      url: { en_US: 'https://example.com', zh_Hans: 'https://example.cn' },
    },
    icon_small: { en_US: '', zh_Hans: '' },
    supported_model_types: [],
    configurate_methods: [],
    provider_credential_schema: { credential_form_schemas: [] },
    model_credential_schema: {
      model: {
        label: { en_US: 'Model', zh_Hans: '模型' },
        placeholder: { en_US: 'Select', zh_Hans: '选择' },
      },
      credential_form_schemas: [],
    },
    custom_configuration: {
      status: 'active',
      available_credentials: [],
      custom_models: [],
      can_added_models: [],
    },
    system_configuration: {
      enabled: true,
      current_quota_type: 'trial',
      quota_configurations: [],
    },
    allow_custom_token: true,
    ...overrides,
  }) as unknown as ModelProvider

describe('ModelModal dialog branches', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockLanguage = 'en_US'
    mockAvailableCredentials = []
    mockDeleteCredentialId = null
  })

  it('should hide the help link when provider help is missing', () => {
    render(
      <Dialog defaultOpen>
        <DialogContent>
          <ModelModal
            provider={createProvider({ help: undefined })}
            configurateMethod={ConfigurationMethodEnum.predefinedModel}
            onSuccess={vi.fn()}
          />
        </DialogContent>
      </Dialog>,
    )

    expect(screen.queryByRole('link', { name: 'Help' })).not.toBeInTheDocument()
  })

  it('should prevent navigation when help text exists without a help url', () => {
    mockLanguage = 'zh_Hans'

    render(
      <Dialog defaultOpen>
        <DialogContent>
          <ModelModal
            provider={createProvider({
              help: {
                title: { en_US: 'English Help' },
                url: '' as unknown as NonNullable<ModelProvider['help']>['url'],
              } as ModelProvider['help'],
            })}
            configurateMethod={ConfigurationMethodEnum.predefinedModel}
            onSuccess={vi.fn()}
          />
        </DialogContent>
      </Dialog>,
    )

    const link = screen.getByText('English Help').closest('a')
    const clickEvent = new MouseEvent('click', { bubbles: true, cancelable: true })
    expect(link).not.toBeNull()
    link!.dispatchEvent(clickEvent)

    expect(clickEvent.defaultPrevented).toBe(true)
  })

  it('should fall back to localized and english help urls when titles are missing', () => {
    mockLanguage = 'zh_Hans'
    const { rerender } = render(
      <Dialog defaultOpen>
        <DialogContent>
          <ModelModal
            provider={createProvider({
              help: {
                url: { zh_Hans: 'https://example.cn', en_US: 'https://example.com' },
              } as ModelProvider['help'],
            })}
            configurateMethod={ConfigurationMethodEnum.predefinedModel}
            onSuccess={vi.fn()}
          />
        </DialogContent>
      </Dialog>,
    )

    expect(
      screen.getByRole('link', { name: 'https://example.cn common.operation.opensInNewTab' }),
    ).toHaveAttribute('href', 'https://example.cn')

    rerender(
      <Dialog defaultOpen>
        <DialogContent>
          <ModelModal
            provider={createProvider({
              help: {
                url: { en_US: 'https://example.com' },
              } as ModelProvider['help'],
            })}
            configurateMethod={ConfigurationMethodEnum.predefinedModel}
            onSuccess={vi.fn()}
          />
        </DialogContent>
      </Dialog>,
    )

    const link = screen.getByRole('link', {
      name: 'https://example.com common.operation.opensInNewTab',
    })
    const clickEvent = new MouseEvent('click', { bubbles: true, cancelable: true })
    link.dispatchEvent(clickEvent)

    expect(link).toHaveAttribute('href', 'https://example.com')
    expect(clickEvent.defaultPrevented).toBe(false)
  })
})
