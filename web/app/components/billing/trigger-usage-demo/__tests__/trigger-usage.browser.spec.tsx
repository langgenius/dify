import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import MenuDialog from '@/app/components/header/account-setting/menu-dialog'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { PlanUsageCards } from '../../plan/usage-cards'

it('drills into one app on the peak day and returns to the billing card', async () => {
  const closeSettings = vi.fn()
  const { wrapper } = createConsoleQueryWrapper()
  await render(
    <MenuDialog title="Billing" onClose={closeSettings}>
      <PlanUsageCards
        isCloudEdition
        features={createFeaturesFixture({
          trigger_event: { usage: 42, limit: 1000, reset_date: -1 },
        })}
      />
    </MenuDialog>,
    { wrapper },
  )
  const trigger = page.getByRole('button', {
    name: /common.operation.viewDetails.*billing.usagePage.triggerEvents/,
  })
  await trigger.click()
  const drawer = page.getByRole('dialog', { name: 'billing.usagePage.triggerEvents' })
  await drawer.getByRole('button', { name: /12\/16 · 2,488/ }).click()
  await drawer.getByRole('button', { name: /Order sync.*1,695/ }).click()
  await expect.element(drawer.getByText('1–10 / 1,695')).toBeVisible()
  await drawer.getByRole('button', { name: 'common.pagination.next' }).click()
  await expect.element(drawer.getByText('11–20 / 1,695')).toBeVisible()
  await drawer.getByRole('button', { name: /Order sync.*common.operation.clear/ }).click()
  await expect.element(drawer.getByText('1–10 / 2,488')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(trigger).toHaveFocus()
  expect(closeSettings).not.toHaveBeenCalled()
})
