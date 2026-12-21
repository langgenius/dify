import { redirect } from '@/next/navigation'
import { consoleClient } from '@/service/console'
import InstallForm from './installForm'

export default async function Install() {
  const setup = await consoleClient.setup.get()
  if (setup.step === 'finished') redirect('/signin')

  return <InstallForm />
}
