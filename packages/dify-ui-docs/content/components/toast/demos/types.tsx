import { Button } from '@langgenius/dify-ui/button'
import { toast } from './notifications'

export function ToastTypesDemo() {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button
        onClick={() => {
          toast.success('Export complete', {
            description: 'Your workflow is ready to download.',
          })
        }}
      >
        Success
      </Button>
      <Button
        onClick={() => {
          toast.info('Workflow restored', {
            description: 'A collaborator restored an earlier version.',
          })
        }}
      >
        Info
      </Button>
      <Button
        onClick={() => {
          toast.warning('Import completed with warnings', {
            description: 'Two unsupported files were skipped.',
          })
        }}
      >
        Warning
      </Button>
      <Button
        onClick={() => {
          toast.error('Export failed', {
            description: 'The storage service is unavailable. Try again later.',
          })
        }}
      >
        Error
      </Button>
    </div>
  )
}
