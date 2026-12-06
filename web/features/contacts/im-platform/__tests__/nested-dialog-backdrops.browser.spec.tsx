import { zGetWorkspacesCurrentHumanInputV2ChannelProvidersResponse } from '@dify/contracts/api/console/workspaces/zod.gen'
import { QueryClient } from '@tanstack/react-query'
import { createInstance } from 'i18next'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import MenuDialog from '@/app/components/header/account-setting/menu-dialog'
import common from '@/i18n/locales/en-US/common.json'
import contacts from '@/i18n/locales/en-US/contacts.json'
import { seedSystemFeatures } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { installFakeApi } from '@/test/fake-api'
import { ContactsImPlatformRuntimeProvider } from '../composition'
import { ContactsImPlatformManagementSurface } from '../management-surface'
import { channelSummary, emailDetail, imDetail } from './fixtures/channel-client'
import { channel as feishuChannel, providers, syncRun } from './fixtures/http'

// Channel ids are UUIDs in the contract.
const channel = { ...feishuChannel, id: '00000000-0000-4000-8000-000000000001' }
const emailChannel = channelSummary({
  id: '00000000-0000-4000-8000-000000000002',
  kind: 'email',
  provider: 'resend',
})

vi.unmock('react-i18next')

// These surfaces previously lost their scrims when moved under Settings' transparent modal.
// Independent component tests miss that nested-dialog condition. Real rendering must prove
// the modal overlay covers the viewport; no particular radius, spacing or literal color is frozen.
function visibleViewportScrims() {
  const probe = document.createElement('div')
  probe.style.backgroundColor = 'var(--color-background-overlay)'
  document.body.append(probe)
  const overlayColor = getComputedStyle(probe).backgroundColor
  probe.remove()
  return [...document.querySelectorAll<HTMLElement>('body *')].filter((element) => {
    const style = getComputedStyle(element)
    const bounds = element.getBoundingClientRect()
    return (
      overlayColor !== 'rgba(0, 0, 0, 0)' &&
      style.backgroundColor === overlayColor &&
      style.display !== 'none' &&
      style.visibility === 'visible' &&
      Number(style.opacity) > 0 &&
      bounds.left <= 0 &&
      bounds.top <= 0 &&
      bounds.right >= window.innerWidth &&
      bounds.bottom >= window.innerHeight
    )
  }).length
}

async function setup() {
  // Only reads are served: any write from opening or dismissing a surface fails the test.
  onTestFinished(
    installFakeApi({
      console: {
        workspaces: {
          current: {
            humanInput: {
              v2: {
                channelProviders: {
                  get: () =>
                    zGetWorkspacesCurrentHumanInputV2ChannelProvidersResponse.parse(providers),
                },
                channels: {
                  get: () => ({ channels: [channel, emailChannel] }),
                  im: { byChannelId: { get: () => imDetail(channel) } },
                  email: { byChannelId: { get: () => emailDetail(emailChannel) } },
                },
                imSyncRuns: {
                  latest: {
                    get: () => ({ run: syncRun({ channel_id: channel.id }) }),
                    results: {
                      get: ({ query }) => ({
                        data: [],
                        total: 0,
                        limit: query.limit,
                        page: query.page,
                      }),
                    },
                  },
                },
              },
            },
          },
        },
      },
    }),
  )
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { common, contacts } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  seedSystemFeatures(queryClient, { deployment_edition: 'CLOUD' })
  await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <I18nextProvider i18n={i18n}>
        <NuqsTestingAdapter hasMemory>
          <ContactsImPlatformRuntimeProvider
            organization={{
              canManage: true,
              organizationId: 'workspace-1',
              workspaceId: 'workspace-1',
            }}
          >
            <MenuDialog title="Workspace settings" onClose={vi.fn()}>
              <ContactsImPlatformManagementSurface />
            </MenuDialog>
          </ContactsImPlatformRuntimeProvider>
        </NuqsTestingAdapter>
      </I18nextProvider>
    </QueryClientTestProvider>,
  )
  await expect.element(page.getByRole('group', { name: 'Feishu', exact: true })).toBeVisible()
  expect(visibleViewportScrims()).toBe(0)
  return queryClient
}

async function openNestedBackdropPopup({
  open,
  role = 'dialog',
  title,
}: {
  open: () => Promise<void>
  role?: 'dialog' | 'alertdialog'
  title: RegExp
}) {
  await page.viewport(1280, 900)
  const client = await setup()
  await open()
  const popup = page.getByRole(role, { name: title })
  await expect.element(popup).toBeVisible()
  await expect.poll(visibleViewportScrims).toBe(1)
  return { client, popup }
}

async function closeNestedBackdropPopup(popup: ReturnType<typeof page.getByRole>) {
  await userEvent.keyboard('{Escape}')
  await expect.element(popup).not.toBeInTheDocument()
  await expect.poll(visibleViewportScrims).toBe(0)
  await expect
    .element(page.getByRole('dialog', { name: 'Workspace settings', exact: true }))
    .toBeVisible()
}

it.each([
  {
    surface: 'replacement',
    role: 'alertdialog' as const,
    title: /^Replace .+ with .+\?$/,
    open: () =>
      page
        .getByRole('group', { name: 'Slack', exact: true })
        .getByRole('button', { name: 'Slack — Replace' })
        .click(),
  },
  {
    surface: 'deletion',
    role: 'alertdialog' as const,
    title: /^Delete Feishu channel\?$/,
    open: () =>
      page
        .getByRole('group', { name: 'Feishu', exact: true })
        .getByRole('button', { name: 'Delete Feishu' })
        .click(),
  },
  {
    surface: 'sync details',
    role: 'dialog' as const,
    title: /^Sync details$/,
    open: () => page.getByRole('button', { name: 'View details' }).click(),
  },
])(
  'dims Settings behind the nested $surface and removes the scrim when it closes',
  async ({ role, title, open }) => {
    const { client, popup } = await openNestedBackdropPopup({ open, role, title })
    try {
      await expect.element(popup).toBeVisible()
      await closeNestedBackdropPopup(popup)
    } finally {
      client.clear()
    }
  },
)

it('dims Settings behind the nested Email configuration and removes the scrim when it closes', async () => {
  const { client, popup } = await openNestedBackdropPopup({
    title: /^Configure Email$/,
    open: () =>
      page
        .getByRole('group', { name: 'Email', exact: true })
        .getByRole('button', { name: 'Configure Email' })
        .click(),
  })
  try {
    await expect
      .element(popup.getByRole('link', { name: /^Learn more\b/ }))
      .toHaveAttribute(
        'href',
        'https://docs.dify.ai/en/self-host/use-dify/workspace/channels/overview',
      )
    await closeNestedBackdropPopup(popup)
  } finally {
    client.clear()
  }
})

it('dims Settings behind the nested IM configuration and removes the scrim when it closes', async () => {
  const { client, popup } = await openNestedBackdropPopup({
    title: /^Configure Feishu$/,
    open: () =>
      page
        .getByRole('group', { name: 'Feishu', exact: true })
        .getByRole('button', { name: 'Configure Feishu' })
        .click(),
  })
  try {
    await popup.getByRole('button', { name: 'Back' }).click()
    await expect.element(popup.getByLabelText('App ID')).toBeVisible()
    expect(visibleViewportScrims()).toBe(1)
    await closeNestedBackdropPopup(popup)
  } finally {
    client.clear()
  }
})
