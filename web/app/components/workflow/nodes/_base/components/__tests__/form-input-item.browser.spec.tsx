import { userEvent } from 'vite-plus/test/browser'
import { FormTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { selectToolProvider } from '@/app/components/tools/utils/query-select'
import { renderWorkflowBrowserComponent } from '@/app/components/workflow/__tests__/workflow-browser-test-env'
import { ToolFormItem } from '@/app/components/workflow/nodes/tool/components/tool-form/item'
import { createToolProviderFixture } from '@/test/console/tool-provider-fixture'
import { hold, networkError, setupFakeApi } from '@/test/fake-api'
import { VarKindType } from '../../types'

const fake = setupFakeApi({
  console: {
    workspaces: {
      current: {
        plugin: {
          parameters: {
            dynamicTreeOptions: { post: () => ({ options: [] }) },
            dynamicOptions: {
              post: () => ({ options: [{ value: 'us', label: { en_US: 'United States' } }] }),
            },
          },
        },
      },
    },
  },
})

const message = 'x'.repeat(9000)

function renderSelector(
  type: typeof FormTypeEnum.dynamicSelect | typeof FormTypeEnum.dynamicTreeSelect,
  selected: string[] = [],
  onChange = vi.fn(),
  multiple = true,
) {
  const provider = selectToolProvider(
    createToolProviderFixture({
      plugin_id: 'plugin-1',
      tools: [
        {
          name: 'search',
          author: 'Dify',
          label: { en_US: 'Search' },
          description: { en_US: 'Search' },
        },
      ],
    }),
  )
  return renderWorkflowBrowserComponent(
    <ToolFormItem
      readOnly={false}
      nodeId="node-1"
      currentProvider={provider}
      currentTool={provider.tools[0]}
      schema={{
        name: 'region',
        variable: 'region',
        type,
        label: { en_US: 'Region', zh_Hans: '地区' },
        placeholder: { en_US: 'Choose regions', zh_Hans: '选择地区' },
        multiple,
        dynamic_select_lazy_load: true,
        required: false,
        show_on: [],
      }}
      value={{
        region: { type: VarKindType.constant, value: multiple ? selected : selected[0] },
        message: { type: VarKindType.constant, value: message },
      }}
      onChange={onChange}
    />,
  )
}

it('keeps a saved selection while loading and lets the user remove it after an empty result', async () => {
  const request = hold(fake.console.workspaces.current.plugin.parameters.dynamicTreeOptions.post)
  const onChange = vi.fn()
  const screen = await renderSelector(FormTypeEnum.dynamicTreeSelect, ['us'], onChange)
  const trigger = screen.getByRole('button', { name: 'Region us' })
  await trigger.click()
  expect((await request.arrived).body.parameter_values).toEqual({ message })
  const dialog = screen.getByRole('dialog', { name: 'Region', exact: true })
  await expect.element(dialog.getByRole('status')).toHaveTextContent('common.dynamicSelect.loading')
  request.release()
  await expect.element(dialog.getByRole('status')).toHaveTextContent('common.dynamicSelect.noData')
  expect(onChange).not.toHaveBeenCalled()
  await dialog.getByRole('button', { name: 'common.operation.remove us' }).click()
  expect(onChange).toHaveBeenCalledWith(
    expect.objectContaining({
      region: { type: VarKindType.constant, value: [] },
    }),
  )
  await expect.element(trigger).toHaveFocus()
})

it('returns focus to the lazy multi-select when Escape closes it before options arrive', async () => {
  const request = hold(fake.console.workspaces.current.plugin.parameters.dynamicOptions.post)
  const screen = await renderSelector(FormTypeEnum.dynamicSelect)
  const trigger = screen.getByRole('combobox', { name: 'Choose regions' })
  await trigger.click()
  expect((await request.arrived).body.parameter_values).toEqual({ message })
  await expect.element(trigger).toHaveAttribute('aria-expanded', 'true')
  await userEvent.keyboard('{Escape}')
  await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
  await expect.element(trigger).toHaveFocus()
  request.release()
  await expect.element(trigger).toHaveTextContent('Choose regions')
  await expect.element(trigger).toHaveFocus()
})

it.each([true, false])(
  'recovers from an offline flat lookup without changing the saved selection (multiple: %s)',
  async (multiple) => {
    const lookup = fake.console.workspaces.current.plugin.parameters.dynamicOptions.post
    lookup.mockRejectedValueOnce(networkError())
    const onChange = vi.fn()
    const screen = await renderSelector(FormTypeEnum.dynamicSelect, ['us'], onChange, multiple)
    const trigger = screen.getByRole('combobox')
    await trigger.click()
    const alert = screen.getByRole('alert')
    await expect.element(alert.getByText('common.dynamicSelect.error')).toBeVisible()
    await expect.element(alert.getByText('requestErrors.generic.network')).toBeVisible()
    await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
    await expect.element(trigger).toHaveFocus()
    await screen.getByRole('button', { name: 'common.operation.retry' }).click()
    await expect.element(trigger).toHaveTextContent('United States')
    await expect.element(alert).not.toBeInTheDocument()
    expect(lookup).toHaveBeenCalledTimes(2)
    expect(onChange).not.toHaveBeenCalled()
  },
)
