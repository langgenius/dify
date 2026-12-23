import { Dialog, DialogPopup, DialogPortal } from '@langgenius/dify-ui/dialog'
import { useState } from 'react'
import { page } from 'vite-plus/test/browser'
import { renderFeature } from '@/app/components/base/features/new-feature-panel/__tests__/feature-browser-test-env'
import { AppToaster } from '@/app/notifications/app-toaster'
import { consoleQuery } from '@/service/console'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { setupFakeApi } from '@/test/fake-api'
import { createTestQueryClient } from '@/test/query-client'
import AddAnswerAnnotationButton from '../add-answer-annotation-button'

// The contract requires a UUID app id.
const appId = '4d5e6f7a-8b9c-4d0e-8f1a-2b3c4d5e6f7a'
const annotationId = '7a8b9c0d-1e2f-4a3b-8c4d-5e6f7a8b9c0d'
vi.unmock('react-i18next')

const fake = setupFakeApi(() => ({
  console: {
    apps: { byAppId: { annotations: { post: () => ({ id: annotationId }) } } },
    // Adding an annotation refreshes the quota the button reads.
    features: {
      get: () => createFeaturesFixture({ annotation_quota_limit: { size: 6, limit: 100 } }),
    },
  },
}))
beforeEach(async () => {
  await page.viewport(1100, 800)
})

function Answer({ answer = 'test answer' }: { answer?: string }) {
  const [added, setAdded] = useState('')
  return (
    <>
      <output aria-label="Added annotation">{added}</output>
      <AddAnswerAnnotationButton
        appId={appId}
        messageId="msg-1"
        query="test query"
        answer={answer}
        onAdded={(id, author) => setAdded(`${id}:${author}`)}
      />
      <AppToaster timeout={0} />
    </>
  )
}

it('creates an annotation from the answer and displays the returned identity and success', async () => {
  const { screen, rerender } = await renderFeature(
    <Answer answer="" />,
    {},
    {
      systemFeatures: { deployment_edition: 'CLOUD' },
      features: { annotation_quota_limit: { size: 5, limit: 100 } },
    },
  )
  await expect
    .element(screen.getByRole('button', { name: 'Add annotation' }))
    .not.toBeInTheDocument()
  await rerender(<Answer />)
  await screen.getByRole('button', { name: 'Add annotation' }).click()
  await expect
    .element(screen.getByRole('status', { name: 'Added annotation' }))
    .toHaveTextContent(`${annotationId}:`)
  await expect.element(screen.getByRole('dialog', { name: 'Action succeeded' })).toBeVisible()
  expect(fake.console.apps.byAppId.annotations.post).toHaveBeenCalledExactlyOnceWith({
    params: { app_id: appId },
    body: { message_id: 'msg-1', question: 'test query', answer: 'test answer' },
  })
})

it('marks the cached annotation list and export stale after adding from the answer', async () => {
  const queryClient = createTestQueryClient()
  const listKey = consoleQuery.apps.byAppId.annotations.get.queryKey({
    input: { params: { app_id: appId }, query: { page: 1, limit: 10, keyword: '' } },
  })
  const exportKey = consoleQuery.apps.byAppId.annotations.export.get.queryKey({
    input: { params: { app_id: appId } },
  })
  queryClient.setQueryData(listKey, { data: [], total: 0, has_more: false, limit: 10, page: 1 })
  queryClient.setQueryData(exportKey, { data: [] })
  const { screen } = await renderFeature(
    <Answer />,
    {},
    {
      queryClient,
      systemFeatures: { deployment_edition: 'CLOUD' },
      features: { annotation_quota_limit: { size: 5, limit: 100 } },
    },
  )
  await screen.getByRole('button', { name: 'Add annotation' }).click()
  await expect
    .element(screen.getByRole('status', { name: 'Added annotation' }))
    .toHaveTextContent(`${annotationId}:`)
  await expect.poll(() => queryClient.getQueryState(listKey)?.isInvalidated).toBe(true)
  expect(queryClient.getQueryState(exportKey)?.isInvalidated).toBe(true)
})

it('dims the conversation behind the nested annotation limit dialog and restores trigger focus', async () => {
  const { screen } = await renderFeature(
    <Dialog defaultOpen modal={false}>
      <DialogPortal>
        <DialogPopup aria-label="Conversation details">
          <Answer />
        </DialogPopup>
      </DialogPortal>
    </Dialog>,
    {},
    {
      systemFeatures: { deployment_edition: 'CLOUD' },
      currentWorkspace: { role: 'owner' },
      features: { annotation_quota_limit: { size: 100, limit: 100 } },
    },
  )
  const colorProbe = document.createElement('div')
  colorProbe.style.backgroundColor = 'var(--color-background-overlay)'
  document.body.append(colorProbe)
  const backdropColor = getComputedStyle(colorProbe).backgroundColor
  colorProbe.remove()
  const cornerBackground = () =>
    getComputedStyle(document.elementFromPoint(4, 4) ?? document.documentElement).backgroundColor
  expect(backdropColor).not.toBe('rgba(0, 0, 0, 0)')
  expect(cornerBackground()).not.toBe(backdropColor)

  const conversation = screen.getByRole('dialog', { name: 'Conversation details' })
  const trigger = conversation.getByRole('button', { name: 'Add annotation' })
  await trigger.click()
  const dialog = screen.getByRole('dialog', { name: 'Annotation limit reached' })
  await expect
    .element(dialog)
    .toHaveAccessibleDescription(
      'This workspace has reached the annotation limit for its current plan. Upgrade to add more annotations.',
    )
  await expect.element(dialog.getByRole('button', { name: 'Upgrade plan' })).toBeEnabled()
  await expect.poll(cornerBackground, { timeout: 1500 }).toBe(backdropColor)
  expect(fake.console.apps.byAppId.annotations.post).not.toHaveBeenCalled()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.poll(cornerBackground).not.toBe(backdropColor)
  await expect.element(trigger).toHaveFocus()
})
