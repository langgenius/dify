import { Dialog } from '@langgenius/dify-ui/dialog'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { EmailUpgradeDialogContent } from '../email-upgrade-dialog-content'

it('opens pricing in URL state and applies the public hide action', async () => {
  await page.viewport(1280, 900)
  onTestFinished(guardUnexpectedFetch())
  const { wrapper: Query } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'CLOUD' },
  })
  const { wrapper: UrlState, onUrlUpdate } = createNuqsTestWrapper()
  await render(
    <Query>
      <UrlState>
        <Dialog defaultOpen>
          <EmailUpgradeDialogContent />
        </Dialog>
      </UrlState>
    </Query>,
  )
  await expect
    .element(
      page
        .getByRole('dialog')
        .getByText('workflowHumanInput.nodes.humanInput.deliveryMethod.upgradeTipContent'),
    )
    .toBeVisible()
  await page.getByRole('button', { name: /billing.upgradeBtn.encourageShort/ }).click()
  await expect.poll(() => onUrlUpdate.mock.lastCall?.[0].searchParams.get('pricing')).toBe('open')
  await page
    .getByRole('button', {
      name: 'workflowHumanInput.nodes.humanInput.deliveryMethod.upgradeTipHide',
    })
    .click()
  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
})
