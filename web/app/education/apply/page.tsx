import { redirect } from '@/next/navigation'
import EducationApplyRoute from './application-entry'

export default async function Page({
  searchParams,
}: {
  searchParams: Promise<{ token?: string | string[] }>
}) {
  const { token } = await searchParams

  if (typeof token !== 'string' || token.length === 0) redirect('/education/verify')

  return <EducationApplyRoute token={token} />
}
