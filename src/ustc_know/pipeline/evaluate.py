"""Fail-closed evaluation gate; caller supplies explicit backend and snapshot."""
from dataclasses import asdict


def evaluate(engine, snapshot_id, backend, cases):
    if (engine.context.snapshot_id,engine.context.backend)!=(snapshot_id,backend):
        raise ValueError("evaluation context mismatch")
    results=[]
    for query, relevant_ids in cases:
        if not relevant_ids:
            raise ValueError("each query requires labeled relevant IDs")
        if query.offset != 0 or query.limit < 5:
            raise ValueError("evaluation requires first page of at least 5")
        result=engine.search(query)
        if result.context != engine.context:
            raise ValueError("evaluation result context mismatch")
        rank=next((i for i,h in enumerate(result.hits,1) if h.document_id in relevant_ids),None)
        results.append({"query":asdict(query),"total":result.total,"first_relevant_rank":rank,
                        "hit_at_5":int(rank is not None and rank<=5),"reciprocal_rank":1/rank if rank else 0.0})
    if not results:
        raise ValueError("empty evaluation")
    return {"snapshot_id":snapshot_id,"backend":backend,"query_count":len(results),
            "hit_at_5":sum(r["hit_at_5"] for r in results)/len(results),
            "mrr_at_limit":sum(r["reciprocal_rank"] for r in results)/len(results),"queries":results}
