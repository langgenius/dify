import type { FragmentDependency } from '@dify/contracts/api/console/apps/types.gen'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import useWorkspacePluginInstallPermission from '@/app/components/plugins/install-plugin/hooks/use-workspace-plugin-install-permission'
import { consoleQuery } from '@/service/console'

export default function Install({
  dependencies,
  close,
}: {
  dependencies: FragmentDependency[]
  close: () => void
}) {
  const { t } = useTranslation(['plugin', 'common'])
  const { canInstallPlugin } = useWorkspacePluginInstallPermission()
  const install = useMutation(
    consoleQuery.workspaces.current.plugin.install.marketplace.post.mutationOptions(),
  )
  const approve = () => {
    if (!canInstallPlugin || install.isPending) return
    // The workspace task list owns progress and failures after submission.
    install.mutate({
      body: { plugin_unique_identifiers: dependencies.map((dep) => dep.identifier) },
    })
  }
  return (
    <Dialog
      defaultOpen
      onOpenChangeComplete={(open) => {
        if (!open) close()
      }}
    >
      <DialogContent className="w-112">
        <DialogHeader>
          <DialogTitle>{t(($) => $['installModal.installPlugin'], { ns: 'plugin' })}</DialogTitle>
          <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
          <DialogDescription>
            {t(($) => $['installModal.readyToInstallPackages'], {
              ns: 'plugin',
              num: dependencies.length,
            })}
          </DialogDescription>
        </DialogHeader>
        <DialogBody>
          <ul className="space-y-2">
            {dependencies.map((dep) => (
              <li
                key={dep.identifier}
                className="flex items-center gap-2 rounded-xl bg-background-section p-3 system-sm-medium text-text-primary"
              >
                <span aria-hidden className="i-ri-plug-line size-5 shrink-0 text-text-accent" />
                <span className="wrap-anywhere">
                  {dep.plugin_id} · {dep.identifier.split('@')[0]?.split(':')[1]}
                </span>
              </li>
            ))}
          </ul>
          {!canInstallPlugin && (
            <div role="alert" className="mt-2 system-sm-regular text-text-destructive">
              {t(($) => $['privilege.noInstallPermissionTooltip'], { ns: 'plugin' })}
            </div>
          )}
        </DialogBody>
        <DialogFooter>
          <DialogClose render={<Button />}>
            {t(($) => $['operation.cancel'], { ns: 'common' })}
          </DialogClose>
          {canInstallPlugin && (
            <DialogClose render={<Button variant="primary" />} onClick={approve}>
              {t(($) => $.installAction, { ns: 'plugin' })}
            </DialogClose>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
