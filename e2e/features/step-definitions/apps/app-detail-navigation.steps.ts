import type { DifyWorld } from '../../support/world.ts'
import { Then, When } from '@cucumber/cucumber'
import { expect } from '@playwright/test'
import { getHiddenContent, recordHiddenContent } from '../../../support/hidden-content.ts'

When('I navigate to the app access point page', async function (this: DifyWorld) {
  const appId = this.createdAppIds.at(-1)
  await this.getPage().goto(`/app/${appId}/access-point`)
})

When('I load the app logs page directly', async function (this: DifyWorld) {
  const page = this.getPage()
  await recordHiddenContent(page)
  await page.goto(`/app/${this.createdAppIds.at(-1)}/logs`)
})

Then(
  'the app logs page should finish loading without hiding shown content',
  async function (this: DifyWorld) {
    const page = this.getPage()
    await expect(page.getByRole('main').getByRole('heading', { name: 'Logs' })).toBeVisible()
    await expect(page.getByRole('link', { name: 'Logs' })).toBeVisible()
    expect(await getHiddenContent(page)).toEqual([])
  },
)
