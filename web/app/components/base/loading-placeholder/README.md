# Loading placeholder

`LoadingPlaceholder` replaces an unavailable content region with a centered 16px Dify UI `Spinner`.
Its root is a `flex size-full items-center justify-center` container, so it fills its containing
block by default when the parent establishes a height (`h-dvh`, `h-full`, `h-64`, etc.) and falls
back to intrinsic height (`auto`) inside auto-sized parents where callers can add vertical padding
or explicit height via `className`. `className` applies to the placeholder container, never the
spinner. `label` overrides the shared localized loading label.

For viewport-sized root or error boundaries whose ancestors have `height: auto`, pass
`className="min-h-dvh ..."` directly on `LoadingPlaceholder`. For inline slots, icons, spinner +
caption stacks, buttons, or infinite-scroll footers (`isFetchingNextPage`), use `Spinner` or
`SpinnerIcon` directly instead of `LoadingPlaceholder`.

`BlankLoadingPlaceholder` fills the region with the page background and announces loading only to
assistive technology. Use it for content that loads right after the startup outline in `index.html`,
where a spinner or another background would flash.

The placeholder does not own queries, Suspense boundaries, content persistence, `aria-busy`, or
live announcements. The feature decides when it renders and whether a scoped skeleton is more
appropriate. Do not add an `app`/`area` mode or map percentage height and flex growth to one `fill`
flag: those require different containing-block contracts.
