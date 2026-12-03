import { Button } from '@langgenius/dify-ui/button'
import { Separator } from '@langgenius/dify-ui/separator'

export function SeparatorVerticalDemo() {
  return (
    <div className="flex h-8 items-center gap-2">
      <Button variant="ghost" size="small">
        Run history
      </Button>
      <Button variant="ghost" size="small">
        Checklist
      </Button>
      <Separator orientation="vertical" className="h-4" />
      <Button variant="secondary" size="small">
        Preview
      </Button>
      <Button variant="primary" size="small">
        Publish
      </Button>
    </div>
  )
}
