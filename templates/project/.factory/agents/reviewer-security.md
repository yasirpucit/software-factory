<!-- Example: replace the paths and rules with your project's. -->

- Every handler in `src/api/` must call `requireUser()` before it reads data. Report a missing call as high.
- `src/lib/html.ts` is the only place that may produce raw HTML.
