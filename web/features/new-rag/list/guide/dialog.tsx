import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Skeleton } from '@langgenius/dify-ui/skeleton'
import { lazy, Suspense } from 'react'
import { useTranslation } from 'react-i18next'

const DemoPlayer = lazy(() => import('./scenes'))

export function KnowledgeDemo({ suspended = false }: { suspended?: boolean }) {
  return (
    <div className="@container">
      <Suspense fallback={<Skeleton className="mb-20 aspect-video w-full rounded-xl" />}>
        <DemoPlayer suspended={suspended} />
      </Suspense>
    </div>
  )
}

export function KnowledgeGuide({
  handle,
  onOpenChange,
}: {
  handle: DialogHandle
  onOpenChange?: (open: boolean) => void
}) {
  const { t } = useTranslation(['knowledgeSpace', 'common'])
  return (
    <Dialog handle={handle} onOpenChange={onOpenChange}>
      <DialogContent className="w-232">
        <DialogHeader>
          <DialogTitle>{t(($) => $['guide.open'])}</DialogTitle>
          <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
        </DialogHeader>
        <DialogBody className="group/guide">
          <KnowledgeDemo />
        </DialogBody>
      </DialogContent>
    </Dialog>
  )
}
