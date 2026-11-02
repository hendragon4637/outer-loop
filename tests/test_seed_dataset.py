import json
from pathlib import Path

SEED = Path(__file__).parents[1] / 'outer_loop' / 'intelligence' / 'seed' / 'v0.1'

def read_jsonl(name):
    return [json.loads(line) for line in (SEED / 'datasets' / name).read_text(encoding='utf-8').splitlines() if line.strip()]

def test_seed_eval_cases_are_nonempty_unique_and_not_gold():
    rows = read_jsonl('seed_eval_cases.v0.1.jsonl')
    assert len(rows) >= 40
    ids = [row['case_id'] for row in rows]
    assert len(ids) == len(set(ids))
    assert all(row['evaluation']['gold_status'] == 'not_gold' for row in rows)
    assert all(row['evaluation']['status'] == 'candidate_needs_human_review' for row in rows)

def test_seed_covers_all_factory_domains():
    rows = read_jsonl('seed_eval_cases.v0.1.jsonl')
    covered = {domain for row in rows for domain in row['domain']}
    expected = {
        'software-engineering','ui-ux-product-design','data-science','scientific-research',
        'business-strategy','marketing-content','finance-modelling','education-training',
        'engineering-technical-design','legal-policy-research','operations-process-improvement',
        'multimedia-production'
    }
    assert expected <= covered

def test_external_benchmark_catalog_is_metadata_not_claimed_downloaded_data():
    registry = json.loads((SEED / 'registries' / 'benchmark_sources.v0.1.json').read_text())
    assert len(registry['sources']) >= 20
    assert all(source['status'] == 'external_benchmark' for source in registry['sources'])
    assert all(source['rights_review'] for source in registry['sources'])

def test_graph_edges_reference_existing_nodes():
    graph = json.loads((SEED / 'graph' / 'factory_seed_graph.v0.1.json').read_text())
    ids = {node['id'] for node in graph['nodes']}
    assert len(ids) == len(graph['nodes'])
    assert all(edge['source'] in ids and edge['target'] in ids for edge in graph['edges'])
