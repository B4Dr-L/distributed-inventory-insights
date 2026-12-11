from __future__ import annotations

import math
import re
import time
from collections import Counter

from app.resilience import TraceEntry

POLICY_DOCS: list[dict] = [
    {
        "id": "POL-01",
        "title": "VIP Stockout & Priority Fulfillment SLA",
        "tags": ["vip", "stockout", "low stock", "priority", "shipping", "credit", "compensation"],
        "content": (
            "VIP customers receive first-priority stock allocation on all low-stock hardware SKUs. "
            "If a VIP customer's order is delayed or affected by a stockout, staff should proactively "
            "offer complimentary express shipping and a 15% store credit on the impacted items."
        ),
    },
    {
        "id": "POL-02",
        "title": "Restock & Reorder Threshold Guidelines",
        "tags": ["restock", "reorder", "threshold", "low stock", "top selling", "replenish", "warehouse"],
        "content": (
            "When any SKU drops to or below its reorder threshold, warehouse staff should schedule replenishment. "
            "If a top-selling SKU drops below 50% of its reorder threshold (or below 5 units), immediately restock "
            "at least 25 units for Monitors, Laptops, and Storage, or 40 units for Accessories and Hubs."
        ),
    },
    {
        "id": "POL-03",
        "title": "At-Risk Customer Retention Policy",
        "tags": ["at_risk", "at risk", "churn", "delayed", "backordered", "retention", "voucher", "discount"],
        "content": (
            "Customers classified as AT_RISK who have DELAYED or BACKORDERED orders automatically qualify for "
            "a 20% retention discount voucher on their next purchase and mandatory account-manager outreach "
            "within 24 hours."
        ),
    },
    {
        "id": "POL-04",
        "title": "Bulk & B2B Volume Pricing",
        "tags": ["bulk", "b2b", "volume", "discount", "order", "enterprise", "pricing"],
        "content": (
            "Single-SKU orders of 5 to 9 units qualify for a 10% B2B volume discount. Orders of 10 or more units "
            "qualify for a 15% discount and require inventory verification before fulfillment confirmation."
        ),
    },
    {
        "id": "POL-05",
        "title": "Hardware Warranty & RMA Returns",
        "tags": ["warranty", "return", "rma", "refund", "defective", "replacement", "exchange"],
        "content": (
            "All NovaTech hardware products carry a 30-day return window and a 2-year limited hardware warranty. "
            "VIP accounts are eligible for advance RMA replacement before the defective unit is shipped back."
        ),
    },
    {
        "id": "POL-06",
        "title": "AI Assistant Governance & Degraded Operations",
        "tags": ["approval", "human", "write", "mutation", "outage", "degraded", "unavailable", "safety"],
        "content": (
            "All inventory stock adjustments and customer order creations proposed by the AI assistant require "
            "explicit human approval prior to execution. During a microservice outage, insights must clearly "
            "disclose which service data could not be verified."
        ),
    },
]

_STOPWORDS = {
    "the", "a", "an", "is", "are", "of", "to", "for", "in", "on", "and", "or", "with",
    "what", "which", "how", "our", "we", "do", "does", "be", "by", "if", "at", "from",
}


def _tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9_]+", text.lower())
    return [t for t in tokens if len(t) > 1 and t not in _STOPWORDS]


class PolicyKnowledgeBase:
    # lightweight lexical RAG using TF-IDF scoring over operational policy docs
    def __init__(self, docs: list[dict] | None = None):
        self.docs = docs or POLICY_DOCS
        self._doc_tokens: list[Counter] = []
        df: Counter = Counter()

        for doc in self.docs:
            # repeat title and tags to weight them higher than body text
            combined = f"{doc['title']} {doc['title']} {' '.join(doc['tags'])} {' '.join(doc['tags'])} {doc['content']}"
            tokens = _tokenize(combined)
            counts = Counter(tokens)
            self._doc_tokens.append(counts)
            for term in counts:
                df[term] += 1

        n_docs = len(self.docs)
        self._idf = {term: math.log((n_docs + 1) / (freq + 1)) + 1.0 for term, freq in df.items()}

    def search(self, query: str, top_k: int = 3) -> tuple[list[dict], TraceEntry]:
        start = time.perf_counter()
        query_terms = _tokenize(query)

        scored: list[tuple[float, dict]] = []
        for doc, token_counts in zip(self.docs, self._doc_tokens):
            score = 0.0
            for term in query_terms:
                if term in token_counts:
                    score += (1.0 + math.log(token_counts[term])) * self._idf.get(term, 1.0)
            if score > 0:
                scored.append((round(score, 3), doc))

        scored.sort(key=lambda pair: pair[0], reverse=True)

        if scored:
            results = [
                {
                    "id": doc["id"],
                    "title": doc["title"],
                    "score": score,
                    "content": doc["content"],
                }
                for score, doc in scored[:top_k]
            ]
        else:
            # fallback to top general policies when query terms are broad
            results = [
                {"id": doc["id"], "title": doc["title"], "score": 0.0, "content": doc["content"]}
                for doc in self.docs[: min(2, top_k)]
            ]

        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        short_q = query.strip()
        if len(short_q) > 40:
            short_q = short_q[:37] + "..."
        trace = TraceEntry(
            service="policy-rag",
            method="PolicyStore/Search",
            protocol="Local-RAG",
            status="OK",
            latency_ms=latency_ms,
            params=f'query="{short_q}"',
        )
        return results, trace
