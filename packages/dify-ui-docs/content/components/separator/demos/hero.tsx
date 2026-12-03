import { Separator } from '@langgenius/dify-ui/separator'

export function SeparatorHeroDemo() {
  return (
    <div className="flex w-full max-w-80 flex-col rounded-xl border border-divider-subtle bg-components-panel-bg p-4">
      <div className="flex flex-col gap-1">
        <p className="system-sm-semibold text-text-primary">Retrieval</p>
        <p className="system-xs-regular text-text-tertiary">Top K 4, score threshold 0.5</p>
      </div>
      <Separator className="my-3" />
      <div className="flex flex-col gap-1">
        <p className="system-sm-semibold text-text-primary">Rerank model</p>
        <p className="system-xs-regular text-text-tertiary">Cohere rerank-multilingual-v3.0</p>
      </div>
    </div>
  )
}
