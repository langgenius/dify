import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useAppForm } from '@/app/components/base/form'
import { PipelineInputVarType } from '@/models/pipeline'
import ShowAllSettings from '../show-all-settings'

it('updates the settings summary when the form type changes and opens the settings', async () => {
  const user = userEvent.setup()
  const openSettings = vi.fn()
  const initialData: Record<string, unknown> & { type?: PipelineInputVarType } = {
    type: PipelineInputVarType.textInput,
  }
  const Harness = () => {
    const form = useAppForm({ defaultValues: initialData })
    return (
      <>
        <button
          type="button"
          onClick={() => form.setFieldValue('type', PipelineInputVarType.multiFiles)}
        >
          Use file list
        </button>
        <ShowAllSettings form={form} handleShowAllSettings={openSettings} />
      </>
    )
  }
  render(<Harness />)
  const settings = screen.getByRole('button', { name: /variableConfig.showAllSettings/ })
  expect(settings).toHaveTextContent(
    'appdebug.variableconfig.defaultvalue, appdebug.variableconfig.placeholder, appdebug.variableconfig.tooltips',
  )
  await user.click(screen.getByRole('button', { name: 'Use file list' }))
  expect(settings).toHaveTextContent(
    'appdebug.variableconfig.uploadmethod, appdebug.variableconfig.maxnumberofuploads, appdebug.variableconfig.tooltips',
  )
  await user.click(settings)
  expect(openSettings).toHaveBeenCalledOnce()
})
