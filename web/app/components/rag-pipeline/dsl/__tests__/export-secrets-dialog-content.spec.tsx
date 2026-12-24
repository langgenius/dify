import { AlertDialog } from '@langgenius/dify-ui/alert-dialog'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { PipelineExportConfirmContent } from '../export-secrets-dialog-content'

it('keeps pipeline DSL copy and the explicit secret opt-in after separating app exports', async () => {
  const user = userEvent.setup()
  const onConfirm = vi.fn()
  render(
    <AlertDialog open>
      <PipelineExportConfirmContent
        isExporting={false}
        envList={[{ name: 'TOKEN', value: 'masked' }]}
        onConfirm={onConfirm}
      />
    </AlertDialog>,
  )

  expect(screen.getByRole('alertdialog')).toHaveAccessibleName('workflow.env.export.title')
  expect(screen.getByRole('button', { name: 'workflow.env.export.ignore' })).toBeEnabled()
  await user.click(screen.getByRole('checkbox'))
  await user.click(screen.getByRole('button', { name: 'workflow.env.export.export' }))
  expect(onConfirm).toHaveBeenCalledExactlyOnceWith(true)
})
