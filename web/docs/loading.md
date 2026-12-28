# Loading

Content must not move because it finished loading. A loading state that changes size when the content arrives is worse than none.

## Choose the Loading State

Check in order and stop at the first that fits:

1. **None.** Keep the startup screen through the route loader, prefetch on intent, or show what the cache or the list already holds.
1. **The previous content.** A filter, search, page change or refresh keeps the old result on screen until the new one arrives. A background refetch never replaces content with a placeholder: read `isPending`, or `isLoading` for a query that can be disabled, never `isFetching`.
1. **A skeleton**, when the size of the content is known before it loads.
1. **A spinner** in an area that already has its final size, when the size of the content is unknown.

A surface shows one loading state from start to finish. A spinner that becomes a skeleton, or a skeleton that becomes a different one, moves the page twice.

## Skeletons

Draw every placeholder with [Skeleton]. Dify UI owns its color and motion; web passes only what the layout around it does not already set: size, radius, typography and placement. Do not write one with plain elements; `dify/no-handwritten-skeleton` catches the pulse and the placeholder color.

- Keep a skeleton with the component it stands in for, in the same file or beside it, so a layout change reaches both. Do not collect skeletons in a folder of their own or borrow another feature's.
- Render it inside the component that lays out the real content, or build both from the same parts. A second copy of the layout or typography classes drifts from the first.
- Render titles, labels, table headers, tabs and actions that do not depend on the data as themselves.
- Show as many rows as the content usually has, and every line a typical item has. Content that may be much taller loads inside an area with a fixed height.
- Leave out optional content. Put a section that may not exist where its arrival pushes nothing.
- Show a skeleton only while something is loading. A paused, failed or empty state has its own content.
- A skeleton inside content that is already on screen needs no ARIA: its shapes are hidden from assistive technology. When a skeleton stands in for a whole view, wrap it in one `role="status"` with a translated name.

[Skeleton]: ../../packages/dify-ui-docs/content/components/skeleton/index.mdx
