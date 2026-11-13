# Offline showcase — unpublished preview

`index.html` is a self-contained offline explainer with architecture, project chronology, evidence filters, comparison readiness, and evidence JSON export. Its curated snapshot does **not** query GitHub, FIES, or MCP endpoints at runtime.

## Inspect

1. Open `index.html` locally in Chrome, Firefox, or Safari. No build, server, or dependencies required.
2. Use the section navigation, filters, and case selector. Exported JSON contains only the embedded snapshot.
3. Review with a developer and security owner before considering publication.

## Publishing checklist (not executed)

- Verify maturity claims against the intended release SHA and the deployed instance.
- Review internal paths, security details, private repo links, and any operational metadata.
- Obtain explicit approval before making the project or dashboard public.
- Reconcile PrivasiSiap E2E count (older artifact 20/20, final report 22/22).
- Independently verify experiment outcomes. PDP-EXP-001 is *prepared*, not complete in this snapshot.
- Audit for secrets and review GitHub Pages visibility. A private repository does not automatically guarantee private Pages publication.
- Add hosting or publication workflows only after separate authorization.

## Safety

No CDNs, external scripts, analytics, cookies, local storage, credential prompts, or write-back APIs. Displayed data is a historical snapshot, **not** live monitoring.
