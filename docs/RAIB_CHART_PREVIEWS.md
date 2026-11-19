# Offline chart preprocessing

Install the pinned binary wheel `vl-convert-python==1.9.0` using uv into a private dependency directory. Use the project uv Python and run:

    .venv/bin/python -m outer_loop.raib_chart_preview --root STATE/reference_bank --dependencies DEPS REFERENCE_ID

This opt-in preprocessing step accepts schema-tagged Vega and Vega-Lite charts with embedded data. File and network dependencies must be explicitly embedded in an independently vetted source revision before preprocessing. A missing renderer, unsafe dependency or failed render yields an error without registering a derivative. Output is a native PNG; interactive behavior is outside the preview contract.

The renderer runs in a Bubblewrap mount and network namespace with a bounded systemd user unit. It receives one verified input, a private output directory and read-only runtime dependencies. No catalog, credentials or project directory are mounted. The representation records source and output digests, renderer version and recipe; reference review status is separate. Evidence packs prefer verified native previews and preserve existing revisions.
