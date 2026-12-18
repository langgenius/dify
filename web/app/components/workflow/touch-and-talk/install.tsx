import type { FragmentDependency } from '@dify/contracts/api/console/apps/types.gen'
import { Button } from '@langgenius/dify-ui/button'
import {
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import useWorkspacePluginInstallPermission from '@/app/components/plugins/install-plugin/hooks/use-workspace-plugin-install-permission'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { consoleQuery } from '@/service/console'
import { refreshPluginList } from '@/service/plugin-refresh'

export default function Install({
  dependencies,
  close,
}: {
  dependencies: FragmentDependency[]
  close: () => void
}) {
  const { t } = useTranslation(['plugin', 'common'])
  const { canInstallPlugin } = useWorkspacePluginInstallPermission()
  const client = useQueryClient()
  const install = useMutation(
    consoleQuery.workspaces.current.plugin.install.marketplace.post.mutationOptions({
      onSuccess: (response) => {
        if (response.all_installed) refreshPluginList(client, { category: PluginCategoryEnum.tool })
      },
    }),
  )
  const approve = () => {
    if (!canInstallPlugin || install.isPending) return
    // The workspace task list owns progress and failures after submission.
    install.mutate({
      body: { plugin_unique_identifiers: dependencies.map((dep) => dep.identifier) },
    })
    close()
  }
  return (
    <DialogContent className="w-112">
      <DialogHeader>
        <DialogTitle>{t(($) => $['installModal.installPlugin'], { ns: 'plugin' })}</DialogTitle>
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
          <div role="alert">
            {t(($) => $['privilege.noInstallPermissionTooltip'], { ns: 'plugin' })}
          </div>
        )}
      </DialogBody>
      <DialogFooter>
        <Button onClick={close}>{t(($) => $['operation.cancel'], { ns: 'common' })}</Button>
        {canInstallPlugin && (
          <Button variant="primary" onClick={approve}>
            {t(($) => $.installAction, { ns: 'plugin' })}
          </Button>
        )}
      </DialogFooter>
    </DialogContent>
  )
}
