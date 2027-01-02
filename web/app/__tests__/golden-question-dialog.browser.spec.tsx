import { Dialog, DialogContent, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { GoldenQuestionDialogContent } from '@/features/new-rag/quality/golden-question-dialog'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'

const longSaveError =
  'Save failed because the knowledge space has reached its maximum number of active golden questions for the current plan. Archive or delete some golden questions, or upgrade the plan, and then try again.'

function DialogHarness({ saveError = 'Save failed' }: { saveError?: string }) {
  const [error, setError] = useState<string>()
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          mutations: { retry: false },
          queries: { retry: false },
        },
      }),
  )

  return (
    <QueryClientProvider client={queryClient}>
      <Dialog
        disablePointerDismissal
        onOpenChange={(open) => {
          if (!open) setError(undefined)
        }}
      >
        <DialogTrigger render={<button type="button" />}>Open dialog</DialogTrigger>
        <DialogContent className="w-140">
          <GoldenQuestionDialogContent
            initialValue={{
              annotation: '',
              expectedEvidenceIds: [],
              matchPolicy: 'all',
              question: 'What is the refund policy?',
              tags: [],
            }}
            knowledgeSpaceId="space-1"
            mode="edit"
            error={error}
            onSubmit={async () => setError(saveError)}
          />
        </DialogContent>
      </Dialog>
    </QueryClientProvider>
  )
}

function scrollContainerOf(element: Element) {
  let current = element.parentElement
  while (current && !['auto', 'scroll'].includes(getComputedStyle(current).overflowY))
    current = current.parentElement
  return current
}

describe('GoldenQuestionDialog browser interactions', () => {
  it('releases page pointer interactions after closing', async () => {
    // Chromium owns overlay hit testing and Base UI's transition cleanup.
    const screen = await render(<DialogHarness />)
    const openButton = screen.getByRole('button', { name: 'Open dialog' })

    await openButton.click()
    await expect
      .element(screen.getByRole('dialog', { name: 'knowledgeQuality.qualityPage.editTitle' }))
      .toBeVisible()
    await screen.getByRole('button', { name: 'knowledgeQuality.qualityPage.closeDialog' }).click()
    await expect
      .element(screen.getByRole('dialog', { name: 'knowledgeQuality.qualityPage.editTitle' }))
      .not.toBeInTheDocument()

    await openButton.click()
    await expect
      .element(screen.getByRole('dialog', { name: 'knowledgeQuality.qualityPage.editTitle' }))
      .toBeVisible()
  })

  it('keeps its actions and save error in view while the fields scroll, and a long error does not squeeze the actions', async () => {
    const { innerHeight, innerWidth } = window
    await page.viewport(800, 400)
    onTestFinished(() => page.viewport(innerWidth, innerHeight))
    const screen = await render(<DialogHarness />)

    await screen.getByRole('button', { name: 'Open dialog' }).click()
    const dialog = screen.getByRole('dialog', { name: 'knowledgeQuality.qualityPage.editTitle' })
    await expect.element(dialog).toBeVisible()
    const dialogRect = dialog.element().getBoundingClientRect()
    const tags = screen.getByPlaceholder('knowledgeQuality.qualityPage.tagsPlaceholder')
    expect(tags.element().getBoundingClientRect().top).toBeGreaterThan(dialogRect.bottom)

    await screen.getByRole('button', { name: 'knowledgeQuality.qualityPage.save' }).click()
    const alert = screen.getByRole('alert')
    await expect.element(alert).toHaveTextContent('Save failed')
    const cancel = screen.getByRole('button', { name: 'knowledgeQuality.qualityPage.cancel' })
    const cancelWidth = cancel.element().getBoundingClientRect().width
    expect(alert.element().getBoundingClientRect().bottom).toBeLessThanOrEqual(dialogRect.bottom)
    const saveRect = screen
      .getByRole('button', { name: 'knowledgeQuality.qualityPage.save' })
      .element()
      .getBoundingClientRect()
    expect(saveRect.bottom).toBeLessThanOrEqual(dialogRect.bottom)
    const fieldsScroller = scrollContainerOf(tags.element())
    expect(fieldsScroller).not.toBe(dialog.element())
    expect(fieldsScroller?.scrollHeight).toBeGreaterThan(fieldsScroller!.clientHeight)
    expect(fieldsScroller).not.toContainElement(alert.element())

    await screen.rerender(<DialogHarness saveError={longSaveError} />)
    await screen.getByRole('button', { name: 'knowledgeQuality.qualityPage.save' }).click()
    await expect.element(alert).toHaveTextContent(longSaveError)
    expect(cancel.element().getBoundingClientRect().width).toBeCloseTo(cancelWidth, 0)
  })

  it('keeps the draft open when the backdrop is pressed', async () => {
    const screen = await render(<DialogHarness />)

    await screen.getByRole('button', { name: 'Open dialog' }).click()
    const question = screen.getByPlaceholder('knowledgeQuality.qualityPage.questionPlaceholder')
    await question.fill('Edited draft question')
    // The backdrop has no accessible role, so press the page corner it covers. `force` only skips
    // the actionability check; the real mouse event still hit-tests onto the backdrop.
    await userEvent.click(document.body, { force: true, position: { x: 4, y: 4 } })

    await expect
      .element(screen.getByRole('dialog', { name: 'knowledgeQuality.qualityPage.editTitle' }))
      .toBeVisible()
    await expect.element(question).toHaveValue('Edited draft question')
  })
})

beforeEach(() => {
  onTestFinished(guardUnexpectedFetch())
})
