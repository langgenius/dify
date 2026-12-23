import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { expect, it } from 'vite-plus/test'

function lintFixture(source: string) {
  const require = createRequire(import.meta.url)
  const viteRequire = createRequire(require.resolve('vite-plus/package.json'))
  const oxlintBin = join(dirname(dirname(viteRequire.resolve('oxlint'))), 'bin', 'oxlint')
  const directory = mkdtempSync(join(tmpdir(), 'dify-mutation-policy-bypass-'))
  try {
    writeFileSync(
      join(directory, 'plugin.mjs'),
      `export { default } from ${JSON.stringify(require.resolve('../index.ts'))};`,
    )
    writeFileSync(
      join(directory, '.oxlintrc.json'),
      JSON.stringify({
        categories: { correctness: 'off' },
        jsPlugins: ['./plugin.mjs'],
        rules: { 'dify/no-mutation-policy-bypass': 'error' },
      }),
    )
    writeFileSync(join(directory, 'fixture.jsx'), source)
    const result = spawnSync(
      process.execPath,
      [oxlintBin, '--config', join(directory, '.oxlintrc.json'), '--format', 'json', 'fixture.jsx'],
      { cwd: directory, encoding: 'utf8' },
    )
    expect(result.error).toBeUndefined()
    expect([0, 1], result.stderr + result.stdout).toContain(result.status)
    return (
      JSON.parse(result.stdout).diagnostics as Array<{ labels: { span: { line: number } }[] }>
    ).map((diagnostic) => diagnostic.labels[0]!.span.line)
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
}

it('reports callbacks that replace a spread mutation policy', () => {
  expect(
    lintFixture(
      [
        'useMutation({ ...query.a.mutationOptions(), onSuccess() {} })',
        'const options = query.b.mutationOptions()',
        'useMutation({ ...options, onSettled: () => {} })',
        'useMutation({ onError() {}, ...query.c.mutationOptions() })',
        'useMutation({ ...query.d.mutationOptions(), retry: 1 })',
      ].join('\n'),
    ),
  ).toEqual([1, 3])
})

it('reports policy callbacks called by hand', () => {
  expect(
    lintFixture(
      [
        'query.a.mutationOptions().onSuccess?.(data)',
        'const options = query.b.mutationOptions()',
        'await options.onSettled?.(data)',
        'query.c.mutationOptions({ onSuccess() {} })',
      ].join('\n'),
    ),
  ).toEqual([1, 3])
})

it('ignores unrelated bindings that share a name with mutation options', () => {
  expect(
    lintFixture(
      [
        'function save() {',
        '  const options = query.a.mutationOptions()',
        '  return useMutation(options)',
        '}',
        'function notify(options) {',
        '  options.onSuccess?.()',
        '  return { ...options, onError() {} }',
        '}',
        'function shadowed() {',
        '  const options = query.b.mutationOptions()',
        '  {',
        '    const options = {}',
        '    options.onSettled?.()',
        '  }',
        '  options.onSettled?.()',
        '}',
      ].join('\n'),
    ),
  ).toEqual([15])
})

it('reports callbacks that replace a spread *MutationOptions() helper policy', () => {
  expect(
    lintFixture(
      [
        'useMutation({ ...logoutMutationOptions(), onSuccess() {} })',
        'useMutation({ ...logoutMutationOptions(), meta: { errorToast: false } })',
        'const options = queries.deleteTriggerMutationOptions(id)',
        'useMutation({ ...options, onError: () => {} })',
        'restoreWorkflowMutationOptions(resource).onSettled?.()',
        'useMutation(logoutMutationOptions({ onSuccess() {} }))',
        // TanStack's identity helper and unrelated helpers carry no shared policy.
        'useMutation({ ...mutationOptions({ mutationFn }), onSuccess() {} })',
        'useMutation({ ...buildOptions(), onSuccess() {} })',
        'useQuery({ ...listQueryOptions(), onSuccess() {} })',
      ].join('\n'),
    ),
  ).toEqual([1, 4, 5])
})

it('reports mutationFn that calls a consoleClient write directly', () => {
  expect(
    lintFixture(
      [
        'useMutation({ mutationFn: (body) => consoleClient.apps.post({ body }) })',
        'useMutation({',
        '  mutationFn: async ({ id, body }) => {',
        '    return await consoleClient.apps.byAppId.put({ params: { app_id: id }, body })',
        '  },',
        '})',
        'mutationOptions({',
        '  mutationFn: (id) =>',
        '    id ? consoleClient.datasets.byDatasetId.patch({}) : consoleClient.datasets.post({}),',
        '})',
        'const o = { mutationFn: function (id) { return consoleClient.apps.byAppId.delete({}) } }',
        'useMutation({ mutationFn: consoleClient.apps.post })',
        'useMutation({ mutationFn: (files) => Promise.all(files.map((file) => consoleClient.files.upload.post({}))) })',
        "useMutation({ 'mutationFn': () => consoleClient.apps?.byAppId.delete({}) })",
      ].join('\n'),
    ),
  ).toEqual([1, 3, 8, 11, 12, 13, 14])
})

it('allows a custom mutationFn inside generated mutation options', () => {
  expect(
    lintFixture(
      [
        // The generated options still supply the mutation key and compose the policy callbacks.
        'useMutation(consoleQuery.apps.post.mutationOptions({ mutationFn: (input) => consoleClient.apps.post(input) }))',
        'useMutation(',
        '  consoleQuery.apps.byAppId.put.mutationOptions({',
        '    mutationFn: async ({ id, body }) => {',
        '      return await consoleClient.apps.byAppId.put({ params: { app_id: id }, body })',
        '    },',
        '    onSuccess() {},',
        '  }),',
        ')',
        'useMutation(consoleQuery.apps.post.mutationOptions({ mutationFn: consoleClient.apps.post }))',
        // Replacing the generated key, or leaving the generated options, loses the guarantee.
        "useMutation(consoleQuery.apps.post.mutationOptions({ mutationKey: ['apps'], mutationFn: (input) => consoleClient.apps.post(input) }))",
        'useMutation({ ...buildOptions(), mutationFn: (input) => consoleClient.apps.post(input) })',
        'useMutation(mutationOptions({ mutationFn: (input) => consoleClient.apps.post(input) }))',
        'useMutation(createAppMutationOptions({ mutationFn: (input) => consoleClient.apps.post(input) }))',
        'useMutation(consoleQuery.apps.post.mutationOptions({ meta: { retry: { mutationFn: () => consoleClient.apps.post({}) } } }))',
        'useMutation(wrap(extra, { mutationFn: () => consoleClient.apps.post({}) }).mutationOptions(extra, { mutationFn: () => consoleClient.apps.post({}) }))',
        // Only the generated console factory is exempt, not every member named `mutationOptions`.
        'useMutation(ReactQuery.mutationOptions({ mutationFn: (input) => consoleClient.apps.post(input) }))',
        'useMutation(webAppQuery.apps.post.mutationOptions({ mutationFn: (input) => consoleClient.apps.post(input) }))',
        'useMutation(consoleQuery.mutationOptions({ mutationFn: (input) => consoleClient.apps.post(input) }))',
        'useMutation(consoleQuery.apps?.post.mutationOptions({ mutationFn: (input) => consoleClient.apps.post(input) }))',
        // A spread or a computed key in the factory options may replace the generated key as well.
        'useMutation(consoleQuery.apps.post.mutationOptions({ ...overrides, mutationFn: consoleClient.apps.post }))',
        'useMutation(consoleQuery.apps.post.mutationOptions({ mutationFn: consoleClient.apps.post, ...overrides }))',
        "useMutation(consoleQuery.apps.post.mutationOptions({ ['mutationKey']: ['custom'], mutationFn: consoleClient.apps.post }))",
        'useMutation(consoleQuery.apps.post.mutationOptions({ [name]: value, mutationFn: (input) => consoleClient.apps.post(input) }))',
      ].join('\n'),
    ),
  ).toEqual([11, 12, 13, 14, 15, 16, 16, 17, 18, 19, 21, 22, 23, 24])
})

it('allows a custom mutationFn beside spread generated mutation options', () => {
  expect(
    lintFixture(
      [
        // The spread keeps the generated key, metadata, and policy callbacks.
        'useMutation({ ...consoleQuery.apps.post.mutationOptions(), mutationFn: (input) => consoleClient.apps.post(input) })',
        'useMutation({ ...consoleQuery.apps.post.mutationOptions(), mutationFn: consoleClient.apps.post, retry: 1 })',
        'const options = consoleQuery.apps.byAppId.put.mutationOptions()',
        'useMutation({ ...options, mutationFn: (input) => consoleClient.apps.byAppId.put(input) })',
        'useMutation({ ...extra, ...consoleQuery.apps.post.mutationOptions(), mutationFn: (input) => consoleClient.apps.post(input) })',
        // Replacing the key, or possibly replacing it through a later spread or computed key, loses it.
        "useMutation({ ...consoleQuery.apps.post.mutationOptions(), mutationKey: ['apps'], mutationFn: (input) => consoleClient.apps.post(input) })",
        'useMutation({ ...consoleQuery.apps.post.mutationOptions(), ...extra, mutationFn: (input) => consoleClient.apps.post(input) })',
        'useMutation({ ...consoleQuery.apps.post.mutationOptions(), [name]: value, mutationFn: (input) => consoleClient.apps.post(input) })',
        // A later spread that is not generated options may replace the key, or leave the write in place.
        'useMutation({ ...consoleQuery.apps.post.mutationOptions(), mutationFn: (input) => consoleClient.apps.post(input), ...extra })',
        // Replacing a callback drops the policy; the spread override is reported as well.
        'useMutation({ ...consoleQuery.apps.post.mutationOptions(), mutationFn: (input) => consoleClient.apps.post(input), onSuccess() {} })',
        // Only generated console factories and bindings that cannot be reassigned are trusted.
        'useMutation({ ...createAppMutationOptions(), mutationFn: (input) => consoleClient.apps.post(input) })',
        'let mutable = consoleQuery.apps.post.mutationOptions()',
        'useMutation({ ...mutable, mutationFn: (input) => consoleClient.apps.post(input) })',
        'function save(options) {',
        '  return useMutation({ ...options, mutationFn: (input) => consoleClient.apps.byAppId.put(input) })',
        '}',
      ].join('\n'),
    ),
  ).toEqual([6, 7, 8, 9, 10, 10, 11, 13, 15])
})

it('ignores a mutationFn that a later generated options spread replaces', () => {
  expect(
    lintFixture(
      [
        // The spread supplies the generated request, key, and policy; the handwritten write never runs.
        'useMutation({ mutationFn: consoleClient.apps.post, ...consoleQuery.apps.post.mutationOptions() })',
        'useMutation({ mutationFn: (input) => consoleClient.apps.post(input), ...consoleQuery.apps.post.mutationOptions() })',
        'useMutation({ mutationFn: (input) => consoleClient.datasets.post(input), ...extra, ...consoleQuery.apps.post.mutationOptions({ retry: 1 }) })',
        'const options = consoleQuery.apps.byAppId.put.mutationOptions()',
        'useMutation({ mutationFn: (input) => consoleClient.apps.byAppId.put(input), ...options })',
        // The request a factory is given is still checked where it is written.
        'useMutation({ mutationFn: consoleClient.apps.post, ...consoleQuery.apps.post.mutationOptions({ mutationFn: consoleClient.datasets.post }) })',
        // Anything else may leave the handwritten write in place.
        'useMutation({ mutationFn: consoleClient.apps.post, ...extra })',
        'useMutation({ mutationFn: consoleClient.apps.post, ...createAppMutationOptions() })',
        'useMutation({ mutationFn: consoleClient.apps.post, ...webAppQuery.apps.post.mutationOptions() })',
        'let mutable = consoleQuery.apps.post.mutationOptions()',
        'useMutation({ mutationFn: consoleClient.apps.post, ...mutable })',
        'useMutation({ ...consoleQuery.apps.post.mutationOptions(), mutationFn: consoleClient.apps.post })',
      ].join('\n'),
    ),
  ).toEqual([6, 7, 8, 9, 11])
})

it('checks the mutation key passed to a spread generated factory call', () => {
  expect(
    lintFixture(
      [
        // Options that leave the key alone keep the exemption; callbacks are composed by the factory.
        'useMutation({ ...consoleQuery.apps.post.mutationOptions({ retry: 1, onSuccess() {} }), mutationFn: (input) => consoleClient.apps.post(input) })',
        'const kept = consoleQuery.apps.post.mutationOptions({ retry: 1 })',
        'useMutation({ ...kept, mutationFn: (input) => consoleClient.apps.post(input) })',
        // A custom key hides the write from automatic domain invalidation, inline or through a const.
        "useMutation({ ...consoleQuery.apps.post.mutationOptions({ mutationKey: ['custom'] }), mutationFn: (input) => consoleClient.apps.post(input) })",
        "useMutation({ ...consoleQuery.apps.post.mutationOptions({ 'mutationKey': ['custom'] }), mutationFn: consoleClient.apps.post })",
        "const custom = consoleQuery.apps.post.mutationOptions({ mutationKey: ['custom'] })",
        'useMutation({ ...custom, mutationFn: (input) => consoleClient.apps.post(input) })',
        "useMutation({ ...(consoleQuery.apps.post.mutationOptions({ mutationKey: ['custom'] })), mutationFn: (input) => consoleClient.apps.post(input) })",
        // Options the rule cannot read may replace the key as well.
        'useMutation({ ...consoleQuery.apps.post.mutationOptions(extra), mutationFn: (input) => consoleClient.apps.post(input) })',
        'useMutation({ ...consoleQuery.apps.post.mutationOptions({ ...extra }), mutationFn: (input) => consoleClient.apps.post(input) })',
        'useMutation({ ...consoleQuery.apps.post.mutationOptions({ [name]: value }), mutationFn: (input) => consoleClient.apps.post(input) })',
      ].join('\n'),
    ),
  ).toEqual([4, 5, 7, 8, 9, 10, 11])
})

it('reports writes that belong to another procedure than the generated options', () => {
  expect(
    lintFixture(
      [
        'useMutation(consoleQuery.apps.post.mutationOptions({ mutationFn: (input) => consoleClient.datasets.post(input) }))',
        'useMutation(',
        '  consoleQuery.apps.post.mutationOptions({',
        '    mutationFn: async (input) => {',
        '      const app = await consoleClient.apps.post(input)',
        '      await consoleClient.datasets.byDatasetId.patch({ params: { dataset_id: app.id } })',
        '      await consoleClient.apps.byAppId.put({ params: { app_id: app.id } })',
        '      return app',
        '    },',
        '  }),',
        ')',
        'useMutation(consoleQuery.apps.post.mutationOptions({ mutationFn: consoleClient.apps.byAppId.put }))',
        'useMutation({ ...consoleQuery.apps.post.mutationOptions(), mutationFn: (input) => consoleClient.datasets.post(input) })',
        'useMutation(consoleQuery.apps.byAppId.put.mutationOptions({ mutationFn: (input) => consoleClient.apps.post(input) }))',
        'useMutation(consoleQuery.apps.post.mutationOptions({ mutationFn: (input) => consoleClient[scope].post(input) }))',
        // Reads and the procedure's own write stay allowed.
        'useMutation(',
        '  consoleQuery.apps.post.mutationOptions({',
        '    mutationFn: async (input) => {',
        '      await consoleClient.datasets.get()',
        '      return consoleClient.apps.post(input)',
        '    },',
        '  }),',
        ')',
      ].join('\n'),
    ),
  ).toEqual([1, 4, 12, 13, 14, 15])
})

it('allows generated mutation options, reads, and writes outside mutationFn', () => {
  expect(
    lintFixture(
      [
        'useMutation(consoleQuery.apps.post.mutationOptions({ onSuccess() {} }))',
        'useMutation({ mutationFn: () => consoleClient.account.delete.verify.get() })',
        'useMutation({ mutationFn: (body) => webAppClient.messages.post({ body }) })',
        'useMutation({ mutationFn: (body) => api.post({ body }) })',
        'useMutation({ mutationFn: (id) => cache.delete(id) })',
        'useMutation({ mutationFn: save })',
        'useQuery({ queryKey, queryFn: () => consoleClient.datasets.byDatasetId.hitTesting.post({}) })',
        'async function upload(body) { return consoleClient.files.upload.post({ body }) }',
        'streamEvents((options) => consoleClient.skills.assist.messages.post({ body }, options), handlers)',
      ].join('\n'),
    ),
  ).toEqual([])
})
