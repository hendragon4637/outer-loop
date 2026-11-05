# External domain-expertise playbook discovery v1

**Research date:** 2026-11-04. **Status:** reference-only candidate discovery; no import, installation, runtime activation, promotion or deployment.

## Outcome

The factory has 12 established Principal domains. This proposal catalogs 14 upstream collections/specifications across all 12 without changing the sealed Principal playbooks, dependency placement, FIES, G0–G6 or executable Inner/Outer Loop. The catalog also identifies 21 *possible future* domain specializations (sales, customer success, HR, cybersecurity, healthcare, manufacturing, logistics, procurement, etc.). These are **taxonomy suggestions**, not new operational domain profiles or proven capabilities.

Run:

```bash
python -m outer_loop.expertise_discovery --domain scientific-research
python -m outer_loop.expertise_discovery --domain software-engineering
python -m pytest -q tests/test_expertise_discovery.py
python -m pytest -q tests outer_loop/tests
```

Candidates intentionally report `import_ready: false` until someone reviews a **specific skill**. No remote calls are made. No catalog entry is a runnable command.

## Sources and utility

| Upstream | Relevant expertise | Source |
| --- | --- | --- |
| Agent Skills specification | Portable SKILL.md structure; progressive disclosure, scripts and resources | https://github.com/agentskills/agentskills |
| BMAD | Complex product, requirements, UX, architecture, development workflows | https://github.com/bmad-code-org/BMAD-METHOD |
| Matt Pocock Skills | Smaller spec-driven implementation, TDD, domain modeling | https://github.com/mattpocock/skills |
| Anthropic knowledge-work plugins | Finance, legal, data, marketing, sales, product, HR, customer support | https://github.com/anthropics/knowledge-work-plugins |
| Anthropic skills | Documents, artifacts, creative work | https://github.com/anthropics/skills |
| Microsoft skills | Microsoft cloud/SDKs, AI, infrastructure and data | https://github.com/microsoft/skills |
| Google skills | Google Cloud, data science, cloud AI, analytics | https://github.com/google/skills |
| K-Dense scientific-agent-skills | Bioinformatics, chemistry, computational science and literature research | https://github.com/K-Dense-AI/scientific-agent-skills |
| Trail of Bits skills | Security auditing, fuzzing, supply-chain and secure review | https://github.com/trailofbits/skills |
| Vercel agent skills | Web accessibility and design quality review | https://github.com/vercel-labs/agent-skills |
| Superpowers | Engineering discipline, TDD, debugging and verification | https://github.com/obra/superpowers |
| itsual collection | Broad engineering, business, HR, research, marketing, finance, compliance | https://github.com/itsual/agent-skills-collection |
| JPeetz collection | Multi-domain community skills with published evaluation methodology | https://github.com/JPeetz/agent-skills |
| Pluginboard index | Discovery across over 20 topical categories, **not** a skill itself | https://github.com/PluginboardAI/awesome-agent-skills |

**Research caveats:** Sources were inspected through public documentation, not cloned/audited. Collection counts are moving targets. Vendor and community claims about security scans, test coverage, and numbers of skills are unverified for deployment. The deprecated `openai/skills` repository is deliberately not presented as an active import source; its README directs users to the newer OpenAI Plugins repository.

## Hybrid selection and human activation

1. **Retrieve** current, content-addressed Principal Core and domain playbook, then discover relevant upstream candidates from the local catalog.
2. **Recommend** only task-relevant *specific* skill(s). Distinguish primary methodology (one) from optional specialist practice (several) and data/tool integrations. Do not select `spec-kit` (explicit owner exclusion).
3. **Review** each skill's license (not just repository license), immutable 40-character upstream commit, real `SKILL.md` path, bundled scripts/assets, prompt injection, external endpoints, data flow, permissions and dependencies. Obtain separate human approval before installation.
4. **Verify** installed supported client, path and invocation syntax with a real smoke probe on the authorized Windows/Mac execution host. Do not invent `/foo` commands. A skill only becomes `verified` after evidence is recorded and reviewed; booleans in the JSON are *operator assertions*, not independent proof.
5. **Human explicitly invokes** user-invoked methodology when appropriate; model may load separately approved specialist instructions on demand. Capture approved exact skill, source hash, client identity (where authenticated), command and invocation receipt.
6. **Measure** outcomes with unchanged evaluation contracts. Promote a candidate playbook version only after qualified independent evaluation; never rewrite sealed histories.

PR #43 already proposes the human-guided invocation lifecycle, and PR #42 separately hardens strict execution/reviewer boundaries. **Integrate with them only after each is independently tested and reviewed.** This PR introduces **no competing gate**. The registry does not assert provenance of client attestations or reviewer independence.

## Safe import decision contract (proposal only)

`assess_import(source)` returns `ready=false` for all initial entries. Reaching a metadata-only `ready=true` needs: individual license and bundle review; a pinned upstream SHA; exact bounded `*/SKILL.md` location; supported invoker and client smoke; a verified record. This is a *necessary*, **not sufficient**, condition for manual import. A malicious actor could forge these fields. A trusted approval and sandboxed test remain mandatory. No code here copies or evaluates upstream instructions.

For a future implementation, prefer staged offline vendoring into a quarantined workspace, inspect scripts and network use, record file tree hashes and SPDX/license inventory, run positive/negative trigger tests in a restricted client, and generate a reviewed PR. Promotion must be manual and separate from discovery. Avoid automatic bulk installation, recursive executable ingestion, embedding untrusted third-party instructions into Principal Core, and silent background upgrades.

## Conflict / priority rules

- Claude Desktop remains the **single central Principal** and final integration authority. ChatGPT is a supporting collaborator.
- One primary software workflow per task: **Matt Pocock for smaller spec-driven work or BMAD for complex/multidisciplinary**. Never chain two full orchestrators. Optional TDD, security or design skills can accompany the selected primary method.
- Do not change current runtime placement: no Ubuntu LLM; Ubuntu may run deterministic execution, tools and storage.
- Domain-specific legal, finance and healthcare skill outputs are *research aids*, not professional certification, current jurisdictional authority or an autonomous permission to take consequential actions.
- The absence of a verified skill must never block ordinary tasks that already have an approved documented fallback, unless the existing gate explicitly requires that skill.

## Verification status

New catalog and regression tests are committed. **Runtime Python tests and actual Claude Desktop Skill installation/invocation smoke have not been executed by this GitHub-only change.** Before any merge, run tests against this exact PR head, validate packaging and compatibility with #42/#43, and perform independent security review. No production files were touched.
