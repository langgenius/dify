import type { DifyWorld } from '../../support/world.ts'
import { Then, When } from '@cucumber/cucumber'
import { expect } from '@playwright/test'
import { adminCredentials } from '../../../fixtures/auth.ts'
import { e2eBrowser } from '../../../test-env.ts'

const getAccountMenuTrigger = (world: DifyWorld) =>
  world.getPage().getByRole('button', { name: 'Account' })

const getCreateAppMenuTrigger = (world: DifyWorld) =>
  world.getPage().getByRole('main').getByRole('button', { name: 'Create', exact: true })

const getNextFocusableKey = () => (e2eBrowser === 'webkit' ? 'Alt+Tab' : 'Tab')

When(
  'I focus and activate the skip navigation link with the keyboard',
  async function (this: DifyWorld) {
    const page = this.getPage()
    const skipLink = page.getByRole('link', { name: 'Skip to main content' })

    await page.keyboard.press(getNextFocusableKey())
    await expect(skipLink).toBeFocused()
    await page.keyboard.press('Enter')
    await expect(page).toHaveURL(/#main-content$/)
  },
)

Then(
  'tabbing next should move keyboard focus into the console main content',
  async function (this: DifyWorld) {
    const page = this.getPage()
    const main = page.getByRole('main')

    await page.keyboard.press(getNextFocusableKey())
    await expect(main.locator(':focus')).toBeVisible()
  },
)

When('I complete the sign-in form using only the keyboard', async function (this: DifyWorld) {
  const page = this.getPage()
  const email = page.getByLabel('Email address')
  const password = page.getByLabel('Password', { exact: true })
  const showPassword = page.getByRole('button', { name: 'Show password' })
  const submit = page.getByRole('button', { name: 'Sign in' })

  await expect(email).toBeVisible()
  for (let tabPresses = 0; tabPresses < 10; tabPresses += 1) {
    await page.keyboard.press('Tab')
    if (await email.evaluate((element) => element === document.activeElement)) break
  }
  await expect(email).toBeFocused()
  await page.keyboard.insertText(adminCredentials.email)

  await page.keyboard.press('Tab')
  await expect(password).toBeFocused()
  await page.keyboard.insertText(adminCredentials.password)

  await page.keyboard.press('Tab')
  await expect(showPassword).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(submit).toBeFocused()
  await page.keyboard.press('Enter')
})

When('I open and close the account menu using the keyboard', async function (this: DifyWorld) {
  const page = this.getPage()
  const trigger = getAccountMenuTrigger(this)

  await expect(trigger).toBeEnabled()
  await trigger.press('Enter')
  await expect(trigger).toHaveAttribute('aria-expanded', 'true')
  await page.keyboard.press('Escape')
  await expect(trigger).toHaveAttribute('aria-expanded', 'false')
})

Then('the account menu trigger should regain keyboard focus', async function (this: DifyWorld) {
  await expect(getAccountMenuTrigger(this)).toBeFocused()
})

When('I open and close the create app menu using the keyboard', async function (this: DifyWorld) {
  const page = this.getPage()
  const trigger = getCreateAppMenuTrigger(this)

  await expect(page.getByRole('heading', { name: 'Build your first App' })).toBeVisible()
  await trigger.press('Enter')
  await expect(trigger).toHaveAttribute('aria-expanded', 'true')
  await page.keyboard.press('Escape')
  await expect(trigger).toHaveAttribute('aria-expanded', 'false')
})

Then('the create app menu trigger should regain keyboard focus', async function (this: DifyWorld) {
  await expect(getCreateAppMenuTrigger(this)).toBeFocused()
})
