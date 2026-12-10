import { Button } from '@langgenius/dify-ui/button'
import { toast } from './notifications'

function archiveProject() {
  const id = toast.success('Project archived', {
    description: 'You can restore it from the archive at any time.',
    actionProps: {
      children: 'Undo',
      variant: 'secondary-accent',
      onClick: () => {
        toast.dismiss(id)
        toast.success('Project restored')
      },
    },
  })
}

export function ToastActionDemo() {
  return <Button onClick={archiveProject}>Archive project</Button>
}
