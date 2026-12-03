import { Button } from '@langgenius/dify-ui/button'
import { Toaster } from '@langgenius/dify-ui/toast'
import { manager, toast } from './notifications'

export function ToastHeroDemo() {
  return (
    <>
      <Toaster toastManager={manager} />
      <Button
        variant="primary"
        onClick={() => {
          toast.success('Workflow published', {
            description: 'The new version is now serving API requests.',
          })
        }}
      >
        Publish workflow
      </Button>
    </>
  )
}
