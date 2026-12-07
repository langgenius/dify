import { Button } from '@langgenius/dify-ui/button'

export function ButtonSizesDemo() {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button size="small">
        <span aria-hidden="true" className="i-ri-add-line size-3.5" />
        Small
      </Button>
      <Button size="medium">
        <span aria-hidden="true" className="i-ri-add-line size-4" />
        Medium
      </Button>
      <Button size="large">
        <span aria-hidden="true" className="i-ri-add-line size-4" />
        Large
      </Button>
    </div>
  )
}
