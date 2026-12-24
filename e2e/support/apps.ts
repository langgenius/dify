import type { Page } from '@playwright/test'
import { expect } from '@playwright/test'

const getExpectOptions = (timeout?: number) => (timeout === undefined ? undefined : { timeout })

export const waitForAppsConsole = async (page: Page, timeout?: number) => {
  const options = getExpectOptions(timeout)

  await expect(page).toHaveURL(/\/apps(?:\?.*)?$/, options)
  await expect(page.getByRole('heading', { name: 'Studio', exact: true })).toBeVisible(options)
  await expect(page.getByRole('status', { name: 'Loading' })).toBeHidden(options)
}

export const openBlankAppCreation = async (page: Page) => {
  const createFromBlankButton = page.getByRole('button', { name: 'Create from Blank' }).first()
  const createButton = page.getByRole('button', { name: 'Create', exact: true })

  await expect(createFromBlankButton.or(createButton).first()).toBeVisible()
  if (await createFromBlankButton.isVisible()) {
    await createFromBlankButton.click()
    return
  }

  await createButton.click()
  await page.getByRole('menuitem', { name: 'Create from Blank' }).click()
}
