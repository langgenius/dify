import PageUnavailable from '@/app/components/base/page-unavailable'
import { ENABLE_HITL_IM } from '@/config'
import { ParamBoundary } from '../../helpers'
import FormContent from './form'

export function Component() {
  if (!ENABLE_HITL_IM) return <PageUnavailable />

  return (
    <ParamBoundary>
      <main className="h-dvh min-w-75 bg-chatbot-bg px-[max(env(safe-area-inset-left),env(safe-area-inset-right))] pt-[env(safe-area-inset-top)] pb-[env(safe-area-inset-bottom)]">
        <FormContent />
      </main>
    </ParamBoundary>
  )
}
