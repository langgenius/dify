import type { DeliveryMethod } from '../../../types'
import { createInstance } from 'i18next'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { useState } from 'react'
import { I18nextProvider, initReactI18next } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { createNode } from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowBrowserComponent } from '@/app/components/workflow/__tests__/workflow-browser-test-env'
import { BlockEnum } from '@/app/components/workflow/types'
import billing from '@/i18n/locales/en-US/billing.json'
import workflowHumanInput from '@/i18n/locales/en-US/workflow-human-input.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { DeliveryMethodType } from '../../../types'
import MethodSelector from '../method-selector'

vi.unmock('react-i18next')
const i18n = createInstance().use(initReactI18next)

beforeAll(async () => {
  await i18n.init({
    lng: 'en-US',
    fallbackLng: false,
    keySeparator: false,
    resources: { 'en-US': { billing, workflowHumanInput } },
  })
})

const webapp = () => page.getByText('Webapp')
const email = () => page.getByText('Email')
const emailButton = () => page.getByRole('button', { name: /Email/ })

async function renderSelector(initial: DeliveryMethod[] = [], trigger = false) {
  function Caller() {
    const [data, setData] = useState(initial)
    return (
      <>
        <MethodSelector
          data={data}
          onAdd={(method) => setData((previous) => [...previous, method])}
        />
        <output aria-label="Delivery methods">{JSON.stringify(data)}</output>
      </>
    )
  }
  const { queryClient } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'CLOUD' },
    features: { human_input_email_delivery_enabled: !trigger },
  })
  return renderWorkflowBrowserComponent(
    <NuqsTestingAdapter hasMemory>
      <I18nextProvider i18n={i18n}>
        <Caller />
      </I18nextProvider>
    </NuqsTestingAdapter>,
    {
      queryClient,
      initialStoreState: {
        nodes: [
          createNode({
            id: 'entry',
            data: { type: trigger ? BlockEnum.TriggerSchedule : BlockEnum.Start },
          }),
        ],
      },
    },
  )
}

beforeEach(async () => {
  await page.viewport(1280, 900)
  onTestFinished(guardUnexpectedFetch())
})

it('adds both methods with their defaults and reflects additions before another click', async () => {
  await renderSelector()
  await page.getByRole('button', { name: 'Delivery Method' }).click()
  await webapp().click()
  await expect.element(page.getByText('Added')).toBeVisible()
  await email().click()
  await expect.element(page.getByText('Added')).toHaveLength(2)
  const output = page.getByRole('status', { name: 'Delivery methods' })
  await expect.element(output).toBeVisible()
  const methods: DeliveryMethod[] = JSON.parse(output.element().textContent)
  expect(methods).toEqual([
    { id: expect.any(String), type: DeliveryMethodType.WebApp, enabled: true },
    { id: expect.any(String), type: DeliveryMethodType.Email, enabled: false },
  ])
  expect(methods[0]!.id).not.toBe(methods[1]!.id)
})

it('does not add duplicates when both methods already exist', async () => {
  const initial: DeliveryMethod[] = [
    { id: 'webapp-1', type: DeliveryMethodType.WebApp, enabled: true },
    { id: 'email-1', type: DeliveryMethodType.Email, enabled: false },
  ]
  await renderSelector(initial)
  await page.getByRole('button', { name: 'Delivery Method' }).click()
  await expect.element(page.getByText('Added')).toHaveLength(2)
  await webapp().click()
  await email().click()
  await expect
    .element(page.getByRole('status', { name: 'Delivery methods' }))
    .toHaveTextContent(JSON.stringify(initial))
})

it('opens the upgrade dialog from unavailable email while keeping the popover open and restoring focus', async () => {
  await renderSelector([], true)
  const selectorTrigger = page.getByRole('button', { name: 'Delivery Method' })
  await selectorTrigger.click()
  await expect.element(page.getByText('Not available')).toBeVisible()
  await webapp().click()

  await emailButton().click()
  const upgradeDialog = page.getByRole('dialog', {
    name: workflowHumanInput['nodes.humanInput.deliveryMethod.upgradeTip'],
  })
  await expect.element(upgradeDialog).toBeVisible()

  await upgradeDialog
    .getByRole('button', {
      name: workflowHumanInput['nodes.humanInput.deliveryMethod.upgradeTipHide'],
    })
    .click()
  await expect.element(upgradeDialog).not.toBeInTheDocument()
  await expect.element(emailButton()).toBeVisible()
  await expect.element(emailButton()).toHaveFocus()
  await expect
    .element(page.getByRole('status', { name: 'Delivery methods' }))
    .toHaveTextContent('[]')

  await userEvent.keyboard('{Enter}')
  await expect.element(upgradeDialog).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(upgradeDialog).not.toBeInTheDocument()
  await expect.element(emailButton()).toBeVisible()
  await expect.element(emailButton()).toHaveFocus()

  await userEvent.keyboard('{Escape}')
  await expect.element(emailButton()).not.toBeInTheDocument()
  await expect.element(selectorTrigger).toHaveFocus()
})
