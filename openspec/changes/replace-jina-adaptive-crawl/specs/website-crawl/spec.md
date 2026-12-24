# Spec Delta

## ADDED Requirements

### Requirement: Discover a bounded set of Jina Reader sub-pages

A Jina Reader sub-page crawl SHALL accept an absolute HTTP(S) seed without credentials and an integer page limit from 1 to 100. It SHALL return an active workspace-owned job before reading pages. Traversal SHALL follow discovered links breadth-first within the seed page's final origin, deduplicate fragment-free URLs, skip failed reads, and count every attempt against the limit. Sitemap discovery SHALL NOT be offered by Jina Reader.

#### Scenario: Discover linked pages only

- **GIVEN** the seed links to two distinct pages, a duplicate fragment link and an external origin
- **WHEN** a member starts a sub-page crawl with a limit of 3
- **THEN** the job attempts the seed and the two distinct same-origin pages and does not read the external page

#### Scenario: An invalid limit is rejected

- **WHEN** a member starts a Jina Reader sub-page crawl with a non-integer limit or a limit outside 1 to 100
- **THEN** the request fails before any page is read or job is recorded

### Requirement: Deliver and retain Jina Reader crawl results

An owned Jina Reader job SHALL report active until terminal or expired, completed with successful pages if any were read, and failed if none succeeded or it expired without a result. Counts SHALL include failed attempts. Repeated processing, status reads and crawl-mode import SHALL reuse the retained result and exact selected URL. Results SHALL follow the existing workspace-scoped retention and reference-protection rules.

#### Scenario: Partial success is reusable

- **GIVEN** a workspace's Jina Reader job attempted three pages and successfully read two
- **WHEN** a member polls for progress and imports a selected successful page
- **THEN** the completed result reports three attempts and two pages, and import reads the retained page without fetching it again

#### Scenario: Another workspace cannot read the result

- **GIVEN** workspace A starts a Jina Reader sub-page crawl
- **WHEN** workspace B selects the same job identifier without ownership evidence
- **THEN** the result cannot be read or imported by workspace B

#### Scenario: Expired job is failed

- **GIVEN** an owned Jina Reader job has expired without a terminal result
- **WHEN** a member polls for its progress
- **THEN** it reports failed without reading any pages

### Requirement: Preserve Jina Reader source identity

Jina Reader SHALL keep its existing fixed provider-instance identity, independent of the configured endpoint. A stored source referencing a retired remote crawl job SHALL be asked to crawl again when its retained crawl pages are requested; a fresh single-page read SHALL remain available. A successful new single-page selection SHALL have no job identifier, even if the caller previously selected a multi-page job.

#### Scenario: Return from multi-page to single-page selection

- **GIVEN** a member previously selected pages from a Jina Reader job
- **WHEN** the member successfully reads a single page without sub-pages
- **THEN** the new selection contains the fresh page and no longer references the earlier job
