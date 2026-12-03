import { createFileRoute } from '@tanstack/react-router'

export const Route = createFileRoute('/spa-shell')({
  component: SpaShell,
})

function SpaShell() {
  return null
}
