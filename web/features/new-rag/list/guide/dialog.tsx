'use client'

import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import { Dialog } from '@langgenius/dify-ui/dialog'
import dynamic from 'next/dynamic'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { QuickGuideDialogContent } from '@/app/components/base/quick-guide/dialog'
import { SkeletonRectangle } from '@/app/components/base/skeleton'
import { useRouter } from '@/next/navigation'
import { newKnowledgeCreatePath } from '../../routes'

const Scene = dynamic(() => import('./scenes'), {
  ssr: false,
  loading: () => <SkeletonRectangle className="my-0 aspect-video h-auto w-full rounded-xl" />,
})
const steps = ['organize', 'add', 'research'] as const

export function KnowledgeGuide({
  handle,
  canCreate,
}: {
  handle: DialogHandle
  canCreate: boolean
}) {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeCreate', 'agentRoster'])
  const locale = useLocale()
  const router = useRouter()

  return (
    <Dialog handle={handle}>
      <QuickGuideDialogContent
        className="w-196"
        sessionKey={locale}
        showOnSmallScreens
        steps={steps.map((id) => ({
          id,
          title: t(($) => $[`guide.${id}.title`]),
          description: t(($) => $[`guide.${id}.description`]),
        }))}
        stepLabel={(current, total) =>
          t(($) => $['external.guide.step'], { ns: 'agentRoster', current, total })
        }
        nextLabel={t(($) => $['external.guide.next'], { ns: 'agentRoster' })}
        finishLabel={
          canCreate
            ? t(($) => $.createTitle, { ns: 'knowledgeCreate' })
            : t(($) => $['external.guide.gotIt'], { ns: 'agentRoster' })
        }
        onClose={() => handle.close()}
        onFinish={() => {
          handle.close()
          if (canCreate) router.push(newKnowledgeCreatePath)
        }}
      >
        {(step, props) => <Scene step={step} {...props} />}
      </QuickGuideDialogContent>
    </Dialog>
  )
}
