# Amendment v1.1 (before any run of S1b/S2b; after observing V01-V03 reports)
Reason: S1 and S2 import https://cdn.tailwindcss.com; the capture blocked the network, so V01 and V03 were shown UNSTYLED pages. The cause is verified from source (script src), not from any score.
Action: S1/S2 first-render runs (V01, V03) are kept as a separate observation ("evaluator on a broken offline render") and EXCLUDED from class metrics. V06 and V10 (S1/S2 repeat) are NOT run.
S1b/S2b = same files with the CDN script replaced by a local copy of Tailwind Play CDN 3.4.17 (tw.js, sha256 176e8946...), captured identically; evaluated 2 runs each (V19-V22).
Classes, thresholds, taxonomy and metrics are UNCHANGED.
