'use client'

import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import dynamic from 'next/dynamic'
import { useTranslation } from 'react-i18next'
import { SkeletonRectangle } from '@/app/components/base/skeleton'

const DemoPlayer = dynamic(() => import('./scenes'), {
  ssr: false,
  loading: () => <SkeletonRectangle className="mt-0 mb-20 aspect-video h-auto w-full rounded-xl" />,
})

export function KnowledgeDemo({ suspended = false }: { suspended?: boolean }) {
  return (
    <div className="@container">
      <DemoPlayer suspended={suspended} />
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
