import { Separator } from '@langgenius/dify-ui/separator'

export function SeparatorDecorativeGradientDemo() {
  return (
    <div className="flex w-full max-w-80 items-center gap-2">
      <span className="shrink-0 system-xs-semibold-uppercase text-text-tertiary">Variables</span>
      <Separator decorative variant="gradient" className="flex-1" />
    </div>
  )
}
