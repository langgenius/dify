import { noop } from '@tanstack/react-query'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { render } from 'vitest-browser-react'
import { chatAnnotationControls } from '@/app/components/app/annotation/chat-controls'
import HeaderOptions from '@/app/components/app/annotation/header-opts'
import Operation from '@/app/components/base/chat/chat/answer/operation'
import { ChatContextProvider } from '@/app/components/base/chat/chat/context-provider'
import appAnnotation from '@/i18n/locales/en-US/app-annotation.json'
import appDebug from '@/i18n/locales/en-US/app-debug.json'
import appLog from '@/i18n/locales/en-US/app-log.json'
import billing from '@/i18n/locales/en-US/billing.json'
import common from '@/i18n/locales/en-US/common.json'
import { TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createChatAnnotationFixture, createChatConfigFixture } from '@/test/fixtures/chat'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'

vi.unmock('react-i18next')

const question = 'How can I change my email address?'
const content = 'Open your account settings.'
const annotation = {
  ...createChatAnnotationFixture(content),
  id: '019a0000-0000-7000-8000-000000000002',
}

setupFakeApi({
  console: {
    apps: {
      byAppId: {
        annotations: {
          export: { get: () => ({ data: [{ id: annotation.id, question, answer: content }] }) },
        },
      },
    },
  },
})

async function createEnglishI18n() {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { appAnnotation, appDebug, appLog, billing, common } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  return i18n
}

async function renderHeader(role: 'normal' | 'owner' | 'admin') {
  const { wrapper: QueryProvider } = createConsoleQueryWrapper({
    currentWorkspace: { role },
    features: { annotation_quota_limit: { size: 10, limit: 10 } },
    systemFeatures: { deployment_edition: 'CLOUD' },
  })
  const { wrapper: UrlState } = createNuqsTestWrapper()
  const i18n = await createEnglishI18n()
  return render(
    <QueryProvider>
      <UrlState>
        <I18nextProvider i18n={i18n}>
          <HeaderOptions appId={TEST_APP_ID} onAdded={noop} />
        </I18nextProvider>
      </UrlState>
    </QueryProvider>,
  )
}

it('shows the member annotation limit dialog from both restricted creation actions', async () => {
  const screen = await renderHeader('normal')
  const quotaDialog = screen.getByRole('dialog', { name: 'Annotation limit reached' })
  const cancelButton = quotaDialog.getByRole('button', { name: 'Cancel' })
  const addAnnotation = screen.getByRole('button', { name: 'Add Annotation' })
  await expect.element(addAnnotation).toHaveAttribute('aria-haspopup', 'dialog')
  await addAnnotation.click()
  await expect
    .element(quotaDialog)
    .toHaveAccessibleDescription(
      'This workspace has reached the annotation limit for its current plan. Ask the workspace owner or an admin to upgrade the plan.',
    )
  await expect
    .element(quotaDialog.getByRole('button', { name: 'Upgrade plan' }))
    .not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('dialog', { name: 'Add Annotation Reply', includeHidden: true }))
    .not.toBeInTheDocument()
  await cancelButton.click()
  await expect.element(quotaDialog).not.toBeInTheDocument()
  await expect.element(addAnnotation).toHaveFocus()

  const menuTrigger = screen.getByRole('button', { name: 'More' })
  await menuTrigger.click()
  const menu = screen.getByRole('menu')
  await expect.element(menu.getByRole('menuitem', { name: 'Bulk Export' })).toBeVisible()
  await expect.element(menu.getByRole('menuitem', { name: 'Delete All' })).toBeVisible()
  await menu.getByRole('menuitem', { name: 'Bulk Import' }).click()
  await expect.element(quotaDialog).toBeVisible()
  await expect.element(screen.getByRole('menu', { includeHidden: true })).not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('dialog', { name: 'Bulk Import', includeHidden: true }))
    .not.toBeInTheDocument()
  await cancelButton.click()
  await expect.element(quotaDialog).not.toBeInTheDocument()
  await expect.element(menuTrigger).toHaveFocus()
})

it.each(['owner', 'admin'] as const)(
  'offers an upgrade in the annotation limit dialog for an %s',
  async (role) => {
    const screen = await renderHeader(role)
    await screen.getByRole('button', { name: 'Add Annotation' }).click()

    const quotaDialog = screen.getByRole('dialog', { name: 'Annotation limit reached' })
    await expect
      .element(quotaDialog)
      .toHaveAccessibleDescription(
        'This workspace has reached the annotation limit for its current plan. Upgrade to add more annotations.',
      )
    await expect.element(quotaDialog.getByRole('button', { name: 'Cancel' })).toBeVisible()
    await expect.element(quotaDialog.getByRole('button', { name: 'Upgrade plan' })).toBeEnabled()
  },
)

it('opens the limit dialog from chat answers and keeps existing annotations editable', async () => {
  const { wrapper: QueryProvider } = createConsoleQueryWrapper({
    currentWorkspace: { role: 'normal' },
    features: { annotation_quota_limit: { size: 10, limit: 10 } },
    systemFeatures: { deployment_edition: 'CLOUD' },
  })
  const { wrapper: UrlState } = createNuqsTestWrapper()
  const config = createChatConfigFixture({
    appId: TEST_APP_ID,
    supportAnnotation: true,
    annotation_reply: {
      id: 'annotation-settings',
      enabled: true,
      score_threshold: 0.5,
      embedding_model: { embedding_provider_name: '', embedding_model_name: '' },
    },
  })
  const unannotated = { id: 'unannotated-answer', isAnswer: true, content }
  const annotated = { id: 'annotated-answer', isAnswer: true, content, annotation }
  const i18n = await createEnglishI18n()
  const screen = await render(
    <QueryProvider>
      <UrlState>
        <I18nextProvider i18n={i18n}>
          <ChatContextProvider
            chatList={[unannotated, annotated]}
            config={config}
            annotationControls={chatAnnotationControls}
            onAnnotationAdded={noop}
            onAnnotationEdited={noop}
            onAnnotationRemoved={noop}
          >
            {[unannotated, annotated].map((item, index) => (
              <article key={item.id} aria-label={item.id} className="group relative m-4 h-24">
                <p>{item.content}</p>
                <Operation
                  item={item}
                  question={question}
                  index={index}
                  maxSize={300}
                  contentWidth={150}
                  hasWorkflowProcess={false}
                />
              </article>
            ))}
          </ChatContextProvider>
        </I18nextProvider>
      </UrlState>
    </QueryProvider>,
  )

  const unannotatedAnswer = screen.getByRole('article', { name: unannotated.id })
  await unannotatedAnswer.hover()
  const trigger = unannotatedAnswer.getByRole('button', { name: 'Add annotation' })
  await trigger.click()
  const quotaDialog = screen.getByRole('dialog', { name: 'Annotation limit reached' })
  await expect
    .element(quotaDialog)
    .toHaveAccessibleDescription(billing['planLimit.annotationContactAdminDescription'])
  await expect
    .element(quotaDialog.getByRole('button', { name: 'Upgrade plan' }))
    .not.toBeInTheDocument()
  await quotaDialog.getByRole('button', { name: 'Cancel' }).click()
  await expect.element(quotaDialog).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()

  const annotatedAnswer = screen.getByRole('article', { name: annotated.id })
  await annotatedAnswer.hover()
  await annotatedAnswer.getByRole('button', { name: 'Edit annotation' }).click()
  await expect.element(screen.getByRole('dialog', { name: 'Edit Annotation Reply' })).toBeVisible()
})
