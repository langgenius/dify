// @vitest-environment node
import type { RouteManifestNode } from '../../../app/routes/handle'
import { describe, expect, it } from 'vite-plus/test'
import {
  analyzeEnvironmentRoutes,
  analyzeRouteNamespaces,
  routesFromManifest,
  validateRouteNamespaces,
} from '../i18n-analysis/routes'

describe('route namespace analysis', () => {
  it('derives route URLs and ancestor shared boundaries from the route manifest', () => {
    const manifest: RouteManifestNode[] = [
      {
        preloadModules: ['app/routes/console/console-layout.tsx'],
        children: [
          {
            path: 'items/:itemId',
            preloadModules: [
              'app/routes/console/items/item-layout.tsx',
              'app/components/item-sidebar.tsx',
            ],
            children: [
              {
                index: true,
                preloadModules: ['app/routes/console/items/detail.route.tsx'],
              },
            ],
          },
        ],
      },
      {
        preloadModules: ['app/routes/public/public-layout.tsx'],
        children: [
          {
            path: 'welcome',
            preloadModules: ['app/routes/public/welcome.route.tsx'],
          },
        ],
      },
    ]

    const routes = routesFromManifest(manifest, ['app/routes/root.tsx'])
    expect(routes).toEqual([
      {
        route: '/items/:itemId',
        page: 'app/routes/console/items/detail.route.tsx',
        shared: [
          'app/routes/root.tsx',
          'app/routes/console/console-layout.tsx',
          'app/routes/console/items/item-layout.tsx',
          'app/components/item-sidebar.tsx',
        ],
      },
      {
        route: '/welcome',
        page: 'app/routes/public/welcome.route.tsx',
        shared: ['app/routes/root.tsx', 'app/routes/public/public-layout.tsx'],
      },
    ])

    const usage = new Map(
      Object.entries({
        '/web/app/routes/root.tsx': ['common'],
        '/web/app/routes/console/console-layout.tsx': ['console'],
        '/web/app/routes/console/items/item-layout.tsx': ['itemLayout'],
        '/web/app/components/item-sidebar.tsx': ['sidebar'],
        '/web/app/routes/console/items/detail.route.tsx': ['items'],
        '/web/app/routes/public/public-layout.tsx': ['public'],
        '/web/app/routes/public/welcome.route.tsx': [],
        '/web/shared.ts': ['shared'],
        '/web/lazy.ts': ['items', 'lazy'],
      }).map(([id, namespaces]) => [id, new Set(namespaces)]),
    )
    const dependencies = new Map([
      ['/web/lazy.ts', { static: new Set(['/web/shared.ts']), dynamic: new Set<string>() }],
      [
        '/web/app/routes/console/items/detail.route.tsx',
        { static: new Set(['\0virtual-component']), dynamic: new Set(['/web/lazy.ts']) },
      ],
      ['\0virtual-component', { static: new Set(['/web/shared.ts']), dynamic: new Set<string>() }],
      ['/web/shared.ts', { static: new Set(['\0virtual-component']), dynamic: new Set<string>() }],
    ])

    const report = analyzeRouteNamespaces('/web', dependencies, usage, { routes })
    expect(report.find((item) => item.route === '/items/:itemId')).toMatchObject({
      route: '/items/:itemId',
      page: 'app/routes/console/items/detail.route.tsx',
      namespaces: ['common', 'console', 'itemLayout', 'items', 'lazy', 'shared', 'sidebar'],
    })
    expect(() => validateRouteNamespaces(report, () => undefined)).not.toThrow()
    expect(() =>
      validateRouteNamespaces(report, (route) =>
        route === '/items/:itemId'
          ? ['common', 'console', 'itemLayout', 'items', 'lazy', 'shared', 'sidebar']
          : undefined,
      ),
    ).not.toThrow()
    expect(() =>
      validateRouteNamespaces(report, (route) => (route === '/items/:itemId' ? [] : undefined)),
    ).toThrow(
      /Route namespace declarations[\s\S]*\/items\/:itemId[\s\S]*\[shared\] app\/routes\/root.tsx[\s\S]*\[page\][\s\S]*\[lazy\] lazy.ts/,
    )
    const groups = report.find((item) => item.route === '/items/:itemId')!.groups
    expect(groups.page).toEqual([
      { namespace: 'items', sources: ['app/routes/console/items/detail.route.tsx'] },
      { namespace: 'shared', sources: ['shared.ts'] },
    ])
    expect(groups.lazy).toEqual([
      { namespace: 'items', sources: ['lazy.ts'] },
      { namespace: 'lazy', sources: ['lazy.ts'] },
    ])
    expect(report.find((item) => item.route === '/welcome')).toMatchObject({
      route: '/welcome',
      page: 'app/routes/public/welcome.route.tsx',
      namespaces: ['common', 'public'],
      groups: { page: [], lazy: [] },
    })
  })

  it('indexes extension route entrypoints resolved under ../packages/extensions/', () => {
    const manifest: RouteManifestNode[] = [
      {
        preloadModules: ['app/routes/console/console-layout.tsx'],
        children: [
          {
            path: 'datasets/new',
            preloadModules: ['../packages/extensions/new-rag/src/route-pages/gate-layout.tsx'],
            children: [
              {
                path: 'create',
                preloadModules: ['../packages/extensions/new-rag/src/route-pages/create.route.tsx'],
              },
            ],
          },
        ],
      },
    ]

    const routes = routesFromManifest(manifest, ['app/routes/root.tsx'])
    const usage = new Map(
      Object.entries({
        '/repo/web/app/routes/root.tsx': ['common'],
        '/repo/web/app/routes/console/console-layout.tsx': ['console'],
        '/repo/packages/extensions/new-rag/src/route-pages/gate-layout.tsx': ['knowledgeSpace'],
        '/repo/packages/extensions/new-rag/src/route-pages/create.route.tsx': ['knowledgeCreate'],
      }).map(([id, namespaces]) => [id, new Set(namespaces)]),
    )

    const report = analyzeRouteNamespaces('/repo/web', new Map(), usage, { routes })
    expect(report).toEqual([
      {
        route: '/datasets/new/create',
        page: '../packages/extensions/new-rag/src/route-pages/create.route.tsx',
        namespaces: ['common', 'console', 'knowledgeCreate', 'knowledgeSpace'],
        groups: {
          page: [
            {
              namespace: 'knowledgeCreate',
              sources: ['../packages/extensions/new-rag/src/route-pages/create.route.tsx'],
            },
          ],
          shared: [
            { namespace: 'common', sources: ['app/routes/root.tsx'] },
            { namespace: 'console', sources: ['app/routes/console/console-layout.tsx'] },
            {
              namespace: 'knowledgeSpace',
              sources: ['../packages/extensions/new-rag/src/route-pages/gate-layout.tsx'],
            },
          ],
          lazy: [],
        },
      },
    ])
  })
})

describe('environment route boundaries', () => {
  const edge = (ids: string[]) => ({ static: new Set(ids), dynamic: new Set<string>() })
  it('shares dependency paths across routes and namespaces', () => {
    const routes = [
      { route: '/a', page: 'app/routes/a.route.ts', shared: ['app/routes/root.ts'] },
      { route: '/b', page: 'app/routes/b.route.ts', shared: ['app/routes/root.ts'] },
    ]
    const report = analyzeEnvironmentRoutes(
      '/web',
      new Map([
        [
          'client',
          {
            usage: new Map([
              ['/web/app/routes/a.route.ts', new Set<string>()],
              ['/web/app/routes/b.route.ts', new Set<string>()],
              ['/web/app/routes/root.ts', new Set<string>()],
              ['/web/shared.ts', new Set(['common', 'app'])],
            ]),
            dependencies: new Map([
              ['/web/app/routes/root.ts', edge(['/web/shared.ts'])],
              ['/web/shared.ts', edge(['/web/app/routes/root.ts'])],
            ]),
            clientReferences: new Set<string>(),
          },
        ],
      ]),
      routes,
    )
    expect(report.routes).toHaveLength(2)
    const references = report.routes.flatMap((route) =>
      route.groups.shared.flatMap((group) => group.dependencyPaths!),
    )
    expect(references).toHaveLength(4)
    expect(new Set(references).size).toBe(1)
    const [moduleIndex, parentIndex] = report.paths[references[0]!]!
    expect(report.modules[moduleIndex]).toEqual({
      environment: 'client',
      moduleId: '/web/shared.ts',
    })
    const [rootIndex, rootParent] = report.paths[parentIndex!]!
    expect(report.modules[rootIndex]).toEqual({
      environment: 'client',
      moduleId: '/web/app/routes/root.ts',
    })
    expect(rootParent).toBeNull()
    expect(report.paths).toHaveLength(2)
  })

  it('does not combine unrelated paths from different environments', () => {
    const usage = new Map([
      ['/web/app/routes/home.route.ts', new Set<string>()],
      ['/web/bridge.ts', new Set<string>()],
      ['/web/extra.ts', new Set(['extra'])],
    ])
    const graphs = new Map([
      [
        'client',
        {
          usage,
          dependencies: new Map([['/web/app/routes/home.route.ts', edge(['/web/bridge.ts'])]]),
          clientReferences: new Set<string>(),
        },
      ],
      [
        'ssr',
        {
          usage,
          dependencies: new Map([['/web/bridge.ts', edge(['/web/extra.ts'])]]),
          clientReferences: new Set<string>(),
        },
      ],
    ])
    expect(
      analyzeEnvironmentRoutes('/web', graphs, [{ route: '/', page: 'app/routes/home.route.ts' }])
        .routes[0]!.namespaces,
    ).toEqual([])
  })

  it('follows explicit client references into both SSR and client implementations', () => {
    const graphs = new Map([
      [
        'rsc',
        {
          usage: new Map([
            ['/web/app/routes/home.route.ts', new Set<string>()],
            ['/web/widget.tsx', new Set<string>()],
          ]),
          dependencies: new Map([
            ['/web/app/routes/home.route.ts', edge(['/web/widget.tsx'])],
            ['/web/widget.tsx', edge([])],
          ]),
          clientReferences: new Set(['/web/widget.tsx']),
        },
      ],
      [
        'ssr',
        {
          usage: new Map([
            ['/web/widget.tsx', new Set<string>()],
            ['/web/server-label.ts', new Set(['server'])],
          ]),
          dependencies: new Map([['/web/widget.tsx', edge(['/web/server-label.ts'])]]),
          clientReferences: new Set<string>(),
          unknownNamespaces: new Set(['/web/server-label.ts']),
        },
      ],
      [
        'client',
        {
          usage: new Map([
            ['/web/widget.tsx', new Set<string>()],
            ['/web/browser-label.ts', new Set(['browser'])],
          ]),
          dependencies: new Map([['/web/widget.tsx', edge(['/web/browser-label.ts'])]]),
          clientReferences: new Set<string>(),
        },
      ],
    ])
    expect(
      analyzeEnvironmentRoutes('/web', graphs, [{ route: '/', page: 'app/routes/home.route.ts' }])
        .routes,
    ).toMatchObject([
      {
        route: '/',
        namespaces: ['browser', 'server'],
        unknownNamespaceSources: ['server-label.ts'],
      },
    ])
  })
})
