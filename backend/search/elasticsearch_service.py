"""
Elasticsearch service — indexes RFP opportunities and provides
full-text search with faceted filtering.
"""

import logging
import copy
from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from elasticsearch import AsyncElasticsearch, NotFoundError
from elasticsearch.helpers import async_bulk

from backend.core.config import settings
from backend.core.exceptions import SearchIndexError

logger = logging.getLogger(__name__)


# ─── Index Mapping ────────────────────────────────────────────────────────────

RFP_INDEX_MAPPING = {
    "settings": {
        "number_of_shards": 2,
        "number_of_replicas": 1,
        "analysis": {
            "analyzer": {
                "rfp_analyzer": {
                    "type": "custom",
                    "tokenizer": "standard",
                    "filter": [
                        "lowercase",
                        "stop",
                        "rfp_synonyms",
                        "snowball",
                    ],
                },
                "rfp_search_analyzer": {
                    "type": "custom",
                    "tokenizer": "standard",
                    "filter": ["lowercase", "stop", "rfp_synonyms"],
                },
            },
            "filter": {
                "rfp_synonyms": {
                    "type": "synonym",
                    "synonyms": [
                        "rfp, request for proposal",
                        "rfq, request for quote",
                        "rfi, request for information",
                        "ai, artificial intelligence",
                        "ml, machine learning",
                        "fedramp, federal risk authorization",
                        "nist, national institute standards",
                        "cmmc, cybersecurity maturity",
                        "dod, department of defense",
                        "hhs, health human services",
                        "dhs, homeland security",
                        "gsa, general services administration",
                    ],
                },
                "snowball": {"type": "snowball", "language": "English"},
            },
        },
    },
    "mappings": {
        "properties": {
            "id": {"type": "keyword"},
            "opportunity_id": {"type": "keyword"},
            "title": {
                "type": "text",
                "analyzer": "rfp_analyzer",
                "search_analyzer": "rfp_search_analyzer",
                "fields": {
                    "keyword": {"type": "keyword", "ignore_above": 512},
                    "suggest": {"type": "completion"},
                },
            },
            "agency": {
                "type": "text",
                "analyzer": "rfp_analyzer",
                "fields": {"keyword": {"type": "keyword", "ignore_above": 256}},
            },
            "sub_agency": {"type": "keyword"},
            "source": {"type": "keyword"},
            "procurement_type": {"type": "keyword"},
            "status": {"type": "keyword"},
            "domain": {"type": "keyword"},
            "description": {
                "type": "text",
                "analyzer": "rfp_analyzer",
                "search_analyzer": "rfp_search_analyzer",
            },
            "contract_summary": {
                "type": "text",
                "analyzer": "rfp_analyzer",
            },
            "technical_requirements": {
                "type": "text",
                "analyzer": "rfp_analyzer",
            },
            "compliance_standards": {"type": "keyword"},
            "naics_code": {"type": "keyword"},
            "psc_code": {"type": "keyword"},
            "set_aside_code": {"type": "keyword"},
            "place_of_performance": {"type": "keyword"},
            "state": {"type": "keyword"},
            "published_date": {"type": "date"},
            "submission_deadline": {"type": "date"},
            "estimated_value": {"type": "double"},
            "relevance_score": {"type": "float"},
            "recommendation": {"type": "keyword"},
            "ai_analyzed": {"type": "boolean"},
            "created_at": {"type": "date"},
            "updated_at": {"type": "date"},
        }
    },
}


def _safe_fallback_index_mapping() -> Dict[str, Any]:
    """Minimal mapping fallback used when advanced analyzer settings are rejected by ES."""
    mappings = copy.deepcopy(RFP_INDEX_MAPPING.get("mappings", {}))

    def _strip_analyzers(node: Any) -> None:
        if isinstance(node, dict):
            node.pop("analyzer", None)
            node.pop("search_analyzer", None)
            for value in node.values():
                _strip_analyzers(value)
        elif isinstance(node, list):
            for item in node:
                _strip_analyzers(item)

    _strip_analyzers(mappings)

    return {
        "settings": {
            "number_of_shards": 1,
            "number_of_replicas": 0,
        },
        "mappings": mappings,
    }


class ElasticsearchService:
    """
    Full-featured Elasticsearch service for procurement search.
    Supports full-text, filters, facets, and suggestions.
    """

    def __init__(self):
        self._client: Optional[AsyncElasticsearch] = None
        self.index = settings.ES_INDEX_RFP

    @property
    def client(self) -> AsyncElasticsearch:
        if self._client is None:
            kwargs = {
                "hosts": [settings.es_url],
                "max_retries": 3,
                "retry_on_timeout": True,
                "request_timeout": 30,
            }
            if settings.ES_USERNAME and settings.ES_PASSWORD:
                kwargs["http_auth"] = (settings.ES_USERNAME, settings.ES_PASSWORD)

            self._client = AsyncElasticsearch(**kwargs)
            logger.info("Elasticsearch client initialized — %s", settings.es_url)
        return self._client

    async def close(self):
        if self._client:
            await self._client.close()

    async def ensure_index(self) -> None:
        """Create index with mapping if it doesn't exist."""
        try:
            exists = await self.client.indices.exists(index=self.index)
            if not exists:
                try:
                    await self.client.indices.create(
                        index=self.index,
                        body=RFP_INDEX_MAPPING,
                    )
                except Exception as create_error:
                    logger.warning(
                        "Primary ES mapping rejected; retrying with fallback mapping: %s",
                        create_error,
                    )
                    await self.client.indices.create(
                        index=self.index,
                        body=_safe_fallback_index_mapping(),
                    )
                logger.info("Elasticsearch index created: %s", self.index)
            else:
                logger.debug("Elasticsearch index already exists: %s", self.index)
        except Exception as e:
            raise SearchIndexError(f"Failed to create ES index: {e}")

    async def index_opportunity(self, opportunity_data: Dict[str, Any]) -> bool:
        """Index or update a single opportunity document."""
        doc_id = str(opportunity_data.get("id", opportunity_data.get("opportunity_id")))
        try:
            await self.client.index(
                index=self.index,
                id=doc_id,
                body=opportunity_data,
                refresh="wait_for",
            )
            return True
        except Exception as e:
            logger.error("ES indexing failed for %s: %s", doc_id, e)
            raise SearchIndexError(f"Failed to index opportunity {doc_id}: {e}")

    async def bulk_index(self, opportunities: List[Dict[str, Any]]) -> Dict[str, int]:
        """Bulk index multiple opportunities."""
        if not opportunities:
            return {"indexed": 0, "errors": 0}

        def _generate_actions():
            for opp in opportunities:
                doc_id = str(opp.get("id", opp.get("opportunity_id")))
                yield {
                    "_index": self.index,
                    "_id": doc_id,
                    "_source": opp,
                }

        try:
            success_count, errors = await async_bulk(
                self.client,
                _generate_actions(),
                chunk_size=50,
                raise_on_error=False,
            )
            logger.info("Bulk indexed %d documents, %d errors", success_count, len(errors))
            return {"indexed": success_count, "errors": len(errors)}
        except Exception as e:
            raise SearchIndexError(f"Bulk indexing failed: {e}")

    async def search(
        self,
        query: str,
        domain: Optional[str] = None,
        agency: Optional[str] = None,
        status: Optional[str] = None,
        procurement_type: Optional[str] = None,
        source: Optional[str] = None,
        min_score: Optional[float] = None,
        deadline_from: Optional[datetime] = None,
        deadline_to: Optional[datetime] = None,
        page: int = 1,
        size: int = 20,
    ) -> Dict[str, Any]:
        """
        Full-text search with filters, facets, and pagination.
        """
        # Build query
        must_clauses = []
        filter_clauses = []

        # Full-text query
        if query and query.strip():
            must_clauses.append({
                "multi_match": {
                    "query": query,
                    "fields": [
                        "title^3",
                        "agency^2",
                        "description^1",
                        "contract_summary^2",
                        "technical_requirements^1.5",
                    ],
                    "type": "best_fields",
                    "fuzziness": "AUTO",
                    "operator": "or",
                }
            })
        else:
            must_clauses.append({"match_all": {}})

        # Filters
        if domain:
            filter_clauses.append({"term": {"domain": domain}})
        if agency:
            filter_clauses.append({"match": {"agency": agency}})
        if status:
            filter_clauses.append({"term": {"status": status}})
        if procurement_type:
            filter_clauses.append({"term": {"procurement_type": procurement_type}})
        if source:
            filter_clauses.append({"term": {"source": source}})
        if min_score is not None:
            filter_clauses.append({"range": {"relevance_score": {"gte": min_score}}})

        # Deadline range
        deadline_range = {}
        if deadline_from:
            deadline_range["gte"] = deadline_from.isoformat()
        if deadline_to:
            deadline_range["lte"] = deadline_to.isoformat()
        if deadline_range:
            filter_clauses.append({"range": {"submission_deadline": deadline_range}})
            # Also exclude null deadlines if filtering by deadline
            filter_clauses.append({"exists": {"field": "submission_deadline"}})

        # ES query body
        body = {
            "query": {
                "bool": {
                    "must": must_clauses,
                    "filter": filter_clauses,
                }
            },
            "sort": [
                {"_score": {"order": "desc"}},
                {"relevance_score": {"order": "desc", "missing": "_last"}},
                {"submission_deadline": {"order": "asc", "missing": "_last"}},
            ],
            "from": (page - 1) * size,
            "size": size,
            "aggs": {
                "domains": {
                    "terms": {"field": "domain", "size": 20}
                },
                "agencies": {
                    "terms": {"field": "agency.keyword", "size": 20}
                },
                "procurement_types": {
                    "terms": {"field": "procurement_type", "size": 10}
                },
                "sources": {
                    "terms": {"field": "source", "size": 10}
                },
                "statuses": {
                    "terms": {"field": "status", "size": 5}
                },
                "avg_relevance_score": {
                    "avg": {"field": "relevance_score"}
                },
            },
            "highlight": {
                "fields": {
                    "title": {},
                    "description": {"fragment_size": 200, "number_of_fragments": 2},
                    "contract_summary": {"fragment_size": 200, "number_of_fragments": 1},
                },
                "pre_tags": ["<mark>"],
                "post_tags": ["</mark>"],
            },
        }

        try:
            response = await self.client.search(index=self.index, body=body)

            hits = response["hits"]
            total = hits["total"]["value"]
            results = []

            for hit in hits.get("hits", []):
                source_data = hit["_source"]
                source_data["_es_score"] = hit.get("_score", 0)
                source_data["_highlights"] = hit.get("highlight", {})
                results.append(source_data)

            # Extract aggregations
            aggs = response.get("aggregations", {})
            facets = {
                "domains": {
                    b["key"]: b["doc_count"]
                    for b in aggs.get("domains", {}).get("buckets", [])
                },
                "agencies": {
                    b["key"]: b["doc_count"]
                    for b in aggs.get("agencies", {}).get("buckets", [])
                },
                "procurement_types": {
                    b["key"]: b["doc_count"]
                    for b in aggs.get("procurement_types", {}).get("buckets", [])
                },
                "sources": {
                    b["key"]: b["doc_count"]
                    for b in aggs.get("sources", {}).get("buckets", [])
                },
                "statuses": {
                    b["key"]: b["doc_count"]
                    for b in aggs.get("statuses", {}).get("buckets", [])
                },
            }

            import math
            return {
                "total": total,
                "page": page,
                "size": size,
                "pages": math.ceil(total / size) if size else 1,
                "items": results,
                "facets": facets,
            }

        except Exception as e:
            logger.error("ES search failed: %s", e)
            raise SearchIndexError(f"Search failed: {e}")

    async def delete_opportunity(self, opportunity_id: str) -> bool:
        """Delete an opportunity from the index."""
        try:
            await self.client.delete(index=self.index, id=opportunity_id)
            return True
        except NotFoundError:
            return False
        except Exception as e:
            logger.error("ES delete failed for %s: %s", opportunity_id, e)
            return False

    async def health_check(self) -> Dict[str, Any]:
        """Check ES cluster health."""
        try:
            health = await self.client.cluster.health()
            count_resp = await self.client.count(index=self.index)
            return {
                "status": health.get("status", "unknown"),
                "cluster_name": health.get("cluster_name"),
                "total_documents": count_resp.get("count", 0),
                "index": self.index,
            }
        except Exception as e:
            return {"status": "unavailable", "error": str(e)}
