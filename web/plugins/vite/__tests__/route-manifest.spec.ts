// @vitest-environment node

import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { extractRouteManifest } from '../route-manifest'

const webRoot = path.resolve(import.meta.dirname, '../../..')

function withTempRouteProject(routerSource: string, extraFiles: Record<string, string> = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'dify-route-manifest-'))
  try {
    const routerFile = path.join(dir, 'app/routes/router.ts')
    fs.mkdirSync(path.dirname(routerFile), { recursive: true })
    fs.writeFileSync(routerFile, routerSource, 'utf8')
    for (const [rel, content] of Object.entries(extraFiles)) {
      const full = path.join(dir, rel)
      fs.mkdirSync(path.dirname(full), { recursive: true })
      fs.writeFileSync(full, content, 'utf8')
    }
    return extractRouteManifest(dir)
  } finally {
    fs.rmSync(dir, { recursive: true, force: true })
  }
}

describe('extractRouteManifest', () => {
  it('extracts route tree, preload modules, i18n strategies, startup policies, and server segments from router.ts', () => {
    const manifest = extractRouteManifest(webRoot)

    expect(manifest.serverRouteSegments).toEqual(['auth', 'log-exports'])
    expect(manifest.routes.length).toBeGreaterThan(0)

    const consoleGroup = manifest.routes.find((node) =>
      node.preloadModules?.includes('app/routes/console/console-layout.tsx'),
    )
    expect(consoleGroup?.i18nPreload).toBe('bundle')
    expect(consoleGroup?.startup).toEqual({ shell: 'main', requireSession: true })

    const appDetail = consoleGroup?.children?.find((node) => node.path === 'app/:appId')
    expect(appDetail?.preloadModules).toEqual([
      'app/routes/console/app-detail/app-detail-layout.tsx',
      'app/components/app-sidebar/app-detail-sidebar.tsx',
    ])
    expect(appDetail?.startup).toEqual({ shell: 'detail', panel: true })

    const workflow = appDetail?.children?.find((node) => node.path === 'workflow')
    expect(workflow?.startup).toEqual({ panel: false })
    expect(workflow?.preloadModules).toEqual(['app/routes/console/app-detail/workflow.route.tsx'])

    const externalAgent = consoleGroup?.children?.find((node) => node.path === 'external-agent')
    const externalAgentDetail = externalAgent?.children?.find((node) => node.path === ':agentId')
    expect(externalAgentDetail?.preloadModules).toEqual([
      'features/agent-v2/external-agent/detail-sidebar-slot.tsx',
    ])
    expect(externalAgentDetail?.startup).toEqual({ shell: 'detail', agentV2Only: true })
    expect(externalAgentDetail?.children?.map((child) => child.path)).toEqual([
      'monitoring',
      'overview',
    ])

    const notFound = consoleGroup?.children?.find((node) => node.path === '*')
    expect(notFound?.startup).toEqual({ shell: 'none', requireSession: false })
    expect(notFound?.i18nPreload).toBe('none')
  })

  it('fails fast on unsupported spreads, unknown route helpers, and static+lazy handle collisions', () => {
    expect(() =>
      withTempRouteProject(`
        declare const dynamicSpread: Record<string, unknown>
        const rootChildren = [{ path: 'apps', ...dynamicSpread }]
      `),
    ).toThrow(/Unsupported spread/)

    expect(() =>
      withTempRouteProject(`
        declare function buildRoutes(): unknown[]
        const rootChildren = buildRoutes()
      `),
    ).toThrow(/Unsupported route array expression/)

    expect(() =>
      withTempRouteProject(
        `
        const rootChildren = [{
          path: 'apps',
          handle: { startup: { shell: 'main' } },
          lazy: {
            handle: lazyDetailSidebarHandle(() => import('./sidebar'), { startup: { shell: 'detail' } }),
          },
        }]
      `,
        { 'app/routes/sidebar.tsx': 'export const Component = () => null' },
      ),
    ).toThrow(/defines both static handle and lazy\.handle/)

    expect(() =>
      withTempRouteProject(`
        declare const dynamicShell: 'main'
        const rootChildren = [{ path: 'apps', handle: { startup: { shell: dynamicShell } } }]
      `),
    ).toThrow(/Expected string literal for startup\.shell/)
  })
})
