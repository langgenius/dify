import { Button } from '@langgenius/dify-ui/button'

export function ButtonHeroDemo() {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button>Save draft</Button>
      <Button variant="primary">
        <span aria-hidden="true" className="i-ri-rocket-line size-4" />
        Publish
      </Button>
    </div>
  )
}
