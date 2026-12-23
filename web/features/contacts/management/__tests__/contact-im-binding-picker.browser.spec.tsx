import type {
  ChannelSummary,
  ContactImBindingDetail,
  ImIdentity,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { ContactsFeatureContextValue, ContactView } from '../types'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { ContactsManagementProvider } from '../composition'
import { ContactDetailsPanel } from '../contact-details-panel'
import { alice, managerContext } from './fixtures/data'

const aliceIdentity: ImIdentity = {
  id: '01a18a00-0000-7000-8000-000000000101',
  display_name: 'Alice IM',
  provider: 'feishu',
  provider_user_id: 'ou_alice',
  email: 'alice.im@example.com',
  binding_status: 'bound',
}

const bobIdentity: ImIdentity = {
  id: '01a18a00-0000-7000-8000-000000000102',
  display_name: 'Bob IM',
  provider: 'feishu',
  provider_user_id: 'ou_bob',
  email: 'bob.im@example.com',
  binding_status: 'unbound',
}

const carolIdentity: ImIdentity = {
  id: '01a18a00-0000-7000-8000-000000000103',
  display_name: 'Carol IM',
  provider: 'feishu',
  provider_user_id: 'ou_carol',
  email: 'carol.im@example.com',
  binding_status: 'unbound',
}

const aliceBindingDetail: ContactImBindingDetail = {
  id: '01a18a00-0000-7000-8000-000000000201',
  provider: 'feishu',
  scope: 'organization',
  identity: {
    id: aliceIdentity.id,
    display_name: aliceIdentity.display_name ?? null,
    email: aliceIdentity.email ?? null,
    provider_user_id: aliceIdentity.provider_user_id,
  },
}

const feishuChannel: ChannelSummary = {
  id: '01a18a00-0000-7000-8000-000000000301',
  config_version: 'version-1',
  created_at: 1780000000,
  updated_at: 1780000000,
  display_identifier: 'Test Feishu',
  kind: 'im',
  provider: 'feishu',
  status: 'connected',
  status_description: '',
  webhook_url: null,
}

const boundWorkspaceContact: ContactView = {
  ...alice,
  type: 'workspace',
  im_bindings: [
    {
      id: aliceBindingDetail.id,
      provider: aliceBindingDetail.provider,
      scope: aliceBindingDetail.scope,
    },
  ],
  im_binding_details: [aliceBindingDetail],
}

const unboundWorkspaceContact: ContactView = {
  ...alice,
  type: 'workspace',
  im_bindings: [],
  im_binding_details: [],
}

const allIdentities = [aliceIdentity, bobIdentity, carolIdentity]

const fake = setupFakeApi({
  console: {
    workspaces: {
      current: {
        humanInput: {
          v2: {
            channels: {
              get: () => ({ channels: [feishuChannel] }),
            },
            imIdentities: {
              get: (input) => {
                const keyword = input?.query?.keyword?.toLowerCase() ?? ''
                const matches = keyword
                  ? allIdentities.filter((item) =>
                      `${item.display_name ?? ''} ${item.email ?? ''} ${item.provider_user_id}`
                        .toLowerCase()
                        .includes(keyword),
                    )
                  : allIdentities
                return {
                  data: matches,
                  page: input?.query?.page ?? 1,
                  limit: input?.query?.limit ?? 20,
                  total: matches.length,
                }
              },
            },
            contacts: {
              byContactId: {
                imBindings: {
                  put: () => ({ contact: boundWorkspaceContact }),
                },
              },
            },
          },
        },
      },
    },
  },
})

async function renderPanel({
  contact = boundWorkspaceContact,
  context = managerContext,
}: {
  contact?: ContactView
  context?: ContactsFeatureContextValue
} = {}) {
  await page.viewport(1280, 720)
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  const screen = await render(
    <QueryClientProvider client={queryClient}>
      <ContactsManagementProvider context={context}>
        <ContactDetailsPanel
          state={{ status: 'ready', contact }}
          onClose={vi.fn()}
          onEdit={vi.fn()}
          onRemove={vi.fn()}
        />
      </ContactsManagementProvider>
    </QueryClientProvider>,
  )
  return { screen, queryClient }
}

it('closes only the Select popup on Escape without dismissing the parent IM binding dialog', async () => {
  const { screen, queryClient } = await renderPanel()
  try {
    await screen.getByRole('button', { name: /imBinding\.changeTitle.*Feishu/ }).click()

    const editorDialog = screen.getByRole('dialog', { name: /imBinding\.changeTitle.*Feishu/ })
    await expect.element(editorDialog).toBeVisible()

    const trigger = editorDialog.getByRole('combobox', { name: 'contacts.imBinding.contactLabel' })
    await expect.element(trigger).toBeVisible()
    await trigger.click()

    const selectPopup = screen.getByRole('dialog', { name: 'contacts.imBinding.contactLabel' })
    await expect.element(selectPopup).toBeVisible()
    await expect
      .element(selectPopup.getByRole('listbox', { name: 'contacts.imBinding.contactLabel' }))
      .toBeVisible()

    const searchInput = selectPopup.getByRole('searchbox', {
      name: /imBinding\.searchProvider.*Feishu/,
    })
    await expect.element(searchInput).toHaveFocus()
    await searchInput.fill('Bob')
    await expect.element(selectPopup.getByRole('option', { name: /Bob IM/ })).toBeVisible()

    await userEvent.keyboard('{Escape}')

    await expect.element(selectPopup).not.toBeInTheDocument()
    await expect.element(editorDialog).toBeVisible()
    await expect.element(trigger).toHaveFocus()

    await trigger.click()
    await expect.element(selectPopup).toBeVisible()
    await expect
      .element(selectPopup.getByRole('searchbox', { name: /imBinding\.searchProvider.*Feishu/ }))
      .toHaveValue('')

    await userEvent.keyboard('{Escape}')
    await expect.element(selectPopup).not.toBeInTheDocument()
    await expect.element(editorDialog).toBeVisible()

    await userEvent.keyboard('{Escape}')
    await expect.element(editorDialog).not.toBeInTheDocument()
  } finally {
    queryClient.clear()
  }
})

it('filters externally, keeps the selected identity label visible, clears search, and saves the new binding', async () => {
  const { screen, queryClient } = await renderPanel()
  try {
    await screen.getByRole('button', { name: /imBinding\.changeTitle.*Feishu/ }).click()

    const editorDialog = screen.getByRole('dialog', { name: /imBinding\.changeTitle.*Feishu/ })
    const trigger = editorDialog.getByRole('combobox', { name: 'contacts.imBinding.contactLabel' })
    await expect.element(trigger).toMatchTextContent(/Alice IM/)
    await trigger.click()

    const selectPopup = screen.getByRole('dialog', { name: 'contacts.imBinding.contactLabel' })
    const searchInput = selectPopup.getByRole('searchbox', {
      name: /imBinding\.searchProvider.*Feishu/,
    })
    await expect
      .element(selectPopup.getByRole('option', { name: /Alice IM/ }))
      .toHaveAttribute('aria-selected', 'true')

    await searchInput.fill('Bob')
    await expect.element(selectPopup.getByRole('option', { name: /Bob IM/ })).toBeVisible()
    await expect
      .element(selectPopup.getByRole('option', { name: /Alice IM/ }))
      .not.toBeInTheDocument()
    await expect.element(trigger).toMatchTextContent(/Alice IM/)

    await searchInput.fill('no-such-identity')
    await expect
      .element(selectPopup.getByRole('status'))
      .toHaveTextContent('contacts.imBinding.empty')

    await searchInput.fill('')
    await expect.element(selectPopup.getByRole('option', { name: /Bob IM/ })).toBeVisible()
    await selectPopup.getByRole('option', { name: /Bob IM/ }).click()

    await expect.element(selectPopup).not.toBeInTheDocument()
    await expect.element(trigger).toMatchTextContent(/Bob IM/)

    await editorDialog.getByRole('button', { name: 'contacts.imBinding.saveBinding' }).click()
    await expect.element(editorDialog).not.toBeInTheDocument()

    expect(
      fake.console.workspaces.current.humanInput.v2.contacts.byContactId.imBindings.put,
    ).toHaveBeenCalledWith({
      params: { contact_id: alice.id },
      body: { identity_id: bobIdentity.id },
    })
  } finally {
    queryClient.clear()
  }
})

it('shows loading status without empty copy while pending and recovers via Retry after an error', async () => {
  const pendingRequest = hold(fake.console.workspaces.current.humanInput.v2.imIdentities.get)
  const { screen, queryClient } = await renderPanel({ contact: unboundWorkspaceContact })
  try {
    await screen.getByRole('button', { name: 'contacts.imBinding.bind' }).click()
    const editorDialog = screen.getByRole('dialog', { name: /imBinding\.changeTitle.*Feishu/ })
    await editorDialog.getByRole('combobox', { name: 'contacts.imBinding.contactLabel' }).click()

    const selectPopup = screen.getByRole('dialog', { name: 'contacts.imBinding.contactLabel' })
    await pendingRequest.arrived
    await expect
      .element(selectPopup.getByRole('status'))
      .toHaveTextContent('contacts.imBinding.loading')
    await expect.element(selectPopup.getByText('contacts.imBinding.empty')).not.toBeInTheDocument()

    pendingRequest.reject(apiError({ status: 503, message: 'Service unavailable' }))
    await expect
      .element(selectPopup.getByRole('alert'))
      .toHaveTextContent('contacts.imBinding.loadFailed')
    await expect.element(selectPopup.getByText('contacts.imBinding.empty')).not.toBeInTheDocument()

    await selectPopup.getByRole('button', { name: 'contacts.action.retry' }).click()
    await expect.element(selectPopup.getByRole('option', { name: /Bob IM/ })).toBeVisible()
    await expect.element(selectPopup.getByRole('alert')).not.toBeInTheDocument()
  } finally {
    queryClient.clear()
  }
})

it('loads subsequent pages inside the Select popup via Load more', async () => {
  fake.console.workspaces.current.humanInput.v2.imIdentities.get.mockImplementation((input) => {
    const currentPage = input?.query?.page ?? 1
    return {
      data: currentPage === 1 ? [aliceIdentity] : [carolIdentity],
      page: currentPage,
      limit: 1,
      total: 2,
    }
  })

  const { screen, queryClient } = await renderPanel({ contact: unboundWorkspaceContact })
  try {
    await screen.getByRole('button', { name: 'contacts.imBinding.bind' }).click()
    const editorDialog = screen.getByRole('dialog', { name: /imBinding\.changeTitle.*Feishu/ })
    await editorDialog.getByRole('combobox', { name: 'contacts.imBinding.contactLabel' }).click()

    const selectPopup = screen.getByRole('dialog', { name: 'contacts.imBinding.contactLabel' })
    await expect.element(selectPopup.getByRole('option', { name: /Alice IM/ })).toBeVisible()

    const loadMore = selectPopup.getByRole('button', { name: 'contacts.action.loadMore' })
    await expect.element(loadMore).toBeVisible()
    await loadMore.click()

    await expect.element(selectPopup.getByRole('option', { name: /Carol IM/ })).toBeVisible()
    await expect.element(loadMore).not.toBeInTheDocument()

    await selectPopup.getByRole('option', { name: /Carol IM/ }).click()
    await expect.element(selectPopup).not.toBeInTheDocument()
    await expect
      .element(editorDialog.getByRole('combobox', { name: 'contacts.imBinding.contactLabel' }))
      .toMatchTextContent(/Carol IM/)
  } finally {
    queryClient.clear()
  }
})
