import type { ReactNode } from 'react'
import { ConsoleRuntimeProviders } from '@/app/(console)/providers'
import EducationShell from './education-shell'

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <ConsoleRuntimeProviders>
      <EducationShell>{children}</EducationShell>
    </ConsoleRuntimeProviders>
  )
}
