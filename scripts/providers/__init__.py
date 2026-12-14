"""Sourcing provider plugins package (zero-key archival/editorial primary + optional stock)."""
from .base import SourcingCandidate, SourceProvider, is_watermarked_url_or_title

__all__ = ["SourcingCandidate", "SourceProvider", "is_watermarked_url_or_title"]
