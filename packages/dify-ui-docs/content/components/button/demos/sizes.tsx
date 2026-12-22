import { Button } from '@langgenius/dify-ui/button'

export function ButtonSizesDemo() {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button size="sm">
        <span aria-hidden="true" className="i-ri-add-line size-3.5" />
        Small
      </Button>
      <Button size="md">
        <span aria-hidden="true" className="i-ri-add-line size-4" />
        Medium
      </Button>
      <Button size="lg">
        <span aria-hidden="true" className="i-ri-add-line size-4" />
        Large
      </Button>
    </div>
  )
}
