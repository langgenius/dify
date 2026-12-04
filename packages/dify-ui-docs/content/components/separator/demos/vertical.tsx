import { Button } from '@langgenius/dify-ui/button'
import { Separator } from '@langgenius/dify-ui/separator'

export function SeparatorVerticalDemo() {
  return (
    <div className="flex flex-wrap items-center justify-center gap-1.5">
      <Button variant="ghost" size="small">
        Undo
      </Button>
      <Button variant="ghost" size="small">
        Redo
      </Button>
      <Separator orientation="vertical" className="mx-0.5 h-4" />
      <Button variant="secondary" size="small">
        Preview
      </Button>
      <Button variant="primary" size="small">
        Publish
      </Button>
    </div>
  )
}
