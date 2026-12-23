import PageUnavailable from '@/app/components/base/page-unavailable'
import { ENABLE_HITL_IM } from '@/config'
import FormContent from './form'

const FormPage = () => {
  if (!ENABLE_HITL_IM) return <PageUnavailable />

  return (
    <main className="h-dvh min-w-75 bg-chatbot-bg px-[max(env(safe-area-inset-left),env(safe-area-inset-right))] pt-[env(safe-area-inset-top)] pb-[env(safe-area-inset-bottom)]">
      <FormContent />
    </main>
  )
}

export default FormPage
