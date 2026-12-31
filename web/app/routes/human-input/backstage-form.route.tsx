import { useParams } from 'react-router'
import BackstageHumanInputForm from '@/features/human-input/console/backstage-form'

export function Component() {
  const { formToken = '' } = useParams<{ formToken: string }>()

  return (
    <main className="h-dvh min-w-75 bg-chatbot-bg px-[max(env(safe-area-inset-left),env(safe-area-inset-right))] pt-[env(safe-area-inset-top)] pb-[env(safe-area-inset-bottom)]">
      <BackstageHumanInputForm key={formToken} formToken={formToken} />
    </main>
  )
}
