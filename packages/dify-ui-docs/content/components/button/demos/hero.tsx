import { Button } from '@langgenius/dify-ui/button'

export function ButtonHeroDemo() {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button>Cancel</Button>
      <Button variant="primary">Publish</Button>
    </div>
  )
}
